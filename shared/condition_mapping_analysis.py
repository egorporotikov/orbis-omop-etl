"""Classify ORBIS diagnosis codes against the installed vocabulary without ever choosing a target.

This module is the reporting side of the mapping engine: it states what the installed vocabulary
can and cannot resolve. It never approves a concept, never applies a concept to a record, and never
picks one of several standard targets. The source key is always the measured pair
``(diagnosis_code, catalog_version_id)`` because a code is only interpretable together with the
catalog version recorded in ``ORBIS.diagnosen.diagtypid``.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from shared.vocabulary.concept_mapper import ConceptMapper
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import MappingResult, MappingStatus
from shared.vocabulary.vocabulary_repository import VocabularyRepository


ICD10GM_VOCABULARY_ID = "ICD10GM"
CONDITION_TARGET_DOMAIN = "Condition"
CONDITION_MAPPING_FILENAME = "condition_occurrence_mapping.json"
DEFAULT_MAPPINGS_DIR = "mappings"

DEFAULT_MAX_RESOLVED_CODES = 200

CODE_STATE_MAPPED_UNIQUE = "mapped_unique_standard_target"
CODE_STATE_TARGET_AMBIGUOUS = "ambiguous_standard_target"
CODE_STATE_TARGET_NOT_STANDARD = "target_not_standard"
CODE_STATE_TARGET_WRONG_DOMAIN = "target_outside_condition_domain"
CODE_STATE_TARGET_INVALID = "target_invalid"
CODE_STATE_MAPS_TO_MISSING = "maps_to_relationship_missing"
CODE_STATE_MAPS_TO_NOT_VALID = "maps_to_relationship_not_valid"
CODE_STATE_CODE_ABSENT = "code_absent_from_vocabulary"
CODE_STATE_SOURCE_AMBIGUOUS = "source_concept_ambiguous"
CODE_STATE_SOURCE_INVALID = "source_concept_deprecated"
CODE_STATE_SOURCE_OUTSIDE_VALIDITY = "source_concept_outside_validity"

CODE_STATES = (
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_TARGET_NOT_STANDARD,
    CODE_STATE_TARGET_WRONG_DOMAIN,
    CODE_STATE_TARGET_INVALID,
    CODE_STATE_MAPS_TO_MISSING,
    CODE_STATE_MAPS_TO_NOT_VALID,
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_SOURCE_AMBIGUOUS,
    CODE_STATE_SOURCE_INVALID,
    CODE_STATE_SOURCE_OUTSIDE_VALIDITY,
)

LOADABLE_CODE_STATES = (CODE_STATE_MAPPED_UNIQUE,)

OPEN_CONDITION_DECISIONS = (
    "CD-D1",
    "CD-D2",
    "CD-D3",
    "CD-D4",
    "CD-D5",
    "CD-D6",
    "CD-D7",
    "CD-D8",
    "CD-D9",
    "CD-D10",
    "CD-D11",
    "CD-D12",
)

REQUIRED_DECISION_SLOTS = {
    "condition_concept_id": "CD-D4, CD-D5, CD-D6",
    "condition_status_concept_id": "CD-D1, CD-D2, CD-D7",
    "condition_type_concept_id": "CD-D9",
}


@dataclass(frozen=True)
class ConditionCodeClassification:
    """One code/version pair with the vocabulary result and no applied concept."""

    diagnosis_code: str
    catalog_version_id: int | None
    state: str
    source_concept_id: int | None = None
    target_concept_id: int | None = None
    target_concept_count: int = 0
    target_vocabulary_id: str | None = None
    target_domain: str | None = None
    issues: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_loadable(self) -> bool:
        return self.state in LOADABLE_CODE_STATES

    def as_dict(self) -> dict[str, Any]:
        return {
            "diagnosis_code": self.diagnosis_code,
            "catalog_version_id": self.catalog_version_id,
            "state": self.state,
            "source_concept_id": self.source_concept_id,
            "target_concept_id": self.target_concept_id,
            "target_concept_count": self.target_concept_count,
            "target_vocabulary_id": self.target_vocabulary_id,
            "target_domain": self.target_domain,
            "issues": list(self.issues),
        }


def validate_resolved_code_count(
    code_count: int,
    max_resolved_codes: int = DEFAULT_MAX_RESOLVED_CODES,
) -> int:
    """Refuse a per-code resolution run that cannot finish instead of truncating it.

    The shared vocabulary engine reads the installed vocabulary one concept at a time, and one read
    costs about a second against the real target schema. A per-code run is therefore bounded, and
    the bound is checked before the first read, never after a partial pass.
    """
    if not isinstance(max_resolved_codes, int) or isinstance(max_resolved_codes, bool) or max_resolved_codes < 1:
        raise ValueError("max_resolved_codes must be a positive integer")
    if not isinstance(code_count, int) or isinstance(code_count, bool) or code_count < 0:
        raise ValueError("code_count must be a non-negative integer")
    if code_count > max_resolved_codes:
        raise ValueError(
            f"{code_count} distinct diagnosis codes exceed the per-code resolution ceiling of "
            f"{max_resolved_codes}; lower the person limit for the per-code report or use the "
            "aggregate population scope, which measures the same code classes inside the database"
        )
    return max_resolved_codes


class ConditionConceptAnalyzer:
    """Report vocabulary resolvability per (diagnosis_code, catalog_version_id)."""

    def __init__(
        self,
        mapper: ConceptMapper,
        *,
        repository: VocabularyRepository | None = None,
        vocabulary_id: str = ICD10GM_VOCABULARY_ID,
        target_domain: str = CONDITION_TARGET_DOMAIN,
        as_of: date | None = None,
    ) -> None:
        if not vocabulary_id:
            raise ValueError("vocabulary_id must not be empty")
        if not target_domain:
            raise ValueError("target_domain must not be empty")
        self.mapper = mapper
        self.repository = repository
        self.vocabulary_id = vocabulary_id
        self.target_domain = target_domain
        self.as_of = as_of
        self._by_code: dict[str, ConditionCodeClassification] = {}
        self.classifications: list[ConditionCodeClassification] = []

    def classify(self, diagnosis_code: str, catalog_version_id: int | None) -> ConditionCodeClassification:
        """Classify one pair; the vocabulary result is cached per code, the version is kept."""
        code = str(diagnosis_code)
        resolved_entry = self._by_code.get(code)
        if resolved_entry is None:
            resolved = self.mapper.resolve(
                vocabulary_id=self.vocabulary_id,
                concept_code=code,
                target_domain=self.target_domain,
                as_of_date=self.as_of,
            )
            resolved_entry = _classify_mapping_result(code, resolved)
            self._by_code[code] = resolved_entry
        version = None if catalog_version_id is None else int(catalog_version_id)
        classification = ConditionCodeClassification(
            diagnosis_code=code,
            catalog_version_id=version,
            state=resolved_entry.state,
            source_concept_id=resolved_entry.source_concept_id,
            target_concept_id=resolved_entry.target_concept_id,
            target_concept_count=resolved_entry.target_concept_count,
            target_vocabulary_id=resolved_entry.target_vocabulary_id,
            target_domain=resolved_entry.target_domain,
            issues=resolved_entry.issues,
        )
        self.classifications.append(classification)
        return classification

    def classify_frame(self, diagnoses: pd.DataFrame) -> pd.DataFrame:
        """Classify every row of a diagnosis frame and return a per-pair result frame."""
        if diagnoses is None or diagnoses.empty:
            return pd.DataFrame(
                columns=["diagnosis_code", "catalog_version_id", "state", "target_concept_id"]
            )
        rows: list[dict[str, Any]] = []
        for code, version in zip(
            diagnoses["diagnosis_code"].tolist(), diagnoses["catalog_version_id"].tolist(), strict=True
        ):
            classification = self.classify(code, version)
            rows.append(
                {
                    "diagnosis_code": classification.diagnosis_code,
                    "catalog_version_id": classification.catalog_version_id,
                    "state": classification.state,
                    "target_concept_id": classification.target_concept_id,
                }
            )
        return pd.DataFrame(rows, columns=["diagnosis_code", "catalog_version_id", "state", "target_concept_id"])

    def vocabulary_version(self) -> str | None:
        if self.repository is None:
            return None
        return self.repository.get_vocabulary_version(self.vocabulary_id)

    def as_report(self) -> dict[str, Any]:
        """Aggregate the classifications; no count here implies an approved concept."""
        classifications = self.classifications
        total = len(classifications)
        per_state_rows: dict[str, int] = {}
        per_state_codes: dict[str, set[str]] = {}
        per_version: dict[int | None, dict[str, int]] = {}
        for item in classifications:
            per_state_rows[item.state] = per_state_rows.get(item.state, 0) + 1
            per_state_codes.setdefault(item.state, set()).add(item.diagnosis_code)
            version_key = item.catalog_version_id
            bucket = per_version.setdefault(version_key, {})
            bucket[item.state] = bucket.get(item.state, 0) + 1

        rows_state_counts = {state: per_state_rows.get(state, 0) for state in CODE_STATES}
        codes_state_counts = {state: len(values) for state, values in per_state_codes.items()}
        for state in CODE_STATES:
            codes_state_counts.setdefault(state, 0)
            rows_state_counts.setdefault(state, 0)

        loadable_rows = sum(per_state_rows.get(state, 0) for state in LOADABLE_CODE_STATES)
        return {
            "vocabulary_id": self.vocabulary_id,
            "vocabulary_version": self.vocabulary_version(),
            "target_domain": self.target_domain,
            "classified_pairs": total,
            "distinct_codes": len({item.diagnosis_code for item in classifications}),
            "state_counts_rows": rows_state_counts,
            "state_counts_codes": codes_state_counts,
            "ambiguous_target_rows": per_state_rows.get(CODE_STATE_TARGET_AMBIGUOUS, 0),
            "ambiguous_target_codes": codes_state_counts.get(CODE_STATE_TARGET_AMBIGUOUS, 0),
            "unmapped_rows": per_state_rows.get(CODE_STATE_CODE_ABSENT, 0)
            + per_state_rows.get(CODE_STATE_MAPS_TO_MISSING, 0),
            "unmapped_codes": codes_state_counts.get(CODE_STATE_CODE_ABSENT, 0)
            + codes_state_counts.get(CODE_STATE_MAPS_TO_MISSING, 0),
            "loadable_rows": loadable_rows,
            "loadable_row_share": _share(loadable_rows, total),
            "per_catalog_version": {
                str(key): dict(sorted(value.items())) for key, value in sorted_per_version(per_version)
            },
            "targets_applied": 0,
            "auto_selection_performed": False,
        }


def sorted_per_version(per_version: Mapping[int | None, dict[str, int]]):
    return sorted(per_version.items(), key=lambda item: (item[0] is None, item[0]))


def _classify_mapping_result(code: str, result: MappingResult) -> ConditionCodeClassification:
    status = result.status
    source_id = result.source_concept_id
    if status is MappingStatus.UNMAPPED and "source_concept_not_found" in result.issues:
        return _entry(code, CODE_STATE_CODE_ABSENT, issues=result.issues)
    if status is MappingStatus.AMBIGUOUS and "multiple_source_concepts" in result.issues:
        return _entry(code, CODE_STATE_SOURCE_AMBIGUOUS, issues=result.issues)
    if status is MappingStatus.INVALID and "source_invalid_concept" in result.issues:
        return _entry(code, CODE_STATE_SOURCE_INVALID, source_concept_id=source_id, issues=result.issues)
    if status is MappingStatus.INVALID and "source_outside_validity_dates" in result.issues:
        return _entry(
            code,
            CODE_STATE_SOURCE_OUTSIDE_VALIDITY,
            source_concept_id=source_id,
            issues=result.issues,
        )
    if status is MappingStatus.UNMAPPED:
        return _entry(code, CODE_STATE_MAPS_TO_MISSING, source_concept_id=source_id, issues=result.issues)
    if "no_valid_maps_to_relationship" in result.issues:
        return _entry(
            code,
            CODE_STATE_MAPS_TO_NOT_VALID,
            source_concept_id=source_id,
            issues=result.issues,
        )

    valid_targets = result.valid_targets
    if status is MappingStatus.MAPPED and len(valid_targets) == 1:
        concept = valid_targets[0].concept
        return _entry(
            code,
            CODE_STATE_MAPPED_UNIQUE,
            source_concept_id=source_id,
            target_concept_id=concept.concept_id,
            target_concept_count=1,
            target_vocabulary_id=concept.vocabulary_id,
            target_domain=concept.domain_id,
        )
    if status is MappingStatus.AMBIGUOUS:
        return _entry(
            code,
            CODE_STATE_TARGET_AMBIGUOUS,
            source_concept_id=source_id,
            target_concept_count=len(valid_targets),
            issues=result.issues,
        )
    return _entry(
        code,
        _invalid_target_state(result),
        source_concept_id=source_id,
        target_concept_count=len(result.candidates),
        issues=result.issues,
    )


def _invalid_target_state(result: MappingResult) -> str:
    issues = {issue for candidate in result.candidates for issue in candidate.issues}
    if "target_concept_not_found" in issues:
        return CODE_STATE_TARGET_INVALID
    if "target_not_standard" in issues:
        return CODE_STATE_TARGET_NOT_STANDARD
    if "wrong_domain" in issues:
        return CODE_STATE_TARGET_WRONG_DOMAIN
    return CODE_STATE_TARGET_INVALID


def _entry(
    code: str,
    state: str,
    *,
    source_concept_id: int | None = None,
    target_concept_id: int | None = None,
    target_concept_count: int = 0,
    target_vocabulary_id: str | None = None,
    target_domain: str | None = None,
    issues: Iterable[str] = (),
) -> ConditionCodeClassification:
    return ConditionCodeClassification(
        diagnosis_code=code,
        catalog_version_id=None,
        state=state,
        source_concept_id=source_concept_id,
        target_concept_id=target_concept_id,
        target_concept_count=target_concept_count,
        target_vocabulary_id=target_vocabulary_id,
        target_domain=target_domain,
        issues=tuple(str(issue) for issue in issues),
    )


def describe_condition_approval_gate(
    mappings_dir: str | Path = DEFAULT_MAPPINGS_DIR,
    *,
    installed_vocabulary_version: str | None = None,
) -> dict[str, Any]:
    """Report the approval state of CONDITION_OCCURRENCE mappings; nothing is ever approved here."""
    directory = Path(mappings_dir)
    path = directory / CONDITION_MAPPING_FILENAME
    present = path.is_file()
    registry = LocalMappingRegistry() if not present else LocalMappingRegistry.from_json(path)
    records = registry.mappings
    approved = tuple(record for record in records if record.approval_status == "approved")
    pending = tuple(record for record in records if record.approval_status == "pending")
    pinned = sorted(
        {record.vocabulary_version for record in records if record.vocabulary_version.strip()}
    )

    blockers: list[str] = []
    if not present:
        blockers.append(f"{CONDITION_MAPPING_FILENAME}:mapping_file_missing")
    if not approved:
        blockers.append("condition_concept_id:approved_mapping_missing")
    if not pending and not approved:
        blockers.append("condition_concept_id:no_reviewed_mapping_records")
    if installed_vocabulary_version is None:
        blockers.append("condition_vocabulary_version_not_installed")
    elif approved and installed_vocabulary_version not in pinned:
        blockers.append("condition_vocabulary_version_not_pinned_on_approved_mappings")
    for slot, decisions in REQUIRED_DECISION_SLOTS.items():
        blockers.append(f"{slot}:decision_open({decisions})")

    return {
        "mapping_file_present": present,
        "mapping_file_path": str(path) if present else None,
        "configured_mappings": len(records),
        "approved_mappings": len(approved),
        "pending_mappings": len(pending),
        "pinned_vocabulary_versions": pinned,
        "installed_vocabulary_version": installed_vocabulary_version,
        "required_decision_slots": dict(REQUIRED_DECISION_SLOTS),
        "decisions_open": list(OPEN_CONDITION_DECISIONS),
        "blockers": sorted(set(blockers)),
        "activatable": False,
        "auto_approval_performed": False,
    }


def _share(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator * 100, 4)
