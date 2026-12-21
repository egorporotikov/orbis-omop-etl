"""Synthetic tests for PERSON references and OMOP vocabulary validation."""

from datetime import datetime
import unittest

import pandas as pd
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)

from run_cross_table_validation import run_cross_table_validation
from validation.cross_table_validation import summarize_person_visit_references
from validation.vocabulary_validation import (
    EXPECTED_OMOP_CONCEPTS,
    EXPECTED_STANDARD_CONCEPT,
    validate_omop_vocabulary,
)
from synthetic_visit_rules import approved_visit_rules


class CrossTableVocabularyValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.patient = Table(
            "patient",
            metadata,
            Column("persnr", Integer, primary_key=True),
            schema="main",
        )
        self.natperson = Table(
            "natperson",
            metadata,
            Column("persnr", Integer, primary_key=True),
            Column("gebdat", DateTime),
            Column("geschlecht", String),
            Column("sex", Integer),
            Column("storno_datum", DateTime),
            schema="main",
        )
        self.fall = Table(
            "fall",
            metadata,
            Column("fallid", Integer, primary_key=True),
            Column("persnr", Integer),
            Column("aufndat", DateTime),
            Column("entldat", DateTime),
            Column("falltyp", Integer),
            schema="main",
        )
        self.fall_status = Table(
            "fall_status",
            metadata,
            Column("fallid", Integer),
            Column("fallstatus", Integer),
            Column("fallstatusid", Integer),
            schema="main",
        )
        # empty on purpose: the CS-D9 case rule resolves no unit here, so the cross-table check keeps
        # testing what it is about (concepts and cross-table keys), not the care-site selection
        self.fall_aufenthalt = Table(
            "fall_aufenthalt",
            metadata,
            Column("fallaufenthaltid", Integer, primary_key=True),
            Column("fallid", Integer, nullable=False),
            Column("beginn", DateTime),
            Column("oebeneid_station", Integer),
            schema="main",
        )
        self.care_site = Table(
            "care_site",
            metadata,
            Column("care_site_id", Integer, primary_key=True),
            Column("care_site_name", String),
            Column("place_of_service_concept_id", Integer),
            Column("location_id", Integer),
            Column("care_site_source_value", String),
            Column("place_of_service_source_value", String),
            schema="main",
        )
        self.concept = Table(
            "concept",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_name", String),
            Column("domain_id", String),
            Column("standard_concept", String),
            Column("invalid_reason", String),
            schema="main",
        )
        metadata.create_all(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()

    def _insert_expected_concepts(self, invalid_concept_id: int | None = None) -> None:
        records = []
        for concept_id, (concept_name, domain_id) in EXPECTED_OMOP_CONCEPTS.items():
            invalid = concept_id == invalid_concept_id
            records.append(
                {
                    "concept_id": concept_id,
                    "concept_name": "unexpected name" if invalid else concept_name,
                    "domain_id": "Unexpected Domain" if invalid else domain_id,
                    "standard_concept": "C" if invalid else EXPECTED_STANDARD_CONCEPT,
                    "invalid_reason": "D" if invalid else None,
                }
            )
        with self.engine.begin() as connection:
            connection.execute(self.concept.insert(), records)

    def test_reference_summary_normalizes_ids_and_returns_counts_only(self) -> None:
        person = pd.DataFrame({"person_id": ["001", "2"]})
        visits = pd.DataFrame({"person_id": [1, 3, pd.NA]})

        statistics = summarize_person_visit_references(person, visits)

        self.assertEqual(
            statistics,
            {
                "person_rows_checked": 2,
                "visit_rows_checked": 3,
                "distinct_visit_person_ids": 2,
                "visits_with_person_reference": 1,
                "visits_with_missing_person_reference": 2,
                "distinct_missing_person_ids": 1,
            },
        )
        self.assertNotIn("001", repr(statistics))

    def test_vocabulary_validation_checks_each_requested_metadata_field(self) -> None:
        self._insert_expected_concepts(invalid_concept_id=9201)

        statistics = validate_omop_vocabulary(self.engine, target_schema="main")

        self.assertEqual(statistics["concepts_checked"], 5)
        self.assertEqual(statistics["concepts_found"], 5)
        self.assertEqual(statistics["concepts_missing"], 0)
        self.assertEqual(statistics["concept_name_mismatches"], 1)
        self.assertEqual(statistics["domain_id_mismatches"], 1)
        self.assertEqual(statistics["standard_concept_mismatches"], 1)
        self.assertEqual(statistics["concepts_with_invalid_reason"], 1)
        self.assertEqual(statistics["concepts_valid"], 4)
        self.assertEqual(statistics["concepts_invalid"], 1)
        self.assertNotIn("Inpatient Visit", repr(statistics))

    def test_cross_table_run_extracts_persons_for_the_selected_visit_cohort(self) -> None:
        self._insert_expected_concepts()
        with self.engine.begin() as connection:
            connection.execute(self.patient.insert(), [{"persnr": 1}, {"persnr": 2}])
            connection.execute(
                self.natperson.insert(),
                [
                    {
                        "persnr": person_id,
                        "gebdat": datetime(1980, 1, 2),
                        "geschlecht": "M",
                        "sex": 1,
                    }
                    for person_id in (1, 2)
                ],
            )
            connection.execute(
                self.fall.insert(),
                [
                    {
                        "fallid": 100,
                        "persnr": 2,
                        "aufndat": datetime(2024, 1, 1, 8),
                        "entldat": datetime(2024, 1, 1, 9),
                        "falltyp": 2,
                    },
                    {
                        "fallid": 101,
                        "persnr": 1,
                        "aufndat": datetime(2024, 1, 2, 8),
                        "entldat": datetime(2024, 1, 2, 9),
                        "falltyp": 2,
                    },
                ],
            )
            connection.execute(
                self.fall_status.insert(),
                [
                    {"fallid": 100, "fallstatus": 11, "fallstatusid": 1},
                    {"fallid": 101, "fallstatus": 11, "fallstatusid": 1},
                ],
            )

        statistics = run_cross_table_validation(
            self.engine,
            source_schema="main",
            target_schema="main",
            batch_size=1,
            row_limit=1,
            rules=approved_visit_rules(),
        )

        self.assertEqual(statistics["visit_quality"]["included_visits"], 1)
        self.assertEqual(statistics["person_cohort"]["visit_cohort_person_ids"], 1)
        self.assertEqual(statistics["person_cohort"]["person_records_extracted"], 1)
        self.assertEqual(statistics["referential"]["visits_with_missing_person_reference"], 0)
        self.assertEqual(statistics["vocabulary"]["concepts_valid"], 5)


if __name__ == "__main__":
    unittest.main()
