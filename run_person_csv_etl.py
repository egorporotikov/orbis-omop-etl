"""Run the CSV-only ORBIS-to-OMOP PERSON transformation."""

import argparse
import json
import logging
from datetime import date
from pathlib import Path
from typing import Mapping

import pandas as pd

from extract.person_csv_extract import extract_patient_csv
from shared.person_gender_mapping import summarize_person_gender_mapping
from transform.person_transform import transform_person
from validation.person_validation import get_cancelled_mask, validate_person_records


LOGGER = logging.getLogger("orbis_omop.person_csv")


def run_person_csv_etl(
    input_csv: str | Path,
    output_csv: str | Path,
    quality_report_csv: str | Path,
    gender_mapping: Mapping[str, int] | None = None,
    earliest_birth_date: date = date(1900, 1, 1),
    as_of_date: date | None = None,
    exclude_cancelled: bool = False,
    report_cancelled: bool = True,
) -> tuple[int, int]:
    """Transform a source CSV and write PERSON rows plus a quality report."""
    source = extract_patient_csv(input_csv)
    transformed = transform_person(source, gender_mapping=gender_mapping)
    valid_person, quality_report = validate_person_records(
        source,
        transformed,
        earliest_birth_date=earliest_birth_date,
        as_of_date=as_of_date,
        exclude_cancelled=exclude_cancelled,
        report_cancelled=report_cancelled,
    )

    output_path = Path(output_csv)
    report_path = Path(quality_report_csv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    valid_person.to_csv(output_path, index=False)

    cancelled_count = int(get_cancelled_mask(source).sum())
    cancelled_reported_count = int(quality_report["is_cancelled"].sum())
    invalid_count = int(
        quality_report["record_status"].isin(["invalid", "invalid_and_cancelled"]).sum()
    )
    statistics = [
        ("source_records", len(source)),
        ("cancelled_records", cancelled_count),
        ("cancellation_reporting_enabled", int(report_cancelled)),
        ("exclude_cancelled_enabled", int(exclude_cancelled)),
        ("cancelled_records_excluded", cancelled_count if exclude_cancelled else 0),
        ("cancelled_records_in_detail_report", cancelled_reported_count),
        ("invalid_records", invalid_count),
        ("person_records_written", len(valid_person)),
    ]
    statistics.extend(summarize_person_gender_mapping(source).items())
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
    record_report = quality_report.copy()
    record_report.insert(0, "dq_report_section", "record")
    record_report["dq_statistic"] = pd.NA
    record_report["dq_statistic_value"] = pd.NA
    pd.concat([summary, record_report], ignore_index=True, sort=False).to_csv(
        report_path,
        index=False,
    )

    LOGGER.info(
        "PERSON CSV transformation complete: %d PERSON rows, %d quality records, "
        "%d cancelled records (%d excluded); output=%s, report=%s",
        len(valid_person),
        len(quality_report),
        cancelled_count,
        cancelled_count if exclude_cancelled else 0,
        output_path,
        report_path,
    )
    return len(valid_person), len(quality_report)


def _read_gender_mapping(path: Path) -> dict[str, int]:
    with path.open(encoding="utf-8") as mapping_file:
        mapping = json.load(mapping_file)
    if not isinstance(mapping, dict) or not all(
        isinstance(code, str)
        and isinstance(concept_id, int)
        and not isinstance(concept_id, bool)
        and concept_id >= 0
        for code, concept_id in mapping.items()
    ):
        raise ValueError("Gender mapping JSON must be an object of string codes to nonnegative integers")
    return mapping


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-csv", required=True, type=Path)
    parser.add_argument("--output-csv", default=Path("person.csv"), type=Path)
    parser.add_argument(
        "--quality-report-csv",
        default=Path("person_quality_report.csv"),
        type=Path,
    )
    parser.add_argument(
        "--gender-mapping-json",
        type=Path,
        help="Optional JSON object of source gender codes to concept IDs; overrides defaults.",
    )
    parser.add_argument(
        "--earliest-birth-date",
        type=date.fromisoformat,
        default=date(1900, 1, 1),
        help="Birth dates before this ISO date are reported as implausible (default: 1900-01-01).",
    )
    parser.add_argument(
        "--exclude-cancelled",
        action="store_true",
        help="Exclude source rows with a nonblank storno_datum (default: keep them).",
    )
    parser.add_argument(
        "--no-report-cancelled",
        dest="report_cancelled",
        action="store_false",
        help="Do not list otherwise-valid cancelled rows in the quality report.",
    )
    parser.set_defaults(report_cancelled=True)
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        mapping = (
            _read_gender_mapping(args.gender_mapping_json)
            if args.gender_mapping_json
            else None
        )
        run_person_csv_etl(
            args.input_csv,
            args.output_csv,
            args.quality_report_csv,
            gender_mapping=mapping,
            earliest_birth_date=args.earliest_birth_date,
            exclude_cancelled=args.exclude_cancelled,
            report_cancelled=args.report_cancelled,
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError, pd.errors.ParserError):
        LOGGER.exception("PERSON CSV transformation failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
