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

from . import assets, config, insight, training, transfer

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
         "terminals": "Needs the chats that own the accounts", "luntu": "Projects, runs and account names, no passwords",
         "telemetry": "Insight telemetry and dashboard data"}
GROUPS = (("project", "Project", ("config", "installers", "source")),
          ("volumes", "Volumes", ("models", "models-research", "research-datasets", "chats", "terminals", "tools",
                                  "models-training", "luntu", "telemetry")))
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


# Measure the current size of each selectable part for the New backup selector.
def create_part_sizes(scope) -> dict[str, int | None]:
    sizes: dict[str, int | None] = {}

    def measured(action) -> int | None:
        try:
            return int(action())
        except Exception:
            return None

    try:
        mcpo_path = config.select_file(scope.layer_dirs, scope.settings.mcpo_config_file)
    except Exception:
        mcpo_path = None
    sizes["config"] = measured(lambda: transfer.entry_stats(
        transfer.config_entries(scope.config_dir, mcpo_definition=mcpo_path))["bytes"])
    sizes["installers"] = measured(lambda: transfer.entry_stats(
        transfer.installer_entries(scope.project_dir, prepare_wheels=False, warn=False))["bytes"])
    sizes["source"] = measured(lambda: transfer.entry_stats(transfer.source_entries(scope.project_dir, backup_dir(scope)))["bytes"])

    try:
        tags = transfer.image_groups(scope.settings, scope.namespace)
        all_tags = tuple(dict.fromkeys(tag for group_tags in tags.values() for tag in group_tags))
        details = transfer.image_details(scope.project_dir, all_tags)
        for group in config.TRANSFER_IMAGES:
            known = [info["size"] for tag in tags.get(group, ())
                     if isinstance((info := details.get(tag)), dict) and isinstance(info.get("size"), int)]
            sizes[IMAGE_PREFIX + group] = sum(known) if known else None
    except Exception:
        pass

    volume_kinds = [kind for identifier, _, kinds in GROUPS if identifier == "volumes" for kind in kinds]
    try:
        stats = transfer.volume_stats(scope.project_dir, scope.namespace, volume_kinds)
        for kind, stat in stats.items():
            if isinstance(stat, Mapping) and isinstance(stat.get("bytes"), int):
                sizes[kind] = stat["bytes"]
    except Exception:
        pass
    return sizes


# The tree of a new backup, with the defaults of BAK-5.
def create_parts(scope, *, sizes: bool = False) -> list[dict]:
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
    if sizes:
        measured = create_part_sizes(scope)
        for group in groups:
            for leaf in group["children"]:
                leaf["size"] = measured.get(leaf["id"])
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


def pauses_luntu(kinds: Iterable[str], *, restore: bool = True) -> bool:
    """Only restoring Luntu's own database needs Luntu to close it; saving and other volumes do not."""
    return restore and "luntu" in set(kinds)


# --- The folders ---
def backup_dir(scope) -> Path:
    return (assets.storage_dir(scope.project_dir) / scope.settings.backup_dir).resolve()


def writable(directory: Path) -> bool:
    probe = directory
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe.is_dir() and os.access(probe, os.W_OK | os.X_OK)


def require_writable(directory: Path) -> None:
    """Refuse an export folder that cannot be written, before anything stops for the export."""
    if not writable(directory):
        problem = "write to" if directory.exists() else "create"
        raise BackupError(f"loaf cannot {problem} the export folder {directory}. Give this account write access to it, choose "
                          "another folder with --backup-dir PATH, or change the setting [transfer] backup_dir (Luntu: "
                          "Configuration, Backup folder).")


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


# The manifest's contents in the shape of the info popup: item sizes, files, members and image identities.
def backup_details(manifest: Mapping, archive: Path | None) -> dict:
    items = []
    for item in manifest.get("items", ()):
        kind = item["type"]
        members = [{"path": member["path"], "size": member["size"]} for member in item.get("members", ())]
        data_bytes = item.get("bytes")
        if data_bytes is None:
            data_bytes = sum(member["size"] for member in members)
        files = item.get("files")
        if files is None:
            files = len(members)
        detail = {"type": kind, "label": LABELS.get(kind, "Images"), "note": NOTES.get(kind),
                  "files": int(files), "bytes": int(data_bytes), "members": members}
        if kind == "images":
            info = item.get("image_details", {})
            detail["images"] = [
                {"tag": tag, "id": (info.get(tag) or {}).get("id"),
                 "size": (info.get(tag) or {}).get("size"), "layers": (info.get(tag) or {}).get("layers")}
                for tag in item.get("images", ())
            ]
        items.append(detail)
    launcher = manifest.get("launcher")
    client = manifest.get("client")
    return {
        "loaf": manifest.get("loaf"), "client": client if client in ("cli", "luntu") else None,
        "format": manifest.get("format"), "version": manifest.get("version"),
        "deployment": manifest.get("deployment"),
        "archive": archive.name if archive is not None else None,
        "archive_size": archive.stat().st_size if archive is not None and archive.is_file() else None,
        "launcher": ({"size": launcher["size"], "sha256": launcher["sha256"]}
                     if isinstance(launcher, Mapping) else None),
        "skip_terminal_server": bool(manifest.get("skip_terminal_server")),
        "skip_mcpo": bool(manifest.get("skip_mcpo")),
        "skip_web_search": bool(manifest.get("skip_web_search")),
        "files": sum(item["files"] for item in items),
        "bytes": sum(item["bytes"] for item in items),
        "items": items,
    }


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
            "parts": restore_parts(manifest) if manifest else [],
            "details": backup_details(manifest, archive) if manifest else None, "error": error}


def scan(directory: Path, minimum: int) -> list[dict]:
    found = []
    for folder in directory.iterdir() if directory.is_dir() else ():
        if FOLDER.fullmatch(folder.name) and folder.is_dir() and not folder.is_symlink():
            found.append(entry(folder, minimum))
    return sorted(found, key=lambda item: (item["created"], item["name"]), reverse=True)


# A timestamp as the ISO text the page shows; the archive file's own mtime is the update time.
def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


# Inspect any export folder or archive file from loaf.json and its filesystem metadata, without hashing.
def inspect_path(selection: Path, minimum: int) -> dict:
    path = Path(selection)
    try:
        if path.is_dir():
            archive = _archive_of(path)
            if archive is None:
                raise BackupError("The folder holds no single loaf archive.")
            manifest = transfer.read_manifest(archive, minimum)
            launcher = (path / transfer.LAUNCHER).is_file() and not (path / transfer.LAUNCHER).is_symlink()
            info = {"path": str(path), "name": path.name, "kind": "folder",
                    "created": _created(manifest, path), "modified": _iso(path.stat().st_mtime),
                    "size": folder_size(path), "launcher": launcher}
        elif path.is_file():
            archive = path
            manifest = transfer.read_manifest(archive, minimum)
            info = {"path": str(path), "name": path.name, "kind": "archive",
                    "created": _created(manifest, path), "modified": _iso(path.stat().st_mtime),
                    "size": path.stat().st_size, "launcher": False}
        else:
            raise BackupError(f"No such export or backup: {path}.")
        info.update({"archive_mtime": _iso(archive.stat().st_mtime),
                     "namespace": config.namespace(manifest["deployment"]),
                     "parts": restore_parts(manifest),
                     "details": backup_details(manifest, archive), "error": None})
        return info
    except BackupError:
        raise
    except transfer.TransferError:
        raise
    except OSError as exc:
        raise BackupError(f"Cannot inspect {path}: {exc}") from exc


# Inspect a path the caller can see: the guard mounts the backup folder at its own path, and loaf on the host sees its
# paths directly. Anything else is not visible.
def inspect_host_path(selection: Path, minimum: int) -> dict:
    path = Path(selection)
    if not path.exists():
        raise BackupError(f"No such export or backup: {path}.")
    return inspect_path(path, minimum)


# Render one inspection as the aligned transfer report that the CLI prints.
def report_inspection(info: Mapping) -> str:
    details = info.get("details") or {}
    archive_size = details.get("archive_size")
    kind = "export folder" if info.get("kind") == "folder" else "archive file"
    lines = [transfer.report(
        "Export inspection",
        ("Path", info.get("path", "")), ("Type", kind), ("Created", info.get("created") or "unknown"),
        ("Modified", info.get("modified") or "unknown"), ("Size", transfer.format_bytes(info.get("size") or 0)),
        ("Archive", details.get("archive") or "unknown"),
        ("Archive size", transfer.format_bytes(archive_size) if isinstance(archive_size, int) else "unknown"),
        ("Archive time", info.get("archive_mtime") or "unknown"),
        ("Deployment", info.get("namespace") or "unknown"),
        ("Loaf version", details.get("loaf") or "unknown"),
        ("Format", str(details.get("version")) if details.get("version") is not None else "unknown"),
        ("Launcher", "present" if info.get("launcher") else "absent"),
    ), "", "Parts"]
    items = details.get("items") or ()
    for item in items:
        lines.append(f"  {item['type']:<16} {item.get('label', ''):<20} "
                     f"{item.get('files', 0):>8} files  {transfer.format_bytes(item.get('bytes', 0)):>10}")
        if item.get("note"):
            lines.append(f"  {'':<16} {item['note']}")
        for image in item.get("images", ()):
            size = transfer.format_bytes(image["size"]) if isinstance(image.get("size"), int) else "unknown"
            lines.append(f"  {'':<16} {image['tag']}  {size}"
                         + (f", {image['layers']} layers" if image.get("layers") is not None else ""))
    if not items:
        lines.append("  (none)")
    skipped = [label for key, label in (("skip_terminal_server", "the terminal server"), ("skip_mcpo", "MCPO"),
                                        ("skip_web_search", "web search")) if details.get(key)]
    if skipped:
        lines.append("")
        lines.append("Import disables: " + ", ".join(skipped) + ".")
    lines.append("")
    lines.append(f"Total: {details.get('files', 0):,} files, {transfer.format_bytes(details.get('bytes', 0))}")
    return "\n".join(lines)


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
        raise BackupError("This is not the name of an export folder.")
    folder = directory / name
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != directory:
        raise BackupError("No such export.")
    return folder


def archive_of(folder: Path, minimum: int) -> transfer.Archive:
    """The opened archive of a folder; one without the launcher opens by its archive file."""
    archive = _archive_of(folder)
    if archive is None:
        raise BackupError("The folder holds no single loaf archive.")
    return transfer.open_archive(folder if (folder / transfer.LAUNCHER).is_file() else archive, minimum=minimum,
                                 verify_launcher=False)


# What a restore that replaces data tells before it is confirmed, on Luntu's page and for loaf import --replace.
def replacement_text(kinds: Iterable[str]) -> str:
    kinds = [kind for kind in transfer.TYPES if kind in set(kinds)]
    aside = [kind for kind in kinds if kind in transfer.MANAGED_VOLUMES or kind in transfer.SERVICE_TYPES]
    direct = [kind for kind in kinds if kind not in aside]
    return " ".join((
        *((f"The current data of {labels(aside)} is moved aside once the archive has been checked, and put back if the "
           "restore fails.",) if aside else ()),
        *((f"What the archive holds of {labels(direct)} replaces the present version directly. It is not put back if a "
           "later step fails.",) if direct else ()),
        *(("The secrets of this deployment stay.",) if "luntu" in kinds else ())))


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
