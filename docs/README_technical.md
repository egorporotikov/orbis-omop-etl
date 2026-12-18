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
by normalized `fallid`: status 11 takes precedence and maps to visit concept
9201; otherwise status 1 maps to 9202. Other status combinations, including a
completed case with no matching status rows, are excluded as pending
classification. Status rows with no matching fall are reported as unmatched.
Repeated `fallid` values in the fall export are rejected as invalid, while
repeated status rows do not create additional visits.

Centralized VISIT mapping candidates are recorded in
[`mappings/visit_occurrence_mapping.json`](../mappings/visit_occurrence_mapping.json).
They preserve the existing 1 to 9202 and 11 to 9201 classification, including
inpatient precedence when both statuses are present, but both mappings remain
`pending` and do not drive transformation. The configured source is
`ORBIS.fall_status.fallstatus`; the PostgreSQL extractor aliases that source
column as `fallstatusid` internally. Catalog 85656 binding was confirmed by the
project user on 2026-12-18 and is recorded in `catalog_binding` as `verified`
with `input_code_field` and `mapping_code_field` both set to `lid`, so the shared
resolver now performs the catalog lookup instead of returning
`PENDING_REVIEW` before touching `v_catalog_lang`. That confirmation covers the
field-to-catalog relationship and the key fields only; the source mappings still
stay `pending` and do not drive transformation.

`shared.visit_occurrence_mapping.validate_visit_target_concepts` reuses the
shared `ConceptLookup` to check concepts 9201 (Inpatient Visit), 9202
(Outpatient Visit), and 32817 (EHR) for existence, name, vocabulary, domain,
standard status, invalid reason, validity dates, and installed vocabulary
version. The configuration records versions as `UNVERIFIED`; the installed versions
were measured on 2026-12-18 (`Visit 20211216`, `Type Concept 20260202`, see the
VISIT_DETAIL mapping shadow section) but were deliberately not pinned, because pinning
is a reviewer act and is listed as an open condition. A failed or unverified check must
remain unresolved. Mapping approval requires source-owner confirmation of the
catalog binding (recorded on 2026-12-18), vocabulary-version verification, and
clinical approval; the two remaining conditions are unmet, so no mapping is
represented as clinically approved and no reviewer identity is recorded.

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
`--authorize-single-visit-load` and `--visit-id`; its live measurements are
reported in "Catalog binding consolidation, 2026-12-18".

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
include included, excluded, invalid, and pending visits; missing start/end
dates; unsupported `falltyp` values; and missing classification statuses.
Only aggregate counts and issue categories are logged—never source identifiers,
dates, or row-level records. Missing end dates are counted for diagnostics but
remain allowed by the existing validator. The CSV quality report retains its
existing summary-plus-detail structure.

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
pin it. The approval adapter therefore reports `activatable: false` with the blockers
`catalog_binding_not_verified`, `local_mapping_missing`, `mapping_not_approved`,
`reviewer_identity_missing`, `vocabulary_version_unverified`, and it raises rather than
returning a partial approval.

Status: implemented and verified with `tests/test_visit_detail_mapping.py` (39 tests,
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

The organization reference in VISIT_DETAIL is opt-in through
`run_visit_detail_postgres_etl.py --care-site-rule`, defaulting to `none` so existing behaviour is
unchanged. Accepted values are `station`, `department`, and `station_then_department`; an unknown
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

`tests/test_catalog_binding_consolidation.py` (11 offline tests, no database) pins the table above:
the gender approvals and their reviewer metadata, the absence of a PERSON `catalog_binding` block,
the confirmed `lid`/`lid` visit binding with pending clinical mappings, the `dbuid`/`dbuid`
movementtype binding, the pending staytypeid classification, the exact four adapter blockers,
catalog ids against the supported set and the concept-role expectation, exact source-field names,
`reviewed_by` values restricted to `"user-provided"`, and `UNVERIFIED` in every pipeline.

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
