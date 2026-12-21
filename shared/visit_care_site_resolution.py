"""Read-only CS-D9 resolution of the case-level CARE_SITE unit for VISIT_OCCURRENCE.

The pipeline needs two facts the fall row alone cannot give: the attendances of the case and which
station ids are installed in the target CARE_SITE table. This module keeps that database work in one
place so every VISIT_OCCURRENCE path (aggregate dry-run, single-record load, chain runners) resolves
the case unit the same way, and never with a concept or a department fallback.
"""

from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine

from extract.postgres_utils import DEFAULT_POSTGRES_BATCH_SIZE
from extract.visit_care_site_postgres_extract import (
    DEFAULT_MAX_ATTENDANCE_ROWS,
    extract_case_attendance_units,
    fetch_care_site_reference_ids,
)
from shared.care_site_mapping import (
    VisitOccurrenceUnitRule,
    build_visit_occurrence_unit_rule,
    load_care_site_mapping_config,
)
from transform.visit_occurrence_care_site import (
    assign_case_care_site_units,
    summarize_care_site_states,
)
from transform.visit_occurrence_transform import parse_integer


CARE_SITE_RULE_MISSING_REASON = "visit_occurrence_unit_rule_not_configured"


def resolve_visit_occurrence_care_site_units(
    engine: Engine,
    *,
    case_ids: Any,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    config: dict[str, Any] | None = None,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    max_attendance_rows: int = DEFAULT_MAX_ATTENDANCE_ROWS,
) -> dict[str, Any]:
    """Return the CS-D9 assignment frame for the given cases, plus its aggregate state summary.

    ``assignments`` is None only when the configuration carries no case rule at all; that is reported
    as a reason instead of silently leaving every case unit null without explanation.
    """
    active_config = load_care_site_mapping_config() if config is None else config
    rule = build_visit_occurrence_unit_rule(active_config)
    wanted_case_ids = sorted(
        {
            parsed
            for parsed in (
                parse_integer(case_id) for case_id in (case_ids if case_ids is not None else ())
            )
            if parsed is not None
        }
    )
    if rule is None:
        return {
            "rule": None,
            "assignments": None,
            "state_summary": {},
            "reason": CARE_SITE_RULE_MISSING_REASON,
            "attendance_row_count": 0,
            "verified_unit_count": 0,
        }
    if not wanted_case_ids:
        return {
            "rule": rule,
            "assignments": assign_case_care_site_units(
                pd.DataFrame(
                    columns=[
                        rule.case_key,
                        rule.attendance_unique_key,
                        rule.unit_column,
                        rule.primary_ordering_column,
                    ]
                ),
                rule=rule,
                known_care_site_ids=frozenset(),
                case_ids=[],
            ),
            "state_summary": {},
            "reason": None,
            "attendance_row_count": 0,
            "verified_unit_count": 0,
        }

    attendance_units = extract_case_attendance_units(
        engine,
        source_schema=source_schema,
        case_ids=wanted_case_ids,
        batch_size=batch_size,
        max_attendance_rows=max_attendance_rows,
    )
    candidate_unit_ids = sorted(
        {
            parsed
            for parsed in (
                parse_integer(value) for value in attendance_units[rule.unit_column].tolist()
            )
            if parsed is not None and parsed > 0
        }
    )
    known_unit_ids = fetch_care_site_reference_ids(
        engine,
        target_schema=target_schema,
        unit_ids=candidate_unit_ids,
        batch_size=batch_size,
    )
    assignments = assign_case_care_site_units(
        attendance_units,
        rule=rule,
        known_care_site_ids=known_unit_ids,
        case_ids=wanted_case_ids,
    )
    return {
        "rule": rule,
        "assignments": assignments,
        "state_summary": summarize_care_site_states(assignments),
        "reason": None,
        "attendance_row_count": len(attendance_units),
        "verified_unit_count": len(known_unit_ids),
    }
