"""Bilderkalender (z. B. Adventskalender) aus einem Ordner unter /media.

  <ordner>/kalender/   Kalenderbilder, gleich gross und deckungsgleich: die Zahl am Ende des
                       Namens ist die Stufe (...-00 = alle Tuerchen zu, ...-05 = Tuerchen 1-5 offen);
                       ein Bild mit "start" im Namen ist das Startbild (optional, z. B. ohne Tuerchen)
  <ordner>/01 ... /24  Fotos (jpg, png, webp) und kurze Clips (mov, mp4) des Tages, nach Dateiname;
                       ein Video, dessen Name mit "tagesvideo" beginnt, ist das Video des Tages (nur an
                       diesem Tag, nicht unter den Fotos und nicht im Rueckblick)

Wo sich ein Tuerchen befindet, ergibt sich aus dem Unterschied zwischen Stufe n-1 und n; das Ergebnis
wird unter /data zwischengespeichert. Der Tag ergibt sich aus dem Datum und dem ersten Tag ("12-01").
"""

import json
import logging
import re
import random
import threading
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

log = logging.getLogger("tv_sender.kalender")

BILDER = (".jpg", ".jpeg", ".png", ".webp")
TAGESVIDEO = "tagesvideo"
CLIPS = (".mov", ".mp4", ".m4v")
STUFE = re.compile(r"(\d+)\D*$")
ORDNER = re.compile(r"^[\w][\w .-]{0,79}(/[\w][\w .-]{0,79}){0,3}$")
ERSTER_TAG = re.compile(r"^(\d\d)-(\d\d)$")
# Erkennung auf verkleinerten Graustufen: Schwelle, Rauschfilter
TUER_VERKLEINERN = 4
TUER_SCHWELLE = 40

_sperre = threading.Lock()


def ordner_gueltig(ordner: str) -> bool:
    return bool(ORDNER.match(ordner or "")) and ".." not in ordner


def erster_tag_gueltig(text: str) -> bool:
    treffer = ERSTER_TAG.match(text or "")
    if not treffer:
        return False
    try:
        date(2000, int(treffer[1]), int(treffer[2]))
    except ValueError:
        return False
    return True


class Kalender:
    def __init__(self, wurzel: Path, ordner: str, zwischenspeicher: Path):
        self.ordner = wurzel / ordner
        self._zwischenspeicher = zwischenspeicher
        self._stufen: dict[int, Path] | None = None
        self._start: Path | None = None

    # --- Kalenderbilder ----------------------------------------------------

    def _lesen(self) -> None:
        if self._stufen is not None:
            return
        self._stufen, self._start = {}, None
        try:
            dateien = sorted(p for p in (self.ordner / "kalender").iterdir() if p.suffix.lower() in BILDER)
        except OSError as fehler:
            log.warning("Kalender %s nicht lesbar: %s", self.ordner, fehler)
            return
        for datei in dateien:
            if "start" in datei.stem.lower():
                self._start = self._start or datei
                continue
            treffer = STUFE.search(datei.stem)
            if treffer:
                self._stufen.setdefault(int(treffer[1]), datei)

    def stufen(self) -> dict[int, Path]:
        self._lesen()
        return dict(self._stufen)

    def start(self) -> Path | None:
        self._lesen()
        return self._start

    def letzte_stufe(self) -> int:
        return max(self.stufen(), default=0)

    def tag(self, heute: date, erster_tag: str = "12-01") -> int:
        """Stufe fuer heute: 0 vor dem ersten Tag, sonst Tag 1, 2, ... bis zur letzten Stufe."""
        return min(self.letzte_stufe(), self.laufender_tag(heute, erster_tag))

    @staticmethod
    def laufender_tag(heute: date, erster_tag: str) -> int:
        """Tatsächlicher Tag, auch wenn die letzte Tür bereits offen ist."""
        monat, tag = (int(x) for x in ERSTER_TAG.match(erster_tag).groups())
        beginn = date(heute.year, monat, tag)
        if (beginn - heute).days > 183:  # Januar: der Kalender vom vergangenen Dezember
            beginn = date(heute.year - 1, monat, tag)
        return max(0, (heute - beginn).days + 1)

    # --- Tuerchen ----------------------------------------------------------

    def tuer(self, n: int) -> tuple[int, int, int, int] | None:
        """Rahmen (x0, y0, x1, y1) des Tuerchens n in Bildpunkten der Kalenderbilder, None ohne Unterschied."""
        stufen = self.stufen()
        if n < 1 or n not in stufen or n - 1 not in stufen:
            return None
        a, b = stufen[n - 1], stufen[n]
        try:
            schluessel = f"{a}|{a.stat().st_mtime:.0f}|{b}|{b.stat().st_mtime:.0f}"
        except OSError:
            return None
        with _sperre:
            speicher = self._speicher_lesen()
            if schluessel in speicher:
                wert = speicher[schluessel]
                return tuple(wert) if wert else None
        rahmen = _unterschied(a, b)
        with _sperre:
            speicher = self._speicher_lesen()
            speicher[schluessel] = list(rahmen) if rahmen else None
            self._speicher_schreiben(speicher)
        log.info("Kalender %s: Tuerchen %d bei %s", self.ordner.name, n, rahmen)
        return rahmen

    def _speicher_lesen(self) -> dict:
        try:
            return json.loads(self._zwischenspeicher.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _speicher_schreiben(self, daten: dict) -> None:
        tmp = self._zwischenspeicher.with_suffix(".tmp")
        try:
            self._zwischenspeicher.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(daten, indent=1), encoding="utf-8")
            tmp.replace(self._zwischenspeicher)
        except OSError as fehler:
            log.warning("Tuerchen nicht gespeichert: %s", fehler)

    # --- Fotos -------------------------------------------------------------

    def fotos(self, tage: list[int]) -> list[Path]:
        """Fotos und Clips der Tage, je Tag nach Dateiname; Ordner "05" oder "5"; ohne Tagesvideo."""
        liste = []
        for tag in tage:
            liste += [p for p in self._tagesdateien(tag) if not p.name.lower().startswith(TAGESVIDEO)]
        return liste

    def tagesvideo(self, tag: int) -> Path | None:
        """Das Video des Tages (Name beginnt mit "tagesvideo"), None ohne."""
        return next((p for p in self._tagesdateien(tag)
                     if p.name.lower().startswith(TAGESVIDEO) and p.suffix.lower() in CLIPS), None)

    def _tagesdateien(self, tag: int) -> list[Path]:
        for name in (f"{tag:02d}", str(tag)):
            ordner = self.ordner / name
            if ordner.is_dir():
                try:
                    return sorted((p for p in ordner.iterdir() if p.is_file() and p.suffix.lower() in BILDER + CLIPS),
                                  key=lambda p: p.name.lower())
                except OSError as fehler:
                    log.warning("Fotos %s nicht lesbar: %s", ordner, fehler)
                    return []
        return []


def _unterschied(a: Path, b: Path) -> tuple[int, int, int, int] | None:
    try:
        with Image.open(a) as bild_a, Image.open(b) as bild_b:
            if bild_a.size != bild_b.size:
                log.warning("Kalenderbilder %s und %s sind verschieden gross", a.name, b.name)
                return None
            k = TUER_VERKLEINERN
            grau_a = np.asarray(bild_a.convert("L").reduce(k), np.int16)
            grau_b = np.asarray(bild_b.convert("L").reduce(k), np.int16)
    except OSError as fehler:
        log.warning("Kalenderbilder nicht lesbar: %s", fehler)
        return None
    maske = Image.fromarray(((np.abs(grau_b - grau_a) > TUER_SCHWELLE) * 255).astype(np.uint8))
    ys, xs = np.nonzero(np.asarray(maske.filter(ImageFilter.MedianFilter(5))))
    if len(xs) < 50:
        return None
    x0, x1 = np.percentile(xs, [1, 99])
    y0, y1 = np.percentile(ys, [1, 99])
    return int(x0 * k), int(y0 * k), int(x1 * k), int(y1 * k)


def rueckblickzeit(heute: date) -> bool:
    return heute.month != 12 or heute.day >= 25


def vorschautag(kalender, heute, erster, modus):
    if modus == "rueckblick" and rueckblickzeit(heute) and 24 in kalender.stufen():
        return 24
    return kalender.tag(heute, erster)


def weihnachtsablauf(ablauf, heute, vorrat):
    """Ersetzt je Ordner alle Kalenderblöcke durch eine gemeinsame Runde."""
    if not rueckblickzeit(heute):
        vorrat.clear()
        return ablauf
    gruppen = {}
    for e in ablauf:
        if e.get("typ") == "kalender" and e.get("weihnachten") == "rueckblick":
            gruppen.setdefault(e["ordner"], e)
    if not gruppen:
        return ablauf
    from . import config
    ersatz = {}
    for ordner, eintrag in gruppen.items():
        kal = Kalender(config.MEDIEN, ordner, config.DATEN / "kalender_tueren.json")
        stufen = kal.stufen()
        letzter = 24
        erster = eintrag.get("erster_tag", "12-01")
        if letzter not in stufen:
            continue
        kandidaten = {t for t in stufen if 0 < t < letzter and t - 1 in stufen
                      and (kal.fotos([t]) or kal.tagesvideo(t))}
        rest = vorrat.setdefault(ordner, [])
        rest[:] = [t for t in rest if t in kandidaten]
        tage = [letzter]
        for _ in range(min(len(kandidaten), eintrag.get("zufallstage", 4))):
            if not rest:
                # Bereits in dieser Runde gezeigte Tage erst später erneut ziehen.
                rest.extend(random.sample(sorted(kandidaten), len(kandidaten)))
                rest.sort(key=lambda t: t not in tage)
            tage.append(rest.pop())

        def vorlage(typ):
            return next((e for e in ablauf if e.get("ordner") == ordner and e["typ"] == typ),
                        {"typ": typ, "ordner": ordner})
        fotos = dict(vorlage("fotos"), tage="heute", clip_ton="aus")
        ersatz[ordner] = [dict(e, spieltag=t, erster_tag=erster) for t in tage
                          for e in (eintrag, fotos, vorlage("tagesvideo"))]
    neu = []
    for e in ablauf:
        if e.get("typ") in ("kalender", "fotos", "tagesvideo") and e.get("ordner") in ersatz:
            neu.extend(ersatz[e["ordner"]])
            ersatz[e["ordner"]] = []
        else:
            neu.append(e)
    return neu
