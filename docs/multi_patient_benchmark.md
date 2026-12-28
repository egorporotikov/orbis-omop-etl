# Multi-Patient-Benchmark 2026-12-28 (read-only)

Runner: `run_multi_patient_omop_benchmark.py`. Die Single-Patient-Pipeline bleibt
unverändert; der Benchmark ruft pro Patient ausschließlich
`run_single_patient_omop_dry_run` (gleiche Approval-Gates, gleiches Titel-Gate,
gleiche CD-D13) über einen separaten Import auf. Kein Schreibpfad, kein
`--execute`, keine Bulk-Option, keine Autorisierung; alle Zugriffe über
`read_only_connection`. Guard-Tests: `tests/test_multi_patient_omop_benchmark.py`.

## Kohortenselektion (deterministisch, berechtigt)

`SELECT persnr FROM orbis.fall JOIN dev_omop.person ON person_id = persnr
WHERE falltyp = 2 AND entldat IS NOT NULL GROUP BY persnr ORDER BY persnr LIMIT :limit`

Nur Patienten, deren PERSON-Zeile bereits in der freigegebenen OMOP-Zielpopulation
liegt UND die einen abgeschlossenen ORBIS-Fall tragen. `ORDER BY id LIMIT n` macht
die Kohorte reproduzierbar; `--limit` ist hart bei `MAX_BENCHMARK_PATIENTS = 1000`
gekapped. Selektion auf dem echten Stand: 1,5–7,7 s.

## Leistungsbild: eine Shared-Service-Auflösung pro Lauf

Registry-Freigaben (Visit-Regeln, Detail-Paar, Condition-Config/Konzepte/Resolver)
und das Katalog-Jahres-Wörterbuch werden einmal aufgelöst und über die vorhandenen
DI-Parameter injiziert - Verhalten identisch, aber die Vocabulary-Reads (0,6–1,3 s
pro Code) laufen nicht pro Patient neu. Ergebnis: **Ø ca. 41 s pro Patient**.

## Messergebnisse gegen das echte Schema (aggregiert, keine Kennungen)

| Lauf | Patienten | Erfolg | Fehler | Gesamt | Ø | p50 | p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| limit 2 | 2 | 2 | 0 | 102 s | 42,6 s | 30,2 s | 55,0 s | 55,0 s |
| limit 10 | 10 | 10 | 0 | 419 s | 40,8 s | 33,4 s | 65,1 s | 65,1 s |
| limit 50 | 50 | 50 | 0 | 2049 s | 40,7 s | 36,1 s | 66,2 s | 76,1 s |

Hochrechnung aus dem gemessenen Mittelwert (der Loader-/Gate-Pfad skaliert linear
pro Patient): limit 100 ≈ 1,1 h, limit 500 ≈ 5,7 h, limit 1000 ≈ 11,3 h. Eine
1000er-Wirklichkeit braucht damit einen geplanten Long-Run, keinen Ad-hoc-Lauf.

## DQ-Kennzahlen limit 50 (Zerlegung der Einteilung)

| Tabelle | already_in_target | load_ready | pending | excluded | invalid |
|---|---:|---:|---:|---:|---:|
| person | 50 | 0 | 0 | 0 | 0 |
| visit_occurrence | 0 | 191 | 11 | 0 | 0 |
| visit_detail | 0 | 0 | 798 | 0 | 0 |
| condition_occurrence | 0 | 0 | 2020 | 3651 | 0 |

CD-D13 über 50 Patienten: selected=2385, superseded=2779, conflicting=0,
grandfathered=0 (die Kohorte ist ungeladen, daher kein Grandfathering). CARE_SITE
(CS-D9, Fallbasis): 537 Fälle aufgelöst, 247 `first_valid_station`, 1
`no_attendance_rows`; keine Negative-Station-Anomalie in dieser Kohorte.

Lesart der Verteilung: alle 50 Personen sind bereits im Ziel (Selektionsbedingung);
ihre Besuche sind fast alle `load_ready`, aber noch nicht geladen - deshalb sind
VISIT_DETAIL und CONDITION_OCCURRENCE parentenbedingt vollständig `pending`
(CD-D8-Verhalten der Kette: ohne geladene Elternbesuche kein Kind, kein Detail).
Das Excluded-Feld der Conditions wird dominiert von CD-D13-`superseded` (2779) plus
Regel-/Titel-Gate-Ablehnungen; 0 `invalid` in der ganzen Kohorte, 0 conflicting
Dedup-Gruppen, 0 gestorbene Stages. Die 11 pending Besuche sind unklassifizierte
Fallstatuswerte außerhalb der freigegebenen Codes - kein Fehler, sondern
Registry-Treue.

## Einordnung

- Skalierung ist linear und vorhersagbar (~40 s/Patient, p95 unter 70 s).
- Kein Hinweis auf Pfadinstabilität: 62/62 erfolgreiche Dry-runs über 2/10/50,
  `failed_stages` durchgehend leer.
- Die Benchmark-Kohorte ist per Konstruktion "berechtigt" (Ziel-Person vorhanden)
  und reproduzierbar (Sortierung + Limit); andere Kohorten (z. B. Patienten ohne
  Ziel-Person) sind mit dieser Selektion bewusst nicht abgebildet.
- Für einen 100+-Lauf: `python run_multi_patient_omop_benchmark.py --limit 100`
  (Exit 0 = Kohorte abgearbeitet; einzelne fehlgeschlagene Dry-runs werden
  aggregiert gemeldet, nicht als Runner-Fehler).

## Stand nach Phase 2A/2B/2C (28.12.2026): Scope, Reflection-Cache, CS-D9-, Gate- und CTE-Reuse

Seit Phase 2A läuft jeder Patienten-Dry-run in einem `read_only_scope` (eine geteilte
READ-ONLY-Transaktion pro Patient) und alle Tabellen-Reflections treffen einen Cache pro
Engine (`shared/table_reflection.py`). Phase 2B ergänzte: CS-D9-Auflösung einmal pro
Trockenlauf (Care-Site-Stufe wiederverwendet das Ergebnis der Visit-Stufe) und die
Approval-Vokabel-Verifizierung (`condition_concepts`) einmal pro Lauf über denselben
DI-Mechanismus wie die übrigen Gate-Eingänge. Phase 2C bündelte die vier
Quellabfragen der Condition-Kette zu zwei CTE-Statements
(`extract_condition_cases_with_windows`, `extract_condition_diagnosis_classifications`;
ein MATERIALIZED-Scan statt vier `fall`-Scans, `fall_status`-Nachweis einmal statt pro
Fall; Äquivalenz 40/40 Frame-Vergleiche auf dem echten Schema). Die Pipeline selbst ist
unverändert.

Messung auf derselben 10-Patienten-Kohorte, jeder Schritt einzeln gemessen:

| Kennzahl | Start (vor 2A) | + 2A | + CS-D9 | + Gate-Reuse | + CTE (2C) |
|---|---:|---:|---:|---:|---:|
| Wall gesamt | 421,5 s | 306,3 s | 289,9 s | 287,5 s | **251,3 s** |
| Ø pro Patient | 41,1 s | 29,5 s | 27,9 s | 27,7 s | **24,0 s** |
| p95 | 66,0 s | 45,7 s | 43,9 s | 43,8 s | **36,5 s** |
| Statements | 6403 | 2055 | 2035 | 2015 | **1995** |
| Business-SELECTs | 734 | 734 | 734 | 734 | 734 (zählgleich) |

Bucket-Zähler, Care-Site-Zustände, Dedup-Kennzahlen (CD-D13), Pending-/Excluded-Zähler und
Erfolgs-/Fehlerbuchführung sind nach JEDEM einzelnen Schritt exakt identisch
(JSON-Digest-Vergleich, `phase2_after/b1_csd9/b2_vocab/b3_cte`). Offene Hebel: DBA-Index
`fall(persnr)` (außerhalb dieses Repos) und die Vokabel-Klassifikation neuer Codes.
