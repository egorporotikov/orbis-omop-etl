"""Synthetic-only tests for the experimental VISIT_DETAIL pipeline."""

from datetime import datetime
import logging
import unittest

import pandas as pd
from sqlalchemy import Column, DateTime, Integer, MetaData, Table, create_engine, insert

from reporting.visit_detail_report import (
    log_visit_detail_quality_diagnostics,
    summarize_visit_detail_quality,
)
from run_visit_detail_postgres_etl import (
    _attach_transformed_parents,
    run_visit_detail_postgres_etl,
)
from transform.visit_detail_transform import (
    OMOP_VISIT_DETAIL_COLUMNS,
    transform_visit_detail_candidates,
)
from synthetic_visit_rules import approved_visit_rules
from validation.visit_detail_validation import validate_visit_detail_candidates


def _source_record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "fallid": 1001,
        "persnr": 501,
        "falltyp": 2,
        "fallaufenthaltid": 9001,
        "movementtype": 157114,
        "staytypeid": 11,
        "beginn": datetime(2020, 1, 2, 9, 0),
        "ende": datetime(2020, 1, 3, 10, 0),
        "visit_occurrence_id": 1001,
        "parent_status": "valid",
        "parent_person_id": 501,
        "parent_visit_start_datetime": datetime(2020, 1, 1, 8, 0),
        "parent_visit_end_datetime": datetime(2020, 1, 5, 12, 0),
        "oebeneid_station": 7001,
        "oebeneid_department": 6001,
    }
    record.update(overrides)
    return record


class VisitDetailPipelineTests(unittest.TestCase):
    def test_valid_candidate_stays_pending_without_approved_concepts(self) -> None:
        candidates = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()])
        )

        load_ready, pending, quality = validate_visit_detail_candidates(candidates)

        self.assertTrue(load_ready.empty)
        self.assertEqual(len(OMOP_VISIT_DETAIL_COLUMNS), 19)
        self.assertEqual(list(pending.columns), list(OMOP_VISIT_DETAIL_COLUMNS))
        self.assertEqual(len(pending), 1)
        self.assertTrue(pd.isna(pending.iloc[0]["visit_detail_concept_id"]))
        self.assertTrue(pd.isna(pending.iloc[0]["visit_detail_type_concept_id"]))
        self.assertEqual(
            pending.iloc[0]["visit_detail_start_datetime"],
            datetime(2020, 1, 2, 9, 0),
        )
        self.assertEqual(quality.iloc[0]["record_status"], "pending_validation")
        self.assertIn("concept mappings are not approved", quality.iloc[0]["quality_issues"])

    def test_care_site_rule_defaults_to_the_decided_station_then_department(self) -> None:
        # Decision CS-D2 (2026-12-21): a default run references the station, else the department.
        default = transform_visit_detail_candidates(pd.DataFrame([_source_record()]))
        explicit = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()]),
            care_site_rule="station_then_department",
        )
        off = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()]),
            care_site_rule="none",
        )

        self.assertEqual(default.iloc[0]["care_site_id"], 7001)
        self.assertEqual(default.iloc[0]["_care_site_unit"], "station")
        self.assertEqual(
            list(default.iloc[0]),
            list(explicit.iloc[0]),
        )
        self.assertTrue(pd.isna(off.iloc[0]["care_site_id"]))
        self.assertEqual(off.iloc[0]["_care_site_unit"], "rule_off")

    def test_care_site_rule_prefers_station_then_department(self) -> None:
        station = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()]),
            care_site_rule="station_then_department",
        )
        department_only = transform_visit_detail_candidates(
            pd.DataFrame([_source_record(oebeneid_station=None)]),
            care_site_rule="station_then_department",
        )
        department = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()]),
            care_site_rule="department",
        )

        self.assertEqual(station.iloc[0]["care_site_id"], 7001)
        self.assertEqual(station.iloc[0]["_care_site_unit"], "station")
        self.assertEqual(department_only.iloc[0]["care_site_id"], 6001)
        self.assertEqual(department_only.iloc[0]["_care_site_unit"], "department")
        self.assertEqual(department.iloc[0]["care_site_id"], 6001)

    def test_unresolvable_care_site_units_stay_null(self) -> None:
        absent = transform_visit_detail_candidates(
            pd.DataFrame([_source_record(oebeneid_station=None, oebeneid_department=None)]),
            care_site_rule="station_then_department",
        )
        negative = transform_visit_detail_candidates(
            pd.DataFrame([_source_record(oebeneid_station=-400)]),
            care_site_rule="station",
        )

        self.assertTrue(pd.isna(absent.iloc[0]["care_site_id"]))
        self.assertEqual(absent.iloc[0]["_care_site_unit"], "unit_absent")
        self.assertTrue(pd.isna(negative.iloc[0]["care_site_id"]))
        self.assertEqual(
            negative.iloc[0]["_care_site_unit"], "negative_unit_placeholder"
        )

    def test_unknown_care_site_rule_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown care_site rule"):
            transform_visit_detail_candidates(
                pd.DataFrame([_source_record()]),
                care_site_rule="ward",
            )

    def test_care_site_unit_reaches_quality_metrics(self) -> None:
        candidates = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()]),
            care_site_rule="station",
        )
        _, _, quality = validate_visit_detail_candidates(candidates)
        metrics, _ = summarize_visit_detail_quality(quality)

        self.assertEqual(quality.iloc[0]["care_site_unit"], "station")
        self.assertEqual(metrics["care_site_from_station"], 1)
        self.assertEqual(metrics["care_site_rule_off"], 0)

    def test_invalid_parent_and_interval_records_are_rejected(self) -> None:
        records = [
            _source_record(
                visit_occurrence_id=None,
                parent_status="missing",
                parent_person_id=None,
                parent_visit_start_datetime=None,
                parent_visit_end_datetime=None,
            ),
            _source_record(fallaufenthaltid=9002, parent_person_id=999),
            _source_record(fallaufenthaltid=9003, ende=datetime(2020, 1, 1, 8, 0)),
            _source_record(
                fallaufenthaltid=9004,
                ende=datetime(2100, 1, 1, 0, 0),
                parent_visit_end_datetime=datetime(2100, 1, 1, 0, 0),
            ),
            _source_record(
                fallaufenthaltid=9005,
                beginn=datetime(2019, 12, 31, 23, 0),
                ende=datetime(2020, 1, 2, 10, 0),
            ),
            _source_record(fallaufenthaltid=9006, ende=None),
            _source_record(
                fallaufenthaltid=9007,
                visit_occurrence_id=None,
                parent_status="invalid",
                parent_person_id=None,
                parent_visit_start_datetime=None,
                parent_visit_end_datetime=None,
            ),
        ]
        candidates = transform_visit_detail_candidates(pd.DataFrame(records))

        load_ready, pending, quality = validate_visit_detail_candidates(candidates)

        self.assertTrue(load_ready.empty)
        self.assertTrue(pending.empty)
        self.assertEqual(quality["record_status"].tolist(), ["invalid"] * len(records))
        all_issues = " ".join(quality["quality_issues"].tolist())
        self.assertIn("missing parent VISIT_OCCURRENCE", all_issues)
        self.assertIn("invalid parent VISIT_OCCURRENCE", all_issues)
        self.assertIn("person_id does not match persnr", all_issues)
        self.assertIn("attendance ende is before beginn", all_issues)
        self.assertIn("sentinel datetime", all_issues)
        self.assertIn("outside parent VISIT_OCCURRENCE bounds", all_issues)
        self.assertIn("missing attendance ende", all_issues)
        missing_parent_issues = quality.iloc[0]["quality_issues"]
        self.assertNotIn(
            "parent VISIT_OCCURRENCE has no valid person_id",
            missing_parent_issues,
        )
        self.assertNotIn(
            "parent VISIT_OCCURRENCE dates are",
            missing_parent_issues,
        )
        metrics, _ = summarize_visit_detail_quality(quality)
        self.assertEqual(metrics["missing_parent_visits"], 1)
        self.assertEqual(metrics["invalid_parent_visits"], 1)
        self.assertEqual(metrics["person_mismatches"], 1)
        self.assertEqual(metrics["out_of_parent_intervals"], 1)

    def test_duplicate_detail_ids_are_rejected_for_all_rows(self) -> None:
        candidates = transform_visit_detail_candidates(
            pd.DataFrame(
                [
                    _source_record(fallaufenthaltid=9001),
                    _source_record(fallaufenthaltid=9001),
                ]
            )
        )

        load_ready, pending, quality = validate_visit_detail_candidates(candidates)

        self.assertTrue(load_ready.empty)
        self.assertTrue(pending.empty)
        self.assertEqual(quality["record_status"].tolist(), ["invalid", "invalid"])
        self.assertTrue(
            quality["quality_issues"]
            .str.contains("duplicate fallaufenthaltid", regex=False)
            .all()
        )

    def test_parent_match_uses_visit_identifier_normalization(self) -> None:
        falls = pd.DataFrame(
            [{"fallid": "001001", "persnr": "000501", "falltyp": 2}]
        )
        valid_visits = pd.DataFrame(
            [
                {
                    "visit_occurrence_id": 1001,
                    "person_id": 501,
                    "visit_start_datetime": datetime(2020, 1, 1, 8),
                    "visit_end_datetime": datetime(2020, 1, 5, 12),
                }
            ]
        )
        parent_quality = pd.DataFrame(
            [
                {
                    "record_type": "fall",
                    "fallid": "001001",
                    "record_status": "included",
                }
            ]
        )
        attendance = pd.DataFrame(
            [
                {
                    "fallid": "0001001",
                    "fallaufenthaltid": 9001,
                    "movementtype": 157114,
                    "staytypeid": 11,
                    "beginn": datetime(2020, 1, 2, 9),
                    "ende": datetime(2020, 1, 3, 10),
                }
            ]
        )

        source_records = _attach_transformed_parents(
            falls,
            valid_visits,
            parent_quality,
            attendance,
        )

        self.assertEqual(source_records.iloc[0]["parent_status"], "valid")
        self.assertEqual(source_records.iloc[0]["visit_occurrence_id"], 1001)
        self.assertEqual(source_records.iloc[0]["persnr"], "000501")

    def test_scope_and_parent_bound_uncertainty_are_reported(self) -> None:
        candidates = transform_visit_detail_candidates(
            pd.DataFrame(
                [
                    _source_record(falltyp=0),
                    _source_record(
                        fallaufenthaltid=9002,
                        parent_visit_end_datetime=None,
                    ),
                    _source_record(
                        fallaufenthaltid=9003,
                        parent_visit_end_datetime=datetime(2100, 1, 1, 0, 0)
                    ),
                    _source_record(
                        fallaufenthaltid=9004,
                        parent_status="pending",
                        visit_occurrence_id=None,
                        parent_person_id=None,
                        parent_visit_start_datetime=None,
                        parent_visit_end_datetime=None,
                    ),
                ]
            )
        )

        load_ready, pending, quality = validate_visit_detail_candidates(candidates)

        self.assertTrue(load_ready.empty)
        self.assertEqual(len(pending), 3)
        self.assertEqual(
            quality["record_status"].tolist(),
            [
                "excluded",
                "pending_validation",
                "pending_validation",
                "pending_validation",
            ],
        )
        self.assertIn(
            "dates are incomplete",
            quality.iloc[1]["quality_issues"],
        )
        self.assertIn("or sentinel", quality.iloc[2]["quality_issues"])
        self.assertIn("pending validation", quality.iloc[3]["quality_issues"])
        metrics, _ = summarize_visit_detail_quality(quality)
        self.assertEqual(metrics["incomplete_parent_bounds"], 2)
        self.assertEqual(metrics["pending_parent_visits"], 1)

    def test_sqlite_pipeline_filters_scope_and_rejects_missing_parent(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        fall = Table(
            "fall",
            metadata,
            Column("fallid", Integer, primary_key=True),
            Column("persnr", Integer),
            Column("aufndat", DateTime),
            Column("entldat", DateTime),
            Column("falltyp", Integer),
        )
        fall_status = Table(
            "fall_status",
            metadata,
            Column("fallid", Integer),
            Column("fallstatus", Integer),
        )
        attendance = Table(
            "fall_aufenthalt",
            metadata,
            Column("fallaufenthaltid", Integer, primary_key=True),
            Column("fallid", Integer),
            Column("movementtype", Integer),
            Column("staytypeid", Integer),
            Column("beginn", DateTime),
            Column("ende", DateTime),
            Column("oebeneid_station", Integer),
            Column("oebeneid_department", Integer),
        )
        metadata.create_all(engine)

        with engine.begin() as connection:
            connection.execute(
                insert(fall),
                [
                    {
                        "fallid": 1001,
                        "persnr": 501,
                        "aufndat": datetime(2020, 1, 1, 8),
                        "entldat": datetime(2020, 1, 5, 12),
                        "falltyp": 2,
                    },
                    {
                        "fallid": 1002,
                        "persnr": 502,
                        "aufndat": datetime(2020, 1, 1, 8),
                        "entldat": datetime(2020, 1, 5, 12),
                        "falltyp": 1,
                    },
                    {
                        "fallid": 1003,
                        "persnr": 503,
                        "aufndat": datetime(2020, 1, 1, 8),
                        "entldat": datetime(2020, 1, 5, 12),
                        "falltyp": 2,
                    },
                ],
            )
            connection.execute(
                insert(fall_status),
                [{"fallid": 1001, "fallstatus": 11}],
            )
            connection.execute(
                insert(attendance),
                [
                    {
                        "fallaufenthaltid": 9001,
                        "fallid": 1001,
                        "movementtype": 157114,
                        "staytypeid": 11,
                        "beginn": datetime(2020, 1, 2, 9),
                        "ende": datetime(2020, 1, 3, 10),
                    },
                    {
                        "fallaufenthaltid": 9002,
                        "fallid": 1001,
                        "movementtype": 12516,
                        "staytypeid": 11,
                        "beginn": datetime(2020, 1, 1, 8),
                        "ende": datetime(2020, 1, 1, 9),
                    },
                    {
                        "fallaufenthaltid": 9003,
                        "fallid": 1001,
                        "movementtype": 157114,
                        "staytypeid": 10,
                        "beginn": datetime(2020, 1, 2, 9),
                        "ende": datetime(2020, 1, 3, 10),
                    },
                    {
                        "fallaufenthaltid": 9004,
                        "fallid": 1002,
                        "movementtype": 157114,
                        "staytypeid": 11,
                        "beginn": datetime(2020, 1, 2, 9),
                        "ende": datetime(2020, 1, 3, 10),
                    },
                    {
                        "fallaufenthaltid": 9005,
                        "fallid": 1003,
                        "movementtype": 157114,
                        "staytypeid": 11,
                        "beginn": datetime(2020, 1, 2, 9),
                        "ende": datetime(2020, 1, 3, 10),
                    },
                ],
            )
        try:
            load_ready, pending, quality = run_visit_detail_postgres_etl(
                engine,
                source_schema="main",
                target_schema="main",
                row_limit=None,
                visit_rules=approved_visit_rules(),
            )
        finally:
            engine.dispose()

        self.assertTrue(load_ready.empty)
        self.assertEqual(len(pending), 2)
        self.assertEqual(
            quality["record_status"].tolist(),
            ["pending_validation", "pending_validation"],
        )
        self.assertIn(
            "parent VISIT_OCCURRENCE is pending validation",
            quality.iloc[1]["quality_issues"],
        )
        self.assertIn(
            "concept mappings are not approved",
            quality.iloc[1]["quality_issues"],
        )

    def test_quality_report_contains_aggregate_counts_only(self) -> None:
        candidates = transform_visit_detail_candidates(
            pd.DataFrame([_source_record()])
        )
        _, _, quality = validate_visit_detail_candidates(candidates)

        metrics, groups = summarize_visit_detail_quality(quality)
        self.assertEqual(metrics["source_records"], 1)
        self.assertEqual(metrics["pending_validation"], 1)
        self.assertEqual(metrics["unapproved_concept_mappings"], 1)
        self.assertNotIn("fallid", groups.columns)
        self.assertNotIn("persnr", groups.columns)

        logger = logging.getLogger("test.visit_detail_quality")
        with self.assertLogs(logger, level="INFO") as captured:
            log_visit_detail_quality_diagnostics(quality, logger)
        self.assertNotIn("501", "\n".join(captured.output))


if __name__ == "__main__":
    unittest.main()
