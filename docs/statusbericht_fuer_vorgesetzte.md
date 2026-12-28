# Statusbericht: ORBIS KIS → OMOP CDM v5.4 ETL

**Stand: 22.12.2026** · Alle Zahlen am selben Tag read-only gegen `orbis`/`dev_omop` gemessen oder im Fortschrittslog (`docs/etl_progress.md`) dokumentiert. Datenbestand mit `data_as_of`; der Zielbestand `dev_omop` driftet außerhalb unserer Pipelines.

---

## 1. Management Summary

Das Projekt überträgt ORBIS-Klinikdaten (PostgreSQL-Schema `orbis`) nach OMOP CDM v5.4 (Schema `dev_omop`). Kern ist eine wiederverwendbare Mapping-Engine (Catalog-Resolver, signierte Mapping-Registry, OHDSI-Vocabulary-Prüfung) mit strikter Gewaltenteilung: **Resolver berichten, Approval-Gates entscheiden, Loader schreiben** – und nur nach namentlicher Fachfreigabe.

PERSON und VISIT_OCCURRENCE sind technisch abgeschlossen, fachlich freigegeben und mit je **einem echten, verifizierten Datensatz** geladen. VISIT_DETAIL hat ein freigegebenes Concept-Paar und einen Loader, wurde gegen die echte Datenbank aber nie geschrieben. CARE_SITE ist als Identitätsmapping vermessen und **bewusst ohne Loader** geschlossen. CONDITION_OCCURRENCE ist analyse-only: 15,3 Mio Diagnosenzeilen, 12 freigegebene Regeln, 22 bestätigte ICD-10-GM-Versionen mit pflichtmäßigem Titel-Gate – ein Loader existiert bewusst nicht.

Der große Zielbestand (1,64 Mio Personen, 9.840 Care-Sites) ist **extern vorbefüllt** und von uns nur verifiziert. 638 Tests grün. **Produktionsbereit ist noch keine Tabelle:** Massendläufe wurden nie getestet oder freigegeben.

---

## 2. Status je OMOP-Tabelle

Legende: I = implementiert · T = getestet · F = fachlich freigegeben · R = read-only validiert · L = tatsächlich geladen · P = produktionsbereit

| Tabelle | I | T | F | R | L | P | Kernbefund |
|---|---|---|---|---|---|---|---|
| PERSON | ✓ | ✓ | ✓ | ✓ | ✓ (1 Satz) | ✗ | 1 echter Load verifiziert; `sex`-Bindung bewusst pending |
| VISIT_OCCURRENCE | ✓ | ✓ | ✓ | ✓ | ✓ (1 Fall, id 6350) | ✗ | Im Freigabeumfang abgeschlossen; 3,73 % Fälle bewusst ungeladen |
| VISIT_DETAIL | ✓ | ✓ (nur synthetisch) | ✓ (umfanggebunden) | ✓ | ✗ | ✗ | Loader nie gegen `dev_omop` gelaufen |
| CARE_SITE | ✓ (Identität) | ✓ | ✗ (pending) | ✓ | ✗ (bewusst) | P als Reconciliation | Kein Loader = Design (CS-D7); Terminologie offen |
| CONDITION_OCCURRENCE | ✓ (Regel-Maschinerie) | ✓ | ✓ (CD-Regeln, 22 Versionen, 4 Paare) | ✓ | ✗ | ✗ | Kein Loader, durch Guard-Tests erzwungen |
| DEATH / LOCATION | ✗ | – | – | – | ✗ | ✗ | Nicht begonnen (DEATH-Quelle analysierbar: `totenschein`, 53.829 Zeilen) |

Zieltabellen `dev_omop` (heute, read-only COUNT):

| Tabelle | Zeilen gesamt | davon nachweislich von uns geschrieben |
|---|---:|---:|
| person | 1.640.843 | 1 (dokumentierter Einzel-Load) |
| visit_occurrence | 1 | 1 (id 6350) |
| visit_detail | 1 | 0 gesichert – Zeile 10518 Herkunft ungeklärt |
| care_site | 9.840 | 0 (Doku nennt 9.838 → externer Drift; Reconciliation bleibt clean) |
| condition_occurrence | 0 | 0 |
| location / death | 0 / 0 | 0 / 0 |

### 2.1 ORBIS-Quellen je Pipeline (alle Lesezugriffe read-only auf `orbis`)

| OMOP-Ziel | ORBIS-Quellen | Kern-Logik |
|---|---|---|
| person | `patient` (persnr) ⋈ `natperson` (gebdat, geschlecht, sex, storno_datum) | `persnr`→`person_id` (normalisiert); `geschlecht` 13061→8532 / 13062→8507 freigegeben; `sex`-Bindung (Katalog 13060) bewusst pending |
| visit_occurrence | `fall` (abgeschlossen, `falltyp=2`) + `fall_status` (`fallstatusid`, Katalog 85656) + `fall_aufenthalt` (nur Care-Site-Auflösung) | lid 11→9201 stationär, lid 1→9202 ambulant (Typ 32817); andere lids → `pending_classification`, nie geladen (3,73 %); Care-Site: erst Station, dann Abteilung (CS-D2) |
| visit_detail | `fall_aufenthalt` (Scope `movementtype=157114 AND staytypeid=11`) | Aufenthalt → Detailzeile; `fallid`→Eltern-`visit_occurrence_id` (Parent-first-FK), Intervallvalidierung, `oebeneid`→`care_site_id` |
| care_site | `orgaebene` (`oebeneid`, `oebenename`, `oebenekurz`) | Ziel ist extern identitätsgedeckt befüllt; **bewusst kein Loader** (CS-D7), nur Reconciliation |
| condition_occurrence | `diagnosen` (`diagnr`, `diagtypid`) → `fall_diagnosen` (Fallbezug, **kein Datum**) → `fall_diag_arten` (`feststdatum`, `hauptneben`, `diagartid`, `stornoartid`); Wörterbücher `diagnosetyp`, `diagnoseart` | Schlüssel immer `(diagnr, diagtypid)` – `diagtypid` ist Katalog **und** ICD-10-GM-Version; Titel-Gate gegen Katalog 43; `feststdatum` nur Plausibilität; kein Loader (Guard-Test) |

Ergänzend liest jede Pipeline lesend die Ziel-Seite: `dev_omop.person`/`visit_occurrence`/`care_site` für FK- und Idempotenz-Checks sowie `concept`/`concept_relationship` (Vocabulary) für Auflösung und Versionspins. DEATH wäre `totenschein` (53.829 Zeilen), nicht begonnen.

---

## 3. Technisches Konzept

### 3.1 Schichten und Datenfluss

Jede Pipeline folgt derselben Schichtentrennung:

```
extract/  →  transform/  →  validation/  →  load/  →  reporting/
(SQL→DF)     (Kandidaten-     (Spalten-      (Dry-run   (Aggregat-
              zeilen)          vertrag +      /Execute)   berichte,
                               Guards)                     keine PHI)
```

Quer dazu: `shared/vocabulary/` (Mapping-Engine), `shared/*_mapping.py` (domänenspezifische Resolver/Gate-Adapter), `config/` (Settings, `.env`), `metadata/` (exportierte ORBIS-Metadaten). Beispiel VISIT_OCCURRENCE: `extract/visit_occurrence_postgres_extract.py` liest `fall` + `fall_status` als DataFrame → `transform/` baut 17-Spalten-Kandidaten mit `_concept_state` je Zeile → `validation/visit_occurrence_validation.py` prüft den Spaltenvertrag und lässt nur `load_ready`-Zeilen ins Laden → `load/` schreibt (Standard: Dry-run) → `reporting/visit_occurrence_report.py` liefert einheitliche `DQ mapping/metric/group`-Zeilen.

Spaltenverträge sind die einzige Source-of-Truth und liegen in `validation/`: PERSON 18, VISIT_OCCURRENCE 17, VISIT_DETAIL 19, CARE_SITE 6 (Installationsform, kein `organization_id`), CONDITION_OCCURRENCE 16 (bewusst v5.3-Installationsform). Runner ändern nie den Vertrag – sie konsumieren ihn.

### 3.2 Normalisierung problematischer Quellwerte

- **IDs** (`shared/person_identifier.py`): leading zeros sind Padding; Normalisierung auf vorzeichen-32-Bit-Int, Originaltext bleibt in `*_source_value`. Ganzzahlige Duplikat-ID-Gruppen werden komplett verworfen, nie „eine Zeile gerettet".
- **Daten**: day-first-Parsing (`31.12.1980`); fehlendes Geburts-/Entlassdatum wird nie imputiert.
- **Storno** wird als Ausschluss geführt (z. B. `storno_datum`, `stornoartid`).

### 3.3 Shared Mapping Engine (`shared/vocabulary/`)

- **`LocalMappingRegistry`** lädt `mappings/*.json` und erzwingt je Eintrag: `approval_status ∈ {approved, pending, rejected}`, nicht leere `provenance`/`vocabulary_version`, approved nur mit `reviewed_by` + ISO-`reviewed_at`. Mehrere Kandidaten für einen Schlüssel ⇒ `AMBIGUOUS` – Resolve wählt **niemals** ein Ziel aus.
- **`OrbisCatalogResolver`** (orbis_catalog.py:284–468), geordnete Kette: Feld-Bindung (nur `verified` gilt weiter) → Katalog-Lookup (`v_catalog_lang`) → Mapping-Key → Registry (nur `approved` + Katalog-Deckung) → Ziel-Concept-Prüfung (Standard „S", Domain, `invalid_reason`, Gültigkeit) → **Versionspin**: installierte Vocabulary-Version muss wörtlich gleich dem hinterlegten Pin sein (`vocabulary_version_mismatch` sonst Blocker). `concept_id` wird nur im Status `MAPPED` geliefert.
- **`ConceptLookup` + `VocabularyRepository`**: exakter ID/Code-Lookup gegen `concept`/`concept_relationship` (keine Textähnlichkeit), LRU-Cache, Batch-Lookups, read-only; `get_vocabulary_version()` ist das Pin-Prüfprimitive.
- **`ConceptMapper`**: löst Maps to (z. B. ICD10GM→SNOMED); mehrere gültige Ziele ⇒ `AMBIGUOUS`, nie Auswahl.
- **Contract-Validatoren** (`visit_detail_contract.py`, `care_site_contract.py`): lehnen Bindungen ohne Code-Feld/Provenienz, Pending-Kandidaten mit Zielconcept, Entscheidungen mit Approval-Feldern und Prepared-Changes mit Ausführungsvollmacht schon beim Laden der Config ab.

### 3.4 Gewaltenteilung: Resolver – Gate – Loader

- Der **Resolver/Adapter berichtet nur**: Im Shadow-Modus läuft die volle Resolution, aber `applied_to_transformation: false` – kein Concept erreicht einen Ladekandidaten.
- Der **Loader bekommt Konzepte ausschließlich aus signierten Approval-Gates**: `resolve_approved_visit_concept_rules`, `resolve_approved_visit_detail_concepts`, `resolve_approved_condition_concepts`. Jedes Gate prüft: Signaturfelder vollständig, Reviewer/Datum rollenübergreifend einheitlich, Scope-Bindung, und jedes Zielconcept gegen die installierte Vocabulary (Domain, Standard-Status, Gültigkeit, Versionspin).
- **Blocker sind maschinenlesbar** (`mapping_not_approved`, `reviewer_identity_missing`, `vocabulary_version_unverified`, `catalog_binding_not_verified`, `forbidden_visit_type_concept`, …); `activatable` ist das Gate-Boolean. Pending wird nie auto-apporoved; Tests erzwingen `reviewed_by ∈ {"user-provided", "Egor Porotikov"}`.
- **Keine Modul-Konstanten für Konzepte:** die ehemaligen VISIT-Konstanten (9201/9202/32817 …) sind entfernt; Transformer ohne injizierte Regeln setzen gar kein Concept (`rules=None`). Die 11-über-1-Präzedenz liegt in der Config, nicht im Code.

### 3.5 Datenbank-Sicherheit

- Jede Autopsie läuft über `extract/postgres_utils.read_only_connection` (**`SET TRANSACTION READ ONLY`**) mit `--row-limit` (Default 50); Engines über den Context-Manager `shared/db_engine.database_engine` (immer disposed).
- **Aggregat-Läufe können nicht schreiben** – die INSERT ist in jedem Runner nur aus dem Einzel-Datensatz-Zweig erreichbar. Schreiben verlangt gleichzeitig: `--execute` **und** ein domänenspezifisches `--authorize-single-*-load`-Flag **und** genau ein explizites `--person-id`/`--visit-id`/`--visit-detail-id` **und** `--row-limit 1`; der Pfad bricht ab, außer es bleibt genau eine gültige Quellzeile.
- **Loader sind Dry-run-Default und idempotent:** eine vorhandene Ziel-ID ist ein **Konflikt**, nie ein Identitätsbeweis – niemals UPDATE/Überschreiben. Parent-first-FK-Check (VISIT_DETAIL), Concept-0-Ablehnung, Transaktion mit Rollback.
- **PHI-Policy:** Aggregatberichte enthalten keine Patientenkennzeichen, Quellcodes oder Zeilenwerte; CSV-Reports trennen `dq_report_section = summary | record`.

### 3.6 Fehlersemantik: lieber stehen als schätzen

Unbekanntes, mehrdeutiges oder nicht gemessenes wird mit Concept **0/null** und eigenem Pending-Grund zurückgehalten: `local_mapping_pending_review`, `no_matching_concept_pending_review_cd_d5` (mehrdeutige ICD-Codes), `code_changed_or_removed_vs_reference_cd_d6a` (Titel-Gate-Hold, fail-closed), `parent_visit_absent_cd_d8`, `diagnosed_date_outside_catalog_horizon_plausibility_guard` (Datums-Wache). Ein „Vergessener" Fall wird so zu Exit ≠ 0 plus Grund, nicht zu einer stillen Fehlzuordnung.

### 3.7 Technologie, Runner, Tests

- **Stack:** Python 3.14, SQLAlchemy ≥ 2, psycopg 3 (binary), pandas, PyYAML, python-dotenv; OHDSI Standardized Vocabularies (installiert u. a. ICD10GM 2026, SNOMED 2026-02-01, Visit 20211216, Type Concept 20260202).
- **Runner:** je Pipeline ein Read-only-Standardläufer (`run_*_postgres_etl.py`, `--mapping-shadow|--mapping-mode`), Aggregat-Werkzeuge (`run_condition_occurrence_readiness.py`, `run_condition_icd_version_comparison.py`, `run_care_site_reconciliation.py`, `run_cross_table_validation.py`) und der Orchestrator `run_all_postgres_etl.py` (rein lesend, kein Write-Pfad).
- **Tests:** 638 unittest-/pytest-Fälle in <10 s gegen synthetische Fixtures und In-Memory-SQLite – laufen ohne `.env`, ohne Netz, ohne echte DB. Guard-Tests erzwingen die Sicherheitsgrenzen maschinell (CONDITION-Loader darf nicht existieren, keine CARE_SITE-Schreibpfade, keine Auto-Approval, Titel-Gate-Pflicht, Signatur-Integrität Datei ↔ Speicher). 11 PostgreSQL-Integrationstests sind opt-in und dürfen nie auf ein echtes Datenbank zeigen.

---

## 4. Die fünf wichtigsten Ergebnisse

1. **Vollständige, freigegebene Kette PERSON → VISIT_OCCURRENCE** inkl. Care-Site-Referenz, jeweils mit einem echten, verifizierten Einzel-Load. Care-Site-Abdeckung: 99,9918 % der klassifizierten Fälle (VISIT_OCCURRENCE), 99,9946 % im VISIT_DETAIL-Scope.
2. **Shared Mapping Engine mit Governance-Zwang:** Signatur (Wer/Wann), Provenanz, Versionspin und Scope je Zuordnung; Guard-Tests verbieten Auto-Approval, erfundene Freigabeidentitäten und unautorisierte Schreibpfade.
3. **CARE_SITE als vermessene No-Op geschlossen:** Reconciliation gegen 9.840 Zielzeilen ist clean (478/482 Einheiten aligniert, 4 negative Platzhalter bewusst fehlend) – statt eines überflüssigen Loaders.
4. **ICD-10-GM-Versionsprogramm:** 12 CD-Regeln, 22 bestätigte Katalogversionen ([21, 22, 24–43]), nicht abschaltbares Titel-Gate gegen Referenzkatalog 2026, Datums-Plausibilitätswache, BfArM-Originialabgleich für 2006; Version 23 nur über 4 namentlich freigegebene Code-Paare aktiv. Mapping-Abdeckung: 72,34 % aller Programm-Zeilen (74,89 % im freigegebenen Versionsband) – eine Abdeckungsquote, **keine** Freigabe und kein Load-Maßstab.
5. **638-Test-Suite in <10 s**, die die Sicherheitsgrenzen maschinell erzwingt (kein CONDITION-Loader, keine CARE_SITE-Schreibpfade, keine Auto-Approval, Titel-Gate-Pflicht).

---

## 5. Was vorführbar ist (alle read-only, ohne Patientendaten)

| # | Demo | Demonstriert |
|---|---|---|
| 1 | `python -m pytest tests` (ca. 10 s, keine DB) | 638 passed / 11 skipped; aktive Guard-Tests |
| 2 | `python run_visit_detail_postgres_etl.py --mapping-shadow --row-limit 5` | Governance-Herzstück: Shadow berichtet (`activatable: true, blockers: []`), schreibt nichts; mit `--mapping-mode approved` wird dieselbe Freigabe wirksam |
| 3 | `python run_visit_occurrence_postgres_etl.py --mapping-shadow --row-limit 50` | Konzepte kommen aus der signierten Registry (`applied_to_transformation: false`) |
| 4 | `python run_care_site_reconciliation.py --mapping-report` | Identitätsmapping verifiziert: 482 geprüft, 478 aligniert, clean |
| 5 | `python run_condition_occurrence_chain.py --person-limit 5 --mapping-mode approved` | Freigabe-Gate live: 22 Versionen bestätigt, Titel-Gate mandatory, writes = 0 |

**Nicht vorführen:** `run_person_etl.py` / `run_orbis_catalog_discovery.py` / `run_vocabulary_discovery.py` (kein argparse, laufen ungefragt los) und `run_person_load.py` (CSV-Schreibpfad ohne Einzel-Autorisierung).

---

## 6. Begleitende Dateien für ein Deep-Dive (max. 10)

1. `shared/vocabulary/orbis_catalog.py` – geordnete Resolution: Bindung → Katalog → Registry → Ziel-Concept → Versionspin
2. `shared/vocabulary/local_mapping.py` – Signatur-, Provenanz- und Ambiguitäts-Zwang je Mapping
3. `shared/condition_occurrence_mapping.py` – CONDITION-Approval-Gate, Titel-Gate (nicht abschaltbar), 32817-Verbot
4. `mappings/condition_occurrence_mapping.json` – Freigabezustand als maschinenlesbare Dokumentation
5. `shared/visit_occurrence_mapping.py` – wie eine Signatur in Transformer-Regeln übersetzt und gegen die Vocabulary geprüft wird
6. `transform/condition_occurrence_transform.py` – CD-Regeln als Code; Standard `rules=None` ⇒ kein Concept
7. `load/visit_detail_load.py` – Muster-Loader: Dry-run-Default, Parent-first-FK, Concept-0-Ablehnung, bestehende ID = Konflikt
8. `extract/postgres_utils.py` + `shared/db_engine.py` – Read-only-Schicht als Grundlage aller Nachweise
9. `docs/condition_concept_approval_record.md` – Dossier-Prinzip: Regeln, namentliche Bestätigungen, Versionsentscheidungen
10. `tests/test_condition_code_confirmations.py` – Guard-Test-Kultur in einem File

---

## 7. Ehrliche Grenzen und Restrisiken

- **Bulk nie getestet:** Kein Massendurchlauf für irgendeine Tabelle; Load-/Skalierungskonzept ist ein eigenständiger nächster Schritt.
- **VISIT_DETAIL gegen `dev_omop` ungetestet**; Herkunft der vorhandenen Zeile 10518 ungeklärt (vor jedem Load zu klären).
- **CONDITION ohne belastbare Elternbesuche** (CD-D8: im heutigen Sample 180/180 Zeilen `parent_visit_absent`) – der erste Load braucht erst einen parentseitigen VISIT_OCCURRENCE-Load.
- **Offene Fachentscheidungen:** Visit-Codes 0/9/10/12/13/20/25 (3,73 %), staytypeid-Bindung, mehrdeutige Codes (677.936 aktive Zeilen), domänenfremde Codes (15,25 %), CD-D7 Status NULL, Versionen 10/20/23, Terminologie Care-Site.
- **Single-Reviewer-Bündelung:** Alle Freigaben liegen bei einer namentlich zeichnenden Person (Egor Porotikov).
- **Veraltete Berichte:** Das Readiness-Tool meldet weiterhin „decisions_open=12" (hartkodiert im Analyse-Bericht `shared/condition_mapping_analysis.py`); maßgeblich ist das signierte Gate in `shared/condition_occurrence_mapping.py` (status=approved, activatable=true). Richtung fail-closed, aber irreführend.
- **Sicherheitspfad:** `run_person_load.py` schreibt eine CSV mit nur `--execute` – gegen das Datalake tabu.
- **Kein CI/Linter** im Repo. Der Stand der CONDITION-Arbeit ist seit 22.12. committet (`6d57b8f`), Working Tree clean.

---

## 8. Nächste Schritte (Vorschlag)

1. Herkunft `visit_detail`-Zeile 10518 klären.
2. Autorisierter VISIT_OCCURRENCE-Einzel-Load eines Falls mit bestätigter ICD-Version (Eltern-first).
3. Danach VISIT_DETAIL- und CONDITION-Einzel-Load, jeweils mit eigener namentlicher Autorisierung; CONDITION-Loader-Bau erst nach separater Freigabe.
4. Readiness-Gate-Bericht und README auf den Signierungsstand ziehen; `staytypeid`-Bindung und unklassifizierte Visit-Codes zur Fachentscheidung vorlegen.
5. DEATH-Quellenanalyse (`totenschein`, 53.829 Zeilen).
6. Bulk-/Load-Konzept als eigenen Projektabschnitt planen (Freigaben ✓, Mechanik ✓, Masse ✗).

---

## 9. Erwartete Fragen, kurze Antworten

- **„Warum erst 1 Datensatz geladen?"** Governance zuerst: Jede Beladung ist eine autorisierte Einzelentscheidung; Bulk war nie freigegeben und ist bewusst nicht getestet.
- **„Woher die care_site-/person-Zeilen?"** Vorbefüllung extern, von uns nur verifiziert (Reconciliation clean); unsere ETL schreibt dort bewusst nichts (CS-D7).
- **„Was heißt 72,34 %?"** Anteil der Diagnosezeilen, die unter den erteilten Freigaben maschinell sicher zuordenbar wären – keine Freigabe, kein Ladezustand.
- **„Ist ICD 2006 frei?"** Nein – nur die 4 freigegebenen Code-Paare; die Version bleibt pending.
- **„Wer prüft die Mappings?"** Ein namentlich zeichnender Reviewer; Tests verbieten jede andere Freigabeidentität und jede Auto-Approval.
- **„Wie skalierbar?"** Mechanisch vorbereitet (Batching, Caches, Read-only-Autopsie großer Mengen), fachlich und skalierungstechnisch ungetestet.
