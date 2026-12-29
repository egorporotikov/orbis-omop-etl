"""Offline tests for the read-only VISIT-scope quality analysis (no database, no .env).

Synthetic frames only; the source-discipline guard scans pin the runner's read-only,
approval-free contract.
"""

from __future__ import annotations

import ast
import unittest
from collections import Counter
from pathlib import Path

import pandas as pd

from run_condition_mapping_quality_analysis import parent_reference_states
from run_visit_scope_quality_analysis import (
    GROUP_OUT_OF_COMPLETED_SCOPE,
    GROUP_UNCLASSIFIED_COMPLETED,
    affected_parent_records,
    attendance_by_falltyp,
    date_state_distribution,
    detail_scope_ceiling,
    distribution_by_falltyp,
    eligible_cases,
    lid_case_distribution,
    scope_group_membership,
    structural_eligibility,
)

RUNNER_PATH = Path(__file__).resolve().parents[1] / "run_visit_scope_quality_analysis.py"
RUNNER_SOURCE = RUNNER_PATH.read_text(encoding="utf-8")

PARENT_ABSENT = "parent_visit_absent_cd_d8"


def pending_subset(reasons, keys):
    return pd.DataFrame({"_v_dq_reason": reasons, "_diagnosis_key": keys})


class AffectedParentRecordTests(unittest.TestCase):
    def setUp(self):
        self.case_by_key = {101: 10, 102: 10, 103: 21, 104: 21, 105: 30, 106: 99}
        self.subset = pending_subset(
            [PARENT_ABSENT, PARENT_ABSENT, PARENT_ABSENT, PARENT_ABSENT,
             PARENT_ABSENT, PARENT_ABSENT, "no_matching_concept_pending_review_cd_d5"],
            [101, 102, 103, 104, 105, 106, 101],
        )

    def _records(self, *, hypothetical=frozenset({30})):
        return affected_parent_records(
            self.subset,
            case_by_key=self.case_by_key,
            target_visit_ids={7},
            hypothetical_visit_ids=set(hypothetical),
            completed_case_ids={10},
            all_case_ids={10, 21, 30},
        )

    def test_only_parent_absent_rows_are_linked(self):
        records = self._records()
        self.assertEqual(len(records), 6)

    def test_states_follow_the_reference_ordering(self):
        states = Counter(record["state"] for record in self._records())
        self.assertEqual(states[GROUP_UNCLASSIFIED_COMPLETED], 2)
        self.assertEqual(states[GROUP_OUT_OF_COMPLETED_SCOPE], 2)
        self.assertEqual(states["parent_visit_load_ready_this_run"], 1)
        self.assertEqual(states["parent_visit_not_a_case"], 1)

    def test_counter_matches_parent_reference_states_exactly(self):
        mine = Counter(
            record["state"] for record in self._records()
        )
        theirs = parent_reference_states(
            self.subset,
            case_by_key=self.case_by_key,
            target_visit_ids={7},
            hypothetical_visit_ids={30},
            completed_case_ids={10},
            all_case_ids={10, 21, 30},
        )
        self.assertEqual(dict(mine), {key: int(value) for key, value in theirs.items()})

    def test_scope_group_membership_is_disjoint_and_counts_rows(self):
        unclassified, out_of_scope, rows = scope_group_membership(self._records())
        self.assertEqual(unclassified, {10})
        self.assertEqual(out_of_scope, {21})
        self.assertEqual(rows[GROUP_UNCLASSIFIED_COMPLETED], 2)
        self.assertEqual(rows[GROUP_OUT_OF_COMPLETED_SCOPE], 2)
        self.assertEqual(len(unclassified & out_of_scope), 0)


class StructuralTests(unittest.TestCase):
    def test_eligibility_requires_both_dates_and_person(self):
        falls = pd.DataFrame([
            {"fallid": 1, "falltyp": 2, "aufndat": "2020-01-01", "entldat": "2020-01-05",
             "persnr": 5},
            {"fallid": 2, "falltyp": 1, "aufndat": "2020-01-01", "entldat": None, "persnr": 5},
            {"fallid": 3, "falltyp": 3, "aufndat": None, "entldat": None, "persnr": None},
            {"fallid": 4, "falltyp": 5, "aufndat": "2020-01-01", "entldat": "2020-01-02",
             "persnr": None},
        ])
        elig = structural_eligibility(falls, {1, 2, 3, 4})
        self.assertEqual(eligible_cases(elig, {1, 2, 3, 4}), {1})
        self.assertEqual(date_state_distribution(elig), {
            "both_missing": 1, "end_missing": 1, "start_end_present": 2,
        })

    def test_unknown_cases_stay_unknown(self):
        elig = structural_eligibility(pd.DataFrame(), {9})
        self.assertEqual(elig, {})
        self.assertEqual(eligible_cases(elig, {9}), set())

    def test_falltyp_distribution_counts_rows_and_cases(self):
        elig = {
            1: {"falltyp": 2, "start_present": True, "end_present": True,
                "person_present": True},
            2: {"falltyp": 2, "start_present": True, "end_present": False,
                "person_present": True},
            3: {"falltyp": 1, "start_present": True, "end_present": True,
                "person_present": True},
        }
        dist = distribution_by_falltyp(
            elig,
            {GROUP_UNCLASSIFIED_COMPLETED: {1, 2}, GROUP_OUT_OF_COMPLETED_SCOPE: {3}},
            Counter({1: 4, 2: 1, 3: 2}),
        )
        self.assertEqual(dist[GROUP_UNCLASSIFIED_COMPLETED]["2"],
                         {"cases": 2, "scope_rows": 5, "eligible_cases": 1})
        self.assertEqual(dist[GROUP_OUT_OF_COMPLETED_SCOPE]["1"],
                         {"cases": 1, "scope_rows": 2, "eligible_cases": 1})


class LidDistributionTests(unittest.TestCase):
    def test_active_and_cancelled_rows_are_separated(self):
        rows = pd.DataFrame([
            {"case_id": 10, "lid": 13, "storniert": False},
            {"case_id": 10, "lid": 13, "storniert": True},
            {"case_id": 21, "lid": 0, "storniert": False},
            {"case_id": 77, "lid": 1, "storniert": False},
        ])
        stats = lid_case_distribution(rows, {10, 21, 30})
        self.assertEqual(stats["active_rows_by_lid"], {"0": 1, "13": 1})
        self.assertEqual(stats["cases_by_lid"], {"0": 1, "13": 1})
        self.assertEqual(stats["stornierte_rows"], 1)
        self.assertEqual(stats["faelle_ohne_statuszeile"], 1)


class DetailCeilingTests(unittest.TestCase):
    def test_window_and_bounds_states(self):
        att = pd.DataFrame([
            {"fallid": 1, "fallaufenthaltid": 11,
             "beginn": pd.Timestamp("2020-01-02"), "ende": pd.Timestamp("2020-01-05")},
            {"fallid": 1, "fallaufenthaltid": 12,
             "beginn": pd.Timestamp("2019-12-31"), "ende": pd.Timestamp("2020-01-05")},
            {"fallid": 1, "fallaufenthaltid": 13, "beginn": None, "ende": None},
            {"fallid": 2, "fallaufenthaltid": 14,
             "beginn": pd.Timestamp("2020-01-02"), "ende": pd.Timestamp("2020-01-05")},
        ])
        elig = {1: {"falltyp": 2, "start_present": True, "end_present": True,
                    "person_present": True,
                    "start": pd.Timestamp("2020-01-01"), "end": pd.Timestamp("2020-01-31")}}
        stats = detail_scope_ceiling(att, elig, {1})
        self.assertEqual(stats["scope_rows_total"], 4)
        self.assertEqual(stats["rows_within_parent_window"], 1)
        self.assertEqual(stats["rows_outside_parent_window"], 1)
        self.assertEqual(stats["rows_missing_bounds"], 1)
        self.assertEqual(stats["cases_with_scope_rows"], 1)

    def test_attendance_grouping_by_falltyp(self):
        agg = pd.DataFrame([
            {"case_id": 1, "attendance_rows": 3, "station_rows": 2, "station_beginn_rows": 2},
            {"case_id": 2, "attendance_rows": 1, "station_rows": 0, "station_beginn_rows": 0},
        ])
        elig = {1: {"falltyp": 2}, 2: {"falltyp": 2}}
        grouped = attendance_by_falltyp(agg, elig)
        self.assertEqual(grouped["2"], {
            "cases": 2, "attendance_rows": 4, "station_rows": 2, "cases_with_station": 1,
        })


def source_without_docstrings(source: str) -> str:
    tree = ast.parse(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(
                body[0].value, ast.Constant
            ) and isinstance(body[0].value.value, str):
                for number in range(body[0].lineno, body[0].end_lineno + 1):
                    lines[number - 1] = ""
    return "\n".join(lines)


class SourceDisciplineTests(unittest.TestCase):
    def test_runner_has_no_write_surface(self):
        tree = ast.parse(RUNNER_SOURCE)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        self.assertFalse([m for m in imported if m.startswith("load")], sorted(imported))
        code = source_without_docstrings(RUNNER_SOURCE)
        for forbidden in ("--execute", "authorize", "INSERT", "UPDATE", "DELETE", "MERGE",
                          ".execute(", "connection.begin", "commit("):
            self.assertNotIn(forbidden, code, forbidden)
        self.assertIn("read_only_connection", code)
        self.assertIn("fetch_dataframe", code)
        self.assertIn("simulate_parent_promotion", code)

    def test_runner_reuses_production_functions_not_a_second_engine(self):
        code = source_without_docstrings(RUNNER_SOURCE)
        for required in ("run_condition_dedup_and_validate", "bucket_counts",
                         "classify_pending", "audit_dedup_selection",
                         "resolve_visit_occurrence_care_site_units",
                         "extract_visit_detail_postgres"):
            self.assertIn(required, code, required)

    def test_runner_references_no_shipped_mapping_file(self):
        code = source_without_docstrings(RUNNER_SOURCE)
        self.assertNotIn("mappings/", code)
        self.assertNotIn("load_condition_mapping_config", code)
        self.assertNotIn("ApprovedVisitConceptRules(", code)


if __name__ == "__main__":
    unittest.main()
