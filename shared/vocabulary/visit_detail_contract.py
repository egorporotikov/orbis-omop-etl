"""Strict configuration contract for the VISIT_DETAIL mapping configuration.

Kept separate from the resolver-facing module so the configuration can be validated without a
database engine. The rules deliberately forbid guessing: an unknown catalog cannot be bound and a
pending candidate may not carry a target concept.
"""

from collections.abc import Mapping
from typing import Any

from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.orbis_catalog import CatalogFieldBinding, KNOWN_ORBIS_CATALOGS

MOVEMENTTYPE_SOURCE_FIELD = "ORBIS.fall_aufenthalt.movementtype"
STAYTYPEID_SOURCE_FIELD = "ORBIS.fall_aufenthalt.staytypeid"
DETAIL_CONCEPT_TARGET_FIELD = "visit_detail_concept_id"
TYPE_CONCEPT_TARGET_FIELD = "visit_detail_type_concept_id"
TYPE_CONCEPT_SOURCE_SYSTEM = "ORBIS.visit_detail.visit_detail_type_concept"
TYPE_CONCEPT_SOURCE_CODE = "attendance"

REQUIRED_CONFIG_KEYS = (
    "version",
    "pipeline",
    "language",
    "source_fields",
    "target_concepts",
    "mappings",
    "pending_target_candidates",
    "concept_roles",
)
ALLOWED_TARGET_FIELDS = (DETAIL_CONCEPT_TARGET_FIELD, TYPE_CONCEPT_TARGET_FIELD)
ALLOWED_CODE_FIELDS = ("dbuid", "lid", "cc")
ALLOWED_BINDING_STATUSES = ("pending", "verified")
_UNVERIFIED_VERSIONS = {"", "unverified", "unspecified", "unknown"}
REQUIRED_ROLES = (DETAIL_CONCEPT_TARGET_FIELD, TYPE_CONCEPT_TARGET_FIELD)


def is_unverified_version(version: str | None) -> bool:
    """Return whether a configured vocabulary version is still an unverified marker."""
    return version is None or version.strip().casefold() in _UNVERIFIED_VERSIONS


def normalize_visit_detail_mapping_config(config: Any) -> dict[str, Any]:
    """Validate the raw configuration and attach the derived registry and bindings."""
    if not isinstance(config, dict):
        raise ValueError("VISIT_DETAIL mapping configuration must be an object")
    missing = sorted(key for key in REQUIRED_CONFIG_KEYS if key not in config)
    if missing:
        raise ValueError(
            "VISIT_DETAIL mapping configuration is missing required fields: "
            + ", ".join(missing)
        )

    normalized = dict(config)
    normalized["source_fields"] = _validate_source_fields(config["source_fields"])
    normalized["target_concepts"] = _validate_target_concepts(config["target_concepts"])
    normalized["mapping_registry"] = _validate_mappings(
        config["mappings"], normalized["target_concepts"]
    )
    normalized["pending_target_candidates"] = _validate_pending_candidates(
        config["pending_target_candidates"],
        {field["source_field"] for field in normalized["source_fields"]},
    )
    normalized["concept_roles"] = _validate_concept_roles(
        config["concept_roles"],
        normalized["mapping_registry"],
        {field["source_field"] for field in normalized["source_fields"]},
    )
    normalized["binding_by_source_field"] = {
        field["source_field"]: field["resolved_binding"]
        for field in normalized["source_fields"]
    }
    return normalized


def _validate_source_fields(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ValueError("VISIT_DETAIL source_fields must be a non-empty array")
    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    for index, field in enumerate(value):
        if not isinstance(field, dict):
            raise ValueError(f"VISIT_DETAIL source field {index} must be an object")
        source_field = _text(field.get("source_field"), f"source field {index} source_field")
        if source_field in seen:
            raise ValueError("VISIT_DETAIL source_fields must be unique")
        seen.add(source_field)
        target_field = _text(field.get("target_field"), f"source field {index} target_field")
        if target_field not in ALLOWED_TARGET_FIELDS:
            raise ValueError(
                f"VISIT_DETAIL source field {index} has an unsupported target_field"
            )
        catalog_id = field.get("candidate_catalog_id")
        if catalog_id is not None and (
            not isinstance(catalog_id, int)
            or isinstance(catalog_id, bool)
            or catalog_id not in KNOWN_ORBIS_CATALOGS
        ):
            raise ValueError(
                f"VISIT_DETAIL source field {index} must use a supported ORBIS catalog id "
                "or leave the candidate catalog unbound"
            )
        binding = _validate_binding(field.get("catalog_binding"), source_field, catalog_id)
        resolved = (
            None
            if catalog_id is None
            else CatalogFieldBinding(
                source_field=source_field,
                catalog_id=int(catalog_id),
                input_code_field=binding.get("input_code_field"),
                mapping_code_field=binding.get("mapping_code_field"),
                target_domain=binding.get("target_domain"),
                binding_status=str(binding.get("status", "pending")),
                binding_provenance=binding.get("provenance"),
            )
        )
        validated.append(
            {
                **field,
                "source_field": source_field,
                "catalog_binding": binding,
                "resolved_binding": resolved,
            }
        )
    return validated


def _validate_binding(value: Any, source_field: str, catalog_id: int | None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"catalog binding for {source_field} must be an object")
    status = _text(value.get("status"), f"catalog binding for {source_field} status")
    if status not in ALLOWED_BINDING_STATUSES:
        raise ValueError(f"catalog binding for {source_field} has an unsupported status")
    for key in ("input_code_field", "mapping_code_field"):
        field_value = value.get(key)
        if field_value is not None and field_value not in ALLOWED_CODE_FIELDS:
            raise ValueError(
                f"catalog binding for {source_field} has an unsupported {key}"
            )
    if status == "verified":
        if catalog_id is None:
            raise ValueError(
                f"verified binding for {source_field} requires a candidate catalog id"
            )
        if value.get("input_code_field") is None or value.get("mapping_code_field") is None:
            raise ValueError(
                f"verified binding for {source_field} requires both catalog code fields"
            )
        if not str(value.get("provenance") or "").strip():
            raise ValueError(f"verified binding for {source_field} requires provenance")
    return dict(value)


def _validate_target_concepts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("VISIT_DETAIL target_concepts must be an array")
    validated: list[dict[str, Any]] = []
    for index, target in enumerate(value):
        if not isinstance(target, dict):
            raise ValueError(f"VISIT_DETAIL target concept {index} must be an object")
        concept_id = target.get("concept_id")
        if not isinstance(concept_id, int) or isinstance(concept_id, bool) or concept_id <= 0:
            raise ValueError(f"VISIT_DETAIL target concept {index} needs a positive concept_id")
        _text(
            target.get("vocabulary_id"),
            f"VISIT_DETAIL target concept {index} vocabulary_id",
        )
        _text(target.get("domain_id"), f"VISIT_DETAIL target concept {index} domain_id")
        version = _text(
            target.get("vocabulary_version"),
            f"VISIT_DETAIL target concept {index} vocabulary_version",
        )
        validated.append({**target, "vocabulary_version": version})
    return validated


def _validate_mappings(
    value: Any, target_concepts: list[dict[str, Any]]
) -> LocalMappingRegistry:
    if not isinstance(value, list):
        raise ValueError("VISIT_DETAIL mappings must be an array")
    registry = LocalMappingRegistry.from_records(value)
    target_ids = {int(target["concept_id"]) for target in target_concepts}
    for mapping in registry.mappings:
        if mapping.source_catalog_id is not None and (
            mapping.source_catalog_id not in KNOWN_ORBIS_CATALOGS
        ):
            raise ValueError("VISIT_DETAIL mapping references an unsupported catalog")
        if mapping.target_concept_id is not None and mapping.target_concept_id not in target_ids:
            raise ValueError("VISIT_DETAIL mappings must target a configured concept")
    return registry


def _validate_pending_candidates(value: Any, known_source_fields: set[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("VISIT_DETAIL pending_target_candidates must be an array")
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, dict):
            raise ValueError(f"VISIT_DETAIL pending candidate {index} must be an object")
        source_field = _text(
            entry.get("source_field"), f"VISIT_DETAIL pending candidate {index} source_field"
        )
        if source_field not in known_source_fields:
            raise ValueError(
                f"VISIT_DETAIL pending candidate {index} references an unconfigured source field"
            )
        _text(entry.get("source_code"), f"VISIT_DETAIL pending candidate {index} source_code")
        target_field = _text(
            entry.get("target_field"), f"VISIT_DETAIL pending candidate {index} target_field"
        )
        if target_field not in ALLOWED_TARGET_FIELDS:
            raise ValueError(
                f"VISIT_DETAIL pending candidate {index} has an unsupported target_field"
            )
        _text(entry.get("target_domain"), f"VISIT_DETAIL pending candidate {index} target_domain")
        if entry.get("target_concept_id") is not None:
            raise ValueError(
                f"VISIT_DETAIL pending candidate {index} must not carry a target concept; "
                "target concepts require an explicit reviewed mapping"
            )
        if str(entry.get("approval_status") or "").casefold() != "pending":
            raise ValueError(
                f"VISIT_DETAIL pending candidate {index} must stay pending until reviewed"
            )
        _text(entry.get("provenance"), f"VISIT_DETAIL pending candidate {index} provenance")
        _text(
            entry.get("vocabulary_version"),
            f"VISIT_DETAIL pending candidate {index} vocabulary_version",
        )
        validated.append(dict(entry))
    return validated


def _validate_concept_roles(
    value: Any, registry: LocalMappingRegistry, known_source_fields: set[str]
) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict):
        raise ValueError("VISIT_DETAIL concept_roles must be an object")
    if set(value) != set(REQUIRED_ROLES):
        raise ValueError(
            "VISIT_DETAIL concept_roles must define exactly: " + ", ".join(REQUIRED_ROLES)
        )
    roles: dict[str, dict[str, Any]] = {}
    for role_name in REQUIRED_ROLES:
        role = value[role_name]
        if not isinstance(role, dict):
            raise ValueError(f"VISIT_DETAIL concept role {role_name} must be an object")
        source_system = _text(
            role.get("source_system"), f"VISIT_DETAIL concept role {role_name} source_system"
        )
        source_code = _text(
            role.get("source_code"), f"VISIT_DETAIL concept role {role_name} source_code"
        )
        _text(role.get("required_domain"), f"VISIT_DETAIL concept role {role_name} required_domain")
        required_source_field = role.get("required_source_field")
        if required_source_field is not None:
            if required_source_field not in known_source_fields:
                raise ValueError(
                    f"VISIT_DETAIL concept role {role_name} references an unconfigured source field"
                )
            resolution = registry.resolve(source_system, source_code)
            if resolution.candidates:
                mapping = resolution.candidates[0]
                catalog_id = mapping.source_catalog_id
                if catalog_id is not None and catalog_id not in KNOWN_ORBIS_CATALOGS:
                    raise ValueError(
                        f"VISIT_DETAIL concept role {role_name} references an unsupported catalog"
                    )
        roles[role_name] = dict(role)
    return roles


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()
