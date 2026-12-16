"""Read-only PostgreSQL extraction for ORBIS VISIT_OCCURRENCE source data."""

from collections.abc import Iterable
from numbers import Integral
from typing import Literal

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
from transform.visit_occurrence_transform import is_omop_integer


FALL_STATUS_SOURCE_COLUMNS = ("fallid", "fallstatusid")
SelectionMode = Literal["completed", "all"]


def extract_visit_occurrence_postgres(
    engine: Engine,
    source_schema: str = "orbis",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
    selection_mode: SelectionMode = "completed",
    visit_ids: Iterable[int] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract falls by selection mode and all statuses for those falls."""
    validate_extraction_limits(batch_size, row_limit)
    if selection_mode not in {"completed", "all"}:
        raise ValueError("selection_mode must be 'completed' or 'all'")
    selected_visit_ids: list[int] | None = None
    if visit_ids is not None:
        supplied_ids = list(visit_ids)
        if any(
            not isinstance(visit_id, Integral) or isinstance(visit_id, bool)
            for visit_id in supplied_ids
        ):
            raise ValueError("visit_ids must contain only integers")
        selected_visit_ids = sorted({int(visit_id) for visit_id in supplied_ids})
        if any(not is_omop_integer(visit_id) for visit_id in selected_visit_ids):
            raise ValueError("visit_ids must fit the signed 32-bit integer range")

    with read_only_connection(engine) as connection:
        metadata = MetaData()
        fall = Table("fall", metadata, schema=source_schema, autoload_with=connection)
        fall_status = Table(
            "fall_status",
            metadata,
            schema=source_schema,
            autoload_with=connection,
        )
        fall_statement = (
            select(
                fall.c.fallid,
                fall.c.persnr,
                fall.c.aufndat,
                fall.c.entldat,
                fall.c.falltyp,
            )
        )
        if selection_mode == "completed":
            fall_statement = fall_statement.where(fall.c.falltyp == 2)
        if selected_visit_ids is not None:
            fall_statement = fall_statement.where(fall.c.fallid.in_(selected_visit_ids))
        fall_statement = fall_statement.order_by(fall.c.fallid)
        if row_limit is not None:
            fall_statement = fall_statement.limit(row_limit)
        falls = fetch_dataframe(
            connection,
            fall_statement,
            batch_size=batch_size,
            row_limit=row_limit,
        )

        fall_ids = falls["fallid"].tolist()
        status_batches: list[pd.DataFrame] = []
        for start in range(0, len(fall_ids), batch_size):
            fall_id_batch = fall_ids[start : start + batch_size]
            status_statement = (
                select(
                    fall_status.c.fallid.label("fallid"),
                    fall_status.c.fallstatus.label("fallstatusid"),
                )
                .where(fall_status.c.fallid.in_(fall_id_batch))
                .order_by(fall_status.c.fallid, fall_status.c.fallstatus)
            )
            status_batches.append(
                fetch_dataframe(
                    connection,
                    status_statement,
                    batch_size=batch_size,
                )
            )

        if status_batches:
            statuses = pd.concat(status_batches, ignore_index=True)
        else:
            statuses = pd.DataFrame(columns=FALL_STATUS_SOURCE_COLUMNS)
        return falls, statuses
