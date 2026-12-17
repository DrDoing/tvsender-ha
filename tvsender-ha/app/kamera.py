"""Nativer Kameraausschnitt mit horizontalem Schwenk im NV12-Bild."""

import logging
import threading
import time

import numpy as np
from PIL import Image

from .mischer import BREITE, MH, Stand, nv12

log = logging.getLogger("tv_sender.kamera")


def bahn(groesse, element, hoehe=MH):
    """Start links, Oberkante und Weg, auf gerade Pixel für NV12 ausgerichtet."""
    dx, dy = groesse[0] - BREITE, groesse[1] - hoehe
    if dx < 0 or dy < 0:
        return None
    dx -= dx % 2
    weg = 0 if element.get("richtung") == "aus" else min(dx, element.get("weg", 400))
    links = 2 * round((dx - weg) * element.get("x", 50) / 200)
    oben = min(dy // 2, round(dy * element.get("y", 50) / 200)) * 2
    return links, oben, weg


def position(zeit, dauer, weg, links, sanft):
    # Bei Dauer 0 abwechselnd in 30 s hin und zurück, ohne Sprung am Rand.
    if not dauer:
        runde, zeit = divmod(zeit, 30)
        links ^= bool(int(runde) % 2)
        dauer = 30
    t = min(1, max(0, zeit / dauer))
    if sanft:
        t = t * t * (3 - 2 * t)
    return 2 * round(weg * (1 - t if links else t) / 2)


class Kamera(Stand):
    def __init__(self, programm, element):
        super().__init__(programm, "kamera", element.get("dauer", 0))
        self.element = element
        self.hoehe = programm.mh
        self.stand = None
        self.richtung = element.get("richtung", "wechselnd")
        self.links = self.richtung == "links"
        self._ende = threading.Event()
        self._bereit = threading.Event()
        self._faden = None
        self._streifen = None
        self._aus = None

    def starten(self):
        super().starten()
        if self.richtung == "wechselnd":
            self.links = self.programm.schwenk_links
            self.programm.schwenk_links = not self.links
        self.vorbereiten()

    def vorbereiten(self):
        if self._faden is None:
            self._faden = threading.Thread(target=self._laden, name="kamera-ausschnitt", daemon=True)
            self._faden.start()

    def _laden(self):
        # JPEG nur bei Änderung dekodieren. Bis dahin bleibt der vorige Streifen lesbar.
        alt = None
        while not self._ende.is_set():
            pfad, stand = self.programm.szene.kameradatei()
            if stand is None:
                self._streifen = alt = None
            elif (pfad, stand) != alt:
                try:
                    with Image.open(pfad) as quelle:
                        daten = bahn(quelle.size, self.element, self.hoehe)
                        if daten:
                            x, y, weg = daten
                            bild = quelle.crop((x, y, x + BREITE + weg, y + self.hoehe))
                    if daten:
                        if self._ende.is_set():
                            return
                        streifen = nv12(bild).reshape(self.hoehe * 3 // 2, BREITE + weg)
                        del bild
                        if self._ende.is_set():
                            return
                        self._streifen = (streifen, stand)
                        del streifen
                    else:
                        self._streifen = None
                    alt = pfad, stand
                except (OSError, ValueError) as fehler:
                    log.warning("Kameraausschnitt nicht lesbar: %s", fehler)
            self._bereit.set()
            self._ende.wait(1)

    def mitte(self, thema, schritte=1):
        if not self._bereit.is_set():
            self._bereit.wait(1)
            self.seit = time.monotonic()
        aktuell = self._streifen
        if aktuell is None:
            self.bewegt = False
            self.stand = None
            return super().mitte(thema, schritte)
        streifen, self.stand = aktuell
        weg = streifen.shape[1] - BREITE
        self.bewegt = bool(weg)
        if not weg:
            return streifen.ravel()
        if self._aus is None:
            self._aus = np.empty((self.hoehe * 3 // 2, BREITE), np.uint8)
        x = position(time.monotonic() - self.seit, self.dauer, weg, self.links,
                     self.element.get("bewegung", "sanft") == "sanft")
        self._aus[:] = streifen[:, x:x + BREITE]
        return self._aus.ravel()

    def beenden(self):
        self._ende.set()
        self._aus = self._streifen = None

    def warten(self, sekunden):
        if self._faden:
            self._faden.join(sekunden)
