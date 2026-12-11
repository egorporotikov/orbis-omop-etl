"""Read-only validation of concepts used by the ORBIS-to-OMOP pipelines."""

import pandas as pd
from sqlalchemy import MetaData, Table, select
from sqlalchemy.engine import Engine

from extract.postgres_utils import read_only_connection


EXPECTED_OMOP_CONCEPTS = {
    8507: ("MALE", "Gender"),
    8532: ("FEMALE", "Gender"),
    9201: ("Inpatient Visit", "Visit"),
    9202: ("Outpatient Visit", "Visit"),
    32817: ("EHR", "Type Concept"),
}
EXPECTED_STANDARD_CONCEPT = "S"


def validate_omop_vocabulary(
    engine: Engine,
    target_schema: str = "dev_omop",
) -> dict[str, int]:
    """Check mapped concept metadata and return aggregate counts only."""
    with read_only_connection(engine) as connection:
        concept = Table(
            "concept",
            MetaData(),
            schema=target_schema,
            autoload_with=connection,
        )
        statement = select(
            concept.c.concept_id,
            concept.c.concept_name,
            concept.c.domain_id,
            concept.c.standard_concept,
            concept.c.invalid_reason,
        ).where(concept.c.concept_id.in_(tuple(EXPECTED_OMOP_CONCEPTS)))
        records = connection.execute(statement).mappings().all()

    concepts_by_id = {int(record["concept_id"]): record for record in records}
    checks: list[tuple[bool, bool, bool, bool]] = []
    for concept_id, (expected_name, expected_domain) in EXPECTED_OMOP_CONCEPTS.items():
        record = concepts_by_id.get(concept_id)
        if record is None:
            continue
        checks.append(
            (
                str(record["concept_name"]).strip() == expected_name,
                str(record["domain_id"]).strip() == expected_domain,
                record["standard_concept"] == EXPECTED_STANDARD_CONCEPT,
                pd.isna(record["invalid_reason"]),
            )
        )

    name_matches = sum(check[0] for check in checks)
    domain_matches = sum(check[1] for check in checks)
    standard_matches = sum(check[2] for check in checks)
    valid_reason_matches = sum(check[3] for check in checks)
    valid_concepts = sum(all(check) for check in checks)
    concepts_checked = len(EXPECTED_OMOP_CONCEPTS)
    concepts_found = len(concepts_by_id)
    return {
        "concepts_checked": concepts_checked,
        "concepts_found": concepts_found,
        "concepts_missing": concepts_checked - concepts_found,
        "concept_name_matches": name_matches,
        "concept_name_mismatches": concepts_found - name_matches,
        "domain_id_matches": domain_matches,
        "domain_id_mismatches": concepts_found - domain_matches,
        "standard_concept_matches": standard_matches,
        "standard_concept_mismatches": concepts_found - standard_matches,
        "valid_invalid_reason_values": valid_reason_matches,
        "concepts_with_invalid_reason": concepts_found - valid_reason_matches,
        "concepts_valid": valid_concepts,
        "concepts_invalid": concepts_checked - valid_concepts,
    }
