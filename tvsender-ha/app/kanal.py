"""Ein Kanal = ein HLS-Strom unter <HLS_ROOT>/<name>/live.m3u8.

Jeder Lauf ist ein eigener ffmpeg-Aufruf, der an dieselbe Playlist anhaengt
(append_list). Zwischen zwei Laeufen steht ein EXT-X-DISCONTINUITY, die
Stuecknummern laufen weiter; so bleibt der Kanal fuer den Fernseher ein
durchgehender Live-Strom.
"""

import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("tv_sender.kanal")

# Feste GOP von 2 s bei liview; 4-s-Stuecke schneiden also immer an einem Keyframe.
HLS_TIME = 4
HLS_LIST_SIZE = 8
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
# Laeuft ffmpeg kuerzer als das, war es ein Fehler; dann vor dem naechsten Versuch warten.
MIN_LAUF_S = 5
PAUSE_NACH_FEHLER_S = 30
# ffmpeg loescht die Stuecke frueherer Laeufe nicht (append_list); das macht aufraeumen().
# Stuecke ausserhalb der Playlist, die so lange nicht mehr geschrieben wurden, kommen weg.
ALT_S = 60
# Ein 4-s-Stueck hat hoechstens etwa 13 MB (25 Mbit/s). Waechst eines weit darueber, schneidet
# ffmpeg den Strom nicht mehr; dann wird der Lauf abgebrochen, statt den Arbeitsspeicher zu fuellen.
MAX_STUECK = 200 * 2**20
STUECK_PRUEFEN_S = 10


def aufraeumen(ordner: Path) -> int:
    """Stuecke loeschen, die in keiner Playlist mehr stehen; liefert die freigegebenen Bytes."""
    try:
        behalten = set((ordner / "live.m3u8").read_text(encoding="utf-8").split())
    except OSError:
        behalten = set()
    frei = 0
    grenze = time.time() - ALT_S
    for datei in ordner.glob("seg_*.ts"):
        try:
            info = datei.stat()
            if datei.name not in behalten and info.st_mtime < grenze:
                datei.unlink()
                frei += info.st_size
        except OSError:
            pass
    return frei


def groesstes_stueck(ordner: Path) -> int:
    groesse = 0
    for datei in ordner.glob("seg_*.ts"):
        try:
            groesse = max(groesse, datei.stat().st_size)
        except OSError:
            pass
    return groesse


class Kanal(threading.Thread):
    titel = ""
    nr = 0  # vergibt der Sender

    def benutzt(self) -> None:
        """Abruf durch einen Player; feste Kanaele laufen ohnehin immer."""

    def __init__(self, name: str, hls_root: Path, stop: threading.Event):
        super().__init__(name=name, daemon=True)
        self.ordner = hls_root / name
        self.stop = stop
        self._prozess: subprocess.Popen | None = None

    @property
    def playlist(self) -> Path:
        return self.ordner / "live.m3u8"

    def run(self) -> None:
        shutil.rmtree(self.ordner, ignore_errors=True)
        self.ordner.mkdir(parents=True)
        while not self.stop.is_set():
            try:
                self.runde()
            except Exception:  # noqa: BLE001 - der Kanal soll weiterlaufen
                log.exception("%s: Runde abgebrochen", self.name)
                self.stop.wait(PAUSE_NACH_FEHLER_S)

    def runde(self) -> None:
        raise NotImplementedError

    def abbrechen(self) -> bool:
        """True beendet das laufende ffmpeg vorzeitig, z. B. weil eine Einspeisung wartet."""
        return False

    def hls_ausgabe(self) -> list[str]:
        return [
            "-f", "hls",
            "-hls_time", str(HLS_TIME),
            "-hls_list_size", str(HLS_LIST_SIZE),
            "-hls_flags", "delete_segments+append_list+omit_endlist+discont_start",
            # Gilt nur, solange es noch keine Playlist gibt, also nach einem Neustart des
            # Add-ons. Aus der Uhrzeit abgeleitet, damit die Nummern nie zurueckspringen;
            # sonst bleibt ein laufender Player auf alten Stuecknummern haengen.
            "-start_number", str(int(time.time()) // HLS_TIME),
            "-hls_segment_filename", str(self.ordner / "seg_%06d.ts"),
            str(self.playlist),
        ]

    def ffmpeg(self, argumente: list[str]) -> bool:
        """ffmpeg bis zum Ende laufen lassen; False, wenn es gleich wieder ausstieg."""
        befehl = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", *argumente, *self.hls_ausgabe()]
        log.debug("%s: %s", self.name, " ".join(befehl))
        start = time.monotonic()
        geprueft = start
        self._prozess = subprocess.Popen(befehl)
        while self._prozess.poll() is None:
            if self.stop.wait(1) or self.abbrechen():
                self._prozess.terminate()
                self._prozess.wait(10)
                return True
            if time.monotonic() - geprueft >= STUECK_PRUEFEN_S:
                geprueft = time.monotonic()
                groesse = groesstes_stueck(self.ordner)
                if groesse > MAX_STUECK:
                    log.error("%s: ein Stueck ist %.0f MB gross, ffmpeg schneidet nicht; Lauf abgebrochen",
                              self.name, groesse / 2**20)
                    self._prozess.terminate()
                    self._prozess.wait(10)
                    for datei in self.ordner.glob("seg_*.ts"):
                        try:
                            if datei.stat().st_size > MAX_STUECK:
                                datei.unlink()
                        except OSError:
                            pass
                    self.stop.wait(PAUSE_NACH_FEHLER_S)
                    return False
        code = self._prozess.returncode
        if code != 0 and time.monotonic() - start < MIN_LAUF_S:
            log.error("%s: ffmpeg endet sofort mit Code %s", self.name, code)
            self.stop.wait(PAUSE_NACH_FEHLER_S)
            return False
        return True

    def platzhalter(self, text: str, dauer_s: int) -> None:
        """Standbild mit Hinweistext, damit der Kanal nie ins Leere zeigt."""
        text = text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’")
        zeichnen = f"drawtext=text='{text}':fontcolor=white:fontsize=56:x=(w-tw)/2:y=(h-th)/2"
        if Path(FONT).is_file():
            zeichnen += f":fontfile={FONT}"
        self.ffmpeg([
            "-re", "-f", "lavfi", "-i", f"color=c=0x101820:s=1920x1080:r=25:d={dauer_s}",
            "-vf", zeichnen,
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
            "-g", "50", "-pix_fmt", "yuv420p",
        ])
