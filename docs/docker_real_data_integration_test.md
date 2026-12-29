# Docker-Integrationstest mit echten ORBIS-Daten (50 Patienten)

Stand: 29.12.2026 — Ergebnis: **bestanden** (Validatoren 50/50 `aligned`, Bedingungsideal
der In-Memory-Simulation exakt erreicht, Rollback und Idempotenz nachgewiesen).

Dieses Dokument ist der Report des vom Owner beauftragten Integrationstests: die **unveränderten**
Produktions-Pipelines (`run_single_patient_omop_load.py` und die dahinterliegenden Loader) wurden
gegen eine **isolierte** PostgreSQL-17-Datenbank mit einer **Kopie echter ORBIS-Daten** ausgeführt.
Es wurde nichts am Code, an Mapping-Genehmigungen oder am Signatur-Register geändert.

## 1. Testumfeld und Isolation

- Container `omop-etl-test-pg` (postgres:17.4-alpine), Port **nur** `127.0.0.1:55433`,
  Datenbank `omop_etl_test`, Benutzer `etl_test`. Kein Volume: alle Daten sterben mit dem Container
  (Aufbewahrung = Container-Lebenszeit, wie freigegeben).
- Passwort ausschließlich lokal (`%TEMP%\opencode\omop_etl_test_pw.txt`), nie in git/Logs/Doku.
- Umleitung der Runner auf den Container ausschließlich über Prozess-Env
  (`DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME`); `load_dotenv` überschreibt gesetzte Env-Variablen
  nicht, daher blieb `.env` (Datalake) unbearbeitet und schreibgeschützt. Jeder Schreibprozess sah
  **nur** die Container-Komponenten; Datalake-Zugriffe erfolgten strikt über
  `read_only_connection`/Reflection. Kein Schreibzugriff auf `orbis` oder `dev_omop` des Datalakes.
- Die Testschemata heißen innerhalb des isolierten Servers `orbis`/`dev_omop` (Server-Ebene
  Isolation; die Opt-in-PG-Testregel „keine Schema-Namen orbis/dev_omop“ gilt für jene Testmodule,
  nicht für diesen separaten Server).

## 2. Aufbau der Test-DB (Phase 1, rein read-only gemessen, dann DDL)

- `dev_omop`: 13 Tabellen nach der real gemessenen installierten DDL (11 CDM-Tabellen + Stubs
  `location`/`provider`), **67 Constraints** (inkl. PK + 8 FKs an `condition_occurrence`), 25 Indizes.
  Constraints bewusst erst nach dem Datentransport (`finalize`), da `vocabulary`↔`concept`
  zirkulär referenzieren.
- Vokabular-Subset statt Vollkopie (Vollbestand 6,56 M Concepts / 39,9 M Edges wäre der Datalake
  Last wegen): `vocabulary` 62, `domain` 50, `concept_class` 433, `relationship` 724,
  **concept 27.338** (ICD10GM 17.490 + 8.357 eindeutige Maps-Ziele + Visit/Type Concept/
  Condition Type + Meta-/Spezial-Ids), **concept_relationship 38.148** (Maps-to/Kanten der ICD-Codes,
  0 verwaiste Referenzen).
- Gemessene Pins identisch zu den signierten Strings: `Visit 20211216`, `Type Concept 20260202`,
  `ICD10GM 2026`, `Condition Type` ohne Version (NULL).
- Alle drei Approval-Gates resolven gegen die Test-DB: Visit-Regeln (11→9201, 1→9202, Typ 32817,
  Präzedenz 11>1, `vocabulary_verified=True`), VISIT_DETAIL-Paar 9201/32817, Condition-Gate
  (Type Concept 32020, Pin gemessen). Die Resolver/Registry-Engine bleibt Berichtspfad; geschriebene
  Konzepte kamen aus den Approval-Gates der Pipeline.
- `dev_omop.care_site`: 9.840 Identitätszeilen (reference-only; es existiert weiterhin kein
  CARE_SITE-Loader). ORBIS-Referenztabellen vollständig kopiert: `diagnosetyp` 30, `diagnoseart` 13,
  `diagnosen` 416.421 (Titel-Gate-Quelle), `orgaebene` 9.849.

## 3. Kohorte und Datenkopie (Phase 2, Owner-Freigabe 29.12.2026)

- Kohorte = deterministische Benchmark-Kohorte (`select_benchmark_patients`, limit 50), einmalig
  read-only abgeleitet; Id-Liste ausschließlich als `test_meta.test_cohort` in der Test-DB.
- Kopierter Patientenumfang (kohorten-gefiltert, ein COPY-Durchlauf, read-only vom Datalake):

| Tabelle | Zeilen |
| --- | --- |
| orbis.patient | 50 |
| orbis.natperson | 50 |
| orbis.fall | 537 |
| orbis.fall_status | 548 |
| orbis.fall_aufenthalt | 2.015 |
| orbis.fall_diagnosen | 2.570 |
| orbis.fall_diag_arten | 5.671 |

- Patientendaten vor dieser Kopie: keine (Referenz-/Vokabular-/Identitätstabellen sind keine
  Patientendaten). Keine Patientenkennungen in Logs, Dateien oder git.

## 4. ETL-Durchlauf (Phase 3) — reale Schreibpfade gegen die Test-DB

- Ausführung patientenweise mit dem Fünf-Tabellen-Pfad
  `run_single_patient_omop_load.py --execute --authorize-single-patient-omop-load`
  (ein_patient_eine_Transaktion, Advisory-Lock, Target-Ids fresh in-Transaction,
  Parent-existence-Promotion nach jedem Eltern-Stage).
- Dokumentierte Owner-Autorisierung für den Test deckt die 50 Kohorten-Patienten ab
  (Freigabe-Text dieses Auftrags); Einzel-Entscheidungen für `dev_omop` bleiben davon unberührt.
- Ergebnis: **49 `committed` + 1 `noop`** (ein Patient war als Erster vor dem Loop geladen).
  Erwartungswerte der Dossiers erreicht:

| Tabelle | geladen (Phase 3) | Erwartung (Simulation/Dry-run) |
| --- | --- | --- |
| person | 50 | 50 |
| visit_occurrence | 191 | 191 |
| visit_detail | 798 | 798 (791 Loop + 7 Vorablauf) |
| condition_occurrence | **1.067** | **1.067** (In-Memory-Promotion-Simulation, exakt bestätigt) |

- Parent-first-Promotion wirksam: Read-Phase sah Visits/Details/Conditions noch `pending`
  (Eltern fehlen), dieselbe Transaktion lud sie nach Eltern-Insert; CD-D13 `superseded`-Zeilen
  blieben korrekt außerhalb des Targets; ausstehende pendente (CD-D5, Titel-Gate, Eltern außerhalb
  des Completed-Case-Scopes) wurden nicht erzwungen.

## 5. Validierung (Phase 4)

- Zielzustand nach allem: `person` 50, `visit_occurrence` 191, `visit_detail` 798,
  `condition_occurrence` 1.067, `care_site` 9.840 (unverändert referenziert).
- FK-Integrität (bei gesetzten FKs ohnehin erzwungen, zusätzlich gezählt): 0 verwaiste Zeilen in alle
  Richtungen (condition→visit/person, visit→person, visit_detail→visit).
- Konzept-Hygiene: alle 191 Besuche 9201/32817, alle 798 Details 9201/32817, alle 1.067 Conditions
  Type Concept 32020; **0** Zeilen mit Concept 0/PENDING_REVIEW im Target (Pending bleibt draußen).
- `validate_single_patient_omop.py`: **50/50 Patienten `result=aligned` (exit 0)**, findings=0.
- **Idempotenz:** zweiter Voll-Loop über 50 Patienten → 50× `status=noop`, 0 Inserts, kein Update/Delete.
- **Rollback:** bei einem Testpatienten wurde ein Person-Insert per Test-Trigger
  (`test_meta.raise_stop`, danach entfernt) hart abgebrochen → Runner meldete `status=rolled_back`
  mit **0 Restzeilen** in allen vier Tabellen; nach Trigger-Drop lud derselbe Patient wieder
  vollständig (`committed`, 1/4/17/21) — Zielzustand danach wieder exakt 50/191/798/1.067.

## 6. Auffälligkeiten / Grenzen (dokumentiert, nichts „repariert“)

- PERSON liest Quelle `orbis.patient` + `orbis.natperson` (Namensfalle; die Erstversion der Test-DB
  ließ `patient` aus — im Test ergänzt). Kein Pipeline-Bug.
- Die installierte `care_site` hat aktuell 9.840 statt der 18.12. gemessenen 9.838 Zeilen
  (Live-Identitätskarte von `orgaebene`); für den Test aus derselben Quelle wie der Rest kopiert.
  Nur Aggregate gemeldet, keine Zeilenwerte.
- Vokabular ist ein **gezielter Subset**, nicht der Vollbestand: volle Vokabular-Validatoren über
  6,56 M Concepts wurden bewusst nicht gegen die Test-DB gefahren; stattdessen Pins + Gates +
  FK-Konsistenz (Abschnitt 2/5) gemessen.
- Der Rollback-Beweis nutzte einen temporären plpgsql-Trigger **nur in der Test-DB**; die
  Produktions-Loader blieben unverändert (guardiert, ohne Trigger-Annahme).
- CD-D13-Audit- und Pending-Granularität liegt in den Aggregat-DQ-Zeilen der Läufe (nicht Teil
  dieses Reports); die 50-Patienten-Dossier-Zahlen (2.020 pending / 3.651 excluded …) beschreiben
  den Read-Phase-Zustand gegen das reale `dev_omop` — hier geladen wurde nur, was die Gates
  unverändert freigaben.

## 7. Ergebnis

Der unveränderte Fünf-Tabellen-Schreibpfad verhält sich auf echten ORBIS-Daten in isolierter
PostgreSQL-17-Umgebung exakt wie in den Dry-run-/Benchmark-/Simulationsdossiers vorhergesagt:
Parent-first-Promotion inklusive, 1.067 förderbare Diagnosezeilen exakt wie simuliert geladen,
kein einziges nicht freigegebenes Konzept geschrieben, FK-intakt, idempotent und
transaktional rollback-sicher. Keine Änderung an Mappings, Signaturen oder Pipeline-Code war nötig.
