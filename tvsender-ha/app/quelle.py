"""Zeitraffer von liview finden.

Vertrag mit liview: /media/liview/index.json, atomar geschrieben, videos[] neueste
zuerst, Pfade relativ zum liview-Ordner. Nur Videos mit gleicher Formatkennung
lassen sich ohne Umwandeln aneinanderhaengen; die Kennung wird nur verglichen.
Solange es noch kein index.json gibt (liview vor 0.3.0), wird der Ordner
videos/ gelesen. Fehlt die Kennung ("unbekannt", Videos vor 0.3.0), bestimmt
ffprobe einen eigenen Formatschluessel.
"""

import json
import logging
import random
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger("tv_sender.quelle")

UNBEKANNT = "unbekannt"
# ffprobe-Ergebnisse je (Pfad, mtime); Videos aendern sich nach dem Umbenennen nicht mehr.
_probe_cache: dict[tuple[Path, float], tuple[str, float] | None] = {}


@dataclass(frozen=True)
class Video:
    pfad: Path
    serie: str
    zeitpunkt: datetime
    dauer_s: float
    format: str
    favorit: bool = False
    sterne: int = 0
    encoder: str | None = None


def zeitraffer(liview: Path, anzahl: int, auswahl: Callable[[str], bool] | None = None) -> list[Video]:
    """Die neuesten `anzahl` Videos eines Formats, aelteste zuerst.

    Das Format ist das, in dem liview gerade kodiert; gibt es davon noch kein
    Video, das des neuesten Videos. `auswahl` beschraenkt auf bestimmte Serien.
    """
    videos, ziel = _aus_index(liview)
    if videos is None:
        videos = _aus_ordner(liview / "videos")
    videos = [_mit_format(v) for v in videos if v.pfad.is_file()]
    videos = [v for v in videos if v.format != UNBEKANNT]
    if not videos:
        return []
    if ziel not in {v.format for v in videos}:
        ziel = max(videos, key=lambda v: v.zeitpunkt).format
    passend = [v for v in videos if v.format == ziel and (auswahl is None or auswahl(v.serie))]
    passend.sort(key=lambda v: v.zeitpunkt, reverse=True)
    return sorted(passend[:anzahl], key=lambda v: v.zeitpunkt)


AUSWAHL = ("neueste", "heute", "gestern", "favoriten", "sterne", "zufall")


def fuer_ablauf(liview: Path, passt: Callable[[str], bool] | None, auswahl: str, anzahl: int,
                sterne: int = 0) -> list[Video]:
    """Videos fuer ein Video-Element im Ablauf eines Themas (tvsender-ha dekodiert sie neu, das Format ist egal).

    neueste / heute / gestern / favoriten / sterne (ab `sterne`) liefern die neuesten passenden, in zeitlicher
    Reihenfolge; zufall eine zufaellige Auswahl in zufaelliger Reihenfolge.
    """
    videos, _ = _aus_index(liview)
    if videos is None:
        videos = _aus_ordner(liview / "videos")
    videos = [v for v in videos if (passt is None or passt(v.serie)) and v.pfad.is_file()]
    heute = datetime.now().astimezone().date()
    tag = {"heute": heute, "gestern": heute - timedelta(days=1)}.get(auswahl)
    if tag is not None:
        videos = [v for v in videos if v.zeitpunkt.astimezone().date() == tag]
    elif auswahl == "favoriten":
        videos = [v for v in videos if v.favorit]
    elif auswahl == "sterne":
        videos = [v for v in videos if v.sterne >= max(1, sterne)]
    anzahl = max(1, anzahl)
    if auswahl == "zufall":
        return random.sample(videos, min(anzahl, len(videos)))
    videos.sort(key=lambda v: v.zeitpunkt, reverse=True)
    return sorted(videos[:anzahl], key=lambda v: v.zeitpunkt)


def serien(liview: Path) -> set[str]:
    """Alle Serien, von denen es Videos im aktuellen Format gibt."""
    return {v.serie for v in zeitraffer(liview, 10**6) if v.serie}


def _mit_format(video: Video) -> Video:
    if video.format != UNBEKANNT and video.dauer_s > 0:
        return video
    info = _ffprobe(video.pfad)
    if info is None:
        return video  # Kennung bekannt, nur die Dauer fehlt: trotzdem verwendbar
    format_, dauer = info
    if video.format != UNBEKANNT:
        format_ = video.format
    return replace(video, format=format_, dauer_s=dauer)


def _aus_index(liview: Path) -> tuple[list[Video] | None, str | None]:
    """Videos und die Kennung, die liview fuer neue Videos verwendet."""
    index = liview / "index.json"
    try:
        raw = json.loads(index.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        log.warning("%s nicht lesbar: %s", index, exc)
        return None, None
    videos = []
    for eintrag in raw.get("videos", []):
        try:
            videos.append(Video(
                pfad=liview / eintrag["pfad"],
                serie=eintrag.get("serie", ""),
                zeitpunkt=datetime.fromisoformat(eintrag["zeitpunkt"]),
                dauer_s=float(eintrag.get("dauer_s") or 0),
                format=eintrag.get("format") or UNBEKANNT,
                favorit=bool(eintrag.get("favorit")),
                sterne=int(eintrag.get("sterne") or 0),
                encoder=eintrag.get("encoder"),
            ))
        except (KeyError, TypeError, ValueError) as exc:
            log.debug("Eintrag in index.json uebersprungen (%s): %s", exc, eintrag)
    return videos, raw.get("format")


def _aus_ordner(ordner: Path) -> list[Video]:
    videos = []
    for datei in ordner.glob("*.mp4"):
        if datei.name.endswith(".part.mp4"):
            continue
        serie = datei.stem.split("_", 1)[1] if "_" in datei.stem else ""
        zeitpunkt = datetime.fromtimestamp(datei.stat().st_mtime).astimezone()
        videos.append(Video(datei, serie, zeitpunkt, 0.0, UNBEKANNT))
    return videos


def _ffprobe(datei: Path) -> tuple[str, float] | None:
    """Formatschluessel aus den Stream-Parametern, die fuer -c copy gleich sein muessen."""
    try:
        schluessel = (datei, datei.stat().st_mtime)
    except OSError:
        return None
    if schluessel not in _probe_cache:
        _probe_cache[schluessel] = _ffprobe_lesen(datei)
    return _probe_cache[schluessel]


def _ffprobe_lesen(datei: Path) -> tuple[str, float] | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name,profile,width,height,r_frame_rate,pix_fmt:format=duration",
             "-of", "json", str(datei)],
            capture_output=True, text=True, timeout=30, check=True,
        )
        raw = json.loads(out.stdout)
        stream = raw["streams"][0]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc:
        log.warning("ffprobe %s: %s", datei.name, exc)
        return None
    schluessel = "-".join(str(stream.get(k, "")) for k in
                          ("codec_name", "profile", "width", "height", "r_frame_rate", "pix_fmt"))
    return f"probe-{schluessel}", float(raw.get("format", {}).get("duration") or 0)
