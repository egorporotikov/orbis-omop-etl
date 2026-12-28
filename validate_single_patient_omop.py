"""Read-only post-load validation of ONE patient: source (ORBIS) vs target (OMOP).

The counterpart check after a committed single-patient import: it re-derives the source truth
through the SAME shared pipelines and approval gates the loader was gated on, then compares
installed rows, relationships, dates, concepts, CARE_SITE references, CD-D13 group integrity
and pending/excluded reasons. Aggregate-only output, missing / additional / deviating rows as
separate counters.

This runner cannot write: no ``--execute``, no authorization flag, no loader import, and every
database access goes through ``read_only_connection`` (tests guard the source text). Exit code:
0 = aligned, 2 = attention (findings exist), 1 = error (a stage failed or the run broke).
"""

import argparse
import logging
import sys
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from shared.db_engine import database_engine
from shared.person_identifier import normalize_person_integer
from transform.visit_detail_transform import CARE_SITE_RULE_DEFAULT, resolve_care_site_rule
from validation.single_patient_omop_validation import (
    STATUS_ALIGNED,
    STATUS_ATTENTION,
    validate_single_patient_omop,
)


LOGGER = logging.getLogger("orbis_omop.validate_single_patient_omop")

EXIT_BY_STATUS = {STATUS_ALIGNED: 0, STATUS_ATTENTION: 2, "error": 1}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only source-to-target validation of ONE patient across PERSON, "
            "VISIT_OCCURRENCE, VISIT_DETAIL and CONDITION_OCCURRENCE. Cannot write."
        )
    )
    parser.add_argument(
        "--person-id",
        required=True,
        help="exactly one ORBIS patient (persisted identifier; leading zeros accepted)",
    )
    parser.add_argument("--source-schema", default=None, help="defaults to SOURCE_SCHEMA")
    parser.add_argument("--target-schema", default=None, help="defaults to TARGET_SCHEMA")
    parser.add_argument("--batch-size", type=int, default=1_000)
    parser.add_argument(
        "--care-site-rule",
        default=CARE_SITE_RULE_DEFAULT,
        choices=("none", "station", "department", "station_then_department"),
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    person_id = normalize_person_integer(args.person_id, "--person-id")
    if person_id is None:
        parser.error("--person-id must be a persisted ORBIS identifier")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    try:
        care_site_rule = resolve_care_site_rule(args.care_site_rule)
    except ValueError as exc:
        parser.error(str(exc))
    settings = load_settings()
    source_schema = args.source_schema or settings.source_schema
    target_schema = args.target_schema or settings.target_schema
    try:
        with database_engine(settings) as engine:
            report: dict[str, Any] = validate_single_patient_omop(
                engine,
                person_id,
                source_schema=source_schema,
                target_schema=target_schema,
                batch_size=args.batch_size,
                care_site_rule=care_site_rule,
            )
    except (OSError, ValueError, SQLAlchemyError) as exc:
        LOGGER.error("single-patient validation failed (%s)", type(exc).__name__)
        LOGGER.debug("validation traceback", exc_info=True)
        return 1
    status = report["validation"]["status"]
    return EXIT_BY_STATUS.get(status, 1)


if __name__ == "__main__":
    sys.exit(main())
