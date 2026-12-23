"""Read-only energy and climate charts from the HA TimescaleDB pilot."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config

BERLIN = ZoneInfo("Europe/Berlin")
ZEITRAEUME = ("24h", "7d", "30d", "12m", "5y")
FRONIUS = "lauth_am_klingelberg_mppt_"
SMA = "sma_sb_5000tl_21_"
WETTER = "gw1100a_"


def mppt(suffix):
    return [(f"{FRONIUS}{i}_{suffix}", name)
            for i, name in enumerate(("Ost", "Süd", "West"), 1)]


VORLAGEN = {
    "energie": ("Energie – Leistung", "kW", [
        ("solarnet_leistung_netzbezug", "Netzbezug"),
        ("solarnet_leistung_netzeinspeisung", "Einspeisung"),
        ("solarnet_leistung_verbrauch", "Haus (SolarNet-Basis)"),
        ("wechselrichter_leistung_ac", "Fronius AC"),
        (SMA+"power", "SMA AC")]),
    "netzenergie": ("Energie – Netzbilanz", "kWh", [
        ("smartmeter_bezogene_wirkenergie", "Netzbezug"),
        ("smartmeter_eingespeiste_wirkenergie", "Einspeisung")]),
    "pv": ("PV – Stringleistungen", "kW", mppt("dc_leistung") + [
        (SMA+"dc_power_string_1", "SMA String 1"),
        (SMA+"dc_power_string_2", "SMA String 2")]),
    "pv_spannung": ("PV – Stringspannungen", "V", mppt("spannung_dc") + [
        (SMA+"dc_voltage_string_1", "SMA String 1"),
        (SMA+"dc_voltage_string_2", "SMA String 2")]),
    "pv_ertrag": ("PV – Ertrag", "kWh", [
        ("wechselrichter_pv_energie_insgesamt", "Fronius"),
        (SMA+"energy_total", "SMA")]),
    "pv_mppt_ertrag": ("PV – Ertrag je MPPT", "kWh", mppt("energie")),
    "batterie": ("Batterie – Ladeherkunft", "Quelle", [
        ("pv_kwh", "PV"), ("grid_kwh", "Netz"), ("unknown_kwh", "Offen")]),
    "batterie_leistung": ("Batterie – Leistung", "kW", [
        ("solarnet_ladeleistung", "Laden"), ("solarnet_entladeleistung", "Entladen")]),
    "batterie_soc": ("Batterie – Ladezustand", "%", [
        ("batteriereserva_ladezustand", "Reserva")]),
    "batterie_energie": ("Batterie – Energiedurchsatz", "kWh", [
        ("wechselrichter_gesamtenergie_batterieaufladung", "Geladen"),
        ("wechselrichter_gesamtenergie_batterieentladung", "Entladen")]),
    "batterie_temperatur": ("Batterie – Temperatur", "°C", [
        ("batteriereserva_temperatur", "Reserva")]),
    "waermepumpe": ("Wärmepumpe – Leistung", "kW", [
        ("warmepumpe_leistung", "Wärmepumpe")]),
    "waermepumpe_energie": ("Wärmepumpe – Verbrauch", "kWh", [
        ("warmepumpe_energie", "Wärmepumpe")]),
    "temperatur": ("Temperaturverläufe", "°C", [
        (WETTER+"outdoor_temperature", "Außen"),
        (WETTER+"indoor_temperature", "Innenstation")] + [
            (WETTER+f"temperature_{i}", n) for i, n in enumerate(
                ("Wohnzimmer", "Wintergarten", "Kammer", "Kanal 4", "Kanal 5", "Kanal 6"), 1)]),
}


def raster(zeitraum, jetzt, energie):
    """Calendar boundaries in Berlin time, passed to PostgreSQL as UTC instants."""
    lokal = jetzt.astimezone(BERLIN)
    if zeitraum == "24h":
        ende = jetzt.astimezone(timezone.utc).replace(second=0, microsecond=0)
        ende -= timedelta(minutes=ende.minute % 5)
        return ende-timedelta(days=1), ende, "5 minutes", "minute"
    tag = lokal.replace(hour=0, minute=0, second=0, microsecond=0)
    if zeitraum == "7d" and not energie:
        ende = jetzt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        return ende-timedelta(days=7), ende, "1 hour", "hour"
    if zeitraum in ("7d", "30d"):
        return tag-timedelta(days=(6 if zeitraum == "7d" else 29)), tag+timedelta(days=1), "1 day", "day"
    if zeitraum == "12m":
        start = tag.replace(year=tag.year if tag.month == 12 else tag.year-1,
                            month=tag.month % 12+1, day=1)
        return start, tag+timedelta(days=1), "1 month", "month"
    return tag.replace(year=tag.year-4, month=1, day=1), tag+timedelta(days=1), "1 year", "year"


def konfiguriert():
    return bool(config.load().timescale_passwort)


def abfragen(vorlage, zeitraum, jetzt):
    import psycopg2

    _, einheit, reihen = VORLAGEN[vorlage]
    energie = einheit in ("kWh", "Quelle")
    start, ende, schritt, grain = raster(zeitraum, jetzt, energie)
    kurz = grain in ("minute", "hour")
    quelle = einheit == "Quelle"
    opts = config.load()
    if not opts.timescale_passwort:
        raise ValueError("TimescaleDB-Zugang fehlt")
    if quelle:
        einheit = "kW" if kurz else "kWh"
        felder = ["pv_kwh", "grid_kwh", "unknown_kwh"]
        if kurz:
            query = """
                SELECT time_bucket(%s::interval,bucket), sum(pv_kwh)*12,
                sum(grid_kwh)*12, sum(unknown_kwh)*12,
                count(*) FILTER(WHERE NOT covered OR NOT plausible)
                FROM pilot.battery_sources_minute WHERE bucket >= %s AND bucket < %s
                GROUP BY 1 ORDER BY 1
            """
            params = (schritt, start, ende)
        else:
            query = """
                SELECT date_trunc(%s,day_start AT TIME ZONE 'Europe/Berlin') AT TIME ZONE 'Europe/Berlin',
                sum(pv_kwh),sum(grid_kwh),sum(unknown_kwh),
                count(*) FILTER(WHERE covered_seconds < extract(epoch FROM
                    (((day_start AT TIME ZONE 'Europe/Berlin')+interval '1 day') AT TIME ZONE 'Europe/Berlin')-day_start))
                FROM pilot.battery_sources_daily WHERE day_start >= %s AND day_start < %s
                GROUP BY 1 ORDER BY 1
            """
            params = (grain, start, ende)
    else:
        felder = ["sensor."+k for k, _ in reihen]
        wert = "sum(delta_kwh)" if energie else "sum(mean_value*valid_s)/NULLIF(sum(valid_s),0)"
        if kurz:
            gruppe, tabelle = "time_bucket(%s::interval,bucket)", "pilot.m5"
            params = (schritt, start, ende, felder)
        else:
            gruppe, tabelle = "date_trunc(%s,bucket AT TIME ZONE 'Europe/Berlin') AT TIME ZONE 'Europe/Berlin'", "pilot.daily"
            params = (grain, start, ende, felder)
        query = f"""SELECT {gruppe},entity_id,{wert},sum(issues),sum(valid_s)
                    FROM {tabelle} WHERE bucket >= %s AND bucket < %s AND entity_id=ANY(%s)
                    GROUP BY 1,2 ORDER BY 1"""
    verbindung = psycopg2.connect(host=opts.timescale_host, port=5432, dbname="ltss",
                                 user="tvsender_reader", password=opts.timescale_passwort,
                                 connect_timeout=5, options="-c statement_timeout=8000")
    try:
        verbindung.set_session(readonly=True, autocommit=True)
        with verbindung.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()
    finally:
        verbindung.close()
    daten = {}
    luecken = False
    for row in rows:
        zeit = row[0].astimezone(timezone.utc)
        if quelle:
            daten[zeit] = dict(zip(felder, row[1:4]))
            luecken |= bool(row[4])
        else:
            daten.setdefault(zeit, {})[row[1]] = (
                float(row[2]) / (1000 if einheit == "kW" else 1) if row[2] is not None else None)
            luecken |= bool(row[3]) or row[4] is None or row[4] < (
                300 if grain == "minute" else 3600 if grain == "hour" else 82800)
    if kurz:
        erwartet = int((ende.timestamp()-start.timestamp())/(300 if grain=="minute" else 3600))
        luecken |= len(daten) < erwartet
    elif daten:
        # Current calendar period can still be open even if all reported values are valid.
        luecken = True
    luecken |= any(any(werte.get(k) is None for k in felder) for werte in daten.values())
    return dict(zeiten=sorted(daten, key=lambda t: t.timestamp()), daten=daten,
                reihen=list(zip(felder, [n for _, n in reihen])), einheit=einheit,
                start=start, ende=ende, luecken=luecken,
                balken=einheit == "kWh", grain=grain)
