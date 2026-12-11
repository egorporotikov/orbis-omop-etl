"""Aggregate-only mapping quality summaries."""

from collections.abc import Iterable

from shared.vocabulary.models import (
    LocalMappingResolution,
    MappingResult,
    MappingStatus,
)


def summarize_mapping_quality(
    results: Iterable[MappingResult],
    local_resolutions: Iterable[LocalMappingResolution] = (),
) -> dict[str, int]:
    """Count mapping outcomes without retaining or returning source codes."""
    standard_results = tuple(results)
    local_results = tuple(local_resolutions)
    return {
        "total_codes_processed": len(standard_results) + len(local_results),
        "successfully_mapped_codes": sum(
            result.status is MappingStatus.MAPPED for result in standard_results
        ),
        "unmapped_codes": sum(
            result.status is MappingStatus.UNMAPPED for result in standard_results
        ),
        "ambiguous_mappings": sum(
            result.status is MappingStatus.AMBIGUOUS for result in standard_results
        ),
        "invalid_concepts": sum(
            result.status is MappingStatus.INVALID for result in standard_results
        ),
        "wrong_domain_mappings": sum(
            any("wrong_domain" in candidate.issues for candidate in result.candidates)
            for result in standard_results
        ),
        "unapproved_local_mappings": sum(
            mapping.approval_status != "approved"
            for result in local_results
            for mapping in result.candidates
        ),
    }
