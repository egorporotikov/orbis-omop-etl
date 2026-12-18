# AGENTS.md

Python ETL: ORBIS KIS (PostgreSQL schema `orbis`) -> OMOP CDM v5.4 (schema `dev_omop`).
Three independent per-table pipelines (PERSON, VISIT_OCCURRENCE, VISIT_DETAIL prototype)
plus a shared vocabulary/mapping engine under `shared/vocabulary/`.

No package metadata (no pyproject/setup.py). Run everything from the repo root; imports are
top-level (`config`, `shared`, `extract`, `transform`, `validation`, `load`, `reporting`).

## Commands

PowerShell (repo `.venv`, Python 3.14). Commands use backtick continuation, not `&&`.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests                                # 309 passed, 11 skipped
python -m unittest discover -s tests -v               # 309 (does NOT see the 11 postgres tests)
python -m pytest tests\test_visit_detail_pipeline.py -v
python -m unittest tests.test_visit_detail_pipeline -v

# read-only checks against the real schemas (all of these connect; see Database safety)
python run_all_postgres_etl.py --row-limit 5          # all 3 pipelines, one engine, cannot write
python run_single_patient_end_to_end.py --candidate-scan-limit 5 `
  --care-site-rule station_then_department            # one record through the whole chain
python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 50   # read-only mapping report
python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5   # read-only mapping report
python run_vocabulary_validation.py                   # no args; concept + vocabulary spot check
python run_care_site_reconciliation.py                # exit 0 aligned, 2 needs attention, 1 error
```

- Always use `python -m pytest` / `python -m unittest`, never bare `pytest`. `tests/` has no
  `__init__.py` and there is no `conftest.py`, so a bare `pytest tests` dies with 28 collection errors
  (`ModuleNotFoundError: No module named 'extract'`). Same reason every command runs from the repo root.
- Bare `python -m pytest` (no path) also collects root `test_orbis.py`, which is not a test: it reads
  `.env` and opens a real connection at import time.
- `run_all_postgres_etl.py` runs PERSON -> VISIT_OCCURRENCE -> VISIT_DETAIL aggregate paths
  against one engine (`shared/db_engine.database_engine`). It has no `--execute`, no
  authorization flag and no record-id flag, so it cannot write; stages never fail fast
  (exit 1 only after all selected stages ran). Per-record dry-runs and guarded loads stay
  in the individual runners.
- `run_visit_detail_postgres_etl.py --mapping-shadow` is the read-only mapping report for the
  shared vocabulary engine (`shared/visit_detail_mapping.py` +
  `shared/vocabulary/visit_detail_contract.py` + `mappings/visit_detail_mapping.json`). It
  observes transformed candidates through `shadow_observer` and applies nothing; the flag is
  rejected with `--execute` and with `--visit-detail-id`. Aggregate-only output.
- `run_visit_occurrence_postgres_etl.py --mapping-shadow` is the same read-only report for the VISIT
  concept mapping (`shared/visit_occurrence_mapping.py` `compare_visit_mapping_shadow` +
  `create_visit_catalog_resolver` + `validate_visit_target_concepts`). It is aggregate-only and is
  rejected with `--execute`, `--authorize-single-visit-load` and `--visit-id`; nothing is applied.
- `run_single_patient_end_to_end.py` is the read-only single-patient chain check (PERSON ->
  VISIT_OCCURRENCE -> VISIT_DETAIL -> CARE_SITE, 9 fixed stages, one candidate). Like
  `run_all_postgres_etl.py` it has no `--execute`, no authorization flag and no record-id flag,
  so it cannot write; blocked stages exit 0 and only failures exit 1. `--candidate-mode`
  (`auto` / `reuse-existing-parent` / `chain-ready`) filters in SQL, not after fetching. Only
  `--selection-file` writes identifiers and only inside the gitignored `data/output`.
- The 11 PostgreSQL integration tests are pytest functions in
  `tests/test_person_csv_loader_postgres.py`, marked `postgres_integration` (see `pytest.ini`).
  They skip unless BOTH `PERSON_LOADER_POSTGRES_INTEGRATION=1` and
  `PERSON_LOADER_TEST_DATABASE_URL` are set; they create/drop a random
  `person_loader_test_<id>` schema. Never point that URL at a real DB.
- No linter, formatter, typechecker, CI, or git hooks are configured. Do not add or run any.

## Database safety (read before touching runners)

`.env` (gitignored, present in this working tree) points at a **real ORBIS datalake**.
`config/settings.py::load_settings()` always loads `<repo>/.env` and raises unless `DB_HOST`,
`DB_USER` and `DB_PASSWORD` are set; the schemas come only from `SOURCE_SCHEMA` / `TARGET_SCHEMA`
(`.env.example` lists the variables) — **no runner accepts a `--schema` flag**.

Everything in the repo root except the two CSV runners opens a connection: `run_all_postgres_etl.py`,
`run_care_site_reconciliation.py`, `run_cross_table_validation.py`, `run_orbis_catalog_discovery.py`,
`run_person_etl.py`, `run_person_load.py`, `run_person_postgres_etl.py`,
`run_single_patient_end_to_end.py`, `run_visit_detail_postgres_etl.py`,
`run_visit_occurrence_postgres_etl.py`, `run_vocabulary_discovery.py`,
`run_vocabulary_validation.py` and `test_orbis.py`. Only `run_person_csv_etl.py` and
`run_visit_occurrence_csv_etl.py` are DB-free — experiment there.

Name traps: `run_person_etl.py` only exports source-schema metadata (it is not the PERSON ETL);
`run_person_load.py` loads a PERSON *CSV* into PostgreSQL; `run_all_postgres_etl.py` is a
read-only readiness check with no write path at all; the real pipeline runners are
`run_person_postgres_etl.py` and `run_visit_occurrence_postgres_etl.py`.

- **Aggregate runs never write.** In every postgres runner the INSERT is reachable only from the
  single-record branch (`--person-id` / `--visit-id` / `--visit-detail-id`).
- `run_person_load.py` is a second, separate write path: it inserts a PERSON CSV (default
  `data/output/person.csv`) into the target schema as soon as `--execute` is given, with **no**
  per-record authorization flag. Never use `--execute` with it against the datalake.
- New runner code creates its engine through `shared/db_engine.database_engine(settings)`
  (context manager, always disposes) instead of calling `create_database_engine` directly.
  One engine means one pool, not one transaction: loaders keep their own transaction.
- New read paths must use `extract/postgres_utils.read_only_connection`
  (`SET TRANSACTION READ ONLY`) and `fetch_dataframe` with `--row-limit` (default 50).
- Writes require `--execute` AND `--authorize-single-patient-load` / `--authorize-single-visit-load`
  / `--authorize-single-visit-detail-load`, exactly one explicit `--person-id` / `--visit-id` /
  `--visit-detail-id`, `--row-limit 1`, and for PERSON `--selection-mode missing-in-omop` (VISIT
  refuses `--selection-mode all` together with `--visit-id`). The single-record path hard-codes
  `row_limit=1` and aborts unless exactly one valid, non-rejected source row remains. Review the
  aggregate dry-run first. Never relax these guards.
- Loaders default to dry-run (`execute=False`), are idempotent, and treat an existing target ID as
  an ID conflict — never as proof of the same record, and never an update/overwrite.
- Aggregate-only output is policy: no patient identifiers, source codes, or row values in logs,
  quality reports, commits, or docs. CSV quality reports add a `dq_report_section` column whose
  values are `summary` / `record` — filter on it instead of printing record rows.

## Mapping discipline (the repo's core rule)

- Never invent or infer a clinical mapping. Unmapped/ambiguous/unapproved -> `concept_id` 0 or null
  with status `PENDING_REVIEW`; nothing is auto-approved. Exact keys only; no label or text similarity.
- Two separate paths, by design: the resolver/registry engine (`shared/vocabulary/`, `shared/visit_*_mapping.py`)
  only *reports* what it can resolve, while the concepts a loader may write come from the approval gate
  (`validation/visit_detail_validation.ApprovedVisitDetailConcepts` and the transformer's own approved
  mappings). Never wire the resolver into a transformation.
- `mappings/*.json` entries need `approval_status`, `provenance`, and (for approved) `reviewed_by` +
  ISO `reviewed_at`; `LocalMappingRegistry` enforces this and flags ambiguity.
- `shared/vocabulary/visit_detail_contract.py` is the strict validator for the VISIT_DETAIL config:
  it raises on an unknown catalog, on a `verified` binding missing a code field or provenance, and on a
  pending candidate that carries a `target_concept_id`. Unknown top-level keys are preserved but never
  read — the engine only consumes `source_fields`, `mappings`, `pending_target_candidates` and
  `concept_roles`.
- Deliberately pending, do not "fix": `mappings/visit_occurrence_mapping.json` records 1->9202 and
  11->9201 as pending clinical candidates that do not drive transformation (no `reviewed_by` /
  `reviewed_at` exists — never invent one), and concept `vocabulary_version` is `UNVERIFIED`.
  `config/falltyp_rules.yaml` is PROPOSED and wired into no runner; its comparison numbers are
  synthetic fixtures, not measurements. The `--mapping-shadow` runs of the two VISIT runners are the
  opposite: live read-only aggregate measurements, reported as such.
- Catalog bindings are per source field, never per catalog, and a binding is not a clinical approval.
  Consolidated state, machine-checked by `tests/test_catalog_binding_consolidation.py`:
  - `ORBIS.natperson.sex` -> catalog 13060: **pending**. Technically validated (100% `dbuid`, 0%
    `lid`), but the config has no `catalog_binding` block at all, so nothing is resolver-bound; the
    gender *value* mappings (13061->8532, 13062->8507, M/W) are approved with
    `reviewed_by: "user-provided"` and must keep that metadata.
  - `ORBIS.fall_status.fallstatus` -> catalog 85656: **verified**, `lid` as input and mapping key,
    project-user confirmed 2026-12-18; 1->9202 and 11->9201 stay `pending` clinically.
  - `ORBIS.fall_aufenthalt.movementtype` -> catalog 12511: **verified**, `dbuid` as input and mapping
    key, project-user confirmed 2026-12-18 (100% `dbuid`, 0% `lid`, catalog-unique).
  - `ORBIS.fall_aufenthalt.staytypeid` -> catalog 85656: **pending** (`lid` input,
    `mapping_code_field` null). Technically validated and corroborated row-for-row by
    `medicalcasestate` through `dbuid`, but source-owner confirmation is outstanding and 85656 is
    already bound to `fallstatus`; technical coverage is never treated as confirmation.
- `mappings/visit_detail_mapping.json` keeps `visit_detail_concept_id` unapproved: candidates carry
  `target_concept_id: null` on purpose (roadmap F1) and the only mapping record is the pending
  `visit_detail_type_concept_id` candidate 32817 with no reviewer. A verified binding only lets the
  resolver reach the registry, where it stops at `reviewed_local_mapping_not_found`.
  `shared/visit_detail_mapping.py`'s approval adapter must stay `activatable: false` for the shipped
  config (4 blockers) — never add a reviewer, pin a `vocabulary_version`, or "verify" a binding to
  make it pass. Installed vocabulary versions are measured and documented (`Visit 20211216`,
  `Type Concept 20260202`, `Gender` version NULL) but stay `UNVERIFIED` in config until a reviewer
  pins them.
- `mappings/visit_detail_mapping.json` also carries `approval_proposal` (record `VD-APPR-2026-12-18`,
  documented in `docs/visit_detail_concept_approval_record.md`): the proposed pair
  `visit_detail_concept_id = 9201` / `visit_detail_type_concept_id = 32817` plus evidence. It is a
  proposal, never a mapping — it lives outside `source_fields`, `mappings`,
  `pending_target_candidates` and `concept_roles` (the only keys the engine reads), so it must stay
  `status: pending_clinical_approval` with `decided_by` / `decided_at` / `decision` null and must not
  be used to fill a reviewer identity, to pin a version, or to set `target_concept_id`. Only a named
  reviewer who signs the dossier may change that, by editing the mapping records themselves.
  `tests/test_visit_detail_readiness.py` pins this state.
- `run_orbis_catalog_discovery.py` still reports the two confirmed fields as `pending_review`:
  automated discovery accepts only an in-database column declaration as proof and these
  confirmations came from the project user. Do not revert a mapping file from a discovery report.

## Data conventions

- Identifiers normalize to signed 32-bit ints via `shared/person_identifier.py` (leading zeros are
  padding); original text goes to `*_source_value`. Whole duplicate-ID groups are rejected.
- Dates parse day-first (`31.12.1980`). Never impute missing birth or discharge dates; a null
  `visit_end_date` is `pending_review` and the loader rejects it.
- Column contracts are the source of truth — change them here, not in runners:
  `validation/person_validation.OMOP_PERSON_COLUMNS` (18),
  `validation/visit_occurrence_validation.OMOP_VISIT_OCCURRENCE_COLUMNS` (17),
  `validation/visit_detail_validation.OMOP_VISIT_DETAIL_COLUMNS` (19),
  `validation/care_site_validation.OMOP_CARE_SITE_COLUMNS` (6, installed target shape).
  Note `person_validation.REQUIRED_PERSON_COLUMNS` is only the 5 required non-null IDs, not the
  column contract.
- `load/visit_detail_load.py` exists (added 18.12.2026) but is verified only by synthetic SQLite
  tests; it has never run against `dev_omop`. It requires the parent `visit_occurrence_id` to exist
  in target `VISIT_OCCURRENCE`, so the parent visit must be loaded before its details. The prototype
  still rebuilds parents in memory rather than reading `dev_omop.visit_occurrence`.
- VISIT_DETAIL writes additionally need a reviewer-supplied concept pair:
  `--approved-detail-concept-id`, `--approved-detail-type-concept-id`, `--approved-by`,
  `--approved-at`, `--approved-provenance` (all five, never inferred). Without them nothing is
  load-ready and `run_visit_detail_single_load` refuses to write.
- `run_visit_detail_postgres_etl.py --care-site-rule` (default `none`) selects the orga level that
  fills `care_site_id`: `station`, `department`, or `station_then_department`. Unresolvable or
  negative units stay null instead of inventing a reference, and the loader rejects a non-null
  `care_site_id` that is absent from target `CARE_SITE`.

## CARE_SITE status

`dev_omop.care_site` is already populated (9,838 rows) and matches `orbis.orgaebene` exactly:
`care_site_id` = `oebeneid`, `care_site_name` = `oebenename`, `care_site_source_value` =
`oebenekurz`, with `place_of_service_concept_id` and `location_id` null. `validation/care_site_validation.py`
documents the installed 6-column contract — the installed table has **no** `organization_id`, so it
deviates from CDM v5.4. There is deliberately no CARE_SITE loader or insert path: `load/` must not
grow one until the target content changes, because the reconciliation already proves the target is
complete for the department/station scope. Use `run_care_site_reconciliation.py` (read-only,
aggregate-only) to re-verify; it exits 2 when the scope needs attention.

## Tests

unittest.TestCase classes with synthetic fixtures and in-memory SQLite; they must pass without `.env`,
network, or a real database, and must never touch `dev_omop` — so never call `load_settings()` from a
test. `tests/test_catalog_binding_consolidation.py` and `tests/test_visit_detail_readiness.py` read the
shipped `mappings/*.json` and the approval dossier, so editing a mapping file or that document changes
the test suite.

## Docs

`docs/etl_progress.md` (German, dated `Stand:` status log) and `docs/README_technical.md` are the
running record — update what was actually verified and keep "verified" separate from "pending review".
Standalone status numbers in `README.md` go stale; trust command output over any doc.
`docs/visit_detail_concept_approval_record.md` is the unsigned clinical approval dossier: an agent may
add evidence to it, but must never fill its signature block, its `decided_by` / `decided_at` /
`decision`, or a reviewer identity.

`data/input`, `data/output` and all `*.csv` are gitignored, so sample CSVs may be absent on a fresh
clone; tests do not depend on them.
