"""4K-Ausgabe bei Pufferwechsel, Überblendungen und verzögertem Senden."""

import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from app import live, mischer, quelle, vollbild


class PufferTest(unittest.TestCase):
    def setUp(self):
        self.p = mischer.Programm(Mock(), None)
        with patch("threading.Thread.start"):
            self.out = live._Ausgabe(None, self.p.voll, {})
        self.p.ausgabe = self.out
        self.balken = np.full(3840 * 600 * 3 // 2, 42, np.uint8)
        self.p.nv12_aus = lambda _: self.balken
        self.akt = mischer.VideoAbschnitt(self.p, quelle.Video(Path("test.mp4"), "", datetime.now(), 0, ""))
        self.akt._basis = np.full(3840 * 1560 * 3 // 2, 18, np.uint8)

    def zeige(self, wert, blende=None):
        self.akt._bilder.put(bytearray([wert]) * (2772 * 1560 * 3 // 2))
        self.p._bild_normal(None, {}, None, self.akt, blende, 0.5, 1)
        self.out.uebergeben(self.p.voll, True)
        self.assertIs(self.p.voll, self.out.puffer[self.out._bereit])

    def test_senden_blockiert(self):
        self.zeige(60)
        self.out._in_arbeit = self.out._bereit
        gesendet = self.p.voll
        vorher = gesendet.copy()
        for wert in (80, 90, 100):
            bereit = self.p.voll
            self.zeige(wert)
            self.assertIsNot(bereit, self.p.voll)
            self.assertTrue(np.array_equal(gesendet, vorher))
            for ebene, rand in ((self.p._y, 300), (self.p._uv, 150)):
                self.assertTrue(np.all(ebene[:rand] == 42))
                self.assertTrue(np.all(ebene[-rand:] == 42))
                self.assertTrue(np.all(ebene[rand:-rand, :534] == 18))
                self.assertTrue(np.all(ebene[rand:-rand, 534:-534] == wert))
                self.assertTrue(np.all(ebene[rand:-rand, -534:] == 18))

    def test_blenden_und_wechsel(self):
        self.zeige(50)
        self.zeige(100, {"mitte": self.p._letzte_mitte.copy(), "balken_t": 1})
        self.assertEqual(self.p._y[1000, 1000], 75)
        alt = self.p.voll.copy()
        voll = Mock(vollflaeche=True)
        voll.voll.return_value = np.full_like(alt, 110)
        self.p._bild_voll(None, {}, None, voll, {"voll": alt}, 0.5, 1)
        self.assertTrue(np.array_equal(self.p.voll, (alt.astype(np.uint16) + 110) // 2))
        self.out.uebergeben(self.p.voll, True)
        self.balken = np.full_like(self.balken, 77)
        for wert in (101, 102, 103):
            self.zeige(wert)
            self.assertEqual(self.p._y[0, 0], 77)

    def test_uebersprungene_bilder(self):
        a, b = bytearray(10), bytearray(10)
        self.akt._bilder.put(a)
        self.akt._bilder.put(b)
        self.assertIs(self.akt._rohdaten(3), b)
        self.assertIs(self.akt._frei.get_nowait(), a)
        self.assertTrue(self.akt._frei.empty())

    def test_clip_und_ton(self):
        clip = vollbild.ClipAbschnitt(self.p, Path("clip.mp4"), None)
        clip._flaeche = np.zeros_like(self.p.voll)
        clip.breite = clip.hoehe = 2
        clip._ton = b"ton"
        self.p.ton = Mock()
        roh = bytearray([123] * 6)
        for _ in range(2):
            clip._bilder.put(roh)
            bild = clip.voll({})
            self.assertIs(clip._frei.get_nowait(), roh)
            self.assertEqual(bild[0], 123)
            self.assertEqual(bild[3840 * 2160], 123)
        self.p.ton.einspielen.assert_called_once_with(b"ton", 0.0)
