"""Bibliothek, Datenlücken und 4K-Ausgabe ohne HA-Zugang."""
import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from app import dashboard, dashboard_daten as daten, mischer, szene, themen, verwaltung


def konfig(typ="karten"):
    return dict(name="Test", vorlage=typ, sensoren=[dict(id="sensor.test", name="Messung")])


class DashboardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pfad = Path(tmp.name)
        self.t = themen.Themen(self.pfad, self.pfad)
        self.id = self.t.dashboard(konfig())
        self.e = dict(typ="dashboard", id=self.id, dauer=15)
        self.jetzt = datetime.now().astimezone()
        daten._cache.clear()
        self.addCleanup(daten._cache.clear)

    def test_supervisor_verbindung(self):
        client = Mock()
        ws = client.create_connection.return_value
        ws.recv.side_effect = ['{"type":"auth_required"}', '{"type":"auth_ok"}', '{"success":true,"result":{}}']
        with patch.dict(sys.modules, websocket=client), patch.dict(os.environ, SUPERVISOR_TOKEN="test"):
            daten.statistik(["sensor.test"], self.jetzt, self.jetzt, False)
        client.create_connection.assert_called_once_with("ws://supervisor/core/websocket", timeout=8)
        ws.close.assert_called_once()

    def test_bibliothek(self):
        self.t.aendern("standard", dict(ablauf=[self.e, self.e], design={"unschaerfe": 0}))
        kopie = self.t.anlegen("Kopie", "standard")
        did = self.t.dashboard(konfig())
        self.t.dashboard(dict(konfig(), id=self.id, name="Neu"))
        neu = themen.Themen(self.pfad, self.pfad)
        self.assertEqual(neu.holen(kopie)["dashboards"][self.id]["name"], "Neu")
        self.assertEqual(neu.liste()["dashboards"][did]["name"], "Test")
        with self.assertRaises(themen.ThemenFehler):
            neu.dashboard(dict(id=self.id, loeschen=True))
        neu.dashboard(dict(id=did, loeschen=True))
        self.assertNotIn(did, neu.liste()["dashboards"])

    def test_validierung(self):
        with self.assertRaises(themen.ThemenFehler):
            self.t.aendern("standard", dict(ablauf=[dict(self.e, id="falsch")]))
        with self.assertRaises(themen.ThemenFehler):
            self.t.aendern("standard", dict(design={"unschaerfe": 43}))
        for liste in ([dict(id="sensor.a")]*2, [dict(id="sensor.a", feuchte="sensor.a")],
                      [dict(id="sensor.a", aktiv=False)], [dict(id="light.a")],
                      [dict(id=f"sensor.a{i}") for i in range(9)]):
            with self.assertRaises(themen.ThemenFehler):
                self.t.dashboard(dict(konfig("linien"), sensoren=liste))

    def test_layout(self):
        d = konfig()
        for thema in (dict(hoehe_oben=0), dict(balken=False), dict(design=dict(position="innen"))):
            self.assertEqual(dashboard.optionen(thema, self.e, d)[1:], ("Test", ""))
        e = dict(self.e, titel="Lokal", design=dict(stil="eis"))
        self.assertEqual(dashboard.optionen(dict(design=dict(unschaerfe=7)), e, d),
                         (dict(stil="eis", unschaerfe=7), "", "Lokal"))

    @patch("app.ha.alle_zustaende")
    def test_ausfall(self, abruf):
        abruf.side_effect = [[dict(entity_id="sensor.test", state="0", attributes=dict(unit_of_measurement="°C"))],
                             OSError()]
        d = themen.dashboard_pruefen(dict(konfig(), stunden=0))
        with patch("app.dashboard_daten.time.monotonic", return_value=0):
            self.assertEqual(daten.laden(d, self.jetzt)["werte"]["sensor.test"], 0)
            daten.laden(d, self.jetzt)
        with patch("app.dashboard_daten.time.monotonic", return_value=11):
            stand = daten.laden(d, self.jetzt)
        self.assertIn("Stand", stand["hinweis"])
        self.assertEqual(abruf.call_count, 2)
        self.assertIsNone(daten.zahl("unavailable"))
        self.assertIsNone(daten.zahl("nan"))

    @patch("app.ha.alle_zustaende", return_value=[])
    @patch("app.dashboard_daten.statistik")
    def test_stunden(self, statistik, _):
        d = themen.dashboard_pruefen(dict(konfig("linien"), stunden=6))
        ende = self.jetzt.replace(minute=0, second=0, microsecond=0)
        statistik.return_value = {"sensor.test": [dict(start=1000*(ende.timestamp()-7200), mean=7),
                                                   dict(start=1000*ende.timestamp(), mean=42)]}
        stand = daten.laden(d, self.jetzt)
        self.assertEqual([p.get("mean") for p in stand["verlauf"]["sensor.test"]], [None]*4+[7, None])
        self.assertEqual(statistik.call_args.args[2], ende)

    @patch("app.ha.alle_zustaende")
    @patch("app.dashboard_daten.statistik")
    def test_energie(self, statistik, abruf):
        ids = ["sensor.a", "sensor.b"]
        d = dict(konfig(), sensoren=[dict(id=k, seite=seite) for k, seite in zip(ids, ("ein", "aus"))])
        for typ, einheit in (("leistung", "W"), ("energie", "Wh")):
            daten._cache.clear()
            abruf.return_value = [dict(entity_id=k, state="1250", attributes=dict(unit_of_measurement=einheit))
                                  for k in ids]
            statistik.side_effect = lambda keys, start, ende, tag: {
                keys[0]: [dict(start=1000*start.timestamp(), change=750)]}
            stand = daten.laden(themen.dashboard_pruefen(dict(d, vorlage=typ)), self.jetzt)
            self.assertEqual(stand["werte"][ids[0]], 1.25 if typ == "leistung" else .75)
            if typ == "energie":
                self.assertIsNone(stand["werte"][ids[1]])

    def test_flussdarstellung(self):
        sensoren = [dict(id="sensor.a", name="Quelle", seite="ein"),
                    dict(id="sensor.b", name="Ziel", seite="aus")]
        for typ, einheit in (("leistung", "kW"), ("energie", "kWh")):
            d = dict(vorlage=typ, sensoren=sensoren)
            for hell in (False, True):
                with self.subTest(typ=typ, hell=hell):
                    bg = "#ecf7ff" if hell else "#132942"
                    bild = Image.new("RGB", (3400, 1166), bg)
                    tafel = dashboard.Tafel(bild, hell)
                    with patch.object(tafel, "text", wraps=tafel.text) as text:
                        tafel.fluss(d, {"werte": {"sensor.a": 2, "sensor.b": 2}})
                    self.assertIn("2,00 " + einheit, [c.args[2] for c in text.call_args_list
                                                       if c.args[0] == 1700 and c.args[1] < 300])
                    # Die Mitte bleibt frei, die Bänder zeigen mehrere Helligkeitsstufen.
                    self.assertEqual(bild.getpixel((1700, 580)), bild.getpixel((0, 0)))
                    for x in (1200, 2200):
                        self.assertGreater(len({bild.getpixel((x, y)) for y in range(500, 650)}), 10)

    def test_fluss_ohne_bilanz(self):
        d = dict(vorlage="leistung", sensoren=[dict(id="a", name="A", seite="ein"),
                                               dict(id="b", name="B", seite="aus")])
        tafel = dashboard.Tafel(Image.new("RGB", (3400, 1166)), False)
        with patch.object(tafel, "_flussband") as band:
            for n in (None, 3):
                tafel.fluss(d, {"werte": {"a": 2, "b": n}})
            band.assert_not_called()

    @patch("app.ha._holen")
    def test_nacht(self, abruf):
        jetzt = datetime(2026, 1, 2, 20).astimezone()
        punkte = [dict(datetime=(jetzt+timedelta(hours=i)).isoformat(), condition="sunny", temperature=i)
                  for i in range(1, 14)]
        abruf.return_value = {"service_response": {"weather.test": {"forecast": punkte}}}
        reihe = daten.prognose("weather.test", "12h", jetzt, dict(next_rising=jetzt.replace(hour=8).isoformat(),
                                                                  next_setting=jetzt.replace(hour=17).isoformat()))
        self.assertEqual([p["temperature"] for p in reihe], [1, 3, 5, 7, 9, 11])
        self.assertEqual(reihe[0]["condition"], "clear-night")

    @patch("app.ha.alle_zustaende", return_value=[])
    @patch("app.dashboard_daten.statistik", return_value={})
    def test_vorschau(self, *_):
        v = verwaltung.Verwaltung(None, self.pfad, self.t, None)
        alt = self.t.datei.read_bytes()
        for typ, oben, unten in (("karten", 300, 220), ("linien", 0, 0)):
            bild = v.vorschau("standard", dict(ablauf=[self.e], dashboard=konfig(typ),
                                               hoehe_oben=oben, hoehe_unten=unten))
            self.assertEqual(Image.open(io.BytesIO(bild)).size, (960, 540))
        self.assertEqual(self.t.datei.read_bytes(), alt)

    @patch("app.ha.alle_zustaende", return_value=[])
    @patch("app.dashboard_daten.statistik", return_value={})
    def test_wechsel(self, *_):
        did = self.t.dashboard(konfig("linien"))
        self.t.aendern("standard", dict(ablauf=[self.e, dict(self.e, id=did)], hoehe_unten=220))
        p = mischer.Programm(szene.Szene(self.pfad), self.pfad)
        self.addCleanup(p.beenden)
        thema = self.t.aktiv()
        p.bild(self.jetzt, thema, None)
        for a in p._abschnitte:
            a.faden.join(10)
            self.assertIsNotNone(a.bild)
        p.bild(self.jetzt, thema, None)
        alt = p.voll.copy()
        p._akt.seit -= 20
        p.bild(self.jetzt, thema, None)
        self.assertTrue(p.zustand["blende"])
        p._blende["seit"] -= 3
        p.bild(self.jetzt, thema, None)
        self.assertEqual(p.voll.size, 3840*2160*3//2)
        self.assertFalse((p.voll == alt).all())
        self.assertEqual(p._akt.element["id"], did)
