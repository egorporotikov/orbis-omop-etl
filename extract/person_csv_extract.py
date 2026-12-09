"""CSV extraction helpers for ORBIS patient data."""

from pathlib import Path

import pandas as pd


def extract_patient_csv(path: str | Path) -> pd.DataFrame:
    """Read patient identifiers and source values without losing leading zeros."""
    return pd.read_csv(
        path,
        dtype={
            "persnr": "string",
            "gebdat": "string",
            "geschlecht": "string",
            "sex": "string",
            "storno_datum": "string",
        },
    )
