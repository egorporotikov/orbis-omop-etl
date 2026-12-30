# AGENTS.md

Python ETL: ORBIS KIS (PostgreSQL schema `orbis`) -> OMOP CDM v5.4 (schema `dev_omop`).
Four pipelines with guarded single-record write paths (PERSON, VISIT_OCCURRENCE, VISIT_DETAIL
prototype, CONDITION_OCCURRENCE) + CARE_SITE as an installed identity mapping (must stay loader-
free) + a shared vocabulary/mapping engine in `shared/vocabulary/`. DEATH is plan-only
(`docs/roadmap_6_tables.md`).

No package metadata (no pyproject/setup.py). Run everything from the repo root; imports are
top-level (`config`, `shared`, `extract`, `transform`, `validation`, `load`, `reporting`, `metadata`).

## Commands

PowerShell, repo `.venv` (Python 3.14.10 — plain `python` must resolve to it; else call
`.venv\Scripts\python.exe`). Continuation is a backtick, not `&&`.

```powershell
python -m pip install -r requirements-dev.txt        # requirements-dev.txt pulls in requirements.txt
python -m pytest tests                               # 820 passed, 15 skipped (11 PERSON + 4 single-patient PG tests, opt-in; re-verified 29.12.2026)
python -m unittest discover -s tests                 # Ran 820, OK (function-form opt-in PG suites are invisible to unittest by design)
python -m pytest tests\test_visit_detail_pipeline.py -v
python -m unittest tests.test_visit_detail_pipeline -v
python -m pytest tests -k dagger -v                  # one test by keyword
```

Read-only checks against the real schemas (every one of these connects):

```powershell
python run_all_postgres_etl.py --row-limit 5                    # 3 pipelines, one engine, cannot write
python run_all_postgres_etl.py --row-limit 5 --mapping-mode approved   # VISIT_DETAIL resolves 9201/32817 from the signed registry; still cannot write
python run_single_patient_end_to_end.py --candidate-scan-limit 5 `
  --care-site-rule station_then_department                      # one record through the whole chain
python run_single_patient_omop_load.py --person-id 478695       # 5-table single-patient dry-run (default; the paired --execute --authorize-single-patient-omop-load write mode needs the owner's named per-patient authorization and HAS run exactly once against dev_omop — first authorized import, 18 rows committed 28.12.2026 for patient 478695; still never bulk)
python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 50
python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5
python run_vocabulary_validation.py                             # --schema optional
python run_care_site_reconciliation.py                          # exit 0 aligned / 2 attention / 1 error
python run_care_site_reconciliation.py --mapping-report
python run_condition_occurrence_readiness.py --scope population # aggregates only, cannot write
python run_condition_occurrence_readiness.py --scope sample --person-limit 15
python run_condition_occurrence_chain.py --person-limit 5            # shadow default, cannot write
python run_condition_occurrence_chain.py --person-limit 5 --mapping-mode approved
python run_condition_occurrence_chain.py --person-limit 100 --structural-only
python run_condition_occurrence_single_load.py --classification-key 15135   # dry-run default, cannot write (key 15132 is already loaded: a repeat dry-run measures existing_id_conflicts=1)
python run_condition_icd_version_comparison.py                        # read-only, aggregates only, cannot write
python run_condition_icd_version_comparison.py --versions 39,40,41,42 --report-csv data/output\icd_version_comparison.csv
python run_cross_table_validation.py --row-limit 50               # PERSON<->VISIT refs + OMOP vocabulary
python validate_single_patient_omop.py --person-id <id>         # read-only post-load validation, one patient,
                                                                # exit 0 aligned / 2 attention / 1 error
python run_multi_patient_omop_benchmark.py --limit 10          # read-only multi-patient benchmark (cap 1000),
                                                                # deterministic cohort, aggregate-only, exit 0
python run_visit_scope_quality_analysis.py --limit 50          # read-only VISIT-scope analysis of the 665 scope pendings
                                                                # (measured against the isolated Docker copy via DB_* env override;
                                                                #  exit 0 only with full reconciliation)
python run_condition_mapping_quality_analysis.py --limit 50    # read-only mapping-quality dossier of the same cohort
                                                                # (~25 min at 50); exit 0 only with matching partition
                                                                # + zero CD-D13 audit findings + zero recompute drift
```

- Always `python -m pytest` / `python -m unittest`. Bare `pytest` cannot import the top-level
  packages (`tests/` has no `__init__.py`, `pytest.ini` sets no `testpaths`/`addopts`) and dies with
  dozens of collection errors. Same reason: always run from the repo root.
- Bare `python -m pytest` (no path) additionally collects root `test_orbis.py`, which is not a test:
  it calls `load_settings()` and runs `COUNT(*)` scans on real ORBIS tables at import time.
- No linter, formatter, typechecker, CI, git hooks, or opencode/cursor config files exist. Do not
  add or run any.
- Long database jobs must run SYNCHRONOUSLY with a generous timeout. Detached `Start-Process`
  launches have been killed and auto-retried by the CLI harness, which double-ran the same
  read-only analysis against the datalake.

## Database safety (read before touching any runner)

`.env` (gitignored, present in this working tree) points at a **real ORBIS datalake**.
`config/settings.py::load_settings()` always loads `<repo>/.env` and raises unless `DB_HOST`,
`DB_USER`, `DB_PASSWORD` are set; `SOURCE_SCHEMA`/`TARGET_SCHEMA` default to `orbis`/`dev_omop`,
`METADATA_EXPORT_PATH` to `metadata/orbis_metadata.csv`. `.env.example` lists the variables.
Only `run_vocabulary_validation.py` accepts `--schema` (defaults to `TARGET_SCHEMA`).
Process-level `DB_*` / `SOURCE_SCHEMA` / `TARGET_SCHEMA` env vars OVERRIDE `.env` (verified by
pointing the read-only analysis runners at a throwaway Docker copy on `127.0.0.1:55434`); use
that only for isolated throwaway databases, never to widen exposure to a real one.

- **Aggregate runs never write.** In every postgres runner the INSERT is reachable only from the
  single-record branch. Writes need `--execute` AND `--authorize-single-patient-load` /
  `--authorize-single-visit-load` / `--authorize-single-visit-detail-load` /
  `--authorize-single-condition-load` / `--authorize-single-patient-omop-load`, exactly one explicit
  `--person-id` / `--visit-id` / `--visit-detail-id` (`--classification-key` for CONDITION, whose
  single-load runner has no `--row-limit` at all), and `--row-limit 1` where that flag exists. PERSON additionally needs
  `--selection-mode missing-in-omop`; VISIT refuses `--selection-mode all` with `--visit-id`. The
  single-record path hard-codes `row_limit=1` and aborts unless exactly one valid, non-rejected source
  row remains. Review the aggregate dry-run first. Never relax these guards.
- `run_single_patient_omop_load.py --execute --authorize-single-patient-omop-load` (built
  28.12.2026; ran exactly ONCE against `dev_omop` — the first authorized single-patient import,
  18 rows committed 28.12.2026 for patient 478695, post-load-validated clean) is the one
  CHAINED write path: it needs both flags as a pair (checked before any DB contact), one `--person-id`,
  then writes all `load_ready` rows parent-first in ONE transaction behind
  `pg_advisory_xact_lock(202612230, person_id)`, with target ids re-read fresh in-transaction.
  It never bulk-loads, never UPDATEs/DELETEs/MERGEs. The work set stays read-phase-classified,
  but PARENT EXISTENCE is re-judged on the fresh in-transaction view after each parent stage:
  a person/visit this transaction inserted earlier promotes its own children in the same run
  (own uncommitted inserts are visible on the same connection; the loaders re-check parents
  there anyway), while every other gate - approval, title gate, CD-D5, dates, CD-D13 - re-runs
  unchanged and keeps blocking. Any conflict raises and rolls the whole patient back.
- `run_person_load.py` is a separate write path: `--execute` alone inserts a PERSON CSV (default
  `data/output/person.csv`) into the target schema with **no** per-record authorization flag.
  Never use `--execute` with it against the datalake.
- Loaders default to dry-run (`execute=False`), are idempotent, and treat an existing target ID as an
  ID conflict — never as proof of identity, never an update/overwrite.
- New runner code creates its engine via `shared/db_engine.database_engine(settings)` (context
  manager, always disposes) instead of `create_database_engine`. One engine = one pool, not one
  transaction; loaders keep their own transaction.
- New read paths use `extract/postgres_utils.read_only_connection` (`SET TRANSACTION READ ONLY`
  plus the connection-local planner hint `SET LOCAL cursor_tuple_fraction = 1.0` — bounded
  results are always fully fetched, so the default server-cursor plan is ~10x slower) plus
  `fetch_dataframe` with `--row-limit` (`DEFAULT_POSTGRES_ROW_LIMIT = 50`). Reflection goes
  through `shared/table_reflection.reflected_table` (cache keyed per Engine + schema + table,
  weak-keyed, no cross-engine/global entries, failed reflections never cached) and per
  `VocabularyRepository` — never add per-call `autoload_with` reflection back. Phase 2A
  (28.12.2026): `read_only_scope(engine)` wraps a whole patient's reads in ONE explicitly
  rolled-back READ ONLY transaction (thread-local, same-engine reuse only, a second engine's
   scope raises); only the benchmark and `run_condition_mapping_quality_analysis.py` open it —
   `run_visit_scope_quality_analysis.py` reuses that runner's `_patient_pass` as its single
   scope opener —
   the WRITE path must never reference
  `read_only_scope` (guard test), and without a scope `read_only_connection` keeps its exact
  per-call-transaction behaviour.
  `fetch_dataframe` executes through a `stream_results` server-side cursor and that option stays on
  the connection — on PostgreSQL an INSERT later on the SAME connection dies with `DECLARE CURSOR
  FOR INSERT`; the single-patient write path's fresh-view reads therefore use plain
  `connection.execute` (patient-scoped, small), never `fetch_dataframe`.
- The source datalake has no index on `orbis.fall.persnr` or `orbis.fall_diag_arten.fall_diagnosenid`
  (multi-million-row scans). Adding DDL is out of scope — DBA recommendation only.
- Aggregate-only output is policy: no patient identifiers, source codes or row values in logs,
  quality reports, commits or docs. CSV quality reports carry a `dq_report_section` column
  (`summary` / `record`) — filter on it instead of printing record rows.
- 11 opt-in PostgreSQL integration tests live in `tests/test_person_csv_loader_postgres.py`, marked
  `postgres_integration`. They skip unless BOTH `PERSON_LOADER_POSTGRES_INTEGRATION=1` and
  `PERSON_LOADER_TEST_DATABASE_URL` are set, and they create/drop a random `person_loader_test_<id>`
  schema. Never point that URL at a real database. 4 more live in
  `tests/test_single_patient_omop_write_postgres.py` (same pattern): they skip unless BOTH
  `SINGLE_PATIENT_WRITE_POSTGRES_INTEGRATION=1` and `SINGLE_PATIENT_WRITE_TEST_DATABASE_URL` are
  set, create/drop a random `sp_write_test_<id>` schema (refuses `orbis`/`dev_omop`), and were
  green on PostgreSQL 17.4 in an isolated throwaway container — never against the datalake.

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
  .resolve_approved_visit_concept_rules`, `shared/condition_occurrence_mapping
  .resolve_approved_condition_concepts` — which verifies the signed registry against the installed
  vocabulary on every approved run and fail-closes on drift —, the transformer's own approved
  mappings). Never wire the resolver into a transformation.
- Only a named reviewer who signs the relevant dossier may set `approval_status` / `reviewed_by` /
  ISO `reviewed_at` / `decided_by` / `decided_at`. An agent must never write or widen a reviewer
  identity, a review date, a decision or a signature — in `mappings/*.json` or in any
  `docs/*_approval_record.md`. An agent may add measured evidence to a dossier but never a
  signature, reviewer or date. A pending mapping is never auto-approved; a decision record is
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
  `organization_id`, so it deviates from CDM v5.4),
  `transform/condition_occurrence_transform.OMOP_CONDITION_OCCURRENCE_COLUMNS` (16, installed shape —
  the CDM **v5.3** form: no `stop_code`, no `verified_status`/`verify_source`, but
  `condition_status_source_value`; ids are INTEGER; a v5.4-only column may never be added).
  `person_validation.REQUIRED_PERSON_COLUMNS` is only the 5 required non-null IDs, not the contract.
- Identifiers normalize to signed 32-bit ints via `shared/person_identifier.py` (leading zeros are
  padding); original text goes to `*_source_value`; whole duplicate-ID groups are rejected. Dates
  parse day-first (`31.12.1980`); never impute a missing birth or discharge date.
- `--care-site-rule` (`none` / `station` / `department` / `station_then_department`, default
  `station_then_department` = decision CS-D2) exists in `run_visit_detail_postgres_etl.py`,
  `run_all_postgres_etl.py`, `run_single_patient_omop_load.py` and `run_single_patient_end_to_end.py`.
  `CARE_SITE_RULE_DEFAULT` in
   `transform/visit_detail_transform.py` must equal the config default (both sides refuse a mismatch).
  VISIT_OCCURRENCE resolves its case unit separately via `shared/visit_care_site_resolution.py` +
  `transform/visit_occurrence_care_site.py` and `transform_visit_occurrence(...,
   care_site_assignments=...)`; without assignments every visit keeps `_care_site_state =
   case_units_not_extracted` and a null `care_site_id`.
- `run_single_patient_omop_load.py` (Option B, 23.12.2026; write mode 28.12.2026) is the FIVE-TABLE
  single-patient runner: one `--person-id`, parent-first PERSON -> VISIT_OCCURRENCE -> VISIT_DETAIL ->
  CONDITION_OCCURRENCE with CARE_SITE reference-only; every candidate lands in exactly one of
  `already_in_target / load_ready / pending / excluded / invalid`; a parent absent at read time is
  `pending`, never "stored", and is only satisfied by the fresh in-transaction view; reuse of the
  shared pipelines is mandatory (no second mapping engine, no CSV loader, no bulk, no
  UPDATE/DELETE/MERGE — guard-scanned). Dry-run is the default and cannot write; the write mode
  (plan `docs/single_patient_omop_load_write_plan.md`, implemented) runs ONE transaction per patient
  through the four guarded loaders via their optional `connection=` adapter argument (loaders
  without it behave exactly as before), takes the patient advisory lock first, re-reads target ids
  in-transaction, refreshes that view and re-derives the remaining work after each parent-stage
  insert (same-transaction parent promotion — only parent existence is re-judged, every other gate
  re-runs unchanged), re-runs CD-D13 with the fresh ids (grandfathering), projects condition frames
  to the 16-column contract, and reports `committed / noop / refused / rolled_back` aggregate-only.
   Bucket truth: a CD-D13 grandfathered candidate whose own id is already in the target counts as
   `already_in_target`, not `excluded` — the grandfathering view stays in the CD-D13 DQ counters.
   Phase 2B read-path reuse (behaviour-identical, guard-tested): one dry-run invocation resolves
   CS-D9 once (run-local `run_state` dict, never a module global) and accepts an optional
   `condition_concepts` DI parameter (the benchmark resolves the approval gate once per run);
   without that parameter the condition stage re-verifies exactly as before, and the write path
   never passes it (guard test on the write source).
  Tests: `tests/test_single_patient_omop_write.py` (12, deliberately FILE-backed SQLite —
  `sqlite:///:memory:` silently rolls the outer transaction back when a nested connection closes)
  and `tests/test_load_connection_adapter.py` (7); fixtures in `tests/single_patient_harness.py`
  (not `test_*`-named so both runners import it).
- `validate_single_patient_omop.py` (post-load validation, 28.12.2026) checks ONE patient source->target
  read-only through the same pipelines; logic lives in `validation/single_patient_omop_validation.py`.
  The blocked list also uses a DEDUP-FREE validator view: a pending/rejected row inside the target is a
  violation even when CD-D13 grandfathering now explains the group; `extra_in_target` means unknown
  provenance only (a planted candidate row is a violation/group finding, never "extra"). Exit
  0 aligned / 2 attention / 1 error; no write SQL or --execute flag (guard-scanned). Tests:
  `tests/test_single_patient_omop_validation.py` (14).
- `run_multi_patient_omop_benchmark.py` (28.12.2026) benchmarks the UNCHANGED dry-run over up to
  `MAX_BENCHMARK_PATIENTS = 1000` patients. Cohort is deterministic and eligibility-gated
  (`ORDER BY person_id LIMIT n` over patients already in target person with a completed case);
  patient-independent gate inputs are resolved once per run and injected via the existing DI
  parameters — behaviour identical, ~41 s/patient instead of minutes. Phase 2A added one
  `read_only_scope` per patient plus the per-engine reflection cache, Phase 2B the once-per-run
  CS-D9 resolution and the once-per-run `condition_concepts` DI (resolved once in
  `build_shared_services`); Phase 2C bundled the condition stage's four source queries into two
  CTE statements (`extract_condition_cases_with_windows`,
  `extract_condition_diagnosis_classifications` — one MATERIALIZED fall scan each, old four
  extractors untouched for chain/readiness); measured 41.1 -> 29.5 -> 27.7 -> 24.0 s mean
  across the same 10-patient cohort with EXACTLY identical bucket counters at every step
  (6403 -> 1995
  statements; 734 business SELECTs unchanged). Aggregate-only logs, no
  write surface, `--limit` hard-capped (never raise it without a new owner decision). Measured
  2/10/50 all green in `docs/multi_patient_benchmark.md`. Tests: `tests/test_multi_patient_benchmark.py` (8),
  `tests/test_phase2b_care_site_and_concept_reuse.py` (7),
  `tests/test_condition_bundle_extract_phase2c.py` (6).
- `run_condition_mapping_quality_analysis.py` (28.12.2026) classifies the pending CONDITION rows of
  the same deterministic cohort and simulates parent-first promotion IN MEMORY. Read-only, no
  `--execute`/authorization/loader import (source-scan guarded). Non-obvious facts:
  the validator's outcome frames carry ONLY the 21 `CONDITION_QUALITY_COLUMNS`, so parent /
  compatibility / code diagnostics must come from the post-dedup CANDIDATE frame, id-joined to the
  pending bucket (`_v_dq_reason`); `_dq_reason` is the single ground truth per row (the FIRST gate
  that stopped it — the CD-D8 parent check runs LAST, so parent-absent means every other gate
  passed); counters mirror the runner's bucket semantics (a grandfathered row already in target
  counts `already_in_target`) and are re-derived per patient against the dry-run report
  (`recompute_mismatches` fail-closes); the CD-D13 audit must mirror
  `apply_cd_d13_selection` group semantics — fully cancelled groups get NO decision by design, a
  grandfathered group marks ALL active rows grandfathered and needs >=1 member id in target, and
   the constants matter (`DEDUP_STATE_*` differ from `DEDUP_REASON_*` strings). Decision-row
   granularity inflates row counts: grandfather-spur rows of already-loaded groups land in
   `excluded` as `grandfathered_group_already_loaded_cd_d13` (measured 2020: 2.588 decision rows
   vs 1.355 keys) — count case-diagnoses on `selected` rows only. Simulation =
  `_rebase_case_target_flags` + real transform/CD-D13/validator against a hypothetical target view
  (global union of the run's new `visit_frame` ids, built before any simulation); it writes
  nothing. Parent lookup trap: a parent-absent candidate carries NO `visit_occurrence_id` (the
  transform fills it only when the parent is already in the target) - the parent is
  `_diagnosis_key -> diagnoses.case_id` (case id IS the visit id). Measured 50 patients
  (28.12.2026, dossier `docs/condition_mapping_quality_50_patients.md`): pending 2020 = 1732
  parent-absent (of which 1067 have a `load_ready` parent in the same run, 584 parents outside
  the completed-case scope, 81 completed-but-unclassified) + 199 CD-D5 + 89 title-gate;
  simulation promotes exactly 1067; excluded 3651 with 0 CD-D13 audit violations. Tests:
  `tests/test_condition_mapping_quality_analysis.py` (17).
- `--mapping-mode` defaults differ per runner and are load-bearing:
  `run_visit_occurrence_postgres_etl.py` -> **approved** (`resolve_visit_mapping_mode(None)`),
  `run_visit_detail_postgres_etl.py`, `run_all_postgres_etl.py` and `run_single_patient_end_to_end.py`
  -> **shadow**. In the orchestrator, `--mapping-mode approved` resolves the VISIT_DETAIL pair
  through the shared `resolve_approved_visit_detail_concepts` (signed registry + installed
  vocabulary; the five manual `--approved-*` flags stay the separate CLI path and are rejected
  together with approved mode); a refusal fails only the visit_detail stage, applies no concepts,
  and logs the blockers.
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
  shipped file. After any signed change to a shipped file, the shipped-state guard tests must be
  rewritten to assert the new signed reality (`tests/test_condition_code_confirmations.py` is the
  template) — note that `tests/test_condition_occurrence_phase3.approved_config_payload()` copies
  the shipped file, so blocks added there leak into every synthetic approved-mode test.

## Table status and where the details live

`docs/etl_progress.md` (German, dated `Stand:` log) and `docs/README_technical.md` are the running
record; keep "verified" separate from "pending review". `docs/roadmap_6_tables.md` is the plan for
the six target tables (PERSON, both VISITs, CARE_SITE, DEATH, CONDITION_OCCURRENCE) — planning, not
verified evidence; its row counts date to 18.12.2026. `docs/docker_real_data_integration_test.md`
is the passed 29.12.2026 50-patient Docker-DB integration test (real data copy, isolated server;
49 committed + 1 noop, 50/191/798/1067, rollback + idempotency proven; container data dies with
the container). `docs/docker_100_patients_2020_report.md` is the passed 29.12.2026 follow-up on a
separate container (`omop-etl-2020-test-pg`, port 55434): deterministic 100-patient cohort with
2020 discharges, 100 committed (0 refused/rolled_back), 100/747/2902/4092, validator 100x exit 0,
annual scope 158/158 classifiable 2020 visits and 930 of 1.355 lid-11-bound case-diagnosis rows,
version-23 gap measured as ~irrelevant for this cohort (0 v23 rows), lid-13 reappears (D2); the
owner deleted that container on 29.12.2026 and it was rebuilt identically (same name/port/cohort,
count-identical reload). `docs/condition_coverage_2020_analysis.md` is the unsigned read-only
follow-up on the same cohort: the 425 unloaded 2020 case-diagnoses split exactly into pending 102
(CD-D5 54 + CD-D6a 48, all 44 gap pairs version 37) + excluded 323 (CD-D4 318 — 94,7 % Z-block
with invalid/out-of-domain `Maps to` targets, Z11 alone 91 keys — + CD-D3 5); CD-D8/CD-D13/version
gates are 0 in scope, mapping coverage 935 vs load coverage 930, and the global-version-confirm
simulation adds +0 (annual and whole-patient) — version locks are inert for this cohort; no
approval, no registry change. `docs/z_code_domain_routing_review.md` is the unsigned 30.12.2026
read-only follow-up on those 318 CD-D4 pairs: 76/78 pairs DO have a valid standard `Maps to`
target, only outside the Condition domain (Observation 54 pairs/172 keys, Measurement 3/94 —
Z11 alone 91 keys to `4085922 Infection screening` —, Procedure 17/45, Z03.1 spans two domains);
0 missing `Maps to` edges, real vocabulary gaps only E66.22/E66.82 (deprecated source concepts,
3 keys); biggest fan-in risk is `1340204 History of event` swallowing 28 codes/100 keys;
CD-D4 stays unchanged, no CONDITION row is promoted, no OBSERVATION/MEASUREMENT/PROCEDURE loader
exists or may be derived from CD approvals — each target table needs its own scope decision and
its own signed rule dossier. Owner decision 30.12.2026 (**Option A**, recorded in that dossier §8):
the out-of-domain Z-code targets (Observation 172 / Measurement 94 / Procedure 45 / domain-ambiguous 4
of the 318) are NOT loaded for now; all 318 stay rule-conformingly `excluded` under CD-D4, the §7
loader recommendation is archived uncommissioned, and opening any of those domains later requires a
new per-table scope decision — until then never scaffold an OBSERVATION/MEASUREMENT/PROCEDURE loader.
`docs/omop_dqd_100_patients_report.md` is the unsigned 30.12.2026 measurement record of the FIRST
official OHDSI DQD run (DQD 2.9.1, CDM 5.4 catalog, portable user-scope R 4.6.1 + Corretto 21 +
DatabaseConnector 8.0.0 — CRAN `downloadJdbcDrivers`, and DC8 needs `server="host/db"` + separate
`port`, never `host:port/db`) over the isolated `omop_etl_2020` container only: the planned prep
writes (`cdm_source` 1 metadata row + `dqd_results` schema) stay inside the container, the datalake
was never connected for this step. Measured 2.384 checks: 409 executed-pass, 26 fail (23 are
`cdmTable` on the 23 absent tables; 81.8 % of checks unrunnable = the 26-table scope limit), 588 N/A,
1.361 dependency errors; all 813 plausibility checks clean; PERSON/VISIT_DETAIL/CARE_SITE/LOCATION/
PROVIDER zero-fail. The only three real findings, neither a mapping nor a data change: (1)
`isStandardValidConcept` 4.092/4.092 on `condition_type_concept_id` — installed-subset concept 32020
carries `standard_concept` NULL (vocabulary-installation artifact; every condition TARGET is standard
`S`; a vocabulary refresh would break the pinned approval strings — operator/owner call, not
recommended); (2/3) `standardConceptRecordCompleteness` 747/747 on `admitted_from`/`discharged_to`
because the contract writes 0 (not NULL) where no source exists — DQD-metric vs contract-policy
difference, a NULL switch would be a 17-column contract change beyond agent authority. DQD and the
project validator are complementary and contradiction-free.
`docs/omop_table_level_quality_audit.md` is the unsigned 30.12.2026 per-table audit of the same
isolated CDM (DQD breakdown per table + READ-ONLY profiling of all 75 target columns + relation
checks + source-to-target coverage; every transaction `SET TRANSACTION READ ONLY`, container/DB
identity asserted before any query, DQD artifacts reused, never recreated): **zero real ETL errors**
— 0 required-column violations (DQD 5.4 catalog), 0 orphans on all five parent-child links (also
DB-enforced by 39 installed FKs), 0 invalid concept references (838 condition targets, 9201/32817,
genders), 0 DQD plausibility fails; per-table fails are exactly the DQD-report §5 policy/artifact
findings (PERSON 0/85, VISIT_OCCURRENCE 2/103, VISIT_DETAIL 0/112, CONDITION 1/303, CARE_SITE 0/22).
In-scope coverage measured 100 %: PERSON 100/100, lid-11 completed 747/747 (0 unresolved
source-values, 0 lid mismatches), decision-A detail candidates with both dates 2,902/2,902 — the 8
candidates lacking beginn/ende stay documented PENDING (never impute); CONDITION 4.092 loaded of
5.883 cohort-wide lid-11 case-diagnoses — the 1.791 delta is documented CD hold/exclusion reasons and
must NOT be reclassified as ETL failure (its all-years per-reason split was deliberately not
re-measured); CARE_SITE 9.840 vs orgaebene 9.849 = 9-row documented snapshot drift (CARE_SITE stays
loader-free; only `run_care_site_reconciliation.py` judges it); lid 10/12/13 completed-but-
unclassified (61/66/32) stay scope-pending, not findings.
`docs/condition_coverage_full_cohort_analysis.md` is the unsigned 30.12.2026 all-years cause census
of exactly that CONDITION delta on the same container (5.883/4.092/1.791 reproduced; partition
CD-D4 1.236 + CD-D6a 246 + CD-D5 232 + v23-version-block 50 + CD-D3 27 = 1.791, 0 CD-D8/conflicts;
440 fully-cancelled case-diagnoses sit OUTSIDE the 5.883 gross by CD-D13 design — never mix them
into coverage metrics; Z chapter 64,2 % of the delta but the CD-D5 gaps sit in E/C secondary
neoplasms; 1.179 of the CD-D4 keys have out-of-domain standard targets incl. a 479-key fan-in on
`1340204`, Option A unchanged; releasable-after-decision ceiling 528 = the D1 v23 package 50 +
246 title-held (pair-by-pair only) + 232 CD-D5 target decisions; 2020 slice reconciles exactly with
the 1355/930/425 dossier).
`docs/omop_etl_final_report_2026.md` is the 30.12.2026 annual closing report (German, 18 sections, figures under `docs/figures/`
SVG+PNG via a TEMP-only matplotlib script — matplotlib lives in `.venv` only, requirements files stay untouched) plus
`docs/omop_etl_2026_management_summary.md` (one-pager, top-10); it re-states ONLY already-measured dossier numbers — never re-derive
its percentages from anything else, and keep its guard-readings: DQD 409/2.384 and 409/435 are NOT quality rates (23 of 26 fails are
absent-table checks; DQD is not a certification), CARE_SITE 9.840 is the loader-free identity map (never plot it as a cohort load),
and 78.5 % condition coverage is a NOT-reached arithmetic ceiling gated on 528 named approvals (Option A unchanged).
`docs/visit_scope_quality_50_patients.md` analyses the remaining 953 pendings
(665 VISIT-scope parent-absent = 81 completed-but-lid-13 + 584 open/stornierte cases without
entldat — promotable today: exactly 81, needs a lid-13 approval; the 584 stay excluded by missing
end dates, not by the scope rule alone). `docs/visit_lid13_mapping_review.md` is the unsigned
29.12.2026 examination dossier for a lid-13 ("teil", teilstationaer) decision: population 62,693
completed cases carry lid 13 (99.8 % lid-13-only, median case span 0.27 d, day-care units), the
installed Visit vocabulary has NO partial/day-care standard concept, and precedence 11 > 1 > 13
would leave every already-classified case untouched; it recommends nothing and approves nothing —
only a newly signed registry record can decide. `docs/condition_mapping_improvement_review.md`
is the unsigned 29.12.2026 improvement dossier for the 288 open CONDITION rows of the same cohort
(199 CD-D5 + 89 CD-D6a): category A = 97 rows are ALL catalog-version-23 pairs with unique standard
target + title unchanged (66-pair package measures the same +84 load_ready as a full v23
confirmation; 13 more wait on open-case parents, not on CONDITION), B = 118 title-held rows (the
mandatory CD-D6a gate released 0 of 89 in EVERY simulation variant, pair signatures included —
fail-closed measured), C = 67 ambiguous rows over 30 codes (candidate targets listed, engine can
never release ≥2 targets), D = 6, E = 0; versions 10/20 are pre-GM legacy (5/6 population rows,
0 cohort rows); all simulations ran production functions through DI-injected in-memory configs —
no approval, no file change, no gate relaxation. `docs/icd10gm_version23_approval_review.md` is
the unsigned 29.12.2026 release-review dossier preparing a decision on the 97 category-A rows:
it examines every one of the 66 (code, v23) pairs individually (fresh 66/66 `unchanged` title
states via the production extractor, exactly one valid `Maps to` -> valid standard Condition
target per source, 0 key-attribute drift 23↔43, no dagger literals, per-pair fan-in /
population-exposure / parent-open risk flags, 80.165 population rows at stake) and recommends
the Option-B pair-package as a RECOMMENDATION ONLY — every reviewer/date/decision field is an
open template, §17.6's four signed pairs stay disjoint and untouched. Standalone numbers in
`README.md` go stale — trust command output over any doc. `docs/provenance_single_patient_findings.md` documents the two
validator findings on pre-existing rows of patient 478695 as DOCUMENTED ONLY (no data or mapping
change followed from it). `docs/quality_round_next_decisions.md` is the prioritized owner-decision
queue D1–D8 (D1 63-pair signatures are the owner's personally, D2 lid-13, D3 open-case scope
statement, D4 category-C target choice, D5 closing ids 10/20, D6 dagger-strip consideration,
D7 operator questions incl. the 10518 writer, D8 commits only on owner instruction — exercised
29.12.2026).

- **PERSON** — implemented, one real record loaded and verified. `sex` catalog binding stays pending.
- **VISIT_OCCURRENCE** — technically complete for the approved scope (completed cases `falltyp = 2`
  classified through catalog 85656 lid 11 -> 9201 and lid 1 -> 9202, type concept 32817, all from the
  registry; other lids stay unclassified and are never loaded). Aggregate runs log unified
  `VISIT_OCCURRENCE DQ mapping/metric/group` lines (`reporting/visit_occurrence_report.py` — the only
  place to extend DQ metrics there). Dossier: `docs/visit_occurrence_concept_approval_record.md`.
- **VISIT_DETAIL** — prototype, concept pair 9201/32817 approved as decision A of
  `docs/visit_detail_concept_approval_record.md`, scope-bound to `movementtype = 157114 AND
  staytypeid = 11`; never broaden that scope or narrow the concept from a ward name.
  `load/visit_detail_load.py` ran against `dev_omop` first on 28.12.2026 via that first authorized
  single-patient import (12 rows, validator-clean); the parent visit must already exist in target
  `VISIT_OCCURRENCE`. The pre-existing target row id 10518 is CLARIFIED (29.12.2026,
  `docs/quality_round_next_decisions.md` §1): fully rule-conforming (decision-A scope, 9201/32817,
  CS-D9 care_site, exact source datetimes), it appeared between the 18.12. and 21.12.2026 counts —
  pre-dating the chained write path — was not created by this repo's loaders and is not derivable
  from the repo (no audit columns; open operator question, D7 of that report); it needs no — and
  must get no — correction.
- **CARE_SITE** — installed table is an identity map of `orbis.orgaebene` (9,838 rows,
  `place_of_service_concept_id` / `location_id` NULL in every row). **There must be no CARE_SITE
  loader or insert path** (`tests/test_care_site_mapping.py` asserts it stays absent);
  `run_care_site_reconciliation.py` is the required check. Identity mapping ≠ terminological mapping:
  `mappings/care_site_mapping.json` keeps `approval.status` pending, `mappings` empty and
  `terminology_activatable` false even though CS-D1 … CS-D9 are recorded. All nine decisions and the
  CS-D8 `NULL -> 0` update (never runnable from this repo) are in
  `docs/care_site_mapping_approval_record.md`.
- **CONDITION_OCCURRENCE** — rules **approved by Egor Porotikov on 2026-12-22** (all twelve CD rules,
  type concept **32020**, vocabulary `Condition Type` — not `Type Concept`); the gate in
  `mappings/condition_occurrence_mapping.json` is `approved`, with hard limitations an agent must keep:
  - `version_compatibility` confirms catalog versions **[21, 22, 24–43]** only; ids 10, 20 and **23**
    stay pending. Version 23 (ICD-10-GM 2006) is released only per-pair through the signed §17.6
    entries CD-23-A1…A4 (targets 4247238/198082/439314/435835, resolver state
    `catalog_version_pair_confirmed_by_code`); never add/edit a `historical_code_confirmations`
    entry or map any further 2006 code without a new named confirmation (per-pair review dossier
    for 66 further v23 pairs, unsigned: `docs/icd10gm_version23_approval_review.md`). Owner
    decision 29.12.2026 (recorded, dossier §11): Option B chosen, the pair entries are drawn
    ONLY by the owner personally into the mapping file (an agent never drafts or writes them,
    not even pending ones), and the I10 triad I10.00/I10.01/I10.90 -> 320128 is WITHDRAWN until
    a separate collapse-acceptance statement is signed — operative package 63 pairs (CD-23-A5…A67
    reserved), +76 load_ready measured. Once the owner's entries land, the shipped-state guard
    tests must be rewritten to that new signed reality.
  - The **title gate is mandatory and never switchable off**: a historical version applies a concept
    only when the code title is unchanged vs reference catalog 43 AND a unique standard target
    exists; unmeasured pairs fail closed; version 43 itself is never gated (`held_by_title_gate_cd_d6a`).
  - `dagger_strip_activation` stays `off_by_default` (activation is a separate explicit step);
    CD-D7 status concept stays NULL; ambiguous codes stay concept 0 + `pending_review` (CD-D5).
  - **Rule approval is NOT a load authorization.** The only write path is
    `load/condition_occurrence_load.py` + `run_condition_occurrence_single_load.py` (built
    23.12.2026): one `--classification-key`, dry-run default, writes only with `--execute` AND
    `--authorize-single-condition-load`, no bulk. First INSERT executed 23.12.2026 under the owner's
    own named authorization (target = exactly 1 row, dossier §14.7). Remaining canonical candidates:
    keys **15135** and **62511**, each needing its own named single-record authorization.
  - **CD-D13 dedup is signed (23.12.2026, dossier §24) and implemented** in
    `shared/condition_deduplication.py` (gated by the signed `deduplication` block — absent/pending =
    inert), executed by both runners AFTER transform and BEFORE validation: one row per
    `falldiagnosenid`, active rows only, diagartid 5>4>2, latest `feststdatum`, smallest
    `falldiagartid`; grandfathering is mandatory and stands ABOVE the priority chain; conflicting
    codes/versions/concepts in a group -> every row stays `pending_review`, never auto-select.
    `transform/condition_occurrence_transform.py` and `load/condition_occurrence_load.py` must stay
    dedup-free (guard tests); `tests/test_condition_deduplication.py` keeps a test-only reference
    selector that must never move into production.
  - Date guard implemented: `diagtypid` stays authoritative; `feststdatum` before the row's catalog
    year or >3 years after sets `_catalog_date_state` and the validator keeps the row
    `pending_review`; unevaluated without the dictionary from `orbis.diagnosetyp`
    (`catalog_version_years_from_dictionary()`).
  - Read-only drivers: `run_condition_occurrence_chain.py` (`--mapping-mode shadow|approved`,
    default **shadow**; no `--execute`/authorization/record id) and
    `run_condition_occurrence_readiness.py`. Hard caps an agent must not raise: **100 persons**
    (`MAX_PERSON_LIMIT`, never clamped) and `--max-resolved-codes` (default 200), checked **before**
    the first vocabulary read (each costs 0.6–1.3 s, ≈3 s per resolved code); use `--scope
    population` instead of lifting caps.
  - Source chain: `diagnosen` (`diagnr` + `diagtypid`, which is catalog **and** ICD-10-GM version —
    a code is never meaningful without it) -> `fall_diagnosen` (**no date column**) ->
    `fall_diag_arten` (`feststdatum`, `hauptneben`, `diagartid`, `stornoartid`). Installed
    `condition_occurrence` now has a PK and 8 FKs (dossier §14.6 supersedes the "zero FKs" reading);
    CD-D8 (parent visit must exist) and CD-D10 (id = `falldiagartid` of the selected row) are
    loader-enforced.
  - Dossier `docs/condition_concept_approval_record.md` is the signed record: §8/§10 rule texts and
    confirmations, §14 approval overview, §15 ICD-10-GM version comparison, §16–§23 per-tier
    confirmations (all tiers confirmed by name 2026-12-22), §17 version-23 close-out, §24 CD-D13.
    Never widen §6/§10 beyond the recorded confirmations; a recommendation, coverage percentage or
    `mapped_unique_standard_target` count is never an approval. The comparison tooling
    (`run_condition_icd_version_comparison.py` et al.) never reads or writes the signed mapping file
    and never releases a version (guard tests).
  - `tests/condition_rule_examples.py` must not move into `transform/`.
