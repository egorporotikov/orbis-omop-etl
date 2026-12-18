"""Read-only extraction of ORBIS organization units and target CARE_SITE rows."""

from collections.abc import Iterable, Sequence

import pandas as pd
from sqlalchemy import MetaData, Table, select, text, union
from sqlalchemy.engine import Engine

from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    DEFAULT_POSTGRES_ROW_LIMIT,
    fetch_dataframe,
    read_only_connection,
    validate_extraction_limits,
)


ORGA_UNIT_COLUMNS = (
    "oebeneid",
    "oebenename",
    "oebenekurz",
    "orgatype",
    "gueltigab",
    "gueltigbis",
)
TARGET_CARE_SITE_COLUMNS = (
    "care_site_id",
    "care_site_name",
    "care_site_source_value",
    "place_of_service_concept_id",
    "location_id",
)
CARE_SITE_LEVEL_COLUMNS = {
    "department": "oebeneid_department",
    "station": "oebeneid_station",
    "bed": "oebeneid_bed",
    "room": "oebeneid_room",
}
DEFAULT_CARE_SITE_LEVELS = ("department", "station")
CARE_SITE_ID_QUERY_CHUNK_SIZE = 1000


def resolve_care_site_levels(levels: Sequence[str] | None) -> tuple[str, ...]:
    """Validate and normalize requested organization levels."""
    requested = tuple(DEFAULT_CARE_SITE_LEVELS if levels is None else levels)
    unknown = sorted(set(requested) - set(CARE_SITE_LEVEL_COLUMNS))
    if unknown:
        raise ValueError(
            "Unknown CARE_SITE levels: " + ", ".join(unknown) + ". Allowed: "
            + ", ".join(sorted(CARE_SITE_LEVEL_COLUMNS))
        )
    if not requested:
        raise ValueError("At least one CARE_SITE level is required")
    return tuple(dict.fromkeys(requested))


def extract_orbis_orga_units(
    engine: Engine,
    source_schema: str = "orbis",
    levels: Sequence[str] | None = None,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = None,
) -> pd.DataFrame:
    """Fetch orgaebene rows for the organization units referenced by attendances.

    ``row_limit`` caps the returned unit count. ``None`` is the default because a
    scope of organization master rows is bounded by the organization structure, not
    by patient records; the aggregate result is always a per-unit comparison input.
    """
    validate_extraction_limits(batch_size, row_limit)
    selected_levels = resolve_care_site_levels(levels)
    key_columns = [CARE_SITE_LEVEL_COLUMNS[level] for level in selected_levels]

    with read_only_connection(engine) as connection:
        fall_aufenthalt = Table(
            "fall_aufenthalt",
            MetaData(),
            schema=source_schema,
            autoload_with=connection,
        )
        orgaebene = Table(
            "orgaebene",
            MetaData(),
            schema=source_schema,
            autoload_with=connection,
        )
        selects = [
            select(fall_aufenthalt.c[key_column].label("value"))
            .select_from(fall_aufenthalt)
            .where(fall_aufenthalt.c[key_column].is_not(None))
            .distinct()
            for key_column in key_columns
        ]
        keys = (
            selects[0].subquery()
            if len(selects) == 1
            else union(*selects).subquery()
        )
        statement = (
            select(
                orgaebene.c.oebeneid,
                orgaebene.c.oebenename,
                orgaebene.c.oebenekurz,
                orgaebene.c.orgatype,
                orgaebene.c.gueltigab,
                orgaebene.c.gueltigbis,
            )
            .select_from(keys.join(orgaebene, orgaebene.c.oebeneid == keys.c.value))
            .order_by(orgaebene.c.oebeneid)
        )
        if row_limit is not None:
            statement = statement.limit(row_limit)
        return fetch_dataframe(
            connection,
            statement,
            batch_size=batch_size,
            row_limit=row_limit,
        )


def extract_target_care_sites(
    engine: Engine,
    care_site_ids: Iterable[int],
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    row_limit: int | None = DEFAULT_POSTGRES_ROW_LIMIT,
) -> pd.DataFrame:
    """Fetch target CARE_SITE rows for the supplied identifiers."""
    validate_extraction_limits(batch_size, row_limit)
    identifiers = sorted({int(value) for value in care_site_ids})
    if not identifiers:
        return pd.DataFrame(columns=TARGET_CARE_SITE_COLUMNS)

    frames: list[pd.DataFrame] = []
    with read_only_connection(engine) as connection:
        care_site = Table(
            "care_site",
            MetaData(),
            schema=target_schema,
            autoload_with=connection,
        )
        for offset in range(0, len(identifiers), CARE_SITE_ID_QUERY_CHUNK_SIZE):
            batch = identifiers[offset : offset + CARE_SITE_ID_QUERY_CHUNK_SIZE]
            statement = (
                select(
                    care_site.c.care_site_id,
                    care_site.c.care_site_name,
                    care_site.c.care_site_source_value,
                    care_site.c.place_of_service_concept_id,
                    care_site.c.location_id,
                )
                .where(care_site.c.care_site_id.in_(batch))
                .order_by(care_site.c.care_site_id)
            )
            if row_limit is not None:
                statement = statement.limit(row_limit)
            frames.append(
                fetch_dataframe(
                    connection,
                    statement,
                    batch_size=batch_size,
                    row_limit=row_limit,
                )
            )
    combined = pd.concat(frames, ignore_index=True)
    if row_limit is not None:
        combined = combined.head(row_limit)
    return combined.sort_values("care_site_id").reset_index(drop=True)


def fetch_care_site_target_summary(
    engine: Engine,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
) -> dict[str, int]:
    """Return one aggregate row describing the whole target CARE_SITE population."""
    with read_only_connection(engine) as connection:
        row = connection.execute(
            text(
                "SELECT count(*), "
                "count(*) FILTER (WHERE cs.care_site_id < 0), "
                "count(*) FILTER (WHERE o.oebeneid IS NULL), "
                "count(*) FILTER (WHERE cs.care_site_name IS NOT NULL), "
                "count(*) FILTER (WHERE cs.care_site_source_value IS NOT NULL), "
                "count(*) FILTER (WHERE cs.place_of_service_concept_id IS NOT NULL), "
                "count(*) FILTER (WHERE cs.location_id IS NOT NULL) "
                f"FROM {target_schema}.care_site cs "
                f"LEFT JOIN {source_schema}.orgaebene o ON o.oebeneid = cs.care_site_id"
            )
        ).one()
    return {
        "target_care_site_rows": int(row[0]),
        "target_rows_with_negative_id": int(row[1]),
        "target_rows_without_orgaebene_match": int(row[2]),
        "target_rows_with_name": int(row[3]),
        "target_rows_with_source_value": int(row[4]),
        "target_rows_with_place_of_service": int(row[5]),
        "target_rows_with_location": int(row[6]),
    }
