# CARE_SITE mapping approval record (CS-APPR-2026-12-21)

Status: **CARE_SITE is technically closed for the measured identity mapping, and CS-D9 (the
VISIT_OCCURRENCE case unit) is validated — see section 11. The terminological
classification stays open and unapproved.** All nine decisions CS-D1 … CS-D9 were taken by the reviewer
on 2026-12-21 and are recorded as electronic records; none of them opens the terminological gate. The
ETL implementation named no reviewer of its own, approved nothing and mapped no orgatype code.

Config: `mappings/care_site_mapping.json` (version 1.4, `approval.status: pending`, `decision_register`
holding CS-D1 … CS-D9 with `reviewed_by: "Egor Porotikov"`, `reviewed_at: "2026-12-21"`, `closure`,
`unit_reference_policy`, `visit_occurrence_unit_rule` and `prepared_changes` — see 6a, 6b, 6c and 10)
Machine check: `tests/test_care_site_mapping.py` (47 checks),
`tests/test_visit_occurrence_care_site.py` (38 checks), `tests/test_care_site_reconciliation.py`
Read-only report: `python run_care_site_reconciliation.py --mapping-report`

## 1. The two mappings CARE_SITE actually needs

| Kind | What it maps | Needs a reviewer? | State today |
| --- | --- | --- | --- |
| Identity mapping | `ORBIS.orgaebene.oebeneid` → `care_site_id`, plus the two text columns | No: it is a primary-key copy, no clinical meaning | **verified by read-only measurement**, already present in the target |
| Terminological mapping | `ORBIS.orgaebene.orgatype` → `place_of_service_concept_id` | **Yes: it assigns a clinical/organizational category** | **impossible today**, see section 5 |

Keeping these apart is the reason CARE_SITE is *not* wired into `LocalMappingRegistry` for its
primary key: the registry stores source-code-to-concept decisions and would force a fake concept
onto an identity mapping. The registry is therefore present but empty (`mappings: []`), and the
contract refuses any approved mapping while `approval.status` is `pending`.

## 2. Identity mapping: measured evidence (read-only, 2026-12-21)

Column pairs (from `mappings/care_site_mapping.json`, cross-checked against the installed table):

| Target column | Source column | Evidence |
| --- | --- | --- |
| `care_site_id` | `orgaebene.oebeneid` | integer identity, no renumbering |
| `care_site_name` | `orgaebene.oebenename` | text copy |
| `care_site_source_value` | `orgaebene.oebenekurz` | text copy |
| `place_of_service_concept_id` | – | NULL in all 9,838 target rows |
| `place_of_service_source_value` | – | NULL in all 9,838 target rows |
| `location_id` | – | NULL in all 9,838 target rows |

`run_care_site_reconciliation.py --levels department,station` (exit 0, `clean=true`):

| Metric | Value |
| --- | --- |
| orga units in the attendance scope | 482 |
| units aligned (id, name and source value all equal) | 478 |
| units missing in target | 0 |
| name mismatches / source-value mismatches | 0 / 0 |
| negative source ids absent from target (expected) | 4 |
| target duplicate ids / orphan target rows | 0 / 0 |

Whole-population counts (aggregate only):

| Measure | Source | Target |
| --- | --- | --- |
| rows | 9,843 orgaebene rows | 9,838 care_site rows |
| distinct ids | 9,843 | 9,838 |
| negative ids | 5 | 0 |
| null names / null short names | 0 / 0 | 0 / 0 |
| units never referenced by attendances | 9,361 | – |
| rows with `place_of_service_concept_id` | – | 0 |
| rows with `location_id` | – | 0 |

**Conclusion:** the reconciled scope needs no target change and no CARE_SITE loader. That is the
state `AGENTS.md` already describes, now measured for the attendance scope as well.

## 3. Organization levels and the source side

`ORBIS.fall_aufenthalt` carries four orga-level columns (19,103,764 attendance rows):

| Level | Column | Filled rows | Negative placeholder rows | Distinct negative ids | In CARE_SITE scope |
| --- | --- | --- | --- | --- | --- |
| department | `oebeneid_department` | 14,499,310 | 7,388,819 | 3 | yes |
| station | `oebeneid_station` | 7,969,436 | 42,251 | 1 | yes |
| room | `oebeneid_room` | 4,474,637 | – | – | no |
| bed | `oebeneid_bed` | 4,387,010 | – | – | no |

Every non-null reference resolves in `orgaebene` (0 dangling). Of the 482 in-scope units, **196 have
a closed validity period** and **232 carry `(INAKTIV)` in their name** (805 such rows exist in the
whole target table).

The level rules that decide which column fills `care_site_id` are now central in
`care_site_level_rules` in the mapping file (`none` / `station` / `department` /
`station_then_department`, default `none` at the time of this measurement — superseded by CS-D2, see 6a).
Moving them there changed no behaviour: an A/B run of the
old and the new resolution over 2,000 real read-only station/department pairs × 4 rules and 10
synthetic edge cases produced **0 differences**, and the full 19-column VISIT_DETAIL output is
identical for all four rules.

## 4. What the code does with the shared engine

* `shared/vocabulary/care_site_contract.py` validates the configuration and refuses: a pending
  candidate that carries a concept, an approved mapping while the decision is pending, a reviewer
  name in a pending configuration, a concept column mapped by the identity mapping, and any attempt
  to loosen the `reject_negative_ids` / `require_signed_32_bit_integer` guards from configuration.
* `shared/care_site_mapping.py` resolves the identity mapping, reads `LocalMappingRegistry`, and
  validates every configured concept through `ConceptLookup` / `VocabularyRepository`, including the
  installed vocabulary version. With the shipped file it returns an empty concept map and 12 named
  blockers; it never falls back to a hardcoded concept id.
* `transform/visit_detail_transform.py` and `run_single_patient_end_to_end.py` read the level rules
  from the configuration instead of hardcoding them, with a drift guard against the module constants.

## 5. Why the terminological mapping cannot be approved from measurements

* **The Place of Service vocabulary is not installed.** `dev_omop.vocabulary` has no `Place of
  Service` row and `dev_omop.concept` contains 0 such concepts (measured 2026-12-21). There is no
  target concept to point at.
* **The catalog that holds the semantics has no labels.** `ORBIS.orgaebene.orgatype` matches catalog
  **44133** exactly: 20 entries, 20 of 20 distinct orgatype values covered as `dbuid` and as `lid`,
  language `de` only — but `shorttext` is **NULL in all 20 entries** and `lid` is a synthetic
  `ORGATYPE_<n>` placeholder. There is nothing readable to base a concept decision on.
* **The orgatype values in the attendance scope are four codes**, all unreadable for the same reason:

  | orgatype | in-scope units | in target | names marked `(INAKTIV)` |
  | --- | --- | --- | --- |
  | 44155 | 206 | 206 | 161 |
  | 44147 | 128 | 127 | 55 |
  | 44152 | 84 | 84 | 25 |
  | 44161 | 64 | 61 | 16 |

Proposing a concept from a unit name would violate the project rule against label or text
similarity, so none is proposed. `pending_target_candidates` keeps
`target_concept_id: null` and `vocabulary_version: "UNVERIFIED"`.

## 6. Decisions a reviewer has to take (concrete questions)

| ID | Question to answer | Status |
| --- | --- | --- |
| **CS-D1** | Which concept fills `place_of_service_concept_id`, and from which vocabulary — given that Place of Service is not installed and catalog 44133 has no labels? Options: (a) keep it NULL, (b) set 0 (CDM "not mapped"), (c) install a vocabulary and decide per orgatype after the source owner supplies the 20 labels. | **decided 2026-12-21: (b) 0**, see 6a |
| **CS-D2 (F4a)** | Which level fills `care_site_id` on VISIT_OCCURRENCE/VISIT_DETAIL: station, department, or station-then-department? | **decided 2026-12-21: station_then_department**, see 6a |
| **CS-D3** | The 4 negative placeholder ids (7,388,819 department rows, 42,251 station rows): map them to a real unit, or keep `care_site_id` null forever? | **decided 2026-12-21: stay NULL, documented as its own DQ cause**, see 6b |
| **CS-D4** | May `care_site_id` reference a unit with a closed validity period (196 of 482) or a name marked `(INAKTIV)` (232 of 482)? | **decided 2026-12-21: allowed when the identity is verified**, see 6b |
| **CS-D5** | Is `location_id` wanted at all? `dev_omop.location` has 0 rows and `orgaebene` has no address columns. | **decided 2026-12-21: stays NULL, LOCATION handled separately**, see 6b |
| **CS-D6 (F4b)** | Accept the installed 6-column CARE_SITE shape without `organization_id` (deviation from CDM v5.4), or change the target and repopulate? | **decided 2026-12-21: documented deviation, no DDL**, see 6b |
| **CS-D7** | Is a CARE_SITE insert path needed at all, given that every unit referenced by attendances already exists in the target? | **decided 2026-12-21: no loader; reconciliation stays mandatory**, see 6b |
| **CS-D8** | CS-D1 decided 0, but all 9,838 installed rows hold NULL. Updating them is a write to `dev_omop.care_site` and needs an authorised change; the instruction of 2026-12-21 forbade touching the existing rows. | **decided 2026-12-21: prepare only, no execution without separate authorisation**, see 6b |

## 6a. CS-D1 and CS-D2: recorded decisions and their measured effect

The reviewer **Egor Porotikov** took both decisions on **2026-12-21** and asked for them to be recorded
formally. They are written here and in `mappings/care_site_mapping.json` (`decision_register`,
`care_site_level_rules.decision`, `column_defaults`) as the **electronic record of that decision** — no
handwritten signature is simulated. The record is **scope-bound by design**: `approval.status` stays
`pending`, `approval.reviewer` stays `null`, `mappings` stays empty, the catalog 44133 binding stays
`pending`, and the contract refuses any value other than the sentinel 0 as a column default. The two
signatures therefore approve **nothing** beyond CS-D1 and CS-D2; `tests/test_care_site_mapping.py`
asserts exactly that (`test_the_two_recorded_decisions_grant_nothing_else`).

**CS-D2 — `care_site_id` is filled from the station first, the department otherwise.**
Implemented as `care_site_level_rules.default_rule = "station_then_department"` in the central
configuration and as `CARE_SITE_RULE_DEFAULT` in `transform/visit_detail_transform.py`; the drift
guard refuses the pair if only one of the two places changes, and the contract refuses a
`default_rule` that its recorded decision does not cover. Measured effect (read-only, whole source
table, 19,103,764 attendance rows):

| Scope | rows | from station | department fallback | `care_site_id` filled | stays null | rows with a negative unit |
| --- | --- | --- | --- | --- | --- | --- |
| pipeline scope (`movementtype = 157114 AND staytypeid = 11`) | 6,402,841 | 6,395,506 | 6,990 | **6,402,496 (99.9946 %)** | 345 | 0 |
| outside pipeline scope | 12,700,923 | 1,531,679 | 330,034 | 1,861,713 (14.66 %) | 10,839,210 | 7,388,819 |
| whole table | 19,103,764 | 7,927,185 | 337,024 | 8,264,209 (43.26 %) | 10,839,555 | 7,388,819 |

Loader safety of the new default, measured against the installed target: the 157 distinct units the
rule would use in pipeline scope are **all 157 present in `dev_omop.care_site`, 0 absent, 0 attendance
rows would be rejected** by the loader's existing foreign-key guard. Inside the pipeline scope no row
carries a negative unit, so CS-D3 does not limit this decision; the negative placeholders only appear
outside the scope the pipeline transforms.

VISIT_OCCURRENCE kept `care_site_id` null at the time of CS-D2: a fall spans several attendances and
the then current fall-level extraction carried no single organization unit, so no unit could be
selected. That position was superseded later on 2026-12-21 by **CS-D9**, which decides the case-level
unit as the first valid station of the case (section 6c). CS-D2 itself stays unchanged for
VISIT_DETAIL (attendance level).

**CS-D1 — `place_of_service_concept_id` takes the CDM sentinel 0 ("not mapped"); no place-of-service
terminology is assigned.** Recorded as `column_defaults` in the configuration and validated against
the installed vocabulary: concept `0` is `No matching concept`, `vocabulary_id "None"`, `domain_id
Metadata`, not a standard concept, installed vocabulary version `v5.0 29-AUG-26` — measured read-only
and pinned in `target_concepts` with `requires_standard: false`. `run_care_site_reconciliation.py
--mapping-report` confirms it live: `"place_of_service_column_default": {"concept_id": 0, "
decision_reference": "CS-D1", "clinical_meaning": false, "confirmed_against_installed_vocabulary":
true}`.

0 is a **formal** decision about a column, not a clinical mapping, and the contract keeps it that way:
a column default must state `clinical_meaning: false`, must be listed in `target_concepts` so the
vocabulary check can confirm it, may not carry reviewer keys, and **any value other than 0 is refused
while `approval.status` is pending** — a real place-of-service concept has to go through the approved
mappings, so a decision like CS-D1 can never be smuggled in as a default. `mappings` stays empty, the
orgatype binding stays pending, and `terminology_activatable` stays false; the two remaining questions
(copying the raw orgatype code into `place_of_service_source_value`, and any real concept) stay pending
candidates. The installed rows keep NULL until CS-D8 is answered.

## 6b. CS-D3 … CS-D8: evidence, options and technical recommendation (measured 2026-12-21)

Nothing in this section is decided. It exists so a reviewer can answer each item without re-measuring.
All numbers are read-only aggregates over the real schemas on 2026-12-21; the pipeline scope is always
`movementtype = 157114 AND staytypeid = 11` (6,402,841 attendance rows, 6,402,496 of them with a
`care_site_id`).

### CS-D3 — negative placeholder organization ids — **decided 2026-12-21**

* **Meaning.** ORBIS stores "no unit" as a negative number instead of NULL. The question is whether
  those rows get a real unit, or whether `care_site_id` stays null for them forever.
* **Implementation state.** **Decided on 2026-12-21: they stay NULL.** `reject_negative_ids` is
  code-enforced (the contract refuses to turn it off), so a negative id never becomes a `care_site_id`.
  Since CS-D3 the placeholder is its own data-quality cause: the transform labels it
  `negative_unit_placeholder` (an id that is no valid OMOP integer is labelled `unit_out_of_range`), and
  the VISIT_DETAIL quality report reports `care_site_negative_unit_placeholder` and
  `care_site_unit_out_of_range` as separate metrics.
* **Evidence.** Four distinct negative ids: department `-400` (7,346,568 rows, 5,275,928 falls),
  station `-101` (42,251 rows, 41,105 falls), department `-300` (37,854 rows), department `-100`
  (4,397 rows); bed and room have no negative rows. **All four have 0 rows inside the pipeline scope.**
* **Options.** (a) keep null forever; (b) ask the source owner what each placeholder means and resolve
  the ones that stand for a real unit; (c) record them as a data-quality finding only.
* **Recommendation.** (a) plus (c): keep null and document. A placeholder carries no unit information,
  so any substitution would be invented; and inside the approved scope it changes nothing (0 rows).
* **Effect on closure.** Does not block CARE_SITE closure. It only matters if the VISIT_DETAIL scope is
  widened beyond movementtype 157114 / staytypeid 11, where 7.4 M rows would be affected.

### CS-D4 — expired units and `(INAKTIV)` names — **decided 2026-12-21**

* **Meaning.** May `care_site_id` point at an orga unit whose validity is closed, or whose name carries
  `(INAKTIV)`?
* **Implementation state.** **Decided on 2026-12-21: referencing them is allowed, provided the identity
  is verified.** Recorded as `unit_reference_policy` in the configuration
  (`allows_expired_units: true`, `allows_inactive_named_units: true`,
  `requires_identity_verification: true`, the last one not switchable from configuration). Identity
  verification is enforced twice: the VISIT_DETAIL loader rejects a `care_site_id` that is absent from
  target `CARE_SITE`, and the reconciliation measures id/name/source-value alignment.
* **Evidence (pipeline scope).** Of the 157 units actually used: **1 expired** unit covering
  **11,599 rows (0.18 %)** and **60 units with an `(INAKTIV)` name** covering **1,041,508 rows
  (16.27 %)**; either condition: 60 units / 1,041,508 rows.
* **Options.** (a) allow the reference (historical fact: the attendance really happened on that unit);
  (b) forbid it and null those references; (c) forbid it only for new (future-dated) loads.
* **Recommendation.** (a). A CARE_SITE row is a dimension entry, not a validity-checked fact table;
  answering "no" would delete the organization of 16.27 % of the in-scope attendances and destroy
  history for a naming convention that the source itself maintains.
* **Effect on closure.** Does not block closure; it is a documented behaviour. If the reviewer prefers
  (b), that is a transformer change plus a re-measurement, not a target change.

### CS-D5 — LOCATION — **decided 2026-12-21**

* **Meaning.** Whether `care_site.location_id` should ever be filled, i.e. whether an orga unit gets an
  address in OMOP.
* **Implementation state.** **Decided on 2026-12-21: `location_id` stays NULL, LOCATION is handled
  separately.** Nothing was implemented: the identity mapping keeps the column null and there is no
  LOCATION extraction in the repository. `dev_omop.location` has **0 rows**.
* **Evidence.** `orgaebene` itself has no address columns. The source does have an `adresse` table
  (3,023,891 rows) with `strasse/plz/ort` and an `oebeneid` link: **969 of 9,843 orga units** have a
  current address (1,663 linked rows), and of the **157 units used in the pipeline scope, 151 have a
  current address, 6 have none, but 112 have more than one current address row** and 1 unit has two
  different PLZ. Two address types dominate the links (`adressartnr` 1: 966 rows, 99: 693 rows) and, as
  elsewhere in this datalake, the type labels are not readable.
* **Options.** (a) keep `location_id` null; (b) build LOCATION from `adresse` and accept an address-type
  preference rule; (c) build LOCATION only for the units a reviewer names.
* **Recommendation.** (a) for this closure. LOCATION is a separate project: 74 % of the usable units
  (112 of 151) have several current address rows, so a rule that picks one needs the semantics of
  `adressartnr` — the same missing-label problem as the orgatype catalog — and it would need a write to
  an empty target table. Do not mix it into the CARE_SITE closure.
* **Effect on closure.** None if answered (a). It is the only open item that would need a new
  extraction plus a new loader.

### CS-D6 (F4b) — missing `organization_id` — **decided 2026-12-21**

* **Meaning.** The installed `dev_omop.care_site` has 6 columns and no `organization_id`, so it deviates
  from CDM v5.4; the question is whether to accept that.
* **Implementation state.** **Decided on 2026-12-21: known schema deviation, documented, no DDL.**
  `validation/care_site_validation.py` pins the installed 6-column contract, the ETL never references
  `organization_id`, and the `cdm_deviations` entry now carries
  `status: accepted_known_deviation` with `action: documented only; no DDL change and no repopulation`.
* **Evidence.** The source side would be available: `orgaebene.organameid` is filled in **all 9,843
  rows** with only **20 distinct** values (in the pipeline scope: all 157 units map to just **2**
  distinct organizations); `betriebsstellenid` is filled in only 165 rows. So an organization dimension
  is small and buildable — but the target column does not exist.
* **Options.** (a) accept the deviation; (b) `ALTER TABLE` the target and populate it; (c) accept it now
  and revisit if a CDM-validator/OMOP tooling requirement appears.
* **Recommendation.** (a) now, with (c) as the trigger. Adding a column to a populated target is a
  schema change plus a repopulation of 9,838 rows — an authorised database-administration action, and
  with 2 distinct organizations in scope the analytical gain today is minimal.
* **Effect on closure.** None; the deviation is measured, documented and asserted by tests.

### CS-D7 — does a CARE_SITE loader need to exist? — **decided 2026-12-21**

* **Meaning.** Whether `load/` must grow a CARE_SITE insert path.
* **Implementation state.** **Decided on 2026-12-21: no loader, the reconciliation stays mandatory.**
  Still deliberately absent: `tests/test_care_site_mapping.py` asserts that `load/care_site_load.py`
  does not exist and that no source file contains an UPDATE against `care_site`; `closure.required_checks`
  keeps `run_care_site_reconciliation.py` as a compulsory check.
* **Evidence.** The target is already complete for our purpose: 9,838 rows, 9,838 distinct ids,
  0 duplicates, 0 negatives, 0 rows without an `orgaebene` match, and every unit the pipeline uses is
  present (157 of 157 in scope; 478 of 482 across department+station, the 4 absent being the negative
  placeholders of CS-D3). 9,361 orga rows are never referenced at all.
* **Options.** (a) keep it absent and keep `run_care_site_reconciliation.py` as the guard; (b) add an
  idempotent loader that only fills gaps; (c) add a loader that repopulates (would renumber nothing but
  would rewrite 9,838 rows).
* **Recommendation.** (a). A loader would be a verified no-op today and would create a second write
  path to a table that other teams already own. Reopen only if the reconciliation reports a missing
  unit inside the pipeline scope — it currently reports 0.
* **Effect on closure.** None; this is the item that lets the closure say "no loader needed" with
  evidence instead of assumption.

### CS-D8 — applying the decided 0 to the installed rows — **decided 2026-12-21**

* **Meaning.** CS-D1 says the column default is 0, but all 9,838 installed rows hold NULL. Filling them
  is a write to `dev_omop.care_site`.
* **Implementation state.** **Decided on 2026-12-21: prepare only, never execute here.** The plan is
  recorded in `prepared_changes` (statement, preconditions, verification steps, the measured planned row
  count 9,838) with `execution_authorised: false`; the contract refuses a prepared change that claims
  execution authority, and `test_no_care_site_write_path_exists_anywhere` proves no source file updates
  `care_site`. Nothing was executed.
* **Evidence.** Installed state: 9,838 rows, `place_of_service_concept_id` NULL in 9,838, `= 0` in 0,
  any other value in 0; `location_id` set in 0. Concept 0 exists (`No matching concept`, vocabulary
  `None`, domain `Metadata`, version `v5.0 29-AUG-26`, not a standard concept), so an update to 0 is
  referentially safe. CDM v5.4 expects the column NOT NULL, so a strict CDM validator flags the NULLs.
* **Options.** (a) leave NULL (status quo, documented deviation); (b) authorised bulk
  `UPDATE ... SET place_of_service_concept_id = 0 WHERE place_of_service_concept_id IS NULL` with
  backup and row count verification; (c) wait until a CDM-conformance run requires it.
* **Recommendation.** (b) as a separate, explicitly authorised change outside these pipelines — it is
  one statement, but it is a write to 9,838 production rows and must not be smuggled into an ETL run.
  Until it happens, keep (a) as the documented state.
* **Decision (2026-12-21).** Prepared only, execution withheld until a separate authorisation.
* **Effect on closure.** This is the only CS-D item that stands between "CARE_SITE closed" and "fully
  CDM-conformant target content" — and it needs an authorised write, not a code change.

## 6c. CS-D9 — the case-level unit for VISIT_OCCURRENCE — **decided 2026-12-21**

* **Question CS-D2 left open.** CS-D2 decided which orga level fills `care_site_id` on an *attendance*.
  A hospital case (VISIT_OCCURRENCE) spans several attendances and `ORBIS.fall` has no orga column of
  its own, so the case needed its own decision: the first station, the last station, or none.
* **Decision (2026-12-21).** `dev_omop.visit_occurrence.care_site_id` takes the **first valid station of
  the case**: every `ORBIS.fall_aufenthalt` row of the case (`fallid`) is ordered by `beginn` (an
  attendance without a start sorts last) and, on equal starts, by the primary key
  `fallaufenthaltid`; the first `oebeneid_station` that is a positive signed 32-bit integer **and** is
  installed in `dev_omop.care_site` wins. A case without such a station keeps `care_site_id` NULL.
  Decided by **Egor Porotikov**, recorded as an electronic record on the reviewer's instruction of
  2026-12-21; it mirrors `visit_occurrence_unit_rule` and `decision_register` in
  `mappings/care_site_mapping.json`.
* **What it is not.** It is an identity reference, not a clinical statement: no concept is involved,
  `clinical_meaning` is `false`, and the ward is represented through `CARE_SITE`. It changes no VISIT
  concept mapping (`visit_concept_id`, `visit_type_concept_id` stay exactly as approved), it does not
  touch `dev_omop.visit_detail.care_site_id` (CS-D2 `station_then_department` stays), and it approves no
  orgatype code: `approval.status` stays `pending`, `mappings` stays empty.
* **Measured effect (read-only, 2026-12-21, all completed cases).** 1,675,821 completed cases
  (`falltyp = 2`) own 10,040,317 attendances. **1,675,683 cases (99.9918 %) receive the first valid
  station**, 138 cases have no station on any attendance and stay NULL. No completed case has only
  negative placeholder stations, **no positive station id of any attendance is absent from
  `dev_omop.care_site`** (0 units, 0 cases), so the mandatory target check never moved a case to a later
  station; 126 distinct stations are used. 36,974 cases carry at least one attendance with a NULL
  `beginn`, which the configured nulls-last order places after every dated attendance.
* **Verified on a bounded sample.** A read-only pipeline run over 100 completed cases (866 attendance
  rows, 58 distinct station candidates, all installed) produced one assignment per case,
  100 × `first_valid_station`, 0 negative or out-of-range ids, 0 ids absent from the target, and an
  **identical result against an independent SQL implementation of the same rule (0 disagreements)**.
  Repeating the read produced the same assignments (deterministic order). The transformed
  `visit_concept_id` / `visit_type_concept_id` columns are byte-identical with and without the case
  unit, and the target counts (`care_site` 9,838, `visit_occurrence` 1, `person` 1,640,270,
  `visit_detail` 1) were unchanged before and after — nothing was written.
* **Implementation.** `mappings/care_site_mapping.json` (`visit_occurrence_unit_rule`), guards in
  `shared/vocabulary/care_site_contract.py` (station column only, no department fallback, positivity and
  target verification not switchable, ordering restricted to `beginn` + `fallaufenthaltid`, no concept
  key allowed in the block), selection in `transform/visit_occurrence_care_site.py`, database reads in
  `extract/visit_care_site_postgres_extract.py` (row bound raises instead of truncating, because a
  dropped attendance could hide the first valid station), orchestration in
  `shared/visit_care_site_resolution.py`, application in
  `transform_visit_occurrence(..., care_site_assignments=...)`, and the loader refuses a `care_site_id`
  that is absent from target `CARE_SITE`. Without assignments every visit reports
  `case_units_not_extracted` and stays NULL.

## 7. What happens after an approval

CS-D2 is already implemented and does not need a signature to work; it is a structural decision about
which column supplies a primary key, not a terminological one. For a terminological approval the steps
stay the same:

1. Set `approval.status`, `reviewer` and `reviewed_at` in `mappings/care_site_mapping.json` (only the
   reviewer may do this), bind the orgatype catalog by adding `mapping_code_field`, and add the
   approved concept to `target_concepts` + `mappings`. A `column_defaults` entry cannot substitute for
   this: anything other than the sentinel 0 is refused while the configuration is pending.
2. `python run_care_site_reconciliation.py --mapping-report` must show
   `"terminology_activatable": true` with an empty blocker list and
   `"place_of_service_vocabulary_installed": true`.
3. Only then may a transformer consume the resolved concepts; until then it applies nothing, and
   `place_of_service_concept_id` cannot be written by any pipeline in this repository. Applying the
   decided 0 to the installed rows is a separate, authorised write (CS-D8), not a transformer change.

## 8. Signature block

**CS-D1 … CS-D9 — electronic record of the decisions the reviewer issued on 2026-12-21**, written down
on the reviewer's instruction and mirroring `decision_register` in `mappings/care_site_mapping.json`. It
simulates no handwritten signature, and it is not a terminological approval.

* Decided by: **Egor Porotikov**
* Date: **2026-12-21**
* **CS-D1:** `place_of_service_concept_id` = **0**, the CDM *not-mapped* placeholder — explicitly
  **non-clinical**, no place-of-service concept, no vocabulary assignment.
* **CS-D2:** `care_site_id` default rule = **`station_then_department`** (station first, department
  otherwise; no usable positive unit → null).
* **CS-D3:** negative placeholder organization ids **stay NULL** and are documented as their own
  data-quality cause (`negative_unit_placeholder`).
* **CS-D4:** historical and today-inactive units **may be referenced**, provided their identity is
  verified (id present in target `CARE_SITE`, enforced by the loader, measured by the reconciliation).
* **CS-D5:** `location_id` **stays NULL**; LOCATION is handled as a separate project.
* **CS-D6:** the missing `organization_id` is documented as a **known schema deviation**; **no DDL
  change**, no repopulation.
* **CS-D7:** **no CARE_SITE loader** is implemented; `run_care_site_reconciliation.py` stays the
  mandatory check.
* **CS-D8:** the controlled UPDATE from NULL to concept 0 is **prepared only** (`prepared_changes`,
  `execution_authorised: false`); **no execution without a separate authorisation**.
* **CS-D9:** `dev_omop.visit_occurrence.care_site_id` = **the first valid station of the case** (attending
  rows ordered by `beginn` nulls last then `fallaufenthaltid`; positive 32-bit station id that exists in
  target `CARE_SITE`; no such station → NULL). No VISIT concept mapping changes, and
  `dev_omop.visit_detail.care_site_id` keeps the CS-D2 rule.
* **Explicit scope of this record:** the nine CARE_SITE decisions above. It does **not** approve any of
  the 20 orgatype codes of catalog 44133, it does **not** verify the catalog binding, it does **not**
  invent any clinical or terminological assignment, it does **not** change `approval.status` (still
  `pending`, `approval.reviewer` still `null`), it does **not** change any existing `care_site_id`, and
  it changes **no other approval status anywhere** in this repository.
* Still open after this record: the **terminological classification** of `orgatype` (all 20 codes
  pending), `place_of_service_source_value`, LOCATION (CS-D5 as its own project) and the **execution** of
  CS-D8.

The terminological part of CARE_SITE remains **unsigned and unapproved**: `mappings` is empty, the
orgatype catalog binding is `pending`, `terminology_activatable` is `false`, and only a reviewer may
change `approval.status`.

## 9. Provenance

* Read-only PostgreSQL aggregates with `SET TRANSACTION READ ONLY` against `ORBIS.orgaebene`,
  `ORBIS.fall_aufenthalt`, `ORBIS.v_catalog_lang`, `dev_omop.care_site`, `dev_omop.location`,
  `dev_omop.concept` and `dev_omop.vocabulary`, 2026-12-21. No identifiers, unit names or patient
  values were printed or stored.
* `run_care_site_reconciliation.py` (exit 0, `clean=true`) on 2026-12-21, and its
  `--mapping-report` showing the CS-D1 sentinel confirmed against the installed vocabulary.
* CS-D2 impact and target coverage measured read-only on 2026-12-21 (6a): 19,103,764 attendance rows
  in total, 6,402,841 in pipeline scope, 157 distinct units used, 0 absent from the target.
* `run_all_postgres_etl.py --row-limit 100` under the new default: `care_site_from_station=100`,
  `care_site_unit_absent=0`, `care_site_negative_unit_placeholder=0`,
  `care_site_unit_out_of_range=0`, `writes=0`.
* `run_single_patient_end_to_end.py --candidate-scan-limit 5 --mapping-mode approved` without any
  `--care-site-rule` flag: `care_site stage ok: care_site_rule=station_then_department
  pipeline_fills_care_site_id=1 unit_referenced=1 target_care_site_rows=1`, 9/9 stages ok, `writes=0`.
* A/B comparison of the old and the new CARE_SITE level resolution on 2,000 real read-only
  station/department pairs plus 10 synthetic edge cases: 0 differences (the rule itself was unchanged;
  only the default switched from `none` to `station_then_department`).
* Target structure measured through the SQLAlchemy inspector: the installed `dev_omop.care_site`
  has 6 columns and no `organization_id`.
* Evidence for 6c, all read-only on 2026-12-21: `ORBIS.fall_aufenthalt.fallaufenthaltid` is the table
  primary key (declared) and `fallid` links the attendance to `ORBIS.fall` (no declared foreign key);
  over all 1,675,821 completed cases and their 10,040,317 attendances, 1,675,683 cases receive the first
  valid station, 138 have no station, 0 cases have only negative placeholder stations, 0 positive station
  ids are absent from `dev_omop.care_site`, 126 distinct stations are used, 36,974 cases carry an
  attendance with a NULL `beginn`.
* Bounded read-only pipeline verification on 2026-12-21 (100 completed cases, 866 attendance rows,
  58 distinct station candidates): 100 × `first_valid_station`, 0 negative or out-of-range ids, 0 ids
  absent from target, 0 disagreements against an independent SQL implementation of the same rule,
  identical assignments on a repeated read, identical concept columns with and without the case unit,
  target counts unchanged (`care_site` 9,838, `visit_occurrence` 1, `person` 1,640,270,
  `visit_detail` 1) and `writes=0` in every runner.
* Evidence for 6b, all read-only on 2026-12-21: negative placeholder ids by level (department `-400`
  7,346,568 rows / 5,275,928 falls, station `-101` 42,251 / 41,105, department `-300` 37,854,
  department `-100` 4,397; bed and room none) with **0 rows in pipeline scope**; expiry and
  `(INAKTIV)` state of the 157 in-scope units (1 expired unit / 11,599 rows, 60 `(INAKTIV)` units /
  1,041,508 rows); `ORBIS.adresse` (3,023,891 rows) joined through `adresse.oebeneid` (969 of 9,843
  units with a current address, 151 of the 157 in-scope units, 112 of them with several current rows,
  address types 1 and 99 dominating); `orgaebene.organameid` filled in 9,843 of 9,843 rows with 20
  distinct values (2 in pipeline scope) and `betriebsstellenid` in 165 rows; installed
  `dev_omop.care_site` place-of-service state (9,838 NULL, 0 zero, 0 other) and `dev_omop.location`
  with 0 rows.

## 10. Technical completion of the identity mapping scope (2026-12-21)

With CS-D1 … CS-D8 recorded, **CARE_SITE is technically closed for the measured identity mapping**.
`closure.status = technically_closed_for_identity_mapping` states the scope, and the scope is exactly
this: `care_site_id <- orgaebene.oebeneid`, `care_site_name <- oebenename`,
`care_site_source_value <- oebenekurz`, the CS-D2 level rule that fills `visit_detail.care_site_id`, and
the CS-D9 case rule that fills `visit_occurrence.care_site_id`.

| Closed item | Evidence | Guard |
| --- | --- | --- |
| Identity mapping correct and complete for the referenced units | 9,838 target rows, 9,838 distinct ids, 0 duplicates, 0 negatives, 0 rows without an `orgaebene` match; 478 of 482 referenced units aligned on id+name+source value, the 4 absent are the CS-D3 placeholders | `run_care_site_reconciliation.py` (exit 0, `clean=true`), required by `closure.required_checks` |
| Every unit the pipeline references exists in the target | 157 of 157 units used in pipeline scope present, 0 absent, 0 rows the loader would reject | loader FK guard + reconciliation |
| `care_site_id` filled per CS-D2 | 6,402,496 of 6,402,841 in-scope rows (99.9946 %), 345 null, 0 negative units | drift guard + `tests/test_care_site_mapping.py` |
| `visit_occurrence.care_site_id` filled per CS-D9 | 1,675,683 of 1,675,821 completed cases (99.9918 %) get the first valid station, 138 cases have no station; 0 positive station ids absent from target; 0 disagreements against an independent SQL implementation on a 100-case read-only run | contract guards (station only, positivity and target verification not switchable) + `tests/test_visit_occurrence_care_site.py` + loader FK guard |
| Placeholders per CS-D3 | own DQ cause `negative_unit_placeholder`, 0 rows affected inside the pipeline scope | contract (guard cannot be loosened) + report metrics |
| Expired / inactive units per CS-D4 | 1 expired unit (11,599 rows) and 60 `(INAKTIV)` units (1,041,508 rows) referenced, all identity-verified | `unit_reference_policy` + loader FK guard |
| LOCATION per CS-D5 | `location_id` null in 9,838 rows, `dev_omop.location` 0 rows, no extraction added | config + absence tests |
| Schema deviation per CS-D6 | 6 installed columns, no `organization_id`; source could supply 20 organizations | `care_site_validation` contract + `cdm_deviations` |
| No loader per CS-D7 | `load/care_site_load.py` absent; a loader would be a verified no-op | `test_no_care_site_write_path_exists_anywhere` |
| CS-D8 prepared, not executed | planned 9,838 rows, statement + preconditions + verification recorded, `execution_authorised: false` | contract refuses any prepared change claiming authority |

**Deliberately not closed.** The terminological classification stays open: `Place of Service` is not
installed, catalog 44133 has no readable labels, all 20 orgatype codes are pending, `mappings` is empty,
`approval.status` is `pending` and `terminology_activatable` is `false`. CS-D5 (LOCATION as its own
project), CS-D8 execution (separate write authorisation) and the accepted CS-D6 deviation stay open as
recorded. Closing the identity mapping closes nothing else.

## 11. CS-D9 validation record — CARE_SITE and VISIT_OCCURRENCE technically closed (2026-12-21)

This section records the **validation** of the already recorded CS-D9 decision. It changes no mapping
rule, no scope, no reviewer field and no signature: `visit_occurrence_unit_rule`, `decision_register`,
`open_decisions` and every CS-D1 … CS-D8 entry are exactly as recorded on 2026-12-21, `approval.status`
is still `pending` with `approval.reviewer: null`, `mappings` is still empty and `mappings/*.json` of the
VISIT pipelines was not touched (`1 -> 9202`, `11 -> 9201`, type concept `32817`; VISIT_DETAIL
`157114 -> 9201` and `32817`).

**Validation status of CS-D9: validated.**

* **Offline suite:** **459 passed / 11 skipped** (`python -m pytest tests`) and **459 OK**
  (`python -m unittest discover -s tests`) on 2026-12-21. The 11 skipped are the opt-in PostgreSQL
  integration tests, which need both `PERSON_LOADER_POSTGRES_INTEGRATION=1` and a throwaway
  `PERSON_LOADER_TEST_DATABASE_URL`. CS-D9 is pinned by `tests/test_visit_occurrence_care_site.py`
  (38 checks) plus the new loader guard in `tests/test_visit_occurrence_postgres_loader.py`
  (`test_care_site_reference_absent_from_target_is_refused`); the CS-D2 default stays pinned by
  `tests/test_care_site_mapping.py` (47 checks).
* **Bounded read-only run (100 completed cases):** 866 attendance rows, 58 distinct station candidates,
  all installed in the target; one assignment per case, `first_valid_station` for all 100, 0 negative,
  0 out-of-range and 0 ids missing from `dev_omop.care_site`; a second identical read produced the same
  assignments (stable order) and an **independent SQL implementation of the same rule agreed on every
  case (0 disagreements)**. `visit_concept_id` / `visit_type_concept_id` are identical with and without
  the case unit.
* **Required read-only checks, all green on 2026-12-21:** `run_care_site_reconciliation.py
  --mapping-report` (exit 0, `clean=true`, `config_version 1.4`), `run_all_postgres_etl.py --row-limit 100`
  (3/3 stages ok, `care_site_rule=CS-D9 care_site_from_first_station=100`, VISIT_DETAIL still
  `station_then_department`, `writes=0`), `run_single_patient_end_to_end.py --candidate-scan-limit 5
  --mapping-mode approved` (9/9 stages ok, `care_site_states={'first_valid_station': 1}`, `writes=0`),
  `run_visit_occurrence_postgres_etl.py --mapping-mode approved --row-limit 100`,
  `run_vocabulary_validation.py` (exit 0), and both `--mapping-shadow` reports
  (`applied_to_transformation=false`).

**Measured CARE_SITE coverage (read-only, 2026-12-21).**

| Scope | Coverage | Nulls | Units used vs target |
| --- | --- | --- | --- |
| Installed target population | 9,838 rows = 9,838 distinct ids, 0 duplicates, 0 negative ids, matches `orgaebene` on id + name + source value | — | 478 of 482 referenced units aligned, the 4 absent are the CS-D3 negative placeholders |
| VISIT_OCCURRENCE per **CS-D9** (all completed cases) | **1,675,683 of 1,675,821 cases = 99.9918 %** get the first valid station (10,040,317 attendances read) | 138 cases have no station on any attendance | **0 positive station ids absent from `dev_omop.care_site`**, so the mandatory target check never moved a case to a later station; 126 distinct stations used |
| VISIT_DETAIL per **CS-D2** (pipeline scope movementtype 157114 AND staytypeid 11) | 6,402,496 of 6,402,841 attendance rows = 99.9946 % | 345 rows | 157 of 157 units present, 0 rows the loader would reject |
| `place_of_service_concept_id` per CS-D1 | sentinel 0 decided, **applied to 0 of 9,838 rows** (all NULL) — CS-D8 execution not authorised | 9,838 | concept 0 confirmed in the installed vocabulary |
| `location_id` per CS-D5 | not populated by decision | 9,838 | `dev_omop.location` has 0 rows |

**Remaining limitations (unchanged by this validation).**

1. `place_of_service_concept_id` is still NULL in all 9,838 rows; the decided 0 needs the authorised
   CS-D8 change, which no pipeline in this repository may execute.
2. The terminological classification of `orgatype` stays unsigned: `Place of Service` not installed,
   catalog 44133 without labels, all 20 codes pending, `terminology_activatable: false`.
3. LOCATION is a separate project (CS-D5); `location_id` stays NULL.
4. 138 completed cases keep a NULL `visit_occurrence.care_site_id` because no attendance of the case
   carries a station; per CS-D9 there is **no** department fallback and nothing is invented.
5. The decided order sorts an attendance without `beginn` last (36,974 cases have at least one): if the
   only station of such a case sits on that undated attendance, a dated station wins. This is the
   documented consequence of `nulls last`, not a defect, and it changed no result in the measurements.
6. `dev_omop.visit_detail` currently holds one row (`visit_detail_id` 10518, concepts 9201/32817,
   `care_site_id` 17062, parent visit 6350) while `docs/etl_progress.md` and `AGENTS.md` record that
   `load/visit_detail_load.py` was never executed against `dev_omop`. **The provenance of that row is
   unexplained and must be clarified before any further VISIT_DETAIL load**; this session wrote nothing,
   so it was not created here.
7. CS-D6 stays an accepted documented deviation (no `organization_id` in the installed table).

**Scope of this record.** Validation evidence only. No mapping rule, contract guard, decision scope,
reviewer field or signature was changed; no database write, no bulk load and no commit or push happened —
`dev_omop` counts were identical before and after every command
(`care_site` 9,838, `visit_occurrence` 1, `visit_detail` 1, `person` 1,640,270, `location` 0).
