"""Validated, explicitly opt-in loading of OMOP PERSON CSV files."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import logging
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from validation.person_validation import REQUIRED_PERSON_COLUMNS


LOGGER = logging.getLogger("orbis_omop.person_loader")
INTEGER_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "race_concept_id",
    "ethnicity_concept_id",
}
NON_NULL_COLUMNS = {
    "person_id",
    "gender_concept_id",
    "race_concept_id",
    "ethnicity_concept_id",
}
ID_MIN = -(2**63)
ID_MAX = 2**63 - 1
EXISTING_ID_QUERY_CHUNK_SIZE = 1000
REPORT_COLUMNS = (
    "record_number",
    "person_id",
    "validation_issues",
    "load_status",
)


@dataclass(frozen=True)
class LoadResult:
    """Counts and execution mode for a completed preflight or load."""

    input_rows: int
    valid_rows: int
    existing_rows: int
    loaded_rows: int
    invalid_rows: int
    dry_run: bool
    report_path: Path


def _integer_value(value: Any) -> int | None:
    if pd.isna(value) or (isinstance(value, str) and not value.strip()):
        return None
    try:
        numeric_value = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not numeric_value.is_finite() or numeric_value != numeric_value.to_integral_value():
        return None
    return int(numeric_value)


def _clean_record(record: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for column, value in record.items():
        if column in INTEGER_COLUMNS:
            cleaned[column] = _integer_value(value)
        elif pd.isna(value):
            cleaned[column] = None
        else:
            cleaned[column] = value
    return cleaned


def _write_report(report: pd.DataFrame, report_path: Path) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(report_path, index=False)


def _initial_report(source: pd.DataFrame) -> pd.DataFrame:
    report = pd.DataFrame(
        {
            "record_number": range(1, len(source) + 1),
            "person_id": source["person_id"].astype("string")
            if "person_id" in source.columns
            else pd.Series([pd.NA] * len(source), dtype="string"),
            "validation_issues": [""] * len(source),
            "load_status": ["pending"] * len(source),
        }
    )
    return report.loc[:, REPORT_COLUMNS]


def _parse_source(source: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    report = _initial_report(source)
    missing_columns = sorted(REQUIRED_PERSON_COLUMNS - set(source.columns))
    if missing_columns:
        report = pd.DataFrame(
            [
                {
                    "record_number": 0,
                    "person_id": "",
                    "validation_issues": (
                        "missing required PERSON columns: " + ", ".join(missing_columns)
                    ),
                    "load_status": "invalid_input",
                }
            ],
            columns=REPORT_COLUMNS,
        )
        return report, pd.DataFrame()

    parsed_ids = [_integer_value(value) for value in source["person_id"]]
    normalized_id_series = pd.Series(parsed_ids, dtype="object")
    duplicate_ids = normalized_id_series.notna() & normalized_id_series.duplicated(keep=False)
    cleaned_records: list[dict[str, Any]] = []

    for position, (_, row) in enumerate(source.iterrows()):
        issues: list[str] = []
        parsed_id = parsed_ids[position]
        if parsed_id is None:
            issues.append("person_id must be a non-null signed 64-bit integer")
        elif parsed_id < ID_MIN or parsed_id > ID_MAX:
            issues.append("person_id is outside the signed 64-bit integer range")
        elif duplicate_ids.iloc[position]:
            issues.append("duplicate person_id in input CSV")

        record = _clean_record(row.to_dict())
        record["person_id"] = parsed_id
        for column in NON_NULL_COLUMNS - {"person_id"}:
            value = record[column]
            if value is None:
                issues.append(f"{column} must not be null")
            elif value < ID_MIN or value > ID_MAX:
                issues.append(f"{column} is outside the signed 64-bit integer range")

        for column in INTEGER_COLUMNS - NON_NULL_COLUMNS - {"person_id"}:
            value = record.get(column)
            if column in source.columns and not (
                pd.isna(row[column]) or (isinstance(row[column], str) and not row[column].strip())
            ) and value is None:
                issues.append(f"{column} must be an integer when provided")

        report.at[position, "validation_issues"] = "; ".join(issues)
        report.at[position, "load_status"] = "invalid" if issues else "ready"
        if not issues:
            cleaned_records.append(record)

    valid = pd.DataFrame(cleaned_records, columns=source.columns)
    return report, valid


def _reflect_person_table(connection: Any, target_schema: str) -> Table:
    table = Table(
        "person",
        MetaData(),
        schema=target_schema,
        autoload_with=connection,
    )
    missing_target_columns = sorted(REQUIRED_PERSON_COLUMNS - set(table.columns.keys()))
    if missing_target_columns:
        raise ValueError(
            "Target PERSON table is missing required columns: "
            + ", ".join(missing_target_columns)
        )
    return table


def _validate_insert_columns(source_columns: list[str], table: Table) -> None:
    missing_target_columns = sorted(set(source_columns) - set(table.columns.keys()))
    if missing_target_columns:
        raise ValueError(
            "Target PERSON table does not contain CSV columns: "
            + ", ".join(missing_target_columns)
        )


def _find_existing_ids(connection: Any, table: Table, person_ids: list[int]) -> set[int]:
    existing: set[int] = set()
    for start in range(0, len(person_ids), EXISTING_ID_QUERY_CHUNK_SIZE):
        chunk = person_ids[start : start + EXISTING_ID_QUERY_CHUNK_SIZE]
        statement = select(table.c.person_id).where(table.c.person_id.in_(chunk))
        existing.update(connection.execute(statement).scalars())
    return existing


def _mark_existing(report: pd.DataFrame, valid: pd.DataFrame, existing: set[int]) -> None:
    for position, person_id in zip(
        report.index[report["load_status"] == "ready"],
        valid["person_id"].tolist(),
    ):
        if person_id in existing:
            report.at[position, "load_status"] = "already_exists"
            report.at[position, "validation_issues"] = "person_id already exists in target"


def load_person_csv(
    engine: Engine,
    input_csv: str | Path,
    report_csv: str | Path,
    target_schema: str = "dev_omop",
    execute: bool = False,
) -> LoadResult:
    """Validate a PERSON CSV, report target conflicts, and optionally insert new rows."""
    input_path = Path(input_csv)
    report_path = Path(report_csv)
    source = pd.read_csv(input_path, dtype={"person_id": "string"})
    report, valid = _parse_source(source)

    if report["load_status"].eq("invalid_input").any():
        _write_report(report, report_path)
        LOGGER.warning(
            "PERSON load rejected input schema",
            extra={"event": "person_load_invalid_input", "report_path": str(report_path)},
        )
        raise ValueError(report["validation_issues"].iloc[0])

    valid_columns = list(valid.columns)
    valid_records = [
        _clean_record(record)
        for record in valid.to_dict(orient="records")
    ]
    try:
        if execute:
            with engine.begin() as connection:
                table = _reflect_person_table(connection, target_schema)
                _validate_insert_columns(valid_columns, table)
                existing = _find_existing_ids(
                    connection,
                    table,
                    [record["person_id"] for record in valid_records],
                )
                _mark_existing(report, valid, existing)
                new_rows = [
                    record for record in valid_records if record["person_id"] not in existing
                ]
                if new_rows:
                    connection.execute(table.insert(), new_rows)
        else:
            with engine.connect() as connection:
                table = _reflect_person_table(connection, target_schema)
                _validate_insert_columns(valid_columns, table)
                existing = _find_existing_ids(
                    connection,
                    table,
                    [record["person_id"] for record in valid_records],
                )
                _mark_existing(report, valid, existing)
            new_rows = [
                record for record in valid_records if record["person_id"] not in existing
            ]
    except SQLAlchemyError as exc:
        report.loc[report["load_status"].isin(["ready", "already_exists"]), "load_status"] = (
            "database_error"
        )
        report.loc[
            report["load_status"] == "database_error",
            "validation_issues",
        ] = f"database operation failed: {exc.__class__.__name__}"
        _write_report(report, report_path)
        LOGGER.exception(
            "PERSON load database operation failed",
            extra={"event": "person_load_database_error", "report_path": str(report_path)},
        )
        raise
    except ValueError as exc:
        report.loc[report["load_status"] == "ready", "load_status"] = "target_schema_error"
        report.loc[
            report["load_status"] == "target_schema_error",
            "validation_issues",
        ] = str(exc)
        _write_report(report, report_path)
        raise

    if execute:
        for position in report.index[report["load_status"] == "ready"]:
            report.at[position, "load_status"] = "loaded"
        LOGGER.info(
            "PERSON rows committed",
            extra={
                "event": "person_load_committed",
                "target": f"{target_schema}.person",
                "loaded_rows": len(new_rows),
                "existing_rows": len(existing),
                "report_path": str(report_path),
            },
        )
    else:
        report.loc[report["load_status"] == "ready", "load_status"] = "dry_run_ready"
        LOGGER.info(
            "PERSON dry run completed; no database rows were modified",
            extra={
                "event": "person_load_dry_run",
                "target": f"{target_schema}.person",
                "would_load_rows": len(new_rows),
                "existing_rows": len(existing),
                "report_path": str(report_path),
            },
        )

    _write_report(report, report_path)
    invalid_rows = int(report["load_status"].eq("invalid").sum())
    return LoadResult(
        input_rows=len(source),
        valid_rows=int(
            report["load_status"].isin(["dry_run_ready", "already_exists", "loaded"]).sum()
        ),
        existing_rows=int(report["load_status"].eq("already_exists").sum()),
        loaded_rows=int(report["load_status"].eq("loaded").sum()),
        invalid_rows=invalid_rows,
        dry_run=not execute,
        report_path=report_path,
    )
