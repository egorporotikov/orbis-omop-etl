"""Validation helpers for OMOP PERSON records."""

from datetime import date

import pandas as pd

from transform.person_transform import parse_birth_dates


REQUIRED_PERSON_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
}


def validate_person_dataframe(person: pd.DataFrame) -> None:
    """Raise ValueError when a PERSON frame violates core loading requirements."""
    missing = sorted(REQUIRED_PERSON_COLUMNS - set(person.columns))
    if missing:
        raise ValueError(f"PERSON data is missing required columns: {', '.join(missing)}")
    if person["person_id"].isna().any():
        raise ValueError("PERSON person_id values must not be null")
    if person["person_id"].duplicated().any():
        raise ValueError("PERSON person_id values must be unique within the input batch")


def get_cancelled_mask(source: pd.DataFrame) -> pd.Series:
    """Return a boolean mask for source rows with a nonblank cancellation date."""
    if "storno_datum" not in source.columns:
        return pd.Series(False, index=source.index, dtype=bool)
    cancellation_values = source["storno_datum"].astype("string").str.strip()
    return (cancellation_values.notna() & cancellation_values.ne("").fillna(False)).astype(bool)


def validate_person_records(
    source: pd.DataFrame,
    person: pd.DataFrame,
    earliest_birth_date: date = date(1900, 1, 1),
    as_of_date: date | None = None,
    exclude_cancelled: bool = False,
    report_cancelled: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split valid PERSON rows from quality issues and optionally report cancellations."""
    if len(source) != len(person) or not source.index.equals(person.index):
        raise ValueError("Source and transformed PERSON rows must have matching indexes")
    if "gebdat" not in source.columns:
        raise ValueError("Source data is missing required column: gebdat")
    if "person_id" not in person.columns:
        raise ValueError("Transformed PERSON data is missing required column: person_id")

    reference_date = as_of_date or date.today()
    parsed_birth_dates = parse_birth_dates(source["gebdat"]).dt.date
    cancelled_mask = get_cancelled_mask(source)
    normalized_ids = person["person_id"].astype("string").str.strip()
    missing_ids = normalized_ids.isna() | normalized_ids.eq("")
    duplicate_ids = normalized_ids.duplicated(keep=False) & ~missing_ids
    issues_by_position: list[list[str]] = [[] for _ in range(len(source))]

    for position in range(len(source)):
        issues = issues_by_position[position]
        if missing_ids.iloc[position]:
            issues.append("missing person identifier")
        elif duplicate_ids.iloc[position]:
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
    return valid_person, quality_report
