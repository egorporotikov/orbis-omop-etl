# ORBIS OMOP ETL

ETL pipeline for mapping ORBIS data to OMOP CDM.

## PERSON CSV transformation

The CSV-only PERSON workflow reads `persnr`, `gebdat`, `geschlecht` and, when
present, `sex`, plus optional `storno_datum` with pandas. It writes all 18
OMOP PERSON columns for `dev_omop.person` to a CSV; it does not connect to or
modify PostgreSQL. `storno_datum` is used only for cancellation handling and
is never included in the PERSON output. `persnr` is retained as both
`person_id` and `person_source_value` so leading zeroes are preserved.

Run it from the repository root:

```powershell
python run_person_csv_etl.py `
  --input-csv data\patients.csv `
  --output-csv output\person.csv `
  --quality-report-csv output\person_quality_report.csv
```

Default gender mappings are `M` to 8507, `W` to 8532, and `U`, `D`, `X`,
missing, and unmapped values to 0. `gender_source_value` retains
`geschlecht`, falling back to `sex` only when `geschlecht` is missing. To add
or override mappings, pass a JSON object such as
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
`summary`) containing source, cancelled, excluded, invalid, and written-row
counts; detailed records use `dq_report_section` `record`. No values are
invented for PERSON attributes absent from the source: the output retains the
18-column OMOP shape, using nulls for unavailable values and concept ID 0 for
unknown source concepts. Existing gender mappings are unchanged.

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

Identifiers are normalized as signed 32-bit OMOP integers, so leading zeroes
are treated as padding; the raw `fallid` text is retained in
`visit_source_value`. Dates and timestamps use the PERSON pipeline's day-first
parsing convention. A missing end timestamp is left null; invalid dates,
missing start timestamps, and end timestamps before start are reported as
invalid. Unavailable concept IDs use 0; unavailable optional references and
source values are null.

## Non-invasive ORBIS falltyp decision layer

The configurable rules in [config/falltyp_rules.yaml](./config/falltyp_rules.yaml)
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

## Direct PostgreSQL extraction

The PostgreSQL PERSON and VISIT_OCCURRENCE runners are independent and reuse
the shared `.env` settings and `postgresql+psycopg` engine. Both run their
source transaction in read-only mode, fetch results in batches, and default
to a 50-row source limit (`--batch-size` defaults to 1000). They keep extracted,
transformed, and quality-report data in memory; the command-line runners log
aggregate counts only and do not write patient rows or row-level reports to
local files. PostgreSQL errors are logged by exception type only, not with
query parameters or row values.

Run either pipeline from the repository root:

```powershell
python run_person_postgres_etl.py --batch-size 500 --row-limit 50
python run_visit_occurrence_postgres_etl.py --batch-size 500 --row-limit 50
```

The VISIT_OCCURRENCE PostgreSQL runner defaults to completed-case selection:
`--selection-mode completed` applies `falltyp = 2` before ordering and applying
the row limit. Use `--selection-mode all` to retain the previous unfiltered
source selection; the existing validator will continue to classify non-2
values as excluded. Both modes keep the same read-only extraction and
aggregate-only diagnostics.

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

The Python functions `run_person_postgres_etl` and
`run_visit_occurrence_postgres_etl` return transformed rows and quality
records as DataFrames for in-memory use. The CLI intentionally does not save
those DataFrames. Existing CSV commands and their output behavior are
unchanged.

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
  --report-csv data\output\person_load_validation_report.csv
```

Only add `--execute` when ready to insert:

```powershell
python run_person_load.py --execute
```

The loader validates required PERSON columns and integer, unique `person_id`
values; it reports invalid input rows and IDs already present in the target,
and does not insert those rows. New rows are inserted in one transaction using
SQLAlchemy parameter binding. A failed insert rolls the entire transaction
back. The loader never creates, drops, or truncates tables. Unit tests use only
synthetic records and an isolated in-memory SQLite fixture.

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
only in memory. The prototype has no VISIT_DETAIL loader and does not write
source records, target rows, files, or row-level reports; its runner logs
aggregate quality counts only. Development validation uses synthetic
DataFrames and an in-memory SQLite fixture. Run the synthetic tests with:

```powershell
python -m unittest tests.test_visit_detail_pipeline -v
```

The read-only PostgreSQL smoke-test command is:

```powershell
python run_visit_detail_postgres_etl.py --batch-size 500 --row-limit 50
```

It uses the configured `.env` connection, reconstructs parents in memory, and
logs aggregate quality metrics only; it performs no VISIT_DETAIL load or
patient-level export.