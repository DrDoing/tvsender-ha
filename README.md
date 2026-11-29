# tvsender-ha

Home-Assistant-App: macht aus den Bildern und Videos von [liview-ha](https://github.com/DrDoing/liview-ha) Fernsehkanäle für eine IPTV-App, gedacht für einen Hisense Canvas (VIDAA). Sie liest nur aus `/media/liview` über die Datei-Schnittstelle von liview-ha (`index.json`, `latest.jpg`, `hintergrund.jpg`). Änderungen stehen in [tvsender-ha/CHANGELOG.md](tvsender-ha/CHANGELOG.md).

Stand **0.8.2**: Kanal „Zeitraffer“ mit den neuesten Videos als Endlosschleife, je Serie ein eigener Kanal, Kanal „Live“ mit Kamerabild, Uhr, Werten aus HA und Radio, auf der Grafikeinheit kodiert, Verwaltungsseite in HA mit Themen für den Live-Kanal, Abspielseite für den TV-Browser, Anmeldung für IPTV Smarters.

Neuere HA-Versionen nennen Add-ons „Apps“. Die Wege unten verwenden diese Bezeichnungen.

## Installation

1. liview-ha muss installiert sein und laufen.
2. In HA: Einstellungen → Apps → „App installieren“ (unten rechts) → ⋮ → Repositories → `https://github.com/DrDoing/tvsender-ha` hinzufügen.
3. „tvsender-ha“ installieren. Das Image wird auf dem HAOS-Rechner gebaut, das dauert einige Minuten.
4. Starten, „In Seitenleiste anzeigen“ und „Watchdog“ einschalten.
5. In der Seitenleiste „TV-Sender“ öffnen: unter „Themen“ beim Thema „Standard“ die Werte für die Balken des Live-Kanals wählen.

**Update:** Im Store ⋮ → „Nach Updates suchen“, dann bei tvsender-ha „Aktualisieren“. Das Image wird neu gebaut.

## Am Fernseher

1. Im Browser des Fernsehers `http://<HA-IP>:8080/` öffnen und als Favorit ablegen. Die IP-Adresse verwenden, nicht `homeassistant.local`: über IPv6 antwortet der Port nicht. Bedienung: ◀ ▶ Kanal wählen, OK umschalten, ▲ ▼ direkt umschalten.
2. Aus Home Assistant per DLNA (am Canvas erprobt, weckt den Fernseher auch aus dem Kunst-Modus): Aktion `media_player.play_media` auf den Fernseher mit `media_content_id: http://<HA-IP>:8080/live/tv/tv/<nr>.ts` und `media_content_type: video/mp2t`. `<nr>` ist 1 für „Zeitraffer“, 2 für „Live“ und ab 3 je ein Kanal pro liview-Serie. Die Nummern stehen in der Playlist (`tvg-chno`) und unter `http://<HA-IP>:8080/kanaele.json`.
3. Alternativ eine IPTV-App:
   - **IPTV Smarters Pro** (Anmeldung mit Xtream Codes): Server `http://<HA-IP>:8080`, Benutzer und Passwort beliebig, z. B. `tv` / `tv`.
   - Apps mit M3U-Adresse: `http://<HA-IP>:8080/playlist.m3u`; am Canvas erprobt mit **SS IPTV** (Kanäle als Kacheln, Bedienung mit der Fernbedienung), am PC geht dieselbe Adresse in VLC.

## Optionen

| Option | Bedeutung |
|---|---|
| `liview_path` | Ablage von liview-ha, wie dort `storage_path` |
| `zeitraffer_anzahl` | so viele der neuesten Videos laufen im Kanal „Zeitraffer“ |
| `serien_anzahl` | so viele der neuesten Videos laufen in jedem Serienkanal |
| `log_level` | Ausführlichkeit des Protokolls |

**Von unterwegs:** Port 8080 ist nur im Heimnetz erreichbar, der Fernzugriff von Home Assistant reicht ihn nicht durch. Über ein VPN nach Hause (Tailscale-App, WireGuard des Routers o. ä.) gilt dieselbe Adresse. Eine Portfreigabe im Router ist nicht vorgesehen: Der Sender hat keine Anmeldung.

## Kanal „Live“

tvsender-ha zeichnet das Bild selbst: Hintergrund des Themas, in der Mitte das neueste Kamerabild von liview-ha (`latest.jpg`), oben und unten Balken mit Uhr (Stunden und Minuten), Datum und Werten aus Home Assistant, dazu auf Wunsch ein Radiosender als Ton. Gezeichnet wird einmal pro Sekunde, kodiert auf der Grafikeinheit (VAAPI, `h264_vaapi`); ohne Grafikeinheit mit libx264. Der Kanal rechnet nur, solange jemand zuschaut, und endet 2 min nach dem letzten Abruf. Wie jeder HLS-Strom läuft er am Fernseher etwa 14 s hinter der Wirklichkeit, deshalb zeigt die Uhr keine Sekunden.

## Verwaltung

In der Seitenleiste von Home Assistant unter „TV-Sender“ (Ingress): Stand mit Speicher je Prozess, Themen, Diagnose der Grafikeinheit, Protokoll.

**Themen:** Ein Thema legt fest, wie „Live“ aussieht: Hintergrundbild und bis zu 2 Werte im Balken oben und 6 unten. Themen lassen sich anlegen, kopieren, löschen und aktivieren; das aktive Thema gilt ab der nächsten Sekunde, auch wenn gerade jemand zuschaut. Ein hochgeladenes Bild wird auf 3840×2160 zugeschnitten, ein Regler verschiebt den Ausschnitt; das Original bleibt erhalten. Die Werte werden aus der Liste der Entitäten von Home Assistant gewählt; Zeitstempel erscheinen als Uhrzeit, Wetterlagen auf Deutsch, und zu jeder Wetter-Entität gibt es Höchst- und Tiefstwert von heute und morgen. Das Vorschaubild zeigt das Live-Bild des Themas mit aktuellen Werten, ohne dass der Kanal laufen muss.

**Radio:** Im Thema lässt sich ein Sender aus dem Senderverzeichnis [radio-browser.info](https://www.radio-browser.info) suchen, im Browser probehören und mit einer Lautstärke wählen. Ohne Sender hat Live eine stille Tonspur. Die Suche geht von der App aus an radio-browser.info; übertragen wird nur der Suchbegriff. Der Ton hat dieselbe Verzögerung wie das Bild. Beim ersten Start entsteht das Thema „Standard“ mit dem Hintergrundbild von liview-ha. Abgelegt wird alles unter `/data` der App und ist damit im HA-Backup.
