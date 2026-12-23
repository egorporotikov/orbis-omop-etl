"""Controlled CONDITION_OCCURRENCE single-load runner - one classification row, never bulk.

This is the only CONDITION_OCCURRENCE write path in the repository and it is deliberately narrow
(design: ``docs/condition_single_load_plan.md`` section 4, built on the owner's instruction of
2026-12-23):

* exactly one explicit ``--classification-key`` (``falldiagartid``); the single path hard-codes a
  one-row scope - there is no ``--row-limit``, no selection mode, no loop, no bulk flag;
* a real INSERT requires BOTH ``--execute`` AND ``--authorize-single-condition-load`` plus the
  approved mapping mode; without both flags the run is a read-only dry-run (the default);
* the candidate is selected only through the full approved pipeline - the signed registry gate
  (re-verified against the installed vocabulary on every run), the CD-rule transformer with the
  mandatory title gate, and the contract validator. A SQL prefilter never proves a candidate;
* exactly one ``load_ready`` row for that key must exist, or the run aborts with aggregate reasons;
* the loader re-checks PERSON, the parent VISIT_OCCURRENCE (including its ``person_id``), the
  contract, the concepts and the id-absence inside the write transaction; an existing id is a
  conflict - never an update.

Everything not covered above stays exactly as approved: no mapping rule is re-implemented here,
no concept is ever defaulted, and the log is aggregate-only (no patient identifiers, no codes).
"""

import argparse
import logging
import sys
import time
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.condition_occurrence_postgres_extract import (
    catalog_version_years_from_dictionary,
    extract_catalog_dictionary,
    extract_condition_case_windows,
    extract_condition_cases,
    extract_condition_classifications,
    extract_condition_code_title_states,
    extract_condition_diagnoses,
    require_source_tables,
)
from extract.postgres_utils import (
    DEFAULT_POSTGRES_BATCH_SIZE,
    read_only_connection,
)
from load.condition_occurrence_load import (
    ConditionOccurrenceLoadResult,
    load_condition_occurrence,
)
from shared.condition_mapping_analysis import ConditionConceptAnalyzer
from shared.condition_deduplication import (
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SELECTED,
    DEDUP_STATE_SUPERSEDED,
    apply_cd_d13_selection,
    deduplication_decision,
)
from shared.condition_occurrence_mapping import (
    ApprovedConditionConcepts,
    ConditionCodeResolver,
    load_condition_mapping_config,
    resolve_approved_condition_concepts,
)
from reporting.condition_report import log_condition_quality_diagnostics
from shared.db_engine import database_engine
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository
from transform.condition_occurrence_transform import (
    OMOP_CONDITION_OCCURRENCE_COLUMNS,
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from validation.condition_occurrence_validation import validate_condition_candidates


LOGGER = logging.getLogger("run_condition_occurrence_single_load")

MAPPING_MODE_APPROVED = "approved"
MAPPING_MODES = (MAPPING_MODE_APPROVED,)
SINGLE_ROW_SCOPE = 1


def validate_single_classification_key(classification_key: object) -> int:
    try:
        key = int(str(classification_key).strip())
    except (TypeError, ValueError):
        raise ValueError("exactly one numeric --classification-key is required") from None
    if key <= 0 or str(key) != str(classification_key).strip():
        raise ValueError("exactly one numeric --classification-key is required")
    return key


def _select_person_for_classification(
    connection: Any,
    classification_key: int,
    *,
    source_schema: str,
) -> int | None:
    statement = text(
        f"SELECT fa.persnr AS persnr "
        f"FROM {source_schema}.fall_diag_arten a "
        f"JOIN {source_schema}.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid "
        f"JOIN {source_schema}.fall fa ON fa.fallid = fd.fallid "
        f"WHERE a.falldiagartid = :classification_key"
    )
    frame = pd.read_sql(statement.bindparams(classification_key=classification_key), connection)
    if frame.empty:
        return None
    if len(frame) != 1:
        raise ValueError(
            "the classification key must resolve to exactly one source person; refusing to guess"
        )
    person = frame["persnr"].iloc[0]
    if person is None or pd.isna(person):
        raise ValueError("the selected classification row has no source person")
    return int(person)


def _read_target_condition_ids(engine: Engine, *, target_schema: str) -> set[int]:
    """Read-only snapshot of the target ids - the CD-D13 grandfathering basis (dossier §24.2)."""
    if engine is None:
        raise ValueError(
            "CD-D13 grandfathering needs either the engine or an explicit already_loaded_keys"
        )
    with read_only_connection(engine) as connection:
        statement = text(
            f"SELECT condition_occurrence_id FROM {target_schema}.condition_occurrence"
        )
        return {int(value) for value in connection.execute(statement).scalars()}


def _cd_d13_note(candidates: pd.DataFrame) -> str:
    if "_dedup_state" not in candidates:
        return ""
    states = candidates["_dedup_state"].dropna()
    if states.empty:
        return ""
    return (
        " | CD-D13 (dossier §24): grandfathered="
        f"{int((states == DEDUP_STATE_GRANDFATHERED).sum())}"
        f" superseded={int((states == DEDUP_STATE_SUPERSEDED).sum())}"
        f" conflicting={int((states == DEDUP_STATE_CONFLICTING).sum())}"
        " - a grandfathered group is already in the target and is never inserted a second time"
    )


def _extract_person_frames(
    engine: Engine,
    person_id: int,
    *,
    source_schema: str,
    target_schema: str,
    batch_size: int,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with read_only_connection(engine) as connection:
        require_source_tables(connection, source_schema, target_schema)
        person_ids = [int(person_id)]
        cases = extract_condition_cases(
            connection,
            source_schema=source_schema,
            target_schema=target_schema,
            person_ids=person_ids,
            batch_size=batch_size,
        )
        diagnoses = extract_condition_diagnoses(
            connection,
            source_schema=source_schema,
            person_ids=person_ids,
            batch_size=batch_size,
        )
        classifications = extract_condition_classifications(
            connection,
            source_schema=source_schema,
            target_schema=target_schema,
            person_ids=person_ids,
            batch_size=batch_size,
        )
        windows = extract_condition_case_windows(
            connection,
            source_schema=source_schema,
            person_ids=person_ids,
            batch_size=batch_size,
        )
    return diagnoses, classifications, cases, windows


def _resolve_catalog_years(
    engine: Engine,
    *,
    source_schema: str,
    batch_size: int,
) -> dict[int, int]:
    with read_only_connection(engine) as connection:
        return catalog_version_years_from_dictionary(
            extract_catalog_dictionary(connection, source_schema=source_schema, batch_size=batch_size)
        )


def _title_states_for_rows(
    engine: Engine,
    diagnoses: pd.DataFrame,
    rules: ApprovedConditionRules,
    *,
    source_schema: str,
    batch_size: int,
) -> dict[tuple[str, int], str]:
    row_versions = {int(v) for v in diagnoses["catalog_version_id"].dropna().unique()}
    gated = sorted(
        v
        for v in row_versions
        if rules.title_gate_binds(v)
        or any(pair_v == v for _, pair_v in rules.pair_confirmed_pairs)
    )
    if not gated:
        return {}
    with read_only_connection(engine) as connection:
        return extract_condition_code_title_states(
            connection,
            source_schema=source_schema,
            reference_diagtypid=rules.title_gate_reference_id,
            codes=list(diagnoses["diagnosis_code"].dropna().unique()),
            versions=gated,
        )


def run_condition_single_load(
    engine: Engine,
    classification_key: int,
    *,
    authorized: bool = False,
    execute: bool = False,
    mapping_mode: str = MAPPING_MODE_APPROVED,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    as_of: date | None = None,
    config: dict[str, Any] | None = None,
    mapping_config_path: str | Path | None = None,
    concept_lookup: Any | None = None,
    resolver: ConditionCodeResolver | None = None,
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame] | None = None,
    title_states: dict[tuple[str, int], str] | None = None,
    catalog_years: dict[int, int] | None = None,
    already_loaded_keys: Iterable[int] | None = None,
) -> dict[str, Any]:
    """Run the full approved pipeline for ONE classification row; write only when authorized.

    ``frames``/``title_states``/``catalog_years``/``resolver``/``concept_lookup``/``config`` are
    injection points for the synthetic offline tests; production runs leave them unset and the
    function reads every input read-only from the real schemas.
    """
    key = validate_single_classification_key(classification_key)
    if mapping_mode != MAPPING_MODE_APPROVED:
        raise ValueError(
            "the single CONDITION load runs only in approved mapping mode - shadow mode applies "
            "no concept and therefore can never produce a load-ready row"
        )
    if execute and not authorized:
        raise ValueError(
            "single-condition execution requires the explicit per-record authorization flag"
        )
    if authorized and not execute:
        raise ValueError(
            "the authorization flag is only meaningful together with --execute"
        )
    as_of = as_of or date.today()
    stage_started = time.perf_counter()
    stage_timings: dict[str, float] = {}

    def _stage(name: str) -> None:
        nonlocal stage_started
        now = time.perf_counter()
        stage_timings[name] = round(stage_timings.get(name, 0.0) + (now - stage_started), 2)
        stage_started = now

    if config is not None:
        condition_config = config
    elif mapping_config_path is not None:
        condition_config = load_condition_mapping_config(mapping_config_path)
    else:
        condition_config = load_condition_mapping_config()

    _stage("config")
    lookup = concept_lookup
    if lookup is None:
        lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    # The gate re-verifies the signed registry against the installed vocabulary on every run;
    # 32817 is refused outright (dossier CD-D9).
    concepts: ApprovedConditionConcepts = resolve_approved_condition_concepts(
        engine, config=condition_config, target_schema=target_schema,
        concept_lookup=lookup, as_of_date=as_of,
    )
    rules = ApprovedConditionRules.from_config(condition_config, concepts)
    _stage("gate")

    if frames is not None:
        diagnoses, classifications, cases, windows = frames
    else:
        with read_only_connection(engine) as connection:
            person_id = _select_person_for_classification(
                connection, key, source_schema=source_schema
            )
        if person_id is None:
            raise ValueError("no source classification row exists for the selected key")
        diagnoses, classifications, cases, windows = _extract_person_frames(
            engine,
            person_id,
            source_schema=source_schema,
            target_schema=target_schema,
            batch_size=batch_size,
        )
    _stage("extraction")

    if catalog_years is None and engine is not None and frames is None:
        catalog_years = _resolve_catalog_years(
            engine, source_schema=source_schema, batch_size=batch_size
        )
    _stage("catalog_years")

    active_resolver = resolver
    if active_resolver is None:
        repository = VocabularyRepository(engine, schema=target_schema)
        analyzer = ConditionConceptAnalyzer(
            ConceptMapper(repository, lookup=lookup), repository=repository, as_of=as_of
        )
        active_resolver = ConditionCodeResolver.from_config(
            analyzer, condition_config, as_of=as_of
        )
    _stage("resolver_build")

    resolved_title_states = title_states
    if resolved_title_states is None:
        if engine is not None and frames is None:
            resolved_title_states = _title_states_for_rows(
                engine, diagnoses, rules, source_schema=source_schema, batch_size=batch_size
            )
        else:
            resolved_title_states = {}
    _stage("title_states")

    candidates = transform_condition_occurrence(
        classifications,
        diagnoses,
        cases,
        windows,
        active_resolver,
        rules=rules,
        title_states=resolved_title_states,
        catalog_years=catalog_years,
        as_of=as_of,
    )
    _stage("transform")
    dedup_decision = deduplication_decision(condition_config)
    if dedup_decision is not None and dedup_decision.enabled:
        loaded_keys = already_loaded_keys
        if loaded_keys is None:
            loaded_keys = _read_target_condition_ids(engine, target_schema=target_schema)
        candidates = apply_cd_d13_selection(
            candidates, decision=dedup_decision, already_loaded_keys=loaded_keys
        )
        states = candidates.get("_dedup_state", pd.Series(dtype=object)).dropna()
        LOGGER.info(
            "CONDITION CD-D13 active: approved_by=%s approved_at=%s selected=%d superseded=%d "
            "grandfathered=%d conflicting=%d",
            dedup_decision.approved_by,
            dedup_decision.approved_at,
            int((states == DEDUP_STATE_SELECTED).sum()),
            int((states == DEDUP_STATE_SUPERSEDED).sum()),
            int((states == DEDUP_STATE_GRANDFATHERED).sum()),
            int((states == DEDUP_STATE_CONFLICTING).sum()),
        )

    _stage("cd_d13")

    outcome = validate_condition_candidates(
        candidates, approved_concepts=concepts, concept_lookup=lookup
    )
    _stage("validate")

    identifier_mask = outcome.load_ready["condition_occurrence_id"].map(
        lambda value: value is not None
        and not (isinstance(value, float) and pd.isna(value))
        and int(value) == key
    )
    matching = outcome.load_ready.loc[identifier_mask]
    if len(matching) != SINGLE_ROW_SCOPE:
        summary = outcome.summary()
        raise ValueError(
            "single CONDITION load requires exactly one load_ready row for the selected key "
            f"(found {len(matching)}); pipeline states: load_ready={summary['load_ready']} "
            f"pending={summary['pending']} excluded={summary['excluded']} "
            f"rejected={summary['rejected']}"
            + _cd_d13_note(candidates)
        )
    row_frame = matching.loc[:, list(OMOP_CONDITION_OCCURRENCE_COLUMNS)]

    load_result: ConditionOccurrenceLoadResult = load_condition_occurrence(
        engine,
        row_frame,
        approved_concepts=concepts,
        target_schema=target_schema,
        execute=execute,
        concept_lookup=lookup,
    )
    _stage("load")
    LOGGER.info(
        "CONDITION single load timings (s): %s",
        ", ".join(f"{name}={value}" for name, value in stage_timings.items()),
    )
    if execute and load_result.existing_id_conflicts:
        raise ValueError(
            "the condition_occurrence_id already exists in the target; an existing id is an "
            "ID conflict, never an update or overwrite"
        )
    summary = outcome.summary()
    LOGGER.info(
        "CONDITION single load: mode=%s execute=%s load_ready_total=%d pending=%d excluded=%d "
        "rejected=%d dry_run=%s existing_id_conflicts=%d loaded_rows=%d "
        "gate=approved concepts_from=local_mapping_registry approved_by=%s approved_at=%s",
        mapping_mode,
        execute,
        summary["load_ready"],
        summary["pending"],
        summary["excluded"],
        summary["rejected"],
        load_result.dry_run,
        load_result.existing_id_conflicts,
        load_result.loaded_rows,
        concepts.approved_by,
        concepts.approved_at,
    )
    log_condition_quality_diagnostics(
        outcome,
        candidates,
        LOGGER,
        load_result=load_result,
        resolver_report=active_resolver.as_report(),
    )
    return {
        "mapping_mode": mapping_mode,
        "execute": bool(execute),
        "authorized": bool(authorized),
        "pipeline": summary,
        "load": load_result,
        "approved_by": concepts.approved_by,
        "approved_at": concepts.approved_at,
        "condition_type_concept_id": concepts.condition_type_concept_id,
        "writes_performed": load_result.loaded_rows,
    }


def run_condition_occurrence_end_to_end_dry_run(
    engine: Engine,
    classification_key: int,
    *,
    mapping_mode: str = MAPPING_MODE_APPROVED,
    **kwargs: Any,
) -> dict[str, Any]:
    """Read-only dry-run of the single-load path; it can never write."""
    return run_condition_single_load(
        engine,
        classification_key,
        mapping_mode=mapping_mode,
        execute=False,
        authorized=False,
        **kwargs,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--classification-key",
        type=int,
        required=True,
        help="Exactly one falldiagartid; the single path never loops over more rows.",
    )
    parser.add_argument(
        "--mapping-mode",
        choices=MAPPING_MODES,
        default=MAPPING_MODE_APPROVED,
        help="Only approved mode exists here: shadow applies no concept and loads nothing.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Write the single row; only with --authorize-single-condition-load.",
    )
    parser.add_argument(
        "--authorize-single-condition-load",
        action="store_true",
        help="Explicit per-record write authorization; only with --execute.",
    )
    parser.add_argument("--as-of", default=None, help="ISO as-of date for the CD-D3 bounds.")
    parser.add_argument("--mapping-config", default=None, help="Alternative CONDITION mapping file.")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.execute != args.authorize_single_condition_load:
        parser.error(
            "writing requires BOTH --execute and --authorize-single-condition-load; "
            "without both flags the run is a dry-run"
        )
    try:
        validate_single_classification_key(args.classification_key)
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
    except ValueError as exc:
        parser.error(str(exc))
        return 1

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            report = run_condition_single_load(
                engine,
                args.classification_key,
                authorized=args.authorize_single_condition_load,
                execute=args.execute,
                mapping_mode=args.mapping_mode,
                source_schema=settings.source_schema,
                target_schema=settings.target_schema,
                batch_size=args.batch_size,
                as_of=as_of,
                mapping_config_path=args.mapping_config,
            )
    except ValueError as exc:
        LOGGER.error("CONDITION_OCCURRENCE single load refused: %s", exc)
        return 1
    except (OSError, SQLAlchemyError) as exc:
        LOGGER.error("CONDITION_OCCURRENCE single load failed (%s)", type(exc).__name__)
        return 1

    LOGGER.info(
        "CONDITION_OCCURRENCE single load conclusion: dry_run=%s loaded=%d conflicts=%d; "
        "the target row appears only through the double-flag authorized path",
        report["load"].dry_run,
        report["load"].loaded_rows,
        report["load"].existing_id_conflicts,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
