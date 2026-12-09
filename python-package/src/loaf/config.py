"""Project defaults and INI overrides for the launcher."""

from configparser import ConfigParser, Error as INIError
import dataclasses
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import ip_address, ip_network
import json
from math import isfinite
import os
from pathlib import Path
import re
import time
from typing import Sequence
from urllib.parse import urlsplit

from . import acceleration, assets


CONFIG_NAME = "config.ini"
# The default deployment's namespace. [launcher] namespace = NAME selects the namespace loaf-NAME.
DEPLOYMENT = "loaf"
# The system layer between the packaged defaults and a project's config/.
SYSTEM_CONFIG_DIR = assets.SYSTEM_CONFIG_DIR
DEFAULT_WAIT_TIMEOUT = 300
DEFAULT_COMPRESSION_LEVEL = 4
# The archive format this release writes; [transfer] backup_version_min can raise the oldest accepted one.
# Format 3 stores the terminal type as one user volume. Releases before v1.0.0 read only their own format.
ARCHIVE_VERSION = 3
WEBUI_IMAGE = ("ghcr.io/open-webui/open-webui:v0.13.4-slim"
               "@sha256:0c4439e78c24c85e3e7a41936771d3b02f0df38daf28a086cd83ca74804f7676")
OPEN_TERMINAL_IMAGE = ("ghcr.io/open-webui/open-terminal:0.17.20-slim"
                       "@sha256:e38679a8e970feee93476537bd2941ab7f1856b0c246021f0c9fe14a8093be3d")
# SearXNG is the optional keyless web search backend for Open WebUI.
WEB_SEARCH_IMAGE = ("searxng/searxng:2026.12.1-6438ff578"
                    "@sha256:dbc1c8537d6f646625b3ac65df115ace2abf707cf2ff3dec19166cda32a8b32a")
# vLLM serves the optional shared base model; the digest pins the CUDA build for x86_64.
VLLM_IMAGE = "vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1"
TERMINAL_SECRET = Path("config/terminal-server.key")
# The bearer key that the research controller and the dispatcher in the Ollama container share.
RESEARCH_SECRET = Path("config/research.key")
# A service's enabled value: never, with the serving profile, or with loaf run insight.
SERVICE_MODES = ("false", "true", "manual")
# Open WebUI's terminal proxy gives a request 300 seconds; the command wait leaves time for the rest.
COMMAND_WAIT_MAX = 240
# The longest readiness wait, one week. Compose rejects values beyond its own duration range.
WAIT_TIMEOUT_MAX = 7 * 24 * 3600
# Where the release's public signing key is published; loaf setup signature-key pins its SHA-256.
SIGNING_KEY_URL = "https://github.com/lfech/local-ai-ferry/releases/latest/download/loaf-signing-key.pem"
CODE_SIGNATURE_MODES = ("integrity", "authentication")
TERMINAL_KEY_PATTERN = re.compile(rb"[!-~]{32,512}(?:\r?\n)?")
# Recipe and experiment names, which are also their file names in the research configuration volume.
RESEARCH_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
TEST_FLAGS = (
    "run_docker_tests", "run_gpu_tests", "run_cpu_tests", "run_catalog_tests", "run_terminal_server_tests",
    "run_mcpo_tests", "run_research_tests", "allow_legacy_terminal_bridge", "use_memory_tmp",
)
NPM_REGISTRY = "https://registry.npmjs.org/"


# Configuration failures are ValueErrors so the CLI can report them as user input errors.
class ConfigError(ValueError):
    """The project configuration could not be read or validated."""


# The Settings fields of these sections carry the section name: [mcpo] enabled is mcpo_enabled.
PREFIXED_SECTIONS = ("terminal_server", "mcpo", "web_search", "vllm", "research", "research.controller",
                     "insight.telemetry", "insight.openlit", "login", "package")


# Attach the section, parser, key and Compose variable to a dataclass field.
def setting(section: str, parse, default, *, key: str | None = None, env: str | None = None):
    """Declare a config.ini setting: its section, the parser that validates its text, its built-in default, its key
    when the field name does not give it, and the Compose variable that passes it on unchanged, if any."""
    return dataclasses.field(default=default, metadata={"section": section, "key": key, "parse": parse, "env": env})


# Turn a deployment name into its Compose project, validating it before it reaches Docker.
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


# Validate a configured namespace while returning the text unchanged for config.ini editing.
def namespace_value(value: str) -> str:
    namespace(value)
    return value


# Reject zero and negatives where a count or size must be positive.
def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise ValueError("expected a positive integer")

    return number


# Reject NaN and infinity so downstream arithmetic stays meaningful.
def positive_float(value: str) -> float:
    number = float(value)
    if not isfinite(number) or number <= 0:
        raise ValueError("expected a finite positive number")

    return number


# A Hugging Face repository, OWNER/NAME, which also names the checkpoint's directory in the vllm volume.
def vllm_model_value(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}", value):
        raise ValueError("expected a Hugging Face repository OWNER/NAME")

    return value


def cuda_device_value(value: str) -> str:
    if not re.fullmatch(r"[0-9]+|GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
        raise ValueError("expected one NVIDIA GPU index or full GPU UUID")
    return value


# A full commit, so a download always fetches the same files; branch and tag names can move.
def vllm_revision_value(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("expected the repository's full 40-character lowercase commit")

    return value


# The model name that Open WebUI shows and that requests select; Ollama's names keep their colon tag.
def vllm_name_value(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", value):
        raise ValueError("expected a lowercase name of letters, digits, dots, dashes and underscores")

    return value


@dataclasses.dataclass(frozen=True)
class VllmModel:
    """vLLM's model from models.ini: a pinned GGUF file, or a safetensors repository without a quantization."""

    name: str
    repository: str
    revision: str
    # The quantization selects the GGUF file; its configuration and tokenizer come from the base model.
    quantization: str = ""
    base_model: str = ""
    base_revision: str = ""
    # vLLM's parser for the model's tool calls; without one it refuses requests that offer tools.
    tool_call_parser: str = ""
    # fp8 stores safetensors weights in 8 bits while vLLM loads them.
    vllm_quantization: str = ""
    # The name as models.ini spells it; name is its lowercase form.
    original_name: str = ""


def vllm_adapters_value(value: str) -> tuple[tuple[str, str, str], ...]:
    adapters = {}
    for entry in value.replace(",", " ").split():
        name, separator, source = entry.partition("=")
        repository, pin, revision = source.partition("@")
        # A plain folder name is an adapter of one's own; it has no revision.
        local = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", source)
        if not separator or not (pin or local):
            raise ValueError("expected NAME=OWNER/REPO@COMMIT or NAME=FOLDER for each adapter")
        vllm_name_value(name)
        if name in adapters:
            raise ValueError(f"duplicate vLLM adapter name {name!r}")
        adapters[name] = (name, source, "") if local else (name, vllm_model_value(repository),
                                                           vllm_revision_value(revision))
    return tuple(adapters.values())


def vllm_rank_value(value: str) -> int:
    rank = positive_int(value)
    if rank not in (1, 8, 16, 32, 64, 128, 256, 320, 512):
        raise ValueError("expected a vLLM LoRA rank of 1, 8, 16, 32, 64, 128, 256, 320 or 512")
    return rank


# vLLM reserves this share of the GPU's memory for the weights and the KV cache; Ollama uses the rest.
def gpu_share_value(value: str) -> float:
    number = positive_float(value)
    if number >= 1:
        raise ValueError("expected a share of the GPU memory between 0 and 1")

    return number


# Allow 0 to mean no limit, but cap the wait at Compose's duration range.
def wait_timeout_value(value: str) -> int:
    number = int(value)
    if not 0 <= number <= WAIT_TIMEOUT_MAX:
        raise ValueError(f"expected 0 to wait without a limit or at most {WAIT_TIMEOUT_MAX} seconds (one week)")

    return number


# Cap a command wait below the terminal proxy's own request timeout.
def command_wait_value(value: str) -> int:
    number = int(value)
    if not 0 <= number <= COMMAND_WAIT_MAX:
        raise ValueError(f"expected 0 to return at once or at most {COMMAND_WAIT_MAX} seconds")

    return number


# Restrict ports to the range that Docker and browsers accept.
def port_value(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 65535:
        raise ValueError("expected a port from 1 to 65535")

    return number


# Restrict compression to the levels that xz supports.
def compression_value(value: str) -> int:
    number = int(value)
    if not 0 <= number <= 9:
        raise ValueError("expected a compression level from 0 to 9")

    return number


# This release reads only the archive format it writes.
def archive_version_value(value: str) -> int:
    number = int(value)
    # Format 3 changed the terminal type; this release reads nothing older or newer than it writes.
    if number != ARCHIVE_VERSION:
        raise ValueError(f"expected archive format {ARCHIVE_VERSION}")

    return number


# Use configparser's own boolean spellings so config.ini and Compose agree.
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

    url.port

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


# A relative system directory would silently resolve against the current directory.
def system_config_value(value: str) -> Path | None:
    if value and not Path(value).is_absolute():
        raise ValueError("expected an absolute directory, or blank to skip the system configuration")

    return Path(value) if value else None


# Reject empty references and whitespace that would split the image name.
def image_value(value: str) -> str:
    if not value or any(character.isspace() for character in value):
        raise ValueError("expected a nonempty image reference without spaces")

    return value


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


# Allow only local files or HTTPS, since a key must not arrive over plain HTTP.
def key_url_value(value: str) -> str:
    url = urlsplit(value)
    if url.scheme not in ("https", "file") or any(character.isspace() for character in value):
        raise ValueError("expected an https:// or file:// URL")

    return value


# Restrict the terminal preset to the access levels Open WebUI supports.
def terminal_webui_access_value(value: str) -> str:
    if value not in ("admins", "users"):
        raise ValueError("expected admins or users")

    return value


# Restrict the backend to the GPU vendors the images support.
def gpu_backend_value(value: str) -> str:
    if value not in ("cuda", "rocm"):
        raise ValueError("expected cuda or rocm")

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


# Parse a comma-separated recipe list, rejecting unsafe names and duplicates.
def research_recipes_value(value: str) -> tuple[str, ...]:
    names = tuple(name.strip() for name in value.split(",") if name.strip())

    for name in names:
        if not RESEARCH_NAME.fullmatch(name):
            raise ValueError(f"invalid recipe name {name!r}: use lowercase letters, digits, dots and hyphens")

    if len(set(names)) != len(names):
        raise ValueError("a recipe is named twice")

    return names


# Allow blank to mean the service is not published.
def optional_port_value(value: str) -> int | None:
    return port_value(value) if value else None


# Normalize the tri-state service switch so comparisons stay case-insensitive.
def service_mode_value(value: str) -> str:
    if value.lower() not in SERVICE_MODES:
        raise ValueError("expected false, true or manual")

    return value.lower()


# Keep retries fast enough to recover and slow enough not to hammer a destination.
def retry_seconds_value(value: str) -> int:
    seconds = positive_int(value)
    if not 5 <= seconds <= 3600:
        raise ValueError("expected from 5 to 3600 seconds")

    return seconds


# The login network must not take addresses that the host's networks may use.
LOGIN_REFUSED_NETWORKS = tuple(map(ip_network, ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
                                                "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/3")))
LOGIN_HOST = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])?")


# Validate the browser-facing login address and drop any path or default port.
def login_url_value(value: str) -> str | None:
    """The address that browsers use for the login service, as scheme://host[:port] without a path."""
    if not value.strip():
        return None

    parts = urlsplit(value.strip())
    try:
        parts.port
    except ValueError as exc:
        raise ValueError("expected an http or https URL with a valid port") from exc

    # The certificate and OpenID issuer need a dotted DNS name, never an IP or local alias.
    host = (parts.hostname or "").lower()
    if (parts.scheme not in ("http", "https") or not LOGIN_HOST.fullmatch(host) or parts.username or parts.password
            or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("expected http://NAME:PORT or https://NAME with a DNS name that has a dot and no path, "
                         "such as http://login.localhost:3100 or https://login.example.org")

    return f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")


# Validate a dashboard's public address behind a TLS reverse proxy.
def public_url_value(value: str) -> str | None:
    """The https address that browsers use for a dashboard behind a reverse proxy, as https://host[:port]."""
    try:
        url = login_url_value(value)
    except ValueError:
        url = ""
    if url is not None and not url.startswith("https://"):
        raise ValueError("expected https://NAME with a DNS name that has a dot and no path, such as "
                         "https://openlit.example.org")

    return url


# Keep the login network outside the ranges of ordinary networks.
def login_subnet_value(value: str) -> str:
    try:
        network = ip_network(value.strip())
    except ValueError as exc:
        raise ValueError("expected an IPv4 network in CIDR notation, such as 198.18.0.0/24") from exc

    if network.version != 4 or network.prefixlen > 28:
        raise ValueError("expected an IPv4 network with at least 16 addresses, such as 198.18.0.0/24")
    if any(network.overlaps(refused) for refused in LOGIN_REFUSED_NETWORKS):
        raise ValueError("expected a network outside the private, loopback, link-local, shared and multicast "
                         "ranges, which the host may use; 198.18.0.0/15 is reserved for such uses")

    return str(network)


# The range that chat containers' bridges share.
def terminal_subnet_value(value: str) -> str:
    try:
        network = ip_network(value.strip())
    except ValueError as exc:
        raise ValueError("expected an IPv4 network in CIDR notation, such as 198.19.0.0/20") from exc

    if network.version != 4 or not 12 <= network.prefixlen <= 24:
        raise ValueError("expected an IPv4 network from /12 to /24, such as 198.19.0.0/20")

    return str(network)


# Require a real DNS name or localhost so the login certificate can be verified.
def login_tls_host_value(value: str) -> str:
    """The certificate host and the administrator's email domain, admin@TLS_HOST; blank for the deployment
    namespace below localhost, which loading fills in."""
    host = value.strip().lower()

    if host and host != "localhost" and (not LOGIN_HOST.fullmatch(host) or
                                host.endswith((".local", ".internal", ".localdomain"))):
        raise ValueError("expected <namespace>.localhost, localhost or a real DNS name with a dot, such as "
                         "loaf.localhost")

    return host


# Normalize an optional HTTP(S) URL, dropping a trailing slash for stable comparisons.
def optional_url_value(value: str) -> str | None:
    if not value:
        return None

    parts = urlsplit(value)
    try:
        parts.port
    except ValueError as exc:
        raise ValueError("expected an http or https URL with a valid port") from exc

    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment or any(character.isspace() for character in value)):
        raise ValueError("expected an http or https URL without credentials, query or fragment")

    return value.rstrip("/")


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
    """Every deployment setting, with its config.ini section, parser, default and Compose variable."""

    namespace_name: str = setting("launcher", namespace_value, "", key="namespace")
    models_file: Path | None = setting("launcher", optional_path_value, None)
    wait_timeout: int = setting("launcher", wait_timeout_value, DEFAULT_WAIT_TIMEOUT)
    # Whether Compose reads a .env file in the project directory, whose variables override settings.
    docker_env_enable: bool = setting("launcher", boolean_value, False)

    ollama_image: str = setting("images", image_value, "loaf-ollama-cuda13", env="LOAF_INI_OLLAMA_IMAGE")
    webui_image: str = setting("images", image_value, WEBUI_IMAGE, env="LOAF_INI_WEBUI_IMAGE")
    terminal_server_image: str = setting("images", image_value, OPEN_TERMINAL_IMAGE, env="LOAF_TERMINAL_BASE_IMAGE")

    context_length: int = setting("ollama", positive_int, 16384, env="LOAF_INI_CONTEXT_LENGTH")
    startup_timeout: int = setting("ollama", positive_int, 60, env="LOAF_INI_STARTUP_TIMEOUT")
    cuda_visible_devices: str = setting("ollama", str, "")
    gpu_backend: str = setting("ollama", gpu_backend_value, "cuda")
    gpu_platform: str = setting("ollama", gpu_platform_value, "auto")
    rocr_visible_devices: str = setting("ollama", str, "")
    rocdxg_dir: Path = setting("ollama", absolute_path_value, Path("/opt/rocm"), env="LOAF_ROCDXG_DIR")

    bind_address: str = setting("webui", address_value, "127.0.0.1", env="LOAF_WEBUI_BIND_ADDRESS")
    port: int = setting("webui", port_value, 3000, env="LOAF_WEBUI_PORT")
    auth: bool = setting("webui", boolean_value, True, env="LOAF_WEBUI_AUTH")
    api_keys_enable: bool = setting("webui", boolean_value, True, env="LOAF_WEBUI_API_KEYS_ENABLE")
    mcpo_tools: str = setting("webui", mcpo_tools_value, "all", env="LOAF_WEBUI_MCPO_TOOLS")
    subagents: bool = setting("webui", boolean_value, True, env="LOAF_WEBUI_SUBAGENTS")
    subagents_max_concurrent: int = setting("webui", positive_int, 2, env="LOAF_WEBUI_SUBAGENTS_MAX_CONCURRENT")
    subagents_background: bool = setting("webui", boolean_value, False, env="LOAF_WEBUI_SUBAGENTS_BACKGROUND")
    subagents_max_background: int = setting("webui", positive_int, 1, env="LOAF_WEBUI_SUBAGENTS_MAX_BACKGROUND")
    code_execution: bool = setting("webui", boolean_value, True, env="LOAF_WEBUI_CODE_EXECUTION")
    image_generation: bool = setting("webui", boolean_value, False, env="LOAF_WEBUI_IMAGE_GENERATION")
    image_prompt_generation: bool = setting("webui", boolean_value, True, env="LOAF_WEBUI_IMAGE_PROMPT_GENERATION")
    video_generation: bool = setting("webui", boolean_value, False, env="LOAF_WEBUI_VIDEO_GENERATION")
    video_timeout: int = setting("webui", positive_int, 900, env="LOAF_WEBUI_VIDEO_TIMEOUT")
    video_poll_interval: float = setting("webui", positive_float, 5.0, env="LOAF_WEBUI_VIDEO_POLL_INTERVAL")
    disable_startup_config_sync: bool = setting("webui", boolean_value, False,
                                                env="LOAF_WEBUI_DISABLE_STARTUP_CONFIG_SYNC")

    ollama_cloud: bool = setting("online", boolean_value, True)
    webui_downloads: bool = setting("online", boolean_value, True)

    backup_dir: Path = setting("transfer", path_value, Path("backup"))
    export_models: bool = setting("transfer", boolean_value, False)
    import_models: bool = setting("transfer", boolean_value, False)
    compression_level: int = setting("transfer", compression_value, DEFAULT_COMPRESSION_LEVEL)
    backup_version_min: int = setting("transfer", archive_version_value, ARCHIVE_VERSION)

    terminal_server_enabled: bool = setting("terminal_server", boolean_value, False)
    terminal_server_include_in_backup: bool = setting("terminal_server", boolean_value, True)
    terminal_server_secret_file: Path = setting("terminal_server", path_value, TERMINAL_SECRET)
    terminal_server_apt_source_file: Path | None = setting("terminal_server", apt_source_file_value, None)
    terminal_server_apt_repository_dir: Path | None = setting("terminal_server", optional_path_value, None)
    terminal_server_apt_keep_default_sources: bool = setting("terminal_server", boolean_value, False)
    terminal_server_network: str = setting("terminal_server", terminal_network_value, "local",
                                           env="LOAF_TERMINAL_NETWORK")
    # Open WebUI accounts that may use the preset terminal connection: admins, or users for every account.
    terminal_server_webui_access: str = setting("terminal_server", terminal_webui_access_value, "admins",
                                                env="LOAF_TERMINAL_WEBUI_ACCESS")
    terminal_server_tool_palette: str = setting("terminal_server", terminal_tool_palette_value, "standard",
                                                env="LOAF_TERMINAL_TOOL_PALETTE")
    terminal_server_cpus: int = setting("terminal_server", positive_int, 2, env="LOAF_TERMINAL_CPUS")
    terminal_server_memory_mib: int = setting("terminal_server", positive_int, 2048, env="LOAF_TERMINAL_MEMORY_MIB")
    terminal_server_max_workspaces: int = setting("terminal_server", positive_int, 45,
                                                  env="LOAF_TERMINAL_MAX_WORKSPACES")
    terminal_server_max_workspaces_per_account: int = setting("terminal_server", positive_int, 3,
                                                              env="LOAF_TERMINAL_MAX_WORKSPACES_PER_ACCOUNT")
    # One range for all chat containers; each container's own bridge takes eight addresses of it.
    terminal_server_subnet: str = setting("terminal_server", terminal_subnet_value, "198.19.0.0/20",
                                          env="LOAF_TERMINAL_SUBNET")
    # Whether model commands run as root in chat containers; otherwise as the account's user with sudo for APT.
    terminal_server_root: bool = setting("terminal_server", boolean_value, False, env="LOAF_TERMINAL_ROOT")
    terminal_server_idle_seconds: int = setting("terminal_server", positive_int, 900, env="LOAF_TERMINAL_IDLE_SECONDS")
    terminal_server_command_seconds: int = setting("terminal_server", positive_int, 900,
                                                   env="LOAF_TERMINAL_COMMAND_SECONDS")
    # Seconds a model's command may run before run_command returns without its result; 0 returns at once.
    terminal_server_command_wait_seconds: int = setting("terminal_server", command_wait_value, 120,
                                                        env="LOAF_TERMINAL_COMMAND_WAIT_SECONDS")
    terminal_server_volume_driver: str = setting("terminal_server", image_value, "local",
                                                 env="LOAF_TERMINAL_VOLUME_DRIVER")
    terminal_server_volume_options: str = setting("terminal_server", volume_options_value, "{}",
                                                  env="LOAF_TERMINAL_VOLUME_OPTIONS")

    mcpo_enabled: bool = setting("mcpo", boolean_value, False)
    mcpo_config_file: Path = setting("mcpo", mcpo_path_value, Path("mcpo.json"))
    mcpo_include_in_backup: bool = setting("mcpo", boolean_value, True)
    mcpo_npm_registry: str = setting("mcpo", npm_registry_value, NPM_REGISTRY)

    web_search_enabled: bool = setting("web_search", boolean_value, False, env="LOAF_WEB_SEARCH_ENABLE")
    web_search_include_in_backup: bool = setting("web_search", boolean_value, True)
    web_search_confirmation: bool = setting("web_search", boolean_value, True, env="LOAF_WEB_SEARCH_CONFIRMATION")
    web_search_image: str = setting("images", image_value, WEB_SEARCH_IMAGE, env="LOAF_WEB_SEARCH_BASE_IMAGE")
    web_search_language: str = setting("web_search", web_search_language_value, "all", env="LOAF_WEB_SEARCH_LANGUAGE")
    web_search_result_count: int = setting("web_search", web_search_result_count_value, 5,
                                           env="LOAF_WEB_SEARCH_RESULT_COUNT")

    # The optional vLLM backend serves one pinned checkpoint on one NVIDIA GPU.
    vllm_enabled: bool = setting("vllm", boolean_value, False, env="LOAF_VLLM_ENABLE")
    vllm_include_in_backup: bool = setting("vllm", boolean_value, True)
    vllm_image: str = setting("images", image_value, VLLM_IMAGE, env="LOAF_VLLM_BASE_IMAGE")
    # The models.ini entry with backend = vllm, set by the commands that download or serve it.
    vllm_model: VllmModel | None = None
    vllm_cuda_device: str = setting("vllm", cuda_device_value, "0", env="LOAF_VLLM_CUDA_DEVICE")
    vllm_allow_duplicate_base: bool = setting("vllm", boolean_value, False)
    vllm_gpu_memory_utilization: float = setting("vllm", gpu_share_value, 0.25,
                                                 env="LOAF_VLLM_GPU_MEMORY_UTILIZATION")
    vllm_max_model_len: int = setting("vllm", positive_int, 8192, env="LOAF_VLLM_MAX_MODEL_LEN")
    vllm_adapters: tuple[tuple[str, str, str], ...] = setting("vllm", vllm_adapters_value, ())
    vllm_max_loras: int = setting("vllm", positive_int, 2, env="LOAF_VLLM_MAX_LORAS")
    vllm_max_lora_rank: int = setting("vllm", vllm_rank_value, 16, env="LOAF_VLLM_MAX_LORA_RANK")
    vllm_max_cpu_loras: int = setting("vllm", positive_int, 4, env="LOAF_VLLM_MAX_CPU_LORAS")

    # [research] enabled is the master switch of research: false keeps Ollama's research hook passing runners
    # through, and the controller does not run. true starts the controller with the serving profile when
    # [research.controller] is true; manual starts it only with loaf run insight. Each [insight.<service>] section
    # decides its own service alone: false, true (it starts with the serving profile) or manual (loaf run insight).
    research_enabled: str = setting("research", service_mode_value, "false", env="LOAF_RESEARCH_ENABLE")
    research_secret_file: Path = setting("research", path_value, RESEARCH_SECRET)
    research_recipes: tuple[str, ...] = setting("research", research_recipes_value, ("stories15m-moe-shakespeare",))
    research_include_in_backup: bool = setting("research", boolean_value, True)

    research_controller_enabled: str = setting("research.controller", service_mode_value, "manual")
    research_controller_account_port: int | None = setting("research.controller", optional_port_value, None)
    research_controller_include_runs_in_backup: bool = setting("research.controller", boolean_value, False)

    # The OpenTelemetry Collector that forwards the controller's traces, the runners' metrics and Open WebUI's chat
    # traces to OpenLIT, with a bounded queue and bounded retries.
    insight_telemetry_enabled: str = setting("insight.telemetry", service_mode_value, "false")
    insight_telemetry_retry_seconds: int = setting("insight.telemetry", retry_seconds_value, 120,
                                                    env="LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS")

    insight_openlit_enabled: str = setting("insight.openlit", service_mode_value, "false")
    insight_openlit_port: int = setting("insight.openlit", port_value, 3300, env="LOAF_INSIGHT_OPENLIT_PORT")
    insight_openlit_bind_address: str = setting("insight.openlit", address_value, "127.0.0.1",
                                                 env="LOAF_INSIGHT_OPENLIT_BIND_ADDRESS")
    insight_openlit_url: str | None = setting("insight.openlit", public_url_value, None)
    insight_openlit_secret_file: Path = setting("insight.openlit", path_value, Path("config/insight-openlit.env"))
    insight_openlit_include_in_backup: bool = setting("insight.openlit", boolean_value, True)

    # Rauthy signs in Open WebUI, OpenLIT and the research account client.
    login_enabled: bool = setting("login", boolean_value, False)
    login_port: int = setting("login", port_value, 3100, env="LOAF_LOGIN_PORT")
    login_url: str | None = setting("login", login_url_value, None)
    login_bind_address: str = setting("login", address_value, "127.0.0.1", env="LOAF_LOGIN_BIND_ADDRESS")
    login_subnet: str = setting("login", login_subnet_value, "198.18.0.0/24", env="LOAF_LOGIN_SUBNET")
    # The certificate host and the domain of the administrator's email, admin@TLS_HOST. Blank in config.ini means
    # the deployment namespace plus .localhost, such as loaf.localhost or loaf-NAME.localhost; a real domain
    # belongs behind a TLS reverse proxy.
    login_tls_host: str = setting("login", login_tls_host_value, "loaf.localhost")
    # The address that browsers use for Open WebUI when it is not [webui] bind_address and port.
    login_webui_url: str | None = setting("login", optional_url_value, None)
    login_secret_file: Path = setting("login", path_value, Path("config/login.env"))
    login_include_in_backup: bool = setting("login", boolean_value, True)

    run_docker_tests: bool = setting("tests", boolean_value, False)
    run_gpu_tests: bool = setting("tests", boolean_value, False)
    run_cpu_tests: bool = setting("tests", boolean_value, False)
    run_catalog_tests: bool = setting("tests", boolean_value, False)
    run_terminal_server_tests: bool = setting("tests", boolean_value, False)
    run_mcpo_tests: bool = setting("tests", boolean_value, False)
    run_research_tests: bool = setting("tests", boolean_value, False)
    allow_legacy_terminal_bridge: bool = setting("tests", boolean_value, False)
    use_memory_tmp: bool = setting("tests", boolean_value, False)
    log_file: Path | None = setting("tests", optional_path_value, None)

    package_system_config_dir: Path = setting("package", package_directory, assets.SYSTEM_CONFIG_DIR)
    package_system_data_dir: Path = setting("package", package_directory, assets.SYSTEM_PROJECT_DIR)
    package_system_create_test_repository: bool = setting("package", boolean_value, False)
    package_code_signature_fail_allow: bool = setting("package", boolean_value, False)
    # integrity checks the installed files against their bundled manifest; authentication also requires the
    # manifest's public key to have the pinned SHA-256.
    package_code_signature: str = setting("package", code_signature_value, "integrity")
    package_code_signature_key_sha256: str = setting("package", key_sha256_value, "")
    package_code_signature_key_url: str = setting("package", key_url_value, SIGNING_KEY_URL)

    # Export the Compose variables, including derived online and banner values.
    def compose_variables(self) -> dict[str, str]:
        values = {}
        for field in dataclasses.fields(self):
            if variable := field.metadata.get("env"):
                value = getattr(self, field.name)
                values[variable] = str(value).lower() if isinstance(value, bool) else str(value)

        # The Ollama hook and dispatcher run for both true and manual; only false turns them off.
        values["LOAF_RESEARCH_ENABLE"] = "false" if self.research_enabled == "false" else "true"
        if self.research_controller_account_port is not None:
            values["LOAF_RESEARCH_ACCOUNT_PORT"] = str(self.research_controller_account_port)
        # Model pins for the container, approved names for the router and the connection Open WebUI keeps.
        values["LOAF_VLLM_ADAPTERS"] = json.dumps(self.vllm_adapters)
        if self.vllm_enabled and self.vllm_model:
            model = self.vllm_model
            source = (model.repository, model.revision, model.quantization, model.base_model, model.base_revision)
            values.update(zip(("LOAF_VLLM_MODEL", "LOAF_VLLM_REVISION", "LOAF_VLLM_QUANTIZATION",
                               "LOAF_VLLM_BASE_MODEL", "LOAF_VLLM_BASE_REVISION"), source))
            values["LOAF_VLLM_NAME"] = model.name
            values["LOAF_VLLM_TOOL_CALL_PARSER"] = model.tool_call_parser
            values["LOAF_VLLM_LOAD_QUANTIZATION"] = model.vllm_quantization
            values["LOAF_VLLM_NAMES"] = json.dumps([model.name, *(adapter[0] for adapter in self.vllm_adapters)])
            pins = (*source, model.name, sorted(self.vllm_adapters))
            values["LOAF_VLLM_DEPLOYMENT"] = sha256(json.dumps(pins).encode()).hexdigest()
        values["LOAF_WEBUI_VLLM_URL"] = "" if not self.vllm_enabled else \
            "http://inference-vllm:8090/v1" if self.login_enabled else "http://vllm:8000/v1"

        # The banner timestamp makes Open WebUI refresh the notice on each start.
        return {
            **values,
            "LOAF_ONLINE_NO_CLOUD": str(not self.ollama_cloud).lower(),
            "LOAF_ONLINE_OFFLINE_MODE": str(not self.webui_downloads).lower(),
            "LOAF_ONLINE_HF_HUB_OFFLINE": "0" if self.webui_downloads else "1",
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
    """The parser of each config.ini key by section, and the Settings field of each (section, key)."""
    sections, fields = {}, {}
    for field in dataclasses.fields(Settings):
        # Fields without a section have no config.ini key.
        if "section" not in field.metadata:
            continue
        section = field.metadata["section"]
        prefix = section.replace(".", "_") + "_" if section in PREFIXED_SECTIONS else ""
        if not field.name.startswith(prefix):
            raise AssertionError(f"Settings.{field.name} must start with {prefix}")
        key = field.metadata["key"] or field.name.removeprefix(prefix)
        sections.setdefault(section, {})[key] = field.metadata["parse"]
        fields[section, key] = field.name

    # system_config selects the system layer of files and is not a deployment setting.
    sections["launcher"]["system_config"] = system_config_value

    return sections, fields


SECTIONS, FIELD_NAMES = setting_tables()


# Settings whose key changed, with the key that replaces it in the same section.
RENAMED_SETTINGS = {("research.controller", "api_port"): "port", ("research.controller", "api_bind_address"): "bind_address"}
SECTION_LINE = re.compile(r"\s*\[(?P<name>[^]]+)\]\s*")
KEY_LINE = re.compile(r"(?P<comment>[#;]\s*)?(?P<key>[A-Za-z0-9_.-]+)\s*[=:]")


# Edit settings in place so comments and unrelated lines survive.
def edit_text(text: str, values: dict[tuple[str, str], str | None]) -> str:
    """Set settings in config.ini text by changing single lines; comments and all other lines stay.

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


# Merge layers in order and run the cross-setting checks that need the final values.
def load(*directories: Path, system: bool = False, namespace_name: str | None = None) -> Settings:
    """Apply settings from each directory in order, starting with the built-ins. namespace_name is a deployment
    selected on the command line instead of [launcher] namespace, for the default [login] tls_host."""
    values = {}
    for directory in dict.fromkeys(directories):
        if (system and directory == directories[-1]
                and values.get("terminal_server_secret_file", TERMINAL_SECRET) == TERMINAL_SECRET):
            values["terminal_server_secret_file"] = directory / TERMINAL_SECRET.name
        values.update(_read_values(directory / CONFIG_NAME))

    # system_config selects a layer and is not a deployment setting.
    values.pop("system_config", None)
    # A blank [login] tls_host is the deployment namespace below localhost.
    if not values.get("login_tls_host"):
        selected = values.get("namespace_name", "") if namespace_name is None else namespace_name
        values["login_tls_host"] = f"{namespace(selected)}.localhost"
    settings = Settings(**values)
    if settings.vllm_max_cpu_loras < settings.vllm_max_loras:
        raise ConfigError("[vllm] max_cpu_loras must be at least max_loras.")
    try:
        acceleration.check_image(settings.gpu_backend, settings.ollama_image)
    except acceleration.AccelerationError as exc:
        raise ConfigError(str(exc)) from exc

    # Login needs WebUI authentication, and its URL must agree with the published port and TLS host.
    if settings.research_controller_account_port is not None and (
            not settings.login_enabled or settings.research_enabled == "false"
            or settings.research_controller_enabled == "false"):
        raise ConfigError("[research.controller] account_port requires login, research and the research controller.")
    if settings.login_enabled and not settings.auth:
        raise ConfigError("[login] enabled = true signs in to Open WebUI through the login service, which needs "
                          "[webui] auth = true.")
    if settings.login_url and settings.login_url.startswith("http://"):
        url_port = urlsplit(settings.login_url).port or 80
        if url_port != settings.login_port:
            raise ConfigError(f"[login] url names port {url_port}, but [login] port is {settings.login_port}. "
                              "A plain http login service publishes [login] port; name the same port in both.")
    if settings.login_url and settings.login_url.startswith("https://"):
        url_host = urlsplit(settings.login_url).hostname
        if settings.login_tls_host != url_host:
            raise ConfigError(f"[login] tls_host must be {url_host}, the host of the https [login] url, so that "
                              "the applications can verify the login certificate.")

    return settings


# Resolve the default system configuration, with an environment override for tests.
def system_directory() -> Path | None:
    """The default system configuration. Tests use LOAF_SYSTEM_CONFIG_DIR to replace it."""
    configured = os.environ.get("LOAF_SYSTEM_CONFIG_DIR")
    if configured is None:
        return assets.system_directories()[0]

    return Path(configured) if configured else None


# Assemble the layer order and let only the project layer move or skip the system layer.
def layers(defaults: Path, local: Path) -> tuple[Path, ...]:
    """Return the packaged defaults, the system configuration and the project's configuration.

    Later directories override earlier ones. Only the project's file can move or skip the system layer.
    """
    system = system_directory()
    values = _read_values(local / CONFIG_NAME)

    if "system_config" in values:
        system = values["system_config"]
    if system is not None and "system_config" in _read_values(system / CONFIG_NAME):
        raise ConfigError(f"{system / CONFIG_NAME}: set [launcher] system_config only in a project's config.ini.")

    return tuple(dict.fromkeys(directory for directory in (defaults, system, local) if directory is not None))


# Read and validate the terminal key without exposing its contents in errors.
def read_terminal_secret(path: Path) -> bytes:
    if not path.is_file():
        raise FileNotFoundError(f"Terminal server key file is missing: {path}. Create it with 'loaf setup "
                                "terminal-server-key'. Run in a backup folder, that takes the backup's key.")
    # Read only enough to detect an overlong key file, without exposing its contents.
    with path.open("rb") as source:
        key = source.read(515)

    if not TERMINAL_KEY_PATTERN.fullmatch(key):
        raise ConfigError(f"Invalid terminal server key in {path}: expected 32–512 printable ASCII characters without spaces.")

    return key


# Resolve a configured secret path inside the deployment directory.
def terminal_secret_path(project: Path, configured: Path) -> Path:
    return assets.deployment_path(project, configured)


# Read and validate the research key with the same rules as the terminal key.
def read_research_secret(path: Path) -> bytes:
    if not path.is_file():
        raise FileNotFoundError(f"Research key file is missing: {path}. Create it with 'loaf setup research-key'.")
    with path.open("rb") as source:
        key = source.read(515)

    if not TERMINAL_KEY_PATTERN.fullmatch(key):
        raise ConfigError(f"Invalid research key in {path}: expected 32–512 printable ASCII characters without spaces.")

    return key


# Read one layer's INI values and convert each key with its declared parser.
def _read_values(path: Path) -> dict:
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

    values = {}

    for section in parser.sections():
        if section not in SECTIONS:
            raise ConfigError(f"{path}: unknown section [{section}].")
        for key, value in parser[section].items():
            try:
                convert = SECTIONS[section][key]
            except KeyError as exc:
                if renamed := RENAMED_SETTINGS.get((section, key)):
                    raise ConfigError(f"{path}: [{section}] {key} is now [{section}] {renamed}.") from exc
                raise ConfigError(f"{path}: unknown setting [{section}] {key}.") from exc

            # Values must stay single-line because the Compose files and banners embed them.
            try:
                if any(character in value for character in ("\n", "\x00")):
                    raise ValueError("expected a single line of text")
                values[FIELD_NAMES.get((section, key), key)] = convert(value)
            except ValueError as exc:
                raise ConfigError(f"{path}: [{section}] {key}: {exc}.") from exc

    return values
