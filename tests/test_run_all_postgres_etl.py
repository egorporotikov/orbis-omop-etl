"""Synthetic tests for the single-command read-only pipeline orchestrator.

These tests use fake stages and a stubbed loader boundary; they never open a database
connection, never read .env, and assert that the command cannot write.
"""

from pathlib import Path
import json
import sys
from types import SimpleNamespace
import unittest

import pandas as pd

import run_all_postgres_etl as orchestrator
from config.settings import Settings
from run_person_postgres_etl import PersonPostgresDryRunResult
import shared.db_engine as db_engine_module
from synthetic_visit_rules import approved_visit_rules
from shared.db_engine import database_engine


def _context(**overrides):
    values = {
        "source_schema": "orbis",
        "target_schema": "dev_omop",
        "batch_size": 100,
        "row_limit": 50,
        "care_site_rule": "none",
        "approved_concepts": None,
        "visit_rules": approved_visit_rules(),
    }
    values.update(overrides)
    return orchestrator.StageContext(**values)


def _care_site_resolution(**overrides):
    """Synthetic CS-D9 resolution: a rule id plus aggregate states, never per-record data."""
    values = {
        "rule": SimpleNamespace(rule_id="CS-D9"),
        "assignments": None,
        "state_summary": {"first_valid_station": 2, "no_attendance_rows": 1},
        "reason": None,
        "attendance_row_count": 9,
        "verified_unit_count": 3,
    }
    values.update(overrides)
    return values


def _settings() -> Settings:
    return Settings(
        db_host="synthetic-host",
        db_port=5432,
        db_user="synthetic-user",
        db_password="synthetic-password",
        db_name="synthetic-db",
        source_schema="orbis",
        target_schema="dev_omop",
        log_level="INFO",
        metadata_export_path=Path("data") / "metadata.json",
    )


class _StubEngine:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


class SharedEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_create = db_engine_module.create_database_engine
        self.original_load = db_engine_module.load_settings
        self.addCleanup(self._restore)
        self.created: list[Settings] = []
        self.engines: list[_StubEngine] = []

    def _restore(self) -> None:
        db_engine_module.create_database_engine = self.original_create
        db_engine_module.load_settings = self.original_load

    def _stub_creation(self) -> None:
        def create(settings):
            self.created.append(settings)
            engine = _StubEngine()
            self.engines.append(engine)
            return engine

        db_engine_module.create_database_engine = create

    def test_supplied_settings_are_used_and_the_engine_is_disposed(self) -> None:
        self._stub_creation()
        settings = _settings()

        with database_engine(settings) as engine:
            self.assertIs(engine, self.engines[0])
            self.assertFalse(engine.disposed)

        self.assertTrue(engine.disposed)
        self.assertEqual(self.created, [settings])

    def test_each_block_gets_its_own_engine(self) -> None:
        self._stub_creation()

        with database_engine(_settings()):
            pass
        with database_engine(_settings()):
            pass

        self.assertEqual(len(self.engines), 2)
        self.assertTrue(all(engine.disposed for engine in self.engines))

    def test_engine_is_disposed_when_the_body_raises(self) -> None:
        self._stub_creation()

        with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
            with database_engine(_settings()) as engine:
                raise RuntimeError("synthetic failure")

        self.assertTrue(engine.disposed)

    def test_settings_are_resolved_when_not_supplied(self) -> None:
        self._stub_creation()
        sentinel = _settings()
        db_engine_module.load_settings = lambda: sentinel

        with database_engine() as engine:
            pass

        self.assertEqual(self.created, [sentinel])
        self.assertTrue(engine.disposed)


class StageResolutionTests(unittest.TestCase):
    def test_stages_always_run_in_dependency_order(self) -> None:
        self.assertEqual(
            orchestrator.resolve_stages("visit_detail,person,visit_occurrence"),
            orchestrator.STAGE_ORDER,
        )

    def test_stage_subset_is_respected(self) -> None:
        self.assertEqual(
            orchestrator.resolve_stages("visit_detail"),
            (orchestrator.VISIT_DETAIL_STAGE,),
        )

    def test_unknown_and_empty_stage_selections_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown stage"):
            orchestrator.resolve_stages("person,death")
        with self.assertRaisesRegex(ValueError, "at least one stage"):
            orchestrator.resolve_stages(" ,, ")

    def test_registry_covers_every_stage(self) -> None:
        self.assertEqual(set(orchestrator.DEFAULT_STAGES), set(orchestrator.STAGE_ORDER))


class StageExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.calls: list[str] = []

    def _registry(self, failing: str | None = None):
        def make_stage(name: str):
            def stage(engine, context):
                self.calls.append(name)
                self.assertIs(engine, self)
                if name == failing:
                    raise ValueError("synthetic stage failure")
                return f"rows={context.row_limit}"

            return stage

        return {name: make_stage(name) for name in orchestrator.STAGE_ORDER}

    def test_stages_run_in_order_with_one_shared_engine(self) -> None:
        outcomes = orchestrator.run_readiness_stages(
            self, _context(), registry=self._registry()
        )

        self.assertEqual(self.calls, list(orchestrator.STAGE_ORDER))
        self.assertEqual([outcome.status for outcome in outcomes], ["ok", "ok", "ok"])
        self.assertEqual([outcome.detail for outcome in outcomes], ["rows=50"] * 3)

    def test_failing_stage_does_not_stop_the_remaining_stages(self) -> None:
        outcomes = orchestrator.run_readiness_stages(
            self,
            _context(),
            stages=orchestrator.STAGE_ORDER,
            registry=self._registry(failing=orchestrator.VISIT_OCCURRENCE_STAGE),
        )

        self.assertEqual(self.calls, list(orchestrator.STAGE_ORDER))
        self.assertEqual(
            [outcome.status for outcome in outcomes],
            ["ok", "failed", "ok"],
        )
        self.assertEqual(outcomes[1].detail, "ValueError")

    def test_unselected_stages_are_reported_as_skipped(self) -> None:
        outcomes = orchestrator.run_readiness_stages(
            self,
            _context(),
            stages=(orchestrator.VISIT_DETAIL_STAGE,),
            registry=self._registry(),
        )

        self.assertEqual(self.calls, [orchestrator.VISIT_DETAIL_STAGE])
        self.assertEqual(
            [(outcome.stage, outcome.status) for outcome in outcomes],
            [
                (orchestrator.PERSON_STAGE, "skipped"),
                (orchestrator.VISIT_OCCURRENCE_STAGE, "skipped"),
                (orchestrator.VISIT_DETAIL_STAGE, "ok"),
            ],
        )


class StageDetailTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original = {
            "person": orchestrator.run_person_postgres_end_to_end_dry_run,
            "visit": orchestrator.run_visit_occurrence_postgres_etl,
            "visit_pipeline": orchestrator.run_visit_occurrence_postgres_pipeline,
            "visit_diagnostics": orchestrator.log_visit_occurrence_quality_diagnostics,
            "detail": orchestrator.run_visit_detail_postgres_etl,
            "diagnostics": orchestrator.log_visit_detail_quality_diagnostics,
        }
        self.addCleanup(self._restore)
        orchestrator.log_visit_occurrence_quality_diagnostics = lambda *a, **k: ({}, None)

    def _restore(self) -> None:
        orchestrator.run_person_postgres_end_to_end_dry_run = self.original["person"]
        orchestrator.run_visit_occurrence_postgres_etl = self.original["visit"]
        orchestrator.run_visit_occurrence_postgres_pipeline = self.original["visit_pipeline"]
        orchestrator.log_visit_occurrence_quality_diagnostics = self.original["visit_diagnostics"]
        orchestrator.run_visit_detail_postgres_etl = self.original["detail"]
        orchestrator.log_visit_detail_quality_diagnostics = self.original["diagnostics"]

    def test_person_stage_is_capped_by_its_own_guard(self) -> None:
        captured: dict[str, object] = {}

        class LoadResult:
            existing_rows = 3
            valid_rows = 7
            loaded_rows = 0
            dry_run = True

        def fake_run(engine, **kwargs):
            captured.update(kwargs)
            return PersonPostgresDryRunResult(
                source_records=50,
                valid_records=47,
                rejected_records=3,
                quality_records=4,
                valid_records_with_warnings=2,
                load_result=LoadResult(),
            )

        orchestrator.run_person_postgres_end_to_end_dry_run = fake_run
        detail = orchestrator._person_stage(None, _context(row_limit=500))

        self.assertEqual(
            captured["row_limit"], orchestrator.MAX_END_TO_END_DRY_RUN_ROWS
        )
        self.assertEqual(captured["selection_mode"], "missing-in-omop")
        self.assertIn("row_limit=50", detail)
        self.assertIn("existing_id_conflicts=3", detail)
        self.assertIn("new_rows_ready=4", detail)
        self.assertIn("loaded_rows=0", detail)
        self.assertIn("dry_run=True", detail)

    def test_visit_stage_counts_rejected_falls_in_aggregate(self) -> None:
        def fake_run(engine, **kwargs):
            self.assertEqual(kwargs["selection_mode"], "completed")
            visits = pd.DataFrame({"visit_occurrence_id": [1, 2, 3]})
            quality = pd.DataFrame(
                {
                    "record_type": ["fall", "fall", "fall_status"],
                    "record_status": ["included", "rejected", "included"],
                }
            )
            return pd.DataFrame(), visits, quality, _care_site_resolution()

        orchestrator.run_visit_occurrence_postgres_pipeline = fake_run
        detail = orchestrator._visit_occurrence_stage(None, _context(row_limit=25))

        self.assertIn("valid_visits=3", detail)
        self.assertIn("rejected_falls=1", detail)
        self.assertIn("row_limit=25", detail)
        self.assertIn("care_site_rule=CS-D9", detail)
        self.assertIn("care_site_from_first_station=2", detail)

    def test_visit_stage_refuses_without_approved_rules(self) -> None:
        def unreachable(engine, **kwargs):  # pragma: no cover - must never run
            raise AssertionError("the visit stage must not run without approved rules")

        orchestrator.run_visit_occurrence_postgres_etl = unreachable
        orchestrator.run_visit_occurrence_postgres_pipeline = unreachable

        with self.assertRaisesRegex(ValueError, "engine or a concept lookup"):
            orchestrator._visit_occurrence_stage(None, _context(visit_rules=None))

    def test_visit_stage_names_the_registry_it_resolved_from(self) -> None:
        def fake_run(engine, **kwargs):
            return (
                pd.DataFrame(),
                pd.DataFrame({"visit_occurrence_id": [1]}),
                pd.DataFrame({"record_type": ["fall"], "record_status": ["included"]}),
                _care_site_resolution(),
            )

        orchestrator.run_visit_occurrence_postgres_pipeline = fake_run
        detail = orchestrator._visit_occurrence_stage(None, _context(row_limit=5))

        self.assertIn("mapping_mode=approved", detail)
        self.assertIn("concepts_from=local_mapping_registry", detail)
        self.assertIn("approved_by=synthetic-reviewer", detail)

    def test_visit_stage_reports_unified_dq_diagnostics(self) -> None:
        captured: dict[str, object] = {}

        def fake_run(engine, **kwargs):
            return (
                pd.DataFrame(),
                pd.DataFrame({"visit_occurrence_id": [1, 2], "visit_concept_id": [1, 2]}),
                pd.DataFrame(
                    {
                        "record_type": ["fall", "fall"],
                        "record_status": ["included", "excluded"],
                    }
                ),
                _care_site_resolution(),
            )

        def fake_diagnostics(quality_records, logger, **kwargs):
            captured["visits"] = kwargs.get("visits")
            captured["mapping_status"] = kwargs.get("mapping_status")

        orchestrator.run_visit_occurrence_postgres_pipeline = fake_run
        orchestrator.log_visit_occurrence_quality_diagnostics = fake_diagnostics
        orchestrator._visit_occurrence_stage(None, _context(row_limit=5))

        self.assertEqual(len(captured["visits"]), 2)
        status = captured["mapping_status"]
        self.assertEqual(status["mapping_mode"], "approved")
        self.assertEqual(status["concepts_from"], "local_mapping_registry")
        self.assertEqual(status["approved_by"], "synthetic-reviewer")
        self.assertEqual(status["care_site_rule"], "CS-D9")

    def test_detail_stage_reports_the_approval_gate(self) -> None:
        quality = pd.DataFrame({"record_type": [], "record_status": []})

        def fake_run(engine, **kwargs):
            return pd.DataFrame({"visit_detail_id": [1]}), pd.DataFrame(), quality

        orchestrator.run_visit_detail_postgres_etl = fake_run
        orchestrator.log_visit_detail_quality_diagnostics = lambda *_: None

        pending = orchestrator._visit_detail_stage(None, _context())
        self.assertIn("load_ready=1", pending)
        self.assertIn("pending=0", pending)
        self.assertIn("approval_pending", pending)
        self.assertIn("care_site_rule=none", pending)

        supplied = orchestrator._visit_detail_stage(
            None,
            _context(
                care_site_rule="station_then_department",
                approved_concepts=object(),
            ),
        )
        self.assertIn("approval_supplied", supplied)
        self.assertIn("care_site_rule=station_then_department", supplied)


class ApprovedMappingModeTests(unittest.TestCase):
    """--mapping-mode wires the SHARED VISIT_DETAIL resolver into the stage; nothing else applies concepts."""

    def setUp(self) -> None:
        self.original = {
            "detail": orchestrator.run_visit_detail_postgres_etl,
            "diagnostics": orchestrator.log_visit_detail_quality_diagnostics,
            "resolver": orchestrator.resolve_approved_visit_detail_concepts,
        }
        self.addCleanup(self._restore)
        orchestrator.log_visit_detail_quality_diagnostics = lambda *_: None
        self.passed_concepts: list[object] = []
        self.detail_calls = 0

    def _restore(self) -> None:
        orchestrator.run_visit_detail_postgres_etl = self.original["detail"]
        orchestrator.log_visit_detail_quality_diagnostics = self.original["diagnostics"]
        orchestrator.resolve_approved_visit_detail_concepts = self.original["resolver"]

    def _fake_detail_run(self, engine, **kwargs):
        self.detail_calls += 1
        self.passed_concepts.append(kwargs["approved_concepts"])
        quality = pd.DataFrame({"record_type": [], "record_status": []})
        return pd.DataFrame({"visit_detail_id": [1]}), pd.DataFrame(), quality

    def test_shadow_mode_never_calls_the_approved_resolver(self) -> None:
        orchestrator.run_visit_detail_postgres_etl = self._fake_detail_run

        def forbidden(engine, **kwargs):  # pragma: no cover - must never run
            raise AssertionError("shadow mode must not resolve approved concepts")

        orchestrator.resolve_approved_visit_detail_concepts = forbidden
        detail = orchestrator._visit_detail_stage(
            None, _context(mapping_mode="shadow")
        )

        self.assertIn("mapping_mode=shadow approval_pending", detail)
        self.assertEqual(self.passed_concepts, [None])

    def test_approved_mode_applies_the_registry_resolved_pair(self) -> None:
        orchestrator.run_visit_detail_postgres_etl = self._fake_detail_run
        sentinel = SimpleNamespace(approved_by="synthetic-reviewer")
        calls: list[tuple[object, str]] = []

        def fake_resolver(engine, *, target_schema):
            calls.append((engine, target_schema))
            return SimpleNamespace(
                approvals=sentinel,
                as_report=lambda: {"mapping_mode": "approved", "applied_to_transformation": True},
            )

        orchestrator.resolve_approved_visit_detail_concepts = fake_resolver
        detail = orchestrator._visit_detail_stage(
            None, _context(mapping_mode="approved")
        )

        self.assertEqual(calls, [(None, "dev_omop")])
        self.assertEqual(self.passed_concepts, [sentinel])
        self.assertIn("mapping_mode=approved approval_supplied", detail)
        self.assertIn("concepts_from=local_mapping_registry", detail)
        self.assertIn("approved_by=synthetic-reviewer", detail)

    def _run_stages_with_refusal(self, message: str) -> list:
        def refusing(engine, *, target_schema):  # noqa: ARG001
            raise ValueError(message)

        orchestrator.resolve_approved_visit_detail_concepts = refusing
        orchestrator.run_visit_detail_postgres_etl = self._fake_detail_run
        registry = dict(orchestrator.DEFAULT_STAGES)

        def fake_stage(name):
            def stage(engine, context):
                return f"{name}=ran"

            return stage

        registry[orchestrator.PERSON_STAGE] = fake_stage(orchestrator.PERSON_STAGE)
        registry[orchestrator.VISIT_OCCURRENCE_STAGE] = fake_stage(
            orchestrator.VISIT_OCCURRENCE_STAGE
        )
        return list(
            orchestrator.run_readiness_stages(
                None, _context(mapping_mode="approved"), registry=registry
            )
        )

    def test_unsigned_mapping_refuses_and_applies_no_concepts(self) -> None:
        outcomes = self._run_stages_with_refusal(
            "VISIT_DETAIL approved mapping mode is blocked: "
            "visit_detail_concept_id:mapping_not_approved, "
            "visit_detail_concept_id:reviewer_identity_missing; "
            "pending mappings are never auto-approved"
        )

        self.assertEqual(
            [outcome.status for outcome in outcomes], ["ok", "ok", "failed"]
        )
        self.assertEqual(self.detail_calls, 0)

    def test_vocabulary_mismatch_refuses_through_the_real_resolver(self) -> None:
        from datetime import date

        from shared.vocabulary.models import Concept
        from shared.visit_detail_mapping import load_visit_detail_mapping_config

        def concept(concept_id, vocabulary_id, code, domain):
            return Concept(
                concept_id=concept_id,
                concept_name="synthetic",
                vocabulary_id=vocabulary_id,
                concept_code=code,
                domain_id=domain,
                standard_concept="S",
                valid_start_date=date(2000, 1, 1),
                valid_end_date=date(2099, 12, 31),
                invalid_reason=None,
            )

        class Lookup:
            def __init__(self) -> None:
                self.repository = self

            def lookup_by_id(self, concept_id, vocabulary_id=None):
                if concept_id == 9201:
                    return concept(9201, "Visit", "SYN-9201", "Visit")
                if concept_id == 32817:
                    return concept(32817, "Type Concept", "OMOP4888224", "Type Concept")
                return None

            def get_vocabulary_version(self, vocabulary_id):
                return "Visit 20990101" if vocabulary_id == "Visit" else "Type Concept 20260202"

        real = self.original["resolver"]

        def wired(engine, *, target_schema):  # noqa: ARG001
            return real(
                None,
                config=load_visit_detail_mapping_config(),
                concept_lookup=Lookup(),
            )

        orchestrator.resolve_approved_visit_detail_concepts = wired
        registry = dict(orchestrator.DEFAULT_STAGES)

        def fake_stage(name):
            def stage(engine, context):
                return f"{name}=ran"

            return stage

        registry[orchestrator.PERSON_STAGE] = fake_stage(orchestrator.PERSON_STAGE)
        registry[orchestrator.VISIT_OCCURRENCE_STAGE] = fake_stage(
            orchestrator.VISIT_OCCURRENCE_STAGE
        )
        outcomes = list(
            orchestrator.run_readiness_stages(
                None, _context(mapping_mode="approved"), registry=registry
            )
        )

        self.assertEqual(
            [outcome.status for outcome in outcomes], ["ok", "ok", "failed"]
        )
        self.assertEqual(self.detail_calls, 0)

    def test_registry_scope_violation_refuses_through_the_real_resolver(self) -> None:
        # A mapping widened beyond the signed pair (targets outside the approved concept set)
        # must be refused by the shared resolver, so approved mode never sees the widened pair.
        from shared.visit_detail_mapping import load_visit_detail_mapping_config

        from datetime import date

        from shared.vocabulary.models import Concept

        class Lookup:
            """Knows only the signed installed pair; the widened target resolves to nothing."""

            def __init__(self) -> None:
                self.repository = self

            def lookup_by_id(self, concept_id, vocabulary_id=None):
                if concept_id not in {9201, 32817}:
                    return None
                return Concept(
                    concept_id=concept_id,
                    concept_name="synthetic",
                    vocabulary_id="Visit" if concept_id == 9201 else "Type Concept",
                    concept_code=f"SYN-{concept_id}",
                    domain_id="Visit" if concept_id == 9201 else "Type Concept",
                    standard_concept="S",
                    valid_start_date=date(2000, 1, 1),
                    valid_end_date=date(2099, 12, 31),
                    invalid_reason=None,
                )

            def get_vocabulary_version(self, vocabulary_id):
                return {"Visit": "Visit 20211216", "Type Concept": "Type Concept 20260202"}.get(
                    vocabulary_id
                )

        from shared.visit_detail_mapping import normalize_visit_detail_mapping_config

        raw = json.loads(
            (
                Path(__file__).resolve().parents[1] / "mappings" / "visit_detail_mapping.json"
            ).read_text(encoding="utf-8")
        )
        raw["mappings"][0]["target_concept_id"] = 999999
        real = self.original["resolver"]

        def wired(engine, *, target_schema):  # noqa: ARG001
            return real(
                None,
                config=normalize_visit_detail_mapping_config(raw),
                concept_lookup=Lookup(),
            )

        orchestrator.resolve_approved_visit_detail_concepts = wired
        orchestrator.run_visit_detail_postgres_etl = self._fake_detail_run
        registry = dict(orchestrator.DEFAULT_STAGES)

        def fake_stage(name):
            def stage(engine, context):
                return f"{name}=ran"

            return stage

        registry[orchestrator.PERSON_STAGE] = fake_stage(orchestrator.PERSON_STAGE)
        registry[orchestrator.VISIT_OCCURRENCE_STAGE] = fake_stage(
            orchestrator.VISIT_OCCURRENCE_STAGE
        )
        outcomes = list(
            orchestrator.run_readiness_stages(
                None, _context(mapping_mode="approved"), registry=registry
            )
        )

        self.assertEqual(
            [outcome.status for outcome in outcomes], ["ok", "ok", "failed"]
        )
        self.assertEqual(self.detail_calls, 0)

    def test_signed_registry_still_resolves_9201_and_32817_through_the_stage(self) -> None:
        from datetime import date

        from shared.vocabulary.models import Concept
        from shared.visit_detail_mapping import load_visit_detail_mapping_config

        def concept(concept_id, vocabulary_id, code, domain):
            return Concept(
                concept_id=concept_id,
                concept_name="synthetic",
                vocabulary_id=vocabulary_id,
                concept_code=code,
                domain_id=domain,
                standard_concept="S",
                valid_start_date=date(2000, 1, 1),
                valid_end_date=date(2099, 12, 31),
                invalid_reason=None,
            )

        class Lookup:
            def __init__(self) -> None:
                self.repository = self

            def lookup_by_id(self, concept_id, vocabulary_id=None):
                if concept_id == 9201:
                    return concept(9201, "Visit", "SYN-9201", "Visit")
                if concept_id == 32817:
                    return concept(32817, "Type Concept", "OMOP4888224", "Type Concept")
                return None

            def get_vocabulary_version(self, vocabulary_id):
                return {"Visit": "Visit 20211216", "Type Concept": "Type Concept 20260202"}.get(
                    vocabulary_id
                )

        real = self.original["resolver"]

        def wired(engine, *, target_schema):  # noqa: ARG001
            return real(
                None,
                config=load_visit_detail_mapping_config(),
                concept_lookup=Lookup(),
            )

        orchestrator.resolve_approved_visit_detail_concepts = wired
        orchestrator.run_visit_detail_postgres_etl = self._fake_detail_run
        detail = orchestrator._visit_detail_stage(None, _context(mapping_mode="approved"))

        approvals = self.passed_concepts[0]
        self.assertEqual(approvals.visit_detail_concept_id, 9201)
        self.assertEqual(approvals.visit_detail_type_concept_id, 32817)
        self.assertIn("mapping_mode=approved approval_supplied", detail)
        self.assertIn("approved_by=Egor Porotikov", detail)


class CommandGuardTests(unittest.TestCase):
    def test_parser_offers_no_write_or_authorization_flags(self) -> None:
        parser = orchestrator.build_parser()
        options = {action.dest for action in parser._actions}
        for forbidden in (
            "execute",
            "authorize_single_patient_load",
            "authorize_single_visit_load",
            "authorize_single_visit_detail_load",
            "person_id",
            "visit_id",
            "visit_detail_id",
        ):
            self.assertNotIn(forbidden, options)

    def test_module_contains_no_write_path(self) -> None:
        source = Path(orchestrator.__file__).read_text(encoding="utf-8")
        self.assertNotIn("execute=True", source)
        self.assertNotIn("authorize_single", source)
        self.assertNotIn("load_visit_detail(", source)
        self.assertNotIn("load_visit_occurrence(", source)
        self.assertNotIn("load_person(", source)

    def test_rejected_command_lines(self) -> None:
        cases = (
            ["--row-limit", "0"],
            ["--batch-size", "0"],
            ["--stages", "death"],
            ["--care-site-rule", "ward"],
            ["--approved-detail-concept-id", "9203"],
            ["--execute"],
            ["--mapping-mode", "hardcoded"],
            ["--mapping-mode", "approved", "--approved-by", "someone"],
            ["--mapping-mode", "approved", "--approved-detail-concept-id", "9201"],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as caught:
                    self._run(argv)
                self.assertEqual(caught.exception.code, 2)

    def test_mapping_mode_is_offered_without_write_flags(self) -> None:
        parser = orchestrator.build_parser()
        actions = {action.dest: action for action in parser._actions}
        self.assertIn("mapping_mode", actions)
        self.assertEqual(
            set(actions["mapping_mode"].choices), {"shadow", "approved"}
        )
        self.assertEqual(actions["mapping_mode"].default, "shadow")

    @staticmethod
    def _run(argv: list[str]) -> int:
        original = sys.argv
        sys.argv = ["run_all_postgres_etl.py", *argv]
        try:
            return orchestrator.main()
        finally:
            sys.argv = original


if __name__ == "__main__":
    unittest.main()
