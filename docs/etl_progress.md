ORBIS → OMOP CDM v5.4: Entwicklungsfortschritt

Stand: 18.12.2026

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

### Katalogbindung `fall_status.fallstatus` (Stand 18.12.2026)

Eine feldsweise, lesende Nachprüfung mit `SHOW transaction_read_only = on` verglich 5.510.370 nicht-leere Quellwerte (6 verschiedene Codes) aggregiert mit Katalog 85656: `dbuid` 0 Zeilen / 0 Codes (0 %), `lid` 5.510.370 Zeilen / 6 Codes (100 %), keine Unmatched-Fälle, keine Mehrdeutigkeiten und keine Übereinstimmungen mit beiden Schlüsseln. Gegenüber dem Stand 17.12.2026 (5.509.080 Zeilen / 6 Codes) ist die Menge der Codes unverändert; der Datalake ist in Bewegung. Es wurden ausschließlich Aggregatwerte ermittelt, keine Quellwerte, Katalogschlüssel, Bezeichnungen oder Patientenidentifikatoren.

Zusätzliche technische Evidenz: `catalogdef` deklariert `PRIMARY KEY (dbuid)`; für Katalog 85656 sind `dbuid` und `lid` über alle 9 Einträge vollständig und eindeutig, `cc` ist durchgehend null. `dbuid` ist 5 bis 6 Stellen lang, `lid` 1 bis 2 Stellen. Die Quellspalte ist `integer`, ohne Spaltenkommentar und ohne Fremdschlüssel. Über alle 6.411 Kataloge des Datalakes hinweg enthalten 964 Kataloge mindestens einen der sechs Codes als `lid` und 43 Kataloge — darunter 85656 — enthalten alle sechs; über `dbuid` erklärt kein Katalog die Werte. In `v_catalog_lang` existiert für Katalog 85656 ausschließlich `de` mit 9 Zeilen und 9 verschiedenen `lid`-Werten, ein `lid`-Lookup löste also eindeutig, ein `dbuid`-Lookup gar nicht.

Damit ist `dbuid` als gespeicherter Schlüssel ausgeschlossen und `lid` der einzige verbleibende Kandidat für das Eingabefeld. Das ist weiterhin eine aggregierte Übereinstimmung der Werte und keine verifizierte Feldbindung: die 100-%-`lid`-Übereinstimmung ist nicht katalogidentifizierend, weil 43 Kataloge zu denselben Codes passen. Ob ORBIS für diese Spalte Katalog 85656 vorsieht, oder ob die Spalte überhaupt kataloggebunden ist, war damit fachlich noch nicht entschieden. An ETL-Logik, Transformation, Validierung und Ladepfad wurde durch die Analyse nichts geändert.

#### Bindung bestätigt und aufgenommen (18.12.2026)

Der Projektnutzer hat anschließend verbindlich bestätigt: `ORBIS.fall_status.fallstatus` ist an Katalog 85656 gebunden und speichert `lid`-Codes; `lid` ist sowohl Eingabe- als auch Mapping-Schlüssel. Diese Bestätigung — nicht die Zahlenübereinstimmung — ist die Entscheidungsgrundlage. `mappings/visit_occurrence_mapping.json` dokumentiert die Bindung in den vorhandenen `CatalogFieldBinding`-Feldern: `status` `verified`, `input_code_field` `lid`, `mapping_code_field` `lid`, `provenance` mit Nutzerbestätigung, Datum 18.12.2026, Aggregatanalyse (5.510.370 Zeilen, 6 Codes, 100 % `lid`, 0 % `dbuid`) und Verweis auf `docs/README_technical.md`. Das Schema wurde nicht erweitert.

Unverändert bleiben die Quellzuordnungen 1 zu 9202 und 11 zu 9201 mit `approval_status` `pending`; es wurden kein `reviewed_by` und kein `reviewed_at` gesetzt, weil keine klinische Freigabeperson existiert — es wurde keine Identität erfunden. Der Resolver läuft jetzt bis zum Local-Mapping und endet dort mit `PENDING_REVIEW` (`local_mapping_pending_review`); es wird weiterhin kein Concept angewendet. Extraktions-, Transformations-, Validierungs- und Ladekode sind unberührt, die Resolver-Funktionen werden nur von Tests genutzt. Es wurde nichts in der Datenbank geschrieben und keine patientenbezogenen Daten gelesen. Bewusste Abweichung: `run_orbis_catalog_discovery.py` meldet weiterhin `pending_review` mit Konfidenz `none`, weil die automatische Entdeckung nur eine strukturierte Spaltendeklaration in der Datenbank als Verifikationsbeweis akzeptiert und die Bestätigung extern erfolgt ist. Die Mapping-Datei ist die konfigurierte Quelle für den Resolver; ein Discovery-Bericht ist kein Grund, die Bindung zurückzunehmen.

Offen für eine Freigabe von 1 zu 9202 und 11 zu 9201: benannte klinische Freigabeperson mit Datum, pinning der installierten `Visit`-Version (statt `UNVERIFIED`) sowie die Klärung der drei Katalogeinträge, die in der Quellspalte nie auftreten, und der `de`-Lokalisierung von Katalog 85656.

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

Der letzte Live-Prototyp verarbeitete 50 Quelldatensätze: 50 Datensätze warteten auf die fachliche Freigabe der Concepts, 0 Datensätze waren technisch ungültig und 0 Datensätze waren ladebereit. Die klinische Concept-Zuordnung steht weiterhin aus.

Stand 18.12.2026: Ein transaktionaler VISIT_DETAIL-Loader (`load/visit_detail_load.py`) ist implementiert. Er prüft die 19-Spalten-Schnittstelle, normalisierte Ganzzahlen im vorzeichenbehafteten 32-Bit-Bereich, Pflichtfelder, Gültigkeit der Concepts gegen die installierte Vocabulary (Domain und Standard-Flag), lehnt Konzept 0 ab, behandelt eine vorhandene Ziel-ID als Konflikt und nie als Update und schreibt in einer Transaktion mit Rollback. Vor jedem Insert wird verlangt, dass `person_id` in der Ziel-PERSON und `visit_occurrence_id` in der Ziel-VISIT_OCCURRENCE vorhanden ist; die Elternbesuch-Zeile muss also zuerst geladen sein. Der Runner ergänzt den Einzeldatensatzpfad mit `--visit-detail-id`, `--row-limit 1`, `--end-to-end-dry-run`, `--execute` und `--authorize-single-visit-detail-load`; Schreiben benötigt zusätzlich eine freigegebene Concept-Paarung inklusive Freigabeperson, Datum und Provenienz (alle fünf Angaben, nie erschlossen).

Verifiziert ist dieser Loader ausschließlich über synthetische In-Memory-SQLite-Tests (`tests/test_visit_detail_postgres_loader.py`, 17 Tests). Er wurde noch nicht gegen `dev_omop` ausgeführt, und es wurde kein realer VISIT_DETAIL-Datensatz geladen. Das Load-Gate bleibt geschlossen, da kein Concept-Paar fachlich freigegeben ist (Roadmap F1 und F7): ohne Freigabe bleibt jeder Kandidat `pending_validation` und der Runner verweigert den Schreibvorgang.

Ergänzung 18.12.2026, read-only gegen die realen Schemas: der aggregierte Probelauf liefert weiterhin 50 Quelldatensätze, 0 ladebereit und 50 wartend auf die Concept-Freigabe. Der Einzeldatensatz-Dry-Run über `--visit-detail-id` mit `--row-limit 1` ergab 1 Anwesenheitszeile, 1 validierten Elternfall, 0 ladebereit, 1 wartend, 0 Zielkonflikte und 0 geschriebene Zeilen. Dabei wurde die echte Ziel-Tabelle `dev_omop.visit_detail` reflektiert, ohne dass eine Prüfung scheiterte; die 19-Spalten-Schnittstelle und die Primary-Key-Anforderung des installierten CDM v5.4 passen also zum Loader. Ein Schreibvorgang wurde nicht ausgeführt und ist ohne Freigabe nicht möglich.

## CARE_SITE (Orga-Einheiten)

Für CARE_SITE existiert noch keine Pipeline; in PERSON, VISIT_OCCURRENCE und VISIT_DETAIL ist `care_site_id` derzeit durchgehend null.

Stand 18.12.2026, Zieltabelle gemessen: `dev_omop.care_site` ist bereits mit 9.838 Zeilen gefüllt und steht in voller Übereinstimmung mit `orgaebene`: jeder `care_site_id` trifft ein `oebeneid`, `care_site_name` gleicht in allen Zeilen `oebenename`, `care_site_source_value` gleicht in allen Zeilen `oebenekurz`, und `place_of_service_concept_id` sowie `location_id` sind durchgehend null. Die Anzahl entspricht genau der nicht-negativen `orgaebene`-Population (9.843 ohne die 5 negativen Werte), die Ziel-Tabelle enthält also die komplette Orga-Struktur. Ein eigener CARE_SITE-Loader wäre damit ein geprüfter No-Op: für die Department-und-Station-Auswahl wären 478 von 482 Einheiten schon vorhanden, die übrigen 4 tragen negative Schlüssel und fehlen im Ziel bewusst. Zwei Abweichungen sind dokumentiert: die installierte Tabelle hat kein `organization_id` und weicht damit von CARE_SITE in OMOP CDM v5.4 ab; die Vocabulary `Place of Service` ist gar nicht installiert, `place_of_service_concept_id` bleibt deshalb null. Der Wertertrag liegt jetzt in der Besuchreferenz: `coalesce(oebeneid_station, oebeneid_department)` löst für 6.400.394 von 6.400.739 Zeilen der VISIT_DETAIL-Auswahl gegen das Ziel auf, 345 Zeilen haben keine Orga-Einheit. Über alle Anwesenheitszeilen zeigen 7.385.973 auf eine negative Platzhalter-Abteilung und 42.246 auf eine negative Station; deren `care_site_id` bleibt null und wird nicht erfunden. Offen sind F4a (welche Ebene ein Besuch referenziert) und F4b (Umgang mit der fehlenden Spalte `organization_id`).

Vorausgehende Messung der Quelle (nur Aggregate): Die ursprüngliche Annahme, `fall_aufenthalt.oebeneid_*` verknüpfe `fachabteilung.fachabtid`, ist widerlegt — alle vier Spalten treffen dort 0-mal ein. Gültiges Schlüsselziel ist `orgaebene.oebeneid`, wo alle vier Spalten zu 100 % auflösen: `oebeneid_department` (14.494.138 von 19.097.135 Zeilen nicht leer, 354 verschiedene Werte), `oebeneid_station` (7.967.171 Zeilen, 128 Werte), `oebeneid_bed` (4.385.827 Zeilen, 4.887 Werte) und `oebeneid_room` (4.473.445 Zeilen, 1.402 Werte). `orgaebene` hat 9.843 eindeutige Zeilen mit 20 verschiedenen Orga-Typen; `oebenename` und `oebenekurz` sind überall belegt. Der Schlüsselbereich `-400` bis `40.932` (davon 5 negative Werte) passt in den 32-Bit-Bereich, womit `care_site_id` direkt und laufzeitunabhängig aus `oebeneid` abgeleitet werden kann. `fachabteilung` ist nur über die Brücke `oebene_fach` erreichbar und nur für 90 der 354 Department-Werte; `fachabteilung.ik_nr` ist in allen 134 Zeilen leer. `betriebsstellenid` kennt nur 2 verschiedene Werte und trägt keine ORGANIZATION-Feinheit. Offen ist die Modellentscheidung F4: welche Orga-Ebenen werden CARE_SITE-Zeilen, welcher Text wird `care_site_source_value`, und ob `place_of_service_concept_id` und `organization_id` bis zu einer Freigabe leer bleiben.

Ergänzung 18.12.2026 (CARE_SITE-Werkzeuge): Mit `run_care_site_reconciliation.py` gibt es einen read-only, rein aggregierten Abgleich zwischen den von Anwesenheiten referenzierten Orga-Einheiten und der Ziel-Tabelle. Der Lauf über die Stufen Department und Station liefert 478 stimmende Einheiten, 4 fehlende Einheiten mit negativem Schlüssel, 0 Namens- und 0 Quelltext-Abweichungen, 0 doppelte Ziel-IDs und 0 Zielzeilen ohne `orgaebene`-Treffer; das Programm endet mit 0, wenn der Bestand passt, und mit 2, wenn er Aufmerksamkeit braucht. `validation/care_site_validation.py` hält die installierte Sechs-Spalten-Form fest und dokumentiert die Abweichung nach oben (kein `organization_id`). Ein CARE_SITE-Loader wurde bewusst nicht gebaut.

Die Organisationsreferenz in VISIT_DETAIL ist zugeschaltet, aber standardmäßig aus: `--care-site-rule` akzeptiert `none` (Standard), `station`, `department` oder `station_then_department`; unbekannte Werte werden abgewiesen. Der Extraktor führt `oebeneid_station` und `oebeneid_department` mit, nicht auflösbare oder negative Einheiten bleiben null, und der Loader lehnt eine `care_site_id` ab, die in der Ziel-CARE_SITE fehlt. Der Read-only-Lauf mit `--care-site-rule station_then_department --row-limit 50` hat 50 von 50 Zeilen einer Station zugeordnet, 0 unbrauchbare Einheiten, und das Load-Gate blieb zu (0 ladebereit, 50 wartend). VISIT_OCCURRENCE schreibt weiterhin null als `care_site_id`, weil die Regel für die Auswahl einer Einheit pro Fall offen ist (F4a). Teststand: 191 bestandene Tests.

## Tests und Verifikationsstand

Der zuletzt berichtete vollständige Unit-Test-Baseline umfasst 191 bestandene Tests (`unittest discover`, ohne databankabhängige Opt-in-Integrationstests; `python -m pytest tests` meldet zusätzlich 11 übersprungene Opt-in-Tests). Die reale PostgreSQL-Ladung für PERSON und die reale PostgreSQL-Ladung für VISIT_OCCURRENCE wurden jeweils verifiziert. Der VISIT_DETAIL-Loader und der CARE_SITE-Abgleich sind nur synthetisch verifiziert; der CARE_SITE-Abgleich wurde zusätzlich read-only gegen die echten Schemas ausgeführt. Diese Einzeltests belegen keinen vollständigen Produktionslauf; eine großskalige Beladung wurde nicht getestet.

## Offene Punkte und nächste Schritte

1. Klinische Concept-Zuordnung für VISIT_DETAIL vervollständigen und fachlich freigeben (blockiert den realen VISIT_DETAIL-Load; Roadmap F1).
2. Anwesenheitsintervalle von VISIT_DETAIL gegen die jeweiligen übergeordneten VISIT-Zeiträume validieren: implementiert und synthetisch getestet (Intervall außerhalb der ElternZeiten ist ungültig, unvollständige ElternDaten bleiben `pending_review`).
3. Einen transaktionalen VISIT_DETAIL-PostgreSQL-Loader implementieren: implementiert (`load/visit_detail_load.py`), verifiziert ausschließlich mit synthetischen SQLite-Tests.
4. Eine kontrollierte Einzelbeladung von VISIT_DETAIL prüfen: noch offen, weil die Freigabe des Concept-Paars fehlt; anschließend ist die Reihenfolge Elternbesuch vor Detail zu beachten.
5. Referenzielle Integrität zwischen VISIT_DETAIL, VISIT_OCCURRENCE und PERSON verifizieren: Vor-Insert-Prüfung gegen die Zieltabellen ist implementiert; der Read-only-Dry-Run gegen `dev_omop` wurde ohne Fehler reflektiert, ein realer Insert steht aus.
6. Integrationstests für alle drei unabhängigen Pipelines vervollständigen.
7. Die noch offenen optionalen VISIT_OCCURRENCE-Zuordnungen sowie die Verwendung von `fallnr` als `visit_source_value` fachlich entscheiden.
8. Vor einer produktionsweiten Beladung Umfang, Laufzeit, Wiederanlauf und Datenqualitätskontrollen gesondert testen.
9. Die Katalogbindung `fall_status.fallstatus` (Katalog 85656, `lid`) ist seit 18.12.2026 bestätigt und dokumentiert; offen sind die klinische Freigabe von 1 zu 9202 und 11 zu 9201 durch eine benannte Freigabeperson, das Pinning der `Visit`-Vocabulary-Version sowie die Klärung der drei in der Quelle nie auftretenden Katalogeinträge.
10. CARE_SITE: Verknüpfungsnachweis und Zielbestand sind seit 18.12.2026 gemessen. `dev_omop.care_site` enthält die Orga-Struktur bereits vollständig und deckungsgleich mit `orgaebene`; ein eigener CARE_SITE-Loader ist damit kein Bauprojekt, sondern eine geprüfte No-Op. Offen sind F4a (welche Orga-Ebene ein Besuch referenziert, Empfehlung: Station, sonst Department, sonst null) und F4b (die installierte Tabelle hat kein `organization_id` und weicht damit von CARE_SITE in OMOP CDM v5.4 ab). Erst danach wird `care_site_id` in VISIT_OCCURRENCE und VISIT_DETAIL verdrahtet.