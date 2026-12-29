# CONDITION_MAPPING_QUALITY — Diagnose der 2020 Pending-Diagnosen (50-Patienten-Kohorte)

Stand 28.12.2026. Ausschließlich read-only erstellt (`run_condition_mapping_quality_analysis.py`,
`--limit 50`, Exit 0); keine Daten geändert, keine Mapping-Entscheidung getroffen, kein Approval
verändert. Aggregatbericht: keine Patienten-IDs, keine Zeilenwerte. ICD-Code + Katalogversion
erscheinen ausschließlich als aggregierte Häufigkeitszeilen ohne Patientenbezug (ausdrückliche
Anweisung des Eigentümers für dieses Dossier).

## 1. Methode

Derselbe, UNVERÄNDERTE Produktionspfad wie im Read-only-Benchmark (`run_multi_patient_omop_
benchmark.py`, Kohorte identisch: dieselbe determinische Auswahl, 50 Patienten): Approval-Gate,
Resolver/Title-Gate, CD-D13, Validator. Klassifikations-Grundlage ist der `_dq_reason` des
Validators — die EINE Ground-Truth je Zeile (das ERSTE Gate, das die Zeile gestoppt hat; die
CD-D8-Parentprüfung läuft zuletzt). Promotion-Simulation: reale
`_rebase_case_target_flags` + reale Transform/CD-D13/Validator-Kette gegen eine rein
hypothetische Ziel-Sicht; es wird nichts geschrieben.

## 2. Kohorten-Reconciliation (fail-close, alle Prüfungen bestanden)

| Größe | Wert |
|---|---|
| Patienten | 50, Stage-Fehler 0 |
| PERSON bereits in Ziel | 50/50 |
| VISIT_OCCURRENCE load_ready (hypothetische Eltern) | 191 |
| VISIT_OCCURRENCE bereits in Ziel (Kohorte) | 0 |
| CONDITION pending / excluded / load_ready / invalid | 2020 / 3651 / 0 / 0 |
| Zähler-Drift gegen Dry-Run-Report (patientenweise nachgerechnet) | 0 |
| Partitionssumme der Pending-Ursachen = Pending-Total | ja (assertiert) |

## 3. Primäre Pending-Ursachen (disjunkte Partition, Summe = 2020)

| Ursache (erzwingendes Gate) | Zeilen | Anteil |
|---|---:|---:|
| `parent_visit_absent_cd_d8` (Elternbesuch fehlt in `dev_omop.visit_occurrence`) | 1732 | 85,7 % |
| `no_matching_concept_pending_review_cd_d5` (kein eindeutiges Standard-Ziel) | 199 | 9,9 % |
| `code_changed_or_removed_vs_reference_cd_d6a` (Title-Gate hält historischen Code) | 89 | 4,4 % |
| alle übrigen (Approval-Gate, Dedup-Konflikt, Datums-Guards, Person) | 0 | 0 % |

Die Pending-Zeilen sind also überwiegend KEIN Mapping-Problem: 1732 Zeilen haben ein
valide aufgelöstes, title-geprüftes Konzept (`unique_standard_condition_target_applied`) und
warten ausschließlich auf ihren Elternbesuch.

## 4. Wo die 1732 fehlenden Eltern wirklich sind (disjunkt)

| Zustand des Elternbesuchs | Zeilen |
|---|---:|
| Visit desselben Laufs ist `load_ready` (würde beim Laden derselbe Transaktion vorangehen) | 1067 |
| Fall abgeschlossen (`falltyp = 2`), aber Visit ohne freigegebene Klassifikation (lid nicht 11/1) | 81 |
| Fall außerhalb des abgeschlossenen Scopes (`falltyp ≠ 2`) | 584 |
| bereits in Ziel / kein Fall | 0 / 0 |

Damit zerfällt das CD-D8-Hauptproblem exakt in: **1067 Zeilen (52,8 % aller Pending)
promotionfähig durch den regulären, bereits existierenden Write-Pfad** (`run_single_patient_omop_load.py`
befriedigt Eltern in eigener Transaktion — Parent-Promotion ist dort implementiert und guard-
getestet), und **665 Zeilen (32,9 %)**, die eine neue VISIT_OCCURRENCE-Scope-Entscheidung des
Eigentümers benötigen (81 unklassifizierte abgeschlossene Fälle, 584 Nicht-Vollfälle).

## 5. Parent-first-Promotion-Simulation (In-Memory-Was-wäre-wenn)

Hypothetische Ziel-Sicht = reale Ziel-IDs ∪ die 191 Visit-IDs dieses Laufs; alle anderen Gates
unverändert. Ergebnis:

| Bucket | vorher | simuliert |
|---|---:|---:|
| load_ready | 0 | 1067 |
| pending | 2020 | 953 (= 665 weiterhin Parent-absent + 199 CD-D5 + 89 Title-Gate) |
| excluded / invalid | 3651 / 0 | 3651 / 0 (unverändert, CD-D13-Gruppenbild gleich) |

Die simulierten 1067 Promotionen schließen zahlenmäßig exakt mit dem Parent-Split aus §4
(1067 + 665 = 1732). Das ist ein Belastbarkeitstest des Pfads, KEINE Ladeauthorization: jede
Einzelzeichnung braucht weiterhin ihre eigene named authorization bzw. läuft nur über den
patientenweisen Transaktionspfad.

## 6. Die echten Mapping-Gaps (nur die 288 Nicht-Parent-Pending)

Alle 288 CD-D5-/Title-Gate-Zeilen haben zusätzlich einen fehlenden Elternbesuch
(`additional_parent_absence_also_applies = 288`) — sie würden also auch nach vollständiger
Visit-Beseitigung pending bleiben. Aufschlüsselung der 288 (Sekundärzustände, überschneiden
sich mit §3 und sind NICHT additiv):

| Zustand | Zeilen |
|---|---:|
| Katalogversion noch nicht bestätigt (`catalog_version_pending_confirmation`, i.w. Version 23/10/20) | 134 |
| eindeutiges, bestätigtes Version + Code-Titel geändert/entfernen (Title-Gate hält) | 89 |
| darunter: mehrdeutiges Standard-Ziel (`ambiguous_standard_target`) | 67 |
| Maps-to-Beziehung fehlt (`maps_to_relationship_missing`) | 4 |
| Code fehlt im Wörterbuch (`code_absent_from_vocabulary`) | 2 |

Aggregierte Gap-Häufigkeiten (Code, Version, Ursache), Top 25 von 203 verschiedenen Paaren / 147
verschiedenen Codes — ohne Patientenbezug, keine Freigabeaussage:

| Code | Version | Zeilen | Ursache |
|---|---:|---:|---|
| E11.90 | 26 | 8 | Title-Gate |
| E66.0 | 23 | 4 | CD-D5 (Version 23 pending) |
| I10.90 | 23 | 4 | CD-D5 (Version 23 pending) |
| S02.4 | 39 | 4 | Title-Gate |
| H40.1 | 25 | 3 | Title-Gate |
| R47.0, R15, R32, D62, E78.5, E86, R04.0 | 23 | 3 bzw. 3 | CD-D5 (Version 23 pending) |
| E11.90 | 24/25/29 | 3+3+3 | Title-Gate |
| S02.4 | 37/40 | 3+3 | Title-Gate |
| J45.0 | 39 | 3 | Title-Gate |
| M51.1 | 43 | 3 | CD-D5 (aktuelle Version!) |
| E11.73 | 27 | 3 | CD-D5 |

Beachtenswert: `M51.1` hängt in Version 43 — nicht Version 23 — und ist damit unabhängig von
einer Versionsfreigabe ein echter vocabulärer Gap; die Version-23-Cluster (E66.0, I10.90, R*, …)
sind dagegen deckungsgleich mit der offenen Eigentümersache „Katalogversion 23".

## 7. Excluded-Audit (3651 Zeilen, Validator-Sicht)

| Grund | Zeilen | Bewertung |
|---|---:|---|
| `superseded_by_cd_d13_group_selection` | 2779 | Design: Gruppenpriorität 5>4>2,_latest, ID-Kleinheit; 185 vollständig stornierte Gruppen erhalten bewusst KEINE Entscheidung |
| `excluded_cd_d4_no_valid_condition_concept` | 397 | Fachlich ausgeschlossen (u.a. Wrong-Domain-Ziele) |
| `parent_visit_absent_cd_d8` (bereits ausgeschlossene Duplikat-Zeilen) | 330 | Folge der Gruppenauswahl, kein eigener Grund |
| `no_matching_concept_pending_review_cd_d5` | 85 | wie §6, aber ausgeschlossen-Zweig |
| Title-Gate | 26 | wie §6 |
| CD-D3 Startdatum außerhalb Fallfenster | 34 | Datenguard |

CD-D13-Audit gegen die signierte Gruppensemantik (`apply_cd_d13_selection`): 5671 Kandidaten,
**Verletzungen 0** — keine Mehrfachauswahl, keine Entscheidungslücke, kein Grandfathering ohne
Ziel-IDs, 0 Konflikt-Gruppen. Die frühere Meldung „185 Gruppen ohne Auswahl" war vollständig
stornierten Gruppen geschuldet (produktionsseitig korrekt entscheidungsfrei) und ist als
`groups_skipped_no_active_rows = 185` separiert.

## 8. Prioritäten (Empfehlungen — beschließen kann nur der Eigentümer)

- **P1 — kein Mapping nötig:** 1067 Pending (52,8 %) lösen sich durch den bestehenden,
  patientenweisen Parent-first-Write-Pfad; er braucht nur.named authorization je Patient und
  bleibt der einzige Weg. Keine Tabellen- oder Mapping-Änderung erforderlich.
- **P2 — VISIT_OCCURRENCE-Scope:** 665 Pending (32,9 %) hängen an 81 unklassifizierten
  abgeschlossenen Fällen und 584 Nicht-Vollfällen. Benötigt eine separate, begründete
  Scope-/Concept-Entscheidung (analog zum bestehenden lid-Freigabeprozess), nicht nachholbar
  durch Textähnlichkeit.
- **P3 — Katalogversion 23 (und 10/20):** 134 Pending-Zeilen, klarer Cluster in §6; wäre durch
  eine neue named Versionsbestätigung (§17-Muster) heilbar, einzeln title-geprüft.
- **P4 — echte Vokabular-Lücken:** 67 mehrdeutige Codes, 4 Maps-to-fehlend, 2 Code-fehlend —
  davon unabhängig von Versionen (Beispiel `M51.1` in 43). Kandidaten für eine
  Einzelbegutachtung-Dossier; bis dahin bleibt CD-D5 = `concept_id` 0/PENDING_REVIEW.
- **P5 — Titel-Gate-Historie (89 Pending + 26 Excluded):** die Halte sind working-as-signed;
  eine Befreiung wäre eine neue Einzelentscheidung je (Code, Version)-Paar, niemals pauschal.

## 9. Was dieses Dossier NICHT tut

Keine Approval-Datei oder Dossiersignatur geändert; kein `concept_id` gesetzt; keine
Versionsfreigabe erteilt; keine load_ready-Zeilen erzeugt (die 1067 sind Simulationsgrößen);
kein Schreiben gegen `dev_omop` oder `orbis`. Abdeckungszahlen und Coverage-Quoten sind keine
Approvals.

## 10. Reproduktion

```powershell
python run_condition_mapping_quality_analysis.py --limit 50 --json-out <pfad>.json
# Exit 0 nur bei: Partitionssumme == Pending, 0 CD-D13-Audit-Verletzungen, 0 Recompute-Drift.
# Aggregat-Log, ~25 min; Offline-Guard: tests/test_condition_mapping_quality_analysis.py (17).
```
