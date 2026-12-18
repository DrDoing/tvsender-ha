"""Zoom, freier Zuschnitt und Übergang in die Spiegelung."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from app import kamera, themen


class ZoomTest(unittest.TestCase):
    def test_proportional(self):
        for h in (1560, 1800, 2160):
            for b in (960, 2751, 3840, 4800, 7680):
                e = dict(breite=b, weg=400, x=100, y=100)
                w, hoch = kamera.groesse_fuer((7680, 2160), e, h)
                self.assertLessEqual(abs(hoch - w*h/3840), 0.5)
                x, y, weg = kamera.bahn((7680, 2160), e, h)
                self.assertEqual((x + w + weg, y + hoch), (7680, 2160))
        self.assertEqual(kamera.groesse_fuer((7680, 2160), {"breite": 7680}, 1560), (5316, 2160))

    def test_wolken(self):
        bild = Image.new("RGB", (7680, 600), "blue")
        bild.paste("red", (0, 200, 7680, 600))
        e = dict(form="frei", breite=7680, hoehe=200, y=0)
        self.assertEqual(kamera.bahn(bild.size, e, 300), (0, 0, 0))
        for effekt in ("ausblenden", "spiegel", "schwarz", "dehnen"):
            mitte = kamera.vorschau(bild, {**e, "effekt": effekt}, 300)
            self.assertEqual(mitte.size, (3840, 300))
            self.assertEqual(mitte.getpixel((0, 0)), (0, 0, 255))
            if effekt == "spiegel":
                self.assertGreater(mitte.getpixel((5, 110))[2], 210)
                self.assertLess(mitte.getpixel((5, 299))[2], 5)
            elif effekt == "dehnen":
                self.assertEqual(mitte.getpixel((5, 299)), (0, 0, 255))
            else:
                self.assertEqual(mitte.getpixel((5, 150)), (0, 0, 0))
                self.assertEqual(mitte.getpixel((5, 98))[2] < 50, effekt == "ausblenden")

    def test_schmal(self):
        bild = Image.new("RGB", (7680, 1024), "green")
        e = dict(form="frei", breite=1920, hoehe=1024, weg=400)
        streifen, breite = kamera.streifen_fuer(bild, e, 512)
        self.assertEqual((streifen.width, breite), (1160, 960))
        v = kamera.vorschau(bild, e, 512)
        self.assertEqual(v.getpixel((0, 0)), (0, 0, 0))
        self.assertEqual(v.getpixel((1920, 0)), (0, 128, 0))

    def test_transparenter_verlauf(self):
        quelle = Image.new("RGB", (7680, 600), "blue")
        hintergrund = Image.new("RGB", (3840, 300), "red")
        e = dict(form="frei", breite=7680, hoehe=200, y=0, effekt="transparent", richtung="aus")
        mitte = kamera.vorschau(quelle, e, 300, hintergrund)
        self.assertEqual(mitte.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(mitte.getpixel((0, 299)), (255, 0, 0))
        r, _, b = mitte.getpixel((0, 86))
        self.assertGreater(r, 0)
        self.assertGreater(b, 0)
        with tempfile.TemporaryDirectory() as tmp:
            pfad = Path(tmp) / "panorama.png"
            quelle.save(pfad)
            p = Mock(mh=300)
            p.szene.kameradatei.return_value = (pfad, 1)
            p.nv12_aus.return_value = kamera.nv12(hintergrund)
            k = kamera.Kamera(p, e)
            k.starten()
            try:
                self.assertTrue(k._bereit.wait(5))
                bild = k.mitte({}).reshape(450, 3840)
                basis = kamera.nv12(hintergrund).reshape(450, 3840)
                blau = kamera.nv12(Image.new("RGB", (3840, 300), "blue")).reshape(450, 3840)
                np.testing.assert_array_equal(bild[150:300], basis[150:300])
                np.testing.assert_array_equal(bild[:70], blau[:70])
                np.testing.assert_array_equal(bild[375:], basis[375:])
            finally:
                k.beenden()
                k.warten(2)
        self.assertEqual(themen._ablauf([dict(e, typ="kamera")])[0]["effekt"], "transparent")

    def test_zoom_mit_schwenk(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfad = Path(tmp) / "panorama.png"
            bild = Image.new("RGB", (7680, 256), "red")
            bild.paste("blue", (2000, 0, 7680, 256))
            bild.save(pfad)
            p = Mock(mh=128)
            p.szene.kameradatei.return_value = (pfad, 1)
            k = kamera.Kamera(p, dict(breite=960, x=0, weg=1920, dauer=10, richtung="rechts"))
            k.starten()
            try:
                self.assertTrue(k._bereit.wait(5))
                with patch.object(kamera.time, "monotonic", return_value=k.seit):
                    a = k.mitte({}).copy()
                with patch.object(kamera.time, "monotonic", return_value=k.seit+10):
                    b = k.mitte({}).copy()
                self.assertEqual(a.size, 3840*128*3//2)
                self.assertGreater(a[1920], b[1920])
            finally:
                k.beenden()
                k.warten(2)

    def test_speichern(self):
        e = dict(typ="kamera", form="frei", breite=7680, hoehe=720, effekt="spiegel", x=44.5, y=0)
        daten = themen._ablauf([e])[0]
        for k, v in e.items():
            self.assertEqual(daten[k], v)
        for falsch in (dict(breite=0), dict(hoehe=-1), dict(effekt="ungültig"), dict(form="x")):
            with self.assertRaises(themen.ThemenFehler):
                themen._ablauf([{**e, **falsch}])
