"""Validation helpers for OMOP PERSON records."""

from collections import Counter
from collections.abc import Iterable
from datetime import date

import pandas as pd

from shared.person_identifier import (
    normalize_person_identifier,
    normalize_person_integer,
)
from shared.person_constants import EARLIEST_VALID_PERSON_BIRTH_DATE
from shared.person_gender_mapping import (
    PersonGenderMapper,
    find_gender_conflict_positions,
)
from transform.person_transform import OMOP_PERSON_COLUMNS, parse_birth_dates


REQUIRED_PERSON_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
}
PERSON_INTEGER_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
    "location_id",
    "provider_id",
    "care_site_id",
    "gender_source_concept_id",
    "race_source_concept_id",
    "ethnicity_source_concept_id",
}


def validate_person_column_names(columns: Iterable[str], context: str) -> None:
    """Require the exact set of OMOP PERSON columns."""
    column_list = list(columns)
    if any(not isinstance(column, str) for column in column_list):
        raise ValueError(f"{context} column names must be strings")
    if len(column_list) != len(set(column_list)):
        raise ValueError(f"{context} must not contain duplicate column names")
    missing = sorted(set(OMOP_PERSON_COLUMNS) - set(column_list))
    extra = sorted(set(column_list) - set(OMOP_PERSON_COLUMNS))
    if missing:
        raise ValueError(
            f"{context} is missing required PERSON columns: {', '.join(missing)}"
        )
    if extra:
        raise ValueError(f"{context} contains unexpected PERSON columns: {', '.join(extra)}")


def _normalize_identifier(
    value: object,
) -> tuple[int | None, str | None]:
    try:
        person_id = normalize_person_identifier(value)
    except ValueError as exc:
        issue = (
            "person identifier outside signed 32-bit integer range"
            if "outside" in str(exc)
            else "invalid person identifier"
        )
        return None, issue
    return person_id, "missing person identifier" if person_id is None else None


def inspect_person_dataframe(
    person: pd.DataFrame,
) -> tuple[pd.DataFrame, list[list[str]]]:
    """Normalize integer fields and return row-level PERSON contract issues."""
    validate_person_column_names(person.columns, "PERSON data")
    normalized = person.loc[:, OMOP_PERSON_COLUMNS].copy()
    row_issues: list[list[str]] = [[] for _ in range(len(person))]
    normalized_values: dict[str, list[int | None]] = {
        column: [] for column in PERSON_INTEGER_COLUMNS
    }
    normalized_ids: list[int | None] = []

    for position, (_, row) in enumerate(person.iterrows()):
        for column in PERSON_INTEGER_COLUMNS:
            value = row[column]
            if column == "person_id":
                integer_value, identifier_issue = _normalize_identifier(value)
                if identifier_issue is not None:
                    row_issues[position].append(identifier_issue)
            else:
                try:
                    integer_value = normalize_person_integer(value, column)
                except ValueError as exc:
                    row_issues[position].append(str(exc))
                    integer_value = None

            if (
                integer_value is None
                and column in REQUIRED_PERSON_COLUMNS
                and column != "person_id"
            ):
                row_issues[position].append(f"{column} must not be null")

            normalized_values[column].append(integer_value)
            if column == "person_id":
                normalized_ids.append(integer_value)

    id_counts = Counter(value for value in normalized_ids if value is not None)
    for position, person_id in enumerate(normalized_ids):
        if person_id is not None and id_counts[person_id] > 1:
            row_issues[position].append("duplicate person identifier")

    for column, values in normalized_values.items():
        normalized[column] = pd.array(values, dtype="Int64")

    return normalized, row_issues


def validate_person_dataframe(person: pd.DataFrame) -> pd.DataFrame:
    """Return a normalized PERSON frame or raise for any contract violation."""
    normalized, row_issues = inspect_person_dataframe(person)
    invalid_rows = [
        f"record {position + 1}: {'; '.join(issues)}"
        for position, issues in enumerate(row_issues)
        if issues
    ]
    if invalid_rows:
        message = "; ".join(invalid_rows)
        if any("duplicate person identifier" in issues for issues in row_issues):
            raise ValueError(f"PERSON person_id values must be unique; {message}")
        raise ValueError(f"Invalid PERSON data: {message}")
    return normalized


def get_cancelled_mask(source: pd.DataFrame) -> pd.Series:
    """Return a boolean mask for source rows with a nonblank cancellation date."""
    if "storno_datum" not in source.columns:
        return pd.Series(False, index=source.index, dtype=bool)
    cancellation_values = source["storno_datum"].astype("string").str.strip()
    return (cancellation_values.notna() & cancellation_values.ne("").fillna(False)).astype(bool)


def validate_person_records(
    source: pd.DataFrame,
    person: pd.DataFrame,
    earliest_birth_date: date = EARLIEST_VALID_PERSON_BIRTH_DATE,
    as_of_date: date | None = None,
    exclude_cancelled: bool = False,
    report_cancelled: bool = True,
    gender_mapper: PersonGenderMapper | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split valid PERSON rows from quality issues and optionally report cancellations."""
    if len(source) != len(person) or not source.index.equals(person.index):
        raise ValueError("Source and transformed PERSON rows must have matching indexes")
    if "persnr" not in source.columns:
        raise ValueError("Source data is missing required column: persnr")
    if "gebdat" not in source.columns:
        raise ValueError("Source data is missing required column: gebdat")
    if "person_id" not in person.columns:
        raise ValueError("Transformed PERSON data is missing required column: person_id")

    reference_date = as_of_date or date.today()
    parsed_birth_dates = parse_birth_dates(source["gebdat"]).dt.date
    person, person_contract_issues = inspect_person_dataframe(person)
    cancelled_mask = get_cancelled_mask(source)
    normalized_ids: list[int | None] = []
    identifier_issues: list[str | None] = []
    for raw_id in source["persnr"]:
        normalized_id, identifier_issue = _normalize_identifier(raw_id)
        identifier_issues.append(identifier_issue)
        normalized_ids.append(normalized_id)
    id_counts = Counter(value for value in normalized_ids if value is not None)
    gender_conflict_positions = find_gender_conflict_positions(source, gender_mapper)
    issues_by_position: list[list[str]] = [[] for _ in range(len(source))]

    for position in range(len(source)):
        issues = [
            issue
            for issue in person_contract_issues[position]
            if issue
            not in {
                "missing person identifier",
                "invalid person identifier",
                "person identifier outside signed 32-bit integer range",
                "duplicate person identifier",
            }
        ]
        issues_by_position[position].extend(issues)
        issues = issues_by_position[position]
        if position in gender_conflict_positions:
            issues.append("conflicting gender source fields")
        if identifier_issues[position] is not None:
            issues.append(identifier_issues[position] or "")
        elif normalized_ids[position] is not None and id_counts[normalized_ids[position]] > 1:
            issues.append("duplicate person identifier")

        raw_birth_date = source["gebdat"].iloc[position]
        if pd.isna(raw_birth_date) or not str(raw_birth_date).strip():
            issues.append("missing birth date")
            continue

        birth_date = parsed_birth_dates.iloc[position]
        if pd.isna(birth_date):
            issues.append("invalid birth date")
        elif birth_date < earliest_birth_date:
            issues.append(f"birth date before {earliest_birth_date.isoformat()}")
        elif birth_date > reference_date:
            issues.append(f"birth date after {reference_date.isoformat()}")

    report_positions = [
        position
        for position, issues in enumerate(issues_by_position)
        if issues or (report_cancelled and cancelled_mask.iloc[position])
    ]
    valid_positions = [
        position
        for position, issues in enumerate(issues_by_position)
        if not issues and not (exclude_cancelled and cancelled_mask.iloc[position])
    ]

    quality_report = source.iloc[report_positions].copy().reset_index(drop=True)
    quality_report["source_record_number"] = [position + 1 for position in report_positions]
    quality_report["is_cancelled"] = [
        bool(cancelled_mask.iloc[position]) for position in report_positions
    ]
    quality_report["record_status"] = [
        (
            "invalid_and_cancelled"
            if issues_by_position[position] and cancelled_mask.iloc[position]
            else "invalid"
            if issues_by_position[position]
            else "cancelled_excluded"
            if exclude_cancelled
            else "cancelled_retained"
        )
        for position in report_positions
    ]
    quality_report["quality_issues"] = [
        "; ".join(
            issues_by_position[position]
            + (
                ["cancelled source record"]
                if report_cancelled and cancelled_mask.iloc[position]
                else []
            )
        )
        for position in report_positions
    ]
    valid_person = person.iloc[valid_positions].copy().reset_index(drop=True)
    valid_person["person_id"] = pd.Series(
        [normalized_ids[position] for position in valid_positions],
        dtype="int64",
    )
    return valid_person, quality_report
