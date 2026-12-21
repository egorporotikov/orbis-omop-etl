"""Run the CSV-only ORBIS-to-OMOP VISIT_OCCURRENCE pipeline."""

import argparse
import logging
from pathlib import Path

import pandas as pd

from extract.visit_occurrence_csv_extract import extract_visit_occurrence_csv
from reporting.visit_occurrence_report import write_visit_occurrence_quality_report
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from transform.visit_occurrence_transform import transform_visit_occurrence
from validation.visit_occurrence_validation import validate_visit_occurrence


LOGGER = logging.getLogger("orbis_omop.visit_occurrence_csv")


def run_visit_occurrence_csv_etl(
    fall_csv: str | Path,
    fall_status_csv: str | Path,
    output_csv: str | Path,
    quality_report_csv: str | Path,
) -> tuple[int, int]:
    """Transform fall exports and write valid visits plus a detailed quality report.

    Concepts come from the approved mapping registry only. This CSV path has no database, so the
    installed vocabulary cannot be checked here and the run says so explicitly.
    """
    resolved = resolve_approved_visit_concept_rules(
        None, allow_unverified_vocabulary=True
    )
    rules = resolved.rules
    falls, fall_statuses = extract_visit_occurrence_csv(fall_csv, fall_status_csv)
    candidates, status_records = transform_visit_occurrence(falls, fall_statuses, rules=rules)
    visits, quality_records = validate_visit_occurrence(
        candidates, status_records, rules=rules
    )

    output_path = Path(output_csv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    visits.to_csv(output_path, index=False)
    write_visit_occurrence_quality_report(
        quality_records,
        source_fall_records=len(falls),
        source_status_records=len(fall_statuses),
        visit_records_written=len(visits),
        report_csv=quality_report_csv,
    )

    LOGGER.info(
        "VISIT_OCCURRENCE CSV concepts resolved from the mapping registry: approved_by=%s, "
        "approved_at=%s, vocabulary_verified=%s",
        rules.approved_by,
        rules.approved_at.isoformat(),
        rules.vocabulary_verified,
    )
    LOGGER.info(
        "VISIT_OCCURRENCE CSV transformation complete: %d visits written, "
        "%d quality records; output=%s, report=%s",
        len(visits),
        len(quality_records),
        output_path,
        quality_report_csv,
    )
    return len(visits), len(quality_records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fall-csv", required=True, type=Path)
    parser.add_argument("--fall-status-csv", required=True, type=Path)
    parser.add_argument(
        "--output-csv",
        default=Path("visit_occurrence.csv"),
        type=Path,
    )
    parser.add_argument(
        "--quality-report-csv",
        default=Path("visit_occurrence_quality_report.csv"),
        type=Path,
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        run_visit_occurrence_csv_etl(
            args.fall_csv,
            args.fall_status_csv,
            args.output_csv,
            args.quality_report_csv,
        )
        return 0
    except (OSError, ValueError, pd.errors.ParserError):
        LOGGER.exception("VISIT_OCCURRENCE CSV transformation failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
