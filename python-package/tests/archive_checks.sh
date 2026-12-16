#!/usr/bin/env bash
set -euo pipefail

# Run in a disposable container with test volumes mounted under /transfer.
[[ "${DISPOSABLE_ARCHIVE_TEST:-}" == 1 ]] || { echo 'Use the unittest Docker runner.' >&2; exit 2; }

# seed writes fixtures into the mounted volume; verify compares a restored copy.
case "${1:-}" in
    seed) root=/transfer ;;
    verify) root=$(mktemp -d) ;;
    *) exit 2 ;;
esac

# Create a namespaced model, a binary blob and Open WebUI state as transfer fixtures.
model="$root/models/config/hf.co/owner/repo:Q4_K_M.model"
mkdir -p "$(dirname "$model")" "$root/models/models/blobs" "$root/chats"
printf 'FROM /ollama/models/blobs/weights\n' > "$model"
printf 'model-fixture\000binary\377' > "$root/models/models/blobs/weights"

printf '{"num_ctx":16384}' > "$root/chats/settings.json"
printf 'SQLite format 3\000fixture\377' > "$root/chats/webui.db"

# The restored transfer tree must match the generated fixtures byte for byte.
if [[ "$1" == verify ]]; then
    diff -r -x ollama-version "$root/models" /transfer/models

    diff -r "$root/chats" /transfer/chats
fi
