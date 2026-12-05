"""Live model research: the research services' lifecycle, the controller's commands and the staging of recipes.

[research] enabled = true makes the Ollama serving containers start every model runner through the research hook
and run the research dispatcher. Each research service has its own [research.<service>] section, whose enabled
value is false, true or manual: true starts the service with the serving profile, manual with loaf run research.
The controller reaches Ollama's runners only through the dispatcher; the telemetry collector forwards its traces
to the loaf-managed Langfuse and OpenLIT.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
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
COLLECTOR = "research-telemetry"
PROFILE = "research"
CLIENT = ("python3", "/opt/loaf-research/client.py")
DISPATCHER_PORT = 8085
COLLECTOR_URL = f"http://{COLLECTOR}:4318"
SCORES_URL = f"http://{COLLECTOR}:4319/v1/scores"
# The research subcommands that the controller's client runs, with whether they take a run ID.
COMMANDS = {"submit": "NAME|FILE", "list": "", "show": "RUN", "cancel": "RUN", "export": "RUN", "reproduce": "RUN",
            "runners": "", "capabilities": ""}
RECIPES_DIR = Path("research/recipes")
EXPERIMENTS_DIR = Path("research/experiments")
ADAPTERS_DIR = Path("research/adapters")
DOWNLOAD_CHUNK = 1 << 20


# Describe one research service group: its Compose services, builds, images and backup volumes.
@dataclass(frozen=True)
class Component:
    """One [research.<name>] section: its Compose services, the ones that build an image, and their images."""

    name: str
    label: str
    services: tuple[str, ...]
    builds: tuple[str, ...]
    images: tuple[str, ...]
    # Volumes by Compose key, with the directory of each in a backup archive.
    volumes: tuple[str, ...] = ()


# In start order: the destinations first, then the collector, then the controller that sends to it.
COMPONENTS = (
    Component("langfuse", "Langfuse", (
        "research-langfuse-postgres", "research-langfuse-clickhouse", "research-langfuse-redis",
        "research-langfuse-minio", "research-langfuse-worker", "research-langfuse"),
        ("research-langfuse-postgres", "research-langfuse-clickhouse", "research-langfuse-redis",
         "research-langfuse-minio", "research-langfuse-worker", "research-langfuse"),
        ("loaf/research-postgres", "loaf/research-clickhouse", "loaf/research-redis", "loaf/research-minio",
         "loaf/research-langfuse-worker", "loaf/research-langfuse"),
        ("langfuse-postgres", "langfuse-clickhouse", "langfuse-redis", "langfuse-minio")),
    Component("openlit", "OpenLIT", ("research-openlit-clickhouse", "research-openlit"),
              ("research-openlit-clickhouse", "research-openlit"),
              ("loaf/research-openlit-clickhouse", "loaf/research-openlit"),
              ("openlit-clickhouse", "openlit-data")),
    Component("telemetry", "Telemetry collector", (COLLECTOR,), (), (IMAGE,)),
    Component("controller", "Research controller", (SERVICE,), (SERVICE,), (IMAGE,)),
)
COMPONENT = {component.name: component for component in COMPONENTS}
ALL_IMAGES = tuple(dict.fromkeys(image for component in COMPONENTS for image in component.images))
ALL_SERVICES = tuple(service for component in COMPONENTS for service in component.services)


# Report settings, files or services that prevent research from running.
class ResearchError(ValueError):
    """Research cannot run with the current settings, files or services."""


# Tag the shared research image with the deployment namespace.
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# Return the configuration and run volumes used by research.
def volume_names(namespace: str) -> tuple[str, str]:
    """The research configuration volume and the research runs volume."""
    return f"{namespace}-research", f"{namespace}-research-runs"


# The master switch treats both true and manual as active.
def active(settings: config.Settings) -> bool:
    """Whether research is on: [research] enabled = true or manual, not false."""
    return settings.research_enabled != "false"


# Only the master's true mode lets enabled services start with the serving profile.
def auto_start(settings: config.Settings) -> bool:
    """Whether services set to true start with the serving profile; the master's manual mode holds them back."""
    return settings.research_enabled == "true"


# Resolve a service's effective mode under the master switch.
def mode(settings: config.Settings, name: str) -> str:
    """false, true or manual; every service is off while the [research] master switch is off, and the master's
    manual mode starts every enabled service only with loaf run research."""
    own = getattr(settings, f"research_{name}_enabled")
    if settings.research_enabled == "false":
        return "false"

    if settings.research_enabled == "manual":
        return "manual" if own != "false" else "false"

    return own


# Any effective mode other than false means the component may run.
def enabled(settings: config.Settings, name: str) -> bool:
    return mode(settings, name) != "false"


# Expand the selected component modes into their Compose services in dependency order.
def services(settings: config.Settings, *modes: str) -> tuple[str, ...]:
    """The Compose services of the components whose mode is one of modes, in start order."""
    return tuple(service for component in COMPONENTS if mode(settings, component.name) in modes
                 for service in component.services)


# List the namespaced images needed by the controller and every enabled component.
def images(settings: config.Settings, namespace: str) -> tuple[str, ...]:
    """The local images that the enabled research services need, the controller's image included."""
    if not active(settings):
        return ()

    tag = config.namespace_name(namespace) or "latest"
    names = [IMAGE] + [image for component in COMPONENTS if enabled(settings, component.name)
                       for image in component.images]

    return tuple(f"{name}:{tag}" for name in dict.fromkeys(names))


# Select the services whose builds produce the needed research images.
def builders(settings: config.Settings) -> tuple[str, ...]:
    """The services whose build produces the research images: the controller's always, the others when enabled."""
    if not active(settings):
        return ()

    return (SERVICE, *(service for component in COMPONENTS if component.name != "controller"
                       and enabled(settings, component.name) for service in component.builds))


# Detect mutually incompatible research settings before Compose starts anything.
def problem(settings: config.Settings) -> str | None:
    """Why the [research.<service>] settings cannot work together, or None."""
    if mode(settings, "telemetry") != "false" and not (enabled(settings, "langfuse") or enabled(settings, "openlit")):
        return ("[research.telemetry] forwards to Langfuse and OpenLIT: enable [research.langfuse], "
                "[research.openlit] or both, or set [research.telemetry] enabled = false.")

    if (enabled(settings, "langfuse") and enabled(settings, "openlit")
            and settings.research_langfuse_port == settings.research_openlit_port
            and settings.research_langfuse_bind_address == settings.research_openlit_bind_address):
        return "[research.langfuse] and [research.openlit] need different ports."

    return None


# Resolve one component's secret file relative to the project.
def secret_file(settings: config.Settings, project: Path, name: str) -> Path:
    return config.terminal_secret_path(project, getattr(settings, f"research_{name}_secret_file"))


# Only enabled components contribute secret files.
def secret_files(settings: config.Settings, project: Path) -> dict[str, Path]:
    """The secret files of the enabled Langfuse and OpenLIT, by component."""
    return {name: secret_file(settings, project, name)
            for name in ("langfuse", "openlit") if enabled(settings, name)}


# Assemble the environment that ties secrets, telemetry destinations and endpoints together.
def compose_variables(settings: config.Settings, project: Path) -> dict[str, str]:
    """The Compose variables of the research services: their secret files and the collector's destinations."""
    if not active(settings):
        return {}

    files = secret_files(settings, project)
    telemetry = enabled(settings, "telemetry")
    langfuse = telemetry and "langfuse" in files

    return {
        **{f"LOAF_RESEARCH_{name.upper()}_SECRET_FILE": str(path) for name, path in files.items()},
        "LOAF_RESEARCH_LANGFUSE_URL": web_url(settings.research_langfuse_bind_address, settings.research_langfuse_port),
        "LOAF_RESEARCH_OPENLIT_URL": web_url(settings.research_openlit_bind_address, settings.research_openlit_port),
        # The controller sends traces, and Langfuse scores, to the collector only while it is enabled.
        "LOAF_RESEARCH_OTLP_ENDPOINT": COLLECTOR_URL if telemetry else "",
        "LOAF_RESEARCH_SCORES_ENDPOINT": SCORES_URL if langfuse else "",
        "LOAF_RESEARCH_TELEMETRY_LANGFUSE": "http://research-langfuse:3000/api/public/otel" if langfuse else "",
        "LOAF_RESEARCH_TELEMETRY_OPENLIT": "http://research-openlit:4318" if telemetry and "openlit" in files else "",
    }


# Present loopback binds as localhost and bracket IPv6 hosts.
def web_url(address: str, port: int) -> str:
    host = "localhost" if address in ("127.0.0.1", "0.0.0.0", "::", "::1") else (
        f"[{address}]" if ":" in address else address)

    return f"http://{host}:{port}"


LANGFUSE_SECRETS = ("DATABASE_PASSWORD", "CLICKHOUSE_PASSWORD", "REDIS_AUTH", "MINIO_ROOT_PASSWORD", "SALT",
                    "NEXTAUTH_SECRET", "LANGFUSE_INIT_USER_PASSWORD")
SECRET_NAMES = {
    "langfuse": {*LANGFUSE_SECRETS, "POSTGRES_PASSWORD", "LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY",
                 "LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY", "ENCRYPTION_KEY", "LANGFUSE_INIT_PROJECT_PUBLIC_KEY",
                 "LANGFUSE_INIT_PROJECT_SECRET_KEY"},
    "openlit": {"CLICKHOUSE_PASSWORD", "INIT_DB_PASSWORD", "NEXTAUTH_SECRET"},
}
SECRET_FILE_LIMIT = 16 * 1024


# Generate a complete secret file with random credentials, reusing values where a service needs one shared secret.
def new_secrets(name: str) -> str:
    """The text of a new secret file for Langfuse or OpenLIT: random passwords and keys, one VARIABLE=value per line."""
    token = lambda: secrets.token_hex(24)  # noqa: E731 - hexadecimal stays valid in URLs and env files

    if name == "openlit":
        password = token()
        values = {"CLICKHOUSE_PASSWORD": password, "INIT_DB_PASSWORD": password, "NEXTAUTH_SECRET": token()}
    else:
        values = {key: token() for key in LANGFUSE_SECRETS}
        values.update(
            POSTGRES_PASSWORD=values["DATABASE_PASSWORD"],
            LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=values["MINIO_ROOT_PASSWORD"],
            LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY=values["MINIO_ROOT_PASSWORD"],
            ENCRYPTION_KEY=secrets.token_hex(32),
            LANGFUSE_INIT_PROJECT_PUBLIC_KEY="pk-lf-" + secrets.token_hex(16),
            LANGFUSE_INIT_PROJECT_SECRET_KEY="sk-lf-" + secrets.token_hex(16),
        )

    return "".join(f"{key}={value}\n" for key, value in values.items())


# Validate every credential line and reject missing or unknown variables.
def parse_secrets(data: bytes, name: str, label: str | Path) -> dict[str, str]:
    """Validate the credential variables before giving the file to Compose."""
    if len(data) > SECRET_FILE_LIMIT or not data.isascii():
        raise config.ConfigError(f"{label}: expected an ASCII research secret file of at most 16 KiB.")

    values = {}
    for number, line in enumerate(data.decode("ascii").splitlines(), 1):
        key, separator, value = line.partition("=")
        if (not separator or key not in SECRET_NAMES[name] or key in values
                or not re.fullmatch(r"[A-Za-z0-9._~-]+", value)):
            raise config.ConfigError(f"{label}, line {number}: expected one supported VARIABLE=value entry.")
        values[key] = value

    if missing := SECRET_NAMES[name] - values.keys():
        raise config.ConfigError(f"{label}: missing {', '.join(sorted(missing))}.")

    return values


# Read at most one byte past the limit so oversized files fail with a clear error.
def read_secrets(path: Path, name: str) -> dict[str, str]:
    if not path.is_file():
        raise FileNotFoundError(f"Research secret file is missing or is not a regular file: {path}.")

    with path.open("rb") as source:
        return parse_secrets(source.read(SECRET_FILE_LIMIT + 1), name, path)


# Summarize the master switch and each component's effective mode for status output.
def describe_modes(settings: config.Settings) -> str:
    """The [research] master switch and each service's mode, for loaf status."""
    if not active(settings):
        return "disabled"

    master = "enabled" if auto_start(settings) else "manual"
    return f"{master}; " + ", ".join(f"{name} {mode(settings, name)}"
                                     for name in ("controller", "telemetry", "langfuse", "openlit"))


# Build ready-service entries with browser addresses for the dashboard components.
def ready_entries(settings: config.Settings, *modes: str) -> list[tuple[str, str]]:
    """The started research services, with the address of each browser interface."""
    entries = []
    for component in COMPONENTS:
        if mode(settings, component.name) not in modes:
            continue

        address = "running"
        if component.name in ("langfuse", "openlit"):
            address = web_url(getattr(settings, f"research_{component.name}_bind_address"),
                              getattr(settings, f"research_{component.name}_port"))
        entries.append((component.label, address))

    return entries


# Explain how to start dashboards that are currently turned off.
def dashboards_notes(settings: config.Settings) -> list[tuple[str, str]]:
    """The turned-off browser dashboards and the settings with which loaf run research starts them."""
    off = [component for component in COMPONENTS if component.name in ("langfuse", "openlit")
           and mode(settings, component.name) == "false"]
    if not off:
        return []

    sections = [f"[research.{component.name}]" for component in off]
    if mode(settings, "telemetry") == "false":
        sections.append("[research.telemetry]")

    labels = " and ".join(component.label for component in off)
    return [(f"{labels} {'is' if len(off) == 1 else 'are'} off. Set enabled = manual, then run loaf setup "
             "research-key and loaf build.", ", ".join(sections))]


# Map the include_in_backup settings to the research archive types a default backup saves.
def backup_types(settings: config.Settings) -> tuple[str, ...]:
    """The research archive types that a backup without types saves, following the include_in_backup settings."""
    if not active(settings):
        return ()

    chosen = {"research": settings.research_include_in_backup,
              "research-runs": settings.research_controller_include_runs_in_backup,
              "research-langfuse": enabled(settings, "langfuse") and settings.research_langfuse_include_in_backup,
              "research-openlit": enabled(settings, "openlit") and settings.research_openlit_include_in_backup}

    return tuple(kind for kind, chosen_kind in chosen.items() if chosen_kind)


# Select the Compose overlays needed for the current research settings.
def compose_files(settings: config.Settings) -> tuple[Path, ...]:
    if not active(settings):
        return ()

    files = (assets.DATA_DIR / "compose.research.yml",)
    if settings.research_controller_port is not None:
        files += (assets.DATA_DIR / "compose.research-publish.yml",)
    if enabled(settings, "telemetry"):
        files += (assets.DATA_DIR / "compose.research-telemetry.yml",)

    return files


# Build the Compose steps that start, recreate or stop only research services.
def lifecycle_steps(action: str, *, wait_timeout: int, remove_containers: bool = True,
                    start: Sequence[str] = (SERVICE,)) -> list[Step]:
    """Start, restart or stop only the research services; the serving containers stay as they are.

    run and restart start the given services, those whose mode is true or manual, and remove the others, which
    may still run after their section was turned off. --no-deps keeps Compose from recreating a changed Ollama;
    the started services name their own dependencies. A stop stops every research service.
    """
    if action == "stop":
        arguments = ("down", *ALL_SERVICES) if remove_containers else ("stop", *ALL_SERVICES)
        return [Step((PROFILE,), arguments, "Stop the research services")]

    # Starting must not recreate the serving Ollama, so dependencies are handled by Compose itself.
    startup = ("up", "-d", "--no-build", "--pull", "never", "--no-deps",
               *(("--force-recreate",) if action == "restart" else ()), "--wait",
               *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), *start)
    verb = "Recreate" if action == "restart" else "Start"
    steps = [Step((PROFILE,), startup, f"{verb} the research services")]

    # Remove services that are no longer selected before starting the chosen ones.
    if off := tuple(service for service in ALL_SERVICES if service not in start):
        steps.insert(0, Step((PROFILE,), ("down", *off), "Remove the research services that are turned off"))

    return steps


# Check the dispatcher from inside the serving container without leaving the host.
def dispatcher_check(serving: str) -> Step:
    """Ask the serving profile's Ollama container whether research is on and its dispatcher listens."""
    script = (f'test "${{LOAF_RESEARCH_ENABLE:-false}}" = true && exec 3<>/dev/tcp/127.0.0.1/{DISPATCHER_PORT}')

    return Step((serving,), ("exec", "-T", SERVICES[serving][0], "bash", "-c", script), "Check the research dispatcher")


# Reads the collector's own metrics inside its container and prints what each destination got and lost.
COLLECTOR_COUNTS = """
import json, re, urllib.request
counts = {}
for line in urllib.request.urlopen("http://127.0.0.1:8888/metrics", timeout=5).read().decode().splitlines():
    match = re.match(r'otelcol_exporter_(sent|send_failed)_spans(?:_total)?{.*exporter="otlp_http/([a-z]+)".*} ([0-9.e+]+)', line)
    if match:
        counts.setdefault(match.group(2), {"sent": 0, "send_failed": 0})[match.group(1)] += int(float(match.group(3)))
try:
    counts.update(json.load(urllib.request.urlopen("http://127.0.0.1:4319/v1/counts", timeout=5)))
except OSError:
    pass
print(json.dumps(counts))
"""


# Run the embedded metrics reader inside the telemetry collector.
def collector_counts_step() -> Step:
    return Step((PROFILE,), ("exec", "-T", COLLECTOR, "python3", "-c", COLLECTOR_COUNTS),
                "Read the telemetry collector's delivery counts")


# Format delivery counts per destination and flag any dropped data.
def describe_counts(counts: dict) -> tuple[str, bool]:
    """A status line of what each destination got and lost since the collector started, and whether any dropped."""
    parts = [f"{name} sent {value['sent']}, dropped {value['send_failed']}" for name, value in sorted(counts.items())]
    dropped = any(value["send_failed"] for value in counts.values())

    return "; ".join(parts) or "nothing sent yet", dropped


# Wrap a controller client subcommand as a Compose exec step.
def client_step(command: str, *arguments: str) -> Step:
    return Step((PROFILE,), ("exec", "-T", SERVICE, *CLIENT, command, *arguments),
                f"Run research {command} in the controller")


# Merge research files across settings layers, letting later layers override earlier ones by name.
def find_files(layer_dirs: Sequence[Path], directory: Path, pattern: str = "*.json") -> dict[str, Path]:
    """The files of one research directory across the settings layers; a higher layer wins by name."""
    found = {}
    for layer in layer_dirs:
        for path in sorted((layer / directory).glob(pattern)):
            found[path.stem if pattern == "*.json" else path.name] = path

    return found


# Read a JSON object and translate read or shape errors into a research error.
def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise ResearchError(f"{path}: {exc}") from exc

    if not isinstance(value, dict):
        raise ResearchError(f"{path}: expected a JSON object")

    return value


# Resolve the configured recipe names and report every missing one at once.
def recipe_files(layer_dirs: Sequence[Path], names: Sequence[str]) -> dict[str, Path]:
    available = find_files(layer_dirs, RECIPES_DIR)
    missing = [name for name in names if name not in available]

    if missing:
        raise ResearchError(f"[research] recipes names {', '.join(missing)}, which no settings layer has in "
                            f"{RECIPES_DIR}/. Available: {', '.join(sorted(available)) or 'none'}.")

    return {name: available[name] for name in names}


# Validate that every adapter is either a pinned https download or a local .gguf file.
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


# Stream a download while hashing, rejecting oversized or mismatched files without keeping them.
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


# Prepare the research volume: gather recipes, verify images and volumes, then stage adapters safely.
def stage(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], *,
          dry_run: bool, verbose: int = 0) -> None:
    """Download the configured recipes' adapters and stage recipes, manifests and runner hooks in the volume."""
    files = recipe_files(layer_dirs, settings.research_recipes)
    experiments = find_files(layer_dirs, EXPERIMENTS_DIR)
    local_adapters = find_files(layer_dirs, ADAPTERS_DIR, "*.gguf")
    recipes = {name: read_json(path) for name, path in files.items()}
    image = image_name(namespace)
    config_volume, _ = volume_names(namespace)
    ollama_volume = f"{namespace}-ollama"

    # A dry run stops before touching any Docker resource.
    if dry_run:
        print(f"Stage research recipes {', '.join(recipes)} and experiments {', '.join(experiments) or 'none'} into "
              f"{config_volume}, downloading missing adapters, with {image}.")
        return

    # Import here to keep the transfer dependency local to staging.
    from .transfer import ensure_compose_volume

    # Fail before staging if the image or required model volume is absent.
    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise ResearchError(f"The research image {image} is missing. Build it with loaf build.")
    if recipes and subprocess.run(["docker", "volume", "inspect", ollama_volume], cwd=project,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        raise ResearchError(f"The model volume {ollama_volume} is missing. Run loaf download models before staging recipes.")

    # Create the configuration volume if needed, then read the adapters already staged in it.
    ensure_compose_volume(project, namespace, "research")

    base = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "python3"]
    present = json.loads(subprocess.check_output(
        [*base, "-v", f"{config_volume}:/research/config:ro", image, CLIENT[1], "staged", "--verify"], cwd=project))["adapters"]

    # Build the staging tree outside Docker so downloads never run in a privileged container.
    with TemporaryDirectory(prefix="loaf-research-", dir=assets.disk_temp_dir()) as folder:
        source = Path(folder)
        for kind in ("recipes", "experiments", "adapters"):
            (source / kind).mkdir()

        # Stage each recipe and download or copy only the adapters it still needs.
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

        # Copy only experiments whose recipe is part of this staging run.
        for name, path in experiments.items():
            if read_json(path).get("recipe") in recipes:
                shutil.copyfile(path, source / "experiments" / f"{name}.json")

        # Directory permissions are intentionally traversable; files stay read-only.
        source.chmod(0o755)
        for path in source.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)

        # Root writes the volume: whether Compose created it for Ollama or the controller decides its owner.
        # DAC_OVERRIDE is the one capability that needs; the container has no network.
        model_mount = ["-v", f"{ollama_volume}:/ollama:ro"] if recipes else []
        command = [*base, "--user", "0:0", "--read-only", "--cap-drop", "ALL", "--cap-add", "DAC_OVERRIDE",
                   "-v", f"{source}:/stage:ro", "-v", f"{config_volume}:/research/config",
                   *model_mount, image, CLIENT[1], "stage", "--source", "/stage"]

        if verbose >= 2:
            print("+ " + " ".join(command), flush=True)

        subprocess.run(command, cwd=project, check=True)


# Describe the configured recipes and how the controller API is reachable.
def describe(settings: config.Settings) -> str:
    published = (f"published on {settings.research_controller_bind_address}:"
                 f"{settings.research_controller_port}"
                 if settings.research_controller_port is not None else "reachable through loaf research only")

    return f"recipes {', '.join(settings.research_recipes)}; controller API {published}"


# Print a research error in the CLI's expected format.
def print_error(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
