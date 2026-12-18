"""Service and profile names shared by the command planner and readiness checks."""

from dataclasses import dataclass, field


# Compose services started by each profile.
SERVICES = {
    "download": ("ollama-download",),
    "online": ("ollama-connected", "open-webui-online"),
    "offline": ("ollama-offline", "open-webui"),
}
PROFILES = tuple(SERVICES)
# The serving profiles that loaf run starts and loaf stop and loaf restart can select.
SERVING = ("offline", "online")
TERMINAL_PROFILE = "terminal"
# The insight services, OpenLIT and the telemetry collector, and the research services: the MS-SWIFT web interface.
INSIGHT_PROFILE = "insight"
RESEARCH_PROFILE = "research"
TERMINAL_SERVICE = "terminal-server"
SERVING_WEBUI = ("open-webui", "open-webui-online")
SERVING_OLLAMA = ("ollama-offline", "ollama-connected")


@dataclass(frozen=True)
class Step:
    # One Compose invocation for the given profiles; description is display-only.
    profiles: tuple[str, ...]
    arguments: tuple[str, ...]
    description: str = field(default="", compare=False)
    # Set on the steps that remove containers for good: afterwards the networks that nothing uses any more go too.
    removes_containers: bool = field(default=False, compare=False)
