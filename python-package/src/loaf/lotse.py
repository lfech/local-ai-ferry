"""Lotse, the collateral-aware training modules for MS-SWIFT, as loaf carries and installs them (LTS-1 to LTS-3).

loaf ships one Lotse release in its package data, `data/lotse/`: the Python package `lotse/` and `release.json`, which
pins its version, the MS-SWIFT version that it is tested with and the SHA-256 of its files (`tree_digest`).
`scripts/vendor-lotse.py` copies a Lotse checkout into it and writes the pin. While research is enabled, every start of
Luntu copies the release and the administrator's plugin files (`[luntu] lotse_plugins`) without a network into the
`lotse/` folder of the training volume (`install`); training workers of the unchanged loaf/swift image mount that folder
read-only. No image is built or changed for Lotse.

The folder in the volume holds `release.json`, `DIGEST` (`install_digest`: the release and the plugins together),
`release/lotse/` and `plugins/`. A start replaces it only when the digest differs, and keeps the replaced copy as
`.lotse-old` until the next change, because a worker that still runs has it mounted.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from types import ModuleType
from typing import Any, Iterable

from . import assets, config

RELEASE_DIR = assets.DATA_DIR / "lotse"
PIN_FILE = RELEASE_DIR / "release.json"
PACKAGE_DIR = RELEASE_DIR / "lotse"
# The folder of the training volume, and where a worker mounts it.
VOLUME_FOLDER = "lotse"
DIGEST_FILE = "DIGEST"
# A plugin is one Python file directly in the host folder; anything else there is ignored.
PLUGIN_SUFFIX = ".py"
MAX_PLUGIN_BYTES = 1 << 20
MAX_PLUGINS = 64
# The copy that the helper container makes: replace the folder only when its digest differs; the previous copy stays as
# .lotse-old until the next change, for a worker that still has it mounted.
INSTALL = """set -eu
cd /runs
if [ -f lotse/DIGEST ] && [ "$(cat lotse/DIGEST)" = "$1" ]; then cat > /dev/null; exit 0; fi
rm -rf .lotse-new
mkdir .lotse-new
tar -x -f - -C .lotse-new --no-same-owner --no-same-permissions
chmod -R a+rX,go-w .lotse-new
rm -rf .lotse-old
if [ -e lotse ]; then mv lotse .lotse-old; fi
mv .lotse-new lotse
"""


class LotseError(Exception):
    """The release or the plugin folder cannot be used; the message names the setting or file."""


# --- The release in the package data ---
def package_files(folder: Path) -> list[str]:
    """The release's files below `folder`, as sorted POSIX paths: every Python file outside `__pycache__`."""
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*.py")
                  if "__pycache__" not in path.relative_to(folder).parts and path.is_file())


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_digest(folder: Path) -> str:
    """The SHA-256 of a package folder: of the lines `SHA256  PATH` that `sha256sum` prints for its files, sorted by
    path. `cd FOLDER && find . -name '*.py' -not -path '*/__pycache__/*' | sed 's|^./||' | LC_ALL=C sort | xargs
    sha256sum | sha256sum` gives the same value."""
    lines = "".join(f"{file_digest(folder / name)}  {name}\n" for name in package_files(folder))
    return hashlib.sha256(lines.encode()).hexdigest()


def pin() -> dict:
    """The pin of the shipped release: `{format, name, version, swift, sha256, files, source}`."""
    try:
        data = json.loads(PIN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LotseError(f"loaf's Lotse release has no readable pin {PIN_FILE}: {exc}") from None
    if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("version", "swift", "sha256")):
        raise LotseError(f"the Lotse pin {PIN_FILE} lacks version, swift or sha256")
    return data


def verify() -> dict:
    """The pin, after checking that the shipped files are the pinned ones."""
    data = pin()
    found = tree_digest(PACKAGE_DIR)
    if found != data["sha256"]:
        raise LotseError(f"loaf's Lotse release differs from its pin: SHA-256 {found}, pinned {data['sha256']}. "
                         "Vendor it again with scripts/vendor-lotse.py.")
    return data


# --- The administrator's plugins ---
def plugins_dir(project: Path, settings: config.Settings) -> Path | None:
    """The host folder of `[luntu] lotse_plugins`, resolved like `sources_dir`; None when blank."""
    configured = settings.research_ui_lotse_plugins
    return None if configured is None else assets.deployment_path(project, configured)


def plugin_files(folder: Path | None) -> list[Path]:
    """The plugin files of the folder, sorted: regular `*.py` files directly in it, no links. Lotse itself checks each
    one's manifest; this only bounds what is copied."""
    if folder is None:
        return []
    if not folder.is_dir():
        raise LotseError(f"[luntu] lotse_plugins {folder} is not a folder.")
    # Lotse skips names that start with _ or . as well.
    found = sorted(path for path in folder.iterdir() if path.suffix == PLUGIN_SUFFIX and not path.name.startswith(("_", "."))
                   and path.is_file() and not path.is_symlink())
    if len(found) > MAX_PLUGINS:
        raise LotseError(f"[luntu] lotse_plugins {folder} holds {len(found)} plugin files; at most {MAX_PLUGINS} are copied.")
    for path in found:
        if path.stat().st_size > MAX_PLUGIN_BYTES:
            raise LotseError(f"the Lotse plugin {path} is larger than 1 MiB.")
    return found


def install_digest(release: dict, plugins: Iterable[Path]) -> str:
    """What the training volume's copy holds: the release's SHA-256 and the name and SHA-256 of every plugin file."""
    lines = [f"release {release['sha256']}"] + [f"plugin {file_digest(path)}  {path.name}" for path in plugins]
    return hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()


def archive(release: dict, plugins: Iterable[Path], digest: str) -> bytes:
    """The tar stream of the volume's copy: release.json, DIGEST, release/lotse/ and plugins/. Regular files only,
    owned by Luntu's user, readable by everyone."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.uid, info.gid, info.mtime = len(data), 0o644, 1000, 1000, 0
            tar.addfile(info, io.BytesIO(data))

        def folder(name: str) -> None:
            info = tarfile.TarInfo(name)
            info.type, info.mode, info.uid, info.gid, info.mtime = tarfile.DIRTYPE, 0o755, 1000, 1000, 0
            tar.addfile(info)

        add("release.json", (json.dumps(release, indent=2, sort_keys=True) + "\n").encode())
        add(DIGEST_FILE, (digest + "\n").encode())
        folder("release")
        folder("plugins")
        for name in package_files(PACKAGE_DIR):
            add(f"release/lotse/{name}", (PACKAGE_DIR / name).read_bytes())
        for path in plugins:
            add(f"plugins/{path.name}", path.read_bytes())
    return buffer.getvalue()


def current_digest(project: Path, settings: config.Settings) -> str | None:
    """The digest that the training volume's copy has after the next start, for the runner's cache of the manifest;
    None while research is off or the plugin folder cannot be read here (the start then says why)."""
    from . import training

    if not training.enabled(settings):
        return None
    try:
        return install_digest(pin(), plugin_files(plugins_dir(project, settings)))
    except (LotseError, OSError):
        return None


# A copy of the volume's helper: the Luntu image without a network, as Luntu's user, with only the training volume.
def install(project: Path, namespace: str, settings: config.Settings, *, image: str, verbose: int = 0) -> str:
    """Copy the release and the plugins into the training volume's lotse/ folder before a start; returns the digest."""
    from . import luntu, training

    release = verify()
    folder = plugins_dir(project, settings)
    if folder is not None and not luntu.visible(project, folder):
        raise LotseError(f"[luntu] lotse_plugins {folder} lies outside the project, where the command guard cannot read "
                         "it: run 'loaf run' on the host once to apply it.")
    plugins = plugin_files(folder)
    digest = install_digest(release, plugins)
    command = [*luntu.HELPER, "--volume", f"{namespace}-{training.VOLUME}:/runs", "--entrypoint", "sh", image, "-c",
               INSTALL, "sh", digest]
    if verbose >= 2:
        print("+ " + " ".join(command[:-3]) + " … " + digest, flush=True)
    result = subprocess.run(command, cwd=project, input=archive(release, plugins, digest), capture_output=True,
                            check=False)
    if result.returncode:
        lines = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise LotseError("Copying Lotse into the training volume failed: "
                         + (lines[-1] if lines else f"the helper ended with {result.returncode}"))
    return digest


# --- The manifest, read in this process ---
def release_package(name: str = "loaf_lotse_release") -> ModuleType:
    """The shipped release as a package of its own name, so that its pure modules (manifest, config, plugins) can be read
    without the worker image. Nothing of it imports torch or MS-SWIFT at this level."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, PACKAGE_DIR / "__init__.py",
                                                  submodule_search_locations=[str(PACKAGE_DIR)])
    if spec is None or spec.loader is None:
        raise LotseError(f"loaf's Lotse release in {PACKAGE_DIR} cannot be loaded")
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    try:
        spec.loader.exec_module(package)
    except BaseException:
        del sys.modules[name]
        raise
    return package


def release_manifest(plugins: Path | None = None) -> dict[str, Any]:
    """`python -m lotse manifest` of the shipped release with the plugin files of `plugins`: their manifests are read
    with `ast.literal_eval`, never run."""
    package = release_package()
    manifest = importlib.import_module(f"{package.__name__}.manifest")
    entries, _paths, problems = manifest.plugins(str(plugins) if plugins is not None else "")
    document = manifest.manifest(package.__version__)
    # manifest() reads LOTSE_PLUGINS of this process; the folder given here takes its place.
    document["modules"] = list(manifest.MODULES) + list(entries.values())
    document["plugin_problems"] = problems
    return document


# --- The training backends ---
# Luntu's states of the backends come from one function, `backend_state` of Luntu's lotse.py; the Configuration page
# loads that file (pure: json, math, re) instead of saying the same in other words.
LUNTU_LOTSE = assets.DATA_DIR / "docker" / "luntu" / "luntu" / "lotse.py"
ENGINE_FILE = "engine.json"
SWITCHED_BACKENDS = {"trl": "research_ui_lotse_trl", "lotse": "research_ui_lotse_engine", "vllm": "research_ui_lotse_vllm"}
# The [luntu] switch of each backend, by the setting's name in the database.
BACKEND_KEYS = {"luntu.lotse_trl": "trl", "luntu.lotse_engine": "lotse", "luntu.lotse_vllm": "vllm"}


def luntu_lotse() -> ModuleType:
    name = "loaf_luntu_lotse"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, LUNTU_LOTSE)
        if spec is None or spec.loader is None:
            raise LotseError(f"Luntu's {LUNTU_LOTSE} cannot be loaded")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
    return sys.modules[name]


def switched_backends(settings: config.Settings) -> list[str]:
    """The backends besides MS-SWIFT that the administrator switched on, for the runner (LOAF_LUNTU_LOTSE_BACKENDS)."""
    return [name for name, field in SWITCHED_BACKENDS.items() if getattr(settings, field)]


def engine_dir(project: Path, settings: config.Settings) -> Path | None:
    """The host folder of `[luntu] lotse_engine_dir`, resolved like `sources_dir`; None when blank."""
    configured = settings.research_ui_lotse_engine_dir
    return None if configured is None else assets.deployment_path(project, configured)


def engine_build(project: Path, settings: config.Settings) -> dict | None:
    """The engine build's engine.json, or None when the folder or the file is missing or unreadable: then the engine is
    unavailable, and nothing else stops."""
    folder = engine_dir(project, settings)
    try:
        document = json.loads((folder / ENGINE_FILE).read_text(encoding="utf-8")) if folder is not None else None
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def backend_states(project: Path, settings: config.Settings, manifest: dict) -> dict[str, dict]:
    """Each training backend's state and sentence as this host knows them: the switches, a GPU worker, the engine
    folder. No TRL image is built (the authors' question B-Q1), so a switched-on TRL is "missing". Luntu's runner says
    the same from its own probes."""
    facts = {"on": set(switched_backends(settings)),
             "gpu": settings.swift_mode != "cpu" and settings.research_ui_gpus != "none",
             "images": {"trl": False}, "engine": engine_build(project, settings),
             "engine_dir": str(settings.research_ui_lotse_engine_dir or "")}
    shown = luntu_lotse().with_states(manifest, facts)["backends"]
    return {name: {"title": entry.get("title", name), "kind": entry.get("kind", "training"), "state": entry["state"],
                   "reason": entry["reason"]} for name, entry in shown.items()}


def report(project: Path, settings: config.Settings) -> dict[str, Any]:
    """What the Configuration page shows of Lotse: the switch, the release, the plugins with their problems, and the
    training backends with their states."""
    from . import luntu

    found: dict[str, Any] = {"enabled": settings.research_ui_lotse, "version": None, "sha256": None, "swift": None,
                             "plugins": [], "plugin_problems": [], "error": None, "backends": {}}
    try:
        release = pin()
        found.update(version=release["version"], sha256=release["sha256"], swift=release["swift"])
        folder = plugins_dir(project, settings)
        if folder is not None and not luntu.visible(project, folder):
            found["error"] = (f"[luntu] lotse_plugins {folder} lies outside the project; the command guard cannot read "
                              "it until 'loaf run' on the host applies it.")
            return found
        plugin_files(folder)
        document = release_manifest(folder)
    except (LotseError, OSError, SyntaxError, ValueError) as exc:
        found["error"] = str(exc)
        return found
    found["plugins"] = [{"id": module["id"], "title": module["title"], "file": module.get("plugin"),
                         "stage": module["stage"]} for module in document["modules"] if module.get("source") == "plugin"]
    found["plugin_problems"] = list(document["plugin_problems"])
    try:
        found["backends"] = backend_states(project, settings, document)
    except (LotseError, OSError, SyntaxError, ValueError) as exc:
        found["error"] = f"the training backends cannot be shown: {exc}"
    return found

