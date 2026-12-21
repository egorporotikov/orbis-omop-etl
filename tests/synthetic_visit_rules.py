"""Synthetic approved VISIT concept rules for tests.

These are test fixtures only: the concept ids match the reviewed VISIT_OCCURRENCE mappings so the
transform and validation paths can be exercised without a database. A test that must prove the real
approval is missing builds its own rules or passes ``rules=None``.
"""

from datetime import date

from transform.visit_occurrence_transform import ApprovedVisitConceptRules


SYNTHETIC_REVIEWER = "synthetic-reviewer"
SYNTHETIC_REVIEWED_AT = date(2026, 12, 21)


def approved_visit_rules(**overrides) -> ApprovedVisitConceptRules:
    values = {
        "visit_concept_by_status_code": {11: 9201, 1: 9202},
        "visit_type_concept_id": 32817,
        "classification_precedence": (11, 1),
        "approved_by": SYNTHETIC_REVIEWER,
        "approved_at": SYNTHETIC_REVIEWED_AT,
        "provenance": "synthetic-test-approval",
        "vocabulary_verified": True,
    }
    values.update(overrides)
    return ApprovedVisitConceptRules(**values)
