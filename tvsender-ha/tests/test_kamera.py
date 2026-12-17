import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from app import kamera, mischer, szene, themen


class KameraTest(unittest.TestCase):
    def test_bahn(self):
        self.assertEqual(kamera.bahn((7680, 2160), {}), (1720, 300, 400))
        self.assertEqual(kamera.bahn((7680, 2160), dict(x=100, y=100)), (3440, 600, 400))
        self.assertEqual(kamera.bahn((7680, 2160), dict(x=0, y=0, weg=3840)), (0, 0, 3840))
        self.assertEqual(kamera.bahn((7680, 2160), dict(richtung="aus")), (1920, 300, 0))
        self.assertEqual(kamera.bahn((3840, 1560), {}), (0, 0, 0))
        self.assertIsNone(kamera.bahn((1920, 1080), {}))

    def test_bewegung(self):
        for links in (True, False):
            for sanft in (True, False):
                weg = [kamera.position(i, 20, 400, links, sanft) for i in range(21)]
                self.assertEqual(weg, sorted(weg, reverse=links))
                self.assertEqual(weg[10], 200)
                self.assertTrue(all(x % 2 == 0 for x in weg))
        self.assertEqual([kamera.position(i, 0, 400, False, True) for i in (0, 30, 60)], [0, 400, 0])

    def test_editor(self):
        e = themen._ablauf([{"typ": "kamera", "dauer": 15}])[0]
        self.assertEqual((e["richtung"], e["weg"], e["bewegung"]), ("wechselnd", 400, "sanft"))
        self.assertEqual(themen._ablauf([e]), [e])
        for falsch in (dict(x=-1), dict(y=101), dict(weg=301), dict(richtung="oben")):
            with self.assertRaises(themen.ThemenFehler):
                themen._ablauf([{**e, **falsch}])

    def test_native_pixel_und_aktualisierung(self):
        with tempfile.TemporaryDirectory() as tmp:
            pfad = Path(tmp)
            bild = Image.new("RGB", (7680, 2160), "blue")
            bild.paste("red", (1720, 300, 2120, 1860))
            bild.save(pfad / "latest.jpg")
            del bild
            p = mischer.Programm(szene.Szene(pfad), pfad)
            k = p._aufbauen([{"typ": "kamera", "dauer": 10}])[0]
            k.starten()
            try:
                self.assertTrue(k._bereit.wait(5))
                with patch.object(kamera.time, "monotonic", return_value=k.seit):
                    anfang = k.mitte({}).copy()
                with patch.object(kamera.time, "monotonic", return_value=k.seit + 10):
                    ende = k.mitte({}).copy()
                self.assertEqual(anfang.size, 3840 * 1560 * 3 // 2)
                self.assertGreater(anfang[50], ende[50])
                self.assertTrue(np.array_equal(anfang.reshape(-1, 3840)[:, 400:],
                                               ende.reshape(-1, 3840)[:, :-400]))
                Image.new("RGB", (7680, 2160), "white").save(pfad / "neu.jpg")
                (pfad / "neu.jpg").replace(pfad / "latest.jpg")
                limit = time.monotonic() + 5
                while k.mitte({})[0] < 220 and time.monotonic() < limit:
                    time.sleep(0.1)
                self.assertGreater(k.mitte({})[0], 220)
                k2 = kamera.Kamera(p, {})
                with patch.object(k2, "vorbereiten"):
                    k2.starten()
                self.assertNotEqual(k.links, k2.links)
            finally:
                k.beenden()
                k.warten(2)
            self.assertFalse(k._faden.is_alive())
