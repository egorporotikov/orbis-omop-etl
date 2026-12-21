"""Run the aggregate, read-only CARE_SITE reconciliation for ORBIS orga units."""

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import load_settings
from extract.care_site_postgres_extract import (
    DEFAULT_CARE_SITE_LEVELS,
    extract_orbis_orga_units,
    extract_target_care_sites,
    fetch_care_site_target_summary,
    resolve_care_site_levels,
)
from extract.postgres_utils import DEFAULT_POSTGRES_BATCH_SIZE
from validation.care_site_validation import (
    care_site_reconciliation_is_clean,
    summarize_care_site_reconciliation,
)


LOGGER = logging.getLogger("orbis_omop.care_site_reconciliation")
DEFAULT_CARE_SITE_UNIT_LIMIT = 10000


@dataclass(frozen=True)
class CareSiteReconciliationResult:
    """Aggregate reconciliation outcome for one organization scope."""

    metrics: dict[str, int]
    status_counts: pd.DataFrame
    target_summary: dict[str, int]
    truncated: bool

    @property
    def clean(self) -> bool:
        return not self.truncated and care_site_reconciliation_is_clean(self.metrics)


def run_care_site_reconciliation(
    engine: Engine,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    levels: tuple[str, ...] = DEFAULT_CARE_SITE_LEVELS,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    max_units: int | None = DEFAULT_CARE_SITE_UNIT_LIMIT,
) -> CareSiteReconciliationResult:
    """Compare orga units referenced by attendances against target CARE_SITE rows."""
    selected_levels = resolve_care_site_levels(levels)
    orga_units = extract_orbis_orga_units(
        engine,
        source_schema=source_schema,
        levels=selected_levels,
        batch_size=batch_size,
        row_limit=max_units,
    )
    unit_ids = [
        int(value)
        for value in orga_units["oebeneid"].dropna().tolist()
    ]
    care_sites = extract_target_care_sites(
        engine,
        unit_ids,
        target_schema=target_schema,
        batch_size=batch_size,
        row_limit=None,
    )
    metrics, status_counts = summarize_care_site_reconciliation(orga_units, care_sites)
    metrics["care_site_levels_requested"] = len(selected_levels)
    return CareSiteReconciliationResult(
        metrics=metrics,
        status_counts=status_counts,
        target_summary=fetch_care_site_target_summary(
            engine,
            source_schema=source_schema,
            target_schema=target_schema,
        ),
        truncated=max_units is not None and len(orga_units) >= max_units,
    )


def log_care_site_reconciliation(
    result: CareSiteReconciliationResult,
    logger: logging.Logger,
) -> None:
    """Log aggregate counters only; never emit unit names or identifiers."""
    for metric, count in result.metrics.items():
        logger.info("CARE_SITE reconciliation %s=%d", metric, count)
    for metric, count in result.target_summary.items():
        logger.info("CARE_SITE target summary %s=%d", metric, count)
    for status, unit_count in result.status_counts.itertuples(index=False, name=None):
        logger.info(
            "CARE_SITE reconciliation status=%s units=%d", status, unit_count
        )
    logger.info(
        "CARE_SITE reconciliation clean=%s truncated=%s",
        result.clean,
        result.truncated,
    )


def log_care_site_mapping_report(
    logger: logging.Logger,
    engine: Engine | None,
    target_schema: str,
) -> dict[str, Any]:
    """Log the central CARE_SITE mapping state (read-only, applies nothing).

    With an engine the configured concepts and the Place of Service vocabulary are checked against the
    installed vocabulary; without one the offline report is still complete. Nothing here can write.
    """
    from shared.care_site_mapping import resolve_care_site_mapping

    concept_lookup = None
    vocabulary_repository = None
    if engine is not None:
        from shared.vocabulary import ConceptLookup, VocabularyRepository

        vocabulary_repository = VocabularyRepository(engine, schema=target_schema)
        concept_lookup = ConceptLookup(vocabulary_repository)
    resolved = resolve_care_site_mapping(
        concept_lookup,
        vocabulary_repository,
    )
    report = resolved.as_report()
    logger.info("CARE_SITE mapping report %s", json.dumps(report, default=str))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--levels",
        default=",".join(DEFAULT_CARE_SITE_LEVELS),
        help="Comma-separated orga levels: department, station, bed, room.",
    )
    parser.add_argument(
        "--mapping-report",
        action="store_true",
        help=(
            "Also report the central CARE_SITE mapping configuration (mappings/"
            "care_site_mapping.json): identity mapping, level rules, pending concept candidates and "
            "the blockers that keep concepts unapplied. Read-only, applies nothing."
        ),
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--max-units",
        type=int,
        default=DEFAULT_CARE_SITE_UNIT_LIMIT,
        help=(
            "Maximum organization units to compare (default: 10000). Organization master "
            "data is not patient data; 0 removes the cap and reports truncation as false."
        ),
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    levels = tuple(part.strip() for part in args.levels.split(",") if part.strip())
    try:
        resolve_care_site_levels(levels)
    except ValueError as exc:
        parser.error(str(exc))

    max_units = None if args.max_units == 0 else args.max_units
    engine = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        result = run_care_site_reconciliation(
            engine,
            source_schema=settings.source_schema,
            target_schema=settings.target_schema,
            levels=levels,
            batch_size=args.batch_size,
            max_units=max_units,
        )
        log_care_site_reconciliation(result, LOGGER)
        if args.mapping_report:
            log_care_site_mapping_report(LOGGER, engine, settings.target_schema)
        return 0 if result.clean else 2
    except (OSError, ValueError, SQLAlchemyError, pd.errors.ParserError) as exc:
        LOGGER.error("CARE_SITE reconciliation failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
