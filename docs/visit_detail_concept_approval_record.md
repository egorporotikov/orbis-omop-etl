# VISIT_DETAIL concept approval record (VD-APPR-2026-12-18)

> **STATUS: APPROVED — DECISION A, SIGNED 2026-12-21. SINGLE GUARDED RECORD ONLY, DO NOT BULK LOAD.**
> Egor Porotikov signed section 9 on 2026-12-21 as the project user, stating they hold the authority
> to approve these mappings, and approved `9201` + `32817` for the stated scope. The mapping records
> in `mappings/visit_detail_mapping.json` are now `approval_status: approved` with `reviewed_by` and
> `reviewed_at`, and the approval adapter reports `activatable: true` with zero blockers.
> **This approves a concept pair, not a write.** Nothing in this document authorizes a bulk or
> aggregate write: every load guard still applies, and a write requires `--execute` plus
> `--authorize-single-visit-detail-load` plus exactly one `--visit-detail-id` with `--row-limit 1`,
> against a parent visit that already exists in the target.

| Field | Value |
| --- | --- |
| Record id | `VD-APPR-2026-12-18` |
| Pipeline | VISIT_DETAIL (`mappings/visit_detail_mapping.json`) |
| Source scope | `ORBIS.fall_aufenthalt.movementtype = 157114` **and** `ORBIS.fall_aufenthalt.staytypeid = 11` |
| Target fields | `visit_detail_concept_id`, `visit_detail_type_concept_id` |
| Prepared | 2026-12-18, read-only, aggregate evidence only |
| Decision | **A — approve 9201 + 32817** |
| Decided by / on | Egor Porotikov / 2026-12-21 |
| Machine-readable copy | `mappings/visit_detail_mapping.json` → `approval_proposal` and `mappings[]` |

## 1. What is being proposed

| Target field | Proposed concept | Name | Domain | Standard | Invalid | Valid | Installed vocabulary |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `visit_detail_concept_id` | **9201** | Inpatient Visit | Visit | S | null | 1970-01-01 … 2099-12-31 | `Visit 20211216` |
| `visit_detail_type_concept_id` | **32817** | EHR | Type Concept | S | null | 2020-08-20 … 2099-12-31 | `Type Concept 20260202` |

The pair was supplied by the project user as a **technical candidate** on 2026-12-18. This record
documented it and the evidence for and against it; as prepared on 2026-12-18 it did not approve it.
The approval decision is section 9, signed on 2026-12-21.

Alternative on the table for the reviewer: `32828` (EHR episode record) or `32827` (EHR encounter
record) instead of `32817` for the type concept, see section 5.

## 2. CDM basis (official OMOP CDM v5.4 text)

`visit_detail_concept_id` must be *a standard concept in the Visit domain*. The User Guide adds that
Visit concepts form a hierarchy and the detail concept *will be a descendant of the visit concept of
the Visit Occurrence*. The ETL Conventions state the pattern that matches this source exactly:

> "In EHR data, for example, a Person may be in the hospital but instead of one over-arching Visit
> their encounters are recorded as times they interacted with a health care provider … it is also
> possible to use the Vocabulary to distinguish Visit Details from a Visit Occurrence by setting the
> VISIT_CONCEPT_ID to 9201 and the VISIT_DETAIL_CONCEPT_IDs either to 9201 or its children to
> indicate where the patient was in the hospital at the time of care."

Reuse of the parent concept is therefore explicitly contemplated, and the installed
`concept_ancestor` table contains the self-row for 9201 (ancestor = descendant = 9201), so 9201 as
the detail concept satisfies the descendant rule as OHDSI applies it.

`*_type_concept_id` is a **provenance** dimension, not a clinical one: it records where the record
comes from and accepts standard `Type Concept` concepts. Filling `VISIT_DETAIL` is not mandatory.

## 3. Installed vocabulary verification (read-only, measured 2026-12-18)

Re-runnable: `python run_vocabulary_validation.py` (reports `checked=5 found=5 missing=0 valid=5`)
and the target-schema queries below, all under `SET TRANSACTION READ ONLY`.

| Check | 9201 | 32817 |
| --- | --- | --- |
| concept row exists, name/domain/class | Inpatient Visit / Visit / Visit | EHR / Type Concept / Type Concept |
| `standard_concept` | S | S |
| `invalid_reason` | null | null |
| validity window covers today | yes | yes |
| `vocabulary_id` | Visit | Type Concept |
| installed `vocabulary.vocabulary_version` | `Visit 20211216` | `Type Concept 20260202` |
| version pinned in config | `Visit 20211216` — **pinned 2026-12-21** | `Type Concept 20260202` — **pinned 2026-12-21** |

Hierarchy measurements that the decision depends on:

* 9201 has **0 ancestors** (it is a Visit root), the **self-row** in `concept_ancestor`, and **28
  standard descendants** besides itself.
* Its 4 direct `Subsumes` children are `8717` Inpatient Hospital, `8971` Inpatient Psychiatric
  Facility, `32760` Isolation in inpatient setting, `581384` Inpatient Nursery; `32037` Intensive
  Care sits one level deeper.
* A keyword scan of all **263** usable standard Visit concepts (ward, room, unit, hospital, general,
  nurs, observation, stay) returned facility and place-of-service concepts only — **no ordinary ward
  or station concept exists** in the installed Visit domain.
* 32817 subsumes **23** narrower standard Type Concepts, among them `32827` EHR encounter record,
  `32828` EHR episode record and `32818` EHR administration record.

## 4. Measured source semantics (aggregate only, no identifiers)

Sampled read-only on 2026-12-18 inside the prototype scope. 1 in 5 000 of all falls: 686 attendance
rows in 177 falls. 1 in 2 000: 1 413 rows.

| Measurement | Result | Reading |
| --- | --- | --- |
| attendances per fall | mean 3.876; only 5 of 177 falls have a single row | details are genuinely finer-grained than the parent |
| interval vs parent fall | equal 128, starts at admission / ends earlier 336, starts later / ends at discharge 74, strictly inside 102, **outside 0** | attendances are sub-intervals of one inpatient stay |
| overlapping attendances within a fall | **0 of 176 falls** | sequential, not parallel |
| consecutive pairs | 1 017 of 1 022 exactly contiguous (`next.beginn = prev.ende`), 4 gaps, 1 overlap | the rows tile the stay |
| station turnover | of 1 024 transitions 387 change station, 149 change department, 637 stay | rows are finer than a ward stay, not a new location per row |
| duration | median 0.143 d, p95 8.367 d, 962 of 1 413 < 1 day | short attendances plus multi-day station stays |
| date quality | 10 of 1 387 rows lack a usable date boundary, 2 rows carry a far-future sentinel `ende` | see section 8 |

Conclusion of the technical reading: an in-scope row is an **ordered, non-overlapping,
station-qualified interval inside one inpatient stay** — the CDM's own illustration of VISIT_DETAIL
for hospital EHR data. It is not a separate clinical encounter and not a parallel administrative
record.

## 5. What each concept does and does not say

**9201 for `visit_detail_concept_id`.** Permitted and vocabulary-valid. It asserts only "this detail
belongs to an inpatient stay", i.e. it repeats the parent concept and adds no clinical information.
Everything that distinguishes a detail row (station, department, interval) is carried by
`care_site_id`, `visit_detail_source_value` and the dates instead. That is the honest limitation a
reviewer is accepting when approving it.

Rejected alternatives, recorded so nobody re-derives them from station names:

* `32760` Isolation in inpatient setting, `32037` Intensive Care, `8971` Inpatient Psychiatric
  Facility, `581384` Inpatient Nursery are the only Visit descendants that could add specificity,
  and none describes an ordinary station stay. Choosing one from a station name would assert
  isolation, ICU or psychiatry without evidence — forbidden by the mapping discipline.
* No ordinary ward/station concept exists in the installed Visit domain (section 3), so "more
  specific" is not available for these rows.
* Leaving `visit_detail_concept_id` unmapped (`PENDING_REVIEW`, no load) stays a legitimate outcome.

**32817 for `visit_detail_type_concept_id`.** Provenance-correct: the extract is an electronic health
record of a hospital, which is the documented meaning of 32817. It is also already the implemented
`visit_type_concept_id` of the VISIT_OCCURRENCE transformer, so parent and detail would report the
same provenance. It is generic (23 narrower concepts exist): if the reviewer prefers the narrower
provenance, `32828` EHR episode record matches a chain that tiles an episode, `32827` EHR encounter
record matches the short attendances but not the multi-day station stays.

## 6. Decision options

| Option | Meaning | Consequence |
| --- | --- | --- |
| A | Approve 9201 + 32817 | reviewer signs below, applies the config patch in section 7; single-record controlled load becomes possible |
| B | Approve 9201 + 32828 (or 32827) | as A, with narrower provenance |
| C | Reject | `visit_detail_concept_id` stays without a target, VISIT_DETAIL stays unload-ready, nothing changes |
| D | Defer | identical to C for the load path; document the reason |

## 7. What the reviewer must do after signing

An approval is only real once a named person has applied it. The ETL side never fills these in.

1. Sign section 9 with a real identity and an ISO date, and record where the decision came from
   (meeting note, ticket, e-mail reference).
2. In `mappings/visit_detail_mapping.json`, add the proposed concept to `target_concepts` and add a
   reviewed mapping for the detail concept, and set the type-concept record to approved:

   ```json
   {
     "source_system": "ORBIS.fall_aufenthalt.movementtype",
     "source_code": "157114",
     "target_concept_id": 9201,
     "approval_status": "approved",
     "reviewed_by": "<named reviewer, not a role or a tool>",
     "reviewed_at": "<YYYY-MM-DD>",
     "provenance": "<reference to the decision>",
     "vocabulary_version": "Visit 20211216"
   }
   ```

   and on the existing `ORBIS.visit_detail.visit_detail_type_concept` / `attendance` record set
   `approval_status`, `reviewed_by`, `reviewed_at` and `vocabulary_version` (`Type Concept 20260202`)
   accordingly. `vocabulary_version` must be pinned by the reviewer, and the version pin is a
   statement the reviewer is accountable for.
3. Re-run the read-only gates and confirm the adapter reports `activatable: true`
   (`shared/visit_detail_mapping.py::describe_adapter_blockers`), then run the shadow report to see
   the newly resolvable mapping without applying it.
4. Only then use the controlled-load procedure in section 8.

Nothing in section 7 was performed by this repository until step 1 had happened. Steps 1 to 3 were
carried out on 2026-12-21 after the reviewer signed section 9; the resulting state is recorded in
sections 9 and 10 and in `mappings/visit_detail_mapping.json`. Step 4 remains operator-controlled and
has not been performed: no VISIT_DETAIL row has been written.

## 8. Exact controlled-load procedure (after approval only)

Parent-first, one record, dry-run before write, guards intact. Replace `<...>` with the operator's
own values; identifiers are never printed by the tooling.

```powershell
# 0. Read-only readiness of all three pipelines
python run_all_postgres_etl.py --row-limit 5

# 1. One candidate through the whole chain, cannot write
python run_single_patient_end_to_end.py --candidate-scan-limit 5 `
  --candidate-mode reuse-existing-parent `
  --care-site-rule station_then_department --selection-file data\output\single_patient_chain.json

# 2. Aggregate shadow report of the now-approved mapping (read-only, applies nothing)
python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 20 `
  --care-site-rule station_then_department

# 3. Single-record dry-run through the real load path, still no write
python run_visit_detail_postgres_etl.py --visit-detail-id <fallaufenthaltid> --row-limit 1 `
  --end-to-end-dry-run --care-site-rule station_then_department

# 4. Single-record write, all guards satisfied at once
python run_visit_detail_postgres_etl.py --visit-detail-id <fallaufenthaltid> --row-limit 1 `
  --care-site-rule station_then_department `
  --approved-detail-concept-id 9201 --approved-detail-type-concept-id 32817 `
  --approved-by "<reviewer from section 9>" --approved-at "<YYYY-MM-DD>" `
  --approved-provenance "<decision reference>" `
  --execute --authorize-single-visit-detail-load
```

Guards enforced by the runners (never relax them): `--execute` requires
`--authorize-single-visit-detail-load` and exactly one `--visit-detail-id`, which in turn requires
`--row-limit 1`; all five `--approved-*` flags must be given together and are never inferred;
`run_visit_detail_single_load` refuses without authorization or without a reviewed concept pair and
aborts unless exactly one load-ready row from one valid completed parent visit remains. The loader
requires `person_id` in target `PERSON`, the parent `visit_occurrence_id` in target `VISIT_OCCURRENCE`,
and a `care_site_id` that exists in target `CARE_SITE`; it treats an existing target id as a conflict
and never as proof of the same record, and never updates.

Post-load verification (read-only, aggregate): row count delta in `dev_omop.visit_detail` is exactly
1, the inserted `visit_detail_concept_id`/`visit_detail_type_concept_id` equal the approved pair, the
parent `visit_occurrence_id` still resolves, and a repeat of step 4 reports an id conflict instead of
a second row.

## 9. Signature block — signed by the project user on 2026-12-21

Filled in on 2026-12-21 at the explicit instruction of the named reviewer below, who stated that they
hold the authority to approve these mappings. Before that date this block was empty and no reviewer
identity existed; the ETL side did not fill any of it in on its own initiative.

| Field | Value |
| --- | --- |
| Decision (A/B/C/D) | **A — approve 9201 + 32817** |
| Approved concept pair | `visit_detail_concept_id = 9201`, `visit_detail_type_concept_id = 32817` |
| Reviewed by | **Egor Porotikov** |
| Reviewed at | 2026-12-21 |
| Decision reference | `VD-APPR-2026-12-18` option A, recorded here in section 9 |
| Authority basis | Reviewer states they have authority to approve these mappings (stated to the ETL side on 2026-12-21; no separate appointment document is held in this repository) |
| Vocabulary versions accepted | `Visit 20211216`, `Type Concept 20260202` — both previously measured read-only and already pinned on the mapping records |
| Scope accepted | **Normal inpatient attendance intervals only**: `movementtype = 157114` **and** `staytypeid = 11`. This is exactly the scope the extractor and validator already enforce; no additional source code, catalog value or stay type was approved. |
| Statement on the 9201 limitation in section 5 | Accepted with the limitation stated by the reviewer: **9201 is a general inpatient concept. The actual ward is represented through CARE_SITE. Do not infer ICU or isolation.** `visit_detail_concept_id` must therefore stay 9201 and must not be narrowed to 32760 (isolation), 32037 (intensive care), 8971 (psychiatric) or 581384 (nursery) from a station or department name without a new, separate decision. |

### Consequence of this signature

Both records in `mappings/visit_detail_mapping.json` now carry `approval_status: approved`,
`reviewed_by: "Egor Porotikov"` and `reviewed_at: "2026-12-21"`, keeping their full provenance chains
unedited, and `describe_adapter_blockers` reports `activatable: true` with an empty blocker list.
`run_visit_detail_postgres_etl.py --mapping-mode approved` resolves 9201 / 32817 from the registry
without any concept id being typed into a command line.

The signature changes the approval state of two concept ids. It does **not** change: the pipeline's
source scope, the catalog field bindings, the load guards, the parent-first requirement, or the
requirement that a write be a single explicitly authorized record.

## 10. Approval state and remaining blockers

Measured after the signature with `shared/visit_detail_mapping.describe_adapter_blockers`:
**`activatable: true`, blocker list empty.** All four blockers that existed on the morning of
2026-12-21 are closed, and `run_visit_detail_postgres_etl.py --mapping-mode approved` now resolves
9201 / 32817 from the registry instead of refusing.

Closed during 2026-12-21, in three distinct and separately recorded steps:

| Blocker closed | How | By |
| --- | --- | --- |
| `mapping_not_approved` (both roles) | `approval_status: approved` on both records | reviewer signature, section 9 |
| `reviewer_identity_missing` (both roles) | `reviewed_by` / `reviewed_at` on both records | reviewer signature, section 9 |
| `vocabulary_version_unverified` (both roles) | `vocabulary_version` pinned to the measured installed versions | earlier explicit project-user instruction on 2026-12-21, recorded before and independently of the signature |

The order matters for the audit trail: the versions were pinned **before** the signature and while
both records were still `pending`, so the pin cannot be read as evidence of approval. The signature
is the approval; the pin is a version reference the reviewer has now confirmed in section 9.

### Still open, and explicitly not cleared by this approval

1. **`staytypeid` → catalog 85656 field binding stays `pending`.** The reviewer approved the *scope*
   `movementtype = 157114 AND staytypeid = 11`, and `staytypeid = 11` is already the value the
   extractor and validator enforce — so this approval needs no new mapping record and none was added.
   What remains open is a different question: the `staytypeid` column is not yet confirmed by the
   source owner as bound to catalog 85656, and 85656 is already bound to `fallstatus`. The shared
   engine therefore still reports `staytypeid: catalog_field_binding_pending_review`, and the
   `pending_target_candidates` entry stays exactly as it was: the contract forbids a target concept
   on a pending candidate, so it must not be "promoted" by attaching 9201 to it. Turning it into an
   approved mapping record would be a **new** decision about a catalog binding, not part of decision A.
2. **Data-quality rule needed before any bulk run.** 10 of 1 387 sampled rows lack a usable date
   boundary and 2 carry a far-future sentinel `ende`. Null end dates are already rejected; sentinel
   dates are not, and no rule has been invented for them.
3. **No VISIT_DETAIL row has been written.** Approval of a concept pair is not a load authorization.
   The first write must follow the controlled procedure in section 8, one record, dry-run first, with
   the parent visit already present in the target.

None of the three above is a reason to revisit decision A, and none of them is closed by it.

## 11. Provenance

CDM v5.4 VISIT_DETAIL section and the OHDSI Type Concept vocabulary documentation (official,
retrieved 2026-12-18). Installed-vocabulary and ORBIS measurements are read-only PostgreSQL
aggregate queries against `dev_omop` and `orbis` through
`extract/postgres_utils.read_only_connection` (`SET TRANSACTION READ ONLY`); no patient identifier,
source code or row value was exported. The mapping configuration, the shadow reports
(`run_visit_detail_postgres_etl.py --mapping-shadow`) and the offline test suite are the machine
checks of the state described here. Re-measured read-only on 2026-12-21: `run_vocabulary_validation.py`
reports `checked=5 found=5 missing=0 valid=5`, `VocabularyRepository` reports
`Visit = 'Visit 20211216'` and `Type Concept = 'Type Concept 20260202'`, and
`OrbisCatalogResolver` resolves `movementtype = 157114` through catalog 12511 on the `dbuid` key to
exactly one `v_catalog_lang` entry (`lid = ATTENDANCE`, `shorttext = Anwesenheit`). On the same day,
by a second and separate explicit project-user instruction, those two measured strings were pinned as
`vocabulary_version` on both mapping records and both target concepts in
`mappings/visit_detail_mapping.json`, each with a `version_pinned_on` date and a
`version_pinning_basis` recording that the pin is not a clinical approval. Nothing in that re-measurement or in the pin constitutes a clinical decision: when both were recorded
the signature block in section 9 was still empty. The clinical decision is the separate signature of
2026-12-21 in section 9, recorded after and independently of the pin.
