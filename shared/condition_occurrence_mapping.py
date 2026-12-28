"""CONDITION_OCCURRENCE mapping adapter: registry, approval gate, code resolution, version policy.

This module is the Phase 3 wiring between the shared vocabulary engine (``ConceptMapper``,
``ConceptLookup``, ``VocabularyRepository``, ``LocalMappingRegistry`` via
``ConditionConceptAnalyzer``) and the CONDITION transformer. It adds no second mapping engine and it
never chooses a concept on its own:

* the analyzer states what the installed ``ICD10GM`` vocabulary can resolve per
  ``(diagnosis_code, catalog_version_id)`` pair; ambiguous targets are reported, never selected;
* the approval gate in ``mappings/condition_occurrence_mapping.json`` decides whether any concept
  may leave the adapter at all. While the dossier signature block (section 10) is unsigned the
  configuration stays ``approval.status = "pending"`` and ``resolve_approved_condition_concepts``
  refuses - a pending mapping is never auto-approved and no reviewer identity is ever defaulted;
* CD-D6 is enforced twice: resolution runs only against the installed ``ICD10GM 2026`` (analyzer
  side, single vocabulary) and an identical code string never proves historical compatibility - a
  catalog version may only feed a load once it is confirmed in the configuration's
  ``version_compatibility`` block (or the reviewer's section 10 text).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
import json
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from shared.condition_deduplication import deduplication_decision
from shared.condition_mapping_analysis import (
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_MAPS_TO_MISSING,
    CODE_STATE_MAPS_TO_NOT_VALID,
    CODE_STATE_SOURCE_INVALID,
    CODE_STATE_SOURCE_OUTSIDE_VALIDITY,
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_TARGET_INVALID,
    CODE_STATE_TARGET_NOT_STANDARD,
    CODE_STATE_TARGET_WRONG_DOMAIN,
    CONDITION_MAPPING_FILENAME,
    ICD10GM_VOCABULARY_ID,
    OPEN_CONDITION_DECISIONS,
    ConditionCodeClassification,
    ConditionConceptAnalyzer,
)
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.vocabulary_repository import VocabularyRepository


DEFAULT_CONDITION_MAPPING_PATH = (
    Path(__file__).resolve().parents[1] / "mappings" / CONDITION_MAPPING_FILENAME
)

CONDITION_TYPE_CONCEPT_ROLE = "condition_type_concept_id"
TYPE_CONCEPT_VOCABULARY_ID = "Condition Type"
TYPE_CONCEPT_CLASS_ID = "Condition Type"
TYPE_CONCEPT_DOMAIN_ID = "Type Concept"
FORBIDDEN_INHERITED_TYPE_CONCEPT_ID = 32817
NO_MATCHING_CONCEPT_ID = 0

CONCEPT_STATE_GATE_CLOSED = "approval_gate_closed_no_concept_applied"
CONCEPT_STATE_APPLIED = "unique_standard_condition_target_applied"
CONCEPT_STATE_NO_MATCHING = "no_matching_concept_pending_review"
CONCEPT_STATE_EXCLUDED = "excluded_by_cd_d4_not_loaded"
CONCEPT_STATE_TITLE_GATE_HELD = "held_by_title_gate_cd_d6a"

COMPATIBILITY_CONFIRMED = "catalog_version_confirmed"
COMPATIBILITY_PENDING = "catalog_version_pending_confirmation"
COMPATIBILITY_MISSING_VERSION = "catalog_version_missing_on_row"
COMPATIBILITY_PAIR_CONFIRMED = "catalog_version_pair_confirmed_by_code"
COMPATIBILITY_PAIR_TARGET_DRIFT = "pair_confirmation_target_changed_fail_closed"

# Historical code confirmations (dossier section 17.5, prepared 2026-12-22): a code-level entry
# releases exactly one (diagnosis_code, catalog_version_id) pair of an otherwise UNCONFIRMED
# version. Entries are inert until a named reviewer signs them; presence of the block is never a
# release, the version itself stays pending, and every run re-measures title state plus target.
HISTORICAL_CONFIRMATION_BLOCK = "historical_code_confirmations"
HISTORICAL_ENTRY_APPROVAL_STATUSES = ("pending", "approved")


class HistoricalCodeConfirmation:
    """One signed-or-pending code-pair confirmation record (section 17.5 draft contract)."""

    __slots__ = (
        "diagnosis_code",
        "catalog_version_id",
        "target_concept_id",
        "reference_catalog_version_id",
        "title_state_vs_reference",
        "title_state_measured_at",
        "title_state_report",
        "approval_status",
        "reviewed_by",
        "reviewed_at",
        "decision_scope",
        "scope_limitation",
        "provenance",
    )

    def __init__(
        self,
        *,
        diagnosis_code: str,
        catalog_version_id: int,
        target_concept_id: int,
        reference_catalog_version_id: int,
        title_state_vs_reference: str,
        title_state_measured_at: str,
        title_state_report: str,
        approval_status: str,
        reviewed_by: str | None,
        reviewed_at: str | None,
        decision_scope: str,
        scope_limitation: str,
        provenance: str | None = None,
    ) -> None:
        self.diagnosis_code = str(diagnosis_code)
        self.catalog_version_id = int(catalog_version_id)
        self.target_concept_id = int(target_concept_id)
        self.reference_catalog_version_id = int(reference_catalog_version_id)
        self.title_state_vs_reference = str(title_state_vs_reference)
        self.title_state_measured_at = str(title_state_measured_at)
        self.title_state_report = str(title_state_report)
        self.approval_status = str(approval_status)
        self.reviewed_by = reviewed_by
        self.reviewed_at = reviewed_at
        self.decision_scope = str(decision_scope)
        self.scope_limitation = str(scope_limitation)
        self.provenance = provenance

    @property
    def key(self) -> tuple[str, int]:
        return (self.diagnosis_code, self.catalog_version_id)

    @property
    def active(self) -> bool:
        return self.approval_status == "approved"


def _historical_entry_problems(
    entry: Mapping[str, Any], index: int, confirmed_versions: set[int], reference_id: int | None
) -> list[str]:
    problems: list[str] = []
    prefix = f"historical_code_confirmations:entry_{index}"
    code = str(entry.get("diagnosis_code") or "").strip()
    if not code:
        problems.append(f"{prefix}:diagnosis_code_missing")
    version = entry.get("catalog_version_id")
    if not isinstance(version, int) or isinstance(version, bool) or version <= 0:
        problems.append(f"{prefix}:catalog_version_id_invalid")
        version = None
    elif version in confirmed_versions:
        problems.append(f"{prefix}:covers_globally_confirmed_version_{version}")
    target = entry.get("target_concept_id")
    if not isinstance(target, int) or isinstance(target, bool) or target <= 0:
        problems.append(f"{prefix}:target_concept_id_invalid")
    reference = entry.get("reference_catalog_version_id")
    if not isinstance(reference, int) or isinstance(reference, bool) or reference <= 0:
        problems.append(f"{prefix}:reference_catalog_version_id_invalid")
    elif reference_id is not None and reference != reference_id:
        problems.append(f"{prefix}:reference_does_not_match_title_gate")
    for field_name in ("title_state_vs_reference", "title_state_measured_at", "title_state_report"):
        if not str(entry.get(field_name) or "").strip():
            problems.append(f"{prefix}:{field_name}_missing")
    status = str(entry.get("approval_status") or "")
    if status not in HISTORICAL_ENTRY_APPROVAL_STATUSES:
        problems.append(f"{prefix}:approval_status_invalid")
    for field_name in ("decision_scope", "scope_limitation"):
        if not str(entry.get(field_name) or "").strip():
            problems.append(f"{prefix}:{field_name}_missing")
    if status == "approved":
        if not str(entry.get("reviewed_by") or "").strip():
            problems.append(f"{prefix}:approved_without_reviewer_identity")
        reviewed_at = str(entry.get("reviewed_at") or "").strip()
        if not reviewed_at:
            problems.append(f"{prefix}:approved_without_reviewed_at")
        else:
            try:
                date.fromisoformat(reviewed_at[:10])
            except ValueError:
                problems.append(f"{prefix}:reviewed_at_not_iso")
    return problems


def historical_confirmation_problems(config: Mapping[str, Any]) -> list[str]:
    """Contract-check the section 17.5 block. An absent block is valid and inert."""
    block = config.get(HISTORICAL_CONFIRMATION_BLOCK)
    if block is None:
        return []
    if not isinstance(block, dict):
        return [f"{HISTORICAL_CONFIRMATION_BLOCK}:block_must_be_object"]
    version_block = config.get("version_compatibility") or {}
    confirmed_versions = {
        int(value) for value in (version_block.get("confirmed_catalog_version_ids") or [])
    }
    gate = version_block.get("title_gate")
    gate_view = gate if isinstance(gate, dict) else {}
    raw_reference = gate_view.get("reference_catalog_version_id", block.get("reference_catalog_version_id"))
    reference_id = (
        raw_reference if isinstance(raw_reference, int) and not isinstance(raw_reference, bool) else None
    )
    entries = block.get("entries")
    if not isinstance(entries, list):
        return [f"{HISTORICAL_CONFIRMATION_BLOCK}:entries_must_be_array"]
    problems: list[str] = []
    seen: set[tuple[str, int]] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            problems.append(f"{HISTORICAL_CONFIRMATION_BLOCK}:entry_{index}_not_an_object")
            continue
        problems.extend(
            _historical_entry_problems(entry, index, confirmed_versions, reference_id)
        )
        code = str(entry.get("diagnosis_code") or "").strip()
        version = entry.get("catalog_version_id")
        if code and isinstance(version, int) and not isinstance(version, bool):
            key = (code, int(version))
            if key in seen:
                problems.append(f"historical_code_confirmations:duplicate_pair_{code}_{version}")
            seen.add(key)
    return problems


def active_historical_pair_confirmations(
    config: Mapping[str, Any],
) -> dict[tuple[str, int], HistoricalCodeConfirmation]:
    """Parse the block into ACTIVE (approved + fully signed) pair confirmations only.

    Pending entries are returned nowhere: the resolver, the transformer rules and every loader
    only ever see approved, signed records, and the caller must first pass
    ``historical_confirmation_problems`` - parsing alone grants nothing.
    """
    problems = historical_confirmation_problems(config)
    if problems:
        raise ValueError(
            "CONDITION historical_code_confirmations is invalid: " + "; ".join(problems)
            + "; pending confirmations are never auto-approved"
        )
    block = config.get(HISTORICAL_CONFIRMATION_BLOCK)
    if not isinstance(block, dict):
        return {}
    active: dict[tuple[str, int], HistoricalCodeConfirmation] = {}
    for entry in block.get("entries") or []:
        confirmation = HistoricalCodeConfirmation(
            diagnosis_code=str(entry.get("diagnosis_code")),
            catalog_version_id=int(entry.get("catalog_version_id")),
            target_concept_id=int(entry.get("target_concept_id")),
            reference_catalog_version_id=int(entry.get("reference_catalog_version_id")),
            title_state_vs_reference=str(entry.get("title_state_vs_reference")),
            title_state_measured_at=str(entry.get("title_state_measured_at")),
            title_state_report=str(entry.get("title_state_report")),
            approval_status=str(entry.get("approval_status")),
            reviewed_by=entry.get("reviewed_by"),
            reviewed_at=entry.get("reviewed_at"),
            decision_scope=str(entry.get("decision_scope")),
            scope_limitation=str(entry.get("scope_limitation")),
            provenance=entry.get("provenance"),
        )
        if confirmation.active:
            active[confirmation.key] = confirmation
    return active


def historical_confirmation_summary(config: Mapping[str, Any]) -> dict[str, Any]:
    """Aggregate view of the section 17.5 block without naming a single code."""
    block = config.get(HISTORICAL_CONFIRMATION_BLOCK)
    if not isinstance(block, dict):
        return {"present": False, "entries": 0, "approved": 0, "pending": 0}
    entries = block.get("entries") or []
    approved = sum(1 for entry in entries if str(entry.get("approval_status")) == "approved")
    return {
        "present": True,
        "status": str(block.get("status") or ""),
        "entries": len(entries),
        "approved": approved,
        "pending": len(entries) - approved,
        "reference_catalog_version_id": block.get("reference_catalog_version_id"),
    }

# Stage A title gate (dossier section 10.1, confirmed 2026-12-22 by Egor Porotikov): a confirmed
# historical catalog version may only apply concepts for codes whose catalog title is unchanged
# against the reference catalog. The gate is mandatory whenever a non-reference version is
# confirmed, and TITLE_GATE_UNKNOWN fails closed - a pair without a measured state is never
# auto-mapped.
TITLE_GATE_MODE = "unchanged_vs_reference_catalog"
TITLE_STATE_UNCHANGED = "unchanged"
TITLE_STATE_CHANGED = "changed"
TITLE_STATE_REMOVED = "removed"
TITLE_STATE_UNKNOWN = "unknown"
TITLE_GATE_PENDING_REASON = "code_changed_or_removed_vs_reference_cd_d6a"

CONCEPT_RULE_STATES = (
    CONCEPT_STATE_GATE_CLOSED,
    CONCEPT_STATE_APPLIED,
    CONCEPT_STATE_NO_MATCHING,
    CONCEPT_STATE_EXCLUDED,
    CONCEPT_STATE_TITLE_GATE_HELD,
)

CODE_STATES_TREATED_AS_EXCLUSION = (
    CODE_STATE_TARGET_WRONG_DOMAIN,
    CODE_STATE_SOURCE_INVALID,
    CODE_STATE_SOURCE_OUTSIDE_VALIDITY,
)
CODE_STATES_TREATED_AS_NO_MATCHING = (
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_MAPS_TO_MISSING,
    CODE_STATE_MAPS_TO_NOT_VALID,
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_TARGET_INVALID,
    CODE_STATE_TARGET_NOT_STANDARD,
)

DAGGER_SUFFIXES = ("*", "-")

DAGGER_ACTIVATION_ENABLED = "enabled"


def load_condition_mapping_config(
    path: str | Path = DEFAULT_CONDITION_MAPPING_PATH,
) -> dict[str, Any]:
    """Load and strictly validate the CONDITION mapping configuration.

    Parsing refuses states the adapter cannot honour: a missing rule among CD-D1 ... CD-D12, a
    registry record outside ``pending`` without reviewer identity (that check lives in
    ``LocalMappingRegistry`` itself), an approval block that claims ``approved`` without signer, or
    a concept role that does not point at the type-concept vocabulary.
    """
    with Path(path).open(encoding="utf-8") as config_file:
        config = json.load(config_file)
    if not isinstance(config, dict):
        raise ValueError("CONDITION mapping configuration must be an object")
    required = (
        "version",
        "approval",
        "terminology_activatable",
        "installed_vocabulary",
        "condition_source_value_format",
        "proposed_rules",
        "concept_roles",
        "target_concepts",
        "mappings",
        "version_compatibility",
    )
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(
            "CONDITION mapping configuration is missing fields: " + ", ".join(missing)
        )
    approval = config["approval"]
    if not isinstance(approval, dict) or approval.get("status") not in ("pending", "approved"):
        raise ValueError("CONDITION mapping approval.status must be pending or approved")
    if approval["status"] == "approved":
        if not str(approval.get("signed_by") or "").strip():
            raise ValueError(
                "CONDITION mapping approval.status approved requires a signed_by reviewer identity"
            )
        if not str(approval.get("signed_at") or "").strip():
            raise ValueError("CONDITION mapping approval.status approved requires a signed_at date")
    rules = config["proposed_rules"]
    if not isinstance(rules, list):
        raise ValueError("CONDITION proposed_rules must be an array")
    rule_ids = [str(entry.get("cd")) for entry in rules if isinstance(entry, dict)]
    if sorted(rule_ids) != sorted(OPEN_CONDITION_DECISIONS):
        raise ValueError(
            "CONDITION proposed_rules must carry exactly one entry per decision CD-D1 ... CD-D12"
        )
    registry = LocalMappingRegistry.from_records(config["mappings"])
    # CD-D13 (dossier §24, signed 2026-12-23): an absent block keeps the rule inert; a present
    # block is validated here so a drifted chain or an unsigned "approved" refuses the config.
    deduplication_decision(config)
    roles = config["concept_roles"]
    if not isinstance(roles, dict) or CONDITION_TYPE_CONCEPT_ROLE not in roles:
        raise ValueError(
            f"CONDITION mapping configuration must define the {CONDITION_TYPE_CONCEPT_ROLE} role"
        )
    role = roles[CONDITION_TYPE_CONCEPT_ROLE]
    if role.get("match") != "single_code" or role.get("source_system") != (
        "ORBIS.condition_occurrence.condition_type_concept"
    ):
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE} must match one reviewed proposal code")
    if role.get("required_vocabulary_id") != TYPE_CONCEPT_VOCABULARY_ID or role.get(
        "required_concept_class_id"
    ) != TYPE_CONCEPT_CLASS_ID:
        raise ValueError(
            f"{CONDITION_TYPE_CONCEPT_ROLE} must require the '{TYPE_CONCEPT_VOCABULARY_ID}' "
            "vocabulary and concept class (measured 2026-12-22)"
        )
    if not str(config["condition_source_value_format"]).count("{diagnosis_code}") == 1:
        raise ValueError("condition_source_value_format must contain exactly one {diagnosis_code}")
    gate_problems = _title_gate_problems(config["version_compatibility"])
    if gate_problems:
        raise ValueError(
            "CONDITION mapping version_compatibility is invalid: " + "; ".join(gate_problems)
        )
    confirmation_problems = historical_confirmation_problems(config)
    if confirmation_problems:
        raise ValueError(
            "CONDITION mapping historical_code_confirmations is invalid: "
            + "; ".join(confirmation_problems)
        )
    return {
        **config,
        "mapping_registry": registry,
        "proposed_rule_by_cd": {str(entry.get("cd")): entry for entry in rules},
    }


@dataclass(frozen=True)
class ApprovedConditionConcepts:
    """A reviewed CONDITION type concept; never populated by default or from a constant."""

    condition_type_concept_id: int
    approved_by: str
    approved_at: str
    provenance: str
    vocabulary_pin: str

    def __post_init__(self) -> None:
        if not isinstance(self.condition_type_concept_id, int) or isinstance(
            self.condition_type_concept_id, bool
        ):
            raise ValueError("condition_type_concept_id must be an integer")
        if self.condition_type_concept_id == FORBIDDEN_INHERITED_TYPE_CONCEPT_ID:
            raise ValueError(
                "condition_type_concept_id must not inherit the VISIT type concept 32817 "
                "(dossier CD-D9); 32817 describes a visit, not diagnosis evidence"
            )
        if self.condition_type_concept_id <= 0:
            raise ValueError("condition_type_concept_id must be a positive integer")
        for name in ("approved_by", "approved_at", "provenance", "vocabulary_pin"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must not be empty")
        try:
            date.fromisoformat(self.approved_at)
        except ValueError as exc:
            raise ValueError("approved_at must be an ISO-format date") from exc


def _type_concept_record(config: Mapping[str, Any]) -> Any:
    role = config["concept_roles"][CONDITION_TYPE_CONCEPT_ROLE]
    resolution = config["mapping_registry"].resolve(
        role["source_system"], str(role["source_code"])
    )
    return resolution.candidates


def _title_gate_problems(version_block: Mapping[str, Any]) -> list[str]:
    """Validate the mandatory Stage A title gate (dossier section 10.1).

    Whenever a catalog version other than the reference is confirmed, a ``title_gate`` block is
    required, it must be mandatory, and its reference must itself be confirmed. A configuration
    that confirms historical versions without the gate is invalid on load - the gate is not a
    switchable option.
    """
    problems: list[str] = []
    confirmed = {int(value) for value in (version_block.get("confirmed_catalog_version_ids") or [])}
    gate = version_block.get("title_gate")
    if isinstance(gate, dict):
        if str(gate.get("mode")) != TITLE_GATE_MODE:
            problems.append("version_compatibility:title_gate_mode_invalid")
        if gate.get("mandatory") is not True:
            problems.append("version_compatibility:title_gate_must_be_mandatory")
        raw_reference = gate.get("reference_catalog_version_id")
        reference_id = (
            raw_reference if isinstance(raw_reference, int) and not isinstance(raw_reference, bool) else None
        )
        if reference_id is None:
            problems.append("version_compatibility:title_gate_reference_missing")
        elif confirmed and reference_id not in confirmed:
            problems.append("version_compatibility:title_gate_reference_not_confirmed")
    elif len(confirmed) > 1:
        problems.append(
            "version_compatibility:title_gate_required_for_confirmed_versions("
            + ",".join(str(value) for value in sorted(confirmed))
            + ")"
        )
    return problems


def describe_condition_adapter_blockers(config: Mapping[str, Any]) -> dict[str, Any]:
    """Report, without approving anything, why no CONDITION concept rules can be built yet."""
    blockers: list[str] = []
    approval = config["approval"]
    if approval.get("status") != "approved":
        blockers.append("approval:cd_decisions_pending_in_dossier_section_10")
    candidates = _type_concept_record(config)
    label = CONDITION_TYPE_CONCEPT_ROLE
    if not candidates:
        blockers.append(f"{label}:proposal_record_missing")
    elif len(candidates) > 1:
        blockers.append(f"{label}:proposal_record_ambiguous")
    else:
        mapping = candidates[0]
        if mapping.approval_status != "approved":
            blockers.append(f"{label}:proposal_not_approved")
        if not mapping.reviewed_by or not mapping.reviewed_at:
            blockers.append(f"{label}:reviewer_identity_missing")
        if mapping.target_concept_id is None:
            blockers.append(f"{label}:target_concept_missing")
        if mapping.target_concept_id == FORBIDDEN_INHERITED_TYPE_CONCEPT_ID:
            blockers.append(f"{label}:forbidden_visit_type_concept")
    open_rules = sorted(
        cd for cd, entry in config["proposed_rule_by_cd"].items()
        if str(entry.get("approval_status")) != "approved"
    )
    if open_rules:
        blockers.append("proposed_rules:open(" + ", ".join(open_rules) + ")")
    confirmed_versions = list(
        config["version_compatibility"].get("confirmed_catalog_version_ids") or []
    )
    pending_versions = list(
        config["version_compatibility"].get("pending_catalog_version_ids") or []
    )
    if pending_versions and not confirmed_versions:
        blockers.append(
            "version_compatibility:no_catalog_version_confirmed(pending="
            + str(len(pending_versions))
            + ")"
        )
    blockers.extend(_title_gate_problems(config["version_compatibility"]))
    blockers.extend(historical_confirmation_problems(config))
    if not config.get("terminology_activatable"):
        blockers.append("status:terminology_not_activatable_reviewer_flag_missing")
    approved_codes = [
        mapping for mapping in config["mapping_registry"].mappings
        if mapping.approval_status == "approved"
        and mapping.source_system != config["concept_roles"][CONDITION_TYPE_CONCEPT_ROLE]["source_system"]
    ]
    if approved_codes and approval.get("status") != "approved":
        blockers.append("code_mappings:approved_without_pipeline_approval")
    return {"activatable": not blockers, "blockers": sorted(set(blockers))}


def condition_mapping_overview(config: Mapping[str, Any]) -> dict[str, Any]:
    """Aggregate, identifier-free view of the shipped configuration state."""
    records = config["mapping_registry"].mappings
    gate = config["version_compatibility"].get("title_gate")
    gate_view = gate if isinstance(gate, dict) else {}
    reference = gate_view.get("reference_catalog_version_id")
    confirmed_ids = sorted(
        int(v) for v in (config["version_compatibility"].get("confirmed_catalog_version_ids") or [])
    )
    return {
        "version": config.get("version"),
        "approval_status": config["approval"].get("status"),
        "terminology_activatable": bool(config.get("terminology_activatable")),
        "installed_icd10gm": config["installed_vocabulary"].get("icd10gm"),
        "proposed_rules": {
            "total": len(config["proposed_rule_by_cd"]),
            "pending": sum(
                1
                for entry in config["proposed_rule_by_cd"].values()
                if str(entry.get("approval_status")) != "approved"
            ),
        },
        "registry_records": {
            "total": len(records),
            "approved": sum(1 for r in records if r.approval_status == "approved"),
            "pending": sum(1 for r in records if r.approval_status == "pending"),
        },
        "version_compatibility": {
            "mode": config["version_compatibility"].get("mode"),
            "confirmed": len(config["version_compatibility"].get("confirmed_catalog_version_ids") or []),
            "pending": len(config["version_compatibility"].get("pending_catalog_version_ids") or []),
            "historical_code_confirmations": historical_confirmation_summary(config),
            "title_gate": {
                "mode": gate_view.get("mode"),
                "mandatory": gate_view.get("mandatory") is True,
                "reference_catalog_version_id": reference,
                "bound_historical_versions": [v for v in confirmed_ids if v != reference],
            },
        },
        "adapter": describe_condition_adapter_blockers(config),
    }


def _installed_concept_class(concept_id: int, concept: Any, concept_lookup: Any) -> str:
    """Read the concept class from the installed table.

    The shared ``Concept`` model deliberately carries no ``concept_class_id``; the CONDITION gate
    still requires it (measured 2026-12-22: 32020 lives in concept class ``Condition Type``). A
    lookup that already provides the attribute (tests, richer callers) is trusted; otherwise the
    adapter reads exactly one column through a read-only connection.
    """
    provided = getattr(concept, "concept_class_id", None)
    if provided is not None:
        return str(provided)
    repository = getattr(concept_lookup, "repository", None)
    engine = getattr(repository, "engine", None)
    schema = getattr(repository, "schema", None)
    if engine is None or schema is None:
        raise ValueError(
            f"{CONDITION_TYPE_CONCEPT_ROLE}: concept class cannot be verified without the installed concept table"
        )
    from sqlalchemy import select

    from extract.postgres_utils import read_only_connection
    from shared.table_reflection import reflected_table

    with read_only_connection(engine) as connection:
        concept_table = reflected_table(connection, schema, "concept")
        row = connection.execute(
            select(concept_table.c.concept_class_id).where(
                concept_table.c.concept_id == int(concept_id)
            )
        ).first()
    if row is None:
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept is missing from the vocabulary")
    return str(row[0])


def _verify_installed_type_concept(
    concept_id: int,
    role: Mapping[str, Any],
    pin: str,
    concept_lookup: Any,
    as_of: date,
) -> None:
    concept = concept_lookup.lookup_by_id(concept_id)
    if concept is None:
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept is missing from the vocabulary")
    if concept.domain_id != role.get("required_domain", TYPE_CONCEPT_DOMAIN_ID):
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept has the wrong domain")
    if concept.vocabulary_id != role.get("required_vocabulary_id"):
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept is in the wrong vocabulary")
    if _installed_concept_class(concept_id, concept, concept_lookup) != role.get(
        "required_concept_class_id"
    ):
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept has the wrong concept class")
    if concept.invalid_reason is not None:
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept is invalid")
    if not (
        concept.valid_start_date is not None
        and concept.valid_end_date is not None
        and concept.valid_start_date <= as_of <= concept.valid_end_date
    ):
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept is outside its validity dates")
    if role.get("requires_standard") is True and concept.standard_concept != "S":
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: target concept is not a standard concept")
    installed_version = concept_lookup.repository.get_vocabulary_version(concept.vocabulary_id)
    pin_is_unversioned = pin.strip().startswith(f"{concept.vocabulary_id} unversioned")
    if installed_version is None:
        if not pin_is_unversioned:
            raise ValueError(
                f"{CONDITION_TYPE_CONCEPT_ROLE}: installed vocabulary carries no version string but "
                "the registry pin claims one"
            )
    elif installed_version != pin:
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: installed vocabulary version does not match")


def resolve_approved_condition_concepts(
    engine: Engine | None,
    *,
    config: Mapping[str, Any] | None = None,
    target_schema: str = "dev_omop",
    concept_lookup: Any | None = None,
    as_of_date: date | None = None,
) -> ApprovedConditionConcepts:
    """Build the loadable CONDITION concept decision from registry plus installed vocabulary only.

    Read-only. Every pending, unreviewed, ambiguous or unverified state raises, so an approved run
    can never degrade into an inferred concept id, and the VISIT type concept 32817 is refused by
    the ``ApprovedConditionConcepts`` dataclass itself.
    """
    condition_config = dict(config) if config is not None else load_condition_mapping_config()
    blockers = describe_condition_adapter_blockers(condition_config)["blockers"]
    if blockers:
        raise ValueError(
            "CONDITION approval gate is closed: " + ", ".join(blockers)
            + "; pending mappings are never auto-approved"
        )
    if concept_lookup is None:
        if engine is None:
            raise ValueError("approved CONDITION mode requires an engine or a concept lookup")
        concept_lookup = ConceptLookup(VocabularyRepository(engine, schema=target_schema))
    role = condition_config["concept_roles"][CONDITION_TYPE_CONCEPT_ROLE]
    mapping = _type_concept_record(condition_config)[0]
    if mapping.approval_status != "approved":
        raise ValueError(f"{CONDITION_TYPE_CONCEPT_ROLE}: pending mappings are never resolved")
    as_of = as_of_date or date.fromisoformat(mapping.reviewed_at.strip()[:10])
    _verify_installed_type_concept(
        int(mapping.target_concept_id), role, mapping.vocabulary_version, concept_lookup, as_of
    )
    return ApprovedConditionConcepts(
        condition_type_concept_id=int(mapping.target_concept_id),
        approved_by=mapping.reviewed_by.strip(),
        approved_at=mapping.reviewed_at.strip()[:10],
        provenance=mapping.provenance.strip(),
        vocabulary_pin=mapping.vocabulary_version.strip(),
    )


class ConditionCodeResolver:
    """Resolve ``(diagnosis_code, catalog_version_id)`` pairs with a per-code vocabulary cache.

    The cache is measured per code because the installed vocabulary holds exactly one version
    (``ICD10GM 2026``); the pair identity - not the bare code - is what every report and every
    candidate row keeps, and ``catalog_version_id`` is required for a version-confirmed result.
    An identical code string from a historical catalog version is therefore never treated as
    2026-compatible just because the string matches (dossier CD-D6, section 12.2 item 3).
    """

    def __init__(
        self,
        analyzer: ConditionConceptAnalyzer,
        *,
        confirmed_catalog_version_ids: frozenset[int] | set[int] = frozenset(),
        pair_confirmations: Mapping[tuple[str, int], HistoricalCodeConfirmation] | None = None,
        as_of: date | None = None,
    ) -> None:
        self.analyzer = analyzer
        self.confirmed_catalog_version_ids = set(confirmed_catalog_version_ids)
        self.pair_confirmations = dict(pair_confirmations or {})
        self.as_of = as_of
        self._pair_cache: dict[tuple[str, int | None], "ConditionCodeResolution"] = {}
        self.cache_hits = 0
        self.resolutions: list[ConditionCodeResolution] = []

    @classmethod
    def from_config(
        cls,
        analyzer: ConditionConceptAnalyzer,
        config: Mapping[str, Any],
        *,
        as_of: date | None = None,
    ) -> "ConditionCodeResolver":
        return cls(
            analyzer,
            confirmed_catalog_version_ids=set(
                config["version_compatibility"].get("confirmed_catalog_version_ids") or []
            ),
            pair_confirmations=active_historical_pair_confirmations(config),
            as_of=as_of,
        )

    def resolve(self, diagnosis_code: str, catalog_version_id: int | None) -> "ConditionCodeResolution":
        code = str(diagnosis_code)
        version = None if catalog_version_id is None else int(catalog_version_id)
        key = (code, version)
        cached = self._pair_cache.get(key)
        if cached is not None:
            self.cache_hits += 1
            self.resolutions.append(cached)
            return cached
        classification = self.analyzer.classify(code, version)
        if version is None:
            compatibility = COMPATIBILITY_MISSING_VERSION
        elif version in self.confirmed_catalog_version_ids:
            compatibility = COMPATIBILITY_CONFIRMED
        else:
            confirmation = self.pair_confirmations.get((code, version))
            if confirmation is None:
                compatibility = COMPATIBILITY_PENDING
            elif (
                classification.state == CODE_STATE_MAPPED_UNIQUE
                and classification.target_concept_id is not None
                and int(classification.target_concept_id) == confirmation.target_concept_id
            ):
                compatibility = COMPATIBILITY_PAIR_CONFIRMED
            else:
                compatibility = COMPATIBILITY_PAIR_TARGET_DRIFT
        resolution = ConditionCodeResolution(classification=classification, compatibility=compatibility)
        self._pair_cache[key] = resolution
        self.resolutions.append(resolution)
        return resolution

    def resolve_with_dagger_strip(
        self, diagnosis_code: str, catalog_version_id: int | None, *, enabled: bool = False
    ) -> "ConditionCodeResolution":
        """CD-D12: retry exactly one trailing ``*``/``-`` removal, and only when explicitly approved.

        Disabled by default; when ``enabled`` is false a code ending in ``*``/``-`` is resolved
        literally and stays unmapped if the literal code is absent.
        """
        resolution = self.resolve(diagnosis_code, catalog_version_id)
        if not enabled or resolution.classification.state != CODE_STATE_CODE_ABSENT:
            return resolution
        code = str(diagnosis_code)
        if not code.endswith(DAGGER_SUFFIXES):
            return resolution
        stripped = code[:-1]
        if not stripped or stripped.endswith(DAGGER_SUFFIXES):
            return resolution
        retry = self.resolve(stripped, catalog_version_id)
        if retry.classification.state == CODE_STATE_MAPPED_UNIQUE:
            retry = ConditionCodeResolution(
                classification=retry.classification,
                compatibility=resolution.compatibility,
                dagger_stripped=True,
            )
        self._pair_cache[(code, None if catalog_version_id is None else int(catalog_version_id))] = retry
        return retry

    def as_report(self) -> dict[str, Any]:
        states: dict[str, int] = {state: 0 for state in CONCEPT_RULE_STATES}
        code_states: dict[str, int] = {}
        compatibility: dict[str, int] = {}
        applied = 0
        for resolution in self.resolutions:
            state = resolution.classification.state
            code_states[state] = code_states.get(state, 0) + 1
            compatibility[resolution.compatibility] = compatibility.get(resolution.compatibility, 0) + 1
            if resolution.assigns_concept:
                applied += 1
        return {
            "resolutions": len(self.resolutions),
            "distinct_pairs": len(self._pair_cache),
            "cache_hits": self.cache_hits,
            "code_state_counts": dict(sorted(code_states.items())),
            "compatibility_counts": dict(sorted(compatibility.items())),
            "confirmed_catalog_versions": sorted(self.confirmed_catalog_version_ids),
            "historical_pair_confirmations_active": len(self.pair_confirmations),
            "concepts_applied": applied,
            "auto_selection_performed": False,
        }


@dataclass(frozen=True)
class ConditionCodeResolution:
    """One pair classification plus the CD-D6 version-compatibility verdict."""

    classification: ConditionCodeClassification
    compatibility: str
    dagger_stripped: bool = False

    @property
    def assigns_concept(self) -> bool:
        return (
            self.classification.state == CODE_STATE_MAPPED_UNIQUE
            and self.compatibility in (COMPATIBILITY_CONFIRMED, COMPATIBILITY_PAIR_CONFIRMED)
        )

    @property
    def concept_state(self) -> str:
        if self.classification.state in CODE_STATES_TREATED_AS_EXCLUSION:
            return CONCEPT_STATE_EXCLUDED
        if self.classification.state == CODE_STATE_MAPPED_UNIQUE and (
            self.compatibility not in (COMPATIBILITY_CONFIRMED, COMPATIBILITY_PAIR_CONFIRMED)
        ):
            return CONCEPT_STATE_NO_MATCHING
        if self.classification.state == CODE_STATE_MAPPED_UNIQUE:
            return CONCEPT_STATE_APPLIED
        return CONCEPT_STATE_NO_MATCHING

    @property
    def target_concept_id(self) -> int | None:
        if self.concept_state == CONCEPT_STATE_APPLIED:
            return self.classification.target_concept_id
        if self.concept_state == CONCEPT_STATE_NO_MATCHING:
            return NO_MATCHING_CONCEPT_ID
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.classification.as_dict(),
            "compatibility": self.compatibility,
            "dagger_stripped": self.dagger_stripped,
            "concept_state": self.concept_state,
        }


def summarize_condition_resolution(resolutions: list[ConditionCodeResolution]) -> dict[str, Any]:
    """Aggregate resolution outcomes without ever naming a code, a patient or a target row."""
    states: dict[str, int] = {state: 0 for state in CONCEPT_RULE_STATES}
    for resolution in resolutions:
        states[resolution.concept_state] = states.get(resolution.concept_state, 0) + 1
    return {
        "resolutions": len(resolutions),
        "concept_state_counts": dict(sorted(states.items())),
        "auto_selection_performed": False,
    }
