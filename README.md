# tvsender-ha

Home-Assistant-App: macht aus den Bildern und Videos von [liview-ha](https://github.com/DrDoing/liview-ha) Fernsehkanäle für eine IPTV-App, gedacht für einen Hisense Canvas (VIDAA). Sie liest nur aus `/media/liview` über die Datei-Schnittstelle von liview-ha (`index.json`, `latest-any.jpg`, `latest.jpg`, `hintergrund.jpg`). Änderungen stehen in [tvsender-ha/CHANGELOG.md](tvsender-ha/CHANGELOG.md).

Stand **0.22.0**: Kanal „Zeitraffer“ mit den neuesten Videos als Endlosschleife, je Serie ein eigener Kanal, Kanal „Live“ mit Kamerabild, Videos und Überblendungen nach einem Ablauf je Thema, Themen als eigene Kanäle (z. B. ein Adventskalender mit Türchen und Fotos), Uhr, Werten aus HA und Radio, auf der Grafikeinheit kodiert, Verwaltungsseite in HA mit Themen für den Live-Kanal, Abspielseite für den TV-Browser, Anmeldung für IPTV Smarters.

Neuere HA-Versionen nennen Add-ons „Apps“. Die Wege unten verwenden diese Bezeichnungen.

## Installation

1. liview-ha muss installiert sein und laufen.
2. In HA: Einstellungen → Apps → „App installieren“ (unten rechts) → ⋮ → Repositories → `https://github.com/DrDoing/tvsender-ha` hinzufügen.
3. „tvsender-ha“ installieren. Das Image wird auf dem HAOS-Rechner gebaut, das dauert einige Minuten.
4. Starten, „In Seitenleiste anzeigen“ und „Watchdog“ einschalten.
5. In der Seitenleiste „TV-Sender“ öffnen: unter „Themen“ beim Thema „Standard“ die Werte für die Balken des Live-Kanals wählen.

Im Themeneditor sind Hintergrund und Kanal, Radio, Bildaufteilung mit Kopf- und Fußzeilenwerten sowie der Ablauf zusammengefasst. Eigene Themenkanäle erhalten automatisch eine dauerhaft reservierte Nummer ab 3 und die feste Kennung `thema-<id>`. Im Editor lässt sich alternativ eine freie Kanalnummer vergeben. Bereits reservierte Nummern (einschließlich deaktivierter Kanäle) sind geschützt. Nach einer Änderung der Kanalnummer die Senderliste der IPTV-App aktualisieren.

**Update:** Im Store ⋮ → „Nach Updates suchen“, dann bei tvsender-ha „Aktualisieren“. Das Image wird neu gebaut.

## Am Fernseher

1. Im Browser des Fernsehers `http://<HA-IP>:8080/` öffnen und als Favorit ablegen. Die IP-Adresse verwenden, nicht `homeassistant.local`: über IPv6 antwortet der Port nicht. Bedienung: ◀ ▶ Kanal wählen, OK umschalten, ▲ ▼ direkt umschalten.
2. Aus Home Assistant per DLNA (am Canvas erprobt, weckt den Fernseher auch aus dem Kunst-Modus): Aktion `media_player.play_media` auf den Fernseher mit `media_content_id: http://<HA-IP>:8080/live/tv/tv/<nr>.ts` und `media_content_type: video/mp2t`. `<nr>` ist 1 für „Zeitraffer“, 2 für „Live“ und ab 3 je ein Kanal pro liview-Serie. Die Nummern stehen in der Playlist (`tvg-chno`) und unter `http://<HA-IP>:8080/kanaele.json`.
3. Alternativ eine IPTV-App:
   - **IPTV Smarters Pro** (Anmeldung mit Xtream Codes): Server `http://<HA-IP>:8080`, Benutzer und Passwort beliebig, z. B. `tv` / `tv`.
   - Apps mit M3U-Adresse: `http://<HA-IP>:8080/playlist.m3u`; am Canvas erprobt mit **SS IPTV** (Kanäle als Kacheln, Bedienung mit der Fernbedienung), am PC geht dieselbe Adresse in VLC.

## Full HD für zusätzliche Geräte

Die bisherigen Adressen und die 4K-Ausgabe bleiben erhalten. Für Fernseher mit Full HD gibt es dieselben Kanalnummern in einer zweiten Ausgabe. Die folgenden Pfade an `http://<HA-IP>:8080` anhängen und `<nr>` durch die Kanalnummer ersetzen.

| Verwendung | Pfad |
|---|---|
| Durchgehender MPEG-TS für DLNA, Typ `video/mpeg` | `/1080p/<nr>/live.ts` |
| HLS für einen Kanal | `/1080p/<nr>/live.m3u8` |
| Senderliste für IPTV-Apps | `/1080p/playlist.m3u` |
| Abspielseite im Browser | `/?aufloesung=1080p` |

Je Kanal teilen sich alle Full-HD-Player eine Umwandlung der fertigen Originalsegmente. Das Bild wird auf 1920 × 1080 skaliert und als H.264 High Level 4.1 mit 5 Mbit/s Zielrate ausgegeben. Vorhandener AAC-Ton bleibt erhalten. Die Verwaltung zeigt unter „Full HD“ den aktiven Encoder an. Bevorzugt wird VAAPI, bei Ausfall übernimmt libx264 auf der CPU. Nach 35 Sekunden ohne Abruf endet die Umwandlung. Der ursprüngliche Kanal hat seine eigene Nachlaufzeit. Der Kaltstart und die zusätzliche Pufferung können einige Sekunden dauern. Der direkte TS-Latenztest bleibt auf seiner bisherigen Adresse, über Full HD läuft das reguläre Programm.

## Steuerung aus Home Assistant (Automationen)

Eine Automation kann den Kanal „Live“ mit einem bestimmten Thema starten und danach den Fernseher darauf schalten. Die Steuerung ist nur aus dem Netz von Home Assistant erreichbar, unter dem Namen der App (steht in der Verwaltung unter „Automation“, z. B. `http://<repo-kennung>-tvsender-ha:8080`), nicht über die IP-Adresse.

| Aufruf | Wirkung |
|---|---|
| `POST /steuerung/start` mit `{"thema": "<Name oder id>", "dauer": <Minuten>}` | Live rechnet sofort los, auch bevor der Fernseher abruft (3 min Schonfrist). Das Thema gilt nur für diesen Lauf, danach wieder das aktive aus der Verwaltung. `dauer` ist freiwillig. |
| `POST /steuerung/stop` | beendet den Lauf, das Thema geht zurück; mit `{"thema": …}` den Lauf eines Themas mit eigenem Kanal |
| `GET /steuerung/status` | `aktiv`, `kanal`, `pfad` (`/live/tv/tv/2.ts`), `thema`, `seit`, `bis`, `laeuft`, dazu `themenkanaele` mit denselben Angaben je Themen-Kanal |

Hat das Thema einen eigenen Kanal (siehe unten), startet und stoppt `start`/`stop` diesen Kanal statt Live; `kanal` und `pfad` in der Antwort nennen seine Nummer.

Der Lauf endet nach `dauer`, per `stop` oder wenn nach der Schonfrist 2 min niemand mehr abruft. Dann sendet tvsender-ha das Ereignis **`tvsender_ha_live_ende`** mit `grund` (`dauer`, `stop`, `niemand`), `thema` und `kanal`. Den Fernseher steuert tvsender-ha nicht; das machen die Automationen.

```yaml
rest_command:
  tvsender_start:
    url: http://<repo-kennung>-tvsender-ha:8080/steuerung/start
    method: post
    content_type: application/json
    payload: '{"thema": "{{ thema }}", "dauer": {{ dauer | default(0) }}}'
  tvsender_stop:
    url: http://<repo-kennung>-tvsender-ha:8080/steuerung/stop
    method: post

automation:
  - alias: Morgens Live auf dem Fernseher
    triggers:
      - trigger: time
        at: "07:05:00"
    actions:
      - action: rest_command.tvsender_start
        data:
          thema: Guten Morgen
          dauer: 60
      - delay: 3
      - action: media_player.play_media
        target:
          entity_id: media_player.fernseher_dlna
        data:
          media_content_id: http://<HA-IP>:8080/live/tv/tv/2.ts
          media_content_type: video/mp2t
  - alias: Nach Live zurück in den Kunst-Modus
    triggers:
      - trigger: event
        event_type: tvsender_ha_live_ende
    actions:
      - action: script.kunstmodus   # eigenes Skript, das den Fernseher in seinen Ruhe-/Kunst-Modus schaltet
```

Hinweise für den Hisense Canvas (VIDAA): DLNA weckt ihn auch aus dem Kunst-Modus. Nach einem Neustart des Fernsehers kann die DLNA-Entität „nicht verfügbar“ sein, weil er eine neue UPnP-Kennung meldet; dann hilft `homeassistant.reload_config_entry` für die DLNA-Integration vor `play_media`. In den Kunst-Modus kommt er verlässlich mit den Tasten Home, 4 s warten, Power über die VIDAA-Integration; `launch_app` „Art Gallery“ öffnet nur die Galerie.

## Optionen

| Option | Bedeutung |
|---|---|
| `liview_path` | Ablage von liview-ha, wie dort `storage_path` |
| `zeitraffer_anzahl` | so viele der neuesten Videos laufen im Kanal „Zeitraffer“ |
| `serien_anzahl` | so viele der neuesten Videos laufen in jedem Serienkanal |
| `log_level` | Ausführlichkeit des Protokolls |

**Von unterwegs:** Port 8080 ist nur im Heimnetz erreichbar, der Fernzugriff von Home Assistant reicht ihn nicht durch. Über ein VPN nach Hause (Tailscale-App, WireGuard des Routers o. ä.) gilt dieselbe Adresse. Eine Portfreigabe im Router ist nicht vorgesehen: Der Sender hat keine Anmeldung.

## Kanal „Live“

tvsender-ha zeichnet das Bild selbst: Hintergrund des Themas, in der Mitte das neueste Kamerabild von liview-ha (`latest-any.jpg`, nachts also grau; mit älteren liview-ha-Versionen das letzte Farbbild `latest.jpg`), oben und unten Balken mit Uhr (Stunden und Minuten), Datum und Werten aus Home Assistant, dazu auf Wunsch ein Radiosender als Ton. Gezeichnet wird einmal pro Sekunde, kodiert auf der Grafikeinheit (VAAPI, `h264_vaapi`); ohne Grafikeinheit mit libx264. Der Kanal rechnet nur, solange jemand zuschaut, und endet 2 min nach dem letzten Abruf. Wie jeder HLS-Strom läuft er am Fernseher etwa 14 s hinter der Wirklichkeit, deshalb zeigt die Uhr keine Sekunden.

## Latenztest im Heimnetz

Im Themeneditor bei einem eigenen Kanal „Latenztest am TS-Ausgang“ einschalten und speichern. Die nächste Verbindung mit `/live/tv/tv/<nr>.ts` liefert direkt MPEG-TS mit H.264 in 1280 × 720 bei 25 Bildern/s und AAC. Der normale HLS-Ablauf bleibt verfügbar. Zum Zurückschalten den Test deaktivieren und den Player neu verbinden. Maximal zwei gleichzeitige Testverbindungen mit je eigenem Software-Encoder und standardmäßig 6 Mbit/s.

Für einen Vergleich pro Rate neu verbinden, z. B. mit `/live/tv/tv/<nr>.ts?mbit=12`. Erlaubt sind 2, 6, 12 und 24 Mbit/s. Die Rate gilt für den gesamten Transportstrom einschließlich Füllpaketen. Das Messbild zeigt die gewählte Rate. Der HTTP-Header `X-TS-Bitrate` nennt den Sollwert in Bit/s.

Alle vier Sekunden beginnen ein 200 ms langer Lichtimpuls und ein weich ausklingender Zweiklang (392 und 587,33 Hz). Die Uhr zeigt die lokale Serverzeit zu Beginn der Bilderzeugung. Für automatische Messungen enthält die untere Zeile 48 Felder, von links jeweils niedrigstes Bit zuerst. Die ersten 16 Bits kodieren die Bildnummer, die folgenden 32 Bits die Unixzeit in Millisekunden modulo 2³². Die Mittelpunkte liegen bei x = 74 + 24 × i, y = 640. `/zeit.json` liefert `unix_ms` für den Zeitabgleich. Für die tatsächliche Latenz am Gerät Bildschirm und Lautsprecher separat messen.

## Verwaltung

In der Seitenleiste von Home Assistant unter „TV-Sender“ (Ingress): Stand mit Speicher je Prozess, Themen, Diagnose der Grafikeinheit, Protokoll.

**Themen:** Ein Thema legt fest, wie „Live“ aussieht: Hintergrundbild und bis zu 2 Werte im Balken oben und 6 unten. Themen lassen sich anlegen, kopieren, löschen und aktivieren; das aktive Thema gilt ab der nächsten Sekunde, auch wenn gerade jemand zuschaut. Ein hochgeladenes Bild wird auf 3840×2160 zugeschnitten, ein Regler verschiebt den Ausschnitt; das Original bleibt erhalten. Die Werte werden aus der Liste der Entitäten von Home Assistant gewählt; Zeitstempel erscheinen als Uhrzeit, Wetterlagen auf Deutsch, und zu jeder Wetter-Entität gibt es Höchst- und Tiefstwert von heute und morgen. Das Vorschaubild zeigt das Live-Bild des Themas mit aktuellen Werten, ohne dass der Kanal laufen muss.

**Ablauf:** Ein Thema kann einen Ablauf haben, der in Schleife läuft, z. B. *Vollbild* 20 s → *Kamerabild* 60 s → *Videos* (Serie „Sonnenaufgang“, die 2 neuesten) → *Kamerabild* 60 s. *Vollbild* zeigt nur das Hintergrundbild, auch dort, wo sonst die Balken sind; *Videos* wählt aus liview-ha nach Serie und Auswahl (neueste, von heute, von gestern, Favoriten, ab n Sternen, zufällig). Videos erscheinen ganz, links und rechts mit dem Hintergrund; rechts unten stehen Serie und Aufnahmetag. Zwischen den Abschnitten wird überblendet. Ohne Ablauf zeigt Live dauerhaft das Kamerabild.

**Uhr und Werte, eigener Kanal:** Ohne „Uhr und Werte oben und unten“ zeigt das Thema dort nur seinen Hintergrund. Mit „als eigener Kanal“ läuft das Thema als zusätzlicher Kanal (Titel = Name des Themas, feste Nummer) unabhängig von Live, ebenfalls nur bei Abruf oder per Steuerung.

**Kalender und Fotos (z. B. Adventskalender):** Zwei Ablauf-Elemente zeigen Bilder aus einem Ordner unter `/media` (in Home Assistant unter *Medien → Lokale Medien* hochladen), jeweils über das ganze Bild:

```
/media/adventskalender/
  kalender/   Kalenderbilder, gleich groß und deckungsgleich (am besten 3840×2160):
              Zahl am Ende des Namens = Stufe, z. B. kalender-00.jpg (alle Türchen zu) … kalender-24.jpg (alle offen);
              ein Bild mit „start“ im Namen ist das Startbild (optional, z. B. ohne Türchen)
  01/ … 24/   Fotos (jpg, png, webp) und kurze Clips (mov, mp4) des Tages, nach Dateiname sortiert
```

- *Kalender* (Ordner, erster Tag, z. B. `12-01`): Startbild → Kalender vom Vortag → Kamerafahrt auf das Türchen des Tages → es öffnet sich (Übergang zum Kalender von heute). Wo das Türchen liegt, erkennt tvsender-ha selbst aus dem Unterschied der beiden Bilder. Vor dem ersten Tag bleibt der Kalender zu, nach dem letzten ist alles offen.
- *Fotos* (Ordner, „von heute“ oder „alle bis heute“, Sekunden je Foto, bei „alle bis heute“ eine Pause beim Tageswechsel): die Fotos und Clips des Tages bzw. aller Tage bis heute auf dem abgedunkelten Hintergrund des Themas; beim Wechsel zum nächsten Tag steht so lange der Hintergrund. Clips spielen ihren Ton, das Radio wird währenddessen auf ein Viertel abgesenkt. Direkt nach dem Kalender wächst das erste Foto aus dem Türchen.

Beispiel eines Themas (so steht es in `/data/themen.json`; eingestellt wird es in der Verwaltung):

```json
{"name": "Adventskalender", "eigener_kanal": true, "balken": false, "ueberblendung_s": 2,
 "radio": {"name": "Weihnachtsradio", "url": "https://…"}, "lautstaerke": 40,
 "ablauf": [{"typ": "kalender", "ordner": "adventskalender", "erster_tag": "12-01"},
            {"typ": "fotos", "ordner": "adventskalender", "tage": "heute", "dauer": 8},
            {"typ": "fotos", "ordner": "adventskalender", "tage": "bisher", "dauer": 6, "tageswechsel_s": 2}]}
```

- *Tagesvideo* (Ordner, Vollbild davor und danach in s): ein Video im Tagesordner, dessen Name mit `tagesvideo` beginnt (z. B. `06/tagesvideo-eislaeufer.mp4`), läuft nur an seinem Tag, ohne Ton (das Radio spielt weiter); es erscheint nicht unter den Fotos und nicht im Rückblick. Gibt es keins, entfällt das Element.

Ein Start über die Steuerung (`/steuerung/start`, z. B. ein Knopf im Dashboard) beginnt den Ablauf eines schon laufenden Kanals von vorn.

Als Hintergrund des Themas eignet sich das Startbild des Kalenders.

**Eigene Hintergrundmusik**
Im Themeneditor über „+ MP3 hochladen“ eine Datei bis 500 MiB auswählen. Die App prüft die Datei nach dem letzten Block und speichert sie unter `/data/musik`. Alle Themen können dieselbe Datei verwenden. Das App-Backup wächst entsprechend. „Probehören“ spielt den Anfang an. Die Auswahl im Thema speichern. Die Musik wiederholt sich unabhängig von den Bildschleifen. Mit „Musik ausschalten“ lässt sich die Auswahl aufheben.

**Weihnachtsmodus**
Bei einem Kalender mit Start `12-01` im ersten Kalender-Element „25.12. bis 30.11. des Folgejahres“ wählen und speichern. Vom 1. bis 24. Dezember bleibt der reguläre Ablauf erhalten. Ab dem 25. ersetzt eine Runde alle Kalender-, Foto- und Tagesvideo-Elemente desselben Ordners an ihrer ersten Position. Die Dauer und Pausen stammen aus dem jeweils ersten Foto- und Tagesvideo-Element. Nach Türchen 24 folgen 1 bis 23 zufällige frühere Tage (Vorgabe 4). Berücksichtigt werden Tage mit Medien und beiden Kalenderstufen für die Animation. Während der Wiedergabe wird jeder verfügbare Tag einmal gezogen, bevor neu gemischt wird. Jede Runde zeigt pro Tag die Türöffnung, Fotos und Clips nach Dateiname und das vorhandene Tagesvideo. Alle Videos im Rückblick sind stumm, die Musik läuft durch. Die Vorschau zeigt den Starttag. Ab 1. Dezember verwendet der reguläre Ablauf wieder den konfigurierten Medienordner. Die Bilder für das neue Jahr müssen dort bereitliegen.

**Radio:** Im Thema lässt sich ein Sender aus dem Senderverzeichnis [radio-browser.info](https://www.radio-browser.info) suchen, im Browser probehören und mit einer Lautstärke wählen. Ohne Sender hat Live eine stille Tonspur. Die Suche geht von der App aus an radio-browser.info; übertragen wird nur der Suchbegriff. Der Ton hat dieselbe Verzögerung wie das Bild. Beim ersten Start entsteht das Thema „Standard“ mit dem Hintergrundbild von liview-ha. Abgelegt wird alles unter `/data` der App und ist damit im HA-Backup.

## Leistungsdiagnose ab 0.11.0

Unter **TV-Sender → Leistungsdiagnose** steht die letzte Messung mit Zeitstempel. Während Live oder ein Themenkanal sendet, erfasst die App alle 10 Sekunden eine Stichprobe, auch bei geschlossener Verwaltung. Der JSON-Download enthält bis zu 8.640 Stichproben (24 Stunden Sendebetrieb) im Arbeitsspeicher. Vor einem Neustart herunterladen, danach ist der Verlauf leer.

Optional in der App-Konfiguration bei `leistung_sensor` die Entitäts-ID einer Steckdose mit Einheit W oder kW eintragen. Das ist die Leistung des gesamten angeschlossenen Geräts. Für Vergleiche die Grundlast abziehen und Zeiträume mit mehreren Kanälen gesondert betrachten. Der Inhalt ist eine Momentaufnahme, kurze Clips und Übergänge können zwischen zwei Messungen liegen.

- CPU der App aus cgroup v2 einschließlich FFmpeg, 100 % pro Kern. Der FFmpeg-Anteil erfasst Prozesse, die an beiden Messpunkten laufen. Kurzlebige Prozesse fehlen dabei. RAM umfasst auch den Cache der App.
- GPU ist der allgemeine Auslastungswert des Grafiktreibers, sofern im Container lesbar. Er zeigt nicht separat die Auslastung des Videoencoders.
- Pro Kanal stehen die an FFmpeg übergebenen Bilder/s, die auf eine Minute hochgerechneten Wiederholungen und die Zähler seit Sendestart. Überblendungen arbeiten teils mit halber Bildrate und erzeugen auch bei flüssiger Wiedergabe Wiederholungen. Die erste Messung liefert noch keine Raten. Fehlende Werte erscheinen als Strich bzw. `null`.

## Adventskalender und Clip-Ton

Im Themeneditor beim Ablauf-Element **Fotos** den **Clip-Ton** wählen und speichern. **Nur am aktuellen Tag** (Standard) richtet sich nach dem Tagesordner relativ zum ersten Kalendertag, unabhängig vom Aufnahmedatum. Nach dem letzten Türchen bleiben Wiederholungen stumm. **Immer** spielt auch ältere Clips mit Ton, **aus** keinen. Bei stummen Clips spielt das Radio ohne Absenkung weiter. Das separate Element **Tagesvideo** bleibt unverändert ohne Ton.

## Kamera und Zeitraffer im Themeneditor ab 0.13.0

Unter **Themen → Bearbeiten → Ablauf** ein **Kamerabild** wählen oder über **+ Element** hinzufügen. Ohne Ablauf läuft die native Kamera automatisch. In der nativen Ansicht zeigt der weiße Rahmen die Mitte des Schwenks, die gestrichelte Umrandung den gesamten Weg. Den Rahmen mit Maus oder Finger ziehen oder die Position an den Reglern einstellen. **Foto aktualisieren** holt das aktuelle Panorama. **Schwenk testen** bewegt den Rahmen über dem Foto. Erst **Speichern** übernimmt die Auswahl.

- **Nativ** zeigt zwischen den Balken 3840 × 1560 Originalpixel. Pro neuem JPEG wird der benötigte Streifen im Hintergrund vorbereitet. Bei zu kleinen Bildern wechselt die Anzeige zum Gesamtpanorama.
- **Schwenk** erlaubt aus, links, rechts oder wechselnde Richtung. Die Strecke reicht von 100 bis 3840 Pixeln, begrenzt durch die Bildbreite. Die Position verschiebt den gesamten Weg. Bei 3840 Pixeln Weg auf einem 7680 Pixel breiten Bild ist der horizontale Spielraum ausgeschöpft. Die Bewegung kann sanft oder gleichmäßig verlaufen. Bei Dauer 0 pendelt der Ausschnitt alle 30 Sekunden zurück. Der Standard für bisherige Kameraelemente ist nativ, mittig, 400 Pixel, sanft und wechselnd.
- **Videos** haben eigene Regler für den vertikalen Beschnitt der 4K-Quelle und das Tempo. In 0.13.0 waren 300 Pixel Beschnitt oben und unten sowie 75 % Geschwindigkeit voreingestellt. Für die frühere Darstellung **Ganzes Bild mit Rand** und **100 %** wählen.

## Bildaufteilung und Wiedergabe ab 0.14.0

Im Themeneditor unter **Bildaufteilung** den oberen und unteren Rand getrennt in geraden Pixeln einstellen. Die Ausgabe bleibt 3840 × 2160. Bei 200 px oben und 160 px unten bleiben 3840 × 1800 für Kamera und Video. Der Kamerarahmen passt sich direkt an. Der Regler beim Video verteilt die 360 abgeschnittenen Zeilen auf Ober- und Unterkante. Die gesamte Aufteilung gilt je Thema für die normale Ansicht. Vollbild-Elemente belegen weiterhin den ganzen Bildschirm.

Im oberen Rand steht mittig die Zeit der Kamerabilddatei (lokale Änderungszeit) oder die Serie mit Datum aus dem Videonamen. Bei 0 px oben oder deaktivierter Anzeige von Uhr und Werten ist auch die Aufnahmeinfo ausgeblendet.

Bei 30-fps-Quellen ergibt **83⅓ %** ein Quellbild je Ausgabebild bei 25 fps. Diese Vorgabe greift auch bei alten Videoelementen ohne gespeichertes Tempo. Bereits gewählte Tempostufen bleiben erhalten. Die Zielbitrate beträgt 22 Mbit/s, die Spitze 25 Mbit/s. Die Quellauflösung begrenzt die erreichbare Detailzeichnung.

## Kamerazoom und Wolkenstreifen ab 0.15.0

Im Themeneditor das Element **Kamerabild → Ausschnitt** öffnen. Den Rahmen in der Mitte verschieben und an einer der vier Ecken vergrößern oder verkleinern. **Proportional** folgt dem Seitenverhältnis der Bildmitte. Der Zoomregler verändert die Breite in Schritten von einem Quellpixel, bis maximal 4× Vergrößerung. **Nativ** setzt das Format auf proportional und die Breite auf 3840 Quellpixel zurück. Die Randhöhen des Themas ändern sich dabei nicht.

Mit **Frei** lassen sich Breite und Höhe unabhängig ändern. **Wolkenstreifen** setzt den Ausschnitt auf das obere Drittel der gesamten Quelle. Bei 7680 × 2160 sind das 7680 × 720 Pixel. Die Darstellung lässt sich in **Vorschau der Bildmitte** prüfen.

- **Nach unten ausblenden** blendet das untere Stück des Bildes weich ins Schwarz aus.
- **Spiegelung mit Verlauf** ergänzt den Platz unter dem Bild durch eine nach unten dunkler werdende Spiegelung.
- **Schwarzer Rand** lässt den übrigen Bereich schwarz. Zu schmale Ausschnitte werden seitlich zentriert.
- **Auf Bildmitte dehnen** füllt die Fläche unabhängig vom Seitenverhältnis und kann das Motiv verzerren.

Die ersten drei Varianten erhalten die Proportionen des Motivs. Der Schwenkweg wird in Quellpixeln angegeben. Bei voller Breite bleibt kein seitlicher Spielraum. Wird der Rahmen schmaler, ist der gespeicherte Schwenk wieder möglich. **Schwenk testen** bewegt die Vorschau. **Speichern** übernimmt die Einstellungen pro Kameraelement.

## Live-Dashboards ab 0.18.0

Unter **Meine Dashboards → Aus Vorlage** eine Ansicht wählen, benennen und die passenden Home-Assistant-Entitäten zuordnen. Die Suche startet leer und findet Name, ID und Einheit. Auch in Kopf- und Fußzeile öffnet ein Klick auf die Entität die Suche. TV-Bezeichnungen gelten nur im Sender.

- **Temperaturen rund ums Haus** zeigt bis zu acht Messstellen mit optionaler Feuchte und 6 oder 24 Stunden Verlauf. **Als Verlauf** übernimmt die Zuordnungen in ein separates Liniendiagramm. Es zeigt abgeschlossene Stundenmittel, rechts die aktuellen Temperaturen. Für einen Direktvergleich nur die gewünschten Linien aktivieren.
- **Wetter am Haus** kombiniert einen Temperatursensor mit einer Wetter-Entität und bis zu sechs Stationswerten. **Vorhersage** zeigt Tageswerte oder sechs Stundenwerte in Abständen von 1, 2 oder 4 Stunden. Niederschlag bezieht sich auf den jeweiligen Vorhersagewert.
- **Energiefluss jetzt** nutzt positive Leistungen in W oder kW. **Energiefluss heute** verwendet die in Home Assistant erfassten Zähleränderungen seit lokalem Tagesbeginn in Wh oder kWh. Getrennte Richtungen wählen und Summen nicht mit ihren Teilzählern kombinieren. Die App erkennt doppelte IDs, die Messgrenzen müssen zur Anlage passen. Der Rest enthält ungemessene Verbraucher, Verluste und Messabweichungen. Bei fehlenden Werten oder negativer Bilanz entfallen die Flussbänder.

**Dashboard speichern** aktualisiert alle Verwendungen. **Kopie anlegen** erzeugt ein unabhängiges Dashboard. Die Bibliothek nennt die verwendenden Themen und schützt verknüpfte Dashboards vor dem Löschen. Bestehende Themen bleiben beim Update unverändert.

Unter **Themen → Bearbeiten → + Element → Live-Dashboard** das gespeicherte Dashboard wählen und die Dauer einstellen. 0 Sekunden zeigt es dauerhaft. Für die Temperaturfolge zuerst die Karten und danach den Verlauf einsetzen. **Themenkonfiguration → Dashboard-Design** steuert die Darstellung. Einstellungen im einzelnen Element haben Vorrang. Ohne Kopfzeile steht der Titel in der Fläche. Die TV-Vorschau zeigt ungespeicherte Einstellungen. Rückgängig und Wiederholen gelten für das Thema einschließlich der Verknüpfungen. Separat gespeicherte Änderungen der Bibliothek bleiben bestehen.

Statistikansichten benötigen passende Recorder-Statistiken. Bei fehlenden Messwerten erscheinen Striche oder Lücken. Bei einem Abruffehler wird ein noch verfügbarer letzter Stand mit Zeitangabe gekennzeichnet.
