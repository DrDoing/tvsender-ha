"""HTTP-Server: Abspielseite fuer den TV-Browser, Playlist fuer IPTV-Apps,
die HLS-Dateien der Kanaele und die Verwaltungsseite (nur ueber HA-Ingress).

Die Adressen in der Playlist kommen aus dem Host-Kopf der Anfrage. Wer die
Playlist unter http://192.168.x.y:8080/playlist.m3u abruft, bekommt also
Kanal-Adressen mit genau dieser IP, ohne dass sie irgendwo eingestellt ist.
"""

import ipaddress
import json
import logging
import re
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

from . import direkt, fullhd, xtream
from .themen import ThemenFehler

log = logging.getLogger("tv_sender.web")

WEB_DIR = Path(__file__).parent / "web"
# hls.js bringt HLS in Browser ohne eigene Unterstuetzung (PC); der VIDAA-Browser kann es selbst.
# Das Image laedt die Datei beim Bauen; lokal geht die Anfrage ans CDN.
HLS_JS = "hls.light.min.js"
HLS_JS_CDN = "https://cdn.jsdelivr.net/npm/hls.js@1.5.20/dist/hls.light.min.js"
DATEI = re.compile(r"^/([a-z0-9_-]+)/([A-Za-z0-9_]+\.(m3u8|ts))$")
# Ein Serienkanal startet erst beim Abruf; so lange wartet die erste Playlist-Anfrage.
START_WARTEN_S = 15
TYPEN = {"m3u8": "application/vnd.apple.mpegurl", "ts": "video/mp2t"}
# Die Verwaltung ist nur ueber HA-Ingress erreichbar: Der Supervisor ruft aus dem
# Docker-Netz der Add-ons ("hassio") an und setzt X-Ingress-Path; aus dem Heimnetz nicht.
HASSIO_NETZ = ipaddress.ip_network("172.30.32.0/23")
VERWALTUNG = "/verwaltung/"
# Steuerung fuer Automationen (rest_command aus HA); wie die Verwaltung nur aus dem HA-Netz
STEUERUNG = "/steuerung/"
THEMA = re.compile(r"^/verwaltung/themen/([a-z0-9_-]{1,40})(?:/(hintergrund|aktiv|loeschen|vorschau\.jpg|mini\.jpg))?$")
# HA-Ingress nimmt ohnehin nicht mehr an; die Seite verkleinert grosse Bilder vor dem Hochladen.
KOERPER_MAX = 16 * 1024 * 1024


FULLHD = re.compile(r"^/1080p/([0-9]{1,6})/(live\.m3u8|live\.ts|seg_[0-9]+\.ts)$")


def server(port: int, hls_root: Path, sender, verwaltung, *, host='') -> ThreadingHTTPServer:
    hd = fullhd.FullHD(hls_root, sender, threading.Event())

    class TVServer(ThreadingHTTPServer):
        def server_close(self):
            hd.schliessen()
            super().server_close()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - Name aus http.server
            laenge = int(self.headers.get("Content-Length") or 0)
            if laenge > KOERPER_MAX:
                return self.send_error(413, "Zu gross")
            koerper = self.rfile.read(laenge) if laenge else b""
            pfad = self.path.partition("?")[0]
            if pfad.startswith(VERWALTUNG):
                return self._verwaltung(pfad, koerper)
            if pfad.startswith(STEUERUNG):
                return self._steuerung(pfad, koerper)
            self.do_GET(dict(parse_qsl(koerper.decode("utf-8", "replace"))))

        def do_HEAD(self):
            treffer = FULLHD.fullmatch(self.path.partition("?")[0])
            if not treffer or treffer[2] != "live.ts" or not sender.nummer(int(treffer[1])):
                return self.send_error(404)
            self._ts_kopf(True)

        def do_GET(self, formular: dict | None = None):  # noqa: N802 - Name aus http.server
            pfad, _, abfrage = self.path.partition("?")
            if pfad.startswith(VERWALTUNG) or (pfad == "/" and self.headers.get("X-Ingress-Path")):
                self._abfrage = dict(parse_qsl(abfrage))
                return self._verwaltung(pfad)
            if pfad.startswith(STEUERUNG):
                return self._steuerung(pfad, None)
            if pfad == "/zeit.json":
                return self._json({"unix_ms": time.time_ns() // 1_000_000})
            if pfad in xtream.API:
                parameter = {**dict(parse_qsl(abfrage)), **(formular or {})}
                antwort = xtream.api(parameter, self._host(), sender.kanaele())
                return self._antwort(json.dumps(antwort).encode("utf-8"), "application/json")
            if pfad == "/1080p/playlist.m3u":
                liste = _playlist(self._host(), sender.kanaele(), full_hd=True)
                return self._antwort(liste.encode("utf-8"), "audio/x-mpegurl")
            if pfad.startswith("/1080p/"):
                treffer = FULLHD.fullmatch(pfad)
                kanal = sender.nummer(int(treffer[1])) if treffer else None
                if not kanal:
                    return self.send_error(404)
                lauf = hd.abruf(kanal)
                if treffer[2] == "live.ts":
                    return self._ts_strom(lauf, full_hd=True)
                datei = lauf.ordner / treffer[2]
                if treffer[2] == "live.m3u8":
                    _warten(datei, 25)
                    if not datei.is_file():
                        return self.send_error(503, "Full HD wird vorbereitet")
                return self._datei(datei, TYPEN[datei.suffix[1:]])
            strom = xtream.kanal_zu(pfad, sender)
            if strom:
                kanal, endung = strom
                if endung == "m3u8":
                    self.send_response(302)
                    self.send_header("Location", f"/{kanal.name}/live.m3u8")
                    return self.end_headers()
                return self._ts_strom(kanal)
            if pfad == "/playlist.m3u":
                return self._antwort(_playlist(self._host(), sender.kanaele()).encode("utf-8"), "audio/x-mpegurl")
            if pfad == "/":
                return self._datei(WEB_DIR / "index.html", "text/html; charset=utf-8")
            if pfad == "/kanaele.json":
                liste = [{"nr": k.nr, "name": k.name, "titel": k.titel, "url": f"{k.name}/live.m3u8"}
                         for k in sender.kanaele()]
                return self._antwort(json.dumps(liste).encode("utf-8"), "application/json")
            if pfad == "/" + HLS_JS:
                if (WEB_DIR / HLS_JS).is_file():
                    return self._datei(WEB_DIR / HLS_JS, "text/javascript")
                self.send_response(302)
                self.send_header("Location", HLS_JS_CDN)
                return self.end_headers()
            treffer = DATEI.match(pfad)
            kanal = sender.finden(treffer.group(1)) if treffer else None
            if not kanal:
                return self.send_error(404)
            kanal.benutzt()
            datei = hls_root / kanal.name / treffer.group(2)
            if treffer.group(3) == "m3u8":
                _warten(datei)
            self._datei(datei, TYPEN[treffer.group(3)])

        def _datei(self, datei: Path, typ: str) -> None:
            try:
                inhalt = datei.read_bytes()
            except OSError:
                return self.send_error(404)
            self._antwort(inhalt, typ)

        def _ts_kopf(self, full_hd):
            self.send_response(200)
            self.send_header("Content-Type", "video/mpeg" if full_hd else "video/mp2t")
            if full_hd:
                self.send_header("transferMode.dlna.org", "Streaming")
                self.send_header("contentFeatures.dlna.org", "DLNA.ORG_OP=00;DLNA.ORG_CI=1;DLNA.ORG_FLAGS=01700000000000000000000000000000")
                self.send_header("Accept-Ranges", "none")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

        def _ts_strom(self, kanal, full_hd=False) -> None:
            if getattr(kanal, "latenztest", False):
                return direkt.senden(self, kanal)
            kanal.benutzt()
            self._ts_kopf(full_hd)

            def schreiben(daten: bytes) -> None:
                self.wfile.write(daten)
                self.wfile.flush()

            try:
                if full_hd:
                    xtream.ts_strom(schreiben, kanal.ordner, kanal.benutzt, beendet=lambda: not kanal.is_alive())
                else:
                    xtream.ts_strom(schreiben, hls_root / kanal.name, kanal.benutzt)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log.debug("%s: TS-Strom beendet", self.address_string())

        def _verwaltung(self, pfad: str, koerper: bytes | None = None) -> None:
            if not self._aus_ha_netz("Verwaltung"):
                return self.send_error(403, "Nur ueber Home Assistant (Ingress)")
            if pfad == VERWALTUNG + "probe" and koerper is not None:
                try:
                    return self._json(verwaltung.probe(_json_lesen(koerper)))
                except ThemenFehler as fehler:
                    return self._json({"fehler": str(fehler)}, 400)
            if pfad.startswith(VERWALTUNG + "musik"):
                from . import musik
                import subprocess
                route = pfad[len(VERWALTUNG + "musik"):]
                try:
                    if not route and koerper is None:
                        return self._json({"titel": musik.liste()})
                    if not route:
                        daten = _json_lesen(koerper)
                        return self._json(musik.beginn(daten.get("name"), daten.get("groesse")))
                    if route == "/probe" and koerper is None:
                        with musik.datei(self._abfrage.get("id")).open("rb") as f:
                            return self._antwort(f.read(4 * 1024**2), "audio/mpeg")
                    teil = re.fullmatch(r"/([a-f0-9]{16})/([0-9]{1,9})", route)
                    if teil and koerper is not None:
                        return self._json(musik.block(teil[1], int(teil[2]), koerper))
                    return self.send_error(404)
                except (ValueError, ThemenFehler) as fehler:
                    return self._json({"fehler": str(fehler)}, 400)
                except (OSError, subprocess.TimeoutExpired):
                    log.exception("Musikbibliothek")
                    return self._json({"fehler": "Musikdatei konnte nicht verarbeitet werden"}, 500)
            if pfad == VERWALTUNG + "radio":
                return self._json(verwaltung.radio_suche(getattr(self, "_abfrage", {}).get("suche", "")))
            if pfad.startswith(VERWALTUNG + "themen") or pfad == VERWALTUNG + "entitaeten":
                try:
                    return self._themen(pfad, koerper)
                except ThemenFehler as fehler:
                    return self._json({"fehler": str(fehler)}, 400)
            if pfad == "/":
                return self._datei(WEB_DIR / "verwaltung.html", "text/html; charset=utf-8")
            if pfad == VERWALTUNG + "dashboard.js":
                return self._datei(WEB_DIR / "dashboard.js", "text/javascript; charset=utf-8")
            if pfad == VERWALTUNG + "kamera.js":
                return self._datei(WEB_DIR / "kamera.js", "text/javascript; charset=utf-8")
            if pfad == VERWALTUNG + "panorama":
                return self._json(verwaltung.panorama())
            if pfad == VERWALTUNG + "status":
                return self._json({**verwaltung.status(), "fullhd": hd.status()})
            if pfad == VERWALTUNG + "leistung":
                return self._json(verwaltung.leistung.verlauf(alle=True) if verwaltung.leistung else [])
            if pfad == VERWALTUNG + "diagnose":
                return self._json(verwaltung.diagnose())
            if pfad == VERWALTUNG + "protokoll":
                return self._antwort(verwaltung.protokoll().encode("utf-8"), "text/plain; charset=utf-8")
            self.send_error(404)

        def _steuerung(self, pfad: str, koerper: bytes | None) -> None:
            """POST start {"thema", "dauer"} / POST stop {"thema"?} / GET status.

            Ein Thema mit eigenem Kanal startet und stoppt seinen Kanal, sonst gilt es fuer Live.
            """
            if not self._aus_ha_netz("Steuerung"):
                return self.send_error(403, "Nur aus dem Netz von Home Assistant")
            try:
                if pfad == STEUERUNG + "status":
                    return self._json({**verwaltung.live.steuerung(),
                                       "themenkanaele": [k.steuerung() for k in sender.themenkanaele()]})
                if koerper is None:
                    return self.send_error(405, "POST erwartet")
                daten = _json_lesen(koerper)
                kanal = verwaltung.kanal_fuer(daten.get("thema"))
                if pfad == STEUERUNG + "start":
                    return self._json(kanal.starten(daten.get("thema"), daten.get("dauer")))
                if pfad == STEUERUNG + "stop":
                    return self._json(kanal.stoppen())
            except ThemenFehler as fehler:
                return self._json({"fehler": str(fehler)}, 400)
            self.send_error(404)

        def _themen(self, pfad: str, koerper: bytes | None) -> None:
            """GET liest, POST aendert; koerper ist None bei GET."""
            themen = verwaltung.themen
            if koerper is None:
                if pfad == VERWALTUNG + "themen":
                    daten = themen.liste()
                    nummern = sender.themen_nummern()
                    for thema in daten["themen"]:
                        thema["kanalnummer"] = nummern.get(thema["id"])
                        thema["kanalkennung"] = f"thema-{thema['id']}"
                    return self._json(daten)
                if pfad == VERWALTUNG + "entitaeten":
                    return self._json(verwaltung.entitaeten())
                if pfad == VERWALTUNG + "themen/serien":
                    return self._json(verwaltung.serien())
                treffer = THEMA.match(pfad)
                if treffer and treffer.group(2) == "mini.jpg":
                    mini = verwaltung.ablauf_mini(treffer.group(1), getattr(self, "_abfrage", {}))
                    try:
                        return self._antwort(mini or b"", "image/jpeg", 200 if mini else 404)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        return
                if treffer and treffer.group(2) == "vorschau.jpg":
                    vorschau = verwaltung.vorschau(treffer.group(1))
                    try:
                        return self._antwort(vorschau, "image/jpeg")
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        return  # Editor während der Vorschau neu geladen oder geschlossen
                return self.send_error(405 if treffer else 404)
            if pfad == VERWALTUNG + "themen/dashboard":
                return self._json({"id": themen.dashboard(_json_lesen(koerper))})
            if pfad == VERWALTUNG + "themen/neu":
                daten = _json_lesen(koerper)
                tid = themen.anlegen(daten.get("name"), daten.get("von"))
                sender.themen_aktualisieren()
                return self._json({"id": tid})
            treffer = THEMA.match(pfad)
            if treffer and treffer.group(2) == "vorschau.jpg":
                bild = verwaltung.vorschau(treffer.group(1), _json_lesen(koerper))
                try:
                    return self._antwort(bild, "image/jpeg")
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
            if not treffer or treffer.group(2) in ("vorschau.jpg", "mini.jpg"):
                return self.send_error(404)
            tid, aktion = treffer.groups()
            if aktion == "hintergrund":
                themen.hintergrund_setzen(tid, koerper)
            elif aktion == "aktiv":
                themen.aktivieren(tid)
            elif aktion == "loeschen":
                themen.loeschen(tid)
            else:
                sender.thema_aendern(tid, _json_lesen(koerper))
            sender.themen_aktualisieren()  # "eigener_kanal" an oder aus, Thema geloescht
            self._json({"ok": True})

        def _json(self, daten, code: int = 200) -> None:
            self._antwort(json.dumps(daten, ensure_ascii=False, indent=1).encode("utf-8"), "application/json", code)

        def _aus_ha_netz(self, was: str) -> bool:
            absender = ipaddress.ip_address(self.client_address[0])
            if absender.is_loopback or absender in HASSIO_NETZ:
                return True
            log.warning("%s von %s abgelehnt: nur Add-ons im HA-Netz", was, absender)
            return False

        def _host(self) -> str:
            return self.headers.get("Host") or f"{self.server.server_address[0]}:{port}"

        def _antwort(self, inhalt: bytes, typ: str, code: int = 200) -> None:
            self.send_response(code)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(inhalt)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(inhalt)

        def log_message(self, format, *args):  # noqa: A002 - Signatur aus http.server
            log.debug("%s %s", self.address_string(), format % args)

    httpd = TVServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def _json_lesen(koerper: bytes) -> dict:
    try:
        daten = json.loads(koerper.decode("utf-8")) if koerper else {}
    except ValueError:
        raise ThemenFehler("JSON erwartet") from None
    if not isinstance(daten, dict):
        raise ThemenFehler("JSON-Objekt erwartet")
    return daten


def _warten(datei: Path, timeout=START_WARTEN_S) -> None:
    ende = time.monotonic() + timeout
    while not datei.is_file() and time.monotonic() < ende:
        time.sleep(0.5)


def _playlist(host: str, kanaele: list, full_hd=False) -> str:
    zeilen = ["#EXTM3U"]
    for kanal in kanaele:
        zeilen.append(f'#EXTINF:-1 tvg-id="tv_sender.{kanal.name}" tvg-name="{kanal.titel}" tvg-chno="{kanal.nr}" '
                      f'group-title="liview",{kanal.titel}')
        pfad = f"1080p/{kanal.nr}" if full_hd else kanal.name
        zeilen.append(f"http://{host}/{pfad}/live.m3u8")
    return "\n".join(zeilen) + "\n"

