"""Read-only PostgreSQL extraction for ORBIS PERSON source data."""

from collections.abc import Iterable
from numbers import Integral

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Engine

from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
    fetch_dataframe,
    read_only_connection,
    validate_extraction_limits,
)


PERSON_SOURCE_COLUMNS = (
    "persnr",
    "gebdat",
    "geschlecht",
    "sex",
    "storno_datum",
)


def extract_person_postgres(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    person_ids: Iterable[int] | None = None,
) -> pd.DataFrame:
    """Extract PERSON inputs, optionally restricted to a supplied visit cohort."""
    validate_extraction_limits(batch_size, row_limit)
    selected_person_ids: list[int] | None = None
    if person_ids is not None:
        supplied_ids = list(person_ids)
        if any(
            not isinstance(person_id, Integral) or isinstance(person_id, bool)
            for person_id in supplied_ids
        ):
            raise ValueError("person_ids must contain only integers")
        selected_person_ids = sorted({int(person_id) for person_id in supplied_ids})
        if not selected_person_ids:
            return pd.DataFrame(columns=PERSON_SOURCE_COLUMNS)

    with read_only_connection(engine) as connection:
        metadata = MetaData()
        patient = Table("patient", metadata, schema=source_schema, autoload_with=connection)
        natperson = Table("natperson", metadata, schema=source_schema, autoload_with=connection)
        base_statement = select(
            patient.c.persnr.label("persnr"),
            natperson.c.gebdat.label("gebdat"),
            natperson.c.geschlecht.label("geschlecht"),
            natperson.c.sex.label("sex"),
            natperson.c.storno_datum.label("storno_datum"),
        ).select_from(patient.join(natperson, patient.c.persnr == natperson.c.persnr))

        if selected_person_ids is None:
            statement = base_statement.order_by(patient.c.persnr)
            if row_limit is not None:
                statement = statement.limit(row_limit)
            return fetch_dataframe(
                connection,
                statement,
                batch_size=batch_size,
                row_limit=row_limit,
            )

        frames: list[pd.DataFrame] = []
        remaining = row_limit
        for start in range(0, len(selected_person_ids), batch_size):
            id_batch = selected_person_ids[start : start + batch_size]
            statement = (
                base_statement.where(patient.c.persnr.in_(id_batch))
                .order_by(patient.c.persnr)
            )
            if remaining is not None:
                statement = statement.limit(remaining)
            frame = fetch_dataframe(
                connection,
                statement,
                batch_size=batch_size,
                row_limit=remaining,
            )
            frames.append(frame)
            if remaining is not None:
                remaining -= len(frame)
                if remaining == 0:
                    break

        return (
            pd.concat(frames, ignore_index=True)
            if frames
            else pd.DataFrame(columns=PERSON_SOURCE_COLUMNS)
        )
