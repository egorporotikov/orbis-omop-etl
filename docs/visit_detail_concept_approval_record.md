# VISIT_DETAIL concept approval record (VD-APPR-2026-12-18)

> **STATUS: PENDING CLINICAL APPROVAL — NOT APPROVED, DO NOT LOAD.**
> No reviewer identity, no review date and no approval decision exists for either concept in this
> record. Nothing in this document authorizes a write. The mapping configuration stays
> `pending`, the approval adapter stays `activatable: false` and every load guard stays closed.

| Field | Value |
| --- | --- |
| Record id | `VD-APPR-2026-12-18` |
| Pipeline | VISIT_DETAIL (`mappings/visit_detail_mapping.json`) |
| Source scope | `ORBIS.fall_aufenthalt.movementtype = 157114` **and** `ORBIS.fall_aufenthalt.staytypeid = 11` |
| Target fields | `visit_detail_concept_id`, `visit_detail_type_concept_id` |
| Prepared | 2026-12-18, read-only, aggregate evidence only |
| Decision | **open** |
| Decided by / on | none / none |
| Machine-readable copy | `mappings/visit_detail_mapping.json` → `approval_proposal` |

## 1. What is being proposed

| Target field | Proposed concept | Name | Domain | Standard | Invalid | Valid | Installed vocabulary |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `visit_detail_concept_id` | **9201** | Inpatient Visit | Visit | S | null | 1970-01-01 … 2099-12-31 | `Visit 20211216` |
| `visit_detail_type_concept_id` | **32817** | EHR | Type Concept | S | null | 2020-08-20 … 2099-12-31 | `Type Concept 20260202` |

The pair was supplied by the project user as a **technical candidate** on 2026-12-18. This record
documents it and the evidence for and against it. It does not approve it.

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
| version pinned in config | **no — `UNVERIFIED`** | **no — `UNVERIFIED`** |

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

Nothing in section 7 is performed by this repository until step 1 has happened.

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

## 9. Signature block — currently empty and not signed

| Field | Value |
| --- | --- |
| Decision (A/B/C/D) | — |
| Approved concept pair | — |
| Reviewed by | — (must be a named person; never filled in by ETL engineering) |
| Reviewed at | — |
| Decision reference | — |
| Vocabulary versions accepted | — (`Visit 20211216`, `Type Concept 20260202` as measured) |
| Scope accepted | — (`movementtype = 157114`, `staytypeid = 11`) |
| Statement on the 9201 limitation in section 5 | — |

## 10. Remaining blockers

1. `visit_detail_concept_id:local_mapping_missing` — no reviewed mapping for 157114.
2. `visit_detail_type_concept_id:mapping_not_approved` — the 32817 record is still pending.
3. `visit_detail_type_concept_id:reviewer_identity_missing` — no `reviewed_by` / `reviewed_at` exists.
4. `visit_detail_type_concept_id:vocabulary_version_unverified` — config holds `UNVERIFIED`.
5. Separate, not part of the concept decision: the `staytypeid` → catalog 85656 source-owner
   confirmation is outstanding, so that binding stays `pending`.
6. Data-quality decision needed before a bulk run: 10 of 1 387 sampled rows lack a usable date
   boundary and 2 carry a far-future sentinel `ende`. Null end dates are already rejected; sentinel
   dates are not, and no rule has been invented for them.

## 11. Provenance

CDM v5.4 VISIT_DETAIL section and the OHDSI Type Concept vocabulary documentation (official,
retrieved 2026-12-18). Installed-vocabulary and ORBIS measurements are read-only PostgreSQL
aggregate queries against `dev_omop` and `orbis` through
`extract/postgres_utils.read_only_connection` (`SET TRANSACTION READ ONLY`); no patient identifier,
source code or row value was exported. The mapping configuration, the shadow reports
(`run_visit_detail_postgres_etl.py --mapping-shadow`) and the offline test suite are the machine
checks of the state described here.
