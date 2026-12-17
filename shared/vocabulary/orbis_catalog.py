"""Read-only ORBIS catalog lookup and reviewed local-to-OMOP resolution."""

from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from threading import RLock
from typing import Literal

import pandas as pd
from sqlalchemy import MetaData, String, Table, and_, cast, or_, select
from sqlalchemy.engine import Engine

from extract.postgres_utils import read_only_connection
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import (
    Concept,
    LocalMapping,
    LocalMappingStatus,
    MappingStatus,
)
from shared.vocabulary.vocabulary_repository import VocabularyRepository


CATALOG_FIELD_NAMES = ("dbuid", "lid", "cc")
KNOWN_ORBIS_CATALOGS = {
    13060: "PERSON sex",
    85656: "VISIT status",
    12511: "movement types",
}
CATALOG_QUERY_BATCH_SIZE = 200
DEFAULT_CATALOG_CACHE_SIZE = 4096


@dataclass(frozen=True)
class OrbisCatalogEntry:
    catalog_id: int
    dbuid: str | None
    lid: str | None
    cc: str | None
    shorttext: str | None
    longtext: str | None
    language: str


@dataclass(frozen=True)
class CatalogLookupRequest:
    catalog_id: int
    code_field: Literal["dbuid", "lid", "cc"]
    code: str
    language: str


@dataclass(frozen=True)
class CatalogFieldBinding:
    """Explicitly define how one ORBIS source field uses a catalog."""

    source_field: str
    catalog_id: int
    input_code_field: Literal["dbuid", "lid", "cc"] | None
    mapping_code_field: Literal["dbuid", "lid", "cc"] | None
    target_domain: str | None = None
    binding_status: Literal["pending", "verified"] = "pending"
    binding_provenance: str | None = None

    def __post_init__(self) -> None:
        if not self.source_field.strip():
            raise ValueError("source_field must not be empty")
        if self.catalog_id not in KNOWN_ORBIS_CATALOGS:
            raise ValueError("catalog_id is not in the supported ORBIS catalog set")
        if self.input_code_field is not None and self.input_code_field not in CATALOG_FIELD_NAMES:
            raise ValueError("input_code_field must be dbuid, lid, or cc")
        if self.mapping_code_field is not None and self.mapping_code_field not in CATALOG_FIELD_NAMES:
            raise ValueError("mapping_code_field must be dbuid, lid, or cc")
        if self.binding_status not in {"pending", "verified"}:
            raise ValueError("binding_status must be pending or verified")
        if self.binding_status == "verified" and (
            self.input_code_field is None or self.mapping_code_field is None
        ):
            raise ValueError("verified catalog bindings require both catalog code fields")
        if self.binding_status == "verified" and not (
            self.binding_provenance and self.binding_provenance.strip()
        ):
            raise ValueError("verified catalog bindings require binding_provenance")


@dataclass(frozen=True)
class OrbisCatalogResolution:
    status: MappingStatus
    source_field: str
    source_code: str | None
    language: str
    catalog_id: int | None
    catalog_entry: OrbisCatalogEntry | None = None
    local_code: str | None = None
    local_mapping: LocalMapping | None = None
    target_concept: Concept | None = None
    issues: tuple[str, ...] = ()

    @property
    def concept_id(self) -> int | None:
        if self.status is not MappingStatus.MAPPED or self.target_concept is None:
            return None
        return self.target_concept.concept_id


class OrbisCatalogRepository:
    """Look up localized catalog labels through ``orbis.v_catalog_lang``."""

    _SELECTED_COLUMNS = (
        "catalogid",
        "dbuid",
        "lid",
        "cc",
        "shorttext",
        "longtext",
    )

    def __init__(
        self,
        engine: Engine,
        *,
        schema: str = "orbis",
        cache_size: int = DEFAULT_CATALOG_CACHE_SIZE,
    ) -> None:
        if not isinstance(cache_size, int) or isinstance(cache_size, bool) or cache_size < 1:
            raise ValueError("cache_size must be a positive integer")
        self.engine = engine
        self.schema = schema
        self.cache_size = cache_size
        self._cache: OrderedDict[CatalogLookupRequest, tuple[OrbisCatalogEntry, ...]] = (
            OrderedDict()
        )
        self._lock = RLock()

    def lookup(
        self,
        *,
        catalog_id: int,
        language: str,
        dbuid: object | None = None,
        local_code: object | None = None,
        local_code_field: Literal["lid", "cc"] = "cc",
    ) -> tuple[OrbisCatalogEntry, ...]:
        """Find catalog rows by dbuid or by an explicitly selected local code field."""
        if (dbuid is None) == (local_code is None):
            raise ValueError("Provide exactly one of dbuid or local_code")
        code_field = "dbuid" if dbuid is not None else local_code_field
        code_value = dbuid if dbuid is not None else local_code
        request = CatalogLookupRequest(
            catalog_id=catalog_id,
            code_field=code_field,
            code=_normalize_code(code_value),
            language=_normalize_language(language),
        )
        return self.lookup_many([request])[request]

    def lookup_many(
        self,
        requests: Iterable[CatalogLookupRequest],
    ) -> dict[CatalogLookupRequest, tuple[OrbisCatalogEntry, ...]]:
        """Resolve exact, language-specific requests in bounded SQL batches."""
        request_list = list(dict.fromkeys(requests))
        results: dict[CatalogLookupRequest, tuple[OrbisCatalogEntry, ...]] = {}
        uncached: list[CatalogLookupRequest] = []
        with self._lock:
            for request in request_list:
                if request.code_field not in CATALOG_FIELD_NAMES:
                    raise ValueError("catalog request uses an unsupported code field")
                cached = self._cache.get(request)
                if cached is None:
                    uncached.append(request)
                else:
                    self._cache.move_to_end(request)
                    results[request] = cached

        for offset in range(0, len(uncached), CATALOG_QUERY_BATCH_SIZE):
            batch = uncached[offset : offset + CATALOG_QUERY_BATCH_SIZE]
            results.update(self._query_batch(batch))
        return results

    def _query_batch(
        self,
        requests: list[CatalogLookupRequest],
    ) -> dict[CatalogLookupRequest, tuple[OrbisCatalogEntry, ...]]:
        grouped: dict[CatalogLookupRequest, list[OrbisCatalogEntry]] = {
            request: [] for request in requests
        }
        if not requests:
            return {}
        with read_only_connection(self.engine) as connection:
            catalog = Table(
                "v_catalog_lang",
                MetaData(),
                schema=self.schema,
                autoload_with=connection,
            )
            language_column = next(
                (name for name in ("lang", "language") if name in catalog.columns),
                None,
            )
            required_columns = set(self._SELECTED_COLUMNS)
            if language_column is None:
                required_columns.add("lang or language")
            missing_columns = sorted(required_columns - set(catalog.columns.keys()))
            if missing_columns:
                raise ValueError(
                    "ORBIS v_catalog_lang is missing required catalog columns: "
                    + ", ".join(missing_columns)
                )
            conditions = [
                and_(
                    catalog.c.catalogid == request.catalog_id,
                    cast(catalog.c[request.code_field], String) == request.code,
                    catalog.c[language_column] == request.language,
                )
                for request in requests
            ]
            rows = connection.execute(
                select(
                    *(catalog.c[column] for column in self._SELECTED_COLUMNS),
                    catalog.c[language_column].label("lang"),
                )
                .where(or_(*conditions))
            ).mappings()
            for row in rows:
                entry = OrbisCatalogEntry(
                    catalog_id=int(row["catalogid"]),
                    dbuid=_optional_catalog_code(row["dbuid"]),
                    lid=_optional_catalog_code(row["lid"]),
                    cc=_optional_catalog_code(row["cc"]),
                    shorttext=None if row["shorttext"] is None else str(row["shorttext"]),
                    longtext=None if row["longtext"] is None else str(row["longtext"]),
                    language=str(row["lang"]),
                )
                for request in requests:
                    if (
                        entry.catalog_id == request.catalog_id
                        and entry.language == request.language
                        and getattr(entry, request.code_field) == request.code
                    ):
                        grouped[request].append(entry)

        resolved = {request: tuple(entries) for request, entries in grouped.items()}
        with self._lock:
            for request, entries in resolved.items():
                self._cache[request] = entries
                self._cache.move_to_end(request)
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return resolved


class OrbisCatalogResolver:
    """Resolve ORBIS catalog codes using reviewed mappings and shared OMOP lookup."""

    def __init__(
        self,
        engine: Engine,
        mapping_registry: LocalMappingRegistry,
        field_bindings: Iterable[CatalogFieldBinding],
        *,
        source_schema: str = "orbis",
        target_schema: str = "dev_omop",
        cache_size: int = DEFAULT_CATALOG_CACHE_SIZE,
    ) -> None:
        bindings = tuple(field_bindings)
        self._bindings = {binding.source_field: binding for binding in bindings}
        if len(self._bindings) != len(bindings):
            raise ValueError("source_field bindings must be unique")
        self.repository = OrbisCatalogRepository(
            engine,
            schema=source_schema,
            cache_size=cache_size,
        )
        self.mapping_registry = mapping_registry
        self.vocabulary_repository = VocabularyRepository(engine, schema=target_schema)
        self.concept_lookup = ConceptLookup(
            self.vocabulary_repository,
            cache_size=cache_size,
        )

    def resolve(
        self,
        source_field: str,
        source_code: object,
        *,
        language: str = "de",
        as_of_date: date | None = None,
    ) -> OrbisCatalogResolution:
        """Resolve one source value without inferring its catalog-key semantics."""
        binding = self._bindings.get(source_field)
        if binding is None:
            return self._result(
                MappingStatus.PENDING_REVIEW,
                source_field,
                source_code,
                language,
                None,
                "catalog_field_binding_missing",
            )
        if binding.binding_status != "verified":
            return self._result(
                MappingStatus.PENDING_REVIEW,
                source_field,
                source_code,
                language,
                binding.catalog_id,
                "catalog_field_binding_pending_review",
            )
        try:
            code = _normalize_code(source_code)
            normalized_language = _normalize_language(language)
        except ValueError:
            return self._result(
                MappingStatus.INVALID,
                source_field,
                source_code,
                language,
                binding.catalog_id,
                "invalid_source_code_or_language",
            )

        request = CatalogLookupRequest(
            catalog_id=binding.catalog_id,
            code_field=binding.input_code_field,
            code=code,
            language=normalized_language,
        )
        catalog_entries = self.repository.lookup_many([request])[request]
        if not catalog_entries:
            return self._result(
                MappingStatus.UNMAPPED,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "catalog_code_not_found",
            )
        if len(catalog_entries) != 1:
            return self._result(
                MappingStatus.AMBIGUOUS,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "catalog_lookup_not_unique",
            )

        catalog_entry = catalog_entries[0]
        local_code = getattr(catalog_entry, binding.mapping_code_field)
        if local_code is None:
            return self._result(
                MappingStatus.UNMAPPED,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "catalog_mapping_key_missing",
                catalog_entry=catalog_entry,
            )
        local_resolution = self.mapping_registry.resolve(source_field, local_code)
        if local_resolution.status is LocalMappingStatus.NOT_FOUND:
            return self._result(
                MappingStatus.UNMAPPED,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "reviewed_local_mapping_not_found",
                catalog_entry=catalog_entry,
                local_code=local_code,
            )
        if local_resolution.status is LocalMappingStatus.AMBIGUOUS:
            return self._result(
                MappingStatus.AMBIGUOUS,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "multiple_local_mappings",
                catalog_entry=catalog_entry,
                local_code=local_code,
            )

        local_mapping = local_resolution.candidates[0]
        if (
            local_mapping.source_catalog_id != binding.catalog_id
            or local_resolution.status is not LocalMappingStatus.APPROVED
        ):
            issue = (
                "local_mapping_catalog_binding_mismatch"
                if local_mapping.source_catalog_id != binding.catalog_id
                else "local_mapping_pending_review"
                if local_mapping.approval_status == "pending"
                else "local_mapping_rejected"
            )
            status = (
                MappingStatus.INVALID
                if local_mapping.approval_status == "rejected"
                else MappingStatus.PENDING_REVIEW
            )
            return self._result(
                status,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                issue,
                catalog_entry=catalog_entry,
                local_code=local_code,
                local_mapping=local_mapping,
            )

        as_of = as_of_date or date.today()
        target_concepts = self._resolve_target(local_mapping)
        if not target_concepts:
            return self._result(
                MappingStatus.UNMAPPED,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "target_concept_not_found",
                catalog_entry=catalog_entry,
                local_code=local_code,
                local_mapping=local_mapping,
            )
        if len(target_concepts) != 1:
            return self._result(
                MappingStatus.AMBIGUOUS,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                "target_concept_not_unique",
                catalog_entry=catalog_entry,
                local_code=local_code,
                local_mapping=local_mapping,
            )

        target = target_concepts[0]
        issues = self._target_issues(target, local_mapping, binding.target_domain, as_of)
        if issues:
            return self._result(
                MappingStatus.INVALID,
                source_field,
                source_code,
                normalized_language,
                binding.catalog_id,
                *issues,
                catalog_entry=catalog_entry,
                local_code=local_code,
                local_mapping=local_mapping,
                target_concept=target,
            )
        return self._result(
            MappingStatus.MAPPED,
            source_field,
            source_code,
            normalized_language,
            binding.catalog_id,
            catalog_entry=catalog_entry,
            local_code=local_code,
            local_mapping=local_mapping,
            target_concept=target,
        )

    def resolve_many(
        self,
        requests: Iterable[tuple[str, object, str]],
        *,
        as_of_date: date | None = None,
    ) -> tuple[OrbisCatalogResolution, ...]:
        """Resolve an ordered batch; catalog database reads are chunked and cached."""
        request_list = list(requests)
        prepared: list[tuple[str, object, str, CatalogLookupRequest | None]] = []
        catalog_requests: list[CatalogLookupRequest] = []
        for source_field, source_code, language in request_list:
            binding = self._bindings.get(source_field)
            if (
                binding is None
                or binding.binding_status != "verified"
                or source_code is None
            ):
                prepared.append((source_field, source_code, language, None))
                continue
            try:
                catalog_request = CatalogLookupRequest(
                    binding.catalog_id,
                    binding.input_code_field,
                    _normalize_code(source_code),
                    _normalize_language(language),
                )
            except ValueError:
                prepared.append((source_field, source_code, language, None))
                continue
            prepared.append((source_field, source_code, language, catalog_request))
            catalog_requests.append(catalog_request)
        self.repository.lookup_many(catalog_requests)
        return tuple(
            self.resolve(
                source_field,
                source_code,
                language=language,
                as_of_date=as_of_date,
            )
            for source_field, source_code, language, _ in prepared
        )

    def _resolve_target(self, mapping: LocalMapping) -> tuple[Concept, ...]:
        if mapping.target_concept_id is not None:
            concept = self.concept_lookup.lookup_by_id(mapping.target_concept_id)
            return () if concept is None else (concept,)
        if mapping.target_vocabulary_id is None or mapping.target_concept_code is None:
            return ()
        return self.concept_lookup.lookup_by_code(
            mapping.target_vocabulary_id,
            mapping.target_concept_code,
        )

    def _target_issues(
        self,
        concept: Concept,
        mapping: LocalMapping,
        expected_domain: str | None,
        as_of: date,
    ) -> tuple[str, ...]:
        issues: list[str] = []
        if concept.invalid_reason is not None:
            issues.append("target_concept_invalid")
        if concept.standard_concept != "S":
            issues.append("target_concept_not_standard")
        if expected_domain is None:
            issues.append("target_domain_not_configured")
        elif concept.domain_id != expected_domain:
            issues.append("target_concept_wrong_domain")
        if (
            concept.valid_start_date is None
            or concept.valid_end_date is None
            or not concept.valid_start_date <= as_of <= concept.valid_end_date
        ):
            issues.append("target_concept_outside_validity")
        installed_version = self.vocabulary_repository.get_vocabulary_version(
            concept.vocabulary_id
        )
        if (
            mapping.vocabulary_version == "unspecified"
            or installed_version is None
            or installed_version != mapping.vocabulary_version
        ):
            issues.append("vocabulary_version_mismatch")
        return tuple(issues)

    @staticmethod
    def _result(
        status: MappingStatus,
        source_field: str,
        source_code: object,
        language: str,
        catalog_id: int | None,
        *issues: str,
        catalog_entry: OrbisCatalogEntry | None = None,
        local_code: str | None = None,
        local_mapping: LocalMapping | None = None,
        target_concept: Concept | None = None,
    ) -> OrbisCatalogResolution:
        return OrbisCatalogResolution(
            status=status,
            source_field=source_field,
            source_code=None if source_code is None else str(source_code),
            language=language,
            catalog_id=catalog_id,
            catalog_entry=catalog_entry,
            local_code=local_code,
            local_mapping=local_mapping,
            target_concept=target_concept,
            issues=tuple(issues),
        )


def _normalize_code(value: object) -> str:
    if value is None or value is pd.NA or value is pd.NaT or pd.isna(value):
        raise ValueError("catalog code must not be null")
    normalized = str(value).strip()
    if not normalized:
        raise ValueError("catalog code must not be empty")
    return normalized


def _optional_catalog_code(value: object) -> str | None:
    if value is None or pd.isna(value):
        return None
    normalized = str(value).strip()
    return normalized or None


def _normalize_language(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("language must not be empty")
    return value.strip()
