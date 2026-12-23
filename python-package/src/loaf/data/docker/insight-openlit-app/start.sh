#!/bin/bash
# start.sh - Run OpenLIT's own entrypoint beside loaf's gate; the container ends when either of them ends.
set -u

# OpenLIT takes these values from its environment. They come from files, so that `docker inspect` does not show them.
secrets=/run/secrets
for name in openlit-clickhouse openlit-session openlit-password; do
    if [ ! -s "$secrets/$name" ]; then
        echo "The secret $name is missing. Start OpenLIT with 'loaf run insight'." >&2
        exit 1
    fi
done

(
    INIT_DB_PASSWORD="$(cat "$secrets/openlit-clickhouse")"
    HOSTNAME=127.0.0.1
    export INIT_DB_PASSWORD HOSTNAME
    # The entrypoint reads the session key from its data folder. A link keeps the key itself out of that volume.
    mkdir -p /app/client/data
    ln -sfn "$secrets/openlit-session" /app/client/data/.nextauth_secret
    exec /app/client/scripts/entrypoint.sh
) &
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
