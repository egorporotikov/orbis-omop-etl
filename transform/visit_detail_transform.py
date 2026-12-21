"""Candidate transformation for the experimental VISIT_DETAIL pipeline."""

from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from transform.visit_occurrence_transform import is_omop_integer


CARE_SITE_RULE_NONE = "none"
CARE_SITE_RULE_STATION_THEN_DEPARTMENT = "station_then_department"
CARE_SITE_RULE_STATION = "station"
CARE_SITE_RULE_DEPARTMENT = "department"
CARE_SITE_RULES = (
    CARE_SITE_RULE_NONE,
    CARE_SITE_RULE_STATION_THEN_DEPARTMENT,
    CARE_SITE_RULE_STATION,
    CARE_SITE_RULE_DEPARTMENT,
)
# Decision CS-D2 (2026-12-21): an attendance references its station first and the department
# otherwise. The rule itself lives in mappings/care_site_mapping.json; this constant is the
# implemented default that the configuration is checked against.
CARE_SITE_RULE_DEFAULT = CARE_SITE_RULE_STATION_THEN_DEPARTMENT
CARE_SITE_ORG_COLUMNS = ("oebeneid_station", "oebeneid_department")
CARE_SITE_UNIT_OFF = "rule_off"
CARE_SITE_UNIT_STATION = "station"
CARE_SITE_UNIT_DEPARTMENT = "department"
CARE_SITE_UNIT_ABSENT = "unit_absent"
# CS-D3 (2026-12-21): a negative orga id is a placeholder for "no unit" and is reported as its own
# data-quality cause; an id that is no valid OMOP integer is a different defect and reported apart.
CARE_SITE_UNIT_NEGATIVE_PLACEHOLDER = "negative_unit_placeholder"
CARE_SITE_UNIT_OUT_OF_RANGE = "unit_out_of_range"

_CARE_SITE_LEVEL_COLUMNS = {
    "station": "oebeneid_station",
    "department": "oebeneid_department",
}
_CARE_SITE_LEVEL_RULES: Any = None


def care_site_level_rules() -> Any:
    """Return the central CARE_SITE level rules, checked against the shipped constants.

    The rule order and the source columns come from ``mappings/care_site_mapping.json``; the module
    constants stay for callers and error messages, and a mismatch between the two is a configuration
    drift, never a silent choice.
    """
    global _CARE_SITE_LEVEL_RULES
    if _CARE_SITE_LEVEL_RULES is None:
        from shared.care_site_mapping import build_care_site_level_rules, load_care_site_mapping_config

        rules = build_care_site_level_rules(load_care_site_mapping_config())
        if set(rules.rule_names) != set(CARE_SITE_RULES):
            raise ValueError(
                "CARE_SITE level rules drifted: "
                + ", ".join(sorted(set(rules.rule_names) ^ set(CARE_SITE_RULES)))
            )
        if rules.default_rule != CARE_SITE_RULE_DEFAULT:
            raise ValueError(
                "CARE_SITE default rule drifted from the implemented default; a level decision "
                "must change both places deliberately"
            )
        outside = sorted(set(rules.in_scope_levels) - set(_CARE_SITE_LEVEL_COLUMNS))
        if outside:
            raise ValueError(
                "CARE_SITE levels without an extracted source column: " + ", ".join(outside)
            )
        drifted = sorted(
            level
            for level, column in _CARE_SITE_LEVEL_COLUMNS.items()
            if level in rules.source_columns and rules.source_columns[level] != column
        )
        if drifted:
            raise ValueError(
                "CARE_SITE level source columns drifted: " + ", ".join(drifted)
            )
        _CARE_SITE_LEVEL_RULES = rules
    return _CARE_SITE_LEVEL_RULES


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
    "_oebeneid_station_integer",
    "_oebeneid_department_integer",
    "_care_site_unit",
    "_care_site_rule",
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


def resolve_care_site_rule(rule: str | None) -> str:
    """Validate a CARE_SITE level rule; an unknown rule is never guessed.

    ``None`` selects the implemented default, which is decision CS-D2 (station, else department).
    """
    resolved = CARE_SITE_RULE_DEFAULT if rule is None else str(rule).strip().lower()
    if resolved not in CARE_SITE_RULES:
        raise ValueError(
            "Unknown care_site rule: " + resolved + ". Allowed: "
            + ", ".join(CARE_SITE_RULES)
        )
    return resolved


def _resolve_care_site_id(
    station_id: int | None,
    department_id: int | None,
    rule: str,
    level_rules: Any = None,
) -> tuple[object, str]:
    """Return the care_site_id candidate plus an aggregate-safe unit label.

    The level order comes from the central CARE_SITE configuration; the identity mapping is a
    primary-key copy, so no concept is looked up here.
    """
    if rule == CARE_SITE_RULE_NONE:
        return pd.NA, CARE_SITE_UNIT_OFF
    rules = level_rules if level_rules is not None else care_site_level_rules()
    ids_by_level = {"station": station_id, "department": department_id}
    for level in rules.levels_for(rule):
        unit_id = ids_by_level.get(level)
        if unit_id is None:
            continue
        if rules.reject_negative_ids and isinstance(unit_id, (int, float)) and unit_id < 0:
            # Decision CS-D2/CS-D3: a negative organization id is a source placeholder for "no unit".
            # It is reported as its own data-quality cause so the placeholder never disappears into a
            # generic unusable bucket, and it stays null instead of being resolved to a real unit.
            return pd.NA, CARE_SITE_UNIT_NEGATIVE_PLACEHOLDER
        if not is_omop_integer(unit_id):
            return pd.NA, CARE_SITE_UNIT_OUT_OF_RANGE
        return unit_id, level
    return pd.NA, CARE_SITE_UNIT_ABSENT


def transform_visit_detail_candidates(
    source_records: pd.DataFrame,
    care_site_rule: str | None = None,
    level_rules: Any = None,
) -> pd.DataFrame:
    """Map each source attendance row to a 19-column candidate plus private metadata.

    ``care_site_rule`` selects the organization level that fills ``care_site_id``. It defaults to the
    implemented default (decision CS-D2: station, else department); ``none`` keeps the column null and
    an unresolvable unit stays null instead of inventing a reference.
    """
    resolved_rule = resolve_care_site_rule(care_site_rule)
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
        station_id = _parse_integer(record.get("oebeneid_station"))
        department_id = _parse_integer(record.get("oebeneid_department"))
        care_site_id, care_site_unit = _resolve_care_site_id(
            station_id,
            department_id,
            resolved_rule,
            level_rules,
        )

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
                "care_site_id": care_site_id,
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
                "_oebeneid_station_integer": station_id,
                "_oebeneid_department_integer": department_id,
                "_care_site_unit": care_site_unit,
                "_care_site_rule": resolved_rule,
            }
        )

    return pd.DataFrame(
        candidates,
        columns=(*OMOP_VISIT_DETAIL_COLUMNS, *_CANDIDATE_METADATA_COLUMNS),
        dtype=object,
    )
