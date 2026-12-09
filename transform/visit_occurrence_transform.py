"""Transformation helpers for the OMOP VISIT_OCCURRENCE table."""

from decimal import Decimal, InvalidOperation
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
INPATIENT_STATUS_ID = 11
OUTPATIENT_STATUS_ID = 1
INPATIENT_VISIT_CONCEPT_ID = 9201
OUTPATIENT_VISIT_CONCEPT_ID = 9202
VISIT_TYPE_CONCEPT_ID = 32817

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
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build one transformed candidate per fall and aggregate status rows by fallid."""
    _require_columns(falls, FALL_SOURCE_COLUMNS, "fall")
    _require_columns(fall_statuses, FALL_STATUS_SOURCE_COLUMNS, "fall_status")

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

        visit_concept_id = (
            INPATIENT_VISIT_CONCEPT_ID
            if INPATIENT_STATUS_ID in status_ids
            else OUTPATIENT_VISIT_CONCEPT_ID
            if OUTPATIENT_STATUS_ID in status_ids
            else pd.NA
        )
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
                "visit_type_concept_id": VISIT_TYPE_CONCEPT_ID,
                "provider_id": pd.NA,
                "care_site_id": pd.NA,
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
