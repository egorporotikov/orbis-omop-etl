"""Print read-only OHDSI vocabulary, relationship, column, and index metadata."""

import logging
import sys

from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import load_settings
from shared.vocabulary.models import VocabularyDiscovery
from shared.vocabulary.vocabulary_repository import VocabularyRepository


LOGGER = logging.getLogger("orbis_omop.vocabulary_discovery")
FOCUS_VOCABULARIES = (
    "SNOMED",
    "ICD10GM",
    "LOINC",
    "RxNorm",
    "RxNorm Extension",
    "Gender",
    "Visit",
    "Type Concept",
)


def _log_discovery(report: VocabularyDiscovery) -> None:
    vocabularies = {item.vocabulary_id: item for item in report.vocabularies}
    for vocabulary_id in FOCUS_VOCABULARIES:
        item = vocabularies.get(vocabulary_id)
        if item is None:
            LOGGER.info("Vocabulary %s available=false", vocabulary_id)
        else:
            LOGGER.info(
                "Vocabulary %s available=true name=%s version=%s concepts=%d populated=%s",
                item.vocabulary_id,
                item.vocabulary_name,
                item.vocabulary_version or "unspecified",
                item.concept_count,
                item.concept_count > 0,
            )
    LOGGER.info("Vocabulary entries discovered=%d", len(report.vocabularies))
    for item in report.vocabularies:
        LOGGER.info(
            "Vocabulary metadata id=%s name=%s version=%s concepts=%d",
            item.vocabulary_id,
            item.vocabulary_name,
            item.vocabulary_version or "unspecified",
            item.concept_count,
        )
    LOGGER.info("Relationship types discovered=%d", len(report.relationships))
    for item in report.relationships:
        LOGGER.info("Relationship %s rows=%d", item.relationship_id, item.row_count)
    for table in report.tables:
        LOGGER.info(
            "Table %s columns=%s",
            table.table_name,
            ",".join(table.columns),
        )
        for index in table.indexes:
            LOGGER.info(
                "Index table=%s name=%s columns=%s unique=%s",
                table.table_name,
                index.name,
                ",".join(index.columns),
                index.unique,
            )


def discover(engine: Engine, schema: str = "dev_omop") -> VocabularyDiscovery:
    return VocabularyRepository(engine, schema=schema).discover()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    engine: Engine | None = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        _log_discovery(discover(engine, schema=settings.target_schema))
        return 0
    except (OSError, ValueError, SQLAlchemyError) as exc:
        LOGGER.error("Vocabulary discovery failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
