# CONDITION_OCCURRENCE — Analyse der ORBIS-Diagnosequellen (Phase 1)

Stand: **21.12.2026**. Datenstand der Quelle: `max(t_update)` = **21.12.2026 04:35** in
`orbis.fall_diagnosen` und `orbis.fall_diag_arten`.

**Zweck:** Feststellen, welche ORBIS-Tabellen Diagnosen wirklich enthalten, wie sie verknüpft sind, welche
ICD-10-GM-Versionen verwendet werden, welche ICD-Vokabulare in `dev_omop` installiert sind, und was für
`CONDITION_OCCURRENCE` nötig wäre. **Dies ist eine Quellanalyse, keine Implementierung und keine
Freigabe.** Es wurde kein Transformer, kein Loader und keine Mapping-Datei erstellt oder verändert.

**Methodik und Grenzen:** ausschließlich lesende Aggregat-Abfragen über
`extract/postgres_utils.read_only_connection` (`SET TRANSACTION READ ONLY`) gegen `orbis` und `dev_omop`.
Kein Export von Patientendaten, keine Zeilenwerte in Berichten, keine Writes, keine Bulk-Loads, keine
Commits oder Pushes. Das Quell-Schema ist eine Auswertungs-Replik: **0 deklarierte Primär- und
Fremdschlüssel** (gemessen über `information_schema.table_constraints`). Alle „Schlüssel" und „Beziehungen"
sind deshalb **gemessene Eindeutigkeiten bzw. Join-Trefferquoten**, keine Datenbank-Constraints.

---

## A. Tatsächliche Diagnosequellen (Systematik statt Name)

Vollinventar `orbis`: **112 Tabellen**. Systematische Namenssuche über `diagnose|diagn|icd|haupt|neben|
katalog|kodier|entlass` plus Spaltensuche über `snomed|alpha|orpha|tnm|klassifikation` liefert die unten
bewertete Liste. Namensähnlichkeit allein wurde **nicht** als Quelle bestätigt — zwei Gegenbeispiele sind
gemessen (unten, „ausgeschieden").

### A.1 Genutzte Diagnosekette (drei Tabellen, zusammen 48,7 Mio. Zeilen)

| Tabelle | Zeilen | Spalten | Gemessener Schlüssel | Rolle |
| --- | --- | --- | --- | --- |
| `orbis.diagnosen` | **416.421** | 25 | `diagnoseid` eindeutig in 416.421/416.421; `(diagnr, diagtypid)` ebenso eindeutig | **Diagnose-Master**: Code `diagnr`, Texte `diagbez`/`diagkurz`, Katalog/Version `diagtypid`, ICD-Strukturmerkmale `artamtl`, `blattebene`, `codesgbv`, `d_gliedid`, Plausibilitätsregeln `dimdi_*` |
| `orbis.fall_diagnosen` | **15.292.756** | 13 | `falldiagnosenid` eindeutig in 15.292.756/15.292.756; `(fallid, diagnoseid)` **nicht** eindeutig (14.688.256 verschiedene Paare) | **Fall↔Diagnose-Zeile**: `fallid`, `diagnoseid`, `sekdiagnoseid`, `hauskatalog`, `lokalisation`, `zuord`, `nostatistics`. **Hat selbst kein Datumsfeld** |
| `orbis.fall_diag_arten` | **32.954.372** | 53 | `falldiagartid` eindeutig in 32.954.372/32.954.372 | **Klassifikation je Fall-Diagnose**: `hauptneben` (H/N), `diagartid` (Aufnahme/Entlassung/…), `diagnosistype`, **`feststdatum` in 100 % der Zeilen gefüllt**, `storno*`, `verdacht`, `todesursache`, `oebeneid`, `fallid_trans`, `fall_ambuid`, `diacosid`, `fremddiagid` |

### A.2 Kategorien-Wörterbücher (klein, für jede Zuordnung nötig)

| Tabelle | Zeilen | Inhalt |
| --- | --- | --- |
| `orbis.diagnosetyp` | 30 | **Versions-Wörterbuch der Kataloge**: `diagtypid` → `diagtyp`, `code301`, `hl7kurz`, `cc`, `haus_gesetz`, `stichtag_amb`/`stichtag_stat` |
| `orbis.diagnoseart` | 13 | Diagnosearten: Einweisung(1), Aufnahme(2), FA-Aufnahme(3), FA-Entlassung(4), Entlassung(5), präop(6), postop(7), ASCO(8), FA-Behandlung(9), Behandlung(10), DRG(11), Abrechnung(12), Clinical Problems(35);Hierarchy-Flag `diagunter_oberart` |
| `orbis.diag_detail_typ` | 8 | Detail-Arten: Freitext, Karteikarte, **SNOMED**, AO-Kode, **TNM**, **Alpha-ID**, **ORPHA** |
| `orbis.falltypen` | 6 | 0 geplant, 1 aktuell, 2 entlassen, 3 storniert, 5 Altdaten, 7 Abrechnungsfall |

### A.3 Anhang- und Kreuztabellen

| Tabelle | Zeilen | Befund |
| --- | --- | --- |
| `orbis.fall_diag_detail` | 1.032.389 | Freitext/Detailtexte je `falldiagartid` (`diagtext`), Typ nach `diag_detail_typ` — **kein ICD-Code**, gehört nicht in `condition_concept_id` |
| `orbis.k_diacos_icd` | 123.422 | DIACOS↔ICD-Kreuztabelle: `diacosid` eindeutig, 12.341 verschiedene `diagnr`. **Alle 8.812.741** `fall_diag_arten`-Zeilen mit `diacosid` treffen hier ein (100 %) |
| `orbis.fall_drg` | 4.671.502 | enthält nur **aggregierte** ICD-Zähler (`s_icd_count`, `s_icd_hd4` …), keine Codes → keine Diagnosequelle |
| `orbis.fall_ambu` / `orbis.ambu_behandtage` | 5.276.767 / 8.387.267 | ambulanter **Kontext** (`fallambuid`, `ambu_behandtageid`), keine Diagnosecodes; 3.647.380 `fall_diag_arten`-Zeilen tragen `fall_ambuid` (99,98 % auflösbar) |

### A.4 Ausgeschieden — mit Messbeleg, nicht nach Namen

| Kandidat | Warum ausgeschieden |
| --- | --- |
| `catalogdef` / `catalogtext` / `bendefkatalog` / `v_catalog_lang` | `fall_diag_arten.diagnosistype` (Werte 152376–152386, 402844) trifft in `catalogdef.catalogid` in **0 von 32.954.372** Zeilen ein. Kein Katalogbezug nachgewiesen |
| `hlglied` (24) / `hlst` (22.549) | Name klingt nach ICD-Hierarchie, Spalten sind **Labortest**-Struktur (`probenartid`, `unit`, `einheitid`, `stddauer`) |
| `fall_icpm` / `icpm` / `icpmbem` / `op*` | Prozeduren/ICPM; installiert sind nur `OPS 2022`, `ICD9Proc`, `HCPCS` — gehört nicht zu `CONDITION_OCCURRENCE` |
| `zecat` / `zecat_fall` | DRG-/FALLGRUPPEN-Systematik, keine Diagnosecodes |
| `cw_auftragbeschreibung` | Auftrags-/Medikationsdaten mit eigenem `diagnosetext` (Freitext) ohne Katalogbindung |
| `tmp_trino_*` (7 Tabellen) | Replika-Artefakte derselben Strukturen |
| `protokolle`, `befundart`, `score`, `messungen` | Befunde/Score/Labor; keine ICD-Codes in der Spaltensuche |

---

## B. Nachgewiesene Beziehungen (Join-Treffer, read-only gemessen)

| Kante | Geprüfte Zeilen | Treffer | Fehlend | Bewertung |
| --- | --- | --- | --- | --- |
| `fall_diagnosen.diagnoseid → diagnosen.diagnoseid` | 15.292.756 | 15.292.756 (**100 %**) | 0 | **getragen**; Code/Text/Version immer vorhanden |
| `fall_diagnosen.fallid → fall.fallid` | 15.292.756 | 14.779.046 (96,64 %) | 513.710 (3,36 %) | **gebrochen** in 3,36 % — Fall fehlt in `fall` |
| `fall_diag_arten.fall_diagnosenid → fall_diagnosen.falldiagnosenid` | 32.954.372 | 32.954.372 (**100 %**), 0 NULL | 0 | **getragen** |
| `fall_diag_arten.fallid_trans → fall.fallid` | 32.954.372 | 31.673.770 (96,12 %) | 1.280.602 (3,88 %) | **gebrochen** in 3,88 % |
| `fall_diag_arten.fall_ambuid → fall_ambu.fallambuid` | 3.647.380 nicht leer | 3.646.811 (99,98 %) | 569 | getragen |
| `fall_diag_arten.diacosid → k_diacos_icd.diacosid` | 8.812.741 nicht leer | 8.812.741 (**100 %**) | 0 | getragen |
| `fall_diagnosen.sekdiagnoseid → diagnosen.diagnoseid` | 1.255.696 nicht leer | 1.255.696 (**100 %**) | 0 | getragen (Bedeutung offen, §F) |
| `fall.persnr → natperson.persnr` / `→ patient.persnr` | 1.016.409 verschiedene Patienten mit Diagnosen | 1.016.060 / 1.016.409 (99,97 % / 100 %) | 349 / 0 | PERSON-Kette vorhanden (PERSON-Quelle ist `patient ⋈ natperson` auf `persnr`) |
| `fall.persnr → dev_omop.person.person_id` | 1.016.409 | 1.015.740 (**99,93 %**) | 669 | Ziel-PERSON ganz überwiegend vorhanden |
| `fall_diag_arten.oebeneid → dev_omop.care_site.care_site_id` | 32.513.729 nicht leer | 32.513.729 (**100 %**) | 0 | Orga-Einheit je Diagnosezeile ist im Ziel gültig (CS-D4-Identität) |
| `dev_omop.visit_occurrence` als Elternbesuch | — | **1 Zeile im Ziel** | — | **harter Skalierungsblocker** für `visit_occurrence_id` |

**Fallvolumen je Falltyp** (Faelle mit Diagnosen, `fall_diagnosen ⋈ fall`):

| `fall.falltyp` | Bedeutung | Fälle | Diagnosen-Zeilen |
| --- | --- | --- | --- |
| 1 | aktueller Fall | 2.628.481 | 3.954.148 |
| 2 | **entlassener Fall** (= VISIT_OCCURRENCE-Umfang) | **1.548.217** | **10.803.231** |
| 3 | stornierter Fall | 12.890 | 21.046 |
| 0 / 5 | geplant / Altdaten | 414 | 621 |

Von allen 15.292.756 `fall_diagnosen`-Zeilen liegen **10.656.329 (69,7 %)** im freigegebenen
VISIT_OCCURRENCE-Umfang (`falltyp = 2` mit Status 11 oder 1, analog `--mapping-mode approved`);
**30,3 %** gehören zu Fällen, für die es aktuell **keinen** Elternbesuch gibt.

---

## C. ICD-10-GM-Katalogstruktur

### C.1 Version liegt in der Quelle vor — als `diagtypid`

`diagnosen.diagtypid` verweist auf `diagnosetyp` und bestimmt Katalog **und Version** des Codes. Gemessene
Versionen mit tatsächlich genutzten Zeilen (`fall_diagnosen` gewichtet):

| `diagtypid` | `diagnosetyp` | `code301`/`hl7kurz` | `fall_diagnosen`-Zeilen | verschiedene Codes | Fälle |
| --- | --- | --- | --- | --- | --- |
| 42 | ICD-10-GM Version 2025 (BfArM) | 2025 / icd10gm2025 | 892.205 | 8.493 | 289.151 |
| 41 | ICD-10-GM Version 2024 (BfArM) | 2024 / icd10gm2024 | 878.495 | 8.431 | 277.405 |
| 43 | **ICD-10-GM Version 2026 (BfArM)** | 2026 / icd10gm2026 | 831.649 | 8.570 | 290.397 |
| 39 / 40 | ICD-10-GM 2022 / 2023 (BfArM) | 2022 / 2023 | 827.615 / 818.263 | 8.268 / 8.353 | 242.803 / 257.636 |
| 21…38 | „ICD 10 Version 2004…2021" | 2004…2021 | je 519.954 … 812.165 (2021 abwärts) | je 7.820 … 8.396 | — |
| 20 / 10 / 2 | ICD-10 Vers 2.0 SGB-V / Vers 1.3 / ICD9 Vers 6.0 | 2.0 / 1.3 / — | 6 / 5 / 0 genutzte Zeilen | — | — |
| 9 | „ICD-10" (generisch) | I10 | 0 genutzte Zeilen in `fall_diagnosen` | — | — |
| 5 | Hausdiagnoseschlüssel | — | 0 Master-Zeilen, 0 genutzte Zeilen | — | — |

Folgerungen, messbar belegt:

1. **Die Hauskataloge spielen keine Rolle:** `hauskatalog = 'N'` in 15.292.731 von 15.292.756 Zeilen
   (`'G'` in 25), `diagnosen` enthält für `diagtypid = 5` keine Zeilen.
2. **Historie ist versionsbehaftet, nicht „alt":** ICD-10-GM 2022–2026 = 4.248.227 Zeilen (27,8 %),
   Versionen ≤ 2021 = der Rest. Ein Code ist **ohne** `diagtypid` nicht interpretierbar:
   **21.861 der 29.209** verschiedenen `diagnr` existieren in mehreren Katalogversionen (max. 26).
   Der Schlüssel ist also `(diagnr, diagtypid)`, nicht `diagnr`.
3. **Formate:** 369.234 Master-Codes haben ICD-Form, **22.827 mit `*` (Stern)** und **20.466 mit `-`
   (Dolch)**; 6 Codes kleingeschrieben; keine Leerzeichen, keine Nicht-ASCII-Zeichen.
4. Weitere ICD-Merkmale: `artamtl` (4 Ausprägungen), `blattebene` (2), `codesgbv`, `d_gliedid`, plus
   `dimdi_*`-Plausibilitätsregeln (Alter/Geschlecht) — potentially useful, currently unmapped.

### C.2 Installierte Vokabulare in `dev_omop` (read-only gemessen)

| `vocabulary_id` | `vocabulary_version` | Bezug |
| --- | --- | --- |
| `ICD10GM` | **`ICD10GM 2026`** | `https://www.dimdi.de/…/icd-10-gm` — 17.490 Concepts |
| `ICD10` | `2021 Release` | WHO-ICD-10 (nicht -GM) |
| `ICD10CM`, `ICD9CM` | FY2027 / v32 | US-Klassifikationen, irrelevant |
| `Condition Status` | `NULL` (Referenz „OMOP generated") | 22 Concepts, alle Standard |

Wichtige Struktur des installierten ICD10GM-Vokabulars — sie bestimmt das gesamte Mapping:

* **Kein einziges ICD10GM-Concept ist Standard** (`standard_concept` überall NULL): 15.637 gültige
  Concepts der Domain `Condition`, 534 verworfen (`invalid_reason = 'D'`), außerdem 1.021 Observation,
  152 Procedure, 100 Measurement.
* **Die Zielkonzepte liegen in SNOMED**: `Maps to`-Beziehungen aus ICD10GM: 19.074, davon 18.141 auf
  SNOMED-`Condition`-Standard, 484 Observation, 170 Procedure, 106 Measurement, 117 OMOP-Extension,
  50 Episode. **1.985** ICD10GM-Condition-Concepts haben **mehr als ein** distinct Standard-Ziel
  (Mehrdeutigkeit).
* installierte Codes enthalten **weder `*` noch `-`** (0/0), 15.724 mit Punkt → Dolch/Stern-Codes der
  Quelle sind im Ziel nicht direkt vorhanden.
* `Condition Status` enthält genau die für ORBIS relevanten Status: u. a. 32890 Admission diagnosis,
  32896 Discharge diagnosis, 32901/32907 Primary/Secondary admission diagnosis, 32903/32909
  Primary/Secondary discharge diagnosis, 32905 Referral diagnosis, 32900 Preoperative, 32898
  Postoperative, 32902 Primary diagnosis, 32908 Secondary diagnosis, 32893 Confirmed diagnosis,
  32899 Preliminary diagnosis, 32891/32897/32894/32911 Cause-of-death-Abstufungen. **Das ist ein
  Angebot, keine Freigabe.**

---

## D. Aggregierte Datenqualitätskennzahlen

### D.1 Code-Abdeckung gegen `ICD10GM 2026` (Zeilengewichtet über 15.292.756 `fall_diagnosen`-Zeilen)

| Klasse | Zeilen | Anteil | Bemerkung |
| --- | --- | --- | --- |
| Code hat ein **gültiges Condition-Concept** | 12.830.255 | **83,90 %** | Ausgangspunkt jeder Abbildung |
| ↳ davon **eindeutiges** Standard-Ziel (`Maps to`, Domain Condition) | 12.196.663 | **79,75 %** | der streng ladbare Anteil |
| ↳ davon **mehrdeutiges** Standard-Ziel (≥ 2 Ziele) | 373.544 | 2,44 % | nach Regelwerk **nicht** automatisch wählbar |
| ↳ davon **kein** `Maps to`-Standard-Ziel | 260.048 | 1,70 % | bliebe unmapped |
| Code existiert, aber **nur außerhalb der Condition-Domain** | 2.332.305 | **15,25 %** | 92,1 % davon Kapitel **Z** (2.147.902), dazu R 122.715, T 30.112; Domains: Observation 1.503.292, Procedure 472.143, Measurement 356.870 |
| Code nur als **verorfentes** Condition-Concept | 124.629 | 0,81 % | `invalid_reason = 'D'` |
| Code **im Vokabular gar nicht vorhanden** | 5.567 | **0,036 %** | 443 von 13.049 genutzten Codes; **5.520 davon (99,2 %) treffen nach exaktem Entfernen von `*`/`-`** |
| Summe der vier sich ausschließenden Klassen | 15.292.756 | 100 % | |

Korrektur einer älteren Zahl: `docs/roadmap_6_tables.md` nennt „57,5 % exakter Treffer". Nachgemessen ist
das die Presence **aller 29.209 Master-Codes** (16.787 any-domain = 57,47 %; 15.481 Condition = 53,0 %).
Auf die **tatsächlich genutzten** Codes bezogen beträgt die Presence 12.606/13.049 = **96,6 %**, und
zeilengewichtet 99,96 %. Die Kennzahl „57,5 %" ist damit für die loadbare Menge **nicht maßgeblich**;
der eigentliche Hebel ist nicht Schlüsselnormalisierung, sondern (a) Domain-Zugehörigkeit und
(b) `Maps to`-Mehrdeutigkeit.

### D.2 Klassifikation und Auswahl

| Kennzahl | Messwert |
| --- | --- |
| `hauptneben` | `N` 22.302.609, `H` 10.651.763 — **in jeder Zeile gefüllt** |
| Fälle mit genau **einer** aktiven H-Zeile | 2.140.970 von 4.231.506 (50,6 %) |
| Fälle mit genau einer aktiven H-Zeile der Art *Entlassdiagnose* (5) | 1.579.564 (37,3 %); mehrfach 1.601 |
| Fälle mit Art *Abrechnungsdiagnose* (12) überhaupt | nur 33.831 Fälle (26,8 % davon eindeutig) |
| Fälle mit mehrfachem H (max. 162) | 2.153.225 |
| `diagartid`-Verteilung | 4 FA-Entlass 12.778.816 · 5 Entlass 9.772.140 · 10 Behandlung 5.120.053 · 2 Aufnahme 3.082.310 · 7 postop 1.441.048 · 12 Abrechnung 351.407 · 1 Einweisung 301.046 · 3 FA-Aufnahme 73.591 · 8 ASCO 21.425 · 6 präop 12.522 · 11 DRG 12 · 9 FA-Behandlung 2 |
| Storno | 3.283.971 Zeilen mit `stornoartid` (9,97 %); aktiv 29.670.401; zusätzlich 1.990 aktiv, aber `gueltig_bis` abgelaufen |
| `verdacht` (nicht leer 4.123.636 = 12,5 %) | `G` 3.604.200 · `V` 283.312 · `Z` 148.210 · `A` 87.914; 95,8 % davon an Art *Behandlungsdiagnose* (10) |
| `todesursache = 'J'` | 971 Zeilen |
| Doppelte Codes im selben Fall | 14.644.221 verschiedene Paare (Fall, Code); **70,6 %** davon mit > 1 Klassifikationszeile (max. 104) |
| `diagnosistype` | 12 Werte (152376…152386, 402844), **kein** Wörterbuch gefunden; korrespondiert 1:1 mit `diagartid` |
| `zuord` | Werte 0…11, in H **und** N belegt → kein Haupt/Neben-Indikator; Bedeutung offen |
| `sortnr`, `entlasserlaeuterung`, `vorgaengerfalldiagartid`, `originaldiagnosentext`, `diagnosis_synonym`, `acute` | **überall leer** (0 Zeilen belegt) → als Auswahlregel nicht benutzbar |

### D.3 Datierung

| Kennzahl | Messwert |
| --- | --- |
| `fall_diagnosen` eigenes Datum | **keine Datumsfeld** (13 Spalten, nur `t_update`) |
| `fall_diag_arten.feststdatum` | **in 32.954.372/32.954.372 Zeilen gefüllt** |
| Ausreißer `feststdatum` | Minimum **Jahr 20**, Maximum **Jahr 4000**, 1 Zeile < 1900, **24 Zeilen in der Zukunft** |
| Vergleich mit `fall.aufndat` | gleich 5.038.458 (15,9 %) · vor Fallbeginn 174.183 (0,55 %) · nach Entlassung 170.291 (0,54 %) · Fallbeginn NULL 720.540 (2,27 %) |
| Alternative aus `fall` | `aufndat`/`entldat` vorhanden; `edate`-Spanne der Diagnosen 01.09.2005 – 21.12.2026 |

### D.4 Diagnosearten-Trennung (Ist-Zustand, nicht Wunschmodell)

| gefordert | Messbarer Befund |
| --- | --- |
| **Falldiagnosen** | vorhanden: 100 % der Klassifikationszeilen tragen `fallid_trans`; `fall_diagnosen` ist fallbezogen |
| **Patientendiagnosen (fallunabhängig)** | **nicht gefunden.** Unter den 112 Tabellen gibt es keine fallunabhängige Diagnosenliste; `continuous_person` nur in 2.145 Zeilen belegt |
| **Hauptdiagnosen** | `hauptneben = 'H'` (10.651.763 Zeilen), aber nicht fall-eindeutig (§D.2) |
| **Nebendiagnosen** | `hauptneben = 'N'` (22.302.609 Zeilen) |
| **historische/Verlaufsdiagnosen** | **kein** Vorgänger-Feld (`vorgaengerfalldiagartid` leer); Verlaufscharakter steckt in `diagartid` (Aufnahme/Behandlung/Entlassung) und in der Wiederholung desselben Codes über Fälle. `zuord` könnte eine Rolle spielen, ist aber ungeklärt |
| **Verdachtsdiagnosen** | `verdacht` mit 4 Ausprägungen, 4.123.636 Zeilen, Semantik unbestätigt |
| **Todesursachen** | `todesursache = 'J'` in 971 Zeilen |
| **Zweit-/Fremdkodierung** | `sekdiagnoseid` in 1.255.696 Zeilen (100 % im Master auflösbar), dazu `sekfremddiagid` in 1.255.681; Bedeutung offen |

---

## E. Data-Lineage und Vorschlag Source-to-Target

### E.1 Lineage-Kette (nur nachgewiesene Kanten)

```text
ORBIS orbis.fall_diag_arten   (32.954.372 Zeilen; Klassifikation, Datum, Storno, Orga-Einheit)
   └─ fall_diagnosenid ──► orbis.fall_diagnosen (15.292.756; 100 % getragen)
        ├─ diagnoseid  ──► orbis.diagnosen  ──► diagnr (Code) + diagbez/diagkurz (Text)
        │                                       └─ diagtypid ──► diagnosetyp ──► ICD-10-GM Version
        ├─ fallid      ──► orbis.fall ──► persnr ──► patient ⋈ natperson ──► dev_omop.person  (99,93 %)
        │                    └─ (falltyp = 2 + Status 11/1) ──► dev_omop.visit_occurrence  (Ziel: 1 Zeile)
        └─ (Sekundär: sekdiagnoseid, 100 % tragfähig)

diagnr + Version ──► dev_omop.concept (vocabulary_id='ICD10GM', Version 'ICD10GM 2026', non-standard)
                     └─ relationship 'Maps to' ──► Standard-Concept (Domain Condition)  [79,75 % eindeutig]
                                                   └─► CONDITION_OCCURRENCE.condition_concept_id
```

### E.2 Vorschlag Source-to-Target (16 installierte Spalten; nichts davon freigegeben)

Legende: **N** = nachgewiesen (Messwert vorhanden) · **V** = Vorschlag, zu entscheiden ·
**O** = offen/nicht nachgewiesen · **—** = bewusst leer.

| OMOP-Spalte | Quelle | Status | Begründung / Restriktion |
| --- | --- | --- | --- |
| `condition_occurrence_id` | keine Quelle | **O** | 15,3 Mio. Zeilen brauchen ein determinisches, kollisionsfreies ID-Schema; existierende Loader nutzen Quelldirekt-IDs. Entscheidung + Batch-Gate nötig |
| `person_id` | `fall.persnr` (wie PERSON-Pipeline) | **N/V** | 99,93 % im Ziel vorhanden; Rest ablehnen statt erfinden |
| `condition_concept_id` | `diagnosen.diagnr` → `ICD10GM`-Concept → `Maps to` Standard-Condition | **V** | nur eindeutiges Ziel (79,75 %); Mehrdeutigkeit (373.544) und `Maps-to`-los (260.048) → Concept 0/NULL + `PENDING_REVIEW`, nie Automatik |
| `condition_start_date` | `fall_diag_arten.feststdatum` (Alternative `fall.aufndat`) | **V** | 100 % gefüllt, aber Ausreißer bis Jahr 4000 → Gültigkeitsfenster als Regel nötig; nur 15,9 % identisch mit `aufndat` |
| `condition_start_datetime` | — | **—** | Quelle liefert nur Datum (`feststdatum` ist TIMESTAMP, aber ohne gesicherte Zeitsemantik) |
| `condition_end_date` / `_datetime` | Kandidat `fall.entldat` | **V** | kein Diagnose-end-Feld in der Quelle |
| `condition_type_concept_id` | — | **O** | Analog VISIT muss ein Type-Concept freigeben werden; keine Übertragung des VISIT-Werts 32817 ohne eigene Entscheidung |
| `condition_status_concept_id` | `diagnoseart` + `hauptneben` (+ `verdacht`) | **V** | installierte 22 Condition-Status-Konzepte passen strukturell (Admission/Discharge/Primary/Secondary/Preop/Postop); Zuordnung ist eine fachliche Entscheidung |
| `stop_reason` | — | **—** | kein Feld |
| `provider_id` | `erfass_userid` / `festst_maid` | **—** | `arzt`/`mitarbeiter` sind leer → PROVIDER nicht erzielbar (Roadmap §7) |
| `visit_occurrence_id` | `fall_diag_arten.fallid_trans` → `fall.fallid` | **V** | 3,88 % ohne `fall`-Treffer; **Ziel enthält 1 Visit-Zeile** → Skala blockiert, bis VISIT geladen wird |
| `visit_detail_id` | `oebeneid` (100 % in Ziel-CARE_SITE) | **O** | VISIT_DETAIL-Bestand = 1 Zeile; zusätzlich wäre die Detail-Auswahl je Diagnose zu entscheiden |
| `condition_source_value` | `diagnosen.diagnr` (+ `diagtypid` als Versionskennzeichen) | **V** | Versionsinfo muss erhalten bleiben, sonst ist der Code nicht interpretierbar |
| `condition_source_concept_id` | das gefundene ICD10GM-Concept (non-standard) | **V** | Pendant zu `condition_concept_id` |
| `condition_status_source_value` | `diagnoseart.diagart` bzw. `hauptneben`/`verdacht` | **V** | Rohwert erhalten, analog Repo-Disziplin |

Nicht als Quelle vorgesehen (mit Grund): `fall_diag_detail.diagtext` (Freitext), `fall_drg.s_icd_*`
(Aggregate), `k_diacos_icd` (nur Kreuztabelle, falls DIACOS-Pfad je gebraucht wird), `sekdiagnoseid`
(Bedeutung offen), `protokolle`/`messungen` (andere Domänen).

---

## F. Offene fachliche Entscheidungen (nichts entschieden, niemand hat freigegeben)

Alle Punkte sind **unbeantwortet**; kein Reviewer, kein Datum, keine Freigabe. Vorgeschlagene
Entscheidungsträger sind nicht gesetzt; `approval.status` bleibt, wo er ist.

| Nr. | Frage | Messbare Evidenz | Optionen (ohne Empfehlung als Fakt) |
| --- | --- | --- | --- |
| **CD-D1** | Welcher Satz Zeilen ist überhaupt eine Diagnose? (`diagartid`-Auswahl, Umgang mit Storno) | 12 Arten mit Volumina (§D.2); 9,97 % storniert; 30,3 % der Zeilen außerhalb des VISIT-Umfangs | nur Abrechnungs-/Entlassdiagnosen · alle aktiven Arten · alle inkl. Storno mit Kennzeichnung |
| **CD-D2** | Wie wird Haupt-/Nebendiagnose gewählt, wenn `hauptneben` nicht fall-eindeutig ist? | 50,6 % genau ein H; 37,3 % genau ein H der Art 5; max. 162 H je Fall; `sortnr` leer | H+Art 5 · H+Art 4 · H+Art 12 · alle H als Primär behandeln · keine Primär-/Sekundär-Unterscheidung |
| **CD-D3** | Datierung: `feststdatum` oder `fall.aufndat`? Welches Gültigkeitsfenster? | `feststdatum` 100 % gefüllt, min Jahr 20 / max Jahr 4000, 24 Zukunftswerte; 15,9 % identisch mit `aufndat` | `feststdatum` mit Fenster · `aufndat` · beides mit Priorität |
| **CD-D4** | Domain-Fremde Codes (15,25 %, fast alles Kapitel Z) | 2.332.305 Zeilen, Codes nur in Observation/Procedure/Measurement | gar nicht laden · nach OBSERVATION/PROCEDURE · OMOP-Extension-Condition beantragen |
| **CD-D5** | `Maps to`-Mehrdeutigkeit (373.544 Zeilen) und Konzepte ohne `Maps to` (260.048) | gemessen, siehe D.1 | Concept 0 + `PENDING_REVIEW` · manuelle Auswahlliste je Code · Crosswalk-Dossier |
| **CD-D6** | Versionstragweite: Codes als `ICD10GM 2026` interpretieren, obwohl 72 % der Zeilen aus Versionen ≤ 2021 stammen | Versionstabelle §C.1; 21.861 Codes in mehreren Versionen | Version in `condition_source_value` erhalten · versionsspezifische Crosswalks · nur Versionen ≥ X laden |
| **CD-D7** | `condition_status_concept_id` je `diagartid`/`hauptneben`/`verdacht` | 22 installierte Status-Konzepte; `verdacht` G/V/Z/A ungeklärt; Artverteilung §D.2 | vollständige Kreuzzuordnung freigeben · Status NULL lassen |
| **CD-D8** | `visit_occurrence_id`/`visit_detail_id` jetzt oder später | Ziel: 1 Visit-, 1 Detail-Zeile; 69,7 % der Zeilen im VISIT-Umfang | NULL lassen · VISIT-Batch vorher · Sample-Kette zuerst |
| **CD-D9** | `condition_type_concept_id` (eigene Freigabe, nicht vom VISIT erben) | — | eigenes Type-Concept freigeben · NULL |
| **CD-D10** | ID-Vergabe und Load-Verfahren für 15,3 Mio. Zeilen | 0 Constraints in der Quelle; Idempotenzregel „existierende ID = Konflikt" | determinische Hash-/Sequenz-Entscheidung + Batch-Gate nötig |
| **CD-D11** | Bedeutung von `zuord`, `diagnosistype`, `sekdiagnoseid`, `lokalisation`, `nostatistics`, `medklassifikation` (14076/14077) | Werte gemessen, kein Wörterbuch gefunden (u. a. 0 Treffer in `catalogdef`) | fachlich klären vor jeder Nutzung |
| **CD-D12** | Dolch/Stern-Codes (22.827 `*`-, 20.466 `-`-Codes im Master; 5.567 Zeilen ohne Vokabular-Treffer) | 5.520 dieser Zeilen treffen nach exaktem Entfernen von `*`/`-` | exakteStrip-Regel freigeben · unmapped lassen |

---

## G. Was diese Analyse **nicht** ergeben hat

* Keine Freigabe und kein Reviewer: kein Concept, keine Auswahl- oder Datierungsregel ist entschieden.
* Kein Transformer, kein Loader, keine Mapping-Datei, keine Contract- oder Testdatei wurde angelegt oder
  verändert (`git status` weiterhin ohne Codeänderungen aus dieser Analyse; es existiert nur diese
  Dokumentdatei neu). *Ergänzung 21.12.2026, Phase 2:* auch danach gibt es keinen Transformer, keinen
  Loader und keine Mapping-Datei; ergänzt wurden ausschließlich Read-only-Messwerkzeug
  (`extract/condition_occurrence_postgres_extract.py`, `shared/condition_mapping_analysis.py`,
  `reporting/condition_report.py`, `run_condition_occurrence_readiness.py`), seine Offline-Tests und
  das Entscheidungsdossier `docs/condition_concept_approval_record.md`.
* Keine Patientendaten exportiert; alle Zahlen sind Aggregate oder Klassifikations-Metadaten
  (Wörterbücher, Katalogversionen, ICD-Codeformen).
* Kein Schreibzugriff: jede Abfrage lief in einer `READ ONLY`-Transaktion; Zielzähler unverändert
  (`care_site` 9.838, `visit_occurrence` 1, `visit_detail` 1, `person` 1.640.270,
  `condition_occurrence` 0, `location` 0).
* Nicht geleistet: die ID- und Batch-Entscheidung (CD-D10) ist offen, und `condition_occurrence` ist
  ohne geladene Elternbesuche nicht skalierbar beladbar.

**Nächster Schritt (ausgeführt am 21.12.2026, Phase 2):** das dedizierte read-only
`run_condition_occurrence_readiness.py` liefert die Kennzahlen D.1–D.3 wiederholbar als
Aggregatbericht (`--scope population` klassenweise in der Datenbank, `--scope sample` je Einzelfall
mit Einzelcode-Auflösung über `ConceptMapper`), und `docs/condition_concept_approval_record.md`
dokumentiert CD-D1 … CD-D12 mit Evidenz, Optionen, Empfehlung und Auswirkung. Beides ohne jede
Freigabe: das Gate meldet weiterhin `activatable: False`. Erst nach Freigaben — Transform,
Validierung, Loader und Tests.
