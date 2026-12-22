"""Synthetic tests for the prepared BfArM reference-catalog parser (§15/§16 second basis).

Offline only: the XML is a fixture in the test, no original file is read, no database is touched.
The guard pins the honest label: results are "prepared, not verified against the original" until
real BfArM files are delivered.
"""

import re
import unittest
from pathlib import Path

import pandas as pd

from extract.bfarm_icd_reference import (
    STAGE_A_YEAR_TO_DIAGTYPID,
    compare_bfarm_to_orbis,
    normalize_title,
    parse_bfarm_icd_catalog,
)

SAMPLE_XML = """
<Klassifikationen>
  <DiagnoseGruppen>
    <DiagnoseGruppe Code="A00-B99" Title="..." istDiagnosegruppe="true"/>
  </DiagnoseGruppen>
  <SystematischesVerzeichnis>
    <ICD-Code code="A01.1" istDiagnosegruppe="false">
      <Titel>  Paratyphus   B </Titel>
      <Schluessel>A01.1</Schluessel>
    </ICD-Code>
    <ICD-Code code="A02.0">
      <Titel>Salmonellen-Septikaemie</Titel>
      <Diagnosegruppe Code="A02">...</Diagnosegruppe>
    </ICD-Code>
    <ICD-Code code="B15"><Schluessel>Delta-Hepatitis</Schluessel></ICD-Code>
    <ICD-Code><Titel>ohne Code, wird uebersprungen</Titel></ICD-Code>
  </SystematischesVerzeichnis>
</Klassifikationen>
"""


class ParseBfarmCatalogTests(unittest.TestCase):
    def test_parses_codes_with_normalized_titles(self):
        frame = parse_bfarm_icd_catalog(SAMPLE_XML)
        self.assertEqual(list(frame["code"]), ["A01.1", "A02.0", "B15"])
        self.assertEqual(list(frame["title"]), ["paratyphus b", "salmonellen-septikaemie", "delta-hepatitis"])

    def test_title_falls_back_to_schluessel(self):
        frame = parse_bfarm_icd_catalog(SAMPLE_XML)
        self.assertEqual(frame.loc[frame["code"] == "B15", "title"].iloc[0], "delta-hepatitis")

    def test_empty_catalog_raises_instead_of_passing_as_no_changes(self):
        with self.assertRaises(ValueError):
            parse_bfarm_icd_catalog("<Klassifikationen><ICD-Code><Titel>x</Titel></ICD-Code></Klassifikationen>")

    def test_normalize_title_matches_orbis_side_rules(self):
        self.assertEqual(normalize_title("  Akute   Bronchitis \n"), "akute bronchitis")


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.bfarm = pd.DataFrame(
            [
                {"code": "A01.1", "title": "paratyphus b"},
                {"code": "A02.0", "title": "salmonellen-septikämie"},
                {"code": "Z55.0", "title": "analphabetismus"},
            ]
        )
        self.orbis = pd.DataFrame(
            [
                {"code": "A01.1", "title": "paratyphus b"},
                {"code": "A02.0", "title": "salmonellen-septikaemie"},
                {"code": "B15", "title": "delta-hepatitis"},
            ]
        )
        self.summary = compare_bfarm_to_orbis(self.bfarm, self.orbis)

    def test_counts_are_aggregates_only(self):
        self.assertEqual(self.summary["codes_in_both"], 2)
        self.assertEqual(self.summary["titles_equal"], 1)
        self.assertEqual(self.summary["titles_differ"], 1)
        self.assertEqual(self.summary["codes_only_in_bfarm"], 1)
        self.assertEqual(self.summary["codes_only_in_orbis"], 1)

    def test_summary_never_claims_original_verification(self):
        self.assertFalse(self.summary["verified_against_original_file"])
        self.assertEqual(self.summary["writes_performed"], 0)

    def test_summary_carries_no_codes(self):
        self.assertEqual(
            set(self.summary),
            {
                "bfarm_codes", "orbis_codes", "codes_in_both", "titles_equal", "titles_differ",
                "codes_only_in_bfarm", "codes_only_in_orbis",
                "verified_against_original_file", "writes_performed",
            },
        )

    def test_stage_a_year_mapping(self):
        self.assertEqual(STAGE_A_YEAR_TO_DIAGTYPID, {2022: 39, 2023: 40, 2024: 41, 2025: 42})


class ModuleGuardTests(unittest.TestCase):
    def test_module_has_no_database_or_network_or_write_path(self):
        source = Path("extract", "bfarm_icd_reference.py").read_text(encoding="utf-8")
        self.assertNotIn("create_engine", source)
        self.assertNotIn("load_settings", source)
        self.assertNotIn("urllib", source)
        self.assertNotIn("requests", source)
        self.assertNotIn("open(", source)
        self.assertIsNone(re.search(r"\b(INSERT|UPDATE|DELETE|DROP)\b", source))

    def test_module_never_confirms_versions(self):
        source = Path("extract", "bfarm_icd_reference.py").read_text(encoding="utf-8")
        self.assertNotIn("condition_occurrence_mapping", source)
        self.assertNotIn("confirmed_catalog_version_ids", source)


if __name__ == "__main__":
    unittest.main()
