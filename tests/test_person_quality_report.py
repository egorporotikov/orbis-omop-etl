"""Synthetic tests for aggregate-only PERSON quality diagnostics."""

from datetime import date
import logging
import unittest

import pandas as pd

from reporting.person_quality_report import (
    log_person_quality_summary,
    summarize_person_quality,
)
from shared.person_gender_mapping import get_default_person_gender_mapper
from transform.person_transform import transform_person
from validation.person_validation import validate_person_records


class PersonQualityReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mapper = get_default_person_gender_mapper()

    def _summarize(self, source: pd.DataFrame) -> dict[str, int]:
        transformed = transform_person(source, gender_mapper=self.mapper)
        valid, quality = validate_person_records(
            source,
            transformed,
            as_of_date=date(2025, 1, 1),
            gender_mapper=self.mapper,
        )
        return summarize_person_quality(source, valid, quality, self.mapper)

    def test_missing_birth_date_and_null_year_are_one_root_cause(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["501", "502", "503", "504", "505"],
                "gebdat": [None, "", pd.NA, "1980-01-01", "1981-01-01"],
                "geschlecht": ["M"] * 5,
                "storno_datum": [
                    "2020-01-01",
                    "2020-01-01",
                    None,
                    "2020-01-01",
                    "2020-01-01",
                ],
            }
        )

        metrics = self._summarize(source)

        self.assertEqual(metrics["source_records"], 5)
        self.assertEqual(metrics["valid_records"], 2)
        self.assertEqual(metrics["rejected_records"], 3)
        self.assertEqual(metrics["quality_records"], 5)
        self.assertEqual(metrics["missing_birth_date_records"], 3)
        self.assertEqual(metrics["other_issue_records"], 0)
        self.assertEqual(metrics["cancelled_records"], 4)
        self.assertEqual(metrics["cancellation_warnings"], 2)
        self.assertEqual(metrics["valid_records_with_warnings"], 2)
        self.assertEqual(metrics["unknown_gender_records"], 0)

    def test_overlapping_issues_count_one_rejected_record_and_no_identifier_is_logged(
        self,
    ) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["private-test-id", "502"],
                "gebdat": [None, "1980-01-01"],
                "geschlecht": ["M", "M"],
                "storno_datum": ["2020-01-01", "2020-01-01"],
            }
        )
        transformed = transform_person(source, gender_mapper=self.mapper)
        valid, quality = validate_person_records(
            source,
            transformed,
            as_of_date=date(2025, 1, 1),
            gender_mapper=self.mapper,
        )
        metrics = summarize_person_quality(source, valid, quality, self.mapper)

        self.assertEqual(metrics["rejected_records"], 1)
        self.assertEqual(metrics["missing_birth_date_records"], 1)
        self.assertEqual(metrics["invalid_person_id_records"], 1)
        self.assertEqual(metrics["quality_records"], 2)
        self.assertEqual(metrics["valid_records_with_warnings"], 1)
        self.assertEqual(metrics["cancellation_warnings"], 1)

        with self.assertLogs("orbis_omop.person_postgres", level=logging.INFO) as captured:
            log_person_quality_summary(
                metrics,
                logging.getLogger("orbis_omop.person_postgres"),
            )
        self.assertNotIn("private-test-id", "\n".join(captured.output))
        self.assertIn("rejected_records=1", "\n".join(captured.output))


if __name__ == "__main__":
    unittest.main()
