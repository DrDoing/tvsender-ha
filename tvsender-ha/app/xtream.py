"""Kleine Xtream-Codes-Schnittstelle fuer IPTV-Apps wie IPTV Smarters.

Diese Apps melden sich nicht mit einer M3U-Adresse an, sondern mit Server,
Benutzer und Passwort, und fragen dann player_api.php nach Kategorien und
Kanaelen. Hier gibt es nur Live-Kanaele, eine Kategorie "liview" und keine
Zugangspruefung: jeder Benutzer und jedes Passwort wird angenommen, der
Sender ist ohnehin nur im Heimnetz erreichbar.

Kanal-Adressen: /live/<benutzer>/<passwort>/<nr>.m3u8 (HLS) oder .ts
(durchgehender MPEG-TS-Strom aus den HLS-Stuecken).
"""

import os
import re
import time
from datetime import datetime
from pathlib import Path

API = {"/player_api.php", "/panel_api.php"}
STROM = re.compile(r"^/(?:live/)?[^/]+/[^/]+/(\d+)\.(m3u8|ts)$")
KATEGORIE = "1"
STUECK = re.compile(r"^seg_(\d+)\.ts$", re.M)
# Fuer den TS-Strom: so viele Stuecke vor dem neuesten anfangen, damit der Player puffern kann.
TS_VORLAUF = 2
# Kommt so lange kein neues Stueck, endet der TS-Strom; sonst merkt niemand, dass der Player
# laengst getrennt hat, und der Kanal bleibt fuer ihn wach.
TS_STILLSTAND_S = 60


def api(parameter: dict, host: str, kanaele: list):
    aktion = parameter.get("action", "")
    if not aktion:
        return _anmeldung(parameter, host)
    if aktion == "get_live_categories":
        return [{"category_id": KATEGORIE, "category_name": "liview", "parent_id": 0}]
    if aktion == "get_live_streams":
        kategorie = parameter.get("category_id")
        if kategorie and kategorie != KATEGORIE:
            return []
        return [_kanal(kanal.nr, kanal) for kanal in kanaele]
    if aktion in ("get_short_epg", "get_simple_data_table"):
        return {"epg_listings": []}
    # VOD, Serien und alles Unbekannte: leer
    return []


def kanal_zu(pfad: str, sender):
    """(kanal, endung) fuer eine Xtream-Stream-Adresse, sonst None."""
    treffer = STROM.match(pfad)
    if not treffer:
        return None
    kanal = sender.nummer(int(treffer.group(1)))
    return (kanal, treffer.group(2)) if kanal else None


def ts_strom(schreiben, ordner: Path, lebt=lambda: None, *, beendet=lambda: False, vorlauf=TS_VORLAUF) -> None:
    """Neue HLS-Stuecke nacheinander ausgeben, bis der Player trennt.

    Die Stuecknummern steigen immer (auch ueber Laeufe und Neustarts), also
    reicht es, sich die zuletzt gesendete Nummer zu merken. Trennt der Player,
    wirft `schreiben` einen Verbindungsfehler und beendet die Schleife.
    `lebt` meldet dem Kanal, dass noch jemand zuschaut.
    """
    zuletzt = None
    gesendet = time.monotonic()
    while not beendet() and time.monotonic() - gesendet < TS_STILLSTAND_S:
        lebt()
        try:
            nummern = [int(n) for n in STUECK.findall((ordner / "live.m3u8").read_text(encoding="utf-8"))]
        except OSError:
            nummern = []
        if zuletzt is None and nummern:
            zuletzt = nummern[-vorlauf - 1] if len(nummern) > vorlauf else nummern[0] - 1
        for nummer in nummern:
            if zuletzt is not None and nummer > zuletzt:
                try:
                    daten = (ordner / f"seg_{nummer:06d}.ts").read_bytes()
                except OSError:
                    continue
                schreiben(daten)
                zuletzt = nummer
                gesendet = time.monotonic()
        time.sleep(1)


def _anmeldung(parameter: dict, host: str) -> dict:
    name, _, port = host.partition(":")
    jetzt = datetime.now().astimezone()
    return {
        "user_info": {
            "username": parameter.get("username", ""),
            "password": parameter.get("password", ""),
            "message": "TV-Sender",
            "auth": 1,
            "status": "Active",
            "exp_date": None,
            "is_trial": "0",
            "active_cons": "0",
            "created_at": "0",
            "max_connections": "10",
            "allowed_output_formats": ["m3u8", "ts"],
        },
        "server_info": {
            "url": name,
            "port": port or "80",
            "https_port": "",
            "server_protocol": "http",
            "rtmp_port": "",
            "timezone": os.environ.get("TZ", "UTC"),
            "timestamp_now": int(jetzt.timestamp()),
            "time_now": jetzt.strftime("%Y-%m-%d %H:%M:%S"),
        },
    }


def _kanal(nr: int, kanal) -> dict:
    return {
        "num": nr,
        "name": kanal.titel,
        "stream_type": "live",
        "stream_id": nr,
        "stream_icon": "",
        "epg_channel_id": None,
        "added": "0",
        "category_id": KATEGORIE,
        "category_ids": [int(KATEGORIE)],
        "custom_sid": "",
        "tv_archive": 0,
        "direct_source": "",
        "tv_archive_duration": 0,
    }
