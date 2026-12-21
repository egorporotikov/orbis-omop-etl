"""Transformation helpers for the OMOP VISIT_OCCURRENCE table."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any

import pandas as pd

from extract.visit_occurrence_csv_extract import (
    FALL_SOURCE_COLUMNS,
    FALL_STATUS_SOURCE_COLUMNS,
)


OMOP_VISIT_OCCURRENCE_COLUMNS = (
    "visit_occurrence_id",
    "person_id",
    "visit_concept_id",
    "visit_start_date",
    "visit_start_datetime",
    "visit_end_date",
    "visit_end_datetime",
    "visit_type_concept_id",
    "provider_id",
    "care_site_id",
    "visit_source_value",
    "visit_source_concept_id",
    "admitted_from_concept_id",
    "admitted_from_source_value",
    "discharged_to_concept_id",
    "discharged_to_source_value",
    "preceding_visit_occurrence_id",
)

OMOP_INTEGER_MIN = -(2**31)
OMOP_INTEGER_MAX = 2**31 - 1

# CS-D9 case unit states. This one is the transform's own: the case units were never extracted, so
# nothing was resolved and care_site_id stays null.
CARE_SITE_STATE_NOT_RESOLVED = "case_units_not_extracted"


@dataclass(frozen=True)
class ApprovedVisitConceptRules:
    """Reviewer-approved VISIT concept assignment rules.

    An instance exists only after an approved mapping config resolved against the installed
    vocabulary; there is no default concept id anywhere in this module. ``classification_precedence``
    is the reviewed order in which multiple approved statuses resolve to one concept.
    """

    visit_concept_by_status_code: Mapping[int, int]
    visit_type_concept_id: int
    classification_precedence: tuple[int, ...]
    approved_by: str
    approved_at: date
    provenance: str
    vocabulary_verified: bool

    def __post_init__(self) -> None:
        mapping = dict(self.visit_concept_by_status_code)
        if not mapping:
            raise ValueError("approved VISIT concept rules require at least one status code")
        for status_code, concept_id in mapping.items():
            if not is_omop_integer(status_code):
                raise ValueError("approved VISIT status codes must be signed 32-bit integers")
            if not is_omop_integer(concept_id):
                raise ValueError("approved VISIT concept ids must be signed 32-bit integers")
        if not is_omop_integer(self.visit_type_concept_id):
            raise ValueError("approved visit_type_concept_id must be a signed 32-bit integer")
        precedence = tuple(self.classification_precedence)
        if not precedence:
            raise ValueError("approved VISIT concept rules require a classification precedence")
        if len(set(precedence)) != len(precedence):
            raise ValueError("classification precedence must not repeat a status code")
        if set(precedence) != set(mapping):
            raise ValueError(
                "classification precedence must cover exactly the approved status codes"
            )
        if not str(self.approved_by).strip():
            raise ValueError("approved VISIT concept rules require a reviewer identity")
        if not str(self.provenance).strip():
            raise ValueError("approved VISIT concept rules require provenance")
        if not isinstance(self.approved_at, date):
            raise ValueError("approved VISIT concept rules require a review date")
        object.__setattr__(self, "visit_concept_by_status_code", MappingProxyType(mapping))
        object.__setattr__(self, "classification_precedence", precedence)

    @property
    def approved_status_codes(self) -> frozenset[int]:
        return frozenset(self.visit_concept_by_status_code)

    def classify(self, status_ids: Iterable[int]) -> int | None:
        """Concept for the first approved status in reviewed precedence, else ``None``."""
        present = set(status_ids)
        for status_code in self.classification_precedence:
            if status_code in present:
                return self.visit_concept_by_status_code[status_code]
        return None


_CANDIDATE_METADATA_COLUMNS = (
    "_source_record_number",
    "_fallid_raw",
    "_persnr_raw",
    "_aufndat_raw",
    "_entldat_raw",
    "_falltyp_raw",
    "_fallid_integer",
    "_person_id_integer",
    "_falltyp_integer",
    "_start_datetime_raw",
    "_end_datetime_raw",
    "_start_datetime",
    "_end_datetime",
    "_status_ids",
    "_matched_status_count",
    "_concept_rules_applied",
    "_care_site_state",
    "_care_site_attendance_count",
    "_care_site_skipped_negative_station_count",
    "_care_site_skipped_absent_station_count",
)


def parse_integer(value: Any) -> int | None:
    """Parse an integer-valued source field without rounding fractional values."""
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        numeric_value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not numeric_value.is_finite() or numeric_value != numeric_value.to_integral_value():
        return None
    return int(numeric_value)


def is_omop_integer(value: int | None) -> bool:
    """Return whether a parsed value fits a standard signed OMOP INTEGER."""
    return value is not None and OMOP_INTEGER_MIN <= value <= OMOP_INTEGER_MAX


def parse_source_datetime(value: Any) -> pd.Timestamp | None:
    """Parse an ORBIS timestamp using the PERSON pipeline's day-first convention."""
    if value is None or pd.isna(value) or not str(value).strip():
        return None
    parsed = pd.to_datetime(value, format="mixed", dayfirst=True, errors="coerce")
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed)


def source_text(value: Any) -> str | None:
    """Return a source value as text, preserving its original formatting."""
    if value is None or pd.isna(value):
        return None
    return str(value)


def _require_columns(frame: pd.DataFrame, required: tuple[str, ...], source_name: str) -> None:
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(
            f"{source_name} data is missing required columns: {', '.join(missing)}"
        )


def transform_visit_occurrence(
    falls: pd.DataFrame,
    fall_statuses: pd.DataFrame,
    *,
    rules: ApprovedVisitConceptRules | None = None,
    care_site_assignments: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build one transformed candidate per fall and aggregate status rows by fallid.

    Concepts come from ``rules`` only. Without rules every candidate keeps a null
    ``visit_concept_id`` and ``visit_type_concept_id``; no concept id is defaulted.

    ``care_site_assignments`` carries the CS-D9 case-level station selection. Without it every
    candidate keeps a null ``care_site_id`` with state ``case_units_not_extracted``: the case unit is
    never guessed from another source column.
    """
    _require_columns(falls, FALL_SOURCE_COLUMNS, "fall")
    _require_columns(fall_statuses, FALL_STATUS_SOURCE_COLUMNS, "fall_status")

    assignments_by_fallid: dict[int, dict[str, Any]] = {}
    if care_site_assignments is not None:
        missing = {"fallid", "care_site_id", "care_site_state"} - set(
            care_site_assignments.columns
        )
        if missing:
            raise ValueError(
                "VISIT_OCCURRENCE care site assignments are missing columns: "
                + ", ".join(sorted(missing))
            )
        for record in care_site_assignments.to_dict(orient="records"):
            fall_id = parse_integer(record["fallid"])
            if fall_id is not None:
                assignments_by_fallid[fall_id] = record

    def care_site_for(
        fall_id: int | None,
    ) -> tuple[Any, str, int, int, int]:
        """Return the CS-D9 case unit for a fall, or null plus the reason it stayed null."""
        assignment = assignments_by_fallid.get(fall_id) if fall_id is not None else None
        if assignment is None:
            return pd.NA, CARE_SITE_STATE_NOT_RESOLVED, 0, 0, 0
        selected = parse_integer(assignment.get("care_site_id"))
        return (
            selected if selected is not None else pd.NA,
            str(assignment.get("care_site_state")),
            int(assignment.get("attendance_count") or 0),
            int(assignment.get("skipped_negative_station_count") or 0),
            int(assignment.get("skipped_absent_station_count") or 0),
        )

    fall_records = falls.reset_index(drop=True).to_dict(orient="records")
    parsed_fall_ids = [parse_integer(record["fallid"]) for record in fall_records]
    source_fall_ids = {fall_id for fall_id in parsed_fall_ids if fall_id is not None}

    status_records: list[dict[str, Any]] = []
    statuses_by_fallid: dict[int, list[dict[str, Any]]] = {}
    status_source_records = fall_statuses.reset_index(drop=True).to_dict(orient="records")
    for position, record in enumerate(status_source_records):
        fall_id = parse_integer(record["fallid"])
        status_id = parse_integer(record["fallstatusid"])
        status_record = {
            "record_number": position + 1,
            "fallid": source_text(record["fallid"]),
            "fallstatusid": source_text(record["fallstatusid"]),
            "_fallid_integer": fall_id,
            "_fallstatusid_integer": status_id,
            "_matches_fall": fall_id is not None and fall_id in source_fall_ids,
        }
        status_records.append(status_record)
        if fall_id is not None:
            statuses_by_fallid.setdefault(fall_id, []).append(status_record)

    candidates: list[dict[str, Any]] = []
    for position, record in enumerate(fall_records):
        fall_id = parsed_fall_ids[position]
        person_id = parse_integer(record["persnr"])
        fall_type = parse_integer(record["falltyp"])
        start_datetime = parse_source_datetime(record["aufndat"])
        end_datetime = parse_source_datetime(record["entldat"])
        matched_statuses = statuses_by_fallid.get(fall_id, []) if fall_id is not None else []
        status_ids = tuple(
            sorted(
                {
                    status["_fallstatusid_integer"]
                    for status in matched_statuses
                    if is_omop_integer(status["_fallstatusid_integer"])
                }
            )
        )

        visit_concept_id = rules.classify(status_ids) if rules is not None else pd.NA
        visit_type_concept_id = rules.visit_type_concept_id if rules is not None else pd.NA
        (
            care_site_id,
            care_site_state,
            care_site_attendance_count,
            care_site_skipped_negative,
            care_site_skipped_absent,
        ) = care_site_for(fall_id)
        candidates.append(
            {
                "visit_occurrence_id": fall_id,
                "person_id": person_id,
                "visit_concept_id": visit_concept_id,
                "visit_start_date": (
                    start_datetime.date() if start_datetime is not None else pd.NaT
                ),
                "visit_start_datetime": start_datetime,
                "visit_end_date": (
                    end_datetime.date() if end_datetime is not None else pd.NaT
                ),
                "visit_end_datetime": end_datetime,
                "visit_type_concept_id": visit_type_concept_id,
                "provider_id": pd.NA,
                "care_site_id": care_site_id,
                "visit_source_value": source_text(record["fallid"]),
                "visit_source_concept_id": 0,
                "admitted_from_concept_id": 0,
                "admitted_from_source_value": pd.NA,
                "discharged_to_concept_id": 0,
                "discharged_to_source_value": pd.NA,
                "preceding_visit_occurrence_id": pd.NA,
                "_source_record_number": position + 1,
                "_fallid_raw": source_text(record["fallid"]),
                "_persnr_raw": source_text(record["persnr"]),
                "_aufndat_raw": source_text(record["aufndat"]),
                "_entldat_raw": source_text(record["entldat"]),
                "_falltyp_raw": source_text(record["falltyp"]),
                "_fallid_integer": fall_id,
                "_person_id_integer": person_id,
                "_falltyp_integer": fall_type,
                "_start_datetime_raw": source_text(record["aufndat"]),
                "_end_datetime_raw": source_text(record["entldat"]),
                "_start_datetime": start_datetime,
                "_end_datetime": end_datetime,
                "_status_ids": status_ids,
                "_matched_status_count": len(matched_statuses),
                "_concept_rules_applied": rules is not None,
                "_care_site_state": care_site_state,
                "_care_site_attendance_count": care_site_attendance_count,
                "_care_site_skipped_negative_station_count": care_site_skipped_negative,
                "_care_site_skipped_absent_station_count": care_site_skipped_absent,
            }
        )

    candidate_columns = (*OMOP_VISIT_OCCURRENCE_COLUMNS, *_CANDIDATE_METADATA_COLUMNS)
    candidate_frame = pd.DataFrame(candidates, columns=candidate_columns, dtype=object)
    status_frame = pd.DataFrame(
        status_records,
        columns=(
            "record_number",
            "fallid",
            "fallstatusid",
            "_fallid_integer",
            "_fallstatusid_integer",
            "_matches_fall",
        ),
        dtype=object,
    )
    return candidate_frame, status_frame
