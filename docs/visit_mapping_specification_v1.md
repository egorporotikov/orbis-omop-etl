# ORBIS-to-OMOP CDM v5.4: VISIT_OCCURRENCE Mapping Specification

**Version:** 1.1
**Status:** Draft for clinical and source-system review  
**Scope:** ORBIS `fall`, `fall_aufenthalt`, `fall_ambu`, and `fall_status` to OMOP CDM v5.4 `VISIT_OCCURRENCE` and candidate `VISIT_DETAIL`  
**Implementation constraint:** Preserve the existing `falltyp = 2` transformation. This specification does not authorize or implement new mappings.

## 1. Purpose and governing distinction

This specification distinguishes a source **case** from a patient **encounter**. The MII Modul Fall conceptual model distinguishes stays and visits (FHIR `Encounter`) from an accounting case (FHIR `Account`), which can group multiple encounters, and from a medical case (FHIR `EpisodeOfCare`). Therefore, an ORBIS `fall` row must not be assumed to represent exactly one OMOP visit solely because it is called a “Fall.”

The MII model is a conceptual reference, not a direct ORBIS-to-OMOP crosswalk. The source-to-target rules below are candidates unless explicitly identified as existing pipeline behavior. All rules without clinical approval are marked **PENDING REVIEW**.

Reference: [MII Modul Fall – Beschreibung Modul FALL](https://www.medizininformatik-initiative.de/Kerndatensatz/Modul_Fall/BeschreibungModul.html) (accessed 2026-12-11).

## 2. Source entities and relationships

| ORBIS source | Relationship and evidence available | Mapping implication |
|---|---|---|
| `orbis.fall` | The current pipeline reads `fallid`, `persnr`, `aufndat`, `entldat`, and `falltyp`. The transformer creates one candidate row per source `fall` row. | Case-level source record and current visit candidate. Whether one `fall` equals one actual encounter is **PENDING REVIEW**. |
| `orbis.fall_aufenthalt` | Movement rows were associated with falls by `fallid` in the aggregate investigation. Rows have movement codes and timestamps. | May contain encounter-boundary or within-encounter activity evidence. Exact clinical meaning, cardinality, and whether rows are visits or details are **PENDING REVIEW**. |
| `orbis.fall_ambu` | No relationship, schema, or usage is documented in the project code or documentation reviewed for this specification. Its name alone does not establish its clinical meaning. | Candidate source for ambulatory encounter evidence only. Join key, cardinality, dates, and semantics are **PENDING REVIEW**. |
| `orbis.fall_status` | The existing pipeline associates status rows with `fall` by `fallid` and aggregates status values per fall. | Existing status-based visit classification is preserved. Statuses do not establish start/end boundaries. |

The relationships shown above are limited to those documented or used by the current project. In particular, do not assume `fall_ambu` joins on `fallid` until its schema and source-system relationship are confirmed.

## 3. `falltyp` values

The internal `orbis.falltypen` lookup confirms that `falltyp` represents **case status**. It is not an OMOP visit classification and does not by itself establish that an actual patient encounter occurred, whether it was inpatient or outpatient, or its boundaries. Encounter eligibility and target classification require separate evidence and approval.

| `falltyp` | Source-system meaning / evidence status | Separate ETL v1 decision | Reason | Existing VISIT_OCCURRENCE pipeline |
|---:|---|---|---|---|
| 0 | `geplanter Fall` — planned case | **DEFER** | `planned_case` | Remains unselected. The rule layer does not generate a visit or change extraction. |
| 1 | `aktueller Fall` — current case | **DEFER** | `current_case` | Remains unselected. Re-evaluate after completion in a future run; do not invent an end date. |
| 2 | `entlassener Fall` — discharged case | **INCLUDE** | `discharged_case` | Existing selection and transformation are preserved; only records passing the existing validation are included. |
| 3 | `stornierter Fall` — cancelled case | **EXCLUDE** | `cancelled_case` | Existing completed-case selection already excludes it. No OMOP deletion or replacement is performed. |
| 5 | `Altdaten-Übernahme` — historical data import | **PENDING_REVIEW** | `historical_import` | Remains unselected. Proposed future action is `INCLUDE_IF_VALID`, subject to separate review. |
| 7 | Project-provided label `Abrechnungsfall`; not observed in the verified `orbis.falltypen` lookup. | **OUT_OF_SCOPE** | `billing_case` | Remains unselected. This value is not a verified lookup definition. |
| Other values | No confirmed source-system meaning. | **PENDING_REVIEW** | `unknown_falltyp` | Never automatically included. |
| Missing value | No source code to classify. | **PENDING_REVIEW** | `missing_falltyp` | Never automatically included. |

The decisions are configured in [`config/falltyp_rules.yaml`](../config/falltyp_rules.yaml)
and evaluated by a separate non-invasive policy layer. Its metadata records
`source_system = ORBIS`, rule version `1.0`, decision status `PROPOSED`, and
approval status `PENDING_REVIEW`; reviewer and review date are unset. These
rules are not clinical approval and are not currently connected to extraction,
transformation, validation, or loading. In particular, `INCLUDE` for code 2
does not bypass the existing VISIT_OCCURRENCE validator. `EXCLUDE` for code 3
does not delete or replace existing OMOP records.

These confirmed labels describe case status only. They are not approved `VISIT_OCCURRENCE.visit_concept_id` values and must not be used as substitutes for encounter evidence or an inpatient/outpatient classification.

## 4. Confirmed movement catalog values

Catalog descriptions below were verified against `orbis.v_catalog_lang` by `dbuid`. These descriptions establish catalog labels only; they do **not** establish OMOP visit boundaries.

A separate aggregate comparison found that all 5,509,080 non-null
`fall_status.fallstatus` values (six distinct codes) match catalog 85656 by
`lid`, with no `dbuid` matches. This is supporting value correspondence only:
the source-owner-confirmed catalog binding and clinical meaning remain
**PENDING REVIEW**. See the [technical aggregate report](README_technical.md#aggregate-source-to-catalog-key-comparison-2026-12-17).

| `movementtype` | Catalog key | German description | Evidence limit |
|---:|---|---|---|
| 12516 | `ADMISSION` | `Aufnahme`; the long description refers to admission to hospital or a change in case status. | A candidate start event, not an approved visit start. |
| 12515 | `DISCHARGE` | `Entlassung`; the long description refers to discharge from hospital or a change in case status. | A candidate end event, not an approved visit end. |
| 157114 | `ATTENDANCE` | `Anwesenheit`; the long description describes presence during an inpatient or outpatient stay without treatment days and mentions readmission-related pseudo-stays. | Does not establish an encounter or visit boundary. |
| 159672 | `VACATIONTYPE1` | `Urlaub` (`shorttext` is `00`). | No rows with this code were observed for `falltyp = 1` in the investigated snapshot. No OMOP mapping is proposed. |

Other `movementtype` codes are outside this verified list and must not be interpreted by analogy.

## 5. Verified aggregate findings for `falltyp = 1`

These are findings from the read-only aggregate investigation of `fall`, `fall_aufenthalt`, and `v_catalog_lang`. They are snapshot-specific and are not estimates of clinical validity.

### 5.1 Counts

| Measure | Count |
|---|---:|
| `fall` rows with `falltyp = 1` | 3,369,543 |
| ADMISSION rows | 3,414,893, across 3,369,540 falls |
| ATTENDANCE rows | 4,734,612, across 3,369,540 falls |
| DISCHARGE rows | 5,254, across 5,248 falls |
| VACATIONTYPE1 rows | 0 |
| Falls with more than one ADMISSION row | 43,973; maximum 6 |
| Falls with more than one DISCHARGE row | 6; maximum 2 |

### 5.2 Chronological ordering

Chronology used non-null `beginn` values; equal timestamps were ordered by `fallaufenthaltid`. Counts below are adjacent transitions in that ordered event stream.

| Adjacent transition | Count |
|---|---:|
| ADMISSION → ATTENDANCE | 439,753 |
| ATTENDANCE → ADMISSION | 3,370,858 |
| ADMISSION → DISCHARGE | 1,281 |
| ATTENDANCE → DISCHARGE | 3,969 |
| DISCHARGE → ATTENDANCE | 203 |
| DISCHARGE → DISCHARGE | 4 |

There were 439,778 timestamped ADMISSION rows with any later ATTENDANCE row; 439,753 had that attendance before the next ADMISSION or DISCHARGE boundary event. The frequent ATTENDANCE → ADMISSION ordering does not support a simple assumption that all attendance rows follow an admission in the event stream.

### 5.3 Timestamp and interval consistency

- ADMISSION: 44,023 rows had no `beginn`; all ADMISSION rows had no `ende`.
- DISCHARGE: all 5,254 rows had `beginn`; all had no `ende`.
- ATTENDANCE: 4,690,553 rows had both `beginn` and `ende`; 44,054 had no `beginn` and 44,059 had no `ende`.
- `fall.entldat` was null for all 3,369,543 `falltyp = 1` rows in the snapshot.
- `fall.aufndat` was populated on 3,138,623 falls. Among admission rows with both dates present, 3,138,860 matched `aufndat` exactly, 255 were earlier, and 240 were later. At least one exact match existed for 3,138,601 of the 3,138,623 falls with `aufndat`.
- Using the nearest preceding ADMISSION and next DISCHARGE in the boundary-event sequence yielded 5,249 candidate admission-to-discharge segments across 5,247 falls. Of 6,161 complete ATTENDANCE intervals between such boundaries, 6,130 were contained and 31 were not.

The containment result applies only to intervals that already had both nearby candidate boundaries. It does not show that the candidate rule applies to other falls or attendance intervals. The missing `entldat` values also mean the `fall` header does not supply a complete start/end interval for this group.

## 6. Proposed source-to-target mapping matrix

The existing `falltyp = 2` transformation is described in the project [technical README](README_technical.md), [transformer](../transform/visit_occurrence_transform.py), and [validator](../validation/visit_occurrence_validation.py). “Existing” below records implementation behavior, not clinical approval.

| OMOP CDM v5.4 target | Current source or candidate rule | Status |
|---|---|---|
| `visit_occurrence_id` | Existing: normalized `fall.fallid`. One candidate per `fall` row; duplicate fall IDs are invalid. | Preserve for `falltyp = 2`; whether one ID per actual encounter is valid is **PENDING REVIEW**. |
| `person_id` | Existing: normalized `fall.persnr`. | Preserve for `falltyp = 2`; **PENDING REVIEW** for clinical/source-key confirmation. |
| `visit_concept_id` | Existing: aggregate `fall_status` by `fallid`; status 11 takes precedence and maps to 9201 (Inpatient Visit); otherwise status 1 maps to 9202 (Outpatient Visit). Other or missing classifications remain pending. | Preserve exactly for `falltyp = 2`; source status meaning and precedence are **PENDING REVIEW**. |
| `visit_start_date` | Existing: date portion of parsed `fall.aufndat`. | Preserve for `falltyp = 2`; relationship to encounter start is **PENDING REVIEW**. |
| `visit_start_datetime` | Existing: parsed `fall.aufndat` using the project’s day-first convention. | Preserve for `falltyp = 2`; relationship to encounter start is **PENDING REVIEW**. |
| `visit_end_date` | Existing: date portion of parsed `fall.entldat`; may be null. | Preserve for `falltyp = 2`; whether this is encounter discharge/end is **PENDING REVIEW**. |
| `visit_end_datetime` | Existing: parsed `fall.entldat`; may be null. | Preserve for `falltyp = 2`; whether this is encounter discharge/end is **PENDING REVIEW**. |
| `visit_type_concept_id` | Existing constant 32817 (EHR). | Preserve current behavior; provenance and suitability are **PENDING REVIEW**. |
| `provider_id` | Existing null. No reviewed provider crosswalk is documented. | Preserve null; any mapping is **PENDING REVIEW**. |
| `care_site_id` | Existing null. No reviewed care-site crosswalk is documented. | Preserve null; any mapping is **PENDING REVIEW**. |
| `visit_source_value` | Existing raw `fallid` text. | Preserve current behavior; source-identifier policy is **PENDING REVIEW**. |
| `visit_source_concept_id` | Existing 0; no approved source concept mapping is documented. | Preserve current behavior; any concept mapping is **PENDING REVIEW**. |
| `admitted_from_concept_id` | Existing 0. | Preserve current behavior; any mapping from admission details is **PENDING REVIEW**. |
| `admitted_from_source_value` | Existing null. | Preserve current behavior; any source mapping is **PENDING REVIEW**. |
| `discharged_to_concept_id` | Existing 0. | Preserve current behavior; any mapping from discharge details is **PENDING REVIEW**. |
| `discharged_to_source_value` | Existing null. | Preserve current behavior; any source mapping is **PENDING REVIEW**. |
| `preceding_visit_occurrence_id` | Existing null. No rule for ordering multiple encounters is approved. | Preserve current behavior; any linkage is **PENDING REVIEW**. |

**Selection rule:** retain the current `falltyp = 2` eligibility rule unchanged. Do not add `falltyp` values 0, 1, 3, or 5 to the output based only on their case-status labels. Their current exclusion is existing pipeline behavior, not a conclusion that these cases can never contain an actual encounter.

## 6.1 Centralized VISIT concept candidates and validation

The candidate mappings are centralized in
[`mappings/visit_occurrence_mapping.json`](../mappings/visit_occurrence_mapping.json)
and loaded through `LocalMappingRegistry`. The source field is
`ORBIS.fall_status.fallstatus`; the PostgreSQL extractor aliases this database
column to `fallstatusid` in its internal dataframe. Catalog 85656 was recorded as
a candidate and the binding was **confirmed by the project user on 2026-12-18**:
`catalog_binding` is now `verified` with `input_code_field` and
`mapping_code_field` both `lid`. The source values 1 and 11 are catalog `lid`
codes, not `dbuid`; a 2026-12-18 read-only aggregate analysis measured 100% `lid`
and 0% `dbuid` coverage over 5,510,370 status rows and 6 distinct codes, and that
measurement was treated as supporting evidence only — see
[Technical documentation](README_technical.md).

| Source code | Existing target | Central status | Mapping provenance |
|---:|---|---|---|
| 1 | 9202, Outpatient Visit | **PENDING_REVIEW** | Existing transformer behavior; catalog `lid` binding confirmed 2026-12-18; clinical approval pending. |
| 11 | 9201, Inpatient Visit | **PENDING_REVIEW** | Existing transformer behavior; catalog `lid` binding confirmed 2026-12-18; clinical approval pending. |

When both 1 and 11 occur for one fall, status 11 continues to take precedence.
This is preserved implementation behavior, not a claim that the clinical
precedence has been approved. Unknown and missing statuses do not receive a
central target. No `reviewed_by` or `reviewed_at` values are set, so the local
registry cannot treat these candidates as approved.

The shared vocabulary engine is used by
`validate_visit_target_concepts` to check the configured 9201, 9202, and 32817
targets for existence, expected name and vocabulary, domain, standard status,
invalid reason, validity dates, and installed vocabulary version. The current
configuration records each version as `UNVERIFIED`; no live ORBIS catalog or
OMOP vocabulary query was performed for this change. A missing concept,
metadata mismatch, invalid concept, expired concept, or version mismatch must
remain unresolved. The 9201 and 9202 concepts are in domain `Visit`; 32817
(`EHR`) is checked in domain `Type Concept`.

Shadow comparison is provided by `compare_visit_mapping_shadow`. It compares
the current transformed `visit_concept_id` with the shared resolver result and
returns aggregate counts only; it does not change candidate or load outputs.
Synthetic tests report 2 matching, 1 differing, and 2 unresolved in a fixture
covering resolved, unknown, and missing outcomes. Separate cases cover
ambiguous, unapproved, invalid-target, and vocabulary-version-mismatch results. With the
shipped confirmed binding and a synthetic `v_catalog_lang` fixture, the
five-record fixture reports 0 matching, 0 differing, and 5 unresolved: three
recognized values that now resolve to a catalog entry but stop at the
unapproved local mappings (`local_mapping_pending_review`), one unknown status,
and one missing status. A separate case restores a pending binding and confirms
the resolver still reports `catalog_field_binding_pending_review` without
querying the catalog. These counts describe
synthetic fixtures only, not ORBIS production records.

### Remaining mapping approvals

- ~~ORBIS source owner: confirm that `fall_status.fallstatus` is governed by catalog 85656.~~ Confirmed by the project user on 2026-12-18.
- ~~ORBIS source owner: identify the correct catalog `input_code_field` and `mapping_code_field` (`dbuid`, `lid`, or `cc`) using catalog data/schema evidence; do not assume equality with `dbuid`.~~ Confirmed as `lid` for both on 2026-12-18, after aggregate analysis excluded `dbuid` (`cc` is empty for this catalog).
- ORBIS source owner: explain the three catalog 85656 entries that never appear in `fall_status.fallstatus` (6 distinct source codes against 9 entries), and confirm the `de`-only localization for this catalog.
- Vocabulary steward: verify the installed vocabulary versions and target metadata for 9201, 9202, and 32817.
- Clinical reviewer: approve or reject the visit classification meanings and 11-over-1 precedence.
- Mapping owner: record provenance, approver, review date, and verified vocabulary version before changing either mapping to approved. No reviewer identity may be invented or inferred.

## 7. Candidate VISIT_DETAIL mappings

`fall_aufenthalt` may contain events or intervals that could support `VISIT_DETAIL`, but no such mapping is approved. Candidate fields, subject to source-schema and clinical review:

| Candidate source | Potential target use | Required confirmation |
|---|---|---|
| `fall_aufenthalt.fallaufenthaltid` | `visit_detail_id` candidate | Uniqueness, stability, and suitability as a target identifier. |
| `fall_aufenthalt.fallid` | Parent `visit_occurrence_id` candidate | Whether the parent `fall` is an actual visit and whether each movement row belongs to one visit. |
| `fall_aufenthalt.beginn`, `ende` | Detail start/end candidate | Meaning, null handling, temporal granularity, and whether rows are intervals versus point events. |
| `fall_aufenthalt.movementtype` | Detail classification/source value candidate | Approved mapping of each code; the catalog descriptions alone are insufficient. |
| Department, station, room, and bed identifiers, if used | Potential care-site/detail attributes | ORBIS hierarchy, identifier crosswalks, and OMOP target suitability. No concept mapping is asserted. |
| `fall_ambu` records | Possible ambulatory encounter or detail evidence | Schema, relationship to `fall`, actual-contact semantics, and whether the record duplicates or refines another encounter. |

The MII distinction between institution, department, and service-point contacts may inform review of organizational levels, but it does not itself determine the ORBIS-to-OMOP hierarchy.

## 8. Source-date selection uncertainties

1. The current pipeline uses `fall.aufndat` and `fall.entldat` for `falltyp = 2`. Preserve this behavior until an approved replacement is implemented.
2. The `falltyp = 1` aggregate shows a strong timestamp match between `fall.aufndat` and ADMISSION `beginn`, but that group’s clinical meaning is not established. This is corroborating evidence, not proof that either field is the OMOP encounter start.
3. `falltyp = 1` `fall.entldat` was null throughout the investigated snapshot, and DISCHARGE rows were sparse relative to falls. Do not impute an encounter end from an ATTENDANCE interval or assume the next available event closes the visit.
4. It remains unknown whether the movement timestamps represent actual contact times, administrative/status changes, billing events, or a mixture; how multiple admissions/discharges should be grouped; and how date-only versus datetime precision should be handled.
5. Date behavior for `falltyp = 0, 2, 3, 5` was not established by the `falltyp = 1` movement aggregates.

All alternative date-selection and event-pairing rules are **PENDING REVIEW**.

## 9. Open questions

- What encounter inclusion, exclusion, or replacement policy is approved for each confirmed `falltyp` case status, especially planned, current, cancelled, and historical-import cases?
- Does one `fall` represent a billing case, a medical case, one actual encounter, or a grouping that may contain multiple encounters?
- What are the authoritative keys, cardinalities, and business definitions for `fall_ambu`, `fall_aufenthalt`, and `fall_status`?
- Are ADMISSION and DISCHARGE actual encounter boundaries or case-status changes? How should multiple occurrences and missing discharge events be handled?
- What does ATTENDANCE represent operationally, including the described no-treatment-day and pseudo-stay cases?
- Are `fall_status` values 11 and 1 authoritative inpatient/outpatient classifications, and is the existing precedence rule approved when both occur?
- Which date fields define encounter start and end for each case type? Are null ends expected for open, cancelled, or non-encounter cases?
- Should `fall_aufenthalt` map to `VISIT_DETAIL`, additional `VISIT_OCCURRENCE` rows, or neither?
- How should ORBIS organization identifiers map to OMOP `CARE_SITE`, and which source level corresponds to institution, department, or service point?
- Which vocabulary concepts, source concepts, and visit-type concepts are approved for production?

## 10. Clinical approval checklist

- [ ] Clinical and ORBIS data owners approve encounter eligibility and lifecycle handling for all five confirmed `falltyp` case statuses.
- [ ] Clinical reviewers distinguish medical/accounting cases from actual patient encounters using the MII Modul Fall model.
- [ ] ORBIS source owner confirms keys, cardinalities, and meanings for `fall`, `fall_ambu`, `fall_aufenthalt`, and `fall_status`.
- [ ] Clinical reviewers approve or reject ADMISSION, DISCHARGE, and ATTENDANCE as visit/detail evidence, including multiple-event and missing-event cases.
- [ ] Clinical reviewers approve the current `fall_status` 11/1 classification and precedence, or document a replacement.
- [ ] Data owner approves start/end date fields and null-end behavior for every included case type.
- [ ] Vocabulary steward approves OMOP visit, visit-type, source, admission-origin, and discharge-destination concepts where applicable.
- [ ] Care-site owner approves any organization-level crosswalk.
- [ ] Decision, provenance, approver, and review date are recorded before changing any unapproved rule.

## 11. Recommended next implementation steps

1. Keep the existing `falltyp = 2` extraction, transformation, validation, and outputs unchanged while the separate rule layer is reviewed.
2. Obtain clinical/source review of the configured decisions and encounter eligibility policies; do not infer encounter semantics from status labels or movement descriptions.
3. Document verified `fall_ambu` and related-table keys/cardinalities without expanding access to patient-level data for this specification.
4. Approve encounter boundaries, date selection, status precedence, and handling of repeated/missing events before proposing code changes.
5. Only after approval, consider integrating the rule evaluator as a selection/decision layer ahead of existing visit validation; do not bypass the existing validation checks or alter concept mappings.
6. Design any `VISIT_DETAIL` and care-site mappings separately from the existing visit transformation, with explicit provenance and vocabulary review.
7. Validate future integration using synthetic fixtures and aggregate quality metrics; keep unapproved cases deferred or pending rather than assigning invented semantics.

## Project evidence

- [Technical README](README_technical.md): current `falltyp = 2` selection, status aggregation, date parsing, and output behavior.
- [VISIT_OCCURRENCE transformer](../transform/visit_occurrence_transform.py): current candidate field mappings and status precedence.
- [VISIT_OCCURRENCE validator](../validation/visit_occurrence_validation.py): current inclusion, exclusion, pending, and date checks.
