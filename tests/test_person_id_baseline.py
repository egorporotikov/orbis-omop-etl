"""Synthetic, database-free characterization tests for PERSON ID handling."""

import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from load.person_csv_loader import _parse_source
from load.person_load import load_person
from transform.person_transform import transform_person
from validation.person_validation import validate_person_dataframe


class PersonIdBaselineTests(unittest.TestCase):
    @staticmethod
    def _source_rows() -> pd.DataFrame:
        return pd.DataFrame(
            {
                "persnr": ["001", "1"],
                "gebdat": ["1980-12-31", "1981-01-02"],
                "geschlecht": ["M", "W"],
            }
        )

    def test_csv_loader_normalizes_001_and_1_to_a_duplicate_person_id(self) -> None:
        """The CSV loader's integer conversion currently makes these IDs collide."""
        source = pd.DataFrame(
            {
                "person_id": pd.Series(["001", "1"], dtype="string"),
                "gender_concept_id": [8507, 8532],
                "year_of_birth": [1980, 1981],
                "race_concept_id": [0, 0],
                "ethnicity_concept_id": [0, 0],
            }
        )

        report, valid = _parse_source(source)

        self.assertTrue(valid.empty)
        self.assertEqual(report["person_id"].tolist(), ["001", "1"])
        self.assertEqual(report["load_status"].tolist(), ["invalid", "invalid"])
        self.assertTrue(report["validation_issues"].str.contains("duplicate").all())

    def test_legacy_load_person_validates_strings_but_passes_them_unchanged_to_writer(
        self,
    ) -> None:
        person = transform_person(self._source_rows())
        validate_person_dataframe(person)

        engine = MagicMock()
        connection = MagicMock()
        engine.begin.return_value.__enter__.return_value = connection

        with (
            patch("load.person_load.inspect") as inspect,
            patch.object(person, "to_sql") as to_sql,
        ):
            inspect.return_value.has_table.return_value = True
            loaded_count = load_person(engine, person, target_schema="dev_omop")

        self.assertEqual(loaded_count, 2)
        self.assertEqual(person["person_id"].tolist(), ["001", "1"])
        to_sql.assert_called_once_with(
            "person",
            connection,
            schema="dev_omop",
            if_exists="append",
            index=False,
            method="multi",
        )
        inspect.return_value.has_table.assert_called_once_with(
            "person",
            schema="dev_omop",
        )


if __name__ == "__main__":
    unittest.main()
