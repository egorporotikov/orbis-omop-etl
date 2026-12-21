"""Read-only ORBIS catalog and local-mapping resolution for VISIT_DETAIL.

This module reuses the shared vocabulary engine (``OrbisCatalogResolver``,
``OrbisCatalogRepository``, ``LocalMappingRegistry``, ``ConceptLookup``,
``VocabularyRepository``) and adds no second mapping engine. Shadow resolution only reports: the
transformation is untouched. Approved resolution is a converter, not a bypass - it reads approved
mappings from ``LocalMappingRegistry`` only and turns them into an ``ApprovedVisitDetailConcepts``
record, so that record stays the single source of loadable concepts and stays closed whenever the
registry has nothing approved.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
import json
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine

from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import MappingStatus
from shared.vocabulary.vocabulary_repository import VocabularyRepository
from shared.vocabulary.orbis_catalog import (
    CatalogFieldBinding,
    KNOWN_ORBIS_CATALOGS,
    OrbisCatalogResolver,
)
from shared.vocabulary.visit_detail_contract import (
    DETAIL_CONCEPT_TARGET_FIELD,
    MOVEMENTTYPE_SOURCE_FIELD,
    REQUIRED_ROLES,
    STAYTYPEID_SOURCE_FIELD,
    TYPE_CONCEPT_SOURCE_SYSTEM,
    is_unverified_version,
    normalize_visit_detail_mapping_config,
)
from validation.visit_detail_validation import ApprovedVisitDetailConcepts

DEFAULT_VISIT_DETAIL_MAPPING_PATH = (
    Path(__file__).resolve().parents[1] / "mappings" / "visit_detail_mapping.json"
)
MAPPING_MODE_SHADOW = "shadow"
MAPPING_MODE_APPROVED = "approved"
MAPPING_MODES = (MAPPING_MODE_SHADOW, MAPPING_MODE_APPROVED)
_SHADOW_REQUIRED_COLUMNS = (
    "_movementtype_integer",
    "_staytypeid_integer",
    "visit_detail_concept_id",
    "visit_detail_type_concept_id",
)
_STATUS_ORDER = (
    MappingStatus.MAPPED,
    MappingStatus.UNMAPPED,
    MappingStatus.AMBIGUOUS,
    MappingStatus.INVALID,
    MappingStatus.PENDING_REVIEW,
)


def load_visit_detail_mapping_config(
    path: str | Path = DEFAULT_VISIT_DETAIL_MAPPING_PATH,
) -> dict[str, Any]:
    """Load and strictly validate the VISIT_DETAIL mapping configuration."""
    with Path(path).open(encoding="utf-8") as config_file:
        config = json.load(config_file)
    return normalize_visit_detail_mapping_config(config)


def create_visit_detail_catalog_resolver(
    engine: Engine,
    *,
    config: Mapping[str, Any] | None = None,
    source_schema: str = "orbis",
    target_schema: str = "dev_omop",
) -> OrbisCatalogResolver:
    """Build the shared resolver with only the configured, possibly pending bindings.

    A source field without a candidate catalog deliberately receives no binding, so the shared
    resolver reports it as pending instead of guessing a catalog.
    """
    detail_config = (
        dict(config) if config is not None else load_visit_detail_mapping_config()
    )
    bindings: list[CatalogFieldBinding] = []
    for field in detail_config["source_fields"]:
        catalog_id = field.get("candidate_catalog_id")
        if catalog_id is None:
            continue
        binding = field["catalog_binding"]
        bindings.append(
            CatalogFieldBinding(
                source_field=str(field["source_field"]),
                catalog_id=int(catalog_id),
                input_code_field=binding.get("input_code_field"),
                mapping_code_field=binding.get("mapping_code_field"),
                target_domain=binding.get("target_domain"),
                binding_status=str(binding.get("status", "pending")),
                binding_provenance=binding.get("provenance"),
            )
        )
    return OrbisCatalogResolver(
        engine,
        detail_config["mapping_registry"],
        tuple(bindings),
        source_schema=source_schema,
        target_schema=target_schema,
    )


def summarize_visit_detail_mapping_shadow(
    candidates: pd.DataFrame,
    resolver: OrbisCatalogResolver,
    *,
    config: Mapping[str, Any],
    language: str = "de",
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Resolve source terminology for a batch and report aggregate statuses only.

    Nothing is written back: the returned report describes what the shared engine would resolve,
    while the transformed concept ids stay untouched and the approval gate stays closed.
    """
    missing = sorted(set(_SHADOW_REQUIRED_COLUMNS) - set(candidates.columns))
    if missing:
        raise ValueError("VISIT_DETAIL shadow input is missing columns: " + ", ".join(missing))

    field_by_column = {
        MOVEMENTTYPE_SOURCE_FIELD: "_movementtype_integer",
        STAYTYPEID_SOURCE_FIELD: "_staytypeid_integer",
    }
    records = candidates.to_dict(orient="records")
    requests = [
        (source_field, record[column], language)
        for record in records
        for source_field, column in field_by_column.items()
    ]
    resolutions = resolver.resolve_many(requests, as_of_date=as_of_date)
    resolution_by_key = {
        (resolution.source_field, resolution.source_code): resolution
        for resolution in resolutions
    }

    status_counts = {
        source_field: {status.value: 0 for status in _STATUS_ORDER}
        for source_field in field_by_column
    }
    missing_source_code: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    current_concepts = Counter()
    would_differ = 0

    for record in records:
        current_detail = record["visit_detail_concept_id"]
        current_type = record["visit_detail_type_concept_id"]
        current_concepts[
            "detail_"
            + ("null" if pd.isna(current_detail) else "populated")
            + "_type_"
            + ("null" if pd.isna(current_type) else "populated")
        ] += 1

        for source_field, column in field_by_column.items():
            value = record[column]
            if value is None or pd.isna(value):
                missing_source_code[source_field] += 1
                continue
            resolution = resolution_by_key.get((source_field, str(value)))
            if resolution is None:
                missing_source_code[source_field] += 1
                continue
            status_counts[source_field][resolution.status.value] += 1
            for issue in resolution.issues:
                reasons[f"{source_field}:{issue}"] += 1
            if (
                source_field == MOVEMENTTYPE_SOURCE_FIELD
                and resolution.concept_id is not None
                and (pd.isna(current_detail) or int(current_detail) != resolution.concept_id)
            ):
                would_differ += 1

    pending_candidates = _pending_candidate_summary(config, records, field_by_column)
    return {
        "records": len(records),
        "language": language,
        "applied_to_transformation": False,
        "approval_gate_bypassed": False,
        "status_counts": status_counts,
        "missing_source_code_counts": dict(sorted(missing_source_code.items())),
        "reasons": dict(sorted(reasons.items())),
        "current_concept_state": dict(sorted(current_concepts.items())),
        "mapped_target_differs_from_current": would_differ,
        "pending_target_candidates": pending_candidates,
        "adapter": describe_adapter_blockers(config),
    }


def _pending_candidate_summary(
    config: Mapping[str, Any],
    records: list[dict[str, Any]],
    field_by_column: Mapping[str, str],
) -> dict[str, Any]:
    """Count source codes that are documented but deliberately have no target concept."""
    documented = {
        (str(entry["source_field"]), str(entry["source_code"]))
        for entry in config["pending_target_candidates"]
    }
    observed: Counter[str] = Counter()
    for record in records:
        for source_field, column in field_by_column.items():
            value = record[column]
            if value is None or pd.isna(value):
                continue
            if (source_field, str(value)) in documented:
                observed[source_field] += 1
    return {
        "configured_entries": len(config["pending_target_candidates"]),
        "observed_rows_by_source_field": dict(sorted(observed.items())),
        "target_concept_id_configured": False,
    }


def describe_adapter_blockers(config: Mapping[str, Any]) -> dict[str, Any]:
    """Report, without approving anything, why no approval can be built yet."""
    roles = config["concept_roles"]
    registry: LocalMappingRegistry = config["mapping_registry"]
    blockers: list[str] = []
    for role_name, role in roles.items():
        resolution = registry.resolve(role["source_system"], role["source_code"])
        if not resolution.candidates:
            blockers.append(f"{role_name}:local_mapping_missing")
        elif len(resolution.candidates) > 1:
            blockers.append(f"{role_name}:local_mapping_ambiguous")
        else:
            mapping = resolution.candidates[0]
            if mapping.approval_status != "approved":
                blockers.append(f"{role_name}:mapping_not_approved")
            if not mapping.reviewed_by or not mapping.reviewed_at:
                blockers.append(f"{role_name}:reviewer_identity_missing")
            if is_unverified_version(mapping.vocabulary_version):
                blockers.append(f"{role_name}:vocabulary_version_unverified")
        binding = config["binding_by_source_field"].get(role.get("required_source_field"))
        if role.get("required_source_field") is not None and (
            binding is None or binding.binding_status != "verified"
        ):
            blockers.append(f"{role_name}:catalog_binding_not_verified")
    return {
        "activatable": not blockers,
        "blockers": sorted(set(blockers)),
    }


def build_approved_visit_detail_concepts(
    config: Mapping[str, Any],
    concept_lookup: Any,
    *,
    reviewer: str,
    reviewed_at: str,
    provenance: str,
    as_of_date: date | None = None,
) -> ApprovedVisitDetailConcepts:
    """Convert a fully approved, vocabulary-validated configuration into an approval record.

    The adapter is intentionally strict: it raises unless an explicit reviewer, an ISO review
    date, a provenance reference, a verified catalog binding, approved local mappings with a
    pinned vocabulary version, and standard concepts in the expected domains all hold. Nothing
    is ever inferred, and no approval is implied by calling it.
    """
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("the approval adapter requires an explicit reviewer identity")
    if not isinstance(provenance, str) or not provenance.strip():
        raise ValueError("the approval adapter requires an explicit provenance reference")
    try:
        as_of = as_of_date or date.fromisoformat(reviewed_at)
    except ValueError as exc:
        raise ValueError("the approval adapter requires an ISO review date") from exc

    blockers = describe_adapter_blockers(config)["blockers"]
    if blockers:
        raise ValueError(
            "VISIT_DETAIL approval adapter is not activatable: " + ", ".join(blockers)
        )

    registry: LocalMappingRegistry = config["mapping_registry"]
    concepts: dict[str, int] = {}
    for role_name, role in config["concept_roles"].items():
        resolution = registry.resolve(role["source_system"], role["source_code"])
        mapping = resolution.candidates[0]
        if mapping.target_concept_id is None:
            raise ValueError(f"{role_name}: target concept is not configured")
        concept = concept_lookup.lookup_by_id(mapping.target_concept_id)
        if concept is None:
            raise ValueError(f"{role_name}: target concept is missing from the vocabulary")
        if concept.domain_id != role["required_domain"]:
            raise ValueError(f"{role_name}: target concept has the wrong domain")
        if concept.standard_concept != "S":
            raise ValueError(f"{role_name}: target concept is not a standard concept")
        if concept.invalid_reason is not None:
            raise ValueError(f"{role_name}: target concept is invalid")
        if not (
            concept.valid_start_date is not None
            and concept.valid_end_date is not None
            and concept.valid_start_date <= as_of <= concept.valid_end_date
        ):
            raise ValueError(f"{role_name}: target concept is outside its validity dates")
        installed_version = concept_lookup.repository.get_vocabulary_version(
            concept.vocabulary_id
        )
        if installed_version is None or installed_version != mapping.vocabulary_version:
            raise ValueError(f"{role_name}: installed vocabulary version does not match")
        concepts[role_name] = int(mapping.target_concept_id)

    return ApprovedVisitDetailConcepts(
        visit_detail_concept_id=concepts["visit_detail_concept_id"],
        visit_detail_type_concept_id=concepts["visit_detail_type_concept_id"],
        approved_by=reviewer.strip(),
        approved_at=as_of.isoformat(),
        provenance=provenance.strip(),
    )


def resolve_mapping_mode(mode: str | None) -> str:
    """Return the validated mapping mode, defaulting to the non-applying shadow mode."""
    if mode is None:
        return MAPPING_MODE_SHADOW
    if not isinstance(mode, str) or mode.strip().casefold() not in MAPPING_MODES:
        raise ValueError("mapping mode must be shadow or approved")
    return mode.strip().casefold()


def _review_date(value: str) -> str:
    """Reduce a registry ISO timestamp to the ISO date an approval record requires."""
    try:
        return datetime.fromisoformat(value.strip()).date().isoformat()
    except ValueError:
        return date.fromisoformat(value.strip()).isoformat()


def registry_approval_metadata(config: Mapping[str, Any]) -> dict[str, Any]:
    """Read reviewer, review date and provenance from the registry records only.

    The registry is the single source of truth for approved VISIT_DETAIL mappings, so nothing here
    accepts a reviewer, a date or a provenance from anywhere else and nothing is defaulted. Both
    concept roles must carry the same complete approval, because one reviewer signs the pair.
    """
    registry: LocalMappingRegistry = config["mapping_registry"]
    roles: dict[str, dict[str, Any]] = {}
    for role_name in REQUIRED_ROLES:
        role = config["concept_roles"][role_name]
        resolution = registry.resolve(role["source_system"], role["source_code"])
        if not resolution.candidates:
            raise ValueError(f"{role_name}: approved mapping is missing from the registry")
        if len(resolution.candidates) > 1:
            raise ValueError(f"{role_name}: approved mapping is ambiguous in the registry")
        mapping = resolution.candidates[0]
        if mapping.approval_status != "approved":
            raise ValueError(
                f"{role_name}: registry mapping has status "
                f"{mapping.approval_status}; pending mappings are never resolved"
            )
        missing = [
            key
            for key, value in (
                ("reviewed_by", mapping.reviewed_by),
                ("reviewed_at", mapping.reviewed_at),
                ("provenance", mapping.provenance),
            )
            if not (isinstance(value, str) and value.strip())
        ]
        if missing:
            raise ValueError(
                f"{role_name}: approved mapping is missing " + ", ".join(missing)
            )
        if mapping.target_concept_id is None:
            raise ValueError(f"{role_name}: approved mapping carries no target concept")
        roles[role_name] = {
            "reviewer": mapping.reviewed_by.strip(),
            "reviewed_at": _review_date(mapping.reviewed_at),
            "provenance": mapping.provenance.strip(),
            "target_concept_id": int(mapping.target_concept_id),
            "vocabulary_version": mapping.vocabulary_version,
        }
    if len({entry["reviewer"] for entry in roles.values()}) > 1:
        raise ValueError("VISIT_DETAIL concept roles are approved by different reviewers")
    if len({entry["reviewed_at"] for entry in roles.values()}) > 1:
        raise ValueError("VISIT_DETAIL concept roles are approved on different dates")
    return {
        "reviewer": roles[REQUIRED_ROLES[0]]["reviewer"],
        "reviewed_at": roles[REQUIRED_ROLES[0]]["reviewed_at"],
        "provenance": " | ".join(
            f"{role_name}: {roles[role_name]['provenance']}" for role_name in REQUIRED_ROLES
        ),
        "roles": roles,
    }


@dataclass(frozen=True)
class ResolvedVisitDetailMapping:
    """Approved concepts plus the registry evidence they were read from."""

    approvals: ApprovedVisitDetailConcepts
    target_schema: str
    roles: Mapping[str, Any]

    def as_report(self) -> dict[str, Any]:
        """Aggregate, identifier-free description of the resolved approval."""
        return {
            "mapping_mode": MAPPING_MODE_APPROVED,
            "resolved_from": "local_mapping_registry",
            "applied_to_transformation": True,
            "approval_gate_bypassed": False,
            "target_schema": self.target_schema,
            "visit_detail_concept_id": self.approvals.visit_detail_concept_id,
            "visit_detail_type_concept_id": self.approvals.visit_detail_type_concept_id,
            "approved_by": self.approvals.approved_by,
            "approved_at": self.approvals.approved_at,
            "vocabulary_versions": {
                role_name: self.roles[role_name]["vocabulary_version"]
                for role_name in sorted(self.roles)
            },
        }


def resolve_approved_visit_detail_concepts(
    engine: Engine | None,
    *,
    config: Mapping[str, Any] | None = None,
    target_schema: str = "dev_omop",
    concept_lookup: Any | None = None,
    as_of_date: date | None = None,
) -> ResolvedVisitDetailMapping:
    """Build the loadable concept pair from the registry and the installed vocabulary only.

    Read-only: configuration plus ``read_only_connection`` vocabulary reads, no writes. Every
    incomplete, ambiguous or unapproved state raises, so approved mode can never degrade into a
    hardcoded or inferred concept id.
    """
    detail_config = (
        dict(config) if config is not None else load_visit_detail_mapping_config()
    )
    adapter = describe_adapter_blockers(detail_config)
    if not adapter["activatable"]:
        raise ValueError(
            "VISIT_DETAIL approved mapping mode is blocked: "
            + ", ".join(adapter["blockers"])
            + "; pending mappings are never auto-approved"
        )
    metadata = registry_approval_metadata(detail_config)
    lookup = concept_lookup
    if lookup is None:
        if engine is None:
            raise ValueError("approved mapping mode requires an engine or a concept lookup")
        lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    approvals = build_approved_visit_detail_concepts(
        detail_config,
        lookup,
        reviewer=metadata["reviewer"],
        reviewed_at=metadata["reviewed_at"],
        provenance=metadata["provenance"],
        as_of_date=as_of_date,
    )
    return ResolvedVisitDetailMapping(
        approvals=approvals,
        target_schema=target_schema,
        roles=metadata["roles"],
    )


def mapping_overview(config: Mapping[str, Any]) -> dict[str, Any]:
    """Aggregate view of the configured fields, bindings and pending targets."""
    return {
        "version": config.get("version"),
        "pipeline": config.get("pipeline"),
        "source_fields": [
            {
                "source_field": field["source_field"],
                "target_field": field["target_field"],
                "candidate_catalog_id": field.get("candidate_catalog_id"),
                "catalog_name": KNOWN_ORBIS_CATALOGS.get(
                    int(field["candidate_catalog_id"])
                    if field.get("candidate_catalog_id") is not None
                    else -1
                ),
                "binding_status": field["catalog_binding"]["status"],
                "input_code_field": field["catalog_binding"].get("input_code_field"),
                "mapping_code_field": field["catalog_binding"].get("mapping_code_field"),
                "target_domain": field["catalog_binding"].get("target_domain"),
            }
            for field in config["source_fields"]
        ],
        "configured_mappings": len(config["mapping_registry"].mappings),
        "approved_mappings": sum(
            1
            for mapping in config["mapping_registry"].mappings
            if mapping.approval_status == "approved"
        ),
        "pending_target_candidates": len(config["pending_target_candidates"]),
        "target_concepts": [
            {
                "concept_id": int(target["concept_id"]),
                "vocabulary_version": target["vocabulary_version"],
            }
            for target in config["target_concepts"]
        ],
    }
