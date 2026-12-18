"""Daten fuer die Verwaltungsseite (HA-Ingress): Stand, Themen, Grafikeinheit, Protokoll."""

import base64
import io
import json
import logging
import os
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image

from . import config, gpu, ha, quelle, system
from .kalender import Kalender, BILDER, CLIPS, erster_tag_gueltig, ordner_gueltig
from .sender import gruppe
from .protokoll import PUFFER
from .szene import GROESSE, Szene, cover, speicher_freigeben

log = logging.getLogger("tv_sender.verwaltung")

ENTITAETEN_S = 60
# Senderverzeichnis radio-browser.info (frei, ohne Anmeldung); "all." verteilt auf die Spiegel.
RADIO_BROWSER = "https://all.api.radio-browser.info/json/stations/search"
VORSCHAU = (960, 540)
_mini_sperre = threading.Lock()


@lru_cache(maxsize=32)
def _miniatur(pfad: Path, stand: int) -> bytes | None:
    """Kleines Standbild, je Aenderungsstand zwischengespeichert."""
    try:
        if pfad.suffix.lower() in CLIPS:
            ergebnis = subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-filter_threads", "1", "-threads", "1", "-i", str(pfad),
                 "-frames:v", "1", "-vf", "scale=320:-2", "-threads", "1", "-f", "image2pipe",
                 "-vcodec", "mjpeg", "pipe:1"], capture_output=True, timeout=5, check=True)
            return ergebnis.stdout or None
        if pfad.suffix.lower() in BILDER:
            with Image.open(pfad) as bild:
                bild.thumbnail((320, 180))
                puffer = io.BytesIO()
                bild.convert("RGB").save(puffer, "JPEG", quality=82)
                return puffer.getvalue()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


class Verwaltung:
    def __init__(self, live, liview: Path, themen, sender, hls_root: Path = config.HLS_ROOT):
        self.leistung = None
        self.live = live
        self.liview = liview
        self.themen = themen
        self.sender = sender
        self.hls_root = hls_root
        # Vorschau mit eigener Szene (die des Live-Kanals gehoert seinem Faden), je Aufruf neu,
        # damit ihre Zwischenbilder nicht dauerhaft Speicher belegen
        self._szene_sperre = threading.Lock()
        self._entitaeten: tuple[float, dict] | None = None

    def status(self) -> dict:
        thema = self.themen.aktiv()
        return {
            "version": os.environ.get("TV_SENDER_VERSION", "?"),
            "grafikeinheit": gpu._vaapi,  # None = noch nicht geprueft (erst beim ersten Live-Abruf)
            "live": {**self.live.zustand, "aktiv": self.live.aktiv()},
            "thema": {"id": thema["id"], "name": thema.get("name"),
                      "hintergrund": str(thema["hintergrund_pfad"] or ""),
                      "oben": thema.get("oben"), "unten": thema.get("unten")},
            "kanaele": [{"nr": k.nr, "name": k.name, "titel": k.titel} for k in self.sender.kanaele()],
            "themenkanaele": [{"nr": k.nr, "titel": k.titel, **k.zustand, "aktiv": k.aktiv(),
                               "steuerung": k.steuerung()} for k in self.sender.themenkanaele()],
            "leistung": self.leistung.verlauf() if self.leistung else None,
            "leistung_sensor": self.leistung.sensor if self.leistung else "",
            "speicher": system.speicher(self.hls_root),
            "steuerung": {**self.live.steuerung(), "adresse": f"http://{socket.gethostname()}:{config.PORT}"},
        }

    def diagnose(self) -> dict:
        videos = quelle.zeitraffer(self.liview, 1)
        return gpu.diagnose(videos[-1].pfad if videos else None)

    def probe(self, daten: dict) -> dict:
        """Ein Filtergraph mit festen Eingaben (gpu.probe), fuer die Fehlersuche an der Grafikeinheit."""
        videos = quelle.zeitraffer(self.liview, 1)
        return gpu.probe(daten.get("eingaenge"), daten.get("filter"), daten.get("encoder", "vaapi"),
                         videos[-1].pfad if videos else None)

    def kanal_fuer(self, thema):
        """Kanal fuer die Steuerung: der eigene Kanal des Themas, sonst Live."""
        if thema not in (None, ""):
            tid = self.themen.finden(thema)
            kanal = next((k for k in self.sender.themenkanaele() if k.tid == tid), None)
            if kanal:
                return kanal
        return self.live

    def protokoll(self) -> str:
        return "\n".join(PUFFER.zeilen) + "\n"

    # --- Themen ------------------------------------------------------------

    def entitaeten(self) -> dict:
        """Alle HA-Entitaeten fuer die Auswahl der Werte, eine Minute zwischengespeichert."""
        if not ha.verfuegbar():
            return {"entitaeten": [], "hinweis": "Kein Zugang zu Home Assistant"}
        if self._entitaeten and time.monotonic() - self._entitaeten[0] < ENTITAETEN_S:
            return self._entitaeten[1]
        try:
            liste = [{"id": z["entity_id"],
                      "name": z.get("attributes", {}).get("friendly_name") or z["entity_id"],
                      "einheit": z.get("attributes", {}).get("unit_of_measurement", "")}
                     for z in ha.alle_zustaende() if z.get("entity_id")]
        except Exception as fehler:  # noqa: BLE001 - die Seite zeigt den Hinweis
            log.warning("Entitaeten nicht lesbar: %s", fehler)
            return {"entitaeten": [], "hinweis": f"Home Assistant antwortet nicht: {fehler}"}
        for w in [e for e in liste if e["id"].startswith("weather.")]:  # Tagesvorhersagen dazu
            liste += [{"id": f"{w['id']}#{tag}", "name": f"{w['name']} – {text}", "einheit": "°"}
                      for tag, (_, text) in ha.VORHERSAGEN.items()]
        antwort = {"entitaeten": sorted(liste, key=lambda e: e["id"]), "hinweis": ""}
        self._entitaeten = (time.monotonic(), antwort)
        return antwort

    def serien(self) -> list[dict]:
        """Serien fuer die Video-Elemente im Ablauf (wie die Serienkanaele)."""
        return [{"serie": k.gruppe, "titel": k.titel} for k in self.sender.kanaele() if hasattr(k, "gruppe")]

    def radio_suche(self, text: str) -> dict:
        """Sender im Radio-Browser suchen, die beliebtesten zuerst."""
        text = (text or "").strip()[:80]
        if len(text) < 2:
            return {"sender": [], "hinweis": "Mindestens zwei Zeichen eingeben"}
        abfrage = urllib.parse.urlencode({"name": text, "limit": 30, "hidebroken": "true",
                                          "order": "clickcount", "reverse": "true"})
        kennung = f"tvsender-ha/{os.environ.get('TV_SENDER_VERSION', '?')}"
        try:
            anfrage = urllib.request.Request(f"{RADIO_BROWSER}?{abfrage}", headers={"User-Agent": kennung})
            with urllib.request.urlopen(anfrage, timeout=15) as antwort:
                liste = json.load(antwort)
        except Exception as fehler:  # noqa: BLE001 - die Seite zeigt den Hinweis
            log.warning("Radio-Browser nicht erreichbar: %s", fehler)
            return {"sender": [], "hinweis": f"Radio-Browser nicht erreichbar: {fehler}"}
        sender = [{"name": s.get("name", "").strip(), "url": s.get("url_resolved") or s.get("url"),
                   "codec": s.get("codec", ""), "bitrate": s.get("bitrate", 0), "land": s.get("countrycode", ""),
                   "favicon": s.get("favicon", ""), "uuid": s.get("stationuuid", "")}
                  for s in liste if (s.get("url_resolved") or s.get("url", "")).startswith(("http://", "https://"))]
        return {"sender": sender, "hinweis": "" if sender else "Nichts gefunden"}

    def panorama(self):
        """Kleine Vorschau mit den Abmessungen der Originaldatei für den Ausschnitt."""
        with self._szene_sperre:
            pfad, stand = Szene(self.liview).kameradatei()
            if stand is None:
                return {"fehler": "Noch kein Kamerabild vorhanden."}
            try:
                with Image.open(pfad) as quelle_:
                    w, h = quelle_.size
                    quelle_.thumbnail((1536, 864))
                    puffer = io.BytesIO()
                    quelle_.convert("RGB").save(puffer, "JPEG", quality=87)
                return {"w": w, "h": h, "zeit": datetime.fromtimestamp(stand).strftime("%d.%m. %H:%M"),
                        "jpeg": base64.b64encode(puffer.getvalue()).decode("ascii")}
            except OSError:
                return {"fehler": "Kamerabild nicht lesbar."}

    def ablauf_mini(self, tid: str, parameter: dict) -> bytes | None:
        """Medienvorschau fuer eine noch nicht gespeicherte Ablaufkarte."""
        thema = self.themen.holen(tid)
        art = parameter.get("typ", "vollbild")
        pfad = None
        if art == "vollbild":
            pfad = thema.get("hintergrund_pfad")
        elif art == "video":
            serie = parameter.get("serie", "alle")
            auswahl = parameter.get("auswahl", "neueste")
            # Bei zufaelliger Wiedergabe dient das neueste passende Video als Beispiel.
            if auswahl not in quelle.AUSWAHL or auswahl == "zufall":
                auswahl = "neueste"
            passt = None if serie == "alle" else lambda s: gruppe(s) == serie
            try:
                anzahl = max(1, min(20, int(parameter.get("anzahl", 1))))
                sterne = max(1, min(5, int(parameter.get("sterne", 4))))
                videos = quelle.fuer_ablauf(self.liview, passt, auswahl, anzahl, sterne)
                if videos:
                    pfad = videos[0].pfad
                    poster = self.liview / ".thumbs" / "poster" / f"{pfad.stem}-{int(pfad.stat().st_mtime)}.jpg"
                    if poster.is_file():
                        pfad = poster
            except (OSError, ValueError):
                return None
        elif art in ("kalender", "fotos", "tagesvideo"):
            ordner = parameter.get("ordner", "")
            erster = parameter.get("erster", "12-01")
            if not ordner_gueltig(ordner) or not erster_tag_gueltig(erster):
                return None
            kalender = Kalender(config.MEDIEN, ordner, config.DATEN / "kalender_tueren.json")
            try:
                tag = kalender.tag(datetime.now().date(), erster)
                if art == "kalender":
                    pfad = kalender.stufen().get(tag)
                elif art == "tagesvideo":
                    pfad = kalender.tagesvideo(tag)
                else:
                    tage = [tag] if parameter.get("tage") != "bisher" else list(range(1, tag + 1))
                    pfad = next(iter(kalender.fotos(tage)), None)
            except (OSError, ValueError):
                return None
        if pfad is None:
            return None
        try:
            wurzel = config.MEDIEN if art in ("kalender", "fotos", "tagesvideo") else self.liview
            if art != "vollbild" and not pfad.resolve().is_relative_to(wurzel.resolve()):
                return None
            # Nur eine Videodekodierung gleichzeitig; der Cache ist auf 32 Bilder begrenzt.
            with _mini_sperre:
                return _miniatur(pfad, pfad.stat().st_mtime_ns)
        except OSError:
            return None

    def vorschau(self, tid: str) -> bytes:
        """Das Live-Bild dieses Themas mit aktuellen Werten, verkleinert, als JPEG."""
        thema = self.themen.holen(tid)
        werte = _Werte([e for _, e in (*thema.get("oben", []), *thema.get("unten", []))])
        ablauf = thema.get("ablauf") or []
        art = "hintergrund" if ablauf and ablauf[0].get("typ") == "vollbild" else "kamera"
        bild = self._kalender_vorschau(ablauf[0]) if ablauf and ablauf[0].get("typ") == "kalender" else None
        with self._szene_sperre:
            if bild is None:
                bild = Szene(self.liview).zeichnen(datetime.now().astimezone(), thema, werte, art).resize(VORSCHAU)
        puffer = io.BytesIO()
        bild.save(puffer, "JPEG", quality=85)
        del bild
        speicher_freigeben()
        return puffer.getvalue()


    def _kalender_vorschau(self, element: dict):
        """Kalenderbild von heute (Tuerchen des Tages offen), None ohne Bild."""
        kalender = Kalender(config.MEDIEN, element.get("ordner", ""), config.DATEN / "kalender_tueren.json")
        pfad = kalender.stufen().get(kalender.tag(datetime.now().date(), element.get("erster_tag", "12-01")))
        if not pfad:
            return None
        try:
            with Image.open(pfad) as quelle_:
                return cover(quelle_.convert("RGB"), GROESSE).resize(VORSCHAU)
        except OSError:
            return None


class _Werte:
    """Werte fuer die Vorschau einmal direkt holen (wie ha.Werte, aber ohne Faden)."""

    def __init__(self, entitaeten: list[str]):
        self.daten = {}
        if not ha.verfuegbar():
            return
        for e in entitaeten:
            try:
                self.daten[ha.entitaet(e)] = ha.wert(e)
            except Exception:  # noqa: BLE001 - Wert bleibt dann "–"
                self.daten[ha.entitaet(e)] = None

    def text(self, name: str) -> str:
        return ha.als_text(self.daten.get(ha.entitaet(name)))
