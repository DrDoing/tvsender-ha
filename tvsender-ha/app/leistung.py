"""Stichproben während Live- und Themensendungen, unabhängig vom Browser."""

import logging
import math
import os
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from . import gpu, ha, system

log = logging.getLogger("tv_sender.leistung")
TAKT = 10


def _ffmpeg():
    """CPU-Sekunden je laufendem Prozess. Startzeit schützt vor wiederverwendeten PIDs."""
    if not system.PROC.is_dir():
        return None
    hz = os.sysconf("SC_CLK_TCK")
    werte = {}
    for pfad in system.PROC.glob("[0-9]*/stat"):
        try:
            name, rest = pfad.read_text().rsplit(")", 1)
            if name.endswith("(ffmpeg"):
                felder = rest.split()
                werte[(pfad.parent.name, felder[19])] = (int(felder[11]) + int(felder[12])) / hz
        except (OSError, ValueError, IndexError, UnicodeError):
            continue
    return werte


def _watt(sensor):
    if not sensor or not ha.verfuegbar():
        return None
    try:
        daten = ha.zustand(sensor)
        faktor = {"W": 1, "kW": 1000}[daten["attributes"]["unit_of_measurement"]]
        wert = float(daten["state"]) * faktor
        return round(wert, 2) if math.isfinite(wert) else None
    except Exception as fehler:
        log.debug("Wattwert nicht verfügbar: %s", fehler)
        return None


class Diagnose:
    def __init__(self, live, sender, sensor):
        self.live, self.sender = live, sender
        self.sensor = sensor if re.fullmatch(r"sensor\.[a-z0-9_]+", sensor) else ""
        self._verlauf = deque(maxlen=86400 // TAKT)
        self._sperre = threading.Lock()
        self._vorher = None

    def verlauf(self, alle=False):
        with self._sperre:
            if alle:
                return list(self._verlauf)
            return self._verlauf[-1] if self._verlauf else None

    def sammeln(self, stop):
        while not stop.is_set():
            start = time.monotonic()
            try:
                self.messen()
            except Exception:
                log.exception("Leistungsmessung fehlgeschlagen")
            stop.wait(max(1, TAKT - (time.monotonic() - start)))

    def messen(self):
        aktiv = [(k.nr, dict(k.zustand)) for k in [self.live, *self.sender.themenkanaele()]
                 if k.zustand.get("laeuft_seit")]
        if not aktiv:
            self._vorher = None
            return
        jetzt = time.monotonic()
        zeit = datetime.now().astimezone().isoformat(timespec="seconds")
        cpu = system._stat(system.CGROUP_V2 / "cpu.stat").get("usage_usec")
        ff = _ffmpeg()
        ram = (system.cgroup() or {}).get("gesamt_mb")
        last = system._zahl(Path("/sys/class/drm") / Path(gpu.GERAET).name / "device/gpu_busy_percent")
        alt, cpu_alt, ff_alt, zaehler = self._vorher or (jetzt, None, None, {})
        dt = jetzt - alt
        cpu_pct = ff_pct = None
        if dt > 0 and cpu is not None and cpu_alt is not None and cpu >= cpu_alt:
            cpu_pct = round((cpu - cpu_alt) / (10000 * dt), 1)
        if dt > 0 and ff is not None and ff_alt is not None:
            ff_pct = round(100 * sum(ff[p] - ff_alt[p] for p in ff.keys() & ff_alt.keys()) / dt, 1)
        neu, kanaele = {}, []
        for nr, z in aktiv:
            key = (nr, z["laeuft_seit"])
            bilder, wiederholt = neu[key] = (z.get("gesendet", 0), z["verspaetet"])
            fps = pro_min = None
            if key in zaehler and dt > 0:
                b, w = zaehler[key]
                fps = round((bilder - b) / dt, 2)
                pro_min = round((wiederholt - w) * 60 / dt, 1)
            programm = z.get("programm") or {}
            art = (programm.get("abschnitt") or "Start").split(" ", 1)[0]
            kanaele.append(dict(nr=nr, thema=z.get("thema"), seit=z["laeuft_seit"],
                                inhalt=art, blende=programm.get("blende", False),
                                fps=fps, wiederholt_min=pro_min, wiederholt=wiederholt,
                                stocker=programm.get("video_stockt", 0)))
        self._vorher = jetzt, cpu, ff, neu
        punkt = dict(zeit=zeit, cpu=cpu_pct, ffmpeg=ff_pct, gpu=last, ram_mb=ram,
                     watt=_watt(self.sensor), kanaele=kanaele)
        with self._sperre:
            self._verlauf.append(punkt)
