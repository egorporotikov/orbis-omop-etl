"""CSV extraction helpers for ORBIS VISIT_OCCURRENCE source files."""

from pathlib import Path

import pandas as pd


FALL_SOURCE_COLUMNS = ("fallid", "persnr", "aufndat", "entldat", "falltyp")
FALL_STATUS_SOURCE_COLUMNS = ("fallid", "fallstatusid")


def extract_visit_occurrence_csv(
    fall_csv: str | Path,
    fall_status_csv: str | Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read fall and fall-status exports while preserving source values as text."""
    fall_columns = {
        column: "string"
        for column in FALL_SOURCE_COLUMNS
    }
    status_columns = {
        column: "string"
        for column in FALL_STATUS_SOURCE_COLUMNS
    }
    falls = pd.read_csv(fall_csv, dtype=fall_columns)
    fall_statuses = pd.read_csv(fall_status_csv, dtype=status_columns)
    return falls, fall_statuses
