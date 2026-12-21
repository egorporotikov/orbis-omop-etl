"""Read-only extraction of the attendance units behind an ORBIS hospital case.

The case-level CARE_SITE rule (CS-D9) needs every attendance of a case, not only the fall row, so
this module reads the attendances of an explicit case-id list and, separately, which of the candidate
units are installed in the target CARE_SITE table. Both queries are read-only and bounded.
"""

from collections.abc import Iterable
from numbers import Integral

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Engine

from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    fetch_dataframe,
    read_only_connection,
    validate_extraction_limits,
)
from transform.visit_occurrence_transform import is_omop_integer, parse_integer


DEFAULT_MAX_ATTENDANCE_ROWS = 50_000
ATTENDANCE_UNIT_COLUMNS = (
    "fallid",
    "fallaufenthaltid",
    "oebeneid_station",
    "beginn",
)


def _validated_case_ids(case_ids: Iterable[int] | None) -> list[int]:
    if case_ids is None:
        return []
    supplied = list(case_ids)
    if any(
        not isinstance(case_id, Integral) or isinstance(case_id, bool) for case_id in supplied
    ):
        raise ValueError("case_ids must contain only integers")
    validated = sorted({int(case_id) for case_id in supplied})
    if any(not is_omop_integer(case_id) for case_id in validated):
        raise ValueError("case_ids must fit the signed 32-bit integer range")
    return validated


def extract_case_attendance_units(
    engine: Engine,
    *,
    source_schema: str = "orbis",
    case_ids: Iterable[int] | None,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    max_attendance_rows: int = DEFAULT_MAX_ATTENDANCE_ROWS,
) -> pd.DataFrame:
    """Extract every attendance of the given cases with its station and start datetime.

    The row bound is a safety cap, not a truncation: exceeding it raises instead of dropping
    attendances, because a dropped attendance could hide the first valid station of a case.
    """
    validate_extraction_limits(batch_size, max_attendance_rows)
    validated_ids = _validated_case_ids(case_ids)
    if not validated_ids:
        return pd.DataFrame(columns=ATTENDANCE_UNIT_COLUMNS)

    batches: list[pd.DataFrame] = []
    remaining = max_attendance_rows + 1
    with read_only_connection(engine) as connection:
        metadata = MetaData()
        attendance = Table(
            "fall_aufenthalt", metadata, schema=source_schema, autoload_with=connection
        )
        for start in range(0, len(validated_ids), batch_size):
            id_batch = validated_ids[start : start + batch_size]
            statement = (
                select(
                    attendance.c.fallid.label("fallid"),
                    attendance.c.fallaufenthaltid.label("fallaufenthaltid"),
                    attendance.c.oebeneid_station.label("oebeneid_station"),
                    attendance.c.beginn.label("beginn"),
                )
                .where(attendance.c.fallid.in_(id_batch))
                .order_by(
                    attendance.c.fallid,
                    attendance.c.beginn.asc().nulls_last(),
                    attendance.c.fallaufenthaltid,
                )
            )
            batch = fetch_dataframe(
                connection,
                statement,
                batch_size=batch_size,
                row_limit=remaining,
            )
            batches.append(batch)
            remaining -= len(batch)
            if remaining <= 0:
                break

    non_empty = [batch for batch in batches if len(batch)]
    frame = (
        pd.concat(non_empty, ignore_index=True)
        if non_empty
        else pd.DataFrame(columns=ATTENDANCE_UNIT_COLUMNS)
    )
    if len(frame) > max_attendance_rows:
        raise ValueError(
            f"case attendance extraction exceeded the {max_attendance_rows} row bound; raise "
            "max_attendance_rows explicitly, and never truncate attendances silently, because a "
            "dropped attendance could hide the first valid station of a case"
        )
    return frame.reindex(columns=pd.Index(ATTENDANCE_UNIT_COLUMNS))


def fetch_care_site_reference_ids(
    engine: Engine,
    *,
    target_schema: str = "dev_omop",
    unit_ids: Iterable[int] | None,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
) -> frozenset[int]:
    """Return which of the candidate units exist in the target CARE_SITE table (CS-D4 check)."""
    validate_extraction_limits(batch_size, None)
    candidates = sorted(
        {
            parsed
            for parsed in (parse_integer(unit_id) for unit_id in (unit_ids or ()))
            if parsed is not None and parsed > 0
        }
    )
    if not candidates:
        return frozenset()

    found: set[int] = set()
    with read_only_connection(engine) as connection:
        metadata = MetaData()
        care_site = Table(
            "care_site", metadata, schema=target_schema, autoload_with=connection
        )
        for start in range(0, len(candidates), batch_size):
            id_batch = candidates[start : start + batch_size]
            statement = select(care_site.c.care_site_id.label("care_site_id")).where(
                care_site.c.care_site_id.in_(id_batch)
            )
            frame = fetch_dataframe(connection, statement, batch_size=batch_size)
            found.update(
                parsed
                for parsed in (parse_integer(value) for value in frame["care_site_id"])
                if parsed is not None
            )
    return frozenset(found)
