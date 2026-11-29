"""Die letzten Logzeilen im Speicher, fuer die Verwaltungsseite.

Das Add-on-Log ist ueber die HA-API nicht lesbar (gemessen 27.10.2026); so kann
man es ueber Ingress ansehen, ohne in die Supervisor-Oberflaeche zu muessen.
"""

import logging
from collections import deque

ZEILEN = 500


class Puffer(logging.Handler):
    def __init__(self):
        super().__init__()
        self.zeilen: deque[str] = deque(maxlen=ZEILEN)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.zeilen.append(self.format(record))
        except Exception:  # noqa: BLE001 - Logging darf nie selbst scheitern
            pass


PUFFER = Puffer()
