"""Discover ORBIS catalog bindings from database metadata without reading source rows."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
import json
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.engine import Engine

from extract.postgres_utils import read_only_connection
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.models import Concept
from shared.vocabulary.orbis_catalog import (
    CATALOG_FIELD_NAMES,
    CatalogFieldBinding,
    KNOWN_ORBIS_CATALOGS,
)


_SOURCE_FIELD_CANDIDATES = (
    ("natperson", "sex", 13060),
    ("fall_status", "fallstatus", 85656),
)
_CATALOG_KEY_FIELDS = ("dbuid", "lid", "cc")
_KNOWN_UNVERIFIED_VERSIONS = {"", "unverified", "unspecified", "unknown"}
_METADATA_TABLE_PATTERNS = [
    "%catalog%",
    "%metadata%",
    "%table%",
    "%column%",
    "%field%",
    "%ref%",
]


@dataclass(frozen=True)
class SourceColumnMetadata:
    table_name: str
    column_name: str
    data_type: str
    udt_name: str
    is_nullable: bool
    comment: str | None = None
    foreign_key_targets: tuple[str, ...] = ()
    table_constraints: tuple[str, ...] = ()

    @property
    def source_field(self) -> str:
        return f"ORBIS.{self.table_name}.{self.column_name}"


@dataclass(frozen=True)
class CatalogKeyProfile:
    key_field: str
    entry_count: int
    non_null_count: int
    distinct_count: int

    @property
    def is_complete(self) -> bool:
        return self.entry_count > 0 and self.non_null_count == self.entry_count

    @property
    def is_unique(self) -> bool:
        return self.is_complete and self.distinct_count == self.entry_count


@dataclass(frozen=True)
class CatalogMetadataProfile:
    catalog_id: int
    entry_count: int
    keys: tuple[CatalogKeyProfile, ...]
    languages: tuple[str, ...]
    constraints: tuple[str, ...] = ()

    def key_profile(self, key_field: str) -> CatalogKeyProfile | None:
        return next((key for key in self.keys if key.key_field == key_field), None)


@dataclass(frozen=True)
class CatalogBindingDiscovery:
    source_field: str
    source_table: str
    source_column: str
    source_data_type: str | None
    candidate_catalog_ids: tuple[int, ...]
    candidate_input_keys: tuple[str, ...]
    candidate_mapping_keys: tuple[str, ...]
    input_code_field: str | None
    mapping_code_field: str | None
    binding_status: Literal["verified", "pending_review"]
    ambiguity_status: Literal["none", "ambiguous", "resolved_by_metadata"]
    confidence_classification: Literal["high", "low", "none"]
    evidence_sources: tuple[str, ...]
    metadata_evidence: tuple[str, ...]
    remaining_verification_requirements: tuple[str, ...]
    provenance: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_table": self.source_table,
            "source_column": self.source_column,
            "source_field": self.source_field,
            "source_data_type": self.source_data_type,
            "candidate_catalog_ids": list(self.candidate_catalog_ids),
            "candidate_input_keys": list(self.candidate_input_keys),
            "candidate_mapping_keys": list(self.candidate_mapping_keys),
            "input_code_field": self.input_code_field,
            "mapping_code_field": self.mapping_code_field,
            "binding_status": self.binding_status,
            "ambiguity_status": self.ambiguity_status,
            "confidence_classification": self.confidence_classification,
            "evidence_sources": list(self.evidence_sources),
            "metadata_evidence": list(self.metadata_evidence),
            "remaining_verification_requirements": list(
                self.remaining_verification_requirements
            ),
            "provenance": self.provenance,
        }

    def as_field_binding(self) -> CatalogFieldBinding | None:
        if len(self.candidate_catalog_ids) != 1:
            return None
        return CatalogFieldBinding(
            source_field=self.source_field,
            catalog_id=self.candidate_catalog_ids[0],
            input_code_field=self.input_code_field,
            mapping_code_field=self.mapping_code_field,
            binding_status=self.binding_status,
            binding_provenance=self.provenance,
        )


@dataclass(frozen=True)
class CatalogDiscoverySnapshot:
    transaction_read_only: bool
    source_columns: tuple[SourceColumnMetadata, ...]
    catalog_profiles: tuple[CatalogMetadataProfile, ...]
    metadata_tables: tuple[str, ...]


def discover_source_catalog_key_coverage(
    engine: Engine,
    snapshot: CatalogDiscoverySnapshot,
    *,
    source_schema: str = "orbis",
) -> dict[str, Any]:
    """Compare source values to catalog keys and return aggregate counts only."""
    if engine.dialect.name != "postgresql":
        raise ValueError("ORBIS catalog key coverage requires a PostgreSQL engine")
    if not source_schema:
        raise ValueError("source_schema must not be empty")

    fields = [
        (
            _find_source_column(snapshot.source_columns, table_name, column_name),
            catalog_id,
        )
        for table_name, column_name, catalog_id in _SOURCE_FIELD_CANDIDATES
    ]
    fields.extend(
        (column, 12511)
        for column in snapshot.source_columns
        if column.table_name == "fall_aufenthalt"
        and column.column_name.startswith("movementtype")
    )

    results: list[dict[str, Any]] = []
    with read_only_connection(engine) as connection:
        transaction_read_only = str(
            connection.exec_driver_sql("SHOW transaction_read_only").scalar_one()
        ).lower() == "on"
        if not transaction_read_only:
            raise RuntimeError("ORBIS key coverage transaction is not read-only")

        preparer = connection.dialect.identifier_preparer
        quoted_schema = preparer.quote_schema(source_schema)
        for source_column, catalog_id in fields:
            if not source_column.data_type:
                results.append(
                    _source_catalog_key_coverage_report(
                        source_column.source_field,
                        catalog_id,
                        source_column_available=False,
                        metrics=None,
                    )
                )
                continue

            query = _catalog_key_coverage_query(
                quoted_schema,
                preparer.quote(source_column.table_name),
                preparer.quote(source_column.column_name),
                preparer.quote("catalogdef"),
                preparer.quote("catalogid"),
                preparer.quote("dbuid"),
                preparer.quote("lid"),
            )
            metrics = connection.execute(
                text(query),
                {"catalog_id": catalog_id},
            ).mappings().one()
            results.append(
                _source_catalog_key_coverage_report(
                    source_column.source_field,
                    catalog_id,
                    source_column_available=True,
                    metrics=metrics,
                )
            )

    return {
        "transaction_read_only": transaction_read_only,
        "source_code_values_returned": False,
        "source_code_frequency_tables_returned": False,
        "binding_verification_performed": False,
        "fields": results,
    }


def _catalog_key_coverage_query(
    quoted_schema: str,
    quoted_source_table: str,
    quoted_source_column: str,
    quoted_catalog_table: str,
    quoted_catalog_id: str,
    quoted_dbuid: str,
    quoted_lid: str,
) -> str:
    return f"""
        WITH source_codes AS (
            SELECT CAST(source.{quoted_source_column} AS TEXT) AS source_code,
                   COUNT(*) AS source_rows
            FROM {quoted_schema}.{quoted_source_table} AS source
            WHERE source.{quoted_source_column} IS NOT NULL
            GROUP BY CAST(source.{quoted_source_column} AS TEXT)
        ),
        catalog_entries AS (
            SELECT CAST(catalog.{quoted_dbuid} AS TEXT) AS dbuid_code,
                   CAST(catalog.{quoted_lid} AS TEXT) AS lid_code
            FROM {quoted_schema}.{quoted_catalog_table} AS catalog
            WHERE catalog.{quoted_catalog_id} = :catalog_id
        ),
        dbuid_keys AS (
            SELECT dbuid_code AS source_code, COUNT(*) AS entry_count
            FROM catalog_entries
            WHERE dbuid_code IS NOT NULL
            GROUP BY dbuid_code
        ),
        lid_keys AS (
            SELECT lid_code AS source_code, COUNT(*) AS entry_count
            FROM catalog_entries
            WHERE lid_code IS NOT NULL
            GROUP BY lid_code
        ),
        same_entry_keys AS (
            SELECT dbuid_code AS source_code, COUNT(*) AS entry_count
            FROM catalog_entries
            WHERE dbuid_code IS NOT NULL
              AND dbuid_code = lid_code
            GROUP BY dbuid_code
        ),
        different_entry_keys AS (
            SELECT dbuid_match.dbuid_code AS source_code, COUNT(*) AS entry_count
            FROM catalog_entries AS dbuid_match
            JOIN catalog_entries AS lid_match
              ON lid_match.lid_code = dbuid_match.dbuid_code
             AND lid_match.dbuid_code <> dbuid_match.dbuid_code
            WHERE dbuid_match.dbuid_code IS NOT NULL
            GROUP BY dbuid_match.dbuid_code
        ),
        matched_codes AS (
            SELECT source_codes.source_code,
                   source_codes.source_rows,
                   COALESCE(dbuid_keys.entry_count, 0) AS dbuid_entries,
                   COALESCE(lid_keys.entry_count, 0) AS lid_entries,
                   COALESCE(same_entry_keys.entry_count, 0) AS same_entry_matches,
                   COALESCE(different_entry_keys.entry_count, 0) AS different_entry_matches
            FROM source_codes
            LEFT JOIN dbuid_keys
              ON dbuid_keys.source_code = source_codes.source_code
            LEFT JOIN lid_keys
              ON lid_keys.source_code = source_codes.source_code
            LEFT JOIN same_entry_keys
              ON same_entry_keys.source_code = source_codes.source_code
            LEFT JOIN different_entry_keys
              ON different_entry_keys.source_code = source_codes.source_code
        )
        SELECT COUNT(*) AS distinct_source_codes,
               COALESCE(SUM(source_rows), 0) AS non_null_source_rows,
               SUM(CASE WHEN dbuid_entries > 0 THEN 1 ELSE 0 END)
                   AS dbuid_matched_distinct_codes,
               COALESCE(SUM(CASE WHEN dbuid_entries > 0 THEN source_rows ELSE 0 END), 0)
                   AS dbuid_matched_rows,
               SUM(CASE WHEN lid_entries > 0 THEN 1 ELSE 0 END)
                   AS lid_matched_distinct_codes,
               COALESCE(SUM(CASE WHEN lid_entries > 0 THEN source_rows ELSE 0 END), 0)
                   AS lid_matched_rows,
               SUM(CASE WHEN dbuid_entries = 0 AND lid_entries = 0 THEN 1 ELSE 0 END)
                   AS unmatched_distinct_codes,
               COALESCE(SUM(
                   CASE WHEN dbuid_entries = 0 AND lid_entries = 0
                        THEN source_rows ELSE 0 END
               ), 0) AS unmatched_source_rows,
               SUM(CASE WHEN dbuid_entries > 0 AND lid_entries > 0 THEN 1 ELSE 0 END)
                   AS both_key_distinct_codes,
               COALESCE(SUM(
                   CASE WHEN dbuid_entries > 0 AND lid_entries > 0
                        THEN source_rows ELSE 0 END
               ), 0) AS both_key_source_rows,
               SUM(CASE WHEN dbuid_entries > 1 THEN 1 ELSE 0 END)
                   AS dbuid_ambiguous_distinct_codes,
               SUM(CASE WHEN lid_entries > 1 THEN 1 ELSE 0 END)
                   AS lid_ambiguous_distinct_codes,
               SUM(CASE WHEN same_entry_matches > 0 THEN 1 ELSE 0 END)
                   AS same_entry_overlap_distinct_codes,
               SUM(CASE WHEN different_entry_matches > 0 THEN 1 ELSE 0 END)
                   AS different_entry_overlap_distinct_codes
        FROM matched_codes
    """


def _source_catalog_key_coverage_report(
    source_field: str,
    catalog_id: int,
    *,
    source_column_available: bool,
    metrics: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if metrics is None:
        return {
            "source_field": source_field,
            "candidate_catalog_id": catalog_id,
            "source_column_available": source_column_available,
            "status": "source_column_missing",
            "binding_status": "pending_review",
            "evidence_classification": "not_evaluated",
        }

    counts = {
        key: int(metrics[key] or 0)
        for key in (
            "distinct_source_codes",
            "non_null_source_rows",
            "dbuid_matched_distinct_codes",
            "dbuid_matched_rows",
            "lid_matched_distinct_codes",
            "lid_matched_rows",
            "unmatched_distinct_codes",
            "unmatched_source_rows",
            "both_key_distinct_codes",
            "both_key_source_rows",
            "dbuid_ambiguous_distinct_codes",
            "lid_ambiguous_distinct_codes",
            "same_entry_overlap_distinct_codes",
            "different_entry_overlap_distinct_codes",
        )
    }
    dbuid_rows = counts["dbuid_matched_rows"]
    lid_rows = counts["lid_matched_rows"]
    dbuid_codes = counts["dbuid_matched_distinct_codes"]
    lid_codes = counts["lid_matched_distinct_codes"]
    if dbuid_rows == lid_rows:
        stronger_by_rows = "tie"
    else:
        stronger_by_rows = "dbuid" if dbuid_rows > lid_rows else "lid"
    if dbuid_codes == lid_codes:
        stronger_by_codes = "tie"
    else:
        stronger_by_codes = "dbuid" if dbuid_codes > lid_codes else "lid"

    rows_total = counts["non_null_source_rows"]
    codes_total = counts["distinct_source_codes"]
    return {
        "source_field": source_field,
        "candidate_catalog_id": catalog_id,
        "source_column_available": source_column_available,
        "status": "aggregate_compared",
        "binding_status": "pending_review",
        "evidence_classification": "aggregate_value_correspondence_only",
        "non_null_source_value_count": rows_total,
        "distinct_source_code_count": codes_total,
        "dbuid": {
            "matched_source_value_count": dbuid_rows,
            "matched_distinct_code_count": dbuid_codes,
            "source_value_match_percent": _percentage(dbuid_rows, rows_total),
            "distinct_code_match_percent": _percentage(dbuid_codes, codes_total),
            "ambiguous_distinct_code_count": counts["dbuid_ambiguous_distinct_codes"],
        },
        "lid": {
            "matched_source_value_count": lid_rows,
            "matched_distinct_code_count": lid_codes,
            "source_value_match_percent": _percentage(lid_rows, rows_total),
            "distinct_code_match_percent": _percentage(lid_codes, codes_total),
            "ambiguous_distinct_code_count": counts["lid_ambiguous_distinct_codes"],
        },
        "unmatched_by_either_key": {
            "source_value_count": counts["unmatched_source_rows"],
            "distinct_code_count": counts["unmatched_distinct_codes"],
            "source_value_percent": _percentage(
                counts["unmatched_source_rows"], rows_total
            ),
            "distinct_code_percent": _percentage(
                counts["unmatched_distinct_codes"], codes_total
            ),
        },
        "key_interpretation_ambiguity": {
            "matches_both_keys_distinct_code_count": counts["both_key_distinct_codes"],
            "matches_both_keys_source_value_count": counts["both_key_source_rows"],
            "both_keys_match_same_entry_distinct_code_count": counts[
                "same_entry_overlap_distinct_codes"
            ],
            "both_keys_match_different_entries_distinct_code_count": counts[
                "different_entry_overlap_distinct_codes"
            ],
        },
        "stronger_coverage": {
            "by_source_value_count": stronger_by_rows,
            "by_distinct_code_count": stronger_by_codes,
        },
    }


def _percentage(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator * 100 / denominator, 4)


def discover_catalog_binding(
    source_column: SourceColumnMetadata,
    candidate_catalog_ids: Iterable[int],
    catalog_profiles: Iterable[CatalogMetadataProfile],
) -> CatalogBindingDiscovery:
    """Verify a field binding only when a structured database declaration proves it."""
    catalog_ids = tuple(dict.fromkeys(candidate_catalog_ids))
    if not catalog_ids or any(catalog_id not in KNOWN_ORBIS_CATALOGS for catalog_id in catalog_ids):
        raise ValueError("candidate_catalog_ids must contain supported ORBIS catalogs")
    profiles = {profile.catalog_id: profile for profile in catalog_profiles}
    field_profiles = {
        catalog_id: profiles[catalog_id]
        for catalog_id in catalog_ids
        if catalog_id in profiles
    }

    available_keys = {
        key.key_field
        for profile in field_profiles.values()
        for key in profile.keys
        if key.is_unique
    }
    key_candidates = tuple(
        field for field in CATALOG_FIELD_NAMES if field in available_keys
    )
    metadata_evidence = [
        f"column type: {source_column.data_type} ({source_column.udt_name})",
        "column comment: present" if source_column.comment else "column comment: absent",
        (
            "foreign-key targets: " + ", ".join(source_column.foreign_key_targets)
            if source_column.foreign_key_targets
            else "foreign-key targets: none"
        ),
    ]
    if source_column.table_constraints:
        metadata_evidence.extend(
            f"table constraint: {constraint}" for constraint in source_column.table_constraints
        )
    metadata_evidence.extend(
        f"catalog {catalog_id}: "
        + (
            f"{profile.entry_count} entries; usable keys "
            + ", ".join(
                key.key_field
                for key in profile.keys
                if key.is_unique
            )
            if (profile := profiles.get(catalog_id)) is not None
            else "catalog metadata unavailable"
        )
        for catalog_id in catalog_ids
    )

    declarations, declaration_error = _parse_binding_comment(
        source_column.comment,
        source_column.source_field,
    )
    evidence_sources = [
        "information_schema.columns",
        "pg_catalog.pg_constraint",
        "pg_catalog.pg_description",
        "orbis.catalogdef",
        "orbis.catalogtext",
        "orbis.v_catalog_lang",
    ]
    if source_column.comment:
        evidence_sources.append("pg_catalog.col_description")

    explicit = declarations[0] if len(declarations) == 1 else None
    verified = (
        explicit is not None
        and explicit["catalog_id"] in catalog_ids
        and explicit["catalog_id"] in field_profiles
        and explicit["input_code_field"] in CATALOG_FIELD_NAMES
        and explicit["mapping_code_field"] in CATALOG_FIELD_NAMES
        and _key_is_available(
            field_profiles[explicit["catalog_id"]],
            explicit["input_code_field"],
        )
        and _key_is_available(
            field_profiles[explicit["catalog_id"]],
            explicit["mapping_code_field"],
        )
    )
    ambiguity = "none"
    if explicit is not None and verified:
        ambiguity = "resolved_by_metadata"
    elif len(declarations) > 1 or len(catalog_ids) > 1 or len(key_candidates) > 1:
        ambiguity = "ambiguous"

    requirements: list[str] = []
    if verified:
        metadata_evidence.append(
            "structured column metadata explicitly declares catalog ID and both key fields"
        )
        metadata_evidence.append(
            "structured binding provenance: " + explicit["provenance"]
        )
        requirements.append(
            "Clinical approval of any local-to-OMOP mapping remains separate."
        )
        input_code_field = explicit["input_code_field"]
        mapping_code_field = explicit["mapping_code_field"]
        provenance = explicit["provenance"]
        confidence: Literal["high", "low", "none"] = "high"
        status: Literal["verified", "pending_review"] = "verified"
    else:
        if declaration_error:
            metadata_evidence.append("structured binding metadata: invalid or conflicting")
        else:
            metadata_evidence.append("structured binding metadata: absent")
        requirements.append(
            "Source owner must document the exact source-field to catalog-ID relationship."
        )
        requirements.append(
            "Confirm whether source values use dbuid, lid, or cc, and separately "
            "which catalog field is the reviewed local-mapping key."
        )
        if source_column.table_name == "fall_aufenthalt":
            requirements.append(
                "Confirm which movementtype field, if any, is governed by catalog 12511."
            )
        if len(catalog_ids) > 1:
            requirements.append("Disambiguate the candidate catalog IDs with source metadata.")
        if len(key_candidates) > 1:
            requirements.append("Disambiguate the candidate catalog key fields with source metadata.")
        input_code_field = None
        mapping_code_field = None
        provenance = None
        confidence = "low" if source_column.comment or source_column.foreign_key_targets else "none"
        status = "pending_review"

    return CatalogBindingDiscovery(
        source_field=source_column.source_field,
        source_table=source_column.table_name,
        source_column=source_column.column_name,
        source_data_type=source_column.data_type,
        candidate_catalog_ids=catalog_ids,
        candidate_input_keys=key_candidates,
        candidate_mapping_keys=key_candidates,
        input_code_field=input_code_field,
        mapping_code_field=mapping_code_field,
        binding_status=status,
        ambiguity_status=ambiguity,
        confidence_classification=confidence,
        evidence_sources=tuple(evidence_sources),
        metadata_evidence=tuple(metadata_evidence),
        remaining_verification_requirements=tuple(requirements),
        provenance=provenance,
    )


def discover_orbis_catalog_metadata(
    engine: Engine,
    *,
    source_schema: str = "orbis",
) -> CatalogDiscoverySnapshot:
    """Read only ORBIS schema and catalog metadata; never select source records."""
    if engine.dialect.name != "postgresql":
        raise ValueError("ORBIS catalog discovery requires a PostgreSQL engine")
    if not source_schema:
        raise ValueError("source_schema must not be empty")

    with read_only_connection(engine) as connection:
        quoted_schema = connection.dialect.identifier_preparer.quote_schema(source_schema)
        transaction_read_only = str(
            connection.exec_driver_sql("SHOW transaction_read_only").scalar_one()
        ).lower() == "on"
        if not transaction_read_only:
            raise RuntimeError("PostgreSQL discovery transaction is not read-only")

        source_rows = connection.execute(
            text(
                """
                SELECT columns.table_name, columns.column_name, columns.data_type,
                       columns.udt_name, columns.is_nullable,
                       pg_catalog.col_description(
                           tables.oid, attributes.attnum
                       ) AS column_comment
                FROM information_schema.columns AS columns
                JOIN pg_catalog.pg_namespace AS namespaces
                  ON namespaces.nspname = columns.table_schema
                JOIN pg_catalog.pg_class AS tables
                  ON tables.relnamespace = namespaces.oid
                 AND tables.relname = columns.table_name
                JOIN pg_catalog.pg_attribute AS attributes
                  ON attributes.attrelid = tables.oid
                 AND attributes.attname = columns.column_name
                 AND attributes.attnum > 0
                 AND NOT attributes.attisdropped
                WHERE columns.table_schema = :schema
                  AND (
                    (columns.table_name = 'natperson' AND columns.column_name = 'sex')
                    OR (
                      columns.table_name = 'fall_status'
                      AND columns.column_name = 'fallstatus'
                    )
                    OR (
                      columns.table_name = 'fall_aufenthalt'
                      AND columns.column_name LIKE 'movementtype%'
                    )
                  )
                ORDER BY columns.table_name, columns.column_name
                """
            ),
            {"schema": source_schema},
        ).mappings().all()

        constraint_rows = connection.execute(
            text(
                """
                SELECT source.relname AS table_name,
                       pg_catalog.pg_get_constraintdef(constraints.oid, true) AS definition
                FROM pg_catalog.pg_constraint AS constraints
                JOIN pg_catalog.pg_class AS source
                  ON source.oid = constraints.conrelid
                JOIN pg_catalog.pg_namespace AS namespaces
                  ON namespaces.oid = source.relnamespace
                WHERE namespaces.nspname = :schema
                  AND source.relname IN (
                    'natperson', 'fall_status', 'fall_aufenthalt',
                    'catalogdef', 'catalogtext', 'v_catalog_lang'
                  )
                ORDER BY source.relname, constraints.conname
                """
            ),
            {"schema": source_schema},
        ).mappings().all()

        foreign_key_rows = connection.execute(
            text(
                """
                SELECT key_columns.table_name, key_columns.column_name,
                       foreign_columns.table_schema AS referenced_schema,
                       foreign_columns.table_name AS referenced_table,
                       foreign_columns.column_name AS referenced_column
                FROM information_schema.key_column_usage AS key_columns
                JOIN information_schema.table_constraints AS constraints
                  ON constraints.constraint_schema = key_columns.constraint_schema
                 AND constraints.constraint_name = key_columns.constraint_name
                 AND constraints.table_schema = key_columns.table_schema
                 AND constraints.table_name = key_columns.table_name
                JOIN information_schema.constraint_column_usage AS foreign_columns
                  ON foreign_columns.constraint_schema = key_columns.constraint_schema
                 AND foreign_columns.constraint_name = key_columns.constraint_name
                WHERE key_columns.table_schema = :schema
                  AND key_columns.table_name IN (
                    'natperson', 'fall_status', 'fall_aufenthalt'
                  )
                  AND constraints.constraint_type = 'FOREIGN KEY'
                ORDER BY key_columns.table_name, key_columns.column_name
                """
            ),
            {"schema": source_schema},
        ).mappings().all()

        metadata_table_rows = connection.execute(
            text(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = :schema
                  AND (
                    table_name ILIKE ANY(:patterns)
                  )
                ORDER BY table_name
                """
            ),
            {"schema": source_schema, "patterns": _METADATA_TABLE_PATTERNS},
        ).mappings().all()

        required_catalog_tables = {"catalogdef", "catalogtext", "v_catalog_lang"}
        available_catalog_tables = {str(row["table_name"]) for row in metadata_table_rows}
        missing_catalog_tables = sorted(required_catalog_tables - available_catalog_tables)
        if missing_catalog_tables:
            raise ValueError(
                "ORBIS schema is missing required catalog metadata tables: "
                + ", ".join(missing_catalog_tables)
            )

        catalog_rows = connection.execute(
            text(
                f"""
                SELECT catalogid, count(*) AS entry_count,
                       count(*) FILTER (WHERE dbuid IS NOT NULL) AS dbuid_non_null,
                       count(DISTINCT dbuid) AS dbuid_distinct,
                       count(*) FILTER (WHERE lid IS NOT NULL) AS lid_non_null,
                       count(DISTINCT lid) AS lid_distinct,
                       count(*) FILTER (WHERE cc IS NOT NULL) AS cc_non_null,
                       count(DISTINCT cc) AS cc_distinct
                FROM {quoted_schema}.catalogdef
                WHERE catalogid = ANY(:catalog_ids)
                GROUP BY catalogid
                ORDER BY catalogid
                """
            ),
            {"catalog_ids": list(KNOWN_ORBIS_CATALOGS)},
        ).mappings().all()

        catalog_columns = connection.execute(
            text(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = :schema
                  AND table_name IN ('catalogtext', 'v_catalog_lang')
                """
            ),
            {"schema": source_schema},
        ).mappings().all()
        language_columns = {
            str(row["table_name"]): str(row["column_name"])
            for row in catalog_columns
            if row["column_name"] in {"language", "lang"}
        }
        language_counts: dict[int, set[str]] = {
            catalog_id: set() for catalog_id in KNOWN_ORBIS_CATALOGS
        }
        for table_name in ("catalogtext", "v_catalog_lang"):
            language_column = language_columns.get(table_name)
            if language_column is None:
                continue
            language_rows = connection.execute(
                text(
                    f"""
                    SELECT catalogid, {language_column} AS language
                    FROM {quoted_schema}.{table_name}
                    WHERE catalogid = ANY(:catalog_ids)
                    GROUP BY catalogid, {language_column}
                    ORDER BY catalogid, {language_column}
                    """
                ),
                {"catalog_ids": list(KNOWN_ORBIS_CATALOGS)},
            ).mappings().all()
            for row in language_rows:
                language_counts[int(row["catalogid"])].add(str(row["language"]))

    foreign_keys_by_column: dict[tuple[str, str], list[str]] = {}
    for row in foreign_key_rows:
        foreign_keys_by_column.setdefault(
            (str(row["table_name"]), str(row["column_name"])), []
        ).append(
            f"{row['referenced_schema']}.{row['referenced_table']}."
            f"{row['referenced_column']}"
        )
    constraints_by_table: dict[str, list[str]] = {}
    for row in constraint_rows:
        constraints_by_table.setdefault(str(row["table_name"]), []).append(
            str(row["definition"])
        )

    source_columns = [
        SourceColumnMetadata(
            table_name=str(row["table_name"]),
            column_name=str(row["column_name"]),
            data_type=str(row["data_type"]),
            udt_name=str(row["udt_name"]),
            is_nullable=str(row["is_nullable"]).upper() == "YES",
            comment=None if row["column_comment"] is None else str(row["column_comment"]),
            foreign_key_targets=tuple(
                foreign_keys_by_column.get(
                    (str(row["table_name"]), str(row["column_name"])), ()
                )
            ),
            table_constraints=tuple(constraints_by_table.get(str(row["table_name"]), ())),
        )
        for row in source_rows
    ]
    found_fields = {(column.table_name, column.column_name) for column in source_columns}
    for table_name, column_name, _ in _SOURCE_FIELD_CANDIDATES:
        if (table_name, column_name) not in found_fields:
            source_columns.append(
                SourceColumnMetadata(
                    table_name=table_name,
                    column_name=column_name,
                    data_type="",
                    udt_name="",
                    is_nullable=True,
                    table_constraints=tuple(constraints_by_table.get(table_name, ())),
                )
            )
    if not any(column.table_name == "fall_aufenthalt" for column in source_columns):
        source_columns.append(
            SourceColumnMetadata(
                table_name="fall_aufenthalt",
                column_name="movementtype",
                data_type="",
                udt_name="",
                is_nullable=True,
                table_constraints=tuple(constraints_by_table.get("fall_aufenthalt", ())),
            )
        )

    profiles: list[CatalogMetadataProfile] = []
    for row in catalog_rows:
        catalog_id = int(row["catalogid"])
        entry_count = int(row["entry_count"])
        keys = tuple(
            CatalogKeyProfile(
                key_field=key_field,
                entry_count=entry_count,
                non_null_count=int(row[f"{key_field}_non_null"]),
                distinct_count=int(row[f"{key_field}_distinct"]),
            )
            for key_field in _CATALOG_KEY_FIELDS
        )
        profiles.append(
            CatalogMetadataProfile(
                catalog_id=catalog_id,
                entry_count=entry_count,
                keys=keys,
                languages=tuple(sorted(language_counts.get(catalog_id, set()))),
                constraints=tuple(constraints_by_table.get("catalogdef", ())),
            )
        )

    return CatalogDiscoverySnapshot(
        transaction_read_only=transaction_read_only,
        source_columns=tuple(
            sorted(source_columns, key=lambda column: (column.table_name, column.column_name))
        ),
        catalog_profiles=tuple(profiles),
        metadata_tables=tuple(sorted(available_catalog_tables)),
    )


def build_catalog_discovery_report(
    snapshot: CatalogDiscoverySnapshot,
) -> dict[str, Any]:
    """Create an aggregate metadata report with no source-row values."""
    discoveries: list[CatalogBindingDiscovery] = []
    for table_name, column_name, catalog_id in _SOURCE_FIELD_CANDIDATES:
        source_column = _find_source_column(snapshot.source_columns, table_name, column_name)
        discoveries.append(
            discover_catalog_binding(source_column, (catalog_id,), snapshot.catalog_profiles)
        )

    movement_fields = [
        column
        for column in snapshot.source_columns
        if column.table_name == "fall_aufenthalt"
        and column.column_name.startswith("movementtype")
    ]
    for source_column in movement_fields:
        discoveries.append(
            discover_catalog_binding(source_column, (12511,), snapshot.catalog_profiles)
        )

    catalog_summary = [
        {
            "catalog_id": profile.catalog_id,
            "entry_count": profile.entry_count,
            "keys": [
                {
                    "field": key.key_field,
                    "entry_count": key.entry_count,
                    "non_null_count": key.non_null_count,
                    "distinct_count": key.distinct_count,
                    "unique": key.is_unique,
                }
                for key in profile.keys
            ],
            "localized_languages": list(profile.languages),
            "metadata_constraints": list(profile.constraints),
        }
        for profile in snapshot.catalog_profiles
    ]
    return {
        "transaction_read_only": snapshot.transaction_read_only,
        "source_code_values_aggregated": False,
        "source_code_values_returned": False,
        "metadata_tables_found": list(snapshot.metadata_tables),
        "catalogs": catalog_summary,
        "field_bindings": [discovery.to_dict() for discovery in discoveries],
    }


def load_configured_concept_expectations(
    person_config: Mapping[str, Any],
    visit_config: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    """Combine configured PERSON and VISIT concept expectations without approving them."""
    expectations: dict[int, dict[str, Any]] = {}
    for config_name, config in (
        ("PERSON", person_config),
        ("VISIT_OCCURRENCE", visit_config),
    ):
        for target in config.get("target_concepts", ()):
            concept_id = int(target["concept_id"])
            expectation = expectations.setdefault(
                concept_id,
                {"concept_id": concept_id, "configured_by": [], "expectations": []},
            )
            expectation["configured_by"].append(config_name)
            expectation["expectations"].append(dict(target))
    return tuple(expectations[key] for key in sorted(expectations))


def validate_configured_concepts(
    lookup: ConceptLookup,
    expectations: Iterable[Mapping[str, Any]],
    *,
    as_of_date: date | None = None,
) -> tuple[dict[str, Any], ...]:
    """Validate configured target metadata while keeping missing expectations unverified."""
    as_of = as_of_date or date.today()
    expectation_rows = tuple(expectations)
    concept_ids = [int(row["concept_id"]) for row in expectation_rows]
    concepts = lookup.lookup_by_ids(concept_ids)
    versions_by_vocabulary = {
        concept.vocabulary_id: lookup.repository.get_vocabulary_version(concept.vocabulary_id)
        for concept in concepts.values()
        if concept is not None
    }
    results: list[dict[str, Any]] = []
    for expectation in expectation_rows:
        concept_id = int(expectation["concept_id"])
        configured_by = tuple(expectation.get("configured_by", ()))
        target_expectations = tuple(expectation.get("expectations", ()))
        concept = concepts.get(concept_id)
        issues: set[str] = set()
        unverified: set[str] = set()
        if concept is None:
            issues.add("concept_not_found")
            installed_version = None
        else:
            installed_version = versions_by_vocabulary.get(concept.vocabulary_id)
            _compare_expected_field(target_expectations, "concept_name", concept.concept_name, issues)
            _compare_expected_field(target_expectations, "vocabulary_id", concept.vocabulary_id, issues, unverified)
            _compare_expected_field(target_expectations, "domain_id", concept.domain_id, issues, unverified)
            _compare_expected_field(
                target_expectations,
                "standard_concept",
                concept.standard_concept,
                issues,
                unverified,
            )
            if concept.invalid_reason is not None:
                issues.add("invalid_reason_present")
            if (
                concept.valid_start_date is None
                or concept.valid_end_date is None
                or not concept.valid_start_date <= as_of <= concept.valid_end_date
            ):
                issues.add("outside_validity_dates")
            expected_versions = {
                str(item.get("vocabulary_version", "")).strip()
                for item in target_expectations
                if str(item.get("vocabulary_version", "")).strip().lower()
                not in _KNOWN_UNVERIFIED_VERSIONS
            }
            if not expected_versions:
                unverified.add("expected_vocabulary_version_not_configured")
            elif len(expected_versions) > 1:
                issues.add("conflicting_configured_vocabulary_versions")
            if installed_version is None:
                unverified.add("installed_vocabulary_version_missing")
            elif expected_versions and len(expected_versions) == 1:
                if installed_version != next(iter(expected_versions)):
                    issues.add("vocabulary_version_mismatch")

        if issues:
            status = "invalid"
        elif unverified:
            status = "unverified"
        else:
            status = "valid"
        results.append(
            {
                "concept_id": concept_id,
                "configured_by": list(configured_by),
                "concept_exists": concept is not None,
                "status": status,
                "expected": [dict(item) for item in target_expectations],
                "actual": _concept_metadata(concept, installed_version),
                "issues": sorted(issues),
                "unverified_requirements": sorted(unverified),
            }
        )
    return tuple(results)


def _compare_expected_field(
    expectations: tuple[Mapping[str, Any], ...],
    field_name: str,
    actual: object,
    issues: set[str],
    unverified: set[str] | None = None,
) -> None:
    configured = {
        str(item[field_name])
        for item in expectations
        if item.get(field_name) is not None
    }
    if not configured:
        if unverified is not None:
            unverified.add(f"expected_{field_name}_not_configured")
        return
    if len(configured) > 1:
        issues.add(f"conflicting_configured_{field_name}")
    elif actual is None:
        issues.add(f"{field_name}_mismatch")
    elif field_name == "concept_name":
        if str(actual).casefold() not in {value.casefold() for value in configured}:
            issues.add(f"{field_name}_mismatch")
    elif str(actual) not in configured:
        issues.add(f"{field_name}_mismatch")


def _concept_metadata(
    concept: Concept | None,
    installed_version: str | None,
) -> dict[str, Any] | None:
    if concept is None:
        return None
    return {
        "concept_name": concept.concept_name,
        "vocabulary_id": concept.vocabulary_id,
        "installed_vocabulary_version": installed_version,
        "domain_id": concept.domain_id,
        "standard_concept": concept.standard_concept,
        "invalid_reason": concept.invalid_reason,
        "valid_start_date": (
            None if concept.valid_start_date is None else concept.valid_start_date.isoformat()
        ),
        "valid_end_date": (
            None if concept.valid_end_date is None else concept.valid_end_date.isoformat()
        ),
    }


def _find_source_column(
    source_columns: Iterable[SourceColumnMetadata],
    table_name: str,
    column_name: str,
) -> SourceColumnMetadata:
    match = next(
        (
            column
            for column in source_columns
            if column.table_name == table_name and column.column_name == column_name
        ),
        None,
    )
    if match is None:
        return SourceColumnMetadata(table_name, column_name, "", "", True)
    return match


def _key_is_available(profile: CatalogMetadataProfile, key_field: str) -> bool:
    key = profile.key_profile(key_field)
    return key is not None and key.is_complete


def _parse_binding_comment(
    comment: str | None,
    source_field: str,
) -> tuple[tuple[dict[str, Any], ...], bool]:
    if not comment:
        return (), False
    try:
        payload = json.loads(comment)
    except json.JSONDecodeError:
        return (), False
    if not isinstance(payload, dict):
        return (), False
    raw = payload.get("orbis_catalog_binding")
    declarations = raw if isinstance(raw, list) else [raw]
    parsed: list[dict[str, Any]] = []
    for declaration in declarations:
        if not isinstance(declaration, dict):
            return (), raw is not None
        try:
            catalog_id = declaration["catalog_id"]
            input_code_field = declaration["input_code_field"]
            mapping_code_field = declaration["mapping_code_field"]
            provenance = declaration["provenance"]
        except KeyError:
            return (), True
        if (
            not isinstance(catalog_id, int)
            or isinstance(catalog_id, bool)
            or input_code_field not in CATALOG_FIELD_NAMES
            or mapping_code_field not in CATALOG_FIELD_NAMES
            or not isinstance(provenance, str)
            or not provenance.strip()
            or declaration.get("source_field", source_field) != source_field
        ):
            return (), True
        parsed.append(
            {
                "catalog_id": catalog_id,
                "input_code_field": input_code_field,
                "mapping_code_field": mapping_code_field,
                "provenance": provenance.strip(),
            }
        )
    return tuple(parsed), len(parsed) != 1
