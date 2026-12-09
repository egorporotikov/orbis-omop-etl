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