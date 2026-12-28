"""Validated, explicitly opt-in loading of PERSON DataFrames."""

from collections.abc import Iterator
from pathlib import Path

import pandas as pd
from sqlalchemy.engine import Connection, Engine

from load.person_loader_common import (
    DEFAULT_PERSON_LOAD_BATCH_SIZE,
    LoadResult,
    load_person_batches,
    validate_person_input_columns,
    validate_person_load_batch_size,
    write_invalid_input_report,
)


def load_person(
    engine: Engine,
    person: pd.DataFrame,
    target_schema: str = "dev_omop",
    execute: bool = False,
    batch_size: int = DEFAULT_PERSON_LOAD_BATCH_SIZE,
    report_path: str | Path | None = None,
    in_memory_identifier_index: bool = False,
    connection: Connection | None = None,
) -> LoadResult:
    """Validate a PERSON DataFrame and process it in bounded batches.

    ``connection`` runs the load inside an externally owned transaction (single-patient write
    mode); ``None`` keeps the loader's own transaction, unchanged.
    """
    validate_person_load_batch_size(batch_size)
    try:
        validate_person_input_columns(person.columns, "PERSON data")
    except ValueError as exc:
        if report_path is not None:
            write_invalid_input_report(Path(report_path), str(exc))
        raise

    def source_batches() -> Iterator[pd.DataFrame]:
        for start in range(0, len(person), batch_size):
            yield person.iloc[start : start + batch_size]

    return load_person_batches(
        engine,
        source_batches,
        target_schema=target_schema,
        execute=execute,
        batch_size=batch_size,
        report_path=Path(report_path) if report_path is not None else None,
        reject_invalid=True,
        in_memory_identifier_index=in_memory_identifier_index,
        connection=connection,
    )
