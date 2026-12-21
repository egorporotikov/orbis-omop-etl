"""Strict configuration contract for the CARE_SITE mapping configuration.

CARE_SITE is an identity mapping plus, at most, one terminological candidate. The contract keeps the
two apart and refuses the two failure modes that matter: a pending candidate that already carries a
concept, and a configuration that would let a negative placeholder orga id become a care_site_id.
"""

from collections.abc import Mapping
from typing import Any

from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.visit_detail_contract import is_unverified_version

CARE_SITE_IDENTITY_TARGET_TABLE = "dev_omop.care_site"
CARE_SITE_SOURCE_TABLE = "ORBIS.orgaebene"
CARE_SITE_LEVEL_SOURCE_TABLE = "ORBIS.fall_aufenthalt"
PLACE_OF_SERVICE_TARGET_FIELD = "place_of_service_concept_id"
PLACE_OF_SERVICE_SOURCE_FIELD = "ORBIS.orgaebene.orgatype"
ORGATYPE_CATALOG_ID = 44133
# CS-D1 (2026-12-21): place_of_service_concept_id takes the CDM sentinel 0 and nothing else. Any other
# value is a clinical mapping and has to pass the approval gate instead of hiding in a default.
CARE_SITE_NOT_MAPPED_CONCEPT_ID = 0
# A decision record may name its reviewer, but only as a complete pair and only inside its own scope.
# It can never carry a clinical approval: that lives in the approval block and the mappings, both of
# which stay pending until a reviewer changes them for the orgatype concepts.
DECISION_REVIEWER_KEYS = ("reviewed_by", "reviewed_at")
DECISION_FORBIDDEN_KEYS = ("approval_status", "status", "target_concept_id", "concept_id", "mappings")
DECISION_REQUIRED_KEYS = (
    "decided_on",
    "decision_channel",
    "decision_scope",
    "scope_limitation",
    "record_kind",
)

REQUIRED_CONFIG_KEYS = (
    "version",
    "pipeline",
    "target_table",
    "approval",
    "identity_mapping",
    "care_site_level_rules",
    "source_fields",
    "target_concepts",
    "mappings",
    "pending_target_candidates",
)
ALLOWED_IDENTITY_STATUSES = (
    "verified_by_read_only_measurement",
    "verified_by_source_owner",
    "pending",
)
ALLOWED_BINDING_STATUSES = ("pending", "verified")
ALLOWED_CODE_FIELDS = ("dbuid", "lid", "cc")
USABILITY_COLUMNS = (
    "require_signed_32_bit_integer",
    "reject_negative_ids",
)
VISIT_OCCURRENCE_TARGET_TABLE = "dev_omop.visit_occurrence"
VISIT_OCCURRENCE_CASE_SOURCE_TABLE = "ORBIS.fall"
VISIT_OCCURRENCE_TARGET_COLUMN = "care_site_id"
VISIT_OCCURRENCE_UNIT_COLUMN = "oebeneid_station"
VISIT_OCCURRENCE_CASE_KEY = "fallid"
VISIT_OCCURRENCE_ATTENDANCE_UNIQUE_KEY = "fallaufenthaltid"
VISIT_OCCURRENCE_PRIMARY_ORDERING_COLUMN = "beginn"
VISIT_OCCURRENCE_ORDERING_COLUMNS = (
    VISIT_OCCURRENCE_PRIMARY_ORDERING_COLUMN,
    VISIT_OCCURRENCE_ATTENDANCE_UNIQUE_KEY,
)
VISIT_OCCURRENCE_NO_VALID_UNIT_ACTION = "null"
VISIT_OCCURRENCE_RULE_REQUIRED_KEYS = (
    "id",
    "target_table",
    "target_column",
    "case_table",
    "attendance_table",
    "case_key",
    "attendance_case_key",
    "attendance_unique_key",
    "unit_column",
    "ordering",
    "require_signed_32_bit_integer",
    "require_positive_unit_id",
    "require_target_reference",
    "no_valid_unit_action",
)
# The case-level unit is an identity reference to a station. Anything that would turn it into a
# terminological statement, widen it to another level, or make a safety guard configurable is refused.
VISIT_OCCURRENCE_RULE_FORBIDDEN_KEYS = (
    "concept_id",
    "visit_concept_id",
    "visit_type_concept_id",
    "fallback_level",
    "department_column",
    "level_rule",
)
_IDENTITY_STATUS_VERIFIED = ("verified_by_read_only_measurement", "verified_by_source_owner")


def normalize_care_site_mapping_config(config: Any) -> dict[str, Any]:
    """Validate the raw CARE_SITE configuration and attach the derived registry and bindings."""
    if not isinstance(config, dict):
        raise ValueError("CARE_SITE mapping configuration must be an object")
    missing = sorted(key for key in REQUIRED_CONFIG_KEYS if key not in config)
    if missing:
        raise ValueError(
            "CARE_SITE mapping configuration is missing required fields: " + ", ".join(missing)
        )

    normalized = dict(config)
    normalized["approval"] = _validate_approval(config["approval"])
    if config["target_table"] != CARE_SITE_IDENTITY_TARGET_TABLE:
        raise ValueError(
            "CARE_SITE mapping configuration must target " + CARE_SITE_IDENTITY_TARGET_TABLE
        )
    normalized["identity_mapping"] = _validate_identity_mapping(config["identity_mapping"])
    normalized["care_site_level_rules"] = _validate_level_rules(config["care_site_level_rules"])
    normalized["visit_occurrence_unit_rule"] = _validate_visit_occurrence_unit_rule(
        config.get("visit_occurrence_unit_rule")
    )
    normalized["source_fields"] = _validate_source_fields(config["source_fields"])
    normalized["target_concepts"] = _validate_target_concepts(config["target_concepts"])
    normalized["mapping_registry"] = _validate_mappings(
        config["mappings"], normalized["approval"], normalized["target_concepts"]
    )
    normalized["pending_target_candidates"] = _validate_pending_candidates(
        config["pending_target_candidates"],
        {field["source_field"] for field in normalized["source_fields"]},
    )
    normalized["column_defaults"] = _validate_column_defaults(
        config.get("column_defaults"), normalized["approval"], normalized["target_concepts"]
    )
    normalized["column_default_by_target_column"] = {
        entry["target_column"]: entry for entry in normalized["column_defaults"]
    }
    normalized["unit_reference_policy"] = _validate_unit_reference_policy(
        config.get("unit_reference_policy")
    )
    normalized["prepared_changes"] = _validate_prepared_changes(config.get("prepared_changes"))
    normalized["prepared_change_by_id"] = {
        entry["id"]: entry for entry in normalized["prepared_changes"]
    }
    normalized["closure"] = _validate_closure(config.get("closure"))
    normalized["binding_by_source_field"] = {
        field["source_field"]: field["resolved_binding"]
        for field in normalized["source_fields"]
    }
    normalized["identity_by_target_column"] = {
        pair["target_column"]: pair for pair in normalized["identity_mapping"]["column_pairs"]
    }
    return normalized


def _validate_approval(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("CARE_SITE approval block must be an object")
    status = str(value.get("status") or "").strip().casefold()
    if status not in {"approved", "pending"}:
        raise ValueError("CARE_SITE approval status must be approved or pending")
    reviewer = value.get("reviewer")
    reviewed_at = value.get("reviewed_at")
    if status == "approved":
        if not reviewer or not reviewed_at:
            raise ValueError("Approved CARE_SITE configuration requires reviewer and reviewed_at")
    elif reviewer or reviewed_at:
        raise ValueError(
            "A pending CARE_SITE configuration must not carry a reviewer identity or review date"
        )
    return dict(value)


def _validate_identity_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("CARE_SITE identity_mapping must be an object")
    status = str(value.get("status") or "").strip()
    if status not in ALLOWED_IDENTITY_STATUSES:
        raise ValueError("CARE_SITE identity_mapping status is not a supported evidence class")
    if value.get("source_table") != CARE_SITE_SOURCE_TABLE:
        raise ValueError("CARE_SITE identity_mapping must read from " + CARE_SITE_SOURCE_TABLE)
    if status in _IDENTITY_STATUS_VERIFIED:
        evidence = value.get("evidence")
        if not isinstance(evidence, Mapping) or not evidence.get("measured_on"):
            raise ValueError(
                "A verified CARE_SITE identity mapping requires evidence with a measured_on date"
            )
    if value.get("applied_by_pipeline") not in (True, False):
        raise ValueError("CARE_SITE identity_mapping needs an explicit applied_by_pipeline flag")

    key_column = value.get("key_column")
    if not isinstance(key_column, Mapping):
        raise ValueError("CARE_SITE identity_mapping requires a key_column block")
    if key_column.get("target_column") != "care_site_id":
        raise ValueError("CARE_SITE identity key must map to care_site_id")
    if key_column.get("source_column") != "oebeneid":
        raise ValueError("CARE_SITE identity key must come from oebeneid")

    pairs = value.get("column_pairs")
    if not isinstance(pairs, list) or not pairs:
        raise ValueError("CARE_SITE identity_mapping requires column_pairs")
    validated: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, pair in enumerate(pairs):
        if not isinstance(pair, Mapping):
            raise ValueError(f"CARE_SITE column pair {index} must be an object")
        target = str(pair.get("target_column") or "").strip()
        if not target:
            raise ValueError(f"CARE_SITE column pair {index} needs a target_column")
        if target in seen:
            raise ValueError(f"CARE_SITE target column {target} is mapped more than once")
        seen.add(target)
        source = pair.get("source_column")
        pair_status = str(pair.get("status") or "").strip()
        if not pair_status:
            raise ValueError(f"CARE_SITE column pair {target} needs a status")
        if source is not None and not str(source).strip():
            raise ValueError(f"CARE_SITE column pair {target} has an empty source_column")
        if source is None and pair_status in _IDENTITY_STATUS_VERIFIED:
            raise ValueError(
                f"CARE_SITE column pair {target} cannot be verified without a source column"
            )
        if "concept" in target and source is not None:
            raise ValueError(
                f"CARE_SITE concept column {target} must not be mapped by the identity mapping"
            )
        validated.append(dict(pair))
    return {**value, "column_pairs": validated}


def _validate_level_rules(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("CARE_SITE care_site_level_rules must be an object")
    if value.get("source_table") != CARE_SITE_LEVEL_SOURCE_TABLE:
        raise ValueError(
            "CARE_SITE level rules must read from " + CARE_SITE_LEVEL_SOURCE_TABLE
        )
    usability = value.get("usability")
    if not isinstance(usability, Mapping):
        raise ValueError("CARE_SITE level rules require a usability block")
    for column in USABILITY_COLUMNS:
        if usability.get(column) is not True:
            raise ValueError(
                f"CARE_SITE usability flag {column} must stay true; loosening it is a code "
                "decision, not a configuration switch"
            )

    levels = value.get("levels")
    if not isinstance(levels, Mapping) or not levels:
        raise ValueError("CARE_SITE level rules need at least one organization level")
    validated_levels: dict[str, dict[str, Any]] = {}
    for name, level in levels.items():
        if not isinstance(level, Mapping):
            raise ValueError(f"CARE_SITE level {name} must be an object")
        column = str(level.get("source_column") or "").strip()
        if not column:
            raise ValueError(f"CARE_SITE level {name} needs a source_column")
        if level.get("in_care_site_scope") not in (True, False):
            raise ValueError(f"CARE_SITE level {name} needs an explicit in_care_site_scope flag")
        validated_levels[str(name)] = {**level, "source_column": column}
    if not any(level["in_care_site_scope"] for level in validated_levels.values()):
        raise ValueError("CARE_SITE level rules need at least one in-scope level")

    rules = value.get("rules")
    if not isinstance(rules, Mapping) or not rules:
        raise ValueError("CARE_SITE level rules need at least one rule")
    validated_rules: dict[str, tuple[str, ...]] = {}
    for name, sequence in rules.items():
        if not isinstance(sequence, (list, tuple)):
            raise ValueError(f"CARE_SITE rule {name} must be an ordered list of levels")
        unknown = sorted({str(item) for item in sequence} - set(validated_levels))
        if unknown:
            raise ValueError(
                f"CARE_SITE rule {name} references unknown levels: " + ", ".join(unknown)
            )
        validated_rules[str(name)] = tuple(str(item) for item in sequence)
    default_rule = str(value.get("default_rule") or "").strip()
    if default_rule not in validated_rules:
        raise ValueError("CARE_SITE default_rule must be one of the configured rules")
    decision = value.get("decision")
    if decision is not None:
        if not isinstance(decision, Mapping):
            raise ValueError("CARE_SITE level rule decision must be an object")
        if not str(decision.get("previous_default") or "").strip():
            raise ValueError("CARE_SITE level rule decision must name the default it replaced")
        if str(decision.get("decision") or "").strip() != default_rule:
            raise ValueError(
                "CARE_SITE level rule decision and the configured default_rule disagree; "
                "a level decision changes both places together"
            )
        _validate_decision_record(
            decision, "CARE_SITE level rule decision", ("id", "decision", "previous_default")
        )
    candidates = value.get("candidate_unit_levels")
    if not isinstance(candidates, (list, tuple)) or not candidates:
        raise ValueError("CARE_SITE level rules need candidate_unit_levels for read-only selection")
    unknown_candidates = sorted({str(item) for item in candidates} - set(validated_levels))
    if unknown_candidates:
        raise ValueError(
            "CARE_SITE candidate_unit_levels references unknown levels: "
            + ", ".join(unknown_candidates)
        )
    outside_scope = [
        str(item) for item in candidates if not validated_levels[str(item)]["in_care_site_scope"]
    ]
    if outside_scope:
        raise ValueError(
            "CARE_SITE candidate_unit_levels may only use in-scope levels, found: "
            + ", ".join(outside_scope)
        )
    return {
        **value,
        "levels": validated_levels,
        "rules": validated_rules,
        "default_rule": default_rule,
        "candidate_unit_levels": [str(item) for item in candidates],
    }


def _validate_visit_occurrence_unit_rule(value: Any) -> dict[str, Any] | None:
    """Validate the CS-D9 case-level unit rule.

    The rule is an identity selection, not a clinical statement: it may only name the station column
    of the attendances of the case, order them by the attendance start plus the primary key, and keep
    the three safety properties (32-bit, positive, present in the target) that the code enforces.
    None is allowed so a configuration that predates CS-D9 stays loadable; it then selects nothing.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("CARE_SITE visit_occurrence_unit_rule must be an object")
    missing = sorted(key for key in VISIT_OCCURRENCE_RULE_REQUIRED_KEYS if key not in value)
    if missing:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule is missing required fields: "
            + ", ".join(missing)
        )
    forbidden = sorted(key for key in VISIT_OCCURRENCE_RULE_FORBIDDEN_KEYS if key in value)
    if forbidden:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must not carry "
            + ", ".join(forbidden)
            + "; the case-level unit is an identity reference, never a concept or a level fallback"
        )
    if value.get("target_table") != VISIT_OCCURRENCE_TARGET_TABLE:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must target " + VISIT_OCCURRENCE_TARGET_TABLE
        )
    if value.get("target_column") != VISIT_OCCURRENCE_TARGET_COLUMN:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must fill " + VISIT_OCCURRENCE_TARGET_COLUMN
        )
    if value.get("case_table") != VISIT_OCCURRENCE_CASE_SOURCE_TABLE:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must take the case from "
            + VISIT_OCCURRENCE_CASE_SOURCE_TABLE
        )
    if value.get("attendance_table") != CARE_SITE_LEVEL_SOURCE_TABLE:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must read the attendances from "
            + CARE_SITE_LEVEL_SOURCE_TABLE
        )
    for key in ("case_key", "attendance_case_key"):
        if value.get(key) != VISIT_OCCURRENCE_CASE_KEY:
            raise ValueError(
                f"CARE_SITE visit_occurrence_unit_rule.{key} must join on "
                + VISIT_OCCURRENCE_CASE_KEY
            )
    if value.get("attendance_unique_key") != VISIT_OCCURRENCE_ATTENDANCE_UNIQUE_KEY:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must break ties on the attendance primary key "
            + VISIT_OCCURRENCE_ATTENDANCE_UNIQUE_KEY
        )
    if value.get("unit_column") != VISIT_OCCURRENCE_UNIT_COLUMN:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule may only use the station column "
            + VISIT_OCCURRENCE_UNIT_COLUMN
        )
    for key in ("require_signed_32_bit_integer", "require_positive_unit_id"):
        if value.get(key) is not True:
            raise ValueError(
                f"CARE_SITE visit_occurrence_unit_rule.{key} must stay true; loosening it is a code "
                "decision, not a configuration switch"
            )
    reference = value.get("require_target_reference")
    if not isinstance(reference, Mapping):
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule requires a require_target_reference block; "
            "identity verification is mandatory under CS-D4"
        )
    if reference.get("table") != CARE_SITE_IDENTITY_TARGET_TABLE:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must verify the unit against "
            + CARE_SITE_IDENTITY_TARGET_TABLE
        )
    if reference.get("column") != "care_site_id":
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must verify the unit against care_site_id"
        )
    if value.get("no_valid_unit_action") != VISIT_OCCURRENCE_NO_VALID_UNIT_ACTION:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must keep care_site_id null when no valid station "
            "exists; inventing a reference is not configurable"
        )

    ordering = value.get("ordering")
    if not isinstance(ordering, (list, tuple)) or len(ordering) != 2:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule.ordering must be the attendance start followed by "
            "the attendance primary key"
        )
    primary, tie_break = ordering[0], ordering[1]
    for entry in (primary, tie_break):
        if not isinstance(entry, Mapping):
            raise ValueError("CARE_SITE visit_occurrence_unit_rule.ordering entries must be objects")
        if str(entry.get("column") or "").strip() not in VISIT_OCCURRENCE_ORDERING_COLUMNS:
            raise ValueError(
                "CARE_SITE visit_occurrence_unit_rule may only order by "
                + ", ".join(VISIT_OCCURRENCE_ORDERING_COLUMNS)
                + "; no text column may decide the first station"
            )
        if str(entry.get("direction") or "").strip().casefold() != "asc":
            raise ValueError("CARE_SITE visit_occurrence_unit_rule must order ascending")
    if str(primary.get("column") or "").strip() != VISIT_OCCURRENCE_PRIMARY_ORDERING_COLUMN:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must order by "
            + VISIT_OCCURRENCE_PRIMARY_ORDERING_COLUMN
            + " first"
        )
    if str(primary.get("nulls") or "").strip().casefold() != "last":
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must sort an attendance without a start datetime "
            "last, never first"
        )
    if str(tie_break.get("column") or "").strip() != VISIT_OCCURRENCE_ATTENDANCE_UNIQUE_KEY:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must break ties on "
            + VISIT_OCCURRENCE_ATTENDANCE_UNIQUE_KEY
        )
    if str(tie_break.get("role") or "").strip() != "stable_tie_break":
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must record the attendance key as the stable tie break"
        )

    _validate_decision_record(
        value, "CARE_SITE visit_occurrence_unit_rule decision", ("id", "decision")
    )
    if "visit_detail" not in str(value.get("scope_limitation") or "").casefold():
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must state in its scope_limitation that "
            "visit_detail keeps its own rule"
        )
    if value.get("changes_approval_status") is not False:
        raise ValueError(
            "CARE_SITE visit_occurrence_unit_rule must state that it changes no approval status"
        )
    return dict(value)


def _validate_source_fields(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ValueError("CARE_SITE source_fields must be a non-empty array")
    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, Mapping):
            raise ValueError(f"CARE_SITE source field {index} must be an object")
        field = str(entry.get("field") or "").strip()
        if not field:
            raise ValueError(f"CARE_SITE source field {index} needs a field name")
        if field in seen:
            raise ValueError(f"CARE_SITE source field {field} is configured twice")
        seen.add(field)
        catalog_id = entry.get("source_catalog_id")
        if catalog_id is not None and (
            not isinstance(catalog_id, int) or isinstance(catalog_id, bool) or catalog_id < 1
        ):
            raise ValueError(f"CARE_SITE source field {field} has an invalid source_catalog_id")
        binding = _validate_binding(entry.get("catalog_binding"), field, catalog_id)
        validated.append({**entry, "source_field": field, "resolved_binding": binding})
    return validated


def _validate_binding(value: Any, source_field: str, catalog_id: int | None) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"CARE_SITE source field {source_field} requires a catalog_binding")
    status = str(value.get("status") or "").strip().casefold()
    if status not in ALLOWED_BINDING_STATUSES:
        raise ValueError(f"CARE_SITE catalog binding for {source_field} has an unknown status")
    provenance = str(value.get("provenance") or "").strip()
    if not provenance:
        raise ValueError(f"CARE_SITE catalog binding for {source_field} needs provenance")
    input_field = value.get("input_code_field")
    mapping_field = value.get("mapping_code_field")
    if input_field is not None and str(input_field) not in ALLOWED_CODE_FIELDS:
        raise ValueError(f"CARE_SITE catalog binding for {source_field} has an invalid input field")
    if mapping_field is not None and str(mapping_field) not in ALLOWED_CODE_FIELDS:
        raise ValueError(
            f"CARE_SITE catalog binding for {source_field} has an invalid mapping field"
        )
    if status == "verified" and (mapping_field is None or catalog_id is None):
        raise ValueError(
            f"CARE_SITE catalog binding for {source_field} is verified without a code field "
            "or catalog"
        )
    if status == "pending" and mapping_field is not None:
        raise ValueError(
            f"CARE_SITE catalog binding for {source_field} is pending but already maps codes"
        )
    return {**value, "status": status, "provenance": provenance}


def _validate_target_concepts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("CARE_SITE target_concepts must be an array")
    seen: set[int] = set()
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, Mapping):
            raise ValueError(f"CARE_SITE target concept {index} must be an object")
        concept_id = entry.get("concept_id")
        if not isinstance(concept_id, int) or isinstance(concept_id, bool) or concept_id < 0:
            raise ValueError(f"CARE_SITE target concept {index} needs a non-negative concept_id")
        if concept_id in seen:
            raise ValueError(f"CARE_SITE target concept {concept_id} is configured twice")
        seen.add(concept_id)
        if not str(entry.get("vocabulary_version") or "").strip():
            raise ValueError(f"CARE_SITE target concept {concept_id} needs a vocabulary_version")
        if not str(entry.get("vocabulary_id") or "").strip():
            raise ValueError(f"CARE_SITE target concept {concept_id} needs a vocabulary_id")
        if not str(entry.get("domain_id") or "").strip():
            raise ValueError(f"CARE_SITE target concept {concept_id} needs a domain_id")
        validated.append(dict(entry))
    return validated


def _validate_mappings(
    value: Any, approval: Mapping[str, Any], target_concepts: list[dict[str, Any]]
) -> LocalMappingRegistry:
    registry = LocalMappingRegistry.from_records(value if isinstance(value, list) else [])
    approved_concepts = {entry["concept_id"] for entry in target_concepts}
    for mapping in registry.mappings:
        if mapping.source_system != PLACE_OF_SERVICE_SOURCE_FIELD:
            raise ValueError(
                "CARE_SITE mappings must come from "
                + PLACE_OF_SERVICE_SOURCE_FIELD
                + ", found "
                + mapping.source_system
            )
        if mapping.target_concept_id is None:
            raise ValueError("CARE_SITE mapping entries need a target_concept_id")
        if mapping.target_concept_id not in approved_concepts:
            raise ValueError(
                f"CARE_SITE mapping for {mapping.source_code} targets a concept absent from "
                "target_concepts"
            )
    if approval["status"] != "approved" and any(
        mapping.approval_status == "approved" for mapping in registry.mappings
    ):
        raise ValueError(
            "CARE_SITE configuration holds approved mappings while the approval block is pending"
        )
    return registry


def _validate_pending_candidates(value: Any, known_source_fields: set[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("CARE_SITE pending_target_candidates must be an array")
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, Mapping):
            raise ValueError(f"CARE_SITE pending candidate {index} must be an object")
        if entry.get("target_concept_id") is not None:
            raise ValueError(
                "CARE_SITE pending candidates describe source codes without a target; "
                f"candidate {index} carries a target_concept_id"
            )
        status = str(entry.get("approval_status") or "").strip().casefold()
        if status != "pending":
            raise ValueError(f"CARE_SITE pending candidate {index} must be pending")
        source_field = str(entry.get("source_field") or "").strip()
        if source_field not in known_source_fields:
            raise ValueError(
                f"CARE_SITE pending candidate {index} references an unconfigured source field"
            )
        blockers = entry.get("blockers")
        if not isinstance(blockers, list) or not blockers:
            raise ValueError(
                f"CARE_SITE pending candidate {index} must say why it is still pending"
            )
        if not is_unverified_version(entry.get("vocabulary_version")):
            raise ValueError(
                f"CARE_SITE pending candidate {index} must keep vocabulary_version unverified"
            )
        validated.append(dict(entry))
    return validated


def _validate_decision_record(
    value: Mapping[str, Any], label: str, identifier_keys: tuple[str, ...]
) -> dict[str, Any]:
    """Validate a recorded decision and keep it inside its own scope.

    A decision may name the reviewer who took it, but only together with a date and only within the
    scope the record states. It can never grant a clinical approval: the approval block, the catalog
    binding and the mappings are separate and stay pending until a reviewer changes those directly.
    """
    for key in (*identifier_keys, *DECISION_REQUIRED_KEYS):
        raw = value.get(key)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            raise ValueError(label + " needs a " + key)
    present = [key for key in DECISION_REVIEWER_KEYS if str(value.get(key) or "").strip()]
    if present and len(present) != len(DECISION_REVIEWER_KEYS):
        raise ValueError(
            label + " must record reviewed_by and reviewed_at together, or neither"
        )
    for key in DECISION_FORBIDDEN_KEYS:
        if key in value:
            raise ValueError(
                label + " must not carry " + key + "; a recorded decision is not an approval"
            )
    return dict(value)


def _validate_unit_reference_policy(value: Any) -> dict[str, Any] | None:
    """Validate the CS-D4 unit reference policy; identity verification cannot be switched off."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("CARE_SITE unit_reference_policy must be an object")
    if value.get("requires_identity_verification") is not True:
        raise ValueError(
            "CARE_SITE unit_reference_policy must require identity verification; a care_site_id may "
            "only reference a unit that exists in the target"
        )
    for key in ("allows_expired_units", "allows_inactive_named_units"):
        if not isinstance(value.get(key), bool):
            raise ValueError(f"CARE_SITE unit_reference_policy needs a boolean {key}")
    for key in ("id", "decided_on", "identity_verification_means"):
        if not str(value.get(key) or "").strip():
            raise ValueError("CARE_SITE unit_reference_policy needs a " + key)
    return dict(value)


def _validate_prepared_changes(value: Any) -> list[dict[str, Any]]:
    """Validate prepared target changes.

    A prepared change is a reviewed plan, never an executable path: the contract refuses a prepared
    change that claims execution authority, because no code in this repository may write CARE_SITE.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("CARE_SITE prepared_changes must be an array")
    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, Mapping):
            raise ValueError(f"CARE_SITE prepared change {index} must be an object")
        change_id = str(entry.get("id") or "").strip()
        if not change_id:
            raise ValueError(f"CARE_SITE prepared change {index} needs an id")
        if change_id in seen:
            raise ValueError(f"CARE_SITE prepared change {change_id} is configured twice")
        seen.add(change_id)
        if entry.get("execution_authorised") is not False:
            raise ValueError(
                f"CARE_SITE prepared change {change_id} must not carry execution authority; running a "
                "target change needs a separate authorisation outside this repository"
            )
        for key in ("statement", "target", "decided_by", "decided_on", "execution_authority"):
            if not str(entry.get(key) or "").strip():
                raise ValueError(f"CARE_SITE prepared change {change_id} needs a {key}")
        for key in ("preconditions", "verification"):
            items = entry.get(key)
            if not isinstance(items, list) or not items:
                raise ValueError(f"CARE_SITE prepared change {change_id} needs {key}")
        validated.append(dict(entry))
    return validated


def _validate_closure(value: Any) -> dict[str, Any] | None:
    """Validate the closure record; it must keep the terminological side explicitly open."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("CARE_SITE closure must be an object")
    status = str(value.get("status") or "").strip()
    if not status:
        raise ValueError("CARE_SITE closure needs a status")
    for key in ("scope", "closed_on", "decided_by", "no_loader_by_decision"):
        if not str(value.get(key) or "").strip():
            raise ValueError("CARE_SITE closure needs a " + key)
    checks = value.get("required_checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("CARE_SITE closure needs required_checks")
    if not any("care_site_reconciliation" in str(check) for check in checks):
        raise ValueError(
            "CARE_SITE closure must keep run_care_site_reconciliation.py as a required check"
        )
    still_open = value.get("explicitly_still_open")
    if not isinstance(still_open, list) or not still_open:
        raise ValueError(
            "CARE_SITE closure must state what stays open; closing the identity mapping never closes "
            "the terminology"
        )
    return {**value, "required_checks": [str(check) for check in checks]}


def _validate_column_defaults(
    value: Any, approval: Mapping[str, Any], target_concepts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Validate decided column defaults.

    A default is a **formal** decision about a column, never a clinical mapping. That is why only the
    CDM sentinel 0 is allowed here; a real concept has to go through the approved mappings instead.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("CARE_SITE column_defaults must be an array")
    listed_concepts = {entry["concept_id"] for entry in target_concepts}
    seen: set[str] = set()
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, Mapping):
            raise ValueError(f"CARE_SITE column default {index} must be an object")
        column = str(entry.get("target_column") or "").strip()
        if not column:
            raise ValueError(f"CARE_SITE column default {index} needs a target_column")
        if column in seen:
            raise ValueError(f"CARE_SITE column default {column} is configured twice")
        seen.add(column)
        if not column.endswith("_concept_id"):
            raise ValueError(
                f"CARE_SITE column default {column} may only cover a concept column; a descriptive "
                "column is not decided by a default"
            )
        concept_id = entry.get("default_concept_id")
        if not isinstance(concept_id, int) or isinstance(concept_id, bool) or concept_id < 0:
            raise ValueError(
                f"CARE_SITE column default {column} needs a non-negative default_concept_id"
            )
        if entry.get("clinical_meaning") is not False:
            raise ValueError(
                f"CARE_SITE column default {column} must state clinical_meaning: false"
            )
        _validate_decision_record(
            entry,
            f"CARE_SITE column default {column}",
            ("decision_reference", "target_column", "default_concept_id"),
        )
        if concept_id != CARE_SITE_NOT_MAPPED_CONCEPT_ID and approval.get("status") != "approved":
            raise ValueError(
                f"CARE_SITE column default {column} would assign concept {concept_id} while the "
                "configuration is pending; only the not-mapped sentinel may be defaulted"
            )
        if concept_id not in listed_concepts:
            raise ValueError(
                f"CARE_SITE column default {column} must list concept {concept_id} in target_concepts "
                "so the installed vocabulary can validate it"
            )
        validated.append(dict(entry))
    return validated
