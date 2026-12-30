# OHDSI Data Quality Dashboard: 100-Patienten-Test-CDM (DQD-Bericht)

Stand 30.12.2026 (neunundfünfzigster Schritt). Reine Messtdokumentation —
**keine** Freigabe, **keine** Registry- oder Mapping-Änderung, **keine**
Datenänderung an einer Produktiv-Datenbank, **keine** Commits.

## 1. Zweck und Werkzeugstand

Erstmals läuft das offizielle **OHDSI Data Quality Dashboard (DQD)** über die
isolierte Test-CDM des 100-Patienten-Docker-Laufs
(`docs/docker_100_patients_2020_report.md`; Container
`omop-etl-2020-test-pg`, Port 55434, DB `omop_etl_2020`, Schemas `orbis` /
`dev_omop`). Ziel war die kompatible Anwendung des offiziellen OHDSI-Werkzeugs
(Phase 1 Kompatibilitätsmatrix, Phase 2 Testplan, Phase 3 Ausführung, Phase 4
dieser Bericht) — nicht die Ersetzung des projekt-eigenen Validators.

Gemessene Werkzeugstände (portable Installation im Benutzerprofil, keine
Systeminstallation, keine Admin-Rechte):

| Komponente | gemessene Version |
| --- | --- |
| DataQualityDashboard (CRAN) | 2.9.1 |
| DatabaseConnector (CRAN) | 8.0.0 |
| R | 4.6.1 (`%LOCALAPPDATA%\opencode_tools\R-4.6.1`) |
| Java | Amazon Corretto 21.0.13 (ZIP, `%LOCALAPPDATA%\opencode_tools\java`) |
| PostgreSQL-JDBC | 42.7.3 (`downloadJdbcDrivers`, Oracle/PG-Download) |
| Zieldatenbank | PostgreSQL 17.4 im Container (CDM-Kopie von `dev_omop`) |

Ausführung: `executeDqChecks(..., cdmDatabaseSchema='dev_omop',
resultsDatabaseSchema='dqd_results', cdmVersion='5.4', numThreads=1,
writeToTable=TRUE)`; Vokabular Tabellen bleiben per DQD-Default ausgeschlossen;
Check-Levels TABLE/FIELD/CONCEPT, alle Severity-Stufen. Laufzeit: **161 s**,
Ergebnisse zusätzlich als JSON und in `dqd_results.dqdashboard_results`
(2.384 Zeilen).

## 2. Isolation und Schreibrechte (Phase 2, vor der Ausführung bestätigt)

* Verbindung **nur** zur Container-DB (`127.0.0.1:55434`, Wache im
  Präparationsskript: DB-Name `omop_etl_2020` + Server-Adresse im
  Container-/Loopback-Bereich; Abbruch sonst). Der Datalake (`.env`) wurde für
  diesen Schritt **nie** verbunden.
* Geplante, abgestimmte Schreibvorgänge **ausschließlich im Container**:
  1. `dev_omop.cdm_source` als Tabelle neu angelegt und mit genau **einer**
     Metadatenzeile gefüllt (Quelle/Inhaber/Etl-Referat, Version `5.4`,
     entnommenes `vocabulary_version` der Vokabelzeile `None`: gemessen
     `v5.0 29-AUG-26`; `cdm_version_concept_id` 0, weil das installierte
     Concept-Subset den CDM-5.4-Concept-Eintrag nicht enthält). Ohne diese
     Zeile verweigert DQD die Ausführung; sie enthält keine Patientendaten.
  2. Schema `dqd_results` (`AUTHORIZATION etl_test`) als exklusiver
     Ergebnis-Ablageort des DQD; Lese-/Schreibrecht gemessen bestätigt.
* OMOP-Quellschema `dev_omop` wurde vom DQD ausschließlich gelesen; der DQD
  schreibt seine Ergebnisse nur nach `dqd_results`.
* Kein Patientenbezug in diesem Bericht: ausschließlich Prüfzahlen und
  Concept-Metadaten. Teardown wie bisher: `docker rm -f omop-etl-2020-test-pg`
  (kein Volume; Vorbereitung und Ergebnisse sterben mit dem Container).

## 3. Kompatibilitätsmatrix (CDM 5.4-Katalog, gemessen)

* DQD-Katalog CDM v5.4: 2.384 ausgeführte Prüfdefinitionen (27 Check-Typen;
  39 Tabellen-, 432 Feld-, 527 Concept-Ebenen-Einträge in den CSV-Katalogen).
* Installierte Tabellen in `dev_omop`: 13 (5 Domänentabellen + `care_site`,
  `location`, `provider`, 6 Vokabeltabellen). **26 Tabellen fehlen**
  (`cdm_source` inzwischen angelegt; `concept_ancestor` und `concept_synonym`
  bleiben fehlen, werden aber als Vokabeltabelle per Default ausgeschlossen).
* **Keine** Feld-/Spaltenlücken: alle von DQD referenzierten Felder der fünf
  Domänentabellen sind vorhanden (PERSON 18, VISIT_OCCURRENCE 17,
  VISIT_DETAIL 19, CONDITION_OCCURRENCE 16, CARE_SITE 6).

## 4. Ergebnisübersicht

| Klasse | Anzahl | Bedeutung |
| --- | ---:| --- |
| ausgeführte Checks bestanden | **409** | wirklich geprüft und bestanden |
| fehlgeschlagen | **26** | davon 23 × `cdmTable` auf fehlenden Tabellen, **3 reale Befunde** (§5) |
| nicht anwendbar (N/A) | 588 | Checks gegen fehlende Tabellen/Abhängigkeiten |
| Fehler (Tabelle/Dependency fehlt) | 1.361 | z. B. `DEATH`- und `OBSERVATION_PERIOD`-Abhängigkeiten, `CONCEPT_ANCESTOR` für Descendant-Checks |
| **Summe** | **2.384** | DQD-Overview: 98,91 % „not failed“, `countOverallFailed` 26 |

Davon ausführbar (409 + 26) = 435 Checks; 1.949 Checks (81,8 %) sind durch den
fehlenden Tabellenumfang nicht ausführbar — das ist die **wesentliche
Grenze** dieser DQD-Runde, kein Datenbefund.

Hervorzuheben: **Plausibilität 0 Fehler** — von 813 Plausibilitäts-Checks
(Datumslogik inkl. `plausibleAfterBirth`/`StartBeforeEnd`/`DuringLife`-Reste,
Geschlecht-Checks) sind alle ausführbaren bestanden; die Datums- und
Geschlechtsdisziplin der Pipeline besteht damit das offizielle OHDSI-Gegentest.
PERSON, VISIT_DETAIL, CARE_SITE, LOCATION und PROVIDER haben **keinen**
einzigen Fehlschlag.

## 5. Die drei realen Befunde (analytisch aufgelöst)

### 5.1 CONDITION_OCCURRENCE `isStandardValidConcept` — 4.092/4.092 (100 %)

Betroffen ist **nicht** `condition_concept_id` (alle 4.092 Ziel-Concepts sind
Standard `S`, gültig, Domäne Condition — nachgemessen), sondern
`condition_type_concept_id`: alle Zeilen tragen einfarbig **32020**
(„EHR encounter diagnosis“, Vokabular `Condition Type`, Domain
`Type Concept`; CD-D7: Status-Concept bleibt NULL, Type-Concept 32020
freigegeben). Im **installierten Vokabular-Subset** trägt die Concept-Zeile
32020 jedoch `standard_concept = NULL` (gültig, nicht invalidiert — gemessen).
DQD verlangt `standard_concept = 'S'` und verwirft damit ausnahmslos jede
Zeile. Im offiziellen Athena-/OMOP-Vokabular ist 32020 ein Standard-Concept;
die NULL-Markierung ist daher ein **Artefakt der installierten Subset-Kopie**
bzw. des dortigen Vokabularstands, kein Übersetzungsfehler der Zuordnung.
Einordnung: **Vokabular-Installationsbefund**, keine Regel- oder Datenänderung
durch den Agenten; eine Nachprüfung/erneute Vokabular-Einspielung von
`Condition Type` ist eine Betreiber-/Inhaber-Entscheidung (berihrt auch die
gepinnten Approvals nicht, die an den installierten Strings hängen — eine
Vokabular-Auffrischung würde diese Pins brechen lassen und ist ausdrücklich
nicht empfohlen worden).

### 5.2/5.3 VISIT_OCCURRENCE `standardConceptRecordCompleteness` —
`admitted_from_concept_id` und `discharged_to_concept_id`, je 747/747 (100 %)

DQD wertet ein concept_id = 0 in nicht-obligatorischen Feldern als
Unvollständigkeit (Nenner: Konzept oder Source-Value nicht NULL). Gemessen:
alle 747 Besuche tragen dort **0** (nie NULL), `*_source_value` durchgehend
NULL — die Spalten werden also vertragsgemäß mit 0 gefüllt, obwohl keine
Quelle existiert. Das ist die bewusste Vertragsentscheidung des Projekts
(„unmapped → 0 oder null mit Status PENDING_REVIEW“), hier in der Variante 0.
Einordnung: **Design-/Politikdifferenz** zwischen CDM-Vertragspraxis des
Projekts und DQD-Komplettzahl-Metrik; eine Umstellung auf NULL wäre eine
Vertragsänderung (Column contract, 17 Spalten) und steht dem Agenten nicht zu.

### Abgrenzung

Alle übrigen 23 Fehlschläge sind `cdmTable`-Prüfungen der 23 nicht
installierten Tabellen (Rechenkette: 26 fehlende − `cdm_source` (angelegt) −
`concept_ancestor`/`concept_synonym` (Vokabular-Default-Ausschluss)). Die 26
Fehler-Checks gegen **vorhandene** Tabellen sind Abhängigkeitsfehler:
`plausibleDuringLife`/`plausibleBeforeDeath` (brauchen `DEATH`) und
`plausibleGenderUseDescendants` ×2 (braucht `CONCEPT_ANCESTOR`).

## 6. Vergleich mit dem projekt-eigenen Validator

`validate_single_patient_omop.py` prüft je Patient **Quelle → Ziel**:
Abgeleitetheit der Felder, Parent-Referenzen, CD-D13-Grandfathering,
Blocklisten-Wiederauftauchen, Spaltenverträge; er meldete für diese Kohorte
100/100 Exit 0. Das DQD prüft dieselben Zeilen gegeneinander das **OMOP-Regelwerk
und die installierte Vokabular** (Concept-Standardität/-Gültigkeit/-Domäne,
Feldvollständigkeit nach OHDSI-Metrik, Plausibilitätsfenster). Die Blickwinkel
sind komplementär und **widerspruchsfrei**: keiner der drei DQD-Befunde
widerspricht einem Validator-Befund; der DQD liefert zwei Politik-Befunde
(§5.2/§5.3) und einen Vokabular-Installationsbefund (§5.1), die der Validator
per Design nicht sieht. Ein DQD-Ersatz des Validators (oder umgekehrt) ist
damit nicht begründet.

## 7. Grenzen dieser Runde

1. 23 fehlende Tabellen ⇒ 1.949 Checks nicht ausführbar; Era-, Observation-
   Period-, Death- und Cross-Domain-Aussagen sind **nicht** getroffen.
2. Vokabular nur als Subset (u. a. §5.1; `cdm_version_concept_id` 0 mangels
   CDM-5.4-Concept-Eintrag; `vocabulary_version` der Subset-Zeile `None` =
   `v5.0 29-AUG-26`, nicht das reale ICD10GM-2026-Label des Datalake-Imports).
3. Kohorte = 100 Patientinnen/Patienten mit 2020-Entlassung, deterministisch,
   isolierte Kopie; keine Population-Aussage.
4. `cdm_source` und `dqd_results` wurden als vorbereitende Planungsschritte im
   Container angelegt (Owner-freigegebener Pfad, §2); sie sind Teil der
   Container-Kopie, nicht des Repo-Zielschemas `dev_omop` — das reale
   `dev_omop` erhielt **keine** dieser Änderungen.

## 8. Sicherheit

Kein Schreibzugriff auf ORBIS/quellseitige Schemata; kein Schreibzugriff auf
das reale `dev_omop` des Datalakes; keine Mapping-, Registry-, Dossier- oder
Freige-Änderung; keine neuen Approvals; keine Signaturen; keine Commits
(Inhaber-Entscheidung D8); keine Patientenkennungen, Quellcodes oder
Zeilenwerte in Logs oder diesem Bericht (nur Concept-Metadaten und
Prüfzahlen). Repo-Effekt dieses Schritts: ausschließlich diese Dokumentation
plus Verweise in `docs/etl_progress.md` und `AGENTS.md`.
