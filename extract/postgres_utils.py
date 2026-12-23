"""Shared read-only PostgreSQL extraction utilities."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import pandas as pd
from sqlalchemy import Connection
from sqlalchemy.engine import Engine
from sqlalchemy.sql import Executable


DEFAULT_POSTGRES_BATCH_SIZE = 1000
DEFAULT_POSTGRES_ROW_LIMIT = 50


def validate_extraction_limits(batch_size: int, row_limit: int | None) -> None:
    """Validate extraction bounds before opening a database connection."""
    if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if row_limit is not None and (
        not isinstance(row_limit, int) or isinstance(row_limit, bool) or row_limit < 1
    ):
        raise ValueError("row_limit must be a positive integer or None")


@contextmanager
def read_only_connection(engine: Engine) -> Generator[Connection, None, None]:
    """Open a transaction that PostgreSQL will reject if it attempts a write.

    ``SET LOCAL cursor_tuple_fraction = 1.0`` (measured 2026-12-23): ``fetch_dataframe``
    streams through a server-side cursor, and the planner then biases every plan toward
    fast startup. Bounded single-record extractions materialize the FULL result anyway, so
    the cursor plan cost more than ten times the full-result plan (12.6 s vs 1.2 s on the
    diagnosis chain of one person). This is a connection-local planner hint - it changes no
    data, no schema and no read-only guarantee.
    """
    with engine.connect() as connection:
        with connection.begin():
            if connection.dialect.name == "postgresql":
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql("SET LOCAL cursor_tuple_fraction = 1.0")
            yield connection


def fetch_dataframe(
    connection: Connection,
    statement: Executable,
    *,
    batch_size: int,
    row_limit: int | None = None,
) -> pd.DataFrame:
    """Fetch a SELECT result incrementally without logging or persisting rows."""
    validate_extraction_limits(batch_size, row_limit)
    result = connection.execution_options(stream_results=True).execute(statement)
    mappings = result.mappings()
    columns = list(result.keys())
    records: list[dict[str, Any]] = []
    remaining = row_limit

    while remaining is None or remaining > 0:
        fetch_size = batch_size if remaining is None else min(batch_size, remaining)
        batch = mappings.fetchmany(fetch_size)
        if not batch:
            break
        records.extend(dict(row) for row in batch)
        if remaining is not None:
            remaining -= len(batch)

    return pd.DataFrame.from_records(records, columns=columns)
