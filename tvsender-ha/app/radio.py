"""Ton fuer den Live-Kanal: ein Internetradio, sonst Stille.

Ein eigenes ffmpeg dekodiert den Sender zu rohem PCM (48 kHz, Stereo, s16le),
die Lautstaerke steckt schon darin. Ein Puffer gleicht aus, dass Radio-Server
anfangs einen Schwall schicken und spaeter stocken: Herausgegeben wird genau
im Takt der Uhr, fehlt etwas, wird Stille eingesetzt. So laeuft die Tonspur
auch bei Abbruechen gleichmaessig weiter, und das Bild bleibt davon unberuehrt.

Der Live-ffmpeg holt den Ton ueber eine lokale TCP-Verbindung
(tcp://127.0.0.1:<port>); das geht unter Linux und Windows gleich.

einspielen(pcm, bild_s): Ton eines Clips (gleiches Format) wird im Takt dazugemischt; solange er
laeuft, ist das Radio auf DUCKEN abgesenkt (sanft ueber BLENDE_S ab- und wieder aufgeblendet).
Bild und Ton bekommen im Live-ffmpeg ihre Zeitmarken nur aus der Menge der gesendeten Daten (Bilder bzw.
Abtastwerte). Damit der Clip-Ton zu seinem Bild passt, wird er dort eingefuegt, wo die Bildzeit bild_s
(Zeitmarke des ersten Clip-Bilds) auf der Tonspur liegt: mit Stille davor oder um den Vorlauf gekuerzt.
"""

from __future__ import annotations

import logging
import socket
import subprocess
import threading
import time

import numpy as np

log = logging.getLogger("tv_sender.radio")

RATE = 48000
KANAELE = 2
BYTES_JE_FRAME = 2 * KANAELE
TAKT_S = 0.02
# Hoechstens so viel Ton auf Vorrat; was darueber kommt, wird verworfen (Schwall am Anfang).
PUFFER_MAX_S = 3
NEUSTART_MIN_S, NEUSTART_MAX_S = 5, 120
STANDARD_LAUTSTAERKE = 50
DUCKEN = 0.25    # Radio waehrend eines Clips mit Ton
VERSATZ_MAX_S = 10  # groessere Abweichung zwischen Bild- und Tonzeit wird nicht ausgeglichen
BLENDE_S = 0.5   # so schnell wird das Radio ab- und aufgeblendet


def eingang(port: int) -> list[str]:
    """ffmpeg-Argumente fuer den Ton als zweite Eingabe."""
    return ["-f", "s16le", "-ar", str(RATE), "-ac", str(KANAELE),
            "-i", f"tcp://127.0.0.1:{port}"]


def ausgabe() -> list[str]:
    return ["-c:a", "aac", "-b:a", "128k", "-ar", str(RATE), "-ac", str(KANAELE)]


class Radio:
    """Ein Lauf des Live-Kanals: Sender empfangen, Ton im Takt an ffmpeg geben."""

    def __init__(self, stop: threading.Event):
        self.stop = stop
        self._ende = threading.Event()
        self._sperre = threading.Lock()
        self._puffer = bytearray()
        self._einspielung = bytearray()  # Ton eines Clips, wird dazugemischt
        self._pegel = 1.0                # aktueller Anteil des Radios
        self.geschrieben = 0             # gesendete Abtastwerte = Zeitmarke der Tonspur * RATE
        self._wunsch: tuple[str, int] | None = None   # (url, lautstaerke)
        self._dekoder: subprocess.Popen | None = None
        self.zustand: dict = {"sender": None, "url": None, "laeuft": False, "fehler": None}
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(1)
        self._server.settimeout(1)
        self.port = self._server.getsockname()[1]
        self._faeden = [threading.Thread(target=self._senden, name="radio-senden", daemon=True),
                        threading.Thread(target=self._empfangen, name="radio-empfang", daemon=True)]
        for faden in self._faeden:
            faden.start()

    def einstellen(self, radio: dict | None, lautstaerke) -> None:
        """Sender des Themas; None = Stille. Ein Wechsel startet den Empfang neu."""
        url = (radio or {}).get("url") or None
        if (radio or {}).get("musik"):
            url = "musik:" + radio["musik"]
        try:
            lautstaerke = max(0, min(100, int(lautstaerke)))
        except (TypeError, ValueError):
            lautstaerke = STANDARD_LAUTSTAERKE
        wunsch = (url, lautstaerke) if url else None
        with self._sperre:
            if wunsch == self._wunsch:
                return
            self._wunsch = wunsch
            self._puffer.clear()
            self.zustand.update(sender=(radio or {}).get("name") if url else None, url=url)
        self._dekoder_beenden()  # der Empfangsfaden startet mit den neuen Werten

    def einspielen(self, pcm: bytes, bild_s: float | None = None) -> None:
        """Ton eines Clips (s16le, 48 kHz, Stereo) dazumischen; das Radio wird so lange leiser.

        bild_s: Zeitmarke des ersten Clip-Bilds im Live-Strom; der Ton beginnt an derselben Stelle der Tonspur.
        """
        pcm = pcm[:len(pcm) - len(pcm) % BYTES_JE_FRAME]
        with self._sperre:
            if bild_s is not None:
                versatz = bild_s - self.geschrieben / RATE  # > 0: das Bild liegt spaeter als die Tonspur
                self.zustand["ton_versatz_s"] = round(versatz, 2)
                log.info("Clip-Ton: Bild bei %.2f s, Tonspur bei %.2f s, Versatz %+.2f s",
                         bild_s, self.geschrieben / RATE, versatz)
                if abs(versatz) <= VERSATZ_MAX_S:
                    frames = int(round(versatz * RATE))
                    pcm = bytes(frames * BYTES_JE_FRAME) + pcm if frames > 0 else pcm[-frames * BYTES_JE_FRAME:]
            self._einspielung = bytearray(pcm)

    def beenden(self) -> None:
        self._ende.set()
        self._dekoder_beenden()
        try:
            self._server.close()
        except OSError:
            pass
        for faden in self._faeden:
            faden.join(5)

    def _vorbei(self) -> bool:
        return self._ende.is_set() or self.stop.is_set()

    # --- Ausgabe an den Live-ffmpeg -----------------------------------------

    def _senden(self) -> None:
        verbindung = None
        while not self._vorbei() and verbindung is None:
            try:
                verbindung, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
        if verbindung is None:
            return
        start, geschrieben = time.monotonic(), 0
        try:
            with verbindung:
                while not self._vorbei():
                    faellig = int((time.monotonic() - start) * RATE) - geschrieben
                    if faellig > 0:
                        anzahl = faellig * BYTES_JE_FRAME
                        with self._sperre:
                            stueck = bytes(self._puffer[:anzahl])
                            del self._puffer[:anzahl]
                            clip = bytes(self._einspielung[:anzahl])
                            del self._einspielung[:anzahl]
                        stueck += bytes(anzahl - len(stueck))
                        if clip or self._pegel < 1.0:
                            stueck = self._mischen(stueck, clip)
                        verbindung.sendall(stueck)
                        geschrieben += faellig
                        self.geschrieben = geschrieben
                    time.sleep(TAKT_S)
        except OSError:
            pass  # ffmpeg ist beendet

    def _mischen(self, radio: bytes, clip: bytes) -> bytes:
        """Radio mit gleitendem Pegel (Richtung DUCKEN, solange ein Clip laeuft) plus Ton des Clips."""
        r = np.frombuffer(radio, np.int16).astype(np.float32).reshape(-1, KANAELE)
        ziel = DUCKEN if clip else 1.0
        schritt = 1.0 / (BLENDE_S * RATE) * (1 if ziel > self._pegel else -1)
        pegel = np.clip(self._pegel + schritt * np.arange(1, len(r) + 1, dtype=np.float32),
                        min(self._pegel, ziel), max(self._pegel, ziel))
        self._pegel = float(pegel[-1]) if len(pegel) else self._pegel
        r *= pegel[:, None]
        if clip:
            c = np.frombuffer(clip, np.int16).astype(np.float32).reshape(-1, KANAELE)
            r[:len(c)] += c
        return np.clip(r, -32768, 32767).astype(np.int16).tobytes()

    # --- Empfang des Senders -------------------------------------------------

    def _empfangen(self) -> None:
        pause = NEUSTART_MIN_S
        while not self._vorbei():
            with self._sperre:
                wunsch = self._wunsch
            if not wunsch:
                self.zustand.update(laeuft=False, fehler=None)
                self._ende.wait(0.5)
                continue
            url, lautstaerke = wunsch
            start = time.monotonic()
            self._dekodieren(url, lautstaerke)
            if self._vorbei():
                break
            with self._sperre:
                gewechselt = self._wunsch != wunsch
            if gewechselt:
                pause = NEUSTART_MIN_S
                continue
            if time.monotonic() - start > 60:
                pause = NEUSTART_MIN_S
            log.warning("Radio %s unterbrochen, neuer Versuch in %d s", url, pause)
            self._ende.wait(pause)
            pause = min(pause * 2, NEUSTART_MAX_S)

    def _dekodieren(self, url: str, lautstaerke: int) -> None:
        if url.startswith("musik:"):
            from . import musik
            try:
                url = str(musik.datei(url[6:]))
            except ValueError as fehler:
                self.zustand.update(laeuft=False, fehler=str(fehler))
                return
            optionen = ["-re", "-stream_loop", "-1", "-f", "mp3"]
        else:
            optionen = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "10",
                        "-rw_timeout", "15000000", "-user_agent", "tvsender-ha"]
        befehl = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                  *optionen, "-i", url, "-vn", "-af", f"volume={lautstaerke / 100:.2f}",
                  "-f", "s16le", "-ar", str(RATE), "-ac", str(KANAELE), "pipe:1"]
        try:
            prozess = subprocess.Popen(befehl, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as fehler:
            self.zustand.update(laeuft=False, fehler=str(fehler))
            return
        self._dekoder = prozess
        log.info("Radio: %s, Lautstärke %d %%", url, lautstaerke)
        grenze = PUFFER_MAX_S * RATE * BYTES_JE_FRAME
        erster = True
        while not self._vorbei():
            daten = prozess.stdout.read(4096)
            if not daten:
                break
            if erster:
                self.zustand.update(laeuft=True, fehler=None)
                erster = False
            with self._sperre:
                self._puffer += daten
                if len(self._puffer) > grenze:  # Rest ganzer Frames behalten
                    zuviel = len(self._puffer) - grenze
                    del self._puffer[:zuviel - zuviel % BYTES_JE_FRAME]
        if self._dekoder is prozess:
            self._dekoder = None
        _beenden(prozess)
        fehler = ""
        try:
            fehler = prozess.stderr.read().decode("utf-8", "replace").strip().splitlines()[-1:]
            fehler = fehler[0] if fehler else ""
        except (OSError, ValueError):
            pass
        self.zustand.update(laeuft=False, fehler=fehler or None)

    def _dekoder_beenden(self) -> None:
        prozess, self._dekoder = self._dekoder, None
        _beenden(prozess)


def _beenden(prozess: subprocess.Popen | None) -> None:
    if prozess and prozess.poll() is None:
        prozess.terminate()
        try:
            prozess.wait(5)
        except subprocess.TimeoutExpired:
            prozess.kill()
