"""Einstieg: Kanaele starten und ueber HTTP ausliefern."""

import logging
import signal
import threading

from . import config, web
from .leistung import Diagnose
from .live import Live, ThemenKanal
from .protokoll import PUFFER
from .sender import Abrufkanal, Sender
from .themen import Themen
from .verwaltung import Verwaltung

log = logging.getLogger("tv_sender")


def main() -> None:
    opts = config.load()
    logging.basicConfig(
        level=getattr(logging, opts.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    PUFFER.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(PUFFER)
    log.info("liview-Ordner %s, HLS unter %s, Port %d", opts.liview_path, config.HLS_ROOT, config.PORT)
    if not opts.liview_path.is_dir():
        log.warning("%s fehlt - laeuft liview mit diesem storage_path?", opts.liview_path)

    stop = threading.Event()
    themen = Themen(config.DATEN, opts.liview_path)
    if opts.timescale_passwort:
        themen.timescale_vorlagen()
    live = Live(config.HLS_ROOT, stop, opts.liview_path, themen)
    # Zeitraffer wie die Serienkanaele nur bei Abruf; Live ist ein eigener Faden
    zeitraffer = Abrufkanal("zeitraffer", "Zeitraffer", 1, config.HLS_ROOT, opts.liview_path,
                            opts.zeitraffer_anzahl)
    live.start()
    sender = Sender([zeitraffer, live], config.HLS_ROOT, opts.liview_path, opts.serien_anzahl, config.DATEN, stop,
                    themen, lambda tid: ThemenKanal(tid, config.HLS_ROOT, opts.liview_path, themen))
    sender.start()

    verwaltung = Verwaltung(live, opts.liview_path, themen, sender)
    verwaltung.leistung = Diagnose(live, sender, opts.leistung_sensor)
    threading.Thread(target=verwaltung.leistung.sammeln, args=(stop,), name="leistung", daemon=True).start()
    httpd = web.server(config.PORT, config.HLS_ROOT, sender, verwaltung)

    def beenden(*_):
        log.info("TV-Sender wird beendet")
        stop.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, beenden)
    signal.signal(signal.SIGINT, beenden)
    log.info("Playlist: http://<HA-IP>:%d/playlist.m3u", config.PORT)
    with httpd:
        httpd.serve_forever()
    live.join(15)


if __name__ == "__main__":
    main()
