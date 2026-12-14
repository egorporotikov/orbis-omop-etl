"""CSV workflow tests using synthetic patient rows only."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from run_person_csv_etl import run_person_csv_etl


class PersonCsvEtlTests(unittest.TestCase):
    def test_missing_optional_cancellation_column_is_treated_as_not_cancelled(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            input_path = directory / "source.csv"
            output_path = directory / "person.csv"
            report_path = directory / "quality_report.csv"
            pd.DataFrame(
                {
                    "persnr": ["0100", "0101"],
                    "gebdat": ["1980-12-31", "1981-01-02"],
                    "geschlecht": ["M", "W"],
                }
            ).to_csv(input_path, index=False)

            counts = run_person_csv_etl(
                input_path,
                output_path,
                report_path,
                as_of_date=date(2020, 12, 31),
            )

            person = pd.read_csv(output_path, dtype={"person_id": "string"})
            quality_report = pd.read_csv(report_path)
            statistics = quality_report.loc[
                quality_report["dq_report_section"] == "summary"
            ].set_index("dq_statistic")["dq_statistic_value"]
            self.assertEqual(counts, (2, 0))
            self.assertEqual(person["person_id"].tolist(), ["100", "101"])
            self.assertEqual(statistics["source_records"], 2)
            self.assertEqual(statistics["cancelled_records"], 0)
            self.assertEqual(statistics["invalid_records"], 0)
            self.assertEqual(statistics["person_records_written"], 2)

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
            self.assertEqual(person["person_id"].tolist(), ["7"])
            self.assertEqual(person["gender_concept_id"].tolist(), [8532])
            self.assertEqual(person.loc[0, "day_of_birth"], 31)
            self.assertEqual(detail_rows["persnr"].tolist(), ["0008"])
            self.assertEqual(
                detail_rows.iloc[0]["quality_issues"],
                "year_of_birth must not be null; invalid birth date",
            )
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
            self.assertEqual(person["person_id"].tolist(), ["10", "11", "12"])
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
            self.assertEqual(person["person_id"].tolist(), ["20"])
            self.assertEqual(statistics["cancelled_records"], 1)
            self.assertEqual(statistics["cancellation_reporting_enabled"], 0)
            self.assertEqual(statistics["cancelled_records_excluded"], 1)
            self.assertEqual(statistics["cancelled_records_in_detail_report"], 0)

    def test_cancellation_options_and_quality_counts_for_all_combinations(self) -> None:
        source_rows = pd.DataFrame(
            {
                "persnr": ["0200", "0201", "0202", "0203", "0204", "0205"],
                "gebdat": [
                    "1980-12-31",
                    "1980-12-31",
                    "1980-12-31",
                    "1980-12-31",
                    "not-a-date",
                    "not-a-date",
                ],
                "geschlecht": ["M", "W", "U", "D", "X", "M"],
                "storno_datum": [None, "", "  ", "2020-01-15", "2020-01-15", None],
            }
        )
        expected_cases = {
            (False, False): (4, 2, ["0204", "0205"], ["invalid_and_cancelled", "invalid"], 1),
            (False, True): (
                4,
                3,
                ["0203", "0204", "0205"],
                ["cancelled_retained", "invalid_and_cancelled", "invalid"],
                2,
            ),
            (True, False): (3, 2, ["0204", "0205"], ["invalid_and_cancelled", "invalid"], 1),
            (True, True): (
                3,
                3,
                ["0203", "0204", "0205"],
                ["cancelled_excluded", "invalid_and_cancelled", "invalid"],
                2,
            ),
        }

        for (exclude_cancelled, report_cancelled), expected in expected_cases.items():
            with self.subTest(
                exclude_cancelled=exclude_cancelled,
                report_cancelled=report_cancelled,
            ):
                (
                    expected_person_count,
                    expected_detail_count,
                    expected_ids,
                    expected_statuses,
                    expected_cancelled_in_detail,
                ) = expected
                with tempfile.TemporaryDirectory() as temporary_directory:
                    directory = Path(temporary_directory)
                    input_path = directory / "source.csv"
                    output_path = directory / "person.csv"
                    report_path = directory / "quality_report.csv"
                    source_rows.to_csv(input_path, index=False)

                    counts = run_person_csv_etl(
                        input_path,
                        output_path,
                        report_path,
                        as_of_date=date(2020, 12, 31),
                        exclude_cancelled=exclude_cancelled,
                        report_cancelled=report_cancelled,
                    )

                    person = pd.read_csv(output_path, dtype={"person_id": "string"})
                    quality_report = pd.read_csv(
                        report_path,
                        dtype={"persnr": "string"},
                    )
                    details = quality_report.loc[
                        quality_report["dq_report_section"] == "record"
                    ]
                    summary = quality_report.loc[
                        quality_report["dq_report_section"] == "summary"
                    ].set_index("dq_statistic")["dq_statistic_value"]

                    self.assertEqual(counts, (expected_person_count, expected_detail_count))
                    self.assertEqual(
                        person["person_id"].tolist(),
                        ["200", "201", "202"]
                        + ([] if exclude_cancelled else ["203"]),
                    )
                    self.assertEqual(details["persnr"].tolist(), expected_ids)
                    self.assertEqual(details["record_status"].tolist(), expected_statuses)
                    self.assertEqual(summary["source_records"], 6)
                    self.assertEqual(summary["cancelled_records"], 2)
                    self.assertEqual(
                        summary["cancellation_reporting_enabled"],
                        int(report_cancelled),
                    )
                    self.assertEqual(summary["exclude_cancelled_enabled"], int(exclude_cancelled))
                    self.assertEqual(
                        summary["cancelled_records_excluded"],
                        2 if exclude_cancelled else 0,
                    )
                    self.assertEqual(
                        summary["cancelled_records_in_detail_report"],
                        expected_cancelled_in_detail,
                    )
                    self.assertEqual(summary["invalid_records"], 2)
                    self.assertEqual(summary["person_records_written"], expected_person_count)
                    self.assertEqual(
                        details.loc[details["persnr"] == "0204", "quality_issues"].iloc[0],
                        (
                            "year_of_birth must not be null; invalid birth date; "
                            "cancelled source record"
                            if report_cancelled
                            else "year_of_birth must not be null; invalid birth date"
                        ),
                    )


if __name__ == "__main__":
    unittest.main()
