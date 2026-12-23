"""Executable demonstration of the recommended CONDITION rules, one test group per CD decision.

These tests prove only that the proposed rules behave as described in
``docs/condition_concept_approval_record.md`` section 9 on synthetic data. They are not an approval,
they do not touch ``dev_omop``, and they assert that no CONDITION transformer, loader or mapping file
exists while CD-D1 ... CD-D12 are open.
"""

import json
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import insert

from condition_rule_examples import (
    DAGGER_STRIP_APPROVED,
    EXCLUSION_DOMAIN_FOREIGN,
    EXCLUSION_SOURCE_INVALID,
    MAIN_STATE_MULTIPLE,
    MAIN_STATE_NONE,
    MAIN_STATE_SINGLE,
    NO_MATCHING_CONCEPT_ID,
    ROW_STATE_ACTIVE,
    ROW_STATE_CANCELLED,
    START_STATE_FLAGGED,
    START_STATE_MISSING,
    START_STATE_TAKEN,
    STATUS_STATE_APPROVED,
    STATUS_STATE_EMPTY,
    STATUS_STATE_INCOMPLETE,
    UNAPPROVED_SIGNAL_FIELDS,
    ApprovedStatusTable,
    RuleViolation,
    annotate_main_diagnosis_state,
    build_candidate,
    condition_identity,
    condition_source_value,
    condition_start_date,
    register_identities,
    resolve_concept_pair,
    resolve_status_concept,
    resolve_type_concept,
    row_selection_counts,
    rule_set_report,
    select_active_rows,
    strip_dagger_suffix,
)
from shared.condition_mapping_analysis import (
    CODE_STATE_CODE_ABSENT,
    CODE_STATE_MAPS_TO_MISSING,
    CODE_STATE_MAPPED_UNIQUE,
    CODE_STATE_SOURCE_INVALID,
    CODE_STATE_TARGET_AMBIGUOUS,
    CODE_STATE_TARGET_WRONG_DOMAIN,
    CONDITION_MAPPING_FILENAME,
    ConditionConceptAnalyzer,
)
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository
from synthetic_condition_db import (
    AS_OF,
    CATALOG_VERSION_CURRENT,
    CATALOG_VERSION_LEGACY,
    TARGET_VOCABULARY_VERSION,
    concept_row,
    create_condition_database,
    relationship_row,
)


AS_OF_DATE = AS_OF

RULE_CODE_STATES = {
    "A01.0": CODE_STATE_MAPPED_UNIQUE,
    "B02.1": CODE_STATE_TARGET_AMBIGUOUS,
    "C03.2": CODE_STATE_MAPS_TO_MISSING,
    "D04.3": CODE_STATE_SOURCE_INVALID,
    "E05.4": CODE_STATE_TARGET_WRONG_DOMAIN,
    "Z99.9": CODE_STATE_CODE_ABSENT,
}

NOISE = {
    "nostatistics": 7,
    "sortnr": 3,
    "fremddiagid": "other",
    "fallid_trans": 999,
    "zuord": 17,
    "diagnosistype": 152386,
    "sekdiagnoseid": 123,
    "hauskatalog": "J",
    "diacosid": 5,
    "fall_ambuid": 6,
    "todesursache": "J",
}


def rule_vocabulary_tables():
    """A synthetic vocabulary with exactly one code per decision-relevant code state."""
    engine, tables = create_condition_database()
    with engine.begin() as connection:
        connection.execute(
            insert(tables["concept"]),
            [
                concept_row(1001, "A01.0"),
                concept_row(1002, "B02.1"),
                concept_row(1003, "C03.2"),
                concept_row(1005, "D04.3", invalid="D"),
                concept_row(1006, "E05.4"),
                concept_row(2001, "S1", vocabulary_id="SNOMED", standard="S"),
                concept_row(2002, "S2", vocabulary_id="SNOMED", standard="S"),
                concept_row(2003, "L1", vocabulary_id="LOINC", domain_id="Measurement", standard="S"),
            ],
        )
        connection.execute(
            insert(tables["concept_relationship"]),
            [
                relationship_row(1001, 2001),
                relationship_row(1002, 2001),
                relationship_row(1002, 2002),
                relationship_row(1006, 2003),
            ],
        )
        connection.execute(
            insert(tables["vocabulary"]),
            [
                {
                    "vocabulary_id": "ICD10GM",
                    "vocabulary_name": "ICD10GM",
                    "vocabulary_reference": None,
                    "vocabulary_version": TARGET_VOCABULARY_VERSION,
                    "vocabulary_concept_id": 4082490,
                }
            ],
        )
    tables["_engine"] = engine
    return tables


def source_row(
    falldiagartid: int,
    diagnosis_code: str,
    *,
    case_id: int = 501,
    persnr: int = 9001,
    catalog_version_id: int = CATALOG_VERSION_CURRENT,
    hauptneben: str = "H",
    verdacht: str | None = None,
    feststdatum: object = datetime(2024, 5, 1),
    diagartid: int = 4,
    stornoartid: int | None = None,
) -> dict[str, object]:
    return {
        "falldiagartid": falldiagartid,
        "case_id": case_id,
        "persnr": persnr,
        "diagnosis_code": diagnosis_code,
        "catalog_version_id": catalog_version_id,
        "hauptneben": hauptneben,
        "verdacht": verdacht,
        "feststdatum": feststdatum,
        "diagartid": diagartid,
        "stornoartid": stornoartid,
        **NOISE,
    }


def classification_rows() -> list[dict[str, object]]:
    return [
        source_row(9001, "A01.0"),
        source_row(9002, "A01.0", case_id=502, catalog_version_id=CATALOG_VERSION_LEGACY, hauptneben="N"),
        source_row(9003, "B02.1"),
        source_row(9004, "C03.2", case_id=502, hauptneben="N"),
        source_row(9005, "D04.3", catalog_version_id=CATALOG_VERSION_LEGACY),
        source_row(9006, "E05.4", case_id=502, hauptneben="N"),
        source_row(9007, "Z99.9"),
    ]


class RuleDemonstrationBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tables = rule_vocabulary_tables()
        repository = VocabularyRepository(self.tables["_engine"], schema="main", batch_size=2)
        self.analyzer = ConditionConceptAnalyzer(
            ConceptMapper(repository, ConceptLookup(repository, batch_size=2)),
            repository=repository,
            as_of=AS_OF_DATE,
        )
        self.selections = select_active_rows(classification_rows())
        self.main_states = annotate_main_diagnosis_state(self.selections)

    def candidates_for(self, selections):
        result = []
        for selection in selections:
            classification = self.analyzer.classify(selection.diagnosis_code, selection.catalog_version_id)
            result.append(
                build_candidate(
                    selection,
                    classification.as_dict(),
                    main_state=self.main_states.get(
                        selection.classification_key, MAIN_STATE_SINGLE
                    ),
                    as_of=AS_OF_DATE,
                    installed_vocabulary_version=self.analyzer.vocabulary_version(),
                )
            )
        return result

    def candidates(self):
        return self.candidates_for(self.selections)


class VocabularyStateTests(RuleDemonstrationBase):
    def test_each_synthetic_code_sits_in_the_state_the_rules_assume(self) -> None:
        seen = set()
        for selection in self.selections:
            classification = self.analyzer.classify(selection.diagnosis_code, selection.catalog_version_id)
            seen.add(classification.state)
        self.assertEqual(seen, set(RULE_CODE_STATES.values()))


class CD1RowSelectionTests(unittest.TestCase):
    def test_active_and_cancelled_rows_are_separated_and_counted(self) -> None:
        rows = [
            source_row(1, "A01.0"),
            source_row(2, "A01.0", hauptneben="N", stornoartid=30),
            source_row(3, "A01.0", hauptneben="N", stornoartid=0),
        ]
        selections = select_active_rows(rows)
        self.assertEqual(
            [item.row_state for item in selections],
            [ROW_STATE_ACTIVE, ROW_STATE_CANCELLED, ROW_STATE_ACTIVE],
            "a cancelled classification is the only reason to drop a row in the recommended option",
        )
        self.assertEqual(row_selection_counts(selections), {ROW_STATE_ACTIVE: 2, ROW_STATE_CANCELLED: 1})


class CD2MainDiagnosisTests(unittest.TestCase):
    def test_case_with_several_active_main_rows_is_described_but_never_ranked(self) -> None:
        rows = [
            source_row(10, "A01.0"),
            source_row(11, "A01.0", diagartid=5, feststdatum=datetime(2024, 5, 2)),
            source_row(12, "A01.0", case_id=502),
            source_row(13, "A01.0", case_id=503, hauptneben="N"),
        ]
        states = annotate_main_diagnosis_state(select_active_rows(rows))
        self.assertEqual({states[10], states[11]}, {MAIN_STATE_MULTIPLE})
        self.assertEqual(states[12], MAIN_STATE_SINGLE)
        self.assertEqual(states[13], MAIN_STATE_NONE)
        self.assertEqual(sorted(states), [10, 11, 12, 13], "no main row may be dropped by the rule")

    def test_cancelled_main_rows_do_not_change_the_case_state(self) -> None:
        rows = [source_row(20, "A01.0"), source_row(21, "A01.0", stornoartid=30)]
        states = annotate_main_diagnosis_state(select_active_rows(rows))
        self.assertEqual(states[20], MAIN_STATE_SINGLE, "the cancelled second main row is not counted")


class CD3DeterminationTests(unittest.TestCase):
    def test_plausible_date_is_taken_and_implausible_dates_are_flagged_not_replaced(self) -> None:
        cases = [
            (datetime(2024, 5, 1), datetime(2024, 5, 1), START_STATE_TAKEN),
            (datetime(20, 1, 1), None, START_STATE_FLAGGED),
            (datetime(4000, 1, 1), None, START_STATE_FLAGGED),
            ("kein datum", None, START_STATE_FLAGGED),
            (None, None, START_STATE_MISSING),
        ]
        for value, expected, expected_state in cases:
            start, state = condition_start_date({"feststdatum": value}, as_of=AS_OF_DATE)
            self.assertEqual(start, expected, f"{value!r} must not be bent into a target date")
            self.assertEqual(state, expected_state)

    def test_no_case_start_date_is_ever_substituted(self) -> None:
        start, state = condition_start_date(
            {"feststdatum": None, "case_start": datetime(2024, 4, 30)}, as_of=AS_OF_DATE
        )
        self.assertIsNone(start)
        self.assertEqual(state, START_STATE_MISSING)


class CD4DomainForeignTests(RuleDemonstrationBase):
    def test_code_without_condition_concept_is_left_out_and_counted(self) -> None:
        by_code = {item.diagnosis_code: item for item in self.candidates()}
        foreign = by_code["E05.4"]
        self.assertEqual(foreign.condition_concept_id, NO_MATCHING_CONCEPT_ID)
        self.assertEqual(foreign.exclusions, (EXCLUSION_DOMAIN_FOREIGN,))
        deprecated = by_code["D04.3"]
        self.assertEqual(deprecated.exclusions, (EXCLUSION_SOURCE_INVALID,))
        for code in ("A01.0", "B02.1", "C03.2", "Z99.9"):
            self.assertEqual(by_code[code].exclusions, (), f"{code} is not a CD-D4 exclusion")

    def test_only_the_unique_target_state_receives_a_concept(self) -> None:
        concepts = {item.diagnosis_code: item.condition_concept_id for item in self.candidates()}
        self.assertEqual(concepts["A01.0"], 2001)
        for code in ("B02.1", "C03.2", "D04.3", "E05.4", "Z99.9"):
            self.assertEqual(concepts[code], NO_MATCHING_CONCEPT_ID, f"{code} must stay unresolved")


class CD5AmbiguityTests(RuleDemonstrationBase):
    def test_ambiguous_maps_to_never_yields_a_target(self) -> None:
        classification = self.analyzer.classify("B02.1", CATALOG_VERSION_CURRENT).as_dict()
        pair = resolve_concept_pair(classification)
        self.assertEqual(pair.condition_concept_id, NO_MATCHING_CONCEPT_ID)
        self.assertEqual(pair.target_concept_count, 2)
        self.assertEqual(pair.reason, "multiple_standard_targets_no_selection")

    def test_unique_target_is_the_only_state_that_carries_a_concept_id(self) -> None:
        unique = resolve_concept_pair(self.analyzer.classify("A01.0", CATALOG_VERSION_CURRENT).as_dict())
        self.assertEqual(unique.condition_concept_id, 2001)
        self.assertEqual(unique.concept_state, "unique_standard_target_resolved")

    def test_unknown_code_state_raises_instead_of_defaulting(self) -> None:
        with self.assertRaises(RuleViolation):
            resolve_concept_pair({"state": "made_up_state"})

    def test_unique_state_without_target_id_raises(self) -> None:
        with self.assertRaises(RuleViolation):
            resolve_concept_pair({"state": CODE_STATE_MAPPED_UNIQUE, "target_concept_id": None})


class CD6VersionCarriageTests(RuleDemonstrationBase):
    def test_source_value_keeps_the_code_and_names_the_catalog_version(self) -> None:
        value, provenance = condition_source_value(
            "A01.0*", 43, installed_vocabulary_version=TARGET_VOCABULARY_VERSION
        )
        self.assertEqual(value, "A01.0* [43]", "the code text is never rewritten by the version marker")
        self.assertIn(TARGET_VOCABULARY_VERSION, provenance)

    def test_same_code_in_two_versions_produces_two_source_values(self) -> None:
        pairs = {
            (item.diagnosis_code, item.catalog_version_id): item for item in self.candidates()
        }
        current = pairs[("A01.0", CATALOG_VERSION_CURRENT)]
        legacy = pairs[("A01.0", CATALOG_VERSION_LEGACY)]
        self.assertNotEqual(current.condition_source_value, legacy.condition_source_value)
        self.assertEqual(
            current.condition_concept_id, legacy.condition_concept_id,
            "both are resolved against the single installed vocabulary version",
        )
        self.assertIn(TARGET_VOCABULARY_VERSION, current.version_provenance)

    def test_unknown_version_is_marked_instead_of_guessed(self) -> None:
        value, _ = condition_source_value("A01.0", None, installed_vocabulary_version=TARGET_VOCABULARY_VERSION)
        self.assertEqual(value, "A01.0 [(unknown)]")


class CD7StatusConceptTests(RuleDemonstrationBase):
    def test_status_stays_null_without_an_approved_table(self) -> None:
        for candidate in self.candidates():
            self.assertIsNone(candidate.condition_status_concept_id)
            self.assertEqual(candidate.status_state, STATUS_STATE_EMPTY)

    def test_incomplete_table_is_refused_because_status_must_not_depend_on_cd_d1(self) -> None:
        partial = ApprovedStatusTable(
            rules={(4, "H", None): 32893},
            covers_all_combinations=False,
            approved_by="reviewer",
            approved_at="2026-12-21",
        )
        self.assertEqual(
            resolve_status_concept(self.selections[0], partial), (None, STATUS_STATE_INCOMPLETE)
        )

    def test_key_absent_from_a_declared_complete_table_stays_null(self) -> None:
        table = ApprovedStatusTable(
            rules={(4, "H", None): 32893},
            covers_all_combinations=True,
            approved_by="reviewer",
            approved_at="2026-12-21",
        )
        secondary = next(item for item in self.selections if item.main_or_secondary == "N")
        self.assertEqual(resolve_status_concept(secondary, table), (None, STATUS_STATE_INCOMPLETE))
        self.assertEqual(resolve_status_concept(self.selections[0], table), (32893, STATUS_STATE_APPROVED))

    def test_status_table_without_reviewer_is_refused(self) -> None:
        with self.assertRaises(RuleViolation):
            ApprovedStatusTable(
                rules={(4, "H", None): 32893}, covers_all_combinations=True, approved_by="", approved_at=""
            )

    def test_suspicion_alone_never_produces_a_status(self) -> None:
        selection = select_active_rows([source_row(30, "A01.0", diagartid=10, verdacht="V")])[0]
        candidate = build_candidate(
            selection,
            {"state": CODE_STATE_MAPPED_UNIQUE, "target_concept_id": 2001, "target_concept_count": 1},
            main_state=MAIN_STATE_SINGLE,
            as_of=AS_OF_DATE,
            installed_vocabulary_version=TARGET_VOCABULARY_VERSION,
        )
        self.assertIsNone(candidate.condition_status_concept_id)
        self.assertEqual(candidate.status_state, STATUS_STATE_EMPTY)


class CD9TypeConceptTests(unittest.TestCase):
    def test_type_concept_is_null_without_a_condition_specific_approval(self) -> None:
        self.assertEqual(resolve_type_concept(None), (None, "no_condition_type_concept_approved_null"))

    def test_visit_type_concept_must_not_be_inherited(self) -> None:
        with self.assertRaises(RuleViolation):
            resolve_type_concept(32817)

    def test_an_approved_value_is_accepted_unchanged(self) -> None:
        self.assertEqual(resolve_type_concept(32020), (32020, "approved_condition_type_concept_applied"))


class CD10IdentityTests(RuleDemonstrationBase):
    def test_identity_is_the_source_classification_key(self) -> None:
        for candidate in self.candidates():
            self.assertEqual(candidate.condition_occurrence_id, candidate.classification_key)

    def test_measured_source_id_range_stays_inside_signed_32_bit(self) -> None:
        self.assertEqual(condition_identity(39238164), 39238164)
        self.assertEqual(condition_identity(" 10023 "), 10023)
        with self.assertRaises(ValueError):
            condition_identity(2**31)

    def test_duplicate_id_is_a_conflict_and_never_an_update(self) -> None:
        first, second = self.candidates()[:2]
        claimed: dict[int, int] = {}
        self.assertEqual(register_identities(claimed, first), ("new", None))
        duplicate = second.__class__(
            **{**second.__dict__, "condition_occurrence_id": first.condition_occurrence_id}
        )
        state, owner = register_identities(claimed, duplicate)
        self.assertEqual(state, "conflict")
        self.assertEqual(owner, first.classification_key)
        self.assertEqual(
            claimed[first.condition_occurrence_id], first.classification_key,
            "the loader keeps the first claim and never overwrites it",
        )


class CD11UnusedFieldTests(RuleDemonstrationBase):
    def test_unapproved_signal_fields_cannot_reach_a_candidate(self) -> None:
        for candidate in self.candidates():
            for field_name in UNAPPROVED_SIGNAL_FIELDS:
                self.assertNotIn(field_name, candidate.as_dict())
                self.assertNotIn(field_name, candidate.signals_used)

    def test_changing_only_those_fields_leaves_the_candidate_identical(self) -> None:
        baseline = [item.as_dict() for item in self.candidates()]
        noisy_rows = [{**row, **{key: "noise" for key in UNAPPROVED_SIGNAL_FIELDS}}
                      for row in classification_rows()]
        self.selections = select_active_rows(noisy_rows)
        self.assertEqual([item.as_dict() for item in self.candidates()], baseline)


class CD12DaggerCodeTests(unittest.TestCase):
    def test_exact_suffix_strip_only(self) -> None:
        self.assertEqual(strip_dagger_suffix("A01.0*"), "A01.0")
        self.assertEqual(strip_dagger_suffix("J44.1-"), "J44.1")
        self.assertIsNone(strip_dagger_suffix("A01.0"))
        self.assertIsNone(strip_dagger_suffix("A01.0**"), "two suffixes are not an exact single-strip case")
        self.assertIsNone(strip_dagger_suffix("*"))

    def test_strip_rule_is_pending_and_not_applied(self) -> None:
        self.assertFalse(DAGGER_STRIP_APPROVED)

    def test_pending_strip_keeps_the_row_at_concept_zero(self) -> None:
        selection = select_active_rows([source_row(40, "A01.0*")])[0]
        candidate = build_candidate(
            selection,
            {"state": CODE_STATE_CODE_ABSENT, "target_concept_id": None, "target_concept_count": 0},
            main_state=MAIN_STATE_SINGLE,
            as_of=AS_OF_DATE,
            installed_vocabulary_version=TARGET_VOCABULARY_VERSION,
        )
        self.assertEqual(candidate.condition_concept_id, NO_MATCHING_CONCEPT_ID)
        self.assertEqual(candidate.concept_reason, CODE_STATE_CODE_ABSENT)
        self.assertEqual(candidate.condition_source_value, "A01.0* [43]")


class RuleSetBoundaryTests(RuleDemonstrationBase):
    def test_rule_set_applies_no_concept_by_default_and_selects_nothing(self) -> None:
        report = rule_set_report()
        self.assertEqual(report["concepts_applied_by_default"], 0)
        self.assertFalse(report["auto_selection_performed"])
        self.assertIsNone(report["status_concept_default"])
        self.assertIsNone(report["type_concept_default"])
        self.assertFalse(report["dagger_strip_applied"])

    def test_demonstration_is_not_a_pipeline(self) -> None:
        root = Path(".")
        condition_loaders = sorted(path.name for path in (root / "load").glob("*condition*"))
        # The controlled single loader was built on 2026-12-23 by the owner's explicit
        # instruction; it is the ONLY CONDITION file in load/ and it carries no bulk path.
        # The rule approval of 2026-12-22 still is not a load authorization, and the first
        # real insert still requires its own named authorization.
        self.assertEqual(condition_loaders, ["condition_occurrence_load.py"])
        loader_source = (root / "load" / "condition_occurrence_load.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("execute: bool = False", loader_source)
        for path in sorted((root / "transform").glob("*.py")):
            self.assertNotIn(
                "condition_rule_examples",
                path.read_text(encoding="utf-8"),
                "the test-only rule demonstration must never move into transform/",
            )
        with (root / "mappings" / CONDITION_MAPPING_FILENAME).open(encoding="utf-8") as handle:
            config = json.load(handle)
        self.assertEqual(config["approval"]["status"], "approved")
        self.assertEqual(config["approval"]["signed_by"], "Egor Porotikov")
        self.assertEqual(config["dagger_strip_activation"]["status"], "off_by_default")

    def test_analyzer_report_still_claims_nothing_was_applied(self) -> None:
        frame = pd.DataFrame(
            {
                "diagnosis_code": sorted(RULE_CODE_STATES),
                "catalog_version_id": [CATALOG_VERSION_CURRENT] * len(RULE_CODE_STATES),
            }
        )
        self.analyzer.classify_frame(frame)
        report = self.analyzer.as_report()
        self.assertEqual(report["targets_applied"], 0)
        self.assertFalse(report["auto_selection_performed"])
        self.assertEqual(report["loadable_rows"], 1)


if __name__ == "__main__":
    unittest.main()
