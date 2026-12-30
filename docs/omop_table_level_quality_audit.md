# Table-Level Data Quality Audit — 100-Patienten-Testkohorte (isolierte Docker-DB)

Stand 30.12.2026 (sechzigster Schritt). Reine Messtdokumentation: **keine**
Daten-, Mapping-, Registry- oder Freige-Änderung, **keine** neuen Tabellen,
**keine** Commits. Alle Zahlen gemessen am 30.12.2026 gegen die isolierte
Container-DB `omop_etl_2020` (Container `omop-etl-2020-test-pg`,
127.0.0.1:55434), Identität vor jeder Abfrage geprüft
(`current_database()` = `omop_etl_2020`, Server-Adresse 172.17.0.2 =
Container-Bridge); jede Transaktion explizit `READ ONLY`. Der Datalake wurde
für diesen Schritt nie verbunden.

## 0. Voraussetzungen (geprüft, nicht neu erstellt)

* Container lief (`Up`), DB-Identität korrekt — die Abbruchbedingung griff nicht.
* DQD-Ergebnisse von Schritt 59 vorhanden: `results.json` (4,5 MB) +
  `dqd_results.dqdashboard_results` (2.384 Zeilen) + 4 Feld-/Tabellenkatalog-CSVs.
* Quellenkopie vollständig: 11 `orbis`-Tabellen (natperson 100, fall 2.124,
  fall_diag_arten 18.060, orgaebene 9.849).
* Zielzeilen: PERSON 100 · VISIT_OCCURRENCE 747 · VISIT_DETAIL 2.902 ·
  CONDITION_OCCURRENCE 4.092 · CARE_SITE 9.840.
* Installierte Fremdschlüssel (information_schema, Ist-Zustand): PERSON 9 FK,
  VISIT_OCCURRENCE 9 FK, VISIT_DETAIL 11 FK, CONDITION_OCCURRENCE 8 FK,
  CARE_SITE 2 FK (location, concept). Orphan-Prüfungen lieferten ausnahmslos 0
  (siehe §7).

## 1. METHODIK

1. **DQD-Auswertung** (Schritt-59-Lauf, CDM-5.4-Katalog, 2.384 Checks) je
   Tabelle: bestanden / fehlgeschlagen / nicht anwendbar / Dependency-Fehler,
   betroffene Felder (aus `checkId`), NA-Gründe direkt aus
   `dqdashboard_results.not_applicable_reason`.
2. **SQL-Profiling** aller 75 gesicherten Zielspalten: NULL-Anzahl/-Anteil,
   Werte=0 (numerisch), Anzahl verschiedener Werte, Pflichtfeldverletzungen
   (Pflichtmenge aus dem offiziellen DQD-5.4-Feldkatalog `isRequired`),
   Concept-ID-Verteilung und ungültige Concept-Referenzen
   (`not_in_concept` / `standard_concept ≠ 'S'` / `invalid_reason`).
3. **Beziehungsprüfung** (Link-joins, §7).
4. **Source-to-Target-Coverage** gegen die Kopie der Quelldomäne, im Rahmen
   der dokumentierten Scope-/Regelentscheidungen; ausgeschlossene oder Pending-
   Datensätze werden **nicht** als ETL-Fehler klassifiziert.

Hinweis zur Zählweise: DQD führt Concept-Ebenen-Checks je vorkommendem Concept
aus; die Summen je Tabelle (85+103+112+303+22 für die fünf Domänentabellen,
plus CDM_SOURCE 40, LOCATION 33, PROVIDER 49) sind DQD-Check-Instanzen,
nicht Spalten.

## 2. PERSON (100 Zeilen)

| Kennzahl | Wert |
| --- | --- |
| DQD-Checks gesamt | **85** — bestanden 77 · fehlgeschlagen **0** · N/A 8 · Fehler 0 |
| DQD-N/A-Gründe | Feld nicht befüllt: care_site_id/location_id/provider_id (je 2), race_source_value, ethnicity_source_value |
| Pflichtfeldverletzungen | **0** (person_id, gender_concept_id, year_of_birth, race/ethnicity_concept_id — alle nicht NULL) |
| Concept-Referenzen | gender_concept_id: 2 Werte (8507, 8532), 0 nicht in concept, 0 nicht-Standard, 0 invalid |

**Spaltenprofil (Kern):** 11 von 18 Spalten vollständig belegt;
`location_id`/`provider_id`/`care_site_id` 100 % NULL und
race/ethnicity-Concepts durchgehend 0 — vertragsgemäße Politik (kein
Import dieser Quelle; die 0 erfüllt die v5.4-NOT-NULL-Pflicht).
`birth_datetime` 100 % gefüllt (100 verschiedene Werte),
year_of_birth-Spanne 1923–1996; `gender_source_value` 2 verschiedene Werte —
zurückführend auf Katalog 13060 (Binding bleibt dokumentiert `pending`,
die 13061→8507/13062→8507-Zuordnungen sind freigegeben).
`person_source_value` 100 % gefüllt (Kennung, hier nur als Füllgrad gemessen).

**Coverage:** 100 Quellpersonen (`natperson`) = 100 Zielpersonen, 0 fehlen.

**Validator-Befunde:** 100/100 Patienten post-load exit 0
(`docs/docker_100_patients_2020_report.md`); die zwei dokumentierten
Provenanz-Finds (`docs/provenance_single_patient_findings.md`) betreffen die
echte `dev_omop`, nicht diese Kopie.

**Einschränkungen:** Das installierte PERSON-Contract (18 Spalten) enthält
`year_of_death`/`death_datetime` (v5.4-neu) nicht; DQD überspaltene Checks auf
diesen Spalten laufen deshalb schlicht nicht (kein NA-Eintrag) — DEATH ist
plan-only (`docs/roadmap_6_tables.md`).

**Empfehlungen:** keine Datenänderung. `sex`-Katalogbindung (13060) bleibt
bewusst pending bis zu eigener fachlicher Bestätigung — nichts zu „fixen“.

## 3. VISIT_OCCURRENCE (747 Zeilen)

| Kennzahl | Wert |
| --- | --- |
| DQD-Checks gesamt | **103** — bestanden 87 · fehlgeschlagen **2** · N/A 6 · Fehler 8 |
| Fehlschläge | `standardConceptRecordCompleteness` `admitted_from_concept_id` und `discharged_to_concept_id`, je 747/747 — Ursache: vertragsgemäßes 0 (statt NULL) bei fehlender Quelle (DQD-Metrik zählt 0 als Lücke; Entscheidung liegt beim Inhaber, 17-Spalten-Contract) |
| DQD-Fehler | 8 × `plausibleDuringLife`/`plausibleBeforeDeath` — brauchen die fehlende `DEATH`-Tabelle (Dependency, kein Datenbefund) |
| Pflichtfeldverletzungen | **0** |
| Concept-Referenzen | visit_concept_id einfarbig 9201 (747), visit_type_concept_id einfarbig 32817; beide Standard/gültig, 0 nicht in concept; `*_source_concept_id`/admitted/discharged durchgehend 0 (Politik, vom DQD-Concept-Check von der Zählung ausgenommen) |

**Spaltenprofil (Kern):** Start-/End-Datum und -Datetime 100 % gefüllt
(Datumsdisziplin: Ende nie imprägniert, alles Start ≤ Ende — bestätigt durch 0
Plausibilitätsfehler im DQD); Datumspanne 2006–2026 (ganze Patienten-laufzeiten
der 2020-Entlassungs-Kohorte, jahresbezogene Sicht separat in
`docs/condition_coverage_2020_analysis.md`); `care_site_id` 0 NULL, 58
verschiedene Stationseinheiten (CS-D2-Regel); `visit_source_value` 747
verschiedene Werte, **0 nicht auflösbar** gegen `orbis.fall`; provider/admitted/
discharged/preceding quellbedingt leer (dokumentierte Politik).

**Coverage (Quelle gemessen):** abgeschlossene Fälle (`falltyp=2`, `entldat`,
nicht storniert) der Kohorte nach Fallstatus: **lid 11 = 747 → 747 geladen
(100 %)**; lid 10 = 61, lid 12 = 66, lid 13 = 32 abgeschlossen aber
**unklassifiziert (Scope-pending, nie geladen — regelkonform)**; offene oder
stornierte Fälle der Kohorten-Kopie: 0; `falltyp ≠ 2` außerhalb des
VISIT-Umfangs. lid-Zuordnung zielseitig nachgeprüft: 0 Besuche mit 9201 ohne
lid-11-Beleg.

**Einschränkungen:** Besuchsqualität ist nur für den freigegebenen
lid-Umfang (11→9201, 1→9202; lid 1 im Kohorten-Schnitt nicht vertreten)
beurteilbar; über lid 10/12/13 sagt dieser Audit nichts — Entscheidungsqueue
D2 (lid-13-Dossier, unsigned).

**Empfehlungen:** keine Daten-/Mapping-änderung; die 0-vs-NULL-Frage der
optionalen Felder ist eine Inhaber-Contract-Entscheidung; lid-Entscheidungen
bleiben bei D2.

## 4. VISIT_DETAIL (2.902 Zeilen)

| Kennzahl | Wert |
| --- | --- |
| DQD-Checks gesamt | **112** — bestanden 85 · fehlgeschlagen **0** · N/A 19 · Fehler 8 |
| DQD-N/A-Gründe | ausschließlich „Feld nicht befüllt“: discharged_to_concept_id (5), admitted_from_concept_id (4), source_concept/preceding/provider/parent (je 2), source_values (2) — quellpolitisch, nicht fehlerhaft |
| DQD-Fehler | 8 × Death-Dependency |
| Pflichtfeldverletzungen | **0** (auch `visit_occurrence_id` — in v5.4 Pflicht — nie NULL) |
| Concept-Referenzen | 9201/32817 einfarbig, Standard/gültig; optionale Concept-Felder NULL (nicht 0 — saubere NULL-Politik hier) |

**Spaltenprofil (Kern):** `visit_detail_id` eindeutig (2.902), Datums-/
Datetimefelder 100 % gefüllt, `visit_source_value`: 1 verschiedener Wert (Scope-Konstante
des Bewegungstyps, wie decision-A-vorgesehen); `care_site_id` 0 NULL, 86
verschiedene Einheiten (CS-D9); Eltern 747/747 besucht, 0 Orphan, 0 NULL.

**Coverage:** Kandidaten im decision-A-Umfang (`movementtype = 157114 AND
staytypeid = 11`) auf den geladenen Eltern: **2.910**, davon mit `beginn` UND
`ende`: **2.902 → alle geladen (100 %)**; **8 Kandidaten ohne vollständige
Zeiten bleiben Pending** (Datumsdisziplin: nie imprägnieren — dokumentierte
Validator-Politik, kein ETL-Fehler).

**Einschränkungen:** Die Vor-Zeile id 10518 der echten `dev_omop`
(Klärungsdossier D7) ist in dieser Kopie nicht enthalten und hier nicht
Gegenstand.

**Empfehlungen:** keine. Scope unverändert eng halten (decision A); eine
etwaige Ausweitung wäre eine neue Fachentscheidung, kein QA-Schritt.

## 5. CONDITION_OCCURRENCE (4.092 Zeilen)

| Kennzahl | Wert |
| --- | --- |
| DQD-Checks gesamt | **303** — bestanden 77 · fehlgeschlagen **1** · N/A 215 · Fehler 10 |
| Fehlschlag | `isStandardValidConcept` auf `condition_type_concept_id` 4.092/4.092 — Concept **32020** trägt im installierten Subset `standard_concept` NULL (Vokabular-Installationsartefakt; alle 838 Condition-ZIELE sind Standard `S`, gültig, Domäne Condition — nachgemessen). Betreiber-/Inhaber-Frage, Pins nicht anfassen |
| DQD-N/A-Auflösung (gemessen) | 189 × Concept-Check, Concept in dieser Kohorte nicht vertreten + 26 × „Feld nicht befüllt“ (status/start/end-Datetime, source_concept, visit_detail_id, provider) |
| DQD-Fehler | 8 × Death-Dependency + 2 × `plausibleGenderUseDescendants` (braucht `CONCEPT_ANCESTOR`) |
| Pflichtfeldverletzungen | **0** |
| Concept-Referenzen | `condition_concept_id`: 838 verschiedene Ziele, 0 nicht in concept, 0 nicht-Standard, 0 invalid; Top: 320128 (305), 372604 (181), 443432 (139); Type-Konzept einheitlich 32020 |

**Spaltenprofil (Kern):** Contract = v5.3-Form (16 Spalten):
`condition_end_date`/beide Datetimes/`stop_reason`/`condition_status_*`/
`condition_source_concept_id`/`provider_id`/`visit_detail_id` 100 % NULL —
durchweg **dokumentierte Regel-/Contract-Politik** (CD-D7 Status NULL, keine
Quell-Datetimes, v5.4-only-Spalten verboten), nicht Datenarmut durch
ETL-Versagen. `condition_start_date` 100 % gefüllt (1.036 verschiedene Tage),
`condition_source_value` 2.343 verschiedene Codeschlüssel (ICD-10-GM inkl.
Version durch `diagtypid` im Source-Pfad, nicht in der Spalte),
Eltern 689/689 besucht vorhanden, 0 Orphan, 0 NULL; 4.092 eindeutige ids
(CD-D10: `falldiagartid` der selektierten Zeile — CD-D13-Dedup griff,
1 Zeile je `falldiagnosenid`).

**Coverage:** Case-Diagnosen (aktive Klassifikationszeilen) unter lid-11-
Abschlussfällen der Kohorte, ganzes Zeitprofil: **5.883** verschiedene
`falldiagnosenid`; geladen **4.092** → Differenz 1.791 verteilt auf
dokumentierte Halte-/Ausschlussgründe (CD-D4/CD-D5/CD-D6a, Versions-Sperrungen
[10, 20, 23], Parent-Offenheit). Der 2020-Jahresschnitt ist je Grund vollständig
auditiert (pending 102 = CD-D5 54 + CD-D6a 48; excluded 323 = CD-D4 318 +
CD-D3 5; `docs/condition_coverage_2020_analysis.md`,
`docs/z_code_domain_routing_review.md` §8 Option A); die Aufschlüsselung der
ganzen Kohorten-Differenz über alle Jahre wurde hier **nicht** erneut gemessen
(Einschränkung). 58 der 747 lid-11-Visits tragen keine CONDITION-Zeile —
vereinbar mit „alle Diagnosen pending/excluded“ und kein Befund für sich.

**Validator-Befunde:** Post-load 100/100 exit 0; CD-D13-Audit im
Mapping-Qualitätslauf: 0 Verletzungen (Dossier).

**Empfehlungen:** keine Daten-/Regeländerung durch den Agenten. Betreiber-
Prüfung der Vokabular-Artefakt-Frage (§5.1 DQD-Bericht); Inhaber-Queue bleibt:
v23-Pa-paket (D1/§11), Kategorie-C-Wahl (D4), Z-Bereich gemäß Option A
geschlossen.

## 6. CARE_SITE (9.840 Zeilen)

| Kennzahl | Wert |
| --- | --- |
| DQD-Checks gesamt | **22** — bestanden 16 · fehlgeschlagen **0** · N/A 6 · Fehler 0 |
| DQD-N/A-Gründe | place_of_service_concept_id (4), location_id (2) — Identitäts-Mapping hinterlässt beide planmäßig NULL |
| Pflichtfeldverletzungen | **0** |
| Concept-Referenzen | keine befüllten Concept-Spalten (NULL-Politik) |

**Spaltenprofil:** `care_site_id` eindeutig 9.840; `care_site_name` 100 %
gefüllt (5.774 verschiedene Namen); `care_site_source_value` 100 % gefüllt, nur
5.799 verschiedene Werte — nicht eindeutig (Identität auf `oebeneid`, Kurz-
Namens-Kollisionen in der Quelle; kein DQD-Uniqueness-Check verletzt).

**Coverage:** `orbis.orgaebene` (Kopie) **9.849** Zeilen ↔ `care_site`
**9.840** → **9 Quellzeilen ohne care_site-Zeile** = Snapshot-Drift: CARE_SITE
ist eine eingespielte Identitäts-karte (Lader verboten,
`tests/test_care_site_mapping.py`; dokumentierte 9.838 für das echte Schema,
Stand 18.12.). 0 care_site-Zeilen ohne Quell-`orgaebene`.

**Empfehlungen:** keine. Drift-Beurteilung ausschließlich über
`run_care_site_reconciliation.py` gegen das echte Schema (read-only, Exit-Code
0/2), niemals über einen Lader.

## 7. Tabellenbeziehungen (alle Link-Joins gemessen)

| Beziehung | NULL-Parent | Orphan |
| --- | ---:| ---:|
| PERSON → VISIT_OCCURRENCE | 0 | 0 |
| VISIT_OCCURRENCE → VISIT_DETAIL | 0 | 0 |
| PERSON → VISIT_DETAIL | — | 0 |
| PERSON → CONDITION_OCCURRENCE | — | 0 |
| VISIT_OCCURRENCE → CONDITION_OCCURRENCE | 0 | 0 |
| VISIT_OCCURRENCE → CARE_SITE | 0 NULL (voll referenziert) | 0 |
| VISIT_DETAIL → CARE_SITE | 0 NULL | 0 |
| VISIT_OCCURRENCE → PROVIDER | 100 % NULL (Politik) | 0 |
| CARE_SITE → LOCATION | 100 % NULL (Identitäts-karte) | 0 |
| PERSON → LOCATION/PROVIDER/CARE_SITE | 100 % NULL (Politik) | 0 |

Zusätzlich erzwingen die installierten FK-Constraints (39 FKs über die
CDM-Tabellen) die referenzielle Integrität bereits auf DB-Ebene; die Nullen
sind damit doppelt belegt (Constraint + Query).

## 8. Gesamteinordnung

* **0 echte ETL-Fehler** in fünf Tabellen: alle Fehlschläge/N/Lücken sind
  entweder Dependency-Grenzen des DQD (fehlende Tabellen), dokumentierte
  Contract-/Regel-Politik (0-vs-NULL, NULL-Spalten, v5.3-Form), dokumentierte
  Scope-/Pending-Entscheidungen (lid 10/12/13, CD-Regeln, 8 zeitlose
  Details, 9 Snapshot-Drift) oder ein Vokabular-Installations-artefakt (32020).
* Die **3 DQD-Fehlschläge** sind in `docs/omop_dqd_100_patients_report.md` §5
  aufgelöst; sie widersprechen keinem Validator-Befund.
* **Stärken (gemessen):** 0 Pflichtfeld-verletzungen, 0 Orphans, 0 ungültige
  Concept-Referenzen, 0 Plausibilitäts-fehler, 100 % Deckung in jedem
  freigegebenen Scope (PERSON 100/100, lid-11 747/747, detail-Kandidaten mit
  Zeiten 2.902/2.902), vollständige Quell-Zuordnung der Besuche
  (0/747 unauflösbar).
* **Nächste sinnvolle Schritte** liegen ausschließlich in der bestehenden
  Owner-Queue (`docs/quality_round_next_decisions.md` D1–D8), nicht in der
  Daten- oder Regelebene dieser Tabellen.

## 9. Sicherheit (dieser Runde)

Ausschließlich isolierte Container-DB; Identität vor jeder Schreib-Annahme
geprüft; jede Transaktion `SET TRANSACTION READ ONLY` und ohne ROLLBACK-Pfad
für Schreibungen (es gab keine); keine neuen Tabellen, keine DDL, keine
ETL-/Mapping-Änderung, keine Commits oder Pushes; keine Patienten-kennungen,
Quellwerte oder Zeilenstichproben in diesem Bericht — nur Aggregate,
Concept-Metadaten und Spalten-Füllgrade. Teardown wie gehabt:
`docker rm -f omop-etl-2020-test-pg`.
