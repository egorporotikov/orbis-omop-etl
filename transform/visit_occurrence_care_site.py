"""CS-D9 case-level CARE_SITE selection: the first valid station of the hospital case.

The selection is deliberately a pure function over extracted attendance rows so it can be tested
without a database. A station is valid only when it is a positive signed 32-bit integer **and** the
target CARE_SITE table actually holds that ``care_site_id`` (CS-D4 identity verification). Candidates
that fail are skipped in the configured order, and a case without any valid station stays null; the
code never invents a reference and never falls back to the department level.
"""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

import pandas as pd

from shared.care_site_mapping import VisitOccurrenceUnitRule
from transform.visit_occurrence_transform import (
    CARE_SITE_STATE_NOT_RESOLVED,
    is_omop_integer,
    parse_integer,
    parse_source_datetime,
)


CARE_SITE_STATE_ASSIGNED = "first_valid_station"
CARE_SITE_STATE_NO_ATTENDANCES = "no_attendance_rows"
CARE_SITE_STATE_NO_STATION = "no_station_on_attendances"
CARE_SITE_STATE_NEGATIVE_PLACEHOLDER = "negative_station_placeholder"
CARE_SITE_STATE_ABSENT_IN_TARGET = "station_absent_in_target"
CARE_SITE_STATE_OUT_OF_RANGE = "station_out_of_range"
CARE_SITE_STATE_TARGET_UNVERIFIED = "target_reference_unverified"
CARE_SITE_STATE_NAMES = (
    CARE_SITE_STATE_ASSIGNED,
    CARE_SITE_STATE_NO_ATTENDANCES,
    CARE_SITE_STATE_NO_STATION,
    CARE_SITE_STATE_NEGATIVE_PLACEHOLDER,
    CARE_SITE_STATE_ABSENT_IN_TARGET,
    CARE_SITE_STATE_OUT_OF_RANGE,
    CARE_SITE_STATE_TARGET_UNVERIFIED,
    CARE_SITE_STATE_NOT_RESOLVED,
)

ATTENDANCE_ASSIGNMENT_COLUMNS = (
    "fallid",
    "care_site_id",
    "care_site_state",
    "attendance_count",
    "station_candidate_count",
    "skipped_negative_station_count",
    "skipped_absent_station_count",
    "skipped_out_of_range_station_count",
    "missing_start_count",
)


def _parse_start(value: Any) -> pd.Timestamp | None:
    """Parse an attendance start; a timezone-aware value is not usable for the case order."""
    if value is None or (not isinstance(value, (str, bytes)) and pd.isna(value)):
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        timestamp = value if isinstance(value, pd.Timestamp) else pd.Timestamp(value)
        return None if timestamp.tzinfo is not None else timestamp
    return parse_source_datetime(value)


def _sort_key(start: pd.Timestamp | None, attendance_id: int | None) -> tuple[int, Any, int]:
    """Total, reproducible order: start first (missing last), then the attendance primary key."""
    attendance_sort_key = attendance_id if attendance_id is not None else 0
    if start is None:
        return (1, pd.Timestamp.max, attendance_sort_key)
    return (0, start, attendance_sort_key)


def assign_case_care_site_units(
    attendance_units: pd.DataFrame,
    *,
    rule: VisitOccurrenceUnitRule,
    known_care_site_ids: frozenset[int] | None,
    case_ids: Any = None,
) -> pd.DataFrame:
    """Pick the first valid station per case, following the configured rule.

    ``known_care_site_ids`` must be the target CARE_SITE ids the caller actually verified. Without
    them nothing is assigned: CS-D4 makes identity verification mandatory, so an unverified candidate
    stays null instead of becoming a guessed reference.
    """
    required = {
        rule.case_key,
        rule.attendance_unique_key,
        rule.unit_column,
        rule.primary_ordering_column,
    }
    missing = sorted(required - set(attendance_units.columns))
    if missing:
        raise ValueError(
            "case attendance units are missing required columns: " + ", ".join(missing)
        )

    grouped: dict[int, list[dict[str, Any]]] = {}
    records = attendance_units.reset_index(drop=True).to_dict(orient="records")
    for record in records:
        case_id = parse_integer(record.get(rule.case_key))
        if case_id is None:
            continue
        grouped.setdefault(case_id, []).append(record)

    wanted_case_ids: list[int] = []
    if case_ids is not None:
        wanted_case_ids = sorted(
            {
                parsed
                for parsed in (parse_integer(case_id) for case_id in case_ids)
                if parsed is not None
            }
        )
    else:
        wanted_case_ids = sorted(grouped)

    assignments: list[dict[str, Any]] = []
    for case_id in wanted_case_ids:
        assignments.append(
            _assign_one_case(
                case_id,
                grouped.get(case_id, []),
                rule=rule,
                known_care_site_ids=known_care_site_ids,
            )
        )
    return pd.DataFrame(
        assignments, columns=pd.Index(ATTENDANCE_ASSIGNMENT_COLUMNS), dtype=object
    )


def _assign_one_case(
    case_id: int,
    attendances: list[Mapping[str, Any]],
    *,
    rule: VisitOccurrenceUnitRule,
    known_care_site_ids: frozenset[int] | None,
) -> dict[str, Any]:
    ordered = sorted(
        (
            {
                "attendance_id": parse_integer(record.get(rule.attendance_unique_key)),
                "start": _parse_start(record.get(rule.primary_ordering_column)),
                "unit": parse_integer(record.get(rule.unit_column)),
                "unit_raw": record.get(rule.unit_column),
            }
            for record in attendances
        ),
        key=lambda item: _sort_key(item["start"], item["attendance_id"]),
    )
    missing_start_count = sum(1 for item in ordered if item["start"] is None)
    station_items = [item for item in ordered if item["unit_raw"] is not None]
    station_items = [
        item for item in station_items if not pd.isna(item["unit_raw"])
    ]
    negative_count = 0
    absent_count = 0
    out_of_range_count = 0
    blocking_state: str | None = None

    for item in station_items:
        unit_id = item["unit"]
        if unit_id is None or not is_omop_integer(unit_id):
            out_of_range_count += 1
            blocking_state = blocking_state or CARE_SITE_STATE_OUT_OF_RANGE
        elif unit_id <= 0:
            negative_count += 1
            blocking_state = blocking_state or CARE_SITE_STATE_NEGATIVE_PLACEHOLDER
        elif known_care_site_ids is None:
            blocking_state = CARE_SITE_STATE_TARGET_UNVERIFIED
            break
        elif unit_id not in known_care_site_ids:
            absent_count += 1
            blocking_state = blocking_state or CARE_SITE_STATE_ABSENT_IN_TARGET
        else:
            return {
                "fallid": case_id,
                "care_site_id": unit_id,
                "care_site_state": CARE_SITE_STATE_ASSIGNED,
                "attendance_count": len(ordered),
                "station_candidate_count": len(station_items),
                "skipped_negative_station_count": negative_count,
                "skipped_absent_station_count": absent_count,
                "skipped_out_of_range_station_count": out_of_range_count,
                "missing_start_count": missing_start_count,
            }

    if not ordered:
        state = CARE_SITE_STATE_NO_ATTENDANCES
    elif not station_items:
        state = CARE_SITE_STATE_NO_STATION
    elif blocking_state == CARE_SITE_STATE_TARGET_UNVERIFIED:
        state = CARE_SITE_STATE_TARGET_UNVERIFIED
    elif blocking_state is not None:
        state = blocking_state
    else:
        state = CARE_SITE_STATE_NO_STATION
    return {
        "fallid": case_id,
        "care_site_id": pd.NA,
        "care_site_state": state,
        "attendance_count": len(ordered),
        "station_candidate_count": len(station_items),
        "skipped_negative_station_count": negative_count,
        "skipped_absent_station_count": absent_count,
        "skipped_out_of_range_station_count": out_of_range_count,
        "missing_start_count": missing_start_count,
    }


def summarize_care_site_states(assignments: pd.DataFrame) -> dict[str, int]:
    """Aggregate-only count of the case CARE_SITE states; never a per-record report."""
    if assignments.empty:
        return {}
    counts = assignments["care_site_state"].value_counts()
    return {str(state): int(count) for state, count in counts.items()}
