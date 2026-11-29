"""Kanal "Live": tvsender-ha erzeugt das Bild selbst.

mischer.Programm setzt das ganze Bild (nv12) aus Balken (szene.py) und Mittelfeld
(Kamerabild, Hintergrund, Videos, Ueberblendungen) nach dem Ablauf des Themas zusammen;
ffmpeg stempelt die Bilder nach Uhr, fuellt auf 25 fps auf, laedt sie auf die Grafikeinheit
und kodiert mit h264_vaapi (gpu.py), ohne Grafikeinheit mit libx264. Der Kanal rechnet nur,
solange jemand zuschaut oder eine Automation ihn gestartet hat: der erste Abruf startet ihn,
LEERLAUF_S nach dem letzten endet ffmpeg und der Ordner wird geleert.
"""

import logging
import shutil
import socket
import threading as _threading
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import gpu, ha, mischer, radio
from .ha import Werte
from .kanal import MIN_LAUF_S, PAUSE_NACH_FEHLER_S, Kanal
from .szene import Szene, speicher_freigeben
from .themen import Themen

log = logging.getLogger("tv_sender.live")

LEERLAUF_S = 120
FPS = 25
PUFFER = 32 * 2**20   # Socket-Puffer fuer die Bilder (je 12 MB)
# Endet ffmpeg so frueh mit Fehler, war es ein Startfehler: vor dem naechsten Versuch warten
STARTFEHLER_S = 15
# Nach einem Start per Automation so lange laufen, auch wenn der Fernseher noch nicht abruft
SCHONFRIST_S = 180
ENDE_EREIGNIS = "tvsender_ha_live_ende"


class Live(Kanal):
    titel = "Live"

    def __init__(self, hls_root: Path, stop: threading.Event, liview: Path, themen: Themen):
        super().__init__("live", hls_root, stop)
        self.themen = themen
        self._liview = liview
        self.szene = Szene(liview)
        self.werte = Werte(stop)
        self._zuletzt = float("-inf")
        self.zustand: dict = {"laeuft_seit": None, "kodierung": None, "verspaetet": 0, "radio": None,
                              "programm": None}
        self._radio: radio.Radio | None = None
        # Lauf per Automation: {"thema": id, "name": str, "seit": iso, "bis": monotonic|None,
        # "bis_text": iso|None, "schonfrist": monotonic}
        self._steuerung: dict | None = None
        self._steuer_sperre = _threading.Lock()

    def benutzt(self) -> None:
        self._zuletzt = time.monotonic()

    def aktiv(self) -> bool:
        self._steuerung_pruefen()
        with self._steuer_sperre:
            if self._steuerung and time.monotonic() < self._steuerung["schonfrist"]:
                return True
        return time.monotonic() - self._zuletzt < LEERLAUF_S

    # --- Steuerung aus Home Assistant ---------------------------------------

    def starten(self, thema: str, dauer_min) -> dict:
        """Live sofort rechnen, mit diesem Thema (nur fuer diesen Lauf), hoechstens dauer_min Minuten."""
        tid = self.themen.finden(thema)
        try:
            dauer_min = float(dauer_min or 0)
        except (TypeError, ValueError):
            dauer_min = 0
        jetzt = time.monotonic()
        bis = jetzt + dauer_min * 60 if dauer_min > 0 else None
        stand = datetime.now().astimezone()
        with self._steuer_sperre:
            self._steuerung = {
                "thema": tid, "name": self.themen.holen(tid).get("name"),
                "seit": stand.isoformat(timespec="seconds"),
                "bis": bis, "bis_text": (stand + timedelta(minutes=dauer_min)).isoformat(timespec="seconds")
                if bis else None, "schonfrist": jetzt + SCHONFRIST_S}
        log.info("Live per Automation gestartet: Thema %s%s", self._steuerung["name"],
                 f", {dauer_min:g} min" if bis else "")
        return self.steuerung()

    def stoppen(self) -> dict:
        self._beenden("stop")
        return self.steuerung()

    def steuerung(self) -> dict:
        with self._steuer_sperre:
            s = self._steuerung
            return {"aktiv": bool(s), "kanal": self.nr, "pfad": f"/live/tv/tv/{self.nr}.ts",
                    "thema": s["name"] if s else None, "seit": s["seit"] if s else None,
                    "bis": s["bis_text"] if s else None, "laeuft": self.zustand.get("laeuft_seit") is not None}

    def _thema(self) -> dict:
        with self._steuer_sperre:
            tid = self._steuerung["thema"] if self._steuerung else None
        if tid:
            try:
                return self.themen.holen(tid)
            except ValueError:  # inzwischen geloescht
                pass
        return self.themen.aktiv()

    def _steuerung_pruefen(self) -> None:
        with self._steuer_sperre:
            s = self._steuerung
            if not s:
                return
            jetzt = time.monotonic()
            if s["bis"] is not None and jetzt >= s["bis"]:
                grund = "dauer"
            elif jetzt >= s["schonfrist"] and jetzt - self._zuletzt >= LEERLAUF_S:
                grund = "niemand"
            else:
                return
        self._beenden(grund)

    def _beenden(self, grund: str) -> None:
        with self._steuer_sperre:
            s, self._steuerung = self._steuerung, None
        if not s:
            return
        log.info("Live per Automation beendet (%s), Thema %s", grund, s["name"])
        daten = {"grund": grund, "thema": s["name"], "kanal": self.nr}
        _threading.Thread(target=ha.ereignis, args=(ENDE_EREIGNIS, daten), daemon=True).start()

    def runde(self) -> None:
        if self.werte.ident is None:  # einmal starten; ohne HA-Zugang endet der Faden gleich wieder
            self.werte.start()
        if not self.aktiv():
            if any(self.ordner.iterdir()):
                # niemand schaut zu: alte Stuecke nicht mehr ausliefern, sie liegen im Arbeitsspeicher
                shutil.rmtree(self.ordner, ignore_errors=True)
                self.ordner.mkdir(parents=True, exist_ok=True)
            self.stop.wait(1)
            return
        self._senden()

    def _senden(self) -> None:
        thema = self._thema()
        self._radio = ton = radio.Radio(self.stop)
        ton.einstellen(thema.get("radio"), thema.get("lautstaerke", radio.STANDARD_LAUTSTAERKE))
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(30)
        bild_url = f"tcp://127.0.0.1:{server.getsockname()[1]}?recv_buffer_size={PUFFER}"
        befehl = ["ffmpeg", "-hide_banner", "-loglevel", "warning",
                  *gpu.nv12_kodieren(bild_url, radio.eingang(ton.port), radio.ausgabe()), *self.hls_ausgabe()]
        self.zustand["kodierung"] = "Grafikeinheit (h264_vaapi)" if gpu.vaapi() else "CPU (libx264)"
        log.info("Live: Strom startet, %s, Thema %s", self.zustand["kodierung"], thema.get("name"))
        log.debug("live: %s", " ".join(befehl))
        start = time.monotonic()
        self._prozess = subprocess.Popen(befehl, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
        threading.Thread(target=_ffmpeg_meldungen, args=(self._prozess.stderr,), name="live-ffmpeg-log",
                         daemon=True).start()
        verbindung = None
        self.zustand["laeuft_seit"] = datetime.now().astimezone().isoformat(timespec="seconds")
        programm = mischer.Programm(self.szene, self._liview)
        bilder, neu_ab = 0, 0.0
        sicht = memoryview(programm.voll)
        try:
            verbindung, _ = server.accept()  # ffmpeg verbindet sich beim Oeffnen der Eingaben
            verbindung.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, PUFFER)
            start = time.monotonic()
            while not self.stop.is_set() and self.aktiv():
                jetzt = time.monotonic()
                if jetzt >= neu_ab:  # neues Bild nur, wenn das Programm es verlangt (Video 40 ms, sonst bis 1 s)
                    thema = self._thema()  # ein Themenwechsel wirkt mit dem naechsten Bild
                    self.werte.beobachten([e for _, e in (*thema.get("oben", []), *thema.get("unten", []))])
                    ton.einstellen(thema.get("radio"), thema.get("lautstaerke", radio.STANDARD_LAUTSTAERKE))
                    self.zustand["radio"] = dict(ton.zustand)
                    neu_ab = jetzt + programm.bild(datetime.now().astimezone(), thema, self.werte) - 0.005
                    self.zustand["programm"] = dict(programm.zustand)
                # Feste 25 Bilder/s seit dem Start: Bild n gehoert zu n/25 s. Wer zu spaet kommt, schreibt das
                # Bild mehrfach, damit das Bild nicht hinter dem Ton (der im Takt der Uhr laeuft) zurueckfaellt.
                soll = int((time.monotonic() - start) * FPS) + 1
                if soll - bilder > 1:
                    self.zustand["verspaetet"] += soll - bilder - 1
                for _ in range(max(1, min(soll - bilder, 2 * FPS))):
                    verbindung.sendall(sicht)
                    bilder += 1
                warten = start + bilder / FPS - time.monotonic()
                if warten > 0:
                    time.sleep(warten)
        except OSError as fehler:  # auch socket.timeout, wenn ffmpeg sich nicht verbindet
            log.error("Live: ffmpeg ausgestiegen: %s", fehler)
        finally:
            for s in (verbindung, server):
                try:
                    if s:
                        s.close()
                except OSError:
                    pass
            try:
                self._prozess.wait(10)
            except subprocess.TimeoutExpired:
                self._prozess.kill()
            programm.beenden()
            ton.beenden()
            self._radio = None
            self.zustand.update(laeuft_seit=None, radio=None, programm=None)
            # Die Zwischenbilder (je 25 MB) nicht ueber den Leerlauf hinweg behalten
            self.szene = Szene(self._liview)
            speicher_freigeben()
        dauer = time.monotonic() - start
        code = self._prozess.returncode
        log.info("Live: Strom endet nach %.0f s", dauer)
        if code not in (0, None) and dauer < max(MIN_LAUF_S, STARTFEHLER_S) and not self.stop.is_set():
            log.error("Live: ffmpeg endet sofort mit Code %s", code)
            self.stop.wait(PAUSE_NACH_FEHLER_S)  # nicht im Sekundentakt neu starten


def _ffmpeg_meldungen(stderr) -> None:
    """Warnungen und Fehler des Live-ffmpeg ins Protokoll der App (Verwaltung -> Protokoll)."""
    try:
        for zeile in iter(stderr.readline, b""):
            text = zeile.decode("utf-8", "replace").strip()
            if text:
                log.warning("ffmpeg: %s", text)
    except (OSError, ValueError):
        pass
