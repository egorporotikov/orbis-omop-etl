# VISIT_OCCURRENCE concept approval record (VO-APPR-2026-12-21)

Status: **approved, signed and wired into the pipeline. Technically complete for the approved
mapping scope** (see section 9).

The signature in section 8 is an **electronic record of the approval the reviewer issued on
2026-12-21**, written down on the reviewer's instruction. No handwritten or graphical signature is
simulated or implied.

This record documents the clinical approval that activated the shared mapping engine for the
VISIT_OCCURRENCE pipeline. Before it, the concept ids lived only as constants inside
`transform/visit_occurrence_transform.py`; that hardcoding has been removed. The sibling decision
for VISIT_DETAIL (`VD-APPR-2026-12-18`, `docs/visit_detail_concept_approval_record.md`) is unchanged
and remains a separate decision.

## 1. What was approved

Reviewer instruction of 2026-12-21, reviewer **Egor Porotikov**:

| Source (`ORBIS.fall_status.fallstatus`, catalog 85656, `lid`) | Target concept | Meaning |
| --- | --- | --- |
| `11` | `9201` Inpatient Visit | `visit_concept_id` |
| `1` | `9202` Outpatient Visit | `visit_concept_id` |
| (no source code; provenance of the classification) | `32817` EHR | `visit_type_concept_id` |

The reviewer supplied the three mappings, the reviewer identity and the review date. Nothing else
in this document was dictated by the reviewer, and nothing here was inferred by the ETL
implementation to fill a gap.

## 2. Where the approval lives

* `mappings/visit_occurrence_mapping.json` is the only machine-read source of truth. It carries
  three approved registry records with `reviewed_by`, `reviewed_at`, `reviewed_as`,
  `decision_reference`, `approved_scope`, `approved_limitation`, and vocabulary versions pinned to
  the measured installed strings.
* `shared/visit_occurrence_mapping.py` reads the reviewer, the review date and the provenance
  **only** from `LocalMappingRegistry` records and validates every target concept against the
  installed vocabulary. It never accepts a reviewer or a date from anywhere else.
* `transform/visit_occurrence_transform.py` holds no concept id of its own. Without approved rules
  it leaves `visit_concept_id` and `visit_type_concept_id` null.

## 3. Installed vocabulary verification (read-only, measured 2026-12-21)

Measured through `shared/vocabulary/vocabulary_repository.VocabularyRepository` and
`run_vocabulary_validation.py` (exit 0):

| Concept | Name | Vocabulary | Domain | Standard | Valid | Installed version |
| --- | --- | --- | --- | --- | --- | --- |
| 9201 | Inpatient Visit | Visit | Visit | S | 1970-01-01 .. 2099-12-31 | `Visit 20211216` |
| 9202 | Outpatient Visit | Visit | Visit | S | 1970-01-01 .. 2099-12-31 | `Visit 20211216` |
| 32817 | EHR | Type Concept | Type Concept | S | 2020-08-20 .. 2099-12-31 | `Type Concept 20260202` |

None of the three carries an `invalid_reason`. The version pin is a technical guard against silent
vocabulary drift and is **not** a clinical approval; the mapping records say so in
`version_pinning_basis`.

## 4. Measured source semantics (aggregate only, no identifiers)

Read-only from `ORBIS.v_catalog_lang`, catalog 85656, language `de`, measured 2026-12-21:

| lid | shorttext | reading |
| --- | --- | --- |
| 0 | neut | neutral |
| **1** | **amb** | **ambulant (outpatient)** |
| 9 | not | not |
| 10 | vor | previous |
| **11** | **stat** | **stationär (inpatient)** |
| 12 | nach | after(-care) |
| 13 | teil | partial / day-care |
| 20 | verl | prolongation |
| 25 | bgl | accompanied |

All nine entries are leaf entries valid `0001-01-03 .. 4000-12-31`. The 6 distinct values measured
in `ORBIS.fall_status.fallstatus` on 2026-12-18 (5,510,370 non-null rows, 100 % `lid`, 0 % `dbuid`)
are a subset of these nine. The two labels underpinning the approval (`stat`, `amb`) therefore match
the two approved concepts; the label reading and the wording of `approved_scope` and
`approved_limitation` were recorded by the ETL implementation from this evidence.

Classification impact, aggregate and identifier-free, measured 2026-12-21:

Full population, measured read-only over the whole source schema on 2026-12-21 (no limit, no
sampling, no identifiers):

| Completed cases (`falltyp = 2`) | Count | Share |
| --- | --- | --- |
| total | 1,675,821 | 100 % |
| with at least one status row | 1,675,819 | ~100 % (2 cases have none) |
| classified inpatient (lid 11, by precedence) | 1,613,080 | 96.26 % |
| classified outpatient (lid 1 and no lid 11) | 201 | 0.012 % |
| status rows but neither approved code | **62,538** | **3.73 %** |

The two parts of the approval are therefore very unevenly used in this source: lid 1 appears on
205 completed cases in total, 4 of which also carry lid 11 and are reported as inpatient by the
reviewed precedence. This is an observation about the data, not a limit on the approval.

Earlier, weaker measurements stay on record: a 100,000-case `LIMIT` sample produced 93,585 / 15 /
6,400 (6.4 %) neither-code, and the class-representative 92-case / 89-person read-only frame used
for the A/B comparison in section 6 contains 30 inpatient, 30 outpatient, 30 unapproved-code and
2 no-status cases by construction. The full-population table above supersedes the sample figures.

## 5. Limits of this approval

* Only lid **11** and lid **1** are approved. The codes below stay unclassified: their cases remain
  `pending_classification` and are **never loaded** until a new decision covers them. In particular
  `teil` (13, partial/day-care) must not be read as inpatient or outpatient.

  | lid | shorttext | status | rows in `ORBIS.fall_status` | completed cases carrying it |
  | --- | --- | --- | --- | --- |
  | 0 | neut | unclassified, **never occurs in the source** | 0 | 0 |
  | 9 | not | unclassified, **never occurs in the source** | 0 | 0 |
  | 10 | vor | unclassified | 373,053 | 132,861 |
  | 12 | nach | unclassified | 126,094 | 121,526 |
  | 13 | teil | unclassified | 63,519 | 62,544 |
  | 20 | verl | unclassified | 42,241 | 0 (occurs only outside completed cases) |
  | 25 | bgl | unclassified, **never occurs in the source** | 0 | 0 |

  Cases carry several status rows, so the case column overlaps and does not sum to the 62,538
  unclassifiable cases in section 4.

* **No unclassified or unknown code can receive a concept.** `ApprovedVisitConceptRules.classify`
  returns `None` for anything outside the approved code set, so `visit_concept_id` stays null, and the
  validator excludes the case as `pending_classification` with
  `no approved inpatient or outpatient classification status (statuses: <code>)`. The candidate row can
  still carry the approved provenance type 32817, but the excluded report has no concept columns at all
  and excluded rows never reach a loader, so an unclassified case is never written; without resolved
  rules both concept columns are null. The shipped approval resolves the code set `{11 -> 9201,
  1 -> 9202}` and nothing else, and a further code can only enter it through a new registry record.
  Proved offline in `tests/test_visit_occurrence_mapping.py` and by feeding codes
  `0, 9, 10, 12, 13, 20, 25, 99, 43897, -1` through the shipped approval:
  `classify(10, 12, 13) -> None`, `classify(99) -> None`, all 11 synthetic cases
  `pending_classification`, and the set of concepts appearing anywhere was exactly `{9201, 9202}`.
* `9201` and `9202` are general visit-level concepts. They carry no ward, unit or care-setting
  detail; a unit is represented through `CARE_SITE`, never by narrowing the concept.
* `32817` (EHR) is a generic provenance type and carries no clinical information. Its approval here
  is separate from the VISIT_DETAIL decision that also uses 32817.
* A case carrying both lid 11 and lid 1 is reported as inpatient. That precedence is a reviewed rule
  and lives in `concept_roles.visit_concept_id.precedence`, not in code.
* Scope: completed cases only (`ORBIS.fall.falltyp = 2`), which is the pipeline's existing filter.
  The approval widened nothing.

## 6. Behaviour before and after (measured, identical data)

The same extracted frame (92 completed cases / 89 distinct persons, read-only) was run through the
old hardcoded transformation and through the registry-resolved rules:

| Aggregate | Old (hardcoded) | New (registry) |
| --- | --- | --- |
| candidate rows / valid rows | 92 / 60 | 92 / 60 |
| `included` / `pending_classification` | 60 / 32 | 60 / 32 |
| `visit_concept_id` 9201 / 9202 / null | 30 / 30 / 32 | 30 / 30 / 32 |
| `visit_type_concept_id` 32817 | 92 | 92 |

Aggregates are identical; `tests/test_visit_occurrence_mapping.py::ApprovedVisitConceptRulesTests`
keeps that equality pinned offline. Fail-closed proof: `--mapping-mode shadow --row-limit 100`
reports `0 valid visits` and 100 rows `pending_classification` with
`concept_rules_missing`, while `--row-limit 100` reports 100 valid visits with
`mapping_mode=approved, concepts_applied=True`.

## 7. Controlled-load procedure (read-only checks first)

```text
# 0. Aggregate readiness of all three pipelines, cannot write
python run_all_postgres_etl.py --row-limit 5

# 1. Aggregate mapping report of the now-approved mapping (read-only, applies nothing)
python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 100

# 2. One candidate through the whole chain, cannot write
python run_single_patient_end_to_end.py --candidate-scan-limit 5 --mapping-mode approved

# 3. Single-record dry-run through the real load path, still no write
python run_visit_occurrence_postgres_etl.py --visit-id <visit-id> --row-limit 1

# 4. Single-record write, all guards satisfied at once
python run_visit_occurrence_postgres_etl.py --visit-id <visit-id> --row-limit 1 --execute \
  --authorize-single-visit-load
```

Step 4 additionally needs approved rules resolved from the registry (or an explicit rules object);
without them the write path refuses before reading a row.

## 8. Signature block

This block records the approval the reviewer issued on 2026-12-21. It is an **electronic signature
record** (reviewer identity, date and approved scope as instructed by the reviewer), not a
handwritten or graphical signature, and it mirrors exactly what the registry records in
`mappings/visit_occurrence_mapping.json` carry: `reviewed_by: "Egor Porotikov"`,
`reviewed_at: "2026-12-21"`.

* Approved mappings: `11 -> 9201` (Inpatient Visit), `1 -> 9202` (Outpatient Visit),
  `visit_type_concept_id -> 32817` (EHR)
* Reviewed by: **Egor Porotikov**
* Review date: **2026-12-21**
* Scope confirmed: completed cases (`falltyp = 2`) classified through catalog 85656 lid 11 and lid 1
  only, with lid 11 taking precedence; the 2026-12-18 catalog binding is unchanged
* Limitation accepted: 9201 / 9202 are general visit-level concepts; wards are represented through
  `CARE_SITE`; codes 0, 9, 10, 12, 13, 20 and 25 stay unclassified and are not loaded
* Recorded: 2026-12-21 by the ETL implementation on the reviewer's instruction; modality is an
  electronic record, no simulated signature

The ETL implementation did not choose a concept, a reviewer, a date or a scope. It recorded the
approval it was given and the evidence it measured.

## 9. Technical completion of the approved scope

Marked **technically complete for the approved mapping scope** on 2026-12-21:

* Approval is machine-readable: three signed, version-pinned records in
  `mappings/visit_occurrence_mapping.json` plus `concept_roles` with the reviewed precedence.
* No concept is hardcoded: `transform/visit_occurrence_transform.py` and
  `validation/visit_occurrence_validation.py` contain no concept id; the five former module
  constants are removed and are asserted absent by a test.
* Rules come from the registry only, are validated against the installed vocabulary, and every
  failure mode raises before a row is read (`describe_visit_adapter_blockers` is empty for the
  shipped file; stripping the signature in memory re-blocks all three roles).
* Unclassified and unknown codes cannot obtain a concept (section 5).
* Behaviour is unchanged against the previous hardcoded pipeline on identical data (section 6).
* Read-only verification passes end to end: `--row-limit 100`, `--mapping-shadow --row-limit 100`
  (`comparison_baseline=approved_registry_rules`, differing 0), `--mapping-mode shadow`
  (fail-closed, 0 valid visits), `run_all_postgres_etl.py --row-limit 100` (3/3 stages,
  `writes=0`), `run_single_patient_end_to_end.py --mapping-mode approved` (9/9 stages, `writes=0`),
  `run_vocabulary_validation.py` (exit 0). Offline suite: 371 passed / 11 skipped and 371 OK.

Deliberately **not** part of this completion: any bulk or production load (no write has been
executed against `dev_omop.visit_occurrence` for this mapping; the write path stays behind
`--execute` plus `--authorize-single-visit-load` plus one explicit `--visit-id`), the unclassified
codes 0 / 9 / 10 / 12 / 13 / 20 / 25, `fallnr` as `visit_source_value`, and the optional VISIT
assignments. The `care_site_id` wiring that was open here on 2026-12-21 was decided the same day as
**CS-D9** and is implemented and measured in `docs/care_site_mapping_approval_record.md` §6c: it fills
the column from the first valid station of the case and **changes no concept mapping in this dossier** —
`visit_concept_id`, `visit_type_concept_id` and the precedence stay exactly as approved here.

## 10. Provenance

* Reviewer instruction of 2026-12-21 (mappings, reviewer identity, review date).
* Catalog label and coverage evidence: read-only PostgreSQL aggregates against `ORBIS.v_catalog_lang`
  and `ORBIS.fall_status` on 2026-12-21, recorded in `docs/README_technical.md`.
* Vocabulary evidence: read-only `dev_omop.concept` / `dev_omop.vocabulary` reads and
  `run_vocabulary_validation.py` on 2026-12-21.
* Machine-checked state: `tests/test_visit_occurrence_mapping.py`,
  `tests/test_catalog_binding_consolidation.py`.
* A/B evidence: identical extracted frame, old transformation versus registry-resolved rules,
  2026-12-21.
* Full-population classification breakdown and per-code counts: read-only aggregate queries with
  `SET TRANSACTION READ ONLY` over `ORBIS.fall` and `ORBIS.fall_status` on 2026-12-21; no row values,
  no identifiers and no patient data were read out or recorded.
* Signature recording: the reviewer instruction of 2026-12-21 that named the three mappings, the
  reviewer identity and the date, plus the instruction of the same day to record the signature field
  accordingly without simulating a handwritten signature.
