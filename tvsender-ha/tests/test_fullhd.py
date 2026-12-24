import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

from app import fullhd, kanal, web


class FullHDTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.k = kanal.Kanal("thema-test", self.root, threading.Event())
        self.k.nr = 14
        self.k.titel = "Kalender"
        self.sender = Mock()
        self.sender.nummer.side_effect = lambda n: self.k if n == 14 else None
        self.sender.finden.return_value = self.k
        self.sender.kanaele.return_value = [self.k]
        self.http = web.server(0, self.root, self.sender, None, host="127.0.0.1")
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.http.server_port}/"

    def get(self, pfad, method="GET"):
        return urllib.request.urlopen(urllib.request.Request(self.base + pfad, method=method), timeout=30)

    def test_adressen(self):
        for pfad, ziel in (("playlist.m3u", "thema-test/live.m3u8"),
                           ("1080p/playlist.m3u", "1080p/14/live.m3u8")):
            with self.get(pfad) as r:
                self.assertIn(self.base + ziel, r.read().decode())
        with self.get("1080p/14/live.ts", "HEAD") as r:
            self.assertEqual(r.headers["Content-Type"], "video/mpeg")
            self.assertEqual(r.headers["transferMode.dlna.org"], "Streaming")
        for pfad in ("1080p/15/live.ts", "1080p/14/../live.ts", "1080p/14/test.ts"):
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.get(pfad)
            self.assertEqual(err.exception.code, 404)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_encoder(self):
        for hw in (False, True):
            args = fullhd.befehl(self.root, hw)
            self.assertIn("h264_vaapi" if hw else "libx264", args)
            self.assertIn("1920", args[args.index("-vf")+1])
            self.assertEqual(args[args.index("-level:v")+1], "4.1")
            self.assertEqual(args[args.index("-c:a")+1], "copy")
            self.assertIn("0:a:0?", args)

    def test_geteilt_und_leerlauf(self):
        pool = fullhd.FullHD(self.root, self.sender, threading.Event())
        self.addCleanup(pool.schliessen)
        with patch.object(fullhd, "LEERLAUF_S", 0.25):
            lauf = pool.abruf(self.k)
            self.assertIs(lauf, pool.abruf(self.k))
            lauf.join(3)
            self.assertFalse(lauf.is_alive())
            self.assertFalse(lauf.ordner.exists())
            self.assertFalse(pool.laeufe)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg fehlt")
    @patch("app.fullhd.gpu.vaapi", return_value=False)
    def test_parallel(self, _):
        self.k.ordner.mkdir()
        p = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-re", "-f", "lavfi", "-i",
                              "color=c=blue:s=3840x2160:r=25", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                              "-c:v", "libx264", "-threads", "4", "-preset", "ultrafast", "-g", "50",
                              "-c:a", "aac", *self.k.hls_ausgabe()])
        try:
            def pruefen(daten, breite):
                res = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", "pipe:0"],
                                     input=daten, capture_output=True, timeout=15, check=True)
                video, audio = json.loads(res.stdout)["streams"]
                self.assertEqual((video["width"], video["height"]), (breite, breite*9//16))
                self.assertEqual(video["r_frame_rate"], "25/1")
                self.assertEqual(audio["codec_name"], "aac")
                if breite == 1920:
                    self.assertEqual(video["level"], 41)

            for prefix, breite in (("1080p/14/", 1920), ("thema-test/", 3840)):
                with self.get(prefix + "live.m3u8") as r:
                    seg = [l for l in r.read().decode().splitlines() if l.endswith(".ts")][-1]
                with self.get(prefix + seg) as r:
                    pruefen(r.read(), breite)
            with self.get("1080p/14/live.ts") as r:
                pruefen(r.read(188*200), 1920)
            self.assertEqual(len(list(self.root.glob("1080p-*"))), 1)
        finally:
            p.kill()
            p.wait()
