"""PostgreSQL schema metadata discovery."""

from pathlib import Path

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine


SCHEMA_METADATA_QUERY = text(
    """
    SELECT
        tables.table_name,
        tables.table_type,
        columns.column_name,
        columns.data_type,
        columns.is_nullable,
        columns.ordinal_position
    FROM information_schema.tables AS tables
    JOIN information_schema.columns AS columns
      ON columns.table_schema = tables.table_schema
     AND columns.table_name = tables.table_name
    WHERE tables.table_schema = :schema_name
      AND tables.table_type IN ('BASE TABLE', 'VIEW')
    ORDER BY tables.table_name, columns.ordinal_position
    """
)
SCHEMA_EXISTS_QUERY = text(
    "SELECT schema_name FROM information_schema.schemata WHERE schema_name = :schema_name"
)


def read_schema_metadata(engine: Engine, schema_name: str) -> pd.DataFrame:
    """Return column metadata for tables and views in a PostgreSQL schema."""
    with engine.connect() as connection:
        schema = connection.execute(
            SCHEMA_EXISTS_QUERY,
            {"schema_name": schema_name},
        ).scalar_one_or_none()
        if schema is None:
            raise ValueError(
                f"Source schema {schema_name!r} does not exist or is not accessible"
            )
        return pd.read_sql(
            SCHEMA_METADATA_QUERY,
            connection,
            params={"schema_name": schema_name},
        )


def discover_patient_tables(metadata: pd.DataFrame) -> pd.DataFrame:
    """Rank likely patient tables using names and common patient attributes."""
    required_columns = {
        "table_name",
        "column_name",
    }
    missing = required_columns - set(metadata.columns)
    if missing:
        raise ValueError(f"Metadata is missing required columns: {', '.join(sorted(missing))}")

    patient_id_names = {
        "patient_id",
        "person_id",
        "patientnr",
        "patient_number",
        "pat_id",
        "id_patient",
    }
    demographic_names = {
        "birth_date",
        "date_of_birth",
        "birth_datetime",
        "gender",
        "sex",
    }
    candidates = []

    for table_name, table_metadata in metadata.groupby("table_name", sort=True):
        columns = {str(value).casefold() for value in table_metadata["column_name"]}
        name = str(table_name).casefold()
        signals = []
        if "patient" in name or "person" in name:
            signals.append("patient/person table name")
        if columns & patient_id_names:
            signals.append("patient identifier column")
        if columns & demographic_names:
            signals.append("demographic column")
        if signals:
            candidates.append(
                {
                    "table_name": table_name,
                    "score": len(signals),
                    "matched_signals": "; ".join(signals),
                }
            )

    return pd.DataFrame(
        candidates,
        columns=["table_name", "score", "matched_signals"],
    ).sort_values(["score", "table_name"], ascending=[False, True], ignore_index=True)


def export_metadata(metadata: pd.DataFrame, output_path: Path) -> None:
    """Write schema metadata to CSV, creating the parent directory if needed."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    metadata.to_csv(output_path, index=False)
