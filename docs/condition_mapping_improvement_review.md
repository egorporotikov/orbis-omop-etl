# CONDITION_OCCURRENCE Mapping-Verbesserungsrunde: 288 offene Zeilen der 50-Patienten-Kohorte

**Stand: 29.12.2026. Reines Prüfungsdossier — keine Freigabe, keine Implementierung, keine
Datenänderung, keine Commits.** Alle Messungen read-only gegen die isolierte Docker-Kopie
(`docs/docker_real_data_integration_test.md`); Katalog-/Populationswerte zusätzlich aus dem
Datalake (read-only). Es wurde keine Gate-Umgehung implementiert; jede Simulation läuft durch
die echten Resolver-/Transform-/CD-D13-/Validator-Funktionen mit **synthetischen In-Memory-
Configs** (die ausgelieferte Registry, alle Pins und alle Signaturen sind unberührt).

## 1. Ausgangslage

Die Kohorte (deterministische 50-Patienten-Selektion) ist real geladen: **50 Personen / 191 Besuche /
798 Details / 1.067 Conditions** in der Ziel-DB. Der aktuelle CONDITION-Zustand (validiert durch
Neu-Ausführung der Produktionstail-Funktionen, Reconciliation fehlerfrei):

| Bucket | Zeilen |
| --- | --- |
| already_in_target | 1.067 |
| pending | 953 |
| excluded (überwiegend CD-D13 `superseded`/`grandfathered` + CD-D3/CD-D4) | 3.651 |
| load_ready / rejected | 0 / 0 |

Die 953 Pendings partitionieren disjunkt nach dem ersten blockierenden Gate: **665 CD-D8
(parent_visit_absent)** + **199 CD-D5 (kein Concept)** + **89 CD-D6a (Titel-Gate)** = 953. Gegenstand
dieser Runde sind die **288 Mapping-Gap-Zeilen** (199 + 89). Sie verteilen sich auf **203
(Code, Version)-Paare** und **147 verschiedene Codes**. Installierte Vokabel: **ICD10GM 2026**
(gemessen); Typ-Concept 32020 wie freigegeben.

Elternzustand aller 288 Gap-Zeilen (CD-D8 läuft als letztes Gate, blockiert hier aber noch zusätzlich):
231 Elternbesuche bereits im Target, 52 Eltern außerhalb des Abgeschlossen-Scopes (offene Fälle ohne
Entlassdatum — dieselbe Gruppe wie die 584 des VISIT-Scope-Berichts), 5 Eltern lid-13-Fälle
(abgeschlossen, unklassifiziert — Gegenstand von `docs/visit_lid13_mapping_review.md`).

## 2. Historische Vocabulary-Versionen (Phase 1)

### 2.1 Versionen 10 und 20

Identifiziert über `orbis.diagnosetyp`: id 10 = „ICD-10.Vers 1.3“ (gesamt **5** Zeilen im Programm),
id 20 = „ICD-10 Vers 2.0 SGB-V“ (gesamt **6** Zeilen). Beide sind **Vor-GM-Altlasten**, keine
ICD-10-GM-Versionen; im Amtlichen Verschlüsselkatalog ohne Gegenstück. **In der 50-Patienten-Kohorte
treten beide in keiner einzigen Zeile auf** (gemessen: 0 von 288 Gap-Zeilen, 0 von 5.671
Candidates). Eine Versionsbestätigung für 10/20 hätte für diese Kohorte Nutzen 0; die
Einzelfall-Paare gehören eher als Altlasten-Kodierfehler in eine spätere Quellenprüfung.

### 2.2 Version 23 (ICD-10-GM 2006) — die einzige offene Versionsgruppe der Kohorte

Alle 134 Zeilen mit ungeklärter Katalogversion gehören zu **diagtypid 23** (Population 519.954
Programm-Zeilen; §15/§19 des Approval-Dossiers). Für jedes betroffene Paar wurde mit der echten
Messfunktion `extract_condition_code_title_states` (Referenz 43) gelesen:

| Messgröße (Code|23-Paare der Kohorte) | Wert |
| --- | --- |
| gemessene Paare | 141 |
| Titel **unchanged** gegen 43 | 84 (davon 66 technisch-eindeutige Paare, s. §5) |
| Titel changed | 38 |
| Titel removed | 19 |
| mapped_unique + Titel unchanged (releasable) | 97 Zeilen / 66 Paare |
| mapped_unique + Titel changed/removed | 29 Zeilen / 21 Paare |
| ambiguous / maps_to_missing auf v23 | 7 + 1 Zeilen (→ §4) |

Checkliste je betroffene Paar-Gruppe (Antwort identisch für alle 134 v23-Zeilen, einzeln gemessen):
Code vorhanden? ja (141/141 haben Quell-Conzept außer 0). Historischer Titel vorhanden? ja.
Titel unverändert? 84/141. Standard-Concept eindeutig? 97 Zeilen ja. Domain Condition? ja
(including via maps-to). Maps-to vorhanden? ja außer 1 Paar (C78.0|23, §4). Vocabulary bestätigt?
**nein — Version 23 ist global unbestätigt** (`pending`), bestätigt sind nur die vier namentlich
gezeichneten Paare CD-23-A1…A4 (§17.6). Fachliche Freigabe? nein, sonst wären die Zeilen nicht pending.

**Alle bestehenden Pins und die §17.6-Paare blieben unverändert**; die Simulationen (§7) arbeiteten
ausschließlich mit In-Memory-Kopien.

## 3. Mapping-Probleme im Überblick (Phase 2)

Die 288 Gap-Zeilen nach technischem Vokabel-Befund (`ConditionConceptAnalyzer`, unverändert):

| Code-State | Zeilen | Bedeutung |
| --- | --- | --- |
| mapped_unique_standard_target (Version pending) | 134 | rein Versions-/Titelentscheidung |
| ambiguous_standard_target | 67 | mehrere gültige Standard-Ziele |
| maps_to_relationship_missing | 4 | Quell-Conzept ohne maps-to |
| code_absent_from_vocabulary | 2 | Code literal nicht in ICD10GM 2026 |
| source_concept_deprecated | 0 | — |
| mapped_unique, Titel-Gate held (Version bestätigt) | 89 | CD-D6a |

### 3.1 M51.1, Version 43 (Sonderprüfung laut Auftrag)

Version 43 ist Referenzversion und freigegeben; das Titel-Gate gilt für sie nie. M51.1|43 (3
Diagnosezeilen; über alle Versionen 10 Zeilen, v33–43) bleibt dennoch CD-D5: der Quell-Concept
37088861 hat **zwei gültige Standard-Ziele** — 75344 „Intervertebral disc disorder“ und 4216397
„Nerve root disorder“. Das ist das systematische Muster der Dagger-/Asternus-Kodierung: ICD-10-GM
getrennte Morphologie-/Manifestations-Codes haben im Installationsstand kein Kombinations-Konzept,
und die Mapping-Disziplin verbietet die Auswahl eines Ziels (`never pick one of several standard
targets`). **Kein Automatismus, kein Titelproblem — reines Reviewer-Entscheidungsobjekt (§8 E-3).**

### 3.2 Übrige Ambiguität

30 Codes, 67 Zeilen; Kandidatenziele je Code gemessen. Muster: E10/E11-
Komplikationscodes (Krankheit + Folgezustand), S-/T-Verletzungscodes (Region + Art), G83.6 mit drei
Kandidaten. Alle bleiben concept 0 + pending_review — korrekt, so vorgesehen. Vollständige Liste
(Zeilen = Kohorten-Häufigkeit über alle Versionen; Kandidaten = gemessene gültige Standard-Ziele,
**keine Auswahl**):

| Code | Zeilen | Versionen | Kandidatenziele (Messung) |
| --- | --- | --- | --- |
| M51.1 | 10 | 33,38–43 | 75344, 4216397 |
| E11.30 | 8 | 35–38,40 | 201826, 443733 |
| J69.0 | 5 | 23,38,43 | 4110180, 4112839 |
| T81.0 | 5 | 27,30,33,36 | 437312, 442019 |
| E11.40 | 4 | 35,40,41 | 201826, 376065 |
| E11.73 | 4 | 27,35 | 201826, 443732 |
| F13.2 | 3 | 30,35,40 | 4193868, 37165431 |
| M25.56 | 3 | 30,31,35 | 72986, 77074 |
| E11.75 | 2 | 33 | 201826, 4087682 |
| G83.6 | 2 | 37,43 | 4091559, 4092725, 4101800 |
| L03.10 | 2 | 23,31 | 435613, 4181064 |
| E10.11 | 1 | 23 | 201254, 439770 |
| E10.30 | 1 | 23 | 201254, 42538169 |
| E10.40 | 1 | 34 | 201254, 42535539 |
| E10.41 | 1 | 37 | 201254, 4225055 |
| E10.60 | 1 | 33 | 201254, 442793 |
| E10.61 | 1 | 33 | 201254, 442793 |
| E11.20 | 1 | 23 | 201826, 443731 |
| E11.50 | 1 | 23 | 201826, 443729 |
| E11.60 | 1 | 35 | 201826, 442793 |
| E11.61 | 1 | 23 | 201826, 442793 |
| I08.2 | 1 | 35 | 435829, 4111565 |
| J84.1 | 1 | 26 | 4119786, 4197819 |
| O33.5 | 1 | 24 | 444094, 37165996 |
| S13.4 | 1 | 24 | 4094343, 4096315 |
| S63.58 | 1 | 24 | 444129, 4094343 |
| S63.60 | 1 | 26 | 81454, 4094343 |
| S63.61 | 1 | 26 | 81454, 4094343 |
| S66.1 | 1 | 28 | 81454, 4194894 |
| S83.6 | 1 | 28 | 444132, 4094343 |

### 3.3 maps_to_relationship_missing (4 Zeilen)

C77.1|30, C78.0|23, C78.1|30, C78.7|27 (Sekundäre Neoplasien): Quell-Concepts vorhanden
(37093672 / 37081394 / 37081395 / 37081401), aber **keine gültige maps-to-Beziehung** in ICD10GM 2026.
Das kann nur die Vokabel selbst (Upstream-Maps-to) lösen; keine ETL-Seite kann und darf das erzeugen.

### 3.4 Code absent (2 Zeilen): Dagger-Suffix-Entscheidungsfall

`H36.0*|37` und `G82.0-|34` sind literal nicht in ICD10GM 2026. Genau dafür existiert CD-D12
(`dagger_strip_activation`), dessen Aktivierung ein **bewusst separater, expliziter Schritt** ist
(`off_by_default`). Diese zwei Zeilen sind das gesamte gemessene Aktivierungs-Argument der Kohorte.

## 4. Kategorien (Phase 3) — disjunkt, ohne Doppelzählung

Zuerst die härteste technische Blockierung; jede Zeile genau einmal:

- **D — Kein gültiges Standard-Concept:** kein einziges gültiges Ziel (absent / maps_to_missing /
  not_valid / invalid / not_standard).
- **C — Mehrdeutiges Mapping:** ≥ 2 gültige Standard-Ziele.
- **B — Technisch eindeutig, Titelreview nötig:** genau ein Standard-Ziel, aber Titel gegen 43
  changed/removed (held oder bei Versionsfreigabe held werdend).
- **A — Technisch eindeutig, Versionsreview nötig:** genau ein Standard-Ziel, Version nicht
  bestätigt, Titel unchanged.
- **E — Weitere Untersuchung:** Rest (unbekannter Titelzustand u. ä.).

| Kategorie | Zeilen | Paare/Codes | Anteil an 288 |
| --- | --- | --- | --- |
| A | **97** | 66 Paare (alle v23) | 33,7 % |
| B | **118** | 56 Paare (CD-D6a, Versionen 24–40) + 21 Paare (v23, Titel changed/removed) | 41,0 % |
| C | **67** | 30 Codes | 23,3 % |
| D | **6** | 6 Paare (4 maps_to_missing + 2 Dagger-literal) | 2,1 % |
| E | **0** | — | 0 % |
| Summe | **288** | | 100 % |

Damit ist die Antwort auf die Kernfrage technisch vollständig: **ein Drittel der offenen Zeilen braucht nur
eine Versions-/Paarentscheidung, 41 % brauchen eine Titelentscheidung, 23 % eine
Ambiguitäts-/Kombinationsentscheidung, 2 % sind vokabelseitig bzw. Dagger-seitig.**

## 5. Kategorie A: 66 Paare, 97 Zeilen — das Fertig-Paket

Alle Paare: Version 23, `mapped_unique_standard_target`, Titel **unchanged** gegen 43, gemessenes
eindeutiges Standard-Ziel (Concept-Ids sind Messergebnisse der installierten Vokabel, keine
Auswahl). Elternspalte: `T` = Elternbesuch im Target (sofort ladefähig), `O` = Eltern offen/offener
Fall, `L` = Eltern lid-13.

| Code | Version | Zeilen | gemessenes Standard-Ziel | Eltern |
| --- | --- | --- | --- | --- |
| C34.3 | 23 | 1 | 4157454 | T |
| C50.8 | 23 | 1 | 4092513 | T |
| C50.9 | 23 | 2 | 4162253 | O |
| C64 | 23 | 1 | 198985 | O |
| D38.1 | 23 | 1 | 4317685 | T |
| D62 | 23 | 3 | 434894 | T |
| E04.9 | 23 | 1 | 141825 | T |
| E05.9 | 23 | 1 | 138387 | T |
| E78.5 | 23 | 3 | 432867 | T |
| E86 | 23 | 3 | 37311320 | T |
| E87.1 | 23 | 1 | 435515 | T |
| E87.2 | 23 | 1 | 435517 | T |
| E87.5 | 23 | 1 | 434610 | T |
| E87.6 | 23 | 2 | 437833 | T |
| F03 | 23 | 1 | 4182210 | T |
| F10.2 | 23 | 2 | 435243 | T |
| F32.9 | 23 | 1 | 3656234 | T |
| F34.1 | 23 | 1 | 433440 | T |
| G40.9 | 23 | 1 | 380378 | T |
| G81.1 | 23 | 1 | 375528 | T |
| G81.9 | 23 | 2 | 374022 | T |
| H91.1 | 23 | 1 | 377574 | T |
| I10.00 | 23 | 2 | 320128 | T |
| I10.01 | 23 | 2 | 320128 | T |
| I10.90 | 23 | 4 | 320128 | T |
| I25.9 | 23 | 1 | 315286 | T |
| I34.0 | 23 | 1 | 443962 | T |
| I44.6 | 23 | 1 | 313791 | T |
| I67.3 | 23 | 1 | 4027461 | T |
| I69.4 | 23 | 2 | 43530623 | T |
| I69.8 | 23 | 2 | 434056 | T |
| J00 | 23 | 1 | 260427 | T |
| K26.0 | 23 | 1 | 4027729 | T |
| K70.1 | 23 | 1 | 4340383 | T |
| K92.2 | 23 | 1 | 192671 | T |
| L72.1 | 23 | 1 | 4115282 | O |
| M51.2 | 23 | 1 | 4251304 | O |
| M70.2 | 23 | 2 | 134452 | T |
| N19 | 23 | 1 | 192359 | T |
| N39.0 | 23 | 2 | 81902 | T |
| Q61.8 | 23 | 1 | 36716270 | T |
| R04.0 | 23 | 3 | 4096682 | T+O |
| R06.0 | 23 | 1 | 312437 | T |
| R10.4 | 23 | 1 | 200219 | T |
| R11 | 23 | 1 | 27674 | T |
| R13.0 | 23 | 1 | 31317 | T |
| R15 | 23 | 3 | 197675 | T |
| R32 | 23 | 3 | 197672 | T |
| R33 | 23 | 1 | 192450 | T |
| R39.2 | 23 | 1 | 4261202 | T |
| R41.0 | 23 | 2 | 4268911 | T |
| R42 | 23 | 1 | 433316 | T |
| R47.0 | 23 | 3 | 4024716 | T |
| R57.1 | 23 | 1 | 4192647 | T |
| R73.9 | 23 | 1 | 4214376 | T |
| S20.2 | 23 | 1 | 81175 | O |
| S42.21 | 23 | 1 | 436250 | T |
| S42.23 | 23 | 1 | 4133610 | T |
| S50.0 | 23 | 2 | 78605 | O |
| S51.0 | 23 | 1 | 4053600 | O |
| S53.40 | 23 | 1 | 4138284 | O |
| S70.0 | 23 | 1 | 195401 | O |
| S72.01 | 23 | 2 | 436248 | T |
| S80.0 | 23 | 1 | 78619 | O |
| T81.4 | 23 | 2 | 36712821 | T |
| T98.3 | 23 | 1 | 434814 | T |

Elternverteilung der Kategorie A: 84 × `T`, 13 × `O`. **Diese 13 sind dieselben offenen Fälle ohne
Entlassdatum, die im VISIT-Scope-Bericht als Gruppe B (584 Zeilen) beschrieben sind — sie bleiben
auch nach jeder CONDITION-Freigabe CD-D8-blockiert.**

## 6. Kategorie B: Titelprobleme

### 6.1 Aktuelle CD-D6a-Holds (89 Zeilen, 56 Paare, bestätigte Versionen 24–40)

Top-Zeilen: E11.90|26 (8), S02.4|39 (4), E11.90|24/25/29 (je 3), H40.1|25 (3), J45.0|39 (3),
S02.4|37/40 (je 3), E10.90|25 (2), E11.90|27/30, E66.01|30, I21.4|24/34, I25.13|26, J96.00|38,
S02.4|38 (je 2); restliche 38 Paare mit n=1 (E10.9x, E11.91-Reihe, E66.00/01, E78.8, H40.1|35,
I21.4|33, I25.1x, I31.8, I70.24, I82.8, J44.12/83/89, J45.9, J96.0/00, J98.1, K56.6, K59.0,
L89.9x, M31.3, N17.8, N30.8, R19.8, R53|35/40). Vollständigkeit: 56 Paare, Summe 89.

### 6.2 Kategorie-B-Zeilen aus v23 (29 Zeilen, 21 Paare)

Würde Version 23 bestätigt, wechselten diese 29 CD-D5-Zeilen sofort zu CD-D6a (Gate bindet jede
bestätigte historische Version): A09|23, C91.11|23 (changed); D68.3|23 (removed); E10.90, E10.91(2),
E11.90(2), E11.91, E14.50, E14.90(2), I25.13, L89.24, L89.25, L89.97, M06.99, R53|23 (changed);
E66.0(4), E66.9, G40.6 (changed|removed gemischt), G93.3, I21.4|23, N17.8|23(2) (removed).

### 6.3 Warum das Titel-Gate hier nicht verhandelbar ist

Das Gate ist konfigurationspflichtig und **nie abschaltbar** (Config-Validator verwirft Gate-Entzug).
Die Simulation VTITLE (§7) beweist zusätzlich: selbst paarweise Signierungen mit geändertem Titel
halten das Gate — Freigabe-Pakete können es nicht aushebeln, es kann nur der **tatsächliche
Titelzustand** (neue Referenzversion / geänderte Vokabel) oder eine **neue, den Titel-Regel
betreffende signierte Regelentscheidung** (CD-D6a selbst, nicht ein Paar) die Lage ändern.
Das ist Design, kein Fehler.

## 7. Simulation hypothetischer Freigaben (Phase 4)

Alle Varianten: echtes Transform, echter CD-D13, echter Validator, realer Titel-Messstand
(141 zusätzlich gemessene (Code,23)-Titelzustände), frische Target-View; Parent-Promotion wie im
Schreibpfad. **KEINE Variante schreibt; alle Configs waren In-Memory-Kopien.**

| Variante | Inhalt | load_ready | pending | excluded | CD-D5 | CD-D6a | CD-D13-Audit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| S0sim (Referenz) | ausgelieferte Registry | 0 | 953 | 3.651 | 199 | 89 | 0 Verletzungen |
| V1020 | + ids 10, 20 bestätigt | 0 | 953 | 3.651 | 199 | 89 | 0 |
| V23 | + id 23 global bestätigt (§17.6-Paare gehen auf) | **84** | 869 | 3.651 | 73 | **118** | 0 |
| VALL | V1020 + V23 | 84 | 869 | 3.651 | 73 | 118 | 0 |
| VPAIRS | nur 66 Paar-Signaturen (Version 23 bleibt pending) | **84** | 869 | 3.651 | 102 | 89 | 0 |
| VTITLE | Paar-Signaturen für die 21 Titel-geändert-Paare | 0 | 953 | 3.651 | 170 | 118 | 0 |

Kernantworten (alles gemessen, nicht geschätzt):

* **CD-D5: 97 von 199 Zeilen bestehen ihr Concept-Gate** — 84 werden sofort `load_ready`
  (Elternbesuch vorhanden), 13 weitere passieren das Concept-Gate und bleiben ausschließlich an
  CD-D8 hängen (Eltern = offene Fälle ohne Entlassdatum). Die übrigen 102 bleiben CD-D5: 73 harte
  Code-Gaps (C/D) + 29 v23-Zeilen, deren Titel sie nach jeder Bestätigung ins CD-D6a verlagert.
* **CD-D6a: 0 von 89 Zeilen bestehen ihr Titel-Gate in irgendeiner Variante** — VTITLE beweist die
  Fail-closed-Wirkung even mit Paar-Signaturen; 89 bleiben, 29 weitere wandern aus CD-D5 hinein
  (Varianten V23/VALL/VALL-Pendants).
* **V1020 bewegt 0 Zeilen** (Kohorte enthält keine v10/v20-Zeilen).
* **VPAIRS erreicht exakt dieselbe Förderung wie eine globale v23-Bestätigung (84 + 13)** — die
  paarweise Entscheidung ist also gleichwertig im Ergebnis und enger im Scope; der Unterschied
  liegt allein im Umfang der Signatur.
* **Verteilungsverschiebung:** pending 953 → 869, load_ready 0 → 84, excluded 3.651 unverändert,
  already_in_target 1.067 unverändert, rejected 0.
* **Alle übrigen Qualitätsregeln bleiben unverändert:** CD-D13-Audit in jeder Variante 0
  Verletzungen (0 conflicting, 0 multi/no/mixed selection, 0 grandfathered-group-NotInTarget);
  CD-D3/CD-D4/CD-D7/CD-D9/CD-D10-Partition identisch; kein neues `already_in_target`.
* **Zusätzliche fehlende Parent-Referenzen nach allen Freigaben:** genau die 13 (v23, offene Fälle)
  + die 665 unveränderten CD-D8-Pendings; davon 81 an lid-13-Fällen (separates Dossier).

## 8. Erforderliche fachliche Entscheidungen (kein Auftrag dieser Runde, nur Inventar)

| # | Entscheidung | Umfang | Gemessener Nutzen (Kohorte) |
| --- | --- | --- | --- |
| E-1 | **Versionsbestätigung id 23 (ICD-10-GM 2006)** unter dem bindenden Titel-Gate, ODER signiertes 66-Paar-Paket nach §17.6-Vorbild (beides gemessen gleichwertig: +84 load_ready) | Registry-Zeile(n) + Pins + Guard-Test-Umschreibung | +84 ladefähige Zeilen |
| E-1b | (sequentiell) 13 weitere Zeilen derselben Freigabe würden mit der VISIT-Scope-Entscheidung zu offenen Fällen ladefähig | visit-scope, nicht CONDITION | +13 |
| E-2 | **Titel-Gate-Regelentscheidung** für 89 (+29) Titel-holds: Einzelbegutachtung geänderter Titel ist als Paar-Weg technisch gesperrt; nötig wäre eine neue signierte CD-D6a-Regelsemantik oder eine veränderte Referenzversion. Ohne sie: 0 Förderung (gemessen) | Dossier-Regeltext, neue Signatur | 0 ohne Regeländerung |
| E-3 | **Ambiguitätsentscheidung** (30 Codes, 67 Zeilen, Kandidaten in §6): Die Engine kann bei ≥ 2 Zielen nichts freigeben — Paarbestätigungen verlangen `mapped_unique`. Lösung nur über Vokabelseitige maps-to (Upstream) oder dauerhaft `pending_review` (Discipline: never pick) | Vokabel/Upstream, nicht ETL | 0 ohne Vokabeländerung |
| E-4 | **maps_to_missing** (C77.1/C78.0/C78.1/C78.7, 4 Zeilen): Upstream-Vokabelthema, ETL-seitig nicht lösbar | Vokabel/Upstream | 0 |
| E-5 | **CD-D12 Dagger-Strip-Aktivierung** (expliziter Schritt; gemessenes Argument: H36.0*|37, G82.0-|34 = 2 Zeilen) | eigener Activation-Schritt | bis +2 |
| E-6 | **Altlasten id 10/20 formal abschließen** (5 bzw. 6 Programmzeilen, 0 Kohortennutzen) | Dossier-Eintrag | 0 |
| — | lid 13 (Eltern von 5 B/C- und 81 CD-D8-Zeilen) ist separat behandelt: `docs/visit_lid13_mapping_review.md` | separates Dossier | — |

## 9. Was diese Runde nicht getan hat

Keine Freigabe, kein Approval, keine Signatur, keine Registry-/Mapping-/Pin-Änderung, keine
Implementierung, kein Write, kein Ladeversuch, kein Commit. Die Simulation war ein In-Memory-
What-if mit identischen Produktionsfunktionen; ihre Configs existierten nur im Prozess.

## 10. Evidenzverzeichnis

* Ausführende read-only-Skripte (Temp): `cond_improvement.py` (Pass A + S0 + Varianten,
  Übergänge/Audits), `cond_improvement_tables.py` (Paartabellen). Ergebnis-Digest
  `condition_improvement_50.json` (aggregate only; Code/Version-Paare als aggregierte
  Häufigkeitszeilen wie im Quality-Dossier).
* Wiederverwendete Produktionsfunktionen: `build_shared_services`, `_patient_pass`,
  `run_condition_dedup_and_validate`, `bucket_counts`, `pending_candidate_subset`,
  `parent_reference_states`, `audit_dedup_selection`, `_rebase_case_target_flags`,
  `transform_condition_occurrence`, `ApprovedConditionRules.from_config`,
  `ConditionCodeResolver.from_config`, `extract_condition_code_title_states`,
  `ConditionConceptAnalyzer`, `ConceptMapper`.
* Grundlage-Zahlen: `docs/condition_mapping_quality_50_patients.md`,
  `docs/docker_real_data_integration_test.md`, Approval-Dossier §§15–24,
  `mappings/condition_occurrence_mapping.json` (unverändert gelesen), Registry-Struktur
  `version_compatibility`/`historical_code_confirmations`.
* Ziel-DB der Messungen: isolierte Docker-Kopie (127.0.0.1:55433), Datalake nur für
  Katalog-/Populationswerte (read_only_connection).
