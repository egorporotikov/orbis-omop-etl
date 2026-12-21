"""Synthetic tests for the CSV-only VISIT_OCCURRENCE pipeline."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from extract.visit_occurrence_csv_extract import extract_visit_occurrence_csv
from run_visit_occurrence_csv_etl import run_visit_occurrence_csv_etl
from synthetic_visit_rules import approved_visit_rules
from transform.visit_occurrence_transform import (
    OMOP_VISIT_OCCURRENCE_COLUMNS,
    transform_visit_occurrence,
)
from validation.visit_occurrence_validation import validate_visit_occurrence


class VisitOccurrenceCsvEtlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary_directory.name)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    @staticmethod
    def _summary(report: pd.DataFrame) -> dict[str, int]:
        summary = report.loc[report["dq_report_section"] == "summary"]
        return dict(
            zip(
                summary["dq_statistic"],
                summary["dq_statistic_value"].astype(int),
            )
        )

    def test_extract_preserves_source_identifiers_as_text(self) -> None:
        fall_path = self.directory / "fall.csv"
        status_path = self.directory / "fall_status.csv"
        pd.DataFrame(
            {
                "fallid": ["001"],
                "persnr": ["0007"],
                "aufndat": ["01.03.2024 08:15:00"],
                "entldat": ["01.03.2024 09:15:00"],
                "falltyp": ["2"],
            }
        ).to_csv(fall_path, index=False)
        pd.DataFrame({"fallid": ["1"], "fallstatusid": ["11"]}).to_csv(
            status_path,
            index=False,
        )

        falls, statuses = extract_visit_occurrence_csv(fall_path, status_path)

        self.assertEqual(falls["fallid"].tolist(), ["001"])
        self.assertEqual(falls["persnr"].tolist(), ["0007"])
        self.assertEqual(statuses["fallid"].tolist(), ["1"])

    def test_statuses_aggregate_once_per_fall_with_inpatient_precedence(self) -> None:
        falls = pd.DataFrame(
            {
                "fallid": ["00101", "00102", "00103", "00104"],
                "persnr": ["00501", "00502", "00503", "00504"],
                "aufndat": ["01.03.2024 08:00:00"] * 4,
                "entldat": ["01.03.2024 09:00:00"] * 4,
                "falltyp": ["2"] * 4,
            }
        )
        statuses = pd.DataFrame(
            {
                "fallid": ["101", "00101", "101", "102", "103"],
                "fallstatusid": ["1", "11", "11", "1", "3"],
            }
        )
        rules = approved_visit_rules()
        candidates, status_records = transform_visit_occurrence(
            falls, statuses, rules=rules
        )

        visits, report = validate_visit_occurrence(candidates, status_records, rules=rules)

        self.assertEqual(len(candidates), 4)
        self.assertEqual(visits["visit_occurrence_id"].tolist(), [101, 102])
        self.assertEqual(visits["person_id"].tolist(), [501, 502])
        self.assertEqual(visits["visit_concept_id"].tolist(), [9201, 9202])
        self.assertEqual(visits["visit_source_value"].tolist(), ["00101", "00102"])
        self.assertEqual(report["record_status"].tolist(), [
            "included",
            "included",
            "pending_classification",
            "pending_classification",
        ])
        self.assertEqual(report.loc[0, "aggregated_status_ids"], "1, 11")
        self.assertEqual(report.loc[0, "record_number"], 1)

    def test_validation_reports_invalid_ids_dates_duplicates_and_orphan_statuses(self) -> None:
        falls = pd.DataFrame(
            {
                "fallid": [
                    "201",
                    "202",
                    "203",
                    "204",
                    "205",
                    "206",
                    "2147483648",
                    "208",
                    "208",
                    "209",
                    "not-numeric",
                    "210",
                ],
                "persnr": [
                    None,
                    "person-x",
                    "2147483648",
                    "504",
                    "505",
                    "506",
                    "507",
                    "508",
                    "508",
                    "509",
                    "510",
                    "510",
                ],
                "aufndat": [
                    "2024-01-01",
                    "2024-01-01",
                    "2024-01-01",
                    "not-a-date",
                    "2024-01-02",
                    "2024-01-03",
                    "2024-01-01",
                    "2024-01-01",
                    "2024-01-02",
                    "2024-01-03",
                    "2024-01-01",
                    "",
                ],
                "entldat": [
                    "2024-01-02",
                    "2024-01-02",
                    "2024-01-02",
                    "2024-01-02",
                    "not-a-date",
                    "2024-01-02",
                    "2024-01-02",
                    "2024-01-02",
                    "2024-01-03",
                    "",
                    "2024-01-02",
                    "",
                ],
                "falltyp": ["2"] * 12,
            }
        )
        statuses = pd.DataFrame(
            {
                "fallid": [
                    "201",
                    "202",
                    "203",
                    "204",
                    "205",
                    "206",
                    "2147483648",
                    "208",
                    "208",
                    "209",
                    "not-numeric",
                    "210",
                    "209",
                    "999",
                ],
                "fallstatusid": ["11"] * 12 + ["invalid", "1"],
            }
        )
        rules = approved_visit_rules()
        candidates, status_records = transform_visit_occurrence(
            falls, statuses, rules=rules
        )

        visits, report = validate_visit_occurrence(candidates, status_records, rules=rules)

        fall_report = report.loc[report["record_type"] == "fall"]
        self.assertTrue(visits.empty)
        self.assertEqual(
            fall_report["record_status"].tolist(),
            ["invalid"] * 9 + ["pending_review", "invalid", "invalid"],
        )
        issues_by_fall = fall_report.set_index("fallid")["quality_issues"]
        self.assertIn("missing visit end datetime", issues_by_fall.loc["209"])
        self.assertIn("missing person identifier", issues_by_fall.loc["201"])
        self.assertIn("persnr must be an integer", issues_by_fall.loc["202"])
        self.assertIn("person_id is outside", issues_by_fall.loc["203"])
        self.assertIn("invalid visit start datetime", issues_by_fall.loc["204"])
        self.assertIn("invalid visit end datetime", issues_by_fall.loc["205"])
        self.assertIn("before visit start datetime", issues_by_fall.loc["206"])
        self.assertIn("fallid is outside", issues_by_fall.loc["2147483648"])
        duplicate_issues = fall_report.loc[
            fall_report["fallid"] == "208",
            "quality_issues",
        ]
        self.assertTrue(duplicate_issues.str.contains("duplicate fallid").all())
        self.assertIn("fallid must be a non-null integer", issues_by_fall.loc["not-numeric"])
        self.assertIn("missing visit start datetime", issues_by_fall.loc["210"])
        status_report = report.loc[report["record_type"] == "fall_status"]
        self.assertEqual(
            status_report["record_status"].tolist(),
            ["invalid", "invalid", "invalid", "unmatched"],
        )
        self.assertIn("outside the signed 32-bit", status_report.iloc[0]["quality_issues"])
        self.assertIn(
            "fall_status fallid must be an integer",
            status_report.iloc[1]["quality_issues"],
        )
        self.assertIn("fallstatusid must be an integer", status_report.iloc[2]["quality_issues"])

    def test_csv_pipeline_outputs_omop_contract_and_quality_summary(self) -> None:
        fall_path = self.directory / "fall.csv"
        status_path = self.directory / "fall_status.csv"
        output_path = self.directory / "visit_occurrence.csv"
        report_path = self.directory / "quality_report.csv"
        pd.DataFrame(
            {
                "fallid": ["00100", "00101", "00102", "00103", "00104", "00105"],
                "persnr": ["05001", "05002", "05003", "05004", "05005", "05006"],
                "aufndat": [
                    "01.03.2024 10:30:00",
                    "2024-03-03 08:00:00",
                    "2024-03-04 10:00:00",
                    "2024-03-05 10:00:00",
                    "not-a-date",
                    "2024-03-06 10:00:00",
                ],
                "entldat": [
                    "02.03.2024 14:15:00",
                    "2024-03-03 09:00:00",
                    "2024-03-04 11:00:00",
                    "2024-03-05 11:00:00",
                    "2024-03-05 11:00:00",
                    "",
                ],
                "falltyp": ["2", "2", "2", "1", "2", "2"],
            }
        ).to_csv(fall_path, index=False)
        pd.DataFrame(
            {
                "fallid": ["100", "00100", "100", "00101", "00102", "00104", "99999"],
                "fallstatusid": ["1", "11", "11", "1", "3", "11", "1"],
            }
        ).to_csv(status_path, index=False)

        counts = run_visit_occurrence_csv_etl(
            fall_path,
            status_path,
            output_path,
            report_path,
        )

        visits = pd.read_csv(
            output_path,
            dtype={
                "visit_occurrence_id": "Int64",
                "person_id": "Int64",
                "visit_source_value": "string",
            },
        )
        report = pd.read_csv(report_path, dtype={"fallid": "string"})
        detail = report.loc[report["dq_report_section"] == "record"]
        statistics = self._summary(report)
        self.assertEqual(counts, (2, 7))
        self.assertEqual(visits.columns.tolist(), list(OMOP_VISIT_OCCURRENCE_COLUMNS))
        self.assertEqual(visits["visit_occurrence_id"].tolist(), [100, 101])
        self.assertEqual(visits["person_id"].tolist(), [5001, 5002])
        self.assertEqual(visits["visit_concept_id"].tolist(), [9201, 9202])
        self.assertEqual(visits["visit_type_concept_id"].tolist(), [32817, 32817])
        self.assertEqual(visits["visit_source_value"].tolist(), ["00100", "00101"])
        self.assertEqual(visits["visit_start_date"].tolist(), ["2024-03-01", "2024-03-03"])
        self.assertEqual(
            visits["visit_start_datetime"].tolist(),
            ["2024-03-01 10:30:00", "2024-03-03 08:00:00"],
        )
        self.assertEqual(visits["visit_end_date"].tolist(), ["2024-03-02", "2024-03-03"])
        self.assertEqual(
            visits["visit_end_datetime"].tolist(),
            ["2024-03-02 14:15:00", "2024-03-03 09:00:00"],
        )
        for column in (
            "visit_source_concept_id",
            "admitted_from_concept_id",
            "discharged_to_concept_id",
        ):
            self.assertEqual(visits[column].tolist(), [0, 0])
        for column in (
            "provider_id",
            "care_site_id",
            "admitted_from_source_value",
            "discharged_to_source_value",
            "preceding_visit_occurrence_id",
        ):
            self.assertTrue(visits[column].isna().all(), column)
        self.assertEqual(
            detail["record_status"].tolist(),
            [
                "included",
                "included",
                "pending_classification",
                "excluded",
                "invalid",
                "pending_review",
                "unmatched",
            ],
        )
        detail_by_fall = detail.loc[detail["record_type"] == "fall"].set_index("fallid")
        self.assertIn(
            "missing visit end datetime",
            detail_by_fall.loc["00105", "quality_issues"],
        )
        self.assertIn(
            "no matching fall_status rows",
            detail_by_fall.loc["00105", "quality_issues"],
        )
        self.assertEqual(
            statistics,
            {
                "source_fall_records": 6,
                "source_status_records": 7,
                "included_records": 2,
                "excluded_records": 3,
                "pending_review_records": 1,
                "pending_classification_records": 1,
                "invalid_records": 1,
                "unmatched_records": 1,
                "visit_records_written": 2,
            },
        )

    def test_completed_visit_end_date_rules(self) -> None:
        falls = pd.DataFrame(
            {
                "fallid": ["301", "302", "303", "304"],
                "persnr": ["601", "602", "603", "604"],
                "aufndat": ["2024-05-01"] * 4,
                "entldat": ["2024-05-05", "", "not-a-date", "2024-04-30"],
                "falltyp": ["2"] * 4,
            }
        )
        statuses = pd.DataFrame(
            {
                "fallid": ["301", "302", "303", "304"],
                "fallstatusid": ["11", "11", "11", "1"],
            }
        )

        rules = approved_visit_rules()
        candidates, status_records = transform_visit_occurrence(
            falls, statuses, rules=rules
        )
        visits, report = validate_visit_occurrence(candidates, status_records, rules=rules)

        fall_report = report.loc[report["record_type"] == "fall"]
        self.assertEqual(visits["visit_occurrence_id"].tolist(), [301])
        self.assertEqual(visits["visit_end_date"].tolist(), [date(2024, 5, 5)])
        self.assertEqual(
            fall_report["record_status"].tolist(),
            ["included", "pending_review", "invalid", "invalid"],
        )
        issues_by_fall = fall_report.set_index("fallid")["quality_issues"]
        self.assertIn("missing visit end datetime", issues_by_fall.loc["302"])
        self.assertIn("invalid visit end datetime", issues_by_fall.loc["303"])
        self.assertIn("before visit start datetime", issues_by_fall.loc["304"])

    def test_missing_source_columns_are_reported_before_transformation(self) -> None:
        falls = pd.DataFrame(
            {
                "fallid": ["1"],
                "persnr": ["10"],
                "aufndat": ["2024-01-01"],
                "falltyp": ["2"],
            }
        )
        statuses = pd.DataFrame({"fallid": ["1"], "fallstatusid": ["11"]})

        with self.assertRaisesRegex(ValueError, "entldat"):
            transform_visit_occurrence(falls, statuses)

        valid_falls = falls.assign(entldat=["2024-01-02"])
        with self.assertRaisesRegex(ValueError, "fallstatusid"):
            transform_visit_occurrence(
                valid_falls,
                statuses.drop(columns=["fallstatusid"]),
            )


if __name__ == "__main__":
    unittest.main()
