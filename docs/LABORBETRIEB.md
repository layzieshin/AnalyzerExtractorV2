# AREv2 im Labor: Monatsimport bis Chargenabschluss

## Lokale Qualifikation

1. Ausgangsstand 2.7.1 mit isolierter SQLite-Datenbank und Kopien der Regeln und
   Berichte prüfen. Für Oktober bis Dezember 2024 wurden 155, 161 und 124
   PDF-Einträge gezählt. Einer ist leer. Die 401 RES-Dateien sind keine
   Importvoraussetzung. Keine Originalberichte oder Personenangaben hier ablegen.
2. Jahresordner, Monatsauswahl, Abbruch, erneuten Start und Nachzügler prüfen.
   Sichtung eines fehlgeschlagenen Laufs von einer Freigabe trennen.
3. Unbekannte Abschnitte mit einer Vorlage prüfen, ohne die Vorlage zu ändern.
4. Beide Kontrollstufen samt Herstellergrenzen, SD und Hilfen vergleichen.
5. Freiwillige Druckvorschau und unverändertes Abschlussoriginal prüfen.
6. Dasselbe Quartal erneut bearbeiten. Offene Fälle und technische Fehler
   getrennt von freigegebenen Messungen ausweisen. Die Abnahme durch das
   Labor bleibt eine eigenständige Entscheidung.

Ausgangsprobe 2.7.1: Webclient mit lokalem Chromium und echter Session,
simulierter Dateiauswahl, Autovalidierung aus. 433 von 440 Einträgen
verarbeitet. Sechs Berichte scheiterten vor der Trennung am Gerätestatus,
eine Datei war leer. 35 gezielte Tests für Import und Sitzung bestanden.
Für alle 433 erfolgreichen Berichte waren die vollständigen Abschnittstexte,
Abschnittsprüfsummen und sämtliche 8.419 Feldwerte in der Gegenprobe identisch.

### Ergebnis des isolierten Erstnutzertests (Q4 2024)

| Monat | PDFs | Vorher verarbeitet | Jetzt verarbeitet | Davon Fehlversuche |
|---|---:|---:|---:|---:|
| Oktober | 155 | 153 | 154 | 1 |
| November | 161 | 160 | 161 | 1 |
| Dezember | 124 | 120 | 124 | 4 |
| Gesamt | 440 | 433 | 439 | 6 |

Eine leere Datei im Oktober blieb gesperrt. Alle 439 Messungen blieben
offen. Bei einem Fehlversuch wurden beide fehlenden IST-Werte in der
Ansicht ausdrücklich als „Fehlt“ gekennzeichnet. Die Zeit vom Importstart
bis zum Ende betrug 228 s, beim ersten manuellen Durchgang etwa 196 s.
Das sind Einzelmessungen mit unterschiedlichem Arbeitsumfang, kein
Geschwindigkeitsversprechen. Der neue Ablauf erspart die Monatsauswahl
von Hand. Die vollständige Inhaltsnachprüfung dauerte etwa 6,5 s und
schlug 0 weitere PDFs vor. SHA-256 aller 841 Quellkopien im Vergleich
zu den Originalen identisch. Keine Übertragung in die Labordatenbank.

Sichtung mit Speicherung, manuelle Kennzeichnung, Aktivierungsproben,
Chargenabschluss und Ablage wurden getrennt an künstlichen Fällen geprüft.
Die Erstnutzerrolle ist ein Agent, kein Ersatz für die Laborfreigabe.

### Technische Abschlussprüfung – lokaler Stand auf Basis von 2.7.1

- Python-Gesamtlauf: 1.900 bestanden, ein Fehler, zwei übersprungen.
  Die fehlende MIN-Beschriftung in der klassischen Diagrammansicht wurde
  korrigiert und der betreffende Test erfolgreich wiederholt. Der zunächst
  übersprungene Tk-Editor-Test bestand separat. Damit sind 1.902 von
  1.903 Tests im Gesamt- und Nachlauf bestanden. Für den Symlink-Test
  fehlte weiterhin das Windows-Recht zum Erstellen eines Links (1314).
- Webclient: Typprüfung und Produktionsbuild bestanden. 12 von 15
  Bedienproben bestanden im Gesamtlauf. Der Benutzerwechsel war am
  Prüfplatz auch in der ausgeblendeten Navigation vorhanden. Nach der
  Korrektur bestanden alle sieben gezielten Nachtests, darunter die
  drei zuvor betroffenen Fälle. Getestet in Chromium mit lokaler
  Anwendungssitzung, SQLite und Testbelegen bei 800 × 600, 125 % und
  1920 × 1080. Kein Nachweis einer installierten Windows-Version.
- Regelintegrität bestanden. Die Regelmatrix ist **nicht vollständig grün**:
  mit den beiden Projektbeispielen fünf von 21 Regeln abgedeckt, wie
  bei der unveränderten 2.7.1. Mit zusätzlichen Q4-Beispielen zwölf von
  21. Für neun Regeln fehlt ein passender Beispielbericht
  (`not_detected_in_selected_pdfs`). Daraus lässt sich weder Erfolg noch
  ein Extraktionsfehler für diese neun Regeln ableiten.
- Watchdog und Worker im einmaligen Leerlauf erfolgreich. Die
  temporären Quartalskopien und die daraus erzeugten Testdatenbanken
  wurden nach dem Abgleich entfernt. Keine Installation oder
  Veröffentlichung. Vor der Produktionsfreigabe die offenen Prüfungen
  und die Laborabnahme unten abschließen.

## Monatsimport und Sichtung

Unter Einstellungen → Import einmal den Jahresordner (z. B. Result/2026)
auswählen. Die Arbeitsübersicht schlägt beim Start neue PDFs abgeschlossener
Monate vor. Der Start prüft Metadaten und vorhandene Importnachweise.
„Neu prüfen“ liest auch den Inhalt bereits erfasster PDFs und vergleicht die
Prüfsumme. So fallen auch geänderte Dateien gleicher Größe und Zeit auf.
Vor dem Einrichten eines Jahresordners zuerst offene Sofortablagen aus
diesem Ordner klären. Im Ordner res gefundene PDFs nur nach eigener Prüfung markieren.
Ein Import startet erst mit der Schaltfläche für die angezeigte Anzahl.
Eine Pause beendet die aktuelle Datei. Mit demselben Kürzel sind nach einem
Neustart noch offene, unveränderte Dateien der begonnenen Auswahl markiert.
Die Auswahl merkt sich keine automatische Freigabe. Bereits bearbeitete
Messungen werden nie nachträglich automatisch validiert. Der Jahresimport
verschiebt nichts. Die bewusste Monatsablage bleibt ein separater Vorgang.

Am Prüfplatz Original und Felder vergleichen. Bei fehlerhafter Extraktion
offen lassen und die Regel prüfen. Meldet der Analyzer einen eindeutigen
Fehlversuch, ist nur „Als gesehen bestätigen“ möglich. Auch im Ergebnisblock
fehlende Kontrollwerte bleiben ausdrücklich leer; den Originalbericht prüfen.
Für eine manuelle Kennzeichnung bei positivem Gerätestatus „Ausfall melden …“
wählen und den Grund angeben. Erst die Bestätigung der letzten Gruppe
speichert die Kenntnisnahme. Unter Ergebnisse stehen Kürzel, Zeitpunkt und
Grund getrennt vom Gerätestatus. Das ist weder eine Validierung noch eine
Exportfreigabe. Ein Fehlversuch trägt nicht zur Auswertung bei. Nach Sichtung
sperrt er für sich allein weder Abschluss noch Ablage.

## Unbekannter Test

In Diagnose den Bericht und beim unbekannten Abschnitt „Regel testen“
wählen. Die Feldliste trennt den Kopf von den tatsächlichen Kontrollfeldern.
Grün bedeutet ausschließlich, dass die Vorlage alle Felder genau einmal
und nicht leer liest. Gelb bedeutet nacharbeiten bzw. nur Kopfdaten.
Rot bedeutet keine assayspezifischen Treffer. Ein unklarer Abschnitt oder
eine veränderte Quelle ist nicht prüfbar. Abbruch und Vorlagenwechsel
schreiben nichts. Erst „Als Entwurf übernehmen“ oder „Regel anpassen“
eröffnet eine Kopie. Im Editor beide Berichte prüfen, bevor die Regel
bewusst aktiviert wird. Neue Kennungen eines bekannten Tests weiterhin
unter Änderungen zuordnen. Bereits vorhandene Ergebnisse werden durch
die Vorschau oder den Entwurf nicht verändert. Bei einem teilweise
verarbeiteten Bericht füllt die Aktivierung den fehlenden Abschnitt nicht
rückwirkend auf. Nur den fehlenden Test separat als PDF exportieren und
importieren. Die frühere Mischdatei bleibt unvollständig; sie kann nicht
als vollständig verarbeitet abgelegt werden.

## Auswertung lesen

Über Statistik → Anleitung stehen die [Einrichtung und alle sechs Regeln](../webclient/src/Statistik-SD-Westgard.txt)
auch offline zur Verfügung. Am „?“ mit Maus, Tab oder Klick nachsehen,
mit Esc schließen. Pro Kontrolle werden alle geeigneten Messungen in
zeitlicher Folge gleichmäßig verteilt. Gleichzeitige Werte bleiben
eigenständig; die Reihenfolge wird nicht für Verlaufsregeln erfunden.
In der Legende bezeichnen Pfeile die Richtung und den genauen Wert einer
entfernten Herstellergrenze. Das Band endet am sichtbaren Ausschnitt.
Die Skala umfasst sämtliche Punkte, den verfügbaren SOLL-Wert und die
eingeblendeten bestätigten SD-Linien, mit 10 % Rand auf jeder Seite.
Der Referenzmittelwert muss nicht mit dem SOLL-Wert übereinstimmen.
Am Messpunkt lassen sich Datum, IST, SOLL und Westgard-Befund aufrufen.
Die Verfahrenskennung für neue PDF-Ausgaben ist arev2-qc-pdf-v4.
Die gespeicherten alten Originale werden nicht aus dem Diagramm neu erzeugt.

## Vor dem Abschließen

Eine eingerichtete Charge mit geeigneten Werten öffnen. „Druckvorschau“
ist freiwillig. Mit „Weiter“ und „Zurück“ oder Bild↓/Bild↑ durch die Seiten
aller Kontrollen blättern. „Ganze Seite“ zeigt das Blatt, „Seitenbreite“
macht kleine Zahlen lesbar. Das Original berücksichtigt alle verfügbaren
Grenzen. Bei anderer Auswahl zeigt „Druckkopie“ zusätzlich deren Wirkung.
Esc schließt die Vorschau. Die Charge bleibt offen. Erst der getrennte
Abschluss mit Bestätigung speichert den Nachweis. Nach Änderungen die
Charge neu öffnen und die Quellen prüfen. Unter Archiv → Abschluss & PDF
lässt sich das gespeicherte Original erneut anzeigen und exportieren.

## Definition of Done aus Sicht des Labors

Diese Liste ist eine Abnahmehilfe, kein bereits erteiltes Freigabeprotokoll.

- Ich kann einen Jahresordner einrichten, neue Berichte abgeschlossener Monate
  einschließlich Nachzüglern auswählen und die Herkunft sehen. PDFs in res
  sind separat und nicht vorausgewählt. Ich kann pausieren, neu starten und
  ohne Doppelungen weiterarbeiten. Keine Quelldatei wird dabei verschoben.
- Ich kann jeden Bericht als verarbeitet, noch offen oder klärungsbedürftig
  wiederfinden. Auch für eine leere oder nicht synchronisierte Datei erkenne
  ich den nächsten Schritt. Die automatische Freigabe muss ich pro Lauf wählen.
- Bei kombinierten Berichten kann ich jeden Test einzeln abgleichen und
  zwischen Lesefehler, Fehlversuch und korrektem Ergebnis unterscheiden.
  Gesehene Fehlversuche bleiben nachvollziehbar, aber ohne Freigabe und
  ohne Statistikeinfluss. Andere offene Fälle blockieren weiter.
- ENA-Profil bleibt ohne Statistik prüfbar. Bei einem unbekannten Test
  kann ich eine Vorlage prüfen, die Bewertung erklären, abbrechen oder
  mit einer eigenen Kopie und Zweitprüfung weiterarbeiten.
- Ohne mündliche Einweisung kann ich ein Profil anlegen, Kontrollfelder
  zuordnen, eine Referenz je Kontrolle festlegen und auffällige Werte
  samt Grenzlinien und Westgard-Befunden nachvollziehen. Die Bedienung
  gelingt mit Maus und Tastatur auch bei 800 × 600 und 125 %.
- Ich kann Quellen prüfen, mit oder ohne Vorschau abschließen und den
  unveränderten Bericht im Archiv wiederfinden. Ein veralteter Stand
  kann nicht abgeschlossen werden. Nachträge bleiben sichtbar.
- Das Labor hat den Gesamtweg mit eigenen Fällen fachlich bestätigt.
  Alle technischen Pflichtprüfungen sind bestanden, eine geeignete
  Installation ist gesondert geprüft und freigegeben.
