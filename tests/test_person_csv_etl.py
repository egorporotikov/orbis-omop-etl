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
            self.assertEqual(counts, (1, 1))
            self.assertEqual(person["person_id"].tolist(), ["0007"])
            self.assertEqual(person["gender_concept_id"].tolist(), [8532])
            self.assertEqual(person.loc[0, "day_of_birth"], 31)
            self.assertEqual(quality_report["persnr"].tolist(), ["0008"])
            self.assertEqual(quality_report.loc[0, "quality_issues"], "invalid birth date")


if __name__ == "__main__":
    unittest.main()
