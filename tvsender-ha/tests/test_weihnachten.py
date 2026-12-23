import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from app import config, kalender, mischer, musik, themen, vollbild


class Weihnachten(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        wurzel = Path(tmp.name)
        self.enterContext(patch.multiple(config, MEDIEN=wurzel, DATEN=wurzel))
        ordner = wurzel / "advent"
        (ordner / "kalender").mkdir(parents=True)
        for t in range(25):
            (ordner / "kalender" / f"bild-{t:02}.jpg").touch()
            if t:
                tag = ordner / f"{t:02}"
                tag.mkdir()
                for name in ("1.jpg", "2.mp4", "tagesvideo.mp4"):
                    (tag / name).touch()
        self.ablauf = [themen._kalender_element(dict(e, ordner="advent"), 1) for e in [
            dict(typ="kalender", weihnachten="rueckblick"), dict(typ="fotos", clip_ton="immer"),
            dict(typ="tagesvideo", pause_s=0), dict(typ="kalender"), dict(typ="fotos", tage="bisher")]]
        self.rest = {}

    def test_jahreswechsel(self):
        for d in ("2026-12-24", "2027-12-01", "2027-12-24"):
            self.assertIs(kalender.weihnachtsablauf(self.ablauf, date.fromisoformat(d), self.rest), self.ablauf)
        tage = []
        for d in ("2026-12-25", "2027-01-01", "2027-04-04", "2027-07-14", "2027-10-10", "2027-11-30"):
            plan = kalender.weihnachtsablauf(self.ablauf, date.fromisoformat(d), self.rest)
            self.assertEqual([e["typ"] for e in plan], ["kalender", "fotos", "tagesvideo"] * 5)
            runde = [e["spieltag"] for e in plan[::3]]
            self.assertEqual(runde[0], 24)
            self.assertEqual(len(set(runde)), 5)
            tage.extend(runde[1:])
        self.assertEqual(set(tage[:23]), set(range(1, 24)))

    def test_abschnitte(self):
        p = object.__new__(mischer.Programm)
        p._weihnachtstage, p._thema_fuer_aufbau, p.szene = {}, {}, Mock()
        with patch.object(mischer, "date") as datum:
            datum.today.return_value = date(2027, 8, 24)
            abschnitte = p._aufbauen(self.ablauf)
        self.assertEqual(len(abschnitte), 20)
        for i in range(0, 20, 4):
            tuer, foto, clip, video = abschnitte[i:i+4]
            self.assertIsInstance(tuer, vollbild.KalenderAbschnitt)
            self.assertIs(foto.eingang, tuer)
            for a in (clip, video):
                self.assertFalse(a._mit_ton)
                self.assertEqual(int(a.video.pfad.parent.name), tuer.tag)
            self.assertEqual(video.video.pfad.name, "tagesvideo.mp4")

    def test_bibliothek(self):
        token = musik.beginn("Test.mp3", 5)["id"]
        musik.block(token, 0, b"ab")
        self.assertEqual(musik.liste(), [])
        with self.assertRaises(ValueError):
            musik.block(token, 1, b"a")
        with patch.object(musik.subprocess, "run", return_value=Mock(returncode=0, stdout=b"mp3")):
            titel = musik.block(token, 2, b"cde")
        self.assertEqual(musik.liste(), [titel])
        self.assertEqual(themen._radio(titel), titel)
        self.assertEqual(musik.datei(titel["musik"]).read_bytes(), b"abcde")
        with self.assertRaises(themen.ThemenFehler):
            themen._radio({"musik": "../x.mp3"})
        with self.assertRaises(ValueError):
            musik.beginn("Test.mp3", musik.MAX+1)
