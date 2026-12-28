"""Shared, bounded-memory PERSON loading and reporting helpers."""

from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from dataclasses import dataclass
import logging
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Any

import pandas as pd
from sqlalchemy import Table, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from shared.table_reflection import reflected_table

from extract.postgres_utils import read_only_connection
from validation.person_validation import (
    PERSON_INTEGER_COLUMNS,
    REQUIRED_PERSON_COLUMNS,
    inspect_person_dataframe,
    validate_person_column_names,
)


LOGGER = logging.getLogger("orbis_omop.person_loader")
DEFAULT_PERSON_LOAD_BATCH_SIZE = 1000
EXISTING_ID_QUERY_CHUNK_SIZE = 1000
REPORT_COLUMNS = (
    "record_number",
    "person_id",
    "validation_issues",
    "load_status",
)


@dataclass(frozen=True)
class LoadResult:
    """Aggregate quality and load counts for a dry run or committed load."""

    input_rows: int
    valid_rows: int
    existing_rows: int
    loaded_rows: int
    invalid_rows: int
    dry_run: bool
    report_path: Path | None


class _InputIdIndex:
    """Disk-backed index for detecting duplicate IDs across input batches."""

    def __init__(self, path: Path | None) -> None:
        self._connection = sqlite3.connect(":memory:" if path is None else path)
        self._connection.execute(
            """
            CREATE TABLE input_ids (
                person_id INTEGER PRIMARY KEY,
                occurrence_count INTEGER NOT NULL
            )
            """
        )

    def add(self, person_ids: Iterable[int]) -> None:
        self._connection.executemany(
            """
            INSERT INTO input_ids(person_id, occurrence_count) VALUES (?, 1)
            ON CONFLICT(person_id) DO UPDATE
            SET occurrence_count = occurrence_count + 1
            """,
            ((person_id,) for person_id in person_ids),
        )
        self._connection.commit()

    def duplicates(self, person_ids: Iterable[int]) -> set[int]:
        identifiers = list(dict.fromkeys(person_ids))
        duplicates: set[int] = set()
        for start in range(0, len(identifiers), 800):
            batch = identifiers[start : start + 800]
            placeholders = ", ".join("?" for _ in batch)
            statement = (
                "SELECT person_id FROM input_ids "
                f"WHERE occurrence_count > 1 AND person_id IN ({placeholders})"
            )
            duplicates.update(
                int(row[0]) for row in self._connection.execute(statement, batch)
            )
        return duplicates

    @property
    def duplicate_row_count(self) -> int:
        result = self._connection.execute(
            "SELECT COALESCE(SUM(occurrence_count), 0) "
            "FROM input_ids WHERE occurrence_count > 1"
        ).fetchone()
        return int(result[0])

    def close(self) -> None:
        self._connection.close()


def validate_person_load_batch_size(batch_size: int) -> None:
    """Reject invalid batch sizes before reading input or opening a connection."""
    if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")


def validate_person_input_columns(columns: Iterable[str], context: str) -> None:
    validate_person_column_names(columns, context)


def write_invalid_input_report(report_path: str | Path | None, message: str) -> None:
    if report_path is None:
        return
    report = pd.DataFrame(
        [
            {
                "record_number": 0,
                "person_id": "",
                "validation_issues": message,
                "load_status": "invalid_input",
            }
        ],
        columns=REPORT_COLUMNS,
    )
    _write_report(report, Path(report_path))


def _write_report(report: pd.DataFrame, report_path: Path) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(report_path, index=False)


def load_person_batches(
    engine: Engine,
    source_batches: Callable[[], Iterable[pd.DataFrame]],
    *,
    target_schema: str,
    execute: bool,
    batch_size: int,
    report_path: str | Path | None = None,
    reject_invalid: bool = False,
    in_memory_identifier_index: bool = False,
    connection: Connection | None = None,
) -> LoadResult:
    """Load replayable source batches in one transaction with a bounded working set.

    ``connection`` runs this loader inside an externally owned transaction (single-patient
    write mode): all guards stay on the same code path, but commit/rollback belong to the
    caller. ``None`` keeps the loader's own transaction, unchanged.
    """
    validate_person_load_batch_size(batch_size)
    resolved_report_path = None if report_path is None else Path(report_path)
    if in_memory_identifier_index and execute:
        raise ValueError("in-memory PERSON identifier indexing is restricted to dry-runs")
    if connection is not None and in_memory_identifier_index:
        raise ValueError("an external transaction connection cannot be inspected in memory")
    if in_memory_identifier_index and resolved_report_path is not None:
        raise ValueError(
            "in-memory PERSON dry-runs cannot write row-level load reports"
        )
    workspace_context = (
        nullcontext(None)
        if in_memory_identifier_index
        else tempfile.TemporaryDirectory(prefix="orbis-person-load-")
    )
    with workspace_context as temporary_directory:
        index_path = (
            None
            if temporary_directory is None
            else Path(temporary_directory) / "person_ids.sqlite3"
        )
        id_index = _InputIdIndex(index_path)
        input_rows = 0
        invalid_input_count = 0
        first_invalid_issue: str | None = None
        try:
            for source_batch in source_batches():
                normalized, row_issues = inspect_person_dataframe(source_batch)
                input_rows += len(source_batch)
                invalid_input_count += sum(bool(issues) for issues in row_issues)
                if first_invalid_issue is None:
                    first_invalid_issue = next(
                        (issue for issues in row_issues for issue in issues),
                        None,
                    )
                person_ids = [
                    int(person_id)
                    for person_id in normalized["person_id"]
                    if not pd.isna(person_id)
                ]
                id_index.add(person_ids)

            if reject_invalid and (
                invalid_input_count or id_index.duplicate_row_count
            ):
                if resolved_report_path is not None:
                    _write_rejected_dataframe_report(
                        source_batches,
                        id_index,
                        resolved_report_path,
                    )
                if id_index.duplicate_row_count:
                    raise ValueError("PERSON person_id values must be unique")
                raise ValueError(first_invalid_issue or "Invalid PERSON data")

            temporary_report = (
                None
                if temporary_directory is None
                else Path(temporary_directory) / "report.csv"
            )
            counters: Counter[str] = Counter()
            processed_rows = 0
            try:
                report_file = None
                if resolved_report_path is not None and temporary_report is not None:
                    report_file = temporary_report.open(
                        "w",
                        encoding="utf-8",
                        newline="",
                    )
                try:
                    if connection is not None:
                        table = _reflect_person_table(connection, target_schema)
                        _validate_target_columns(table)
                        processed_rows = _process_batches(
                            connection,
                            table,
                            source_batches,
                            id_index,
                            counters,
                            report_file,
                            batch_size,
                            execute=execute,
                        )
                    elif execute:
                        with engine.begin() as connection:
                            table = _reflect_person_table(connection, target_schema)
                            _validate_target_columns(table)
                            processed_rows = _process_batches(
                                connection,
                                table,
                                source_batches,
                                id_index,
                                counters,
                                report_file,
                                batch_size,
                                execute=True,
                            )
                    else:
                        with read_only_connection(engine) as connection:
                            table = _reflect_person_table(connection, target_schema)
                            _validate_target_columns(table)
                            processed_rows = _process_batches(
                                connection,
                                table,
                                source_batches,
                                id_index,
                                counters,
                                report_file,
                                batch_size,
                                execute=False,
                            )
                finally:
                    if report_file is not None:
                        report_file.close()
            except SQLAlchemyError as exc:
                if resolved_report_path is not None:
                    _write_error_report(
                        source_batches,
                        id_index,
                        resolved_report_path,
                        "database_error",
                        f"database operation failed: {exc.__class__.__name__}",
                    )
                LOGGER.error(
                    "PERSON load database operation failed",
                    extra={
                        "event": "person_load_database_error",
                        "error_type": type(exc).__name__,
                        "report_path": (
                            None if resolved_report_path is None else str(resolved_report_path)
                        ),
                    },
                )
                raise
            except ValueError as exc:
                if resolved_report_path is not None:
                    _write_error_report(
                        source_batches,
                        id_index,
                        resolved_report_path,
                        "target_schema_error",
                        str(exc),
                    )
                raise

            if processed_rows != input_rows:
                raise ValueError("PERSON source row count changed while processing batches")
            if resolved_report_path is not None and temporary_report is not None:
                resolved_report_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(temporary_report, resolved_report_path)

            valid_rows = sum(
                counters[status]
                for status in ("dry_run_ready", "already_exists", "loaded")
            )
            return LoadResult(
                input_rows=input_rows,
                valid_rows=valid_rows,
                existing_rows=counters["already_exists"],
                loaded_rows=counters["loaded"],
                invalid_rows=counters["invalid"],
                dry_run=not execute,
                report_path=resolved_report_path,
            )
        finally:
            id_index.close()


def _process_batches(
    connection: Connection,
    table: Table,
    source_batches: Callable[[], Iterable[pd.DataFrame]],
    id_index: _InputIdIndex,
    counters: Counter[str],
    report_file: Any,
    batch_size: int,
    *,
    execute: bool,
) -> int:
    record_offset = 0
    query_batch_size = min(batch_size, EXISTING_ID_QUERY_CHUNK_SIZE)
    for source_batch in source_batches():
        report, valid = _parse_batch(source_batch, record_offset, id_index)
        record_offset += len(source_batch)
        ready_ids = [int(value) for value in valid["person_id"].tolist()]
        existing = _find_existing_ids(connection, table, ready_ids, query_batch_size)
        _mark_existing(report, valid, existing)
        new_records = [
            _clean_record(record)
            for record in valid.to_dict(orient="records")
            if record["person_id"] not in existing
        ]
        if execute:
            if new_records:
                connection.execute(table.insert(), new_records)
            report.loc[report["load_status"] == "ready", "load_status"] = "loaded"
        else:
            report.loc[report["load_status"] == "ready", "load_status"] = "dry_run_ready"
        counters.update(report["load_status"].tolist())
        if report_file is not None:
            report.to_csv(
                report_file,
                index=False,
                header=report_file.tell() == 0,
            )
    return record_offset


def _parse_batch(
    source: pd.DataFrame,
    record_offset: int,
    id_index: _InputIdIndex,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    validate_person_column_names(source.columns, "PERSON data")
    normalized, row_issues = inspect_person_dataframe(source)
    person_ids = [
        int(person_id)
        for person_id in normalized["person_id"]
        if not pd.isna(person_id)
    ]
    duplicate_ids = id_index.duplicates(person_ids)
    original_ids = source["person_id"].astype("string").reset_index(drop=True)
    issues_by_position: list[list[str]] = []
    for position, issues in enumerate(row_issues):
        issues = list(issues)
        normalized_id = normalized["person_id"].iloc[position]
        if (
            not pd.isna(normalized_id)
            and int(normalized_id) in duplicate_ids
            and "duplicate person identifier" not in issues
        ):
            issues.append("duplicate person identifier")
        issues_by_position.append(issues)

    report = pd.DataFrame(
        {
            "record_number": range(record_offset + 1, record_offset + len(source) + 1),
            "person_id": original_ids,
            "validation_issues": [""] * len(source),
            "load_status": ["ready"] * len(source),
        },
        columns=REPORT_COLUMNS,
    )
    valid_positions: list[int] = []
    for position, issues in enumerate(issues_by_position):
        report.at[position, "validation_issues"] = "; ".join(issues)
        report.at[position, "load_status"] = "invalid" if issues else "ready"
        if not issues:
            valid_positions.append(position)
    valid = normalized.iloc[valid_positions].reset_index(drop=True)
    return report, valid


def _write_rejected_dataframe_report(
    source_batches: Callable[[], Iterable[pd.DataFrame]],
    id_index: _InputIdIndex,
    report_path: Path,
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    record_offset = 0
    with report_path.open("w", encoding="utf-8", newline="") as output:
        for source_batch in source_batches():
            report, _ = _parse_batch(source_batch, record_offset, id_index)
            record_offset += len(source_batch)
            report.loc[report["load_status"] == "ready", "load_status"] = (
                "not_loaded_invalid_input"
            )
            report.to_csv(output, index=False, header=output.tell() == 0)
        if record_offset == 0:
            _write_empty_report(output)


def _write_error_report(
    source_batches: Callable[[], Iterable[pd.DataFrame]],
    id_index: _InputIdIndex,
    report_path: Path,
    status: str,
    issue: str,
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    record_offset = 0
    with report_path.open("w", encoding="utf-8", newline="") as output:
        for source_batch in source_batches():
            report, _ = _parse_batch(source_batch, record_offset, id_index)
            record_offset += len(source_batch)
            ready = report["load_status"] == "ready"
            report.loc[ready, "load_status"] = status
            report.loc[ready, "validation_issues"] = issue
            report.to_csv(output, index=False, header=output.tell() == 0)
        if record_offset == 0:
            _write_empty_report(output)


def _write_empty_report(output: Any) -> None:
    pd.DataFrame(columns=REPORT_COLUMNS).to_csv(output, index=False)


def _clean_record(record: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for column, value in record.items():
        if column in PERSON_INTEGER_COLUMNS:
            cleaned[column] = None if pd.isna(value) else int(value)
        elif pd.isna(value):
            cleaned[column] = None
        else:
            cleaned[column] = value
    return cleaned


def _reflect_person_table(connection: Connection, target_schema: str) -> Table:
    table = reflected_table(connection, target_schema, "person")
    missing_target_columns = sorted(REQUIRED_PERSON_COLUMNS - set(table.columns.keys()))
    if missing_target_columns:
        raise ValueError(
            "Target PERSON table is missing required columns: "
            + ", ".join(missing_target_columns)
        )
    return table


def _validate_target_columns(table: Table) -> None:
    validate_person_column_names(table.columns.keys(), "Target PERSON table")


def _find_existing_ids(
    connection: Connection,
    table: Table,
    person_ids: list[int],
    query_chunk_size: int,
) -> set[int]:
    existing: set[int] = set()
    for start in range(0, len(person_ids), query_chunk_size):
        chunk = person_ids[start : start + query_chunk_size]
        statement = select(table.c.person_id).where(table.c.person_id.in_(chunk))
        existing.update(int(value) for value in connection.execute(statement).scalars())
    return existing


def _mark_existing(report: pd.DataFrame, valid: pd.DataFrame, existing: set[int]) -> None:
    ready_positions = report.index[report["load_status"] == "ready"]
    for position, person_id in zip(ready_positions, valid["person_id"].tolist()):
        if int(person_id) in existing:
            report.at[position, "load_status"] = "already_exists"
            report.at[position, "validation_issues"] = "person_id already exists in target"
