"""Kanal "Live": tv_sender erzeugt das Bild selbst (bis 0.6.x setzte liview es zusammen).

Szene (szene.py) zeichnet einmal pro Sekunde Hintergrund des Themas, Kamerabild
und Balken mit Uhr und HA-Werten; ffmpeg laedt das Bild auf die Grafikeinheit,
verdoppelt auf 25 fps und kodiert mit h264_vaapi (gpu.py), ohne Grafikeinheit
mit libx264. Der Kanal rechnet nur, solange jemand zuschaut: der erste Abruf
startet ihn, LEERLAUF_S nach dem letzten endet ffmpeg und der Ordner wird geleert.
"""

import logging
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import gpu, radio
from .ha import Werte
from .kanal import MIN_LAUF_S, PAUSE_NACH_FEHLER_S, Kanal
from .szene import Szene
from .themen import Themen

log = logging.getLogger("tv_sender.live")

LEERLAUF_S = 120


class Live(Kanal):
    titel = "Live"

    def __init__(self, hls_root: Path, stop: threading.Event, liview: Path, themen: Themen):
        super().__init__("live", hls_root, stop)
        self.themen = themen
        self._liview = liview
        self.szene = Szene(liview)
        self.werte = Werte(stop)
        self._zuletzt = float("-inf")
        self.zustand: dict = {"laeuft_seit": None, "kodierung": None, "verspaetet": 0, "radio": None}
        self._radio: radio.Radio | None = None

    def benutzt(self) -> None:
        self._zuletzt = time.monotonic()

    def aktiv(self) -> bool:
        return time.monotonic() - self._zuletzt < LEERLAUF_S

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
        thema = self.themen.aktiv()
        self._radio = ton = radio.Radio(self.stop)
        ton.einstellen(thema.get("radio"), thema.get("lautstaerke", radio.STANDARD_LAUTSTAERKE))
        befehl = ["ffmpeg", "-hide_banner", "-loglevel", "warning",
                  *gpu.ebene_kodieren(1, radio.eingang(ton.port), radio.ausgabe()), *self.hls_ausgabe()]
        self.zustand["kodierung"] = "Grafikeinheit (h264_vaapi)" if gpu.vaapi() else "CPU (libx264)"
        log.info("Live: Strom startet, %s, Thema %s", self.zustand["kodierung"], thema.get("name"))
        log.debug("live: %s", " ".join(befehl))
        start = time.monotonic()
        self._prozess = subprocess.Popen(befehl, stdin=subprocess.PIPE)
        self.zustand["laeuft_seit"] = datetime.now().astimezone().isoformat(timespec="seconds")
        bilder = 0
        try:
            while not self.stop.is_set() and self.aktiv():
                thema = self.themen.aktiv()  # ein Themenwechsel wirkt in der naechsten Sekunde
                self.werte.beobachten([e for _, e in (*thema.get("oben", []), *thema.get("unten", []))])
                ton.einstellen(thema.get("radio"), thema.get("lautstaerke", radio.STANDARD_LAUTSTAERKE))
                self.zustand["radio"] = dict(ton.zustand)
                bild = self.szene.bild(datetime.now().astimezone(), thema, self.werte)
                # Bild n gehoert zur Sekunde n seit dem Start. Wer zu spaet kommt, schreibt das Bild
                # mehrfach, damit das Bild nicht hinter dem Ton (der im Takt der Uhr laeuft) zurueckfaellt.
                soll = int(time.monotonic() - start) + 1
                if soll - bilder > 1:
                    self.zustand["verspaetet"] += soll - bilder - 1
                for _ in range(max(1, soll - bilder)):
                    self._prozess.stdin.write(bild)
                    bilder += 1
                self._prozess.stdin.flush()
                warten = start + bilder - time.monotonic()
                if warten > 0:
                    time.sleep(warten)
        except OSError as fehler:
            log.error("Live: ffmpeg ausgestiegen: %s", fehler)
        finally:
            try:
                self._prozess.stdin.close()
            except OSError:
                pass
            try:
                self._prozess.wait(10)
            except subprocess.TimeoutExpired:
                self._prozess.kill()
            ton.beenden()
            self._radio = None
            self.zustand.update(laeuft_seit=None, radio=None)
            # Die Zwischenbilder (je 25 MB) nicht ueber den Leerlauf hinweg behalten
            self.szene = Szene(self._liview)
        dauer = time.monotonic() - start
        code = self._prozess.returncode
        log.info("Live: Strom endet nach %.0f s", dauer)
        if code not in (0, None) and dauer < MIN_LAUF_S and not self.stop.is_set():
            log.error("Live: ffmpeg endet sofort mit Code %s", code)
            self.stop.wait(PAUSE_NACH_FEHLER_S)  # nicht im Sekundentakt neu starten
