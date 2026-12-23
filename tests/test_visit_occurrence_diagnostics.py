"""Synthetic tests for aggregate VISIT_OCCURRENCE quality diagnostics."""

import logging
import unittest

import pandas as pd

from reporting.visit_occurrence_report import (
    log_visit_occurrence_quality_diagnostics,
    summarize_visit_occurrence_quality,
)


class VisitOccurrenceDiagnosticsTests(unittest.TestCase):
    @staticmethod
    def _quality_records() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "record_type": "fall",
                    "record_status": "included",
                    "quality_issues": "",
                    "aufndat": "2024-01-01",
                    "entldat": "2024-01-02",
                    "falltyp": "2",
                    "fallid": "synthetic-fall-1",
                    "persnr": "synthetic-person-1",
                    "care_site_state": "first_valid_station",
                },
                {
                    "record_type": "fall",
                    "record_status": "excluded",
                    "quality_issues": "falltyp is not 2 (completed case required)",
                    "aufndat": "2024-01-01",
                    "entldat": "2024-01-02",
                    "falltyp": "1",
                    "fallid": "synthetic-fall-2",
                    "persnr": "synthetic-person-2",
                    "care_site_state": "no_station_on_attendances",
                },
                {
                    "record_type": "fall",
                    "record_status": "invalid",
                    "quality_issues": "missing visit start datetime",
                    "aufndat": None,
                    "entldat": "",
                    "falltyp": "2",
                    "fallid": "synthetic-fall-3",
                    "persnr": "synthetic-person-3",
                    "care_site_state": "negative_station_placeholder",
                },
                {
                    "record_type": "fall",
                    "record_status": "pending_classification",
                    "quality_issues": "no matching fall_status rows",
                    "aufndat": "2024-01-03",
                    "entldat": "2024-01-04",
                    "falltyp": "2",
                    "fallid": "synthetic-fall-4",
                    "persnr": "synthetic-person-4",
                    "care_site_state": "station_absent_in_target",
                },
                {
                    "record_type": "fall",
                    "record_status": "pending_review",
                    "quality_issues": (
                        "missing visit end datetime; no matching fall_status rows"
                    ),
                    "aufndat": "2024-01-05",
                    "entldat": None,
                    "falltyp": "2",
                    "fallid": "synthetic-fall-5",
                    "persnr": "synthetic-person-5",
                    "care_site_state": "case_units_not_extracted",
                },
                {
                    "record_type": "fall_status",
                    "record_status": "invalid",
                    "quality_issues": "fallstatusid must be an integer",
                    "aufndat": pd.NA,
                    "entldat": pd.NA,
                    "falltyp": pd.NA,
                    "fallid": "synthetic-fall-6",
                    "persnr": pd.NA,
                    "care_site_state": pd.NA,
                },
            ]
        )

    def test_summarizes_metrics_and_groups_without_inflating_visit_counts(self) -> None:
        metrics, groups = summarize_visit_occurrence_quality(self._quality_records())

        self.assertEqual(
            metrics,
            {
                "source_fall_records": 5,
                "included_visits": 1,
                "excluded_visits": 1,
                "invalid_visits": 1,
                "pending_review_visits": 1,
                "pending_classification": 1,
                "missing_start_dates": 1,
                "missing_end_dates": 2,
                "unsupported_falltyp_values": 1,
                "missing_classification_statuses": 2,
                "missing_person_identifiers": 0,
                "invalid_person_identifiers": 0,
                "care_site_from_first_station": 1,
                "care_site_negative_station_placeholder_cases": 1,
                "care_site_station_absent_in_target_cases": 1,
                "care_site_case_units_unresolved": 1,
            },
        )
        pending_group = groups.loc[
            (groups["record_type"] == "fall")
            & (groups["record_status"] == "pending_classification")
        ].iloc[0]
        self.assertEqual(pending_group["quality_issues"], "no matching fall_status rows")
        self.assertEqual(pending_group["record_count"], 1)
        review_group = groups.loc[
            (groups["record_type"] == "fall")
            & (groups["record_status"] == "pending_review")
        ].iloc[0]
        self.assertEqual(
            review_group["quality_issues"],
            "missing visit end datetime; no matching fall_status rows",
        )
        self.assertEqual(review_group["record_count"], 1)

    def test_logger_emits_aggregate_values_without_identifiers_or_source_values(self) -> None:
        logger = logging.getLogger("test.visit_occurrence_diagnostics")

        with self.assertLogs(logger, level="INFO") as captured:
            log_visit_occurrence_quality_diagnostics(
                self._quality_records(),
                logger,
            )

        output = "\n".join(captured.output)
        self.assertIn("included_visits=1", output)
        self.assertIn("care_site_from_first_station=1", output)
        self.assertIn("no matching fall_status rows", output)
        self.assertNotIn("synthetic-fall-", output)
        self.assertNotIn("synthetic-person-", output)
        self.assertNotIn("2024-01-", output)

    def test_person_reference_issues_are_counted_in_aggregate(self) -> None:
        records = self._quality_records()
        records.loc[0, "quality_issues"] = "missing person identifier"
        records.loc[1, "quality_issues"] = "persnr must be an integer"
        records.loc[2, "quality_issues"] = (
            "person_id is outside the signed 32-bit integer range"
        )

        metrics, _ = summarize_visit_occurrence_quality(records)

        self.assertEqual(metrics["missing_person_identifiers"], 1)
        self.assertEqual(metrics["invalid_person_identifiers"], 2)

    def test_visits_add_mapping_coverage_counts(self) -> None:
        visits = pd.DataFrame(
            {
                "visit_concept_id": [1, 2, None],
                "visit_type_concept_id": [1, 2, None],
            }
        )

        metrics, _ = summarize_visit_occurrence_quality(
            self._quality_records(), visits=visits
        )

        self.assertEqual(metrics["visits_with_visit_concept"], 2)
        self.assertEqual(metrics["visits_without_visit_concept"], 1)
        self.assertEqual(metrics["visits_with_type_concept"], 2)

    def test_visits_frame_without_concept_column_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "visit_concept_id"):
            summarize_visit_occurrence_quality(
                self._quality_records(), visits=pd.DataFrame({"visit_occurrence_id": [1]})
            )

    def test_mapping_status_line_is_aggregate_and_pii_free(self) -> None:
        logger = logging.getLogger("test.visit_occurrence_mapping_status")

        with self.assertLogs(logger, level="INFO") as captured:
            log_visit_occurrence_quality_diagnostics(
                self._quality_records(),
                logger,
                visits=pd.DataFrame(
                    {"visit_concept_id": [1], "visit_type_concept_id": [1]}
                ),
                mapping_status={
                    "mapping_mode": "approved",
                    "concepts_from": "local_mapping_registry",
                    "approved_by": "synthetic-reviewer",
                    "care_site_rule": "CS-D9",
                },
            )

        output = "\n".join(captured.output)
        self.assertIn(
            "VISIT_OCCURRENCE DQ mapping mapping_mode=approved "
            "concepts_from=local_mapping_registry approved_by=synthetic-reviewer "
            "care_site_rule=CS-D9",
            output,
        )
        self.assertIn("visits_with_visit_concept=1", output)
        self.assertNotIn("synthetic-fall-", output)
        self.assertNotIn("synthetic-person-", output)

    def test_non_scalar_mapping_status_is_refused(self) -> None:
        logger = logging.getLogger("test.visit_occurrence_mapping_status_guard")

        with self.assertRaisesRegex(ValueError, "must stay aggregate scalar"):
            log_visit_occurrence_quality_diagnostics(
                self._quality_records(),
                logger,
                mapping_status={"visits": [{"fallid": "nope"}]},
            )

    def test_empty_quality_records_produce_zero_metrics_and_no_groups(self) -> None:
        empty = pd.DataFrame(
            columns=(
                "record_type",
                "record_status",
                "quality_issues",
                "care_site_state",
                "aufndat",
                "entldat",
                "falltyp",
            )
        )

        metrics, groups = summarize_visit_occurrence_quality(empty)

        self.assertTrue(all(count == 0 for count in metrics.values()))
        self.assertTrue(groups.empty)


if __name__ == "__main__":
    unittest.main()
