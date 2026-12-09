"""Unit tests for synthetic PERSON transformation and quality checks."""

import unittest
from datetime import date

import pandas as pd

from transform.person_transform import OMOP_PERSON_COLUMNS, transform_person
from validation.person_validation import validate_person_records


class PersonTransformTests(unittest.TestCase):
    def test_maps_genders_and_extracts_german_birth_date_components(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["001", "002", "003", "004", "005", "006"],
                "gebdat": ["31.12.1980"] * 6,
                "geschlecht": ["M", "W", "U", "D", "X", None],
                "sex": ["1", "2", "3", "4", "5", None],
            }
        )

        person = transform_person(source)

        self.assertEqual(
            person["gender_concept_id"].tolist(),
            [8507, 8532, 0, 0, 0, 0],
        )
        self.assertEqual(person["gender_source_value"].iloc[0], "M")
        self.assertTrue(pd.isna(person["gender_source_value"].iloc[5]))
        self.assertEqual(
            (
                person["year_of_birth"].iloc[0],
                person["month_of_birth"].iloc[0],
                person["day_of_birth"].iloc[0],
            ),
            (1980, 12, 31),
        )
        self.assertEqual(person["person_id"].iloc[0], "001")
        self.assertEqual(person["race_concept_id"].tolist(), [0] * 6)
        self.assertEqual(person["ethnicity_concept_id"].tolist(), [0] * 6)
        self.assertEqual(person.columns.tolist(), list(OMOP_PERSON_COLUMNS))
        self.assertNotIn("storno_datum", person.columns)

    def test_custom_gender_mapping_overrides_default(self) -> None:
        source = pd.DataFrame(
            {"persnr": ["1"], "gebdat": ["2000-01-02"], "geschlecht": ["F"]}
        )

        person = transform_person(source, gender_mapping={"F": 1234})

        self.assertEqual(person["gender_concept_id"].iloc[0], 1234)

    def test_quality_report_rejects_bad_dates_and_all_duplicate_ids(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3", "4", "5", "6"],
                "gebdat": [
                    "2000-01-02",
                    None,
                    "not-a-date",
                    "1899-12-31",
                    "2021-01-01",
                    "2001-02-03",
                ],
                "geschlecht": ["M"] * 6,
            }
        )
        source.loc[5, "persnr"] = "1"
        transformed = transform_person(source)

        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2020, 12, 31),
        )

        self.assertEqual(valid["person_id"].tolist(), [])
        self.assertEqual(report["persnr"].tolist(), ["1", "2", "3", "4", "5", "1"])
        self.assertIn("duplicate person identifier", report["quality_issues"].iloc[0])
        self.assertEqual(report["quality_issues"].iloc[1], "missing birth date")
        self.assertEqual(report["quality_issues"].iloc[2], "invalid birth date")
        self.assertIn("before 1900-01-01", report["quality_issues"].iloc[3])
        self.assertIn("after 2020-12-31", report["quality_issues"].iloc[4])

    def test_valid_record_is_not_rejected(self) -> None:
        source = pd.DataFrame(
            {"persnr": ["1"], "gebdat": ["2000-01-02"], "geschlecht": ["M"]}
        )
        valid, report = validate_person_records(
            source,
            transform_person(source),
            as_of_date=date(2020, 12, 31),
        )

        self.assertEqual(len(valid), 1)
        self.assertTrue(report.empty)


if __name__ == "__main__":
    unittest.main()
