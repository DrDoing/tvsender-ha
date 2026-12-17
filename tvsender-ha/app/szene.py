"""Die Bausteine des Live-Bilds: Balken oben und unten, Mittelfeld, Hintergrund des Themas.

  Standardaufteilung mit pro Thema einstellbaren Höhen:
  0-300     Balken oben: Uhr (Stunden und Minuten) und Datum links, Werte rechts
  300-1860  Mittelfeld: Kamerabild, Hintergrund oder Video (mischer.py setzt es zusammen)
  1860-2160 Balken unten: weitere Werte

Die Balken sind undurchsichtig fertig gerechnet (Hintergrund + Abdunklung + Text), damit
mischer.py das ganze Bild ohne Transparenz zusammensetzen kann; dazu gibt es die Balken
"leer" (nur Hintergrund) fuer das Vollbild und die Ueberblendung dorthin. Gezeichnet wird
nur, wenn sich Minute, Werte, Kamerabild oder Thema aendern. Die Uhr zeigt keine Sekunden:
der Fernseher spielt den HLS-Strom etwa 14 s verspaetet ab. Zeichenweise und Schriften wie in
liview/app/live.py, die Balken sind niedriger (300 statt 540 px).
"""

import ctypes
import gc
import logging
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .gpu import BREITE, HOEHE

log = logging.getLogger("tv_sender.szene")

GROESSE = (BREITE, HOEHE)
BALKEN = 300
MITTE = (BALKEN, HOEHE - BALKEN)
RAND = 110
BALKEN_FARBE = (0, 0, 0, 150)
WEISS, GRAU = (255, 255, 255), (205, 205, 205)
WOCHENTAGE = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
          "Oktober", "November", "Dezember")
SCHRIFTEN = {
    False: ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf"),
    True: ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"),
}
_schriften: dict = {}


def schrift(groesse: int, fett: bool = False) -> ImageFont.FreeTypeFont:
    schluessel = (groesse, fett)
    if schluessel not in _schriften:
        for name in SCHRIFTEN[fett]:
            try:
                _schriften[schluessel] = ImageFont.truetype(name, groesse)
                break
            except OSError:
                continue
        else:
            _schriften[schluessel] = ImageFont.load_default(groesse)
    return _schriften[schluessel]


def speicher_freigeben() -> None:
    """Freigegebene Bilder (je 25 MB) wirklich an das System zurueckgeben (glibc behaelt sie sonst)."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass  # nicht unter glibc (lokaler Test)


def cover(bild: Image.Image, groesse: tuple[int, int], lage: float = 0.5) -> Image.Image:
    """Auf groesse zuschneiden und skalieren, ohne Raender (wie CSS object-fit: cover).

    lage (0..1) legt den Ausschnitt auf der beschnittenen Achse fest: 0 links bzw.
    oben, 0.5 mittig, 1 rechts bzw. unten.
    """
    if bild.size == tuple(groesse):
        return bild
    faktor = max(groesse[0] / bild.width, groesse[1] / bild.height)
    breite, hoehe = max(groesse[0], round(bild.width * faktor)), max(groesse[1], round(bild.height * faktor))
    bild = bild.resize((breite, hoehe), Image.Resampling.LANCZOS)
    links, oben = round((breite - groesse[0]) * lage), round((hoehe - groesse[1]) * lage)
    return bild.crop((links, oben, links + groesse[0], oben + groesse[1]))


def _mtime(pfad: Path | None) -> float | None:
    try:
        return pfad.stat().st_mtime if pfad else None
    except OSError:
        return None


class Szene:
    def __init__(self, liview: Path):
        # liview-ha: latest-any.jpg = neuestes Bild (nachts grau), latest.jpg = letztes Farbbild (aeltere Versionen nur dieses)
        self.kamera_pfade = (liview / "latest-any.jpg", liview / "latest.jpg")
        self._hintergrund_schluessel = None
        self._hintergrund: Image.Image | None = None
        self._kamera_schluessel = None
        self._kamera: Image.Image | None = None
        self._cache: dict[str, tuple] = {}
        self.layout(BALKEN, BALKEN)

    def layout(self, oben, unten):
        self.oben, self.unten = oben, unten
        self.mh = HOEHE - oben - unten
        self._cache.clear()
        self._kamera_schluessel = self._kamera = None

    @staticmethod
    def kamerainfo(stand):
        return "Kamerabild von " + datetime.fromtimestamp(stand).strftime("%H:%M:%S") if stand else ""

    # --- Bausteine fuer mischer.py -------------------------------------------
    # Jede Funktion liefert (schluessel, Bild); gleicher Schluessel = gleiches Bild, nicht neu umrechnen.

    def balken(self, jetzt: datetime, thema: dict, werte, info="") -> tuple:
        """Beide Balken als zusammenhängendes Bild."""
        oben = tuple((name, werte.text(e)) for name, e in thema.get("oben", []))
        unten = tuple((name, werte.text(e)) for name, e in thema.get("unten", []))
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        schluessel = ("balken", self._hintergrund_schluessel, jetzt.strftime("%Y-%m-%d %H:%M"), oben, unten, info)
        return self._merken("balken", schluessel, lambda: self._balken_zeichnen(jetzt, oben, unten, info))

    def balken_leer(self, thema: dict) -> tuple:
        """Die Balkenflaechen nur mit dem Hintergrund (Vollbild)."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        schluessel = ("leer", self._hintergrund_schluessel)
        return self._merken("leer", schluessel, self._balken_aus)

    def mitte(self, thema: dict, art: str) -> tuple:
        """Mittelfeld in voller Breite: "hintergrund" oder "kamera" (Kamerabild mittig auf dem Hintergrund)."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        if art == "kamera":
            self._kamera_laden()
            schluessel = ("kamera", self._hintergrund_schluessel, self._kamera_schluessel)
            return self._merken("kamera", schluessel, self._kamera_zeichnen)
        schluessel = ("hintergrund", self._hintergrund_schluessel)
        return self._merken("hintergrund", schluessel,
                            lambda: self._hintergrund.crop((0, self.oben, BREITE, HOEHE - self.unten)))

    def hintergrund(self, thema: dict) -> Image.Image:
        """Der Hintergrund des Themas (3840x2160, RGB); nicht veraendern, sondern kopieren."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        return self._hintergrund

    def zeichnen(self, jetzt: datetime, thema: dict, werte, art: str = "kamera") -> Image.Image:
        """Ganzes Bild (fuer die Vorschau der Verwaltung)."""
        bild = Image.new("RGB", GROESSE)
        self.layout(thema.get("hoehe_oben", BALKEN), thema.get("hoehe_unten", BALKEN))
        stand = None
        mitte = None
        element = (thema.get("ablauf") or [{"typ": "kamera"}])[0]
        if art == "kamera" and element["typ"] == "kamera" and element.get("ansicht") != "panorama":
            from .kamera import bahn
            pfad, stand = self.kameradatei()
            if stand is not None:
                try:
                    with Image.open(pfad) as quelle:
                        daten = bahn(quelle.size, element, self.mh)
                        if daten:
                            x, y, weg = daten
                            if element.get("richtung") == "links":
                                x += weg
                            mitte = quelle.crop((x, y, x + BREITE, y + self.mh))
                except OSError:
                    pass
        if mitte is None:
            _, mitte = self.mitte(thema, art)
        bild.paste(mitte, (0, self.oben))
        if self.oben + self.unten:
            info = self.kamerainfo(stand or self._kamera_schluessel) if element["typ"] == "kamera" else ""
            if thema.get("balken", True):
                _, balken = self.balken(jetzt, thema, werte, info)
            else:
                _, balken = self.balken_leer(thema)
            bild.paste(balken.crop((0, 0, BREITE, self.oben)), (0, 0))
            bild.paste(balken.crop((0, self.oben, BREITE, self.oben + self.unten)), (0, HOEHE - self.unten))
        return bild

    def _merken(self, fach: str, schluessel, erzeugen) -> tuple:
        alt = self._cache.get(fach)
        if alt and alt[0] == schluessel:
            return alt
        self._cache.pop(fach, None)  # das alte Bild vor dem neuen freigeben
        neu = (schluessel, erzeugen())
        self._cache[fach] = neu
        speicher_freigeben()
        return neu

    # --- Laden ---------------------------------------------------------------

    def _hintergrund_laden(self, pfad: Path | None) -> None:
        schluessel = (pfad, _mtime(pfad))
        if schluessel == self._hintergrund_schluessel and self._hintergrund is not None:
            return
        self._hintergrund_schluessel = schluessel
        bild = None
        if pfad:
            try:
                with Image.open(pfad) as quelle:
                    bild = cover(quelle.convert("RGB"), GROESSE)
                log.info("Live: Hintergrund %s", pfad)
            except OSError as fehler:
                log.warning("Live: Hintergrund %s nicht lesbar: %s", pfad, fehler)
        if bild is None:  # ruhiger dunkler Verlauf statt eines Fotos
            bild = Image.linear_gradient("L").resize(GROESSE).point(lambda v: 18 + v // 10).convert("RGB")
        self._hintergrund = bild

    def kameradatei(self):
        return max(((p, _mtime(p)) for p in self.kamera_pfade), key=lambda e: e[1] or 0.0)

    def _kamera_laden(self) -> None:
        # Das neuere der beiden Bilder; ohne latest-any.jpg (liview-ha alt) bleibt es beim Farbbild.
        pfad, stand = self.kameradatei()
        if stand == self._kamera_schluessel:
            return
        self._kamera_schluessel = stand
        if stand is None:
            self._kamera = None
            return
        try:
            with Image.open(pfad) as quelle:
                quelle.draft("RGB", (quelle.width // 2, quelle.height // 2))  # JPEG gleich halb gross dekodieren
                bild = quelle.convert("RGB")
        except OSError as fehler:
            log.warning("Live: Kamerabild nicht lesbar: %s", fehler)
            return
        hoehe = min(self.mh, round(bild.height * BREITE / bild.width))
        self._kamera = bild.resize((BREITE, hoehe), Image.Resampling.LANCZOS)

    # --- Zeichnen ------------------------------------------------------------

    def _kamera_zeichnen(self) -> Image.Image:
        mitte = self._hintergrund.crop((0, self.oben, BREITE, HOEHE - self.unten))
        if self._kamera is not None:
            mitte.paste(self._kamera, (0, (mitte.height - self._kamera.height) // 2))
        return mitte

    def _balken_aus(self):
        bild = Image.new("RGB", (BREITE, self.oben + self.unten))
        bild.paste(self._hintergrund.crop((0, 0, BREITE, self.oben)), (0, 0))
        bild.paste(self._hintergrund.crop((0, HOEHE - self.unten, BREITE, HOEHE)), (0, self.oben))
        return bild

    def _balken_zeichnen(self, jetzt, oben, unten, info):
        bild = self._balken_aus()
        bild = Image.alpha_composite(bild.convert("RGBA"), Image.new("RGBA", bild.size, BALKEN_FARBE)).convert("RGB")
        d = ImageDraw.Draw(bild)

        def text(x, y, inhalt, px, platz, anker="mm", fett=False, farbe=GRAU):
            font = schrift(max(1, round(px)), fett)
            breite = d.textlength(inhalt, font=font)
            if breite > platz:
                font = schrift(max(1, int(px * platz / breite)), fett)
            d.text((x, y), inhalt, font=font, fill=farbe, anchor=anker)

        if self.oben:
            f = min(1, self.oben / 300)
            y = self.oben / 2
            text(RAND, y + 35*f, jetzt.strftime("%H:%M"), 170*f, 980, "ls", True, WEISS)
            datum = f"{WOCHENTAGE[jetzt.weekday()]}, {jetzt.day}. {MONATE[jetzt.month - 1]} {jetzt.year}"
            text(RAND, y + 120*f, datum, 62*f, 1060, "ls")
            text(BREITE // 2, y, info, 78*f, 1360, "mm", True, WEISS)
            for i, (name, wert) in enumerate(oben[:2]):
                pos = y + (i - (min(len(oben), 2) - 1) / 2) * 115*f
                breite = min(600, d.textlength(wert, font=schrift(max(1, round(96*f)), True)))
                text(BREITE - RAND, pos, wert, 96*f, 600, "rm", True, WEISS)
                text(BREITE - RAND - breite - 45, pos, name, 64*f, 1010 - breite, "rm")
        if self.unten and unten:
            f = min(1, self.unten / 300)
            y = self.oben + self.unten / 2
            feld = (BREITE - 2 * RAND) / len(unten)
            for i, (name, wert) in enumerate(unten):
                x = RAND + feld * (i + 0.5)
                text(x, y - 48*f, name, 56*f, feld - 24)
                text(x, y + 45*f, wert, 96*f, feld - 24, "mm", True, WEISS)
        return bild
