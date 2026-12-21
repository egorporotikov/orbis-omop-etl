"""Central VISIT concept metadata and non-invasive mapping comparison."""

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
from shared.vocabulary.orbis_catalog import (
    CatalogFieldBinding,
    OrbisCatalogResolver,
)
from shared.vocabulary.visit_detail_contract import is_unverified_version
from shared.vocabulary.vocabulary_repository import VocabularyRepository
from transform.visit_occurrence_transform import ApprovedVisitConceptRules


DEFAULT_VISIT_MAPPING_PATH = (
    Path(__file__).resolve().parents[1]
    / "mappings"
    / "visit_occurrence_mapping.json"
)
INPATIENT_STATUS_CODE = "11"
OUTPATIENT_STATUS_CODE = "1"
MAPPING_MODE_SHADOW = "shadow"
MAPPING_MODE_APPROVED = "approved"
MAPPING_MODES = (MAPPING_MODE_SHADOW, MAPPING_MODE_APPROVED)
VISIT_CONCEPT_ROLE = "visit_concept_id"
VISIT_TYPE_CONCEPT_ROLE = "visit_type_concept_id"
VISIT_CONCEPT_ROLES = (VISIT_CONCEPT_ROLE, VISIT_TYPE_CONCEPT_ROLE)
ROLE_MATCH_STATUS_CODES = "approved_status_codes"
ROLE_MATCH_SINGLE_CODE = "single_code"
VISIT_CONCEPT_DOMAIN = "Visit"
VISIT_TYPE_CONCEPT_DOMAIN = "Type Concept"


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
    reference_rules: ApprovedVisitConceptRules | None = None,
) -> dict[str, Any]:
    """Compare current concepts to resolver results using aggregate counts only.

    ``status_counts`` reports the shared-engine ``MappingStatus`` buckets for every resolver
    attempt; rows without a usable source status code are counted in ``unresolved`` with a reason
    and are not resolver attempts, so ``sum(status_counts.values())`` can be lower than
    ``records``.

    Without ``reference_rules`` the resolver result is compared against the candidate's own
    ``visit_concept_id`` (``comparison_baseline`` ``current_pipeline``). Approved registry rules may
    be passed as the comparison target only (``approved_registry_rules``); they are never written
    into the candidates.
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

        if reference_rules is None:
            existing = record["visit_concept_id"]
            reference = None if pd.isna(existing) else int(existing)
        else:
            reference = reference_rules.classify(status_ids)
        if reference is None or reference != resolution.concept_id:
            differing += 1
        else:
            matching += 1

    return {
        "records": len(candidates),
        "matching": matching,
        "differing": differing,
        "unresolved": unresolved,
        "comparison_baseline": (
            "approved_registry_rules" if reference_rules is not None else "current_pipeline"
        ),
        "status_counts": status_counts,
        "unresolved_reasons": dict(sorted(unresolved_reasons.items())),
    }


def _visit_roles(config: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the reviewed concept roles, rejecting any shape the adapter cannot honour."""
    roles = config.get("concept_roles")
    if not isinstance(roles, dict) or set(roles) != set(VISIT_CONCEPT_ROLES):
        raise ValueError(
            "VISIT mapping configuration must define exactly these concept roles: "
            + ", ".join(VISIT_CONCEPT_ROLES)
        )
    status_role = roles[VISIT_CONCEPT_ROLE]
    type_role = roles[VISIT_TYPE_CONCEPT_ROLE]
    if not isinstance(status_role, dict) or status_role.get("match") != ROLE_MATCH_STATUS_CODES:
        raise ValueError(f"{VISIT_CONCEPT_ROLE} must match reviewed status codes")
    if status_role.get("source_system") != config.get("source_field"):
        raise ValueError(f"{VISIT_CONCEPT_ROLE} source_system must be the configured source field")
    if "source_code" in status_role:
        raise ValueError(f"{VISIT_CONCEPT_ROLE} takes its codes from the source rows, not the config")
    precedence = status_role.get("precedence")
    if (
        not isinstance(precedence, list)
        or not precedence
        or any(not isinstance(code, str) or not code.strip().isdigit() for code in precedence)
        or len({str(code).strip() for code in precedence}) != len(precedence)
    ):
        raise ValueError(
            f"{VISIT_CONCEPT_ROLE} requires a reviewed, non-repeating status precedence"
        )
    if (
        status_role.get("required_domain") != VISIT_CONCEPT_DOMAIN
        or status_role.get("requires_standard") is not True
    ):
        raise ValueError(f"{VISIT_CONCEPT_ROLE} must require a standard concept in domain Visit")
    if not isinstance(type_role, dict) or type_role.get("match") != ROLE_MATCH_SINGLE_CODE:
        raise ValueError(f"{VISIT_TYPE_CONCEPT_ROLE} must match a single reviewed source code")
    for key in ("source_system", "source_code"):
        value = type_role.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{VISIT_TYPE_CONCEPT_ROLE} requires a {key}")
    if type_role["source_system"] == config.get("source_field"):
        raise ValueError(
            f"{VISIT_TYPE_CONCEPT_ROLE} must not reuse the status source system: a provenance "
            "type concept is not a clinical classification"
        )
    if (
        type_role.get("required_domain") != VISIT_TYPE_CONCEPT_DOMAIN
        or type_role.get("requires_standard") is not True
    ):
        raise ValueError(
            f"{VISIT_TYPE_CONCEPT_ROLE} must require a standard concept in domain Type Concept"
        )
    return {VISIT_CONCEPT_ROLE: status_role, VISIT_TYPE_CONCEPT_ROLE: type_role}


def _status_code_records(
    registry: LocalMappingRegistry, source_system: str
) -> dict[str, list[Any]]:
    grouped: dict[str, list[Any]] = {}
    for mapping in registry.mappings:
        if mapping.source_system == source_system:
            grouped.setdefault(mapping.source_code, []).append(mapping)
    return grouped


def _record_blockers(label: str, mapping: Any) -> list[str]:
    """The four conditions a registry record must satisfy before it may drive a transformation."""
    blockers: list[str] = []
    if mapping.approval_status != "approved":
        blockers.append(f"{label}:mapping_not_approved")
    if not mapping.reviewed_by or not mapping.reviewed_at:
        blockers.append(f"{label}:reviewer_identity_missing")
    if is_unverified_version(mapping.vocabulary_version):
        blockers.append(f"{label}:vocabulary_version_unverified")
    if mapping.target_concept_id is None:
        blockers.append(f"{label}:target_concept_missing")
    return blockers


def describe_visit_adapter_blockers(config: Mapping[str, Any]) -> dict[str, Any]:
    """Report, without approving anything, why no VISIT concept rules can be built yet."""
    roles = _visit_roles(config)
    registry = LocalMappingRegistry.from_records(config["mappings"])
    blockers: list[str] = []

    status_role = roles[VISIT_CONCEPT_ROLE]
    grouped = _status_code_records(registry, status_role["source_system"])
    if not grouped:
        blockers.append(f"{VISIT_CONCEPT_ROLE}:local_mapping_missing")
    for code in (str(entry).strip() for entry in status_role["precedence"]):
        label = f"{VISIT_CONCEPT_ROLE}[{code}]"
        candidates = grouped.get(code, [])
        if not candidates:
            blockers.append(f"{label}:local_mapping_missing")
        elif len(candidates) > 1:
            blockers.append(f"{label}:ambiguous_mapping")
        else:
            blockers.extend(_record_blockers(label, candidates[0]))
    binding = config.get("catalog_binding")
    if not isinstance(binding, dict) or str(binding.get("status", "pending")) != "verified":
        blockers.append(f"{VISIT_CONCEPT_ROLE}:catalog_binding_not_verified")

    type_role = roles[VISIT_TYPE_CONCEPT_ROLE]
    resolution = registry.resolve(type_role["source_system"], type_role["source_code"])
    if not resolution.candidates:
        blockers.append(f"{VISIT_TYPE_CONCEPT_ROLE}:local_mapping_missing")
    elif len(resolution.candidates) > 1:
        blockers.append(f"{VISIT_TYPE_CONCEPT_ROLE}:local_mapping_ambiguous")
    else:
        blockers.extend(_record_blockers(VISIT_TYPE_CONCEPT_ROLE, resolution.candidates[0]))

    return {"activatable": not blockers, "blockers": sorted(set(blockers))}


def _review_date(value: str) -> str:
    """Reduce a registry ISO timestamp to the ISO date an approval record requires."""
    try:
        return datetime.fromisoformat(value.strip()).date().isoformat()
    except ValueError:
        return date.fromisoformat(value.strip()).isoformat()


def _registry_record(label: str, candidates: tuple[Any, ...] | list[Any]) -> Any:
    """Return the single approved registry record a role needs, or raise without guessing."""
    if not candidates:
        raise ValueError(f"{label}: approved mapping is missing from the registry")
    if len(candidates) > 1:
        raise ValueError(f"{label}: approved mapping is ambiguous in the registry")
    mapping = candidates[0]
    if mapping.approval_status != "approved":
        raise ValueError(
            f"{label}: registry mapping has status {mapping.approval_status}; "
            "pending mappings are never resolved"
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
        raise ValueError(f"{label}: approved mapping is missing " + ", ".join(missing))
    if mapping.target_concept_id is None:
        raise ValueError(f"{label}: approved mapping carries no target concept")
    return mapping


def _approved_records(
    config: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve every concept role to its registry record, keyed by its reporting label."""
    roles = _visit_roles(config)
    registry = LocalMappingRegistry.from_records(config["mappings"])
    status_role = roles[VISIT_CONCEPT_ROLE]
    precedence = [str(entry).strip() for entry in status_role["precedence"]]
    grouped = _status_code_records(registry, status_role["source_system"])
    records: dict[str, Any] = {}
    for code in precedence:
        label = f"{VISIT_CONCEPT_ROLE}[{code}]"
        records[label] = _registry_record(label, grouped.get(code, []))
    type_role = roles[VISIT_TYPE_CONCEPT_ROLE]
    resolution = registry.resolve(type_role["source_system"], type_role["source_code"])
    records[VISIT_TYPE_CONCEPT_ROLE] = _registry_record(
        VISIT_TYPE_CONCEPT_ROLE, resolution.candidates
    )
    return records, {"precedence": precedence, "roles": roles}


def registry_visit_approval_metadata(config: Mapping[str, Any]) -> dict[str, Any]:
    """Read reviewer, review date and provenance from the registry records only.

    One reviewer signs the whole VISIT concept set, so every record must carry the same reviewer
    and the same review date; nothing here accepts or defaults an identity from anywhere else.
    """
    records, shape = _approved_records(config)
    reviewers = {mapping.reviewed_by.strip() for mapping in records.values()}
    reviewed_dates = {_review_date(mapping.reviewed_at) for mapping in records.values()}
    if len(reviewers) > 1:
        raise ValueError("VISIT concept records are approved by different reviewers")
    if len(reviewed_dates) > 1:
        raise ValueError("VISIT concept records are approved on different dates")
    return {
        "reviewer": reviewers.pop(),
        "reviewed_at": reviewed_dates.pop(),
        "provenance": " | ".join(
            f"{label}: {records[label].provenance.strip()}" for label in records
        ),
        "precedence": shape["precedence"],
        "roles": {
            label: {
                "source_system": mapping.source_system,
                "source_code": mapping.source_code,
                "target_concept_id": int(mapping.target_concept_id),
                "vocabulary_version": mapping.vocabulary_version,
                "reviewed_by": mapping.reviewed_by.strip(),
                "reviewed_at": _review_date(mapping.reviewed_at),
            }
            for label, mapping in records.items()
        },
    }

def build_approved_visit_concept_rules(
    config: Mapping[str, Any],
    concept_lookup: Any | None,
    *,
    as_of_date: date | None = None,
    allow_unverified_vocabulary: bool = False,
) -> ApprovedVisitConceptRules:
    """Convert approved, registry-held VISIT mappings into transformer rules.

    The adapter is intentionally strict: it raises unless an explicit reviewer, an ISO review date,
    a verified catalog binding, approved registry records with a pinned vocabulary version, and
    standard concepts in the expected domains all hold. ``concept_lookup=None`` is only accepted
    with an explicit ``allow_unverified_vocabulary`` and marks the result as unverified.
    """
    blockers = describe_visit_adapter_blockers(config)["blockers"]
    if blockers:
        raise ValueError(
            "VISIT approval adapter is not activatable: " + ", ".join(blockers)
            + "; pending mappings are never auto-approved"
        )
    if concept_lookup is None and not allow_unverified_vocabulary:
        raise ValueError(
            "VISIT approved mappings require a concept lookup to verify the installed vocabulary"
        )
    metadata = registry_visit_approval_metadata(config)
    try:
        as_of = as_of_date or date.fromisoformat(metadata["reviewed_at"])
    except ValueError as exc:
        raise ValueError("VISIT approval adapter requires an ISO review date") from exc

    records, shape = _approved_records(config)
    precedence = shape["precedence"]
    status_domain = shape["roles"][VISIT_CONCEPT_ROLE]["required_domain"]
    type_domain = shape["roles"][VISIT_TYPE_CONCEPT_ROLE]["required_domain"]
    type_record = records[VISIT_TYPE_CONCEPT_ROLE]
    if concept_lookup is not None:
        _verify_visit_concept(
            VISIT_TYPE_CONCEPT_ROLE,
            int(type_record.target_concept_id),
            type_domain,
            type_record.vocabulary_version,
            concept_lookup,
            as_of,
        )
    concepts: dict[int, int] = {}
    for code in precedence:
        label = f"{VISIT_CONCEPT_ROLE}[{code}]"
        record = records[label]
        if concept_lookup is not None:
            _verify_visit_concept(
                label,
                int(record.target_concept_id),
                status_domain,
                record.vocabulary_version,
                concept_lookup,
                as_of,
            )
        concepts[int(code)] = int(record.target_concept_id)
    type_concept_id = int(type_record.target_concept_id)

    return ApprovedVisitConceptRules(
        visit_concept_by_status_code=concepts,
        visit_type_concept_id=type_concept_id,
        classification_precedence=tuple(int(code) for code in precedence),
        approved_by=metadata["reviewer"],
        approved_at=date.fromisoformat(metadata["reviewed_at"]),
        provenance=metadata["provenance"],
        vocabulary_verified=concept_lookup is not None,
    )


def _verify_visit_concept(
    label: str,
    concept_id: int,
    required_domain: str,
    expected_version: str,
    concept_lookup: Any,
    as_of: date,
) -> None:
    concept = concept_lookup.lookup_by_id(concept_id)
    if concept is None:
        raise ValueError(f"{label}: target concept is missing from the vocabulary")
    if concept.domain_id != required_domain:
        raise ValueError(f"{label}: target concept has the wrong domain")
    if concept.standard_concept != "S":
        raise ValueError(f"{label}: target concept is not a standard concept")
    if concept.invalid_reason is not None:
        raise ValueError(f"{label}: target concept is invalid")
    if not (
        concept.valid_start_date is not None
        and concept.valid_end_date is not None
        and concept.valid_start_date <= as_of <= concept.valid_end_date
    ):
        raise ValueError(f"{label}: target concept is outside its validity dates")
    installed_version = concept_lookup.repository.get_vocabulary_version(concept.vocabulary_id)
    if installed_version is None or installed_version != expected_version:
        raise ValueError(f"{label}: installed vocabulary version does not match")


@dataclass(frozen=True)
class ResolvedVisitConceptMapping:
    """Approved VISIT concept rules plus the registry evidence they were read from."""

    rules: ApprovedVisitConceptRules
    target_schema: str
    roles: Mapping[str, Any]
    precedence: tuple[str, ...]

    def as_report(self) -> dict[str, Any]:
        """Aggregate, identifier-free description of the resolved approval."""
        return {
            "mapping_mode": MAPPING_MODE_APPROVED,
            "resolved_from": "local_mapping_registry",
            "applied_to_transformation": True,
            "approval_gate_bypassed": False,
            "target_schema": self.target_schema,
            "visit_concept_id_by_status_code": {
                str(code): concept_id
                for code, concept_id in sorted(
                    self.rules.visit_concept_by_status_code.items()
                )
            },
            "classification_precedence": list(self.precedence),
            "visit_type_concept_id": self.rules.visit_type_concept_id,
            "approved_by": self.rules.approved_by,
            "approved_at": self.rules.approved_at.isoformat(),
            "vocabulary_verified": self.rules.vocabulary_verified,
            "vocabulary_versions": {
                label: self.roles[label]["vocabulary_version"] for label in sorted(self.roles)
            },
        }


def resolve_approved_visit_concept_rules(
    engine: Engine | None,
    *,
    config: Mapping[str, Any] | None = None,
    target_schema: str = "dev_omop",
    concept_lookup: Any | None = None,
    as_of_date: date | None = None,
    allow_unverified_vocabulary: bool = False,
) -> ResolvedVisitConceptMapping:
    """Build loadable VISIT concept rules from the registry and the installed vocabulary only.

    Read-only: configuration plus ``read_only_connection`` vocabulary reads, no writes. Every
    incomplete, ambiguous or unapproved state raises, so approved mode can never degrade into a
    hardcoded or inferred concept id.
    """
    visit_config = dict(config) if config is not None else load_visit_mapping_config()
    lookup = concept_lookup
    if lookup is None and not allow_unverified_vocabulary:
        if engine is None:
            raise ValueError("approved mapping mode requires an engine or a concept lookup")
        lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    rules = build_approved_visit_concept_rules(
        visit_config,
        lookup,
        as_of_date=as_of_date,
        allow_unverified_vocabulary=allow_unverified_vocabulary,
    )
    metadata = registry_visit_approval_metadata(visit_config)
    return ResolvedVisitConceptMapping(
        rules=rules,
        target_schema=target_schema,
        roles=metadata["roles"],
        precedence=tuple(metadata["precedence"]),
    )


def resolve_visit_mapping_mode(mode: str | None) -> str:
    """Return the validated VISIT mapping mode, defaulting to the approved pipeline mode."""
    if mode is None:
        return MAPPING_MODE_APPROVED
    if not isinstance(mode, str) or mode.strip().casefold() not in MAPPING_MODES:
        raise ValueError("mapping mode must be shadow or approved")
    return mode.strip().casefold()
