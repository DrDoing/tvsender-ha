"""Optionen des Add-ons laden.

Unter HAOS schreibt der Supervisor sie nach /data/options.json. Lokal zeigt
TV_SENDER_OPTIONS auf eine eigene JSON-Datei.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

OPTIONS_PATH = Path(os.environ.get("TV_SENDER_OPTIONS", "/data/options.json"))
# /tmp ist dank "tmpfs: true" im Arbeitsspeicher; die HLS-Stuecke gehen nicht auf die SSD.
HLS_ROOT = Path(os.environ.get("TV_SENDER_HLS", "/tmp/hls"))
PORT = int(os.environ.get("TV_SENDER_PORT", "8080"))
# Bleibt ueber Neustarts und Updates erhalten (Kanalnummern der Serien).
DATEN = Path(os.environ.get("TV_SENDER_DATEN", "/data"))
# Medienordner von HA (nur lesen); Kalender und Fotos liegen in Unterordnern, im Thema eingestellt.
MEDIEN = Path(os.environ.get("TV_SENDER_MEDIEN", "/media"))


@dataclass(frozen=True)
class Options:
    liview_path: Path
    zeitraffer_anzahl: int
    serien_anzahl: int
    log_level: str
    leistung_sensor: str = ""
    timescale_host: str = "77b2833f-timescaledb"
    timescale_passwort: str = ""


def load(path: Path = OPTIONS_PATH) -> Options:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Options(
        liview_path=Path(raw.get("liview_path", "/media/liview")),
        zeitraffer_anzahl=int(raw.get("zeitraffer_anzahl", 10)),
        serien_anzahl=int(raw.get("serien_anzahl", 7)),
        leistung_sensor=(raw.get("leistung_sensor") or "").strip(),
        timescale_host=raw.get("timescale_host") or "77b2833f-timescaledb",
        timescale_passwort=raw.get("timescale_passwort") or "",
        log_level=raw.get("log_level", "info"),
    )
