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
# Wie die liview-Videos (12M VBR, Spitze 25M): mit 8M verpixelten bewegte Videos (Tagesvideos, Clips) sichtbar
BITRATE, MAXRATE, BUFSIZE = "16M", "25M", "32M"
FARBE = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
PROBE_TIMEOUT_S = 60
FARBANGABEN = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"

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


def nv12_kodieren(bild_url: str, ton_eingang: list[str], ton_ausgabe: list[str]) -> list[str]:
    """ffmpeg-Argumente: ganze Bilder (nv12, 3840x2160) mit festen 25 Bildern/s von bild_url.

    bild_url ist eine lokale TCP-Verbindung mit grossem Puffer: 25 x 12 MB/s passen nicht schnell genug
    durch eine Pipe mit 64 KB (0.9.2 auf HAOS: ffmpeg nahm nur etwa 5 Bilder/s ab).

    live.py schickt jedes Bild im Takt von 40 ms (unveraenderte Bilder einfach noch einmal) und holt
    Verspaetungen nach, wie bis 0.8.3. Die rohen Bilder tragen keine Farbangaben; setparams kennzeichnet
    sie als BT.709/begrenzt (so rechnet mischer.nv12). Ohne das will ffmpeg 7.1 hinter hwupload noch
    umrechnen ("Impossible to convert ... hwupload ... auto_scale") und bricht ab (0.9.0/0.9.1 auf HAOS).
    """
    eingang = ["-f", "rawvideo", "-pix_fmt", "nv12", "-s", f"{BREITE}x{HOEHE}", "-framerate", str(FPS),
               "-i", bild_url, *ton_eingang]
    ton = ["-map", "0:v", "-map", "1:a", *ton_ausgabe]
    if vaapi():
        return [*_hw_init(), *eingang, "-vf", f"format=nv12,{FARBANGABEN},hwupload", *_encoder_vaapi(), *ton]
    return [*eingang, "-vf", f"{FARBANGABEN},format=yuv420p", *_encoder_x264(), *ton]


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
    """ffmpeg kurz laufen lassen: (ok, letzte Zeilen von stderr, Sekunden); bei Fehler mehr Zeilen."""
    start = time.monotonic()
    try:
        ergebnis = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *argumente],
                                  capture_output=True, text=True, timeout=PROBE_TIMEOUT_S)
        text, ok = ergebnis.stderr, ergebnis.returncode == 0
    except (OSError, subprocess.TimeoutExpired) as fehler:
        text, ok = str(fehler), False
    alle = text.replace("\r", "\n").splitlines()
    zeilen = [z for z in alle if z.strip() and not z.startswith("frame=")]
    fortschritt = [z for z in alle if z.startswith("frame=")][-1:] if ok else []
    return ok, "\n".join(zeilen[-(4 if ok else 20):] + fortschritt), round(time.monotonic() - start, 1)


def _befehl(*befehl: str) -> str:
    if not shutil.which(befehl[0]):
        return f"{befehl[0]} fehlt"
    try:
        ergebnis = subprocess.run(list(befehl), capture_output=True, text=True, timeout=30)
        return (ergebnis.stdout + ergebnis.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as fehler:
        return str(fehler)


# Feste Eingaben fuer Proben: Testbild, Balken-Ebene mit Transparenz (wie im Live-Bild), Video
def _ebene_rgba() -> str:
    """Durchsichtige 4K-Ebene mit halbdunklen Balken oben und unten (300 px), wie die Szene."""
    return (f"color=c=black@0.0:s={BREITE}x{HOEHE}:r={FPS}:d=5,format=rgba,"
            f"drawbox=x=0:y=0:w={BREITE}:h=300:color=black@0.6:t=fill,"
            f"drawbox=x=0:y={HOEHE - 300}:w={BREITE}:h=300:color=black@0.6:t=fill")


def _eingaben(video: Path | None) -> dict[str, list[str]]:
    farbe = f"color=c=0x203040:s={BREITE}x{HOEHE}:r={FPS}:d=5"
    eingaben = {
        "farbe": ["-f", "lavfi", "-i", farbe],
        "farbe_1fps": ["-f", "lavfi", "-i", f"color=c=0x203040:s={BREITE}x{HOEHE}:r=1:d=5"],
        "ebene": ["-f", "lavfi", "-i", _ebene_rgba()],
    }
    if video is not None:
        eingaben["video"] = ["-hwaccel", "vaapi", "-hwaccel_device", "va", "-hwaccel_output_format", "vaapi",
                             "-t", "5", "-i", str(video)]
        eingaben["video_cpu"] = ["-t", "5", "-i", str(video)]
    return eingaben


def probe(eingaenge: list, filtergraph: str, encoder: str, video: Path | None) -> dict:
    """Ein frei gewaehlter Filter mit festen Eingaben, Ausgabe nur nach -f null (Verwaltung, Diagnose).

    Moeglich sind nur Namen aus _eingaben() und ein Filtergraph; es entsteht keine Datei.
    """
    verfuegbar = _eingaben(video)
    if not isinstance(eingaenge, list) or not 1 <= len(eingaenge) <= 3 or \
            any(e not in verfuegbar for e in eingaenge):
        return {"ok": False, "text": f"Eingaben: 1 bis 3 aus {sorted(verfuegbar)}", "sekunden": 0}
    if not isinstance(filtergraph, str) or not filtergraph or len(filtergraph) > 2000:
        return {"ok": False, "text": "Filtergraph fehlt oder ist zu lang", "sekunden": 0}
    ausgabe = {"vaapi": _encoder_vaapi(), "x264": _encoder_x264(), "roh": ["-c:v", "rawvideo"]}.get(encoder)
    if ausgabe is None:
        return {"ok": False, "text": "Encoder: vaapi, x264 oder roh", "sekunden": 0}
    argumente = [*_hw_init()]
    for name in eingaenge:
        argumente += verfuegbar[name]
    argumente += ["-filter_complex", filtergraph, *ausgabe, "-t", "5", "-f", "null", "-"]
    ok, text, sekunden = _probelauf(argumente)
    return {"ok": ok, "text": text, "sekunden": sekunden}


def diagnose(video: Path | None) -> dict:
    """Was kann die Grafikeinheit? Fuer die Verwaltungsseite, dauert etwa eine Minute."""
    ergebnis: dict = {
        "geraet": GERAET,
        "geraet_da": Path(GERAET).exists(),
        "vainfo": _befehl("vainfo", "--display", "drm", "--device", GERAET),
        "encoder": [z.strip() for z in _befehl("ffmpeg", "-hide_banner", "-encoders").splitlines() if "vaapi" in z],
        "filter": [z.strip() for z in _befehl("ffmpeg", "-hide_banner", "-filters").splitlines() if "vaapi" in z],
        "version": _befehl("ffmpeg", "-hide_banner", "-version").splitlines()[:1],
        "overlay_vaapi_hilfe": _befehl("ffmpeg", "-hide_banner", "-h", "filter=overlay_vaapi")[-1500:],
        "proben": {},
    }
    proben = ergebnis["proben"]
    e = _eingaben(video)
    proben["ebene_hochladen_kodieren"] = _probelauf(_hw_init() + e["farbe"] + [
        "-vf", "format=nv12,hwupload", *_encoder_vaapi(), "-f", "null", "-"])
    # Wie Live: ein Bild pro Sekunde umrechnen und hochladen, erst auf der GPU auf 25 fps
    proben["live_nachbau_1fps"] = _probelauf(_hw_init() + e["farbe_1fps"] + [
        "-vf", f"format=nv12,hwupload,fps={FPS}", *_encoder_vaapi(), "-f", "null", "-"])
    proben["x264_vergleich"] = _probelauf(e["farbe"] + [
        "-vf", "format=yuv420p", *_encoder_x264(), "-f", "null", "-"])
    if video is None:
        proben["video"] = (False, "kein liview-Video gefunden", 0.0)
        return ergebnis
    proben["video_dekodieren_skalieren"] = _probelauf(_hw_init() + e["video"] + [
        "-vf", "scale_vaapi=w=2772:h=1560", *_encoder_vaapi(), "-f", "null", "-"])
    # A: Video auf das Testbild (bisherige Probe, Ausgabeformat ausdruecklich nv12)
    proben["gpu_A_video_auf_bild"] = _probelauf(_hw_init() + e["farbe"] + e["video"] + [
        "-filter_complex", "[0:v]format=nv12,hwupload[h];[1:v]scale_vaapi=w=2772:h=1560:format=nv12[v];"
                           "[h][v]overlay_vaapi=x=534:y=300",
        *_encoder_vaapi(), "-f", "null", "-"])
    # B: der eigentliche Aufbau: Balken-Ebene mit Transparenz ueber dem Video im Vollbild
    proben["gpu_B_ebene_ueber_video"] = _probelauf(_hw_init() + e["video"] + e["ebene"] + [
        "-filter_complex", f"[0:v]scale_vaapi=w={BREITE}:h={HOEHE}:format=nv12[v];[1:v]hwupload[o];"
                           "[v][o]overlay_vaapi=x=0:y=0",
        *_encoder_vaapi(), "-f", "null", "-"])
    # C: wie B, das Video aber auf der CPU dekodiert und hochgeladen (beide Eingaben aus hwupload)
    proben["gpu_C_ebene_ueber_video_hochgeladen"] = _probelauf(_hw_init() + e["video_cpu"] + e["ebene"] + [
        "-filter_complex", f"[0:v]scale={BREITE}:{HOEHE},format=nv12,hwupload[v];[1:v]hwupload[o];"
                           "[v][o]overlay_vaapi=x=0:y=0",
        *_encoder_vaapi(), "-f", "null", "-"])
    proben["cpu_ebene_ueber_video"] = _probelauf(_hw_init() + e["video_cpu"] + e["ebene"] + [
        "-filter_complex", f"[0:v]scale={BREITE}:{HOEHE}[v];[v][1:v]overlay=0:0,format=nv12,hwupload",
        *_encoder_vaapi(), "-f", "null", "-"])
    proben["video_ueberlagern_cpu"] = _probelauf(_hw_init() + e["farbe"] + e["video_cpu"] + [
        "-filter_complex", "[1:v]scale=2772:1560[v];[0:v][v]overlay=534:300,format=nv12,hwupload",
        *_encoder_vaapi(), "-f", "null", "-"])
    return ergebnis
