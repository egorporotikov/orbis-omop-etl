# ORBIS-to-OMOP CDM v5.4: VISIT_DETAIL Mapping Specification

**Version:** 1.0  
**Status:** Draft for clinical, source-system, and vocabulary review  
**Scope:** ORBIS `fall`, `fall_aufenthalt`, and `fall_status` to OMOP CDM v5.4 `VISIT_DETAIL`  
**Implementation constraint:** Candidate specification only. Do not automatically merge source intervals or change existing ETL code.

## 1. Purpose and parent-visit requirement

The OMOP CDM v5.4 `VISIT_DETAIL` table is optional and stores zero or more details for a `VISIT_OCCURRENCE`. Examples include movement between units during an inpatient visit. Each detail must have a valid parent `visit_occurrence_id`; a source `fallid` alone is not evidence that a valid parent visit exists.

Before creating a detail:

1. Resolve its source `fallid` to an approved `VISIT_OCCURRENCE`.
2. Verify that the parent visit exists and its `person_id` agrees with the source person.
3. Keep the detail within the approved parent visit's temporal bounds, or flag it for review.

The project’s current `falltyp = 2` pipeline is described in the [VISIT_OCCURRENCE Mapping Specification](visit_mapping_specification_v1.md). Its existing one-candidate-per-fall behavior is not clinical approval that every case is one encounter. Candidate details must not be loaded without a valid parent visit.

The official [OHDSI OMOP CDM v5.4 specification](https://ohdsi.github.io/CommonDataModel/cdm54#visit_detail) describes the table, its parent relationship, and the hierarchical relationship between visit and detail concepts.

## 2. Source relationships

| Source | Evidence and role | Candidate use and limits |
|---|---|---|
| `orbis.fall` | Case-level record with `fallid` and `persnr`; the existing visit pipeline selects `falltyp = 2`. | Candidate route to the parent visit and person. `falltyp` describes case status, not a `VISIT_DETAIL` concept or proof of an encounter. |
| `orbis.fall_aufenthalt` | Contains movement rows associated with `fallid`, including `fallaufenthaltid`, `movementtype`, `staytypeid`, `beginn`, `ende`, and organization identifiers. | Candidate detail interval source. Exact clinical grain, whether intervals are contiguous care, and whether a source row equals a detail remain **PENDING REVIEW**. |
| `orbis.fall_status` | Status records associated with `fall` by `fallid`; the existing visit pipeline aggregates them for visit classification. | Does not establish detail boundaries or row-level equivalence with `fall_aufenthalt`. Do not use a case-level status row as a detail interval. |

## 3. Confirmed movement codes

| `movementtype` | Catalog description | Use in this specification |
|---:|---|---|
| 12516 | `ADMISSION` | Point-event candidate only; not an approved detail interval or visit start. |
| 12515 | `DISCHARGE` | Point-event candidate only; not an approved detail interval or visit end. |
| 157114 | `ATTENDANCE` | Candidate interval source when both `beginn` and `ende` are present. |
| 157115 | `ABSENCE` | Confirmed label; its relationship to attendance intervals and detail boundaries is **PENDING REVIEW**. It was not included in the interval transition statistics below. |

Catalog descriptions establish labels, not OMOP concepts or visit boundaries. Do not assign concept IDs based on movement codes alone.

The aggregate source-key comparison found complete `dbuid` coverage for
`fall_aufenthalt.movementtype`; the candidate `movementtypebegin` and
`movementtypeend` columns had no matches against either key in catalog 12511.
This supports the observed key correspondence but does not establish an
authoritative source-field binding. Counts and limitations are in the
[technical aggregate report](README_technical.md#aggregate-source-to-catalog-key-comparison-2026-12-17).

## 4. `staytypeid` and catalog 85656

Catalog 85656 contains the following codes and descriptions:

| `staytypeid` candidate | Catalog 85656 description |
|---:|---|
| 1 | Ambulant |
| 10 | Vorstationär |
| 11 | Stationär |
| 12 | Nachstationär |
| 13 | Teilstationär |
| 20 | `z.Zt. verlegt` |

The aggregate findings show `staytypeid = 11` in the analyzed intervals. The catalog labels support interpreting this value as *stationär*, but the source schema does not explicitly bind the `fall_aufenthalt.staytypeid` column to catalog 85656. A separate catalog 85665 uses code 13 for `halbstationär`, so the catalog binding and code 13 interpretation must be confirmed by the ORBIS data owner. **PENDING REVIEW.**

`staytypeid` is not an OMOP visit/detail concept ID. Do not copy its numeric value into an OMOP concept field.

## 5. Verified interval transition statistics

The existing read-only aggregate analysis used:

```text
movementtype = 157114
staytypeid = 11
beginn IS NOT NULL
ende IS NOT NULL
ende < 2100-01-01
```

Rows were ordered within `fallid` by `beginn`, `ende`, `fallaufenthaltid`; `LAG()` compared each interval with its predecessor. No `falltyp` filter was applied. These are aggregate transition counts, not patient-level results. The findings apply only to this filtered population.

### 5.1 Input intervals

- **6,308,215** qualifying intervals across **1,667,528** falls.
- No null `fallid` values or reversed intervals were found in this filtered set.
- One interval lacked a department identifier and one lacked a station identifier. Neither appeared in a counted consecutive pair; the transition-level missing-organization category was zero.

### 5.2 Consecutive location and time transitions

Organization categories are exclusive: if either interval lacks a department or station identifier, the transition is classified as missing identifiers. The other categories require complete identifiers. Temporal categories are exact: touching means current `beginn = previous ende`; overlap means current `beginn < previous ende`; a gap means current `beginn > previous ende`.

| Location transition | Consecutive pairs | Falls with this transition | Touching | Overlapping | Positive gap |
|---|---:|---:|---:|---:|---:|
| Same department, same station | 2,962,606 | 1,502,520 | 2,929,990 | 77 | 32,539 |
| Same department, different station | 1,017,952 | 783,371 | 1,004,410 | 89 | 13,453 |
| Different department | 660,129 | 382,336 | 647,353 | 394 | 12,382 |
| Missing organization identifiers | 0 | 0 | 0 | 0 | 0 |
| **Total** | **4,640,687** | **1,615,045** | **4,581,753** | **560** | **58,374** |

Falls can have transitions in multiple location categories; the fall counts are not additive.

Positive gap distribution across all location categories:

| Positive gap | Consecutive pairs |
|---|---:|
| Up to 5 minutes | 140 |
| Over 5 minutes to 1 hour | 398 |
| Over 1 hour to 24 hours | 12,713 |
| Over 24 hours | 45,123 |
| **All positive gaps** | **58,374** |

The mean positive gap was approximately **5.75 days** and the maximum was **80 days, 23 hours, 58 minutes**. Among same-department/same-station transitions, 122 positive gaps were at most 5 minutes, 407 at most 1 hour, and 9,825 at most 24 hours. These are cumulative sensitivity counts, not approved merge thresholds.

## 6. Candidate grouping rules

All rules in this section are **PENDING REVIEW**. No interval should be merged automatically.

1. **Start with one source attendance interval as one candidate detail segment.** Require the source row to meet the reviewed eligibility rule, have valid endpoints, and resolve to a valid parent visit.
2. **Same department and same station:** touching or overlapping intervals are the strongest aggregate-supported grouping candidates. The analysis found 2,930,067 such transitions. This count does not prove continuous care or authorize merging.
3. **Station transfer (same department, different station):** treat as a candidate boundary when the detail grain is station-level. If the approved detail grain is department-level, a transfer may instead remain within one detail. Confirm the intended grain before mapping.
4. **Department transfer:** treat as a candidate boundary between details. Do not assume a department change starts a new `VISIT_OCCURRENCE`; the parent encounter must be resolved separately.
5. **Temporal gaps:** retain a boundary by default. Thresholds of 5 minutes, 1 hour, and 24 hours are provided only for sensitivity analysis; the aggregate contains many gaps over 24 hours.
6. **Overlapping intervals:** do not merge automatically. Flag overlaps for duplicate, concurrent, or source-timing review.
7. **Missing organization identifiers:** do not assume a location match. Keep the segment ungrouped or pending until source identifiers are resolved.
8. **ABSENCE events:** do not use them to split, extend, or merge attendance details until their timing and clinical meaning are confirmed.

Grouping must not cross a parent `VISIT_OCCURRENCE`, even when location and time otherwise match.

## 7. Source-to-target mapping matrix

These are candidate source mappings only. **PENDING REVIEW** means there is no approved clinical, source-system, or vocabulary rule. No OMOP Concept IDs are proposed in this specification.

| OMOP CDM v5.4 `VISIT_DETAIL` column | Candidate ORBIS source or rule | Status / constraint |
|---|---|---|
| `visit_detail_id` | `fall_aufenthalt.fallaufenthaltid` for one-to-one source-row details; a grouped detail would require a separately approved stable identifier. | **PENDING REVIEW:** verify uniqueness, stability, integer range, and grouped-row lineage. |
| `person_id` | Inherit from the valid parent visit and cross-check against `fall.persnr`. | Required to match the parent visit. |
| `visit_detail_concept_id` | No approved mapping. `staytypeid` and `movementtype` are source classifications, not OMOP concept IDs. | **PENDING REVIEW:** select only a valid Visit-domain concept with approved parent/child hierarchy. |
| `visit_detail_start_date` | Date portion of `fall_aufenthalt.beginn`. | **PENDING REVIEW:** preserve date/time consistency with start datetime. |
| `visit_detail_start_datetime` | `fall_aufenthalt.beginn`. | **PENDING REVIEW:** confirm source time meaning and precision. |
| `visit_detail_end_date` | Date portion of `fall_aufenthalt.ende`. | **PENDING REVIEW:** do not impute missing or sentinel end dates. |
| `visit_detail_end_datetime` | `fall_aufenthalt.ende`. | **PENDING REVIEW:** confirm source time meaning, precision, and parent-boundary consistency. |
| `visit_detail_type_concept_id` | No approved provenance/type concept identified. | **PENDING REVIEW:** do not reuse another table’s type concept without approval. |
| `provider_id` | No source provider mapping established for the candidate detail. | Leave unavailable unless a reviewed source link and crosswalk exist. |
| `care_site_id` | Candidate crosswalk from `oebeneid_station` or `oebeneid_department`. | **PENDING REVIEW:** choose the correct organizational level and map it to an existing OMOP `CARE_SITE`; do not use raw IDs as OMOP IDs. |
| `visit_detail_source_value` | Preserve source movement/type values, such as `movementtype` and `staytypeid`, using a documented format. | **PENDING REVIEW:** retain traceability without implying a standard concept. |
| `visit_detail_source_concept_id` | No approved source-concept mapping. | Do not invent a concept ID; use the approved unknown/unmapped convention only after CDM governance review. |
| `admitted_from_concept_id` | No approved mapping from these movement intervals. | **PENDING REVIEW:** do not infer origin from ADMISSION alone. |
| `admitted_from_source_value` | No confirmed corresponding source field identified for the candidate interval. | Leave null unless a direct source field is validated. |
| `discharged_to_concept_id` | No approved mapping from these movement intervals. | **PENDING REVIEW:** do not infer destination from DISCHARGE alone. |
| `discharged_to_source_value` | No confirmed corresponding source field identified for the candidate interval. | Leave null unless a direct source field is validated. |
| `preceding_visit_detail_id` | Candidate link to the preceding detail within the same valid parent visit after grouping and ordering are approved. | **PENDING REVIEW:** do not link across parent visits or unresolved intervals. |
| `parent_visit_detail_id` | No nested detail relationship established. | Leave null unless a source hierarchy and nesting use case are approved. |
| `visit_occurrence_id` | The ID of the valid parent `VISIT_OCCURRENCE` reached through `fallid`. | Required: reject or hold a candidate when no valid parent visit exists; do not assume raw `fallid` is always a valid parent ID. |

## 8. The 19 OMOP CDM v5.4 columns

The target must contain all 19 columns, in the official CDM v5.4 schema:

1. `visit_detail_id`
2. `person_id`
3. `visit_detail_concept_id`
4. `visit_detail_start_date`
5. `visit_detail_start_datetime`
6. `visit_detail_end_date`
7. `visit_detail_end_datetime`
8. `visit_detail_type_concept_id`
9. `provider_id`
10. `care_site_id`
11. `visit_detail_source_value`
12. `visit_detail_source_concept_id`
13. `admitted_from_concept_id`
14. `admitted_from_source_value`
15. `discharged_to_concept_id`
16. `discharged_to_source_value`
17. `preceding_visit_detail_id`
18. `parent_visit_detail_id`
19. `visit_occurrence_id`

The schema is not a request to populate unsupported fields with invented values. Apply the official v5.4 datatype, nullability, and foreign-key requirements during implementation.

## 9. Data quality requirements

- Require a valid, existing parent `visit_occurrence_id` for every detail; validate the parent’s person and temporal bounds.
- Validate `visit_detail_id` uniqueness and range, and retain lineage to every source row when grouping is approved.
- Validate `beginn` and `ende`; flag missing, reversed, sentinel, or out-of-parent intervals. The transition statistics cover only non-null endpoints with `ende < 2100-01-01`.
- Keep date columns consistent with their datetime columns.
- Preserve and validate source `movementtype`, `staytypeid`, `fallid`, and `fallaufenthaltid` without treating source codes as OMOP concepts.
- Validate organization identifiers and the reviewed department/station-to-`CARE_SITE` crosswalk.
- Validate concept IDs against the installed vocabulary and the applicable Visit-domain hierarchy before loading.
- Report touching, overlapping, gap, transfer, and missing-identifier conditions as aggregate quality metrics. Do not silently deduplicate or merge them.

## 10. Open questions

- Does every qualifying `ATTENDANCE` interval represent time at a location, or can it encode administrative/status time?
- Is catalog 85656 definitively bound to `fall_aufenthalt.staytypeid`? How should the alternate catalog 85665 code 13 be distinguished?
- Does `fallaufenthaltid` uniquely identify an interval and remain stable across source extracts?
- Should station changes create separate details, or should detail records be grouped at department level?
- What causes the observed overlaps, and are they true concurrent intervals, duplicates, or timestamp corrections?
- Do exact touching endpoints mean continuous presence? What time tolerance, if any, is approved?
- What do `ABSENCE` events represent and how do they relate temporally to attendance intervals?
- Which valid parent visits are eligible, and how should a detail be handled if a source interval crosses parent visit boundaries?
- Which Visit-domain concepts and visit-type concepts are approved for details? No concept IDs are selected here.
- Which organization level is the appropriate `CARE_SITE` for each detail?

## 11. Clinical approval checklist

- [ ] Confirm the clinical definition and eligibility of an ORBIS attendance interval as a visit detail.
- [ ] Confirm that every output detail has a valid parent `VISIT_OCCURRENCE` and matching person.
- [ ] Confirm the binding of `staytypeid` to catalog 85656 and resolve catalog 85665 code 13 ambiguity.
- [ ] Approve treatment of same-station, station-transfer, department-transfer, touching, overlapping, and gapped intervals.
- [ ] Approve handling of `ABSENCE`, missing organization identifiers, and sentinel/missing dates.
- [ ] Approve source-row identity or grouped-detail ID strategy and lineage.
- [ ] Approve concept IDs and the Visit-domain hierarchy; record vocabulary version and provenance.
- [ ] Approve the `CARE_SITE` level and crosswalk.
- [ ] Record reviewer, decision, provenance, and review date before implementation.

## 12. Recommended implementation steps

1. Keep the current PERSON and VISIT_OCCURRENCE pipelines unchanged.
2. Confirm the parent visit eligibility and the `staytypeid` catalog binding with the ORBIS source owner.
3. Obtain clinical approval for detail grain, transfer handling, temporal tolerances, overlap handling, and ABSENCE semantics.
4. Approve concept and care-site crosswalks without inferring Concept IDs from ORBIS codes.
5. Implement only after approval, preserving source-row lineage and enforcing the parent-visit constraint.
6. Validate with synthetic fixtures and aggregate-only quality checks; never merge intervals automatically.

## References

- [OHDSI OMOP Common Data Model v5.4 – VISIT_DETAIL](https://ohdsi.github.io/CommonDataModel/cdm54#visit_detail)
- [VISIT_OCCURRENCE Mapping Specification](visit_mapping_specification_v1.md)
