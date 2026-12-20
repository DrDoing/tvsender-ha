"""Kanal "Live": tvsender-ha erzeugt das Bild selbst.

mischer.Programm setzt das ganze Bild (nv12) aus Balken (szene.py) und Mittelfeld
(Kamerabild, Hintergrund, Videos, Ueberblendungen) nach dem Ablauf des Themas zusammen;
die Ausgabe sendet das aktuelle Bild 25-mal pro Sekunde. ffmpeg laedt es auf die Grafikeinheit
und kodiert mit h264_vaapi (gpu.py), ohne Grafikeinheit mit libx264. Der Kanal rechnet nur,
solange jemand zuschaut oder eine Automation ihn gestartet hat: der erste Abruf startet ihn,
LEERLAUF_S nach dem letzten endet ffmpeg und der Ordner wird geleert.

ThemenKanal: ein Thema mit "eigener_kanal" laeuft genauso, aber als eigener Kanal und immer mit
diesem Thema (z. B. ein Adventskalender), unabhaengig vom Live-Kanal.
"""

import logging
import shutil
import socket
import threading as _threading
import subprocess
import threading
import time

import numpy as np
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
# Die Zeitmarken der Bilder im Live-ffmpeg kommen aus der Zahl der gesendeten Bilder, die des Tons aus der Zahl der
# Abtastwerte. Haengt die Bildausgabe hinterher (beim Start richtet ffmpeg erst die Grafikeinheit ein und liest einige
# Sekunden nichts), holt sie das nach, damit Bild und Ton auf derselben Zeit bleiben; nur bei mehr als so viel Rueckstand
# setzt sie neu an.
AUFHOLEN_MAX_S = 15


class Live(Kanal):
    titel = "Live"

    def __init__(self, hls_root: Path, stop: threading.Event, liview: Path, themen: Themen, name: str = "live"):
        super().__init__(name, hls_root, stop)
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
        self._von_vorn = _threading.Event()  # Start per Steuerung: laufenden Ablauf von vorn beginnen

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
        self._von_vorn.set()  # laeuft der Kanal schon, beginnt der Ablauf von vorn (z. B. Kalender)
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
        self.zustand.update(gesendet=0, verspaetet=0, thema=thema.get("name"))
        self.zustand["laeuft_seit"] = datetime.now().astimezone().isoformat(timespec="seconds")
        programm = mischer.Programm(self.szene, self._liview)
        programm.ton = ton  # Clips spielen ihren Ton ueber das Radio ein
        ausgabe = None
        try:
            verbindung, _ = server.accept()  # ffmpeg verbindet sich beim Oeffnen der Eingaben
            verbindung.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, PUFFER)
            start = time.monotonic()
            ausgabe = _Ausgabe(verbindung, programm.voll, self.zustand)
            programm.ausgabe = ausgabe  # Clips richten ihren Ton an der Bildzeit aus
            naechstes = time.monotonic()
            while not self.stop.is_set() and self.aktiv() and ausgabe.fehler is None:
                thema = self._thema()  # ein Themenwechsel wirkt mit dem naechsten Bild
                self.werte.beobachten([e for _, e in (*thema.get("oben", []), *thema.get("unten", []))])
                ton.einstellen(thema.get("radio"), thema.get("lautstaerke", radio.STANDARD_LAUTSTAERKE))
                self.zustand["radio"] = dict(ton.zustand)
                if self._von_vorn.is_set():
                    self._von_vorn.clear()
                    programm.von_vorn()
                takt = programm.bild(datetime.now().astimezone(), thema, self.werte)
                ausgabe.uebergeben(programm.voll, bewegt=takt < 1)
                self.zustand.update(programm=dict(programm.zustand), thema=thema.get("name"))
                # Das Senden laeuft im eigenen Faden; hier nur bis zum naechsten Bild des Programms warten
                # Absolute Termine vermeiden, dass Wartezeit und Verwaltung bei jedem
                # Bild den Mischer weiter gegenüber dem festen 25-Hz-Sendetakt verschieben.
                naechstes += takt
                jetzt = time.monotonic()
                if naechstes <= jetzt:
                    naechstes = jetzt  # nach längerer Arbeit keine Bildserie nachschieben
                warten = naechstes - jetzt
                if warten > 0:
                    self.stop.wait(warten)
            if ausgabe.fehler is not None:
                raise ausgabe.fehler
        except OSError as fehler:  # auch socket.timeout, wenn ffmpeg sich nicht verbindet
            log.error("Live: ffmpeg ausgestiegen: %s", fehler)
        finally:
            if ausgabe:
                ausgabe.beenden()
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
            # Programm, Sende-Puffer und Zwischenbilder (zusammen mehrere 100 MB) nicht ueber den Leerlauf
            # hinweg behalten: erst alle Verweise loslassen, dann an das System zurueckgeben
            programm = ausgabe = None
            self.szene = Szene(self._liview)
            speicher_freigeben()
        dauer = time.monotonic() - start
        code = self._prozess.returncode
        log.info("Live: Strom endet nach %.0f s", dauer)
        if code not in (0, None) and dauer < max(MIN_LAUF_S, STARTFEHLER_S) and not self.stop.is_set():
            log.error("Live: ffmpeg endet sofort mit Code %s", code)
            self.stop.wait(PAUSE_NACH_FEHLER_S)  # nicht im Sekundentakt neu starten


class ThemenKanal(Live):
    """Ein Thema als eigener Kanal: wie Live, aber immer mit diesem Thema; endet mit stop (Sender)."""

    def __init__(self, tid: str, hls_root: Path, liview: Path, themen: Themen):
        super().__init__(hls_root, threading.Event(), liview, themen, name=f"thema-{tid}")
        self.tid = tid

    @property
    def titel(self) -> str:
        try:
            return self.themen.holen(self.tid).get("name") or self.tid
        except ValueError:
            return self.tid

    @property
    def latenztest(self):
        try:
            return self.themen.holen(self.tid).get("latenztest", False)
        except ValueError:
            return False

    def starten(self, thema, dauer_min) -> dict:
        return super().starten(self.tid, dauer_min)

    def _thema(self) -> dict:
        try:
            return self.themen.holen(self.tid)
        except ValueError:  # geloescht; der Sender beendet den Kanal gleich
            self.stop.set()
            return self.themen.aktiv()


def _ffmpeg_meldungen(stderr) -> None:
    """Warnungen und Fehler des Live-ffmpeg ins Protokoll der App (Verwaltung -> Protokoll)."""
    try:
        for zeile in iter(stderr.readline, b""):
            text = zeile.decode("utf-8", "replace").strip()
            if text:
                log.warning("ffmpeg: %s", text)
    except (OSError, ValueError):
        pass


class _Ausgabe:
    """Schickt im festen Takt von 25 Bildern/s das jeweils neueste fertige Bild an ffmpeg.

    Eigener Faden mit drei Puffern: Waehrend einer gesendet wird, kann das Programm schon das naechste
    Bild rechnen. Kommt kein neues Bild rechtzeitig, geht das letzte noch einmal (bei Standbildern gewollt);
    waehrend Video oder Ueberblendung zaehlt das als "wiederholt". Die Zahl der Bilder folgt immer der Uhr,
    damit das Bild nicht hinter dem Ton zurueckfaellt.
    """

    def __init__(self, verbindung, startbild: np.ndarray, zustand: dict):
        self.verbindung, self.zustand = verbindung, zustand
        self.puffer = [startbild, np.empty_like(startbild), np.empty_like(startbild)]
        self.fehler: OSError | None = None
        self._sperre = threading.Lock()
        self._bereit, self._in_arbeit, self._version, self._bewegt = 0, None, 0, False
        self.gesendet = 0  # gesendete Bilder = Zeitmarke im Live-ffmpeg * FPS
        self._ende = threading.Event()
        self._faden = threading.Thread(target=self._senden, name="live-ausgabe", daemon=True)
        self._faden.start()

    def bildzeit(self) -> float:
        """Zeitmarke, die das naechste uebergebene Bild im Live-ffmpeg bekommt (s)."""
        return self.gesendet / FPS

    def freies_bild(self) -> np.ndarray:
        """Nur der Mischer schreibt. Der Sender kann bis zur Übergabe nur _bereit auswählen."""
        with self._sperre:
            return next(p for i, p in enumerate(self.puffer) if i not in (self._bereit, self._in_arbeit))

    def uebergeben(self, bild, bewegt: bool) -> None:
        nr = next(i for i, p in enumerate(self.puffer) if p is bild)
        with self._sperre:
            self._bereit, self._version, self._bewegt = nr, self._version + 1, bewegt

    def beenden(self) -> None:
        self._ende.set()
        self._faden.join(5)

    def _senden(self) -> None:
        start, bilder, zuletzt = time.monotonic(), 0, None
        try:
            while not self._ende.is_set():
                with self._sperre:
                    nr, version, bewegt = self._bereit, self._version, self._bewegt
                    self._in_arbeit = nr
                if version == zuletzt and bewegt:
                    self.zustand["verspaetet"] += 1  # bei Bewegung wiederholt: sichtbares Ruckeln
                zuletzt = version
                self.verbindung.sendall(memoryview(self.puffer[nr]))
                with self._sperre:
                    self._in_arbeit = None
                bilder += 1
                self.gesendet += 1
                self.zustand["gesendet"] = self.gesendet
                # Hinter der Uhr: sofort weiter (dasselbe oder ein neues Bild), sonst bis zum naechsten Takt warten
                warten = start + bilder / FPS - time.monotonic()
                if warten > 0:
                    self._ende.wait(warten)
                elif warten < -AUFHOLEN_MAX_S:  # weit hinterher (ffmpeg kommt dauerhaft nicht nach): neu ansetzen
                    log.warning("Live: Bildausgabe %.1f s hinterher, setzt neu an (Ton und Bild verschieben sich)", -warten)
                    start = time.monotonic() - bilder / FPS
        except OSError as fehler:
            self.fehler = fehler
