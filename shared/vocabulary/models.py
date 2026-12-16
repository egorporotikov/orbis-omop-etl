"""Typed vocabulary metadata and mapping result models."""

from dataclasses import dataclass
from datetime import date
from enum import Enum


class MappingStatus(str, Enum):
    MAPPED = "mapped"
    UNMAPPED = "unmapped"
    AMBIGUOUS = "ambiguous"
    INVALID = "invalid"
    PENDING_REVIEW = "pending_review"


class LocalMappingStatus(str, Enum):
    NOT_FOUND = "not_found"
    APPROVED = "approved"
    UNAPPROVED = "unapproved"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class Concept:
    concept_id: int
    concept_name: str
    vocabulary_id: str
    concept_code: str
    domain_id: str
    standard_concept: str | None
    valid_start_date: date | None
    valid_end_date: date | None
    invalid_reason: str | None


@dataclass(frozen=True)
class ConceptRelationship:
    concept_id_1: int
    concept_id_2: int
    relationship_id: str
    valid_start_date: date | None
    valid_end_date: date | None
    invalid_reason: str | None


@dataclass(frozen=True)
class MappingCandidate:
    target_concept_id: int
    target_domain: str | None
    concept: Concept | None
    issues: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        return self.concept is not None and not self.issues


@dataclass(frozen=True)
class MappingResult:
    status: MappingStatus
    source_concept: Concept | None
    source_concept_id: int | None
    source_concept_code: str | None
    candidates: tuple[MappingCandidate, ...] = ()
    issues: tuple[str, ...] = ()

    @property
    def valid_targets(self) -> tuple[MappingCandidate, ...]:
        return tuple(candidate for candidate in self.candidates if candidate.is_valid)


@dataclass(frozen=True)
class LocalMapping:
    source_system: str
    source_code: str
    target_concept_id: int | None
    target_vocabulary_id: str | None
    target_concept_code: str | None
    approval_status: str
    provenance: str
    vocabulary_version: str
    reviewed_by: str | None
    reviewed_at: str | None
    source_catalog_id: int | None = None


@dataclass(frozen=True)
class LocalMappingResolution:
    status: LocalMappingStatus
    source_system: str
    source_code: str
    candidates: tuple[LocalMapping, ...] = ()

    @property
    def applicable_mapping(self) -> LocalMapping | None:
        if self.status is LocalMappingStatus.APPROVED and len(self.candidates) == 1:
            return self.candidates[0]
        return None


@dataclass(frozen=True)
class VocabularyInfo:
    vocabulary_id: str
    vocabulary_name: str
    vocabulary_version: str | None
    concept_count: int


@dataclass(frozen=True)
class RelationshipCount:
    relationship_id: str
    row_count: int


@dataclass(frozen=True)
class IndexInfo:
    name: str
    columns: tuple[str, ...]
    unique: bool


@dataclass(frozen=True)
class TableInfo:
    table_name: str
    columns: tuple[str, ...]
    indexes: tuple[IndexInfo, ...]


@dataclass(frozen=True)
class VocabularyDiscovery:
    vocabularies: tuple[VocabularyInfo, ...]
    relationships: tuple[RelationshipCount, ...]
    tables: tuple[TableInfo, ...]
