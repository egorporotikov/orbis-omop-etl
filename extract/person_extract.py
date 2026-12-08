"""Source extraction helpers for PERSON-related data."""

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Engine


def extract_table(engine: Engine, schema: str, table_name: str) -> pd.DataFrame:
    """Read a discovered source table into a DataFrame."""
    metadata = MetaData()
    table = Table(table_name, metadata, schema=schema, autoload_with=engine)
    with engine.connect() as connection:
        return pd.read_sql(select(table), connection)
