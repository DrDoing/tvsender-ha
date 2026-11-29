"""Kanal "Zeitraffer": die neuesten liview-Videos als Endlosschleife, ohne Umwandeln.

Mit `auswahl` zeigt derselbe Kanal nur bestimmte Serien (Serienkanaele, siehe
sender.py).
"""

import logging
import time
from collections.abc import Callable
from pathlib import Path

from . import quelle
from .kanal import Kanal

log = logging.getLogger("tv_sender.zeitraffer")

# Eine Runde wiederholt die Auswahl, bis sie so lange laeuft; danach wird neu
# ausgewaehlt. Kommt vorher ein neues Video dazu, beginnt die naechste Runde sofort.
RUNDE_MIN_S = 15 * 60
LEER_S = 60
# So oft schaut eine laufende Runde nach, ob liview index.json neu geschrieben hat.
PRUEFEN_S = 10


class Zeitraffer(Kanal):
    titel = "Zeitraffer"

    def __init__(self, hls_root: Path, stop, liview: Path, anzahl: int, name: str = "zeitraffer",
                 titel: str | None = None, auswahl: Callable[[str], bool] | None = None):
        super().__init__(name, hls_root, stop)
        if titel:
            self.titel = titel
        self.liview = liview
        self.anzahl = anzahl
        self.auswahl = auswahl
        self.liste = hls_root / f"{name}.ffconcat"
        self._letzte_auswahl: list[str] = []
        self._index_stand: float | None = None
        self._geprueft = 0.0

    def runde(self) -> None:
        self._index_stand = self._index_mtime()
        videos = quelle.zeitraffer(self.liview, self.anzahl, self.auswahl)
        if not videos:
            log.info("%s: noch keine Videos unter %s", self.titel, self.liview)
            self._letzte_auswahl = []
            self.platzhalter(f"Noch keine Videos: {self.titel}", LEER_S)
            return
        namen = [v.pfad.name for v in videos]
        if namen != self._letzte_auswahl:
            log.info("%s: %d Videos, %s bis %s", self.titel, len(videos), namen[0], namen[-1])
            self._letzte_auswahl = namen
        self.liste.write_text(_ffconcat(videos), encoding="utf-8")
        self.ffmpeg(["-re", "-f", "concat", "-safe", "0", "-i", str(self.liste), "-map", "0:v:0", "-c", "copy"])

    def abbrechen(self) -> bool:
        """Neue Runde, sobald sich die Auswahl geaendert hat; index.json wird nur bei neuem Stand gelesen."""
        if time.monotonic() - self._geprueft < PRUEFEN_S:
            return False
        self._geprueft = time.monotonic()
        stand = self._index_mtime()
        if stand == self._index_stand:
            return False
        self._index_stand = stand
        namen = [v.pfad.name for v in quelle.zeitraffer(self.liview, self.anzahl, self.auswahl)]
        if namen == self._letzte_auswahl:
            return False
        log.info("%s: neue Videos, Runde beginnt neu", self.titel)
        return True

    def _index_mtime(self) -> float | None:
        try:
            return (self.liview / "index.json").stat().st_mtime
        except OSError:
            return None


def _ffconcat(videos: list[quelle.Video]) -> str:
    runde = sum(v.dauer_s for v in videos) or 1.0
    wiederholungen = max(1, int(RUNDE_MIN_S // runde))
    zeilen = ["ffconcat version 1.0"]
    for _ in range(wiederholungen):
        for video in videos:
            pfad = str(video.pfad).replace("'", "'\\''")
            zeilen.append(f"file '{pfad}'")
    return "\n".join(zeilen) + "\n"
