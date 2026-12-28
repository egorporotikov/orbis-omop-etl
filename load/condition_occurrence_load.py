"""Validated, transactional loading for OMOP CONDITION_OCCURRENCE - controlled single rows only.

Architecture mirrors ``load/visit_detail_load.py``: dry-run by default (``execute=False``), one
transaction per load, every reference re-checked inside that transaction, and an existing target id
is an ID conflict - never proof of identity, never an update or overwrite. This loader carries no
bulk ambition: the single-load runner feeds it exactly one validated ``load_ready`` row.

The guards here are loader-enforced because the dossier's CD-D8/CD-D9/CD-D10 must never depend on
caller discipline:

* the contract is the measured 16-column installed v5.3 shape from
  ``transform/condition_occurrence_transform.OMOP_CONDITION_OCCURRENCE_COLUMNS`` - a v5.4-only
  column never enters an INSERT;
* the five NOT NULL columns (measured 2026-12-22) plus ``visit_occurrence_id`` are required -
  CD-D8 makes the parent visit mandatory for this pipeline even though the column is nullable;
* ``condition_status_concept_id`` must stay NULL while CD-D7 is unsigned;
* ``condition_type_concept_id`` must equal the approved gate decision (CD-D9) and
  ``condition_concept_id`` must be a currently-valid standard ``Condition`` concept, never 0;
* PERSON and the parent VISIT_OCCURRENCE must exist in the target and the parent's ``person_id``
  must equal the row's ``person_id``.

The installed table shape was re-measured read-only on 2026-12-23: 16 INTEGER/DATE/TIMESTAMP/
VARCHAR columns, a primary key over ``condition_occurrence_id``, and foreign keys toward
concept/person/provider/visit_detail/visit_occurrence (a later FK install - the 2026-12-22 dossier
measurement saw none). The loader keeps every guard itself; the database constraints are a
backstop, not the check.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd
from sqlalchemy import Table, select
from sqlalchemy.engine import Connection, Engine

from extract.postgres_utils import read_only_connection
from shared.condition_occurrence_mapping import ApprovedConditionConcepts
from shared.table_reflection import reflected_table
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.vocabulary_repository import VocabularyRepository
from transform.condition_occurrence_transform import OMOP_CONDITION_OCCURRENCE_COLUMNS
from transform.visit_occurrence_transform import OMOP_INTEGER_MAX, OMOP_INTEGER_MIN


CONDITION_INTEGER_COLUMNS = (
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_type_concept_id",
    "condition_status_concept_id",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "condition_source_concept_id",
)
# The five measured NOT NULL columns plus visit_occurrence_id (CD-D8 is loader-enforced).
CONDITION_REQUIRED_COLUMNS = {
    "condition_occurrence_id",
    "person_id",
    "condition_concept_id",
    "condition_start_date",
    "condition_type_concept_id",
    "visit_occurrence_id",
}
CONDITION_DATE_COLUMNS = {"condition_start_date", "condition_end_date"}
CONDITION_DATETIME_COLUMNS = {"condition_start_datetime", "condition_end_datetime"}
CONDITION_STRING_COLUMNS = {
    "stop_reason",
    "condition_source_value",
    "condition_status_source_value",
}
CONDITION_CONCEPT_COLUMNS = {
    "condition_concept_id": "Condition",
    "condition_type_concept_id": "Type Concept",
}
CONDITION_ID_QUERY_CHUNK_SIZE = 1000


@dataclass(frozen=True)
class ConditionOccurrenceLoadResult:
    """Aggregate outcome of a CONDITION_OCCURRENCE dry-run or load."""

    input_rows: int
    valid_rows: int
    existing_id_conflicts: int
    loaded_rows: int
    dry_run: bool


def load_condition_occurrence(
    engine: Engine,
    candidates: pd.DataFrame,
    *,
    approved_concepts: ApprovedConditionConcepts,
    target_schema: str = "dev_omop",
    execute: bool = False,
    concept_lookup: Any | None = None,
    connection: Connection | None = None,
) -> ConditionOccurrenceLoadResult:
    """Validate candidates and insert only absent IDs in one transaction.

    ``approved_concepts`` must come from the signed gate (``resolve_approved_condition_concepts``)
    - the loader never defaults a type concept and never accepts one it cannot tie to a decision.
    ``connection`` runs this loader inside an externally owned transaction (single-patient
    write mode): every guard stays on the same code path, but commit/rollback belong to the
    caller. ``None`` keeps the loader's own transaction, unchanged.
    """
    if not isinstance(approved_concepts, ApprovedConditionConcepts):
        raise ValueError(
            "CONDITION loading requires the approved gate decision object; nothing is defaulted"
        )
    normalized = _normalize_condition_dataframe(
        candidates, approved_concepts=approved_concepts
    )
    _validate_vocabulary_concepts(
        engine,
        normalized,
        target_schema=target_schema,
        concept_lookup=concept_lookup,
    )

    if connection is not None:
        tables = _reflect_target_tables(connection, target_schema)
        return _process_conditions(
            connection,
            *tables,
            normalized,
            execute=execute,
        )

    if execute:
        with engine.begin() as connection:
            tables = _reflect_target_tables(connection, target_schema)
            return _process_conditions(
                connection,
                *tables,
                normalized,
                execute=True,
            )

    with read_only_connection(engine) as connection:
        tables = _reflect_target_tables(connection, target_schema)
        return _process_conditions(
            connection,
            *tables,
            normalized,
            execute=False,
        )


def _normalize_condition_dataframe(
    candidates: pd.DataFrame,
    *,
    approved_concepts: ApprovedConditionConcepts,
) -> pd.DataFrame:
    columns = list(candidates.columns)
    if any(not isinstance(column, str) for column in columns):
        raise ValueError("CONDITION column names must be strings")
    if len(columns) != len(set(columns)):
        raise ValueError("CONDITION must not contain duplicate column names")
    missing = sorted(set(OMOP_CONDITION_OCCURRENCE_COLUMNS) - set(columns))
    extra = sorted(set(columns) - set(OMOP_CONDITION_OCCURRENCE_COLUMNS))
    if missing:
        raise ValueError("CONDITION input is missing required columns")
    if extra:
        raise ValueError(
            "CONDITION input contains columns outside the installed 16-column contract"
        )

    normalized_records: list[dict[str, object]] = []
    normalized_ids: list[int] = []
    for record in candidates.loc[:, OMOP_CONDITION_OCCURRENCE_COLUMNS].to_dict(
        orient="records"
    ):
        cleaned: dict[str, object] = {}
        for column in OMOP_CONDITION_OCCURRENCE_COLUMNS:
            value = record[column]
            if column in CONDITION_INTEGER_COLUMNS:
                value = _normalize_integer(value, column)
                if column in CONDITION_REQUIRED_COLUMNS and value is None:
                    raise ValueError(f"CONDITION {column} is required")
                if column == "condition_occurrence_id":
                    normalized_ids.append(value)
            elif column in CONDITION_DATE_COLUMNS:
                value = _normalize_temporal(value, column, date_only=True)
                if column in CONDITION_REQUIRED_COLUMNS and value is None:
                    raise ValueError(f"CONDITION {column} is required")
            elif column in CONDITION_DATETIME_COLUMNS:
                value = _normalize_temporal(value, column, date_only=False)
            elif column in CONDITION_STRING_COLUMNS:
                if _is_missing(value):
                    value = None
                elif not isinstance(value, str):
                    raise ValueError(f"CONDITION {column} must be text")
            elif _is_missing(value):
                value = None
            cleaned[column] = value
        normalized_records.append(cleaned)

    if len(normalized_ids) != len(set(normalized_ids)):
        raise ValueError("CONDITION condition_occurrence_id values must be unique")

    normalized = pd.DataFrame(
        normalized_records, columns=list(OMOP_CONDITION_OCCURRENCE_COLUMNS)
    )
    for row in normalized.to_dict(orient="records"):
        # CD-D7: the status concept stays NULL until that decision is signed.
        if row["condition_status_concept_id"] is not None:
            raise ValueError(
                "CONDITION condition_status_concept_id must stay NULL (CD-D7 is unsigned)"
            )
        # CD-D5: a pending or ambiguous code never reaches a loader insert.
        if row["condition_concept_id"] == 0:
            raise ValueError(
                "CONDITION condition_concept_id must carry an approved concept, not 0 (CD-D5)"
            )
        # CD-D9: the type concept must be exactly the approved gate decision.
        if int(row["condition_type_concept_id"]) != int(
            approved_concepts.condition_type_concept_id
        ):
            raise ValueError(
                "CONDITION condition_type_concept_id is not the approved decision (CD-D9)"
            )
        start_date = row["condition_start_date"]
        end_date = row["condition_end_date"]
        if start_date is not None and end_date is not None and end_date < start_date:
            raise ValueError("CONDITION condition_end_date precedes condition_start_date")
        start_datetime = row["condition_start_datetime"]
        end_datetime = row["condition_end_datetime"]
        if (
            start_datetime is not None
            and end_datetime is not None
            and end_datetime < start_datetime
        ):
            raise ValueError(
                "CONDITION condition_end_datetime precedes condition_start_datetime"
            )
    return normalized


def _normalize_integer(value: object, column: str) -> int | None:
    if _is_missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"CONDITION {column} must be an integer")
    try:
        numeric_value = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"CONDITION {column} must be an integer") from None
    if not numeric_value.is_finite() or numeric_value != numeric_value.to_integral_value():
        raise ValueError(f"CONDITION {column} must be an integer")
    integer_value = int(numeric_value)
    if not OMOP_INTEGER_MIN <= integer_value <= OMOP_INTEGER_MAX:
        raise ValueError(f"CONDITION {column} is outside the signed 32-bit integer range")
    return integer_value


def _normalize_temporal(
    value: object,
    column: str,
    *,
    date_only: bool,
) -> date | datetime | None:
    if _is_missing(value):
        return None
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"CONDITION {column} is invalid") from None
    if pd.isna(timestamp) or timestamp.tzinfo is not None:
        raise ValueError(f"CONDITION {column} is invalid")
    return timestamp.date() if date_only else timestamp.to_pydatetime()


def _is_missing(value: object) -> bool:
    if value is None or value is pd.NA or value is pd.NaT:
        return True
    missing = pd.isna(value)
    return bool(missing) if isinstance(missing, bool) else False


def _validate_vocabulary_concepts(
    engine: Engine,
    candidates: pd.DataFrame,
    *,
    target_schema: str,
    concept_lookup: Any | None,
) -> None:
    concept_ids = sorted(
        {
            int(value)
            for column in CONDITION_CONCEPT_COLUMNS
            for value in candidates[column].dropna().tolist()
        }
    )
    if not concept_ids:
        return
    lookup = concept_lookup
    if lookup is None:
        lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    concepts = lookup.lookup_by_ids(concept_ids)
    today = date.today()
    for row in candidates.to_dict(orient="records"):
        for column, expected_domain in CONDITION_CONCEPT_COLUMNS.items():
            concept_id = row[column]
            if concept_id is None:
                continue
            concept = concepts.get(int(concept_id))
            if (
                concept is None
                or concept.invalid_reason is not None
                or concept.valid_start_date is None
                or concept.valid_end_date is None
                or concept.valid_start_date > today
                or concept.valid_end_date < today
            ):
                raise ValueError(
                    "CONDITION concept is not currently valid in the installed Vocabulary"
                )
            if concept.domain_id != expected_domain:
                raise ValueError(f"CONDITION {column} is not a {expected_domain} concept")
            if column == "condition_concept_id" and concept.standard_concept != "S":
                raise ValueError(
                    "CONDITION condition_concept_id is not a standard concept"
                )


def _reflect_target_tables(
    connection: Connection,
    target_schema: str,
) -> tuple[Table, Table, Table]:
    condition_table = reflected_table(connection, target_schema, "condition_occurrence")
    if set(condition_table.columns.keys()) != set(OMOP_CONDITION_OCCURRENCE_COLUMNS):
        raise ValueError("Target condition_occurrence table must contain exactly 16 OMOP columns")
    if "condition_occurrence_id" not in {
        column.name for column in condition_table.primary_key.columns
    }:
        raise ValueError("Target condition_occurrence_id must have a uniqueness constraint")

    person_table = reflected_table(connection, target_schema, "person")
    if "person_id" not in person_table.columns:
        raise ValueError("Target PERSON table is missing person_id")

    visit_table = reflected_table(connection, target_schema, "visit_occurrence")
    if "visit_occurrence_id" not in visit_table.columns or "person_id" not in visit_table.columns:
        raise ValueError(
            "Target VISIT_OCCURRENCE table is missing visit_occurrence_id or person_id"
        )
    return condition_table, person_table, visit_table


def _process_conditions(
    connection: Connection,
    condition_table: Table,
    person_table: Table,
    visit_table: Table,
    candidates: pd.DataFrame,
    *,
    execute: bool,
) -> ConditionOccurrenceLoadResult:
    records = candidates.to_dict(orient="records")
    if not records:
        return ConditionOccurrenceLoadResult(
            input_rows=0,
            valid_rows=0,
            existing_id_conflicts=0,
            loaded_rows=0,
            dry_run=not execute,
        )

    person_ids = sorted({int(record["person_id"]) for record in records})
    missing_people = set(person_ids) - _find_ids(
        connection, person_table, "person_id", person_ids
    )
    if missing_people:
        raise ValueError("CONDITION references a person_id absent from target PERSON")

    parent_ids = sorted({int(record["visit_occurrence_id"]) for record in records})
    parents = _find_visit_parents(connection, visit_table, parent_ids)
    missing_parents = set(parent_ids) - set(parents)
    if missing_parents:
        raise ValueError(
            "CONDITION references a visit_occurrence_id absent from target VISIT_OCCURRENCE; "
            "load the parent visit first (CD-D8)"
        )
    for record in records:
        parent_person = parents[int(record["visit_occurrence_id"])]
        if parent_person is not None and int(parent_person) != int(record["person_id"]):
            raise ValueError(
                "CONDITION person_id does not match the parent visit's person in the target"
            )

    condition_ids = [int(record["condition_occurrence_id"]) for record in records]
    existing_conditions = _find_ids(
        connection, condition_table, "condition_occurrence_id", condition_ids
    )
    new_records = [
        record
        for record in records
        if int(record["condition_occurrence_id"]) not in existing_conditions
    ]
    if execute and new_records:
        connection.execute(condition_table.insert(), new_records)

    return ConditionOccurrenceLoadResult(
        input_rows=len(records),
        valid_rows=len(records),
        existing_id_conflicts=len(existing_conditions),
        loaded_rows=len(new_records) if execute else 0,
        dry_run=not execute,
    )


def _find_visit_parents(
    connection: Connection,
    visit_table: Table,
    parent_ids: Iterable[int],
) -> dict[int, int | None]:
    values = list(dict.fromkeys(int(value) for value in parent_ids))
    found: dict[int, int | None] = {}
    for offset in range(0, len(values), CONDITION_ID_QUERY_CHUNK_SIZE):
        batch = values[offset : offset + CONDITION_ID_QUERY_CHUNK_SIZE]
        rows = connection.execute(
            select(visit_table.c.visit_occurrence_id, visit_table.c.person_id).where(
                visit_table.c.visit_occurrence_id.in_(batch)
            )
        )
        for visit_id, person_id in rows:
            found[int(visit_id)] = None if person_id is None else int(person_id)
    return found


def _find_ids(
    connection: Connection,
    table: Table,
    column_name: str,
    identifiers: Iterable[int],
) -> set[int]:
    values = list(dict.fromkeys(int(value) for value in identifiers))
    existing: set[int] = set()
    for offset in range(0, len(values), CONDITION_ID_QUERY_CHUNK_SIZE):
        batch = values[offset : offset + CONDITION_ID_QUERY_CHUNK_SIZE]
        identifier_column = table.c[column_name]
        existing.update(
            int(value)
            for value in connection.execute(
                select(identifier_column).where(identifier_column.in_(batch))
            ).scalars()
        )
    return existing
