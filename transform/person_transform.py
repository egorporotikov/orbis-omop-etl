"""Transformation helpers for the OMOP PERSON table."""

from collections.abc import Mapping

import pandas as pd

from shared.person_gender_mapping import (
    PersonGenderMapper,
    PersonGenderMappingStatus,
    find_gender_conflict_positions,
    get_default_person_gender_mapper,
)
from shared.person_identifier import normalize_person_identifier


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
    gender_mapper: PersonGenderMapper | None = None,
) -> pd.DataFrame:
    """Transform ORBIS patient rows into OMOP PERSON columns."""
    missing = sorted(REQUIRED_SOURCE_COLUMNS - set(source.columns))
    if missing:
        raise ValueError(f"Source data is missing required columns: {', '.join(missing)}")

    mapping: dict[str, int] = {}
    if gender_mapping is not None:
        mapping.update(
            {str(code).strip().upper(): concept_id for code, concept_id in gender_mapping.items()}
        )

    normalized_ids: list[int | None] = []
    for value in source["persnr"]:
        try:
            normalized_id = normalize_person_identifier(value)
        except ValueError:
            normalized_id = None
        normalized_ids.append(normalized_id)
    person_id = pd.Series(normalized_ids, index=source.index, dtype="Int64")
    person_source_value = source["persnr"].astype("string")
    gender_source_value = source["geschlecht"].astype("string")
    if "sex" in source.columns:
        sex_source_value = source["sex"].astype("string")
        primary_blank = (
            gender_source_value.isna()
            | gender_source_value.str.strip().eq("").fillna(False)
        )
        secondary_present = (
            sex_source_value.notna() & sex_source_value.str.strip().ne("").fillna(False)
        )
        gender_source_value = gender_source_value.mask(
            primary_blank & secondary_present,
            sex_source_value,
        )

    resolved_gender_mapper = gender_mapper or get_default_person_gender_mapper()
    gender_conflicts = find_gender_conflict_positions(source, resolved_gender_mapper)
    gender_concept_ids: list[int] = []
    for position in range(len(source)):
        raw_gender = source["geschlecht"].iloc[position]
        primary = resolved_gender_mapper.resolve(
            "geschlecht",
            None if pd.isna(raw_gender) else str(raw_gender),
        )
        if "sex" in source.columns:
            raw_sex = source["sex"].iloc[position]
            secondary = resolved_gender_mapper.resolve(
                "sex",
                None if pd.isna(raw_sex) else str(raw_sex),
            )
        else:
            secondary = None

        primary_present = (
            not pd.isna(raw_gender) and bool(str(raw_gender).strip())
        )
        if position in gender_conflicts:
            concept_id = 0
        else:
            selected = (
                primary
                if primary_present or secondary is None
                else secondary
            )
            concept_id = (
                selected.target_concept_id
                if selected.status is PersonGenderMappingStatus.MAPPED
                else 0
            )

        source_value = gender_source_value.iloc[position]
        normalized_code = (
            "" if pd.isna(source_value) else str(source_value).strip().upper()
        )
        if normalized_code in mapping and position not in gender_conflicts:
            concept_id = mapping[normalized_code]
        gender_concept_ids.append(concept_id or 0)

    birth_dates = parse_birth_dates(source["gebdat"])

    return pd.DataFrame(
        {
            "person_id": person_id,
            "gender_concept_id": pd.Series(gender_concept_ids, index=source.index, dtype="int64"),
            "year_of_birth": birth_dates.dt.year.astype("Int64"),
            "month_of_birth": birth_dates.dt.month.astype("Int64"),
            "day_of_birth": birth_dates.dt.day.astype("Int64"),
            "birth_datetime": birth_dates,
            "race_concept_id": 0,
            "ethnicity_concept_id": 0,
            "location_id": pd.NA,
            "provider_id": pd.NA,
            "care_site_id": pd.NA,
            "person_source_value": person_source_value,
            "gender_source_value": gender_source_value,
            "gender_source_concept_id": 0,
            "race_source_value": pd.NA,
            "race_source_concept_id": 0,
            "ethnicity_source_value": pd.NA,
            "ethnicity_source_concept_id": 0,
        },
        index=source.index,
    ).loc[:, OMOP_PERSON_COLUMNS]
