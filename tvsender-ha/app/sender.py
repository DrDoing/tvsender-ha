"""Alle Kanaele mit festen Nummern.

1 = Zeitraffer, 2 = Live. Dazu kommt fuer jede liview-Serie ein eigener Kanal
ab Nummer 3; alle Zeitraum-Renderings ("zeitraum-...") teilen sich einen. Die
Nummern werden unter /data gemerkt, damit DLNA-Skripte und IPTV-Apps sie
behalten, auch wenn spaeter neue Serien dazukommen.

Zeitraffer und Serienkanaele laufen nur, solange jemand zuschaut: Jeder Abruf von Playlist,
Stueck oder TS-Strom haelt sie wach, nach LEERLAUF_S ohne Abruf endet ffmpeg
und ihr Ordner wird geleert. So liegen nicht fuer jede Serie dauernd
4K-Stuecke im Arbeitsspeicher. Alle 10 s raeumt der Sender ausserdem in jedem
Kanal die Stuecke weg, die in keiner Playlist mehr stehen.

Themen mit "eigener_kanal" bekommen ebenfalls einen Kanal (live.ThemenKanal, Nummer unter
"thema-<id>" gemerkt); er entsteht und endet mit der Einstellung im Thema.
"""

import json
import logging
import re
import shutil
import threading
import time
from pathlib import Path

from . import quelle
from .kanal import aufraeumen
from .zeitraffer import Zeitraffer
from .themen import ThemenFehler

log = logging.getLogger("tv_sender.sender")

LEERLAUF_S = 120
# So oft wird index.json nach neuen Serien durchsucht.
AKTUALISIEREN_S = 60
ZEITRAUM = "zeitraum"
GRUPPE = re.compile(r"^[a-z0-9-]+$")


def gruppe(serie: str) -> str:
    return ZEITRAUM if serie.startswith(ZEITRAUM + "-") else serie


def titel(gruppe_: str) -> str:
    return "Zeiträume" if gruppe_ == ZEITRAUM else gruppe_.replace("-", " ").title()


class Abrufkanal:
    """Kanal aus liview-Videos, dessen Zeitraffer-Lauf erst beim Abruf startet und im Leerlauf pausiert."""

    def __init__(self, name: str, titel_: str, nr: int, hls_root: Path, liview: Path, anzahl: int,
                 auswahl=None):
        self.nr = nr
        self.name = name
        self.titel = titel_
        self.ordner = hls_root / self.name
        self._hls_root = hls_root
        self._liview = liview
        self._anzahl = anzahl
        self._auswahl = auswahl
        self._lauf: Zeitraffer | None = None
        self._zuletzt = 0.0
        self._sperre = threading.Lock()

    @property
    def playlist(self) -> Path:
        return self.ordner / "live.m3u8"

    def benutzt(self) -> None:
        with self._sperre:
            self._zuletzt = time.monotonic()
            if self._lauf and self._lauf.is_alive() and not self._lauf.stop.is_set():
                return
            if self._lauf:
                self._lauf.join(15)  # ein pausierender Lauf beendet gerade sein ffmpeg
            # Stuecke eines frueheren Laufs nicht ausliefern, bevor der neue sie loescht
            shutil.rmtree(self.ordner, ignore_errors=True)
            log.info("%s: Kanal startet", self.titel)
            self._lauf = Zeitraffer(self._hls_root, threading.Event(), self._liview, self._anzahl,
                                    self.name, self.titel, self._auswahl)
            self._lauf.start()

    def pruefen(self, beenden: bool = False) -> None:
        with self._sperre:
            if self._lauf and self._lauf.stop.is_set():
                if not self._lauf.is_alive() and self.ordner.exists():
                    # pausiert: die Stuecke braucht niemand mehr, sie liegen im Arbeitsspeicher
                    shutil.rmtree(self.ordner, ignore_errors=True)
                return
            if not self._lauf:
                return
            if beenden or time.monotonic() - self._zuletzt > LEERLAUF_S:
                if not beenden:
                    log.info("%s: niemand schaut zu, Kanal pausiert", self.titel)
                self._lauf.stop.set()



class Serienkanal(Abrufkanal):
    """Kanal fuer eine liview-Serie (alle Zeitraum-Renderings teilen sich einen)."""

    def __init__(self, gruppe_: str, nr: int, hls_root: Path, liview: Path, anzahl: int):
        self.gruppe = gruppe_
        super().__init__(f"serie-{gruppe_}", titel(gruppe_), nr, hls_root, liview, anzahl, self._passt)

    def _passt(self, serie: str) -> bool:
        return gruppe(serie) == self.gruppe


class Sender(threading.Thread):
    def __init__(self, feste: list, hls_root: Path, liview: Path, anzahl: int, daten: Path,
                 stop: threading.Event, themen=None, themenkanal=None):
        super().__init__(name="sender", daemon=True)
        for nr, kanal in enumerate(feste, 1):
            kanal.nr = nr
        self._feste = feste
        self._hls_root = hls_root
        self._liview = liview
        self._anzahl = anzahl
        self._stop = stop
        self._datei = daten / "kanalnummern.json"
        self._nummern: dict[str, int] = self._laden()
        self._serien: dict[str, Serienkanal] = {}
        # Themen als eigene Kanaele: themenkanal(tid) baut einen live.ThemenKanal (aus main.py,
        # damit sender.py nicht live.py importiert)
        self._themen, self._themenkanal = themen, themenkanal
        self._themenkanaele: dict = {}
        self._sperre = threading.Lock()
        self.aktualisieren()

    def kanaele(self) -> list:
        with self._sperre:
            return self._feste + sorted([*self._themenkanaele.values(), *self._serien.values()], key=lambda k: k.nr)

    def themenkanaele(self) -> list:
        with self._sperre:
            return sorted(self._themenkanaele.values(), key=lambda k: k.nr)

    def themen_nummern(self) -> dict[str, int]:
        """Auch deaktivierte Themen behalten ihre reservierte Nummer."""
        with self._sperre:
            return {k.removeprefix("thema-"): nr for k, nr in self._nummern.items()
                    if k.startswith("thema-")}

    def thema_aendern(self, tid: str, daten: dict) -> None:
        """Eine optionale Wunschkanalnummer aus dem Editor kollisionsfrei übernehmen."""
        nr = daten.get("kanalnummer")
        if nr is None:
            self._themen.aendern(tid, daten)
            return
        schluessel = f"thema-{tid}"
        with self._sperre:
            if type(nr) is not int or nr <= len(self._feste) or nr > 2**53 - 1:
                raise ThemenFehler(f"Kanalnummer muss eine gültige ganze Zahl ab {len(self._feste) + 1} sein.")
            if any(k != schluessel and n == nr for k, n in self._nummern.items()):
                raise ThemenFehler(f"Kanalnummer {nr} ist bereits vergeben oder reserviert.")
            self._themen.aendern(tid, daten)
            if self._nummern.get(schluessel) != nr:
                self._nummern[schluessel] = nr
                if tid in self._themenkanaele:
                    self._themenkanaele[tid].nr = nr
                self._speichern()

    def themen_aktualisieren(self) -> None:
        """Kanaele fuer Themen mit "eigener_kanal" anlegen bzw. beenden (nach jeder Aenderung der Themen)."""
        if not self._themen or not self._themenkanal:
            return
        neu = False
        with self._sperre:
            gewollt = set(self._themen.mit_kanal())
            for tid in sorted(gewollt - self._themenkanaele.keys()):
                schluessel = f"thema-{tid}"
                nr = self._nummern.get(schluessel)
                if not nr:
                    nr = max([len(self._feste), *self._nummern.values()]) + 1
                    self._nummern[schluessel] = nr
                    neu = True
                kanal = self._themenkanal(tid)
                kanal.nr = nr
                kanal.start()
                self._themenkanaele[tid] = kanal
                log.info("Kanal %d: Thema %s", nr, kanal.titel)
            for tid in self._themenkanaele.keys() - gewollt:
                kanal = self._themenkanaele.pop(tid)
                log.info("Kanal %d: Thema %s ohne eigenen Kanal", kanal.nr, kanal.titel)
                kanal.stop.set()
            if neu:
                self._speichern()

    def finden(self, name: str):
        return next((k for k in self.kanaele() if k.name == name), None)

    def nummer(self, nr: int):
        return next((k for k in self.kanaele() if k.nr == nr), None)

    def aktualisieren(self) -> None:
        self.themen_aktualisieren()
        try:
            gruppen = {gruppe(s) for s in quelle.serien(self._liview)}
        except Exception:  # noqa: BLE001 - der Sender soll weiterlaufen
            log.exception("Serien nicht lesbar")
            return
        ungueltig = {g for g in gruppen if not GRUPPE.match(g)}
        if ungueltig:
            log.debug("Serien ohne gueltigen Kanalnamen: %s", ", ".join(sorted(ungueltig)))
        gruppen -= ungueltig
        neu = False
        with self._sperre:
            for g in sorted(gruppen - self._serien.keys()):
                nr = self._nummern.get(g)
                if not nr:
                    nr = max([len(self._feste), *self._nummern.values()]) + 1
                    self._nummern[g] = nr
                    neu = True
                self._serien[g] = Serienkanal(g, nr, self._hls_root, self._liview, self._anzahl)
                log.info("Kanal %d: %s", nr, self._serien[g].titel)
            for g in self._serien.keys() - gruppen:
                log.info("Kanal %d: %s hat keine Videos mehr", self._serien[g].nr, self._serien[g].titel)
                self._serien.pop(g).pruefen(beenden=True)
            if neu:
                self._speichern()

    def run(self) -> None:
        letzte = time.monotonic()
        while not self._stop.wait(10):
            if time.monotonic() - letzte >= AKTUALISIEREN_S:
                self.aktualisieren()
                letzte = time.monotonic()
            for kanal in self.kanaele():
                if isinstance(kanal, Abrufkanal):
                    kanal.pruefen()
            frei = sum(aufraeumen(kanal.ordner) for kanal in self.kanaele())
            if frei:
                log.debug("Alte Stuecke geloescht: %.1f MB", frei / 1e6)
        for kanal in self.kanaele():
            if isinstance(kanal, Abrufkanal):
                kanal.pruefen(beenden=True)
        for kanal in self.themenkanaele():
            kanal.stop.set()

    def _laden(self) -> dict[str, int]:
        try:
            return {str(k): int(v) for k, v in json.loads(self._datei.read_text(encoding="utf-8")).items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as exc:
            log.warning("%s nicht lesbar, Kanalnummern beginnen neu: %s", self._datei, exc)
            return {}

    def _speichern(self) -> None:
        tmp = self._datei.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self._nummern, indent=1, sort_keys=True), encoding="utf-8")
            tmp.replace(self._datei)
        except OSError as exc:
            log.warning("Kanalnummern nicht gespeichert: %s", exc)
