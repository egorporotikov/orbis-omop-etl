"""Resolve OMOP Maps to relationships without choosing among multiple targets."""

from datetime import date

from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.models import (
    Concept,
    ConceptRelationship,
    MappingCandidate,
    MappingResult,
    MappingStatus,
)
from shared.vocabulary.vocabulary_repository import VocabularyRepository


class ConceptMapper:
    """Map source concepts through valid OHDSI ``Maps to`` relationships."""

    def __init__(
        self,
        repository: VocabularyRepository,
        lookup: ConceptLookup | None = None,
    ) -> None:
        self.repository = repository
        self.lookup = lookup or ConceptLookup(repository)

    def resolve(
        self,
        *,
        vocabulary_id: str | None = None,
        concept_code: str | None = None,
        concept_id: int | None = None,
        target_domain: str | None = None,
        as_of_date: date | None = None,
    ) -> MappingResult:
        """Resolve one exact source code or ID; return all eligible target concepts."""
        if (concept_code is None) == (concept_id is None):
            raise ValueError("Provide exactly one of concept_code or concept_id")
        if concept_code is not None and not vocabulary_id:
            raise ValueError("vocabulary_id is required when resolving concept_code")
        as_of = as_of_date or date.today()

        if concept_id is not None:
            source = self.lookup.lookup_by_id(concept_id, vocabulary_id=vocabulary_id)
            source_concepts = () if source is None else (source,)
            requested_id = concept_id
            source_code = None if source is None else source.concept_code
        else:
            source_concepts = self.lookup.lookup_by_code(vocabulary_id or "", concept_code or "")
            requested_id = None
            source_code = concept_code

        if not source_concepts:
            return MappingResult(
                status=MappingStatus.UNMAPPED,
                source_concept=None,
                source_concept_id=requested_id,
                source_concept_code=source_code,
                issues=("source_concept_not_found",),
            )
        if len(source_concepts) > 1:
            return MappingResult(
                status=MappingStatus.AMBIGUOUS,
                source_concept=None,
                source_concept_id=None,
                source_concept_code=source_code,
                issues=("multiple_source_concepts",),
            )

        source = source_concepts[0]
        source_id = source.concept_id
        source_issues = self._concept_issues(source, as_of, target_domain=None)
        if source_issues:
            return MappingResult(
                status=MappingStatus.INVALID,
                source_concept=source,
                source_concept_id=source_id,
                source_concept_code=source.concept_code,
                issues=tuple(f"source_{issue}" for issue in source_issues),
            )

        relationships = self.repository.get_relationships(source_id, "Maps to")
        if not relationships:
            return MappingResult(
                status=MappingStatus.UNMAPPED,
                source_concept=source,
                source_concept_id=source_id,
                source_concept_code=source.concept_code,
                issues=("maps_to_relationship_not_found",),
            )

        valid_relationships = tuple(
            relationship
            for relationship in relationships
            if self._relationship_is_valid(relationship, as_of)
        )
        if not valid_relationships:
            return MappingResult(
                status=MappingStatus.INVALID,
                source_concept=source,
                source_concept_id=source_id,
                source_concept_code=source.concept_code,
                issues=("no_valid_maps_to_relationship",),
            )

        target_ids = tuple(dict.fromkeys(item.concept_id_2 for item in valid_relationships))
        targets = self.lookup.lookup_by_ids(target_ids)
        candidates = tuple(
            self._candidate(target_id, targets.get(target_id), target_domain, as_of)
            for target_id in target_ids
        )
        valid_target_count = sum(candidate.is_valid for candidate in candidates)
        if valid_target_count == 0:
            status = MappingStatus.INVALID
            issues = ("no_valid_standard_target",)
        elif valid_target_count > 1:
            status = MappingStatus.AMBIGUOUS
            issues = ("multiple_valid_targets",)
        else:
            status = MappingStatus.MAPPED
            issues = ()
        return MappingResult(
            status=status,
            source_concept=source,
            source_concept_id=source_id,
            source_concept_code=source.concept_code,
            candidates=candidates,
            issues=issues,
        )

    @staticmethod
    def _relationship_is_valid(relationship: ConceptRelationship, as_of: date) -> bool:
        return (
            relationship.invalid_reason is None
            and relationship.valid_start_date is not None
            and relationship.valid_end_date is not None
            and relationship.valid_start_date <= as_of <= relationship.valid_end_date
        )

    @staticmethod
    def _concept_issues(
        concept: Concept,
        as_of: date,
        target_domain: str | None,
    ) -> tuple[str, ...]:
        issues: list[str] = []
        if concept.invalid_reason is not None:
            issues.append("invalid_concept")
        if (
            concept.valid_start_date is None
            or concept.valid_end_date is None
            or not concept.valid_start_date <= as_of <= concept.valid_end_date
        ):
            issues.append("outside_validity_dates")
        if target_domain is not None and concept.domain_id != target_domain:
            issues.append("wrong_domain")
        return tuple(issues)

    @classmethod
    def _candidate(
        cls,
        concept_id: int,
        concept: Concept | None,
        target_domain: str | None,
        as_of: date,
    ) -> MappingCandidate:
        if concept is None:
            return MappingCandidate(
                target_concept_id=concept_id,
                target_domain=None,
                concept=None,
                issues=("target_concept_not_found",),
            )
        issues = list(cls._concept_issues(concept, as_of, target_domain))
        if concept.standard_concept != "S":
            issues.append("target_not_standard")
        return MappingCandidate(
            target_concept_id=concept_id,
            target_domain=concept.domain_id,
            concept=concept,
            issues=tuple(issues),
        )
