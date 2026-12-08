# ORBIS to OMOP CDM: PERSON

This Python 3.11+ project provides a first-step ORBIS-to-OMOP PERSON ETL
foundation. It connects to PostgreSQL, scans the configured ORBIS schema,
exports table/column metadata, and ranks likely patient tables. It does not
load patient data yet: the source-to-OMOP mapping and approved concept mappings
must be completed before running a production load.

## Setup

1. Create and activate a Python 3.11+ virtual environment.
2. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and set `DB_HOST`, `DB_USER`, and
   `DB_PASSWORD`. The default database is `datalake`; the default schemas are
   `orbis` and `dev_omop`.
4. Ensure the database user can read PostgreSQL metadata and tables in the
   source schema. Target loading additionally requires write access to an
   existing OMOP `person` table.

## First-version workflow

Run the metadata discovery and mapping preparation step:

```powershell
python run_person_etl.py
```

The script writes schema metadata to `metadata/orbis_metadata.csv`, logs
candidate patient tables, and writes operational logs to `logs/person_etl.log`.
Override the metadata output with `METADATA_EXPORT_PATH`. No patient records
are loaded by this command.

Review the discovered columns, then complete `mappings/person_mapping.csv`
with verified source columns and transformations. The `extract`, `transform`,
`validation`, and `load` modules provide PERSON-only helpers for building and
testing the subsequent mapping. The loader appends validated data only to an
existing `dev_omop.person` table; it does not create schemas or OMOP tables.

## Safety and scope

- Database credentials are read from environment variables; do not commit `.env`.
- Metadata queries are parameterized and source table reads use SQLAlchemy
  reflection.
- Validation checks required PERSON columns, non-null identifiers, and duplicate
  identifiers within each input batch.
- This project currently handles only PERSON discovery and ETL helpers. Other
  OMOP CDM tables are intentionally out of scope.
