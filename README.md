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

## VISIT_DETAIL

VISIT_DETAIL befindet sich im experimentellen Prototypstadium. Extraktion,
Transformation und Prüfungen zu übergeordneten Visits und Personen sind
vorhanden; die Ausgabe bildet 19 OMOP-Spalten ab. Ein Loader
(`load/visit_detail_load.py`) existiert, ist aber ausschließlich synthetisch
verifiziert und nie gegen `dev_omop` ausgeführt worden. Das Concept-Paar ist
dokumentiert und vorgeschlagen (`docs/visit_detail_concept_approval_record.md`),
aber nicht freigegeben; writes bleiben durch die Guards gesperrt.

## Gemeinsame ORBIS/OMOP Mapping Engine

Gemeinsame Services lösen ORBIS-Katalogwerte und OMOP-Konzepte über
feldspezifische, explizit geprüfte Zuordnungen auf. Die Auflösung nutzt
exakte Schlüssel und validiert Zielkonzepte gegen das installierte Vocabulary.
Mehrdeutige, ungültige oder noch nicht freigegebene Zuordnungen bleiben
entsprechend markiert; Katalogtexte allein erzeugen keine klinischen Mappings.
Datenbankabfragen für Kataloge und Vocabulary sind lesend.

## Entwicklungs- und Verifikationsstand

Der folgende Stand ist im Fortschrittsbericht vom **15.12.2026** dokumentiert;
er wurde bei dieser README-Änderung nicht erneut gegen PostgreSQL geprüft:

- **Implementiert:** PERSON und VISIT_OCCURRENCE sind bis zu Transformation,
  Validierung und kontrolliertem Laden umgesetzt. VISIT_DETAIL ist ein
  Prototyp; ein Loader existiert, ist aber ausschließlich synthetisch verifiziert
  und wurde nie gegen `dev_omop` ausgeführt.
- **Synthetische Tests:** Die dokumentierte letzte Unit-Test-Baseline umfasst
   309 bestandene Tests. Die Vergleichszahlen der Falltyp-Regelvorschläge stammen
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
- [VISIT_OCCURRENCE-Mappingspezifikation](docs/visit_mapping_specification_v1.md)
- [VISIT_DETAIL-Mappingspezifikation](docs/visit_detail_mapping_specification_v1.md)

## Datenschutz

Die Dokumentation beschreibt begrenzte Extraktion, aggregierte
Datenqualitätsprotokolle und den Verzicht auf patientenbezogene Exporte in den
PostgreSQL-Runnern. Tests sollen synthetische Daten verwenden; Zugangsdaten
und echte Patientendaten dürfen nicht in Versionskontrolle oder Berichte
gelangen. Diese technischen Maßnahmen sind keine Aussage über eine formale
Datenschutz- oder Compliance-Zertifizierung.
