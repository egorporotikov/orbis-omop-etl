# VISIT-Scope-Analyse — die 665 Scope-Pending der 50-Patienten-Kohorte

Stand: 29.12.2026. Rein read-only; Treiber `run_visit_scope_quality_analysis.py`
(kein `--execute`, keine Loader-Importe, alle Reads über `read_only_connection` +
`fetch_dataframe`, alle Klassifikationen durch die UNVERÄNDERTEN Produktionsfunktionen).
Ausgeführt gegen die isolierte Docker-Test-DB (`omop_etl_test`, Datenkopie der Kohorte aus
dem Docker-Integrationstest, Report `docs/docker_real_data_integration_test.md`); die
Katalog-Labels und `orbis.falltypen` zusätzlich read-only am Datalake gemessen.
Kein Concept freigegeben, keine Mapping-Änderung, kein Commit.

## 1. Executive Summary

- Die 665 Scope-Pending hängen an **251 verschiedenen Fällen** (disjunkt):
  **Gruppe A = 81 Zeilen an 11 Fällen** — abgeschlossen (`falltyp = 2`), aber über das nicht
  freigegebene lid **13 („teil")** klassifiziert; alle 11 Fälle sind strukturell valide
  (Start- und Enddatum da, Station auflösbar).
- **Gruppe B = 584 Zeilen an 240 Fällen** — `falltyp = 1` „aktueller Fall" (239 Fälle /
  583 Zeilen) und `falltyp = 3` „stornierter Fall" (1 Fall / 1 Zeile). **Kein einziger**
  dieser Fälle hat ein Entlassdatum (193 ohne Ende, 47 ohne beide Daten) → bei heute
  unveränderter visit-Validierung (Enddatum Pflicht, kein Imputieren) ist **kein** dieser
  Fälle als Visit darstellbar — die Scope-Regel `falltyp = 2` ist hier nicht der eigentliche
  Blocker, sondern der offene Fallstatus.
- Simulation (echte Transform-/CD-D13-/Validator-Funktionen, Hypothetische-Eltern-View wie im
  Schreibpfad, keine Gates umgangen): genehmigte Scope-Erweiterung + lid-13-Freigabe würde
  **exakt 81 Conditions** promoten (Gruppe A); Gruppe B bleibt **0**. Verbleibend pending
  danach: 872 = 584 (Eltern offen) + 199 (CD-D5) + 89 (CD-D6a-Titel-Gate) ✓.
- **VISIT_DETAIL: 0** — auf den betroffenen Fällen existiert KEINE Aufenthalt-Zeile im
  signierten Detail-Scope (`movementtype = 157114 AND staytypeid = 11`); eine
  Scope-Erweiterung hätte damit keinen VISIT_DETAIL-Effekt.
- Reconciliation ohne Befund: Partition 665 + 199 + 89 = 953 Pending; Excluded weiterhin
  **3651** (unverändert); CD-D13-Audit **0 Verletzungen**; keine neuen Concept-Freigaben;
  keine unzulässige Promotion (promotierte 81 ≤ Scope-Zeilen 665).

## 2. Betroffene Falltypen (ORBIS-Referenz `orbis.falltypen`, read-only gemessen)

| falltyp | Bedeutung (`falltypbez`) | Gruppe | Fälle | Scope-Zeilen | strukturell eligible |
| --- | --- | --- | --- | --- | --- |
| 2 | entlassener Fall | A | 11 | 81 | 11 (100 %) |
| 1 | aktueller Fall | B | 239 | 583 | 0 |
| 3 | stornierter Fall | B | 1 | 1 | 0 |

Weitere Referenzwerte (0 geplant, 5 Altdaten-Übernahme, 7 Abrechnungsfall) treten in der
betroffenen Menge **nicht** auf.

## 3. Betroffene lid-Klassifikationen (Katalog 85656, `de`-Labels read-only gemessen)

| lid | Label | aktive Statuszeilen (betroffene Fälle) | betroffene Fälle | Einordnung |
| --- | --- | --- | --- | --- |
| 13 | teil | 11 | 11 | Gruppe A — completed, Klassifikation nicht freigegeben |
| 1 | amb | 192 | 192 | Gruppe B — ambulant deklarierter, aber **offener** Fall |
| 10 | vor | 47 | 47 | Gruppe B — Vor-/Anmeldungsstatus eines offenen Falls |
| — | (keine Statuszeile) | — | 1 | Gruppe B — Fall ohne jede aktive Statuszeile |

Hinweis zur Namensfalle: lid 1 ist freigegeben (→ 9202), aber die betroffenen lid-1-Fälle sind
`falltyp = 1` („aktuell") — **freigegebenes Konzept ≠ ladefähiger Fall**. Das Konzept wartet
auf ein Abschlussdatum, nicht auf eine Freigabe.

## 4. Fälle und Diagnosen je Fallgruppe

| Gruppe | Fälle | Scope-Pending-Zeilen | Diagnosen insgesamt auf diesen Fällen |
| --- | --- | --- | --- |
| A (completed, lid 13) | 11 | 81 | — |
| B (offen/storniert) | 240 | 584 | — |
| gesamt (disjunkt, 0 Überschneidungen) | 251 | 665 | 717 |

(717 = alle Diagnosen der 251 Fälle in der Kohorten-Kette; 665 davon sind das primär
parent-absent-pendente Pending — die übrigen 52 hängen an denselben Fällen, wurden aber von
anderen Gates zuerst gestoppt oder sind Excluded.)

## 5. Stationsaufenthalte je Falltyp (aggregate, `fall_aufenthalt`)

| falltyp | Fälle mit Aufenthaltszeilen | Aufenthaltszeilen | davon Zeilen mit Station | Fälle mit Station |
| --- | --- | --- | --- | --- |
| 2 (A) | 11 | 41 | 18 | 11 |
| 1 (B) | 239 | 538 | 63 | 32 |

CS-D9-Auflösung (echter Resolver) über alle 251 betroffenen Fälle:
`first_valid_station` 43 Fälle, `no_station_on_attendances` 207, `no_attendance_rows` 1.
Alle 11 Gruppe-A-Fälle lösen sauber auf — CARE_SITE steht für Gruppe A bereit.

## 6. Fehlende Start-/Enddaten der betroffenen Fälle

| Zustand | Fälle |
| --- | --- |
| Start und Ende vorhanden | 11 (alle Gruppe A) |
| Ende fehlt (Fall offen) | 193 |
| beide fehlen | 47 |

## 7. Mögliche OMOP-Visit-Concepts (technische Existenz, KEINE Freigabe)

Installierte Standard-Visit-Concepts im Vokabular-Subset (u. a.): 9201 Inpatient Visit,
9202 Outpatient Visit, 9203 Emergency Room Visit, 262 Emergency Room and Inpatient Visit,
dazu 42898160 Non-hospital institution Visit, 722455 Telehealth, 581477 Office Visit u. a.
(20 Visit-Domain-Standards insgesamt; Type Concepts inklusive 32817 vorhanden).

- **Gruppe A (lid 13 „teil"):** es existiert **kein** dediziertes Standard-Konzept für
  teilstationäre Versorgung; die fachliche Wahl läge zwischen 9201 und 9202 (oder eigenem
  Behandlungspfad-Konzept). Beides technisch vorhanden; alles Weitere ist Fachentscheidung.
- **Gruppe B lid 1 (amb):** das zugehörige Konzept 9202 ist **bereits freigegeben** —
  erforderlich wäre nur eine Scope-/Abschlussentscheidung, keine neue Concept-Freigabe
  (sobald der Fall entlassen ist).
- lid 10 (vor): Kandidat wäre 9202 oder eine Vorbehandlungs-Kategorie; ungemessen, offen.

## 8. Hypothetische Parent-Promotion (Simulation, echte Funktionen)

| Szenario (nur hypothetisch) | promo­tierte Conditions | verbleibende parent-absent | Gesamt-Pending danach |
| --- | --- | --- | --- |
| Basis (heutiger Stand) | 0 | 665 | 953 |
| nur Gruppe A (lid 13 + Scope completed) | **81** | 584 | **872** |
| nur Gruppe B (Scope offen/storniert) | 0 | 584 | 953 |
| beide Gruppen | 81 | 584 | 872 |

Verbleibende Ursachen nach Gruppe-A-Erweiterung: 199 CD-D5 + 89 CD-D6a + 584 Eltern offen —
Summe 872 ✓. VISIT_DETAIL-Effekt in allen Szenarien: 0 (keine Scope-Zeilen, Abschnitt 5).
CD-D13: die 81 promoted-Zeilen bleiben Einzelauswahlen ihrer Gruppen; Audit unverändert 0.

## 9. Fehlende fachliche Freigaben / Entscheidungen (nur der Eigentümer kann entscheiden)

1. **lid 13 „teil" → Visit-Konzept** (Gruppe A, 81 Conditions): neue klinische Freigabe
   erforderlich (Konzeptwahl 9201 vs. 9202 vs. modeling), Umfang „completed + lid 13".
2. **Scope „aktueller Fall" (falltyp = 1)** (Gruppe B): bewusste Scope-Entscheidung — heute
   irrelevant, weil ohne Entlassdatum ohnehin invalid; relevant wird die Frage erst für die
   Frage, ob abgeschlossene ambulante Fälle (`falltyp = 2` + lid 1 — die gibt es und sind
   bereits abgedeckt: 1 Visit-Gruppe im laufenden Scope) vs. offene Fälle.
3. **lid 10 „vor"** an offenen Fällen: Behandlung ungeklärt; keine Messung empfiehlt etwas.
4. **Stornierte Fälle (falltyp = 3, 1 Fall):** dokumentiert ausgeschlossen lassen?
5. CD-D5 (199) und CD-D6a-Titel-Gate (89) sind **keine** Scope-Themen und bleiben von jeder
   Scope-Entscheidung unberührt.

## 10. Priorisierte Empfehlungen (Empfehlung, nicht Entscheidung)

1. **lid 13 Dossier vorziehen** (klein: 11 Fälle / 81 Zeilen, alle strukturell fertig,
   care-site-auf lösbar) — einziger Hebel mit sofortigem Messbaren (+81 Conditions).
2. **falltyp = 1 bewusst AUSSCHLIESSEN lassen** (offene Fälle; Enddatum fehlt;
   Wiedervorlage erst mit Abschlussregel — z. B. spätere Beladung abgeschlossener ambulanter
   Fälle, die dann ohnehin `falltyp = 2` bekommen).
3. **falltyp = 3 ausgeschlossen lassen** (storniert).
4. VISIT_DETAIL bleibt von Scope-Fragen unberührt (0 betroffene Scope-Zeilen).
5. Keine Maßnahme für CD-D5/CD-D6a hier — separate, bekannte Themen.

## Entscheidungsmatrix

| Fallgruppe | Fälle / Zeilen | Status | Was fehlt |
| --- | --- | --- | --- |
| completed + lid 11/1 | 191 Visits | **bereits unterstützt** | — (geladen: 191/1067) |
| completed + lid 13 „teil" (A) | 11 / 81 | **neue Mapping-Freigabe erforderlich** | Konzeptwahl + Scope „lid 13" |
| aktueller Fall lid 1 „amb" (B) | 192 / ~466 | **fachlich auszuschließen (heute)** | Abschlussdatum; Scope-Entscheidung „offen" |
| aktueller Fall lid 10 „vor" (B) | 47 / ~117 | **weitere Untersuchung erforderlich** | Quellenmeaning „vor" an offenen Fällen |
| stornierter Fall (B) | 1 / 1 | **fachlich auszuschließen** | Begründete Scope-Ausnahme nötig? |
| lid-lose Fälle | 1 / — | weitere Untersuchung | Statuszeile fehlt in der Quelle |

(Zeilenzahlen der lid-Untergruppen von B sind Näherungen aus der lid-Fallverteilung ×
durchschnittliche Zeilen/Fall; exakt gruppenweise gemessen sind A = 81 und B = 584.)

## 11. Reconciliation (Phase 6 — alle Prüfungen bestanden)

- 81 + 584 = **665** Scope-Zeilen; Parent-Zustandszähler == Scope-Zähler; Gruppen disjunkt
  (0 Overlap-Fälle); 665 + 199 + 89 = 953 == Pending-Partition; 953 = 2020 − 1067 geladene.
- Excluded **3651** (unverändert gegen das 50-Patienten-Dossier). Die interne CD-D13-Sicht
  hat sich — **wie designed** — durch den echten Load verschoben: von den vormals 2779
  `superseded`-Zeilen tragen jetzt 1576 den Status `grandfathered` (Gruppenweise, 1067 eigene
  Zeilen `already_in_target` + 1576 Gruppen-Siblings), Rest 1203 `superseded`;
  1203 + 1576 = 2779 ✓. Bucket-Gesamt unverändert; Audit **0 Verletzungen**, 185 vollständig
  stornierte Gruppen ohne Entscheidung (Design).
- Keine neuen Concept-Freigaben (Simulation trägt nur die bestehende Registry/Gates);
  promotierte 81 ≤ Scope-Zeilen; kein Pending wurde durch Gate-Bypass erklärt.

## 12. Methode und Reproduktion

- Kohorte: deterministische Benchmark-Auswahl (`select_benchmark_patients`, limit 50) —
  identisch zu Benchmark/Mapping-Qualitätsdossier/Docker-Integrationstest.
- Pending-Ermittlung: echter Read-Phase-Durchlauf je Patient + Produktions-Tail
  (CD-D13 + Validator), Parent-Auflösung über `_diagnosis_key → diagnoses.case_id`,
  Zustandsbildung identisch zum Mapping-Qualitätsdossier (Guard-Test gegen
  `parent_reference_states`).
- Simulation: `simulate_parent_promotion` (unverändert) mit Hypothetische-Eltern-Ids
  (nur strukturell valide Fälle), Gruppensichten einzeln und kombiniert.
- aggs: lid-/Aufenthalts-Aggregate über `read_only_connection` + `fetch_dataframe`
  (ORDER BY, deterministisch), CS-D9 über `resolve_visit_occurrence_care_site_units`.
- Lauf: `python run_visit_scope_quality_analysis.py --limit 50 --json-out <pfad>`
  (read-only; Exit 0 nur bei voller Reconciliation). Tests:
  `tests/test_visit_scope_quality_analysis.py` (13, offline).
