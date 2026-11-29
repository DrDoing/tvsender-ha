"""Das Bild des Live-Kanals: Hintergrund des Themas, Mittelfeld, Balken oben und unten.

  0-300     Balken oben: Uhr mit Sekunden und Datum links, Werte rechts
  300-1860  Mittelfeld: neuestes Kamerabild von liview (3840x1080) mittig
  1860-2160 Balken unten: weitere Werte, rechts der Stand des Kamerabilds

Gezeichnet wird einmal pro Sekunde, und auch dann nur die Uhr: alles andere
steckt in einer Grundebene, die nur bei neuem Kamerabild, neuem Datum, neuen
Werten oder anderem Thema neu entsteht. Zeichenweise und Schriften wie in
liview/app/live.py, die Balken sind niedriger (300 statt 540 px).
"""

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
        self.kamera_pfad = liview / "latest.jpg"
        self._hintergrund_schluessel = None
        self._hintergrund: Image.Image | None = None
        self._kamera_schluessel = None
        self._kamera: Image.Image | None = None
        self._basis_schluessel = None
        self._basis: Image.Image | None = None
        self._rahmen: Image.Image | None = None
        uhr_breite = round(ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength("00:00:00", font=schrift(170, True)))
        self._uhr_feld = (RAND - 10, 20, RAND + uhr_breite + 20, 205)

    def bild(self, jetzt: datetime, thema: dict, werte) -> bytes:
        """RGB-Bytes fuer diese Sekunde; werte.text(entitaet) liefert den Text eines Werts."""
        return self.zeichnen(jetzt, thema, werte).tobytes()

    def zeichnen(self, jetzt: datetime, thema: dict, werte) -> Image.Image:
        """Das Bild dieser Sekunde (wird beim naechsten Aufruf weiterbenutzt, also nicht aufheben)."""
        oben = [(name, werte.text(e)) for name, e in thema.get("oben", [])]
        unten = [(name, werte.text(e)) for name, e in thema.get("unten", [])]
        self._hintergrund_laden(thema.get("hintergrund_pfad"))
        self._kamera_laden()
        schluessel = (self._hintergrund_schluessel, self._kamera_schluessel, jetzt.date(), tuple(oben), tuple(unten))
        if schluessel != self._basis_schluessel or self._basis is None:
            self._basis = self._basis_zeichnen(jetzt, oben, unten)
            self._basis_schluessel = schluessel
            self._rahmen = self._basis.copy()
        # Nur das Feld der Uhr erneuern
        self._rahmen.paste(self._basis.crop(self._uhr_feld), self._uhr_feld[:2])
        ImageDraw.Draw(self._rahmen).text((RAND, 185), jetzt.strftime("%H:%M:%S"),
                                          font=schrift(170, True), fill=WEISS, anchor="ls")
        return self._rahmen

    # --- Bausteine -------------------------------------------------------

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

    def _kamera_laden(self) -> None:
        stand = _mtime(self.kamera_pfad)
        if stand == self._kamera_schluessel:
            return
        self._kamera_schluessel = stand
        if stand is None:
            self._kamera = None
            return
        try:
            with Image.open(self.kamera_pfad) as quelle:
                quelle.draft("RGB", (quelle.width // 2, quelle.height // 2))  # JPEG gleich halb gross dekodieren
                bild = quelle.convert("RGB")
        except OSError as fehler:
            log.warning("Live: Kamerabild nicht lesbar: %s", fehler)
            return
        hoehe = min(MITTE[1] - MITTE[0], round(bild.height * BREITE / bild.width))
        self._kamera = bild.resize((BREITE, hoehe), Image.Resampling.LANCZOS)

    def _basis_zeichnen(self, jetzt: datetime, oben: list, unten: list) -> Image.Image:
        bild = self._hintergrund.copy()
        if self._kamera is not None:
            bild.paste(self._kamera, (0, MITTE[0] + (MITTE[1] - MITTE[0] - self._kamera.height) // 2))
        schatten = Image.new("RGBA", GROESSE, (0, 0, 0, 0))
        zeichner = ImageDraw.Draw(schatten)
        zeichner.rectangle((0, 0, BREITE, BALKEN), fill=BALKEN_FARBE)
        zeichner.rectangle((0, HOEHE - BALKEN, BREITE, HOEHE), fill=BALKEN_FARBE)
        bild = Image.alpha_composite(bild.convert("RGBA"), schatten).convert("RGB")
        d = ImageDraw.Draw(bild)

        # Oben links unter der Uhr das Datum, oben rechts bis zu zwei Werte untereinander
        d.text((RAND, 270), f"{WOCHENTAGE[jetzt.weekday()]}, {jetzt.day}. {MONATE[jetzt.month - 1]} {jetzt.year}",
               font=schrift(62), fill=GRAU, anchor="ls")
        zeile = 115
        start = BALKEN // 2 - (min(len(oben), 2) - 1) * zeile // 2
        for i, (name, wert) in enumerate(oben[:2]):
            y = start + i * zeile
            d.text((BREITE - RAND, y), wert, font=schrift(96, True), fill=WEISS, anchor="rm")
            breite = d.textlength(wert, font=schrift(96, True))
            d.text((BREITE - RAND - breite - 45, y), name, font=schrift(64), fill=GRAU, anchor="rm")

        # Unten die weiteren Werte nebeneinander, rechts der Stand des Kamerabilds
        mitte_y = HOEHE - BALKEN // 2
        if unten:
            feld = (BREITE - 2 * RAND) / len(unten)
            for i, (name, wert) in enumerate(unten):
                x = RAND + feld * (i + 0.5)
                d.text((x, mitte_y - 48), name, font=schrift(56), fill=GRAU, anchor="mm")
                d.text((x, mitte_y + 45), wert, font=schrift(96, True), fill=WEISS, anchor="mm")
        if self._kamera_schluessel:
            stand = datetime.fromtimestamp(self._kamera_schluessel).strftime("%H:%M")
            d.text((BREITE - RAND, HOEHE - 30), f"Kamerabild {stand}", font=schrift(40), fill=GRAU, anchor="rs")
        return bild
