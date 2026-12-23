"""Bedarfsweise HA-Abfragen für Vorschau und Sendung, unabhängig vom Bildtakt."""
import json
import math
import os
import threading
import time
from datetime import datetime

from . import ha


def zahl(wert):
    try:
        n = float(wert)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def statistik(ids, start, ende, tag):
    import websocket
    if "SUPERVISOR_TOKEN" in os.environ:
        url, token = "ws://supervisor/core/websocket", os.environ["SUPERVISOR_TOKEN"]
    else:
        url = os.environ["TV_SENDER_HA_URL"].rstrip("/").replace("http", "ws", 1) + "/api/websocket"
        token = os.environ["TV_SENDER_HA_TOKEN"]
    ws = websocket.create_connection(url, timeout=8)
    try:
        if json.loads(ws.recv())["type"] != "auth_required":
            raise ValueError
        ws.send(json.dumps(dict(type="auth", access_token=token)))
        if json.loads(ws.recv())["type"] != "auth_ok":
            raise ValueError
        ws.send(json.dumps(dict(id=1, type="recorder/statistics_during_period",
                                start_time=start.isoformat(), end_time=ende.isoformat(),
                                statistic_ids=ids, period="day" if tag else "hour",
                                types=["change"] if tag else ["mean", "min", "max"])))
        antwort = json.loads(ws.recv())
        if not antwort.get("success"):
            raise ValueError
        return antwort["result"]
    finally:
        ws.close()


def zeit(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone()


def prognose(wetter, zeitraum, jetzt, sonne):
    tage = zeitraum.endswith("d")
    n = int(zeitraum[:-1])
    antwort = ha._holen("/services/weather/get_forecasts?return_response",
                        daten={"entity_id": wetter, "type": "daily" if tage else "hourly"})
    reihe = antwort["service_response"][wetter]["forecast"]
    auswahl = {}
    for punkt in reihe:
        wann = zeit(punkt["datetime"])
        if tage:
            i = (wann.date() - jetzt.date()).days - int(n != 7)
        else:
            i = int(wann.timestamp() // 3600 - jetzt.timestamp() // 3600) - 1
            if i % (n // 6):
                continue
            i //= n // 6
        if 0 <= i < (n if tage else 6):
            code = punkt.get("condition")
            if not tage and code == "sunny" and sonne.get("next_rising") and sonne.get("next_setting"):
                auf, ab = zeit(sonne["next_rising"]), zeit(sonne["next_setting"])
                if not auf.time() <= wann.time() < ab.time():
                    code = "clear-night"
            auswahl[i] = dict(punkt, condition=code, zeit=wann)
    return [auswahl.get(i) for i in range(n if tage else 6)]


_cache = {}
_sperre = threading.Lock()


def gepuffert(key, dauer, abruf, hinweise, titel):
    with _sperre:
        alt = _cache.get(key)
    if alt and time.monotonic() < alt[0]:
        hinweise.extend(alt[3])
        return alt[1]
    try:
        daten = (time.monotonic() + dauer, abruf(), datetime.now(), [])
    except Exception:
        meldung = titel + (" · Stand " + alt[2].strftime("%d.%m. %H:%M") if alt and alt[2] else " fehlen")
        daten = (time.monotonic() + 10, alt[1] if alt else {}, alt[2] if alt else None, [meldung])
    with _sperre:
        if len(_cache) >= 64:
            del _cache[next(iter(_cache))]
        _cache[key] = daten
    hinweise.extend(daten[3])
    return daten[1]


def laden(d, jetzt):
    typ = d["vorlage"]
    if typ == "timescale":
        from . import timescale
        hinweise = []
        key = ("timescale", d["messreihe"], d["zeitraum"])
        daten = gepuffert(key, 60, lambda: timescale.abfragen(d["messreihe"], d["zeitraum"], jetzt),
                           hinweise, "TimescaleDB-Daten")
        if daten.get("luecken"):
            hinweise.append("Beobachtete Teilwerte / Messlücken")
        if d["messreihe"] == "batterie":
            hinweise.append("Ladeherkunft geschätzt")
        return dict(timescale=daten, hinweis=" · ".join(hinweise))
    ids = tuple(s["id"] for s in d["sensoren"] if typ != "linien" or s["aktiv"])
    alle = set(ids)
    if d.get("feuchte") and typ == "karten":
        alle.update(s.get("feuchte") for s in d["sensoren"])
    if "wetter" in d:
        alle.update([d["wetter"], d.get("temperatur"), "sun.sun"])
    hinweise = []

    def aktuell():
        felder = ("unit_of_measurement", "device_class", "next_rising", "next_setting",
                  "precipitation_unit", "wind_speed_unit", "temperature_unit")
        return {z["entity_id"]: dict(entity_id=z["entity_id"], state=z.get("state"),
                                     attributes={k: v for k, v in z.get("attributes", {}).items() if k in felder})
                for z in ha.alle_zustaende() if z["entity_id"] in alle}

    zustaende = gepuffert(("werte", frozenset(alle)), 10, aktuell, hinweise, "Live-Werte")
    werte = {}
    for key, z in zustaende.items():
        einheit = z.get("attributes", {}).get("unit_of_measurement")
        wert = zahl(z.get("state"))
        if typ == "leistung" and wert is not None:
            wert = wert / 1000 if einheit == "W" else wert if einheit == "kW" else None
        elif typ in ("karten", "linien", "wetter") and (key in ids and typ != "wetter" or key == d.get("temperatur")):
            if einheit != "°C":
                wert = None
        elif typ == "karten" and einheit != "%":
            wert = None
        werte[key] = wert
    verlauf, prognosen, zeiten = {}, [], []
    if d.get("stunden") or typ == "energie":
        tag = typ == "energie"
        ende = jetzt if tag else jetzt.replace(minute=0, second=0, microsecond=0)
        if tag:
            start = datetime.combine(jetzt.date(), datetime.min.time()).astimezone()
        else:
            zeiten = [datetime.fromtimestamp(ende.timestamp() - 3600*i).astimezone()
                      for i in range(d["stunden"], 0, -1)]
            start = zeiten[0]
        daten = gepuffert(("stat", ids, start.timestamp(), tag), 300 if tag else 60,
                          lambda: statistik(ids, start, ende, tag), hinweise, "Statistiken")
        for key in ids:
            punkte = {int(p["start"] / 1000): p for p in daten.get(key, [])}
            if tag:
                n = zahl(punkte.get(int(start.timestamp()), {}).get("change"))
                u = zustaende.get(key, {}).get("attributes", {}).get("unit_of_measurement")
                werte[key] = n / 1000 if n is not None and u == "Wh" else n if u == "kWh" else None
            else:
                verlauf[key] = [punkte.get(int(t.timestamp()), {}) for t in zeiten]
    if d.get("zeitraum", "aus") != "aus":
        sonne = zustaende.get("sun.sun", {}).get("attributes", {})
        prognosen = gepuffert(("wetter", d["wetter"], d["zeitraum"], int(jetzt.timestamp() // 3600)), 900,
                              lambda: prognose(d["wetter"], d["zeitraum"], jetzt, sonne),
                              hinweise, "Prognosedaten")
    return dict(werte=werte, zustaende=zustaende if "wetter" in d else {}, verlauf=verlauf, zeiten=zeiten,
                prognosen=prognosen, hinweis=" · ".join(hinweise))
