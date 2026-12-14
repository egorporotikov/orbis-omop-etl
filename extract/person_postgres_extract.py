"""Read-only PostgreSQL extraction for ORBIS PERSON source data."""

from collections.abc import Iterable
from datetime import date
from numbers import Integral
from typing import Literal

import pandas as pd
from sqlalchemy import MetaData, Table, func, select
from sqlalchemy.engine import Engine

from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
    fetch_dataframe,
    read_only_connection,
    validate_extraction_limits,
)
from shared.person_constants import EARLIEST_VALID_PERSON_BIRTH_DATE


PERSON_SOURCE_COLUMNS = (
    "persnr",
    "gebdat",
    "geschlecht",
    "sex",
    "storno_datum",
)
PersonSelectionMode = Literal["all", "missing-in-omop"]


def extract_person_postgres(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    person_ids: Iterable[int] | None = None,
    selection_mode: PersonSelectionMode = "all",
    target_schema: str = "dev_omop",
) -> pd.DataFrame:
    """Extract PERSON inputs, optionally filtered to IDs missing from OMOP."""
    validate_extraction_limits(batch_size, row_limit)
    if selection_mode not in {"all", "missing-in-omop"}:
        raise ValueError("selection_mode must be 'all' or 'missing-in-omop'")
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
        source_join = patient.join(
            natperson,
            patient.c.persnr == natperson.c.persnr,
        )
        if selection_mode == "missing-in-omop":
            target_person = Table(
                "person",
                metadata,
                schema=target_schema,
                autoload_with=connection,
            )
            source_join = source_join.outerjoin(
                target_person,
                target_person.c.person_id == patient.c.persnr,
            )

        base_statement = select(
            patient.c.persnr.label("persnr"),
            natperson.c.gebdat.label("gebdat"),
            natperson.c.geschlecht.label("geschlecht"),
            natperson.c.sex.label("sex"),
            natperson.c.storno_datum.label("storno_datum"),
        ).select_from(source_join)
        if selection_mode == "missing-in-omop":
            birth_date = func.date(natperson.c.gebdat)
            base_statement = base_statement.where(
                target_person.c.person_id.is_(None),
                birth_date >= EARLIEST_VALID_PERSON_BIRTH_DATE,
                birth_date <= date.today(),
                natperson.c.storno_datum.is_(None),
            )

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
