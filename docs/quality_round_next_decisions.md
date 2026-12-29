# Kontrollierte Qualitätsverbesserungsrunde: priorisierte Berichte und nächste Entscheidungen

Stand 29.12.2026 (vierundfünfzigster Schritt). Ausschließlich read-only: keine
Datenbank-Schreiboperation, keine neue Mapping-Freigabe, kein Signaturfeld gesetzt, kein
Commit/Push. Messungen gegen Datalake (Quelle + Ziel) und die ausgelieferten Mapping-Dateien;
Sonden-Artefakte in `%TEMP%\\opencode\\` (`q2_probe.py`, `q2_catc.py`,
`quality_round2.json`, `category_c.json`).

## 1. VISIT_DETAIL 10518 — Ursache geklärt (Vorher/Nachher, Quelle↔Ziel↔Regel)

**Zeitlinie (alle Zeitpunkte dokumentiert gemessen):**

| Datum | Gemessener Bestand `dev_omop.visit_detail` | Quelle |
| --- | --- | --- |
| 18.12.2026 | **0 Zeilen** | Fortschrittsbericht, Zielzähler nach Kettenläufen |
| 21.12.2026 | **1 Zeile (10518)** — Konzepte 9201/32817, `care_site_id` 17062, Elternbesuch 6350 | CARE_SITE-Schritt, als „Dokumentationswiderspruch“ markiert |
| 28.12.2026 | Erster committing Fünf-Tabellen-Import Patient 478695: **+12 Detailzeilen** (erwartete Insert-Zahl 18 gesamt, nachgemessen) | etl_progress zweiundvierzigster/dreiundvierzigster Schritt |
| 29.12.2026 (heute gemessen) | **genau 13 Zeilen** — 10518 + die 12 Importzeilen; alle Person 478695, Eltern 6350/40765/46518, alle 9201/32817, alle mit `care_site_id`, alle `visit_detail_source_value` 157114 | Sonde `q2_probe.py` |

**Quellvergleich (13/13):** Alle 13 `fall_aufenthalt`-Zeilen (ids = `visit_detail_id`,
`fallaufenthaltid` 10518, 17359, 17410, 18576, 19936, 19949, 95257, 95340, 95434, 95471,
95531, 111992, 112129) gehören zu drei abgeschlossenen Fällen (`falltyp = 2`,
`fallstatus`-lid 11) des Patienten 478695 und tragen ausnahmslos `movementtype = 157114`
UND `staytypeid = 11` — exakt der freigegebene Umfang der Entscheidung A. Die gespeicherten
Datums-/Zeitwerte stimmen mit `beginn`/`ende` sekundengenau überein; 10518 = erster
Aufenthalt von Fall 6350 (07.01.2006 07:00–14:50, `care_site_id` 17062 = erste gültige
Station des Falls, CS-D9/CS-D2-konform).

**Regelvergleich:** Die Zeile 10518 unterscheidet sich in KEINEM Feld von dem, was die
heutige Pipeline für diesen Aufenthalt erzeugt (Concept-Paar aus der Registry, null-Muster
identisch zu den 12 Importzeilen). Der Post-Load-Validator bestätigte das unabhängig davon
schon am 28.12.: VISIT_DETAIL **13/13 im Ziel, missing=0, extra=0, deviating=0** —
10518 ist als regelkonforme Bestandszeile bewertet, die beiden dokumentierten Findings
betrafen nur die PERSON-Bestandszeile und den Bestandbesuch 6350.

**Klassifizierung:** **Regelkonforme Bestandszeile, die dem Schreibpfad dieses Repos
vorausgeht; Schreibakteur aus dem Repo nicht ableitbar.** Harte Zeitgrenzen (alle gemessen):
18.12.2026 Bestand 0, 21.12.2026 Bestand 1 (10518) — die Zeile erschien also am 21.12.2026,
und zwar bereits MIT `care_site_id` 17062 (CS-D9-Auflösung) und dem Concept-Paar 9201/32817
(Entscheidung A, ebenfalls 21.12.). Der Fünf-Tabellen-Schreibpfad (`run_single_patient_omop_load.py`)
wurde erst am 28.12. gebaut; er ist seither **einmal** gegen `dev_omop` gelaufen — der erste
autorisierte Ein-Patient-Import (committed 18 Zeilen: person 0, visit_occurrence 2,
**visit_detail 12**, condition_occurrence 4; in `docs/README_technical.md` festgehalten).
Dieser Import hat 10518 als `already_in_target` erkannt (Elternbesuch 6350 war Bestand) und
die übrigen 12 Aufenthalte geschrieben — **kein** Update an 10518 (12 ≠ 13 Schreibvorgänge).
10518 ist damit, genau wie die PERSON-Massenbefüllungszeile und der Bestandbesuch 6350 aus
`docs/provenance_single_patient_findings.md`, eine Bestandszeile, die von keinem Loader
dieses Repos stammt. Aus dem Repo ist der Akteur nicht ableitbar (OMOP-Zieltabelle ohne
Audit-Spalten; kein dokumentierter `--execute`-Lauf des Detail-Loaders vor dem 28.12.), und
die 21.12.-Schließung hielt ausdrücklich fest: „It was not created in this session".
**Datenänderung ist nicht nötig und nicht erlaubt** — die Zeile ist fachlich und formal
korrekt (Validator 13/13, deviating=0); offene Aktion ist nur die Betreiberfrage (D7). Die
AGENTS-Formulierungen („one row … unexplained", „loader never run against `dev_omop`") wurden
auf diesen gemessenen Stand gesetzt (10518 = Vorbestand; Detail-Loader einmal gelaufen am
28.12.).

## 2. Status des 63-Paare-Pakets (ICD-10-GM v23) und fehlende Unterschriften

Gemessen aus `mappings/condition_occurrence_mapping.json` (heute, unverändert):

| Prüfpunkt | Gemessener Stand |
| --- | --- |
| `historical_code_confirmations` | **nur CD-23-A1…A4, alle approved** (Egor Porotikov, 22.12.2026) — die 63 Paket-Paare sind **noch nicht einmal als Entwurf eingetragen** |
| Paket-Signaturen vorhanden | **0 von 63** — `reviewed_by`/`reviewed_at`/`decided_by`/`decided_at` nirgends gesetzt |
| `confirmed_catalog_version_ids` | [21, 22, 24–43] — **23 bleibt pending**, genau wie von der Inhaberweisung verlangt |
| Titel-Gate | `mandatory: true`, Referenz 43, Modus unverändert; **Pflicht Aufgabe/Punkt 11 erfüllt: keine Änderung** (Test-Suite bestätigt die Pflicht-Guards, §6 unten) |
| I10-Trias | **weiterhin zurückgestellt** — die drei Codes stehen in kein Registry-Feld, das Dossier-Entscheidungsfeld bleibt ☐; eine Kollaps-Akzeptanz-Erklärung existiert nicht (und wurde bewusst nicht vorformuliert) |

**Fehlende Reviewer-Entscheidungen/Signaturen (vollständige Liste):**

1. **63 × Paar-Zeichnung** CD-23-A5…A67 (Eintrag + `approval_status: approved` + Prüfer +
   ISO-Datum + Entscheider + Entscheidungsdatum) — ausschließlich durch den
   Genehmigungsinhaber, je Paar persönlich (§17.6-Muster).
2. **I10-Trias:** ausdrücklich gezeichnete Kollaps-Akzeptanz (I10.00/I10.01/I10.90 → 320128)
   oder endgültige Ausstiegentscheidung — beides fehlt.
3. **lid 13:** keine Registry-Entscheidung, keine Signatur (Dossier unsigned, §3).
4. **Kategorie C:** 30 × Zielwahl-Entscheidung (Review-Tabelle §4), noch nicht einmal
   angestoßen.
5. **CD-D12 Dagger-Aktivierung:** `dagger_strip_activation.status = off_by_default` —
   Aktivierungsentscheidung fehlt.
6. **ids 10/20:** formeller Schließungsbeschluss fehlt.
7. Lang offen (nicht neu): Quellenbestätigungen `natperson.sex`→13060 und
   `staytypeid`→85656.

## 3. lid=13 — Entscheidungslage in drei Sätzen

Das Dossier `docs/visit_lid13_mapping_review.md` (29.12.2026, unsigned) misst 62.693
abgeschlossene lid-13-Fälle (99,8 % lid-13-only, Median-Fallspanne 0,27 Tage, Tageskliniken)
ohne jedes passende Standard-Visit-Konzept im installierten Visit-Vocabulary; die Präzedenz
11 > 1 > 13 ließe alle 1.613.281 klassifizierten Fälle unberührt und machte in der Kohorte
81 Conditions + 5 Kategorie-C/B-Zeilen elternseitig frei. Optionen A (→ 9201, überzeichnet
Inpatient), B (→ 9202, dominiert Outpatient zu 99,7 %) und C (bewusst pending) sind
dargestellt; das Dossier empfiehlt nichts und entscheidet nichts — **es fehlt einzig die
namentliche Registry-Entscheidung** (bei C: ein Protokollsatz, dass lid 13 dauerhaft
unklassifiziert bleibt).

## 4. Kategorie-C-Review — vorbereitet (30 Codes, 54 Code-Version-Paare, 67 Zeilen)

Mechanische Fakten (heute nachgemessen, installiertes `ICD10GM 2026`): jeder Quell-Concept
hat **2–3 gültige Standard-Condition-Ziele** (110 Kandidatenkanten); die Engine kann bei
≥ 2 Zielen **nie** freigeben — nötig ist die Reviewer-Zielwahl je Code, danach übernimmt
der bestehende Pair-Bestätigungs-Mechanismus ohne neuen Code. 25 der 67 Zeilen
haben offene Eltern (Wirksamkeit wie beim v23-Paket: Freigabe wirkt sofort nur für die
42 Zeilen mit Eltern im Ziel). **Achtung:** 7 Paare (E10.11, E10.30, E11.20, E11.50,
E11.61, J69.0, L03.10 je v23) sind v23-Codezeilen — sie gehören **nicht** zum 63er-Paket
(Ambiguität sperrt die Pair-Bestätigung) und bleiben auch nach einer etwaigen
v23-Versionsbestätigung vom Titel-Gate + Ambiguität gehalten. Empfehlung: eine
Entscheidung je Code (alle seine Versionspaare übernehmen diesel Zielwahl), Felder offen:

| Code | Versionen×Zeilen | Zeilen | Eltern offen | Kandidaten-Ziele (gemessen, alle gültig, Standard, Condition) | Entscheidung |
| --- | --- | --- | --- | --- | --- |
| E10.11 | v23×1 | 1 | — | **201254** Type 1 diabetes mellitus · **439770** Ketoacidosis due to type 1 diabetes mellitus | ☐ offen |
| E10.30 | v23×1 | 1 | — | **201254** Type 1 diabetes mellitus · **42538169** Disorder of eye due to type 1 diabetes mellitus | ☐ offen |
| E10.40 | v34×1 | 1 | — | **201254** Type 1 diabetes mellitus · **42535539** Disorder of nerve due to type 1 diabetes mellitus | ☐ offen |
| E10.41 | v37×1 | 1 | — | **201254** Type 1 diabetes mellitus · **4225055** Mononeuropathy due to type 1 diabetes mellitus | ☐ offen |
| E10.60 | v33×1 | 1 | — | **201254** Type 1 diabetes mellitus · **442793** Complication due to diabetes mellitus | ☐ offen |
| E10.61 | v33×1 | 1 | — | **201254** Type 1 diabetes mellitus · **442793** Complication due to diabetes mellitus | ☐ offen |
| E11.20 | v23×1 | 1 | — | **201826** Type 2 diabetes mellitus · **443731** Renal disorder due to type 2 diabetes mellitus | ☐ offen |
| E11.30 | v35×1, v36×2, v37×1, v38×2, v40×2 | 8 | 8 | **201826** Type 2 diabetes mellitus · **443733** Disorder of eye due to type 2 diabetes mellitus | ☐ offen |
| E11.40 | v35×1, v40×1, v41×2 | 4 | — | **201826** Type 2 diabetes mellitus · **376065** Disorder of nervous system due to type 2 diabetes mellitus | ☐ offen |
| E11.50 | v23×1 | 1 | — | **201826** Type 2 diabetes mellitus · **443729** Peripheral circulatory disorder due to type 2 diabetes mellitus | ☐ offen |
| E11.60 | v35×1 | 1 | — | **201826** Type 2 diabetes mellitus · **442793** Complication due to diabetes mellitus | ☐ offen |
| E11.61 | v23×1 | 1 | — | **201826** Type 2 diabetes mellitus · **442793** Complication due to diabetes mellitus | ☐ offen |
| E11.73 | v27×3, v35×1 | 4 | — | **201826** Type 2 diabetes mellitus · **443732** Disorder due to type 2 diabetes mellitus | ☐ offen |
| E11.75 | v33×2 | 2 | — | **201826** Type 2 diabetes mellitus · **4087682** Diabetic foot | ☐ offen |
| F13.2 | v30×1, v35×1, v40×1 | 3 | — | **4193868** Sedative, hypnotic AND/OR anxiolytic-related disorder · **37165431** Substance dependence | ☐ offen |
| G83.6 | v37×1, v43×1 | 2 | — | **4091559** Facial palsy · **4092725** Facial weakness, upper motor neurone · **4101800** Upper motor neurone lesion | ☐ offen |
| I08.2 | v35×1 | 1 | — | **435829** Rheumatic disease of heart valve · **4111565** Disorders of both aortic and tricuspid valves | ☐ offen |
| J69.0 | v23×1, v38×2, v43×2 | 5 | — | **4110180** Pneumonitis caused by inhalation of vomitus · **4112839** Pneumonitis caused by inhalation of regurgitated food | ☐ offen |
| J84.1 | v26×1 | 1 | — | **4119786** Interstitial lung disease · **4197819** Fibrosis of lung | ☐ offen |
| L03.10 | v23×1, v31×1 | 2 | 1 | **435613** Cellulitis · **4181064** Inflammatory disorder of extremity | ☐ offen |
| M25.56 | v30×1, v31×1, v35×1 | 3 | 2 | **72986** Disorder of lower leg · **77074** Pain of joint | ☐ offen |
| M51.1 | v33×1, v38×1, v39×1, v40×1, v41×1, v42×2, v43×3 | 10 | 10 | **75344** Intervertebral disc disorder · **4216397** Nerve root disorder | ☐ offen |
| O33.5 | v24×1 | 1 | — | **444094** Finding related to pregnancy · **37165996** Fetal disproportion due to large fetus | ☐ offen |
| S13.4 | v24×1 | 1 | — | **4094343** Dislocations/sprains/strains · **4096315** Injury of cervical spine | ☐ offen |
| S63.58 | v24×1 | 1 | 1 | **444129** Injury of wrist · **4094343** Dislocations/sprains/strains | ☐ offen |
| S63.60 | v26×1 | 1 | 1 | **81454** Injury of finger · **4094343** Dislocations/sprains/strains | ☐ offen |
| S63.61 | v26×1 | 1 | 1 | **81454** Injury of finger · **4094343** Dislocations/sprains/strains | ☐ offen |
| S66.1 | v28×1 | 1 | — | **81454** Injury of finger · **4194894** Muscle and tendon injury | ☐ offen |
| S83.6 | v28×1 | 1 | 1 | **444132** Injury of knee · **4094343** Dislocations/sprains/strains | ☐ offen |
| T81.0 | v27×1, v30×2, v33×1, v36×1 | 5 | — | **437312** Bleeding · **442019** Complication of procedure | ☐ offen |

## 5. Kategorie-D — dokumentiert (6 Zeilen, drei Abschichten)

| Code | Version | Zeilen | Zustand | Version | Eltern im Ziel |
| --- | --- | --- | --- | --- | --- |
| C77.1 | 30 | 1 | maps_to_relationship_missing | bestätigt | 1/1 |
| C78.0 | 23 | 1 | maps_to_relationship_missing | pending (23) | 1/1 |
| C78.1 | 30 | 1 | maps_to_relationship_missing | bestätigt | 1/1 |
| C78.7 | 27 | 1 | maps_to_relationship_missing | bestätigt | 1/1 |
| G82.0- | 34 | 1 | code_absent_from_vocabulary | bestätigt | 0/1 |
| H36.0* | 37 | 1 | code_absent_from_vocabulary | bestätigt | 0/1 |

Dokumentierte Einordnung (keine Reparatur möglich aus diesem Repo): **C77.1/C78.0/C78.1/
C78.7** — Quell-Concepts existieren, aber die `Maps to`-Beziehung fehlt im installierten
Vocabulary (OHDSI/Athena-Seite; mit jeder Vocabulary-Aktualisierung neu zu messen, deshalb
hier keine Wartung, nur Beobachtung; C78.0|23 liegt zusätzlich auf dem pendingen 23).
**G82.0- und H36.0*** — Dagger/Stern-Literale sind keine selbständigen Codes; Auflösung
wäre die CD-D12-Strip-Aktivierung (separate Entscheidung, aktuell `off_by_default`), und
beide Zeilen haben ohnehin offene Eltern. **Alle sechs bleiben `pending_review` — korrekt
so; kein Konzept wird erfunden.**

## 6. Titel-Gate: ausdrücklich unverändert

Registry-Blatt heute gelesen: `mandatory: true`, Referenz Katalog 43, Regeltext
unverändert, `pending_reason = code_changed_or_removed_vs_reference_cd_d6a`. Die
Pflicht-Guards (Loader + Regelwerk, Fail-closed, Referenzversion ungegatet) sind Teil der
Suite und grün (§7). Diese Runde hat das Gate nicht angefasst und nicht getestet
umgangen; die Kategorie-B-Empfehlung aus der Vor-Runde gilt weiter: **nicht lockern.**

## 7. Regression und Zielzustand

`python -m pytest tests` → **820 passed / 15 skipped** (identisch zur Baseline; Suite und
ausgelieferte Dateien unverändert). Zielzähler (read-only gemessen): person 1.641.267,
visit_occurrence 3, visit_detail 13, condition_occurrence 5 — unverändert gegen 28.12.

## 8. Priorisierte nächste Entscheidungen (mit gemessenem Nutzen)

| # | Entscheidung | Wer | Gemessener Effekt |
| --- | --- | --- | --- |
| D1 | **63 Paar-Signaturen CD-23-A5…A67** (Option B, Inhaber selbst) | Inhaber | +76 `load_ready` sofort, 13 Eltern-pending; Scope eng, Titel-Gate weiter wirksam |
| D2 | **lid-13-Entscheidung** (A/B/C, Dossier liegt vor) | Inhaber | A/B: +81 Conditions (Elternpromotion) in der Kohorte; C: Protokollsatz, Bestand unverändert |
| D3 | **584 offene Fälle**: formelle Feststellung, dass Fälle ohne `entldat` außerhalb des Ladescopes bleiben (oder Quellen-Seite: Abschlussdatum-Beschaffung) | Inhaber + Datenverantwortlicher | klärt 584 CD-D8-Pendings + 25 C-Zeilen + 13 v23-Zeilen als dauerhaft scope-seitig blockiert |
| D4 | **Kategorie-C-Zielwahl je Code** (30 Entscheidungen, Tabelle §4) | Reviewer | bis +42 Kohortenzeilen sofort förderbar (Rest D3-parent-offen) |
| D5 | **ids 10/20 formell schließen** (Vor-GM, dauerhaft pending) | Inhaber | 0 Zeilen, beseitigt Rest-Ungewissheit in `version_compatibility` |
| D6 | **CD-D12-Aktivierung gezielt erwägen** (Dagger-Strip) | Inhaber | Kohorte: 0 förderbar (beide Dagger-Zeilen parent-offen); Aktivierung wäre populationsweit zu bewerten — eigene Messrunde nötig, aktuell bleibt OFF |
| D7 | **Betreiberfragen:** (a) wer schrieb 10518 am 21.12.; (b) Provenanz der 1,64-Mio.-PERSON-Massenbefüllung | Datenverantwortlicher | schließt die beiden letzten „nicht aus dem Repo ableitbar“-Punkte |
| D8 | **Commits** der dokumentierten Artefakte (Liste §10) | Inhaber-Anweisung | sichert 2 Dossiers + Runner + Tests + diese Runde |

## 9. Was diese Runde nicht tat

Kein INSERT/UPDATE/DELETE, kein Loader-Import, kein `--execute`; keine Änderung an
`mappings/*.json`, an Dossiers über die reine Standes-Korrektur der 10518-/Import-Formulierungen
hinaus, an Pins oder Gates; keine Signatur, kein Reviewer-Feld, kein Datum; kein
Commit/Push; keine Patientenkennzeichen über das bereits dokumentierte Maß (Patient 478695
ist in den referenzierten Dossiers bereits genannt) hinaus.

## 10. Artefakte dieser Runde

Temp-Artefakte: `quality_round2.json` (Zielzähler, 13 Detailzeilen + Quellketten,
Registry-Status), `category_c.json` (54 Paare, 110 Kandidatenkanten, Elternstatus), Sonden
`q2_probe.py` / `q2_catc.py` (alle `%TEMP%\\opencode\\`).

**Git-Status nach dieser Runde (`git status --short`, 10 Einträge — nichts committet):**

| Status | Pfad |
| --- | --- |
| M | `AGENTS.md` (10518 geklärt; Schreibpfad einmal gelaufen; v23-Inhaberentscheidung) |
| M | `docs/etl_progress.md` (vierundfünfzigster Schritt + Verifikationsstand-Korrektur) |
| ?? | `docs/quality_round_next_decisions.md` (dieses Dossier, neu) |
| ?? | `docs/icd10gm_version23_approval_review.md` (v23-Freigabedossier + §11-Addendum) |
| ?? | `docs/condition_mapping_improvement_review.md` (Verbesserungsrunde) |
| ?? | `docs/visit_lid13_mapping_review.md` (lid-13-Dossier) |
| ?? | `docs/visit_scope_quality_50_patients.md` (VISIT-Scope-Analyse) |
| ?? | `docs/docker_real_data_integration_test.md` (Docker-Integrationstest) |
| ?? | `run_visit_scope_quality_analysis.py` (Runner) |
| ?? | `tests/test_visit_scope_quality_analysis.py` (Tests) |

Vor dieser Runde zeigte `git status` bereits **9** Einträge (die zwei `M` ohne diese-Runde-
Änderungen plus sieben `??`); diese Runde ergänzt ein neues Dossier (`quality_round_next_decisions.md`)
und inhaltliche Änderungen an den beiden `M`. Die von der Aufgabe erwarteten „acht" waren die
sieben neuen `??`-Artefakte der Vor-Runden plus dieses neue Dossier. **Kein Commit, kein Push
ausgeführt** (D8).
