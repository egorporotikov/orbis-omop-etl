"""Synthetic tests for the separate configurable falltyp decision layer."""

import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
import yaml

from reporting.falltyp_rule_report import (
    log_falltyp_decision_summary,
    summarize_falltyp_decisions,
)
from shared.falltyp_rules import (
    DEFAULT_FALLTYP_RULES_PATH,
    FALLTYP_ACTIONS,
    create_falltyp_rule_evaluator,
    load_falltyp_rules,
)


class FalltypRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.evaluator = create_falltyp_rule_evaluator()

    def test_all_configured_falltyp_actions_and_reasons(self) -> None:
        decisions = self.evaluator.evaluate_many([0, 1, 2, 3, 5, 7])

        self.assertEqual(
            [(decision.falltyp, decision.action, decision.reason) for decision in decisions],
            [
                (0, "DEFER", "planned_case"),
                (1, "DEFER", "current_case"),
                (2, "INCLUDE", "discharged_case"),
                (3, "EXCLUDE", "cancelled_case"),
                (5, "PENDING_REVIEW", "historical_import"),
                (7, "OUT_OF_SCOPE", "billing_case"),
            ],
        )
        self.assertTrue(all(decision.source_system == "ORBIS" for decision in decisions))
        self.assertTrue(all(decision.rule_version == "1.0" for decision in decisions))
        self.assertTrue(all(decision.decision_status == "PROPOSED" for decision in decisions))
        self.assertTrue(
            all(decision.approval_status == "PENDING_REVIEW" for decision in decisions)
        )
        self.assertTrue(all(decision.reviewer is None for decision in decisions))
        self.assertTrue(all(decision.reviewed_at is None for decision in decisions))
        self.assertEqual(decisions[4].proposed_future_action, "INCLUDE_IF_VALID")
        self.assertIsNone(decisions[2].proposed_future_action)

    def test_unknown_malformed_and_missing_codes_remain_pending(self) -> None:
        decisions = self.evaluator.evaluate_many([42, "not-a-code", None, "", pd.NA])

        self.assertEqual(
            [(decision.falltyp_label, decision.action, decision.reason) for decision in decisions],
            [
                ("42", "PENDING_REVIEW", "unknown_falltyp"),
                ("UNKNOWN", "PENDING_REVIEW", "unknown_falltyp"),
                ("MISSING", "PENDING_REVIEW", "missing_falltyp"),
                ("MISSING", "PENDING_REVIEW", "missing_falltyp"),
                ("MISSING", "PENDING_REVIEW", "missing_falltyp"),
            ],
        )

    def test_aggregate_report_counts_each_falltyp_and_action(self) -> None:
        decisions = self.evaluator.evaluate_many(
            [0, 1, 2, 3, 5, 7, 42, None, "not-a-code"]
        )

        metrics, grouped = summarize_falltyp_decisions(decisions)

        self.assertEqual(metrics["total_decisions"], 9)
        self.assertEqual(
            {action: metrics[action] for action in FALLTYP_ACTIONS},
            {
                "INCLUDE": 1,
                "EXCLUDE": 1,
                "DEFER": 2,
                "PENDING_REVIEW": 4,
                "OUT_OF_SCOPE": 1,
            },
        )
        self.assertEqual(
            list(grouped.columns),
            ["falltyp", *FALLTYP_ACTIONS, "total"],
        )
        self.assertEqual(
            int(grouped.loc[grouped["falltyp"] == "5", "PENDING_REVIEW"].iloc[0]),
            1,
        )
        self.assertEqual(
            int(grouped.loc[grouped["falltyp"] == "MISSING", "total"].iloc[0]),
            1,
        )
        self.assertIn("UNKNOWN", grouped["falltyp"].tolist())

    def test_report_logger_emits_only_aggregate_decisions(self) -> None:
        logger = logging.getLogger("test.falltyp_rule_report")
        decisions = self.evaluator.evaluate_many([0, 2, 42, None, "not-a-code"])

        with self.assertLogs(logger, level="INFO") as captured:
            log_falltyp_decision_summary(decisions, logger)

        output = "\n".join(captured.output)
        self.assertIn("FALLTYP decision metric INCLUDE=1", output)
        self.assertIn("falltyp=UNKNOWN", output)
        self.assertNotIn("not-a-code", output)

    def test_empty_aggregate_has_all_action_columns_and_zero_counts(self) -> None:
        metrics, grouped = summarize_falltyp_decisions(())

        self.assertEqual(metrics["total_decisions"], 0)
        self.assertTrue(all(metrics[action] == 0 for action in FALLTYP_ACTIONS))
        self.assertTrue(grouped.empty)
        self.assertEqual(list(grouped.columns), ["falltyp", *FALLTYP_ACTIONS, "total"])

    def test_unapproved_and_unknown_codes_cannot_be_configured_to_include(self) -> None:
        config = yaml.safe_load(
            DEFAULT_FALLTYP_RULES_PATH.read_text(encoding="utf-8")
        )
        with TemporaryDirectory() as directory:
            config_path = Path(directory) / "falltyp_rules.yaml"
            config["rules"]["0"]["action"] = "INCLUDE"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "falltyp 0, 1, and 5"):
                load_falltyp_rules(config_path)

            config["rules"]["0"]["action"] = "DEFER"
            config["unknown_rule"]["action"] = "INCLUDE"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unknown falltyp values"):
                load_falltyp_rules(config_path)


if __name__ == "__main__":
    unittest.main()
