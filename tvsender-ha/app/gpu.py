"""Kodieren auf der Grafikeinheit (VAAPI) und Diagnose dazu.

Der Ryzen 5600G hat eine Vega-Grafik mit Video-Encoder; HAOS reicht sie als
/dev/dri/renderD128 ins Add-on (config.yaml: video: true). Ob VAAPI wirklich
geht, haengt von Treiber und ffmpeg-Version ab und wird beim ersten Gebrauch
mit einem kurzen Probelauf geprueft; geht es nicht, kodiert libx264 auf der CPU.

Vertrag mit dem Fernseher wie bei liview: H.264 High@5.1, 3840x2160, 25 fps,
Keyframe alle 2 s, bt709, begrenzte Bitrate.
"""

import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger("tv_sender.gpu")

GERAET = os.environ.get("TV_SENDER_VAAPI", "/dev/dri/renderD128")
BREITE, HOEHE = 3840, 2160
FPS = 25
GOP = 2 * FPS
BITRATE, MAXRATE, BUFSIZE = "8M", "10M", "16M"
FARBE = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
PROBE_TIMEOUT_S = 60

_sperre = threading.Lock()
_vaapi: bool | None = None


def vaapi() -> bool:
    """Geht h264_vaapi? Einmal geprueft, dann gemerkt."""
    global _vaapi
    with _sperre:
        if _vaapi is None:
            ok, text, _ = _probelauf(_hw_init() + [
                "-f", "lavfi", "-i", f"color=c=black:s={BREITE}x{HOEHE}:r={FPS}:d=1",
                "-vf", "format=nv12,hwupload", *_encoder_vaapi(), "-f", "null", "-"])
            _vaapi = ok
            if ok:
                log.info("Kodieren auf der Grafikeinheit (h264_vaapi, %s)", GERAET)
            else:
                log.error("VAAPI nicht nutzbar, kodiere mit libx264 auf der CPU: %s", text)
        return _vaapi


def ebene_kodieren(eingang_fps: int, ton_eingang: list[str] | None = None,
                   ton_ausgabe: list[str] | None = None) -> list[str]:
    """ffmpeg-Argumente: rohe RGB-Bilder (Ebene) von stdin, eingang_fps Bilder/s, auf 25 fps kodiert.

    Die Ebene aendert sich hoechstens einmal pro Sekunde; erst nach dem Hochladen
    auf die Grafikeinheit wird auf 25 fps verdoppelt, so geht jedes Bild nur
    einmal ueber den Speicherbus. ton_eingang ist eine zweite Eingabe (Radio),
    ton_ausgabe der Audio-Encoder dazu.
    """
    eingang = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{BREITE}x{HOEHE}",
               "-framerate", str(eingang_fps), "-i", "pipe:0", *(ton_eingang or [])]
    ton = ["-map", "0:v", "-map", "1:a", *(ton_ausgabe or [])] if ton_eingang else []
    farbe = "scale=in_range=pc:out_range=tv:out_color_matrix=bt709"
    if vaapi():
        return [*_hw_init(), *eingang, "-vf", f"{farbe},format=nv12,hwupload,fps={FPS}", *_encoder_vaapi(), *ton]
    return [*eingang, "-vf", f"{farbe},format=yuv420p,fps={FPS}", *_encoder_x264(), *ton]


def _hw_init() -> list[str]:
    return ["-init_hw_device", f"vaapi=va:{GERAET}", "-filter_hw_device", "va"]


def _encoder_vaapi() -> list[str]:
    return ["-c:v", "h264_vaapi", "-profile:v", "high", "-level", "5.1",
            "-b:v", BITRATE, "-maxrate", MAXRATE, "-bufsize", BUFSIZE,
            "-g", str(GOP), "-bf", "0", *FARBE]


def _encoder_x264() -> list[str]:
    return ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
            "-b:v", BITRATE, "-maxrate", MAXRATE, "-bufsize", BUFSIZE,
            "-g", str(GOP), "-keyint_min", str(GOP), "-sc_threshold", "0",
            "-profile:v", "high", "-level", "5.1", "-pix_fmt", "yuv420p", *FARBE]


def _probelauf(argumente: list[str]) -> tuple[bool, str, float]:
    """ffmpeg kurz laufen lassen: (ok, letzte Zeilen von stderr, Sekunden)."""
    start = time.monotonic()
    try:
        ergebnis = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *argumente],
                                  capture_output=True, text=True, timeout=PROBE_TIMEOUT_S)
        text, ok = ergebnis.stderr, ergebnis.returncode == 0
    except (OSError, subprocess.TimeoutExpired) as fehler:
        text, ok = str(fehler), False
    zeilen = [z for z in text.strip().splitlines() if z.strip()]
    return ok, "\n".join(zeilen[-6:]), round(time.monotonic() - start, 1)


def _befehl(*befehl: str) -> str:
    if not shutil.which(befehl[0]):
        return f"{befehl[0]} fehlt"
    try:
        ergebnis = subprocess.run(list(befehl), capture_output=True, text=True, timeout=30)
        return (ergebnis.stdout + ergebnis.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as fehler:
        return str(fehler)


def diagnose(video: Path | None) -> dict:
    """Was kann die Grafikeinheit? Fuer die Verwaltungsseite, dauert etwa eine halbe Minute."""
    ergebnis: dict = {
        "geraet": GERAET,
        "geraet_da": Path(GERAET).exists(),
        "vainfo": _befehl("vainfo", "--display", "drm", "--device", GERAET),
        "encoder": [z.strip() for z in _befehl("ffmpeg", "-hide_banner", "-encoders").splitlines() if "vaapi" in z],
        "filter": [z.strip() for z in _befehl("ffmpeg", "-hide_banner", "-filters").splitlines() if "vaapi" in z],
        "version": _befehl("ffmpeg", "-hide_banner", "-version").splitlines()[:1],
        "proben": {},
    }
    proben = ergebnis["proben"]
    farbe = f"color=c=0x203040:s={BREITE}x{HOEHE}:r={FPS}:d=5"
    proben["ebene_hochladen_kodieren"] = _probelauf(_hw_init() + [
        "-f", "lavfi", "-i", farbe, "-vf", "format=nv12,hwupload", *_encoder_vaapi(), "-f", "null", "-"])
    proben["x264_vergleich"] = _probelauf([
        "-f", "lavfi", "-i", farbe, "-vf", "format=yuv420p", *_encoder_x264(), "-f", "null", "-"])
    if video is None:
        proben["video"] = (False, "kein liview-Video gefunden", 0.0)
        return ergebnis
    hw_video = ["-hwaccel", "vaapi", "-hwaccel_device", "va", "-hwaccel_output_format", "vaapi",
                "-t", "5", "-i", str(video)]
    proben["video_dekodieren_skalieren"] = _probelauf(_hw_init() + hw_video + [
        "-vf", "scale_vaapi=w=2772:h=1560", *_encoder_vaapi(), "-f", "null", "-"])
    proben["video_ueberlagern_gpu"] = _probelauf(_hw_init() + ["-f", "lavfi", "-i", farbe] + hw_video + [
        "-filter_complex", "[0:v]format=nv12,hwupload[h];[1:v]scale_vaapi=w=2772:h=1560[v];"
                           "[h][v]overlay_vaapi=x=534:y=300",
        *_encoder_vaapi(), "-f", "null", "-"])
    proben["video_ueberlagern_cpu"] = _probelauf(_hw_init() + ["-f", "lavfi", "-i", farbe, "-t", "5", "-i", str(video)] + [
        "-filter_complex", "[1:v]scale=2772:1560[v];[0:v][v]overlay=534:300,format=nv12,hwupload",
        *_encoder_vaapi(), "-f", "null", "-"])
    return ergebnis
