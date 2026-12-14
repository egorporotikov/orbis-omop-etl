"""Exact, reviewed ORBIS PERSON gender mappings and quality summaries."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

import pandas as pd

from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import LocalMappingStatus


_PERSON_GENDER_FIELDS = ("geschlecht", "sex")
_DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[1] / "mappings" / "person_gender_mapping.json"
)


class PersonGenderMappingStatus(str, Enum):
    MAPPED = "mapped"
    UNMAPPED = "unmapped"
    UNKNOWN = "unknown"
    AMBIGUOUS = "ambiguous"
    UNAPPROVED = "unapproved"
    MISSING = "missing"


@dataclass(frozen=True)
class PersonGenderResolution:
    source_field: str
    source_code: str | None
    status: PersonGenderMappingStatus
    target_concept_id: int | None = None


class PersonGenderMapper:
    """Resolve gender values by exact source field and reviewed local code."""

    def __init__(
        self,
        registry: LocalMappingRegistry,
        source_fields: Mapping[str, str],
        known_unmapped_codes: Mapping[str, tuple[str, ...]],
        target_concepts: Mapping[int, Mapping[str, Any]],
    ) -> None:
        self.registry = registry
        self.source_fields = dict(source_fields)
        self.known_unmapped_codes = {
            system: frozenset(code.strip().upper() for code in codes)
            for system, codes in known_unmapped_codes.items()
        }
        self.target_concepts = {
            concept_id: dict(metadata) for concept_id, metadata in target_concepts.items()
        }

    @classmethod
    def from_json(cls, path: str | Path) -> "PersonGenderMapper":
        with Path(path).open(encoding="utf-8") as config_file:
            payload = json.load(config_file)
        if not isinstance(payload, dict):
            raise ValueError("PERSON gender mapping JSON must be an object")

        source_fields = payload.get("source_fields")
        if (
            not isinstance(source_fields, dict)
            or set(source_fields) != set(_PERSON_GENDER_FIELDS)
            or not all(isinstance(value, str) and value.strip() for value in source_fields.values())
        ):
            raise ValueError("PERSON gender mapping must define geschlecht and sex source systems")

        raw_unmapped = payload.get("known_unmapped_codes")
        if not isinstance(raw_unmapped, dict):
            raise ValueError("PERSON gender mapping must define known_unmapped_codes")
        known_unmapped_codes: dict[str, tuple[str, ...]] = {}
        for system, codes in raw_unmapped.items():
            if not isinstance(system, str) or not isinstance(codes, list) or not all(
                isinstance(code, str) and code.strip() for code in codes
            ):
                raise ValueError("Known unmapped gender codes must be non-empty strings")
            known_unmapped_codes[system] = tuple(codes)

        raw_targets = payload.get("target_concepts")
        if not isinstance(raw_targets, list):
            raise ValueError("PERSON gender mapping must define target_concepts")
        target_concepts: dict[int, dict[str, Any]] = {}
        for target in raw_targets:
            if not isinstance(target, dict):
                raise ValueError("PERSON gender target concepts must be objects")
            concept_id = target.get("concept_id")
            if not isinstance(concept_id, int) or isinstance(concept_id, bool):
                raise ValueError("PERSON gender target concept_id values must be integers")
            if concept_id in target_concepts:
                raise ValueError(f"Duplicate PERSON gender target concept_id {concept_id}")
            for field in ("concept_name", "domain_id", "standard_concept"):
                if not isinstance(target.get(field), str) or not target[field].strip():
                    raise ValueError(f"PERSON gender target concepts require {field}")
            if target.get("invalid_reason") is not None:
                raise ValueError("PERSON gender targets must have invalid_reason set to null")
            target_concepts[concept_id] = target

        mappings = payload.get("mappings")
        if not isinstance(mappings, list):
            raise ValueError("PERSON gender mapping JSON must contain a 'mappings' array")
        registry = LocalMappingRegistry.from_records(mappings)
        configured_systems = set(source_fields.values())
        if any(mapping.source_system not in configured_systems for mapping in registry.mappings):
            raise ValueError("PERSON gender mapping contains an unknown source system")
        if not set(known_unmapped_codes).issubset(configured_systems):
            raise ValueError("Known unmapped codes contain an unknown source system")

        for mapping in registry.mappings:
            if mapping.target_concept_id is None:
                raise ValueError("PERSON gender mappings must specify target_concept_id")
            if mapping.target_concept_id not in target_concepts:
                raise ValueError(
                    f"PERSON gender mapping target {mapping.target_concept_id} has no metadata"
                )
            if mapping.source_code.strip().upper() in known_unmapped_codes.get(
                mapping.source_system, ()
            ):
                raise ValueError("A PERSON gender code cannot be both mapped and unmapped")

        return cls(registry, source_fields, known_unmapped_codes, target_concepts)

    def resolve(self, source_field: str, source_code: str | None) -> PersonGenderResolution:
        """Resolve one code without text matching or arbitrary target selection."""
        if source_field not in self.source_fields:
            raise ValueError(f"Unsupported PERSON gender source field: {source_field}")
        if source_code is None:
            return PersonGenderResolution(
                source_field,
                None,
                PersonGenderMappingStatus.MISSING,
            )
        if not isinstance(source_code, str):
            source_code = str(source_code)
        normalized_code = source_code.strip().upper()
        if not normalized_code:
            return PersonGenderResolution(
                source_field,
                None,
                PersonGenderMappingStatus.MISSING,
            )

        source_system = self.source_fields[source_field]
        resolution = self.registry.resolve(source_system, normalized_code)
        if resolution.status is LocalMappingStatus.AMBIGUOUS:
            status = PersonGenderMappingStatus.AMBIGUOUS
        elif resolution.status is LocalMappingStatus.UNAPPROVED:
            status = PersonGenderMappingStatus.UNAPPROVED
        elif resolution.status is LocalMappingStatus.APPROVED:
            mapping = resolution.applicable_mapping
            if mapping is None or mapping.target_concept_id is None:
                raise ValueError("Approved PERSON gender mapping has no target concept ID")
            return PersonGenderResolution(
                source_field,
                normalized_code,
                PersonGenderMappingStatus.MAPPED,
                mapping.target_concept_id,
            )
        elif normalized_code in self.known_unmapped_codes.get(source_system, frozenset()):
            status = PersonGenderMappingStatus.UNMAPPED
        else:
            status = PersonGenderMappingStatus.UNKNOWN
        return PersonGenderResolution(source_field, normalized_code, status)

    def validate_targets(self, lookup: ConceptLookup) -> dict[str, int]:
        """Verify every configured target against the installed OMOP concept table."""
        target_ids = tuple(
            dict.fromkeys(
                mapping.target_concept_id
                for mapping in self.registry.mappings
                if mapping.approval_status == "approved"
                and mapping.target_concept_id is not None
            )
        )
        if not target_ids:
            raise ValueError("PERSON gender mapping has no approved target concepts to validate")
        concepts = lookup.lookup_by_ids(target_ids)
        invalid_targets: list[int] = []
        for concept_id in target_ids:
            concept = concepts.get(concept_id)
            expected = self.target_concepts[concept_id]
            if (
                concept is None
                or concept.concept_id != concept_id
                or concept.concept_name.strip().casefold()
                != expected["concept_name"].strip().casefold()
                or concept.domain_id != expected["domain_id"]
                or concept.standard_concept != expected["standard_concept"]
                or concept.invalid_reason is not None
            ):
                invalid_targets.append(concept_id)
        if invalid_targets:
            ids = ", ".join(str(concept_id) for concept_id in invalid_targets)
            raise ValueError(f"PERSON gender target concept validation failed for IDs: {ids}")
        return {
            "gender_target_concepts_checked": len(target_ids),
            "gender_target_concepts_validated": len(target_ids),
        }


@lru_cache(maxsize=1)
def get_default_person_gender_mapper() -> PersonGenderMapper:
    """Load the centralized reviewed PERSON gender configuration once."""
    return PersonGenderMapper.from_json(_DEFAULT_CONFIG_PATH)


def find_gender_conflict_positions(
    source: pd.DataFrame,
    mapper: PersonGenderMapper | None = None,
) -> set[int]:
    """Return positions whose two known source values resolve differently."""
    if "geschlecht" not in source.columns or "sex" not in source.columns:
        return set()
    resolved_mapper = mapper or get_default_person_gender_mapper()
    conflicts: set[int] = set()
    decisive_statuses = {
        PersonGenderMappingStatus.MAPPED,
        PersonGenderMappingStatus.UNMAPPED,
    }
    for position in range(len(source)):
        primary = resolved_mapper.resolve(
            "geschlecht",
            _source_text(source["geschlecht"].iloc[position]),
        )
        secondary = resolved_mapper.resolve(
            "sex",
            _source_text(source["sex"].iloc[position]),
        )
        if primary.status in decisive_statuses and secondary.status in decisive_statuses:
            primary_target = primary.target_concept_id or 0
            secondary_target = secondary.target_concept_id or 0
            if primary_target != secondary_target:
                conflicts.add(position)
    return conflicts


def summarize_person_gender_mapping(
    source: pd.DataFrame,
    mapper: PersonGenderMapper | None = None,
) -> dict[str, int]:
    """Return field-value outcome counts without retaining source codes."""
    resolved_mapper = mapper or get_default_person_gender_mapper()
    counts: Counter[str] = Counter()
    present_fields = [field for field in _PERSON_GENDER_FIELDS if field in source.columns]
    counts["gender_source_fields_processed"] = len(present_fields)

    status_metrics = {
        PersonGenderMappingStatus.MAPPED: "gender_mapped_values",
        PersonGenderMappingStatus.UNMAPPED: "gender_explicitly_unmapped_values",
        PersonGenderMappingStatus.UNKNOWN: "gender_unknown_values",
        PersonGenderMappingStatus.AMBIGUOUS: "gender_ambiguous_values",
        PersonGenderMappingStatus.UNAPPROVED: "gender_unapproved_values",
        PersonGenderMappingStatus.MISSING: "gender_missing_values",
    }
    for field in present_fields:
        for raw_value in source[field]:
            resolution = resolved_mapper.resolve(field, _source_text(raw_value))
            counts[status_metrics[resolution.status]] += 1
            if resolution.status is not PersonGenderMappingStatus.MISSING:
                counts["gender_source_values_processed"] += 1
    counts["gender_conflicts"] = len(find_gender_conflict_positions(source, resolved_mapper))
    for metric in status_metrics.values():
        counts.setdefault(metric, 0)
    counts.setdefault("gender_source_values_processed", 0)
    counts.setdefault("gender_conflicts", 0)
    return dict(counts)


def _source_text(value: Any) -> str | None:
    if pd.isna(value):
        return None
    return str(value)
