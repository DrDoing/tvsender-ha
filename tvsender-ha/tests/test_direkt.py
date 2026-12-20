import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import ImageFont

from app import direkt, themen


class DirektTest(unittest.TestCase):
    def test_code_und_impuls(self):
        with patch.object(direkt, "_schrift", return_value=ImageFont.load_default()):
            ms = 1_800_000_123_456
            for n in (0, 4, 5, 49, 50, 99, 100, 65537):
                im = direkt.bild(n, ms)
                code = sum((im.getpixel((74 + 24 * i, 640))[0] > 128) << i for i in range(48))
                self.assertEqual(code & 65535, n % 65536)
                self.assertEqual(code >> 16, ms % (2 ** 32))
                self.assertEqual(im.getpixel((640, 540))[1] > 128, n % 100 < 5)

    def test_bitraten(self):
        self.assertEqual(direkt.bitrate("/probe.ts"), 6)
        for rate in (2, 6, 12, 24):
            wert = direkt.bitrate(f"/probe.ts?mbit={rate}")
            self.assertEqual(wert, rate)
            args = direkt.befehl(wert)
            self.assertEqual(args[args.index("-muxrate") + 1], str(rate * 1_000_000))
        for falsch in ("0", "", "-2", "6&mbit=24", "25", "2.5"):
            with self.assertRaises(ValueError):
                direkt.bitrate("/probe.ts?mbit=" + falsch)

    def test_testmodus_nur_auf_wunsch(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = themen.Themen(Path(tmp), Path(tmp))
            tid = t.anlegen("Probe")
            self.assertFalse(t.holen(tid).get("latenztest"))
            with self.assertRaises(themen.ThemenFehler):
                t.aendern(tid, {"latenztest": "false"})
            t.aendern(tid, {"latenztest": True, "eigener_kanal": True})
            self.assertTrue(t.holen(tid)["latenztest"])
            self.assertFalse(t.holen(t.anlegen("Kopie", tid)).get("latenztest"))
            t.aendern(tid, {"latenztest": False})
            self.assertFalse(t.holen(tid)["latenztest"])
