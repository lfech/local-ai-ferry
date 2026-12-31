"""Insight services, OpenLIT and the telemetry collector, and the images and volumes of Luntu and its research workers.

Each insight service has its own section with a switch. The collector forwards Open WebUI's chat traces to OpenLIT. Luntu
always runs; luntu.py starts it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import assets, config, training
from .deployment import INSIGHT_PROFILE, LUNTU_PROFILE, Step, UI_SERVICE

PROFILE = INSIGHT_PROFILE
COLLECTOR = "insight-telemetry"
DASHBOARDS = ("openlit",)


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
    profile: str = INSIGHT_PROFILE
    # The prefix of this component's Settings fields, which can differ from the database section name.
    settings_prefix: str = ""

    @property
    def prefix(self) -> str:
        return self.settings_prefix or self.section.replace(".", "_")


# In start order: the destination first, then the collector that sends to it.
COMPONENTS = (
    Component("openlit", "openlit", "OpenLIT", ("insight-openlit-clickhouse", "insight-openlit"),
              ("insight-openlit-clickhouse", "insight-openlit"),
              ("loaf/insight-openlit-clickhouse", "loaf/insight-openlit"),
              ("telemetry", "telemetry-dashboard"), settings_prefix="insight_openlit"),
    Component("telemetry", "openlit", "Telemetry collector", (COLLECTOR,), (COLLECTOR,), ("loaf/telemetry",),
              settings_prefix="insight_telemetry"),
    # Luntu's own image and volume; its services are not insight services.
    Component("ui", "luntu", "Luntu", (), (UI_SERVICE,), (training.UI_IMAGE,),
              volumes=(training.STATE_VOLUME,), profile=LUNTU_PROFILE, settings_prefix="research_ui"),
)
COMPONENT = {component.name: component for component in COMPONENTS}
# Display order for ready/status summaries: Luntu before the telemetry collector.
DISPLAY_COMPONENTS = tuple(COMPONENT[name] for name in ("openlit", "ui", "telemetry"))
ALL_IMAGES = tuple(dict.fromkeys(image for component in COMPONENTS for image in component.images))
SERVICES = tuple(service for component in COMPONENTS for service in component.services)


# Whether the component's own section switches it on; Luntu always runs (CTL-1, SYS-5, INS-2).
def enabled(settings: config.Settings, name: str) -> bool:
    return name == "ui" or getattr(settings, f"{COMPONENT[name].prefix}_enabled")


# Whether loaf manages the insight profile at all.
def active(settings: config.Settings) -> bool:
    """Whether an insight service is enabled; otherwise none may run."""
    return any(enabled(settings, component.name) for component in COMPONENTS if component.profile == PROFILE)


# The Compose services of the insight components that are switched on, or off, in start order.
def services(settings: config.Settings, *, on: bool = True) -> tuple[str, ...]:
    return tuple(service for component in COMPONENTS if enabled(settings, component.name) == on
                 for service in component.services)


# List the namespaced images needed by every enabled component.
def images(settings: config.Settings, namespace: str) -> tuple[str, ...]:
    """The local images that the enabled insight and research services need."""
    tag = config.namespace_name(namespace) or "latest"
    names = [image for component in COMPONENTS if enabled(settings, component.name) for image in component.images]
    names += [training.IMAGE] if training.enabled(settings) else []
    names += [training.PREPARE_IMAGE] if prepare_enabled(settings) else []

    return tuple(f"{name}:{tag}" for name in dict.fromkeys(names))


# The data-preparation image is a part of Research: built and offered only when [luntu] prepare is true (SYS-5).
def prepare_enabled(settings: config.Settings) -> bool:
    return settings.research_ui_prepare and training.enabled(settings)


# Select the services whose builds produce the needed images.
def builders(settings: config.Settings) -> tuple[str, ...]:
    """The services whose build produces the images of the enabled components."""
    builds = [service for component in COMPONENTS if enabled(settings, component.name)
              for service in component.builds]
    # The worker images come from build services of their own.
    if training.enabled(settings):
        builds.append(training.WORKER_SERVICE)
    if prepare_enabled(settings):
        builds.append(training.PREPARE_SERVICE)

    return tuple(builds)


# Detect mutually incompatible insight settings before Compose starts anything.
def problem(settings: config.Settings) -> str | None:
    """Why the openlit and luntu settings cannot work together, or None."""
    if enabled(settings, "telemetry") and not any(enabled(settings, name) for name in DASHBOARDS):
        return "Chat traces ([openlit] telemetry_enabled) need Insight ([openlit] enabled): switch both on, or chat traces off."

    if prepare_enabled(settings) and settings.research_ui_sources_dir is None:
        return "Document preparation ([luntu] prepare) needs a dataset sources folder ([luntu] sources_dir)."

    if settings.research_ui_lotse and not training.enabled(settings):
        return "Lotse ([luntu] lotse) needs Research ([luntu] enabled): switch both on, or Lotse off."

    return None


# Assemble the environment that ties telemetry destinations and endpoints together.
def compose_variables(settings: config.Settings) -> dict[str, str]:
    """The Compose variables of the insight profile: the browser address and the collector's destination. The secrets
    come from the settings database (luntu.Deployment)."""
    if not active(settings):
        return {}

    telemetry = enabled(settings, "telemetry")

    return {
        "LOAF_INSIGHT_OPENLIT_URL": dashboard_url(settings, "openlit"),
        "LOAF_INSIGHT_TELEMETRY_OPENLIT": "http://insight-openlit:4318" if telemetry and enabled(settings, "openlit") else "",
        # Open WebUI's startup sync installs the chat trace filter, which sends each chat to the collector.
        "LOAF_CHAT_TRACES": "true" if telemetry else "false",
    }


# Present loopback binds as localhost and bracket IPv6 hosts.
def web_url(address: str, port: int) -> str:
    host = "localhost" if address in ("127.0.0.1", "0.0.0.0", "::", "::1") else (
        f"[{address}]" if ":" in address else address)

    return f"http://{host}:{port}"


# Luntu is served below /luntu/ so its gate session cookie, scoped to that path, is not sent to the other local
# services that share the loopback host name on their own ports.
def research_url(port: int) -> str:
    return f"{web_url('127.0.0.1', port)}/luntu/"


# The address that browsers use for a dashboard: its https url behind a reverse proxy, else its published port.
def dashboard_url(settings: config.Settings, name: str) -> str:
    """OpenLIT's browser address, used for its native sign-in redirects."""
    return getattr(settings, f"insight_{name}_url") or web_url(getattr(settings, f"insight_{name}_bind_address"),
                                                               getattr(settings, f"insight_{name}_port"))


# The account that a new OpenLIT database starts with.
OPENLIT_ACCOUNT = "user@openlit.io"

# Which insight services are on, for loaf status.
def describe_modes(settings: config.Settings) -> str:
    return ", ".join(f"{component.name} {'on' if enabled(settings, component.name) else 'off'}"
                     for component in reversed(COMPONENTS))


# Build ready-service entries with browser addresses for the dashboards and Luntu.
def ready_entries(settings: config.Settings) -> list[tuple[str, str]]:
    """Luntu and the insight services that are on, with the address of each browser interface."""
    def address(name: str) -> str:
        if name in DASHBOARDS:
            return dashboard_url(settings, name)
        return research_url(settings.research_ui_port) if name == "ui" else "running"

    return [(component.label, address(component.name)) for component in DISPLAY_COMPONENTS
            if enabled(settings, component.name)]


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
            notes.append(f"{COMPONENT[name].label} is not included: set [openlit] url = https://NAME, run loaf "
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

    sections = list(dict.fromkeys(f"[{component.section}]" for component in off))
    if not enabled(settings, "telemetry") and "[openlit]" not in sections:
        sections.append("[openlit]")

    labels = " and ".join(component.label for component in off)
    return [(f"{labels} {'is' if len(off) == 1 else 'are'} off. Switch Insight on in Luntu under Configuration, General.",
             ", ".join(sections))]


# Select the Compose overlays of the insight services.
def compose_files(settings: config.Settings) -> tuple[Path, ...]:
    files: tuple[Path, ...] = ()
    if enabled(settings, "telemetry"):
        files += (assets.DATA_DIR / "compose.insight-telemetry.yml",)
    # The measurement and model workers reach the serving Ollama over an internal network.
    files += (assets.DATA_DIR / "compose.research-llm.yml",)
    if settings.research_ui_sources_dir is not None:
        files += (assets.DATA_DIR / "compose.research-sources.yml",)
        if prepare_enabled(settings):
            files += (assets.DATA_DIR / "compose.research-prepare.yml",)
    if settings.online:
        files += (assets.DATA_DIR / "compose.research-online.yml",)
    if training.enabled(settings) and settings.research_ui_lotse_plugins is not None:
        files += (assets.DATA_DIR / "compose.research-lotse-plugins.yml",)
    return files


# Reads the collector's own metrics inside its container and prints what each destination got and lost.
COLLECTOR_COUNTS = """
import json, re, urllib.request
counts = {}
for line in urllib.request.urlopen("http://127.0.0.1:8888/metrics", timeout=5).read().decode().splitlines():
    match = re.match(r'otelcol_exporter_(sent|send_failed)_spans(?:_total)?{.*exporter="otlp_http/([a-z]+)".*} ([0-9.e+]+)', line)
    if match:
        counts.setdefault(match.group(2), {"sent": 0, "send_failed": 0})[match.group(1)] += int(float(match.group(3)))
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
