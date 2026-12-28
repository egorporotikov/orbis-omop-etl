# ORBIS OMOP ETL

ETL pipeline for mapping ORBIS data to OMOP CDM.

## PERSON CSV transformation

The CSV-only PERSON workflow reads `persnr`, `gebdat`, `geschlecht` and, when
present, `sex`, plus optional `storno_datum` with pandas. It writes all 18
OMOP PERSON columns for `dev_omop.person` to a CSV; it does not connect to or
modify PostgreSQL. `storno_datum` is used only for cancellation handling and
is never included in the PERSON output. `persnr` is normalized to a signed
32-bit integer for `person_id` and retained in its original text form as
`person_source_value`; a batch containing leading-zero variants of the same
identifier is rejected as a duplicate.

Run it from the repository root:

```powershell
python run_person_csv_etl.py `
  --input-csv data\patients.csv `
  --output-csv output\person.csv `
  --quality-report-csv output\person_quality_report.csv
```

Reviewed gender mappings are centralized in
`mappings/person_gender_mapping.json` and resolved by exact source field and
code through the shared local vocabulary registry. Both
`ORBIS.natperson.geschlecht` and `ORBIS.natperson.sex` map `M` to concept 8507
(MALE) and `W` to concept 8532 (FEMALE); `U`, `D`, and `X` are explicitly
unmapped and produce concept ID 0. Other unrecognized values also produce 0
and are counted in the aggregate quality summary. For integer
`natperson.sex`, the existing mapping configuration retains approved
code-to-concept entries for 13061 and 13062 with their recorded provenance.
Those approvals are separate from source-field binding verification and
vocabulary-version verification. Aggregate analysis matched all six distinct
non-null `sex` codes to catalog 13060 `dbuid` values and none to `lid`; this is
supporting correspondence only, not proof of an authoritative binding. The
mapping records' configured vocabulary version remains `unspecified`.

| Source code | Catalog label | PERSON `gender_concept_id` |
|---:|---|---:|
| 13061 | FEMALE | 8532 |
| 13062 | MALE | 8507 |
| 13063 | UNKNOWN | 0 |
| 157275 | OTHER | 0 |
| 334501 | UNDEFINED | 0 |
| 420580 | DIVERSE | 0 |

`gender_source_value` preserves the selected original value. `sex` is used as
fallback when `geschlecht` is null, empty, or whitespace-only. If both fields
contain known values that resolve to different outcomes, the row is reported
as a gender-field conflict and is not written.

The PostgreSQL PERSON runner validates the configured target IDs against
`dev_omop.concept` through the shared read-only vocabulary lookup, requiring
the configured name, `domain_id = Gender`, `standard_concept = S`, and a null
`invalid_reason`. The CSV-only workflow remains database-free and uses the
same reviewed configuration. The existing explicit CLI override remains
available for compatibility; pass a JSON object such as
`--gender-mapping-json config\gender_mapping.json`:

```json
{
  "M": 8507,
  "W": 8532,
  "F": 8532
}
```

Birth dates are parsed day-first (for example, `31.12.1980`). Missing,
unparseable, pre-1900 (configurable with `--earliest-birth-date`), and
future-of-today birth dates are excluded from the PERSON output and recorded
with their source columns and `quality_issues` in the quality report. Missing
birth dates are never imputed. Rows with missing or duplicate `persnr` values
are also reported; every row in a duplicate identifier group is rejected.

Rows with a nonblank `storno_datum` are detected as cancelled. They are kept
by default and listed in the quality report. Pass `--exclude-cancelled` to
exclude them, or `--no-report-cancelled` to omit otherwise-valid cancelled
rows from the report. The report starts with summary rows (`dq_report_section`
`summary`) containing source, cancellation, invalid, written-row, and gender
mapping outcome counts; detailed records use `dq_report_section` `record`.
Gender summary metrics contain counts only, not source codes. No values are
invented for PERSON attributes absent from the source: the output retains the
18-column OMOP shape, using nulls for unavailable values and concept ID 0 for
unknown or unmapped source concepts.

Run the unit tests with:

```powershell
python -m unittest discover -s tests -v
```

## VISIT_OCCURRENCE CSV transformation

The CSV-only VISIT_OCCURRENCE workflow reads a `fall` export containing
`fallid`, `persnr`, `aufndat`, `entldat`, and `falltyp`, plus a `fall_status`
export containing `fallid` and `fallstatusid`. It writes the standard
17-column OMOP CDM v5.4 VISIT_OCCURRENCE shape and a detailed quality report.
It does not connect to or modify a database.

Run it from the repository root:

```powershell
python run_visit_occurrence_csv_etl.py `
  --fall-csv data\fall.csv `
  --fall-status-csv data\fall_status.csv `
  --output-csv output\visit_occurrence.csv `
  --quality-report-csv output\visit_occurrence_quality_report.csv
```

Only completed cases (`falltyp = 2`) are considered. Status rows are aggregated
by normalized `fallid`: the approved status code 11 takes precedence and maps to
visit concept 9201; otherwise approved code 1 maps to 9202. The concepts are not
in the transformer: it receives an `ApprovedVisitConceptRules` object, and the
11-over-1 precedence is read from `concept_roles.visit_concept_id.precedence` in
the mapping configuration. Without that object no concept is applied at all.
Other status combinations, including a
completed case with no matching status rows, are excluded as pending
classification. Status rows with no matching fall are reported as unmatched.
Repeated `fallid` values in the fall export are rejected as invalid, while
repeated status rows do not create additional visits.

Centralized VISIT mappings are recorded in
[`mappings/visit_occurrence_mapping.json`](../mappings/visit_occurrence_mapping.json).
Since 2026-12-21 they are **approved and signed** (`reviewed_by: "Egor Porotikov"`,
`reviewed_at: "2026-12-21"`, record `VO-APPR-2026-12-21`,
`docs/visit_occurrence_concept_approval_record.md`): 11 -> 9201, 1 -> 9202 and the
type-concept record -> 32817, and they now do drive transformation through the
registry. `config` records `configured_mappings: 3` / `approved_mappings: 3` and the
reviewed precedence `["11", "1"]`. The configured source is
`ORBIS.fall_status.fallstatus`; the PostgreSQL extractor aliases that source
column as `fallstatusid` internally. Catalog 85656 binding was confirmed by the
project user on 2026-12-18 and is recorded in `catalog_binding` as `verified`
with `input_code_field` and `mapping_code_field` both set to `lid`, so the shared
resolver now performs the catalog lookup instead of returning
`PENDING_REVIEW` before touching `v_catalog_lang`. That confirmation covers the
field-to-catalog relationship and the key fields only; the clinical approval of the
value mappings is the separate decision of 2026-12-21 above.

`shared.visit_occurrence_mapping.validate_visit_target_concepts` reuses the
shared `ConceptLookup` to check concepts 9201 (Inpatient Visit), 9202
(Outpatient Visit), and 32817 (EHR) for existence, name, vocabulary, domain,
standard status, invalid reason, validity dates, and installed vocabulary
version. The configuration now pins the measured installed versions
(`Visit 20211216`, `Type Concept 20260202`) on the records and on both target
concepts, each with a `version_pinned_on` date and a `version_pinning_basis`
stating that a pin is a technical guard, not a clinical approval.
`resolve_approved_visit_concept_rules` refuses to build rules while any concept
fails that comparison, so the pin cannot drift silently.
`describe_visit_adapter_blockers` returns `activatable: true` with an empty blocker
list for the shipped configuration; stripping the signature in memory brings the
per-record `mapping_not_approved` blockers back
(`tests/test_visit_occurrence_mapping.py::ShippedVisitOccurrenceApprovalTests`).
Reviewer identity, review date and provenance are read only from the registry
records, never from code or from a command line in `--mapping-mode approved`.

The non-invasive `compare_visit_mapping_shadow` function accepts synthetic or
in-memory transformed candidates and returns aggregate matching, differing,
and unresolved counts only. Its synthetic fixture comparison produced 2
matching, 1 differing, and 2 unresolved records for resolved, unknown, and
missing statuses. Separate synthetic cases cover ambiguous, unapproved, invalid,
and vocabulary-version-mismatch resolutions. With the shipped configuration and
a synthetic `v_catalog_lang` fixture, the five-record fixture produced 0
matching, 0 differing, and 5 unresolved (three recognized codes resolving to a
catalog entry but blocked as `local_mapping_pending_review`, one unknown status,
and one missing status): the confirmed catalog binding does not by itself yield a
mapped concept while the clinical mappings stay `pending`. A separate synthetic
case restores a pending binding and confirms the resolver still returns
`catalog_field_binding_pending_review` without querying the catalog.
These are synthetic test results, not production-data measurements. Neither
the transformer nor the PostgreSQL load path is changed by shadow comparison.
Since 2026-12-18 the same function is also runnable against the real schemas
through `run_visit_occurrence_postgres_etl.py --mapping-shadow`, which is
aggregate-only and is rejected together with `--execute`,
`--authorize-single-visit-load`, `--visit-id` and an explicit
`--mapping-mode approved`; its live measurements are
reported in "Catalog binding consolidation, 2026-12-18". Since 2026-12-21 the runner
also has `--mapping-mode shadow|approved` (default `approved`, because the pipeline
applied concepts before, so this keeps behaviour): `shadow` applies nothing and every
case ends up `pending_classification` with `concept_rules_missing`, and the shadow
report compares against the approved registry rules when they resolve
(`comparison_baseline: approved_registry_rules`) instead of the candidate column.

Identifiers are normalized as signed 32-bit OMOP integers, so leading zeroes
are treated as padding; the raw `fallid` text is retained in
`visit_source_value`. Dates and timestamps use the PERSON pipeline's day-first
parsing convention. Because OMOP CDM v5.4 requires `visit_end_date` to be
non-null, a completed case with a missing end timestamp is classified as
`pending_review`, reported with the issue `missing visit end datetime`, and
excluded from loader output; no discharge date is invented or imputed.
Invalid end timestamps, missing start timestamps, and end timestamps before
start are reported as invalid. Unavailable concept IDs use 0; unavailable
optional references and source values are null.

## Non-invasive ORBIS falltyp decision layer

The configurable rules in [config/falltyp_rules.yaml](../config/falltyp_rules.yaml)
are evaluated separately from the VISIT_OCCURRENCE ETL. The evaluator records
the source system, rule version, decision status, action, reason, and approval
metadata. The current rules are `PROPOSED` and `PENDING_REVIEW`; reviewer and
review date are unset. The rule evaluator does not change extraction,
transformation, validation, or loading.

The policy decisions are `DEFER` for planned/current cases, `INCLUDE` for
discharged cases, `EXCLUDE` for cancelled cases, `PENDING_REVIEW` for historical
imports and unknown/missing values, and `OUT_OF_SCOPE` for code 7
(`Abrechnungsfall`, not observed in the verified lookup). The code 5
`INCLUDE_IF_VALID` value is only a future proposal, not an active action.
`INCLUDE` for code 2 still requires the existing VISIT_OCCURRENCE validation
checks; it does not bypass them. Aggregate reporting groups counts by falltyp
and action and contains no patient-level fields.

Example API use with synthetic values:

```python
from reporting.falltyp_rule_report import summarize_falltyp_decisions
from shared.falltyp_rules import create_falltyp_rule_evaluator

evaluator = create_falltyp_rule_evaluator()
decisions = evaluator.evaluate_many([0, 1, 2, 3, 5, 7, 42, None])
metrics, by_falltyp = summarize_falltyp_decisions(decisions)
```

The rules are not currently connected to the PostgreSQL runner. Evaluate them
with synthetic inputs during development; do not use them to change visit
selection until clinical/source approval and a separately reviewed
integration.

## Shared ORBIS catalog and vocabulary resolution

`shared.vocabulary.OrbisCatalogResolver` extends the existing shared vocabulary
services; it does not introduce a second mapping engine. It uses
`OrbisCatalogRepository` for exact localized lookups from
`orbis.v_catalog_lang`, `LocalMappingRegistry` for reviewed local mappings,
and the existing `VocabularyRepository` / `ConceptLookup` for target concept
resolution. Catalog results include `catalog_id`, `dbuid`, `lid`, `cc`,
`shorttext`, `longtext`, and language. The read view is used for language-aware
catalog text; `catalogdef` and `catalogtext` remain the underlying ORBIS catalog
definition and text sources.

The supported catalog identifiers are 13060 (PERSON sex), 85656 (VISIT status),
and 12511 (movement types). A catalog identifier alone does not establish that
a particular ORBIS field uses that catalog. Each `CatalogFieldBinding` must
explicitly state the source field, catalog ID, source input key (`dbuid`, `lid`,
or `cc`), and the catalog key used to look up the reviewed local mapping.
Bindings default to `pending`; a binding is applied only when it is marked
`verified` with provenance. This prevents a source value from being assumed to
be a `dbuid` and prevents catalog labels or text similarity from creating
mappings.

Local mapping entries continue to use the existing registry schema and can add
`source_catalog_id`. For catalog resolution, the mapping's `source_system` must
be the exact field-specific source name, its `source_code` must match the
configured catalog mapping key, and its `source_catalog_id` must match the
verified binding. Only registry entries explicitly approved with reviewer,
review date, and provenance proceed to target resolution. Pending mappings
return `PENDING_REVIEW`; they are never auto-approved.

The resolver returns structured `MAPPED`, `UNMAPPED`, `AMBIGUOUS`, `INVALID`,
or `PENDING_REVIEW` results. A mapped target is resolved only by exact concept
ID or exact vocabulary/code through the existing repository. The target must
exist, be standard, have no invalid reason, satisfy the configured domain and
validity dates, and match the installed vocabulary version recorded on the
mapping. Batch resolution uses bounded SQL chunks and a size-limited catalog
cache. Source values, catalog labels, and mapping provenance remain available
in the result for controlled application use; do not log or export patient-level
rows. All catalog and vocabulary access is read-only.

### Mapping questions pending confirmation

- Confirm the source-field binding and code interpretation for each use of catalog 13060, including the distinction between `natperson.sex` and `natperson.geschlecht`.
- Resolved on 2026-12-18: `ORBIS.fall_status.fallstatus` is bound to catalog 85656 with `lid` as both the input and the local-mapping key, confirmed by the project user; see the 2026-12-18 binding probe below for the aggregate evidence and `mappings/visit_occurrence_mapping.json` for the recorded provenance. The `dbuid` alternative was excluded by measurement, not assumption.
- Resolved on 2026-12-18: `ORBIS.fall_aufenthalt.movementtype` is bound to catalog 12511 with `dbuid` as both the input and the local-mapping key, confirmed by the project user; see "VISIT_DETAIL movementtype binding recorded, 2026-12-18" below. `movementtypebegin` and `movementtypeend` matched neither key on 2026-12-17 and are not treated as catalog-bound.
- Still open: whether `ORBIS.fall_aufenthalt.staytypeid` is bound to catalog 85656 (technically validated through `lid`, corroborated by `medicalcasestate` through `dbuid`, but 85656 is already the confirmed catalog of `fall_status.fallstatus`), and whether `medicalcasestate` is a declared catalog column at all.
- Confirm ORBIS language codes and pin the approved OMOP vocabulary version in each local mapping.
- Add reviewed local mappings only after source semantics, target domain, and clinical meaning are approved. No source-to-target mapping is inferred from catalog descriptions alone.

## Direct PostgreSQL extraction

The PostgreSQL PERSON and VISIT_OCCURRENCE runners are independent and reuse
the shared `.env` settings and `postgresql+psycopg` engine. Their normal
extraction paths are read-only, fetch results in batches, and default to a
50-row source limit (`--batch-size` defaults to 1000). Extracted, transformed,
and quality-report data stays in memory; runners log aggregate counts only and
do not write row-level reports to local files. The controlled VISIT_OCCURRENCE
write path requires explicit authorization and is documented below. PostgreSQL
errors are logged by exception type only, not with query parameters or row
values.

Run either pipeline from the repository root:

```powershell
python run_person_postgres_etl.py --batch-size 500 --row-limit 50
python run_person_postgres_etl.py --end-to-end-dry-run --batch-size 500 --row-limit 50
python run_visit_occurrence_postgres_etl.py --batch-size 500 --row-limit 50
```

The PERSON PostgreSQL runner now performs a read-only end-to-end dry-run by
default. For the initial controlled load, specify one source `person_id` and
`--row-limit 1`; execution additionally requires both explicit opt-in flags and
the `missing-in-omop` selection mode:

```powershell
python run_person_postgres_etl.py `
  --selection-mode missing-in-omop `
  --person-id <PERSON_ID> `
  --row-limit 1
```

Review the aggregate result before authorizing a write. Proceed only when the
dry-run reports one source row, one valid row, zero rejected rows, zero
existing-ID conflicts, and one new row ready. The controlled execute command
is:

```powershell
python run_person_postgres_etl.py `
  --selection-mode missing-in-omop `
  --person-id <PERSON_ID> `
  --row-limit 1 `
  --execute `
  --authorize-single-patient-load
```

The runner rejects execution without authorization, without one explicit ID,
with any selection mode other than `missing-in-omop`, or with a row limit other
than 1. It refuses to write unless exactly one valid, non-cancelled source row
survives the existing transform and validator. No row-level reports are
written. After execution, repeat the dry-run command: the selected patient
should no longer appear in `missing-in-omop`. As a database-side check, run a
parameterized `COUNT(*)` for that ID against the configured target PERSON table
and confirm the count is exactly one; do not select or export the row itself.
The DataFrame loader rechecks target IDs inside its transaction, skips existing
IDs without updating them, and rolls back the transaction if an insert fails.

The VISIT_OCCURRENCE PostgreSQL runner defaults to completed-case selection:
`--selection-mode completed` applies `falltyp = 2` before ordering and applying
the row limit. Use `--selection-mode all` to retain the previous unfiltered
source selection; the existing validator will continue to classify non-2
values as excluded. The normal extraction command remains read-only. For a
target-aware check of one completed source fall, specify `--visit-id` and a row
limit of 1:

```powershell
python run_visit_occurrence_postgres_etl.py `
  --selection-mode completed `
  --visit-id <VISIT_ID> `
  --row-limit 1 `
  --end-to-end-dry-run
```

Proceed only when the aggregate result reports one source fall, one valid visit,
zero rejected falls, and zero existing-ID conflicts. The dry-run also checks
that `person_id` exists in the configured target PERSON table and that the
visit and type concepts are currently valid in the installed Vocabulary. It
validates the exact 17-column target contract, required values, dates, and
signed 32-bit integer ranges.

The controlled execute command is:

```powershell
python run_visit_occurrence_postgres_etl.py `
  --selection-mode completed `
  --visit-id <VISIT_ID> `
  --row-limit 1 `
  --execute `
  --authorize-single-visit-load
```

The loader rechecks PERSON references and target visit ID availability inside
the loading transaction. Before any target access, the loader rejects every
input row with a null `visit_end_date` (OMOP CDM v5.4 requires this field), so
validator output remains the single gate and incomplete records cannot reach
the database. A matching numeric visit ID is treated only as an ID conflict,
not proof that the source encounters are identical; existing rows are never
overwritten. Repeating the dry-run after a successful load should report
one existing-ID conflict and no new row. For a database-side check, use a
parameterized query and confirm the visit count and person join count are each
one, without selecting or exporting row data:

```sql
SELECT COUNT(*)
FROM dev_omop.visit_occurrence
WHERE visit_occurrence_id = :visit_id;

SELECT COUNT(*)
FROM dev_omop.visit_occurrence AS visit
JOIN dev_omop.person AS person ON person.person_id = visit.person_id
WHERE visit.visit_occurrence_id = :visit_id;
```

The ORBIS source tables are never modified, and no patient-level CSV is written.

PERSON extraction selects only `patient.persnr` joined to
`natperson.persnr`, `natperson.gebdat`, `natperson.geschlecht`,
`natperson.sex`, and `natperson.storno_datum`. VISIT_OCCURRENCE extraction
selects `fallid`, `persnr`, `aufndat`, `entldat`, and `falltyp` from `fall`.
The row limit applies to joined PERSON rows and to fall rows respectively.
For selected falls, all matching status rows are fetched so classification
does not lose statuses at the limit boundary. The database column
`fall_status.fallstatus` is passed to the existing visit transformer under
its expected input name `fallstatusid`; the CSV workflow continues to read
its existing `fallstatusid` export column.

PERSON PostgreSQL extraction accepts `--selection-mode all` (the unchanged
default) or `--selection-mode missing-in-omop`. The latter selects rows joined
through `patient.persnr = natperson.persnr` only when the PERSON ID is absent
from the configured target `person` table, `storno_datum IS NULL`, and the
birth date passes the existing 1900-through-today validity range. These
filters, `ORDER BY persnr`, and `LIMIT` are applied in SQL before extraction.
Use `--end-to-end-dry-run` to pass those candidates through the existing
transformer, validator, and read-only DataFrame-loader checks; for example:

```powershell
python run_person_postgres_etl.py `
  --selection-mode missing-in-omop `
  --end-to-end-dry-run `
  --row-limit 1
```

The mode only selects and validates candidates; it does not implement or
perform inserts. Existing numeric ID matches remain conflicts rather than
proof that records identify the same person.

The Python functions `run_person_postgres_etl` and
`run_visit_occurrence_postgres_etl` return transformed rows and quality
records as DataFrames for in-memory use. The CLI intentionally does not save
those DataFrames. Existing CSV commands and their output behavior are
unchanged.

Use `--end-to-end-dry-run` to pass the valid PERSON DataFrame to the existing
DataFrame loader after extraction, transformation, and validation. This mode
rejects row limits above 50, performs the loader's 18-column contract and
existing-ID checks, and explicitly uses `execute=False`. It does not write
rows or a load report, and keeps its temporary identifier index in memory.
Existing numeric target IDs are reported as ID conflicts and skipped; matching
numbers are not evidence that the source and target rows represent the same
patient. The output contains aggregate counts only.

The PERSON PostgreSQL runner logs aggregate DQ metrics only, including source,
valid, rejected, and total quality-record counts; valid records with warnings;
and counts for invalid or duplicate identifiers, missing or invalid birth
dates, unknown gender, cancellations, gender conflicts, and other issues.
`missing gebdat` and its dependent `year_of_birth must not be null` check are
grouped as one `missing_birth_date_records` root cause without changing either
validation check. Cancellation markers are counted separately from warning
records, so cancelled rows that are also rejected are not counted as valid
warning records. Each record is counted once in record totals, even when it
has multiple quality issues. No patient identifiers or row-level values are
logged or exported.

The VISIT_OCCURRENCE PostgreSQL runner also logs aggregate DQ metrics and
counts grouped by `record_type`, `record_status`, and `quality_issues`. Metrics
include source fall records; included, excluded, invalid, and pending visits;
missing start/end dates; unsupported `falltyp` values; missing classification
statuses; missing/invalid PERSON identifiers; CARE_SITE assignment states; and —
when the transformed visits are passed in — `visits_with_visit_concept`,
`visits_without_visit_concept`, `visits_with_type_concept`. A single aggregate
`VISIT_OCCURRENCE DQ mapping …` line reports `mapping_mode`, `concepts_from`
(`local_mapping_registry` or `none`), the pinned reviewer/date and the
`care_site_rule` (e.g. `CS-D9`), so VISIT_OCCURRENCE reports in the same shape as
VISIT_DETAIL and PERSON. The shared orchestrator `run_all_postgres_etl.py` emits
the same diagnostics in its visit_occurrence stage. Only aggregate counts and
issue categories are logged—never source identifiers, dates, or row-level
records; non-scalar mapping status values are refused. Missing end dates are
counted for diagnostics but remain allowed by the existing validator. The CSV
quality report retains its existing summary-plus-detail structure.

## Cross-table and vocabulary validation

Run the aggregate-only cross-table validation from the repository root:

```powershell
python run_cross_table_validation.py `
  --batch-size 500 `
  --row-limit 50 `
  --selection-mode completed
```

The validator selects VISIT_OCCURRENCE rows first, then extracts PERSON rows
for the distinct person IDs in the valid visit output. It does not compare
independently limited PERSON and VISIT samples. The PERSON cohort lookup is
batched and has no separate row limit, so every selected visit reference is
checked against its corresponding transformed PERSON dataset. Both source
extraction and `dev_omop.concept` inspection use read-only transactions.

The vocabulary check verifies these expected `concept_name` and `domain_id`
pairs, requires `standard_concept = 'S'`, and requires `invalid_reason` to be
null:

| concept_id | concept_name | domain_id |
|---:|---|---|
| 8507 | MALE | Gender |
| 8532 | FEMALE | Gender |
| 9201 | Inpatient Visit | Visit |
| 9202 | Outpatient Visit | Visit |
| 32817 | EHR | Type Concept |

The runner reports aggregate counts for visit quality, PERSON cohort and
referential checks, and vocabulary metadata mismatches. It does not print
concept row values, patient identifiers, or patient records, and it does not
write files or change concept mappings.

## Shared OHDSI vocabulary engine

The reusable read-only service is under `shared/vocabulary/`; it is separate
from PERSON and VISIT_OCCURRENCE transformations and can be used by future
table-specific pipelines. It reuses `load_settings()` and
`create_database_engine()`, and each database operation uses the shared
read-only transaction helper. Schema inspection and lookups query only
`dev_omop` vocabulary tables, never source patient tables.

Discover installed vocabulary versions, concept counts, relationship types,
table columns, and indexes:

```powershell
python run_vocabulary_discovery.py
```

Check the metadata currently stored for concept IDs 8507, 8532, 9201, 9202,
and 32817, and test a currently valid ICD10GM `Maps to` source concept when
one exists:

```powershell
python run_vocabulary_validation.py
```

No expected vocabulary or mapping is inferred from a table's presence. The
discovery output shows zero-count vocabularies as unpopulated, along with the
installed version value (or `unspecified`). The live validation command prints
only vocabulary metadata, mapping status, and target concept metadata.

The Python API supports exact concept lookup by `concept_id` or by the exact
`(vocabulary_id, concept_code)` pair; batched code/ID lookup; vocabulary
discovery; and standard concept resolution through valid
`concept_relationship.relationship_id = 'Maps to'` rows. The resolver checks
source and target concept validity dates and `invalid_reason`, relationship
validity, `standard_concept = 'S'`, and an optional target domain. It returns
all eligible targets. Multiple eligible source or target concepts produce an
`ambiguous` result and are never reduced to an arbitrary choice.

Example:

```python
from config.database import create_database_engine
from config.settings import load_settings
from shared.vocabulary import ConceptLookup, ConceptMapper, VocabularyRepository

settings = load_settings()
engine = create_database_engine(settings)
repository = VocabularyRepository(
    engine,
    schema=settings.target_schema,
    batch_size=500,
)
lookup = ConceptLookup(repository, cache_enabled=True, cache_size=10000)
mapper = ConceptMapper(repository, lookup)
result = mapper.resolve(
    vocabulary_id="ICD10GM",
    concept_code="E11.9",
    target_domain="Condition",
)
```

The example shows API shape only; it does not assert that the code exists in
the installed vocabulary or that it has a mapping. `result.status` is
`mapped`, `unmapped`, `ambiguous`, or `invalid`; `result.candidates` retains
target concept IDs, target domains, and validation issues. The mapper does not
assume a target vocabulary. A target is eligible only when it is a valid
standard concept and satisfies the requested domain, if one was supplied.
Concept lookup uses parameterized SQL, configurable bounded batches, and a
bounded in-memory LRU cache; it never loads complete vocabulary tables into
pandas or downloads vocabulary files.

### Reviewed local ORBIS mappings

Local source interpretation is separate from standard vocabulary resolution.
`LocalMappingRegistry.from_json(path)` loads an explicitly supplied reviewed
mapping file and resolves exact `(source_system, source_code)` pairs only.
Each entry must record its approval status, provenance, and vocabulary
version. An approved entry also requires reviewer and ISO-format review time.
The target must be an existing concept ID or an exact target vocabulary/code
pair; the registry itself does not invent or automatically apply the mapping.
Unapproved entries are flagged. Multiple entries for the same local code are
ambiguous even if one is approved.

Use placeholders until a mapping has been reviewed; this example is not an
ORBIS clinical mapping:

```json
{
  "mappings": [
    {
      "source_system": "ORBIS",
      "source_code": "<reviewed-local-code>",
      "target_vocabulary_id": "<target-vocabulary-id>",
      "target_concept_code": "<reviewed-target-code>",
      "approval_status": "pending",
      "provenance": "<review-ticket-or-source>",
      "vocabulary_version": "<installed-vocabulary-version>"
    }
  ]
}
```

Reviewers should verify a local target against the installed vocabulary and
then use the standard resolver where appropriate. Only a unique approved local
entry is exposed as eligible by the registry; ambiguous and unapproved entries
must not be applied. `summarize_mapping_quality()` returns aggregate counts
for processed codes, mapped/unmapped/ambiguous/invalid outcomes, wrong-domain
candidates, and unapproved local mappings. It returns no source codes or
patient-level data.

PERSON gender mappings use that same exact local registry, with field-specific
source identities for `geschlecht` and `sex`. Approved target concepts are
checked by `ConceptLookup`; an invalid or missing target prevents the
PostgreSQL PERSON run from continuing. The configuration's approved numeric
`sex` mappings (13061 to 8532 and 13062 to 8507) and their provenance remain
unchanged. This approval is for the recorded code-to-concept mappings; it does
not verify that the database field is authoritatively bound to catalog 13060.
The aggregate correspondence with `dbuid` is supporting evidence only, and the
mapping vocabulary version remains unspecified. No text-similarity matching
or arbitrary concept selection is used.

Synthetic vocabulary tests run with the existing test command:

```powershell
python -m unittest discover -s tests -v
```

## PERSON PostgreSQL load

The loader reads database credentials from the project `.env` using the
existing SQLAlchemy 2.x `postgresql+psycopg` configuration. Ensure `.env`
defines `DB_HOST`, `DB_USER`, and `DB_PASSWORD`; `DB_PORT`, `DB_NAME`, and
`TARGET_SCHEMA` are configurable as shown in `.env.example`.

The default command performs read-only validation and writes a CSV report; it
does not insert rows:

```powershell
python run_person_load.py `
  --input-csv data\output\person.csv `
  --report-csv data\output\person_load_validation_report.csv `
  --batch-size 1000
```

Only add `--execute` when ready to insert:

```powershell
python run_person_load.py --execute
```

The loader validates the exact 18-column PERSON contract, required non-null
fields, and signed 32-bit integer values. It normalizes `person_id` before
duplicate checks, reports invalid input rows and IDs already present in the
target, and does not insert those rows. `--batch-size` controls bounded CSV
reading, validation, existing-ID checks, and inserts. PERSON IDs are indexed
on disk during the run so duplicate detection does not retain the full input
in memory. Re-running an executed file skips existing IDs and never updates
their records. The DataFrame API has the same dry-run default and idempotent
behavior; pass `execute=True` explicitly to write. A DataFrame caller still
owns the memory needed to construct its input frame; use the CSV loader for
chunked reading of large exports.

All inserts in an execution run use one transaction with SQLAlchemy parameter
binding. A failed batch rolls the entire transaction back. The result exposes
aggregate input, valid, existing, loaded, and invalid counts, while the
optional CSV report retains per-record validation statuses. The loader never
creates, drops, or truncates tables. Unit tests use only synthetic records and
an isolated in-memory SQLite fixture.

Run all unit tests with:

```powershell
python -m unittest discover -s tests -v
```

### PostgreSQL integration tests

The pytest integration suite is opt-in. It skips unless both
`PERSON_LOADER_POSTGRES_INTEGRATION=1` and
`PERSON_LOADER_TEST_DATABASE_URL` are set. Use a disposable PostgreSQL test
database and a role allowed to create and drop schemas. Do not point the test
URL at production.

Install the development dependencies and configure the test connection in
your shell (do not commit credentials):

```powershell
python -m pip install -r requirements-dev.txt
$env:PERSON_LOADER_TEST_DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5432/<disposable_test_db>"
$env:PERSON_LOADER_POSTGRES_INTEGRATION = "1"
python -m pytest -m postgres_integration -v
Remove-Item Env:\PERSON_LOADER_POSTGRES_INTEGRATION
Remove-Item Env:\PERSON_LOADER_TEST_DATABASE_URL
```

Each test creates a fresh `person_loader_test_<random-id>` schema, uses
synthetic records, then drops only that schema. Tests always pass this generated
schema explicitly to the loader; they never read, write, truncate, or drop
`dev_omop.person`. The rollback test adds a temporary constraint only to its
disposable test table. Without opt-in, `python -m pytest` skips these database
tests and runs the local tests normally.

## Experimental VISIT_DETAIL prototype

The independent VISIT_DETAIL prototype selects completed cases
(`falltyp = 2`), ATTENDANCE movements (`movementtype = 157114`), and the
inpatient candidate subset (`staytypeid = 11`). The staytype filter scopes the
prototype to the intervals covered by existing aggregate evidence; it does not
establish an OMOP clinical mapping. Each `fallaufenthaltid` remains a separate
candidate interval—records are never merged.

Parent VISIT_OCCURRENCE rows are rebuilt in memory by the existing
VISIT_OCCURRENCE extraction, transformation, and validation logic. Attendance
rows are scoped to the same selected completed falls, then matched to valid
transformed `visit_occurrence_id` values using the existing integer
normalization policy; the prototype does not join to a possibly empty target
`dev_omop.visit_occurrence` table.

The transformation produces the 19-column OMOP CDM v5.4 VISIT_DETAIL shape.
Candidate identifiers and timestamps map from `fallaufenthaltid`, `persnr`,
`beginn`, and `ende`; `fallid` links to the existing
`visit_occurrence_id` as the required parent.
It requires a parent VISIT_OCCURRENCE, matching person identifiers, valid
non-sentinel start/end datetimes, and containment within known parent visit
datetime bounds. Missing or invalid parents and intervals are rejected;
parent visits pending classification and incomplete parent dates remain
pending because containment cannot be verified. Missing parents, invalid
parents, person mismatches, and intervals outside parent bounds are reported
separately. No `visit_detail_concept_id` or `visit_detail_type_concept_id` is
assigned by default. Otherwise-valid candidates remain pending until an
explicitly reviewed concept pair is supplied and validated through the shared
vocabulary lookup.

The PostgreSQL extraction path uses read-only transactions and returns rows
only in memory. Its runner logs aggregate quality counts only and performs no
patient-level export. Development validation uses synthetic DataFrames and an
in-memory SQLite fixture. Run the synthetic tests with:

```powershell
python -m unittest tests.test_visit_detail_pipeline -v
python -m unittest tests.test_visit_detail_postgres_loader -v
```

The read-only PostgreSQL smoke-test command is:

```powershell
python run_visit_detail_postgres_etl.py --batch-size 500 --row-limit 50
```

It uses the configured `.env` connection, reconstructs parents in memory, and
logs aggregate quality metrics only; it performs no VISIT_DETAIL load.

## VISIT_DETAIL loader (added 18.12.2026, synthetic verification only)

`load/visit_detail_load.py` mirrors `load/visit_occurrence_load.py`: dry-run by
default, exact 19-column contract, signed 32-bit integer normalization,
required non-null fields, `visit_detail_end_date` required, vocabulary checks
against the installed `concept` table (`Visit` domain plus standard concept for
`visit_detail_concept_id`, `Type Concept` plus standard concept for
`visit_detail_type_concept_id`), rejection of concept id `0`, uniqueness of
input ids, an existing target id counted as an id conflict (never an update),
and one transaction per run with rollback.

Two referential rules are enforced before any insert: `person_id` must exist in
target `PERSON`, and `visit_occurrence_id` must exist in target
`VISIT_OCCURRENCE`. A detail is therefore only loadable after its parent visit
has been loaded; the loader never creates or updates the parent.

The runner adds the single-record path in the established release style. The
dry-run inspects the target without writing:

```powershell
python run_visit_detail_postgres_etl.py --visit-detail-id <fallaufenthaltid> --row-limit 1 --end-to-end-dry-run
```

Writing additionally requires `--execute`, `--authorize-single-visit-detail-load`
and a reviewer-supplied concept pair (all five approval flags together, never
inferred):

```powershell
python run_visit_detail_postgres_etl.py --visit-detail-id <fallaufenthaltid> --row-limit 1 --execute --authorize-single-visit-detail-load --approved-detail-concept-id <id> --approved-detail-type-concept-id <id> --approved-by <reviewer> --approved-at <YYYY-MM-DD> --approved-provenance <reference>
```

Status: implemented and verified against synthetic SQLite fixtures only
(`tests/test_visit_detail_postgres_loader.py`, 17 tests). It has not been
executed against `dev_omop`, and no real VISIT_DETAIL row has been loaded. The
load gate is still closed because no `visit_detail_concept_id` /
`visit_detail_type_concept_id` pair is clinically approved (roadmap items F1 and
F7); with no approval supplied, every candidate stays `pending_validation` and
the runner refuses to write.

## VISIT_DETAIL vocabulary mapping shadow (2026-12-18)

The VISIT_DETAIL pipeline now reuses the shared vocabulary/mapping engine instead of
growing a second one. Three files carry the integration:

- [`mappings/visit_detail_mapping.json`](../mappings/visit_detail_mapping.json) - the
  configuration contract: source fields, candidate catalogs with binding status,
  reviewed-mapping records, deliberately target-less pending candidates, and the two
  concept roles the approval adapter needs.
- `shared/vocabulary/visit_detail_contract.py` - pure configuration validation (no
  database). It rejects an unknown catalog id, a `verified` binding without both code
  fields and provenance, a pending candidate that carries a target concept, a mapping
  that targets an unconfigured concept, and a concept-role set that is not exactly
  `visit_detail_concept_id` plus `visit_detail_type_concept_id`.
- `shared/visit_detail_mapping.py` - loads that configuration, builds the shared
  `OrbisCatalogResolver` with only the configured bindings, summarizes a batch of
  already-transformed candidates into aggregate statuses, and provides the strictly
  gated approval adapter. Every catalog read goes through
  `extract.postgres_utils.read_only_connection`.

`run_visit_detail_postgres_etl.py` gained a read-only, opt-in shadow report. It
observes the transformed candidates before validation through a new `shadow_observer`
callback, so the transformer, validator, and loader behaviour is byte-identical when
the flag is absent:

```powershell
python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5
```

The flag is refused together with `--execute` and with `--visit-detail-id`, and the
report contains aggregate statuses only - no source values, no identifiers, no labels.
Verified 2026-12-18 on the real datalake with `--row-limit 5`: exit code 0, both
source fields reported as `pending_review`,
`applied_to_transformation=false`, `approval_gate_bypassed=false`,
adapter `activatable=false`, and the unchanged pipeline result (0 load-ready, 5
pending). Target counts were re-checked read-only afterwards and are unchanged:
`person` 1,640,060, `visit_occurrence` 1, `visit_detail` 0, `care_site` 9,838.

Measured catalog evidence behind the two pending bindings (read-only, aggregates, full
population, no row values):

| Source field | Candidate catalog | Observed key correspondence | Binding status |
|---|---|---|---|
| `ORBIS.fall_aufenthalt.movementtype` | 12511 | exactly 1 of all catalogs has any `dbuid` overlap with the source codes, 0 catalogs via `lid` or `cc`; documented 2026-12-17 comparison: 19,092,516 rows / 4 codes, 100 % `dbuid`, 0 % `lid` | `pending` |
| `ORBIS.fall_aufenthalt.staytypeid` | 85656 | all 6 distinct codes and 19,097,135 / 19,097,135 non-null rows (100 %) correspond to 85656 `lid` values, 0 via `dbuid` or `cc`; the same codes also occur in 963 other catalogs | `pending` |

Neither correspondence is treated as a binding. `discover_catalog_binding()` still
returns `pending_review` / `ambiguous` / confidence `none` for `movementtype` because
no column comment, foreign key, or other structured metadata declares the relationship,
and `staytypeid` conflicts with the already user-confirmed use of catalog 85656 for
`ORBIS.fall_status.fallstatus`, while catalog 85665 uses code 13 for `halbstationaer`.
Key coverage is value correspondence only, so both bindings stay `pending` and the
resolver refuses to read `v_catalog_lang` for them. *(Status at this measurement; later
the same day the project user confirmed `movementtype`, which is now `verified` — see
"Catalog binding consolidation (2026-12-18)" at the end of this document.)*

No target concept is invented. `visit_detail_concept_id` has two pending candidates
with `target_concept_id: null` (`movementtype=157114`, `staytypeid=11`), because
choosing a Visit-domain concept with an approved parent/child hierarchy is roadmap item
F1. The only reviewed-mapping record is the `visit_detail_type_concept_id` candidate
32817 (EHR), kept `pending` with no `reviewed_by` / `reviewed_at`, which is precisely
the reuse decision `docs/visit_detail_mapping_specification_v1.md` section 7 demands.

Installed vocabulary versions were measured on 2026-12-18: `Visit 20211216` and
`Type Concept 20260202`; concepts 9201, 9202 and 9203 are installed standard `Visit`
concepts (valid 1970-01-01..2099-12-31) and 32817 is an installed standard
`Type Concept` concept (valid 2020-08-20..2099-12-31). The configuration nevertheless
keeps `vocabulary_version: "UNVERIFIED"` - pinning a version is a reviewer act and the
repo records it as an open item; the measurement is documented here so a reviewer can
pin it. As measured on 2026-12-18 the approval adapter reported `activatable: false` with
the blockers `catalog_binding_not_verified`, `local_mapping_missing`, `mapping_not_approved`,
`reviewer_identity_missing`, `vocabulary_version_unverified`, and it raises rather than
returning a partial approval. *(Current state, re-measured 2026-12-21 after the mapping
entries were recorded and the versions were pinned: still `activatable: false`, with four
blockers - `mapping_not_approved` and `reviewer_identity_missing` for each of the two concept
roles. `local_mapping_missing` is gone because the `movementtype` -> 9201 registry record now
exists, and `vocabulary_version_unverified` is gone because both versions were pinned on
2026-12-21 on project-user instruction. See the closing 2026-12-21 section.)*

Status: implemented and verified with `tests/test_visit_detail_mapping.py` (68 tests as of
2026-12-21, 39 at this writing on 2026-12-18;
synthetic fixtures and in-memory SQLite only), covering verified versus pending
bindings, missing bindings, unknown and invalid codes, unapproved and ambiguous local
mappings, invalid / non-standard / wrong-domain / expired / version-mismatched target
concepts, adapter refusals, and the CLI guard rails. The shadow path has never written
and cannot write.

### Mapping review evidence, 2026-12-18 (read-only, aggregates only)

Structured metadata first: `fall_aufenthalt.movementtype`, `movementtypebegin`,
`movementtypeend` and `staytypeid` are all nullable integers with an **empty column
comment**, and `fall_aufenthalt` declares **no foreign keys at all**. Nothing in the
source schema declares a catalog for any of these columns, which is exactly the
condition automated discovery refuses to override.

`ORBIS.fall_aufenthalt.movementtype` versus catalog 12511:

| Observed code | Rows | 12511 `dbuid` | 12511 `lid` | Catalog label |
|---:|---:|---|---|---|
| 157114 | 11,712,084 | match | enum name, not the code | Anwesenheit (`ATTENDANCE`) |
| 12516 | 5,633,604 | match | enum name, not the code | Aufnahme (`ADMISSION`) |
| 12515 | 1,725,290 | match | enum name, not the code | Entlassung (`DISCHARGE`) |
| 157115 | 26,157 | match | enum name, not the code | Abwesenheit (`ABSENCE`) |

Catalog 12511 has 8 entries, `dbuid` holds the numeric codes, `lid` holds the enum
names, and `cc` is null in all 8 rows; 4 of the 8 entries are never used by the source.
Cross-catalog test over `v_catalog_lang` **and** `catalogdef`: `dbuid` overlaps the
source codes in exactly **1** catalog, `lid` in **0**, `cc` in **0**. Coverage is
19,097,135 / 19,097,135 rows and 4 / 4 codes through `dbuid`. This is the strongest
key evidence in the project, and it is still not a declared binding, so
`movementtype` stays `pending` with `input_code_field: dbuid` and
`mapping_code_field: null`.

`ORBIS.fall_aufenthalt.staytypeid`: 6 distinct codes (11: 9,822,648 rows; 1: 7,887,447;
10: 833,486; 13: 259,426; 12: 251,882; 20: 42,246). Catalog 85656 was **not assumed** —
it was measured and re-ranked against every catalog: 0 catalogs match these codes via
`dbuid`, 0 via `cc`, and 953 via `lid` in `v_catalog_lang` (963 in `catalogdef`);
**43** catalogs cover all 6 codes through `lid`. Label fingerprinting over those 43
catalogs leaves exactly one with stay-type semantics, 85656:

| 85656 `lid` | `dbuid` | shorttext | longtext | used by `staytypeid` |
|---:|---:|---|---|---|
| 0 | 85660 | neut | neutral | no |
| 1 | 85663 | amb | ambulant | yes |
| 9 | 167760 | not | Notfall | no |
| 10 | 85661 | vor | vorstationär | yes |
| 11 | 85658 | stat | stationär | yes |
| 12 | 85657 | nach | nachstationär | yes |
| 13 | 85662 | teil | teilstationär | yes |
| 20 | 85659 | verl | z.Zt. verlegt | yes |
| 25 | 85664 | bgl | Begleitperson | no |

Two facts keep this pending rather than bound. First, `lid` is not selective: the same
6 codes appear in hundreds of catalogs, and the other 42 fully covering catalogs carry
unrelated enumerations (test numbers, doctor titles, French specialties, insurance
relations, card-reader error codes), so the label fingerprint is an argument for review,
not a schema declaration. Second, 85656 is already the user-confirmed catalog of
`ORBIS.fall_status.fallstatus`, and `fall_status.fallstatus` uses **the same 6 values**
(6 of 6 overlap, 0 missing in 85656 for either column) out of 85656's 9 entries. Whether
one catalog legitimately serves two columns, or the shared value list is a coincidence of
code assignment, is a source-owner decision. `staytypeid` therefore stays `pending` with
`input_code_field: lid` and `mapping_code_field: null`.

Installed-vocabulary candidate space for the two target concepts:

- `visit_detail_concept_id` requires domain `Visit`. The installed vocabulary has 263
  standard concepts in that domain, but only **20** come from the `Visit` vocabulary;
  the rest are NUCC (162), CMS Place of Service (52), Medicare Specialty (25) and UB04
  Typ bill (4) facility/setting concepts. A parent/child hierarchy exists inside the
  `Visit` vocabulary: under 9201 Inpatient Visit sit 32760 Isolation in inpatient
  setting (1 level) and 32037 Intensive Care (2 levels); under 9202 Outpatient Visit sit
  581477 Office Visit, 581479 Ambulatory Rehabilitation Visit, 32693 Health examination
  and 705159 Ambulatory long COVID clinic. Broader descendants of 9201 are CMS/NUCC
  facility concepts, which pass a hierarchy check without describing care movements.
- `visit_detail_type_concept_id` requires domain `Type Concept`: 81 standard concepts
  out of 3,857. The installed install provides **no mechanism** that ties a type concept
  to VISIT_DETAIL specifically: `concept_ancestor` contains only 152 Type Concept edges
  out of 76,438,868 rows (EHR 32817 has exactly one edge, to itself), and no Type Concept
  has a relationship to any Visit-domain concept. What exists is the `Subsumes`
  hierarchy in `concept_relationship`: 32817 EHR subsumes 24 narrower standard type
  concepts, including 32827 EHR encounter record, 32828 EHR episode record, 32829 EHR
  inpatient note and 32834 EHR outpatient note.

No concept was selected from this candidate space. Selecting one is the clinical
decision (F1/F7); the measurement only bounds it and records which vocabulary checks a
reviewer can rely on.

### Additional concept-classification evidence, 2026-12-18 (read-only, aggregates only)

Question: can any other `fall_aufenthalt` attribute support a *clinically meaningful*
`visit_detail_concept_id`, beyond the stay-type code already in the pipeline? Measured over
the pipeline scope `movementtype = 157114 AND staytypeid = 11` (**6,400,739 rows /
1,729,502 falls**), read-only, aggregate queries only, through
`extract/postgres_utils.read_only_connection` plus `ConceptLookup`, `ConceptMapper` and
`VocabularyRepository` for the target side.

Field coverage inside the scope:

| Attribute | Rows with value | Share | Notes |
|---|---:|---:|---|
| `beginn` **and** `ende` | 6,324,133 | 98.80% | both parseable, same rows |
| `oebeneid_station` | 6,393,408 | 99.89% | 0 negative sentinels in this scope |
| `oebeneid_department` | 6,400,385 | 99.99% | 0 negative sentinels |
| `oebeneid_room` | 3,751,409 | 58.61% | |
| `oebeneid_bed` | 3,736,675 | 58.38% | |
| `isplanned` | 6,400,739 | 100% | `1` in only 76,606 rows (1.20%) |
| `medicalcasestate` | 6,400,739 | 100% | constant `85658` in scope |
| `changepattern` | 6,400,739 | 100% | 28 bit-string-like values, no labels |
| `transfer_reason` | 0 | 0% | 100% null in the whole table |
| `treatment_function` | 0 | 0% | 100% null in the whole table |
| `accommodationstatus` | 0 | 0% | 100% null in the whole table |

The three columns that would carry the clinical reason for a movement — `transfer_reason`,
`treatment_function`, `accommodationstatus` — are **entirely unused**, so the reason for a
location change is not recorded in this table.

`medicalcasestate` is a new, structural finding. It has exactly 6 distinct values in the
whole table, and those 6 values match `v_catalog_lang.dbuid` of **exactly one catalog:
85656** (the only dbuid-unique stay-type key found in the project — `staytypeid` itself is
`lid`-only and matches 953 catalogs). It agrees with `staytypeid` row-for-row, 1:1 across the
whole table:

| `staytypeid` | `medicalcasestate` (`85656` `dbuid`) | 85656 label | Rows |
|---:|---:|---|---:|
| 11 | 85658 | stationär | 9,822,648 |
| 1 | 85663 | ambulant | 7,887,447 |
| 10 | 85661 | vorstationär | 833,486 |
| 13 | 85662 | teilstationär | 259,426 |
| 12 | 85657 | nachstationär | 251,882 |
| 20 | 85659 | z.Zt. verlegt | 42,246 |

This does not create a binding (no column comment, no foreign key — `fall_aufenthalt`
declares none), but it gives a reviewer two independently stored columns that agree, and a
`dbuid`-unique path into 85656. It also explains the in-scope constant: `medicalcasestate`
is the 85656 encoding of the same `stationär` value the scope filter already selected.

Organization-side classification was measured, not assumed:

- `orgaebene.orgatype` only marks the **level**, not the clinical category: in this scope
  every referenced department is `44161` (61 units) and every referenced station is `44147`
  (126 units). No ICU/ward/isolation split exists in `orgatype`.
- `orga_otyp` (2,548 rows, 1,111 units, all of them present in `orgaebene`) is the structured
  per-unit classification and covers **126 / 126 stations and 61 / 61 departments** in scope.
  Its `otyp_id` matches no catalog (surrogate key); its `orgacharacteristic` resolves through
  `dbuid` to **exactly one catalog, 43897** (128 entries; 42 of them used by `orga_otyp`;
  17 distinct characteristics on the in-scope stations, 12 on the in-scope departments).
- Catalog 43897 is **uninterpretable in this datalake**: all 128 entries have language `de`
  but `shorttext` **null**, so the only readable text is the machine token in `lid`
  (`ORGACHARACTERISTICS_33`, `ORGACHARACTERISTICS_50`, …). No clinical meaning can be read
  out of it here.
- Even ignoring labels, no characteristic identifies ICU or isolation: for every
  characteristic the ICU/isolation-named units are a small minority of its units (best case
  `43934`: 5 keyword-named units out of 30). Nothing is exclusive.
- `fachabteilung` is unusable for this scope: **0 of the 61 in-scope departments** have a row in
  `oebene_fach`, and `ik_nr` is null in all 134 `fachabteilung` rows.

Station/department **names** were aggregated for completeness and are explicitly *not*
binding evidence. Grouping the 126 in-scope stations by name (deduplicated, so the row counts
sum to the 6,393,408 station rows):

| Name group | Units | Rows | Share |
|---|---:|---:|---:|
| generic/anonymous (`NNN - Station X.Y`) | 109 | 4,534,529 | 70.9% |
| admission/ER-named (`Notaufnahmebereich`, `Aufnahmestation`, `… POINT`, `MK01 - Notaufnahme`) | 6 | 1,581,147 | 24.7% |
| ICU-named (`(INAKTIV) 043/044/045/207 - Intensivstation …`) | 5 | 83,621 | 1.3% |
| infection-named (`057 - Infektion 5.7`) | 1 | 45,130 | 0.71% |
| postnatal (`MK21 - Wochenstation`) | 1 | 135,601 | 2.1% |
| other specialised (`Stroke`, `Aufwach`, `Schlaflabor`) | 4 | 13,380 | 0.21% |

Note that `Kreißsaal` (159,833 rows) lands in "generic" only because the regex used `ss`
instead of `ß`. At department level, 21 of 61 units carry `Intensivmedizin` in the name
(343,608 rows, 5.4% of department rows); **no** in-scope unit name contains `Isolier`,
`Isolation`, `Überwach`, `Beatmung` or `Intermediate`. Every ICU-named *station* is marked
`(INAKTIV)`, while ICU is otherwise visible only in *department* names — the two levels do
not agree, which is itself a reason not to map from names.

Target side, re-checked through the shared helpers (not raw SQL):
`VocabularyRepository.get_vocabulary_version` => `Visit 20211216`,
`Type Concept 20260202`; `ConceptLookup.lookup_by_id` + `ConceptMapper.resolve(…,
target_domain="Visit")` confirm 9201 Inpatient Visit, 32037 Intensive Care, 32760 Isolation
in inpatient setting, 9202, 9203, 262, 32693, 32759 Home isolation, 33007 Alternate care
site (ACS) and 722455 Telehealth are all valid, standard (`S`) and already standard
(`mapped`, no issues) — so any approved detail concept needs no `Maps to` step. The
decisive negative is that the installed `Visit` vocabulary contains **no concept for an
ordinary ward stay**: under 9201 the only `Visit`-vocabulary children are 32760 Isolation in
inpatient setting and 32037 Intensive Care. Roughly 98% of the in-scope rows are ordinary
station stays and would therefore have *no* specific candidate even if a binding existed.

Missing clinical evidence, i.e. what a reviewer must supply before any
`visit_detail_concept_id` can be approved:

1. The ORBIS definition of catalog **43897** (labels for `ORGACHARACTERISTICS_<n>`, and
   whether any characteristic means ICU / normal ward / isolation). Without it the only
   complete, structured unit classification in the source cannot be used.
2. Source-owner confirmation of the `staytypeid` ↔ 85656 question, now including whether
   `medicalcasestate` is the declared 85656 key column.
3. A clinical decision on the 24.7% of rows sitting on admission/ER-named stations: that is
   plausibly a VISIT-level question (`262` / `9203`), not a VISIT_DETAIL concept, and it may
   indicate the visit classification rather than the detail.
4. A decision on `(INAKTIV)` units and on rows whose only ICU signal is a department name.
5. ICU/isolation indicators exist outside this table (`cw_auftragbeschreibung.istintensivauftrag`,
   `fall_drg.s_intensiv_days`) but are outside the current extract; whether to join them is a
   scope decision, not a mapping decision.
6. Reviewer identity and a pinned vocabulary version — still absent, so the adapter stays
   `activatable: false`.

## ORBIS organization structure measurement for CARE_SITE (2026-12-18)

Measured with read-only transactions over the full `orbis` schema, aggregate queries only; no row
values, no patient identifiers, and no DDL. Method: reflect the schema metadata, then compare the
`fall_aufenthalt` organization key columns against the candidate master tables at distinct-value
level, and count bridge-table links.

Candidate master tables in `orbis` (112 tables total): `orgaebene` (9,843 rows, primary key
`oebeneid`, 20 distinct `orgatype` values, 8,762 rows with an open `gueltigbis`), `orga_struk`
(13,753 rows, hierarchy), `orga_otyp` (2,548 rows, type assignment), `fachabteilung` (134 rows,
primary key `fachabtid`), and the bridge table `oebene_fach` (598 rows, columns `ofa_oebeneid` and
`fachabtid`).

`fall_aufenthalt` holds 19,097,135 rows and four INTEGER organization keys:

| Source column | Non-null rows | Share | Distinct values | Distinct matched in `orgaebene.oebeneid` | Distinct matched in `fachabteilung.fachabtid` |
| --- | --- | --- | --- | --- | --- |
| `oebeneid_department` | 14,494,138 | 75.9 % | 354 | 354 (100 %) | 0 |
| `oebeneid_station` | 7,967,171 | 41.7 % | 128 | 128 (100 %) | 0 |
| `oebeneid_bed` | 4,385,827 | 23.0 % | 4,887 | 4,887 (100 %) | 0 |
| `oebeneid_room` | 4,473,445 | 23.4 % | 1,402 | 1,402 (100 %) | 0 |

Consequences for the CARE_SITE design:

- `fachabteilung` is not addressable from attendance rows; the original roadmap assumption that
  `oebeneid_department` keys `fachabteilung.fachabtid` is falsified by measurement. `orgaebene` is
  the only valid key target, and it resolves every distinct value of all four columns.
- `fachabteilung` is reachable only through `oebene_fach`, and only for 90 of the 354 department
  values (25.4 %); station, bed, and room values have no link at all. Each organization unit carries
  at most one department link (0 units with more than one). `fachabteilung.ik_nr` is null in all 134
  rows, so no institutional key is available for external identification.
- `orgaebene.oebeneid` is unique per row and ranges from -400 to 40,932 (5 negative rows), so it fits
  the signed 32-bit target range and can serve directly as a deterministic, run-independent
  `care_site_id`.
- `oebeneid_department` mixes three different `orgatype` levels (206, 84, and 64 distinct values), so
  "department" is not a single organization level and the level selection needs an owner decision.
- `orgaebene.betriebsstellenid` has only 2 distinct values across 9,843 rows and cannot provide
  ORGANIZATION granularity.
- `oebenename` and `oebenekurz` are populated for all 9,843 rows with 5,777 distinct names, so names
  are usable as `care_site_name` but never as a key.

Target-state measurement, same day and same method: `dev_omop.care_site` is **already populated**
with 9,838 rows. Every `care_site_id` matches an `orgaebene.oebeneid` (0 unmatched), the id range is
10,030 to 40,932 with no negative id, and `care_site_name` equals `orgaebene.oebenename` in all
9,838 rows while `care_site_source_value` equals `orgaebene.oebenekurz` in all 9,838 rows (5,797
distinct source values). `place_of_service_concept_id` and `location_id` are null in every row. The
row count equals the non-negative `orgaebene` population (9,843 rows minus the 5 negative ids), so
the existing content is the whole organization structure, not only departments and stations.

Consequences of the target state:

- A CARE_SITE loader for the Department plus Station scope would find 478 of 482 units already
  present and would insert nothing; the remaining 4 scope units carry negative `oebeneid` values and
  are absent from the target by the same rule that produced the existing content. The idempotent,
  never-update loader semantics make the CARE_SITE load a verified no-op rather than a build task.
- `dev_omop.care_site` has six columns and no `organization_id`, so this installation deviates from
  the OMOP CDM v5.4 CARE_SITE contract. Adding the column is DDL and is out of scope here, because
  loaders never create or alter tables.
- The `Place of Service` vocabulary is not installed at all (0 vocabulary rows, 0 concepts), so
  `place_of_service_concept_id` cannot be mapped. The existing target content uses null, and null
  stays the correct value until the vocabulary and a clinical decision exist.
- The usable value of Phase 2 is therefore the visit-side reference, not the dimension: resolving
  `coalesce(oebeneid_station, oebeneid_department)` against `dev_omop.care_site` covers 6,400,394 of
  the 6,400,739 rows in the VISIT_DETAIL prototype selection (99.995 %), with 345 rows carrying no
  organization unit at all. Across all 19,097,135 attendance rows, 7,385,973 rows point at a negative
  placeholder department and 42,246 rows at a negative station; those units do not exist in the
  target, so the corresponding `care_site_id` must stay null and must never be invented.

Status: measurements recorded. No CARE_SITE extraction, transformation, validation, loader, or
runner exists yet (only `care_site_id` placeholders that are always null in PERSON,
VISIT_OCCURRENCE, and VISIT_DETAIL). The remaining questions are tracked in
`docs/roadmap_6_tables.md`: which organization level a visit should reference, and how to treat the
missing `organization_id` column. Neither is decided by this repository.

## CARE_SITE reconciliation and the visit-side organization reference

Because the target is already populated, CARE_SITE work is a verification task plus a visit-side
reference, not a loader. `validation/care_site_validation.py` pins the installed six-column target
contract (`care_site_id`, `care_site_name`, `place_of_service_concept_id`, `location_id`,
`care_site_source_value`, `place_of_service_source_value`) and notes that the installed table has no
`organization_id`, which deviates from CDM v5.4. There is no CARE_SITE loader and `load/` must not
gain one while the target already contains the full organization structure.

`run_care_site_reconciliation.py` is read-only and aggregate-only. It compares the orga units that
attendances reference at the selected levels against the target rows and logs counters only:

```powershell
python run_care_site_reconciliation.py --levels department,station
```

Measured 2026-12-18 with the default levels: 478 units aligned, 4 units absent from the target
because they carry a negative `oebeneid`, 0 name mismatches, 0 source-value mismatches, 0 duplicate
target ids, 0 orphan target rows, and a target population of 9,838 rows with no row lacking an
`orgaebene` match. The command exits 0 when the scope needs no target change and 2 when it does.

The organization reference in VISIT_DETAIL is controlled by
`run_visit_detail_postgres_etl.py --care-site-rule`. It defaulted to `none` until decision **CS-D2**
(recorded 2026-12-21) made `station_then_department` the default in the central configuration and in
all three runners; see the CARE_SITE section at the end of this document for the measured effect.
Accepted values are `none`, `station`, `department`, and `station_then_department`; an unknown
value is rejected instead of guessed. The extractor carries `oebeneid_station` and
`oebeneid_department`, the transform resolves the id, and unresolvable or negative units stay null
rather than inventing a reference. `load/visit_detail_load.py` rejects a non-null `care_site_id` that
is absent from target `CARE_SITE`, so a dangling reference cannot be written. Quality records carry a
`care_site_unit` label (`rule_off`, `station`, `department`, `unit_absent`, `unit_unusable`) and the
aggregate report counts each label.

Verified: a read-only aggregate run with `--care-site-rule station_then_department --row-limit 50`
resolved 50 of 50 rows to a station-level care site with 0 unusable units, while the load gate stayed
closed (0 load-ready, 50 pending on the unapproved concept pair). VISIT_OCCURRENCE still writes null
`care_site_id`; choosing the organization level for a visit-level reference is open (F4a), because a
fall spans several attendances and no rule for picking one is approved.

## Single-command read-only readiness check for all three pipelines (2026-12-18)

`run_all_postgres_etl.py` runs the three production pipelines against **one** engine in dependency
order (PERSON, VISIT_OCCURRENCE, VISIT_DETAIL) by reusing the existing aggregate read-only paths, so
every stage goes through `extract/postgres_utils.read_only_connection`. The command exposes no
`--execute`, no authorization flag and no record-id flag, which means it cannot write, and it does
not weaken any guard in the individual runners.

```powershell
python run_all_postgres_etl.py --row-limit 5
python run_all_postgres_etl.py --stages visit_detail --care-site-rule station_then_department --row-limit 5
```

`shared/db_engine.database_engine(settings)` is now the only engine lifecycle used by the pipeline
runners: a context manager that always disposes, including when the body raises. One engine means one
connection pool and one configuration path, not one transaction — extract and load calls still get
their own connection, so loader rollback semantics are unchanged. `--stages` accepts any subset and
always runs it in dependency order; a failing stage is reported and the remaining stages still run,
so the exit code is 1 only after all selected stages were attempted. The PERSON stage keeps its own
50-row cap (`MAX_END_TO_END_DRY_RUN_ROWS`) and clamps the requested limit to it.

Stage output is aggregate-only. The VISIT_DETAIL stage distinguishes the clinical approval gate from
a technical failure: without reviewer-supplied concept ids it reports `approval_pending` and stays
`ok`. Verified 2026-12-18 with `--row-limit 5`: person `valid_records=5 new_rows_ready=5
loaded_rows=0 dry_run=True`, visit_occurrence `valid_visits=5 rejected_falls=0`, visit_detail
`load_ready=0 pending=5 approval_pending`, summary `stages=3 failed=0 writes=0`, exit code 0, and
target counts unchanged afterwards (`person` 1,640,060, `visit_occurrence` 1, `visit_detail` 0,
`care_site` 9,838).

## Controlled single-patient end-to-end chain check (2026-12-18)

`run_single_patient_end_to_end.py` walks **one** candidate through the whole chain in dependency
order and reports whether each step is technically ready, blocked, or missing an approval. It reuses
the existing single-record dry-run paths (`run_person_postgres_single_patient_load(...,
execute=False)`, `run_visit_occurrence_end_to_end_dry_run`, `run_visit_detail_end_to_end_dry_run`,
`extract_target_care_sites`) instead of duplicating transform or load logic, and every read goes
through `extract/postgres_utils.read_only_connection`. Fixed stage order:

`candidate`, `foreign_keys`, `person`, `visit_occurrence`, `visit_detail`, `care_site`,
`required_columns`, `concept_mapping`, `approval_blockers`.

Candidate eligibility is fixed in SQL, not filtered after fetching: completed fall
(`fall.falltyp = 2`, `fall.entldat` set, an existing `fall_status.fallstatus = 11`), an attendance in
the measured VISIT_DETAIL scope (`movementtype = 157114`, `staytypeid = 11`, `beginn` and `ende`
set), a live person (`natperson.storno_datum` null, plausible birth date) and a unit that resolves to
an installed `dev_omop.care_site` row. `--candidate-mode` decides the target-side precondition with
SQL predicates: `reuse-existing-parent` requires the parent visit already in target, `chain-ready`
first looks for a chain where neither person nor parent visit exists and falls back to parent-absent,
`auto` tries reuse first and only then a fresh chain. `--candidate-scan-limit` bounds each bounded
query.

The runner cannot write: it exposes no `--execute`, no authorization flag and no record-id flag, and
a blocked stage is not a failure (exit 0; only a failed stage exits 1). Identifiers are never
printed; `--selection-file` is the only place identifiers can be persisted and the path is rejected
unless it resolves inside the gitignored `data/output`.

Verified 2026-12-18 (aggregate only, `--candidate-scan-limit 5 --care-site-rule
station_then_department`):
- `--candidate-mode reuse-existing-parent`: 9/9 stages `ok`, `failed=0 blocked=0 writes=0`, exit 0.
  Person `candidate_state=already_in_target loaded_rows=0`, visit_occurrence `valid_visits=1
  existing_id_conflicts=1 loaded_rows=0`, visit_detail `valid_details=0 pending_details=1
  approval_pending`, care_site `unit_referenced=1 target_care_site_rows=1`, column contracts
  `person:18/18 visit_occurrence:17/17 visit_detail:19/19 care_site:6/6`.
- `--candidate-mode chain-ready`: 9 stages, `failed=0 blocked=2 writes=0`, exit 0. Person
  `candidate_state=missing_in_target source_records=1 valid_records=1 loaded_rows=0`, then
  visit_occurrence `blocked: parent_person_in_target=0` and visit_detail
  `blocked: missing_target_reference=person,parent_visit`. The chain refuses to continue past a
  parent that is not in the target, which is exactly the guarded-load order.
- Target counts unchanged after both runs: `person` 1,640,060, `visit_occurrence` 1,
  `visit_detail` 0, `care_site` 9,838.

`tests/test_single_patient_end_to_end.py` (25 tests, in-memory SQLite, synthetic identifiers) covers
the parent-first dry-run order, idempotent re-runs, existing target ids as conflicts, the
CARE_SITE-missing case, the pending-approval gate, a reviewer-supplied synthetic concept pair
(dry-run only), loader rollback, the selection-file guard and the CLI guard checks. Full suite:
285 passed, 11 skipped.

What the chain check does **not** resolve: the VISIT_DETAIL concept pair. The shipped adapter stays
`activatable=False` with the five known blockers, so `visit_detail` reports `approval_pending` and
the load-ready next-step commands remain the only path — each still requires its own
`--execute` plus `--authorize-*` flag, and VISIT_DETAIL additionally the five reviewer flags.

## Automatic ORBIS catalog binding discovery

Run the aggregate-only metadata and vocabulary check from the repository root:

```powershell
python run_orbis_catalog_discovery.py
```

The discovery reuses `CatalogFieldBinding`, `OrbisCatalogRepository`,
`OrbisCatalogResolver`, `LocalMappingRegistry`, `ConceptLookup`, and
`VocabularyRepository`; it does not add a second mapping engine. It inspects
column types and comments through `information_schema` and `pg_catalog`, reads
constraints and foreign-key metadata, and computes aggregate catalog-key
coverage and language availability from `catalogdef`, `catalogtext`, and
`v_catalog_lang`. Movement fields beginning with `movementtype` are discovered
from the table schema rather than enumerated by source-code values.

A binding is `verified` only when a source-column comment contains an explicit
structured declaration of `catalog_id`, `input_code_field`,
`mapping_code_field`, and non-empty provenance, and both catalog keys exist.
Column-name similarity, type compatibility, numeric matches, catalog labels,
or an FK to an unscoped catalog entry are not sufficient. Without that
evidence, the binding remains `pending_review`. `CatalogBindingDiscovery`
provides a `CatalogFieldBinding` for the existing resolver; the caller must
still supply the approved OMOP target domain. Catalog labels are resolved
through the existing resolver once a binding is verified. Local clinical
mappings remain governed by their existing approval and vocabulary checks.

### Live read-only validation, 2026-12-17

The metadata and vocabulary checks completed using the project `.env` settings.
Each database transaction was marked `transaction_read_only = on`; those
queries selected schema, constraint, catalog, and OMOP vocabulary metadata.
The follow-up aggregate key comparison is documented below. No source values,
patient identifiers, patient-level rows, or database exports were returned,
and no clinical mapping was approved.

| Source field | Candidate catalog | Type | Metadata evidence | Binding result |
|---|---:|---|---|---|
| `ORBIS.natperson.sex` | 13060 | integer | No column comment or FK; `natperson` has only its `persnr` primary key. | `PENDING_REVIEW`; `dbuid` and `lid` remain candidate keys. |
| `ORBIS.fall_status.fallstatus` | 85656 | integer | No column comment or FK; `fall_status` has only its `fallstatusid` primary key. | `PENDING_REVIEW`; `dbuid` and `lid` remain candidate keys. |
| `ORBIS.fall_aufenthalt.movementtype` | 12511 | integer | No column comment or FK; `fall_aufenthalt` has only its `fallaufenthaltid` primary key. | `PENDING_REVIEW`; source-field and key interpretation remain unconfirmed. |
| `ORBIS.fall_aufenthalt.movementtypebegin` | 12511 candidate | integer | Same table-level evidence; no catalog binding metadata. | `PENDING_REVIEW`; possible competing movement field. |
| `ORBIS.fall_aufenthalt.movementtypeend` | 12511 candidate | integer | Same table-level evidence; no catalog binding metadata. | `PENDING_REVIEW`; possible competing movement field. |

`catalogdef` contains 6 entries for 13060, 9 for 85656, and 8 for 12511.
For each catalog, `dbuid` and `lid` were complete and distinct in the observed
metadata; `dbuid` is the declared primary key, while `lid` is not established
as the source input key. `cc` was null for every entry in these three catalogs.
`catalogtext` contained localized entries in `de`, `de_CH`, `de_LI`, `en`, and
`fr_LU`; `v_catalog_lang` exposed `de`. Those facts describe catalog metadata,
not source-field bindings. The current view schema names its language column
`language`; `OrbisCatalogRepository` now supports both `language` and the
legacy `lang` name. A live repository check using one `catalogdef.dbuid`
metadata key per candidate catalog returned one German localized entry with
both `shorttext` and `longtext` available for each. The key and labels were
kept out of the report; no source-column value was read.

The live vocabulary lookup found all five configured concepts and their
expected names, domains, standard status, validity dates, and null invalid
reasons:

| Concept ID | Vocabulary / domain | Installed vocabulary version | Validation |
|---:|---|---|---|
| 8507 (MALE) | Gender / Gender | `OMOP Gender`; version is NULL | `UNVERIFIED`; expected vocabulary/version metadata is incomplete. |
| 8532 (FEMALE) | Gender / Gender | `OMOP Gender`; version is NULL | `UNVERIFIED`; expected vocabulary/version metadata is incomplete. |
| 9201 (Inpatient Visit) | Visit / Visit | `Visit 20211216` | `UNVERIFIED`; configuration records version as `UNVERIFIED`. |
| 9202 (Outpatient Visit) | Visit / Visit | `Visit 20211216` | `UNVERIFIED`; configuration records version as `UNVERIFIED`. |
| 32817 (EHR) | Type Concept / Type Concept | `Type Concept 20260202` | `UNVERIFIED`; configuration records version as `UNVERIFIED`. |

These are live metadata checks, not clinical approval. The gender concepts
exist and their configured descriptive metadata matched; the installed
`Gender` vocabulary row exists as `OMOP Gender`, but its
`vocabulary_version` is NULL. Visit and Type Concept versions were read
successfully but are not compared to a verified configured version.

Synthetic tests cover explicit structured metadata, absent or ambiguous
bindings, missing catalog entries, unknown local mappings, missing catalog
keys, unverified vocabulary versions, language-column compatibility, and
enforcement of read-only PostgreSQL transactions. Synthetic outcomes are
separate from the live results above.

### Aggregate source-to-catalog key comparison, 2026-12-17

The existing discovery runner compared non-null source values against
`catalogdef.dbuid` and `catalogdef.lid` in read-only transactions. It returned
only aggregate counts; no source values, patient identifiers, or per-code
frequency tables were returned. Match counts and percentages are reported as
source rows and distinct codes, respectively. Unmatched means a source value
matched neither key. Key overlap counts refer to source codes matching both
key fields; duplicate catalog-key matches are counted separately. Every
binding remained `pending_review`.

| Exact source column | Candidate catalog | Non-null rows / distinct codes | `dbuid` matched: rows / codes (coverage) | `lid` matched: rows / codes (coverage) | Neither key: rows / codes (coverage) | Ambiguity |
|---|---:|---:|---:|---:|---:|---|
| `ORBIS.natperson.sex` | 13060 | 1,710,735 / 6 | 1,710,735 / 6 (100% / 100%) | 0 / 0 (0% / 0%) | 0 / 0 (0% / 0%) | No overlap or duplicate-key matches. |
| `ORBIS.fall_status.fallstatus` | 85656 | 5,509,080 / 6 | 0 / 0 (0% / 0%) | 5,509,080 / 6 (100% / 100%) | 0 / 0 (0% / 0%) | No overlap or duplicate-key matches. |
| `ORBIS.fall_aufenthalt.movementtype` | 12511 | 19,092,516 / 4 | 19,092,516 / 4 (100% / 100%) | 0 / 0 (0% / 0%) | 0 / 0 (0% / 0%) | No overlap or duplicate-key matches. |
| `ORBIS.fall_aufenthalt.movementtypebegin` | 12511 | 26,156 / 10 | 0 / 0 (0% / 0%) | 0 / 0 (0% / 0%) | 26,156 / 10 (100% / 100%) | No matching key; no overlap. |
| `ORBIS.fall_aufenthalt.movementtypeend` | 12511 | 135 / 4 | 0 / 0 (0% / 0%) | 0 / 0 (0% / 0%) | 135 / 4 (100% / 100%) | No matching key; no overlap. |

This comparison supports `dbuid` as the stronger observed key for `sex` and
`movementtype`, and `lid` for `fallstatus`. It does not establish that ORBIS
designates those source fields as catalog-bound. In particular,
`movementtypebegin` and `movementtypeend` had no matches to either key; the
existing VISIT_DETAIL extractor selects `movementtype`, not those two columns.
No field binding or clinical mapping was automatically verified or approved.
The remaining source-owner confirmation is the authoritative catalog
relationship, including whether the observed key is the intended input key and
which field is the reviewed local-mapping key.

### Focused VISIT status binding probe, 2026-12-18

`ORBIS.fall_status.fallstatus` and candidate catalog 85656 were re-examined with
a field-scoped read-only run that reused `discover_orbis_catalog_metadata` and
`discover_source_catalog_key_coverage`, plus three aggregate-only count queries
against `catalogdef` and `v_catalog_lang`. Every transaction reported
`transaction_read_only = on`. Only aggregate counts were returned: no source
values, no catalog keys or labels, no per-code frequency tables, and no patient
identifiers. No binding was verified and no mapping was approved.

Aggregate key coverage against catalog 85656 (`catalogdef`):

| Measure | Result |
|---|---:|
| Non-null source rows | 5,510,370 |
| Distinct source values | 6 |
| `dbuid` matched | 0 rows / 0 codes (0% / 0%) |
| `lid` matched | 5,510,370 rows / 6 codes (100% / 100%) |
| Matched by neither key | 0 rows / 0 codes |
| Matched by both keys | 0 codes |
| Duplicate-key (ambiguous) matches | 0 for `dbuid`, 0 for `lid` |

Against the 2026-12-17 run (5,509,080 rows / 6 codes) the distinct-code set is
unchanged and 1,290 additional status rows have appeared; the datalake is live,
and the conclusion is unchanged.

Technical evidence beyond value matching:

- `catalogdef` declares `PRIMARY KEY (dbuid)`. For catalog 85656 both `dbuid`
  and `lid` are complete and unique across its 9 entries; `cc` is null for every
  entry. The source column is `integer` (`int4`), has no column comment, and has
  no foreign key; the only `fall_status` constraint is `PRIMARY KEY
  (fallstatusid)`, and no structured binding declaration exists.
- Key shape: `dbuid` is 5-6 characters and `lid` is 1-2 characters, both fully
  numeric, and `dbuid` never equals `lid` in any entry.
- Cross-catalog ambiguity: all 9 `lid` codes of catalog 85656 also occur as
  `lid` in other catalogs (in one case up to 874 others). Across all 6,411
  catalogs in this datalake, 964 contain at least one of the six observed source
  codes as `lid`, and 43 catalogs — including 85656 — contain all six. No
  catalog explains the observed values through `dbuid` (0 catalogs).
- Resolver feasibility: `orbis.v_catalog_lang` exposes only `de` for catalog
  85656, with 9 rows and 9 distinct `lid` values, so the existing
  `OrbisCatalogResolver` would resolve a `lid` lookup to exactly one entry per
  observed code and a `dbuid` lookup to none.

Interpretation, technical only:

- `dbuid` is excluded as the stored key: the source column does not hold catalog
  85656 `dbuid` values, and no catalog's `dbuid` set explains the observed
  values.
- `lid` is the only remaining viable input key among `dbuid`, `lid`, and `cc`.
  This remains aggregate value correspondence, not a verified field binding: a
  100% `lid` match is not catalog-identifying, because 43 catalogs are equally
  consistent with the same six codes. The data cannot establish that ORBIS
  designates catalog 85656 for this column, nor that the column is catalog-bound
  at all rather than using an internal code list.
- At probe time `mappings/visit_occurrence_mapping.json` was unchanged:
  `catalog_binding.status` remained `pending`, both visit mappings remained
  `pending`, and `OrbisCatalogResolver` continued to return `PENDING_REVIEW` for
  this field by design. No transformation, validation, or load behavior changed.
  The binding itself was recorded later the same day after the project user
  confirmed it; see "VISIT catalog binding recorded" below.

Recommended binding configuration at probe time, applicable only after the source
owner confirmed the catalog relationship and supplied a provenance reference:

```python
CatalogFieldBinding(
    source_field="ORBIS.fall_status.fallstatus",
    catalog_id=85656,
    input_code_field="lid",
    mapping_code_field="lid",
    target_domain="Visit",
    binding_status="verified",  # keep "pending" until provenance exists
    binding_provenance="<source-owner confirmation reference>",
)
```

`mapping_code_field = "lid"` keeps the existing pending entries, whose
`source_code` values `1` and `11` are already `lid`-shaped; choosing `dbuid` as
the mapping key instead would require re-keying those reviewed entries to 5-6
digit catalog IDs and re-reviewing them.

Requirements open at probe time (the first was answered by the project user on
2026-12-18; the rest are still open):

- Authoritative confirmation that `fall_status.fallstatus` is bound to catalog
  85656, and which catalog field is the reviewed local-mapping key. Numeric
  correspondence against a 9-entry catalog with 1-2 character codes is not
  sufficient evidence, given 43 catalogs share the same code set.
- Confirmation of the three catalog entries never observed in the source column
  (6 distinct codes against 9 entries): inactive statuses, or recorded elsewhere.
- Language policy: only `de` is localized for catalog 85656 in `v_catalog_lang`.
- Pin the installed `Visit` vocabulary version (observed live as
  `Visit 20211216`; the configuration still records `UNVERIFIED`) and obtain the
  separate clinical approval for 1 to 9202 and 11 to 9201.

### VISIT catalog binding recorded, 2026-12-18

The project user confirmed the field-to-catalog relationship that the probe above
could support but not prove: `ORBIS.fall_status.fallstatus` is bound to catalog
85656 and stores catalog `lid` codes, with `lid` as both the input key and the
reviewed local-mapping key. The decision basis is that confirmation, not numeric
correspondence; the probe had shown 43 catalogs share the same six codes, so
aggregate matching was deliberately not treated as verification.

`catalog_binding` in
[`mappings/visit_occurrence_mapping.json`](../mappings/visit_occurrence_mapping.json)
now uses the existing `CatalogFieldBinding` fields only, with no schema extension:

| Field | Value |
|---|---|
| `status` | `verified` |
| `input_code_field` | `lid` |
| `mapping_code_field` | `lid` |
| `provenance` | project-user confirmation dated 2026-12-18, the aggregate analysis reference (5,510,370 non-null rows, 6 distinct codes, 100% `lid`, 0% `dbuid`), and a pointer to this section; it also states that the confirmation is separate from clinical approval |

`create_visit_catalog_resolver` constructs the `CatalogFieldBinding` from this
block and continues to supply `target_domain = "Visit"`.

What did not change:

- Both source mappings, 1 to 9202 and 11 to 9201, keep `approval_status:
  "pending"`. No `reviewed_by` or `reviewed_at` was added, because no clinical
  reviewer exists and no identity was invented. With the binding now `verified`,
  the resolver proceeds past the catalog lookup and stops at the registry with
  `local_mapping_pending_review`, so no concept is applied.
- No extraction, transformation, validation, or loader code changed.
  `create_visit_catalog_resolver` and `compare_visit_mapping_shadow` are consumed
  by tests only, so active PostgreSQL ETL output is unaffected. Nothing was
  written to the database and no patient-level data was read.
- `run_orbis_catalog_discovery.py` still reports this field as `pending_review`
  with confidence `none`, because `discover_catalog_binding` accepts only a
  structured in-database column declaration as verification evidence and this
  confirmation came from the project user rather than from schema metadata. The
  two views intentionally differ: the mapping file is the configured source for
  the resolver, and the discovery report remains the metadata-evidence view. A
  future run of the discovery runner must not be read as a reason to revert the
  binding.

_(The three conditions below were met on 2026-12-21; see "VISIT_OCCURRENCE approval and registry
wiring (2026-12-21)". The text is kept as the state measured on 2026-12-18.)_

Still required before 1 to 9202 and 11 to 9201 can become `approved`: a named
clinical reviewer with a review date, a pinned installed `Visit` vocabulary
version replacing `UNVERIFIED`, and source-owner clarification of the three
catalog 85656 entries never observed in the source column together with the
`de`-only localization for that catalog.

## Catalog binding consolidation (2026-12-18)

The three pipelines described ORBIS catalog bindings in three different shapes, and `AGENTS.md`
contained one bullet saying catalog 85656 was "bound" while another said both VISIT_DETAIL fields
were unbound. This section is the single reconciled view: bindings belong to a **source field**,
never to a catalog, and a confirmed binding is never a clinical approval. Everything below reuses
the existing Shared Vocabulary Engine (`CatalogFieldBinding`, `OrbisCatalogRepository`,
`OrbisCatalogResolver`, `LocalMappingRegistry`, `ConceptLookup`, `VocabularyRepository`); no new
mapping infrastructure was created, no active ETL behaviour changed, and nothing was written.

### Evidence classes

| Class | Meaning in this repository |
|---|---|
| Source-owner confirmed | Authoritative statement from the ORBIS data owner. **Not available for any of the four fields below.** |
| Project-user confirmed | The project user confirmed the field-to-catalog relationship and key semantics; recorded with a date in `catalog_binding.provenance`, without inventing a person identity. |
| Technically validated | Read-only aggregate key coverage against `catalogdef` / `v_catalog_lang`. Always supporting evidence, never treated as a confirmation. |
| Pending source-owner confirmation | No authoritative statement exists, so `catalog_binding.status` stays `pending`. |
| Clinically approved | Local mapping with `approval_status: approved` plus `reviewed_by` and ISO `reviewed_at`. |
| Unapproved | `approval_status: pending` with no reviewer identity, which is the state of every VISIT concept mapping. |

### Consolidated catalog binding table

| Source field | Catalog | Input key | Mapping key | Evidence | Binding status | Clinical approval status |
|---|---:|---|---|---|---|---|
| `ORBIS.natperson.sex` | 13060 | `dbuid` (measured, not declared) | not configured | 1,710,735 rows / 6 codes, 100% `dbuid`, 0% `lid`; no column comment or FK; discovery reports `pending_review` | `pending` — `person_gender_mapping.json` carries no `catalog_binding` block at all, so nothing is resolver-bound | `13061 -> 8532`, `13062 -> 8507`, `M/W -> 8507/8532` **approved** with `reviewed_by: "user-provided"` and `reviewed_at` 2026-12-14; `13063`, `157275`, `334501`, `420580`, `U`, `D`, `X` stay unmapped by design |
| `ORBIS.fall_status.fallstatus` | 85656 | `lid` | `lid` | 5,510,370 rows / 6 codes, 100% `lid`, 0% `dbuid`; **project-user confirmed 2026-12-18**; 43 catalogs share the same six codes, so coverage alone was not treated as proof | `verified` | `1 -> 9202` and `11 -> 9201` **pending**, no reviewer identity |
| `ORBIS.fall_aufenthalt.movementtype` | 12511 | `dbuid` | `dbuid` | 19,097,135 rows / 4 codes, 100% `dbuid`, 0% `lid`, 0% `cc`; exactly 1 catalog explains the codes through `dbuid`; `movementtypebegin`/`movementtypeend` match neither key; **project-user confirmed 2026-12-18** | `verified` | no target concept exists; both documented candidates keep `target_concept_id: null` (roadmap F1) |
| `ORBIS.fall_aufenthalt.staytypeid` | 85656 (candidate) | `lid` | `null` | 19,097,135 rows / 6 codes, 100% `lid`; `medicalcasestate` matches `dbuid` of exactly catalog 85656 (6 of 6 codes, 1:1 row-for-row over 19,097,135 rows); catalog 85656 is already bound to `fall_status.fallstatus` | **`pending`** — technically validated, source-owner confirmation outstanding | not applicable: no target concept is configured |

### VISIT_DETAIL movementtype binding recorded, 2026-12-18

The project user confirmed that `ORBIS.fall_aufenthalt.movementtype` is bound to catalog 12511 and
stores catalog `dbuid` codes, with `dbuid` as both the input key and the reviewed local-mapping key.
`catalog_binding` in
[`mappings/visit_detail_mapping.json`](../mappings/visit_detail_mapping.json) now records
`status: verified`, `input_code_field: dbuid`, `mapping_code_field: dbuid` and the supporting
aggregate measurement, plus an `evidence.binding_confirmation` block that names the basis
("project-user confirmation"), the date and its scope. This satisfies the contract rules in
`shared/vocabulary/visit_detail_contract.py`, which require a candidate catalog id, both code fields
and non-empty provenance before a binding may be `verified`.

What changed and what did not:

- The resolver now reaches `orbis.v_catalog_lang` for this field and resolves `157114` to exactly one
  catalog entry, then stops at the local-mapping registry with `reviewed_local_mapping_not_found`.
  Before the confirmation it stopped earlier with `catalog_field_binding_pending_review`.
- No concept is applied. The approval adapter stays `activatable: false`; the blocker
  `visit_detail_concept_id:catalog_binding_not_verified` is replaced by
  `visit_detail_concept_id:local_mapping_missing`, so the shipped configuration went from five
  blockers to four, and every remaining blocker needs a clinical reviewer.
- `pending_target_candidates` still carry `target_concept_id: null`, the single mapping record (the
  `visit_detail_type_concept_id` candidate 32817) is still `pending` with no reviewer, and no
  `reviewed_by` / `reviewed_at` / vocabulary version was added anywhere.
  *(As of 2026-12-21 the last two points still hold - two mapping records, both `pending`, both with
  no reviewer keys and `vocabulary_version: UNVERIFIED` - but the record count is 2 and
  `movementtype` 157114 is no longer a target-less candidate; see the closing 2026-12-21 section.)*
- `run_orbis_catalog_discovery.py` continues to report this field as `pending_review` with
  confidence `none`, because it accepts only an in-database column declaration as proof. The two
  views intentionally differ and a discovery run is not a reason to revert the binding.

### staytypeid deliberately stays pending

`ORBIS.fall_aufenthalt.staytypeid` is technically validated through `lid` and is corroborated by the
independently stored `medicalcasestate` column, whose values match the `dbuid` of exactly catalog
85656 and agree with `staytypeid` row-for-row across all 19,097,135 rows. That is still aggregate
value correspondence, and catalog 85656 is already the confirmed catalog of
`ORBIS.fall_status.fallstatus`, so a second column cannot claim the same catalog without the source
owner. The binding keeps `status: pending` with `mapping_code_field: null`, and
`evidence.binding_status_classification` now records the classification explicitly
(`technical_validation: technically_validated`, `source_owner_confirmation: pending`,
`binding_status: pending`) together with the rule that coverage is never treated as confirmation.

### Additive engine surface

Two additions, both reporting-only:

- `compare_visit_mapping_shadow` now also returns `status_counts`, the shared `MappingStatus`
  buckets for every resolver attempt. `matching`, `differing`, `unresolved` and
  `unresolved_reasons` are unchanged, and rows without a usable source status code are counted in
  `unresolved` rather than in `status_counts`.
- `run_visit_occurrence_postgres_etl.py --mapping-shadow` runs that comparison against the real
  schemas, mirroring the existing VISIT_DETAIL shadow flag. It is rejected together with
  `--execute`, `--authorize-single-visit-load` and `--visit-id`, and it never writes.

### Shadow measurements after consolidation (read-only, aggregate only)

`python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 50` (50 completed falls):

| Bucket | Count |
|---|---:|
| `mapped` | 0 |
| `unmapped` | 0 |
| `ambiguous` | 0 |
| `invalid` | 0 |
| `pending_review` | 50 |
| records / matching / differing / unresolved | 50 / 0 / 0 / 50 |

All 50 rows stopped as `local_mapping_pending_review`; `binding_status: verified`,
`mapping_approval_statuses: {"pending": 2}`, `applied_to_transformation: false`,
`approval_gate_bypassed: false`, exit code 0.

`python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 20 --care-site-rule station_then_department`
(20 attendances in the prototype scope):

| Source field | mapped | unmapped | ambiguous | invalid | pending_review |
|---|---:|---:|---:|---:|---:|
| `ORBIS.fall_aufenthalt.movementtype` | 0 | 20 | 0 | 0 | 0 |
| `ORBIS.fall_aufenthalt.staytypeid` | 0 | 0 | 0 | 0 | 20 |

Reasons: `movementtype:reviewed_local_mapping_not_found` 20,
`staytypeid:catalog_field_binding_pending_review` 20. Current concepts stayed
`detail_null_type_null: 20`, `mapped_target_differs_from_current: 0`,
`pipeline_load_ready: 0`, `pipeline_pending: 20`, `activatable: false`, exit code 0. The earlier
shadow figures in this document predate the movementtype confirmation and are kept as the historical
measurement.

### Installed vocabulary versions (read-only, 2026-12-18)

Measured through `VocabularyRepository.get_vocabulary_version` and
`validate_visit_target_concepts`: `Visit = Visit 20211216`, `Type Concept = Type Concept 20260202`,
`Gender = NULL`. Concepts 8507, 8532, 9201, 9202 and 32817 all exist as standard concepts in the
expected domains, valid today, with a null `invalid_reason` (`run_vocabulary_validation.py`:
`checked=5 found=5 missing=0 valid=5`). Every configured `vocabulary_version` still says
`UNVERIFIED`, so `validate_visit_target_concepts` reports `vocabulary_version_mismatch` for all
three VISIT target concepts. That mismatch is the intended state: pinning a version is a reviewer
decision, not a measurement.

### Consistency guard

`tests/test_catalog_binding_consolidation.py` (12 offline tests, no database) pins the table above:
the gender approvals and their reviewer metadata, the absence of a PERSON `catalog_binding` block,
the confirmed `lid`/`lid` visit binding with pending clinical mappings, the `dbuid`/`dbuid`
movementtype binding, the pending staytypeid classification, the VISIT_DETAIL pair as approved exactly
within its signed scope and activatable only on that signature, catalog ids against the supported set
and the concept-role expectation, exact source-field names, `reviewed_by` values restricted to
`"user-provided"` and `"Egor Porotikov"`, and `UNVERIFIED` on the VISIT_OCCURRENCE side beside the
pinned VISIT_DETAIL side.

## VISIT_DETAIL concept approval record (2026-12-18)

The open clinical question F1 now has an owner-facing dossier instead of a loose measurement trail:

* `docs/visit_detail_concept_approval_record.md` — record `VD-APPR-2026-12-18`: the proposed concept
  pair, the CDM basis, the installed-vocabulary verification, the measured source semantics, the
  rejected alternatives, the decision options, what a reviewer must change after signing, the exact
  controlled-load procedure, and an **empty signature block**.
* `mappings/visit_detail_mapping.json` → `approval_proposal` — the same content in machine-readable
  form, with `status: pending_clinical_approval`, `applied_to_transformation: false`,
  `consumed_by_resolver: false` and `decided_by` / `decided_at` / `decision` all `null`.

Proposed pair for `movementtype = 157114` and `staytypeid = 11`: `visit_detail_concept_id = 9201`
(Inpatient Visit) and `visit_detail_type_concept_id = 32817` (EHR). This is a documented proposal, not
an approval: nothing was approved, no reviewer identity exists, `vocabulary_version` stayed
`UNVERIFIED`, and `target_concepts` still lists only 32817.

*(The state above is the 2026-12-18 state of the dossier and the config. It was superseded on
2026-12-21: the versions were pinned, the two registry records were added, and the dossier was signed
with decision A. See "VISIT_DETAIL approved mappings" below for the current state; the `approval_proposal`
keys are still read by nothing.)*

### Why the proposal cannot affect the pipeline

`approval_proposal` sits outside `source_fields`, `mappings`, `pending_target_candidates` and
`concept_roles`, which are the only keys `shared/vocabulary` reads, and the configuration contract
still refuses any target concept on a pending candidate. Re-measured after the block was added
(`run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 20 --care-site-rule
station_then_department`): `movementtype: unmapped 20` (`reviewed_local_mapping_not_found`),
`staytypeid: pending_review 20` (`catalog_field_binding_pending_review`), `pipeline_load_ready: 0`,
`pipeline_pending: 20`, `applied_to_transformation: false`, `approval_gate_bypassed: false`, and the
same four adapter blockers. `run_visit_detail_single_load` also refuses a reviewer/provenance pair
while the blockers stand, so the proposal cannot be used to manufacture an approval.

### CDM basis and installed vocabulary (official text plus live measurement)

OMOP CDM v5.4 VISIT_DETAIL states that the detail concept is a standard Visit-domain concept, that it
is a descendant of the parent visit concept, and — for exactly this EHR pattern — that an ETL may set
`VISIT_CONCEPT_ID` to 9201 and the `VISIT_DETAIL_CONCEPT_ID`s "either to 9201 or its children to
indicate where the patient was in the hospital at the time of care". The installed
`concept_ancestor` contains the self-row for 9201, so 9201 as detail concept satisfies that rule.
`*_type_concept_id` is a provenance dimension accepting standard `Type Concept` concepts.

Verified read-only against `dev_omop` on 2026-12-18: 9201 Inpatient Visit (Visit, `S`, null
`invalid_reason`, 1970-01-01 … 2099-12-31, `Visit 20211216`), 32817 EHR (Type Concept, `S`, null
`invalid_reason`, 2020-08-20 … 2099-12-31, `Type Concept 20260202`). Hierarchy: 9201 has 0 ancestors,
the self-row, 28 standard descendants, and four direct `Subsumes` children (8717 Inpatient Hospital,
8971 Inpatient Psychiatric Facility, 32760 Isolation in inpatient setting, 581384 Inpatient Nursery);
32037 Intensive Care is one level deeper. Among all 263 usable standard Visit concepts there is **no**
ordinary ward or station concept, which is why the specific alternatives were rejected rather than
left unexamined. 32817 subsumes 23 narrower standard Type Concepts, so 32828 (EHR episode record) and
32827 (EHR encounter record) are offered to the reviewer as narrower provenance.

### Measured source semantics (aggregate only)

Samples inside the scope, `SET TRANSACTION READ ONLY`: 1 in 5 000 → 686 rows in 177 falls (mean 3.876
attendances per fall, only 5 falls with a single row, 0 intervals outside the parent fall); 1 in
2 000 → 1 413 rows with 0 falls containing overlapping attendances, 1 017 of 1 022 consecutive pairs
exactly contiguous, 387 of 1 024 station transitions changing station, 637 staying, median 0.143 days,
p95 8.367 days, 962 rows shorter than a day. An in-scope row is therefore an ordered, non-overlapping,
station-qualified interval inside one inpatient stay. Newly recorded data-quality items for a future
bulk decision: 10 of 1 387 sampled rows lack a usable date boundary and 2 carry a far-future sentinel
`ende`; null `ende` is already rejected, no sentinel rule was invented.

### Guard status after finalization

| Check | Result |
| --- | --- |
| `python -m pytest tests` | 309 passed, 11 skipped |
| `run_all_postgres_etl.py --row-limit 5` | `person=ok, visit_occurrence=ok, visit_detail=ok`, `stages=3 failed=0 writes=0`, exit 0 |
| `run_single_patient_end_to_end.py --candidate-scan-limit 5 --candidate-mode reuse-existing-parent --care-site-rule station_then_department` | 9/9 stages `ok`, FK `references_checked=3 references_present=3`, `person:18/18 visit_occurrence:17/17 visit_detail:19/19 care_site:6/6`, `writes=0`, exit 0 |
| `run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 20` | see above, nothing applied, exit 0 |
| `run_cross_table_validation.py --row-limit 5` | `distinct_missing_person_ids=0`, `concepts_checked=5 valid=5 invalid=0`, exit 0 |
| `run_care_site_reconciliation.py` | `status=aligned units=478`, `clean=True`, exit 0 |
| target row counts | `person=1640060`, `visit_occurrence=1`, `visit_detail=0`, `care_site=9838` (unchanged) |
| installed `visit_detail` shape | 19 columns, FKs to `person`, `visit_occurrence`, `care_site` and `concept` present |

`tests/test_visit_detail_readiness.py` (10 offline tests) pins this state: an unsigned proposal, the
exact two concepts with their measured metadata, `UNVERIFIED` unchanged, 1 mapping / 0 approved, both
pending candidates still without a target, the four blockers, the adapter still refusing the proposal
when a reviewer string is passed, and the dossier's empty signature block plus its guard flags.

*(Superseded on 2026-12-21 by the section below: the registry now holds two pending mappings and the
blocker set has changed. The text above is kept as the dated 2026-12-18 record.)*

## VISIT_DETAIL mapping entries and the configuration-controlled mapping mode (2026-12-21)

Two changes, both explicitly authorized by the project user, neither of them a clinical approval.

### The mapping mode

`run_visit_detail_postgres_etl.py` gained `--mapping-mode shadow|approved`, default `shadow`.

- `shadow` is the historical behaviour: the shared engine resolves only to report, and nothing is
  written into the transformation.
- `approved` resolves the concept pair automatically through
  `shared/visit_detail_mapping.resolve_approved_visit_detail_concepts`. Concept ids, reviewer
  identity, review date and provenance are read **only** from `LocalMappingRegistry` records; each
  target concept is validated against the installed vocabulary (domain, `standard_concept = 'S'`,
  `invalid_reason`, validity dates, installed vocabulary version) through `ConceptLookup` and
  `VocabularyRepository`; the result is handed to the existing `ApprovedVisitDetailConcepts` gate.
  The adapter converts an approval, it never creates one, and any blocker raises before a source row
  is read, so approved mode cannot degrade into a hardcoded concept id.
- `--mapping-mode approved` is rejected together with `--mapping-shadow` and with any `--approved-*`
  flag, so the registry is the only source of truth in that mode. The five `--approved-*` flags stay
  the separate manual path and are unchanged under `shadow`.
- Every write guard is untouched: aggregate runs still cannot write, and a single load still needs
  `--execute` plus `--authorize-single-visit-detail-load` plus exactly one `--visit-detail-id` with
  `--row-limit 1`.

### The mapping entries

`mappings/visit_detail_mapping.json` now carries the two project-confirmed candidates in the keys the
engine actually reads:

| Key | Change |
| --- | --- |
| `target_concepts` | added `9201` (`Inpatient Visit`, domain `Visit`, `standard_concept = S`) beside `32817` |
| `mappings` | added `ORBIS.fall_aufenthalt.movementtype` / `157114` / `source_catalog_id 12511` → `target_concept_id 9201`, `approval_status: pending` |
| `pending_target_candidates` | dropped the `movementtype` row; that form is reserved for source codes with no target, and `staytypeid 11` keeps its `null` target unchanged |
| both mapping records | carry `measured_on` and `installed_vocabulary_version_measured` as read-only evidence |

Deliberately **not** changed: `approval_status` stays `pending` on both records, `reviewed_by` and
`reviewed_at` are absent altogether, and `approved_mappings` remains 0. The project-user
authorization was an authorization to record the candidates, not a clinical approval.

### The version pin

On a separate explicit instruction of the same day, `vocabulary_version` was **pinned** to the
measured installed strings, on both mapping records and both target concepts:

| Where | Pinned value |
| --- | --- |
| `mappings[]` record `ORBIS.fall_aufenthalt.movementtype` / `157114`, and `target_concepts[]` 9201 | `Visit 20211216` |
| `mappings[]` record `ORBIS.visit_detail.visit_detail_type_concept` / `attendance`, and `target_concepts[]` 32817 | `Type Concept 20260202` |

Each of the four carries `version_pinned_on: 2026-12-21` and a `version_pinning_basis` stating in
words that the pin is not a clinical approval. The pinned strings are exactly what
`VocabularyRepository` measured read-only the same day, and
`build_approved_visit_detail_concepts` later requires literal equality with the installed version,
so a pin cannot silently drift.

Not pinned, deliberately: `pending_target_candidates` (`staytypeid` 11 has no target, so there is no
version to pin) and **all of `mappings/visit_occurrence_mapping.json`**, which stayed `UNVERIFIED` on
every concept and every record. This changed a machine-checked invariant on instruction:
`test_vocabulary_versions_stay_unverified_in_every_pipeline` was replaced by
`test_visit_occurrence_versions_stay_unverified_while_detail_is_pinned` (asserts both sides
separately) and `test_pinned_detail_versions_are_not_mistaken_for_approval` (pinned, yet `pending`,
no reviewer keys, and a `version_pinning_basis` that forbids misreading the pin as approval).

### Read-only verification, 2026-12-21

| Check | Result |
| --- | --- |
| `run_vocabulary_validation.py` | `checked=5 found=5 missing=0 valid=5`, exit 0; 9201 `Inpatient Visit`/`Visit`/`S`/valid 1970-01-01..2099-12-31, 32817 `EHR`/`Type Concept`/`S`/valid 2020-08-20..2099-12-31 |
| `VocabularyRepository.get_vocabulary_version` (read-only) | `Visit = 'Visit 20211216'`, `Type Concept = 'Type Concept 20260202'` |
| `OrbisCatalogResolver.resolve(movementtype, 157114)` (read-only) | one catalog 12511 entry on the `dbuid` key (`lid = ATTENDANCE`, `shorttext = Anwesenheit`), registry key `157114` |
| `run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5` | `movementtype: pending_review 5` with reason `local_mapping_pending_review` (was `unmapped` / `reviewed_local_mapping_not_found`), `staytypeid: pending_review 5`, `mapped 0`, `mapped_target_differs_from_current 0`, current concepts `detail_null_type_null: 5`, `pending_target_candidates.configured_entries 1`, `target_concept_id_configured false`, `applied_to_transformation false`, `approval_gate_bypassed false`, `pipeline_load_ready 0`, `pipeline_pending 5`, exit 0 — byte-for-byte the same before and after the pin |
| `run_visit_detail_postgres_etl.py --mapping-mode approved --row-limit 5` | refuses with the four blockers, exit 1, nothing read or written |
| `run_visit_detail_postgres_etl.py --row-limit 5 --care-site-rule station_then_department` | `0 load-ready, 5 pending`, exit 0 |
| `run_single_patient_end_to_end.py --candidate-scan-limit 5 --care-site-rule station_then_department` | 9/9 stages `ok`, `references_checked=3 references_present=3`, `unit_referenced=1`, `blockers=4`, `writes=0`, exit 0 |
| `run_all_postgres_etl.py --row-limit 5` | 3/3 stages `ok`, `writes=0`, exit 0 |
| target row counts | `visit_detail=0`, `visit_occurrence=1`, `care_site=9838` (unchanged); `transaction_read_only = on` |
| `python -m pytest tests` / `unittest discover` | 340 passed, 11 skipped |

The adapter went four -> six blockers when the records were added, and back to **four** when the
versions were pinned. The four that remained were `mapping_not_approved` and
`reviewer_identity_missing` per concept role: pure signature actions, none of them missing
configuration. `tests/test_visit_detail_mapping.py::ShippedSignedConfigurationTests` still proves that
the signature is the only thing carrying the pair — it strips the signature from the shipped file **in
memory** and the same four blockers return. It replaced `SignedShippedConfigurationTests`, which had
proved the converse while the file was still unsigned. The signature itself is the next section.

## VISIT_DETAIL approved mappings and the signed decision (2026-12-21)

The decision this whole chain was waiting for was taken and signed on 2026-12-21: **option A** of
`docs/visit_detail_concept_approval_record.md`, `decided_by: Egor Porotikov`, recorded in §9 of that
document. Option A is the acceptance of the proposed pair as it stands — `visit_detail_concept_id =
9201` and `visit_detail_type_concept_id = 32817`.

### What the signature wrote into the config

| Field | Value on both `mappings[]` records |
| --- | --- |
| `approval_status` | `approved` |
| `reviewed_by` / `reviewed_at` | `Egor Porotikov` / `2026-12-21` |
| `reviewed_as` | the role the reviewer signed in |
| `decision_reference` | `VD-APPR-2026-12-18 option A`, pointing at §9 of the dossier |
| `approved_scope` | normal inpatient attendance intervals only: `movementtype = 157114` **and** `staytypeid = 11` |
| `approved_limitation` | 9201 is a *general* inpatient concept, the ward is represented through `CARE_SITE`, ICU / isolation (32760 / 32037 / 8971 / 581384) must not be inferred without a new decision |

`approved_scope` is exactly the filter `validation/visit_detail_validation.py` already applied, so the
approval widened nothing; carrying it on the record means the scope travels with the mapping instead of
living in a document. `approved_mappings` is now 2 of 2 configured.

Deliberately unchanged: `pending_target_candidates` keeps `staytypeid` 11 with
`target_concept_id: null`. Decision A approved a **concept pair for a scope**, not the
`staytypeid` -> catalog 85656 **binding**, and 85656 is already bound to `fall_status.fallstatus`;
`shared/vocabulary/visit_detail_contract.py` would also reject a target on a pending candidate.
`mappings/visit_occurrence_mapping.json` was untouched at that point. It was signed, pinned and wired
into the pipeline later the same day; see "VISIT_OCCURRENCE approval and registry wiring (2026-12-21)".

### Consequences in the engine

`describe_adapter_blockers` on the shipped config is now `activatable: true` with an **empty** blocker
list, and `--mapping-mode approved` resolves the pair from the registry on its own. Nothing else in the
discipline moved: a pending mapping is still never auto-approved, the resolver still only *reports* in
`shadow` mode, a loader's concepts still come only from `ApprovedVisitDetailConcepts`, and `run_all_postgres_etl.py`
— which has no `--mapping-mode` and therefore runs `shadow` — still reports `approval_pending`.

### Read-only verification after the signature, 2026-12-21

| Check | Result |
| --- | --- |
| `run_visit_detail_postgres_etl.py --mapping-mode approved --row-limit 5` | resolves from registry: `resolved_from=local_mapping_registry`, `approved_by=Egor Porotikov`, `approved_at=2026-12-21`, `9201` / `32817`, versions `Visit 20211216` / `Type Concept 20260202`; `applied_to_transformation=True`, `approval_gate_bypassed=False`; `load_ready=5`, `pending_validation=0`, every other DQ metric 0, exit 0, no write path |
| `run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5` | `adapter activatable=true blockers=[]`, yet `applied_to_transformation=False`, `approval_gate_bypassed=False`, current concepts `detail_null_type_null: 5` — reporting capability is not applying it |
| `run_single_patient_end_to_end.py --candidate-scan-limit 5 --care-site-rule station_then_department --mapping-mode approved` | 9/9 stages `ok`, exit 0: `visit_detail ... valid_details=1 pending_details=0 approval_supplied`, `dry_run=True`, `references_checked=3 references_present=3`, `unit_referenced=1`, `mapping_mode=approved blockers=0 shadow_mapped=1`, remaining shadow reason `staytypeid:catalog_field_binding_pending_review`, `writes=0` |
| `run_all_postgres_etl.py --row-limit 5` | 3/3 stages `ok`, VISIT_DETAIL still `load_ready=0 pending=5 approval_pending` (no `--mapping-mode`, so `shadow`), `writes=0`, exit 0 |
| target row counts after every run above | `visit_detail=0`, `visit_occurrence=1`, `care_site=9838`, `transaction_read_only = on` (person 1640270, above the 2026-12-18 note of 1640060; not caused by these runs, not investigated) |
| `python -m pytest tests` / `unittest discover` | 347 passed, 11 skipped / 347 OK |

Still open after the approval: the guarded single-record load of §8 of the dossier (never executed,
`dev_omop.visit_detail` is empty), the `staytypeid` catalog binding, and a rule for far-future `ende`
sentinels (2 of 1387 sampled rows) before any bulk load.


## VISIT_OCCURRENCE approval and registry wiring (2026-12-21)

Reviewer **Egor Porotikov** approved the VISIT_OCCURRENCE concept mapping on 2026-12-21
(record `VO-APPR-2026-12-21`, dossier
[`visit_occurrence_concept_approval_record.md`](visit_occurrence_concept_approval_record.md)):

| Source (`ORBIS.fall_status.fallstatus`, catalog 85656, `lid`) | Target | Role |
| --- | --- | --- |
| `11` (`stat`, inpatient) | `9201` Inpatient Visit | `visit_concept_id` |
| `1` (`amb`, outpatient) | `9202` Outpatient Visit | `visit_concept_id` |
| no source code | `32817` EHR | `visit_type_concept_id` |

The reviewer supplied the three mappings, the reviewer identity and the review date. The dossier's
signature block is an **electronic record of that approval**, written down on the reviewer's
instruction of 2026-12-21 and mirroring the registry records; no handwritten signature is simulated,
and the ETL implementation chose no concept, reviewer, date or scope of its own.

### What changed in the code

`mappings/visit_occurrence_mapping.json` moved to `version 1.1`: three approved records, `concept_roles`
with `visit_concept_id` (`match: approved_status_codes`, `precedence: ["11", "1"]`) and
`visit_type_concept_id` (`match: single_code`), and vocabulary versions pinned to the measured installed
strings. `shared/visit_occurrence_mapping.py` gained the approval adapter
(`describe_visit_adapter_blockers`, `registry_visit_approval_metadata`, `build_approved_visit_concept_rules`,
`resolve_approved_visit_concept_rules`, `ResolvedVisitConceptMapping`, `resolve_visit_mapping_mode`).
`transform/visit_occurrence_transform.py` now takes
`rules: ApprovedVisitConceptRules | None = None` and contains **no concept id of its own**; the five
module constants (`INPATIENT_VISIT_CONCEPT_ID`, `OUTPATIENT_VISIT_CONCEPT_ID`, `VISIT_TYPE_CONCEPT_ID`,
`INPATIENT_STATUS_ID`, `OUTPATIENT_STATUS_ID`) are gone. `validate_visit_occurrence` takes the same rules
object; without it the reason is `no approved VISIT concept mapping (concept_rules_missing)`.

Because the VISIT_DETAIL prototype builds its parent visits in memory, the VISIT rules are now a
dependency of that pipeline too: `run_visit_detail_postgres_etl.py` resolves them from the registry on
every run (exit 1 if the approval is revoked) and passes them down as `visit_rules`; the same applies to
`run_single_patient_end_to_end.py`, `run_all_postgres_etl.py` and `run_cross_table_validation.py`. The
DB-free `run_visit_occurrence_csv_etl.py` resolves offline and reports `vocabulary_verified=False`.

### Measured source evidence (read-only, aggregates only, 2026-12-21)

Catalog 85656 in `ORBIS.v_catalog_lang`, language `de`, has **9** leaf entries: 0 `neut`, 1 `amb`,
9 `not`, 10 `vor`, 11 `stat`, 12 `nach`, 13 `teil`, 20 `verl`, 25 `bgl`. The two approved labels match
the two approved concepts (`stat` = inpatient, `amb` = outpatient); the label reading and the wording of
`approved_scope` / `approved_limitation` were recorded by the ETL implementation from this evidence.

| Measurement | Value |
| --- | --- |
| `ORBIS.fall_status` rows | 5,512,244 |
| rows carrying lid 11 | 1,712,571 |
| rows carrying lid 1 | 3,194,766 |
| rows carrying another or no code | 604,907 |
| completed cases (`falltyp = 2`, full population) | 1,675,821 |
| classified inpatient (lid 11, by precedence) | 1,613,080 (96.26 %) |
| classified outpatient (lid 1, no lid 11) | 201 (0.012 %) |
| status rows but neither approved code | **62,538 (3.73 %)** — `pending_classification`, never loaded |

Per-code measurement of the **unclassified** codes (rows / completed cases, full population,
read-only 2026-12-21): 0 `neut` 0 / 0, 9 `not` 0 / 0, 10 `vor` 373,053 / 132,861, 12 `nach` 126,094 /
121,526, 13 `teil` 63,519 / 62,544, 20 `verl` 42,241 / 0, 25 `bgl` 0 / 0. Codes 0, 9 and 25 exist in
the catalog but never occur in the source. None of them can obtain a concept: `classify` returns
`None` outside `{11, 1}`, both concept columns stay null, and the case is excluded as
`pending_classification` — the excluded report carries no concept columns at all.

`run_vocabulary_validation.py` confirms 9201 / 9202 / 32817 as standard concepts in `Visit` / `Visit` /
`Type Concept`, valid, without `invalid_reason`, against installed versions `Visit 20211216` and
`Type Concept 20260202`.

### A/B comparison on identical data

The same read-only frame (92 completed cases / 89 distinct persons) went through the old hardcoded
transformation and through the registry-resolved rules: 92 candidates, 60 `included`,
32 `pending_classification`, 30x 9201, 30x 9202, 32 null, 92x 32817 in both runs. `concepts_from`
changed from hardcoded to `local_mapping_registry`; every aggregate stayed identical.

### Read-only verification, 2026-12-21

| Command | Result |
| --- | --- |
| `python run_visit_occurrence_postgres_etl.py --row-limit 100` | 100 valid visits, `mapping_mode=approved concepts_applied=True`, exit 0 |
| `python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 100` | `comparison_baseline=approved_registry_rules`, matching 100, differing 0, unresolved 0, `approval_adapter activatable=true blockers=[]` |
| `python run_visit_occurrence_postgres_etl.py --mapping-mode shadow --row-limit 100` | 0 valid visits, 100 `pending_classification` with `concept_rules_missing` — fail-closed proof |
| `python run_all_postgres_etl.py --row-limit 100` | 3/3 stages `ok`, `writes=0`, VISIT stage reports `concepts_from=local_mapping_registry approved_by=Egor Porotikov approved_at=2026-12-21` |
| `python run_single_patient_end_to_end.py --candidate-scan-limit 5 --mapping-mode approved --care-site-rule station_then_department` | 9/9 stages `ok`, `visit_mapping_records=3 visit_mapping_pending=0 concepts_checked=3 concepts_unusable=0`, `writes=0` |
| `python run_vocabulary_validation.py` | 5/5 concepts found and valid, exit 0 |
| target counts before / after | `person 1,640,270`, `visit_occurrence 1`, `visit_detail 1`, `care_site 9,838` — unchanged, nothing was written |
| `python -m pytest tests` / `unittest discover -s tests` | 371 passed, 11 skipped / 371 OK (baseline before this change: 347) |

With this the VISIT_OCCURRENCE mapping is **technically complete for the approved scope**
(`docs/visit_occurrence_concept_approval_record.md` §9): signed registry records, no hardcoded
concept, fail-closed resolution, unchanged A/B behaviour, and the read-only verification chain green.
Still open: status codes 0, 9, 10, 12, 13, 20 and 25 have no approved concept, so their cases are
never loaded; `fallnr` as `visit_source_value` and the optional VISIT_OCCURRENCE assignments are
undecided; no bulk or single-record write has been executed for this mapping.

## CARE_SITE centralization, identity vs. terminology (2026-12-21)

CARE_SITE was audited before anything was changed, because the target is already populated and the
reconciliation is clean: adding a loader or a concept would have been unnecessary work.

### What the code does now

`mappings/care_site_mapping.json` is the central CARE_SITE configuration, modelled on the VISIT files
but with an `identity_mapping` block instead of concept mappings:

* `identity_mapping` records `care_site_id <- orgaebene.oebeneid` (integer identity),
  `care_site_name <- oebenename`, `care_site_source_value <- oebenekurz`, and explicitly records that
  `place_of_service_concept_id`, `place_of_service_source_value` and `location_id` are not populated.
  Its evidence class is `verified_by_read_only_measurement`; `confirmed_by_source_owner` and
  `reviewed_by` are null because nobody confirmed or approved it.
* `care_site_level_rules` holds the level rules that decide which attendance column fills
  `care_site_id` (`none` / `station` / `department` / `station_then_department`) plus the usability
  guards. **Decision CS-D2 (recorded 2026-12-21) set the default to `station_then_department`**; the
  decision block in the file names it, and `transform/visit_detail_transform.py`
  (`CARE_SITE_RULE_DEFAULT`), `run_single_patient_end_to_end.py`, `run_all_postgres_etl.py` and
  `run_visit_detail_postgres_etl.py` implement it. Two guards keep the two places together: the
  contract refuses a `default_rule` the recorded decision does not cover, and the transformer refuses a
  default that differs from the implemented constant. The contract also refuses to loosen
  `reject_negative_ids` or `require_signed_32_bit_integer` from configuration. The decision record
  carries `reviewed_by: "Egor Porotikov"` / `reviewed_at: "2026-12-21"` together with its own
  `decision_scope` and `scope_limitation`.
* `column_defaults` records **decision CS-D1**: `place_of_service_concept_id` takes the CDM sentinel
  `0` and no place-of-service terminology. A default is a formal column decision, not a clinical
  mapping, so the contract requires `clinical_meaning: false`, requires the concept to be listed in
  `target_concepts` (so the installed vocabulary validates it), requires `reviewed_by` and
  `reviewed_at` to appear together, forbids `approval_status` or a concept id inside a decision record,
  and refuses **any value other than 0 while `approval.status` is pending**.
* `shared/vocabulary/care_site_contract.py` refuses the dangerous shapes: a pending candidate that
  already carries a concept, an approved mapping while `approval.status` is pending, a reviewer name
  in a pending configuration, a concept column mapped by the identity mapping, a verified identity
  without measured evidence, and rule/level references that do not exist.
* `shared/care_site_mapping.py` resolves the identity mapping, reads the (currently empty)
  `LocalMappingRegistry`, and validates every configured concept through `ConceptLookup` and
  `VocabularyRepository`, including the installed vocabulary version. It applies nothing; the sentinel
  is reported separately as `place_of_service_column_default` and only counts as confirmed when the
  installed vocabulary actually returns concept 0.
* `run_care_site_reconciliation.py --mapping-report` prints that state read-only. The identity part is
  reported as resolved; `terminology_activatable` is false with these blockers:
  `approval_pending`, `catalog_binding_not_verified:ORBIS.orgaebene.orgatype`,
  `shorttext_is_null_for_all_20_entries`, `lid_values_are_synthetic_ORGATYPE_placeholders`,
  `source_owner_semantics_missing`, `place_of_service_source_value_undecided`,
  `place_of_service_vocabulary_not_installed`, `orgatype_catalog_labels_missing_in_source`,
  `source_owner_semantics_missing`. `decided_questions` lists `CS-D1` and `CS-D2` separately from the
  still open `CS-D3 … CS-D8`, and `decision_register` shows both reviewer decisions with their
  `changes_approval_status: false`; `orgatype_concept_mappings_approved` stays `0`. `closure`,
  `unit_reference_policy` and `prepared_changes` are reported as well.

### Identity mapping vs. terminological mapping

Identity mapping needs no reviewer: it copies a primary key. Terminology needs one, and it is not
available:

* `dev_omop.vocabulary` has **no `Place of Service` row** and `dev_omop.concept` has **0** such
  concepts, so `place_of_service_concept_id` has no target concept to point at. Measured through
  `VocabularyRepository.get_vocabulary_version("Place of Service") -> null`.
* `ORBIS.orgaebene.orgatype` has 20 distinct values and **catalog 44133** covers **20 of 20** of them,
  as `dbuid` and as `lid`, language `de` only - but `shorttext` is NULL in all 20 entries and `lid` is
  a synthetic `ORGATYPE_<n>` placeholder, so there is no readable semantics to map. The binding stays
  `pending` with `mapping_code_field: null`; technical key coverage is never treated as confirmation.
* In the attendance scope only four orgatype codes occur: 44155 (206 units), 44147 (128), 44152 (84),
  44161 (64); 232 of the 482 in-scope unit names contain `(INAKTIV)`.

### Measured data quality (read-only, aggregates only, 2026-12-21)

| Check | Result |
| --- | --- |
| `run_care_site_reconciliation.py --levels department,station --max-units 0` | `orga_units_checked=482`, `units_aligned=478`, `units_missing_in_target=0`, name/source mismatches 0/0, `negative_id_absent=4`, exit 0, `clean=true` |
| CARE_SITE ids | 9,838 rows, 9,838 distinct, 0 duplicates, 0 negatives, 0 rows without an `orgaebene` match |
| Organization levels in `fall_aufenthalt` (19,103,764 rows) | department filled 14,499,310 (7,388,819 negative, 3 distinct ids); station 7,969,436 (42,251 negative, 1 id); bed 4,387,010; room 4,474,637; **0 dangling references** |
| Levels outside the reconciled scope | bed 4,887 and room 1,402 distinct units, already 100 % present in target CARE_SITE |
| Unit names | 112 duplicated `care_site_name` values (max 952 repetitions) and 118 duplicated source values (max 954) -> names cannot be used as join keys; 0 nulls; 805 names contain `(INAKTIV)` |
| Concept ids | `place_of_service_concept_id` non-null in 0 of 9,838 rows; Place of Service vocabulary not installed |
| LOCATION references | `dev_omop.location` has 0 rows, `care_site.location_id` is null in every row, 0 dangling references |
| Unknown organization types | 0: every orgatype code resolves inside catalog 44133, but 100 % of those entries are unlabelled |
| Source orga population | 9,843 rows, 5 negative ids, 1,081 with a closed validity period, 9,361 never referenced by attendances |

### CS-D2 impact and loader safety of the new default (read-only, 2026-12-21)

| Scope | rows | from station | department fallback | `care_site_id` filled | stays null | rows with a negative unit |
| --- | --- | --- | --- | --- | --- | --- |
| pipeline scope (`movementtype = 157114 AND staytypeid = 11`) | 6,402,841 | 6,395,506 | 6,990 | 6,402,496 (99.9946 %) | 345 | 0 |
| outside pipeline scope | 12,700,923 | 1,531,679 | 330,034 | 1,861,713 (14.66 %) | 10,839,210 | 7,388,819 |
| whole `fall_aufenthalt` | 19,103,764 | 7,927,185 | 337,024 | 8,264,209 (43.26 %) | 10,839,555 | 7,388,819 |

The units the decided rule would actually use in pipeline scope are **157 distinct ids, all 157 present
in `dev_omop.care_site`, 0 absent, 0 attendance rows the loader would reject**. Inside the pipeline
scope no row carries a negative unit, so the placeholder problem (CS-D3) does not limit this decision.
VISIT_OCCURRENCE does not use this level rule: since **CS-D9 (2026-12-21)** its `care_site_id` is the
first valid station of the case, selected from all attendances of the fall (`beginn` nulls last, then
`fallaufenthaltid`), see section "Fall-Level CARE_SITE (CS-D9)" below. Before CS-D9 the fall-level
extraction carried no orga column and `care_site_id` stayed null.

`_resolve_care_site_id` was run old-versus-new over 2,000 real read-only station/department pairs
(including 22/107 nulls and negative placeholders) for all four rules, plus 10 synthetic edge cases:
**0 differences**, and the complete 19-column VISIT_DETAIL output is identical for all four rules; only
the default changed, from `none` to `station_then_department`.
`tests/test_care_site_mapping.py` (47 checks) pins the contract refusals, all nine decision records with
their reviewer and scope limitation, the fact that the decisions grant nothing else, the empty
concept map, the sentinel validation, the drift guard and the absence of a CARE_SITE loader;
`tests/test_visit_occurrence_care_site.py` (38 checks) pins CS-D9. The full suite is
**459 passed / 11 skipped** (`python -m pytest tests`) and **459 OK**
(`python -m unittest discover -s tests`).

Read-only end-to-end on 2026-12-21 after both decisions:
`run_single_patient_end_to_end.py --candidate-scan-limit 5 --mapping-mode approved` (no
`--care-site-rule` flag, so the decided default applies) -> 9/9 stages ok,
`care_site stage ok: care_site_rule=station_then_department pipeline_fills_care_site_id=1
unit_referenced=1 target_care_site_rows=1`, `care_site:6/6` columns, `writes=0`;
`run_all_postgres_etl.py --row-limit 100` -> 3/3 stages ok, `care_site_from_station=100`,
`care_site_unit_absent=0`, `care_site_unit_unusable=0`, `writes=0`;
`run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 50` -> `applied_to_transformation=False`,
exit 0; `run_care_site_reconciliation.py --mapping-report` -> exit 0, `clean=true`,
`place_of_service_column_default.confirmed_against_installed_vocabulary=true`. No CARE_SITE row was
written, renumbered or reloaded.

### Closure of the identity mapping scope (2026-12-21)

CS-D3 … CS-D8 were decided on 2026-12-21 by the same reviewer and are recorded with him, so CARE_SITE is
**technically closed for the measured identity mapping** (`closure.status =
technically_closed_for_identity_mapping` in the configuration, dossier section 10):

* **CS-D3** negative placeholder ids stay NULL and became their own data-quality cause - the transform
  labels them `negative_unit_placeholder` (a non-integer id stays `unit_out_of_range`) and the VISIT_DETAIL
  quality report exposes `care_site_negative_unit_placeholder` and `care_site_unit_out_of_range`.
* **CS-D4** expired and `(INAKTIV)` units may be referenced while their identity is verified:
  `unit_reference_policy` records `allows_expired_units`/`allows_inactive_named_units` true and
  `requires_identity_verification` true, and the contract refuses to switch the last one off. The loader
  FK guard is the enforcement; measured in scope: 1 expired unit (11,599 rows), 60 `(INAKTIV)` units
  (1,041,508 rows), all 157 units present in the target.
* **CS-D5** `location_id` stays NULL and LOCATION becomes a separate project (112 of the 151 usable units
  have several current address rows and the address types are unlabelled).
* **CS-D6** the missing `organization_id` is an accepted, documented schema deviation; no DDL, no
  repopulation.
* **CS-D7** no CARE_SITE loader; `run_care_site_reconciliation.py` stays a required check
  (`closure.required_checks`).
* **CS-D8** the NULL-to-0 UPDATE is prepared in `prepared_changes` (statement, preconditions,
  verification, measured 9,838 planned rows) with `execution_authorised: false`; the contract refuses a
  prepared change that claims authority and a test proves no source file updates `care_site`. It has not
  been executed.

Still open on purpose: the terminological classification (all 20 orgatype codes pending, `mappings`
empty, `approval.status` pending, `terminology_activatable` false), `place_of_service_source_value`,
LOCATION as its own project, and CS-D8 execution.


### Fall-Level CARE_SITE für VISIT_OCCURRENCE (CS-D9, 2026-12-21)

CS-D9 entscheidet, welche Orga-Einheit `dev_omop.visit_occurrence.care_site_id` fuellt: die **erste
gueltige Station des Krankenhausfalls**. Ein Fall (`ORBIS.fall`) traegt keine eigene Orga-Spalte, die
Information liegt auf `ORBIS.fall_aufenthalt`, also werden **alle** Aufenthaltsabschnitte des Falls
(`fallid`) einbezogen — ohne Filter auf `movementtype`, `staytypeid` oder Orga-Ebene.

Reihenfolge und Gueltigkeit kommen ausschliesslich aus `visit_occurrence_unit_rule` in
`mappings/care_site_mapping.json`:

1. Sortierung `beginn` aufsteigend, ein Aufenthalt ohne `beginn` zaehlt zuletzt; bei gleichem Beginn
   entscheidet der Primarschluessel `fallaufenthaltid` — die Reihenfolge ist damit total und
   wiederholbar, kein Textfeld entscheidet.
2. `require_positive_unit_id` und `require_signed_32_bit_integer` sind erzwungen; das Contract
   verweigert das Abschalten (Code-Entscheidung, kein Konfigurationsschalter).
3. `require_target_reference` prueft gegen `dev_omop.care_site.care_site_id` (CS-D4
   Identitaetspruefung). Eine Station, die im Ziel nicht installiert ist, ist keine Referenz und wird
   uebersprungen; die naechste Station wird geprueft.
4. Keine gueltige Station -> `care_site_id` bleibt NULL. Kein Fallback auf die Abteilung, keine
   erfundene Referenz (`no_valid_unit_action: null`).

Implementation: `extract/visit_care_site_postgres_extract.py` (liest Aufenthaltszeilen der Faelle und
die installierten CARE_SITE-IDs, read-only; die Zeilengrenze wirft, statt zu kirzen, weil eine
fehlende Aufenthaltszeile die erste gueltige Station verdecken koennte),
`transform/visit_occurrence_care_site.py` (reine Auswahlfunktion, ohne DB testbar),
`shared/visit_care_site_resolution.py` (Orchestrierung fuer alle Pfade),
`transform_visit_occurrence(..., care_site_assignments=...)` (Anwendung) und
`load/visit_occurrence_load.py` (lehnt eine `care_site_id` ab, die nicht in `CARE_SITE` existiert).
Ohne Assignments bleibt jeder Visit bei `_care_site_state = case_units_not_extracted` und NULL.

DQ-Zustaende (nur aggregiert, nie pro Satz): `first_valid_station`, `no_attendance_rows`,
`no_station_on_attendances`, `negative_station_placeholder`, `station_absent_in_target`,
`station_out_of_range`, `target_reference_unverified`, `case_units_not_extracted`. Die VISIT_OCCURRENCE
DQ-Metriken heissen `care_site_from_first_station`,
`care_site_negative_station_placeholder_cases`, `care_site_station_absent_in_target_cases` und
`care_site_case_units_unresolved`.

Messwerte (read-only, 2026-12-21, alle abgeschlossenen Faelle): 1.675.821 Faelle mit 10.040.317
Aufenthalten; **1.675.683 Faelle (99,9918 %) erhalten die erste gueltige Station**, 138 Faelle haben
ueberhaupt keine Station und bleiben NULL; 0 Faelle mit ausschliesslich negativen Platzhaltern;
**0 positive Stations-IDs fehlen in `dev_omop.care_site`** (die Zielpruefung hat also in keinem Fall eine
spaetere Station ausgewaehlt); 126 verschiedene Stationen werden benutzt; 36.974 Faelle haben
mindestens einen Aufenthalt ohne `beginn`.

Verifikation an einer begrenzten Stichprobe (100 Faelle, 866 Aufenthaltszeilen, 58 verschiedene
Stationen, alle installiert): 100 x `first_valid_station`, 0 negative oder unzulassige IDs, 0 IDs ohne
Zielreferenz, **0 Abweichungen gegen eine unabhaengige SQL-Implementierung derselben Regel**, identische
Zuordnung bei erneutem Lesen (deterministisch), `visit_concept_id`/`visit_type_concept_id` unveraendert,
Zielzaehler unveraendert (`care_site` 9.838, `visit_occurrence` 1, `person` 1.640.270,
`visit_detail` 1) und `writes=0`.

CS-D9 aendert **keine** VISIT-Concept-Mapping-Entscheidung und laesst die VISIT_DETAIL-Regel
`station_then_department` (CS-D2) unveraendert.

## Technical closure of CARE_SITE and VISIT_OCCURRENCE (2026-12-21)

CS-D9 is recorded as **validated**, so CARE_SITE and VISIT_OCCURRENCE are technically closed for their
measured scopes. The validation record is section 11 of `docs/care_site_mapping_approval_record.md`.
No further mapping rule was changed by this closure: `mappings/visit_occurrence_mapping.json` and
`mappings/visit_detail_mapping.json` are untouched, `mappings/care_site_mapping.json` keeps `mappings: {}`
with `approval.status: pending`, and no contract guard, decision scope, reviewer field or signature moved.
No database write, no bulk load and no commit happened; every read-only command left the target counts
unchanged (`care_site` 9,838, `visit_occurrence` 1, `visit_detail` 1, `person` 1,640,270, `location` 0).

Evidence captured at closure:

* **459 tests pass** (`python -m pytest tests` -> 459 passed / 11 skipped;
  `python -m unittest discover -s tests` -> 459 OK). CS-D9 is pinned by
  `tests/test_visit_occurrence_care_site.py` (38 checks) and the loader guard
  `test_care_site_reference_absent_from_target_is_refused`.
* **Measured coverage.** VISIT_OCCURRENCE: 1,675,683 of 1,675,821 completed cases (99.9918 %) receive the
  first valid station over 10,040,317 attendances, 138 cases have no station and stay NULL, 0 positive
  station ids are absent from `dev_omop.care_site`, 126 distinct stations are used. VISIT_DETAIL per CS-D2:
  6,402,496 of 6,402,841 in-scope rows (99.9946 %), 345 NULL, 157 of 157 units present. Target: 9,838 rows
  = 9,838 distinct ids, 478 of 482 referenced units aligned, the 4 absent being CS-D3 placeholders.
* **Required read-only checks green on the same date:** reconciliation (`clean=true`, config 1.4),
  `run_all_postgres_etl.py --row-limit 100` (`care_site_from_first_station=100`, VISIT_DETAIL still
  `station_then_department`, `writes=0`), the single-patient chain (9/9 ok), `run_vocabulary_validation.py`
  and both `--mapping-shadow` reports (`applied_to_transformation=false`).

Remaining limitations: `place_of_service_concept_id` is NULL in all 9,838 rows until the authorised CS-D8
change (no pipeline here may run it); the `orgatype` terminology stays unsigned and `mappings` empty;
LOCATION is its own project (CS-D5); the 138 station-less cases get no department fallback by decision; an
attendance without `beginn` sorts last (`nulls last`, 36,974 cases affected, measured harmless); CS-D6 stays
an accepted documented deviation. One **unexplained provenance** item, already flagged in `AGENTS.md` and
measured again during closure, is recorded rather than explained away: `dev_omop.visit_detail` holds one
row (`visit_detail_id` 10518, concepts 9201/32817, `care_site_id` 17062, parent visit 6350) although
`load/visit_detail_load.py` was never executed against `dev_omop`. It was not created in this session;
clarify it before the next VISIT_DETAIL load.


## CONDITION_OCCURRENCE Phase 2: readiness measurement and the CD decision dossier (2026-12-21)

Phase 2 keeps the Phase-1 boundary: **no transformer, no validation, no loader, no mapping file, no
approval**. What was added is a repeatable read-only measurement tool and the decision dossier
`docs/condition_concept_approval_record.md`, which documents CD-D1 … CD-D12 with evidence, options,
recommendation and impact, and keeps the signature block empty on purpose.

Modules added:

| Module | Role | Guard |
| --- | --- | --- |
| `extract/condition_occurrence_postgres_extract.py` | read-only extraction of `diagnosen` → `fall_diagnosen` → `fall_diag_arten`, the dictionaries, and population aggregates | `require_source_tables` before any query, person ceiling 100 (`validate_person_limit`), row ceilings raise instead of truncating |
| `shared/condition_mapping_analysis.py` | 12 code states per `(diagnr, diagtypid)` through `ConceptMapper` / `ConceptLookup` / `VocabularyRepository`, plus the approval gate on `LocalMappingRegistry` | reports `targets_applied: 0`, `auto_selection_performed: false`, gate `activatable: false` |
| `reporting/condition_report.py` | pure pandas data-quality metrics (duplicates, main/secondary, cancellation, date classes, references) | no database access, aggregate output only |
| `run_condition_occurrence_readiness.py` | the runner | no `--execute`, no authorization flag, no record id, so it cannot write |

Commands (read-only, from the repository root):

```powershell
python run_condition_occurrence_readiness.py --scope population `
  --report-json data\output\condition_readiness_population.json
python run_condition_occurrence_readiness.py --scope sample --person-limit 15 `
  --report-json data\output\condition_readiness_sample.json
```

Measured on 2026-12-21 (all figures aggregate-only, every query inside `SET TRANSACTION READ ONLY`):

| Scope | Result |
| --- | --- |
| `--scope population` | 15,292,756 diagnosis rows, 4,231,510 cases; 12,830,255 (83.90 %) with a valid ICD10GM Condition concept; 12,196,663 (79.75 %) with a unique standard target; 373,544 (2.44 %) ambiguous; 260,048 (1.70 %) without `Maps to`; 2,332,305 (15.25 %) code only outside Condition; 124,629 deprecated-only; 5,567 code absent; 173,889 `(diagnr, diagtypid)` pairs in the data against 16,787 codes |
| `--scope population` references | 513,710 diagnosis rows (3.36 %) without a `fall` row; 14,777,556 rows with the person in target `person`, 1,490 absent; **6** rows whose case exists in target `visit_occurrence`; 14,782,751 rows inside the VISIT classification scope; 32,954,372 classification rows, 3,283,971 (9.97 %) cancelled, 1 date before 1900, 21 beyond a one-year horizon |
| `--scope sample --person-limit 15` | 99 cases, 319 diagnosis rows, 238 code/version pairs, 160 codes, 24 catalog versions; 280 of 319 rows (87.77 %) with a unique standard target, 9 ambiguous pairs left unselected, 29 pairs with a target outside Condition, 1 deprecated source code; 712 classification rows, 12.64 % cancelled; 35 of 86 diagnosed cases carry several active `H` rows (max 9); 697 of 697 orga units present in target `CARE_SITE`; **0 of 99** cases present in target `visit_occurrence` |
| approval gate | `mapping_file_present=false approved=0 activatable=false`, blockers name the three concept slots plus `condition_occurrence_mapping.json:mapping_file_missing`; 12 open decisions |

Two findings are recorded as operational facts rather than defects. First, **per-code resolution is
latency-bound**: a single vocabulary read against `dev_omop` costs 0.6–1.3 s (`get_vocabulary_version`
1.31 s, `lookup_by_code` 0.57 s, `get_relationships` 1.25 s, `lookup_by_ids` 1.22 s), so
`ConceptMapper.resolve` costs ≈ 3 s per code and 1,143 codes (the 100-person ceiling) would need
≈ 57 minutes. The per-code pass is therefore capped by `--max-resolved-codes` (default 200) and the
cap is checked **before** the first read; `--scope population` measures the same code classes inside
the database instead. Second, the **sample is biased by construction** (lowest `persnr` = historical
records): its person gap is 5.05 % against 0.01 % in the population and only 22 of 99 cases are
completed, so CD decisions must be taken on the population figures.

Additional column evidence collected for CD-D7 and CD-D11 (population): `fremddiagid` is a
`character varying` filled in 32,954,200 of 32,954,372 rows, `fallid_trans` is never NULL (3.88 % of
its values miss `fall`), `sortnr` is never filled, `nostatistics` has a single value, `zuord` has 33
values filled in 100 % of rows, `diagnosistype` has 12 values in the 152xxx range, `verdacht` only
`G`/`V`/`Z`/`A` (87.5 % NULL), `gueltig_bis` is set in 0.006 % of rows.

Verification: 34 new synthetic offline tests (`tests/test_condition_readiness.py` plus the shared
fixture `tests/synthetic_condition_db.py`, in-memory SQLite, no `.env`, no network), total suite
**493 passed, 11 skipped** (`python -m pytest tests`) and **493 OK** (`python -m unittest discover -s
tests`). Target counters are unchanged after every run (`person` 1,640,270, `visit_occurrence` 1,
`visit_detail` 1, `care_site` 9,838, `condition_occurrence` 0, `location` 0), the log lines are proven
free of person numbers, case ids and ICD codes by test, `mappings/condition_occurrence_mapping.json`
still does not exist, and nothing was committed or pushed.

### CONDITION_OCCURRENCE Phase 2.1: decision proposal and executable rule demonstration (21.12.2026)

Phase 2.1 turns the open CD-D1 … CD-D12 list into something a reviewer can confirm line by line, and
it keeps the phase boundary: still **no** transformer, validator, loader, contract or mapping file, no
approval, no write.

* **Dossier extension** — `docs/condition_concept_approval_record.md` gained §2.4 … §2.8 (new read-only
  measurements), §8 (twelve confirmable rule texts, one per CD, each with its measured cost and the
  alternative if it is declined), §9 (what the executed rule demonstration proves and what it must not
  be read as), §10 (a per-decision confirmation table with a free text column for a modified rule) and
  §11 (the SQL behind §2.4 … §2.8, so the numbers are reproducible). §6 still holds no reviewer, no
  date and no signature, and now points at §10.
* **Executable demonstration, test-only** — `tests/condition_rule_examples.py` encodes the recommended
  rules as pure functions and `tests/test_condition_rule_demonstration.py` proves each one on synthetic
  data (34 tests, one block per CD). It lives in `tests/` on purpose: a test asserts that `transform/`,
  `load/`, `validation/` and `mappings/` contain no CONDITION file while the decisions are open.
* **New measurements** (all aggregates, all inside `SET TRANSACTION READ ONLY`): of 29,670,401 active
  classification rows (90.03 % of 32,954,372), 23,393,588 (78.84 %) have a unique standard target,
  677,936 (2.28 %) are ambiguous, 522,462 (1.76 %) have a valid concept without `Maps to`, **0** rows
  have only invalid targets, and 5,076,415 (17.11 %) have no valid Condition concept — the five classes
  sum exactly. The twelve used diagnosis kinds are tabulated per kind with active/cancelled/`H`/`N`
  volumes, and their column sums reproduce §2.1 exactly (29,670,401 / 9,553,106 / 20,117,295).
  2,057,913 of 4,198,883 cases with an active main diagnosis carry several of them; the strongest
  tie-break candidate (kind 5) decides only 1,579,564 cases and leaves 62.3 % undecided. 62
  `diagartid × hauptneben × verdacht` combinations exist (7 with ≥ 1 M rows), 22 `Condition Status`
  concepts are installed but that vocabulary carries **no** version string, `Type Concept` has 81
  concepts at `Type Concept 20260202`. `falldiagartid` is unique in all 32,954,372 rows and its maximum
  39,238,164 stays far inside the signed 32-bit range, which replaced the earlier hash-id proposal with
  an identity rule. Per catalog version the unique-target share is nearly flat (74.52 % – 82.18 %), but
  **all** 124,629 deprecated-only rows sit in versions ≤ 2021 and none in 2022–2026. In a 100-person
  batch under the recommended rules, 6,155 of 9,200 active rows (66.90 %) satisfy every rule at once,
  and the remaining unique-target rows are broken down by reason (103 after discharge, 24 before
  admission, 4 missing person, 1,015 cases without a discharge date where the window is not checkable).

Verification: 34 further offline tests (`tests/test_condition_rule_demonstration.py` against
`tests/condition_rule_examples.py` and the existing `tests/synthetic_condition_db.py` fixture), total
suite **527 passed, 11 skipped** (`python -m pytest tests`). Target counters are unchanged again
(`person` 1,640,270, `visit_occurrence` 1, `visit_detail` 1, `care_site` 9,838,
`condition_occurrence` 0, `location` 0), no CONDITION mapping file was created, and nothing was
committed or pushed.

## CONDITION_OCCURRENCE Phase 3: machinery behind a closed approval gate (2026-12-22)

Phase 3 built the CONDITION transformation chain **behind** the still-closed CD gate. No loader, no
`--execute`, no write, no approval exists; dossier §6 and §10 stay empty and no reviewer identity was
added anywhere. Dossier §13 records this state.

* **`mappings/condition_occurrence_mapping.json` now exists as a pending/inert scaffold:**
  `approval.status` pending without signature, `terminology_activatable` false, all twelve proposed
  rules CD-D1 … CD-D12 pending, one registry record proposing concept **32020** (vocabulary
  `Condition Type`, class `Condition Type`) with `approval_status` pending and no reviewer, pinned to
  `"Condition Type unversioned (measured 2026-12-22)"` because the installed `Condition Type`
  vocabulary entry carries a NULL version; `version_compatibility` lists 25 pending catalog versions
  and 0 confirmed (CD-D6: an identical code string never proves version compatibility).
* **Adapter** `shared/condition_occurrence_mapping.py`: strict config loader (refuses an `approved`
  status without signer, requires all twelve CD rule slots, requires the type-concept role to name the
  measured vocabulary/class), `describe_condition_adapter_blockers` / `condition_mapping_overview`,
  `resolve_approved_condition_concepts` (read-only; refuses every pending, unreviewed, ambiguous or
  unverified state; the dataclass itself rejects the VISIT type concept 32817), and
  `ConditionCodeResolver` — a `(diagnosis_code, catalog_version_id)` resolver wrapping the existing
  `ConditionConceptAnalyzer` with a per-code vocabulary cache and the CD-D6 per-version gate. The
  CD-D12 trailing `*`/`-` strip is implemented but **off by default** and needs its own approval.
* **Transformer** `transform/condition_occurrence_transform.py`: CD-D1 keeps cancelled classifications
  in the frame and marks them excluded; CD-D2 annotates multiple-H cases without ever ranking; CD-D3
  derives `condition_start_date` from `feststdatum` with plausibility bounds plus the
  `[aufndat, entldat]` window for completed cases and the lower-bound-only clause for open cases (a
  failed date is dropped and counted, never bent — the installed column is NOT NULL, so such a row is
  never load-eligible); CD-D10 normalizes `falldiagartid` and counts duplicates as conflicts. With
  `rules=None` (the shipped state) **no concept id is written anywhere**; a resolver is optional, so
  a structural pass can measure 100-person samples without per-code vocabulary reads.
* **Validator** `validation/condition_occurrence_validation.py`: the 16-column contract equals the
  measured installed shape, which is the **v5.3 form** (no `stop_code`, no `verified_status` /
  `verify_source`, but `condition_status_source_value`; all ids INTEGER) — an installed deviation like
  CARE_SITE's six-column table; the NOT NULL set is guarded; concept 0 stays pending review (CD-D5);
  the type concept must equal the gate decision (CD-D9); `condition_status_concept_id` must stay NULL
  (CD-D7); a missing parent visit keeps the row pending (CD-D8, loader-enforced because the installed
  table has zero foreign keys); a duplicate id is rejected (CD-D10).
* **Reporting:** `summarize_condition_transformation` / `format_condition_transformation_lines` in
  `reporting/condition_report.py` print aggregate state counts only — no codes, ids or row values.
  `extract/condition_occurrence_postgres_extract.py` gained `extract_condition_case_windows`
  (read-only, bounded) for the CD-D3 window.
* **Guard tests rewritten** (they used to assert absence): the shipped mapping file must exist but be
  pending/inert without any reviewer identity, the loader must stay absent, and
  `tests/condition_rule_examples.py` must never move into `transform/`. Approved behaviour is only
  ever tested with an injected synthetic configuration.
* **Measured chain run (read-only, 5 persons):** 62 cases / 110 diagnoses / 180 classifications;
  166 active / 14 cancelled; 84 dates inside the case window, 96 open-case lower-bound, 0 dropped;
  180 rows without a parent visit in the target (CD-D8); 47 distinct codes: 172 rows with a unique
  standard target, 8 outside the Condition domain; version compatibility 180/180 pending. Concepts
  applied **0**, load-ready **0**, rows written **0**; target counters unchanged. A 100-person sample
  exceeds the 200-code per-code ceiling (≈1,143 codes) and stays structural.

Verification: 28 new offline tests (`tests/test_condition_occurrence_phase3.py`), total suite
**555 passed, 11 skipped** (`python -m pytest tests`). Nothing was committed or pushed.

## CONDITION_OCCURRENCE approved mode and the permanent chain runner (2026-12-22)

Egor Porotikov explicitly confirmed **CD-D1 … CD-D12** on 2026-12-22 ("mit den genannten
Einschränkungen") and released **concept 32020** ("EHR encounter diagnosis", vocabulary
`Condition Type`) for **case-level EHR diagnoses**. The decision is recorded in
`docs/condition_concept_approval_record.md` §6, §10 and the new §14 (approval overview with scope,
limitations and remaining blockers); `mappings/condition_occurrence_mapping.json` now carries
`approval.status approved` with `signed_by: Egor Porotikov`, `signed_at: 2026-12-22`,
`terminology_activatable: true`, the twelve approved rule records, the approved 32020 registry
record (with `approved_scope`) and `version_compatibility` confirming **catalog version 43
(`ICD10GM 2026`) only** - the 24 historical versions stay per-version pending (CD-D6), the CD-D12
strip stays `off_by_default` (its rule text says so; activation is a separate explicit step), and
the CD-D7 status table stays absent (not delivered). **The rule approval is not a load
authorization: no loader exists and the tests keep asserting it.**

* **`run_condition_occurrence_chain.py`** is the permanent read-only E2E runner
  (extract → transform → validate → report). `--mapping-mode shadow` (default) applies no concept;
  `--mapping-mode approved` builds `ApprovedConditionRules` through the gate - which re-verifies
  the signed registry against the installed vocabulary on every run - and applies unique standard
  targets for the confirmed version only. Ambiguous codes never get a concept: they stay `0` with
  `pending_review` (CD-D5). `--person-limit` defaults to 5, hard ceiling 100; per-code resolution
  keeps the 200-code ceiling and is skipped with `--structural-only`. No `--execute`, no
  authorization flag, no record id, no loader import - it cannot write.
* **Measured in approved mode (read-only):** the gate verified 32020 against the installed table
  (the concept class is read there specifically because the shared `Concept` model does not carry
  it). The 5-smallest-ids sample contains no version-43 row: 0 concepts applied, 0 load-ready, 0
  writes - CD-D6 working as approved. In one person carrying version-43 rows, 22 rows received a
  real `condition_concept_id` plus 32020, verified against the installed vocabulary, and **all 22
  stayed pending on `parent_visit_absent_cd_d8`** (the target `visit_occurrence` holds 1 row).
  Population with version 43: 1,477,711 active rows / 148,353 persons / smallest person id 119328.
  A 100-person structural run measured 10,121 classifications (9,201 active, 920 cancelled, 186
  window-violating dates dropped) with 0 concepts and 0 writes.
* **Remaining blockers before a load-ready proof (§14.2):** the loader plus its authorized
  single-record path (a separate approval), parent visits in the target (CD-D8), per-version
  confirmations for historical data (CD-D6), the CD-D7 status table, an explicit CD-D12 activation
  and per-code decisions for the 677,936 ambiguous rows (CD-D5).
* **`run_condition_icd_version_comparison.py`** (dossier §15) is the read-only ICD-10-GM version
  comparison for ORBIS catalog versions against reference 43 (`ICD-10-GM Version 2026 (BfArM)`)
  and the installed `ICD10GM 2026`: per version it measures the vocabulary classes of every used
  code (unique / ambiguous / no Maps to / deprecated-only / outside domain / absent, the §12.2
  definitions) and the catalog classes (present with the same title, title changed, removed). The
  basis is the ORBIS per-version catalogs themselves - measured to be the complete official code
  system with 100 % titles (15,127 codes in 2004 up to 16,905 in 2026). `--versions` accepts lists
  and ranges (default 21-42), `--report-csv` stays inside the gitignored `data/output`. It emits a
  tiered recommendation and nothing else: no `--execute`, no authorization, no record id; it never
  reads or writes the signed mapping file and never confirms a version (guard tests). Measured
  22.12.2026 over 14,461,102 used rows: unique standard target 74.5-82.2 % everywhere;
  version-attributable blocks (deprecated-only + absent) fall from 5.22 % (2005) to ≤ 0.05 %
  (2022-2025); removed-catalog codes keep a unique vocabulary target in 60-92 % of their rows, so
  catalog removal is not an OMOP block. Recommendation: confirm 2022-2025 first, 2014-2021 with a
  title-change sample, 2004-2012 per case - a recommendation, not a confirmation.
* **Stage A release proposal (dossier §16, unsigned).** Egor Porotikov ordered the preparation of
  a targeted release of versions 39-42 (2022-2025) on 2026-12-22 - the order to prepare, not the
  confirmation. The proposal would auto-assign only codes that are title-unchanged against
  catalog 43 **and** have exactly one valid standard target (measured 73.48-79.41 % of the rows
   per version); title-changed, removed, ambiguous, deprecated and absent codes stay
   `pending_review`. At proposal time nothing was activated - the named confirmation followed the
   same day and was implemented in full, see the next section. The
   prepared second basis `extract/bfarm_icd_reference.py` parses the official BfArM
   `Systematisches Verzeichnis` XML and compares aggregates to the ORBIS catalogs (10 synthetic
   tests); it has never seen an original file, so every result stays
   `verified_against_original_file: false` until the XMLs are delivered. No download, no database,
   no writes in that module (guard tests).

Verification: 14 runner tests (`tests/test_condition_chain_runner.py`) plus 21 version-comparison
tests (`tests/test_icd_version_comparison.py`) plus 10 BfArM-parser tests
(`tests/test_bfarm_icd_reference.py`), guard tests rewritten for
the signed state, total suite **600 passed, 11 skipped** (`python -m pytest tests`; `unittest
discover` OK). Target counters unchanged (`condition_occurrence` 0); nothing committed or pushed.

## CD-D6 Stage A confirmed and implemented — catalog versions 39-42 with the mandatory title gate (2026-12-22)

Egor Porotikov confirmed the limited release the same day he had ordered its preparation:
"Ich, Egor Porotikov, bestätige am 22.12.2026 die begrenzte CD-D6-Freigabe gemäß §16.1." The
confirmation is recorded as **dossier §10.1** and implemented per the §16.5 checklist. Nothing else
moved: CD-D1 … CD-D12, concept 32020 and its scope, CD-D7 NULL status, `dagger_strip_activation:
off_by_default` and the loader/INSERT ban (tests keep asserting the absence) are unchanged, and the
version approval is still not a load authorization.

* **Signed state:** `version_compatibility` now confirms **`[39, 40, 41, 42, 43]`** (2022-2026);
  ids 10, 20 and 21-38 stay per-version pending. The new `title_gate` block (mode
  `unchanged_vs_reference_catalog`, reference 43, `mandatory: true`, pending reason
  `code_changed_or_removed_vs_reference_cd_d6a`) is **not switchable off**: the config loader, the
  adapter blockers and `ApprovedConditionRules.from_config` all reject a configuration that
  confirms a historical version without the mandatory gate (guard tests).
* **Engine:** `extract_condition_code_title_states()` measures each (code, version) pair of the
  used diagnoses against catalog 43 in one aggregate query inside `read_only_connection`
  (`unchanged` / `changed` / `removed`). The transformer applies the concept on a bound version
  **only when the title is unchanged and the standard target unique**; changed, removed and -
  fail-closed - unmeasured pairs stay concept 0 with `_concept_state = held_by_title_gate_cd_d6a`
  and their own DQ reason. Version 43 itself is never gated; CD-D4/CD-D5/CD-D6 keep their old
  behaviour for everything else. The chain runner opens its own read-only gate connection, reports
  `title_gate` (mode, reference, bound versions, pairs checked, held rows) and still cannot write.
* **Measured read-only (approved, 5 smallest-ids persons):** gate bound on [39, 40, 41, 42], 187
  title pairs checked, `held = 0`; **20 rows received an applied concept**, all title-unchanged
  with a unique target from the Stage A versions (this sample carries no version-43 row), and all
  20 stay pending on `parent_visit_absent_cd_d8`; `load_ready = 0`, `writes = 0`, target
  `condition_occurrence` still 0.
* **Tests:** 13 new Stage A guard/behaviour tests (loader refuses gate-less historical confirmations
  and a non-mandatory or wrong-reference gate; rules refuse a bypassed config; transformer holds on
  changed/removed/unknown, never gates 43; validator emits the dedicated reason) - total suite
  **613 passed, 11 skipped** (`python -m pytest tests`; `unittest discover` OK). Still no loader,
  no INSERT path, no commit, no push.

## CONDITION_OCCURRENCE single-load preparation: candidate search and loader design (2026-12-22)

Egor Porotikov ordered the **preparation** of the single-record CONDITION load on 2026-12-22:
find a candidate, verify the reference chain read-only, design the loader, execute no insert, keep
the mapping approvals untouched. The plan lives in `docs/condition_single_load_plan.md`; no loader
module was created at that date (`tests/test_condition_readiness.py` kept asserting its absence;
updated 2026-12-23: the loader was built on the owner's explicit single-load instruction - see the
final section of this document).

* **Measured candidate state (read-only, evidence in the gitignored
  `data/output/condition_single_candidate.json`):** no row satisfies all prerequisites at once.
  The target `visit_occurrence` holds exactly one row (`visit_occurrence_id = 6350`, 9201/32817,
  2006-01-07..2006-01-26); its full chain verified read-only - ORBIS case 6350 (`falltyp = 2`,
  window equal to the visit dates) and `person_id = 478695` present in the target person table.
  CD-D8 therefore admits exactly this one case as a parent.
* **The concrete blocker:** every classification of that case carries **catalog version 23**
  (20 active, 18 with a valid `feststdatum` inside the window - CD-D1/CD-D3 pass), and version 23
  is not in the confirmed `[39, 40, 41, 42, 43]`; the approved chain run over the person measures
  67 candidates, `catalog_version_pending_confirmation = 67/67`, 0 concepts applied,
  `load_ready = 0`, `writes = 0`. Symmetrically, persons carrying confirmed versions have no
  parent visit in the target.
* **Path to a real candidate (plan section 2):** the next authorized single-visit
  `run_visit_occurrence_postgres_etl.py` load (its own per-record authorization, parent-first)
  should target a completed case whose diagnoses include a confirmed version; only a row that
  leaves the full approved engine path (title gate included) as `load_ready` counts as a
  candidate. Building the loader and running its first insert stay separate, named decisions
  (dossier §14.2 item 1).
* **Safety:** every query ran under `SET TRANSACTION READ ONLY`; counters unchanged afterwards
  (`condition_occurrence` 0, `visit_occurrence` 1, `person` 1,640,843); no mapping file or
  approval touched; no commit, no push.

## Historical catalog version 23 (ICD-10-GM 2006) reviewed for the existing parent case (2026-12-22)

Egor Porotikov ordered a Phase-1..5 review of `diagtypid = 23` for the diagnoses of the one
existing target parent visit - explicitly **not** a confirmation of version 23;
`confirmed_catalog_version_ids` stays `[39, 40, 41, 42, 43]`. Decision proposal: dossier
**§17 (unsigned)**; evidence (gitignored): `data/output/condition_v23_code_review.json`.

* **Identification (measured from `orbis.diagnosetyp`):** id 23 = "ICD 10 Version 2006"
  (`D1006`, HL7 `I10-2006`, DE, cutoff 2006-01-01), the German modification ICD-10-GM 2006. The
  official BfArM 2006 source file was not delivered, so title states rest on the ORBIS catalog
  import (§16.6 stays open).
* **Case scope (read-only):** 20 classification rows (18 active, 2 cancelled `stornoartid = 1`,
  5 multiply-classified diagnoses), **6 distinct `(diagnr, diagtypid)` pairs**, all version 23;
  the person/visit reference re-verified.
* **Against installed `ICD10GM 2026`:** all 6 titles unchanged vs catalog 43; **4 pairs grade A**
  (exactly one valid standard target, SNOMED, Condition domain, no dagger/star codes; 11
  classification rows, 10 active), **0 pairs B** (nothing ambiguous, renamed or removed),
  **2 pairs C** (`maps_to_relationship_missing` - never loadable, 9 rows / 8 active). Equal
  titles are not full semantic proof: A is measured technical evidence, the named confirmation
  is still owed (dossier §17.6 blank).
* **Registry support and design:** the current gate decides per **version set** only - code-level
  confirmations are not representable, and confirming version 23 wholesale is forbidden. The
  designed extension `historical_code_confirmations` (dossier §17.5) adds per-`(code, version)`
  signed entries whose concept is applied only when the entry is signed, the title state against
  43 is re-measured as `unchanged` on every run (fail-closed) and the resolved target still equals
  the recorded unique standard Condition concept. Design only: no mapping file, no code change,
  nothing approved; building it and applying it stay separate named decisions.
* **Safety:** all reads under `SET TRANSACTION READ ONLY`; counters unchanged afterwards; no
  patient data exported; no commit, no push.

## CONDITION date guard, Stufe B proposal and the deferred crosswalk option (2026-12-22)

Egor Porotikov decided **A + B** on 2026-12-22: implement the diagnosis-date plausibility guard
and prepare the historical Stufe B (2014-2021) as a release proposal; the version-specific
crosswalk idea (C) is deferred but documented. The starting question - whether the engine should
pick the ICD version from the diagnosis date - measured first: `diagtypid` already carries the
time-correct version (only 0-107 rows per version predate their own catalog), and ICD-9/Swiss/
house catalogs are in the dictionary but unused in coded diagnoses (0 used rows), so the date can
only watch, never decide.

* **A - date guard (implemented):** `diagtypid` stays authoritative; `feststdatum` only proves
  plausibility. A determined date before the row's own catalog introduction, or more than three
  years after the catalog year, sets `_catalog_date_state`
  (`date_before_catalog_introduction` / `date_more_than_three_years_after_catalog_year`) and the
  validator keeps the row `pending_review` with reason
  `diagnosed_date_outside_catalog_horizon_plausibility_guard` - concept and version columns are
  never rewritten. Without a loaded catalog-year dictionary the guard stays unevaluated
  (`catalog_year_unknown`). Catalog years come from `orbis.diagnosetyp` via
  `catalog_version_years_from_dictionary()` (year code first, catalog name fallback - old imports
  carry NULL codes); `run_condition_occurrence_chain.py` loads them read-only per run and reports
  `date guard active=... catalog_years=23`. Impact measured **before** any activation: confirmed
  versions 39-43 lose 93+8 = 101 of 7,823,460 active rows (0.0013 %); Stufe B 31-38: 250 of
  11,801,864 (0.0021 %). 7 new synthetic tests; suite now **620 passed, 11 skipped**.
* **B - Stufe B proposal (dossier §18, unsigned):** ids 31-38 under the identical §10.1 rule; the
  title gate binds `confirmed - 43` automatically, so a confirmation would only extend
  `confirmed_catalog_version_ids` - no engine change. Row-weighted cross (read-only,
  `data/output/icd_version_stufe_b.csv`): auto-eligible 72.09-78.48 % per version, total
  **4,635,823 of 6,139,079 rows (75.51 %; corrected 2026-12-22 - the first draft's 65.7 % total was
  an addition error, the per-version figures were right)**; title-changed stays 1.10-3.19 %, removed 1.60-3.47 %,
  ambiguous ~2-2.7 %, structural 12-23 % (version-independent). Id 31 (2014) is recommended only
  after the title-change sample. **Nothing activated** - the confirmed list stays
  `[39, 40, 41, 42, 43]`; ICD-10-GM 2006 stays separate (§17 unsigned, its 4 grade-A pairs stay
  pending).
* **C - deferred (dossier §19):** per-year source vocabularies plus version-specific `Maps to`
  crosswalks documented with pros (coding-time semantics, changed/removed classes become
  workable) and cons (22 vocabularies and pins, new CD-D6/CD-D9 approvals, contract churn, and
  the title-gate path already covers 72.1-79.7 %). No vocabulary installed, no code, no approval.
* **Safety:** all measurements in `read_only_connection`; target counters unchanged
  (`condition_occurrence` 0, `visit_occurrence` 1, `person` 1,640,843); no commit, no push.

## CONDITION Stufe B finalised as a decision proposal (2026-12-22)

Stufe B (ids 31-38) was re-checked against dossier §18 and prepared for release without releasing
anything. The re-measurement confirmed all eight per-version figures (delta 0) and corrected an
addition error in the §18 first draft: **4,635,823 of 6,139,079 rows (75.51 %) are auto-eligible**
under the §10.1 rule. Disjoint classes (sum exact): auto-eligible 75.51 %, title-changed-but-
unique 113,772 (1.85 %), ambiguous 145,354 (2.37 %), removed 149,834 (2.44 %), no unique standard
target/structural 1,094,296 (17.82 %); date-guard deviations 250 of 11,801,864 active rows
(238 before, 12 beyond).

* **Mandatory 2014 title sample (technically executed):** all 361 codes whose normalised 2014
  title differs from catalog 43 (24,325 rows, 3.27 %; titles unique per code), classified by text
  similarity: parenthetical-only 17/2,940, minor 201/6,407, moderate 110/11,650, substantial
  (<0.60) 33/3,328; 281 codes / 23,726 rows keep a unique target. Full side-by-side review file
  (`data/output/condition_stufe_b_2014_title_review.csv`, gitignored); semantic assessment of the
  33 substantial changes (meaning shift vs. editorial) belongs to the named confirmer - dossier
  §18.2a. Text similarity is never a clinical statement.
* **Decision proposal dossier §18.7:** three selectable variants (all of 31-38 / 32-38 with 31
  held / any subset), each with its machine consequence (title gate binds, re-measure, all
  prohibitions unchanged). **Nothing released:** `confirmed_catalog_version_ids` stays
  `[39, 40, 41, 42, 43]`; §18.6 and §17.6 stay blank; the four 2006 code pairs stay pending.
  Measurement: `data/output/condition_stufe_b_decision_report.json` (read-only; disjoint-class sum
  verified against the row total).
* **Safety:** engine and date guard untouched; all reads `read_only_connection`; target counters
  unchanged (`condition_occurrence` 0, `visit_occurrence` 1, `person` 1,640,843); regression
  620 passed / 11 skipped; no commit, no push.

## CONDITION Stufe B signed: versions 32-38 (2015-2021) released (2026-12-22)

Egor Porotikov confirmed **variant 2 of dossier §18.7** by name on 2026-12-22 (recorded in §18.6,
including the protocol of his chat statement): limited release of **diagtypid 32-38** under the
identical §10.1 title-gate rule; id 31 (2014) deliberately held back pending the semantic review of
the §18.2a title sample; id 23 (2006) untouched (§17 unsigned). Pre-activation checks (same day):
the loader accepts the scope with zero blockers, the title gate stays mandatory and binds
[32-42], disabling it still raises at load, all held-back classes unchanged (title-changed-but-
unique 90,046, ambiguous 126,001, removed 124,003, no-unique-target 968,339 rows; disjoint sum
exact), date guard inside the new scope: 228 before + 12 beyond of 10,331,912 active rows.

* **Machine state:** `confirmed_catalog_version_ids` = **`[32, …, 43]`**, pending list now 13 ids
  (10, 20, 21-31); `confirmation_evidence`, `title_gate.confirmation` and `evidence` carry the
  Stufe B record; the gate itself (mode/mandatory/reference 43) unchanged. Approved-coverage for
  32-38 measured at **4,086,184 of 5,394,573 rows (75.75 %) auto-eligible**.
* **Approved read-only re-measurement (person-limit 5):** confirmed=12/pending=13, gate
  bound and bound-on-rows `[32..42]`, 509 pairs checked, **held=0**, compatibility
  confirmed=83/pending=97, applied concepts 0 and load_ready 0 (CD-D8, no target parent visit),
  **writes=0**. The single-load candidate search (`docs/condition_single_load_plan.md`) needs a
  re-run: a case with a target parent visit and 2015-2021 diagnoses can now satisfy CD-D6.
* **Tests:** the three shipped-state guards updated to the signed state (exact confirmed/pending
  lists, gate binding [32-42], `binds(31)=binds(23)=false`); **620 passed, 11 skipped** on both
  runners. The loader-absence guard stays; the release is not a load authorization.
* **Safety:** no database writes, no loader, no bulk loads; target counters unchanged; no commit,
  no push.

## CONDITION historical program - Phase A: ICD-10-GM 2014 release proposal (dossier §20, 2026-12-22)

Egor Porotikov opened a staged program to secure the mapping engine for every used ICD-10-GM
version 2004-2026 (Phase A: id 31 / 2014; Phase B: 2010-2013; Phase C: 2004-2009 incl. the §17
2006 pairs; Phase D: coverage report and per-version decision proposals; activation only after an
explicit named confirmation each). Existing releases `[32, …, 43]` unchanged. This step delivered
**Phase A only** and stopped for the decision.

* **Measured (read-only, identical to §18.2):** 8,089 codes used in diagtypid-31 case rows,
  744,506 rows; auto-eligible under the §10.1 rule **6,759 codes / 549,639 rows (73.83 %)**;
  held back: title-changed 203 used codes / 24,325 rows (the §18.2a sample stays valid - 361
  catalog codes, review file carries usage), removed 146 codes / 25,831 rows (104 of them with a
  unique target - the gate holds fail-closed), ambiguous 19,524, other-domain 113,573,
  no-standard-target 12,008 rows.
* **Machine simulation:** a temp config adding id 31 loads without blockers and binds the gate to
  **[31-42]**; the shipped mapping file was not touched.
* **Decision doc §20:** the title sample is a Fachpruefung, not a machine prerequisite (the gate
  holds changed/removed codes regardless); §20.3 lays out the three ways to treat the held-back
  50,156 rows; the agent recommends nothing; §20.4 confirmation block is blank.
* **Safety:** nothing confirmed, no writes, no loader, regression 620 passed / 11 skipped, no
  commit, no push.

## CONDITION id 31 signed + coverage program Phase B/C prepared (2026-12-22)

Egor Porotikov confirmed **option A for diagtypid 31 (ICD-10-GM 2014)** by name on 2026-12-22
(recorded in dossier **§20.4** with his seven listed CD-D6 safeguards - they restate the existing
machine rule: title unchanged vs 2026, exactly one valid standard concept, Condition domain,
changed/removed/ambiguous stay `pending_review`, no semantic equation from identical code
strings). Machine state: `confirmed_catalog_version_ids` = **`[31, …, 43]`**, pending = 12 ids
(10, 20, 21-30); the gate stays mandatory and now binds **[31-42]**. Approved read-only run:
`bound_on_rows=[31..42]`, 553 pairs, **held=0**, compatibility 91/89, applied 0, **writes 0**.

* **Coverage report (dossier §21, `condition_version_coverage_pivot.csv`):** program-wide
  2004-2026 **74.73 %** of used rows auto-eligible (11,431,076/15,295,834); released scope 31-43
  76.70 %; Phase B 70.4-72.9 % per version; Phase C 64.6-70.3 % (id 23 carries 519,954 used rows).
* **Phase B proposal (§22, unsigned):** ids 27-30 - the comparison tool tags them **tier_c**
  (catalog title-change share 5.63-7.92 %, above the §15.4 5 % line that asks for a semantic
  title sample before confirmation); blank confirmation block.
* **Phase C proposal (§23, unsigned):** ids 21-26 individually, tier_c (9.1-15.4 %; id 21 only 13
  used rows); **id 23 (2006) stays the §17 special case** - a version release would be its own
  named decision and does not replace §17.6 (still blank, the four grade-A pairs stay pending);
  the §17.5 `historical_code_confirmations` design is named as the per-code path, nothing built.
* **Safety:** no further version released, no writes, no loader, no bulk loads; regression
  620 passed / 11 skipped; target counters unchanged; no commit, no push.

## CONDITION Phase B/C fully investigated - severity-graded title samples per version (2026-12-22)

Both phases were measured completely and read-only, with two independent pipelines that agree
exactly on every changed-row count. §22/§23 now carry, per version: disjoint classes (auto /
unchanged-ambiguous / unchanged-other-domain / unchanged-no-target / changed / removed) and the
§18.2a-style severity split of title changes (parenthetical / minor / moderate / substantial
< 0.60 similarity). Substantial changes - the ones worth a semantic look: ids 27-30 carry
32-52 codes and 3,077-4,662 used rows each; ids 21-26 carry 58-81 codes and 63-7,693 used rows
(id 21 has 81 substantial catalog codes but only 1 used row). Review files (gitignored, side-by-side
2010-2013/2004-2009 titles vs 2026): `condition_phase_b_title_review.csv`,
`condition_phase_c_title_review.csv`, `condition_phase_bc_substantial*.csv`. **id 2004:** all 13
used rows individually examined (`condition_2004_used_rows.csv`): 10 title-unchanged (9 auto,
1 other domain), 2 changed-with-unique-target, 1 removed. **id 2006:** §17 stays the controlling
per-pair record - a version release neither replaces nor is replaced by §17.6; the four A-pairs
stay pending. Nothing activated; confirmation blocks remain blank; `confirmed_catalog_version_ids`
stays `[31, …, 43]`; regression 620 passed / 11 skipped; no commit, no push.

## CONDITION final release proposal 2004-2013 (dossier §22.3/§23.3, 2026-12-22)

The program closed with signature-ready per-id release blocks and measurement-based per-version
recommendations (drafts only - no agent approval). Final digest from the review CSVs: substantial
title changes actually **used in cases** number 12-27 codes per Phase-B version and 1-42 per
Phase-C version (id 21: exactly 1), 22-51 of the substantial codes per version carry a unique
target; moderate rewordings listed alongside as borderline. Text similarity is documented as a
review aid only - releases run exclusively through the §10.1 rule (identical normalized title +
unique standard target). Recommendations: release 27-30 and 24-26 under §10.1 after (or with an
explicit waiver of) the substantial review; 21 (full 13-row file) and 22 as trivial additions;
**id 23 recommended to stay unconfirmed as a version**, decided only pair-by-pair via §17.6.
Arithmetic outlook (§23.4): program-wide auto coverage would rise from 52.10 % to 72.34 % of all
used 2004-2026 rows (id 23 excluded). `confirmed_catalog_version_ids` unchanged `[31, …, 43]`;
title gate and date guard untouched; no writes, no loader, regression 620 passed / 11 skipped;
no commit, no push. The agent stops here and presents the decisions.

## CONDITION Phase B/C signed - final report (2026-12-22)

Egor Porotikov signed the limited releases of **§22.3 (ids 27-30, 2010-2013)** and **§23.3
(ids 21, 22, 24, 25, 26 - 2004, 2005, 2007-2009)** on 2026-12-22, recorded with reviewer, date and
protocol. Scope clause as signed: releases cover only codes passing every existing CD-D6 check;
changed/removed/ambiguous/non-uniquely-standardizable codes stay excluded; the documented
substantial-title-change reviews count as evidence, and no unproven semantic equivalence is
asserted. **id 23 (2006) is explicitly NOT released; the four §17 pairs stay pending.**

* **Machine state:** `confirmed_catalog_version_ids` = **`[21, 22, 24, …, 43]`** (22 ids), pending
  `[10, 20, 23]`; the mandatory title gate (reference 43) now binds [21-42] except 23; the date
  guard is untouched. Approved read-only run: `confirmed=22/pending=3`, 897 pairs checked,
  **held=0**, applied 0 / load_ready 0 (CD-D8), **writes=0**.
* **Coverage after release (from the §21 pivot):** in the released range, **11,065,724 of
  14,775,880 used rows (74.89 %)** are auto-eligible; across the whole 2004-2026 program
  **72.34 %** - exactly the §23.4 outlook. Open version ids: 10 and 20 (outside the program) and
  23 (via §17.6 pair decisions only).
* **Tests:** shipped-state guards moved to the signed state; **620 passed / 11 skipped** on both
  runners; the loader stays absent - the release is not a load authorization. Target counters
  unchanged (0 / 1 / 1,640,843); no commit, no push.

## CONDITION ICD-10-GM 2006 targeted close-out - prepared, not activated (2026-12.22)

Egor Porotikov tasked making the four technically-graded section 17 pairs individually reviewable
- without any automatic clinical release, stopping before activation.

* **Re-measured (read-only):** 4 grade A pairs each have exactly one valid `Maps to` relation to a
  standard Condition concept (4247238, 198082, 439314, 435835); 2 C pairs have zero `Maps to`
  relations (CD-D4, unfixable by any title release). Field comparison `orbis.diagnosen` 2006 vs
  2026: identical long/short titles and semantic attributes; only an import error-marker differs
  (`dimdi_geschlechtsbezugfehler` 2->1). Inclusion/exclusion/additional-coding notes exist neither
  in ORBIS (no tables/columns) nor as delivered BfArM 2006 originals - every signer must compare
  them against the official definitions externally (dossier section 17.7).
* **Official originals retrieved and compared same day (read-only, section 17.8):** the official
  BfArM files ICD-10-GM 2006 (systematics TXT, official status "Stand: 01.10.2005 mit
  Aktualisierung vom 24.10.2005") and ICD-10-GM 2026 (ClaML `icd10gm2026syst_claml_20250912.xml`,
  created 2025-09-12) were downloaded from the BfArM archive (download conditions accepted) and
  compared pair by pair: for all four A pairs the titles, inclusions, exclusions and coding notes
  are content-unchanged 2006 vs 2026 (editorial long-title form since GM 2017, sharpened
  exclusion target notations G95.1->G95.18 / I87.0->I87.0-, "(partieller)" wording in one I97.2
  exclusion; the drug-induction additional-code note and the chapter II ".8" rule are verbatim
  present in 2026). Agent recommendation for all four: fachlich kompatibel - an evidence entry,
  never a release: section 17.6 stays unsigned, CD-23-A1..A4 stay pending, version 23 stays
  unconfirmed; only Egor Porotikov signs, one confirmation per pair. C77.2/.5 exclusion now
  cites "C81-C86 C96.-" (editorial), still 0 `Maps to`, CD-D4 stands.
* **Mechanism built per the section 17.5 design:** `historical_code_confirmations` block with a
  contract validator (signature required for approved entries, duplicates and entries on globally
  confirmed versions refused, evidence fields mandatory); resolver state
  `catalog_version_pair_confirmed_by_code` plus fail-closed target drift; the transformer binds the
  mandatory title gate to a confirmed pair and re-measures it every run; a pair confirmation
  releases **all rows of that (code, version) pair**, not one case.
* **Template, not release:** the four entries CD-23-A1..A4 carry `approval_status pending` with
  empty reviewer fields and are inert; dossier section 17.6 now holds four blank per-pair
  confirmation blocks (target concept, reviewer, ISO date, scope formula; codes only in the
  gitignored config). Version 23 stays pending, ids 21/22/24-43 unchanged, C pairs stay excluded.
* **Read-only end-to-end on the real parent case 6350:** shipped config - 67 rows, all pending,
  0 concepts applied, writes 0. What-if with synthetic TEST signatures in a temp file only - 17
  pair rows applied, 10 load_ready (CD-D8), 0 title holds, C pairs still excluded, writes 0.
* **Tests:** 18 new synthetic tests (`tests/test_condition_code_confirmations.py`) move the
  regression to **638 passed / 11 skipped** (both runners). No loader, no writes, no commit,
  no push. Activation stops at the named per-pair confirmations in section 17.6.

## CONDITION ICD-10-GM 2006 pair release signed - four pairs active, version 23 otherwise still unconfirmed (2026-12-22, same day)

Egor Porotikov confirmed all four pairs by name on 22.12.2026 (recorded verbatim in dossier
section 17.6, basis the official 2006/2026 comparison in section 17.8), scope exclusively the
four named (code, diagtypid 23) pairs; every other ICD-10-GM 2006 code stays unreleased.

* **Registry now active:** CD-23-A1 C54.1 -> 4247238, CD-23-A2 C54.8 -> 198082, CD-23-A3
  I80.1 -> 439314, CD-23-A4 I89.8 -> 435835 carry `approval_status approved` with
  `reviewed_by "Egor Porotikov"` / `reviewed_at "2026-12-22"`; the shipped guard tests were
  rewritten to assert the signed state (4 approved, exactly these four pairs active, every other
  2006 code and the C pairs release nothing, version 23 stays in
  `pending_catalog_version_ids`, `confirmed_catalog_version_ids` unchanged).
* **Approval gate untouched and still binding:** the mandatory title gate (reference 43) is
  re-measured for the pair codes on every run and fails closed; the contract validator still
  refuses unsigned/duplicate/scope-crossing entries; CD-D4/CD-D8 stand. There is still no
  loader and no INSERT path.
* **Approved mode tested read-only on the real parent visit (case 6350 / target visit 6350):**
  historical line `entries=4 approved=4 pending=0 reference=43`; 17 pair rows applied
  (`catalog_version_pair_confirmed_by_code`), **10 load_ready** through the existing parent
  visit, 6 pair rows stay pending on CD-D8 (no parent visit in target), C pairs excluded
  (CD-D4), title gate `pairs_checked=24 held=0`, **writes 0** in every pass.

## Shared orchestrator gained approved mapping for VISIT_DETAIL (2026-12-23)

`run_all_postgres_etl.py` now offers `--mapping-mode shadow|approved` (default **shadow**, the
previous behaviour). Approved wires the SHARED `resolve_approved_visit_detail_concepts` (signed
registry + installed-vocabulary checks, pins `Visit 20211216` / `Type Concept 20260202`) into the
visit_detail stage - no second mapping implementation, no new concepts, no write path. The five
manual `--approved-*` flags stay the separate CLI path and are rejected together with
`--mapping-mode approved`, mirroring the standalone runner. A resolver refusal fails only the
visit_detail stage, applies no concepts, and logs its blockers; PERSON and VISIT_OCCURRENCE are
untouched.

* **Read-only E2E (2026-12-23, `--row-limit 5 --mapping-mode approved`):** resolver reports
  `9201`/`32817 resolved_from=local_mapping_registry approved_by=Egor Porotikov`; VISIT_DETAIL
  DQ: `load_ready=5 pending_validation=0 invalid=0 excluded=0
  unapproved_concept_mappings=0 missing_parent_visits=0`, care_site from first station 5;
  summary `person=ok, visit_occurrence=ok, visit_detail=ok failed=0 writes=0`. Shadow control
  run: `pending=5 approval_pending`, exit 0 - unchanged behaviour.
* **Tests:** 7 new synthetic orchestrator tests (shadow never calls the resolver; approved hands
  the registry pair to the pipeline; unsigned/vocabulary-mismatch/scope-violation refusals fail
  only the stage and never start the pipeline; the signed registry resolves through the stage;
  parser guards). Regression: **645 passed / 11 skipped**, `unittest discover` OK. No loader, no
  writes, no commit.

## CONDITION_OCCURRENCE controlled single loader built - dry-run measured, first INSERT pending (2026-12-23)

On the owner's explicit finalization instruction of 2026-12-23 (build the loader, dry-run it, the
write authorization comes separately), the controlled single-load path exists:

* **`load/condition_occurrence_load.py`** mirrors `load/visit_detail_load.py`: dry-run default
  (`execute=False`), one transaction, references re-checked inside the write transaction, existing
  target id = conflict (never an update). Contract = the installed 16-column v5.3 shape; the five
  measured NOT NULL columns plus `visit_occurrence_id` (CD-D8 loader-enforced); status concept must
  stay NULL (CD-D7); the type concept must equal the approved gate decision (CD-D9) and is
  vocabulary-verified; the condition concept must be a currently-valid standard `Condition`
  concept, never 0; PERSON and the parent visit must exist and the parent's `person_id` must match.
* **`run_condition_occurrence_single_load.py`**: exactly one `--classification-key`; no
  `--row-limit`, no selection mode, no bulk; a real INSERT needs `--execute` AND
  `--authorize-single-condition-load` AND approved mapping mode (shadow refuses). The candidate is
  proven only through the full approved pipeline (gate re-verified against the installed
  vocabulary, mandatory title gate, contract validator) and must be exactly one `load_ready` row
  for that key. Aggregate-only logging.
* **Guards rewritten to the new reality** (the same named build instruction retired the absence
  guards): `load/` holds exactly one `*condition*` file, `execute: bool = False`, exactly one
  INSERT statement, and the parser offers no bulk option. The chain runner stays write-free.
* **Re-measured (read-only, 2026-12-23):** installed `condition_occurrence` now carries a primary
  key (`xpk_condition_occurrence`) and eight foreign keys toward concept/person/provider/
  visit_detail/visit_occurrence - the 2026-12-22 dossier §12 "zero foreign keys" reading is
  superseded; row count 0; the loader keeps every guard itself regardless.
* **Read-only E2E (2026-12-23):** the SQL prefilter over the verified parent case 6350 returns
  exactly the ten 2006-pair keys (15132-15135, 27985, 28028-28030, 62510-62511); the runner's full
  approved dry-run for key 15132 measured one matching `load_ready` row, person total
  `load_ready=10`, `approved_by=Egor Porotikov approved_at=2026-12-22`, `dry_run=True`,
  `loaded_rows=0`, target still 0 rows, ~126 s (per-code vocabulary reads).
* **Commands:** dry-run (default, cannot write):
  `python run_condition_occurrence_single_load.py --classification-key <falldiagartid>`.
  Execute (NOT yet run; needs the separate write authorization):
  `python run_condition_occurrence_single_load.py --classification-key <falldiagartid> --execute --authorize-single-condition-load`.
* **Tests:** 26 new synthetic SQLite tests (`tests/test_condition_single_load.py`: insert, missing
  PERSON/parent, parent of another person, invalid/foreign-domain/tampered concepts, unapproved
  gate, unconfirmed version, title-gate hold, ID conflict, idempotency, rollback via trigger,
  dry-run default, missing authorization, bad key, contract). Regression: **677 passed / 11
  skipped**, `unittest discover` OK. No insert executed, no commit.

## CONDITION_OCCURRENCE first controlled single load executed successfully (2026-12-23)

On the owner's separate named write authorization of 2026-12-23, the first real INSERT through
`run_condition_occurrence_single_load.py` succeeded (`loaded_rows=1`, one `--classification-key`,
approved mode, double flag). Evidence (aggregate only, no personal identifiers):

* **Approved mapping path:** signed registry gate re-verified against the installed vocabulary on
  the run (`approved_by=Egor Porotikov`, `approved_at=2026-12-22`); the row resolved through the
  historical ICD-10-GM-2006 pair mechanism (dossier §17.6) to standard Condition concept
  **439314** with type concept **32020**.
* **PostgreSQL verification (read-only, 2026-12-23):** `condition_occurrence` holds exactly **1**
  row; `condition_concept_id=439314`, `condition_type_concept_id=32020`,
  `condition_status_concept_id` NULL (CD-D7), `condition_start_date` and `condition_source_value`
  present; the PERSON reference is valid and equals the parent visit's person, and the
  `visit_occurrence_id` points at the verified parent visit (CD-D8).
* **Repeat dry-run over the same key (read-only, independently re-measured):**
  `existing_id_conflicts=1`, `loaded_rows=0`, `dry_run=True`, target unchanged at 1 row - an
  existing id stays a conflict, never an update.
* **Status:** CONDITION_OCCURRENCE single-record ETL is complete and measured end to end. The
  remaining nine load-ready pair rows of the verified parent case each need their own named
  single-record authorization; **bulk loading remains NOT authorized and is implemented nowhere.**
  Version 23 stays globally unconfirmed (only the four signed pairs are released), all other 2006
  codes and unconfirmed catalog versions stay concept 0 + `pending_review`, the CD-D7 status
  concept stays NULL, and diagnoses without a target parent visit stay `pending` (CD-D8).
* **Regression after the load:** **677 passed / 11 skipped**, `unittest discover` OK. This
  documentation step performed no database writes and no commits.
## CONDITION_OCCURRENCE CD-D13 deduplication signed and implemented (2026-12-23)

Egor Porotikov confirmed CD-D13 by name on 2026-12-23 (dossier 24.2 rule, 24.8 signature):
strategy B - exactly one OMOP row per `falldiagnosenid`.

* **Selection:** active rows only (CD-D1 unchanged), then `diagartid` 5 (discharge diagnosis) >
  4 (department discharge) > 2 (admission) > others, then latest `feststdatum`, then smallest
  `falldiagartid`. The selection chooses a documentation stage inside one diagnosis group; it
  never selects a concept against another concept.
* **Grandfathering is mandatory and stands above the chain:** if any classification id of a
  group exists in the target, the whole group is done - no second insert, the loaded row is
  never touched. Conflicting codes/catalog versions/target concepts inside one group keep every
  row `pending_review` with reason `dedup_conflicting_group_no_selection_cd_d13` - never an
  auto-pick.
* **Architecture:** the single production home is `shared/condition_deduplication.py`, gated by
  the signed `deduplication` block in `mappings/condition_occurrence_mapping.json` (the config
  validator refuses an unsigned or drifted block at load time). Both runners execute it after the
  transform and before validation; `transform/condition_occurrence_transform.py` and
  `load/condition_occurrence_load.py` stay dedup-free (guard tests). CD-D10 is unchanged: the id
  stays the `falldiagartid` of the selected row. New aggregate DQ reasons
  `grandfathered_group_already_loaded_cd_d13` / `superseded_by_cd_d13_group_selection` appear in
  the unified `CONDITION DQ` lines, which now also report resolver cache hits.
* **Measured effect on the real case (read-only):** the ten former load-ready rows collapse to
  **two insert candidates** (keys 15135 C54.8->198082, 62511 I89.8->435835); group 13342 is
  grandfathered (the loaded 15132 stays the single target row), 0 conflicting groups. Each of
  the two still needs its own named single-record authorization; bulk stays NOT authorized.
* **Single-load behaviour under CD-D13:** a key whose row is superseded or whose group is
  grandfathered aborts with an explicit CD-D13 note (0 load_ready rows) - the guard "exactly one
  load_ready row per key" itself is unchanged.
* **Tests:** 20 dedup tests (`tests/test_condition_deduplication.py`: signed-state guards,
  reference selector, production selection, validator routing) plus 5 runner paths in
  `tests/test_condition_single_load.py`; the loader tests strip the block
  (`synthetic_approved_config(dedup=False)`) so loader and dedup stay separately proven.
   **706 passed / 11 skipped**, `unittest discover` OK. No writes, no commits.

## CONDITION single-load performance fixed - reflection cache, planner hint, stage timings (2026-12-23)

The single-load dry-run was reported at >10 min; measured under instrumentation the same run
took 148 s of which ~99 s was SQL. Three measured root causes, all fixed without touching any
approval gate, mapping file, or the read-only contract:

* **Re-reflection per repository call (~97 s of the 99 s SQL):** `VocabularyRepository._table`
  reflected through `pg_catalog` on EVERY call (704 `pg_constraint` + 352 `pg_index`/`pg_class`/
  `pg_opclass` statements per run). Table shapes are static within one run, so the repository
  now keeps a thread-safe (`RLock`) per-instance `Table` cache. Result: 148.1 s -> 44.9 s,
  SQL calls 3,678 -> 618, SQL time 99 s -> 17.6 s.
* **Cursor plan bias (~11 s per diagnosis-chain query):** `fetch_dataframe` streams through a
  server-side cursor, and PostgreSQL then plans for fast startup (`cursor_tuple_fraction`
  0.1) - which is wrong for bounded results that are always fully materialized: the same
  literal query cost 12.6 s under the cursor plan and 1.2 s under the full-result plan (proved
  by A/B in one connection). `read_only_connection` now issues
  `SET LOCAL cursor_tuple_fraction = 1.0` - a connection-local planner hint; the
  `SET TRANSACTION READ ONLY` guarantee is unchanged and still asserted exactly. The two mock
  guard tests were rewritten to assert the exact two-statement sequence, and a new test asserts
  non-postgres connections receive neither pragma.
* **Stage timings are now logged aggregate-only:** the single-load runner emits one line
  `CONDITION single load timings (s): config=…, gate=…, extraction=…, catalog_years=…,
  resolver_build=…, title_states=…, transform=…, cd_d13=…, validate=…, load=…`.

Final measured dry-run (key 15135, read-only): **33.9 s** total (gate 2.8, extraction 8.3,
transform 14.0, load 7.7, rest < 1.2) with bit-identical pipeline results before/after
(67 candidates / 2 load_ready / 18 pending / 47 excluded, concepts_applied=2). The remaining
extraction cost is two unavoidable full scans: `orbis.fall` has no index on `persnr`
(5,270,740 rows) and `orbis.fall_diag_arten` has none on `fall_diagnosenid` (32,967,970 rows);
DDL is out of scope for this repo - a `fall(persnr)` and `fall_diag_arten(fall_diagnosenid)`
index is the recommendation to the datalake owner. Investigation used EXPLAIN WITHOUT ANALYZE
and `pg_indexes` only. Tests: **707 passed / 11 skipped** (one new sqlite guard),
`unittest discover` OK. No writes, no signed file touched.

## Single-patient OMOP dry-run for all five tables implemented (2026-12-23)

Decision Option B of 2026-12-23: one ORBIS patient id is now enough to prepare every dependent
record for PERSON, VISIT_OCCURRENCE, VISIT_DETAIL, CARE_SITE (reference validation only) and
CONDITION_OCCURRENCE in one run - `run_single_patient_omop_load.py --person-id <persnr>`.

* **Reuse, no second engine:** the runner contains no extraction/mapping/transformation logic
  of its own; it delegates to the shared PERSON pipeline, the registry-approved VISIT
  pipeline, the signed VISIT_DETAIL pipeline, the CS-D9 care-site resolution and the full
  approved CONDITION path with the mandatory title gate and the signed CD-D13 deduplication
  (grandfathering reads the patient's already-installed target ids).
* **Read-only by construction:** the parser offers exactly `--person-id`/`--batch-size`/
  `--care-site-rule` - no `--execute`, no authorization flag; no loader import, no INSERT
  anywhere (guard tests). Stage refusals (e.g. a revoked CONDITION gate) fail only their stage.
* **Strict parent-first buckets:** every candidate lands in exactly one of
  `already_in_target / load_ready / pending / excluded / invalid`. An existing parent is
  reused; a missing parent is `pending` and is never treated as stored - so a valid-but-not-
  yet-loaded person makes its visits pending, and details stay pending until their parent
  visit really exists in the target.
* **Measured dry-run (real schemas, read-only, 2026-12-23, one patient):** 5 cases / 3
  completed visits (1 already_in_target, 2 load_ready) / 13 attendances in the signed scope
  (1 already_in_target, 5 load_ready, 7 pending on missing parents) / 67 classifications
  (2 load_ready = the two CD-D13 pair rows, 18 pending, 47 excluded incl. grandfathered and
  superseded groups) / 5 care-site units, all verified in target; dedup
  selected=24 superseded=26 grandfathered=4 conflicting=0; target rows unchanged
  (visit_occurrence 1, visit_detail 1, condition_occurrence 1); writes=0, exit 0, 62 s.
* **Future write mode:** planned only - `docs/single_patient_omop_load_write_plan.md`
  (one transaction per patient, rollback on any conflict, idempotence through
  already_in_target/CD-D13 grandfathering, resume by re-derivation, per-patient named
  authorization; bulk stays excluded). Nothing in the runner performs writes.
* **Tests:** 9 synthetic SQLite end-to-end tests in `tests/test_single_patient_omop_load.py`
  (five-table classification, missing-parent semantics, id reuse, gate refusal, care-site
  reference-only, write-path guards). Suite: **716 passed / 11 skipped**, unittest discover OK.

## Single-patient OMOP write mode implemented - one transaction per patient (2026-12-28)

* **What was built:** the write plan `docs/single_patient_omop_load_write_plan.md` is now
  implemented in `run_single_patient_omop_load.py`. One authorized `--person-id` writes every
  `load_ready` row parent-first (PERSON -> VISIT_OCCURRENCE -> VISIT_DETAIL ->
  CONDITION_OCCURRENCE) in EXACTLY one transaction; CARE_SITE stays reference-only. Existing
  guarded loaders, transformers and mappings are reused; no second mapping engine, no bulk,
  no UPDATE/DELETE/MERGE, and the single-record runners are unchanged.
* **Loader transaction adapters:** `load_visit_occurrence`, `load_visit_detail`,
  `load_condition_occurrence`, `load_person_batches` (and `load_person`) accept an optional
  `connection`. With it, every guard and insert runs on the caller's connection and the caller
  owns commit/rollback; without it the behaviour is byte-identical to before. Verified by
  `tests/test_load_connection_adapter.py` (7 tests: external insert vanishes on outer rollback,
  existing-id conflict is counted not overwritten, parent guard still fires externally, dry-run
  never writes on an external connection).
* **Write-path guards:** `--execute` and `--authorize-single-patient-omop-load` are mandatory
  as a pair and are checked before any database contact (a lone flag raises before an engine
  exists). In the transaction the patient lock `pg_advisory_xact_lock(202612230, person_id)`
  is taken first - it serializes parallel runs on the same patient chain (no-op on non-
  PostgreSQL; tests inject a fake lock). Target ids are then re-read FRESH inside the
  transaction; own-id already present means skip (idempotent resume), a loader conflict or a
  missing parent raises and rolls the whole patient back. The work set only ever contains rows
  the read phase classified `load_ready`, but PARENT EXISTENCE is re-judged on that fresh view
  after each parent stage: a person or visit this transaction inserted earlier promotes its own
  children inside the SAME run (own uncommitted inserts are visible on the shared connection in
  PostgreSQL and SQLite alike, and the loaders re-check parent existence there anyway - the
  runner-side filter is a pre-filter, the loader is the gate). Every other gate - approval,
  title gate, CD-D5, dates, CD-D13 - re-runs unchanged on every rebuild and keeps blocking.
  CD-D13 re-runs with the fresh target ids so grandfathering stays correct; condition work
  frames are projected onto the installed 16-column contract. Statuses: `committed / noop /
  refused / rolled_back`; logs stay aggregate and ID-free.
* **CD-D13 bucket honesty (2026-12-28):** a candidate row whose OWN primary key already sits in
  the target is bucketed `already_in_target` even when CD-D13 excluded its whole group as
  grandfathered - the loaded row of a grandfathered group is a row already in the target, not a
  missing candidate. This is reporting only: the grandfathering view keeps counting in the CD-D13
  DQ line (`grandfathered`), and the write path never re-inserts such a group; the dry-run
  previously reported `already_in_target=0` for exactly these groups, which read as if the
  loaded group had vanished.
* **Tests:** `tests/test_single_patient_omop_write.py` (12 tests, file-backed SQLite on
  purpose: in-memory `sqlite:///:memory:` silently rolls the outer transaction back when a
  nested connection closes, which would mask false positives) covers success, parent-first
  order via hook spy, whole-patient rollback, stale-view ID conflict rollback, idempotent
  rerun as `noop` with grandfathering, same-transaction parent promotion (a fresh patient's
  whole chain lands in ONE authorized run; the CD-D13 winner is stored once, the loser never),
  promotion that does not lift a concept gate (the ambiguous code stays pending after its parent
  is promoted), honest `already_in_target` counting of a grandfathered group, read-phase failure
  -> `refused` with zero writes, lock-first and blocked-lock rollback, the authorization pair,
  and dry-run-writes-nothing. Shared fixtures live in `tests/single_patient_harness.py`
  (deliberately not `test_*`-named). Guard tests in the dry-run file now assert the exact flag
  set including the write pair, forbid bulk flags and any INSERT/UPDATE/DELETE/MERGE/ON
  CONFLICT/CSV-loader reference in the runner, and require every `execute=True` to be bound to
  an external connection.
* **PostgreSQL proof suite (2026-12-28):** `tests/test_single_patient_omop_write_postgres.py` -
  4 opt-in tests (skip unless `SINGLE_PATIENT_WRITE_POSTGRES_INTEGRATION=1` AND
  `SINGLE_PATIENT_WRITE_TEST_DATABASE_URL`; random `sp_write_test_<id>` schema, `orbis`/`dev_omop`
  refused) proven green on a real PostgreSQL 17.4 in an isolated throwaway container, never against
  the datalake: (1) one transaction on an EMPTY target promotes parents - person, visit, visit_detail
  and the CD-D13 winner condition all commit in ONE run; (2) a forced failure at the last CONDITION
  stage rolls the WHOLE patient back, detail rows included, pre-existing rows untouched; (3) a real
  `pg_advisory_xact_lock` held by a second connection demonstrably blocks the writer until commit;
  (4) grandfathered groups bucket honestly and only approved, load-ready rows load (ambiguous code
  never). Fixing these tests surfaced a real hazard: `fetch_dataframe` leaves `stream_results` on
  the connection, so `_fetch_target_ids` now reads the fresh in-transaction view with plain
  `connection.execute` instead (a later INSERT on a streamed connection dies as
  `DECLARE CURSOR FOR INSERT` on PostgreSQL).
* **Expected first real import (measured read-only, aggregate-only):** the write path's own
  classification re-applied on a fresh in-transaction view predicts `person=0 visit_occurrence=2
  visit_detail=12 (5 + 7 promoted) condition_occurrence=4 (2 + 2 promoted) total=18` for the
  pending candidate patient - one of its three `parent_visit_absent_cd_d8` conditions keeps its
  parent absent and stays pending (its parent is not one of the two insertable visits), so the
  earlier estimate of 19 overcounts by one.
* **Post-load validator:** `validate_single_patient_omop.py` (logic in
  `validation/single_patient_omop_validation.py`) re-runs the SAME read phase, compares installed
  rows (IDs/relationships, dates, concepts, CARE_SITE references, CD-D13 groups, pending/excluded
  reasons) and separates missing / additional / deviating rows. Two validator-only rules: the
  blocked list ALSO comes from a dedup-free view (a validator-pending row in the target is a
  violation even when grandfathering now explains the group), and `extra_in_target` means unknown
  provenance only. Read-only by construction (guard-tested), exit 0/2/1.
* **Verification state:** suite **752 passed / 15 skipped** and `unittest discover` Ran 752 OK, plus
  the 4 PostgreSQL proofs green on 17.4 (28.12.2026). The first authorized single-patient import was
  subsequently COMMITTED (person 0, visit_occurrence 2, visit_detail 12, condition_occurrence 4 new
  rows) and validated read-only by `validate_single_patient_omop.py` - all 18 new rows clean
  (missing=0, extra=0, deviating=0, dedup clean, care-site references complete); the two remaining
  findings are value deviations in PRE-EXISTING rows (the historic person row and one legacy visit
  reference), honestly reported as `attention` rather than waved through.
