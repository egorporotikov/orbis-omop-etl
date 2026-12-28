"""Read-only MULTI-patient benchmark over the single-patient OMOP pipeline (up to 1000 patients).

Built 2026-12-28. This runner never writes and cannot be talked into it: no ``--execute``, no
authorization flag, no bulk option, no loader import - every database access goes through
``read_only_connection``, one ``read_only_scope`` (a single shared READ ONLY transaction)
per patient, and the per-patient work is the UNCHANGED
``run_single_patient_omop_dry_run`` (same approval gates, same title gate, same CD-D13).

Deterministic, authorized-scope patient selection (AGENTS.md aggregate policy): a patient is
benchmark-eligible only when their person row already exists in the approved OMOP target AND they
carry a completed ORBIS case (``falltyp = 2`` with ``entldat``). Selection is
``ORDER BY person_id LIMIT n`` - same database state, same ids, every run. ``--limit`` is capped
by ``MAX_BENCHMARK_PATIENTS`` and every value in ``10 50 100 500 1000`` (or anything else within
the cap) is accepted.

Speed without behaviour change: patient-independent services (registry-approved visit rules and
detail approvals, signed condition config/concepts/resolver, catalog-version dictionary, concept
lookup) are resolved ONCE and injected through the existing DI parameters of the dry-run; the
patient-specific extraction and every gate still run per patient unchanged.

Logs are aggregate-only: no patient identifier, no source code, no row value - per-patient lines
carry a positional index and bucket counters only.
"""

import argparse
import logging
import re
import sys
import time
from datetime import date
from typing import Any, Callable

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    fetch_dataframe,
    read_only_connection,
    read_only_scope,
)
from run_condition_occurrence_single_load import _resolve_catalog_years
from run_single_patient_omop_load import (
    CARE_SITE_RULE_DEFAULT,
    BUCKET_STATES,
    resolve_care_site_rule,
    run_single_patient_omop_dry_run,
)
from shared.condition_mapping_analysis import ConditionConceptAnalyzer
from shared.condition_occurrence_mapping import (
    ConditionCodeResolver,
    load_condition_mapping_config,
    resolve_approved_condition_concepts,
)
from shared.db_engine import database_engine
from shared.visit_detail_mapping import resolve_approved_visit_detail_concepts
from shared.visit_occurrence_mapping import resolve_approved_visit_concept_rules
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository


LOGGER = logging.getLogger("orbis_omop.multi_patient_benchmark")

MAX_BENCHMARK_PATIENTS = 1_000
DEFAULT_BENCHMARK_LIMIT = 10
_SCHEMA_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

BENCHMARK_TABLES = (
    "person",
    "visit_occurrence",
    "visit_detail",
    "condition_occurrence",
)


def validate_benchmark_limit(limit: int) -> int:
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("benchmark limit must be at least 1")
    if limit > MAX_BENCHMARK_PATIENTS:
        raise ValueError(
            f"benchmark limit is capped at {MAX_BENCHMARK_PATIENTS} patients "
            "(never raise this cap without a new owner decision)"
        )
    return limit


def _validate_schema(value: str) -> str:
    if not _SCHEMA_IDENTIFIER.match(value or ""):
        raise ValueError("schema names must be plain identifiers")
    return value


def select_benchmark_patients(
    engine: Engine,
    *,
    source_schema: str,
    target_schema: str,
    limit: int,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
) -> list[int]:
    """Deterministic eligible-patient selection; SELECT only.

    Eligible = already present in the approved OMOP target person AND has a completed ORBIS case.
    ORDER BY id LIMIT n makes the cohort stable and reproducible for the same database state.
    """
    limit = validate_benchmark_limit(limit)
    source = _validate_schema(source_schema)
    target = _validate_schema(target_schema)
    statement = text(
        f"SELECT f.persnr AS person_id FROM {source}.fall f "
        f"JOIN {target}.person p ON p.person_id = f.persnr "
        "WHERE f.falltyp = 2 AND f.entldat IS NOT NULL "
        "GROUP BY f.persnr ORDER BY f.persnr LIMIT :limit"
    )
    with read_only_connection(engine) as connection:
        frame = fetch_dataframe(
            connection, statement.bindparams(limit=limit), batch_size=batch_size
        )
    return [int(value) for value in frame["person_id"].tolist()]


def build_shared_services(
    engine: Engine,
    *,
    source_schema: str,
    target_schema: str,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Resolve every patient-independent gate input ONCE; refusals abort the whole benchmark.

    These are the same calls the dry run performs internally; injecting them changes behaviour
    in no way - an unsigned/revoked approval fails the benchmark before the first patient.
    """
    visit_rules = resolve_approved_visit_concept_rules(
        engine, target_schema=target_schema
    ).rules
    detail_approval = resolve_approved_visit_detail_concepts(
        engine, target_schema=target_schema
    ).approvals
    condition_config = load_condition_mapping_config()
    repository = VocabularyRepository(engine, schema=target_schema)
    lookup = ConceptLookup(repository)
    concepts = resolve_approved_condition_concepts(
        engine,
        config=condition_config,
        target_schema=target_schema,
        concept_lookup=lookup,
        as_of_date=as_of,
    )
    resolver = ConditionCodeResolver.from_config(
        ConditionConceptAnalyzer(
            ConceptMapper(repository, lookup=lookup), repository=repository, as_of=as_of
        ),
        condition_config,
        as_of=as_of,
    )
    catalog_years = _resolve_catalog_years(
        engine, source_schema=source_schema, batch_size=batch_size
    )
    LOGGER.info(
        "MULTI_PATIENT BENCHMARK gates resolved: visit_rules+detail+condition approved, "
        "catalog_version_dictionary=%d",
        len(catalog_years or {}),
    )
    return {
        "visit_rules": visit_rules,
        "approved_detail_concepts": detail_approval,
        "condition_config": condition_config,
        "condition_concepts": concepts,
        "condition_resolver": resolver,
        "concept_lookup": lookup,
        "catalog_years": catalog_years,
        "as_of": as_of,
    }


def _empty_metrics() -> dict[str, Any]:
    metrics: dict[str, Any] = {
        "patients_selected": 0,
        "patients_processed": 0,
        "dry_run_success": 0,
        "dry_run_failed": 0,
        "failed_stages": {},
        "deduplication": {},
        "runtime": {},
    }
    for table in BENCHMARK_TABLES:
        metrics[table] = {state: 0 for state in BUCKET_STATES}
    metrics["care_site"] = {"state_counts": {}, "cases_total": 0}
    return metrics


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def run_multi_patient_benchmark(
    engine: Engine,
    *,
    limit: int = DEFAULT_BENCHMARK_LIMIT,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    care_site_rule: str = CARE_SITE_RULE_DEFAULT,
    shared_services: dict[str, Any] | None = None,
    patient_ids: list[int] | None = None,
    run_patient: Callable[[int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Benchmark the unchanged dry-run over a deterministic cohort; aggregate report only."""
    limit = validate_benchmark_limit(limit)
    care_site_rule = resolve_care_site_rule(care_site_rule)
    started = time.perf_counter()
    shared = (
        shared_services
        if shared_services is not None
        else build_shared_services(
            engine,
            source_schema=source_schema,
            target_schema=target_schema,
            batch_size=batch_size,
        )
    )
    selection_started = time.perf_counter()
    ids = (
        list(patient_ids)
        if patient_ids is not None
        else select_benchmark_patients(
            engine,
            source_schema=source_schema,
            target_schema=target_schema,
            limit=limit,
            batch_size=batch_size,
        )
    )
    selection_seconds = time.perf_counter() - selection_started

    metrics = _empty_metrics()
    metrics["patients_selected"] = len(ids)
    per_patient_seconds: list[float] = []
    for position, person_id in enumerate(ids, start=1):
        patient_started = time.perf_counter()
        try:
            if run_patient is not None:
                report = run_patient(person_id)
            else:
                with read_only_scope(engine):
                    report = run_single_patient_omop_dry_run(
                        engine,
                        person_id,
                        source_schema=source_schema,
                        target_schema=target_schema,
                        batch_size=batch_size,
                        care_site_rule=care_site_rule,
                        as_of=shared.get("as_of"),
                        visit_rules=shared.get("visit_rules"),
                        approved_detail_concepts=shared.get("approved_detail_concepts"),
                        condition_config=shared.get("condition_config"),
                        condition_concepts=shared.get("condition_concepts"),
                        concept_lookup=shared.get("concept_lookup"),
                        condition_resolver=shared.get("condition_resolver"),
                        catalog_years=shared.get("catalog_years"),
                    )
        except (ValueError, SQLAlchemyError, OSError) as exc:
            metrics["dry_run_failed"] += 1
            metrics["failed_stages"].setdefault(type(exc).__name__, 0)
            metrics["failed_stages"][type(exc).__name__] += 1
            LOGGER.error(
                "MULTI_PATIENT BENCHMARK patient position=%d outcome=error (%s)",
                position,
                type(exc).__name__,
            )
            per_patient_seconds.append(time.perf_counter() - patient_started)
            continue
        elapsed = time.perf_counter() - patient_started
        per_patient_seconds.append(elapsed)
        stage_errors = dict(report.get("stage_errors") or {})
        if stage_errors:
            metrics["dry_run_failed"] += 1
            for stage in stage_errors:
                metrics["failed_stages"][stage] = metrics["failed_stages"].get(stage, 0) + 1
        else:
            metrics["dry_run_success"] += 1
        metrics["patients_processed"] += 1
        patient_counts = {table: "0/0/0/0/0" for table in BENCHMARK_TABLES}
        for table in BENCHMARK_TABLES:
            table_report = (report.get("tables") or {}).get(table)
            if table_report is None:
                continue
            buckets = getattr(table_report, "buckets", {}) or {}
            for state in BUCKET_STATES:
                metrics[table][state] += int(buckets.get(state, 0))
            patient_counts[table] = "/".join(
                str(int(buckets.get(state, 0))) for state in BUCKET_STATES
            )
        care_states = dict(report.get("visit_care_site_states") or {})
        for state, count in care_states.items():
            totals = metrics["care_site"]["state_counts"]
            totals[state] = totals.get(state, 0) + int(count)
        metrics["care_site"]["cases_total"] += sum(int(count) for count in care_states.values())
        dedup = dict(report.get("deduplication") or {})
        for key, value in dedup.items():
            metrics["deduplication"][key] = metrics["deduplication"].get(key, 0) + int(value)
        LOGGER.info(
            "MULTI_PATIENT BENCHMARK patient position=%d outcome=%s seconds=%.1f %s",
            position,
            "error" if stage_errors else "ok",
            elapsed,
            " ".join(f"{table}={patient_counts[table]}" for table in BENCHMARK_TABLES),
        )

    total_seconds = time.perf_counter() - started
    metrics["runtime"] = {
        "total_seconds": round(total_seconds, 2),
        "selection_seconds": round(selection_seconds, 2),
        "per_patient_seconds": round(sum(per_patient_seconds), 2),
        "mean": round(sum(per_patient_seconds) / len(per_patient_seconds), 2)
        if per_patient_seconds
        else 0.0,
        "p50": round(_percentile(per_patient_seconds, 0.50), 2),
        "p95": round(_percentile(per_patient_seconds, 0.95), 2),
        "max": round(max(per_patient_seconds), 2) if per_patient_seconds else 0.0,
    }
    LOGGER.info(
        "MULTI_PATIENT BENCHMARK summary selected=%d processed=%d success=%d failed=%d",
        metrics["patients_selected"],
        metrics["patients_processed"],
        metrics["dry_run_success"],
        metrics["dry_run_failed"],
    )
    for table in BENCHMARK_TABLES:
        LOGGER.info(
            "MULTI_PATIENT BENCHMARK table=%s %s",
            table,
            " ".join(f"{state}={metrics[table][state]}" for state in BUCKET_STATES),
        )
    LOGGER.info(
        "MULTI_PATIENT BENCHMARK dedup %s",
        " ".join(f"{key}={value}" for key, value in sorted(metrics["deduplication"].items()))
        or "none",
    )
    LOGGER.info(
        "MULTI_PATIENT BENCHMARK care_site cases_total=%d %s",
        metrics["care_site"]["cases_total"],
        " ".join(
            f"{state}={count}"
            for state, count in sorted(metrics["care_site"]["state_counts"].items())
        )
        or "none",
    )
    LOGGER.info(
        "MULTI_PATIENT BENCHMARK runtime total=%.1fs selection=%.1fs mean=%.1fs p50=%.1fs "
        "p95=%.1fs max=%.1fs",
        metrics["runtime"]["total_seconds"],
        metrics["runtime"]["selection_seconds"],
        metrics["runtime"]["mean"],
        metrics["runtime"]["p50"],
        metrics["runtime"]["p95"],
        metrics["runtime"]["max"],
    )
    return metrics


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only multi-patient benchmark of the single-patient OMOP dry-run pipeline. "
            "Cannot write; cohort selection is deterministic and capped at "
            f"{MAX_BENCHMARK_PATIENTS} patients."
        )
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_BENCHMARK_LIMIT)
    parser.add_argument("--source-schema", default=None)
    parser.add_argument("--target-schema", default=None)
    parser.add_argument("--batch-size", type=int, default=1_000)
    parser.add_argument(
        "--care-site-rule",
        default=CARE_SITE_RULE_DEFAULT,
        choices=("none", "station", "department", "station_then_department"),
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        limit = validate_benchmark_limit(args.limit)
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
    except ValueError as exc:
        parser.error(str(exc))
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    settings = load_settings()
    source_schema = args.source_schema or settings.source_schema
    target_schema = args.target_schema or settings.target_schema
    try:
        with database_engine(settings) as engine:
            metrics = run_multi_patient_benchmark(
                engine,
                limit=limit,
                source_schema=source_schema,
                target_schema=target_schema,
                batch_size=args.batch_size,
                care_site_rule=care_site_rule,
            )
    except (OSError, ValueError, SQLAlchemyError) as exc:
        LOGGER.error("multi-patient benchmark failed (%s)", type(exc).__name__)
        LOGGER.debug("benchmark traceback", exc_info=True)
        return 1
    return 0 if metrics["patients_selected"] > 0 else 2


if __name__ == "__main__":
    sys.exit(main())
