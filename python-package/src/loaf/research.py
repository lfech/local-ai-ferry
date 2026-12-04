"""Live model research: the research controller's lifecycle, its commands and the staging of recipes.

With [research] enabled = true, the Ollama serving containers start every model runner through the research
hook and run the research dispatcher. The controller is an optional service that loaf run research starts
without touching the serving containers; it reaches Ollama's runners only through the dispatcher.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Sequence
import urllib.request

from . import assets, config
from .deployment import SERVICES, Step

IMAGE = "loaf/research"
SERVICE = "research-controller"
PROFILE = "research"
CLIENT = ("python3", "/opt/loaf-research/client.py")
DISPATCHER_PORT = 8085
# The research subcommands that the controller's client runs, with whether they take a run ID.
COMMANDS = {"submit": "NAME|FILE", "list": "", "show": "RUN", "cancel": "RUN", "export": "RUN", "reproduce": "RUN",
            "runners": "", "capabilities": ""}
RECIPES_DIR = Path("research/recipes")
EXPERIMENTS_DIR = Path("research/experiments")
ADAPTERS_DIR = Path("research/adapters")
DOWNLOAD_CHUNK = 1 << 20


class ResearchError(ValueError):
    """Research cannot run with the current settings, files or services."""


def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


def volume_names(namespace: str) -> tuple[str, str]:
    """The research configuration volume and the research runs volume."""
    return f"{namespace}-research", f"{namespace}-research-runs"


def compose_files(settings: config.Settings) -> tuple[Path, ...]:
    if not settings.research_enabled:
        return ()
    files = (assets.DATA_DIR / "compose.research.yml",)
    if settings.research_api_port is not None:
        files += (assets.DATA_DIR / "compose.research-publish.yml",)
    if settings.research_otlp_network:
        files += (assets.DATA_DIR / "compose.research-telemetry.yml",)
    return files


def lifecycle_steps(action: str, *, wait_timeout: int, remove_containers: bool = True) -> list[Step]:
    """Start, restart or stop only the controller. --no-deps keeps Compose from recreating a changed Ollama."""
    if action == "stop":
        arguments = ("down", SERVICE) if remove_containers else ("stop", SERVICE)
        return [Step((PROFILE,), arguments, "Stop the research controller")]
    startup = ("up", "-d", "--no-build", "--pull", "never", "--no-deps",
               *(("--force-recreate",) if action == "restart" else ()), "--wait",
               *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), SERVICE)
    verb = "Recreate" if action == "restart" else "Start"
    return [Step((PROFILE,), startup, f"{verb} the research controller")]


def dispatcher_check(serving: str) -> Step:
    """Ask the serving profile's Ollama container whether research is on and its dispatcher listens."""
    script = (f'test "${{LOAF_RESEARCH_ENABLE:-false}}" = true && exec 3<>/dev/tcp/127.0.0.1/{DISPATCHER_PORT}')
    return Step((serving,), ("exec", "-T", SERVICES[serving][0], "bash", "-c", script), "Check the research dispatcher")


def client_step(command: str, *arguments: str) -> Step:
    return Step((PROFILE,), ("exec", "-T", SERVICE, *CLIENT, command, *arguments),
                f"Run research {command} in the controller")


def find_files(layer_dirs: Sequence[Path], directory: Path, pattern: str = "*.json") -> dict[str, Path]:
    """The files of one research directory across the settings layers; a higher layer wins by name."""
    found = {}
    for layer in layer_dirs:
        for path in sorted((layer / directory).glob(pattern)):
            found[path.stem if pattern == "*.json" else path.name] = path
    return found


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise ResearchError(f"{path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ResearchError(f"{path}: expected a JSON object")
    return value


def recipe_files(layer_dirs: Sequence[Path], names: Sequence[str]) -> dict[str, Path]:
    available = find_files(layer_dirs, RECIPES_DIR)
    missing = [name for name in names if name not in available]
    if missing:
        raise ResearchError(f"[research] recipes names {', '.join(missing)}, which no settings layer has in "
                            f"{RECIPES_DIR}/. Available: {', '.join(sorted(available)) or 'none'}.")
    return {name: available[name] for name in names}


def adapters(recipe: dict, path: Path) -> list[dict]:
    """The recipe's adapters, each with a sha256, a size and either an https url or a file name."""
    items = recipe.get("adapters")
    if not isinstance(items, list) or not items:
        raise ResearchError(f"{path}: expected a list of adapters")
    for item in items:
        url, file = (item.get("url"), item.get("file")) if isinstance(item, dict) else (None, None)
        if not ((isinstance(url, str) and url.startswith("https://") and file is None)
                or (url is None and isinstance(file, str) and "/" not in file and file.endswith(".gguf"))) \
                or not (isinstance(item.get("sha256"), str) and len(item["sha256"]) == 64
                        and type(item.get("size")) is int):
            raise ResearchError(f"{path}: each adapter needs a sha256, a size and either an https url or the name "
                                f"of a .gguf file in {ADAPTERS_DIR}/")
    return items


def download(url: str, destination: Path, expected_sha256: str, size: int) -> None:
    """Download one file and refuse it unless its size and SHA-256 match the recipe."""
    digest = sha256()
    received = 0
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "loaf"}), timeout=60) as response, \
            destination.open("wb") as output:
        for block in iter(lambda: response.read(DOWNLOAD_CHUNK), b""):
            received += len(block)
            if received > size:
                raise ResearchError(f"{url} is larger than the recipe's {size} bytes")
            digest.update(block)
            output.write(block)
    if received != size or digest.hexdigest() != expected_sha256:
        raise ResearchError(f"{url} does not match the recipe's size and sha256; it was not staged")


def stage(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], *,
          dry_run: bool, verbose: bool = False) -> None:
    """Download the configured recipes' adapters and stage recipes, manifests and runner hooks in the volume."""
    files = recipe_files(layer_dirs, settings.research_recipes)
    experiments = find_files(layer_dirs, EXPERIMENTS_DIR)
    local_adapters = find_files(layer_dirs, ADAPTERS_DIR, "*.gguf")
    recipes = {name: read_json(path) for name, path in files.items()}
    image = image_name(namespace)
    config_volume, _ = volume_names(namespace)
    ollama_volume = f"{namespace}-ollama"
    if dry_run:
        print(f"Stage research recipes {', '.join(recipes)} and experiments {', '.join(experiments) or 'none'} into "
              f"{config_volume}, downloading missing adapters, with {image}.")
        return
    from .transfer import ensure_compose_volume

    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise ResearchError(f"The research image {image} is missing. Build it with loaf build.")
    ensure_compose_volume(project, namespace, "research")
    base = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "python3"]
    present = json.loads(subprocess.check_output(
        [*base, "-v", f"{config_volume}:/research/config:ro", image, CLIENT[1], "staged"], cwd=project))["adapters"]
    with TemporaryDirectory(prefix="loaf-research-", dir=assets.disk_temp_dir()) as folder:
        source = Path(folder)
        for kind in ("recipes", "experiments", "adapters"):
            (source / kind).mkdir()
        for name, recipe in recipes.items():
            shutil.copyfile(files[name], source / "recipes" / f"{name}.json")
            for adapter in adapters(recipe, files[name]):
                if adapter["sha256"] in present:
                    continue
                destination = source / "adapters" / f"{adapter['sha256']}.gguf"
                if "file" in adapter:
                    if adapter["file"] not in local_adapters:
                        raise ResearchError(f"Recipe {name} names the adapter file {adapter['file']}, which no "
                                            f"settings layer has in {ADAPTERS_DIR}/.")
                    # The controller's image checks its size and SHA-256 like those of a download.
                    shutil.copyfile(local_adapters[adapter["file"]], destination)
                    continue
                print(f"Download {adapter.get('name', 'adapter')} of {name}: {adapter['url']}", flush=True)
                download(adapter["url"], destination, adapter["sha256"], adapter["size"])
        for name, path in experiments.items():
            if read_json(path).get("recipe") in recipes:
                shutil.copyfile(path, source / "experiments" / f"{name}.json")
        source.chmod(0o755)
        for path in source.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        # Root writes the volume: whether Compose created it for Ollama or the controller decides its owner.
        # DAC_OVERRIDE is the one capability that needs; the container has no network.
        command = [*base, "--user", "0:0", "--read-only", "--cap-drop", "ALL", "--cap-add", "DAC_OVERRIDE",
                   "-v", f"{source}:/stage:ro", "-v", f"{config_volume}:/research/config",
                   "-v", f"{ollama_volume}:/ollama:ro", image, CLIENT[1], "stage", "--source", "/stage"]
        if verbose:
            print("+ " + " ".join(command), flush=True)
        subprocess.run(command, cwd=project, check=True)


def describe(settings: config.Settings) -> str:
    published = (f"published on {settings.research_api_bind_address}:{settings.research_api_port}"
                 if settings.research_api_port is not None else "reachable through loaf research only")
    return f"recipes {', '.join(settings.research_recipes)}; controller API {published}"


def print_error(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
