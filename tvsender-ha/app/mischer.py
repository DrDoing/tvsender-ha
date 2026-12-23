"""Der Ablauf des Live-Kanals: Python setzt das ganze Bild (nv12, 3840x2160) zusammen.

Ein Thema kann einen Ablauf haben, der in Schleife laeuft:
  {"typ": "vollbild", "dauer": s}   nur der Hintergrund, auch in den Balken
  {"typ": "kamera", "dauer": s}     Kamerabild von liview im Mittelfeld
  {"typ": "video", "serie": "alle" | <Serie>, "auswahl": neueste|heute|gestern|favoriten|sterne|zufall,
   "anzahl": n, "sterne": n}         Videos von liview, nativ oder ganz mit Rand je nach Balkenhöhe
  {"typ": "kalender", "ordner": <unter /media>, "erster_tag": "12-01"}
                                    Bilderkalender: Tuerchen des Tages oeffnen (vollbild.py, kalender.py)
  {"typ": "fotos", "ordner": ..., "tage": "heute" | "bisher", "dauer": s, "tageswechsel_s": s}
                                    Fotos und Clips (mit Ton, das Radio wird leiser) des Tages bzw. aller
                                    Tage bis heute, ganzes Bild; zwischen zwei Tagen kurz der Hintergrund
  {"typ": "tagesvideo", "ordner": ..., "pause_s": s}
                                    das Video des Tages ("tagesvideo*" im Tagesordner) ohne Ton, das Radio
                                    laeuft weiter; davor und danach kurz der Hintergrund; ohne Video nichts
Ohne Ablauf zeigt der Kanal dauerhaft die native Kamera (kamera.py). Zwischen zwei Abschnitten wird ueberblendet
(Mittelfeld, und die Balken, wenn ein Vollbild beteiligt ist), Vorgabe 2 s.

Mit "balken": false im Thema zeigen auch Kamerabild und Videos oben und unten nur den Hintergrund.
Kalender, Fotos und Clips fuellen das ganze Bild (vollflaeche); Ueberblendungen von und zu ihnen
mischen das ganze Bild. Sie bereiten ihre Bilder in einem eigenen Faden vor, der naechste Abschnitt schon
waehrend der vorige laeuft.

Die Balken kommen fertig aus szene.py und werden nur bei Aenderung eingesetzt, das Mittelfeld je Bild.
Videos dekodiert ein eigenes ffmpeg (auf der Grafikeinheit: vaapi, scale_vaapi, hwdownload) zu rohem nv12.
Bild() liefert, wie lange das Bild gilt: 1/25 s bei Video, 2/25 s bei Ueberblendungen, 1 s bei Standbildern;
die Ausgabe in live.py sendet das jeweils letzte fertige Bild mit festen 25 fps an ffmpeg.
"""

import logging
import queue
import re
import subprocess
import threading
import time
from datetime import date, datetime

import numpy as np

from . import config, gpu, quelle
from .sender import ZEITRAUM, gruppe, titel
from .szene import BALKEN, BREITE, HOEHE, MITTE

log = logging.getLogger("tv_sender.mischer")

MH = MITTE[1] - MITTE[0]               # Mittelfeld 1560
FPS = 25
TAKT_VIDEO, TAKT_BLENDE, TAKT_STEHEND = 1 / FPS, 2 / FPS, 1.0
TYPEN = ("vollbild", "kamera", "video")
UEBERBLENDUNG_S = 2.0
VIDEO_PUFFER = 4                       # dekodierte Bilder auf Vorrat


def beschriftung(video: quelle.Video) -> tuple:
    """Serienname und Aufnahmetag für die Kopfzeile."""
    zeitraum = re.fullmatch(ZEITRAUM + r"-(\d\d)(\d\d)-(\d\d)(\d\d)", video.serie)
    serie = (f"Zeitraum {zeitraum[1]}:{zeitraum[2]}–{zeitraum[3]}:{zeitraum[4]}" if zeitraum
             else titel(gruppe(video.serie)))
    tag = re.match(r"(\d{4})-(\d\d)-(\d\d)_", video.pfad.name)  # liview-Namen beginnen mit dem Aufnahmetag
    datum = f"{tag[3]}.{tag[2]}.{tag[1]}" if tag else video.zeitpunkt.strftime("%d.%m.%Y")
    return (video.serie.title() if "-" in video.serie and not zeitraum else serie, datum)


# --- Bilder ---------------------------------------------------------------------

def nv12(bild) -> np.ndarray:
    """PIL-Bild (RGB) -> nv12, BT.709, begrenzter Bereich (wie der Encoder erwartet). In Streifen, spart Speicher."""
    a = np.asarray(bild.convert("RGB"))
    h, w, _ = a.shape
    y = np.empty((h, w), np.uint8)
    uv = np.empty((h // 2, w), np.uint8)
    for z in range(0, h, 240):
        s = a[z:z + 240].astype(np.float32)
        r, g, b = s[..., 0], s[..., 1], s[..., 2]
        y[z:z + 240] = (16.5 + 0.1826 * r + 0.6142 * g + 0.0620 * b).clip(0, 255)
        k = s.reshape(s.shape[0] // 2, 2, w // 2, 2, 3).mean(axis=(1, 3))   # 2x2 gemittelt
        r, g, b = k[..., 0], k[..., 1], k[..., 2]
        zeilen = uv[z // 2:(z + 240) // 2]
        zeilen[:, 0::2] = (128.5 - 0.1006 * r - 0.3386 * g + 0.4392 * b).clip(0, 255)
        zeilen[:, 1::2] = (128.5 + 0.4392 * r - 0.3989 * g - 0.0403 * b).clip(0, 255)
    return np.concatenate([y.ravel(), uv.ravel()])


class Mischer:
    """Ueberblendung zweier gleich grosser nv12-Bilder mit festen Puffern (keine Zwischenkopien)."""

    def __init__(self, groesse: int):
        self.t1 = np.empty(groesse, np.uint16)
        self.t2 = np.empty(groesse, np.uint16)
        self.aus = np.empty(groesse, np.uint8)

    def __call__(self, a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
        w = max(0, min(256, int(t * 256)))
        np.multiply(a, 256 - w, out=self.t1, dtype=np.uint16)
        np.multiply(b, w, out=self.t2, dtype=np.uint16)
        np.add(self.t1, self.t2, out=self.t1)
        np.right_shift(self.t1, 8, out=self.t1)
        np.copyto(self.aus, self.t1, casting="unsafe")
        return self.aus


# --- Abschnitte -----------------------------------------------------------------

class Stand:
    """Vollbild (nur Hintergrund) oder Kamerabild, fuer eine Dauer (0 = ohne Ende)."""

    bewegt = False
    vollflaeche = False

    def __init__(self, programm, art: str, dauer: float):
        self.programm, self.art, self.dauer = programm, art, max(0.0, float(dauer or 0))
        self.balken_t = 0.0 if art == "vollbild" else 1.0
        self.name = "Vollbild" if art == "vollbild" else "Kamerabild"
        self.seit = time.monotonic()

    def starten(self) -> None:
        self.seit = time.monotonic()

    def fertig(self) -> bool:
        return self.dauer > 0 and time.monotonic() - self.seit >= self.dauer

    def mitte(self, thema: dict, schritte: int = 1) -> np.ndarray:
        return self.programm.nv12_aus(self.programm.szene.mitte(thema, "kamera" if self.art == "kamera"
                                                                 else "hintergrund"))

    def beenden(self) -> None:
        pass


class Dashboard(Stand):
    """Nur der sichtbare und der nächste Abschnitt bereiten Bilder vor."""

    def __init__(self, programm, element):
        super().__init__(programm, "dashboard", element["dauer"])
        self.element = element
        self.name = "Live-Dashboard"
        self.info = ""
        self.bild = self.stand = None
        self.ab = 0
        self.faden = None
        self.beendet = False
        self.wartet = True

    def fertig(self):
        return not self.wartet and super().fertig()

    def vorbereiten(self):
        self.aktualisieren(self.programm._thema_fuer_aufbau)

    def aktualisieren(self, thema):
        from . import dashboard, dashboard_daten
        if self.beendet or time.monotonic() < self.ab or (self.faden and self.faden.is_alive()):
            return
        self.ab = time.monotonic() + 1
        d = thema["dashboards"][self.element["id"]]
        design, innen, info = dashboard.optionen(thema, self.element, d)
        key, bg = self.programm.szene.mitte(thema, "hintergrund")
        layout = (key, bg.size, self.programm.oben, design)
        if self.stand and self.stand[:3] == (layout, d, innen) and time.monotonic() < self.stand[4]:
            self.info = info
            return

        def rechnen():
            try:
                daten = dashboard_daten.laden(d, datetime.now().astimezone())
                stand = (layout, d, innen, daten)
                if self.beendet:
                    return
                if self.stand is None or self.stand[:4] != stand:
                    with self.programm._dashboard_lock:
                        if self.beendet:
                            return
                        alt, basis = self.programm._dashboard_basis
                        if alt != layout:
                            basis = dashboard.flaeche(bg, design)
                            self.programm._dashboard_basis = (layout, basis)
                        bild = nv12(dashboard.zeichnen(basis, d, daten, design, innen))
                    if self.beendet:
                        return
                    self.bild = bild
                self.info = info
                self.stand = (*stand, time.monotonic()+10)
            except Exception:
                self.ab = time.monotonic()+10
                log.warning("Dashboard konnte nicht gezeichnet werden")

        self.faden = threading.Thread(target=rechnen, daemon=True)
        self.faden.start()

    def mitte(self, thema, schritte=1):
        self.aktualisieren(thema)
        if self.bild is None:
            return self.programm.nv12_aus(self.programm.szene.mitte(thema, "hintergrund"))
        return self.bild

    def beenden(self):
        self.beendet = True
        self.bild = self.stand = None


class VideoAbschnitt:
    """Ein liview-Video im Mittelfeld, bis es zu Ende ist; ein eigenes ffmpeg dekodiert es zu nv12."""

    bewegt = True
    vollflaeche = False
    balken_t = 1.0

    def __init__(self, programm, video: quelle.Video, *, oben: int | None = None, tempo: int = 100,
                 hoehe: int = MH):
        self.programm, self.video = programm, video
        self.oben, self.tempo = oben, tempo  # None = bisherige Ansicht mit Seitenrändern
        self.hoehe = hoehe
        self.breite = BREITE if oben is not None else max(4, hoehe * 16 // 9 // 4 * 4)
        self.x = (BREITE - self.breite) // 2
        self._angezeigt = None
        self.name = f"Video {video.pfad.stem}"
        self.info = " ".join(beschriftung(video))
        self._prozess: subprocess.Popen | None = None
        self._bilder: queue.Queue = queue.Queue(VIDEO_PUFFER)
        self._frei = queue.SimpleQueue()  # leere Rohbildpuffer zurück zum Dekoder
        self._ende = threading.Event()
        self._basis: np.ndarray | None = None
        self._gezeigt = 0
        self._faden: threading.Thread | None = None

    def starten(self) -> None:
        self._faden = threading.Thread(target=self._lesen, name="video-dekoder", daemon=True)
        self._faden.start()

    def fertig(self) -> bool:
        return self._ende.is_set() and self._bilder.empty()

    def mitte(self, thema: dict, schritte: int = 1) -> np.ndarray:
        if self.oben is not None:
            roh = self._rohdaten(schritte)
            if roh is not None:
                # Direkt als Mittelfeld nutzen. Erst beim nächsten Bild darf der
                # Dekoder den bisherigen Puffer für neue Bilddaten verwenden.
                if self._angezeigt is not None:
                    self._frei.put(self._angezeigt)
                self._angezeigt = roh
                self._gezeigt += 1
                return np.frombuffer(roh, np.uint8)
            if self._angezeigt is not None:
                if not self._ende.is_set():
                    self.programm.zustand["video_stockt"] += 1
                return np.frombuffer(self._angezeigt, np.uint8)
            return self.programm.nv12_aus(self.programm.szene.mitte(thema, "hintergrund"))
        if self._basis is None:  # Video mittig auf dem Hintergrund, Beschriftung im Kopf
            self._basis = self.programm.nv12_aus(self.programm.szene.mitte(thema, "hintergrund")).copy()
        roh = self._rohdaten(schritte)
        if roh is None:
            if self._gezeigt and not self._ende.is_set():
                self.programm.zustand["video_stockt"] += 1
            return self._basis
        f = np.frombuffer(roh, np.uint8)
        self._basis.reshape(-1, BREITE)[:, self.x:self.x + self.breite] = f.reshape(-1, self.breite)
        self._frei.put(roh)
        self._gezeigt += 1
        return self._basis

    def _rohdaten(self, schritte: int):
        """Übersprungene Bilder sofort zurückgeben, das letzte erst nach der Verarbeitung."""
        roh = None
        for _ in range(schritte):
            try:
                bild = self._bilder.get_nowait()
            except queue.Empty:
                break
            if roh is not None:
                self._frei.put(roh)
            roh = bild
        return roh

    def beenden(self) -> None:
        self._ende.set()
        prozess = self._prozess
        if prozess and prozess.poll() is None:
            prozess.kill()
        # Ein beendeter Abschnitt wird nie wieder gezeigt (jede Runde baut neue): Mittelfeld (9 MB) und
        # vorgelesene Bilder (je 6 MB) gleich loslassen, nicht erst mit der Runde
        self._basis = self._angezeigt = None
        self._frei = queue.SimpleQueue()
        while True:
            try:
                self._bilder.get_nowait()
            except queue.Empty:
                break

    def warten(self, sekunden: float) -> None:
        """Bis der Dekoder-Faden zu Ende ist (nach beenden(); er haelt den Abschnitt und damit das Programm)."""
        if self._faden is not None:
            self._faden.join(sekunden)

    def _lesen(self) -> None:
        groesse = self.breite * self.hoehe * 3 // 2
        for vaapi in ([True, False] if gpu.vaapi() else [False]):
            if self._ende.is_set():
                return
            gelesen_gesamt = self._dekodieren(vaapi, groesse)
            if gelesen_gesamt or self._ende.is_set():
                break
            log.warning("%s: Dekodieren %s ergab kein Bild", self.video.pfad.name, "mit vaapi" if vaapi else "")
        self._ende.set()

    def _befehl(self, vaapi: bool) -> list[str]:
        befehl = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
        if vaapi:
            befehl += ["-hwaccel", "vaapi", "-hwaccel_device", gpu.GERAET, "-hwaccel_output_format", "vaapi"]
        filter_ = []
        if self.tempo != 100:
            faktor = "6/5" if self.tempo == 83 else f"100/{self.tempo}"
            filter_.extend(["settb=AVTB", f"setpts=(PTS-STARTPTS)*{faktor}"])
        if self.oben is not None:
            # Bei 4K keine Skalierung. Andere Quellgrößen erst auf den 4K-Rahmen bringen.
            if "3840x2160" not in self.video.format:
                filter_.append("scale_vaapi=w=3840:h=2160:format=nv12" if vaapi else "scale=3840:2160")
            if vaapi:
                filter_.extend(["hwdownload", "format=nv12"])
            filter_.append(f"crop={BREITE}:{self.hoehe}:0:{self.oben}")
        elif vaapi:
            filter_.extend([f"scale_vaapi=w={self.breite}:h={self.hoehe}:format=nv12", "hwdownload", "format=nv12"])
        else:
            filter_.append(f"scale={self.breite}:{self.hoehe}")
        filter_.append(f"fps={FPS}")
        if not vaapi:
            filter_.append("format=nv12")
        return [*befehl, "-i", str(self.video.pfad), "-an", "-vf", ",".join(filter_), "-f", "rawvideo", "pipe:1"]

    def _dekodieren(self, vaapi: bool, groesse: int) -> int:
        befehl = self._befehl(vaapi)
        try:
            self._prozess = subprocess.Popen(befehl, stdout=subprocess.PIPE, bufsize=0)
        except OSError as fehler:
            log.error("Video-Dekoder: %s", fehler)
            return 0
        anzahl = 0
        while not self._ende.is_set():
            try:
                puffer = self._frei.get_nowait()
            except queue.Empty:
                puffer = bytearray(groesse)
            sicht, gelesen = memoryview(puffer), 0
            while gelesen < groesse:
                k = self._prozess.stdout.readinto(sicht[gelesen:])
                if not k:
                    break
                gelesen += k
            if gelesen < groesse:
                break
            while not self._ende.is_set():
                try:
                    self._bilder.put(puffer, timeout=0.5)
                    break
                except queue.Full:
                    continue
            anzahl += 1
        if self._prozess.poll() is None:
            self._prozess.kill()
        self._prozess.wait()
        return anzahl


# --- Programm -------------------------------------------------------------------

class Programm:
    """Spielt den Ablauf des Themas ab und haelt das ganze Bild (nv12) bereit."""

    def __init__(self, szene, liview):
        self.szene = szene
        self.liview = liview
        self.voll = np.empty(BREITE * HOEHE * 3 // 2, np.uint8)
        self.voll[:BREITE * HOEHE], self.voll[BREITE * HOEHE:] = 16, 128  # schwarz, bis das erste Bild fertig ist
        self._y = self.voll[:BREITE * HOEHE].reshape(HOEHE, BREITE)
        self._uv = self.voll[BREITE * HOEHE:].reshape(HOEHE // 2, BREITE)
        self.oben, self.unten, self.mh = BALKEN, BALKEN, MH
        self._mische_mitte = Mischer(BREITE * MH * 3 // 2)
        self._mische_balken = Mischer(BREITE * 2 * BALKEN * 3 // 2)
        self._mische_voll_puffer: Mischer | None = None  # erst, wenn ein Vollbild-Abschnitt vorkommt (50 MB)
        self._thema_fuer_aufbau: dict = {}
        self.ton = None      # radio.Radio des Laufs (setzt live.py), fuer den Ton von Clips
        self.ausgabe = None  # live._Ausgabe: Bildzeit, an der Clips ihren Ton ausrichten
        self._dashboard_basis = (None, None)
        self._dashboard_lock = threading.Lock()
        self._nv12: dict = {}
        self._abschnitte: list = []
        self._i = -1
        self._akt = None
        self._blende: dict | None = None
        self._weihnachtstage = {}
        self._ablauf_schluessel = None
        self._letzte_mitte: np.ndarray | None = None
        self._balken_gesetzt = {}  # letzte Balkenkennung je Ausgabepuffer
        self.schwenk_links = False
        self._letzter_aufruf: float | None = None
        self.zustand: dict = {"abschnitt": None, "nr": 0, "von": 0, "video_stockt": 0, "blende": False}

    # Bilder nur bei neuem Schluessel nach nv12 umrechnen
    def nv12_aus(self, schluessel_bild: tuple) -> np.ndarray:
        schluessel, bild = schluessel_bild
        alt = self._nv12.get(schluessel[0])
        if alt is None or alt[0] != schluessel:
            alt = (schluessel, nv12(bild))
            self._nv12[schluessel[0]] = alt
        return alt[1]

    def beenden(self) -> None:
        """Am Ende des Live-Laufs: alle Abschnitte beenden und die grossen Puffer loslassen.

        Die Abschnitte verweisen auf das Programm zurueck (Zyklus); ohne das Aufraeumen blieben Puffer,
        Mittelfelder und Zwischenbilder (zusammen mehrere 100 MB) liegen, bis Python zufaellig aufraeumt.
        """
        abschnitte = [*self._abschnitte, *([self._akt] if self._akt else [])]
        for abschnitt in abschnitte:
            abschnitt.beenden()
        for abschnitt in abschnitte:
            if hasattr(abschnitt, "warten"):
                abschnitt.warten(2)
        self._abschnitte, self._akt, self._blende, self._letzte_mitte = [], None, None, None
        self._mische_voll_puffer = None
        self._dashboard_basis = (None, None)
        self._nv12.clear()

    def von_vorn(self) -> None:
        """Den Ablauf beim naechsten Bild mit dem ersten Element neu beginnen (Start per Steuerung)."""
        self._ablauf_schluessel = None

    def mische_voll(self, a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
        """Ueberblendung zweier ganzer Bilder (nv12 3840x2160)."""
        if self._mische_voll_puffer is None:
            self._mische_voll_puffer = Mischer(BREITE * HOEHE * 3 // 2)
        return self._mische_voll_puffer(a, b, t)

    def bild(self, jetzt, thema: dict, werte) -> float:
        """Das ganze Bild fuer jetzt nach self.voll schreiben; liefert, wie lange es gilt (s)."""
        ablauf = thema.get("ablauf") or []
        ueber = float(thema.get("ueberblendung_s", UEBERBLENDUNG_S) or 0)
        kalendertag = jetzt.date() if any(e.get("typ") in ("kalender", "fotos", "tagesvideo")
                                         for e in ablauf) else None
        layout = (thema.get("hoehe_oben", BALKEN), thema.get("hoehe_unten", BALKEN))
        if layout != (self.oben, self.unten):
            self.oben, self.unten = layout
            self.mh = HOEHE - sum(layout)
            self.szene.layout(*layout)
            self._mische_mitte = Mischer(BREITE * self.mh * 3 // 2)
            self._mische_balken = Mischer(BREITE * sum(layout) * 3 // 2)
            self._nv12.clear()
            self._balken_gesetzt.clear()
            self._letzte_mitte = self._blende = None
        schluessel = (thema.get("id"), repr(ablauf), ueber, kalendertag, layout)
        self._thema_fuer_aufbau = thema
        if schluessel != self._ablauf_schluessel:  # anderes Thema oder Ablauf geaendert: neu beginnen
            # Beim Tageswechsel auch den bereits vorbereiteten nächsten Clip stoppen.
            if 0 <= self._i + 1 < len(self._abschnitte):
                self._abschnitte[self._i + 1].beenden()
            self._ablauf_schluessel = schluessel
            self._abschnitte, self._i = [], -1
            self._wechseln(ablauf, ueber)
        elif self._akt is None or self._akt.fertig():
            self._wechseln(ablauf, ueber)

        # Beim Schleifenwechsel ist das erste Dashboard noch nicht vorbereitet.
        # Das zuletzt gesendete Bild halten und die Blendzeit erst danach zählen.
        if isinstance(self._akt, Dashboard):
            self._akt.aktualisieren(thema)
            if self._akt.wartet and self._akt.bild is None and time.monotonic()-self._akt.seit < 3:
                if self._blende:
                    self._blende["seit"] = time.monotonic()
                return 0.1
            if self._akt.wartet:
                self._akt.wartet = False
                self._akt.starten()
        blende = self._blende
        t = 1.0
        if blende:
            t = (time.monotonic() - blende["seit"]) / blende["dauer"] if blende["dauer"] > 0 else 1.0
            if t >= 1:
                self._blende = blende = None
                t = 1.0
        akt = self._akt
        # Video nach der Uhr: so viele Bilder weiter, wie seit dem letzten Aufruf faellig waren (1 bei 25/s,
        # 2 bei Ueberblendungen mit 12,5/s, mehr, wenn das Rechnen einmal zu lange gedauert hat)
        jetzt_m = time.monotonic()
        schritte = 1
        if self._letzter_aufruf is not None:
            schritte = max(1, min(10, round((jetzt_m - self._letzter_aufruf) * FPS)))
        self._letzter_aufruf = jetzt_m
        if akt.vollflaeche or (blende and "voll" in blende):
            return self._bild_voll(jetzt, thema, werte, akt, blende, t, schritte)
        return self._bild_normal(jetzt, thema, werte, akt, blende, t, schritte)

    def _ziel_wechseln(self) -> None:
        # Erst nach dem Abschnittswechsel: das vorige Bild ist bis dahin Vorlage für Blenden.
        if self.ausgabe is not None:
            self.voll = self.ausgabe.freies_bild()
            self._y = self.voll[:BREITE * HOEHE].reshape(HOEHE, BREITE)
            self._uv = self.voll[BREITE * HOEHE:].reshape(HOEHE // 2, BREITE)

    def _bild_voll(self, jetzt, thema: dict, werte, akt, blende, t: float, schritte: int) -> float:
        """Ganzes Bild aus einem Vollbild-Abschnitt, oder Ueberblendung von bzw. zu einem."""
        if akt.vollflaeche:
            if not akt.bereit():  # Bilder noch in Vorbereitung: das letzte Bild bleibt stehen
                if blende:
                    blende["seit"] = time.monotonic()  # die Ueberblendung beginnt erst mit dem fertigen Bild
                self.zustand["blende"] = False
                return 0.1
            ziel = akt.voll(thema, schritte)
            self._ziel_wechseln()
        else:
            self._bild_normal(jetzt, thema, werte, akt, None, 1.0, schritte)
            ziel = self.voll
        if blende:
            np.copyto(self.voll, self.mische_voll(blende["voll"], ziel, t))
        elif ziel is not self.voll:
            np.copyto(self.voll, ziel)
        self._balken_gesetzt.pop(id(self.voll), None)  # Vollbild überschreibt auch die Balken
        self.zustand["blende"] = bool(blende)
        if blende:
            return TAKT_BLENDE
        if akt.vollflaeche:
            return akt.takt()
        return TAKT_VIDEO if akt.bewegt else TAKT_STEHEND

    def _bild_normal(self, jetzt, thema: dict, werte, akt, blende, t: float, schritte: int) -> float:
        mitte = akt.mitte(thema, schritte if akt.bewegt else 1)
        if blende:
            mitte = self._mische_mitte(blende["mitte"], mitte, t)
        self._letzte_mitte = mitte
        self._ziel_wechseln()
        self._y[self.oben:HOEHE - self.unten] = mitte[:BREITE * self.mh].reshape(self.mh, BREITE)
        self._uv[self.oben // 2:(HOEHE - self.unten) // 2] = mitte[BREITE * self.mh:].reshape(self.mh // 2, BREITE)
        if self.mh == HOEHE:
            self.zustand["blende"] = bool(blende)
            return TAKT_BLENDE if blende else TAKT_VIDEO if akt.bewegt else TAKT_STEHEND

        bt = akt.balken_t if not blende else blende["balken_t"] + (akt.balken_t - blende["balken_t"]) * t
        if thema.get("balken") is False:  # Thema ohne Uhr und Werte: oben und unten nur der Hintergrund
            bt = 0.0
        info = ""
        if isinstance(akt, (VideoAbschnitt, Dashboard)):
            info = akt.info
        elif akt.art == "kamera":
            stand = getattr(akt, "stand", None) or self.szene._kamera_schluessel
            info = self.szene.kamerainfo(stand)
        fertig = self.nv12_aus(self.szene.balken(jetzt, thema, werte, info)) if bt > 0 else None
        leer = self.nv12_aus(self.szene.balken_leer(thema)) if bt < 1 else None
        balken = fertig if bt >= 1 else leer if bt <= 0 else self._mische_balken(leer, fertig, bt)
        # Der Bildspeicher kann dieselbe Adresse später erneut erhalten. Daher den
        # fachlichen Schlüssel für sichtbare und leere Balken pro Puffer merken.
        kennung = (self._nv12.get("balken" if bt else "leer", (None,))[0], bt, id(balken))
        if kennung != self._balken_gesetzt.get(id(self.voll)) or 0 < bt < 1:
            self._balken_setzen(balken)
            self._balken_gesetzt[id(self.voll)] = kennung

        self.zustand["blende"] = bool(blende)
        if blende:
            return TAKT_BLENDE
        return TAKT_VIDEO if akt.bewegt else TAKT_STEHEND

    def _wechseln(self, ablauf: list, ueber: float) -> None:
        vorher = self._akt
        self._i += 1
        if self._i >= len(self._abschnitte):
            if len(self._abschnitte) == 1 and isinstance(vorher, Dashboard) and len(ablauf) == 1:
                self._i = 0
                vorher.starten()
                return
            self._abschnitte, self._i = self._aufbauen(ablauf), 0
        self._akt = self._abschnitte[self._i]
        self._akt.starten()
        self._letzter_aufruf = None
        if vorher is not None:
            vorher.beenden()
            if getattr(self._akt, "eingang", None) is not None:
                self._akt.eingang_bild = self.voll.copy()  # z. B. das Foto waechst aus dem Tuerchen
            elif ueber > 0 and (vorher.vollflaeche or self._akt.vollflaeche):
                self._blende = {"voll": self.voll.copy(), "seit": time.monotonic(), "dauer": ueber}
            elif self._letzte_mitte is not None and ueber > 0:
                self._blende = {"mitte": self._letzte_mitte.copy(), "balken_t": vorher.balken_t,
                                "seit": time.monotonic(), "dauer": ueber}
        if self._i + 1 < len(self._abschnitte) and getattr(self._akt, "dauer", None) != 0:
            # Hinter einem unbegrenzten Standbild gibt es keinen nächsten Abschnitt.
            naechster = self._abschnitte[self._i + 1]
            if hasattr(naechster, "vorbereiten"):
                naechster.vorbereiten()
        self.zustand.update(abschnitt=self._akt.name, nr=self._i + 1, von=len(self._abschnitte))
        log.info("Live: %s (%d/%d)", self._akt.name, self._i + 1, len(self._abschnitte))

    def _aufbauen(self, ablauf: list) -> list:
        """Die Abschnitte einer Runde; Videos werden je Runde neu ausgewaehlt (neue Videos kommen dazu)."""
        from .kamera import Kamera
        from .kalender import weihnachtsablauf
        ablauf = weihnachtsablauf(ablauf, date.today(), self._weihnachtstage)
        abschnitte = []
        for element in ablauf:
            typ = element.get("typ")
            if typ == "kamera" and element.get("ansicht") != "panorama":
                abschnitte.append(Kamera(self, element))
            elif typ == "dashboard" and self._thema_fuer_aufbau.get("dashboards", {}).get(element["id"]):
                abschnitte.append(Dashboard(self, element))
            elif typ in ("vollbild", "kamera"):
                abschnitte.append(Stand(self, typ, element.get("dauer", 0)))
            elif typ == "video":
                serie = element.get("serie") or "alle"
                passt = None if serie == "alle" else (lambda s, g=serie: gruppe(s) == g)
                try:
                    videos = quelle.fuer_ablauf(self.liview, passt, element.get("auswahl", "neueste"),
                                                int(element.get("anzahl", 1)), int(element.get("sterne", 0)))
                except Exception:  # noqa: BLE001 - ohne Videos geht es mit dem naechsten Element weiter
                    log.exception("Videos fuer den Ablauf nicht lesbar")
                    videos = []
                beschnitt = HOEHE - self.mh
                oben = min(beschnitt, element.get("schnitt_oben", beschnitt // 4 * 2))
                if element.get("ansicht") == "ganz":
                    oben = None
                abschnitte += [VideoAbschnitt(self, v, oben=oben, tempo=element.get("tempo", 83),
                                              hoehe=self.mh) for v in videos]
            elif typ in ("kalender", "fotos", "tagesvideo"):
                try:
                    abschnitte += self._kalender_abschnitte(element, ablauf, abschnitte)
                except Exception:  # noqa: BLE001 - ohne Kalender geht es mit dem naechsten Element weiter
                    log.exception("Kalender %s nicht lesbar", element.get("ordner"))
        if not abschnitte:  # kein Ablauf oder keine passenden Videos: Kamerabild
            abschnitte = [Kamera(self, {})] if not ablauf else [Stand(self, "kamera", 60)]
        return abschnitte

    def _kalender_abschnitte(self, element: dict, ablauf: list, bisher: list) -> list:
        from . import vollbild  # spaet: vollbild.py baut auf diesem Modul auf
        from .kalender import Kalender
        ordner = element.get("ordner") or ""
        erster = element.get("erster_tag") or next(
            (e.get("erster_tag") for e in ablauf if e.get("typ") == "kalender" and e.get("ordner") == ordner and
             e.get("erster_tag")), "12-01")
        kalender = Kalender(config.MEDIEN, ordner, config.DATEN / "kalender_tueren.json")
        datum = date.today()
        tag = element.get("spieltag") or kalender.tag(datum, erster)
        if element["typ"] == "kalender":
            return [vollbild.KalenderAbschnitt(self, kalender, tag)]
        if element["typ"] == "tagesvideo":
            video = kalender.tagesvideo(tag)
            if video is None:
                return []
            hintergrund = self.szene.hintergrund(self._thema_fuer_aufbau)
            ueber = float(self._thema_fuer_aufbau.get("ueberblendung_s", UEBERBLENDUNG_S) or 0)
            pause = float(element.get("pause_s", 2) or 0)
            clip = vollbild.ClipAbschnitt(self, video, hintergrund, mit_ton=False, tagesvideo=True)
            if pause <= 0:
                return [clip]
            return [vollbild.HintergrundAbschnitt(self, hintergrund, pause + ueber), clip,
                    vollbild.HintergrundAbschnitt(self, hintergrund, pause + ueber)]
        tage = [tag] if element.get("tage", "heute") == "heute" else list(range(1, tag + 1))
        je_tag = [(t, kalender.fotos([t])) for t in tage if t >= 1]
        je_tag = [(t, d) for t, d in je_tag if d]
        if not je_tag:
            log.info("Kalender %s: keine Fotos fuer Tag %s", ordner, ", ".join(map(str, tage)) or "-")
            return []
        hintergrund = self.szene.hintergrund(self._thema_fuer_aufbau)
        vorher = bisher[-1] if bisher and isinstance(bisher[-1], vollbild.KalenderAbschnitt) else None
        # Pause beim Tageswechsel: so lange steht der Hintergrund, die Ueberblendung dorthin kommt dazu
        pause = float(element.get("tageswechsel_s") or 0)
        ueber = float(self._thema_fuer_aufbau.get("ueberblendung_s", UEBERBLENDUNG_S) or 0)
        abschnitte = []
        ton = element.get("clip_ton", "heute")
        heute = kalender.laufender_tag(datum, erster)
        for nr, (fototag, dateien) in enumerate(je_tag):
            mit_ton = ton == "immer" or (ton == "heute" and fototag == heute)
            if nr and pause > 0:
                abschnitte.append(vollbild.HintergrundAbschnitt(self, hintergrund, pause + ueber))
            for datei in dateien:
                if datei.suffix.lower() in vollbild.CLIPS:
                    abschnitte.append(vollbild.ClipAbschnitt(self, datei, hintergrund, mit_ton=mit_ton))
                else:
                    abschnitte.append(vollbild.FotoAbschnitt(self, datei, float(element.get("dauer") or 8),
                                                             hintergrund))
        if isinstance(abschnitte[0], vollbild.FotoAbschnitt):
            abschnitte[0].eingang = vorher  # direkt nach dem Kalender: das Foto waechst aus dem Tuerchen
        return abschnitte

    def _balken_setzen(self, balken: np.ndarray) -> None:
        h = self.oben + self.unten
        by, buv = balken.reshape(-1, BREITE)[:h], balken.reshape(-1, BREITE)[h:]
        self._y[:self.oben], self._y[HOEHE - self.unten:] = by[:self.oben], by[self.oben:]
        self._uv[:self.oben // 2] = buv[:self.oben // 2]
        self._uv[(HOEHE - self.unten) // 2:] = buv[self.oben // 2:]
