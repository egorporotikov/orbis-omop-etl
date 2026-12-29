# ICD-10-GM-Version 23 (2006) — fachliches Prüfdossier über 66 Code-Version-Paare

**Status: EVIDENZ UND VORBEREITETE ENTSCHEIDUNGSFELDER — KEINE FREIGABE.** Dieses Dossier
entscheidet nichts, signiert nichts und ändert nichts. Reviewer, Datum und Freigabereferenz
sind in §8 als offene Felder vorbereitet; eine Freigabe erfolgt ausschließlich durch
namentliche paarweise Bestätigung des Genehmigungsinhabers (Regel §8 des Approval-Records).
Gemessen am 29.12.2026, ausschließlich read-only.

**Status-Update 29.12.2026 (Inhaberweisung, hier nur protokolliert — keine Signatur, keine
Registry-Änderung): Option B gewählt; die Zeichnung erfolgt persönlich durch den
Genehmigungsinhaber direkt in der Mapping-Datei; die I10-Trias wird zurückgestellt.**
Einzelheiten und der dadurch geänderte Umfang in §11.

## 1. Zweck und Umfang

Nach der 50-Patienten-Validierung (1.067 Conditions geladen, 953 pending) und der
Verbesserungsrunde (`docs/condition_mapping_quality_50_patients.md`,
`docs/condition_mapping_improvement_review.md`) liegt der größte zusammenhängende lösbare
Block der Pending-Menge in **Kategorie A: 97 Diagnosezeilen über 66 Code-Version-Paare, alle
mit `diagtypid` 23 (ICD 10 Version 2006)**. Dieses Dossier prüft **jedes dieser 66 Paare
einzeln** und liefert je Paar: historischen Titel gegen Referenzkatalog, eindeutiges
Standard-Condition-Concept mit `Maps to`-Beziehung, Populations-Exposure und fachliche
Risiken. Die 66 Paare sind **disjunkt** zu den vier bereits signierten §17.6-Paaren
(C54.1, C54.8, I80.1, I89.8 — diese tragen 0 Pending-Zeilen in der Kohorte und sind nicht
Gegenstand dieses Pakets).

## 2. Ausgangslage und unveränderte Voraussetzungen

| Gegebenheit | Stand | Veränderung durch dieses Dossier |
| --- | --- | --- |
| Ziel-Concepts | 1.067 CONDITION_OCCURRENCE geladen (Docker-Integrationstest, `docs/docker_real_data_integration_test.md`) | keine |
| Pending | 953 (665 Eltern offen · 199 CD-D5 · 89 CD-D6a) | keine |
| Kategorie-A-Paket | 97 Zeilen / 66 Paare / hypothetisch +84 load_ready, 13 Eltern-blockiert | nur vermessen |
| Version 23 in `version_compatibility` | **pending** (bestätigt sind 21, 22, 24–43) | **unverändert** |
| Titel-Gate | Pflicht, Referenz Katalog 43, fail-closed, bei jedem approved Lauf neu gemessen | **unverändert** |
| §17.6-Einträge CD-23-A1…A4 | approved (Egor Porotikov, 22.12.2026), scope-bound auf genau vier Paare | **unverändert** |
| Vocabulary-Pins | installiertes `ICD10GM 2026` (Zielauflösung), CD-Regeln 22.12.2026 signiert | **unverändert** |
| Mapping-Datei / Registry | — | **keine Schreiboperation, kein Commit** |

Katalog-Wurzeln (gemessen `orbis.diagnosetyp`): id 23 = **„ICD 10 Version 2006“** (Kurz
`D1006`, Code301 2006, statistischer Stichtag 01.01.2006); Referenz id 43 = **„ICD-10-GM
Version 2026 (BfArM)“** (`D1026`, Stichtag 01.01.2026). Die Einordnung als ICD-10-GM 2006
inkl. amtlichem BfArM-Originallabel für §17-Paare ist in
`docs/condition_concept_approval_record.md` §17.1–§17.3/§17.8 dokumentiert.

## 3. Methode und Evidenzgrundlage

* Kohorte: 50-Patienten-Deterministikkohorte; Paar-Zuordnung und 97/84/13-Zahlen aus der
  Verbesserungsrunde (produktionsidentische Pipes, `run_condition_mapping_quality_analysis.py`).
* Alle Neumessungen dieses Dossiers gegen den realen Datalake, ausschließlich
  `read_only_connection`, Aggregatausgabe; Skripte und Digest in
  `%TEMP%\\opencode\\` (`v23_evidence.py`, `v23_flags.py`, `v23_attrs.py`,
  `v23_pair_evidence.json`).
* Titelzustand je Paar **mit der Produktionsfunktion** `extract_condition_code_title_states`
  (Referenz 43) frisch gemessen; Zusatzauswertung der Rohtitel (`diagnosen.diagbez`) auf
  Mehrdeutigkeit je Code/Version.
* Vokabelseite: `dev_omop.concept` / `concept_relationship` (Quell-Concept, **alle**
  `Maps to`-Kanten, Ziel-Flags), Fan-in je Ziel über alle gültigen ICD10GM-Condition-Codes;
  Populations-Exposure je Paar nach Definition des Versionsvergleichs
  (`fall_diagnosen ⋈ diagnosen`, wie §15).
* Schlüsselattribute (`diagkurz`, `codesgbv`, `artamtl`, `artsgbv`) je Code 23↔43 verglichen.

## 4. Gesamtergebnis über das Paket (66 Paare, gemessen)

| Prüfung | Ergebnis |
| --- | --- |
| Titelzustand 23↔43 (Produktionsfunktion, frisch) | **66/66 `unchanged`** |
| Rohtitel je Code/Version eindeutig (keine Titel-Dubletten) | 66/66, ja |
| Schlüsselattribute 23↔43 (`diagkurz`/`codesgbv`/`artamtl`/`artsgbv`) | **0 Drifts**, alle **P** (Primärschlüssel — **keine Dolch-/Stern-Codes** im Paket) |
| Quell-Concepts | 66 gültige ICD10GM-Condition-Codes, 0 deprecated, 0 fremde Domain |
| `Maps to`-Kanten je Quell-Concept | **genau 1**, gültig, Ziel je Domain Condition, `standard_concept = 'S'`, gültig (analog §17.7) |
| Dolch-/Stern-Literale (`*`/`-` im Code) | 0 |
| Populations-Exposure des Pakets (Vollbild) | **80.165 Programmzeilen** in Version 23 (≈ 15.4 % der 519.954 v23-Zeilen; Fälle summiert 78.726, fallweise Überlappung möglich) |
| Kohorteneffekt bei Freigabe (Simulation, echte Functions) | **+84 load_ready sofort**, 13 weiteren fehlt nur der Elternbesuch; Titel-Holds 0; CD-D13-Audit 0 Verletzungen; excluded unverändert 3.651 |
| Überschneidung §17.6 / Versionsbestätigung | keine Code-Überschneidung; bei globaler v23-Bestätigung wären Paar-Einträge wegen Kollisionsprüfung zu entfernen (§17.6-Mechanik) |

**Einordnung der Risiken:** Die Messungen schließen Titel-Drift, Schlüsselart-Drift,
Mehrdeutigkeit und Ungültigkeit im Paket aus. Was sie **nicht** prüfen: die amtliche
fachliche Richtigkeit der Zuordnung je Paar (Reviewer-Aufgabe, §8/§9) und — für die volle
2006er-Originallage — der BfArM-Definitionsabgleich wurde nur für die vier §17.6-Paare
geführt (§17.8), nicht für diese 66.

## 5. Prüftabelle — alle 66 Paare (Zeile = ein Code-Version-Paar, Version durchgehend 23)

Fan-in = Anzahl gültiger ICD10GM-Condition-Codes, die auf das Ziel mappen (1 = zielunik).
Pop. = Populations-Exposure in Version 23 (Zeilen / Fälle). Kohorte n / Eltern ok =
Kohortenzeilen dieses Paares bzw. davon mit Elternbesuch bereits im Ziel.
Entscheidungsfeld: ☐ offen — auszufüllen ausschließlich durch den Genehmigungsinhaber (§8).

| Code | Titel (Katalog 23 = 43, gemessen) | Standard-Ziel (Concept) | Quell-Concept | Fan-in | Pop. Zeilen | Pop. Fälle | Kohorte n | Eltern ok | Fachliche Risiken (gemessen) | Entscheidung |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C34.3 | Bösartige Neubildung: Unterlappen (-Bronchus) | 4157454 — Primary malignant neoplasm of lower lobe, bronchus or lung | 37092523 | 1 | 228 | 213 | 1 | 1 | — | ☐ offen |
| C50.8 | Bösartige Neubildung: Brustdrüse, mehrere Teilbereiche überlappend | 4092513 — Malignant neoplasm of overlapping sites of breast | 37093039 | 1 | 1.021 | 934 | 1 | 1 | — | ☐ offen |
| C50.9 | Bösartige Neubildung: Brustdrüse, nicht näher bezeichnet | 4162253 — Primary malignant neoplasm of breast | 37093040 | 2 | 1.455 | 1.403 | 2 | 0 | 2 Kohortenzeile(n) Eltern offen (2×outside_completed_scope) | ☐ offen |
| C64 | Bösartige Neubildung der Niere, ausgenommen Nierenbecken | 198985 — Primary malignant neoplasm of kidney | 37081373 | 1 | 339 | 317 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| D38.1 | Neubildung unsicheren oder unbekannten Verhaltens: Trachea, Bronchus und Lunge | 4317685 — Neoplasm of uncertain behavior of respiratory tract | 37081592 | 4 | 333 | 309 | 1 | 1 | Ziel-Sammelfunktion: 4 ICD10GM-Codes mappen hierher | ☐ offen |
| D62 | Akute Blutungsanämie | 434894 — Acute posthemorrhagic anemia | 37081745 | 1 | 2.853 | 2.848 | 3 | 3 | hohe Populations-Exposure (2.853 Zeilen) | ☐ offen |
| E04.9 | Nichttoxische Struma, nicht näher bezeichnet | 141825 — Simple goiter | 37081975 | 3 | 532 | 527 | 1 | 1 | — | ☐ offen |
| E05.9 | Hyperthyreose, nicht näher bezeichnet | 138387 — Thyrotoxicosis | 37081984 | 2 | 310 | 309 | 1 | 1 | — | ☐ offen |
| E78.5 | Hyperlipidämie, nicht näher bezeichnet | 432867 — Hyperlipidemia | 37082461 | 2 | 2.239 | 2.239 | 3 | 3 | hohe Populations-Exposure (2.239 Zeilen) | ☐ offen |
| E86 | Volumenmangel | 37311320 — Extracellular fluid volume depletion | 37082514 | 1 | 2.220 | 2.215 | 3 | 3 | hohe Populations-Exposure (2.220 Zeilen) | ☐ offen |
| E87.1 | Hypoosmolalität und Hyponatriämie | 435515 — Hypo-osmolality and or hyponatremia | 37082517 | 1 | 952 | 950 | 1 | 1 | — | ☐ offen |
| E87.2 | Azidose | 435517 — Acidosis | 37082518 | 1 | 232 | 232 | 1 | 1 | — | ☐ offen |
| E87.5 | Hyperkaliämie | 434610 — Hyperkalemia | 37082521 | 1 | 574 | 573 | 1 | 1 | — | ☐ offen |
| E87.6 | Hypokaliämie | 437833 — Hypokalemia | 37082254 | 1 | 4.414 | 4.407 | 2 | 2 | hohe Populations-Exposure (4.414 Zeilen) | ☐ offen |
| F03 | Nicht näher bezeichnete Demenz | 4182210 — Dementia | 37082565 | 8 | 1.364 | 1.361 | 1 | 1 | Ziel-Sammelfunktion: 8 ICD10GM-Codes mappen hierher | ☐ offen |
| F10.2 | Psychische und Verhaltensstörungen durch Alkohol: Abhängigkeitssyndrom | 435243 — Alcohol dependence | 37082637 | 1 | 2.339 | 2.336 | 2 | 2 | hohe Populations-Exposure (2.339 Zeilen) | ☐ offen |
| F32.9 | Depressive Episode, nicht näher bezeichnet | 3656234 — Depressive episode | 37082806 | 2 | 930 | 930 | 1 | 1 | — | ☐ offen |
| F34.1 | Dysthymia | 433440 — Dysthymia | 37082817 | 1 | 52 | 52 | 1 | 1 | — | ☐ offen |
| G40.9 | Epilepsie, nicht näher bezeichnet | 380378 — Epilepsy | 37083388 | 3 | 917 | 916 | 1 | 1 | — | ☐ offen |
| G81.1 | Spastische Hemiparese und Hemiplegie | 375528 — Spastic hemiplegia | 37083624 | 1 | 569 | 530 | 1 | 1 | — | ☐ offen |
| G81.9 | Hemiparese und Hemiplegie, nicht näher bezeichnet | 374022 — Hemiplegia | 37083625 | 2 | 844 | 807 | 2 | 2 | — | ☐ offen |
| H91.1 | Presbyakusis | 377574 — Presbycusis | 37084354 | 1 | 1.225 | 1.211 | 1 | 1 | — | ☐ offen |
| I10.00 | Benigne essentielle Hypertonie: Ohne Angabe einer hypertensiven Krise | 320128 — Essential hypertension | 37084421 | 8 | 8.785 | 8.769 | 2 | 2 | Ziel identisch zu I10.01, I10.90 (Kollaps); Ziel-Sammelfunktion: 8 ICD10GM-Codes mappen hierher; hohe Populations-Exposure (8.785 Zeilen) | ☐ offen |
| I10.01 | Benigne essentielle Hypertonie: Mit Angabe einer hypertensiven Krise | 320128 — Essential hypertension | 37084422 | 8 | 728 | 728 | 2 | 2 | Ziel identisch zu I10.00, I10.90 (Kollaps); Ziel-Sammelfunktion: 8 ICD10GM-Codes mappen hierher | ☐ offen |
| I10.90 | Essentielle Hypertonie, nicht näher bezeichnet: Ohne Angabe einer hypertensiven Krise | 320128 — Essential hypertension | 37084427 | 8 | 8.774 | 8.759 | 4 | 4 | Ziel identisch zu I10.00, I10.01 (Kollaps); Ziel-Sammelfunktion: 8 ICD10GM-Codes mappen hierher; hohe Populations-Exposure (8.774 Zeilen) | ☐ offen |
| I25.9 | Chronische ischämische Herzkrankheit, nicht näher bezeichnet | 315286 — Chronic ischemic heart disease | 37084524 | 3 | 1.673 | 1.672 | 1 | 1 | — | ☐ offen |
| I34.0 | Mitralklappeninsuffizienz | 443962 — Mitral valve regurgitation | 37084562 | 1 | 1.284 | 1.282 | 1 | 1 | — | ☐ offen |
| I44.6 | Sonstiger und nicht näher bezeichneter Faszikelblock | 313791 — Bundle branch block | 37084632 | 1 | 193 | 193 | 1 | 1 | — | ☐ offen |
| I67.3 | Progressive subkortikale vaskuläre Enzephalopathie | 4027461 — Leukoencephalopathy | 37084771 | 1 | 282 | 272 | 1 | 1 | — | ☐ offen |
| I69.4 | Folgen eines Schlaganfalls, nicht als Blutung oder Infarkt bezeichnet | 43530623 — Sequela of cerebrovascular accident | 37084790 | 1 | 443 | 436 | 2 | 2 | — | ☐ offen |
| I69.8 | Folgen sonstiger und nicht näher bezeichneter zerebrovaskulärer Krankheiten | 434056 — Late effects of cerebrovascular disease | 37084791 | 3 | 429 | 426 | 2 | 2 | — | ☐ offen |
| J00 | Akute Rhinopharyngitis [Erkältungsschnupfen] | 260427 — Common cold | 37085014 | 1 | 372 | 281 | 1 | 1 | — | ☐ offen |
| K26.0 | Ulcus duodeni: Akut, mit Blutung | 4027729 — Acute duodenal ulcer with hemorrhage | 37085570 | 1 | 140 | 130 | 1 | 1 | — | ☐ offen |
| K70.1 | Alkoholische Hepatitis | 4340383 — Alcoholic hepatitis | 37085970 | 1 | 48 | 45 | 1 | 1 | — | ☐ offen |
| K92.2 | Gastrointestinale Blutung, nicht näher bezeichnet | 192671 — Gastrointestinal hemorrhage | 37086148 | 1 | 745 | 745 | 1 | 1 | — | ☐ offen |
| L72.1 | Trichilemmalzyste | 4115282 — Trichilemmal cyst | 37086491 | 1 | 66 | 64 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| M51.2 | Sonstige näher bezeichnete Bandscheibenverlagerung | 4251304 — Intervertebral disc prolapse | 37088862 | 1 | 730 | 684 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| M70.2 | Bursitis olecrani | 134452 — Olecranon bursitis | 37089458 | 1 | 71 | 61 | 2 | 2 | — | ☐ offen |
| N19 | Nicht näher bezeichnete Niereninsuffizienz | 192359 — Renal failure syndrome | 37091186 | 1 | 457 | 457 | 1 | 1 | — | ☐ offen |
| N39.0 | Harnwegsinfektion, Lokalisation nicht näher bezeichnet | 81902 — Urinary tract infectious disease | 37091277 | 1 | 3.492 | 3.006 | 2 | 2 | hohe Populations-Exposure (3.492 Zeilen) | ☐ offen |
| Q61.8 | Sonstige zystische Nierenkrankheiten | 36716270 — Cyst of kidney | 37093368 | 4 | 4 | 4 | 1 | 1 | Ziel-Sammelfunktion: 4 ICD10GM-Codes mappen hierher | ☐ offen |
| R04.0 | Epistaxis | 4096682 — Bleeding from nose | 37093799 | 1 | 770 | 762 | 3 | 2 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| R06.0 | Dyspnoe | 312437 — Dyspnea | 37093806 | 1 | 3.257 | 3.255 | 1 | 1 | hohe Populations-Exposure (3.257 Zeilen) | ☐ offen |
| R10.4 | Sonstige und nicht näher bezeichnete Bauchschmerzen | 200219 — Abdominal pain | 37093834 | 1 | 1.322 | 1.309 | 1 | 1 | — | ☐ offen |
| R11 | Übelkeit und Erbrechen | 27674 — Nausea and vomiting | 37093835 | 1 | 3.624 | 3.621 | 1 | 1 | hohe Populations-Exposure (3.624 Zeilen) | ☐ offen |
| R13.0 | Dysphagie mit Beaufsichtigungspflicht während der Nahrungsaufnahme | 31317 — Dysphagia | 37093841 | 4 | 407 | 406 | 1 | 1 | Ziel-Sammelfunktion: 4 ICD10GM-Codes mappen hierher | ☐ offen |
| R15 | Stuhlinkontinenz | 197675 — Incontinence of feces | 37093845 | 1 | 2.280 | 2.280 | 3 | 3 | hohe Populations-Exposure (2.280 Zeilen) | ☐ offen |
| R32 | Nicht näher bezeichnete Harninkontinenz | 197672 — Urinary incontinence | 37093916 | 8 | 3.896 | 3.891 | 3 | 3 | Ziel-Sammelfunktion: 8 ICD10GM-Codes mappen hierher; hohe Populations-Exposure (3.896 Zeilen) | ☐ offen |
| R33 | Harnverhaltung | 192450 — Retention of urine | 37093917 | 1 | 1.165 | 1.159 | 1 | 1 | — | ☐ offen |
| R39.2 | Extrarenale Urämie | 4261202 — Uremia | 37093924 | 1 | 68 | 68 | 1 | 1 | — | ☐ offen |
| R41.0 | Orientierungsstörung, nicht näher bezeichnet | 4268911 — Disorientated | 37093931 | 1 | 1.873 | 1.872 | 2 | 2 | — | ☐ offen |
| R42 | Schwindel und Taumel | 433316 — Dizziness and giddiness | 37093936 | 1 | 1.617 | 1.614 | 1 | 1 | — | ☐ offen |
| R47.0 | Dysphasie und Aphasie | 4024716 — Aphasia, agnosia, dyslexia AND/OR apraxia | 37093977 | 3 | 990 | 990 | 3 | 3 | — | ☐ offen |
| R57.1 | Hypovolämischer Schock | 4192647 — Hypovolemic shock | 37094012 | 1 | 163 | 162 | 1 | 1 | — | ☐ offen |
| R73.9 | Hyperglykämie, nicht näher bezeichnet | 4214376 — Hyperglycemia | 37094073 | 2 | 125 | 125 | 1 | 1 | — | ☐ offen |
| S20.2 | Prellung des Thorax | 81175 — Contusion of chest | 37094664 | 1 | 815 | 799 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| S42.21 | Fraktur des proximalen Endes des Humerus: Kopf | 436250 — Open fracture of upper end of humerus | 37095184 | 1 | 425 | 353 | 1 | 1 | — | ☐ offen |
| S42.23 | Fraktur des proximalen Endes des Humerus: Collum anatomicum | 4133610 — Fracture of upper end of humerus | 37095186 | 5 | 47 | 40 | 1 | 1 | Ziel-Sammelfunktion: 5 ICD10GM-Codes mappen hierher | ☐ offen |
| S50.0 | Prellung des Ellenbogens | 78605 — Contusion of elbow | 37095260 | 1 | 288 | 281 | 2 | 0 | 2 Kohortenzeile(n) Eltern offen (2×outside_completed_scope) | ☐ offen |
| S51.0 | Offene Wunde des Ellenbogens | 4053600 — Open wound of elbow | 37095271 | 1 | 94 | 88 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| S53.40 | Verstauchung und Zerrung des Ellenbogens: Teil nicht näher bezeichnet | 4138284 — Sprain of ligament of elbow | 37095333 | 3 | 18 | 18 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| S70.0 | Prellung der Hüfte | 195401 — Contusion of hip | 37097278 | 1 | 346 | 338 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| S72.01 | Schenkelhalsfraktur: Intrakapsulär | 436248 — Open fracture of neck of femur | 37095583 | 1 | 420 | 328 | 2 | 2 | — | ☐ offen |
| S80.0 | Prellung des Knies | 78619 — Contusion of knee | 37095666 | 1 | 714 | 702 | 1 | 0 | 1 Kohortenzeile(n) Eltern offen (1×outside_completed_scope) | ☐ offen |
| T81.4 | Infektion nach einem Eingriff, anderenorts nicht klassifiziert | 36712821 — Postprocedural infection | 37096936 | 2 | 764 | 613 | 2 | 2 | — | ☐ offen |
| T98.3 | Folgen von Komplikationen bei chirurgischen Eingriffen und medizinischer Behandlung, anderenorts nicht klassifiziert | 434814 — Late effect of medical and surgical care complication | 37097136 | 1 | 19 | 19 | 1 | 1 | — | ☐ offen |

## 6. Fachliche Risikoklassen (aus der Tabelle abgeleitet)

| Klasse | Paare | Bedeutung für die Entscheidung |
| --- | --- | --- |
| R0 — belastbar, keine Auffälligkeit | **37** | Titel identisch, ein zielunikales Standard-Ziel, Fan-in 1, Exposure < 2.000, Eltern der Kohortenzeilen geladen |
| R1 — Ziel-Kollaps im Paket | **3** | I10.00, I10.01, I10.90 mappen alle auf **320128** (essentielle Hypertonie): Freigabe verliert die 2006er Unterarteilung; Rückfrage an den Reviewer, ob die Kollaps-Akzeptanz explizit zu zeichnen ist |
| R2 — Ziel-Sammelfunktion (Fan-in ≥ 4) | **9** | D38.1 (4), F03 (8), I10.00 (8), I10.01 (8), I10.90 (8), Q61.8 (4), R13.0 (4), R32 (8), S42.23 (5) — Ziele werden von weiteren ICD10GM-Codes geteilt; Verlust von Quellgranularität ist vocabulary-bedingt, kein Mappingfehler |
| R3 — hohe Populations-Exposure (≥ 2.000 v23-Zeilen) | **12** | I10.00 (8.785), I10.90 (8.774), E87.6 (4.414), R32 (3.896), R11 (3.624), N39.0 (3.492), R06.0 (3.257), D62 (2.853), F10.2 (2.339), R15 (2.280), E78.5 (2.239), E86 (2.220) — eine Fehlzuordnung wirkte populationsweit; erhöht die Sorgfaltsanforderung an die Einzelzeichnung, nicht die formale Hürde |
| R4 — Eltern offen (Wirksamkeitseinschränkung, **kein** Freigerisiko) | **11** | C50.9 (2), C64 (1), L72.1 (1), M51.2 (1), R04.0 (1), S20.2 (1), S50.0 (2), S51.0 (1), S53.40 (1), S70.0 (1), S80.0 (1) — Zeilen bleiben CD-D8-pending, bis die offene-fall-/lid-13-Frage (`docs/visit_scope_quality_50_patients.md`, `docs/visit_lid13_mapping_review.md`) entschieden ist |

Ein Paar kann mehreren Klassen angehören; Überlappungen sind in der Tabelle in einer Zeile
vereint. Keine Klasse enthält Titel-Drift, Ambiguität, Dagger- oder Ungültigkeitsbefunde —
diese Prüfpunkte waren ausnahmslos grün (§4).

## 7. Optionen und begründete Freigabeempfehlung

* **Option A — nichts freigeben:** Version 23 bleibt pending; die 97 Kohortenzeilen (und
  80.165 Populationszeilen) bleiben `pending_review` mit `condition_concept_id` 0.
  Sicher, aber der größte klar messbare Restblock bleibt unbearbeitet.
* **Option B (empfohlen) — 66 Einzelbestätigungen im §17.6-Format:** paarweise,
  namentlich gezeichnete `historical_code_confirmations`-Einträge (CD-23-A5 … A70) genau für
  diese Paare; Resolver-Status `catalog_version_pair_confirmed_by_code`; Version 23 bleibt
  insgesamt unbestätigt. Gemessener Effekt in der Kohorte: **+84 load_ready, 13 Eltern-pending,
  0 Titelfreigaben nötig** (Simulation `VPAIRS`). Der Titel-Gate bleibt auf jeder Zeile
  fail-closed aktiv, auch gegen diese Paare.
* **Option C — globale v23-Bestätigung:** `confirmed_catalog_version_ids` += 23. In der
  Kohorte **kein** Mehrwert (identisch +84, gemessen `V23` == `VPAIRS`), weil alle
  titelveränderten v23-Paare (29 Kohortenzeilen) trotzdem am Pflicht-Titel-Gate bleiben und
  die 8 verbleibenden v23-CD-D5-Zeilen mehrdeutig/ziellos sind. Mehrwert erschiene erst
  populationsweit über die Kohorte hinaus; dafür wären aber dieselben 66 Titel-Gate-Paare
  ohnehin wieder einzeln gate-überprüft. Zusätzliche Bedingung: Kollisionsprüfung erzwingt
  Entfernung der §17.6-Paare aus `historical_code_confirmations`.

**Empfehlung (Begründung folgt aus §4–§6, ist aber selbst keine Freigabe): Option B.**
Begründung: alle 66 Paare bestehen jede technische Prüfung einzeln (66/66 Titel unchanged,
1:1-`Maps to` auf je ein gültiges Standard-Condition-Concept, keine Dolch-/Stern-Codes, keine
deprecated Quellen, 0 Attribut-Drift); der Nutzen ist vollständig gemessen (+84, exakt der
Kohortennutzen von Option C) bei gleichzeitig engstem Geltungsbereich; die Risiken R1–R3
sind als Einzelfelder dokumentiert und beim R1-Kollaps (I10-Trias) ist eine ausdrückliche
Zusatzfeststellung des Reviewers vorgesehen. Die Freigabe ist unabhängig von der offenen
Elternfrage wirksam: 84 Kohortenzeilen werden sofort ladefähig; die 13 R4-Zeilen bleiben von
ihrer Freigabe an CD-D8 hängen, bis die VISIT-Scope-Frage separat entschieden ist.

## 8. Vorbereitete, **offene** Entscheidungsfelder

Registry-Form je Paar (Muster; Feldwerte `approved`, `reviewed_by`, `reviewed_at`,
`decided_by`, `decided_at` sind ausschließlich vom Genehmigungsinhaber zu setzen — ein Agent
setzt sie nie; `provenance` verweist auf dieses Dossier):

```json
{
  "entry_id": "CD-23-A<n>",
  "diagnosis_code": "C34.3",
  "catalog_version_id": 23,
  "target_concept_id": 4157454,
  "target_concept_name": "Primary malignant neoplasm of lower lobe, bronchus or lung",
  "approval_status": "pending",
  "provenance": "docs/icd10gm_version23_approval_review.md (Prüftabelle §5, Zeile C34.3)",
  "reviewed_by": "<offen — nur Genehmigungsinhaber>",
  "reviewed_at": "<offen — ISO-Datum>",
  "decided_by": "<offen>",
  "decided_at": "<offen>",
  "decision_scope": "einzelnes Code-Version-Paar (C34.3, diagtypid 23)",
  "scope_limitation": "keine Aussage über sonstige 2006-Codes; Version 23 bleibt insgesamt unbestätigt; Titel-Gate und Vocabulary-Prüfung bleiben auf jeder Zeile bindend"
}
```

Paket-Ebene (nur bei Sammelentscheidung, sonst je Paar zeichnen):

| Feld | Wert |
| --- | --- |
| Prüfer (`reviewed_by`) | **offen** |
| Prüfdatum (`reviewed_at`) | **offen** |
| Entscheider (`decided_by`) | **offen** |
| Entscheidungsdatum (`decided_at`) | **offen** |
| Bezug (`provenance`) | `docs/icd10gm_version23_approval_review.md` §5 + Messdigest `v23_pair_evidence.json` |
| Geltungsbereich | nur die namentlich gezeichneten Paare; `confirmed_catalog_version_ids` unverändert |

Bei Freigabe gilt zusätzlich: Eintrag erst nach **persönlichem** Titel-/Zielvergleich des
Prüfers (optional gegen BfArM-Originale wie §17.8 — für diese 66 Codes noch **nicht**
gemessen); danach Guard-Tests auf den neuen signierten Stand schreiben (Vorlage
`tests/test_condition_code_confirmations.py`); die 13 R4-Zeilen bleiben durch CD-D8
geblockt, bis die VISIT-Scope-Frage separat entschieden ist.

## 9. Was dieses Dossier ausdrücklich nicht tut

Keine Freigabe, keine Signatur, kein Datum, kein Reviewer-Name als Entscheidung; keine
Änderung an `mappings/condition_occurrence_mapping.json`, `docs/condition_concept_approval_record.md`,
Pins oder Gates; keine Datenbank-Schreiboperation (kein `--execute`, kein Loader-Import);
kein Commit, kein Push; keine Patientenkennungen, Quell-Codes aus Zeilenwerten oder
Reihendaten (nur Codes/Titel als Katalog-Metadaten und Aggregate).

## 10. Evidenzinventar

| Artefakt | Inhalt |
| --- | --- |
| `docs/condition_mapping_improvement_review.md` | Kategorie-A-Ableitung (97/66), Simulationen V23/VPAIRS/VALL/VTITLE |
| `docs/condition_concept_approval_record.md` §17.6/§17.7/§17.8 | vier signierte Paare, Prüfpaket-Vorlage, amtlicher Originallabel (nur §17-Codes) |
| `docs/docker_real_data_integration_test.md` | 1.067 geladene Conditions, Rollback-/Idempotenznachweis |
| `v23_pair_evidence.json` (+3 Skripte, Temp) | Rohtitel, frische Titelzustände, Attribute, `Maps to`-Kanten, Fan-in, Population, Flags |
| Testsuite | unverändert grün: 820 passed / 15 skipped (nach Dossierung erneut gelaufen) |

## 11. Status-Addendum: Inhaberentscheidung vom 29.12.2026 (protokolliert, nicht signiert)

Der Genehmigungsinhaber hat auf das vorgelegte Dossier wie folgt reagiert. Diese Zeilen
protokollieren die Weisung; sie sind **keine** Signatur und ersetzen keine Einzelfeld-
zeichnung — `reviewed_by`/`reviewed_at`/`decided_by`/`decided_at` bleiben bis zur
persönlichen Zeichnung in der Mapping-Datei offen, und ein Agent schreibt sie nie.

1. **Weg: Option B** — paarweise Einzelbestätigungen im §17.6-Format; die Einträge und
   Signaturen trägt der Inhaber **selbst** in `mappings/condition_occurrence_mapping.json`
   ein. Kein Agent bereitet Registry-Einträge vor; Guard-Tests werden erst nach dem
   Eintrag (auf die dann neue signierte Realität) geschrieben.
2. **I10-Trias zurückgestellt:** I10.00, I10.01, I10.90 (alle → 320128) sind aus dem
   Paket herausgenommen, bis eine ausdrückliche Zusatzfeststellung zur Kollaps-Akzeptanz
   (Verlust der 2006er Unterarteilung) vorliegt. Eine solche Feststellungsvorlage wird
   bewusst nicht vorbereitet.

**Daraus folgt der aktuelle Prüfumfang (aus dem Messdigest neu abgeleitet, nicht geschätzt):**

| Größe | Paket vollständig | Paket ohne Trias (maßgeblich) |
| --- | --- | --- |
| Code-Version-Paare | 66 | **63** |
| Kohortenzeilen | 97 | **89** |
| `load_ready` bei Freigabe (gemessen) | +84 | **+76** |
| davon Eltern offen | 13 | 13 (unverändert — alle 8 Trias-Zeilen hatten Eltern im Ziel) |
| Populations-Exposure (v23-Zeilen) | 80.165 | **61.878** (Trias: −18.287) |
| §5-Tabelle | Zeilen I10.00/I10.01/I10.90 | bleiben als Evidenz stehen, Entscheidungsfeld bleibt dauerhaft ☐ zurückgestellt, bis eine Zusatzfeststellung gezeichnet wird |

Die Eintrag-IDs der Option B verschieben sich entsprechend auf CD-23-A5 … A67 (63 Paare);
A68 … A70 bleiben unbenutzt, bis über die Trias gesondert entschieden wird. Ansonsten gilt
das Dossier unverändert weiter: alle 63 verbleibenden Paare bestehen sämtliche technischen
Prüfungen (§4), die verbliebenen Risikoklassen R2 (9 Paare, ohne Trias noch 6) und R3
(12 Paare, ohne Trias noch 10) bleiben als Einzelfelder dokumentiert.
