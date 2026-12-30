# Vollständige Ursachenanalyse: 5.883 lid-11-Falldiagnosen ↔ 4.092 geladene CONDITION_OCCURRENCE-Zeilen (100-Patienten-Kohorte)

Stand 30.12.2026 (einundsechzigster Schritt). Reine Messtdokumentation: **keine**
Daten-, Mapping-, Registry- oder Freige-Änderung, **keine** Scope-Regel neu
eingeführt, **keine** Commits. Messpfad: ausschließlich die unveränderte
Produktions-Pipeline (Transform → CD-D13 → Validator) gegen die isolierte
Container-DB `omop_etl_2020`; jede Transaktion `READ ONLY`; DB-/Container-
Identität vorab geprüft; der Datalake wurde nie verbunden. Analyseskript
wiederverwendet die Module von `run_condition_mapping_quality_analysis.py` —
keine zweite Mapping-Engine.

## 1. Gesamtüberblick und Kontrollzahlen

Granularität: eine Entscheidung je `falldiagnosenid` (Falldiagnose); popu-
lationstreue Zuordnung über die Eltern-Kette (Falldiagnose → Fall → visit,
Eltern = genau die 747 Zielsbesuche mit lid 11).

| Kontrollzahl | Referenz | gemessen |
| --- | ---:| ---:|
| eindeutige lid-11-Falldiagnosen (mit ≥ 1 aktiven Klassifikationszeile) | 5.883 | **5.883** ✓ |
| geladene Zeilen in `condition_occurrence` | 4.092 | **4.092** ✓ (1 Zeile je Falldiagnose, CD-D10/D13-konform) |
| nicht geladene Falldiagnosen | 1.791 | **1.791** ✓ |

Rechenkette der Rekonstitution (kein Zählregel-Wechsel, jede Stufe gemessen):
die Pipeline-Kandidaten der 100 Kohorten-Patienten tragen **6.323** ver-
schiedene Falldiagnosen-Entscheidungsschlüssel in lid-11-Fällen; davon haben
**440** Schlüssel **keine einzige aktive Klassifikationszeile** (alle
`fall_diag_arten`-Zeilen storniert — quellenunabhängig nachgemessen: 440) und
führen im Produktions-Dedup konstruktionsbedingt zu **keiner** Entscheidung
(dokumentiertes CD-D13-Design; `groups_skipped_no_active_rows` 440 in lid-11,
492 über alle Fälle). 6.323 − 440 = **5.883** = Bruttos des Auftrags; die 440
gehören **nicht** zu den 1.791 und werden nicht nachträglich klassifiziert.

Konsistenzprüfung (§7): Partitionssumme 1.791 exakt; Dedup-Audit 0 Verlet-
zungen (keine Mehrfach-/Null-/Gemischtauswahl, Grandfathering-Gruppen
alle im Ziel); 0 Patienten mit Stufenfehlern; kein geladener Schlüssel in der
Fehlenden-Liste; 0 `load_ready`-Anomalien; 2020-Jahresschnitt siehe §8 —
stimmt **auf die Zahl** mit `docs/condition_coverage_2020_analysis.md`
überein.

## 2. Ursachenverteilung (Primärursache je Falldiagnose, disjunkt)

Primärursache = das erste Gate, das die Zeile gestoppt hat (`_dq_reason` des
Validators auf der Gruppengewinner-/Konfliktzeile); Reihenfolge der
Produktions-Gates, CD-D8 zuletzt.

| Primärursache | Falldiagnosen | (Code,Version)-Paare | Bemerkung |
| --- | ---:| ---:| --- |
| CD-D4 — kein gültiges Standard-Ziel in Condition-Domäne | **1.236** | 538 | §4/§3 unten |
| CD-D6a — Titel-Gate gehalten (Titel geändert/entfernen vs. Katalog 43) | **246** | 164 | Pflicht-Gate, nie abschaltbar |
| CD-D5 — echtes Mapping-Loch (kein/eindeutiges Ziel fehlt) | **232** | 135 | §3 Kapitel E/C/M-dominiert |
| Vocabulary-Versionssperre (CD-D2, ausstehende Versionsbestätigung) | **50** | 43 | **alle** Version 23 (ICD-10-GM 2006) |
| CD-D3 — `condition_start_date` nicht ladbar | **27** | — | `feststdatum` außerhalb Fenster/fehlend; NULL-Datum-Zeile wird nie geladen |
| CD-D8 — Elternbesuch fehlt | **0** | — | alle lid-11-Eltern sind im Ziel |
| CD-D13-Konflikt / person-/Datums-Wache / Struktur | **0** | — | im Umfang nicht aufgetreten |
| **Summe nicht geladen** | **1.791** | — | + 4.092 geladen = 5.883 ✓ |

## 3. Z-Code-Anteil und ICD-Kapitel (1.791)

Ziffern-Zählung je Falldiagnose am ICD-Code der Gruppengewinnerzeile:

| Kapitel (1. Bst.) | n | Anteil | | Kapitel | n | Anteil |
| --- | ---:| ---:|---| --- | ---:| ---:|
| **Z** | **1.150** | **64,2 %** | | N | 22 | 1,2 % |
| E | 156 | 8,7 % | | T | 17 | 0,9 % |
| J | 79 | 4,4 % | | G | 16 | 0,9 % |
| C | 76 | 4,2 % | | S | 14 | 0,8 % |
| I | 67 | 3,7 % | | L | 13 | 0,7 % |
| R | 62 | 3,5 % | | A | 11 | 0,6 % |
| K | 37 | 2,1 % | | O/U/D/B/F | 9/5/4/3/1 | ≤ 0,5 % |
| M | 26 | 1,5 % | | H | 23 | 1,3 % |

Z-Codes sind **nicht** gleich CD-D4 gesetzt — gemessene Überschneidung: von
den 1.150 Z-Falldiagnosen entfallen 1.128 auf CD-D4, 15 auf CD-D5 und der
Rest auf Titel-Gate/CD-D3; umgekehrt sind 108 der 1.236 CD-D4-Fälldiagnosen
**keine** Z-Codes (R 41, I 26, E 25, O 6, …). Größte Einzelpaare: Z11
(mit 37/38/39/40 …; 188 Schlüssel über Versionen), Z92.2, Z74.1/Z74.0.
Die CD-D5-Löcher liegen dagegen in E (80) und C (67: C77/C78/C79-Sekundär-
diagnosen, für die das installierte Vokabular kein eindeutiges Condition-Ziel
liefert) sowie M (23).

## 4. OMOP-Domains der ausgeschlossenen (CD-D4) Diagnosen

Nur das installierte, freigegebene Vokabular der Kopie, read-only, per
`Maps to`-Kante auf gültiges Standard-Concept geprüft (Schlüssel-gewichtet,
1.236):

| Befund | Schlüssel | Anmerkung |
| --- | ---:| --- |
| gültiges Standard-Ziel **Observation** | 774 | z. B. Z-Nachweise/Begleitumstände |
| gültiges Standard-Ziel **Measurement** | 200 | |
| gültiges Standard-Ziel **Procedure** | 198 | |
| mehrere Domains zugleich (domänenmehrdeutig) | 7 | |
| **kein** gültiges Standard-Ziel (deprecate Source-Concepts ohne Edge) | 57 | echtes Vokabular-Loch |

1.179 der 1.236 CD-D4-Diagnosen hätten also Ziele — aber außerhalb der
Condition-Domäne: genau die Lage, die der Inhaber am 30.12.2026 mit **Option A**
abgeschlossen hat (`docs/z_code_domain_routing_review.md` §8): **nicht** laden,
CD-D4 bleibt, keine OBSERVATION-/MEASUREMENT-/PROCEDURE-Loader. Größter
Fan-in-Risikokandidat im Ganzzeitraum-Maß: `1340204 History of event`
sammelt **479** Schlüssel (Vorfall-Historie verschluckt viele Codes),
danach `4085922 Infection screening` (188). Ein späterer Observation-Loader
müsste diese Fan-in-Struktur zuerst fachlich klären.

## 5. Vocabulary-Versionen (alle 22 im Umfang vertretenen)

Die Vorversionen 10 und 20 kommen in der Kohorte **nicht** vor (0 Falldiagnosen
— wie im Verbesserungsdossier gemessen); Version 23 ist die einzige gesperrte
Version mit Umfang:

| Version (Jahr) | Schl. | geladen | Sperre | CD-D4 | CD-D6a | CD-D5 | CD-D3 |
| --- | ---:| ---:| ---:| ---:| ---:| ---:| ---:|
| 23 (2006) | 55 | 0 | **50** | 5 | 0 | 0 | 0 |
| 24 (2007) | 62 | 43 | 0 | 9 | 6 | 3 | 1 |
| 25 (2008) | 135 | 93 | 0 | 17 | 20 | 3 | 2 |
| 26 (2009) | 134 | 89 | 0 | 27 | 14 | 2 | 2 |
| 27 (2010) | 92 | 60 | 0 | 18 | 12 | 2 | 0 |
| 28 (2011) | 98 | 68 | 0 | 20 | 4 | 5 | 1 |
| 29 (2012) | 147 | 97 | 0 | 31 | 12 | 6 | 1 |
| 30 (2013) | 175 | 111 | 0 | 45 | 16 | 3 | 0 |
| 31 (2014) | 197 | 136 | 0 | 39 | 17 | 4 | 1 |
| 32 (2015) | 183 | 134 | 0 | 24 | 18 | 7 | 0 |
| 33 (2016) | 316 | 196 | 0 | 72 | 21 | 21 | 6 |
| 34 (2017) | 421 | 308 | 0 | 88 | 9 | 16 | 0 |
| 35 (2018) | 278 | 211 | 0 | 50 | 9 | 7 | 1 |
| 36 (2019) | 463 | 333 | 0 | 97 | 17 | 16 | 0 |
| 37 (2020) | 1.361 | 932 | 0 | 321 | 48 | 55 | 5 |
| 38 (2021) | 337 | 200 | 0 | 106 | 11 | 17 | 3 |
| 39 (2022) | 301 | 210 | 0 | 68 | 4 | 18 | 1 |
| 40 (2023) | 352 | 276 | 0 | 61 | 6 | 9 | 0 |
| 41 (2024) | 298 | 232 | 0 | 53 | 2 | 11 | 0 |
| 42 (2025) | 264 | 203 | 0 | 46 | 0 | 12 | 3 |
| 43 (2026) | 214 | 160 | 0 | 39 | 0 | 15 | 0 |
| + entscheidungslose Storno-Schlüssel (außer Brutto) | 440 | — | — | — | — | — | — |

Spaltenquersummen: 5.883 Schlüssel, 4.092 geladen, 50 Sperre, 1.236/246/232/27
(§2) — jede Zelle gemessen, nicht hochgerechnet. Die Versionssperre betrifft **nur** 50 Schlüssel auf 43
Paaren der Version 23 — die vier namentlich bestätigten §17.6-Paare sind in
dieser Kohorte nicht vertreten (v23: 0 geladene). Überlappungshinweis (nicht
entscheidend): 7 der 43 Codes tauchen im unsignierten 66-Paare-Dossier
`docs/icd10gm_version23_approval_review.md` als Codes auf (darunter I10.00/
I10.90 — zurückgezogen, bis eine separate Kollaps-Akzeptanz-Erklärung
signiert ist); die exakte Package-Überlappung ist erst nach der persönlichen
Eintragung der Owner-Paare (Option B, reservierte CD-23-A5…A67) bestimmbar.

## 6. Verbesserungspotenzial (gemessen, nicht hypothetisch)

**Gruppe A — bereits korrekt ausgeschlossen, keine Änderung empfohlen:**
1.263 Schlüssel (CD-D4 1.236 + CD-D3 27). CD-D4 gemäß Option-A-Entscheidung
und gemessenem Fan-in-Risiko; CD-D3 entsprechend der Datumsdisziplin (nie
imprägnieren). Hinzu treten die 440 konstruktionsbedingt entscheidungslosen
vollständig-stornierten Falldiagnosen (außerhalb des Bruttos).

**Gruppe B — fachliche Freigabe erforderlich (potenziell übertragbar nach
Owner-/Reviewer-Entscheidung, aktuell NICHT übertragbar):**
- 50 Schlüssel / 43 Paare Version 23: hebbar ausschließlich durch die
  persönlichen Registry-Einträge des Inhabers (D1/§11; I10-Triade bleibt bis
  separater Signatur draußen).
- 246 Schlüssel / 164 Paare Titel-Gate: grundsätzlich nur je Paar freigebar
  (Analogie §17.6); die Pflichtigkeit des Gates ist gemessen: in allen
  Simulationen bisher 0 automatische Freigaben — **kein** Selbstläufer.
- 232 Schlüssel / 135 Paare CD-D5: echte Ziel-Löcher/Mehrdeutigkeiten
  (C-Sekundärcodes, E-Gruppe); Freigabe bräuchte je Paar eine namentliche
  Zielentscheidung (Kategorie-C-Muster, D4-Queue); teils echte Vokabular-
  Lücken.

**Gruppe C — technische Probleme:** **keiner** nachgewiesen. 0 Dedup-Ver-
letzungen, 0 CD-D8, 0 Konflikt-Gruppen, 0 Stufenfehler, Partition summiert
exakt, loaded-Set deckungsgleich mit dem Ziel.

Obergrenze des Freigabe-Potenzials (rein additiv, wenn alle B-Entscheidungen
fielen): 528 Schlüssel = 29,5 % der 1.791; der Rest (1.263) bleibt
regelkonform ausgeschlossen.

## 7. Konsistenzprüfung (alle Bestehen geprüft)

- Summe der Ursachen = 1.791 exakt; keine Doppelzählung (disjunkte
  Primärursache je Schlüssel; Superseded-Verliererzeilen tragen keine
  Schlüssel-Entscheidung).
- keine doppelten `falldiagnosenid` (6.323 Kandidatenschlüssel eindeutig;
  geladene 4.092 Ziel-ids bijektiv auf Schlüssel).
- keine geladene Diagnose als fehlend klassifiziert (loaded-Set = exakt die
  4.092 Zielzeilen, Schnittmenge der Partitionen leer).
- unbekannte Fälle nicht stillschweigend kategorisiert: die 440
  entscheidungslosen Schlüssel stehen als eigene, quellenunabhängig
  nachgemessene Gruppe da (0 „ungeklärt“ in den 1.791).
- 2020-Abgleich: Jahresscheibe (Besuchsende 2020) = 1.470 Kandidaten-
  schlüssel − 115 entscheidungslose = **1.355** Brutto, **930** geladen,
  **425** nicht geladen = 318 CD-D4 + 54 CD-D5 + 48 CD-D6a + 5 CD-D3 —
  identisch mit `docs/condition_coverage_2020_analysis.md` ✓.

## 8. Offene fachliche Entscheidungen (unverändert, kein neuer Punkt)

1. **D1** v23-Pair-Package (Owner signiert persönlich; 50 Schlüssel dieser
   Kohorte hängen allein daran — plus Populationswirkung 80.165 betroffene Quellzeilen laut
   Dossier §11).
2. **D4-Muster** CD-D5-Zielentscheidungen je Paar (C-/E-Gruppe).
3. Titel-Gate-Paarfreigaben (164 Paare) — nur als namentliche
   Einzelpaar-Entscheidung möglich.
4. Option A bleibt bindend: Observation/Measurement/Procedure-Ziele (1.179
   Schlüssel) werden nicht geladen; eine spätere Öffnung benötigt neue
   Scope-Entscheidung + Signaturdossier je Tabelle.
5. Vokabular-Betreiberfrage (unabhängig von dieser Analyse): 57 Schlüssel mit
   deprecated-Source-Concepts ohne `Maps to`-Edge.

## 9. Empfehlungen

- Keine Regel-/Datenänderung; Zahlen dieser Analyse ersetzen keine Freigabe.
- Wer das Frequenz-Volumen heben will, hat genau **einen** wirksamen Hebel in
  dieser Kohorte: D1 (v23-Package, +50). Alle anderen B-Hebel sind
  Kleinstbeträge oder Einzelfall-Dossiers.
- Ein späterer Observation-Loader (falls je beauftragt) muss die
  Fan-in-Struktur §4 (479 Schlüssel auf ein Concept) vorab fachlich lösen —
  gemessen, nicht vermutet.
- Die 440 entscheidungslosen Storno-Schlüssel bewusst **nicht** in
  Coverage-Kennzahlen mischen; sie bleiben Design-Verhalten (CD-D13-
  Gruppen ohne aktive Zeile).

Alle Aggregate liegen zusätzlich im Analyse-Digest (TEMP, nicht im Repo):
partitionierte Schlüsselzahlen, Paar-Listen je Ursache, Versionsvolltabelle,
Domain-Klassifikation.
