"""Abschnitte, die das ganze Bild fuellen: Bilderkalender, Fotos und Clips (fuer mischer.Programm).

KalenderAbschnitt: Startbild (falls vorhanden) -> Kalender des Vortags -> Fahrt auf das Tuerchen des Tages ->
das Tuerchen oeffnet sich (Ueberblendung auf den Kalender von heute) -> kurz stehen. Vor dem ersten Tag
bleibt der Kalender zu, ohne erkennbares Tuerchen wird nur ueberblendet.
FotoAbschnitt: ein Foto ganz auf dem (abgedunkelten) Hintergrund des Themas; direkt nach dem Kalender
waechst es aus dem Tuerchen. ClipAbschnitt: ein kurzes Video ebenso; sein Ton wird ueber radio.einspielen()
dazugemischt (das Radio wird so lange leiser). HintergrundAbschnitt: nur der Hintergrund (Pause beim Tageswechsel).

Alle bereiten ihre Bilder in einem eigenen Faden vor (vorbereiten()); mischer.Programm ruft das fuer den
naechsten Abschnitt schon auf, waehrend der vorige laeuft. Fahrten und Zoom rechnen auf den Ebenen des
nv12-Bilds (Pillow, Y in voller, U und V in halber Groesse), nicht auf RGB.
"""

import json
import logging
import math
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageOps

from . import gpu, quelle, radio
from .kalender import BILDER, CLIPS, Kalender  # noqa: F401 - CLIPS nutzt mischer.py
from .mischer import TAKT_BLENDE, TAKT_STEHEND, TAKT_VIDEO, Mischer, VideoAbschnitt
from .szene import GROESSE, cover

log = logging.getLogger("tv_sender.vollbild")

B, H = GROESSE
# BT.709, begrenzter Bereich, wie mischer.nv12(); +0.5 zum Runden
MATRIX = (0.1826, 0.6142, 0.0620, 16.5, -0.1006, -0.3386, 0.4392, 128.5, 0.4392, -0.3989, -0.0403, 128.5)
# Ablauf des Kalenders (s)
START_S, START_BLENDE_S, VOR_S, FAHRT_S, OEFFNEN_S, OFFEN_S, ZU_S = 3.0, 2.0, 2.0, 3.0, 1.5, 2.5, 10.0
# Das Tuerchen fuellt am Ende der Fahrt etwa 1/ZOOM_RAUM der Bildhoehe
ZOOM_RAUM = 2.4
EINGANG_S = 1.5
HINTERGRUND_HELL = 0.55  # Hintergrund hinter Fotos und Clips abgedunkelt


def nv12_schnell(bild: Image.Image) -> np.ndarray:
    """PIL-Bild -> nv12 (BT.709, begrenzter Bereich) in Pillow statt numpy, etwa sechsmal schneller als nv12()."""
    w, h = bild.size
    y, u, v = bild.convert("RGB").convert("RGB", MATRIX).split()
    aus = np.empty(w * h * 3 // 2, np.uint8)
    aus[:w * h] = np.asarray(y).ravel()
    uv = aus[w * h:].reshape(h // 2, w)
    uv[:, 0::2] = np.asarray(u.reduce(2))
    uv[:, 1::2] = np.asarray(v.reduce(2))
    return aus


def sanft(p: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, p)))


class Ebenen:
    """Y-, U- und V-Ebene eines ganzen nv12-Bilds als Pillow-Bilder, zum Vergroessern und Verkleinern."""

    def __init__(self, bild: np.ndarray):
        uv = bild[B * H:].reshape(H // 2, B)
        self.y = Image.fromarray(bild[:B * H].reshape(H, B))
        self.u = Image.fromarray(np.ascontiguousarray(uv[:, 0::2]))
        self.v = Image.fromarray(np.ascontiguousarray(uv[:, 1::2]))

    def ausschnitt(self, box: tuple, aus: np.ndarray) -> np.ndarray:
        """Den Ausschnitt box (x0, y0, x1, y1, Gleitkomma) auf das ganze Bild vergroessert, nach aus."""
        halb = tuple(x / 2 for x in box)
        _zusammen(aus, (0, 0, B, H), self.y.resize((B, H), Image.Resampling.BILINEAR, box=box),
                  self.u.resize((B // 2, H // 2), Image.Resampling.BILINEAR, box=halb),
                  self.v.resize((B // 2, H // 2), Image.Resampling.BILINEAR, box=halb))
        return aus

    def einsetzen(self, ziel: np.ndarray, rahmen: tuple) -> None:
        """Das ganze Bild verkleinert in den Rahmen (x0, y0, x1, y1, gerade Zahlen) von ziel setzen."""
        x0, y0, x1, y1 = rahmen
        w, h = x1 - x0, y1 - y0
        _zusammen(ziel, rahmen, self.y.resize((w, h), Image.Resampling.BILINEAR),
                  self.u.resize((w // 2, h // 2), Image.Resampling.BILINEAR),
                  self.v.resize((w // 2, h // 2), Image.Resampling.BILINEAR))


def _zusammen(ziel: np.ndarray, rahmen: tuple, y: Image.Image, u: Image.Image, v: Image.Image) -> None:
    x0, y0, x1, y1 = rahmen
    zy = ziel[:B * H].reshape(H, B)
    zuv = ziel[B * H:].reshape(H // 2, B)
    zy[y0:y1, x0:x1] = np.asarray(y)
    zuv[y0 // 2:y1 // 2, x0:x1:2] = np.asarray(u)
    zuv[y0 // 2:y1 // 2, x0 + 1:x1:2] = np.asarray(v)


def _gerade(rahmen) -> tuple:
    x0, y0, x1, y1 = (int(round(z / 2)) * 2 for z in rahmen)
    return max(0, x0), max(0, y0), min(B, max(x0 + 2, x1)), min(H, max(y0 + 2, y1))


def _hintergrund(hintergrund: Image.Image) -> Image.Image:
    return ImageEnhance.Brightness(hintergrund).enhance(HINTERGRUND_HELL)


class _Vorbereitet:
    """Grundlage: Bilder in eigenem Faden vorbereiten; Dauer ab dem ersten gezeigten Bild."""

    vollflaeche = True
    bewegt = False
    balken_t = 0.0
    name = ""

    def __init__(self, programm):
        self.programm = programm
        self.leer = False          # nichts zu zeigen (Datei fehlt, nicht lesbar): gleich weiter
        self.eingang = None        # vorheriger Abschnitt, aus dem dieser heraus erscheint
        self.eingang_bild = None   # letztes Bild davor (setzt mischer.Programm)
        self._faden: threading.Thread | None = None
        self._bereit = threading.Event()
        self._beendet = False
        self._t0: float | None = None

    def vorbereiten(self) -> None:
        if self._faden is None:
            self._faden = threading.Thread(target=self._vorbereiten, name="vorbereiten", daemon=True)
            self._faden.start()

    def _vorbereiten(self) -> None:
        try:
            self._laden()
        except Exception as fehler:  # noqa: BLE001 - dann wird der Abschnitt uebersprungen
            log.warning("%s: %s", self.name, fehler)
            self.leer = True
        finally:
            if self._beendet:
                self._frei()
            self._bereit.set()

    def starten(self) -> None:
        self.vorbereiten()

    def bereit(self) -> bool:
        return self._bereit.is_set()

    def warten(self, sekunden: float) -> None:
        if self._faden is not None:
            self._faden.join(sekunden)

    def _vergangen(self) -> float:
        if self._t0 is None:
            self._t0 = time.monotonic()
        return time.monotonic() - self._t0

    def fertig(self) -> bool:
        if not self.bereit():
            return False
        return self.leer or (self._t0 is not None and time.monotonic() - self._t0 >= self.gesamt())

    def beenden(self) -> None:
        self._beendet = True
        self._frei()

    # von den Unterklassen
    def _laden(self) -> None:
        raise NotImplementedError

    def _frei(self) -> None:
        self.eingang_bild = None

    def gesamt(self) -> float:
        raise NotImplementedError


class KalenderAbschnitt(_Vorbereitet):
    def __init__(self, programm, kalender: Kalender, tag: int):
        super().__init__(programm)
        self.kalender, self.tag = kalender, tag
        self.name = f"Kalender Tag {tag}"
        self.ende_rahmen: tuple | None = None  # Tuerchen auf dem Schirm am Ende der Fahrt (fuer FotoAbschnitt)
        self._phasen: list[tuple[str, float]] = []
        self._rest = 0.0
        self._bewegt_jetzt = False

    def _laden(self) -> None:
        stufen = self.kalender.stufen()
        heute = stufen.get(self.tag)
        if heute is None:
            raise ValueError(f"kein Kalenderbild fuer Stufe {self.tag} in {self.kalender.ordner}")
        start = self.kalender.start()
        vor = stufen.get(self.tag - 1) if self.tag >= 1 else None
        self._start = _laden_voll(start) if start else None
        self._heute = _laden_voll(heute)
        self._vor = _laden_voll(vor) if vor else None
        self._aus = np.empty(B * H * 3 // 2, np.uint8)
        self._mischer = Mischer(B * H * 3 // 2)
        self._phasen = [("start", START_S), ("start_blende", START_BLENDE_S)] if self._start is not None else []
        rahmen = self.kalender.tuer(self.tag) if self._vor is not None else None
        if self._vor is None:  # vor dem ersten Tag: Kalender bleibt zu
            self._phasen.append(("heute", ZU_S))
            return
        if rahmen:
            with Image.open(heute) as bild:
                sx, sy = B / bild.width, H / bild.height
            x0, y0, x1, y1 = rahmen[0] * sx, rahmen[1] * sy, rahmen[2] * sx, rahmen[3] * sy
            hoehe = min(H, max(H / 4, max(y1 - y0, (x1 - x0) * 9 / 16) * ZOOM_RAUM))
            breite = hoehe * 16 / 9
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            bx0 = min(max(0.0, cx - breite / 2), B - breite)
            by0 = min(max(0.0, cy - hoehe / 2), H - hoehe)
            self._ziel = (bx0, by0, bx0 + breite, by0 + hoehe)
            f = B / breite
            self.ende_rahmen = ((x0 - bx0) * f, (y0 - by0) * f, (x1 - bx0) * f, (y1 - by0) * f)
            self._ebenen_vor, self._ebenen_heute = Ebenen(self._vor), Ebenen(self._heute)
            self._vor_nah = self._ebenen_vor.ausschnitt(self._ziel, np.empty_like(self._aus))
            self._heute_nah = self._ebenen_heute.ausschnitt(self._ziel, np.empty_like(self._aus))
            self._phasen += [("vor", VOR_S), ("fahrt", FAHRT_S), ("oeffnen", OEFFNEN_S), ("offen", OFFEN_S)]
        else:
            self._phasen += [("vor", VOR_S), ("oeffnen_voll", OEFFNEN_S), ("heute", OFFEN_S)]

    def gesamt(self) -> float:
        return sum(d for _, d in self._phasen)

    def voll(self, thema: dict, schritte: int = 1) -> np.ndarray:
        if self.leer or not self._phasen:
            return self.programm.voll
        t = self._vergangen()
        art, dauer = self._phasen[-1]
        for art, dauer in self._phasen:
            if t < dauer:
                break
            t -= dauer
        else:
            t = dauer
        p = t / dauer if dauer else 1.0
        self._rest = dauer - t
        self._bewegt_jetzt = art in ("start_blende", "fahrt", "oeffnen", "oeffnen_voll")
        if art == "start":
            return self._start
        if art == "start_blende":
            return self._mischer(self._start, self._vor if self._vor is not None else self._heute, sanft(p))
        if art == "vor":
            return self._vor
        if art == "fahrt":
            s = sanft(p)
            box = tuple(a + (z - a) * s for a, z in zip((0.0, 0.0, float(B), float(H)), self._ziel))
            return self._ebenen_vor.ausschnitt(box, self._aus)
        if art == "oeffnen":
            return self._mischer(self._vor_nah, self._heute_nah, sanft(p))
        if art == "offen":
            return self._heute_nah
        if art == "oeffnen_voll":
            return self._mischer(self._vor, self._heute, sanft(p))
        return self._heute

    def takt(self) -> float:
        return TAKT_BLENDE if self._bewegt_jetzt else max(TAKT_VIDEO, min(TAKT_STEHEND, self._rest))

    def _frei(self) -> None:
        super()._frei()
        for name in ("_start", "_heute", "_vor", "_aus", "_mischer", "_ebenen_vor", "_ebenen_heute",
                     "_vor_nah", "_heute_nah"):
            setattr(self, name, None)


class FotoAbschnitt(_Vorbereitet):
    def __init__(self, programm, pfad: Path, dauer: float, hintergrund: Image.Image):
        super().__init__(programm)
        self.pfad, self.dauer = pfad, max(1.0, dauer)
        self.name = f"Foto {pfad.parent.name}/{pfad.name}"
        self._hg = hintergrund
        self._rest = 0.0
        self._im_eingang = False

    def _laden(self) -> None:
        with Image.open(self.pfad) as quelle_:
            quelle_.draft("RGB", GROESSE)  # JPEG gleich kleiner dekodieren, wenn es geht
            bild = ImageOps.exif_transpose(quelle_).convert("RGB")
        f = min(B / bild.width, H / bild.height)
        groesse = (max(2, int(bild.width * f) // 2 * 2), max(2, int(bild.height * f) // 2 * 2))
        bild = bild.resize(groesse, Image.Resampling.LANCZOS)
        flaeche = _hintergrund(self._hg)
        flaeche.paste(bild, ((B - groesse[0]) // 2, (H - groesse[1]) // 2))
        self._bild = nv12_schnell(flaeche)
        if self.eingang is not None:
            self._ebenen = Ebenen(self._bild)
            self._aus = np.empty_like(self._bild)

    def gesamt(self) -> float:
        return self.dauer + (EINGANG_S if self._eingang_rahmen() else 0.0)

    def _eingang_rahmen(self) -> tuple | None:
        return getattr(self.eingang, "ende_rahmen", None) if self.eingang is not None else None

    def voll(self, thema: dict, schritte: int = 1) -> np.ndarray:
        if self.leer:
            return self.programm.voll
        t = self._vergangen()
        tuer = self._eingang_rahmen()
        self._im_eingang = bool(tuer) and self.eingang_bild is not None and t < EINGANG_S
        if self._im_eingang:
            x0, y0, x1, y1 = tuer
            breite = min(x1 - x0, (y1 - y0) * 16 / 9)  # 16:9 im Tuerchen, mittig
            hoehe = breite * 9 / 16
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            start = (cx - breite / 2, cy - hoehe / 2, cx + breite / 2, cy + hoehe / 2)
            s = sanft(t / EINGANG_S)
            rahmen = _gerade(tuple(a + (z - a) * s for a, z in zip(start, (0, 0, B, H))))
            np.copyto(self._aus, self.eingang_bild)
            self._ebenen.einsetzen(self._aus, rahmen)
            return self._aus
        if self.eingang_bild is not None and t >= EINGANG_S:
            self.eingang_bild = self._ebenen = self._aus = None  # nicht mehr gebraucht
        self._rest = self.gesamt() - t
        return self._bild

    def takt(self) -> float:
        return TAKT_BLENDE if self._im_eingang else max(TAKT_VIDEO, min(TAKT_STEHEND, self._rest))

    def _frei(self) -> None:
        super()._frei()
        self._bild = self._ebenen = self._aus = None


class HintergrundAbschnitt(_Vorbereitet):
    """Nur der Hintergrund des Themas (nicht abgedunkelt), z. B. kurz beim Wechsel zum naechsten Tag."""

    def __init__(self, programm, hintergrund: Image.Image, dauer: float):
        super().__init__(programm)
        self.name = "Hintergrund"
        self._hg, self.dauer = hintergrund, max(0.5, dauer)
        self._rest = 0.0
        self._bild: np.ndarray | None = None

    def _laden(self) -> None:
        self._bild = nv12_schnell(self._hg)

    def gesamt(self) -> float:
        return self.dauer

    def voll(self, thema: dict, schritte: int = 1) -> np.ndarray:
        self._rest = self.dauer - self._vergangen()
        return self._bild if self._bild is not None else self.programm.voll

    def takt(self) -> float:
        return max(TAKT_VIDEO, min(TAKT_STEHEND, self._rest))

    def _frei(self) -> None:
        super()._frei()
        self._bild = None


class ClipAbschnitt(VideoAbschnitt):
    """Kurzes Video (z. B. Live-Foto vom Telefon) ganz auf dem abgedunkelten Hintergrund, mit seinem Ton."""

    vollflaeche = True
    balken_t = 0.0

    def __init__(self, programm, pfad: Path, hintergrund: Image.Image, mit_ton: bool = True,
                 *, tagesvideo: bool = False):
        super().__init__(programm, quelle.Video(pfad, "", datetime.now(), 0.0, "clip"))
        self.name = f"{'Tagesvideo' if tagesvideo else 'Clip'} {pfad.parent.name}/{pfad.name}"
        self._mit_ton = mit_ton
        self.eingang = None
        self.eingang_bild = None
        self._hg = hintergrund
        self._bereit = threading.Event()
        self._flaeche: np.ndarray | None = None
        self._lage = (0, 0)
        self._ton: bytes | None = None

    def vorbereiten(self) -> None:
        if self._faden is None:
            self._faden = threading.Thread(target=self._lesen, name="clip-dekoder", daemon=True)
            self._faden.start()

    def starten(self) -> None:
        self.vorbereiten()

    def bereit(self) -> bool:
        return self._bereit.is_set()

    def _lesen(self) -> None:
        try:
            breite, hoehe, drehung = _clip_groesse(self.video.pfad)
            f = min(B / breite, H / hoehe)
            self.breite, self.hoehe = max(2, int(breite * f) // 2 * 2), max(2, int(hoehe * f) // 2 * 2)
            self._lage = ((B - self.breite) // 2 // 2 * 2, (H - self.hoehe) // 2 // 2 * 2)
            self._flaeche = nv12_schnell(_hintergrund(self._hg))
            self._ton = _clip_ton(self.video.pfad) if self._mit_ton else None
        except Exception as fehler:  # noqa: BLE001 - Clip wird uebersprungen
            log.warning("%s: %s", self.name, fehler)
            self._ende.set()
            self._bereit.set()
            return
        self._bereit.set()
        groesse = self.breite * self.hoehe * 3 // 2
        # Ungedrehte Videos (z. B. Tagesvideos in 4K) auf der Grafikeinheit, sonst auf der CPU (ffmpeg dreht dort)
        for vaapi in ([True, False] if drehung == 0 and gpu.vaapi() else [False]):
            if self._ende.is_set() or self._dekodieren(vaapi, groesse):
                break
            log.warning("%s: Dekodieren %s ergab kein Bild", self.name, "mit vaapi" if vaapi else "")
        self._ende.set()

    def voll(self, thema: dict, schritte: int = 1) -> np.ndarray:
        if self._flaeche is None:
            return self.programm.voll
        roh = None
        for _ in range(schritte):
            try:
                roh = self._bilder.get_nowait()
            except Exception:  # noqa: BLE001 - queue.Empty
                break
        if roh is not None:
            if self._ton and self.programm.ton is not None:  # mit dem ersten Bild den Ton starten
                ausgabe = self.programm.ausgabe
                self.programm.ton.einspielen(self._ton, ausgabe.bildzeit() if ausgabe is not None else None)
            self._ton = None
            x, y = self._lage
            f = np.frombuffer(roh, np.uint8)
            zy = self._flaeche[:B * H].reshape(H, B)
            zuv = self._flaeche[B * H:].reshape(H // 2, B)
            zy[y:y + self.hoehe, x:x + self.breite] = f[:self.breite * self.hoehe].reshape(self.hoehe, self.breite)
            zuv[y // 2:(y + self.hoehe) // 2, x:x + self.breite] = \
                f[self.breite * self.hoehe:].reshape(self.hoehe // 2, self.breite)
            self._gezeigt += 1
        elif self._gezeigt and not self._ende.is_set():
            self.programm.zustand["video_stockt"] += 1
        return self._flaeche

    def takt(self) -> float:
        return TAKT_VIDEO

    def beenden(self) -> None:
        super().beenden()
        self._flaeche = None
        self._ton = None
        self.eingang_bild = None


def _laden_voll(pfad: Path) -> np.ndarray:
    with Image.open(pfad) as bild:
        bild = bild.convert("RGB")
        if bild.size != GROESSE:
            bild = cover(bild, GROESSE)
        return nv12_schnell(bild)


def _clip_ton(pfad: Path) -> bytes:
    """Ton des Clips als rohes PCM wie das Radio; leer, wenn der Clip keinen hat."""
    antwort = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(pfad), "-vn",
         "-f", "s16le", "-ar", str(radio.RATE), "-ac", str(radio.KANAELE), "pipe:1"],
        capture_output=True, timeout=60)
    return antwort.stdout if antwort.returncode == 0 else b""


def _clip_groesse(pfad: Path) -> tuple[int, int, int]:
    """Breite und Hoehe wie gezeigt (Drehung des Telefons beruecksichtigt; ffmpeg dreht von selbst)."""
    antwort = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_side_data=rotation", "-of", "json", str(pfad)],
        capture_output=True, text=True, timeout=30, check=True)
    strom = json.loads(antwort.stdout)["streams"][0]
    breite, hoehe = int(strom["width"]), int(strom["height"])
    drehung = next((int(d.get("rotation", 0)) for d in strom.get("side_data_list", []) if "rotation" in d), 0)
    if abs(drehung) % 180 == 90:
        breite, hoehe = hoehe, breite
    return breite, hoehe, drehung
