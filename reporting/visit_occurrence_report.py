"""Quality report generation for the VISIT_OCCURRENCE CSV pipeline."""

from pathlib import Path

import pandas as pd

from validation.visit_occurrence_validation import QUALITY_RECORD_COLUMNS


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
                .isin(["excluded", "pending_classification"])
                .sum()
            ),
        ),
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
