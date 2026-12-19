#!/usr/bin/env bash
# Count source lines of code in the tracked files: code, comment and blank lines per language.
#
# The count is deliberately line-based: it is cheap, needs no language parsers, and treats a comment as a line
# whose first non-space characters are a comment marker. Inline comments stay code, and docstrings stay code.
set -euo pipefail

# git ls-files resolves paths against the repository root, so count from there even when called elsewhere.
cd "$(dirname "$0")/.."

# Keep --help side-effect free: no files are read and no repository is required.
if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    echo "Use scripts/slocs.sh [PATH...]"
    echo "Counts tracked source files by language. Pass paths to limit the count."
    exit 0
fi

# Map a file name to a language. The base name is checked before the extension because Dockerfiles and Debian
# maintainer scripts have no extension or a name that would otherwise look unknown. Returning 1 lets the caller
# skip data, documentation and binary files without a second list of excluded extensions.
language() {
    case ${1##*/} in
        Dockerfile|*.dockerfile) echo Dockerfile ;;
        postinst|prerm|postrm|preinst|control|rules) echo Debian ;;
        *.*)
            case ${1##*.} in
                py) echo Python ;;
                sh|bash) echo Shell ;;
                js|mjs|cjs) echo JavaScript ;;
                ts) echo TypeScript ;;
                css) echo CSS ;;
                html|htm) echo HTML ;;
                yml|yaml) echo YAML ;;
                toml) echo TOML ;;
                ini) echo INI ;;
                service) echo systemd ;;
                *) return 1 ;;
            esac ;;
        *) return 1 ;;
    esac
}

# Count one file with awk in a single pass. Leading whitespace is stripped before matching so indented comment
# lines still count as comments. The rules are intentionally per language family: hash comments cover Python,
# Shell, YAML, TOML, INI, Dockerfile, systemd and Debian; slash/star covers JS, TS and CSS; HTML uses its own
# marker. Everything else on a non-blank line is code.
count_file() {

    awk -v lang="$2" '
        /^[[:space:]]*$/ { blank++; next }
        {
            line = $0
            sub(/^[[:space:]]+/, "", line)
            if (lang == "Python" || lang == "Shell" || lang == "YAML" || lang == "TOML" ||
                lang == "INI" || lang == "Dockerfile" || lang == "systemd" || lang == "Debian") {
                if (line ~ /^#/) { comment++; next }
            } else if (lang == "JavaScript" || lang == "TypeScript" || lang == "CSS") {
                if (line ~ /^\/\// || line ~ /^\/\*/ || line ~ /^\*/) { comment++; next }
            } else if (lang == "HTML") {
                if (line ~ /^<!--/) { comment++; next }
            }
            code++
        }
        END { printf "%d %d %d\n", code, comment, blank }
    ' "$1"
}

# Ask git for the tracked files when possible: that skips ignored caches, build output and generated data
# without maintaining an exclude list. A NUL-delimited list is used because file names may contain spaces or
# newlines. Outside a work tree, fall back to every regular file under the selected paths.
files=$(mktemp)
trap 'rm -f "$files"' EXIT
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git ls-files -z -- "${@:-.}" >"$files"
else
    find "${@:-.}" -type f -print0 >"$files"
fi

# Aggregate by language in associative arrays. `${array[$lang]:-0}` is required because `set -u` treats a
# missing key as an unset variable.
declare -A code=() comment=() blank=() count=()

# `-d ''` reads one NUL-delimited entry, matching the list above. Symlinks are skipped so the packaged config
# symlink is not counted a second time next to its target, and `language` returning nonzero is the source
# filter. The outer loop reads from the file with a redirection rather than a pipe, so the counters are updated
# in the current shell; the inner process substitution only feeds the three numbers to this iteration.
while IFS= read -r -d '' file; do
    [[ -f $file && ! -L $file ]] || continue
    lang=$(language "$file") || continue
    read -r c m b < <(count_file "$file" "$lang")

    code[$lang]=$(( ${code[$lang]:-0} + c ))
    comment[$lang]=$(( ${comment[$lang]:-0} + m ))
    blank[$lang]=$(( ${blank[$lang]:-0} + b ))
    count[$lang]=$(( ${count[$lang]:-0} + 1 ))
done <"$files"

# The language order in an associative array is unspecified, so the second loop sorts the keys before printing.
# The two SLOC columns answer both questions: code only, and code plus comment lines.
printf '%-12s %6s %8s %8s %8s %8s %8s\n' Language Files Code Comment Blank SLOC With-comments
printf '%-12s %6s %8s %8s %8s %8s %8s\n' ------------ ------ -------- -------- -------- -------- -------------

# Seed the totals, then print one row per language in sorted order.
total_code=0 total_comment=0 total_blank=0 total_files=0
while read -r lang; do
    c=${code[$lang]:-0} m=${comment[$lang]:-0} b=${blank[$lang]:-0} n=${count[$lang]:-0}

    printf '%-12s %6d %8d %8d %8d %8d %8d\n' "$lang" "$n" "$c" "$m" "$b" "$c" "$(( c + m ))"
    total_code=$(( total_code + c ))
    total_comment=$(( total_comment + m ))
    total_blank=$(( total_blank + b ))
    total_files=$(( total_files + n ))
done < <(printf '%s\n' "${!code[@]}" | sort)
printf '%-12s %6s %8s %8s %8s %8s %8s\n' ------------ ------ -------- -------- -------- -------- -------------
printf '%-12s %6d %8d %8d %8d %8d %8d\n' Total "$total_files" "$total_code" "$total_comment" "$total_blank" \
    "$total_code" "$(( total_code + total_comment ))"

# Repeat the two definitions in words so the column names need no legend.
printf '\nSLOC without comments: %d\nSLOC with comments:    %d\n' "$total_code" "$(( total_code + total_comment ))"
