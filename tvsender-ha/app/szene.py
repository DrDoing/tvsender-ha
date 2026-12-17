"""Die Bausteine des Live-Bilds: Balken oben und unten, Mittelfeld, Hintergrund des Themas.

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

    # --- Bausteine fuer mischer.py -------------------------------------------
    # Jede Funktion liefert (schluessel, Bild); gleicher Schluessel = gleiches Bild, nicht neu umrechnen.

    def balken(self, jetzt: datetime, thema: dict, werte) -> tuple:
        """Balken oben und unten fertig (3840x600: 0-300 oben, 300-600 unten)."""
        oben = tuple((name, werte.text(e)) for name, e in thema.get("oben", []))
        unten = tuple((name, werte.text(e)) for name, e in thema.get("unten", []))
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        schluessel = ("balken", self._hintergrund_schluessel, jetzt.strftime("%Y-%m-%d %H:%M"), oben, unten)
        return self._merken("balken", schluessel, lambda: self._balken_zeichnen(jetzt, oben, unten))

    def balken_leer(self, thema: dict) -> tuple:
        """Die Balkenflaechen nur mit dem Hintergrund (Vollbild)."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        schluessel = ("leer", self._hintergrund_schluessel)
        return self._merken("leer", schluessel, lambda: _balken_aus(self._hintergrund))

    def mitte(self, thema: dict, art: str) -> tuple:
        """Mittelfeld 3840x1560: "hintergrund" oder "kamera" (Kamerabild mittig auf dem Hintergrund)."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        if art == "kamera":
            self._kamera_laden()
            schluessel = ("kamera", self._hintergrund_schluessel, self._kamera_schluessel)
            return self._merken("kamera", schluessel, self._kamera_zeichnen)
        schluessel = ("hintergrund", self._hintergrund_schluessel)
        return self._merken("hintergrund", schluessel,
                            lambda: self._hintergrund.crop((0, MITTE[0], BREITE, MITTE[1])))

    def mitte_video(self, thema: dict, zeilen: tuple, frei_ab: int) -> tuple:
        """Hintergrund-Mittelfeld fuer ein Video; `zeilen` (z. B. Serie, Datum) rechts unten im Rand ab x=`frei_ab`."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        schluessel = ("video", self._hintergrund_schluessel, zeilen, frei_ab)
        return self._merken("video", schluessel, lambda: self._video_rand_zeichnen(zeilen, frei_ab))

    def hintergrund(self, thema: dict) -> Image.Image:
        """Der Hintergrund des Themas (3840x2160, RGB); nicht veraendern, sondern kopieren."""
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        return self._hintergrund

    def zeichnen(self, jetzt: datetime, thema: dict, werte, art: str = "kamera") -> Image.Image:
        """Ganzes Bild (fuer die Vorschau der Verwaltung)."""
        bild = Image.new("RGB", GROESSE)
        _, balken = self.balken(jetzt, thema, werte)
        mitte = None
        element = (thema.get("ablauf") or [{"typ": "kamera"}])[0]
        if art == "kamera" and element["typ"] == "kamera" and element.get("ansicht") != "panorama":
            from .kamera import bahn
            pfad, stand = self.kameradatei()
            if stand is not None:
                try:
                    with Image.open(pfad) as quelle:
                        daten = bahn(quelle.size, element)
                        if daten:
                            x, y, weg = daten
                            if element.get("richtung") == "links":
                                x += weg
                            mitte = quelle.crop((x, y, x + BREITE, y + MITTE[1] - MITTE[0]))
                except OSError:
                    pass
        if mitte is None:
            _, mitte = self.mitte(thema, art)
        bild.paste(balken.crop((0, 0, BREITE, BALKEN)), (0, 0))
        bild.paste(mitte, (0, MITTE[0]))
        bild.paste(balken.crop((0, BALKEN, BREITE, 2 * BALKEN)), (0, MITTE[1]))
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
        hoehe = min(MITTE[1] - MITTE[0], round(bild.height * BREITE / bild.width))
        self._kamera = bild.resize((BREITE, hoehe), Image.Resampling.LANCZOS)

    # --- Zeichnen ------------------------------------------------------------

    def _kamera_zeichnen(self) -> Image.Image:
        mitte = self._hintergrund.crop((0, MITTE[0], BREITE, MITTE[1]))
        if self._kamera is not None:
            mitte.paste(self._kamera, (0, (mitte.height - self._kamera.height) // 2))
        if self._kamera_schluessel:  # rechts unten, mit Kontur auch auf hellem Bild lesbar
            stand = datetime.fromtimestamp(self._kamera_schluessel).strftime("%H:%M")
            ImageDraw.Draw(mitte).text((BREITE - RAND, mitte.height - 24), f"Kamerabild {stand}", font=schrift(40),
                                       fill=GRAU, anchor="rs", stroke_width=3, stroke_fill=(0, 0, 0))
        return mitte

    def _video_rand_zeichnen(self, zeilen: tuple, frei_ab: int) -> Image.Image:
        mitte = self._hintergrund.crop((0, MITTE[0], BREITE, MITTE[1]))
        d = ImageDraw.Draw(mitte)
        platz = BREITE - RAND - frei_ab - 30  # rechtsbuendig wie beim Kamerabild, mit Abstand zum Video
        groesse = 40
        while groesse > 24 and max(d.textlength(z, font=schrift(groesse)) for z in zeilen) > platz:
            groesse -= 2
        y = mitte.height - 24
        for zeile in reversed(zeilen):  # von unten nach oben
            d.text((BREITE - RAND, y), zeile, font=schrift(groesse), fill=GRAU, anchor="rs",
                   stroke_width=3, stroke_fill=(0, 0, 0))
            y -= round(groesse * 1.3)
        return mitte

    def _balken_zeichnen(self, jetzt: datetime, oben: tuple, unten: tuple) -> Image.Image:
        bild = _balken_aus(self._hintergrund)
        schatten = Image.new("RGBA", bild.size, BALKEN_FARBE)
        bild = Image.alpha_composite(bild.convert("RGBA"), schatten).convert("RGB")
        d = ImageDraw.Draw(bild)
        # Oben links die Uhr, darunter das Datum, oben rechts bis zu zwei Werte untereinander
        d.text((RAND, 185), jetzt.strftime("%H:%M"), font=schrift(170, True), fill=WEISS, anchor="ls")
        d.text((RAND, 270), f"{WOCHENTAGE[jetzt.weekday()]}, {jetzt.day}. {MONATE[jetzt.month - 1]} {jetzt.year}",
               font=schrift(62), fill=GRAU, anchor="ls")
        zeile = 115
        start = BALKEN // 2 - (min(len(oben), 2) - 1) * zeile // 2
        for i, (name, wert) in enumerate(oben[:2]):
            y = start + i * zeile
            d.text((BREITE - RAND, y), wert, font=schrift(96, True), fill=WEISS, anchor="rm")
            breite = d.textlength(wert, font=schrift(96, True))
            d.text((BREITE - RAND - breite - 45, y), name, font=schrift(64), fill=GRAU, anchor="rm")
        # Unten (zweite Haelfte des Bilds) die weiteren Werte nebeneinander
        mitte_y = BALKEN + BALKEN // 2
        if unten:
            feld = (BREITE - 2 * RAND) / len(unten)
            for i, (name, wert) in enumerate(unten):
                x = RAND + feld * (i + 0.5)
                d.text((x, mitte_y - 48), name, font=schrift(56), fill=GRAU, anchor="mm")
                d.text((x, mitte_y + 45), wert, font=schrift(96, True), fill=WEISS, anchor="mm")
        return bild


def _balken_aus(hintergrund: Image.Image) -> Image.Image:
    """Oberen und unteren Streifen des Hintergrunds zu einem Bild 3840x600 zusammenlegen."""
    bild = Image.new("RGB", (BREITE, 2 * BALKEN))
    bild.paste(hintergrund.crop((0, 0, BREITE, BALKEN)), (0, 0))
    bild.paste(hintergrund.crop((0, HOEHE - BALKEN, BREITE, HOEHE)), (0, BALKEN))
    return bild
