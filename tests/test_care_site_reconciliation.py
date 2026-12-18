"""Synthetic tests for CARE_SITE reconciliation without any database connection."""

import unittest

import pandas as pd
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, select

from extract.care_site_postgres_extract import (
    DEFAULT_CARE_SITE_LEVELS,
    extract_orbis_orga_units,
    extract_target_care_sites,
    resolve_care_site_levels,
)
from run_care_site_reconciliation import run_care_site_reconciliation
from validation.care_site_validation import (
    care_site_reconciliation_is_clean,
    summarize_care_site_reconciliation,
)


def _unit(oebeneid: int, name: str = "unit", kurz: str = "U", **kwargs: object) -> dict:
    return {
        "oebeneid": oebeneid,
        "oebenename": f"{name}-{oebeneid}",
        "oebenekurz": f"{kurz}{oebeneid}",
        "orgatype": 1,
        "gueltigab": None,
        "gueltigbis": None,
        **kwargs,
    }


def _site(
    care_site_id: int,
    name: str = "unit",
    source_value: str = "U",
) -> dict[str, object]:
    return {
        "care_site_id": care_site_id,
        "care_site_name": f"{name}-{care_site_id}",
        "care_site_source_value": f"{source_value}{care_site_id}",
        "place_of_service_concept_id": None,
        "location_id": None,
    }


class CareSiteReconciliationTests(unittest.TestCase):
    def test_aligned_units_are_clean(self) -> None:
        units = pd.DataFrame([_unit(1001), _unit(1002)], columns=_unit(0).keys())
        sites = pd.DataFrame([_site(1001), _site(1002)])

        metrics, counts = summarize_care_site_reconciliation(units, sites)

        self.assertTrue(care_site_reconciliation_is_clean(metrics))
        self.assertEqual(metrics["units_aligned"], 2)
        self.assertEqual(metrics["units_requiring_attention"], 0)
        self.assertEqual(
            int(counts.loc[counts["reconciliation_status"] == "aligned", "unit_count"].iloc[0]),
            2,
        )

    def test_missing_target_row_requires_attention(self) -> None:
        units = pd.DataFrame([_unit(1001), _unit(1002)])
        sites = pd.DataFrame([_site(1001)])

        metrics, _ = summarize_care_site_reconciliation(units, sites)

        self.assertFalse(care_site_reconciliation_is_clean(metrics))
        self.assertEqual(metrics["units_missing_in_target"], 1)
        self.assertEqual(metrics["units_requiring_attention"], 1)

    def test_negative_orga_unit_absent_from_target_is_expected(self) -> None:
        units = pd.DataFrame([_unit(-400), _unit(1002)])
        sites = pd.DataFrame([_site(1002)])

        metrics, _ = summarize_care_site_reconciliation(units, sites)

        self.assertTrue(care_site_reconciliation_is_clean(metrics))
        self.assertEqual(metrics["units_negative_id_absent"], 1)
        self.assertEqual(metrics["units_missing_in_target"], 0)
        self.assertEqual(metrics["orga_units_with_negative_id"], 1)

    def test_name_mismatch_is_reported(self) -> None:
        units = pd.DataFrame([_unit(1001)])
        sites = pd.DataFrame(
            [{"care_site_id": 1001, "care_site_name": "other-1001", "care_site_source_value": "U1001"}]
        )

        metrics, _ = summarize_care_site_reconciliation(units, sites)

        self.assertEqual(metrics["units_name_mismatch"], 1)
        self.assertFalse(care_site_reconciliation_is_clean(metrics))

    def test_source_value_mismatch_is_reported(self) -> None:
        units = pd.DataFrame([_unit(1001)])
        sites = pd.DataFrame([_site(1001, source_value="X")])

        metrics, _ = summarize_care_site_reconciliation(units, sites)

        self.assertEqual(metrics["units_source_value_mismatch"], 1)
        self.assertFalse(care_site_reconciliation_is_clean(metrics))

    def test_duplicate_and_orphan_target_rows_are_counted(self) -> None:
        units = pd.DataFrame([_unit(1001)])
        sites = pd.DataFrame([_site(1001), _site(1001), _site(9999)])

        metrics, _ = summarize_care_site_reconciliation(units, sites)

        self.assertEqual(metrics["target_duplicate_ids"], 1)
        self.assertEqual(metrics["target_orphan_rows"], 1)
        self.assertFalse(care_site_reconciliation_is_clean(metrics))

    def test_missing_columns_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "orgaebene data is missing"):
            summarize_care_site_reconciliation(
                pd.DataFrame([{"oebeneid": 1}]), pd.DataFrame([_site(1)])
            )
        with self.assertRaisesRegex(ValueError, "CARE_SITE data is missing"):
            summarize_care_site_reconciliation(
                pd.DataFrame([_unit(1)]), pd.DataFrame([{"care_site_id": 1}])
            )

    def test_level_selection_is_validated(self) -> None:
        self.assertEqual(resolve_care_site_levels(None), DEFAULT_CARE_SITE_LEVELS)
        self.assertEqual(resolve_care_site_levels(["station", "station"]), ("station",))
        with self.assertRaisesRegex(ValueError, "Unknown CARE_SITE levels"):
            resolve_care_site_levels(["ward"])
        with self.assertRaisesRegex(ValueError, "At least one"):
            resolve_care_site_levels([])


class CareSiteReconciliationRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        self.orgaebene = Table(
            "orgaebene",
            metadata,
            Column("oebeneid", Integer, primary_key=True),
            Column("oebenename", String),
            Column("oebenekurz", String),
            Column("orgatype", Integer),
            Column("gueltigab", String),
            Column("gueltigbis", String),
            schema="main",
        )
        self.fall_aufenthalt = Table(
            "fall_aufenthalt",
            metadata,
            Column("fallaufenthaltid", Integer, primary_key=True),
            Column("oebeneid_department", Integer),
            Column("oebeneid_station", Integer),
            Column("oebeneid_bed", Integer),
            Column("oebeneid_room", Integer),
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
                self.orgaebene.insert(),
                [
                    _unit(1001),
                    _unit(1002),
                    _unit(-400),
                    _unit(2001),
                ],
            )
            connection.execute(
                self.fall_aufenthalt.insert(),
                [
                    {
                        "fallaufenthaltid": 1,
                        "oebeneid_department": 1001,
                        "oebeneid_station": 2001,
                        "oebeneid_bed": None,
                        "oebeneid_room": None,
                    },
                    {
                        "fallaufenthaltid": 2,
                        "oebeneid_department": 1002,
                        "oebeneid_station": None,
                        "oebeneid_bed": None,
                        "oebeneid_room": None,
                    },
                    {
                        "fallaufenthaltid": 3,
                        "oebeneid_department": -400,
                        "oebeneid_station": None,
                        "oebeneid_bed": None,
                        "oebeneid_room": None,
                    },
                ],
            )
            connection.execute(
                self.care_site.insert(),
                [
                    _site(1001),
                    _site(1002),
                    _site(2001),
                ],
            )

    def tearDown(self) -> None:
        self.engine.dispose()

    def _site_ids(self) -> list[int]:
        with self.engine.connect() as connection:
            return connection.execute(
                select(self.care_site.c.care_site_id).order_by(
                    self.care_site.c.care_site_id
                )
            ).scalars().all()

    def test_runner_reports_clean_scope(self) -> None:
        result = run_care_site_reconciliation(
            self.engine,
            source_schema="main",
            target_schema="main",
            max_units=None,
        )

        self.assertTrue(result.clean)
        self.assertEqual(result.metrics["orga_units_checked"], 4)
        self.assertEqual(result.metrics["units_aligned"], 3)
        self.assertEqual(result.metrics["units_negative_id_absent"], 1)
        self.assertEqual(result.metrics["units_requiring_attention"], 0)
        self.assertEqual(result.target_summary["target_care_site_rows"], 3)

    def test_runner_reports_missing_target_row(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.care_site.delete().where(
                    self.care_site.c.care_site_id == 1002
                )
            )

        result = run_care_site_reconciliation(
            self.engine,
            source_schema="main",
            target_schema="main",
            levels=("department",),
            max_units=None,
        )

        self.assertFalse(result.clean)
        self.assertEqual(result.metrics["units_missing_in_target"], 1)
        self.assertEqual(result.metrics["units_aligned"], 1)
        self.assertEqual(self._site_ids(), [1001, 2001])

    def test_runner_flags_truncated_scope(self) -> None:
        result = run_care_site_reconciliation(
            self.engine,
            source_schema="main",
            target_schema="main",
            max_units=2,
        )

        self.assertTrue(result.truncated)
        self.assertFalse(result.clean)

    def test_extractor_limits_target_rows_by_scope(self) -> None:
        units = extract_orbis_orga_units(
            self.engine,
            source_schema="main",
            levels=("station",),
            row_limit=None,
        )
        self.assertEqual(units["oebeneid"].tolist(), [2001])

        sites = extract_target_care_sites(
            self.engine,
            [2001, 1001],
            target_schema="main",
            row_limit=None,
        )
        self.assertEqual(sites["care_site_id"].tolist(), [1001, 2001])

        empty = extract_target_care_sites(
            self.engine,
            [],
            target_schema="main",
            row_limit=None,
        )
        self.assertTrue(empty.empty)
        self.assertEqual(
            list(empty.columns),
            [
                "care_site_id",
                "care_site_name",
                "care_site_source_value",
                "place_of_service_concept_id",
                "location_id",
            ],
        )


if __name__ == "__main__":
    unittest.main()
