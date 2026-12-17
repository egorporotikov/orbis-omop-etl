"""Validated, explicitly opt-in loading of OMOP PERSON CSV files."""

import logging
from pathlib import Path

import pandas as pd
from sqlalchemy.engine import Engine

from load.person_loader_common import (
    DEFAULT_PERSON_LOAD_BATCH_SIZE,
    LoadResult,
    REPORT_COLUMNS,
    load_person_batches,
    validate_person_input_columns,
    validate_person_load_batch_size,
    write_invalid_input_report,
)
from shared.person_identifier import PERSON_ID_MAX, PERSON_ID_MIN
from validation.person_validation import inspect_person_dataframe


ID_MIN = PERSON_ID_MIN
ID_MAX = PERSON_ID_MAX
LOGGER = logging.getLogger("orbis_omop.person_loader")


def _parse_source(source: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return normalized source rows and the legacy row-level validation report."""
    normalized, row_issues = inspect_person_dataframe(source)
    report = pd.DataFrame(
        {
            "record_number": range(1, len(source) + 1),
            "person_id": normalized["person_id"].astype("string").reset_index(drop=True),
            "validation_issues": ["; ".join(issues) for issues in row_issues],
            "load_status": ["invalid" if issues else "ready" for issues in row_issues],
        },
        columns=REPORT_COLUMNS,
    )
    valid_positions = [
        position for position, issues in enumerate(row_issues) if not issues
    ]
    return report, normalized.iloc[valid_positions].reset_index(drop=True)


def load_person_csv(
    engine: Engine,
    input_csv: str | Path,
    report_csv: str | Path,
    target_schema: str = "dev_omop",
    execute: bool = False,
    batch_size: int = DEFAULT_PERSON_LOAD_BATCH_SIZE,
) -> LoadResult:
    """Stream, validate, and optionally load a PERSON CSV in bounded batches."""
    validate_person_load_batch_size(batch_size)
    input_path = Path(input_csv)
    report_path = Path(report_csv)
    header = pd.read_csv(input_path, dtype={"person_id": "string"}, nrows=0)
    try:
        validate_person_input_columns(header.columns, "PERSON data")
    except ValueError as exc:
        write_invalid_input_report(report_path, str(exc))
        LOGGER.warning(
            "PERSON load rejected input schema",
            extra={"event": "person_load_invalid_input", "report_path": str(report_path)},
        )
        raise

    def source_batches():
        yield from pd.read_csv(
            input_path,
            dtype={"person_id": "string"},
            parse_dates=["birth_datetime"],
            chunksize=batch_size,
        )

    return load_person_batches(
        engine,
        source_batches,
        target_schema=target_schema,
        execute=execute,
        batch_size=batch_size,
        report_path=report_path,
    )
