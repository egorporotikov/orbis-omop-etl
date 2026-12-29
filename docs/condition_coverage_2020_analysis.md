# Condition-Coverage 2020: Ursachenanalyse der 425 nicht geladenen Case-Diagnosen

Stand: 29.12.2026 (sechsundfünfzigster Schritt). Folgedossier zu
`docs/docker_100_patients_2020_report.md` §6/§9. Reine Read-only-Analyse: keine
Registry-/Mapping-/Dossier-Änderung, keine Freigabe, keine Commits aus der Analyse.

## 1. Umfang, Grundlage, Methode

- **Kohorte:** identisch zum 100-Patienten-2020-Integrationstest
  (`test_meta.test_cohort`, kleinste `person_id` mit ≥ 1 abgeschlossenen 2020-Fall).
- **Nenner (Jahresumfang):** Case-Diagnosen (`falldiagnosenid`) aus abgeschlossenen
  Fällen (`falltyp = 2`) mit Entlassung 2020, deren Elternbesuch tatsächlich geladen
  ist — also lid-11-Fälle. Das sind **1.355** Case-Diagnosen; geladen sind **930**
  (68,6 %). Beide Zahlen wurden unabhängig gegeneinander geprüft: SQL-Zählung gegen
  `dev_omop` und Schlüssel-Zählung des produktiven Analyse-Motors stimmen exakt
  überein (1.355 / 930).
- **Granularität:** eine Zeile = eine Case-Diagnose (Schlüssel), nicht
  Klassifizierungszeile. 1.355 Schlüssel verteilen sich auf 2.588
  Dedup-Entscheidungszeilen; 1.233 davon sind Grandfathering-Überhangszeilen
  bereits geladener Gruppen (§ 3.4).
- **Motor:** ausschließlich Produktionsfunktionen —
  `run_condition_mapping_quality_analysis._patient_pass`,
  `run_condition_dedup_and_validate`, `pending_cause_key`,
  `transform_condition_occurrence`, `ApprovedConditionRules.from_config` —; die
  Simulations-Variante war eine **In-Memory-Kopie** der Registry-Konfiguration,
  die Datei blieb unverändert und ungelesen-write.
- **Umgebung:** der Owner hatte den Test-Container `omop-etl-2020-test-pg` am
  29.12.2026 bewusst gelöscht. Die Umgebung wurde **identisch neu gebaut** (gleicher
  Name, Loopback `127.0.0.1:55434`, gleiche DB, gleiche Kohorten-IDs, gleiches
  Kopfdreieck, kein Volume) und zählergleich verifiziert: Vokabular/Kataloge
  (concept 27.338, edges 38.148, care_site 9.840, 92 Constraints), Kohorten-Footprint
  (2.124 Fälle, 7.976 Aufenthalte, 8.560 Diagnosezeilen, 18.060 Klassifizierungs-
  zeilen) und Neu-Ladung **100× committed → 100/747/2.902/4.092** — alle Werte gleich
  wie vor dem Löschen. Datalake und echtes `dev_omop` blieben unbeteiligt.

## 2. Kernergebnis: die exakte Aufteilung der 425

| Zustand | Case-Diagnosen | Anteil an 425 | Erstgrund (Regel) |
|---|---:|---:|---|
| geladen (`already_in_target`, grandfathered) | 930 | — | — |
| **pending** | **102** | 24,0 % | CD-D5: 54, CD-D6a: 48 |
| **excluded** | **323** | 76,0 % | CD-D4: 318, CD-D3: 5 |
| rejected | 0 | — | — |
| **Summe** | **1.355** | 100 % | Konsistenz 930+102+323 = 1.355 |

Weitere Regeln im Jahresumfang, alle gemessen **null** Verlust:

- **CD-D8 (Elternbesuch fehlt):** 0 — im Jahresumfang per Definition ausgeschlossen,
  der Elternbesuch jedes Nenner-Falls ist geladen (158/158 Besuche).
- **CD-D13 (Dedup):** 0 Verlust auf Case-Diagnose-Stufe. Die 1.233
  Grandfathering-Überhangszeilen gehören vollständig zu bereits geladenen Gruppen;
  Supersession-Zeilen sind keine Entscheidungszeilen; Konflikte
  (`conflicting_codes`) und Auflösungs-Lücken treten nicht auf
  (`key_primary_resolution_gaps = 0`).
- **Versions-Gate (CD-D6):** 0 — der 2020-Umfang liegt vollständig in den
  bestätigten Versionen 37 und 36.

**Pending ≠ excluded:** pending (102) sind Zeilen, die durch Review oder
Vocabulary-Arbeit freigebbar *werden könnten*; excluded (323) sind regelentschieden
(CD-D4: kein gültiges Standard-Ziel; CD-D3: Datum außerhalb des Fallfensters) und
für die das Regelwerk das Laden dauerhaft verbietet.

## 3. Mapping-Abdeckung getrennt von Lade-Abdeckung

| Kennzahl | Wert | Anteil an 1.355 |
|---|---:|---:|
| Lade-Abdeckung (im Ziel) | 930 | 68,6 % |
| Mapping-Abdeckung (Concept aufgelöst, Schlüssel) | 935 | 69,0 % |
| strukturell nicht abbildbar (CD-D4) | 318 | 23,5 % |
| echtes Mapping-Gap (pending CD-D5/CD-D6a) | 102 | 7,5 % |
| Concept OK, aber Datum blockiert (CD-D3) | 5 | 0,4 % |

Die Differenz Mapping (935) gegen Last (930) ist exakt die CD-D3-Gruppe: Concept
vorhanden, Startdatum außerhalb des Fallfensters, Imputation verboten. Der
maßgebliche Rest ist also **code-seitig**: 318 Schlüssel haben kein gültiges
Standard-Ziel im installierten Vocabulary, 102 bleiben an Mehrdeutigkeits- oder
Titel-Gate liegen.

## 4. Fachlich/regeltechnisch ausgeschlossene Diagnosen (CD-D4: 318)

Profil: **301 von 318 Zeilen (94,7 %) sind Z-Codes** („Einflüsse auf den
Gesundheitszustand“), 17 Zeilen sind E66/R-Code-Streuungen; ausschließlich
Versionen 37/36. Ursache ist nicht das Mapping-Registry, sondern das installierte
Vocabulary: `Maps to`-Ziele dieser Codes sind ungültig/deprecated oder liegen
außerhalb der Condition-Domain; CD-D4 ist loader-seitig erzwungen und durch keine
Freigabe deaktivierbar. Vollständige Paarliste (Code | Version | Schlüssel):

| Code | V | n | Code | V | n | Code | V | n |
|---|---|---:|---|---|---:|---|---|---:|
| Z11 | 37 | 91 | Z92.2 | 37 | 19 | Z74.1 | 37 | 15 |
| Z74.0 | 37 | 14 | Z95.0 | 37 | 12 | Z95.81 | 37 | 12 |
| Z29.0 | 37 | 11 | Z92.1 | 37 | 11 | Z86.7 | 37 | 9 |
| Z45.20 | 37 | 6 | Z92.6 | 37 | 6 | Z03.4 | 37 | 5 |
| Z92.4 | 37 | 5 | Z03.8 | 37 | 4 | Z46.5 | 37 | 4 |
| Z87.8 | 37 | 4 | Z99.2 | 37 | 4 | O32.1 | 37 | 3 |
| R29.6 | 37 | 3 | Z03.1 | 37 | 3 | Z43.2 | 37 | 3 |
| Z47.0 | 37 | 3 | Z98.8 | 37 | 3 | E66.22 | 37 | 2 |
| R26.3 | 37 | 2 | Z01.0 | 37 | 2 | Z13.6 | 37 | 2 |
| Z35.8 | 37 | 2 | Z51.5 | 37 | 2 | Z53 | 37 | 2 |
| Z85.3 | 37 | 2 | Z85.5 | 37 | 2 | Z86.6 | 37 | 2 |
| Z88.8 | 37 | 2 | Z95.2 | 37 | 2 | Z95.88 | 37 | 2 |
| E66.82 | 37 | 1 | R39.1 | 37 | 1 | R45.1 | 37 | 1 |
| R54 | 37 | 1 | R63.3 | 37 | 1 | R96.0 | 37 | 1 |
| R99 | 37 | 1 | Z00.4 | 37 | 1 | Z03.1 | 36 | 1 |
| Z03.3 | 37 | 1 | Z03.5 | 37 | 1 | Z08.2 | 37 | 1 |
| Z08.9 | 37 | 1 | Z12.8 | 37 | 1 | Z22.3 | 37 | 1 |
| Z22.9 | 37 | 1 | Z30.2 | 37 | 1 | Z43.1 | 37 | 1 |
| Z43.3 | 37 | 1 | Z45.00 | 37 | 1 | Z45.01 | 37 | 1 |
| Z46.6 | 37 | 1 | Z51.2 | 37 | 1 | Z51.83 | 37 | 1 |
| Z85.0 | 37 | 1 | Z85.3 | 36 | 1 | Z85.4 | 37 | 1 |
| Z85.8 | 37 | 1 | Z86.1 | 37 | 1 | Z86.3 | 37 | 1 |
| Z87.1 | 37 | 1 | Z87.3 | 37 | 1 | Z88.6 | 37 | 1 |
| Z92.8 | 37 | 1 | Z93.3 | 37 | 1 | Z93.6 | 37 | 1 |
| Z95.3 | 37 | 1 | Z95.5 | 37 | 1 | Z96.0 | 37 | 1 |
| Z96.64 | 37 | 1 | Z97.8 | 37 | 1 | Z98.2 | 37 | 1 |

(CD-D3, Rest der ausgeschlossenen Gruppe: 5 Schlüssel mit Concept, deren
Diagnosedatum außerhalb des Fallfensters liegt — keine Paarliste nötig, kein
Verbesserungspotenzial ohne Regelbruch.)

## 5. Mapping-Gap-Paare der 102 pendings (CD-D5: 54, CD-D6a: 48)

Alle 44 involved Paare liegen in Version 37. Sechs klinische Cluster fassen ≈73 %
der Zeilen: Sekundär-/Sekundar_neoplasmen C77/C78/C79 (34), J44/J45 COPD-Kette
(13), J96 respiratorische Insuffizienz (11), E10/E11 Diabetes mit Komplikation
(7), T81/T82 Geräte-/Implantatkomplikationen (5), M51.1 Bandscheibenschaden (4);
Rest 28 Zeilen Einzelcodes. Vollständige Paarliste (Code | Version | Schlüssel):

| Code | V | n | Code | V | n | Code | V | n |
|---|---|---:|---|---|---:|---|---|---:|
| C78.7 | 37 | 11 | J96.00 | 37 | 9 | C77.2 | 37 | 5 |
| C79.5 | 37 | 5 | C77.0 | 37 | 4 | E11.72 | 37 | 4 |
| J44.89 | 37 | 4 | M51.1 | 37 | 4 | T82.7 | 37 | 4 |
| C78.0 | 37 | 3 | C79.3 | 37 | 3 | G83.6 | 37 | 3 |
| J44.09 | 37 | 3 | S02.4 | 37 | 3 | A49.8 | 37 | 2 |
| C43.5 | 37 | 2 | C78.6 | 37 | 2 | J44.99 | 37 | 2 |
| J96.10 | 37 | 2 | L89.14 | 37 | 2 | R53 | 37 | 2 |
| B34.2 | 37 | 1 | C44.5 | 37 | 1 | C79.2 | 37 | 1 |
| E10.41 | 37 | 1 | E11.20 | 37 | 1 | E11.40 | 37 | 1 |
| E73.8 | 37 | 1 | E78.8 | 37 | 1 | H26.8 | 37 | 1 |
| I21.4 | 37 | 1 | I26.0 | 37 | 1 | I27.0 | 37 | 1 |
| I77.8 | 37 | 1 | J44.10 | 37 | 1 | J44.19 | 37 | 1 |
| J44.82 | 37 | 1 | J45.9 | 37 | 1 | L89.15 | 37 | 1 |
| M10.07 | 37 | 1 | N30.8 | 37 | 1 | O32.8 | 37 | 1 |
| T81.0 | 37 | 1 | Z90.3 | 37 | 1 | | | |

Die Aufteilung CD-D5 gegen CD-D6a ist pro Paar nicht extra ausgewiesen; sie folgt
pro Schlüssel dem Erstgrund des Validators (`pending_cause_key`): 54×
`no_matching_concept_pending_review_cd_d5` (kein oder mehrere Ziel-Kandidaten —
der Motor nennt nie ein Ziel), 48×
`code_changed_or_removed_vs_reference_cd_d6a` (Titel gegenüber Referenz-Katalog 43
geändert/entfernt/nicht gemessen — Gate pflichtmäßig, Fail-closed). M51.1
erscheint hier erneut (zuerst im 50er-Prüfdossier als v43-Einzelgate); jetzt mit
Historie-Version 37.

## 6. Simulation von Verbesserungen (nur Produktionsfunktionen)

Variante (ausschließlich In-Memory-Konfigurationskopie): Versionsblock
`confirmed = confirmed ∪ pending` — also ids 10, 20 und 23 global bestätigt — und
Paar-Bestätigungsblock leer (die vier signierten §17.6-Paare sind in der globalen
Bestätigung enthalten). Danach identischer Transform-/Dedup-/Validierungspfad.

- **Jahresumfang 2020: +0** load_ready/geladene Zeilen.
- **Ganze Patienten (alle Jahre): +0** neue load_ready.
- Kontext: 50er-Kohorte und v23-Paketmaß (66-Paare) maßen +76…+84 load_ready —
  dort war die Versions-Gate der primäre Blocker. In dieser 2020-Kohorte liegen
  alle 1.355 Schlüssel in bestätigten Versionen; die 82 Zeilen mit ausstehender
  Versionsbestätigung der ganzen Kohorte liegen außerhalb und scheitern zusätzlich
  an anderen Gates. **Die Versionssperre ist für diesen Umfang wirkungslos.**
- Baseline war bereits erschöpft: `load_ready = 0` vor jeder Simulation — alles
  ohne neue Freigabe Ladbare ist bereits geladen. Jede Verbesserung muss an einem
  Gate selbst ansetzen; keine Freigabe-Kombination der bestehenden Registry
  erhöht diese Kohorte ohne inhaltliche (Vocabulary-/Titel-/Paar-)Entscheidung.

## 7. Priorisierte Verbesserungsoptionen (kein Votum, keine Freigabe)

| P | Hebel | Potenzial (2020-Umfang) | Bedingung |
|---|---|---:|---|
| 1 | CD-D4/Vocabulary: `Maps to`-Ziele der Z-Block-Codes (invalid/out-of-domain) | bis 318 | Vocabulary-/Crosswalk-Entscheidung (Vokabularwartung), fachliche Z-Code-Behandlung; CD-D4 selbst ist nicht abschaltbar |
| 2 | CD-D5: per-Paar-Feststellung wie §17.6-Muster (nur wo genau ein gültiges Standard-Ziel existiert) | ≤ 54 | namentliche, umfanggebundene Einzelbestätigungen durch den Owner; Der-Motor-darf-nie-zwischen-Zielen-wählen bleibt |
| 3 | CD-D6a: Titel-Drift ggü. Katalog 43 (COPD-/Diabetes-/Geräte-Cluster) | ≤ 48 | Upstream-Titel-/Crosswalk-Pflege; Gate bleibt pflichtmäßig (50er-Messung: Paar-Signaturen allein loesen 0 von 89) |
| 4 | CD-D3: Datums-Imputation | 0 | Regel verbietet Imputation — bewusst kein Hebel |
| 5 | Versionsblöcke 10/20/23 (D1) | 0 (hier) | für 2020-Kohorten irrelevant; bleibt nur für 2006-/Vor-GM-Bestände relevant |

## 8. Vergleich mit der 50-Patienten-Kohorte

| Profil | 50er-Kohorte (ganze Patienten) | 2020-Jahresumfang (hier) |
|---|---|---|
| CD-D8 Eltern fehlt | 1.732 von 2.020 pending (85,7 %) | 0 |
| Versions-Gate primär | dominant (v23-Paket +76…+84) | 0 (Simulation +0/+0) |
| CD-D13 | Grandfathering/Supersession groß, 0 Konflikte | 0 Verlust auf Schlüsselstufe |
| Restprofile | Eltern-/Versions-Lücke | CD-D4 318, CD-D5 54, CD-D6a 48, CD-D3 5 |

Der Vergleich zeigt den Perspektivwechsel: die im 50er-Dossier adressierten Hebel
(Eltern-Promotion 1.067 simuliert, v23-Paket) wirken im 2020-Jahresumfang **nicht**
— dort sind Eltern und Versionen bereits gelöst. Was bleibt, ist rein
code-seitige Quality: 420 der 425 (98,8 %) hängen an CD-D4/CD-D5/CD-D6a.

## 9. Nicht-Aussagen und Grenzen

- Keine Freigabe, kein Freigabevorschlag, kein Signatur- oder Prüferfeld wurde
  gesetzt oder verändert; Registry, Dossiers und Mappings sind unverändert.
- Die Paarlisten sind Messergebnisse (Häufigkeiten), keine Entscheidungsgrundlage
  und schon gar keine Bestätigung, dass ein Ziel existiert oder wählbar wäre.
- Cluster-Zuordnungen (C7x, J4x, …) sind Buchstaben-Gruppen der ICD-Systematik,
  keine klinische Bewertung.
- Kohorte = kleinste Personen-IDs (Langzeitakten-lastig), nicht repräsentativ;
  die 68,6 % sind eine Kohorten-Kennzahl, keine Populations-Last-Quote.
- CD-D4-Ursachen-Diagnose („Ziele invalid/out-of-domain“) folgt dem produktiven
  Resolver-Status der Zeilen, nicht einer Vocabulary-Recherche.

## 10. Anhang: Artefakte und Reproduktion

- Digest: `%TEMP%\opencode\condition_coverage_2020.json` (Aggregat + vollständige
  Paarlisten); Treiber `probe_2020_annual_causes.py` (Temp-Verzeichnis, kein
  Repo-Skript); Umgebungs-Variablen steuern die Runner auf den Testknoten
  (`DB_*`, `SOURCE_SCHEMA`, `TARGET_SCHEMA` wie im 100er-Test).
- Regression: nur Docs geändert, Testsuite unverändert (820 passed, 15 skipped am
  29.12.2026). Repo-Stand: dieses Dossier + Fortschrittseintrag + §10-Nachtrag des
  100er-Berichts; keine Commits aus der Analyse.
