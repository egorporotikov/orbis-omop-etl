"""Discover ORBIS patient data and prepare the PERSON ETL configuration."""

import logging
import sys

from config.database import create_database_engine
from config.settings import PROJECT_ROOT, load_settings
from metadata.metadata_reader import (
    discover_patient_tables,
    export_metadata,
    read_schema_metadata,
)


def configure_logging(log_level: str) -> None:
    log_directory = PROJECT_ROOT / "logs"
    log_directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_directory / "person_etl.log", encoding="utf-8"),
        ],
    )


def main() -> int:
    try:
        settings = load_settings()
        configure_logging(settings.log_level)
        logger = logging.getLogger("orbis_omop.person")

        engine = create_database_engine(settings)
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            logger.info("Connected to PostgreSQL database %s", settings.db_name)

            metadata = read_schema_metadata(engine, settings.source_schema)
            export_metadata(metadata, settings.metadata_export_path)
            candidates = discover_patient_tables(metadata)
            logger.info(
                "Exported %d metadata rows to %s",
                len(metadata),
                settings.metadata_export_path,
            )
            if candidates.empty:
                logger.warning(
                    "No likely patient tables found in source schema %s",
                    settings.source_schema,
                )
            else:
                logger.info("Candidate patient tables:\n%s", candidates.to_string(index=False))
            logger.info(
                "PERSON mapping template is available at mappings/person_mapping.csv; "
                "populate source columns and approved concept mappings before loading."
            )
        finally:
            engine.dispose()
        return 0
    except Exception:
        logging.getLogger("orbis_omop.person").exception("PERSON metadata discovery failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
