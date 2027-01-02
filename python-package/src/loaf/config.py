"""Project defaults and INI overrides for the launcher."""

from configparser import ConfigParser, Error as INIError
import dataclasses
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
import json
from math import isfinite
import os
from pathlib import Path
import re
import time
from collections.abc import Callable
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

from . import acceleration, assets


# The internal initial seed of Luntu's settings database.
LUNTU_CONFIG_NAME = "luntu.ini"
# The CLI bootstrap and file-only defaults.
CLI_CONFIG_NAME = "cli.ini"
# The default deployment's namespace. [launcher] namespace = NAME selects the namespace loaf-NAME.
DEPLOYMENT = "loaf"
# The system layer between the packaged defaults and a project's config/.
SYSTEM_CONFIG_DIR = assets.SYSTEM_CONFIG_DIR
DEFAULT_WAIT_TIMEOUT = 300
DEFAULT_COMPRESSION_LEVEL = 4
# The archive format this release writes; [transfer] archive_version_min can raise the oldest accepted one.
# Format 7 has a type for each part that an export can hold by itself: downloaded and own datasets, accounts, projects.
ARCHIVE_VERSION = 7
ARCHIVE_VERSION_MIN = 7
# An export whose members are encrypted has a format of its own, so that an earlier loaf says what is wrong.
ENCRYPTED_ARCHIVE_VERSION = 8
# The archive types in export and import order (BAK-4), and what an export is for. [transfer] default_export names what an
# export without types takes. Each value is explained in config/luntu.ini.
TRANSFER_TYPES = ("source", "config", "installers", "datasets-sources", "images", "models", "models-research", "datasets-hub",
                  "datasets-own", "chats", "terminals", "tools", "models-training", "accounts", "projects", "secrets",
                  "telemetry")
TRANSFER_PURPOSES = ("transfer", "local", "backup")
TRANSFER_IMAGES = ("ollama", "open-webui", "open-terminal", "mcpo", "web-search", "swift", "insight")
# The upstream base images that the recipes patch, with the digests loaf is tested with (docs/loaf/configuration.md).
OLLAMA_IMAGE = "ollama/ollama:0.40.26"
OLLAMA_IMAGE_HASH = "668c3d617fb5909328accbb74eb435e2fde5573a6b8227636c6d90fa0abf52b5"
OLLAMA_MODES = ("cpu", "cuda12", "cuda13", "full", "rocm")
WEBUI_IMAGE = "ghcr.io/open-webui/open-webui:v0.14.3-slim"
WEBUI_IMAGE_HASH = "89dc128359c27d7380dc6096b03a53d3a5e9740289e859086b25acd1a3762b47"
VLLM_IMAGE = "vllm/vllm-openai:v0.36.0"
VLLM_IMAGE_HASH = "690e6f539ad5745f0637f6eb0aff180733778e80c3a15fbed66952b131456aa2"
SWIFT_IMAGE = "python:3.14-slim-trixie"
SWIFT_IMAGE_HASH = "6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0"
SWIFT_MODES = ("cuda-slim", "cuda", "cpu")
OPEN_TERMINAL_IMAGE = "ghcr.io/open-webui/open-terminal:0.19.5-slim"
OPEN_TERMINAL_IMAGE_HASH = "43cfa27f5cfa271f1806838040de3b33e9494274893f3a175a9dd164b4f6605b"
# SearXNG is the optional keyless web search backend for Open WebUI.
WEB_SEARCH_IMAGE = "searxng/searxng:2027.1.1-d2cb973ba"
OPENLIT_IMAGE = "ghcr.io/openlit/openlit:2.3.0"
OPENLIT_IMAGE_HASH = "c12a8ec017f6edb6f977471f8455f8a0408b77fa1a532cbf140dfacf8e1d6cc9"
OPENLIT_CLICKHOUSE_IMAGE = "clickhouse/clickhouse-server:26.12.14.7"
OPENLIT_CLICKHOUSE_IMAGE_HASH = "a26299cbd773b278125b46f692609c7472f1f49cb4713d4b6a2e649b9f0a66fa"
# The Python base of the data-preparation worker, built only with [luntu] prepare.
DATAPREP_IMAGE = "python:3.13-slim-trixie"
DATAPREP_IMAGE_HASH = "8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f"
# Packages and binaries that images build from by release, no image bases: the shipped locks are in packagelocks.py's
# folders (docker/mcpo, docker/dataprep).
MCPO_VERSION = "0.0.21"
DOCLING_VERSION = "2.159.1"
DATAJUICER_VERSION = "1.6.5"
GITLEAKS_VERSION = "8.30.1"
TELEMETRY_IMAGE = "otel/opentelemetry-collector:0.167.0"
TELEMETRY_IMAGE_HASH = "5aa3a4501ec3748a48ec7bc1558ce8803d8250f3f859cd8fbc789f3f771dac83"
WEB_SEARCH_IMAGE_HASH = "2ed146987413cda5e82eda3406d5d4e037a5adb2b7b8ab6d43a116761412c3b1"
# Where the dataset sources are by default: below the project's data folder, and below the system data folder in the
# system deployment (RUI-5).
SOURCES_DIR = Path("data/datasets")
LOTSE_ENGINE_DIR = Path("data/lotse-engine")
SYSTEM_SOURCES_DIR = Path("datasets")
# Open WebUI's terminal proxy gives a request 300 seconds; the command wait leaves time for the rest.
COMMAND_WAIT_MAX = 240
# The longest readiness wait, one week. Compose rejects values beyond its own duration range.
WAIT_TIMEOUT_MAX = 7 * 24 * 3600
# The running release's public signing key; each release generates its own key, and loaf setup signature-key pins
# its SHA-256. %RELEASE% in code_signature_key_url is replaced with the current release number when settings load.
SIGNING_KEY_URL_TEMPLATE = "https://github.com/lfech/local-ai-ferry/releases/download/v%RELEASE%/loaf-signing-key.pem"


def signing_key_url(version: str) -> str:
    return SIGNING_KEY_URL_TEMPLATE.replace("%RELEASE%", version.partition("+")[0])


SIGNING_KEY_URL = signing_key_url(assets.release_version())
CODE_SIGNATURE_MODES = ("integrity", "authentication")
# [tests] settings that loaf test passes to the tests as environment variables of the same name in capitals.
TEST_FLAGS = ("allow_legacy_terminal_bridge", "use_memory_tmp")
# The units of a duration such as loaf test --max-runtime 500ms takes, in seconds.
DURATION_UNITS = {"ms": 0.001, "s": 1, "min": 60, "h": 3600}
NPM_REGISTRY = "https://registry.npmjs.org/"


# Configuration failures are ValueErrors so the CLI can report them as user input errors.
class ConfigError(ValueError):
    """The project configuration could not be read or validated."""


# Settings fields whose names carry a service prefix instead of the section name.
SECTION_FIELD_PREFIXES = {
    "open_terminal": ("terminal_server",),
    "mcpo": ("mcpo",),
    "searxng": ("web_search",),
    "luntu": ("research_training", "research_ui"),
    "openlit": ("insight_openlit", "insight_telemetry"),
    "package": ("package",),
}


# Attach the section, parser, key and Compose variable to a dataclass field (CFG-2).
def setting(section: str, parse, default, *, key: str | None = None, env: str | None = None):
    """Declare a configuration setting: its section, the parser that validates its text, its built-in default, its key
    when the field name does not give it, and the Compose variable that passes it on unchanged, if any."""
    return dataclasses.field(default=default, metadata={"section": section, "key": key, "parse": parse, "env": env})


# Turn a deployment name into its Compose project, validating it before it reaches Docker (SRV-4).
def namespace(name: str) -> str:
    """The deployment's Compose project, loaf-NAME, which starts the names of its containers, networks and volumes."""
    if not name:
        return DEPLOYMENT

    full = f"{DEPLOYMENT}-{name}"
    # The name tags the images, so latest would share the default deployment's images.
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name) or name == "latest" or len(full) > 128:
        raise ValueError("expected a lowercase Compose name other than latest within Docker's tag length limit "
                         "(e.g. v1-2-3)")

    return full


# Recover the NAME from a namespace, or empty for the default deployment.
def namespace_name(namespace: str) -> str:
    """The NAME in a namespace loaf-NAME; empty for the default deployment."""
    return "" if namespace == DEPLOYMENT else namespace.removeprefix(f"{DEPLOYMENT}-")


# Validate a configured namespace while returning the text unchanged for configuration editing.
def namespace_value(value: str) -> str:
    namespace(value)
    return value


# A number in a message that a person can act on.
def whole_number(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"expected a whole number, not {value!r}") from None


# Reject zero and negatives where a count or size must be positive.
def positive_int(value: str) -> int:
    number = whole_number(value)
    if number < 1:
        raise ValueError("expected a positive integer")

    return number


# A duration with ms, s, min or h, in seconds; a bare number counts as seconds: 500ms, 0.5s, 5min, 1h.
def duration(value: str) -> float:
    match = re.fullmatch(r"\s*(\d+(?:\.\d*)?|\.\d+)\s*([a-z]*)\s*", value)
    if not match or (match[2] and match[2] not in DURATION_UNITS):
        raise ValueError("expected a number with ms, s, min or h, such as 500ms, 0.5s, 5min or 1h")
    seconds = float(match[1]) * DURATION_UNITS[match[2] or "s"]
    if not isfinite(seconds):
        raise ValueError("expected a finite duration")
    return seconds


# Reject NaN and infinity so downstream arithmetic stays meaningful.
def positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        number = 0.0
    if not isfinite(number) or number <= 0:
        raise ValueError("expected a finite positive number")

    return number


# Allow 0 to mean no limit, but cap the wait at Compose's duration range.
def wait_timeout_value(value: str) -> int:
    number = whole_number(value)
    if not 0 <= number <= WAIT_TIMEOUT_MAX:
        raise ValueError(f"expected 0 to wait without a limit or at most {WAIT_TIMEOUT_MAX} seconds (one week)")

    return number


# Cap a command wait below the terminal proxy's own request timeout.
def command_wait_value(value: str) -> int:
    number = whole_number(value)
    if not 0 <= number <= COMMAND_WAIT_MAX:
        raise ValueError(f"expected 0 to return at once or at most {COMMAND_WAIT_MAX} seconds")

    return number


# Restrict ports to the range that Docker and browsers accept.
def port_value(value: str) -> int:
    number = whole_number(value)
    if not 1 <= number <= 65535:
        raise ValueError("expected a port from 1 to 65535")

    return number


# Restrict compression to the levels that xz supports.
def compression_value(value: str) -> int:
    number = whole_number(value)
    if not 0 <= number <= 9:
        raise ValueError("expected a compression level from 0 to 9")

    return number


# The oldest archive format that an import accepts, within those this release reads.
def archive_version_value(value: str) -> int:
    number = whole_number(value)
    if not 1 <= number <= ARCHIVE_VERSION:
        raise ValueError(f"expected an archive format up to {ARCHIVE_VERSION}")

    # The settings database of an earlier release names a format that this one no longer reads.
    return max(number, ARCHIVE_VERSION_MIN)


# A comma-separated list whose values come from a fixed set; the empty text is the empty list.
def choice_list(allowed: tuple[str, ...]):
    def parse(value: str) -> tuple[str, ...]:
        names = tuple(dict.fromkeys(name.strip() for name in value.split(",") if name.strip()))
        if unknown := [name for name in names if name not in allowed]:
            raise ValueError(f"unknown value {', '.join(unknown)}. Use a comma-separated list of {', '.join(allowed)}")
        return names

    return parse


# Use configparser's own boolean spellings so configuration and Compose agree.
def boolean_value(value: str) -> bool:
    try:
        return ConfigParser.BOOLEAN_STATES[value.lower()]
    except KeyError as exc:
        raise ValueError("expected true or false") from exc


# Reject a blank path where the caller needs a real one.
def path_value(value: str) -> Path:
    if not value:
        raise ValueError("expected a path")

    return Path(value)


# Normalize the registry URL and reject credentials or queries that npm would misuse.
def npm_registry_value(value: str) -> str:
    url = urlsplit(value)
    if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
            or url.query or url.fragment or any(character.isspace() for character in value)):
        raise ValueError("expected an HTTP(S) npm registry URL without credentials, a query or a fragment")

    _ = url.port  # Raises ValueError for an invalid port.

    return value.rstrip("/") + "/"


# Require a JSON definition, since MCPO cannot load anything else.
def mcpo_path_value(value: str) -> Path:
    path = path_value(value)
    if path.suffix != ".json":
        raise ValueError("expected a path to a .json definition")

    return path


# Treat a blank value as "not configured" rather than as the current directory.
def optional_path_value(value: str) -> Path | None:
    return Path(value) if value else None


# Reject empty references, whitespace that would split the image name and a digest, which belongs in the hash setting (IMG-3).
def image_value(value: str) -> str:
    if not value or any(character.isspace() for character in value):
        raise ValueError("expected a nonempty image reference without spaces")

    if "@" in value:
        raise ValueError("expected repository:tag without a digest; set the digest in the matching *_image_hash")

    return value


# A release of a package or binary that the build locks with hashes (GEN-6).
def release_value(name: str, example: str) -> Callable[[str], str]:
    def parse(value: str) -> str:
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){1,3}", value):
            raise ValueError(f"expected a released {name} version such as {example}")

        return value

    return parse


# Accept a SHA-256 image digest in hex, or empty for an unpinned tag (SYS-3, GEN-6).
def image_hash_value(value: str) -> str:
    if value and not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("expected 64 lowercase hexadecimal digits of the image's SHA-256 digest, or empty to leave "
                         "the tag unpinned")

    return value


# Build a parser for one image's recipe variant (IMG-3).
def image_mode_value(modes: tuple[str, ...]):
    def parse(value: str) -> str:
        if value not in modes:
            raise ValueError(f"expected one of {', '.join(modes)}")

        return value

    return parse


# The Compose reference of an upstream base: the tag, pinned by digest when one is set (SYS-3, GEN-6).
def image_reference(image: str, digest: str) -> str:
    return f"{image}@sha256:{digest}" if digest else image


# Accept only a literal address, not a host name, so Compose binds predictably.
def address_value(value: str) -> str:
    try:
        address = ip_address(value)
    except ValueError as exc:
        raise ValueError("expected an IPv4 or IPv6 address") from exc

    if getattr(address, "scope_id", None):
        raise ValueError("expected an IP address without an interface scope")

    return str(address)


# Keep volume options a JSON object of strings for Compose's driver_opts.
def volume_options_value(value: str) -> str:
    options = json.loads(value)
    if not isinstance(options, dict) or any(not isinstance(item, str) for item in options.values()):
        raise ValueError("expected a JSON object with string values")

    return json.dumps(options)


# Allow only the two signature checks the launcher implements.
def code_signature_value(value: str) -> str:
    if value not in CODE_SIGNATURE_MODES:
        raise ValueError("expected integrity or authentication")

    return value


# Allow blank to skip pinning, otherwise require a lowercase SHA-256.
def key_sha256_value(value: str) -> str:
    if value and not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("expected a lowercase hexadecimal SHA-256, or blank")

    return value


# Allow only local files or HTTPS, since a key must not arrive over plain HTTP. %RELEASE% names the current release.
def key_url_value(value: str) -> str:
    value = value.replace("%RELEASE%", assets.release_version().partition("+")[0])
    url = urlsplit(value)
    if url.scheme not in ("https", "file") or any(character.isspace() for character in value):
        raise ValueError("expected an https:// or file:// URL")

    return value


# Restrict the terminal preset to the access levels Open WebUI supports.
def terminal_webui_access_value(value: str) -> str:
    if value not in ("admins", "users"):
        raise ValueError("expected admins or users")

    return value


# Restrict the platform to the detection modes the launcher understands.
def gpu_platform_value(value: str) -> str:
    if value not in ("auto", "native", "wsl2"):
        raise ValueError("expected auto, native or wsl2")

    return value


# A relative path would depend on the working directory at runtime.
def absolute_path_value(value: str) -> Path:
    if not Path(value).is_absolute():
        raise ValueError("expected an absolute path")

    return Path(value)


# Restrict MCPO tool exposure to the two supported modes.
def mcpo_tools_value(value: str) -> str:
    if value not in ("all", "none"):
        raise ValueError("expected all or none")

    return value


# Restrict the terminal tool palette to the two shipped sets.
def terminal_tool_palette_value(value: str) -> str:
    if value not in ("standard", "reduced"):
        raise ValueError("expected standard or reduced")

    return value


# Accept only language tags that SearXNG can pass through safely.
def web_search_language_value(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_,-]{1,32}", value):
        raise ValueError("expected a language code such as all, en or en-US")

    return value


# Keep the result count within the provider's practical limit.
def web_search_result_count_value(value: str) -> int:
    count = positive_int(value)
    if not 1 <= count <= 20:
        raise ValueError("expected from 1 to 20 results")

    return count


# The GPUs that research may use: all, none or a comma-separated list of GPU indices such as 0,1.
def gpus_value(value: str) -> str:
    text = value.strip().lower()
    if text in ("all", "none"):
        return text
    parts = [part.strip() for part in text.split(",")]
    if not all(part.isascii() and part.isdecimal() for part in parts) or len(set(map(int, parts))) != len(parts):
        raise ValueError("expected all, none or a list of different GPU indices such as 0,1")

    return ",".join(str(int(part)) for part in parts)


# Keep retries fast enough to recover and slow enough not to hammer a destination.
def retry_seconds_value(value: str) -> int:
    seconds = positive_int(value)
    if not 5 <= seconds <= 3600:
        raise ValueError("expected from 5 to 3600 seconds")

    return seconds


PUBLIC_HOST = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])?")


# Validate a dashboard's HTTPS address behind a TLS reverse proxy.
def public_url_value(value: str) -> str | None:
    if not value.strip():
        return None

    problem = ("expected https://NAME with a DNS name that has a dot and no path, "
               "such as https://openlit.example.org")
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError as exc:
        raise ValueError(problem) from exc

    host = parts.hostname or ""
    if (parts.scheme != "https" or not PUBLIC_HOST.fullmatch(host) or parts.username is not None
            or parts.path not in ("", "/") or parts.query or parts.fragment or port == 0):
        raise ValueError(problem)

    return f"https://{host}" + (f":{port}" if port else "")


# The range that chat containers' bridges share.
def terminal_subnet_value(value: str) -> str:
    try:
        network = ip_network(value.strip())
    except ValueError as exc:
        raise ValueError("expected an IPv4 network in CIDR notation, such as 198.19.0.0/20") from exc

    if network.version != 4 or not 12 <= network.prefixlen <= 24:
        raise ValueError("expected an IPv4 network from /12 to /24, such as 198.19.0.0/20")

    return str(network)


# Restrict the terminal network to the modes the Compose file defines.
def terminal_network_value(value: str) -> str:
    if value not in ("isolated", "host", "local"):
        raise ValueError("expected isolated, host or local")

    return value


# Allow only the APT source suffixes that the private source parser reads.
def apt_source_file_value(value: str) -> Path | None:
    path = optional_path_value(value)
    if path is not None and path.suffix not in (".list", ".sources"):
        raise ValueError("expected a Debian APT file ending in .list or .sources")

    return path


# Require a dedicated absolute package directory without spaces or traversal segments.
def package_directory(value: str) -> Path:
    path = Path(value)
    if (not re.fullmatch(r"/[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)+", value)
            or ".." in path.parts or str(path) != value):
        raise ValueError("expected a dedicated absolute directory with no spaces or dot segments")

    return path


# Keep the package config and data directories from overlapping each other or system paths.
def package_directories(settings: "Settings") -> tuple[Path, Path]:
    config_dir, data_dir = settings.package_system_config_dir, settings.package_system_data_dir
    reserved = tuple(map(Path, ("/bin", "/dev", "/proc", "/sys", "/run", "/usr/bin", "/usr/lib",
                                "/usr/share/bash-completion", "/usr/share/doc", "/usr/share/loaf",
                                "/usr/share/man", "/var/lib/dpkg", "/var/lib/docker")))

    for directory, other in ((config_dir, data_dir), (data_dir, config_dir)):
        if any(directory.is_relative_to(path) or path.is_relative_to(directory) for path in (*reserved, other)):
            raise ConfigError(f"[package] system directory {directory} overlaps a system or loaf package directory.")

    return config_dir, data_dir


# Every deployment setting, declared once with its section, parser, default and Compose variable.
@dataclass(frozen=True)
class Settings:
    """Every deployment setting, with its configuration section, parser, default and Compose variable."""

    namespace_name: str = setting("launcher", namespace_value, "", key="namespace")
    models_file: Path | None = setting("launcher", optional_path_value, None)
    wait_timeout: int = setting("launcher", wait_timeout_value, DEFAULT_WAIT_TIMEOUT)
    # Whether Compose reads a .env file in the project directory, whose variables override settings.
    docker_env_enable: bool = setting("launcher", boolean_value, False)

    # Each image is the upstream base that loaf's recipe patches; compose_variables passes tag and digest on together.
    ollama_image: str = setting("images", image_value, OLLAMA_IMAGE)
    ollama_image_hash: str = setting("images", image_hash_value, OLLAMA_IMAGE_HASH)
    # The recipe variant; rocm builds Ollama's -rocm image and serves on AMD GPUs, the others on NVIDIA or CPU.
    ollama_mode: str = setting("images", image_mode_value(OLLAMA_MODES), "cuda13", env="LOAF_INI_OLLAMA_MODE")
    webui_image: str = setting("images", image_value, WEBUI_IMAGE)
    webui_image_hash: str = setting("images", image_hash_value, WEBUI_IMAGE_HASH)
    # The upstream vLLM image: the base of the research worker of swift_mode = cuda, which is where vLLM comes from.
    vllm_image: str = setting("images", image_value, VLLM_IMAGE)
    vllm_image_hash: str = setting("images", image_hash_value, VLLM_IMAGE_HASH)
    # The Python base of the cpu and cuda-slim research workers; the Compose target is loaf-swift-<mode>.
    swift_image: str = setting("images", image_value, SWIFT_IMAGE)
    swift_image_hash: str = setting("images", image_hash_value, SWIFT_IMAGE_HASH)
    swift_mode: str = setting("images", image_mode_value(SWIFT_MODES), "cuda-slim", env="LOAF_INI_SWIFT_MODE")
    terminal_server_image: str = setting("images", image_value, OPEN_TERMINAL_IMAGE)
    terminal_server_image_hash: str = setting("images", image_hash_value, OPEN_TERMINAL_IMAGE_HASH)

    # OLL-2
    context_length: int = setting("ollama", positive_int, 16384, env="LOAF_INI_CONTEXT_LENGTH")
    startup_timeout: int = setting("ollama", positive_int, 60, env="LOAF_INI_STARTUP_TIMEOUT")
    cuda_visible_devices: str = setting("ollama", str, "")
    gpu_platform: str = setting("ollama", gpu_platform_value, "auto")
    rocr_visible_devices: str = setting("ollama", str, "")
    rocdxg_dir: Path = setting("ollama", absolute_path_value, Path("/opt/rocm"), env="LOAF_ROCDXG_DIR")

    webui_enabled: bool = setting("openwebui", boolean_value, True, key="enabled", env="LOAF_WEBUI_ENABLED")
    bind_address: str = setting("openwebui", address_value, "127.0.0.1", env="LOAF_WEBUI_BIND_ADDRESS")
    port: int = setting("openwebui", port_value, 3000, env="LOAF_WEBUI_PORT")
    auth: bool = setting("openwebui", boolean_value, True, env="LOAF_WEBUI_AUTH")
    api_keys_enable: bool = setting("openwebui", boolean_value, True, env="LOAF_WEBUI_API_KEYS_ENABLE")
    mcpo_tools: str = setting("openwebui", mcpo_tools_value, "all", env="LOAF_WEBUI_MCPO_TOOLS")
    subagents: bool = setting("openwebui", boolean_value, True, env="LOAF_WEBUI_SUBAGENTS")
    subagents_max_concurrent: int = setting("openwebui", positive_int, 2, env="LOAF_WEBUI_SUBAGENTS_MAX_CONCURRENT")
    subagents_max_background: int = setting("openwebui", positive_int, 1, env="LOAF_WEBUI_SUBAGENTS_MAX_BACKGROUND")
    code_execution: bool = setting("openwebui", boolean_value, True, env="LOAF_WEBUI_CODE_EXECUTION")
    image_generation: bool = setting("openwebui", boolean_value, False, env="LOAF_WEBUI_IMAGE_GENERATION")
    image_prompt_generation: bool = setting("openwebui", boolean_value, True, env="LOAF_WEBUI_IMAGE_PROMPT_GENERATION")
    video_generation: bool = setting("openwebui", boolean_value, False, env="LOAF_WEBUI_VIDEO_GENERATION")
    video_timeout: int = setting("openwebui", positive_int, 900, env="LOAF_WEBUI_VIDEO_TIMEOUT")
    video_poll_interval: float = setting("openwebui", positive_float, 5.0, env="LOAF_WEBUI_VIDEO_POLL_INTERVAL")
    disable_startup_config_sync: bool = setting("openwebui", boolean_value, False,
                                                env="LOAF_WEBUI_DISABLE_STARTUP_CONFIG_SYNC")

    # The one switch of the whole deployment: no service has an online setting of its own (CTL-4).
    online: bool = setting("online", boolean_value, True, key="enabled")

    backup_dir: Path = setting("transfer", path_value, Path("exports"))
    # An export without types takes these purposes or types, and these image groups, as far as the deployment has them.
    default_export: tuple[str, ...] = setting(
        "transfer", choice_list((*TRANSFER_PURPOSES, *TRANSFER_TYPES)), ("backup",))
    default_images_included: tuple[str, ...] = setting(
        "transfer", choice_list(TRANSFER_IMAGES), TRANSFER_IMAGES)
    compression_level: int = setting("transfer", compression_value, DEFAULT_COMPRESSION_LEVEL)
    encrypt_exports: bool = setting("transfer", boolean_value, False)
    archive_version_min: int = setting("transfer", archive_version_value, ARCHIVE_VERSION_MIN)

    terminal_server_enabled: bool = setting("open_terminal", boolean_value, False)
    terminal_server_apt_source_file: Path | None = setting("open_terminal", apt_source_file_value, None)
    terminal_server_apt_repository_dir: Path | None = setting("open_terminal", optional_path_value, None)
    terminal_server_apt_keep_default_sources: bool = setting("open_terminal", boolean_value, False)
    terminal_server_network: str = setting("open_terminal", terminal_network_value, "local",
                                           env="LOAF_TERMINAL_NETWORK")
    # Open WebUI accounts that may use the preset terminal connection: admins, or users for every account.
    terminal_server_webui_access: str = setting("open_terminal", terminal_webui_access_value, "admins",
                                                env="LOAF_TERMINAL_WEBUI_ACCESS")
    terminal_server_tool_palette: str = setting("open_terminal", terminal_tool_palette_value, "standard",
                                                env="LOAF_TERMINAL_TOOL_PALETTE")
    terminal_server_cpus: int = setting("open_terminal", positive_int, 2, env="LOAF_TERMINAL_CPUS")
    terminal_server_memory_mib: int = setting("open_terminal", positive_int, 2048, env="LOAF_TERMINAL_MEMORY_MIB")
    terminal_server_max_workspaces: int = setting("open_terminal", positive_int, 45,
                                                  env="LOAF_TERMINAL_MAX_WORKSPACES")
    terminal_server_max_workspaces_per_account: int = setting("open_terminal", positive_int, 3,
                                                              env="LOAF_TERMINAL_MAX_WORKSPACES_PER_ACCOUNT")
    # One range for all chat containers; each container's own bridge takes eight addresses of it.
    terminal_server_subnet: str = setting("open_terminal", terminal_subnet_value, "198.19.0.0/20",
                                          env="LOAF_TERMINAL_SUBNET")
    # Whether model commands run as root in chat containers; otherwise as the account's user with sudo for APT.
    terminal_server_root: bool = setting("open_terminal", boolean_value, False, env="LOAF_TERMINAL_ROOT")
    terminal_server_idle_seconds: int = setting("open_terminal", positive_int, 900, env="LOAF_TERMINAL_IDLE_SECONDS")
    terminal_server_command_seconds: int = setting("open_terminal", positive_int, 900,
                                                   env="LOAF_TERMINAL_COMMAND_SECONDS")
    # Seconds a model's command may run before run_command returns without its result; 0 returns at once.
    terminal_server_command_wait_seconds: int = setting("open_terminal", command_wait_value, 120,
                                                        env="LOAF_TERMINAL_COMMAND_WAIT_SECONDS")
    terminal_server_volume_driver: str = setting("open_terminal", image_value, "local",
                                                 env="LOAF_TERMINAL_VOLUME_DRIVER")
    terminal_server_volume_options: str = setting("open_terminal", volume_options_value, "{}",
                                                  env="LOAF_TERMINAL_VOLUME_OPTIONS")

    mcpo_enabled: bool = setting("mcpo", boolean_value, False)
    mcpo_config_file: Path = setting("mcpo", mcpo_path_value, Path("mcpo.json"))
    mcpo_npm_registry: str = setting("mcpo", npm_registry_value, NPM_REGISTRY)

    web_search_enabled: bool = setting("searxng", boolean_value, False, env="LOAF_WEB_SEARCH_ENABLE")
    web_search_confirmation: bool = setting("searxng", boolean_value, True, env="LOAF_WEB_SEARCH_CONFIRMATION")
    web_search_image: str = setting("images", image_value, WEB_SEARCH_IMAGE)
    web_search_image_hash: str = setting("images", image_hash_value, WEB_SEARCH_IMAGE_HASH)
    openlit_image: str = setting("images", image_value, OPENLIT_IMAGE)
    openlit_image_hash: str = setting("images", image_hash_value, OPENLIT_IMAGE_HASH)
    openlit_clickhouse_image: str = setting("images", image_value, OPENLIT_CLICKHOUSE_IMAGE)
    openlit_clickhouse_image_hash: str = setting("images", image_hash_value, OPENLIT_CLICKHOUSE_IMAGE_HASH)
    mcpo_version: str = setting("images", release_value("MCPO", "0.0.21"), MCPO_VERSION)
    dataprep_image: str = setting("images", image_value, DATAPREP_IMAGE)
    dataprep_image_hash: str = setting("images", image_hash_value, DATAPREP_IMAGE_HASH)
    docling_version: str = setting("images", release_value("Docling", "2.159.1"), DOCLING_VERSION)
    datajuicer_version: str = setting("images", release_value("Data-Juicer", "1.6.5"), DATAJUICER_VERSION)
    gitleaks_version: str = setting("images", release_value("gitleaks", "8.30.1"), GITLEAKS_VERSION)
    telemetry_image: str = setting("images", image_value, TELEMETRY_IMAGE)
    telemetry_image_hash: str = setting("images", image_hash_value, TELEMETRY_IMAGE_HASH)
    web_search_language: str = setting("searxng", web_search_language_value, "all", env="LOAF_WEB_SEARCH_LANGUAGE")
    web_search_result_count: int = setting("searxng", web_search_result_count_value, 5,
                                           env="LOAF_WEB_SEARCH_RESULT_COUNT")


    # Luntu always runs, behind a sign-in gate on this host; [luntu] enabled turns its Research section on,
    # which needs the MS-SWIFT worker image (CTL-1, RES-1).
    research_training_enabled: bool = setting("luntu", boolean_value, False)
    research_ui_port: int = setting("luntu", port_value, 3002, env="LOAF_RESEARCH_UI_PORT")
    # The folder of dataset sources: each subfolder is one source, which Luntu mounts read-only at /sources. Blank turns
    # it off. Whether the runner may prepare a source with the dataprep image, and the GPUs that it gives to jobs.
    research_ui_sources_dir: Path | None = setting("luntu", optional_path_value, SOURCES_DIR)
    research_ui_prepare: bool = setting("luntu", boolean_value, False)
    research_ui_gpus: str = setting("luntu", gpus_value, "all", env="LOAF_RESEARCH_UI_GPUS")
    # Lotse, the collateral-aware training modules for MS-SWIFT that loaf carries (LTS-1), and the host folder of the
    # administrator's Lotse plugins, resolved like sources_dir; blank adds none (LTS-3).
    research_ui_lotse: bool = setting("luntu", boolean_value, False)
    research_ui_lotse_plugins: Path | None = setting("luntu", optional_path_value, None)
    # Lotse's training backends besides MS-SWIFT, which is always on: TRL, the Lotse engine and vLLM as the text
    # generator of modules, each off by default; and the host folder of the engine build, resolved like sources_dir
    # (lotse-in-luntu.md, "Settings and what each backend needs"). A missing folder makes the engine unavailable in
    # Luntu and never stops a start of loaf.
    research_ui_lotse_trl: bool = setting("luntu", boolean_value, False)
    research_ui_lotse_engine: bool = setting("luntu", boolean_value, False)
    research_ui_lotse_vllm: bool = setting("luntu", boolean_value, False)
    research_ui_lotse_engine_dir: Path | None = setting("luntu", optional_path_value, LOTSE_ENGINE_DIR)

    # The [openlit] section switches OpenLIT and its OpenTelemetry Collector, with a bounded queue and bounded retries.
    insight_telemetry_enabled: bool = setting("openlit", boolean_value, False, key="telemetry_enabled")
    insight_telemetry_retry_seconds: int = setting("openlit", retry_seconds_value, 120, key="telemetry_retry_seconds",
                                                    env="LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS")

    insight_openlit_enabled: bool = setting("openlit", boolean_value, False)
    insight_openlit_port: int = setting("openlit", port_value, 3001, env="LOAF_INSIGHT_OPENLIT_PORT")
    insight_openlit_bind_address: str = setting("openlit", address_value, "127.0.0.1",
                                                 env="LOAF_INSIGHT_OPENLIT_BIND_ADDRESS")
    insight_openlit_url: str | None = setting("openlit", public_url_value, None)

    allow_legacy_terminal_bridge: bool = setting("tests", boolean_value, False)
    use_memory_tmp: bool = setting("tests", boolean_value, False)
    log_file: Path | None = setting("tests", optional_path_value, None)
    jobs: int = setting("tests", positive_int, 2)

    package_system_config_dir: Path = setting("package", package_directory, assets.SYSTEM_CONFIG_DIR)
    package_system_data_dir: Path = setting("package", package_directory, assets.SYSTEM_PROJECT_DIR)
    package_system_create_test_repository: bool = setting("package", boolean_value, False)
    package_code_signature_fail_allow: bool = setting("package", boolean_value, False)
    # integrity checks the installed files against their bundled manifest; authentication also requires the
    # manifest's public key to have the pinned SHA-256.
    package_code_signature: str = setting("package", code_signature_value, "integrity")
    package_code_signature_key_sha256: str = setting("package", key_sha256_value, "")
    package_code_signature_key_url: str = setting("package", key_url_value, SIGNING_KEY_URL)

    # The GPU vendor of the serving runtime, which ollama_mode selects.
    @property
    def gpu_backend(self) -> str:
        return "rocm" if self.ollama_mode == "rocm" else "cuda"

    # Export the Compose variables, including derived online and banner values.
    def compose_variables(self) -> dict[str, str]:
        values = {}
        for field in dataclasses.fields(self):
            if variable := field.metadata.get("env"):
                value = getattr(self, field.name)
                values[variable] = str(value).lower() if isinstance(value, bool) else str(value)

        # The banner timestamp makes Open WebUI refresh the notice on each start.
        return {
            **values,
            "LOAF_INI_OLLAMA_IMAGE": image_reference(self.ollama_image, self.ollama_image_hash),
            "LOAF_INI_WEBUI_IMAGE": image_reference(self.webui_image, self.webui_image_hash),
            "LOAF_INI_VLLM_IMAGE": image_reference(self.vllm_image, self.vllm_image_hash),
            "LOAF_INI_SWIFT_IMAGE": image_reference(self.swift_image, self.swift_image_hash),
            "LOAF_INI_DATAPREP_IMAGE": image_reference(self.dataprep_image, self.dataprep_image_hash),
            "LOAF_INI_DOCLING_VERSION": self.docling_version,
            "LOAF_INI_DATAJUICER_VERSION": self.datajuicer_version,
            "LOAF_INI_GITLEAKS_VERSION": self.gitleaks_version,
            "LOAF_TERMINAL_BASE_IMAGE": image_reference(self.terminal_server_image, self.terminal_server_image_hash),
            "LOAF_WEB_SEARCH_BASE_IMAGE": image_reference(self.web_search_image, self.web_search_image_hash),
            "LOAF_OPENLIT_BASE_IMAGE": image_reference(self.openlit_image, self.openlit_image_hash),
            "LOAF_OPENLIT_CLICKHOUSE_BASE_IMAGE": image_reference(self.openlit_clickhouse_image,
                                                                  self.openlit_clickhouse_image_hash),
            "LOAF_TELEMETRY_BASE_IMAGE": image_reference(self.telemetry_image, self.telemetry_image_hash),
            "LOAF_WEBUI_BANNERS": json.dumps([{
                "id": "loaf-web-search-notice",
                "type": "warning",
                "title": "Web search",
                "content": "Your query will be sent to the configured web search provider.",
                "dismissible": True,
                "timestamp": int(time.time()),
            }] if self.web_search_enabled and not self.web_search_confirmation else []),
        }

    # The address a local client uses to reach Open WebUI.
    def webui_url(self, *, numeric_loopback: bool = False) -> str:
        return local_url(self.bind_address, self.port, numeric_loopback=numeric_loopback)


# Turn a published address and port into a URL that works on this host.
def local_url(bind_address: str, port: int, *, numeric_loopback: bool = False) -> str:
    """The http address on this host of a port that loaf publishes on bind_address."""
    address = ip_address(bind_address)

    if bind_address in ("127.0.0.1", "0.0.0.0"):
        host = "127.0.0.1" if numeric_loopback else "localhost"
    elif address.version == 6:
        host = "[::1]" if address.is_unspecified else f"[{address}]"
    else:
        host = str(address)

    return f"http://{host}:{port}"


# Build the parser table from the Settings fields and check the field names match their sections.
def setting_tables() -> tuple[dict[str, dict], dict[tuple[str, str], str]]:
    """The parser of each configuration key by section, and the Settings field of each (section, key)."""
    sections: dict[str, dict] = {}
    fields: dict[tuple[str, str], str] = {}
    for field in dataclasses.fields(Settings):
        # Fields without a section have no configuration key.
        if "section" not in field.metadata:
            continue
        section = field.metadata["section"]
        prefixes = SECTION_FIELD_PREFIXES.get(section)
        if prefixes:
            prefix = next((name + "_" for name in prefixes if field.name.startswith(name + "_")), None)
            if prefix is None:
                raise AssertionError(f"Settings.{field.name} must start with one of {prefixes}")
        else:
            prefix = ""
        key = field.metadata["key"] or field.name.removeprefix(prefix)
        sections.setdefault(section, {})[key] = field.metadata["parse"]
        fields[section, key] = field.name

    return sections, fields


SECTIONS, FIELD_NAMES = setting_tables()

# Settings that earlier releases read, with what replaces them.
_INCLUDE_REPLACEMENT = "An export without types takes what [transfer] default_export and default_images_included name."
_ONLINE_REPLACEMENT = "One switch decides for the whole deployment: 'loaf run online' or 'loaf run offline'."
RETIRED_SETTINGS = {
    ("transfer", "export_models"): "Save a chat model's Modelfile with 'loaf model export NAME --to DIR'.",
    ("transfer", "import_models"): "Ollama's next start replays the saved Modelfiles; 'loaf import' starts nothing.",
    ("transfer", "export_dir"): "Use [transfer] backup_dir; the setting was renamed.",
    ("transfer", "backup_version_min"): "Use [transfer] archive_version_min.",
    **{(section, "include_in_backup"): _INCLUDE_REPLACEMENT
       for section in ("open_terminal", "mcpo", "searxng", "openlit", "terminal_server", "web_search", "insight.openlit")},
    ("transfer", "default_volumes_included"): _INCLUDE_REPLACEMENT,
    ("transfer", "default_optional_parts"): _INCLUDE_REPLACEMENT,
    ("online", "ollama_cloud"): _ONLINE_REPLACEMENT,
    ("online", "webui_downloads"): _ONLINE_REPLACEMENT,
    ("research.ui", "online"): _ONLINE_REPLACEMENT,
    ("research.ui", "enabled"): "Luntu always runs. [luntu] enabled = true turns its Research section on.",
    ("openwebui", "subagents_background"): "Open WebUI always offers background subagents now. [openwebui] "
                                           "subagents_max_background limits them.",
    ("launcher", "system_config"): "Settings stop at the highest present layer: project config, /etc/loaf or packaged defaults.",
}
# The secret files of earlier releases. The settings database holds every secret now, so their paths mean nothing. They are
# ignored instead of refused: the settings of an installed older package still name one, below every project of the host.
SECRET_PATHS = {("terminal_server", "secret_file"), ("insight.openlit", "secret_file"), ("research.ui", "accounts_file"),
                ("open_terminal", "secret_file"), ("openlit", "secret_file"), ("luntu", "accounts_file")}

# The sections that v0.13 renamed: the current section and the prefix that their keys got. Nothing reads the old names;
# this only lets a message name the replacement (GEN-4).
RENAMED_SECTIONS = {
    "webui": ("openwebui", ""),
    "terminal_server": ("open_terminal", ""),
    "web_search": ("searxng", ""),
    "insight.openlit": ("openlit", ""),
    "insight.telemetry": ("openlit", "telemetry_"),
    "research.training": ("luntu", ""),
    "research.ui": ("luntu", ""),
}
# The settings files of releases before v0.13, the later one winning. Nothing reads them any more.
FORMER_FILES = ("config.ini", "config.local.ini", "config.local.ui")

# What stays in the files: loaf needs it before it can read the settings database, or it guards that database (CFG-8).
FILE_SECTIONS = ("package", "tests")
FILE_SETTINGS = {"launcher.namespace", "luntu.port"}


SECTION_LINE = re.compile(r"\s*\[(?P<name>[^]]+)\]\s*")
KEY_LINE = re.compile(r"(?P<comment>[#;]\s*)?(?P<key>[A-Za-z0-9_.-]+)\s*[=:]")


# Edit settings in place so comments and unrelated lines survive.
def edit_text(text: str, values: dict[tuple[str, str], str | None]) -> str:
    """Set settings in configuration text by changing single lines; comments and all other lines stay.

    A value replaces the key's line in its section, or else the commented default (# key = ...), or else
    follows the section header; a missing section is appended. None removes an active setting.
    """
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"

    # Yield the section, key and comment state of every key line in order.
    def entries():
        section = None
        for index, line in enumerate(lines):
            if header := SECTION_LINE.fullmatch(line.rstrip("\r\n")):
                section = header["name"].strip()
            elif match := KEY_LINE.match(line.lstrip()):
                yield index, section, match["key"].lower(), bool(match["comment"])

    for (section, key), value in values.items():
        matches = [(index, commented) for index, found, name, commented in entries() if (found, name) == (section, key)]
        if value is None:
            for index, commented in reversed(matches):
                if not commented:
                    del lines[index]
            continue

        if "\n" in value or "\r" in value:
            raise ValueError(f"[{section}] {key} must be a single line.")

        # Prefer an active line, then a commented default, preserving its line ending.
        target = next((index for index, commented in sorted(matches, key=lambda match: match[1])), None)
        if target is not None:
            ending = lines[target][len(lines[target].rstrip("\r\n")):]
            lines[target] = f"{key} = {value}{ending}"
            continue

        # No line yet: insert after the section header or append a new section.
        header = next((index for index, line in enumerate(lines)
                       if (match := SECTION_LINE.fullmatch(line.rstrip("\r\n"))) and match["name"].strip() == section),
                      None)
        if header is None:
            lines += [*(["\n"] if lines and lines[-1].strip() else []), f"[{section}]\n", f"{key} = {value}\n"]
        else:
            lines.insert(header + 1, f"{key} = {value}\n")

    return "".join(lines)


# Pick the file from the highest layer, including a broken link so the error names it.
def select_file(directories: Sequence[Path], name: str | Path) -> Path:
    """Find the file in the highest configuration layer, including a broken link for diagnostics."""
    for directory in reversed(directories):
        candidate = directory / name
        if candidate.exists() or candidate.is_symlink():
            return candidate

    return directories[-1] / name


# Whether the settings database holds a setting, named like ollama.context_length (CFG-8).
def in_database(name: str) -> bool:
    return name not in FILE_SETTINGS and name.split(".")[0] not in FILE_SECTIONS


# Whether this release reads a setting, named like ollama.context_length.
def is_known(name: str) -> bool:
    section, _, key = name.rpartition(".")
    return key in SECTIONS.get(section, {})


# The current name of a setting that an earlier release stored under a renamed section, or None.
def current_name(name: str) -> str | None:
    section, _, key = name.rpartition(".")
    if section not in RENAMED_SECTIONS or (section, key) in RETIRED_SETTINGS or (section, key) in SECRET_PATHS:
        return None
    renamed, prefix = RENAMED_SECTIONS[section]
    name = f"{renamed}.{prefix}{key}"
    return name if is_known(name) else None


# The settings stored under a former name whose value is not in force: (old name, its value, new name, value in force).
def unused_values(texts: Mapping[str, str]) -> list[tuple[str, str, str, str]]:
    def value(name: str, text: str):
        section, _, key = name.rpartition(".")
        try:
            return convert(section, key, text)[1]
        except ValueError:
            return text

    renamed = [(old, text, current_name(old)) for old, text in sorted(texts.items()) if not is_known(old)]
    return [(old, text, new, texts[new]) for old, text, new in renamed
            if new is not None and new in texts and value(new, text) != value(new, texts[new])]


# The settings files of an earlier release in a folder, and the namespace that they select, or None without a choice.
def former_files(directory: Path) -> tuple[list[Path], str | None]:
    found = [path for name in FORMER_FILES if (path := directory / name).is_file()]
    chosen = None
    for path in found:
        parser = ConfigParser(interpolation=None)
        try:
            parser.read_string(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, INIError):
            continue
        chosen = parser.get("launcher", "namespace", fallback=chosen)
    return found, chosen


# The seed text of every setting that belongs into the settings database (CFG-1).
def layer_texts(*directories: Path, system: bool = False) -> dict[str, str]:
    texts = {}
    for directory in dict.fromkeys(directories):
        texts.update({f"{section}.{key}": value
                      for (section, key), value in read_texts(directory / LUNTU_CONFIG_NAME).items()})
    if system and texts.get("luntu.sources_dir") == str(SOURCES_DIR):
        texts["luntu.sources_dir"] = str(SYSTEM_SOURCES_DIR)
    return {name: value for name, value in texts.items() if in_database(name)}


# Check one setting's text and convert it to its Settings field and value.
def convert(section: str, key: str, text: str) -> tuple[str, object]:
    # Values must stay single-line because the Compose files and banners embed them.
    if any(character in text for character in ("\n", "\x00")):
        raise ValueError("expected a single line of text")
    return FIELD_NAMES.get((section, key), key), SECTIONS[section][key](text)


# The types that release 0.17 split.
SPLIT_TYPES = {"research-datasets": ("datasets-hub", "datasets-own"), "luntu": ("accounts", "projects")}


# [transfer] default_export as the two lists of a settings database from before v0.17 chose it, or None without them.
def former_default_export(stored: Mapping[str, str]) -> str | None:
    lists = [stored.get(f"transfer.{key}") for key in ("default_volumes_included", "default_optional_parts")]
    if "transfer.default_export" in stored or None in lists:
        return None
    named = [name.strip() for text in lists for name in str(text).split(",") if name.strip()]
    chosen = {kind for name in named for kind in SPLIT_TYPES.get(name, (name,))} & set(TRANSFER_TYPES)
    if stored.get("transfer.default_images_included", "all").strip():
        chosen.add("images")
    optional = {"datasets-sources", "secrets"}
    if chosen == set(TRANSFER_TYPES) - optional:
        return "backup"
    return ", ".join(kind for kind in TRANSFER_TYPES if kind in chosen)


# The values of the settings database; a setting that this release no longer knows is left out.
def _stored_values(stored: Mapping[str, str]) -> dict:
    values = {}
    if (former := former_default_export(stored)) is not None:
        stored = {**stored, "transfer.default_export": former}
    for name, text in stored.items():
        section, _, key = name.rpartition(".")
        if not in_database(name) or key not in SECTIONS.get(section, {}):
            continue
        try:
            field, value = convert(section, key, text)
        except ValueError as exc:
            raise ConfigError(f"[{section}] {key} in the settings database: {exc}. Correct it in "
                              f"Luntu's Configuration page.") from exc
        values[field] = value
    return values


# Merge layers in order and run the cross-setting checks that need the final values (CFG-1, CFG-3).
def load(*directories: Path, system: bool = False, stored: Mapping[str, str] | None = None) -> Settings:
    """Apply settings from each directory in order, starting with the built-ins, then those of the settings database."""
    values: dict[str, Any] = {}
    for directory in dict.fromkeys(directories):
        if system and directory == directories[-1]:
            if values.get("research_ui_sources_dir", SOURCES_DIR) == SOURCES_DIR:
                values["research_ui_sources_dir"] = SYSTEM_SOURCES_DIR
        values.update(_layer_values(directory))
    stored_values = _stored_values(stored or {})
    if (system and stored_values.get("research_ui_sources_dir") == SOURCES_DIR
            and values.get("research_ui_sources_dir") == SYSTEM_SOURCES_DIR):
        # Older system databases stored the project-relative default; resolve it inside the system data directory too.
        stored_values["research_ui_sources_dir"] = SYSTEM_SOURCES_DIR
    values.update(stored_values)

    settings = Settings(**values)
    try:
        acceleration.check_image(settings.ollama_mode, settings.ollama_image)
    except acceleration.AccelerationError as exc:
        raise ConfigError(str(exc)) from exc

    return settings


# Resolve the default system configuration, with an environment override for tests.
def system_directory() -> Path | None:
    """The default system configuration. Tests use LOAF_SYSTEM_CONFIG_DIR to replace it."""
    configured = os.environ.get("LOAF_SYSTEM_CONFIG_DIR")
    if configured is None:
        return assets.system_directories()[0]

    return Path(configured) if configured else None


# Assemble the effective layer order: packaged defaults and the highest detected local or system layer.
def layers(defaults: Path, local: Path) -> tuple[Path, ...]:
    """Return the packaged defaults and the highest detected of the project and system layers.

    Precedence is the project config directory, then /etc/loaf, then the packaged defaults. The first layer that is
    present becomes the override layer; values it does not provide come from the packaged defaults.
    """
    system = system_directory()
    if local.is_dir():
        selected = local
    elif system is not None and system.is_dir():
        selected = system
    else:
        selected = None

    return (defaults,) if selected is None or selected == defaults else (defaults, selected)


# One layer's values: the CLI bootstrap and file settings, then the Luntu seed settings. Each file is read and checked
# alone, so an error names the file that holds it.
def _layer_values(directory: Path) -> dict:
    return {**_read_values(directory / CLI_CONFIG_NAME), **_read_values(directory / LUNTU_CONFIG_NAME)}


# Read one file's entries as text, by section and key.
def read_ini(path: Path) -> dict[tuple[str, str], str]:
    parser = ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8-sig") as source:
            parser.read_file(source)
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, INIError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    # [DEFAULT] would leak values into every section, so reject it.
    if parser.defaults():
        raise ConfigError(f"{path}: use the named sections instead of [DEFAULT].")
    if unknown := next((section for section in parser.sections() if section not in SECTIONS and section != "login"), None):
        raise ConfigError(f"{path}: unknown section [{unknown}].")
    if parser.has_section("login"):
        raise ConfigError(f"{path}: [login] has been removed. See the account migration in 'loaf docs upgrade'.")

    return {(section, key): value for section in parser.sections() for key, value in parser[section].items()}


# Read one settings file as text, refusing unknown and retired settings.
def read_texts(path: Path) -> dict[tuple[str, str], str]:
    texts = {name: value for name, value in read_ini(path).items() if name not in SECRET_PATHS}
    for section, key in texts:
        if (section, key) in RETIRED_SETTINGS:
            raise ConfigError(f"{path}: [{section}] {key} has been removed. {RETIRED_SETTINGS[section, key]}")
        if key not in SECTIONS[section]:
            raise ConfigError(f"{path}: unknown setting [{section}] {key}.")

    return texts


# Read one layer's INI values and convert each key with its declared parser.
def _read_values(path: Path) -> dict:
    values = {}
    for (section, key), text in read_texts(path).items():
        try:
            field, value = convert(section, key, text)
        except ValueError as exc:
            raise ConfigError(f"{path}: [{section}] {key}: {exc}.") from exc
        values[field] = value

    return values
