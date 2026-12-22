"""Read-only ICD-10-GM version comparison for ORBIS catalog versions (dossier §15 tooling).

Answers, per historical catalog version, against the reference catalog (default 43 =
``ICD-10-GM Version 2026 (BfArM)``) and the installed ``ICD10GM 2026`` vocabulary:

* which used codes are unchanged, redefined (title drift), or removed in the reference;
* which share is auto-mappable (unique valid standard target), ambiguous, or blocked regardless of
  any version confirmation;
* a tiered recommendation per version.

Hard guarantees, enforced by the absence of any code path:

* there is no ``--execute``, no authorization flag, no record id: this runner cannot write;
* the recommendation is derived from measurements and is never a confirmation - confirmed versions
  are set only by the named decision-maker in the dossier and in the signed condition mapping
  configuration; this module never reads or writes that file;
* output is aggregate only: per-version counts and shares, never codes or patient identifiers.

Usage (repo root, connects read-only):

    python run_condition_icd_version_comparison.py
    python run_condition_icd_version_comparison.py --versions 39,40,41,42 --report-csv data/output\\icd_version_comparison.csv
"""

import argparse
import logging
import re
import sys
from pathlib import Path
from typing import Any, Callable

import pandas as pd
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.condition_icd_version_extract import (
    DEFAULT_COMPARED_DIAGTYPIDS,
    DEFAULT_REFERENCE_DIAGTYPID,
    extract_icd_version_catalog_comparison,
    extract_icd_version_catalog_profile,
    extract_icd_version_removed_cross,
    extract_icd_version_vocabulary_classes,
)
from extract.postgres_utils import DEFAULT_POSTGRES_BATCH_SIZE, read_only_connection
from reporting.icd_version_report import (
    build_version_comparison_report,
    format_version_comparison_lines,
    version_report_frame,
)
from shared.db_engine import database_engine

LOGGER = logging.getLogger("condition_icd_version_comparison")

REPORT_DIRECTORY = Path("data", "output")

_VERSION_RANGE = re.compile(r"^(\d+)-(\d+)$")


def parse_version_ids(raw: str | None) -> list[int]:
    """Parse "39,40,41,42" or "21-42" or a mix; None keeps the shipped default range."""
    if raw is None:
        return list(DEFAULT_COMPARED_DIAGTYPIDS)
    ids: list[int] = []
    for token in (part.strip() for part in raw.split(",")):
        if not token:
            continue
        match = _VERSION_RANGE.fullmatch(token)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if end < start:
                raise ValueError(f"version range must be ascending: {token}")
            ids.extend(range(start, end + 1))
        else:
            if not token.isdigit():
                raise ValueError(f"version ids must be numbers or ranges: {token}")
            ids.append(int(token))
    if not ids:
        raise ValueError("--versions must contain at least one id")
    if len(set(ids)) != len(ids):
        raise ValueError("--versions must not contain duplicates")
    return ids


def _resolve_report_path(raw: str | Path) -> Path:
    resolved = Path(raw).resolve()
    root = REPORT_DIRECTORY.resolve()
    if root not in resolved.parents and resolved.parent != root:
        raise ValueError("report file must live inside data/output")
    return resolved


def write_report_csv(report: dict[str, Any], path: str | Path) -> Path:
    target = _resolve_report_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    version_report_frame(report).to_csv(target, index=False)
    return target


def run_icd_version_comparison(
    engine: Engine | None,
    *,
    source_schema: str,
    target_schema: str,
    reference_diagtypid: int = DEFAULT_REFERENCE_DIAGTYPID,
    compared_diagtypids: list[int] | None = None,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    vocabulary_classes: pd.DataFrame | None = None,
    catalog_classes: pd.DataFrame | None = None,
    catalog_profile: pd.DataFrame | None = None,
    removed_cross: pd.DataFrame | None = None,
    extractors: dict[str, Callable[..., pd.DataFrame]] | None = None,
) -> dict[str, Any]:
    """Run the aggregate queries (or take injected frames) and build the report."""
    ids = list(compared_diagtypids) if compared_diagtypids else list(DEFAULT_COMPARED_DIAGTYPIDS)
    extract_profile = extract_icd_version_catalog_profile
    extract_vocab = extract_icd_version_vocabulary_classes
    extract_catalog = extract_icd_version_catalog_comparison
    extract_removed = extract_icd_version_removed_cross
    if extractors is not None:
        extract_profile = extractors["profile"]
        extract_vocab = extractors["vocabulary"]
        extract_catalog = extractors["catalog"]
        extract_removed = extractors["removed"]
    if (
        vocabulary_classes is None
        or catalog_classes is None
        or catalog_profile is None
        or removed_cross is None
    ):
        if engine is None:
            raise ValueError("engine is required unless every aggregate frame is injected")
        with read_only_connection(engine) as connection:
            if catalog_profile is None:
                catalog_profile = extract_profile(
                    connection, source_schema=source_schema, batch_size=batch_size
                )
            if vocabulary_classes is None:
                vocabulary_classes = extract_vocab(
                    connection,
                    source_schema=source_schema,
                    target_schema=target_schema,
                    compared_diagtypids=ids,
                    batch_size=batch_size,
                )
            if catalog_classes is None:
                catalog_classes = extract_catalog(
                    connection,
                    source_schema=source_schema,
                    reference_diagtypid=reference_diagtypid,
                    compared_diagtypids=ids,
                    batch_size=batch_size,
                )
            if removed_cross is None:
                removed_cross = extract_removed(
                    connection,
                    source_schema=source_schema,
                    target_schema=target_schema,
                    reference_diagtypid=reference_diagtypid,
                    compared_diagtypids=ids,
                    batch_size=batch_size,
                )
    reference_label = None
    if catalog_profile is not None and not catalog_profile.empty:
        reference_rows = catalog_profile[catalog_profile["diagtypid"] == reference_diagtypid]
        if not reference_rows.empty:
            reference_label = str(reference_rows.iloc[0]["diagtyp"])
    return build_version_comparison_report(
        vocabulary_classes,
        catalog_classes,
        reference_diagtypid=reference_diagtypid,
        reference_label=reference_label,
        removed_cross=removed_cross,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference-diagtypid",
        type=int,
        default=DEFAULT_REFERENCE_DIAGTYPID,
        help="Catalog version every other version is compared against (default: 43, ICD10GM 2026).",
    )
    parser.add_argument(
        "--versions",
        default=None,
        help='Compared catalog versions, e.g. "39,40,41,42" or "21-42" (default: 21-42).',
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument(
        "--report-csv",
        default=None,
        help="Optional aggregate CSV report; the path must be inside the gitignored data/output.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        compared = parse_version_ids(args.versions)
        report_path = None if args.report_csv is None else _resolve_report_path(args.report_csv)
    except ValueError as exc:
        parser.error(str(exc))
        return 2

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            report = run_icd_version_comparison(
                engine,
                source_schema=settings.source_schema,
                target_schema=settings.target_schema,
                reference_diagtypid=args.reference_diagtypid,
                compared_diagtypids=compared,
                batch_size=args.batch_size,
            )
        for line in format_version_comparison_lines(report):
            LOGGER.info(line)
        if report_path is not None:
            written = write_report_csv(report, report_path)
            LOGGER.info("ICD version comparison report written to %s", written)
        return 0
    except ValueError as exc:
        LOGGER.error("ICD version comparison failed: %s", exc)
        return 1
    except (OSError, SQLAlchemyError) as exc:
        LOGGER.error("ICD version comparison failed (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
