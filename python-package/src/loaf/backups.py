"""The backups of Luntu's System page (CTL-14): the export folders of `[transfer] backup_dir`, the tree of the
parts to save or restore, the safe name of a folder, and the pause that keeps Luntu away from the volumes while they
are saved or replaced."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from functools import partial
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
from typing import Callable, Iterable, Mapping, Sequence

from . import assets, config, insight, luntu, training, transfer

# The folder of an export: the minute, the namespace name when there is one, and the bundle name.
FOLDER = re.compile(r"[0-9]{8}-[0-9]{4}_(?:[A-Za-z0-9][A-Za-z0-9._-]*_)?" + re.escape(transfer.BUNDLE_NAME) + r"(?:-[0-9]+)?")
IMAGES = "images"
IMAGE_PREFIX = "image:"
GROUP_LABELS = {"ollama": "Ollama", "open-webui": "Open WebUI", "open-terminal": "Terminal server", "mcpo": "MCP tools",
                "web-search": "Web search", "swift": "Research worker", "insight": "Insight"}
LABELS = {"config": "Settings", "installers": "Installers", "source": "Source checkout", "models": "Chat models",
          "models-research": "Research models", "datasets-hub": "Downloaded datasets", "datasets-own": "Own datasets",
          "datasets-sources": "Dataset sources", "chats": "Chats", "terminals": "Terminal files", "tools": "MCP tools",
          "models-training": "Trainings", "accounts": "Accounts", "projects": "Projects and run history",
          "secrets": "Passwords and secrets", "telemetry": "Traces and metrics"}
NOTES = {"config": "Configuration files and the settings of the database",
         "installers": "The cached installers for an offline setup", "source": "The loaf checkout",
         "models": "Also the trained models that were published to Chat",
         "datasets-own": "Uploaded or prepared by the accounts", "datasets-sources": "The files of the sources folder",
         "chats": "With the accounts of Open WebUI", "terminals": "Needs the chats that own the accounts",
         "models-training": "Runs, trained models and evaluations. Models published to Chat are in Chat models; without those, "
                            "publish them again after the import",
         "accounts": "Names and permissions, no passwords", "projects": "Needs the accounts that own them",
         "secrets": "Of Luntu's accounts, OpenLIT and the exports. Encrypts the export",
         "telemetry": "Insight's traces and dashboards"}
# The parts by the question that decides what an export needs: can a part be fetched again, or does it exist only here?
FETCHED, LOCAL = "fetched", "local"
GROUPS = ((FETCHED, "docker-images", "Docker images", (IMAGES,)),
          (FETCHED, "setup-files", "Installers and source", ("installers", "source")),
          (FETCHED, "model-store", "Models", ("models", "models-research")),
          (FETCHED, "datasets", "Datasets", ("datasets-hub",)),
          (LOCAL, "luntu-data", "Luntu", ("config", "accounts", "projects", "secrets")),
          (LOCAL, "webui", "Open WebUI", ("chats", "terminals", "tools")),
          (LOCAL, "research", "Research", ("models-training", "datasets-own", "datasets-sources")),
          (LOCAL, "traces", "Traces and metrics", ("telemetry",)))
# What a restore does with a part that is not simply replaced, and the parts whose present data stays.
EFFECTS = {"models": "adds its models, keeps the others", "models-research": "adds what is missing",
           "datasets-hub": "adds what is missing", "datasets-sources": "adds what is missing",
           "source": "replaces files of the same name", "accounts": "merged",
           "secrets": "for the accounts it adds; replaces those of OpenLIT and the exports"}
KEPT = ("models", *transfer.ADDED_TYPES, "datasets-sources", "accounts")
# Passwords leave and enter a deployment only by an account that manages accounts: an import can bring administrators.
MANAGES_ACCOUNTS = "x.users"
MISSING = "Not in this export"
# The seconds that Luntu has to pause or reopen, and that it counts as absent after.
PAUSE_WAIT = 30.0
PAUSE_SEEN = 5.0


class BackupError(ValueError):
    """The request names no valid backup or part; the message is for the person who asked."""


# --- The tree of parts ---
def _leaf(identifier: str, label: str, *, available: bool = True, reason: str | None = None, default: bool = False,
          size: int | None = None, note: str | None = None, requires: Sequence[str] = ()) -> dict:
    kind = IMAGES if identifier.startswith(IMAGE_PREFIX) else identifier
    leaf = {"id": identifier, "label": label, "available": available, "reason": None if available else reason,
            "default": bool(default and available), "size": size, "stops": stops_services([kind], restore=False),
            "purposes": [purpose for purpose in transfer.PURPOSES if kind in transfer.ALIASES[purpose]]}
    if note:
        leaf["note"] = note
    if requires:
        leaf["requires"] = list(requires)
    return leaf


def _group(origin: str, identifier: str, label: str, children: list[dict]) -> dict:
    return {"id": identifier, "label": label, "origin": origin, "children": children}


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

    sizes["datasets-sources"] = measured(lambda: transfer.entry_stats(
        transfer.sources_entries(training.ui_sources_dir(scope.project_dir, scope.settings)))["bytes"])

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

    try:
        stats = transfer.volume_stats(scope.project_dir, scope.namespace,
                                      [kind for kind in transfer.VOLUME_TYPES if kind != "secrets"])
        for kind, stat in stats.items():
            if isinstance(stat, Mapping) and isinstance(stat.get("bytes"), int):
                sizes[kind] = stat["bytes"]
    except Exception:
        pass
    return sizes


# The tree of a new export, with the defaults of BAK-5.
def create_parts(scope, *, sizes: bool = False) -> list[dict]:
    settings, has = scope.settings, services_of(scope.settings)
    checkout = (scope.project_dir / ".git").is_dir() and shutil.which("git") is not None
    # BAK-5: what [transfer] default_export names; a leaf that the deployment lacks never defaults.
    defaults = transfer.default_types(settings)
    sources = training.ui_sources_dir(scope.project_dir, settings)
    off = {"terminals": (has["terminal"], "The terminal server is off"), "tools": (has["mcpo"], "The MCP tools are off"),
           "telemetry": (has["insight"], "Insight is off"),
           "source": (checkout, "Only a source checkout has a source"),
           **{kind: (has["training"], "Research is off") for kind in transfer.TRAINING_TYPES}}
    if has["training"]:
        off["datasets-sources"] = (sources is not None and sources.is_dir(), "There is no sources folder")
    tags = transfer.image_groups(settings, scope.namespace)
    gone = {"open-terminal": (has["terminal"], "The terminal server is off"),
            "mcpo": (has["mcpo"], "The MCP tools are off"), "web-search": (has["web-search"], "Web search is off"),
            "swift": (has["training"], "Research is off"), "insight": (has["insight"], "Insight is off")}

    def parts(kind: str) -> list[dict]:
        if kind == IMAGES:
            return [_leaf(IMAGE_PREFIX + name, GROUP_LABELS[name], available=gone.get(name, (True, None))[0],
                          reason=gone.get(name, (True, None))[1], default=IMAGES in defaults and name in settings.default_images_included,
                          note=", ".join(tags[name])) for name in config.TRANSFER_IMAGES]
        available, reason = off.get(kind, (True, None))
        return [_leaf(kind, LABELS[kind], available=available, reason=reason, default=kind in defaults,
                      note=NOTES.get(kind), requires=transfer.REQUIRED_TYPES.get(kind, ()))]

    groups = [_group(origin, identifier, label, [leaf for kind in kinds for leaf in parts(kind)])
              for origin, identifier, label, kinds in GROUPS]
    if sizes:
        measured = create_part_sizes(scope)
        for group in groups:
            for leaf in group["children"]:
                leaf["size"] = measured.get(leaf["id"])
    return groups


def restore_parts(manifest: Mapping, namespace: str | None = None) -> list[dict]:
    """The same tree for a restore, with every part that the export holds checked and what the restore does with it. Into the
    deployment `namespace`, an export of another one brings only the types that belong to no deployment (RST-5)."""
    items = {item["type"]: item for item in manifest.get("items", ())}
    foreign = namespace is not None and config.namespace(manifest["deployment"]) != namespace

    def part(kind: str) -> dict:
        # One images.tar holds every image group, and docker image load takes it whole.
        images = kind == IMAGES
        label, note = ("Docker images", None) if images else (LABELS[kind], NOTES.get(kind))
        if kind not in items:
            return _leaf(kind, label, available=False, reason=MISSING)
        item = items[kind]
        belongs = foreign and kind not in transfer.PORTABLE_TYPES
        # The command guard sees the project's code read-only (RUI-10).
        on_host = kind in ("source", "datasets-sources") and luntu.in_guard()
        leaf = _leaf(kind, label, default=True, available=not (belongs or on_host),
                     reason=f"Restore it on the host: loaf import {kind}" if on_host else "Belongs to the deployment that exported it",
                     size=int(item.get("bytes", sum(member["size"] for member in item["members"]))),
                     note=", ".join(item.get("images", ())) or None if images else note,
                     requires=[need for need in transfer.REQUIRED_TYPES.get(kind, ()) if need in items])
        # A restore takes everything that the export holds, also what a new export leaves out at first.
        purposes = list(dict.fromkeys((*leaf["purposes"], "backup")))
        return {**leaf, "purposes": purposes, "stops": stops_services([kind], restore=True), "effect": EFFECTS.get(kind, "replaces"),
                "replaces": kind not in KEPT}

    return [_group(origin, identifier, label, [part(kind) for kind in kinds]) for origin, identifier, label, kinds in GROUPS]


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


def import_stops(kinds: Iterable[str], *, replace: bool) -> bool:
    """Whether loaf import stops the services: to replace data, or to add to volumes that Luntu keeps open."""
    kinds = set(kinds)
    return stops_services(kinds, restore=True) and (replace or bool(kinds & {*transfer.ADDED_TYPES, "accounts"}))


def freezes_research(kinds: Iterable[str]) -> bool:
    """Whether a restore writes the volumes of research data, which Luntu must not change meanwhile."""
    return bool((set(transfer.RESEARCH_TYPES) - set(transfer.LUNTU_TYPES)) & set(kinds))


def pauses_luntu(kinds: Iterable[str], *, restore: bool = True) -> bool:
    """Only restoring Luntu's own database needs Luntu to close it; saving and other volumes do not."""
    return restore and bool(set(transfer.LUNTU_TYPES) & set(kinds))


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
        # The command line writes local time and the guard UTC; the list compares the texts.
        with suppress(ValueError):
            return datetime.fromisoformat(text).astimezone(timezone.utc).isoformat()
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
        "encrypted": "encryption" in manifest,
        # Whether the Luntu password that the export password came from opens it, too.
        "from_luntu": bool((manifest.get("encryption") or {}).get("luntu")),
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


# The exports that passed a check, beside the folders and not in them: a copy on another host has to be checked there.
VERIFIED = ".verified.json"


def _verified(directory: Path) -> dict:
    try:
        found = json.loads((directory / VERIFIED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def verified_at(folder: Path, archive: Path | None) -> str | None:
    """When the archive of a folder passed a complete check, or None. A changed archive has not passed it."""
    mark = _verified(folder.parent).get(folder.name)
    try:
        if archive is None or not isinstance(mark, dict) or not isinstance(mark.get("time"), str):
            return None
        info = archive.stat()
    except OSError:
        return None
    return mark["time"] if [mark.get("size"), mark.get("modified")] == [info.st_size, info.st_mtime_ns] else None


def verify(archive: transfer.Archive, namespace: str, *, sha256_hex: str | None = None) -> None:
    """Check a whole archive, and remember the result of an export folder for the list."""
    before = None
    with suppress(OSError):
        before = archive.path.stat()
    passed = False
    try:
        transfer.verify_backup(archive, namespace, sha256_hex=sha256_hex)
        passed = True
    finally:
        folder = archive.path.parent
        if before is not None and archive.stream is None and FOLDER.fullmatch(folder.name):
            marks = {name: mark for name, mark in _verified(folder.parent).items()
                     if name != folder.name and (folder.parent / name).is_dir()}
            if passed:
                marks[folder.name] = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                      "size": before.st_size, "modified": before.st_mtime_ns}
            # A folder that cannot be written, such as one on a read-only disk, only keeps no mark.
            with suppress(OSError):
                draft = folder.parent / f"{VERIFIED}.{os.getpid()}"
                draft.write_text(json.dumps(marks, indent=1), encoding="utf-8")
                draft.replace(folder.parent / VERIFIED)


def entry(folder: Path, minimum: int, namespace: str | None = None) -> dict:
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
            "parts": restore_parts(manifest, namespace) if manifest else [],
            "details": backup_details(manifest, archive) if manifest else None, "error": error,
            "verified": verified_at(folder, archive) if manifest else None}


def scan(directory: Path, minimum: int, namespace: str | None = None) -> list[dict]:
    found = []
    for folder in directory.iterdir() if directory.is_dir() else ():
        if FOLDER.fullmatch(folder.name) and folder.is_dir() and not folder.is_symlink():
            found.append(entry(folder, minimum, namespace))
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
                     "details": backup_details(manifest, archive), "error": None,
                     "verified": verified_at(archive.parent, archive)})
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
        ("Encrypted", "yes, except its list of contents" if details.get("encrypted") else "no"),
        ("Launcher", "present" if info.get("launcher") else "absent"),
        ("Verified", info.get("verified") or "not on this host"),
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
            "encrypt": scope.settings.encrypt_exports, "parts": create_parts(scope),
            "backups": scan(directory, scope.settings.archive_version_min, scope.namespace),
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


def unlock_own(scope, archive: transfer.Archive) -> bool:
    """Open an encrypted export with one of this deployment's own export passwords. Returns whether it is open."""
    return transfer.unlocked(archive) or \
        transfer.unlock_saved(archive, luntu.export_passwords(scope.project_dir, scope.namespace)) is not None


class Locks:
    """Which saved export password opens each encrypted export, for the padlocks of the Exports page.

    Trying a password takes a moment and 128 MiB of memory. So this process remembers the answers, by a hash with a random
    key instead of the password, and tries only new exports and new passwords."""

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)
        # Whether a password opens an export, by the export's fingerprint and the hash of the password.
        self._tried: dict[tuple[str, bytes], bool] = {}
        self._saved: Mapping[str, str] | None = None
        self._passwords: list[tuple[str, bytes]] = []

    def pending(self, scope, saved: Mapping[str, str]) -> tuple[dict[str, str], list[Callable[[], None]]]:
        """The fingerprint of each encrypted export by the name of its folder, and the tries that are missing. saved names
        the export passwords with their days: only when they changed, or an export is new, are the passwords read."""
        found: dict[str, tuple[str, transfer.Archive]] = {}
        directory = backup_dir(scope)
        for folder in sorted(directory.iterdir()) if directory.is_dir() else ():
            # The list names what is wrong with an export that cannot be read.
            with suppress(BackupError, transfer.TransferError, OSError):
                archive = archive_of(folder_of(scope, folder.name), scope.settings.archive_version_min)
                if archive.encrypted:
                    found[folder.name] = (transfer.fingerprint(archive), archive)
        known = {mark for mark, _ in self._tried}
        if saved != self._saved or any(mark not in known for mark, _ in found.values()):
            passwords = luntu.export_passwords(scope.project_dir, scope.namespace)
            self._passwords = [(entry["name"], self._hash(entry["value"])) for entry in passwords]
            self._saved = dict(saved)
        else:
            passwords = []
        return {name: mark for name, (mark, _) in found.items()}, [
            partial(self._try, mark, archive, entry["value"]) for mark, archive in found.values() for entry in passwords]

    def _hash(self, password: str) -> bytes:
        return hmac.digest(self._key, password.encode(), "sha256")

    def _try(self, mark: str, archive: transfer.Archive, password: str) -> None:
        tried = (mark, self._hash(password))
        if tried not in self._tried and not any(self._tried.get((mark, hashed)) for _, hashed in self._passwords):
            try:
                self._tried[tried] = transfer.fits(archive, password)
            except (transfer.TransferError, OSError):
                self._tried[tried] = False

    def answer(self, marks: Mapping[str, str]) -> dict[str, str | None]:
        """The name of the saved password that opens each export, or None."""
        return {name: next((password for password, hashed in self._passwords if self._tried.get((mark, hashed))), None)
                for name, mark in marks.items()}


# What a restore that replaces data tells before it is confirmed, on Luntu's page and for loaf import --replace.
def contents(kinds: Iterable[str], groups: Iterable[str] = ()) -> list[dict]:
    """What a new export holds, for its confirmation: a row for each group of the dialog, what was made here first."""
    kinds, lists = set(kinds), []
    for origin, title in ((LOCAL, "Made here"), (FETCHED, "Downloaded or built")):
        items = []
        for _, _, label, members in (group for group in GROUPS if group[0] == origin):
            names = [LABELS[kind] for kind in members if kind in kinds and kind != IMAGES]
            if IMAGES in members and IMAGES in kinds:
                names = [GROUP_LABELS[name] for name in groups]
            if names:
                items.append({"label": label, **({"note": ", ".join(names)} if names != [label] else {})})
        if items:
            lists.append({"title": title, "items": items})
    return lists


def _replaced(kinds: Iterable[str]) -> tuple[list[str], list[str]]:
    """The types whose data comes back when a restore fails, and those that it replaces directly."""
    kinds = [kind for kind in transfer.TYPES if kind in set(kinds)]
    aside = [kind for kind in kinds if kind in transfer.MANAGED_VOLUMES or kind in transfer.SERVICE_TYPES]
    return ([kind for kind in aside if kind not in (*KEPT, "secrets")],
            [kind for kind in kinds if kind == "secrets" or kind not in (*aside, *KEPT)])


# What a restore does to the present data, for its confirmation: the parts by what happens to them.
RESTORE_NOTES = {"accounts": "The administrators and passwords of this deployment stay",
                 "secrets": "Of OpenLIT and the exports. The accounts that you have keep theirs. The present export password "
                            "stays as a former one on the Secrets page",
                 "source": "Only files of the same name"}


def replacements(kinds: Iterable[str], tree: Mapping[str, Mapping]) -> list[dict]:
    aside, direct = _replaced(kinds)

    def item(kind: str) -> dict:
        size = tree[kind].get("size") if kind in tree else None
        return {"label": tree[kind]["label"] if kind in tree else LABELS.get(kind, "Docker images"),
                **({"note": RESTORE_NOTES[kind]} if kind in RESTORE_NOTES else {}),
                **({"size": transfer.format_bytes(size)} if isinstance(size, int) else {})}

    return [{"title": title, "note": note, "items": [item(kind) for kind in chosen]} for title, note, chosen in (
        ("Replaces your current data", "It comes back if the restore fails.", aside),
        ("Replaces directly", "The present version does not come back if a later step fails.", direct),
        ("Adds", "What you have stays.", [kind for kind in kinds if kind in KEPT])) if chosen]


def replacement_text(kinds: Iterable[str]) -> str:
    kinds = set(kinds)
    aside, direct = _replaced(kinds)
    return " ".join((
        *((f"The current data of {labels(aside)} is moved aside once the archive has been checked, and put back if the "
           "restore fails.",) if aside else ()),
        *((f"What the archive holds of {labels(direct)} replaces the present version directly. It is not put back if a "
           "later step fails.",) if direct else ()),
        *((f"What this deployment lacks of {labels(kind for kind in transfer.TYPES if kind in kinds & set(KEPT) - {'accounts'})} "
           "is added; the rest stays.",) if kinds & set(KEPT) - {"accounts"} else ()),
        *(("The passwords and administrators of this deployment stay; the other accounts are merged.",) if "accounts" in kinds else ())))


def delete_folder(scope, name: str) -> None:
    folder = folder_of(scope, name)
    # In a shared export folder another user may only read it. The rename would work there and hide what stays on the disk.
    if not os.access(folder, os.W_OK | os.X_OK):
        raise BackupError(f"{folder.name} belongs to another user of this computer (UID {folder.stat().st_uid}), who can delete "
                          f"it there with: loaf export --remove --archive {folder.name}")
    # Rename first: a failure then never leaves a half-deleted folder that still looks like a backup.
    hidden = folder.with_name(f".deleting-{folder.name}")
    folder.rename(hidden)
    shutil.rmtree(hidden)


# --- The password of one export ---
class EnteredPasswords:
    """The passwords that were entered for one export each. Only the memory of the guard holds them: a command names one by
    its reference, and the export takes it out."""
    LIMIT = 16
    SECONDS = 12 * 3600.0

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self._kept: dict[str, tuple[float, str]] = {}

    def _forget(self, limit: int) -> None:
        now = self._clock()
        self._kept = dict([(reference, kept) for reference, kept in self._kept.items() if kept[0] > now][-limit:])

    def keep(self, password: str) -> str:
        reference = secrets.token_urlsafe(16)
        with self._lock:
            self._forget(self.LIMIT - 1)
            self._kept[reference] = (self._clock() + self.SECONDS, password)
        return reference

    def holds(self, reference) -> bool:
        with self._lock:
            self._forget(self.LIMIT)
            return isinstance(reference, str) and reference in self._kept

    def take(self, reference) -> str | None:
        with self._lock:
            self._forget(self.LIMIT)
            return self._kept.pop(reference, (0.0, None))[1] if isinstance(reference, str) else None


ENTERED = EnteredPasswords()


# --- The pause of Luntu ---
class Pause:
    """What the guard tells Luntu while a transfer saves or replaces the volumes that Luntu uses.

    Luntu polls `poll()`, closes its databases and acknowledges. The transfer starts only when Luntu has acknowledged,
    or when Luntu has not asked for the state recently, which means it does not run.

    `freeze()` is the lighter form for the research volumes: Luntu goes on showing its pages and refuses every change of
    research data. A pause can run inside of it.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._lock = threading.Lock()
        self._clock, self._sleep = clock, sleep
        self._requested = False
        self._acknowledged = False
        self._frozen = False
        self._freeze_acknowledged = False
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
            requested, frozen = self._requested, self._frozen
        return {"paused": requested, "read_only": frozen, **self.status()}

    def acknowledge(self, paused: bool | None = None, read_only: bool | None = None) -> None:
        with self._lock:
            self._seen = self._clock()
            if paused is not None:
                self._acknowledged = paused
            if read_only is not None:
                self._freeze_acknowledged = read_only

    def progress(self, text: str | None) -> None:
        with self._lock:
            self._progress = text

    def _present(self) -> bool:
        with self._lock:
            return self._seen is not None and self._clock() - self._seen < PAUSE_SEEN

    def _wait(self, paused: bool, limit: float, *, freeze: bool = False) -> bool:
        deadline = self._clock() + limit
        while self._present():
            with self._lock:
                if (self._freeze_acknowledged if freeze else self._acknowledged) == paused:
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

    @contextmanager
    def freeze(self, *, limit: float = PAUSE_WAIT):
        """Keep Luntu from changing research data: uploads, downloads, trainings and deletions."""
        with self._lock:
            self._frozen = True
        try:
            if not self._wait(True, limit, freeze=True):
                raise BackupError("Luntu is still receiving or changing research data. Nothing changed. Try again when it is done.")
            yield
        finally:
            with self._lock:
                self._frozen = False
            self._wait(False, limit, freeze=True)
