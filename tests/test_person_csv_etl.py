"""CSV workflow tests using synthetic patient rows only."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from run_person_csv_etl import run_person_csv_etl


class PersonCsvEtlTests(unittest.TestCase):
    def test_writes_valid_person_rows_and_separate_quality_report(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            input_path = directory / "source.csv"
            output_path = directory / "output" / "person.csv"
            report_path = directory / "quality" / "report.csv"
            pd.DataFrame(
                {
                    "persnr": ["0007", "0008"],
                    "gebdat": ["1980-12-31", "not-a-date"],
                    "geschlecht": ["W", "M"],
                    "sex": ["2", "1"],
                }
            ).to_csv(input_path, index=False)

            counts = run_person_csv_etl(
                input_path,
                output_path,
                report_path,
                as_of_date=date(2020, 12, 31),
            )

            person = pd.read_csv(output_path, dtype={"person_id": "string"})
            quality_report = pd.read_csv(report_path, dtype={"persnr": "string"})
            detail_rows = quality_report.loc[quality_report["dq_report_section"] == "record"]
            statistics = quality_report.loc[
                quality_report["dq_report_section"] == "summary"
            ].set_index("dq_statistic")["dq_statistic_value"]
            self.assertEqual(counts, (1, 1))
            self.assertEqual(person["person_id"].tolist(), ["0007"])
            self.assertEqual(person["gender_concept_id"].tolist(), [8532])
            self.assertEqual(person.loc[0, "day_of_birth"], 31)
            self.assertEqual(detail_rows["persnr"].tolist(), ["0008"])
            self.assertEqual(detail_rows.iloc[0]["quality_issues"], "invalid birth date")
            self.assertEqual(statistics["cancelled_records"], 0)
            self.assertEqual(statistics["person_records_written"], 1)

    def test_cancelled_rows_are_reported_but_kept_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            input_path = directory / "source.csv"
            output_path = directory / "person.csv"
            report_path = directory / "quality_report.csv"
            pd.DataFrame(
                {
                    "persnr": ["0010", "0011", "0012"],
                    "gebdat": ["1980-12-31"] * 3,
                    "geschlecht": ["M", "W", "U"],
                    "storno_datum": [None, "2024-01-15", "  "],
                }
            ).to_csv(input_path, index=False)

            counts = run_person_csv_etl(
                input_path,
                output_path,
                report_path,
                as_of_date=date(2020, 12, 31),
            )

            person = pd.read_csv(output_path, dtype={"person_id": "string"})
            quality_report = pd.read_csv(report_path, dtype={"persnr": "string"})
            detail_rows = quality_report.loc[quality_report["dq_report_section"] == "record"]
            statistics = quality_report.loc[
                quality_report["dq_report_section"] == "summary"
            ].set_index("dq_statistic")["dq_statistic_value"]
            self.assertEqual(counts, (3, 1))
            self.assertEqual(person["person_id"].tolist(), ["0010", "0011", "0012"])
            self.assertEqual(len(person.columns), 18)
            self.assertNotIn("storno_datum", person.columns)
            self.assertEqual(detail_rows["persnr"].tolist(), ["0011"])
            self.assertEqual(detail_rows["record_status"].tolist(), ["cancelled_retained"])
            self.assertEqual(statistics["cancelled_records"], 1)
            self.assertEqual(statistics["cancelled_records_excluded"], 0)
            self.assertEqual(statistics["cancelled_records_in_detail_report"], 1)

    def test_cancelled_rows_can_be_excluded_and_not_listed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            input_path = directory / "source.csv"
            output_path = directory / "person.csv"
            report_path = directory / "quality_report.csv"
            pd.DataFrame(
                {
                    "persnr": ["0020", "0021"],
                    "gebdat": ["1980-12-31"] * 2,
                    "geschlecht": ["M", "W"],
                    "storno_datum": [None, "2024-01-15"],
                }
            ).to_csv(input_path, index=False)

            counts = run_person_csv_etl(
                input_path,
                output_path,
                report_path,
                as_of_date=date(2020, 12, 31),
                exclude_cancelled=True,
                report_cancelled=False,
            )

            person = pd.read_csv(output_path, dtype={"person_id": "string"})
            quality_report = pd.read_csv(report_path)
            statistics = quality_report.loc[
                quality_report["dq_report_section"] == "summary"
            ].set_index("dq_statistic")["dq_statistic_value"]
            self.assertEqual(counts, (1, 0))
            self.assertEqual(person["person_id"].tolist(), ["0020"])
            self.assertEqual(statistics["cancelled_records"], 1)
            self.assertEqual(statistics["cancellation_reporting_enabled"], 0)
            self.assertEqual(statistics["cancelled_records_excluded"], 1)
            self.assertEqual(statistics["cancelled_records_in_detail_report"], 0)


if __name__ == "__main__":
    unittest.main()
