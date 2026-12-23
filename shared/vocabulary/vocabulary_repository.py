"""Parameterized, read-only access to the OMOP vocabulary schema."""

from collections.abc import Iterable
from datetime import date, datetime
import re
from threading import RLock
from typing import Any

from sqlalchemy import MetaData, Table, func, inspect, select
from sqlalchemy.engine import Connection, Engine

from extract.postgres_utils import read_only_connection
from shared.vocabulary.models import (
    Concept,
    ConceptRelationship,
    IndexInfo,
    RelationshipCount,
    TableInfo,
    VocabularyDiscovery,
    VocabularyInfo,
)


VOCABULARY_TABLES = (
    "concept",
    "concept_relationship",
    "concept_ancestor",
    "concept_synonym",
    "vocabulary",
)
_SCHEMA_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CONCEPT_FIELDS = (
    "concept_id",
    "concept_name",
    "vocabulary_id",
    "concept_code",
    "domain_id",
    "standard_concept",
    "valid_start_date",
    "valid_end_date",
    "invalid_reason",
)


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _as_concept(row: Any) -> Concept:
    return Concept(
        concept_id=int(row["concept_id"]),
        concept_name=str(row["concept_name"]),
        vocabulary_id=str(row["vocabulary_id"]),
        concept_code=str(row["concept_code"]),
        domain_id=str(row["domain_id"]),
        standard_concept=(
            None if row["standard_concept"] is None else str(row["standard_concept"])
        ),
        valid_start_date=_as_date(row["valid_start_date"]),
        valid_end_date=_as_date(row["valid_end_date"]),
        invalid_reason=None if row["invalid_reason"] is None else str(row["invalid_reason"]),
    )


class VocabularyRepository:
    """Read vocabulary concepts and relationship metadata in bounded queries."""

    def __init__(
        self,
        engine: Engine,
        schema: str = "dev_omop",
        batch_size: int = 1000,
    ) -> None:
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        if not _SCHEMA_IDENTIFIER.fullmatch(schema):
            raise ValueError("schema must be a valid SQL identifier")
        self.engine = engine
        self.schema = schema
        self.batch_size = batch_size
        self._table_cache: dict[str, Table] = {}
        self._table_lock = RLock()

    def _table(self, connection: Connection, name: str) -> Table:
        """Reflect a table once per repository; the shape is static for one run.

        Before this cache every repository call re-reflected through ``pg_catalog`` - measured
        2026-12-23 as ~97 of ~99 seconds of a CONDITION single-load dry run. Reflection only
        reads the catalog, so caching never changes query semantics or read-only behaviour.
        """
        with self._table_lock:
            cached = self._table_cache.get(name)
        if cached is not None:
            return cached
        table = Table(name, MetaData(), schema=self.schema, autoload_with=connection)
        with self._table_lock:
            return self._table_cache.setdefault(name, table)

    def discover(self) -> VocabularyDiscovery:
        """Return vocabulary versions, aggregate counts, relationship types, and schema metadata."""
        with read_only_connection(self.engine) as connection:
            inspector = inspect(connection)
            available_tables = set(inspector.get_table_names(schema=self.schema))
            missing_tables = sorted(set(VOCABULARY_TABLES) - available_tables)
            if missing_tables:
                raise ValueError(
                    "Vocabulary schema is missing required tables: "
                    + ", ".join(missing_tables)
                )

            vocabulary = self._table(connection, "vocabulary")
            concept = self._table(connection, "concept")
            relationship = self._table(connection, "concept_relationship")

            concept_counts = {
                str(row["vocabulary_id"]): int(row["concept_count"])
                for row in connection.execute(
                    select(
                        concept.c.vocabulary_id,
                        func.count().label("concept_count"),
                    ).group_by(concept.c.vocabulary_id)
                ).mappings()
            }
            vocabulary_rows = connection.execute(
                select(
                    vocabulary.c.vocabulary_id,
                    vocabulary.c.vocabulary_name,
                    vocabulary.c.vocabulary_version,
                ).order_by(vocabulary.c.vocabulary_id)
            ).mappings()
            vocabularies = tuple(
                VocabularyInfo(
                    vocabulary_id=str(row["vocabulary_id"]),
                    vocabulary_name=str(row["vocabulary_name"]),
                    vocabulary_version=(
                        None
                        if row["vocabulary_version"] is None
                        else str(row["vocabulary_version"])
                    ),
                    concept_count=concept_counts.get(str(row["vocabulary_id"]), 0),
                )
                for row in vocabulary_rows
            )
            relationship_rows = connection.execute(
                select(
                    relationship.c.relationship_id,
                    func.count().label("row_count"),
                )
                .group_by(relationship.c.relationship_id)
                .order_by(relationship.c.relationship_id)
            ).mappings()
            relationships = tuple(
                RelationshipCount(
                    relationship_id=str(row["relationship_id"]),
                    row_count=int(row["row_count"]),
                )
                for row in relationship_rows
            )

            table_infos: list[TableInfo] = []
            for table_name in VOCABULARY_TABLES:
                columns = tuple(
                    column["name"]
                    for column in inspector.get_columns(table_name, schema=self.schema)
                )
                indexes = tuple(
                    IndexInfo(
                        name=str(index.get("name") or ""),
                        columns=tuple(index.get("column_names") or ()),
                        unique=bool(index.get("unique")),
                    )
                    for index in inspector.get_indexes(table_name, schema=self.schema)
                )
                table_infos.append(
                    TableInfo(table_name=table_name, columns=columns, indexes=indexes)
                )

        return VocabularyDiscovery(
            vocabularies=vocabularies,
            relationships=relationships,
            tables=tuple(table_infos),
        )

    def lookup_concepts_by_ids(self, concept_ids: Iterable[int]) -> dict[int, Concept]:
        """Fetch concept IDs in batches; missing IDs are omitted from the result."""
        ids = list(dict.fromkeys(self._validate_concept_id(value) for value in concept_ids))
        if not ids:
            return {}

        found: dict[int, Concept] = {}
        with read_only_connection(self.engine) as connection:
            concept = self._table(connection, "concept")
            for offset in range(0, len(ids), self.batch_size):
                batch = ids[offset : offset + self.batch_size]
                rows = connection.execute(
                    select(*(concept.c[field] for field in _CONCEPT_FIELDS)).where(
                        concept.c.concept_id.in_(batch)
                    )
                ).mappings()
                found.update(
                    (int(row["concept_id"]), _as_concept(row))
                    for row in rows
                )
        return found

    def get_vocabulary_version(self, vocabulary_id: str) -> str | None:
        """Return the installed version for one exact vocabulary identifier."""
        if not vocabulary_id:
            raise ValueError("vocabulary_id must not be empty")
        with read_only_connection(self.engine) as connection:
            vocabulary = self._table(connection, "vocabulary")
            result = connection.execute(
                select(vocabulary.c.vocabulary_version).where(
                    vocabulary.c.vocabulary_id == vocabulary_id
                )
            ).scalar_one_or_none()
        return None if result is None else str(result)

    def lookup_concepts_by_codes(
        self,
        vocabulary_id: str,
        concept_codes: Iterable[str],
    ) -> dict[str, tuple[Concept, ...]]:
        """Fetch exact vocabulary/code pairs in bounded batches."""
        if not vocabulary_id:
            raise ValueError("vocabulary_id must not be empty")
        codes = list(dict.fromkeys(self._validate_code(value) for value in concept_codes))
        results: dict[str, list[Concept]] = {code: [] for code in codes}
        if not codes:
            return {}

        with read_only_connection(self.engine) as connection:
            concept = self._table(connection, "concept")
            for offset in range(0, len(codes), self.batch_size):
                batch = codes[offset : offset + self.batch_size]
                rows = connection.execute(
                    select(*(concept.c[field] for field in _CONCEPT_FIELDS)).where(
                        concept.c.vocabulary_id == vocabulary_id,
                        concept.c.concept_code.in_(batch),
                    )
                ).mappings()
                for row in rows:
                    results[str(row["concept_code"])].append(_as_concept(row))
        return {code: tuple(values) for code, values in results.items()}

    def get_relationships(
        self,
        concept_id: int,
        relationship_id: str = "Maps to",
    ) -> tuple[ConceptRelationship, ...]:
        """Return all relationship rows for a source concept and exact relationship ID."""
        concept_id = self._validate_concept_id(concept_id)
        if not relationship_id:
            raise ValueError("relationship_id must not be empty")
        with read_only_connection(self.engine) as connection:
            relationship = self._table(connection, "concept_relationship")
            rows = connection.execute(
                select(
                    relationship.c.concept_id_1,
                    relationship.c.concept_id_2,
                    relationship.c.relationship_id,
                    relationship.c.valid_start_date,
                    relationship.c.valid_end_date,
                    relationship.c.invalid_reason,
                )
                .where(
                    relationship.c.concept_id_1 == concept_id,
                    relationship.c.relationship_id == relationship_id,
                )
                .order_by(relationship.c.concept_id_2)
            ).mappings()
            return tuple(
                ConceptRelationship(
                    concept_id_1=int(row["concept_id_1"]),
                    concept_id_2=int(row["concept_id_2"]),
                    relationship_id=str(row["relationship_id"]),
                    valid_start_date=_as_date(row["valid_start_date"]),
                    valid_end_date=_as_date(row["valid_end_date"]),
                    invalid_reason=(
                        None
                        if row["invalid_reason"] is None
                        else str(row["invalid_reason"])
                    ),
                )
                for row in rows
            )

    def find_current_source_concept_id(
        self,
        vocabulary_id: str,
        relationship_id: str = "Maps to",
        as_of_date: date | None = None,
    ) -> int | None:
        """Find a deterministic, currently valid source ID with a valid relationship."""
        if not vocabulary_id or not relationship_id:
            raise ValueError("vocabulary_id and relationship_id must not be empty")
        as_of = as_of_date or date.today()
        with read_only_connection(self.engine) as connection:
            concept = self._table(connection, "concept")
            relationship = self._table(connection, "concept_relationship")
            statement = (
                select(concept.c.concept_id)
                .select_from(
                    concept.join(
                        relationship,
                        concept.c.concept_id == relationship.c.concept_id_1,
                    )
                )
                .where(
                    concept.c.vocabulary_id == vocabulary_id,
                    concept.c.invalid_reason.is_(None),
                    concept.c.valid_start_date <= as_of,
                    concept.c.valid_end_date >= as_of,
                    relationship.c.relationship_id == relationship_id,
                    relationship.c.invalid_reason.is_(None),
                    relationship.c.valid_start_date <= as_of,
                    relationship.c.valid_end_date >= as_of,
                )
                .order_by(concept.c.concept_code, concept.c.concept_id)
                .limit(1)
            )
            result = connection.execute(statement).scalar_one_or_none()
        return None if result is None else int(result)

    @staticmethod
    def _validate_concept_id(value: int) -> int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError("concept_id values must be integers")
        return value

    @staticmethod
    def _validate_code(value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("concept_code values must be strings")
        return value
