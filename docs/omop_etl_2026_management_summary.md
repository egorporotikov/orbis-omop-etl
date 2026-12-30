# Management Summary — ORBIS → OMOP ETL, Jahresabschluss 2026

**Stand 30.12.2026 · einseiter · Detailnachweise: `docs/omop_etl_final_report_2026.md`**

Das Projekt überführt Patientendaten des ORBIS-KIS (PostgreSQL) in das
OMOP CDM v5.4. Jeder klinische Begriff wird ausschließlich über eine
signierte Mapping-Registry mit namentlicher Fachfreigabe übernommen;
unklare Zuordnungen bleiben dokumentiert zurückgestellt. Schreibzugriffe
sind technisch auf kontrollierte Einzeldatensätze mit Doppel-Autorisierung
begrenzt; Massenimporte existieren bewusst nicht. Qualitative Aussagen
beruhen auf einem Integrationslauf mit 100 Patientinnen/Patienten in einer
**isolierten Docker-Testdatenbank** sowie dem offiziellen OHDSI
Data Quality Dashboard; der Produktiv-Data-Lake wurde für Messungen nie
beschrieben.

## Die 10 wichtigsten Ergebnisse

1. **Fünf OMOP-Zieltabellen funktionierend:** PERSON 100 · VISIT_OCCURRENCE
   747 · VISIT_DETAIL 2.902 · CONDITION_OCCURRENCE 4.092 (Testkohorte);
   CARE_SITE 9.840 als eingespielte Identitätskarte (kein Lader).
2. **Ladepfad sicher:** parent-first in einer Transaktion je Patient;
   Rollback- und Idempotenzverhalten im Test nachgewiesen; 0 abgewiesene
   oder fehlgeschlagene Patienten im 100er-Lauf.
3. **Validator 100/100:** jeder Patient post-load quell→ziel validiert,
   ohne Befund (Exit 0).
4. **Abdeckung im freigegebenen Scope 100 %:** Personen, abgeschlossene
   stationäre Hauptfälle (lid 11), datierte Detailaufenthalte — jeweils
   vollständig übertragen.
5. **Diagnose-Coverage 69,6 %** (4.092/5.883): die 1.791 nicht geladenen
   Diagnosen sind **lückenlos regelbasiert erklärt** — 1.236 Fachentscheidung
   „außerhalb Condition-domain nicht laden" (Option A), 246 Titel-Gate,
   232 echte Mapping-Lücken, 50 ICD-Versionssperre 2006, 27 Datumsdisziplin;
   0 technische Fehler.
6. **OHDSI DQD erstgefahren (2.384 Checks):** 409 bestanden, 26 Fehlschläge —
   davon 23 nur wegen teilinstalliertem CDM; **3 reale Befunde**, alle
   aufgelöst (1 Vokabular-Installationsartefakt, 2 dokumentierte
   NULL-/0-Vertragspolitik). Als Qualitätsquote sind die Rohzahlen bewusst
   **nicht** interpretierbar.
7. **Table-Level-Audit: 0 echte ETL-Fehler** — 0 Pflichtfeldverletzungen,
   0 verwaiste Zeilen, 0 ungültige Concept-Referenzen, 0 Plausibilitätsfehler.
8. **820 Regressionstests grün** (inkl. Guard-Tests, die Freigabe-, Dedup-
   und Schreibschutzregeln maschinell erzwingen); 15 geschützte
   Integrationstests separat.
9. **Häufigste Rückstellungen:** Z-Kapitel 64,2 % der Diagnose-Lücke;
   größte Hebel der Inhaber-Queue: ICD-2006-Paarpaket (+50), lid-13-Freigabe
   (+81 sofort), Domänen-Öffnung (Option A, archivid). Theoretische
   Coverage-Obergrenze 78,5 % — **nur** nach namentlichen Freigaben,
   nicht erreicht und nicht approximiert.
10. **Keine offenen technischen Mängel; Projekt 2026 vorläufig
    abgeschlossen.** Weitergabe 2027 = reine Entscheidungsqueue (D1–D8),
    jede Entscheidung an namentliche Signatur gebunden; Commits nur auf
    Inhaberweisung.

*Daten- und Persönlichkeitsschutz: alle Berichte führen ausschließlich
Aggregate; keine Patientenidentifikatoren, keine Zeilenstichproben.*
