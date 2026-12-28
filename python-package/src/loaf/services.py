"""The services of a deployment as people name them, in Luntu's Overview and on the command line (CTL-3).

Each one maps to a Compose service; Ollama and Open WebUI have one Compose service for each mode, online and offline. The
steps for a single service are built here; cli.plan builds those of the chat services together.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from . import config, deployment, insight, mcpo, packagelocks, training, websearch
from .deployment import Step

CHAT, INSIGHT, RESEARCH, LUNTU = "chat", "insight", "research", "luntu"


@dataclass(frozen=True)
class Service:
    """One service: its Compose names offline and online, and the setting that turns it on, if it is optional."""
    id: str
    name: str
    group: str
    offline: str
    image: str
    online: str = ""
    profile: str = ""
    setting: str | None = None
    enabled: Callable[[config.Settings], bool] = lambda settings: True
    needs_online: bool = False
    # Another service that must be enabled for this one to run (Open WebUI for chat tools).
    depends: str | None = None
    # Further Compose services that belong to it.
    also: tuple[str, ...] = ()

    @property
    def display_name(self) -> str:
        return DISPLAY_NAMES.get(self.id, self.name)

    # The Compose service and profile in the deployment's mode.
    def compose(self, online: bool) -> str:
        return self.online if online and self.online else self.offline

    def compose_profile(self, online: bool) -> str:
        return self.profile or ("online" if online else "offline")

    @property
    def names(self) -> tuple[str, ...]:
        return (self.offline, *((self.online,) if self.online else ()), *self.also)


DISPLAY_NAMES = {"ollama": "Ollama", "webui": "Chat (OpenWebUI)", "terminal": "Terminal server (Open Terminal)",
                 "mcpo": "MCP tools (MCPO)", "web-search": "Web search (SearXNG)", "runner": "Job runner",
                 "openlit": "Insight (OpenLIT)", "clickhouse": "Insight database (ClickHouse)",
                 "telemetry": "Chat traces (OpenTelemetry)", "luntu": "Luntu"}
SERVICES = (
    Service("ollama", "Ollama", CHAT, "ollama-offline", "ollama", online="ollama-connected"),
    Service("webui", "Open WebUI", CHAT, "open-webui", "webui", online="open-webui-online",
            setting="openwebui.enabled", enabled=lambda settings: settings.webui_enabled),
    Service("terminal", "Terminal server", CHAT, deployment.TERMINAL_SERVICE, "terminal", profile=deployment.TERMINAL_PROFILE,
            setting="open_terminal.enabled", enabled=lambda settings: settings.terminal_server_enabled, depends="webui",
            also=(deployment.TERMINAL_PROXY_SERVICE,)),
    Service("mcpo", "MCP tools", CHAT, mcpo.SERVICE, "mcpo", profile=mcpo.PROFILE, setting="mcpo.enabled",
            enabled=lambda settings: settings.mcpo_enabled, depends="webui"),
    Service("web-search", "Web search", CHAT, websearch.SERVICE, "web-search", profile=websearch.PROFILE,
            setting="searxng.enabled", enabled=lambda settings: settings.web_search_enabled, depends="webui"),
    Service("runner", "Job runner", RESEARCH, deployment.RUNNER_SERVICE, "luntu", profile=deployment.LUNTU_PROFILE,
            also=(deployment.RUNNER_PROXY_SERVICE,)),
    Service("openlit", "OpenLIT", INSIGHT, "insight-openlit", "openlit", profile=insight.PROFILE,
            setting="openlit.enabled", enabled=lambda settings: insight.enabled(settings, "openlit")),
    Service("clickhouse", "ClickHouse", INSIGHT, "insight-openlit-clickhouse", "clickhouse", profile=insight.PROFILE,
            setting="openlit.enabled", enabled=lambda settings: insight.enabled(settings, "openlit")),
    Service("telemetry", "Telemetry collector", INSIGHT, insight.COLLECTOR, "telemetry", profile=insight.PROFILE,
            setting="openlit.telemetry_enabled", enabled=lambda settings: insight.enabled(settings, "telemetry")),
    Service("luntu", "Luntu", LUNTU, deployment.UI_SERVICE, "luntu", profile=deployment.LUNTU_PROFILE,
            also=(deployment.GUARD_SERVICE, deployment.GATE_SERVICE, deployment.GUARD_PROXY_SERVICE)),
)
SERVICE = {service.id: service for service in SERVICES}
# What a name on the command line stands for; `all` is every service but Luntu, which always runs (CTL-1).
GROUPS = {group: tuple(service.id for service in SERVICES if service.group == group) for group in (CHAT, INSIGHT, RESEARCH)}
GROUPS["all"] = tuple(service.id for service in SERVICES if service.group != LUNTU)
NAMES = ("all", CHAT, INSIGHT, *SERVICE)


# The services behind the names of a command line, in the order of SERVICES.
def expand(names: Sequence[str]) -> tuple[str, ...]:
    chosen = {identifier for name in names for identifier in GROUPS.get(name, (name,))}
    return tuple(service.id for service in SERVICES if service.id in chosen)


# The service that a Compose service belongs to, by Compose name. A socket proxy does nothing by itself, so one that is left
# running does not make its service count as running.
BY_NAME = {name: service for service in SERVICES for name in service.names if name not in deployment.PROXY_SERVICES}


# Why a service cannot start with these settings, or None.
def blocked(service: Service, settings: config.Settings) -> str | None:
    if not service.enabled(settings):
        return f"{service.name} is off. Switch it on in Luntu under Configuration, General."
    if service.depends and not SERVICE[service.depends].enabled(settings):
        parent = SERVICE[service.depends]
        return f"{service.display_name} waits for {parent.display_name}. Switch it on under Configuration, General."
    if service.needs_online and not settings.online:
        return f"{service.name} needs the internet. Switch the deployment online first."
    return None


# Start or recreate single services. Compose starts what they depend on.
def start_steps(chosen: Sequence[Service], settings: config.Settings, *, wait_timeout: int, recreate: bool) -> list[Step]:
    names = [service.compose(settings.online) for service in chosen]
    # A profile is enabled only with a service to start: Compose creates the volumes of every service in it.
    profiles = tuple(dict.fromkeys(service.compose_profile(settings.online) for service in chosen))
    return [Step(profiles, ("up", "-d", "--no-build", "--pull", "never", *(("--force-recreate",) if recreate else ()),
                            "--wait", *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), *names),
                 f"{'Recreate' if recreate else 'Start'} {', '.join(service.name for service in chosen)}")]


# Stop single services, in both modes' names.
def stop_steps(chosen: Sequence[Service], *, remove_containers: bool) -> list[Step]:
    names = [name for service in chosen for name in service.names]
    profiles = tuple(dict.fromkeys(profile for service in chosen for profile in (
        (service.profile,) if service.profile else ("offline", "online"))))
    arguments = ("rm", "--stop", "--force", *names) if remove_containers else ("stop", *names)
    return [Step(profiles, arguments, f"Stop {', '.join(service.name for service in chosen)}",
                 removes_containers=remove_containers)]


# --- Images ---
@dataclass(frozen=True)
class Image:
    """One image family: the local images, the Compose services that build them, and the settings of its base."""
    id: str
    name: str
    images: tuple[str, ...]
    builders: tuple[str, ...]
    profile: str
    # The fields of Settings with the base image and its digest; None is a base that loaf's recipe names itself.
    base: str | None = None
    needed: Callable[[config.Settings], bool] = lambda settings: True
    # The fields of Settings with the releases of packages that hash locks fix, beside or instead of a base image.
    versions: tuple[str, ...] = ()

    # The settings that a change of which needs another build.
    @property
    def build_fields(self) -> tuple[str, ...]:
        modes = {"ollama": ("ollama_mode",), "swift": ("swift_mode", "vllm_image", "vllm_image_hash")}.get(self.id, ())
        return (*((self.base, f"{self.base}_hash") if self.base else ()), *self.versions, *modes)

    # The locks of the releases, which a build finds or makes first.
    @property
    def locks(self) -> tuple[str, ...]:
        return tuple(lock.id for lock in packagelocks.LOCKS.values() if lock.field in self.versions)

    def tags(self, namespace: str) -> tuple[str, ...]:
        tag = config.namespace_name(namespace) or "latest"
        return tuple(f"{name}:{tag}" for name in self.images)


def _worker_base(settings: config.Settings) -> str:
    return training.variant_base(settings.swift_mode)


IMAGES = (
    Image("luntu", "Luntu", (training.UI_IMAGE,), (deployment.UI_SERVICE,), deployment.LUNTU_PROFILE),
    Image("ollama", "Ollama", ("loaf/ollama-offline", "loaf/ollama-online"), ("ollama-download", "ollama-offline"), "offline",
          "ollama_image"),
    Image("webui", "Open WebUI", ("loaf/open-webui",), ("open-webui",), "offline", "webui_image"),
    Image("terminal", "Open Terminal", ("loaf/open-terminal",), (deployment.TERMINAL_SERVICE,), deployment.TERMINAL_PROFILE,
          "terminal_server_image", lambda settings: settings.terminal_server_enabled),
    Image("mcpo", "MCPO", ("loaf/mcpo",), (mcpo.SERVICE,), mcpo.PROFILE, None, lambda settings: settings.mcpo_enabled,
          ("mcpo_version",)),
    Image("web-search", "SearXNG", ("loaf/searxng",), (websearch.SERVICE,), websearch.PROFILE, "web_search_image",
          lambda settings: settings.web_search_enabled),
    Image("swift", "MS-SWIFT worker", (training.IMAGE,), (training.WORKER_SERVICE,), "research-build", "swift_image",
          training.enabled),
    Image("dataprep", "Document preparation", (training.PREPARE_IMAGE,), (training.PREPARE_SERVICE,), "research-build",
          "dataprep_image", insight.prepare_enabled, ("docling_version", "datajuicer_version", "gitleaks_version")),
    Image("openlit", "OpenLIT", ("loaf/insight-openlit",), ("insight-openlit",), insight.PROFILE, "openlit_image",
          lambda settings: insight.enabled(settings, "openlit")),
    Image("clickhouse", "ClickHouse", ("loaf/insight-openlit-clickhouse",), ("insight-openlit-clickhouse",), insight.PROFILE,
          "openlit_clickhouse_image", lambda settings: insight.enabled(settings, "openlit")),
    Image("telemetry", "Telemetry collector", ("loaf/telemetry",), (insight.COLLECTOR,), insight.PROFILE, "telemetry_image",
          lambda settings: insight.enabled(settings, "telemetry")),
)
IMAGE = {image.id: image for image in IMAGES}


# The setting of an image's base; the MS-SWIFT worker builds on another one in each of its modes.
def base_field(image: Image, settings: config.Settings) -> str | None:
    return _worker_base(settings) if image.id == "swift" else image.base


# The images that the enabled services need.
def needed_images(settings: config.Settings) -> tuple[Image, ...]:
    return tuple(image for image in IMAGES if image.needed(settings))


# Build, rebuild from scratch, or refresh the bases of some images (IMG-1, IMG-2).
def build_step(images: Sequence[Image], *, pull: bool = False, no_cache: bool = False) -> Step:
    options = (*(("--pull",) if pull else ()), *(("--no-cache",) if no_cache else ()))
    return Step(tuple(dict.fromkeys(profile for image in images for profile in (
                    ("download", "offline") if image.id == "ollama" else (image.profile,)))),
                ("build", *options, *(builder for image in images for builder in image.builders)),
                "Refresh base images and rebuild images" if pull else "Build images")
