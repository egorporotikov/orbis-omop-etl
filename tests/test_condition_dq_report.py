import logging
import unittest

import pandas as pd

from reporting.condition_report import (
    log_condition_quality_diagnostics,
    summarize_condition_dq_diagnostics,
)
from validation.condition_occurrence_validation import ConditionValidationOutcome


def _bucket(reasons: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "condition_occurrence_id": list(range(1, len(reasons) + 1)),
            "condition_concept_id": [0] * len(reasons),
            "_dq_reason": reasons,
        }
    )


def _outcome() -> ConditionValidationOutcome:
    return ConditionValidationOutcome(
        load_ready=pd.DataFrame(
            {
                "condition_occurrence_id": [1, 2],
                "condition_concept_id": [439314, 198082],
            }
        ),
        pending=_bucket(
            [
                "no_matching_concept_pending_review_cd_d5",
                "no_matching_concept_pending_review_cd_d5",
                "parent_visit_absent_cd_d8",
            ]
        ),
        excluded=_bucket(["excluded_cd_d4_no_valid_condition_concept"]),
        rejected=pd.DataFrame(columns=["condition_occurrence_id", "condition_concept_id", "_dq_reason"]),
    )


def _candidates() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "_code_state": [
                "mapped_unique_standard_target",
                "mapped_unique_standard_target",
                "maps_to_relationship_missing",
                "target_outside_condition_domain",
            ],
            "_concept_state": [
                "unique_standard_condition_target_applied",
                "no_matching_concept_pending_review",
                "no_matching_concept_pending_review",
                "excluded_by_cd_d4_not_loaded",
            ],
            "_compatibility_state": [
                "catalog_version_confirmed_by_name",
                "catalog_version_pending_confirmation",
                None,
                None,
            ],
            "_title_gate_state": ["unchanged", None, "unchanged", None],
            "_catalog_date_state": [None, None, None, None],
        }
    )


class _LoadResult:
    dry_run = True
    loaded_rows = 0
    existing_id_conflicts = 1


class ConditionDqReportTests(unittest.TestCase):
    def test_summary_carries_bucket_reasons_and_states(self) -> None:
        report = summarize_condition_dq_diagnostics(
            _outcome(), _candidates(), load_result=_LoadResult()
        )
        self.assertEqual(report["load_ready"], 2)
        self.assertEqual(report["pending"], 3)
        self.assertEqual(report["excluded"], 1)
        self.assertEqual(report["rejected"], 0)
        self.assertEqual(report["concepts_applied"], 2)
        self.assertEqual(
            report["reason_counts"]["pending"]["no_matching_concept_pending_review_cd_d5"], 2
        )
        self.assertEqual(
            report["reason_counts"]["pending"]["parent_visit_absent_cd_d8"], 1
        )
        self.assertEqual(
            report["reason_counts"]["excluded"]["excluded_cd_d4_no_valid_condition_concept"], 1
        )
        self.assertEqual(report["reason_counts"]["rejected"], {})
        self.assertEqual(
            report["code_state_counts"]["target_outside_condition_domain"], 1
        )
        self.assertEqual(
            report["compatibility_state_counts"]["catalog_version_confirmed_by_name"], 1
        )
        self.assertNotIn("None", report["compatibility_state_counts"])
        self.assertEqual(report["load"]["existing_id_conflicts"], 1)
        self.assertTrue(report["load"]["dry_run"])
        self.assertFalse(report["auto_selection_performed"])

    def test_log_lines_are_unified_and_aggregate_only(self) -> None:
        logger = logging.getLogger("test_condition_dq_report")
        with self.assertLogs(logger, level="INFO") as captured:
            log_condition_quality_diagnostics(
                _outcome(),
                _candidates(),
                logger,
                load_result=_LoadResult(),
                resolver_report={"resolutions": 7, "distinct_pairs": 4, "cache_hits": 3},
            )
        text = "\n".join(captured.output)
        self.assertIn("CONDITION DQ metric total_candidates=6", text)
        self.assertIn("CONDITION DQ pending_reason", text)
        self.assertIn("no_matching_concept_pending_review_cd_d5=2", text)
        self.assertIn("CONDITION DQ excluded_reason", text)
        self.assertIn("CONDITION DQ code_state", text)
        self.assertIn("CONDITION DQ compatibility_state", text)
        self.assertIn("CONDITION DQ load dry_run=True loaded_rows=0 existing_id_conflicts=1", text)
        self.assertIn("CONDITION DQ resolver resolutions=7 distinct_pairs=4 cache_hits=3", text)
        self.assertNotIn("CONDITION DQ rejected_reason", text)

    def test_summary_without_candidates_or_load_result_stays_complete(self) -> None:
        report = summarize_condition_dq_diagnostics(_outcome())
        self.assertEqual(report["total_candidates"], 6)
        self.assertNotIn("load", report)
        self.assertNotIn("resolver", report)
        self.assertEqual(report["code_state_counts"], {})

    def test_rejected_reasons_are_reported(self) -> None:
        outcome = ConditionValidationOutcome(
            load_ready=pd.DataFrame(columns=["condition_occurrence_id", "condition_concept_id"]),
            pending=_bucket([]),
            excluded=_bucket([]),
            rejected=_bucket(["duplicate_condition_occurrence_id"]),
        )
        report = summarize_condition_dq_diagnostics(outcome)
        self.assertEqual(
            report["reason_counts"]["rejected"]["duplicate_condition_occurrence_id"], 1
        )


if __name__ == "__main__":
    unittest.main()
