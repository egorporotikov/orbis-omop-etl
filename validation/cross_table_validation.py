"""Aggregate referential checks between OMOP PERSON and VISIT_OCCURRENCE."""

import pandas as pd

from transform.visit_occurrence_transform import is_omop_integer, parse_integer


def summarize_person_visit_references(
    person: pd.DataFrame,
    visits: pd.DataFrame,
) -> dict[str, int]:
    """Count visit PERSON references found in the matching PERSON cohort."""
    for frame_name, frame in (("PERSON", person), ("VISIT_OCCURRENCE", visits)):
        if "person_id" not in frame.columns:
            raise ValueError(f"{frame_name} data is missing required column: person_id")

    person_ids = {
        person_id
        for value in person["person_id"]
        if is_omop_integer(person_id := parse_integer(value))
    }
    visit_ids = [parse_integer(value) for value in visits["person_id"]]
    matches = [
        person_id is not None
        and is_omop_integer(person_id)
        and person_id in person_ids
        for person_id in visit_ids
    ]
    distinct_visit_ids = {
        person_id
        for person_id in visit_ids
        if is_omop_integer(person_id)
    }
    distinct_missing_ids = {
        person_id
        for person_id, matched in zip(visit_ids, matches)
        if not matched and is_omop_integer(person_id)
    }

    matched_visits = sum(matches)
    return {
        "person_rows_checked": len(person),
        "visit_rows_checked": len(visits),
        "distinct_visit_person_ids": len(distinct_visit_ids),
        "visits_with_person_reference": matched_visits,
        "visits_with_missing_person_reference": len(visits) - matched_visits,
        "distinct_missing_person_ids": len(distinct_missing_ids),
    }
