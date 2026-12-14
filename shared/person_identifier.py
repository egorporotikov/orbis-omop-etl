"""Normalization helpers for identifiers and integer fields in PERSON rows."""

from decimal import Decimal
import math
import re
from numbers import Integral, Real

import pandas as pd


PERSON_ID_MIN = -(2**31)
PERSON_ID_MAX = 2**31 - 1
_INTEGER_TEXT = re.compile(r"^[+-]?\d+$")


def _normalize_integer(value: object, field_name: str) -> int | None:
    try:
        if bool(pd.isna(value)):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")
    if isinstance(value, Integral):
        normalized = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if not _INTEGER_TEXT.fullmatch(text):
            raise ValueError(f"{field_name} must be an integer")
        normalized = int(text)
    elif isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise ValueError(f"{field_name} must be an integer")
        normalized = int(value)
    elif isinstance(value, Real):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{field_name} must be an integer")
        normalized = int(value)
    else:
        raise ValueError(f"{field_name} must be an integer")

    if normalized < PERSON_ID_MIN or normalized > PERSON_ID_MAX:
        raise ValueError(f"{field_name} is outside the signed 32-bit integer range")
    return normalized


def normalize_person_identifier(value: object) -> int | None:
    """Return a normalized PostgreSQL INTEGER PERSON ID, or None for a blank value."""
    return _normalize_integer(value, "person identifier")


def normalize_person_integer(value: object, field_name: str) -> int | None:
    """Normalize an optional signed 32-bit integer-valued PERSON field."""
    return _normalize_integer(value, field_name)
