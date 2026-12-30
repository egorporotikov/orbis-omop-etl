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

Ergänzung 18.12.2026, Vocabulary-Mapping-Schatten für VISIT_DETAIL: Die Pipeline nutzt jetzt die bestehende geteilte Mapping-Engine statt einer zweiten eigenen. Die Konfiguration liegt in `mappings/visit_detail_mapping.json`, ihre reine Prüfung ohne Datenbank in `shared/vocabulary/visit_detail_contract.py`, und `shared/visit_detail_mapping.py` baut daraus den gemeinsamen `OrbisCatalogResolver`, berichtet Aggregatstatus für einen Schwung transformierter Kandidaten und enthält den streng verriegelten Freigabe-Adapter. Der Runner meldet auf Wunsch rein lesend `--mapping-shadow --row-limit 5`; dabei wird der transformierte Kandidat vor der Validierung nur beobachtet (`shadow_observer`), ohne ihn zu verändern. Der Befehl wird mit `--execute` und mit `--visit-detail-id` abgewiesen. Verifiziert am 18.12.2026 gegen den echten Datalake: Exit-Code 0, beide Quellfelder `pending_review`, `applied_to_transformation=false`, `approval_gate_bypassed=false`, Adapter `activatable=false`, Pipelinesignal unverändert (0 ladebereit, 5 wartend), Zielzeilenzahlen danach kontrolliert und unverändert (person 1.640.060, visit_occurrence 1, visit_detail 0, care_site 9.838). Bericht aus Sicherheitsgründen nur aggregiert, ohne Quellwerte, ohne Kennzeichen, ohne Katalogtexte.

Gemessene Evidenz für die beiden offenen Katalogbindungen (nur Aggregate, volle Population): `fall_aufenthalt.movementtype` hat genau einen Katalog mit `dbuid`-Überschneidung, über alle Kataloge hinweg 0 über `lid` und 0 über `cc`; die dokumentierte Vergleichsmessung vom 17.12.2026 nennt 19.092.516 Zeilen und 4 Codes mit 100 % `dbuid` und 0 % `lid` gegen Katalog 12511. `fall_aufenthalt.staytypeid` deckt alle 6 verschiedenen Codes und 19.097.135 von 19.097.135 nicht-leeren Zeilen (100 %) über `lid` des Katalogs 85656 ab, über `dbuid` und `cc` 0; dieselben Codes stehen aber in 963 weiteren Katalogen, und 85656 ist bereits als Katalog von `fall_status.fallstatus` bestätigt, während Katalog 85665 den Code 13 für `halbstationaer` verwendet. beides ist Wertübereinstimmung, keine bindungsnachweis. Beide bindings bleiben deshalb `pending`, und `discover_catalog_binding()` meldet für `movementtype` weiterhin `pending_review` mit `ambiguous` und Konfidenz `none`, weil Spaltendkommentar, Fremdschlüssel und strukturierte Metadaten fehlen. Der Resolver liest `v_catalog_lang` für beide Felder nicht. *(Messstand dieses Absatzes; nach der Konsolidierung am selben Tag ist `movementtype` durch den Projektnutzer bestätigt und `verified` – siehe „Katalogbindungen konsolidiert, 18.12.2026“ unten.)*

Kein erfundenes Zielkonzept: für `visit_detail_concept_id` stehen zwei Kandidaten ohne Ziel (`movementtype=157114`, `staytypeid=11`, `target_concept_id: null`), weil die Wahl eines Visit-Domain-Konzepts mit freigegebener Eltern-Kind-Hierarchie die offene Roadmap F1 ist. Einziger Mapping-Datensatz ist der Kandidat 32817 (EHR) für `visit_detail_type_concept_id` mit `approval_status: pending` und ohne `reviewed_by`/`reviewed_at`; genau diese Wiederverwendung eines Typkonzepts aus einer anderen Tabelle verlangt die VISIT_DETAIL-Mapping-Spezifikation in Abschnitt 7 als Prüfschritt. Installierte Vocabulary-Versionen wurden am 18.12.2026 gemessen: `Visit 20211216` und `Type Concept 20260202`; 9201, 9202 und 9203 sind installierte Standard-Konzepte der Domain Visit (gültig 1970-01-01..2099-12-31), 32817 ist ein installiertes Standard-Konzept der Domain Type Concept (gültig 2020-08-20..2099-12-31). Die Konfiguration hält `vocabulary_version` trotzdem auf `UNVERIFIED`, weil das Festlegen eine Prüferhandlung ist und als offener Punkt dokumentiert bleibt. Der Freigabe-Adapter meldet folgerichtig `activatable=false` mit den Blockierern `catalog_binding_not_verified`, `local_mapping_missing`, `mapping_not_approved`, `reviewer_identity_missing` und `vocabulary_version_unverified`; er wirft statt eine Teilfreigabe zurückzugeben. *(Nach der Konsolidierung unten meldet er weiterhin `activatable=false`, jetzt mit vier Blockierern: `catalog_binding_not_verified` ist für das Rollenfeld `visit_detail_concept_id` weggefallen, weil die Bindung jetzt bestätigt ist. Nach dem Implementierungsschritt vom 21.12.2026 unten meldet er weiterhin `activatable=false`, jetzt mit sechs Blockierern (nach dem Versionspinnen desselben Tages wieder vier): `visit_detail_concept_id` ist nicht mehr `local_mapping_missing`, weil der Registry-Eintrag mit Ziel 9201 jetzt existiert, sondern wie `visit_detail_type_concept_id` über `mapping_not_approved`, `reviewer_identity_missing` und zunächst `vocabulary_version_unverified`.)*
 Verifiziert ist der Schattenpfad mit `tests/test_visit_detail_mapping.py` (39 Tests, nur synthetische Vorgabedaten und In-Memory-SQLite) und kann nicht schreiben.

Ergänzung 18.12.2026, Mapping-Prüftabelle und Blocker (read-only, nur Aggregate): Strukturprüfung zuerst – `movementtype`, `movementtypebegin`, `movementtypeend` und `staytypeid` sind allesamt ganzzahlig, nullbar und haben **keinen Spaltentext**; `fall_aufenthalt` deklariert **gar keine Fremdschlüssel**. Damit fehlt jede strukturierte Bindungsgrundlage. Für `movementtype` gegen Katalog 12511: 8 Katalogeinträge, `dbuid` trägt die numerischen Codes, `lid` trägt die Enum-Namen (ATTENDANCE, ADMISSION, DISCHARGE, ABSENCE, …), `cc` ist in allen 8 Zeilen null; die Quelle nutzt 4 der 8 Einträge. Übereinstimmung über alle Kataloge hinweg, sowohl in `v_catalog_lang` als auch in `catalogdef`: `dbuid` genau **1** Katalog, `lid` **0**, `cc` **0**; aufgelöst werden 19.097.135 von 19.097.135 Zeilen und 4 von 4 Codes über `dbuid`. Das ist die stärkste Schlüsselevidenz im Projekt, aber weiterhin keine deklarierte Bindung, also bleibt `movementtype` auf `pending` mit `input_code_field: dbuid` und `mapping_code_field: null`. Für `staytypeid` wurde Katalog 85656 **nicht** vorausgesetzt, sondern gegen alle Kataloge neu gerankt: 0 Kataloge über `dbuid`, 0 über `cc`, 953 über `lid` in `v_catalog_lang` (963 in `catalogdef`), und **43** Kataloge decken alle 6 Codes über `lid` vollständig. Nur 85656 hat dabei Aufenthaltsarten-Labels (neutral, ambulant, Notfall, vorstationär, stationär, nachstationär, teilstationär, z.Zt. verlegt, Begleitperson; 6 von 9 von `staytypeid` genutzt); die übrigen 42 tragen fremde Enumerationen. Zusätzlich nutzt `fall_status.fallstatus` exakt dieselben 6 Werte (Überschneidung 6 von 6, keine fehlenden Werte in 85656 für beide Spalten), und 85656 ist bereits als Katalog dieser Statusspalte bestätigt. Ob ein Katalog zwei Spalten bedient oder die Werteliste ein Zufall der Codevergabe ist, muss die Quellenverantwortung entscheiden; `staytypeid` bleibt deshalb `pending`. Kandidatenraum aus dem installierten Vocabulary: `visit_detail_concept_id` verlangt Domain Visit – installiert sind 263 Standard-Konzepte in dieser Domain, davon aber nur **20** aus der Vocabulary `Visit` (Rest: NUCC 162, CMS Place of Service 52, Medicare Specialty 25, UB04 Typ bill 4); innerhalb der `Visit`-Vocabulary hängen unter 9201 die Konzepte 32760 (Isolation in inpatient setting, 1 Stufe) und 32037 (Intensive Care, 2 Stufen), unter 9202 die Konzepte 581477, 581479, 32693 und 705159. Für `visit_detail_type_concept_id` (Domain Type Concept, 81 Standard-Konzepte von 3.857) liefert die Installation **keinen** Mechanismus, der ein Typkonzept spezifisch für VISIT_DETAIL erlaubt: `concept_ancestor` enthält nur 152 Type-Concept-Kanten von 76.438.868 (EHR 32817 hat genau eine Kante auf sich selbst) und kein Typkonzept steht in einer Beziehung zu einem Visit-Domain-Konzept; vorhanden ist nur die `Subsumes`-Hierarchie in `concept_relationship` (32817 subsumiert 24 schärfere Standard-Typkonzepte, u. a. 32827 EHR encounter record, 32828 EHR episode record, 32829 EHR inpatient note, 32834 EHR outpatient note). Aus diesem Raum wurde **kein** Konzept ausgewählt; Auswahl ist die fachliche Entscheidung (F1/F7), die Messung begrenzt den Raum nur und dokumentiert, welche Vocabulary-Prüfungen tragfähig sind. Details und Prüftabelle: `docs/README_technical.md`.

Ergänzung 18.12.2026, weitere Quell-Evidenz für die Visit-Domain-Konzepte (read-only, nur Aggregate, Umfang `movementtype = 157114 AND staytypeid = 11`, das sind 6.400.739 Zeilen und 1.729.502 Fälle): Die drei Spalten, die einen Verlegungsgrund fachlich tragen könnten, sind unbenutzt – `transfer_reason`, `treatment_function` und `accommodationstatus` haben in dieser Auswahl **0 Zeilen** und sind tabellenweit 100 % null. Belegt sind dagegen `isplanned` (100 %, aber nur 76.606 Zeilen mit `1`, also 1,20 %), `changepattern` (100 %, 28 zeichenkettenartige Werte ohne Labels), `oebeneid_station` (6.393.408 Zeilen, 99,89 %), `oebeneid_department` (6.400.385 Zeilen, 99,99 %), `oebeneid_room` (58,61 %) und `oebeneid_bed` (58,38 %); negative Platzhalter kommen in dieser Auswahl nicht vor, `beginn` und `ende` sind gemeinsam in 6.324.133 Zeilen (98,80 %) vorhanden. Neuer strukturierter Befund: `medicalcasestate` hat tabellenweit genau 6 verschiedene Werte, diese 6 Werte treffen als `dbuid` auf **genau einen Katalog, 85656** (als `lid` sind es 953, über `dbuid` ist der Nachweis eindeutig), und sie stimmen zeilengenau 1:1 mit `staytypeid` überein (11→85658 stationär 9.822.648; 1→85663 ambulant 7.887.447; 10→85661 vorstationär 833.486; 13→85662 teilstationär 259.426; 12→85657 nachstationär 251.882; 20→85659 z.Zt. verlegt 42.246). Das ist keine deklarierte Bindung (kein Spaltentext, kein Fremdschlüssel), aber ein zweiter, unabhängig gespeicherter Nachweis derselben Wertliste und ein `dbuid`-eindeutiger Zugang zu 85656; innerhalb der Auswahl ist der Wert folglich konstant 85658. Orga-Seite: `orgaebene.orgatype` unterscheidet in dieser Auswahl nur die Ebenen (44147 Station, 126 Einheiten; 44161 Department, 61 Einheiten) und trifft keine klinische Aussage. Die strukturierte Einheitstypisierung `orga_otyp` deckt alle 126 Stationen und alle 61 Departments ab, ihr `otyp_id` trifft keinen Katalog, und ihr `orgacharacteristic` löst über `dbuid` auf genau einen Katalog, 43897 (128 Einträge, 42 davon genutzt; 17 verschiedene Merkmale auf den Stations-, 12 auf den Department-Einheiten). Dieser Katalog ist im Datalake **nicht lesbar**: alle 128 Einträge haben Sprache `de` aber `shorttext` null, lesbar bleibt nur das Maschinen-Token `ORGACHARACTERISTICS_<n>` in `lid`. Auch ohne Labels gilt: kein Merkmal ist ein ICU- oder Isolationsmerkmal (beste Übereinstimmung 5 von 30 Einheiten), kein Merkmal ist exklusiv. `fachabteilung` hilft hier nicht: 0 der 61 Departments in dieser Auswahl haben einen `oebene_fach`-Eintrag, und `ik_nr` ist in allen 134 Zeilen leer. Namensgruppen der 126 Stationen (dedupliziert, Summe = 6.393.408 Zeilen) sind rein dokumentarisch und **keine** Mapping-Grundlage: anonym `Station X.Y` 109 Einheiten / 4.534.529 Zeilen (70,9 %), Aufnahme-und-Notaufnahme-Namen 6 / 1.581.147 (24,7 %), ICU-Namen 5 / 83.621 (1,3 %, alle `(INAKTIV)`), Infektions-Station 1 / 45.130, Wochenstation 1 / 135.601, weitere Spezialnamen 4 / 13.380; `Kreißsaal` (159.833 Zeilen) fällt nur wegen `ß` in die anonyme Gruppe. Auf Department-Ebene tragen 21 von 61 Namen `Intensivmedizin` (343.608 Zeilen, 5,4 %); kein Einheitenname in dieser Auswahl enthält `Isolier`, `Isolation`, `Überwach`, `Beatmung` oder `Intermediate`. Zielseite über die geteilten Helfer nachgeprüft (`VocabularyRepository`, `ConceptLookup`, `ConceptMapper`): `Visit 20211216`, `Type Concept 20260202`; 9201, 32037, 32760, 9202, 9203, 262, 32693, 32759, 33007 und 722455 sind gültige Standard-Konzepte der Domain Visit und bereits Standard (`mapped`, keine Beanstandungen), ein `Maps to`-Schritt wäre also nicht nötig. Der entscheidende negative Befund: das installierte `Visit`-Vocabulary kennt **kein Konzept für einen gewöhnlichen Stationsaufenthalt** – unter 9201 stehen als `Visit`-Kinder nur 32760 (Isolation in inpatient setting) und 32037 (Intensive Care). Rund 98 % der Zeilen dieser Auswahl sind gewöhnliche Aufenthalte und hätten damit selbst bei verifizierter Bindung kein spezifisches Kandidatenkonzept. Es wurde nichts ausgewählt, nichts freigegeben und nichts geschrieben.

## Katalogbindungen konsolidiert, 18.12.2026

Ziel war eine einzige, evidenzbasierte Beschreibung aller ORBIS-Katalogbindungen über PERSON, VISIT_OCCURRENCE und VISIT_DETAIL hinweg, ohne neue Mapping-Infrastruktur: verwendet werden ausschließlich `CatalogFieldBinding`, `OrbisCatalogRepository`, `OrbisCatalogResolver`, `LocalMappingRegistry`, `ConceptLookup` und `VocabularyRepository`. Zwei Sätze in `AGENTS.md` standen in Widerspruch zueinander (einmal „Katalog 85656 ist gebunden“, einmal „beide VISIT_DETAIL-Felder sind ungebunden“); aufgelöst ist der Widerspruch feldweise, denn eine Bindung gehört zu einer Quellspalte und nie zu einem Katalog, und eine bestätigte Bindung ist keine klinische Freigabe.

| Quellfeld | Katalog | Eingabeschlüssel | Mapping-Schlüssel | Evidenz | Bindungsstatus | Klinischer Freigabestatus |
|---|---:|---|---|---|---|---|
| `ORBIS.natperson.sex` | 13060 | `dbuid` (gemessen, nicht deklariert) | nicht konfiguriert | 1.710.735 Zeilen / 6 Codes, 100 % `dbuid`, 0 % `lid`; kein Spaltentext, kein Fremdschlüssel; Discovery meldet `pending_review` | `pending` – `person_gender_mapping.json` hat überhaupt keinen `catalog_binding`-Block, ist also nicht resolver-gebunden | `13061 → 8532`, `13062 → 8507` sowie `M/W` sind **freigegeben** mit `reviewed_by: "user-provided"` und `reviewed_at` 14.12.2026; `13063`, `157275`, `334501`, `420580`, `U`, `D`, `X` bleiben bewusst ungemappt |
| `ORBIS.fall_status.fallstatus` | 85656 | `lid` | `lid` | 5.510.370 Zeilen / 6 Codes, 100 % `lid`, 0 % `dbuid`; **durch den Projektnutzer bestätigt am 18.12.2026** | `verified` | `1 → 9202` und `11 → 9201` bleiben **pending**, ohne Freigabeperson |
| `ORBIS.fall_aufenthalt.movementtype` | 12511 | `dbuid` | `dbuid` | 19.097.135 Zeilen / 4 Codes, 100 % `dbuid`, 0 % `lid`, 0 % `cc`; `dbuid`-Übereinstimmung in genau **einem** Katalog; `movementtypebegin`/`movementtypeend` treffen keinen Schlüssel; **durch den Projektnutzer bestätigt am 18.12.2026** | `verified` | kein Zielkonzept vorhanden; beide dokumentierten Kandidaten behalten `target_concept_id: null` (Roadmap F1) |
| `ORBIS.fall_aufenthalt.staytypeid` | 85656 (Kandidat) | `lid` | `null` | 19.097.135 Zeilen / 6 Codes, 100 % `lid`; `medicalcasestate` trifft als `dbuid` auf genau Katalog 85656 (6 von 6 Codes, zeilengenau 1:1 über 19.097.135 Zeilen); 85656 ist bereits der Katalog von `fall_status.fallstatus` | **`pending`** – technisch validiert, Bestätigung der Quellenverantwortung steht aus | nicht anwendbar, kein Zielkonzept konfiguriert |

`movementtype` ist damit der zweite feldbestätigte Katalogzugang: Der Resolver läuft jetzt bis `orbis.v_catalog_lang`, löst `157114` auf genau einen Katalogeintrag und stoppt an der Registry mit `reviewed_local_mapping_not_found`; vorher endete er früher mit `catalog_field_binding_pending_review`. Es wird kein Konzept gesetzt: Der Freigabe-Adapter bleibt `activatable=false`, nur dass statt `visit_detail_concept_id:catalog_binding_not_verified` nun `visit_detail_concept_id:local_mapping_missing` meldet wird – fünf Blockierer sind vier, und alle vier verlangen eine klinische Freigabeperson. *(Stand 21.12.2026:
Der Resolver endet jetzt nicht mehr mit `reviewed_local_mapping_not_found`, sondern meldet
`local_mapping_pending_review` — er erreicht die Registry, findet den Kandidateneintrag und meldet ihn
als unvollständig freigegeben. Gemessen mit `--mapping-shadow --row-limit 5`: pro Feld
`movementtype: pending_review 5`, `staytypeid: pending_review 5`, `mapped 0`, keine Konzepte gesetzt.)* An den Kandidaten ohne Ziel, am einzigen Mapping-Datensatz (Kandidat 32817, `pending`, ohne `reviewed_by`/`reviewed_at`) und an `vocabulary_version: UNVERIFIED` wurde nichts geändert; es wurde auch keine Prüferidentität erfunden. `staytypeid` bleibt absichtlich `pending`; die Klassifizierung steht jetzt maschinenlesbar in `evidence.binding_status_classification` (`technical_validation: technically_validated`, `source_owner_confirmation: pending`), inklusive der Regel, dass Schlüsselevidenz nie als Bestätigung zählt. `run_orbis_catalog_discovery.py` meldet beide bestätigten Felder weiterhin als `pending_review`, weil es nur eine In-Database-Deklaration als Beweis akzeptiert; die beiden Ansichten sind bewusst verschieden.

Neu an der Engine-Oberfläche ist ausschließlich Berichtsbetrieb: `compare_visit_mapping_shadow` gibt zusätzlich `status_counts` mit den fünf `MappingStatus`-Kategorien zurück (bestehende Schlüssel unverändert), und `run_visit_occurrence_postgres_etl.py --mapping-shadow` führt denselben Vergleich read-only gegen die echten Schemas – ausgeschlossen zusammen mit `--execute`, `--authorize-single-visit-load` und `--visit-id`. Messungen nach der Konsolidierung, nur Aggregate: VISIT_OCCURRENCE mit `--mapping-shadow --row-limit 50` ergibt `mapped 0`, `unmapped 0`, `ambiguous 0`, `invalid 0`, `pending_review 50` (`local_mapping_pending_review` 50), `binding_status: verified`, `applied_to_transformation: false`, Exit 0. VISIT_DETAIL mit `--mapping-shadow --row-limit 20` ergibt pro Feld `movementtype: unmapped 20` (`reviewed_local_mapping_not_found`) und `staytypeid: pending_review 20` (`catalog_field_binding_pending_review`), aktuelle Konzepte `detail_null_type_null: 20`, `mapped_target_differs_from_current: 0`, `pipeline_load_ready: 0`, `pipeline_pending: 20`, Exit 0. Vocabulary read-only gemessen: `Visit 20211216`, `Type Concept 20260202`, `Gender` Version `NULL`; die fünf benötigten Konzepte existieren als Standardkonzepte in den erwarteten Domains (`run_vocabulary_validation.py`: `checked=5 found=5 missing=0 valid=5`), und `validate_visit_target_concepts` meldet für alle drei VISIT-Zielkonzepte `vocabulary_version_mismatch`, weil die Konfiguration bewusst `UNVERIFIED` hält.

## VISIT_DETAIL-Freigabedossier (technische Lesebereitschaft, 18.12.2026)

Für die offene Concept-Frage (Roadmap F1) gibt es jetzt ein ownbares Freigabe-Dossier:
`docs/visit_detail_concept_approval_record.md` (Datensatz-ID `VD-APPR-2026-12-18`) und dieselben Angaben
maschinenlesbar in `mappings/visit_detail_mapping.json` unter `approval_proposal`. Vorgeschlagen wird
das Concept-Paar `visit_detail_concept_id = 9201` (Inpatient Visit) und
`visit_detail_type_concept_id = 32817` (EHR) für den Umfang `movementtype = 157114` und
`staytypeid = 11`. **Freigegeben ist damit nichts:** das Dossier ist unteschrieben, `decided_by`,
`decided_at` und `decision` sind `null`, und der Block liegt bewusst außerhalb von `source_fields`,
`mappings`, `pending_target_candidates` und `concept_roles` – das sind die einzigen Schlüssel, die der
gemeinsame Engine-Loader liest. Nachweis: `--mapping-shadow --row-limit 20 --care-site-rule
station_then_department` meldet unverändert `movementtype: unmapped 20`
(`reviewed_local_mapping_not_found`), `staytypeid: pending_review 20`
(`catalog_field_binding_pending_review`), `pipeline_load_ready: 0`, `pipeline_pending: 20`,
`applied_to_transformation: false`, und der Adapter bleibt bei exakt denselben vier Blockierern.

CDM-Seitig (offizielle OMOP CDM v5.4 VISIT_DETAIL, abgerufen 18.12.2026) ist die Wiederverwendung des
Elternkonzepts ausdrücklich abgebildet: „… by setting the VISIT_CONCEPT_ID to 9201 and the
VISIT_DETAIL_CONCEPT_IDs either to 9201 or its children to indicate where the patient was in the
hospital at the time of care." Die installierte `concept_ancestor` enthält die Selbstzeile für 9201,
damit ist 9201 als Detail-Konzept im Wortsinn OHDSIscher Semantik zulässig. `*_type_concept_id` ist
eine Provenienz-Dimension; 32817 (EHR) ist die dokumentierte Bedeutung für ein elektronischen
Krankenhaus-Aktensystem.

Nachgemessen und im Dossier verifiziert (read-only, nur Aggregate): 9201 = Inpatient Visit, Visit,
Standard `S`, `invalid_reason` null, gültig 1970-01-01 bis 2099-12-31, installierte Version
`Visit 20211216`; 32817 = EHR, Type Concept, Standard `S`, gültig 2020-08-20 bis 2099-12-31,
installierte Version `Type Concept 20260202`; `run_vocabulary_validation.py` weiterhin
`checked=5 found=5 missing=0 valid=5`. Hierarchie: 9201 hat 0 Eltern, die Selbstzeile und 28
Standard-Nachkommen; die vier direkten `Subsumes`-Kinder sind 8717 Inpatient Hospital, 8971 Inpatient
Psychiatric Facility, 32760 Isolation in inpatient setting und 581384 Inpatient Nursery, 32037
Intensive Care hängt eine Ebene tiefer; unter allen 263 nutzbaren Standard-Visit-Konzepten existiert
kein Konzept für einen gewöhnlichen Stationsaufenthalt. 32817 umfasst 23 schmalere Standard-Type-
Concepts, darunter 32827 EHR encounter record und 32828 EHR episode record – beide stehen dem Prüfer
als spezifischere Alternative gegenüber.

Quellsemantik (read-only-Stichproben, 1/5000 = 686 Zeilen in 177 Fällen; 1/2000 = 1.413 Zeilen): im
Mittel 3,876 Aufenthalte pro Fall, nur 5 von 177 Fällen mit genau einer Zeile; Intervalle stets
innerhalb des Elternfalls (0 außerhalb); **0 überlappende Aufenthalte in 176 Fällen**; 1.017 von 1.022
folgen direkt aufeinander (`next.beginn = prev.ende`, 4 Lücken, 1 Überlappung); von 1.024 Übergängen
wechseln 387 die Station und 149 das Department, 637 bleiben auf derselben Station; Median 0,143 Tage,
p95 8,367 Tage, 962 von 1.413 Zeilen unter einem Tag. Lesart: eine Zeile ist ein geordnetes,
nichtüberlappendes, stationsqualifiziertes Intervall innerhalb eines stationären Falls – genau das
Bild, das der CDM für VISIT_DETAIL aus Klinik-EHR-Daten beschreibt, kein eigener klinischer Kontakt
und kein paralleler Verwaltungsdatensatz. Neu dokumentierte Datenqualitätspunkte, die vor einem Bulk
entschieden werden müssen: 10 von 1.387 Zeilen haben keinen nutzbaren Datumsrand und 2 Zeilen tragen
ein fernes Sentinel-`ende`; `ende` null wird bereits abgelehnt, für Sentinel-Werte gibt es bewusst
keine erfundene Regel.

Festgehalten ist das Dossier offline durch `tests/test_visit_detail_readiness.py` (10 Tests, ohne
Datenbank): Vorschlag existiert, ist unteschrieben und uneingeschränkt wirkungslos, exakt die zwei
 Concepts mit ihren gemessenen Werten, `vocabulary_version` weiterhin `UNVERIFIED`, Registry bleibt bei
1 Mapping / 0 freigegeben, beide Kandidaten behalten `target_concept_id: null`, der Adapter bleibt bei
den vier Blockierern und verwirft den Vorschlag auch mit übergebener Prüferangabe, und das Dossier-Dokument
selbst enthält die leere Signatursektion, die abgelehnten Alternativen und die exakten Guard-Flags.
Teststand: 309 bestandene Tests (11 übersprungene Opt-in-PostgreSQL-Tests).


## Mapping-Modus für VISIT_DETAIL (Stand 21.12.2026)

Der gemeinsame Mapping-Engine-Lauf ist jetzt an die aktive VISIT_DETAIL-Pipeline angeschlossen, ohne
die Freigabelogik zu verändern. `run_visit_detail_postgres_etl.py` erhält `--mapping-mode` mit den
Werten `shadow` (Standard) und `approved`. `shadow` ist das bisherige Verhalten: Der Resolver
berichtet nur, in die Transformation wird nichts aufgelöst. `approved` löst das Concept-Paar
automatisch auf, und zwar ausschließlich über `shared/visit_detail_mapping.resolve_approved_visit_detail_concepts`:
Concept-IDs, Prüferidentität, Prüfdatum und Provenienz werden allein aus den `LocalMappingRegistry`-Einträgen
gelesen, jedes Zielconcept gegen das installierte Vocabulary geprüft (Domain, `standard_concept = 'S'`,
`invalid_reason`, Gültigkeitsdaten, installierte Vocabulary-Version) und erst dann als
`ApprovedVisitDetailConcepts` an das bestehende Gate übergeben. Der Loader bleibt die einzige Stelle,
die Konzepte schreibt; der Adapter ist ein Umwandler, keine Abkürzung.

Zwei Quellen für dieselbe Freigabe schließt der Runner aus: `--mapping-mode approved` ist mit
`--mapping-shadow` und mit jedem `--approved-*`-Flag unvereinbar (Exit 2). Die fünf manuellen Flags
bleiben als getrennter Pfad unverändert und gelten in `shadow`-Modus genau wie vorher. Sämtliche
bestehenden Schreib-Guards sind unangetastet: Aggregatläufe schreiben weiterhin nicht, und
`run_visit_detail_single_load` verlangt weiterhin `--execute`,
`--authorize-single-visit-detail-load`, genau ein `--visit-detail-id` und `--row-limit 1`.

Verifiziert am 21.12.2026, read-only gegen die echten Schemas:
`--mapping-mode approved --row-limit 5` endet mit Exit 1 und meldet die vier bekannten Blockierer
(`visit_detail_concept_id:local_mapping_missing`, `visit_detail_type_concept_id:mapping_not_approved`,
`visit_detail_type_concept_id:reviewer_identity_missing`,
`visit_detail_type_concept_id:vocabulary_version_unverified`). Die Blockade entsteht allein aus der
Konfiguration, vor dem ersten Zeilenlesen. `--mapping-shadow --row-limit 5` meldet unverändert
`applied_to_transformation=False`, `approval_gate_bypassed=False`, `approval_activatable=False`.
`run_single_patient_end_to_end.py --candidate-scan-limit 5 --care-site-rule station_then_department`
meldet 9/9 Stufen `ok`, `writes=0`, Exit 0: Elternbesuch und Care-Site-Referenz bleiben gültig
(`references_checked=3 references_present=3`, `unit_referenced=1`), die Detailstufe bleibt
`pending_details=1 approval_pending`.

Mechanik und Freigabe sind damit getrennt nachgewiesen. Ein einmalig im Speicher signiertes Pair
(erfundene Kennung, niemals in eine Repository-Datei geschrieben) löst 9201 und 32817 gegen das
installierte Vocabulary mit 0 Blockierern auf; seit 21.12.2026 ist genau das kein Ad-hoc-Nachweis
mehr, sondern ein dauerhafter Test: `tests/test_visit_detail_mapping.py::SignedShippedConfigurationTests`
unterschreibt die Auslieferungsdatei ausschließlich im Speicher und prüft, dass dann 9201 / 32817 mit
null Blockierern aufgelöst werden — und dass dieselbe Datei auf der Platte weiterhin `pending` und
unsigniert ist. Teststand zu diesem Schritt: 334 bestandene Tests (11 übersprungene
Opt-in-PostgreSQL-Tests).

## Mapping-Einträge für das VISIT_DETAIL-Paar (Stand 21.12.2026, zweiter Schritt)

Die Projektverantwortlichen haben die Implementierung der Mapping-Konfiguration ausdrücklich
freigegeben. Umgesetzt ist damit das Aufnehmen der beiden bestätigten Kandidaten in die
Engine-gelesenen Schlüssel von `mappings/visit_detail_mapping.json` — nicht die Fachfreigabe:

- `target_concepts` enthält zusätzlich 9201 (Inpatient Visit, Domain Visit, `standard_concept = S`).
- `mappings` enthält zusätzlich `ORBIS.fall_aufenthalt.movementtype` / `157114` /
  `source_catalog_id 12511` → `target_concept_id 9201` mit `approval_status: pending`.
- `pending_target_candidates` verliert die movementtype-Zeile: diese Form ist für Quellcodes ohne
  Ziel reserviert, und 157114 hat jetzt einen Registry-Eintrag mit Ziel. `staytypeid 11` bleibt
  unverändert mit `target_concept_id: null`.
- Beide Mapping-Einträge tragen die read-only Messwerte vom 21.12.2026 als
  `installed_vocabulary_version_measured` (`Visit 20211216`, `Type Concept 20260202`).

Nicht geändert, obwohl es die Engine näher an die Freigabe gebracht hätte: `approval_status` bleibt
auf beiden Einträgen `pending`, `reviewed_by` und `reviewed_at` sind auf beiden **überhaupt nicht
vorhanden**, und `vocabulary_version` bleibt auf beiden Einträgen und beiden Zielkonzepten
`UNVERIFIED`. Die Zusage der Projektverantwortlichen ist eine Beauftragung zur Aufnahme der
Kandidaten, keine klinische Freigabe, und nichts im Repository darf sie in eine solche umwandeln;
`approved_mappings` ist weiterhin 0. Das Versionspinnen ist maskinenprüfend als Prüferhandlung
festgelegt (`tests/test_catalog_binding_consolidation.py` verlangt `UNVERIFIED` für jedes
Zielkonzept).

Messbare Wirkung, read-only gegen die echten Schemas: Der Resolver endet bei `movementtype` nicht
mehr mit `reviewed_local_mapping_not_found` (Status `unmapped`), sondern erreicht die Registry und
meldet `local_mapping_pending_review` (Status `pending_review`) — `--mapping-shadow --row-limit 5`:
`mapped 0`, `pending_review 5`, `reasons movementtype:local_mapping_pending_review 5`,
`staytypeid:catalog_field_binding_pending_review 5`, aktuelle Konzepte `detail_null_type_null: 5`,
`mapped_target_differs_from_current 0`, `pipeline_load_ready 0`, `pipeline_pending 5`,
`pending_target_candidates.configured_entries 1`, `target_concept_id_configured false`,
`applied_to_transformation false`, `approval_gate_bypassed false`, Exit 0. Der Aggregat-Trockenlauf
mit `--row-limit 5 --care-site-rule station_then_department` meldet unverändert 0 ladebereit / 5
wartend, Exit 0; der Einzelketten-Test bleibt bei 9/9 Stufen `ok`, `writes=0` und
`references_present=3`.

Der Adapter war dadurch von vier auf sechs Blockierer gewachsen — beide Rollen gleichartig blockiert,
je dreimal `mapping_not_approved`, `reviewer_identity_missing` und `vocabulary_version_unverified`.
Keiner der sechs war noch fehlende Konfiguration; alle waren Unterschriftenaktionen. Nachgewiesen ist
die Auflösung dauerhaft durch `SignedShippedConfigurationTests` (im Speicher signiert → 9201 / 32817,
0 Blockierer; Platte bleibt `pending`) sowie durch
`test_missing_signature_still_blocks_the_signed_shape` und
`test_unpinned_versions_still_block_resolution`.

## Versionspinnen für das VISIT_DETAIL-Paar (Stand 21.12.2026, dritter Schritt)

Die Projektverantwortlichen haben das Pinnen der beiden gemessenen Vocabulary-Versionen ausdrücklich
angeordnet. Umsetzung in `mappings/visit_detail_mapping.json`: `vocabulary_version` ist jetzt auf beiden
Mapping-Einträgen **und** beiden Zielkonzepten gepinnt — 9201 und sein Eintrag auf `Visit 20211216`,
32817 und sein Eintrag auf `Type Concept 20260202`. Jeder der vier Werte trägt `version_pinned_on`
(2026-12-21) und ein `version_pinning_basis`, das ausdrücklich sagt, dass das Pin kein fachliches
Freigabevorgang ist. Gepinnt ist damit exakt die installierte Version, die am selben Tag read-only
gemessen wurde — `build_approved_visit_detail_concepts` verlangt später wörtliche Gleichheit mit der
installierten Version, kann also nicht unbemerkt davon abweichen.

Ausdrücklich **nicht** gepinnt: `pending_target_candidates` (staytypeid 11 hat kein Ziel, also keine
Version) und `mappings/visit_occurrence_mapping.json` mit allen drei Konzepten und beiden Einträgen —
die VISIT_OCCURRENCE-Seite bleibt vollständig `UNVERIFIED`. Der bisherige Invariantentest
`test_vocabulary_versions_stay_unverified_in_every_pipeline` wurde deshalb ersetzt durch
`test_visit_occurrence_versions_stay_unverified_while_detail_is_pinned` (prüft beide Seiten getrennt)
und `test_pinned_detail_versions_are_not_mistaken_for_approval` (prüft: gepinnt, aber `pending`, ohne
`reviewed_by`/`reviewed_at`, mit `version_pinning_basis` gegen Fehldeutung). Das ist eine bewusste
Änderung einer maschinenprüfenden Invariante auf Anweisung der Projektverantwortlichen, keine
Reparatur.

Read-only nachgemessen, alle Aggregat: `--mapping-shadow --row-limit 5` ist **unverändert**
(`applied_to_transformation false`, `approval_gate_bypassed false`, `mapped 0`,
`load_ready 0` / `pending 5`, Gründe `movementtype:local_mapping_pending_review 5` und
`staytypeid:catalog_field_binding_pending_review 5`, `pending_target_candidates.configured_entries 1`,
Exit 0) — das Pin wirkt ausschließlich auf die Adapterliste, nicht auf die Pipeline. Der Adapter ist
von sechs auf **vier** Blockierer gefallen: je Rolle `mapping_not_approved` und
`reviewer_identity_missing`; `vocabulary_version_unverified` ist auf beiden Rollen weg.
`--mapping-mode approved --row-limit 5` verweigert genau diese vier mit Exit 1. Der Einzelketten-Test
meldet `blockers=4`, `activatable=False`, 9/9 Stufen `ok`, `writes=0`, Exit 0;
`run_all_postgres_etl.py --row-limit 5` meldet 3/3 `ok`, `writes=0`, Exit 0.

Was eine Freigabe jetzt noch braucht, ist ausschließlich die Signatur: `approval_status: approved`
plus `reviewed_by` plus `reviewed_at` auf beiden Einträgen, von einer benannten Prüferperson, die
zuvor `docs/visit_detail_concept_approval_record.md` unterschreibt. Am Pin ist sie nicht mehr
gehindert — das ist der einzige Grund, warum das Pinnen sinnvoll war, und es bleibt als
Projektnutzer-Anweisung protokolliert, damit niemand es als Freigabe lesen kann. Teststand: 340
bestandene Tests (11 übersprungene Opt-in-PostgreSQL-Tests).

## Freigabe-Entscheidung für das VISIT_DETAIL-Paar (Stand 21.12.2026, vierter Schritt)

Die Freigabe ist jetzt gefallen und ausschließlich dokumentiert: `docs/visit_detail_concept_approval_record.md`
ist mit **Entscheidung A** unterschrieben (`decided_by: Egor Porotikov`, `decided_at: 2026-12-21`,
Signaturblock §9). Entscheidung A ist genau die Annahme des vorgeschlagenen Paares 9201
(`visit_detail_concept_id`) und 32817 (`visit_detail_type_concept_id`). Die Prüferperson hat die
fachliche Einschränkung ausdrücklich bestätigt: 9201 ist ein **allgemeines** stationäres Konzept, die
eigentliche Station wird über `CARE_SITE` abgebildet, und aus einem Einheiten- oder Department-Namen
darf weder ICU noch Isolation (32760 / 32037 / 8971 / 581384) abgeleitet werden — dafür braucht es eine
neue Entscheidung. Der Freigabe-Umfang ist ausdrücklich „normale stationäre Aufenthaltsintervalle“,
das ist exakt der vorhandene Pipeline-Filter (`movementtype = 157114` **und** `staytypeid = 11` in
`validation/visit_detail_validation.py`); die Freigabe hat den Umfang also nicht erweitert.

Umgesetzt ist das in den beiden Engine-gelesenen Einträgen von `mappings/visit_detail_mapping.json`:
`approval_status: approved`, `reviewed_by: "Egor Porotikov"`, `reviewed_at: "2026-12-21"` — ergänzt um
`reviewed_as`, `decision_reference`, `approved_scope` und `approved_limitation`, damit der Umfang an der
Entscheidung selbst hängt und nicht an einer mündlichen Notiz. `approved_mappings` ist damit 2.
Der Kandidat `staytypeid` bleibt bewusst `pending` mit `target_concept_id: null`: Entscheidung A hat das
Concept-Paar für diesen Umfang freigegeben, **nicht** die Katalogbindung `staytypeid` → 85656 (dieser
Katalog ist bereits an `fall_status.fallstatus` gebunden), und `shared/vocabulary/visit_detail_contract.py`
lehnt ein Ziel auf einem `pending`-Kandidaten ohnehin ab. Der Adapter meldet damit `activatable: true`
und eine **leere** Blockiererliste.

Read-only nachgemessen, alle Aggregat, gegen die echten Schemas: `--mapping-mode approved --row-limit 5`
löst das Paar automatisch aus der Registry auf (`resolved_from=local_mapping_registry`,
`approved_by=Egor Porotikov`, `approved_at=2026-12-21`, 9201 / 32817, Vocabulary-Versionen
`Visit 20211216` / `Type Concept 20260202`), meldet `applied_to_transformation=True`,
`approval_gate_bypassed=False`, `load_ready=5`, `pending_validation=0` und in allen Qualitätsmaßen 0,
Exit 0 — ohne Schreibpfad. Derselbe Lauf mit `--mapping-shadow` bleibt unverändert ablehnend gegenüber
dem Anwenden: `applied_to_transformation=False`, `approval_gate_bypassed=False`, Zielzustand
`detail_null_type_null=5`, bei jetzt `activatable=True` und `blockers=[]`. Der Einzelketten-Test mit
`--mapping-mode approved` meldet 9/9 Stufen `ok` (Exit 0): Detail `valid_details=1 pending_details=0
approval_supplied`, `dry_run=True`, Referenzen `references_checked=3 references_present=3`,
`shadow_mapped=1`, als Grund bleibt `ORBIS.fall_aufenthalt.staytypeid:catalog_field_binding_pending_review`,
`writes=0`. `run_all_postgres_etl.py --row-limit 5` (ohne `--mapping-mode`, also `shadow`) meldet
weiterhin `load_ready=0 pending=5 approval_pending` und `writes=0` — die Signatur schaltet also keine
Aggregat-Beladung scharf, Konzepte fließen nur, wenn ein Runner ausdrücklich `approved` verlangt.
Zielzeilenzahlen nach allen Läufen: `visit_detail` 0, `visit_occurrence` 1, `care_site` 9.838,
Transaktion `read_only = on`. Die Person-Stufe liegt bei 1.640.270 Zeilen und damit über der Notiz vom
18.12.2026 (1.640.060); diese Differenz entsteht nicht durch diese Läufe und wurde nicht aufgeklärt.

Mechanik: `tests/test_visit_detail_mapping.py::SignedShippedConfigurationTests` heißt jetzt
`ShippedSignedConfigurationTests` und proof das Gegenteil von vorher — die Auslieferungsdatei ist
unterzeichnet, und erst das **Entfernen** der Signatur im Speicher bringt die vier Blockierer
(`mapping_not_approved`, `reviewer_identity_missing`, je Rolle) zurück. Dabei unterscheidet der Adapter
weiterhin genau: ein auf `pending` zurückgesetzter Eintrag, der seine Prüferfelder behält, meldet nur
`mapping_not_approved`. Teststand: 347 bestandene Tests (11 übersprungene Opt-in-PostgreSQL-Tests).

Offen bleibt nach der Freigabe dreierlei: die Katalogbindung `staytypeid` (Fachfrage, oben), der Umgang
mit `ende`-Sentinel-Werten in ferner Zukunft (2 von 1.387 Stichprobenzeilen; `ende` null lehnt der
Loader bereits ab), und die kontrollierte Einzelbeladung selbst — sie ist weiterhin nicht ausgeführt,
`dev_omop.visit_detail` ist leer.


## VISIT_OCCURRENCE an die Mapping Engine anschließen (Stand 21.12.2026, fünfter Schritt)

Freigabe des Reviewers Egor Porotikov vom 21.12.2026, dokumentiert in
`docs/visit_occurrence_concept_approval_record.md` (`VO-APPR-2026-12-21`): Katalog 85656 lid **11 ->
9201 Inpatient Visit**, lid **1 -> 9202 Outpatient Visit**, `visit_type_concept_id` -> **32817 EHR**.
Der Signatureintrag des Dossiers ist als **elektronischer Nachweis dieser Anweisung** eingetragen
(keine simulierte Unterschrift) und spiegelt die Registry-Einträge mit `reviewed_by` /
`reviewed_at`.

Umsetzung: die Herleitung läuft über `shared/visit_occurrence_mapping.py`
(`describe_visit_adapter_blockers`, `registry_visit_approval_metadata`,
`build_approved_visit_concept_rules`, `resolve_approved_visit_concept_rules`,
`ResolvedVisitConceptMapping.as_report`). Reviewer, Datum und Provenance kommen **nur** aus
`LocalMappingRegistry`-Einträgen; jedes Zielkonzept wird gegen die installierte Vokabular-Tabelle
geprüft (Standard, Domain, Gültigkeit, exakt die gepinnte Vocabulary-Version).
`transform/visit_occurrence_transform.py` enthält keine Concept-ID mehr: die Konstanten
`INPATIENT_VISIT_CONCEPT_ID`, `OUTPATIENT_VISIT_CONCEPT_ID`, `VISIT_TYPE_CONCEPT_ID`,
`INPATIENT_STATUS_ID` und `OUTPATIENT_STATUS_ID` sind entfernt. Stattdessen wird ein
`ApprovedVisitConceptRules`-Objekt injiziert; ohne es bleiben beide Concept-Spalten null und der
Validator meldet `concept_rules_missing`. Die geprüfte Priorität „11 vor 1" steht jetzt in
`concept_roles.visit_concept_id.precedence` im Configuration File, nicht im Code.

Weil VISIT_DETAIL seine Elternbesuche selbst konstruiert, löst `run_visit_detail_postgres_etl.py`
die VISIT-Regeln jetzt bei jedem Lauf aus der Registry auf und gibt sie als `visit_rules` weiter;
fehlt die Freigabe, bricht das Detail-Programm mit Exit 1 ab, statt Eltern ohne Concept fortzusetzen.
Dasselbe gilt für `run_single_patient_end_to_end.py` (Stage `visit_occurrence` / `visit_detail`
blocken sichtbar) und für `run_all_postgres_etl.py` (Stage-Report nennt
`concepts_from=local_mapping_registry approved_by=... approved_at=...`).
Der CSV-Runner `run_visit_occurrence_csv_etl.py` hat keine Datenbank; er löst offline auf und meldet
`vocabulary_verified=False` ausdrücklich.

Gelesen (read-only, 21.12.2026): Katalog 85656 hat **9** Einträge in Sprache `de`
(0 neut, 1 amb, 9 not, 10 vor, 11 stat, 12 nach, 13 teil, 20 verl, 25 bgl); die beiden freigegebenen
Lables passen zur Zuordnung (`stat` = stationär, `amb` = ambulant). Concepts: 9201 und 9202 in
Vokabular `Visit`, 32817 in `Type Concept`, alle Standard `S`, ohne `invalid_reason`; installierte
Versionen `Visit 20211216` und `Type Concept 20260202`; `run_vocabulary_validation.py` Exit 0.
Aggregat zur Klassifikation (read-only, 21.12.2026, volle Population): 1.675.821 abgeschlossene Fälle
(`falltyp = 2`), davon 1.613.080 (96,26 %) über lid 11 stationär, 201 (0,012 %) über lid 1 ambulant
und **62.538 (3,73 %) ohne einen der beiden freigegebenen Codes** — diese bleiben
`pending_classification` und werden nie geladen. Auf Zeilenebene: 5.512.244 `fall_status`-Zeilen,
davon 1.712.571 mit lid 11, 3.194.766 mit lid 1, 604.907 mit anderem oder ohne Code. Die nicht
freigegebenen Codes im Quellbestand: 10 `vor` (373.053 Zeilen / 132.861 Fälle), 12 `nach`
(126.094 / 121.526), 13 `teil` (63.519 / 62.544), 20 `verl` (42.241 / 0 abgeschlossene Fälle);
0 `neut`, 9 `not` und 25 `bgl` kommen im Quellbestand nie vor. Ein früherer 100.000-Fall-Stichproben-
Lauf (93.585 / 15 / 6.400) bleibt dokumentiert, wird aber von der Vollzählmessung ersetzt.

A/B-Vergleich auf identischem Datenframe (92 abgeschlossene Fälle / 89 Personen, read-only):
alt (Hartcodierung) und neu (Registry) liefern **deckelgleich** 92 Kandidaten, 60 `included`,
32 `pending_classification`, 30x 9201, 30x 9202, 32x null, 92x 32817. Verifikationsläufe:
`run_visit_occurrence_postgres_etl.py --row-limit 100` -> 100 gültige Besuche
(`mapping_mode=approved, concepts_applied=True`); `--mapping-shadow --row-limit 100` ->
`comparison_baseline=approved_registry_rules`, matching=100, differing=0, unresolved=0,
`approval_adapter activatable=true blockers=[]`; `--mapping-mode shadow --row-limit 100` ->
0 gültige Besuche, 100x `pending_classification` mit `concept_rules_missing`.
`run_all_postgres_etl.py --row-limit 100` -> 3/3 Stages ok, writes=0;
`run_single_patient_end_to_end.py --candidate-scan-limit 5 --mapping-mode approved` -> 9/9 Stages ok,
`concept_mapping: visit_mapping_records=3 visit_mapping_pending=0 concepts_checked=3
concepts_unusable=0`. Zielzähler unverändert (person 1.640.270, visit_occurrence 1, visit_detail 1,
care_site 9.838) — es wurde nichts geschrieben. Offliner-Guard gegen unzulässige Concepts: synthetische
Fälle mit den Codes 0, 9, 10, 12, 13, 20, 25 sowie 99, 43897 und -1 laufen bei aufgelöster Freigabe
alle als `pending_classification` (Grund `no approved inpatient or outpatient classification status`),
im gesamten Lauf erscheinen als Concepts exakt `{9201, 9202}`; ohne Freigabe erscheinen gar keine.
**VISIT_OCCURRENCE ist damit für den freigegebenen Mapping-Umfang technisch abgeschlossen**
(Dossier §9); ein Load wurde für dieses Mapping nie ausgeführt und bleibt an die Guards gebunden.

## CARE_SITE (Orga-Einheiten)

Für CARE_SITE existiert noch keine Pipeline; in PERSON, VISIT_OCCURRENCE und VISIT_DETAIL ist `care_site_id` derzeit durchgehend null.

Stand 18.12.2026, Zieltabelle gemessen: `dev_omop.care_site` ist bereits mit 9.838 Zeilen gefüllt und steht in voller Übereinstimmung mit `orgaebene`: jeder `care_site_id` trifft ein `oebeneid`, `care_site_name` gleicht in allen Zeilen `oebenename`, `care_site_source_value` gleicht in allen Zeilen `oebenekurz`, und `place_of_service_concept_id` sowie `location_id` sind durchgehend null. Die Anzahl entspricht genau der nicht-negativen `orgaebene`-Population (9.843 ohne die 5 negativen Werte), die Ziel-Tabelle enthält also die komplette Orga-Struktur. Ein eigener CARE_SITE-Loader wäre damit ein geprüfter No-Op: für die Department-und-Station-Auswahl wären 478 von 482 Einheiten schon vorhanden, die übrigen 4 tragen negative Schlüssel und fehlen im Ziel bewusst. Zwei Abweichungen sind dokumentiert: die installierte Tabelle hat kein `organization_id` und weicht damit von CARE_SITE in OMOP CDM v5.4 ab; die Vocabulary `Place of Service` ist gar nicht installiert, `place_of_service_concept_id` bleibt deshalb null. Der Wertertrag liegt jetzt in der Besuchreferenz: `coalesce(oebeneid_station, oebeneid_department)` löst für 6.400.394 von 6.400.739 Zeilen der VISIT_DETAIL-Auswahl gegen das Ziel auf, 345 Zeilen haben keine Orga-Einheit. Über alle Anwesenheitszeilen zeigen 7.385.973 auf eine negative Platzhalter-Abteilung und 42.246 auf eine negative Station; deren `care_site_id` bleibt null und wird nicht erfunden. Offen sind F4a (welche Ebene ein Besuch referenziert) und F4b (Umgang mit der fehlenden Spalte `organization_id`).

Vorausgehende Messung der Quelle (nur Aggregate): Die ursprüngliche Annahme, `fall_aufenthalt.oebeneid_*` verknüpfe `fachabteilung.fachabtid`, ist widerlegt — alle vier Spalten treffen dort 0-mal ein. Gültiges Schlüsselziel ist `orgaebene.oebeneid`, wo alle vier Spalten zu 100 % auflösen: `oebeneid_department` (14.494.138 von 19.097.135 Zeilen nicht leer, 354 verschiedene Werte), `oebeneid_station` (7.967.171 Zeilen, 128 Werte), `oebeneid_bed` (4.385.827 Zeilen, 4.887 Werte) und `oebeneid_room` (4.473.445 Zeilen, 1.402 Werte). `orgaebene` hat 9.843 eindeutige Zeilen mit 20 verschiedenen Orga-Typen; `oebenename` und `oebenekurz` sind überall belegt. Der Schlüsselbereich `-400` bis `40.932` (davon 5 negative Werte) passt in den 32-Bit-Bereich, womit `care_site_id` direkt und laufzeitunabhängig aus `oebeneid` abgeleitet werden kann. `fachabteilung` ist nur über die Brücke `oebene_fach` erreichbar und nur für 90 der 354 Department-Werte; `fachabteilung.ik_nr` ist in allen 134 Zeilen leer. `betriebsstellenid` kennt nur 2 verschiedene Werte und trägt keine ORGANIZATION-Feinheit. Offen ist die Modellentscheidung F4: welche Orga-Ebenen werden CARE_SITE-Zeilen, welcher Text wird `care_site_source_value`, und ob `place_of_service_concept_id` und `organization_id` bis zu einer Freigabe leer bleiben.

Ergänzung 18.12.2026 (CARE_SITE-Werkzeuge): Mit `run_care_site_reconciliation.py` gibt es einen read-only, rein aggregierten Abgleich zwischen den von Anwesenheiten referenzierten Orga-Einheiten und der Ziel-Tabelle. Der Lauf über die Stufen Department und Station liefert 478 stimmende Einheiten, 4 fehlende Einheiten mit negativem Schlüssel, 0 Namens- und 0 Quelltext-Abweichungen, 0 doppelte Ziel-IDs und 0 Zielzeilen ohne `orgaebene`-Treffer; das Programm endet mit 0, wenn der Bestand passt, und mit 2, wenn er Aufmerksamkeit braucht. `validation/care_site_validation.py` hält die installierte Sechs-Spalten-Form fest und dokumentiert die Abweichung nach oben (kein `organization_id`). Ein CARE_SITE-Loader wurde bewusst nicht gebaut.

Die Organisationsreferenz in VISIT_DETAIL ist zugeschaltet, aber standardmäßig aus: `--care-site-rule` akzeptiert `none` (Standard), `station`, `department` oder `station_then_department`; unbekannte Werte werden abgewiesen. Der Extraktor führt `oebeneid_station` und `oebeneid_department` mit, nicht auflösbare oder negative Einheiten bleiben null, und der Loader lehnt eine `care_site_id` ab, die in der Ziel-CARE_SITE fehlt. Der Read-only-Lauf mit `--care-site-rule station_then_department --row-limit 50` hat 50 von 50 Zeilen einer Station zugeordnet, 0 unbrauchbare Einheiten, und das Load-Gate blieb zu (0 ladebereit, 50 wartend). VISIT_OCCURRENCE schreibt weiterhin null als `care_site_id`, weil die Regel für die Auswahl einer Einheit pro Fall offen ist (F4a). Teststand: 299 bestandene Tests.

## CARE_SITE zentralisiert, Identitäts- vs. Concept-Mapping (Stand 21.12.2026, sechster Schritt)

Vor jeder Änderung wurde geprüft, ob überhaupt etwas fehlt: `dev_omop.care_site` ist bereits gefüllt
und die Reconciliation sauber. Ein Loader oder ein Concept-Eintrag wäre unnötige Arbeit gewesen;
beides wurde bewusst nicht ergänzt (`tests/test_care_site_mapping.py` erzwingt, dass `load/` keinen
CARE_SITE-Loader bekommt).

Zentralisierung: `mappings/care_site_mapping.json` ist jetzt die maßgebliche Konfiguration
(`identity_mapping` mit `care_site_id <- orgaebene.oebeneid`, `care_site_name <- oebenename`,
`care_site_source_value <- oebenekurz` als **Identitätsmapping**, Evidenzklasse
`verified_by_read_only_measurement`, `confirmed_by_source_owner` und `reviewed_by` null).
`shared/vocabulary/care_site_contract.py` validiert die Datei und `shared/care_site_mapping.py` löst
sie read-only auf (Registry, `ConceptLookup`, `VocabularyRepository` werden benutzt; angewendet wird
nichts). Die Level-Regeln für `care_site_id` (`none` / `station` / `department` /
`station_then_department`, Default damals `none` — durch CS-D2 ersetzt, siehe siebter Schritt) kommen jetzt aus dieser Datei statt aus
`transform/visit_detail_transform.py`; ein Drift-Guard vergleicht sie mit den Modul-Konstanten.
A/B: alte gegen neue Auflösung über 2.000 reale Read-only-Paare (inkl. 22/107 Nullen und negativer
Platzhalter) und 10 Randfälle, alle vier Regeln -> **0 Unterschiede**, inklusive des kompletten
19-Spalten-VISIT_DETAIL-Outputs.

Unterscheidung, warum kein Concept gesetzt wird: das `Place of Service`-Vocabulary ist in
`dev_omop` **nicht installiert** (`get_vocabulary_version("Place of Service")` -> null, 0 Concepts).
`ORBIS.orgaebene.orgatype` (20 verschiedene Werte) wird zwar von Katalog **44133** vollständig
abgedeckt (20/20 als `dbuid` und als `lid`, Sprache `de`), aber alle 20 Einträge haben `shorttext`
**NULL** und synthetische `ORGATYPE_<n>`-Lids — es gibt keine lesbare Semantik. Die Bindung bleibt
deshalb `pending` mit `mapping_code_field: null`; technische Schlüsselabdeckung ist nie eine
Bestätigung. Im Besuchskontext treten nur vier Orga-Typen auf: 44155 (206 Einheiten), 44147 (128),
44152 (84), 44161 (64).

Datenqualität (read-only, nur Aggregate, 21.12.2026): `run_care_site_reconciliation.py
--levels department,station --max-units 0` -> 482 geprüfte Einheiten, **478 aligniert**, 0 fehlen,
0 Namens-/Quellwertkonflikte, 4 negative Platzhalter fehlen im Ziel (erwartet), 0 Duplikate,
0 verwaiste Zielzeilen, Exit 0. Zielbestand: 9.838 Zeilen, 9.838 verschiedene IDs, 0 negative IDs,
0 Zeilen ohne `orgaebene`-Treffer. `fall_aufenthalt` (19.103.764 Zeilen): department 14.499.310 belegt
davon 7.388.819 negativ (3 verschiedene IDs), station 7.969.436 davon 42.251 negativ (1 ID),
bed 4.387.010, room 4.474.637, **0 Referenzen ins Leere**. Bett/Zimmer liegen außerhalb des
abgeglichenen Umfangs, sind aber zu 100 % bereits in `care_site` vorhanden (4.887 bzw. 1.402
Einheiten). Stationsnamen sind **nicht eindeutig**: 112 duplicate Namen (max. 952 Wiederholungen),
118 duplicate Quellwerte (max. 954), 0 Nullen, 805 Namen mit `(INAKTIV)`. Concepts:
`place_of_service_concept_id` in 0 von 9.838 Zeilen belegt; `location_id` überall null,
`dev_omop.location` enthält 0 Zeilen, 0 hängende Referenzen. Unbekannte Organisationstypen: 0 — jeder
Code liegt in Katalog 44133, aber 100 % der Einträge sind unbeschriftet.

End-to-End read-only: `run_single_patient_end_to_end.py --candidate-scan-limit 5 --care-site-rule
station_then_department --mapping-mode approved` -> 9/9 Stages ok, `care_site stage ok:
unit_referenced=1 target_care_site_rows=1`, `care_site:6/6` Spalten, `writes=0`;
`run_all_postgres_etl.py --row-limit 100` -> 3/3 Stages ok, `writes=0`. Es wurde keine CARE_SITE-Zeile
geschrieben, umbenannt oder neu geladen. Teststand: **399 bestandene Tests** (21.12.2026,
`python -m pytest tests`; 372 vor der CARE_SITE-Zentralisierung).

## CARE_SITE-Entscheidungen CS-D1 und CS-D2 umgesetzt (Stand 21.12.2026, siebter Schritt)

Der Projektpossessor hat zwei der sieben CARE_SITE-Fragen beantwortet; beide Antworten sind
Protokolliert, aber **nicht unterschrieben** — `approval.status` bleibt `pending`, und die
ETL-Implementierung hat keinen Prüfer-Namen, kein Prüfdatum und keine Freigabe geschrieben.

**CS-D2 — `care_site_id` wird nach `station_then_department` gefüllt.** Implementiert als
`care_site_level_rules.default_rule` in `mappings/care_site_mapping.json` (mit `decision`-Block: `CS-D2`,
`decided_on: 2026-12-21`, `previous_default: none`, `signature: not signed`) und als
`CARE_SITE_RULE_DEFAULT` in `transform/visit_detail_transform.py`; die drei Runner (`run_visit_detail_postgres_etl.py`,
`run_all_postgres_etl.py`, `run_single_patient_end_to_end.py`) nutzen denselben Standard. Zwei Guards
halten Konfiguration und Code zusammen: der Contract verwirft einen `default_rule`, den der
protokollierte Beschluss nicht deckt, und der Transformer verwirft einen Default, der von der
implementierten Konstante abweicht. Getrennt gemessen (read-only, 21.12.2026):

| Umfang | Zeilen | aus Station | Department-Ausweich | `care_site_id` gefüllt | bleibt null | Zeilen mit negativer Einheit |
| --- | --- | --- | --- | --- | --- | --- |
| Pipeline-Umfang (`movementtype = 157114 AND staytypeid = 11`) | 6.402.841 | 6.395.506 | 6.990 | **6.402.496 (99,9946 %)** | 345 | 0 |
| außerhalb des Pipeline-Umfangs | 12.700.923 | 1.531.679 | 330.034 | 1.861.713 (14,66 %) | 10.839.210 | 7.388.819 |
| ganze Tabelle | 19.103.764 | 7.927.185 | 337.024 | 8.264.209 (43,26 %) | 10.839.555 | 7.388.819 |

Loader-Sicherheit der neuen Regel, gemessen gegen das installierte Ziel: die **157** verschiedenen
Einheiten, die die Regel im Pipeline-Umfang benutzt, sind **alle 157 in `dev_omop.care_site` vorhanden**,
0 fehlen, **0 Besuchszeilen** würde der Loader wegen fehlender Referenz ablehnen. Im Pipeline-Umfang
trägt keine Zeile eine negative Einheit; die Platzhalter (CS-D3) betreffen nur den Bereich außerhalb des
transformierten Umfangs. VISIT_OCCURRENCE behält `care_site_id` null: ein Fall umfasst mehrere
Aufenthalte und die Fall-Extraktion führt keine einzelne Orga-Spalte, dort darf nichts geraten werden.

**CS-D1 — `place_of_service_concept_id` erhält die CDM-Sentinel 0 („not mapped"), keine
Place-of-Service-Terminologie.** Recorded as `column_defaults` in der Konfiguration; Concept 0 ist
gemessen `No matching concept`, `vocabulary_id "None"`, `domain_id Metadata`, kein Standardkonzept,
installierte Vocabulary-Version `v5.0 29-AUG-26`, in `target_concepts` mit `requires_standard: false`
gepinnt. Der Contract erzwingt die Trennung von formaler Spaltenentscheidung und klinischem Mapping:
`clinical_meaning: false` ist Pflicht, der Concept muss in `target_concepts` stehen (damit die
Vocabulary-Prüfung ihn bestätigt), Reviewer-Schlüssel sind verboten, und **jeder andere Wert als 0 wird
verworfen, solange `approval.status` pending ist** — ein echtes Concept kann also nicht als Default
untergeschoben werden. `mappings` bleibt leer, die Orgatype-Bindung bleibt `pending`,
`terminology_activatable` bleibt `false`, `concepts_applied` bleibt `false`. Das Berichtsfeld
`open_decisions` weist CS-D1/CS-D2 jetzt getrennt als `decided_questions` aus; offen bleiben
**CS-D3 … CS-D8** (CS-D8: die 9.838 installierten Zeilen behalten NULL, das gesetzte 0 ist ein
autorisiertes Schreiben, kein Transformer-Wechsel).

Verifikation read-only am 21.12.2026: `run_care_site_reconciliation.py --mapping-report` -> Exit 0,
`clean=true`, `place_of_service_column_default = {concept_id: 0, decision_reference: CS-D1,
clinical_meaning: false, confirmed_against_installed_vocabulary: true}`, 9 Blockierer (fachlich offen),
`approval_gate_bypassed: false`. `run_single_patient_end_to_end.py --candidate-scan-limit 5
--mapping-mode approved` **ohne** `--care-site-rule` -> 9/9 Stufen ok, `care_site stage ok:
care_site_rule=station_then_department pipeline_fills_care_site_id=1 unit_referenced=1
target_care_site_rows=1`, `writes=0`. `run_all_postgres_etl.py --row-limit 100` -> 3/3 Stufen ok,
`care_site_from_station=100`, `care_site_rule_off=0`, `care_site_unit_absent=0`,
`care_site_unit_unusable=0`, `writes=0`. `run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 50`
-> `applied_to_transformation=False`, Exit 0. Es wurde keine CARE_SITE-Zeile geschrieben, umbenannt oder
neu geladen. Teststand: **411 bestandene Tests** (21.12.2026, `python -m pytest tests`; 399 vor diesem
Schritt) — `tests/test_care_site_mapping.py` prüft jetzt beide Beschlüsse, die Sentinel-Validierung
gegen das installierte Vocabulary, die Verweigerung eines Nicht-0-Defaults bei pending und dass ein
Level-Beschluss keine klinische Freigabe ist.

## CS-D1 und CS-D2 formal documented (Stand 21.12.2026, achter Schritt)

Der Reviewer **Egor Porotikov** hat am **21.12.2026** entschieden und die förmliche Aufnahme der beiden
Beschlüsse veranlasst. Recorded sind sie als **elektronische Nachweise** dieser Entscheidungen — in
`docs/care_site_mapping_approval_record.md` §8 (Signaturblock) und neu in `decision_register` von
`mappings/care_site_mapping.json` (Version 1.2); eine Handschrift-Signatur wird nicht simuliert.

* **CS-D1:** `place_of_service_concept_id` = **0** als nichtklinischer CDM-Platzhalter („not mapped").
* **CS-D2:** `care_site_id`-Standardregel = **`station_then_department`**.
* **Umfang der Bindung (ausdrücklich):** ausschließlich CS-D1 und CS-D2. Keine der 20
  `orgatype`-Zuordnungen von Katalog 44133 ist damit freigegeben, die Katalogbindung bleibt `pending`,
  `mappings` bleibt leer, `approval.status` bleibt `pending` mit `reviewer: null`, und kein anderer
  Approval-Status im Repository wurde geändert. `terminology_activatable` bleibt `false`,
  `concepts_applied` bleibt `false`, `orgatype_concept_mappings_approved` bleibt `0`.

Der Contract hält die beiden Ebenen jetzt noch stärker getrennt: ein Beschluss-Datensatz
(`care_site_level_rules.decision`, `column_defaults[*]`) braucht `decision_scope` **und**
`scope_limitation`, darf `reviewed_by`/`reviewed_at` nur als Paar tragen und darf weder
`approval_status` noch ein `concept_id` enthalten (`_validate_decision_record` in
`shared/vocabulary/care_site_contract.py`). Der Report zeigt beide Beschlüsse über `decision_register`
mit `changes_approval_status: false`. Der neue Test
`tests/test_care_site_mapping.py::test_the_two_recorded_decisions_grant_nothing_else` beweist, dass aus
den zwei Signaturen nichts Weiteres folgt (Approval bleibt pending, `mappings` leer, Binding pending,
0 Concepts).

Zusätzlich sind **CS-D3 … CS-D8** jetzt einzeln dokumentiert (Dossier §6b) — je mit Bedeutung,
Implementierungsstand, Evidenz, Optionen, technischer Empfehlung und Auswirkung auf den Abschluss. Neue
read-only Messungen vom 21.12.2026 dafür: negative Platzhalter nach Ebene (department `-400`
7.346.568 Zeilen / 5.275.928 Fälle, station `-101` 42.251 / 41.105, department `-300` 37.854,
department `-100` 4.397; bed/room keine) mit **0 Zeilen im Pipeline-Umfang**; Gültigkeit/Namen der 157
im Umfang benutzten Einheiten (1 abgelaufene Einheit / 11.599 Zeilen, 60 mit `(INAKTIV)` /
**1.041.508 Zeilen = 16,27 %**); `ORBIS.adresse` (3.023.891 Zeilen) verknüpfbar über `adresse.oebeneid`
(969 von 9.843 Einheiten mit aktueller Adresse; von den 157 Einheiten im Umfang haben 151 eine, 6 keine,
**112 haben mehrere aktuelle Adresszeilen**, Adresstypen 1 und 99 dominieren ohne lesbare Labels);
`orgaebene.organameid` in allen 9.843 Zeilen gefüllt mit 20 verschiedenen Werten (im Umfang nur 2) und
`betriebsstellenid` in 165 Zeilen; Zielbestand `place_of_service_concept_id` NULL in 9.838, `= 0` in 0,
andere Werte in 0; `dev_omop.location` 0 Zeilen. Empfehlungen im Dossier: CS-D3 null behalten,
CS-D4 Referenz erlauben (sonst 16,27 % Geschichtsverlust), CS-D5 LOCATION nicht ins CARE_SITE-Projekt
mischen, CS-D6 Abweichung akzeptieren, CS-D7 kein Loader, CS-D8 nur als autorisiertes Einzel-Schreiben
außerhalb der Pipelines.

Teststand: **416 bestandene Tests** (21.12.2026, `python -m pytest tests`; 411 vor diesem Schritt),
`unittest discover` 416 OK. Keine Datenbank-Schreibvorgänge, keine Commits.

## CARE_SITE für das Identitätsmapping abgeschlossen (Stand 21.12.2026, neunter Schritt)

Der Reviewer **Egor Porotikov** hat am **21.12.2026** auch CS-D3 … CS-D8 entschieden. Damit sind alle
acht CARE_SITE-Entscheidungen recorded (elektronische Nachweise, Dossier §8, `decision_register` in
`mappings/care_site_mapping.json` v1.3) und **CARE_SITE gilt für das geprüfte Identitätsmapping als
technisch abgeschlossen** (`closure.status = technically_closed_for_identity_mapping`, Dossier §10).

* **CS-D3:** negative Platzhalter-IDs bleiben **NULL** und sind jetzt eine **eigene
  Data-Quality-Ursache**: der Transformer labelt `negative_unit_placeholder` (ein nicht-ganzzahliger id
  bleibt `unit_out_of_range`), der VISIT_DETAIL-Quality-Report meldet
  `care_site_negative_unit_placeholder` und `care_site_unit_out_of_range` als eigene Metriken (vorher ein
  gemeinsames `care_site_unit_unusable`).
* **CS-D4:** historische und heute `(INAKTIV)` benannte Einheiten dürfen referenziert werden, **wenn die
  Identität verifiziert ist**. Neu als `unit_reference_policy` recorded
  (`allows_expired_units: true`, `allows_inactive_named_units: true`,
  `requires_identity_verification: true` — Letzteres vom Contract nicht abschaltbar). Durchgesetzt wird
  das vom Loader-FK-Guard und gemessen von der Reconciliation. Im Scope: 1 abgelaufene Einheit
  (11.599 Zeilen), 60 `(INAKTIV)`-Einheiten (1.041.508 Zeilen), alle 157 Einheiten im Ziel vorhanden.
* **CS-D5:** `location_id` bleibt **NULL**, LOCATION ist ein eigenes Projekt. Keine Extraktion hinzugefügt.
* **CS-D6:** fehlende `organization_id` ist **dokumentierte Schemaabweichung**, `cdm_deviations` trägt
  jetzt `status: accepted_known_deviation` mit `action: documented only; no DDL change and no
  repopulation`. Keine DDL.
* **CS-D7:** **kein CARE_SITE-Loader**; `run_care_site_reconciliation.py` bleibt Pflichtprüfung und steht
  jetzt in `closure.required_checks`.
* **CS-D8:** das UPDATE NULL → Concept 0 ist **nur vorbereitet** in `prepared_changes` (Statement,
  Vorbedingungen, Verifikation, geplante 9.838 Zeilen gemessen) mit `execution_authorised: false`. Der
  Contract verwirft einen Prepared-Change, der Ausführungsvollmacht behauptet; der neue Test
  `test_no_care_site_write_path_exists_anywhere` beweist, dass keine Quelldatei `care_site` updatet.
  **Nichts wurde ausgeführt.**

Neue Tests: `test_closure_is_recorded_without_closing_the_terminology`,
`test_cs_d4_policy_keeps_identity_verification_mandatory`,
`test_cs_d8_change_is_prepared_but_never_authorized_here`,
`test_no_care_site_write_path_exists_anywhere`; der bisherige
`test_the_two_recorded_decisions_grant_nothing_else` heißt jetzt
`test_the_recorded_decisions_grant_nothing_else` und prüft alle acht Beschlüsse (Reviewer + Datum +
`changes_approval_status: false` + Umfangsbindung, trotzdem `approval.status` pending, `mappings` leer,
Binding `pending`, 0 Concepts). Teststand: **420 bestandene Tests** (21.12.2026,
`python -m pytest tests`; `unittest discover` 420 OK).

**Ausdrücklich offen bleiben** die terminologische Klassifikation (alle 20 `orgatype`-Codes pending,
`Place of Service` nicht installiert, Katalog 44133 ohne Labels), `place_of_service_source_value`,
LOCATION (CS-D5) und die CS-D8-Ausführung. Der Abschluss des Identitätsmappings schließt nichts davon
ein. Keine Datenbank-Writes, keine Bulk-Loads, keine bestehenden `care_site_id` geändert, keine Commits.

## VISIT_OCCURRENCE `care_site_id` nach CS-D9 umgesetzt (Stand 21.12.2026, zehnter Schritt)

Der Reviewer **Egor Porotikov** hat am **21.12.2026** zusätzlich entschieden, welche Orga-Einheit
`dev_omop.visit_occurrence.care_site_id` füllt (Bestätigung an die ETL-Implementierung vom selben Tag,
recorded als **CS-D9**, Dossier §6c und `decision_register`). Damit ist die frühere Position aus dem
neunten Schritt — „VISIT_OCCURRENCE behält `care_site_id` null" — ausdrücklich überholt; CS-D2
(`station_then_department`) bleibt für VISIT_DETAIL unverändert.

* **Regel:** erste gültige Station des Krankenhausfalls. Alle Aufenthaltsabschnitte des Falls
  (`ORBIS.fall_aufenthalt` verknüpft über `fallid`) werden sortiert nach `beginn` (Aufenthalt ohne
  `beginn` zuletzt) und bei gleichem Beginn nach dem Primärschlüssel `fallaufenthaltid`; die erste
  `oebeneid_station`, die eine positive vorzeichenbehaftete 32-Bit-Ganzzahl ist **und** in
  `dev_omop.care_site` existiert, gewinnt. Keine gültige Station → NULL. Kein Abteilungs-Fallback,
  keine erfundene Referenz, **kein Concept und keine Concept-Änderung**.
* **Zentral gespeichert:** `visit_occurrence_unit_rule` in `mappings/care_site_mapping.json` (v1.4) mit
  Entscheidung, Reviewer, Datum, `decision_scope`, `scope_limitation`, `clinical_meaning: false` und
  `changes_approval_status: false`. Der Contract verweigert: andere Spalten als `oebeneid_station`,
  abschaltbare Positivitäts- oder Zielprüfung, `no_valid_unit_action` ungleich `null`, Sortierung nach
  Textfeldern, `nulls first`, fehlender stabiler Tie-Break, ein Concept-Feld im Block, ein Scope ohne
  Hinweis auf VISIT_DETAIL und ein `changes_approval_status: true`.
* **Implementierung:** `extract/visit_care_site_postgres_extract.py` (read-only; Zeilengrenze wirft statt
  zu kürzen), `transform/visit_occurrence_care_site.py` (reine Auswahl),
  `shared/visit_care_site_resolution.py` (Orchestrierung), Anwendung über
  `transform_visit_occurrence(..., care_site_assignments=...)`, ohne Zuordnung bleibt
  `_care_site_state = case_units_not_extracted`. Der VISIT_OCCURRENCE-Loader lehnt eine `care_site_id`
  ab, die nicht in `CARE_SITE` existiert; die Validierung verwirft eine nicht-positive Referenz als
  ungültigen Datensatz. Aggregierte Zustände stehen jetzt in den Quality-Records
  (`care_site_state`) und in den DQ-Metriken `care_site_from_first_station`,
  `care_site_negative_station_placeholder_cases`, `care_site_station_absent_in_target_cases`,
  `care_site_case_units_unresolved`.
* **Gemessen (read-only, 21.12.2026, alle abgeschlossenen Fälle):** 1.675.821 Fälle mit 10.040.317
  Aufenthalten; **1.675.683 Fälle (99,9918 %) erhalten die erste gültige Station**, 138 Fälle haben
  keinerlei Station und bleiben NULL; 0 Fälle mit ausschließlich negativen Platzhaltern; **0 positive
  Stations-IDs fehlen in `dev_omop.care_site`** (die Zielprüfung hat also nie auf eine spätere Station
  verschoben); 126 verschiedene Stationen; 36.974 Fälle mit mindestens einem Aufenthalt ohne `beginn`.
* **Verifikation an der Stichprobe (100 Fälle, read-only):** 866 Aufenthaltszeilen, 58 verschiedene
  Stationen (alle installiert), 100 × `first_valid_station`, 0 negative oder unzulässige IDs, 0 IDs ohne
  Zielreferenz, **0 Abweichungen gegen eine unabhängige SQL-Implementierung derselben Regel**,
  identische Zuordnung beim zweiten Lesen, `visit_concept_id` / `visit_type_concept_id` unverändert,
  Zielzähler unverändert (`care_site` 9.838, `visit_occurrence` 1, `person` 1.640.270,
  `visit_detail` 1), `writes=0`. `run_visit_occurrence_postgres_etl.py --mapping-mode approved
  --row-limit 100` meldet jetzt zusätzlich `case care_site states (rule=CS-D9, attendances_read=866,
  verified_units=58): {"first_valid_station": 100}`.
* **Tests:** neu `tests/test_visit_occurrence_care_site.py` (38 Checks: Contract-Verweigerungen,
  Adapter-Invarianten, Auswahlsemantik inkl. Tie-Break/Negativ/Absent/NULL-`beginn`/unverifiziert,
  Transform inkl. „Concepts unverändert", Validierungs-Guard, Loader-Guard, SQLite-End-to-End der
  Auflösung). Teststand: **459 bestandene Tests** (`python -m pytest tests`, 11 Opt-in-Tests skipped;
  `python -m unittest discover -s tests` 459 OK).
* **Unverändert geblieben:** keine Änderung an `dev_omop.care_site`, kein CARE_SITE-Loader, keine
  Datenbank-Writes, keine Bulk-Loads, keine Commits.

## Technischer Abschluss: CARE_SITE und VISIT_OCCURRENCE validiert (Stand 21.12.2026, elfter Schritt)

CS-D9 ist **als validiert festgestellt**; damit gelten CARE_SITE und VISIT_OCCURRENCE für ihre
nachgemessenen Umfänge als technisch abgeschlossen. Es wurde **keine weitere Mapping-Regel verändert**
(keine Änderung an `mappings/visit_occurrence_mapping.json`, `mappings/visit_detail_mapping.json` oder an
einem Guard/Scope in `mappings/care_site_mapping.json`), es gab **keine Datenbank-Writes**, **keine
Bulk-Loads** und **keine Commits oder Pushes**. Prüfprotokoll: Dossier §11 von
`docs/care_site_mapping_approval_record.md`.

* **Testdokumentation:** **459 bestandene Tests** (`python -m pytest tests`, 11 Opt-in-PostgreSQL-Tests
  skipped; `python -m unittest discover -s tests` = 459 OK) am 21.12.2026. Davon pinschen
  `tests/test_visit_occurrence_care_site.py` 38 Checks für CS-D9,
  `tests/test_care_site_mapping.py` 47 Checks für CS-D1 … CS-D8 und den Loader-Guard,
  `tests/test_care_site_reconciliation.py` die Reconciliation.
* **Gemessene CARE_SITE-Abdeckung:** VISIT_OCCURRENCE **1.675.683 von 1.675.821 abgeschlossenen Fällen
  = 99,9918 %** mit der ersten gültigen Station (10.040.317 gelesene Aufenthalte), 138 Fälle ohne
  Station verbleiben NULL, **0 positive Stations-IDs fehlen in `dev_omop.care_site`**, 126 verschiedene
  Stationen; VISIT_DETAIL im Pipeline-Scope 6.402.496 von 6.402.841 Zeilen = 99,9946 %, 345 NULL, alle
  157 benutzten Einheiten im Ziel; Zielbestand 9.838 `care_site`-Zeilen = 9.838 distinct IDs, 0 Duplikate,
  0 negative IDs, 478 von 482 referenzierten Einheiten deckungsgleich (4 = CS-D3-Platzhalter).
* **Einschränkungen:** siehe Dossier §11 — `place_of_service_concept_id` weiterhin NULL in allen 9.838
  Zeilen (CS-D8 nicht autorisiert), terminologische `orgatype`-Klassifikation ungenehmigt, LOCATION
  eigenes Projekt, 138 Fälle ohne Station ohne Abteilungs-Fallback, Aufenthalt ohne `beginn` sortiert
  zuletzt, CS-D6 bleibt dokumentierte Abweichung.
* **Dokumentationswiderspruch (bereits in `AGENTS.md` markiert, jetzt nachgemessen):**
  `dev_omop.visit_detail` enthält eine Zeile (`visit_detail_id` 10518, Concepts 9201/32817,
  `care_site_id` 17062, Elternbesuch 6350), obwohl `AGENTS.md` und dieser Bericht festhalten, dass
  `load/visit_detail_load.py` nie gegen `dev_omop` ausgeführt wurde. Die Herkunft dieser Zeile ist vor
  der nächsten VISIT_DETAIL-Beladung zu klären; in diesem Schritt wurde nichts geschrieben.

### Projektstatus der vier Domänen (Stand 21.12.2026)

| Domäne | Concept-/Regelstand | Technik | Verifikation | Offen |
| --- | --- | --- | --- | --- |
| **PERSON** | Gender-Werte freigegeben (13061→8532, 13062→8507, Prüfer „user-provided"); Spalten-Bindung `natperson.sex` → Katalog 13060 bewusst **nicht** konfiguriert | 18-Spalten-Vertrag, ID-Normalisierung auf vorzeichenbehaftete 32-Bit-Integer, ganzzahlige Tages-first-Datierung, kein Imputieren von Geburtsdaten; Load nur über kontrollierten Einzel-Pfad | 459 Tests; reale Einzelbeladung je einmal geprüft; Zielbestand 1.640.270 Personen; read-only-Kettenläufe `writes=0` | Quellenbestätigung der `sex`-Katalogbindung; `--execute`-Pfad von `run_person_load.py` (CSV-Loader ohne Einzel-Autorisierung) bleibt gegen das Datalake tabu |
| **VISIT_OCCURRENCE** **abgeschlossen (Umfang: freigegebene Codes + CS-D9)** | 11→9201, 1→9202, Typ-Concept 32817, Precedence [11,1]; Registry ist einzige Quelle (`--mapping-mode approved` ist Default) | 17-Spalten-Vertrag; `care_site_id` nach CS-D9 = erste gültige Station des Falls (Contract-Guards: nur `oebeneid_station`, Positivität und Zielprüfung nicht abschaltbar, Sortierung nur `beginn` + `fallaufenthaltid`); Loader-FK-Guard gegen `PERSON` und `CARE_SITE` | 459 Tests; 100-Fall-Run 100 × `first_valid_station` mit 0 Abweichungen gegen unabhängige SQL-Implementierung; `--row-limit 100` und Kettenlauf `writes=0` | Statuscodes 0, 9, 10, 12, 13, 20, 25 bleiben unklassifiziert (Fälle werden nicht geladen); `fallnr` als `visit_source_value`; optionale VISIT-Zuordnungen |
| **VISIT_DETAIL** (Prototyp) | Concept-Paar 9201 / 32817 freigegeben (Entscheidung A, Dossier `VD-APPR-2026-12-18`), umfanggebunden auf movementtype 157114 AND staytypeid 11 | 19-Spalten-Vertrag; `care_site_id` nach CS-D2 `station_then_department`; Loader existiert, verlangt Elternbesuch im Ziel und lehnt fehlende `CARE_SITE`-Referenzen ab | ausschließlich synthetisch (SQLite) verifiziert, inkl. 25 Ketten-Tests; Read-only-Kette 9/9 ok | kontrollierte Einzelbeladung gegen `dev_omop`; Katalogbindung `staytypeid` → 85656 bleibt pending; `ende`-Sentinel-Regel; **Herkunft der bestehenden Zielzeile 10518 klären** |
| **CARE_SITE** **abgeschlossen (Identitätsmapping)** | CS-D1 … CS-D9 recorded, **CS-D9 validiert**; terminologisch nichts freigegeben (`mappings` leer, `approval.status` pending) | Zielbestand identitätsgleich mit `orgaebene`; bewusst **kein** Loader (`test_no_care_site_write_path_exists_anywhere`); `unit_reference_policy` erzwingt Identitätsprüfung; CS-D8 nur vorbereitet | Reconciliation exit 0, `clean=true`; Abdeckung wie oben gemessen; alle Zielzähler unverändert | `place_of_service_concept_id` NULL in 9.838 Zeilen (CS-D8-Ausführung nötig), `orgatype`-Klassifikation, LOCATION, CS-D6-Abweichung akzeptiert |

Der Abschluss jeder Domäne ist umfanggebunden und schließt nichts anderes ein: keine Fachfreigabe wurde
durch Technik ersetzt, kein Concept wurde erfunden, und kein Write wurde ausgeführt.

## CONDITION_OCCURRENCE Phase 1: ORBIS-Diagnosequellen analysiert (Stand 21.12.2026, zwölfter Schritt)

Neues Projektziel CONDITION_OCCURRENCE. Phase 1 ist **reine Quellanalyse** – bewusst ohne Transformer,
ohne Loader, ohne Mapping-Datei. Ergebnis: `docs/condition_occurrence_source_analysis.md`. Alle Zahlen sind
read-only Aggregate (`SET TRANSACTION READ ONLY`), Datenstand 21.12.2026 04:35.

* **Diagnosekette festgestellt (3 Tabellen, 48,7 Mio. Zeilen):** `diagnosen` (416.421 Master: `diagnr`,
  `diagbez`, Version über `diagtypid`; `diagnoseid` wie `(diagnr, diagtypid)` eindeutig gemessen),
  `fall_diagnosen` (15.292.756 Fallzeilen, `falldiagnosenid` eindeutig, **kein eigenes Datum**),
  `fall_diag_arten` (32.954.372 Klassifikationszeilen mit `hauptneben`, `diagartid`, `storno*`, `verdacht`,
  `todesursache`, `oebeneid` und **`feststdatum` in 100 % der Zeilen**). Wörterbücher: `diagnosetyp`
  (30 Katalog-/ICD-10-GM-Versionen), `diagnoseart` (13 Diagnosearten), `diag_detail_typ` (8).
* **Ausgeschieden mit Messbeleg (nicht nach Namen):** `catalogdef`/`catalogtext`/`bendefkatalog`
  (`diagnosistype` trifft in **0** von 32.954.372 Zeilen), `hlglied`/`hlst` (Labor, nicht ICD-Hierarchie),
  `fall_drg` (nur ICD-Aggregatwerte), `fall_icpm`/`op*` (Prozeduren), `tmp_trino_*` (Replika-Artefakte).
* **Beziehungen gemessen:** `fall_diagnosen→diagnosen` 100 %; `→fall` 96,64 % (513.710 Fehltreffer);
  `fall_diag_arten→fall_diagnosen` 100 %; `→fall` 96,12 %; Patienten 1.016.409, davon 99,93 % in
  `dev_omop.person`; `oebeneid` 32.513.729 = **100 %** in Ziel-CARE_SITE. Quelle deklariert **0** PK/FK.
* **Versionen:** `diagtypid` trägt die ICD-10-GM-Version (2026 = 831.649 Zeilen, 2022–2026 zusammen
  4.248.227 = 27,8 %, Rest ≤ 2021); 21.861 von 29.209 Codes in mehreren Versionen → Schlüssel ist
  `(diagnr, diagtypid)`. Ziel: nur **`ICD10GM 2026`**, **kein** Standard-Concept darin, Zielkonzepte liegen
  über `Maps to` in SNOMED (18.141 Condition-Ziele, 1.985 Konzepte mehrdeutig).
* **Abdeckung (zeilengewichtet):** 83,90 % gültiges Condition-Concept, davon 79,75 % mit eindeutigem
  Standard-Ziel, 2,44 % mehrdeutig, 1,70 % ohne `Maps to`; 15,25 % Codes außerhalb der Condition-Domain
  (92,1 % Kapitel Z); 0,81 % nur verworfen; 0,036 % Code fehlt (5.520 davon heilen durch exakten
  Dolch/Stern-Strip). Die alte Roadmap-Zahl 57,5 % ist die Presence **aller** Master-Codes und für die
  loadbare Menge nicht maßgeblich.
* **Offen:** CD-D1 … CD-D12 (Auswahl, Haupt/Neben, Datierung, Domain-fremde Codes, Mehrdeutigkeit,
  Versionstragweite, Condition Status, Besuchsreferenz, Type Concept, ID-/Batch-Verfahren, unklare Felder,
  Sonderzeichen). Nichts davon ist entschieden; kein Reviewer genannt.
* **Sicherheit:** keine Datenbank-Writes, keine Bulk-Loads, kein Export von Patientendaten, keine Commits
  oder Pushes; Zielzähler unverändert (`condition_occurrence` 0). Teststand unverändert 459 Tests.

## CONDITION_OCCURRENCE Phase 2: Readiness-Messwerkzeug und CD-Entscheidungsdossier (Stand 21.12.2026, dreizehnter Schritt)

Phase 2 bleibt **read-only**: kein Transformer, kein Loader, keine Mapping-Datei, keine Freigabe. Neu
sind das wiederholbare Messwerkzeug und das Entscheidungsdossier
`docs/condition_concept_approval_record.md` (CD-D1 … CD-D12 mit Evidenz, Optionen, Empfehlung und
Auswirkung; Signaturblock bewusst leer).

* **Neue Module:** `extract/condition_occurrence_postgres_extract.py` (read-only, Personendecke 100,
  Zeilengrenzen werfen fail-loud), `shared/condition_mapping_analysis.py` (12 Code-Zustände je
  `(diagnr, diagtypid)` über `ConceptMapper`/`ConceptLookup`/`VocabularyRepository`, Approval-Gate mit
  `LocalMappingRegistry`), `reporting/condition_report.py` (reine pandas-DQ-Kennzahlen),
  `run_condition_occurrence_readiness.py` (Runner ohne `--execute`, ohne Autorisierung, ohne Record-ID;
  `--scope sample|population|both`).
* **Ausgeführt und verifiziert:** `--scope population` (Populationsaggregate, reproduziert Phase 1 auf
  die Zeile: 12.830.255 = 83,90 % gültiges Condition-Concept, 12.196.663 = 79,75 % eindeutiges
  Standard-Ziel, 373.544 = 2,44 % mehrdeutig, 260.048 = 1,70 % ohne `Maps to`, 2.332.305 = 15,25 %
  domänenfremd, 124.629 nur verworfen, 5.567 Code fehlt) und `--scope sample --person-limit 15`
  (160 Codes, 319 Zeilen, 87,77 % Paare mit eindeutigem Standard-Ziel, 9 mehrdeutige Paare ohne jede
  Auswahl, 29 Paare mit Ziel außerhalb der Condition-Domain).
* **Neue Messungen:** `(diagnr, diagtypid)`-Paare in den Daten **173.889** (gegenüber 16.787 Codes);
  513.710 Diagnosen-Zeilen (3,36 %) ohne `fall`-Zeile; **6** Diagnosen-Zeilen mit Elternbesuch im Ziel;
  Stichprobe: 35 von 86 Fällen mit mehreren aktiven `H`-Zeilen, 12,64 % Storno, `verdacht` nur
  `G`/`V`/`Z`/`A`; Spaltentypen `fremddiagid` (varchar, 99,999 % gefüllt), `fallid_trans` (nie NULL),
  `sortnr` (nie gefüllt), `nostatistics` (ein Wert), `zuord` (33 Werte, 100 % gefüllt).
* **Operativer Befund:** jeder Vokabular-Leszugriff gegen `dev_omop` kostet gemessen 0,6–1,3 s, eine
  Einzelcode-Auflösung also ≈ 3 s je Code (1.143 Codes ≈ 57 min). Deshalb ist die Einzelcode-Auflösung
  durch `--max-resolved-codes` (Default 200) gedeckelt und prüft vor dem ersten Leszugriff; die
  Populationsvariante rechnet klassenweise in der Datenbank.
* **Teststand:** 34 neue synthetische Offline-Tests (`tests/test_condition_readiness.py`,
  `tests/synthetic_condition_db.py`, In-Memory-SQLite, ohne `.env`). Gesamt: **493 passed, 11 skipped**
  (`pytest tests`) bzw. **493 OK** (`unittest discover`).
* **Sicherheit:** alle Läufe in `read_only_connection`; Zielzähler unverändert (`person` 1.640.270,
  `visit_occurrence` 1, `visit_detail` 1, `care_site` 9.838, `condition_occurrence` **0**, `location` 0);
  keine personenbezogenen Exporte (Logzeilen sind aggregat- und codefrei, durch Test erzwungen);
  `mappings/condition_occurrence_mapping.json` existiert weiterhin **nicht**; keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 2.1: Entscheidungsvorlage und ausführbarer Regel-Nachweis (Stand 21.12.2026, vierzehnter Schritt)

Phase 2.1 bleibt **read-only** und verändert die Phasengrenze nicht: weiterhin kein Transformer, kein
Loader, keine Validierung, keine Mapping-Datei, keine Freigabe, kein Reviewer. Neu ist, dass CD-D1 …
CD-D12 als **zwölf bestätigbare Einzelregeln** vorliegen und dass diese Regeln ausführbar nachgewiesen
sind, ohne etwas freizugeben.

* **Dossier erweitert** (`docs/condition_concept_approval_record.md`, kein neues Dokument): §2.4 … §2.8
  neue Messungen, **§8 Entscheidungsvorlage** (je CD ein fett gesetzter Regeltext mit gemessener Folge
  und der Alternative bei Nichtbestätigung), **§9** was der Nachweis zeigt und was nicht, **§10**
  Einzelbestätigungstabelle mit Spalte für eine abweichende Fassung, **§11** die Abfragen zu §2.4 … §2.8
  (wiederholbar). §6 bleibt leer und verweist jetzt auf §10.
* **Ausführbarer Nachweis, ausschließlich in `tests/`:** `tests/condition_rule_examples.py` (die Regeln
  als reine Funktionen) und `tests/test_condition_rule_demonstration.py` (34 Tests, ein Block je CD,
  gegen die synthetische Vokabular-Kette). Ein Test prüft, dass `transform/`, `load/`, `validation/` und
  `mappings/` frei von CONDITION-Code bleiben und die Mapping-Datei fehlt.
* **Neue Messungen (Aktivebene, alle Aggregate):** von 32.954.372 Klassifizierungszeilen sind
  29.670.401 aktiv; davon 23.393.588 (78,84 %) mit eindeutigem Standard-Ziel, 677.936 (2,28 %)
  mehrdeutig, 522.462 (1,76 %) mit gültigem Concept ohne `Maps to`, **0** mit nur ungültigen Zielen,
  5.076.415 (17,11 %) ohne gültiges Condition-Concept — die Klassen summen exakt.
* **CD-D1/D2:** Artentabelle mit aktiv/storniert/`H`/`N` je `diagartid`; die Spaltensummen reproduzieren
  §2.1 exakt. 2.057.913 der 4.198.883 Fälle mit aktiver Hauptdiagnose haben mehrere; kein Tie-Break
  entscheidet mehr als die Hälfte (Art 5: 1.579.564, lässt 62,3 % offen). `hauptneben` ist in jeder
  aktiven Zeile `H` oder `N`; 96,8 % der aktiven Verdachtszeilen gehören zu Art 10.
* **CD-D3:** in abgeschlossenen Fällen liegen 98,76 % der Zeilen im Fenster `[aufndat, entldat]`,
  328.386 (1,24 %) außerhalb. In der 100-Personen-Stichprobe sind 1.015 von 7.301 eindeutig auflösbaren
  Zeilen (13,9 %) Fälle **ohne Entlassdatum** — das Fenster ist dort nicht prüfbar, was die
  offene-Fall-Klausel in der Regel nötig macht.
* **CD-D6:** 24 benutzte Versionen (id 21 = 2004 … id 43 = 2026 BfArM), 13.049 in Fällen benutzte Codes
  in 173.889 Paaren, 6.616 Codes in > 15 Versionen; Anteil eindeutiger Ziele je Version 74,52 – 82,18 %
  (nahezu konstant), aber **alle** 124.629 nur-verworfen-Zeilen liegen in Versionen ≤ 2021.
* **CD-D7/CD-D9:** 62 beobachtete Kombinationen `diagartid × hauptneben × verdacht` (7 ≥ 1 Mio,
  20 < 100); 22 installierte Condition-Status-Konzepte, deren `vocabulary`-Eintrag **keine** Version
  trägt; 81 Type-Concepts (`Type Concept 20260202`).
* **CD-D10:** `falldiagartid` ist in allen 32.954.372 Zeilen eindeutig, Bereich 10.023 … 39.238.164,
  deutlich innerhalb der 32-Bit-Grenze. Die frühere Hash-Empfehlung ist damit **überholt**; die Regel
  lautet Identität (`condition_occurrence_id = falldiagartid`), Doppelung = Konflikt, nie Update.
* **100-Personen-Batch unter den empfohlenen Regeln:** 6.155 von 9.200 aktiven Zeilen (66,90 %)
  bestehen alle Regeln gleichzeitig; die restlichen eindeutigen Zeilen sind nach Grund aufgeschlüsselt
  (103 nach Entlassung, 24 vor Aufnahme, 4 Person fehlt, 1.015 offener Fall).
* **Teststand:** 34 neue Offline-Tests. Gesamt: **527 passed, 11 skipped** (`pytest tests`).
* **Sicherheit:** alle Abfragen in `read_only_connection`; Zielzähler unverändert (`person` 1.640.270,
  `visit_occurrence` 1, `visit_detail` 1, `care_site` 9.838, `condition_occurrence` **0**, `location` 0);
  keine personenbezogenen Ausgaben; `mappings/condition_occurrence_mapping.json` existiert weiterhin
  nicht; keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 2.2 und Phase 3: Nachmessung und Maschinerie bei geschlossener Gate (Stand 22.12.2026, fünfzehnter Schritt)

Phase 2.2 war rein dokumentarisch: Dossier **§12** hält die read-only Nachmessung zu CD-D3
(NOT-NULL-Kollision von `condition_start_date` in der installierten Zieltabelle), CD-D6
(Auflösung je Catalog-Version gegen `ICD10GM 2026`; deprecated-only-Anteil bis 4,22 % in Versionen
≤ 2009, 0.00 in 2022–2026), CD-D9 (Kandidaten leben in Vocabulary `Condition Type`, 114 Konzepte,
Versionszeichenkette NULL; 32817 ist `Type Concept` und damit abgelehnt) und die Ziel-Form fest.

Phase 3 hat die **Maschinerie hinter der Gate** gebaut — weiter ohne Loader, ohne `--execute`, ohne
Schreiben, ohne eine einzige Freigabe:

* **`mappings/condition_occurrence_mapping.json` existiert jetzt als pending/inert Scaffold:**
  `approval.status` pending ohne Signatur, `terminology_activatable` false, alle zwölf CD-Regelvorschläge
  pending, ein Registry-Record für den Typ-Concept-Vorschlag 32020 pending ohne Reviewer, gepinnt auf
  `"Condition Type unversioned (measured 2026-12-22)"`, `version_compatibility` mit 25 pending und
  0 bestätigten Catalog-Versionen (CD-D6: ein identischer Code-String beweist nie Kompatibilität).
  Die beiden alten Guard-Tests sind umgeschrieben auf genau diesen Zustand (existiert, aber inert;
  Loader fehlt; Rule-Beispiele bleiben in `tests/`).
* **Neue Module:** `shared/condition_occurrence_mapping.py` (Adapter mit strikter
  Konfigurationsvalidierung, Blocker-Bericht, Approval-Gate `resolve_approved_condition_concepts`,
  `(Code, Version)`-Resolver mit Pro-Code-Vokabular-Cache und CD-D6-Versionsgate; CD-D12-Dolch-Regel
  standardmäßig AUS; 32817 wird vom Datentyp grundsätzlich abgelehnt),
  `transform/condition_occurrence_transform.py` (CD-D1 Auswahl, CD-D2Annotation ohne Ranking, CD-D3
  Fenster + Offene-Fall-Klausel mit Verfallsdatum-Verwerfung, CD-D10 ID-Normalisierung und
  Konfliktzähler; ohne freigeschaltetes Gate wird **kein** Concept geschrieben),
  `validation/condition_occurrence_validation.py` (16-Spalten-Contract = gemessene installierte
  v5.3-Form mit `condition_status_source_value` statt `stop_code`/`verified_status`/`verify_source`;
  NOT-NULL-Wächter; Concept 0 bleibt pending (CD-D5); Typ-Concept nur aus dem Gate (CD-D9);
  Status bleibt NULL (CD-D7); Elternbesuch fehlend ⇒ pending (CD-D8); Doppel-ID ⇒ Konflikt (CD-D10)),
  Reporting-Erweiterung (nur Aggregate) und `extract_condition_case_windows` (CD-D3-Fenster, read-only).
* **Contract-Abweichung gemessen:** die installierte Tabelle ist die **16-Spalten-v5.3-Form** (kein
  `stop_code`, kein `verified_status`/`verify_source`, dafür `condition_status_source_value`; alle
  Kennungen INTEGER) — dieselbe installierte Abweichung wie bei `care_site`; der Contract spiegelt die
  Messung, nie den CDM-Text.
* **Messender Kettenlauf (read-only, 5 Personen):** 62 Fälle / 110 Diagnosen / 180 Klassifizierungen;
  166 aktiv / 14 storniert; Datum 84 × im Fenster, 96 × Offene-Fall-Untergrenze, 0 verworfen; Eltern
  180 × fehlend (CD-D8); 47 Codes: 172 Zeilen eindeutig auflösbar, 8 außerhalb der Condition-Domäne,
  0 mehrdeutig; Versionskompatibilität 180/180 pending; **0 Concepts angewandt, 0 ladebereit,
  0 geschrieben**; Zielzähler unverändert (`condition_occurrence` 0). Die 100-Personen-Stichprobe
  überschreitet mit ≈1143 verschiedenen Codes den Pro-Code-Deckel (200) und bleibt strukturell.
* **Dossier:** §13 dokumentiert den Stand als technischen Rekord; §6 und §10 bleiben leer, keine
  Signatur wurde ergänzt. Approvtes Verhalten wird ausschließlich mit injizierter synthetischer
  Konfiguration getestet; keine Prüfung ändert eine ausgelieferte Datei.
* **Teststand:** 28 neue Offline-Tests, Gesamt **555 passed, 11 skipped** (`python -m pytest tests`);
  keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 4: Fachfreigabe CD-D1 … CD-D12 und approved-Modus (Stand 22.12.2026, sechzehnter Schritt)

**Freigabe:** Egor Porotikov bestätigte am 22.12.2026 ausdrücklich alle zwölf Regeln
(„mit den genannten Einschränkungen") und gab das Typ-Concept **32020** („EHR encounter diagnosis")
für **fallbezogene EHR-Diagnosen** frei. Aufzeichnung: Dossier **§10** (zwölf Einzelbestätigungen,
Ergänzungstabelle mit Concept-id, Geltungsumfang, Statustabelle „nicht geliefert", Strip „aus"),
**§6** (Signaturblock) und neu **§14** (Freigabeübersicht mit Scope, Einschränkungen und
verbleibenden Blockern).

* **Registry aktiviert:** `mappings/condition_occurrence_mapping.json` auf `approval.status
  approved`, `signed_by: Egor Porotikov`, `signed_at: 2026-12-22`, `terminology_activatable` true,
  zwölf Regeln `approved`, Registry-Record 32020 `approved` mit `reviewed_by`/ISO-`reviewed_at`
  und Geltungsumfang; `version_compatibility` bestätigt **nur Katalogversion 43
  (`ICD10GM 2026`)** — 24 historische Versionen bleiben je Version offen (CD-D6: ein identischer
  Code-String beweist nie Kompatibilität); `dagger_strip_activation` bleibt `off_by_default` —
  die CD-D12-Bestätigung schaltet den Mechanismus nicht ein.
* **Dauerhafter read-only Ketten-Runner** `run_condition_occurrence_chain.py`:
  Extraktion → Transformation → Validierung → Bericht, `--mapping-mode shadow|approved`
  (Default `shadow` — der approved-Modus verifiziert bei jedem Lauf die signierte Registry gegen
  die installierte Vocabulary), `--person-limit` Default 5 / Maximum 100, Pro-Code-Deckel 200,
  `--structural-only` für große Stichproben ohne Vocabulary-Lesung. Kein `--execute`, keine
  Autorisierung, kein Loader-Import; die Regel-Freigabe ist **keine** Ladeautorisierung.
* **Gemessen (approved, read-only):** Gate verifiziert 32020 gegen die installierte Tabelle
  (Konzeptklasse wird dafür einzeln gelesen — das geteilte `Concept`-Modell trägt sie nicht).
  Standardstichprobe (5 kleinste Ids): 47 Codes, keine Zeile mit Version 43 ⇒ 0 Concepts, 0
  ladebereit, 0 geschrieben (CD-D6 wirkt). Versionsstichprobe (eine Person mit Version-43-Zeilen):
  **22 Zeilen** mit angewandtem `condition_concept_id` + 32020 (contra installierter Vocabulary
  validiert), 115 Zeilen Historie bei Concept 0 `pending_review`, **alle 22 enden als
  `parent_visit_absent_cd_d8`** — die Ziel-`visit_occurrence` hat 1 Zeile. Population mit
  Version 43: 1.477.711 aktive Zeilen, 148.353 Personen, kleinste Id 119328.
  100-Personen-Structural-Lauf: 10.121 Klassifizierungen, 9.201 aktiv, 186 Fenster Verstöße,
  0 Concepts, 0 geschrieben.
* **Verbleibende Blocker für einen load_ready-Nachweis (Dossier §14.2):** Loader und
  autorisierter Einzelsatzpfad existieren nicht (Punkt 1 — eigene Freigabe nötig); Elternbesuche
  fehlen im Ziel (CD-D8); historische Versionen sind unbestätigt (CD-D6); Statustabelle CD-D7
  nicht geliefert; Strip CD-D12 aus; 677.936 mehrdeutige Zeilen brauchen Einzelsignaturen (CD-D5).
* **Teststand:** 14 Runner-Tests dazu, Guard-Tests auf den signierten Stand umgeschrieben
  (das Fehlen eines Loaders wird weiterhin getestet), Gesamt **569 passed, 11 skipped**
  (`python -m pytest tests`
  und `python -m unittest discover -s tests` OK); Zielzähler unverändert
  (`condition_occurrence` **0**); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 5: ICD-10-GM-Versionsvergleich 2004–2025 gegen 2026 (Stand 22.12.2026, siebzehnter Schritt)

Read-only-Vorbereitung der in §14.2 geöffneten CD-D6-Frage (historische Katalogversionen). Neues
dauerhaftes Werkzeug: `run_condition_icd_version_comparison.py` mit
`extract/condition_icd_version_extract.py` und `reporting/icd_version_report.py`; 21 synthetische
Tests in `tests/test_icd_version_comparison.py`. Kein `--execute`, keine Autorisierung, kein
Datensatzkennzeichen, Aggregate gegen `orbis`/`dev_omop`, Report-CSV nur unter `data/output`.
Ergebnisrekord: Dossier **§15** (Methodik, Messtabelle, Empfehlung).

* **Vergleichsgrundlage gemessen:** die ORBIS-Kataloge selbst sind je Version das vollständige
  amtliche System mit Titeln (eine Zeile je Code, 15.127 Codes in 2004 bis 16.905 in 2026,
  `diagbez` in 100 % gefüllt) — legitime historische Referenz; amtliche BfArM-Dateien liegen
  nicht vor und wären nur eine Zusatzgrundlage. OMOP-Klassen gegen installiertes `ICD10GM 2026`.
* **Gemessen (22 Versionen, 14.461.102 genutzte Zeilen):** eindeutiges Standard-Ziel 74,5–82,2 %
  (Referenz 2026 selbst: 80,43 %); **versionsspezifisch** blockierend (nur verworfen + Code fehlt)
  sinkt von 5,22 % (2005) auf ≤ 0,05 % (2022–2025); domänenfremd/kein `Maps to` (12,6–23,2 %) ist
  versionsunabhängig und identisch bei 2026. Titeländerung Katalog X→43: 1.471 Codes (2004) → 12
  Codes (2025); entfernt 443 → 16. **Katalog-Entfernung ist kein OMOP-Blocker:** von den Zeilen
  entfernten Codes haben 60–92 % im installierten Vokabular trotzdem ein eindeutiges Ziel; ab 2022
  ist keine Zeile „nur verworfen".
* **Empfehlung (keine Freigabe):** Stufe A = Bestätigung 2022–2025 (ids 39–42, versionsspezifisch
  ≤ 0,05 %); Stufe B = 2014–2021 (Titeländerungs-Stichprobe vorher); Stufe C = 2004–2012
  (Einzelfall; 2004 trägt nur 13 genutzte Zeilen). Der Resolver bleibt pro `(Code, Version)` an
  die bestätigte Version gebunden; mehrdeutige Codes bleiben in jeder Stufe CD-D5-pending.
* **Sicherheit:** `auto_confirmed_versions: []`, `writes_performed: 0`; die Mapping-Konfiguration
  wird von diesem Werkzeug nicht gelesen und nicht geschrieben (Guard-Test); Zielzähler
  unverändert (`condition_occurrence` **0**); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 5.1: Freigabevorlage CD-D6 Stufe A (Stand 22.12.2026, achtzehnter Schritt)

Auftrag von Egor Porotikov vom 22.12.2026: „Bitte die gezielte Freigabe der Versionen 2022–2025
vorbereiten" (ids 39–42; 43 bereits bestätigt). Dieser Auftrag ist die Beauftragung der
**Vorbereitung**, nicht die fachliche Bestätigung — nichts wurde aktiviert.

* **Freigabevorlage Dossier §16 (untenzeichnet):** Vorschlagstext für den §10-Nachtrag,
  Geltungsumfang (auto-zugeordnet wird nur, was gegen Katalog 43 **Titel unverändert** ist
  **und** genau ein gültiges Standard-Ziel hat; Titel geändert / entfernt / mehrdeutig /
  verworfen / fehlend bleibt `pending_review`), Messkreuz je Version (auto-Anteil
  73,48–79,73 % bei 827.615–892.205 Zeilen), Risiken (0,31–0,74 % Titeländerung zurück,
  0,52–1,16 % entfernte Codes zurück trotz 92 % Vokabular-Ziel, BfArM-Kreuzprüfung offen,
  kein Loader) und die Umsetzungs-Checkliste §16.5, die **erst nach namentlicher Bestätigung**
  ausgeführt wird (u. a. `version_compatibility` auf [39–43] und Titel-Bedingung im Resolver).
* **Zweite Vergleichsgrundlage vorbereitet:** `extract/bfarm_icd_reference.py` (Parser für das
  amtliche `Systematisches Verzeichnis` XML, Aggregat-Vergleich gegen den ORBIS-Katalog,
  Jahresschlüssel 2022→39 … 2025→42). Status: gegen **keine** Originaldatei getestet
  (`verified_against_original_file: false`, 10 synthetische Tests, kein Download, keine DB,
  keine Writes). Anlieferung der BfArM-Dateien steht aus.
* **Unverändert:** `version_compatibility` bestätigt nur 43; 39–42 bleiben `pending_review`;
  keine Änderung an CD-D1…CD-D12; Ziel `condition_occurrence` 0; keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 5.2: CD-D6 Stufe A bestätigt und umgesetzt — Katalogversionen 39–42 mit Pflicht-Titel-Gate (Stand 22.12.2026, neunzehnter Schritt)

Namentliche Bestätigung von Egor Porotikov vom 22.12.2026 (Projekt-Chat): „Ich, Egor Porotikov,
bestätige am 22.12.2026 die begrenzte CD-D6-Freigabe gemäß §16.1." Aufgenommen als **§10.1** in
`docs/condition_concept_approval_record.md`; Umsetzung exakt nach Checkliste §16.5.

* **Mapping-Datei:** `version_compatibility` bestätigt jetzt `[39, 40, 41, 42, 43]`; offen bleiben
  20 Versionen (ids 10, 20, 21–38). Neuer Block `title_gate` (Modus
  `unchanged_vs_reference_catalog`, Referenz 43, `mandatory: true`, Pending-Grund
  `code_changed_or_removed_vs_reference_cd_d6a`). Der Gate ist **nicht abschaltbar**: Config-Loader,
  Adapter-Blocker und `ApprovedConditionRules.from_config` verwerfen jede Konfiguration, die eine
  historische Version ohne pflichtmäßiges Gate bestätigt (maschinen_geprüft).
* **Engine:** `extract/condition_occurrence_postgres_extract.py` misst je (Code, Version)-Paar den
  Titelzustand gegen Katalog 43 (`unchanged` / `changed` / `removed`, eine Aggregat-Abfrage in
  `read_only_connection`); `transform/condition_occurrence_transform.py` wendet das Concept auf
  gebundenen Versionen **nur bei `unchanged`** an — geändert, entfernt und ein fehlender (nicht
  gemessener) Titelzustand bleiben Concept 0 mit eigenem Gründekennzeichen
  (`held_by_title_gate_cd_d6a`, Fail-closed); Version 43 selbst ist nie gegatet, CD-D4/CD-D5/CD-D6
  für unbestätigte Versionen laufen unverändert weiter. `run_condition_occurrence_chain.py` öffnet
  dafür eine eigene Read-only-Verbindung und meldet Gate-Modus, geprüfte Paare und gehaltene Zeilen
  im Report (`title_gate`), Zeilenebene bleibt `writes_performed: 0`.
* **Messwerte (read-only, approved, 5 Personen, ids aufsteigend):** Gate bound auf
  [39, 40, 41, 42], 187 Titel-Paare geprüft, `held=0`; 20 Zeilen erhielten ein angewandtes Concept —
  ausschließlich Titel-unverändert-mit-eindeutigem-Ziel aus den Stufen-A-Versionen (dieselbe
  Stichprobe enthält keine v43-Zeilen); alle 20 bleiben auf CD-D8 (Elternbesuch fehlt), 152 weitere
  pending (CD-D5/CD-D6), 8 strukturell ausgeschlossen; `load_ready=0`, **writes=0**, Zielzähler
  unverändert (`condition_occurrence` 0).
* **Unverändert:** CD-D1…CD-D12, Typ-Concept 32020 mit Geltungsumfang, CD-D7 NULL,
  `dagger_strip_activation` aus, Loader- und INSERT-Verbot (Tests prüfen die Abwesenheit weiter);
  BfArM-Originale weiterhin nicht geliefert (§16.6). Keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 5.3: Einzel-Load-Vorbereitung — Kandidatensuche, Referenzkette, Loader-Entwurf (Stand 22.12.2026, zwanzigster Schritt)

Auftrag von Egor Porotikov vom 22.12.2026: den CONDITION_OCCURRENCE-Einzel-Load **vorbereiten** —
Kandidat suchen, Referenzkette ausschließlich read-only prüfen, Loader entwerfen, **keinen** Insert
ausführen, Mapping-Freigaben unverändert. Umsetzung: Suche und Kette mit bestehenden read-only
Primitiven ausgeführt; Entwurf liegt in `docs/condition_single_load_plan.md`; **es wurde kein
Loader-Modul erzeugt** (der Guard-Test aufLoader-Absenz bleibt bestehen, er darf erst mit einer
namentlichen Lade-Autorisierung geändert werden).

* **Kein Kandidat mit allen Voraussetzungen vorhanden (gemessen, read-only).** Die Ziel-
  `visit_occurrence` hat genau eine Zeile (`visit_occurrence_id = 6350`, 9201/32817,
  07.01.–26.01.2006); die Kette ist vollständig geprüft: Fall 6350 (`falltyp = 2`, Fallfenster
  identisch zu Besuchszeiten) → PERSON 478695 im Ziel (1 Zeile), Person-Übereinstimmung ja.
* **Konkreter Blocker (dokumentiert, Dossier §14.5):** alle 20 Klassifizierungen des Falls tragen
  Katalogversion **23** (18 aktiv, 18 mit `feststdatum` im Fenster — CD-D1/CD-D3 erfüllt); Version
  23 ist nicht bestätigt (bestätigt: 39–43), also 67/67 Kandidaten
  `catalog_version_pending_confirmation`, 0 Concepts, **load_ready 0**, writes 0. Umgekehrt haben
  Personen mit bestätigten Versionen keinen Elternbesuch im Ziel (`parent_visit_absent_cd_d8`).
  Evidenzdatei: `data/output/condition_single_candidate.json` (gitignore-te).
* **Loader-Entwurf (nur Papier, Plan §2/§4):** Kandidat wird erst durch den nächsten authorisierten
  VISIT_OCCURRENCE-Einzel-Load eines Falls mit Diagnose einer bestätigten Version erreichbar
  (Parent-First, eigene VISIT-Autorisierung). Der Entwurf spiegelt `load/visit_detail_load.py`:
  genau ein `--classification-key` + `--execute` + `--authorize-single-condition-load` +
  approved-Modus, `row_limit=1` hart gesetzt; alle CD-Guards als Pre-Insert-Prüfungen über die
  bestehende Pipeline (Concept nur aus dem signierten Gate, Titel-Gate, Elternbesuch mit
  Person-Übereinstimmung, `condition_occurrence_id = normalisierte falldiagartid`, bestehende Id =
  Konflikt nie Update, 16-Spalten-v5.3-Contract, CD-D7 NULL); Erst-Insert erfordert eine separate,
  namentliche Lade-Autorisierung.
* **Sicherheit:** jede Abfrage in `read_only_connection`; Zielzähler nach allen Läufen unverändert
  (`condition_occurrence` 0, `visit_occurrence` 1, `person` 1.640.843); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 5.4: Historische Version 23 (ICD-10-GM 2006) geprüft — Code-ebene Freigabevorlage, ohne Versionsfreigabe (Stand 22.12.2026, einundzwanzigster Schritt)

Auftrag von Egor Porotikov vom 22.12.2026: herausfinden, ob die Diagnosen des vorhandenen
Elternfalls sicher auf Standard-Concepts gemappt werden können — **ohne** pauschale Freigabe von
`diagtypid = 23`; `confirmed_catalog_version_ids` bleibt unverändert `[39, 40, 41, 42, 43]`.

* **Version identifiziert (gemessen, Wörterbuch `diagnosetyp`):** `diagtypid = 23` =
  **„ICD 10 Version 2006"** (`D1006`, HL7 `I10-2006`, DE, Stichtag 01.01.2006) = ICD-10-GM 2006.
  Amtliche BfArM-Originale 2006 sind nicht geliefert (§16.6 offen) — Titelzustände beruhen auf dem
  ORBIS-Import.
* **Fallumfang (read-only):** 20 Klassifizierungen, 18 aktiv, 2 storniert (`stornoartid = 1`),
  5 mehrfach klassifizierte Diagnosen, **6 unterschiedliche (diagnr, diagtypid)-Paare** (alle
  Version 23); PERSON- und VISIT-Referenz des Falls erneut bestätigt.
* **Vergleich gegen installiertes `ICD10GM 2026` (read-only, je Paar gemessen):** alle 6 Titel
  gegen Katalog 43 **unverändert**; **4 Paare A** (eindeutiges gültiges Standard-Ziel, SNOMED,
  Domain Condition, keine Dolch-/Stern-Codes; gewichtet 11 Klassifizierungszeilen, davon 10 aktiv),
  **0 Paare B** (weder mehrdeutig noch Titelwechsel noch entfernt), **2 Paare C**
  (`maps_to_relationship_missing` → nie ladebar, 9 Zeilen davon 8 aktiv). Gemäß Auftrag gilt
  Titel-Gleichheit **nicht** als vollständiger semantischer Nachweis — A ist technische Evidenz,
  die fachliche Bestätigung bleibt namentlich. Evidenz:
  `data/output/condition_v23_code_review.json` (gitignore-te).
* **Registry-Prüfung und Entwurf (Dossier §17):** das bestehende Gate unterstützt
  Code-bestätigte Freigaben **nicht** (Entscheidung nur über Versionsmengen). Entwurf
  `historical_code_confirmations`: signierte Einträge je `(code, 23)` mit gemessenem Ziel, bei
  jedem Lauf neu gemessener Titel-Gate-Pflicht (Fail-closed) und Ziel-Wiederholung; Start status
  pending, Bau und Erst-Anwendung sind getrennte Entscheidungen. **Nichts gebaut, nichts
  freigegeben**: Mapping-Datei, `confirmed_catalog_version_ids` und Code unverändert; die
  Vorlage (§17.6) ist unbefüllt.
* **Sicherheit:** alle Abfragen in `read_only_connection`; Zielzähler unverändert
  (`condition_occurrence` 0, `visit_occurrence` 1, `person` 1.640.843); keine Patientendaten
  exportiert (Code-Liste nur in gitignore-ter Evidenzdatei); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 6: Entscheidung A+B — Datums-Wache implementiert, Stufe B (2014–2021) vorbereitet, Option C zurückgestellt (Stand 22.12.2026, zweiundzwanzigster Schritt)

Entscheidung von Egor Porotikov vom 22.12.2026: **A + B**; historische Crosswalks (C)
zurückgestellt, aber als Option dokumentiert. Ausgangspunkt war die Frage, ob die Engine das
Diagnosedatum als Versionsquelle nutzen kann — gemessen: `diagtypid` trägt bereits die zeitlich
richtige Version (nur 0–107 Zeilen je Version liegen vor der Einführung ihres eigenen Katalogs),
ICD-9/Schweizer/Haus-Kataloge sind im Wörterbuch, aber **praktisch ungenutzt** (0 genutzte Zeilen
für ICD-9 id 2, Haus id 5, CH id 3/101).

* **A — Datums-Wache (implementiert, liest nie die Freigabe):** `diagtypid` bleibt maßgeblich,
  `feststdatum` nur Plausibilität: Datum vor Katalogeinführung oder > 3 Jahre nach Katalogjahr ⇒
  `pending_review` (`_catalog_date_state`, Grund
  `diagnosed_date_outside_catalog_horizon_plausibility_guard`), ohne jede Änderung an Version oder
  Concept; ohne Katalog-Jahres-Wörterbuch ist die Wache unevaluiert (`catalog_year_unknown`).
  Katalogjahre kommen aus `orbis.diagnosetyp` (`catalog_version_years_from_dictionary`, Jahr aus
  `code301` oder Katalogname), der Ketten-Runner lädt sie read-only und meldet
  `date guard active=True catalog_years=23`. **Auswirkung vor Aktivierung gemessen:** bestätigte
  Versionen 39–43: 93+8 = 101 von 7.823.460 aktiven Zeilen (0,0013 %); Stufe B 31–38: 250 von
  11.801.864 (0,0021 %). 7 neue synthetische Tests (620 passed, 11 skipped).
* **B — Stufe-B-Freigabevorlage dossier §18 (untenzeichnet):** ids 31–38 (2014–2021), Regel
  identisch zu §10.1, Titel-Gate bindet `bestätigt − 43` automatisch (keine Engine-Änderung).
  Messkreuz (read-only, `data/output/icd_version_stufe_b.csv` + Kreuz): auto-Anteil
  72,09–78,48 %, Summe **4.635.823/6.139.079 = 75,51 %** (Korrektur 22.12.2026: die Erstfassung
  nannte 4.035.823/65,7 % — Additionsfehler, die Versionswerte waren korrekt); Titeländerungen zurück 1,10–3,19 %,
  entfernt zurück 1,60–3,47 %, mehrdeutig ~2–2,7 %, strukturell 12–23 % (versionsunabhängig).
  id 31 (2014) nur nach Titeländerungs-Stichprobe empfehlenswert. **Nichts aktiviert:**
  `confirmed_catalog_version_ids` bleibt `[39, 40, 41, 42, 43]`. ICD-10-GM 2006 separat: §17
  bleibt unbefüllt, die vier A-Paare bleiben pending.
* **C — dossier §19:** versionsspezifische Crosswalks als zurückgestellte Architektur-Option mit
  Vor-/Nachteilen dokumentiert; keine Vokabular-Installation, kein Code, keine Freigabe.
* **Sicherheit:** alle Messungen in `read_only_connection`; Zielzähler unverändert
  (`condition_occurrence` 0, `visit_occurrence` 1, `person` 1.640.843); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 7: Stufe B abschließend zur Freigabe vorbereitet — Titel-Stichprobe 2014 ausgeführt, Entscheidungsvorlage dossier §18.7 (Stand 22.12.2026, dreiundzwanzigster Schritt)

Auftrag: Stufe B (ICD-10-GM 2014–2021, ids 31–38) anhand dossier §18 prüfen, die vorgeschriebene
Titel-Stichprobe für 2014 durchführen, fachliche Unterschiede dokumentieren, Datums-Wache und
Titel-/Eindeutigkeitsprüfung unverändert verwenden, **keine** Version automatisch freigeben,
2006 (§17) getrennt weiterführen, aggregierten Bericht und Entscheidungsvorlage liefern.

* **Nachprüfung §18:** alle acht Versionswerte der Messkreuz bestätigt (Paar-Delta 0 gegen die
  Neumessung). Dabei ein **Additionsfehler in der §18-Erstfassung korrigiert**: korrekte Summe
  **4.635.823/6.139.079 = 75,51 % auto-fähig** statt 65,7 %. Disjunkte Klassen (Summe exakt
  geprüft): auto 4.635.823 (75,51 %), Titel geändert trotz eindeutigem Ziel 113.772 (1,85 %),
  mehrdeutig 145.354 (2,37 %), entfernt 149.834 (2,44 %), kein eindeutiges
  Standard-Concept/strukturell 1.094.296 (17,82 %); Datumsabweichungen der Wache 250 von
  11.801.864 aktiven Zeilen (before 238, beyond 12).
* **Titel-Stichprobe 2014 (id 31, technisch ausgeführt):** 361 Codes mit Titeländerung gegen
  Katalog 43 (24.325 Zeilen = 3,27 %), historische Titel je Code eindeutig; Klassen (Codes/Zeilen):
  nur Klammerzusatz 17/2.940, geringfügig 201/6.407, mittel 110/11.650, substanziell (< 0,60
  Ähnlichkeit) 33/3.328; mit eindeutigem Ziel 281 Codes/23.726 Zeilen. Vollständige
  Gegenüberstellung (2014er- vs. 2026er-Titel je Code) in
  `data/output/condition_stufe_b_2014_title_review.csv` zur fachlichen Sichtung; die
  **fachliche** Bewertung (Bedeutungsverschiebung vs. Redaktion) obliegt der bestätigenden Person —
  dossier §18.2a.
* **Entscheidungsvorlage dossier §18.7:** drei namentlich wählbare Varianten (31–38 ganz /
  32–38 mit 31 zurück / Teilmenge), je mit maschineller Konsequenz (Gate-Bindung, Re-Messung,
  unveränderte Verbote). **Nichts freigegeben:** `confirmed_catalog_version_ids` bleibt
  `[39, 40, 41, 42, 43]`; §18.6/§17.6 unbefüllt; 2006-Paare bleiben pending.
* **Sicherheit:** Messung read-only (`data/output/condition_stufe_b_decision_report.json`),
  Zielzähler unverändert, Regression 620 passed / 11 skipped (beide Runner), keine Commits/Pushes.

## CONDITION_OCCURRENCE Phase 8: Stufe B Variante 2 BESTÄTIGT — Katalogversionen 32–38 (2015–2021) freigegeben (Stand 22.12.2026, vierundzwanzigster Schritt)

Egor Porotikov bestätigte am 22.12.2026 namentlich **Variante 2 des §18.7**: Freigabe begrenzt auf
**diagtypid 32–38**; id 31 (2014) ausdrücklich zurückgestellt (fachliche Sichtung der Stichprobe
§18.2a steht aus), id 23 (2006, §17) unberührt. Vor der Aktivierung geprüft: §18.7 deckt die
Teilfreigabe ab; Loader akzeptiert den Scope ohne Blocker; Titel-Gate mandatory mit Bindung
[32–42], Abschalten weiter durch `ValueError` verweigert; zurückbehaltene Klassen unverändert
(Titel geändert trotz eindeutigem Ziel 90.046, mehrdeutig 126.001, entfernt 124.003, kein
Standard-Ziel 968.339 — disjunkt, Summe exakt); Datums-Wache im neuen Scope: 228 before + 12
beyond von 10.331.912 aktiven Zeilen.

* **Umsetzung (alle Schritte read-only, kein Write):** dossier §18.6 ausgefüllt (Bestätigte Person,
  Datum, Protokoll der Chat-Erklärung inkl. Korrektur der Rückfrage auf „ja");
  `confirmed_catalog_version_ids` → `[32, …, 43]`, `pending_catalog_version_ids` → 13 ids
  (10, 20, 21–31), `confirmation_evidence`/`title_gate.confirmation`/`evidence` auf Stufe B
  erweitert; Titel-Gate selbst unverändert (mandatory, reference 43).
* **Approved-Nachmessung (read-only, person-limit 5):** `catalog versions confirmed=12 pending=13`,
  Titel-Gate `bound=[32..42]`, **bound_on_rows=[32..42]**, 509 Paare geprüft, **held=0**,
  compatibility confirmed=83/pending=97 (pending = ids 21–31-Zeilen der Stichprobe),
  concepts applied=0/`load_ready`=0 (CD-D8: kein Elternbesuch in target), **writes=0**;
  Umfangs-Wert laut §18.2 für 32–38: **4.086.184/5.394.573 = 75,75 % auto-fähig**.
* **Tests:** die drei Shipped-State-Guards auf den unterzeichneten Stand aktualisiert
  (confirmed/pending-Listen exakt, Gate-Bindung [32–42], `binds(31)=binds(23)=false`); Suite
  **620 passed, 11 skipped** (beide Runner OK). Loader und INSERT bleiben verboten (Guard-Test
  weiter aktiv); Freigabe ist keine Ladeautorisierung.
* **Sicherheit:** Zielzähler unverändert (`condition_occurrence` 0, `visit_occurrence` 1,
  `person` 1.640.843); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 9 (Teil 1/4): ICD-10-GM 2014 — Freigabevorlage dossier §20 (Stand 22.12.2026, fünfundzwanzigster Schritt)

Programm von Egor Porotikov 22.12.2026: historische Versionen 2004–2026 stufenweise absichern
(Phase A: id 31; Phase B: 24–30; Phase C: 21–23 mit den 2006-Paaren aus §17; Phase D: Coverage +
je Version Entscheidungsvorlage; Aktivierung jeweils erst nach ausdrücklicher Bestätigung).
Bestehende Freigaben `[32, …, 43]` unverändert. Dieser Schritt enthält **nur Phase A** und hält
danach zur fachlichen Entscheidung an.

* **Phase A id 31 (read-only gemessen, deckungsgleich mit §18.2):** 8.089 in Fällen verwendete
  Codes, 744.506 Zeilen; **auto-fähig 6.759 Codes / 549.639 Zeilen (73,83 %)**; zurückgestellt:
  Titel geändert 203 genutzte Codes / 24.325 Zeilen (Stichprobe §18.2a gültig: 361 Katalog-Codes,
  Review-Datei mit Nutzungszeilen), entfernt 146 Codes / 25.831 Zeilen (davon 104 Codes mit
  eindeutigem Ziel — Gate hält fail-closed), mehrdeutig 19.524, domänenfremd 113.573, kein
  Standard-Ziel 12.008.
* **Maschinen-Simulation:** Temp-Konfiguration mit id 31 ergänzt → Loader ohne Blocker, Gate
  mandatory, Bindung dann **[31–42]**; an der shipped Datei nichts geändert.
* **Vorlage dossier §20** (Regel §10.1, Umfang, Maschinerie, fachlicher Punkt §20.3, leerer
  Bestätigungsblock §20.4): Die Titel-Stichprobe ist keine maschinelle Voraussetzung (das Gate
  hält ohnehin zurück), sondern klärt die fachliche Tragfähigkeit der verbleibenden 73,83 % und
  den Umgang mit den 50.156 zurückgehaltenen Zeilen; drei Wege dokumentiert, Empfehlung des
  Agenten: keine.
* **Sicherheit:** keine Freigabe erteilt, Mapping unverändert, keine Writes, Regression
  620 passed / 11 skipped, keine Commits/Pushes.

## CONDITION_OCCURRENCE Phase 9 (Teil 2/4): id 31 BESTÄTIGT (Option A), Coverage-Report 2004–2026, Vorlagen Phase B und C (Stand 22.12.2026, sechsundzwanzigster Schritt)

Egor Porotikov bestätigte am 22.12.2026 namentlich **Option A für diagtypid 31 (ICD-10-GM 2014)**
unter den sieben aufgelisteten CD-D6-Sicherheitsregeln (Titel unverändert gegen 2026; genau ein
gültiges Standard-Concept; Domain Condition; geänderte/entfernte/mehrdeutige Codes bleiben
`pending_review`; keine semantische Gleichsetzung über Codezeichenketten) — dokumentiert in
dossier **§20.4**.

* **Umsetzung id 31:** `confirmed_catalog_version_ids` → `[31, …, 43]`, pending → 12 ids
  (10, 20, 21–30), Evidence-/Gate-Texte fortgeschrieben; Titel-Gate unverändert mandatory, bindet
  jetzt **[31–42]**. Approved-Read-only-Lauf: `confirmed=13/pending=12`,
  `bound_on_rows=[31..42]`, 553 Paare, **held=0**, compatibility 91/89, applied 0, **writes 0**.
* **Coverage-Report dossier §21** (read-only, `condition_version_coverage_pivot.csv` +
  Rohzellen-CSV): Gesamtprogramm 2004–2026 **11.431.076/15.295.834 Zeilen (74,73 %) auto-fähig**,
  freigegeben (31–43) 76,70 %; Phase B (27–30) 70,4–72,9 % je Version; Phase C (21–26)
  64,6–70,3 % (id 23 mit 519.954 genutzten Zeilen).
* **Phase-B-Vorlage dossier §22 (unbestätigt):** ids 27–30; Versionsvergleich stuft sie als
  **tier_c** ein (Titeländerungsanteil 5,63–7,92 %, §15.4 verlangt semantische Stichprobe vor
  Bestätigung) — leere Bestätigungsblöcke; Werkzeuggestützt: `icd_version_phase_bc.csv`.
* **Phase-C-Vorlage dossier §23 (unbestätigt):** ids 21–26 einzeln, tier_c (9,1–15,4 % Titelände-
  rungen; id 21 nur 13 genutzte Zeilen); **id 23 (2006) bleibt Sonderfall §17** —
  Versionsbestätigung wäre eine eigene Entscheidung und ersetzt §17.6 nicht; Einzelcode-Weg
  §17.5 (`historical_code_confirmations`) als Design für alle Phase-C-Versionen benannt, nichts
  gebaut.
* **Sicherheit:** keine weitere Version freigegeben; existing Freigaben 31–43 unverändert;
  Zielzähler unverändert (0/1/1.640.843); keine Commits/Pushes.

## CONDITION_OCCURRENCE Phase 9 (Teil 3/4): Phase B und C vollständig untersucht — disjunkte Klassen + Schweregrad-Stichproben je Version (Stand 22.12.2026, siebenundzwanzigster Schritt)

Auftrag von Egor Porotikov 22.12.2026: Phase B (27–30) und Phase C (21–26) vollständig untersuchen,
geänderte Titel nach Schweregrad klassifizieren, fachlich Relevante gesondert vorlegen, 2004
vollständig (13 Zeilen), 2006 mit §17-Verknüpfung, keine Aktivierung.

* **Zwei unabhängige Messpfade, deckungsgleich:** disjunkte Klassen (Coverage-Kreuz) und
  Titeländerungs-Klassifizierung (difflib, Methode §18.2a) liefern identische geändert-Zeilen je
  Version (z. B. id 30: 38.921 = 38.921); disjunktes id23: 70,27 % auto, 48.152 geändert,
  43.607 entfernt; §17 bleibt Sonderfall, seine 4 A-Paare bleiben pending.
* **Schweregrad je Version (substanziell = Ähnlichkeit < 0,60):** ids 27–30: 32–52 Codes,
  3.077–4.662 genutzte Zeilen; ids 21–26: 58–81 Codes (id 21: 81 Katalog-Codes, aber nur 1 genutzte
  Zeile), 63–7.693 genutzte Zeilen; substanzielle mit eindeutigem Ziel 22–72 je Version. Review-
  Dateien: `condition_phase_b_title_review.csv`, `condition_phase_c_title_review.csv`,
  substanzielle Teilmenge `condition_phase_bc_substantial*.csv`, 2004-Vollständigkeit
  `condition_2004_used_rows.csv` (13 Zeilen: 10 unverändert — 9 auto + 1 fremde Domain,
  2 geändert mit eindeutigem Ziel, 1 entfernt).
* **Dossier:** §22/§23 um disjunkte Klassentabelle, Schweregradtabelle, Review-Datei-Verweise und
  id-21-/id-23-Sonderabsätze ergänzt; Überlappungs-Fußnote in §21 nachgetragen; Bestätigungsblöcke
  bleiben unbefüllt.
* **Sicherheit:** `confirmed_catalog_version_ids` unverändert `[31, …, 43]`; keine Writes
  (`read_only_connection`), Regression 620 passed / 11 skipped, keine Commits/Pushes.

## CONDITION_OCCURRENCE Phase 9 (Teil 4/4): Endgültige Freigabevorlage 2004–2013 — Empfehlungen und namentliche Blöcke §22.3/§23.3 (Stand 22.12.2026, achtundzwanzigster Schritt)

Auftrag: alle offenen Versionen 21–30 für eine begrenzte Freigabe vorbereiten; fachliche Sichtung
substanzieller Titeländerungen vor der Freigabe; je Version konkrete Empfehlung; id 23 gesondert
(§17-Paare bleiben ohne eigene Freigabe pending); id 21 mit allen 13 Zeilen; Aktivierung erst nach
namentlicher Bestätigung — davor angehalten.

* **Endauswertung (lokal aus den Review-CSVs, keine DB):** substanzielle Titeländerungen je
  Version kompakt sichtbar: Phase B 12–27 **genutzte** Codes (2.9–4.7k Zeilen), Phase C 1–42
  genutzte Codes (id 21: genau 1), mit eindeutigem Ziel 22–51 je Version; moderate Klassen als
  grenzwertig mitausgewiesen (117–165 genutzte Codes in 23–30). Klarstellung dokumentiert:
  Ähnlichkeit ist nur Sichtungs-Hilfsmittel, freigegeben wird ausschließlich über §10.1.
* **Dossier-Endstand:** §22.1–§22.3 und §23.1–§23.3 mit Endauswertung, **messbasierten
  Freigabeempfehlungen je Version** (Entwürfe; Freigabeempfehlung 27–30 + 24–26 + 21/22;
  **Empfehlung id 23: Version offen lassen, nur §17.6-Paare**) und
  **unterschriftsfertigen Einzel-Ids-Blöcken §22.3/§23.3**; §23.4 rechnerischer Endausblick:
  ohne id 23 stiege die Auto-Deckung des Gesamtprogramms von 52,10 % auf 72,34 %.
* **Sicherheit:** Mapping unverändert `[31, …, 43]`, keine Aktivierung, keine Writes, Zielzähler
  unverändert, keine Commits/Pushes; Anhalten vor Aktivierung wie befohlen.

## CONDITION_OCCURRENCE Phase 10: Phase B und C BESTÄTIGT — 21, 22, 24–43 freigegeben; 2006/§17 bleibt offen (Stand 22.12.2026, neunundzwanzigster Schritt)

Egor Porotikov bestätigte am 22.12.2026 namentlich die begrenzte Freigabe gemäß §22.3 und §23.3:
**Phase B ids 27–30 (2010–2013); Phase C ids 21, 22, 24, 25, 26 (2004, 2005, 2007–2009)** —
ausschließlich für Codes, die sämtliche CD-D6-Prüfungen bestehen; geänderte, entfernte, mehrdeutige
und nicht eindeutig standardisierbare Codes bleiben ausgeschlossen; die dokumentierte
Substantial-Sichtung ist als Evidenz berücksichtigt, nicht nachgewiesene semantische
Gleichwertigkeit wird nicht behauptet; **id 23 (2006) ausdrücklich unbestätigt**, die vier
§17-Paare bleiben pending.

* **Umsetzung:** Blöcke §22.3/§23.3 mit Reviewer + Datum + Protokoll ausgefüllt;
  `confirmed_catalog_version_ids` = **`[21, 22, 24, …, 43]`** (22 ids), pending = `[10, 20, 23]`;
  Titel-Gate (mandatory, reference 43) und Datums-Wache unverändert — Gate bindet jetzt
  **[21–42] ohne 23**; §21-Statusspalte und §23.4-Endstatus auf confirmed gesetzt.
* **Approved-Read-only-Nachmessung:** `confirmed=22/pending=3`, Gate
  `bound=[21,22,24..42]`, `bound_on_rows=[22,24..42]`, 897 Paare, **held=0**, compatibility
  im Sample nur noch confirmed (Sample-Personen ohne id-23-Zeilen), applied 0 / load_ready 0
  (CD-D8: kein Elternbesuch), **writes 0**.
* **Neue Abdeckung (aus §21-Pivot, confirmed-Bereich 21/22/24–43):**
  **11.065.724 auto-fähige von 14.775.880 genutzten Zeilen = 74,89 %** im freigegebenen Bereich;
  bezogen auf das Gesamtprogramm 2004–2026 (15.295.834 Zeilen) **72,34 %** — exakt der §23.4-Wert.
  Offene Quellen bleiben ids 10, 20 (Programm außerhalb) und 23 (§17-Einzelfallweg).
* **Tests:** Shipped-Guards auf den unterzeichneten Stand (confirmed/pending exakt, Bindung ohne
  23, `binds(23)=false`) → **620 passed, 11 skipped** (beide Runner OK); Loader-Absence-Guard
  weiter aktiv, Freigabe bleibt ohne Ladeautorisierung.
* **Abschluss:** Zielzähler unverändert (`condition_occurrence` 0, `visit_occurrence` 1,
  `person` 1.640.843); keine Commits oder Pushes.

## CONDITION_OCCURRENCE Phase 11: ICD-10-GM 2006 gezielt — Mechanismus + vier Freigabevorlagen vorbereitet, NICHTS aktiviert (Stand 22.12.2026, dreissigster Schritt)

Auftrag von Egor Porotikov vom 22.12.2026: die vier technisch geeigneten historischen Code-Paare
aus §17 fachlich prüfbar machen — ohne automatische fachliche Freigabe, Anhalten vor Aktivierung.

* **Nachmessung (read-only):** alle sechs Paare gegen das installierte `ICD10GM 2026`: 4 A
  (je genau eine `Maps to`-Beziehung auf ein gültiges Standard-Condition-Ziel: 4247238, 198082,
  439314, 435835), 2 C (0 `Maps to`, CD-D4-Ausschluss bestätigt). Feldvergleich
  `orbis.diagnosen` 23↔43: Lang-/Kurztitel und alle semantischen Attribute identisch (W-Bezug
  C54.x in beiden Versionen; keine Dolch-/Stern-Codes); einziger Unterschied:
  Import-Marker `dimdi_geschlechtsbezugfehler` 2→1. Einschluss-/Ausschluss-/Zusatzkodierungshinweise
  existieren in ORBIS nicht als Tabellen/Spalten und die BfArM-Originale 2006 sind ungeliefert —
  Bedingung jeder Einzelbestätigung: externer Abgleich gegen die amtlichen Definitionen (§17.7).
* **Mechanismus gebaut (§17.5, wie entworfen):** Block `historical_code_confirmations` in der
  Mapping-Datei mit Contract-Validator (Signaturpflicht, Duplikatsverbot, Verbot
  global-bestätigter Versionen, Pflicht-Beweisfelder); Resolver-Zustand
  `catalog_version_pair_confirmed_by_code`, Ziel-Drift → `…_target_changed_fail_closed`;
  Transformer bindet das Titel-Gate an bestätigte Paare (bei jedem Lauf neu gemessen, fehlende
  Messung = Fail-closed); Kette meldet `entries/approved/pending`.
* **Vorlage, nicht Freigabe:** die vier Einträge CD-23-A1…A4 stehen mit
  `approval_status pending` und leeren Prüferfeldern in der Datei; §17.6 hat jetzt **vier
  Einzelblöcke** (je Paar, mit Ziel-Concept, Reviewer- und Datumszeile, Scope-Formel — Codes nur
  in der gitignore-ten Datei). Version 23 bleibt pending, ids 21/22/24–43 unverändert, die C-Paare
  bleiben ausgeschlossen.
* **Read-only-End-to-End am echten Elternbesuch (Fall 6350):** shipped — 67 Zeilen,
  compatibility ausnahmslos pending, **0 Konzepte angewandt, writes 0**; Was-wäre-wenn mit
  synthetischem Test-Signierer **nur in einer Temp-Datei** — 17 Paar-Zeilen angewandt,
  10 load_ready (CD-D8), 0 Titel-Holds, C-Paare weiter ausgeschlossen, writes 0.
  Scope-Erkenntnis für die Unterzeichner (in §17.6 dokumentiert): ein bestätigtes Paar gilt
  **code-ebendig** (alle Klassifizierungen des Paares, nicht nur der Elternfall).
* **Tests:** 18 neue synthetische Tests (`tests/test_condition_code_confirmations.py`):
  Shipped-Guard (4 pending, 0 aktiv, Version 23 pending), Contract-Verweigerung ohne Signatur /
  bei Duplikat / Versionsüberschneidung / fehlenden Beweisen, Pending-Inertheit, Drift
  fail-closed, Titel-Gate-Bindung am Paar. Keine Datenbank-Writes, kein Loader, keine Commits.

## CONDITION_OCCURRENCE Phase 11 Fortsetzung: amtliche ICD-10-GM-Originale 2006/2026 abgeglichen — §17.8 Evidenz, alle vier Paare bleiben pending (Stand 22.12.2026, einunddreissigster Schritt)

* **Amtliche Basis jetzt beschafft (read-only, Downloadbedingungen akzeptiert):** BfArM-Archiv
  ICD-10-GM **2006** (Systematik-TXT, amtlicher Stand „01.10.2005, mit Aktualisierung vom
  24.10.2005") und ICD-10-GM **2026** (ClaML `icd10gm2026syst_claml_20250912.xml`, Erstellt
  12.09.2025) — die Lücke „BfArM-Originale ungeliefert" (§16.6) ist damit für 2006/2026
  geschlossen; Dateien liegen außerhalb des Repos (Temp-Verzeichnis), nur Messergebnisse im Dossier.
* **Paarweiser Abgleich (§17.8):** CD-23-A1…A4 — Titel 2006 ↔ 2026 inhaltlich identisch
  (2026 in der amtlichen Langtitelform „Kategorie: Teilbereich", Redaktionsform seit GM 2017);
  Einschlüsse bei I89.8 wortgleich (Chylozele nicht durch Filarien, Lipomelanotische Retikulose);
  Kategorie-Inkl./-Exkl. I80.- inhaltlich identisch (nur Zielnotationen G95.1→G95.18, I87.0→I87.0-);
  Zusatzkodierungs-Hinweis „Arzneimittelinduktion … Kapitel XX" und Kapitel-II-.8-Regel stehen
  2026 wörtlich. **Empfehlung alle vier: fachlich kompatibel.** C77.2/.5: Exkl.-Ziel „C81-C85" →
  „C81-C86 C96.-" (redaktionell), weiterhin 0 `Maps to`, CD-D4 bleibt.
* **Keine Statusänderung:** §17.6 bleibt unbefüllt, CD-23-A1…A4 bleiben `pending` mit leeren
  Prüferfeldern, Version 23 bleibt unbestätigt; die Messung ist Empfehlung, nicht Freigabe —
  zeichnen kann nur Egor Porotikov, je Paar eine Einzelbestätigung. Evidenz-Feld der
  Mapping-Datei auf §17.8 erweitert (Status/Felder unverändert). Keine Writes, kein Loader,
  keine Commits.

## CONDITION_OCCURRENCE Phase 11 Abschluss: alle vier 2006-Paare namentlich bestätigt und aktiv — Version 23 im Übrigen weiter unbestätigt (Stand 22.12.2026, zweiunddreissigster Schritt)

Namentliche Einzelbestätigung von Egor Porotikov vom 22.12.2026 (wörtlich in Dossier §17.6,
Grundlage §17.8): CD-23-A1 C54.1→4247238, CD-23-A2 C54.8→198082, CD-23-A3 I80.1→439314,
CD-23-A4 I89.8→435835 — Geltungsbereich ausschließlich die vier Code-Version-Paare mit
diagtypid 23, alle übrigen 2006-Codes bleiben nicht freigegeben.

* **Registry aktiv gesetzt:** die vier Einträge tragen `approved` mit `reviewed_by
  "Egor Porotikov"` / `reviewed_at "2026-12-22"`; Shipped-Guard-Tests auf den signierten Stand
  umgeschrieben (genau diese vier Paare aktiv; andere 2006-Codes und C-Paare lösen nichts aus;
  Version 23 bleibt in `pending_catalog_version_ids`, `confirmed_catalog_version_ids`
  unverändert). Approval-Gate unverändert: Titel-Gate (Referenz 43) bei jedem Lauf neu gemessen,
  fail-closed; Contract-Validator, CD-D4, CD-D8 unverändert; weiterhin **kein Loader, kein
  INSERT-Pfad**.
* **Approved-Modus read-only an echtem Elternbesuch (Fall 6350 → Ziel-Besuch 6350):**
  `entries=4 approved=4 pending=0`; 17 Paar-Zeilen angewandt
  (`catalog_version_pair_confirmed_by_code`), **10 load_ready** über den vorhandenen
  Elternbesuch, 6 Paar-Zeilen bleiben CD-D8-pending (kein Elternbesuch im Ziel), C-Paare
  CD-D4-ausgeschlossen, Titel-Gate `pairs_checked=24 held=0`, writes 0 in allen Pässen.
  Kein Commit, kein Push, keine Datenbank-Writes.

## Gemeinsamer Orchestrator: VISIT_DETAIL mit Approved Mapping (Stand 23.12.2026, dreiunddreissigster Schritt)

Auftrag: Beide VISIT-Pipelines im Orchestrator `run_all_postgres_etl.py` für die signierte
Shared Mapping Engine öffnen — ohne zweite Mapping-Implementierung, ohne Schreibpfad.

* **Neu:** `--mapping-mode shadow|approved` im Orchestrator (Default **shadow**, Verhalten wie
  bisher). Approved verdrahtet ausschließlich den bestehenden
  `shared.visit_detail_mapping.resolve_approved_visit_detail_concepts` (signierte Registry +
  installiertes Vocabulary, Pins `Visit 20211216` / `Type Concept 20260202`); keine neuen
  Konzepte, keine Kopie der Logik. Die fünf manuellen `--approved-*`-Flags bleiben der separate
  CLI-Pfad und werden mit `--mapping-mode approved` abgelehnt (wie im Detail-Runner).
  Eine Ablehnung des Resolvers lässt nur die visit_detail-Stufe scheitern (Blocker im Log,
  keine Concepts), PERSON und VISIT_OCCURRENCE laufen unverändert weiter.
* **Read-only-End-to-End (23.12.2026, `--row-limit 5 --mapping-mode approved`):**
  person=ok, visit_occurrence=ok (approved, CS-D9, `care_site_from_first_station=5`),
  visit_detail=ok — Resolver meldet 9201/32817 `resolved_from=local_mapping_registry`,
  DQ: `load_ready=5`, `pending_validation=0`, `invalid=0`, `excluded=0`,
  `unapproved_concept_mappings=0`, `missing_parent_visits=0`, care_site 5× Station;
  Zusammenfassung `failed=0 writes=0`, Exit 0. Shadow-Gegenlauf: `pending=5`,
  `approval_pending`, Exit 0 — altes Verhalten unverändert.
* **Tests:** 7 neue synthetische Tests in `tests/test_run_all_postgres_etl.py` (Shadow ruft den
  Resolver nie; Approved reicht die Registry-Freigabe durch; Unsigned-Blocker lassen nur die
  Stufe scheitern und rufen die Pipeline nie; Vocabulary-Mismatch gegen die echte Pins lehnt ab;
  aufgeweitetes Mapping-Ziel wird vom echten Contract abgelehnt; die signierte Registry löst
  9201/32817 durch die Stufe; Parser lehnt `approved` + manuelle Flags sowie unbekannte Modi;
  `--mapping-mode` hat keine Schreib-Optionen). Kein Schreibpfad eingeführt
  (`test_module_contains_no_write_path` weiterhin grün). Gesamt: **645 passed / 11 skipped**,
  `unittest discover` OK. Kein Commit, keine Datenbank-Writes.

## Berichtvereinheitlichung: VISIT_OCCURRENCE-DQ im VISIT_DETAIL-Stil (Stand 23.12.2026, vierunddreissigster Schritt)

Auftrag: Die VISIT_OCCURRENCE-Ausgabe an den DQ-Berichtsstil von VISIT_DETAIL und PERSON
annähern — Detail-Metriken, Mapping-Status, gültige/abgelehnte Zählungen, CARE_SITE-Zuordnung,
fehlende PERSON-Referenzen — ohne Mapping-Regeln, ohne Schreibpfad, ohne PII.

* **Erweitert** (`reporting/visit_occurrence_report.py`, einzige Quelle, beide Aufrufer): neue
  Metriken `source_fall_records`, `missing_person_identifiers`, `invalid_person_identifiers`
  (aus den Validierungstexten, nie aus Werten), optionale `visits`-Zählungen
  `visits_with_visit_concept` / `visits_without_visit_concept` / `visits_with_type_concept`
  (NULL-Zählung, keine Concept-IDs im Code) und eine aggregierte Zeile
  `VISIT_OCCURRENCE DQ mapping mapping_mode=… concepts_from=… approved_by=… approved_at=…
  care_site_rule=…`; nicht-skalar Werte im Mapping-Status werden abgelehnt. Die bestehende
  Gruppenausgabe (record_type/record_status/quality_issues) bleibt unverändert.
* **Verdrahtet:** Orchestrator-Stufe `visit_occurrence` (`run_all_postgres_etl.py`) und
  Aggregatpfad des Einzel-Runners (`run_visit_occurrence_postgres_etl.py`) geben dieselbe
  Diagnose aus wie die Detail-Stufe; die bestehende CS-D9-Zusammenfassungszeile bleibt erhalten.
* **Read-only-End-to-End (23.12.2026):** `run_all_postgres_etl.py --row-limit 5` meldet
  `mapping mapping_mode=approved concepts_from=local_mapping_registry approved_by=Egor Porotikov
  approved_at=2026-12-21 care_site_rule=CS-D9`, `source_fall_records=5`,
  `missing_person_identifiers=0`, `invalid_person_identifiers=0`,
  `care_site_from_first_station=5`, `visits_with_visit_concept=5`,
  `visits_without_visit_concept=0`; `--mapping-mode approved` weiterhin
  `person=ok, visit_occurrence=ok, visit_detail=ok | failed=0 writes=0`, Exit 0;
  Einzel-Runner `--row-limit 50` zeigt `concepts_applied=True` mit derselben Signatur;
  `run_cross_table_validation.py --row-limit 50` unverändert grün.
* **Tests:** 6 neue synthetische Tests (`tests/test_visit_occurrence_diagnostics.py`:
  PERSON-Referenzzähler, visits-Abdeckung, fehlende Concept-Spalte wird abgelehnt,
  Mapping-Zeile PII-frei, nicht-skalar Mapping-Status abgelehnt; plus ein
  Orchestrator-Test, dass die Stufe Besuche und Mapping-Status durchreicht). Gesamt:
  **651 passed / 11 skipped**, `unittest discover` OK. Keine Mapping-Regel geändert, kein
  Commit, keine Datenbank-Writes.

## CONDITION_OCCURRENCE: kontrollierter Einzel-Loader gebaut, Dry-run gemessen, Erst-Insert offen (Stand 23.12.2026, fünfunddreissigster Schritt)

Auftrag: CONDITION_OCCURRENCE technisch vollständig abschließen und den kontrollierten Einzel-Load
vorbereiten - Loader nach dem Muster von `load/visit_detail_load.py`, Dry-run als Default,
Schreiben nur mit Doppel-Flag, kein Bulk, keine Writes, keine neuen Freigaben.

* **Neu:** `load/condition_occurrence_load.py` (16-Spalten-Installvertrag, fünf NOT NULL plus
  `visit_occurrence_id` Pflicht, Status-Concept NULL nach CD-D7, Typ-Concept muss exakt die
  Gate-Entscheidung sein, Concept 0 abgelehnt, Condition-Concept nur als gültiges Standard-
  `Condition`-Concept, PERSON- und Elternbesuch-Prüfung inklusive Personen-Gleichheit des
  Elternbesuchs in derselben Transaktion, vorhandene ID = Konflikt, nie Update) und
  `run_condition_occurrence_single_load.py` (genau ein `--classification-key`, kein `--row-limit`,
  kein Bulk; Insert nur bei `--execute` **und** `--authorize-single-condition-load`; Kandidat
  ausschließlich über den vollen approved Pfad: Gate gegen installiertes Vocabulary, Titel-Gate,
  Validator; genau ein `load_ready` für den Schlüssel, sonst Abbruch mit aggregierten Gründen).
* **Guards umgeschrieben:** die beiden Loader-Abwesenheits-Guards
  (`tests/test_condition_readiness.py`, `tests/test_condition_rule_demonstration.py`) prüfen jetzt
  die neue Realität (Loader existiert genau einmal, Dry-run-Default, genau ein INSERT, keine
  Bulk-Optionen im Parser); der Ketten-Runner bleibt write-frei, sein Schlusssatz verweist auf die
  Doppel-Flag-Pflicht des Einzel-Loaders.
* **Nachmessung (read-only, 23.12.2026):** die installierte `condition_occurrence` hat inzwischen
  PK `xpk_condition_occurrence` und acht FK (concept/person/provider/visit_detail/
  visit_occurrence) - die „keine Fremdschlüssel"-Messung von §12 (22.12.) ist überholt; Zeilenzahl 0.
* **Tests:** 26 neue synthetische Offline-Tests `tests/test_condition_single_load.py` (Insert,
  fehlende PERSON, fehlender Elternbesuch, Elternbesuch anderer Person, ungültiges/Domain-falsches
  Concept, manipuliertes Typ-Concept, fehlende Freigabe, Version unbestätigt, Titel-Gate-Halt,
  ID-Konflikt, Idempotenz, Rollback per Insert-Trigger, dry-run-Default, Autorisierungs- und
  Schlüsselfehler, 16-Spalten-Vertrag). Gesamt: **677 passed / 11 skipped**, `unittest discover` OK.
* **Read-only-End-to-End gegen die echten Schemas (23.12.2026):** Präfilter auf Elternfall 6350 =
  genau die zehn 2006-Paar-Schlüssel; Dry-run des neuen Runners über Schlüssel 15132: 1 Treffer,
  Person-`load_ready=10`, `approved_by=Egor Porotikov`, `approved_at=2026-12-22`, `loaded_rows=0`,
  Ziel unverändert 0 Zeilen, Laufzeit ≈ 126 s. Dossier §14.6 ergänzt (Messprotokoll).
* **Konkreter Dry-run:** `python run_condition_occurrence_single_load.py --classification-key <falldiagartid>`.
  **Konkreter Execute (noch nicht ausgeführt, Schreibfreigabe steht aus):**
  `python run_condition_occurrence_single_load.py --classification-key <falldiagartid> --execute --authorize-single-condition-load`.
  Kein Insert, keine Commits, keine Datenbank-Writes.

## CONDITION_OCCURRENCE: erster erfolgreicher kontrollierter Einzel-Load (Stand 23.12.2026, sechsunddreissigster Schritt)

Der Auftraggeber hat am 23.12.2026 auf seine separate namentliche Schreibautorisierung hin den
**ersten Execute des kontrollierten CONDITION-Einzel-Loads** ausgeführt. Dieser Abschnitt
dokumentiert das Messergebnis (aggregiert, ohne personenbezogene Kennungen) - keine Signatur,
keine neue Freigabe.

* **Erster Execute:** `loaded_rows=1` über den Doppel-Flag-Pfad
  (`--execute --authorize-single-condition-load`, ein `--classification-key`, approved mode);
  die Zeile verlässt den vollen approved Pfad: signierte Registry (Gate `Egor Porotikov`,
  `2026-12-22`), historisches ICD-10-GM-2006-Paar-Mapping (freigegebene Paar-Bestätigung nach
  Dossier §17.6), Ziel-Concept **439314**, Condition-Type **32020**.
* **PostgreSQL-Verifikation (read-only, 23.12.2026):** `condition_occurrence` enthält genau **1**
  Zeile; `condition_concept_id = 439314`, `condition_type_concept_id = 32020`,
  `condition_status_concept_id` NULL (CD-D7), `condition_start_date` gesetzt,
  `condition_source_value` gefüllt; PERSON-Referenz gültig und identisch mit der Person des
  Elternbesuchs (`person_id` == Eltern-`person_id`), `visit_occurrence_id` referenziert den
  geprüften Elternbesuch (CD-D8); Eltern-`visit_occurrence` weiterhin genau 1 Zeile.
* **Wiederholungs-Dry-run (read-only, 23.12.2026, unabhängig nachgemessen):** über denselben
  Schlüssel: `existing_id_conflicts=1`, `loaded_rows=0`, `dry_run=True`, Ziel danach unverändert 1
  Zeile - vorhandene ID bleibt Konflikt, nie Update; Idempotenz und Doppel-Flag-Wache wirken.
* **Abschlussstatus:** PERSON ✔ (1 real geladen), VISIT_OCCURRENCE ✔ (1 real geladen),
  VISIT_DETAIL: Loader nur synthetisch verifiziert, die eine Zielzeile bleibt in der Provenienz
  ungeklärt (bestehender offener Punkt), CARE_SITE ✔ (Identitätsmapping, Reconciliation
  Pflichtprüfung), **CONDITION_OCCURRENCE: Einzel-ETL erfolgreich** - die Kette
  PERSON → VISIT_OCCURRENCE → CONDITION_OCCURRENCE ist damit mit echtem Zielschreiber gemessen.
* **Verbleibende Einschränkungen (unverändert bewusst):** Bulk-Load ist **nicht freigegeben** und
  bleibt nirgends implementierbar (kein Bulk-Pfad, kein `--row-limit` im Einzel-Runner); die
  übrigen neun `load_ready`-Paarzeilen des Elternfalls brauchen jeweils eigene namentliche
  Einzel-Autorisierungen; Version 23 bleibt insgesamt unbestätigt (nur die vier signierten Paare);
  die restlichen 2006-Codes und alle nicht freigegebenen `diagtypid` bleiben Concept 0 +
  `pending_review`; CD-D7-Status-Concept bleibt NULL; Diagnosen ohne Ziel-Elternbesuch bleiben
  `pending` (CD-D8); Titel-Gate und Datums-Wache bleiben Pflicht; Dagger-Strip bleibt aus.
* **Tests/Regression nach dem Load:** **677 passed / 11 skipped**, `unittest discover` OK. Keine
  weiteren Datenbank-Writes durch diese Dokumentation, keine Commits/Pushes.

## CONDITION_OCCURRENCE: CD-D13 Deduplizierung bestätigt und implementiert (Stand 23.12.2026, siebenunddreissigster Schritt)

Egor Porotikov bestätigte am 23.12.2026 namentlich **CD-D13** (Dossier §24.2/§24.8): Strategie B -
genau eine OMOP-Zeile je `falldiagnosenid` -, Auswahl nur unter aktiven Klassifizierungen nach
`diagartid` 5 > 4 > 2, spätestem `feststdatum`, kleinster `falldiagartid`; **Grandfathering
verpflichtend** (eine im Ziel vertretene Gruppe wird nie zweizeilig, die geladene Zeile bleibt
unangetastet); widersprüchliche Gruppen (Code/Version/Concept) bleiben ausnahmslos
`pending_review`. Erfassung und Umsetzung:

* **Registry:** signierter `deduplication`-Block in `mappings/condition_occurrence_mapping.json`
  (`approved_by Egor Porotikov`, `approved_at 2026-12-23`, Kette + Grandfathering machine-checked);
  der Konfig-Validator verwirft unsignierte oder abgedriftete Blöcke beim Laden.
* **Produktion:** einzige Heimat `shared/condition_deduplication.py`, ausgeführt vom
  Single-Load-Runner und vom Chain-Runner (approved mode) nach dem Transform, vor der Validierung;
  Transform und Loader bleiben dedup-frei (Guards). CD-D10 unverändert (ID = `falldiagartid` der
  gewählten Zeile). Neue aggregierte DQ-Gründe für grandfathered/superseded/conflicting; die
  Unified-DQ-Zeilen (`CONDITION DQ …`) melden jetzt auch die Resolver-Cachetreffer.
* **Messung am echten Fall (read-only, nach der Umstellung):** die 10 bisherigen
  `load_ready`-Zeilen schrumpfen auf **2 Insert-Kandidaten** (Schlüssel 15135 C54.8→198082 und
  62511 I89.8→435835); Gruppe 13342 ist grandfathered (4 Zeilen), 0 widersprüchliche Gruppen;
  die geladene Zeile 15132 bleibt die einzige Zielzeile. Jede der beiden verbleibenden Zeilen
  braucht weiterhin ihre eigene namentliche Einzel-Autorisierung.
* **Was sich nicht ändert:** keine Bulk-Freigabe, kein Bulk-Pfad; alle bestehenden Approval-Gates,
  Titel-Gate, Datums-Wache und Doppel-Flag-Wachen unverändert.
* **Regression:** **706 passed / 11 skipped**, `unittest discover` OK (u. a. 20 Dedup-Tests und
  5 Runner-CD-D13-Pfade; Loader-Tests laufen bewusst ohne den Dedup-Block, damit beide Regeln
  getrennt bewiesen bleiben). Keine Writes, keine Commits/Pushes.

## CONDITION_OCCURRENCE: Single-Load deutlich beschleunigt – Reflexions-Cache und Planer-Hinweis (Stand 23.12.2026, achtunddreissigster Schritt)

Der trockene Einzellauf wurde mit >10 Minuten berichtet; instrumentiert gemessen dauerte
derselbe Lauf 148 s, davon ~99 s SQL. Drei Messbefunde, alle ohne Eingriff in Approval-Gates,
signierte Dateien oder die Read-only-Zusage behoben:

* **Reflexion bei jedem Repository-Aufruf (~97 s von 99 s SQL):** `VocabularyRepository._table`
  reflektierte jeden Aufruf erneut über `pg_catalog` (704 `pg_constraint`- plus 352
  `pg_index`/`pg_class`/`pg_opclass`-Abfragen pro Lauf). Die Tabellenform ist innerhalb eines
  Laufs statisch, deshalb puffert das Repository die `Table`-Objekte jetzt pro Instanz
  (thread-sicher). Wirkung: 148,1 s -> 44,9 s, SQL-Aufrufe 3.678 -> 618, SQL-Zeit 99 s -> 17,6 s.
* **Cursor-Plan des Planner-Hinweises:** `fetch_dataframe` holt über Server-Cursor; PostgreSQL
  plant dann auf schnellen Start (`cursor_tuple_fraction` 0.1) - bei stets vollständig
  geholten, begrenzten Ergebnissen falsch: dieselbe Query 12,6 s unter Cursor-Plan gegen 1,2 s
  unter Vollergebnis-Plan (A/B in einer Verbindung gemessen). `read_only_connection` setzt jetzt
  verbindungslokal `SET LOCAL cursor_tuple_fraction = 1.0`; die Zusage
  `SET TRANSACTION READ ONLY` bleibt unverändert und wird weiter exakt geprüft (die beiden
  Mock-Guard-Tests prüfen nun die genaue Zwei-Statement-Folge, ein neuer Test prüft, dass
  Nicht-PostgreSQL-Verbindungen keinen der Hinweise erhalten).
* **Stufen-Timings** werden im Single-Load-Runner aggregiert protokolziert
  (`CONDITION single load timings (s): …`), ohne Zeilenwerte oder Kennungen.

Endmessung des trockenen Laufs (Schlüssel 15135, read-only): **33,9 s** gesamt
(gate 2,8 / extraction 8,3 / transform 14,0 / load 7,7), Pipeline-Ergebnis vor/nach
deckungsgleich (67 Kandidaten / 2 load_ready / 18 pending / 47 excluded, concepts_applied=2).
Restkosten sind zwei unausweichliche Vollscans, da DDL außerhalb dieses Repos liegt:
`orbis.fall` ohne Index auf `persnr` (5.270.740 Zeilen) und `orbis.fall_diag_arten` ohne Index
auf `fall_diagnosenid` (32.967.970 Zeilen) - Empfehlung an die Datenlake-Verantwortung.
Untersucht wurde nur mit EXPLAIN ohne ANALYZE und `pg_indexes`. **Regression: 707 passed /
11 skipped**, `unittest discover` OK. Keine Writes, keine signierte Datei geändert, keine
Commits/Pushes.

## Single-Patient-Import über alle fünf OMOP-Tabellen als Read-only-Dry-run (Stand 23.12.2026, neununddreissigster Schritt)

Auf Entscheidung „Option B" vom 23.12.2026: eine einzige ORBIS-Patienten-Nummer genügt jetzt,
um alle zugehörigen Datensätze für PERSON, VISIT_OCCURRENCE, VISIT_DETAIL, CARE_SITE (nur
Referenzprüfung) und CONDITION_OCCURRENCE in einem Lauf vorzubereiten -
`run_single_patient_omop_load.py --person-id <persnr>`.

* **Wiederverwendung statt zweiter Engine:** der Runner enthält keine eigene Extraktions-,
  Mapping- oder Transformationslogik; jede Stufe delegiert an die bestehende PERSON-Pipeline,
  die VISIT-Pipeline mit Registry-Freigaberegeln, die VISIT_DETAIL-Pipeline mit dem
  unterzeichneten Concept-Paar, die CS-D9-Care-Site-Auflösung und den vollständigen
  approved CONDITION-Pfad samt Pflicht-Titel-Gate und signierter CD-D13-Deduplizierung
  (Grandfathering liest die bereits installierten Ziel-IDs des Patienten).
* **Read-only by construction:** der Parser bietet genau `--person-id`, `--batch-size`,
  `--care-site-rule` - kein `--execute`, keine Autorisierung; kein Loader-Import, keine
  INSERT-Statement (Guard-Tests). Eine verweigerte Freigabe (z. B. CONDITION-Gate) lässt nur
  ihre eigene Stage scheitern.
* **Klassen und Parent-Reihenfolge:** jede Kandidatenzeile landet in genau einem Bucket
  `already_in_target / load_ready / pending / excluded / invalid`; vorhandene Eltern werden
  wiederverwendet, fehlende Eltern bleiben `pending` und gelten nie als gespeichert (ein
  gültiger, aber noch nicht geladener Patient macht seine Besuche `pending`; Details bleiben
  `pending`, bis der Elternbesuch wirklich im Ziel existiert).
* **Messung am echten Patienten (read-only, 23.12.2026):** 5 Fälle / 3 abgeschlossene Besuche
  (1 bereits im Ziel, 2 ladebereit) / 13 Aufenthalte im freigegebenen Umfang (1 bereits im
  Ziel, 5 ladebereit, 7 `pending` auf fehlende Eltern) / 67 Klassifizierungen
  (2 ladebereit = die beiden CD-D13-Paarzeilen, 18 `pending`, 47 `excluded` inkl.
  grandfathered/superseded) / 5 Organisationseinheiten, alle im Ziel verifiziert; Dedup
  selected=24 superseded=26 grandfathered=4 conflicting=0; Zielzeilen unverändert
  (visit_occurrence 1, visit_detail 1, condition_occurrence 1); writes=0, Exit 0, 62 s.
* **Geplanter Schreibmodus:** nur als Plan - `docs/single_patient_omop_load_write_plan.md`
  (eine Transaktion je Patient, Rollback bei jedem Konflikt, Idempotenz über
  already_in_target/CD-D13-Grandfathering, Wiederaufnahme durch Neableitung, namentliche
  Einzel-Patienten-Autorisation; Bulk bleibt ausgeschlossen). Nichts im Runner schreibt.
* **Regression:** 9 synthetische SQLite-End-to-End-Tests
  (`tests/test_single_patient_omop_load.py`), gesamt **716 passed / 11 skipped**,
  `unittest discover` OK. Keine Writes, keine Commits/Pushes.

## Single-Patient-Import: kontrollierter Schreibmodus implementiert (Stand 28.12.2026, vierzigster Schritt)

* **Auftrag:** der geplante Schreibmodus aus `docs/single_patient_omop_load_write_plan.md` ist
  jetzt implementiert - ein autorisierter `--person-id` schreibt alle ladebereiten Zeilen
  parent-first in GENAU einer Transaktion (PERSON → VISIT_OCCURRENCE → VISIT_DETAIL →
  CONDITION_OCCURRENCE), CARE_SITE bleibt referenz-only. Bestehende Guard-Loader, Transformer
  und Mappings werden wiederverwendet; kein zweiter Mapping-Pfad, kein Bulk, kein UPDATE,
  DELETE oder MERGE. Die einzelnen Einzel-Runner sind unverändert.
* **Transaktions-Adapter (Schritt 1):** `load_visit_occurrence`, `load_visit_detail`,
  `load_condition_occurrence`, `load_person_batches` und `load_person` nehmen jetzt ein
  optionales `connection` an. Mit Fremd-Connection laufen alle Prüfungen und Inserts auf der
  Connection des Aufrufers; Commit und Rollback gehören dem Aufrufer, alle Guards bleiben auf
  demselben Codepfad. Ohne Parameter ist das Verhalten byte-identisch wie bisher
  (`tests/test_load_connection_adapter.py`, 7 Tests: Insert+Rollback verschwindet spurlos,
  Bestandskonflikt ohne Überschreibung, Eltern-Guard gilt auch extern, Dry-run schreibt nie).
* **Scheduler und Guards (Schritte 2-3) in `run_single_patient_omop_load.py`:**
  `--execute` und `--authorize-single-patient-omop-load` sind zwingend paarweise und werden vor
  jedem Datenbankkontakt geprüft; fehlendes Paar ⇒ ValueError, keine Engine-Berührung.
  Reihenfolge in der Transaktion: Patient-Lock `pg_advisory_xact_lock(202612230, person_id)`
  zuerst (serialisiert Parallel-Läufe auf derselben Patientenkette; auf Nicht-PostgreSQL ein
  No-Op, in Tests injizierbar) → frisches Neulesen der Ziel-IDs innerhalb der Transaktion →
   Parent-first-Inserts. Arbeitsmenge bleibt read-phasen-klassifiziert: nur Zeilen, die die
   Read-Phase als `load_ready` klassifiziert hat, sind Kandidaten; die Elternexistenz wird nach
   jedem Eltern-Stage auf der frischen Transaktionssicht neu beurteilt - die ursprünglich
   protokollierte Regel "ein erst in dieser Transaktion eingefügter Elternsatz macht sein Kind
   nie ladebereit (Konvergenz über Folgeläufe)" wurde am selben Tag durch den einundvierzigsten
   Schritt korrigiert. Eigenes Ziel-ID bereits vorhanden ⇒
  überspringen (Idempotenz/Wiederaufnahme); Konflikt oder fehlende Elternreferenz im Loader ⇒
  ValueError ⇒ kompletter Patienten-Rollback. CD-D13 läuft erneut mit den frischen Ziel-IDs,
  damit Grandfathering korrekt greift; condition-Arbeitsrahmen werden auf das installierte
  16-Spalten-Vertragsbild projiziert. Statusberichte: `committed / noop / refused /
  rolled_back`, Kennzahlen aggregiert, keine Patienten-IDs in Logs.
* **Tests (Schritt 4):** Write-Modus-Suite auf dateibasiertem SQLite
  (`tests/test_single_patient_omop_write.py`, 10 Tests: Erfolgslauf, Parent-first-Reihenfolge
  per Hook-Spy, Gesamt-Rollback bei Stage-Fehler, ID-Konflikt nach veralteter Sicht ⇒
   Rollback unverändert, idempotenter Zweitlauf `noop` mit Grandfathering, Same-Transaction-
   Parent-Promotion (kompletter Patient in einem Lauf; vom einundvierzigsten Schritt
   übernommen), Read-Fehlschlag ⇒ `refused` ohne jeden Schreibversuch,
  Lock zuerst und blockierter Lock ⇒ Rollback, Autorisationspaar, Dry-run auf
  Write-Backend schreibt nichts). Gemeinsame Fixtures liegen in `tests/single_patient_harness.py`
  (bewusst nicht `test_*`-benannt). Wichtigster Befund dabei: In-Memory-`sqlite:///:memory:`
  rollt bei geschlossener Innen-Connection die Außen-Transaktion still zurück - die
  Write-Tests laufen deshalb absichtlich auf Datei-SQLite. Die Dry-run-Guard-Tests sind auf die
  neue Wirklichkeit umgeschrieben (exakte Flag-Menge inkl. Write-Paar, keine Bulk-Flags,
  Code-Scan verbietet INSERT/UPDATE/DELETE/MERGE/ON CONFLICT und CSV-Pfade im Runner, jedes
  `execute=True` muss an eine External-Connection gebunden sein).
* **Regression gesamt (28.12.2026):** `python -m pytest tests` **736 passed / 11 skipped**,
  `python -m unittest discover -s tests` Ran 736 OK. Gegen 716 sind 2 Adapter-Rollback-Tests
  der Bestands-Suiten, 7 Adapter-Tests und 10 Write-Tests neu. Gegen `dev_omop` wurde NICHTS
  geschrieben; der Write-Modus ist ausschließlich synthetisch verifiziert und wartet auf die
  separate namentliche Freigabe des Verantwortlichen für den ersten echten Einzel-Patienten-
   Import. Keine Commits/Pushes aus diesem Schritt.

## Single-Patient-Import: Parent-Promotion binnen derselben Transaktion und ehrliche CD-D13-Zählung (Stand 28.12.2026, einundvierzigster Schritt)

* **Auftrag nach erstem Dry-run am echten Patienten 478695:** zwei Punkte untersucht - ob ein
  erst in der Transaktion eingefügter Elternbesuch seine Kinder erreichen kann, und warum der
  CONDITION-Bucket `already_in_target=0` meldete, obwohl CD-D13-Grandfathering eine vorhandene
  Gruppe erkennt.
* **Untersuchung 1 (Parent-First) - Antwort ja, und Umsetzung:** die Loader prüfen die
  Elternexistenz mit einem SELECT auf derselben (`connection`), und jede Transaktion sieht ihre
  eigenen, noch nicht committeten Inserts - in PostgreSQL wie in SQLite. Die bisherige
  Runner-Regel, ein in dieser Transaktion eingefügter Elternsatz fördere sein Kind nie, war damit
  zu konservativ: ein kompletter Patient brauchte drei autorisierte Läufe. Der Scheduler liest
  nach dem PERSON- und nach dem VISIT_OCCURRENCE-Stage die Ziel-IDs auf derselben Connection neu
  und leitet die noch offenen Kinder-Stufen neu ab. Es ändert sich ausschließlich die
  Elternexistenz; Approval-Gate, Titel-Gate, CD-D5, Datums-Wache und CD-D13 laufen bei jedem
  Neuablauf unverändert und blockieren weiter. Der Loader bleibt die eigentliche Grenze: er
  verweigert ein Kind mit fehlendem Elternsatz und rollt den ganzen Patienten zurück; der
  Runner-Filter ist nur Vorfilter, damit ein korrekt wartendes Kind die Transaktion nicht
  grundlos abbricht.
* **Untersuchung 2 (CD-D13-Zählung) - Zählweise korrigiert, Semantik unverändert:** eine
  grandfatherete Gruppe ist genau deshalb im Ziel, weil eine ihrer eigenen Kandidatenzeilen schon
  geladen ist. Diese Zeile wurde bisher über `outcome.excluded` als `excluded` gezählt, obwohl
  ihre Primärschlüssel-ID im Ziel liegt, darum `already_in_target=0`. Der Bucket-Zähler sichtet
  jetzt auch die ausgeschlossenen Zeilen: liegt die eigene `condition_occurrence_id` im Ziel,
  zählt sie als `already_in_target`, sonst als `excluded`. Das ist reine Berichterstattung - die
  Grandfathering-Sicht bleibt unverändert im CD-D13-DQ-Zähler (`grandfathered`), und der
  Schreibpfad fasst eine grandfatherete Gruppe weiterhin nie an.
* **Tests:** `tests/test_single_patient_omop_write.py` auf 12 Tests erweitert (derselbe Lauf
  speichert die ganze Kette - Parent-Promotion; das Ambiguitäts-Concept bleibt nach Promotion
  `pending` - Gate unverrückt; grandfatherete Zielzeile zählt ehrlich als `already_in_target`;
  idempotenter Zweitlauf meldet `already_in_target=1`). Der alte laufweise-Konvergenz-Test ist
  durch den Ein-Lauf-Promotion-Test ersetzt. Regression gesamt **738 passed / 11 skipped**,
  `unittest discover` OK. Gegen `dev_omop` wurde nichts geschrieben; der Write-Modus bleibt
   ausschließlich synthetisch verifiziert und wartet auf die namentliche Einzel-Patienten-
   Freigabe. Keine Commits/Pushes.

## Single-Patient-Import: Sicherheitsprüfung auf echter PostgreSQL und nachgemessene Insert-Zahl (Stand 28.12.2026, zweiundvierzigster Schritt)

* **Auftrag:** neunte Sicherheitsprüfung vor dem ersten echten Import - Transaktionsverhalten auf
  einer isolierten echten PostgreSQL prüfen (Promotion, Rollback am letzten Stage, Advisory-Lock,
  CD-D13-Grandfathering, nur approved/load-ready), alle Regressionen laufen lassen, die erwartete
  Insert-Zahl aus den aktuellen Daten nachmessen. Weiter: keine Schreibung gegen `dev_omop`, keine
  Commits/Pushes.
* **Isolation:** an der realen Instanz fehlen `CREATEDB` und das Anlegen eines Schemas in
  `datalake`; der Rollen gehören nur `datalake`/`postgres`. Die Prüfung lief deshalb gegen einen
  Wegwerf-Container `postgres:17.4-alpine` (gleiche Majorversion wie der Produktknoten, 17.4,
  Isolation `read committed` read-only erfragt) in einer zufälligen `sp_write_test_<id>`-
  Schema; `orbis`/`dev_omop` werden vom Guard hart abgelehnt.
* **Beweissuite:** `tests/test_single_patient_omop_write_postgres.py` (4 Opt-in-Tests, Muster wie
  `tests/test_person_csv_loader_postgres.py`) auf PostgreSQL 17.4 grün: (1) eine Transaktion auf
  LEERER Zielablage fördert die Eltern - Person, Besuch, Detail und CD-D13-Gewinner committen im
  selben Lauf; (2) erzwungener Fehler am letzten CONDITION-Stage rollt den ganzen Patienten
  zurück, auch die zuvor eingefügten Detailzeilen, Bestandszeilen bleiben unberührt; (3) ein von
  einer Zweitverbindung gehaltenes echtes `pg_advisory_xact_lock` blockiert den Schreiber messbar
  bis zum Commit der Zweitverbindung; (4) grandfatherete Gruppen zählen ehrlich, und es landen nur
  approvede, lastbereite Zeilen im Ziel - das Ambiguitäts-Concept landet nie.
* **Nebenbefund behoben:** `fetch_dataframe` belässt `stream_results` (Server-Cursor) auf der
  übergebenen Verbindung; ein späterer INSERT auf derselben Verbindung stirbt in PostgreSQL als
  `DECLARE CURSOR FOR INSERT`. Die Frischsicht-Leser in `_fetch_target_ids` nutzen deshalb jetzt
  ein normales `connection.execute` (patientenbegrenzt, klein). Auf SQLite war das unsichtbar.
* **Nachgemessene Insert-Zahl statt 19: erwartete 18.** Die Klassifizierung des Schreibpfads selbst,
  read-only auf frischer Sicht nachgespielt (aggregiert, ohne Kennungen), ergibt für den
  Kandidatenpatienten: `person=0 visit_occurrence=2 visit_detail=12 (5 + 7 befördert)
  condition_occurrence=4 (2 + 2 befördert)`, Gesamtsumme 18. Eine der drei
  `parent_visit_absent_cd_d8`-Bedingungen bleibt wartend, weil ihr Elternbesuch nicht unter den
  zwei einfügbaren Besuchen ist - die zuvor genannte 19 zählte einen Beförderung zu viel.
* **Regression:** `pytest tests` **738 passed / 15 skipped** (11 PERSON- + 4 neue PG-Opt-in-Tests),
  `unittest discover` Ran 738 OK; die PG-Suite ohne Opt-in-Variable übersprungen. Zielzeilenzahlen
  gegen `dev_omop` unverändert; keine Commits/Pushes.

## Post-Load-Validierung: Ein Patient, Quelle gegen Ziel, vollständig read-only (Stand 28.12.2026, dreiundvierzigster Schritt)

* **Auftrag nach dem ersten committed Import (PERSON 0, VISIT_OCCURRENCE 2, VISIT_DETAIL 12,
  CONDITION_OCCURRENCE 4):** ein Validierungs-Läufer, der alle Quelldaten des Patienten durch
  dieselben bestehenden Pipelines schickt und die tatsächlichen Zielbestände dagegenhält -
  IDs/Beziehungen, Datums-/Zeitintervalle, Concept-Mappings, CARE_SITE-Referenzen, CD-D13-
  Gruppierung, Pending-/Excluded-Gründe; fehlende, zusätzliche und abweichende Zeilen getrennt;
  Bestandszeilen ebenfalls fachlich geprüft; aggregiert, keine Kennungen in Logs; keine Schreibrechte,
  keine Commits. Keine neuen Mapping-Entscheidungen - die Erwartung ist ausschließlich, was die
  bestehenden Pipelines ableiten.
* **Umsetzung:** `validate_single_patient_omop.py` (Runner, nur lesend, keine Autorisierung,
  kein `--execute`) mit Logik in `validation/single_patient_omop_validation.py`; Lesepfade über
  `read_only_connection`, Erwartungs-/Ist-Rahmen im Speicher verglichen, Exit 0 aligned /
  2 attention / 1 error. Wiederverwendet: Trockenlauf samt Sammel-Rahmen, Approval-Gates,
  CD-D13 samt Grandfathering, Titel-Gate, CS-D9-Auflösung.
* **Zwei Validierungsregeln, die der Lade-Pfad nicht braucht:** die Blockliste läuft auch über
  eine Sicht OHNE Dedup - eine Zeile, die der Validator selbst auf `pending`/`rejected` hält,
  darf nicht im Ziel liegen, auch wenn Grandfathering die Gruppe inzwischen erklärt; und
  `extra_in_target` bedeutet unbekannte Herkunft - eine eingetragene Kandidatenzeile erscheint
  als Verletzung oder Gruppen-Fund, nie als "extra".
* **Erster echter Lauf am importierten Kandidatenpatienten (read-only, aggregiert):** alle
  Stufen `ok`; VISIT_OCCURRENCE 3/3, VISIT_DETAIL 13/13, CONDITION_OCCURRENCE 5/5 im Ziel,
  `missing=0 extra=0 deviating=0`, Eltern-/Personen-Referenzen 0 Verletzungen, CARE_SITE 5/5
  referenziert und vorhanden, CD-D13: 0 doppelt geladene Gruppen, 5 grandfatherete Gruppen mit
  je genau einer Zielzeile.   Befunde gesamt 2, beide in BESTANDSZEILEN vor diesem Import: die
  PERSON-Zeile weicht in Concept-/Jahres-/Datums-/Quellwert-Feldern von der heutigen Pipeline-
  Ableitung ab (sie wurde je vor dem aktuellen Stand geladen), und ein Bestandbesuch weicht in
  einem Referenzfeld ab. Exit 2 (attention) - die 18 neu geschriebenen Zeilen sind selbst
  fehlerfrei. Die Provenanz beider Findings ist read-only aufgeklärt und liegt als Dossier
  `docs/provenance_single_patient_findings.md` vor: PERSON-Zeile = Muster der 1,64-Mio.-
  Massenbefüllung (nur 6 Projektladezeilen haben die betroffenen Felder; nicht dieses Projekt),
  Bestandbesuch = eigene Stufe vor CS-D9 (Laden vor 18.12, Regel kam 21.12). Keine Korrektur,
  keine Mapping-Änderung.
* **Tests:** `tests/test_single_patient_omop_validation.py` (14 synthetische Offline-Tests auf
  der gemeinsamen Fixture: aligned nach Komplettschreibung, fachlicher Bestandlauf mit
  gemeldeten Abweichungen, fehlend/zusätzlich/abweichend getrennt, Doppel-Load-Gruppe,
  gewartete Zeile im Ziel, Referenzverletzung, Stage-Fehler => error, reine Vergleichs- und
  Normalisierungs-Funktionen; Guard: kein Schreib-SQL, keine Schreib-Argumente,
  `read_only_connection` + Vertragsspalten). Regression gesamt **752 passed / 15 skipped**,
  `unittest discover` Ran 752 OK. Gegen `dev_omop` wurde nichts geschrieben; keine Commits.

## Multi-Patient-Benchmark: die Single-Patient-Pipeline bis 1000 Patienten (Stand 28.12.2026, vierundvierzigster Schritt)

* **Runner:** `run_multi_patient_omop_benchmark.py` - vollständig read-only (nur
  `read_only_connection`, kein `--execute`, keine Autorisierung, keine Bulk-Option, kein
  Loader-Import; Guard-Tests scannen Quelle und Argumentmenge). Pro Patient läuft die
  UNVERÄNDERTE `run_single_patient_omop_dry_run` samt aller Approval-Gates, Titel-Gate und
  CD-D13; die Single-Patient-Pipeline selbst wurde nicht angefasst.
* **Selektion:** deterministisch und berechtigungsbegrenzt - nur Patienten, deren PERSON
  bereits in der freigegebenen Ziel-Population liegt UND die einen abgeschlossenen ORBIS-Fall
  tragen, `ORDER BY person_id LIMIT n`; harter Cap `MAX_BENCHMARK_PATIENTS = 1000`.
* **Geschwindigkeit ohne Verhaltensänderung:** patientenunabhängige Gate-Eingänge
  (Visit-Regeln, Detail-Freigabe, Condition-Config/Konzepte/Resolver, Katalog-Jahres-Wörterbuch)
  werden einmal pro Lauf aufgelöst und über die bestehenden DI-Parameter injiziert.
* **Messung gegen das echte Schema (aggregiert):** limit 2 -> 102 s, limit 10 -> 419 s
  (Ø 40,8 s, p95 65,1 s), limit 50 -> 2049 s (Ø 40,7 s, p95 66,2 s, max 76,1 s); 62/62
  erfolgreiche Dry-runs, keine Stage-Fehler, kein `invalid`, keine conflicting Dedup-Gruppen.
 visit_detail/Condition sind in der ungeladenen Kohorte parentenbedingt `pending` (CD-D8-Kette),
  die Besuche selbst `load_ready`. Details und Hochrechnung (100 ≈ 1,1 h, 1000 ≈ 11,3 h):
  `docs/multi_patient_benchmark.md`.
* **Tests:** `tests/test_multi_patient_benchmark.py` (8): deterministische, zulassungsgeprüfte
  Selektion; Limit-Cap; Aggregation über Patienten; Fehlerbuchführung (Exception und Stage-Fehler
  zählen, brechen nicht); leerer Kohortenfall; Log-Freiheit von Patienten-Kennungen und
  Quellcodes; Quellen-Guard auf Schreib-SQL/Schreib-Argumenten.
* Keine Commits/Pushes; gegen `dev_omop` wurde nichts geschrieben.

## Performance Phase 1 und 2A: Profiling, Read-only-Scope, Reflection-Cache (Stand 28.12.2026, fünfundvierzigster Schritt)

* **Phase 1 (nur Messung, Bericht `docs/performance_profiling_phase1.md`):** die Pipeline ist
  netzwerklatenzgebunden, nicht datenbanklastig (cProfile: 33,3 von 34,6 s in `psycopg wait`).
  Pro Patient ~725 Statements, ~67 READ-ONLY-Kurztransaktionen (je 2 `SET`-Round-Trips) und
  ~1270 pg_catalog-Reflection-Statements; die größte Stage ist die Condition-Stufe (22,4 s).
* **Phase 2A (implementiert):** `read_only_scope` in `extract/postgres_utils.py` - eine geteilte
  READ-ONLY-Transaktion pro Patient im Benchmark; verschachtelte `read_only_connection(engine)`
  reusing dieselbe Connection (thread-lokal, engine-isoliert, anderer Engine => Ablehnung), die
  Transaktion wird auf JEDEM Exit-Pfad explizit zurückgerollt, ein `commit` existiert nirgends.
  `shared/table_reflection.py` - Reflection-Cache pro Engine (WeakKey, Schlüssel (schema,
  tabelle)), genutzt von allen Extract-Modulen, dem Concept-Klassen-Check und den Loader-
  Reflektionen; keine globalen Engine-übergreifenden Einträge, fehlgeschlagene Reflection
  vergiftet den Cache nicht. Der Write-Modus (`run_single_patient_omop_load.py`
  `--execute`) ist unverändert und referenziert den Scope nicht (Guard-Test).
* **Messung, identische 10-Patienten-Kohorte, Vorher/Nachher:** Wall 421,5 s -> 306,3 s
  (Ø 41,1 -> 29,5 s, p95 66,0 -> 45,7 s); Statements 6403 -> 2055 (davon Reflection
  4361 -> 1271, READ-ONLY-Transactions 654 -> 25, `SET LOCAL` 654 -> 25); Pool-Checkouts
  654 -> 25; Statement-Ausführungszeit 197,8 s -> 17,7 s. Die 734 Business-SELECTs sind
  absolut zählgleich.
* **Identitätsnachweis:** Bucket-Zähler, Care-Site-Zustände, Dedup-Kennzahlen,
  Erfolgs-/Fehlerbuchführung sind zwischen Vorher- und Nachher-Lauf EXAKT identisch
  (JSON-Digest-Vergleich). CD-D13, CS-D9, Titel-Gate, Approval-Gates: unverändert.
* **Tests:** `tests/test_read_only_scope_and_reflection_cache.py` (17): Connection-Reuse,
  Engine-Isolation, Thread-Isolation, Rollback auf Happy-Path und Fehlerpfad, kein Commit im
  Scope-Quelltext, Write-Runner referenziert den Scope nicht; Reflection-Cache: Treffer ohne
  Statements, Cache-Keys, kein Vergiften, Engine-Trennung. Regression **777 passed / 15 skipped**,
  `unittest discover` Ran 777 OK; die 4 PostgreSQL-Schreibtests + 7 Adapter-Tests sind auf
  echtem PostgreSQL 17.4 grün (11 passed). Gegen `dev_omop` wurde nichts geschrieben;
  keine Mapping-Änderung; keine Commits/Pushes.


## Performance Phase 2B: CS-D9-Wiederverwendung und Approval-Verifizierung pro Lauf (Stand 28.12.2026, sechsundvierzigster Schritt)

* **CS-D9 pro Lauf (Maßnahme 3):** die Visit-Stufe löst die Fall-Einheiten über CS-D9 auf;
  die Care-Site-Stufe löste dieselben Fälle mit denselben Eingaben ein zweites Mal neu.
  Der Trockenlauf legt die Auflösung jetzt in einem Laufzustands-Wörterbuch ab, das die
  Care-Site-Stufe wiederverwendet; ohne Vortastring (Direktaufruf, altes Verhalten) resolving
  die Stufe wie gehabt selbst. Kein globaler Cache: das Wörterbuch lebt nur innerhalb eines
  `run_single_patient_omop_dry_run`-Aufrufs. Messung allein: 306,3 -> 289,9 s, Statements
  2055 -> 2035 (genau die zwei Resolution-SELECTs pro Patient weniger).
* **Approval-Verifizierung pro Lauf (Maßnahme 4):** `resolve_approved_condition_concepts`
  prüft das signierte Registry gegen die installierte Vokabel - der Benchmark-Bereitschafts-
  schritt tut das seit je einmal pro Lauf und scheitert hart, wenn das Gate ablehnt; die
  Auflösung wird jetzt über denselben DI-Mechanismus wie Visit-Regeln und Resolver pro
  Patient weitergereicht (`condition_concepts`). Ohne DI-Parameter - jeder Einzel-Patient-
  Läufer und der Schreibmodus - verifiziert die Condition-Stufe wie bisher selbst; der
  Schreibmodus übergibt den Parameter nie (Guard-Test auf die Schreibquelle).
  Messung allein: 289,9 -> 287,5 s, Statements 2035 -> 2015 (Vokabel-Pin- und
  Concept-Klassen-Prüfung pro Patient entfällt).
* **Kumuliert Phase 2A+2B auf derselben 10er-Kohorte:** Wall 421,5 -> 287,5 s
  (Ø 41,1 -> 27,7 s, p95 66,0 -> 43,8 s), Statements 6403 -> 2015, Transaktionen 654 -> 25.
  Bucket-Zähler, Care-Site-Zustände, Dedup-Kennzahlen (CD-D13), Pending-/Excluded-Zähler und
  Erfolgsbuchführung nach jedem einzelnen Schritt EXAKT identisch (JSON-Digest-Vergleich
  über alle Läufe).
* **Tests:** `tests/test_phase2b_care_site_and_concept_reuse.py` (7): eine Resolution pro
  Trockenlauf, Reportgleichheit mit/ohne Wiederverwendung, Stufe ohne Cache resolving selbst,
  kein globales Cache-Zustandsobjekt; Verifizierung ohne DI pro Trockenlauf, injizierte
  Konzepte überspringen Nachprüfung bei identischen Buckets/Gate/CD-D13-Werten,
  Schreibquelle injiziert nie. Regression **784 passed / 15 skipped**, `unittest discover` OK;
  die PostgreSQL-Schreibsuite (4) plus Adapter-Tests (7) erneut grün auf echtem PostgreSQL
  17.4 (11 passed). Gegen `dev_omop` wurde nichts geschrieben; keine Mapping-Änderung;
  keine Commits/Pushes.

## Performance Phase 2C: CTE-Bündelung der ORBIS-Quellabfragen (Stand 28.12.2026, siebenundvierzigster Schritt)

* **Ausgang (EXPLAIN ANALYZE, read-only, echter Datenbestand, PostgreSQL 17.4):** die vier
  Frames der Einzel-Patient-Kette kosteten vier Separate Parallel-Seq-Scans über `fall`
  (je ~1,0-1,1 s) plus bei den Klassifikationen einen Parallel-Seq-Scan über 33 Mio.
  `fall_diag_arten`-Zeilen (1,9 s) und einen `fall_status`-Seq-Scan PRO Falls-Zeile
  (SubPlan, 90 ms x n). Gesamt ~8,4 s/Patient.
* **Umsetzung:** zwei CTE-Statements in `extract/condition_occurrence_postgres_extract.py` -
  `extract_condition_cases_with_windows` (ein `MATERIALIZED`-Scan liefert Fall-Felder UND
  die CD-D3-Zeitstempel; der `fall_status`-Nachweis ist einmal pro Statement statt pro Fall
  vorgeprüft, boolesch identisch zur bisherigen `EXISTS`-Bedingung) und
  `extract_condition_diagnosis_classifications` (Person-Fälle als CTE, Diagnosen und
  Klassifikationen in einer Abfrage; die Aufteilung in die beiden alten Frames erfolgt
  primärkey-exakt, ohne Duplikate und mit unveränderter INNER-/NULL-Semantik).
  Das `MATERIALIZED`-Keyword ist dialect-gesteuert (nur PostgreSQL 12+). Die vier alten
  Extraktoren bleiben für Ketten- und Readiness-Läufer unverändert.
* **Äquivalenzbeweis auf dem echten Schema (read-only, identische 10er-Kohorte):** 40 von 40
  Frame-Vergleichen (cases, windows, diagnoses, classifications je Patient) Spalten-,
  Zeilen- und wertgleich inkl. NULL-Behandlung; Rohextraktion 88,2 s -> 52,9 s.
* **Messung (derselbe Benchmark, einzelne Stufe):** 287,5 -> 251,3 s Wall, Ø 27,7 -> 24,0 s,
  p95 43,8 -> 36,5 s, Statements 2015 -> 1995 (genau zwei eingesparte Statements pro
  Patient = vier Abfragen -> zwei). Buckets, Care-Site-Zustände, CD-D13-Dedup,
  Pending-/Excluded- und Erfolgsbuchführung wieder EXAKT identisch (JSON-Digest).
* **Kumuliert Phase 2A/2B/2C:** Ø 41,1 -> 24,0 s (-42 %), Wall 421,5 -> 251,3 s,
  Statements 6403 -> 1995, READ-ONLY-Transaktionen 654 -> 25; nach jedem Schritt identische
  Ergebnis-Zähler.
* **Tests:** `tests/test_condition_bundle_extract_phase2c.py` (6): Frame-Äquivalenz alt/gegen
  neu auf synthetischer SQLite-Kette, NULL-Links-/Storno-Semantik, leere Auswahl,
  Dialect-Wächter (SQLite ohne MATERIALIZED-Keyword, PostgreSQL damit), Splitter-Grenzen.
  Regression **790 passed / 15 skipped**, `unittest discover` OK; die
  PostgreSQL-Schreibsuite plus Adapter-Tests erneut grün auf echtem PostgreSQL 17.4
  (11 passed). Gegen `dev_omop` wurde nichts geschrieben; keine Mapping-Änderung;
   keine Commits/Pushes.

## CONDITION-Mapping-Qualitätsanalyse: die 2020 Pending nach Ursachen, Simulation realer Promotion (Stand 28.12.2026, achtundvierzigster Schritt)

* **Auftrag und Werkzeug:** rein lesende Ursachenanalyse der 2020 Pending-Diagnosen der
  50-Patienten-Benchmark-Kohorte mit dem neuen Runner `run_condition_mapping_quality_analysis.py`
  (kein `--execute`, keine Autorisierung, kein Loader-Import — quellgeprüfte Wächtertests;
  nutzt `read_only_scope` wie der Benchmark). Klassifikation ausschließlich über den
  `_dq_reason` des Validators (das erste stoppende Gate; CD-D8 läuft zuletzt), Zähler
  patientenweise gegen den Dry-Run-Report nachgerechnet (Drift 0), Exit 0 nur bei
  Partitionssumme + 0 Audit-Verletzungen + 0 Drift.
* **Ergebnis (Dossier `docs/condition_mapping_quality_50_patients.md`):** die Pending zerfallen
  disjunkt in 1732 Parent-absent (85,7 %), 199 CD-D5 und 89 Titel-Gate; keine Zeile wegen
  Approval-Gate, Dedup-Konflikt oder Datums-Wache. Die Eltern der 1732 liegen zu 1067 in diesem
  Lauf als `load_ready`-Visits (vom bestehenden Parent-first-Schreibpfad in eigener
  Transaktion befriedigbar), zu 81 in abgeschlossenen, aber unklassifizierten Fällen und zu 584
  außerhalb des Vollfall-Scopes. Die In-Memory-Simulation exakt des Promotion-Mechanismus
  (`_rebase_case_target_flags` + reale Transform/CD-D13/Validator-Kette) hebt 1067 auf
  `load_ready`, die restlichen 953 Pending bleiben aus denselben Gates — geschlossen
  (1067 + 665 = 1732). Echtes Mapping-Gap sind nur die 288 Nicht-Parent-Zeilen (134 an
  bestätigungslosen Versionen, darunter der Versions-23-Cluster; 89 Titel-Gate-Halte; 67
  mehrdeutige, 4 Maps-to-fehlende, 2 fehlende Codes, davon unabhängig von Versionen, Beispiel
  `M51.1` in 43); alle 288 haben zusätzlich einen fehlenden Elternbesuch.
* **Excluded-Audit (3651):** 2779 CD-D13-superseded, 397 CD-D4, 330 DUP-Parent, 85 CD-D5,
  26 Titel-Gate, 34 CD-D3; Gruppen-Audit gegen `apply_cd_d13_selection` mit **0 Verletzungen**
  (5671 Kandidaten, 0 Konflikte; 185 vollständig stornierte Gruppen sind entscheidungsfrei per
  Design und werden separat gezählt). Ein erster Audit-Entwurf meldete 185 Schein-Verletzungen
  und 237 Schein-Grandfathering-Fehltreffer — korrigiert auf die echte Gruppen-Semantik,
  nachgemessen mit 0.
* **Tests:** `tests/test_condition_mapping_quality_analysis.py` (17): Partition/Label-Vollständigkeit,
  disjunkter Parent-Split, Mehrfach-Ursachen-Zählung, Gap-Filter ohne Parent-Zeilen, CD-D13-Audit
  (sauber/Grandfathering/eingepflanzte Fehler), echte Pending-Kette mit CD-D8-Grund,
  Promotion nur über hypothetische Eltern, geschlossene Gates in der Simulation,
  Bucket-Treue des Runners, Write-Oberflächen- und Mapping-Datei-Quellwächter. Regression
  **807 passed / 15 skipped**, `unittest discover` OK. Gegen `dev_omop` wurde nichts
  geschrieben; keine Mapping-Entscheidung; keine Signaturen geändert.

## Docker-Integrationstest mit echten ORBIS-Daten (Stand 29.12.2026, neunundvierzigster Schritt)

Auf Owner-Auftrag wurden die unveränderten Pipelines gegen eine isolierte Docker-PostgreSQL-17
(`omop_etl_test`, nur 127.0.0.1, kein Volume) mit einer Kopie echter Daten getestet; Report
`docs/docker_real_data_integration_test.md`. Aufbau: 13 `dev_omop`-Tabellen nach gemessener DDL
(67 Constraints, 25 Indizes), Vokabular-Zielsubset (27.338 Concepts: 17.490 ICD10GM + 8.357
Maps-Ziele; 38.148 Edges; Pins gemessen wie signiert), `care_site`-Identitätskarte 9.840,
ORBIS-Referenz voll (diagnosen 416.421) und nach Owner-Freigabe die deterministische
50-Patienten-Kohorte (537 Fälle, 2.015 Aufenthalte, 5.671 Diagnose-Art-Zeilen) als Kopie.
Umleitung ausschließlich über Prozess-Env; `.env` unangetastet, Datalake nur read-only.

Ergebnis: 49 `committed` + 1 `noop`, Inserts 50 Personen / 191 Besuche / 798 Details /
**1.067 Conditions — exakt die simulierte Förderzahl des 50-Patienten-Dossiers**. Parent-first-
Promotion in-Transaction wirksam; keine Concept-0/PENDING-Zeile im Target; FK-Prüfungen allseitig
0 Verwaiste; `validate_single_patient_omop.py` 50/50 `aligned` (exit 0); zweiter Voll-Loop 50×
`noop` (Idempotenz); erzwungener Intermediate-Fehler (Test-Trigger, nur Test-DB) →
`rolled_back` mit 0 Restzeilen und danach vollständige Wiederholung. Keine Mapping-, Signatur-
oder Code-Änderung; keine Commits/Pushes im Test. Randnotiz: PERSON liest `orbis.patient` +
`orbis.natperson` (beide Tabellen müssen in einer Test-DB existieren); die installierte
`care_site` zählt aktuell 9.840 (nicht 9.838 vom 18.12.).

## VISIT-Scope-Analyse: die 665 Scope-Pending der 50-Patienten-Kohorte (Stand 29.12.2026, fünfzigster Schritt)

Neuer rein lesender Treiber `run_visit_scope_quality_analysis.py` (kein `--execute`, keine
Loader-Importe, Guard-Tests; nutzt `_patient_pass`, den CD-D13-Tail, den Validator und
`simulate_parent_promotion` des Mapping-Qualitätslaufes unverändert; lid-/Aufenthalts-Aggregate
über `read_only_connection` + `fetch_dataframe`; CS-D9 über den echten Resolver). Dossier:
`docs/visit_scope_quality_50_patients.md`. Ausgeführt gegen die isolierte Docker-Kopie der
Kohorte (read-only; Katalog-Labels und `orbis.falltypen` zusätzlich read-only am Datalake).

Ergebnis: Die 665 Scope-Zeilen hängen an 251 verschiedenen Fällen (disjunkt). Gruppe A: 81
Zeilen an 11 abgeschlossenen Fällen, die über lid 13 („teil“, Katalog 85656) klassifiziert
sind — alle strukturell valide, CS-D9-lösbar; die Simulation promotert bei lid-13-Freigabe
exakt 81 Conditions. Gruppe B: 584 Zeilen an 240 Fällen mit `falltyp = 1` „aktueller Fall“
(239) bzw. `falltyp = 3` „storniert“ (1); kein einziger hat ein Entlassdatum (193 ohne Ende,
47 ohne beide), die lid-Verteilung ist amb 192 / vor 47 / keine Statuszeile 1 — diese Fälle
scheitern heute am fehlenden Abschlussdatum, nicht erst an der Scope-Regel, und promotern in
der Simulation 0. VISIT_DETAIL-Effekt der Scope-Erweiterung: 0 (keine Aufenthaltszeile im
signierten Detail-Scope auf einem betroffenen Fall). Reconciliation: Partition 665+199+89=953
(=2020−1067), Excluded unverändert 3651, CD-D13-Audit 0 Verletzungen (1576 ehemalige
`superseded`-Zeilen tragen nach dem echten Load korrekterweise `grandfathered`; 1203+1576 =
2779), keine neuen Freigaben. Freigabebedarf liegt allein bei lid 13; falltyp 1/3 werden dem
Eigentümer als bewusst ausgeschlossen empfohlen.

## lid-13-Prüfungsdossier: Prüfungsgrundlage für eine „teil“-Entscheidung (Stand 29.12.2026, einundfünfzigster Schritt)

Rein lesende Prüfung einer möglichen lid-13-Zuordnung (Katalog 85656, longtext „teilstationär“,
Blatt-Eintrag gültig bis 4000). Datalake und Docker-Kopie ausschließlich read-only; keine
Mapping-, Registry-, Code- oder Signaturänderung; Dossier `docs/visit_lid13_mapping_review.md`
ist bewusst unbesetzt (Entscheidungsfeld leer).

Befunde (aggregate only, 29.12.2026): lid 13 erscheint fast ausschließlich allein — 62.592
abgeschlossene Fälle mit nur lid 13, daneben nur 56× (10,13), 37× (12,13), je 3× (1,13) und
(11,13) sowie 2× (10,12,13); insgesamt ≈ 62.693 Fälle. Der klinische Fingerabdruck ist
tagesklinisch: Fallspannen-Median 0,27 Tage (lid 11: 3,59), P95 56,3 Tage bei Modus 3
Aufenthalte je Fall, Top-Einheiten durchweg Tageskliniken (Onkologie 12.361, Schmerz 3.491,
DER/NRO-Pneumologie, Dialyse) und „Station 5.6“ (28.739). Die Kohorte enthält genau 11 solche
Fälle; ihre Förderzahl 81 Conditions und 0 VISIT_DETAIL-Betroffenheit stammen unverändert aus
der Simulation des fünfzigsten Schritts. Entscheidende Domänen-Evidenz: die installierte
Vollvokabel (Visit 20211216) besitzt **kein** Standard-Visit-Konzept für teilstationär/
day-care (Volltextsuche über 6,56 Mio. Konzepte; einziger naher Treffer ist ein LOINC-Measurement-
Gruppenkonzept); jede Zuordnung wäre daher eine Konventionsentscheidung — 9201 überzeichnet die
1,61-Mio.-Inpatient-Population, 9202 würde die 201-er Outpatient-Population zu 99,7 % dominieren.
Eine Ergänzung der Präzedenz auf 11 > 1 > 13 ließe alle 1.613.281 heute klassifizierten Fälle
unverändert. Die Optionen A (→ 9201), B (→ 9202) und C (bewusst pending lassen) sind im Dossier
mit Kosten dargestellt; aus Mapping-Disziplin ist C die einzig automatisch ableitbare — eine
Empfehlung als Freigabe ist damit nicht verbunden. Nur eine neue namentliche Registry-Entscheidung
entscheidet.

## CONDITION Mapping-Verbesserungsrunde: die 288 offenen Zeilen der 50-Patienten-Kohorte (Stand 29.12.2026, zweiundfünfzigster Schritt)

Rein lesende Untersuchung der 288 Mapping-Gap-Zeilen (199 CD-D5 + 89 CD-D6a) gegen die isolierte
Docker-Kopie; alle Simulationen liefen durch die echten Resolver-/Transform-/CD-D13-/Validator-
Funktionen mit synthetischen In-Memory-Config-Kopien (DI wie im Benchmark; ausgelieferte Registry,
Pins und Signaturen unberührt; keine Gate-Umgehung). Dossier:
`docs/condition_mapping_improvement_review.md`.

Befunde: Alle 134 Zeilen mit ungeklärter Katalogversion gehören zu Version 23 (2006); ids 10 und 20
sind Vor-GM-Altlasten (5 bzw. 6 Programmzeilen) mit 0 Kohortenzeilen. Disjunkte Kategorien:
A=97 (v23-Paare mit eindeutigem Standard-Ziel und unverändertem Titel gegen 43 — 66 Paare,
Ziel-Concepts gemessen), B=118 Titel-Holds (89 aktuelle CD-D6a + 29, die bei jeder
23-Bestätigung ins Titel-Gate wandern), C=67 mehrdeutige Zeilen über 30 Codes (Kandidatenziele
gelistet, u. a. M51.1 → 75344/4216397; die Engine kann bei ≥2 Zielen nichts freigeben), D=6
(4 maps_to_missing C77/C78 + 2 Dagger-Literale H36.0*/G82.0- → CD-D12-Aktivierungsfall), E=0;
Summe exakt 288. Simulation: 97 von 199 CD-D5-Zeilen bestehen ihr Concept-Gate (84 sofort
`load_ready`, 13 nur noch Eltern-blockiert an offenen Fällen), 0 von 89 CD-D6a-Zeilen bestehen in
irgendeiner Variante ihr Titel-Gate — Paar-Signaturen mit geändertem Titel bleiben held
(nachgewiesene Fail-closed-Wirkung); ein 66-Paar-Paket fördert exakt dasselbe wie eine globale
23-Bestätigung (+84), bei engerem Scope. pending 953→869, excluded 3651 und already_in_target
1067 unverändert, CD-D13-Audit in jeder Variante 0 Verletzungen, rejected 0. Keine Freigabe,
keine Signatur, keine Datei- oder Pin-Änderung, kein Commit.

## ICD-10-GM-Version-23-Freigabedossier: alle 66 Code-Version-Paare einzeln geprüft (Stand 29.12.2026, dreiundfünfzigster Schritt)

Rein lesende Einzelfallprüfung der 66 Kategorie-A-Paare (97 Kohortenzeilen) als prüffertige
Entscheidungsgrundlage; Dossier `docs/icd10gm_version23_approval_review.md`. Je Paar gemessen:
Rohtitel beider Kataloge (`diagnosen.diagbez`, je eindeutig) mit frischer Titelzustands-Messung
durch die Produktionsfunktion — **66/66 `unchanged`** gegen Referenz 43; Schlüsselattribute
(`diagkurz`/`codesgbv`/`artamtl`/`artsgbv`) 23↔43 ohne jeden Drift, alle Primär-P (keine
Dolch-/Stern-Codes); Quell-Concepts 66/66 gültig in `ICD10GM 2026`; je genau **eine** gültige
`Maps to`-Kante auf je ein gültiges Standard-Condition-Concept (analog §17.7); Fan-in der Ziele,
Populations-Exposure je Paar (Paket: 80.165 Programmzeilen ≈ 15,4 % aller v23-Zeilen) und
Elternstatus. Risikoklassen R0–R4: 37 Paare ohne Auffälligkeit, I10-Trias kollabiert auf 320128,
9 Ziele mit Fan-in ≥ 4, 12 Paare mit Exposure ≥ 2.000 (max. I10.00: 8.785), 11 Paare mit
offenen Eltern (Wirksamkeit, kein Freigerisiko). Die vier §17.6-Paare sind disjunkt (0
Pending-Zeilen) und unberührt; Version 23 bleibt in `version_compatibility` pending, Pins,
Gates und Signaturen unverändert. Empfehlung (als Empfehlung, nicht als Entscheidung):
Option B — 66 Einzelbestätigungen im §17.6-Format, gemessener Nutzen +84 `load_ready`
identisch zur globalen v23-Bestätigung bei engstem Scope. Reviewer-, Datums- und
Entscheidungsfelder sind als offene Templates vorbereitet; kein Eintrag wurde gesetzt,
keine Datenbank-Schreiboperation, kein Commit.

**Inhaberentscheidung 29.12.2026 (protokolliert, vom Agenten nicht signiert):** **Option B
gewählt** — die 66 (nach Ausstieg der Trias: 63) Paarbestätigungen werden vom
Genehmigungsinhaber **persönlich und selbst** in `mappings/condition_occurrence_mapping.json`
gezeichnet; der Agent hat keine Entwürfe in die Mapping-Datei geschrieben und schreibt die
Signaturfelder nie. **Die I10-Trias (I10.00, I10.01, I10.90 → 320128) ist zurückgestellt**,
bis eine ausdrückliche Zusatzfeststellung zur Kollaps-Akzeptanz vorliegt; eine
Formulierungsvorlage dafür wird bewusst nicht vorbereitet. Maßgeblicher Umfang damit:
63 Paare / 89 Kohortenzeilen / +76 `load_ready` (13 Eltern-pending unverändert) /
61.878 Populationszeilen (Addendum §11 des Dossiers). Guard-Tests auf die neue signierte
Realität werden erst nach dem Eintrag des Inhabers geschrieben.

## Kontrollierte Qualitätsverbesserungsrunde: 10518-Provenanz, 63-Paare-Status, Kategorie-C/D (Stand 29.12.2026, vierundfünfzigster Schritt)

Rein lesende Bündelrunde über sechs Prüfpunkte; priorisierter Bericht
`docs/quality_round_next_decisions.md`. Keine Schreiboperation, keine neue Freigabe, kein
Signaturfeld gesetzt, kein Commit.

* **VISIT_DETAIL 10518 — Provenanz geklärt (Ursache dokumentiert):** Zielbestand heute
  gemessen **13** visit_detail / 3 visit_occurrence / 5 condition_occurrence / person
  1.641.267 — unverändert gegen 28.12. Alle 13 Detailzeilen gehören zu drei abgeschlossenen
  Fällen (`falltyp=2`, lid 11) des Patienten 478695, ausnahmslos `movementtype=157114` UND
  `staytypeid=11`, Datums-/Zeitwerte sekundengenau gegen `beginn`/`ende`. 10518 (= erster
  Aufenthalt von Bestandbesuch 6350, `care_site_id` 17062, CS-D9-konform) ist eine
  **Bestandszeile, die dem Schreibpfad vorausgeht**: Hard-Grenzen 18.12. Bestand 0 →
  21.12. Bestand 1; der Fünf-Tabellen-Schreibpfad wurde erst 28.12. gebaut und ist seither
  genau einmal gegen `dev_omop` gelaufen (erster autorisierter Import, committed 18 Zeilen:
  visit_detail **12**, visit_occurrence 2, condition 4 — in `docs/README_technical.md`
  festgehalten); dieser erkannte 10518 als `already_in_target` und schrieb nie ein Update
  (12 ≠ 13). Die 21.12.-Schließung hielt fest „not created in this session". Akteur aus dem
  Repo nicht ableitbar (Zieltabelle ohne Audit-Spalten) — Betreiberfrage D7; die Zeile ist
  fachlich/formal korrekt (Validator 13/13, deviating=0) und braucht keine, aber auch keine
  erlaubte Korrektur. AGENTS.md auf diesen Stand gesetzt (10518 geklärt; Detail-Loader am
  28.12. einmal gelaufen — die drei „never executed against dev_omop"-Formulierungen waren
  faktisch veraltet).
* **63-Paare-Status und fehlende Signaturen (gemessen aus der Mapping-Datei, unverändert):**
  `historical_code_confirmations` enthält **nur CD-23-A1…A4 (approved)**; die 63 Paket-Paare
  sind nicht als Entwurf eingetragen, **0 von 63** Signaturfelder gesetzt. `confirmed_catalog
  _version_ids` [21,22,24–43], **23 bleibt pending**; Titel-Gate `mandatory: true`
  Referenz 43 — **Punkt 11 erfüllt: Gate nicht angetastet**. I10-Trias weiter zurückgestellt.
  Vollständige Liste offener Entscheidungen im Bericht §2/§8 (D1 63× Paarzeichnung,
  D2 lid-13, D3 584 offene Fälle, D4 Kategorie-C-Zielwahl, D5 ids 10/20 schließen,
  D6 CD-D12-Aktivierung, D7 Betreiberfragen, D8 Commits).
* **lid-13:** Entscheidungslage zusammengefasst (Bericht §3) — Dossier unsigned, 62.693
  lid-13-Fälle ohne Standard-Visit-Konzept; es fehlt allein die namentliche Registry-Entscheidung.
* **Kategorie-C-Review vorbereitet (Bericht §4):** 30 Codes / 54 Code-Version-Paare / 67
  Zeilen; jeder Quell-Concept hat **2–3 gültige Standard-Ziele** (110 Kandidatenkanten, im
  installierten `ICD10GM 2026` nachgemessen), 25 Zeilen mit offenen Eltern (sofort förderbar
  nur 42). 7 Paare (E10.11/E10.30/E11.20/E11.50/E11.61/J69.0/L03.10 je v23) gehören wegen
  Ambiguität **nicht** zum 63er-Paket. Engine kann bei ≥2 Zielen nie freigeben — nötig ist
  die Reviewer-Zielwahl je Code.
* **Kategorie-D dokumentiert (Bericht §5):** 6 Zeilen — 4× `maps_to_relationship_missing`
  (C77.1/C78.0/C78.1/C78.7; Vokabel-Seite, nur Beobachtung) + 2 Dagger-Literale
  (G82.0-/H36.0*, `code_absent_from_vocabulary`, beide Eltern offen). Alle sechs bleiben
  korrekt `pending_review`; kein Konzept erfunden.
* **Regression:** `python -m pytest tests` **820 passed / 15 skipped** (Baseline gehalten);
  Sonden/Artefakte `q2_probe.py`/`q2_catc.py`/`quality_round2.json`/`category_c.json` in Temp.
  Git-Status: neun uncommitteden Artefakte (Liste Bericht §10) — kein Commit/Push ausgeführt.

## Docker-Integrationstest 100 Patienten mit abgeschlossenen Fällen des Behandlungsjahrs 2020 (Stand 29.12.2026, fünfundfünfzigster Schritt)

* **Auftrag und Gate:** unveränderter Fünf-Tabellen-Kettenlauf gegen einen deterministischen
  2020-Ausschnitt; Owner-Freigabe **vor** der Datenkopie mit gemessenen Fakten erteilt;
  Datenlake und echtes `dev_omop` durchgehend read-only; keine Mapping-/Registry-/Freige-Änderung,
  keine Commits aus dem Test. Dossier: `docs/docker_100_patients_2020_report.md`.
* **Isolation:** eigener Container `omop-etl-2020-test-pg` (postgres:17.4-alpine,
  Loopback `127.0.0.1:55434`, DB `omop_etl_2020`, kein Volume = Aufbewahrung mit
  Containerlebensdauer); Vorab-Leerheit, Verbindungsnachweis über den produktiven Settings-Pfad
  und Unverändertheit des 50er-Containers (50/191/798/1067) gemessen.
* **Kohorte:** Patienten mit ≥ 1 abgeschlossenen Fall (`falltyp = 2`) mit Entlassung 2020,
  gültige ID, `natperson` vorhanden, `ORDER BY person_id LIMIT 100` (reproduzierbar).
  Population: 76.935 Fälle / 52.483 Patienten; Footprint der 100: 2.124 Fälle (779 abgeschlossen,
  159 mit 2020-Entlassung — 158 lid 11, 1 lid 13), 7.976 Aufenthalte, 16.492 aktive
  Klassifizierungszeilen; 2020-Zeilen ausschließlich Versionen 37/36, beide bestätigt, 0 mit
  ausstehender Versionsbestätigung.
* **Ablauf und Ergebnisse:** Vokabular/Kataloge/`care_site`-Identitätskarte kopiert
  (concept 27.338, edges 38.148, care_site 9.840), Kohortendaten kopiert (fußpunktgleich);
  Build-Befund: `orbis.patient` fehlte wie vor Schritt-49-Nachzug — in der Testinfrastruktur
  behoben, Repo unverändert. ETL: **100× committed / 0 refused / 0 rolled_back**, Zielstände
  exakt Log-Summen (PERSON 100, VISIT_OCCURRENCE 747, VISIT_DETAIL 2.902, CONDITION_OCCURRENCE
  4.092), Concepts exklusiv 9201/32817 bzw. 32020, 0 Concept-0-Zeilen, 0 Dangling-FKs,
  CS-D9-Füllung 747/747 + 2.902/2.902; Validator **100× Exit 0**; Idempotenz 100× `noop`;
  Rollback-Nachweis (erzwungener Trigger → `rolled_back`, 0 Zeilen, Erholung 1/9/36/42).
* **Jahreskennzahlen (2020-Fall-Scope):** Besuche 158/158 klassifizierbarer Fälle (= 99,4 %
  aller 159), Details 615 unter 2020-Eltern, Conditions 930 von 1.355 lid-11-gebundenen
  Case-Diagnose-Zeilen (68,6 %); Datums-Sanity-Ziele 0/0/0.
* **Mapping-Qualität (produktiver Analysemotor auf dem Testknoten, ganze Patienten):**
  `already_in_target 4.092`, `load_ready 0`, `pending 2.458` (CD-D8 1.644 — davon 103
  abgeschlossen-unklassifiziert (lid 13) —, CD-D5 499, CD-D6a 315), `excluded 11.510`
  (Grandfathering 9.611, Supersession 2.905, CD-D4 1.629 …), Simulation `promoted 0`,
  `recompute_mismatches 0`, CD-D13-Audit 0 Verletzungen; 82 Zeilen mit ausstehender
  Versionsbestätigung liegen vollständig außerhalb des 2020-Jahresumfangs.
* **Vergleich 50er-Kohorte:** Ladefallzahlen je Patient (3,8→7,5 Besuche) sind
  Kohortenzusammensetzung (kleinste IDs = Langzeitakten), kein Jahreseffekt; die
  Version-23-Lücke (D1) trifft diese 2020-Kohorte praktisch nicht (0 v23-Zeilen), das
  lid-13-Thema (D2) erscheint auch 2020 (1 Fall) — konsistent zum Prüfdossier.
  Regression: keine Repo-Code-Änderung, Testsuite nicht betroffen.

## Condition-Coverage 2020: Ursachenanalyse der 425 nicht geladenen Case-Diagnosen (Stand 29.12.2026, sechsundfünfzigster Schritt)

* **Auftrag und Grundlage:** read-only-Ursachenanalyse des 2020-Rests aus
  `docs/docker_100_patients_2020_report.md` §6; Nenner 1.355 lid-11-gebundene
  Case-Diagnosen, geladen 930 (68,6 %), SQL-Zählung und produktiver Analyse-Motor
  stimmen exakt überein. Motor: ausschließlich Produktionsfunktionen
  (`_patient_pass`, `run_condition_dedup_and_validate`, `pending_cause_key`,
  `ApprovedConditionRules.from_config` mit In-Memory-Variante); keine
  Registry-/Mapping-/Freige-Änderung, keine Commits aus der Analyse.
  Dossier: `docs/condition_coverage_2020_analysis.md`.
* **Umgebung:** der Owner hatte den 2020-Container gelöscht; identischer Neubau
  (gleicher Name/Port/Kohorte) mit zählergleich verifizierter Kopie und Neu-Ladung
  (100× committed, 100/747/2.902/4.092) vor der Analyse.
* **Ergebnis (Schlüsselgranularität, eine Zeile = eine Case-Diagnose):** die 425
  teilen sich exakt in pending 102 (CD-D5 54, CD-D6a 48) und excluded 323
  (CD-D4 318, CD-D3 5); CD-D8, CD-D13-Verlust, rejected und Versions-Gate sind im
  Jahresumfang jeweils 0. Mapping-Abdeckung 935 (69,0 %) gegen Lade-Abdeckung 930 —
  die Differenz ist exakt die CD-D3-Gruppe.
* **Profile:** CD-D4 ist zu 94,7 % Z-Block-Vocabulary (invalid/out-of-domain-Ziele,
  Z11 allein 91 Schlüssel; vollständige Paarliste im Dossier); CD-D5/CD-D6a betreffen
  44 Paare ausschließlich Version 37 mit Clustern C77/C78/C79 (34), J44/J45 (13),
  J96 (11), E10/E11 (7), T81/T82 (5), M51.1 (4).
* **Simulation (Versionsblock global bestätigt, Paarblock leer):** +0 im
  Jahresumfang und +0 über ganze Patienten — die Versionssperre ist für diese
  Kohorte wirkungslos; alles ohne neue inhaltliche Entscheidung Ladbare ist bereits
  geladen (`load_ready 0` baseline).
* **Vergleich 50er-Kohorte:** die Dort adressierten Hebel (Eltern-Promotion,
  v23-Paket) wirken im 2020-Jahresumfang nicht; 98,8 % des Rests hängen an
  CD-D4/CD-D5/CD-D6a. Optionen priorisiert im Dossier §7 — ohne Votum, ohne
  Freigabe. Regression: keine Repo-Code-Änderung, Testsuite nicht betroffen.

## Z-Code Domain-Routing-Analyse der 318 CD-D4-Ausschlüsse (Stand 30.12.2026, siebenundfünfzigster Schritt)

* **Auftrag und Grundlage:** read-only-Untersuchung aller 78 CD-D4-Paare aus
  `docs/condition_coverage_2020_analysis.md` §4 (318 Case-Diagnosen, 301 Z-Zeilen)
  mit der produktiven Vocabulary-Engine gegen das installierte `dev_omop`-Vokabular
  (ICD10GM 2026, `as_of` 30.12.2026); keine Mapping-/Registry-/Freige-Änderung,
  kein Loader, keine Commits aus der Analyse. Dossier:
  `docs/z_code_domain_routing_review.md`.
* **Kernbefund:** CD-D4 ist hier fast vollständig ein Domain-Routing-Problem —
  76/78 Paare haben ein gültiges, standardisiertes `Maps to`-Ziel, das nur außerhalb
  der Condition-Domäne liegt; 0 fehlende und 0 abgelaufene `Maps to`-Beziehungen;
  echte Vokabularücke nur bei E66.22/E66.82 (deprecated Sources, 3 Schlüssel).
  99,1 % (315/318) wären in anderer Zieltabelle routingfähig — keine CONDITION-Zeile
  wird befördert, CD-D4 bleibt unverändert.
* **Domain-Verteilung (Paare/Schlüssel/Codes):** Observation 54/172/53
  (24 Ziele), Measurement 3/94/3 (Z11 allein 91 Schlüssel → `4085922 Infection
  screening`), Procedure 17/45/17 (14 Ziele), domänenmehrdeutig Z03.1 2/4,
  kein Ziel 2/3. 307 Schlüssel laufen auf genau ein Ziel; größter Fan-in:
  `1340204 History of event` mit 28 Paaren/100 Schlüsseln (Flattening-Risiko).
* **Bewertung und Empfehlung (ohne Votum-Wirkung):** potenziell zusätzlich
  abbildbar sind Observations 172 + Measurement 94 + Procedure 45 Schlüssel;
  empfohlene Prüf-Reihenfolge MEASUREMENT → OBSERVATION → PROCEDURE; jede
  Zieltabelle braucht eigene Scope-Entscheidung, eigenes Regeldossier und
  namentliche Zielannahmen — CD-Freigaben gelten nicht domainübergreifend.
  Kein Loader implementiert (Owner-Anweisung: nur Analyse).
* **Sicherheit:** ausschließlich Lesezugriffe auf `concept`/`concept_relationship`
  über die Read-only-Verbindung; keine Patiententabelle berührt; Ausgabe nur
  Aggregat + Vokabular-Metadaten. Regression: keine Repo-Code-Änderung.

## Domain-Routing-Entscheidung Option A dokumentiert (Stand 30.12.2026, achtundfünfzigster Schritt)

* **Entscheidung des Inhabers (30.12.2026, im Auftrag mitgeteilt, in
  `docs/z_code_domain_routing_review.md` §8 dokumentiert):** **Option A** —
  Z-Codes mit Standard-Zielen außerhalb der Condition-Domäne werden vorerst
  **nicht** in zusätzliche OMOP-Tabellen geladen.
* **Festgehaltene Messwerte (2020-Umfang, Schlüsselgranularität):** 318
  CD-D4-ausgeschlossene Case-Diagnosen; davon 315 mit gültigem Standard-Ziel
  außerhalb Condition (Observation 172, Measurement 94, Procedure 45,
  domänenmehrdeutig 4) und 3 ohne gültiges Standard-Ziel (E66.22/E66.82,
  deprecated Sources).
* **Konsequenzen:** CONDITION_OCCURRENCE-Pipeline unverändert; CD-D4
  vollständig beibehalten; **keine** Loader für OBSERVATION, MEASUREMENT oder
  PROCEDURE_OCCURRENCE (und kein Loader aus CONDITION-Freigaben ableitbar); die
  318 Datensätze bleiben regelkonform `excluded`
  (`excluded_cd_d4_no_valid_condition_concept`). Die Analyse in
  `docs/z_code_domain_routing_review.md` §7 (Loader-Empfehlung) ist als
  unbeamtet archiviert gekennzeichnet.
* **Zukünftige Erweiterung:** eine Öffnung der zusätzlichen Domains wäre eine
  neue Scope-Entscheidung je Zieltabelle mit eigenem, namentlich zu
  signierendem Regeldossier; die Dossier-Zahlen bleiben die Messgrundlage.
* **Sicherheit:** keine Registry-/Mapping-/Freige-Änderung, keine
  Datenbank-Schreiboperation, keine Commits; Repo-Effekt dieses Schritts sind
  ausschließlich Dokumentation (`z_code_domain_routing_review.md` §8 +
  Verweise). Vollständige Regression nach den Doc-Änderungen: **820 passed,
  15 skipped** (29.12.-Baseline bestätigt; Suite ist datbankfrei und von der
  Entscheidung unberührt).

## OHDSI Data Quality Dashboard über der isolierten 100-Patienten-Test-CDM ausgeführt (Stand 30.12.2026, neunundfünfzigster Schritt)

* **Was:** Erstmaliger offizieller DQD-Durchlauf (DataQualityDashboard 2.9.1,
  CDM-5.4-Katalog, R 4.6.1 + Corretto 21 + DatabaseConnector 8.0.0, jeweils
  portable im Benutzerprofil, keine Systeminstallation) über die isolierte
  Container-CDM `omop_etl_2020` aus dem 100-Patienten-Test.
  Ergebnisbericht: `docs/omop_dqd_100_patients_report.md`.
* **Vorbereitung (abgestimmte Planungsschritte, nur im Container):**
  `dev_omop.cdm_source` angelegt und mit einer nicht-PHI-Metadatenzeile gefüllt
  (DQD-Voraussetzung; `cdm_version_concept_id` 0, da das Subset den
  CDM-5.4-Concept nicht enthält; `vocabulary_version` der Subset-Zeile `None`:
  `v5.0 29-AUG-26`) und Ergebnis-Schema `dqd_results` für den DQD.
  DQD selbst las `dev_omop` nur und schrieb nur nach `dqd_results`
  (`dqdashboard_results`, 2.384 Zeilen). Verbindungswache: DB-Name +
  Container-Adresse; der Datalake wurde für diesen Schritt nie verbunden.
* **Messwerte (2.384 Checks, 161 s):** 409 ausgeführte Checks bestanden,
  26 fehlgeschlagen, 588 nicht anwendbar, 1.361 Fehler durch fehlende
  Tabellen/Abhängigkeiten; DQD-Overview 98,91 % „not failed“. 23 der 26
  Fehlschläge sind `cdmTable`-Checks der 23 nicht installierten Tabellen —
  die Hauptgrenze der Runde sind die 26 fehlenden Tabellen (81,8 % der Checks
  nicht ausführbar). **Alle 813 Plausibilitäts-Checks ohne Fehlschlag**;
  PERSON, VISIT_DETAIL, CARE_SITE, LOCATION, PROVIDER fehlerfrei.
* **Die drei realen Befunde (reine Messprotokolle, ohne Befundaufwertung):**
  (1) `isStandardValidConcept` auf `condition_type_concept_id` 4.092/4.092:
  Concept **32020** trägt im installierten Subset `standard_concept = NULL`
  (Vokabular-Installationsartefakt; Zuordnung selbst korrekt, alle
  Condition-Ziele sind Standard `S`), (2)/(3)
  `standardConceptRecordCompleteness` `admitted_from`/`discharged_to` je
  747/747: vertragsgemäßes 0 statt NULL in nicht obligatorischen Feldern ohne
  Quellwert — Design-/Politikdifferenz zum DQD-Maßstab, keine
  Datenunvollständigkeit aus Quellicht.
* **Einordnung:** DQD und der projekt-eigenen Post-Load-Validator sind
  komplementär und widerspruchsfrei; keiner der Befunde ändert eine Regel,
  ein Mapping oder eine Freigabe. Für §5.1 wäre eine
  Vokabular-Auffrischungsprüfung eine Betreiber-/Inhaber-Entscheidung
  (Pins Approvals an installierte Vokabular-Strings, daher bewusst nicht
  empfohlen).
* **Sicherheit:** keine Schreiboperation auf ORBIS oder dem realen
  `dev_omop`, keine Registry-/Mapping-/Freige-Änderung, keine Signaturen,
  keine Commits; Repo-Effekt sind ausschließlich Dokumentation.

## Table-Level Data Quality Audit über den fünf Domänentabellen der Testkohorte (Stand 30.12.2026, sechzigster Schritt)

* **Was:** Table-Level-Audit (DQD-Auswertung + read-only SQL-Profiling aller
  75 Zielspalten + Beziehungsprüfung + Source-to-Target-Coverage) über PERSON,
  VISIT_OCCURRENCE, VISIT_DETAIL, CONDITION_OCCURRENCE und CARE_SITE der
  isolierten 100-Patienten-Container-CDM. Bericht:
  `docs/omop_table_level_quality_audit.md`. Voraussetzungen (Container,
  DB-Identität, DQD-Artefakte von Schritt 59) vorab geprüft und vorhanden —
  keine Neuerstellung; jede Transaktion explizit `READ ONLY`; Datalake nie
  verbunden.
* **Ergebniskern — 0 echte ETL-Fehler:** 0 Pflichtfeld-verletzungen (Pflicht-
  menge aus dem offiziellen DQD-5.4-Feldkatalog), 0 Orphans über alle fünf
  geprüften Eltern-Kind-Beziehungen (durch 39 installierte FK-Constraints
  doppelt belegt), 0 ungültige Concept-Referenzen an 838 Condition-Zielen und
  den Visit/Detail-/Gender-Concepts, 0 DQD-Plausibilitätsfehler. Die DQD-
  Fehlschläge je Tabelle: PERSON 0/85, VISIT_OCCURRENCE 2/103 (0-vs-NULL-
  Politikfelder), VISIT_DETAIL 0/112, CONDITION_OCCURRENCE 1/303 (32020-
  Subset-Artefakt), CARE_SITE 0/22; alle aufgelöst und ohne Widerspruch zum
  projekt-eigenen Validator.
* **Coverage im freigegebenen Scope jeweils 100 %:** PERSON 100/100
  Quellpersonen; lid-11-Abschlussfälle 747/747 geladen (0 Besuche ohne
  Quell-auflösung, 0 lid-Abweichungen); decision-A-Detailkandidaten mit
  vollständigen Zeiten 2.902/2.902 — 8 Kandidaten ohne `beginn`/`ende` bleiben
  dokumentiert Pending; CONDITION 4.092 von 5.883 Case-Diagnosen (Differenz =
  dokumentierte CD-Halte/Ausschlüsse; 2020-Schnitt je Grund auditiert,
  Ganz-Kohorten-Aufschlüsselung bewusst nicht erneut gemessen); CARE_SITE 9.840
  ↔ orgaebene 9.849 = dokumentierte Snapshot-Drift von 9 Zeilen (Lader
  verboten; Reconciliation-Runner ist der einzige Beurteilungspfad).
  Unclassifizierte lid 10 (61)/12 (66)/13 (32) bleiben Scope-pending, kein
  Befund.
* **Sicherheit:** keine Daten-/DDL-/Mapping-/Registry-/Freige-Änderung, keine
  neuen Tabellen, keine Signaturen, keine Commits; Bericht enthält nur
  Aggregate und Concept-Metadaten, keine Patienten-Kennungen oder
  Zeilenstichproben. Repo-Effekt: ausschließlich Dokumentation.

## Vollständige Ursachenanalyse der 1.791 nicht geladenen lid-11-Falldiagnosen der Testkohorte (Stand 30.12.2026, einundsechzigster Schritt)

* **Anlass und Auftrag:** Der Table-Level-Audit (sechzigster Schritt) wies für
  CONDITION_OCCURRENCE 4.092 geladene von 5.883 lid-11-Falldiagnosen der
  100-Patienten-Kohorte aus; die 1.791 Differenz war nur im 2020-Jahresschnitt
  (425) nach Gründen aufgeschlüsselt. Diese Lücke schließt die vorliegende
  Vollständig-Zählung über alle Behandlungsjahre in
  `docs/condition_coverage_full_cohort_analysis.md` — rein lesende Messung mit
  der unveränderten Produktions-Pipeline (Transform → CD-D13 → Validator) gegen
  die isolierte Container-Kopie; jede Transaktion `READ ONLY`, DB-Identität
  vorab geprüft, der Datalake wurde nie verbunden; keine zweite Mapping-Engine.
* **Kontrollzahlen:** 5.883 / 4.092 / 1.791 exakt reproduziert. Die
  Rekonstitution der Kandidatenpopulation (6.323 Entscheidungsschlüssel minus
  440 quellenunabhängig nachgemessene, vollständig stornierte Falldiagnosen
  ohne aktive Klassifikationszeile — konstruktionsbedingt entscheidungslos nach
  CD-D13-Design und nicht Teil des Bruttos) ist im Bericht dokumentiert;
  keine Zählregel wurde stillschweigend geändert.
* **Ursachenverteilung (Primärursache, disjunkt):** CD-D4 (kein gültiges
  Standard-Condition-Ziel) 1.236 Schlüssel auf 538 Paaren; Titel-Gate CD-D6a
  246 auf 164 Paaren; CD-D5 (echtes Mapping-Loch/Mehrdeutigkeit) 232 auf 135
  Paaren; Vocabulary-Versionssperre CD-D2 50 Schlüssel — ausschließlich
  Version 23 (die vier §17.6-Paare und das Owner-Package sind in dieser
  Kohorte nicht vertreten; 7 der 43 Codes tauchen im unsignierten
  66-Paare-Dossier auf, darunter die zurückgestellte I10-Trias); CD-D3
  (Startdatum nicht ladbar) 27. CD-D8, CD-D13-Konflikte und technische Fehler:
  0 (Dedup-Audit 0 Verletzungen, 0 Stufenfehler, Partitionsquersumme exakt).
* **Z-Code- und Kapitelbild:** Z-Kapitel = 1.150 der 1.791 (64,2 %), davon 1.128
  in CD-D4; die CD-D5-Löcher liegen dagegen in E (80) und C (67,
  C77/C78/C79-Sekundärdiagnosen) und M (23); 108 CD-D4-Schlüssel sind keine
  Z-Codes (R/I/E-dominiert). Größte Paare: Z11 (188 Schlüssel über Versionen),
  Z92.2, Z74.x.
* **OMOP-Domains der CD-D4-Ausschlüsse (installiertes Vokabular, read-only):**
  1.179 der 1.236 hätten gültige Standard-Ziele — außerhalb Condition:
  Observation 774, Measurement 200, Procedure 198, domänenmehrdeutig 7; echte
  Vokabular-Lücken (deprecated Source ohne `Maps to`) 57 Schlüssel. Größter
  gemessener Fan-in: `1340204 History of event` sammelt 479 Schlüssel,
  `4085922 Infection screening` 188 — Option A (nicht laden) bleibt bindend,
  ein späterer Observation-Loader müsste diese Struktur zuerst fachlich lösen.
* **Versionsbild (Volltabelle im Bericht):** Versionen 10 und 20 kommen in der
  Kohorte nicht vor (0 Schlüssel); alle gesperrten Schlüssel entfallen auf v23
  (55 Schlüssel: 50 Sperre + 5 CD-D4). Verbesserungspotenzial: Gruppe A
  (regelkonform ausgeschlossen, bleibt) 1.263 + 440 Storno-Schlüssel; Gruppe B
  (nur nach Fachentscheidung) 528 = 50 v23 (Owner-Package, D1) + 246
  Titel-Gate (nur Einzelpaar-Freigaben, 0 automatische Freigaben gemessen) +
  232 CD-D5 (Zielentscheidung je Paar nötig); Gruppe C (technische Probleme):
  keiner. Obergrenze des Freigabe-Potenzials 528 = 29,5 % der 1.791.
* **Konsistenz:** 2020-Jahresscheibe rekonstituiert 1.355 Brutto / 930 geladen
  / 425 nicht geladen (318 CD-D4 + 54 CD-D5 + 48 CD-D6a + 5 CD-D3) —
  zahlenidentisch mit `docs/condition_coverage_2020_analysis.md`; keine
  Doppelzählung, keine geladene Diagnose als fehlend klassifiziert, 0
  „ungeklärt".
* **Sicherheit:** keine Daten-/DDL-/Mapping-/Registry-/Freige-Änderung, keine
  neuen Tabellen, keine Signaturen, keine Commits; Bericht enthält nur
  Aggregate und Concept-Metadaten, keine Patienten-Kennungen. Repo-Effekt:
  ausschließlich Dokumentation.

## Technischer Jahresabschlussbericht 2026 mit Diagrammen und DQ-Auswertung (Stand 30.12.2026, zweiundsechzigster Schritt)

* **Auftrag:** reine Dokumentations- und Analyseaufgabe — konsolidierender
  Abschlussbericht für Vorgesetzte/wissenschaftliche Betreuung; keine ETL-,
  Mapping-, Registry-, Vokabel-, Freige- oder Datenbank-Änderung, keine neuen
  Loader, keine Commits; Datenzugriff nur gegen die isolierte Container-Kopie,
  Identitätswache + jede Transaktion `READ ONLY` (tatsächlich wurde für diesen
  Schritt **keine** neue Messung benötigt — alle Zahlen stammen aus den
  vorhandenen, validierten Dossiers).
* **Ergebnis:** `docs/omop_etl_final_report_2026.md` (18 Abschnitte:
  Ziele, Architektur, Mapping-Disziplin, 100-Patienten-Integration, DQD,
  Table-Level-Audit, Coverage, Testebenen, Einschränkungen, Prioritäten
  A/B/C, Quellenverzeichnis) und einseitige `docs/omop_etl_2026_management_summary.md`
  mit den Top-10-Ergebnissen.
* **Diagramme:** 15 Motive (Architektur, Zieltabellen, Datenfluss, Coverage,
  DQD-Donut/-Tabellen/-Fehlschlagaufteilung, Feldvollständigkeit,
  referenzielle Integrität, Condition-Geladen/Nicht-Geladen, Ursachen,
  ICD-Kapitel, CD-D4-Domänen, Coverage Ist vs. rechnerische Obergrenze) als
  SVG+PNG unter `docs/figures/`; einheitliches Design, deutsche Beschriftung,
  Prozentwerte mit korrektem Nenner, Quellenangabe je Bild; alle Bilder
  visuell geprüft; auf Inhaber-Bitte anschließend Architektur- und
   Datenflussbild entschärft (je Box maximal eine Kurzinfo, Regel-Details
   stehen nur noch im Berichtstext — Zahlen unverändert); auf erneuten
   Inhaber-Hinweis listet die CONDITION-Quellbox in `fig02_datenfluss` jetzt
   die drei Quellentabellen einzeln (`orbis.diagnosen`,
   `orbis.fall_diagnosen`, `orbis.fall_diag_arten`); matplotlib 3.11.2
  wurde ausschließlich im `.venv`
  installiert (keine Repo-Dependency-Änderung, keine requirements-Änderung).
* **Zahldisziplin (QA-Punkte):** 5.883/4.092/1.791 · 100/747/2.902/4.092 ·
  9.840 CARE_SITE als Identitätskarte · DQD 2.384/409/26/588/1.361 mit dem
  ausdrücklichen Hinweis, dass 409/2.384 und 409/435 keine Qualitätsquoten
  sind und der DQD keine Zertifizierung ist · 78,5 % als NICHT erreichte
  rechnerische Obergrenze (528 nötige Fachfreigaben) · „100 % Gesamtqualität"
  wird nirgends behauptet; Nullen sind als Politik-/Scope-/Dependency-Klassen
  kategorisiert.
* **Sicherheit:** keine PHI in Bericht oder Diagrammen (nur Aggregate und
  Concept-Metadaten); Container bleibt stehen; Repo-Effekt: ausschließlich
  Dokumentation + diese Fortschrittsnotiz.

## Tests und Verifikationsstand

Der zuletzt berichtete vollständige Unit-Test-Baseline umfasst 820 bestandene Tests am 29.12.2026 (`python -m pytest tests`, inklusive 15 übersprungener Opt-in-Integrationstests: 11 PERSON-Lader- und 4 Single-Patient-Schreibmodus-PostgreSQL-Tests; `python -m unittest discover -s tests` ebenfalls, OK). Gegenüber der am elften Schritt berichteten Zahl von 459 kommen 34 synthetische Offline-Tests der CONDITION_OCCURRENCE-Readiness, 34 Tests des ausführlichen CONDITION-Regel-Nachweises, 28 Phase-3-Tests (Adapter, Transformer, Validator, Reporting), 14 Tests des CONDITION-Ketten-Runners, 21 Tests des ICD-Versionsvergleichs, 10 Tests des BfArM-Referenzparsers, 13 Stufe-A-Titel-Gate-Tests (Gate-Pflicht im Loader und im Regelwerk, Halte-Semantik inklusive Fail-closed, eigene Pending-Gründe, Referenzversion ungegatet), 7 Datums-Wache-Tests (Horizontzustände, eigener Pending-Grund, unverändertes Concept, inaktiv ohne Wörterbuch, Wörterbuch-Parsing), 7 Adapter-Tests, 12 Write-Modus-Tests, 14 Post-Load-Validierungstests, 8 Multi-Patient-Benchmark-Tests des Single-Patient-Schreibmodus, 17 Read-only-Scope-/Reflection-Cache-Tests, 7 Phase-2B-Wiederverwendungs-Tests, 6 Phase-2C-Bündel-Extraktor-Tests und 17 Mapping-Qualitätsanalyse-Tests sowie 13 VISIT-Scope-Analyse-Tests hinzu.
 Die reale PostgreSQL-Ladung für PERSON und die reale PostgreSQL-Ladung für VISIT_OCCURRENCE wurden jeweils verifiziert. Der VISIT_DETAIL-Loader ist seither ebenfalls real verifiziert: über den ersten autorisierten Ein-Patienten-Import am 28.12.2026 lief er genau einmal gegen `dev_omop` (12 Detailzeilen, Post-Load-Validator clean; siehe vierundfünfzigster Schritt und `docs/README_technical.md`), zuvor war er ausschließlich synthetisch (SQLite) geprüft. Der CARE_SITE-Abgleich bleibt ohne eigenen Loader (CS-D7) und ist synthetisch sowie read-only gegen die echten Schemas verifiziert. Diese Einzeltests belegen keinen vollständigen Produktionslauf; eine großskalige Beladung wurde nicht getestet.

Für die Kette PERSON → VISIT_OCCURRENCE → VISIT_DETAIL gibt es zwei geprüfte Ebenen: synthetische Parent-First-Integrationstests (`tests/test_parent_first_integration.py`, echte Guard-Runner auf In-Memory-SQLite, ohne Datenbankzugriff) und einen gemeinsamen Read-only-Prüfbefehl `run_all_postgres_etl.py`, der alle drei Pipelines gegen eine gemeinsame Engine in Abhängigkeitsreihenfolge ausführt (`shared/db_engine.database_engine`). Der Prüfbefehl besitzt weder `--execute` noch eine Autorisierung noch ein Datensatzkennzeichen und kann daher nicht schreiben; die Stage-Ausgabe ist aggregiert. Verifiziert am 18.12.2026 mit `--row-limit 5`: alle drei Stufen `ok`, `writes=0`, Exit-Code 0, Zielzeilenzahlen unverändert (person 1.640.060, visit_occurrence 1, visit_detail 0, care_site 9.838). Die VISIT_DETAIL-Stufe meldet dabei `approval_pending`, was die fehlende Fachfreigabe von einem technischen Fehler trennt.

Seit 18.12.2026 gibt es zusätzlich einen kontrollierten Ketten-Prüfbefehl für **einen** Datensatz: `run_single_patient_end_to_end.py` läuft ein einziges Kandidatenpaar durch die ganze Kette (feste Stufen `candidate`, `foreign_keys`, `person`, `visit_occurrence`, `visit_detail`, `care_site`, `required_columns`, `concept_mapping`, `approval_blockers`) und wiederverwendet dabei die bestehenden Einzel trockenlauf-Pfade samt `read_only_connection`. Die Kandidaten-Eignung ist in SQL festgelegt (abgeschlossener Fall `falltyp = 2` mit `entldat` und `fallstatus = 11`, Aufenthalt im gemessenen VISIT_DETAIL-Umfang `movementtype = 157114` / `staytypeid = 11` mit `beginn` und `ende`, lebende Person, auflösbare Einheit in `dev_omop.care_site`) und `--candidate-mode` (`auto`, `reuse-existing-parent`, `chain-ready`) filtert die Ziel-Voraussetzung ebenfalls in SQL, nicht nach dem Holen. Der Befehl kann nicht schreiben: kein `--execute`, keine Autorisierung, kein Datensatzkennzeichen; eine blockierte Stufe ist kein Fehler (Exit 0, nur `failed` ergibt Exit 1). Kennungen werden nie ausgegeben, und nur `--selection-file` schreibt sie in das gitignore-te `data/output`. Verifiziert am 18.12.2026 mit `--candidate-scan-limit 5 --care-site-rule station_then_department`: `reuse-existing-parent` 9/9 Stufen `ok`, `writes=0`, Exit 0 (Person `already_in_target`, Elternbesuch `existing_id_conflicts=1`, Detail `pending_details=1 approval_pending`, Spaltenverträge 18/17/19/6 voll); `chain-ready` `failed=0 blocked=2 writes=0`, Exit 0 (Person `missing_in_target` mit 1 gültigen Zeile, danach VISIT_OCCURRENCE `blocked: parent_person_in_target=0` und VISIT_DETAIL `blocked: missing_target_reference=person,parent_visit`). Zielzeilenzahlen nach beiden Läufen unverändert (person 1.640.060, visit_occurrence 1, visit_detail 0, care_site 9.838). Die Kette ist damit bis zur Freigabe technisch durchgeprüft; eine freigegebene Beladung bleibt offen. Abgedeckt sind die Abläufe durch 25 synthetische Integrationstests in `tests/test_single_patient_end_to_end.py` (In-Memory-SQLite, erfundene Kennungen, kein Datenbankzugriff).

Die Konsolidierung der Katalogbindungen ist durch `tests/test_catalog_binding_consolidation.py` maschinell festgehalten: 12 Offline-Tests ohne Datenbank prüfen die freigegebenen Gender-Zuordnungen samt Prüfer-Metadaten, das Fehlen eines `catalog_binding`-Blocks für `natperson.sex`, die bestätigte `lid`/`lid`-Bindung von `fall_status.fallstatus`, die `dbuid`/`dbuid`-Bindung von `movementtype`, die bewusst pending-Bindung von `staytypeid` samt Klassifizierung, die frei gegebene VISIT_DETAIL-Zuordnung exakt innerhalb des unterzeichneten Umfangs, dass der Adapter nur auf die unterzeichnete Signatur aktivierbar ist, die Katalog-IDs gegen die unterstützte Menge und die Rollen-Erwartung, exakte Quellfeldnamen, dass `reviewed_by` nie über `"user-provided"` und `"Egor Porotikov"` hinausgeht, sowie `UNVERIFIED` auf der VISIT_OCCURRENCE-Seite bei gepinnter VISIT_DETAIL-Seite.

## Offene Punkte und nächste Schritte

1. Klinische Concept-Zuordnung für VISIT_DETAIL vervollständigen und fachlich freigeben (blockiert den realen VISIT_DETAIL-Load; Roadmap F1). Seit 18.12.2026 gibt es dafür eine dokumentierte, rein lesende Grundlage: `mappings/visit_detail_mapping.json` führt die Zielkandidaten ohne `target_concept_id`, meldet über `--mapping-shadow` sowie den Freigabe-Adapter, welche Bedingungen fehlen, und seit der Konsolidierung am selben Tag ist die Feld-Katalog-Bindung von `movementtype` (Katalog 12511, `dbuid`) bestätigt, während `staytypeid` auf `pending` bleibt. Freigegeben ist dadurch nichts: der Resolver endet mit `reviewed_local_mapping_not_found` und der Adapter mit `activatable=false`. *(Stand 21.12.2026, vierter Schritt: die Fachfreigabe ist erteilt — Entscheidung A, unterzeichnet am 21.12.2026 von `Egor Porotikov`. Beide Einträge stehen auf `approval_status: approved` samt `reviewed_by` / `reviewed_at` und dem gebundenen Umfang, `approved_mappings` ist 2, der Adapter meldet `activatable=true` mit leerer Blockiererliste, und `--mapping-mode approved` löst 9201 / 32817 automatisch aus der Registry auf. Der reale VISIT_DETAIL-Load ist damit nicht mehr konzeptionell blockiert; offen sind die kontrollierte Einzelbeladung, die Katalogbindung `staytypeid` und die `ende`-Sentinel-Regel, siehe Punkt 13.)*
2. Anwesenheitsintervalle von VISIT_DETAIL gegen die jeweiligen übergeordneten VISIT-Zeiträume validieren: implementiert und synthetisch getestet (Intervall außerhalb der ElternZeiten ist ungültig, unvollständige ElternDaten bleiben `pending_review`).
3. Einen transaktionalen VISIT_DETAIL-PostgreSQL-Loader implementieren: implementiert (`load/visit_detail_load.py`), verifiziert ausschließlich mit synthetischen SQLite-Tests.
4. Eine kontrollierte Einzelbeladung von VISIT_DETAIL prüfen: der read-only-Kettentest für einen Datensatz existiert seit 18.12.2026 (`run_single_patient_end_to_end.py`); die reale Beladung bleibt offen, weil das Concept-Paar nicht freigegeben ist, und die Reihenfolge Elternbesuch vor Detail ist zu beachten.
5. Referenzielle Integrität zwischen VISIT_DETAIL, VISIT_OCCURRENCE und PERSON verifizieren: Vor-Insert-Prüfung gegen die Zieltabellen ist implementiert; der Read-only-Dry-Run gegen `dev_omop` wurde ohne Fehler reflektiert, ein realer Insert steht aus.
6. Integrationstests für alle drei unabhängigen Pipelines vervollständigen: die Parent-First-Kette ist synthetisch abgedeckt (`tests/test_parent_first_integration.py`, zusätzlich 25 Ketten-Tests in `tests/test_single_patient_end_to_end.py`), der gemeinsame Read-only-Prüfbefehl `run_all_postgres_etl.py` und der Einzel-Ketten-Prüfbefehl `run_single_patient_end_to_end.py` existieren; offen bleibt ein echter, freigegebener Kettentest auf `dev_omop` (Elternbesuch vor Detail), sobald die Fachfreigaben vorliegen.
7. VISIT_OCCURRENCE-Concepts sind seit 21.12.2026 freigegeben und aus der Registry verdrahtet (`VO-APPR-2026-12-21`: 11 -> 9201, 1 -> 9202, Typ-Concept 32817); offen sind nur die noch nicht klassifizierten Statuscodes 0, 9, 10, 12, 13, 20 und 25 (6,4 % der gestochproten abgeschlossenen Fälle tragen keinen freigegebenen Code), optionale Zuordnungen und die Verwendung von `fallnr` als `visit_source_value`.
8. Vor einer produktionsweiten Beladung Umfang, Laufzeit, Wiederanlauf und Datenqualitätskontrollen gesondert testen.
9. Die Katalogbindung `fall_status.fallstatus` (Katalog 85656, `lid`) ist seit 18.12.2026 bestätigt; die klinische Freigabe von 11 zu 9201, 1 zu 9202 und des Typ-Concepts 32817 ist am 21.12.2026 durch `Egor Porotikov` erfolgt und in `docs/visit_occurrence_concept_approval_record.md` dokumentiert. Beide Mapping-Konfigurationen sind jetzt signiert und auf die gemessenen installierten Versionen `Visit 20211216` und `Type Concept 20260202` gepinnt; die Pins sind technisch und keine klinische Freigabe. Offen bleiben die fachliche Behandlung der in der Quelle nie auftretenden Katalogeinträge und der in der Quelle vorkommenden, aber nicht freigegebenen Codes 0, 9, 10, 12, 13, 20 und 25.
10. CARE_SITE: **für das geprüfte Identitätsmapping technisch abgeschlossen am 21.12.2026** — alle acht Entscheidungen CS-D1 … CS-D8 sind von `Egor Porotikov` decided und als elektronische Nachweise recorded (Dossier §8, `decision_register`, `closure.status = technically_closed_for_identity_mapping`, Dossier §10). Umsetzung: CS-D3 negative Platzhalter bleiben NULL mit eigener DQ-Ursache `negative_unit_placeholder`; CS-D4 verifizierbare historische und `(INAKTIV)`-Einheiten dürfen referenziert werden (`unit_reference_policy`, Identitätsprüfung nicht abschaltbar); CS-D5 `location_id` bleibt NULL und LOCATION ist ein eigenes Projekt (112 von 151 nutzbaren Einheiten haben mehrere aktuelle Adresszeilen, `adressartnr` ohne Labels); CS-D6 fehlende `organization_id` ist dokumentierte Abweichung ohne DDL (die Quelle könnte sie liefern: `organameid` in 9.843/9.843 Zeilen, 20 verschiedene Werte); CS-D7 bewusst kein Loader, die Reconciliation bleibt Pflichtprüfung (`closure.required_checks`); CS-D8 UPDATE NULL → 0 ist nur vorbereitet (`execution_authorised: false`, 9.838 geplante Zeilen) und wurde nicht ausgeführt. **Ausdrücklich offen bleiben:** die terminologische Klassifikation (alle 20 `orgatype`-Codes von Katalog 44133 pending, `Place of Service` nicht installiert, 100 % der Katalogeinträge ohne Labels), `place_of_service_source_value`, LOCATION und die CS-D8-Ausführung (autorisiertes Schreiben außerhalb der Pipelines). Ursprünglicher Befund vom 18.12.2026: Verknüpfungsnachweis und Zielbestand sind gemessen; `dev_omop.care_site` enthält die Orga-Struktur bereits vollständig und deckungsgleich mit `orgaebene`, ein eigener CARE_SITE-Loader ist damit kein Bauprojekt, sondern eine geprüfte No-Op. Die Position „VISIT_OCCURRENCE behält `care_site_id` null" gilt seit dem zehnten Schritt nicht mehr: CS-D9 füllt die Spalte mit der ersten gültigen Station des Falls.
11. Visit-Domain-Konzept für VISIT_DETAIL (F1): die messbare Grundlage ist seit 18.12.2026 dokumentiert, die fachliche Entscheidung ist offen. Für eine schlüsselbasierte, prüfbare Zuordnung fehlen vier Angaben von der Quellenverantwortung: (a) die Labels von Katalog 43897 (`ORGACHARACTERISTICS_<n>`, `shorttext` ist im Datalake durchgehend null) und ob ein Merkmal ICU, Normalstation oder Isolation bedeutet; (b) Bestätigung, ob `medicalcasestate` die deklarierte 85656-Schlüsselspalte ist (die 6 Werte treffen als `dbuid` auf genau diesen einen Katalog); (c) eine Entscheidung zu den 24,7 % Zeilen auf Aufnahme-/Notaufnahme-benannten Stationen, die eher eine VISIT-Frage (262/9203) als ein Detail-Konzept ist; (d) Umgang mit `(INAKTIV)`-Einheiten und mit ICU-Signalen, die nur im Department-Namen stehen. Zusätzlich ist die Modellfrage offen, weil das installierte `Visit`-Vocabulary kein Konzept für einen gewöhnlichen Stationsaufenthalt kennt: für rund 98 % der Zeilen gäbe es auch bei verifizierter Bindung kein spezifisches Konzept, sie blieben also null bzw. 0 mit Status `pending_review`. Ein Konzept aus einem Einheiten- oder Department-Namen abzuleiten, ist nach Messung ausdrücklich keine Option (die Ebenen wiedersprechen einander, alle ICU-benannten Stationen sind inaktiv).
12. Offen gebliebene Quellenbestätigungen nach der Konsolidierung vom 18.12.2026: (a) `ORBIS.natperson.sex` – die Werte 13061/13062 sind freigegeben, aber keine Quellenbestätigung, dass die Spalte an Katalog 13060 gebunden ist; deshalb bleibt dort jede Feld-Bindung unkonfiguriert; (b) `ORBIS.fall_aufenthalt.staytypeid` – technisch validiert und durch `medicalcasestate` korroboriert, Bestätigung der Quellenverantwortung steht aus, zumal Katalog 85656 bereits an `fall_status.fallstatus` gebunden ist; (c) `medicalcasestate` selbst hat weder Spaltentext noch Fremdschlüssel; (d) die vier in `movementtype` nie aufgetretenen Katalogeinträge von 12511 und die `de`-einzige Lokalisierung sind ungeklärt. An der klinischen Freigabe ändert nichts davon etwas.
13. Freigabeentscheidung VISIT_DETAIL-Concept-Paar (Dossier `VD-APPR-2026-12-18`): **entschieden am 21.12.2026** — Entscheidung A, angenommen und unterschrieben von `Egor Porotikov` (`docs/visit_detail_concept_approval_record.md` §9). Angenommen: 9201 für `visit_detail_concept_id` (unter der ausdrücklich bestätigten Einschränkung, dass das Konzept das Elternkonzept wiederholt und die Station über `CARE_SITE` läuft) und 32817 für `visit_detail_type_concept_id`; die gemessenen, zuvor gepinnten Vocabulary-Versionen `Visit 20211216` und `Type Concept 20260202` werden vertreten. Abgeschlossen ist damit auch die technische Seite: beide Registry-Einträge tragen die Freigabefelder, der Adapter ist aktivierbar, `--mapping-mode approved` löst das Paar ohne manuelle Concept-IDs auf der Kommandozeile auf. Offen bleiben nach dieser Entscheidung: (a) die kontrollierte Einzelbeladung nach dem protokollierten Verfahren in §8 des Dossiers — sie ist die einzige Stelle, die `dev_omop.visit_detail` schreibt, und wurde noch nie ausgeführt (Elternbesuch vor Detail, `--row-limit 1`, beide Autorisierungsflags); (b) die Katalogbindung `staytypeid` → 85656, die von Entscheidung A ausdrücklich nicht erfasst ist und deren Kandidat deshalb `pending` bleibt; (c) eine Regel für `ende`-Sentinel-Werte in ferner Zukunft (2 von 1.387 Stichprobenzeilen) vor jeder Bulk-Beladung — `ende` null lehnt der Loader bereits ab.
14. CD-D6 Versionsbestätigungen (CONDITION_OCCURRENCE): **ids 39–42 sind bestätigt** — Egor Porotikov, 22.12.2026, namentlich (§10.1 des Dossiers, Regeltext §16.1), umgesetzt nach §16.5 (`confirmed_catalog_version_ids [39, 40, 41, 42, 43]`, pflichtmäßiges Titel-Gate: Concept nur bei Titel unverändert gegen Katalog 43 UND eindeutigem Standard-Ziel; geänderter, entfernter oder nicht gemessener Titel bleibt `pending_review` mit Grund `code_changed_or_removed_vs_reference_cd_d6a`; Guard-Tests: Gate nie abschaltbar). Entscheidungsoffen bleiben: (a) Anlieferung der BfArM-Originaldateien (Parser vorbereitet, ungetestet gegen Originale, §16.6), (b) Titeländerungs-Stichprobe 2014–2021 vor einer etwaigen Stufe B, (c) Bestätigung je Version für ids 10, 20, 21–38. Stufen-Freigaben sind keine Ladeautorisierung — Loader und INSERT-Pfad fehlen weiter. **Update 22.12.2026 (zweiundzwanzigster–vierundzwanzigster Schritt):** Datums-Wache implementiert; Stufe B teils freigegeben — Egor Porotikov bestätigte namentlich Variante 2 (§18.6/§18.7): **ids 32–38 (2015–2021)** unter derselben Titel-Gate-Regel, `confirmed_catalog_version_ids` jetzt `[32, …, 43]`; id 31 (2014) zurückgestellt (Stichprobe §18.2a wartet auf fachliche Sichtung), ids 10, 20, 21–30 und 23/§17 weiterhin offen. **Update 22.12.2026 (fünfundzwanzigster/sechsundzwanzigster Schritt):** id 31 (2014) bestätigt — Option A, §20.4, `confirmed_catalog_version_ids` jetzt `[31, …, 43]`, Gate bindet [31–42]; Coverage-Report §21 (Programm 2004–2026: 74,73 % auto); unbestätigte Vorlagen §22 (Phase B, ids 27–30) und §23 (Phase C, ids 21–26, id 23 = §17-Sonderfall), beide tier_c mit Titeländerungsanteilen 5,6–15,4 %.
