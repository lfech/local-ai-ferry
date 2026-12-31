"""The settings as Luntu's Configuration page and `loaf config` show and check them (CTL-8).

Each section names the service that its settings belong to; a change of a setting recreates that service. A setting of the
database that is missing here would be invisible in Luntu: a test compares both.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from ipaddress import ip_address
import re
from typing import Callable, Mapping, Sequence

from . import config, insight, services

SWITCH, TEXT, NUMBER = "switch", "text", "number"


@dataclass(frozen=True)
class Row:
    """One setting: its name in the database, a short label, a help text and how it is edited."""
    key: str
    label: str
    help: str = ""
    kind: str = TEXT
    choices: tuple[str, ...] = ()
    group: str = ""
    depends: str = ""


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    help: str
    # The services that a change recreates, and the General switch that turns the section's service on.
    services: tuple[str, ...]
    rows: tuple[Row, ...]
    switch: str | None = None


def _choice(key: str, label: str, help: str, *choices: str) -> Row:
    return Row(key, label, help, "choice", choices)


def _switch(key: str, label: str, help: str = "", group: str = "", depends: str = "") -> Row:
    return Row(key, label, help, SWITCH, (), group, depends)


def _number(key: str, label: str, help: str = "") -> Row:
    return Row(key, label, help, NUMBER)


SECTIONS = (
    Section("general", "General", "Switch services on and off. Ollama and Luntu are always on. The section of a "
            "service that is off is greyed out; chat tools wait while Chat (OpenWebUI) is off without losing their "
            "settings.", (), (
        _switch("openwebui.enabled", "Chat (OpenWebUI)", "The chat interface. Turn it off to keep its settings while "
                "the chat tools wait.", "Chats"),
        _switch("open_terminal.enabled", "Terminal server (Open Terminal)", "Gives each chat its own Linux container.",
                "Chats", "openwebui.enabled"),
        _switch("mcpo.enabled", "MCP tools (MCPO)", "Tools for chat models, such as a clock or a file search.",
                "Chats", "openwebui.enabled"),
        _switch("searxng.enabled", "Web search (SearXNG)", "Lets chats search the web. Offline, SearXNG runs on the local network only.",
                "Chats", "openwebui.enabled"),
        _switch("luntu.enabled", "Research (MS-SWIFT)", "Trains and evaluates models on this host.", "Research"),
        _switch("luntu.prepare", "Document preparation", "Turns documents into datasets. Part of Research; its image "
                "takes about 10 GB.", "Research"),
        _switch("luntu.lotse", "Lotse training modules", "Lets training steps choose modules that limit forgetting. "
                "Part of Research; no image is built for it.", "Research", "luntu.enabled"),
        _switch("luntu.lotse_trl", "Training backend TRL", "Lets training steps train on TRL instead of MS-SWIFT. Needs "
                "the TRL image. MS-SWIFT is always on.", "Research", "luntu.lotse"),
        _switch("luntu.lotse_engine", "Training backend Lotse engine", "Lets training steps train on Lotse's own "
                "engine. Needs an NVIDIA GPU and an engine build in the engine folder.", "Research", "luntu.lotse"),
        _switch("luntu.lotse_vllm", "vLLM for text generation", "Lets modules that generate text use vLLM. It cannot "
                "train. Needs a GPU worker image.", "Research", "luntu.lotse"),
        _switch("openlit.enabled", "Insight (OpenLIT)", "OpenLIT shows usage, speed and cost of the chats.", "Insight"),
        _switch("openlit.telemetry_enabled", "Chat traces (OpenTelemetry)", "Collects the traces that Insight shows.", "Insight"),
        _number("launcher.wait_timeout", "Wait for services", "Seconds until a start counts as failed. 0 waits without a limit."),
    )),
    Section("ollama", "Ollama", "A change recreates Ollama.", ("ollama",), (
        _number("ollama.context_length", "Context length", "Default number of tokens for every chat model."),
        _number("ollama.startup_timeout", "Startup timeout", "Seconds to wait for the Ollama API before models are imported."),
        _choice("images.ollama_mode", "Build for", "Another value rebuilds the Ollama image. rocm needs a -rocm version of it.",
                *config.OLLAMA_MODES),
        Row("ollama.cuda_visible_devices", "Visible NVIDIA GPUs", "Numbers or UUIDs, separated by commas. Blank uses all."),
        _choice("ollama.gpu_platform", "AMD GPU platform", "Only for rocm.", "auto", "native", "wsl2"),
        Row("ollama.rocr_visible_devices", "Visible AMD GPUs", "Only for rocm. Blank uses all."),
        Row("ollama.rocdxg_dir", "ROCm folder", "Only for rocm in WSL2: the folder on this host with librocdxg."),
    )),
    Section("webui", "Chat (OpenWebUI)", "A change recreates Open WebUI. Chats stay.", ("webui",), (
        Row("openwebui.bind_address", "Listen address", "127.0.0.1 keeps Open WebUI on this host."),
        _number("openwebui.port", "Port"),
        _switch("openwebui.auth", "Require sign-in", "Can be turned off only before the first account exists, and only on this host."),
        _switch("openwebui.api_keys_enable", "Personal API keys", "For accounts that have the permission."),
        _switch("openwebui.code_execution", "Code execution", "Runs Python in the browser."),
        _switch("openwebui.subagents", "Subagents"),
        _number("openwebui.subagents_max_concurrent", "Subagents at once"),
        _number("openwebui.subagents_max_background", "Background subagents at once"),
        _switch("openwebui.image_generation", "Image generation", "Choose the provider in Open WebUI's admin panel."),
        _switch("openwebui.image_prompt_generation", "Improve image prompts", "The chat model rewrites the prompt first."),
        _switch("openwebui.video_generation", "Video generation", "Choose the provider in Open WebUI's admin panel."),
        _number("openwebui.video_timeout", "Video timeout", "Seconds."),
        _number("openwebui.video_poll_interval", "Video polling", "Seconds between two questions for the result."),
        Row("openwebui.mcpo_tools", "MCP tools in chats", "all, none, or the tool servers that every chat offers."),
        _switch("openwebui.disable_startup_config_sync", "Keep settings of the admin panel",
                "On, loaf only adds settings that Open WebUI does not have yet."),
    ), switch="openwebui.enabled"),
        Section("terminal", "Terminal server (Open Terminal)", "A change recreates the terminal server. User folders stay.", ("terminal", "webui"), (
        _choice("open_terminal.network", "Network of chat containers", "isolated: none, host: this host, local: whatever this "
                "host reaches. loaf does not check what your network reaches.", "isolated", "host", "local"),
        _choice("open_terminal.webui_access", "Who may use it", "", "admins", "users"),
        _choice("open_terminal.tool_palette", "Tools for models", "", "standard", "reduced"),
        _number("open_terminal.cpus", "CPUs per container"),
        _number("open_terminal.memory_mib", "Memory per container", "MiB."),
        _switch("open_terminal.root", "Run as root", "Off, commands run as the account's user with sudo for APT."),
        _number("open_terminal.max_workspaces", "Containers at once"),
        _number("open_terminal.max_workspaces_per_account", "Containers per account"),
        _number("open_terminal.idle_seconds", "Stop after idle", "Seconds."),
        _number("open_terminal.command_seconds", "Longest command", "Seconds."),
        _number("open_terminal.command_wait_seconds", "Wait for a command", "Seconds until the model gets an answer without the "
                "result. 0 answers at once."),
        Row("open_terminal.subnet", "Addresses of chat containers", "An IPv4 network from /12 to /24."),
        Row("open_terminal.apt_source_file", "APT source file", "A .list or .sources file of the project for apt in chats."),
        Row("open_terminal.apt_repository_dir", "APT repository folder", "A folder of packages on this host."),
        _switch("open_terminal.apt_keep_default_sources", "Keep the default APT sources"),
        Row("open_terminal.volume_driver", "Driver of the user volume", "Only for a volume that does not exist yet."),
        Row("open_terminal.volume_options", "Options of the user volume", "JSON, only for a volume that does not exist yet."),
    ), switch="open_terminal.enabled"),
    Section("mcpo", "MCP tools (MCPO)", "A change prepares the tools again and recreates MCPO.", ("mcpo", "webui"), (
        Row("mcpo.config_file", "Definition of the tool servers", "A JSON file in the settings folder. mcpo.json ships with a "
            "clock, a memory and more."),
        Row("mcpo.npm_registry", "npm registry"),
    ), switch="mcpo.enabled"),
    Section("web-search", "Web search (SearXNG)", "A change recreates SearXNG and Open WebUI.", ("web-search", "webui"), (
        _switch("searxng.confirmation", "Confirm each search"),
        Row("searxng.language", "Language", "all, or a code such as en."),
        _number("searxng.result_count", "Results per query", "1 to 20."),
    ), switch="searxng.enabled"),
    Section("research", "Research (MS-SWIFT)", "A change recreates Luntu and its job runner. Running jobs keep going.", ("luntu", "runner"), (
        Row("luntu.gpus", "GPUs for jobs", "all, none, or numbers such as 0,1."),
        _choice("images.swift_mode", "Build the worker for", "cuda-slim is the small GPU worker, cuda the large one on the vLLM image, cpu the one without a "
                "GPU. A variant that is not built yet is built.",
                *config.SWIFT_MODES),
        Row("luntu.sources_dir", "Dataset sources folder", "A folder on this host, read in place; each subfolder is one "
            "source. Blank turns it off."),
        Row("luntu.lotse_plugins", "Lotse plugin folder", "A folder on this host with the administrators' own Lotse "
            "modules, one <id>.py each. Blank adds none."),
        Row("luntu.lotse_engine_dir", "Lotse engine folder", "A folder on this host with the engine build: engine.json "
            "and the files that it names. Missing, the engine is unavailable."),
    ), switch="luntu.enabled"),
    Section("insight", "Insight (OpenLIT)", "A change recreates OpenLIT and the collector.", ("openlit", "telemetry"), (
        _number("openlit.port", "Port"),
        Row("openlit.bind_address", "Listen address", "127.0.0.1 keeps OpenLIT on this host."),
        Row("openlit.url", "Public address", "https address of your reverse proxy. Blank uses this host."),
        _number("openlit.telemetry_retry_seconds", "Keep traces for", "Seconds to retry while OpenLIT does not answer."),
    ), switch="openlit.enabled"),
    Section("transfer", "Export and import", "Defaults of loaf export. No service restarts.", (), (
        Row("transfer.backup_dir", "Backup folder", "An absolute path, or one relative to the data directory of the deployment. Default exports."),
        _switch("transfer.encrypt_exports", "Encrypt exports", "With the export password of the Secrets page. Keep a copy of it "
            "elsewhere: without it nobody can open them."),
        _number("transfer.compression_level", "Compression", "gzip level, 0 to 9."),
        Row("transfer.default_export", "Contents", "backup, transfer, local or single types: what an export starts with."),
        Row("transfer.default_images_included", "Images", "The image groups that an export starts with."),
        _number("transfer.archive_version_min", "Oldest archive format", "What an import accepts."),
    )),
    Section("launcher", "Launcher", "How the loaf command works. No service restarts.", (), (
        Row("launcher.models_file", "Model list", "A file in the settings folder instead of models.ini."),
        _switch("launcher.docker_env_enable", "Read the project's .env file", "Its variables override the settings here."),
    )),
)
ROWS = {row.key: row for section in SECTIONS for row in section.rows}
# Settings that another page changes: the Images page the versions, the Overview the mode.
ELSEWHERE = {"online.enabled", *(f"images.{image.base}{part}" for image in services.IMAGES if image.base for part in ("", "_hash")),
             "images.vllm_image", "images.vllm_image_hash", *(f"images.{field}" for image in services.IMAGES for field in image.versions)}


# The section whose services a setting recreates. A switch in General belongs to the section that it turns on.
def owner(key: str) -> Section | None:
    switched = next((section for section in SECTIONS if section.switch == key), None)
    if switched or key not in ROWS:
        return switched
    return next(section for section in SECTIONS if any(row.key == key for row in section.rows))


# Further services of a setting in General that has no section of its own.
SWITCHED = {"openwebui.enabled": ("webui", "terminal", "mcpo", "web-search"),
            "luntu.prepare": ("luntu", "runner"), "luntu.lotse": ("luntu", "runner"),
            "luntu.lotse_trl": ("luntu", "runner"), "luntu.lotse_engine": ("luntu", "runner"),
            "luntu.lotse_vllm": ("luntu", "runner"), "luntu.lotse_engine_dir": ("luntu", "runner"),
            "openlit.telemetry_enabled": ("telemetry", "webui")}


def recreated(changes: Sequence[str]) -> list[str]:
    """The names of the services that changed settings recreate, in the order of the Overview."""
    chosen: set[str] = set()
    for key in changes:
        section = owner(key)
        chosen.update(SWITCHED.get(key, section.services if section else ()))
        if key in ELSEWHERE and key != "online.enabled":
            chosen.update(service.id for service in services.SERVICES for image in services.IMAGES
                          if service.image == image.id and (key.startswith(f"images.{image.base}") or key in (f"images.{field}" for field in image.versions)))
    return [service.name for service in services.SERVICES if service.id in chosen]


class SettingError(config.ConfigError):
    """Settings that cannot be saved, with the reason for each."""

    def __init__(self, errors: Mapping[str, str]):
        super().__init__(" ".join(f"{name}: {reason}." for name, reason in errors.items()))
        self.errors = dict(errors)


# Check changes one by one, then together with every other setting. Returns those that differ from what is stored.
def check_changes(changes: Mapping[str, str], load: Callable[[Mapping[str, str]], config.Settings],
                  texts: Mapping[str, str]) -> dict[str, str]:
    errors = {}
    for name, value in changes.items():
        section, _, key = name.rpartition(".")
        if not config.in_database(name) or key not in config.SECTIONS.get(section, {}):
            errors[name] = ("change it in cli.ini; it is not in the settings database" if name in config.FILE_SETTINGS
                            or section in config.FILE_SECTIONS else "there is no such setting")
            continue
        try:
            config.convert(section, key, value)
        except ValueError as exc:
            errors[name] = str(exc).rstrip(".")
    if errors:
        raise SettingError(errors)
    changed = {name: value for name, value in changes.items() if value != texts.get(name)}
    settings = load({**texts, **changed})
    if problem := insight.problem(settings) or webui_problem(settings):
        raise SettingError({next(iter(changed), "settings"): problem.rstrip(".")})
    return changed


# Open WebUI settings that would leave its data open.
def webui_problem(settings: config.Settings) -> str | None:
    if settings.auth:
        return None
    for enabled, name in ((settings.terminal_server_enabled, "The terminal server"), (settings.mcpo_enabled, "MCPO")):
        if enabled:
            return f"{name} requires [openwebui] auth = true."
    if not ip_address(settings.bind_address).is_loopback:
        return f"[openwebui] auth = false requires a loopback [openwebui] bind_address, not {settings.bind_address}."
    return None


# Whether Luntu's own containers depend on a change: their mounts, networks and GPUs.
LUNTU_FIELDS = ("online", "research_training_enabled", "research_ui_sources_dir", "research_ui_prepare", "research_ui_gpus",
                "research_ui_lotse", "research_ui_lotse_plugins", "research_ui_lotse_trl", "research_ui_lotse_engine",
                "research_ui_lotse_vllm", "research_ui_lotse_engine_dir", "swift_mode")


def changes_luntu(before: config.Settings, after: config.Settings) -> bool:
    return any(getattr(before, name) != getattr(after, name) for name in LUNTU_FIELDS)


# Every setting that differs between two states, by its name in the database.
def differences(before: config.Settings, after: config.Settings) -> set[str]:
    names = {field: f"{section}.{key}" for section, keys in config.SECTIONS.items() for key in keys
             for field in (config.FIELD_NAMES.get((section, key), key),)}
    return {names[field.name] for field in fields(config.Settings)
            if field.name in names and getattr(before, field.name) != getattr(after, field.name)}


# A pinned version: an image reference with a tag and a digest.
PINNED = re.compile(r"(?P<image>[a-z0-9]+(?:[._/:-][a-z0-9]+)*:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})@sha256:(?P<digest>[0-9a-f]{64})")


def version_field(image: services.Image, key: str) -> str:
    """The setting of one release of an image: the lock's name such as docling for docling_version."""
    field = f"{key}_version"
    if field not in image.versions:
        raise config.ConfigError(f"{image.name} has no release {key!r}.")
    return field


def pinned_settings(image: services.Image, settings: config.Settings, reference: str, version: str | None = None) -> dict[str, str]:
    """The settings that pin an image's base, or one of its releases, to another version."""
    # An image without a base (MCPO) has one release, which a pin without a name means.
    if version is None and services.base_field(image, settings) is None and len(image.versions) == 1:
        version = image.versions[0].removesuffix("_version")
    if version is not None:
        field = version_field(image, version)
        config.convert("images", field, reference)
        return {f"images.{field}": reference}
    base = services.base_field(image, settings)
    if base is None:
        raise config.ConfigError(f"loaf's recipe for {image.name} names its base image itself.")
    match = PINNED.fullmatch(reference)
    if match is None:
        raise config.ConfigError("A pinned version has the form NAME:TAG@sha256:DIGEST.")
    config.convert("images", base, match["image"])
    return {f"images.{base}": match["image"], f"images.{base}_hash": match["digest"]}


def shipped_settings(image: services.Image, settings: config.Settings, defaults: Mapping[str, str],
                     version: str | None = None) -> dict[str, str]:
    """The settings that return an image's base and releases, or one release, to what this release ships."""
    if version is not None:
        name = f"images.{version_field(image, version)}"
        return {name: defaults[name]}
    base = services.base_field(image, settings)
    names = [*((f"images.{base}", f"images.{base}_hash") if base else ()), *(f"images.{field}" for field in image.versions)]
    return {name: defaults[name] for name in names}
