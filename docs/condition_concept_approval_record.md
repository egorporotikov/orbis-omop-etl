# CONDITION_OCCURRENCE — Entscheidungsdossier CD-D1 … CD-D12

**Stand: 22.12.2026. §12 ergänzt die read-only Nachmessung zu CD-D3, CD-D6, CD-D9 und zur installierten
Ziel-Form; §13 dokumentiert die Phase-3-Maschinerie bei geschlossener Gate (kein Entscheid, keine
Freigabe); §14 ist die Freigabeübersicht nach der elektronischen Bestätigung von Egor Porotikov vom
22.12.2026 — §10 und §6 sind damit gefüllt, §1 bis §11 bleiben als Rekord des Messstands vom
21.12.2026 unverändert. Dieses Dokument ist jetzt **fachlich freigegeben im Umfang von §14**;
darüber hinaus gilt jede Einschränkung von §14 unverändert.**
Reviewer, Datum und Entscheidungen sind ausschließlich in §6 und §10 dokumentiert (elektronische
Bestätigung von Egor Porotikov, 22.12.2026); der Geltungsumfang ist §14. Alles außerhalb von §6, §10
und §14 — insbesondere jede Empfehlung in Abschnitt 5 — bleibt Empfehlung, niemals eine Genehmigung.

| Feld | Wert |
| --- | --- |
| Gegenstand | Auswahl, Datierung, Mapping und Ladeweg für `dev_omop.condition_occurrence` |
| Quelle | `ORBIS.diagnosen` → `ORBIS.fall_diagnosen` → `ORBIS.fall_diag_arten` (+ `diagnosetyp`, `diagnoseart`) |
| Ziel | `dev_omop.condition_occurrence` (installierte 16 Spalten, **0 Zeilen**) |
| Entscheidungsstand | **CD-D1 … CD-D12 bestätigt am 22.12.2026 durch Egor Porotikov** (§10, §6, Scope §14); Typ-Concept 32020 für fallbezogene EHR-Diagnosen freigegeben; Loader existiert weiterhin nicht |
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

**§10 ist vollständig gezeichnet (Stand 22.12.2026, elektronische Bestätigung von Egor Porotikov,
22.12.2026). Damit ist dieser Block auf Grundlage dieser Bestätigung eingetragen; Scope und
Einschränkungen stehen in §14.**

| CD | Entscheidung | Entscheidungsträgerin | Datum | Gültigkeit/Umfang |
| --- | --- | --- | --- | --- |
| CD-D1 … CD-D12 | **bestätigt** (Regeltexte §8 unverändert, mit den Einschränkungen aus §10 und §14) | Egor Porotikov | 22.12.2026 | §14 (Freigabeübersicht); Typ-Concept 32020 nur für fallbezogene EHR-Diagnosen |

Voraussetzung für Phase 3 (Transform, Validierung, Loader, Tests, Mapping-Datei): erfüllt am
22.12.2026 — CD-D1 … CD-D9 sind entschieden, CD-D10 ist technisch festgelegt, und
`mappings/condition_occurrence_mapping.json` trägt `approval_status`, `reviewed_by`, ISO-`reviewed_at`,
`provenance` und die festgeschriebene (versionslose) Vokabularfassung. **Ein Loader existiert
weiterhin nicht und ist durch eine eigene, separate Freigabe und authorisierte Einzelsatzpfade
abzusichern; die Freigabe der Regeln ist keine Ladeautorisierung.**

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

**Ausgefüllt am 22.12.2026 auf Grundlage der ausdrücklichen Erklärung von Egor Porotikov
(Projekt-Chat, 22.12.2026): „Ich, Egor Porotikov, bestätige CD-D1 bis CD-D12 mit den genannten
Einschränkungen. Condition Type Concept 32020 ist für fallbezogene EHR-Diagnosen freigegeben."
Die Aufzeichnung der Erklärung erfolgte auf diese Weisung hin; keine Identität ist erfunden, kein
Regeltext ist umformuliert.**

| CD | Regel aus §8 bestätigt? | Abweichender Text / Ergänzung | Entscheidungsträgerin | Datum |
| --- | --- | --- | --- | --- |
| CD-D1 | ☒ ja ☐ nein | unverändert | Egor Porotikov | 22.12.2026 |
| CD-D2 | ☒ ja ☐ nein | unverändert | Egor Porotikov | 22.12.2026 |
| CD-D3 | ☒ ja ☐ nein | unverändert; NOT-NULL-Folge gemäß §12.4 (NULL-Datum ⇒ nie ladebereit, nie verbogen) | Egor Porotikov | 22.12.2026 |
| CD-D4 | ☒ ja ☐ nein | unverändert | Egor Porotikov | 22.12.2026 |
| CD-D5 | ☒ ja ☐ nein | unverändert; mehrdeutige Codes bleiben Concept 0 mit `pending_review`, keine Auswahl | Egor Porotikov | 22.12.2026 |
| CD-D6 | ☒ ja ☐ nein | unverändert; **bestätigte Katalogversion für den Ladeweg ist 43 (`ICD10GM 2026`)** — keine historische Version ist einzeln bestätigt, sie bleiben je Version offen (§14) | Egor Porotikov | 22.12.2026 |
| CD-D7 | ☒ ja ☐ nein | unverändert; Statustabelle wurde nicht geliefert, `condition_status_concept_id` bleibt NULL | Egor Porotikov | 22.12.2026 |
| CD-D8 | ☒ ja ☐ nein | unverändert; da die Zieltabelle 0 FK hat (§12.4), ist die Regel loaderseitig durchzusetzen | Egor Porotikov | 22.12.2026 |
| CD-D9 | ☒ ja ☐ nein | unverändert; Concept-id und Geltungsumfang siehe ergänzende Tabelle unten | Egor Porotikov | 22.12.2026 |
| CD-D10 | ☒ ja ☐ nein | unverändert (Identität `falldiagartid`, Doppelung = Konflikt) | Egor Porotikov | 22.12.2026 |
| CD-D11 | ☒ ja ☐ nein | unverändert | Egor Porotikov | 22.12.2026 |
| CD-D12 | ☒ ja ☐ nein | unverändert; der Regeltext selbst hält „OFF by default" fest — die **Aktivierung** bleibt ein ausdrücklicher Einzelschritt | Egor Porotikov | 22.12.2026 |

Ergänzende Freigaben, die **nicht** in einer Regelzeile stecken und deshalb ausdrücklich eingetragen
werden müssen:

| Gegenstand | Wert (von der Entscheidungsträgerin zu setzen) |
| --- | --- |
| `condition_type_concept_id` (CD-D9) — Concept-id | **32020** („EHR encounter diagnosis", Vocabulary `Condition Type`) |
| `condition_type_concept_id` — Geltungsumfang | **fallbezogene EHR-Diagnosen** — alle zwölf aktiven Diagnosearten nach CD-D1; niemals aus Stations- oder Abteilungsnamen abgeleitet; 32817 bleibt ausdrücklich verboten |
| Statustabelle (CD-D7) — Fundstelle der unterschriebenen 62 Zeilen | **nicht geliefert** — `condition_status_concept_id` bleibt NULL, bis eine namentlich unterzeichnete Tabelle vorliegt |
| Strip-Regel (CD-D12) — an/aus | **aus** (Regel bestätigt, Aktivierung AUS; Einschalten nur als ausdrücklicher Einzelschritt) |
| Vokabularfassung, auf die sich alle Crosswalk-Aussagen beziehen | gemessen: `ICD10GM 2026` (nicht freigebend) |

### 10.1 CD-D6-Nachtrag — begrenzte Freigabe der Katalogversionen 39–42 („Stufe A", bestätigt 22.12.2026)

Auf Grundlage der ausdrücklichen Erklärung von Egor Porotikov (Projekt-Chat, 22.12.2026) wird
dieser Nachtrag eingetragen: **„Ich, Egor Porotikov, bestätige am 22.12.2026 die begrenzte
CD-D6-Freigabe gemäß §16.1."** Es ist die namentliche Bestätigung genau des Regeltextes aus
§16.1 — nicht des §16 insgesamt; Geltungsumfang und Grenzen bleiben in §16.2 und §16.4 nachgelesen.

**Bestätigte Regel:** Codes der Katalogversionen 39, 40, 41 und 42 erhalten ein Standard-Ziel nur,
wenn **beides** gilt: (1) der Code existiert im Referenzkatalog 43 (`ICD10GM 2026`) und sein
normalisierter Titel (`lower`, getrimmt, Mehrfachleerzeichen zu einem) ist **identisch** mit dem
Titel in Version 43, und (2) es existiert genau ein gültiges Standard-Condition-Ziel gegen das
installierte Crosswalk (`ICD10GM 2026`). Alles andere — Titel geändert, Code entfernt, mehrdeutig,
strukturelles Hindernis — bleibt Concept 0 mit `pending_review`, mit eigenen Gründekennzeichen:
`code_changed_or_removed_vs_reference_cd_d6a` (Titel-Gate gehalten),
`no_matching_concept_pending_review_cd_d5` (mehrdeutig/nicht auflösbar),
`excluded_cd_d4_no_valid_condition_concept` (strukturell). Das Gate ist **pflichtmäßig und nicht
abschaltbar**: `title_gate` (Modus `unchanged_vs_reference_catalog`, Referenz 43, `mandatory: true`)
in `mappings/condition_occurrence_mapping.json`; Config-Loader, Adapter-Blocker und
`ApprovedConditionRules.from_config` verwerfen jede Konfiguration, die eine historische Version ohne
dieses Gate bestätigt (maschinen_geprüft).

**Wirkung auf die Maschinerie (22.12.2026):** `confirmed_catalog_version_ids` =
**[39, 40, 41, 42, 43]**; offen (§16.4) bleiben 10, 20 und 21–38. Die Nachmessung des
approved-Modus (read-only, 5 Personen, ids-aufsteigend): Titeltabelle 187 geprüfte
(Code, Version)-Paare, `bound_on_rows=[39, 40, 41, 42]`, **20 Zeilen mit angewandtem Concept**
(ausschließlich Titel unverändert + eindeutiges Ziel), `held=0`, alle 20 bleiben auf CD-D8
(Elternbesuch fehlt in `dev_omop`), `load_ready=0`, **writes=0**.

**Was der Nachtrag NICHT ändert:** CD-D1 … CD-D12 bleiben unverändert bestätigt (CD-D5 wählt
nie ein Ziel aus, CD-D7 bleibt NULL, CD-D8 bleibt Loader-Blocker, CD-D12 bleibt aus); Typ-Concept
32020 und sein Geltungsumfang (fallbezogene EHR-Diagnosen) sind unverändert; **die
Versionsfreigabe ist keine Ladeautorisierung** — es gibt weiterhin weder Loader noch INSERT-Pfad,
und beide bleiben durch Tests in Abwesenheit geprüft. Bestätigende Person und Datum je Zeile oben;
weitere historische Versionen (10, 20, 21–38) bleiben unbestätigt und können nur namentlich durch
Egor Porotikov bestätigt werden.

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

---

## 12. Nachmessung Phase 2.2 (22.12.2026, read-only) — CD-D3, CD-D6, CD-D9, Ziel-Form

Alle Zahlen sind read-only Aggregate vom 22.12.2026 (`SET TRANSACTION READ ONLY`), ohne
personenbezogene Werte; die Abfragen stehen in §12.5. Dieser Abschnitt **bestätigt keine Regel und
trägt keine Freigabe ein** — §6 und §10 sind unverändert leer, die Zielzähler sind unverändert
(`condition_occurrence` 0 Zeilen, Nachprüfung nach der letzten Abfrage). Der Datenbestand wächst
zwischen den Messungen; die aktiven Klassifizierungszeilen messen heute 29.676.419 statt 29.670.401
(+ 6.018), das erklärt kleine Differenzen zu §2.

### 12.1 CD-D9 — Typ-Concepts: installierte Kandidaten und zwei harte Schranken

**Befund A — das Typ-Vokabular ist `Condition Type`, nicht `Type Concept`.** Die Concept-Klasse für
`condition_type_concept_id` liegt im Wörterbuch **`Condition Type`**: **114** Concepts, alle gültig
(`invalid_reason` NULL, Gültigkeit 01.01.1970–31.12.2099), `standard_concept` durchgängig NULL —
Typ-Concepts tragen kein `S`. Die Vocabulary-Zeile `Condition Type` trägt **keine**
Versionszeichenkette (NULL, wie `Condition Status`); ein Versionsspin muss also gemessen, nicht
abgelesen werden. Die 81 Concepts des Wörterbuchs **`Type Concept`** (§2.7) sind die Provenienz-Typen
(`32809`…`32886`, `703249`, `705183`, `723166`; Version `Type Concept 20260202`) — das
VISIT-Concept **32817 hat Name „EHR", Domain/Class `Type Concept`** und gehört damit zu einem
anderen Vokabular und einer anderen Klasse als jedes Condition-Type-Concept; die CD-D9-Regel
(„32817 nicht erben") ist damit auch formal begründet, nicht nur inhaltlich.

**Befund B — die Spalte ist NOT NULL.** In der installierten Zieltabelle ist
`condition_type_concept_id` **NOT NULL** (§12.4). Die §8-Option (b) „NULL lassen" ist damit **kein
lädbarer Zustand**: ohne freigegebenes Type-Concept kann keine Zeile eingefügt werden — CD-D9
blockiert den Ladeweg vollständig, statt ihn nur zu verschlechtern.

**Installierte, gültige Kandidaten** (Auswahl allein durch die Entscheidungsträgerin in §10,
inklusive Geltungsumfang):

| concept_id | concept_name | Vokabular | Evidenz-Bemerkung (nicht freigebend) |
| --- | --- | --- | --- |
| 32020 | EHR encounter diagnosis | Condition Type | Fall-/Aufenthalts-Diagnose — passt zum Umfang aller zwölf Arten (§8 CD-D1) |
| 32019 | EHR billing diagnosis | Condition Type | Abrechnungs-Bezug — kollidiert mit dem Umfang über alle Arten (Art 12 ist nur eine von zwölf) |
| 38000245 | EHR problem list entry | Condition Type | Problem-Liste — die Quelle `fall_diag_arten` ist fallbezogen, keine Problemliste |
| 45754805 | EHR Episode Entry | Condition Type | Episoden-Eintrag — passt nur, wenn die Zeile als Episode gilt |
| 44786627 | Primary Condition | Condition Type | **Ranking-Begriff — unverträglich mit §8 CD-D2** (keine Primär-/Sekundär-Rangfolge) |
| 44786628 | First Position Condition | Condition Type | dito (Positionsrang, den §8 CD-D2 nicht bildet) |
| 44786629 | Secondary Condition | Condition Type | dito |
| 32817 | EHR | Type Concept | Vergleichszeile: das VISIT-Concept, andere Vocabulary/Klasse — nach §8 CD-D9 gesperrt |

Dieser Abschnitt empfiehlt keine Concept-id. Die vollständige Liste der 114
Condition-Type-Concepts ist mit der Abfrage in §12.5 wiederholbar; die Mehrheit davon sind
Claims-/Positionstypen, die zu §8 CD-D2 nicht passen.

### 12.2 CD-D6 — Auflösungs-Messung je Katalogversion gegen das installierte `ICD10GM 2026`

Aufgelöst wurde ausschließlich gegen die installierte Fassung `ICD10GM 2026` (gemessen, §2.7).
Je benutzter Katalogversion (`diagtypid`) über alle `fall_diagnosen`-Zeilen dieser Version; Klassen
wie §2.6/§11 (`target_count` gegen Condition-Standardziele). Die Anker reproduzieren §2.6 exakt:
id 23 = 82,18 % eindeutige Ziele, id 38 = 74,52 %.

| id | Wörterbuchname | Zeilen | eindeutiges Ziel % | mehrdeutig % | ohne `Maps to` % | **nur verworfen %** | domänenfremd % | Code fehlt % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | ICD-10.Vers 1.3 | 5 | 80,00 | 0 | 0 | 0 | 20,00 | 0 |
| 20 | ICD-10 Vers 2.0 SGB-V | 6 | 100,00 | 0 | 0 | 0 | 0 | 0 |
| 21 | ICD 10 Version 2004 | 13 | 84,62 | 0 | 0 | 0 | 15,38 | 0 |
| 22 | ICD 10 Version 2005 | 7.342 | 79,05 | 2,63 | 1,50 | **4,22** | 11,60 | 0,994 |
| 23 | ICD 10 Version 2006 | 519.954 | 82,18 | 2,21 | 1,60 | **3,02** | 10,96 | 0,030 |
| 24 | ICD 10 Version 2007 | 560.986 | 80,93 | 2,25 | 1,53 | **3,28** | 12,00 | 0,012 |
| 25 | ICD 10 Version 2008 | 582.376 | 80,26 | 2,22 | 1,70 | **3,44** | 12,36 | 0,024 |
| 26 | ICD 10 Version 2009 | 616.892 | 79,91 | 2,80 | 1,75 | **3,00** | 12,44 | 0,092 |
| 27 | ICD 10 Version 2010 | 650.674 | 80,54 | 2,82 | 1,74 | 1,72 | 13,12 | 0,072 |
| 28 | ICD 10 Version 2011 | 632.997 | 80,76 | 2,79 | 1,85 | 1,65 | 12,91 | 0,035 |
| 29 | ICD 10 Version 2012 | 643.141 | 80,46 | 2,61 | 1,81 | 1,67 | 13,45 | 0,007 |
| 30 | ICD 10 Version 2013 | 691.070 | 80,21 | 2,52 | 1,70 | 0,40 | 15,16 | 0,009 |
| 31 | ICD 10 Version 2014 | 744.506 | 79,58 | 2,62 | 1,60 | 0,39 | 15,79 | 0,012 |
| 32 | ICD 10 Version 2015 | 723.541 | 80,14 | 2,66 | 1,67 | 0,29 | 15,22 | 0,022 |
| 33 | ICD 10 Version 2016 | 741.043 | 80,33 | 2,53 | 1,66 | 0,31 | 15,13 | 0,034 |
| 34 | ICD 10 Version 2017 | 761.718 | 80,70 | 2,48 | 1,74 | 0,30 | 14,74 | 0,030 |
| 35 | ICD 10 Version 2018 | 774.373 | 81,50 | 2,37 | 1,64 | 0,30 | 14,16 | 0,027 |
| 36 | ICD 10 Version 2019 | 812.165 | 81,73 | 2,40 | 1,73 | 0,23 | 13,91 | 0,005 |
| 37 | ICD 10 Version 2020 | 776.251 | 76,42 | 2,06 | 1,75 | 0,18 | 19,51 | 0,081 |
| 38 | ICD 10 Version 2021 | 805.482 | 74,52 | 2,00 | 1,60 | 0,17 | 21,64 | 0,073 |
| 39 | ICD-10-GM Version 2022 (BfArM) | 827.615 | 75,24 | 2,19 | 1,55 | **0,00** | 20,99 | 0,036 |
| 40 | ICD-10-GM Version 2023 (BfArM) | 818.263 | 79,75 | 2,27 | 1,74 | **0,00** | 16,19 | 0,048 |
| 41 | ICD-10-GM Version 2024 (BfArM) | 878.495 | 80,61 | 2,46 | 1,76 | **0,00** | 15,14 | 0,032 |
| 42 | ICD-10-GM Version 2025 (BfArM) | 892.205 | 80,10 | 2,52 | 1,80 | **0,00** | 15,54 | 0,034 |
| 43 | ICD-10-GM Version 2026 (BfArM) | 834.732 | 80,97 | 2,59 | 1,76 | **0,00** | 14,65 | 0,036 |

**Kernbefund:** der Anteil „nur verworfene Condition-Concepts in der installierten Fassung" ist in
**allen Versionen 2022–2026 exakt 0**, am höchsten in den Versionen 2005–2009 (maximal 4,22 %) und
fällt seit 2013 unter 0,5 %. Das ist die messbare Grundlage der CD-D6-Frage „welche historische
Version ist mit `ICD10GM 2026` kompatibel": **Versionskompatibilität zeigt sich nicht an der
Versionsnummer, sondern am Code-Zustand gegen die installierte Fassung.**

**Sichere Strategie (Vorlage an §10, keine Freigabe):**

1. Aufgelöst wird **ausschließlich** gegen das installierte `ICD10GM 2026`; es wird kein zweites
   Vokabular installiert und keine Fassung nachgeladen (§8 CD-D6 bleibt unverändert die Regel).
2. Der Quellcode bleibt originalgetreu mit Versionskennung:
   `condition_source_value = <diagnr> [<diagtypid>]` — die Auflösung gegen 2026 ist dadurch an
   jeder Zielseile belegbar.
3. „Nachgewiesene Kompatibilität" wird **auf Code-Ebene** betrieben, nicht auf Versions-Ebene:
   Zustand `mapped_unique_standard_target` → ladbar; jeder andere Zustand (mehrdeutig, kein
   `Maps to`, nur verworfen, domänenfremd, fehlend) → Concept 0 + `pending_review` mit
   erhaltenem Quellwert (§8 CD-D4/CD-D5). Kein Code wird je wegen seiner Version freigesprochen
   oder verworfen — die Version ist Kennzeichen, nicht Beweismittel.
4. Die obige Tabelle ist der **Versions-Nachweis** für §10: die Entscheidungsträgerin kann je
   Version bestätigen, dass sie deren Ausschlusslisten (nur verworfen / Code fehlt / mehrdeutig)
   nach Nummer 3 akzeptiert, oder einzelne Versionen ausschließen. Die Ausschlussliste je Version
   wird im Ladeprotokoll aggregiert geführt (Anzahl, keine Codes).
5. Die Vokabularfassung `ICD10GM 2026` wird in der späteren Mapping-Datei festgeschrieben
   (`vocabulary_version`), analog VISIT/VISIT_DETAIL; eine stillschweigende Vokabularänderung
   bricht den Lauf.

### 12.3 CD-D3 — offene Fälle separat gemessen (Population)

Aktive Klassifizierungszeilen (`stornoartid IS NULL`, 29.676.419), getrennt nach Fallstatus.
Fallstatus über `fall_diagnosen.fallid → fall`; **1.041.181 aktive Zeilen (3,51 %)** haben keinen
Fall-Treffer und damit **kein Fenster und keine untere Schranke** — das ist CD-D8-/CD-D1-Terrain,
nicht Datierungsterrain:

| Fallstatus | aktive Zeilen | `feststdatum` ≥ `aufndat` | darunter unter der Schranke | ohne `aufndat` (Schranke nicht prüfbar) | im Fenster `[aufndat, entldat]` | Fenster-Verstöße |
| --- | --- | --- | --- | --- | --- | --- |
| abgeschlossen, `falltyp = 2` | 23.938.855 | — | — | 0 | 23.641.368 (**98,76 %**) | 141.292 davor + 156.195 danach (**1,24 %**) |
| abgeschlossen, andere `falltyp` (0/3/5) | 393 | — | — | 2 | 387 | 4 |
| **offen** (`entldat IS NULL`), `falltyp = 1` | **4.694.855** | 4.137.142 (88,12 %) | **13.955 (0,30 %)** | **543.758 (11,58 %)** | nicht prüfbar | nicht prüfbar |
| offen, andere `falltyp` (0/3) | 1.135 | 304 | 9 | 822 | nicht prüfbar | nicht prüfbar |
| ohne Fall-Treffer | 1.041.181 (3,51 %) | — | — | — | — | — |

**Datumsseiten-Qualität (Population):** `feststdatum` fehlt in **0** Zeilen; vor 1900 genau **1**
Wert (0020-08-06, offener Fall); nach Messtag **42** Werte (Spanne bis 4000-12-31); die
Plausibilitätsgrenze der §8-Regel (≥ 01.01.1900, ≤ Datenstand) betrifft damit 43 Zeilen.

**Offene Fälle sind populationsseitig der größere Hebel als die 13,9 % der Stichprobe §2.8 nahelegen**
(dort: Anteil an den eindeutig auflösbaren Zeilen, hier: an allen aktiven Zeilen): in der Population
gehören **4.695.990 aktive Zeilen (16,40 %)** zu offenen Fällen. Die §8-Regel („bei offenem Fall nur
die untere Schranke") bewährt sich: sie lässt 88,12 % dieser Zeilen mit ihrem Sachdatum zu, verwirft
0,30 % an der unteren Schranke und stellt 11,58 % vor die Frage, was ohne `aufndat` als untere
Schranke gilt (Vorschlag: Zulassung nur gegen die absolute Grenze ≥ 01.01.1900 — entschieden
werden muss das in §10).

**NOT-NULL-Kollision (neu gemessen, §12.4):** `condition_start_date` ist in der installierten
Zieltabelle **NOT NULL**. Die §8-Formulierung „Trifft keine Regel zu, bleibt `condition_start_date`
NULL und die Zeile gilt als `pending_review`" ist als **Zielzeile nicht ladbbar** — eine
Datum-NULL-Zeile kann physisch nicht eingefügt werden. Die Bestätigung in §10 muss daher
ausdrücklich fassen: „NULL + `pending_review`" bedeutet **Ausschluss aus dem Load mit Aufnahme in
die Ladeprotokoll-Liste**, nicht das Schreiben einer Zielzeile mit NULL-Datum. (Analog:
`condition_concept_id` ist NOT NULL, aber Concept **0** existiert installiert — „No matching
concept", Domain `Metadata` — §8 CD-D5 bleibt dadurch ladbar.)

**Nachweis-Notiz zu §2.5:** die §11-Fenster-Abfrage (mit `stornoartid IS NULL`) misst heute
23.938.855 Zeilen, Basis 98,76 % — **nicht** die in §2.5 genannte Basis 26.515.432. Ohne den
Storno-Filter misst dieselbe Abfrage 26.520.196 (Bestandswachstum seit 21.12. inbegriffen). Die
§2.5-Basis hat also stornierte Zeilen eingeschlossen, obwohl die Überschrift „aktive Zeilen" sagt;
die Verhältnisse (98,76 %) sind identisch, §2.5 bleibt als Rekord unverändert, die Berichtigung
steht nur hier.

### 12.4 Installierte Form von `condition_occurrence` (22.12.2026)

16 Spalten wie §1; davon **NOT NULL**: `condition_occurrence_id`, `person_id`,
`condition_concept_id`, `condition_start_date`, `condition_type_concept_id`. Freigabefolgen:
CD-D9 kann nicht auf NULL ausweichen (§12.1), CD-D3 kann kein NULL-Datum in eine Zielzeile
schreiben (§12.3).

**Fremdschlüssel: keine.** Die installierte Tabelle trägt **0 FOREIGN KEY Constraints** (gemessen
über `information_schema.table_constraints`). Die Zusagen von CD-D8 (Eltern-Visit zuerst) und
CD-D10 (vorhandene Ziel-id = Konflikt, nie Update) sind damit **alleinige Loader-Verantwortung**;
die Datenbank fängt Verstöße nicht ab. Zielzähler nach der Messung: `person` 1.640.554,
`visit_occurrence` 1, `visit_detail` 1, `condition_occurrence` **0**.

### 12.5 Wiederholung — die Abfragen zu §12

Alle in `read_only_connection` gegen `orbis`/`dev_omop`; `%s` = Schema-Name.

```sql
-- §12.1 Kandidaten und Klassen
SELECT vocabulary_id, domain_id, concept_class_id, count(1) AS concepts,
       count(1) FILTER (WHERE invalid_reason IS NULL) AS valid_concepts,
       count(1) FILTER (WHERE standard_concept = 'S') AS standard_concepts
FROM %s.concept                                   -- dev_omop
WHERE vocabulary_id IN ('Type Concept', 'Condition Type')
GROUP BY 1, 2, 3 ORDER BY 1;

SELECT concept_id, concept_name, standard_concept, invalid_reason,
       valid_start_date, valid_end_date
FROM %s.concept WHERE vocabulary_id = 'Condition Type' ORDER BY concept_id;   -- 114 Zeilen

SELECT vocabulary_id, vocabulary_version FROM %s.vocabulary
WHERE vocabulary_id IN ('Condition Type', 'Type Concept', 'Condition Status', 'ICD10GM');

-- §12.2 Versionskompatibilität (Klassen wie target_per_code aus §11, hier je diagtypid)
WITH maps AS (
    SELECT c.concept_code, count(DISTINCT r.concept_id_2) AS target_count
    FROM %s.concept c
    JOIN %s.concept_relationship r
      ON r.concept_id_1 = c.concept_id AND r.relationship_id = 'Maps to'
    JOIN %s.concept tc
      ON tc.concept_id = r.concept_id_2 AND tc.domain_id = 'Condition' AND tc.standard_concept = 'S'
    WHERE c.vocabulary_id = 'ICD10GM' AND c.domain_id = 'Condition' AND c.invalid_reason IS NULL
    GROUP BY 1),
vocab AS (
    SELECT c.concept_code,
           bool_or(c.domain_id = 'Condition' AND c.invalid_reason IS NULL) AS cond_valid,
           bool_or(c.domain_id = 'Condition' AND c.invalid_reason IS NOT NULL) AS cond_deprecated,
           bool_or(c.domain_id <> 'Condition') AS other_domain
    FROM %s.concept c WHERE c.vocabulary_id = 'ICD10GM' GROUP BY 1),
code_state AS (
    SELECT v.concept_code, v.cond_valid, v.cond_deprecated, v.other_domain, m.target_count
    FROM vocab v LEFT JOIN maps m ON m.concept_code = v.concept_code),
pair_rows AS (
    SELECT d.diagnr, d.diagtypid, count(1) AS rows
    FROM %s.fall_diagnosen fd JOIN %s.diagnosen d ON d.diagnoseid = fd.diagnoseid
    GROUP BY 1, 2)
SELECT p.diagtypid, dt.diagtyp, count(1) AS pairs, sum(p.rows) AS total_rows,
       sum(p.rows) FILTER (WHERE cs.cond_valid AND cs.target_count = 1)     AS unique_target,
       sum(p.rows) FILTER (WHERE cs.cond_valid AND cs.target_count > 1)     AS ambiguous,
       sum(p.rows) FILTER (WHERE cs.cond_valid AND cs.target_count IS NULL) AS valid_without_maps,
       sum(p.rows) FILTER (WHERE NOT cs.cond_valid AND cs.cond_deprecated)  AS deprecated_only,
       sum(p.rows) FILTER (WHERE NOT cs.cond_valid AND cs.other_domain)     AS outside_domain,
       sum(p.rows) FILTER (WHERE cs.concept_code IS NULL)                   AS code_absent
FROM pair_rows p
LEFT JOIN code_state cs ON cs.concept_code = p.diagnr
LEFT JOIN %s.diagnosetyp dt ON dt.diagtypid = p.diagtypid
GROUP BY 1, 2 ORDER BY 1;

-- §12.3 offene vs. abgeschlossene Fälle (Gruppen wie in der Tabelle)
SELECT (fa.entldat IS NULL) AS open_case, fa.falltyp,
       count(1) AS active_rows,
       count(1) FILTER (WHERE a.feststdatum IS NULL) AS date_missing,
       count(1) FILTER (WHERE a.feststdatum < DATE '1900-01-01') AS before_1900,
       count(1) FILTER (WHERE a.feststdatum > CURRENT_DATE) AS future_dated,
       count(1) FILTER (WHERE fa.aufndat IS NULL) AS no_admission_date,
       count(1) FILTER (WHERE fa.aufndat IS NOT NULL AND a.feststdatum >= fa.aufndat) AS at_or_after_admission,
       count(1) FILTER (WHERE fa.entldat IS NOT NULL AND a.feststdatum > fa.entldat) AS after_discharge,
       count(1) FILTER (WHERE fa.entldat IS NOT NULL AND fa.aufndat IS NOT NULL
                              AND a.feststdatum >= fa.aufndat AND a.feststdatum <= fa.entldat) AS inside_window,
       min(a.feststdatum) AS min_feststdatum, max(a.feststdatum) AS max_feststdatum
FROM %s.fall_diag_arten a
JOIN %s.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid
JOIN %s.fall fa ON fa.fallid = fd.fallid
WHERE a.stornoartid IS NULL
GROUP BY 1, 2 ORDER BY 1, 2;

-- Rest ohne Fall-Treffer (LEFT JOIN statt JOIN) und §2.5-Nachweis (ohne Storno-Filter)
SELECT count(1) FILTER (WHERE fa.fallid IS NULL) AS case_missing_active_rows
FROM %s.fall_diag_arten a
JOIN %s.fall_diagnosen fd ON fd.falldiagnosenid = a.fall_diagnosenid
LEFT JOIN %s.fall fa ON fa.fallid = fd.fallid
WHERE a.stornoartid IS NULL;

-- §12.4 Form und Constraints
SELECT column_name, data_type, is_nullable FROM information_schema.columns
WHERE table_schema = %L AND table_name = 'condition_occurrence' ORDER BY ordinal_position;

SELECT constraint_name, constraint_type FROM information_schema.table_constraints
WHERE table_schema = %L AND table_name = 'condition_occurrence';

SELECT concept_id, concept_name, domain_id FROM %s.concept WHERE concept_id = 0;
```

---

## 13. Phase 3 — Implementierungsrekord der Maschinerie bei geschlossener Gate (22.12.2026)

Dieser Abschnitt ist ein technische **Implementierungsrekord**, kein Entscheid und keine Freigabe.
§6 und §10 bleiben leer; keine Signatur, kein Reviewer, kein Review-Datum wurde ergänzt oder
verändert. Alles Messen in diesem Abschnitt erfolgte read-only gegen `orbis`/`dev_omop`; es wurde
nichts geschrieben.

### 13.1 Was jetzt existiert (Code), und was weiterhin fehlt

Existiert: `mappings/condition_occurrence_mapping.json` als **pending/inert Scaffold** —
`approval.status` pending, `signed_by`/`signed_at` null, `terminology_activatable` false, alle zwölf
Regelvorschläge CD-D1 … CD-D12 mit `approval_status` pending, genau ein Registry-Record für den
Typ-Concept-Vorschlag 32020 („EHR encounter diagnosis", Vocabulary `Condition Type`, Klasse
`Condition Type`) mit `approval_status` pending, ohne `reviewed_by`/`reviewed_at`, gepinnt auf
`"Condition Type unversioned (measured 2026-12-22)"` (die installierte Vocabulary-Zeile hat `NULL`
als Version, §12.1); `version_compatibility` mit 25 pending Catalog-Versionen und 0 bestätigten
(CD-D6: ein identischer Code-String beweist nie Versionskompatibilität). Existiert ferner:
`shared/condition_occurrence_mapping.py` (Adapter: Konfigurationsvalidierung, Blocker-Bericht,
Approval-Gate, `(Code, Version)`-Cache, CD-D12-Dolch-Regel standardmäßig AUS),
`transform/condition_occurrence_transform.py` (CD-D1/D2/D3/D6/Kandidatenrahmen),
`validation/condition_occurrence_validation.py` (16-Spalten-Contract, NOT-NULL-Wächter, CD-D5/D7/D8/D9/D10-Prüfungen),
Erweiterungen in `reporting/condition_report.py` (nur Aggregate) und
`extract/condition_occurrence_postgres_extract.py::extract_condition_case_windows` (CD-D3-Fenster, read-only).
**Fehlt weiter: jeder Loader.** `load/condition_occurrence_load.py` existiert nicht und wird von
Tests in diesem Zustand gehalten; ebenso bleiben `tests/condition_rule_examples.py` in `tests/` und
werden von `transform/` nie importiert.

### 13.2 Gate-Semantik (maschinen_geprüft)

Während §10 nicht unterzeichnet ist: `resolve_approved_condition_concepts` wirft (Blocker u. a.
`approval:cd_decisions_pending_in_dossier_section_10`,
`condition_type_concept_id:proposal_not_approved`, `reviewer_identity_missing`,
`proposed_rules:open(CD-D1 … CD-D12)`, `version_compatibility:catalog_versions_unconfirmed(count=25)`,
`status:terminology_not_activatable_reviewer_flag_missing`); der Transformer schreibt **kein**
Concept (alle Concept-Spalten bleiben null, Zustand `approval_gate_closed_no_concept_applied`);
32817 (VISIT-Typ-Concept) wird vom `ApprovedConditionConcepts`-Datentyp grundsätzlich abgelehnt
(CD-D9); ein Concept `0` bleibt immer `pending_review` (CD-D5); wegen NOT NULL von
`condition_start_date` (§12.4) ist eine Kandidatin ohne Datum nie ladebereit, sondern ausgeschlossen
und gezählt (CD-D3).

### 13.3 Contract = gemessene installierte Form

Die Spaltenschnittstelle spiegelt die gemessenen 16 installierten Spalten (§12.4). Ausdrücklich
festgehalten: die installierte Form ist die **v5.3-Form**, nicht v5.4 — sie hat `stop_code`,
`verified_status` und `verify_source` **nicht**, trägt dafür `condition_status_source_value`, und
alle Kennungsspalten sind `INTEGER`, nicht `BIGINT`. Eine v5.4-only-Spalte darf durch diese
Pipeline nie ergänzt werden (dieselbe Disziplin wie die Sechs-Spalten-Abweichung bei `care_site`).

### 13.4 Messender Leselauf (read-only, 22.12.2026, 5 Personen, Obergrenze unverändert ≤ 100)

Kettenlauf Extraktion → Transformation → Validierung → Bericht, ohne jeden Schreibpfad:
62 Fälle, 110 Diagnosezeilen, 180 Klassifizierungen, 62 Fallfenster. Kandidatenrahmen: 166 aktiv /
14 storniert (CD-D1), Datumszustand 84 × `innerhalb des Fallfensters` und 96 ×
`Offener-Fall-Untergrenze` (CD-D3; 0 verworfen), Elternbesuch 180 × im Ziel fehlend (CD-D8 —
VISIT-Stichprobe der Ziel-Tabelle ist winzig, §12.4), keine ID-Konflikte (CD-D10). Pro-Code-Auflösung
(47 verschiedene Codes, Deckel 200 unverändert): 172 Zeilen mit eindeutigem Standard-Ziel, 8 Zeilen
außerhalb der Condition-Domäne, 0 mehrdeutig in dieser Stichprobe; Versionskompatibilität 180/180
`pending` (CD-D6 — nichts bestätigt). **Angewandte Concepts: 0. Ladebereit: 0. Geschriebene Zeilen: 0.**

### 13.5 Prüfsuite

`python -m pytest tests`: 555 passed / 11 übersprungen (Stand 22.12.2026; nach der Freigabe und
dem Ketten-Runner: **569 passed / 11 skipped**). Die früheren
Abwesenheits-Guard-Tests sind umgeschrieben auf: Mapping-Datei existiert, ist aber pending/inert ohne
Reviewer-Identität, Loader fehlt, Rule-Beispiele bleiben test-only. Approvtes Verhalten wird
ausschließlich mit injizierter synthetischer Konfiguration geprüft; keine Prüfung ändert eine
ausgelieferte Datei.

### 13.6 Was offen bleibt

An §8, §9, §10 ändert dieser Abschnitt nichts: die zwölf Regeltexte brauchen weiter die
namensnennende Bestätigung; §6 und §10 bleiben leer. Die Pro-Code-Auflösung der 100-Personen-Stichprobe
überschreitet den Pro-Code-Deckel (≈1143 verschiedene Codes > 200) und bleibt darum auf strukturelle
Läufe (ohne Vocabulary-Lesungen) plus kleine Auflösungen bei ≤ 20 Personen beschränkt.

*(Nachtrag 22.12.2026: Der vorletzte Satz ist durch §14 überholt — §6 und §10 sind durch die
elektronische Bestätigung von Egor Porotikov gefüllt. Der Rest des Abschnitts bleibt als Rekord der
Phase-3-Maschinerie gültig.)*

---

## 14. Freigabeübersicht (22.12.2026) — Scope, Einschränkungen, verbleibende Blocker

Grundlage: ausdrückliche Erklärung von **Egor Porotikov** am 22.12.2026: *„Ich, Egor Porotikov,
bestätige CD-D1 bis CD-D12 mit den genannten Einschränkungen. Condition Type Concept 32020 ist für
fallbezogene EHR-Diagnosen freigegeben."* Damit ist §10 vollständig gezeichnet und das
Approval-Gate in `mappings/condition_occurrence_mapping.json` auf `approved` gesetzt (Reviewer-
Felder aus §10, keine erfundene Identität).

### 14.1 Freigegeben (konkret)

| # | Entscheidung | Scope |
| --- | --- | --- |
| CD-D1 | Aktive Klassifizierungen aller zwölf Arten werden geladen; Storno nie | Population wie gemessen (29.670.401 aktive Zeilen) |
| CD-D2 | Kein Ranking über `hauptneben`; Mehrfach-H-Fälle bleiben vollständig | reine Annotation, keine Auswahl |
| CD-D3 | `condition_start_date = feststdatum` mit Plausibilität + Fenster bei abgeschlossenen Fällen; offene Fälle nur Untergrenze | **NOT NULL: NULL-Datum ⇒ Zeile wird nie geladen, nur gezählt** |
| CD-D4 | Ohne gültiges Condition-Concept wird nicht geladen | Anteil gemessen 17,11 % (Kapitel Z-lastig) |
| CD-D5 | Mehrdeutig / kein `Maps to` / fehlender Code ⇒ Concept 0 + `pending_review`; **keine Auswahl aus mehreren Zielen** | Source-Text bleibt immer erhalten |
| CD-D6 | Auflösung nur gegen `ICD10GM 2026`; Source-Code mit Katalogversion im `condition_source_value` | **bestätigte Katalogversion = 43; keine historische Version ist bestätigt** |
| CD-D7 | `condition_status_concept_id` bleibt NULL | Statustabelle wurde nicht geliefert |
| CD-D8 | `visit_occurrence_id = fallid` nur bei vorhandenem Elternbesuch im Ziel | loaderseitig durchzusetzen (0 FK in der Zieltabelle) |
| CD-D9 | `condition_type_concept_id = 32020` („EHR encounter diagnosis") | **Geltungsumfang: fallbezogene EHR-Diagnosen (alle zwölf aktiven Arten); nie aus Einrichtungs-/Abteilungsnamen; 32817 verboten** |
| CD-D10 | `condition_occurrence_id = falldiagartid` (Identität); Doppelung = Konflikt, nie Update | Bereich 10.023 … 39.238.164, 32-Bit-fest |
| CD-D11 | die genannten Spalten bleiben ungenutzt | — |
| CD-D12 | Regel bestätigt (ein führendes `*`/`-` nach fehlendem Treffer) | **Aktivierung AUS**; Einschalten nur als ausdrücklicher Einzelschritt |

### 14.2 Ausdrücklich NICHT freigegeben / offen

1. **Keine Ladeautorisierung.** Kein Loader existiert; die Regel-Freigabe erlaubt kein Insert. Der
   erste reale Write braucht einen eigenen, autorisierten Einzelsatzpfad (AGENTS-Disziplin:
   `--execute` + Autorisierungsflag + `--row-limit 1` + Elternbesuch zuerst).
2. **Historische ICD-10-GM-Versionen (CD-D6).** Stand 22.12.2026 nach §10.1: Versionen 39–42
   (2022–2025) sind durch Egor Porotikov **begrenzt bestätigt** — nur Titel-unverändert-gegen-43
   **und** eindeutiges Standard-Ziel erhält ein Concept, alles andere bleibt `pending_review`
   (§16.2). Weiter je Version unbestätigt: 20 Katalogversionen (ids 10, 20, 21–38); deren Zeilen
   behalten Concept 0 mit `pending_review` und werden nie aufgrund von Code-Gleichheit geladen.
   Messgrundlage für weitere Stufen: §15 (Empfehlung B = 2014–2021), §16.3.
3. **Statustabelle (CD-D7).** Die 62 Kombinationen `diagartid × hauptneben × verdacht` sind nicht
   freigegeben; die Spalte bleibt NULL.
4. **Strip-Aktivierung (CD-D12).** Aus; betrifft 5.520 Zeilen (0,036 %), die bis dahin Concept 0
   behalten.
5. **Mehrdeutige Codes (CD-D5).** 677.936 aktive Zeilen; jede Einzelauswahl bräuchte eine eigene
   signierte Registry-Entscheidung.
6. **Vokabularpin.** `Condition Type` trägt installierte Versionszeichenkette NULL; der Pin
   „Condition Type unversioned (measured 2026-12-22)" ist technische Klammer, keine Freigabe. Eine
   installierte Versionsänderung bricht den Lauf absichtlich.

### 14.3 maschinelle Umsetzung der Freigabe (22.12.2026)

* `mappings/condition_occurrence_mapping.json`: `approval.status approved`, `signed_by
  Egor Porotikov`, `signed_at 2026-12-22`, `terminology_activatable true`, zwölf Regeln `approved`,
  Registry-Record 32020 `approved` mit `reviewed_by/reviewed_at` und Geltungsumfang,
  `version_compatibility` bestätigt `[43]` / offen 24, `dagger_strip_activation` auf
  `off_by_default`.
* `run_condition_occurrence_chain.py` (neu): dauerhafter **read-only** E2E-Runner
  (Extraktion → Transformation → Validierung → Bericht), `--mapping-mode shadow|approved`
  (Default `shadow`), `--person-limit` (Default 5, hartes Maximum 100), Pro-Code-Deckel 200 wie
  beim Readiness-Lauf. Kein `--execute`, keine Autorisierung, kein Datensatzkennzeichen, kein
  Loader-Import.

### 14.4 Messwerte des approved-Modus (read-only, 22.12.2026)

* **Gate-Verifikation gegen die installierte Vocabulary:** `resolve_approved_condition_concepts`
  prüft 32020 bei jedem approved-Lauf (Domain, Vocabulary, Klasse — die shared `Concept`-klasse
  wird dafür einzeln aus der installierten Tabelle gelesen — Gültigkeit, Versionspin) und
  liefert `by=Egor Porotikov at=2026-12-22`.
* **Standardstichprobe (5 kleinste Personen-Ids):** 180 Kandidaten, 47 Codes — **keine** Zeile
  trägt Katalogversion 43; compatibility 180/180 pending, angewandte Concepts 0, load_ready 0,
  writes 0. Das ist die CD-D6-Regel in Aktion, kein Fehler.
* **Versionsstichprobe (eine Person mit Version-43-Zeilen):** 137 Kandidaten, 21 Codes;
  **22 Zeilen** mit bestätigter Version 43 erhalten `condition_concept_id` + Typ-Concept 32020
  (against installierte Vocabulary validiert), 115 Zeilen historischer Versionen bleiben
  Concept 0 mit `pending_review`; **alle 22 aufgelösten Zeilen enden als `pending` mit
  `parent_visit_absent_cd_d8`** — die Ziel-`visit_occurrence` enthält 1 Zeile. Load_ready 0,
  writes 0. Populationsmessung: 1.477.711 aktive Zeilen (148.353 Personen) tragen Version 43,
  kleinste Personen-Id 119328.
* **100-Personen-Structural-Lauf:** 1.029 Fälle, 10.121 Klassifizierungen (9.201 aktiv,
  920 storniert, 186 Daten außerhalb des Falldensters verworfen); ohne Vocabulary-Lesung,
  0 Concepts, 0 writes.
* **Folge:** Vor einem load_ready-nachweisenden Lauf fehlen (a) die VISIT-Batch-Eltern im Ziel
   (CD-D8) und (b) — für historische Daten — die einzelnen Versionsbestätigungen nach CD-D6.
   Beides sind keine Rücknahmen der Freigabe.

### 14.5 Einzel-Load-Vorbereitung: Kandidatensuche (read-only, 22.12.2026, gemessen)

Vorgabe von Egor Porotikov vom 22.12.2026: einen Einzel-Load **vorbereiten** — Kandidat suchen,
Referenzkette read-only prüfen, Loader **entwerfen**, keinen Insert ausführen. Ergebnis (Evidenz
aggregiert in `data/output/condition_single_candidate.json`, Plan in
`docs/condition_single_load_plan.md`):

* **Kein Kandidat existiert gleichzeitig mit allen Voraussetzungen.** Die Ziel-`visit_occurrence`
  enthält genau **eine** Zeile (`visit_occurrence_id = 6350`, 9201/32817, 07.01.–26.01.2006); die
  Kette ist vollständig validiert: Fall 6350 (`falltyp = 2`, Fenster identisch) → PERSON 478695 im
  Ziel vorhanden. Damit lässt CD-D8 exakt diesen einen Fall als Elternbesuch zu.
* **Der konkrete Blocker:** alle 20 Klassifizierungen dieses Falls tragen
  **`diagtypid = 23`** (18 aktiv, 18 mit gültigem `feststdatum` im Fenster — CD-D1/CD-D3 erfüllt).
  Version 23 ist nicht bestätigt (bestätigt sind 39–43 nach §10.1/§16.1), also bleibt jede Zeile
  auf `catalog_version_pending_confirmation`; der approved-Kettenlauf über diese Person misst:
  67 Kandidaten, 0 angewandte Concepts, `held=0`, **load_ready 0**, writes 0.
* **Symmetrisch:** Personen mit bestätigten Versionen (z. B. die gemessene v43-Person mit 22
  angewandten Concepts) haben **keinen** Elternbesuch im Ziel (`parent_visit_absent_cd_d8`).
* **Weg zum Kandidaten (Plan §2, keine Abkürzung):** zuerst der *bestehende* authorisierte
  VISIT_OCCURRENCE-Einzel-Load für einen abgeschlossenen Fall mit Diagnose einer bestätigten
  Version (eigene VISIT-Autorisierung, Parent-First), danach die Kandidatensuche erneut — ein
  Kandidat ist erst eine Zeile, die den vollen approved-Engine-Pfad (inkl. Titel-Gate) als
   `load_ready` verlässt. Loader-Bau und Erst-Insert bleiben getrennte, namentlich zu erteilende
   Entscheidungen (§14.2 Punkt 1); an der Freigabe ändert dieser Abschnitt nichts.

### 14.6 Loader-Bau und read-only-Dry-run-Messung (23.12.2026, gemessen; Messprotokoll, keine Signatur)

Auf ausdrückliche Anweisung des Auftraggebers vom 23.12.2026 (Auftrag „CONDITION_OCCURRENCE –
FINALISIERUNG": Loader bauen, Dry-run prüfen, **Schreibfreigabe erfolgt separat**) wurden gebaut:

* `load/condition_occurrence_load.py` (Spiegelbild von `load/visit_detail_load.py`, eine Zeile pro
  Aufruf, Dry-run-Default `execute=False`, eine Transaktion, Referenz-Nachprüfung in der
  Schreibtransaktion, vorhandene Ziel-ID = Konflikt ohne Update) und
  `run_condition_occurrence_single_load.py` (`--classification-key` genau ein Schlüssel,
  Schreiben nur mit `--execute` **und** `--authorize-single-condition-load`, kein `--row-limit`,
  kein Bulk, Kandidat nur über den vollen approved Pfad: signierte Gate + Titel-Gate + Validator).
* Die Guard-Tests auf Loader-Abwesenheit (`tests/test_condition_readiness.py`,
  `tests/test_condition_rule_demonstration.py`) wurden auf die neue Realität umgeschrieben: der
  Loader existiert, seine Fesseln (Dry-run-Default, Doppel-Flag, keine Bulk-Option, genau ein
  INSERT, 16-Spalten-Vertrag) sind jetzt selbst geprüft. 26 neue synthetische Offline-Tests
  (`tests/test_condition_single_load.py`, SQLite, ohne `.env`); Gesamtstand 677 Passed / 11
  skipped. Kein echter Insert wurde ausgeführt.
* **Nachmessung der installierten Zieltabelle (23.12.2026, read-only):** 16 Spalten unverändert;
  jetzt zusätzlich Primary Key `xpk_condition_occurrence` über `condition_occurrence_id` und acht
  FK auf `concept`/`person`/`provider`/`visit_detail`/`visit_occurrence` — die §12-Messung vom
  22.12. („keine Fremdschlüssel") ist damit überholt; Zeilenzahl unverändert 0. Die
  Loader-Guards bleiben trotzdem alle selbst durchgesetzt.
* **Read-only-Einzel-Dry-run (23.12.2026, gegen echte Schemas, `SET TRANSACTION READ ONLY`):**
  SQL-Präfilter auf dem geprüften Elternfall 6350 liefert exakt die zehn 2006-Paar-Schlüssel
  (15132, 15133, 15134, 15135, 27985, 28028, 28029, 28030, 62510, 62511); der volle
  approved-Pfad des neuen Runners über Schlüssel 15132 misst: 1 Treffer in `load_ready`,
  Person-Gesamt `load_ready=10`, Gate `approved_by=Egor Porotikov`, `approved_at=2026-12-22`,
  `dry_run=True`, `loaded_rows=0`, Ziel-Zahl nach dem Lauf unverändert
  (`condition_occurrence` 0; Eltern-`visit_occurrence` weiterhin genau 1).
  Laufzeit ≈ 126 s (Vokabular-Lesungen pro Code, wie in §13 dokumentiert).
* **Offen bleibt die Erst-Insert-Autorisierung** — eine eigene namentliche Entscheidung; erst mit
  ihr darf der Doppel-Flag-Pfad (`--execute --authorize-single-condition-load`) tatsächlich
  schreiben. Bis dahin ist jede Ausführung dieses Runners ohne beide Flags ein Dry-run.

### 14.7 Erst-Execute dokumentiert: erster erfolgreicher Einzel-Load (23.12.2026, Messprotokoll, keine Signatur)

Der Auftraggeber hat am 23.12.2026 auf seine eigene, separierte namentliche Schreibautorisierung
hin den ersten Execute ausgeführt (`loaded_rows=1`). Die folgende Nachmessung (read-only,
aggregiert, ohne personenbezogene Kennungen) dokumentiert das Ergebnis; sie ist kein Siegel und
erteilt keine weiteren Schreibrechte.

* **Geladene Zeile (read-only verifiziert):** genau **1** Zeile in `dev_omop.condition_occurrence`;
  `condition_concept_id = 439314` (Ziel eines der vier nach §17.6 paarweise bestätigten
  2006-Mappings), `condition_type_concept_id = 32020`, `condition_status_concept_id` NULL (CD-D7),
  `condition_start_date` und `condition_source_value` gesetzt; der volle approved Pfad war
  durchlaufen (Gate gegen installiertes Vocabulary, Titel-Gate des Paars, Validator).
* **Referenzen:** PERSON-Referenz gültig und gleich der Person des Elternbesuchs;
  `visit_occurrence_id` = der geprüfte Elternbesuch (§14.5); Eltern-`visit_occurrence` weiterhin
  genau 1 Zeile. CD-D8/CD-D9/CD-D10 sind damit an der echten Zielzeile bestätigt.
* **Wiederholungs-Dry-run über denselben Schlüssel (unabhängig nachgemessen):**
  `dry_run=True`, `existing_id_conflicts=1`, `loaded_rows=0`, Ziel unverändert 1 Zeile —
  vorhandene ID bleibt Konflikt, nie Update; die Idempotenz-Guards wirken in der Produktion.
* **Status damit:** **CONDITION_OCCURRENCE-Einzel-ETL erfolgreich und gemessen.**
  Nicht erteilt und unverändert offen: Bulk-Freigabe (nirgends implementiert), Freigaben für die
  übrigen neun `load_ready`-Paarzeilen (jede braucht eine eigene namentliche
  Einzel-Autorisierung), Bestätigung von Version 23 über die vier Paare hinaus, Freigabe
  sonstiger 2006-Codes oder sonstiger Katalogversionen, CD-D7-Status-Concept (bleibt NULL).

---

## 15. ICD-10-GM-Versionsvergleich 2004–2025 gegen 2026 (read-only, gemessen 22.12.2026)

Auftrag: Klärung der in §14.2 Punkt 2 offenen Frage — welche Codes der historischen
ORBIS-Katalogversionen (2004–2025) gegenüber ICD10GM 2026 unverändert sind, entfernt oder neu
definiert wurden, wie viele Ziele ein `Maps to` liefert und was nach einer etwaigen
Versionsbestätigung automatisch mappbar wäre. **Dieser Abschnitt bestätigt keine Version** —
Bestätigungen setzt allein die Entscheidungsträgerin namentlich in §10 (und maskinell in
`version_compatibility`).

### 15.1 Werkzeug und Vergleichsgrundlage

Dauerhaftes, read-only Werkzeug (neu): `run_condition_icd_version_comparison.py` mit
`extract/condition_icd_version_extract.py`, `reporting/icd_version_report.py` und
`tests/test_icd_version_comparison.py` (21 Tests, synthetisch). Kein `--execute`, keine
Autorisierung, kein Kennzeichen; Aggregate gegen `orbis`/`dev_omop` in `read_only_connection`;
Report-CSV nur unter `data/output` (`icd_version_comparison.csv`).

Vergleichsgrundlage für die historischen Versionen: **die ORBIS-Kataloge selbst**
(`orbis.diagnosen` je `diagtypid`). Messung 22.12.2026: pro Version genau eine Zeile je Code,
15.127 (2004) bis 16.905 (2026) Codes, Titel (`diagbez`) in 100 % der Zeilen gefüllt — die
Kataloge sind die Importe des jeweiligen amtlichen Jahressystems und darum eine legitime
historische Referenz. Die OMOP-Klassen werden gegen das installierte **`ICD10GM 2026`**
gemessen (einzige installierte ICD-10-GM-Vocabulary). Vorbehalt: Titel-Vergleich heißt
ORBIS-Text gegen ORBIS-Text (Version zu Version); amtliche BfArM-Dateien liegen in diesem Repo
nicht vor und wären nur als zusätzliche Grundlage denkbar.

Zwei Messdimensionen bleiben getrennt, weil sie verschiedene Fragen beantworten:

* **Vocabulary-Klassen** (Zeilen gewichtet, Definitionsanker = §12.2): eindeutiges Standard-Ziel /
  mehrere Ziele / kein `Maps to` / nur verworfen / domänenfremd / Code fehlt;
* **Katalog-Klassen** (Codes und Zeilen, gegen Katalog 43): unverändert (Titel gleich), Titel
  geändert (Neudefinitions-Signal), im Referenzkatalog entfernt.

### 15.2 Messwerte (22 Versionen, 14.461.102 genutzte `fall_diagnosen`-Zeilen)

„blockiert(v)" = nur verworfen + Code fehlt (das, was die Version selbst verantwortet);
„blockiert(s)" = domänenfremd + kein `Maps to` — diese beiden Klassen hängen **allein** am
installierten Vokabular und sind für jede Version identisch zu erwarten; sie sind kein Argument
gegen eine Versionsbestätigung. Entfernte-Zeilen-Spalten: Zeilen mit Codes, die Katalog 43 nicht
mehr führt, und wie sie im installierten Vokabular stehen.

| id | Version | Zeilen | eindeutiges Ziel | blockiert(v) | blockiert(s) | mehrdeutig | Katalog unv./geänd./entf. | entfernte Zeilen mit Ziel | davon verworfen | Stufe |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 21 | 2004 | 13 | 84,62 % | 0,00 % | 15,38 % | 0,00 % | 13.213 / 1.471 / 443 | 0 / 1 | 0 | C |
| 22 | 2005 | 7.342 | 79,05 % | 5,22 % | 13,10 % | 2,63 % | 13.853 / 1.039 / 386 | 471 / 803 | 310 | C |
| 23 | 2006 | 519.954 | 82,18 % | 3,05 % | 12,56 % | 2,21 % | 13.975 / 1.046 / 360 | 25.912 / 43.607 | 15.696 | C |
| 24 | 2007 | 560.986 | 80,93 % | 3,29 % | 13,53 % | 2,25 % | 14.104 / 1.011 / 340 | 27.531 / 48.441 | 18.374 | C |
| 25 | 2008 | 582.376 | 80,26 % | 3,46 % | 14,06 % | 2,22 % | 14.146 / 1.013 / 339 | 21.287 / 44.183 | 20.024 | C |
| 26 | 2009 | 616.892 | 79,91 % | 3,09 % | 14,19 % | 2,80 % | 14.389 / 821 / 313 | 22.510 / 44.060 | 18.514 | C |
| 27 | 2010 | 650.674 | 80,54 % | 1,79 % | 14,86 % | 2,82 % | 14.526 / 779 / 293 | 23.494 / 38.513 | 11.170 | C |
| 28 | 2011 | 632.997 | 80,76 % | 1,69 % | 14,76 % | 2,79 % | 14.665 / 713 / 255 | 19.412 / 32.997 | 10.461 | C |
| 29 | 2012 | 643.141 | 80,46 % | 1,68 % | 15,26 % | 2,61 % | 14.683 / 709 / 251 | 17.912 / 31.489 | 10.751 | C |
| 30 | 2013 | 691.070 | 80,21 % | 0,41 % | 16,85 % | 2,52 % | 15.034 / 429 / 205 | 17.650 / 23.218 | 2.778 | C |
| 31 | 2014 | 744.506 | 79,58 % | 0,41 % | 17,39 % | 2,62 % | 15.119 / 361 / 208 | 19.104 / 25.831 | 2.929 | B |
| 32 | 2015 | 723.541 | 80,14 % | 0,31 % | 16,89 % | 2,66 % | 15.214 / 352 / 195 | 15.953 / 20.532 | 2.092 | B |
| 33 | 2016 | 741.043 | 80,33 % | 0,34 % | 16,79 % | 2,53 % | 15.456 / 190 / 175 | 16.098 / 19.417 | 2.292 | B |
| 34 | 2017 | 761.718 | 80,70 % | 0,33 % | 16,48 % | 2,48 % | 15.615 / 167 / 148 | 16.192 / 19.574 | 2.293 | B |
| 35 | 2018 | 774.373 | 81,50 % | 0,32 % | 15,80 % | 2,37 % | 15.769 / 158 / 132 | 16.009 / 19.457 | 2.287 | B |
| 36 | 2019 | 812.165 | 81,73 % | 0,24 % | 15,63 % | 2,40 % | 15.866 / 151 / 109 | 15.006 / 17.919 | 1.882 | B |
| 37 | 2020 | 776.251 | 76,42 % | 0,26 % | 21,26 % | 2,06 % | 15.896 / 127 / 108 | 12.040 / 14.227 | 1.392 | B |
| 38 | 2021 | 805.482 | 74,52 % | 0,24 % | 23,24 % | 2,00 % | 16.049 / 50 / 134 | 10.689 / 12.877 | 1.384 | B |
| 39 | 2022 | 827.615 | 75,24 % | 0,04 % | 22,53 % | 2,19 % | 16.534 / 27 / 68 | 8.839 / 9.624 | 0 | **A** |
| 40 | 2023 | 818.263 | 79,75 % | 0,05 % | 17,93 % | 2,27 % | 16.699 / 25 / 32 | 5.974 / 6.617 | 0 | **A** |
| 41 | 2024 | 878.495 | 80,61 % | 0,03 % | 16,90 % | 2,46 % | 16.756 / 13 / 24 | 4.891 / 5.786 | 0 | **A** |
| 42 | 2025 | 892.205 | 80,10 % | 0,03 % | 17,34 % | 2,52 % | 16.789 / 12 / 16 | 3.466 / 4.656 | 0 | **A** |

Referenz selbst (id 43, §12.2): eindeutiges Ziel 80,43 %. Der Katalog-Deckel der alten Versionen
(15.127 Codes 2004 vs. 16.905 2026) erklärt sich durch den amtlichen System-Ausbau; die
Veränderungsanteile sinken mit dem Alter der Version durchgehend (Titeländerung: 1.471 Codes 2004
→ 12 Codes 2025; entfernt: 443 → 16).

### 15.3 Was die Messung bedeutet

1. **Katalog-Entfernung ist kein OMOP-Blocker.** Von den Zeilen mit Codes, die Katalog 43 nicht
   mehr führt, haben im installierten Vokabular 60–92 % trotzdem ein eindeutiges Standard-Ziel
   (2022: 8.839 von 9.624); ab Version 2022 ist **keine** Zeile „nur verworfen". Der Resolver
   (shared `ConditionCodeResolver`) löst pro `(Code, Katalogversion)` gegen das installierte
   `ICD10GM 2026` — die Frage, ob der ORBIS-Katalog 43 den Code noch listet, ist dafür
   gleichgültig; CD-D6 bleibt als Bedingung an die bestätigte Version geknüpft, nicht an den Katalog.
2. **Der versionsspezifisch blockierende Anteil ist tiny:** 2022–2025 je ≤ 0,05 % („nur verworfen"
   + „fehlt"), 2014–2021 ≤ 0,41 %, 2004–2013 bis 5,22 %. Was zusätzlich „nicht mappbar" bleibt,
   ist domänenfremd/kein `Maps to` — versionsunabhängig und identisch bei 2026 (CD-D4/CD-D5-Pfad).
3. **Nach einer Versionsbestätigung mappt der Resolver nur das, was ohnehin eindeutig ist** —
   mehrdeutige Codes (2,0–2,8 %) bleiben pro Code `pending_review` (CD-D5), fehlende/verworfene
   ebenfalls. Versionsbestätigung ≠ Pauschal-Mapping.
4. **Auto-mappbar nach Bestätigung** = Spalte „eindeutiges Ziel" (74,5–82,2 %); der Rest der
   Zeilen ändert sich durch die Bestätigung nicht.

### 15.4 Empfehlung (Empfehlung, keine Freigabe)

Stufen (Schwellen des Werkzeugs: v-blockiert ≤ 0,2 % und Titeländerung ≤ 1,5 % ⇒ A; ≤ 1,0 % und
≤ 5,0 % ⇒ B; sonst C):

* **Stufe A — Bestätigung empfohlen: 2022, 2023, 2024, 2025 (ids 39–42).** Versionsspezifisch
  blockierend ≤ 0,05 %, Titeländerung ≤ 0,7 %, keine verworfenen Zeilen. Bestätigbar mit
  namentlichem §10-Nachtrag je Version; der Rest der Zeilen bleibt ohnehin, wie er ist.
* **Stufe B — Bestätigung mit dokumentierter Nachmessung: 2014–2021 (ids 31–38).**
  Versionsspezifisch ≤ 0,41 %, aber Titeländerungsanteil 0,1–3,3 % (semantische Stichprobe vor
  Bestätigung) und 2013 (id 30) grenzwertig (5,63 % — wie Stufe B zu behandeln, Schwelle 5 %).
* **Stufe C — Einzelfallprüfung: 2004–2012 (ids 21–29).** Titeländerung 6–15 %, verworfene Zeilen
  bis 3,5 % (2008), 2004 praktisch ungenutzt (13 Zeilen — eine Bestätigung lohnt nicht, die 13
  Zeilen bleiben `pending_review`).

Unabhängig von der Stufe gilt weiter: bestätigte Versionen ändern nothing an CD-D5/CD-D8, kein
Loader existiert, und `dagger_strip_activation` bleibt aus.

### 15.5 Was dieser Lauf nicht getan hat

`auto_confirmed_versions: []`, `writes_performed: 0`; `version_compatibility` der
Mapping-Konfiguration wurde nicht gelesen und nicht geschrieben (Guard-Tests). Offene
Entscheidungsfragen an die Entscheidungsträgerin: (1) Stufe-A-Bestätigung für ids 39–42 (§10-
Nachtrag), (2) ob amtliche BfArM-Dateien als zweite Vergleichsgrundlage geliefert werden sollen,
(3) ob die Stufe-B-Stichproben (Titeländerungen 2014–2021) semantisch geprüft werden sollen,
bevor ids 31–38 drankommen.

*(Nachtrag 22.12.2026: Zu (1) und (2) liegt die Vorbereitung in §16 vor — Auftrag von
Egor Porotikov vom 22.12.2026: „Bitte die gezielte Freigabe der Versionen 2022–2025 vorbereiten."
Dieser Auftrag ist die Beauftragung der Vorbereitung, nicht die fachliche Bestätigung selbst.)*

*(Zweiter Nachtrag 22.12.2026: Zu (1) liegt die namentliche Bestätigung jetzt in §10.1, die
maschinelle Umsetzung ist in §16.5 abgearbeitet. Offen bleiben (2) — die amtlichen BfArM-Dateien
(§16.6) sind weiterhin nicht geliefert — und (3) die semantische Stichprobe der Titeländerungen
2014–2021 vor einer etwaigen Stufe B.)*

---

## 16. Freigabevorlage CD-D6 Stufe A — Katalogversionen 39–42 (vorbereitet 22.12.2026; **bestätigt 22.12.2026 → §10.1**)

**Status seit 22.12.2026:** Egor Porotikov hat mit Chat-Erklärung „Ich, Egor Porotikov, bestätige am
22.12.2026 die begrenzte CD-D6-Freigabe gemäß §16.1." bestätigt; die Bestätigung ist als **§10.1**
aufgenommen und maschinell umgesetzt (`confirmed_catalog_version_ids = [39, 40, 41, 42, 43]`,
pflichtmäßiges Titel-Gate, Checkliste §16.5 abgearbeitet). Die Absätze unterhalb dieses Standes
beschreiben den Vorlagenstand (Historie) — rechtlich maßgeblich ist §10.1 mit §16.1/§16.2.

**Rechtsstand beim Schreiben dieser Vorlage:** `version_compatibility` bestätigt ausschließlich
Version 43; die Sichten 39–42 bleiben `pending_review`. Diese Vorlage aktiviert nichts: sie
hält die Evidenz (§15, plus unten gemessenes Messkreuz), den zur Bestätigung vorgeschlagenen
Regeltext und die offenen Risiken fest. Die Bestätigung selbst leistet allein die
namensnennende Erklärung — bei Abgabe wird sie als **§10.1** in §10 aufgenommen; der
Vorschlagstext dafür steht in §16.1. Erst nach dieser Aufnahme folgt die maschinelle Umsetzung
nach §16.5.

### 16.1 Vorgeschlagener §10-Nachtrag (Vorschlagstext — so bestätigt; Aufzeichnung in §10.1)

> *„Ich, Egor Porotikov, bestätige am ____ (Datum) die Katalogversionen 39 (ICD-10-GM 2022),
> 40 (ICD-10-GM 2023), 41 (ICD-10-GM 2024) und 42 (ICD-10-GM 2025) für die
> CONDITION_OCCURRENCE-Auflösung mit folgender Maßgabe: Eine Zeile dieser Versionen erhält
> automatisch ein `condition_concept_id` und das Typ-Concept 32020 nur dann, wenn ihr Code im
> Katalog der Referenzversion 43 (`ICD-10-GM Version 2026 (BfArM)`) **mit unverändertem Titel**
> geführt wird **und** im installierten `ICD10GM 2026` auf genau ein gültiges Standard-Concept
> der Domain Condition abgebildet wird. Jeder andere Code dieser Versionen — insbesondere Codes
> mit geändertem Titel, im Referenzkatalog entfernte Codes, mehrdeutige Codes, verworfene oder
> fehlende Codes — bleibt Concept 0 mit `pending_review`. An CD-D1 bis CD-D12 in ihrer
> freigegebenen Fassung ändert diese Bestätigung nichts."*
>
> Bestätigt durch: ____________________  Datum: ____________

### 16.2 Geltungsumfang der Bestätigung (exakt)

* Nur Zeilen mit `diagtypid` ∈ {39, 40, 41, 42}; im Übrigen unverändert CD-D1 (aktive
  Klassifizierungen), CD-D3 (Datumsregeln), CD-D8 (Elternbesuch im Ziel), CD-D10 (Id-Identität).
* **Automatisch zuordenbar** = beide Bedingungen zugleich: (a) Code in Katalog 43 mit
  normalisiert gleichem Titel (`diagbez`, lower/trim/Kollaps); (b) genau ein gültiges Standard-
  `Maps to`-Ziel Condition im installierten `ICD10GM 2026` (CD-D5-Regel im Sinne von eindeutig).
* **Zurückgestellt** (Concept 0, `pending_review`): Titel geändert; im Referenzkatalog entfernt;
  mehrdeutig; `Maps to` ohne Standard-Ziel; nur verworfen; Code fehlt. Die zurückgestellten
  Titeländerungen und entfernten Codes sind ausdrücklich als „fachlich zu prüfen" behandelt,
  auch wenn das installierte Vokabular sie abbilden könnte.
* Unangetastet: CD-D7 (Status NULL), CD-D12 (Strip aus), 32020-Umfang (§14), Loader-Verbot.

### 16.3 Gemessener Umfang der Stufe A (read-only, 22.12.2026, Zeilen gewichtet)

Messkreuz aus `orbis.diagnosen` (Titel gegen Katalog 43) × installiertes `ICD10GM 2026`:

| id | Version | Zeilen | **auto: unverändert + eindeutig** | Titel geändert + eindeutig (zurück) | mehrdeutig (unverändert) | strukturell/sonstige (unverändert) | entfernt (zurück) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 39 | 2022 | 827.615 | **608.125 (73,48 %)** | 5.696 (0,69 %) | 18.029 (2,18 %) | 186.138 (22,49 %) | 9.624 (1,16 %) |
| 40 | 2023 | 818.263 | **640.563 (78,28 %)** | 6.034 (0,74 %) | 18.584 (2,27 %) | 146.465 (17,90 %) | 6.617 (0,81 %) |
| 41 | 2024 | 878.495 | **700.483 (79,73 %)** | 2.749 (0,31 %) | 21.638 (2,46 %) | 147.839 (16,83 %) | 5.786 (0,66 %) |
| 42 | 2025 | 892.205 | **708.491 (79,41 %)** | 2.738 (0,31 %) | 22.511 (2,52 %) | 153.809 (17,24 %) | 4.656 (0,52 %) |

Ankerprobe: unverändert-eindeutig + geändert-eindeutig + entfernt-eindeutig = §15-Spalte
„eindeutiges Ziel" je Version (39: 608.125 + 5.696 + 8.839 = 622.660 ✓).

### 16.4 Verbleibende Risiken und Grenzen der Bestätigung

1. **Titeländerungen 0,31–0,74 % der Zeilen** bleiben zurückgestellt; ob eine einzelne geänderte
   Beschreibung fachlich identisch ist, entscheidet der Einzelfall, nicht die Code-Gleichheit.
2. **Entfernte Codes (0,52–1,16 %)** bleiben zurückgestellt, obwohl 92 % (2022: 8.839/9.624) ein
   eindeutiges Vokabular-Ziel hätten. Wer sie trotzdem mappen will, braucht eine separate,
   ausdrücklich formularierte Erweiterung dieser Bestätigung.
3. **Mehrdeutige 2,2–2,5 %** und **strukturell nicht mappbare 16,8–22,5 %** (domänenfremd, kein
   `Maps to`) ändert die Bestätigung nicht — CD-D4/CD-D5 unverändert, gleiche Anteile bei 2026.
4. **BfArM-Kreuzprüfung steht noch aus** (§16.6): Die Titel-Gleichheit beruht auf dem
   ORBIS-Import, nicht auf dem amtlichen Original. Solange die Original-Dateien nicht
   gegeneinander geprüft sind, ist die Titel-Bedingung so stark wie der Import.
5. **Kein Loader, keine Ladeautorisierung** — die Bestätigung entsperrt nichts Schreibbares.
6. Bestätigte Versionen ändern nichts an CD-D1…CD-D12, am Vokabular-Pin oder an `dagger_strip_activation`.

### 16.5 Maschinelle Umsetzung (Checkliste — abgearbeitet 22.12.2026 nach der Bestätigung)

* ~~§10.1 mit der ausgefüllten Erklärung aufnehmen; §6-Signaturblock ergänzen.~~ **erledigt:**
  §10.1 aufgenommen (Chat-Erklärung wie in §10 üblich aufgezeichnet); der §6-Signaturblock bleibt
  wie bei der Regelbestätigung in §10 bewusst leer — die Bestätigung steht in §10.1.
* ~~Mapping-Liste~~ **erledigt:** `confirmed_catalog_version_ids [39, 40, 41, 42, 43]`, offene Liste
  auf 20 reduziert (ids 10, 20, 21–38), `title_gate`-Block mit `mandatory: true` — als Konsequenz
  der Bestätigung, nicht vorausgriffig.
* ~~Engine-Titelbedingung~~ **erledigt:** Titelzustand je (Code, Version) gegen Katalog 43 wird vor
  Anwendung geprüft (Pflicht-Gate, nie abschaltbar); zurückgestellte Zeilen tragen den Pending-Grund
  `code_changed_or_removed_vs_reference_cd_d6a`, ungeprüfte Paare bleiben sicherheitshalber gehalten.
* ~~Re-Messung~~ **erledigt:** approved-Kettenlauf read-only (5 Personen): 187 Titel-Paare geprüft,
  20 Konzepte angewandt (alle Titel unverändert + eindeutig), `held=0`, `load_ready=0`, writes=0;
  dieselbe Stichprobe enthält keine v43-Zeilen, die 20 angewandten Konzepte stammen aus 39–42.
* ~~Guard-Tests~~ **erledigt:** bestätigte Liste, Gate-Pflicht (`Loader`, `from_config`,
  Adapter-Blocker), Halte-Semantik inkl. Fail-closed bei fehlendem Titelzustand, Referenzversion nie
  gegatet — Suite 613 passed, 11 skipped.

### 16.6 Zweite Vergleichsgrundlage BfArM (vorbereitet, ungenutzt)

Neu: `extract/bfarm_icd_reference.py` — Parser für das amtliche `Systematisches Verzeichnis`
(`ICD10GM_<jahr>.xml`, `<ICD-Code code=…>/<Titel>`), Aggregat-Vergleich gegen die ORBIS-
Katalogversion (`compare_bfarm_to_orbis`: gleich/umbenannt/nur-in-einer-Seite, **nur Zahlen,
nie Codes**), Jahresschlüssel 2022→39 … 2025→42, 10 synthetische Tests
(`tests/test_bfarm_icd_reference.py`). Status: **gegen kein Original_datei getestet** — das
Ergebnis bleibt bis zur Anlieferung und Reconciliation mit `verified_against_original_file:
false` gekennzeichnet. Kein Download, keine Datenbank, keine Writes im Modul (Guard-Test).

## 17. Freigabevorlage CD-D6 — Code-ebene Evidenz für diagtypid 23 (ICD-10-GM 2006) (Mechanismus gebaut; alle vier Paare CD-23-A1…A4 am 22.12.2026 namentlich von Egor Porotikov bestätigt — Version 23 **im Übrigen NICHT freigegeben**)

Auftrag von Egor Porotikov vom 22.12.2026: prüfen, ob die Diagnosen des vorhandenen
Elternfalls (Zielbesuch §14.5) sicher auf Standard-Concepts mappen — **ohne** pauschale
Freigabe der Version 23; `confirmed_catalog_version_ids` bleibt `[39, 40, 41, 42, 43]`.
Alle Abfragen read-only; Evidenz aggregiert in `data/output/condition_v23_code_review.json`
(gitignore-te; die namentliche Code-Liste liegt dort und künftig nur in der
Maschinen-Konfiguration, nicht in diesem Dossier).

### 17.1 Historische Version (gemessen)

`diagtypid = 23` ist laut ORBIS-Wörterbuch `diagnosetyp`: **„ICD 10 Version 2006"**, Kurz
`D1006`, HL7 `I10-2006`, Land `DE`, Art `G` (gesundheitlich), Stichtag 01.01.2006 — also die
deutsche Modification **ICD-10-GM 2006**. Amtliche BfArM-Originale für 2006 wurden **nicht
geliefert** (§16.6 bleibt offen); Titelzustände beruhen auf dem ORBIS-Import.

### 17.2 Umfang des Falls (gemessen, read-only)

20 Klassifizierungen an 15 Diagnosen desselben Falls: 18 aktiv, 2 storniert (`stornoartid = 1`),
5 Diagnosen mehrfach klassifiziert, `H`/`N` = 5/15. **6 unterschiedliche
`(diagnr, diagtypid)`-Paare**, alle mit `diagtypid = 23`. Referenzkette unverändert validiert
(Elternbesuch und PERSON im Ziel vorhanden, Personen-Übereinstimmung ja — §14.5).

### 17.3 Ergebnis gegen das installierte `ICD10GM 2026` (read-only, einzeln gemessen)

| Klasse | Paare | Klassifizierungszeilen (aktiv) | Bedeutung |
| --- | --- | --- | --- |
| **A — technisch kompatibel nachgewiesen** | **4** | 11 (aktiv: 10) | Titel gegen Katalog 43 **unverändert**, genau ein gültiges Standard-Ziel (SNOMED, Domain Condition), keine Dolch-/Stern-Codes |
| **B — unklar / Nachprüfung** | **0** | 0 | keine Mehrdeutigkeit, kein Titelwechsel, kein entfernter Code |
| **C — nicht zuordenbar** | **2** | 9 (aktiv: 8) | Quell-Concept vorhanden, aber **`Maps to`-Beziehung fehlt** → CD-D4-Ausschluss, nie ladebar |

Gleichlautende Titel sind **kein vollständiger semantischer Nachweis** (Auftrag Punkt 9): A ist
die technische Evidenz (Titel-Identität gegen 43 + eindeutiges Standard-Ziel + Domäne + Gültigkeit);
die fachliche Bestätigung jeder A-Zeile bleibt die namentliche Entscheidung. Die C-Paare sind
auch durch keine Titelfreigabe heilbar.

### 17.4 Unterstützt die bestehende Registry Code-bestätigte Freigaben? (Prüfung)

**Nein.** `ConditionCodeResolver.resolve` entscheidet ausschließlich über die bestätigte
Versionsmenge; bei unbestätigter Version bleibt jede Zeile `catalog_version_pending_confirmation`
— ein Code-Nachweis pro `(code, version)` existiert nirgends, und `confirmed_catalog_version_ids`
kennt nur „ganze Versionen". Eine zielgenaue Freigabe von 4 Paaren ist mit dem aktuellen
Gate nicht darstellbar, ohne entweder Version 23 pauschal zu bestätigen (verboten, Auftrag
Punkt 14) oder eine neue Blockstruktur zu entwerfen.

### 17.5 Entwurf der Gate-Erweiterung — „Einzelbestätigungen" (nur Entwurf, nichts gebaut)

Neuer Abschnitt `historical_code_confirmations` in `mappings/condition_occurrence_mapping.json`:

* Eintrag je Paar: `diagnosis_code`, `catalog_version_id`, `target_concept_id`,
  `reference_catalog_version_id: 43`, `title_state_vs_reference` + Messdatum + Berichtpfad,
  `approval_status` (Start: **pending**), `reviewed_by/reviewed_at` (nur durch namentliche
  Unterschrift), `decision_scope` = genau dieses Paar, `scope_limitation` = „keine
  Versionsbestätigung, keine Ausweitung auf andere Codes".
* Resolver-Semantik: bei **unbestätigter** Version wird ein Concept nur angewandt, wenn (a) ein
  Eintrag `approval_status approved` mit vollständiger Signatur trägt, (b) der Titelzustand
  **(code, version) gegen 43 bei jedem Lauf neu gemessen** weiterhin `unchanged` ist (fehlende
  Messung = Fail-closed, wie §10.1) und (c) das aufgelesene Ziel weiterhin genau das bestätigte,
  gültige, Standard-, Condition-Ziel ist. Jede Abweichung → `pending_review` wie heute.
* Contract-Validator der Mapping-Datei: Einträge nur mit Beweispflichten, genehmigte Einträge nur
  mit Prüferidentität und Datum, Duplikate verboten; die Anwesenheit von Einträgen ist **nie**
  eine Freigabe (der Status bleibt pending, bis §17.6 unterschrieben ist).
* Guard-Tests (bei Umsetzung): Eintrag ohne Signatur wendet nichts an; geänderter Titel kippt die
  Anwendung; `confirmed_catalog_version_ids` bleibt unverändert; Type-Concept bleibt 32020.
* **Umsetzungsstatus 22.12.2026:** Auf ausdrückliche Anweisung von Egor Porotikov vom 22.12.2026
  ist der Mechanismus **gebaut** (`historical_code_confirmations` in der Mapping-Datei,
  Resolver-/Transformer-Pfad, Contract-Validator, Guard-Tests in
  `tests/test_condition_code_confirmations.py`). Die vier A-Paare sind als Einträge mit
  `approval_status pending` und **leeren Prüferfeldern** vorbereitet — kein einziger Eintrag ist
  aktiv. **Die Erst-Anwendung bleibt die zweite, getrennte Entscheidung:** aktiv wird ein Eintrag
  erst durch die zugehörige namentliche Bestätigung in §17.6. Verprobung read-only an den echten
  Frames des Elternfalls: shipped — 67 Zeilen, 0 Konzepte angewandt; Was-wäre-wenn mit
  **synthetischem Test-Signierer nur in einer temporären Datei** — 17 Paar-Zeilen angewandt,
  10 load_ready (Elternbesuch im Ziel), 0 Titel-Holds, writes 0. Der Scope-Effekt ist
  code-ebendig, nicht fall-ebendig: ein bestätigtes Paar gilt für **alle** Klassifizierungen mit
  diesem `(diagnr, diagtypid=23)`-Paar, nicht nur für den Elternfall.

### 17.6 Bestätigungsblöcke (alle vier am 22.12.2026 namentlich bestätigt — Egor Porotikov)

Bestätigungen sind paarweise; jede Zeile braucht Name, ISO-Datum und Ziel-Concept. Die Zuordnung
Paar ↔ Code liegt in `mappings/condition_occurrence_mapping.json` (Eintrag-Ids CD-23-A1 … A4) und
im Prüfpaket §17.7; Codes werden bewusst nicht im Dossier genannt. Grundlage der Bestätigungen
ist der amtliche Definitionsabgleich §17.8 (BfArM-Originale ICD-10-GM 2006 und 2026).

Ursprüngliche Bestätigung von Egor Porotikov vom 22.12.2026 (wörtlich): *„Ich, Egor Porotikov,
bestätige am 22.12.2026 die vier historischen Einzelcode-Mappings gemäß Dossier §17.6 und §17.8
(CD-23-A1: C54.1 → 4247238, CD-23-A2: C54.8 → 198082, CD-23-A3: I80.1 → 439314, CD-23-A4:
I89.8 → 435835). Grundlage: amtlicher ICD-10-GM-Vergleich 2006/2026 gemäß dokumentierter Evidenz
in §17.8. Geltungsbereich: ausschließlich die vier genannten Code-Version-Paare mit diagtypid 23.
Die übrigen Codes aus ICD-10-GM 2006 bleiben nicht freigegeben."*

> *„Ich, Egor Porotikov, bestätige am 22.12.2026 die Aufnahme des Paares **CD-23-A1**
> (`(diagnr, diagtypid=23)`, Ziel-Concept **4247238**, Titel gegen Katalog 43 unverändert, genau
> ein Standard-Condition-Ziel) in `historical_code_confirmations`. Ich bestätige damit alle
> Klassifizierungen genau dieses Paares, Typ-Concept 32020, Titel-Gate bei jedem Lauf Pflicht.
> Ich bestätige damit **nicht** die Katalogversion 23 insgesamt; alle anderen 2006-Codes, die
> C-Paare und `confirmed_catalog_version_ids` bleiben unverändert."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**

> *„Ich, Egor Porotikov, bestätige am 22.12.2026 die Aufnahme des Paares **CD-23-A2** …
> Ziel-Concept **198082** … (gleiche Scope-Formel wie CD-23-A1)."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**

> *„Ich, Egor Porotikov, bestätige am 22.12.2026 die Aufnahme des Paares **CD-23-A3** …
> Ziel-Concept **439314** … (gleiche Scope-Formel wie CD-23-A1)."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**

> *„Ich, Egor Porotikov, bestätige am 22.12.2026 die Aufnahme des Paares **CD-23-A4** …
> Ziel-Concept **435835** … (gleiche Scope-Formel wie CD-23-A1)."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**

### 17.7 Prüfpaket je Paar (read-only nachgemessen 22.12.2026)

Grundlage: Neuvermessung aller sechs Paare gegen das installierte `ICD10GM 2026`
(Quell-Concept, `Maps to`, Ziel) **und** Feldvergleich `orbis.diagnosen` Version 23 ↔ 43;
Aggregierte Evidenz in `data/output/condition_v23_pair_pruefpaket.json` (gitignore-te).

* **Definitionsgleichheit 2006 ↔ 2026 (gemessen):** bei allen sechs Codes sind Langtitel
  (`diagbez`) und Kurztitel (`diagkurz`) **identisch**; Schlüsselart (`codesgbv`, `artamtl/artsgbv
  = P`) unverändert — **keine Dolch-/Stern-Codes**; semantische Attribute identisch
  (Geschlechtsbezug `W` bei C54.1/C54.8 in beiden Versionen, sonst None; keine
  Altersgrenzen, keine Seltenheits- oder IfSG-Markierung). Einziger Unterschied:
  `dimdi_geschlechtsbezugfehler` 2→1 bei C54.1/C54.8 — Import-Korrekturmarker, **kein Teil der
  fachlichen Definition**.
* **Einschluss-/Ausschluss-/Zusatzkodierungshinweise:** in der ORBIS-Datenbank existieren dafür
  **keine Tabellen oder Spalten** (information_schema geprüft; einzige ICD-Tabelle neben
  `diagnosen` ist `k_diacos_icd`). Die amtlichen Originale waren zunächst nicht geliefert
  (§16.6); **am 22.12.2026 wurden die amtlichen Dateien ICD-10-GM 2006 und 2026 direkt vom
  BfArM-Downloadarchiv bezogen** und die Hinweise Paar für Paar abgeglichen — Ergebnis in
  **§17.8**. Der bestätigende Prüfer kann sich auf §17.8 stützen, muss aber weiterhin jede
  Einzelbestätigung persönlich gegen die amtlichen Definitionen zeichnen.
* **Aktuelle OMOP-Seite (neu gemessen 22.12.2026):** die vier A-Paare haben je genau **eine**
  gültige `Maps to`-Beziehung auf ein Standard-Concept (Domain Condition, Klasse Disorder,
  `S`, gültig): **4247238** Primary malignant neoplasm of endometrium, **198082** Overlapping
  malignant neoplasm of body of uterus, **439314** Thrombophlebitis of the femoral vein,
  **435835** Non-infectious disorder of lymphatics. Die beiden C-Paare haben weiterhin
  **0** `Maps to`-Beziehungen → CD-D4-Ausschluss, durch keine Titelfreigabe heilbar.
* **Einstufung unverändert:** 4 × A (Titel unverändert + eindeutiges Standard-Ziel), 0 × B,
  2 × C — Übereinstimmung mit §17.3; die vier A-Paare sind als Einträge CD-23-A1 … A4
  (`approval_status pending`) in der Mapping-Datei hinterlegt.
* **Was-wäre-wenn (read-only, Frames des Elternfalls):** mit synthetisch signierten Einträgen
  (Temp-Datei, Test-Signierer) wenden die vier Paare 17 Paar-Zeilen an, davon 10 load_ready
  (CD-D8: Elternbesuch nur im Zielfall), Titel-Holds 0, C-Paare bleiben ausgeschlossen,
  writes 0. Ohne Signaturen: 0 Konzepte.

### 17.8 Amtlicher Definitionsabgleich 2006 ↔ 2026 (gemessen 22.12.2026 — Evidenz, keine Freigabe)

**Amtliche Quellen (BfArM-Downloadarchiv, abgerufen 22.12.2026, Downloadbedingungen über das
Bestätigungsformular akzeptiert):**

* ICD-10-GM **2006**, Amtliche Fassung: Systematik-TXT (u. a. `x1gba2006/KAP02.txt`,
  `KAP09.txt`) aus dem Archiv-ZIP der Seite
  `…/klassifikationen/icd-10-gm/vorgaenger-bis-2020/icd10gm2006_zip.html` —
  amtlicher Stand laut Downloadseite **„Stand: 01.10.2005, mit Aktualisierung vom 24.10.2005"**
  (DIMDI-Auslieferungsjahr der Version 2006).
* ICD-10-GM **2026**, amtliche Systematik ClaML:
  `icd10gm2026syst_claml_20250912.xml` (**Erstellungsstand 12.09.2025**) von
  `…/klassifikationen/icd-10-gm/version2026/icd10gm2026syst-claml_zip.html`;
  Aktualisierungs-/Differenzliste 2026 ebenfalls geladen.
* Abgleichskript (Temp, Aggregatausgabe): amtliche Titel, Einschlüsse (Inkl.), Ausschüsse (Exkl.),
  Zusatzkodierungs- und Verweishinweise je Code und Elternkategorie, 2006 gegen 2026.

**Ergebnis je Paar (Titel in 2026 durchgehend in der seit GM 2017 amtlichen Langtitelform
„Kategorie: Teilbereich" — das ist Redaktionsform, kein Bedeutungswechsel):**

| Eintrag | Code | Amtlich 2006 | Amtlich 2026 | Drift | Empfehlung |
| --- | --- | --- | --- | --- | --- |
| CD-23-A1 | C54.1 → 4247238 | „Bösartige Neubildung des Corpus uteri: Endometrium"; keine Inkl./Exkl./Verweis auf 5-Steller-Ebene | „Bösartige Neubildung: Endometrium"; keine Inkl./Exkl. | **keine** | fachlich kompatibel |
| CD-23-A2 | C54.8 → 198082 | „…: Corpus uteri, mehrere Teilbereiche überlappend"; Verweis auf Kapitel-II-Hinweis 5 (.8-Überlappungsregel) | gleicher Titel; die .8-Regel steht wörtlich unverändert im Kapiteltext 2026 | **keine** | fachlich kompatibel |
| CD-23-A3 | I80.1 → 439314 | „Thrombose, Phlebitis und Thrombophlebitis der V. femoralis"; keine 5-Steller-Hinweise; Kat. I80.- Inkl. (Endophlebitis, Periphlebitis, Phlebitis suppurativa, Venenentzündung), Exkl.-Liste, Zusatzcode-Hinweis „Arzneimittelinduktion … Kapitel XX" | gleicher Titel; Inkl.-Liste identisch; Exkl.-Liste identisch (nur Zielnotationen geschärft: G95.1→G95.18, I87.0→I87.0-); Arzneimittel-Zusatzcode-Hinweis wörtlich erhalten | **redaktionell, nicht semantisch** | fachlich kompatibel |
| CD-23-A4 | I89.8 → 435835 | „Sonstige näher bezeichnete nichtinfektiöse Krankheiten der Lymphgefäße und Lymphknoten"; Inkl.: Chylozele (nicht durch Filarien), Lipomelanotische Retikulose; Kat.-Exkl. (Filarien B74.-, Tunica vaginalis N50.8, hereditäres Lymphödem Q82.0, Lymphknotenvergrößerung R59.-, Lymphödem nach Mastektomie I97.2) | gleicher Titel; **Inkl.-Liste wortgleich**; Exkl.-Liste identisch (Schreibweise „nach (partieller) Mastektomie I97.2-") | **redaktionell, nicht semantisch** | fachlich kompatibel |

**Kontext C-Paare (unverzüglich nachgemessen):** C77.2/C77.5 — Kategorie-Exkl. „primär
bezeichnet" verweist 2026 auf „C81-C86 C96.-" (2006: „C81-C85, C96.-"; C86 ist eine spätere
redaktionelle Aufnahme) — für unsere Codes folgenlos; weiterhin **0** `Maps to`-Ziele,
CD-D4-Ausschluss bleibt.

**Bewertung:** die amtliche Evidenz stützt alle vier A-Paare — Titel, Ein-/Ausschlüsse und
Kodierhinweise sind 2006 ↔ 2026 inhaltlich unverändert, und jede der vier Codes hat genau ein
gültiges Standard-Ziel (§17.7). Diese Messung ist selbst **keine** Freigabe. **Bestätigt am
22.12.2026:** Egor Porotikov hat alle vier Paare namentlich und paarweise bestätigt (§17.6,
Geltungsbereich ausschließlich die vier genannten Code-Version-Paare mit diagtypid 23; alle
übrigen 2006-Codes bleiben nicht freigegeben, Version 23 bleibt unbestätigt, `confirmed_catalog_version_ids`
unverändert). Die vier Registry-Einträge stehen seither auf `approved` mit Prüfer und ISO-Datum;
Titel-Gate (Referenz 43, bei jedem Lauf neu gemessen, fail-closed) und Vocabulary-Zielprüfung
bleiben auf jeder Zeile bindend — das Approval-Gate ist unverändert.

---

## 18. Freigabe CD-D6 Stufe B — 32–38 bestätigt (22.12.2026); id 31 folgte am selben Tag über §20

Entscheidung von Egor Porotikov vom 22.12.2026: **A + B** — Datums-Wache implementieren und
historische Versionen stufenweise vorbereiten; Option C (versionsspezifische Crosswalks) wird
zurückgestellt (§19). **Bestätigt am 22.12.2026 (§18.6): Versionen 32–38.** `version_compatibility`
wurde auf `[32, …, 43]` erweitert; id 31 (2014) war zunächst ausdrücklich zurückgestellt und wurde
am selben Tag gesondert über §20/§20.4 (Option A) bestätigt — Stand `[31, …, 43]`. ICD-10-GM 2006
(id 23) ist **nicht** Teil dieser Stufen — §17 bleibt davon unberührt, seine vier A-Paare bleiben
pending.

### 18.1 Regel und Maschinerie (identisch zu §10.1/§16.1, keine Engine-Änderung nötig)

Bestätigt = alle Zeilen der Version, deren Code im Referenzkatalog 43 mit **unverändertem Titel**
geführt wird **und** genau ein gültiges Standard-Condition-Ziel hat; alles andere
(Titel geändert, entfernt, mehrdeutig, strukturell, fehlend) bleibt `pending_review`. Das
pflichtmäßige Titel-Gate bindet automatisch `bestätigt − 43`, eine Bestätigung von 31–38 wäre
also ausschließlich ein Eintrag in `confirmed_catalog_version_ids` als Konsequenz der
namentlichen Erklärung — maschinell nichts weiter.

### 18.2 Gemessener Umfang (read-only, 22.12.2026, Zeilen gewichtet; `data/output/icd_version_stufe_b.csv` + Messkreuz)

| id | Version | Zeilen | **auto: unverändert + eindeutig** | Titel geändert + eindeutig (zurück) | entfernt (zurück) | mehrdeutig (unverändert) | strukturell (unverändert) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 31 | 2014 | 744.506 | **549.639 (73,83 %)** | 23.726 (3,19 %) | 25.831 (3,47 %) | 19.130 | 125.581 |
| 32 | 2015 | 723.541 | **546.637 (75,55 %)** | 17.281 (2,39 %) | 20.532 (2,84 %) | 18.759 | 119.669 |
| 33 | 2016 | 741.043 | **562.578 (75,92 %)** | 16.610 (2,24 %) | 19.417 (2,62 %) | 18.631 | 123.777 |
| 34 | 2017 | 761.718 | **585.628 (76,88 %)** | 12.903 (1,69 %) | 19.574 (2,57 %) | 18.777 | 124.836 |
| 35 | 2018 | 774.373 | **602.515 (77,81 %)** | 12.625 (1,63 %) | 19.457 (2,51 %) | 18.222 | 121.554 |
| 36 | 2019 | 812.165 | **637.390 (78,48 %)** | 11.373 (1,40 %) | 17.919 (2,21 %) | 19.379 | 126.104 |
| 37 | 2020 | 776.251 | **570.755 (73,53 %)** | 10.396 (1,34 %) | 14.227 (1,83 %) | 15.905 | 164.968 |
| 38 | 2021 | 805.482 | **580.681 (72,09 %)** | 8.858 (1,10 %) | 12.877 (1,60 %) | 16.005 | 187.061 |

Summe: **4.635.823 von 6.139.079 Zeilen (75,51 %) auto-fähig** unter der §10.1-Regel.
*(Korrektur 22.12.2026: die Erstfassung dieser Summe nannte 4.035.823 / 65,7 % — ein Additions-
fehler; die acht Versionswerte der Tabelle waren durchgehend korrekt und wurden gegen die
Neumessung vom 22.12.2026 (`data/output/condition_stufe_b_decision_report.json`) paarweise
bestätigt, Delta 0.)* Das Versionsvergleichswerkzeug empfiehlt id 31 nur **nach
Titeländerungs-Stichprobe** (Titeländerungsanteil 3,27 % — gemessen bestätigt: 24.325 von 744.506
Zeilen), ids 32–38 mit dem gemessenen Vorbehalt ohne Stichproben-Klausel. Versionsspezifisch
blockierte Codes fallen mit 0,24–0,41 % kaum ins Gewicht; der strukturelle Anteil ist
versionsunabhängig und bleibt ausgeschlossen.

**Disjunkte Klassen über alle acht Versionen** (Summe = 6.139.079, exakt geprüft):

| Klasse | Zeilen | Anteil |
| --- | --- | --- |
| **auto-fähig (unverändert + eindeutiges Standard-Ziel)** | **4.635.823** | **75,51 %** |
| Titel geändert, trotzdem eindeutiges Ziel (zurückgehalten) | 113.772 | 1,85 % |
| mehrdeutige Mappings (unverändert + geändert) | 145.354 | 2,37 % |
| entfernte Codes (in Katalog 43 nicht mehr) | 149.834 | 2,44 % |
| kein eindeutiges Standard-Concept / strukturell | 1.094.296 | 17,82 % |

### 18.2a Titel-Stichprobe Version 2014 (id 31) — technisch ausgeführt 22.12.2026

Wie von §15.4(3)/§18 gefordert, wurde die Titeländerungs-Stichprobe für 2014 **technisch**
durchgeführt: alle 361 Codes, deren normalisierter Titel in Katalog 31 gegen Katalog 43
unterschiedlich ist (identische Methode wie das pflichtmäßige Titel-Gate; historische Titel in
Katalog 31 sind je Code eindeutig, 0 Mehrfach-Titel), mit Zeilengewicht und
Ziel-Klassifikation; vollständige Gegenüberstellung (Historientitel 2014 vs. 2026,
Ähnlichkeitsklasse, Zielstatus, Zeilen) in **`data/output/condition_stufe_b_2014_title_review.csv`**
(gitignored, zur fachlichen Sichtung).

| Ähnlichkeitsklasse | Codes | Zeilen (2014) | davon eindeutiges Ziel: Codes | Zeilen |
| --- | --- | --- | --- | --- |
| nur Klammerzusatz geändert | 17 | 2.940 | 13 | 2.936 |
| geringfügige Umformulierung (≥ 0,90) | 201 | 6.407 | 162 | 5.853 |
| mittlere Umformulierung (0,60–0,90) | 110 | 11.650 | 86 | 11.609 |
| substanzielle Änderung (< 0,60) | 33 | 3.328 | 20 | 3.328 |
| **Summe** | **361** | **24.325 (3,27 %)** | **281** | **23.726** |

**Fachliche Unterschiede:** Die Klassen sind Textähnlichkeits-Messungen, keine klinischen
Aussagen — ob eine Umbenennung die fachliche Bedeutung verschiebt (v. a. die 33 substanziellen
Änderungen, davon 20 mit eindeutigem Ziel) oder nur redaktionell ist (Klammerzusätze,
Rechtschreibung), kann nur die bestätigende Person entscheiden; dafür liegt die Review-Datei
vor. Für ids 32–38 wurde dieselbe Kreuz-Messung ohne Stichproben-Klausel gefahren (Änderungs-
anteile 1,10–2,39 %). Festzuhalten ist außerdem: Die Titeländerungen treffen gerade die Klasse
„Titel geändert, eindeutig“ (1,85 % aller Stufe-B-Zeilen) — sie bleiben unter §10.1
zurückgehalten, egal wie die semantische Bewertung ausfällt; die Stichprobe entscheidet nur über
die Gesamtversion, nicht über Einzelaufhebungen des Titel-Gates.

### 18.3 Die Datums-Wache als Flankenschutz (implementiert 22.12.2026, vor jeder Aktivierung gemessen)

`diagtypid` bleibt maßgeblich; `feststdatum` prüft nur Plausibilität: Datum **vor** Einführung
des eigenen Katalogs oder **mehr als 3 Jahre nach** dem Katalogjahr ⇒ `pending_review`
(`diagnosed_date_outside_catalog_horizon_plausibility_guard`), ohne jede Änderung an Version oder
Concept. Auswirkung auf die **bereits bestätigten** Versionen 39–43: 93 + 8 = 101 von 7.823.460
aktiven Zeilen (**0,0013 %**); auf die Stufe-B-Versionen 31–38: 238 + 12 = 250 von 11.801.864
aktiven Zeilen (**0,0021 %**) — der Guard ändert an der Freigabe-Rechnung also nichts.

### 18.4 Grenzen dieser Vorlage

1. Unverändert und nicht berührt: CD-D1 … CD-D12 (CD-D5 wählt nie, CD-D7 NULL, CD-D8 Elternbesuch,
   CD-D12 aus), Typ-Concept 32020 mit Geltungsumfang, Loader- und INSERT-Verbot.
2. Bestätigt würde nur, was der §10.1-Regel entspricht — Titeländerungen (1,10–3,19 %), entfernte
   Codes (1,60–3,47 %) und alle Mehrdeutigkeiten bleiben zurückgestellt.
3. Amtliche BfArM-Originale 2014–2021 sind nicht geliefert (§16.6); Titelzustände beruhen auf den
   ORBIS-Importen.
4. Bei 31 (2014) ist die Titeländerungs-Stichprobe nach §15.4(3) technisch geliefert (§18.2a,
   Review-Datei 22.12.2026); ihre **fachliche** Bewertung ist Teil der Bestätigung, keine
   Vorab-Freigabe durch den Agenten.
5. Eine Bestätigung von 31–38 ist keine Ladeautorisierung.

### 18.5 Maschinelle Umsetzung — erst NACH namentlicher Bestätigung (für 32–38 abgearbeitet 22.12.2026)

* `confirmed_catalog_version_ids` auf `[31, …, 43]`; das Titel-Gate bindet 31–42 automatisch.
* Re-Messung im approved-Modus gegen die auto-Anteile aus §18.2; Guard-Zähler erwarten ≈ die
  Werte aus §18.3; Zielzähler bleiben 0.
* Guard-Tests bleiben; eine etwaige Aufweichung des Titel-Gates bleibt verboten (Loader,
  Adapter, `from_config`).

### 18.6 Bestätigung (ausgefüllt 22.12.2026)

> *„Ich, Egor Porotikov, bestätige am 22.12.2026 die Katalogversionen **32 bis 38 (2015–2021)** —
> Variante 2 des §18.7 — für die CONDITION_OCCURRENCE-Auflösung ausschließlich nach der
> §10.1-Regel (Titel unverändert gegen Katalog 43 UND eindeutiges Standard-Ziel; Rest
> `pending_review`) und nehme die Einschränkungen §18.4 zur Kenntnis. Version **31 (2014) stelle
> ich zurück**, bis die fachliche Sichtung der Titel-Stichprobe §18.2a abgeschlossen ist;
> Version 23 (2006, §17) ist nicht enthalten. Diese Bestätigung ist keine Ladeautorisierung."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**
>
> *Protokoll:* Die Bestätigung wurde am 22.12.2026 namentlich im Chat erklärt („Meine bevorzugte
> Entscheidung: Option 2 – ICD-10-GM 2015–2021 (diagtypid 32–38). Bitte die Freigabe auf diese
> sieben Versionen begrenzen."; die Rückfrage des Agenten zur ausdrücklichen Freigabe wurde mit
> „ja" korrigiert). Vorab-Prüfungen am selben Tag: Loader akzeptiert den Scope ohne Blocker,
> Titel-Gate mandatory mit Bindung [32–42], Abschalten des Gates weiter durch `ValueError`
> verweigert, id 31 und 23 unbestätigt; Umfang 4.086.184/5.394.573 Zeilen (75,75 %) auto-fähig.

### 18.7 Entscheidungsvorlage (Stand 22.12.2026, nach §18.2a; der Agent empfiehlt nichts)

Alle Voraussetzungen der Vorlage sind jetzt messtechnisch erfüllt: Umfang je Version (§18.2,
disjunkt geprüft), Titel-Stichprobe 2014 als Review-Datei (§18.2a), Datums-Wache aktiv und mit
begrenzter Auswirkung auf 0,0021 % der Stufe-B-Zeilen (§18.3), Engine unverändert (das Gate bindet
`bestätigt − 43` automatisch). Zur namentlichen Entscheidung stehen konkret:

1. **31–38 vollständig** bestätigen (id 31 nach Sichtung der 361 Titel-Paare, insbesondere der 33
   substanziellen Änderungen).
2. **32–38 bestätigen, 31 zurückstellen**, bis die fachliche Sichtung für 2014 abgeschlossen ist.
3. **Teilmenge** der Versionen bestätigen; jede bestätigte id wird einzeln in
   `confirmed_catalog_version_ids` eingetragen.

Was jede Variante maschinell auslöst (und nichts weiter): das Titel-Gate bindet die bestätigten
ids, Re-Messung im approved-Modus gegen §18.2, Guard- und Titel-Gate-Tests bleiben bindend,
Loader und INSERT bleiben verboten; eine Ladeautorisierung ist davon nicht erfasst. ICD-10-GM 2006
(§17) bleibt in jeder Variante getrennt; die vier historischen Code-Paare sind weiterhin
ausschließlich über §17.6 fühbar.

**Status 22.12.2026: Variante 2 wurde von Egor Porotikov bestätigt (§18.6) und ist umgesetzt —
`confirmed_catalog_version_ids` = `[32, …, 43]`, Titel-Gate bindet [32–42], id 31 und 23 bleiben
pending. Für id 31 liegt die eigenständige, messbasierte Freigabevorlage §20 vor — sie wurde
am 22.12.2026 mit Option A bestätigt (§20.4); id 31 ist jetzt freigegeben, id 23 bleibt pending.**

---

## 19. Zurückgestellte Architektur-Option — versionsspezifische Crosswalks (dokumentiert 22.12.2026, Entscheidung: zurückgestellt)

Von Egor Porotikov am 22.12.2026 ausdrücklich **nicht** beauftragt, aber als mögliche spätere
Erweiterung festzuhalten: Statt aller historischen Codes gegen die eine installierte
`ICD10GM 2026` aufzulösen, je Quelle-Jahr ein eigenes Quell-Vokabular samt
versionsspezifischem `Maps to`-Crosswalk zu installieren und die Auflösung über `diagtypid`
(das Datum bleibt Wache, §18.3) zu steuern.

* **Vorteile:** fachliche Semantik zum Codierzeitpunkt (auch Titeländerungen wären auflösbar);
  Unabhängigkeit davon, ob ein Code die Reformen bis 2026 überlebt hat; die Klassen
  „Titel geändert" und „entfernt" (Stufe A/B: zusammen ~2–7 % der Zeilen) würden grundsätzlich
  bearbeitbar.
* **Nachteile:** 22 zusätzliche Vokabulare plus 22 geprüfte Crosswalk-Sätze in `dev_omop`
  (heute: genau **ein** installiertes Vokabular); Versionspins, Review- und Validierungslast
  je Fassung; CD-D6-Freigabetext („Auflösung gegen eine andere Fassung findet nicht statt") und
  CD-D9-Messbasis müssten neu freigeben werden; Loader- und Adapterverträge ändern sich;
  der heutige Titel-Gate-Pfad deckt bereits 72,1–79,7 % der Zeilen ab, der Mehrgewinn ist also
  begrenzt und primär qualitativ (die zurückgestellten geänderten/entfernten Codes).
* **Status:** keine Installation, kein Code, keine Freigabe — nur dieser Eintrag. Eine spätere
  Beauftragung wäre eine eigene namentliche Entscheidung mit eigenem Dossier-Abschnitt.
  *(Nachtrag 22.12.2026 zur Rechtfertigung: der Titel-Gate-Pfad deckt je Stufe-B-Version
  72,1–78,5 % der Zeilen ab, gesamt 75,5 %; Stufe A lag bei 79,7 %. Der Mehrgewinn der
  Crosswalk-Option läge damit noch unter der in §19 angenommenen Spanne.)*

---

## 20. Freigabe diagtypid 31 — ICD-10-GM 2014 (Phase A, **bestätigt 22.12.2026**, §20.4)

Regel identisch zu §10.1/§18.1: bestätigt wären **nur** Zeilen, deren Code in Katalog 43 mit
unverändertem normalisiertem Titel geführt wird **und** genau ein gültiges Standard-Condition-Ziel
hat; Titel geänderte, entfernte, mehrdeutige und strukturelle Codes bleiben `pending_review`.
Bestehende Freigaben `[32, …, 43]` bleiben unverändert; id 23 (2006, §17) bleibt getrennt.

### 20.1 Gemessener Umfang (read-only 22.12.2026, Codes in Fällen mit diagtypid 31)

8.089 verwendete Codes, **744.506 Zeilen** (Klassifikationszeilen `fall_diagnosen` × `diagnosen`,
wie in §18.2):

| Klasse | Codes | Zeilen | Anteil |
| --- | --- | --- | --- |
| **auto-fähig: unverändert + eindeutiges Standard-Ziel** | **6.759** | **549.639** | **73,83 %** |
| unverändert + mehrdeutig (CD-D5: nie Auswahl) | 537 | 19.130 | 2,57 % |
| unverändert + domänenfremd (kein Condition-Ziel) | 408 | 113.573 | 15,25 % |
| unverändert + kein Standard-Ziel (u. a. `Maps to` fehlt) | 36 | 12.008 | 1,61 % |
| Titel geändert (Gate hält, auch bei 184 eindeutigen-Ziel-Codes) | 203 | 24.325 | 3,27 % |
| entfernt aus Katalog 43 (Gate hält fail-closed, auch bei 104 eindeutigen-Ziel-Codes) | 146 | 25.831 | 3,47 % |

Die Titel-Stichprobe §18.2a bleibt gültig (361 geänderte Codes im **Katalog**, davon 203 in
Fällen genutzt; Review-Datei `data/output/condition_stufe_b_2014_title_review.csv` enthält die
Nutzungszeilen, Spalte `rows_on_2014`).

### 20.2 Was eine Bestätigung maschinell auslösen würde (nichts weiter)

`confirmed_catalog_version_ids` → `[31, …, 43]`; das pflichtmäßige Titel-Gate bindet dann
**[31–42]** (simuliert 22.12.2026: Loader ohne Blocker, Gate mandatory, Bindung bestätigt).
Auto-Zuordnung erwartungsgemäß 549.639 Zeilen; alle übrigen Klassen bleiben aus denselben Gründen
zurückgehalten wie bei 32–38. Eine Bestätigung ist **keine** Ladeautorisierung; Loader und INSERT
bleiben verboten.

### 20.3 Fachlicher Punkt, der vor der Entscheidung stehen sollte

Die Titel-Stichprobe ist **keine maschinelle Voraussetzung** — das Gate hält Titeländerungen und
Entfernungen automatisch zurück. Sie beantwortet eine andere Frage: ob die Version 2014 in ihrer
verbleibenden Bedeutung 2026-kompatibel genug ist, dass die unveränderten 73,83 % fachlich
belastbar sind, und was mit den **zurückgehaltenen 50.156 Zeilen** (geändert + entfernt, davon
23.726 + 19.104 mit eindeutigem Ziel) geschehen soll — dafür existieren drei Wege: Bestätigung von
31 und Ruhen der Zurückgestellten (Regelfall der §10.1-Logik), fachliche Nachsichtung der 203
genutzten geänderten Codes, oder der zurückgestellte Crosswalk-Ansatz §19. Der Agent empfiehlt
nichts.

### 20.4 Bestätigung id 31 (ausgefüllt 22.12.2026)

> *„Ich, Egor Porotikov, bestätige am 22.12.2026 **Option A** für ICD-10-GM 2014 (diagtypid 31).
> Die Freigabe gilt ausschließlich unter den bestehenden CD-D6-Sicherheitsregeln:
> (1) Titel gegenüber ICD10GM 2026 unverändert; (2) genau ein gültiges Standard-Concept;
> (3) OMOP-Domain = Condition; (4) geänderte Codes bleiben `pending_review`; (5) entfernte Codes
> bleiben `pending_review`; (6) mehrdeutige Codes bleiben `pending_review`; (7) keine automatische
> semantische Gleichsetzung allein aufgrund gleicher Codezeichenfolgen."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**
>
> *Protokoll:* Namentliche Chat-Erklärung vom 22.12.2026 auf die Vorlage §20 hin. Die sieben
> Punkte sind keine neuen Regeln, sondern die wörtliche Bestätigung der bestehenden
> §10.1-Maschinerie (Titel-Gate mandatory, eindeutiges Standard-Ziel, Domain Condition,
> Hold-Klassen unverändert, Pair-Identität statt Codezeichenkette). Maschinell umgesetzt:
> `confirmed_catalog_version_ids` = `[31, …, 43]`, Gate bindet [31–42]; erwartete Auto-Deckung
> 549.639/744.506 Zeilen (§20.1). Die fachliche Sichtung der Stichprobe §18.2a wurde mit Option A
> ausdrücklich **nicht** zur Voraussetzung gemacht; die zurückgehaltenen 50.156 Zeilen (§20.3)
> bleiben unberührt.

---

## 21. Coverage-Report ICD-10-GM 2004–2026 (Programm „historische Versionen", Messlauf 22.12.2026, read-only)

Zeilengewichtete Klassen je verwendeter Katalogversion (`fall_diagnosen` × `diagnosen`,
Titelzustand gegen Katalog 43, OMOP-Klassen gegen installiertes `ICD10GM 2026`);
Rohzellen (Codezustand × Zielklasse) in `data/output/condition_version_coverage_raw_21_43.csv`,
Pivot in `data/output/condition_version_coverage_pivot.csv`, Code-Level-Empfehlungen des
Versionsvergleichs in `data/output/icd_version_phase_bc.csv` (ids 21–30) bzw. §15/§18 (31–38).

| id | Jahr | genutzte Zeilen | **auto (unverändert + eindeutig)** | Titel geändert | entfernt | mehrdeutig | andere Domain | kein Standard-Ziel | Auto-Anteil | Freigabestatus |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 21 | 2004 | 13 | 9 | 2 | 1 | 0 | 2 | 0 | 69,23 % | **bestätigt §23.3** |
| 22 | 2005 | 7.342 | 4.744 | 930 | 803 | 193 | 852 | 493 | 64,61 % | **bestätigt §23.3** |
| 23 | 2006 | 519.954 | 365.352 | 48.152 | 43.607 | 11.510 | 57.008 | 24.156 | 70,27 % | pending, §17-Einzelfall |
| 24 | 2007 | 560.986 | 386.654 | 51.016 | 48.441 | 12.601 | 67.346 | 27.021 | 68,92 % | **bestätigt §23.3** |
| 25 | 2008 | 582.376 | 400.886 | 56.585 | 44.183 | 12.903 | 71.978 | 30.086 | 68,84 % | **bestätigt §23.3** |
| 26 | 2009 | 616.892 | 425.062 | 60.273 | 44.060 | 17.289 | 76.734 | 29.895 | 68,90 % | **bestätigt §23.3** |
| 27 | 2010 | 650.674 | 457.852 | 51.512 | 38.513 | 18.324 | 85.336 | 22.970 | 70,37 % | **bestätigt §22.3** |
| 28 | 2011 | 632.997 | 451.436 | 48.956 | 32.997 | 17.667 | 81.734 | 22.367 | 71,32 % | **bestätigt §22.3** |
| 29 | 2012 | 643.141 | 466.159 | 41.227 | 31.489 | 16.762 | 86.496 | 22.416 | 72,48 % | **bestätigt §22.3** |
| 30 | 2013 | 691.070 | 503.585 | 38.921 | 23.218 | 17.419 | 104.753 | 14.561 | 72,87 % | **bestätigt §22.3** |
| 31–38 | 2014–2021 | 6.139.079 | 4.635.823 | — | — | — | — | — | 75,51 % | 31 (§20.4) + 32–38 (§18.6) bestätigt |
| 39–43 | 2022–2026 | 4.251.310 | 3.333.514 | — | — | — | — | — | 78,41 % | bestätigt (§10/§10.1) |

\* Summenzeilen: 31–38 = §18.2-Kreuz inklusive id 31; 39–43 aus der Pivot-CSV. Die Spalten
„Titel geändert/entfernt" (nach Titelzustand) und „mehrdeutig/andere Domain/kein Ziel" (nach
Zielklasse) **überlappen** — eine Zeile kann gleichzeitig geändert UND eindeutig sein; disjunkte
Zerlegungen je Version stehen in §22/§23, Rohzellen in der CSV.
Gesamtprogramm 2004–2026: **11.431.076 von 15.295.834 genutzten Zeilen (74,73 %) auto-fähig**,
davon bereits freigegeben (31–43): 7.969.337/10.390.389 = **76,70 %**. Alle zurückgestellten
Klassen (geändert/entfernt/mehrdeutig/domänenfremd/kein Ziel) bleiben bei jeder etwaigen
Bestätigung automatisch `pending_review`; ids 10 und 20 (ältere ICD-10-Fassung, SGB-V-Schlüssel)
liegen außerhalb des Programms 2004–2026 und bleiben pending.

## 22. Freigabevorlage Phase B — ICD-10-GM 2010–2013 (ids 27–30) (vollständig untersucht 22.12.2026, **unbestätigt**)

Regel und Maschinerie unverändert §10.1 (Titel-Gate mandatory, eindeutiges Standard-Ziel,
Domain Condition; bestätigt = nur unveränderte Titel). Zahlen je Version aus §21.

**Unterschied zu Stufe A/B (fachlich relevant):** Der Versionsvergleich stuft ids 27–30 als
**tier_c (Einzelfallprüfung)** ein, weil der Titeländerungsanteil im Katalog **5,63–7,92 %** beträgt
— mehrfactorisch über der 5-%-Schwelle des §15.4, die eine **semantische Titel-Stichprobe vor der
Bestätigung** verlangt (bei 2014 waren es 3,27 %, bei 2022–2025 ≤ 0,5 %). Zeilengewichtet liegen
die zurückgestellten Titeländerungen bei 6,0–8,3 % der genutzten Zeilen je Version; entfernt sind
3,4–5,9 %. Die Maschinerie hält alle diese Klassen ohnehin zurück — die Frage für die
Entscheidung ist, ob die verbleibenden ~70–73 % unveränderter Codes fachlich belastbar sind und ob
die Titel-Stichprobe vor einer Bestätigung gefahren werden soll (Empfehlung des Werkzeugs: ja).

**Volle Untersuchung (Messlauf 22.12.2026, read-only).** Disjunkte Klassen je Version
(Zeilengewicht; Summen geprüft; Rohzellen in `condition_version_coverage_raw_21_43.csv`):

| id | Jahr | Codes genutzt | Zeilen | auto (unverändert + eindeutig) | mehrdeutig (unverändert) | andere Domain (unverändert) | kein Ziel (unverändert) | Titel geändert (alle Ziele) | entfernt |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 27 | 2010 | 8.396 | 650.674 | **457.852 (70,37 %)** | 11.889 | 79.129 | 11.779 | 51.512 | 38.513 |
| 28 | 2011 | 8.105 | 632.997 | **451.436 (71,32 %)** | 11.587 | 76.119 | 11.902 | 48.956 | 32.997 |
| 29 | 2012 | 7.962 | 643.141 | **466.159 (72,48 %)** | 11.383 | 81.220 | 11.663 | 41.227 | 31.489 |
| 30 | 2013 | 7.925 | 691.070 | **503.585 (72,87 %)** | 11.714 | 101.850 | 11.782 | 38.921 | 23.218 |

**Schweregrad-Klassifizierung der Titeländerungen** (Methode wie §18.2a: Ähnlichkeitsklassen über
normalisierten Titeln gegen Katalog 43; historische Titel je Code eindeutig):

| id | geänderte Codes (Katalog) | davon in Fällen genutzt | nur Klammer | geringfügig | mittel | **substanziell** | subst. Zeilen (genutzt) | subst. mit eindeutigem Ziel |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 27 | 779 | 409 | 17 | 474 | 236 | **52** | 4.662 | 39 |
| 28 | 713 | 373 | 16 | 474 | 191 | **32** | 3.879 | 22 |
| 29 | 709 | 366 | 16 | 471 | 190 | **32** | 4.202 | 22 |
| 30 | 429 | 238 | 17 | 208 | 170 | **34** | 3.077 | 22 |

**Fachlich gesondert vorzulegen:** die substanziellen Änderungen — vollständige Gegenüberstellungen
(2010er- vs. 2026er-Titel, Ähnlichkeit, Klassen, Ziel, genutzte Zeilen) in
`data/output/condition_phase_b_title_review.csv` (alle geänderten Codes) und darin gefiltert auf
`change_class = substantial_change`
(`data/output/condition_phase_bc_substantial.csv`; genutzte Anteile nur als
`condition_phase_bc_substantial_used.csv`). Die Ähnlichkeitsklassen sind Textmessungen, keine
klinischen Aussagen; ob eine Umbenennung die Bedeutung verschiebt, entscheidet die bestätigende
Person. Unter der §10.1-Regel bleibt **jede** Titeländerung unabhängig vom Schweregrad
`pending_review` — die Schweregradsicht beantwortet nur die Frage, ob die unveränderten ~70–73 %
fachlich belastbar bleiben.

Maschinell würde jede bestätigte id nur in `confirmed_catalog_version_ids` eingetragen; das Gate
bindet automatisch alle bestätigten ids außer 43. Eine Bestätigung ist keine Ladeautorisierung.

### 22.1 Substanzielle Titeländerungen je Version (Endauswertung der Review-Dateien, 22.12.2026)

| id | substanzielle Codes (Katalog) | davon genutzt | genutzte Zeilen | davon mit eindeutigem Ziel | min. Ähnlichkeit |
| --- | --- | --- | --- | --- | --- |
| 27 | 52 | 27 | 4.662 | 39 | 0,09 |
| 28 | 32 | 16 | 3.879 | 22 | 0,27 |
| 29 | 32 | 14 | 4.202 | 22 | 0,27 |
| 30 | 34 | 12 | 3.077 | 22 | 0,18 |

Zusätzlich grenzwertig (mittlere Umformulierungen, genutzt): id 27: 157 Codes/30.635 Zeilen,
id 28: 132/28.197, id 29: 128/26.903, id 30: 117/27.236 — alle ebenfalls in
`data/output/condition_phase_b_title_review.csv` (Spalte `change_class`).
**Klarstellung zu Aufgabe 9:** Textähnlichkeit ist ausschließlich ein Sichtungs-Hilfsmittel;
eine Freigabe allein aufgrund ähnlicher Beschreibungen findet nicht statt — angewendet wird nur
die §10.1-Regel (identischer normalisierter Titel + eindeutiges Standard-Ziel), alles andere hält
das Gate.

### 22.2 Messbasierte Freigabeempfehlung je Version (Entwurf zur namentlichen Bestätigung — keine Freigabe durch den Agenten)

* **id 27 (2010): Freigabe unter §10.1 möglich** — auto 457.852 Zeilen (70,37 %); Substantial-
  Sichtung Umfang: 27 genutzte Codes, überschaubar; Gate hält alle 51.512 geänderten + 38.513
  entfernten Zeilen zurück.
* **id 28 (2011): Freigabe unter §10.1 möglich** — auto 451.436 (71,32 %); geringste Substantial-
  Last der Phase (16 genutzte Codes).
* **id 29 (2012): Freigabe unter §10.1 möglich** — auto 466.159 (72,48 %); 14 genutzte
  Substantial-Codes.
* **id 30 (2013): Freigabe unter §10.1 möglich** — auto 503.585 (72,87 %); 12 genutzte
  Substantial-Codes; niedrigste Änderungsquote der Phase (5,63 % Katalog).

Voraussetzung in allen vier Fällen ist die (getrennt dokumentierbare) fachliche Sichtung der
Substantial-Dateien oder der ausdrückliche Verzicht darauf nach Art der Option-A-Entscheidung
zu §20.4.

### 22.3 Endgültiger Freigabeblock Phase B (ausgefüllt 22.12.2026)

> *„Ich, **Egor Porotikov**, bestätige am **22.12.2026** nach Sichtung der
> Substantial-Review-Datei (§22.1 / `condition_phase_b_title_review.csv`, als Evidenz
> berücksichtigt; nicht nachgewiesene semantische Gleichwertigkeit wird nicht behauptet):
> diagtypid **[x] 27 [x] 28 [x] 29 [x] 30** jeweils ausschließlich nach der §10.1-Regel —
> freigegeben sind nur Codes, die sämtliche bestehenden CD-D6-Prüfungen bestehen; geänderte,
> entfernte, mehrdeutige und nicht eindeutig standardisierbare Codes bleiben ausgeschlossen.
> Diese Bestätigung ist keine Ladeautorisierung."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**
>
> *Protokoll:* Namentliche Chat-Erklärung vom 22.12.2026 zusammen mit §23.3
> („Ich, Egor Porotikov, bestätige am 22.12.2026 die begrenzte Freigabe gemäß Dossier §22.3 und
> §23.3…"). Umsetzung: `confirmed_catalog_version_ids` ergänzt um 27–30, Titel-Gate bindet
> zusätzlich [27–30].

## 23. Freigabevorlage Phase C — ICD-10-GM 2004–2009 (ids 21–26) (vollständig untersucht 22.12.2026, **unbestätigt**)

Einzelprüfung je Version wie gefordert; Zahlen aus §21. **Keine pauschale Freigabe**: alle sechs
Versionen sind tier_c (Titeländerungsanteil 9,09–15,38 % im Katalog, bei id 21 auf 13 genutzte
Zeilen allerdings kaum aussagekräftig), und die Freigabetexte der früheren Stufen gelten unverändert
fort (Gate-Effekt: nur unveränderte Titel + eindeutiges Ziel).

**Volle Untersuchung (Messlauf 22.12.2026, read-only).** Disjunkte Klassen je Version:

| id | Jahr | Codes genutzt | Zeilen | auto (unverändert + eindeutig) | mehrdeutig (unverändert) | andere Domain (unverändert) | kein Ziel (unverändert) | Titel geändert (alle Ziele) | entfernt |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 21 | 2004 | 13 | 13 | **9 (69,23 %)** | 0 | 1 | 0 | 2 | 1 |
| 22 | 2005 | 1.573 | 7.342 | **4.744 (64,61 %)** | 87 | 616 | 162 | 930 | 803 |
| 23 | 2006 | 7.820 | 519.954 | **365.352 (70,27 %)** | 7.571 | 48.295 | 6.977 | 48.152 | 43.607 |
| 24 | 2007 | 8.020 | 560.986 | **386.654 (68,92 %)** | 8.657 | 58.961 | 7.257 | 51.016 | 48.441 |
| 25 | 2008 | 8.138 | 582.376 | **400.886 (68,84 %)** | 9.252 | 62.998 | 8.472 | 56.585 | 44.183 |
| 26 | 2009 | 8.352 | 616.892 | **425.062 (68,90 %)** | 10.159 | 65.976 | 11.362 | 60.273 | 44.060 |

**Schweregrad der Titeländerungen** (Methode §18.2a; Review-Datei
`data/output/condition_phase_c_title_review.csv`, substanzielle Teilmenge in
`condition_phase_bc_substantial.csv`):

| id | geänderte Codes (Katalog) | genutzt | nur Klammer | geringfügig | mittel | **substanziell** | subst. Zeilen (genutzt) | subst. mit eindeutigem Ziel |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 21 | 1.471 | 2 | 108 | 919 | 363 | **81** | 1 | 72 |
| 22 | 1.039 | 154 | 109 | 586 | 284 | **60** | 63 | 50 |
| 23 | 1.046 | 515 | 110 | 599 | 278 | **59** | 5.865 | 49 |
| 24 | 1.011 | 467 | 110 | 574 | 269 | **58** | 6.929 | 48 |
| 25 | 1.013 | 488 | 110 | 567 | 275 | **61** | 7.693 | 51 |
| 26 | 821 | 434 | 16 | 502 | 244 | **59** | 7.546 | 50 |

**id 21 (2004) — alle 13 genutzten Zeilen einzeln untersucht** (Einzelzeilen mit Titeln in
`data/output/condition_2004_used_rows.csv`): 10 Zeilen Titel unverändert — davon 9 mit eindeutigem
Standard-Ziel (auto-fähig) und 1 in einer Nicht-Condition-Domain; 2 Zeilen Titel geändert (beide mit
eindeutigem Ziel, vom Gate gehalten; 1 davon in der Klasse substanziell); 1 Zeile entfernt aus
Katalog 43. Bei 13 Zeilen ist keine Stichprobe nötig — die Review-Datei ist die Vollständigkeit
selbst; eine fachliche Sichtung aller 13 Zeilen ist vor einer Bestätigung von id 21 zumutbar und
wird hiermit vorgelegt.

**id 22 (2005):** niedrigster Auto-Anteil des Programms (64,61 %), tiny Umfang (7.342 Zeilen) —
Bestätigung oder Verwurf wirken sich praktisch nicht auf die Gesamtdeckung aus.

**id 23 (2006) — Sonderfall §17, hier unverändert fortgeführt:** die §17-Einzelprüfung der
Elternfall-Kette (6 Paare: 4 A / 2 C) bleibt die maßgebliche Einzelfallbasis; §17.6 ist unbefüllt
und die vier A-Paare bleiben pending — **keine automatische Freigabe über eine Versionsbestätigung**.
Gleiches gilt gespiegelt: eine Versionsbestätigung von 23 (auto 365.352 Zeilen, 519.954 genutzt)
ersetzt §17.6 nicht und wird nicht ersetzt; Entscheidung zu 23 deshalb bitte ausdrücklich mit
Vermerk, ob Versionsfreigabe, §17.6-Paare oder beides gemeint ist.

**ids 24–26 (2007–2009):** je ~561.000–617.000 genutzte Zeilen, auto 68,84–68,92 %,
substanziell-genutzte Zeilen 6.929–7.693 je Version — fachliche Sichtungen über die
Substantial-Dateien vorzulegen wie bei Phase B.

Historische **Einzelcode-Freigaben** (Programm-Punkt 13): für zurückgehaltene Codes mit
eindeutigem Ziel (z. B. 25.912 entfernte Zeilen allein bei 2006) existiert die fertige,
ungebaute Designskizze `historical_code_confirmations` (§17.5) — unterzeichnet je
`(diagnr, diagtypid)`-Paar, Titel-Zustand pro Lauf neu gemessen, fail-closed. Sie ist für jede
Phase-C-Version erweiterbar, braucht aber je Paar eine namentliche Bestätigung; nichts davon ist
implementiert.

### 23.1 Endauswertung der Review-Dateien (substanzielle Änderungen, 22.12.2026)

| id | substanzielle Codes (Katalog) | davon genutzt | genutzte Zeilen | davon mit eindeutigem Ziel | min. Ähnlichkeit |
| --- | --- | --- | --- | --- | --- |
| 21 | 81 | 1 | 1 | 72 | 0,09 |
| 22 | 60 | 12 | 63 | 50 | 0,09 |
| 23 | 59 | 39 | 5.865 | 49 | 0,09 |
| 24 | 58 | 40 | 6.929 | 48 | 0,09 |
| 25 | 61 | 42 | 7.693 | 51 | 0,09 |
| 26 | 59 | 40 | 7.546 | 50 | 0,09 |

Grenzwertige mittlere Umformulierungen (genutzt): id 23: 162 Codes/25.295 Zeilen, id 24:
151/27.607, id 25: 165/32.907, id 26: 151/36.473; ids 21/22: 363/0 bzw. 80/619. Wie in §22.1:
Ähnlichkeit ist nur Sichtungs-Hilfsmittel, Freigabegrund ist ausschließlich §10.1.

### 23.2 Messbasierte Freigabeempfehlung je Version (Entwurf zur namentlichen Bestätigung — keine Freigabe durch den Agenten)

* **id 21 (2004): Freigabe unter §10.1 vertretbar** — Vollständigkeit statt Stichprobe: alle 13
  genutzten Zeilen liegen einzeln in `condition_2004_used_rows.csv` (10 unverändert, davon 9
  auto-fähig; 2 geändert; 1 entfernt). Minimale Auswirkung (+9 Zeilen), minimale Sichtungslast.
* **id 22 (2005): Freigabe unter §10.1 vertretbar** — 7.342 Zeilen, auto 64,61 %; 12 genutzte
  Substantial-Codes (63 Zeilen); geringe Auswirkung.
* **id 23 (2006): gesonderte Behandlung wie befohlen** — messbasiert läge eine
  Versionsfreigabe auf Augenhöhe mit 24–26 (auto 365.352, 70,27 %), **empfohlen wird jedoch,
  id 23 als Version offen zu lassen** und ausschließlich über §17.6 (die vier A-Paare, je Paar
  namentlich) zu entscheiden: Die Elternfall-Kette ist genau dort fachlich geprüft, und eine
  Versionsfreigabe würde die paare nicht schneller freigeben. §17.6 bleibt unbefüllt; die vier
  A-Paare bleiben ohne eigene Freigabe pending.
* **ids 24, 25, 26 (2007–2009): Freigabe unter §10.1 möglich** — je ~68,9 % auto
  (386.654 / 400.886 / 425.062 Zeilen); Substantial-Sichtungsumfang 40–42 genutzte Codes je
  Version; entfernt/geändert hält das Gate (44.060–48.441 bzw. 51.016–60.273 Zeilen).

### 23.3 Endgültiger Freigabeblock Phase C (ausgefüllt 22.12.2026)

> *„Ich, **Egor Porotikov**, bestätige am **22.12.2026** nach Sichtung der
> Substantial-Review-Datei (§23.1 / `condition_phase_c_title_review.csv`, für id 21 der
> Vollständigkeitsdatei `condition_2004_used_rows.csv`) — als Evidenz berücksichtigt; nicht
> nachgewiesene semantische Gleichwertigkeit wird nicht behauptet — diagtypid:
> **[x] 21 [x] 22 [ ] 23 [x] 24 [x] 25 [x] 26** jeweils ausschließlich nach der §10.1-Regel.
> id **23 (2006) ist ausdrücklich NICHT enthalten** und bleibt unbestätigt; dazu bedarf es einer
> gesonderten Entscheidung (§17.6 je Code-Paar und/oder eine ausdrücklich als solche bezeichnete
> Versionsentscheidung). Freigegeben sind nur Codes, die sämtliche bestehenden CD-D6-Prüfungen
> bestehen; geänderte, entfernte, mehrdeutige und nicht eindeutig standardisierbare Codes bleiben
> ausgeschlossen. Diese Bestätigung ist keine Ladeautorisierung."*
>
> Bestätigt durch: **Egor Porotikov**  Datum: **2026-12-22**
>
> *Protokoll:* Namentliche Chat-Erklärung vom 22.12.2026 zusammen mit §22.3; die vier historischen
> Code-Paare aus §17 bleiben ausdrücklich pending. Umsetzung: 21, 22, 24, 25, 26 in
> `confirmed_catalog_version_ids`; id 23 bleibt in der Pending-Liste.

### 23.4 Endausblick des Programms (rein rechnerisch, 22.12.2026)

Würden alle Empfehlungen aus §22.2 und §23.2 (Phase B 27–30; Phase C 21, 22, 24–26; id 23 offen)
namentlich bestätigt, wäre jede verwendete ICD-10-GM-Version von 2004 bis 2026 außer id 23
bestätigt; die Auto-Deckung des Gesamtprogramms (alle 15.295.834 genutzten Zeilen 2004–2026)
stiege von heute 52,10 % (freigegebener Bereich 31–43) auf **72,34 %** — innerhalb des dann
bestätigten Bereichs wären 11.065.724 von 14.775.880 Zeilen (74,89 %) auto-fähig. Die verbleibenden
offenen Punkte wären ids 10 und 20 (außerhalb des Programms
2004–2026) und id 23 (§17-Einzelfallweg). Eine Zusatzentscheidung zu 23 über einen der beiden Wege
(§17.6 je Paar und/oder eine ausdrücklich bezeichnete Versionsentscheidung) wäre der letzte
Baustein. Alle Zahlen: §21–§23; aktiviert wird erst nach §22.3/§23.3.
**Status 22.12.2026: §22.3 und §23.3 wurden von Egor Porotikov bestätigt und umgesetzt —
`confirmed_catalog_version_ids` = `[21, 22, 24, …, 43]` (22 ids, id 23 bewusst ausgenommen),
Titel-Gate bindet [21–42] ohne 23; die rechnerische Endabdeckung des §23.4 ist eingetreten
(72,34 % des Gesamtprogramms auto-fähig).**

---

## 24. CD-D13 - Deduplizierung (Entwurf 23.12.2026; **von Egor Porotikov am 23.12.2026 namentlich bestätigt - §24.8; implementiert, §24.5/§24.6**)

**Status 23.12.2026 (Nachtrag): BESTÄTIGT. Egor Porotikov bestätigte am 23.12.2026 die Strategie B
mit Grandfathering gemäß dem Regeltext 24.2 namentlich (§24.8). Die Entscheidung ist als
`deduplication`-Block in `mappings/condition_occurrence_mapping.json` erfasst und wird ausschließlich
von `shared/condition_deduplication.py` ausgeführt, die beide Runner nach dem Transform und vor der
Validierung schalten. CD-D1..CD-D12, das Titel-Gate und CD-D10 bleiben unverändert; die
Einzel-Datensatz-Autorisierung der Loader bleibt in Kraft. Die Signatur 24.8 ist die einzige
Freigabe dieser Sektion.**

### 24.1 Anlass und Messgrundlage (read-only, 23.12.2026)
Der Einzel-Load-Pfad maß 10 load_ready-Klassifizierungen bei genau einer geladenen Zeile.
Gruppierung nach `falldiagnosenid` (aggregiert, keine Patientenwerte):

| falldiagnosenid | Code/Version/Ziel-Concept | Klassifizierungen | diagartid-Werte | hauptneben | feststdatum | Storno |
|---|---|---|---|---|---|---|
| 13342 | I80.1 [23] -> 439314 | 4 (15132 geladen, 15133, 28028, 28029) | 2, 4, 4, 5 | gemischt H/N | 3 Werte, Spread 2 Tage | keine |
| 13343 | C54.8 [23] -> 198082 | 4 (15134, 15135, 27985, 28030) | 2, 4, 4, 5 | gemischt H/N | 3 Werte, Spread 2 Tage | keine |
| 37086 | I89.8 [23] -> 435835 | 2 (62510, 62511) | 4, 5 | nur N | identisch | keine |

Kein Gruppen-innanterchied bei Code, Katalogversion, Ziel-Concept oder Typ-Concept (32020);
Elternbesuch und Person je Gruppe eindeutig. Fachlich handelt es sich um
**Dokumentationsstufen derselben Diagnose** (`diagnoseart`: 2 = Aufnahmediagnose,
4 = Fachabteilungs-Entlassdiagnose, 5 = Entlassdiagnose), nicht um verschiedene klinische
Ereignisse. Zusatzbefund auf Personenebene: 1 von 29 Fall-Code-Paaren trägt zwei
`falldiagnosenid`-Zeilen (Doppel-Dokumentation über Diagnosenzeilen hinweg; für Strategie C
relevant, hier nicht behandelt).

### 24.2 Vorgeschlagener Regeltext CD-D13 (Strategie B mit Grandfathering)
1. Ziel: genau **eine** `condition_occurrence`-Zeile je `falldiagnosenid` (Diagnosezeile des Falls).
2. Auswahl unter den Klassifizierungen der Gruppe, in dieser Reihenfolge:
   a) nur aktive Klassifizierungen (Stornoausschluss wie CD-D1);
   b) `diagartid = 5` (Entlassdiagnose), sonst c) `diagartid = 4` (FA-Entlassdiagnose),
      sonst d) `diagartid = 2` (Aufnahmediagnose), sonst e) übrige `diagartid` (niedrigste Priorität);
   f) bei Gleichstand spätestes `feststdatum` (ohne Datum zuletzt),
   g) bei weiterem Gleichstand kleinste `falldiagartid`.
3. **Grandfathering:** steht im Ziel bereits die `condition_occurrence_id` einer Klassifizierung
   dieser Gruppe, gilt die Gruppe als abgeschlossen. Die geladene Zeile wird nicht verändert
   (kein Update, kein Delete); für die Gruppe wird kein zweiter Insert vorbereitet.
4. **Fail-closed bei widersprüchlicher Gruppe:** tragen aktive Klassifizierungen derselben Gruppe
   unterschiedliche Codes, Katalogversionen oder Ziel-Concepts, unterbleibt jede Auswahl; alle
   Klassifizierungen dieser Gruppe bleiben `pending_review`. Eine automatische klinische Auswahl
   findet nicht statt (Nicht-Auswahl-Disziplin bleibt gewahrt: ausgewählt wird nur die
   Dokumentationsstufe, niemals ein Concept gegen ein anderes).
5. Die geladene Zeile 15132 (Gruppe 13342) bleibt unabhängig von der Auswahlpriorität kanonisch;
   das Grandfathering steht über der Prioritätenkette.

### 24.3 Messung der Auswirkung am echten Fall (read-only, 23.12.2026)
Widerspruchsfreie Gruppen: 3 von 3. Grandfathering trifft Gruppe 13342 (geladene 15132).
Kanonische Kandidaten nach 24.2: 15135 (C54.8) und 62511 (I89.8); Gruppe 13342: keine Auswahl
(Grandfathering). Ergebnis statt 8 weiterer Einzel-Inserts: **2**. Die geladene Zeile 15132 wäre
auch ohne Grandfathering nicht die Prioritätsauswahl (ihr `diagartid` ist 4; kanonisch wäre
15133 mit `diagartid` 5) - das Grandfathering ist daher zwingender Teil der Regel, nicht optional.

### 24.4 Auswirkung auf CD-D10 (ID-Regel)
Die ID-Regel bleibt unverändert: `condition_occurrence_id` = normalisiertes `falldiagartid` der
**ausgewählten** Klassifizierung. Kein neues ID-Schema, keine abgeleiteten Hashes.
Konsequenzen: (a) Idempotenz wirkt künftig auf zwei Ebenen - ID-Konflikt wie heute PLUS
Gruppen-Konflikt (Grandfathering); (b) Drift-Risiko: reichte das Quellsystem nachträglich eine
höherprioritäre Klassifizierung ein, bleibt die einmal geladene Zeile kanonisch (Vorzug
Bestandsschutz vor Neuordnung), die Gruppe wird nie zweizeilig; (c) ein Gruppen-Konflikt ist wie
ein ID-Konflikt zu behandeln: niemals Update, niemals Überschreiben.

### 24.5 Auswirkung auf Loader und Runner (gebaut am 23.12.2026 nach §24.8)
Umgesetzt: Gruppenauswahl in `shared/condition_deduplication.py` (einzige Produktions-Heimat;
Transform bleibt dedup-frei), executed vom Single-Load-Runner (vor der Validierung, Gruppen-
existenzprüfung gegen das Ziel via READ-ONLY-Snapshot) und vom Chain-Runner (nur im Modus
approved). Neue aggregierte DQ-Gründe: `grandfathered_group_already_loaded_cd_d13`,
`superseded_by_cd_d13_group_selection`, `dedup_conflicting_group_no_selection_cd_d13`. Die
Einzel-Load-Prüfung "genau eine load_ready-Zeile je Schlüssel" bleibt unverändert; eine
grandfathered Gruppe liefert folglich 0 Zeilen und der Runner bricht mit CD-D13-Hinweis ab.
Der Loader selbst blieb unangetastet: ein INSERT, dry-run-Default, Doppel-Flag,
ID-Konflikt statt Update.

### 24.6 Synthetischer Nachweis (23.12.2026, realisiert)
`tests/test_condition_deduplication.py` enthält weiterhin die rein testseitige
Referenzimplementierung (die nicht in Produktionsmodule wandern darf - wie
`tests/condition_rule_examples.py`), dazu jetzt die Geprüft-den-Signaturzustand-Guards:
signierter Registry-Block (Name, Datum, Kette, Grandfathering mandatory), Produktions-Heimat
nur in shared-Modul + Runner, Transform und Loader bleiben dedup-frei, config-Validator
verwirft unsignierte/abgedriftete Blöcke, sowie die Produktions-Semantik-Tests
(Prioritätenkette, Grandfathering über die ganze Gruppe inkl. gestorbener Geschwister,
Fail-closed, Validator-Routing je Zustand). Der Single-Load-Runner hat eigene CD-D13-Pfade in
`tests/test_condition_single_load.py`; seine übrigen Loader-Tests laufen bewusst ohne den Block,
um Loader und Dedup getrennt zu prüfen.

### 24.7 Freigabe
CD-D13 ist durch Egor Porotikov namentlich zu bestätigen (Text von 24.2, Scope:
Deduplizierungsauswahl; keine Auswirkung auf Concepts, Versionen oder Titel-Gate).
**Erfüllt am 23.12.2026 - §24.8.** Eine Aktivierung der Bulk-Verarbeitung ist damit nicht
erteilt und bleibt unentschieden.

### 24.8 Namentliche Bestätigung CD-D13 (23.12.2026)
Egor Porotikov bestätigte am 23.12.2026 wörtlich: „Ich, Egor Porotikov, bestätige am 23.12.2026
die fachliche Entscheidung CD-D13 gemäß Dossier §24.2." Freigegeben: Strategie B (eine
OMOP-Zeile je `falldiagnosenid`), Auswahl nach 24.2 (nur aktive; diagartid 5 > 4 > 2; spätestes
`feststdatum`; kleinste `falldiagartid`), Grandfathering verpflichtend - bereits vertretene
Diagnosegruppen dürfen nicht erneut geladen werden und die vorhandene Zeile bleibt unverändert;
bei widersprüchlichen Codes, Versionen oder Ziel-Concepts: `pending_review`, kein Insert.
Nicht freigegeben: Bulk-Load, Änderungen an CD-D1..CD-D12, CD-D10, Titel-Gate oder
Versionsbestätigungen. Erfassung: `mappings/condition_occurrence_mapping.json`
(`deduplication`-Block, approved_by Egor Porotikov, approved_at 2026-12-23).
Nachweis der Auswirkung nach der Implementierung, read-only am echten Fall (23.12.2026):
10 bisher load_ready-Zeilen werden nach CD-D13 zu **2** Insert-Kandidaten (15135 C54.8->198082,
62511 I89.8->435835); Gruppe 13342 grandfathered (4 Zeilen), widerspruchsfreie Gruppen 3/3,
0 conflicting; die geladene Zeile 15132 bleibt die einzige Zielzeile (1 Zeile, unverändert).
Regression nach der Umstellung: 706 passed / 11 skipped.
