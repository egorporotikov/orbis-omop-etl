# CONDITION_OCCURRENCE single-load plan (prepared 2026-12-22)

**Status 2026-12-23: built per the owner's explicit single-load instruction, first INSERT still
unauthorized.** `load/condition_occurrence_load.py` and `run_condition_occurrence_single_load.py`
now exist exactly in the shape section 4 designs; the loader-absence guard was retired by that
named build instruction (not by the rule approval) and now asserts the loader's guards instead.
Measured dry-run evidence and the 2026-12-23 re-measurement of the installed target table (now a
primary key and eight foreign keys - superseding the 2026-12-22 "zero foreign keys" note of dossier
§12) are recorded in dossier §14.6. A real write still needs its own named authorization; the
first insert has not been executed. Mapping approvals are untouched by this plan and by the build.

## 1. Measured candidate state (read-only, 2026-12-22, `SET TRANSACTION READ ONLY`)

Full evidence file (gitignored): `data/output/condition_single_candidate.json`.

The target `dev_omop.visit_occurrence` holds exactly **one** row, so CD-D8 admits exactly one
case as a parent - every other diagnosis row has `parent_visit_absent_cd_d8`. The chain of that
single parent was verified end-to-end, all read-only:

| link | measured value | check |
| --- | --- | --- |
| target visit row | `visit_occurrence_id = 6350`, concept 9201, type 32817, 2006-01-07 .. 2006-01-26 | present |
| ORBIS case | `fallid = 6350`, `falltyp = 2`, `aufndat`/`entldat` inside the visit dates | consistent |
| target PERSON | `person_id = 478695` = normalized `persnr` of the case, exists (1 row) | consistent |
| case diagnoses | 20 classification rows, 18 active (`stornoartid IS NULL`), all 18 with `feststdatum` inside the window | CD-D1/CD-D3 pass |
| catalog versions of those codes | **all rows carry `diagtypid = 23`** | **CD-D6 fails** |

**Result: no candidate exists that satisfies all prerequisites simultaneously.** The concrete
blocker (task "document the blocker"): the only case whose parent visit is in the target carries
exclusively **catalog version 23 (2006)**, which is not among the confirmed list of that moment,
`[39, 40, 41, 42, 43]` (CD-D6 keeps ids 10, 20, 21-38 per-version pending). *Update 22.12.2026:
after the Stufe B confirmation (dossier §18.6, ids 32-38), `confirmed_catalog_version_ids` is
`[31, …, 43]` (id 31 confirmed later the same day via §20.4) — the candidate search in section 3
must be re-run, a case with a target parent
visit and 2015-2021 diagnoses can now satisfy CD-D6 (the target counters still show one parent
visit only until a new authorized visit load).* The approved chain run over this person
(confirmed mode, title gate active, `writes = 0`) measured: 67 candidates, `compatibility
catalog_version_pending_confirmation = 67/67`, applied concepts 0, `load_ready = 0`; reasons
`no_matching_concept_pending_review_cd_d5 = 46` pending, 10 excluded CD-D4, 2 dropped CD-D3.
The mirror case is symmetric: persons that do carry version-39..43 diagnoses (e.g. the measured
version-43 person with 22 genuinely applied concepts) have **no parent visit in the target**.

## 2. How a candidate becomes available (sequencing, no shortcuts)

1. **Load a parent visit first** for a case that carries diagnoses in a confirmed version: run
   the *existing* approved single-visit path `run_visit_occurrence_postgres_etl.py` under its own
   per-record authorization (`--execute --authorize-single-visit-load --visit-id <fallid>
   --row-limit 1`, selection through a reviewed aggregate dry-run) for a completed case
    (`falltyp = 2`, classifiable `fallstatus`) whose `fall_diagnosen` include a code with
    `diagtypid IN` the confirmed list (currently 32-43; see dossier §18.6), a living person
    already in `dev_omop.person` (or loaded
   first - parent-first stays mandatory). This is a VISIT_OCCURRENCE decision with its own guards;
   it writes one visit row, not a condition row.
2. **Re-run the candidate search** (section 3). The candidate must now surface as `load_ready`
   through the full approved engine path (title gate included) - a SQL prefilter alone is never
   proof.
3. **Obtain the CONDITION load authorization** (a named decision, dossier §14.2 item 1), then and
   only then build the loader (section 4) and run its single insert.

## 3. Candidate search (read-only, implemented during this preparation)

Primitives already exist and were exercised: prefilter in SQL for the hard structural facts
(`v.visit_occurrence_id = fa.fallid`, `a.stornoartid IS NULL`, `d.diagtypid IN :confirmed`,
`a.feststdatum IS NOT NULL`), then the truth check through the audited read-only chain -
`run_condition_occurrence_chain(engine, frames=..., mapping_mode="approved")` plus
`transform_condition_occurrence(..., rules, title_states)` and
`validate_condition_candidates(..., approved_concepts, concept_lookup)`. A candidate is exactly
one `load_ready` row, i.e. all of: approved catalog version (title gate `unchanged` if 39-42),
unique standard Condition concept (CD-D5), type concept 32020 verified against the installed
vocabulary (CD-D9), loadable date inside the case window (CD-D3), PERSON and VISIT_OCCURRENCE in
target with matching person (CD-D8), and `condition_occurrence_id` = normalized `falldiagartid`
(CD-D10) absent from the target.

## 4. Controlled single loader - design (build only after the load authorization)

Mirror of the proven `load/visit_detail_load.py` pattern, one row per invocation:

* **CLI**: `run_condition_occurrence_single_load.py --classification-key <falldiagartid>`
  (exactly one explicit key) `+ --mapping-mode approved` + `--execute`
  `+ --authorize-single-condition-load`. Missing any one of the last three on a write run aborts.
  No `--row-limit` above 1 is accepted (the single path hard-codes `row_limit = 1`); there is no
  loop, no selection mode, no bulk flag; `--execute` without authorization inserts nothing.
* **Pre-insert guards (read-only, reuse the pipeline - never re-implement mapping)**: run the
  full approved chain for that classification row and require `len(load_ready) == 1` and exactly
  this key. Re-verify on every run: signed gate config + installed vocabulary (32817 rejected
  outright), CD-D1 active-classification, CD-D3 window, CD-D4/CD-D5 concept resolution with unique
  standard target, CD-D6 version confirmation, CD-D6a/§10.1 title gate, CD-D7 status NULL, CD-D8
  parent visit present **and its `person_id` equal to the candidate's**, CD-D9 32020 valid,
  CD-D10 id = `falldiagartid` normalized to signed int32, no duplicate group, id absent from
  `dev_omop.condition_occurrence` (an existing id is an **ID conflict** - abort, never update).
* **Contract**: exactly the 16-column installed v5.3 shape from
  `transform/condition_occurrence_transform.OMOP_CONDITION_OCCURRENCE_COLUMNS`; ids INTEGER;
  no v5.4-only column may enter the INSERT.
* **Transaction**: one INSERT inside one transaction; person/visit/id-absence re-checked inside
  the same transaction; commit only if every guard still passes; loaders stay idempotent and
  dry-run by default (`execute=False`); writes are counted and reported.
* **Output policy**: aggregate lines + `dq_report_section` CSV only; the record's identifiers go
  to gitignored `data/output` files, never to logs, docs or commits.
* **Engine**: `shared/db_engine.database_engine(settings)`, reads via
  `extract/postgres_utils.read_only_connection`; the loader keeps its own single transaction.
* **Tests before any real run** (SQLite, no `.env`, never `dev_omop`): insert happy path; refusal
  without `--execute`, without the authorization flag, in shadow mode; refusal when the parent
  visit is missing or belongs to a different person; refusal on ID conflict; refusal when the
  title gate holds or the version is unconfirmed; refusal of a tampered type concept; the
  readiness guard test is only updated by the same named decision that authorizes the loader.

## 5. What this preparation explicitly did NOT do

No INSERT, no DDL, no bulk pass (every query ran under `SET TRANSACTION READ ONLY`); target
counters verified unchanged afterwards (`condition_occurrence` 0, `visit_occurrence` 1, `person`
1,640,843). No mapping file, no approval, no reviewer field was touched. The loader module was
not created; nothing was committed or pushed.
