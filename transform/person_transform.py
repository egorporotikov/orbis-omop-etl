"""Transformation helpers for the OMOP PERSON table."""

import pandas as pd


def transform_person(
    source: pd.DataFrame,
    column_mapping: dict[str, str],
) -> pd.DataFrame:
    """Rename configured source columns to OMOP PERSON column names."""
    missing = sorted(set(column_mapping.values()) - set(source.columns))
    if missing:
        raise ValueError(f"Mapped source columns are missing: {', '.join(missing)}")

    return source.loc[:, list(column_mapping.values())].rename(
        columns={source_name: target_name for target_name, source_name in column_mapping.items()}
    )
