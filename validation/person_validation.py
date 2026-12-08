"""Validation helpers for OMOP PERSON records."""

import pandas as pd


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
