"""Read-only post-load validation of ONE patient across the four loaded OMOP tables.

Built 2026-12-28 after the first committed single-patient import. This module re-runs the
EXACT read phase of ``run_single_patient_omop_load`` (same shared pipelines, same approval
gates, same CD-D13 deduplication) to derive what the source implies, then compares that
against what is actually installed in the target - IDs and relationships, dates, concept
mappings, CARE_SITE references, CD-D13 group integrity and the pending/excluded reasons.

Hard rules:

* read-only: every database access goes through ``read_only_connection``; the module contains
  no INSERT/UPDATE/DELETE/MERGE statement, no loader import and no ``execute`` flag;
* no new mapping decisions: expectations are whatever the shared pipelines derive; an
  unmapped or ambiguous concept stays an expectation of the same 0/pending state - the
  validator never assigns a concept of its own;
* aggregate-only reporting: counters, field-class counters and reason names; never a patient
  identifier, source code or row value;
* existing target rows are validated functionally too (already-loaded person/visit/grandfathered
  condition rows are compared against the source-derived candidates).

Missing, additional (unexpected) and deviating rows are reported as SEPARATE counters.
"""

from datetime import date, datetime
import logging
import math
from typing import Any

import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine

from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    fetch_dataframe,
    read_only_connection,
)
from run_single_patient_omop_load import (
    CARE_SITE_RULE_DEFAULT,
    parse_integer,
    run_single_patient_omop_dry_run,
    validate_single_person_id,
)
from shared.condition_deduplication import (
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SUPERSEDED,
    apply_cd_d13_selection,
    deduplication_decision,
)
from transform.visit_detail_transform import resolve_care_site_rule
from validation.condition_occurrence_validation import validate_condition_candidates
from validation.person_validation import OMOP_PERSON_COLUMNS
from validation.visit_detail_validation import OMOP_VISIT_DETAIL_COLUMNS
from validation.visit_occurrence_validation import OMOP_VISIT_OCCURRENCE_COLUMNS
from transform.condition_occurrence_transform import OMOP_CONDITION_OCCURRENCE_COLUMNS


LOGGER = logging.getLogger("orbis_omop.single_patient_omop_validation")

STATUS_ALIGNED = "aligned"
STATUS_ATTENTION = "attention"
STATUS_ERROR = "error"

TABLE_ID_COLUMNS = {
    "person": "person_id",
    "visit_occurrence": "visit_occurrence_id",
    "visit_detail": "visit_detail_id",
    "condition_occurrence": "condition_occurrence_id",
}

TABLE_CONTRACTS = {
    "person": OMOP_PERSON_COLUMNS,
    "visit_occurrence": OMOP_VISIT_OCCURRENCE_COLUMNS,
    "visit_detail": OMOP_VISIT_DETAIL_COLUMNS,
    "condition_occurrence": OMOP_CONDITION_OCCURRENCE_COLUMNS,
}

VALUE_FIELD_CLASSES = {
    "person": {
        "concept": (
            "gender_concept_id", "race_concept_id", "ethnicity_concept_id",
            "gender_source_concept_id", "race_source_concept_id",
            "ethnicity_source_concept_id",
        ),
        "date": ("birth_datetime",),
        "year": ("year_of_birth", "month_of_birth", "day_of_birth"),
        "reference": ("location_id", "provider_id", "care_site_id"),
        "source_value": (
            "person_source_value", "gender_source_value", "race_source_value",
            "ethnicity_source_value",
        ),
    },
    "visit_occurrence": {
        "concept": (
            "visit_concept_id", "visit_type_concept_id", "visit_source_concept_id",
            "admitted_from_concept_id", "discharged_to_concept_id",
        ),
        "date": (
            "visit_start_date", "visit_start_datetime", "visit_end_date",
            "visit_end_datetime",
        ),
        "reference": ("provider_id", "care_site_id", "preceding_visit_occurrence_id"),
        "source_value": (
            "visit_source_value", "admitted_from_source_value",
            "discharged_to_source_value",
        ),
    },
    "visit_detail": {
        "concept": (
            "visit_detail_concept_id", "visit_detail_type_concept_id",
            "visit_detail_source_concept_id", "admitted_from_concept_id",
            "discharged_to_concept_id",
        ),
        "date": (
            "visit_detail_start_date", "visit_detail_start_datetime",
            "visit_detail_end_date", "visit_detail_end_datetime",
        ),
        "reference": (
            "provider_id", "care_site_id", "preceding_visit_detail_id",
            "parent_visit_detail_id", "visit_occurrence_id",
        ),
        "source_value": (
            "visit_detail_source_value", "admitted_from_source_value",
            "discharged_to_source_value",
        ),
    },
    "condition_occurrence": {
        "concept": (
            "condition_concept_id", "condition_type_concept_id",
            "condition_status_concept_id", "condition_source_concept_id",
        ),
        "date": (
            "condition_start_date", "condition_start_datetime", "condition_end_date",
            "condition_end_datetime",
        ),
        "reference": ("provider_id", "visit_occurrence_id", "visit_detail_id"),
        "source_value": ("condition_source_value", "condition_status_source_value"),
    },
}


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _normalize(field: str, value: Any) -> tuple[str, Any]:
    """Comparable (class, value) pair; unparseable values become ('unparsed', None)."""
    if _is_missing(value):
        return ("none", None)
    name = field.lower()
    if name.endswith("_datetime"):
        try:
            if isinstance(value, datetime):
                return ("datetime", value.replace(microsecond=0).isoformat())
            if isinstance(value, date):
                return ("datetime", datetime(value.year, value.month, value.day).isoformat())
            parsed = pd.Timestamp(str(value))
            return ("datetime", parsed.to_pydatetime().replace(microsecond=0).isoformat())
        except (TypeError, ValueError):
            return ("unparsed", None)
    if name.endswith("_date"):
        try:
            if isinstance(value, datetime):
                return ("date", value.date().isoformat())
            if isinstance(value, date):
                return ("date", value.isoformat())
            return ("date", pd.Timestamp(str(value)).date().isoformat())
        except (TypeError, ValueError):
            return ("unparsed", None)
    if name.endswith("_id") or name.endswith("_of_birth"):
        parsed = parse_integer(value)
        return ("integer", parsed) if parsed is not None else ("unparsed", None)
    return ("text", str(value).strip())


def _deviation_classes(expected: dict, actual: dict, *, table: str, id_column: str) -> list[str]:
    """Field-class names where the installed row deviates from the source-derived candidate."""
    classes: list[str] = []
    for field in TABLE_CONTRACTS[table]:
        if field == id_column:
            continue
        expected_pair = _normalize(field, expected.get(field))
        actual_pair = _normalize(field, actual.get(field))
        if expected_pair == actual_pair:
            continue
        if "unparsed" in (expected_pair[0], actual_pair[0]):
            classes.append("uncomparable")
        else:
            classes.append(_class_of(table, field))
    return classes


def _class_of(table: str, field: str) -> str:
    for class_name, fields in VALUE_FIELD_CLASSES[table].items():
        if field in fields:
            return class_name
    return "other"


def _rows_by_id(frame: pd.DataFrame | None, id_column: str) -> dict[int, dict]:
    if frame is None or len(frame) == 0:
        return {}
    rows: dict[int, dict] = {}
    for record in frame.to_dict(orient="records"):
        row_id = parse_integer(record.get(id_column))
        if row_id is not None:
            rows[row_id] = record
    return rows


def _read_target_rows(
    engine: Engine,
    target_schema: str,
    person_id: int,
    *,
    batch_size: int,
) -> dict[str, pd.DataFrame]:
    """The patient's ACTUAL target rows; the person probe is by ID, children by person_id."""
    frames: dict[str, pd.DataFrame] = {}
    with read_only_connection(engine) as connection:
        for table, id_column in TABLE_ID_COLUMNS.items():
            columns = ", ".join(TABLE_CONTRACTS[table])
            statement = text(
                f"SELECT {columns} FROM {target_schema}.{table} WHERE person_id = :person_id"
            )
            frames[table] = fetch_dataframe(
                connection,
                statement.bindparams(person_id=person_id),
                batch_size=batch_size,
            )
    return frames


def _care_site_existence(engine: Engine, target_schema: str, used_ids: set[int]) -> dict[str, int]:
    result = {"care_site_ids_referenced": len(used_ids), "care_site_reference_missing": 0}
    if not used_ids:
        return result
    with read_only_connection(engine) as connection:
        statement = text(
            f"SELECT care_site_id FROM {target_schema}.care_site "
            "WHERE care_site_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        present = {
            int(value)
            for value in connection.execute(
                statement, {"ids": sorted(used_ids)}
            ).scalars()
        }
    result["care_site_reference_missing"] = len(used_ids - present)
    return result


def _condition_expectation(
    collect: dict[str, Any],
    target_condition_ids: set[int],
) -> dict[str, Any]:
    """Rebuild the CD-D13 + validator view the loader was gated on; adds nothing, maps nothing."""
    candidates = collect.get("condition_candidates")
    empty = {
        "load_ready_ids": set(),
        "candidate_ids": set(),
        "verified_ids": set(),
        "nondeloadable_ids": set(),
        "group_of": {},
        "grandfathered_groups_loaded": {"grandfathered_groups": 0, "grandfathered_group_not_loaded": 0},
        "dedup": {"double_loaded_groups": 0},
    }
    if candidates is None or len(candidates) == 0:
        return empty
    config = collect["condition_config"]
    decision = deduplication_decision(config)
    # The validator's gate order matches the loader's: dedup first, then concept/date gates.
    raw_candidates = candidates.copy()
    if decision is not None and decision.enabled:
        candidates = apply_cd_d13_selection(
            candidates, decision=decision, already_loaded_keys=target_condition_ids
        )
    outcome = validate_condition_candidates(
        candidates,
        approved_concepts=collect["condition_concepts"],
        concept_lookup=collect["condition_lookup"],
    )
    # CD-D13 grandfathering can only ever EXPLAIN a row that was loadable when it was loaded.
    # The dedup-free view shows what the gates said about a row on its own merits: a row the
    # validator itself keeps pending/rejected must never sit in the target, grandfathered or not.
    raw_outcome = validate_condition_candidates(
        raw_candidates,
        approved_concepts=collect["condition_concepts"],
        concept_lookup=collect["condition_lookup"],
    )
    load_ready_ids = {
        parsed
        for parsed in (
            parse_integer(value) for value in outcome.load_ready.get(
                "condition_occurrence_id", pd.Series(dtype=object)
            ).tolist()
        )
        if parsed is not None
    }
    def _ids(frame: pd.DataFrame) -> set[int]:
        return {
            parsed
            for parsed in (
                parse_integer(value)
                for value in frame.get("condition_occurrence_id", pd.Series(dtype=object)).tolist()
            )
            if parsed is not None
        }

    candidate_ids = (
        load_ready_ids | _ids(outcome.pending) | _ids(outcome.excluded) | _ids(outcome.rejected)
    )
    grandfathering_explains = {
        candidate_id
        for candidate_id in _ids(outcome.excluded)
        if candidate_id in target_condition_ids
    }
    blocked_ids = (
        _ids(outcome.pending) | _ids(outcome.rejected) | (
            _ids(outcome.excluded) - grandfathering_explains
        )
    )
    blocked_ids |= _ids(raw_outcome.pending) | _ids(raw_outcome.rejected)
    group_of: dict[int, Any] = {}
    dedup_ids: dict[int, str] = {}
    for record in candidates.to_dict(orient="records"):
        candidate_id = parse_integer(record.get("condition_occurrence_id"))
        if candidate_id is None:
            continue
        group_of[candidate_id] = record.get("_diagnosis_key")
        state = record.get("_dedup_state")
        if state is not None and not _is_missing(state):
            dedup_ids[candidate_id] = str(state)
    superseded_ids = {
        candidate_id
        for candidate_id, state in dedup_ids.items()
        if state in {DEDUP_STATE_SUPERSEDED, DEDUP_STATE_CONFLICTING}
    }
    blocked_ids |= superseded_ids

    loaded_groups: dict[Any, int] = {}
    for loaded_id in target_condition_ids:
        key = group_of.get(loaded_id)
        if key is not None:
            loaded_groups[key] = loaded_groups.get(key, 0) + 1
    grandfathered_keys = {
        group_of.get(candidate_id)
        for candidate_id, state in dedup_ids.items()
        if state == DEDUP_STATE_GRANDFATHERED
    }
    grandfathered_keys.discard(None)
    return {
        "load_ready_ids": load_ready_ids,
        "candidate_ids": candidate_ids,
        "verified_ids": (load_ready_ids | grandfathering_explains) - blocked_ids,
        "nondeloadable_ids": blocked_ids,
        "group_of": group_of,
        "grandfathered_groups_loaded": {
            "grandfathered_groups": len(grandfathered_keys),
            "grandfathered_group_not_loaded": sum(
                1 for key in grandfathered_keys if loaded_groups.get(key, 0) == 0
            ),
        },
        "dedup": {
            "diagnosis_groups": len(loaded_groups),
            "double_loaded_groups": sum(1 for count in loaded_groups.values() if count > 1),
        },
    }


def _compare_table(
    table: str,
    expected: dict[int, dict],
    actual: dict[int, dict],
) -> dict[str, Any]:
    id_column = TABLE_ID_COLUMNS[table]
    counters: dict[str, Any] = {
        "expected": len(expected),
        "in_target": len(actual),
        "missing_from_target": 0,
        "extra_in_target": 0,
        "deviating_rows": 0,
    }
    field_classes: dict[str, int] = {}
    for row_id, expected_row in expected.items():
        if row_id not in actual:
            counters["missing_from_target"] += 1
            continue
        classes = _deviation_classes(expected_row, actual[row_id], table=table, id_column=id_column)
        if classes:
            counters["deviating_rows"] += 1
        for class_name in classes:
            key = f"{class_name}_field_mismatches"
            field_classes[key] = field_classes.get(key, 0) + 1
    counters["extra_in_target"] = len(set(actual) - set(expected))
    counters.update(field_classes)
    return counters


def _relationship_findings(
    target_frames: dict[str, pd.DataFrame],
    person_id: int,
) -> dict[str, int]:
    findings: dict[str, int] = {}
    visit_ids = {
        parse_integer(value)
        for value in target_frames["visit_occurrence"]
        .get("visit_occurrence_id", pd.Series(dtype=object))
        .tolist()
    }
    visit_ids.discard(None)
    for table in ("visit_occurrence", "visit_detail", "condition_occurrence"):
        frame = target_frames[table]
        wrong_person = 0
        for value in frame.get("person_id", pd.Series(dtype=object)).tolist():
            if parse_integer(value) != person_id:
                wrong_person += 1
        findings[f"{table}_person_reference_violations"] = wrong_person
    for table in ("visit_detail", "condition_occurrence"):
        frame = target_frames[table]
        orphans = 0
        for value in frame.get("visit_occurrence_id", pd.Series(dtype=object)).tolist():
            parent = parse_integer(value)
            if parent is not None and parent not in visit_ids:
                orphans += 1
        findings[f"{table}_parent_visit_violations"] = orphans
    return findings


def validate_single_patient_omop(
    engine: Engine,
    person_id: object,
    *,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    as_of: date | None = None,
    visit_rules: Any | None = None,
    approved_detail_concepts: Any | None = None,
    condition_config: dict | None = None,
    concept_lookup: Any | None = None,
    condition_resolver: Any | None = None,
    condition_frames: tuple | None = None,
    catalog_years: dict[int, int] | None = None,
    title_states: dict[tuple[str, int], str] | None = None,
) -> dict[str, Any]:
    """Read-only source-to-target validation of ONE patient; aggregate report, no writes."""
    pid = validate_single_person_id(person_id)
    care_site_rule = resolve_care_site_rule(care_site_rule)
    collect: dict[str, Any] = {}
    dry_run = run_single_patient_omop_dry_run(
        engine,
        pid,
        source_schema=source_schema,
        target_schema=target_schema,
        batch_size=batch_size,
        care_site_rule=care_site_rule,
        as_of=as_of,
        visit_rules=visit_rules,
        approved_detail_concepts=approved_detail_concepts,
        condition_config=condition_config,
        concept_lookup=concept_lookup,
        condition_resolver=condition_resolver,
        condition_frames=condition_frames,
        catalog_years=catalog_years,
        title_states=title_states,
        collect=collect,
    )
    validation: dict[str, Any] = {
        "status": STATUS_ALIGNED,
        "stage_errors": dict(dry_run.get("stage_errors") or {}),
        "tables": {},
        "deduplication": dict(dry_run.get("deduplication") or {}),
    }
    if validation["stage_errors"]:
        validation["status"] = STATUS_ERROR
        LOGGER.error(
            "SINGLE_PATIENT VALIDATE result=error (read-phase stages failed: %s)",
            ", ".join(sorted(validation["stage_errors"])),
        )
        dry_run["validation"] = validation
        return dry_run

    target_frames = _read_target_rows(engine, target_schema, pid, batch_size=batch_size)
    target_ids = {
        table: {
            parsed
            for parsed in (
                parse_integer(value)
                for value in target_frames[table]
                .get(id_column, pd.Series(dtype=object))
                .tolist()
            )
            if parsed is not None
        }
        for table, id_column in TABLE_ID_COLUMNS.items()
    }

    person_frame = collect.get("person_frame")
    expected = {
        "person": _rows_by_id(person_frame, "person_id") if person_frame is not None else {},
        "visit_occurrence": _rows_by_id(collect.get("visit_frame"), "visit_occurrence_id"),
        "visit_detail": _rows_by_id(collect.get("detail_frame"), "visit_detail_id"),
    }
    condition = _condition_expectation(collect, target_ids["condition_occurrence"])
    condition_expected = _rows_by_id(
        collect.get("condition_candidates"), "condition_occurrence_id"
    )
    condition_expected = {
        row_id: row
        for row_id, row in condition_expected.items()
        if row_id in condition["verified_ids"]
    }
    expected["condition_occurrence"] = condition_expected

    tables = validation["tables"]
    for table, id_column in TABLE_ID_COLUMNS.items():
        actual = _rows_by_id(target_frames[table], id_column)
        counters = _compare_table(table, expected[table], actual)
        if table == "condition_occurrence":
            counters["missing_from_target"] = len(
                condition["load_ready_ids"] - target_ids[table]
            )
            # a target row that IS a known (even blocked) candidate is a violation or a
            # grandfathering finding - "extra" is reserved for unknown provenance
            counters["extra_in_target"] = len(
                target_ids[table] - condition["candidate_ids"] - set(expected[table])
            )
        tables[table] = counters

    violations: dict[str, int] = {}
    for table in TABLE_ID_COLUMNS:
        blocked = condition["nondeloadable_ids"] if table == "condition_occurrence" else set()
        blocked_in_target = blocked & target_ids[table]
        violations[f"{table}_nonloadable_in_target"] = len(blocked_in_target)
    violations.update(_relationship_findings(target_frames, pid))

    used_care_site_ids: set[int] = set()
    for table in ("person", "visit_occurrence", "visit_detail", "condition_occurrence"):
        for value in target_frames[table].get("care_site_id", pd.Series(dtype=object)).tolist():
            care_site_id = parse_integer(value)
            if care_site_id is not None:
                used_care_site_ids.add(care_site_id)
    care_site = _care_site_existence(engine, target_schema, used_care_site_ids)

    validation["violations"] = violations
    validation["care_site"] = care_site
    validation["deduplication"].update(condition["dedup"])
    validation["grandfathering"] = condition["grandfathered_groups_loaded"]

    findings = 0
    for counters in tables.values():
        findings += int(counters.get("missing_from_target", 0))
        findings += int(counters.get("extra_in_target", 0))
        findings += int(counters.get("deviating_rows", 0))
        findings += int(counters.get("uncomparable_field_mismatches", 0))
    findings += sum(violations.values())
    findings += int(care_site.get("care_site_reference_missing", 0))
    findings += int(condition["dedup"].get("double_loaded_groups", 0))
    if validation["status"] == STATUS_ALIGNED:
        validation["status"] = STATUS_ATTENTION if findings else STATUS_ALIGNED
    validation["findings"] = findings

    LOGGER.info(
        "SINGLE_PATIENT VALIDATE scope: cases_found=%d attendances_found=%d classifications_found=%d",
        dry_run["scope"]["cases_found"],
        dry_run["scope"]["attendances_found"],
        dry_run["scope"]["classifications_found"],
    )
    for table, counters in tables.items():
        detail = " ".join(f"{key}={value}" for key, value in sorted(counters.items()))
        LOGGER.info("SINGLE_PATIENT VALIDATE table=%s %s", table, detail)
    violation_line = " ".join(f"{key}={value}" for key, value in sorted(violations.items()))
    LOGGER.info(
        "SINGLE_PATIENT VALIDATE care_site care_site_ids_referenced=%d care_site_reference_missing=%d",
        care_site["care_site_ids_referenced"],
        care_site["care_site_reference_missing"],
    )
    LOGGER.info(
        "SINGLE_PATIENT VALIDATE integrity %s double_loaded_groups=%d "
        "grandfathered_groups=%d grandfathered_group_not_loaded=%d",
        violation_line,
        condition["dedup"]["double_loaded_groups"],
        condition["grandfathered_groups_loaded"]["grandfathered_groups"],
        condition["grandfathered_groups_loaded"]["grandfathered_group_not_loaded"],
    )
    LOGGER.info(
        "SINGLE_PATIENT VALIDATE result=%s findings=%d",
        validation["status"],
        findings,
    )
    dry_run["validation"] = validation
    return dry_run
