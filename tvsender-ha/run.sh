#!/usr/bin/with-contenv bash
# with-contenv uebernimmt die Container-Umgebung (TZ) aus s6.
set -e
echo "TV-Sender startet"
exec python3 -m app.main
