#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# TAG builds the release assets from the tagged commit. The flag modes build from the working files.
usage='Use scripts/build-release.sh {TAG|--binary-only|--debian-only|--packages} [OUTPUT_DIRECTORY] [--full-licenses] [--default-config-dir=DIR], or scripts/build-release.sh --reset-version-counter'
full_licenses=0
default_config_dir=
positional=()
for arg in "$@"; do
    case "$arg" in
        --full-licenses) full_licenses=1 ;;
        --default-config-dir=*) default_config_dir=${arg#*=} ;;
        *) positional+=("$arg") ;;
    esac
done

# Accept one or two positional arguments: mode and optional output directory.
if (( ${#positional[@]} < 1 || ${#positional[@]} > 2 )); then
    echo "$usage" >&2
    exit 2
fi
mode=${positional[0]}
output=${positional[1]:-data/dist}
host_python=${LOAF_BUILD_PYTHON:-python3}
# Flag modes build from the working tree; any other mode is a release tag.
working_files=0
case "$mode" in
    --binary-only|--debian-only|--packages|--reset-version-counter) working_files=1 ;;
esac
if [[ $mode == --reset-version-counter ]] && (( $# != 1 )); then
    echo "$usage" >&2
    exit 2
fi

counter_file=
# Working-file builds share a version counter and a lock file.
if (( working_files )); then
    counter_file=data/package-version-counter
    counter_lock="$counter_file.lock"
    mkdir -p -- data
    if [[ -L $counter_lock || ( -e $counter_lock && ! -f $counter_lock ) ]]; then
        echo "The package build lock must be a regular file: $counter_lock" >&2
        exit 1
    fi
    exec {package_lock_fd}>>"$counter_lock"
    if ! flock --exclusive --nonblock "$package_lock_fd"; then
        echo 'A local package build is already running. Wait for it to finish.' >&2
        exit 1
    fi
fi

# Reset drops the counter; the next local build starts at build number 1.
if [[ $mode == --reset-version-counter ]]; then
    rm -f -- "$counter_file"
    echo 'Package version counter reset. The next local build will use build number 1.'
    exit 0
fi

# A tag build must match the package version so release assets cannot drift.
if (( ! working_files )); then
    if [[ -n $default_config_dir ]]; then
        echo 'Use --default-config-dir with a working-file build.' >&2
        exit 2
    fi
    tag=$mode
    "$host_python" - "$tag" <(git show HEAD:python-package/pyproject.toml) <<'PY'
from pathlib import Path
import sys
import tomllib

metadata = tomllib.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
expected = "v" + metadata["project"]["version"]
if sys.argv[1] != expected:
    sys.exit(f"Expected tag {expected} for the package version, got {sys.argv[1]}.")
PY
fi

# The bundled Python runtime exists only for Linux amd64.
if [[ $(uname -sm) != "Linux x86_64" ]]; then
    echo "Build the standalone executable on Linux amd64." >&2
    exit 1
fi

# Lock the shared runtime cache before staging anything.
source scripts/release-runtime.sh
lock_loaf_runtime
mkdir -p -- "$loaf_data_home/loaf"
stage=$(mktemp -d "$loaf_data_home/loaf/.build-XXXXXXXX")
pending=
trap 'rm -rf -- "$stage"; if [[ -n $pending ]]; then rm -rf -- "$pending"; fi' EXIT

# Run a build step quietly but replay its output on failure.
run_logged() {
    local status

    if "$@" >"$stage/build.log" 2>&1; then
        return 0
    else
        status=$?
    fi

    cat "$stage/build.log" >&2
    return "$status"
}

# Stage the bundle and distribution directories.
bundle="$stage/bundle"
dist="$stage/dist"
mkdir -p "$bundle/wheels" "$bundle/python-licenses" "$dist"

# Stage checkout files or unpack the tagged source archive.
if (( working_files )); then
    source="$stage/source"
    mkdir -p "$source/python-package" "$source/scripts"
    # Follow documentation links and stage the selected configuration separately.
    tar -chf - -C python-package --exclude=__pycache__ --exclude='*.egg-info' \
        --exclude=src/loaf/data/config/luntu.ini --exclude=src/loaf/data/config/cli.ini \
        --exclude=src/loaf/data/config/models.ini --exclude=src/loaf/data/config/mcpo.json \
        pyproject.toml README.md LICENSE.txt THIRD_PARTY_NOTICES.txt src |
        tar -xf - -C "$source/python-package"

    cp -- scripts/release-launcher.sh scripts/release-runtime.sh scripts/package-license-guide.txt "$source/scripts/"
    cp -R -- scripts/licenses "$source/scripts/"
else
    # The build unpacks the tag from this archive; GitHub and Gitea offer their own source archives of the tag.
    source_archive="$stage/loaf-$tag-source.tar.gz"
    git archive --format=tar.gz --prefix="loaf-$tag/" HEAD -- . ':!data' ':!dist' ':!install-cache' > "$source_archive"
    tar -xzf "$source_archive" -C "$stage"
    source="$stage/loaf-$tag"
fi

# Stage only the selected INI, model list and MCPO definition as regular files. Local builds use the working config/
# tree; a release tag build uses the config/ copy from the tag's source archive.
defaults_label=
if [[ -n $default_config_dir ]]; then
    defaults_label=$default_config_dir
elif (( working_files )); then
    default_config_dir=$PWD/config
    defaults_label="$default_config_dir (working tree)"
else
    default_config_dir=$source/config
    defaults_label="config/ of $tag"
fi
echo "Embed package defaults from $defaults_label…"
"$host_python" -BI - "$source/python-package/src" "$default_config_dir" <<'PY'
from configparser import ConfigParser
from pathlib import Path
import sys

src, selected = map(Path, sys.argv[1:])
sys.path.insert(0, str(src))
from loaf import cli, config, mcpo, models

defaults = src / "loaf/data/config"
for filename, values in (
    (config.LUNTU_CONFIG_NAME, {("launcher", "models_file"): "", ("mcpo", "config_file"): mcpo.DEFINITION}),
    (config.CLI_CONFIG_NAME, {("launcher", "system_config"): None}),
):
    ini = selected / filename
    parser = ConfigParser(interpolation=None)
    text = ini.read_text(encoding="utf-8-sig")
    parser.read_string(text, source=str(ini))
    if parser.defaults():
        sys.exit(f"{ini}: use named sections instead of [DEFAULT].")
    unknown = set(parser.sections()) - config.SECTIONS.keys()
    if unknown:
        sys.exit(f"{ini}: unknown sections: {', '.join(sorted(unknown))}.")
    for section in parser.sections():
        for key, value in parser.items(section):
            if "\n" in value or "\0" in value:
                sys.exit(f"{ini}: [{section}] {key} must be a single line.")
    target = defaults / filename
    target.unlink(missing_ok=True)
    target.write_text(config.edit_text(text, values), encoding="utf-8")
config.load(defaults)
for name, validate in (("models.ini", models.read), (mcpo.DEFINITION, mcpo.read)):
    target = defaults / name
    target.unlink(missing_ok=True)
    target.write_bytes((selected / name).read_bytes())
    validate(target)
PY

# Locate the local install cache.
checkout_cache=$("$host_python" -BI - "$source/python-package/src" "$PWD" <<'PY'
from pathlib import Path
import sys

source, project = map(Path, sys.argv[1:])
sys.path.insert(0, str(source))
from loaf import setup

print(setup.cache_directory(project, setup.INSTALL_CACHE))
PY
)

# Pin the interpreter and the notices for its compiled dependencies.
# data/install-cache/python/ keeps the checked downloads, so later builds and backups work offline.
python_release=20261110
"$host_python" - "$stage" "$python_release" "$checkout_cache/python" <<'PY'
from hashlib import sha256
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

stage, release, cache = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
asset = f"cpython-3.13.18+{release}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
downloads = (
    ("python.tar.gz", asset, f"https://github.com/astral-sh/python-build-standalone/releases/download/{release}/{asset}",
     "f2d2199eb25880e07863b391cf7124e7ffa1338b0d65600dfcec117c4223a7fb"),
    ("licenses.tar.gz", f"python-build-standalone-{release}.tar.gz",
     f"https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/{release}",
     "63b8166347616283ee6d3ed449e957bc71b65368bc60945d21ab957e6fcaee49"),
)


def digest(path):
    value = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


for name, cached_name, url, expected in downloads:
    cached = cache / cached_name
    if cached.is_file() and not cached.is_symlink() and digest(cached) == expected:
        print(f"Reuse the cached {cached_name}.")
    else:
        print(f"Fetch {cached_name}…")
        cache.mkdir(parents=True, exist_ok=True)
        # Publish only a complete, checked download.
        with NamedTemporaryFile(dir=cache, prefix=".loaf-download-", delete=False) as output:
            pending = Path(output.name)
            try:
                with urlopen(url, timeout=60) as response:
                    shutil.copyfileobj(response, output)
            except BaseException:
                pending.unlink()
                raise
        if digest(pending) != expected:
            pending.unlink()
            sys.exit(f"SHA-256 mismatch for {url}.")
        pending.chmod(0o644)
        pending.replace(cached)
    shutil.copyfile(cached, stage / name)
PY
tar -xzf "$stage/python.tar.gz" -C "$bundle"
# The pinned Linux runtime uses zlib. Tcl/Tk and its X11 libraries and Berkeley DB's _dbm are pruned below.
tar -xzf "$stage/licenses.tar.gz" -C "$bundle/python-licenses" --strip-components=1 --wildcards \
    --exclude='*/LICENSE.bdb.txt' \
    --exclude='*/LICENSE.libX11.txt' --exclude='*/LICENSE.libXau.txt' --exclude='*/LICENSE.libxcb.txt' \
    --exclude='*/LICENSE.tcl.txt' --exclude='*/LICENSE.tix.txt' --exclude='*/LICENSE.zlib-ng.txt' \
    '*/LICENSE' '*/LICENSE.*.txt'

python="$bundle/python/bin/python3"

# Derive the version tag and increment the package counter in the bundled runtime.
version_tag=$("$python" -I - "$source/python-package/pyproject.toml" "$stage/build-requirements.txt" "$counter_file" <<'PY'
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import tomllib

metadata_path = Path(sys.argv[1])
source = metadata_path.read_text(encoding="utf-8")
metadata = tomllib.loads(source)
requirements = metadata["build-system"]["requires"]
Path(sys.argv[2]).write_text("\n".join(requirements) + "\n", encoding="utf-8")
version = metadata["project"]["version"]
if sys.argv[3]:
    counter = Path(sys.argv[3])
    if counter.is_symlink() or (counter.exists() and not counter.is_file()):
        sys.exit(f"The package version counter must be a regular file: {counter}")
    try:
        previous = counter.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"[0-9]+", previous):
            raise ValueError("Invalid build number")
        number = int(previous) + 1
    except FileNotFoundError:
        number = 1
    except ValueError:
        sys.exit(f"Invalid package version counter in {counter}. Run 'loaf package --reset-version-counter'.")
    separator = "." if "+" in version else "+"
    build_version = f"{version}{separator}build.{number}"
    source, changes = re.subn(rf'(?m)^version[ \t]*=[ \t]*"{re.escape(version)}"[ \t]*$',
                             f'version = "{build_version}"', source)
    if changes != 1:
        sys.exit(f"Expected a single project version in {metadata_path}.")
    metadata_path.write_text(source, encoding="utf-8")
    with NamedTemporaryFile(mode="w", encoding="ascii", prefix=".loaf-package-counter-",
                            dir=counter.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(f"{number}\n")
            handle.flush()
            temporary.replace(counter)
        finally:
            temporary.unlink(missing_ok=True)
    version = build_version
print("v" + version)
PY
)

# Isolate pip from the build host's configuration and environment.
pip=("$python" -Im pip --disable-pip-version-check --no-cache-dir --no-input)
# Run pip with a clean environment and the bundled interpreter.
local_pip() (
    for option in "${!PIP_@}"; do
        unset "$option"
    done

    export PIP_CONFIG_FILE=/dev/null
    "${pip[@]}" "$@"
)

# Reuse cached build wheels when possible, otherwise fetch them.
requirements=(download --only-binary=:all: --dest "$bundle/wheels" --requirement "$stage/build-requirements.txt")
cache="$checkout_cache/wheels"
if [[ -d $cache ]] && local_pip "${requirements[@]}" --no-index --find-links "$cache" >/dev/null 2>&1; then
    echo "Reuse the cached Python build wheels."
else
    echo "Fetch Python build requirements…"
    run_logged "${pip[@]}" "${requirements[@]}"
fi

# Build the stage-one wheel and install it into the standalone runtime.
echo "Build the loaf $version_tag wheel…"
run_logged local_pip wheel --no-index --no-deps --find-links "$bundle/wheels" --wheel-dir "$dist" "$source/python-package"

echo "Assemble the standalone executable…"
run_logged local_pip install --no-index --no-deps --no-compile "$dist/"*.whl
# The executable carries this wheel. The release wheel built below carries the executable instead.
rm -- "$dist/"*.whl

# Generate the bundled license report from the runtime and wheels.
"$python" -I - "$source" "$bundle" "$stage/licenses.tar.gz" "$python_release" "$full_licenses" <<'PY'
from hashlib import sha256
from pathlib import Path, PurePosixPath
import json
import platform
import shutil
import sys
import sysconfig
import tarfile
from zipfile import ZipFile

project, bundle, upstream = map(Path, sys.argv[1:4])
release = sys.argv[4]
full_licenses = sys.argv[5] == "1"
with tarfile.open(upstream, "r:gz") as source:
    manifest, = (name for name in source.getnames() if name.endswith("/pythonbuild/downloads.json"))
    with source.extractfile(manifest) as metadata:
        downloads = json.load(metadata)
cpython = downloads[f"cpython-{sys.version_info.major}.{sys.version_info.minor}"]
if cpython["version"] != platform.python_version():
    sys.exit("The bundled Python version differs from the pinned source manifest.")
licenses = bundle / "python-licenses"

stdlib = Path(sysconfig.get_path("stdlib"))
site = Path(sysconfig.get_path("purelib"))
project_notices, = site.glob("local_ai_ferry-*.dist-info/licenses")
cpython_license = stdlib / "LICENSE.txt"
upstream_licenses = f"https://github.com/astral-sh/python-build-standalone/blob/{release}"
wheels = sorted((bundle / "wheels").glob("*.whl"))
permissive_hashes = {
    line.split(maxsplit=1)[0]
    for line in (project / "scripts/licenses/permissive-notices.sha256").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.lstrip().startswith("#")
}
groups = (
    (False, "1. Review for commercial applications"),
    (True, "2. Permissive for commercial use"),
)


def is_notice(name):
    return PurePosixPath(name).name.partition(".")[0] in {"LICENSE", "COPYING", "NOTICE"}


# PKG-4
with (bundle / "LICENSE.txt").open("wb") as output:
    seen = set()
    notices = {permissive: {} for permissive, _ in groups}

    def write(text):
        output.write(text.encode("utf-8"))

    def heading(title, underline="-"):
        write(f"\n{title}\n{underline * len(title)}\n\n")

    def add_notice(section, location, text, url=None):
        if text in seen:
            return
        seen.add(text)
        permissive = sha256(text).hexdigest() in permissive_hashes
        notices[permissive].setdefault(section, []).append((location, text, url))

    def add_license(section, path, url=None):
        add_notice(section, path.relative_to(bundle).as_posix(), path.read_bytes(), url)

    project_license = (project_notices / "LICENSE.txt").read_bytes()
    output.write(project_license)
    seen.add(project_license)
    write("\n")
    output.write((project / "scripts/package-license-guide.txt").read_bytes())

    heading("Reference", "=")
    heading("Project notices for additional deployment components")
    write(f"  {(project_notices / 'THIRD_PARTY_NOTICES.txt').relative_to(bundle)}\n")

    heading("Source locations for the bundled runtime")
    write(
        f"CPython {cpython['version']}.\n"
        f"  {cpython['url']}\n  SHA-256 {cpython['sha256']}\n\n"
        f"Python Build Standalone {release} patches, build scripts and complete input manifest.\n"
        f"  https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/{release}\n"
        "  The archive's pythonbuild/downloads.json lists the other pinned source inputs.\n\n"
        f"pip {downloads['pip']['version']} source, including its vendored components.\n"
        f"  https://pypi.org/project/pip/{downloads['pip']['version']}/#files\n"
    )
    for wheel in wheels:
        name, version, *_ = wheel.stem.split("-")
        write(f"\n{name} {version} build wheel source.\n  https://pypi.org/project/{name}/{version}/#files\n")

    section = "CPython and Python Build Standalone dependencies"
    add_license(section, cpython_license, f"https://github.com/python/cpython/blob/v{cpython['version']}/LICENSE")
    for notice in sorted(licenses.glob("LICENSE*")):
        add_license(section, notice, f"{upstream_licenses}/{notice.name}")

    section = "Installed Python packages and their vendored notices"
    for notice in sorted(site.glob("*.dist-info/licenses/**/*")):
        if notice.is_file() and not notice.is_relative_to(project_notices):
            add_license(section, notice)
    for notice in sorted((site / "pip/_vendor").rglob("*")):
        if notice.is_file() and is_notice(notice.name):
            add_license(section, notice)

    section = "Bundled build wheels and their vendored notices"
    needs_gpl = False
    for wheel in wheels:
        with ZipFile(wheel) as archive:
            for member in sorted(archive.namelist()):
                if not member.endswith("/") and (".dist-info/licenses/" in member or is_notice(member)):
                    text = archive.read(member)
                    add_notice(section, f"{wheel.relative_to(bundle)} / {member}", text)
                    license_header = text.lstrip().splitlines()[:2]
                    if (b"GNU LESSER GENERAL PUBLIC LICENSE" in license_header
                            and any(line.strip() == b"Version 3, 29 June 2007" for line in license_header)):
                        needs_gpl = True
    if needs_gpl:
        # The LGPL v3 incorporates the GPL v3 terms.
        companion = licenses / "LICENSE.GPL-3.0.txt"
        shutil.copyfile(project / "scripts/licenses/GPL-3.0.txt", companion)
        add_license(section, companion, "https://www.gnu.org/licenses/gpl-3.0.html")

    for notice in sorted((site / "loaf/data/docs/examples/functions").glob("LICENSE.*")):
        add_license("Shipped Open WebUI function examples", notice)

    heading("Bundled third-party notices")
    write("Paths are relative to the extracted loaf runtime. Wheel paths include the\n"
          "member name after the wheel filename. Identical notice texts appear once.\n"
          "New or changed notice texts are listed in group 1 pending review.\n")
    if not full_licenses:
        write("Use the listed files for the full texts, or build with --full-licenses\n"
              "to reproduce them here.\n")

    for permissive, title in groups:
        heading(title, "~")
        for section, entries in notices[permissive].items():
            write(f"{section}\n\n")
            for location, text, url in entries:
                write(f"{location}\n")
                if url:
                    write(f"  {url}\n")
                if full_licenses:
                    write("\n")
                    output.write(text)
                    write("\n\n")
            write("\n")
PY
cp -- "$bundle/LICENSE.txt" "$dist/LICENSE.txt"

# Leave out what loaf never runs. docs/loaf/releases.md#executable-size explains each part and what stays.
(
    cd "$bundle/python"
    # bin/python3.13 links libpython statically, so the shared library is a second copy.
    rm -rf -- lib/libpython3*.so* include share lib/pkgconfig bin/python3*-config bin/idle3*

    # Tcl/Tk, IDLE and turtle graphics need a desktop session.
    rm -rf -- lib/tcl[0-9]* lib/tk[0-9]* lib/itcl* lib/thread[0-9]* lib/libtcl* lib/libtk* \
        lib/python3.*/tkinter lib/python3.*/idlelib lib/python3.*/turtledemo lib/python3.*/turtle.py \
        lib/python3.*/lib-dynload/_tkinter.*

    # Berkeley DB exists only in _dbm (dbm.ndbm). Its Sleepycat license would oblige every redistribution to offer the
    # source of Berkeley DB and of the software using it; loaf never uses dbm.ndbm, and dbm falls back to dbm.sqlite3.
    rm -f -- lib/python3.*/lib-dynload/_dbm.*

    # Only virtualenvs with pip need ensurepip; the launcher creates none with this runtime.
    rm -rf -- lib/python3.*/ensurepip

    # The symbol table serves debuggers only; extension modules and ctypes use the dynamic symbols that stay.
    if command -v strip >/dev/null; then
        strip --strip-all -- "$(readlink -f bin/python3)"
    fi
)
# -B: the runtime writes the bytecode of what it imports into its own cache, so the payload carries none.
run_logged "$python" -IB -c 'import loaf.cli, unittest, sqlite3, ssl, venv, urllib.request, pydoc, dbm, ctypes'
run_logged "$python" -IB -c 'import importlib.util, sys; sys.exit(importlib.util.find_spec("_dbm") is not None)'
run_logged "$python" -IB -m pip --version

# Drop bytecode so the runtime compiles on first use.
find "$bundle/python" -name __pycache__ -prune -exec rm -rf -- {} +

# Stamp the release version into the bundle.
printf '%s\n' "$version_tag" > "$bundle/.loaf-release"

# Inline the runtime lock helper into the launcher template.
"$host_python" - "$source/scripts" > "$stage/launcher.in" <<'PY'
from pathlib import Path
import sys

scripts = Path(sys.argv[1])
launcher = (scripts / "release-launcher.sh").read_text(encoding="utf-8")
marker = "# LOAF_RUNTIME_LOCK"
if marker in launcher:
    launcher = launcher.replace(marker, (scripts / "release-runtime.sh").read_text(encoding="utf-8").rstrip())
sys.stdout.write(launcher)
PY
# Record the launcher hash before signing the bundle.
sha256sum "$stage/launcher.in" | cut -d ' ' -f 1 > "$bundle/.loaf-launcher.sha256"
echo "Sign the standalone runtime…"
# Use a caller-supplied signing key or generate one for this build. A release build gets its own key, which is
# destroyed after packaging and whose public half is published with the release assets.
signing_key=${LOAF_SIGNING_KEY_FILE:-"$stage/signing-key.pem"}
generated_signing_key=0
if [[ -z ${LOAF_SIGNING_KEY_FILE:-} ]]; then
    (umask 077; openssl genpkey -algorithm ED25519 -out "$signing_key")
    generated_signing_key=1
fi
signing_key=$(readlink -f -- "$signing_key")
"$host_python" -BI - "$source/python-package/src" "$bundle" "$signing_key" <<'PY'
from pathlib import Path
import sys

source, bundle, key = map(Path, sys.argv[1:])
sys.path.insert(0, str(source))
from loaf import signing

paths = list(map(Path, (".loaf-release", ".loaf-launcher.sha256", "LICENSE.txt", "python", "python-licenses", "wheels")))
signing.sign_installation(bundle, bundle / signing.SIGNATURE_DIR, paths, key)
PY

# Concatenate the launcher and compressed payload into the executable. Root owns the archived files, so that a root
# user's runtime cache never belongs to the build account's user ID.
tar --owner=0 --group=0 --numeric-owner -cf - -C "$bundle" .loaf-release .loaf-launcher.sha256 .loaf-signature LICENSE.txt python python-licenses wheels |
    gzip -9n > "$stage/payload.tar.gz"
bundle_id=$(sha256sum "$stage/payload.tar.gz" | cut -d ' ' -f 1)
sed "s/@BUNDLE_ID@/$bundle_id/g" "$stage/launcher.in" > "$dist/loaf"
cat "$stage/payload.tar.gz" >> "$dist/loaf"
chmod 755 "$dist/loaf"

# Exercise the standalone executable in a fresh project.
echo "Check the standalone executable…"
mkdir "$stage/project"
check_namespace="build-check-$RANDOM-$$"
mkdir "$stage/project/config"
printf '[launcher]\nnamespace = %s\n' "$check_namespace" > "$stage/project/config/cli.ini"
run_logged bash -eu -c '
    cd "$1"
    export XDG_DATA_HOME="$2"
    # Check a fresh deployment without loading the build host settings or an existing default deployment.
    export LOAF_SYSTEM_CONFIG_DIR=
    launcher="$3"
    "$launcher" setup --dry-run
    # The other default parts install host packages; the build checks the deployment files.
    "$launcher" setup config docs
    # Setup copies the model list in effect, here the packaged one.
    test -f config/models.ini
    test -f docs/README.md
    test -f docs/.loaf-docs
    version_report=$("$launcher" version)
    grep -Fxq "loaf ${5#v}" <<< "$version_report"
    grep -Eq "^Installation: +standalone executable " <<< "$version_report"
    # The title is an HTML heading (README.md).
    "$launcher" docs readme | grep -q ">Local AI Ferry "
    test ! -e .venv
    test ! -e data/.venv
    test ! -e .git
    test ! -e python-package
    "$launcher" download --dry-run
    "$launcher" export config --dry-run | grep -Fxq "  Include the standalone executable $launcher"
    "$launcher" --license | cmp - "$4"
' bash "$stage/project" "$stage/data" "$dist/loaf" "$dist/LICENSE.txt" "$version_tag"

# Publish the executable and its license atomically.
publish_standalone() {
    install -m 644 -- "$dist/LICENSE.txt" "$pending/LICENSE.txt"
    install -m 755 -- "$dist/loaf" "$pending/loaf"

    mv -fT -- "$pending/LICENSE.txt" "$output/LICENSE.txt"
    mv -fT -- "$pending/loaf" "$output/loaf"

    printf 'Standalone executable ready at %s\n' "$output/loaf"
}

# Binary-only builds stop after publishing the standalone executable.
mkdir -p -- "$output"
if [[ $mode == --binary-only ]]; then
    pending=$(mktemp -d "$output/.loaf-binary-XXXXXXXX")
    publish_standalone
    exit 0
fi

# The release wheel and the Debian package carry the standalone executable, so that backups from either
# installation include it.
echo "Build the release wheel with the standalone executable…"
install -D -m 755 -- "$dist/loaf" "$source/python-package/src/loaf/data/standalone/loaf"
run_logged local_pip wheel --no-index --no-deps --find-links "$bundle/wheels" --wheel-dir "$dist" "$source/python-package"
echo "Build the Debian package…"

# Use the commit timestamp for reproducible package metadata.
if (( working_files )); then
    epoch=$(git log -1 --format=%ct HEAD 2>/dev/null || date +%s)
else
    epoch=$(git log -1 --format=%ct HEAD)
fi
# The tagged source archive holds the packaging files; working-file builds use the checkout's own.
deb_script=$source/scripts/build-deb.sh
if (( working_files )); then
    deb_script=scripts/build-deb.sh
fi

# Build the Debian package with the same signing key and interpreter.
run_logged env SOURCE_DATE_EPOCH="$epoch" LOAF_BUILD_PYTHON="$host_python" LOAF_SIGNING_KEY_FILE="$signing_key" \
    bash "$deb_script" "$dist/"*.whl "$dist"

# Publish the public half of the key. A generated key signed this one build only, so destroy its private half after
# both the standalone executable and the Debian package used it.
openssl pkey -in "$signing_key" -pubout -out "$dist/loaf-signing-key.pem"
if (( generated_signing_key )); then
    rm -f -- "$signing_key"
fi

if (( working_files )); then
    package=$(basename -- "$dist/"*.deb)
    pending=$(mktemp -d "$output/.loaf-binary-XXXXXXXX")
    install -m 644 -- "$dist/$package" "$pending/$package"
    mv -fT -- "$pending/$package" "$output/$package"

    printf 'Debian package ready at %s\n' "$output/$package"

    if [[ $mode == --packages ]]; then
        wheel=$(basename -- "$dist/"*.whl)
        install -m 644 -- "$dist/$wheel" "$pending/$wheel"
        mv -fT -- "$pending/$wheel" "$output/$wheel"

        printf 'Python wheel ready at %s\n' "$output/$wheel"
        publish_standalone
    fi
    exit 0
fi

# The CycloneDX SBOM lists the lock files, pinned images and bundled runtime of this release.
SOURCE_DATE_EPOCH="$epoch" "$python" -I "$source/scripts/inventory.py" sbom \
    --python "$("$python" -I -c 'import platform; print(platform.python_version())')" --output "$dist/loaf-sbom.cdx.json"

# Write checksums for every release asset.
(
    cd "$dist"

    sha256sum -- loaf LICENSE.txt *.whl *.deb loaf-signing-key.pem loaf-sbom.cdx.json > SHA256SUMS
)

# Copy the complete asset set to the output directory.
cp -- "$dist/loaf" "$dist/LICENSE.txt" "$dist/"*.whl "$dist/"*.deb "$dist/loaf-signing-key.pem" \
    "$dist/loaf-sbom.cdx.json" "$dist/SHA256SUMS" "$output/"
printf 'Release assets ready at %s\n' "$output"
