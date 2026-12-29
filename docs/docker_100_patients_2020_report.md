# Docker-Integrationstest: 100 Patienten mit abgeschlossenen Fällen des Behandlungsjahrs 2020

Stand: 29.12.2026 (fünfundfünfzigster Schritt). Folgedossier zu
`docs/docker_real_data_integration_test.md` (50-Patienten-Test vom 29.12.2026). Alle Zahlen
sind Messungen dieses Laufs; patientenidentifizierende Werte werden nicht ausgewiesen
(richtlinie: nur Aggregate).

## 1. Auftrag und Abgrenzung

- Ziel: der unveränderte Fünf-Tabellen-Kettenlauf (`run_single_patient_omop_load.py`,
  parent-first, eine Transaktion pro Patient) gegen einen realistischen Ausschnitt des
  Behandlungsjahrs 2020, plus Mapping-Qualitätsmessung mit denselben produktiven Motoren.
- Datenlake und echtes `dev_omop`: durchgehend **read-only** (nur `read_only_connection` /
  Reflexion / Lese-COPY). Kein Test-Schreibpfad dorthin.
- Keine Mapping-Änderung, keine Freigabe, keine Signatur, kein Commit aus diesem Test heraus.
- Pflicht-Gate vor der Datenkopie: Owner-Freigabe wurde am 29.12.2026 **vor der ersten Kopie**
  mit den gemessenen Fakten (Kohortengröße, Speicherort, Aufbewahrung) eingeholt und erteilt.

## 2. Umgebung und Isolation

| Eigenschaft | Wert |
|---|---|
| Container | `omop-etl-2020-test-pg` (postgres:17.4-alpine), eigenständig, neben dem 50er-Container |
| Erreichbarkeit | nur Loopback `127.0.0.1:55434` → Container-Port 5432 |
| Datenbank / Schema | `omop_etl_2020` (Eigentümer `etl_test`), Schemas `orbis` + `dev_omop` (serverisolierte Nachbildung) |
| Volume | **kein Volume** — Aufbewahrung = Lebensdauer des Containers; Löschung mit ihm |
| Altdaten | `omop-etl-test-pg` (55433) wurde nicht verändert (Stände 50/191/798/1067 danach geprüft) |

Isolationsnachweise (gemessen):

1. Neuer DB-Knoten vor dem Lauf: alle Zieltabellen 0 Zeilen (`person`, beide VISITs,
   `condition_occurrence`, `concept` …).
2. Verbindungs-Nachweis über den produktiven Pfad (`load_settings` + `shared.db_engine`
   mit Env-Overrides): löst auf `omop_etl_2020` auf, Schemas `orbis`/`dev_omop`.
3. Der ETL-/Validierungs-/Analyse-Loop lief ausschließlich mit den Env-Variablen auf 55434.

## 3. Kohorte (deterministisch, read-only gemessen)

Auswahlregel (vom Owner gesetzt): Patientinnen/Patienten mit mindestens einem abgeschlossenen
Fall (`falltyp = 2`, `entldat` gesetzt) mit Entlassung im Kalenderjahr 2020, gültige
Personen-ID (0 < id ≤ 2³¹−1), `natperson`-Datensatz vorhanden;
`ORDER BY person_id LIMIT 100` — reproduzierbar auf demselben Datenstand.

Population (Datenlake, Aggregate):

| Kennzahl | Wert |
|---|---|
| abgeschlossene Fälle insgesamt / Patienten | 1.677.529 / 660.422 |
| davon Fälle mit Entlassung 2020 | 76.935 |
| Patienten mit ≥ 1 solcher Fälle (roh = nach Gültigkeits-/`natperson`-Filter) | 52.483 |

Footprint der gewählten 100 Patienten (alle Fälle dieser Patienten — die Kette arbeitet
patientenweise; Jahreskennzahlen in §6 sind streng auf 2020-Fälle gefiltert):

| Ebene | gesamt (alle Jahre) | nur 2020-Fälle |
|---|---|---|
| Fälle / davon abgeschlossen | 2.124 / 779 | 159 (158 lid 11, 1 anderweitig) |
| Aufenthalte (`fall_aufenthalt`) | 7.976 | 996 |
| Diagnosezeilen (`fall_diagnosen`) | 8.560 | 1.472 |
| aktive Klassifizierungszeilen (`fall_diag_arten`, `stornoartid IS NULL`) | 16.492 | 3.137 |

Katalogversionen der 2020-Fälle (aktive Zeilen): **37 („ICD 10 Version 2020") 3.118 Zeilen
/ 511 Codes**, **36 („ICD 10 Version 2019") 19 Zeilen / 10 Codes** — beide in der bestätigten
Menge [21,22,24–43]; **keine Zeile mit ausstehender Versionsbestätigung** im Jahresumfang.
Die Kohorte ist wegen `ORDER BY person_id` eine Hochnutzungs-Kohorte (Ø 21 Fälle je Patient,
alte Langakten); das ist Auswahlartefakt, kein Jahreseffekt (§8).

## 4. Datenkopie auf den isolierten Knoten

Nicht-Patientenmaterial: OMOP-Vokabular-Subset (`vocabulary`/`domain`/`concept_class`/
`relationship` voll, `concept` 27.338 Zeilen, `concept_relationship` 38.148 Zeilen),
ORBIS-Referenz (`diagnosen`/`diagnosetyp`/`diagnoseart`/`orgaebene`), installierte
`care_site`-Identitätskarte (9.840 Zeilen, referenziert — laderfrei, CS-D9). Constraints/
Indizes: 92 angewendet. Patientenmaterial ausschließlich für die 100 freigegebenen Patienten
(`test_meta.test_cohort` als Kohortentafel):

| Tabelle | Zeilen (Ziel nach Kopie) |
|---|---|
| `orbis.natperson` / `orbis.patient` | 100 / 100 |
| `orbis.fall` | 2.124 |
| `orbis.fall_status` | 2.193 |
| `orbis.fall_aufenthalt` | 7.976 |
| `orbis.fall_diagnosen` | 8.560 |
| `orbis.fall_diag_arten` | 18.060 |

Alle Zahlen stimmen mit der Vorab-Footprint-Messung (§3) überein. Befund des Laufs: der
Build-Skriptstamm aus Schritt 49 legte `orbis.patient` nicht an (PERSON-Stufe lief auf
`NoSuchTableError`); wie in Schritt 49 wurde die Tabelle nachgezogen und kohortenfiltert
gefüllt (100 Zeilen). Der Fix lag nur in der Testinfrastruktur, nicht im Repo.

## 5. ETL-Durchlauf (unveränderte produktive Runner)

- 100 Patientendurchläufe mit `--execute --authorize-single-patient-omop-load` (Testknoten,
  Owner-Freigabe des Tests umfasst die 100 Durchläufe; produktive Einzelpatienten-Freigaben
  bleiben davon unberührt): **100× committed, 0× noop, 0 rolled_back, 0 refused.**
- Log-Summen = Zielstände (Differenz 0): **PERSON 100, VISIT_OCCURRENCE 747, VISIT_DETAIL
  2.902, CONDITION_OCCURRENCE 4.092.** 747 = alle klassifizierbaren abgeschlossenen Fälle
  (lid 11/1) der Kohorte; 32 abgeschlossene Fälle bleiben unklassifiziert (u. a. lid 13).
- Concepts exklusiv aus den Freigaben: VISIT_OCCURRENCE 747× (9201/32817), VISIT_DETAIL
  2.902× (9201/32817), CONDITION_TYP 4.092× 32020; Bedingungszeilen mit Concept 0 im Ziel: 0.
- `care_site`-Auflösung (CS-D9, referenzierend): 747/747 Besuche und 2.902/2.902 Details
  mit `care_site_id`.
- FK-Integrität: 0 dangling Referenzen in alle vier Prüfrichtungen
  (cond→visit, cond→person, visit→person, detail→visit).
- Datumsplausibility im Ziel: 0 Besuche mit Ende < Start, 0 Details außerhalb der
  Elterngrenzen, 0 Diagnosen außerhalb des Elternfensters.
- Nachlade-Validierung: `validate_single_patient_omop.py` für alle 100 Patienten →
  **Exit-Verteilung 0:100** (aligned; kein Attention-, kein Error-Fall).
- **Idempotenz:** Zweiter Vollschwung über alle 100 Patienten → 100× `status=noop`,
  Zielstände unverändert (100/747/2.902/4.092).
- **Rollback-Nachweis:** erzwungener Triggerfehler im PERSON-Insert eines Testpatienten →
  `status=rolled_back`, 0 Zeilen dieses Patienten in allen vier Tabellen; nach Entfernen des
  Triggers sauber wiederhergestellt (1/9/36/42, identisch zum Erstdurchlauf).

## 6. Jahreskennzahlen (Scope: Fälle mit Entlassung 2020)

Zähler/Nenner über Fall-ID → Zielzeilen-Join; Fälle anderer Jahre sind strukturell
herausgehalten:

| Kennzahl | Wert |
|---|---|
| abgeschlossene 2020-Fälle | 159 |
| davon klassifizierbar (lid 11) | 158 |
| VISIT_OCCURRENCE-Zeilen für 2020-Fälle im Ziel | **158/158** klassifizierbarer Fälle (= 99,4 % aller 2020-Fälle; 1 Fall lid 13, vorschriftsgemäß `pending_classification`) |
| VISIT_DETAIL-Zeilen unter 2020-Elternbesuchen | 615 (davon 615 mit `care_site_id`) |
| aktive Klassifizierungszeilen an 2020-Fällen | 3.137 |
| Case-Diagnose-Zeilen (CD-D13-Granularität, dedup) an 2020-Fällen | 1.357 (davon 1.355 mit lid-11-Elternfall) |
| CONDITION_OCCURRENCE-Zeilen mit 2020-Elternbesuch im Ziel | **930** (= 68,6 % der 1.355 lid-11-gebundenen Case-Diagnose-Zeilen) |
| Rest 425 Case-Diagnose-Zeilen mit geladenem Elternbesuch | endspezifisch nicht exported (Aggregat-Policy); Ursachenverteilung kohortenweit in §7 |

## 7. Mapping-Qualität (produktive Motoren gegen den isolierten Knoten)

`run_condition_mapping_quality_analysis.py --limit 100` — die Kohortenselektion des
Benchmark-Cohorts trifft auf dem Testknoten exakt diese 100 Patienten (alle sind jetzt
Target-Personen mit abgeschlossenem Fall). Ergebnis (ganze Patienten, alle Jahre):

| Bucket | Wert |
|---|---|
| `already_in_target` | 4.092 |
| `load_ready` | **0** |
| `pending` | 2.458 |
| `excluded` | 11.510 |
| `rejected` | 0 |
| Simulation `promoted` | **0** — unter aktuellen Freigaben ist nichts mehr promotbar |
| `recompute_mismatches` / Partition / CD-D13-Audit-Verletzungen | 0 / konsistent / **0** |

Pendings nach Erstgrund: CD-D8 Elternbesuch fehlt **1.644** (davon 103 abgeschlossene, aber
unklassifizierte Fälle — lid 13 — und 1.541 außerhalb des abgeschlossenen Scopes),
CD-D5 Mehrdeutigkeit/kein Ziel **499**, CD-D6a Titel-Gate **315**.
Excluded-Gründe (Auswahl): CD-D13-Grandfathering 9.611, CD-D13-Supersession 2.905,
CD-D4 1.629, Regel 1.086, CD-D5 136, CD-D8 131, CD-D6a 67, CD-D3 Datumsfenster 37.
Code-Lücken der Kohorte: 222 Codes / 479 Code-Version-Paare / 814 Zeilen in 85 Patienten;
Versionskompatibilität: 2.376 Zeilen bestätigte Versionen, 82 Zeilen mit ausstehender
Versionsbestätigung (ausschließlich Fälle anderer Jahre — im 2020-Jahresumfang: 0).
CD-D13-Audit: 18.060 Kandidatenzeilen, 0 verletzte Gruppen, 492 Gruppen ohne aktive Zeile.

## 8. Vergleich mit der 50-Patienten-Kohorte (Schritt 49)

Strukturell: 50 Patienten → 50/191/798/1067 geladen (3,8 Besuche, 21,3 Diagnosen je Patient);
100 Patienten → 100/747/2.902/4.092 (7,5 / 40,9). Der Unterschied ist
**Kohortenzusammensetzung** (kleinste IDs = Langzeitakten mit vielen Fällen; die 50er-Kohorte
war die Zielbasis-Kohorte des Benchmarks), **kein Behandlungsjahreseffekt** — die Kennzahlen
der 2020-Fälle selbst (§6) sind davon unabhängig.

ICD-Version getrennt vom Behandlungsjahr betrachtet: die 50er-Kohorte trägt ihre offenen
Fälle wesentlich in Version 23 (ICD-10-GM 2006; 134 Zeilen mit ausstehender
Versionsbestätigung, §17.6-Paare CD-23-A1…A4 bestätigen) — ein Problem des
Datenjahrs 2006, nicht der Engine. Diese 2020-Kohorte misst im Jahresumfang 100 % ihrer
aktiven Zeilen in den bestätigten Versionen 37/36, **null** v23-Zeilen: die
Version-23-Signaturlücke (Owner-Entscheidung D1, 63 Paare) wirkt auf diese Kohorte praktisch
nicht. Umgekehrt erscheint das populationsweite lid-13-Thema (D2) auch 2020 bereits: genau
1 abgeschlossener 2020-Fall und 103 pendings mit abgeschlossem-unklassifiziertem Elternfall
über alle Jahre der Kohorte — konsistent zum Prüfdossier
`docs/visit_lid13_mapping_review.md`.

## 9. Nicht-Aussagen und Grenzen

- Kein Ergebnis dieses Tests ist eine fachliche Freigabe; Registry, Dossiers und Mappings
  blieben unverändert (Resolver lesen nur).
- Die Rest-Ursachen (§6, 425 Zeilen) sind hier nur kohortenweit nach Erstgrund aufgeschlüsselt;
  eine jahresgefilterte Grund-Aufweisung exportiert der Motor nicht (Aggregat-Policy).
  Nachtrag 29.12.2026: separat gemessen in `docs/condition_coverage_2020_analysis.md`
  (425 = pending 102 [CD-D5 54, CD-D6a 48] + excluded 323 [CD-D4 318, CD-D3 5]).
- Die Kohorte (kleinste Personen-IDs) ist hochnutzungs-lastig und nicht repräsentativ für
  die Population; Pro-Jahr-Raten (§6) sind fall-, nicht personenbezogen interpretiert.
- 68,6 % Condition-Last-Quote im 2020-Umfang sind Mehrdeutigkeit/Titel-Gate/CD-D4
  geschuldet, nicht Datenqualität 2020 — dieselben Gates wirken jahrunabhängig.

## 10. Zustand und Rückbau

- Container `omop-etl-2020-test-pg` bleibt für Nachfragen laufen; Aufbewahrung endet mit ihm.
  Rückbau: `docker rm -f omop-etl-2020-test-pg` (Daten sterben mit dem Container, kein Volume).
  Nachtrag 29.12.2026: Der Owner hat den Container gelöscht; die Umgebung wurde für die
  Folgedossiers identisch neu gebaut (gleicher Name/Port/Kohorte) und zählergleich
  verifiziert (100/747/2.902/4.092) — siehe `docs/condition_coverage_2020_analysis.md` §1.
- Kennwort nur lokal: `%TEMP%\opencode\omop_etl_2020_pw.txt`; Testskripte unter
  `%TEMP%\opencode\` (`*_2020.*`), kein Testskript im Repo.
- Repo: unverändert außer diesem Dossier + Fortschrittseintrag; keine Commits aus dem Test.
