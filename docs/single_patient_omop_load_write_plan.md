# Technischer Plan: autorisierter Schreibmodus für den Single-Patient-OMOP-Import

Stand: 23.12.2026. **Plan, nicht Implementierung.** Der heutige Stand ist und bleibt der
read-only-Dry-run `run_single_patient_omop_load.py` (kein `--execute`, keine Autorisierung,
keine Writes). Dieses Dokument beschreibt, wie ein späterer, ausdrücklich zu autorisierender
Schreibmodus technisch sicher umgesetzt werden würde. Keine Aussage dieses Dokuments ist eine
Freigabe; Freigaben bleiben ausschließlich bei der namentlichen Autorisierung durch den
Verantwortlichen.

## 1. Ausgangslage und wiederverwendbare Bausteine

Der Dry-run klassifiziert pro Patient bereits jede Kandidatenzeile in
`already_in_target / load_ready / pending / excluded / invalid` (Eltern zuerst:
PERSON → VISIT_OCCURRENCE → VISIT_DETAIL → CONDITION_OCCURRENCE; CARE_SITE nur als Referenz).
Ein Schreibmodus baut darauf auf und **ersetzt keine Komponente**:

| Tabelle | Schreibbaustein (existiert bereits) | Absicherung heute |
|---|---|---|
| PERSON | `load/person_load.py` (`execute=True`) | ID-Konflikt bricht ab, nie Update |
| VISIT_OCCURRENCE | `load/visit_occurrence_load.py` | eigene Transaktion, ID-Konflikt |
| VISIT_DETAIL | `load/visit_detail_load.py` | Parent-/Person-Referenzen in der Schreibtransaktion |
| CONDITION_OCCURRENCE | `load/condition_occurrence_load.py` | signed gate + Titel-Gate + CD-D8-Referenzprüfung in der Transaktion |
| CARE_SITE | **kein Loader (bewusst so, CS-D7)** | bleibt Referenz-only |

Die Einzel-Loader behalten ihre bestehenden Doppel-Flag-Wachen
(`--execute` + `--authorize-single-…`-Flag). Der Ketten-Schreibmodus **verwässert diese
Einzelautorisation nicht**: Bulk bleibt unbegrenzt nicht freigegeben.

## 2. Transaktionsdesign

1. **Eine Transaktion pro Patient, in Parent-Stufen innerhalb derselben Transaktion:**
   PERSON → VISIT_OCCURRENCE → VISIT_DETAIL → CONDITION_OCCURRENCE. Da alle Loader
   PostgreSQL-Zielfremdschlüssel prüfen, stellt die Reihenfolge sicher, dass jede Kindzeile
   ihre Elternzeile **in derselben Transaktion** sieht (READ COMMITTED reicht, da Einfügungen
   in derselben Transaktion sichtbar sind).
2. **Harte Vorbedingungen in der Transaktion, vor dem ersten INSERT:**
   * PERSON-Zielreferenz vorhanden oder wird in dieser Transaktion eingefügt;
   * jede VISIT_OCCURRENCE-Zeile trägt nur Konzepte aus dem geladenen, signierten Regelwerk;
   * care_site_id-Werte sind gegen `dev_omop.care_site` verifiziert (CS-D4), sonst NULL;
   * CD-D13-Grandfathering wird **innerhalb der Transaktion neu gemessen** (frische
     Ziel-IDs lesen!), damit ein parallel laufender Load derselben Gruppe nicht durch eine
     veraltete Trockenlauf-Sichtbarkeit übergangen wird.
3. **Rollback:** jeder Fehler (ID-Konflikt, Referenz fehlt, Constraints-Verletzung,
   Validator-Widerspruch) rollt die gesamte Patienten-Transaktion zurück. Es gibt keinen
   Teil-Erfolg pro Patient. Protokolliert werden Stage, Grundtyp und Zähler — niemals
   Kennungen oder Inhalte.
4. **Sperr- und Isolationshinweis:** die ID-Konfliktprüfung (SELECT ... dann INSERT) ist nur
   innerhalb der Transaktion plus Primärschlüssel-Constraint atomar sicher; ein
   Primärschlüssel-Verstoß wird als ID-Konflikt klassifiziert (UniqueViolation → "conflict,
   never update"), nicht als unerwarteter Fehler.

## 3. Idempotenz

* **Vorbedingung bleibt: eine existierende Ziel-ID ist ein Konflikt, nie ein Update.**
  Idempotenz entsteht dadurch, dass ein erneut gestarteter Lauf dieselben Zeilen als
  `already_in_target` erkennt und überspringt (kein erneuter INSERT, keine Änderung).
* Grandfathering (CD-D13) macht genau das für Diagnosegruppen bereits ladend: Gruppe geladen
  = Gruppe fertig. Ein Wiederholungslauf schreibt 0 Zeilen und meldet denselben Buckets-Stand.
* Loader melden `existing_id_conflicts`; der Ketten-Schreibmodus behandelt
  `existing_id_conflicts > 0` **nicht** als Fehler, solange `loaded_rows == 0` gilt und der
  Dry-run-Report derselben Zeile bereits `already_in_target` sagte (Wiederanlauf-Fall,
  Abschnitt 4). Ein Konflikt für eine Zeile, die der Dry-run als neu klassifizierte, ist ein
  harter Fehler (fremde Feder oder veraltete Sicht → Rollback).

## 4. Wiederaufnahme (Resume)

Es gibt keinen Fortschrittsstate und keine Journal-Tabelle (kein DDL). Resume = **deterministisch
erneut ableiten:**

1. `run_single_patient_omop_load.py --person-id X` (read-only) neu ausführen.
2. Alles `already_in_target` wird übersprungen; die verbleibenden `load_ready`-Zeilen sind
   exakt die Arbeitsmenge des nächsten Versuchs.
3. Abbruch zwischen zwei Patienten ist immer sicher (jeder Patient = eine Transaktion).
   Ein Abbruch *innerhalb* eines Patienten ist per Rollback wirkungslos.
4. Eine unterbrochene PATIENTEN-Tranche setzt voraus, dass die Ziel-IDs des abgebrochenen
   Laufs neu gelesen werden; niemals die Report-Datei des abgebrochenen Laufs als
   "bereits geladen" interpretieren (ID ≠ Identitätsbeweis, etablierte Loader-Regel).

## 5. Autorisierung und Umfang (Policy)

* Freigegeben wäre nur ein **kontrollierter Einzel-Patient-Schreibmodus**:
  `--person-id <id> --execute --authorize-single-patient-omop-load`, wobei die
  namentliche Einzel-Autorisierung pro Patient dokumentiert werden muss (Dossier-Eintrag),
  analog zur CONDITION-Einzelautorisation vom 23.12.2026.
* **Bulk bleibt ausgeschlossen:** keine Patientenliste, kein `--all`, kein Scan-Modus.
* Der Schreibmodus ändert **keine Mapping-Freigabe**; er liest ausschließlich die bestehenden
  signierten Registries (VISIT-Regeln, VISIT_DETAIL-Paar, CONDITION-Gate + CD-D13-Block) und
  verweigert wie der Dry-run, wenn eine Signatur fehlt oder driftet.
* Kein CARE_SITE-Insert, keine DDL, keine Änderungen an Zielzeilen (nur INSERT oder nichts).

## 6. Implementierungsschritte (wenn beauftragt)

1. Scheduler-Funktion `run_single_patient_omop_load_write(engine, person_id, *, authorized, ...)`:
   übernimmt die Dry-run-Klassifikation und füttert die bestehenden Loader mit den
   `load_ready`-Rahmen; alle Loader-Aufrufe mit `execute=True` innerhalb EINER
   Engine-Transaktion (gemeinsame Connection, kein Auto-Commit; die Loader akzeptieren heute
   eigene Transaktionen → vor Umsetzung ist zu prüfen, ob sie eine äußere Connection
   übernehmen können, andernfalls ist ein Transaktionsadapter je Loader zu bauen, ohne die
   Konflikt-Wachen zu verändern).
2. Guard-Tests (SQLite, synthetisch): Rollback nach Referenzfehler; Rollback nach
   UniqueViolation; idempotenter Zweitlauf schreibt 0; Parent-Reihenfolge erzwungen;
   Autorisierungs-Flag-Pflicht; kein Pfad ohne `--person-id`; kein Bulk-Parameter existiert.
3. DQ-Zeilen des Schreiblaufs ergänzen `loaded_rows` je Tabelle; log bleibt aggregiert.
4. Erst nach signed Einzel-Patient-Autorisation: ein realer Testpatient (Kandidat wäre
   derselbe Patient wie der Dry-run 23.12.2026: Eltern bereits im Ziel,
   `load_ready` = 2 VISITS, 5 DETAILS, 2 CONDITIONS — jede Zeile behält ihre eigene
   namentliche Autorisation).

## 7. Was dieser Plan ausdrücklich NICHT vorsieht

* keinen Bulk-Modus, keinen Zeitplan, keine Reparatur-Läufe;
* kein UPDATE/DELETE/MERGE auf Zielzeilen, jemals;
* keine Verlegung der Autorisierung in Konfigurationsdateien (Freigaben bleiben namentlich);
* keine Änderungen an `mappings/*.json` oder Dossiers durch den Schreibmodus.
