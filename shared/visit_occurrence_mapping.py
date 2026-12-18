"""Central VISIT concept metadata and non-invasive mapping comparison."""

from collections import Counter
from collections.abc import Mapping
from datetime import date
import json
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine

from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import MappingStatus
from shared.vocabulary.orbis_catalog import (
    CatalogFieldBinding,
    OrbisCatalogResolver,
)


DEFAULT_VISIT_MAPPING_PATH = (
    Path(__file__).resolve().parents[1]
    / "mappings"
    / "visit_occurrence_mapping.json"
)
INPATIENT_STATUS_CODE = "11"
OUTPATIENT_STATUS_CODE = "1"


def load_visit_mapping_config(path: str | Path = DEFAULT_VISIT_MAPPING_PATH) -> dict[str, Any]:
    """Load VISIT metadata and validate its local mapping records."""
    with Path(path).open(encoding="utf-8") as config_file:
        config = json.load(config_file)
    if not isinstance(config, dict):
        raise ValueError("VISIT mapping configuration must be an object")
    required = ("source_field", "source_catalog_id", "catalog_binding", "target_concepts", "mappings")
    if any(key not in config for key in required):
        raise ValueError("VISIT mapping configuration is missing required fields")
    if not isinstance(config["target_concepts"], list) or not isinstance(config["mappings"], list):
        raise ValueError("VISIT target_concepts and mappings must be arrays")
    registry = LocalMappingRegistry.from_records(config["mappings"])
    target_ids = {target.get("concept_id") for target in config["target_concepts"]}
    if any(mapping.target_concept_id not in target_ids for mapping in registry.mappings):
        raise ValueError("VISIT mappings must target a configured concept")
    return config


def create_visit_catalog_resolver(
    engine: Engine,
    *,
    config: Mapping[str, Any] | None = None,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
) -> OrbisCatalogResolver:
    """Create the shared resolver with the configured, possibly pending binding."""
    visit_config = dict(config) if config is not None else load_visit_mapping_config()
    raw_binding = visit_config["catalog_binding"]
    binding = CatalogFieldBinding(
        source_field=str(visit_config["source_field"]),
        catalog_id=int(visit_config["source_catalog_id"]),
        input_code_field=raw_binding.get("input_code_field"),
        mapping_code_field=raw_binding.get("mapping_code_field"),
        target_domain="Visit",
        binding_status=str(raw_binding.get("status", "pending")),
        binding_provenance=raw_binding.get("provenance"),
    )
    return OrbisCatalogResolver(
        engine,
        LocalMappingRegistry.from_records(visit_config["mappings"]),
        (binding,),
        source_schema=source_schema,
        target_schema=target_schema,
    )


def validate_visit_target_concepts(
    config: Mapping[str, Any],
    lookup: ConceptLookup,
    *,
    as_of_date: date | None = None,
) -> tuple[dict[str, Any], ...]:
    """Validate configured target IDs against installed concepts and versions."""
    as_of = as_of_date or date.today()
    results: list[dict[str, Any]] = []
    for expected in config["target_concepts"]:
        concept_id = int(expected["concept_id"])
        concept = lookup.lookup_by_id(concept_id)
        issues: list[str] = []
        installed_version = None
        if concept is None:
            issues.append("concept_not_found")
        else:
            installed_version = lookup.repository.get_vocabulary_version(concept.vocabulary_id)
            if concept.concept_name.casefold() != str(expected["concept_name"]).casefold():
                issues.append("concept_name_mismatch")
            if concept.vocabulary_id != expected["vocabulary_id"]:
                issues.append("vocabulary_id_mismatch")
            if concept.domain_id != expected["domain_id"]:
                issues.append("domain_mismatch")
            if concept.standard_concept != expected["standard_concept"]:
                issues.append("standard_status_mismatch")
            if concept.invalid_reason is not None:
                issues.append("invalid_reason_present")
            if (
                concept.valid_start_date is None
                or concept.valid_end_date is None
                or not concept.valid_start_date <= as_of <= concept.valid_end_date
            ):
                issues.append("outside_validity_dates")
            expected_version = str(expected["vocabulary_version"])
            if installed_version is None or installed_version != expected_version:
                issues.append("vocabulary_version_mismatch")
        results.append(
            {
                "concept_id": concept_id,
                "status": "valid" if not issues else "invalid_or_unverified",
                "installed_vocabulary_version": installed_version,
                "issues": tuple(issues),
            }
        )
    return tuple(results)


def compare_visit_mapping_shadow(
    candidates: pd.DataFrame,
    resolver: OrbisCatalogResolver,
    *,
    source_field: str = "ORBIS.fall_status.fallstatus",
    language: str = "de",
) -> dict[str, Any]:
    """Compare current concepts to resolver results using aggregate counts only.

    ``status_counts`` reports the shared-engine ``MappingStatus`` buckets for every resolver
    attempt; rows without a usable source status code are counted in ``unresolved`` with a reason
    and are not resolver attempts, so ``sum(status_counts.values())`` can be lower than
    ``records``.
    """
    required = {"visit_concept_id", "_status_ids"}
    missing = sorted(required - set(candidates.columns))
    if missing:
        raise ValueError("VISIT shadow input is missing columns: " + ", ".join(missing))

    matching = differing = unresolved = 0
    unresolved_reasons: Counter[str] = Counter()
    status_counts = {status.value: 0 for status in MappingStatus}
    for record in candidates.loc[:, ["visit_concept_id", "_status_ids"]].to_dict(orient="records"):
        status_ids = tuple(record["_status_ids"] or ())
        normalized_statuses = {str(code) for code in status_ids}
        if INPATIENT_STATUS_CODE in normalized_statuses:
            source_code = INPATIENT_STATUS_CODE
        elif OUTPATIENT_STATUS_CODE in normalized_statuses:
            source_code = OUTPATIENT_STATUS_CODE
        elif status_ids:
            source_code = None
            unresolved_reasons["unknown_status"] += 1
        else:
            source_code = None
            unresolved_reasons["missing_status"] += 1

        if source_code is None:
            unresolved += 1
            continue

        resolution = resolver.resolve(source_field, source_code, language=language)
        status_counts[resolution.status.value] += 1
        if resolution.status is not MappingStatus.MAPPED or resolution.concept_id is None:
            unresolved += 1
            reason = resolution.issues[0] if resolution.issues else resolution.status.value
            unresolved_reasons[reason] += 1
            continue

        existing = record["visit_concept_id"]
        if pd.isna(existing):
            differing += 1
        elif int(existing) == resolution.concept_id:
            matching += 1
        else:
            differing += 1

    return {
        "records": len(candidates),
        "matching": matching,
        "differing": differing,
        "unresolved": unresolved,
        "status_counts": status_counts,
        "unresolved_reasons": dict(sorted(unresolved_reasons.items())),
    }
