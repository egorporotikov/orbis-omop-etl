"""Validated, transactional loading for OMOP VISIT_DETAIL DataFrames."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import pandas as pd
from sqlalchemy import Table, select
from sqlalchemy.engine import Connection, Engine

from extract.postgres_utils import read_only_connection
from shared.table_reflection import reflected_table
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.vocabulary_repository import VocabularyRepository
from transform.visit_detail_transform import OMOP_VISIT_DETAIL_COLUMNS
from transform.visit_occurrence_transform import (
    OMOP_INTEGER_MAX,
    OMOP_INTEGER_MIN,
)


VISIT_DETAIL_INTEGER_COLUMNS = (
    "visit_detail_id",
    "person_id",
    "visit_detail_concept_id",
    "visit_detail_type_concept_id",
    "provider_id",
    "care_site_id",
    "visit_detail_source_concept_id",
    "admitted_from_concept_id",
    "discharged_to_concept_id",
    "preceding_visit_detail_id",
    "parent_visit_detail_id",
    "visit_occurrence_id",
)
VISIT_DETAIL_REQUIRED_COLUMNS = {
    "visit_detail_id",
    "person_id",
    "visit_detail_concept_id",
    "visit_detail_start_date",
    "visit_detail_end_date",
    "visit_detail_type_concept_id",
    "visit_occurrence_id",
}
VISIT_DETAIL_DATE_COLUMNS = {"visit_detail_start_date", "visit_detail_end_date"}
VISIT_DETAIL_DATETIME_COLUMNS = {
    "visit_detail_start_datetime",
    "visit_detail_end_datetime",
}
VISIT_DETAIL_STRING_COLUMNS = {
    "visit_detail_source_value",
    "admitted_from_source_value",
    "discharged_to_source_value",
}
VISIT_DETAIL_CONCEPT_COLUMNS = {
    "visit_detail_concept_id": ("Visit", True),
    "visit_detail_type_concept_id": ("Type Concept", True),
}
EXISTING_ID_QUERY_CHUNK_SIZE = 1000


@dataclass(frozen=True)
class VisitDetailLoadResult:
    """Aggregate outcome of a VISIT_DETAIL dry-run or load."""

    input_rows: int
    valid_rows: int
    existing_id_conflicts: int
    loaded_rows: int
    dry_run: bool


def load_visit_detail(
    engine: Engine,
    details: pd.DataFrame,
    *,
    target_schema: str = "dev_omop",
    execute: bool = False,
    connection: Connection | None = None,
) -> VisitDetailLoadResult:
    """Validate details, check references, and insert new IDs in one transaction.

    ``connection`` runs this loader inside an externally owned transaction (single-patient
    write mode): every guard stays on the same code path, but commit/rollback belong to the
    caller. ``None`` keeps the loader's own transaction, unchanged.
    """
    normalized = _normalize_visit_detail_dataframe(details)
    _validate_vocabulary_concepts(engine, normalized, target_schema)

    if connection is not None:
        tables = _reflect_target_tables(connection, target_schema)
        return _process_details(
            connection,
            *tables,
            normalized,
            target_schema=target_schema,
            execute=execute,
        )

    if execute:
        with engine.begin() as connection:
            tables = _reflect_target_tables(connection, target_schema)
            return _process_details(
                connection,
                *tables,
                normalized,
                target_schema=target_schema,
                execute=True,
            )

    with read_only_connection(engine) as connection:
        tables = _reflect_target_tables(connection, target_schema)
        return _process_details(
            connection,
            *tables,
            normalized,
            target_schema=target_schema,
            execute=False,
        )


def _normalize_visit_detail_dataframe(details: pd.DataFrame) -> pd.DataFrame:
    columns = list(details.columns)
    if any(not isinstance(column, str) for column in columns):
        raise ValueError("VISIT_DETAIL column names must be strings")
    if len(columns) != len(set(columns)):
        raise ValueError("VISIT_DETAIL must not contain duplicate column names")
    missing = sorted(set(OMOP_VISIT_DETAIL_COLUMNS) - set(columns))
    extra = sorted(set(columns) - set(OMOP_VISIT_DETAIL_COLUMNS))
    if missing:
        raise ValueError("VISIT_DETAIL input is missing required columns")
    if extra:
        raise ValueError("VISIT_DETAIL input contains unexpected columns")

    normalized_records: list[dict[str, object]] = []
    normalized_ids: list[int] = []
    for record in details.loc[:, OMOP_VISIT_DETAIL_COLUMNS].to_dict(orient="records"):
        cleaned: dict[str, object] = {}
        for column in OMOP_VISIT_DETAIL_COLUMNS:
            value = record[column]
            if column in VISIT_DETAIL_INTEGER_COLUMNS:
                value = _normalize_integer(value, column)
                if column in VISIT_DETAIL_REQUIRED_COLUMNS and value is None:
                    raise ValueError("VISIT_DETAIL required integer field is null")
                if column == "visit_detail_id":
                    normalized_ids.append(value)
            elif column in VISIT_DETAIL_DATE_COLUMNS:
                value = _normalize_temporal(value, column, date_only=True)
                if column in VISIT_DETAIL_REQUIRED_COLUMNS and value is None:
                    raise ValueError(f"VISIT_DETAIL {column} is required")
            elif column in VISIT_DETAIL_DATETIME_COLUMNS:
                value = _normalize_temporal(value, column, date_only=False)
            elif column in VISIT_DETAIL_STRING_COLUMNS:
                if _is_missing(value):
                    value = None
                elif not isinstance(value, str):
                    raise ValueError(f"VISIT_DETAIL {column} must be text")
            elif _is_missing(value):
                value = None
            cleaned[column] = value
        normalized_records.append(cleaned)

    if len(normalized_ids) != len(set(normalized_ids)):
        raise ValueError("VISIT_DETAIL visit_detail_id values must be unique")

    normalized = pd.DataFrame(normalized_records, columns=OMOP_VISIT_DETAIL_COLUMNS)
    for row in normalized.to_dict(orient="records"):
        start_date = row["visit_detail_start_date"]
        end_date = row["visit_detail_end_date"]
        if start_date is not None and end_date is not None and end_date < start_date:
            raise ValueError("VISIT_DETAIL visit_detail_end_date precedes visit_detail_start_date")
        start_datetime = row["visit_detail_start_datetime"]
        end_datetime = row["visit_detail_end_datetime"]
        if (
            start_datetime is not None
            and end_datetime is not None
            and end_datetime < start_datetime
        ):
            raise ValueError(
                "VISIT_DETAIL visit_detail_end_datetime precedes visit_detail_start_datetime"
            )
    return normalized


def _normalize_integer(value: object, column: str) -> int | None:
    if _is_missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"VISIT_DETAIL {column} must be an integer")
    try:
        numeric_value = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"VISIT_DETAIL {column} must be an integer") from None
    if not numeric_value.is_finite() or numeric_value != numeric_value.to_integral_value():
        raise ValueError(f"VISIT_DETAIL {column} must be an integer")
    integer_value = int(numeric_value)
    if not OMOP_INTEGER_MIN <= integer_value <= OMOP_INTEGER_MAX:
        raise ValueError(f"VISIT_DETAIL {column} is outside the signed 32-bit integer range")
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
        raise ValueError(f"VISIT_DETAIL {column} is invalid") from None
    if pd.isna(timestamp) or timestamp.tzinfo is not None:
        raise ValueError(f"VISIT_DETAIL {column} is invalid")
    return timestamp.date() if date_only else timestamp.to_pydatetime()


def _is_missing(value: object) -> bool:
    if value is None or value is pd.NA or value is pd.NaT:
        return True
    missing = pd.isna(value)
    return bool(missing) if isinstance(missing, bool) else False


def _validate_vocabulary_concepts(
    engine: Engine,
    details: pd.DataFrame,
    target_schema: str,
) -> None:
    concept_ids = sorted(
        {
            int(value)
            for column in VISIT_DETAIL_CONCEPT_COLUMNS
            for value in details[column].dropna().tolist()
        }
    )
    if not concept_ids:
        return
    lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    concepts = lookup.lookup_by_ids(concept_ids)
    today = date.today()
    for row in details.to_dict(orient="records"):
        for column, (expected_domain, requires_standard) in VISIT_DETAIL_CONCEPT_COLUMNS.items():
            concept_id = row[column]
            if concept_id == 0:
                raise ValueError(
                    f"VISIT_DETAIL {column} must carry an approved concept, not 0"
                )
            concept = concepts.get(concept_id)
            if (
                concept is None
                or concept.invalid_reason is not None
                or concept.valid_start_date is None
                or concept.valid_end_date is None
                or concept.valid_start_date > today
                or concept.valid_end_date < today
            ):
                raise ValueError(
                    "VISIT_DETAIL concept is not currently valid in the installed Vocabulary"
                )
            if concept.domain_id != expected_domain:
                raise ValueError(f"VISIT_DETAIL {column} is not a {expected_domain} concept")
            if requires_standard and concept.standard_concept != "S":
                raise ValueError(f"VISIT_DETAIL {column} is not a standard concept")


def _reflect_target_tables(
    connection: Connection,
    target_schema: str,
) -> tuple[Table, Table, Table]:
    detail_table = reflected_table(connection, target_schema, "visit_detail")
    if set(detail_table.columns.keys()) != set(OMOP_VISIT_DETAIL_COLUMNS):
        raise ValueError("Target visit_detail table must contain exactly 19 OMOP columns")
    if "visit_detail_id" not in {
        column.name for column in detail_table.primary_key.columns
    }:
        raise ValueError("Target visit_detail_id must have a uniqueness constraint")

    person_table = reflected_table(connection, target_schema, "person")
    if "person_id" not in person_table.columns:
        raise ValueError("Target PERSON table is missing person_id")

    visit_table = reflected_table(connection, target_schema, "visit_occurrence")
    if "visit_occurrence_id" not in visit_table.columns:
        raise ValueError("Target VISIT_OCCURRENCE table is missing visit_occurrence_id")
    return detail_table, person_table, visit_table


def _process_details(
    connection: Connection,
    detail_table: Table,
    person_table: Table,
    visit_table: Table,
    details: pd.DataFrame,
    *,
    target_schema: str,
    execute: bool,
) -> VisitDetailLoadResult:
    records = details.to_dict(orient="records")
    if not records:
        return VisitDetailLoadResult(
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
        raise ValueError("VISIT_DETAIL references a person_id absent from target PERSON")

    parent_ids = sorted({int(record["visit_occurrence_id"]) for record in records})
    missing_parents = set(parent_ids) - _find_ids(
        connection, visit_table, "visit_occurrence_id", parent_ids
    )
    if missing_parents:
        raise ValueError(
            "VISIT_DETAIL references a visit_occurrence_id absent from target "
            "VISIT_OCCURRENCE; load the parent visit first"
        )

    care_site_ids = sorted(
        {
            int(record["care_site_id"])
            for record in records
            if record["care_site_id"] is not None
        }
    )
    if care_site_ids:
        care_site_table = reflected_table(connection, target_schema, "care_site")
        if "care_site_id" not in care_site_table.columns:
            raise ValueError("Target CARE_SITE table is missing care_site_id")
        missing_care_sites = set(care_site_ids) - _find_ids(
            connection, care_site_table, "care_site_id", care_site_ids
        )
        if missing_care_sites:
            raise ValueError(
                "VISIT_DETAIL references a care_site_id absent from target CARE_SITE"
            )

    detail_ids = [int(record["visit_detail_id"]) for record in records]
    existing_details = _find_ids(
        connection, detail_table, "visit_detail_id", detail_ids
    )
    new_records = [
        record
        for record in records
        if int(record["visit_detail_id"]) not in existing_details
    ]
    if execute and new_records:
        connection.execute(detail_table.insert(), new_records)

    return VisitDetailLoadResult(
        input_rows=len(records),
        valid_rows=len(records),
        existing_id_conflicts=len(existing_details),
        loaded_rows=len(new_records) if execute else 0,
        dry_run=not execute,
    )


def _find_ids(
    connection: Connection,
    table: Table,
    column_name: str,
    identifiers: Iterable[int],
) -> set[int]:
    values = list(dict.fromkeys(identifiers))
    existing: set[int] = set()
    for offset in range(0, len(values), EXISTING_ID_QUERY_CHUNK_SIZE):
        batch = values[offset : offset + EXISTING_ID_QUERY_CHUNK_SIZE]
        identifier_column = table.c[column_name]
        existing.update(
            int(value)
            for value in connection.execute(
                select(identifier_column).where(identifier_column.in_(batch))
            ).scalars()
        )
    return existing
