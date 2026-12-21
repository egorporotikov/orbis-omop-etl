"""Validation and quality classification for VISIT_OCCURRENCE records."""

from collections import Counter

import pandas as pd

from transform.visit_occurrence_transform import (
    OMOP_INTEGER_MAX,
    OMOP_INTEGER_MIN,
    OMOP_VISIT_OCCURRENCE_COLUMNS,
    ApprovedVisitConceptRules,
    is_omop_integer,
)


QUALITY_RECORD_COLUMNS = (
    "record_type",
    "record_number",
    "fallid",
    "persnr",
    "aufndat",
    "entldat",
    "falltyp",
    "fallstatusid",
    "aggregated_status_ids",
    "record_status",
    "quality_issues",
    "care_site_state",
)


def _is_blank(value: object) -> bool:
    return value is None or pd.isna(value) or not str(value).strip()


def _is_timezone_aware(value: object) -> bool:
    return value is not None and not pd.isna(value) and value.tzinfo is not None


def validate_visit_occurrence(
    candidates: pd.DataFrame,
    status_records: pd.DataFrame,
    *,
    rules: ApprovedVisitConceptRules | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split included visits from excluded, invalid, pending-review, pending, and unmatched records.

    A fall is classifiable only when ``rules`` approves one of its status codes, so without
    approved rules every fall with status rows ends up ``pending_classification``.
    """
    required_candidate_columns = {
        *OMOP_VISIT_OCCURRENCE_COLUMNS,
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
    }
    missing = sorted(required_candidate_columns - set(candidates.columns))
    if missing:
        raise ValueError(
            "Transformed VISIT_OCCURRENCE data is missing columns: "
            + ", ".join(missing)
        )

    fall_id_counts = Counter(
        fall_id
        for fall_id in candidates["_fallid_integer"]
        if fall_id is not None
    )
    duplicate_fall_ids = {
        fall_id for fall_id, count in fall_id_counts.items() if count > 1
    }
    valid_visits: list[dict[str, object]] = []
    quality_records: list[dict[str, object]] = []

    for candidate in candidates.to_dict(orient="records"):
        issues: list[str] = []
        fall_id = candidate["_fallid_integer"]
        person_id = candidate["_person_id_integer"]
        fall_type = candidate["_falltyp_integer"]
        status_ids = candidate["_status_ids"]

        if fall_id is None:
            issues.append("fallid must be a non-null integer")
        elif not is_omop_integer(fall_id):
            issues.append("fallid is outside the signed 32-bit integer range")
        elif fall_id in duplicate_fall_ids:
            issues.append("duplicate fallid in fall export")

        if fall_type is None:
            issues.append("falltyp must be an integer")
        elif not is_omop_integer(fall_type):
            issues.append("falltyp is outside the signed 32-bit integer range")

        # CS-D9: a case unit is an identity reference, so it is either null or a positive target id.
        care_site_id = candidate["care_site_id"]
        if care_site_id is not None and not pd.isna(care_site_id):
            if not is_omop_integer(care_site_id):
                issues.append("care_site_id is outside the signed 32-bit integer range")
            elif care_site_id <= 0:
                issues.append("care_site_id must be a positive CARE_SITE reference")

        if issues:
            record_status = "invalid"
        elif fall_type != 2:
            record_status = "excluded"
            issues.append("falltyp is not 2 (completed case required)")
        else:
            if person_id is None:
                if _is_blank(candidate["_persnr_raw"]):
                    issues.append("missing person identifier")
                else:
                    issues.append("persnr must be an integer")
            elif not is_omop_integer(person_id):
                issues.append("person_id is outside the signed 32-bit integer range")

            start_datetime = candidate["_start_datetime"]
            if _is_blank(candidate["_aufndat_raw"]):
                issues.append("missing visit start datetime")
            elif start_datetime is None or pd.isna(start_datetime):
                issues.append("invalid visit start datetime")
            elif _is_timezone_aware(start_datetime):
                issues.append("timezone-aware visit start datetime is not supported")

            end_datetime = candidate["_end_datetime"]
            end_date_missing = _is_blank(candidate["_entldat_raw"])
            if not end_date_missing:
                if end_datetime is None or pd.isna(end_datetime):
                    issues.append("invalid visit end datetime")
                elif _is_timezone_aware(end_datetime):
                    issues.append("timezone-aware visit end datetime is not supported")

            if (
                start_datetime is not None
                and end_datetime is not None
                and not pd.isna(start_datetime)
                and not pd.isna(end_datetime)
                and not _is_timezone_aware(start_datetime)
                and not _is_timezone_aware(end_datetime)
                and end_datetime < start_datetime
            ):
                issues.append("visit end datetime is before visit start datetime")

            classification_issue: str | None = None
            if candidate["_matched_status_count"] == 0:
                classification_issue = "no matching fall_status rows"
            elif rules is None:
                classification_issue = "no approved VISIT concept mapping (concept_rules_missing)"
            elif rules.classify(status_ids) is None:
                formatted_statuses = ", ".join(str(status_id) for status_id in status_ids)
                classification_issue = (
                    "no approved inpatient or outpatient classification status"
                    + (f" (statuses: {formatted_statuses})" if formatted_statuses else "")
                )

            if issues:
                record_status = "invalid"
            elif end_date_missing:
                record_status = "pending_review"
                issues.append("missing visit end datetime")
                if classification_issue is not None:
                    issues.append(classification_issue)
            elif classification_issue is not None:
                record_status = "pending_classification"
                issues.append(classification_issue)
            else:
                record_status = "included"

        if record_status == "included":
            valid_visits.append(
                {
                    column: candidate[column]
                    for column in OMOP_VISIT_OCCURRENCE_COLUMNS
                }
            )
        quality_records.append(
            {
                "record_type": "fall",
                "record_number": candidate["_source_record_number"],
                "fallid": candidate["_fallid_raw"],
                "persnr": candidate["_persnr_raw"],
                "aufndat": candidate["_aufndat_raw"],
                "entldat": candidate["_entldat_raw"],
                "falltyp": candidate["_falltyp_raw"],
                "fallstatusid": pd.NA,
                "aggregated_status_ids": ", ".join(
                    str(status_id) for status_id in status_ids
                ),
                "record_status": record_status,
                "quality_issues": "; ".join(issues),
                "care_site_state": candidate["_care_site_state"],
            }
        )

    for status in status_records.to_dict(orient="records"):
        status_issues: list[str] = []
        fall_id = status["_fallid_integer"]
        status_id = status["_fallstatusid_integer"]

        if fall_id is None:
            status_issues.append("fall_status fallid must be an integer")
        elif not is_omop_integer(fall_id):
            status_issues.append("fall_status fallid is outside the signed 32-bit integer range")
        if status_id is None:
            status_issues.append("fallstatusid must be an integer")
        elif not is_omop_integer(status_id):
            status_issues.append("fallstatusid is outside the signed 32-bit integer range")

        if status_issues:
            record_status = "invalid"
        elif not status["_matches_fall"]:
            record_status = "unmatched"
            status_issues.append("fall_status fallid is not present in the fall export")
        else:
            continue

        quality_records.append(
            {
                "record_type": "fall_status",
                "record_number": status["record_number"],
                "fallid": status["fallid"],
                "persnr": pd.NA,
                "aufndat": pd.NA,
                "entldat": pd.NA,
                "falltyp": pd.NA,
                "fallstatusid": status["fallstatusid"],
                "aggregated_status_ids": pd.NA,
                "record_status": record_status,
                "quality_issues": "; ".join(status_issues),
                "care_site_state": pd.NA,
            }
        )

    valid_frame = pd.DataFrame(valid_visits, columns=OMOP_VISIT_OCCURRENCE_COLUMNS)
    quality_frame = pd.DataFrame(quality_records, columns=QUALITY_RECORD_COLUMNS)
    return valid_frame, quality_frame
