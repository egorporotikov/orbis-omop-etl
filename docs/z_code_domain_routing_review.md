# Z-Code Domain-Routing Review: die 318 CD-D4-Ausschlüsse unter der Domain-Lupe

Stand: 30.12.2026 (siebenundfünfzigster Schritt; Entscheidung des Inhabers am
30.12.2026 dokumentiert — §8: **Option A**, keine zusätzlichen Domain-Loader).
Folgedossier zu `docs/condition_coverage_2020_analysis.md` §4. Reine
Read-only-Vocabulary-Analyse: keine Mapping-/Registry-/Dossier-Änderung, keine
Freigabe, kein Loader, keine Commits aus der Analyse. CD-D4 bleibt unverändert —
**keine** CONDITION-Zeile wird durch dieses Dossier befördert.

## 1. Umfang, Methode, Sicherheit

- **Input:** die 78 (Code, Katalogversion)-Paare der CD-D4-Liste aus
  `docs/condition_coverage_2020_analysis.md` §4 — 318 Case-Diagnosen
  (Schlüsselgranularität) des 100-Patienten-2020-Umfangs, davon 301 Z-Code-Zeilen.
- **Methode:** ausschließlich die produktive Vocabulary-Engine
  (`VocabularyRepository` / `ConceptLookup` / `ConceptMapper` /
  Zustandsklassifikation `target_outside_condition_domain` …) gegen das installierte
  `dev_omop`-Vokabular (**ICD10GM 2026**), `as_of` = 30.12.2026. Für jedes Paar:
  Source-Concept, alle `Maps to`-Kanten (mit `valid_start/end`, `invalid_reason`),
  alle Targets mit `domain_id`, `standard_concept`, Gütigkeit. Der
  Domain-Filter des produzierenden Pfads wurde für die MESUNG auf `None` gesetzt
  (Report-Pfad, wendet nie ein Concept an); Titel-/Versions-Gates (CD-D6) sind hier
  bewusst nicht angewendet — sie governen die CONDITION-Concept-Anwendung, die hier
  nicht stattfindet.
- **Erreichbarkeit:** Vokabelliesungen sind patientdatenfrei; ausgegeben werden nur
  ICD-Codes, Concept-Ids, Domains und Aggregate.
- **Konsistenz-Anker:** 78 Paare / 318 Schlüssel / 76 Codes = exakt die §4-Liste;
  die Condition-Sicht liefert für alle 78 Paare denselben CD-D4-Tatbestand wie der
  Ladeversuch.

## 2. Kernergebnis

**CD-D4 ist in diesem Umfang fast vollständig ein Domain-Routing-Problem, kein
Vocabulary-Loch.**

| Tatbestand | Paare | Schlüssel | Codes |
|---|---:|---:|---:|
| gültiges Standard-Ziel vorhanden, aber nicht Condition Domäne | 76 | 315 | 74 |
| Source-Concept deprecated (invalid_reason `D`), keine routingfähige Kante | 2 | 3 | 2 |
| fehlende `Maps to`-Beziehung | 0 | 0 | 0 |
| `Maps to`-Beziehung ungültig abgelaufen | 0 | 0 | 0 |
| gültiges Standard-Ziel in Condition-Domäne | 0 | 0 | 0 |

Jedes der 78 Paare besitzt mindestens eine `Maps to`-Kante; 76 Paare haben
mindestens ein **gültiges, standardisiertes Ziel** (Zeitraum-, Standard- und
Invalid-Reason-Prüfung bestanden). Nur E66.22|37 und E66.82|37 (3 Schlüssel) sind
echte Vokabellücken: ihre Source-Concepts 37082376/37082383 sind deprecated.
99,1 % (315/318) wären also **in einer anderen Zieltabelle** abbildbar — nicht in
`CONDITION_OCCURRENCE`.

## 3. Exakte Domain-Verteilung

| Domäne der gültigen Standard-Ziele | Paare | Schlüssel | Codes | gültige Standard-Concepts (distinct) |
|---|---:|---:|---:|---:|
| Observation | 54 | 172 | 53 | 24 |
| Measurement | 3 | 94 | 3 | 3 |
| Procedure | 17 | 45 | 17 | 14 |
| mehrere Domains (Measurement+Procedure) | 2 | 4 | 1 | — (Z03.1: 2 Ziele) |
| kein gültiges Standard-Ziel (deprecated Quelle) | 2 | 3 | 2 | — |
| **Summe** | **78** | **318** | 76 | **41** (39 von Einzelpaaren belegt) |

Randbefund: 307 Schlüssel laufen auf genau EIN gültiges Ziel, 8 auf zwei
(Z03.1 domänenübergreifend; Z47.0 und Z95.5 zwei Observation-Ziele — die breiteren).
Ziel-Vokabulare der 80 benutzten Kanten: 52 → SNOMED, 28 → OMOP Extension.
Der größte Hebel ist **nicht** Observation, sondern das Measurement-Ziel
`4085922 Infection screening` hinter **Z11 allein (91 Schlüssel = 28,6 % des CD-D4)**.

## 4. Vollständige Paarliste (Code | Version | Schlüssel | gültige(s) Standard-Ziel(e))

### 4.1 Observation (54 Paare, 172 Schlüssel)

| Code | V | n | gültiges Ziel (id, Name) |
|---|---|---:|---|
| Z92.2 | 37 | 19 | 1340204 History of event |
| Z74.1 | 37 | 15 | 42535090 Need for personal care assistance |
| Z74.0 | 37 | 14 | 42535090 Need for personal care assistance |
| Z95.0 | 37 | 12 | 1340204 History of event |
| Z95.81 | 37 | 12 | 1340204 History of event |
| Z92.1 | 37 | 11 | 1340204 History of event |
| Z86.7 | 37 | 9 | 1340204 History of event |
| Z92.6 | 37 | 6 | 1340204 History of event |
| Z92.4 | 37 | 5 | 1340204 History of event |
| Z87.8 | 37 | 4 | 1340204 History of event |
| Z99.2 | 37 | 4 | 4019967 Dependence on renal dialysis |
| O32.1 | 37 | 3 | 74698 Breech presentation |
| R29.6 | 37 | 3 | 4087528 Recurrent falls |
| Z47.0 | 37 | 3 | 1340204 History of event / 4307024 Follow-up encounter |
| Z98.8 | 37 | 3 | 444239 Postprocedural state finding |
| R26.3 | 37 | 2 | 4021489 Unable to move |
| Z35.8 | 37 | 2 | 45765728 Supervision of high risk pregnancy |
| Z51.5 | 37 | 2 | 4014023 Palliative care |
| Z53 | 37 | 2 | 4168192 Procedure not done |
| Z85.3 | 37 | 2 | 1340204 History of event |
| Z85.5 | 37 | 2 | 1340204 History of event |
| Z86.6 | 37 | 2 | 1340204 History of event |
| Z88.8 | 37 | 2 | 439224 Allergy to drug |
| Z95.2 | 37 | 2 | 42538119 Transplanted heart valve present |
| Z95.88 | 37 | 2 | 1340204 History of event |
| R39.1 | 37 | 1 | 4010658 Difficulty passing urine |
| R45.1 | 37 | 1 | 4168212 Restlessness and agitation |
| R54 | 37 | 1 | 4090207 Senile asthenia |
| R63.3 | 37 | 1 | 434750 Feeding difficulties and mismanagement |
| R96.0 | 37 | 1 | 441139 Instantaneous death |
| R99 | 37 | 1 | 441413 Death of unknown cause |
| Z08.2 | 37 | 1 | 4307024 Follow-up encounter |
| Z08.9 | 37 | 1 | 4307024 Follow-up encounter |
| Z22.3 | 37 | 1 | 4280828 Carrier of infectious organism |
| Z22.9 | 37 | 1 | 4280828 Carrier of infectious organism |
| Z51.83 | 37 | 1 | 4021166 Care regime |
| Z85.0 | 37 | 1 | 1340204 History of event |
| Z85.3 | 36 | 1 | 1340204 History of event |
| Z85.4 | 37 | 1 | 1340204 History of event |
| Z85.8 | 37 | 1 | 1340204 History of event |
| Z86.1 | 37 | 1 | 1340204 History of event |
| Z86.3 | 37 | 1 | 1340204 History of event |
| Z87.1 | 37 | 1 | 1340204 History of event |
| Z87.3 | 37 | 1 | 1340204 History of event |
| Z88.6 | 37 | 1 | 439224 Allergy to drug |
| Z92.8 | 37 | 1 | 1340204 History of event |
| Z93.3 | 37 | 1 | 4201390 Colostomy present |
| Z93.6 | 37 | 1 | 1340204 History of event |
| Z95.3 | 37 | 1 | 1340204 History of event |
| Z95.5 | 37 | 1 | 1340204 History of event / 42537730 Coronary artery graft present |
| Z96.0 | 37 | 1 | 1340204 History of event |
| Z96.64 | 37 | 1 | 4152780 Presence of orthopedic joint implant |
| Z97.8 | 37 | 1 | 1340204 History of event |
| Z98.2 | 37 | 1 | 1340204 History of event |

### 4.2 Procedure (17 Paare, 45 Schlüssel)

| Code | V | n | gültiges Ziel (id, Name) |
|---|---|---:|---|
| Z29.0 | 37 | 11 | 4222885 Isolation technique |
| Z45.20 | 37 | 6 | 4112122 Adjustment of implant |
| Z03.4 | 37 | 5 | 4062856 Examination for suspected cardiovascular disease |
| Z03.8 | 37 | 4 | 4064522 Medical examination for suspected condition |
| Z46.5 | 37 | 4 | 4047347 Fitting procedure |
| Z43.2 | 37 | 3 | 4017330 Attention to ileostomy |
| Z01.0 | 37 | 2 | 4263508 Ophthalmic examination and evaluation |
| Z00.4 | 37 | 1 | 4190990 Neurological mental status determination |
| Z03.3 | 37 | 1 | 4064522 Medical examination for suspected condition |
| Z03.5 | 37 | 1 | 4062856 Examination for suspected cardiovascular disease |
| Z30.2 | 37 | 1 | 45766058 Sterilization procedure |
| Z43.1 | 37 | 1 | 4125153 Attention to gastrostomy |
| Z43.3 | 37 | 1 | 42872876 Attention to colostomy |
| Z45.00 | 37 | 1 | 4032241 Analysis of electronic device used in cardiovascular system |
| Z45.01 | 37 | 1 | 4032241 Analysis of electronic device used in cardiovascular system |
| Z46.6 | 37 | 1 | 4047347 Fitting procedure |
| Z51.2 | 37 | 1 | 4273629 Chemotherapy |

### 4.3 Measurement (3 Paare, 94 Schlüssel)

| Code | V | n | gültiges Ziel (id, Name) |
|---|---|---:|---|
| Z11 | 37 | 91 | 4085922 Infection screening |
| Z13.6 | 37 | 2 | 4102739 Screening for cardiovascular system disease |
| Z12.8 | 37 | 1 | 4048727 Screening for malignant neoplastic disease |

### 4.4 Domänenmehrdeutig (2 Paare, 4 Schlüssel)

| Code | V | n | gültige Ziele |
|---|---|---:|---|
| Z03.1 | 37 | 3 | 4048727 Screening for malignant neoplastic disease (Measurement) / 4062771 Examination for suspected neoplasm (Procedure) |
| Z03.1 | 36 | 1 | wie oben |

### 4.5 Kein gültiges Ziel (2 Paare, 3 Schlüssel)

| Code | V | n | Befund |
|---|---|---:|---|
| E66.22 | 37 | 2 | Source 37082376 `invalid_reason = D` (deprecated); 1 `Maps to`-Kante, nicht routingfähig |
| E66.82 | 37 | 1 | Source 37082383 `invalid_reason = D`; 1 `Maps to`-Kante, nicht routingfähig |

## 5. Gruppenanalyse (Phase 3)

- **Observation-Gruppe (54 Paare/172 Schlüssel/53 Codes, 24 Ziele):**
  semantische Cluster — (a) *Vorgeschichts-Codes* Z85–Z98 → **ein** Ziel
  `1340204 History of event`: **28 Paare, 100 Schlüssel** (größter Fan-in;
  Spezifitätsverlust, siehe §6); (b) Betreuungs-/Hilfebedarf Z74.0/Z74.1 →
  `42535090` (29 Schlüssel); (c) Nachsorge Z08.x/Z47.0 → `4307024` (5);
  (d) Zustände (Dialyseabhängigkeit, Allergie, Trägerschaft, Implantat/Transplantat
  `present`); (e) R-/O-Befundcodes (14 Schlüssel) mit passenden Observation-Zielen.
  Keine fehlenden Vokabelbeziehungen; alle Ziele aktuell gültig.
- **Procedure-Gruppe (17/45/17, 14 Ziele):** Untersuchungs-/Überwachungs- und
  Versorgungsverfahren (Z03/Z01/Z00-Ziele, Z43.x Stoma-Versorgung, Z45.x
  Geräte-Adjustment, Z46.x Anpassung, Z29.0 Isolation, Z51.2 Chemotherapie).
  Keine Lücken.
- **Measurement-Gruppe (3/94/3, 3 Ziele):** ausschließlich Screening-Codes;
  Z11→`4085922 Infection screening` ist der Einzelpunkt mit dem größten Volumen der
  ganzen CD-D4-Liste. Die Screening-Semantik (Measurement statt Observation) ist ein
  Upstream-Entscheid des installierten Vokabulars, keine Bewertung dieses Dossiers.
- **Fachliche Mapping-Risiken (Messung, nicht Bewertung):**
  1. Fan-in-Flattening: 28 verschiedene Vorgeschichts-Codes → 1 Konzept
     (`1340204`, OMOP Extension, 100 Schlüssel) — Akzeptanz nur mit
     `*_source_value`-Erhalt der ICD-Codes, vgl. verworfene I10-Triade.
  2. `Z53` → `4168192 Procedure not done` (Negation!) dürfte in einer
     PROCEDURE_OCCURRENCE nicht als durchgeführte Prozedur lesbar werden — hier
     führt das Ziel ohnehin in Observation, aber die Zielwahl verdient
     fachliche Aufmerksamkeit.
  3. Zustands-Ziele (`… present`, `Dependence on …`) beschreiben einen Zustand am
     Diagnosedatum, nicht das Diagnoseereignis — Datumssemantik wäre
     Loader-Entwurfsthema (§7).
  4. Zwei-Ziel-Fälle (Z47.0, Z95.5) sind SAME-DOMAIN-Mehrdeutigkeiten — der
     Grundsatz „nie eines von mehreren Zielen wählen" gilt auch domain-seitig.

## 6. Bewertung (Phase 4)

| Frage | Antwort (2020-Umfang) |
|---|---|
|könnten in OBSERVATION? | 54 Paare / 172 Schlüssel (53 Codes) — breiteste Gruppe |
|könnten in PROCEDURE_OCCURRENCE? | 17 Paare / 45 Schlüssel (+ 4 Schlüssel Z03.1 je nach Zielwahl) |
|zusätzlich: MEASUREMENT? | 3 Paare / 94 Schlüssel — größtes Einzelvolumen (Z11 91) |
|kein gültiges Ziel? | E66.22/E66.82 (3 Schlüssel) — deprecated Sources, nur Vokabularwartung |
|fachliche Entscheidungen nötig? | Z03.1-Domainwahl; 1340204-Flattening-Akzeptanz; Z53-Lesart; E66-Behandlung; Öffnung jeder neuen Zieltabelle |

**Erforderliche Freigaben (nichts davon erteilt, nichts aus CONDITION ableitbar):**

1. Scope-Entscheidung je neuer Zieltabelle (OBSERVATION, MEASUREMENT,
   PROCEDURE_OCCURRENCE stehen nicht auf der 6-Tabellen-Roadmap).
2. Eigenes Regeldossier je Tabelle (Typ-Concept, Id-Vergabe, Dedup-Analog zu
   CD-D13, Datumssemantik, Eltern-Gates). CD-Freigaben — einschließlich
   CD-D1…CD-D13 — gelten ausdrücklich NICHT für andere Domains.
3. Fachliche Zielannahme je Paar/Domäne (analog §17.6-Muster, namentlich),
   insbesondere das 1340204-Sammelziel (History-of-event-Flattening) und Z53.
4. Vokabularwartungsfall E66.22/E66.82 (deprecated Source; heutiges Ersatz-Ziel ist
   nicht gemessen und nicht bewertet).
5. Entscheidung, ob Z03.1 je Version unterschiedliche Domänenziele tragen darf.

## 7. Empfehlung: möglicher OBSERVATION-Loader (nur Analyse, nicht implementiert)

**Nachtrag 30.12.2026:** Diese Sektion ist durch die Entscheidung Option A (§8)
als **unbeamtet archiviert**; die Analyse bleibt als Evidenz für eine spätere,
erneut zu entscheidende Öffnung erhalten.

- **Potenzial (2020-Umfang, falls Owner OBSERVATION öffnet):** 172 Schlüssel
  Observations-Routing (54,1 % des CD-D4) + optional MEASUREMENT 94 und PROCEDURE
  45 als eigene Entscheidungen. Kohortenweit (ganze Patienten) maßen die
  Qualitätsdossiers 1.629 CD-D4-Klassifizierungszeilen — dasselbe Bild,
  Z-Block-dominant.
- **Empfohlene Reihenfolge:** MEASUREMENT zuerst prüfen (3 Codes, 94 Schlüssel,
  96,8 % des Volumens an Z11/Z13.6/Z12.8 hängend — kleinster Regelraum, größter
  Effekt), dann OBSERVATION (breiteste Code-Basis, aber Fan-in-Risiko), dann
  PROCEDURE. Eine „Routing-Pipeline" für alle drei Domains auf einmal wäre ein
  zu großer Freigabe-Raum.
- **Guard-Architektur (Muster spiegeln, nicht kopieren):** Dry-run default,
  Single-Record-Schreibpfad mit namentlicher Einzelautorisation, kein Bulk,
  kein UPDATE/DELETE/MERGE, Target-Id-Kollision als Konflikt, Aggregat-Logs;
  neu zu klären: Id-Herkunft (eine `falldiagnosenid` darf nicht wie CD-D10 die
  CONDITION-Id sein, wenn dieselbe Zeile zusätzlich eine Observation wird),
  `observation_type_concept_id`-Freigabe (existiert nicht — nicht aus 32020
  ableitbar), Datumsfeld und Vererbung der Falldatenfenster-Regel (CD-D3-Analog),
  Dedup zwischen MEASUREMENT/OBSERVATION-Zwillingen.
- **Ausdrücklich offen:** die Titel-/Versionslogik (CD-D6) wurde für
  Nicht-Condition-Ziele nie gemessen; ob eine Vorgeschichtsbeobachtung an
  ICD-Versionstitel zu hängen ist, ist eigene Fachfrage, nicht übertragbar.
- **Kein Code, kein Runner, kein Registry-Eintrag** aus diesem Dossier
  (Owner-Anweisung: erst analysieren).

## 8. Entscheidung des Inhabers: Option A (30.12.2026)

Am 30.12.2026 im Session-Auftrag mitgeteilt und hier dokumentiert (analog der
Entscheidungsaufzeichnungen vom 29.12.2026; diese Aufzeichnung ist keine
fachliche Freigabe und verändert keine Registry, kein Mapping und kein
Signaturfeld):

**Option A — Z-Codes mit Standard-Zielen außerhalb der Condition-Domäne werden
vorerst nicht in zusätzliche OMOP-Tabellen geladen.**

1. Die CONDITION_OCCURRENCE-Pipeline bleibt unverändert.
2. Die CD-D4-Regel bleibt vollständig bestehen.
3. Es werden keine Loader für OBSERVATION, MEASUREMENT oder
   PROCEDURE_OCCURRENCE erstellt; ein Loader darf auch nicht aus den
   CONDITION-Freigaben abgeleitet werden.
4. Gemessen und festgehalten (2020-Umfang, Schlüsselgranularität):

   | Kennzahl | Wert |
   |---|---:|
   | CD-D4-ausgeschlossene Case-Diagnosen | 318 |
   | mit gültigem Standard-Ziel außerhalb Condition | 315 |
   | ohne gültiges Standard-Ziel (E66.22/E66.82) | 3 |
   | Observation-Kandidaten | 172 |
   | Measurement-Kandidaten | 94 |
   | Procedure-Kandidaten | 45 |
   | domänenmehrdeutig (Z03.1) | 4 |

5. Alle 318 Datensätze bleiben regelkonform `excluded` — unverändert,
   nachvollziehbar über `_dq_reason = excluded_cd_d4_no_valid_condition_concept`
   und dieses Dossier.
6. Die zusätzlichen OMOP-Domains sind damit als **mögliche zukünftige
   Erweiterung** beschrieben, nicht als anstehende Arbeit: eine Öffnung wäre eine
   neue Scope-Entscheidung je Zieltabelle mit eigenem, namentlich zu signierendem
   Regeldossier (§6); die Zahlen dieses Dossiers bleiben dafür die Messgrundlage.

## 9. Nicht-Aussagen

- Kein Ergebnis ist eine Freigabe oder ein Freigabevorschlag; kein Signatur-,
  Prüfer- oder Datumsfeld wurde gesetzt; Registry/Mappings unverändert.
- Domain-Zugehörigkeiten sind installierte Vokabelfakten (`Maps to` des ICD10GM
  2026 gegen SNOMED/OMOP Extension), keine klinische Empfehlung; „könnte in
  OBSERVATION" heißt: das installierte Vokabular weist dorthin, nicht dass es
  fachlich hinzöge.
- 2020-Kohorten-Zahlen sind nicht populationsrepräsentativ; die
  Kohorten-größenordnung (1.629 CD-D4-Zeilen) ist Tendenzsignal.
- CD-D4, CD-D5, CD-D6a, Titel-Gate und Versionssperren bleiben gültig und
  unverändert; dieses Dossier verschiebt keine CONDITION-Zeile.

## 10. Anhang: Artefakte

- Digests: `%TEMP%\opencode\z_code_domain_routing.json` (Paare, Targets, Staaten),
  `z_code_domain_details.json` (Gruppen, Fan-in, Concept-Namen).
- Treiber: `probe_zcode_domain.py`, `probe_zcode_details.py` (Temp-Verzeichnis,
  kein Repo-Skript); Basis-Paare: `condition_coverage_2020.json` (`gap_pairs_cd_d4`).
- Gelesen: `dev_omop.concept`, `dev_omop.concept_relationship` über die
  Lese-Schreibschutz-Verbindung der Engine; keine Schreiboperation, keine
  Patiententabelle angefasst.
