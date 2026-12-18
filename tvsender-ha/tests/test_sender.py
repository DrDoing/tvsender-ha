import json
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import config, gpu, leistung, mischer, quelle, sender, themen


class KanalnummerTest(unittest.TestCase):
    def test_wunschkanal_und_reservierung(self):
        with tempfile.TemporaryDirectory() as tmp:
            wurzel = Path(tmp)
            t = themen.Themen(wurzel, wurzel)
            tid = t.aktiv()["id"]
            anders = t.anlegen("Anderes Thema")
            (wurzel / "kanalnummern.json").write_text(json.dumps({"sonnenaufgang": 7}), encoding="utf-8")

            def kanal(tid):
                k = Mock(tid=tid, titel=tid)
                k.name = f"thema-{tid}"
                return k

            def erzeugen():
                with patch.object(quelle, "serien", return_value=set()):
                    return sender.Sender([Mock(), Mock()], wurzel, wurzel, 1, wurzel, threading.Event(), t, kanal)

            s = erzeugen()
            s.thema_aendern(tid, {"eigener_kanal": True})
            s.themen_aktualisieren()
            self.assertEqual(s.themen_nummern()[tid], 8)
            self.assertEqual(s.nummer(8).tid, tid)
            s.thema_aendern(tid, {"kanalnummer": 20})
            self.assertIsNone(s.nummer(8))
            self.assertEqual(s.nummer(20).tid, tid)

            for nr in (1, 2, 7, 20, 3.5, True):
                with self.assertRaises(themen.ThemenFehler):
                    s.thema_aendern(anders, {"eigener_kanal": True, "kanalnummer": nr})
                self.assertFalse(t.holen(anders).get("eigener_kanal", False))

            s.thema_aendern(tid, {"eigener_kanal": False})
            s.themen_aktualisieren()
            self.assertIsNone(s.nummer(20))
            with self.assertRaises(themen.ThemenFehler):
                s.thema_aendern(anders, {"eigener_kanal": True, "kanalnummer": 20})

            s.thema_aendern(anders, {"eigener_kanal": True, "kanalnummer": 15})
            s.themen_aktualisieren()
            self.assertEqual(s.nummer(15).tid, anders)

            s = erzeugen()
            self.assertEqual(s.themen_nummern()[tid], 20)
            self.assertEqual(s.nummer(15).tid, anders)
            s.thema_aendern(tid, {"eigener_kanal": True, "kanalnummer": None})
            s.themen_aktualisieren()
            self.assertEqual(s.nummer(20).name, f"thema-{tid}")


class KalenderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        wurzel = Path(tmp.name)
        for tag in ("01", "02"):
            for name in (f"kalender/{tag}.jpg", f"{tag}/clip.mp4", f"{tag}/tagesvideo.mp4"):
                pfad = wurzel / "advent" / name
                pfad.parent.mkdir(parents=True, exist_ok=True)
                pfad.touch()
        medien = patch.object(config, "MEDIEN", wurzel)
        medien.start()
        self.addCleanup(medien.stop)
        self.programm = SimpleNamespace(szene=Mock(), _thema_fuer_aufbau={})

    def clips(self, tag=2, typ="fotos", **werte):
        element = dict(typ=typ, ordner="advent", tage="bisher", pause_s=0, **werte)
        with patch.object(mischer, "date") as datum:
            datum.today.return_value = date(2026, 12, tag)
            return mischer.Programm._kalender_abschnitte(self.programm, element, [element], [])

    def test_ton(self):
        for modus, erwartung in [(None, [False, True]), ("heute", [False, True]),
                                 ("immer", [True, True]), ("aus", [False, False])]:
            clips = self.clips(**({"clip_ton": modus} if modus else {}))
            self.assertEqual([c._mit_ton for c in clips], erwartung)
            self.assertTrue(all(c.name.startswith("Clip ") for c in clips))
        self.assertEqual([c._mit_ton for c in self.clips(3)], [False, False])
        self.assertEqual([c._mit_ton for c in self.clips(typ="tagesvideo")], [False])

    def test_editor(self):
        e = dict(typ="fotos", ordner="advent")
        self.assertEqual(themen._ablauf([e])[0]["clip_ton"], "heute")
        self.assertEqual(themen._ablauf([dict(e, clip_ton="aus")])[0]["clip_ton"], "aus")
        with self.assertRaises(themen.ThemenFehler):
            themen._ablauf([dict(e, clip_ton="falsch")])


class DiagnoseTest(unittest.TestCase):
    def test_messung(self):
        live = SimpleNamespace(nr=2, zustand=dict(laeuft_seit="a", verspaetet=0, gesendet=0))
        kanal = SimpleNamespace(nr=14, zustand=dict(laeuft_seit=None, verspaetet=0))
        d = leistung.Diagnose(live, SimpleNamespace(themenkanaele=lambda: [kanal]), "")
        with patch.object(leistung.time, "monotonic", side_effect=[100, 110, 120]), \
                patch.object(leistung.system, "cgroup", return_value=None), \
                patch.object(leistung.system, "_stat", side_effect=[{"usage_usec": 0},
                            {"usage_usec": 15000000}, {}]), \
                patch.object(leistung, "_ffmpeg", side_effect=[{1: 2}, {1: 7}, {}]):
            d.messen()
            self.assertIsNone(d.verlauf()["kanaele"][0]["fps"])
            live.zustand.update(gesendet=250, verspaetet=3)
            kanal.zustand.update(laeuft_seit="b", programm={"abschnitt": "Clip 01/privat.mp4"})
            d.messen()
            m = d.verlauf()
            self.assertEqual((m["cpu"], m["ffmpeg"]), (150, 50))
            a, b = m["kanaele"]
            self.assertEqual((a["fps"], a["wiederholt_min"]), (25, 18))
            self.assertEqual(b["inhalt"], "Clip")
            self.assertIsNone(b["fps"])
            kanal.zustand.update(laeuft_seit=None)
            live.zustand.update(laeuft_seit=None)
            d.messen()
            live.zustand.update(laeuft_seit="c", gesendet=0, verspaetet=0)
            d.messen()
            self.assertIsNone(d.verlauf()["kanaele"][0]["fps"])
            self.assertEqual(len(d.verlauf(True)), 3)
            self.assertNotIn("privat", json.dumps(d.verlauf(True)))

    def test_sensor(self):
        with patch.object(leistung.ha, "verfuegbar", return_value=True), \
                patch.object(leistung.ha, "zustand") as lesen:
            for wert, einheit, erwartet in [("0.032", "kW", 32), ("18.5", "W", 18.5),
                                            ("unavailable", "W", None), ("45", "Wh", None)]:
                lesen.return_value = {"state": wert, "attributes": {"unit_of_measurement": einheit}}
                self.assertEqual(leistung._watt("sensor.test"), erwartet)

    def test_4k(self):
        self.assertEqual((gpu.BREITE, gpu.HOEHE, gpu.FPS, gpu.BITRATE), (3840, 2160, 25, "22M"))
