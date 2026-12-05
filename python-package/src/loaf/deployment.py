"""Service and profile names shared by the command planner and readiness checks."""

from dataclasses import dataclass, field

SERVICES = {
    "download": ("ollama-download",),
    "online": ("ollama-connected", "open-webui-online"),
    "offline": ("ollama-offline", "open-webui"),
}
PROFILES = tuple(SERVICES)
# The serving profiles that loaf run starts and loaf stop and loaf restart can select.
SERVING = ("offline", "online")
TERMINAL_PROFILE = "terminal"
TERMINAL_SERVICE = "terminal-server"
SERVING_WEBUI = ("open-webui", "open-webui-online")
SERVING_OLLAMA = ("ollama-offline", "ollama-connected")


@dataclass(frozen=True)
class Step:
    profiles: tuple[str, ...]
    arguments: tuple[str, ...]
    description: str = field(default="", compare=False)
