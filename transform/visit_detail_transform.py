"""Candidate transformation for the experimental VISIT_DETAIL pipeline."""

from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd


OMOP_VISIT_DETAIL_COLUMNS = (
    "visit_detail_id",
    "person_id",
    "visit_detail_concept_id",
    "visit_detail_start_date",
    "visit_detail_start_datetime",
    "visit_detail_end_date",
    "visit_detail_end_datetime",
    "visit_detail_type_concept_id",
    "provider_id",
    "care_site_id",
    "visit_detail_source_value",
    "visit_detail_source_concept_id",
    "admitted_from_concept_id",
    "admitted_from_source_value",
    "discharged_to_concept_id",
    "discharged_to_source_value",
    "preceding_visit_detail_id",
    "parent_visit_detail_id",
    "visit_occurrence_id",
)

VISIT_DETAIL_SOURCE_COLUMNS = (
    "fallid",
    "persnr",
    "falltyp",
    "fallaufenthaltid",
    "movementtype",
    "staytypeid",
    "beginn",
    "ende",
    "visit_occurrence_id",
    "parent_status",
    "parent_person_id",
    "parent_visit_start_datetime",
    "parent_visit_end_datetime",
)

_CANDIDATE_METADATA_COLUMNS = (
    "_source_record_number",
    "_fallid_integer",
    "_falltyp_integer",
    "_fallaufenthaltid_integer",
    "_movementtype_integer",
    "_staytypeid_integer",
    "_person_id_integer",
    "_parent_person_id_integer",
    "_visit_occurrence_id_integer",
    "_parent_status",
    "_start_datetime_raw",
    "_end_datetime_raw",
    "_start_datetime",
    "_end_datetime",
    "_parent_start_datetime",
    "_parent_end_datetime",
)


def _parse_integer(value: Any) -> int | None:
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


def _parse_datetime(value: Any) -> pd.Timestamp | None:
    if value is None or pd.isna(value) or not str(value).strip():
        return None
    parsed = pd.to_datetime(value, format="mixed", dayfirst=True, errors="coerce")
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed)


def _source_text(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    return str(value)


def transform_visit_detail_candidates(source_records: pd.DataFrame) -> pd.DataFrame:
    """Map each source attendance row to a 19-column candidate plus private metadata."""
    missing = sorted(set(VISIT_DETAIL_SOURCE_COLUMNS) - set(source_records.columns))
    if missing:
        raise ValueError(
            "VISIT_DETAIL source data is missing required columns: "
            + ", ".join(missing)
        )

    candidates: list[dict[str, object]] = []
    records = source_records.reset_index(drop=True).to_dict(orient="records")
    for position, record in enumerate(records):
        fallid = _parse_integer(record["fallid"])
        person_id = _parse_integer(record["persnr"])
        fall_type = _parse_integer(record["falltyp"])
        detail_id = _parse_integer(record["fallaufenthaltid"])
        movement_type = _parse_integer(record["movementtype"])
        stay_type = _parse_integer(record["staytypeid"])
        parent_visit_id = _parse_integer(record["visit_occurrence_id"])
        parent_person_id = _parse_integer(record["parent_person_id"])
        parent_status = str(record["parent_status"])
        start_datetime = _parse_datetime(record["beginn"])
        end_datetime = _parse_datetime(record["ende"])
        parent_start_datetime = _parse_datetime(
            record["parent_visit_start_datetime"]
        )
        parent_end_datetime = _parse_datetime(record["parent_visit_end_datetime"])

        candidates.append(
            {
                "visit_detail_id": detail_id,
                "person_id": person_id,
                "visit_detail_concept_id": pd.NA,
                "visit_detail_start_date": (
                    start_datetime.date() if start_datetime is not None else pd.NaT
                ),
                "visit_detail_start_datetime": start_datetime,
                "visit_detail_end_date": (
                    end_datetime.date() if end_datetime is not None else pd.NaT
                ),
                "visit_detail_end_datetime": end_datetime,
                "visit_detail_type_concept_id": pd.NA,
                "provider_id": pd.NA,
                "care_site_id": pd.NA,
                "visit_detail_source_value": _source_text(record["movementtype"]),
                "visit_detail_source_concept_id": pd.NA,
                "admitted_from_concept_id": pd.NA,
                "admitted_from_source_value": pd.NA,
                "discharged_to_concept_id": pd.NA,
                "discharged_to_source_value": pd.NA,
                "preceding_visit_detail_id": pd.NA,
                "parent_visit_detail_id": pd.NA,
                "visit_occurrence_id": parent_visit_id,
                "_source_record_number": position + 1,
                "_fallid_integer": fallid,
                "_falltyp_integer": fall_type,
                "_fallaufenthaltid_integer": detail_id,
                "_movementtype_integer": movement_type,
                "_staytypeid_integer": stay_type,
                "_person_id_integer": person_id,
                "_parent_person_id_integer": parent_person_id,
                "_visit_occurrence_id_integer": parent_visit_id,
                "_parent_status": parent_status,
                "_start_datetime_raw": _source_text(record["beginn"]),
                "_end_datetime_raw": _source_text(record["ende"]),
                "_start_datetime": start_datetime,
                "_end_datetime": end_datetime,
                "_parent_start_datetime": parent_start_datetime,
                "_parent_end_datetime": parent_end_datetime,
            }
        )

    return pd.DataFrame(
        candidates,
        columns=(*OMOP_VISIT_DETAIL_COLUMNS, *_CANDIDATE_METADATA_COLUMNS),
        dtype=object,
    )
