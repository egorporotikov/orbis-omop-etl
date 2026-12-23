"""Quality report generation for the VISIT_OCCURRENCE CSV pipeline."""

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from transform.visit_occurrence_care_site import (
    CARE_SITE_STATE_ABSENT_IN_TARGET,
    CARE_SITE_STATE_ASSIGNED,
    CARE_SITE_STATE_NEGATIVE_PLACEHOLDER,
    CARE_SITE_STATE_NOT_RESOLVED,
)
from validation.visit_occurrence_validation import QUALITY_RECORD_COLUMNS


DIAGNOSTIC_GROUP_COLUMNS = (
    "record_type",
    "record_status",
    "quality_issues",
)
CARE_SITE_STATE_COLUMN = "care_site_state"


def summarize_visit_occurrence_quality(
    quality_records: pd.DataFrame,
    *,
    visits: pd.DataFrame | None = None,
) -> tuple[dict[str, int], pd.DataFrame]:
    """Return aggregate metrics and quality-issue group counts without row details.

    ``visits`` (optional) is the transformed VISIT_OCCURRENCE frame; it only adds aggregate
    mapping-coverage counts, never concept ids or values.
    """
    required_columns = {
        *DIAGNOSTIC_GROUP_COLUMNS,
        CARE_SITE_STATE_COLUMN,
        "aufndat",
        "entldat",
        "falltyp",
    }
    missing_columns = sorted(required_columns - set(quality_records.columns))
    if missing_columns:
        raise ValueError(
            "VISIT_OCCURRENCE quality records are missing columns: "
            + ", ".join(missing_columns)
        )

    falls = quality_records.loc[quality_records["record_type"] == "fall"]
    issues = falls["quality_issues"].astype("string").fillna("")
    statuses = falls["record_status"]
    states = falls[CARE_SITE_STATE_COLUMN].astype("string").fillna("")
    missing_start = _missing_source_values(falls["aufndat"])
    missing_end = _missing_source_values(falls["entldat"])
    metrics = {
        "source_fall_records": int(len(falls)),
        "included_visits": int(statuses.eq("included").sum()),
        "excluded_visits": int(statuses.eq("excluded").sum()),
        "invalid_visits": int(statuses.eq("invalid").sum()),
        "pending_review_visits": int(statuses.eq("pending_review").sum()),
        "pending_classification": int(statuses.eq("pending_classification").sum()),
        "missing_start_dates": int(missing_start.sum()),
        "missing_end_dates": int(missing_end.sum()),
        "unsupported_falltyp_values": int(
            issues.str.contains("falltyp is not 2", regex=False, na=False).sum()
        ),
        "missing_classification_statuses": int(
            issues.str.contains("no matching fall_status rows", regex=False, na=False).sum()
        ),
        # PERSON reference quality: aggregate counts only, never identifiers.
        "missing_person_identifiers": int(
            issues.str.contains("missing person identifier", regex=False, na=False).sum()
        ),
        "invalid_person_identifiers": int(
            (
                issues.str.contains("persnr must be an integer", regex=False, na=False)
                | issues.str.contains(
                    "person_id is outside the signed 32-bit", regex=False, na=False
                )
            ).sum()
        ),
        # CS-D9: which case unit the visit got, aggregate only
        "care_site_from_first_station": int(states.eq(CARE_SITE_STATE_ASSIGNED).sum()),
        "care_site_negative_station_placeholder_cases": int(
            states.eq(CARE_SITE_STATE_NEGATIVE_PLACEHOLDER).sum()
        ),
        "care_site_station_absent_in_target_cases": int(
            states.eq(CARE_SITE_STATE_ABSENT_IN_TARGET).sum()
        ),
        "care_site_case_units_unresolved": int(states.eq(CARE_SITE_STATE_NOT_RESOLVED).sum()),
    }
    if visits is not None:
        if "visit_concept_id" not in visits.columns:
            raise ValueError("VISIT_OCCURRENCE visits are missing column: visit_concept_id")
        concepts = visits["visit_concept_id"]
        metrics["visits_with_visit_concept"] = int(concepts.notna().sum())
        metrics["visits_without_visit_concept"] = int(concepts.isna().sum())
        if "visit_type_concept_id" in visits.columns:
            metrics["visits_with_type_concept"] = int(
                visits["visit_type_concept_id"].notna().sum()
            )
    grouped_counts = (
        quality_records.groupby(list(DIAGNOSTIC_GROUP_COLUMNS), dropna=False)
        .size()
        .rename("record_count")
        .reset_index()
        .sort_values(list(DIAGNOSTIC_GROUP_COLUMNS), kind="stable", na_position="last")
        .reset_index(drop=True)
    )
    return metrics, grouped_counts


def _missing_source_values(values: pd.Series) -> pd.Series:
    text_values = values.astype("string")
    return text_values.isna() | text_values.str.strip().eq("").fillna(False)


def _mapping_status_fragment(mapping_status: Mapping[str, Any]) -> str:
    """Flatten aggregate mapping metadata; refuse anything non-scalar."""
    parts: list[str] = []
    for key, value in mapping_status.items():
        if isinstance(value, (dict, list, tuple, set, pd.DataFrame)):
            raise ValueError(
                "VISIT_OCCURRENCE mapping status must stay aggregate scalar: " + str(key)
            )
        parts.append(f"{key}={value}")
    return " ".join(parts)


def log_visit_occurrence_quality_diagnostics(
    quality_records: pd.DataFrame,
    logger: logging.Logger,
    *,
    visits: pd.DataFrame | None = None,
    mapping_status: Mapping[str, Any] | None = None,
) -> tuple[dict[str, int], pd.DataFrame]:
    """Log aggregate diagnostics only; never emit quality-record detail.

    ``mapping_status`` carries aggregate mapping metadata (mode, source of concepts, reviewer,
    care-site rule) so VISIT_OCCURRENCE reports in the same shape as VISIT_DETAIL does.
    """
    metrics, grouped_counts = summarize_visit_occurrence_quality(
        quality_records, visits=visits
    )
    if mapping_status:
        logger.info("VISIT_OCCURRENCE DQ mapping %s", _mapping_status_fragment(mapping_status))
    for metric, count in metrics.items():
        logger.info("VISIT_OCCURRENCE DQ metric %s=%d", metric, count)
    for record_type, record_status, quality_issues, record_count in (
        grouped_counts.itertuples(index=False, name=None)
    ):
        logger.info(
            "VISIT_OCCURRENCE DQ group record_type=%s record_status=%s "
            "quality_issues=%s count=%d",
            record_type,
            record_status,
            quality_issues if pd.notna(quality_issues) else "",
            record_count,
        )
    return metrics, grouped_counts


def write_visit_occurrence_quality_report(
    quality_records: pd.DataFrame,
    source_fall_records: int,
    source_status_records: int,
    visit_records_written: int,
    report_csv: str | Path,
) -> pd.DataFrame:
    """Write summary metrics followed by detailed fall and status records."""
    fall_records = quality_records.loc[quality_records["record_type"] == "fall"]
    status_counts = quality_records["record_status"].value_counts()
    statistics = [
        ("source_fall_records", source_fall_records),
        ("source_status_records", source_status_records),
        ("included_records", int(fall_records["record_status"].eq("included").sum())),
        (
            "excluded_records",
            int(
                fall_records["record_status"]
                .isin(["excluded", "pending_review", "pending_classification"])
                .sum()
            ),
        ),
        ("pending_review_records", int(status_counts.get("pending_review", 0))),
        ("pending_classification_records", int(status_counts.get("pending_classification", 0))),
        ("invalid_records", int(status_counts.get("invalid", 0))),
        ("unmatched_records", int(status_counts.get("unmatched", 0))),
        ("visit_records_written", visit_records_written),
    ]
    summary = pd.DataFrame(
        [
            {
                "dq_report_section": "summary",
                "dq_statistic": statistic,
                "dq_statistic_value": value,
            }
            for statistic, value in statistics
        ]
    )
    details = quality_records.loc[:, QUALITY_RECORD_COLUMNS].copy()
    details.insert(0, "dq_report_section", "record")
    details["dq_statistic"] = pd.NA
    details["dq_statistic_value"] = pd.NA
    report = pd.concat([summary, details], ignore_index=True, sort=False)

    report_path = Path(report_csv)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(report_path, index=False)
    return report
