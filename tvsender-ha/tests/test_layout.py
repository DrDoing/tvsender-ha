"""Drei Bildbereiche, Metadaten und 30-auf-25-Wiedergabe."""
import tempfile
import io
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from app import mischer, quelle, szene, themen, verwaltung


class LayoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = szene.Szene(self.root)
        self.p = mischer.Programm(self.s, self.root)
        self.addCleanup(self.p.beenden)
        self.jetzt = datetime(2000, 1, 2, 12, 34, 56)
        self.v = quelle.Video(Path("2000-01-02_demo-test.mp4"), "demo-test", self.jetzt, 31, "3840x2160p30")

    def test_ablauf_miniatur(self):
        hintergrund = self.root / "hintergrund.jpg"
        Image.new("RGB", (640, 360), "navy").save(hintergrund)
        verw = verwaltung.Verwaltung(Mock(), self.root, Mock(), Mock())
        verw.themen.holen.return_value = {"hintergrund_pfad": hintergrund}
        daten = verw.ablauf_mini("standard", {"typ": "vollbild"})
        with Image.open(io.BytesIO(daten)) as bild:
            self.assertEqual(bild.size, (320, 180))

        video = self.root / "demo-test.mp4"
        video.touch()
        poster = self.root / ".thumbs" / "poster" / f"{video.stem}-{int(video.stat().st_mtime)}.jpg"
        poster.parent.mkdir(parents=True)
        Image.new("RGB", (640, 360), "red").save(poster)
        quelle_video = quelle.Video(video, "demo-test", self.jetzt, 31, "3840x2160p30")
        with patch.object(quelle, "fuer_ablauf", return_value=[quelle_video]), \
             patch.object(verwaltung.subprocess, "run") as ffmpeg:
            daten = verw.ablauf_mini("standard", {"typ": "video", "serie": "demo-test"})
            with Image.open(io.BytesIO(daten)) as bild:
                self.assertEqual(bild.size, (320, 180))
            ffmpeg.assert_not_called()
        self.assertIsNone(verw.ablauf_mini("standard", {"typ": "fotos", "ordner": "../privat"}))

    def test_vorschau_ungespeicherter_videoausschnitt(self):
        hintergrund = self.root / "hintergrund.png"
        Image.new("RGB", (640, 360), "green").save(hintergrund)
        bild = Image.new("RGB", (320, 180), "red")
        bild.paste("blue", (0, 90, 320, 180))
        puffer = io.BytesIO()
        bild.save(puffer, "PNG")
        verw = verwaltung.Verwaltung(Mock(), self.root, Mock(), Mock())
        thema = {"hintergrund_pfad": hintergrund, "ablauf": [{"typ": "vollbild"}], "balken": False}
        verw.themen.holen.side_effect = lambda _: dict(thema)
        entwurf = dict(element=1, hoehe_oben=300, hoehe_unten=300, balken=False, ablauf=[
            {"typ": "vollbild"}, {"typ": "video", "ansicht": "nativ", "schnitt_oben": 0}])
        with patch.object(verw, "ablauf_mini", return_value=puffer.getvalue()):
            a = Image.open(io.BytesIO(verw.vorschau("standard", entwurf)))
            entwurf["ablauf"][1]["schnitt_oben"] = 600
            b = Image.open(io.BytesIO(verw.vorschau("standard", entwurf)))
            self.assertGreater(a.getpixel((480, 270))[0], 200)
            self.assertGreater(b.getpixel((480, 270))[2], 200)
            entwurf["ablauf"][1]["ansicht"] = "ganz"
            c = Image.open(io.BytesIO(verw.vorschau("standard", entwurf)))
            self.assertGreater(c.getpixel((8, 270))[1], 100)
        self.assertEqual(thema["ablauf"], [{"typ": "vollbild"}])

    def test_speichern(self):
        t = themen.Themen(self.root, self.root)
        tid = t.aktiv()["id"]
        t.aendern(tid, dict(hoehe_oben=200, hoehe_unten=160, ablauf=[dict(typ="video")]))
        neu = themen.Themen(self.root, self.root).liste()["themen"][0]
        self.assertEqual((neu["hoehe_oben"], neu["hoehe_unten"]), (200, 160))
        self.assertEqual(neu["ablauf"][0]["schnitt_oben"], 180)
        for wert in [-2, 101, 2000, None]:
            with self.assertRaises(themen.ThemenFehler):
                t.aendern(tid, dict(hoehe_oben=wert))

    def test_layoutwechsel(self):
        for o, u in [(200, 160), (0, 100), (112, 0), (0, 0), (300, 300)]:
            thema = dict(hoehe_oben=o, hoehe_unten=u, ablauf=[dict(typ="vollbild", dauer=0)])
            self.p.bild(self.jetzt, thema, Mock())
            self.assertEqual(self.p.mh, 2160 - o - u)
            self.assertEqual(self.s.zeichnen(self.jetzt, thema, Mock(), "hintergrund").size, (3840, 2160))
            if o + u:
                balken = np.full((o+u)*3840*3//2, 210, np.uint8)
                self.p._balken_setzen(balken)
                for ebene, teiler in [(self.p._y, 1), (self.p._uv, 2)]:
                    a, b = o//teiler, (2160-u)//teiler
                    self.assertTrue(np.all(ebene[:a] == 210))
                    self.assertTrue(np.all(ebene[b:] == 210))
                    self.assertTrue(np.all(ebene[a:b] != 210))

    def test_dateiinfo(self):
        self.assertEqual(self.s.kamerainfo(self.jetzt.timestamp()), "Kamerabild von 12:34:56")
        self.s.layout(200, 160)
        v = mischer.VideoAbschnitt(self.p, self.v, oben=180, tempo=83, hoehe=1800)
        self.assertEqual(v.info, "Demo-Test 02.01.2000")
        for hw in [True, False]:
            cmd = v._befehl(hw)
            self.assertIn("crop=3840:1800:0:180", cmd[cmd.index("-vf")+1])
            self.assertIn("*6/5", cmd[cmd.index("-vf")+1])
        _, leer = self.s.balken(self.jetzt, {}, Mock())
        _, kopf = self.s.balken(self.jetzt, {}, Mock(), v.info)
        diff = np.any(np.asarray(kopf) != np.asarray(leer), axis=2)
        y, x = np.where(diff)
        self.assertLess(y.max(), 200)
        self.assertLess(abs((x.min()+x.max())/2 - 1920), 10)

    def test_kamera(self):
        Image.new("RGB", (4100, 2160), "blue").save(self.root / "latest-any.jpg")
        thema = dict(hoehe_oben=180, hoehe_unten=120, ablauf=[dict(typ="kamera", dauer=20)])
        self.p.bild(self.jetzt, thema, Mock())
        self.assertTrue(self.p._akt._bereit.wait(5))
        self.p.bild(self.jetzt, thema, Mock())
        self.assertEqual(self.p._letzte_mitte.size, 3840 * 1860 * 3 // 2)
        self.assertIn("Kamerabild von", self.s._cache["balken"][0][-1])

    def test_video(self):
        with patch.object(quelle, "fuer_ablauf", return_value=[self.v]), patch.object(mischer.VideoAbschnitt, "starten"):
            for ansicht in ["nativ", "ganz"]:
                thema = dict(hoehe_oben=200, hoehe_unten=160, ablauf=[dict(typ="video", ansicht=ansicht)])
                self.p.bild(self.jetzt, thema, Mock())
                v = self.p._akt
                v._bilder.put(bytearray([86]) * (v.breite * v.hoehe * 3 // 2))
                self.p._blende = None
                self.p.bild(self.jetzt, thema, Mock())
                self.assertEqual(self.p._y[200, 1920], 86)
                self.assertEqual(self.p._uv[999, 1920], 86)
                self.assertEqual(self.s._cache["balken"][0][-1], "Demo-Test 02.01.2000")
