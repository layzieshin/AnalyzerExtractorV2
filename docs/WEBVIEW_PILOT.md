# WebView2 · Windows-Paket 2.7.1

Das Windows-Release umfasst alle acht Bereiche einschließlich Statistik, Diagnose und Monatsarchiv.
Der Quellstart und der klassische Build bleiben standardmäßig bei Tk. Ein mit
`--webview` gebautes Windows-Paket startet dagegen direkt die lokale WebView2.
Kein lokaler HTTP-Server. Keine neue Anmeldung außerhalb des gewählten Testbestands.

## Installation (empfohlen, Windows 11 x64)

1. Analyzer schließen und den bisherigen Datenordner sichern. Das Setup aus dem
   Release starten. Es installiert für den aktuellen Windows-Benutzer in den
   lokalen Programmordner und bietet eine Desktopverknüpfung an.
2. Für den Umstieg den bisherigen Analyzer-Ordner **oberhalb von** `rules`
   wählen. Für einen neuen Bestand den Vorschlag übernehmen. Ein fehlender oder
   leerer Regelordner wird mit 21 Standardregeln für 30 Herstellerkennungen eingerichtet. Das gilt auch
   beim Wechsel von einer vorhandenen Installation zu einem neuen Datenordner.
   Liegen dort bereits andere Daten, fragt das Setup vor dem Ergänzen nach.
3. Danach über das Startmenü öffnen. Für ein Update das neue Setup ausführen,
   denselben Datenordner beibehalten. Die Deinstallation löscht diesen Bestand nicht.

**Update auf 2.7.1:** Alle Analyzer-Instanzen schließen, auch an anderen
Arbeitsplätzen mit gemeinsamem Regelordner. Setup starten und den bisherigen
Datenordner beibehalten. Kein ZIP über die Installation entpacken.
Vor der Installation wird der gesamte vorhandene Inhalt von `rules` inklusive
Katalog, Entwürfen, Historie, inaktiven Regeln und Papierkorb unter
`storage/Regelsicherungen/<Zeitstempel>_v<Vorgänger>/rules` gesichert.
`manifest.json` enthält die SHA-256-Prüfsummen (Verzeichnisse mit / und null).
Bei einer Erstübernahme ohne Versionsinformation steht im Namen „Bestand“.
Leere neue Bestände benötigen keine Sicherung.

Bei Änderungen während der Sicherung, Sperrdateien, umgeleiteten Regelpfaden
oder Schreibfehlern bricht das Setup ab. Verzeichnisse mit Endung `.partial`
sind **keine** fertigen Sicherungen. Frühere Sicherungen bleiben erhalten.
Zur Wiederherstellung alle Instanzen schließen, den aktuellen Regelordner
separat sichern, dann den vollständigen geprüften Sicherungsordner `rules`
anstelle des bisherigen Ordners einsetzen und die Integrität in der RuleSuite
prüfen. Die Regelsicherung ersetzt kein Backup der Ergebnisdatenbank.

**Ältere Updates:** Ist nach dem Wechsel von 2.5.3 auf 2.6.0 die Meldung
„WebView-Client unvollständig“ erschienen, die Anwendung schließen und das
Setup von 2.7.1 über die bestehende Installation ausführen. Dasselbe Datenverzeichnis
auswählen. Die vorherige Deinstallation ist nicht erforderlich. Veraltete
WebView-Dateien werden nur bei bestätigter Herkunft und passender Prüfsumme
entfernt. Unbekannte Dateien im Clientordner blockieren das Update; keine
Regeldateien oder Ergebnisordner löschen.

**Update von 2.5.3:** Unter **RuleSuite → Regelpaare prüfen** zeigt die Vorschau
ANA Screen IgG, Anti-DFS70 IgG, Anti-Centromeres IgG und Anti-ENA ProfilePlus 1 IgG,
soweit noch getrennt. Nur identische Paare ohne offene Bearbeitung werden nach
„Sichern und zusammenführen“ umgestellt. Die Sicherung unter
`storage/rulesuite/backup-…` enthält den bisherigen Katalog und alle aktiven
Regeldateien. Zum Wiederherstellen bei geschlossener Anwendung den aktuellen
Bestand sichern und die JSON-Dateien aus der Sicherung gemeinsam zurückkopieren.
Die Ergebnisdatenbank bleibt unverändert.

Neue Kennungen erscheinen unter **Änderungen**. „Bestehende Regel prüfen“ zeigt
die Felder der betroffenen PDFs. Erst nach Zuordnung den Fall erneut verarbeiten.
Bei anderem Layout eine eigene Regelvariante erstellen. Änderungen an einer
gemeinsamen Regel gelten für alle angezeigten Kennungen; Prüfprofile, Chargen
und Auswertungen bleiben je Kennung getrennt.

Fehlt bei vorhandenen Regeln die `rules/index.json`, kann das Setup nach
Bestätigung den **Standardkatalog** und fehlende Standarddateien ergänzen.
Bei individuellen Zuordnungen stattdessen den eigenen Katalog aus der Sicherung
wiederherstellen. Bei einem unveränderten Standardkatalog bietet das Setup nur
die fehlenden Regeldateien zur Reparatur an. Individuelle Kataloge werden weder
erweitert noch ersetzt. Beschädigte Dateien werden nicht überschrieben.
Bei unbeaufsichtigter Installation bleiben Rückfragen ohne ausdrückliches
`/CONFIRMRULES=1` abgelehnt (Abbruch vor dem Kopieren).

Der Installer speichert den Pfad in `are-data.path` neben der EXE. Ein ausdrücklich
gesetztes `ARE_HOME` hat beim Start weiterhin Vorrang. Die Microsoft Evergreen
Runtime wird geprüft. Fehlt sie, wird der mitgelieferte Microsoft-Downloader nur
nach Zustimmung gestartet (Internet erforderlich). Offline muss die IT die Runtime
vorher bereitstellen. Die Oberfläche wird während der Installation ohne Labordaten
gestartet und muss ein Startsignal liefern.

## Portable Alternative (ZIP)

Das gesamte ZIP in einen neuen Ordner entpacken und dort AnalyzerResultExtractorV2.exe
starten. Die Unterordner einschließlich `_internal/AREWebView`, die Regeln und
`build-info.json` gehören zusammen. Windows x64 mit Microsoft Edge WebView2 Runtime
ist Voraussetzung, Python und Node sind am Arbeitsplatz nicht nötig. Bei fehlenden
Clientdateien, falschem Client-Hash oder ausbleibendem Startsignal (45 Sekunden)
bietet die Anwendung den klassischen Start an. Für einen direkten Tk-Start:
`$env:ARE_WEBVIEW = '0'`. Rauchtest, Standalone-Editor und Legacy-Modus behalten Vorrang.
Die EXE lädt keinen über ARE_WEBVIEW_PYTHON ausgewählten Interpreter.


## Windows x64, WebView2 Runtime, PowerShell

Im Repository mit eingerichteter Python-Projektumgebung, Node und pnpm. Das separate
Python 3.12 lädt ausschließlich die WebView2-.NET-Bibliotheken aus dem Host-Paket.

```powershell
py -3.12 -m venv .tmp\edge-host
.\.tmp\edge-host\Scripts\python.exe -m pip install -r webclient\requirements-host.txt
pnpm --dir webclient install --frozen-lockfile --ignore-scripts
pnpm --dir webclient run build
$env:ARE_WEBVIEW_PYTHON = (Resolve-Path .tmp\edge-host\Scripts\python.exe).Path
$env:ARE_WEBVIEW = '1'
# ARE_HOME ausdrücklich auf einen isolierten, eingerichteten Testbestand setzen.
.\.venv\Scripts\python.exe -B test_app_main.py
```

Der Pilot speichert echte Entscheidungen in der im gewählten Bestand konfigurierten SQLite-Datei.
Bei Testkopien auch absolute Datenbank- und PDF-Pfade prüfen. Für den normalen Tk-Start
das PowerShell-Fenster schließen oder `$env:ARE_WEBVIEW = '0'` setzen.

## Installer bauen

Nach Einrichtung der WebView-Umgebung Inno Setup 6.7.4 und den signierten
Microsoft Evergreen Bootstrapper wie in der Windows-CI beziehen und verifizieren.
`ARE_ISCC` und `ARE_WEBVIEW_BOOTSTRAPPER` auf die vollständigen Dateipfade setzen.
In einer frischen Arbeitskopie `python packaging/build_onedir.py --webview --installer`
aufrufen. Das Setup und das optionale ZIP liegen danach unter `packaging/dist_output`.
Lokal wird eine Variante ohne Registrierung und Verknüpfungen getestet, auf dem
temporären GitHub-Windows-Rechner der echte Installer einschließlich Deinstallation.
Bei bestehender Setup-Datei in der Ausgabe eine neue Arbeitskopie wählen.

## Bedienung und Grenzen

Für den lokalen Paketbau nach der Einrichtung in einer eigenen sauberen Arbeitskopie
`.\.venv\Scripts\python.exe packaging\build_onedir.py --webview` ausführen.
Der Build erstellt den Client neu, führt pytest aus, verpackt Host und Anwendung getrennt
und verlangt ein Startsignal des Clients, bevor das ZIP geschrieben wird. Für den
WebView-Host müssen Windows x64, die in requirements-host.txt festgelegten Paketversionen
und die WebView2 Runtime vorhanden sein. Der Builder ersetzt seine drei üblichen
Ausgabeziele. Eine lokale Testversion ist kein veröffentlichter GitHub-Release.

Vor manueller WebView-Freigabe und bei jedem automatischen Import wird die zum Bericht
gehörende PDF am verifizierten Ort erneut geprüft und bis zum Speichern offen gehalten.
Bei Austausch die Quelle prüfen und den Fall neu öffnen. Nur „Übernehmen“ übernimmt
eine Notiz in die aktuelle Prüfung, Escape und Schließen verwerfen den Entwurf.

- Kürzel bei jedem Start eingeben. Es gilt für die Sitzung, kein Passwort und kein Identitätsnachweis.
  Benutzerwechsel und Fallwechsel verwerfen noch nicht gespeicherten Prüffortschritt.
- Links offene Assays filtern, in der Mitte PDF oder Text ansehen. Gelb markiert belegte Treffer
  der sichtbaren Gruppe, Petrol den gewählten Treffer. Die Zahl rechts verweist auf die PDF-Seite.
  Eine fehlende Regel- oder Positionszuordnung erfordert Sichtprüfung; eine nicht nachweisbare PDF
  sperrt die Freigabe. Der Text zeigt den nachgewiesenen, normalisierten Assayabschnitt.
- Enter bestätigt die vollständig sichtbaren Zeilen, Zurück öffnet die vorige Gruppe erneut.
  Nur die letzte Bestätigung („Mit … validieren“) schreibt die Validierung und öffnet den
  nächsten Fall. Notizen werden mit dieser Bestätigung gespeichert.
- „Erneut analysieren“ erzeugt einen Vergleich. Die Markierungen beziehen sich dort auf den
  bisherigen Stand. Auswahl einer vollständigen Revision und Validierung bleiben getrennt.

## Integrierte RuleSuite

- In „RuleSuite“ nach Namen suchen oder mehrere Zustände auswählen. Ein Klick auf
  den Namen öffnet den Editor. Weitere Aktionen stehen im Zeilenmenü bereit.
  Änderungen an einer aktiven Regel erfolgen im Entwurf.
- „PDF laden“ öffnet eine Testdatei. Zwischen Original und extrahiertem Text
  umschalten. Ein Feld links auswählen, um seine Fundstelle anzusehen. Die PDF
  zeigt nur eindeutig zuordenbare Treffer. Im Text kann eine Auswahl als
  Vorschlag für den Regex-Baukasten dienen.
- Rechts bearbeiten, den Ausdruck testen und die Änderung anwenden. Im geführten
  Modus übernimmt „Übernehmen & weiter“ das Feld. Am Griff links ein Feld auf
  die gewünschte Position ziehen oder die Pfeile verwenden. Ein Ziehen ist ein
  einziger Schritt: Die Reihenfolge wird sofort gespeichert und lässt sich mit einem Klick zurücksetzen.
- Der Regex-Baukasten ist ein eigenes verschiebbares Windows-Fenster, auch auf
  einem zweiten Bildschirm. Der Editor bleibt bis zum Schließen gesperrt.
  X und Esc merken den Zwischenstand pro Feld. „Abbrechen“ verwirft ihn,
  „Ins Feld übernehmen“ setzt den Ausdruck im Formular. Bei einer neuen Markierung
  ersetzt erst „Auswahl verwenden“ vorhandene Eingaben. Die Baukasten-Eingaben
  werden beim Verlassen des Editors gelöscht und nicht in die Regeln geschrieben.
- Die PDF-Vorschau bereitet die nächste Seite im Hintergrund vor. Bereits geladene
  Seiten verwendet sie nur bei unveränderter PDF erneut. Der Speicher ist auf vier
  Seiten und 24 MiB codierte Bilddaten pro geöffnetem Dokument begrenzt.
- „Regel prüfen“ testet die gewählte PDF und sucht selbstständig einen zweiten
  Bericht. Eine fehlgeschlagene Zweitprüfung sperrt die Aktivierung. Fehlt
  ein zweiter geeigneter Bericht, zeigt die RuleSuite eine Warnung, keinen
  zweiten Erfolg. Die Aktivierung erfordert immer eine ausdrückliche Bestätigung.
  Änderungen am geprüften Entwurf erfordern eine erneute Prüfung.

## Neue Importe und Autovalidierung

1. In den Einstellungen unter „Geräte“ ein vollständiges aktives Gerät einrichten.
   Unter „Import“ Gerät, Datenbank und ggf. Eingangs- und Backupordner prüfen.
   Keine Live-Ordner in einem Testbestand überwachen. Die Einstellungen für Import
   und Automatik haben getrennte Speicheraktionen.
2. „Autovalidierung“ ist zunächst aus. Ein Feld einer aktiven Regel auswählen,
   den exakten Vergleichswert angeben, einschalten und speichern. Vorgabe:
   VALIDATION = „Validationskriterien erfüllt“. Beim nächsten Start sieht man
   den gespeicherten Zustand schon vor Eingabe des Kürzels.
3. „PDF importieren“ oder den Ordnerimport der laufenden WebView-Sitzung verwenden.
   Erst nach erfolgreichem Gesamtimport wird jede neu gespeicherte Messung separat
   beurteilt. Alle Felder müssen belegt sein, der Gerätestatus eindeutig positiv
   und das Prüffeld einschließlich Leerzeichen und Großschreibung exakt passend.
   Es werden keine medizinischen Kontrollgrenzen berechnet. Ein durch die bestehende
   Importprüfung abgewiesener Bericht wird nicht teilweise freigegeben.
4. Unter „Ergebnisse“ stehen Kürzel, Zeitpunkt und angewandte Regel. Eine automatische
   Freigabe ist eine echte Erstvalidierung: Sie zählt für Statistik und Monatsarchiv
   und sperrt die Neuanalyse. Bei offenen Konflikten oder fehlendem Nachweis bleibt
   die Messung zur manuellen Prüfung offen. Ausschalten wirkt nur für künftige Importe.
   Keine Nachvalidierung von Altaufträgen, Wiederholungen, Neuanalysen oder Aufträgen
   eines externen Workers. Ein beschädigter Regelabschnitt schaltet die Automatik aus.

## Verarbeitung

Unter **RuleSuite → Verarbeitung** je Test „Mit Statistik“, „Ohne Statistik“ oder
„Nicht extrahieren“ wählen. Geräteausnahmen gehen dem Standard vor. Nur zukünftige
Importe werden umgestellt. Ohne Statistik bleiben Ergebnis, Validierung und Export
erhalten. Nicht extrahierte Abschnitte stehen im Protokoll unter Ergebnisse.
Vollständig übersprungene PDFs bei der Monatsablage gesondert bestätigen.

## Statistik und Abschluss

1. Über „Statistik“ die Kit-Charge und ggf. das Prüfprofil wählen. Neue Profile unter
   „Statistik → Prüfprofile“ einrichten. Je Gerät teilen bestätigte Kennungen
   das Profil, niemals die Messreihen. Bei „Als Vorlage“ die Felder kontrollieren,
   Einheit und Referenzen selbst festlegen. Geräte und Profile bleiben an die SQLite-Datei gebunden.
2. PCQ1, NCQ1 usw. getrennt anzeigen. Punkt anklicken, mit dem Mausrad zoomen oder
   ziehen. Über die Pfeile sind auch deckungsgleiche Werte einzeln erreichbar.
   Unter „Quellen“ stehen auch ausgeschlossene Werte mit dem Grund.
3. „Abschluss & PDF“: Charge einrichten, bei Bedarf SD je Kontrolle festlegen.
   Offene Messungen zuerst klären, dann ohne Folgecharge abschließen. Unter „Archiv“
   sind Nachträge gesondert sichtbar. Erst nach bewusstem Wiederöffnen erneut abschließen. Berichtsstände
   und Original-PDF bleiben auch nach begründeter Wiederöffnung erhalten.
4. „Herstellergrenzen anzeigen“ und „SD-Grenzen anzeigen“ sind zu Sitzungsbeginn aktiv.
   Grün: SOLL. Rot gestrichelt: MIN und MAX der Kontrolle; eine rote Raute markiert
   Überschreitungen in beide Richtungen. Bei unterschiedlichen Grenzen zeigt die
   Auswertung eine Konfliktliste statt eines gemeinsamen Bandes. Der Abschluss
   erhält dadurch keine zusätzliche Sperre. Punktfarben zeigen weiterhin Westgard.
5. ±1, ±2 und ±3 SD beziehen sich ausschließlich auf die gültige, hinterlegte
   Referenz, nicht auf die angezeigte Streuung der Messreihe. Über „SD-Referenz
   einrichten“ eine manuelle SD angeben oder die aktuelle Messreihe bestätigen.
   „Mitte“ bezeichnet die Referenzmitte, die vom SOLL abweichen kann.
6. Neue Abschlüsse enthalten immer alle verfügbaren Grenzen. „Original-PDF exportieren“
   liefert die unveränderte Datei, auch für frühere Abschlüsse. „Druckkopie speichern“
   verwendet nur die gespeicherten Messdaten mit der aktuellen Linienauswahl für
   alle Kontrollen und auf Wunsch mit Erläuterungen.

## Diagnose und Monatsarchiv

- „Diagnose“: Datei auswählen, Details oder Kandidaten prüfen. Ein erneuter Versuch
  gilt nur für den gewählten Auftrag und löst keine Autovalidierung aus. Neue
  Herstellerkennungen bleiben in „Änderungen“, Duplikate im gemeinsamen Vergleich.
- „Ergebnisse → Monatsarchiv“: Stichtag wählen, Vorschau prüfen. Erneute Prüfungen
  erhalten nur unveränderte Auswahlen. Alleinstehende RES ausdrücklich auswählen.
  Vorhandene RES werden nicht als fehlend behandelt. Zuordnungen oder eine Ausnahme
  für eine einzelne fehlende RES beziehen sich nur auf die geprüften Quellen.
  Erst nach Bestätigung kopiert und prüft der vorhandene Archivdienst die Gruppe.
  Erst dann entfernt er die Originale. „Wiederaufnahme“ prüft bestätigte Vorgänge.

## Technik und Prüfung

`interfaces/webview/desktop.py` besitzt die Sitzung, `review.py` die Navigation mit
einmaligen Ansichtstickets. Neue Pfade nur über die native Auswahl, kein freies SQL.
Windows-Host und Python kommunizieren ausschließlich über private Prozess-Pipes.
`ResultsController` prüft Speicher, Revision und Original; der Vorschauprozess führt
die gespeicherte Regel auf dem hashgeprüften Block aus. Extraktion und Seitenaufteilung
bleiben gleich. Der optionale Regelabschnitt liegt in desktop_settings.json. Die
Zusatzdaten in run_validation_automation werden bei automatischer Freigabe in derselben
SQLite-Transaktion wie die reguläre Validierung geschrieben. Bestehende Einträge
werden nicht umgeschrieben.

Browserintegration: nach dem Client-Build `ARE_TEST_PYTHON` auf das Projekt-Python setzen,
Playwright Chromium bereitstellen (oder `ARE_QA_BROWSER` auf eine lokale Chromium-EXE setzen)
und `pnpm --dir webclient run test` ausführen. Die Tests simulieren nur den Transport;
PDFs, Regeln, SQLite und Dienste stammen aus isolierten synthetischen Testbeständen.
