"""Werte aus Home Assistant fuer die Balken des Live-Kanals.

Im Add-on ueber den Supervisor (config.yaml: homeassistant_api: true). Am PC
geht es auch direkt: TV_SENDER_HA_URL (z. B. http://<HA-IP>) und
TV_SENDER_HA_TOKEN (langlebiges Zugriffstoken). Uebernommen aus liview/app/ha.py.

Neben gewoehnlichen Entitaeten gibt es Vorhersagen einer Wetter-Entitaet:
"weather.forecast_home#heute" bzw. "#morgen" zeigt Hoechst- und Tiefstwert des
Tages (Aktion weather.get_forecasts, alle 15 min geholt).
"""

import json
import logging
import os
import threading
import time
import urllib.request
from datetime import datetime

log = logging.getLogger("tv_sender.ha")

CORE_API = "http://supervisor/core/api"
# So oft werden die Werte geholt.
WERTE_S = 10
VORHERSAGE_S = 15 * 60
VORHERSAGEN = {"heute": (0, "heute (Höchst/Tiefst)"), "morgen": (1, "morgen (Höchst/Tiefst)")}
WETTER = {
    "clear-night": "klar", "cloudy": "bewölkt", "exceptional": "Unwetter", "fog": "Nebel", "hail": "Hagel",
    "lightning": "Gewitter", "lightning-rainy": "Gewitter, Regen", "partlycloudy": "teils bewölkt",
    "pouring": "Starkregen", "rainy": "Regen", "snowy": "Schnee", "snowy-rainy": "Schneeregen",
    "sunny": "sonnig", "windy": "windig", "windy-variant": "windig, bewölkt",
}
ZUSTAENDE = {"on": "an", "off": "aus", "open": "offen", "closed": "zu", "home": "zu Hause",
             "not_home": "weg", "locked": "verriegelt", "unlocked": "offen"}
_vorhersagen: dict[str, tuple[float, list]] = {}
_vorhersage_sperre = threading.Lock()


def verfuegbar() -> bool:
    return "SUPERVISOR_TOKEN" in os.environ or bool(os.environ.get("TV_SENDER_HA_URL")
                                                   and os.environ.get("TV_SENDER_HA_TOKEN"))


def _holen(pfad: str, timeout: float = 10, daten: dict | None = None):
    if "SUPERVISOR_TOKEN" in os.environ:
        basis, token = CORE_API, os.environ["SUPERVISOR_TOKEN"]
    else:
        basis, token = os.environ["TV_SENDER_HA_URL"].rstrip("/") + "/api", os.environ["TV_SENDER_HA_TOKEN"]
    kopf = {"Authorization": f"Bearer {token}"}
    koerper = None
    if daten is not None:
        koerper, kopf["Content-Type"] = json.dumps(daten).encode("utf-8"), "application/json"
    anfrage = urllib.request.Request(f"{basis}{pfad}", headers=kopf, data=koerper)
    with urllib.request.urlopen(anfrage, timeout=timeout) as antwort:
        return json.load(antwort)


def zustand(entitaet: str) -> dict:
    """state und attributes einer Entitaet."""
    return _holen(f"/states/{entitaet}")


def ereignis(typ: str, daten: dict) -> None:
    """Ein Ereignis in Home Assistant ausloesen (Ausloeser "Ereignis" in Automationen)."""
    if not verfuegbar():
        log.warning("Ereignis %s nicht gesendet: kein Zugang zu Home Assistant", typ)
        return
    try:
        _holen(f"/events/{typ}", daten=daten)
        log.info("Ereignis %s an Home Assistant: %s", typ, daten)
    except Exception as fehler:  # noqa: BLE001
        log.warning("Ereignis %s nicht gesendet: %s", typ, fehler)


def alle_zustaende() -> list[dict]:
    """Alle Entitaeten mit state und attributes (fuer die Auswahl in der Verwaltung)."""
    return _holen("/states", timeout=20)


def entitaet(name: str) -> str:
    """'gw1100a_temperature' -> 'sensor.gw1100a_temperature'; liview hatte manche ohne Domaene gespeichert."""
    return name if "." in name else f"sensor.{name}"


def wert(name: str) -> dict | None:
    """Daten fuer als_text: der Zustand der Entitaet oder eine Tagesvorhersage (name#heute)."""
    name = entitaet(name)
    basis, _, tag = name.partition("#")
    if not tag:
        return zustand(name)
    if tag not in VORHERSAGEN:
        return None
    tage = _vorhersage(basis)
    nr = VORHERSAGEN[tag][0]
    if len(tage) <= nr:
        return None
    t = tage[nr]
    hoch, tief = t.get("temperature"), t.get("templow")
    teile = [f"{_zahl(hoch)}°" if hoch is not None else "", f"{_zahl(tief)}°" if tief is not None else ""]
    return {"state": " / ".join(x for x in teile if x) or "–", "attributes": {}, "fertig": True}


def _vorhersage(wetter: str) -> list:
    with _vorhersage_sperre:
        stand = _vorhersagen.get(wetter)
        if stand and time.monotonic() - stand[0] < VORHERSAGE_S:
            return stand[1]
    antwort = _holen("/services/weather/get_forecasts?return_response", timeout=20,
                     daten={"entity_id": wetter, "type": "daily"})
    tage = (antwort.get("service_response") or {}).get(wetter, {}).get("forecast") or []
    heute = datetime.now().astimezone().date()
    # Manche Dienste liefern den laufenden Tag nicht mehr, sobald er "vorbei" ist; dann ab morgen
    tage = [t for t in tage if _datum(t.get("datetime")) is None or _datum(t.get("datetime")) >= heute]
    with _vorhersage_sperre:
        _vorhersagen[wetter] = (time.monotonic(), tage)
    return tage


def _datum(text):
    try:
        return datetime.fromisoformat(text).astimezone().date()
    except (TypeError, ValueError):
        return None


def _zahl(wert) -> str:
    try:
        return f"{float(wert):.0f}"
    except (TypeError, ValueError):
        return str(wert)


def als_text(daten: dict | None) -> str:
    """Wie liview: Ganzzahlen ganz, sonst eine Nachkommastelle mit Komma, dahinter die Einheit.

    Zeitstempel werden zur Uhrzeit (08:00), Wetterlagen und Schaltzustaende deutsch.
    """
    if not daten or daten.get("state") in (None, "unknown", "unavailable"):
        return "–"
    wert = daten["state"]
    if daten.get("fertig"):
        return wert
    attribute = daten.get("attributes", {})
    einheit = attribute.get("unit_of_measurement", "")
    entitaet_id = daten.get("entity_id", "")
    if attribute.get("device_class") == "timestamp":
        return _uhrzeit(wert)
    if entitaet_id.startswith("weather."):
        return WETTER.get(wert, wert)
    if wert in ZUSTAENDE and not einheit:
        return ZUSTAENDE[wert]
    try:
        zahl = float(wert)
        stellen = 1 if "." in wert and abs(zahl) < 1000 else 0
        text = f"{zahl:.{stellen}f}".replace(".", ",")
    except ValueError:
        text = wert
    return f"{text} {einheit}".strip()


def _uhrzeit(text: str) -> str:
    try:
        zeit = datetime.fromisoformat(text).astimezone()
    except ValueError:
        return text
    jetzt = datetime.now().astimezone()
    if abs((zeit - jetzt).total_seconds()) < 24 * 3600:
        return zeit.strftime("%H:%M")
    return zeit.strftime("%d.%m. %H:%M")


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
                    self.daten[e] = wert(e)
                except Exception as fehler:  # noqa: BLE001 - Wert bleibt dann "–"
                    self.daten[e] = None
                    log.debug("Wert %s nicht lesbar: %s", e, fehler)
            self.stop.wait(WERTE_S)
