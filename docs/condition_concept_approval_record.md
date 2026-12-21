# CONDITION_OCCURRENCE — Entscheidungsdossier CD-D1 … CD-D12

**Stand: 21.12.2026. Dieses Dokument ist nicht freigegeben und nicht unterschrieben.**
Es enthält **keinen** Reviewer, **kein** Review-Datum und **keine** Freigabe. Kein Concept, keine
Auswahl-, Datierungs- oder ID-Regel ist hier entschieden. Eine Empfehlung in Abschnitt 5 ist eine
Empfehlung an die fachliche Entscheidungsträgerin, niemals eine Genehmigung.

| Feld | Wert |
| --- | --- |
| Gegenstand | Auswahl, Datierung, Mapping und Ladeweg für `dev_omop.condition_occurrence` |
| Quelle | `ORBIS.diagnosen` → `ORBIS.fall_diagnosen` → `ORBIS.fall_diag_arten` (+ `diagnosetyp`, `diagnoseart`) |
| Ziel | `dev_omop.condition_occurrence` (installierte 16 Spalten, **0 Zeilen**) |
| Entscheidungsstand | **CD-D1 … CD-D12 offen**; §8 legt zwölf bestätigbare Einzelregeln vor, §10 sammelt die Einzelbestätigungen; `approval.status` existiert noch nicht (keine Mapping-Datei) |
| Reviewer | **nicht gesetzt** — nur eine benannte fachliche Entscheidungsträgerin darf Abschnitt 6 ausfüllen |
| Datenstand | 21.12.2026, alle Zahlen read-only Aggregate (`SET TRANSACTION READ ONLY`) |

---

## 1. Veranlassung und Abgrenzung

Phase 1 (`docs/condition_occurrence_source_analysis.md`) hat die Quellenkette nachgewiesen und die
offenen Punkte CD-D1 … CD-D12 benannt. Phase 2 liefert das Wiederholbare Messwerkzeug und dieses
Entscheidungsdossier — **bewusst ohne** Transformer, Validierung, Loader, Contract,
`mappings/condition_occurrence_mapping.json` und ohne jede Freigabe.

Phase 2 hat geleistet (verifiziert, 21.12.2026):

| Artefakt | Zweck | Verifikation |
| --- | --- | --- |
| `extract/condition_occurrence_postgres_extract.py` | read-only Extraktion der Kette, Personen-Auswahl, Wortbücher, Populations-Aggregate | `require_source_tables`, Personendecke 100, Zeilengrenzen werfen fail-loud |
| `shared/condition_mapping_analysis.py` | Code-Zustände je `(diagnr, diagtypid)` über `ConceptMapper`, `LocalMappingRegistry`, Approval-Gate | 12 Zustände, `targets_applied: 0`, `auto_selection_performed: false` |
| `reporting/condition_report.py` | DQ-Kennzahlen aus den Frames (Duplikate, Haupt/Neben, Storno, Datumsklassen, Referenzen) | reine pandas-Funktionen, keine DB |
| `run_condition_occurrence_readiness.py` | der wiederholbare Aggregatbericht | gegen `orbis`/`dev_omop` gelaufen, siehe §3 |
| `tests/synthetic_condition_db.py`, `tests/test_condition_readiness.py` | 34 synthetische Offline-Tests (In-Memory-SQLite) | bestanden, ohne `.env`, ohne Netzwerk |
| `tests/condition_rule_examples.py`, `tests/test_condition_rule_demonstration.py` | **Phase 2.1:** die zwölf empfohlenen Regeln als ausführbarer Nachweis (§9) | 34 weitere Tests, **527 passed, 11 skipped** |
| Anhang §11 | die read-only Abfragen zu §2.4 … §2.8 | wiederholbar, alle in `SET TRANSACTION READ ONLY` |

Ganzes Testensemble nach Phase 2.1: `python -m pytest tests` → **527 passed, 11 skipped**
(vorher 493 + 11); `python -m unittest discover -s tests` → identische Zahl an Tests, `OK`.

Befehle (read-only, aus dem Repo-Root):

```powershell
python run_condition_occurrence_readiness.py --scope sample --person-limit 15 `
  --report-json data\output\condition_readiness_sample.json
python run_condition_occurrence_readiness.py --scope population `
  --report-json data\output\condition_readiness_population.json
```

Der Runner hat keinen `--execute`, keine Autorisierung und keine Record-ID: er **kann** nicht
schreiben. `--person-limit` ist hart auf 100 Personen begrenzt (`validate_person_limit`), die
Einzelcode-Auflösung ist zusätzlich durch `--max-resolved-codes` (Default 200) gedeckelt und prüft
**vor** dem ersten Vokabular-Leszugriff.

---

## 2. Messgrundlage (Verifikation, keine Bewertung)

Alle Zahlen dieses Abschnitts sind read-only Aggregate vom 21.12.2026 (`SET TRANSACTION READ ONLY`),
ohne personenbezogene Werte. §2.1 und §2.2 kommen aus `run_condition_occurrence_readiness.py`, §2.3 bis
§2.8 aus den im **Anhang §11** dokumentierten Abfragen; §2.8 wendet die Regeln aus §8 auf eine
100-Personen-Auswahl an.

### 2.1 Population — `--scope population` (21.12.2026)

| Kennzahl | Wert | Anteil |
| --- | --- | --- |
| `fall_diagnosen`-Zeilen | 15.292.756 | — |
| Fälle mit Diagnosen | 4.231.510 | — |
| `(diagnr, diagtypid)`-Paare in den Daten | **173.889** | ×13,3 gegenüber den **13.049** in Fällen benutzten Codes (§2.6); der Master trägt 16.787 Codes |
| Zeilen mit gültigem ICD10GM-Condition-Concept | 12.830.255 | 83,90 % |
| Zeilen mit eindeutigem Standard-Ziel (`Maps to`, Condition, genau 1) | 12.196.663 | 79,75 % |
| Zeilen mit **mehrdeutigem** Standard-Ziel | 373.544 | 2,44 % |
| Zeilen ohne `Maps to` | 260.048 | 1,70 % |
| Zeilen, deren Code **nur außerhalb** der Condition-Domain existiert | 2.332.305 | 15,25 % |
| Zeilen mit nur verworfenem Condition-Concept (`invalid_reason`) | 124.629 | 0,81 % |
| Zeilen, deren Code im Vokabular fehlt | 5.567 | 0,036 % |
| Zeilen mit `*`- oder `-`-Code | 5.563 | 0,036 % |
| `fall_diag_arten`-Zeilen | 32.954.372 | — |
| … davon storniert (`stornoartid IS NOT NULL`) | 3.283.971 | 9,97 % |
| … aktiv mit `hauptneben = 'H'` / `'N'` | 9.553.106 / 20.117.295 | 28,98 % / 61,05 % |
| … mit `feststdatum` vor 1900 / jenseits 1-Jahres-Horizont | 1 / 21 | ≈ 0 % |
| … ohne `fall`-Treffer für `fallid_trans` | 0 Zeilen mit NULL, aber 3,88 % ohne Treffer (§ Phase 1 D.3) | — |
| Diagnosen-Zeilen ohne `fall`-Zeile (`fallid` nicht in `fall`) | 513.710 | 3,36 % |
| Diagnosen-Zeilen mit `persnr` in Ziel-`person` | 14.777.556 | 96,63 % |
| Diagnosen-Zeilen mit `persnr`, aber Person fehlt im Ziel | 1.490 | 0,01 % |
| Diagnosen-Zeilen, deren Fall im Ziel-`visit_occurrence` existiert | **6** | ≈ 0 % |
| Diagnosen-Zeilen im VISIT-Klassifikationsumfang (`fallstatus` 1/11, nicht storniert) | 14.782.751 | 96,66 % |
| Diagnosen-Zeilen in abgeschlossenen Fällen (`falltyp = 2`) | 10.803.231 | 70,64 % |

Die Populationstabelle reproduziert die Phase-1-Werte (83,90 / 79,75 / 2,44 / 1,70 / 15,25 %) auf die
Zeile genau; sie ist damit die wiederholbare Basis für CD-D4 … CD-D6.

### 2.2 Stichprobe — `--scope sample --person-limit 15` (21.12.2026)

15 Personen → 99 Fälle, 319 Diagnosen-Zeilen, 238 `(Code, Version)`-Paare, 160 Codes,
24 verschiedene Katalogversionen, 712 Klassifizierungs-Zeilen.

| Kennzahl | Wert |
| --- | --- |
| Paare mit eindeutigem Standard-Ziel | 280 von 319 Zeilen (**87,77 %**) |
| mehrdeutige Standard-Ziele | 9 Zeilen (2,82 %) — **kein Ziel ausgewählt** |
| Ziel außerhalb Condition-Domain | 29 Zeilen |
| verworfener Quellcode | 1 Zeile |
| Code fehlt / kein `Maps to` | 0 Zeilen in dieser Stichprobe |
| Haupt/Neben aktiv | `H` 192, `N` 520 (zusätzlich `H`-Zeilen in stornierten Sätzen) |
| Fälle mit genau einer aktiven H-Zeile | 46 von 86 diagnosenführenden Fällen |
| Fälle mit mehreren aktiven H-Zeilen | **35** (max. 9 je Fall) |
| Fälle ohne aktive H-Zeile | 5 |
| Storno-Anteil | 90 von 712 (12,64 %) |
| `verdacht` besetzt | 95 Zeilen: `G` 85, `V` 4, `Z` 3, `A` 3 |
| `feststdatum` | 712 von 712 plausibel, Spanne 10.01.2004 – 07.10.2026 |
| Orga-Einheit in Ziel-`care_site` | 697 von 697 (100 %) |
| Fälle mit Person im Ziel | 94 von 99 (5 fehlen = **5,05 %**) |
| Fälle mit Visit im Ziel | **0 von 99** |
| Falltypen | 1 → 66, 2 → 22, 3 → 11 |
| Klassifizierungen je Diagnose | Ø 2,25, max. 11; 181 von 316 Diagnosen mehrfach klassifiziert |

**Auswahlverzerrung, festgehalten:** die Stichprobe nimmt die kleinsten `persnr` (historische
Altfälle). Ihre Person-Lücke ist 5,05 % gegenüber 0,01 % in der Population, und ihr Anteil
abgeschlossener Fälle ist 22 %. CD-Entscheidungen dürfen nicht auf dieser Stichprobe entscheiden,
sondern auf §2.1; die Stichprobe ist für die Einzelcode- und Form-Checks.

### 2.3 Nebenbefunde aus den Spaltentypen (für CD-D7 und CD-D11)

| Feld | Typ | Messung (Population) |
| --- | --- | --- |
| `fall_diag_arten.fremddiagid` | `character varying` | in 32.954.200 von 32.954.372 Zeilen **gefüllt** — kein „externer Code, falls vorhanden", sondern Dauerfüllung |
| `fall_diag_arten.fallid_trans` | `integer` | **niemals** NULL; 3,88 % der Werte treffen nicht auf `fall` |
| `fall_diag_arten.diacosid` | `integer` | ≠ 0 in 8.812.741 Zeilen (26,74 %) |
| `fall_diag_arten.gueltig_bis` | `timestamp` | nur in 2.005 Zeilen gesetzt (0,006 %) |
| `fall_diag_arten.diagnosistype` | `integer` | 12 verschiedene Werte, Top: 152381 (12,78 Mio), 152386 (9,77 Mio), 152384 (5,12 Mio) |
| `fall_diag_arten.oebeneid` | `integer` | NULL in 440.643 Zeilen (1,34 %) |
| `fall_diag_arten.sortnr` | `integer` | **in keiner Zeile** gesetzt |
| `fall_diag_arten.verdacht` | `character(1)` | NULL 28.830.736; `G` 3.604.200; `V` 283.312; `Z` 148.210; `A` 87.914 |
| `fall_diag_arten.todesursache` | `character varying` | nur in 971 Zeilen gefüllt |
| `fall_diagnosen.zuord` | `integer` | 100 % gefüllt, 33 Werte, Top: 2 (5,83 Mio), 1 (4,56 Mio), 3 (2,61 Mio), 0 (1,08 Mio) |
| `fall_diagnosen.sekdiagnoseid` | `integer` | gefüllt in 1.255.696 Zeilen (8,21 %) |
| `fall_diagnosen.hauskatalog` | `character(1)` | unterscheidet sich von `'N'` in nur 25 Zeilen |
| `fall_diagnosen.nostatistics` | `integer` | 100 % gefüllt, **ein einziger** Wert — ohne Information |

### 2.4 Aktiv-Auswahl und Code-Klassen (21.12.2026)

Bezogen auf die **Klassifizierungszeilen** (`fall_diag_arten`, 32.954.372) — nicht auf die
Diagnosen-Zeilen aus §2.1. CD-D1 ist hier die Voraussetzung: gerechnet wurde die empfohlene Auswahl
„alle nicht stornierten Zeilen".

| Klasse der aktiven Zeilen | Zeilen | Anteil |
| --- | --- | --- |
| aktive Zeilen insgesamt (`stornoartid IS NULL`) | 29.670.401 | 90,03 % der Klassifizierungen |
| … mit **genau einem** Standard-Ziel | 23.393.588 | **78,84 %** |
| … mit **mehrdeutigem** Standard-Ziel | 677.936 | 2,28 % |
| … mit gültigem Condition-Concept, aber **ohne** `Maps to` | 522.462 | 1,76 % |
| … deren `Maps to`-Ziele alle ungültig sind | **0** | 0,00 % |
| … ohne gültiges Condition-Concept (domänenfremd/verworfen/fehlend) | 5.076.415 | 17,11 % |
| Summe der Klassen | 29.670.401 | Rest 0 |
| stornierte Zeilen (nicht geladen) | 3.283.971 | 9,97 % |

### 2.5 Storno, Hauptdiagnosen, Datierungsfenster (21.12.2026)

**Diagnosearten** (`diagartid`, 12 in den Daten benutzt, 13 im Wörterbuch; Art 9
„Fachabteilung Behandlungsdiagnose" nur 2 Zeilen). „aktiv" = `stornoartid IS NULL`:

| Art | Name | Zeilen | aktiv | storniert | aktiv `H` | aktiv `N` | aktiv ohne `H`/`N` | aktiv mit Verdacht |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | Fachabteilung Entlassdiagnose | 12.778.816 | 11.387.781 | 1.391.035 | 2.254.277 | 9.133.504 | 0 | 4 |
| 5 | Entlassdiagnose | 9.772.140 | 8.862.326 | 909.814 | 1.582.803 | 7.279.523 | 0 | 3 |
| 10 | Behandlungsdiagnose | 5.120.053 | 4.806.611 | 313.442 | 2.952.793 | 1.853.818 | 0 | **3.854.990** |
| 2 | Aufnahmediagnose | 3.082.310 | 2.881.887 | 200.423 | 1.817.517 | 1.064.370 | 0 | 38 |
| 7 | Postoperativ | 1.441.048 | 1.033.579 | 407.469 | 654.440 | 379.139 | 0 | 70.366 |
| 12 | Abrechnungsdiagnose | 351.407 | 326.192 | 25.215 | 33.851 | 292.341 | 0 | 0 |
| 1 | Einweisungsdiagnose | 301.046 | 281.697 | 19.349 | 211.561 | 70.136 | 0 | 57.228 |
| 3 | Fachabteilung Aufnahmediagnose | 73.591 | 60.798 | 12.793 | 35.742 | 25.056 | 0 | 0 |
| 8 | ASCO-Diagnose | 21.425 | 20.258 | 1.167 | 2.212 | 18.046 | 0 | 0 |
| 6 | Präoperativ | 12.522 | 9.261 | 3.261 | 7.904 | 1.357 | 0 | 3 |
| 11 | DRG-Diagnose | 12 | 10 | 2 | 5 | 5 | 0 | 0 |
| 9 | Fachabteilung Behandlungsdiagnose | 2 | 1 | 1 | 1 | 0 | 0 | 0 |
| **Summe** | — | **32.954.372** | **29.670.401** | **3.283.971** | **9.553.106** | **20.117.295** | **0** | 3.982.632 |

* Gegenprobe: die Spaltensummen reproduzieren §2.1 exakt (aktiv 29.670.401, `H` 9.553.106,
  `N` 20.117.295) — die Art-Tabelle ist also auf derselben Teilmenge gemessen.
* `hauptneben` ist in **jeder** aktiven Zeile `H` oder `N`; ein fehlender Marker ist kein Thema.
* **96,8 % aller aktiven Verdachtszeilen** (3.854.990 von 3.982.632) hängen an Art 10
  (Behandlungsdiagnose), dazu Art 7 mit 70.366 und Art 1 mit 57.228 — „Verdacht" ist praktisch ein
  Merkmal einer einzigen Art.
* Umfangsvarianten für CD-D1 (aktive Zeilen): Art 5 + 12 → **9.188.518** · Art 4 + 5 + 12 →
  **20.576.299** · alle aktiven Arten → **29.670.401**.
* Stornoarten: **27** verschiedene Werte in zwei Familien (kleine Zahlen und 1000er-Bereich); meist:
  30 (1.990.343) und 1 (600.809). Die Werte sind nicht erklärt (CD-D11).

**Mehrfache Hauptdiagnosen** (Fälle mit ≥1 aktiven `H`-Zeile: 4.198.883):

| aktive `H`-Zeilen je Fall | Fälle | Tie-Break über Art 5 löst | über Art 4 löst | über Art 12 löst |
| --- | --- | --- | --- | --- |
| genau 1 | 2.140.970 | — | — | — |
| 2 | 341.130 | zusammen **1.579.564** | zusammen **1.187.907** | zusammen **33.812** |
| 3 | 850.338 | verbleiben **2.617.718 Fälle (62,3 %)** ohne Art-5-Haupt | verbleiben 2.618.080 | verbleiben 4.165.071 |
| 4–9 | 852.276 | „mehrere H, aber nur ein `feststdatum`" nur **133.240** Fälle | — | — |
| ≥10 (max. 75) | 14.169 | — | — | — |

Beiläufig: Ø 4,78 Neben-Diagnosen je Fall (max. 641); 2.158.902 Fälle haben keine Neben-Diagnose.

**Datierungsfenster** (nur abgeschlossene Fälle, 26.515.432 aktive Zeilen mit `feststdatum`):
innerhalb `[aufndat, entldat]` **26.187.046 (98,76 %)** · vor Aufnahme 158.320 · nach Entlassung
170.066. Ein Fenster lässt also 1,24 % der Zeilen offen, die ein Datum haben — es entscheidet, was mit
denen passiert, und biegen darf sie niemand.

### 2.6 Katalogversionen, Mehrdeutigkeitsform, Kapitel (21.12.2026)

**Benutzte Versionen:** 24 von 30; id 21 = „ICD 10 Version 2004" … id 38 = „ICD 10 Version 2021",
id 39 = „ICD-10-GM Version 2022 (BfArM)" … id 43 = „… 2026 (BfArM)"; dazu die Altlasten id 10
(„ICD-10.Vers 1.3", 5 Zeilen) und id 20 („ICD-10 Vers 2.0 SGB-V", 6 Zeilen).

| Befund | Wert |
| --- | --- |
| `(diagnr, diagtypid)`-Paare in den Daten | 173.889 |
| **tatsächlich in Fällen benutzte** Codes | **13.049** (die 16.787 aus Phase 1 sind Master-Codes) |
| Zeilen in Versionen ≤ 2021 (id ≤ 38) | 11.044.529 (**72,22 %**) |
| Zeilen in Version 43 (= 2026, installiert) | 831.649 (5,44 %) |
| Anteil eindeutiges Ziel je Version (≥ 100k Zeilen) | **74,52 % (id 38) … 82,18 % (id 23)** |
| domänenfremder Anteil id 37–39 gegenüber id 23 | 19,5 / 21,6 / 21,0 % gegenüber 11,0 % |
| **nur verworfene (`invalid`) Condition-Concepts** | 124.629 Zeilen — **zu 100 % in Versionen ≤ 2021**, in id 39–43 exakt 0 |
| Codes in genau 1 Version | 1.183 |
| Codes in 2–5 / 6–15 / > 15 Versionen | 2.278 / 2.972 / **6.616** (max. 24 Versionen) |

**Form der Mehrdeutigkeit:** 2 Ziele in **363.012** Zeilen (97,18 % der mehrdeutigen), 3 Ziele in
10.522, 4 Ziele in 10. Nach Kapitel (Zeilen): E 92.809 · M 71.919 · S 59.783 · T 31.532 · Z 25.411 ·
J 23.783 · G 11.412 · L 10.490 · O 10.070.

**domänenfremde Zeilen nach Kapitel:** Z **2.147.902 (92,09 %)** · R 122.715 · T 30.112 · O 15.622 ·
H 5.927 · U 5.551 · P 2.927 · N 375 · D 338 · F 323 · A 246 · E 81. Verschiedene Codes je Klasse:
eindeutiges Ziel 10.619 · domänenfremd 637 · mehrdeutig 1.195 · ohne `Maps to` 36 · nur verworfen 119
· Code fehlt 443.

### 2.7 Status-, Type- und ID-Seite (21.12.2026)

| Befund | Wert |
| --- | --- |
| installierte `Condition Status`-Concepts | **22**, alle `standard_concept = 'S'`, alle gültig bis 31.12.2099 |
| `vocabulary.vocabulary_version` von `Condition Status` | **NULL** — das Wörterbuch trägt keine Versionszeichenkette |
| installierte `Type Concept`-Concepts | 81, Version `Type Concept 20260202` |
| `Visit` / `SNOMED` / `ICD10GM` | 20 (`Visit 20211216`) / 1.106.309 (`2026-02-01 …`) / 17.490 (`ICD10GM 2026`) |
| beobachtete Kombinationen `diagartid × hauptneben × verdacht` | **62** (7 mit ≥ 1 Mio Zeilen, 20 mit < 100) |
| größte Kombination | Art 4 · `N` · kein Verdacht = 10.174.099 Zeilen |
| `falldiagartid` | **in allen 32.954.372 Zeilen eindeutig**, min 10.023, max **39.238.164** |
| `falldiagnosenid` | in allen 15.292.756 Zeilen eindeutig, min 10.000, max 15.491.304 |
| Zeilen ohne Eltern-Zeiger | **0** |
| Ziel-ID-Präzedenzfälle | `person` 1.001…2.682.883 · `care_site` 10.030…40.932 · `visit_occurrence` 6350 · `visit_detail` 10518 · `condition_occurrence` leer |

Der Maximalwert 39.238.164 liegt **unter** der signierten 32-Bit-Grenze 2.147.483.647 — eine
Identitätsübernahme ist damit ohne ID-Werkzeug möglich.

### 2.8 100-Personen-Batch unter den empfohlenen Regeln (21.12.2026)

100 Personen (Obergrenze), 889 Fälle, 9.200 aktive Klassifizierungszeilen, 9.200 verschiedene
`falldiagartid`:

| Kennzahl | Wert |
| --- | --- |
| Zeilen mit eindeutigem Ziel | 7.301 (**79,36 %**) |
| mehrdeutige Zeilen | 405 (4,40 %) |
| Zeilen ohne ladbares Condition-Concept | 1.494 (16,24 %) |
| Zeilen mit Person im Ziel | 9.193 (99,92 %) |
| Zeilen mit Eltern-Visit im Ziel | **0** |
| Zeilen in abgeschlossenen Fällen | 7.994 (86,89 %) |
| **Zeilen, die alle empfohlenen Regeln bestehen** (eindeutiges Ziel + Person im Ziel + `feststdatum` im Fallfenster) | **6.155 (66,90 %)** |

**Warum 7.301 eindeutige Zeilen nicht 6.155 ergeben** (dieselbe Menge, aufgeschlüsselt):

| Grund | Zeilen |
| --- | --- |
| Regel vollständig erfüllt | 6.155 |
| `feststdatum` **nach** Entlassung | 103 |
| `feststdatum` **vor** Aufnahme | 24 |
| Person fehlt im Ziel | 4 |
| Fall ohne Entlassdatum — Fenster nicht prüfbar (`entldat IS NULL`) | 1.015 (als Rest gemessen) |
| `feststdatum` fehlt | **0** |
| Summe | **7.301** |

Die 1.015 Zeilen sind keine Mapping-Verluste, sondern der Preis der Fensterregel für offene Fälle:
13,9 % der eindeutig auflösbaren Zeilen dieser Stichprobe gehören zu Fällen ohne Entlassdatum. CD-D3
muss deshalb sagen, was mit dem Fenster bei offenen Fällen passiert (nur untere Schranke prüfen oder
gar kein Fenster prüfen).

---

## 3. Was der Mapping-Engine-Lauf gezeigt hat (und was nicht)

Der Runner nutzt ausschließlich die vorhandenen Bausteine: `VocabularyRepository`, `ConceptLookup`,
`ConceptMapper.resolve(vocabulary_id='ICD10GM', concept_code=…, target_domain='Condition')`,
`LocalMappingRegistry` und `ConceptLookup`-Version über die installierte `vocabulary`-Tabelle
(`ICD10GM 2026`). Er **meldet** nur Zustände; in keinem Modus wird ein Concept in eine Zielspalte
geschrieben (`concepts_applied: 0`, `targets_applied: 0`, `auto_selection_performed: false`).

Das Approval-Gate meldet für den Auslieferungszustand:

```
mapping_file_present = False, configured = 0, approved = 0, pending = 0, activatable = False
blockers = condition_concept_id:approved_mapping_missing
           condition_concept_id:no_reviewed_mapping_records
           condition_concept_id:decision_open(CD-D4, CD-D5, CD-D6)
           condition_status_concept_id:decision_open(CD-D1, CD-D2, CD-D7)
           condition_type_concept_id:decision_open(CD-D9)
           condition_occurrence_mapping.json:mapping_file_missing
           condition_vocabulary_version_not_installed   (nur ohne Verbindung)
```

**Nicht geleistet:** der Engine-Lauf kann keine fachliche Auswahl treffen. Die 9 mehrdeutigen Paare
der Stichprobe bleiben unentschieden, weil das die Repo-Regel ist (kein Votieren nach
Concept-Name, Domain oder Reihenfolge). Ebenso ersetzt `--scope population` nicht die
Einzelfallprüfung eines Codes: er zählt Klassen, nicht Codes.

**Operativer Befund (begrenzt die Nutzbarkeit, nicht die Korrektheit):** jeder einzelne
Vokabular-Leszugriff kostet gegen `dev_omop` ca. **0,6 – 1,3 s** (gemessen: `get_vocabulary_version`
1,31 s; `lookup_by_code` 0,57 s; `get_relationships` 1,25 s; `lookup_by_ids` 1,22 s;
`ConceptMapper.resolve` je Code ≈ 3 s). Eine Einzelcode-Auflösung von 1.143 Codes (die 100 Personen
der Obergrenze) dauert damit ≈ 57 Minuten; 16.787 Codes (Population) wären ≈ 14 Stunden. Deshalb ist
die Einzelcode-Auflösung gekappt und die Populationsvariante rechnet klassenweise in der Datenbank.

---

## 4. Spaltenpaare, die von den Entscheidungen abhängen

| Zielspalte | Quelle | Status | hängt an |
| --- | --- | --- | --- |
| `condition_occurrence_id` | kein natürlicher Schlüssel | **offen** | CD-D10 |
| `person_id` | `fall.persnr` | technisch nachgewiesen | CD-D8 (Reihenfolge) |
| `condition_concept_id` | `Maps to` auf `(diagnr, diagtypid)` | **offen** | CD-D4, CD-D5, CD-D6 |
| `condition_source_value` | `diagnr` + Versionskennzeichen | Vorschlag vorhanden | CD-D6 |
| `condition_source_concept_id` | gefundenes ICD10GM-Concept | Vorschlag vorhanden | CD-D4 |
| `condition_status_concept_id` | `diagartid` × `hauptneben` × `verdacht` | **offen** | CD-D1, CD-D2, CD-D7 |
| `condition_type_concept_id` | eigene Freigabe nötig | **offen** | CD-D9 |
| `condition_start_date` | `feststdatum` oder `fall.aufndat` | **offen** | CD-D3 |
| `condition_end_date` | kein Feld | **—** | nicht befüllbar |
| `visit_occurrence_id` | `fallid` | Ziel hat 1 Zeile | CD-D8 |
| `visit_detail_id` | `oebeneid` | Detailbestand 1 Zeile | CD-D8 |
| `provider_id` | `arzt`/`mitarbeiter` leer | **—** | nicht erzielbar |

(„Vorschlag vorhanden“ ist Phase-1-Dokumentation, keine Freigabe.)

---

## 5. CD-D1 … CD-D12 — Evidenz, Optionen, Empfehlung, Auswirkung

Jeder Punkt ist **offen**. Die Empfehlung ist ein Vorschlag an die Entscheidungsträgerin und ändert
an der Konfiguration nichts. Die **bestätigbare Fassung** jeder Empfehlung steht in **§8**, der
ausführbare Nachweis in **§9**, die Ankreuztabelle in **§10**.

### CD-D1 — Welcher Satz Zeilen ist überhaupt eine Diagnose?
*Evidenz (§2.4, §2.5):* 12 `diagartid`-Arten mit Volumina und Storno-Anteilen je Art; 9,97 % aller
Klassifizierungszeilen storniert (3.283.971); 30,3 % der Zeilen außerhalb des VISIT-Umfangs;
27 unklare Stornoarten (§2.5).
*Optionen:* (a) nur Abrechnungs-/Entlassdiagnosen · (b) alle aktiven Arten · (c) alle inkl. Storno mit
Kennzeichnung.
*Empfehlung:* (b) als Ausgangspunkt, mit dokumentierter Begründung je Art; (a) verwirft
Behandlungsdiagnosen, (c) lädt Known-Bad-Daten.
*Auswirkung:* bestimmt die Zielzahl vollständig — (b) ≈ 29,7 Mio statt 32,95 Mio Zeilen; (a) läge im
einigen-Mio-Bereich. Jede Wahl ändert auch CD-D2 und CD-D7, weil beide auf derselben Teilmenge
zählen.

### CD-D2 — Haupt-/Nebendiagnose, wenn `hauptneben` nicht fall-eindeutig ist
*Evidenz (§2.5):* 4.198.883 Fälle mit mindestens einer aktiven `H`-Zeile; davon haben **2.140.970**
genau eine, **2.057.913** haben mehrere (2× 341.130, 3× 850.338, 4–9× 852.276, ≥10× 14.169,
max. 75). Tie-Break-Versuche: Art 5 entscheidet 1.579.564 Fälle und lässt **2.617.718 Fälle (62,3 %)**
ohne Art-5-Haupt; Art 4 entscheidet 1.187.907; Art 12 entscheidet 33.812; „mehrere `H`, aber nur ein
`feststdatum`" trifft nur 133.240 Fälle. `sortnr` ist in keiner Zeile gefüllt. `hauptneben` ist in
jeder aktiven Zeile `H` oder `N`.
*Optionen:* (a) H + Art 5 · (b) H + Art 4 · (c) H + Art 12 · (d) alle H als Primär · (e) keine
Primär-/Sekundär-Unterscheidung.
*Empfehlung:* (e) für den ersten Load (keine Rangfolge erfinden, die die Quelle nicht hergibt). Kein
einziges Tie-Break-Feld entscheidet auch nur die Hälfte der betroffenen Fälle, und (a) würde für
62,3 % der Mehrfach-Fälle stillschweigend auf etwas anderes fallen müssen. Braucht die Auswertung
Primärdiagnosen, ist (a) mit ausdrücklich erklärter Restmenge nachzulegen.
*Auswirkung:* (a)–(c) entscheiden, welche Zeile den Status „Primary Diagnosis" erhält und verwerfen
bzw. übergehen Zeilen in 2,06 Mio Fällen; (d)/(e) vermeiden einen nicht reproduzierbaren Schnitt.

### CD-D3 — Datierung
*Evidenz (§2.5, §2.8):* `feststdatum` in **100 %** der Zeilen; in abgeschlossenen Fällen liegen
26.187.046 von 26.515.432 Zeilen (**98,76 %**) innerhalb `[aufndat, entldat]`, 158.320 davor und
170.066 danach. Spanne bis Jahr 4000, 24 Werte in der Zukunft, 1 Wert < 1900, 21 jenseits eines Jahres;
15,9 % identisch mit `fall.aufndat`; `gueltig_bis` nur in 0,006 %. In der 100-Personen-Stichprobe
gehören **1.015 von 7.301** eindeutig auflösbaren Zeilen (**13,9 %**) zu Fällen **ohne Entlassdatum** —
für sie ist das Fenster gar nicht prüfbar.
*Optionen:* (a) `feststdatum` mit Fenster · (b) `fall.aufndat` · (c) beide mit Priorität.
*Empfehlung:* (a) mit Fenster **und** einer ausdrücklichen Regel für offene Fälle (nur die untere
Schranke prüfen), Ausreißer werden mit `condition_start_date` NULL und `PENDING_REVIEW` geladen,
**niemals** durch Umbiegen des Datums.
*Auswirkung:* (a) ohne offene-Fall-Regel kostet 13,9 % der sonst ladbaren Zeilen dieser Stichprobe;
mit ihr nur 1,24 % (Population). Bei (b) verliert die Datei das Sachdatum; bei (c) braucht es eine
Prioritätsregel, die CD-D2 berührt.

### CD-D4 — domänenfremde Codes (fast alles Kapitel Z)
*Evidenz (§2.4, §2.6):* auf aktiver Ebene 5.076.415 Zeilen (17,11 %), die kein gültiges
Condition-Concept haben; auf Diagnose-Zeilenebene 2.332.305 (15,25 %), davon **92,09 % Kapitel Z**
(2.147.902), dazu R 122.715 und T 30.112; 637 verschiedene Codes; Stichprobe 29 von 319 Paaren.
*Optionen:* (a) gar nicht laden · (b) nach `OBSERVATION`/`PROCEDURE` verteilen · (c) OMOP-Extension für
Condition beantragen.
*Empfehlung:* (a) für den ersten Load plus vollständige Zählliste der ausgelassenen Zeilen; (b) wäre
eine zweite Domänenentscheidung mit eigenen Concept-Regeln, (c) ist ein externer Prozess.
*Auswirkung:* (a) reduziert den ladbaren Anteil auf 83,90 % und macht CD-D5 überflüssig für diese
Zeilen. (b) würde zwei weitere Pipelines undzwei eigene Freigaben benötigen.

### CD-D5 — `Maps to`-Mehrdeutigkeit und Konzepte ohne `Maps to`
*Evidenz (§2.4, §2.6):* auf aktiver Ebene 677.936 Zeilen (2,28 %) mit >1 Standard-Ziel und 522.462
(1,76 %) mit gültigem Concept aber ohne `Maps to`; **kein** Fall, in dem alle `Maps to`-Ziele
ungültig sind (0 Zeilen). Die Mehrdeutigkeit ist fast immer binär: 2 Ziele in 363.012 von 373.544
Zeilen (97,18 %), 3 Ziele in 10.522, 4 Ziele in 10. Konzentration auf E/M/S/T/Z. Installierte ICD10GM
hat **keine** Standard-Concepts, alle Ziele liegen in SNOMED Condition.
*Optionen:* (a) Concept 0 (`NO MATCHING CONCEPT`) + Status `PENDING_REVIEW` mit erhaltenem
`condition_source_value` · (b) manuelle Auswahlliste je Code · (c) Crosswalk-Dossier je Kapitel.
*Empfehlung:* (a) jetzt, (b) als nachfolgende, dokumentierte Arbeit — genau der Weg, den
VISIT_OCCURRENCE über `mappings/visit_occurrence_mapping.json` gegangen ist.
*Auswirkung:* (a) macht 1.200.398 aktive Zeilen (4,05 %) formal ladbbar, aber inhaltlich ungeklärt;
nichts wird dadurch freigegeben. Ein eigener Concept-Id pro Zweifel ist ausgeschlossen. Da 97 % der
Mehrdeutigkeiten genau zwei Ziele haben, ist eine Auswahlliste je Code machbar — 1.195 verschiedene
Codes sind es auf Diagnose-Ebene.

### CD-D6 — Versionstragweite
*Evidenz (§2.6):* `diagtypid` trägt Katalog **und** ICD-10-GM-Version; benutzt sind 24 von 30 Versionen
(id 21 = „ICD 10 Version 2004" … id 38 = „… 2021", id 39 = „ICD-10-GM Version 2022 (BfArM)" … id 43 =
„… 2026 (BfArM)"); **13.049** Codes sind tatsächlich in Fällen benutzt, in **173.889**
`(Code, Version)`-Paaren; 6.616 Codes stehen in mehr als 15 Versionen (max. 24). 72,22 % der Zeilen
kommen aus Versionen ≤ 2021, nur 5,44 % aus Version 43. Der Anteil eindeutiger Ziele ist über alle
Versionen nahezu gleich (74,52 % – 82,18 %), **aber**: alle 124.629 Zeilen mit nur verworfenem
(`invalid`) Condition-Concept liegen in Versionen ≤ 2021, in 2022–2026 sind es exakt 0. Installiert ist
**nur** `ICD10GM 2026`.
*Optionen:* (a) laden und Versionskennung in `condition_source_value` erhalten · (b)
versionsspezifische Crosswalks nachinstallieren · (c) nur Versionen ≥ 2026 laden.
*Empfehlung:* (a) mit ausdrücklicher Kennzeichnung, dass die Auflösung gegen Version 2026 erfolgt;
(c) wäre inhaltlich am saubersten, würde aber ~72 % der Fälle ausschließen.
*Auswirkung:* (c) reduziert den Bestand um Größenordnungen. (a) akzeptiert eine dokumentierte
Versionsextension — jede Crosswalk-Aussage muss die installierte Version nennen, wie in den VISIT-
Dossiers über `vocabulary_version`.

### CD-D7 — `condition_status_concept_id`
*Evidenz (§2.7):* **22** installierte Condition-Status-Konzepte, alle standard und gültig; ihre
`vocabulary`-Zeile trägt **keine** Versionszeichenkette (NULL) — ein Versionsspin muss also gemessen
und nicht abgelesen werden. In der Quelle gibt es **62** beobachtete Kombinationen
`diagartid × hauptneben × verdacht` (7 mit ≥ 1 Mio Zeilen, 15 mit ≥ 100k, 20 mit < 100); größte
Kombination Art 4 · `N` · kein Verdacht mit 10.174.099 Zeilen. 96,8 % der Verdachtszeilen gehören zu
einer einzigen Art.
*Optionen:* (a) vollständige Kreuzzuordnung `diagartid × hauptneben × verdacht` freigeben ·
(b) Status NULL lassen.
*Empfehlung:* (b) bis eine vollständige, namentlich unterschriebene Zuordnungstabelle über **alle**
in der Quelle beobachteten Kombinationen vorliegt. Teilmengen erzeugen einen Status, der von der
Auswahl in CD-D1 abhängt, und eine Zuordnung, die 96,8 % ihres Volumens in einer Art hat, ist keine
allgemeine Regel.
*Auswirkung:* (a) verlangt 62 geprüfte Zuordnungen (nicht 96 — die Quelle kennt weniger Kombinationen
als das Kreuzprodukt) und erklärt 20 Kleinkombinationen mit; (b) lässt das Feld NULL, was dem
Repo-Muster für nicht freigegebene Termini entspricht.

### CD-D8 — Besuchsbezug jetzt oder später
*Evidenz:* Ziel enthält **1** `visit_occurrence`- und **1** `visit_detail`-Zeile; nur 6 von
15,29 Mio Diagnosen-Zeilen finden einen Elternbesuch im Ziel; in der Stichprobe 0 von 99 Fällen.
*Optionen:* (a) `visit_occurrence_id` NULL lassen · (b) VISIT-Batch vorher laden · (c) kleine
Sample-Kette zuerst.
*Empfehlung:* (b) vor jedem skalierten Load — der Elternbezug ist über `visit_occurrence_id = fallid`
schon festgelegt; (c) für einen End-to-End-Nachweis vorher.
*Auswirkung:* (a) ergibt eine Faktentabelle ohne Besuchsverknüpfung (analytisch wenig wert). (b) hängt
am VISIT_BATCH-Pfad, der noch nicht existiert; die VISIT_OCCURRENCE-Pipeline ist für ihren
freigegebenen Umfang technisch vollständig.

### CD-D9 — `condition_type_concept_id`
*Evidenz (§2.7):* 81 installierte `Type Concept`-Concepts, Version `Type Concept 20260202`; das Feld
braucht eine eigene Freigabe — das VISIT-Type-Concept 32817 darf **nicht** geerbt werden (es beschreibt
einen Besuch, keine Diagnose-Evidenz).
*Optionen:* (a) eigenes Type-Concept freigeben (mit `reviewed_by`, `reviewed_at`, `approved_scope`) ·
(b) NULL.
*Empfehlung:* (a) mit ausdrücklichem Provenienztext „eigene Erfassung aus ORBIS", analog der
VISIT-Entscheidung, aber als eigener Datensatz.
*Auswirkung:* (b) verhindert jede Unterscheidung zwischen Evidenzarten im Ziel; (a) ist eine
Einzelentscheidung und blockiert alles andere nicht.

### CD-D10 — ID-Vergabe und Ladewerkzeug für 15,3 Mio Zeilen
*Evidenz:* kein natürlicher Zielschlüssel; Idempotenzregel der Loader: vorhandene Ziel-ID = Konflikt,
niemals Update; `condition_occurrence` hat die installierte 16-Spalten-Form und 0 Zeilen.
**Neu gemessen (§2.7):** `falldiagartid` ist in allen 32.954.372 Zeilen eindeutig, läuft nur bis
39.238.164 und liegt damit innerhalb der signierten 32-Bit-Grenze; `falldiagnosenid` ist ebenfalls
eindeutig.
*Optionen:* (a) `condition_occurrence_id = falldiagartid` (Identität) · (b) deterministische Hash-ID ·
(c) Sequenz mit separat persistiertem Mapping.
*Empfehlung:* (a). Die vorherige Hash-Empfehlung ist damit **überholt** — die Quelle trägt bereits
einen eindeutigen, 32-Bit-verträglichen Schlüssel, und (b)/(c) führen einen zweiten Zustandsoder
Berechnungsschritt ein, den kein Runner besitzt. Eine Batch-Leitung (`--execute` mit Guard) bleibt
unabhängig davon nötig.
*Auswirkung:* ohne Entscheidung gibt es **keinen** Load. Die Wahl ist nachträglich nur mit
Voll-Neulad des Bestands änderbar und muss deshalb vor CD-D1 … CD-D9 festgelegt werden. Bei (a) ist
die Ziel-id pro Zeile vorhersagbar, was die Idempotenzprüfung einfach macht.

### CD-D11 — Unklare Felder
*Evidenz:* siehe §2.3 — `zuord` (33 Werte, 100 % gefüllt), `diagnosistype` (12 Werte im 152xxx-Bereich,
0 Treffer gegen `catalogdef.catalogid` in Phase 1), `sekdiagnoseid` (8,21 % gefüllt),
`fremddiagid` (Dauerfüllung), `nostatistics` (1 Wert), `lokalisation`, `medklassifikation`
(14076/14077).
*Optionen:* (a) fachlich klären vor jeder Nutzung · (b) Felder dauerhaft ungenutzt lassen.
*Empfehlung:* (a) für `zuord`, `sekdiagnoseid` und `diagnosistype`, weil sie Diagnoseart und
Sekundärbeziehungen tragen könnten; (b) für `nostatistics` (messbar ohne Information).
*Auswirkung:* Nutzung ohne Klärung wäre eine erfundene Semantik; ungenutzte Felder kosten nichts.

### CD-D12 — Dolch-/Stern-Codes
*Evidenz:* 22.827 `*`- und 20.466 `-`-Codes im Master; 5.567 Zeilen ohne Vokabular-Treffer, davon
5.520 mit exakt demselben Code nach Entfernen von `*`/`-`; installierte ICD10GM enthält keine `*`/`-`.
*Optionen:* (a) exakte Strip-Regel freigeben (nur `*`/`-` entfernen, keine weitere Normalisierung) ·
(b) unmapped lassen.
*Empfehlung:* (a) als **eigene, dokumentierte Regel** mit `reviewed_by`, weil der Treffer exakt und
reversibel ist; (b) bestraft eine Darstellungsvariante.
*Auswirkung:* (a) heilt 5.520 Zeilen (0,036 %) und berührt sonst nichts; (b) belässt sie bei
Concept 0.

---

## 6. Signaturblock (bewusst leer)

Dieser Abschnitt darf nur von der fachlichen Entscheidungsträgerin ausgefüllt werden. Ein Agent darf
ihn nicht ausfüllen, nicht ergänzen und keine Identität aus einem anderen Dokument ableiten.

Die **Einzelbestätigung** der zwölf Regeln läuft über **§10** (eine Zeile je CD, inklusive
Änderungstext). §10 füllt diesen Block nicht — erst wenn §10 vollständig gezeichnet ist, wird der
Text hier eingetragen.

| CD | Entscheidung | Entscheidungsträgerin | Datum | Gültigkeit/Umfang |
| --- | --- | --- | --- | --- |
| CD-D1 … CD-D12 | **offen** | — | — | — |

Voraussetzung für Phase 3 (Transform, Validierung, Loader, Tests, Mapping-Datei):
CD-D1 … CD-D9 sind entschieden und unterschrieben, CD-D10 ist technisch festgelegt, und
`mappings/condition_occurrence_mapping.json` entsteht erst dann — mit `approval_status`,
`reviewed_by`, ISO-`reviewed_at`, `provenance` und festgeschriebener Vokabularversion. Eine Empfehlung
dieses Dossiers ist dafür kein Ersatz.

---

## 7. Was Phase 2 nicht getan hat (Nachprüfung 21.12.2026)

* **Keine Freigabe:** kein `approval_status`, kein Reviewer, kein Datum; Approval-Gate meldet
  `activatable: False` mit 12 offenen Entscheidungen.
* **Kein Transform, kein Loader, keine Mapping-Datei:** `transform/`, `load/`, `validation/` und
  `mappings/` enthalten keine CONDITION_OCCURRENCE-Datei; `tests/test_condition_readiness.py` prüft
  genau das (`test_repository_ships_no_condition_mapping_file_yet`).
* **Kein Konzept geschrieben:** alle Pfade melden `concepts_applied: 0`, `targets_applied: 0`,
  `auto_selection_performed: false`; Mehrdeutigkeit wird gemeldet, nie aufgelöst.
* **Kein Schreibzugriff:** jede Abfrage in `read_only_connection` (`SET TRANSACTION READ ONLY`);
  Zielzähler unverändert: `person` 1.640.270, `visit_occurrence` 1, `visit_detail` 1,
  `care_site` 9.838, `condition_occurrence` **0**, `location` 0.
* **Keine personenbezogenen Exporte:** Log und Berichte sind Aggregate; die JSON-Berichte liegen nur
  im gitignorierten `data/output`. Die Logzeilen enthalten nachweislich keine `persnr`, keine
  Fall-Nummern und keine ICD-Codes (Test `test_log_lines_carry_no_identifier_or_source_code`).
* **Kein Commit, kein Push:** `git HEAD` unverändert `e9734a8`, nichts staged.

---

## 8. Entscheidungsvorlage — bestätigbare Einzelregeln

Eine Zeile ist genau dann bestätigt, wenn der **fette Regeltext unverändert** zugesagt wird. Jede
Abweichung ist eine neue Fassung und muss in §10 eingetragen werden. Die Regeltexte sind bewusst so
gefasst, dass sie ohne Rückfrage in eine Mapping-Datei und einen Transformer übersetzbar sind.
**Keine dieser Regeln ist derzeit in Kraft**; §9 zeigt nur, dass sie ausführbar formulierbar sind.

| CD | Zu bestätigende Regel | Gemessene Folge | Wenn nicht bestätigt |
| --- | --- | --- | --- |
| CD-D1 | **„Geladen wird jede aktive Klassifizierung: `fall_diag_arten` mit `stornoartid IS NULL`, über alle zwölf benutzten Diagnosearten. Stornierte Zeilen werden nicht geladen."** | 29.670.401 von 32.954.372 Zeilen (90,03 %); 3.283.971 fallen weg | Art 5+12 = 9.188.518 Zeilen · Art 4+5+12 = 20.576.299 · oder Storno mit Kennzeichnung laden |
| CD-D2 | **„Es wird keine Primär-/Sekundär-Rangfolge gebildet. `hauptneben` wird nicht ausgewählt, keine Zeile wegen mehrerer `H` verworfen; `condition_status_concept_id` bleibt davon unberührt (siehe CD-D7)."** | 9.553.106 aktive `H`-Zeilen bleiben alle erhalten; 2.057.913 Fälle behalten mehrere Hauptdiagnosen | Rangfolge Art 5 (entscheidet 1.579.564 Fälle, lässt 62,3 % unentschieden) · Art 4 (1.187.907) · Art 12 (33.812) |
| CD-D3 | **„`condition_start_date` ist `feststdatum`. Es wird nur die Plausibilitätsgrenze ab 01.01.1900 und gegen den Datenstand geprüft. Bei abgeschlossenem Fall (`entldat` gesetzt) muss das Datum zusätzlich in `[aufndat, entldat]` liegen; bei offenem Fall wird das Fenster nicht geprüft. Trifft keine Regel zu, bleibt `condition_start_date` NULL und die Zeile gilt als `pending_review`. Ein Datum wird nie ersetzt oder gebogen."** | Population: 98,76 % der Zeilen in abgeschlossenen Fällen liegen im Fenster; 328.386 (1,24 %) bekommen NULL. 13,9 % der eindeutig auflösbaren Zeilen der 100-Personen-Stichprobe gehören zu offenen Fällen und bleiben ohne diese Klausel außen vor | Fallaufnahme als Datum (verliert das Sachdatum) · Prioritätsregel `feststdatum` → `aufndat` (berührt CD-D2) |
| CD-D4 | **„Codes ohne gültiges Condition-Concept werden nicht geladen. Die ausgelassene Zahl wird im Ladeprotokoll geführt. Es entsteht keine zweite Pipeline für Observation oder Procedure."** | 5.076.415 aktive Zeilen (17,11 %) entfallen, 92,09 % davon Kapitel Z; 637 verschiedene Codes | Verteilung auf andere Domänen (zwei weitere Freigaben) · Extension-Antrag (externer Prozess) |
| CD-D5 | **„Bei mehrdeutigem Standard-Ziel, fehlendem `Maps to` oder fehlendem Quellcode wird `condition_concept_id = 0` gesetzt; `condition_source_value` bleibt erhalten; die Zeile ist `pending_review`. Es wird nie ein Ziel nach Name, Domain oder Reihenfolge ausgewählt."** | 677.936 mehrdeutige und 522.462 zeilen ohne `Maps to` (zusammen 4,05 % der aktiven Zeilen) gehen mit Concept 0 ins Ziel | Auswahlliste je Code (nachträglich, wie bei VISIT) · Crosswalk-Dossier je Kapitel |
| CD-D6 | **„Aufgelöst wird ausschließlich gegen die installierte Fassung `ICD10GM 2026`. Der Quellcode bleibt im Original in `condition_source_value`, und die Katalogversion wird in eckigen Klammern angehängt: `<code> [<diagtypid>]`. Eine Auflösung gegen eine andere Fassung findet nicht statt."** | 173.889 `(Code, Version)`-Paare, 24 benutzte Versionen; 72,22 % der Zeilen stammen aus Versionen ≤ 2021; eindeutige Ziele je Version 74,52–82,18 % | nur Version 43 laden (72 % Ausschluss) · versionsspezifische Crosswalks installieren |
| CD-D7 | **„`condition_status_concept_id` bleibt NULL. Eine Zuordnung wird erst wirksam, wenn eine namentlich unterschriebene Tabelle über alle in der Quelle beobachteten 62 Kombinationen `diagartid × hauptneben × verdacht` vorliegt; Teilmengen werden nicht angewendet."** | 0 von 32.954.372 Zeilen bekommen heute einen Status; 22 installierte Condition-Status-Konzepte bleiben unbenutzt | vollständige 62er-Tabelle freigeben (dann ist CD-D7 geschlossen) |
| CD-D8 | **„`visit_occurrence_id = fallid` wird erst gefüllt, wenn der VISIT-Batch-Pfad gelaufen ist; bis dahin wird kein skalierter CONDITION-Load gefahren."** | heute finden 6 von 15.292.756 Diagnosen-Zeilen ein Eltern-Visit; in der 100-Personen-Stichprobe 0 von 9.200 Zeilen | Visit-Bezug dauerhaft NULL (analytisch wenig wert) · kleine Sample-Kette vorab |
| CD-D9 | **„`condition_type_concept_id` erhält ein eigenes, für CONDITION freigegebenes Type-Concept (id + `reviewed_by` + ISO-Datum + Geltungsumfang). Das VISIT-Type-Concept 32817 wird nicht geerbt."** | ohne Freigabe bleibt die Spalte NULL; 81 `Type Concept`-Concepts sind installiert (`Type Concept 20260202`) | NULL lassen (keine Unterscheidung der Evidenzarten im Ziel) |
| CD-D10 | **„`condition_occurrence_id` ist `falldiagartid` (Identität, kein Hash, keine Sequenz). Eine vorhandene Ziel-id ist ein ID-Konflikt und niemals ein Update."** | 32.954.372 Zeilen, id in jeder Zeile eindeutig, Bereich 10.023 … 39.238.164 (weit unter 2.147.483.647); ~55× Platz nach oben | Hash-id (zweiter Ableitungsschritt) · Sequenz mit zweitem Zustandspeicher |
| CD-D11 | **„`nostatistics`, `sortnr`, `fremddiagid`, `fallid_trans`, `diacosid`, `fall_ambuid` und `hauskatalog` werden nicht benutzt. `zuord`, `sekdiagnoseid`, `diagnosistype`, `lokalisation` und `medklassifikation` bleiben bis zur fachlichen Klärung unbenutzt."** | kein Kandidat kann sich durch diese Felder ändern (in §9 geprüft); `sortnr` ist ohnehin in keiner Zeile gefüllt | einzelne Felder nach Klärung freigeben (dann neuer Eintrag in dieser Zeile) |
| CD-D12 | **„Fehlt ein Code im Vokabular und endet er exakt auf `*` oder `-`, wird genau dieses eine Zeichen entfernt und erneut gesucht. Keine weitere Normalisierung. Die Regel ist standardmäßig ausgeschaltet und braucht eine eigene namentliche Freigabe."** | heilt 5.520 Zeilen (0,036 %); bleibt sie aus, stehen diese Zeilen bei Concept 0 | Regel ganz ablehnen (Darstellungsvarianten bleiben unmapped) |

Zusammengerechnet auf die 100-Personen-Stichprobe (§2.8) ergibt die Regelmenge **6.155 von 9.200**
aktiven Zeilen (66,90 %), die alle Regeln gleichzeitig bestehen. Hochgerechnet auf die Population sind
das größenordentlich **≈ 19,8 Mio** Zeilen; die Zahl ist eine Größenordnung, keine Messung, weil die
Stichprobe nach `persnr` verzerrt ist (§2.2).

---

## 9. Synthetischer Regel-Nachweis (ausgeführt, 21.12.2026)

Die Empfehlung ist erst dann eine Entscheidungsvorlage, wenn man sie ausführen kann, ohne etwas
freizugeben. Deshalb liegen die Regeln als **Test-only-Modul** bei:

| Artefakt | Inhalt |
| --- | --- |
| `tests/condition_rule_examples.py` | die zwölf Regeln als reine Funktionen über Frames/Records: Auswahl, Haupt-/Nebenzustand, Datierung, Domänenausschluss, Concept-Vergabe, Quellwert, Status-, Typ- und ID-Regel, Ausschlussliste, Strip-Regel |
| `tests/test_condition_rule_demonstration.py` | 34 Tests, ein Block je CD, gegen eine synthetische Vokabular-Kette (In-Memory-SQLite, `schema="main"`) |

Beide Module importieren ausschließlich die vorhandenen Bausteine (`ConceptMapper`,
`ConceptLookup`, `VocabularyRepository`, `ConditionConceptAnalyzer`) und schreiben nichts.

Was der Nachweis **zeigt**:

* nur der Zustand `mapped_unique_standard_target` liefert eine Concept-id; alle anderen Zustände
  liefern **0** mit begründetem Grund, und ein unbekannter Zustand wirft statt zu raten (CD-D4/D5);
* eine mehrdeutige `Maps to`-Beziehung mit zwei Zielen liefert keine Ziel-id (CD-D5);
* implausible (`0020-01-01`, `4000-01-01`, nicht parsebar) und fehlende Daten liefern NULL und einen
  Zustand — der Fallbeginn wird **nicht** als Ersatz benutzt (CD-D3);
* dieselbe `diagnr` in zwei Katalogversionen erzeugt zwei verschiedene `condition_source_value`, aber
  dieselbe Auflösung gegen die eine installierte Fassung (CD-D6);
* ohne vollständig unterschriebene Statustabelle bleibt `condition_status_concept_id` NULL, auch bei
  gesetztem `verdacht`; eine unvollständige Tabelle wird abgelehnt (CD-D7);
* das VISIT-Type-Concept 32817 wird aktiv **abgelehnt**, wenn es als CONDITION-Type-Concept dienen soll
  (CD-D9);
* `condition_occurrence_id = falldiagartid` bleibt innerhalb des 32-Bit-Bereichs, und eine Doppelung
  wird als Konflikt gemeldet, ohne den ersten Anspruch zu überschreiben (CD-D10);
* ändert man ausschließlich die Felder aus CD-D11, ist der Kandidat bitgleich unverändert;
* die Strip-Regel ist deaktiviert, `A01.0*` bleibt deshalb bei Concept 0 (CD-D12);
* der Regelsatz meldet `concepts_applied_by_default: 0` und `auto_selection_performed: false`, und die
  Aggregatmeldung des Analyzers bleibt bei `targets_applied: 0`.

Was der Nachweis **nicht** zeigt (und nicht zeigen darf):

* dass eine dieser Regeln fachlich richtig ist — das entscheidet allein §10;
* dass ein Kandidat jemals in `dev_omop` geschrieben wurde — die Tests laufen gegen In-Memory-SQLite
  und gegen `dev_omop` wurde nichts geschrieben (Zieldaten unverändert);
* dass `transform/`, `load/`, `validation/` oder `mappings/` CONDITION-Code enthalten — ein Test
  prüft ausdrücklich, dass diese Ordner frei davon sind und
  `mappings/condition_occurrence_mapping.json` fehlt.

Ganzes Testensemble nach diesem Schritt: `python -m pytest tests` → **527 passed, 11 skipped**
(493 vorher + 34 neue). Die 34 Tests laufen ohne `.env`, ohne Netzwerk und ohne echte Datenbank.

---

## 10. Einzelbestätigung CD-D1 … CD-D12

Eine Zeile gilt als bestätigt, wenn der Regeltext aus §8 **unverändert** zugesagt wird. Bei
Abweichung: neue Fassung in die Spalte „Abweichender Text" schreiben (oder auf einen Anhang
verweisen), dann ist die Zeile erst mit diesem Text gültig. Ein Agent darf diese Tabelle nicht
ausfüllen und keine Identität aus einem anderen Dokument ziehen.

| CD | Regel aus §8 bestätigt? | Abweichender Text / Ergänzung | Entscheidungsträgerin | Datum |
| --- | --- | --- | --- | --- |
| CD-D1 | ☐ ja ☐ nein | | | |
| CD-D2 | ☐ ja ☐ nein | | | |
| CD-D3 | ☐ ja ☐ nein | | | |
| CD-D4 | ☐ ja ☐ nein | | | |
| CD-D5 | ☐ ja ☐ nein | | | |
| CD-D6 | ☐ ja ☐ nein | | | |
| CD-D7 | ☐ ja ☐ nein | | | |
| CD-D8 | ☐ ja ☐ nein | | | |
| CD-D9 | ☐ ja ☐ nein | | | |
| CD-D10 | ☐ ja ☐ nein | | | |
| CD-D11 | ☐ ja ☐ nein | | | |
| CD-D12 | ☐ ja ☐ nein | | | |

Ergänzende Freigaben, die **nicht** in einer Regelzeile stecken und deshalb ausdrücklich eingetragen
werden müssen:

| Gegenstand | Wert (von der Entscheidungsträgerin zu setzen) |
| --- | --- |
| `condition_type_concept_id` (CD-D9) — Concept-id | |
| `condition_type_concept_id` — Geltungsumfang | |
| Statustabelle (CD-D7) — Fundstelle der unterschriebenen 62 Zeilen | |
| Strip-Regel (CD-D12) — an/aus | |
| Vokabularfassung, auf die sich alle Crosswalk-Aussagen beziehen | gemessen: `ICD10GM 2026` (nicht freigebend) |

---

## 11. Anhang — die Abfragen zu §2.4 … §2.8

Alle Abfragen laufen in `extract/postgres_utils.read_only_connection` (`SET TRANSACTION READ ONLY`)
gegen `SOURCE_SCHEMA` = `orbis` und `TARGET_SCHEMA` = `dev_omop`; `%s` steht für den jeweiligen
Schema-Namen. Sie geben ausschließlich Aggregate zurück. Wiederholbar mit
`shared/db_engine.database_engine(load_settings())`.

**Hilfssicht `target_per_code`** (in §2.4, §2.6, §2.8 verwendet): ein Zeile pro ICD10GM-Code, mit der
Anzahl verschiedener Standard-Ziele in der Condition-Domain.

```sql
SELECT c.concept_code AS diagnosis_code, max(m.target_count) AS target_count, count(1) AS concept_rows
FROM %s.concept c                       -- dev_omop
LEFT JOIN (
    SELECT r.concept_id_1 AS source_concept_id, count(DISTINCT r.concept_id_2) AS target_count
    FROM %s.concept_relationship r
    JOIN %s.concept tc ON tc.concept_id = r.concept_id_2
         AND tc.domain_id = 'Condition' AND tc.standard_concept = 'S'
    WHERE r.relationship_id = 'Maps to'
      AND r.concept_id_1 IN (SELECT ci.concept_id FROM %s.concept ci
                             WHERE ci.vocabulary_id = 'ICD10GM'
                               AND ci.domain_id = 'Condition' AND ci.invalid_reason IS NULL)
    GROUP BY 1) m ON m.source_concept_id = c.concept_id
WHERE c.vocabulary_id = 'ICD10GM' AND c.domain_id = 'Condition' AND c.invalid_reason IS NULL
GROUP BY 1;
```

**§2.4 — aktive Zeilen nach Code-Klasse** (`fall_diag_arten` → `fall_diagnosen` → `diagnosen`, dann
links gegen `target_per_code`):

```sql
SELECT count(1) AS active_rows,
       count(1) FILTER (WHERE tp.target_count = 1) AS unique_target,
       count(1) FILTER (WHERE tp.target_count > 1) AS ambiguous_target,
       count(1) FILTER (WHERE tp.concept_rows > 0 AND tp.target_count IS NULL) AS valid_without_maps_to,
       count(1) FILTER (WHERE tp.concept_rows > 0 AND tp.target_count = 0) AS maps_to_all_invalid,
       count(1) FILTER (WHERE tp.diagnosis_code IS NULL) AS no_valid_condition_concept
FROM %s.fall_diag_arten a              -- orbis
JOIN %s.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid
JOIN %s.diagnosen d ON d.diagnoseid = fd.diagnoseid
LEFT JOIN target_per_code tp ON tp.diagnosis_code = d.diagnr
WHERE a.stornoartid IS NULL;
```

**§2.5 — Arten-Tabelle** (eine Zeile je `diagartid`, aktive/stornierte und `H`/`N`/Verdacht-Spalten):

```sql
SELECT a.diagartid, da.diagart, count(1) AS rows,
       count(1) FILTER (WHERE a.stornoartid IS NULL) AS active_rows,
       count(1) FILTER (WHERE a.stornoartid IS NOT NULL) AS cancelled_rows,
       count(1) FILTER (WHERE a.stornoartid IS NULL AND a.hauptneben = 'H') AS active_main,
       count(1) FILTER (WHERE a.stornoartid IS NULL AND a.hauptneben = 'N') AS active_secondary,
       count(1) FILTER (WHERE a.stornoartid IS NULL AND a.hauptneben IS NULL) AS active_no_marker,
       count(1) FILTER (WHERE a.stornoartid IS NULL AND a.verdacht IS NOT NULL) AS active_suspicion
FROM %s.fall_diag_arten a
LEFT JOIN %s.diagnoseart da ON da.diagartid = a.diagartid
GROUP BY 1, 2 ORDER BY rows DESC;
```

Mehrfache Hauptdiagnosen (Tabelle „Fälle mit ≥1 aktiven `H`-Zeile"):

```sql
WITH mains AS (
    SELECT fd.fallid, count(1) AS main_rows,
           count(1) FILTER (WHERE a.diagartid = 5) AS kind5, count(1) FILTER (WHERE a.diagartid = 4) AS kind4,
           count(1) FILTER (WHERE a.diagartid = 12) AS kind12,
           count(DISTINCT a.feststdatum) AS distinct_dates
    FROM %s.fall_diag_arten a
    JOIN %s.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid
    WHERE a.stornoartid IS NULL AND a.hauptneben = 'H'
    GROUP BY 1)
SELECT count(1) AS cases_with_main,
       count(1) FILTER (WHERE main_rows = 1) AS exactly_one,
       count(1) FILTER (WHERE main_rows = 2) AS two,
       count(1) FILTER (WHERE main_rows BETWEEN 3 AND 9) AS three_to_nine,
       count(1) FILTER (WHERE main_rows >= 10) AS ten_or_more,
       max(main_rows) AS max_mains,
       count(1) FILTER (WHERE main_rows > 1 AND kind5 = 1) AS resolved_by_kind5,
       count(1) FILTER (WHERE main_rows > 1 AND kind5 = 0) AS no_kind5,
       count(1) FILTER (WHERE main_rows > 1 AND distinct_dates = 1) AS single_date_only
FROM mains;
```

Datierungsfenster (nur abgeschlossene Fälle):

```sql
SELECT count(1) AS rows_completed_cases,
       count(1) FILTER (WHERE a.feststdatum BETWEEN fa.aufndat AND fa.entldat) AS inside_window,
       count(1) FILTER (WHERE a.feststdatum < fa.aufndat) AS before_start,
       count(1) FILTER (WHERE a.feststdatum > fa.entldat) AS after_end
FROM %s.fall_diag_arten a
JOIN %s.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid
JOIN %s.fall fa ON fa.fallid = fd.fallid
WHERE a.stornoartid IS NULL AND fa.falltyp = 2 AND fa.entldat IS NOT NULL;
```

**§2.6 — Versionen, Kapitel, Mehrdeutigkeitsform.** Die Volumina je `(Code, Version)` und die
Wörterbuchseite werden separat geholt und erst hier zusammengerechnet (die Einzelabfrage gegen beide
Seiten war zu schwer für einen Durchlauf):

```sql
SELECT d.diagnr AS diagnosis_code, d.diagtypid AS catalog_version_id, count(1) AS diagnosis_rows
FROM %s.fall_diagnosen fd JOIN %s.diagnosen d ON d.diagnoseid = fd.diagnoseid
GROUP BY 1, 2;                                    -- 173.889 Zeilen

SELECT i.concept_code,
       bool_or(i.domain_id = 'Condition' AND i.invalid_reason IS NULL) AS condition_valid,
       bool_or(i.domain_id = 'Condition' AND i.invalid_reason IS NOT NULL) AS condition_deprecated,
       bool_or(i.domain_id <> 'Condition') AS other_domain,
       max(m.target_count) AS target_count
FROM (SELECT concept_id, concept_code, domain_id, invalid_reason FROM %s.concept
      WHERE vocabulary_id = 'ICD10GM') i
LEFT JOIN (SELECT concept_id, concept_code FROM %s.concept
           WHERE vocabulary_id = 'ICD10GM' AND domain_id = 'Condition'
             AND invalid_reason IS NULL) k ON k.concept_code = i.concept_code
LEFT JOIN mapped m ON m.source_concept_id = k.concept_id       -- wie in target_per_code
GROUP BY 1, 2, 3, 4;                                            -- 17.490 Zeilen
```

**§2.7 — Status-, Type- und ID-Seite:**

```sql
SELECT concept_id, concept_name, concept_code, standard_concept, invalid_reason,
       valid_start_date, valid_end_date
FROM %s.concept WHERE vocabulary_id = 'Condition Status' ORDER BY concept_id;   -- 22 Zeilen

SELECT v.vocabulary_id, v.vocabulary_version, count(c.concept_id) AS concepts
FROM %s.vocabulary v LEFT JOIN %s.concept c ON c.vocabulary_id = v.vocabulary_id
WHERE v.vocabulary_id IN ('Condition Status', 'Type Concept', 'Visit', 'SNOMED', 'ICD10GM')
GROUP BY 1, 2 ORDER BY 1;

SELECT count(1) AS observed_combinations, sum(rows) AS rows,
       count(1) FILTER (WHERE rows >= 1000000) AS combinations_over_1m,
       count(1) FILTER (WHERE rows < 100) AS combinations_under_100, max(rows) AS max_rows
FROM (SELECT a.diagartid, COALESCE(a.hauptneben, '(null)'), COALESCE(a.verdacht, '(null)') AS susp,
             count(1) AS rows
      FROM %s.fall_diag_arten a GROUP BY 1, 2, 3) x;

SELECT count(1) AS classification_rows, count(DISTINCT falldiagartid) AS distinct_ids,
       min(falldiagartid) AS min_id, max(falldiagartid) AS max_id,
       count(1) FILTER (WHERE fall_diagnosenid IS NULL) AS rows_without_parent
FROM %s.fall_diag_arten;
```

**§2.8 — 100-Personen-Batch.** Auswahl in SQL, nicht nach dem Hole (`LIMIT 100` über die kleinsten
`persnr`), dann ein Aggregat; die Aufschlüsselung der nicht ladbaren Zeilen ist dieselbe Abfrage mit
zusätzlichen `FILTER`-Zweigen:

```sql
WITH persons AS (
    SELECT fa.persnr FROM %s.fall_diagnosen fd JOIN %s.fall fa ON fa.fallid = fd.fallid
    WHERE fa.persnr IS NOT NULL GROUP BY fa.persnr ORDER BY fa.persnr LIMIT 100),
rows_selected AS (
    SELECT tp.target_count, (p.person_id IS NOT NULL) AS person_in_target,
           (a.feststdatum >= fa.aufndat AND a.feststdatum <= fa.entldat) AS inside_case_window,
           (fa.entldat IS NULL) AS case_open, a.feststdatum IS NOT NULL AS has_date,
           (a.feststdatum < fa.aufndat) AS before_start,
           (a.feststdatum > fa.entldat) AS after_end
    FROM %s.fall_diag_arten a
    JOIN %s.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid
    JOIN %s.fall fa ON fa.fallid = fd.fallid
    JOIN persons ps ON ps.persnr = fa.persnr
    JOIN %s.diagnosen d ON d.diagnoseid = fd.diagnoseid
    LEFT JOIN target_per_code tp ON tp.diagnosis_code = d.diagnr
    LEFT JOIN %s.person p ON p.person_id = fa.persnr
    WHERE a.stornoartid IS NULL)
SELECT count(1) AS active_rows,
       count(1) FILTER (WHERE target_count = 1) AS unique_target,
       count(1) FILTER (WHERE target_count = 1 AND person_in_target AND has_date
                        AND inside_case_window) AS rule_ready,
       count(1) FILTER (WHERE target_count = 1 AND NOT person_in_target) AS person_missing,
       count(1) FILTER (WHERE target_count = 1 AND person_in_target AND NOT has_date) AS date_missing,
       count(1) FILTER (WHERE target_count = 1 AND person_in_target AND has_date
                        AND feststdatum_before_start) AS before_start,
       count(1) FILTER (WHERE target_count = 1 AND person_in_target AND has_date
                        AND feststdatum_after_end) AS after_end,
       count(1) FILTER (WHERE target_count = 1 AND person_in_target AND has_date
                        AND NOT inside_case_window AND case_open) AS open_case
FROM rows_selected;
```

**Nicht im Anhang:** die Latenzmessungen aus §3 (Einzelmessungen pro Leszugriff) und die
Zielzähler-Nachprüfung (`count(1)` über `person`, `visit_occurrence`, `visit_detail`, `care_site`,
`condition_occurrence`, `location`).
