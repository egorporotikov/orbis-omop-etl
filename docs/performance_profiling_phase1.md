# PHASE 1 Profiling-Bericht: Einzel-Patient-Pipeline (Stand 28.12.2026)

**Status-Update nach Phase 2A/2B/2C (28.12.2026):** Maßnahmen 1 (READ-ONLY-Verbindung pro Patient
via `read_only_scope`), 2 (Reflection-Cache pro Lauf via `shared/table_reflection.py`),
3 (CS-D9-Auflösung einmal pro Trockenlauf), 4 (Approval-Vokabel-Verifizierung einmal pro
Benchmark-Lauf via `condition_concepts`-DI) und 5 (Quellen-CTE: vier fall-Scans der
Condition-Kette zu zwei MATERIALIZED-bündelten Statements, `fall_status` einmal statt pro
Fall) sind implementiert und auf der 10-Patienten-Kohorte gemessen: Ø 41,1 s -> 24,0 s,
p95 66,0 -> 36,5 s, Statements 6403 -> 1995, READ-ONLY-Transaktionen 654 -> 25, bei nach
jedem Schritt exakt identischen Bucket-Zählern (Quellen-Äquivalenz zusätzlich per
40/40 Frame-Vergleich auf dem echten Schema bewiesen). Maßnahme 6 (DBA-Index
`fall(persnr)`) bleibt außerhalb dieses Repos. Details: `docs/multi_patient_benchmark.md`.

Read-only gemessen mit einem Prozess-internen Messaufbau (SQLAlchemy-Events, Laufzeit-Wrapper,
cProfile) über 3 Patienten der deterministischen Benchmark-Kohorte. Produktionslogik wurde nicht
verändert; Optimierungen sind Vorschläge, keine Umsetzungen.

Baseline-Kontext: 50-Patienten-Benchmark 2049 s, Ø 40,7 s/Patient, p95 66,2 s.
Messlauf hier: 3 Patienten, Wall 130,7 s (34,6 / 30,2 / 65,9 s), Kohortenselektion 4,6 s,
Gate-Auflösung 9,7 s (einmalig). Zielgröße: **Ø < 10 s**.

## Kernbefund: Latenz, nicht Datenbanklast

cProfile Patient 1: 33,3 der 34,6 s liegen in `psycopg connection.wait` - die Pipeline ist
**netzwerklatenzgebunden**, CPU-Anteil nahe null. Die Datenbank führt nichts Langsames aus; der
Client häuft hunderte kleine Round-Trips auf.

## SQL-Zählung und Zeitfenster (3 Patienten)

| Beobachtung | Wert |
|---|---:|
| Statements gesamt | 2177 (~725 pro Patient) |
| Pooled-Checkout-Vorgänge | 202 (~67 pro Patient) |
| `SET TRANSACTION READ ONLY` | n=202, 13,4 s |
| `SET LOCAL cursor_tuple_fraction` | n=202, 6,8 s |
| pg_catalog-Reflexion (autoload) | ~1270 Statements, ~40 s |
| `dev_omop.concept` | n=101, 2,7 s |
| `dev_omop.concept_relationship` | n=44, 1,3 s |

Die Summe der reiner Statement-Ausführung unterschätzt die Datenübertragung: Server-Side-Cursor
holen Zeilen erst beim Pandas-Loop, diese Zeit erscheint in den Stage-Wrappern.

## Zeitschatten pro Patient (Wrapper, n=3)

| Funktion | s/Patient | Anmerkung |
|---|---:|---|
| `_condition_report` | 22,4 | größte Einzelposition |
| davon `_extract_person_frames` | 11,2 | drei persnr-Scans auf `fall`/`diagnosen`-Kette, unindiziert |
| davon Resolver/Analyzer-Klassen (n=60/28) | 8,9 | nur neue (Code,Fassung)-Paare; Cache wirkt bereits zwischen Patienten |
| davon `resolve_approved_condition_concepts` | ~1 | Concept-Pin wird pro Patient re-validiert |
| `_care_site_report` | 7,7 | enthält **doppelte** CS-D9-Auflösung (s.u.) |
| `resolve_visit_occurrence_care_site_units` n=6 | 7,6 | läuft pro Patient ZWEIMAL identisch (Visit-Stufe + Care-Site-Stufe) |
| `fetch_care_site_reference_ids` | 2,1 | |
| `_visit_occurrence_report` | 5,0 | |
| `_visit_detail_report` (Pipeline) | 4,7 | |
| `_person_report` | 2,0 | |
| `_fetch_patient_cases` | 1,5 | |
| CD-D13 + Validator + Visit-/Condition-Transform (reine Pandas-Teile) | ~0,1 | Pandas ist NICHT das Problem |

Dazu kommen reflexionsbedingte pg_catalog-Round-Trips (~13 s/Patient), die sich durch alle Stufen
ziehen, und ~60 READ-ONLY-Transaktionen pro Patient mit je 2 SET-Statements (~4,5 s/Patient).

## Wiederholte Abfragen (identische Formen, hoch frequent)

1. `SET TRANSACTION READ ONLY` + `SET LOCAL cursor_tuple_fraction` je 202× - pro Lese-Kontext eins,
   ~67 Kontexte pro Patient.
2. autoload-Reflexion (pg_attribute/pg_constraint/pg_index/pg_opclass/...): 154× pro Form über den
   Lauf - jede Stufe spiegelt Ziel-/Quelltabellen erneut, obwohl AGENTS.md pro
   `VocabularyRepository` Caching verlangt; die Loader-/Pipeline-Reflexion liegt außerhalb dieses
   Caches und wird pro Patient wiederholt.
3. CS-D9-Auflösung pro Patient 2× mit identischen Fällen (Visit-Stufe und Care-Site-Stufe rufen
   `resolve_visit_occurrence_care_site_units` unabhängig).
4. `concept`-SELECTs n=101 - zulässig (Concept-Lookup wird geteilt), aber die
   Approval-Vocab-Pinprüfung `resolve_approved_condition_concepts` läuft pro Patient komplett neu.

EXPLAIN: die Slow-Shape-Liste besteht aus Setup-/Katalogabfragen; die Patienten-Scans selbst
kosten 1-2 s (`fall.persnr` unindiziert, DBA-Empfehlung besteht weiter, Out-of-Scope für dieses
Repo).

## Priorisierte Optimierungsvorschläge (Phase 2 - noch nichts umgesetzt)

| # | Maßnahme | Erwartung | Risiko |
|---|---|---:|---|
| 1 | **Ein Read-Only-Verbindung+Transaktion pro Patient** statt ~67 Kurz-Kontexten (alle Lesezugriffe des Dry-runs hängen an einer Verbindung; `SET`-Paare einmal statt 67×) | **-15 bis -20 s** | gering; Lese-Nur-Garantie bleibt, Transaktionsgrenzen der Loader bleiben unberührt (Schreibpfad ändert nichts) |
| 2 | **Reflexions-Cache pro Lauf** (MetaData/Table-Objekte einmal spiegeln; Muster existiert für `VocabularyRepository`) | **-10 bis -13 s** | gering; rein technischer Cache |
| 3 | **CS-D9-Auflösung memoisieren** (Ergebnis der Visit-Stufe an die Care-Site-Stufe übergeben) | **-3 bis -4 s** | null; identische Daten, identische Regel CS-D9 |
| 4 | **Approval-Gate-Verifizierung pro Lauf cachen** (Condition-Concepts/Vocab-Pin einmal pro Lauf prüfen, nicht pro Patient; Within-Run nur, nie über Processgrenzen) | **-1 bis -2 s** | gering; Prüfung bleibt pro Lauf aktiv |
| 5 | **`_extract_person_frames` zu einem CTE/Join zusammenziehen** (ein Scan statt drei Scans auf derselben Patientenmenge) | **-4 bis -6 s** | mittel; Ergebnisäquivalenz per Bucket-Zähler zu belegen |
| 6 | DBA-Index `fall(persnr)` (empfohlen seit Dezember, unverändert Out-of-Scope) | Rest-Scans <1 s | außer Repo |

Projektion: Maßnahmen 1-4 allein bringen Ø 40,7 s → **9-12 s**; mit 5 → **6-8 s** (p95 < 10 s
realistisch). Kein Gate wird angefasst: Approval-Gates, Vokabel-Pins, CD-D13, CD-D8, CS-D9,
Titel-Gate, Datums-Wache, Parent-First, Idempotenz, Transaktionsgrenzen und Rollback bleiben in
Kraft und werden in Phase 4 über identische Bucket-Zähler der gleichen Kohorte verifiziert.

## Guard-Selbstauskunft Phase 1

Messaufbau ausschließlich SELECTs + prozesseigene Monkeypatches; keine Schreibvorgänge, keine
Mapping-Datei-/Dossier-Änderungen, keine Commits; Report aggregiert, keine Patienten-Kennungen.
