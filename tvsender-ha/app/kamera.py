"""Kameraausschnitt mit Zoom und horizontalem Schwenk im NV12-Bild."""

import logging
import threading
import time

import numpy as np
from PIL import Image

from .mischer import BREITE, MH, Stand, nv12

log = logging.getLogger("tv_sender.kamera")


def groesse_fuer(quelle, element, hoehe):
    w, h = quelle
    frei = element.get("form") == "frei"
    breite = min(w, element.get("breite", BREITE))
    if frei:
        return breite, min(h, element.get("hoehe", hoehe))
    if w < BREITE or h < hoehe:
        return None  # bisheriger Rückfall auf Gesamtpanorama
    breite = min(breite, h * BREITE // hoehe)
    return breite, max(1, round(breite * hoehe / BREITE))


def bahn(groesse, element, hoehe=MH):
    """Quellkoordinaten der gesamten Fahrt, unabhängig vom Zoomfaktor."""
    mass = groesse_fuer(groesse, element, hoehe)
    if not mass:
        return None
    dx, dy = groesse[0] - mass[0], groesse[1] - mass[1]
    weg = 0 if element.get("richtung") == "aus" else min(dx, element.get("weg", 400))
    links = round((dx - weg) * element.get("x", 50) / 100)
    oben = round(dy * element.get("y", 50) / 100)
    return links, oben, weg


def streifen_fuer(quelle, element, hoehe):
    """Den gesamten Schwenk einmal pro Foto skalieren, anschließend nur verschieben."""
    daten = bahn(quelle.size, element, hoehe)
    if daten is None:
        return None
    x, y, weg = daten
    w, h = groesse_fuer(quelle.size, element, hoehe)
    effekt = element.get("effekt", "ausblenden")
    ziel_w, ziel_h = BREITE, hoehe
    if element.get("form") == "frei" and effekt != "dehnen":
        faktor = min(BREITE / w, hoehe / h)
        ziel_w = max(4, 4 * round(w * faktor / 4))
        ziel_h = max(1, round(h * faktor))
    fahrt = 2 * round(weg * ziel_w / w / 2)
    breite = ziel_w + fahrt
    box = (x, y, x + w + weg, y + h)
    # Vor dem Filtern ausschneiden, damit keine Farben außerhalb der Auswahl hineinragen.
    bild = quelle.crop(box)
    if bild.size != (breite, ziel_h):
        bild = bild.resize((breite, ziel_h), Image.Resampling.LANCZOS)
    if bild.mode != "RGB":
        bild = bild.convert("RGB")
    if effekt == "transparent" and element.get("form") == "frei":
        # Die Maske bleibt unabhängig von der horizontalen Fahrt.
        aus = Image.new("RGBA", (breite, hoehe))
        aus.paste(bild)
        start = round(ziel_h * 0.72)
        alpha = Image.new("L", (1, hoehe))
        alpha.paste(255, (0, 0, 1, start))
        if ziel_h > start:
            alpha.paste(Image.linear_gradient("L").transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                        .resize((1, ziel_h - start)), (0, start))
        aus.putalpha(alpha.resize(aus.size, Image.Resampling.NEAREST))
        return aus, ziel_w
    rest = hoehe - ziel_h
    if rest:
        aus = Image.new("RGB", (breite, hoehe))
        aus.paste(bild)
        if effekt == "spiegel":
            spiegel = bild.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            if rest > ziel_h:
                spiegel = spiegel.resize((breite, rest), Image.Resampling.BILINEAR)
            aus.paste(spiegel, (0, ziel_h))
        if effekt in ("ausblenden", "spiegel"):
            start = ziel_h if effekt == "spiegel" else round(ziel_h * 0.72)
            ende = hoehe if effekt == "spiegel" else ziel_h
            if ende > start:
                maske = Image.linear_gradient("L").resize((breite, ende - start))
                aus.paste((0, 0, 0), (0, start, breite, ende), maske)
        bild = aus
    return bild, ziel_w


def vorschau(quelle, element, hoehe, hintergrund=None):
    daten = streifen_fuer(quelle, element, hoehe)
    if daten is None:
        return None
    bild, w = daten
    x = bild.width - w if element.get("richtung") == "links" else 0
    aus = hintergrund.copy() if bild.mode == "RGBA" and hintergrund is not None else Image.new("RGB", (BREITE, hoehe))
    ausschnitt = bild.crop((x, 0, x + w, hoehe))
    aus.paste(ausschnitt, ((BREITE - w) // 2, 0), ausschnitt.getchannel("A") if bild.mode == "RGBA" else None)
    return aus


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
        self._breite = None
        self._alpha_basis = self._alpha_maske = None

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
                        daten = streifen_fuer(quelle, self.element, self.hoehe)
                    if daten:
                        if self._ende.is_set():
                            return
                        bild, breite = daten
                        del daten
                        alpha = None
                        if bild.mode == "RGBA":
                            a = np.asarray(bild.getchannel("A").crop((0, 0, 1, self.hoehe)), dtype=np.uint16).ravel()
                            a = (a * 256 + 127) // 255
                            alpha = np.concatenate((a, (a[::2] + a[1::2] + 1) // 2))
                            bild = bild.convert("RGB")
                        # Bei starkem Zoom und langem Weg kann der vorbereitete Streifen
                        # deutlich breiter als das Panorama sein. RGB-Arbeitsspeicher begrenzen.
                        if bild.width <= 7680:
                            streifen = nv12(bild).reshape(self.hoehe * 3 // 2, bild.width)
                        else:
                            streifen = np.empty((self.hoehe * 3 // 2, bild.width), np.uint8)
                            for x in range(0, bild.width, BREITE):
                                if self._ende.is_set():
                                    return
                                teil = bild.crop((x, 0, min(bild.width, x + BREITE), self.hoehe))
                                streifen[:, x:x + BREITE] = nv12(teil).reshape(-1, teil.width)
                                del teil
                        del bild
                        if self._ende.is_set():
                            return
                        self._streifen = (streifen, stand, breite, alpha)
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
        streifen, self.stand, breite, alpha = aktuell
        weg = streifen.shape[1] - breite
        self.bewegt = bool(weg)
        if alpha is None and not weg and breite == BREITE:
            return streifen.ravel()
        if self._aus is None or self._breite != breite:
            self._breite = breite
            self._aus = np.empty((self.hoehe * 3 // 2, BREITE), np.uint8)
            self._aus[:self.hoehe] = 16
            self._aus[self.hoehe:] = 128
            self._alpha_basis = self._alpha_maske = None
        x = position(time.monotonic() - self.seit, self.dauer, weg, self.links,
                     self.element.get("bewegung", "sanft") == "sanft")
        rand = (BREITE - breite) // 2
        ausschnitt = streifen[:, x:x + breite]
        ziel = self._aus[:, rand:rand + breite]
        if alpha is None:
            ziel[:] = ausschnitt
        else:
            basis = self.programm.nv12_aus(self.programm.szene.mitte(thema, "hintergrund"))
            hintergrund = basis.reshape(self._aus.shape)
            # Unveränderte Hintergrundflächen bleiben im Ausgabepuffer stehen.
            if self._alpha_basis is not basis or self._alpha_maske is not alpha:
                self._aus[:] = hintergrund
                self._alpha_basis, self._alpha_maske = basis, alpha
            voll = alpha == 256
            ziel[voll] = ausschnitt[voll]
            weich = (alpha > 0) & (alpha < 256)
            gewicht = alpha[weich, None]
            basis_teil = hintergrund[:, rand:rand + breite]
            ziel[weich] = ((ausschnitt[weich].astype(np.uint16) * gewicht +
                            basis_teil[weich].astype(np.uint16) * (256 - gewicht) + 128) >> 8).astype(np.uint8)
        return self._aus.ravel()

    def beenden(self):
        self._ende.set()
        self._aus = self._streifen = None
        self._alpha_basis = self._alpha_maske = None

    def warten(self, sekunden):
        if self._faden:
            self._faden.join(sekunden)
