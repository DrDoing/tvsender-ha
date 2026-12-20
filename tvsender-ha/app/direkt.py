"""Opt-in-Messbild für den TS-Ausgang eines Themenkanals, unabhängig von HLS."""

import logging
import socket
import subprocess
import threading
import time
from datetime import datetime
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .kanal import FONT

log = logging.getLogger("tv_sender.direkt")
FPS = 25
# Pro Verbindung ein eigener Encoder. Keine unbegrenzte Last durch offene Player.
_plaetze = threading.BoundedSemaphore(2)


@lru_cache(maxsize=4)
def _schrift(groesse):
    return ImageFont.truetype(FONT, groesse)


def bild(n, ms):
    im = Image.new("RGB", (1280, 720), "#0c1120")
    d = ImageDraw.Draw(im)
    d.text((64, 64), "TV-Sender   /   Latenztest", "#ffbf56", _schrift(42))
    d.text((1216, 70), "DIREKT   /   25 FPS", "#6be1d2", _schrift(30), anchor="ra")
    d.line((64, 154, 1216, 154), "#36405a", 2)
    uhr = datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S.%f")[:-3]
    d.text((640, 288), uhr, "white", _schrift(146), anchor="mm")
    d.text((64, 410), f"Bild {n:06d}     ·     Licht und Ton alle 2 Sekunden", "#ffbf56", _schrift(36))
    d.rectangle((64, 500, 1215, 585), "#6be1d2" if n % (2 * FPS) < 3 else "#212c44")
    # 16 Bit Bildnummer und 32 Bit Unixzeit in Millisekunden, niedrigstes Bit links.
    code = (n & 65535) | ((ms & 0xffffffff) << 16)
    for i in range(48):
        x = 64 + i * 24
        d.rectangle((x, 620, x + 19, 669), "white" if code & (1 << i) else "#101010")
    return im


def befehl():
    ton = r"aevalsrc=0.075*sin(2*PI*880*t)*lt(mod(t\,2)\,0.12):s=48000"
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-filter_threads", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1280x720", "-r", str(FPS), "-i", "pipe:0",
        "-f", "lavfi", "-i", ton, "-c:v", "libx264", "-threads", "3", "-preset", "ultrafast",
        "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-g", str(FPS), "-bf", "0",
        "-c:a", "aac", "-b:a", "96k", "-muxrate", "6000000", "-muxdelay", "0.1",
        "-muxpreload", "0", "-flush_packets", "1", "-f", "mpegts", "pipe:1",
    ]


def _liefern(prozess, ende, kanal):
    try:
        start = time.monotonic()
        n = 0
        while not kanal.stop.is_set() and not ende.wait(max(0, start + n / FPS - time.monotonic())):
            prozess.stdin.write(bild(n, time.time_ns() // 1_000_000).tobytes())
            n += 1
    except (BrokenPipeError, OSError):
        pass
    finally:
        if not ende.is_set():
            prozess.kill()
        prozess.stdin.close()


def senden(handler, kanal):
    if not _plaetze.acquire(blocking=False):
        return handler.send_error(503, "Beide Teststreams belegt")
    try:
        handler.connection.settimeout(5)
        handler.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with subprocess.Popen(befehl(), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
            ende = threading.Event()
            faden = threading.Thread(target=_liefern, args=(p, ende, kanal), daemon=True)
            faden.start()
            try:
                handler.send_response(200)
                handler.send_header("Content-Type", "video/mp2t")
                handler.send_header("Cache-Control", "no-store")
                handler.end_headers()
                while not kanal.stop.is_set() and (daten := p.stdout.read1(65536)):
                    handler.wfile.write(daten)
                if p.poll() and not kanal.stop.is_set():
                    log.warning("Teststream unerwartet beendet")
            finally:
                ende.set()
                p.kill()
                faden.join(2)
    except (ConnectionError, TimeoutError):
        pass
    finally:
        _plaetze.release()
