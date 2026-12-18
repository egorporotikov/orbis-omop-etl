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
python -m pytest tests                                # 191 passed, 11 skipped
python -m unittest discover -s tests -v               # 191 (does NOT see the 11 postgres tests)
python -m pytest tests\test_visit_detail_pipeline.py -v
python -m unittest tests.test_visit_detail_pipeline -v
```

- Prefer `python -m pytest tests`. Bare `python -m pytest` also collects root `test_orbis.py`,
  which is a live-DB connection script (not a test): it reads `.env` and connects at import time.
- The 11 PostgreSQL integration tests are pytest functions in
  `tests/test_person_csv_loader_postgres.py`, marked `postgres_integration` (see `pytest.ini`).
  They skip unless BOTH `PERSON_LOADER_POSTGRES_INTEGRATION=1` and
  `PERSON_LOADER_TEST_DATABASE_URL` are set; they create/drop a random
  `person_loader_test_<id>` schema. Never point that URL at a real DB.
- No linter, formatter, typechecker, CI, or git hooks are configured. Do not add or run any.

## Database safety (read before touching runners)

`.env` (gitignored) points at a real ORBIS datalake. All `run_*postgres*.py`,
`run_cross_table_validation.py`, `run_care_site_reconciliation.py`, `run_vocabulary_*.py`,
`run_orbis_catalog_discovery.py`
and `test_orbis.py` connect to it. The CSV runners (`run_person_csv_etl.py`,
`run_visit_occurrence_csv_etl.py`) are DB-free — use them to experiment.

Name traps: `run_person_etl.py` only exports source-schema metadata (it is not the PERSON ETL);
`run_person_load.py` loads a PERSON *CSV* into PostgreSQL; the real pipeline runners are
`run_person_postgres_etl.py` and `run_visit_occurrence_postgres_etl.py`.

- New read paths must use `extract/postgres_utils.read_only_connection`
  (`SET TRANSACTION READ ONLY`) and `fetch_dataframe` with `--row-limit` (default 50).
- Writes require `--execute` AND `--authorize-single-patient-load` / `--authorize-single-visit-load`
  / `--authorize-single-visit-detail-load`, exactly one explicit `--person-id` / `--visit-id` /
  `--visit-detail-id`, `--row-limit 1`, and for PERSON
  `--selection-mode missing-in-omop`. The single-record path hard-codes `row_limit=1` and aborts unless
  exactly one valid, non-rejected source row remains. Review the aggregate dry-run first.
  Never relax these guards.
- Loaders default to dry-run (`execute=False`), are idempotent, and treat an existing target ID as
  an ID conflict — never as proof of the same record, and never an update/overwrite.
- Aggregate-only output is policy: no patient identifiers, source codes, or row values in logs,
  quality reports, commits, or docs. The CSV quality reports split summary rows from record rows
  via `dq_report_section`.

## Mapping discipline (the repo's core rule)

- Never invent or infer a clinical mapping. Unmapped/ambiguous/unapproved -> `concept_id` 0 or null
  with status `PENDING_REVIEW`; nothing is auto-approved. Exact keys only; no label or text similarity.
- `mappings/*.json` entries need `approval_status`, `provenance`, and (for approved) `reviewed_by` +
  ISO `reviewed_at`; `LocalMappingRegistry` enforces this and flags ambiguity.
- Deliberately pending, do not "fix": `mappings/visit_occurrence_mapping.json` records 1->9202 and
  11->9201 as pending clinical candidates that do not drive transformation (no `reviewed_by` /
  `reviewed_at` exists — never invent one), and concept `vocabulary_version` is `UNVERIFIED`.
  `config/falltyp_rules.yaml` is PROPOSED and wired into no runner. Shadow-comparison numbers are
  synthetic fixtures, not measurements.
- Catalog 85656 *is* bound: `catalog_binding` is `verified` with `lid` as input and mapping key,
  user-confirmed 2026-12-18 (`dbuid` was excluded by measurement, 0% coverage). Catalogs 13060 and
  12511 are still unbound fields, not field bindings. Note that `run_orbis_catalog_discovery.py`
  still reports 85656 as `pending_review`: automated discovery accepts only an in-database column
  declaration as proof, and this confirmation was external. Do not revert the mapping file from a
  discovery report.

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
network, or a real database, and must never touch `dev_omop`.

## Docs

`docs/etl_progress.md` (German, dated `Stand:` status log) and `docs/README_technical.md` are the
running record — update what was actually verified and keep "verified" separate from "pending review".
Standalone status numbers in `README.md` go stale; trust command output over any doc.

`data/input`, `data/output` and all `*.csv` are gitignored, so sample CSVs may be absent on a fresh
clone; tests do not depend on them.
