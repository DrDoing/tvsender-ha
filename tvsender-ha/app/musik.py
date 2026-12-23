"""Gemeinsame MP3-Bibliothek. Erst geprüfte, vollständige Dateien freigeben."""
import re
import secrets
import subprocess
import threading
import time

from . import config

MAX = 500 * 1024**2
_sperre = threading.Lock()


def ordner():
    return config.DATEN / "musik"


def quelle(pfad):
    return {"musik": pfad.name, "name": pfad.name[17:], "codec": "MP3"}


def datei(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-f0-9]{16}-[\w .()-]{1,80}\.mp3", name):
        raise ValueError("Ungültige Musikdatei")
    pfad = ordner() / name
    if not pfad.is_file() or pfad.is_symlink():
        raise ValueError("Musikdatei fehlt")
    return pfad


def liste():
    return sorted([quelle(p) for p in ordner().glob("*.mp3") if p.is_file() and not p.is_symlink()
                   and re.fullmatch(r"[a-f0-9]{16}-[\w .()-]{1,80}\.mp3", p.name)],
                  key=lambda q: q["name"].casefold())


def beginn(name, groesse):
    if not isinstance(name, str) or not name.lower().endswith(".mp3") or type(groesse) != int or not 0 < groesse <= MAX:
        raise ValueError("Bitte eine MP3 bis 500 MiB auswählen")
    ordner().mkdir(parents=True, exist_ok=True)
    titel = re.sub(r"[^\w .()-]", "_", name[:-4])[:80].strip() or "Musik"
    token = secrets.token_hex(8)
    with _sperre:
        for alt in ordner().glob("*.part"):
            if alt.stat().st_mtime < time.time() - 86400:
                alt.unlink(missing_ok=True)
        (ordner() / f"{token}-{groesse}-{titel}.part").touch(exist_ok=False)
    return {"id": token}


def block(token, position, daten):
    if not re.fullmatch("[a-f0-9]{16}", token) or not daten:
        raise ValueError("Ungültiger Upload")
    with _sperre:
        tmp = next(ordner().glob(f"{token}-*.part"), None)
        if not tmp or tmp.stat().st_size != position:
            raise ValueError("Upload unterbrochen, bitte erneut starten")
        _, groesse, titel = tmp.stem.split("-", 2)
        ende = position + len(daten)
        if ende > int(groesse):
            raise ValueError("Datei zu groß")
        with tmp.open("ab") as f:
            f.write(daten)
        if ende < int(groesse):
            return {"position": ende}
        ziel = ordner() / f"{token}-{titel}.mp3"
        try:
            probe = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                                    "-format_whitelist", "mp3", "-select_streams", "a:0",
                                    "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(tmp)],
                                   capture_output=True, timeout=30)
            if probe.returncode or probe.stdout.strip() != b"mp3":
                raise ValueError("Keine lesbare MP3-Datei")
            tmp.replace(ziel)
        finally:
            tmp.unlink(missing_ok=True)
    return quelle(ziel)
