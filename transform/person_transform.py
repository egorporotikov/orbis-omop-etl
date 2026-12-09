"""Transformation helpers for the OMOP PERSON table."""

from collections.abc import Mapping

import pandas as pd


DEFAULT_GENDER_MAPPING = {
    "M": 8507,
    "W": 8532,
    "U": 0,
    "D": 0,
    "X": 0,
    "": 0,
}

REQUIRED_SOURCE_COLUMNS = {"persnr", "gebdat", "geschlecht"}
OMOP_PERSON_COLUMNS = (
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "birth_datetime",
    "race_concept_id",
    "ethnicity_concept_id",
    "location_id",
    "provider_id",
    "care_site_id",
    "person_source_value",
    "gender_source_value",
    "gender_source_concept_id",
    "race_source_value",
    "race_source_concept_id",
    "ethnicity_source_value",
    "ethnicity_source_concept_id",
)


def parse_birth_dates(values: pd.Series) -> pd.Series:
    """Parse ORBIS dates, preferring German day-first formats."""
    return pd.to_datetime(values, format="mixed", dayfirst=True, errors="coerce")


def transform_person(
    source: pd.DataFrame,
    gender_mapping: Mapping[str, int] | None = None,
) -> pd.DataFrame:
    """Transform ORBIS patient rows into OMOP PERSON columns."""
    missing = sorted(REQUIRED_SOURCE_COLUMNS - set(source.columns))
    if missing:
        raise ValueError(f"Source data is missing required columns: {', '.join(missing)}")

    mapping = dict(DEFAULT_GENDER_MAPPING)
    if gender_mapping is not None:
        mapping.update(
            {str(code).strip().upper(): concept_id for code, concept_id in gender_mapping.items()}
        )

    person_id = source["persnr"].astype("string").str.strip()
    gender_source_value = source["geschlecht"].astype("string")
    if "sex" in source.columns:
        gender_source_value = gender_source_value.fillna(source["sex"].astype("string"))

    normalized_gender = gender_source_value.fillna("").str.strip().str.upper()
    birth_dates = parse_birth_dates(source["gebdat"])

    return pd.DataFrame(
        {
            "person_id": person_id,
            "gender_concept_id": normalized_gender.map(mapping).fillna(0).astype("int64"),
            "year_of_birth": birth_dates.dt.year.astype("Int64"),
            "month_of_birth": birth_dates.dt.month.astype("Int64"),
            "day_of_birth": birth_dates.dt.day.astype("Int64"),
            "birth_datetime": pd.NaT,
            "race_concept_id": 0,
            "ethnicity_concept_id": 0,
            "location_id": pd.NA,
            "provider_id": pd.NA,
            "care_site_id": pd.NA,
            "person_source_value": person_id,
            "gender_source_value": gender_source_value,
            "gender_source_concept_id": 0,
            "race_source_value": pd.NA,
            "race_source_concept_id": 0,
            "ethnicity_source_value": pd.NA,
            "ethnicity_source_concept_id": 0,
        },
        index=source.index,
    ).loc[:, OMOP_PERSON_COLUMNS]
