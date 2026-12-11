"""Validate requested concept metadata and one available ICD10GM Maps to mapping."""

import argparse
import logging
import sys
from datetime import date

from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import load_settings
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.concept_mapper import ConceptMapper
from shared.vocabulary.models import MappingResult
from shared.vocabulary.vocabulary_repository import VocabularyRepository


LOGGER = logging.getLogger("orbis_omop.vocabulary_validation")
REQUIRED_CONCEPT_IDS = (8507, 8532, 9201, 9202, 32817)
EXPECTED_CONCEPTS = {
    8507: ("MALE", "Gender", "Gender"),
    8532: ("FEMALE", "Gender", "Gender"),
    9201: ("Inpatient Visit", "Visit", "Visit"),
    9202: ("Outpatient Visit", "Visit", "Visit"),
    32817: ("EHR", "Type Concept", "Type Concept"),
}
EXPECTED_STANDARD_CONCEPT = "S"


def validate_live_vocabulary(engine: Engine, schema: str = "dev_omop") -> int:
    repository = VocabularyRepository(engine, schema=schema)
    lookup = ConceptLookup(repository)
    concepts = lookup.lookup_by_ids(REQUIRED_CONCEPT_IDS)
    as_of = date.today()
    checks: list[tuple[bool, bool, bool, bool, bool, bool]] = []
    for concept_id in REQUIRED_CONCEPT_IDS:
        concept = concepts[concept_id]
        if concept is None:
            LOGGER.info("Concept id=%d found=false", concept_id)
            continue
        expected_name, expected_vocabulary, expected_domain = EXPECTED_CONCEPTS[concept_id]
        name_matches = concept.concept_name == expected_name
        vocabulary_matches = concept.vocabulary_id == expected_vocabulary
        domain_matches = concept.domain_id == expected_domain
        standard_matches = concept.standard_concept == EXPECTED_STANDARD_CONCEPT
        validity_matches = (
            concept.valid_start_date is not None
            and concept.valid_end_date is not None
            and concept.valid_start_date <= as_of <= concept.valid_end_date
        )
        invalid_reason_is_clear = concept.invalid_reason is None
        checks.append(
            (
                name_matches,
                vocabulary_matches,
                domain_matches,
                standard_matches,
                validity_matches,
                invalid_reason_is_clear,
            )
        )
        LOGGER.info(
            "Concept id=%d found=true name=%s vocabulary=%s domain=%s "
            "standard=%s valid_start=%s valid_end=%s invalid_reason=%s "
            "name_matches=%s vocabulary_matches=%s domain_matches=%s "
            "standard_matches=%s valid_now=%s",
            concept.concept_id,
            concept.concept_name,
            concept.vocabulary_id,
            concept.domain_id,
            concept.standard_concept or "null",
            concept.valid_start_date,
            concept.valid_end_date,
            concept.invalid_reason or "null",
            name_matches,
            vocabulary_matches,
            domain_matches,
            standard_matches,
            validity_matches,
        )
    found = len(checks)
    passed = sum(all(check) for check in checks)
    LOGGER.info(
        "Required concept summary checked=%d found=%d missing=%d valid=%d invalid=%d "
        "name_matches=%d vocabulary_matches=%d domain_matches=%d standard_matches=%d "
        "valid_now=%d invalid_reason_clear=%d",
        len(REQUIRED_CONCEPT_IDS),
        found,
        len(REQUIRED_CONCEPT_IDS) - found,
        passed,
        len(REQUIRED_CONCEPT_IDS) - passed,
        sum(check[0] for check in checks),
        sum(check[1] for check in checks),
        sum(check[2] for check in checks),
        sum(check[3] for check in checks),
        sum(check[4] for check in checks),
        sum(check[5] for check in checks),
    )
    required_concepts_valid = passed == len(REQUIRED_CONCEPT_IDS)

    sample_id = repository.find_current_source_concept_id(
        "ICD10GM",
        relationship_id="Maps to",
        as_of_date=date.today(),
    )
    if sample_id is None:
        LOGGER.info("ICD10GM mapping sample available=false")
        return 0 if required_concepts_valid else 2

    result = ConceptMapper(repository, lookup).resolve(
        concept_id=sample_id,
        as_of_date=as_of,
    )
    _log_mapping_result(result)
    return 0 if required_concepts_valid else 2


def _log_mapping_result(result: MappingResult) -> None:
    LOGGER.info(
        "ICD10GM mapping sample available=true source_concept_id=%s "
        "source_code=%s status=%s candidates=%d valid_targets=%d",
        result.source_concept_id,
        result.source_concept_code,
        result.status.value,
        len(result.candidates),
        len(result.valid_targets),
    )
    for candidate in result.candidates:
        LOGGER.info(
            "ICD10GM target concept_id=%d vocabulary=%s domain=%s valid=%s issues=%s",
            candidate.target_concept_id,
            (
                candidate.concept.vocabulary_id
                if candidate.concept is not None
                else "missing"
            ),
            candidate.target_domain or "unknown",
            candidate.is_valid,
            ",".join(candidate.issues) or "none",
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", help="Vocabulary schema (defaults to TARGET_SCHEMA).")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    engine: Engine | None = None
    try:
        settings = load_settings()
        engine = create_database_engine(settings)
        return validate_live_vocabulary(engine, schema=args.schema or settings.target_schema)
    except (OSError, ValueError, SQLAlchemyError) as exc:
        LOGGER.error("Vocabulary validation failed (%s)", type(exc).__name__)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
