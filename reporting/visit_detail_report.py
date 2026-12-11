"""Aggregate-only quality reporting for the experimental VISIT_DETAIL pipeline."""

import logging

import pandas as pd

from validation.visit_detail_validation import QUALITY_RECORD_COLUMNS


DIAGNOSTIC_GROUP_COLUMNS = ("record_status", "quality_issues")


def summarize_visit_detail_quality(
    quality_records: pd.DataFrame,
) -> tuple[dict[str, int], pd.DataFrame]:
    """Return aggregate metrics and issue groups without row identifiers."""
    missing = sorted(set(QUALITY_RECORD_COLUMNS) - set(quality_records.columns))
    if missing:
        raise ValueError(
            "VISIT_DETAIL quality records are missing columns: " + ", ".join(missing)
        )

    statuses = quality_records["record_status"]
    issues = quality_records["quality_issues"].astype("string").fillna("")
    invalid_interval = (
        issues.str.contains("missing attendance", regex=False)
        | issues.str.contains("invalid attendance", regex=False)
        | issues.str.contains("timezone-aware attendance", regex=False)
        | issues.str.contains("attendance ende is before", regex=False)
    )
    metrics = {
        "source_records": int(len(quality_records)),
        "load_ready": int(statuses.eq("load_ready").sum()),
        "pending_validation": int(statuses.eq("pending_validation").sum()),
        "invalid": int(statuses.eq("invalid").sum()),
        "excluded": int(statuses.eq("excluded").sum()),
        "missing_parent_visits": int(
            issues.str.contains("missing parent VISIT_OCCURRENCE", regex=False).sum()
        ),
        "invalid_parent_visits": int(
            issues.str.contains("invalid parent VISIT_OCCURRENCE", regex=False).sum()
        ),
        "pending_parent_visits": int(
            issues.str.contains("parent VISIT_OCCURRENCE is pending", regex=False).sum()
        ),
        "person_mismatches": int(
            issues.str.contains("person_id does not match persnr", regex=False).sum()
        ),
        "invalid_or_missing_intervals": int(invalid_interval.sum()),
        "out_of_parent_intervals": int(
            issues.str.contains("outside parent VISIT_OCCURRENCE", regex=False).sum()
        ),
        "sentinel_intervals": int(
            issues.str.contains("sentinel datetime", regex=False).sum()
        ),
        "unapproved_concept_mappings": int(
            issues.str.contains("concept mappings are not approved", regex=False).sum()
        ),
        "incomplete_parent_bounds": int(
            issues.str.contains("dates are incomplete", regex=False).sum()
        ),
    }
    grouped_counts = (
        quality_records.groupby(list(DIAGNOSTIC_GROUP_COLUMNS), dropna=False)
        .size()
        .rename("record_count")
        .reset_index()
        .sort_values(list(DIAGNOSTIC_GROUP_COLUMNS), kind="stable", na_position="last")
        .reset_index(drop=True)
    )
    return metrics, grouped_counts


def log_visit_detail_quality_diagnostics(
    quality_records: pd.DataFrame,
    logger: logging.Logger,
) -> tuple[dict[str, int], pd.DataFrame]:
    """Log aggregate metrics only; never emit source identifiers or row values."""
    metrics, grouped_counts = summarize_visit_detail_quality(quality_records)
    for metric, count in metrics.items():
        logger.info("VISIT_DETAIL DQ metric %s=%d", metric, count)
    for record_status, quality_issues, record_count in grouped_counts.itertuples(
        index=False, name=None
    ):
        logger.info(
            "VISIT_DETAIL DQ group record_status=%s quality_issues=%s count=%d",
            record_status,
            quality_issues if pd.notna(quality_issues) else "",
            record_count,
        )
    return metrics, grouped_counts
