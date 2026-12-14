"""Synthetic PERSON ID normalization and duplicate-prevention tests."""

import unittest

import pandas as pd

from load.person_csv_loader import _parse_source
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
        """Leading-zero aliases are both rejected rather than silently merged."""
        source = transform_person(self._source_rows())

        report, valid = _parse_source(source)

        self.assertTrue(valid.empty)
        self.assertEqual(report["person_id"].tolist(), ["1", "1"])
        self.assertEqual(report["load_status"].tolist(), ["invalid", "invalid"])
        self.assertTrue(report["validation_issues"].str.contains("duplicate").all())

    def test_dataframe_contract_normalizes_ids_and_preserves_source_values(self) -> None:
        source_rows = self._source_rows()
        source_rows.loc[1, "persnr"] = "2"
        transformed = transform_person(source_rows)

        validated = validate_person_dataframe(transformed)

        self.assertEqual(validated["person_id"].tolist(), [1, 2])
        self.assertEqual(validated["person_source_value"].tolist(), ["001", "2"])


if __name__ == "__main__":
    unittest.main()
