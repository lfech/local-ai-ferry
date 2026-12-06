"""Insight: Langfuse, OpenLIT and the telemetry collector, and the lifecycle of the insight profile.

Each insight service has its own [insight.<service>] section, whose enabled value is false, true or manual: true
starts the service with the serving profile, manual with loaf run insight. The insight profile also holds the
research controller, which follows [research.controller] under the [research] master switch. The collector
forwards Open WebUI's chat traces and, with research on, the controller's traces, scores and the runners' metrics
to the enabled Langfuse and OpenLIT.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import secrets
from typing import Sequence
from urllib.parse import urlsplit

from . import assets, config, research
from .deployment import INSIGHT_PROFILE, Step

PROFILE = INSIGHT_PROFILE
COLLECTOR = "insight-telemetry"
COLLECTOR_URL = f"http://{COLLECTOR}:4318"
SCORES_URL = f"http://{COLLECTOR}:4319/v1/scores"
DASHBOARDS = ("langfuse", "openlit")


# Describe one service group of the insight profile: its settings, Compose services, builds, images and volumes.
@dataclass(frozen=True)
class Component:
    """One settings section: its Compose services, the ones that build an image, and their images."""

    name: str
    section: str
    label: str
    services: tuple[str, ...]
    builds: tuple[str, ...]
    images: tuple[str, ...]
    # Volumes by Compose key, with the directory of each in a backup archive.
    volumes: tuple[str, ...] = ()

    # The prefix of the section's Settings fields, such as insight_langfuse.
    @property
    def prefix(self) -> str:
        return self.section.replace(".", "_")


# In start order: the destinations first, then the collector, then the controller that sends to it.
COMPONENTS = (
    Component("langfuse", "insight.langfuse", "Langfuse", (
        "insight-langfuse-postgres", "insight-langfuse-clickhouse", "insight-langfuse-redis",
        "insight-langfuse-minio", "insight-langfuse-worker", "insight-langfuse"),
        ("insight-langfuse-postgres", "insight-langfuse-clickhouse", "insight-langfuse-redis",
         "insight-langfuse-minio", "insight-langfuse-worker", "insight-langfuse"),
        ("loaf/insight-postgres", "loaf/insight-clickhouse", "loaf/insight-redis", "loaf/insight-minio",
         "loaf/insight-langfuse-worker", "loaf/insight-langfuse"),
        ("langfuse-postgres", "langfuse-clickhouse", "langfuse-redis", "langfuse-minio")),
    Component("openlit", "insight.openlit", "OpenLIT", ("insight-openlit-clickhouse", "insight-openlit"),
              ("insight-openlit-clickhouse", "insight-openlit"),
              ("loaf/insight-openlit-clickhouse", "loaf/insight-openlit"),
              ("openlit-clickhouse", "openlit-data")),
    # The collector runs in the research image, which the controller's build produces.
    Component("telemetry", "insight.telemetry", "Telemetry collector", (COLLECTOR,), (), (research.IMAGE,)),
    Component("controller", "research.controller", "Research controller", (research.SERVICE,), (research.SERVICE,),
              (research.IMAGE,)),
)
COMPONENT = {component.name: component for component in COMPONENTS}
ALL_IMAGES = tuple(dict.fromkeys(image for component in COMPONENTS for image in component.images))
ALL_SERVICES = tuple(service for component in COMPONENTS for service in component.services)


# Resolve a component's effective mode: the controller's under the research master switch, the others' alone.
def mode(settings: config.Settings, name: str) -> str:
    """false, true or manual. The controller is off while [research] enabled is false, and [research] enabled =
    manual starts it only with loaf run insight; each insight service follows its own section."""
    own = getattr(settings, f"{COMPONENT[name].prefix}_enabled")
    if name != "controller" or settings.research_enabled == "true":
        return own

    return "manual" if settings.research_enabled == "manual" and own != "false" else "false"


# Any effective mode other than false means the component may run.
def enabled(settings: config.Settings, name: str) -> bool:
    return mode(settings, name) != "false"


# Whether loaf manages the insight profile at all.
def active(settings: config.Settings) -> bool:
    """Whether research is on or an insight service is enabled; otherwise no service of the profile may run."""
    return research.active(settings) or any(enabled(settings, component.name) for component in COMPONENTS)


# Expand the selected component modes into their Compose services in dependency order.
def services(settings: config.Settings, *modes: str) -> tuple[str, ...]:
    """The Compose services of the components whose mode is one of modes, in start order."""
    return tuple(service for component in COMPONENTS if mode(settings, component.name) in modes
                 for service in component.services)


# Whether the research image is needed: research stages recipes with it, and the collector runs in it.
def research_image_needed(settings: config.Settings) -> bool:
    return research.active(settings) or enabled(settings, "telemetry")


# List the namespaced images needed by research and every enabled component.
def images(settings: config.Settings, namespace: str) -> tuple[str, ...]:
    """The local images that research and the enabled insight services need."""
    tag = config.namespace_name(namespace) or "latest"
    names = [research.IMAGE] if research_image_needed(settings) else []
    names += [image for component in COMPONENTS if enabled(settings, component.name) for image in component.images]

    return tuple(f"{name}:{tag}" for name in dict.fromkeys(names))


# Select the services whose builds produce the needed images.
def builders(settings: config.Settings) -> tuple[str, ...]:
    """The services whose build produces the images: the controller's for the research image, the others when
    enabled."""
    builds = [research.SERVICE] if research_image_needed(settings) else []
    builds += [service for component in COMPONENTS if component.name != "controller"
               and enabled(settings, component.name) for service in component.builds]

    return tuple(builds)


# Detect mutually incompatible insight settings before Compose starts anything.
def problem(settings: config.Settings) -> str | None:
    """Why the [insight.<service>] settings cannot work together, or None."""
    if enabled(settings, "telemetry") and not any(enabled(settings, name) for name in DASHBOARDS):
        return ("[insight.telemetry] forwards to Langfuse and OpenLIT: enable [insight.langfuse], "
                "[insight.openlit] or both, or set [insight.telemetry] enabled = false.")

    if (enabled(settings, "langfuse") and enabled(settings, "openlit")
            and settings.insight_langfuse_port == settings.insight_openlit_port
            and settings.insight_langfuse_bind_address == settings.insight_openlit_bind_address):
        return "[insight.langfuse] and [insight.openlit] need different ports."

    return None


# Resolve one dashboard's secret file relative to the project.
def secret_file(settings: config.Settings, project: Path, name: str) -> Path:
    return config.terminal_secret_path(project, getattr(settings, f"insight_{name}_secret_file"))


# Only enabled dashboards contribute secret files.
def secret_files(settings: config.Settings, project: Path) -> dict[str, Path]:
    """The secret files of the enabled Langfuse and OpenLIT, by component."""
    return {name: secret_file(settings, project, name) for name in DASHBOARDS if enabled(settings, name)}


# Assemble the environment that ties secrets, telemetry destinations and endpoints together.
def compose_variables(settings: config.Settings, project: Path) -> dict[str, str]:
    """The Compose variables of the insight profile: the secret files, the browser addresses, the collector's
    destinations, and the collector's endpoints for the research controller."""
    if not active(settings):
        return {}

    files = secret_files(settings, project)
    telemetry = enabled(settings, "telemetry")
    langfuse = telemetry and "langfuse" in files
    controller = telemetry and research.active(settings)

    return {
        **{f"LOAF_INSIGHT_{name.upper()}_SECRET_FILE": str(path) for name, path in files.items()},
        "LOAF_INSIGHT_LANGFUSE_URL": dashboard_url(settings, "langfuse"),
        "LOAF_INSIGHT_OPENLIT_URL": dashboard_url(settings, "openlit"),
        # The controller sends traces, and Langfuse scores, to the collector only while it is enabled.
        "LOAF_RESEARCH_OTLP_ENDPOINT": COLLECTOR_URL if controller else "",
        "LOAF_RESEARCH_SCORES_ENDPOINT": SCORES_URL if controller and langfuse else "",
        "LOAF_INSIGHT_TELEMETRY_LANGFUSE": "http://insight-langfuse:3000/api/public/otel" if langfuse else "",
        "LOAF_INSIGHT_TELEMETRY_OPENLIT": "http://insight-openlit:4318" if telemetry and "openlit" in files else "",
        # Open WebUI's startup sync installs the chat trace filter, which sends each chat to the collector.
        "LOAF_CHAT_TRACES": "true" if telemetry else "false",
    }


# Present loopback binds as localhost and bracket IPv6 hosts.
def web_url(address: str, port: int) -> str:
    host = "localhost" if address in ("127.0.0.1", "0.0.0.0", "::", "::1") else (
        f"[{address}]" if ":" in address else address)

    return f"http://{host}:{port}"


# The address that browsers use for a dashboard: its https url behind a reverse proxy, else its published port.
def dashboard_url(settings: config.Settings, name: str) -> str:
    """Langfuse's or OpenLIT's browser address, which its sign-in redirects and the login service's client use."""
    return getattr(settings, f"insight_{name}_url") or web_url(getattr(settings, f"insight_{name}_bind_address"),
                                                               getattr(settings, f"insight_{name}_port"))


LANGFUSE_SECRETS = ("DATABASE_PASSWORD", "CLICKHOUSE_PASSWORD", "REDIS_AUTH", "MINIO_ROOT_PASSWORD", "SALT",
                    "NEXTAUTH_SECRET", "LANGFUSE_INIT_USER_PASSWORD")
SECRET_NAMES = {
    "langfuse": {*LANGFUSE_SECRETS, "POSTGRES_PASSWORD", "LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY",
                 "LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY", "ENCRYPTION_KEY", "LANGFUSE_INIT_PROJECT_PUBLIC_KEY",
                 "LANGFUSE_INIT_PROJECT_SECRET_KEY"},
    "openlit": {"CLICKHOUSE_PASSWORD", "INIT_DB_PASSWORD", "NEXTAUTH_SECRET", "LOAF_OPENLIT_ADMIN_PASSWORD"},
}
# Independent secrets added after the first release of a file: loaf setup appends them to an existing file.
ADDED_SECRETS = {"langfuse": set(), "openlit": {"LOAF_OPENLIT_ADMIN_PASSWORD"}}
SECRET_FILE_LIMIT = 16 * 1024


# Generate a complete secret file with random credentials, reusing values where a service needs one shared secret.
def new_secrets(name: str) -> str:
    """The text of a new secret file for Langfuse or OpenLIT: random passwords and keys, one VARIABLE=value per line."""
    token = lambda: secrets.token_hex(24)  # noqa: E731 - hexadecimal stays valid in URLs and env files

    if name == "openlit":
        password = token()
        values = {"CLICKHOUSE_PASSWORD": password, "INIT_DB_PASSWORD": password, "NEXTAUTH_SECRET": token(),
                  "LOAF_OPENLIT_ADMIN_PASSWORD": token()}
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
        raise config.ConfigError(f"{label}: expected an ASCII insight secret file of at most 16 KiB.")

    values = {}
    for number, line in enumerate(data.decode("ascii").splitlines(), 1):
        key, separator, value = line.partition("=")
        if (not separator or key not in SECRET_NAMES[name] or key in values
                or not re.fullmatch(r"[A-Za-z0-9._~-]+", value)):
            raise config.ConfigError(f"{label}, line {number}: expected one supported VARIABLE=value entry.")
        values[key] = value

    if missing := SECRET_NAMES[name] - ADDED_SECRETS[name] - values.keys():
        raise config.ConfigError(f"{label}: missing {', '.join(sorted(missing))}.")

    return values


# Read at most one byte past the limit so oversized files fail with a clear error.
def read_secrets(path: Path, name: str) -> dict[str, str]:
    if not path.is_file():
        raise FileNotFoundError(f"Insight secret file is missing or is not a regular file: {path}.")

    with path.open("rb") as source:
        return parse_secrets(source.read(SECRET_FILE_LIMIT + 1), name, path)


# Summarize the research master switch and each component's effective mode for status output.
def describe_modes(settings: config.Settings) -> str:
    """The [research] master switch and each component's mode, for loaf status."""
    return f"research {settings.research_enabled}; " + ", ".join(
        f"{component.name} {mode(settings, component.name)}" for component in reversed(COMPONENTS))


# Build ready-service entries with browser addresses for the dashboards.
def ready_entries(settings: config.Settings, *modes: str) -> list[tuple[str, str]]:
    """The started services of the insight profile, with the address of each browser interface."""
    entries = [(component.label, dashboard_url(settings, component.name) if component.name in DASHBOARDS else "running")
               for component in COMPONENTS if mode(settings, component.name) in modes]
    if settings.research_controller_account_port is not None and mode(settings, "controller") in modes:
        entries.append(("Research account API", f"http://127.0.0.1:{settings.research_controller_account_port}"))
    return entries


# The reverse proxy's sites of the enabled dashboards, which need their public address in their own settings.
def proxy_sites(settings: config.Settings) -> tuple[list[tuple[str, str, int]], list[str]]:
    """A site per enabled dashboard with an https url, as (public name, published backend, listening port), and a
    note for each enabled dashboard without one: its sign-in redirects to that url, so a proxy alone cannot serve
    it."""
    sites, notes = [], []
    for name in DASHBOARDS:
        if not enabled(settings, name):
            continue

        url = getattr(settings, f"insight_{name}_url")
        if url is None:
            notes.append(f"{COMPONENT[name].label} is not included: set [insight.{name}] url = https://NAME, run loaf "
                         "restart, then print this configuration again.")
            continue

        parts = urlsplit(url)
        backend = config.local_url(getattr(settings, f"insight_{name}_bind_address"),
                                   getattr(settings, f"insight_{name}_port"), numeric_loopback=True)
        sites.append((parts.hostname, backend, parts.port or 443))

    return sites, notes


# Explain how to start dashboards that are currently turned off.
def dashboards_notes(settings: config.Settings) -> list[tuple[str, str]]:
    """The turned-off dashboards and the settings with which loaf run insight starts them."""
    off = [COMPONENT[name] for name in DASHBOARDS if not enabled(settings, name)]
    if not off:
        return []

    sections = [f"[{component.section}]" for component in off]
    if not enabled(settings, "telemetry"):
        sections.append("[insight.telemetry]")

    labels = " and ".join(component.label for component in off)
    return [(f"{labels} {'is' if len(off) == 1 else 'are'} off. Set enabled = manual, then run loaf setup "
             "insight-key and loaf build.", ", ".join(sections))]


# Map the include_in_backup settings to the insight archive types a default backup saves.
def backup_types(settings: config.Settings) -> tuple[str, ...]:
    """The insight archive types that a backup without types saves, following the include_in_backup settings."""
    return tuple(f"insight-{name}" for name in DASHBOARDS
                 if enabled(settings, name) and getattr(settings, f"insight_{name}_include_in_backup"))


# Select the Compose overlays of the insight services.
def compose_files(settings: config.Settings) -> tuple[Path, ...]:
    return (assets.DATA_DIR / "compose.insight-telemetry.yml",) if enabled(settings, "telemetry") else ()


# Build the Compose steps that start, recreate or stop only the services of the insight profile.
def lifecycle_steps(action: str, *, wait_timeout: int, remove_containers: bool = True,
                    start: Sequence[str] = ()) -> list[Step]:
    """Start, restart or stop only the insight profile; the serving containers stay as they are.

    run and restart start the given services, those whose mode is true or manual, and remove the others, which
    may still run after their section was turned off. --no-deps keeps Compose from recreating a changed Ollama;
    the started services name their own dependencies. A stop stops every service of the profile.
    """
    if action == "stop":
        arguments = ("down", *ALL_SERVICES) if remove_containers else ("stop", *ALL_SERVICES)
        return [Step((PROFILE,), arguments, "Stop the insight services")]

    # Starting must not recreate the serving Ollama, so dependencies are handled by Compose itself.
    startup = ("up", "-d", "--no-build", "--pull", "never", "--no-deps", "--remove-orphans",
               *(("--force-recreate",) if action == "restart" else ()), "--wait",
               *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), *start)
    verb = "Recreate" if action == "restart" else "Start"
    steps = [Step((PROFILE,), startup, f"{verb} the insight services")]

    # Remove services that are no longer selected before starting the chosen ones.
    if off := tuple(service for service in ALL_SERVICES if service not in start):
        steps.insert(0, Step((PROFILE,), ("down", *off), "Remove the insight services that are turned off"))

    return steps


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
