"""Target loading helpers for the OMOP PERSON table."""

import pandas as pd
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from validation.person_validation import validate_person_dataframe


def load_person(
    engine: Engine,
    person: pd.DataFrame,
    target_schema: str = "dev_omop",
) -> int:
    """Append validated rows to an existing OMOP PERSON table."""
    validate_person_dataframe(person)
    inspector = inspect(engine)
    if not inspector.has_table("person", schema=target_schema):
        raise ValueError(
            f"Target table {target_schema}.person does not exist; create the OMOP CDM schema first"
        )

    with engine.begin() as connection:
        person.to_sql(
            "person",
            connection,
            schema=target_schema,
            if_exists="append",
            index=False,
            method="multi",
        )
    return len(person)
