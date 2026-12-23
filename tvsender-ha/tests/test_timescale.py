import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app import dashboard, dashboard_daten, themen, timescale


class TimescaleTest(unittest.TestCase):
    def test_calendar_and_dst(self):
        now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
        start, _, _, _ = timescale.raster("12m", now, True)
        self.assertEqual((start.year, start.month), (2026, 1))
        now = datetime(2026, 3, 29, 12, tzinfo=timezone.utc)
        start, end, _, _ = timescale.raster("24h", now, False)
        self.assertEqual(end.timestamp()-start.timestamp(), 86400)

    def test_templates_and_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            t = themen.Themen(p, p)
            t.timescale_vorlagen()
            self.assertEqual(len(t.liste()["dashboards"]), len(timescale.VORLAGEN))
            t.timescale_vorlagen()
            self.assertEqual(len(t.liste()["dashboards"]), len(timescale.VORLAGEN))
            with self.assertRaises(themen.ThemenFehler):
                themen.dashboard_pruefen(dict(name="Test", vorlage="timescale",
                                             messreihe="DROP TABLE", zeitraum="24h"))

    def test_render_and_data_error(self):
        now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
        start, end, _, _ = timescale.raster("24h", now, False)
        d = dict(name="Test", vorlage="timescale", messreihe="batterie", zeitraum="24h")
        dashboard_daten._cache.clear()
        with patch.object(timescale, "abfragen", side_effect=ValueError("DB")):
            result = dashboard_daten.laden(d, now)
        self.assertIn("TimescaleDB", result["hinweis"])
        image = Image.new("RGB", (3400, 1166), "#163044")
        tafel = dashboard.Tafel(image, False)
        tafel.timescale(result)
        for bars in (False, True):
            tafel.timescale(dict(timescale=dict(zeiten=[start], daten={start: {"a": 0.1, "b": 0}},
                reihen=[("a","PV"),("b","Netz")], einheit="kWh" if bars else "kW",
                start=start, ende=end, balken=bars, grain="minute")))
        dashboard_daten._cache.clear()
