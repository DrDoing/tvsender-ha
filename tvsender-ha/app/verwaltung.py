"""Daten fuer die Verwaltungsseite (HA-Ingress): Stand, Themen, Grafikeinheit, Protokoll."""

import io
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from . import gpu, ha, quelle
from .protokoll import PUFFER
from .szene import Szene

log = logging.getLogger("tv_sender.verwaltung")

ENTITAETEN_S = 60
VORSCHAU = (960, 540)


class Verwaltung:
    def __init__(self, live, liview: Path, themen, sender):
        self.live = live
        self.liview = liview
        self.themen = themen
        self.sender = sender
        # Eigene Szene fuer die Vorschau: die des Live-Kanals gehoert seinem Faden
        self._szene = Szene(liview)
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
        }

    def diagnose(self) -> dict:
        videos = quelle.zeitraffer(self.liview, 1)
        return gpu.diagnose(videos[-1].pfad if videos else None)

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
        antwort = {"entitaeten": sorted(liste, key=lambda e: e["id"]), "hinweis": ""}
        self._entitaeten = (time.monotonic(), antwort)
        return antwort

    def vorschau(self, tid: str) -> bytes:
        """Das Live-Bild dieses Themas mit aktuellen Werten, verkleinert, als JPEG."""
        thema = self.themen.holen(tid)
        werte = _Werte([e for _, e in (*thema.get("oben", []), *thema.get("unten", []))])
        with self._szene_sperre:
            bild = self._szene.zeichnen(datetime.now().astimezone(), thema, werte)
            bild = bild.resize(VORSCHAU)
        puffer = io.BytesIO()
        bild.save(puffer, "JPEG", quality=85)
        return puffer.getvalue()


class _Werte:
    """Werte fuer die Vorschau einmal direkt holen (wie ha.Werte, aber ohne Faden)."""

    def __init__(self, entitaeten: list[str]):
        self.daten = {}
        if not ha.verfuegbar():
            return
        for e in entitaeten:
            try:
                self.daten[ha.entitaet(e)] = ha.zustand(ha.entitaet(e))
            except Exception:  # noqa: BLE001 - Wert bleibt dann "–"
                self.daten[ha.entitaet(e)] = None

    def text(self, name: str) -> str:
        return ha.als_text(self.daten.get(ha.entitaet(name)))
