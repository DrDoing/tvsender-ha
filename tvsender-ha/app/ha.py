"""Werte aus Home Assistant fuer die Balken des Live-Kanals.

Im Add-on ueber den Supervisor (config.yaml: homeassistant_api: true). Am PC
geht es auch direkt: TV_SENDER_HA_URL (z. B. http://<HA-IP>) und
TV_SENDER_HA_TOKEN (langlebiges Zugriffstoken). Uebernommen aus liview/app/ha.py.
"""

import json
import logging
import os
import threading
import urllib.request

log = logging.getLogger("tv_sender.ha")

CORE_API = "http://supervisor/core/api"
# So oft werden die Werte geholt; die Uhr laeuft davon unabhaengig sekundengenau.
WERTE_S = 10


def verfuegbar() -> bool:
    return "SUPERVISOR_TOKEN" in os.environ or bool(os.environ.get("TV_SENDER_HA_URL")
                                                   and os.environ.get("TV_SENDER_HA_TOKEN"))


def _holen(pfad: str, timeout: float = 10):
    if "SUPERVISOR_TOKEN" in os.environ:
        basis, token = CORE_API, os.environ["SUPERVISOR_TOKEN"]
    else:
        basis, token = os.environ["TV_SENDER_HA_URL"].rstrip("/") + "/api", os.environ["TV_SENDER_HA_TOKEN"]
    anfrage = urllib.request.Request(f"{basis}{pfad}", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(anfrage, timeout=timeout) as antwort:
        return json.load(antwort)


def zustand(entitaet: str) -> dict:
    """state und attributes einer Entitaet."""
    return _holen(f"/states/{entitaet}")


def alle_zustaende() -> list[dict]:
    """Alle Entitaeten mit state und attributes (fuer die Auswahl in der Verwaltung)."""
    return _holen("/states", timeout=20)


def entitaet(name: str) -> str:
    """'gw1100a_temperature' -> 'sensor.gw1100a_temperature'; liview hatte manche ohne Domaene gespeichert."""
    return name if "." in name else f"sensor.{name}"


def als_text(daten: dict | None) -> str:
    """Wie liview: Ganzzahlen ganz, sonst eine Nachkommastelle mit Komma, dahinter die Einheit."""
    if not daten or daten.get("state") in (None, "unknown", "unavailable"):
        return "–"
    wert = daten["state"]
    einheit = daten.get("attributes", {}).get("unit_of_measurement", "")
    try:
        zahl = float(wert)
        stellen = 1 if "." in wert and abs(zahl) < 1000 else 0
        text = f"{zahl:.{stellen}f}".replace(".", ",")
    except ValueError:
        text = wert
    return f"{text} {einheit}".strip()


class Werte(threading.Thread):
    """Holt die Werte im Hintergrund, damit eine langsame Antwort keinen Bildtakt kostet."""

    def __init__(self, stop: threading.Event):
        super().__init__(name="ha-werte", daemon=True)
        self.stop = stop
        self.entitaeten: list[str] = []
        self.daten: dict[str, dict | None] = {}
        self._sperre = threading.Lock()

    def beobachten(self, entitaeten: list[str]) -> None:
        with self._sperre:
            self.entitaeten = [entitaet(e) for e in entitaeten]

    def text(self, name: str) -> str:
        return als_text(self.daten.get(entitaet(name)))

    def run(self) -> None:
        if not verfuegbar():
            log.warning("Kein Zugang zu Home Assistant; die Balken zeigen keine Werte")
            return
        while not self.stop.is_set():
            with self._sperre:
                liste = list(self.entitaeten)
            for e in liste:
                try:
                    self.daten[e] = zustand(e)
                except Exception as fehler:  # noqa: BLE001 - Wert bleibt dann "–"
                    self.daten[e] = None
                    log.debug("Wert %s nicht lesbar: %s", e, fehler)
            self.stop.wait(WERTE_S)
