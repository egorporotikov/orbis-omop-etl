# Lid 13 ("teil", teilstationär) — Prüfungs-Dossier zur VISIT_OCCURRENCE-Konzeptzuordnung

**Stand: 29.12.2026. Status: PRÜFUNGSDOSSIER — keine Freigabe, keine Implementierung, keine Datenänderung.**
Erstellt von der ETL-Implementierung (Agent) auf Basis read-only gemessener Evidenz. Dieses Dokument
setzt keine Mapping-Entscheidung in Kraft; es vorbereitet eine Entscheidungsgrundlage für den
Reviewer. Eine Genehmigung erfolgt ausschließlich durch eine neue, namentlich unterzeichnete
Registry-Entscheidung in `mappings/visit_occurrence_mapping.json` und diesem Record.

## 1. Anlass und Abgrenzung

Die VISIT_OCCURRENCE-Pipeline lädt ausschließlich abgeschlossene Fälle (`falltyp = 2`) mit
freigegebenem Status: Katalog 85656 lid 11 ("stat", stationär) → 9201, lid 1 ("amb", ambulant) → 9202,
Präzedenz 11 vor 1, Typ-Konzept 32817 (freigegeben 21.12.2026,
`docs/visit_occurrence_concept_approval_record.md`). Alle übrigen Codes bleiben unklassifiziert.

Der Viewer-Analyse-Kohortenbericht `docs/visit_scope_quality_50_patients.md` (29.12.2026) hat
gezeigt, dass die verbleibenden VISIT-Scope-Pendings der Kohorte zwei Gruppen haben: 81 Zeilen aus
11 abgeschlossenen Fällen mit **alleinigem lid 13** ("teil") und 584 Zeilen aus nicht abgeschlossenen
Fällen (fehlendes `entldat`, nicht scope-, sondern datenbedingt). Dieses Dossier prüft nur lid 13.

Die bestehende Freigabe schließt eine Lesart von lid 13 ausdrücklich aus (`approved_limitation`
des lid-1-Eintrags, unverzitiert wörtlich gesichert): „lid 13 ('teil', teilstaetig) must not be read
as outpatient or as inpatient without a new reviewer decision." Dieses Dossier liefert die Evidenz
für genau diese neue Entscheidung — es entscheidet nichts selbst.

## 2. Quellbefund lid 13 (gemessen 29.12.2026, read-only, aggregate only)

Katalogzeile (`orbis.v_catalog_lang` / `orbis.catalogtext`, catalogid 85656): lid 13, shorttext
„teil", longtext **„teilstationär"**, gültig `0001-01-03 .. 4000-12-31`, Blatt-Eintrag. Die übrigen
de-Lesarten des Katalogs: 0 neut/neutral, 1 amb/ambulant, 9 not/Notfall, 10 vor, 11 stat/stationär,
12 nach/nachstationär, 20 verl/z.Zt. verlegt, 25 bgl/Begleitperson.

Kombinationen AKTIVER Statuszeilen in abgeschlossenen Fällen (gesamter Bestand, 29.12.2026):

| aktive lid-Menge | Fälle |
| --- | --- |
| nur 13 | 62.592 |
| 10,13 | 56 |
| 12,13 | 37 |
| 1,13 | 3 |
| 11,13 | 3 |
| 10,12,13 | 2 |

Gesamt ≈ 62.693 Fälle mit lid 13 (Auszählung vom 21.12.2026 im Approval-Record: 62.544 Fälle /
63.519 Zeilen; die Differenz von +149 Fällen erklärt sich aus dem lebenden Datalake und ändert
nichts an der Größenordnung). Wesentlich: **lid 13 kommt fast immer allein vor** (99,8 %); Mischfälle
mit den bereits freigegebenen Codes existieren nur in 6 Fällen (3× mit 11, 3× mit 1).

## 3. Klinischer Fingerabdruck der lid-13-Fälle (Population)

Fallspanne `entldat − aufndat` in abgeschlossenen Fällen mit vollständigen Daten, 29.12.2026:

| Population | Fälle | Ø Tage | Median | P95 | Max |
| --- | --- | --- | --- | --- | --- |
| lid-13-only (kein 11/1) | 62.687 | 7,6 | **0,27 (≈ 6,5 h)** | 56,3 | 230,2 |
| lid 11 (stationär, geladen als 9201) | 1.614.636 | 6,2 | 3,59 | 20,0 | 1.463 |

Anzahl `fall_aufenthalt`-Zeilen je lid-13-only-Fall: Modus 3 (42.207 Fälle), dann 4 (7.182) und
5 (7.984); nur 7 Fälle mit 2. Top-Einheiten (`orgaebene.oebenename`, Institutionsmetadaten, keine
Patientendaten): „Station 5.6" (28.739), „Tagesklinik Onkologie" (12.361), „Station Tagesklinik DER"
(4.919), „Station 9 Onkologie-Hämatologie" (3.851), „Schmerztagesklinik" (3.491), „Tagesklinik"
(2.659), „Kinderschmerzstation" (1.110), „Dialyse 4.1" (658, Einheit INAKTIV) u. a.

Befund: lid 13 beschreibt strukturell **tagesklinische Behandlung** — wiederkehrende Behandlungen
über Wochen (hohe P95-Spanne bei niedrigem Tages-Median), mehrere Aufenthalte je Fall, Einheiten
mit Tagesklinik-Profil (Onkologie, Schmerz, Pneumologie, Dialyse). Die Quelle differenziert den
Setting-Typ bewusst; ein Fall trägt fast nie zugleich „stat" oder „amb".

## 4. Kohortenbefund (isolierte Docker-Kopie, identische Selektion wie der Scope-Bericht)

* Genau **11** Fälle der 50-Patienten-Kohorte (von 537 kopierten Fällen) sind abgeschlossen und
  tragen als einzige aktive Statuszeile lid 13; kein Mischfall mit 11/1 in der Kohorte.
* Fallspannen dieser 11 Fälle: 0,3 bis 54 Tage, Median ≈ 10,4 Tage; 3–5 Aufenthalte je Fall
  (1–2 mit Stationseinheit). Einheiten der CS-D9-Auflösung: „Station 5.6", „Schmerztagesklinik",
  „Station Tagesklinik DER", „Station Tagesklinik NRO".
* Alle 11 sind strukturell qualifiziert (Start- und Enddatum vorhanden) und CS-D9-auflösbar.
* Simulation mit denselben Funktionen wie `run_condition_mapping_quality_analysis.py`
  (`docs/visit_scope_quality_50_patients.md`, Lauf vom 29.12.2026, Rechenabgleich fehlerfrei):
  Freigabe von lid 13 machte **genau 81** CONDITION_OCCURRENCE-Zeilen promotable (Elternbeförderung,
  CD-D5/CD-D6a-/CD-D13-Gates bleiben unverändert aktiv); die übrigen 872 Pendings bleiben aus ihren
  bisherigen Gründen zurück.
* VISIT_DETAIL: **0** Betroffenheit — auf den betroffenen Fällen existiert kein Aufenthalt im
  signierten Detail-Scope (`movementtype = 157114 AND staytypeid = 11`).

## 5. OMOP-Zieldomain: Es gibt kein teilstationäres Visit-Konzept

Vollständige Suche (read-only, 29.12.2026) über die **installierte Vollvokabel** `dev_omop.concept`
(Visit 20211216, 6,56 Mio. Konzepte) nach `day hospital`, `day-care`, `day care`, `one-day`,
`partial visit`, `hospital day`, `teilstationär`, `Tagesklinik`, `daycase`: **kein Visit-Domain-
Treffer.** Einziger semantisch naher Treffer ist `40654144` („Adult day care center", LOINC,
Domain Measurement, nicht-Standard) — als `visit_concept_id` nicht verwendbar.

Die Visit-Vokabel besitzt genau 20 Standard-Konzepte; die denkbaren Kandidaten und ihre Probleme:

| Kandidat | Name | Problem als lid-13-Ziel |
| --- | --- | --- |
| 9201 | Inpatient Visit (bereits für lid 11) | Verschmilzt 62,7k Nicht-Übernachtungsfälle mit 1,61 Mio. Vollstationären; Median 0,27 d vs. 3,6 d — klinische Überzeichnung, Analyseverlust |
| 9202 | Outpatient Visit (bereits für lid 1) | Verschmelzung mit bisher 201 OP-Fällen — lid 13 würde die OP-Population dominieren (~99,7 %); unterschlägt den vollgebundenen tagesklinischen Auftrag |
| 581479 | Ambulatory Rehabilitation Visit | domainspezifisch Rehabilitation — für Onkologie-/Schmerz-Tageskliniken falsch |
| 42898160 | Non-hospital institution Visit (LTCP) | Langzeitpflege-Einrichtung — Setting-Falschaussage |
| 32693 | Health examination | Vorsorge — keine Behandlung |
| übrige 14 (ER, ICU, Labor, Home, Office, Ambulance, Telehealth, Isolation, Supplier, ACS, Pharmacy, PUI) | — | thematisch offensichtlich ausgeschlossen |

Ergebnis: **OMOP CDM v5.x (Visit 20211216) bietet kein Konzept, das „teilstationär" abgebildet
ohne die gewählte Konvention zu verraten.** Jede Zuordnung ist eine bewusste Konvention, keine
terminologische Äquivalenz. Eine Umbenennung/Neuanlage in der Vokabel ist ausgeschlossen
(installierte Referenz-Vokabel, Pin `Visit 20211216`; Registry-Regel: Konzepte werden nie erfunden).

## 6. Was eine Freigabe technisch berühren würde (rein deskriptiv, nicht ausgeführt)

Eine Entscheidung für lid 13 wäre ausschließlich eine neue Registry-Zeile im Stil der bestehenden
(Quellfeld `ORBIS.fall_status.fallstatus`, Katalog 85656, `approval_status` + vollständige
Reviewer-Felder + `vocabulary_version`-Pin `Visit 20211216` + scope/limitation-Text). Konsequenzen,
die der Reviewer kennen muss:

* **Präzedenz:** bei Anhängen von 13 an
  `concept_roles.visit_concept_id.precedence` = (11, 1, 13) bleiben **alle heute klassifizierten
  1.613.281 Fälle unverändert** (11/1 entscheiden weiterhin zuerst; 13 greift nur, wo bisher gar
  keine Klassifikation entstand). Die 6 Mischfälle (11,13) und (1,13) behalten damit ihre heutige
  Inpatient- bzw. Outpatient-Klassifikation, sobald überhaupt klassifiziert.
* **Regression:** mit Präzedenz 11 > 1 > 13 ist die Auswirkung auf die Ziel-Zahl exakt „+62,6k
  bisher nicht geladene Fälle", keine Umbettung geladener Fälle.
* Der Rest der Kette (Typ-Konzept 32817, CD-D8/CD-D10, `visit_source_value = fallnr`,
  CARE_SITE-Auflösung CS-D2/CS-D9, VISIT_DETAIL-Scope) bleibt unberührt; die
  Guard-Tests zu ausgelieferter Registry-Realität wären nach einer Signierung auf den neuen Stand
  zu schreiben (`tests/test_visit_occurrence_mapping.py`-Familie).
* Distinktion 1 vs. 13 ginge im Ziel verloren, wenn 13 → 9202: Die Ziel-Tabelle führt keinen
  Status; nur `visit_source_value` (die Fallnummer) könnte über die Quelle rekonstruieren.
  Entsprechendes gilt für 11 vs. 13 bei 9201.

## 7. Optionen (Entscheidung des Reviewers, keine Empfehlung der Implementierung als approval-fähig)

* **Option A — lid 13 → 9201 (Inpatient Visit).** Begründbar über den Krankenhaus-Auftrag
  (§ 39 SGB V gilt auch für teilstationäre Behandlung) und die Einheiten-Zuordnung zu
  Krankenhaus-Stationen. Kosten: klinische Überzeichnung der Vollstationären (Median 0,27 d),
  Verlust der teilstationären Separierbarkeit in 96-%-Inpatient-Masse, Widerspruch zum
  bisherigen Sprachgebrauch „stationär = lid 11".
* **Option B — lid 13 → 9202 (Outpatient Visit).** Begründbar über das Funktionsergebnis
  (keine Übernachtung, Tagesklinik-Profil). Kosten: Dominierung der bisherigen 201-er
  OP-Population, Unterschlagung des vollstationären Setting-Auftrags, Terminologie-„amb" ≠ „teil"
  in der Quelle selbst.
* **Option C — lid 13 bleibt unklassifiziert (Status quo).** Kosten: 62,6k Fälle der Population
  und 81 Diagnosenzeilen der Kohorten-Simulation bleiben `pending_classification` /
  `parent_absent`; die Daten sind vollständig, aber im Ziel nicht sichtbar.

Aus Sicht der Mapping-Disziplin dieses Repos (keine erfundene klinische Äquivalenz, kein
Text-/Label-Similarity-Picking) ist **Option C die einzig automatisch ableitbare**; A und B sind
beide vertretbare **Konventionsentscheidungen mit den angegebenen Kosten**, die nur ein namentlich
zeichnender Reviewer treffen kann. Die Evidenz dieses Dossiers ist so geschnitten, dass beide
Optionen ohne weitere Messung entscheidungsreif sind.

## 8. Was dieses Dossier nicht tut

* Keine Konzept-Freigabe, kein Approval, keine Unterschrift, kein Datum eines Reviewers.
* Keine Änderung an `mappings/visit_occurrence_mapping.json`, an Konfig-Validatoren, Transformatoren,
  Loader, Guard-Tests oder Ziel-Daten.
* Kein Lade-, Scope- oder Implementierungsschritt; die 81 promotbaren Diagnosenzeilen bleiben unverändert
  `pending`.
* Keine Ausweitung auf lid 10 („vor"), 12 („nach"), 20 („verl") — für diese Codes gilt weiterhin
  § 5 des Approval-Records vom 21.12.2026.

## 9. Entscheidungsfeld (bewusst unbesetzt)

| Feld | Wert |
| --- | --- |
| decision_id | (vergeben erst mit Signierung) |
| decision | (lid 13 → Konzept / kein Eintrag) |
| decision_scope | (scope-bound zu formulieren: Quelle, Katalog, Code, Präzedenz) |
| scope_limitation | (scope-bound zu formulieren) |
| decided_by | (nur namentlich durchzeichnung) |
| decided_at | (ISO-Datum, nur durchzeichnung) |

## 10. Evidenzverzeichnis (alle Messungen read-only, 29.12.2026)

* Population/Kombinationen/Dauer/Einheiten: `orbis.*` des Datalakes, Aggregate ohne
  Patientenidentifikatoren (Skripte `lid13_population.py`, `lid13_concepts.py`).
* Katalogtexte: `orbis.v_catalog_lang`, `orbis.catalogtext` (catalogid 85656).
* Kohortenprofile: isolierte Docker-Test-DB (Kopie, `docs/docker_real_data_integration_test.md`).
* Simulationszahlen (81 promotable, 0 VISIT_DETAIL): `docs/visit_scope_quality_50_patients.md`
  + Lauf `run_visit_scope_quality_analysis.py --limit 50` (exit 0).
* Vollvokabel-Suche 20-Standard-Visit-Inventar: `dev_omop.concept` (Visit 20211216), read-only.
* Registry-Form: `mappings/visit_occurrence_mapping.json`,
  `docs/visit_occurrence_concept_approval_record.md` (§§ 4–5, lid-1-Limitation mit lid-13-Ausschluss).
