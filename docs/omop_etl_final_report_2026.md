# Technischer Jahresabschlussbericht 2026 — ORBIS-KIS → OMOP CDM v5.4 ETL

**Projekt:** Überführung des ORBIS-KIS-Data-Lakes (PostgreSQL-Schema `orbis`)
in das OMOP-Common-Data-Model v5.4 (Schema `dev_omop`)
**Berichtszeitraum:** 8. Dezember 2026 (Projektbeginn, Initial-Commit) bis
30. Dezember 2026 (Abschluss der Qualitätssicherungsrunden)
**Berichtsstand:** 30.12.2026 · **Version:** Abschlussbericht 1.0
**Zielgruppe:** technischer Vorgesetzter / wissenschaftliche Betreuung

> **Hinweis zur Belegbarkeit:** Jede Zahl dieses Berichts ist durch ein
> projektiertes Messprotokoll (Abschnitt 18) belegt. Alle Testmessungen
> erfolgten gegen eine **isolierte Docker-Kopie** der Daten; der Produktiv-
> Data-Lake wurde für Messläufe nie beschrieben. Der Bericht dokumentiert
> ausschließlich gemessene Ergebnisse — hypothetische Potenziale sind als
> solche gekennzeichnet.

---

## 1. Executive Summary

Das Projekt überführt Patientendaten des ORBIS-KIS in das forschungsseitig
genutzte OMOP CDM v5.4. Im Berichtszeitraum wurden fünf Zieltabellen
funktionierend befüllt bzw. validiert und ein durchgängig **freigabe-
gesicherter, idempotenter und rollback-fähiger Ladepfad** gebaut, der
Schreibzugriffe ausschließlich einzeldatensatzweise unter namentlicher
Autorisierung zulässt.

Kernergebnisse des isolierten Integrationslaufs mit **100 Patientinnen und
Patienten** (deterministische Kohorte mit Krankenhausaufenthalten 2020):

* **100 PERSON · 747 VISIT_OCCURRENCE · 2.902 VISIT_DETAIL · 4.092
  CONDITION_OCCURRENCE** Zeilen, parent-first in einer Transaktion je Patient;
  Rollback- und Idempotenzverhalten nachgewiesen; Post-Load-Validator
  **100/100 Patienten ohne Befund**.
* Innerhalb der **freigegebenen Scopes** Source-to-Target-Coverage 100 %
  (PERSON 100/100; abgeschlossene lid-11-Fälle 747/747; Detail-Kandidaten mit
  vollständigen Zeiten 2.902/2.902). Diagnosen: **69,6 %** (4.092/5.883); die
  Differenz ist vollständig regelbasiert erklärt (Abschnitt 12).
* Erster Lauf des **offiziellen OHDSI Data Quality Dashboard** (DQD 2.9.1):
  2.384 Checks, **409 bestanden, 26 fehlgeschlagen** — davon 23 allein wegen
  im Testschema nicht installierter CDM-Tabellen; **3 reale Befunde**, alle
  analytisch aufgelöst (Vokabular-Artefakt bzw. dokumentierte
  Vertrags-/Politikentscheidung), 0 Plausibilitätsfehler.
* **Table-Level-Audit** (75 Spalten, alle Eltern-Kind-Beziehungen):
  0 Pflichtfeldverletzungen, 0 Orphan-Zeilen, 0 ungültige
  Concept-Referenzen.
* 820 Offline-Regressionstests grün (15 Opt-in-Integrationstests separat).

Der Datenbestand ist damit für den freigegebenen Scope **qualitativ
abgesichert**; weiterführende Schritte liegen ausschließlich in fachlichen
Freigabeentscheidungen (Decision-Queue D1–D8), nicht in der Technik.

---

## 2. Projektziele

1. **Modellüberführung:** ORBIS-KIS-Strukturen (Person, Fall/Visitation,
   Verlegungen, Fall-Diagnosen, Organisationseinheiten) → OMOP CDM v5.4.
2. **Abbildungsdisziplin:** Jede klinische Concept-Zuordnung erfolgt nur über
   eine **signierte, versionierte Mapping-Registry** mit namentlicher
   Fachfreigabe; Unklares bleibt `PENDING_REVIEW` (concept_id 0/null) —
   niemals automatisches Raten.
3. **Schreibschutz:** Aggregate können nicht schreiben; Schreiben nur als
   kontrollierter Einzeldatensatz mit Doppelflagge und Advisory Lock.
4. **Nachvollziehbarkeit:** Jede Messung als Dossier mit Methodik,
   Sicherheitsregel und Aggregat-Datenschutz (keine Patientenidentifikatoren
   in Berichten).
5. **Unabhängiger Qualitätsgegencheck** mit dem OHDSI DQD sowie
   source→target-Validierung je Patient.

## 3. Ausgangssituation

* **Quelle:** ORBIS-KIS-Data-Lake (PostgreSQL, Schema `orbis`, mehrsprachig
  deutsch dominierte Spalten-/Tabellennamen, Millionenumfang); u. a. `natperson`,
  `fall`, `fall_status`, `fall_aufenthalt`, `diagnosen`, `fall_diagnosen`,
  `fall_diag_arten`, `orgaebene`, Katalogtabellen (`lid`, `dbuid`).
* **Ziel:** OMOP CDM **v5.4** im Schema `dev_omop` mit projektspezifischen
  Contract-Abweichungen: `CARE_SITE` als eingespielte **Identitätskarte** von
  `orgaebene` (6 Spalten, ohne `organization_id`) und `CONDITION_OCCURRENCE`
  in **v5.3-Spaltenform** (16 Spalten; keine v5.4-only-Spalten erlaubt).
* **Fachlicher Kontext:** ICD-10-GM-Kataloge `diagnr + diagtypid` —
  `diagtypid` ist zugleich Katalog-**und** Versionsreferenz; ein Code ist ohne
  Version nicht semantisch eindeutig.
* **Fehlende Voraussetzungen am Beginn:** keine validierte Person-Identität,
  keine Concept-Registrierung, keine Testkohorte, keine DQ-Infrastruktur.

## 4. Technologien

| Ebene | Technologie (gemessene Stände) |
| --- | --- |
| ETL-Sprache | Python 3.14.10 (venv des Repos), Pakete u. a. pandas, SQLAlchemy (mit psycopg-Treiber), PyYAML |
| Datenbank beidseitig | PostgreSQL (Quelle `orbis`, Ziel `dev_omop`; Testcontainer PostgreSQL 17.4) |
| Testframeworks | unittest + pytest; **820 bestandene Offline-Tests, 15 übersprungen** (11 + 4 opt-in PostgreSQL-Integrationstests in Wegwerf-Schemas) |
| Isolierte Testumgebung | Docker-Container `omop-etl-2020-test-pg` (Port 55434, DB `omop_etl_2020`), realer Kopie-Datensatz, kein Volume — Teardown vernichtet alle Testzustände |
| DQ-Gegencheck | R 4.6.1 (portable User-Scope-Installation), **DataQualityDashboard 2.9.1**, DatabaseConnector 8.0.0, JDBC PostgreSQL 42.7.3, Amazon Corretto 21 |
| Betriebssystem/Shell | Windows PowerShell 5.1; alle Läufe synchron, lange DB-Läufe mit Timeout |

Auf einen Nenner gebracht: ein **reines Python-ETL auf SQLAlchemy-Basis** gegen
PostgreSQL, ohne Orchestrierungs-Framework; Validierung, Registry und Guard-
Tests sind als Module im Repo selbst implementiert.

## 5. Systemarchitektur

![Systemarchitektur](figures/fig00_architektur.svg)

Die Architektur (Bild `fig00_architektur`) spiegelt die Ist-Schichten des
Repos:

1. **Extraction** (`extract/`): ausschließlich `read_only_connection`
   (`SET TRANSACTION READ ONLY` + planner-Hint `cursor_tuple_fraction=1.0`),
   `stream_results`-Server-Cursor, `--row-limit` (Default 50); seit Phase 2A
   ein    `read_only_scope` je Patient (ein READ-ONLY-Transaction-Verbund; dass
   Write-Pfade ihn referenzieren, verbietet ein Guard-Test).
2. **Transformation** (`transform/`): Kandidatenrahmen je Zieltabelle;
   Concept-ids sind **keine Modul-Konstanten** (historisch entfernte
   Konstanten sind guard-getestet); Kennungsnormalisierung auf signed 32-bit
   (führende Nullen = Padding; doppelte ID-Gruppen → Verwurf der Gruppe).
3. **Vocabulary-Mapping + Freigabe** (`shared/vocabulary/`, `mappings/*.json`):
   signierte Registry (`LocalMappingRegistry`) mit Pflichtfeldern
   `approval_status`/`provenance`/Reviewer-Felder; Approval-**Gates** (nicht
   der Resolver) liefern die ladefähigen Konzepte; Katalog-Bindungen je
   Quellfeld; Versionierungs-Pins auf gemessene Vokabelstrings
   (`Visit 20211216`, `Type Concept 20260202`, ICD10GM-Subset 2026).
4. **Quality Gates** (`validation/`): Spaltenverträge als Source of Truth
   (18/17/19/16/6 Spalten), CD-Regeln CD-D1…CD-D13, **Titel-Gate Pflicht**
   (historische Versionen nur bei unverändertem Titel vs. Referenzkatalog 43),
   CD-D13-Gruppen-Dedup (diagart-Priorität 5>4>2, jüngstes `feststdatum`,
   Grandfathering über der Prioritätenkette, Konflikte → Pending).
5. **Load** (`load/`): Dry-run-Default; INSERT nur im Einzeldatensatz-Zweig
   mit `--execute` **und** namentlicher Einzel-Autorisierung; Option-B-Pfad
   `run_single_patient_omop_load.py` schreibt alle `load_ready`-Zeilen eines
   Patienten **parent-first in EINER Transaktion** hinter
   `pg_advisory_xact_lock(202612230, person_id)`; Ziel-ids werden
   transaktionsfrisch nachgelesen; kein UPDATE/DELETE/MERGE (guard-geprüft).
6. **Validierung:** projektinterer Validator `validate_single_patient_omop.py`
   (Quelle→Ziel je Patient) + CARE_SITE-Reconciliation (CARE_SITE ist
   **laderfrei**, ein Loader wäre ein Regelverstoß) + unabhängiger
   OHDSI-DQD-Gegencheck gegen die isolierte Test-CDM.

## 6. Datenmodell (Ziel)

| Zieltabelle | Contract | Status 30.12.2026 |
| --- | --- | --- |
| PERSON | 18 Spalten (v5.4, ohne year_of_death) | implemented; 1 Realimport + 100-Patienten-Kopie validiert; `sex`-Binding bewusst pending |
| VISIT_OCCURRENCE | 17 Spalten | technisch vollständig für freigegebenen Scope (lid 11→9201, lid 1→9202, Typ 32817, alles registry-basiert) |
| VISIT_DETAIL | 19 Spalten | Prototyp; Concept-Paar 9201/32817 = Entscheidung A, scope-gebunden; real geladen im autorisierten Einzelimport |
| CONDITION_OCCURRENCE | 16 Spalten, **v5.3-Form** | 12 CD-Regeln freigegeben (E. Porotikov, 22.12.2026), Type-Concept 32020, CD-D13 unterzeichnet; erste Inserts unter namentlicher Autorisierung |
| CARE_SITE | 6 Spalten, installiert | **Identitätskarte** von `orgaebene` (9.838 echtes Schema / 9.840 Kopie); Loader verboten, nur Reconciliation |
| DEATH | — | nur Plan (`docs/roadmap_6_tables.md`) |

## 7. ETL-Implementierung

* **Kettendisziplin:** `extract → transform → validation → load → reporting`;
  die 5 Pipelines teilen sich eine Engine pro Lauf (`shared/db_engine`),
  Reflection geht über einen schwach referenzierten Cache.
* **Parent-first-Loading:** PERSON → VISIT_OCCURRENCE → VISIT_DETAIL →
  CONDITION_OCCURRENCE; ein zur Lesezeit fehlender Elternsatz wird `pending`
  und **nur** durch die transaktionsfrische Sicht befriedigt (eigene
  Vorleistungen desselben Laufs promotionieren Kinder — alle anderen Gates
  laufen unverändert weiter).
* **Bucket-Semantik** jedes Kandidaten: `already_in_target / load_ready /
  pending / excluded / invalid`; Grandfathered-und-bereits-im-Ziel zählt als
  `already_in_target` (Dedup-Design).
* **Transaktionssicherheit:** Abweisungskonflikt → Rollback des ganzen
  Patienten; Idempotenz (Ziel-id vorhanden = Konflikt, nie Überschreiben);
  Rollback + Idempotenz im Docker-Test aktiv nachgewiesen
  (`docs/docker_real_data_integration_test.md`, `docs/docker_100_patients_2020_report.md`).
* **Schreibpfade gesamt:** vier Einzel-Loader mit namentlicher Autorisierung
  plus der gekoppelte Fünf-Tabellen-Ein-Patienten-Pfad; der CSV-Person-Loader
  ist dokumentierter Sonderpfad ohne Einzel-Autorisierung und für den
  Data-Lake gesperrt (AGENTS-Regel).

## 8. Vocabulary und Mapping

* **Prinzip:** zwei getrennte Pfade — der Resolver/Registry-Report sagt, was
  auflösbar wäre; **geladen wird nur, was das Approval-Gate durchlässt**
  (signierte Registry, gegen das installierte Vokabular verifiziert,
  drift-sichernd fail-closed). Text-/Label-Ähnlichkeit und Mehrdeutigkeits-
  Auswahl sind verboten (CD-D5 → concept 0 + PENDING).
* **Versionsdisziplin:** `version_compatibility` bestätigt die ICD-10-GM-
  Katalogversionen **31–43**; 10, 20, 21–30 offen; **Version 23 (2006) nur
  per Einzel-Paar** durch die vier §17.6-Bestätigungen — die Option-B-
  63-Paar-Paketeinträge zeichnet **ausschließlich der Inhaber persönlich**
  (Queue D1); I10-Trias zurückgestellt. Titel-Gate nie abschaltbar;
  Dagger-Strip-Aktivierung aus.
* **CARE_SITE:** CS-D1…CS-D9 sind als Entscheidungen protokolliert, die
  terminologische Aktivierung bleibt pending (`mappings/care_site_mapping.json`),
  weil technische Abdeckung keine terminologische Bestätigung ist.
* **Katalogbindungen:** `natperson.sex → 13060 pending`;
  `fall_status.fallstatus → 85656 verified`; `movementtype → 12511 verified`;
  `staytypeid → 85656 pending` (bewusst).

## 9. Integrationstest mit 100 Patienten

Vorbemerkung: 29.12.2026 wurde zuerst ein 50-Patienten-Realdatentest
(49 committed + 1 noop, 50/191/798/1.067) gefahren, danach der
100-Patienten-Lauf mit 2020-Entlassungen.

![Zieltabellen](figures/fig01_zieltabellen.svg)
![Datenfluss](figures/fig02_datenfluss.svg)

* **Ergebnis:** 100/100 Patienten committed (0 refused / rolled_back),
  Row counts **100 / 747 / 2.902 / 4.092** (Bild `fig01_zieltabellen`);
  CARE_SITE **9.840** als unveränderte Identitätskarte daneben — ausdrücklich
  **keine** kohortenspezifische Neuladung (9 Zeilen Snapshot-Drift vs.
  `orgaebene` 9.849, Reconciliation-pflichtig).
* **Validator:** 100 × Post-Load-Validierung Exit 0; Rollback-Verhalten und
  Idempotenz-Nachlauf dokumentiert.
* **Determinismus:** Kohortenbildung `ORDER BY person_id LIMIT n` über
  bereits zielseitig vorhandene Personen mit abgeschlossenem Fall.

## 10. Data Quality Dashboard (OHDSI DQD)

Erster offizieller DQD-Lauf (30.12.2026) **nur gegen die isolierte Test-CDM**;
die Vorbereitungsobjekte — Ergebnis-Schema `dqd_results` und eine Meta-Zeile
`cdm_source` — entstanden ausschließlich im Container.

![DQD Donut](figures/fig04_dqd_donut.svg)
![DQD je Tabelle](figures/fig05_dqd_pro_tabelle.svg)
![DQD-Fehlschläge](figures/fig06_dqd_fehlschlaege.svg)
![DQD je Tabelle anteilig](figures/fig07_dqd_pro_tabelle_normiert.svg)

| Ergebnisgröße | Wert | Einordnung |
| --- | ---:| --- |
| ausgeführte Checks (CDM-5.4-Katalog) | **2.384** | Lauf 161 s, numThreads 1 |
| bestanden | **409** | wirklich geprüft & bestanden |
| fehlgeschlagen | **26** | 23 × `cdmTable` auf fehlende Tabellen + 3 reale Befunde |
| nicht anwendbar | 588 | Abhängigkeiten nicht erfüllbar |
| Abhängigkeitsfehler | 1.361 | z. B. DEATH-/OBSERVATION_PERIOD-/CONCEPT_ANCESTOR-Checks |

**Lesart (ausdrücklich):** Die DB enthält nur **13 von 26+1 CDM-Tabellen**;
1.949 Checks (81,8 %) waren nicht ausführbar. 409/2.384 — und auch 409/435 —
sind daher **keine** allgemeine Qualitäts- oder Konformitätsquote. Der DQD ist
ein unabhängig entwickeltes OHDSI-Werkzeug, **keine externe Zertifizierung**
und kein Audit durch eine unabhängige Prüforganisation.

Die **3 realen Befunde** (Bild `fig06_dqd_fehlschlaege`), fachlich aufgelöst
in `docs/omop_dqd_100_patients_report.md` §5:

1. `isStandardValidConcept` `condition_type_concept_id` (4.092/4.092):
   Concept **32020** trägt im installierten Vokabular-Subset
   `standard_concept = NULL`; alle 838 Condition-**Ziele** sind Standard `S`.
   → Vokabular-**Installationsartefakt**; eine Vokabel-Auffrischung würde die
   gepinnten Approvals brechen — Betreiber-/Inhaberentscheidung, nicht
   empfohlen.
2/3. `standardConceptRecordCompleteness` `admitted_from_concept_id` /
   `discharged_to_concept_id` (je 747/747): Contract schreibt bei fehlender
   Quelle **0** statt NULL (bewusste Vertragsentscheidung); DQD-Metrik zählt
   0 als Lücke. → DQD-Metrik vs. Vertrags-Politik; eine NULL-Umstellung wäre
   eine 17-Spalten-Contract-Änderung (Inhaberhoheit).

Alle 813 ausführbaren Plausibilitätschecks (Datumslogik, Geschlecht) bestanden;
PERSON, VISIT_DETAIL, CARE_SITE, LOCATION, PROVIDER: 0 Fehlschläge.

## 11. Table-Level Data Quality

Vollständiges READ-ONLY-Profiling aller 75 Zielspalten, aller Link-Joins,
DQD-Auswertung je Tabelle (`docs/omop_table_level_quality_audit.md`):

![Feldvollständigkeit](figures/fig08_feldvollstaendigkeit.svg)
![Referenzielle Integrität](figures/fig09_referenzielle_integritaet.svg)

* **0 echte ETL-Fehler:** 0 Pflichtfeldverletzungen (DQD-5.4-`isRequired`),
  0 Orphans auf allen Eltern-Kind-Pfaden (39 installierte FKs + Link-Joins =
  doppelte Belegung), 0 ungültige Concept-Referenzen, 0 Plausibilitätsfehler.
* Die DQD-Fehlschläge je Tabelle sind exakt die Befunde aus Abschnitt 10
  (Bilder `fig05`, `fig07`).
* **Kategorisierung der „leeren" Felder** (Bild `fig08_feldvollstaendigkeit`) —
  streng unterschieden: technisch korrekt befüllte Felder · **dokumentierte
  NULL-Politik** (z. B. Provider/Location; CARE_SITE als Identitätskarte) ·
  **dokumentierte 0-Politik** (unmapped-Concept-Felder) · **nicht übertragene
  Quelldaten** (8 Detail-Kandidaten ohne Zeiten, 58 Visits ohne
  ladefähige Diagnose — alles dokumentierte Halte) · **nicht geprüfte
  Bereiche** (fehlende CDM-Tabellen, Era-/Death-Kohorten).
* Eine „100%ige Gesamtqualität" wird aus diesen Messungen **nicht**
  abgeleitet und im Projekt auch nicht behauptet.

## 12. Source-to-Target-Coverage (CONDITION-Schwerpunkt)

![Coverage](figures/fig03_coverage.svg)
![Condition geladen vs. nicht geladen](figures/fig10_condition_geladen.svg)
![Ursachen](figures/fig11_condition_ursachen.svg)
![ICD-Kapitel](figures/fig12_icd_kapitel.svg)
![CD-D4-Domänen](figures/fig13_cdd4_domainen.svg)
![Coverage Ist vs. Obergrenze](figures/fig14_coverage_ist_vs_obergrenze.svg)

* **PERSON 100/100 · lid-11-Visits 747/747 · Detail (datiert) 2.902/2.902 = 100 %**
  im jeweiligen Scope. lid 10/12/13 (61/66/32 abgeschlossen) bleiben
  **scope-pending** (Entscheidungsqueue D2; lid-13-Dossier unsigned, recommends
  nothing).
* **CONDITION: 5.883 lid-11-Falldiagnosen (alle Jahre), geladen 4.092 =
  69,6 %.** Die 1.791 Nicht-Ladungen sind **vollständig** Primärursachen
  zugeordnet (Bilder `fig10`–`fig12`, disjunkt, quellenunabhängig
  rekonstituiert; 440 vollständig-stornierten Falldiagnosen außerhalb des
  Bruttos sind CD-D13-Design, nicht mitgezählt):

| Primärursache | n | Anteil an 1.791 |
| --- | ---:| ---:|
| CD-D4 — kein gültiges Standard-Condition-Ziel | 1.236 | 69,0 % |
| CD-D6a — Titel-Gate gehalten | 246 | 13,7 % |
| CD-D5 — Mapping-Loch / Mehrdeutigkeit | 232 | 13,0 % |
| CD-D2 — Versionssperre (alle v23) | 50 | 2,8 % |
| CD-D3 — Startdatum nicht ladbar | 27 | 1,5 % |
| CD-D8 / CD-D13-Konflikt / Technik | 0 | 0,0 % |
| **Summe** | **1.791** | **100 %** |

* **Z-Kapitel** = 1.150 (64,2 %); CD-D5-Löcher liegen dagegen in E (80) und
  C (67 Sekundärneubildungen). 2020-Jahresscheibe rekonstituiert **exakt**
  den 2020-Dossier (1.355/930/425 = 318+54+48+5).
* **CD-D4-Domänen** (Bild `fig13`): 1.179 der 1.236 hätten gültige Standard-
  Ziele **außerhalb Condition** (Observation 774, Measurement 200, Procedure
  198, domänenmehrdeutig 7); 57 echte Vokabular-Lücken. **Option A**
  (Inhaberentscheidung 30.12.2026): diese Ziele werden **nicht** geladen; es
  existiert kein OBSERVATION/MEASUREMENT/PROCEDURE-Loader und darf aus
  Condition-Freigaben auch nicht abgeleitet werden. Größter gemessener
  Fan-in: `1340204 History of event` (479 Schlüssel).
* **Theoretische Obergrenze 78,5 %** (= 4.620/5.883; Bild `fig14`):
  **nicht erreicht, nicht approximated** — sie setzt 528 fachliche
  Freigaben voraus (50 v23-Package D1 + 246 Titel-Einzelpaare + 232
  CD-D5-Zielentscheide). 1.263 CD-D4/CD-D3-Schlüssel bleiben dauerhaft
  regelkonform ausgeschlossen.

## 13. Technische Tests (vier komplementäre Prüfebenen)

1. **Unit-/Regressionstests:** 820 Tests offline (SQLite/synthetisch, ohne
   DB/Netzwerk), einschließlich **Guard-Tests** (Lader-freies CARE_SITE,
   Dedup-freie Module, kein `read_only_scope` im Write-Pfad, Signaturfeld-
   Konstanz, Spaltenvertrags-Treue, Flags-Kombinationen). Historie: 459 →
   807 → 820.
2. **Integrationstests:** Parent-first-Kette gegen In-Memory-SQLite mit
   echten Guard-Runnern; 15 opt-in PostgreSQL-Integrationstests (Person-Loader
   11, Single-Patient-Write 4) in automatisch erzeugten Wegwerf-Schemas gegen
   eine isolierte DB — gegen den Data-Lake prinzipbedingt nie ausführbar.
3. **Projektinterne Source-to-Target-Validierung:** `validate_single_patient_omop`
   (Quelle→Ziel: Abgeleitetheit, Parent-Referenzen, CD-D13-Grandfathering,
   Blocklisten, Spaltenverträge) — 100/100 Exit 0 im Docker-Lauf; plus
   Readiness-/Benchmark-/Analyse-Runner (aggregate-only).
4. **Unabhängiger OHDSI-DQD-Gegencheck:** dasselbe Regelwerk-Vokabular-,
   Concept- und Plausibilitätsblick **auf dieselben Zeilen** — komplementär
   und widerspruchsfrei zum projektinternen Validator (Abschnitt 10).

Die Ebenen ergänzen sich: die Tests beweisen **Regeltreue des Codes**, der
interne Validator **Korrektheit der Daten für diese Quelle**, das DQD
**Modellkonformität nach OHDSI-Sicht**; keine Ebene ersetzt eine andere.

## 14. Ergebnisse und Diskussion

* Der ETL-Kern ist für den freigegebenen Scope **funktional und
  qualitätsgesichert** (Abschnitte 9–13); die Architektur erzwingt
  Freigabedisziplin mechanisch (Guard-Tests + Registry + Gates), nicht
  prozessual.
* Die drei DQD-Befunde sind **keine** Übersetzungsfehler; keiner davon wurde
  (und keiner darf ohne Inhaberentscheidung) durch Daten- oder Contract-
  Änderungen „behoben" werden.
* Die CONDITION-Coverage-Lücke ist **kein** technischer Rückstand, sondern
  dokumentierte Fachhaltung: 69 % der Lücke sind Option-A-geschlossene
  Domänen-Fragen, 27 % warten auf Einzelpaar-Freigaben (Titel-Gate + CD-D5),
  2,8 % Versionssperre, 1,5 % Datumsdisziplin.
  Rechengrößen sind in Abschnitt 12 vollständig offengelegt.
* Wiederholbarkeit: alle Messungen sind Skript-basiert reproduzierbar;
  Standalone-Zahlen in Dokumenten ersetzen nicht die Kommandoausgabe.

## 15. Einschränkungen (vollständig)

1. **Teil-CDM:** 23 CDM-Tabellen fehlen → Era-, Observation-Period-, DEATH-
   und Querschnitt-Aussagen sind nicht getroffen (DQD: 81,8 % Checks
   unrunnable).
2. **Vokabular nur als Subset** (u. a. 32020-Artefakt, `cdm_version_concept_id`
   0 mangels CDM-5.4-Concept-Eintrag).
3. **Testkohorte 100 Patienten** (2020-Entlassungen), isolierte Kopie —
   keine Populationsaussage; CARE_SITE-Snapshot-Drift von 9 Zeilen
   dokumentiert.
4. **Noch nicht freigegebene Visit-Kategorien:** lid 10/12/13 (D2),
   Detail-Ausweitung über Entscheidung-A-Scope hinaus; VISIT-953-Pending-Analyse
   (`docs/visit_scope_quality_50_patients.md`) zeigt als einzigen sofortigen
   Hebel 81 lid-13-Fälle.
5. **CD-D4-Ausschlüsse** (1.236) und **fehlende Condition-Mappings** (232)
   bleiben bis Fachentscheidung geschlossen; **Vokabular-Versionssperren**
   (10, 20, 21–30; v23 per-Paar).
6. **Begrenzte Testabdeckung:** große Beladung nie getestet und nicht
   beabsichtigt; Bulk-Import existiert bewusst nicht.
7. **Zwei dokumentierte Provenanz-Findings** an Vorlaufzeilen von Patient
   478695 (`docs/provenance_single_patient_findings.md`) und die geklärte,
   aber nicht rekonstruierbare Zielvorlaufzeile 10518 (D7) bleiben als
   offene Betreiberfragen notiert — ohne Datenänderung.

## 16. Verbesserungspotenzial (priorisiert, keine neuen Entscheidungen)

**A. Bereits erreicht:** Fünf-Tabellen-Ein-Patienten-Pfad real bewiesen;
100-Patienten-Integration, DQD-Runde, Table-Audit, Vollständig-Zählung der
Condition-Lücke; 820 Tests.
**B. Technisch validiert, fachlich offen (Inhaber-Queue D1–D8):**
D1 v23-Paarpaket (Owner zeichnet selbst; +50 in dieser Kohorte),
D2 lid-13-Entscheidung (81 sofort + Populationswirkung), D3 Offenfall-
Scopestatement, D4 CD-D5-Zielentscheide (232), Titel-Gate-Einzelpaare (246),
D5 closing ids 10/20, D6 Dagger-Strip-Erwägung, D7 Betreiberfragen
(10518-Schreiber, 32020-Vokabelstatus, 0-vs-NULL-Contract), D8 Commits nur
auf Inhaberweisung.
**C. Zukünftige Erweiterungen (jeweils eigene Scope-Entscheidung nötig):**
Rest-CDM-Tabellen (OBSERVATION u. a. — Option A archivid), DEATH, Era-Tabellen,
ggf. Multi-Thread-/Bulk-Leistungspfad erst nach neuem Owner-Auftrag.
Rechenisches Freigabe-Potenzial der Condition-Coverage: +528 → max. 78,5 %;
**kein** Wert darunter ist ohne Signatur erreichbar.

## 17. Fazit

Zum Jahresabschluss 2026 steht ein **konservativ abgesichertes, vollständig
dokumentiertes und durchgängig freigabe-getriebenes ETL**, das seinen
freigegebenen Scope nachweislich fehlerfrei (0 ETL-Fehler-Befunde in Audit
und DQD-Auflösung, 100/100 Validator) und reproduzierbar abbildet. Die
verbleibende Coverage-Lücke ist kein technisches Defizit, sondern der
sichtbar gemachte Stand der **noch ausstehenden fachlichen Entscheidungen**.
Das Projekt wird hiermit für 2026 vorläufig abgeschlossen; die Übergabe an
2027 besteht aus der unveränderten Entscheidungsqueue D1–D8 und den in
Abschnitt 18 genannten Dossiers.

## 18. Quellen und Projektreferenzen

Alle Angaben entstammen den Repo-Dossiers (Stand 30.12.2026); Diagramm-
Quellenangaben beziehen sich darauf.

1. `AGENTS.md` (Projektregeln, Architektur, Table-Status-Absatz)
2. `docs/etl_progress.md` (laufendes Protokoll, 1.–62. Schritt)
3. `docs/README_technical.md` · `docs/roadmap_6_tables.md` (Plan, nicht Evidenz)
4. `docs/docker_real_data_integration_test.md` (50-Patienten-Test, 29.12.)
5. `docs/docker_100_patients_2020_report.md` (Integrationslauf, Zahlen §9)
6. `docs/omop_dqd_100_patients_report.md` (§10; DQD-Konfiguration und Befunde)
7. `docs/omop_table_level_quality_audit.md` (§11)
8. `docs/condition_coverage_full_cohort_analysis.md` (§12; Vollständig-Zählung)
9. `docs/condition_coverage_2020_analysis.md` · `docs/z_code_domain_routing_review.md`
   (§8 Option-A-Entscheidung)
10. `docs/condition_concept_approval_record.md` (signierte CD-Regeln §8/§14/§24)
11. `docs/icd10gm_version23_approval_review.md` (+ §11 Inhaberentscheidung
    Option B) · `docs/condition_mapping_quality_analysis`-Dossier (50-Patienten)
12. `docs/quality_round_next_decisions.md` (D1–D8)
13. `docs/visit_scope_quality_50_patients.md` · `docs/visit_lid13_mapping_review.md`
14. `docs/condition_mapping_improvement_review.md` ·
    `docs/visit_occurrence_concept_approval_record.md` ·
    `docs/visit_detail_concept_approval_record.md` (Entscheidung A) ·
    `docs/care_site_mapping_approval_record.md` (CS-D1…D9)
15. `docs/provenance_single_patient_findings.md` (Dokumentation ohne Folgen)
16. Teststände: Kommandoausgaben `python -m pytest tests` /
    `python -m unittest discover -s tests` (820 passed, 15 skipped)

Diagramme: `docs/figures/fig00 … fig14` (SVG + PNG), jeweils mit Quellenan-
gabe im Bild.
