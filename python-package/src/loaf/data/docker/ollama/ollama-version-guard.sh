#!/usr/bin/env bash
# ollama-version-guard.sh - Refuse an Ollama downgrade on a model store.
# Usage: ollama-version-guard DIRECTORY [COMMAND...]
# DIRECTORY/ollama-version holds the newest Ollama version that has used the store. An older Ollama may misread what a
# newer one wrote, so this image's version must not be older. Otherwise record it and run the command, if any.
set -euo pipefail
directory=$1
shift
current=$(< /usr/local/lib/loaf/ollama-version)
recorded=
[[ ! -e "$directory/ollama-version" ]] || recorded=$(< "$directory/ollama-version")

if [[ -n "$recorded" && ! "$recorded" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    printf 'The recorded Ollama version in %s/ollama-version is damaged.\n' "$directory" >&2
    exit 1
fi

# sort -V orders version numbers; the older of two different versions comes first.
if [[ -n "$recorded" && "$recorded" != "$current" \
      && "$(printf '%s\n' "$recorded" "$current" | sort -V | head -n 1)" == "$current" ]]; then
    printf 'Ollama %s cannot use these models: Ollama %s has used them. Downgrades are not allowed.\n' \
        "$current" "$recorded" >&2
    printf 'Set [images] to Ollama %s or newer and run loaf build.\n' "$recorded" >&2
    exit 1
fi

if [[ "$recorded" != "$current" ]]; then
    mkdir -p -- "$directory"
    printf '%s\n' "$current" > "$directory/ollama-version.tmp"
    mv -fT -- "$directory/ollama-version.tmp" "$directory/ollama-version"
fi

(( $# == 0 )) || exec "$@"
