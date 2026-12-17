# AREV2 Architecture

## Ziel

AnalyzerResultExtractorV2 bleibt eine eigenstaendige Windows-Anwendung fuer PDF-basierte Analyse-Extraktion. Gleichzeitig stellt das Repo klar abgegrenzte Python-APIs bereit, damit spaetere Konsumenten dieselbe Pipeline ohne Direktimporte in interne Module nutzen koennen.

## Laufzeitbild

Der Import, die strikte Regelprüfung und die Archivprüfung verwenden dieselben
Assayabschnitte. Zum Messkopf gehören der vollständige Titel, Platte/Zeit,
Anwender/Datum und die zugehörige `Test:`-Zeile. Die zusammenhängenden Titelzeilen
müssen zusammen exakt den Namen der `.asy`-Datei ergeben. Der optionale Status
darf neben einem Titelteil oder in einer eigenen Zeile direkt vor oder nach
dem Titel stehen. Der Abschnitt beginnt mit der ersten zugehörigen Zeile.
Der Abgleich verändert weder Text noch Offsets und reicht nicht über Seitengrenzen.
Ein vollständiger Messkopf am Anfang einer späteren PDF-Seite setzt den
unmittelbar vorherigen Assay fort, wenn höchstens Titelumbruch oder Statusposition
variieren. Eine Seite ohne neuen Kopf gehört weiterhin zum laufenden Abschnitt.
Stehen Platte/Zeit und Anwender/Datum zusammen ohne Testzeile oder explizite
Kennung, stoppt der Import vor der Speicherung. Die Seitenangabe zählt auch
leere Seiten mit. Ohne Seitenbeleg, bei abweichenden
Messdaten oder nach einem anderen Assay werden doppelte Kennungen nicht vereinigt.
Seitenanfänge sind zusätzliche Positionsangaben und ändern weder den normalisierten
Text noch die für frühere Neuanalysen eingefrorenen Grenzen und Prüfsummen.

```mermaid
flowchart LR
  PDF[PDF Input] --> Parser
  Parser --> Normalizer
  Normalizer --> AssayChooser
  AssayChooser --> RuleResolver
  RuleResolver --> ContentSplitter
  ContentSplitter --> Extractor
  Extractor --> DbWriter[SQLite]
```

Neue Importe und der V2-Autorentest verwenden gemeinsam `contentsplitter.api.split_assay_sections`: verankerte Dokumentköpfe statt editierbarer Regel-Anzeigenamen, kanonischer ID-Abgleich und belegte normalisierte Text-Offsets. Vierstellige Hex-Kennungen begrenzen auch unbekannte Assays; andere Kennungen nur aus der vorhandenen Konfiguration bzw. dem getesteten Entwurf. Die wirksame Sonderkey-Menge ist Teil der V2-Nachweisbindung und wird vor Aktivierung unter dem Lifecycle-Lock erneut geprüft. Alte case-sensitive Splitter-/Chooser-Aufrufe und die Neuanalyse historischer eingefrorener Offsets bleiben kompatibel. `prepare_draft_discard`/`discard_draft` prüfen genau die bestätigten Datei-/Nachweis-Hashes unter Lifecycle- und Draft-Lock; sie ändern keinen anderen Lifecycle-Bestand.

Der direkte RuleSuite-Arbeitsplatz nutzt ein Feld-/Markierungsraster, einen mittigen Text/Original-PDF-Wechsel und das rechte Formular. `RuleSuiteController` liest eine begrenzte Bytes-Aufnahme und bindet deren SHA bereits beim Textladen; Textableitung und der vorhandene begrenzte `application.pdf_preview`-Renderer arbeiten nur auf kurzlebigen Aufnahmen dieser Bytes außerhalb des Tk-Threads. Direkte Original-PDFs benötigen weder Report-ID noch ResultStore; auch ohne erkannten Assaytext bleibt die echte Originalansicht verfügbar. Datei-/Kontext-/Anfragewechsel verwerfen alte Antworten. Der lokale modale Regex-Baukasten bleibt an das aufrufende Formular gebunden und schreibt keine Draft-Datei.

- Orchestrator: `src/jobcontroller/api.py`
- Headless Queue: `src/watchdog/api.py` + `src/jobqueue/api.py`
- Processing (Queue/Worker-Orchestrierung): `src/processing/api.py`
- Import-Instanz / Watch-Archiv / Recovery: `src/ingestion/api.py`
- Desktop Use Cases (neue Views): `src/application/api.py`
- Rule Authoring: `src/rulesuite/api.py`
- Assay-Kandidaten (read-only): `src/assaycandidate/api.py`
- Ergebnisvalidation (append-only): `src/resultvalidation/api.py`
- Runtime/Pfade: `src/runtime/api.py`

Das optionale Monatsarchiv (2.4.0) bleibt beim Ingestion-Owner. `ResultsController`
liefert storegebundene PDF-/SQLite-/Validierungsnachweise, Ingestion erstellt
schreibfreie Vorschauen und führt die bestätigten Kopier-/Entfernungsschritte mit
exklusivem Journal und Wiederaufnahme aus. Der Monatsmodus scannt nur lose
Dateien; Eingang und Archivstamm dürfen identisch sein. Verifizierte neue
PDF-Orte stehen separat unter `storage/ingestion/locations`; historische
Ergebnisse, Jobbelege, Regelprüfnachweise und Originalpfade bleiben unverändert.
Tk orchestriert diese Datei-/PDF-Arbeit ausschließlich über Hintergrundaufträge.
Bedienvertrag: [Monatsarchiv und Wiederfinden](MONTHLY_ARCHIVE.md).

## SQLite-Ausgabe, Validierung und historische Evidenz (Paket 3a)

Owner bleibt `src/jobcontroller`; es gibt keinen neuen Persistenzowner, CLI-Pfad oder Planstand.

- Jede neue Verarbeitung verwendet ausschliesslich SQLite. `both` und `excel` sind akzeptierte Kompatibilitaetseingaben und werden vor Verarbeitung zu `sqlite`. Direkte unbekannte `submit`-Modi liefern `FAILED`; Runtime-/Worker-Konfigurationen fallen auch bei unbekannten Werten sicher auf SQLite zurueck. Desktop-Settings weisen unbekannte Werte weiterhin ab.
- Alle Assays werden vor dem ersten Sink extrahiert. Ein atomarer `output_plan` Version 2 mit `output_mode=sqlite` und `sqlite_status=pending` wird vor dem ersten SQLite-Side-Effect gespeichert. Derselbe vollstaendig identifizierte Versuch (`job_id`, PDF-Hash, Block-Hash und Payload) liefert beim Wiederanlauf den vorhandenen `run_id` als `already_persisted`. Ein anderer Job mit gleicher fachlicher Identitaet erzeugt weiterhin `duplicate_pending` mit Ledger-Referenzen. Auch dieser Fall hat ausschliesslich einen SQLite-Sink.
- `excel_status=not_required` und `export_retry_available=false` bleiben Kompatibilitaetsmetadaten. Neue Plaene haben kein Excel-Ausgabeziel. Erfolgreiche SQLite-Verarbeitung setzt Job und Queue auf `DONE`; Watch-PDFs duerfen dann unabhaengig von spaeterer menschlicher Validierung archiviert werden. SQLite-Fehler bleiben `FAILED` und archivieren nicht.
- `src.resultvalidation` bleibt alleiniger append-only Owner menschlicher Erstvalidation und Korrektur. `ResultsController` gibt den gespeicherten Datensatz zurueck (`excel_export_status=not_required`, leerer Exportfehler) und ruft keine Excel-Freigabe auf. Extrahierte Runs und eingefrorene Plaene werden dabei nicht geaendert.
- Vorhandene Arbeitsmappen und historische Ausgabeplaene bleiben unveraendert. V2-, unversionierte und unbekannte historische Plaene sind Diagnose-Evidenz; `retry_kind=retired` bietet keine ausfuehrbare Excel-Wiederholung. Die alten oeffentlichen `release_validated_run`-/`retry_excel_export`-Aufrufe liefern `SKIPPED` mit `reason=excel_export_retired`, ohne Plan-, Workbook- oder Lock-Schreibzugriff. Bereits `DONE` bleibt bei `submit` `SKIPPED: already_done`; andere historische Exportplaene liefern `FAILED: historical_output_plan_read_only`, ohne Export, Re-Extraktion, Migration oder Abschluss. Das wird nicht als `PENDING` wiederholt; der gemeinsame Processing-Retry weist diese Plaene ab.
- `excel_rules`, historische Schemata/Leser, `openpyxl` und der Writer-Modulvertrag bleiben fuer Kompatibilitaet erhalten. Neue Produktablaeufe rufen den Excel-Writer nicht auf. Das Original-PDF bleibt Pruefquelle; ein spaeterer PDF-Nachweis ist nicht Teil von Paket 3a.

## Echte Neuanalyse und Ergebnisrevisionen (Paket 3b)

`src.dbwriter.api` besitzt zusaetzlich die append-only Tabellen
`run_source_provenance`, `run_result_revisions`, `run_result_selections` und
`run_identity_aliases`. Die komponenteneigene Migration ist additiv,
transaktional und idempotent; Original-Runs, alte Jobdateien und eingefrorene
Ausgabeplaene bleiben unveraendert. Originalwerte sind Revision 0. Nur eine
ausdrueckliche ganze Auswahl macht eine neue Revision wirksam; sie validiert
keine Messung. Ein weiterer Analyseversuch ersetzt einen offenen Kandidaten
durch eine neue Revision mit Vorgaengerreferenz, ohne die alte Evidenz zu aendern.

`src.resultstore` projiziert ausschliesslich lesend den gewaehlten Stand samt
Kandidaten, Auswahlhistorie und Auswahlkennung. Filter, Chargen und Berichte
verwenden diese Projektion. Auch einzelne Arbeitslistenzeilen erhalten die
kanonische Report-ID aus derselben Gruppierung; Legacy-Cluster werden nicht
nochmals im Controller berechnet. `limit=None` liefert die vollstaendige
Population. Unbekannte/defekte Revisionsstaende sind sichtbare Klaerfaelle und
duerfen keine stillschweigende Originalfreigabe bewirken.

`src.jobcontroller.api.reanalyze_run` friert den aktiven Regelstand mit den
exakten, einmal gelesenen UTF-8-Bytes/SHA-256 ein und verwendet das urspruengliche
Geraet. Ingestion loest die aktuelle Original-/Archiv-PDF auf. Vollstaendiger
PDF-Hash, Normalisierungs-/Block-Hash und genaue Blockposition belegen die Quelle.
Gewoehnliche P3a-Runs lassen sich aus ihrem unveraenderten Ausgabeplan,
eingefrorenen Assay-Deskriptoren und Block-Hash rekonstruieren. Fehlende oder
mehrdeutige Nachweise fuehren zu Nacharbeit; eine aktuelle Assay-Bezeichnung
ersetzt keine historische Quellenzuordnung. Neue Erstverarbeitung parst eine
verifizierte temporaere PDF-Kopie und prueft den Live-Quellhash vor dem ersten
Sink erneut; sie speichert die genaue Quellen-/Regelprovenienz.

Reanalyse-PDF-Arbeit laeuft ueber die bestehenden Parser-/Normalizer-/Splitter-/
Extractor-APIs im Hauptthread eines frischen `spawn`-Prozesses. Eine gemeinsame
Sperre begrenzt auf einen solchen Prozess, 20 s inklusive Wartezeit, danach
terminate/kill mit hoechstens einer Sekunde Bereinigung. Grenzen: 128 MB PDF,
1000 Seiten und 8 MB serialisiertes Vergleichsergebnis. Es gelangen keine
MuPDF-Objekte oder Datenbankverbindungen in Application/Tk. Die P2-Vorschau bleibt
prozessisoliert und behaelt ihre eigenen Generation-/Seiten-/Zoom-Sicherungen.

Kandidat, Auswahl und Validation pruefen unter `BEGIN IMMEDIATE` erneut den
wirksamen Stand und dessen Verarbeitung/Validation. Der gemeinsame lesende
JobController-Abschlussguard prueft Job und vorhandene Queue; sein
`list_jobs(create_missing=False)` legt keine Verzeichnisse an. Bei Legacy-Runs
ohne historische Verarbeitungsevidenz bleibt der bisherige Direktaufruf fuer
eine unberuehrte Originalauswahl kompatibel. Neue Provenienz und Desktop-Aktionen
tragen den expliziten Projektkontext. Teure Analyse erfolgt ausserhalb der
Transaktion; beim Publizieren wird die Berechtigung wieder geprueft.

`src.resultvalidation.api.list_run_validations_readonly` erzeugt weder Schema
noch Schreibsperre und ist unter einer aeusseren Writer-Transaktion verwendbar.
Die alten Leser behalten ihren schemaerzeugenden Kompatibilitaetsvertrag.
Validationen binden `revision_id`, `selection_id` und `selection_token`; alte
Eintraege bedeuten Originalrevision 0. Nach einer Analyse/Auswahl ist eine
explizite, zur angezeigten Messung passende Kennung erforderlich. Offene
Kandidaten, veraltete Kennungen und jedes leere konfigurierte Feld sperren die
Validation. Sowohl alte als auch neue Auswahl erfuellen alle Feldschluessel des
eingefrorenen aktuellen Regelwerks, unabhaengig von `required`. Ein vollstaendiger
Altstand darf einen fehlgeschlagenen, quellenbelegten Kandidaten ausdruecklich
ablehnen; ein ungepruefter Rueckfall erfolgt nie.

Die vorhandenen `ResultsController`-/`ValidationView`-Owner organisieren
Mehrfachauswahl und sequenzielle Hintergrundanalyse. PDF, Vergleich und Auswahl
folgen der fokussierten markierten Zeile. Der Vergleich enthaelt alle alten/neuen
Felder und Metadaten; `Alte Werte behalten` und `Neue Werte uebernehmen` fuehren
zur getrennten Erstvalidation zurueck. Jede Aktion erhaelt die beim Anzeigen
erfasste Datenbank und Kennung. Vier Controller bleiben bestehen; die ausdrücklich freigegebene Statistik-Navigation ergänzt die siebte View.

## Modulgrenzen

### Versionierte Geräte- und QC-Autorität (P4/P5)

`src.qualitycontrol.api` ist der einzige Geräte-/QC-Owner im selben effektiven
SQLite-Speicher wie Results. Genau fünf eigene Tabellen halten Schema-/
Migrationsnachweis, vollständige Inventarversionen, vollständige Profilversionen,
Chargenrevisionen und unveränderliche Analyse-/PDF-Nachweise. Schreibaktionen
verwenden `BEGIN IMMEDIATE`, eindeutige Vorgänger und Anfragekennungen. Lesen
verwendet ausschließlich `mode=ro` und erzeugt weder Datenbank noch Schema;
Änderungen bestehender Speicher öffnen mit `mode=rw` ohne Neuanlage bei Dateirennen.

`config/devices.json` wird nur bei ausdrücklich gewählter Übernahme gelesen,
hashgeprüft und gemeinsam mit der vollständigen historischen Gerätepopulation
transaktional übernommen. Originalbytes und historische Ergebniszeilen bleiben
unverändert. Fehlende Altgerätedaten werden sichtbar unvollständig geführt;
Namen/SN/LNR/EVA werden nicht erfunden. Neue Geräte brauchen einen Namen und
mindestens SN, LNR oder EVA. Runtime-Gerätefunktionen behalten ihre bisherigen
Positionsargumente und verlangen zusätzlich den ausdrücklich erfassten
`store_spec`. Lazy Imports verhindern den ResultValidation/JobController/Runtime-
Importzyklus. QC importiert weder Runtime noch Application. Vor Einrichtung bleibt
`DEFAULT_DEVICE` als sichtbare unvollständige Import-Kompatibilitätskennung;
explizite historische IDs werden ohne Registrierung aufgelöst. QC verlangt eine
verwendbare Inventaridentität. Historische DONE-Jobs bleiben auch bei unlesbarem
QC-Speicher übersprungen; neue Auflösungsfehler liefern kontrolliert FAILED.

Profile speichern stabile Kontrollkennungen und vollständige IST/SOLL/MIN/MAX-
Zuordnungen, explizites Messdatumsfeld/-format, Dezimalpunkt oder Dezimalkomma
ohne Tausendertrennung, Einheit, Anwendbarkeit/relative Grenze, optionale SD,
Analysenlauf-Feld und `classic-six-v1` samt Regelauswahl. Profile und Chargen
werden versioniert, niemals überschrieben. Messwerte bleiben roh erhalten;
ungültige Zahlen/Daten und Ziel-/Einheitenkonflikte werden ausgeschlossen und
benannt. Extrahierte Uhrzeiten bleiben erhalten. Gleichzeitige Messungen erhalten
keine erfundene Messreihenfolge; deterministische Listenreihenfolge ist kein
wissenschaftlicher Reihenfolgenbeleg.

Optional kann eine neue Profilfassung `measurement_time_field` und
`measurement_time_format` gemeinsam angeben. Fehlen beide oder sind beide leer,
bleibt die alte normalisierte Profilform exakt ohne zusätzliche Schlüssel.
Teilbelegung und ein bereits zeitbehaftetes Datumsformat sind im getrennten
Modus unzulässig. Das Zeitformat verlangt %H/%M, optional %S, ohne Datum,
Locale- oder Zeitzonendirektiven. Nur der neue Quellenzweig parst die explizite
Uhrzeit streng mit Roundtrip und kombiniert sie mit dem extrahierten Datum.
Fehlend/leer ergibt `measurement_time_missing`, ungültig
`measurement_time_invalid`, jeweils `measured_at=None` und Ausschluss ohne
Fallback. Nur dieser Zweig ergänzt `measurement_time_raw` im Quellenbezug und
setzt `order_is_explicit=True`. Der bisherige Datums-/kombinierte Zeitstempelweg,
gleiche-Zeit-Barrieren und vollständige Manifest-/Head-/Stale-Guards bleiben.
Das bestehende Profildialog-Formular lädt/speichert die optionalen Felder mit
derselben assaybezogenen Feldauswahl; es gibt keine automatische ZEIT/time-Wahl,
keine Migration, keine Schema-, Statistik- oder SD-Definitionsänderung.

Quellen kommen aus `list_result_runs(limit=None)` und
`list_run_validations_readonly`. Nur vollständige, lesbare, ausgewählte Ergebnisse
mit einer eindeutigen passenden wirksamen menschlichen Validierung werden
eingeschlossen. Leere alte Bindungskennungen gelten nur für unberührte
Originalrevision 0. Das Manifest enthält die vollständige beobachtete Population
einschließlich Ausschlüssen, Roh-/Dezimalwerten, Datumswerten, Ergebnis-/Auswahl-/
Validierungskennungen, Quellhashes und vollständiger Konfiguration. Getrennte
Owner-Lesevorgänge sind kein atomarer Latest-Snapshot: genau dieses Manifest
definiert die Population und wird vor Publikation unter dem QC-Schreiblock erneut
geprüft.

Chargenidentität ist Gerät/Assay/exakte extrahierte Kit-Charge, Beginn das älteste
geeignete Messdatum. Abschluss verlangt eine andere neuere validierte Charge
mit Datumsnachweis, passende Quellen-/Konfigurationskennungen sowie ein bereits
geliefertes eingefrorenes Modell und PDF mit Prüfsumme. Nachweis und Abschluss
werden atomar gespeichert; Fehler lassen die Charge offen. Späte Werte brauchen
eine begründete Wiederöffnung mit neuer Chargenrevision; frühere PDFs bleiben
bytegenau lesbar. Manuelle SD und ausdrücklich bestätigte validierte
Referenzserien werden eingefroren. P5 bewahrt diese rohen Referenzen unverändert
und ergänzt berechneten Mittelpunkt und Stichproben-SD im Analysemodell. Ohne
verwendbare SD bleibt SD-Auswertung unverfügbar.

SettingsController/SettingsView verwalten Geräte und Profile; ResultsController
und die eigene StatisticsView organisieren die Chargen-/QMMA-Arbeit. Dialoge zeigen benannte Fachfelder, Kontrollen und Regel-Feldauswahl;
Speichern bleibt bei kleinen Fenstern erreichbar. Datenbankzugriffe und
Quelllisten laufen über `TkTaskRunner`. Mutationen sind an angezeigten Speicher
und Version gebunden; verspätete Antworten werden verworfen. Es gibt weiterhin
vier Controller, vier Servicefelder und acht Views. Statistik organisiert
**Mit PDF abschließen**, explizite Nachfolgechargenwahl, historische
Nachweisfassungen und Export an einen neuen Dateinamen.

### Unveränderliche Analyse und PDF (P5)

`qualitycontrol/analysis.py` berechnet mit Decimal. QMMA ist
`sqrt(sum((IST-SOLL)^2)/n)`; der relative Wert verlangt einen positiven,
konsistenten SOLL-Wert. Ziel-/Einheitenkonflikte und leere Populationen sind
unverfügbar. Grenzentscheidungen verwenden ungerundete Quadratevergleiche;
Gleichheit überschreitet die Grenze nicht. QMMA ist unabhängig von SD. Manuelle
SD verlangt einen positiven endlichen Wert; bestätigte Referenzserien verwenden
ausschließlich eingefrorene Messwerte, deren Mittelwert und Stichproben-SD
(`n-1`, mindestens zwei Werte). MIN/MAX erzeugen keine SD; SD null ist unverfügbar.

`arev2-qc-analysis-v2` verlangt belegte SD-Herkunft. Der lesende QC-API-Resolver
`get_sd_reference_context` bindet Referenzhash, Herkunftsprofil/-hash und
gegebenenfalls die vollständig belegte Chargenhistorie an das zusätzliche
Modellfeld `sd_reference_context`. Neue manuelle Referenzen frieren ihre
Profilfassung vor Bildung der Referenzkennung ein. Bereits eingefrorene
Referenzen werden exakt übernommen; es gibt keine Migration oder Änderung
alter Referenzen/Profile. Ältere manuelle Referenzen ohne direkten Profilbezug
brauchen eine vollständige, zusammenhängende Historie ihres Entstehens.

Der Vergleich umfasst stabile Profil-/Geräte-/Assay-/Kontrollidentität, IST-Feld,
Zahlengrammatik und effektive Einheit/Einheitenfeld. Namen, Datumsformat,
Gruppierung, Regeln, relative Grenze, SOLL und MIN/MAX definieren keine SD und
sperren sie nicht pauschal. Fehlende Herkunft oder eine andere Messwertdefinition
liefert SD-unavailable mit Grund, ohne QMMA zu deaktivieren. Origin-Kontext wird
beim Lesen gegen den aktuellen Chargenstand erneut geprüft; bestehende
Speicher-/Quell-/Abschlussguards bleiben. `analyze_lot` bleibt reine Mathematik.
Gespeicherte unterstützte v1-Modelle werden weiterhin ohne ergänzte Standardfelder
oder Neuberechnung gelesen und mit ihren originalen PDF-Bytes exportiert.

`classic-six-v1` verwendet strikt `>1`, `>2`, `>3` SD. Das aktuelle
2-SD-Prüfsignal gilt unabhängig von der Regelauswahl; `1_2s` schaltet nur die
Warnanzeige. R4s verlangt in demselben belegten Analysenlauf einen Wert über
+2 SD und einen unter -2 SD. Längsfolgen bleiben je Kontrolle/Parameterfassung;
gleichdatierte oder identische Zeitstempel ohne belegte Ordnung und bekannte
unbrauchbare Beobachtungen unterbrechen betroffene Historienfenster. Importzeit,
Kennungen und Listensortierung ersetzen keine Messreihenfolge. Es gibt keine
günstige Teilmengenauswahl oder kontrollübergreifende Längspoolung. Fehlende
SD/Ordnung/Gruppierung werden mit Gründen sichtbar; menschliche Validation
bleibt unabhängig.

`QCAnalysis` hält nur kanonisches JSON und SHA-256 unveränderlich. Sein Modell
enthält das vollständige Manifest, unveränderte rohe SD-Referenzen, berechnete
Serien, Diagramm, Befunde, Nichtverfügbarkeitsgründe, Zählungen und
Verfahrens-/Referenzfassungen. UI und PDF verwenden dasselbe Diagrammmodell.
Historische/geschlossene Nachweise werden aus gespeicherten Modellen geladen,
niemals mit heutigen Quellen neu berechnet. Eine offene Analyse wird vor
Abschluss gegen neu erfasste Quellen und Konfiguration geprüft.

`qualitycontrol/pdf_report.py` rendert außerhalb des Datenbank-Schreiblocks in
einem frischen `spawn`-Prozess; nur dessen Hauptthread importiert/verwendet
MuPDF. Ein globaler Slot begrenzt auf einen QC-Renderer. Budget einschließlich
Slotwartezeit: 25 s, danach terminate/kill mit höchstens 1 s Zusatzbereinigung.
Grenzen: 16 MiB Modell, 50.000 beobachtete Punkte in der Analyse, 200 PDF-Seiten,
64 MiB PDF, 4 KiB Prozessmetadaten. Dateibasierter Austausch vermeidet einen
vollen Pipe-/Queue-Puffer. Der Kindprozess prüft die echte PDF erneut; Eltern
prüfen Größe/Hash/Identitäten. Lange Tabellen werden paginiert, unbeherrschbarer
Inhalt liefert einen kontrollierten Fehler. Anschließend prüft P4 `close_lot`
Quellen/Konfiguration erneut und speichert PDF und Abschluss atomar. Rendering-
oder Konfliktfehler lassen die Charge offen. Export prüft gespeicherte Hashes
und erstellt standardmäßig ausschließlich eine neue Datei mit den archivierten Bytes.

Die aktuelle Darstellung `arev2-qc-pdf-v2` beginnt für jede Kontrolle eine eigene
Seite: Diagramm, QMMA/SOLL/SD/Referenzumfang, Grenzen, konkrete Befunde und nur
ihre Einzelwerte. Fortsetzungsseiten behalten Kontrolle, vollständigen Assaynamen
und Kit-Charge im Kopf. Datum allein erzeugt weder in der Tabelle noch an der
Achse eine scheinbar erfasste Uhrzeit. Anwender stammt aus dem eingefrorenen
Quellenpayload (`ANWENDER` oder öffentlicher Legacy-Alias `user`), Validierer und
UTC-Zeit ausschließlich aus dem zu Run/Revision/Auswahl passenden Nachweis.
Widersprüche oder fehlende Bindungen werden sichtbar statt geraten.

`include_explanations=False` bleibt im bestehenden Render-/Exportpfad der
Standard. Beim Export bedeutet das unveränderte Archivbytes. Die optionale
Druckfassung rendert nur das gespeicherte Modell und hängt Legenden,
Interpretation und Verfahrensdetails an; sie schreibt weder DB noch Modell oder
alte PDF um. Der Bool-Modus wird beim Spawn und in den Rückgabemetadaten geprüft.
Alte v1-Nachweise bleiben exakt exportierbar und können bei unterstütztem Modell
als separate erläuterte Druckfassung dargestellt werden.

Assaynamen sind Präsentationsdaten im bestehenden Application-Owner. Der
ResultsController bevorzugt die tatsächlich ausgewählte Revision, sonst den
Original-Provenienzstand; anschließend gespeicherte öffentliche Job-Evidenz
(Writer vor Splitter), zuletzt den aktiven Katalog über RuleSuiteController.
Eine offene Kandidatenrevision benennt den aktuellen Stand nicht um. Namen werden
in additiven DTO-Feldern bzw. `ReportAssayGroup.assay_display_label` geführt;
technische Schlüssel bleiben Identitäten, Filter und versteckte Tabellenwerte.
Fehlende Namen heißen ausdrücklich "Assayname fehlt", Dateihinweise bleiben
"Namenshinweis". Gleichnamige Auswahleinträge sind über ihren Index gebunden.
Neue QC-Modelle frieren Namen separat in `presentation` ein, ohne das
Quellenmanifest, SD-Referenzen, Statistik oder Schema zu verändern.

### Produktversion und Buildnachweis

Version 2.0.0 stammt aus `pyproject.toml`. `runtime.api.get_build_info` liest im
Quellbetrieb relativ zum Code und im EXE-Betrieb `build-info.json` neben der EXE,
unabhängig von `ARE_HOME`. Die Shell lädt diese Angaben über SettingsController
im Hintergrund; zur Laufzeit laufen keine Git-Prozesse oder Hashscans.
Der kanonische Builder führt einmal die volle Testsuite vor jeder Bereinigung
aus. Erst bei Erfolg folgen die drei ausdrücklich begrenzten Buildziele;
`deploy_smoke` bleibt erhalten. Das Manifest hält tatsächlichen Ausgangscommit,
Dirty-Zustand, UTC-Zeit, Abhängigkeiten und deterministischen Fingerabdruck aller
rohen Produkt-Buildeingaben fest. Windows-CRLF-Bytes werden nicht mit Git-LF-
Blobs gleichgesetzt. Ein späterer Merge-/Tagbezug wird extern verifiziert und
nicht vorab erfunden. P5 führt keine weitere Tabelle oder Abhängigkeit ein.

- Oeffentliche Produktionsgrenzen liegen unter `src/<modul>/api.py`.
- Interne Implementierungen (`*.model`, `*.service`, `*.helpers`, `*.queue`, `*.jobcontroller`) bleiben hinter diesen APIs.
- Adapter und UIs importieren fremde `src`-Module nur ueber deren `api.py`.

## Entry Points

### Root-Wrapper

- `test_app_main.py` — Produkt-Shell `AnalyzerDesktopApp` (Feldversuch-Default); `LegacyTestApp` via `ARE_LEGACY_UI`
- Im expliziten Paketbau mit `--webview` startet derselbe Einstieg den mitgelieferten, separat eingefrorenen Host. Tk bleibt über `ARE_WEBVIEW=0` verfügbar. Der Build erfasst nur den aktuell verlinkten Client; die EXE prüft dessen Hashes. Host und Kern besitzen getrennte Python-Laufzeiten. Vor der finalen WebView-Validierung und der automatischen Erstfreigabe hält die Anwendung das über Ingestion verifizierte PDF bis zum Ende des Schreibvorgangs offen.
- [WebView2-Pilot](WEBVIEW_PILOT.md): Opt-in im selben Quellstart über `ARE_WEBVIEW=1`. Privater Nachrichtenkanal zum lokalen Edge-Prozess, keine HTTP-Schnittstelle. Der Prüfplatz nutzt dieselben Dienste und denselben begrenzten Vorschauprozess wie Tk. Die Zuordnung von Koordinaten erfolgt nur über den eingefrorenen Assayblock und die tatsächlich erfasste Regex-Gruppe.
- Schritt 3: `interfaces/webview/workspace.py` bindet Auswahl und Aktionen an Sitzung und Ergebnisspeicher. `src/application/session_import.py` orchestriert die bestehende Queue für neue Sitzungsimporte. Nur der erstmalige Pipeline-Durchlauf unter Job-Lock kann im aktuellen Kontext den positiven Status des exakten Assayblocks belegen. `resultvalidation` prüft den vollständigen SQLite-Nachweis und die Erstauswahl unter Schreibsperre erneut. Die Regel wird zusammen mit der wirksamen Erstvalidierung protokolliert. Tk, CLI und eigenständige Worker starten keine Automatik.
- Schritt 4: Die integrierte RuleSuite nutzt `interfaces/webview/authoring.py` für die sitzungsgebundene Regel- und Entwurfsauswahl. `rule_draft.py` und `rule_document.py` vermitteln Editoraktionen und Testdokumente; der Browser liefert keine freien Dateipfade. Der bestehende RuleSuite-Controller prüft den Entwurfsstand beim Schreiben und verwendet die bestehende Prüf- und Aktivierungslogik. PDF-Markierungen stützen sich auf Textpositionen und den nachgewiesenen Dokumentstand.
- Schritt 5: `interfaces/webview/statistics.py` hält Fassung, Quellen, Referenz und Abschlussbestätigung in der Sitzung; `ResultsController` bleibt für Ergebnisse, Nachweis und PDF-Export zuständig. `archive.py` bindet die Vorschau an die Auswahl und reicht nur bestätigte Gruppen weiter. `diagnostics.py` nutzt die vorhandene RuleSuite und den auf eine Job-ID beschränkten Anlauf im `ExtractionController`. Keine zweite Datenhaltung.
- `watchdog_main.py`
- `worker_main.py`
- `rule_editor_main.py`
- `main02.py`
- `rule_suite_main.py`
- `rules_validate_main.py`

Diese Dateien enthalten nur noch schlanke Delegation auf `interfaces/` bzw. Tk-Adapter.

### Interfaces

- `interfaces/headless/`
  - `watchdog.py`
  - `worker.py`
- `interfaces/cli/`
  - `e2e.py`
  - `rule_suite.py`
  - `rules_validate.py`
- `interfaces/tk/`
  - `test_app.py` — `AnalyzerDesktopApp` (Default) und `LegacyTestApp` (Fallback)
  - `watch_scan.py` — In-App-Watch-Scan
- `interfaces/common/`
  - `queue_worker.py` — duenner Kompatibilitaets-Re-Export auf `src.processing.api`

Hier liegt Adapter- und CLI-Orchestrierung, aber keine zusaetzliche Fachlogik.

## Application / Processing / Ingestion (Phase 1–2)

```mermaid
flowchart LR
  View[Future Tk View] --> AppAPI[src.application.api]
  AppAPI --> Extraction[ExtractionController]
  AppAPI --> Results[ResultsController]
  AppAPI --> Rules[RuleSuiteController]
  AppAPI --> Settings[SettingsController]
  Extraction --> ProcessingAPI[src.processing.api]
  Extraction --> IngestionAPI[src.ingestion.api]
  ProcessingAPI --> JobQueue[src.jobqueue.api]
  ProcessingAPI --> JobController[src.jobcontroller.api]
  ProcessingAPI --> IngestionAPI
  Results --> ResultStore[src.resultstore.api]
  Results --> ResultValidation[src.resultvalidation.api]
  Results --> JobController[Job-Evidenz lesen]
  Results --> IngestionAPI
  IngestionAPI --> JobQueue
  Rules --> RuleSuite[src.rulesuite.api]
  Settings --> Runtime[src.runtime.api]
```

- `src/application` ist Tk-frei; importiert keine `interfaces/*`-Module und keine internen Fremd-`src`-Implementierungen. Exakt vier Controller-Module/-Klassen und exakt vier `DesktopAppServices`-Felder (`extraction`, `results`, `rules`, `settings`).
- `src/processing` besitzt die Queue-/Worker-Orchestrierung (ein wartender Job, DONE/FAILED/already_done/deferred/Exception-Semantik) und ruft nach terminalem Queue-Status `src.ingestion.api` zur Reconciliation auf.
- `src/ingestion` ist alleiniger Owner fuer Import-Instanz-Ledger (`ingestion_id`), Watch-Scan/Stabilitaet, Archivierung/Recovery und `current_path`. Persistenz: `<project_root>/storage/ingestion/*.json` (atomar, file-backed; corrupt/invalid JSON fail-closed). Archive publish: verified partial → exclusive `os.link` into final target (same volume, no overwrite); unsupported/failed link fails closed with source+partial preserved. Archive-Status inkl. `RECOVERY_REQUIRED` wenn Quelle+Ziel fehlen und kein verifiziertes Partial finalisierbar ist. Keine Writes in `src.resultstore`.
- `SettingsController` persistiert optional `<project_root>/storage/desktop_settings.json` fuer den effektiven `output_mode=sqlite`, `sqlite_path`, `watch_enabled`, `watch_input_path`, `watch_backup_path`, `watch_recursive`, `device_id` und `operator_initials` (Legacy-Alias `watch_dir` beim Laden). Initialen werden getrimmt; `watch_enabled` / `watch_recursive` Default `false`. Archiv-Eligibility nur bei Queue-Status `DONE` (nicht `FAILED`).
- Phase 3A: Application-Readmodels/DTOs fuer Ingestion-Instanzen (`IngestionInstanceItem` mit queue-aware `display_status`), Report-Lesen (`ReportSummaryItem`/`ReportDetail` via `src.resultstore.api.list_report_summaries`/`get_report_runs` mit gemeinsamer Owner-Gruppierung: primaer `job_id`, Legacy-Fallback normalisierter `pdf_path` + deterministisches `created_at`-Fenster `LEGACY_REPORT_TIME_WINDOW_S=5.0`), Nacharbeit-Diagnose (`JobDiagnosisItem` via gehaertetem `get_job_evidence` inkl. begrenztem `context_text`/`context_source_label`; Volltext-Discovery via `get_job_diagnostic_sources`), Duplikat-Diagnose (`DuplicateCandidate*`/`DuplicateExistingRunItem`/`DuplicateDecisionResult`), Assay-Kandidaten (`RuleSuiteController.discover_assay_candidates` und `discover_assay_candidates_for_job`), Watch-/Device-Readmodels (`WatchTimingSettings` mit safe Normalisierung `max(0.5, scan)` / stabile Fenster-Regeln, `DeviceInventoryStatus`), zentraler Statusmapping-Vertrag (`presentation.py`), kontrollierte Desktop-Aktionen (`SettingsController.open_output_folder`, `ResultsController.open_report_pdf`; generische `open_path` nicht oeffentlich).
- Phase 3B (Shell), aktueller Stand: `AnalyzerDesktopApp` in `interfaces/tk/test_app.py` — acht Views (`dashboard`, `results`, `changes`, `statistics`, `validation`, `rules`, `settings`, `diagnostics`), `TkTaskRunner` fuer Hintergrund-I/O, Orchestrierung ueber `src.application.api` (vier Controller). Default-Start: `test_app_main.py` → `run_entry` → `main()` → `AnalyzerDesktopApp`; Fallback `LegacyTestApp` via `ARE_LEGACY_UI`. Controller-/Storage-Zugriffe nicht auf dem Tk-Hauptthread; Widgets/Dialoge nur im UI-Thread. Gate 3 wurde historisch mit kompletter Suite, Onedir-Build und manuellem Tk-Smoke abgeschlossen; der aktuelle Statistik-Navigationsstand wird gesondert in TESTBASELINE qualifiziert.

- Herstellerkennungsfälle liegen ausschließlich beim RuleSuite-Fachowner unter `storage/rulesuite/identity_cases.json` (private Runtime-Daten, nicht im ausgelieferten Regelbestand). Der gemeinsame Abschnittsparser trennt Kennung und Dokumenttitel vom konfigurierten Anzeigenamen. Bekannte Namen ergeben nur belegte Zuordnungsvorschläge; neue IDs werden nie als Alias geroutet. Vor jeder Ausgabe entstehen store-/quellengebundene offene Fälle, vorhandene DONE-Jobs bleiben unverändert. Zuordnung/leer/Kopie, exakte V2-Prüfung und erste Aktivierung sind unter dem vorhandenen Lifecycle-Lock gebunden; Regelinhalt und privater Vorbereitungsbeleg werden vor dem atomaren Indexschalter gesichert. Nach der ersten Veröffentlichung ist die neue ID unabhängig von der alten Regel. `ChangesView` orchestriert über `RuleSuiteController`; der injizierte bestehende `ExtractionController` verarbeitet fallgenau über den bestehenden Queue-Claim. FAILED wird dabei atomar direkt PROCESSING, niemals global PENDING; Pfad, voller SHA, Store und Originalgerät bleiben eingefroren. Aktivierung allein erledigt einen Fall nicht. Nur erfolgreiche, zum Speicher/Gerät passende Originalaufträge schließen ihn; fehlende Quellen oder weitere offene Kennungen bleiben offen. Diagnose bietet keinen zweiten Zuordnungsweg für denselben Kennungsfall.
- Gebundene Nachläufe behalten ihre vollständige Fallbindung auch bei Lock/Abbruch/TTL und im allgemeinen Worker-/Diagnosepfad. Ein günstiger Statusfilter überspringt abgeschlossene Queuezeilen; der Claim liest den Fallindex einmal und isoliert einzelne unvollständige Altzeilen. Neue Versuche haben UUID und einen gehaltenen Betriebssystem-Lock statt TTL-/Host-PID-Eigentum; lebende Arbeit wird nicht überholt, Prozessende gibt den Besitz frei. Nur der tatsächliche Besitzer entfernt seinen Marker. `verify_completed_job` liest vollständige unveränderliche SQLite-Ausgaben (einschließlich echter `already_persisted`- und `duplicate_pending`-Belege), nicht die ausgewählte Validierungsfassung. Ein vollständiger gespeicherter Abschluss kann ausschließlich die Queue nachziehen, ohne neuen Import; dünne/fremde Belege bleiben offen. Ein ausdrücklich neu manuell eingereichter Alt-Direktimport bleibt im ursprünglichen Quellen-/Store-/Gerätekontext ausführbar, ohne einen alten gesperrten Auftrag allgemein auf PENDING zu setzen.
- `ExtractionController.run_watch_cycle()` ist headless testbar; `interfaces/headless/watchdog.py` delegiert dorthin (kein Event-Watchdog). Stable-Window-Normalisierung entspricht `SettingsController.get_watch_timing()`.
- `ResultsController` loest `current_pdf_path` additiv ueber `src.ingestion.api.resolve_current_path` (Exact-Match; sonst Legacy-Fallback; Mehrdeutigkeit ohne Willkuer-Auswahl). Report-`display_status` priorisiert echte Queue-Status aus `src.jobqueue.api.list_jobs`, sonst Ledger-Status der exakt aufgeloesten `ingestion_id`; `DONE` nur bei leerem `job_id`, `legacy_fallback` und ohne Queue-/Ledger-Evidenz.
- Phase 4: `src.resultvalidation.api` ist alleiniger Owner der Tabelle `run_validations`. Erstvalidation und explizite Korrektur sind append-only; Korrekturen verweisen ueber `supersedes_validation_id` auf den vorherigen Stand. `src.resultstore` bleibt read-only. `ResultsController` reichert Report-DTOs mit aktueller Validation und Historie an und leitet `Unvalidiert`, `Teilweise validiert`, `Validiert` bzw. bei Fehler/Klaerfall `Pruefung erforderlich` ab. Die Tk-View schreibt nie direkt nach SQLite.
- Validierungs-PDF: Die bestehende `ValidationView` zeigt links das Original-PDF und rechts die bestehende Arbeitsliste samt Erstvalidation. Die Shell maximiert beim Eintritt normal mit Titelleiste und stellt beim Verlassen den vorherigen Fensterzustand wieder her. `ResultsController.render_report_pdf_page` loest jede Anfrage ueber die bestehende Report-/Ingestion-`current_path`-Logik auf; mehrdeutige oder fehlende Quellen werden nicht ersetzt. Der interne Owner `src/application/pdf_preview.py` rendert pro Seite in einem frischen `spawn`-Prozess. Nur dessen Hauptthread importiert/verwendet MuPDF; kein MuPDF-Objekt verlaesst den Prozess. Eine globale Render-Sperre begrenzt auf einen Vorschauprozess. Budget fuer Sperre plus Kindprozess: 8 s, danach terminate/kill (bis 1 s zusaetzliche Bereinigung). Begrenzungen: PDF 128 MB, 1000 Seiten, manueller UI-Zoom 25–300 % (automatische Breitenanpassung auch darunter, Renderer akzeptiert nur endliche positive Werte bis maximal 300 %), Bilddimension 3000 px, insgesamt 6 Mio. Pixel; effektiver Zoom darf fuer grosse Seiten kleiner sein. Der Elternprozess liest begrenzte Metadaten/PPM erst nach Kindprozess-Ende und prueft Dateistabilitaet. Tempdateien werden entfernt. `test_app_main.py` ruft `freeze_support` vor dem UI-Import auf. Tk-`PhotoImage` entsteht ausschliesslich im UI-Callback. Eine koaleszierte Vorschauanfrage plus Generation/Report/Run/Seite/Zoom verhindert veraltete Bilder nach schneller Auswahl, Navigation, Refresh oder Ansichtswechsel. Nach einem Seitenfehler bleiben bekannte Seitengrenzen fuer Zurueck/Weiter erhalten; unbekannte Dokumente haben keine Seitennavigation. Aktualisieren startet stets auf Seite eins und entdeckt die Seitenzahl neu, auch wenn derselbe Bericht nun auf eine kuerzere PDF verweist. Es gibt keinen weiteren Controller, keine generische Dateisystem-API und keine zweite Validierungspersistenz.
- `ProcessingOutcome` bleibt bewusst queue-/extraktionsbezogen (`processed`, `job_id`, `queue_status`, `submit_status`, …). Ein Queue-Job kann mehrere Ingestion-Instanzen bedienen; per-Instanz-`archive_status` / `archive_error` liegen in `ImportRecordItem` und sind ueber `ExtractionController.list_import_records` / `get_import_record` abrufbar — kein singulaeres `ProcessingOutcome`-Feld, um den spaeteren GUI-Statusvertrag ohne DTO-Churn zu erfuellen.

### GUI

- `test_app_main.py` startet die Produkt-Shell (`AnalyzerDesktopApp`); `ARE_LEGACY_UI=1` aktiviert die tabbed Legacy-`TestApp`.
- `run_entry`: `ARE_SMOKE_EXIT=1` → Startup-Check ohne Tk; `ARE_START_RULE_EDITOR=1` → Rule Editor; sonst `main(project_root=resolve_app_root(...))`.
- Die Rules-Ansicht bettet genau einen `RuleEditorWorkspace` aus `rule_editor/editor_workspace.py` ein und nutzt den vorhandenen `RuleSuiteController` der Desktop-Services. `rule_editor_main.py` ist der duenne eigenstaendige Fensterrahmen desselben Frames (auch fuer `ARE_START_RULE_EDITOR=1`); die Produktansicht startet keinen zweiten Prozess. Das gemeinsame Inventar liest `list_inventory` einmal und filtert seine Anzeige lokal. Der responsive Workspace ordnet Feldliste, Feldeinstellungen und Test-PDF/Ergebnis an; seltene Funktionen bleiben in `advanced_view`. Direkter Editor und Wizard verwenden denselben asynchronen Ein-Test-PDF-Nachweis mit automatischer lokaler Zweitpruefung: keine geeignete zweite Quelle bedeutet gelb/offen, eine fehlgeschlagene geeignete Quelle blockiert. Rohwerte bleiben nur transient in der Darstellung; der Test schreibt keinen ResultStore. Auswahl-/Entwurfs-/Kontextwechsel verwerfen veraltete Antworten. Die ausdruecklich bestaetigte Aktivierung bindet denselben Beleg und die create/update-Intention; der bestehende Lifecycle-Lock prueft Nachweis, Quellen und exakte Entwurfsbytes vor dem Schreiben erneut. History/Inactive werden weiterhin nicht ueberschreibend als Draft geoeffnet; Trash bleibt unveraenderlich.
- `gui_min_ext.py` / `gui_min.py` sind **Legacy**-Direktmodus-GUIs fuer `submit` ohne Queue/Arbeitsliste; weiterhin fuer Smoke/Entwicklung, nicht mehr Packaging-Entry.

## Runtime-Vertrag

- `src/runtime/api.py` ist die einzige Runtime-Facade fuer Adapter.
- `resolve_app_root()` beruecksichtigt zuerst `ARE_HOME`, dann PyInstaller (`sys.executable`) und zuletzt den uebergebenen Dateipfad.
- Schreibbare Laufzeitdaten (`jobs/`, `locks/`, `output/`) haengen am aufgeloesten App-Root.

## Packaging

- Kanonischer Build-Pfad: `packaging/build_onedir.py`
- Entry: `test_app_main.py` → portables ZIP unter `packaging/dist_output/AnalyzerResultExtractorV2.zip`
- Legacy-PyInstaller-Spec bleibt nur aus Kompatibilitaetsgruenden im Repo und ist nicht mehr die bevorzugte Build-Quelle.

Feldversuch-Anleitung: `docs/AP17A_FIELD_TRIAL_PACKAGE.md`
