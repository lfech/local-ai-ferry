"""Transfer deployment data in one archive whose first member lists its typed contents."""

from __future__ import annotations

from configparser import ConfigParser, Error as INIError
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext, suppress
from dataclasses import dataclass, field
from datetime import datetime
import errno
import gzip
from hashlib import sha256
import io
from io import BufferedReader
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory, TemporaryFile
import time
from time import monotonic
from typing import Any, Callable, Container, Iterable, Mapping, Sequence, cast
import zlib

from . import activity, assets, config, docs, exportcrypt, insight, installcache, interrupts, locks, luntu, mcpo, packagelocks, store, training, websearch
from .progress import Progress, StageProgress, TrackedStream, format_bytes, stage_rates
from .selection import Selection
from .typed import member_data, present
from .setup import (
    INSTALL_CACHE, PYTHON_PACKAGE_DIR, PYTHON_RUNTIME_DIR, PYTHON_VENV_DEB_DIR, PYTHON_WHEEL_DIR,
    TEST_REPOSITORY_DIR, TEST_REPOSITORY_LIST, TEST_REPOSITORY_SOURCE, TEST_REQUIREMENTS, TEST_WHEEL_RECORD, TOOLKIT_DIR,
    TOOLKIT_PACKAGES, WHEEL_CACHE_RECORD, SetupError, data_path, docker_installer_files, file_digest,
    make_directory, prepare_python_wheels, toolkit_files,
)


ARCHIVE_FORMAT = "loaf-archive"
ARCHIVE_VERSION = config.ARCHIVE_VERSION
MANIFEST = "loaf.json"
# --archive - reads the archive from standard input.
STDIN = Path("-")
MANIFEST_LIMIT = 1024 * 1024
# How much of an archive is read at once to find loaf.json.
HEAD_CHUNK = 16384
BUNDLE_NAME = "local-ai-ferry"
# An export folder of any release: YYYYMMDD-HHMM_[NAME_]local-ai-ferry[-N].
EXPORT_FOLDER = re.compile(r"[0-9]{8}-[0-9]{4}_(?:.+_)?" + re.escape(BUNDLE_NAME) + r"(?:-[0-9]+)?")
INSTALLER_ARCHIVE_ROOT = PurePosixPath("install-cache")
# Export folders before 0.5.0 also held a SHA256SUMS file. loaf.json records every hash now; a release download
# folder keeps its own SHA256SUMS for the release files.
CHECKSUMS = "SHA256SUMS"
LAUNCHER = "loaf"
EXECUTABLE_HEADER = b"#!/bin/bash\n# loaf standalone export launcher v1\n"
# The gzip-compressed runtime payload follows this marker.
PAYLOAD_MARKER = b"\n__LOAF_PAYLOAD__\n\x1f\x8b"
# Types of earlier releases that this one cannot restore: the login service, vLLM's checkpoint volume and the
# staged research configuration and runs of the removed live research controller.
RETIRED_TYPES = ("login", "vllm", "research", "research-runs")
# Type names of format 3 archives and the names this release gives them. Their data is not migrated.
RENAMED_TYPES = {"webui": "chats", "terminal": "terminals", "mcpo": "tools", "research-models": "models-research",
                 "research-training": "models-training", "insight-openlit": "telemetry"}
RETIRED_IMAGES = ("loaf/login", "loaf/vllm")
# Archive types in backup and restore order. Each type has one destination (BAK-4).
TYPES = config.TRANSFER_TYPES
# What only an explicit choice exports: the dataset sources can be large, and passwords need an encrypted export.
OPTIONAL_TYPES = ("datasets-sources", "secrets")
ALIASES = {"project": ("config", "installers"),
           "volumes": ("models", "models-research", "datasets-hub", "datasets-own", "chats", "terminals", "tools",
                       "models-training", "accounts", "projects"),
           # What an export is for: supply another host, take along what was made here, or restore the deployment.
           "transfer": ("source", "installers", "images", "models", "models-research", "datasets-hub"),
           "local": ("config", "datasets-own", "chats", "terminals", "tools", "models-training", "accounts", "projects",
                     "telemetry"),
           "backup": tuple(kind for kind in TYPES if kind not in OPTIONAL_TYPES)}
PURPOSES = config.TRANSFER_PURPOSES
REQUIRED_TYPES = {"terminals": ("chats",), "projects": ("accounts",), "secrets": ("accounts",)}
# Types without namespaced Docker resources or settings can restore into another namespace (RST-5).
PORTABLE_TYPES = ("source", "installers", "datasets-sources", "models", "models-research", "datasets-hub", "datasets-own",
                  "models-training")
# The types that are files on the host.
FILE_TYPES = ("source", "config", "installers", "datasets-sources")
# The types that hold the data of Docker volumes.
VOLUME_TYPES = tuple(kind for kind in TYPES if kind not in (*FILE_TYPES, "images"))
# Types whose capture requires stopped services. Models use a consistent snapshot instead.
SERVICE_TYPES = ("chats", "terminals", "tools", "telemetry")
# The types whose volumes Luntu and its jobs write.
RESEARCH_TYPES = ("models-research", "datasets-hub", "datasets-own", "models-training", "accounts", "projects")
# The types that an import adds to a volume with data: what is there stays, and only what it lacks is written.
ADDED_TYPES = ("models-research", "datasets-hub")
# Each volume of the research models, the MS-SWIFT worker, Luntu and the insight services, by archive type, with its
# directory in the archive.
MANAGED_VOLUMES = {
    "telemetry": {"telemetry": "clickhouse", "telemetry-dashboard": "data"},
    # The research models that loaf download models and loaf model import copy into their own folders.
    "models-research": {"models-research": "data"},
    # The datasets of Luntu's Datasets page: the downloaded ones, and those that the accounts uploaded or prepared.
    "datasets-hub": {"research-datasets": "data"},
    "datasets-own": {"research-datasets": "data"},
    # The training outputs of the MS-SWIFT workers: Luntu's runs and the exports.
    "models-training": {"models-training": "data"},
    # Luntu's own state belongs to its deployment: the account names without hashes, its ledger of projects, datasets and
    # runs, and only in an encrypted export the passwords (CFG-5).
    "accounts": {"luntu": "data"},
    "projects": {"luntu": "data"},
    "secrets": {"luntu": "data"},
}
# The types that are only a part of their volume, with their paths in it. The rest of the volume never changes by them.
VOLUME_PATHS = {"datasets-hub": ("hub",), "datasets-own": ("accounts",), "accounts": ("settings/accounts.json",),
                "projects": ("ledger",), "secrets": ("settings/secrets.json",)}
LUNTU_TYPES = ("accounts", "projects", "secrets")
INSIGHT_TYPES = ("telemetry",)
# The types that exist only with Research.
TRAINING_TYPES = ("datasets-sources", "datasets-hub", "datasets-own", "models-training")
SOURCES_ROOT = "sources"
TERMINAL_VOLUME = "terminals/users.tar"
MCPO_DEFINITION = "tools/definition.json"
# The settings of the database, in the config type beside the settings files (CFG-1).
SETTINGS = "config/settings.ini"
LUNTU_ACCOUNTS = "data/settings/accounts.json"
LUNTU_SECRETS = "data/settings/secrets.json"
# What services write into their own volumes about loaf's secrets (CFG-5). These files stay out of an export and, for
# archives of earlier releases, out of an import: the destination's start writes its own.
SECRET_PATHS = {"telemetry": (*(f"data/{name}" for name in (".nextauth_secret", ".cron_job_secret", ".openlit_engine_secret",
                                                            ".loaf-admin-bootstrap", ".loaf-admin-bootstrap.new")),
                              "clickhouse/preprocessed_configs")}
# Databases that hold secrets among their data are exported as a copy without them; the destination's start sets its own.
SERVICE_DATABASES = {"chats": "webui/webui.db", "telemetry": "data/data.db"}
MEMBER_NAMES = frozenset({*(f"{kind}.tar" for kind in TYPES), TERMINAL_VOLUME, MCPO_DEFINITION, SETTINGS})
# What loaf generates, now all in the data folder, and what earlier releases kept beside it.
CHECKOUT_RESERVED_PATHS = {CHECKSUMS, assets.DATA_FOLDER.as_posix(), "exports", "dist", LAUNCHER, ".run.lock"}
CONFIG_SUFFIXES = {".ini", ".model", ".list", ".sources"}
# The core image repositories; the namespace name or latest tags them.
IMAGES = ("loaf/ollama-online", "loaf/ollama-offline", "loaf/open-webui")
TERMINAL_IMAGE = "loaf/open-terminal"
# Compose volume keys and their archive types. The namespace prefixes each volume name (MOD-1, BAK-4).
VOLUMES = {"models": "models", "chats": "chats"}
COMPOSE_PROJECT_LABEL = "com.docker.compose.project"
COMPOSE_VOLUME_LABEL = "com.docker.compose.volume"
# Match the ownership labels set by the terminal provisioner.
WORKSPACE_PROJECT_LABEL = "loaf.terminal.project"
# The provisioner's user volume holds every account's /home/user folder.
TERMINAL_USERS_LABEL = "loaf.terminal.users"
COPY_BUFFER = 1024 * 1024
# Checks read each member once as a stream. Manifests can follow the files they name, so small files stay in memory.
SMALL_FILE = 1024 * 1024
SMALL_FILES_LIMIT = 256 * 1024 * 1024
MANIFEST_LIST_TYPE = "application/vnd.ollama.manifest.list.v2+json"

# Check every mount before extracting. On a failed extract,
# clear only the mounts that this restore found empty.
RESTORE_VOLUMES = """\
set -eu
for directory do
    entry=$(find "$directory" -mindepth 1 \\( -name '.loaf-restore-*' -prune \\) -o \\( ! -type d -print -quit \\))
    if [ -n "$entry" ]; then
        echo "Import requires empty volumes. $directory already contains data." >&2
        exit 1
    fi
done
trap 'for directory do
    for entry in "$directory"/* "$directory"/.[!.]* "$directory"/..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        name=${entry##*/}
        case "$name" in .loaf-restore-*) continue ;; esac
        keep=
        for k in ${LOAF_KEEP:-}; do
            if [ "$name" = "$k" ]; then keep=1; fi
        done
        if [ -n "$keep" ] && [ -d "$entry" ]; then
            find "$entry" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
        else
            rm -rf -- "$entry"
        fi
    done
done' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
skip=
for name in ${LOAF_SKIP:-}; do skip="$skip --exclude=$name"; done
tar -xpf - -C /transfer --anchored $skip
trap - EXIT
"""

# Copy a service's database, remove loaf's secrets from the copy, also from its freed pages, and write it as a tar.
CLEAN_DATABASE = """\
import json, os, shutil, sqlite3, sys, tarfile, tempfile
kind, root, member = sys.argv[1:]
source = os.path.join(root, member)
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as output, tempfile.TemporaryDirectory() as folder:
    if os.path.exists(source):
        copy = os.path.join(folder, "copy.db")
        for suffix in ("", "-wal", "-journal"):
            if os.path.exists(source + suffix):
                shutil.copyfile(source + suffix, copy + suffix)
        db = sqlite3.connect(copy, isolation_level=None)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        columns = {table: {row[1] for row in db.execute(f"PRAGMA table_info({table})")} for table in tables & {"config", "users"}}
        if kind == "telemetry":
            # The connection to loaf's ClickHouse, and the hash of the administrator whose password loaf sets.
            if "databaseconfig" in tables:
                db.execute("UPDATE databaseconfig SET password = NULL WHERE host = 'insight-openlit-clickhouse'")
            if "users" in tables:
                db.execute('UPDATE users SET password = NULL WHERE id = (SELECT id FROM users ORDER BY "createdAt", id LIMIT 1)')
        elif {"key", "value"} <= columns.get("config", set()):
            # The second name is the one before Open WebUI 0.13.5, in a volume that it has not opened yet.
            for key, value in db.execute("SELECT key, value FROM config WHERE key IN ('machines.connections', "
                                         "'terminal_server.connections')").fetchall():
                entries = json.loads(value)
                for entry in entries if isinstance(entries, list) else ():
                    if isinstance(entry, dict) and entry.get("id") == "loaf-terminal":
                        entry["key"] = ""
                db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(entries), key))
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.close()
        info = output.gettarinfo(source, member)
        info.size = os.path.getsize(copy)
        with open(copy, "rb") as content:
            output.addfile(info, content)
"""

# The containers that read and write volumes. Docker's log would hold a second copy of all they print, such as a whole volume,
# escaped to several times its size, and would keep it when the helper is killed.
HELPER_RUN = ("docker", "run", "--rm", "--pull", "never", "--log-driver", "none", "--network", "none")

# A replacing restore moves what a volume holds into a hidden folder of the same volume before writing the archive into
# it. Renaming costs no extra space and is atomic, so a failed restore puts the old contents back. A folder that a
# service mounts as a subpath keeps its own identity, because the mount follows the folder and not its name: only its
# contents go.
STASH_PREFIX = ".loaf-restore-"
# An import that adds to a volume first unpacks what the volume lacks into a hidden folder of it. NAME.add is not complete
# yet; NAME.added is, and its entries only wait to take their places. Every entry, such as one model, moves as a whole.
UNPACK_ADDED = """\
set -eu
cd /transfer/data
folder=$1.add
mkdir -- "$folder"
trap 'rm -rf -- "$folder" "$folder.present"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for entry in ./* ./hub/*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    case "$entry" in ./hub|./.*/*) continue ;; esac
    printf 'data/%s\\n' "${entry#./}"
done > "$folder.present"
tar -xpf - -C "$folder" --strip-components=1 --anchored --no-wildcards --exclude-from="$folder.present"
rm -f -- "$folder.present"
sync
trap - EXIT
"""
MARK_ADDED = """\
set -eu
cd /volume
mv -T -- "$1.add" "$1.added"
sync
"""
PLACE_ADDED = """\
set -eu
cd /volume
for folder in "$1.added" "$1.add"; do
    [ -d "$folder" ] || continue
    for entry in "$folder"/* "$folder"/hub/*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        target=${entry#"$folder"/}
        [ -e "./$target" ] || [ -L "./$target" ] || mv -T -- "$entry" "./$target"
    done
    sync
    rm -rf -- "$folder"
done
"""
DROP_ADDED = """\
set -eu
cd /volume
rm -rf -- "$1.add" "$1.add.present"
"""
# The name of the hidden folder tells how far the restore came, also after a power failure:
#   NAME.part  everything beside it is old data too: the move into or out of it was interrupted
#   NAME       it holds all of the old data; what is beside it comes from the archive
#   NAME.done  the restore was complete; the old data is only waiting for its removal
STASH_VOLUME = """\
set -eu
cd /volume
stash=$1
mode=$2
shift 2
part=$stash.part
mkdir -- "$part"
if [ "$mode" = all ]; then
    for entry in ./* ./.[!.]* ./..?*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        [ "$entry" = "./$part" ] && continue
        keep=
        for name do
            if [ "$entry" = "./$name" ]; then
                keep=1
                break
            fi
        done
        if [ -n "$keep" ] && [ -d "$entry" ]; then
            mkdir -p -- "$part/${entry#./}"
            find "$entry" -mindepth 1 -maxdepth 1 -exec mv -t "$part/${entry#./}" -- {} +
        else
            mv -- "$entry" "$part/"
        fi
    done
else
    for path do
        if [ -d "./$path" ]; then
            mkdir -p -- "$part/$path"
            find "./$path" -mindepth 1 -maxdepth 1 -exec mv -t "$part/$path" -- {} +
        elif [ -e "./$path" ] || [ -L "./$path" ]; then
            mkdir -p -- "$part/$(dirname "$path")"
            mv -- "./$path" "$part/$path"
        fi
    done
fi
sync
mv -T -- "$part" "$stash"
sync
"""
ROLLBACK_VOLUME = """\
set -eu
cd /volume
stash=$1
mode=$2
shift 2
part=$stash.part
[ ! -d "$stash.done" ] || { echo "The restore of this volume was already complete." >&2; exit 1; }
# Remove what the archive wrote only while all of the old data is in the hidden folder.
if [ -d "$stash" ]; then
    if [ "$mode" = all ]; then
        for entry in ./* ./.[!.]* ./..?*; do
            [ -e "$entry" ] || [ -L "$entry" ] || continue
            [ "$entry" = "./$stash" ] && continue
            keep=
            for name do
                if [ "$entry" = "./$name" ]; then
                    keep=1
                    break
                fi
            done
            if [ -n "$keep" ] && [ -d "$entry" ]; then
                find "$entry" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
            else
                rm -rf -- "$entry"
            fi
        done
    else
        for path do
            if [ -d "./$path" ]; then
                find "./$path" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
            else
                rm -rf -- "./$path"
            fi
        done
    fi
    sync
    mv -T -- "$stash" "$part"
    sync
fi
[ -d "$part" ] || exit 0
if [ "$mode" = all ]; then
    for stored in "$part"/* "$part"/.[!.]* "$part"/..?*; do
        [ -e "$stored" ] || [ -L "$stored" ] || continue
        name=${stored#"$part"/}
        if [ -d "$stored" ] && [ ! -L "$stored" ] && [ -d "./$name" ]; then
            find "$stored" -mindepth 1 -maxdepth 1 -exec mv -t "./$name" -- {} +
            rmdir "$stored"
        else
            mv -- "$stored" "./"
        fi
    done
else
    for path do
        if [ -d "$part/$path" ] && [ -d "./$path" ]; then
            find "$part/$path" -mindepth 1 -maxdepth 1 -exec mv -t "./$path" -- {} +
        elif [ -e "$part/$path" ] || [ -L "$part/$path" ]; then
            mkdir -p -- "$(dirname "./$path")"
            mv -- "$part/$path" "./$path"
        fi
    done
fi
sync
rm -rf -- "$part"
"""
# Every volume is marked before the first one loses its old data, so that an interruption never leaves a mixture.
COMMIT_VOLUME = """\
set -eu
cd /volume
if [ -d "$1" ]; then
    sync
    mv -T -- "$1" "$1.done"
    sync
fi
"""
DROP_VOLUME = """\
set -eu
cd /volume
rm -rf -- "$1" "$1.done"
"""
# The folders that services mount from a volume as a subpath, by volume key (compose.yml: luntu-ui and luntu-runner).
SUBPATH_MOUNTS = {"models-training": ("ui",)}

# The luntu volume also holds the settings database and secrets, so its restore adds to what is there.
RESTORE_MERGE = """\
set -eu
trap 'exit 130' INT
trap 'exit 143' TERM
tar -xpf - -C /transfer
"""

SHOW_SAVED_MODELFILES = """\
set -euo pipefail
export HOME=/tmp OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS=/ollama/models
export OLLAMA_NO_CLOUD=1 OLLAMA_NOPRUNE=1
ollama serve >/tmp/ollama.log 2>&1 &
server=$!
cleanup() {
    kill "$server" 2>/dev/null || true
    wait "$server" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if ! timeout 60 bash -c 'until ollama list >/dev/null 2>&1; do sleep 0.25; done'; then
    tail -20 /tmp/ollama.log >&2
    exit 1
fi
mkdir /tmp/definitions
for model do
    file="/tmp/definitions/$model.model"
    mkdir -p -- "$(dirname -- "$file")"
    if ! timeout 60 ollama show --modelfile -- "$model" > "$file"; then
        rm -- "$file"
    fi
done
tar -cf - -C /tmp/definitions .
"""


# Raised for user-facing transfer, archive and Docker volume problems.
class TransferError(ValueError):
    """The project, archive or Docker volumes cannot be transferred."""


# Compose the image tags for a namespace, including the optional service images.
def image_names(namespace: str, *, include_terminal: bool = False, include_mcpo: bool = False,
                include_web_search: bool = False, include_insight: bool = False) -> tuple[str, ...]:
    tag = config.namespace_name(namespace) or "latest"
    return tuple(f"{image}:{tag}" for image in (
        *IMAGES, *((TERMINAL_IMAGE,) if include_terminal else ()), *((mcpo.IMAGE,) if include_mcpo else ()),
        *((websearch.IMAGE,) if include_web_search else ()), *(insight.ALL_IMAGES if include_insight else ()),
    ))


# Map Compose volume names to the archive types that own them.
def volume_names(namespace: str) -> dict[str, str]:
    return {f"{namespace}-{key}": kind for key, kind in VOLUMES.items()}


# Keep Compose's ownership labels so an implicitly created volume does not warn later.
def ensure_compose_volume(project: Path, namespace: str, key: str) -> None:
    """Create a missing deployment volume with the labels Compose gives its own volumes.

    A volume that a transfer container created implicitly lacks them, and Compose then warns that it already exists.
    """
    name = f"{namespace}-{key}"

    if subprocess.run(["docker", "volume", "inspect", name], cwd=project,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        subprocess.check_output(["docker", "volume", "create", "--label", f"{COMPOSE_PROJECT_LABEL}={namespace}",
                                 "--label", f"{COMPOSE_VOLUME_LABEL}={key}", name], cwd=project)


# Build the shared archive-type selector, translating its errors.
def type_selection(names) -> Selection:
    # A retired type is named in the error instead of being reported as unknown.
    for name in names:
        if (retired := name.lstrip("+-")) in RETIRED_TYPES:
            raise TransferError(f"The {retired} archive type was removed. Recover such archives with the loaf "
                                "release that created them.")
    try:
        return Selection(names, TYPES, label="archive type", aliases=ALIASES,
                         unknown=f"Unknown archive type {{name}}. Use {', '.join(TYPES)}, or a group: {', '.join(ALIASES)}.")
    except ValueError as exc:
        raise TransferError(str(exc)) from exc


# Drop alias members for disabled services while keeping explicitly named types (BAK-4).
def expand_types(names, *, terminal_available: bool = True, mcpo_available: bool = False,
                 insight_available: bool = False, training_available: bool = False, source_available: bool = True,
                 defaults=()) -> tuple[str, ...]:
    """Resolve archive types and aliases. The terminals type needs the chats data that owns its accounts.

    An alias leaves out the types of disabled services, and the source where there is no checkout; a named type stays.
    """
    unavailable = {kind for kind, available in (("terminals", terminal_available), ("tools", mcpo_available),
                                                ("source", source_available)) if not available}
    unavailable |= set() if insight_available else set(INSIGHT_TYPES)
    unavailable |= set() if training_available else set(TRAINING_TYPES)
    selection = names if isinstance(names, Selection) else type_selection(names)
    return selection.resolve(defaults, aliases=ALIASES, available=set(TYPES) - unavailable, requires=REQUIRED_TYPES)


# The types that [transfer] default_export selects, as far as the deployment has them (BAK-5).
def default_export_types(project: Path, settings: config.Settings, *, terminal: bool, mcpo_enabled: bool,
                         insight_enabled: bool, training_enabled: bool) -> tuple[str, ...]:
    """The archive types of an export without types: those that the setting or its purposes name, and images only when any
    image group is listed. The source exists only in a checkout; the services decide the terminal, MCPO, insight and
    training volumes."""
    available = {"source": checkout_paths(project) is not None, "terminals": terminal, "tools": mcpo_enabled,
                 "telemetry": insight_enabled,
                 **{kind: training_enabled for kind in TRAINING_TYPES}}
    chosen = default_types(settings)

    return tuple(kind for kind in TYPES if kind in chosen and available.get(kind, True))


def default_types(settings: config.Settings) -> set[str]:
    chosen = {kind for name in settings.default_export for kind in ALIASES.get(name, (name,))}
    chosen |= {need for kind in chosen for need in REQUIRED_TYPES.get(kind, ())}
    return chosen if settings.default_images_included else chosen - {"images"}


# The image tags of each [transfer] default_images_included group.
def image_groups(settings: config.Settings, namespace: str) -> dict[str, tuple[str, ...]]:
    """The image tags of every group, in archive order. The insight group holds the enabled insight services' images;
    the MS-SWIFT worker image belongs to the swift group."""
    core = image_names(namespace)
    worker = training.image_name(namespace)
    prepare = (training.prepare_image_name(namespace),) if insight.prepare_enabled(settings) else ()
    managed = tuple(image for image in insight.images(settings, namespace) if image not in (worker, *prepare))

    return {"ollama": core[:2], "open-webui": core[2:], "open-terminal": (image_names(namespace, include_terminal=True)[-1],),
            "mcpo": (mcpo.image_name(namespace),), "web-search": (websearch.image_name(namespace),),
            "swift": (worker, *prepare), "insight": managed}


# Choose the images that an export saves.
def export_images(project: Path, settings: config.Settings, namespace: str, groups: Sequence[str], *,
                  skip_terminal_server: bool = False, skip_mcpo: bool = False,
                  skip_web_search: bool = False) -> tuple[str, ...]:
    """The tags of the chosen groups. The Ollama and Open WebUI images are required when chosen; every other
    group's images are saved only when the service is enabled and its image exists locally."""
    chosen = image_groups(settings, namespace)
    # Only the services that the deployment has are saved, and none that the command leaves out.
    skipped = {name for name, skip in (
        ("open-terminal", skip_terminal_server or not settings.terminal_server_enabled),
        ("mcpo", skip_mcpo or not settings.mcpo_enabled),
        ("web-search", skip_web_search or not settings.web_search_enabled),
        ("swift", chosen["swift"][0] not in insight.images(settings, namespace))) if skip}
    images = []

    for group in config.TRANSFER_IMAGES:
        if group not in groups or group in skipped:
            continue
        required = group in ("ollama", "open-webui")
        for image in chosen[group]:
            if local_image(project, image):
                images.append(image)
            elif required:
                raise TransferError(f"The {image} image is not on this host. Build or load it, or remove {group} "
                                    "from [transfer] default_images_included.")

    return tuple(dict.fromkeys(images))


# Choose a unique timestamped backup folder name (BAK-1).
def backup_path(directory: Path, *, namespace: str = config.DEPLOYMENT) -> Path:
    """A new backup folder: YYYYMMDD-HHMM_local-ai-ferry, with the namespace name before the suffix."""
    name = "_".join(part for part in (f"{datetime.now():%Y%m%d-%H%M}", config.namespace_name(namespace),
                                      BUNDLE_NAME) if part)
    target = directory / name
    sequence = 2

    while target.exists() or target.is_symlink():
        target = directory / f"{name}-{sequence}"
        sequence += 1
    return target


# Find the newest complete bundle for a namespace, ignoring unrelated folders.
def latest_backup(directory: Path, *, namespace: str = config.DEPLOYMENT) -> Path | None:
    name = config.namespace_name(namespace)
    prefix = re.escape(f"{name}_" if name else "")
    folders = re.compile(r"([0-9]{8}-[0-9]{4})_" + prefix + re.escape(BUNDLE_NAME) + r"(?:-([0-9]+))?")
    backups = []

    for path in directory.iterdir() if directory.is_dir() else ():
        if (match := folders.fullmatch(path.name)) and is_bundle(path):
            backups.append((match[1], int(match[2] or "1"), path))
    return max(backups)[2] if backups else None


# Find the newest bundle in the configured export directory, or an export that setup adopted under exports/ of the data folder.
def latest_project_backup(project: Path, backup_dir: Path, *, namespace: str = config.DEPLOYMENT) -> Path | None:
    directory = (assets.storage_dir(project) / backup_dir).resolve()
    found = latest_backup(directory, namespace=namespace)
    if found is None and directory != (adopted := assets.storage_dir(project) / "exports").resolve():
        found = latest_backup(adopted, namespace=namespace)
    return found


# Recognize loaf archives without loading their payload.
def begins_with_manifest(path: Path) -> bool:
    """Whether a file is a gzip-compressed tar whose first member is loaf.json.

    Only the first tar header is decompressed, so a damaged or truncated rest still counts.
    """
    if path.is_symlink() or not path.is_file():
        return False

    decompressor = zlib.decompressobj(wbits=31)
    header = b""
    try:
        with path.open("rb") as raw:
            while len(header) < tarfile.BLOCKSIZE:
                chunk = decompressor.unconsumed_tail or raw.read(16384)
                if not chunk:
                    return False
                header += decompressor.decompress(chunk, tarfile.BLOCKSIZE - len(header))
        member = tarfile.TarInfo.frombuf(header, tarfile.ENCODING, "surrogateescape")
    except (OSError, zlib.error, tarfile.TarError):
        return False

    return member.name == MANIFEST and member.isfile()


# Require exactly one valid archive next to a launcher, so a folder is unambiguous.
def bundle_archive(directory: Path) -> Path | None:
    """The one loaf archive of a backup folder: a launcher and a .tar.gz that begins with loaf.json."""
    if not directory.is_dir() or (directory / LAUNCHER).is_symlink() or not (directory / LAUNCHER).is_file():
        return None

    archives = [path for path in sorted(directory.glob("*.tar.gz")) if begins_with_manifest(path)]
    return archives[0] if len(archives) == 1 else None


# A directory is a bundle only when its launcher and archive pair is complete.
def is_bundle(directory: Path) -> bool:
    return bundle_archive(directory) is not None


# Resolve an explicit folder, the current directory, or the running executable's folder.
def find_bundle(directory: Path, selection: Path | None) -> Path | None:
    """Return the selected backup folder, the current one, or the folder holding the running launcher."""
    if selection is not None:
        if is_bundle(selection):
            return selection
        return selection.parent if not selection.is_dir() and is_bundle(selection.parent) else None

    if is_bundle(directory):
        return directory

    executable = os.environ.get("LOAF_RELEASE_EXECUTABLE")
    if executable and is_bundle(folder := Path(executable).parent):
        return folder
    return None


# Move a downloaded bundle into exports/ while keeping the restore path predictable.
def adopt_bundle(folder: Path, *, keep_launcher: bool = True) -> Path:
    """Move a backup to exports/<name>/ of the data folder and optionally keep its fallback launcher at the project root."""
    found = bundle_archive(folder)
    if found is None:
        raise TransferError(f"{folder} is not an export folder with {LAUNCHER} and one loaf archive.")

    archive = found.name
    # The archive keeps the folder's original name, which later restores find in the default export directory.
    target = assets.storage_dir(folder) / "exports" / archive.removesuffix(".tar.gz")
    if target.exists() or target.is_symlink():
        raise TransferError(f"Cannot move the export to {target}, which already exists.")
    assets.prepare_storage(folder)
    target.parent.mkdir(exist_ok=True)
    launcher = folder / LAUNCHER
    # A backup folder from before 0.5.0 also holds SHA256SUMS, which moves with it.
    names = (archive, LAUNCHER, *((CHECKSUMS,) if (folder / CHECKSUMS).is_file() else ()))

    with ExitStack() as rollback:
        target.mkdir()
        rollback.callback(target.rmdir)
        if keep_launcher:
            copy = folder / f".loaf-launcher-{os.getpid()}"
            rollback.callback(copy.unlink, missing_ok=True)
            shutil.copyfile(launcher, copy)
            copy.chmod(file_modes(folder)[1])
        # The moved backup stays complete: loaf.json records the original launcher's hash.
        for name in names:
            (folder / name).rename(target / name)
            rollback.callback((target / name).rename, folder / name)
        if keep_launcher:
            copy.rename(launcher)
        rollback.pop_all()

    return target


# Recognize the launcher format by header and embedded gzip payload marker.
def standalone_executable(path: Path) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as executable:
        header = executable.read(8192)
    return header.startswith(EXECUTABLE_HEADER) and PAYLOAD_MARKER in header


# Pick the launcher that records the backup's format and can restore it.
def release_executable(project: Path) -> Path:
    """The standalone executable a backup folder carries: the running one, the installed one, then the project's."""
    configured = os.environ.get("LOAF_RELEASE_EXECUTABLE")
    candidates = [Path(configured)] if configured else [
        assets.STANDALONE_EXECUTABLE, assets.storage_dir(project) / "dist" / LAUNCHER, project / LAUNCHER,
    ]

    for candidate in candidates:
        if standalone_executable(candidate):
            return candidate

    output = assets.storage_dir(project) / "dist" / LAUNCHER
    raise TransferError(
        f"An export carries the standalone loaf executable, but this loaf has none. Run export with the release "
        f"executable, or build the source checkout's executable at {output}.")


# Use group-readable modes only when the parent directory is shared.
def file_modes(directory: Path) -> tuple[int, int]:
    """Return the modes for new private files and executables, readable by a shared directory's group."""
    return (0o640, 0o750) if locks.shared_directory(directory) else (0o600, 0o700)


# --- Archive manifest ---

# Immutable view of an opened archive and its published metadata.
@dataclass(frozen=True)
class Archive:
    """An archive and, for a backup folder, its launcher.

    launcher_matches is whether the launcher has the hash that loaf.json records, None without either.
    """

    path: Path
    manifest: dict
    executable: Path | None = None
    launcher_matches: bool | None = None
    stream: ArchiveStream | None = None

    # Show pipes as standard input rather than a dash path.
    @property
    def name(self) -> str:
        return "standard input" if self.path == STDIN else self.path.name

    # Use the same human label for diagnostics and reports.
    @property
    def location(self) -> str:
        return "standard input" if self.path == STDIN else str(self.path)

    # The manifest field name is historical; it still holds the namespace name.
    @property
    def namespace_name(self) -> str:
        # The manifest keeps its original key for the namespace name.
        return self.manifest["deployment"]

    # A skipped service is restored disabled, not silently re-enabled.
    @property
    def skip_terminal_server(self) -> bool:
        return self.manifest.get("skip_terminal_server") is True

    # Missing MCPO data is an explicit archive property.
    @property
    def skip_mcpo(self) -> bool:
        return self.manifest.get("skip_mcpo") is True

    # Web search follows the same skip-flag convention.
    @property
    def skip_web_search(self) -> bool:
        return self.manifest.get("skip_web_search") is True

    # Whether the members need the export password; loaf.json never does.
    @property
    def encrypted(self) -> bool:
        return "encryption" in self.manifest

    # Index manifest items by type for ordered restore and verification.
    @property
    def items(self) -> dict[str, dict]:
        return {item["type"]: item for item in self.manifest["items"]}


# Types applied by restore plus the settings now in effect.
@dataclass(frozen=True)
class RestoredBackup:
    types: tuple[str, ...]
    settings: config.Settings | None


# Reject malformed or unknown manifests before anything touches Docker or disk (BAK-2, RST-1).
def validate_manifest(data, minimum: int, name: str) -> dict:
    # Build a manifest error with a consistent prefix.
    def invalid(detail: str) -> TransferError:
        return TransferError(f"Invalid {MANIFEST} in {name}: {detail}")

    if not isinstance(data, dict) or data.get("format") != ARCHIVE_FORMAT:
        raise invalid("not a loaf archive.")

    # Accept older formats only within the range the caller allows.
    version = data.get("version")
    if type(version) is not int:
        raise invalid("missing format version.")
    if version == config.ENCRYPTED_ARCHIVE_VERSION:
        if not exportcrypt.check_header(data.get("encryption")):
            raise TransferError(f"{name} uses an encryption that this loaf does not read. Import it with the loaf release "
                                "that created it.")
    elif "encryption" in data:
        raise invalid("unexpected encryption.")
    elif not minimum <= version <= ARCHIVE_VERSION:
        accepted = str(ARCHIVE_VERSION) if minimum == ARCHIVE_VERSION else f"{minimum} to {ARCHIVE_VERSION}"
        raise TransferError(
            f"{name} uses archive format {version}. This loaf accepts format {accepted}, limited by "
            "[transfer] archive_version_min. Import it with the loaf release that created it.")
    deployment = data.get("deployment")
    if not isinstance(deployment, str):
        raise invalid("missing deployment namespace.")
    try:
        config.namespace(deployment)
    except ValueError as exc:
        raise invalid(str(exc)) from exc
    if "client" in data and data["client"] not in ("cli", "luntu"):
        raise invalid("unexpected client.")
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise invalid("no items.")

    # Each item owns unique members; members must stay under their type's prefix.
    kinds, paths = set(), set()
    for item in items:
        kind = item.get("type") if isinstance(item, dict) else None
        members = item.get("members") if isinstance(item, dict) else None
        if kind in RETIRED_TYPES:
            raise TransferError(f"{name} contains the retired {kind} type. Import it with the loaf release that "
                                "created the export.")
        if kind in RENAMED_TYPES:
            raise TransferError(f"{name} contains the {kind} type, which this release names {RENAMED_TYPES[kind]}. "
                                "Archives of the renamed volumes are not imported; see \"Move data to the renamed "
                                "volumes\" in docs/loaf/upgrade.md.")
        if kind not in TYPES or kind in kinds or not isinstance(members, list) or not members:
            raise invalid(f"unexpected item {kind!r}.")
        kinds.add(kind)
        for count in ("files", "bytes"):
            if count in item and (type(item[count]) is not int or item[count] < 0):
                raise invalid(f"unexpected {count} of {kind}.")
        unrecorded = item.get("unrecorded", [])
        if not isinstance(unrecorded, list) or (unrecorded and kind != "installers") or not all(
                isinstance(entry, str) for entry in unrecorded):
            raise invalid(f"unexpected unrecorded of {kind}.")
        details = item.get("image_details", {})
        if not isinstance(details, dict) or (details and kind != "images") or any(
                not isinstance(tag, str) or not isinstance(info, dict) or any(
                    type(info.get(key)) is not int or info[key] < 0 for key in ("size", "layers"))
                or not isinstance(info.get("id"), str) for tag, info in details.items()):
            raise invalid(f"unexpected image_details of {kind}.")
        for member in members:
            path = member.get("path") if isinstance(member, dict) else None
            if (path not in MEMBER_NAMES or path in paths or not (path == f"{kind}.tar" or path.startswith(f"{kind}/"))
                    or type(member.get("size")) is not int or member["size"] < 0
                    or not isinstance(member.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", member["sha256"])):
                raise invalid(f"unexpected member {path!r}.")
            paths.add(path)
    for kind, needed in REQUIRED_TYPES.items():
        if kind in kinds and not kinds.issuperset(needed):
            raise invalid(f"{kind} without {', '.join(needed)}, which it needs.")
    if "secrets" in kinds and "encryption" not in data:
        raise invalid("passwords in an export that is not encrypted.")

    # Skip flags are only meaningful when the corresponding type is absent.
    if data.get("skip_terminal_server", True) is not True or ("skip_terminal_server" in data and "terminals" in kinds):
        raise invalid("unexpected skip_terminal_server.")
    if data.get("skip_mcpo", True) is not True or ("skip_mcpo" in data and "tools" in kinds):
        raise invalid("unexpected skip_mcpo.")
    if data.get("skip_web_search", True) is not True:
        raise invalid("unexpected skip_web_search.")

    # MCPO restores only with both its prepared volume and its definition.
    if "tools" in kinds and not {"tools.tar", MCPO_DEFINITION} <= paths:
        raise invalid("tools requires a volume and its definition.")

    # Older backups have no launcher record; newer ones must carry a valid hash.
    # Backups since 0.5.0 record the launcher that the folder carries.
    launcher = data.get("launcher")
    if launcher is not None and not (
            isinstance(launcher, dict) and type(launcher.get("size")) is int and launcher["size"] > 0
            and isinstance(launcher.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", launcher["sha256"])):
        raise invalid("unexpected launcher record.")

    return data


# Turn manifest bytes into a validated mapping with one error style.
def parse_manifest(data: bytes, minimum: int, label: str) -> dict:
    try:
        manifest = json.loads(data)
    except ValueError as exc:
        raise TransferError(f"Invalid {MANIFEST} in {label}.") from exc
    return validate_manifest(manifest, minimum, label)


# Read only the first member of a file archive; unpack checks the rest.
def read_manifest(path: Path, minimum: int) -> dict:
    if path.is_symlink() or not path.is_file():
        raise TransferError(f"Export archive not found: {path}. Use --backup-dir or --archive to locate it.")

    with path.open("rb") as raw:
        return read_head(raw, minimum, path.name).manifest


class Continued:
    """A stream that first repeats bytes which were read from it already."""

    def __init__(self, seen: bytes, stream) -> None:
        self.seen = seen
        self.stream = stream

    def read(self, size: int = -1) -> bytes:
        if not self.seen:
            return self.stream.read(size)
        data = self.seen if size < 0 else self.seen[:size]
        self.seen = self.seen[len(data):]
        return data + self.stream.read() if size < 0 else data

    # The next bytes, which stay in the stream.
    def peek(self, size: int) -> bytes:
        while len(self.seen) < size and (data := self.stream.read(size - len(self.seen))):
            self.seen += data
        return self.seen[:size]


@dataclass
class Head:
    """The start of an archive: loaf.json with its exact bytes, and the stream of what follows. For an encrypted archive
    that is the encrypted data, otherwise the archive from its first byte."""
    manifest: dict
    data: bytes
    body: Continued

    # Encrypted archives with the same loaf.json have the same key.
    @property
    def fingerprint(self) -> str:
        return sha256(self.data).hexdigest()


def read_head(raw, minimum: int, label: str) -> Head:
    """Read loaf.json, which lists the archive's types before any payload, and no more of the stream than needed."""
    decompressor = zlib.decompressobj(wbits=31)
    seen, content = bytearray(), bytearray()

    def fill(size: int) -> None:
        while len(content) < size and not decompressor.eof:
            chunk = decompressor.unconsumed_tail
            if not chunk:
                chunk = raw.read(HEAD_CHUNK)
                if not chunk:
                    raise EOFError("Compressed file ended before the end-of-stream marker was reached")
                seen.extend(chunk)
            content.extend(decompressor.decompress(chunk, size - len(content)))

    try:
        fill(tarfile.BLOCKSIZE)
        try:
            member = tarfile.TarInfo.frombuf(bytes(content[:tarfile.BLOCKSIZE]), tarfile.ENCODING, "surrogateescape")
        except tarfile.EOFHeaderError:  # type: ignore[attr-defined]  # an empty tar
            member = None
        if member is None or member.name != MANIFEST or not member.isfile() or member.size > MANIFEST_LIMIT:
            raise TransferError(
                f"{label} does not begin with {MANIFEST}. Archives from loaf releases before format "
                f"{ARCHIVE_VERSION} need the loaf release that created them; their export folder contains it.")
        end = tarfile.BLOCKSIZE + member.size
        fill(end)
        data = bytes(content[tarfile.BLOCKSIZE:end])
        if len(data) != member.size:
            raise EOFError(f"{MANIFEST} ends early")
        manifest = parse_manifest(data, minimum, label)
        if "encryption" not in manifest:
            return Head(manifest, data, Continued(bytes(seen), raw))
        # Only the padding of the small tar may follow loaf.json in the readable part.
        fill(end + 2 * tarfile.RECORDSIZE)
        if not decompressor.eof or any(content[end:]):
            raise TransferError(f"{label} is damaged: something follows {MANIFEST} in its readable part.")
        return Head(manifest, data, Continued(decompressor.unused_data, raw))
    except (EOFError, zlib.error, tarfile.TarError) as exc:
        raise TransferError(f"{label} is truncated or damaged: {exc}") from exc


# The keys of the encrypted archives that this process opened, by the fingerprint of their loaf.json. They stay in memory.
_KEYS: dict[str, exportcrypt.Keys] = {}


@contextmanager
def _head_of(archive: Archive):
    if archive.stream is not None:
        yield archive.stream.head
        return
    with archive.path.open("rb") as raw:
        yield read_head(raw, config.ARCHIVE_VERSION_MIN, archive.name)


def require_openssl() -> None:
    try:
        exportcrypt.openssl()
    except exportcrypt.EncryptionError as exc:
        raise TransferError(str(exc)) from exc


def unlocked(archive: Archive) -> bool:
    """Whether the archive needs no password, or needs none any more."""
    if not archive.encrypted:
        return True
    with _head_of(archive) as head:
        return head.fingerprint in _KEYS


def unlock(archive: Archive, password: str) -> bool:
    """Try an export password, or the Luntu password when the export password was derived from one, on the first block of an
    encrypted archive. This process keeps the key of an archive that opened."""
    if unlocked(archive):
        return True
    from_luntu = archive.manifest["encryption"]["luntu"] and not password.startswith(exportcrypt.FROM_LUNTU)
    for candidate in (password, *((exportcrypt.from_luntu_password(password),) if from_luntu else ())):
        fingerprint, keys = _fitting_keys(archive, candidate)
        if keys is not None:
            _KEYS[fingerprint] = keys
            return True
    return False


# The fingerprint of an encrypted archive, and its keys if the export password opens it.
def _fitting_keys(archive: Archive, password: str) -> tuple[str, exportcrypt.Keys | None]:
    try:
        with _head_of(archive) as head:
            keys = exportcrypt.derive(password, head.data)
            return head.fingerprint, keys if exportcrypt.opens(io.BytesIO(head.body.peek(exportcrypt.FRAME)), keys) else None
    except (EOFError, exportcrypt.EncryptionError) as exc:
        raise TransferError(f"{archive.name} is truncated or damaged: {exc}") from exc


def fits(archive: Archive, password: str) -> bool:
    """Whether a saved export password opens an encrypted archive. Unlike unlock, this keeps no key."""
    return may_fit(archive, password) and _fitting_keys(archive, password)[1] is not None


# loaf.json tells whether the password came from a Luntu password, which saves the slow try of the others.
def may_fit(archive: Archive, password: str) -> bool:
    return archive.manifest["encryption"]["luntu"] == password.startswith(exportcrypt.FROM_LUNTU)


def unlock_saved(archive: Archive, passwords: Iterable[Mapping[str, str]]) -> str | None:
    """Open an encrypted archive with the saved export passwords. Returns the name of the one that fits."""
    return next((entry["name"] for entry in passwords if may_fit(archive, entry["value"]) and unlock(archive, entry["value"])), None)


def fingerprint(archive: Archive) -> str:
    with _head_of(archive) as head:
        return head.fingerprint


def forget_keys() -> None:
    """Close every archive that this process opened, after one of the saved export passwords was removed."""
    _KEYS.clear()


# Open the tar with the members behind the head of an archive.
def _open_members(stack: ExitStack, head: Head, label: str) -> tuple[Any, tarfile.TarFile]:
    body: Any = head.body
    if "encryption" in head.manifest:
        keys = _KEYS.get(head.fingerprint)
        if keys is None:
            raise TransferError(f"{label} is encrypted and needs its export password.")
        body = exportcrypt.Reader(head.body, keys)
        stack.callback(body.discard)
    compressed = stack.enter_context(gzip.GzipFile(fileobj=body, mode="rb"))
    members = stack.enter_context(tarfile.open(fileobj=compressed, mode="r|"))
    if body is head.body:
        members.next()
    return compressed, members


# Keep a one-shot pipe open after the manifest so unpack can continue.
@dataclass
class ArchiveStream:
    """A piped archive, which unpack reads on after loaf.json because a pipe can be read only once."""
    raw: HashingReader
    head: Head
    used: bool = False


# Treat non-regular files and '-' as one-shot streams, not seekable archives.
def stream_source(selection: Path) -> bool:
    """Standard input as -, or a pipe or a device such as /dev/stdin, for example an archive that ssh sends."""
    if selection == STDIN:
        return True

    try:
        mode = selection.stat().st_mode
    except OSError:
        return False

    return not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))


# Open a pipe once, consume its manifest, and leave the rest for unpack (RST-4).
def open_stream(selection: Path, minimum: int) -> Archive:
    label = "standard input" if selection == STDIN else selection.name
    raw = HashingReader(sys.stdin.buffer if selection == STDIN else selection.open("rb"))
    head = read_head(raw, minimum, label)
    return Archive(selection, head.manifest, stream=ArchiveStream(raw, head))


# Record the launcher exactly as loaf.json will describe it.
def launcher_record(executable: Path) -> dict:
    return {"size": executable.stat().st_size, "sha256": file_digest(executable)}


# Open every archive shape and validate its manifest before returning it.
def open_archive(selection: Path, *, minimum: int = ARCHIVE_VERSION, verify_launcher: bool = True) -> Archive:
    """Open a backup folder or an archive file and read its manifest.

    loaf.json holds the hash of every member, which restore and verify check. A launcher that differs from the
    one loaf.json records only gets a warning: the running loaf restores the archive. A pipe is read on the fly.
    """
    if stream_source(selection):
        return open_stream(selection, minimum)

    if not selection.is_dir():
        return Archive(selection, read_manifest(selection, minimum))

    archive = bundle_archive(selection)
    if archive is None:
        raise TransferError(f"{selection} is not an export folder with {LAUNCHER} and one loaf archive (*.tar.gz).")

    manifest = read_manifest(archive, minimum)
    executable = selection / LAUNCHER
    if not standalone_executable(executable):
        raise TransferError(f"Standalone export launcher missing or invalid: {executable}")

    matches = None
    if verify_launcher and manifest.get("launcher") is not None:
        matches = launcher_record(executable) == manifest["launcher"]
        if not matches:
            print(f"Warning: {executable} differs from the launcher that {MANIFEST} records. The archive's members "
                  "are still checked against their recorded hashes.", file=sys.stderr, flush=True)

    return Archive(archive, manifest, executable, matches)


# Verify bytes while they are read and optionally staged.
class HashingReader:
    """Hash what a reader consumes, optionally copy it to an output and report its progress."""

    # The digest starts empty; callers compare it after full consumption.
    def __init__(self, stream, progress: Progress | None = None, output=None) -> None:
        self.stream = stream
        self.progress = progress
        self.output = output
        self.digest = sha256()

    # Hash every byte before exposing it so validation and staging see the same data.
    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.digest.update(data)
        if self.output is not None:
            self.output.write(data)
        if self.progress is not None:
            self.progress.advance(len(data))
        return data


class FormerSettings(TransferError):
    """The archive's settings use the section names of a release before v0.13, which this release does not read."""


# Refuse settings of an earlier release before anything is read or changed. An archive says which release wrote it.
def check_settings_release(archive: Archive, requested: Iterable[str]) -> None:
    release = str(archive.manifest.get("loaf", ""))
    item = archive.items.get("config")
    if "config" not in requested or item is None or SETTINGS not in {member["path"] for member in item["members"]}:
        return
    if (numbers := re.match(r"(\d+)\.(\d+)", release)) and (int(numbers[1]), int(numbers[2])) < (0, 13):
        raise FormerSettings(former_settings(release))


def former_settings(release: str) -> str:
    return (f"The export's settings use names that this release does not read. loaf {release} can import them. Import "
            "everything else with 'loaf import -config', and set them on Luntu's Configuration page.")


# Dispatch content checks by member name; images report their platforms (RST-2).
def check_member(name: str, stream):
    """Validate one archive member while it is read. Restore and backup --verify run the same checks.

    Returns the image platforms for images.tar and None for the other members.
    """
    try:
        if name == "images.tar":
            identities: dict = {}
            platforms = saved_image_tags(stream, name, identities=identities)
            if retired := next((tag for tag in platforms if tag.partition(":")[0] in RETIRED_IMAGES), None):
                raise TransferError(f"The export contains the retired image {retired}. Import it with the loaf "
                                    "release that created the export.")
            return platforms, identities
        if name == "models.tar":
            validate_model_archive(stream, name)
        elif name == "chats.tar":
            validate_volume_payload(stream, {"webui"}, name)
        elif name == "tools.tar":
            return validate_mcpo_payload(stream)
        elif (kind := name.removesuffix(".tar")) in MANAGED_VOLUMES:
            validate_volume_payload(stream, set(MANAGED_VOLUMES[kind].values()), name, allowed=path_filter(kind),
                                    inspect=check_secrets if kind == "secrets" else None)
        elif name == SETTINGS:
            return read_settings(stream.read(SMALL_FILE + 1))
        elif name == MCPO_DEFINITION:
            try:
                return mcpo.parse(stream.read(mcpo.LIMIT + 1))
            except ValueError as exc:
                raise TransferError(f"Invalid MCPO definition in the export: {exc}.") from exc
        elif name == TERMINAL_VOLUME:
            validate_volume_payload(stream, {"users"}, name)
        elif name == "config.tar":
            check_files(stream, "config", name)
        elif name == "installers.tar":
            check_files(stream, INSTALLER_ARCHIVE_ROOT.as_posix(), name)
        elif name == "datasets-sources.tar":
            check_files(stream, SOURCES_ROOT, name)
        elif name == "source.tar":
            check_checkout(stream, name)
    except tarfile.TarError as exc:
        raise TransferError(f"Invalid {name} in the export: {exc}") from exc
    return None


# Which paths a type may hold: those below its part of the volume and their parents, or all of them.
def path_filter(kind: str) -> Callable[[PurePosixPath], bool]:
    paths = [PurePosixPath("data") / path for path in VOLUME_PATHS.get(kind, ())]
    return lambda name: not paths or any(name.is_relative_to(path) or path.is_relative_to(name) for path in paths)


# The passwords of an encrypted export, checked while the member is read.
def check_secrets(archive: tarfile.TarFile, member: tarfile.TarInfo, name: PurePosixPath) -> None:
    if not member.isfile():
        return
    if member.size > SMALL_FILE:
        raise TransferError("The passwords in the export are too large.")
    with member_data(archive, member) as content:
        parse_secrets(content.read())


def parse_secrets(data: bytes) -> dict:
    try:
        return store.check_portable(data)
    except store.StoreError as exc:
        raise TransferError(str(exc)) from None


# The passwords of a staged secrets.tar.
def read_secrets(path: Path) -> dict:
    with tarfile.open(path, "r:") as archive:
        if LUNTU_SECRETS not in archive.getnames():
            raise TransferError(f"{path.name} holds no passwords.")
        with member_data(archive, archive.getmember(LUNTU_SECRETS)) as content:
            return parse_secrets(content.read())


# Write the passwords as a part of Luntu's volume. They come from the database to this staging folder, never to the volume.
def write_secrets(path: Path, held: Mapping) -> None:
    data = json.dumps(held).encode("utf-8")
    with tarfile.open(path, "w") as archive:
        for folder in ("data", "data/settings"):
            info = tarfile.TarInfo(folder)
            info.type, info.mode, info.uid, info.gid = tarfile.DIRTYPE, 0o2770, 1000, 1000
            archive.addfile(info)
        info = tarfile.TarInfo(LUNTU_SECRETS)
        info.size, info.mode, info.uid, info.gid = len(data), 0o600, 1000, 1000
        archive.addfile(info, io.BytesIO(data))


# Whether the archived volume of Luntu holds the list of its accounts. An export of a deployment that never ran has none.
def holds_accounts(path: Path) -> bool:
    with tarfile.open(path) as volume:
        return any(PurePosixPath(member.name) == PurePosixPath(LUNTU_ACCOUNTS) for member in volume)


# The settings without the former names that v0.13.0 and v0.13.1 saved beside the current ones, and without the settings
# that a later release removed. An archive with only the former names is of an earlier release and is refused.
def current_settings(data: bytes) -> bytes:
    parser = ConfigParser(interpolation=None)
    try:
        parser.read_string(data.decode("utf-8-sig"))
    except (ValueError, INIError):
        # The check of the settings reports what is wrong.
        return data
    former = [name for name in parser.sections() if name in config.RENAMED_SECTIONS]
    retired = [(section, key) for section, key in config.RETIRED_SETTINGS
               if section not in former and parser.has_option(section, key)]
    if not former and not retired:
        return data
    if former:
        if not {name for name, _ in config.RENAMED_SECTIONS.values()} & set(parser.sections()):
            raise FormerSettings(former_settings("0.12"))
        print(f"  The export also holds settings under names that no release reads any more. They are left out: "
              f"[{'], ['.join(former)}].", file=sys.stderr, flush=True)
    for name in former:
        parser.remove_section(name)
    for section, key in retired:
        print(f"  The export holds a setting that this release removed. It is left out: [{section}] {key}. "
              f"{config.RETIRED_SETTINGS[section, key]}", file=sys.stderr, flush=True)
        parser.remove_option(section, key)
    text = io.StringIO()
    parser.write(text)
    return text.getvalue().encode("utf-8")


# The settings of an archive, each checked like those of a settings file.
def read_settings(data: bytes) -> dict[str, str]:
    if len(data) > SMALL_FILE:
        raise TransferError(f"{SETTINGS} in the export is too large.")
    with TemporaryDirectory(prefix="loaf-settings-") as folder:
        path = Path(folder) / "settings.ini"
        path.write_bytes(current_settings(data))
        try:
            settings = {f"{section}.{key}": value for (section, key), value in config.read_texts(path).items()}
            for name, value in settings.items():
                section, _, key = name.rpartition(".")
                config.convert(section, key, value)
        except ValueError as exc:
            raise TransferError(f"Invalid settings in the export: {exc}") from exc
    return {name: value for name, value in settings.items() if config.in_database(name)}


# Verify and stage in one pass so an archive is read only once.
def unpack(archive: Archive, staging: Path | None, select: set[str], *, sha256_hex: str | None = None,
           on_advance: Callable[[int], None] | None = None) -> tuple[dict, str]:
    """Check every member against the manifest and its content checks, and stage the selected ones.

    Each member is read once: the same bytes are hashed, checked and staged. Nothing changes before
    the whole archive passed, also not when the archive file differs from the SHA-256 sha256_hex.
    Returns the image platforms by member name and the archive file's SHA-256.
    """

    # Build the expected member table before reading the stream.
    expected = {member["path"]: member for item in archive.manifest["items"] for member in item["members"]}
    seen = set()
    results = {}

    try:
        with ExitStack() as stack:
            if archive.stream is None:
                raw = HashingReader(stack.enter_context(archive.path.open("rb")))
                head = read_head(raw, config.ARCHIVE_VERSION_MIN, archive.name)
                if head.manifest != archive.manifest:
                    raise TransferError(f"{archive.name} changed while it was read.")
            elif archive.stream.used:
                raise TransferError(f"{archive.name} is a pipe, which loaf can read only once.")
            else:
                archive.stream.used = True
                raw, head = archive.stream.raw, archive.stream.head
            compressed, members = _open_members(stack, head, archive.name)

            # Iterating the archive would yield the manifest again.
            while (member := members.next()) is not None:
                if not member.isfile() or member.name not in expected or member.name in seen:
                    raise TransferError(f"Unexpected member in {archive.name}: {member.name!r}")
                if member.size != expected[member.name]["size"]:
                    raise TransferError(f"Size mismatch for {member.name} in {archive.name}.")

                # Stage only selected members, but check every member.
                staged = staging / member.name if staging is not None and member.name in select else None
                if staged is not None:
                    staged.parent.mkdir(parents=True, exist_ok=True)
                target = staged.open("xb") if staged is not None else nullcontext()
                with (
                    target as output,
                    Progress(f"  {'Unpack' if staged is not None else 'Check'} {member.name}", member.size,
                             on_advance=on_advance, kind="unpack" if staged is not None else "check") as progress,
                    member_data(members, member) as payload,
                ):
                    reader = HashingReader(payload, progress, output)
                    try:
                        # Settings that stay in the archive need no more than their hash.
                        checked = staged is not None or not select or member.name != SETTINGS
                        if checked and (result := check_member(member.name, reader)) is not None:
                            results[member.name] = result
                    except FormerSettings as problem:
                        # Verifying checks an intact archive of an earlier release, too; only its import is refused.
                        if select:
                            raise
                        print(f"  Note: {problem}", file=sys.stderr, flush=True)
                    except TransferError as problem:
                        # A changed member reports the hash mismatch rather than what it broke.
                        while reader.read(COPY_BUFFER):
                            pass
                        if reader.digest.hexdigest() != expected[member.name]["sha256"]:
                            raise TransferError(f"SHA-256 verification failed for {member.name}.") from problem
                        raise
                    # The content check can end before the member does, for example at tar padding.
                    while reader.read(COPY_BUFFER):
                        pass

                # Hash the complete member even when its content check stopped early.
                if reader.digest.hexdigest() != expected[member.name]["sha256"]:
                    raise TransferError(f"SHA-256 verification failed for {member.name}.")
                seen.add(member.name)

            # Read to EOF so gzip checks its checksum, and the decryption its last block, before Docker state can change.
            while compressed.read(COPY_BUFFER):
                pass
            # Bytes after the gzip stream belong to the file, too.
            while raw.read(COPY_BUFFER):
                pass
    except (EOFError, zlib.error, gzip.BadGzipFile, tarfile.TarError, exportcrypt.EncryptionError) as exc:
        raise TransferError(f"{archive.name} is truncated or damaged: {exc}") from exc

    # Missing members are a structural failure, not just an incomplete restore.
    if seen != set(expected):
        raise TransferError(f"{archive.name} is missing {', '.join(sorted(set(expected) - seen))}.")
    digest = raw.digest.hexdigest()
    if sha256_hex is not None and digest != sha256_hex:
        raise TransferError(f"{archive.name} has the SHA-256 {digest}, not the expected {sha256_hex}.")

    return results, digest


# Describe a staged member by size and SHA-256 for loaf.json.
def member_record(staging: Path, path: str) -> dict:
    file = staging / path
    size = file.stat().st_size

    with Progress(f"  Hash {path}", size, kind="hash") as progress, file.open("rb") as payload:
        reader = HashingReader(payload, progress)
        while reader.read(COPY_BUFFER):
            pass
    return {"path": path, "size": size, "sha256": reader.digest.hexdigest()}


# Hash the exact bytes written to the archive file.
class HashingWriter:
    """Hash what passes to an output."""

    # Wrap the output before gzip so the digest covers the compressed archive.
    def __init__(self, output) -> None:
        self.output = output
        self.digest = sha256()

    # Preserve the output's return value for the file wrapper.
    def write(self, data) -> int:
        self.digest.update(data)
        return self.output.write(data)

    # Pass flushes through so the file is complete before reading the digest.
    def flush(self) -> None:
        self.output.flush()

    # An exit callback: a gzip writer that failed at its header is not closed, and writes its end when Python discards it.
    # By then the file is closed, which would print a second error below the real one.
    def forget_failed(self, kind, *_) -> None:
        if kind is not None:
            self.output = io.BytesIO()


# Publish the manifest first, then compress members in manifest order (BAK-2).
def write_archive(staging: Path, pending: Path, manifest: dict, compression_level: int, *,
                  on_advance: Callable[[int], None] | None = None, password: str | None = None) -> str:
    """Write the gzip-compressed archive, loaf.json first, and return the SHA-256 of the archive file. A password encrypts
    everything after loaf.json."""
    data = (json.dumps(manifest, indent=2) + "\n").encode()

    with pending.open("wb") as raw:
        hashed = HashingWriter(raw)
        # The manifest comes first so a reader learns the types before any payload.
        entry = tarfile.TarInfo(MANIFEST)
        entry.size, entry.mode, entry.mtime = len(data), 0o600, int(datetime.now().timestamp())
        with ExitStack() as stack:
            stack.push(hashed.forget_failed)
            output: Any = hashed
            if password is not None:
                with (gzip.GzipFile(pending.name, "wb", compression_level, hashed) as compressed,
                      tarfile.open(fileobj=compressed, mode="w") as archive):
                    archive.addfile(entry, io.BytesIO(data))
                output = exportcrypt.Writer(hashed, exportcrypt.derive(password, data))
                stack.callback(output.discard)
            compressed = stack.enter_context(gzip.GzipFile("" if password else pending.name, "wb", compression_level, output))
            archive = stack.enter_context(
                tarfile.open(fileobj=compressed, mode="w", copybufsize=COPY_BUFFER))  # type: ignore[call-overload]
            if password is None:
                archive.addfile(entry, io.BytesIO(data))

            for item in manifest["items"]:
                for member in item["members"]:
                    entry = archive.gettarinfo(staging / member["path"], arcname=member["path"])
                    with (Progress(f"  Compress {member['path']}", entry.size, on_advance=on_advance,
                                   kind="compress") as progress,
                          (staging / member["path"]).open("rb") as payload):
                        archive.addfile(entry, TrackedStream(payload, progress))
            if password is not None:
                archive.close()
                compressed.close()
                output.finish()

    return hashed.digest.hexdigest()


# --- Member checks on streams ---

# Read a tar exactly once, from a path or an already-open stream.
@contextmanager
def tar_stream(source):
    """Read a tar once from start to end, from a path or a stream, without seeking or temporary files."""
    with ExitStack() as stack:
        stream = stack.enter_context(open(source, "rb")) if isinstance(source, (str, os.PathLike)) else source
        yield stack.enter_context(tarfile.open(fileobj=stream, mode="r|", bufsize=COPY_BUFFER))


# Prefer the caller's label, then a file name, then a generic stream label.
def member_label(source, name: str | None) -> str:
    return name or (Path(source).name if isinstance(source, (str, os.PathLike)) else "archive member")


# Hold small files from a single-pass tar for manifests that refer back to them.
class SmallFiles:
    """The small regular files of a tar read once, for manifests that name files stored before them."""

    # Track both bytes and count-independent limits to bound memory.
    def __init__(self, label: str) -> None:
        self.label = label
        self.files: dict[str, bytes] = {}
        self.size = 0

    # Skip large or non-regular members; fail only when the total limit is exceeded.
    def add(self, archive: tarfile.TarFile, member: tarfile.TarInfo) -> None:
        if not member.isfile() or member.size > SMALL_FILE:
            return
        self.size += member.size
        if self.size > SMALL_FILES_LIMIT:
            raise TransferError(f"{self.label} holds more small files than loaf checks "
                                f"({SMALL_FILES_LIMIT // 2 ** 20} MiB).")
        with member_data(archive, member) as payload:
            self.files[posixpath.normpath(member.name)] = payload.read()

    # Normalize names because tar paths may contain redundant separators.
    def __getitem__(self, name: str) -> bytes:
        return self.files[posixpath.normpath(name)]


# Resolve a relative link inside the archive root; absolute or escaping links are invalid.
def link_target(path: PurePosixPath, linkname: str) -> PurePosixPath | None:
    """The archive path a symbolic link names, or None when the link is absolute or leaves the archive's root."""
    if not linkname or PurePosixPath(linkname).is_absolute():
        return None
    target = PurePosixPath(posixpath.normpath(posixpath.join(path.parent.as_posix(), linkname)))
    return None if target.parts[:1] == ("..",) else target


# Validate file-only archives, allowing config.tar's internal links.
def check_file_members(members: Iterable[tarfile.TarInfo], prefix: str, label: str) -> None:
    """Accept regular files below one top-level directory. config.tar may also hold links to its own files."""
    files, links, seen = set(), {}, set()

    for member in members:
        path = PurePosixPath(member.name)
        link = prefix == "config" and member.issym()
        if (not (member.isfile() or link) or not path.is_relative_to(prefix) or ".." in path.parts
                or path.is_absolute() or path in seen
                or (prefix == "config" and path.suffix not in CONFIG_SUFFIXES | {".json"} and path.name not in packagelocks.STORED)):
            raise TransferError(f"Invalid file in {label}: {member.name!r}")
        seen.add(path)
        if link:
            links[path] = link_target(path, member.linkname)
        else:
            files.add(path)

    # Links are resolved after the scan, so forward references are allowed.
    for path, target in links.items():
        if target is None or target not in files:
            raise TransferError(f"Invalid link in {label}: {str(path)!r} must point to a configuration file "
                                f"archived in {prefix}/.")


# Stream-check a tar as a file archive (RST-2).
def check_files(source, prefix: str, label: str | None = None) -> None:
    with tar_stream(source) as archive:
        check_file_members(archive, prefix, member_label(source, label))


# Check that source.tar is a safe, complete checkout.
def check_checkout_members(members: Iterable[tarfile.TarInfo], label: str) -> None:
    """Accept checkout paths and links that stay in the checkout, and require a complete loaf checkout."""
    seen, files = set(), set()

    for member in members:
        path = PurePosixPath(member.name)
        if (not path.parts or path.is_absolute() or ".." in path.parts or path in seen
                or path.parts[0] in CHECKOUT_RESERVED_PATHS or path.parts[0].startswith(".loaf-")
                or not (member.isfile() or member.isdir() or member.issym() or member.islnk())):
            raise TransferError(f"Invalid checkout path in {label}: {member.name!r}")

        # Symbolic links must stay inside the checkout.
        if member.issym() and link_target(path, member.linkname) is None:
            raise TransferError(f"Checkout link in {label} leaves the checkout: {member.name!r}")

        # Hard links may only point at regular files already seen.
        if member.islnk() and (PurePosixPath(member.linkname) not in files):
            raise TransferError(f"Invalid hard link in {label}: {member.name!r}")
        seen.add(path)
        if member.isfile():
            files.add(path)

    # A usable checkout needs its package metadata and documentation.
    if PurePosixPath(PYTHON_PACKAGE_DIR, "pyproject.toml") not in files or not any(
            path.parts[0] == "docs" for path in seen):
        raise TransferError("The source type in this export is not a complete loaf checkout.")


# Stream-check a tar as a checkout.
def check_checkout(source, label: str | None = None) -> None:
    with tar_stream(source) as archive:
        check_checkout_members(archive, member_label(source, label))


# --- File types ---

# Enumerate tracked and unignored files without trusting repository hooks.
def checkout_paths(project: Path, *, untracked: bool = True) -> set[Path] | None:
    """List the checkout's tracked and, with untracked, its new unignored files. None outside a Git checkout."""
    git_dir = project / ".git"
    if not git_dir.is_dir() or git_dir.is_symlink():
        return None

    # Scope Git trust to this checkout and avoid repository fsmonitor hooks.
    try:
        files = subprocess.check_output(
            ["git", "-c", f"safe.directory={project.resolve().as_posix()}",
             "-c", "core.fsmonitor=false", "ls-files", "-z", "--cached",
             *(("--others", "--exclude-standard") if untracked else ())],
            cwd=project,
        )
    except FileNotFoundError:
        # A host without git cannot list a checkout's files, so such an export saves no source.
        return None

    return {Path(os.fsdecode(name)) for name in files.split(b"\0") if name}


# Write entries as a tar stream with a live progress bar.
def write_tar(destination: Path, label: str, entries, *, filter=None,
              on_advance: Callable[[int], None] | None = None) -> None:
    with Progress(f"  {label}", on_advance=on_advance, kind="archive") as progress, destination.open("wb") as output:
        stream = TrackedStream(output, progress)
        with tarfile.open(fileobj=stream, mode="w|", bufsize=COPY_BUFFER,  # type: ignore[call-overload]
                          copybufsize=COPY_BUFFER) as archive:
            for path, name in entries:
                archive.add(path, arcname=name, recursive=False, filter=filter)


# The number and total size of the regular files among the entries of a tar that write_tar would write.
def entry_stats(entries) -> dict:
    files = [path for path, _ in entries if path.is_file() and not path.is_symlink()]
    return {"files": len(files), "bytes": sum(path.stat().st_size for path in files)}


# The same numbers, read back from a tar that is written.
def tar_stats(path: Path) -> dict:
    with tarfile.open(path, "r:") as archive:
        sizes = [member.size for member in archive if member.isreg()]
    return {"files": len(sizes), "bytes": sum(sizes)}


# The configuration files that an export archives, with the links among them checked.
def config_entries(config_dir: Path, *, mcpo_definition: Path | None = None) -> list[tuple[Path, str]]:
    """Settings and saved Modelfiles. Links stay links and must name an archived file."""
    selected = Path(os.path.abspath(mcpo_definition)) if mcpo_definition is not None else None
    files = sorted(path for path in config_dir.rglob("*")
                   if (path.suffix in CONFIG_SUFFIXES or path == selected or path.name in (mcpo.DEFINITION, *packagelocks.STORED))
                   and path.is_file()) \
        if config_dir.is_dir() else []

    # Links must resolve to a regular configuration file in this archive.
    regular = {path for path in files if not path.is_symlink()}

    for path in files:
        if path.is_symlink():
            link = os.readlink(path)
            target = link_target(PurePosixPath(path.relative_to(config_dir).as_posix()), link)
            if target is None or config_dir / target not in regular:
                raise TransferError(
                    f"{path} links to {link}. An export keeps a link only when it points, relatively, to another "
                    f"configuration file in {config_dir}. Replace it with such a link or a copy.")

    return [(path, (Path("config") / path.relative_to(config_dir)).as_posix()) for path in files]


# The files of the dataset sources folder. A link would name a file that the export does not hold, or one outside.
def sources_entries(folder: Path | None) -> list[tuple[Path, str]]:
    if folder is None or not folder.is_dir():
        return []
    files = []
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            print(f"Warning: {path} is a link. The export leaves it out.", file=sys.stderr, flush=True)
        elif path.is_file():
            files.append((path, (Path(SOURCES_ROOT) / path.relative_to(folder)).as_posix()))
    return files


# Archive only configuration files and reject links that leave the set.
def archive_config(config_dir: Path, destination: Path, *, mcpo_definition: Path | None = None,
                   on_advance: Callable[[int], None] | None = None) -> None:
    write_tar(destination, "Archive config.tar", config_entries(config_dir, mcpo_definition=mcpo_definition),
              on_advance=on_advance)


# Explain how to cache the toolkit packages that GPU inference needs.
def toolkit_warning(project: Path, problem: str | None) -> str:
    """Explain how each installation type caches the NVIDIA Container Toolkit packages that GPU inference needs."""
    packages = " ".join(TOOLKIT_PACKAGES)
    cache = data_path(project, TOOLKIT_DIR)
    return "\n".join([
        "Warning: The installers type holds no NVIDIA Container Toolkit packages"
        + (f": {problem}" if problem else "."),
        "The destination needs the toolkit for GPU inference; CPU inference works without it. To include its",
        "packages in the export, cache them while connected and export again:",
        "  Source checkout:        loaf setup",
        "  Standalone executable:  loaf setup toolkit",
        f"  Debian package:         sudo mkdir -p {cache} && cd {cache} && sudo apt-get download {packages}",
        "                          loaf --system setup --accept-cache",
        "Or install the toolkit on the destination from NVIDIA's repository.",
    ])


# Build or reuse the cached Python wheels of a source checkout; other deployments carry theirs already.
def prepare_installer_wheels(project: Path) -> None:
    """Fail with SetupError when a checkout's wheels are neither current nor buildable from the local cache."""
    if (project / PYTHON_PACKAGE_DIR / "pyproject.toml").is_file():
        prepare_python_wheels(project)


# Cache offline installation material, warning when the toolkit is absent.
def installer_entries(project: Path, *, prepare_wheels: bool = True,
                      warn: bool = True) -> list[tuple[Path, str]]:
    """The cached installers: Python wheels and test requirements, the NVIDIA, Docker and Python venv
    Debian packages, the test APT repository and the standalone build's Python runtimes.

    Missing NVIDIA toolkit packages only cause a warning: the backup still serves CPU inference. Without
    prepare_wheels and warn, the list only reads the cache, as the review before an export does.
    """
    paths = set()
    cache = data_path(project, INSTALL_CACHE)
    try:
        packages, problem = toolkit_files(project), None
    except SetupError as exc:
        packages, problem = [], str(exc)
    if not packages and warn:
        print(toolkit_warning(project, problem), file=sys.stderr, flush=True)

    wheels = data_path(project, PYTHON_WHEEL_DIR)
    if prepare_wheels:
        prepare_installer_wheels(project)
    # The test wheels from loaf setup test-packages share the cache with their own record.
    for record in (wheels / WHEEL_CACHE_RECORD, wheels / TEST_WHEEL_RECORD):
        if record.is_file() and not record.is_symlink():
            paths.add(record)
    paths.update(path for path in wheels.glob("*.whl") if path.is_file() and not path.is_symlink())
    paths.update(docker_installer_files(project))
    repository = data_path(project, TEST_REPOSITORY_DIR)
    if repository.is_dir() and not repository.is_symlink() and (repository / TEST_REPOSITORY_LIST).is_file():
        for path in (*repository.glob("*.deb"), *(repository / name
                     for name in ("Packages.xz", TEST_REPOSITORY_LIST, TEST_REPOSITORY_SOURCE))):
            if path.is_file() and not path.is_symlink():
                paths.add(path)
    # The checked standalone Python runtime downloads that scripts/build-release.sh caches, and the Debian
    # packages that give the host Python its venv support for a copied checkout.
    paths.update(path for path in (*data_path(project, PYTHON_RUNTIME_DIR).glob("*.tar.gz"),
                                   *data_path(project, PYTHON_VENV_DEB_DIR).glob("*.deb"))
                 if path.is_file() and not path.is_symlink())

    entries = [(package.resolve(), (INSTALLER_ARCHIVE_ROOT / TOOLKIT_DIR.relative_to(INSTALL_CACHE) / package.name).as_posix())
               for package in packages]
    entries += [(path, (INSTALLER_ARCHIVE_ROOT / path.relative_to(cache)).as_posix())
                for path in sorted(paths)]
    # Keep the pinned test requirements beside the wheels so an offline setup needs no checkout.
    requirements = project / TEST_REQUIREMENTS
    if not requirements.is_file():
        requirements = assets.SYSTEM_TEST_SOURCE / TEST_REQUIREMENTS
    if requirements.is_file():
        # Warn when the wheel cache was built for another requirements file, so a
        # backup never pairs new pins with old wheels without notice.
        record = wheels / TEST_WHEEL_RECORD
        if record.is_file() and not record.is_symlink():
            try:
                recorded = json.loads(record.read_text(encoding="utf-8")).get("inputs", {}).get("requirements")
            except (OSError, ValueError):
                recorded = None
            if recorded is not None and recorded != file_digest(requirements) and warn:
                print("Warning: the cached test wheels do not match tests/requirements.txt. "
                      "Run loaf setup test-packages before backing up.", file=sys.stderr, flush=True)
        entries.append((requirements.resolve(),
                        (INSTALLER_ARCHIVE_ROOT / "tests/requirements.txt").as_posix()))

    return entries


# Archive the cached installers.
def archive_installers(project: Path, destination: Path, *,
                       prepare_wheels: bool = True, on_advance: Callable[[int], None] | None = None) -> list[str]:
    """Returns the archived Debian packages without a recorded hash: nobody vouched for them here, so the destination
    does not trust them either."""
    entries = installer_entries(project, prepare_wheels=prepare_wheels)
    # The destination trusts what a checked export holds, so a changed Debian package must not travel. Changed wheels
    # were built again above, or are named by pip's step at the destination.
    found = {path: reason for path, reason in installcache.problems(project).items() if path.suffix == ".deb"}
    changed = {path: reason for path, reason in found.items() if reason != installcache.UNRECORDED}
    if changed:
        raise TransferError(f"The export would carry changed installers:\n{installcache.describe(changed)}\n"
                            f"Run loaf setup while connected to replace them. {installcache.ACCEPT_HINT}")
    write_tar(destination, "Archive installers.tar", entries, on_advance=on_advance)
    root = installcache.cache_root(project)
    return sorted(path.relative_to(root).as_posix() for path in found)


# The checkout files that an export archives: the Git history and the tracked and unignored working tree.
def source_entries(project: Path, backup_dir: Path | None = None) -> list[tuple[Path, str]]:
    paths = checkout_paths(project)
    if paths is None:
        raise TransferError("The source type needs a Git checkout. Omit source for this deployment.")

    # Exports kept inside the checkout stay out, and so does everything in the backup folder that Git does not track.
    bundle_dirs = {folder for folder in {path.parent for path in paths if path.name.endswith(".tar.gz")}
                   if folder != Path(".") and is_bundle(project / folder)}
    root = project.resolve()
    if backup_dir is not None and root in (folder := backup_dir.resolve()).parents:
        kept = checkout_paths(project, untracked=False) or set()
        paths = {path for path in paths if path in kept or not path.is_relative_to(folder.relative_to(root))}
    project_parts = CHECKOUT_RESERVED_PATHS | {"config", ".venv", ".test-artifacts"}

    # Export archives and folders of any release stay out by name or by their loaf.json, whatever .gitignore says:
    # they hold chats, accounts and secrets.
    def export_part(relative: Path) -> bool:
        if any(EXPORT_FOLDER.fullmatch(part) for part in relative.parts[:-1]):
            return True
        name = relative.name
        return name.endswith(".tar.gz") and (BUNDLE_NAME in name or begins_with_manifest(project / relative))

    history = project / ".git"
    entries = [(history, ".git")]
    for directory, folders, files in os.walk(history):
        folders.sort()
        entries += [(Path(directory, name), Path(directory, name).relative_to(project).as_posix())
                    for name in (*folders, *sorted(files))]

    # Add tracked paths individually so ignored files stay out.
    for relative in sorted(paths):
        path = project / relative
        # Staging folders of this and other loaf operations stay out, like the backup folders.
        if (relative.parts[0] in project_parts or relative.parts[0].startswith(".venv-before-install-")
                or any(part.startswith(".loaf-") for part in relative.parts)
                or any(relative.is_relative_to(bundle) for bundle in bundle_dirs) or export_part(relative)):
            continue
        if path.exists() or path.is_symlink():
            entries.append((path, relative.as_posix()))

    return entries


# Archive the complete checkout without generated or backup folders.
def archive_source(project: Path, destination: Path, *, backup_dir: Path | None = None,
                   on_advance: Callable[[int], None] | None = None) -> None:
    """Archive the Git history and working tree. Settings and installers have their own types."""
    entries = source_entries(project, backup_dir)

    # Restore refuses links that leave the checkout, so the backup refuses them first.
    def checked(member):
        if member.issym() and link_target(PurePosixPath(member.name), member.linkname) is None:
            raise TransferError(f"{project / member.name} links to {member.linkname}, outside the checkout. "
                                "A source export keeps only links that stay inside it.")
        return member

    write_tar(destination, "Archive source.tar", entries, filter=checked, on_advance=on_advance)


# Extract validated file members, preserving internal config links.
def stage_files(source: Path, target: Path, prefix: str) -> None:
    """Extract the files below one top-level directory, and config.tar's links to its own files."""
    with tarfile.open(source, "r:") as archive:
        members = archive.getmembers()
        check_file_members(members, prefix, source.name)

        for member in members:
            destination = target / member.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if member.issym():
                destination.symlink_to(member.linkname)
                continue
            with destination.open("xb") as output, member_data(archive, member) as payload:
                shutil.copyfileobj(payload, output, length=COPY_BUFFER)


# Reject restores that would traverse links or replace directories.
def project_file_targets(source: Path, target: Path) -> list[tuple[Path, Path]]:
    """Map staged files and links onto a directory. Each replaces the entry at its path, never writes through it."""
    files = []

    for path in sorted(source.rglob("*")) if source.is_dir() else ():
        if path.is_dir() and not path.is_symlink():
            continue
        destination = target / path.relative_to(source)
        if (destination.parent.resolve() != destination.parent
                or (destination.exists() and not (destination.is_file() or destination.is_symlink()))):
            raise TransferError(f"Cannot import a file to {destination}.")
        for parent in destination.parents:
            if parent.exists() and not parent.is_dir():
                raise TransferError(f"Cannot import through {parent}.")
            if parent == target:
                break
        files.append((path, destination))

    return files


# Without this a power loss, or a USB stick pulled after the command ended, can leave a new name on an empty file.
def flush_to_disk(path: Path) -> None:
    """Write a file's content, or a folder's names, to the disk before the next step relies on it."""
    if os.name == "nt":
        # Windows flushes only handles that are open for writing, and no folders.
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    except OSError as exc:
        # Some network and FUSE file systems do not know the call; an I/O error still fails.
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
            raise
    finally:
        os.close(descriptor)


# Publish files atomically and create missing parents with the right group.
def publish_project_files(files: list[tuple[Path, Path]], group: int | None = None) -> None:
    """Publish restored files owner-only, or readable by the group that shares the system deployment."""
    for source, destination in files:
        missing, parent = [], destination.parent
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent

        for directory in reversed(missing):
            directory.mkdir()
            if group is not None:
                os.chown(directory, -1, group)
                directory.chmod(0o750)

        # Build the replacement beside the destination so rename is atomic.
        with TemporaryDirectory(dir=destination.parent, prefix=".loaf-restore-") as folder:
            replacement = Path(folder) / destination.name
            if source.is_symlink():
                replacement.symlink_to(os.readlink(source))
            else:
                shutil.copyfile(source, replacement)
                if group is not None:
                    os.chown(replacement, -1, group)
                replacement.chmod(0o600 if group is None else 0o640)
                flush_to_disk(replacement)
            replacement.replace(destination)
        flush_to_disk(destination.parent)


# Compute the effective settings of a restore and pin values that the destination must keep.
def stage_configuration(recovered: Path, lower: tuple[Path, ...], destination: Path, namespace_name: str,
                        stored: dict[str, str] | None = None, *, disable_terminal: bool = False,
                        restore_mcpo: bool = False, disable_mcpo: bool = False,
                        disable_web_search: bool = False, system: bool = False) -> config.Settings:
    """Load restored settings from the archived database over the seed defaults and pin required switches.

    stored holds the settings of the archived database; changes that restore requires are written there too.
    A backup made without the terminal server restores it disabled.
    """
    directories = (*lower, destination, recovered)
    settings = config.load(*directories, system=system, stored=stored)
    pinned = {}
    if disable_terminal and settings.terminal_server_enabled:
        pinned[("open_terminal", "enabled")] = "false"
    if restore_mcpo:
        pinned.update({("mcpo", "enabled"): "true", ("mcpo", "config_file"): mcpo.DEFINITION})
    if disable_mcpo and settings.mcpo_enabled:
        pinned[("mcpo", "enabled")] = "false"
    if disable_web_search and settings.web_search_enabled:
        pinned[("searxng", "enabled")] = "false"
    if not pinned:
        return settings
    if stored is not None:
        stored.update({f"{section}.{key}": value for (section, key), value in pinned.items()
                       if config.in_database(f"{section}.{key}")})
        return config.load(*directories, system=system, stored=stored)
    return settings


# Extract a validated checkout without following links or preserving ownership.
def stage_checkout(source: Path, checkout: Path) -> None:
    """Extract validated source members without following archive links or restoring ownership."""
    checkout.mkdir()
    directories = []
    links = []

    with tarfile.open(source, "r") as archive:
        members = archive.getmembers()
        check_checkout_members(members, source.name)

        # Validate the full member list before writing anything.
        for member in members:
            target = checkout / PurePosixPath(member.name)
            if target.is_symlink() or target.resolve() != target:
                raise TransferError(f"Checkout path goes through a link: {member.name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if member.isdir():
                target.mkdir(exist_ok=True)
                directories.append((target, member.mode & 0o777))
            elif member.issym():
                target.symlink_to(member.linkname)
                links.append(target)
            elif member.islnk():
                # Validation requires a previously extracted regular file.
                os.link(checkout / PurePosixPath(member.linkname), target)
            else:
                with target.open("xb") as output, member_data(archive, member) as payload:
                    shutil.copyfileobj(payload, output, COPY_BUFFER)
                target.chmod(member.mode & 0o777)

    # Links may target later members, so resolve them after extraction.
    for link in links:
        if not link.resolve().is_relative_to(checkout):
            raise TransferError(f"Checkout link leaves the checkout: {link.relative_to(checkout)}.")

    # Restore directory modes deepest first; parents stay writable while extracting.
    for directory, mode in sorted(directories, key=lambda entry: len(entry[0].parts), reverse=True):
        directory.chmod(mode)


# Merge the staged checkout into the project without writing through links.
def checkout_targets(checkout: Path, project: Path) -> list[tuple[Path, Path]]:
    """Map the checkout onto the project. Directories merge; archived files and links replace existing ones.

    The checkout's docs/ replaces the guides that standalone setup exported as a whole, so none of them stays behind.
    """
    exported = project / docs.EXPORT_DIR
    replaced = {exported} if (exported / docs.STAMP).is_file() and not exported.is_symlink() else set()

    # Decide whether an entry merges into a directory or replaces a path.
    def collect(source: Path, target: Path):
        source_dir = source.is_dir() and not source.is_symlink()
        target_dir = target.is_dir() and not target.is_symlink() and target not in replaced
        if source_dir and target_dir:
            for entry in source.iterdir():
                yield from collect(entry, target / entry.name)
        elif source_dir and (target.exists() or target.is_symlink()) and target not in replaced:
            # Never write a directory through a link or over a file.
            raise TransferError(f"Cannot import the source directory {target} over a file or link.")
        elif target_dir:
            raise TransferError(f"Cannot import the source file {target} over a directory.")
        else:
            yield source, target

    return [target for entry in checkout.iterdir() for target in collect(entry, project / entry.name)]


# Apply checkout renames with a rollback journal.
def publish_checkout(entries: list[tuple[Path, Path]], replaced: Path) -> None:
    """Move the checkout into place. A failure puts back every file moved or replaced so far."""
    replaced.mkdir()

    with ExitStack() as rollback:
        for index, (source, target) in enumerate(entries):
            if target.exists() or target.is_symlink():
                previous = replaced / str(index)
                target.rename(previous)
                rollback.callback(previous.rename, target)
            source.rename(target)
            rollback.callback(target.rename, source)

        rollback.pop_all()


# --- Docker types ---

# Refuse to archive or replace a volume that a container still uses.
def require_inactive_volume(project: Path, volume: str) -> None:
    consumers = subprocess.check_output(
        ["docker", "ps", "--filter", f"volume={volume}", "--format", '{{.Label "com.docker.compose.service"}}'],
        cwd=project,
    ).decode().splitlines()
    if [name for name in consumers if name not in _paused_services]:
        raise TransferError(f"The {volume} volume is in use. Stop its containers before transferring it.")


# The Compose services whose containers may keep a volume that a transfer reads or replaces. Only Luntu's command guard
# sets them, for Luntu's own services while they are paused; the guard itself cannot stop and still run the transfer.
_paused_services: frozenset[str] = frozenset()


@contextmanager
def paused_services(names: Iterable[str]):
    global _paused_services
    previous, _paused_services = _paused_services, frozenset(names)
    try:
        yield
    finally:
        _paused_services = previous


# Check for a local image without pulling.
def local_image(project: Path, image: str) -> bool:
    return not subprocess.run(["docker", "image", "inspect", image], cwd=project,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode


# Volume-only restores still need the transfer image's tar and shell.
def require_helper_image(project: Path, namespace: str) -> None:
    image = image_names(namespace)[0]
    if not local_image(project, image):
        raise TransferError(f"Importing volumes without images requires the local helper image {image}.")


# Look up a volume by exact name, not a loose filter match.
def existing_volume(project: Path, name: str) -> dict | None:
    listed = subprocess.check_output(["docker", "volume", "ls", "--quiet", "--filter", f"name={name}"], cwd=project)
    if name not in listed.decode().split():
        return None
    volume, = json.loads(subprocess.check_output(["docker", "volume", "inspect", name], cwd=project))
    return volume


# Preflight an existing volume so restore never overwrites data (RST-3).
def require_empty_volume(project: Path, namespace: str, name: str, paths: Sequence[str] = ()) -> dict | None:
    """Refuse an existing restore target that is in use or holds data, before the restore changes anything.

    With paths, only these parts of the volume must be empty. Returns the existing volume's record, or None when restore will
    create the volume.
    """
    volume = existing_volume(project, name)
    if volume is None:
        return None

    # A volume that exists must be idle before its contents are inspected.
    require_inactive_volume(project, name)
    image = image_names(namespace)[0]
    if not local_image(project, image):
        raise TransferError(f"The {name} volume exists. Checking that it is empty needs the local image {image}. "
                            "Import the images first, then the volumes.")

    # Use the transfer image offline to inspect the volume without copying it.
    if volume_holds(project, namespace, name, paths):
        if paths:
            raise TransferError(f"The {name} volume already holds data in {', '.join(paths)}. Save it with loaf export if you "
                                "need it, then import with --replace.")
        raise TransferError(
            f"Import needs a new or empty {name} volume, but it holds data. Save it with loaf export if you need "
            f"it, then remove it with 'docker volume rm {name}'.")

    return volume


# Whether a volume, or any of the named paths in it, holds data. An empty folder of a named path does not count.
def volume_holds(project: Path, namespace: str, name: str, paths: Sequence[str] = ()) -> bool:
    script = 'for path do [ ! -e "$path" ] || find "$path" ! -type d -print -quit; done'
    entry = subprocess.check_output([
        *HELPER_RUN, "--read-only",
        "--mount", f"type=volume,source={name},target=/volume,readonly,volume-nocopy",
        "--entrypoint", *(("/bin/sh", image_names(namespace)[0], "-c", script, "loaf-volume", *(f"/volume/{path}" for path in paths))
                          if paths else ("find", image_names(namespace)[0], "/volume", "-mindepth", "1", "-print", "-quit")),
    ], cwd=project)
    return bool(entry.strip())


# Preflight a restore target that the restore replaces: it must be idle, but it may hold data.
def replaceable_volume(project: Path, namespace: str, name: str) -> dict | None:
    """The existing volume's record, or None when restore will create the volume."""
    volume = existing_volume(project, name)
    if volume is None:
        return None
    require_inactive_volume(project, name)
    image = image_names(namespace)[0]
    if not local_image(project, image):
        raise TransferError(f"The {name} volume exists. Replacing it needs the local image {image}. "
                            "Import the images first, then the volumes.")
    return volume


# The arguments of the stash, rollback and commit scripts for a volume: all of it, or only the named paths.
def _volume_mode(namespace: str, name: str, paths: Sequence[str]) -> tuple[str, ...]:
    key = name.removeprefix(f"{namespace}-")
    return ("paths", *paths) if paths else ("all", *SUBPATH_MOUNTS.get(key, ()))


def _volume_script(project: Path, namespace: str, name: str, script: str, *arguments: str) -> None:
    subprocess.run([
        *HELPER_RUN, "--read-only",
        "--mount", f"type=volume,source={name},target=/volume,volume-nocopy",
        "--entrypoint", "/bin/sh", image_names(namespace)[0], "-c", script, "loaf-volume", *arguments,
    ], cwd=project, check=True, capture_output=True, start_new_session=True)


# Move what a volume holds aside into a hidden folder of the same volume; the restored data takes its place.
def stash_volume(project: Path, namespace: str, name: str, stash: str, paths: Sequence[str] = ()) -> None:
    print(f"  Keep the current {name} aside", file=sys.stderr, flush=True)
    _volume_script(project, namespace, name, STASH_VOLUME, stash, *_volume_mode(namespace, name, paths))


# Put the stashed contents of a volume back and remove what the failed restore wrote.
def rollback_volume(project: Path, namespace: str, name: str, stash: str, paths: Sequence[str] = ()) -> None:
    _say(f"  Put {name} back")
    _volume_script(project, namespace, name, ROLLBACK_VOLUME, stash, *_volume_mode(namespace, name, paths))


# Declare the restore of a volume complete; its replaced contents are never put back from now on.
def commit_volume(project: Path, namespace: str, name: str, stash: str) -> None:
    _volume_script(project, namespace, name, COMMIT_VOLUME, stash)


# Remove the hidden folder with the replaced contents.
def drop_volume(project: Path, namespace: str, name: str, stash: str) -> None:
    _volume_script(project, namespace, name, DROP_VOLUME, stash)


# Unpack what a filled volume lacks into a hidden folder of it; only place_added makes it visible.
def unpack_added(project: Path, namespace: str, kind: str, path: Path, stash: str,
                 on_advance: Callable[[int], None] | None = None) -> None:
    (key, directory), = MANAGED_VOLUMES[kind].items()
    command = [*HELPER_RUN, "--read-only", "-i",
               "--mount", f"type=volume,source={namespace}-{key},target=/transfer/{directory},volume-nocopy",
               "--entrypoint", "/bin/sh", image_names(namespace)[0], "-c", UNPACK_ADDED, "loaf-restore-volumes", stash]
    docker_archive(project, command, path, f"Add {path.name}", send=True, on_advance=on_advance)


# Declare what was unpacked complete; from now on it takes its place, also after an interruption.
def mark_added(project: Path, namespace: str, name: str, stash: str) -> None:
    _volume_script(project, namespace, name, MARK_ADDED, stash)


# Move the unpacked entries that the volume still lacks to their places.
def place_added(project: Path, namespace: str, name: str, stash: str) -> None:
    _volume_script(project, namespace, name, PLACE_ADDED, stash)


def drop_added(project: Path, namespace: str, name: str, stash: str) -> None:
    _volume_script(project, namespace, name, DROP_ADDED, stash)


# A message on the way back; a terminal that is gone must not stop it.
def _say(text: str) -> None:
    with suppress(OSError, ValueError):
        print(text, file=sys.stderr, flush=True)


# --- An import that was interrupted ---
# The note in the data folder names the volumes that a replacing import changes, for as long as it runs. A start and the next
# import find it after a power failure and put the data back.
def import_note(project: Path, namespace: str) -> Path:
    name = f".loaf-import-{namespace}.json"
    # loaf 0.15 kept the note beside the data folders.
    earlier = assets.storage_dir(project) / name
    return earlier if earlier.is_file() else assets.storage_dir(project) / assets.STATE_FOLDER / name


def _write_note(path: Path, content: dict) -> None:
    make_directory(path.parent)
    pending = path.with_name(path.name + ".new")
    with pending.open("w", encoding="utf-8") as output:
        json.dump(content, output)
    flush_to_disk(pending)
    pending.replace(path)
    flush_to_disk(path.parent)


@contextmanager
def noted_import(project: Path, namespace: str, stash: str, volumes: Sequence[tuple[str, Sequence[str]]],
                 created: Sequence[str], added: Sequence[str] = ()):
    """Keep the note while the block replaces the volumes. The block sets the yielded dictionary's keep when something is
    left to do for recover_import."""
    path = import_note(project, namespace)
    state: dict = {"keep": False}
    state["note"] = {"stash": stash, "volumes": [[name, list(paths)] for name, paths in volumes], "created": list(created),
                       "added": list(added)}
    _write_note(path, state["note"])
    try:
        yield state
    finally:
        if not state["keep"]:
            path.unlink(missing_ok=True)


# The hidden folders of replacing restores in a volume.
def _stashes(project: Path, namespace: str, name: str) -> list[str]:
    return subprocess.check_output([
        *HELPER_RUN, "--read-only",
        "--mount", f"type=volume,source={name},target=/volume,readonly,volume-nocopy",
        "--entrypoint", "find", image_names(namespace)[0], "/volume", "-mindepth", "1", "-maxdepth", "1", "-type", "d",
        "-name", STASH_PREFIX + "*", "-printf", "%f\\n",
    ], cwd=project).decode().split()


# A helper container of the interrupted import ends by itself once its input is gone.
def _wait_for_helpers(project: Path, volume: str, limit: float = 30) -> None:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        labels = subprocess.check_output(
            ["docker", "ps", "--filter", f"volume={volume}", "--format", '[{{.Label "com.docker.compose.service"}}]'],
            cwd=project).decode().split()
        if "[]" not in labels:
            return
        time.sleep(0.5)


def recover_import(project: Path, namespace: str,
                   luntu_lock: Callable[[], AbstractContextManager] | None = None) -> bool:
    """Undo a replacing import that was interrupted, or finish its cleanup when all of its data was in place. The caller
    holds the project lock. Returns whether there was one."""
    path = import_note(project, namespace)
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
        stash, volumes, created = note["stash"], [(name, tuple(paths)) for name, paths in note["volumes"]], note["created"]
        added = note.get("added", [])
    except FileNotFoundError:
        return False
    except (ValueError, KeyError, TypeError) as exc:
        raise TransferError(f"{path} describes an interrupted import, but it cannot be read ({exc}).") from None
    _say("An earlier import was interrupted. Put back the data that it was replacing.")
    try:
        volumes = [(name, paths) for name, paths in volumes if existing_volume(project, name) is not None]
        added = [name for name in added if existing_volume(project, name) is not None]
        if volumes or added:
            require_helper_image(project, namespace)
        for name in dict.fromkeys((*(name for name, _ in volumes), *added, *created)):
            _wait_for_helpers(project, name)
            require_inactive_volume(project, name)
        complete = note.get("complete") is True or any({f"{stash}.done", f"{stash}.added"} & set(_stashes(project, namespace, name))
                       for name in dict.fromkeys((*(name for name, _ in volumes), *added)))
        with interrupts.held():
            for name, paths in volumes:
                with (luntu_lock() if luntu_lock is not None and name == luntu.volume_name(namespace)
                      else nullcontext()):
                    if complete:
                        drop_volume(project, namespace, name, stash)
                    else:
                        rollback_volume(project, namespace, name, stash, paths)
            for name in added:
                (place_added if complete else drop_added)(project, namespace, name, stash)
            for name in () if complete else created:
                if existing_volume(project, name) is not None:
                    subprocess.run(["docker", "volume", "rm", name], cwd=project, check=True, capture_output=True)
            path.unlink(missing_ok=True)
    except (TransferError, subprocess.CalledProcessError) as exc:
        detail = (exc.stderr or b"").decode(errors="replace").strip() if isinstance(exc, subprocess.CalledProcessError) else ""
        raise TransferError(
            f"An earlier import was interrupted and its data could not be put back: {detail or exc} The data is safe in "
            f"hidden folders ({stash}) of {', '.join(dict.fromkeys([*dict(volumes), *added])) or 'no volume'}. Remove the obstacle, for "
            "example with 'loaf stop', and run the command again.") from exc
    _say("The interrupted import had finished; its leftovers are removed." if complete else
         "The data is back as it was before the interrupted import.")
    return True


# Without a note, nothing tells which data in the volume is the old one. Never replace it then.
def refuse_leftovers(project: Path, namespace: str, volumes: Sequence[str]) -> None:
    for name in volumes:
        if found := _stashes(project, namespace, name):
            image, folder = image_names(namespace)[0], found[0]
            shell = f"docker run --rm -it -v {name}:/volume -w /volume --entrypoint /bin/sh {image}"
            raise TransferError(
                f"{name} still holds the folder {folder} with data that an interrupted import had moved aside. Nothing was "
                f"changed. Stop the services and open the volume with\n  {shell}\n"
                f"To go back to the old data, compare it with what is beside it, and move the contents of {folder} to their "
                f"places in /volume. To keep the present data, delete {folder}. Then import again.")


# Roll back only volumes created by this restore.
@contextmanager
def remove_volumes_on_failure(project: Path, created: Sequence[str], targets: Sequence[str], *, replaced: Container[str] = (),
                              kept: Container[str] = ()):
    """Remove the created volumes when the block fails; volumes that existed before the restore stay as they are. kept
    names the replaced volumes, among replaced, whose earlier data could not be put back, which the block reported already."""
    try:
        yield
    except BaseException:
        _say("Import failed. Roll back the volumes this import created.")

        for name in created:
            # Without an answer from Docker, the removal below reports why the volume stays.
            with suppress(OSError, subprocess.CalledProcessError):
                if existing_volume(project, name) is None:
                    continue
            result = subprocess.run(["docker", "volume", "rm", name], cwd=project, capture_output=True, text=True)
            detail = (result.stderr or "").strip().splitlines()
            _say(f"  Removed {name}." if result.returncode == 0 else
                 f"  Could not remove {name}: {detail[-1] if detail else 'docker volume rm failed'}. "
                 f"Remove it with 'docker volume rm {name}' before the next import.")

        for name in targets:
            if name not in created and name not in kept:
                if name in replaced:
                    print(f"  {name} was put back as it was before the import.", file=sys.stderr, flush=True)
                else:
                    print(f"  {name} existed before the import and stays.", file=sys.stderr, flush=True)

        raise


# Build the helper container that streams one tar for named volumes.
def volume_command(*, restore: bool = False, namespace: str = config.DEPLOYMENT,
                   volumes: dict[str, str] | None = None, paths: Sequence[str] = (), merge: bool = False,
                   skip: Sequence[str] = ()) -> list[str]:
    """Stream named volumes as one tar whose top-level directories name the volumes; paths takes only these of them, one
    that ends with / as the empty folder, and skip leaves these out."""
    volumes = volume_names(namespace) if volumes is None else volumes
    command = [*HELPER_RUN, "--read-only"]
    if restore:
        command.append("-i")

    # Restore mounts volumes writable; backup mounts them read-only.
    for volume, directory in volumes.items():
        mount = f"type=volume,source={volume},target=/transfer/{directory},volume-nocopy"
        command += ["--mount", mount if restore else mount + ",readonly"]

    image = image_names(namespace)[0]
    if restore and merge:
        return command + ["--entrypoint", "/bin/sh", image, "-c", RESTORE_MERGE, "loaf-restore-volumes"]
    if restore:
        keep = [*dict.fromkeys(item for volume in volumes
                               for item in SUBPATH_MOUNTS.get(volume.removeprefix(f"{namespace}-"), ()))]
        return command + ["--env", f"LOAF_KEEP={' '.join(keep)}", "--env", f"LOAF_SKIP={' '.join(skip)}", "--entrypoint", "/bin/sh", image, "-c",
                          RESTORE_VOLUMES, "loaf-restore-volumes",
                          *(f"/transfer/{directory}" for directory in volumes.values())]
    selected = [*volumes.values()]
    if paths:
        folders = [PurePosixPath(path) for path in paths if path.endswith("/")]
        parents = dict.fromkeys(parent.as_posix() for path in paths for parent in reversed(PurePosixPath(path).parents)
                                if parent.parts)
        selected = ["--no-recursion", *parents, *(folder.as_posix() for folder in folders),
                    *(("--recursion", *whole) if (whole := [path for path in paths if not path.endswith("/")]) else ())]
        # Some selected paths, such as the exported accounts file, exist only after a first start. Missing ones stay
        # out without failing the export; the parent directory still records the volume.
        return command + ["--entrypoint", "tar", image, "--ignore-failed-read", "--warning=no-failed-read",
                          "-cf", "-", "-C", "/transfer", *selected]
    return command + ["--entrypoint", "tar", image, "-cf", "-", "-C", "/transfer",
                      *(("--anchored", *(f"--exclude={path}" for path in skip)) if skip else ()), *selected]


# Save the volumes of a type whose services keep secrets of loaf among their data, without these secrets.
def save_service_volumes(project: Path, namespace: str, kind: str, volumes: dict[str, str], path: Path, *,
                         on_advance: Callable[[int], None] | None = None) -> None:
    database = SERVICE_DATABASES[kind]
    skip = (*SECRET_PATHS.get(kind, ()), *(database + suffix for suffix in ("", "-wal", "-shm", "-journal")))
    docker_archive(project, volume_command(namespace=namespace, volumes=volumes, skip=skip), path, f"Save {path.name}",
                   on_advance=on_advance)
    folder = PurePosixPath(database).parts[0]
    volume = next(name for name, directory in volumes.items() if directory == folder)
    # The copy lives in the helper's own file system, which ends with it: a chat database can be too large for memory.
    command = [*HELPER_RUN,
               "--mount", f"type=volume,source={volume},target=/transfer/{folder},volume-nocopy,readonly",
               "--entrypoint", "python3", image_names(namespace)[2], "-c", CLEAN_DATABASE, kind, "/transfer", database]
    with (docker_stream(project, command, f"Add {database} without secrets") as stream,
          tarfile.open(fileobj=stream, mode="r|") as cleaned, tarfile.open(path, "a") as target):
        for member in cleaned:
            target.addfile(member, cleaned.extractfile(member))


# Copy a pipe block by block so progress follows the actual transfer.
def copy_payload(read: Callable[[int], bytes], destination, progress: Progress) -> None:
    while block := read(COPY_BUFFER):
        interrupts.check()
        if destination is not None:
            destination.write(block)
        progress.advance(len(block))


# A helper that writes to loaf goes on when loaf stops reading, and keeps its volume in use: tar ignores the signals that it
# gets as the first process of its container. So it runs under a name by which a failure ends it.
@contextmanager
def _named_helper(project: Path, command: list[str]):
    """Yield the command with the name."""
    if tuple(command[:2]) != ("docker", "run"):
        yield command
        return
    name = f"loaf-helper-{os.urandom(6).hex()}"
    try:
        yield ["docker", "run", "--name", name, *command[2:]]
    except BaseException:
        with interrupts.held(), suppress(OSError):
            subprocess.run(["docker", "rm", "--force", name], cwd=project, check=False, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        raise


# Run a Docker helper while preserving its diagnostics for failures (RST-7).
def docker_archive(project: Path, command: list[str], path: Path, label: str, *, send: bool = False,
                   on_advance: Callable[[int], None] | None = None) -> None:
    # A send knows its size up front; a receive discovers bytes as they arrive.
    total = path.stat().st_size if send else None
    # Preserve Docker diagnostics without letting them overwrite the live bar.
    with TemporaryFile() as log:
        try:
            with (
                Progress(f"  {label}", total, docker=True, on_advance=on_advance,
                         kind="docker-load" if send else "docker-save") as progress,
                path.open("rb" if send else "wb", buffering=COPY_BUFFER) as payload,
                nullcontext(command) if send else _named_helper(project, command) as started,
                subprocess.Popen(
                    started, cwd=project, stdin=subprocess.PIPE if send else subprocess.DEVNULL,
                    stdout=log if send else subprocess.PIPE, stderr=log,
                    # Ctrl+C and a closing terminal reach loaf alone; the helper ends with its input, before the way back.
                    start_new_session=send,
                ) as process,
            ):

                if send:
                    try:
                        with present(process.stdin) as pipe:
                            copy_payload(payload.read, pipe, progress)
                    except BrokenPipeError:
                        # Docker can reject an archive before reading stdin.
                        # Let its exit status and diagnostics explain why.
                        pass
                else:
                    with cast(BufferedReader, process.stdout) as pipe:
                        # Report available pipe data without waiting for a full buffer.
                        copy_payload(pipe.read1, payload, progress)

                if status := process.wait():
                    raise subprocess.CalledProcessError(status, command)
        finally:
            log.seek(0)
            for line in log:
                sys.stderr.write("    " + line.decode("utf-8", errors="replace"))
            sys.stderr.flush()


# Read the standard output of a Docker helper as it arrives, without a copy on disk.
@contextmanager
def docker_stream(project: Path, command: list[str], label: str):
    """Yield the helper's output as a stream that counts bytes for the progress line. A failing helper raises after
    the block, with its diagnostics shown; a failing block ends the helper."""
    with TemporaryFile() as log:
        try:
            with (
                Progress(f"  {label}", None, docker=True, kind="docker-save") as progress,
                _named_helper(project, command) as started,
                subprocess.Popen(started, cwd=project, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=log) as process,
            ):
                with cast(BufferedReader, process.stdout) as pipe:
                    yield TrackedStream(pipe, progress)
                    # A tar reader stops at its end marker; the helper must still be able to finish writing.
                    copy_payload(pipe.read1, None, progress)

                if status := process.wait():
                    raise subprocess.CalledProcessError(status, command)
        finally:
            log.seek(0)
            for line in log:
                sys.stderr.write("    " + line.decode("utf-8", errors="replace"))
            sys.stderr.flush()


# Normalize a Modelfile so semantic equality ignores formatting and comments.
def modelfile_definition(data: bytes) -> tuple[list[tuple[str, str, str]], dict[str, list[str]]]:
    """Compare saved commands while ignoring comments and parameter key order."""
    commands = []
    parameters: dict[str, list[str]] = {}
    lines = iter(data.decode("utf-8").replace("\r\n", "\n").split("\n"))

    # Skip blank and comment lines before interpreting instructions.
    for line in lines:
        words = line.strip().split(maxsplit=1)
        if not words or words[0].startswith("#"):
            continue
        if len(words) != 2:
            raise ValueError("Expected a Modelfile instruction and value.")
        instruction, value = words
        instruction = instruction.upper()
        qualifier = ""
        if instruction in ("PARAMETER", "MESSAGE"):
            qualifier, value = value.split(maxsplit=1)

        # Quoted values may span lines and may use triple quotes.
        if value.startswith('"'):
            quote = '"""' if value.startswith('"""') else '"'
            value = value[len(quote):]
            while not value.endswith(quote):
                continuation = next(lines, None)
                if continuation is None:
                    raise ValueError("Unclosed quoted Modelfile value.")
                value += "\n" + continuation
            value = value[:-len(quote)]
        if instruction == "PARAMETER":
            parameters.setdefault(qualifier, []).append(value)
        else:
            commands.append((instruction, qualifier, value))

    return commands, parameters


# Compare saved recipes against Ollama's current registrations.
def check_backup_modelfiles(project: Path, models: Path, staging: Path, namespace: str) -> list[str]:
    """Compare the saved Modelfiles in a model snapshot with Ollama's current definitions."""
    prefix = PurePosixPath("config")
    blobs = PurePosixPath("/ollama/models/blobs")
    problems = []

    # Index the whole snapshot first, then resolve the blobs its recipes name.
    with tarfile.open(models, "r:") as snapshot:
        entries = {PurePosixPath(member.name): member for member in snapshot}
        recipes = {}

        for path, member in entries.items():
            if not path.is_relative_to(prefix) or path.suffix != ".model" or member.isdir():
                continue
            model = path.relative_to(prefix).as_posix().removesuffix(".model")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*(?:/[A-Za-z0-9][A-Za-z0-9_.:-]*)*", model):
                problems.append(f"{path}: invalid model name.")
                continue
            if not member.isfile():
                problems.append(f"{path}: expected a regular Modelfile.")
                continue
            try:
                with member_data(snapshot, member) as recipe:
                    commands, parameters = modelfile_definition(recipe.read())
            except ValueError as exc:
                problems.append(f"{path}: {exc}")
                continue

            # FROM, ADAPTER and DRAFT may reference content-addressed blobs.
            for instruction, _, value in commands:
                target = PurePosixPath(value)
                if instruction in ("FROM", "ADAPTER", "DRAFT") and target.is_relative_to(blobs):
                    blob = entries.get(PurePosixPath("models/blobs", target.name))
                    if blob is None or not (blob.isfile() or blob.islnk()):
                        problems.append(f"{path}: missing model blob {target.name}.")
            recipes[model] = commands, parameters

    if not recipes:
        return problems

    # Ask Ollama to render current definitions into a temporary tar.
    current = staging / "modelfiles.tar"
    volume = f"{namespace}-models"
    command = [
        *HELPER_RUN, "--read-only",
        "--tmpfs", "/tmp", "--mount", f"type=volume,source={volume},target=/ollama,volume-nocopy,readonly",
        "--entrypoint", "/bin/bash", image_names(namespace)[1], "-c", SHOW_SAVED_MODELFILES,
        "loaf-check-modelfiles", *recipes,
    ]

    try:
        docker_archive(project, command, current, "Check saved Modelfiles")
        with tarfile.open(current, "r:") as definitions:
            cached = {PurePosixPath(member.name): member for member in definitions if member.isfile()}
            for model, saved in recipes.items():
                name = PurePosixPath(model + ".model")
                if name not in cached:
                    problems.append(f"{prefix / name}: Ollama could not read the current registration.")
                    continue
                try:
                    with member_data(definitions, cached[name]) as recipe:
                        current_definition = modelfile_definition(recipe.read())
                except ValueError as exc:
                    problems.append(f"{prefix / name}: could not compare the current Ollama definition ({exc}).")
                    continue
                if current_definition != saved:
                    problems.append(f"{prefix / name}: differs from the current Ollama definition. "
                                    f"Save the current one with 'loaf model export {model} --to DIR'.")
    except (OSError, subprocess.CalledProcessError, tarfile.TarError):
        problems.append("Could not compare saved Modelfiles with the model store.")
    finally:
        current.unlink(missing_ok=True)

    return problems


# Read a docker image save archive once and collect tags by platform.
def saved_image_tags(source, label: str | None = None, *, identities: dict | None = None) -> dict[str, set[str]]:
    """Return each image tag in a docker image save archive with its platforms, reading the archive once. identities
    also receives each tag's image identities with their platforms.

    docker image save writes manifest.json after the blobs it names, so small files stay in memory.
    """
    label = member_label(source, label)
    small = SmallFiles(label)

    # docker save writes manifest.json after the blobs it names; buffer small members.
    with tar_stream(source) as images:
        for member in images:
            small.add(images, member)

    try:
        platforms: dict = {}
        for image in json.loads(small["manifest.json"]):
            packed_config = small[image["Config"]]
            platform = json.loads(packed_config)
            fields = [platform["os"], platform["architecture"]]
            if platform.get("variant"):
                fields.append(platform["variant"])
            for tag in image["RepoTags"] or ():
                target = "/".join(fields)
                platforms.setdefault(tag, set()).add(target)
                if identities is not None:
                    identity = mcpo.image_identity(platform["rootfs"]["diff_ids"])
                    identities.setdefault(tag, {})[identity] = target
    except (AttributeError, KeyError, ValueError, TypeError) as exc:
        raise TransferError(f"Invalid Docker image manifest in {label}.") from exc

    return platforms


# Reject image sets from another namespace or from services that the archive does not record.
def check_image_tags(platforms: dict[str, set[str]], namespace: str, *, skip_mcpo: bool = False,
                     skip_web_search: bool = False) -> dict[str, set[str]]:
    """Any subset of the namespace's images may be archived, the Ollama and Open WebUI images too. An import
    warns about core images that nothing provides; see missing_core_images."""
    allowed = set(image_names(namespace, include_terminal=True, include_mcpo=not skip_mcpo,
                              include_web_search=not skip_web_search, include_insight=True))
    if not platforms.keys() <= allowed:
        raise TransferError(
            f"Export image tags {', '.join(sorted(platforms))} do not match namespace {namespace}. Select the "
            "matching --namespace, or import the images with the loaf release that created the export.")
    return platforms


# Keep links inside their volume, except home links the chat container resolves.
def volume_link(name: PurePosixPath, linkname: str) -> bool:
    """Whether a symbolic link stays in its volume. An account folder of users must not be a link, because
    Docker would then mount another folder as the account's home. Inside a home, absolute links take their
    meaning from the chat container, as in a Python virtualenv."""
    target = link_target(name, linkname)
    inside = target is not None and target.parts[:1] == name.parts[:1]
    if name.parts[0] == "users":
        return len(name.parts) > 2 and (inside or PurePosixPath(linkname).is_absolute())
    return inside


# Validate volume tars before extraction: paths, types, links and completeness.
def validate_volume_payload(source, volumes: set[str], label: str | None = None, *, inspect=None,
                            allowed: Callable[[PurePosixPath], bool] = lambda name: True) -> None:
    """Accept only the named volume directories, each present, with links that stay in their volume."""
    label = member_label(source, label)

    # Track top-level directories so every requested volume is present.
    missing = set(volumes)
    entries, links, targets = set(), set(), set()

    with tar_stream(source) as archive:
        for member in archive:
            name = PurePosixPath(member.name)
            if (not name.parts or name.parts[0] not in volumes or ".." in name.parts or name in entries
                    or not allowed(name)):
                raise TransferError(f"Unexpected path in {label}: {member.name!r}")
            if (member.ischr() or member.isblk() or (len(name.parts) == 1 and not member.isdir())
                    or (inspect is not None and not (member.isfile() or member.isdir()))):
                raise TransferError(f"Unexpected file type in {label}: {member.name!r}")
            if inspect is not None:
                inspect(archive, member, name)
            entries.add(name)
            if len(name.parts) == 1:
                missing.discard(name.name)
            if member.issym() or member.islnk():
                links.add(name)
            if member.issym() and not volume_link(name, member.linkname):
                raise TransferError(f"Invalid symbolic link in {label}: {member.name!r}")
            if member.islnk():
                target = PurePosixPath(member.linkname)
                if not target.parts or target.parts[0] != name.parts[0] or ".." in target.parts:
                    raise TransferError(f"Invalid hard link in {label}: {member.name!r}")
                targets.add(target)

    # No archived path may pass through a link that could redirect extraction.
    if any(not links.isdisjoint(entry.parents) for entry in entries | targets):
        raise TransferError(f"A path in {label} traverses an archived link.")
    if missing:
        raise TransferError(f"{label} is missing data for {', '.join(sorted(missing))}.")


# Verify the MCPO volume's key, state and prepared generations.
def validate_mcpo_payload(source) -> dict[str, str]:
    """Return the verified prepared generation IDs and their runtime image IDs."""
    entries, metadata, definitions, executables = {}, {}, {}, {}
    key_valid = state_valid = False

    # Collect metadata and validate special members while the volume is scanned.
    def inspect(archive, member, name):
        nonlocal key_valid, state_valid
        parts = name.parts
        if member.isfile():
            entries[name] = member.mode
        if parts == ("mcpo", "state"):
            state_valid = member.isdir() and member.uid == 10000 and member.mode & 0o077 == 0
        if parts == ("mcpo", "key"):
            key_valid = (member.isfile() and member.uid == 10000 and member.mode & 0o077 == 0
                         and re.fullmatch(rb"[0-9a-f]{64}\n", archive.extractfile(member).read(66)) is not None)
        if parts[:2] != ("mcpo", "prepared") or len(parts) < 4 or not re.fullmatch(r"[0-9a-f]{64}", parts[2]):
            return
        generation = parts[2]
        if len(parts) == 4 and parts[-1] in ("ready.json", "definition.json"):
            if not member.isfile() or member.size > mcpo.LIMIT:
                raise TransferError("Invalid MCPO preparation metadata in tools.tar.")
            content = archive.extractfile(member).read()
            if parts[-1] == "ready.json":
                metadata[generation] = json.loads(content)
            else:
                definitions[generation] = mcpo.parse(content)
        if len(parts) == 6 and parts[3] == "tools" and parts[-1] == "entrypoint.json":
            if not member.isfile() or member.size > mcpo.LIMIT:
                raise TransferError("Invalid MCPO entry point in tools.tar.")
            executables[generation, parts[4]] = json.loads(archive.extractfile(member).read())

    # First validate the volume shape and gather metadata by name.
    try:
        validate_volume_payload(source, {"mcpo"}, "tools.tar", inspect=inspect)

        # A usable MCPO volume needs its key, state directory and one generation.
        if not key_valid or not state_valid or not metadata or metadata.keys() != definitions.keys():
            raise ValueError("missing a protected key, state directory or prepared generation")

        # Each generation must match its definition, image and prepared tools.
        verified = {}
        for identity, details in metadata.items():
            image = details["image"]
            definition = definitions[identity]
            if (details["generation"] != identity or not re.fullmatch(r"sha256:[0-9a-f]{64}", image)
                    or mcpo.generation(definition, image) != identity):
                raise ValueError("generation identity does not match its definition and image")
            root = PurePosixPath("mcpo", "prepared", identity)
            for alias, server in definition["mcpServers"].items():
                tool = root / "tools" / alias
                if server["command"] == "uvx":
                    python = tool / "venv/bin/python"
                    if not (entries.get(python, 0) & 0o111 and tool / "venv/pyvenv.cfg" in entries
                            and tool / "requirements.txt" in entries):
                        raise ValueError(f"missing or invalid prepared Python environment for {alias}")
                else:
                    script = root / executables.get((identity, alias), "")
                    if not script.is_relative_to(tool / "node_modules") or script not in entries:
                        raise ValueError(f"missing or invalid prepared executable for {alias}")
            verified[identity] = image

        return verified
    except (ValueError, TypeError, KeyError) as exc:
        raise TransferError(f"Invalid MCPO volume in the export: {exc}.") from exc


# Cross-check the MCPO definition with prepared generations and saved images.
def check_mcpo_members(checked: dict, namespace: str) -> set[str]:
    if "tools.tar" not in checked:
        return set()

    generations = checked["tools.tar"]
    definition = checked[MCPO_DEFINITION]
    matching = {image for identity, image in generations.items() if mcpo.generation(definition, image) == identity}
    if "images.tar" in checked:
        matching &= set(checked["images.tar"][1].get(mcpo.image_name(namespace), {}))

    if not matching:
        raise TransferError("The export has no prepared MCPO generation for its selected definition and image.")

    return matching


# Stream the store without copying it first: tar reads the manifests and saved Modelfiles before the immutable,
# content-addressed blobs they name. A blob removed while tar runs fails the backup instead of a later restore.
SNAPSHOT_MODELS = """\
set -eu
cd /ollama
if [ ! -d models ]; then
    mkdir -p /tmp/empty/models
    exec tar -cf - -C /tmp/empty models
fi
{
    find models -path models/blobs -prune -o -print0
    if [ -d config ]; then find config ! -name '*.model.tmp.*' -print0; fi
    if [ -d models/blobs ]; then find models/blobs ! -name '*-partial*' -print0; fi
} | tar -cf - --no-recursion --null -T -
"""

# Unpack into a scratch directory in the volume itself, so that new blobs move into place by rename instead of a
# second copy. Existing blobs are content-addressed and stay. --delete-delay mirrors the archive.
IMPORT_MODELS = """\
set -eu
command -v rsync >/dev/null && command -v ollama-version-guard >/dev/null || {
    echo 'Run loaf build to update the transfer image.' >&2
    exit 1
}
mkdir -p /ollama/models/blobs /ollama/config
scratch=$(mktemp -d /ollama/.loaf-transfer.XXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
tar -xpf - -C "$scratch"
mkdir -p "$scratch/models/blobs" "$scratch/config"
# Refuse models of a newer Ollama before they reach the volume.
ollama-version-guard "$scratch/config"
ollama-version-guard /ollama/config
find "$scratch/models/blobs" -maxdepth 1 -type f ! -name '*-partial*' -exec basename -a -- {} + > "$scratch/blobs.list"
find "$scratch/models/blobs" -maxdepth 1 -type f ! -name '*-partial*' -exec sh -c '
    for blob do
        target=/ollama/models/blobs/${blob##*/}
        [ -e "$target" ] || mv -- "$blob" "$target"
    done' loaf-move-blobs {} +
rsync -a --checksum "$@" --temp-dir="$scratch" --exclude=ollama-version -- "$scratch/config/" /ollama/config/
# Publish complete manifests before deleting any blobs that old manifests use.
rsync -a --checksum "$@" --temp-dir="$scratch" --exclude=/blobs/ -- "$scratch/models/" /ollama/models/
if [ "$#" -gt 0 ]; then
    # Mirror the blobs as well, including interrupted downloads.
    find /ollama/models/blobs -maxdepth 1 -type f -exec sh -c '
        list=$1
        shift
        for blob do
            grep -qxF -- "${blob##*/}" "$list" || rm -f -- "$blob"
        done' loaf-delete-blobs "$scratch/blobs.list" {} +
fi
"""


# Resolve a digest to an archived blob, rejecting malformed or missing blobs.
def model_blob(entries: dict[PurePosixPath, tarfile.TarInfo], digest: str) -> tarfile.TarInfo:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Invalid blob digest.")
    blob = entries.get(PurePosixPath("models", "blobs", digest.replace(":", "-")))
    if blob is None or not blob.isfile():
        raise ValueError(f"Missing or incomplete blob {digest}.")
    return blob


# Decode a small manifest and verify it against its blob digest.
def read_model_manifest(files: SmallFiles, member: tarfile.TarInfo, digest: str | None = None) -> dict:
    if member.size > SMALL_FILE:
        raise ValueError("Model manifest exceeds 1 MiB.")

    data = files[member.name]
    if digest is not None and "sha256:" + sha256(data).hexdigest() != digest:
        raise ValueError(f"Manifest blob digest mismatch for {digest}.")

    definition = json.loads(data)
    if not isinstance(definition, dict):
        raise ValueError("Expected a model manifest object.")

    return definition


# Check every layer's blob exists and has the declared size.
def validate_model_layers(entries: dict[PurePosixPath, tarfile.TarInfo], definition: dict) -> None:
    for layer in (definition["config"], *definition["layers"]):
        digest = layer["digest"]
        blob = model_blob(entries, digest)
        if type(layer["size"]) is not int or blob.size != layer["size"]:
            raise ValueError(f"Missing or incomplete blob {digest}.")


# Validate a model snapshot in one pass, including manifests and blobs.
def validate_model_archive(source, label: str | None = None) -> None:
    """Check a model snapshot in one pass: its paths, and each manifest's blobs with their sizes."""
    small = SmallFiles(member_label(source, label))
    entries = {}
    manifests = []

    # Collect entries first so parent and blob checks can see the whole archive.
    with tar_stream(source) as archive:
        for member in archive:
            name = PurePosixPath(member.name)
            # A v2 tag path ends in registry/namespace/model/tag.
            v2_manifest = name.parts[:2] == ("models", "manifests-v2") and len(name.parts) == 6
            if (not name.parts or name.parts[0] not in ("models", "config") or ".." in name.parts
                    or "\\" in member.name or name in entries
                    or not (member.isdir() or member.isfile() or (v2_manifest and member.issym()))):
                raise TransferError(f"Unexpected model archive member: {member.name!r}")
            if not member.isdir() and len(name.parts) == 1:
                raise TransferError(f"Expected a directory for {member.name!r}.")
            entries[name] = member

            # Only v2 tags are links; other manifests are regular files.
            if (v2_manifest and not member.isdir()) or (member.isfile() and name.parts[:2] == ("models", "manifests")):
                manifests.append((name, member))
            if name.parts[:2] in (("models", "manifests"), ("models", "manifests-v2"), ("models", "blobs")):
                small.add(archive, member)

    # The store must at least contain its models directory.
    if PurePosixPath("models") not in entries:
        raise TransferError("The model archive is missing the models directory.")

    # Every parent must be a directory, so extraction cannot write through a file.
    for name in entries:
        for parent in name.parents:
            if parent in entries and not entries[parent].isdir():
                raise TransferError(f"Model archive member {str(name)!r} has a non-directory parent {str(parent)!r}.")

    for name, manifest in manifests:
        try:
            if manifest.issym():
                filename = PurePosixPath(manifest.linkname).name
                expected = posixpath.relpath(f"models/blobs/{filename}", name.parent.as_posix())
                if not filename.startswith("sha256-") or manifest.linkname != expected:
                    raise ValueError("Expected a relative link to a manifest blob.")
                digest = filename.replace("-", ":", 1)
                definition = read_model_manifest(small, model_blob(entries, digest), digest)
            else:
                definition = read_model_manifest(small, manifest)

            if definition.get("mediaType") == MANIFEST_LIST_TYPE:
                children = definition["manifests"]
                if not isinstance(children, list) or not children:
                    raise ValueError("Expected a non-empty manifest list.")
                for child in children:
                    if not isinstance(child, dict):
                        raise ValueError("Expected a child manifest object.")
                    if "digest" in child:
                        digest = child["digest"]
                        child = read_model_manifest(small, model_blob(entries, digest), digest)
                    validate_model_layers(entries, child)
            else:
                validate_model_layers(entries, definition)
        except (KeyError, TypeError, ValueError) as exc:
            raise TransferError(f"Invalid model manifest {manifest.name!r}. {exc}") from exc


# Build the model snapshot or import command, refusing unsafe consumers.
def model_volume_command(project: Path, namespace: str, *, restore: bool = False, delete: bool = False) -> list[str]:
    volume = f"{namespace}-models"
    if not restore:
        subprocess.check_output(["docker", "volume", "inspect", volume], cwd=project)

    # Only the serving containers of this namespace may hold the volume.
    consumers = subprocess.check_output([
        "docker", "ps", "--filter", f"volume={volume}", "--format",
        '{{.Label "com.docker.compose.project"}}/{{.Label "com.docker.compose.service"}}',
    ], cwd=project).decode().splitlines()
    serving = {f"{namespace}/ollama-{profile}" for profile in ("connected", "offline")}
    if len(consumers) > 1 or any(consumer not in serving for consumer in consumers):
        raise TransferError(f"The {volume} volume is in use by another container. Stop it before transferring models.")

    # Restore imports writable; backup snapshots the model store read-only.
    mount = f"type=volume,source={volume},target=/ollama,volume-nocopy"
    command = [*HELPER_RUN, "--read-only"]
    if restore:
        command += ["-i"]
    else:
        mount += ",readonly"
        command += ["--tmpfs", "/tmp"]

    command += [
        "--mount", mount, "--entrypoint", "/bin/sh", image_names(namespace)[0], "-c",
        IMPORT_MODELS if restore else SNAPSHOT_MODELS,
    ]
    if delete:
        command += ["loaf-model-import", "--delete-delay"]

    return command


# --- Terminal user volume: every account's /home/user folder ---

# Keep provisioner resource names together under one namespace prefix.
def workspace_prefix(namespace: str) -> str:
    """The provisioner names its containers, networks and user volume with this prefix."""
    return f"{namespace}-terminal-"


# The users volume holds one account folder per chat user.
def terminal_volume(namespace: str) -> str:
    """The provisioner's user volume. Each chat container mounts only its account's folder of it."""
    return f"{namespace}-terminals"


# Labels identify the provisioner's ownership for safe volume checks.
def terminal_volume_labels(namespace: str) -> dict[str, str]:
    return {WORKSPACE_PROJECT_LABEL: namespace, TERMINAL_USERS_LABEL: "true"}


# Reuse only a volume with exactly the expected ownership labels.
def terminal_volume_exists(project: Path, namespace: str) -> bool:
    name = terminal_volume(namespace)
    listed = subprocess.check_output(["docker", "volume", "ls", "--quiet", "--filter", f"name={name}"], cwd=project)
    if name not in listed.decode().split():
        return False

    volume, = json.loads(subprocess.check_output(["docker", "volume", "inspect", name], cwd=project))
    if (volume["Labels"] or {}) != terminal_volume_labels(namespace):
        raise TransferError(f"The terminal user volume {name} does not match the deployment's ownership labels.")

    return True


# Reject a volume whose ownership or storage settings differ.
def check_volume_settings(volume: dict, labels: dict[str, str], driver: str, options: dict[str, str]) -> None:
    if (volume["Labels"] or {}) != labels or volume["Driver"] != driver or (volume["Options"] or {}) != options:
        raise TransferError(f"Terminal volume {volume['Name']} does not match the deployment's ownership or "
                            "storage settings.")


# Create the users volume with explicit settings and verify the result.
def create_labeled_volume(project: Path, name: str, labels: dict[str, str], driver: str, options: dict[str, str]) -> None:
    command = ["docker", "volume", "create", "--driver", driver]
    for label, value in labels.items():
        command += ["--label", f"{label}={value}"]
    for option, value in options.items():
        command += ["--opt", f"{option}={value}"]

    subprocess.check_output([*command, name], cwd=project)
    volume, = json.loads(subprocess.check_output(["docker", "volume", "inspect", name], cwd=project))

    check_volume_settings(volume, labels, driver, options)


# Remove stale saved tool connections from restored WebUI data.
def drop_webui_connections(project: Path, namespace: str, volume: str, kinds: tuple[str, ...]) -> None:
    """Remove loaf's saved terminal or MCPO connections from imported Open WebUI data, with the network-less WebUI
    image and this loaf's cleanup script."""
    script = assets.DATA_DIR / "docker/open-webui/mcpo_connections.py"
    subprocess.run([
        *HELPER_RUN, "--read-only", "--tmpfs", "/tmp",
        "--mount", f"type=volume,source={volume},target=/app/backend/data,volume-nocopy",
        "--entrypoint", "python3", image_names(namespace)[2], "-c", script.read_text(encoding="utf-8"), *kinds,
    ], cwd=project, check=True)


# Require the MCPO volume's Compose labels and local driver.
def check_mcpo_volume(volume: dict, namespace: str) -> None:
    accepted = [{COMPOSE_PROJECT_LABEL: namespace, COMPOSE_VOLUME_LABEL: key} for key in mcpo.VOLUME_LABELS]
    if (volume["Labels"] or {}) not in accepted or volume["Driver"] != "local" or volume["Options"]:
        raise TransferError(f"The MCPO volume {volume['Name']} does not match the deployment's ownership or storage.")


# --- Backup ---

# Fail before stopping services if the deployment cannot provide the selection.
def check_backup_types(project: Path, config_dir: Path, types: tuple[str, ...], *,
                       skip_terminal_server: bool = False) -> None:
    """Refuse types this deployment cannot back up, before any service stops. Dry runs use the same checks."""
    if not types or set(types) - set(TYPES):
        raise TransferError(f"Select archive types from {', '.join(TYPES)}.")
    for kind, needed in REQUIRED_TYPES.items():
        if kind in types and not set(needed) <= set(types):
            raise TransferError(f"The {kind} type needs {', '.join(needed)}. Add it.")
    if "terminals" in types and skip_terminal_server:
        raise TransferError("--no-terminal-server leaves out the terminals type. Omit one of them.")

    # Source and config need a real checkout; config may also come from layers.
    checkout = checkout_paths(project) is not None if {"source", "config"} & set(types) else False
    if "source" in types and not checkout:
        raise TransferError("The source type needs a Git checkout. Omit source for this deployment.")

    # Settings can come entirely from the system or packaged layers, but the directory must be a deployment.
    if "config" in types and not (config_dir.is_dir() or checkout):
        raise TransferError("Export needs a deployment prepared by loaf setup or a Git checkout.")


# Fail before the executable builds or any service stops if the export cannot be written.
def check_export(project: Path, destination: Path, types: tuple[str, ...], *, namespace: str, config_dir: Path,
                 skip_terminal_server: bool = False, skip_mcpo: bool = False) -> None:
    """Refuse an export that cannot succeed, without changing anything.

    loaf export runs this before it asks for confirmation, and the export runs it again before it writes.
    """
    # Never place an export inside the Git metadata directory.
    if destination.is_relative_to(project / ".git"):
        raise TransferError("Choose an export directory outside .git.")
    check_backup_types(project, config_dir, types, skip_terminal_server=skip_terminal_server)
    if "tools" in types and skip_mcpo:
        raise TransferError("--no-mcpo leaves out the tools type. Omit one of them.")
    # A job of Luntu writes these volumes; its end is not the export's to decide.
    if set(RESEARCH_TYPES) & set(types):
        training.require_idle(project, namespace)


# Back up and extract a small probe set to estimate the throughput used for the backup's total ETA.
def probe_backup_rate(compression_level: int) -> float:
    """Measure the speed of tar+gzip backup and extraction on a small probe in bytes per second."""
    size = 2 * 1024 * 1024
    payload = os.urandom(size)
    try:
        with TemporaryDirectory(prefix="loaf-probe-", dir=assets.disk_temp_dir()) as folder:
            root = Path(folder)
            probe_archive = root / "probe.tar.gz"
            started = monotonic()
            with probe_archive.open("wb") as raw, \
                    gzip.GzipFile(probe_archive.name, "wb", compression_level, raw) as compressed, \
                    tarfile.open(fileobj=compressed, mode="w") as archive:
                member = tarfile.TarInfo("probe.bin")
                member.size = size
                archive.addfile(member, io.BytesIO(payload))
            backup_time = monotonic() - started

            restored = root / "probe.bin"
            started = monotonic()
            with probe_archive.open("rb") as packed, \
                    gzip.GzipFile(fileobj=packed, mode="rb") as compressed, \
                    tarfile.open(fileobj=compressed, mode="r|") as archive:
                for member in archive:
                    if member.isfile():
                        with member_data(archive, member) as source, restored.open("wb") as target:
                            while block := source.read(COPY_BUFFER):
                                target.write(block)
            extract_time = monotonic() - started
            elapsed = backup_time + extract_time
            return (2 * size) / elapsed if elapsed > 0 else 0.0
    except (OSError, EOFError, tarfile.TarError, zlib.error):
        return 0.0


# Plan the stages of an export with sizes measured up front, for the total ETA of a small probe backup and extract.
def _export_progress(project: Path, destination: Path, types: tuple[str, ...], images: tuple[str, ...], *,
                     namespace: str, config_dir: Path, mcpo_definition: Path | None, compression_level: int,
                     on_progress: Callable[[str], None] | None
                     ) -> tuple[StageProgress | None, dict[str, int], dict[str, dict | None] | None]:
    """The tracker, the position of each stage and the planned image details; no tracker without on_progress. Stage
    sizes are corrected once the staged member files are known."""
    if on_progress is None:
        return None, {}, None
    want_files = bool(set(FILE_TYPES) & set(types))
    want_images = "images" in types
    want_volumes = bool({"models", *SERVICE_TYPES, *RESEARCH_TYPES} & set(types))
    details_planned = None
    files_total = 0
    if want_files:
        for estimate in (
            (lambda: entry_stats(source_entries(project, destination.parent))["bytes"]) if "source" in types else None,
            (lambda: entry_stats(config_entries(config_dir, mcpo_definition=mcpo_definition))["bytes"])
            if "config" in types else None,
            (lambda: entry_stats(installer_entries(project, prepare_wheels=False, warn=False))["bytes"])
            if "installers" in types else None,
        ):
            if estimate is not None:
                try:
                    files_total += estimate()
                except Exception:
                    pass
    images_total = 0
    if want_images:
        try:
            details_planned = image_details(project, images)
            images_total = sum((info or {}).get("size", 0) for info in details_planned.values())
        except Exception:
            images_total = 0
    volume_total = 0
    if want_volumes:
        try:
            volume_kinds = tuple(kind for kind in types
                                 if kind in {"models", *SERVICE_TYPES, *RESEARCH_TYPES})
            for measured in volume_stats(project, namespace, volume_kinds).values():
                volume_total += (measured or {}).get("bytes", 0)
        except Exception:
            volume_total = 0
    stages: list = []
    stage_index = {}
    if want_files:
        stage_index["files"] = len(stages)
        stages.append(("Collect project files", files_total, "archive"))
    if want_images:
        stage_index["images"] = len(stages)
        stages.append(("Save Docker images", images_total, "docker-save"))
    if want_volumes:
        stage_index["volumes"] = len(stages)
        stages.append(("Save Docker volumes", volume_total, "docker-save"))
    stage_index["archive"] = len(stages)
    stages.append(("Write export archive", files_total + images_total + volume_total, "compress"))
    # The probe measures this host only while an earlier transfer of some stage's kind did not.
    rate = probe_backup_rate(compression_level) if stage_rates(stages) is None else 0.0
    return StageProgress(stages, rate, on_progress), stage_index, details_planned


# Stage the checkout, config and installer files of an export.
def _export_project_files(project: Path, staging: Path, add: Callable[..., None], types: tuple[str, ...], *,
                          backup_dir: Path, config_dir: Path, mcpo_definition: Path | None, stored: dict | None,
                          namespace: str, system: bool, settings: config.Settings,
                          advance: Callable[[int], None] | None) -> None:
    if "source" in types:
        archive_source(project, staging / "source.tar", backup_dir=backup_dir, on_advance=advance)
        add("source", "source.tar", **tar_stats(staging / "source.tar"))
    if "config" in types:
        archive_config(config_dir, staging / "config.tar", mcpo_definition=mcpo_definition, on_advance=advance)
        if stored is not None:
            (staging / SETTINGS).parent.mkdir()
            # A database that began with an earlier release still holds the settings' former names.
            text = luntu.settings_text(namespace, {name: value for name, value in stored.items()
                                                   if config.is_known(name)})
            (staging / SETTINGS).write_text(text, encoding="utf-8")
            if advance is not None:
                advance(len(text.encode("utf-8")))
        add("config", "config.tar", *((SETTINGS,) if stored is not None else ()), **tar_stats(staging / "config.tar"))
    if "installers" in types:
        print("  Collecting cached installers…", file=sys.stderr, flush=True)
        unrecorded = archive_installers(project, staging / "installers.tar", prepare_wheels=not system, on_advance=advance)
        add("installers", "installers.tar", **tar_stats(staging / "installers.tar"),
            **({"unrecorded": unrecorded} if unrecorded else {}))
    if "datasets-sources" in types:
        write_tar(staging / "datasets-sources.tar", "Archive datasets-sources.tar",
                  sources_entries(training.ui_sources_dir(project, settings)), on_advance=advance)
        add("datasets-sources", "datasets-sources.tar", **tar_stats(staging / "datasets-sources.tar"))


# Save the selected image tags with the identities that the review shows.
def _export_images(project: Path, staging: Path, add: Callable[..., None], images: tuple[str, ...],
                   details_planned: dict[str, dict | None] | None, *, advance: Callable[[int], None] | None) -> None:
    if not images:
        raise TransferError("No images selected. List image groups in [transfer] default_images_included.")
    details = details_planned if details_planned is not None else image_details(project, images)
    docker_archive(project, ["docker", "image", "save", *images], staging / "images.tar", "Save images.tar",
                   on_advance=advance)
    add("images", "images.tar", images=list(images), image_details={
        image: info for image, info in details.items() if info is not None})


# Stage the volumes of an export in the fixed type order, after the services that write them were prepared.
def _export_volumes(project: Path, staging: Path, add: Callable[..., None], types: tuple[str, ...], *, namespace: str,
                    definition: dict | None, has_store: bool, passwords: Mapping | None,
                    advance: Callable[[int], None] | None) -> None:
    if "models" in types:
        docker_archive(project, model_volume_command(project, namespace), staging / "models.tar", "Save models.tar",
                       on_advance=advance)
        validate_model_archive(staging / "models.tar")
        for problem in check_backup_modelfiles(project, staging / "models.tar", staging, namespace):
            print(f"Warning: {problem}", file=sys.stderr, flush=True)
        add("models", "models.tar", **tar_stats(staging / "models.tar"))

    # WebUI data is archived with ownership checks and the transfer image.
    if "chats" in types:
        webui = next(name for name, role in volume_names(namespace).items() if role == "chats")
        require_inactive_volume(project, webui)
        # A deployment that never started WebUI saves an empty volume.
        ensure_compose_volume(project, namespace, "chats")
        # CodeQL py/clear-text-storage-sensitive-data: a backup intentionally
        # carries WebUI data such as API keys; only loaf's own terminal key stays out.
        # The archive is published owner/group-readable and is documented as
        # sensitive; encrypt it if it leaves a trusted host.
        save_service_volumes(project, namespace, "chats", {webui: "webui"}, staging / "chats.tar", on_advance=advance)
        add("chats", "chats.tar", **tar_stats(staging / "chats.tar"))

    # A deployment whose terminal server never started has no user folders to save.
    if "terminals" in types:
        if terminal_volume_exists(project, namespace):
            (staging / "terminals").mkdir()
            users = terminal_volume(namespace)
            require_inactive_volume(project, users)
            docker_archive(project, volume_command(namespace=namespace, volumes={users: "users"}),
                           staging / TERMINAL_VOLUME, f"Save {TERMINAL_VOLUME}", on_advance=advance)
            add("terminals", TERMINAL_VOLUME, **tar_stats(staging / TERMINAL_VOLUME))
        else:
            print("  There are no terminal user folders yet; the export has no terminals type.", file=sys.stderr, flush=True)
    if definition is not None:
        volume = mcpo.volume_name(namespace)
        require_inactive_volume(project, volume)
        (staging / MCPO_DEFINITION).parent.mkdir()
        (staging / MCPO_DEFINITION).write_bytes(mcpo.json_bytes(definition))
        docker_archive(project, volume_command(namespace=namespace, volumes={volume: "mcpo"}),
                       staging / "tools.tar", "Save tools.tar", on_advance=advance)
        with (staging / "tools.tar").open("rb") as payload:
            validate_mcpo_payload(payload)
        add("tools", "tools.tar", MCPO_DEFINITION, **tar_stats(staging / "tools.tar"))

    # Managed volumes follow the same validation.
    for kind, keys in MANAGED_VOLUMES.items():
        if kind not in types:
            continue
        volumes = {f"{namespace}-{key}": directory for key, directory in keys.items()}
        if kind == "secrets":
            write_secrets(staging / "secrets.tar", present(passwords))
            add(kind, "secrets.tar", **tar_stats(staging / "secrets.tar"))
            continue
        for key, volume in zip(keys, volumes):
            # Databases and training data are saved only while no service writes them.
            require_inactive_volume(project, volume)
            ensure_compose_volume(project, namespace, key)
        if kind in SERVICE_DATABASES:
            save_service_volumes(project, namespace, kind, volumes, staging / f"{kind}.tar", on_advance=advance)
            add(kind, f"{kind}.tar", **tar_stats(staging / f"{kind}.tar"))
            continue
        # Without a database, the account list and the passwords beside it wait there from an import for the first start.
        paths = tuple(f"{directory}/{path}" for directory in volumes.values() for path in VOLUME_PATHS.get(kind, ())) \
            if has_store or kind != "accounts" else ("data/settings/",)
        docker_archive(project, volume_command(namespace=namespace, volumes=volumes, paths=paths),
                       staging / f"{kind}.tar", f"Save {kind}.tar", on_advance=advance)
        add(kind, f"{kind}.tar", **tar_stats(staging / f"{kind}.tar"))


# Publish by rename so a failed backup leaves the previous one intact.
def _publish_export(staging: Path, destination: Path, manifest: dict, compression_level: int, *,
                    advance: Callable[[int], None] | None, password: str | None = None) -> str:
    """Write the archive beside its destination and rename it into place; returns its SHA-256."""
    with TemporaryDirectory(prefix=".loaf-backup-", dir=destination.parent) as publish:
        pending = Path(publish) / destination.name
        try:
            digest = write_archive(staging, pending, manifest, compression_level, on_advance=advance, password=password)
        except exportcrypt.EncryptionError as exc:
            raise TransferError(str(exc)) from exc
        pending.chmod(file_modes(destination.parent)[0])
        flush_to_disk(pending)
        pending.replace(destination)
        flush_to_disk(destination.parent)
    return digest


# One stage of the progress line around a block. Without a tracker, or without this stage, the block just runs; a block
# that fails leaves its stage unfinished.
@contextmanager
def _stage(tracker: StageProgress | None, stages: dict[str, int], name: str):
    if tracker is None or name not in stages:
        yield
        return
    tracker.start(stages[name])
    yield
    tracker.finish(stages[name])


# Build one validated archive from staged member tars (BAK-1, BAK-5, BAK-6).
def backup(
    project: Path,
    destination: Path,
    prepare_services: Callable[[], None],
    *,
    types: tuple[str, ...],
    namespace: str = config.DEPLOYMENT,
    namespace_name: str = "",
    compression_level: int = config.DEFAULT_COMPRESSION_LEVEL,
    skip_terminal_server: bool = False,
    skip_mcpo: bool = False,
    skip_web_search: bool = False,
    images: Sequence[str] = (),
    mcpo_definition: Path | None = None,
    mcpo_registry: str = config.NPM_REGISTRY,
    config_dir: Path | None = None,
    launcher: dict | None = None,
    system: bool = False,
    on_progress: Callable[[str], None] | None = None,
    client: str = "cli",
    password: str | None = None,
    settings: config.Settings | None = None,
) -> str:
    """Write one archive: loaf.json first, then the members of each selected type.

    skip_terminal_server leaves out the terminals type and records that in loaf.json, so import disables the
    terminal server. images are the tags that the images type saves. Every item records its file count and size,
    and the images their identities, for the review that export and import show. on_progress receives the stage
    and data-size progress with the total ETA from a small probe backup and extract. A password encrypts
    everything but loaf.json. Returns the SHA-256 of the archive file.
    """

    config_dir = config_dir or project / "config"
    check_export(project, destination, types, namespace=namespace, config_dir=config_dir,
                 skip_terminal_server=skip_terminal_server, skip_mcpo=skip_mcpo)
    if "secrets" in types and not password:
        raise TransferError("Passwords leave this deployment only in an encrypted export. Add --encrypt.")
    stored = luntu.stored_settings(project, namespace)
    if "secrets" in types and stored is None:
        raise TransferError("This deployment has no settings database yet, so it has no passwords to export. Omit secrets.")

    # Prepare MCPO before the image and volume sections use its definition.
    definition = None
    if "tools" in types:
        definition = mcpo.read(mcpo_definition or config_dir / mcpo.DEFINITION)
        mcpo.prepare(project, namespace, definition, mcpo_registry, online=False)

    # Stage every tar under a temporary directory, then publish atomically.
    destination.parent.mkdir(parents=True, exist_ok=True)
    images = tuple(images)
    want_files = bool(set(FILE_TYPES) & set(types))
    want_images = "images" in types
    want_volumes = bool({"models", *SERVICE_TYPES, *RESEARCH_TYPES} & set(types))
    tracker, stage_index, details_planned = _export_progress(
        project, destination, types, images, namespace=namespace, config_dir=config_dir,
        mcpo_definition=mcpo_definition, compression_level=compression_level, on_progress=on_progress)

    items = []
    with locks.disk_stage("loaf-backup-") as staging:

        # Register a member only after its tar exists and its hash is known.
        def add(kind: str, *paths: str, **metadata) -> None:
            items.append({"type": kind, **metadata, "members": [member_record(staging, path) for path in paths]})

        advance = tracker.advance if tracker is not None else None
        # Collect checkout, config and installer files under one heading.
        if want_files:
            print("\nCollect project files", file=sys.stderr, flush=True)
        with _stage(tracker, stage_index, "files"):
            _export_project_files(project, staging, add, types, backup_dir=destination.parent, config_dir=config_dir,
                                  mcpo_definition=mcpo_definition, stored=stored, namespace=namespace, system=system,
                                  settings=settings or config.Settings(), advance=advance)

        # The archive records the exact list of saved images and what identifies each of them.
        if want_images:
            print("\nSave Docker images", file=sys.stderr, flush=True)
            with _stage(tracker, stage_index, "images"):
                _export_images(project, staging, add, images, details_planned, advance=advance)

        # Volumes need stopped services unless the model store uses its snapshot path.
        has_store = "accounts" in types and luntu.has_store(project, namespace)
        passwords = None
        if want_volumes:
            print("\nSave Docker volumes", file=sys.stderr, flush=True)
        with _stage(tracker, stage_index, "volumes"):
            if want_volumes:
                print("  Preparing services for the export…", file=sys.stderr, flush=True)
                prepare_services()
                # Export the passwordless account list after Luntu stopped, so the database is quiet while it reads.
                if has_store:
                    luntu.open_store(project, namespace).export_accounts()
                if "secrets" in types:
                    passwords = luntu.file_store(project, namespace).portable_secrets(luntu.SECRET_FILES)
            _export_volumes(project, staging, add, types, namespace=namespace, definition=definition,
                            has_store=has_store, passwords=passwords, advance=advance)

        # The manifest is the archive's contract; write it after all payloads pass.
        manifest = {
            "format": ARCHIVE_FORMAT, "version": config.ENCRYPTED_ARCHIVE_VERSION if password else ARCHIVE_VERSION,
            "created": datetime.now().astimezone().isoformat(),
            "loaf": assets.release_version(), "client": client, "deployment": namespace_name,
            **({"skip_terminal_server": True} if skip_terminal_server else {}),
            **({"skip_mcpo": True} if skip_mcpo else {}),
            **({"skip_web_search": True} if skip_web_search else {}),
            **({"launcher": launcher} if launcher is not None else {}),
            **({"encryption": exportcrypt.header(password)} if password else {}), "items": items,
        }
        # Publish only after all payloads are complete, preserving any old backup
        # if a command fails or the operation is interrupted.
        print("\nWrite export archive", file=sys.stderr, flush=True)
        if tracker is not None:
            archive_bytes = sum((staging / member["path"]).stat().st_size
                                for item in items for member in item["members"])
            tracker.set_total(stage_index["archive"], archive_bytes)
        with _stage(tracker, stage_index, "archive"):
            digest = _publish_export(staging, destination, manifest, compression_level, advance=advance, password=password)
        if tracker is not None:
            tracker.done()

    return digest


# Publish a launcher plus archive pair and report hashes on both channels.
def backup_bundle(project: Path, destination: Path, prepare_services: Callable[[], None], *,
                  namespace_name: str, executable: Path | None = None, launcherless: bool = False,
                  **options) -> dict[str, str]:
    """Publish a backup folder with the archive and the launcher that can restore it. loaf.json records both hashes.

    Returns the SHA-256 of the published archive and launcher by path, for a check on another channel.
    """
    if destination.is_relative_to(project / ".git"):
        raise TransferError("Choose an export directory outside .git.")
    if launcherless:
        # Luntu's command guard can make a backup where the installation has no standalone launcher; only loaf import
        # of the archive file restores it, because every other command needs the folder's launcher.
        executable = None
    elif executable is None:
        executable = release_executable(project)
    elif not standalone_executable(executable):
        raise TransferError(f"The build did not produce a standalone executable at {executable}.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    runnable = file_modes(destination.parent)[1]

    # Assemble in a temporary directory so only a complete bundle is visible.
    with TemporaryDirectory(prefix=".loaf-backup-", dir=destination.parent) as folder:
        bundle = Path(folder) / destination.name
        bundle.mkdir()
        bundle.chmod(runnable | (bundle.stat().st_mode & stat.S_ISGID))
        copy = bundle / LAUNCHER
        launcher = None
        if executable is not None:
            shutil.copyfile(executable, copy)
            copy.chmod(runnable)
            flush_to_disk(copy)
            launcher = launcher_record(copy)

        archive = bundle / f"{destination.name}.tar.gz"
        digest = backup(project, archive, prepare_services, namespace=config.namespace(namespace_name),
                        namespace_name=namespace_name, launcher=launcher, **options)
        bundle.rename(destination)
        flush_to_disk(destination.parent)

    hashes = {str(destination / archive.name): digest}
    if launcher is not None:
        hashes[str(destination / LAUNCHER)] = launcher["sha256"]
    return hashes


# --- Review before a change ---

# Count and add up the files below some folders of mounted volumes; a missing folder counts as empty.
MEASURE_VOLUMES = """\
set -eu
for path do
    if [ -d "$path" ]; then
        find "$path" -type f -printf '%s\\n' | awk -v path="$path" '{ files++; bytes += $1 } END { print path, files + 0, bytes + 0 }'
    elif [ -f "$path" ]; then
        echo "$path 1 $(stat -c %s "$path")"
    else
        echo "$path 0 0"
    fi
done
"""


# The volumes and folders that make up each volume-backed archive type.
def volume_sources(namespace: str, kind: str) -> list[tuple[str, tuple[str, ...]]]:
    """Each volume of an archive type with the folders of it that the archive holds; none means all of it."""
    if kind == "models":
        return [(f"{namespace}-models", ("models", "config"))]
    if kind == "chats":
        return [(f"{namespace}-chats", ())]
    if kind == "terminals":
        return [(terminal_volume(namespace), ())]
    if kind == "tools":
        return [(mcpo.volume_name(namespace), ())]
    return [(f"{namespace}-{key}", VOLUME_PATHS.get(kind, ())) for key in MANAGED_VOLUMES[kind]]


# Count the files and bytes of the volumes behind archive types, with one disposable container.
def volume_stats(project: Path, namespace: str, kinds: Sequence[str]) -> dict[str, dict | None]:
    """The file count and size of each type's volumes now, or None when Docker cannot tell.

    The container has no network and mounts each volume read-only. Volumes that do not exist yet count as empty
    and are not mounted, because Docker would create them.
    """
    wanted = {kind: volume_sources(namespace, kind) for kind in kinds}
    stats: dict[str, dict | None] = {kind: {"files": 0, "bytes": 0} for kind in kinds}

    try:
        present = [volume for volume in dict.fromkeys(name for sources in wanted.values() for name, _ in sources)
                   if existing_volume(project, volume) is not None]
        paths: dict = {}
        for volume in present:
            for kind, sources in wanted.items():
                for name, folders in sources:
                    if name == volume:
                        paths.setdefault(kind, []).extend(
                            f"/transfer/{present.index(volume)}" + (f"/{folder}" if folder else "") for folder in folders or ("",))
        if not paths:
            return stats

        command = [*HELPER_RUN, "--read-only"]
        for index, volume in enumerate(present):
            command += ["--mount", f"type=volume,source={volume},target=/transfer/{index},readonly,volume-nocopy"]
        command += ["--entrypoint", "/bin/sh", image_names(namespace)[0], "-c", MEASURE_VOLUMES,
                    "loaf-measure-volumes", *(path for kind in paths for path in paths[kind])]
        counted = {}
        for line in subprocess.check_output(command, cwd=project, stderr=subprocess.DEVNULL).decode().splitlines():
            path, files, size = line.rsplit(" ", 2)
            counted[path] = int(files), int(size)
        for kind, kind_paths in paths.items():
            stats[kind] = {"files": sum(counted[path][0] for path in kind_paths),
                           "bytes": sum(counted[path][1] for path in kind_paths)}
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError):
        return {kind: None for kind in kinds}

    return stats


# Read what identifies each local image: its ID, size and layer count.
def image_details(project: Path, images: Sequence[str]) -> dict[str, dict | None]:
    """The identity of each image on this host: {} for an image that is missing, None when Docker cannot tell."""
    details: dict[str, dict | None] = {}

    for image in images:
        try:
            result = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}} {{.Size}} {{len .RootFS.Layers}}",
                                     image], cwd=project, capture_output=True)
        except OSError:
            details[image] = None
            continue
        if result.returncode:
            details[image] = {}
            continue
        try:
            identity, size, layers = result.stdout.decode().split()
            details[image] = {"id": identity, "size": int(size), "layers": int(layers)}
        except ValueError:
            details[image] = None

    return details


# One side of a review row.
def files_text(stat: dict | None) -> str:
    if stat is None or not isinstance(stat.get("files"), int) or not isinstance(stat.get("bytes"), int):
        return "unknown"
    return f"{stat['files']:,} files, {format_bytes(stat['bytes'])}"


def image_text(info: dict | None) -> str:
    if info == {}:
        return "missing"
    if info is None or not {"id", "size", "layers"} <= info.keys():
        return "unknown"
    return f"{info['id'].removeprefix('sha256:')[:12]}, {format_bytes(info['size'])}, {info['layers']} layers"


# The items of an archive's loaf.json by type; format 3 holds no file counts, sizes or image identities.
def recorded_items(manifest: dict | None) -> dict[str, dict]:
    return {item["type"]: item for item in manifest["items"]} if manifest else {}


# What an images item records about one tag.
def recorded_image(item: dict | None, tag: str) -> str:
    if item is None or tag not in item.get("images", ()):
        return "not in it"
    details = item.get("image_details")
    return image_text(details.get(tag)) if isinstance(details, dict) else "unknown"


# Lay the rows out as aligned columns.
def review_table(heading: str, columns: tuple[str, str], rows: list[tuple[str, str, str, str]]) -> str:
    header = ("Part", "Item", *columns, "")
    cells = [header, *((part, item, before, after, "(unchanged)" if before == after and before != "unknown" else "")
                       for part, item, before, after in rows)]
    widths = [max(len(row[column]) for row in cells) for column in range(4)]
    lines = [heading, ""]
    for row in cells:
        lines.append("  " + "  ".join(f"{value:<{width}}" for value, width in zip(row, widths)) + f"  {row[4]}".rstrip())
    return "\n".join(line.rstrip() for line in lines)


# Describe the previous export, if any, for the heading of the review.
def previous_export(directory: Path, namespace: str, minimum: int) -> tuple[Path, dict] | None:
    """The newest export of the namespace in directory with its loaf.json, or None. An unreadable one is reported
    and compared as unknown."""
    folder = latest_backup(directory, namespace=namespace)
    if folder is None:
        return None

    try:
        return folder, open_archive(folder, minimum=minimum, verify_launcher=False).manifest
    except (OSError, TransferError) as exc:
        print(f"Warning: cannot read the previous export {folder}: {exc}", file=sys.stderr, flush=True)
        return folder, {}


# Show what an export would save against the newest earlier export of the namespace (BAK-7).
def export_review(project: Path, namespace: str, types: Sequence[str], images: Sequence[str], *,
                  previous: tuple[Path, dict] | None, config_dir: Path,
                  settings: config.Settings, mcpo_definition: Path | None = None, backup_dir: Path | None = None) -> str:
    """The review table of an export: each selected part as the previous export recorded it and as it is now.

    File counts of the project parts come from the file lists that the export archives. Volumes are counted in
    one disposable, network-less container that reads only metadata, and images come from docker image inspect.
    """
    old = recorded_items(previous[1] if previous else None)
    rows = []

    # A part that the previous export did not hold is new.
    def before(kind: str) -> str:
        if previous is None:
            return "no previous export"
        return files_text(old[kind]) if kind in old else "not in it"

    for kind in FILE_TYPES:
        if kind not in types:
            continue
        try:
            entries = {"source": lambda: source_entries(project, backup_dir),
                       "config": lambda: config_entries(config_dir, mcpo_definition=mcpo_definition),
                       "installers": lambda: installer_entries(project, prepare_wheels=False, warn=False),
                       "datasets-sources": lambda: sources_entries(training.ui_sources_dir(project, settings))}[kind]()
            after = files_text(entry_stats(entries))
        except (OSError, config.ConfigError, SetupError, subprocess.CalledProcessError):
            after = "unknown"
        rows.append((kind, "files", before(kind), after))

    if "images" in types:
        current = image_details(project, images)
        saved = old.get("images")
        for tag in dict.fromkeys((*images, *(saved or {}).get("images", ()))):
            rows.append(("images", tag, "no previous export" if previous is None else recorded_image(saved, tag),
                         image_text(current[tag]) if tag in current else "not exported"))

    kinds = [kind for kind in types if kind in VOLUME_TYPES and kind != "secrets"]
    stats = volume_stats(project, namespace, kinds) if kinds else {}
    rows += [(kind, "volume", before(kind), files_text(stats[kind])) for kind in kinds]
    if "secrets" in types:
        rows.append(("secrets", "passwords", "exported" if "secrets" in old else before("secrets"), "of accounts, OpenLIT, exports"))

    heading = "Export review"
    if previous is None:
        heading += "\n  There is no earlier export of this deployment in the export directory."
    else:
        details = previous[1]
        heading += f"\n  Compared with {previous[0]}" + (
            f" (loaf {details.get('loaf', 'unknown')}, created {details.get('created', 'unknown')})" if details else "")
    return review_table(heading, ("Previous export", "This export"), rows)


# Warn about core images that neither the archive nor this host has.
def missing_core_images(project: Path, namespace: str, archive: "Archive", requested: Sequence[str]) -> list[str]:
    """The Ollama and Open WebUI images that an import leaves this host without: the archive lacks them and
    the host has none. Imports of portable types only do not serve, so they have nothing to miss."""
    if set(requested) <= set(PORTABLE_TYPES):
        return []
    saved = set(archive.items["images"].get("images", ())) if "images" in requested else set()

    try:
        return [image for image in image_names(namespace) if image not in saved and not local_image(project, image)]
    except OSError:
        return []


# Show what an import would change against what this host holds now (BAK-7).
def import_review(project: Path, namespace: str, archive: "Archive", requested: Sequence[str], *,
                  config_dir: Path, settings: config.Settings) -> str:
    """The review table of an import: each requested part as this host holds it now and as the archive records it.

    The archive side is read from loaf.json alone. Format 3 archives record no file counts, sizes or image
    identities, which shows as unknown.
    """
    recorded = recorded_items(archive.manifest)
    cwd = project if project.is_dir() else Path.cwd()
    rows = []

    for kind in FILE_TYPES:
        if kind not in requested:
            continue
        try:
            entries = {"source": lambda: source_entries(project) if (project / ".git").is_dir() else [],
                       "config": lambda: config_entries(config_dir),
                       "installers": lambda: installer_entries(project, prepare_wheels=False, warn=False),
                       "datasets-sources": lambda: sources_entries(training.ui_sources_dir(project, settings))}[kind]()
            current = files_text(entry_stats(entries))
        except (OSError, config.ConfigError, SetupError, TransferError, subprocess.CalledProcessError):
            current = "unknown"
        rows.append((kind, "files", current, files_text(recorded[kind])))

    if "images" in requested:
        item = recorded["images"]
        present = image_details(cwd, item.get("images", ()))
        rows += [("images", tag, image_text(present[tag]), recorded_image(item, tag)) for tag in item.get("images", ())]

    kinds = [kind for kind in requested if kind in VOLUME_TYPES and kind != "secrets"]
    stats = volume_stats(cwd, namespace, kinds) if kinds else {}
    rows += [(kind, "volume", files_text(stats[kind]), files_text(recorded[kind])) for kind in kinds]
    if "secrets" in requested:
        rows.append(("secrets", "passwords", "", "of accounts, OpenLIT, exports"))

    manifest = archive.manifest
    heading = (f"Import review\n  Archive {archive.location}, created {manifest.get('created', 'unknown')} "
               f"by loaf {manifest.get('loaf', 'unknown')}")
    return review_table(heading, ("This host", "Archive"), rows)


# --- Verify and restore ---

# Render a compact aligned transfer report.
def report(title: str, *fields: tuple[str, str | Path]) -> str:
    """Format a transfer summary with aligned labels."""
    width = max(len(label) for label, _ in fields)
    return "\n".join([title, *(f"  {label:<{width}}  {value}" for label, value in fields)])


# Run restore's archive validation without touching Docker state (BAK-3, RST-4).
def verify_backup(archive: Archive, namespace: str, *, sha256_hex: str | None = None) -> None:
    """Run restore's archive checks on the stream, without Docker or temporary copies."""
    print(report("Check export archive", ("Archive", archive.location)), file=sys.stderr, flush=True)
    checked, digest = unpack(archive, None, set(), sha256_hex=sha256_hex)

    platforms = check_image_tags(checked["images.tar"][0], namespace, skip_mcpo=archive.skip_mcpo,
                                   skip_web_search=archive.skip_web_search) \
        if "images.tar" in checked else {}
    check_mcpo_members(checked, namespace)

    manifest = archive.manifest
    print(report("Archive verified", ("Archive", archive.location), ("Format", str(manifest["version"])),
                 ("Encrypted", "yes, opened with its export password" if archive.encrypted else "no"),
                 ("Created", manifest.get("created", "unknown")), ("Loaf version", manifest.get("loaf", "unknown")),
                 ("Deployment", config.namespace(archive.namespace_name))))
    if archive.executable is not None:
        status = {True: f"Hash matches {MANIFEST}", False: f"Hash differs from {MANIFEST}",
                  None: f"{MANIFEST} records no launcher hash"}[archive.launcher_matches]
        print(report("\nFallback launcher", ("File", archive.executable), ("Status", status)))

    print("\nContents")
    for item in manifest["items"]:
        size = sum(member["size"] for member in item["members"])
        print(f"  {item['type']:<10} {size:>15,} bytes")
    if archive.skip_terminal_server:
        print("  Import disables the terminal server.")
    if archive.skip_mcpo:
        print("  Import disables MCPO.")
    if platforms:
        print("\nImage platforms")
        for image, supported in sorted(platforms.items()):
            print(f"  {image}  {', '.join(sorted(supported))}")

    hashes = {str(archive.path): digest}
    if archive.executable is not None:
        hashes[str(archive.executable)] = launcher_record(archive.executable)["sha256"]

    print("\n" + file_hashes(hashes))


# Print checksums in sha256sum format with channel-comparison advice.
def file_hashes(hashes: dict[str, str], *, created: bool = False) -> str:
    """The SHA-256 lines of a backup in sha256sum's format, with why to compare them on another channel."""
    advice = ("Record them apart from the transfer media on a trusted channel and compare them before an import" if created
              else "Compare them with the values recorded when the export was made")
    return (f"SHA-256 checksums\n  {advice}.\n\n"
            + "\n".join(f"{digest}  {path}" for path, digest in hashes.items()))


# Recover the cached installers before setup runs.
def setup_from_archive(archive: Archive, project: Path) -> None:
    if "installers" not in archive.items:
        raise TransferError("The export has no installers type containing cached host installers.")

    with locks.disk_stage("loaf-restore-") as staging:
        unpack(archive, staging, {"installers.tar"})
        stage_files(staging / "installers.tar", staging / "files", INSTALLER_ARCHIVE_ROOT.as_posix())
        targets = project_file_targets(staging / "files" / INSTALLER_ARCHIVE_ROOT, data_path(project, INSTALL_CACHE))
        publish_project_files(targets)
        record_installers(project, targets)


# The installers passed the checks of the export, so their staged content is what setup may install.
def record_installers(project: Path, targets: list[tuple[Path, Path]], unrecorded: Sequence[str] = ()) -> None:
    """Record the imported installers, except the ones that the exporting host had no hash of."""
    if targets:
        root = installcache.cache_root(project)
        doubtful = {root / name for name in unrecorded}
        installcache.record(project, {destination: file_digest(source) for source, destination in targets
                                      if not source.is_symlink() and destination not in doubtful}, forget=doubtful)
        if doubtful:
            print(f"The exporting host had no recorded hash of {len(doubtful)} installer(s), so setup does not use them. "
                  f"{installcache.ACCEPT_HINT}", file=sys.stderr, flush=True)


# Resolve requested restore types against what the archive actually holds (RST-5).
def requested_types(archive: Archive, types) -> tuple[str, ...]:
    """The types a restore applies: all of the archive's types, or the selected ones.

    An alias selects the types of its group that the archive contains. A named type must be in the archive.
    """
    items = archive.items
    selection = types if isinstance(types, Selection) else type_selection(types or ())
    requested = selection.resolve(items, aliases=ALIASES, available=items, requires=REQUIRED_TYPES)

    missing = [kind for kind in requested if kind not in items]
    if missing:
        raise TransferError(f"{archive.name} does not contain {', '.join(missing)}.")

    if not requested:
        raise TransferError(f"No archive types selected from {archive.name}.")

    return requested


# Ensure an MCPO image can run the prepared tools on this platform.
def check_mcpo_image(project: Path, namespace: str, mcpo_images: set[str], saved_images: dict | None) -> None:
    """Require an MCPO image that built the backup's tools for this Docker platform: the archived one when
    saved_images, the platforms by image identity of images.tar, is given, else the local one."""
    restored_image = mcpo.image_name(namespace)
    platform = subprocess.check_output(["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"],
                                       cwd=project, text=True).strip()

    # Archived images must include a platform matching the local engine.
    if saved_images is not None:
        saved = saved_images.get(restored_image, {})
        candidates = {saved[image] for image in mcpo_images if image in saved}
    else:
        if not local_image(project, restored_image):
            raise TransferError(f"Import requires the MCPO image {restored_image}. Import the images first.")
        local_platform, layers = subprocess.check_output([
            "docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}} {{json .RootFS.Layers}}", restored_image,
        ], cwd=project, text=True).split(maxsplit=1)

        if mcpo.image_identity(json.loads(layers)) not in mcpo_images:
            raise TransferError(f"The local MCPO image {restored_image} does not match the export's tools.")
        candidates = {local_platform}

    if not any(item == platform or item.startswith(platform + "/") for item in candidates):
        raise TransferError(f"The export has no MCPO image for the target Docker platform {platform}.")


# What the Docker-side import checks found, for the steps that follow them.
@dataclass(frozen=True)
class ImportTargets:
    webui: str
    users: str
    existing_users: dict | None
    managed_targets: dict
    created_managed: list
    mcpo_volume: str
    restores_mcpo: bool
    drop_connection: bool
    drop_mcpo: bool
    created_volumes: list
    target_volumes: list
    # The volumes with data that the import adds to, by archive type.
    added: dict = field(default_factory=dict)
    # The filled volumes of which the import writes only parts, with these parts.
    parts: dict = field(default_factory=dict)


# Refuse an import that Docker's current state rejects, from loaf.json alone and without changing anything.
def import_targets(project: Path, archive: Archive, requested: tuple[str, ...], namespace: str, *,
                   replace: bool = False) -> ImportTargets:
    """Check the helper and image prerequisites and that every target volume is new, idle or empty.

    This reads no archive payload, so loaf import runs it before it asks for confirmation and import runs it again
    before it changes anything. Checks that need the archive's content, such as the terminal key, come later.
    """
    items = archive.items
    check_settings_release(archive, requested)
    # A replacing restore accepts volumes with data when they are idle.
    claim = replaceable_volume if replace else require_empty_volume
    if "datasets-sources" in requested and luntu.in_guard():
        raise TransferError("Luntu sees the folder of the dataset sources read-only. Import it on the host: "
                            "loaf import datasets-sources")
    if {"models", *SERVICE_TYPES} & set(requested) and "images" not in requested:
        require_helper_image(project, namespace)
    webui = next(name for name, role in volume_names(namespace).items() if role == "chats")
    new_chats = "chats" in requested and claim(project, namespace, webui) is None
    users = terminal_volume(namespace)
    restores_users = "terminals" in requested and TERMINAL_VOLUME in {
        member["path"] for member in items["terminals"]["members"]}
    existing_users = claim(project, namespace, users) if restores_users else None
    managed_targets = {kind: {f"{namespace}-{key}": directory for key, directory in MANAGED_VOLUMES[kind].items()}
                        for kind in MANAGED_VOLUMES if kind in requested}
    if managed_targets and "images" not in requested:
        require_helper_image(project, namespace)
    # A failed restore removes the volumes it created, so a retry finds them new again.
    created_managed: list[str] = []
    added: dict[str, str] = {}
    parts: dict[str, list[str]] = {}
    for kind, volumes in managed_targets.items():
        for volume in volumes:
            if volume in created_managed or existing_volume(project, volume) is None:
                created_managed += [volume] if volume not in created_managed else []
            elif kind in ADDED_TYPES:
                replaceable_volume(project, namespace, volume)
                added[kind] = volume
            elif kind in VOLUME_PATHS:
                # The accounts are merged in any case; the other parts must be empty, or are replaced on request.
                if kind == "accounts" or replace:
                    replaceable_volume(project, namespace, volume)
                else:
                    require_empty_volume(project, namespace, volume, VOLUME_PATHS[kind])
                parts.setdefault(volume, []).extend(VOLUME_PATHS[kind])
            else:
                claim(project, namespace, volume)
    if "secrets" in requested and not replace and luntu.has_store(project, namespace):
        raise TransferError("This deployment has passwords already. Replace the OpenLIT and export passwords with --replace, "
                            "or omit secrets.")
    mcpo_volume = mcpo.volume_name(namespace)
    restores_mcpo = "tools" in requested
    existing_mcpo = claim(project, namespace, mcpo_volume) if restores_mcpo else None
    if existing_mcpo is not None:
        check_mcpo_volume(existing_mcpo, namespace)
    created_volumes = [*created_managed]
    if new_chats:
        created_volumes.append(webui)
    if restores_users and existing_users is None:
        created_volumes.append(users)
    if restores_mcpo and existing_mcpo is None:
        created_volumes.append(mcpo_volume)
    target_volumes = [*dict.fromkeys(volume for volumes in managed_targets.values() for volume in volumes)]
    if "chats" in requested:
        target_volumes.append(webui)
    if restores_users:
        target_volumes.append(users)
    if restores_mcpo:
        target_volumes.append(mcpo_volume)
    drop_connection = archive.skip_terminal_server and "chats" in requested
    drop_mcpo = archive.skip_mcpo and "chats" in requested
    webui_image = image_names(namespace)[2]
    if (drop_connection or drop_mcpo) and "images" not in requested and not local_image(project, webui_image):
        raise TransferError(f"Removing saved tool connections from the imported WebUI data needs the local image "
                            f"{webui_image}, which is missing. "
                            "Import the images too.")
    return ImportTargets(webui, users, existing_users, managed_targets, created_managed, mcpo_volume, restores_mcpo,
                         drop_connection, drop_mcpo, created_volumes, target_volumes, added, parts)


# Run the import's content-independent refusals, for the review before the confirmation.
def check_import(project: Path, archive: Archive, types, *, namespace: str, replace: bool = False) -> None:
    """Refuse an import that would fail before changing anything, without reading the archive payload."""
    # The project directory is created only after the confirmation; Docker runs beside its nearest existing parent.
    existing = next(path for path in (project, *project.parents) if path.is_dir())
    import_targets(existing, archive, requested_types(archive, types), namespace, replace=replace)


# Plan the stages of an import with the member sizes of loaf.json, for the total ETA of a small probe backup and extract.
def _import_progress(items: dict[str, dict], requested: tuple[str, ...], settings: config.Settings,
                     on_progress: Callable[[str], None] | None) -> tuple[StageProgress | None, dict[str, int]]:
    """The tracker and the position of each stage; no tracker without on_progress."""
    if on_progress is None:
        return None, {}

    def member_bytes(kinds: Iterable[str]) -> int:
        return sum(member["size"] for kind in kinds for member in items[kind]["members"])

    project_kinds = [kind for kind in FILE_TYPES if kind in requested]
    volume_kinds = [kind for kind in requested if kind in {"models", *MANAGED_VOLUMES, *SERVICE_TYPES}]
    stages: list = []
    stage_index: dict[str, int] = {}
    stage_index["check"] = len(stages)
    stages.append(("Check export archive", sum(member["size"] for item in items.values()
                                               for member in item["members"]), "unpack"))
    if project_kinds:
        stage_index["files"] = len(stages)
        stages.append(("Import project files", member_bytes(project_kinds), "unpack"))
    if "images" in requested:
        stage_index["images"] = len(stages)
        stages.append(("Load Docker images", member_bytes(["images"]), "docker-load"))
    if volume_kinds:
        stage_index["volumes"] = len(stages)
        stages.append(("Import volumes and data", member_bytes(volume_kinds), "docker-load"))
    # The probe measures this host only while an earlier transfer of some stage's kind did not.
    rate = probe_backup_rate(settings.compression_level) if stage_rates(stages) is None else 0.0
    return StageProgress(stages, rate, on_progress), stage_index


# The project files of an import, staged and checked, and the settings that they make.
@dataclass
class _StagedFiles:
    checkout: Path
    checkout_entries: list[tuple[Path, Path]]
    config_targets: list[tuple[Path, Path]]
    installer_targets: list[tuple[Path, Path]]
    unrecorded: list[str]
    sources_targets: list[tuple[Path, Path]]
    stored: dict[str, str] | None
    restored_settings: config.Settings | None
    settings: config.Settings


# Stage the checkout, config and installer files and compute the effective settings, before any project file changes.
def _stage_import_files(project: Path, archive: Archive, requested: tuple[str, ...], namespace: str, staging: Path,
                        checked: dict, stack: ExitStack, *, settings: config.Settings, config_dir: Path,
                        configuration: tuple[tuple[Path, ...], Path, str] | None, restores_mcpo: bool,
                        system: bool) -> _StagedFiles:
    checkout_staging = staging

    # The checkout must be on the project's filesystem for atomic renames.
    if "source" in requested:
        # Publishing the checkout and its rollback copies uses atomic renames.
        if staging.stat().st_dev != project.stat().st_dev:
            checkout_staging = Path(stack.enter_context(TemporaryDirectory(prefix=".loaf-restore-", dir=assets.staging_dir(project))))
        stage_checkout(staging / "source.tar", checkout_staging / "checkout")

    files = staging / "files"
    restored_settings = stored = None
    if "config" in requested:
        stage_files(staging / "config.tar", files, "config")

    # MCPO needs its definition beside the restored settings.
    if restores_mcpo:
        definition = files / "config" / mcpo.DEFINITION
        definition.parent.mkdir(parents=True, exist_ok=True)
        definition.unlink(missing_ok=True)
        shutil.copyfile(staging / MCPO_DEFINITION, definition)

    # Compute effective settings before publishing any project file.
    if ("config" in requested and configuration is not None) or restores_mcpo:
        lower, _, namespace_name = configuration or ((), config_dir, archive.namespace_name)
        stored = (checked.get(SETTINGS) if "config" in requested else None) or luntu.stored_settings(project, namespace)
        stored = dict(stored or {})
        settings = restored_settings = stage_configuration(
            files / "config", lower, config_dir, namespace_name, stored,
            disable_terminal=archive.skip_terminal_server, restore_mcpo=restores_mcpo,
            disable_mcpo=archive.skip_mcpo, disable_web_search=archive.skip_web_search, system=system)

    if "installers" in requested:
        stage_files(staging / "installers.tar", files, INSTALLER_ARCHIVE_ROOT.as_posix())
    checkout_entries = checkout_targets(checkout_staging / "checkout", project) if "source" in requested else []
    config_targets = project_file_targets(files / "config", config_dir)
    cache = data_path(project, INSTALL_CACHE)
    installer_targets = project_file_targets(files / INSTALLER_ARCHIVE_ROOT, cache)
    sources_targets = []
    if "datasets-sources" in requested:
        folder = training.ui_sources_dir(project, settings)
        if folder is None:
            raise TransferError("This deployment has no folder for dataset sources: [luntu] sources_dir is blank. Omit "
                                "datasets-sources.")
        stage_files(staging / "datasets-sources.tar", files, SOURCES_ROOT)
        # Files that are there stay as they are.
        sources_targets = [(source, target) for source, target in project_file_targets(files / SOURCES_ROOT, folder.resolve())
                           if not target.exists() and not target.is_symlink()]
    unrecorded = archive.items["installers"].get("unrecorded", []) if "installers" in requested else []
    return _StagedFiles(checkout_staging, checkout_entries, config_targets, installer_targets, unrecorded, sources_targets, stored,
                        restored_settings, settings)


# Publish project files before Docker state changes; the settings go to the database or to the seed it starts from.
def _say_import_files(staged: _StagedFiles) -> None:
    parts = ((staged.checkout_entries, "Apply source checkout"),
             (staged.config_targets, "Apply settings and configuration files"),
             (staged.installer_targets, "Import cached installers"),
             (staged.sources_targets, "Add dataset sources"))
    if any(files for files, _ in parts):
        print("\nImport project files", file=sys.stderr, flush=True)
    for files, text in parts:
        if files:
            print(f"  {text}", file=sys.stderr, flush=True)


def _publish_import_files(project: Path, staged: _StagedFiles, namespace: str, *, config_dir: Path, system: bool,
                          database_lock: AbstractContextManager | None) -> None:
    publish_checkout(staged.checkout_entries, staged.checkout / "replaced")
    publish_project_files(staged.config_targets, config_dir.stat().st_gid if system else None)
    publish_project_files(staged.installer_targets, project.stat().st_gid if system else None)
    record_installers(project, staged.installer_targets, staged.unrecorded)
    if staged.sources_targets:
        training.ensure_sources_dir(project, staged.settings)
        folders = {folder for _, path in staged.sources_targets for folder in path.parents if not folder.exists()}
        publish_project_files(staged.sources_targets, project.stat().st_gid if system else None)
        training.open_sources([path for _, path in staged.sources_targets], folders)
    stored = staged.stored
    if stored:
        if luntu.has_store(project, namespace):
            with database_lock if database_lock is not None else nullcontext():
                luntu.save_settings(project, namespace, stored)
        else:
            seed = config_dir / config.LUNTU_CONFIG_NAME
            seed.parent.mkdir(parents=True, exist_ok=True)
            pending = seed.with_name(f".{seed.name}.{os.getpid()}.new")
            try:
                pending.write_text(luntu.settings_text(namespace, stored), encoding="utf-8")
                pending.chmod(0o600 if not system else 0o640)
                pending.replace(seed)
            finally:
                pending.unlink(missing_ok=True)
            luntu.clear_settings_cache(project, namespace)


# The volumes that a replacing import moved aside into a hidden folder of each, to put them back when it fails.
class _MovedAside:
    def __init__(self, project: Path, namespace: str, stash: str) -> None:
        self.project, self.namespace, self.stash = project, namespace, stash
        self.stashed: list[tuple[str, tuple[str, ...]]] = []
        # The replaced volumes whose earlier data stays in their hidden folder after a failure.
        self.kept: list[str] = []
        # The state of the import's note, which put_back keeps when something is left to recover.
        self.note: dict = {}

    # A signal waits until the data of a volume is completely moved.
    def set_aside(self, name: str, paths: tuple[str, ...]) -> None:
        self.stashed.append((name, paths))
        with interrupts.held():
            stash_volume(self.project, self.namespace, name, self.stash, paths)
        interrupts.check()

    def put_back(self, name: str, paths: tuple[str, ...]) -> None:
        try:
            rollback_volume(self.project, self.namespace, name, self.stash, paths)
        except Exception as problem:
            self.note["keep"] = True
            self.kept.append(name)
            _say(f"  Could not put {name} back: {problem}. Its previous contents remain in {name} as {self.stash}. The "
                 "next start or import tries again.")


# Write the archived volumes in dependency order; Luntu's own volume is moved aside only while Luntu is held back.
def _write_volumes(project: Path, namespace: str, requested: tuple[str, ...], targets: ImportTargets, staging: Path,
                   aside: _MovedAside, replaced: list[tuple[str, tuple[str, ...]]], *,
                   model_command: list[str] | None, settings: config.Settings, users_options: dict,
                   restores_accounts: bool, had_store: bool, luntu_lock: Callable[[], AbstractContextManager] | None,
                   database_lock: AbstractContextManager | None, advance: Callable[[int], None] | None) -> None:
    webui, users, mcpo_volume = targets.webui, targets.users, targets.mcpo_volume
    if model_command is not None:
        ensure_compose_volume(project, namespace, "models")
        docker_archive(project, model_command, staging / "models.tar", "Import models.tar", send=True,
                       on_advance=advance)
    if "chats" in requested:
        ensure_compose_volume(project, namespace, "chats")
        docker_archive(project, volume_command(restore=True, namespace=namespace, volumes={webui: "webui"}),
                       staging / "chats.tar", "Import chats.tar", send=True, on_advance=advance)
        if targets.drop_connection or targets.drop_mcpo:
            drop_webui_connections(project, namespace, webui,
                                   ("terminal",) * targets.drop_connection + ("mcpo",) * targets.drop_mcpo)
    if "terminals" in requested:
        create_labeled_volume(project, users, terminal_volume_labels(namespace),
                              settings.terminal_server_volume_driver, users_options)
        docker_archive(project, volume_command(restore=True, namespace=namespace, volumes={users: "users"}),
                       staging / TERMINAL_VOLUME, f"Import {TERMINAL_VOLUME}", send=True, on_advance=advance)
    if targets.restores_mcpo:
        ensure_compose_volume(project, namespace, "tools")
        volume, = json.loads(subprocess.check_output(["docker", "volume", "inspect", mcpo_volume], cwd=project))
        check_mcpo_volume(volume, namespace)
        docker_archive(project, volume_command(restore=True, namespace=namespace, volumes={mcpo_volume: "mcpo"}),
                       staging / "tools.tar", "Import tools.tar", send=True, on_advance=advance)

    def write(kind: str) -> None:
        volumes = targets.managed_targets[kind]
        for key in MANAGED_VOLUMES[kind]:
            ensure_compose_volume(project, namespace, key)
        if kind in targets.added:
            unpack_added(project, namespace, kind, staging / f"{kind}.tar", aside.stash, advance)
            return
        docker_archive(project, volume_command(restore=True, namespace=namespace, volumes=volumes, merge=kind in VOLUME_PATHS,
                                               skip=SECRET_PATHS.get(kind, ())),
                       staging / f"{kind}.tar", f"Import {kind}.tar", send=True, on_advance=advance)

    for kind in targets.managed_targets:
        if kind not in LUNTU_TYPES:
            write(kind)
    if owned := [kind for kind in LUNTU_TYPES if kind in targets.managed_targets]:
        luntu_name = luntu.volume_name(namespace)
        held = next((entry for entry in replaced if entry[0] == luntu_name), None)
        # The only critical section for Luntu's database: hold Luntu back while its own volume and
        # settings database are replaced, and put the volume back inside the lock if that fails.
        with luntu_lock() if luntu_lock is not None else nullcontext():
            try:
                if held is not None:
                    aside.set_aside(*held)
                for kind in owned:
                    # A live settings database takes the passwords itself; else its first start reads them from the volume.
                    if kind != "secrets" or not had_store:
                        write(kind)
                # A live settings database gets the archived accounts; its own secrets stay unless the export brings some.
                if restores_accounts and had_store:
                    passwords = read_secrets(staging / "secrets.tar") if "secrets" in owned else None
                    with database_lock if database_lock is not None else nullcontext():
                        luntu.restore_accounts(project, namespace, activity.host_account(), passwords)
            except BaseException:
                with interrupts.held():
                    if held is not None and held in aside.stashed:
                        aside.put_back(*held)
                        aside.stashed.remove(held)
                raise


# Replace the volumes: move their data aside, write the archive, then mark every volume complete before any old data
# goes. What is added to a filled volume waits in a hidden folder until then. A failure puts the old data back, drops
# what was to be added and removes the volumes that this import created.
def _import_volumes(project: Path, namespace: str, requested: tuple[str, ...], targets: ImportTargets, staging: Path, *,
                    replace: bool, restores_accounts: bool, had_store: bool, **options) -> None:
    luntu_name = luntu.volume_name(namespace)
    aside = _MovedAside(project, namespace, STASH_PREFIX + os.urandom(6).hex())
    created_volumes, target_volumes = targets.created_volumes, targets.target_volumes
    added = [*dict.fromkeys(targets.added.values())]
    whole = {volume for kind, volumes in targets.managed_targets.items() if kind not in (*VOLUME_PATHS, *targets.added)
             for volume in volumes} | {volume for volume in target_volumes
                                       if not any(volume in volumes for volumes in targets.managed_targets.values())}
    # The list of accounts stays when the archive has none, and a live database takes the passwords itself.
    kept = {*(VOLUME_PATHS["accounts"] if not restores_accounts else ()), *(VOLUME_PATHS["secrets"] if had_store else ())}
    replaced: list[tuple[str, tuple[str, ...]]] = []
    for name in target_volumes:
        if name in created_volumes:
            continue
        if paths := tuple(path for path in targets.parts.get(name, ()) if path not in kept):
            replaced.append((name, paths))
        elif replace and name in whole:
            replaced.append((name, ()))

    noted: AbstractContextManager[dict] = (
        noted_import(project, namespace, aside.stash, replaced, created_volumes, added)
        if replaced or added else nullcontext({}))
    with (noted as note,
          remove_volumes_on_failure(project, created_volumes, target_volumes,
                                    replaced=[*(name for name, _ in replaced), *added], kept=aside.kept)):
        aside.note = note
        try:
            # Only now, after every check, the data that the archive replaces is moved aside. Luntu's own
            # volume is held back only around its restore below.
            for name, paths in replaced:
                if name != luntu_name:
                    aside.set_aside(name, paths)
            _write_volumes(project, namespace, requested, targets, staging, aside, replaced,
                           restores_accounts=restores_accounts, had_store=had_store, **options)
            interrupts.check()
            # From the first mark on, the import counts as complete, also for recover_import.
            marks = [*((commit_volume, name) for name, _ in aside.stashed), *((mark_added, name) for name in added)]
            with interrupts.held():
                for index, (mark, name) in enumerate(marks):
                    try:
                        mark(project, namespace, name, aside.stash)
                    except (OSError, subprocess.CalledProcessError):
                        if index == 0:
                            raise
                # The marks go with the hidden folders below; until the note is gone, it says so itself.
                if "note" in note:
                    with suppress(OSError):
                        _write_note(import_note(project, namespace), {**note["note"], "complete": True})
        except BaseException:
            with interrupts.held():
                if aside.stashed:
                    _say("Import failed. Put the replaced volumes back.")
                for name, paths in reversed(aside.stashed):
                    aside.put_back(name, paths)
                for name in added:
                    try:
                        drop_added(project, namespace, name, aside.stash)
                    except (OSError, subprocess.CalledProcessError) as problem:
                        note["keep"] = True
                        _say(f"  What the import had unpacked in {name} could not be removed: {problem}. The next start or "
                             "import tries again.")
            raise
        with interrupts.held():
            for finish, name, text in (
                    *((place_added, name, "What the import adds to {} is not in place yet") for name in added),
                    *((drop_volume, name, "The replaced data in {} could not be removed") for name, _ in aside.stashed)):
                try:
                    finish(project, namespace, name, aside.stash)
                except (OSError, subprocess.CalledProcessError) as problem:
                    note["keep"] = True
                    _say(f"  {text.format(name)}: {problem}. The next start or import tries again.")


# Apply a verified archive in dependency order, rolling back new volumes (RST-3, RST-6).
def restore(project: Path, archive: Archive, types: tuple[str, ...] | Selection | None = None, *,
            namespace: str = config.DEPLOYMENT,
            settings: config.Settings | None = None, configuration: tuple[tuple[Path, ...], Path, str] | None = None,
            delete: bool = False, replace: bool = False, system: bool = False,
            sha256_hex: str | None = None,
            luntu_lock: Callable[[], AbstractContextManager] | None = None,
            database_lock: AbstractContextManager | None = None,
            on_progress: Callable[[str], None] | None = None) -> RestoredBackup:
    """Verify the whole archive, then restore the selected types in order.

    The system deployment shares restored settings and installers with its directories' group. The archived settings of
    the database go to its copy in the project, from which Luntu's next start fills a new database, and into the database
    when there is one. A backup made with --no-terminal-server restores the terminal server disabled and without loaf's saved WebUI connection.
    With sha256_hex, restore changes nothing unless the archive file has that SHA-256. With replace, volumes that hold
    data are moved aside first, or only the parts of them that the types cover (VOLUME_PATHS). The chat models and the accounts
    and what ADDED_TYPES names are added to the present ones in any case; with delete, the chat models that the archive lacks go.
    luntu_lock, when given, holds Luntu back while its own database is written; database_lock guards that write itself.
    """
    items = archive.items
    requested = requested_types(archive, types)
    had_store = luntu.has_store(project, namespace) if "accounts" in requested else False
    settings = settings or config.Settings()
    config_dir = configuration[1] if configuration else project / "config"
    project.mkdir(parents=True, exist_ok=True)

    recover_import(project, namespace, luntu_lock)
    # Docker checks that need only loaf.json run before the archive is read, which can take long.
    targets = import_targets(project, archive, requested, namespace, replace=replace)
    if replace or targets.added or targets.parts:
        refuse_leftovers(project, namespace, [name for name in targets.target_volumes
                                              if name not in targets.created_volumes])
    model_command = model_volume_command(project, namespace, restore=True, delete=delete) if "models" in requested else None

    tracker, stage_index = _import_progress(items, requested, settings, on_progress)
    advance = tracker.advance if tracker is not None else None

    # Stage extraction and publication in one ExitStack so failures unwind.
    with ExitStack() as stack:
        staging = stack.enter_context(locks.disk_stage("loaf-restore-"))
        print(report("Check export archive", ("Archive", archive.location)), file=sys.stderr, flush=True)
        with _stage(tracker, stage_index, "check"):
            checked = unpack(archive, staging, {member["path"] for kind in requested for member in items[kind]["members"]},
                             sha256_hex=sha256_hex, on_advance=advance)[0]
        restores_accounts = "accounts" in requested and holds_accounts(staging / "accounts.tar")
        if "secrets" in requested:
            read_secrets(staging / "secrets.tar")
        if tracker is not None and "files" in stage_index:
            tracker.start(stage_index["files"])

        # The content checks also run before the first change. unpack checked each member.
        if "images" in requested:
            check_image_tags(checked["images.tar"][0], namespace, skip_mcpo=archive.skip_mcpo,
                             skip_web_search=archive.skip_web_search)
        mcpo_images = check_mcpo_members(checked, namespace)
        if targets.restores_mcpo:
            check_mcpo_image(project, namespace, mcpo_images,
                             checked["images.tar"][1] if "images" in requested else None)

        staged = _stage_import_files(project, archive, requested, namespace, staging, checked, stack, settings=settings,
                                     config_dir=config_dir, configuration=configuration,
                                     restores_mcpo=targets.restores_mcpo, system=system)
        settings = staged.settings
        # The restored settings decide the user volume's storage.
        users_options = json.loads(settings.terminal_server_volume_options)
        if targets.existing_users is not None:
            check_volume_settings(targets.existing_users, terminal_volume_labels(namespace),
                                  settings.terminal_server_volume_driver, users_options)
        _say_import_files(staged)
        _publish_import_files(project, staged, namespace, config_dir=config_dir, system=system,
                              database_lock=database_lock)
        if tracker is not None and "files" in stage_index:
            if advance is not None:
                advance(tracker.stages[stage_index["files"]]["total"])  # type: ignore[arg-type]  # each row mixes types
            tracker.finish(stage_index["files"])

        # Then load images and restore volumes in dependency order.
        if "images" in requested:
            print("\nLoad Docker images", file=sys.stderr, flush=True)
            with _stage(tracker, stage_index, "images"):
                docker_archive(project, ["docker", "image", "load"], staging / "images.tar", "Load images.tar", send=True,
                               on_advance=advance)
        if {"models", *MANAGED_VOLUMES, *SERVICE_TYPES} & set(requested):
            print("\nImport volumes and runtime data", file=sys.stderr, flush=True)

        # Every volume that this import creates is removed again if a later step fails.
        with _stage(tracker, stage_index, "volumes"):
            _import_volumes(project, namespace, requested, targets, staging, replace=replace,
                            restores_accounts=restores_accounts, model_command=model_command, settings=settings,
                            users_options=users_options, had_store=had_store, luntu_lock=luntu_lock,
                            database_lock=database_lock, advance=advance)
        if tracker is not None:
            tracker.done()

    return RestoredBackup(requested, staged.restored_settings)
