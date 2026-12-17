ORBIS → OMOP CDM v5.4: Entwicklungsfortschritt

Stand: 17.12.2026

## Projektstatus und Architektur

Im Rahmen des Projekts wird eine ETL-Infrastruktur zur Transformation von ORBIS-Daten in das OMOP Common Data Model (CDM) Version 5.4 entwickelt. Die Architektur besteht aus drei unabhängigen Pipelines für PERSON, VISIT_OCCURRENCE und VISIT_DETAIL. PostgreSQL-Zugriff, Vocabulary Engine, Validierung und Datenqualitätsauswertung werden, wo geeignet, gemeinsam genutzt.

Die Extraktion, Transformation und Prüfung der drei Datenbereiche ist unterschiedlich weit fortgeschritten. PERSON und VISIT_OCCURRENCE wurden jeweils mit einem einzelnen realen Datensatz bis zur PostgreSQL-Zielladung und anschließenden Prüfung getestet. Die VISIT_DETAIL-Pipeline befindet sich weiterhin im Prototypstadium. Ein vollständiger Produktionslauf in großem Umfang wurde nicht durchgeführt.

## PERSON

Die PostgreSQL-Extraktion und die Transformation sind implementiert. Die Transformation erzeugt alle 18 Spalten des OMOP-PERSON-Ziels. Die Geschlechtszuordnung nutzt den geprüften ORBIS-Katalog 13060 und die freigegebenen Mappingregeln. Die gemeinsame Vocabulary Engine validiert die verwendeten OMOP-Konzepte. Datenqualitätsprüfungen, begrenzte Batch-Verarbeitung und idempotentes Laden sind ebenfalls umgesetzt.

Der vollständige Ablauf wurde mit einem realen ORBIS-Patientendatensatz erfolgreich ausgeführt. Der Datensatz wurde in `dev_omop.person` geladen und anschließend in PostgreSQL verifiziert. Ein erneuter Dry-Run fand keinen neuen Kandidaten. Personenbezogene Identifikatoren und Datensatzinhalte werden in diesem Bericht nicht wiedergegeben.

## VISIT_OCCURRENCE

Die PostgreSQL-Extraktion, Transformation und Validierung sind implementiert. Die Transformation erzeugt alle 17 Spalten des OMOP-VISIT_OCCURRENCE-Ziels. Der derzeit implementierte ETL-Auswahlumfang umfasst abgeschlossene Fälle (`falltyp = 2`); die Auswahl wird vor der Begrenzung der extrahierten Zeilen angewendet.

Fehlt bei einem abgeschlossenen Fall das Entlassungsdatum (`entldat`), wird der Fall als `pending_review` klassifiziert und nicht geladen; ein Entlassungsdatum wird nicht erzeugt oder imputiert. Ungültige Enddaten und Enddaten vor dem Startdatum werden als `invalid` verworfen. Zusätzlich verlangt der Loader eine nicht-leere `visit_end_date` (Pflichtfeld in OMOP CDM v5.4) und lehnt unvollständige Datensätze ab; in der Qualitätsstatistik wird der Zähler `pending_review_records` ausgewiesen.

Die derzeitige Klassifikation verwendet die ORBIS-Fallstatuswerte: `fallstatus = 11` wird auf Visit-Concept 9201 (Inpatient Visit), `fallstatus = 1` auf Visit-Concept 9202 (Outpatient Visit) abgebildet. Als Visit-Type-Concept wird 32817 (EHR) verwendet. Die Konzepte wurden gegen das installierte OMOP Vocabulary geprüft.

Ein realer abgeschlossener ORBIS-Fall wurde in `dev_omop.visit_occurrence` geladen. Die PostgreSQL-Prüfung bestätigte das Vorhandensein des Visits, ein gültiges Visit-Concept, die korrekten Aufnahme- und Entlassungsdaten sowie eine gültige Referenz auf PERSON. Ein erneuter Dry-Run erkannte die vorhandene Visit-ID; es wurde kein Duplikat eingefügt. Eine numerische ID-Übereinstimmung wird dabei nicht als Nachweis identischer Quellbegegnungen interpretiert.

Eine frühere aggregierte Analyse ergab 1.608.588 technische Kandidaten, die den damaligen Auswahlbedingungen entsprachen und keine numerisch gleiche Visit-ID im Ziel aufwiesen. Die aktuellste aggregierte Analyse abgeschlossener ORBIS-Fälle ergab insgesamt 1.674.369 Fälle. Diese Zahlen beschreiben unterschiedliche Analysestände und Auswahlbedingungen und sind daher nicht unmittelbar gleichzusetzen.

### Vollständigkeit optionaler Visit-Zuordnungen

Die jüngste aggregierte Analyse der abgeschlossenen Fälle ergab folgende Befüllung der untersuchten ORBIS-Felder:

| ORBIS-Feld | Anzahl befüllt |
|---|---:|
| `arztid` | 1.391.721 |
| `site` | 5.723 |
| `origin` | 0 |
| `destination` | 0 |
| `fallnr` | 1.674.369 |
| `persnr` | 1.674.369 |

Die Zuordnungen für `provider_id`, `care_site_id`, `admitted_from`, `discharged_to` und `preceding_visit_occurrence_id` sind noch offen. Ebenfalls ausstehend ist die fachliche Entscheidung, ob `fallnr` anstelle von `fallid` als `visit_source_value` verwendet werden soll. Bis zu einer Freigabe bleiben die bestehenden klinischen Zuordnungen unverändert.

## Falltypregeln: Vorschlag und implementiertes Verhalten

Die folgende Regelkonfiguration ist als vorgeschlagene fachliche Einordnung zu verstehen. Sie ist nicht gleichbedeutend mit vollständig implementierter oder freigegebener ETL-Logik:

| `falltyp` | Vorgeschlagene Einordnung | Status |
|---:|---|---|
| 0 | Geplant | Zurückgestellt |
| 1 | Aktuell | Bis zum Abschluss zurückgestellt |
| 2 | Entlassen/abgeschlossen | Einzuschließen |
| 3 | Storniert | Vom regulären Laden auszuschließen |
| 5 | Historischer Import | Fachliche Prüfung ausstehend |
| 7 | Abrechnungsfall | Außerhalb des Umfangs |

Implementiert ist derzeit die Beschränkung der regulären VISIT_OCCURRENCE-Auswahl auf `falltyp = 2`. Die vorgeschlagenen Entscheidungen für die übrigen Werte sind nicht als aktive allgemeine Falltypregeln in den regulären Ladepfad integriert. Eine Erweiterung setzt die notwendige fachliche Prüfung und Freigabe voraus.

## VISIT_DETAIL

Die experimentelle PostgreSQL-Extraktion ist implementiert. Die Transformation erzeugt alle 19 OMOP-VISIT_DETAIL-Spalten; Prüfungen der übergeordneten VISIT- und PERSON-Referenzen sind vorhanden.

Der letzte Live-Prototyp verarbeitete 50 Quelldatensätze: 50 Datensätze warteten auf die fachliche Freigabe der Concepts, 0 Datensätze waren technisch ungültig und 0 Datensätze waren ladebereit. Ein VISIT_DETAIL-PostgreSQL-Loader ist noch nicht implementiert. Auch die klinische Concept-Zuordnung steht weiterhin aus.

## Tests und Verifikationsstand

Der zuletzt berichtete vollständige Unit-Test-Baseline umfasst 152 bestandene Tests (`unittest discover`, ohne databankabhängige Opt-in-Integrationstests). Die reale PostgreSQL-Ladung für PERSON und die reale PostgreSQL-Ladung für VISIT_OCCURRENCE wurden jeweils verifiziert. Diese Einzeltests belegen keinen vollständigen Produktionslauf; eine großskalige Beladung wurde nicht getestet.

## Offene Punkte und nächste Schritte

1. Klinische Concept-Zuordnung für VISIT_DETAIL vervollständigen und fachlich freigeben.
2. Anwesenheitsintervalle von VISIT_DETAIL gegen die jeweiligen übergeordneten VISIT-Zeiträume validieren.
3. Einen transaktionalen VISIT_DETAIL-PostgreSQL-Loader implementieren.
4. Eine kontrollierte Einzelbeladung von VISIT_DETAIL mit synthetischen und anschließend freigegebenen Testdaten prüfen.
5. Referenzielle Integrität zwischen VISIT_DETAIL, VISIT_OCCURRENCE und PERSON verifizieren.
6. Integrationstests für alle drei unabhängigen Pipelines vervollständigen.
7. Die noch offenen optionalen VISIT_OCCURRENCE-Zuordnungen sowie die Verwendung von `fallnr` als `visit_source_value` fachlich entscheiden.
8. Vor einer produktionsweiten Beladung Umfang, Laufzeit, Wiederanlauf und Datenqualitätskontrollen gesondert testen.