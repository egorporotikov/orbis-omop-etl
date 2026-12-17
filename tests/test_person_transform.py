"""Unit tests for synthetic PERSON transformation and quality checks."""

import unittest
from datetime import date

import pandas as pd

from transform.person_transform import OMOP_PERSON_COLUMNS, transform_person
from validation.person_validation import validate_person_records


class PersonTransformTests(unittest.TestCase):
    def test_exact_omop_person_contract_defaults_and_storno_exclusion(self) -> None:
        expected_columns = [
            "person_id",
            "gender_concept_id",
            "year_of_birth",
            "month_of_birth",
            "day_of_birth",
            "birth_datetime",
            "race_concept_id",
            "ethnicity_concept_id",
            "location_id",
            "provider_id",
            "care_site_id",
            "person_source_value",
            "gender_source_value",
            "gender_source_concept_id",
            "race_source_value",
            "race_source_concept_id",
            "ethnicity_source_value",
            "ethnicity_source_concept_id",
        ]
        source = pd.DataFrame(
            {
                "persnr": ["001"],
                "gebdat": ["1980-12-31"],
                "geschlecht": ["M"],
                "storno_datum": ["2020-01-02"],
            }
        )

        person = transform_person(source)

        self.assertEqual(person.columns.tolist(), expected_columns)
        self.assertNotIn("storno_datum", person.columns)
        self.assertEqual(person.loc[0, "person_id"], 1)
        self.assertEqual(person.loc[0, "person_source_value"], "001")
        self.assertEqual(person.loc[0, "gender_source_value"], "M")
        self.assertEqual(person.loc[0, "gender_concept_id"], 8507)
        self.assertEqual(
            (
                person.loc[0, "year_of_birth"],
                person.loc[0, "month_of_birth"],
                person.loc[0, "day_of_birth"],
            ),
            (1980, 12, 31),
        )
        self.assertEqual(
            person.loc[0, "birth_datetime"],
            pd.Timestamp("1980-12-31 00:00:00"),
        )
        self.assertEqual(person.loc[0, "race_concept_id"], 0)
        self.assertEqual(person.loc[0, "ethnicity_concept_id"], 0)
        self.assertEqual(person.loc[0, "gender_source_concept_id"], 0)
        self.assertEqual(person.loc[0, "race_source_concept_id"], 0)
        self.assertEqual(person.loc[0, "ethnicity_source_concept_id"], 0)
        for column in (
            "location_id",
            "provider_id",
            "care_site_id",
            "race_source_value",
            "ethnicity_source_value",
        ):
            self.assertTrue(pd.isna(person.loc[0, column]), column)

    def test_birth_datetime_populated_from_german_and_iso_dates(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3"],
                "gebdat": ["31.12.1980", "1985-06-15", "01/02/2020"],
                "geschlecht": ["M"] * 3,
            }
        )

        person = transform_person(source)

        self.assertEqual(
            person["birth_datetime"].tolist(),
            [
                pd.Timestamp("1980-12-31 00:00:00"),
                pd.Timestamp("1985-06-15 00:00:00"),
                pd.Timestamp("2020-02-01 00:00:00"),
            ],
        )

    def test_missing_and_invalid_birth_dates_keep_birth_datetime_null(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3", "4"],
                "gebdat": [None, "", "not-a-date", "29.02.2019"],
                "geschlecht": ["M"] * 4,
            }
        )

        person = transform_person(source)

        self.assertTrue(person["birth_datetime"].isna().all())
        self.assertTrue(person["year_of_birth"].isna().all())
        self.assertTrue(person["month_of_birth"].isna().all())
        self.assertTrue(person["day_of_birth"].isna().all())

    def test_birth_datetime_is_consistent_with_birth_date_components(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": [str(index) for index in range(1, 8)],
                "gebdat": [
                    "2020-02-29",
                    "31.12.1980",
                    None,
                    "",
                    "not-a-date",
                    "01/02/2020",
                    "29.02.2019",
                ],
                "geschlecht": ["M"] * 7,
            }
        )

        person = transform_person(source)

        self.assertEqual(
            person["birth_datetime"].isna().tolist(),
            person["year_of_birth"].isna().tolist(),
        )
        self.assertEqual(
            person["birth_datetime"].dt.year.dropna().tolist(),
            person["year_of_birth"].dropna().tolist(),
        )
        self.assertEqual(
            person["birth_datetime"].dt.month.dropna().tolist(),
            person["month_of_birth"].dropna().tolist(),
        )
        self.assertEqual(
            person["birth_datetime"].dt.day.dropna().tolist(),
            person["day_of_birth"].dropna().tolist(),
        )

    def test_all_default_gender_mappings_and_unknown_fallback(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": [str(index) for index in range(8)],
                "gebdat": ["1980-12-31"] * 8,
                "geschlecht": ["M", "W", "U", "D", "X", "", None, "other"],
            }
        )

        person = transform_person(source)

        self.assertEqual(
            person["gender_concept_id"].tolist(),
            [8507, 8532, 0, 0, 0, 0, 0, 0],
        )

    def test_leading_zero_person_ids_normalize_and_are_reported_as_duplicates(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["001", "1"],
                "gebdat": ["1980-12-31", "1981-01-02"],
                "geschlecht": ["M", "W"],
            }
        )
        transformed = transform_person(source)

        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2020, 12, 31),
        )

        self.assertEqual(transformed["person_id"].tolist(), [1, 1])
        self.assertEqual(transformed["person_source_value"].tolist(), ["001", "1"])
        self.assertTrue(valid.empty)
        self.assertEqual(
            report["quality_issues"].tolist(),
            ["duplicate person identifier", "duplicate person identifier"],
        )

    def test_missing_and_blank_person_ids_are_rejected_after_trimming(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": [None, "", "   ", " alpha "],
                "gebdat": ["1980-12-31"] * 4,
                "geschlecht": ["M"] * 4,
            }
        )
        transformed = transform_person(source)

        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2020, 12, 31),
        )

        self.assertTrue(pd.isna(transformed["person_id"].iloc[0]))
        self.assertTrue(transformed["person_id"].isna().all())
        self.assertTrue(valid.empty)
        self.assertEqual(
            report["quality_issues"].tolist(),
            [
                "missing person identifier",
                "missing person identifier",
                "missing person identifier",
                "invalid person identifier",
            ],
        )

    def test_duplicate_person_ids_are_detected_after_numeric_normalization(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": [" 001 ", "1"],
                "gebdat": ["1980-12-31", "1981-01-01"],
                "geschlecht": ["M", "W"],
            }
        )

        valid, report = validate_person_records(
            source,
            transform_person(source),
            as_of_date=date(2020, 12, 31),
        )

        self.assertTrue(valid.empty)
        self.assertEqual(
            report["quality_issues"].tolist(),
            ["duplicate person identifier", "duplicate person identifier"],
        )

    def test_person_ids_enforce_signed_32_bit_range_and_allow_negative_values(self) -> None:
        identifiers = [
            "patient-A7",
            "2147483648",
            "-2147483649",
            "-2147483648",
            "2147483647",
        ]
        source = pd.DataFrame(
            {
                "persnr": identifiers,
                "gebdat": ["1980-12-31"] * len(identifiers),
                "geschlecht": ["M"] * len(identifiers),
            }
        )
        transformed = transform_person(source)

        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2020, 12, 31),
        )

        self.assertTrue(transformed["person_id"].iloc[:3].isna().all())
        self.assertEqual(transformed["person_id"].iloc[3:].tolist(), [-2147483648, 2147483647])
        self.assertEqual(valid["person_id"].tolist(), [-2147483648, 2147483647])
        self.assertEqual(
            report["quality_issues"].tolist(),
            [
                "invalid person identifier",
                "person identifier outside signed 32-bit integer range",
                "person identifier outside signed 32-bit integer range",
            ],
        )

    def test_gender_mapping_normalizes_codes_but_preserves_source_values(self) -> None:
        source_codes = [" m ", " w ", "u", "unknown", "  "]
        source = pd.DataFrame(
            {
                "persnr": [str(index) for index in range(len(source_codes))],
                "gebdat": ["1980-12-31"] * len(source_codes),
                "geschlecht": source_codes,
            }
        )

        person = transform_person(source)

        self.assertEqual(person["gender_concept_id"].tolist(), [8507, 8532, 0, 0, 0])
        self.assertEqual(person["gender_source_value"].tolist(), source_codes)

    def test_custom_gender_mapping_normalizes_mapping_keys_and_source_codes(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2"],
                "gebdat": ["1980-12-31"] * 2,
                "geschlecht": [" f ", "M"],
            }
        )

        person = transform_person(source, gender_mapping={" f ": 1234, " m ": 5678})

        self.assertEqual(person["gender_concept_id"].tolist(), [1234, 5678])

    def test_sex_fallback_applies_to_missing_and_blank_gender_values(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3"],
                "gebdat": ["1980-12-31"] * 3,
                "geschlecht": [None, "", "  "],
                "sex": ["W", "M", "W"],
            }
        )

        person = transform_person(source)

        self.assertEqual(person["gender_concept_id"].tolist(), [8532, 8507, 8532])
        self.assertEqual(person["gender_source_value"].iloc[0], "W")
        self.assertEqual(person["gender_source_value"].iloc[1], "M")
        self.assertEqual(person["gender_source_value"].iloc[2], "W")

    def test_iso_german_and_ambiguous_dates_follow_dayfirst_parsing(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3"],
                "gebdat": ["2020-02-29", "29.02.2020", "01/02/2020"],
                "geschlecht": ["M"] * 3,
            }
        )
        transformed = transform_person(source)

        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2021, 12, 31),
        )

        self.assertEqual(
            list(
                zip(
                    transformed["year_of_birth"].tolist(),
                    transformed["month_of_birth"].tolist(),
                    transformed["day_of_birth"].tolist(),
                )
            ),
            [(2020, 2, 29), (2020, 2, 29), (2020, 2, 1)],
        )
        self.assertEqual(valid["person_id"].tolist(), [1, 2, 3])
        self.assertTrue(report.empty)

    def test_invalid_leap_days_and_missing_or_blank_birth_dates_are_reported(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3", "4", "5"],
                "gebdat": [None, "", "  ", "29.02.2019", "2019-02-29"],
                "geschlecht": ["M"] * 5,
            }
        )

        valid, report = validate_person_records(
            source,
            transform_person(source),
            as_of_date=date(2020, 12, 31),
        )

        self.assertTrue(valid.empty)
        self.assertEqual(
            report["quality_issues"].tolist(),
            [
                "year_of_birth must not be null; missing birth date",
                "year_of_birth must not be null; missing birth date",
                "year_of_birth must not be null; missing birth date",
                "year_of_birth must not be null; invalid birth date",
                "year_of_birth must not be null; invalid birth date",
            ],
        )

    def test_birth_date_cutoff_is_inclusive_and_future_dates_are_rejected(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3", "4"],
                "gebdat": [
                    "1899-12-31",
                    "1900-01-01",
                    "2020-12-31",
                    "2021-01-01",
                ],
                "geschlecht": ["M"] * 4,
            }
        )

        valid, report = validate_person_records(
            source,
            transform_person(source),
            as_of_date=date(2020, 12, 31),
        )

        self.assertEqual(valid["person_id"].tolist(), [2, 3])
        self.assertEqual(
            report["quality_issues"].tolist(),
            [
                "birth date before 1900-01-01",
                "birth date after 2020-12-31",
            ],
        )

    def test_null_empty_and_whitespace_cancellation_values_are_not_cancelled(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1", "2", "3", "4"],
                "gebdat": ["1980-12-31"] * 4,
                "geschlecht": ["M"] * 4,
                "storno_datum": [None, "", "  ", "2020-01-15"],
            }
        )

        valid, report = validate_person_records(
            source,
            transform_person(source),
            as_of_date=date(2020, 12, 31),
        )

        self.assertEqual(valid["person_id"].tolist(), [1, 2, 3, 4])
        self.assertEqual(report["persnr"].tolist(), ["4"])
        self.assertEqual(report["is_cancelled"].tolist(), [True])
        self.assertEqual(report["record_status"].tolist(), ["cancelled_retained"])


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
        self.assertEqual(person["person_id"].iloc[0], 1)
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
        self.assertIn("missing birth date", report["quality_issues"].iloc[1])
        self.assertIn("invalid birth date", report["quality_issues"].iloc[2])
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
