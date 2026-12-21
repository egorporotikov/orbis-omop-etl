# Roadmap: sechs OMOP-Tabellen aus ORBIS

Stand: 18.12.2026. Maßgeblich sind Kommandoausgabe und `etl_progress.md`; diese Datei ist Planung,
kein Verifikationsnachweis.

Ziel: PERSON, VISIT_OCCURRENCE, VISIT_DETAIL, CARE_SITE, DEATH, CONDITION_OCCURRENCE. Weitere
Tabellen werden bewusst nicht versprochen (Abschnitt 7).

## 1. Ausgangslage (gemessen, read-only, aggregiert; Datenstand 18.12.2026)

Der Quell-Datalake ist eine Auswertungs-Replik (`tmp_trino_*`-Tabellen, keine Fremdschlüssel, keine
Spaltenkommentare). Deshalb kann die automatische Katalog-Bindungssuche nichts beweisen:
`discover_catalog_binding` akzeptiert nur eine strukturierte Spaltendeklaration in der Datenbank.
Bindungen müssen über eine dokumentierte fachliche Bestätigung laufen (vorgemacht bei Katalog 85656
mit `lid`).

| Objekt | Größe / Befund | Konsequenz |
|---|---|---|
| `dev_omop` | 42 CDM-Tabellen vorhanden, inkl. `visit_detail`, `care_site`, `death`, `condition_occurrence` | kein DDL nötig; Loader erstellen per Regelwerk keine Tabellen |
| Vokabulare | `ICD10GM 2026`, `OPS 2022`, `ATC 2026-02-01`, `LOINC 2.82`, `SNOMED 2026-02-01`, `Visit 20211216` | ICD-Diagnosen abbildbar; ICPM-Prozeduren **nicht** (kein ICPM-Vokabular) |
| `fall` / `fall_status` | ca. 5.27 Mio. / 5.46 Mio. Zeilen | VISIT_OCCURRENCE implementiert, Einzelload verifiziert |
| `fall_aufenthalt` | ca. 18.7 Mio. Zeilen | größte Zieltabelle; Prototyp filtert `movementtype` und `staytypeid` |
| `fall_diagnosen` | ca. 15.3 Mio. Zeilen, **kein Datumsfeld** | Datumsregel muss aus `fall` kommen und ist fachlich freizugeben |
| `diagnosen` | 416'659 Einträge, 29'209 verschiedene `diagnr`, 27 `diagtypid`-Werte | 57.5 % exakter Treffer auf `ICD10GM`-Concepts; Normalisierung und Typauflösung offen |
| `fachabteilung` / `oebene_fach` / `orga_struk` / `orgaebene` | 134 / 598 / 13'753 / 9'843, IDs int4-konform | CARE_SITE klein und machbar |
| `totenschein` | 53'829 Zeilen | DEATH klein und machbar; Spaltendetails noch zu erheben |
| `medikation` / `atccode` | 8.69 Mio. / 8'506 | DRUG_EXPOSURE möglich, aber nicht Ziel dieser sechs |
| `messungen` | ca. 152 Mio. Zeilen | MEASUREMENT zurückgestellt (LOINC-Mapping lokaler Parameter) |
| `arzt` / `mitarbeiter` | **0 Zeilen** | PROVIDER ist aus diesem Datalake nicht erzielbar |

Wichtig: der Datalake driftet (`fall_status` 5'509'080 → 5'510'370 an einem Tag). Jede Zahl in
Berichten braucht ein `data_as_of`, sonst sind Vergleiche nicht aussagekräftig.

## 2. Parallelspur: Freigaben (sofort starten, nicht nach dem Code)

Freigaben sind der kritische Pfad, nicht die Implementierung. Jede Anfrage nach demselben Muster:
messbare Evidenz, Entscheidungsfeld, keine automatische Genehmigung, keine erfundene
Freigabeperson.

| Nr. | Frage | blockiert |
|---|---|---|
| F1 | Konzepte 9201 / 9202 / 32817 und die 11-vor-1-Präzedenz freigegeben? | VISIT_OCCURRENCE-Freigabe, VISIT_DETAIL-Elternlogik |
| F2 | Welcher `diagtypid`-Wert ist Haupt-, welcher Nebendiagnose nach ICD-10-GM? | CONDITION_OCCURRENCE-Auswahl |
| F3 | Ist `fall.aufndat` / `fall.entldat` als `condition_start_date` akzeptabel? | CONDITION_OCCURRENCE-Datierung |
| F4 | Welche Orga-Tabelle ist maßgeblich für CARE_SITE, und welcher Schlüssel verknüpft mit `fall_aufenthalt.oebeneid_*`? | CARE_SITE und `visit_detail_field_of_care_id` |
| F5 | `totenschein`: Quelle, Vollständigkeit, Personenbezug, Schlüsselfeld | DEATH |
| F6 | Vokabular-Versionen pinnen (ersetzt `UNVERIFIED` in den Mapping-Dateien) | Freigabepfad aller Concept-Zuordnungen |
| F7 | Katalog 12511: ist `movementtype` gebunden, und welcher Katalog gilt für `staytypeid`? | VISIT_DETAIL-Konzept und Selektion |

## 3. Phase 1 — VISIT_DETAIL abschließen (ca. 1 Woche)

Der Prototyp existiert (Extraktion, Transformation auf 19 Spalten, Prüfungen), aber es gibt weder
Loader noch freigegebenes Konzept.

1. Bindungsnachweis für `movementtype` und `staytypeid` (read-only, aggregiert) vor jeder
   Selektionsänderung. Richtwert: ein `dbuid`-Treffer ist katalogidentifizierend, weil `dbuid`
   katalogübergreifend eindeutig ist; ein `lid`-Treffer ist es nicht (siehe 85656-Analyse).
2. `load/visit_detail_load.py` als Spiegel von `load/visit_occurrence_load.py`: Dry-run als
   Default, idempotent, vorhandene Ziel-ID ist Konflikt und nie ein Update, eine Transaktion pro
   Lauf mit Rollback, Validierung der 19-Spalten-Schnittstelle aus
   `validation/visit_detail_validation.py`.
3. Runner `run_visit_detail_postgres_etl.py` im selben Freigabestil: `--end-to-end-dry-run`, dann
   `--visit-detail-id`, `--row-limit 1`, `--execute` und `--authorize-single-visit-detail-load`.
   Der Einzeldatensatzpfad hält `row_limit=1` hart.
4. Tests nach `tests/test_visit_occurrence_postgres_loader.py`: synthetische Datensätze,
   In-Memory-SQLite, keine DB-Abhängigkeit, inkl. Eltern-/PERSON-FK-Fällen und Wiederholungslauf
   ohne Update.
5. Ergebnis: ein kontrollierter Einzel- oder Sample-Load plus Dokumentsation. Ohne F1/F7 bleibt
   `visit_detail_concept_id` bewusst `PENDING_REVIEW`; es wird kein Konzept erfunden.

### Stand 18.12.2026 (Phase 1)

Erledigt und gemessen (read-only, nur Aggregate, Datenstand 18.12.2026):

- Punktzahl 1 ist erfüllt: `movementtype` hat 19.097.135 nicht-leere Werte mit 4 verschiedenen Codes;
  Katalog 12511 deckt diese Spalte über `dbuid` zu 100 % ab und über `lid` zu 0 %. Kein einziger
  `dbuid`-Code von 12511 erscheint in einem anderen Katalog, `dbuid` ist hier also
  katalogidentifizierend. Der Prototypfilter `movementtype = 157114 AND staytypeid = 11` umfasst
  6.400.739 Zeilen, `movementtype = 157114` allein 11.712.084 Zeilen. `movementtypebegin` und
  `movementtypeend` treffen in 12511 nie auf — eigene Wertwelten, derzeit kein Binding.
- `staytypeid` hat 19.097.135 nicht-leere Werte mit 6 verschiedenen Codes. 43 Kataloge erklären die
  Werte über `lid`, kein Katalog über `dbuid`; Katalog 12511 hat dazu keine Übereinstimmung. Der
  Wert `11` ist damit nicht als Katalogeintrag gebunden (offen in F7).

Erledigt im Code (nur synthetisch verifiziert):

- `load/visit_detail_load.py` nach dem Muster von `load/visit_occurrence_load.py`: Dry-run als
  Default, 19-Spalten-Contract, 32-Bit-Normalisierung, Pflichtfelder, Vocabulary-Prüfung
  (Domain plus Standard-Flag), Ablehnung von Konzept 0, vorhandene Ziel-ID als Konflikt statt Update,
  eine Transaktion pro Lauf mit Rollback. Zusätzliche Regel: `person_id` muss in der Ziel-PERSON und
  `visit_occurrence_id` in der Ziel-VISIT_OCCURRENCE existieren — Elternbesuch zuerst laden.
- `run_visit_detail_postgres_etl.py` mit `--visit-detail-id`, `--row-limit 1`,
  `--end-to-end-dry-run`, `--execute`, `--authorize-single-visit-detail-load` und den fünf
  Freigabe-Flags für das Concept-Paar; die EinzelPfades hält `row_limit=1` hart und bricht ohne genau
  einen ladebereiten Datensatz ab.
- `tests/test_visit_detail_postgres_loader.py` (17 Tests, In-Memory-SQLite, ohne `.env` und ohne DB),
  darunter Eltern-/PERSON-FK-Fälle, Wiederholungslauf ohne Update und Rollback.
  Teststand: `python -m pytest tests` = 170 passed, 11 skipped.

Offen in Phase 1: der reale Einzel- oder Sample-Load gegen `dev_omop`. Er ist durch die fehlende
fachliche Freigabe des Concept-Paars (F1) und die offene `staytypeid`-Klärung (F7) blockiert; ohne
Freigabeflag bleibt jeder Kandidat `pending_validation` und der Runner schreibt nicht.

## 4. Phase 2 — CARE_SITE (ca. 1 Woche, bester Preis/Ertrag)

1. Verknüpfungsnachweis: aggregierte Coverage von `fall_aufenthalt.oebeneid_department` und
   `_station` gegen `fachabteilung.fachabtid` beziehungsweise `orga_struk`/`orgaebene`, bevor
   verdrahtet wird.
2. `care_site_id` deterministisch und stabil ableiten (direkter Schlüssel oder dokumentierter
   Hash). Niemals laufzeitabhängig nummerieren; die Zielzeilen werden nie geändert, also muss der
   Schlüssel über Läufe hinweg identisch bleiben.
3. Eigene Spaltenschnittstelle, eigener Loader, eigene Tests, eigener Qualitätsbericht.
4. `care_site_id` in VISIT_OCCURRENCE und `visit_detail_field_of_care_id` in VISIT_DETAIL erst
   hinter einer Konfiguration, sobald F4 beantwortet ist.

### Stand 18.12.2026 (Phase 2, Schritt 1 gemessen)

Read-only nachgewiesen (nur Aggregate, Datenstand 18.12.2026):

- Die Planungshypothese ist widerlegt: `fall_aufenthalt.oebeneid_*` verknüpft **nie** auf
  `fachabteilung.fachabtid` — 0 Treffer bei allen vier Spalten. Einziges gültiges Schlüsselziel ist
  `orgaebene.oebeneid`, und dort treffen alle vier Spalten zu 100 % ein.
- `fall_aufenthalt` (19.097.135 Zeilen): `oebeneid_department` 14.494.138 nicht-leere Werte
  (75,9 %, 354 verschieden), `oebeneid_station` 7.967.171 (41,7 %, 128 verschieden),
  `oebeneid_bed` 4.385.827 (23,0 %, 4.887 verschieden), `oebeneid_room` 4.473.445 (23,4 %,
  1.402 verschieden). Alle vier Spalten sind vom Typ INTEGER.
- `orgaebene`: 9.843 Zeilen, `oebeneid` in jeder Zeile eindeutig, 20 verschiedene `orgatype`,
  8.762 Zeilen ohne `gueltigbis` (offene Gültigkeit). `oebenename` und `oebenekurz` sind in allen
  Zeilen belegt, bei 5.777 verschiedenen Namen — Namensduplikate schließen einen Namen als Schlüssel
  aus. Bereich von `oebeneid`: -400 bis 40.932, davon 5 Zeilen negativ; alles passt in signed 32 bit.
- `oebene_fach` ist die einzige Brücke zu `fachabteilung`: 598 Zeilen, `ofa_oebeneid` eindeutig
  (0 Einheiten mit mehreren Zuordnungen), 44 verschiedene `fachabtid`. Nur 90 von 354
  Department-Werten (25,4 %) haben eine Brücke, Station/Bett/Zimmer haben keine.
  `fachabteilung.ik_nr` ist in allen 134 Zeilen leer; der institutionelle Schlüssel steht nicht zur
  Verfügung.
- `orgaebene.betriebsstellenid` hat über 9.843 Zeilen nur 2 verschiedene Werte und kann keine
  ORGANIZATION-Feinheit tragen.
- `oebeneid_department` mischt 3 verschiedene Orga-Ebenen (206 / 84 / 64 verschiedene Werte pro
  `orgatype`) — „Department" ist kein einheitlicher `orgatype`.

Schritt 2 ist damit möglich: `care_site_id = orgaebene.oebeneid` ist deterministisch,
laufzeitunabhängig und 32-bit-fähig. Die Modellentscheidung F4 bleibt offen und blockiert den Rest
der Phase:

- Welche Ebenen werden CARE_SITE-Zeilen: nur Department, Department plus Station, oder alle vier
  Ebenen (bis zu 6.771 Einheiten)?
- Welcher Text wird `care_site_source_value` (Kurzname aus `orgaebene`?) und bleibt
  `place_of_service_concept_id` bis zu einer Freigabe leer? Empfehlung: ja, es wird kein Konzept
  erfunden.
- Bleibt `organization_id` leer, weil es keine brauchbare ORGANIZATION-Quelle gibt?
- Was gilt für die 5 negativen `oebeneid` (vermutlich Alt- oder Testdaten): ausschließen oder mit
  Kennzeichnung laden?

### Stand 18.12.2026 (Phase 2, Zieltabelle gemessen — Planänderung)

`dev_omop.care_site` ist **bereits gefüllt**: 9.838 Zeilen. Jeder `care_site_id` trifft ein
`orgaebene.oebeneid` (0 ohne Treffer), ID-Bereich 10.030 bis 40.932, kein negativer Wert,
`care_site_name` stimmt in allen 9.838 Zeilen mit `oebenename` überein und
`care_site_source_value` in allen 9.838 Zeilen mit `oebenekurz` (5.797 verschiedene Werte).
`place_of_service_concept_id` und `location_id` sind durchgehend null. Die Zeilenzahl ist genau die
nicht-negative `orgaebene`-Population (9.843 minus 5 negative), die Ziel-Tabelle enthält also die
gesamte Orga-Struktur und nicht nur Department und Station.

Daraus folgt für Phase 2:

- Ein CARE_SITE-Loader für Department plus Station würde 478 von 482 Einheiten schon vorhanden finden
  und nichts einfügen; die restlichen 4 Einheiten tragen negative `oebeneid` und fehlen im Ziel nach
  derselben Regel, die den Bestand erzeugt hat. Mit der Idempotenz-Regel „vorhandene ID ist Konflikt,
  nie Update“ ist der CARE_SITE-Load ein verifizierter No-Op und keine Bauaufgabe.
- Die installierte Tabelle hat sechs Spalten und **kein** `organization_id`; sie weicht damit von
  CARE_SITE in OMOP CDM v5.4 ab. DDL ist hier nicht vorgesehen, weil Loader keine Tabellen erzeugen
  oder ändern.
- Die Vocabulary `Place of Service` ist gar nicht installiert (0 Vocabulary-Zeilen, 0 Konzepte).
  `place_of_service_concept_id` ist daher nicht abbildbar; der Bestand nutzt null, und null bleibt
  richtig, bis Vocabulary und fachliche Entscheidung da sind.
- Wertertrag liegt jetzt in der Besuchreferenz, nicht in der Dimension:
  `coalesce(oebeneid_station, oebeneid_department)` löst für 6.400.394 von 6.400.739 Zeilen der
  VISIT_DETAIL-Auswahl gegen das Ziel auf (99,995 %); 345 Zeilen haben gar keine Orga-Einheit.
  Über alle 19.097.135 Anwesenheitszeilen zeigen 7.385.973 auf eine negative Platzhalter-Abteilung und
  42.246 auf eine negative Station; diese Einheiten existieren im Ziel nicht, ihre `care_site_id`
  bleibt null und wird nicht erfunden.

Neue offene Entscheidungen: F4a, welche Orga-Ebene ein Besuch referenziert (Empfehlung: Station,
sonst Department, sonst null), und F4b, wie mit der fehlenden Spalte `organization_id` umzugehen ist.

### Stand 18.12.2026 (Phase 2, Umsetzung)

- `validation/care_site_validation.py` hält die installierte Sechs-Spalten-Form von `care_site` fest
  und beschreibt die Abweichung von CDM v5.4 (kein `organization_id`). Ein CARE_SITE-Loader wurde
  bewusst nicht gebaut, weil der Zielbestand die Orga-Struktur schon vollständig enthält.
- `run_care_site_reconciliation.py` (read-only, nur Aggregate, Exit 0 bei passendem Bestand, Exit 2
  bei Aufmerksamkeit) prüft die von Anwesenheiten referenzierten Einheiten gegen das Ziel. Gemessener
  Lauf über Department und Station: 478 stimmend, 4 fehlende mit negativem Schlüssel, 0 Namens- und
  0 Quelltext-Abweichungen, 0 doppelte Ziel-IDs, 0 Zielzeilen ohne `orgaebene`-Treffer.
- `--care-site-rule` ergänzt `run_visit_detail_postgres_etl.py` (Standard `none`, also
  unverändertes Verhalten; sonst `station`, `department`, `station_then_department`). Nicht
  auflösbare und negative Einheiten bleiben null, und `load/visit_detail_load.py` lehnt eine
  `care_site_id` ab, die in der Ziel-CARE_SITE fehlt. Die Qualitätsberichte zählen die Belegung je
  Stufe. Read-only verifiziert: 50 von 50 Zeilen einer Station zugeordnet, Last-Gate weiter zu.
- Offen: F4a für VISIT_OCCURRENCE (ein Fall umfasst mehrere Anwesenheiten, die Auswahlregel ist nicht
  freigegeben) und F4b zur fehlenden Spalte `organization_id`.

## 5. Phase 3 — DEATH (ca. 0.5 bis 1 Woche)

Zuerst Spalten, Eindeutigkeit je `persnr` und Datumshaltbarkeit von `totenschein` erheben (ist noch
offen). Dann: nur Personen laden, die bereits in `dev_omop.person` stehen; Todesdatum wird nicht
imputiert; Todesursachen-Konzepte bleiben null, bis sie fachlich freigegeben sind.

## 6. Phase 4 — CONDITION_OCCURRENCE (ca. 2 bis 3 Wochen, größter Fachwert)

1. Schlüsselnormalisierung messen (Punkt, angehängte Null). Aktueller exakter Treffer: 57.5 %
   (16'787 von 29'209). Eine Normalisierung ist eine dokumentierte, geprüfte Schlüsselregel — keine
   Ähnlichkeitssuche und kein Text-Matching.
2. `diagtypid`-Auflösung gemäß F2; sonst ist unklar, welche Zeilen überhaupt Diagnosen sind.
3. Auswahl- und Datierungsregel als Konfiguration mit `approval_status`, analog
   `config/falltyp_rules.yaml` (wirksam erst nach Freigabe).
4. Extraktion, Transformation, Validierung, Loader, Bericht, Tests nach dem bestehenden Muster.
5. Entladeregel explizit: nur freigegebene Zuordnungen ins Ziel; der Rest in den aggregierten
   Unmapped-Bericht, statt mit Concept 0 im Ziel unterzugehen.

### Stand 21.12.2026 (Phase 4, Quelle analysiert — keine Implementierung)

Read-only nachgemessen und dokumentiert in `docs/condition_occurrence_source_analysis.md`; dieses Kapitel
bleibt Planung. Für die dortigen Punkte 1 und 2 gilt nach Messung:

* **Punkt 1 (Schlüsselnormalisierung) ist nicht der Hebel.** Die 57,5 % des Abschnitts 1 sind die Presence
  **aller** 29'209 Master-Codes (16'787 beliebige Domain = 57,47 %, 15'481 Condition = 53,0 %). Auf die
  tatsächlich genutzten Codes bezogen: 12'606/13'049 = 96,6 % vorhanden, zeilengewichtet 99,96 % Presence.
  Entscheidend sind stattdessen: 15,25 % der Zeilen haben Codes, die im installierten `ICD10GM 2026` **nicht
  in der Condition-Domain** liegen (92,1 % davon Kapitel Z), 2,44 % haben ein **mehrdeutiges** `Maps to`-Ziel
  und 1,70 % gar keines. Nur 5'567 Zeilen (0,036 %) fehlen im Vokabular — davon treffen 5'520 nach exaktem
  Entfernen von Dolch/Stern.
* **Punkt 2 (`diagtypid`-Auflösung) ist präziser geworden:** `diagtypid` ist kein Diagnose-Typ, sondern der
  **Katalog mit Versionsstand** (`diagnosetyp`: „ICD-10-GM Version 2026 (BfArM)" = 43 bis „ICD 10 Version
  2004" = 21). Der Code ist ohne `diagtypid` nicht interpretierbar (21'861 Codes in mehreren Versionen). Die
  Frage nach Haupt-/Nebendiagnose beantwortet `fall_diag_arten.hauptneben` (H/N, in jeder Zeile gefüllt),
  aber nicht fall-eindeutig: nur 50,6 % der Fälle haben genau eine aktive H-Zeile.
* **Die Datumsannahme aus Abschnitt 1 ist überholt:** `fall_diagnosen` hat kein Datum, wohl aber
  `fall_diag_arten.feststdatum` — in **100 %** der 32'954'372 Zeilen gefüllt (Ausreißer: min Jahr 20,
  max Jahr 4000, 24 Werte in der Zukunft). Die Freigabefrage F3 stellt sich damit als Auswahl
  `feststdatum` vs. `fall.aufndat` plus Gültigkeitsfenster.
* **Neuer harter Blocker:** `dev_omop.visit_occurrence` enthält **1** Zeile, `condition_occurrence` 0;
  69,7 % der Falldiagnose-Zeilen liegen zwar im VISIT-Umfang, eine skalierte Beladung braucht aber zuerst
  den VISIT-Batch-Pfad (Abschnitt 8, Stufe B).
* Offene fachliche Entscheidungen sind als CD-D1 … CD-D12 vorbeflegt (Evidenz, Optionen, keine Empfehlung
  als Fakt, kein Reviewer, keine Freigabe). F2/F3/F6 bleiben unanswered.

## 7. Ausdrücklich nicht versprochen

Diese Einschränkungen sind Ergebnisse der Quellprüfung, keine ausgelassene Arbeit:

- `PROVIDER`: `arzt` und `mitarbeiter` sind leer; `fall.arztid` hat keine Stammdaten,
  `provider_id` bleibt null.
- `PROCEDURE_OCCURRENCE`: quellenseitig ICPM (`fall_icpm` ca. 12.3 Mio., `icpm`-Tabellen), im
  installierten Vocabulary aber nur `OPS 2022`, `ICD9Proc`, `HCPCS`. Ohne ICPM-Vokabular oder
  geprüften Crosswalk ist keine belastbare Abbildung möglich.
- `MEASUREMENT`: `messungen` ca. 152 Mio. Zeilen und LOINC-Mapping lokaler Laborparameter; größter
  Aufwand, geringster Frühertrag.
- `DRUG_EXPOSURE`: datenmäßig möglich (`medikation`, `atccode`), aber Auftrag gegenüber Applikation
  ist ein eigener fachlicher Entscheid.

## 8. Load-Gate (noch offen)

Stufe A, immer erreichbar: Sample-Pfad je Tabelle (Einzel- oder Kleinstload) mit Aggregatbericht.
Stufe B, Bulk-Load: Batch-Runner mit Guard analog zum Einzeldatensatz (`--authorize-batch-load` plus
eingegrenzter Umfang), Existing-ID-Prüfung über Temp-Tabelle statt IN-Liste, Checkpoint und
Wiederaufnahme, aggregierter Qualitätsbericht, Laufzeit-Messlauf über 100'000 Fälle. Bei mehr als
acht Wochen ist Stufe B erreichbar — geplant nach Phase 2, nicht davor.

## 9. Abschluss-Dossier (ca. 1 Woche)

- `run_cross_table_validation.py` auf die neuen Fremdschlüssel erweitern (condition → visit/person,
  visit_detail → visit, death → person).
- Je Tabelle: Zeilenzahl, Mapping-Deckung in Prozent, Unmapped-Anteil, `PENDING_REVIEW`-Anzahl,
  gepinnte Vokabularversion, offene Freigaben, `data_as_of`.
- Verteidigungsargument ist diese Deckungsrechnung, nicht eine Behauptung voller Abbildung.

## 10. Technische Nebenarbeiten

- Nicht kommittierte Arbeit zuerst sauber ablegen: `AGENTS.md`, Docs,
  `mappings/visit_occurrence_mapping.json`, `tests/test_visit_occurrence_mapping.py`.
- README: die veralteten Teststände (117/134) entfernen und nur auf `etl_progress.md` verweisen.
- Duplikate nur bei Bedarf zusammenführen: die Ganzzahlnormalisierung liegt dreifach vor
  (`shared/person_identifier.py`, `_normalize_integer` in `load/visit_occurrence_load.py`,
  `is_omop_integer` in `transform/`). Zusammenlegung genau dann, wenn der dritte Loader sie teilt.
- Tests bleiben synthetisch und offline; echte PostgreSQL-Tests nur opt-in gegen eine
  Wegwerf-Schema, wie in `pytest.ini` markiert.
