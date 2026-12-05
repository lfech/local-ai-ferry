#!/bin/bash
# loaf standalone backup launcher v1
set -euo pipefail

# The embedded runtime target is Linux amd64 only.
if [[ $(uname -sm) != "Linux x86_64" ]]; then
    echo "This loaf executable requires Linux on an amd64 CPU." >&2
    exit 1
fi

# LOAF_RUNTIME_LOCK
# Resolve and lock the shared runtime cache before unpacking.
lock_loaf_runtime
runtime_parent="$loaf_data_home/loaf/runtime"
runtime="$runtime_parent/@BUNDLE_ID@"

# Refuse symlinked caches that could redirect writes outside the user's home.
if [[ -L "$runtime_parent" || -L "$runtime" ]]; then
    echo "loaf runtime cache must be a local directory." >&2
    exit 1
fi

# Unpack once into a staging directory and publish it atomically.
if [[ ! -x "$runtime/python/bin/python3" ]]; then
    (
        umask 077
        mkdir -p -- "$runtime_parent"
        staging=$(mktemp -d "$runtime_parent/.unpack-XXXXXXXX")
        trap 'rm -rf -- "$staging"' EXIT

        start=$(awk '/^__LOAF_PAYLOAD__$/ { print NR + 1; exit }' "$0")
        tail -n "+$start" -- "$0" | tar -xzf - -C "$staging"

        mv -T --no-clobber -- "$staging" "$runtime"
    )
fi
# Pass the executable path and payload hash to the signed runtime.
export LOAF_RELEASE_EXECUTABLE LOAF_RELEASE_PAYLOAD_SHA256
LOAF_RELEASE_EXECUTABLE=$(readlink -f -- "$0")
LOAF_RELEASE_PAYLOAD_SHA256=@BUNDLE_ID@

# License mode verifies the payload, then prints the bundled license.
if [[ $# == 1 && $1 == --license ]]; then
    "$runtime/python/bin/python3" -I -c '
from pathlib import Path
from loaf.signing import check
raise SystemExit(not check("standalone", project=Path.cwd(), config_dir=None, system=False))
'

    exec cat -- "$runtime/LICENSE.txt"
fi

# Python writes the bytecode of the modules it imports into this runtime cache, once.
exec "$runtime/python/bin/python3" -I -c 'from loaf.cli import main; raise SystemExit(main(verify_code="standalone"))' "$@"
__LOAF_PAYLOAD__
