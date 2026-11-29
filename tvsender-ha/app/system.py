"""Speicher der App fuer die Verwaltung: wer im Container wie viel belegt.

Liest /proc (RSS je Prozess, mit Rolle aus der Befehlszeile) und die cgroup des
Containers (was HAOS der App anrechnet, aufgeteilt in anon, Dateicache und
tmpfs). Ausserhalb von Linux (lokaler Test) gibt es keine Werte.
"""

import os
import shutil
from pathlib import Path

PROC = Path("/proc")
CGROUP_V2 = Path("/sys/fs/cgroup")
CGROUP_V1 = Path("/sys/fs/cgroup/memory")


def _mb(byte: int | None) -> float | None:
    return None if byte is None else round(byte / 2**20, 1)


def _rss_kb(pid: str) -> int | None:
    try:
        for zeile in (PROC / pid / "status").read_text().splitlines():
            if zeile.startswith("VmRSS:"):
                return int(zeile.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _rolle(argumente: list[str]) -> str:
    text = " ".join(argumente)
    if not argumente:
        return "?"
    name = Path(argumente[0]).name
    if name.startswith("python"):
        return "App (Python)"
    if name != "ffmpeg":
        return name
    if "pipe:0" in text and "rawvideo" in text:
        return "ffmpeg Live"
    if "pipe:1" in text and "s16le" in text:
        return "ffmpeg Radio"
    for teil in argumente:
        if teil.endswith("live.m3u8"):
            return "ffmpeg " + Path(teil).parent.name
    return "ffmpeg"


def prozesse() -> list[dict]:
    if not PROC.is_dir():
        return []
    liste = []
    for eintrag in PROC.iterdir():
        if not eintrag.name.isdigit():
            continue
        try:
            argumente = [a for a in (eintrag / "cmdline").read_bytes().decode("utf-8", "replace").split("\0") if a]
        except OSError:
            continue
        rss = _rss_kb(eintrag.name)
        if not argumente or rss is None:
            continue
        liste.append({"pid": int(eintrag.name), "rolle": _rolle(argumente), "rss_mb": round(rss / 1024, 1)})
    return sorted(liste, key=lambda p: -p["rss_mb"])


def _zahl(pfad: Path) -> int | None:
    try:
        text = pfad.read_text().strip()
        return None if text == "max" else int(text)
    except (OSError, ValueError):
        return None


def _stat(pfad: Path) -> dict:
    werte = {}
    try:
        for zeile in pfad.read_text().splitlines():
            teile = zeile.split()
            if len(teile) == 2:
                werte[teile[0]] = int(teile[1])
    except (OSError, ValueError):
        pass
    return werte


def cgroup() -> dict | None:
    """Was der Container belegt; v2 (HAOS) oder v1."""
    if (CGROUP_V2 / "memory.current").is_file():
        stat = _stat(CGROUP_V2 / "memory.stat")
        return {"gesamt_mb": _mb(_zahl(CGROUP_V2 / "memory.current")),
                "grenze_mb": _mb(_zahl(CGROUP_V2 / "memory.max")),
                "anon_mb": _mb(stat.get("anon")), "dateicache_mb": _mb(stat.get("file")),
                "tmpfs_mb": _mb(stat.get("shmem")), "kernel_mb": _mb(stat.get("kernel")),
                "quelle": "cgroup v2"}
    if (CGROUP_V1 / "memory.usage_in_bytes").is_file():
        stat = _stat(CGROUP_V1 / "memory.stat")
        return {"gesamt_mb": _mb(_zahl(CGROUP_V1 / "memory.usage_in_bytes")), "grenze_mb": None,
                "anon_mb": _mb(stat.get("rss")), "dateicache_mb": _mb(stat.get("cache")),
                "tmpfs_mb": _mb(stat.get("shmem")), "kernel_mb": None, "quelle": "cgroup v1"}
    return None


def speicher(hls_root: Path) -> dict:
    try:
        tmp = shutil.disk_usage(hls_root).used if os.name == "posix" else None
    except OSError:
        tmp = None
    return {"container": cgroup(), "prozesse": prozesse(), "hls_mb": _mb(_ordner_bytes(hls_root)),
            "tmp_belegt_mb": _mb(tmp)}


def _ordner_bytes(ordner: Path) -> int | None:
    try:
        return sum(p.stat().st_size for p in ordner.rglob("*") if p.is_file())
    except OSError:
        return None
