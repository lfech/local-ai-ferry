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
# The insight services: OpenLIT and the telemetry collector.
INSIGHT_PROFILE = "insight"
# Luntu always runs: the web app, the command guard with the settings database, the sign-in gate and the runner, which
# starts the workers of training and model jobs.
LUNTU_PROFILE = "luntu"
UI_SERVICE = "luntu-ui"
GUARD_SERVICE = "luntu-guard"
GATE_SERVICE = "luntu-gate"
RUNNER_SERVICE = "luntu-runner"
# The runner reaches Docker only through its socket proxy: they start and stop together, the proxy first.
RUNNER_PROXY_SERVICE = "luntu-runner-proxy"
RUNNER_SERVICES = (RUNNER_PROXY_SERVICE, RUNNER_SERVICE)
TERMINAL_SERVICE = "terminal-server"
# The terminal server and the command guard have their own proxies. The guard's is started only from the host: a guard
# that could replace its connection to Docker would choose its own limits.
TERMINAL_PROXY_SERVICE = "terminal-server-proxy"
GUARD_PROXY_SERVICE = "luntu-guard-proxy"
PROXY_SERVICES = (RUNNER_PROXY_SERVICE, TERMINAL_PROXY_SERVICE, GUARD_PROXY_SERVICE)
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
