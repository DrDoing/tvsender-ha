"""Native 4K-Mittelfläche für Vorschau und Programm."""
import math

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter

from . import ha
from .dashboard_daten import zahl
from .szene import schrift, WOCHENTAGE

FARBEN = ["#62efda", "#ffba62", "#ba9fff", "#ff89b7", "#d0e7fb", "#77c9ff", "#baf583", "#fff1bd"]
DUNKEL = ["#007569", "#994300", "#573ac4", "#ac245d", "#425061", "#005294", "#497300", "#705a00"]

FLUSSFARBEN = ("#f6ce92", "#dda894", "#7db1db", "#b6ace3", "#94dbdd",
               "#99b9f1", "#86cbb7", "#eac18a", "#c8ade4", "#a5d7ed")


def formatieren(n, einheit="", stellen=1):
    return "–" if n is None else f"{n:.{stellen}f}".replace(".", ",") + einheit


def optionen(thema, e, d):
    design = {**thema.get("design", {}), **e.get("design", {})}
    titel = e.get("titel") or d["name"]
    innen = not thema.get("balken", True) or not thema.get("hoehe_oben", 300) or design.get("position") == "innen"
    return design, titel if innen else "", "" if innen else titel


def flaeche(bg, design):
    stil = design.get("stil", "frost")
    x = 90 if design.get("layout") != "rechts" else 1150
    y = min(74, bg.height // 16)
    box = (x, y, 3750, bg.height-y)
    teil = bg.crop(box)
    if stil in ("eis", "frost"):
        teil = teil.filter(ImageFilter.GaussianBlur(design.get("unschaerfe", 18)*2))
    farbe, deckung = {"studio": ("#15283d", .97), "glas": ("#0b2038", .68),
                      "eis": ("#ecf7ff", .84), "frost": ("#132942", .77)}[stil]
    teil = Image.blend(teil, Image.new("RGB", teil.size, farbe), deckung)
    maske = Image.new("L", teil.size)
    rand = (0, 0, teil.width-1, teil.height-1)
    ImageDraw.Draw(maske).rounded_rectangle(rand, 72, fill=255)
    ImageDraw.Draw(teil).rounded_rectangle(rand, 72, outline="#adc5d8", width=4)
    bild = bg.copy()
    bild.paste(teil, box, maske)
    return bild, box


class Tafel:
    def __init__(self, bild, hell):
        self.bild = bild
        self.g = ImageDraw.Draw(bild, "RGBA")
        self.ink, self.sub = ("#132942", "#284662") if hell else ("#f5faff", "#d1e5fa")
        self.farben = DUNKEL if hell else FARBEN
        self.kachel = (255, 255, 255, 115) if hell else (151, 211, 255, 37)

    def text(self, x, y, s, px, platz, farbe=None, anker="lm", fett=False):
        font = schrift(px, fett)
        breite = self.g.textlength(s, font=font)
        if breite > platz:
            font = schrift(max(1, int(px*platz/breite)), fett)
        self.g.text((x, y), s, font=font, anchor=anker, fill=farbe or self.ink)

    def kurve(self, reihe, box, lo, hi, farbe, dicke=10, muster=0):
        x, y, w, h = box
        alt = None
        for i, n in enumerate(reihe):
            if n is None:
                alt = None
                continue
            a = x+w*i/(len(reihe)-1)
            b = y+h*(1-(n-lo)/(hi-lo) if hi > lo else .5)
            if alt:
                if muster:
                    laenge = math.dist(alt, (a, b))
                    def punkt(t):
                        return (alt[0]+(a-alt[0])*t, alt[1]+(b-alt[1])*t)
                    for j in range(0, math.ceil(laenge), muster+20):
                        self.g.line([punkt(j/laenge), punkt(min(1, (j+muster)/laenge))], farbe, dicke)
                else:
                    self.g.line([alt, (a, b)], farbe, dicke)
            r = dicke/2
            self.g.ellipse((a-r, b-r, a+r, b+r), farbe)
            alt = (a, b)

    def karten(self, d, daten):
        werte = daten["werte"]
        sensoren = list(d["sensoren"])
        if d["sortiert"]:
            sensoren.sort(key=lambda s: (werte.get(s["id"]) is None, werte.get(s["id"])), reverse=False)
        for i, s in enumerate(sensoren):
            x, y = 860*(i % 4), 600*(i//4)
            self.g.rounded_rectangle((x, y, x+820, y+565), 44, self.kachel)
            feuchte = d["feuchte"] and s.get("feuchte")
            self.text(x+42, y+82, s["name"], 75, 455 if feuchte else 730, self.sub, fett=True)
            if feuchte:
                c = self.farben[5]
                self.g.polygon([(x+545, y+42), (x+522, y+82), (x+568, y+82)], c)
                self.g.ellipse((x+521, y+66, x+569, y+114), c)
                self.text(x+775, y+82, formatieren(werte.get(feuchte), " %", 0), 66, 185, c, "rm", True)
            self.text(x+42, y+(235 if d["stunden"] else 320), formatieren(werte.get(s["id"]), " °C"),
                      170, 735, fett=True)
            if not d["stunden"]:
                continue
            punkte = daten["verlauf"].get(s["id"], [])
            reihe = [zahl(p.get("mean")) for p in punkte]
            gut = [n for n in reihe if n is not None]
            bereich = "Keine Statistik"
            if gut:
                self.kurve(reihe, (52+x, y+333, 716, 85), min(gut), max(gut), self.farben[0])
                def grenze(feld, fn):
                    return fn((zahl(p.get(feld)) for p in punkte if zahl(p.get(feld)) is not None), default=None)
                bereich = formatieren(grenze("min", min), "°") + " – " + formatieren(grenze("max", max), "°")
            self.text(x+45, y+502, bereich, 57, 510, self.sub)
            self.text(x+775, y+502, f'{d["stunden"]} h', 55, 180, self.farben[0], "rm")

    def linien(self, d, daten):
        zeiten = daten["zeiten"]
        reihen = [(s, [zahl(p.get("mean")) for p in daten["verlauf"].get(s["id"], [])], i)
                  for i, s in enumerate(d["sensoren"]) if s["aktiv"]]
        gut = [n for _, reihe, _ in reihen for n in reihe if n is not None]
        lo = math.floor(min(gut, default=0)/5)*5
        hi = max(lo+5, math.ceil(max(gut, default=5)/5)*5)
        self.text(0, 55, f'Stundenmittel · {d["stunden"]} Stunden', 66, 1500, fett=True)
        self.text(2460, 55, "Messstelle", 62, 600, self.sub)
        self.text(3400, 55, "Jetzt", 62, 360, self.sub, "rm")
        if zeiten:
            self.text(2340, 55, zeiten[0].strftime("%d.%m.")+" – "+zeiten[-1].strftime("%d.%m."), 58, 750, self.sub, "rm")
        for i in range(6):
            y = 180+174*i
            self.g.line((165, y, 2340, y), (130, 161, 191, 110), 3)
            self.text(130, y, formatieren(hi-i*(hi-lo)/5, "°", 0), 56, 125, self.sub, "rm")
        for i, t in enumerate(zeiten):
            if len(zeiten) > 6 and i not in (0, len(zeiten)-1) and (t.hour % 3 or i in (1, len(zeiten)-2)):
                continue
            x = 165+2175*i/(len(zeiten)-1)
            self.g.line((x, 180, x, 1050), (130, 161, 191, 85), 2)
            self.text(x, 1120, t.strftime("%H:%M"), 49, 165, self.sub, "mm")
        if not gut:
            self.text(1250, 620, "Keine Stundenwerte verfügbar", 78, 1950, anker="mm")
        for j, (s, reihe, i) in enumerate(reihen):
            c, y = self.farben[i], 180+j*133
            dicke = 18 if s["betont"] else 10
            muster = [0, 0, 0, 46, 12, 0, 0, 28][i]
            self.kurve(reihe, (165, 180, 2175, 870), lo, hi, c, dicke, muster)
            self.kurve([1, 1], (2460, y, 85, 0), 0, 1, c, dicke, muster)
            self.text(2580, y, s["name"], 63, 490, fett=s["betont"])
            self.text(3400, y, formatieren(daten["werte"].get(s["id"]), " °C"), 63, 310, c, "rm", True)

    def timescale(self, daten):
        historie = daten["timescale"]
        if not historie or not historie["zeiten"]:
            self.text(1700, 550, "Keine TimescaleDB-Werte verfügbar", 90, 3000, anker="mm")
            return
        zeiten, reihen = historie["zeiten"], historie["reihen"]
        werte = historie["daten"]
        einheit = historie["einheit"]
        balken = historie["balken"]
        zahlen = [float(werte[t][k]) for t in zeiten for k, _ in reihen
                  if werte[t].get(k) is not None]
        if not zahlen:
            self.text(1700, 550, "Keine gültigen Messwerte", 90, 3000, anker="mm")
            return
        lo = min(0, min(zahlen)) if einheit != "°C" else min(zahlen)
        hi = max(zahlen)
        schritt = 10 ** math.floor(math.log10(max((hi-lo)/5, .001)))
        lo = math.floor(lo/schritt)*schritt
        hi = max(lo+5*schritt, math.ceil(hi/schritt)*schritt)
        x, y, w, h = 235, 190, 2115, 800
        start, ende = historie["start"].timestamp(), historie["ende"].timestamp()
        def punkt(t, n):
            return (x+w*(t.timestamp()-start)/(ende-start), y+h*(hi-n)/(hi-lo))
        raster = historie["grain"]
        self.text(0, 65, f"TimescaleDB · {einheit}", 70, 1200, fett=True)
        self.text(2350, 65, {"minute":"5-Min.-Werte", "hour":"Stundenwerte", "day":"Tageswerte",
                            "month":"Monatswerte", "year":"Jahreswerte"}[raster], 60, 1100, self.sub, "rm")
        for i in range(6):
            yy = y+i*h/5
            self.g.line((x, yy, x+w, yy), (130,161,191,110), 3)
            self.text(x-22, yy, formatieren(hi-i*(hi-lo)/5, "", 2 if hi-lo<10 else 1), 52, 200, self.sub, "rm")
        from .timescale import BERLIN
        from datetime import datetime
        for i in range(5):
            xx = x+w*i/4
            t = datetime.fromtimestamp(start+(ende-start)*i/4, tz=BERLIN)
            label = t.strftime("%H:%M" if raster=="minute" else "%d.%m." if raster in ("hour","day") else "%m.%Y")
            self.text(xx, 1080, label, 50, 300, self.sub, "mm")
        for j, (key, name) in enumerate(reihen):
            c, yy = self.farben[j], 180+j*114
            self.g.line((2460, yy, 2525, yy), c, 12)
            self.text(2560, yy, name, 56, 560)
            ns = [float(werte[t][key]) for t in zeiten if werte[t].get(key) is not None]
            letzte = sum(ns) if balken and ns else (ns[-1] if ns else None)
            self.text(3390, yy, formatieren(letzte, " "+einheit, 1), 55, 390, c, "rm", True)
            alt, altzeit = None, None
            for t in zeiten:
                n = werte[t].get(key)
                if n is None:
                    alt = None
                    continue
                p = punkt(t, float(n))
                if balken:
                    breite = min(230, w/max(1, len(zeiten))*.78)/len(reihen)
                    links = min(x+w-1, p[0]+j*breite)
                    rechts = max(links, min(x+w, links+breite-1))
                    self.g.rectangle((links, p[1], rechts, punkt(t, 0)[1]), fill=c)
                else:
                    maxabstand = {"minute": 300, "hour": 3600, "day": 90000,
                                  "month": 32*86400, "year": 367*86400}[raster]+1
                    if alt is not None and t.timestamp()-altzeit <= maxabstand:
                        self.g.line((alt, p), c, 11)
                    self.g.ellipse((p[0]-5,p[1]-5,p[0]+5,p[1]+5), fill=c)
                alt, altzeit = p, t.timestamp()
        self.text(2460, 1130, "Summe im Zeitraum" if balken else "Letzter Intervallwert", 48, 900, self.sub)

    def _flussband(self, x, ziel, y, versatz, hoehe, farbe):
        """Durchscheinendes Band mit feinen Linien entlang der Flussrichtung."""
        rgb = np.array(ImageColor.getrgb(farbe), dtype=np.float32)
        licht = np.array([245, 251, 255], dtype=np.float32)
        if self.farben is DUNKEL:  # Kontrast auf hellem Eisglas
            rgb *= .65
            licht *= .35
        links, rechts = sorted((x, ziel))
        t = (np.arange(links, rechts, dtype=np.float32)[None, :] + .5 - x) / (ziel - x)
        kurve = (versatz-y)*t*t*(3-2*t)
        schimmer = .045*np.sin(2*np.pi*t)
        # Auch sehr kleine, positive Flüsse bleiben auf dem Fernseher sichtbar.
        h = max(hoehe, 2.4)
        oben = int(min(y, versatz))-2
        unten = int(max(y, versatz)+hoehe)+3
        # Schmale Streifen begrenzen den temporären Speicherbedarf beim 4K-Rendern.
        for start in range(links, rechts, 96):
            ende = min(rechts, start+96)
            spalten = slice(start-links, ende-links)
            delta = kurve[:, spalten]
            a = max(oben, int(y+delta.min())-2)
            b = min(unten, int(y+delta.max()+hoehe)+3)
            dy = np.arange(a, b, dtype=np.float32)[:, None]+.5-y-delta+(h-hoehe)*.5
            u = np.clip(dy/h, 0, 1)
            rand = np.minimum(dy, h-dy)
            glanz = np.exp(-np.maximum(rand, 0)/2.8)
            linien = 0
            if h > 14:
                v = u*max(2, round(h/28))
                linien = np.exp(-((v-np.round(v))/.085)**2)
            deckung = .5+.16*(1-u)+schimmer[:, spalten]+.18*linien
            alpha = np.clip(deckung+.27*glanz, 0, 1)*np.clip(rand+.5, 0, 1)
            reflex = .19*np.exp(-u*7)+.4*glanz+.19*linien
            ton = rgb+(licht-rgb)*reflex[:, :, None]
            bg = np.asarray(self.bild.crop((start, a, ende, b)), dtype=np.float32)
            band = bg+(ton-bg)*alpha[:, :, None]
            self.bild.paste(Image.fromarray(band.clip(0, 255).astype(np.uint8)), (start, a))

    def fluss(self, d, daten):
        einheit = " kWh" if d["vorlage"] == "energie" else " kW"
        links, rechts = [], []
        for i, s in enumerate(d["sensoren"]):
            n = daten["werte"].get(s["id"])
            (links if s["seite"] == "ein" else rechts).append((s["name"], n, FLUSSFARBEN[i % len(FLUSSFARBEN)]))
        korrekt = all(n is not None and n >= 0 for _, n, _ in links+rechts)
        gesamt = sum(n for _, n, _ in links) if korrekt else None
        rest = gesamt-sum(n for _, n, _ in rechts) if korrekt else None
        if rest is not None and abs(rest) < 1e-9:
            rest = 0
        rechts.append(("Rest / Verluste", rest, "#9eb7ca"))
        ok = korrekt and rest >= 0
        # Reserviere pro Zeile Platz für die Beschriftung auch bei null Leistung.
        zeilenhoehe = min(165, 900/max(len(links), len(rechts)))
        scale = 810/gesamt if ok and gesamt else 0
        while scale and any(sum(max(zeilenhoehe, n*scale) for _, n, _ in seite) > 1090
                            for seite in (links, rechts)):
            scale *= .94
        scale *= .68
        for seite, zeilen in enumerate((links, rechts)):
            offset = 580-(gesamt*scale/2 if ok else 0)
            basis = 35
            belegt = sum(max(zeilenhoehe, n*scale if scale else 0) for _, n, _ in zeilen)
            extra = (1090-belegt)/len(zeilen)
            for name, n, c in zeilen:
                h = n*scale if scale else 0
                abstand = max(0, zeilenhoehe-h)+extra
                y = basis+abstand/2
                mitte = y+h/2
                x, ziel = (2700, 1720) if seite else (700, 1680)
                if h:
                    self._flussband(x, ziel, y, offset, h, c)
                px = min(68, int(zeilenhoehe*.43))
                a = 2740 if seite else 0
                self.text(a, mitte-px*.55, name, px, 655, fett=True)
                self.text(a, mitte+px*.55, formatieren(n, einheit, 2), px, 655, self.sub)
                offset += h
                basis += h+abstand
        self.text(1700, 108, "GESAMT", 45, 490, self.sub, "mm", True)
        self.text(1700, 189, formatieren(gesamt, einheit, 2) if ok else
                  "Bilanz negativ" if korrekt else "Werte prüfen", 78, 650, self.ink, "mm", True)

    def symbol(self, x, y, code, r):
        def kreis(a, b, radius, farbe):
            self.g.ellipse((x+(a-radius)*r, y+(b-radius)*r, x+(a+radius)*r, y+(b+radius)*r), farbe)
        if code not in ha.WETTER:
            return
        if code == "fog":
            for j in (-.48, 0, .48):
                self.g.line((x-r, y+j*r, x+r, y+j*r), self.sub, int(r*.14))
            return
        if code in ("sunny", "partlycloudy"):
            kreis(.28 if code == "partlycloudy" else 0, -.2, .62, "#ffcb70")
        if code == "clear-night":
            bogen = [(x+r*math.cos(i/100), y+r*math.sin(i/100)) for i in range(65, 407)]
            innen = [(x+r*(.55+.86*math.cos(i/100)), y+r*(-.55+.86*math.sin(i/100))) for i in range(368, 120, -1)]
            self.g.polygon(bogen+innen, self.farben[5])
        elif code != "sunny":
            kreis(-.24, -.25, .48, self.ink)
            kreis(.28, -.08, .42, self.ink)
            self.g.rounded_rectangle((x-r, y-.18*r, x+r, y+.44*r), .31*r, self.ink)
            if code in ("rainy", "pouring", "snowy", "snowy-rainy", "lightning-rainy"):
                for i in (-.5, 0, .5):
                    kreis(i, .75, .1, self.farben[5])

    def wetter(self, d, daten):
        z = daten["zustaende"]
        station = z.get(d["wetter"], {})
        attr = station.get("attributes", {})
        kompakt = d["vorlage"] == "wetter"
        if kompakt:
            y = 320 if d["zeitraum"] != "aus" else 565
            code = station.get("state")
            self.symbol(215, y-50, code, 165)
            self.text(480, y-75, formatieren(daten["werte"].get(d["temperatur"]), " °C"), 235, 845, fett=True)
            self.text(480, y+125, ha.WETTER.get(code, "–"), 80, 840, self.sub)
            for i, s in enumerate(d["sensoren"]):
                x, b = 1440+(i%3)*665, y-142+284*(i//3)
                self.text(x, b-55, s["name"], 61, 590, self.sub)
                self.text(x, b+55, ha.als_text(z.get(s["id"])), 89, 590, fett=True)
        if d["zeitraum"] == "aus":
            return
        tage = d["zeitraum"].endswith("d")
        punkte = daten["prognosen"]
        if not punkte:
            self.text(1700, 850, "Keine Vorhersage verfügbar", 78, 2900, anker="mm")
            return
        w = 3420/len(punkte)
        oben, h = (630, 530) if kompakt else (0, 1160)
        zusatz = d["zusatz"]
        label = {"precipitation": "Regen", "wind_speed": "Wind", "wind_gust_speed": "Böen"}[zusatz]
        einheit = attr.get("precipitation_unit" if zusatz == "precipitation" else "wind_speed_unit", "")
        for i, p in enumerate(punkte):
            x = i*w
            self.g.rounded_rectangle((x, oben, x+w-25, oben+h), 40, self.kachel)
            def mitte(t, s, px, farbe=None):
                self.text(x+w/2-12, oben+h*t, s, px, w-75, farbe, "mm", True)
            if not p:
                mitte(.5, "–", 75)
                continue
            t = p["zeit"]
            mitte(.12, WOCHENTAGE[t.weekday()][:2]+t.strftime(" %d.%m.") if tage else t.strftime("%H:%M"), 61, self.sub)
            self.symbol(x+w/2-12, oben+.34*h, p.get("condition"), h*.115)
            if not kompakt:
                mitte(.515, ha.WETTER.get(p.get("condition"), "–"), 52, self.sub)
            temp = formatieren(zahl(p.get("temperature")), "°")
            if tage:
                temp += " / "+formatieren(zahl(p.get("templow")), "°")
            mitte(.66, temp, 82 if kompakt else 112)
            mitte(.87, label+" "+formatieren(zahl(p.get(zusatz)), " "+einheit), 53, self.farben[5])


def zeichnen(basis, d, daten, design, innen):
    bg, (x, y, rechts, unten) = basis
    bild = bg.copy()
    hell = design.get("stil") == "eis"
    kopf = 168 if innen else 0
    fuss = 110 if daten["hinweis"] else 0
    h = 1166+kopf+fuss
    w = rechts-x-220
    ziel = min(unten-y-140, int(w*h/3400))
    if ziel < 4:
        return bild
    a, b = x+110, y+(unten-y-ziel)//2
    inhalt = bild.crop((a, b, a+w, b+ziel)).resize((3400, h))
    tafel = Tafel(inhalt.crop((0, kopf, 3400, kopf+1166)), hell)
    typ = d["vorlage"]
    if typ == "karten":
        tafel.karten(d, daten)
    elif typ == "linien":
        tafel.linien(d, daten)
    elif typ in ("leistung", "energie"):
        tafel.fluss(d, daten)
    elif typ == "timescale":
        tafel.timescale(daten)
    else:
        tafel.wetter(d, daten)
    inhalt.paste(tafel.bild, (0, kopf))
    rahmen = Tafel(inhalt, hell)
    if innen:
        rahmen.text(1700, 65, innen, 100, 3300, anker="mm", fett=True)
    if fuss:
        rahmen.text(1700, h-45, daten["hinweis"], 60, 3300, rahmen.farben[1], "mm", True)
    bild.paste(inhalt.resize((w, ziel)), (a, b))
    return bild
