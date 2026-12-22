"""Synthetic tests for the ICD-10-GM version comparison tooling (dossier §15).

No .env, no network, no database: the aggregate frames are injected. The guards pin the two hard
rules of the task: the recommendation never confirms a version, and the tooling never reads or
writes the signed mapping configuration.
"""

import re
import unittest
from pathlib import Path

import pandas as pd

from reporting.icd_version_report import (
    RECOMMENDATION_DISCLAIMER,
    RECOMMENDATION_NOT_USED,
    RECOMMENDATION_TIER_A,
    RECOMMENDATION_TIER_B,
    RECOMMENDATION_TIER_C,
    VERSION_REPORT_COLUMNS,
    build_version_comparison_report,
    format_version_comparison_lines,
    recommend_for_version,
    version_report_frame,
)
from run_condition_icd_version_comparison import (
    REPORT_DIRECTORY,
    parse_version_ids,
    run_icd_version_comparison,
    write_report_csv,
)

TOOLING_FILES = (
    Path("extract") / "condition_icd_version_extract.py",
    Path("reporting") / "icd_version_report.py",
    Path("run_condition_icd_version_comparison.py"),
)


def _vocab_rows():
    return pd.DataFrame(
        [
            {
                "diagtypid": 21,
                "diagtyp": "ICD 10 Version 2004",
                "pairs": 15127,
                "total_rows": 1000,
                "unique_target": 800,
                "ambiguous": 10,
                "valid_without_maps": 5,
                "deprecated_only": 20,
                "outside_domain": 150,
                "code_absent": 15,
            },
            {
                "diagtypid": 42,
                "diagtyp": "ICD-10-GM Version 2025 (BfArM)",
                "pairs": 16817,
                "total_rows": 1000,
                "unique_target": 810,
                "ambiguous": 12,
                "valid_without_maps": 2,
                "deprecated_only": 0,
                "outside_domain": 170,
                "code_absent": 6,
            },
            {
                "diagtypid": 30,
                "diagtyp": "ICD 10 Version 2013",
                "pairs": 10,
                "total_rows": 0,
                "unique_target": 0,
                "ambiguous": 0,
                "valid_without_maps": 0,
                "deprecated_only": 0,
                "outside_domain": 0,
                "code_absent": 0,
            },
        ]
    )


def _catalog_rows():
    return pd.DataFrame(
        [
            {
                "diagtypid": 21,
                "diagtyp": "ICD 10 Version 2004",
                "catalog_codes": 15127,
                "codes_unchanged": 12000,
                "codes_redefined": 900,
                "codes_removed": 2227,
                "used_rows": 950,
                "rows_unchanged": 700,
                "rows_redefined": 230,
                "rows_removed": 20,
            },
            {
                "diagtypid": 42,
                "diagtyp": "ICD-10-GM Version 2025 (BfArM)",
                "catalog_codes": 16817,
                "codes_unchanged": 16700,
                "codes_redefined": 100,
                "codes_removed": 17,
                "used_rows": 990,
                "rows_unchanged": 980,
                "rows_redefined": 10,
                "rows_removed": 0,
            },
        ]
    )


def _profile_rows():
    return pd.DataFrame(
        [
            {"diagtypid": 21, "diagtyp": "ICD 10 Version 2004", "rows": 15127, "codes": 15127, "titled": 15127},
            {"diagtypid": 42, "diagtyp": "ICD-10-GM Version 2025 (BfArM)", "rows": 16817, "codes": 16817, "titled": 16817},
            {"diagtypid": 43, "diagtyp": "ICD-10-GM Version 2026 (BfArM)", "rows": 16905, "codes": 16905, "titled": 16905},
        ]
    )


def _removed_rows():
    return pd.DataFrame(
        [
            {
                "diagtypid": 21,
                "removed_vocab_absent": 1,
                "removed_unique_target": 500,
                "removed_ambiguous": 10,
                "removed_deprecated": 20,
            },
        ]
    )


class ParseVersionIdsTests(unittest.TestCase):
    def test_default_range_is_the_icd10_era_without_the_reference(self):
        self.assertEqual(parse_version_ids(None), list(range(21, 43)))

    def test_ranges_and_lists(self):
        self.assertEqual(parse_version_ids("39,40,41,42"), [39, 40, 41, 42])
        self.assertEqual(parse_version_ids("21-23,42"), [21, 22, 23, 42])

    def test_bad_input_is_rejected(self):
        for raw in ("", "abc", "23-21", "21,21"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    parse_version_ids(raw)


class RecommendationTests(unittest.TestCase):
    def test_tier_a_when_version_attributable_is_minimal(self):
        recommendation, _ = recommend_for_version(
            {"total_rows": 1000, "deprecated_only": 0, "code_absent": 1, "outside_domain": 150,
             "valid_without_maps": 0, "rows_redefined": 10, "used_rows": 1000}
        )
        self.assertEqual(recommendation, RECOMMENDATION_TIER_A)

    def test_structural_share_never_blocks_tier_a(self):
        recommendation, note = recommend_for_version(
            {"total_rows": 1000, "deprecated_only": 0, "code_absent": 0, "outside_domain": 230,
             "valid_without_maps": 20, "rows_redefined": 0, "used_rows": 1000}
        )
        self.assertEqual(recommendation, RECOMMENDATION_TIER_A)
        self.assertIn("strukturell nicht mappbar 25.0 %", note)

    def test_tier_b_when_redefined_share_is_elevated(self):
        recommendation, note = recommend_for_version(
            {"total_rows": 1000, "deprecated_only": 2, "code_absent": 6, "outside_domain": 100,
             "valid_without_maps": 0, "rows_redefined": 40, "used_rows": 1000}
        )
        self.assertEqual(recommendation, RECOMMENDATION_TIER_B)
        self.assertIn("Titeländerungsanteil", note)

    def test_tier_c_when_version_attributable_is_large(self):
        recommendation, note = recommend_for_version(
            {"total_rows": 1000, "deprecated_only": 42, "code_absent": 5, "outside_domain": 0,
             "valid_without_maps": 0, "rows_redefined": 500, "used_rows": 1000}
        )
        self.assertEqual(recommendation, RECOMMENDATION_TIER_C)
        self.assertIn("Titeländerungsanteil", note)

    def test_unused_version_gets_no_recommendation(self):
        recommendation, _ = recommend_for_version({"total_rows": 0})
        self.assertEqual(recommendation, RECOMMENDATION_NOT_USED)


class ReportBuilderTests(unittest.TestCase):
    def setUp(self):
        self.report = build_version_comparison_report(
            _vocab_rows(), _catalog_rows(), reference_diagtypid=43, reference_label="ICD10GM 2026"
        )

    def test_versions_sorted_and_reference_never_compared(self):
        ids = [row["diagtypid"] for row in self.report["versions"]]
        self.assertEqual(ids, [21, 30, 42])
        self.assertNotIn(43, ids)

    def test_shares_and_catalog_columns_merge(self):
        by_id = {row["diagtypid"]: row for row in self.report["versions"]}
        self.assertEqual(by_id[21]["unique_share"], 80.0)
        self.assertEqual(by_id[21]["redefined_share"], round(230 / 950 * 100, 2))
        self.assertEqual(by_id[21]["codes_removed"], 2227)
        self.assertEqual(by_id[42]["codes_redefined"], 100)

    def test_missing_catalog_row_degrades_to_zeroes_not_failure(self):
        by_id = {row["diagtypid"]: row for row in self.report["versions"]}
        self.assertEqual(by_id[30]["catalog_codes"], 0)
        self.assertEqual(by_id[30]["recommendation"], RECOMMENDATION_NOT_USED)

    def test_attributable_and_structural_shares_are_separated(self):
        by_id = {row["diagtypid"]: row for row in self.report["versions"]}
        self.assertEqual(by_id[21]["attributable_share"], 3.5)
        self.assertEqual(by_id[21]["structural_share"], 15.5)
        self.assertEqual(by_id[21]["blocked_share"], 19.0)

    def test_removed_cross_merges_per_version(self):
        report = build_version_comparison_report(
            _vocab_rows(), _catalog_rows(), reference_diagtypid=43, removed_cross=_removed_rows()
        )
        by_id = {row["diagtypid"]: row for row in report["versions"]}
        self.assertEqual(by_id[21]["removed_unique_target"], 500)
        self.assertEqual(by_id[21]["removed_deprecated"], 20)
        self.assertEqual(by_id[42]["removed_unique_target"], 0)

    def test_report_never_confirms_and_never_writes(self):
        self.assertEqual(self.report["auto_confirmed_versions"], [])
        self.assertEqual(self.report["writes_performed"], 0)
        self.assertIn("keine Freigabe", self.report["disclaimer"])

    def test_format_lines_carry_shares_and_disclaimer(self):
        lines = format_version_comparison_lines(self.report)
        joined = "\n".join(lines)
        self.assertIn("[42]", joined)
        self.assertIn("eindeutiges Ziel", joined)
        self.assertIn(RECOMMENDATION_DISCLAIMER, joined)
        self.assertIn("writes performed: 0", joined)

    def test_csv_frame_has_only_aggregate_columns(self):
        frame = version_report_frame(self.report)
        self.assertEqual(tuple(frame.columns), VERSION_REPORT_COLUMNS)


class RunnerInjectionTests(unittest.TestCase):
    def test_injected_frames_bypass_the_database_entirely(self):
        report = run_icd_version_comparison(
            None,
            source_schema="orbis",
            target_schema="dev_omop",
            reference_diagtypid=43,
            compared_diagtypids=[21, 30, 42],
            vocabulary_classes=_vocab_rows(),
            catalog_classes=_catalog_rows(),
            catalog_profile=_profile_rows(),
            removed_cross=_removed_rows(),
        )
        self.assertEqual(report["reference_label"], "ICD-10-GM Version 2026 (BfArM)")
        self.assertEqual(report["totals"]["versions_compared"], 3)

    def test_missing_frames_require_an_engine(self):
        with self.assertRaises(ValueError):
            run_icd_version_comparison(
                None, source_schema="orbis", target_schema="dev_omop",
                vocabulary_classes=_vocab_rows(),
            )

    def test_report_csv_stays_inside_data_output(self):
        report = run_icd_version_comparison(
            None,
            source_schema="orbis",
            target_schema="dev_omop",
            vocabulary_classes=_vocab_rows(),
            catalog_classes=_catalog_rows(),
            catalog_profile=_profile_rows(),
            removed_cross=_removed_rows(),
        )
        with self.assertRaises(ValueError):
            write_report_csv(report, Path("mappings") / "stolen.csv")
        self.assertEqual(REPORT_DIRECTORY, Path("data", "output"))


class NoAutoReleaseGuardTests(unittest.TestCase):
    def test_tooling_never_touches_the_signed_mapping_file(self):
        for path in TOOLING_FILES:
            source = Path(path).read_text(encoding="utf-8")
            self.assertNotIn("condition_occurrence_mapping", source, str(path))
            self.assertNotIn("confirmed_catalog_version_ids", source, str(path))
            self.assertNotIn("version_compatibility", source, str(path))

    def test_tooling_has_no_write_path(self):
        runner_source = Path("run_condition_icd_version_comparison.py").read_text(encoding="utf-8")
        self.assertNotIn('"--execute"', runner_source)
        self.assertNotIn('"--authorize', runner_source)
        extract_source = Path("extract", "condition_icd_version_extract.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b(INSERT|UPDATE|DELETE|DROP|CREATE)\b", extract_source),
                          "version comparison must stay SELECT-only")


if __name__ == "__main__":
    unittest.main()
