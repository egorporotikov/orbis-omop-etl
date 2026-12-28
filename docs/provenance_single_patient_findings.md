# Provenanzanalyse: die zwei Validator-Findings am ersten importierten Patienten

Stand 28.12.2026. Ausschließlich read-only erstellt; keine Daten geändert, keine Mapping-Änderung,
kein Commit aus diesem Vorgang heraus erzwungen. Patientenbezug: person_id 478695 (bereits im
einundvierzigsten Schritt dokumentiert). Alle Vergleiche: ORBIS-Quellwert ↔ von der heutigen
Pipeline abgeleiteter Erwartungswert ↔ tatsächlich gespeicherter OMOP-Wert.

## Ausgangslage

`validate_single_patient_omop.py` meldete nach dem ersten gemeinsamen Import: 18 neue Zeilen
fehlerfrei (`missing=0`, `extra=0`, `deviating=0` an den neuen Zeilen), Exit 2 wegen genau zweier
Abweichungen in BESTANDSZEILEN.

## Finding 1 — PERSON-Zeile 478695

Quelle (`orbis.natperson`): `gebdat=1931-01-28`, `sex=13061` (`geschlecht='W'`), kein Storno.

| Feld | erwartet (heutige Pipeline) | gespeichert | Feldklasse |
|---|---|---|---|
| `month_of_birth` | 1 | NULL | year |
| `day_of_birth` | 28 | NULL | year |
| `birth_datetime` | 1931-01-28 00:00 | NULL | date |
| `person_source_value` | "478695" | NULL | source_value |
| `gender_source_concept_id` | 0 | NULL | concept |
| `race_source_concept_id` | 0 | NULL | concept |
| `ethnicity_source_concept_id` | 0 | NULL | concept |

Kernfelder stimmen überein: `year_of_birth=1931`, `gender_concept_id=8532` (freigegebene
Gender-Wert-Regel 13061→8532), `race_/ethnicity_concept_id=0`. Erwartetes
`gender_source_concept_id=0` ist korrekt so, weil die Katalogbindung `natperson.sex`→13060 bewusst
pending bleibt - es wird kein Concept erfunden.

### Aktuelle Regel und Füllhistorie

`transform/person_transform.py` füllt `month_of_birth`/`day_of_birth`/`person_source_value`/
`*_source_concept_id` seit `a4eed4f` (09.12.2026) bzw. `1025c19` (14.12.2026); `birth_datetime`
seit `6105831` (17.12.2026). Ein Ladelauf nach dem 14.12. hätte Monat/Tag/Source-Wert geschrieben
- die gespeicherte Zeile tut das nicht.

### Aggregierter Formbeweis (read-only)

`dev_omop.person` umfasst 1.641.267 Zeilen. Davon haben nur **6** Zeilen
`person_source_value`/`month_of_birth`/`gender_source_concept_id` gefüllt (das ist das Lademuster
dieses Projekts), `birth_datetime` hat **keine** Zeile gefüllt, `year_of_birth` alle. Die Zeile
478695 liegt exakt im Muster der 1.641.261 Zeilen OHNE diese Felder.

### Klassifizierung Finding 1

**Historisch erklärbar, aber mit Fremd-Provenanz:** Die Zeile stammt nicht aus einem Lader dieses
Projekts, sondern aus der Massenbefüllung, die `dev_omop.person` schon vor/diesem Projekt mit
1,6 Mio. Personen populated hat (Homogenes NULL-Muster über praktisch die ganze Tabelle). Kein
Datenfehler der Pipeline; die Herkunfts- und Regelquelle der Massenbefüllung ist aus diesem Repo
heraus nicht dokumentierbar.

## Finding 2 — VISIT_OCCURRENCE 6350 (Bestandbesuch)

| Feld | erwartet (heutige Pipeline) | gespeichert | Feldklasse |
|---|---|---|---|
| `care_site_id` | 17062 (CS-D9 `first_valid_station`, Fallbezug 8 Aufenthalte, 6 Station-Kandidaten, 0 übersprungen) | NULL | reference |

Quelle: `fall 6350` abgeschlossen (`falltyp=2`, `fallstatus=11`, 07.01.2006–26.01.2006). Alle
übrigen Felder inklusive Concept (9201 via Registry lid 11) und Zeitintervall stimmen überein;
die beiden anderen Besuche (Neu-Import) sind referenzseitig sauber.

### Historie

Das ist eine Zeile DIESER Pipeline: `dev_omop.visit_occurrence` enthielt vor dem Import genau eine
Zeile (aggregiert gemessen: 3 Zeilen gesamt, davon 2 mit `care_site_id`). Zum Ladezeitpunkt (vor
dem 18.12., dokumentiert im Fortschrittsdok) war die care_site-Zuordnung für Besuche explizit
"noch offen"; die CS-D9-Fallauflösung (`shared/visit_care_site_resolution.py`, Entscheidung
CS-D2/CS-D9) kam erst am 21.12.2026 (`f3550c3`). Der idempotente Loader aktualisiert nie, darum
bleibt das NULL stehen. `visit_detail` (13/13 mit care_site) bestätigt: nach CS-D9 geladene Zeilen
tragen die Referenz.

### Klassifizierung Finding 2

**Historisch erklärbar:** eigene frühere ETL-Stufe (Laden vor Einführung der CARE_SITE-Auflösung),
kein Datenfehler, keine ungeklärte Herkunft.

## Mögliche Maßnahmen (nichts davon ausgeführt, keines aus diesem Repo heraus ausführbar)

1. **Visit 6350:** dokumentierter bekannter Zustand ODER kontrollierter Einzel-Backfill
   `care_site_id` (Spalte, Wert 17062, CS-D9-konform) als named authorisierte DBA-Aktion -
   derselbe Kanal, über den auch CS-D8 läuft. Kein Weg über die Loader dieses Repos (kein UPDATE).
2. **Person-Zeile:** Provenanz der 1,64-Mio.-Massenbefüllung beim Datenverantwortlichen erfragen
   (Erzeuger, Zeitstand, Regelbasis). Eine Anreicherung (month/day/birth_datetime/source_value,
   `*_source_concept_id` auf 0) wäre eine Bulk-Entscheidung von Owner+DBA, nie aus diesem Repo;
   die Guard-Loader kennen kein Update, und `extra_in_target`-/Validator-Findings bleiben bis
   dahin ehrlich sichtbar.
3. **Validator:** beide Findings als dokumentierte `attention`-Positionen führen; erwartetes
   Ergebnis nach Maßnahme 1/2: findings=0 bzw. Rückgang um die erledigte Position.

## Guard-Selbstauskunft

Alle Sonden liefen über `read_only_connection`/`SELECT` gegen Quelle und Ziel; keine Keys, keine
Schreibpfade, keine Änderungen an Mapping-Dateien, Dossiers oder Git.
