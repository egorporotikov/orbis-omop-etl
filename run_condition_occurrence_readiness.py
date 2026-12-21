"""Run the bounded, read-only CONDITION_OCCURRENCE readiness analysis.

Phase 2 of the CONDITION_OCCURRENCE work: measure how far the proven source chain
(``diagnosen`` -> ``fall_diagnosen`` -> ``fall_diag_arten``) can be resolved against the installed
vocabulary and how complete its data is. This runner has no transformer, no loader, and no write
path: it never applies a concept, never selects among ambiguous targets, and approves nothing. The
open decisions CD-D1 ... CD-D12 in ``docs/condition_concept_approval_record.md`` stay open here.
"""

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from extract.condition_occurrence_postgres_extract import (
    DEFAULT_MAX_CASE_ROWS,
    DEFAULT_MAX_CLASSIFICATION_ROWS,
    DEFAULT_MAX_DIAGNOSIS_ROWS,
    MAX_PERSON_LIMIT,
    extract_catalog_dictionary,
    extract_condition_cases,
    extract_condition_classifications,
    extract_condition_diagnoses,
    extract_condition_population_classification_summary,
    extract_condition_population_reference_summary,
    extract_condition_population_summary,
    extract_diagnosis_kind_dictionary,
    require_source_tables,
    select_condition_person_ids,
    validate_person_limit,
)
from extract.postgres_utils import DEFAULT_POSTGRES_BATCH_SIZE, read_only_connection
from reporting.condition_report import (
    analyse_condition_readiness,
    empty_case_frame,
    empty_classification_frame,
    empty_diagnosis_frame,
    format_condition_readiness_lines,
)
from shared.condition_mapping_analysis import (
    DEFAULT_MAX_RESOLVED_CODES,
    ICD10GM_VOCABULARY_ID,
    ConditionConceptAnalyzer,
    describe_condition_approval_gate,
    validate_resolved_code_count,
)
from shared.db_engine import database_engine
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository


LOGGER = logging.getLogger("orbis_omop.condition_occurrence_readiness")
SCOPES = ("sample", "population", "both")
DEFAULT_PERSON_LIMIT = 20
REPORT_DIRECTORY = Path("data", "output")


def run_condition_occurrence_readiness(
    engine,
    *,
    source_schema: str,
    target_schema: str,
    person_limit: int = MAX_PERSON_LIMIT,
    scope: str = "sample",
    mappings_dir: str = "mappings",
    batch_size: int = DEFAULT_POSTGRES_BATCH_SIZE,
    max_diagnosis_rows: int = DEFAULT_MAX_DIAGNOSIS_ROWS,
    max_classification_rows: int = DEFAULT_MAX_CLASSIFICATION_ROWS,
    max_case_rows: int = DEFAULT_MAX_CASE_ROWS,
    max_resolved_codes: int = DEFAULT_MAX_RESOLVED_CODES,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Collect the aggregate readiness report for one bounded read-only run."""
    resolved_as_of = date.today() if as_of is None else as_of
    limit = validate_person_limit(person_limit)
    repository = VocabularyRepository(engine, schema=target_schema, batch_size=batch_size)
    analyzer = ConditionConceptAnalyzer(
        ConceptMapper(repository, ConceptLookup(repository)),
        repository=repository,
        as_of=resolved_as_of,
    )
    report: dict[str, Any] = {
        "phase": "condition_occurrence_readiness",
        "data_as_of": resolved_as_of.isoformat(),
        "source_schema": source_schema,
        "target_schema": target_schema,
        "scope": scope,
        "person_limit": limit,
        "read_only": True,
        "concepts_applied": 0,
        "auto_selection_performed": False,
        "auto_approval_performed": False,
        "no_transformer": True,
        "no_loader": True,
    }
    with read_only_connection(engine) as connection:
        require_source_tables(connection, source_schema, target_schema)
        report["installed_vocabulary_version"] = repository.get_vocabulary_version(ICD10GM_VOCABULARY_ID)
        report["approval_gate"] = describe_condition_approval_gate(
            mappings_dir,
            installed_vocabulary_version=report["installed_vocabulary_version"],
        )
        if scope in {"population", "both"}:
            report["population"] = _population_section(
                connection,
                source_schema=source_schema,
                target_schema=target_schema,
                batch_size=batch_size,
                as_of=resolved_as_of,
            )
        if scope in {"sample", "both"}:
            report["sample"] = _sample_section(
                connection,
                analyzer,
                source_schema=source_schema,
                target_schema=target_schema,
                person_limit=limit,
                batch_size=batch_size,
                max_diagnosis_rows=max_diagnosis_rows,
                max_classification_rows=max_classification_rows,
                max_case_rows=max_case_rows,
                max_resolved_codes=max_resolved_codes,
                as_of=resolved_as_of,
            )
    return report


def _population_section(
    connection,
    *,
    source_schema: str,
    target_schema: str,
    batch_size: int,
    as_of: date,
) -> dict[str, Any]:
    return {
        "code_resolution": extract_condition_population_summary(
            connection, source_schema=source_schema, target_schema=target_schema, batch_size=batch_size
        ),
        "references": extract_condition_population_reference_summary(
            connection, source_schema=source_schema, target_schema=target_schema, batch_size=batch_size
        ),
        "classification": extract_condition_population_classification_summary(
            connection, source_schema=source_schema, as_of_year=as_of.year, batch_size=batch_size
        ),
    }


def _sample_section(
    connection,
    analyzer: ConditionConceptAnalyzer,
    *,
    source_schema: str,
    target_schema: str,
    person_limit: int,
    batch_size: int,
    max_diagnosis_rows: int,
    max_classification_rows: int,
    max_case_rows: int,
    max_resolved_codes: int,
    as_of: date,
) -> dict[str, Any]:
    person_ids = select_condition_person_ids(
        connection, source_schema=source_schema, person_limit=person_limit, batch_size=batch_size
    )
    section: dict[str, Any] = {"selected_persons": len(person_ids)}
    if not person_ids:
        section["note"] = "no person carries case diagnoses in the selected source schema"
        section["mapping"] = analyzer.as_report()
        section["data_quality"] = analyse_condition_readiness(
            empty_diagnosis_frame(),
            empty_classification_frame(),
            empty_case_frame(),
            as_of=as_of,
        )
        return section

    cases = extract_condition_cases(
        connection,
        source_schema=source_schema,
        target_schema=target_schema,
        person_ids=person_ids,
        max_rows=max_case_rows,
        batch_size=batch_size,
    )
    diagnoses = extract_condition_diagnoses(
        connection, source_schema=source_schema, person_ids=person_ids,
        max_rows=max_diagnosis_rows, batch_size=batch_size,
    )
    classifications = extract_condition_classifications(
        connection,
        source_schema=source_schema,
        target_schema=target_schema,
        person_ids=person_ids,
        max_rows=max_classification_rows,
        batch_size=batch_size,
    )
    distinct_codes = diagnoses["diagnosis_code"].dropna().nunique() if len(diagnoses) else 0
    validate_resolved_code_count(int(distinct_codes), max_resolved_codes)
    section["resolved_code_ceiling"] = max_resolved_codes
    section["distinct_codes_for_resolution"] = int(distinct_codes)
    analyzer.classify_frame(diagnoses)
    section["catalog_versions"] = _dictionary_summary(
        extract_catalog_dictionary(connection, source_schema=source_schema, batch_size=batch_size),
        "catalog_version_id",
    )
    section["diagnosis_kinds"] = _dictionary_summary(
        extract_diagnosis_kind_dictionary(connection, source_schema=source_schema, batch_size=batch_size),
        "diagnosis_kind_id",
    )
    section["mapping"] = analyzer.as_report()
    section["data_quality"] = analyse_condition_readiness(
        diagnoses, classifications, cases, as_of=as_of
    )
    return section


def _dictionary_summary(frame: pd.DataFrame, key_column: str) -> dict[str, Any]:
    if frame is None or frame.empty:
        return {"entries": 0}
    return {
        "entries": int(len(frame)),
        "keys": [int(value) for value in frame[key_column].dropna().tolist()],
    }


def format_condition_report_lines(report: dict[str, Any]) -> list[str]:
    """Render aggregate log lines only: no code, no identifier, no source value."""
    lines = [
        (
            "CONDITION_OCCURRENCE readiness "
            f"scope={report['scope']} read_only={report['read_only']} "
            f"person_limit={report['person_limit']} "
            f"vocabulary={report.get('installed_vocabulary_version')} "
            f"concepts_applied={report['concepts_applied']} "
            f"auto_selection_performed={report['auto_selection_performed']}"
        )
    ]
    gate = report.get("approval_gate")
    if gate:
        lines.append(
            "CONDITION_OCCURRENCE approval gate "
            f"mapping_file_present={gate['mapping_file_present']} "
            f"configured={gate['configured_mappings']} approved={gate['approved_mappings']} "
            f"pending={gate['pending_mappings']} activatable={gate['activatable']} "
            f"decisions_open={len(gate['decisions_open'])} "
            f"blockers={gate['blockers']}"
        )
    population = report.get("population")
    if population:
        for group in ("code_resolution", "references", "classification"):
            lines.append(f"CONDITION_OCCURRENCE population {group} {population.get(group)}")
    sample = report.get("sample")
    if sample:
        lines.append(f"CONDITION_OCCURRENCE sample selection persons={sample['selected_persons']}")
        if "resolved_code_ceiling" in sample:
            lines.append(
                "CONDITION_OCCURRENCE per-code resolution bound "
                f"distinct_codes={sample['distinct_codes_for_resolution']} "
                f"ceiling={sample['resolved_code_ceiling']} "
                "engine_cost_note=one vocabulary read per concept lookup"
            )
        mapping = sample.get("mapping")
        if mapping:
            lines.append(
                "CONDITION_OCCURRENCE mapping report "
                f"pairs={mapping['classified_pairs']} codes={mapping['distinct_codes']} "
                f"loadable_rows={mapping['loadable_rows']} "
                f"loadable_share={mapping['loadable_row_share']} "
                f"ambiguous_target_rows={mapping['ambiguous_target_rows']} "
                f"unmapped_rows={mapping['unmapped_rows']} "
                f"state_counts_rows={mapping['state_counts_rows']} "
                f"targets_applied={mapping['targets_applied']}"
            )
            lines.append(
                "CONDITION_OCCURRENCE mapping per catalog version "
                f"{mapping['per_catalog_version']}"
            )
        if "data_quality" in sample:
            lines.extend(format_condition_readiness_lines(sample["data_quality"]))
    return lines


def write_report_file(report: dict[str, Any], path: str | Path) -> Path:
    """Write the aggregate report below data/output only; identifiers are never part of it."""
    target = Path(path)
    resolved = target.resolve()
    root = REPORT_DIRECTORY.resolve()
    if root not in resolved.parents and resolved.parent != root:
        raise ValueError("report file must live inside data/output")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(json.dumps(report, indent=2, default=str, sort_keys=True), encoding="utf-8")
    return resolved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=SCOPES,
        default="sample",
        help="sample: bounded per-person analysis; population: whole-population aggregates in SQL.",
    )
    parser.add_argument(
        "--person-limit",
        type=int,
        default=DEFAULT_PERSON_LIMIT,
        help=(
            f"Persons in the read-only sample; never more than {MAX_PERSON_LIMIT}. The per-code "
            f"vocabulary report is additionally bounded by --max-resolved-codes."
        ),
    )
    parser.add_argument("--mappings-dir", default="mappings", help="Directory holding the mapping registry.")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_POSTGRES_BATCH_SIZE)
    parser.add_argument("--max-diagnosis-rows", type=int, default=DEFAULT_MAX_DIAGNOSIS_ROWS)
    parser.add_argument("--max-classification-rows", type=int, default=DEFAULT_MAX_CLASSIFICATION_ROWS)
    parser.add_argument("--max-case-rows", type=int, default=DEFAULT_MAX_CASE_ROWS)
    parser.add_argument(
        "--max-resolved-codes",
        type=int,
        default=DEFAULT_MAX_RESOLVED_CODES,
        help=(
            "Ceiling for the per-code vocabulary report; the run refuses before the first read when "
            "the sample carries more distinct codes (default: 200)."
        ),
    )
    parser.add_argument(
        "--report-json",
        default=None,
        help="Optional aggregate JSON report; the path must be inside the gitignored data/output.",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    report_path = None
    try:
        validate_person_limit(args.person_limit)
        if args.report_json is not None:
            report_path = Path(args.report_json)
            root = REPORT_DIRECTORY.resolve()
            resolved = report_path.resolve()
            if root not in resolved.parents and resolved.parent != root:
                raise ValueError("report file must live inside data/output")
    except ValueError as exc:
        parser.error(str(exc))

    try:
        settings = load_settings()
        with database_engine(settings) as engine:
            report = run_condition_occurrence_readiness(
                engine,
                source_schema=settings.source_schema,
                target_schema=settings.target_schema,
                person_limit=args.person_limit,
                scope=args.scope,
                mappings_dir=args.mappings_dir,
                batch_size=args.batch_size,
                max_diagnosis_rows=args.max_diagnosis_rows,
                max_classification_rows=args.max_classification_rows,
                max_case_rows=args.max_case_rows,
                max_resolved_codes=args.max_resolved_codes,
            )
        for line in format_condition_report_lines(report):
            LOGGER.info(line)
        LOGGER.info(
            "CONDITION_OCCURRENCE readiness conclusion: no concept applied, no target written, "
            "%d open decisions (CD-D1 ... CD-D12) stay with a named reviewer",
            len(report["approval_gate"]["decisions_open"]),
        )
        if report_path is not None:
            written = write_report_file(report, report_path)
            LOGGER.info("CONDITION_OCCURRENCE readiness report written to %s", written)
        return 0
    except ValueError as exc:
        LOGGER.error("CONDITION_OCCURRENCE readiness failed: %s", exc)
        return 1
    except (OSError, SQLAlchemyError) as exc:
        LOGGER.error("CONDITION_OCCURRENCE readiness failed (%s)", type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
