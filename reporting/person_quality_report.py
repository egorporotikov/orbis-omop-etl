"""Aggregate-only PERSON quality diagnostics."""

import logging
from collections.abc import Mapping

import pandas as pd

from shared.person_gender_mapping import (
    PersonGenderMapper,
    PersonGenderMappingStatus,
    get_default_person_gender_mapper,
)
from validation.person_validation import get_cancelled_mask


_REJECTED_STATUSES = {"invalid", "invalid_and_cancelled", "cancelled_excluded"}
_GENDER_WARNING_STATUSES = {
    PersonGenderMappingStatus.UNKNOWN,
    PersonGenderMappingStatus.UNMAPPED,
    PersonGenderMappingStatus.AMBIGUOUS,
    PersonGenderMappingStatus.UNAPPROVED,
}


def summarize_person_quality(
    source: pd.DataFrame,
    valid_person: pd.DataFrame,
    quality_records: pd.DataFrame,
    gender_mapper: PersonGenderMapper | None = None,
) -> dict[str, int]:
    """Return unique-record PERSON counts without exposing source values."""
    required_quality_columns = {
        "source_record_number",
        "record_status",
        "quality_issues",
        "is_cancelled",
    }
    missing_columns = sorted(required_quality_columns - set(quality_records.columns))
    if missing_columns:
        raise ValueError(
            "PERSON quality records are missing columns: " + ", ".join(missing_columns)
        )
    if "gebdat" not in source.columns:
        raise ValueError("PERSON source data is missing required column: gebdat")

    issue_records: dict[str, set[int]] = {
        "invalid_person_id_records": set(),
        "duplicate_person_id_records": set(),
        "missing_birth_date_records": set(),
        "invalid_birth_date_records": set(),
        "other_issue_records": set(),
        "gender_conflict_records": set(),
    }
    rejected_record_numbers: set[int] = set()
    cancellation_warning_numbers: set[int] = set()
    quality_record_numbers: set[int] = set()

    for row in quality_records.to_dict(orient="records"):
        record_number = int(row["source_record_number"])
        if record_number < 1 or record_number > len(source):
            raise ValueError("PERSON quality record number is outside the source range")
        quality_record_numbers.add(record_number)
        status = str(row["record_status"])
        if status in _REJECTED_STATUSES:
            rejected_record_numbers.add(record_number)
        if status == "cancelled_retained":
            cancellation_warning_numbers.add(record_number)

        issues = [
            issue.strip().casefold()
            for issue in str(row["quality_issues"]).split(";")
            if issue.strip()
        ]
        issue_set = set(issues)
        category_matches: set[str] = set()

        if any(
            issue.startswith(
                (
                    "missing person identifier",
                    "invalid person identifier",
                    "person identifier outside signed 32-bit integer range",
                )
            )
            for issue in issues
        ):
            category_matches.add("invalid_person_id_records")
        if "duplicate person identifier" in issue_set:
            category_matches.add("duplicate_person_id_records")

        raw_birth_date = source["gebdat"].iloc[record_number - 1]
        source_birth_date_missing = pd.isna(raw_birth_date) or not str(raw_birth_date).strip()
        has_missing_birth_date = (
            "missing birth date" in issue_set
            or (
                source_birth_date_missing
                and "year_of_birth must not be null" in issue_set
            )
        )
        if has_missing_birth_date:
            category_matches.add("missing_birth_date_records")

        if any(
            issue.startswith(
                ("invalid birth date", "birth date before", "birth date after")
            )
            for issue in issues
        ):
            category_matches.add("invalid_birth_date_records")
        if "conflicting gender source fields" in issue_set:
            category_matches.add("gender_conflict_records")

        known_issues = {
            "missing person identifier",
            "invalid person identifier",
            "person identifier outside signed 32-bit integer range",
            "duplicate person identifier",
            "missing birth date",
            "invalid birth date",
            "conflicting gender source fields",
            "cancelled source record",
        }
        has_other_issue = any(
            (
                issue == "year_of_birth must not be null"
                and not has_missing_birth_date
            )
            or (
                issue not in known_issues
                and issue != "year_of_birth must not be null"
                and not issue.startswith(("birth date before", "birth date after"))
            )
            for issue in issues
        )
        if has_other_issue:
            category_matches.add("other_issue_records")

        for category in category_matches:
            issue_records[category].add(record_number)

    mapper = gender_mapper or get_default_person_gender_mapper()
    unknown_gender_numbers = _unknown_gender_record_numbers(source, mapper)
    cancelled_numbers = {
        position + 1
        for position, cancelled in enumerate(get_cancelled_mask(source).tolist())
        if cancelled
    }
    warning_record_numbers = (
        cancellation_warning_numbers
        | (unknown_gender_numbers - rejected_record_numbers)
    )

    metrics = {
        "source_records": len(source),
        "valid_records": len(valid_person),
        "rejected_records": len(rejected_record_numbers),
        "valid_records_with_warnings": len(warning_record_numbers),
        "quality_records": len(quality_record_numbers),
        "cancellation_warnings": len(cancellation_warning_numbers),
        "cancelled_records": len(cancelled_numbers),
        "unknown_gender_records": len(unknown_gender_numbers),
    }
    metrics.update(
        {
            category: len(record_numbers)
            for category, record_numbers in issue_records.items()
        }
    )
    return metrics


def _unknown_gender_record_numbers(
    source: pd.DataFrame,
    mapper: PersonGenderMapper,
) -> set[int]:
    unknown_records: set[int] = set()
    for position in range(len(source)):
        source_field = "geschlecht"
        raw_value = source[source_field].iloc[position] if source_field in source else None
        if pd.isna(raw_value) or not str(raw_value).strip():
            source_field = "sex"
            raw_value = source[source_field].iloc[position] if source_field in source else None
        value = None if pd.isna(raw_value) else str(raw_value)
        resolution = mapper.resolve(source_field, value)
        if resolution.status in _GENDER_WARNING_STATUSES:
            unknown_records.add(position + 1)
    return unknown_records


def log_person_quality_summary(
    metrics: Mapping[str, int],
    logger: logging.Logger,
) -> None:
    """Log aggregate metrics only; never emit PERSON source or row values."""
    for metric, count in metrics.items():
        logger.info("PERSON DQ metric %s=%d", metric, count)
