# AGENTS.md

Python ETL: ORBIS KIS (PostgreSQL schema `orbis`) -> OMOP CDM v5.4 (schema `dev_omop`).
Three per-table pipelines (PERSON, VISIT_OCCURRENCE, VISIT_DETAIL prototype) + CARE_SITE as an
installed identity mapping + a shared vocabulary/mapping engine in `shared/vocabulary/`.
CONDITION_OCCURRENCE is analysis-only (see below).

No package metadata (no pyproject/setup.py). Run everything from the repo root; imports are
top-level (`config`, `shared`, `extract`, `transform`, `validation`, `load`, `reporting`, `metadata`).

## Commands

PowerShell, repo `.venv` (Python 3.14). Continuation is a backtick, not `&&`.

```powershell
python -m pip install -r requirements-dev.txt        # requirements-dev.txt pulls in requirements.txt
python -m pytest tests                               # 527 passed, 11 skipped (as of 21.12.2026)
python -m unittest discover -s tests                 # 527 OK (never sees the 11 postgres tests)
python -m pytest tests\test_visit_detail_pipeline.py -v
python -m unittest tests.test_visit_detail_pipeline -v
python -m pytest tests -k dagger -v                  # one test by keyword
```

Read-only checks against the real schemas (every one of these connects):

```powershell
python run_all_postgres_etl.py --row-limit 5                    # 3 pipelines, one engine, cannot write
python run_single_patient_end_to_end.py --candidate-scan-limit 5 `
  --care-site-rule station_then_department                      # one record through the whole chain
python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 50
python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5
python run_vocabulary_validation.py                             # --schema optional
python run_care_site_reconciliation.py                          # exit 0 aligned / 2 attention / 1 error
python run_care_site_reconciliation.py --mapping-report
python run_condition_occurrence_readiness.py --scope population # aggregates only, cannot write
python run_condition_occurrence_readiness.py --scope sample --person-limit 15
```

- Always `python -m pytest` / `python -m unittest`. Bare `pytest` cannot import the top-level
  packages (`tests/` has no `__init__.py`, `pytest.ini` sets no `testpaths`/`addopts`) and dies with
  dozens of collection errors. Same reason: always run from the repo root.
- Bare `python -m pytest` (no path) additionally collects root `test_orbis.py`, which is not a test:
  it calls `load_settings()` and runs `COUNT(*)` scans on real ORBIS tables at import time.
- No linter, formatter, typechecker, CI, or git hooks exist. Do not add or run any.

## Database safety (read before touching any runner)

`.env` (gitignored, present in this working tree) points at a **real ORBIS datalake**.
`config/settings.py::load_settings()` always loads `<repo>/.env` and raises unless `DB_HOST`,
`DB_USER`, `DB_PASSWORD` are set; `SOURCE_SCHEMA`/`TARGET_SCHEMA` default to `orbis`/`dev_omop`,
`METADATA_EXPORT_PATH` to `metadata/orbis_metadata.csv`. `.env.example` lists the variables.
Only `run_vocabulary_validation.py` accepts `--schema` (defaults to `TARGET_SCHEMA`).

- **Aggregate runs never write.** In every postgres runner the INSERT is reachable only from the
  single-record branch. Writes need `--execute` AND `--authorize-single-patient-load` /
  `--authorize-single-visit-load` / `--authorize-single-visit-detail-load`, exactly one explicit
  `--person-id` / `--visit-id` / `--visit-detail-id`, and `--row-limit 1`. PERSON additionally needs
  `--selection-mode missing-in-omop`; VISIT refuses `--selection-mode all` with `--visit-id`. The
  single-record path hard-codes `row_limit=1` and aborts unless exactly one valid, non-rejected source
  row remains. Review the aggregate dry-run first. Never relax these guards.
- `run_person_load.py` is a separate write path: `--execute` alone inserts a PERSON CSV (default
  `data/output/person.csv`) into the target schema with **no** per-record authorization flag.
  Never use `--execute` with it against the datalake.
- Loaders default to dry-run (`execute=False`), are idempotent, and treat an existing target ID as an
  ID conflict — never as proof of identity, never an update/overwrite.
- New runner code creates its engine via `shared/db_engine.database_engine(settings)` (context
  manager, always disposes) instead of `create_database_engine`. One engine = one pool, not one
  transaction; loaders keep their own transaction.
- New read paths use `extract/postgres_utils.read_only_connection` (`SET TRANSACTION READ ONLY`) plus
  `fetch_dataframe` with `--row-limit` (`DEFAULT_POSTGRES_ROW_LIMIT = 50`).
- Aggregate-only output is policy: no patient identifiers, source codes or row values in logs,
  quality reports, commits or docs. CSV quality reports carry a `dq_report_section` column
  (`summary` / `record`) — filter on it instead of printing record rows.
- 11 opt-in PostgreSQL integration tests live in `tests/test_person_csv_loader_postgres.py`, marked
  `postgres_integration`. They skip unless BOTH `PERSON_LOADER_POSTGRES_INTEGRATION=1` and
  `PERSON_LOADER_TEST_DATABASE_URL` are set, and they create/drop a random `person_loader_test_<id>`
  schema. Never point that URL at a real database.

Name traps: `run_person_etl.py` exports source-schema metadata — it is not the PERSON ETL;
`run_person_load.py` loads a PERSON *CSV*; `run_all_postgres_etl.py` is a read-only readiness check
with no write path at all; the real pipeline runners are `run_person_postgres_etl.py` and
`run_visit_occurrence_postgres_etl.py`.

`run_person_etl.py`, `run_orbis_catalog_discovery.py` and `run_vocabulary_discovery.py` have **no
argparse**: `--help` is ignored and the script runs (and connects). Do not probe them with `--help`.
Only `run_person_csv_etl.py` and `run_visit_occurrence_csv_etl.py` are DB-free — experiment there.
`data/input`, `data/output`, `metadata/*.csv` and all `*.csv` are gitignored, so sample CSVs may be
absent on a fresh clone; tests do not depend on them.

## Mapping discipline (the repo's core rule)

- Never invent or infer a clinical mapping. Unmapped / ambiguous / unapproved -> `concept_id` 0 or
  null with status `PENDING_REVIEW`. Exact keys only; no label or text similarity; never pick one of
  several standard targets.
- Two paths stay separate by design: the resolver/registry engine (`shared/vocabulary/`,
  `shared/visit_*_mapping.py`, `shared/care_site_mapping.py`, `shared/condition_mapping_analysis.py`)
  only **reports** what it can resolve. The concepts a loader may write come from the approval gate
  (`validation/visit_detail_validation.ApprovedVisitDetailConcepts`, `shared/visit_occurrence_mapping
  .resolve_approved_visit_concept_rules`, the transformer's own approved mappings). Never wire the
  resolver into a transformation.
- Only a named reviewer who signs the relevant dossier may set `approval_status` / `reviewed_by` /
  ISO `reviewed_at` / `decided_by` / `decided_at`. An agent must never write or widen a reviewer
  identity, a review date, a decision or a signature — in `mappings/*.json` or in any
  `docs/*_approval_record.md`. A pending mapping is never auto-approved; a decision record is
  scope-bound (`decision_scope` + `scope_limitation`) and grants nothing else.
- `mappings/*.json` entries need `approval_status`, `provenance` and (for approved) reviewer fields;
  `LocalMappingRegistry` enforces this and flags ambiguity. Config validators refuse bad states at load
  time: `shared/vocabulary/visit_detail_contract.py` (unknown catalog, `verified` binding without a
  code field or provenance, pending candidate carrying a `target_concept_id`),
  `shared/vocabulary/care_site_contract.py` (`default_rule` not covered by its recorded decision, a
  `column_defaults` value other than 0 while `approval.status` is pending, a prepared change claiming
  execution authority).
- Concept ids must not be module constants. `INPATIENT_VISIT_CONCEPT_ID`, `OUTPATIENT_VISIT_CONCEPT_ID`,
  `VISIT_TYPE_CONCEPT_ID`, `INPATIENT_STATUS_ID`, `OUTPATIENT_STATUS_ID` are gone and must not come
  back; every path building VISIT candidates passes `rules` explicitly (`transform_visit_occurrence`
  and `validate_visit_occurrence` take `rules=None` and then apply **no** concept). The reviewed
  11-over-1 precedence lives in `concept_roles.visit_concept_id.precedence`.
- Catalog bindings are per source field, never per catalog, and a binding is not a clinical approval.
  Current state (machine-checked by `tests/test_catalog_binding_consolidation.py`): `natperson.sex` ->
  13060 **pending** (no `catalog_binding` block; the gender value mappings 13061->8532 / 13062->8507
  are approved and must keep `reviewed_by: "user-provided"`); `fall_status.fallstatus` -> 85656
  **verified** (`lid`), and its 11->9201 / 1->9202 are approved; `fall_aufenthalt.movementtype` ->
  12511 **verified** (`dbuid`); `fall_aufenthalt.staytypeid` -> 85656 **pending** — do not promote it,
  because 85656 is already bound to `fallstatus` and technical coverage is never confirmation.
- `run_orbis_catalog_discovery.py` reports two confirmed fields as `pending_review` because discovery
  accepts only an in-database column declaration as proof. Do not revert a mapping file from a
  discovery report.
- `mappings/visit_detail_mapping.json` also carries an inert `approval_proposal` block (dossier
  record). It sits outside the four keys the engine reads and its `applied_to_transformation` /
  `consumed_by_resolver` must **stay** false — it documents a decision, it never supplies a concept.
- Approved records pin `vocabulary_version` to the measured installed strings (`Visit 20211216`,
  `Type Concept 20260202`); the code compares them against the installed vocabulary, so a silent
  change breaks the run. A pin is not a clinical approval and must not be cited as one.
- Deliberately pending, do not "fix": `config/falltyp_rules.yaml` is PROPOSED and imported by no
  runner (only `shared/falltyp_rules.py` and `reporting/falltyp_rule_report.py`); its comparison
  numbers are synthetic fixtures, not measurements.

## Architecture that is not obvious from filenames

- `extract/` (SQL -> DataFrame) -> `transform/` (candidate rows) -> `validation/` (column contract +
  guards) -> `load/` (dry-run/execute) -> `reporting/` (aggregate reports). `shared/` holds the
  mapping engines; `config/` holds settings + `database.py`; `metadata/` reads exported ORBIS
  metadata (gitignored CSV).
- Column contracts are the source of truth — change them there, never in a runner:
  `validation/person_validation.OMOP_PERSON_COLUMNS` (18),
  `validation/visit_occurrence_validation.OMOP_VISIT_OCCURRENCE_COLUMNS` (17),
  `validation/visit_detail_validation.OMOP_VISIT_DETAIL_COLUMNS` (19),
  `validation/care_site_validation.OMOP_CARE_SITE_COLUMNS` (6, installed shape — no
  `organization_id`, so it deviates from CDM v5.4).
  `person_validation.REQUIRED_PERSON_COLUMNS` is only the 5 required non-null IDs, not the contract.
- Identifiers normalize to signed 32-bit ints via `shared/person_identifier.py` (leading zeros are
  padding); original text goes to `*_source_value`; whole duplicate-ID groups are rejected. Dates
  parse day-first (`31.12.1980`); never impute a missing birth or discharge date.
- `--care-site-rule` (`none` / `station` / `department` / `station_then_department`, default
  `station_then_department` = decision CS-D2) exists in `run_visit_detail_postgres_etl.py`,
  `run_all_postgres_etl.py` and `run_single_patient_end_to_end.py`. `CARE_SITE_RULE_DEFAULT` in
  `transform/visit_detail_transform.py` must equal the config default (both sides refuse a mismatch).
  VISIT_OCCURRENCE resolves its case unit separately via `shared/visit_care_site_resolution.py` +
  `transform/visit_occurrence_care_site.py` and `transform_visit_occurrence(...,
  care_site_assignments=...)`; without assignments every visit keeps `_care_site_state =
  case_units_not_extracted` and a null `care_site_id`.
- `--mapping-mode` defaults differ per runner and are load-bearing:
  `run_visit_occurrence_postgres_etl.py` -> **approved** (`resolve_visit_mapping_mode(None)`),
  `run_visit_detail_postgres_etl.py` and `run_single_patient_end_to_end.py` -> **shadow**.
  `--mapping-shadow` is always aggregate-only and is rejected together with `--execute`, a record id,
  or `--mapping-mode approved`. The VISIT_DETAIL write path needs the approved concept pair either from
  all five `--approved-*` flags or from `--mapping-mode approved`; without one of them
  `run_visit_detail_single_load` refuses. The chain runners build parent visits, so the VISIT_DETAIL
  runner resolves the VISIT rules on every run and exits 1 if that approval is revoked.
- Tests are `unittest.TestCase` over synthetic fixtures and in-memory SQLite; they must pass without
  `.env`, network or a real database and must never touch `dev_omop` — so never call `load_settings()`
  from a test. Helper modules are deliberately not named `test_*` so both runners can import them:
  `tests/synthetic_visit_rules.py`, `tests/synthetic_condition_db.py`,
  `tests/condition_rule_examples.py`. Some tests read the shipped `mappings/*.json` and the approval
  dossiers, so editing a mapping file or a dossier changes the suite; approved-mode behaviour is
  instead tested by injecting a synthetic config (`resolve_approved_visit_detail_concepts(...,
  config=..., concept_lookup=...)`, `resolve_approved_visit_concept_rules(...)`), never by editing a
  shipped file.

## Table status and where the details live

`docs/etl_progress.md` (German, dated `Stand:` log) and `docs/README_technical.md` are the running
record; keep "verified" separate from "pending review". Standalone numbers in `README.md` go stale —
trust command output over any doc. An agent may add measured evidence to a dossier but never a
signature, reviewer or date.

- **PERSON** — implemented, one real record loaded and verified. `sex` catalog binding stays pending.
- **VISIT_OCCURRENCE** — technically complete for the approved scope (completed cases `falltyp = 2`
  classified through catalog 85656 lid 11 -> 9201 and lid 1 -> 9202, type concept 32817, all from the
  registry; other lids stay unclassified and are never loaded). Dossier:
  `docs/visit_occurrence_concept_approval_record.md`.
- **VISIT_DETAIL** — prototype, concept pair 9201/32817 approved as decision A of
  `docs/visit_detail_concept_approval_record.md`, scope-bound to `movementtype = 157114 AND
  staytypeid = 11`; never broaden that scope or narrow the concept from a ward name.
  `load/visit_detail_load.py` is verified only by synthetic SQLite tests and has never run against
  `dev_omop`; the parent visit must already exist in target `VISIT_OCCURRENCE`. Unexplained: target
  `visit_detail` already holds one row (id 10518) — clarify its provenance before any further load.
- **CARE_SITE** — installed table is an identity map of `orbis.orgaebene` (9,838 rows,
  `place_of_service_concept_id` / `location_id` NULL in every row). **There must be no CARE_SITE
  loader or insert path** (`tests/test_care_site_mapping.py` asserts it stays absent);
  `run_care_site_reconciliation.py` is the required check. Identity mapping ≠ terminological mapping:
  `mappings/care_site_mapping.json` keeps `approval.status` pending, `mappings` empty and
  `terminology_activatable` false even though CS-D1 … CS-D9 are recorded. All nine decisions and the
  CS-D8 `NULL -> 0` update (never runnable from this repo) are in
  `docs/care_site_mapping_approval_record.md`.
- **CONDITION_OCCURRENCE** — analysis and a decision proposal only: no transformer, validator, loader,
  column contract or `mappings/condition_occurrence_mapping.json` (that file **must stay absent**, and
  a test asserts it) until a named reviewer answers CD-D1 … CD-D12. Chain:
  `diagnosen` (`diagnr` + `diagtypid`, where `diagtypid` is catalog **and** ICD-10-GM version, so a
  code is never meaningful without it) -> `fall_diagnosen` (has **no date column**) ->
  `fall_diag_arten` (carries `feststdatum`, `hauptneben`, `diagartid`, `stornoartid`). Read-only tooling:
  `run_condition_occurrence_readiness.py` (no `--execute`, no authorization, no record id) with
  `extract/condition_occurrence_postgres_extract.py`, `shared/condition_mapping_analysis.py`,
  `reporting/condition_report.py`. Hard limits an agent must not raise: the sample scope is capped at
  **100 persons** (`MAX_PERSON_LIMIT` / `validate_person_limit`, never clamped) and per-code
  resolution at `--max-resolved-codes` (default 200), checked **before** the first vocabulary read —
  one vocabulary read against `dev_omop` costs 0.6–1.3 s (≈ 3 s per resolved code). Use
  `--scope population` for class-level numbers instead of lifting the caps.
  `docs/condition_concept_approval_record.md` §8 states the twelve confirmable rule texts, §9 the
  test-only rule demonstration, §10 the per-decision confirmation table; §6 and §10 stay **empty** —
  an agent must never fill them. `tests/condition_rule_examples.py` must not move into `transform/`.
  Never treat a `mapped_unique_standard_target` count as an approval.
