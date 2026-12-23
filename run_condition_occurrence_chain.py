"""Run the bounded, read-only CONDITION_OCCURRENCE end-to-end chain (transform -> validate -> report).

Phase 3/4 tooling of the CONDITION_OCCURRENCE pipeline: it extracts the bounded person sample, runs
the CD-rule transformer, the contract validator and the aggregate report, and it can exercise the
mapping engine in **approved** mode against the signed registry
(``mappings/condition_occurrence_mapping.json``). Like every read-only runner it cannot write: no
``--execute``, no authorization flag, no record id, no loader import. The rule approval of
2026-12-22 (dossier sections 6, 10, 14) is not a load authorization; the only CONDITION write path
is the controlled single-load runner ``run_condition_occurrence_single_load.py`` behind its own
double-flag authorization, and no code path here could call it.

Modes: ``shadow`` (default) reports what the engine could resolve while applying **no** concept;
``approved`` builds ``ApprovedConditionRules`` through the gate - which re-verifies the signed
registry against the installed vocabulary every run - and applies unique standard targets for the
confirmed catalog versions only. Ambiguous codes never get a concept: they stay ``0`` with
``pending_review`` (CD-D5).
"""

import argparse
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.condition_occurrence_postgres_extract import (
    DEFAULT_MAX_CASE_ROWS,
    DEFAULT_MAX_CLASSIFICATION_ROWS,
    DEFAULT_MAX_DIAGNOSIS_ROWS,
    MAX_PERSON_LIMIT,
    catalog_version_years_from_dictionary,
    extract_catalog_dictionary,
    extract_condition_case_windows,
    extract_condition_cases,
    extract_condition_classifications,
    extract_condition_code_title_states,
    extract_condition_diagnoses,
    require_source_tables,
    select_condition_person_ids,
    validate_person_limit,
)
from extract.postgres_utils import DEFAULT_POSTGRES_BATCH_SIZE, read_only_connection
from reporting.condition_report import (
    format_condition_transformation_lines,
    log_condition_quality_diagnostics,
    summarize_condition_transformation,
)
from shared.condition_deduplication import (
    DEDUP_STATE_CONFLICTING,
    DEDUP_STATE_GRANDFATHERED,
    DEDUP_STATE_SELECTED,
    DEDUP_STATE_SUPERSEDED,
    apply_cd_d13_selection,
    deduplication_decision,
)
from shared.condition_mapping_analysis import (
    DEFAULT_MAX_RESOLVED_CODES,
    ConditionConceptAnalyzer,
    validate_resolved_code_count,
)
from shared.condition_occurrence_mapping import (
    ConditionCodeResolver,
    condition_mapping_overview,
    load_condition_mapping_config,
    resolve_approved_condition_concepts,
)
from shared.db_engine import database_engine
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository
from transform.condition_occurrence_transform import (
    ApprovedConditionRules,
    transform_condition_occurrence,
)
from validation.condition_occurrence_validation import validate_condition_candidates


LOGGER = logging.getLogger("run_condition_occurrence_chain")

MAPPING_MODE_SHADOW = "shadow"
MAPPING_MODE_APPROVED = "approved"
MAPPING_MODES = (MAPPING_MODE_SHADOW, MAPPING_MODE_APPROVED)
MAPPING_MODE_DEFAULT = MAPPING_MODE_SHADOW
DEFAULT_PERSON_LIMIT = 5


def resolve_condition_mapping_mode(value: str | None) -> str:
    if value is None:
        return MAPPING_MODE_DEFAULT
    if value not in MAPPING_MODES:
        raise ValueError("unknown CONDITION mapping mode: " + str(value))
    return value


def _extract_frames(
    engine: Engine,
    *,
    source_schema: str,
    target_schema: str,
    person_limit: int,
    batch_size: int,
    max_diagnosis_rows: int,
    max_classification_rows: int,
    max_case_rows: int,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with read_only_connection(engine) as connection:
        require_source_tables(connection, source_schema, target_schema)
        person_ids = select_condition_person_ids(
            connection, source_schema=source_schema, person_limit=person_limit
        )
        cases = extract_condition_cases(
            connection,
            source_schema=source_schema,
            target_schema=target_schema,
            person_ids=person_ids,
            max_rows=max_case_rows,
            batch_size=batch_size,
        )
        diagnoses = extract_condition_diagnoses(
            connection,
            source_schema=source_schema,
            person_ids=person_ids,
            max_rows=max_diagnosis_rows,
            batch_size=batch_size,
        )
        classifications = extract_condition_classifications(
            connection,
            source_schema=source_schema,
            target_schema=target_schema,
            person_ids=person_ids,
            max_rows=max_classification_rows,
            batch_size=batch_size,
        )
        windows = extract_condition_case_windows(
            connection,
            source_schema=source_schema,
            person_ids=person_ids,
            max_rows=max_case_rows,
            batch_size=batch_size,
        )
    LOGGER.info(
        "bounded sample: %d persons, %d cases, %d diagnosis rows, %d classification rows",
        len(person_ids), len(cases), len(diagnoses), len(classifications),
    )
    return diagnoses, classifications, cases, windows


def run_condition_occurrence_chain(
    engine: Engine | None,
    *,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
    person_limit: int = DEFAULT_PERSON_LIMIT,
    mapping_mode: str | None = None,
    structural_only: bool = False,
    as_of: date | None = None,
    max_resolved_codes: int = DEFAULT_MAX_RESOLVED_CODES,
    mapping_config_path: str | Path | None = None,
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    max_diagnosis_rows: int = DEFAULT_MAX_DIAGNOSIS_ROWS,
    max_classification_rows: int = DEFAULT_MAX_CLASSIFICATION_ROWS,
    max_case_rows: int = DEFAULT_MAX_CASE_ROWS,
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame] | None = None,
    concept_lookup: Any | None = None,
    analyzer_factory: Any | None = None,
    title_states: dict[tuple[str, int], str] | None = None,
) -> dict[str, Any]:
    """One read-only pass over extract -> transform -> validate -> report. Returns aggregates."""
    mode = resolve_condition_mapping_mode(mapping_mode)
    validate_person_limit(person_limit)
    as_of = as_of or date.today()

    config_path = mapping_config_path if mapping_config_path is not None else None
    config = (
        load_condition_mapping_config(config_path)
        if config_path is not None
        else load_condition_mapping_config()
    )
    overview = condition_mapping_overview(config)
    report: dict[str, Any] = {
        "mapping_mode": mode,
        "structural_only": bool(structural_only),
        "as_of": as_of.isoformat(),
        "approval_status": overview["approval_status"],
        "gate_activatable": overview["adapter"]["activatable"],
        "gate_blockers": overview["adapter"]["blockers"],
        "confirmed_catalog_versions": overview["version_compatibility"]["confirmed"],
        "pending_catalog_versions": overview["version_compatibility"]["pending"],
        "historical_code_confirmations": overview["version_compatibility"].get(
            "historical_code_confirmations"
        ),
        "title_gate": overview["version_compatibility"].get("title_gate"),
        "writes_performed": 0,
    }

    if frames is not None:
        diagnoses, classifications, cases, windows = frames
    else:
        if engine is None:
            raise ValueError("the chain needs an engine unless frames are injected")
        diagnoses, classifications, cases, windows = _extract_frames(
            engine,
            source_schema=source_schema,
            target_schema=target_schema,
            person_limit=person_limit,
            batch_size=batch_size,
            max_diagnosis_rows=max_diagnosis_rows,
            max_classification_rows=max_classification_rows,
            max_case_rows=max_case_rows,
        )

    concepts = None
    rules = None
    apply_concepts = mode == MAPPING_MODE_APPROVED and not structural_only
    lookup = concept_lookup
    repository = None
    if engine is not None and (apply_concepts or not structural_only):
        repository = VocabularyRepository(engine, schema=target_schema)
        lookup = ConceptLookup(repository)
    if apply_concepts:
        concepts = resolve_approved_condition_concepts(
            engine,
            config=config,
            target_schema=target_schema,
            concept_lookup=lookup,
            as_of_date=as_of,
        )
        rules = ApprovedConditionRules.from_config(config, concepts)
        report["approved_by"] = concepts.approved_by
        report["approved_at"] = concepts.approved_at
        report["condition_type_concept_id"] = concepts.condition_type_concept_id
        report["dagger_strip_applied"] = rules.dagger_rule_approved

    catalog_years: dict[int, int] | None = None
    if engine is not None:
        with read_only_connection(engine) as dictionary_connection:
            catalog_years = catalog_version_years_from_dictionary(
                extract_catalog_dictionary(dictionary_connection, source_schema=source_schema)
            )
    report["catalog_date_guard"] = {
        "active": bool(catalog_years),
        "catalog_years_resolved": len(catalog_years or {}),
    }

    structural = transform_condition_occurrence(
        classifications,
        diagnoses,
        cases,
        windows,
        None,
        rules=None,
        catalog_years=catalog_years,
        as_of=as_of,
    )
    structural_outcome = validate_condition_candidates(structural)
    report["structural"] = summarize_condition_transformation(
        structural, validation_summary=structural_outcome.summary()
    )

    if structural_only or diagnoses.empty:
        report["per_code_resolution"] = None
        return report

    distinct_codes = int(diagnoses["diagnosis_code"].nunique())
    validate_resolved_code_count(distinct_codes, max_resolved_codes)
    if analyzer_factory is not None:
        analyzer = analyzer_factory()
    else:
        if engine is None:
            raise ValueError("per-code resolution needs an engine, a resolver factory or a lookup")
        if repository is None:
            repository = VocabularyRepository(engine, schema=target_schema)
            lookup = ConceptLookup(repository)
        analyzer = ConditionConceptAnalyzer(
            ConceptMapper(repository, lookup=lookup), repository=repository, as_of=as_of
        )
    resolver = ConditionCodeResolver.from_config(analyzer, config, as_of=as_of)
    if apply_concepts and rules is not None and (
        rules.title_gate_enabled or rules.pair_confirmed_pairs
    ):
        row_versions = {int(v) for v in diagnoses["catalog_version_id"].dropna().unique()}
        if not isinstance(report.get("title_gate"), dict):
            report["title_gate"] = {}
        report["title_gate"]["bound_versions_present_on_rows"] = sorted(
            v for v in row_versions if rules.title_gate_binds(v)
        )
        pair_versions_present = sorted(
            v for v in row_versions if any(pair_v == v for _, pair_v in rules.pair_confirmed_pairs)
        )
        report["title_gate"]["historical_pair_versions_present_on_rows"] = pair_versions_present
        if pair_versions_present:
            report.setdefault("historical_pair_gate", {})["versions_present_on_rows"] = (
                pair_versions_present
            )
        if title_states is None:
            gated_versions = sorted(
                set(report["title_gate"]["bound_versions_present_on_rows"])
                | set(pair_versions_present)
            )
            if gated_versions:
                if engine is None:
                    raise ValueError(
                        "the title gate needs a connection (or injected title_states) for the "
                        "confirmed historical catalog versions"
                    )
                with read_only_connection(engine) as gate_connection:
                    title_states = extract_condition_code_title_states(
                        gate_connection,
                        source_schema=source_schema,
                        reference_diagtypid=rules.title_gate_reference_id,
                        codes=list(diagnoses["diagnosis_code"].dropna().unique()),
                        versions=gated_versions,
                    )
            else:
                title_states = {}
        report["title_gate"]["pairs_resolved"] = len(title_states)
    resolved = transform_condition_occurrence(
        classifications,
        diagnoses,
        cases,
        windows,
        resolver,
        rules=rules,
        title_states=title_states,
        catalog_years=catalog_years,
        as_of=as_of,
    )
    dedup_decision = deduplication_decision(config)
    if (
        dedup_decision is not None
        and dedup_decision.enabled
        and apply_concepts
        and engine is not None
    ):
        from sqlalchemy import text

        with read_only_connection(engine) as connection:
            loaded_ids = {
                int(value)
                for value in connection.execute(
                    text(
                        f"SELECT condition_occurrence_id FROM {target_schema}.condition_occurrence"
                    )
                ).scalars()
            }
        resolved = apply_cd_d13_selection(
            resolved, decision=dedup_decision, already_loaded_keys=loaded_ids
        )
        report["cd_d13"] = {
            "approved_by": dedup_decision.approved_by,
            "approved_at": dedup_decision.approved_at,
            "states": {
                state: int((resolved["_dedup_state"] == state).sum())
                for state in (
                    DEDUP_STATE_SELECTED,
                    DEDUP_STATE_SUPERSEDED,
                    DEDUP_STATE_GRANDFATHERED,
                    DEDUP_STATE_CONFLICTING,
                )
            },
        }
    resolved_outcome = validate_condition_candidates(
        resolved, approved_concepts=concepts, concept_lookup=lookup
    )
    report["distinct_diagnosis_codes"] = distinct_codes
    report["resolved"] = summarize_condition_transformation(
        resolved,
        validation_summary=resolved_outcome.summary(),
        resolver_report=resolver.as_report(),
    )
    log_condition_quality_diagnostics(
        resolved_outcome, resolved, LOGGER, resolver_report=resolver.as_report()
    )
    return report


def format_condition_chain_lines(report: dict[str, Any]) -> list[str]:
    lines = [
        f"CONDITION chain: mode={report['mapping_mode']} structural_only={report['structural_only']}",
        f"  approval: status={report['approval_status']} activatable={report['gate_activatable']}",
        f"  catalog versions: confirmed={report['confirmed_catalog_versions']} "
        f"pending={report['pending_catalog_versions']}",
    ]
    if report["gate_blockers"]:
        lines.append("  gate blockers: " + ", ".join(report["gate_blockers"]))
    historical = report.get("historical_code_confirmations")
    if isinstance(historical, dict) and historical.get("present"):
        lines.append(
            f"  historical code confirmations (CD-D6 §17.5): entries={historical['entries']} "
            f"approved={historical['approved']} pending={historical['pending']} "
            f"reference={historical.get('reference_catalog_version_id')}"
        )
    if "approved_by" in report:
        lines.append(
            f"  approved decision: concept={report['condition_type_concept_id']} "
            f"by={report['approved_by']} at={report['approved_at']} "
            f"dagger_strip={report['dagger_strip_applied']}"
        )
    title_gate = report.get("title_gate")
    if isinstance(title_gate, dict) and title_gate.get("reference_catalog_version_id") is not None:
        held = (report.get("resolved") or {}).get("concept_state_counts", {}).get(
            "held_by_title_gate_cd_d6a", 0
        )
        suffix = ""
        if "pairs_resolved" in title_gate:
            suffix = (
                " bound_on_rows="
                + str(title_gate.get("bound_versions_present_on_rows"))
                + f" pairs_checked={title_gate['pairs_resolved']} held={held}"
            )
        lines.append(
            "  title gate (CD-D6 Stufe A): mode="
            f"{title_gate.get('mode')} reference={title_gate['reference_catalog_version_id']} "
            f"mandatory={title_gate.get('mandatory')} bound={title_gate.get('bound_historical_versions')}"
            + suffix
        )
    guard = report.get("catalog_date_guard")
    if isinstance(guard, dict):
        lines.append(
            f"  date guard (diagtypid massgeblich, feststdatum nur Wache): "
            f"active={guard.get('active')} catalog_years={guard.get('catalog_years_resolved')}"
        )
    for key, label in (("structural", "structural pass"), ("resolved", "resolved pass")):
        section = report.get(key)
        if isinstance(section, dict):
            lines.append(f"  {label}:")
            lines.extend("    " + line for line in format_condition_transformation_lines(section))
    per_code = report.get("per_code_resolution")
    if per_code is None and report.get("resolved") is None:
        lines.append("  per-code resolution: skipped (structural-only or no diagnosis rows)")
    elif "distinct_diagnosis_codes" in report:
        lines.append(f"  distinct diagnosis codes: {report['distinct_diagnosis_codes']}")
    lines.append(f"  writes performed: {report['writes_performed']}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mapping-mode",
        choices=MAPPING_MODES,
        default=MAPPING_MODE_DEFAULT,
        help=(
            "shadow (default) applies no concept; approved builds the rules through the signed "
            "gate and verifies them against the installed vocabulary."
        ),
    )
    parser.add_argument(
        "--person-limit",
        type=int,
        default=DEFAULT_PERSON_LIMIT,
        help=f"Persons in the read-only sample; never more than {MAX_PERSON_LIMIT}.",
    )
    parser.add_argument(
        "--structural-only",
        action="store_true",
        help="Skip per-code vocabulary reads (large samples stay inside the code ceiling).",
    )
    parser.add_argument(
        "--max-resolved-codes",
        type=int,
        default=DEFAULT_MAX_RESOLVED_CODES,
        help="Ceiling for per-code resolution; checked before the first vocabulary read.",
    )
    parser.add_argument("--as-of", default=None, help="ISO data-as-of date for the CD-D3 bounds.")
    parser.add_argument("--mapping-config", default=None, help="Alternative CONDITION mapping file.")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument("--max-diagnosis-rows", type=int, default=DEFAULT_MAX_DIAGNOSIS_ROWS)
    parser.add_argument("--max-classification-rows", type=int, default=DEFAULT_MAX_CLASSIFICATION_ROWS)
    parser.add_argument("--max-case-rows", type=int, default=DEFAULT_MAX_CASE_ROWS)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        validate_person_limit(args.person_limit)
        resolve_condition_mapping_mode(args.mapping_mode)
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
    except ValueError as exc:
        parser.error(str(exc))
        return 1

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            report = run_condition_occurrence_chain(
                engine,
                source_schema=settings.source_schema,
                target_schema=settings.target_schema,
                person_limit=args.person_limit,
                mapping_mode=args.mapping_mode,
                structural_only=args.structural_only,
                as_of=as_of,
                max_resolved_codes=args.max_resolved_codes,
                mapping_config_path=args.mapping_config,
                batch_size=args.batch_size,
                max_diagnosis_rows=args.max_diagnosis_rows,
                max_classification_rows=args.max_classification_rows,
                max_case_rows=args.max_case_rows,
            )
        for line in format_condition_chain_lines(report):
            LOGGER.info(line)
        resolved = report.get("resolved") or {}
        LOGGER.info(
            "CONDITION chain conclusion: concepts applied=%s, load_ready=%s, writes=%d; this "
            "runner cannot write - the rule approval is not a write authorization, the only "
            "write path is the single-load runner behind --execute plus its authorization flag",
            (resolved.get("validation") or {}).get("concepts_written", 0),
            (resolved.get("validation") or {}).get("load_ready", 0),
            report["writes_performed"],
        )
        return 0
    except ValueError as exc:
        LOGGER.error("CONDITION_OCCURRENCE chain failed: %s", exc)
        return 1
    except (OSError, SQLAlchemyError) as exc:
        LOGGER.error("CONDITION_OCCURRENCE chain failed (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
