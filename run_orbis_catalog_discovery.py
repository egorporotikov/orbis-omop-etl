"""Print aggregate-only ORBIS catalog and OMOP vocabulary discovery results."""

import json
from pathlib import Path
import sys

from sqlalchemy.exc import SQLAlchemyError

from config.database import create_database_engine
from config.settings import PROJECT_ROOT, load_settings
from shared.vocabulary import (
    ConceptLookup,
    VocabularyRepository,
    build_catalog_discovery_report,
    discover_orbis_catalog_metadata,
    discover_source_catalog_key_coverage,
    load_configured_concept_expectations,
    validate_configured_concepts,
)


def main() -> int:
    settings = load_settings()
    engine = create_database_engine(settings)
    try:
        snapshot = discover_orbis_catalog_metadata(
            engine,
            source_schema=settings.source_schema,
        )
        person_config = _load_json(
            PROJECT_ROOT / "mappings" / "person_gender_mapping.json"
        )
        visit_config = _load_json(
            PROJECT_ROOT / "mappings" / "visit_occurrence_mapping.json"
        )
        expectations = load_configured_concept_expectations(person_config, visit_config)
        lookup = ConceptLookup(
            VocabularyRepository(engine, schema=settings.target_schema)
        )
        report = build_catalog_discovery_report(snapshot)
        report["source_catalog_key_coverage"] = discover_source_catalog_key_coverage(
            engine,
            snapshot,
            source_schema=settings.source_schema,
        )
        report["source_code_values_aggregated"] = True
        report["source_code_values_returned"] = False
        report["clinical_approval_performed"] = False
        report["vocabulary_validation"] = list(
            validate_configured_concepts(lookup, expectations)
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except SQLAlchemyError as exc:
        print(
            f"PostgreSQL discovery failed ({type(exc).__name__}); "
            "no source-row values or connection details were emitted.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    return 0


def _load_json(path: Path) -> dict[str, object]:
    with path.open(encoding="utf-8") as config_file:
        value = json.load(config_file)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return value


if __name__ == "__main__":
    raise SystemExit(main())
