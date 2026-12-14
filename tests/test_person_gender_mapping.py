"""Synthetic tests for the PERSON gender vocabulary mapping."""

from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from sqlalchemy import Column, Date, Integer, MetaData, String, Table, create_engine

from shared.person_gender_mapping import (
    PersonGenderMapper,
    PersonGenderMappingStatus,
    find_gender_conflict_positions,
    get_default_person_gender_mapper,
    summarize_person_gender_mapping,
)
from shared.vocabulary.concept_lookup import ConceptLookup
from shared.vocabulary.local_mapping import LocalMappingRegistry
from shared.vocabulary.models import LocalMappingStatus
from shared.vocabulary.vocabulary_repository import VocabularyRepository
from transform.person_transform import transform_person
from validation.person_validation import validate_person_records


_CONFIG_PATH = Path(__file__).resolve().parents[1] / "mappings" / "person_gender_mapping.json"


class PersonGenderMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        with _CONFIG_PATH.open(encoding="utf-8") as config_file:
            self.config = json.load(config_file)
        self.mapper = get_default_person_gender_mapper()

    def _mapper_from_config(self, config: dict[str, object]) -> PersonGenderMapper:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "person-gender.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            return PersonGenderMapper.from_json(path)

    def test_reviewed_codes_and_explicitly_unmapped_codes_resolve_exactly(self) -> None:
        self.assertEqual(
            self.mapper.resolve("geschlecht", " m ").target_concept_id,
            8507,
        )
        self.assertEqual(
            self.mapper.resolve("geschlecht", "w").target_concept_id,
            8532,
        )
        for code in ("U", "D", "X"):
            with self.subTest(code=code):
                result = self.mapper.resolve("geschlecht", code)
                self.assertEqual(result.status, PersonGenderMappingStatus.UNMAPPED)
                self.assertIsNone(result.target_concept_id)

    def test_all_six_catalog_codes_transform_with_original_values_preserved(self) -> None:
        catalog_codes = [13061, 13062, 13063, 157275, 334501, 420580]
        source = pd.DataFrame(
            {
                "persnr": [str(index) for index in range(1, 7)],
                "gebdat": ["1980-01-01"] * 6,
                "geschlecht": [None, "", "  ", None, "", "  "],
                "sex": catalog_codes,
            }
        )

        transformed = transform_person(source, gender_mapper=self.mapper)
        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2020, 1, 1),
            gender_mapper=self.mapper,
        )

        self.assertEqual(
            transformed["gender_concept_id"].tolist(),
            [8532, 8507, 0, 0, 0, 0],
        )
        self.assertEqual(
            transformed["gender_source_value"].tolist(),
            [str(code) for code in catalog_codes],
        )
        self.assertEqual(len(transformed.columns), 18)
        self.assertEqual(valid["person_id"].tolist(), [1, 2, 3, 4, 5, 6])
        self.assertTrue(report.empty)

    def test_unlisted_numeric_sex_codes_remain_unknown(self) -> None:
        for code in ("0", "1", "2", "999"):
            with self.subTest(code=code):
                result = self.mapper.resolve("sex", code)
                self.assertEqual(result.status, PersonGenderMappingStatus.UNKNOWN)
                self.assertIsNone(result.target_concept_id)

    def test_ambiguous_local_mappings_are_not_selected(self) -> None:
        config = deepcopy(self.config)
        duplicate = dict(config["mappings"][0])
        duplicate["target_concept_id"] = 8532
        config["mappings"].append(duplicate)

        mapper = self._mapper_from_config(config)

        result = mapper.resolve("geschlecht", "M")
        self.assertEqual(result.status, PersonGenderMappingStatus.AMBIGUOUS)
        self.assertIsNone(result.target_concept_id)
        self.assertEqual(
            mapper.registry.resolve("ORBIS.natperson.geschlecht", "M").status,
            LocalMappingStatus.AMBIGUOUS,
        )

    def test_conflicts_are_detected_only_when_both_values_have_reviewed_mappings(self) -> None:
        source = pd.DataFrame(
            {
                "geschlecht": ["M", "W", "M", "M"],
                "sex": ["13061", "W", "999", "13063"],
            }
        )

        self.assertEqual(find_gender_conflict_positions(source, self.mapper), {0, 3})
        metrics = summarize_person_gender_mapping(source, self.mapper)
        self.assertEqual(metrics["gender_conflicts"], 2)
        self.assertEqual(metrics["gender_unknown_values"], 1)
        self.assertNotIn("geschlecht", repr(metrics))

    def test_transformer_and_validator_reject_conflicting_mapped_fields(self) -> None:
        source = pd.DataFrame(
            {
                "persnr": ["1"],
                "gebdat": ["1980-01-01"],
                "geschlecht": ["M"],
                "sex": [13061],
            }
        )

        transformed = transform_person(source, gender_mapper=self.mapper)
        valid, report = validate_person_records(
            source,
            transformed,
            as_of_date=date(2020, 1, 1),
            gender_mapper=self.mapper,
        )

        self.assertEqual(transformed["gender_concept_id"].tolist(), [0])
        self.assertTrue(valid.empty)
        self.assertEqual(
            report["quality_issues"].tolist(),
            ["conflicting gender source fields"],
        )

    def test_target_concepts_are_validated_against_synthetic_vocabulary(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        concept = Table(
            "concept",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_name", String, nullable=False),
            Column("domain_id", String, nullable=False),
            Column("vocabulary_id", String, nullable=False),
            Column("concept_code", String, nullable=False),
            Column("standard_concept", String),
            Column("valid_start_date", Date, nullable=False),
            Column("valid_end_date", Date, nullable=False),
            Column("invalid_reason", String),
            schema="main",
        )
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(
                concept.insert(),
                [
                    {
                        "concept_id": 8507,
                        "concept_name": "MALE",
                        "domain_id": "Gender",
                        "vocabulary_id": "Gender",
                        "concept_code": "M",
                        "standard_concept": "S",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                    },
                    {
                        "concept_id": 8532,
                        "concept_name": "FEMALE",
                        "domain_id": "Gender",
                        "vocabulary_id": "Gender",
                        "concept_code": "F",
                        "standard_concept": "S",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                    },
                ],
            )
        try:
            lookup = ConceptLookup(VocabularyRepository(engine, schema="main"))
            self.assertEqual(
                self.mapper.validate_targets(lookup),
                {
                    "gender_target_concepts_checked": 2,
                    "gender_target_concepts_validated": 2,
                },
            )
        finally:
            engine.dispose()

    def test_invalid_target_metadata_fails_validation(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        metadata = MetaData()
        concept = Table(
            "concept",
            metadata,
            Column("concept_id", Integer, primary_key=True),
            Column("concept_name", String, nullable=False),
            Column("domain_id", String, nullable=False),
            Column("vocabulary_id", String, nullable=False),
            Column("concept_code", String, nullable=False),
            Column("standard_concept", String),
            Column("valid_start_date", Date, nullable=False),
            Column("valid_end_date", Date, nullable=False),
            Column("invalid_reason", String),
            schema="main",
        )
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(
                concept.insert(),
                [
                    {
                        "concept_id": 8507,
                        "concept_name": "MALE",
                        "domain_id": "Condition",
                        "vocabulary_id": "Gender",
                        "concept_code": "M",
                        "standard_concept": "S",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                    },
                    {
                        "concept_id": 8532,
                        "concept_name": "FEMALE",
                        "domain_id": "Gender",
                        "vocabulary_id": "Gender",
                        "concept_code": "F",
                        "standard_concept": "S",
                        "valid_start_date": date(1970, 1, 1),
                        "valid_end_date": date(2099, 12, 31),
                    },
                ],
            )
        try:
            lookup = ConceptLookup(VocabularyRepository(engine, schema="main"))
            with self.assertRaisesRegex(ValueError, "8507"):
                self.mapper.validate_targets(lookup)
        finally:
            engine.dispose()


class LocalMappingRecordFactoryTests(unittest.TestCase):
    def test_from_records_uses_the_same_approval_validation_as_json(self) -> None:
        with _CONFIG_PATH.open(encoding="utf-8") as config_file:
            config = json.load(config_file)
        registry = LocalMappingRegistry.from_records(config["mappings"])
        self.assertEqual(
            registry.resolve("ORBIS.natperson.geschlecht", "M").status,
            LocalMappingStatus.APPROVED,
        )


if __name__ == "__main__":
    unittest.main()
