"""The backups of Luntu's System page (CTL-14): the export folders of `[transfer] backup_dir`, the checkbox tree of the
parts to save or restore, the safe name of a folder, and the pause that keeps Luntu away from the volumes while they
are saved or replaced."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Callable, Iterable, Mapping, Sequence

from . import config, insight, training, transfer

# The folder of an export: the minute, the namespace name when there is one, and the bundle name.
FOLDER = re.compile(r"[0-9]{8}-[0-9]{4}_(?:[A-Za-z0-9][A-Za-z0-9._-]*_)?" + re.escape(transfer.BUNDLE_NAME) + r"(?:-[0-9]+)?")
IMAGES = "images"
IMAGE_PREFIX = "image:"
GROUP_LABELS = {"ollama": "Ollama", "open-webui": "Open WebUI", "open-terminal": "Terminal server", "mcpo": "MCP tools",
                "web-search": "Web search", "swift": "Research worker", "insight": "Insight"}
LABELS = {"config": "Settings", "installers": "Installers", "source": "Source checkout", "models": "Chat models",
          "models-research": "Research models", "research-datasets": "Research datasets", "chats": "Chats",
          "terminals": "Terminal files", "tools": "MCP tools", "models-training": "Trainings", "luntu": "Luntu",
          "telemetry": "Telemetry"}
NOTES = {"config": "Configuration files and the settings of the database",
         "installers": "The cached installers for an offline setup", "source": "The loaf checkout",
         "terminals": "Needs the chats that own the accounts", "luntu": "Projects, runs and account names, no passwords"}
GROUPS = (("project", "Project", ("config", "installers", "source")),
          ("volumes", "Volumes", ("models", "models-research", "research-datasets", "chats", "terminals", "tools",
                                  "models-training", "luntu")),
          ("insight", "Insight", ("telemetry",)))
# The seconds that Luntu has to pause or reopen, and that it counts as absent after.
PAUSE_WAIT = 30.0
PAUSE_SEEN = 5.0


class BackupError(ValueError):
    """The request names no valid backup or part; the message is for the person who asked."""


# --- The tree of parts ---
def _leaf(identifier: str, label: str, *, available: bool = True, reason: str | None = None, default: bool = False,
          size: int | None = None, note: str | None = None, requires: Sequence[str] = ()) -> dict:
    leaf = {"id": identifier, "label": label, "available": available, "reason": None if available else reason,
            "default": bool(default and available), "size": size}
    if note:
        leaf["note"] = note
    if requires:
        leaf["requires"] = list(requires)
    return leaf


def _group(identifier: str, label: str, children: list[dict]) -> dict:
    return {"id": identifier, "label": label, "children": children}


def services_of(settings: config.Settings) -> dict[str, bool]:
    """Which optional services the deployment has; they decide the parts that an export offers."""
    return {"terminal": settings.terminal_server_enabled, "mcpo": settings.mcpo_enabled,
            "web-search": settings.web_search_enabled, "training": training.enabled(settings),
            "insight": any(insight.enabled(settings, name) for name in insight.DASHBOARDS)}


# The tree of a new backup, with the defaults of BAK-5.
def create_parts(scope) -> list[dict]:
    settings, has = scope.settings, services_of(scope.settings)
    checkout = (scope.project_dir / ".git").is_dir() and shutil.which("git") is not None
    # BAK-5: the volumes and parts that the [transfer] defaults list; a leaf that the deployment lacks never defaults.
    defaults = {*settings.default_volumes_included, *settings.default_optional_parts}
    off = {"terminals": (has["terminal"], "The terminal server is off"), "tools": (has["mcpo"], "The MCP tools are off"),
           "telemetry": (has["insight"], "Insight is off"),
           "source": (checkout, "Only a source checkout has a source"),
           **{kind: (has["training"], "Research is off") for kind in transfer.TRAINING_TYPES}}
    groups = []
    for identifier, label, kinds in GROUPS:
        leaves = [_leaf(kind, LABELS[kind], available=off.get(kind, (True, None))[0], reason=off.get(kind, (True, None))[1],
                        default=kind in defaults, note=NOTES.get(kind),
                        requires=transfer.REQUIRED_TYPES.get(kind, ())) for kind in kinds]
        groups.append(_group(identifier, label, leaves))
        if identifier == "project":
            tags = transfer.image_groups(settings, scope.namespace)
            gone = {"open-terminal": (has["terminal"], "The terminal server is off"),
                    "mcpo": (has["mcpo"], "The MCP tools are off"), "web-search": (has["web-search"], "Web search is off"),
                    "swift": (has["training"], "Research is off"), "insight": (has["insight"], "Insight is off")}
            images = [_leaf(IMAGE_PREFIX + name, GROUP_LABELS[name], available=gone.get(name, (True, None))[0],
                            reason=gone.get(name, (True, None))[1], default=name in settings.default_images_included,
                            note=", ".join(tags[name]))
                      for name in config.TRANSFER_IMAGES]
            groups.append(_group(IMAGES, "Images", images))
    return groups


# The tree of what a backup holds, every part checked.
def restore_parts(manifest: Mapping) -> list[dict]:
    items = {item["type"]: item for item in manifest.get("items", ())}

    def size(kind: str) -> int:
        item = items[kind]
        return int(item.get("bytes", sum(member["size"] for member in item["members"])))

    groups = []
    for identifier, label, kinds in GROUPS:
        leaves = [_leaf(kind, LABELS[kind], default=True, size=size(kind), note=NOTES.get(kind),
                        requires=[need for need in transfer.REQUIRED_TYPES.get(kind, ()) if need in items])
                  for kind in kinds if kind in items]
        if leaves:
            groups.append(_group(identifier, label, leaves))
        if identifier == "project" and IMAGES in items:
            # One images.tar holds every group, and docker image load takes it whole.
            tags = items[IMAGES].get("images", ())
            groups.append(_group(IMAGES, "Images", [_leaf(IMAGES, "All saved images", default=True, size=size(IMAGES),
                                                             note=", ".join(tags) or None)]))
    return groups


def leaves(tree: Iterable[Mapping]) -> dict[str, Mapping]:
    return {leaf["id"]: leaf for group in tree for leaf in group.get("children", ())}


def _chosen(parts, tree: list[dict]) -> list[str]:
    known = leaves(tree)
    if not isinstance(parts, list) or not all(isinstance(part, str) for part in parts):
        raise BackupError("parts must be a list of part names.")
    if unknown := [part for part in parts if part not in known]:
        raise BackupError(f"Unknown part {unknown[0]}.")
    if unavailable := [part for part in parts if not known[part].get("available", True)]:
        raise BackupError(f"{known[unavailable[0]]['label']}: {known[unavailable[0]].get('reason') or 'not available'}.")
    # A part that needs another one takes it along.
    chosen = list(dict.fromkeys(parts))
    for part in list(chosen):
        chosen += [need for need in known[part].get("requires", ()) if need not in chosen]
    if not chosen:
        raise BackupError("Select at least one part.")
    return chosen


# The archive types and image groups of a new backup's parts.
def create_selection(scope, parts) -> tuple[tuple[str, ...], tuple[str, ...]]:
    chosen = _chosen(parts, create_parts(scope))
    groups = tuple(name[len(IMAGE_PREFIX):] for name in chosen if name.startswith(IMAGE_PREFIX))
    kinds = {name for name in chosen if not name.startswith(IMAGE_PREFIX)} | ({"images"} if groups else set())
    return tuple(kind for kind in transfer.TYPES if kind in kinds), groups


# The archive types to restore.
def restore_selection(manifest: Mapping, parts) -> tuple[str, ...]:
    chosen = _chosen(parts, restore_parts(manifest))
    return tuple(kind for kind in transfer.TYPES if kind in chosen)


def labels(kinds: Iterable[str], groups: Iterable[str] = ()) -> str:
    texts = [LABELS.get(kind, "Images") for kind in kinds if kind != "images"]
    if groups:
        texts.append("images (" + ", ".join(GROUP_LABELS[name] for name in groups) + ")")
    elif "images" in kinds:
        texts.append("images")
    return ", ".join(texts)


def stops_services(kinds: Iterable[str], *, restore: bool) -> bool:
    """Whether a transfer of these types stops the services of chat, research and insight. A save needs it for
    the types that services write; a restore replaces the models and the research volumes too."""
    kinds = set(kinds)
    return bool(kinds & {*transfer.SERVICE_TYPES, *(("models", *transfer.RESEARCH_TYPES) if restore else ())})


def pauses_luntu(kinds: Iterable[str]) -> bool:
    return bool(set(kinds) & set(transfer.RESEARCH_TYPES))


# --- The folders ---
def backup_dir(scope) -> Path:
    return (scope.project_dir / scope.settings.backup_dir).resolve()


def writable(directory: Path) -> bool:
    probe = directory
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe.is_dir() and os.access(probe, os.W_OK | os.X_OK)


def folder_size(folder: Path) -> int:
    total = 0
    for entry in os.scandir(folder):
        try:
            if entry.is_file(follow_symlinks=False):
                total += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def _archive_of(folder: Path) -> Path | None:
    found = [path for path in sorted(folder.glob("*.tar.gz")) if transfer.begins_with_manifest(path)]
    return found[0] if len(found) == 1 else None


def _created(manifest: Mapping | None, folder: Path) -> str:
    text = manifest.get("created") if manifest else None
    if isinstance(text, str):
        return text
    return datetime.fromtimestamp(folder.stat().st_mtime, timezone.utc).isoformat()


def entry(folder: Path, minimum: int) -> dict:
    """One backup folder as the page lists it. Only loaf.json, the first member, is read, and nothing is hashed."""
    manifest = error = None
    archive = _archive_of(folder)
    try:
        if archive is None:
            raise transfer.TransferError("The folder holds no single loaf archive.")
        manifest = transfer.read_manifest(archive, minimum)
    except (OSError, transfer.TransferError) as exc:
        error = str(exc)
    return {"name": folder.name, "created": _created(manifest, folder), "size": folder_size(folder),
            "namespace": config.namespace(manifest["deployment"]) if manifest else "",
            "launcher": (folder / transfer.LAUNCHER).is_file() and not (folder / transfer.LAUNCHER).is_symlink(),
            "parts": restore_parts(manifest) if manifest else [], "error": error}


def scan(directory: Path, minimum: int) -> list[dict]:
    found = []
    for folder in directory.iterdir() if directory.is_dir() else ():
        if FOLDER.fullmatch(folder.name) and folder.is_dir() and not folder.is_symlink():
            found.append(entry(folder, minimum))
    return sorted(found, key=lambda item: (item["created"], item["name"]), reverse=True)


def launcher_available(scope) -> bool:
    try:
        transfer.release_executable(scope.project_dir)
    except (OSError, transfer.TransferError):
        return False
    return True


def listing(scope, running: Mapping | None) -> dict:
    directory = backup_dir(scope)
    return {"dir": str(directory), "writable": writable(directory), "launcher": launcher_available(scope),
            "parts": create_parts(scope), "backups": scan(directory, scope.settings.archive_version_min),
            "running": dict(running) if running else None}


def folder_of(scope, name) -> Path:
    """The export folder that a name selects: a direct, real folder of the backup directory and nothing else."""
    directory = backup_dir(scope)
    if not isinstance(name, str) or not FOLDER.fullmatch(name):
        raise BackupError("This is not the name of a backup folder.")
    folder = directory / name
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != directory:
        raise BackupError("No such backup.")
    return folder


def archive_of(folder: Path, minimum: int) -> transfer.Archive:
    """The opened archive of a folder; one without the launcher opens by its archive file."""
    archive = _archive_of(folder)
    if archive is None:
        raise BackupError("The folder holds no single loaf archive.")
    return transfer.open_archive(folder if (folder / transfer.LAUNCHER).is_file() else archive, minimum=minimum,
                                 verify_launcher=False)


def delete_folder(scope, name: str) -> None:
    folder = folder_of(scope, name)
    # Rename first: a failure then never leaves a half-deleted folder that still looks like a backup.
    hidden = folder.with_name(f".deleting-{folder.name}")
    folder.rename(hidden)
    shutil.rmtree(hidden)


# --- The pause of Luntu ---
class Pause:
    """What the guard tells Luntu while a transfer saves or replaces the volumes that Luntu uses.

    Luntu polls `poll()`, closes its databases and acknowledges. The transfer starts only when Luntu has acknowledged,
    or when Luntu has not asked for the state recently, which means it does not run.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._lock = threading.Lock()
        self._clock, self._sleep = clock, sleep
        self._requested = False
        self._acknowledged = False
        self._seen: float | None = None
        self._title: str | None = None
        self._progress: str | None = None
        self._result: str | None = None
        self._error: str | None = None

    def status(self) -> dict:
        with self._lock:
            return {"restoring": self._requested, "title": self._title if self._requested else None,
                    "progress": self._progress if self._requested else None,
                    "result": None if self._requested else self._result,
                    "error": None if self._requested else self._error}

    def poll(self) -> dict:
        with self._lock:
            self._seen = self._clock()
            requested = self._requested
        return {"paused": requested, **self.status()}

    def acknowledge(self, paused: bool) -> None:
        with self._lock:
            self._seen = self._clock()
            self._acknowledged = bool(paused)

    def progress(self, text: str | None) -> None:
        with self._lock:
            self._progress = text

    def _present(self) -> bool:
        with self._lock:
            return self._seen is not None and self._clock() - self._seen < PAUSE_SEEN

    def _wait(self, paused: bool, limit: float) -> bool:
        deadline = self._clock() + limit
        while self._present():
            with self._lock:
                if self._acknowledged == paused:
                    return True
            if self._clock() >= deadline:
                return False
            self._sleep(0.2)
        # Luntu does not ask: it does not run, and nothing of it holds the volumes.
        return True

    @contextmanager
    def hold(self, title: str, *, limit: float = PAUSE_WAIT):
        with self._lock:
            self._requested, self._title, self._progress = True, title, None
            self._result = self._error = None
        failure = None
        try:
            if not self._wait(True, limit):
                raise BackupError("Luntu did not pause in time. Nothing changed.")
            yield
        except BaseException as exc:
            failure = str(exc) or type(exc).__name__
            raise
        finally:
            with self._lock:
                self._requested = False
                self._result = "failed" if failure else "done"
                self._error = failure
            self._wait(False, limit)
