#!/bin/bash
# start.sh - Run OpenLIT's own entrypoint beside loaf's gate; the container ends when either of them ends.
set -u

# OpenLIT needs neither of the gate's credentials.
env -u LOAF_OPENLIT_ADMIN_PASSWORD -u LOAF_OPENLIT_CLIENT_SECRET /app/client/scripts/entrypoint.sh &
openlit=$!
node /opt/loaf/gate.js &
gate=$!

# Stop both children and wait until OpenLIT has closed its database.
stop() {
    kill -TERM "$openlit" "$gate" 2>/dev/null
    wait "$openlit" "$gate" 2>/dev/null
}
trap 'stop; exit 0' TERM INT

wait -n "$openlit" "$gate"
stop
exit 1
