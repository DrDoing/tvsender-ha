"""Themen fuer den Live-Kanal: Hintergrundbild und Werte in den Balken.

Ablage unter /data (bleibt bei Updates erhalten, ist im HA-Backup):
  /data/themen.json            {"aktiv": id, "themen": {id: {...}}, "dashboards": {id: {...}}}
  /data/themen/<id>/original.jpg     hochgeladenes Bild (gedreht, lange Seite <= 6000 px)
  /data/themen/<id>/hintergrund.jpg  daraus 3840x2160, Ausschnitt nach "lage" (0..1)

Ein Thema: {"name", "hintergrund", "original", "lage", "oben": [[name, entitaet]],
"unten": [...], "radio": {"name", "url", ...} oder null, "lautstaerke": 0..100,
"ablauf": [{"typ": "dashboard", "id": id, "dauer": s, "design": {...}, "titel": str}
           | {"typ": "vollbild"|"kamera", "dauer": s} | {"typ": "video", "serie", "auswahl", "anzahl", "sterne"}
           | {"typ": "kalender", "ordner", "erster_tag"} | {"typ": "fotos", "ordner", "tage", "dauer", "tageswechsel_s"}],
"ueberblendung_s": s, "balken": true|false (Uhr und Werte oben und unten),
"eigener_kanal": true|false (das Thema laeuft als eigener Kanal, unabhaengig von Live)}.
Ohne Ablauf zeigt Live dauerhaft das Kamerabild (mischer.py); Kalender und Fotos: kalender.py.
Oben passen hoechstens 2 Werte in den Balken, unten 6.

Beim ersten Start entsteht das Thema "standard": Hintergrund ist hintergrund.jpg
von liview-ha. Aeltere liview-Versionen schrieben dazu live_hintergrund,
live_oben und live_unten in optionen.json; stehen sie dort, werden sie uebernommen.
"""

import copy
import io
import json
import logging
import re
import secrets
import shutil
import threading
from pathlib import Path

from PIL import Image, ImageOps

from .szene import GROESSE, cover

log = logging.getLogger("tv_sender.themen")

STANDARD = "standard"
ID_MUSTER = re.compile(r"^[a-z0-9_-]{1,40}$")
GRENZEN = {"oben": 2, "unten": 6}
ORIGINAL_MAX = 6000
HINTERGRUND = "hintergrund.jpg"
ORIGINAL = "original.jpg"
LAUTSTAERKE = 50
RADIO_FELDER = ("name", "url", "codec", "bitrate", "land", "favicon", "uuid")
ABLAUF_MAX = 20
TYPEN = ("dashboard", "vollbild", "kamera", "video", "kalender", "fotos", "tagesvideo")
FOTO_TAGE = ("heute", "bisher")
SERIE_MUSTER = re.compile(r"^[a-z0-9-]{1,60}$")


class ThemenFehler(ValueError):
    """Ungueltige Eingabe; der Text geht so an die Verwaltungsseite."""


class Themen:
    def __init__(self, daten: Path, liview: Path):
        self.datei = daten / "themen.json"
        self.ordner = daten / "themen"
        self._liview = liview
        self._sperre = threading.RLock()
        self._stand = self._laden()

    # --- Lesen -------------------------------------------------------------

    def aktiv(self) -> dict:
        """Das aktive Thema mit id und Pfad des Hintergrunds (None, wenn keiner da ist)."""
        with self._sperre:
            tid = self._stand["aktiv"]
            if tid not in self._stand["themen"]:
                tid = next(iter(self._stand["themen"]))
            return self._mit_pfad(tid)

    def holen(self, tid: str) -> dict:
        with self._sperre:
            self._pruefen(tid)
            return self._mit_pfad(tid)

    def finden(self, text) -> str:
        """id eines Themas aus id oder Name (Gross-/Kleinschreibung egal)."""
        text = str(text or "").strip()
        with self._sperre:
            if text in self._stand["themen"]:
                return text
            for tid, thema in self._stand["themen"].items():
                if str(thema.get("name", "")).strip().lower() == text.lower():
                    return tid
        raise ThemenFehler(f"Thema {text!r} gibt es nicht")

    def liste(self) -> dict:
        with self._sperre:
            themen = []
            for tid, thema in self._stand["themen"].items():
                eintrag = {"design": thema.get("design", {}), "id": tid, "name": thema.get("name", tid), "lage": thema.get("lage", 0.5),
                           "oben": thema.get("oben", []), "unten": thema.get("unten", []),
                           "radio": thema.get("radio"), "lautstaerke": thema.get("lautstaerke", LAUTSTAERKE),
                           "ablauf": thema.get("ablauf", []), "ueberblendung_s": thema.get("ueberblendung_s", 2.0),
                           "hoehe_oben": thema.get("hoehe_oben", 300), "hoehe_unten": thema.get("hoehe_unten", 300),
                           "balken": thema.get("balken", True), "eigener_kanal": thema.get("eigener_kanal", False),
                           "hintergrund": bool(self._mit_pfad(tid)["hintergrund_pfad"]),
                           "format": self._format(tid, thema)}
                if thema.get("latenztest"):
                    eintrag["latenztest"] = True
                themen.append(eintrag)
            return {"aktiv": self._stand["aktiv"], "grenzen": GRENZEN, "dashboards": copy.deepcopy(self._stand.get("dashboards", {})), "themen": themen}

    def mit_kanal(self) -> list[str]:
        """ids der Themen, die als eigener Kanal laufen."""
        with self._sperre:
            return [tid for tid, thema in self._stand["themen"].items() if thema.get("eigener_kanal")]

    def timescale_vorlagen(self):
        """Create the initial dashboard library once, without changing any themes."""
        from .timescale import VORLAGEN
        with self._sperre:
            if self._stand.get("timescale_vorlagen"):
                return
            alt = self._stand
            self._stand = copy.deepcopy(alt)
            dashboards = self._stand.setdefault("dashboards", {})
            for messreihe, (name, einheit, _) in VORLAGEN.items():
                dashboards.setdefault("timescale-"+messreihe, dashboard_pruefen(dict(
                    name=name+" (TimescaleDB)", vorlage="timescale", messreihe=messreihe,
                    zeitraum="7d" if einheit in ("kWh", "Quelle") else "24h", sensoren=[])))
            self._stand["timescale_vorlagen"] = True
            try:
                self._speichern(streng=True)
            except ThemenFehler:
                self._stand = alt
                raise

    def _mit_pfad(self, tid: str) -> dict:
        thema = copy.deepcopy(self._stand["themen"][tid])
        bild = self.ordner / tid / thema.get("hintergrund", "")
        thema["id"] = tid
        thema["hintergrund_pfad"] = bild if thema.get("hintergrund") and bild.is_file() else None
        bibliothek = self._stand.get("dashboards", {})
        for e in thema.get("ablauf", []):
            if e["typ"] == "dashboard":
                thema.setdefault("dashboards", {})[e["id"]] = bibliothek.get(e["id"])
        return thema

    def dashboard(self, daten):
        with self._sperre:
            alt = self._stand.get("dashboards", {})
            neu = dict(alt)
            did = daten.get("id")
            if did is not None and (not isinstance(did, str) or did not in alt):
                raise ThemenFehler("Dashboard nicht gefunden")
            if daten.get("loeschen"):
                if not did or any(e.get("id") == did and e["typ"] == "dashboard"
                                  for t in self._stand["themen"].values() for e in t.get("ablauf", [])):
                    raise ThemenFehler("Dashboard wird noch verwendet")
                del neu[did]
            else:
                did = did or secrets.token_hex(8)
                neu[did] = dashboard_pruefen(daten)
            self._stand["dashboards"] = neu
            try:
                self._speichern(streng=True)
            except ThemenFehler:
                self._stand["dashboards"] = alt
                raise
            return did

    def _format(self, tid: str, thema: dict) -> list | None:
        """Breite und Hoehe des Originals; daraus sieht die Seite, ob es etwas zu verschieben gibt."""
        name = thema.get("original") or thema.get("hintergrund")
        if not name:
            return None
        try:
            with Image.open(self.ordner / tid / name) as bild:
                return list(bild.size)
        except OSError:
            return None

    # --- Aendern -----------------------------------------------------------

    def anlegen(self, name: str, von: str | None = None) -> str:
        name = _name(name)
        with self._sperre:
            tid = "t" + secrets.token_hex(3)
            while tid in self._stand["themen"]:
                tid = "t" + secrets.token_hex(3)
            if von:
                self._pruefen(von)
                thema = copy.deepcopy(self._stand["themen"][von])
                quelle = self.ordner / von
                if quelle.is_dir():
                    shutil.copytree(quelle, self.ordner / tid)
            else:
                thema = {"hintergrund": "", "original": "", "lage": 0.5, "oben": [], "unten": [],
                         "radio": None, "lautstaerke": LAUTSTAERKE}
            thema.pop("latenztest", None)
            thema["name"] = name
            self._stand["themen"][tid] = thema
            self._speichern()
        log.info("Thema %s angelegt (%s)%s", name, tid, f" als Kopie von {von}" if von else "")
        return tid

    def aendern(self, tid: str, daten: dict) -> None:
        with self._sperre:
            self._pruefen(tid)
            thema = self._stand["themen"][tid]
            neu = dict(thema)
            if "name" in daten:
                neu["name"] = _name(daten["name"])
            for seite, grenze in GRENZEN.items():
                if seite in daten:
                    neu[seite] = _werte(daten[seite], seite, grenze)
            if "radio" in daten:
                neu["radio"] = _radio(daten["radio"])
            for feld in ("hoehe_oben", "hoehe_unten"):
                wert = daten.get(feld, neu.get(feld, 300))
                if type(wert) is not int or wert < 0 or wert % 2:
                    raise ThemenFehler("Balkenhöhen müssen gerade, nichtnegative Pixelzahlen sein.")
                neu[feld] = wert
            summe = neu["hoehe_oben"] + neu["hoehe_unten"]
            if summe > 2156:
                raise ThemenFehler("Für die Bildmitte müssen mindestens vier Pixel übrig bleiben.")
            if "ablauf" in daten:
                neu["ablauf"] = _ablauf(daten["ablauf"], summe)
                for e in neu["ablauf"]:
                    if e["typ"] == "dashboard" and e["id"] not in self._stand.get("dashboards", {}):
                        raise ThemenFehler("Bitte ein vorhandenes Dashboard auswählen")
            if "design" in daten:
                neu["design"] = design_pruefen(daten["design"])
            if "latenztest" in daten:
                if type(daten["latenztest"]) is not bool:
                    raise ThemenFehler("Latenztest erwartet einen Schalter")
                neu["latenztest"] = daten["latenztest"]
            for schalter in ("balken", "eigener_kanal"):
                if schalter in daten:
                    neu[schalter] = bool(daten[schalter])
            if "ueberblendung_s" in daten:
                try:
                    neu["ueberblendung_s"] = round(max(0.0, min(10.0, float(daten["ueberblendung_s"]))), 1)
                except (TypeError, ValueError):
                    raise ThemenFehler("Überblendung muss eine Zahl von 0 bis 10 sein") from None
            if "lautstaerke" in daten:
                try:
                    neu["lautstaerke"] = max(0, min(100, int(daten["lautstaerke"])))
                except (TypeError, ValueError):
                    raise ThemenFehler("Lautstärke muss eine Zahl von 0 bis 100 sein") from None
            lage = daten.get("lage")
            if lage is not None:
                try:
                    lage = min(1.0, max(0.0, float(lage)))
                except (TypeError, ValueError):
                    raise ThemenFehler("Lage muss eine Zahl von 0 bis 1 sein") from None
            self._stand["themen"][tid] = neu
            if lage is not None and lage != thema.get("lage", 0.5):
                neu["lage"] = lage
                self._zuschneiden(tid)
            try:
                self._speichern(streng=True)
            except ThemenFehler:
                self._stand["themen"][tid] = thema
                raise

    def hintergrund_setzen(self, tid: str, daten: bytes) -> None:
        if not daten:
            raise ThemenFehler("Kein Bild empfangen")
        try:
            with Image.open(io.BytesIO(daten)) as quelle:
                bild = ImageOps.exif_transpose(quelle).convert("RGB")
        except (OSError, Image.DecompressionBombError) as fehler:
            raise ThemenFehler(f"Bild nicht lesbar: {fehler}") from None
        bild.thumbnail((ORIGINAL_MAX, ORIGINAL_MAX), Image.Resampling.LANCZOS)
        with self._sperre:
            self._pruefen(tid)
            ordner = self.ordner / tid
            ordner.mkdir(parents=True, exist_ok=True)
            for alt in ordner.iterdir():  # z. B. hintergrund.png aus liview
                if alt.name not in (ORIGINAL, HINTERGRUND):
                    alt.unlink(missing_ok=True)
            _jpeg(bild, ordner / ORIGINAL, 92)
            thema = self._stand["themen"][tid]
            thema.update(original=ORIGINAL, lage=0.5)
            self._zuschneiden(tid)
            self._speichern()
        log.info("Thema %s: neuer Hintergrund %dx%d", thema.get("name"), bild.width, bild.height)

    def loeschen(self, tid: str) -> None:
        with self._sperre:
            self._pruefen(tid)
            if tid == self._stand["aktiv"]:
                raise ThemenFehler("Das aktive Thema kann nicht gelöscht werden")
            if len(self._stand["themen"]) < 2:
                raise ThemenFehler("Das letzte Thema kann nicht gelöscht werden")
            name = self._stand["themen"].pop(tid).get("name")
            shutil.rmtree(self.ordner / tid, ignore_errors=True)
            self._speichern()
        log.info("Thema %s gelöscht", name)

    def aktivieren(self, tid: str) -> None:
        with self._sperre:
            self._pruefen(tid)
            self._stand["aktiv"] = tid
            self._speichern()
        log.info("Aktives Thema: %s", self._stand["themen"][tid].get("name"))

    def _zuschneiden(self, tid: str) -> None:
        """hintergrund.jpg aus dem Original neu schneiden (unter der Sperre aufrufen)."""
        thema = self._stand["themen"][tid]
        ordner = self.ordner / tid
        if not thema.get("original") and thema.get("hintergrund"):
            # Thema aus 0.7.0: das uebernommene Bild wird zum Original
            alt = ordner / thema["hintergrund"]
            if alt.is_file():
                ziel = ordner / ("original" + alt.suffix.lower())
                alt.replace(ziel)
                thema["original"] = ziel.name
        if not thema.get("original"):
            return
        try:
            with Image.open(ordner / thema["original"]) as quelle:
                bild = cover(quelle.convert("RGB"), GROESSE, thema.get("lage", 0.5))
        except OSError as fehler:
            raise ThemenFehler(f"Original nicht lesbar: {fehler}") from None
        _jpeg(bild, ordner / HINTERGRUND, 90)
        thema["hintergrund"] = HINTERGRUND

    def _pruefen(self, tid: str) -> None:
        if not isinstance(tid, str) or not ID_MUSTER.match(tid) or tid not in self._stand["themen"]:
            raise ThemenFehler(f"Thema {tid!r} gibt es nicht")

    # --- Datei -------------------------------------------------------------

    def _laden(self) -> dict:
        try:
            stand = json.loads(self.datei.read_text(encoding="utf-8"))
            if stand.get("themen"):
                return stand
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as fehler:
            log.warning("%s nicht lesbar, Standardthema wird neu angelegt: %s", self.datei, fehler)
        self._stand = {"aktiv": STANDARD, "themen": {STANDARD: self._aus_liview()}}
        self._speichern()
        return self._stand

    def _aus_liview(self) -> dict:
        thema = {"name": "Standard", "hintergrund": "", "oben": [], "unten": []}
        try:
            optionen = json.loads((self._liview / "optionen.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            optionen = {}
        for seite in ("oben", "unten"):
            thema[seite] = [[w.get("name", ""), w.get("entity", "")] for w in optionen.get(f"live_{seite}", [])
                            if isinstance(w, dict) and w.get("entity")][:GRENZEN[seite]]
        quelle = Path(optionen.get("live_hintergrund") or self._liview / "hintergrund.jpg")
        if quelle.is_file():
            ziel = self.ordner / STANDARD / ("hintergrund" + quelle.suffix.lower())
            try:
                ziel.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(quelle, ziel)
                thema["hintergrund"] = ziel.name
            except OSError as fehler:
                log.warning("Hintergrund %s nicht uebernommen: %s", quelle, fehler)
        log.info("Thema Standard aus liview uebernommen: Hintergrund %s, %d Werte oben, %d unten",
                 thema["hintergrund"] or "keiner", len(thema["oben"]), len(thema["unten"]))
        return thema

    def _speichern(self, streng=False) -> None:
        tmp = self.datei.with_suffix(".tmp")
        try:
            self.datei.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self._stand, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.datei)
        except OSError as fehler:
            if streng:
                raise ThemenFehler("Konfiguration konnte nicht gespeichert werden") from fehler
            log.warning("Themen nicht gespeichert: %s", fehler)


def _name(name) -> str:
    name = str(name or "").strip()
    if not name:
        raise ThemenFehler("Das Thema braucht einen Namen")
    return name[:60]


def _werte(liste, seite: str, grenze: int) -> list:
    if not isinstance(liste, list):
        raise ThemenFehler(f"Werte {seite}: Liste erwartet")
    werte = []
    for eintrag in liste:
        if not (isinstance(eintrag, (list, tuple)) and len(eintrag) == 2):
            raise ThemenFehler(f"Werte {seite}: [Name, Entität] erwartet")
        name, entitaet = (str(x or "").strip() for x in eintrag)
        if entitaet:
            werte.append([name[:40], entitaet[:120]])
    if len(werte) > grenze:
        raise ThemenFehler(f"Werte {seite}: höchstens {grenze}")
    return werte


def _ablauf(liste, beschnitt=600) -> list:
    from .quelle import AUSWAHL  # spaet, damit themen.py ohne quelle.py testbar bleibt
    if not isinstance(liste, list):
        raise ThemenFehler("Ablauf: Liste erwartet")
    if len(liste) > ABLAUF_MAX:
        raise ThemenFehler(f"Ablauf: höchstens {ABLAUF_MAX} Elemente")
    ablauf = []
    for nr, e in enumerate(liste, 1):
        if not isinstance(e, dict) or e.get("typ") not in TYPEN:
            raise ThemenFehler(f"Ablauf, Element {nr}: Typ {', '.join(TYPEN)} erwartet")
        try:
            if e["typ"] == "dashboard":
                ablauf.append(dict(typ="dashboard", id=str(e.get("id", "")),
                                   titel=str(e.get("titel", "")).strip()[:80],
                                   design=design_pruefen(e.get("design", {})),
                                   dauer=max(0, min(3600, int(e.get("dauer", 20))))))
                continue
            if e["typ"] == "kamera":
                ansicht = e.get("ansicht", "nativ")
                richtung = e.get("richtung", "wechselnd")
                bewegung = e.get("bewegung", "sanft")
                x, y = float(e.get("x", 50)), float(e.get("y", 50))
                form = e.get("form", "proportional")
                effekt = e.get("effekt", "ausblenden")
                breite = int(e.get("breite", 3840))
                hoehe = int(e.get("hoehe", 1560))
                if (form not in ("proportional", "frei") or effekt not in ("ausblenden", "transparent", "spiegel", "schwarz", "dehnen")
                        or not 960 <= breite <= 65536 or not 4 <= hoehe <= 65536):
                    raise ThemenFehler(f"Ablauf, Element {nr}: Ungültige Ausschnittgröße oder Darstellung")
                weg = int(e.get("weg", 400))
                if (ansicht not in ("nativ", "panorama") or richtung not in ("aus", "links", "rechts", "wechselnd")
                        or bewegung not in ("sanft", "linear") or not 0 <= x <= 100 or not 0 <= y <= 100
                        or not 100 <= weg <= 3840 or weg % 2):
                    raise ThemenFehler(f"Ablauf, Element {nr}: Ungültiger Kameraausschnitt oder Schwenk")
                ablauf.append(dict(typ="kamera", dauer=max(0, min(3600, int(e.get("dauer") or 0))),
                                   ansicht=ansicht, richtung=richtung, bewegung=bewegung, x=x, y=y, weg=weg,
                                   form=form, effekt=effekt, breite=breite, hoehe=hoehe))
                continue
            if e["typ"] == "vollbild":
                ablauf.append({"typ": e["typ"], "dauer": max(0, min(3600, int(e.get("dauer") or 0)))})
                continue
            if e["typ"] in ("kalender", "fotos", "tagesvideo"):
                ablauf.append(_kalender_element(e, nr))
                continue
            serie = str(e.get("serie") or "alle")
            auswahl = str(e.get("auswahl") or "neueste")
            if serie != "alle" and not SERIE_MUSTER.match(serie):
                raise ThemenFehler(f"Ablauf, Element {nr}: unbekannte Serie {serie!r}")
            if auswahl not in AUSWAHL:
                raise ThemenFehler(f"Ablauf, Element {nr}: Auswahl {', '.join(AUSWAHL)}")
            ansicht = e.get("ansicht", "nativ")
            oben = int(e.get("schnitt_oben", beschnitt // 4 * 2))
            tempo = int(e.get("tempo", 83))
            if ansicht not in ("nativ", "ganz") or not 0 <= oben <= beschnitt or oben % 2:
                raise ThemenFehler(f"Ablauf, Element {nr}: Ungültiger Videoausschnitt")
            if tempo not in (50, 75, 83, 100):
                raise ThemenFehler(f"Ablauf, Element {nr}: Ungültiges Videotempo")
            ablauf.append({"typ": "video", "serie": serie, "auswahl": auswahl,
                           "ansicht": ansicht, "schnitt_oben": oben, "tempo": tempo,
                           "anzahl": max(1, min(20, int(e.get("anzahl") or 1))),
                           "sterne": max(1, min(5, int(e.get("sterne") or 1)))})
        except ThemenFehler:
            raise
        except (TypeError, ValueError):
            raise ThemenFehler(f"Ablauf, Element {nr}: Zahl erwartet") from None
    return ablauf


def _kalender_element(e: dict, nr: int) -> dict:
    from .kalender import erster_tag_gueltig, ordner_gueltig
    ordner = str(e.get("ordner") or "").strip().strip("/")
    if not ordner_gueltig(ordner):
        raise ThemenFehler(f"Ablauf, Element {nr}: Ordner unter /media angeben, z. B. adventskalender")
    if e["typ"] == "kalender":
        erster = str(e.get("erster_tag") or "12-01").strip()
        if not erster_tag_gueltig(erster):
            raise ThemenFehler(f"Ablauf, Element {nr}: erster Tag als MM-TT, z. B. 12-01")
        element = {"typ": "kalender", "ordner": ordner, "erster_tag": erster}
        modus = e.get("weihnachten", "aus")
        if modus != "aus":
            anzahl = e.get("zufallstage", 4)
            if modus != "rueckblick" or erster != "12-01" or type(anzahl) != int or not 1 <= anzahl <= 23:
                raise ThemenFehler(f"Ablauf, Element {nr}: Weihnachtsmodus benötigt Start 12-01 und 1 bis 23 Zufallstage")
            element.update(weihnachten=modus, zufallstage=anzahl)
        return element
    if e["typ"] == "tagesvideo":
        return {"typ": "tagesvideo", "ordner": ordner,
                "pause_s": round(max(0.0, min(30.0, float(e.get("pause_s", 2) or 0))), 1)}
    tage = str(e.get("tage") or "heute")
    if tage not in FOTO_TAGE:
        raise ThemenFehler(f"Ablauf, Element {nr}: Tage {' oder '.join(FOTO_TAGE)}")
    ton = e.get("clip_ton", "heute")
    if ton not in ("heute", "immer", "aus"):
        raise ThemenFehler(f"Ablauf, Element {nr}: Ungültiger Clip-Ton")
    return {"typ": "fotos", "ordner": ordner, "tage": tage, "clip_ton": ton,
            "dauer": round(max(1.0, min(600.0, float(e.get("dauer") or 8))), 1),
            "tageswechsel_s": round(max(0.0, min(30.0, float(e.get("tageswechsel_s") or 0))), 1)}


def _radio(radio) -> dict | None:
    if not radio:
        return None
    if not isinstance(radio, dict):
        raise ThemenFehler("Radio: Objekt erwartet")
    if "musik" in radio:
        from . import musik
        try:
            return musik.quelle(musik.datei(radio["musik"]))
        except ValueError as fehler:
            raise ThemenFehler(str(fehler)) from fehler
    url = str(radio.get("url") or "").strip()
    if not url.startswith(("http://", "https://")) or len(url) > 500:
        raise ThemenFehler("Radio: Adresse muss mit http:// oder https:// beginnen")
    sender = {k: radio[k] for k in RADIO_FELDER if radio.get(k) not in (None, "")}
    sender["url"] = url
    sender["name"] = str(sender.get("name") or url)[:80]
    return sender


def _jpeg(bild: Image.Image, ziel: Path, qualitaet: int) -> None:
    tmp = ziel.with_suffix(".tmp")
    bild.save(tmp, "JPEG", quality=qualitaet, optimize=True)
    tmp.replace(ziel)


def design_pruefen(d):
    if not isinstance(d, dict):
        raise ThemenFehler("Dashboard-Design fehlt")
    optionen = {"stil": ("studio", "glas", "eis", "frost"), "layout": ("breit", "rechts"),
                "position": ("kopf", "innen"), "unschaerfe": range(43)}
    if "unschaerfe" in d and type(d["unschaerfe"]) is not int:
        raise ThemenFehler("Unschärfe muss ganzzahlig sein")
    if any(k not in optionen or v not in optionen[k] for k, v in d.items()):
        raise ThemenFehler("Ungültiges Dashboard-Design")
    return dict(d)


def dashboard_pruefen(d):
    if not isinstance(d, dict):
        raise ThemenFehler("Dashboard erwartet")
    typ = d.get("vorlage")
    name = str(d.get("name") or "").strip()[:80]
    if not name or typ not in ("karten", "linien", "wetter", "prognose", "leistung", "energie", "timescale"):
        raise ThemenFehler("Vorlage und Dashboard-Name auswählen")
    neu = dict(name=name, vorlage=typ, sensoren=[])
    if typ == "timescale":
        from .timescale import VORLAGEN, ZEITRAEUME
        if d.get("messreihe") not in VORLAGEN or d.get("zeitraum") not in ZEITRAEUME:
            raise ThemenFehler("Timescale-Messreihe und Zeitraum auswählen")
        return {**neu, "messreihe": d["messreihe"], "zeitraum": d["zeitraum"]}
    gesehen = set()

    def quelle(wert, domain="sensor"):
        if not isinstance(wert, str) or not re.fullmatch(domain + r"\.[a-z0-9_]{1,200}", wert):
            raise ThemenFehler("Bitte eine gültige Entität wählen")
        if wert in gesehen:
            raise ThemenFehler("Entität doppelt zugeordnet")
        gesehen.add(wert)
        return wert

    def wahl(key, werte):
        v = d.get(key, werte[0])
        if type(v) is not type(werte[0]) or v not in werte:
            raise ThemenFehler("Ungültige Auswahl für " + key)
        neu[key] = v

    if typ in ("karten", "linien"):
        wahl("stunden", (24, 6, 0) if typ == "karten" else (24, 6))
        neu.update(feuchte=bool(d.get("feuchte", True)), sortiert=bool(d.get("sortiert")))
    if typ in ("wetter", "prognose"):
        neu["wetter"] = quelle(d.get("wetter"), "weather")
        wahl("zeitraum", ("6h", "6d", "aus") if typ == "wetter" else ("6h", "12h", "24h", "3d", "6d", "7d"))
        wahl("zusatz", ("precipitation", "wind_speed", "wind_gust_speed"))
        if typ == "wetter":
            neu["temperatur"] = quelle(d.get("temperatur"))
    liste = d.get("sensoren", [])
    grenze = {"wetter": 6, "prognose": 0, "leistung": 16, "energie": 16}.get(typ, 8)
    if not isinstance(liste, list) or len(liste) > grenze:
        raise ThemenFehler(f"Maximal {grenze} Messstellen")
    for s in liste:
        if not isinstance(s, dict):
            raise ThemenFehler("Messstelle erwartet")
        eintrag = dict(id=quelle(s.get("id")), name=str(s.get("name") or s["id"]).strip()[:60])
        if typ in ("karten", "linien"):
            if s.get("feuchte"):
                eintrag["feuchte"] = quelle(s["feuchte"])
            eintrag.update(aktiv=bool(s.get("aktiv", True)), betont=bool(s.get("betont")))
        if typ in ("leistung", "energie"):
            if s.get("seite") not in ("ein", "aus"):
                raise ThemenFehler("Flussrichtung wählen")
            eintrag["seite"] = s["seite"]
        neu["sensoren"].append(eintrag)
    if typ in ("karten", "linien") and not any(typ == "karten" or s["aktiv"] for s in neu["sensoren"]):
        raise ThemenFehler("Mindestens eine Messstelle anzeigen")
    if typ in ("leistung", "energie") and {s["seite"] for s in neu["sensoren"]} != {"ein", "aus"}:
        raise ThemenFehler("Mindestens einen Zufluss und einen Abfluss wählen")
    return neu
