# Changelog

## 0.22.0 – Full HD parallel zu 4K

- Wahlweise 1920 × 1080 über DLNA/MPEG-TS, HLS, eigene M3U-Liste und Browser. Die bisherigen URLs, Kanalnummern und Originalstreams bleiben erhalten.
- Ein gemeinsamer Encoder pro abgerufenem Full-HD-Kanal mit VAAPI, CPU-Ersatz und automatischer Abschaltung. Die Verwaltung zeigt den Status an.

## 0.21.0 – TimescaleDB-Energie und Klima

- Lesender PostgreSQL-Zugang über einen eigenen Benutzer und ein Passwort in den App-Optionen.
- TV-Dashboards für Energie, PV und MPPT, Batterie und Ladeherkunft, Wärmepumpe sowie Temperaturen.
- Auswahl von 24 Stunden, 7 oder 30 Tagen, 12 Monaten und 5 Jahren. Datenlücken und geschätzte Ladequellen werden gekennzeichnet.

## 0.20.0 – Hintergrundmusik und Weihnachtsrückblick

- MP3-Dateien in Blöcken hochladen, kurz probehören und pro Thema in Endlosschleife abspielen.
- Optionaler Weihnachtsmodus vom 25. Dezember bis einschließlich 30. November. Jede Runde zeigt Türchen 24 und anschließend standardmäßig vier zufällige frühere Tage mit Fotos, stummen Clips und Tagesvideo. Ab 1. Dezember gilt wieder der reguläre Ablauf.

## 0.19.1 – Bitratenvergleich

- Der TS-Latenztest unterstützt 2, 6, 12 und 24 Mbit/s je Verbindung. Die gewählte Rate erscheint im Bild. Ohne Parameter bleiben es 6 Mbit/s.
- Alle vier Sekunden erklingt ein leiser, weich ausklingender Zweiklang mit einem Lichtimpuls.

## 0.19.0 – Latenztest

- Eigene Themenkanäle können am TS-Ausgang ein direkt kodiertes Messbild mit Millisekundenuhr, Bildzähler und Testton senden. HLS und die bisherigen Programme bleiben unverändert.
- Die Serverzeit ist für Vergleichsmessungen im Heimnetz über `/zeit.json` abrufbar.

## 0.18.1 – Energiefluss auf dem Fernseher

- „Energiefluss jetzt“ und „Energiefluss heute“ zeigen die Summe oberhalb der Bilanz. Schmalere, halbtransparente Bänder in Pastellfarben mit feinen Längslinien lassen den Hintergrund durchscheinen.
- Auf hellem Eisglas sind die Farben für bessere Lesbarkeit abgedunkelt. Kleine positive Flüsse bleiben sichtbar.

## 0.18.0 – Live-Dashboards

- „Meine Dashboards“ verwaltet wiederverwendbare Vorlagen für Temperaturkarten, Temperaturverlauf, Wetter, Vorhersage sowie aktuelle und tägliche Energieflüsse. Änderungen gelten für alle Verwendungen. Kopien sind unabhängig.
- Das neue Ablauf-Element „Live-Dashboard“ unterstützt Dauer, Überblendung und eine TV-Vorschau mit ungespeicherten Einstellungen. Das Thema gibt Layout, Flächenstil, Unschärfe und Titelposition vor.
- Gemeinsame Entitätssuche für Dashboards, Kopf- und Fußzeile. Sensoren lassen sich nach Name, ID oder Einheit suchen und für die TV-Anzeige umbenennen.
- Native 4K-Darstellung mit gepufferter Hintergrundfläche und HA-Datenabruf außerhalb des Bildtakts. Bestehende Themen bleiben unverändert.

## 0.17.0 – Bedienung und Vorschau

- Kamera-Darstellung „Zum Hintergrund ausblenden (transparent)“ lässt das Themenbild am unteren Rand und außerhalb des freien Ausschnitts durchscheinen. Der bisherige schwarze Verlauf bleibt auswählbar.
- Die Themenkonfiguration lässt sich zusammenklappen. Eine feste Speicherleiste und Speicherknöpfe an den Ablaufkarten erlauben das Speichern von jeder Position; Rückgängig und Wiederholen arbeiten mit dem Änderungsverlauf des geöffneten Editors.
- Die Live-Vorschau zeigt das ausgewählte Ablauf-Element mit aktuellen Entwurfseinstellungen. Die Video-Beispielvorschau reagiert direkt auf Ansicht und Beschnitt.

## 0.16.0 – Themeneditor in Studio-Ansicht und Kanalnummern

- Ablauf-Elemente als aufklappbare Karten mit Elementtyp, Dauer bzw. Videoanzahl, Position und kleiner Medienvorschau. Einzelne Einstellungen sind nach Quelle, Bildausschnitt und Wiedergabe gruppiert. Kameravorschau und Einstellungen stehen bei breiten Fenstern nebeneinander.
- Medienvorschauen nutzen vorhandene Standbilder oder ein kleines, zwischengespeichertes Einzelbild. Auf kleinen Bildschirmen stehen die Einstellgruppen untereinander.
- Themenkopf im gleichen Studio-Stil mit Hintergrund, Kanal, Radio, Live-Vorschau sowie gemeinsamer Bildaufteilung mit Kopf- und Fußzeilenwerten. Die Grafik passt sich den eingegebenen Randhöhen an.
- Eigene Themenkanäle zeigen ihre permanente Kanalkennung und Kanalnummer. Optional kann eine freie Wunschkanalnummer vergeben werden; bestehende und deaktivierte Kanäle behalten ihre Reservierung, solange die Nummer nicht ausdrücklich geändert wird.

## 0.15.0 – Kamerazoom und Wolkenstreifen

- Im Kameraelement die vier Ecken des Rahmens ziehen oder den Zoomregler nutzen. „Nativ“ stellt die Originalgröße der Bildmitte wieder her. Vorhandene Kameraelemente behalten ihre bisherige Größe.
- „Frei“ erlaubt voneinander unabhängige Breite und Höhe. „Wolkenstreifen“ wählt das obere Drittel des Panoramas mit auslaufender Spiegelung. Als Alternative stehen Ausblenden, schwarzer Rand und Dehnen zur Verfügung.
- Die Vorschau der Bildmitte zeigt den Effekt und die Schwenkbewegung. Die tatsächliche Strecke wird auf die verfügbare Breite begrenzt.

## 0.14.0 – Bildaufteilung, Aufnahmeinfo und Wiedergabe

- Höhe der oberen und unteren Leiste pro Thema in geraden Pixeln wählen. Die Mitte, der Kamerarahmen und der Videobeschnitt passen sich an. Voreinstellung 300 / 1560 / 300 Pixel.
- Mittig im Kopf erscheint die Kamerabildzeit einschließlich Sekunden oder der Serienname mit Aufnahmedatum. Ohne Kopf oder bei ausgeschalteten Balken entfällt die Anzeige.
- Für 30-fps-Zeitraffer ist 83⅓ % die neue Vorgabe, sofern kein Tempo gespeichert wurde. So passen 30 Bilder in 1,2 Sekunden bei 25 fps. Der Bildmischer plant die Ausgabetermine fortlaufend.
- Für Live- und Themenkanäle steigt die Zielbitrate von 16 auf 22 Mbit/s bei weiterhin maximal 25 Mbit/s. Die liview-Originale bleiben unverändert.

## 0.13.0 – Native Kamera, Schwenk, Videoausschnitt und Tempo

- Das Kamerabild nutzt standardmäßig einen nativen Ausschnitt von 3840 × 1560. Im Themeneditor den Rahmen auf dem aktuellen Panorama verschieben und die Bewegung mit „Schwenk testen“ prüfen. Alternativ bleibt „Gesamtpanorama“ mit Aufnahmezeit verfügbar.
- Standard für Kameraelemente und leere Abläufe ist ein sanfter Schwenk über 400 Pixel mit wechselnder Richtung. Bei Dauer 0 dauert eine Strecke 30 Sekunden, danach kehrt der Schwenk um. Kleinere Quellen als das Mittelfeld verwenden die bisherige Panoramaansicht.
- Im Themeneditor unter **Videos** füllt die Ansicht **4K · volle Breite** das Mittelfeld mit 3840 × 1560 Pixeln. Der Regler verschiebt den Ausschnitt senkrecht. **Ganzes Bild mit Rand** zeigt wie bisher Serie und Datum im Seitenrand.
- Zeitraffer im Themenablauf lassen sich mit 50, 75 oder 100 % abspielen. Ohne gespeicherte Auswahl gelten auch für bestehende Abläufe volle Breite, mittiger Ausschnitt und 75 %. Kalenderclips, Tagesvideos, Radio und separate Zeitrafferkanäle bleiben unverändert.

## 0.12.0 – Weniger Speicherkopien beim Senden

- Live und Themen schreiben direkt in einen freien der drei Ausgabepuffer. Das spart eine vollständige 4K-Kopie pro neu zusammengesetztem Bild. Jeder Puffer merkt sich seine eigenen Balken.
- Videos und Clips verwenden die Speicherbereiche fertig verarbeiteter Rohbilder wieder. Bildformat, Encoder, Bildrate und Tonsteuerung bleiben unverändert.

## 0.11.0 – Leistungsdiagnose und Clip-Ton

- Die Verwaltung zeigt während Live- und Themensendungen Messwerte im 10-Sekunden-Takt. Der Verlauf der letzten 8.640 Messpunkte lässt sich als JSON herunterladen. Optional liefert eine HA-Entität über die App-Option `leistung_sensor` die Leistung der Steckdose.
- Wiederholte Bilder werden je Sendelauf gezählt. Auflösung, Bildrate und Encoder bleiben unverändert.
- Im Ablauf unter **Fotos → Clip-Ton** gilt auch für bestehende Abläufe standardmäßig **nur am aktuellen Tag**. Mit **immer** ist der Ton wie bisher bei jedem Clip zu hören. **Aus** schaltet alle Clips stumm. Tagesvideos bleiben stumm.

## 0.10.5 – schärfere Videos

- Live- und Themen-Kanäle werden mit 16 Mbit/s (Spitzen 25) statt 8 Mbit/s kodiert; bewegte Videos (Tagesvideos, Clips) verpixelten sonst sichtbar.

## 0.10.4 – Tagesvideo, Start von vorn

- Neu: Ablauf-Element *Tagesvideo*: das Video des Tages (`tagesvideo*` im Tagesordner) ohne Ton, das Radio läuft weiter; davor und danach kurz der Hintergrund. Es fehlt unter den Fotos und im Rückblick.
- Neu: Ein Start über die Steuerung beginnt den Ablauf eines laufenden Kanals von vorn (z. B. der Adventskalender mit dem Türchen).
- Clips ohne Drehangabe werden auf der Grafikeinheit dekodiert (große Tagesvideos).

## 0.10.3 – Bild und Ton auf derselben Zeit

- Behoben: Bild und Ton des Live-Stroms lagen um einige Sekunden auseinander (gemessen 4,2 s), weil die Bildausgabe nach dem Start (ffmpeg richtet erst die Grafikeinheit ein) den Rückstand verwarf, statt ihn aufzuholen, während der Ton aufholte. Jetzt holt auch das Bild bis zu 15 s Rückstand nach; ein größerer Rückstand steht als Warnung im Protokoll. Damit passt auch der Ton von Clips wieder zum Bild.

## 0.10.2 – Clip-Ton passend zum Bild

- Behoben: Der Ton von Clips lief versetzt zum Bild. Bild und Ton bekommen im Live-Strom ihre Zeit aus der Zahl der gesendeten Bilder bzw. Abtastwerte, und beide Zähler laufen nicht gleich. Der Clip-Ton wird jetzt an der Stelle der Tonspur eingefügt, die zur Zeit seines ersten Bilds gehört. Der gemessene Versatz steht im Protokoll („Clip-Ton: … Versatz“).

## 0.10.1 – Clips mit Ton, Pause beim Tageswechsel

- Clips im Ablauf-Element *Fotos* spielen ihren Ton; das Radio wird dafür sanft auf ein Viertel abgesenkt und danach wieder aufgeblendet.
- *Fotos* mit „alle bis heute“: Pause beim Tageswechsel (Sekunden), in der der Hintergrund des Themas steht.

## 0.10.0 – Themen als eigene Kanäle, Kalender und Fotos

- Neu: Ein Thema kann als eigener Kanal laufen („als eigener Kanal“), unabhängig vom Kanal „Live“, mit fester Nummer. Die Steuerung startet und stoppt ihn über den Namen des Themas.
- Neu: „Uhr und Werte oben und unten“ lässt sich je Thema abschalten.
- Neu: Ablauf-Element *Kalender*: Bilderkalender (z. B. Adventskalender) aus einem Ordner unter `/media`; die Kamera fährt auf das Türchen des Tages, das sich öffnet. Die Lage der Türchen erkennt die App selbst.
- Neu: Ablauf-Element *Fotos*: Fotos und kurze Clips des Tages oder aller Tage bis heute über das ganze Bild; nach dem Kalender wächst das erste Foto aus dem Türchen.
- Live startet mit einem schwarzen statt einem grünen Bild, falls das erste Bild noch vorbereitet wird.

## 0.9.6 – Speicher nach Live wieder frei

- Behoben: Nach dem Ende eines Live-Laufs behielt die App rund 500 MB, bis zum nächsten Neustart. Bilder, Puffer und Video-Abschnitte werden jetzt beim Ende vollständig losgelassen und an das System zurückgegeben.
- Während eines Laufs gibt ein Video seinen Speicher frei, sobald es zu Ende ist, nicht erst am Ende der Runde.

## 0.9.5 – Kamerabild auch nachts, Videos beschriftet

- Das Kamerabild zeigt jetzt immer das neueste Bild der Kamera, nachts also das Graubild (Infrarot). Es kommt aus `latest-any.jpg` von liview-ha; gibt es diese Datei nicht (ältere liview-ha), bleibt es wie bisher beim letzten Farbbild `latest.jpg`.
- Videos im Ablauf tragen rechts unten im Rand neben dem Video die Serie und den Aufnahmetag (z. B. „Sonnenaufgang 30.11.2026“, bei Zeiträumen „Zeitraum 13:30–15:00“), so wie das Kamerabild seine Uhrzeit.

## 0.9.4 – Videos ohne Ruckeln

- Behoben: Videos im Live-Kanal ruckelten. Rechnen und Senden liefen nacheinander; dauerte beides länger als 40 ms, ging dasselbe Bild mehrfach hinaus und das Video rückte zu langsam vor. Jetzt schickt ein eigener Faden im festen Takt das jeweils neueste fertige Bild, während das nächste schon gerechnet wird, und Videos rücken nach der Uhr vor.
- Verwaltung: Der Zähler heißt jetzt „Wiederholte Bilder“ und zählt nur Wiederholungen während Video oder Überblendung (sollte 0 bleiben).
- Verwaltung: Beim Öffnen eines Themas lädt der Editor den aktuellen Stand, damit ein länger offenes Fenster keine neueren Änderungen überschreibt.

## 0.9.3 – Live flüssig

- Behoben: Mit 0.9.2 lief Live, aber ffmpeg nahm nur etwa 5 der 25 Bilder pro Sekunde ab (zu viele verspätete Bilder). Die Bilder (je 12 MB) gehen jetzt über eine lokale TCP-Verbindung mit großem Puffer statt durch eine Pipe.

## 0.9.2 – Live startet wirklich wieder

- Behoben: Der Live-Kanal startete auf HAOS auch mit 0.9.1 nicht. Ursache (dank der neuen ffmpeg-Meldungen im Protokoll gefunden): Die Bilder kamen ohne Farbangaben bei ffmpeg an, und ffmpeg 7.1 konnte sie nach dem Hochladen auf die Grafikeinheit nicht mehr umrechnen. Sie werden jetzt vorher als BT.709 mit begrenztem Bereich gekennzeichnet. Vermutlich war das auch der Fehler in 0.9.0.

## 0.9.1 – Live startet wieder auf HAOS

- Behoben: In 0.9.0 brach der Live-Kanal auf HAOS nach etwa 5 s ab und startete in Schleife neu (kein Bild). Die Bilder gehen jetzt wieder mit festen 25 Bildern pro Sekunde an ffmpeg, wie bis 0.8.3; unveränderte Bilder werden einfach wiederholt.
- Warnungen und Fehler von ffmpeg erscheinen im Protokoll der Verwaltung.
- Endet ffmpeg in den ersten 15 s mit einem Fehler, wartet die App 30 s vor dem nächsten Versuch.

## 0.9.0 – Ablauf mit Videos und Überblendungen

- Ein Thema kann einen **Ablauf** haben, der in Schleife läuft: *Vollbild* (nur das Hintergrundbild, für eine Dauer), *Kamerabild* (für eine Dauer) und *Videos* aus liview-ha (eine Serie oder alle; neueste, von heute, von gestern, Favoriten, ab n Sternen oder zufällig; Anzahl). Zwischen den Abschnitten wird weich überblendet (Vorgabe 2 s, einstellbar, 0 = Schnitt), beim Vollbild auch die Balken. Ohne Ablauf zeigt Live wie bisher das Kamerabild.
- Videos erscheinen ganz (2772×1560) mit dem Hintergrund des Themas links und rechts; die Grafikeinheit dekodiert und verkleinert sie. Die Videos werden je Runde neu ausgewählt, neue kommen also dazu.
- Neue Bauweise des Live-Bilds: Die App setzt das ganze Bild zusammen (Balken nur bei Änderung, Mittelfeld je Bild) und schickt es nur, wenn sich etwas ändert: 25 Bilder/s bei Videos, 12,5 bei Überblendungen, sonst einmal pro Sekunde. ffmpeg stempelt nach Uhr und füllt auf 25 Bilder/s auf. Bild und Ton bleiben dadurch im Gleichlauf.
- Verwaltung: Ablauf im Themen-Editor (Typ, Dauer bzw. Serie/Auswahl/Anzahl, Reihenfolge, Überblendung), im Stand der laufende Abschnitt.
- Neu im Image: python3-numpy.

## 0.8.3 – Steuerung aus Automationen, weniger Arbeitsspeicher

- Steuerung für Automationen (nur aus dem Netz von Home Assistant): `POST /steuerung/start` mit Thema (nur für diesen Lauf) und Dauer in Minuten startet Live sofort, `POST /steuerung/stop` beendet, `GET /steuerung/status` zeigt den Stand. Am Ende eines Laufs (Dauer, Stop oder niemand schaut mehr) sendet tvsender-ha das Ereignis `tvsender_ha_live_ende`, z. B. um den Fernseher in den Kunst-Modus zu schalten. Beispiele in der README.
- Der Kanal „Zeitraffer“ läuft wie die Serienkanäle nur noch, solange jemand zuschaut (spart in Ruhe etwa 190 MB: ffmpeg und HLS-Stücke).
- Nach jedem Neuzeichnen und nach dem Ende von Live gibt die App freigegebene Bilder an das System zurück; die Vorschau der Verwaltung behält keine Zwischenbilder mehr.
- Verwaltung, „Stand“: Lauf per Automation und die Adresse für `rest_command`.

## 0.8.2 – Diagnose: Speicher und Überlagern auf der Grafikeinheit

- Verwaltung, Abschnitt „Stand“: Speicher des Containers (Programme, Dateicache, tmpfs), jeder Prozess mit seinem Anteil (App, ffmpeg Live, ffmpeg Radio, Kanäle) und die Größe der HLS-Stücke.
- Diagnose der Grafikeinheit: Nachbau des Live-Kanals (ein Bild pro Sekunde), Überlagern im eigentlichen Aufbau (durchsichtige Balken-Ebene über einem Video, auf der Grafikeinheit und auf der CPU), längere Fehlermeldungen und die Hilfe zu `overlay_vaapi`.
- Für die Fehlersuche: `POST verwaltung/probe` testet einen ffmpeg-Filter mit festen Eingaben (Testbild, Balken-Ebene, neuestes liview-Video) ohne Ausgabedatei; nur über Home Assistant (Ingress) erreichbar.

## 0.8.1 – Radio, Uhr ohne Sekunden, lesbare Werte

- Radio im Kanal „Live“: je Thema ein Sender aus dem Senderverzeichnis radio-browser.info (Suche in der Verwaltung, Probehören im Browser) und eine Lautstärke (Vorgabe 50 %). Ohne Sender läuft eine stille Tonspur. Bricht der Sender ab, geht es mit Stille weiter, und die App verbindet sich selbst neu; das Bild läuft davon unberührt.
- Die Uhr zeigt Stunden und Minuten: Der Fernseher spielt den Strom etwa 14 s verspätet ab, Sekunden gingen dadurch sichtbar falsch. Neu gezeichnet wird nur noch, wenn sich etwas ändert.
- Werte: Zeitstempel erscheinen als Uhrzeit (z. B. Sonnenaufgang 08:00), Wetterlagen und Zustände auf Deutsch (bewölkt, an/aus). Neu wählbar sind Höchst- und Tiefstwert von heute und morgen aus einer Wetter-Entität („… – heute (Höchst/Tiefst)“).
- Der Hinweis „Kamerabild hh:mm“ steht jetzt rechts unten im Kamerabild und überdeckt keine Werte mehr.
- Editor: Ungespeicherte Änderungen sind markiert („nicht gespeichert“, Speichern hervorgehoben); beim Schließen oder Wechseln kommt eine Rückfrage.
- Bild und Ton bleiben im Gleichlauf: Kommt ein Bild zu spät, wird es doppelt geschickt, statt dass das Bild hinter den Ton zurückfällt.
- Nach dem Ende von Live gibt die App die Zwischenbilder frei.
- Basis-Image Debian trixie statt bookworm (ffmpeg 7.1, Mesa 25): Die Diagnose zeigt, ob die Grafikeinheit damit auch Videos überlagern kann (`overlay_vaapi`).

## 0.8.0 – tvsender-ha: neues öffentliches Repository, Themen verwalten

- Neuer Name **tvsender-ha**, neues öffentliches Repository `DrDoing/tvsender-ha`. Es lässt sich in HA ohne Zugriffstoken hinzufügen. Nachfolger der App „TV-Sender“; die Bilder und Videos kommen von [liview-ha](https://github.com/DrDoing/liview-ha) aus `/media/liview`.
- Die neue App beginnt mit leerem `/data`: Die Serienkanäle bekommen ihre Nummern neu (ab 3), und das Thema „Standard“ übernimmt von liview-ha nur das Hintergrundbild (`hintergrund.jpg`). Die Werte in den Balken werden in der Verwaltung gewählt.
- In der Verwaltung (Seitenleiste „TV-Sender“) gibt es den Abschnitt „Themen“: anlegen, kopieren, löschen, umbenennen und aktivieren. Das aktive Thema gilt ab der nächsten Sekunde, auch bei laufendem Live-Kanal.
- Hintergrund hochladen: Das Bild wird auf 3840×2160 zugeschnitten, ein Regler verschiebt den Ausschnitt nach oben/unten bzw. links/rechts. Das Original bleibt gespeichert. Große Fotos verkleinert die Seite vor dem Hochladen.
- Werte in den Balken aus der Liste der Entitäten von Home Assistant wählen (Suchfeld mit Vorschlägen), Anzeigename vorbelegt, Reihenfolge änderbar; oben höchstens 2, unten 6.
- Vorschaubild des Live-Bilds je Thema mit aktuellen Werten, ohne dass der Kanal laufen muss.

## 0.7.0 – Live aus tv_sender, auf der Grafikeinheit

- Den Kanal „Live“ zeichnet tv_sender jetzt selbst: Hintergrund des Themas, in der Mitte das neueste Kamerabild von liview, oben und unten Balken (300 statt 540 px) mit Uhr mit Sekunden, Datum und Werten aus Home Assistant (alle 10 s aktualisiert).
- Gezeichnet wird einmal pro Sekunde und nur die Uhr; kodiert wird auf der Grafikeinheit des Rechners (VAAPI, `h264_vaapi`), ohne Grafikeinheit mit libx264.
- Der Kanal läuft nur, solange jemand zuschaut, und endet 2 min nach dem letzten Abruf.
- Thema „Standard“: beim ersten Start aus den Live-Einstellungen von liview übernommen (Hintergrund, Werte oben und unten). Themen verwalten kommt mit 0.8.0.
- Neu: Verwaltungsseite in der Seitenleiste von HA (Ingress) mit Stand, Diagnose der Grafikeinheit und Protokoll.
- Entfallen: Einspeisung von liview (`/einspeisen/live`, `/bedarf`, `warten.ts`). Vor dem Update in liview `live_aktiv` ausschalten.

## 0.6.1 – Arbeitsspeicher

- Behoben: Der Sender füllte nach und nach den Arbeitsspeicher von HAOS (gemessen 16 GB nach knapp zwei Tagen). ffmpeg löschte die HLS-Stücke früherer Läufe nicht, und die Warteschleife von „Live“ schrieb ein einziges Stück ohne Ende.
- Der Sender räumt alle 10 s selbst auf: Stücke, die in keiner Playlist mehr stehen, werden gelöscht. Pausiert ein Serienkanal, wird sein Ordner geleert.
- Die Warteschleife von „Live“ läuft über eine ffconcat-Liste wie der Zeitraffer statt über `-stream_loop`.
- Sicherung: Wird ein Stück größer als 200 MB, bricht der Kanal den Lauf ab und meldet einen Fehler im Log; „Live“ zeigt dann den Platzhalter.

## 0.6.0 – Live nur bei Bedarf

- liview rechnet den Live-Strom nur noch, solange jemand Kanal „Live“ abruft. Es fragt dazu `/einspeisen/live/bedarf` ab; der Bedarf endet 20 s nach dem letzten Abruf. Abfrage wie Einspeisung nur aus dem Netz der Add-ons.
- Bis die Einspeisung läuft, spielt der Kanal `live/warten.ts` von liview in Schleife (das Hintergrundbild, gleiche Kodierung, nichts wird umgerechnet). Schreibt liview die Datei neu, beginnt die Schleife innerhalb von 10 s neu. Ohne die Datei bleibt es beim Platzhalter „Warte auf liview“.

## 0.5.0 – Kanal je Serie

- Für jede liview-Serie gibt es einen eigenen Kanal, zum Beispiel „Sonnenaufgang“, „Schwenk“ oder „Wolken“, mit den neuesten Videos dieser Serie (Option `serien_anzahl`, Standard 7). Alle Zeitraum-Renderings teilen sich den Kanal „Zeiträume“.
- Neue Serien bekommen innerhalb einer Minute ihren Kanal. Die Nummern bleiben fest (ab 3, gemerkt unter `/data`), auch wenn später weitere Serien dazukommen.
- Serienkanäle laufen nur, solange jemand zuschaut, und pausieren 2 min nach dem letzten Abruf. Der erste Abruf wartet, bis der Kanal läuft.
- Kanal „Zeitraffer“ und Serienkanäle zeigen neue Videos sofort und nicht erst nach Ende der 15-min-Runde.
- Der TS-Strom für DLNA endet, wenn 60 s lang kein neues Stück kommt.
- Abspielseite: Bei vielen Kanälen brechen die Kacheln in eine zweite Zeile um.

## 0.4.0 – Kanal „Live“

- Neuer Kanal „Live“: liview setzt das Bild zusammen und schickt es als MPEG-TS per HTTP-POST an `/einspeisen/live`. Der TV-Sender wandelt nichts um, sondern schneidet den Strom mit `-c copy` in HLS-Stücke im Arbeitsspeicher.
- Ohne Einspeisung zeigt der Kanal „Warte auf liview“. Kommt eine Einspeisung, ist das Bild nach etwa einer Sekunde umgeschaltet.
- Angenommen werden Einspeisungen nur aus dem Netz der Add-ons, nicht aus dem Heimnetz, und nur eine zur Zeit.
- Über DLNA aus Home Assistant ist der Kanal unter `http://<HA-IP>:8080/live/tv/tv/2.ts` erreichbar.

## 0.3.0 – Anmeldung für IPTV Smarters

- Xtream-Codes-Schnittstelle (`player_api.php`): IPTV-Apps wie IPTV Smarters Pro melden sich mit Server `http://<HA-IP>:8080` und beliebigem Benutzer und Passwort an.
- Kanäle als HLS (`/live/<benutzer>/<passwort>/<nr>.m3u8`) oder als durchgehender MPEG-TS-Strom (`.ts`), je nach Einstellung der App

## 0.2.1

- Nach einem Neustart des Add-ons laufen die Stücknummern weiter statt bei 0 zu beginnen. Ein Fernseher, der gerade abspielt, fängt sich dadurch selbst wieder.

## 0.2.0 – Abspielseite für den TV-Browser

- `http://<HA-IP>:8080/` ist jetzt eine Abspielseite für den Fernseher: Vollbild-Video, oben Kanalname und Uhrzeit, unten Kanal-Kacheln.
- Bedienung mit der Fernbedienung: ◀ ▶ Kanal wählen, OK umschalten, ▲ ▼ bzw. Programm +/− direkt umschalten. Die Leisten blenden sich nach 6 s aus.
- Der zuletzt gewählte Kanal wird im Browser gemerkt.
- Spielt der Browser HLS selbst ab (VIDAA), wird das genutzt; sonst hls.js (PC-Browser).
- Steht das Bild 15 s, lädt die Seite den Kanal neu.

## 0.1.0 – Etappe 1: Kanal „Zeitraffer“

- Playlist `http://<HA-IP>:8080/playlist.m3u` für eine IPTV-App; die Kanal-Adressen nehmen die IP, unter der die Playlist abgerufen wurde.
- Kanal „Zeitraffer“: die neuesten liview-Videos eines Formats als Endlosschleife, ohne Umwandeln, als HLS in 4-s-Stücken
- Liest `index.json` von liview (ab 0.3.0); ältere liview-Versionen: Ordner `videos/`, Format per ffprobe
- Ohne Videos zeigt der Kanal einen Hinweis statt eines Fehlers.
- HLS-Stücke liegen im Arbeitsspeicher, nicht auf der SSD.
