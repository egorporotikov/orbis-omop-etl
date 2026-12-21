ORBIS to OMOP CDM v5.4 ETL
Projektübersicht
Dieses Projekt entwickelt eine modulare ETL-Pipeline (Extract, Transform, Load) zur Übertragung klinischer Daten aus dem Krankenhausinformationssystem ORBIS in das OMOP Common Data Model (CDM) Version 5.4.

Ziel ist die standardisierte, nachvollziehbare und wiederverwendbare Transformation klinischer Daten für Forschungs- und Analysezwecke.

Die Entwicklung erfolgt im Rahmen eines Praxissemesters.

Architektur
Die ETL-Architektur besteht aus drei unabhängigen Pipelines und einer gemeinsamen Mapping-Infrastruktur.

ORBIS PostgreSQL | v Extract | v Transform | +-- ORBIS Catalog Resolver +-- LocalMappingRegistry +-- OHDSI Vocabulary Engine | v Data Quality Validation | v OMOP CDM v5.4 | +-- PERSON +-- VISIT_OCCURRENCE +-- VISIT_DETAIL

ETL-Pipelines
PERSON
Transformation von ORBIS-Patientendaten in die OMOP-Tabelle PERSON.

Implementierte Funktionen:

PostgreSQL-Extraktion
Transformation aller 18 OMOP-Spalten
Gender Mapping
Vocabulary Validation
Data Quality Reporting
Batch Processing
Idempotent Loading
Status: Erfolgreicher End-to-End-Einzeltest mit echten ORBIS-Daten.

VISIT_OCCURRENCE
Transformation von ORBIS-Fällen in die OMOP-Tabelle VISIT_OCCURRENCE.

Implementierte Funktionen:

PostgreSQL-Extraktion
Transformation aller 17 OMOP-Spalten
Stationäre und ambulante Klassifikation
Validierung der PERSON-Referenzen
PostgreSQL Loading
Duplikaterkennung
Status: Erfolgreicher End-to-End-Einzeltest.

Die zentrale Mapping-Integration befindet sich noch in der Validierungsphase.

VISIT_DETAIL
Transformation von ORBIS-Aufenthaltsintervallen in die OMOP-Tabelle VISIT_DETAIL.

Implementierte Funktionen:

Experimentelle PostgreSQL-Extraktion
Transformation aller 19 OMOP-Spalten
Parent VISIT Validation
PERSON-Referenzprüfung
Zeitliche Intervallvalidierung
Data Quality Reporting
Status: Experimenteller Prototyp implementiert.

Das klinische Concept Mapping und der PostgreSQL Loader stehen noch aus.

Shared Mapping Engine
Das Projekt verwendet eine gemeinsame Terminologie-Infrastruktur zur Verarbeitung von ORBIS-Katalogen und OMOP Concepts.

Komponenten:

ORBIS Catalog Resolver
LocalMappingRegistry
ConceptLookup
VocabularyRepository
ConceptMapper
Unterstützte Funktionen:

ORBIS-Katalogauflösung
OMOP Concept Lookup
Standard Concept Validation
Maps-to-Beziehungen
Erkennung mehrdeutiger Mappings
Batch Lookup und Caching
Mapping-Provenienz und Freigabestatus
Unbestätigte klinische Mappings werden nicht automatisch freigegeben.

Qualitätssicherung
Die Pipelines verwenden:

Synthetische Unit Tests
Data Quality Checks
Vocabulary Validation
Referenzintegritätsprüfungen
Dry-run-Modus
Idempotente Ladeverfahren
Letzter dokumentierter Teststand:

134 Tests erfolgreich bestanden.

Vollständige produktive Integrationstests stehen noch aus.

Technologien
Python
PostgreSQL
SQLAlchemy
psycopg
pandas
OHDSI Standardized Vocabularies
OMOP CDM v5.4
Git
Installation und Tests
Abhängigkeiten installieren:

python -m pip install -r requirements-dev.txt
Unit Tests ausführen:

python -m unittest discover -s tests -v
Dokumentation
Ausführliche technische Informationen:

Technische Dokumentation
VISIT Mapping Specification
Aktueller Entwicklungsstand
 PERSON Pipeline implementiert
 PERSON Single-Record Load getestet
 VISIT_OCCURRENCE Pipeline implementiert
 VISIT_OCCURRENCE Single-Record Load getestet
 Shared Vocabulary Engine implementiert
 ORBIS Catalog Resolver implementiert
 VISIT_DETAIL Prototyp implementiert
 Automatische Katalogbindung abschließend validieren
 VISIT Mapping fachlich freigeben
 VISIT_DETAIL Concept Mapping abschließen
 VISIT_DETAIL Freigabe durch eine benannte Prüferperson
 Vollständige Integrationstests durchführen
Datenschutz
Das Repository enthält keine echten Patientendaten, Zugangsdaten oder produktiven Datenbankexporte.

# ORBIS → OMOP CDM v5.4

Dieses Projekt entwickelt ETL-Pipelines zur kontrollierten Überführung von
ORBIS-Daten in das OMOP Common Data Model (CDM) Version 5.4. Ziel sind
nachvollziehbare, prüfbare und schrittweise erweiterbare Datenflüsse mit
expliziter Datenqualitätsprüfung und ohne automatische Annahmen bei
ungeklärten klinischen Zuordnungen.

## Projektziele und Architektur

PERSON, VISIT_OCCURRENCE und VISIT_DETAIL sind getrennte, tabellenspezifische
Pipelines. Sie folgen jeweils eigenen Extraktions-, Transformations-,
Validierungs- und Ladeabläufen. Gemeinsame Infrastruktur – insbesondere
Datenbankzugriff, Vocabulary-Auflösung und Datenqualitätsauswertung – wird
wiederverwendet, ohne die fachlichen Pipelines zusammenzuführen.

## PERSON

Die PERSON-Pipeline extrahiert und transformiert ORBIS-Personendaten in das
18-spaltige OMOP-Zielformat. Sie umfasst unter anderem Geschlechtszuordnung,
Geburtsdatums- und ID-Prüfungen sowie Datenqualitätsberichte. CSV-Verarbeitung
ist datenbankfrei; für die PostgreSQL-Verarbeitung sind getrennte
Dry-Run- und kontrollierte Ladepfade vorhanden.

## VISIT_OCCURRENCE

Die Pipeline verarbeitet abgeschlossene ORBIS-Fälle (`falltyp = 2`) in das
17-spaltige OMOP-Zielformat. Sie aggregiert Statuswerte je Fall, prüft
Referenzen und Datenqualität und lässt nicht klassifizierbare Fälle offen,
statt eine Zuordnung zu erfinden. Die technische Statusklassifikation ist
implementiert; ihre fachliche Freigabe und Quellenbindung sind davon getrennt
zu beurteilen.

Die Concept-Zuordnung ist freigegeben: `docs/visit_occurrence_concept_approval_record.md`
(`VO-APPR-2026-12-21`, `Egor Porotikov`, 21.12.2026) genehmigt Katalog 85656
lid 11 -> 9201 Inpatient Visit, lid 1 -> 9202 Outpatient Visit und das
Provenance-Konzept 32817. Die Concepts kommen ausschließlich aus der Mapping
Registry (`--mapping-mode approved`, Standard), nicht mehr aus dem Transform;
ohne aufgelöste Freigabe wird kein Concept gesetzt und der Pfad verweigert.
Nicht freigegebene Statuscodes (0, 9, 10, 12, 13, 20, 25) bleiben
`pending_classification` und werden nie geladen; gemessen betrifft das 62.538 von 1.675.821
abgeschlossenen Fällen (3,73 %). Für den freigegebenen Umfang ist die Pipeline technisch
abgeschlossen; ein Load wurde dafür noch nie ausgeführt.

## VISIT_DETAIL

VISIT_DETAIL befindet sich im experimentellen Prototypstadium. Extraktion,
Transformation und Prüfungen zu übergeordneten Visits und Personen sind
vorhanden; die Ausgabe bildet 19 OMOP-Spalten ab. Ein Loader
(`load/visit_detail_load.py`) existiert, ist aber ausschließlich synthetisch
verifiziert und nie gegen `dev_omop` ausgeführt worden. Das Concept-Paar
9201 / 32817 ist freigegeben: Entscheidung A des Dossiers
`docs/visit_detail_concept_approval_record.md`, unterzeichnet am 21.12.2026,
gebunden auf den Umfang normaler stationärer Aufenthalte. `--mapping-mode
approved` löst es aus der Registry auf; writes bleiben weiterhin durch die
Guards gesperrt und die kontrollierte Einzelbeladung ist noch nie ausgeführt
worden.

## CARE_SITE

CARE_SITE ist ein **Identitätsmapping**, kein terminologisches Mapping: `care_site_id` =
`orgaebene.oebeneid`, `care_site_name` = `oebenename`, `care_site_source_value` = `oebenekurz`.
Die Reconciliation ist sauber (478 von 482 besuchten Orga-Einheiten aligniert, 0 fehlen, 0 Duplikate,
0 verwaiste Zielzeilen); die 4 fehlenden sind negative Platzhalter-IDs. Die bestehenden 9.838
CARE_SITE-IDs sind unverändert und wurden nicht neu geladen. Die Konfiguration liegt zentral in
`mappings/care_site_mapping.json`; die Level-Regeln für `care_site_id` kommen daraus.
**CS-D2 (2026-12-21)** füllt `care_site_id` nach `station_then_department`: im Pipeline-Scope
(movementtype 157114 AND staytypeid 11) erhalten 6.402.496 von 6.402.841 Besuchszeilen (99,9946 %)
eine Referenz, 345 bleiben null, und alle 157 benutzten Einheiten existieren in `dev_omop.care_site`
(0 Fälle, die der Loader ablehnen würde). **CS-D1 (2026-12-21)** legt `place_of_service_concept_id` auf
die CDM-Sentinel **0** („not mapped") fest – ein formaler Beschluss ohne klinische Bedeutung, kein
terminologisches Mapping; das `Place of Service`-Vocabulary ist weiterhin nicht installiert und Katalog
44133 (deckt alle 20 `orgatype`-Werte) hat im Quellsystem keine Labels, weshalb keine Konzepte angewandt
werden. Alle neun Entscheidungen **CS-D1 … CS-D9** sind am 21.12.2026 von **Egor Porotikov** entschieden und
als elektronische Protokolle im Dossier (§8) und in `decision_register` der Konfiguration recorded.
**CS-D9 (2026-12-21)** füllt zusätzlich `visit_occurrence.care_site_id` mit der **ersten gültigen Station
des Falls**: alle Aufenthalte des Falls (`fall_aufenthalt` über `fallid`), sortiert nach `beginn` (ohne
`beginn` zuletzt) und bei Gleichstand nach `fallaufenthaltid`; erste `oebeneid_station`, die positiv,
32-Bit-ganzzahlig **und** in `dev_omop.care_site` installiert ist; sonst NULL (kein Abteilungs-Fallback,
kein Concept). Von 1.675.821 abgeschlossenen Fällen erhalten 1.675.683 (99,9918 %) eine Station, 138
bleiben null; 0 positive Stations-IDs fehlen im Ziel. Die Regel liegt zentral in
`visit_occurrence_unit_rule` derselben Konfiguration.
CARE_SITE gilt damit für das geprüfte **Identitätsmapping als technisch abgeschlossen** (Dossier §10):
Negative Platzhalter bleiben NULL und sind eine eigene DQ-Ursache, historische und `(INAKTIV)`-Einheiten
dürfen bei verifizierter Identität referenziert werden, `location_id` bleibt NULL (LOCATION ist ein
eigenes Projekt), die fehlende `organization_id` ist dokumentierte Schemaabweichung ohne DDL, es gibt
bewusst keinen CARE_SITE-Loader (die Reconciliation bleibt Pflichtprüfung), und das UPDATE von NULL auf
Concept 0 ist **nur vorbereitet** (`execution_authorised: false`) und wurde nicht ausgeführt.
Die Bindung gilt ausschließlich für diese CARE_SITE-Entscheidungen: **keine** der 20
`orgatype`-Zuordnungen ist freigegeben, die Katalogbindung bleibt `pending`, `approval.status` bleibt
`pending`, keine bestehende `care_site_id` wurde geändert und kein anderer Approval-Status wurde
berührt. Offen bleiben ausdrücklich die terminologische Klassifikation, `place_of_service_source_value`,
LOCATION und die CS-D8-Ausführung.

## Gemeinsame ORBIS/OMOP Mapping Engine

Gemeinsame Services lösen ORBIS-Katalogwerte und OMOP-Konzepte über
feldspezifische, explizit geprüfte Zuordnungen auf. Die Auflösung nutzt
exakte Schlüssel und validiert Zielkonzepte gegen das installierte Vocabulary.
Mehrdeutige, ungültige oder noch nicht freigegebene Zuordnungen bleiben
entsprechend markiert; Katalogtexte allein erzeugen keine klinischen Mappings.
Datenbankabfragen für Kataloge und Vocabulary sind lesend.

## Projektstatus (Stand 21.12.2026, technischer Abschluss)

| Domäne | Status | Grundlage |
| --- | --- | --- |
| **PERSON** | umgesetzt, real einfach geladen und geprüft | 18-Spalten-Vertrag, Gender-Mappings freigegeben, Zielbestand 1.640.270 Personen; `sex`-Katalogbindung bleibt bewusst `pending` |
| **VISIT_OCCURRENCE** | **technisch abgeschlossen** (freigegebene Statuscodes + CS-D9) | 11→9201, 1→9202, Typ 32817 aus der Registry; `care_site_id` = erste gültige Station des Falls; 99,9918 % der 1.675.821 abgeschlossenen Fälle mit Station |
| **VISIT_DETAIL** | Prototyp, fachlich freigegeben (Entscheidung A), Beladung offen | 19-Spalten-Vertrag, Paar 9201/32817 umfanggebunden, `care_site_id` nach `station_then_department`; Loader nur synthetisch verifiziert |
| **CARE_SITE** | **technisch abgeschlossen** (Identitätsmapping), terminologisch offen | Ziel identitätsgleich mit `orgaebene` (9.838 Zeilen), CS-D1 … CS-D9 recorded, **CS-D9 validiert**, bewusst kein Loader |
| **CONDITION_OCCURRENCE** | Phase 2.1: **read-only ausgeleuchtet**, Entscheidungsvorlage liegt vor, keine Implementierung | Diagnosekette `diagnosen`/`fall_diagnosen`/`fall_diag_arten`; von 29,67 Mio aktiven Klassifizierungen haben 78,84 % ein eindeutiges Standard-Ziel, 2,28 % sind mehrdeutig, 17,11 % ohne gültiges Condition-Concept; `run_condition_occurrence_readiness.py` (read-only); CD-D1 … CD-D12 als zwölf bestätigbare Regeln in `docs/condition_concept_approval_record.md` §8, Nachweis in `tests/` (§9), Ankreuztabelle §10 |

Tests am 21.12.2026: **527 bestanden** (11 Opt-in-PostgreSQL-Tests skipped). Geprüft wurde rein lesend;
es gab keine Datenbank-Writes, keine Bulk-Loads und keine Commits. Offene Punkte:
`place_of_service_concept_id` ist in allen 9.838 Zeilen NULL (CS-D8 braucht eine Schreibautorisation),
die `orgatype`-Klassifikation ist ungenehmigt, LOCATION ist ein eigenes Projekt, und die Herkunft der
einen bestehenden `dev_omop.visit_detail`-Zeile (10518) ist ungeklärt. Prüfprotokoll:
`docs/care_site_mapping_approval_record.md` §11. Der folgende Abschnitt ist der ältere Stand und wird
von dieser Tabelle ersetzt.

## Entwicklungs- und Verifikationsstand

Der folgende Stand ist im Fortschrittsbericht vom **15.12.2026** dokumentiert;
er wurde bei dieser README-Änderung nicht erneut gegen PostgreSQL geprüft:

- **Implementiert:** PERSON und VISIT_OCCURRENCE sind bis zu Transformation,
  Validierung und kontrolliertem Laden umgesetzt. VISIT_DETAIL ist ein
  Prototyp; ein Loader existiert, ist aber ausschließlich synthetisch verifiziert
  und wurde nie gegen `dev_omop` ausgeführt.
- **Synthetische Tests:** Die aktuelle Unit-Test-Baseline umfasst **459 bestandene
   Tests** (Stand 21.12.2026, `python -m pytest tests`; zuletzt 420 vor CS-D9, 411 mit der
   CARE_SITE-Zentralisierung, 372 vor der VISIT_OCCURRENCE-Registry-Anbindung).
   Die Vergleichszahlen der Falltyp-Regelvorschläge stammen
  aus synthetischen Fixtures; die beiden `--mapping-shadow`-Läufe der
  VISIT-Runner sind dagegen read-only Messungen an den echten Schemas, jeweils
  nur als Aggregat berichtet.
- **Reale PostgreSQL-Einzelbeladungen:** Der Fortschrittsbericht dokumentiert
  je einen erfolgreich geladenen und geprüften Datensatz für PERSON und
  VISIT_OCCURRENCE. Das belegt weder einen vollständigen Produktionslauf noch
  eine produktionsweite Beladung.
- **Fachliche Freigaben ausstehend:** Die Quellenbindung von
  `fall_status.fallstatus` an Katalog 85656 ist bestätigt, die klinische Freigabe
  der VISIT_OCCURRENCE-Zuordnungen sowie die VISIT_DETAIL-Konzepte und
  Detailregeln sind offen. Implementiertes Verhalten ist
  nicht automatisch fachlich freigegeben.
- **Produktionsintegrationstests fehlen:** Ein vollständiger Produktionslauf
  und Integrationstests für alle drei Pipelines sind nicht dokumentiert.
  Vorhandene optionale PostgreSQL-Integrationstests für den PERSON-Loader
  ersetzen diese nicht.

## Technologien

Python, pandas, SQLAlchemy 2.x, psycopg 3, PostgreSQL, PyYAML, pytest und
`unittest`.

## Installation und Tests

Aus dem Repository-Verzeichnis:

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

Die CSV-Pipelines benötigen keine Datenbankverbindung. PostgreSQL-Läufe
verwenden die vorhandene `.env`-Konfiguration; Zugangsdaten gehören nicht ins
Repository. PostgreSQL-Integrationstests sind opt-in und dürfen nur gegen eine
dafür vorgesehene Testdatenbank ausgeführt werden. Details stehen in der
[technischen Dokumentation](docs/README_technical.md).

## Technische Dokumentation

- [Technische Dokumentation und bisherige README-Inhalte](docs/README_technical.md)
- [Entwicklungsfortschritt](docs/etl_progress.md)
- [CARE_SITE-Mapping-Festlegung und offene Entscheidungen](docs/care_site_mapping_approval_record.md)
- [CONDITION_OCCURRENCE-Quellenanalyse (Phase 1)](docs/condition_occurrence_source_analysis.md)
- [CONDITION_OCCURRENCE-Entscheidungsdossier CD-D1 … CD-D12 (Phase 2, unsigniert)](docs/condition_concept_approval_record.md)
- [VISIT_OCCURRENCE-Mappingspezifikation](docs/visit_mapping_specification_v1.md)
- [VISIT_DETAIL-Mappingspezifikation](docs/visit_detail_mapping_specification_v1.md)

## Datenschutz

Die Dokumentation beschreibt begrenzte Extraktion, aggregierte
Datenqualitätsprotokolle und den Verzicht auf patientenbezogene Exporte in den
PostgreSQL-Runnern. Tests sollen synthetische Daten verwenden; Zugangsdaten
und echte Patientendaten dürfen nicht in Versionskontrolle oder Berichte
gelangen. Diese technischen Maßnahmen sind keine Aussage über eine formale
Datenschutz- oder Compliance-Zertifizierung.
