"""Read-only extraction of attendance intervals for a selected fall cohort."""

from collections.abc import Sequence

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


VISIT_DETAIL_EXTRACT_COLUMNS = (
    "fallid",
    "fallaufenthaltid",
    "movementtype",
    "staytypeid",
    "beginn",
    "ende",
    "oebeneid_station",
    "oebeneid_department",
)


def extract_visit_detail_postgres(
    engine: Engine,
    fall_ids: Sequence[object] | None = None,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    *,
    detail_ids: Sequence[object] | None = None,
) -> pd.DataFrame:
    """Fetch attendance intervals for selected fall IDs or explicit attendance IDs.

    Both selectors stay inside the prototype selection (movementtype 157114 and
    staytypeid 11); an explicit ``detail_ids`` request that falls outside it
    yields no rows rather than bypassing the selection rule.
    """
    validate_extraction_limits(batch_size, row_limit)
    selected_ids = (
        []
        if fall_ids is None
        else list(dict.fromkeys(value for value in fall_ids if not pd.isna(value)))
    )
    selected_details = (
        []
        if detail_ids is None
        else list(dict.fromkeys(value for value in detail_ids if not pd.isna(value)))
    )
    if not selected_ids and not selected_details:
        return pd.DataFrame(columns=VISIT_DETAIL_EXTRACT_COLUMNS)

    with read_only_connection(engine) as connection:
        fall_aufenthalt = Table(
            "fall_aufenthalt",
            MetaData(),
            schema=source_schema,
            autoload_with=connection,
        )
        conditions = [
            fall_aufenthalt.c.movementtype == 157114,
            fall_aufenthalt.c.staytypeid == 11,
        ]
        if selected_ids:
            conditions.append(fall_aufenthalt.c.fallid.in_(selected_ids))
        if selected_details:
            conditions.append(fall_aufenthalt.c.fallaufenthaltid.in_(selected_details))
        statement = (
            select(
                fall_aufenthalt.c.fallid,
                fall_aufenthalt.c.fallaufenthaltid,
                fall_aufenthalt.c.movementtype,
                fall_aufenthalt.c.staytypeid,
                fall_aufenthalt.c.beginn,
                fall_aufenthalt.c.ende,
                fall_aufenthalt.c.oebeneid_station,
                fall_aufenthalt.c.oebeneid_department,
            )
            .where(*conditions)
            .order_by(
                fall_aufenthalt.c.fallid,
                fall_aufenthalt.c.beginn,
                fall_aufenthalt.c.ende,
                fall_aufenthalt.c.fallaufenthaltid,
            )
        )
        if row_limit is not None:
            statement = statement.limit(row_limit)
        return fetch_dataframe(
            connection,
            statement,
            batch_size=batch_size,
            row_limit=row_limit,
        )
