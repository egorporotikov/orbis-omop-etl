"""Exact lookup of reviewed local-code mappings from JSON configuration."""

from collections.abc import Iterable, Mapping
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from shared.vocabulary.models import (
    LocalMapping,
    LocalMappingResolution,
    LocalMappingStatus,
)


_APPROVAL_STATUSES = {"approved", "pending", "rejected"}


class LocalMappingRegistry:
    """Load reviewed local mappings without interpreting or auto-resolving codes."""

    def __init__(self, mappings: Iterable[LocalMapping] = ()) -> None:
        self._mappings = tuple(mappings)
        grouped: dict[tuple[str, str], list[LocalMapping]] = {}
        for mapping in self._mappings:
            grouped.setdefault((mapping.source_system, mapping.source_code), []).append(mapping)
        self._by_source = {key: tuple(value) for key, value in grouped.items()}

    @classmethod
    def from_json(cls, path: str | Path) -> "LocalMappingRegistry":
        with Path(path).open(encoding="utf-8") as file:
            payload = json.load(file)
        if not isinstance(payload, dict) or not isinstance(payload.get("mappings"), list):
            raise ValueError("Local mapping JSON must contain a 'mappings' array")
        return cls.from_records(payload["mappings"])

    @classmethod
    def from_records(cls, records: Iterable[Mapping[str, Any]]) -> "LocalMappingRegistry":
        """Build a registry from mapping records already loaded by a caller."""
        return cls(cls._parse_record(record, index) for index, record in enumerate(records))

    @property
    def mappings(self) -> tuple[LocalMapping, ...]:
        """Return the configured mappings for validation and aggregate reporting."""
        return self._mappings

    @staticmethod
    def _parse_record(value: Any, index: int) -> LocalMapping:
        if not isinstance(value, Mapping):
            raise ValueError(f"Local mapping entry {index} must be an object")

        source_system = _required_string(value, "source_system", index)
        source_code = _required_string(value, "source_code", index)
        approval_status = _required_string(value, "approval_status", index).lower()
        if approval_status not in _APPROVAL_STATUSES:
            raise ValueError(f"Local mapping entry {index} has an unsupported approval_status")
        provenance = _required_string(value, "provenance", index)
        vocabulary_version = _required_string(value, "vocabulary_version", index)

        raw_target_id = value.get("target_concept_id")
        target_vocabulary_id = _optional_string(value.get("target_vocabulary_id"))
        target_concept_code = _optional_string(value.get("target_concept_code"))
        if raw_target_id is None:
            if not target_vocabulary_id or target_concept_code is None:
                raise ValueError(
                    f"Local mapping entry {index} must specify target_concept_id "
                    "or both target_vocabulary_id and target_concept_code"
                )
            target_concept_id = None
        else:
            if (
                not isinstance(raw_target_id, int)
                or isinstance(raw_target_id, bool)
                or target_vocabulary_id is not None
                or target_concept_code is not None
            ):
                raise ValueError(f"Local mapping entry {index} has invalid target fields")
            target_concept_id = raw_target_id

        reviewed_by = _optional_string(value.get("reviewed_by"))
        reviewed_at = _optional_string(value.get("reviewed_at"))
        source_catalog_id = value.get("source_catalog_id")
        if source_catalog_id is not None and (
            not isinstance(source_catalog_id, int)
            or isinstance(source_catalog_id, bool)
            or source_catalog_id < 1
        ):
            raise ValueError(f"Local mapping entry {index} has invalid source_catalog_id")
        if approval_status == "approved":
            if not reviewed_by or not reviewed_at:
                raise ValueError(
                    f"Approved local mapping entry {index} requires reviewed_by and reviewed_at"
                )
            try:
                datetime.fromisoformat(reviewed_at)
            except ValueError as exc:
                raise ValueError(
                    f"Local mapping entry {index} reviewed_at must be an ISO datetime"
                ) from exc

        return LocalMapping(
            source_system=source_system,
            source_code=source_code,
            target_concept_id=target_concept_id,
            target_vocabulary_id=target_vocabulary_id,
            target_concept_code=target_concept_code,
            approval_status=approval_status,
            provenance=provenance,
            vocabulary_version=vocabulary_version,
            reviewed_by=reviewed_by,
            reviewed_at=reviewed_at,
            source_catalog_id=source_catalog_id,
        )

    def resolve(self, source_system: str, source_code: str) -> LocalMappingResolution:
        candidates = self._by_source.get((source_system, source_code), ())
        if not candidates:
            status = LocalMappingStatus.NOT_FOUND
        elif len(candidates) > 1:
            status = LocalMappingStatus.AMBIGUOUS
        elif candidates[0].approval_status != "approved":
            status = LocalMappingStatus.UNAPPROVED
        else:
            status = LocalMappingStatus.APPROVED
        return LocalMappingResolution(
            status=status,
            source_system=source_system,
            source_code=source_code,
            candidates=candidates,
        )


def _required_string(value: Mapping[str, Any], key: str, index: int) -> str:
    result = value.get(key)
    if not isinstance(result, str) or not result.strip():
        raise ValueError(f"Local mapping entry {index} requires non-empty {key}")
    return result.strip()


def _optional_string(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Optional local mapping fields must be strings")
    result = value.strip()
    return result or None
