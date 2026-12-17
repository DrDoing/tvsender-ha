"""Ausschnitt, Tempo und Wiederverwendung des nativen Mittelfelds."""
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from app import mischer, quelle, themen


class VideoTest(unittest.TestCase):
    def setUp(self):
        self.video = quelle.Video(Path("test.mp4"), "test", datetime.now(), 1, "h264-high51-3840x2160p30")
        self.p = Mock(mh=1560)

    def test_vorgaben_und_editor(self):
        with patch.object(quelle, "fuer_ablauf", return_value=[self.video]):
            for daten, erwartet in [({}, (300, 83)), ({"schnitt_oben": 0, "tempo": 50}, (0, 50)),
                                    ({"ansicht": "ganz", "tempo": 100}, (None, 100))]:
                e = {"typ": "video", **daten}
                for ablauf in ([e], themen._ablauf([e])):
                    v, = mischer.Programm._aufbauen(self.p, ablauf)
                    self.assertEqual((v.oben, v.tempo), erwartet)
        for daten in ({"schnitt_oben": 123}, {"schnitt_oben": 602}, {"tempo": 0}, {"ansicht": "x"}):
            with self.assertRaises(themen.ThemenFehler):
                themen._ablauf([{"typ": "video", **daten}])

    def test_filter(self):
        for oben in (0, 300, 600):
            v = mischer.VideoAbschnitt(self.p, self.video, oben=oben, tempo=75)
            self.assertEqual((v.breite, v.hoehe), (3840, 1560))
            for hardware in (False, True):
                cmd = v._befehl(hardware)
                vf = cmd[cmd.index("-vf") + 1]
                self.assertIn(f"crop=3840:1560:0:{oben}", vf)
                self.assertNotIn("scale", vf)
                self.assertIn("setpts=(PTS-STARTPTS)*100/75", vf)
                self.assertIn("fps=25", vf)

    def test_puffer_bleibt_bis_zum_naechsten_bild(self):
        v = mischer.VideoAbschnitt(self.p, self.video, oben=0)
        self.p.zustand = {"video_stockt": 0}
        a, b = bytearray([10] * 6), bytearray([30] * 6)
        v._bilder.put(a)
        self.assertTrue(np.shares_memory(v.mitte({}), np.frombuffer(a, np.uint8)))
        self.assertTrue(np.all(v.mitte({}) == 10))
        self.assertTrue(v._frei.empty())
        v._bilder.put(b)
        self.assertTrue(np.all(v.mitte({}) == 30))
        self.assertIs(v._frei.get_nowait(), a)
        self.p.szene.mitte.assert_not_called()
