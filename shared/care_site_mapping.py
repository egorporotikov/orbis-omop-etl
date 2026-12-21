"""Read-only CARE_SITE mapping adapter on top of the shared vocabulary engine.

CARE_SITE has no approved concept mapping, so this adapter resolves the *identity* mapping only and
reports exactly why the terminological part cannot be applied. It never invents a concept, never reads
a reviewer identity, and nothing it returns may be written into a target table: the repository has no
CARE_SITE insert path on purpose (see docs/README_technical.md).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from shared.vocabulary.care_site_contract import (
    PLACE_OF_SERVICE_SOURCE_FIELD,
    PLACE_OF_SERVICE_TARGET_FIELD,
    normalize_care_site_mapping_config,
)
from shared.vocabulary.local_mapping import LocalMappingRegistry

DEFAULT_CARE_SITE_MAPPING_PATH = Path("mappings") / "care_site_mapping.json"
PLACE_OF_SERVICE_VOCABULARY_ID = "Place of Service"
CARE_SITE_IDENTITY_SOURCE_SYSTEM = "ORBIS.orgaebene.oebeneid"


@dataclass(frozen=True)
class CareSiteLevelRules:
    """Organization-level rules that decide which attendance column fills ``care_site_id``."""

    default_rule: str
    rules: Mapping[str, tuple[str, ...]]
    source_columns: Mapping[str, str]
    in_scope_levels: frozenset[str]
    candidate_unit_levels: tuple[str, ...]
    reject_negative_ids: bool
    require_signed_32_bit_integer: bool
    source_table: str

    def __post_init__(self) -> None:
        if not self.default_rule or self.default_rule not in self.rules:
            raise ValueError("CARE_SITE level rules need a default rule that exists")
        if not self.reject_negative_ids or not self.require_signed_32_bit_integer:
            raise ValueError(
                "CARE_SITE level rules must reject negative ids and require an OMOP integer"
            )
        if not self.in_scope_levels:
            raise ValueError("CARE_SITE level rules need at least one in-scope level")
        if not self.candidate_unit_levels:
            raise ValueError("CARE_SITE level rules need candidate_unit_levels")
        outside = sorted(set(self.candidate_unit_levels) - set(self.in_scope_levels))
        if outside:
            raise ValueError(
                "CARE_SITE candidate_unit_levels may only use in-scope levels: " + ", ".join(outside)
            )

    @property
    def rule_names(self) -> tuple[str, ...]:
        return tuple(self.rules)

    def levels_for(self, rule: str) -> tuple[str, ...]:
        try:
            return self.rules[rule]
        except KeyError as exc:
            raise ValueError(
                "Unknown care_site rule: " + str(rule) + ". Allowed: " + ", ".join(self.rules)
            ) from exc

    def source_column(self, level: str) -> str:
        try:
            return self.source_columns[level]
        except KeyError as exc:
            raise ValueError(f"Unknown CARE_SITE organization level: {level}") from exc


def load_care_site_mapping_config(
    path: str | Path = DEFAULT_CARE_SITE_MAPPING_PATH,
) -> dict[str, Any]:
    """Load and validate the central CARE_SITE mapping configuration."""
    import json

    with Path(path).open(encoding="utf-8") as file:
        payload = json.load(file)
    return normalize_care_site_mapping_config(payload)


def build_care_site_level_rules(config: Mapping[str, Any]) -> CareSiteLevelRules:
    """Build the level rules from an already normalized configuration."""
    block = config.get("care_site_level_rules")
    if not isinstance(block, Mapping) or "rules" not in block:
        raise ValueError("CARE_SITE configuration needs normalized care_site_level_rules")
    usability = block.get("usability") or {}
    return CareSiteLevelRules(
        default_rule=str(block["default_rule"]),
        rules={name: tuple(levels) for name, levels in block["rules"].items()},
        source_columns={
            name: str(level["source_column"]) for name, level in block["levels"].items()
        },
        in_scope_levels=frozenset(
            name for name, level in block["levels"].items() if level["in_care_site_scope"]
        ),
        candidate_unit_levels=tuple(str(item) for item in block["candidate_unit_levels"]),
        reject_negative_ids=bool(usability.get("reject_negative_ids")),
        require_signed_32_bit_integer=bool(usability.get("require_signed_32_bit_integer")),
        source_table=str(block["source_table"]),
    )


@dataclass(frozen=True)
class VisitOccurrenceUnitRule:
    """CS-D9: the first valid station of the case fills ``visit_occurrence.care_site_id``."""

    rule_id: str
    target_table: str
    target_column: str
    case_table: str
    attendance_table: str
    case_key: str
    attendance_case_key: str
    attendance_unique_key: str
    unit_column: str
    primary_ordering_column: str
    tie_break_column: str
    require_signed_32_bit_integer: bool
    require_positive_unit_id: bool
    reference_table: str
    reference_column: str
    no_valid_unit_action: str
    decision_scope: str
    scope_limitation: str

    def __post_init__(self) -> None:
        if self.target_table != "dev_omop.visit_occurrence" or self.target_column != "care_site_id":
            raise ValueError(
                "The case-level CARE_SITE rule may only fill dev_omop.visit_occurrence.care_site_id"
            )
        if self.unit_column != "oebeneid_station":
            raise ValueError("The case-level CARE_SITE rule may only use the station column")
        if not self.require_positive_unit_id or not self.require_signed_32_bit_integer:
            raise ValueError(
                "The case-level CARE_SITE rule must reject negative ids and require an OMOP integer"
            )
        if not self.reference_table or not self.reference_column:
            raise ValueError(
                "The case-level CARE_SITE rule must verify the unit against the target CARE_SITE"
            )
        if self.no_valid_unit_action != "null":
            raise ValueError(
                "The case-level CARE_SITE rule must keep care_site_id null when no station is valid"
            )
        if not self.primary_ordering_column or not self.tie_break_column:
            raise ValueError(
                "The case-level CARE_SITE rule needs the attendance start plus a stable tie break"
            )

    @property
    def ordering_columns(self) -> tuple[str, str]:
        return (self.primary_ordering_column, self.tie_break_column)


def build_visit_occurrence_unit_rule(
    config: Mapping[str, Any],
) -> VisitOccurrenceUnitRule | None:
    """Build the CS-D9 case rule from an already normalized configuration, if it is configured."""
    block = config.get("visit_occurrence_unit_rule")
    if block is None:
        return None
    if not isinstance(block, Mapping):
        raise ValueError("CARE_SITE visit_occurrence_unit_rule must be an object")
    reference = block.get("require_target_reference") or {}
    ordering = block.get("ordering") or []
    if len(ordering) != 2:
        raise ValueError("CARE_SITE visit_occurrence_unit_rule needs a two-column ordering")
    return VisitOccurrenceUnitRule(
        rule_id=str(block["id"]),
        target_table=str(block["target_table"]),
        target_column=str(block["target_column"]),
        case_table=str(block["case_table"]),
        attendance_table=str(block["attendance_table"]),
        case_key=str(block["case_key"]),
        attendance_case_key=str(block["attendance_case_key"]),
        attendance_unique_key=str(block["attendance_unique_key"]),
        unit_column=str(block["unit_column"]),
        primary_ordering_column=str(ordering[0]["column"]),
        tie_break_column=str(ordering[1]["column"]),
        require_signed_32_bit_integer=bool(block["require_signed_32_bit_integer"]),
        require_positive_unit_id=bool(block["require_positive_unit_id"]),
        reference_table=str(reference.get("table") or ""),
        reference_column=str(reference.get("column") or ""),
        no_valid_unit_action=str(block["no_valid_unit_action"]),
        decision_scope=str(block.get("decision_scope") or ""),
        scope_limitation=str(block.get("scope_limitation") or ""),
    )


def describe_care_site_mapping_blockers(
    config: Mapping[str, Any],) -> dict[str, Any]:
    """Report why CARE_SITE concepts cannot be applied yet, without touching a database."""
    registry: LocalMappingRegistry | None = config.get("mapping_registry")
    mappings = registry.mappings if registry is not None else ()
    approval = config.get("approval") or {}
    status = str(approval.get("status") or "pending").casefold()

    blockers: list[str] = []
    if status != "approved":
        blockers.append("approval_pending")

    for field in config.get("source_fields") or ():
        binding = field.get("resolved_binding") or {}
        if binding.get("status") != "verified":
            blockers.append(f"catalog_binding_not_verified:{field['source_field']}")
            blockers.extend(
                f"{finding}:{field['source_field']}"
                for finding in binding.get("blocking_findings") or ()
            )

    for candidate in config.get("pending_target_candidates") or ():
        if candidate.get("target_concept_id") is not None:
            blockers.append(
                f"pending_candidate_carries_target:{candidate.get('target_column')}"
            )
        blockers.extend(
            f"{blocker}:{candidate.get('target_column')}"
            for blocker in candidate.get("blockers") or ()
        )

    approved_mappings = sum(1 for mapping in mappings if mapping.approval_status == "approved")
    level_rules = config.get("care_site_level_rules") or {}
    column_defaults = list(config.get("column_defaults") or ())
    policy = config.get("unit_reference_policy")
    closure = config.get("closure")
    case_rule = config.get("visit_occurrence_unit_rule")
    return {
        "pipeline": config.get("pipeline"),
        "config_version": config.get("version"),
        "decision_reference": approval.get("decision_reference"),
        "dossier": approval.get("dossier"),
        "approval_status": status,
        "identity_mapping_status": (config.get("identity_mapping") or {}).get("status"),
        "identity_applied_by_pipeline": bool(
            (config.get("identity_mapping") or {}).get("applied_by_pipeline")
        ),
        "configured_mappings": len(mappings),
        "approved_mappings": approved_mappings,
        "configured_target_concepts": len(config.get("target_concepts") or ()),
        "pending_target_candidates": len(config.get("pending_target_candidates") or ()),
        "decided_column_defaults": [
            f"{entry['target_column']}={entry['default_concept_id']} ({entry['decision_reference']})"
            for entry in column_defaults
        ],
        "level_rule_decision": (
            f"{level_rules['decision']['id']}:{level_rules['default_rule']}"
            if isinstance(level_rules.get("decision"), Mapping)
            else None
        ),
        "visit_occurrence_unit_rule": (
            {
                "id": case_rule.get("id"),
                "target": f"{case_rule.get('target_table')}.{case_rule.get('target_column')}",
                "unit_column": case_rule.get("unit_column"),
                "ordering": [
                    str(entry.get("column")) for entry in case_rule.get("ordering") or ()
                ],
                "no_valid_unit_action": case_rule.get("no_valid_unit_action"),
                "changes_approval_status": bool(case_rule.get("changes_approval_status")),
            }
            if isinstance(case_rule, Mapping)
            else None
        ),
        "decision_register": [
            {
                "id": entry.get("id"),
                "decision": entry.get("decision"),
                "reviewed_by": entry.get("reviewed_by"),
                "reviewed_at": entry.get("reviewed_at"),
                "changes_approval_status": bool(entry.get("changes_approval_status")),
            }
            for entry in config.get("decision_register") or ()
        ],
        "orgatype_concept_mappings_approved": approved_mappings,
        "unit_reference_policy": (
            {
                "id": policy.get("id"),
                "allows_expired_units": policy.get("allows_expired_units"),
                "allows_inactive_named_units": policy.get("allows_inactive_named_units"),
                "requires_identity_verification": policy.get("requires_identity_verification"),
            }
            if isinstance(policy, Mapping)
            else None
        ),
        "prepared_changes": [
            {
                "id": entry.get("id"),
                "target": entry.get("target"),
                "decided_by": entry.get("decided_by"),
                "decided_on": entry.get("decided_on"),
                "execution_authorised": entry.get("execution_authorised"),
            }
            for entry in config.get("prepared_changes") or ()
        ],
        "closure": (
            {
                "status": closure.get("status"),
                "closed_on": closure.get("closed_on"),
                "decided_by": closure.get("decided_by"),
                "no_loader_by_decision": closure.get("no_loader_by_decision"),
                "required_checks": list(closure.get("required_checks") or ()),
                "explicitly_still_open": list(closure.get("explicitly_still_open") or ()),
            }
            if isinstance(closure, Mapping)
            else None
        ),
        "terminology_activatable": not blockers,
        "blockers": blockers,
        # a decided question stays in the file for audit but must not read as still open
        "open_decisions": [
            str(decision.get("id"))
            for decision in config.get("open_decisions") or ()
            if str(decision.get("status") or "").casefold() == "open"
        ],
        "decided_questions": [
            f"{decision.get('id')}:{decision.get('status')}"
            for decision in config.get("open_decisions") or ()
            if str(decision.get("status") or "").casefold() != "open"
        ],
        "cdm_deviations": [
            str(deviation.get("column")) for deviation in config.get("cdm_deviations") or ()
        ],
    }


def validate_care_site_target_concepts(
    config: Mapping[str, Any],
    concept_lookup: Any,
    vocabulary_repository: Any | None = None,
    *,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Check every configured CARE_SITE concept against the installed vocabulary.

    With the shipped configuration there is no concept to check; the function still reports the
    measured state of the Place of Service vocabulary so the blocker is an observation, not a claim.
    """
    as_of = as_of_date or date.today()
    target_concepts = list(config.get("target_concepts") or ())
    issues: dict[int, list[str]] = {}
    found = 0
    for entry in target_concepts:
        concept_id = int(entry["concept_id"])
        concept = concept_lookup.lookup_by_id(concept_id)
        entry_issues: list[str] = []
        if concept is None:
            entry_issues.append("concept_not_found")
        else:
            found += 1
            if concept.invalid_reason is not None:
                entry_issues.append("concept_invalid")
            if entry.get("domain_id") and concept.domain_id != entry["domain_id"]:
                entry_issues.append("domain_mismatch")
            if entry.get("vocabulary_id") and concept.vocabulary_id != entry["vocabulary_id"]:
                entry_issues.append("vocabulary_mismatch")
            if entry.get("requires_standard", True) and concept.standard_concept != "S":
                entry_issues.append("concept_not_standard")
            if concept.valid_start_date and concept.valid_start_date > as_of:
                entry_issues.append("concept_not_yet_valid")
            if concept.valid_end_date and concept.valid_end_date < as_of:
                entry_issues.append("concept_expired")
            repository = getattr(concept_lookup, "repository", None) or vocabulary_repository
            if repository is None:
                entry_issues.append("vocabulary_version_unverified")
            else:
                installed = repository.get_vocabulary_version(concept.vocabulary_id)
                if installed is None:
                    entry_issues.append("vocabulary_not_installed")
                elif installed != entry.get("vocabulary_version"):
                    entry_issues.append("vocabulary_version_mismatch")
        if entry_issues:
            issues[concept_id] = entry_issues

    installed_vocabulary: dict[str, str | None] = {}
    if vocabulary_repository is not None:
        installed_vocabulary[PLACE_OF_SERVICE_VOCABULARY_ID] = (
            vocabulary_repository.get_vocabulary_version(PLACE_OF_SERVICE_VOCABULARY_ID)
        )
    return {
        "checked": len(target_concepts),
        "found": found,
        "missing": len(target_concepts) - found,
        "invalid": len(issues),
        "issues": issues,
        "place_of_service_vocabulary_installed": bool(
            installed_vocabulary.get(PLACE_OF_SERVICE_VOCABULARY_ID)
        ),
        "installed_vocabulary_versions": installed_vocabulary,
    }


@dataclass(frozen=True)
class ResolvedCareSiteMapping:
    """What the CARE_SITE configuration resolves right now, and what it deliberately does not."""

    identity_source_system: str
    identity_status: str
    identity_columns: tuple[tuple[str, str], ...]
    level_rules: CareSiteLevelRules
    concept_by_orgatype: Mapping[int, int]
    place_of_service_concept_id: int | None
    place_of_service_column_default: int | None
    report: dict[str, Any]

    def as_report(self) -> dict[str, Any]:
        return dict(self.report)


def resolve_care_site_mapping(
    concept_lookup: Any | None = None,
    vocabulary_repository: Any | None = None,
    *,
    config: Mapping[str, Any] | None = None,
    as_of_date: date | None = None,
) -> ResolvedCareSiteMapping:
    """Resolve the CARE_SITE identity mapping and report the terminological blockers.

    A concept is only ever returned when the configuration is approved, the catalog binding is
    verified and the installed vocabulary confirms every target concept. Otherwise the concept map is
    empty and the blockers say why, so this can never degrade into a hardcoded concept id.
    """
    active_config = (
        normalize_care_site_mapping_config(config) if config is not None
        else load_care_site_mapping_config()
    )
    blockers = describe_care_site_mapping_blockers(active_config)
    vocabulary_report = (
        validate_care_site_target_concepts(
            active_config, concept_lookup, vocabulary_repository, as_of_date=as_of_date
        )
        if concept_lookup is not None
        else validate_care_site_target_concepts(
            active_config, _NullLookup(), vocabulary_repository, as_of_date=as_of_date
        )
    )
    if concept_lookup is None:
        # No database means nothing was confirmed, which is not the same as a failed check.
        blockers["blockers"].append("target_concepts_unverified_without_database")
    elif vocabulary_report["invalid"]:
        blockers["blockers"].append("target_concept_validation_failed")
    if (
        vocabulary_repository is not None
        and blockers["configured_mappings"]
        and not vocabulary_report["place_of_service_vocabulary_installed"]
    ):
        # Only an orgatype-to-concept mapping needs the Place of Service vocabulary. The not-mapped
        # sentinel of decision CS-D1 does not, so its absence is reported on that candidate instead.
        blockers["blockers"].append("place_of_service_vocabulary_not_installed")
    if concept_lookup is not None and not vocabulary_report["checked"]:
        blockers["blockers"].append("no_approved_target_concept_configured")

    column_default = active_config.get("column_default_by_target_column") or {}
    place_of_service_default = column_default.get(PLACE_OF_SERVICE_TARGET_FIELD)
    default_concept_id: int | None = None
    default_validated = False
    if place_of_service_default is not None:
        candidate_default = int(place_of_service_default["default_concept_id"])
        default_configured = any(
            int(entry["concept_id"]) == candidate_default
            for entry in active_config.get("target_concepts") or ()
        )
        if concept_lookup is not None and default_configured:
            default_validated = candidate_default not in vocabulary_report["issues"]
            if default_validated:
                default_concept_id = candidate_default
            else:
                blockers["blockers"].append(
                    f"column_default_not_confirmed:{PLACE_OF_SERVICE_TARGET_FIELD}"
                )

    concept_by_orgatype: dict[int, int] = {}
    if not blockers["blockers"]:
        registry: LocalMappingRegistry = active_config["mapping_registry"]
        for mapping in registry.mappings:
            if mapping.approval_status != "approved" or mapping.target_concept_id is None:
                continue
            if mapping.source_system != PLACE_OF_SERVICE_SOURCE_FIELD:
                continue
            concept_by_orgatype[int(mapping.source_code)] = int(mapping.target_concept_id)

    identity = active_config["identity_mapping"]
    level_rules = build_care_site_level_rules(active_config)
    identity_columns = tuple(
        (str(pair["target_column"]), str(pair["source_column"]))
        for pair in identity["column_pairs"]
        if pair.get("source_column")
    )
    type_like = next(
        (
            candidate
            for candidate in active_config.get("pending_target_candidates") or ()
            if candidate.get("target_column") == PLACE_OF_SERVICE_TARGET_FIELD
        ),
        None,
    )
    report = {
        "resolved_from": "local_mapping_config",
        "config_version": active_config.get("version"),
        "identity_source_system": CARE_SITE_IDENTITY_SOURCE_SYSTEM,
        "identity_status": identity["status"],
        "identity_columns": dict(identity_columns),
        "identity_applied_by_pipeline": bool(identity["applied_by_pipeline"]),
        "level_rules": {
            "default_rule": level_rules.default_rule,
            "rules": {name: list(levels) for name, levels in level_rules.rules.items()},
            "candidate_unit_levels": list(level_rules.candidate_unit_levels),
            "source_table": level_rules.source_table,
        },
        "concepts_applied": bool(concept_by_orgatype),
        "place_of_service_concept_id_by_orgatype": dict(concept_by_orgatype),
        "place_of_service_pending": type_like is not None,
        "place_of_service_column_default": {
            "concept_id": default_concept_id,
            "decision_reference": (
                place_of_service_default.get("decision_reference")
                if place_of_service_default is not None
                else None
            ),
            "decided_on": (
                place_of_service_default.get("decided_on")
                if place_of_service_default is not None
                else None
            ),
            "clinical_meaning": False,
            "confirmed_against_installed_vocabulary": default_validated,
        }
        if place_of_service_default is not None
        else None,
        "terminology_activatable": blockers["terminology_activatable"],
        "blockers": list(blockers["blockers"]),
        "open_decisions": list(blockers["open_decisions"]),
        "decided_questions": list(blockers["decided_questions"]),
        "decision_register": list(blockers["decision_register"]),
        "unit_reference_policy": blockers["unit_reference_policy"],
        "prepared_changes": list(blockers["prepared_changes"]),
        "closure": blockers["closure"],
        "visit_occurrence_unit_rule": blockers["visit_occurrence_unit_rule"],
        "orgatype_concept_mappings_approved": blockers["orgatype_concept_mappings_approved"],
        "scope_limitation": (
            (active_config.get("decision_register") or [{}])[0].get("scope_limitation")
            if active_config.get("decision_register")
            else None
        ),
        "cdm_deviations": list(blockers["cdm_deviations"]),
        "vocabulary_verification": vocabulary_report,
        "approval_gate_bypassed": False,
    }
    return ResolvedCareSiteMapping(
        identity_source_system=CARE_SITE_IDENTITY_SOURCE_SYSTEM,
        identity_status=str(identity["status"]),
        identity_columns=identity_columns,
        level_rules=level_rules,
        concept_by_orgatype=concept_by_orgatype,
        place_of_service_concept_id=None,
        place_of_service_column_default=default_concept_id,
        report=report,
    )


class _NullLookup:
    """Lookup stub for the offline path; it can never confirm a concept."""

    def lookup_by_id(self, concept_id: int, vocabulary_id: str | None = None) -> None:
        return None
