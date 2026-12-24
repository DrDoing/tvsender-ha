"""Pro angefordertem Kanal ein zusätzlicher Full-HD-Strom aus der lokalen HLS-Playlist."""

import logging
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import gpu, xtream

log = logging.getLogger("tv_sender.fullhd")
LEERLAUF_S = 35
STILLSTAND_S = 25


def befehl(ziel: Path, hardware: bool) -> list[str]:
    start = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
    if hardware:
        start += ["-init_hw_device", f"vaapi=va:{gpu.GERAET}", "-hwaccel", "vaapi",
                  "-hwaccel_device", "va", "-hwaccel_output_format", "vaapi"]
        video = ["-vf", "scale_vaapi=w=1920:h=1080:format=nv12", "-c:v", "h264_vaapi"]
    else:
        video = ["-vf", "scale=1920:1080:flags=bicubic,format=yuv420p",
                 "-c:v", "libx264", "-preset", "veryfast", "-threads", "4", "-sc_threshold", "0"]
    return [
        *start, "-f", "mpegts", "-probesize", "2000000", "-analyzeduration", "1000000",
        "-i", "pipe:0",
        "-map", "0:v:0", "-map", "0:a:0?", *video, "-profile:v", "high", "-level:v", "4.1",
        "-g", str(gpu.GOP), "-bf", "0", "-b:v", "5M", "-maxrate", "6M", "-bufsize", "10M",
        *gpu.FARBE, "-c:a", "copy", "-f", "hls", "-hls_time", "2", "-hls_list_size", "8",
        "-hls_flags", "delete_segments+omit_endlist+independent_segments+temp_file",
        "-start_number", str(int(time.time() * 1000)),
        "-hls_segment_filename", str(ziel / "seg_%06d.ts"), str(ziel / "live.m3u8"),
    ]


class FullHD:
    """Ein Lauf pro Quellkanal, unabhängig von dessen eigenem Lebenszyklus."""

    def __init__(self, wurzel, sender, stop):
        self.wurzel = wurzel
        self.sender = sender
        self.stop = stop
        self.sperre = threading.Lock()
        self.laeufe = {}

    def abruf(self, kanal):
        with self.sperre:
            lauf = self.laeufe.get(kanal)
            if not lauf:
                self.wurzel.mkdir(parents=True, exist_ok=True)
                lauf = Lauf(self, kanal)
                self.laeufe[kanal] = lauf
                lauf.start()
            lauf.benutzt()
            return lauf

    def status(self):
        with self.sperre:
            return [{"nr": lauf.quelle.nr, "encoder": lauf.encoder,
                     "bereit": lauf.playlist.is_file()} for lauf in self.laeufe.values()]

    def schliessen(self):
        self.stop.set()
        with self.sperre:
            laeufe = list(self.laeufe.values())
        for lauf in laeufe:
            lauf.join(5)


class Lauf(threading.Thread):
    def __init__(self, pool, quelle):
        super().__init__(daemon=True, name=f"1080p-{quelle.name}")
        self.pool = pool
        self.quelle = quelle
        self.encoder = None
        self.tmp = tempfile.TemporaryDirectory(prefix="1080p-", dir=pool.wurzel)
        self.ordner = Path(self.tmp.name)
        self.playlist = self.ordner / "live.m3u8"
        self.zuletzt = time.monotonic()

    def benutzt(self):
        self.zuletzt = time.monotonic()
        self.quelle.benutzt()

    def aktiv(self):
        return (not self.pool.stop.is_set() and self.pool.sender.finden(self.quelle.name) is self.quelle
                and time.monotonic() - self.zuletzt < LEERLAUF_S)

    def run(self):
        try:
            while not self.quelle.playlist.is_file():
                if not self.aktiv():
                    return
                self.pool.stop.wait(0.25)
            hardware = gpu.vaapi()
            while self.aktiv():
                self.kodieren(hardware)
                if not self.aktiv():
                    break
                log.warning("%s: Encoder beendet, neuer Versuch mit libx264", self.name)
                self.pool.stop.wait(1 if hardware else 5)
                hardware = False
        except Exception:
            log.exception("%s: Full-HD-Ausgabe abgebrochen", self.name)
        finally:
            with self.pool.sperre:
                self.pool.laeufe.pop(self.quelle, None)
            self.tmp.cleanup()

    def kodieren(self, hardware):
        self.encoder = "VAAPI" if hardware else "libx264"
        log.info("%s: starte %s", self.name, self.encoder)
        p = subprocess.Popen(befehl(self.ordner, hardware), stdin=subprocess.PIPE)

        # Nur fertige Segmente zuführen. Der Watchdog kann auch bei blockierter Pipe abbrechen.
        def speisen():
            try:
                with p.stdin:
                    xtream.ts_strom(p.stdin.write, self.quelle.ordner,
                                    beendet=lambda: p.poll() is not None, vorlauf=1)
            except (OSError, ValueError):
                pass

        zufuhr = threading.Thread(target=speisen, daemon=True)
        zufuhr.start()
        stand, seit = None, time.monotonic()
        try:
            while self.aktiv() and p.poll() is None:
                try:
                    wert = self.playlist.stat().st_mtime_ns
                    if wert != stand:
                        stand, seit = wert, time.monotonic()
                except OSError:
                    pass
                if time.monotonic() - seit > STILLSTAND_S:
                    log.warning("%s: keine neuen Segmente", self.name)
                    break
                self.pool.stop.wait(0.5)
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            zufuhr.join(2)
