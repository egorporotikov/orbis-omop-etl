"""Synthetic tests for the CS-D9 case-level CARE_SITE rule of VISIT_OCCURRENCE.

The rule under test is the reviewer decision of 2026-12-21 recorded as CS-D9: the first valid station
of the hospital case fills ``dev_omop.visit_occurrence.care_site_id``. These tests never open a real
database or read ``.env``; they use the shipped configuration plus in-memory SQLite fixtures.
"""

from datetime import datetime
import json
from pathlib import Path
import unittest

import pandas as pd
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, create_engine

from shared.care_site_mapping import (
    DEFAULT_CARE_SITE_MAPPING_PATH,
    VisitOccurrenceUnitRule,
    build_visit_occurrence_unit_rule,
    build_care_site_level_rules,
    describe_care_site_mapping_blockers,
    load_care_site_mapping_config,
)
from shared.visit_care_site_resolution import (
    CARE_SITE_RULE_MISSING_REASON,
    resolve_visit_occurrence_care_site_units,
)
from shared.vocabulary.care_site_contract import normalize_care_site_mapping_config
from transform.visit_occurrence_care_site import (
    CARE_SITE_STATE_ABSENT_IN_TARGET,
    CARE_SITE_STATE_ASSIGNED,
    CARE_SITE_STATE_NEGATIVE_PLACEHOLDER,
    CARE_SITE_STATE_NO_ATTENDANCES,
    CARE_SITE_STATE_NO_STATION,
    CARE_SITE_STATE_OUT_OF_RANGE,
    CARE_SITE_STATE_TARGET_UNVERIFIED,
    assign_case_care_site_units,
    summarize_care_site_states,
)
from transform.visit_occurrence_transform import (
    CARE_SITE_STATE_NOT_RESOLVED,
    OMOP_VISIT_OCCURRENCE_COLUMNS,
    transform_visit_occurrence,
)
from validation.visit_occurrence_validation import (
    QUALITY_RECORD_COLUMNS,
    validate_visit_occurrence,
)
from synthetic_visit_rules import approved_visit_rules


REVIEWER = "Egor Porotikov"
REVIEWED_AT = "2026-12-21"
RULE_ID = "CS-D9"


def _shipped_config() -> dict[str, object]:
    return json.loads(Path(DEFAULT_CARE_SITE_MAPPING_PATH).read_text(encoding="utf-8"))


def _rule(**overrides) -> VisitOccurrenceUnitRule:
    values = {
        "rule_id": RULE_ID,
        "target_table": "dev_omop.visit_occurrence",
        "target_column": "care_site_id",
        "case_table": "ORBIS.fall",
        "attendance_table": "ORBIS.fall_aufenthalt",
        "case_key": "fallid",
        "attendance_case_key": "fallid",
        "attendance_unique_key": "fallaufenthaltid",
        "unit_column": "oebeneid_station",
        "primary_ordering_column": "beginn",
        "tie_break_column": "fallaufenthaltid",
        "require_signed_32_bit_integer": True,
        "require_positive_unit_id": True,
        "reference_table": "dev_omop.care_site",
        "reference_column": "care_site_id",
        "no_valid_unit_action": "null",
        "decision_scope": "dev_omop.visit_occurrence.care_site_id only",
        "scope_limitation": "changes no concept mapping",
    }
    values.update(overrides)
    return VisitOccurrenceUnitRule(**values)


def _attendances(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=["fallid", "fallaufenthaltid", "oebeneid_station", "beginn"],
    )


class ShippedVisitOccurrenceUnitRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = load_care_site_mapping_config()
        cls.rule = build_visit_occurrence_unit_rule(cls.config)

    def test_the_shipped_rule_is_the_first_valid_station_of_the_case(self) -> None:
        self.assertIsNotNone(self.rule)
        self.assertEqual(self.rule.rule_id, RULE_ID)
        self.assertEqual(self.rule.target_table, "dev_omop.visit_occurrence")
        self.assertEqual(self.rule.target_column, "care_site_id")
        self.assertEqual(self.rule.case_table, "ORBIS.fall")
        self.assertEqual(self.rule.attendance_table, "ORBIS.fall_aufenthalt")
        self.assertEqual(self.rule.case_key, "fallid")
        self.assertEqual(self.rule.attendance_case_key, "fallid")
        self.assertEqual(self.rule.attendance_unique_key, "fallaufenthaltid")
        self.assertEqual(self.rule.unit_column, "oebeneid_station")
        self.assertEqual(self.rule.ordering_columns, ("beginn", "fallaufenthaltid"))
        self.assertTrue(self.rule.require_positive_unit_id)
        self.assertEqual(self.rule.reference_table, "dev_omop.care_site")
        self.assertEqual(self.rule.no_valid_unit_action, "null")

    def test_the_decision_is_recorded_with_the_reviewer_and_stays_scope_bound(self) -> None:
        block = self.config["visit_occurrence_unit_rule"]
        self.assertEqual(block["reviewed_by"], REVIEWER)
        self.assertEqual(block["reviewed_at"], REVIEWED_AT)
        self.assertEqual(block["decided_on"], REVIEWED_AT)
        self.assertEqual(
            block["record_kind"], "electronic_record_of_reviewer_decision"
        )
        self.assertIs(block["changes_approval_status"], False)
        self.assertIs(block["clinical_meaning"], False)
        self.assertIn("visit_detail", block["scope_limitation"])
        self.assertIn("visit_concept_id", block["scope_limitation"])
        self.assertIn("20 codes of catalog 44133 stay unapproved", block["scope_limitation"])

    def test_the_rule_changes_neither_the_concepts_nor_the_visit_detail_rule(self) -> None:
        # CS-D9 is only about which orga unit fills one column; concepts and VISIT_DETAIL stay put.
        blockers = describe_care_site_mapping_blockers(self.config)
        self.assertEqual(blockers["configured_mappings"], 0)
        self.assertEqual(blockers["orgatype_concept_mappings_approved"], 0)
        self.assertFalse(blockers["terminology_activatable"])
        self.assertEqual(blockers["level_rule_decision"], "CS-D2:station_then_department")
        self.assertEqual(
            build_care_site_level_rules(self.config).default_rule, "station_then_department"
        )
        self.assertEqual(
            blockers["visit_occurrence_unit_rule"],
            {
                "id": RULE_ID,
                "target": "dev_omop.visit_occurrence.care_site_id",
                "unit_column": "oebeneid_station",
                "ordering": ["beginn", "fallaufenthaltid"],
                "no_valid_unit_action": "null",
                "changes_approval_status": False,
            },
        )


class VisitOccurrenceUnitRuleContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = _shipped_config()

    def _normalize(self) -> dict[str, object]:
        return normalize_care_site_mapping_config(self.raw)

    def test_a_fall_back_to_the_department_level_is_refused(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["unit_column"] = "oebeneid_department"
        with self.assertRaisesRegex(ValueError, "only use the station column"):
            self._normalize()

    def test_the_positivity_guard_cannot_be_switched_off(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["require_positive_unit_id"] = False
        with self.assertRaisesRegex(ValueError, "must stay true"):
            self._normalize()

    def test_identity_verification_cannot_be_dropped(self) -> None:
        del self.raw["visit_occurrence_unit_rule"]["require_target_reference"]
        with self.assertRaisesRegex(ValueError, "require_target_reference"):
            self._normalize()

    def test_inventing_a_reference_is_not_configurable(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["no_valid_unit_action"] = "0"
        with self.assertRaisesRegex(ValueError, "keep care_site_id null"):
            self._normalize()

    def test_no_text_column_may_decide_the_first_station(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["ordering"][0]["column"] = "staytypeid"
        with self.assertRaisesRegex(ValueError, "only order by"):
            self._normalize()

    def test_an_attendance_without_start_must_sort_last(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["ordering"][0]["nulls"] = "first"
        with self.assertRaisesRegex(ValueError, "never first"):
            self._normalize()

    def test_the_stable_tie_break_is_the_attendance_primary_key(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["ordering"][1]["column"] = "staynr"
        with self.assertRaisesRegex(ValueError, "fallaufenthaltid"):
            self._normalize()

    def test_the_rule_may_not_carry_a_concept(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["visit_concept_id"] = 9201
        with self.assertRaisesRegex(ValueError, "never a concept"):
            self._normalize()

    def test_a_reviewer_needs_a_date(self) -> None:
        del self.raw["visit_occurrence_unit_rule"]["reviewed_at"]
        with self.assertRaisesRegex(ValueError, "reviewed_by and reviewed_at together"):
            self._normalize()

    def test_the_scope_must_keep_visit_detail_out_of_it(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["scope_limitation"] = "everything about visits"
        with self.assertRaisesRegex(ValueError, "visit_detail"):
            self._normalize()

    def test_the_rule_may_not_claim_an_approval_change(self) -> None:
        self.raw["visit_occurrence_unit_rule"]["changes_approval_status"] = True
        with self.assertRaisesRegex(ValueError, "changes no approval status"):
            self._normalize()

    def test_a_configuration_without_the_rule_stays_loadable(self) -> None:
        del self.raw["visit_occurrence_unit_rule"]
        normalized = self._normalize()
        self.assertIsNone(normalized["visit_occurrence_unit_rule"])
        self.assertIsNone(build_visit_occurrence_unit_rule(normalized))


class VisitOccurrenceUnitRuleModelTests(unittest.TestCase):
    def test_a_hand_built_rule_cannot_be_looser_than_the_contract(self) -> None:
        with self.assertRaisesRegex(ValueError, "only use the station column"):
            _rule(unit_column="oebeneid_department")
        with self.assertRaisesRegex(ValueError, "reject negative ids"):
            _rule(require_positive_unit_id=False)
        with self.assertRaisesRegex(ValueError, "verify the unit"):
            _rule(reference_table="")
        with self.assertRaisesRegex(ValueError, "keep care_site_id null"):
            _rule(no_valid_unit_action="0")
        with self.assertRaisesRegex(ValueError, "dev_omop.visit_occurrence"):
            _rule(target_table="dev_omop.visit_detail")


class CaseUnitSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rule = build_visit_occurrence_unit_rule(load_care_site_mapping_config())

    def _assign(self, rows, known, case_ids=None):
        return assign_case_care_site_units(
            _attendances(rows), rule=self.rule, known_care_site_ids=known, case_ids=case_ids
        )

    def test_the_earliest_valid_station_wins_even_when_later_rows_are_valid(self) -> None:
        frame = self._assign(
            [
                dict(fallid=1, fallaufenthaltid=11, oebeneid_station=7, beginn="02.01.2020"),
                dict(fallid=1, fallaufenthaltid=10, oebeneid_station=9, beginn="01.01.2020"),
                dict(fallid=1, fallaufenthaltid=12, oebeneid_station=5, beginn="03.01.2020"),
            ],
            frozenset({5, 7, 9}),
        )
        self.assertEqual(frame["care_site_id"].tolist(), [9])
        self.assertEqual(frame["care_site_state"].tolist(), [CARE_SITE_STATE_ASSIGNED])

    def test_negative_placeholder_stations_are_skipped_not_used(self) -> None:
        frame = self._assign(
            [
                dict(fallid=1, fallaufenthaltid=10, oebeneid_station=-7, beginn="01.01.2020"),
                dict(fallid=1, fallaufenthaltid=11, oebeneid_station=9, beginn="02.01.2020"),
            ],
            frozenset({9}),
        )
        self.assertEqual(frame["care_site_id"].tolist(), [9])
        self.assertEqual(int(frame["skipped_negative_station_count"].iloc[0]), 1)

    def test_a_station_absent_from_the_target_is_skipped_not_invented(self) -> None:
        frame = self._assign(
            [
                dict(fallid=1, fallaufenthaltid=10, oebeneid_station=404, beginn="01.01.2020"),
                dict(fallid=1, fallaufenthaltid=11, oebeneid_station=9, beginn="02.01.2020"),
            ],
            frozenset({9}),
        )
        self.assertEqual(frame["care_site_id"].tolist(), [9])
        self.assertEqual(int(frame["skipped_absent_station_count"].iloc[0]), 1)

    def test_the_attendance_key_breaks_an_equal_start_deterministically(self) -> None:
        rows = [
            dict(fallid=1, fallaufenthaltid=21, oebeneid_station=100, beginn="05.05.2021 08:00"),
            dict(fallid=1, fallaufenthaltid=20, oebeneid_station=200, beginn="05.05.2021 08:00"),
        ]
        first = self._assign(rows, frozenset({100, 200}))
        second = self._assign(list(reversed(rows)), frozenset({100, 200}))
        self.assertEqual(first["care_site_id"].tolist(), [200])
        self.assertEqual(second["care_site_id"].tolist(), [200])

    def test_an_attendance_without_a_start_is_examined_last(self) -> None:
        frame = self._assign(
            [
                dict(fallid=1, fallaufenthaltid=10, oebeneid_station=9, beginn=None),
                dict(fallid=1, fallaufenthaltid=11, oebeneid_station=7, beginn="31.12.2022"),
            ],
            frozenset({7, 9}),
        )
        self.assertEqual(frame["care_site_id"].tolist(), [7])

    def test_a_case_without_any_station_stays_null(self) -> None:
        frame = self._assign(
            [dict(fallid=1, fallaufenthaltid=10, oebeneid_station=None, beginn="01.01.2020")],
            frozenset({9}),
        )
        self.assertTrue(frame["care_site_id"].isna().all())
        self.assertEqual(frame["care_site_state"].tolist(), [CARE_SITE_STATE_NO_STATION])

    def test_a_case_with_only_negative_stations_reports_the_placeholder_state(self) -> None:
        frame = self._assign(
            [dict(fallid=1, fallaufenthaltid=10, oebeneid_station=-3, beginn="01.01.2020")],
            frozenset({9}),
        )
        self.assertTrue(frame["care_site_id"].isna().all())
        self.assertEqual(
            frame["care_site_state"].tolist(), [CARE_SITE_STATE_NEGATIVE_PLACEHOLDER]
        )

    def test_a_case_with_only_absent_stations_reports_the_identity_state(self) -> None:
        frame = self._assign(
            [dict(fallid=1, fallaufenthaltid=10, oebeneid_station=404, beginn="01.01.2020")],
            frozenset({9}),
        )
        self.assertEqual(frame["care_site_state"].tolist(), [CARE_SITE_STATE_ABSENT_IN_TARGET])

    def test_a_station_outside_the_omop_integer_range_is_unusable(self) -> None:
        frame = self._assign(
            [
                dict(
                    fallid=1,
                    fallaufenthaltid=10,
                    oebeneid_station=2**40,
                    beginn="01.01.2020",
                )
            ],
            frozenset({9}),
        )
        self.assertEqual(frame["care_site_state"].tolist(), [CARE_SITE_STATE_OUT_OF_RANGE])

    def test_a_case_without_attendance_rows_stays_null(self) -> None:
        frame = self._assign([], frozenset({9}), case_ids=[42])
        self.assertEqual(frame["fallid"].tolist(), [42])
        self.assertEqual(frame["care_site_state"].tolist(), [CARE_SITE_STATE_NO_ATTENDANCES])

    def test_nothing_is_assigned_without_a_verified_target_lookup(self) -> None:
        frame = self._assign(
            [dict(fallid=1, fallaufenthaltid=10, oebeneid_station=9, beginn="01.01.2020")],
            None,
        )
        self.assertTrue(frame["care_site_id"].isna().all())
        self.assertEqual(
            frame["care_site_state"].tolist(), [CARE_SITE_STATE_TARGET_UNVERIFIED]
        )

    def test_the_summary_is_aggregate_only(self) -> None:
        frame = self._assign(
            [
                dict(fallid=1, fallaufenthaltid=10, oebeneid_station=9, beginn="01.01.2020"),
                dict(fallid=2, fallaufenthaltid=20, oebeneid_station=-1, beginn="01.01.2020"),
            ],
            frozenset({9}),
        )
        self.assertEqual(
            summarize_care_site_states(frame),
            {CARE_SITE_STATE_ASSIGNED: 1, CARE_SITE_STATE_NEGATIVE_PLACEHOLDER: 1},
        )


class TransformCareSiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.falls = pd.DataFrame(
            [
                {
                    "fallid": 1,
                    "persnr": 501,
                    "aufndat": "01.01.2024 08:00",
                    "entldat": "02.01.2024 09:00",
                    "falltyp": 2,
                },
                {
                    "fallid": 2,
                    "persnr": 502,
                    "aufndat": "03.01.2024 08:00",
                    "entldat": "04.01.2024 09:00",
                    "falltyp": 2,
                },
            ]
        )
        self.statuses = pd.DataFrame(
            [
                {"fallid": 1, "fallstatusid": 11},
                {"fallid": 2, "fallstatusid": 11},
            ]
        )
        self.assignments = pd.DataFrame(
            [
                {
                    "fallid": 1,
                    "care_site_id": 4321,
                    "care_site_state": CARE_SITE_STATE_ASSIGNED,
                    "attendance_count": 3,
                    "station_candidate_count": 2,
                    "skipped_negative_station_count": 1,
                    "skipped_absent_station_count": 0,
                    "skipped_out_of_range_station_count": 0,
                    "missing_start_count": 0,
                },
                {
                    "fallid": 2,
                    "care_site_id": pd.NA,
                    "care_site_state": CARE_SITE_STATE_NEGATIVE_PLACEHOLDER,
                    "attendance_count": 1,
                    "station_candidate_count": 1,
                    "skipped_negative_station_count": 1,
                    "skipped_absent_station_count": 0,
                    "skipped_out_of_range_station_count": 0,
                    "missing_start_count": 0,
                },
            ]
        )

    def test_the_case_station_lands_on_the_visit_and_the_other_stays_null(self) -> None:
        candidates, _statuses = transform_visit_occurrence(
            self.falls,
            self.statuses,
            rules=approved_visit_rules(),
            care_site_assignments=self.assignments,
        )
        self.assertEqual(candidates["care_site_id"].tolist(), [4321, pd.NA])
        self.assertEqual(
            candidates["_care_site_state"].tolist(),
            [CARE_SITE_STATE_ASSIGNED, CARE_SITE_STATE_NEGATIVE_PLACEHOLDER],
        )

    def test_applying_the_case_station_does_not_touch_the_concepts(self) -> None:
        without, _ = transform_visit_occurrence(
            self.falls, self.statuses, rules=approved_visit_rules()
        )
        with_units, _ = transform_visit_occurrence(
            self.falls,
            self.statuses,
            rules=approved_visit_rules(),
            care_site_assignments=self.assignments,
        )
        concept_columns = [
            column
            for column in OMOP_VISIT_OCCURRENCE_COLUMNS
            if column != "care_site_id"
        ]
        pd.testing.assert_frame_equal(
            without[concept_columns].reset_index(drop=True),
            with_units[concept_columns].reset_index(drop=True),
        )

    def test_without_assignments_every_visit_keeps_the_unresolved_state(self) -> None:
        candidates, _statuses = transform_visit_occurrence(self.falls, self.statuses)
        self.assertTrue(candidates["care_site_id"].isna().all())
        self.assertEqual(
            candidates["_care_site_state"].tolist(),
            [CARE_SITE_STATE_NOT_RESOLVED, CARE_SITE_STATE_NOT_RESOLVED],
        )

    def test_the_state_reaches_the_aggregate_quality_records(self) -> None:
        candidates, statuses = transform_visit_occurrence(
            self.falls,
            self.statuses,
            rules=approved_visit_rules(),
            care_site_assignments=self.assignments,
        )
        _visits, quality = validate_visit_occurrence(
            candidates, statuses, rules=approved_visit_rules()
        )
        self.assertIn("care_site_state", QUALITY_RECORD_COLUMNS)
        fall_rows = quality.loc[quality["record_type"] == "fall"]
        self.assertEqual(
            fall_rows["care_site_state"].tolist(),
            [CARE_SITE_STATE_ASSIGNED, CARE_SITE_STATE_NEGATIVE_PLACEHOLDER],
        )

    def test_a_non_positive_care_site_reference_is_an_invalid_record(self) -> None:
        candidates, statuses = transform_visit_occurrence(
            self.falls,
            self.statuses,
            rules=approved_visit_rules(),
            care_site_assignments=self.assignments,
        )
        broken = candidates.copy()
        broken.loc[broken["_fallid_integer"] == 1, "care_site_id"] = -7
        _visits, quality = validate_visit_occurrence(
            broken, statuses, rules=approved_visit_rules()
        )
        first = quality.loc[quality["record_number"] == 1].iloc[0]
        self.assertEqual(first["record_status"], "invalid")
        self.assertIn("positive CARE_SITE reference", first["quality_issues"])


class CaseUnitResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        metadata = MetaData()
        self.fall_aufenthalt = Table(
            "fall_aufenthalt",
            metadata,
            Column("fallaufenthaltid", Integer, primary_key=True),
            Column("fallid", Integer, nullable=False),
            Column("beginn", DateTime),
            Column("oebeneid_station", Integer),
            schema="main",
        )
        self.care_site = Table(
            "care_site",
            metadata,
            Column("care_site_id", Integer, primary_key=True),
            Column("care_site_name", String),
            Column("place_of_service_concept_id", Integer),
            Column("location_id", Integer),
            Column("care_site_source_value", String),
            Column("place_of_service_source_value", String),
            schema="main",
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(
                self.care_site.insert(),
                [
                    {"care_site_id": 4300, "care_site_name": "Station A"},
                    {"care_site_id": 4400, "care_site_name": "Station B"},
                ],
            )
            connection.execute(
                self.fall_aufenthalt.insert(),
                [
                    {
                        "fallaufenthaltid": 10,
                        "fallid": 1,
                        "beginn": datetime(2024, 1, 1, 8),
                        "oebeneid_station": -7,
                    },
                    {
                        "fallaufenthaltid": 11,
                        "fallid": 1,
                        "beginn": datetime(2024, 1, 2, 8),
                        "oebeneid_station": 4400,
                    },
                    {
                        "fallaufenthaltid": 12,
                        "fallid": 1,
                        "beginn": datetime(2024, 1, 3, 8),
                        "oebeneid_station": 4300,
                    },
                    {
                        "fallaufenthaltid": 20,
                        "fallid": 2,
                        "beginn": datetime(2024, 2, 1, 8),
                        "oebeneid_station": 4040,
                    },
                ],
            )

    def _resolve(self, case_ids, **overrides):
        values = {
            "source_schema": "main",
            "target_schema": "main",
            "batch_size": 1,
        }
        values.update(overrides)
        return resolve_visit_occurrence_care_site_units(
            self.engine, case_ids=case_ids, **values
        )

    def test_the_resolution_reads_the_attendances_of_the_case(self) -> None:
        resolution = self._resolve([1, 2, 3])
        assignments = resolution["assignments"]
        self.assertEqual(assignments["fallid"].tolist(), [1, 2, 3])
        self.assertEqual(
            assignments["care_site_id"].tolist(), [4400, pd.NA, pd.NA]
        )
        self.assertEqual(resolution["attendance_row_count"], 4)
        self.assertEqual(resolution["verified_unit_count"], 2)
        self.assertEqual(
            resolution["state_summary"],
            {
                CARE_SITE_STATE_ASSIGNED: 1,
                CARE_SITE_STATE_ABSENT_IN_TARGET: 1,
                CARE_SITE_STATE_NO_ATTENDANCES: 1,
            },
        )

    def test_the_row_bound_fails_loud_instead_of_dropping_attendances(self) -> None:
        # a truncated attendance read could hide the first valid station of a case
        with self.assertRaisesRegex(ValueError, "row bound"):
            self._resolve([1], max_attendance_rows=2)

    def test_no_case_ids_resolves_an_empty_frame(self) -> None:
        resolution = self._resolve([])
        self.assertEqual(len(resolution["assignments"]), 0)
        self.assertEqual(resolution["state_summary"], {})

    def test_a_configuration_without_the_rule_is_reported_not_silently_null(self) -> None:
        config = _shipped_config()
        del config["visit_occurrence_unit_rule"]
        resolution = self._resolve([1], config=normalize_care_site_mapping_config(config))
        self.assertIsNone(resolution["assignments"])
        self.assertEqual(resolution["reason"], CARE_SITE_RULE_MISSING_REASON)


class CaseUnitExtractionGuardTests(unittest.TestCase):
    def test_only_verified_target_units_are_considered_valid(self) -> None:
        # the resolution must not treat an id as valid because it looks plausible
        rule = _rule()
        frame = assign_case_care_site_units(
            _attendances(
                [dict(fallid=1, fallaufenthaltid=1, oebeneid_station=1, beginn=None)]
            ),
            rule=rule,
            known_care_site_ids=frozenset(),
        )
        self.assertEqual(frame["care_site_state"].tolist(), [CARE_SITE_STATE_ABSENT_IN_TARGET])


if __name__ == "__main__":
    unittest.main()
