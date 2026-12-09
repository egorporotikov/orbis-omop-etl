# ORBIS OMOP ETL

ETL pipeline for mapping ORBIS data to OMOP CDM.

## PERSON CSV transformation

The CSV-only PERSON workflow reads `persnr`, `gebdat`, `geschlecht` and, when
present, `sex` with pandas. It writes OMOP PERSON columns for `dev_omop.person`
to a CSV; it does not connect to or modify PostgreSQL. `persnr` is retained as
both `person_id` and `person_source_value` so leading zeroes are preserved.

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

Run the unit tests with:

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