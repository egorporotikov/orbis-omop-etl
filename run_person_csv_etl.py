"""Run the CSV-only ORBIS-to-OMOP PERSON transformation."""

import argparse
import json
import logging
from datetime import date
from pathlib import Path
from typing import Mapping

import pandas as pd

from extract.person_csv_extract import extract_patient_csv
from transform.person_transform import transform_person
from validation.person_validation import validate_person_records


LOGGER = logging.getLogger("orbis_omop.person_csv")


def run_person_csv_etl(
    input_csv: str | Path,
    output_csv: str | Path,
    quality_report_csv: str | Path,
    gender_mapping: Mapping[str, int] | None = None,
    earliest_birth_date: date = date(1900, 1, 1),
    as_of_date: date | None = None,
) -> tuple[int, int]:
    """Transform a source CSV and write valid PERSON rows and rejected source rows."""
    source = extract_patient_csv(input_csv)
    transformed = transform_person(source, gender_mapping=gender_mapping)
    valid_person, quality_report = validate_person_records(
        source,
        transformed,
        earliest_birth_date=earliest_birth_date,
        as_of_date=as_of_date,
    )

    output_path = Path(output_csv)
    report_path = Path(quality_report_csv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    valid_person.to_csv(output_path, index=False)
    quality_report.to_csv(report_path, index=False)

    LOGGER.info(
        "PERSON CSV transformation complete: %d valid rows, %d quality issues; "
        "output=%s, report=%s",
        len(valid_person),
        len(quality_report),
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
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError, pd.errors.ParserError):
        LOGGER.exception("PERSON CSV transformation failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
