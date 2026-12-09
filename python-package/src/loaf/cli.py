# cli.py - Cross-platform launcher behind the installed loaf command.
# Requires Python 3.10+ and Docker Compose; uses only the Python standard library.
# Keep planning separate from execution so dry runs and tests need no Docker daemon.
"""Local AI Ferry builds, runs and transfers local Ollama and Open WebUI deployments."""

from __future__ import annotations

import argparse
from configparser import ConfigParser, Error as INIError
from contextlib import nullcontext
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Callable, Iterator, Mapping, Sequence
import zlib

from . import acceleration, apt, assets, cleanup, completion, config, deployment, docs, insight, integrations, login, mcpo, readiness, research, resources, setup, statusline, testdeps, transfer, vllm, websearch
from .locks import AlreadyRunningError, PROJECT_LOCK, project_lock
from .progress import wait_status
from .selection import Selection


# --- Command names and model-list grammar ---
SERVICES = deployment.SERVICES
PROFILES = deployment.PROFILES
SERVING = deployment.SERVING
MODES = ("build", "upgrade", "download", "online", "offline", "status", "stop", "restart")
# The commands that run Compose; run selects a serving profile, the plan's mode.
COMPOSE_COMMANDS = ("build", "upgrade", "download", "run", "restart", "status", "stop")
TRANSFER_MODES = ("backup", "restore")
INSTALL_MODES = ("setup", "install")
# The checkout's release builder writes both package targets to dist/.
DIST_DIR = setup.RELEASE_DIR
PACKAGE_SCRIPT = Path("scripts/build-release.sh")
PACKAGE_TARGETS = ("binary", "debian")
DOWNLOAD_PARTS = ("models", "mcpo", "research", "vllm")
# Tags may be quantization names or complete GGUF filenames. This conservative
# grammar checks syntax locally; repository/tag availability is a separate check.
MODEL_PATTERN = re.compile(
    r"hf\.co/[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(?::[A-Za-z0-9][A-Za-z0-9._-]*)?"
)
DEFAULT_MODEL_SECTION = "models.default"
MODEL_KEYS = {"backend", "name", "model_gguf", "revision_gguf", "model_safetensors", "revision_safetensors",
              "tool_call_parser", "vllm_quantization"}
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}(?::[A-Za-z0-9][A-Za-z0-9._-]{0,127})?")
TESTS_DIR = Path("python-package/tests")
# Applies the WebUI start wrapper's settings sync to a running WebUI without starting a second server.
# It uses only functions that every loaf WebUI image has, so images restored from older backups work too.
WEBUI_SYNC = ('import os, runpy, sys; sys.path.insert(0, "/usr/local/lib/loaf"); import mcpo_connections; '
              'start = runpy.run_path("/usr/local/lib/loaf/start-webui.py"); '
              'mcpo_connections.environment(start["environment"](dict(os.environ)))')
# Omit APT source contents from command traces.
APT_SOURCE_TEXT = {"LOAF_TERMINAL_BUILD_APT_SOURCE", "LOAF_TERMINAL_BUILD_APT_REPOSITORY_SOURCE",
                   "LOAF_TERMINAL_APT_REPOSITORY_SOURCE"}
# Chat containers and builds with --with-apt-repos mount apt_repository_dir here.
APT_REPOSITORY = str(apt.REPOSITORY)
# A flat repository has its index at the root, a suite repository below dists/.
FLAT_APT_INDEXES = ("Release", "InRelease", *(f"Packages{suffix}" for suffix in ("", ".gz", ".xz", ".bz2", ".lz4", ".zst")))
TEST_RUNNER = """\
import sys

# Load the same launcher package and preserve discovery's import path.
sys.path.insert(0, sys.argv[1])
from loaf.testing import run
sys.path.pop(0)
sys.exit(run(sys.argv[2], verbose=int(sys.argv[3]), write_badges=sys.argv[4] == "1",
             runtime_dir=sys.argv[5], badges_dir=sys.argv[6], log_file=sys.argv[7]))
"""


# Raised when a model list cannot be read or has an invalid specifier.
class ModelFileError(ValueError):
    """A model list could not be read or contains an invalid specifier."""

# --- Input parsing and human-readable command output ---
# Render commands for the user's shell so they can be copied and rerun.
def display_command(arguments: Sequence[str]) -> str:
    """Render a copyable command for PowerShell on Windows or a POSIX shell."""
    if sys.platform == "win32":
        # PowerShell needs & before a quoted executable. Single quotes suppress
        # expansion; doubling an apostrophe preserves it inside a literal string.
        return "& " + " ".join("'" + argument.replace("'", "''") + "'" for argument in arguments)
    return shlex.join(arguments)


# A model source plus the optional Ollama name it is tagged as.
@dataclass(frozen=True)
class Model:
    source: str
    name: str = ""
    base_model: str = ""


def safetensors_repository(value: str) -> str:
    """Return the OWNER/REPO of a model_safetensors link."""
    if not value.startswith("hf.co/"):
        raise ValueError("expected hf.co/OWNER/REPO")
    return config.vllm_model_value(value.removeprefix("hf.co/"))


# Validate one entry with backend = vllm, whose downloads are pinned to full commits.
def vllm_model_entry(values: Mapping[str, str]) -> config.VllmModel:
    """Read a vLLM entry: model_gguf selects a GGUF file based on model_safetensors, which alone is served itself."""
    gguf = ("model_gguf", "revision_gguf") if {"model_gguf", "revision_gguf"} & set(values) else ()
    required = ("name", *gguf, "model_safetensors", "revision_safetensors")
    if missing := [key for key in required if key not in values]:
        raise ValueError(f"backend = vllm also needs {', '.join(missing)}")
    repository, _, quantization = values.get("model_gguf", "").removeprefix("hf.co/").partition(":")
    if gguf and not (quantization and MODEL_PATTERN.fullmatch(values["model_gguf"])):
        raise ValueError(f"invalid model_gguf {values['model_gguf']!r}. Use hf.co/owner/repository:quantization")

    parsed = {}
    for key, parse in (("name", lambda value: config.vllm_name_value(value.lower())), ("revision_gguf", config.vllm_revision_value),
                       ("model_safetensors", safetensors_repository),
                       ("revision_safetensors", config.vllm_revision_value)):
        if key in required:
            try:
                parsed[key] = parse(values[key])
            except ValueError as exc:
                raise ValueError(f"{key}: {exc}") from exc
    parser = values.get("tool_call_parser", "")
    if "tool_call_parser" in values and not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", parser):
        raise ValueError(f"tool_call_parser: expected the name of a vLLM tool parser such as hermes, not {parser!r}")
    quantize = values.get("vllm_quantization", "")
    if "vllm_quantization" in values and (quantize != "fp8" or gguf):
        raise ValueError("vllm_quantization: expected fp8, and no model_gguf or revision_gguf, because it applies to "
                         "safetensors weights")
    safetensors = parsed["model_safetensors"], parsed["revision_safetensors"]
    if not gguf:
        return config.VllmModel(parsed["name"], *safetensors, tool_call_parser=parser, vllm_quantization=quantize,
                                original_name=values["name"])
    return config.VllmModel(parsed["name"], config.vllm_model_value(repository), parsed["revision_gguf"],
                            quantization, *safetensors, tool_call_parser=parser, original_name=values["name"])


# Validate [models.<name>] sections and yield Ollama's and vLLM's entries in file order.
def ini_model_entries(path: Path, source: str) -> Iterator[tuple[str, Model | config.VllmModel]]:
    parser = ConfigParser(interpolation=None)
    try:
        parser.read_string(source, source=str(path))
    except INIError as exc:
        raise ModelFileError(f"Cannot parse model configuration {path}: {exc}") from exc
    if parser.defaults():
        raise ModelFileError(f"{path}: use [models.default] in place of [DEFAULT].")

    sections = parser.sections()
    for section in sections:
        prefix, _, name = section.partition(".")
        if prefix != "models" or not name.strip():
            raise ModelFileError(f"{path}: invalid section [{section}]. Use [models.<name>].")

    # [models.default] is the fallback set; named sections take precedence over it.
    # An entry for vLLM leaves the fallback set in place, because that set is Ollama's.
    named = any(section != DEFAULT_MODEL_SECTION and parser[section].get("backend", "ollama") == "ollama"
                for section in sections)
    for section in sections:
        values = parser[section]
        backend = values.get("backend", "ollama")
        if backend not in ("ollama", "vllm"):
            raise ModelFileError(f"{path}: [{section}] backend: expected ollama or vllm, not {backend!r}.")
        # Both backends accept the same keys, so that changing backend alone moves an entry.
        if unknown := sorted(set(values) - MODEL_KEYS):
            raise ModelFileError(f"{path}: [{section}] unknown key {', '.join(unknown)}. "
                                 f"Use {', '.join(sorted(MODEL_KEYS))}.")
        if backend == "vllm":
            try:
                yield f"[{section}]", vllm_model_entry(values)
            except ValueError as exc:
                raise ModelFileError(f"{path}: [{section}] {exc}.") from exc
            continue
        if section == DEFAULT_MODEL_SECTION and named:
            continue
        if "model_gguf" not in values:
            raise ModelFileError(f"{path}: [{section}] requires model_gguf, because Ollama serves GGUF models.")
        name = values.get("name", "")
        if "name" in values and not MODEL_NAME.fullmatch(name):
            raise ModelFileError(f"{path}: [{section}] invalid Ollama name {name!r}.")
        # Ollama downloads only model_gguf. The original model identifies shared bases and prepares a switch to vLLM.
        base = ""
        if "model_safetensors" in values:
            try:
                base = safetensors_repository(values["model_safetensors"])
            except ValueError as exc:
                raise ModelFileError(f"{path}: [{section}] model_safetensors: {exc}.") from exc
        for key in {"revision_gguf", "revision_safetensors"} & set(values):
            try:
                config.vllm_revision_value(values[key])
            except ValueError as exc:
                raise ModelFileError(f"{path}: [{section}] {key}: {exc}.") from exc
        yield f"[{section}]", Model(values["model_gguf"], name if not name or ':' in name else f"{name}:latest", base)


# Read the model INI and reject duplicates and malformed hf.co sources.
def read_models(path: Path) -> list[Model]:
    """Read Ollama's entries of the selected model INI in file order."""
    return read_model_file(path)[0]


# Read both backends' entries of the model INI.
def read_model_file(path: Path) -> tuple[list[Model], list[config.VllmModel]]:
    """Read the selected model INI: Ollama's entries and vLLM's, each in file order."""
    if path.suffix.lower() != ".ini":
        raise ModelFileError(f"{path}: use a model INI file with [models.<name>] sections.")
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ModelFileError(f"Cannot read model list {path}: {exc}") from exc

    models: dict[str, Model] = {}
    vllm_models = []
    for location, model in ini_model_entries(path, source):
        if isinstance(model, config.VllmModel):
            vllm_models.append(model)
            continue
        if not MODEL_PATTERN.fullmatch(model.source):
            raise ModelFileError(
                f"{path}:{location}: invalid model specifier {model.source!r}. "
                "Use hf.co/owner/repository[:quantization]."
            )
        key = (model.name or model.source).lower()
        # Reject one display name that points at two different sources.
        if key in models and models[key] != model:
            raise ModelFileError(f"{path}:{location}: duplicate model name {model.name or model.source!r}.")
        models[key] = model
    if not models:
        raise ModelFileError(f"{path}: no models selected; add an hf.co specifier.")

    return list(models.values()), vllm_models


# Prefer an explicit model file over the nearest configured layer.
def select_models_file(layers: Sequence[Path], override: Path | None, configured: Path | None) -> Path:
    """Use the highest configuration layer with the model INI, from the project down to the packaged list."""
    if override is not None:
        return override.absolute()
    return config.select_file(layers, configured or "models.ini")


# --- Pure workflow planning: immutable steps, no subprocesses or file writes ---
Step = deployment.Step

STOP_ALL = Step(PROFILES, ("stop",), "Stop all deployment services")
STOP_WITH_TERMINAL = Step((*PROFILES, deployment.TERMINAL_PROFILE), STOP_ALL.arguments, STOP_ALL.description)
STOP_DEPLOYMENT = Step((*STOP_WITH_TERMINAL.profiles, mcpo.PROFILE, insight.PROFILE), STOP_ALL.arguments,
                       STOP_ALL.description)
STOP_DOWNLOADER = Step(("download",), ("stop", *SERVICES["download"]), "Stop the model downloader")


# Build an ordered Compose plan without touching Docker or the filesystem.
def plan(
    mode: str, models: Sequence[Model] = (), *, wait_timeout: int = config.DEFAULT_WAIT_TIMEOUT,
    export_definitions: bool = False, import_definitions: bool = False,
    terminal_server: bool | None = None, remove_containers: bool = True, cpu: bool = False,
    serving: str | None = None, stop_terminal: bool = True, mcpo_server: bool | None = None,
    web_search: bool | None = None, recreate: bool = False, insight_server: bool | None = None,
    insight_start: Sequence[str] = (), insight_build: Sequence[str] = (), insight_off: Sequence[str] = (),
    login_server: bool | None = None, vllm_server: bool | None = None,
) -> list[Step]:
    """Return a deterministic plan; all validation happens before Docker runs.

    stop takes the serving profile to stop, or None for every profile, and restart the profile to stop and start
    again. stop_terminal decides whether the terminal server stops with a selected profile; the caller keeps it
    for the other running profile. insight_server tells whether loaf manages the insight profile: research is on or
    an insight service is enabled. Its services stop with a stopped or restarted serving profile; insight_start
    names those that start with a serving profile, the ones whose mode is true. insight_build names the image
    builders and insight_off the services whose settings have turned them off. login_server is [login] enabled: the
    login service starts and stops with the serving profiles, like the terminal server. vllm_server is [vllm]
    enabled: vLLM, and its inference router with the login service, serve with the serving profiles.
    """
    if mode not in MODES:
        raise ValueError(f"Unknown mode: {mode}")
    if wait_timeout < 0:
        raise ValueError("The wait timeout must be 0, for no limit, or a positive number of seconds.")
    if mode == "download" and not models:
        raise ValueError("Select at least one model for download or Modelfile export.")

    profiles = PROFILES if terminal_server is None else (*PROFILES, deployment.TERMINAL_PROFILE)
    if mcpo_server is not None:
        profiles += (mcpo.PROFILE,)
    if web_search is not None:
        profiles += (websearch.PROFILE,)
    if insight_server is not None:
        profiles += (insight.PROFILE,)
    if login_server is not None:
        profiles += (login.PROFILE,)
    if vllm_server is not None:
        profiles += (vllm.PROFILE,)
    vllm_services = (vllm.SERVICE, *((vllm.ROUTER,) if login_server else ()))

    # The first Compose command loads every selected profile, so an invalid configuration fails before any change.
    steps: list[Step] = []
    if mode in ("build", "upgrade"):
        # Only the services that own build definitions produce images.
        options = ("--pull",) if mode == "upgrade" else ()
        builders = (*SERVICES["download"], *SERVICES["offline"])
        if terminal_server:
            builders += (deployment.TERMINAL_SERVICE,)
        if mcpo_server:
            builders += (mcpo.SERVICE,)
        if web_search:
            builders += (websearch.SERVICE,)
        if insight_server:
            builders += tuple(insight_build)
        if login_server:
            builders += (login.SERVICE,)
        if vllm_server:
            builders += (vllm.SERVICE,)
        description = "Refresh base images and rebuild the local images" if options else "Build the local images"
        return steps + [Step(profiles, ("build", *options, *builders), description)]

    if mode == "stop" and serving is None:
        if remove_containers:
            steps.append(Step(profiles, ("down",), "Stop and remove all deployment services"))
        else:
            steps.append(Step(profiles, STOP_ALL.arguments, STOP_ALL.description))
        return steps
    if mode in ("stop", "restart") and serving not in SERVING:
        raise ValueError(f"Unknown serving profile: {serving}")

    if mode == "stop":
        services = (*SERVICES[serving], *((deployment.TERMINAL_SERVICE,) if terminal_server and stop_terminal else ()))
        if login_server:
            services += (login.INFERENCE_SERVICES[serving],)
        if mcpo_server is False or (mcpo_server and stop_terminal):
            services += (mcpo.SERVICE,)
        if web_search is False or (web_search and stop_terminal):
            services += (websearch.SERVICE,)
        if insight_server is False or (insight_server and stop_terminal):
            services += insight.ALL_SERVICES
        if login_server is False or (login_server and stop_terminal):
            services += (login.SERVICE,)
        if vllm_server is False or (vllm_server and stop_terminal):
            services += vllm_services
        # Compose down removes each container without the separate "Going to remove" list.
        if remove_containers:
            steps.append(Step(profiles, ("down", *services), f"Stop and remove the {serving} containers"))
        else:
            steps.append(Step(profiles, ("stop", *services), f"Stop {serving} serving"))
        return steps

    if mode == "status":
        return [Step(profiles, ("ps", "--all"), "List all deployment containers")]

    if mode == "restart":
        # Compose recreates the running containers and starts dependencies in one pass.
        terminal = terminal_server if stop_terminal else None
        return plan(serving, wait_timeout=wait_timeout, terminal_server=terminal, cpu=cpu,
                    mcpo_server=mcpo_server, web_search=web_search, recreate=True, insight_server=insight_server,
                    insight_start=insight_start, insight_off=insight_off, login_server=login_server,
                    vllm_server=vllm_server)

    profile = mode
    targets = ("ollama-offline",) if import_definitions else SERVICES[profile]
    others = tuple(service for name in PROFILES if name != profile for service in SERVICES[name])
    if login_server:
        others += tuple(service for name, service in login.INFERENCE_SERVICES.items()
                        if name != profile or import_definitions)
    start_terminal = terminal_server and profile in ("online", "offline") and not import_definitions
    if terminal_server is not None and not start_terminal:
        others += (deployment.TERMINAL_SERVICE,)
    start_mcpo = mcpo_server and profile in SERVING and not import_definitions
    if mcpo_server is not None and not start_mcpo:
        others += (mcpo.SERVICE,)
    start_web_search = web_search and profile in SERVING and not import_definitions
    if web_search is not None and not start_web_search:
        others += (websearch.SERVICE,)
    start_login = login_server and profile in SERVING and not import_definitions
    if login_server is not None and not start_login:
        others += (login.SERVICE,)
    start_vllm = vllm_server and profile in SERVING and not import_definitions
    if vllm_server is not None and not start_vllm:
        others += vllm_services
    # A restart replaces the runners that the controller's runs use, so the controller stops with it; a plain run
    # keeps it, and Compose recreates Ollama only when its settings changed.
    if insight_server is False or (insight_server and (recreate or profile not in SERVING or import_definitions)):
        others += insight.ALL_SERVICES
    elif insight_server:
        others += tuple(insight_off)
    # Stop other volume writers before handing the store to a different profile.
    # Expose only Ollama when a full restore requests Modelfile replay.
    stop = Step(profiles, ("stop",) if import_definitions else ("stop", *others),
                STOP_ALL.description if import_definitions else "Stop services from other profiles")
    # Without --wait-timeout, Compose waits for readiness without a limit. --remove-orphans removes the containers
    # of services that an earlier loaf version named differently, which would otherwise keep using their volumes.
    startup = ("up", "-d", "--no-build", "--pull", "never", "--remove-orphans",
               *(("--force-recreate",) if recreate else ()), "--wait",
               *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()))
    wait = f"wait up to {wait_timeout}s for readiness" if wait_timeout else "wait for readiness"
    backend = "Ollama on CPU" if cpu else "Ollama"
    description = {
        "download": "Start the model downloader",
        "online": f"Start {backend} and Open WebUI with internet access",
        "offline": f"Start offline {backend} and Open WebUI",
    }[profile]

    if import_definitions:
        description = f"Start offline {backend} and import saved Modelfiles"
    steps.append(stop)
    # One Compose invocation starts the serving services and optional dependencies in order.
    serving_profiles = (profile,)
    serving_targets = list(targets)
    if start_login:
        serving_profiles += (login.PROFILE,)
        serving_targets.append(login.SERVICE)
    if start_mcpo:
        serving_profiles += (mcpo.PROFILE,)
        serving_targets.append(mcpo.SERVICE)
    if start_web_search:
        serving_profiles += (websearch.PROFILE,)
        serving_targets.append(websearch.SERVICE)
    if start_vllm:
        serving_profiles += (vllm.PROFILE,)
        serving_targets.extend(vllm_services)
    if start_terminal:
        serving_profiles += (deployment.TERMINAL_PROFILE,)
        serving_targets.append(deployment.TERMINAL_SERVICE)
    if insight_server and insight_start and profile in SERVING and not import_definitions:
        serving_profiles += (insight.PROFILE,)
        serving_targets.extend(insight_start)
    steps.append(Step(serving_profiles, startup + tuple(serving_targets), f"{description} and {wait}"))

    if profile in SERVING and not import_definitions:
        # Compose keeps an unchanged running WebUI, so its startup sync would not run; apply it to the live
        # database, which Open WebUI reads on each request.
        webui = SERVICES[profile][-1]
        steps.append(Step((profile,), ("exec", "-T", webui, "python3", "-c", WEBUI_SYNC),
                          "Apply the loaf settings and connection keys to the running Open WebUI"))

    if mode == "download":
        exec_args = ("exec", "-T", *targets)
        pulled = set()
        # A display name replaces the long source name unless another entry selects the source unnamed.
        renamed = {model.source for model in models if model.name} - {model.source for model in models if not model.name}
        for model in models:
            if not export_definitions and model.source not in pulled:
                steps.append(Step((profile,), (*exec_args, "ollama", "pull", model.source), f"Download {model.source}"))
                pulled.add(model.source)
            # Download already gave a renamed source its display name; its long name is gone.
            if model.name and not (export_definitions and model.source in renamed):
                steps.append(Step(
                    (profile,), (*exec_args, "ollama", "cp", model.source, model.name),
                    f"Tag {model.source} as {model.name}",
                ))
            if export_definitions:
                name = model.name or model.source
                steps.append(Step((profile,), (*exec_args, "export-modelfiles", name), f"Export the Modelfile for {name}"))
        if not export_definitions:
            for source in dict.fromkeys(model.source for model in models if model.source in renamed):
                steps.append(Step((profile,), (*exec_args, "ollama", "rm", source),
                                  f"Remove the long name {source}; its display name keeps the model"))

    return steps


# --- Compose invocation and execution ---
# Compose actions whose output is what the user asked for.
OUTPUT_ACTIONS = ("config", "ps", "logs")


# Builds one Compose invocation; arguments are never passed through a shell.
class Compose:
    """An explicit Compose project; argument lists never pass through a shell."""

    # Freeze the project, files, settings and logging context for later steps.
    def __init__(
        self,
        project_dir: Path | None = None,
        *,
        files: Sequence[Path] | None = None,
        project_name: str | None = None,
        namespace: str = config.DEPLOYMENT,
        settings: config.Settings | None = None,
        verbose: int = 0,
        build_apt_sources: bool = False,
        log_name: str = "compose",
    ) -> None:
        # Resolve cwd when called, not when the package is imported or installed.
        self.project_dir = (project_dir or Path.cwd()).resolve()
        # Tests inject a generated Compose file and a unique project name while
        # production keeps stable resource names regardless of the caller's cwd.
        self.files = tuple(p.resolve() for p in (files or (assets.DATA_DIR / "compose.yml",)))
        self.namespace = namespace
        self.project_name = project_name or namespace
        # Steps that change services show one status line each and log Compose's output.
        self.status = statusline.Steps(setup.data_path(self.project_dir, Path(f"dist/logs/{log_name}.log")),
                                       verbose=verbose > 0)
        self.settings = settings or config.Settings()
        self.verbose = verbose
        # loaf build --with-apt-repos: the [terminal_server] APT settings also serve the terminal image's build.
        self.build_apt_sources = build_apt_sources
        self.mcpo_generation = ""
        self.inference_models: tuple[str, ...] = ()

    # Assemble the Compose command line for a planned step and its profiles.
    def command(self, step: Step) -> list[str]:
        command = [
            "docker", "compose", "--project-directory", str(self.project_dir),
            "--project-name", self.project_name,
        ]
        if not self.settings.docker_env_enable:
            # An empty env file replaces the project's .env, whose variables would override the settings.
            command += ["--env-file", os.devnull]

        files = self.files + login.compose_files(self.settings)
        # Mount the WebUI overlays for services that the settings enable.
        if self.settings.terminal_server_enabled:
            # Open WebUI receives the bearer key to preset its terminal connection.
            files += (assets.DATA_DIR / "compose.terminal-webui.yml",)
        if self.settings.mcpo_enabled:
            files += (assets.DATA_DIR / "compose.mcpo-webui.yml",)
        files += research.compose_files(self.settings)
        files += insight.compose_files(self.settings)
        if self.starts_terminal(step):
            if self.settings.terminal_server_apt_source_file is not None:
                files += (assets.DATA_DIR / "compose.terminal-apt-source.yml",)
            if self.settings.terminal_server_apt_repository_dir is not None:
                files += (assets.DATA_DIR / "compose.terminal-apt-repository.yml",)

        for path in files:
            command += ["--file", str(path)]
        for profile in step.profiles:
            command += ["--profile", profile]
        # Steps also name services explicitly: enabling a profile alone must not
        # accidentally start another service during a mode transition.

        return command + list(step.arguments)

    # Map settings into the environment Compose and its containers receive.
    def variables(self, step: Step | None = None) -> dict[str, str]:
        variables = {"LOAF_NAMESPACE": config.namespace_name(self.namespace), **self.settings.compose_variables()}
        if self.settings.mcpo_enabled:
            variables["LOAF_MCPO_GENERATION"] = self.mcpo_generation

        compose_dir = self.files[0].parent
        if compose_dir != self.project_dir:
            # Relative build contexts start at the project directory; point them to the deployment files.
            variables["LOAF_DOCKER_DIR"] = str(compose_dir / "docker")
        if self.settings.cuda_visible_devices and "CUDA_VISIBLE_DEVICES" not in os.environ:
            variables["CUDA_VISIBLE_DEVICES"] = self.settings.cuda_visible_devices
        # An empty visibility variable hides every GPU, so it is passed only when configured.
        if self.settings.rocr_visible_devices and "ROCR_VISIBLE_DEVICES" not in os.environ:
            variables["ROCR_VISIBLE_DEVICES"] = self.settings.rocr_visible_devices
        if self.settings.terminal_server_enabled:
            variables["LOAF_TERMINAL_SECRET_FILE"] = str(self.terminal_secret_file())
        if research.active(self.settings):
            variables["LOAF_RESEARCH_SECRET_FILE"] = str(self.research_secret_file())
        variables.update(insight.compose_variables(self.settings, self.project_dir))
        variables.update(login.compose_variables(self.settings, self.project_dir, self.namespace))
        if self.settings.login_enabled:
            variables["LOAF_INFERENCE_MODELS"] = json.dumps(self.inference_models, separators=(",", ":"))
        elif self.settings.vllm_enabled:
            variables["LOAF_WEBUI_OLLAMA_CATALOGUE"] = json.dumps(self.inference_models, separators=(",", ":"))
        if step is not None and deployment.TERMINAL_SERVICE in step.arguments:
            variables.update(self.terminal_apt_variables(step))

        return variables

    # Choose build-time or serve-time APT variables for the terminal service.
    def terminal_apt_variables(self, step: Step) -> dict[str, str]:
        """The [terminal_server] APT settings for a step: every start of the terminal server applies them, so a
        changed setting takes effect with loaf restart or loaf run. A build uses them only with --with-apt-repos."""
        keep_defaults = str(self.settings.terminal_server_apt_keep_default_sources).lower()

        if step.arguments[0] == "build":
            if not self.build_apt_sources:
                return {}

            source, repository = self.terminal_apt_inputs(serving=False)
            variables = {"LOAF_TERMINAL_BUILD_APT_KEEP_DEFAULT_SOURCES": keep_defaults}
            if source is not None:
                variables.update(LOAF_TERMINAL_BUILD_APT_SOURCE=source.text,
                                 LOAF_TERMINAL_BUILD_APT_SOURCE_FORMAT=source.suffix[1:],
                                 LOAF_TERMINAL_BUILD_APT_SOURCE_HASH=sha256(source.text.encode()).hexdigest())
            if repository is not None:
                text = self.repository_source(repository, source)
                variables.update(LOAF_TERMINAL_BUILD_APT_REPOSITORY_DIR=str(repository),
                                 LOAF_TERMINAL_BUILD_APT_REPOSITORY_SOURCE=text,
                                 LOAF_TERMINAL_BUILD_APT_REPOSITORY_SOURCE_HASH=sha256(text.encode()).hexdigest())

            return variables
        if not self.starts_terminal(step):
            return {}

        source, repository = self.terminal_apt_inputs(serving=True)
        variables = {"LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES": keep_defaults, "LOAF_TERMINAL_APT_REPOSITORY_DIR": ""}
        if source is not None:
            variables.update(LOAF_TERMINAL_APT_SOURCE_FILE=str(source.path),
                             LOAF_TERMINAL_APT_SOURCE_FORMAT=source.suffix[1:],
                             LOAF_TERMINAL_APT_SOURCE_HASH=sha256(source.text.encode()).hexdigest())
        if repository is not None:
            text = self.repository_source(repository, source)
            variables.update(LOAF_TERMINAL_APT_REPOSITORY_DIR=str(repository),
                             LOAF_TERMINAL_APT_REPOSITORY_FILE=str(self.terminal_repository_file()),
                             LOAF_TERMINAL_APT_REPOSITORY_SOURCE=text,
                             LOAF_TERMINAL_APT_REPOSITORY_HASH=sha256(text.encode()).hexdigest())

        return variables

    # Resolve a step's variables and write any generated files it needs first.
    def prepare_step(self, step: Step) -> dict[str, str]:
        variables = self.variables(step)

        if self.settings.login_enabled and step.arguments[:1] == ("up",):
            # The login service and its applications read the files that [login] secret_file and the settings give.
            login.write_runtime(self.settings, self.project_dir, self.namespace)

        # Replace the APT list atomically so a failed write never leaves a partial file.
        if "LOAF_TERMINAL_APT_REPOSITORY_FILE" in variables:
            target = Path(variables["LOAF_TERMINAL_APT_REPOSITORY_FILE"])
            data = variables.pop("LOAF_TERMINAL_APT_REPOSITORY_SOURCE").encode()
            if not target.exists() or target.read_bytes() != data:
                target.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=target.parent, prefix=".loaf-repository-", delete=False) as pending:
                    temporary = Path(pending.name)
                    try:
                        pending.write(data)
                        os.fchmod(pending.fileno(), 0o644)
                        pending.close()
                        temporary.replace(target)
                    finally:
                        temporary.unlink(missing_ok=True)

        return variables

    # Cache path for the generated APT list; reject symlinks and directories.
    def terminal_repository_file(self) -> Path:
        cache = setup.cache_directory(self.project_dir, setup.INSTALL_CACHE)
        target = cache / f".{self.namespace}-terminal-apt.list"
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise OSError(f"{target} must be a regular file.")

        return target

    # Path of the research dispatcher key, resolved against the project.
    def research_secret_file(self) -> Path:
        return config.terminal_secret_path(self.project_dir, self.settings.research_secret_file)


    # Path of the terminal server key, resolved against the project.
    def terminal_secret_file(self) -> Path:
        return config.terminal_secret_path(self.project_dir, self.settings.terminal_server_secret_file)

    # Resolve a configured APT path relative to the deployment files.
    def terminal_apt_path(self, configured: Path) -> Path:
        return assets.deployment_path(self.project_dir, configured)

    # True only for steps that start the terminal service.
    def starts_terminal(self, step: Step) -> bool:
        return (self.settings.terminal_server_enabled and step.arguments[0] == "up"
                and deployment.TERMINAL_SERVICE in step.arguments)

    # Load the configured APT source file, failing early when it is missing.
    def terminal_apt_source(self) -> apt.Source | None:
        configured = self.settings.terminal_server_apt_source_file
        if configured is None:
            return None

        source = self.terminal_apt_path(configured)
        if not source.is_file():
            raise FileNotFoundError(f"Terminal server APT source file is missing: {source}")
        return apt.read_source(source, configured.suffix)

    # Read source and repository settings; check network only when serving.
    def terminal_apt_inputs(self, *, serving: bool) -> tuple[apt.Source | None, Path | None]:
        source = self.terminal_apt_source()
        repository = self.terminal_apt_repository_dir()
        if serving and source is not None:
            source.check_network(self.settings.terminal_server_network, repository=repository is not None)
        return source, repository

    # Render deb lines for a flat index or each signed suite under dists/.
    def repository_source(self, repository: Path, source: apt.Source | None = None) -> str:
        """The APT source for apt_repository_dir: its flat index and each suite below dists/.

        A repository without a signature is marked trusted. A configured binary entry covers its suite and components.
        """
        if source is None:
            source = self.terminal_apt_source()

        entries = [(repository, "./", [])] if any((repository / name).exists() for name in FLAT_APT_INDEXES) else []
        dists = repository / "dists"
        for suite in sorted(dists.iterdir()) if dists.is_dir() else ():
            release = next((suite / name for name in ("InRelease", "Release") if (suite / name).is_file()), None)
            if suite.is_symlink() or release is None or not re.fullmatch(r"[A-Za-z0-9._-]+", suite.name):
                continue
            components = next((line.split(":", 1)[1].split() for line in
                               release.read_text(encoding="utf-8", errors="replace").splitlines()
                               if line.startswith("Components:")), [])
            if components:
                entries.append((suite, suite.name, components))

        if not entries:
            raise FileNotFoundError("Terminal server APT repository directory has no APT index (Packages or Release "
                                    f"at the root, or a suite below dists/ whose Release names its Components): {repository}")
        # Emit only the suites and components the configured source does not cover.

        lines = []
        for directory, suite, components in entries:
            needed = [component for component in components or [""] if source is None or not source.covers(suite, component)]
            if not needed:
                continue
            signed = (directory / "InRelease").is_file() or (directory / "Release.gpg").is_file()
            options = "" if signed else "[trusted=yes] "
            lines.append(f"deb {options}file:{APT_REPOSITORY} {suite} {' '.join(needed)}".rstrip() + "\n")
        generated = "".join(lines)
        if generated and source is not None:
            apt.check_combination(source, generated)

        return generated or "# apt_source_file names this repository.\n"

    # Validate the configured repository directory and that it has an index.
    def terminal_apt_repository_dir(self) -> Path | None:
        configured = self.settings.terminal_server_apt_repository_dir
        if configured is None:
            return None

        directory = self.terminal_apt_path(configured)
        if not directory.is_dir():
            raise FileNotFoundError(f"Terminal server APT repository directory is missing: {directory}")
        if not any((directory / name).exists() for name in ("dists", *FLAT_APT_INDEXES)):
            raise FileNotFoundError(
                f"Terminal server APT repository directory has no APT index (Packages, Release or dists/): {directory}")

        return directory

    # Overlay generated variables on the caller's environment.
    def environment(self, variables: dict[str, str]) -> dict[str, str]:
        return {**os.environ, **variables}

    # Print a reproducible trace while hiding APT source contents.
    def trace(self, step: Step, variables: dict[str, str] | None = None) -> None:
        defaults = config.Settings().compose_variables()
        assignments = []
        values = self.variables(step) if variables is None else variables

        if "LOAF_TERMINAL_BUILD_APT_SOURCE" in values:
            print(f"Terminal APT source file {self.settings.terminal_server_apt_source_file}", flush=True)
        for name, value in values.items():
            if name in APT_SOURCE_TEXT:
                continue
            if value == defaults.get(name) and name not in os.environ:
                continue
            if sys.platform == "win32":
                escaped = value.replace("'", "''")
                assignments.append(f"$env:{name} = '{escaped}';")
            else:
                assignments.append(f"{name}={shlex.quote(value)}")

        print("+ " + " ".join([*assignments, display_command(self.command(step))]), flush=True)

    # Show a traced command or just the step description at normal verbosity.
    def preview(self, step: Step) -> None:
        if self.verbose >= 2:
            self.trace(step)
        else:
            print(f"  {step.description}")

    # Run one step, using a status line only when its output is not the product.
    def execute(self, step: Step, *, indent: str = "") -> None:
        """Run a step. One that changes services shows a status line; its output is the product otherwise."""
        action = step.arguments[0]
        variables = self.prepare_step(step)
        if self.verbose >= 2:
            self.trace(step, variables)
        env = self.environment(variables)
        wait = action == "up" and "--wait" in step.arguments

        # Keep the wait indicator alive while Compose waits for readiness.
        # Without an input, Compose answers its own questions with no, above all whether to recreate a volume and lose
        # its data. Its output goes to the log, where nobody would see the question.
        def work() -> None:
            with (wait_status("Waiting for services to become healthy") if wait else nullcontext()):
                subprocess.run(self.command(step), cwd=self.project_dir, check=True, shell=False, env=env,
                               stdin=subprocess.DEVNULL)

        # Image builds and model downloads report their progress behind [working].
        progress = action == "build" or step.arguments[-3:-1] == ("ollama", "pull")
        try:
            if step.description and action not in OUTPUT_ACTIONS:
                self.status.run(f"{indent}{step.description}", work, show_progress=progress)
            else:
                work()
        except subprocess.CalledProcessError:
            if action != "config":
                note_docker_access(env, self.project_dir)
            raise


# Preview or run the steps, holding the project lock for the whole sequence.
def execute_plan(
    compose: Compose, steps: Sequence[Step], *, lock_path: Path | None, dry_run: bool = False
) -> None:
    """Run or preview the steps. Without lock_path, the caller holds the project lock."""
    if dry_run:
        # No lock creation or Docker probing: preview works on an unprepared host.
        if steps and compose.verbose < 2:
            print(f"Plan for {compose.project_dir} ({compose.project_name})")
        for step in steps:
            compose.preview(step)

        return
    # Hold one lock across the whole transition. check=True stops the sequence at
    # its first failure; successful downloads/exports remain available to retry.
    with nullcontext() if lock_path is None else project_lock(lock_path):
        for step in steps:
            compose.execute(step)


# Raised when Docker cannot report the deployment's running containers.
class DockerQueryError(RuntimeError):
    """Docker could not report the deployment's running containers."""


DOCKER_ACCESS_HINT = "Check 'docker version' and see docs/debian.md for Docker access."


# Probe Docker access after a failure without swallowing Compose's output.
def note_docker_access(environment: dict[str, str], project: Path) -> None:
    """Check access after a failure while keeping Compose output live."""
    try:
        result = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], cwd=project,
                                env=environment, capture_output=True, check=False, timeout=5)
        if result.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        pass

    print(DOCKER_ACCESS_HINT, file=sys.stderr)


# compose.cpu.yml sets this in the Ollama services, which tells containers that serve on CPU apart.
CPU_ENVIRONMENT = "NVIDIA_VISIBLE_DEVICES=void"


# Snapshot of running serving profiles and whether Ollama uses CPU.
@dataclass(frozen=True)
class ServingState:
    """The serving profiles with running containers, and whether a running Ollama service serves on CPU."""
    profiles: tuple[str, ...]
    cpu: bool


# Run a read-only Docker query and surface its last error line.
def docker_query(command: list[str], environment: dict[str, str], cwd: Path | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True, check=False)
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise DockerQueryError(lines[-1] if lines else f"{display_command(command[:3])} failed (exit {result.returncode}).")

    return result.stdout


# Combine service state and inspect output into one consistent snapshot.
def serving_state(compose: Compose) -> ServingState:
    """Ask Docker which serving profiles run and whether Ollama serves on CPU; raise DockerQueryError if it cannot."""
    step = Step(SERVING, ("ps", "--status", "running", "--format", "{{.Service}} {{.ID}}"))
    environment = compose.environment(compose.variables(step))

    try:
        # Map service names to container IDs for the single inspect call below.
        running = dict(line.split(maxsplit=1) for line in
                       docker_query(compose.command(step), environment, compose.project_dir).splitlines() if line.strip())
        backends = [running[service] for profile in SERVING for service in SERVICES[profile][:1] if service in running]
        cpu = bool(backends) and any(
            CPU_ENVIRONMENT in json.loads(line) for line in docker_query(
                ["docker", "inspect", "--format", "{{json .Config.Env}}", *backends], environment).splitlines()
            if line.strip())
    except (OSError, ValueError, DockerQueryError) as exc:
        detail = str(exc).rstrip()
        detail += "" if detail.endswith((".", "?", "!")) else "."
        raise DockerQueryError(f"Docker could not report which services of {compose.project_name} run: {detail} "
                               f"{DOCKER_ACCESS_HINT}") from exc

    return ServingState(tuple(profile for profile in SERVING if any(service in running for service in SERVICES[profile])),
                        cpu)


# Commands that leave no files in the project.
READ_ONLY_COMMANDS = ("status", "integration", "secrets")


# Find the owning UID when root runs inside another user's folder.
def foreign_owner(project: Path) -> int | None:
    """The user who owns the project, or the folder that will hold it, when root runs in another user's folder."""
    if os.name != "posix" or os.geteuid() != 0:
        return None

    folder = next(path for path in (project, *project.parents) if path.exists())
    return folder.stat().st_uid or None


# Print each note under its title, followed by the setting that causes it.
def print_notes(notes: Sequence[tuple[str, str]]) -> None:
    """Print notes as a list: each one short, with the setting that causes it on the line below."""
    if not notes:
        return

    print("Notes:", flush=True)
    for text, setting in notes:
        print(f"  - {text}" + (f"\n    {setting}" if setting else ""), flush=True)


# Print services and addresses in columns sized to the longest name.
def print_ready(title: str, entries: Sequence[tuple[str, str]]) -> None:
    """Print a title and the ready services with their addresses in aligned columns."""
    print(f"{title}:", flush=True)
    width = max((len(name) for name, _ in entries), default=0)
    for name, address in entries:
        print(f"  {name:<{width}}  {address}".rstrip(), flush=True)


# Warn when chat containers are allowed to run commands as root.
def root_terminal_notes(settings: config.Settings) -> list[tuple[str, str]]:
    if settings.terminal_server_enabled and settings.terminal_server_root:
        return [("Models run chat container commands as root.", "[terminal_server] root = true")]

    return []


# Collect the exposure and access reminders that this serving mode opens.
def serving_notes(settings: config.Settings, mode: str) -> list[tuple[str, str]]:
    """The ways out of this host that serving opens, also when Open WebUI serves on this host only."""
    if mode not in ("run", "restart"):
        return []

    notes = []
    network = settings.terminal_server_network
    if settings.terminal_server_enabled and network == "host":
        notes.append((f"Chat containers reach Docker host services at {apt.HOST}.", "[terminal_server] network = host"))
    elif settings.terminal_server_enabled and network == "local":
        notes.append(("Chat containers reach every address this host reaches.", "[terminal_server] network = local"))
    if settings.web_search_enabled:
        notes.append(("SearXNG sends search queries to third-party search engines.", "[web_search] enabled = true"))
    notes += root_terminal_notes(settings)
    if settings.login_enabled and login.behind_proxy(settings):
        notes.append((f"A reverse proxy must serve {login.url(settings)} from "
                      f"http://{settings.login_bind_address}:{settings.login_port}.", "[login] url"))
    if not settings.auth:
        notes.append((f"Everyone who reaches {settings.webui_url()} is Open WebUI's administrator.",
                      "[webui] auth = false"))

    return notes


# Follow logs for the relevant profiles without holding the project lock.
def follow_logs(compose: Compose, mode: str, *, dry_run: bool, import_definitions: bool = False) -> None:
    profiles, targets = PROFILES, ()
    if mode in SERVICES:
        profiles = (mode,)
        targets = ("ollama-offline",) if import_definitions else SERVICES[mode]
    if compose.settings.terminal_server_enabled and not import_definitions and mode != "download":
        profiles += (deployment.TERMINAL_PROFILE,)
        if mode in ("online", "offline"):
            targets += (deployment.TERMINAL_SERVICE,)
    if compose.settings.mcpo_enabled and not import_definitions and mode != "download":
        profiles += (mcpo.PROFILE,)
        if mode in SERVING:
            targets += (mcpo.SERVICE,)
    if compose.settings.web_search_enabled and not import_definitions and mode != "download":
        profiles += (websearch.PROFILE,)
        if mode in SERVING:
            targets += (websearch.SERVICE,)
    if compose.settings.login_enabled and not import_definitions and mode != "download":
        profiles += (login.PROFILE,)
        if mode in SERVING:
            targets += (login.SERVICE,)
    if compose.settings.vllm_enabled and not import_definitions and mode != "download":
        profiles += (vllm.PROFILE,)
        if mode in SERVING:
            targets += vllm.services(compose.settings)

    step = Step(profiles, ("logs", "--follow", "--tail", "0", *targets), "Follow live Compose logs")
    # Following output does not change services. Give up the project lock first
    # so another command or systemd's ExecStop can stop the deployment.

    if dry_run:
        compose.preview(step)
    else:
        compose.execute(step)


# --- Command help and argument parsing ---
# Help text for one command or subcommand.
@dataclass(frozen=True)
class CommandHelp:
    summary: str
    options: tuple[str, ...] = ()
    notes: str = ""


GLOBAL_OPTIONS = ("--help", "--project-dir", "--system", "--verbose", "--allow-root")
PROJECTLESS_COMMANDS = ("version", "docs", "completion")
DEPLOYMENT_OPTIONS = ("--config-dir", "--namespace", "--dry-run")
COMPOSE_OPTIONS = (*DEPLOYMENT_OPTIONS, "--attach")
START_OPTIONS = (*COMPOSE_OPTIONS, "--wait-timeout")
DOWNLOAD_MODEL_OPTIONS = ("--attach", "--wait-timeout", "--models-file")
TRANSFER_OPTIONS = (*DEPLOYMENT_OPTIONS, "--backup-dir", "--archive")
SETUP_OPTIONS = ("--config-dir", "--dry-run", "--archive", "--force", "--repository-dir")
# Setup parts in the order they run.
SETUP_PARTS = ("docker", "toolkit", "venv", "wheels", "editable", "test-packages", "config", "docs",
               "terminal-server-key", "research-key", "insight-key", "login-key", "apt-repository", "signature-key")
# The parts that apply to each installation. all, the default, selects every one of them.
INSTALLATION_PARTS = {
    "checkout": ("docker", "toolkit", "venv", "wheels", "editable", "test-packages", "config", "terminal-server-key",
                 "research-key", "insight-key", "login-key", "apt-repository"),
    "standalone": ("docker", "toolkit", "test-packages", "config", "docs", "terminal-server-key", "research-key",
                   "insight-key", "login-key", "apt-repository"),
    "system": ("docker", "toolkit", "venv", "test-packages", "terminal-server-key", "research-key", "insight-key",
               "login-key", "apt-repository"),
}
INSTALLATION_NAMES = {"checkout": "a source checkout", "standalone": "a standalone or wheel deployment",
                      "system": "the Debian system deployment"}
# Signed installations pin their release key only when the part is named, because it downloads the key.
NAMED_PARTS = {"checkout": (), "standalone": ("signature-key",), "system": ("config", "docs", "signature-key")}
# Parts that changed their names, with the new name.
RENAMED_PARTS = {"docker-deps": "docker", "create-file-repository": "apt-repository", "tests": "test-packages"}
# What each setup part does, as its status line names it.
SETUP_DESCRIPTIONS = {
    "docker": "Cache and install Docker",
    "toolkit": "Cache and install the NVIDIA toolkit",
    "venv": "Create the virtualenv",
    "wheels": "Cache the launcher wheels",
    "editable": "Install the editable launcher",
    "test-packages": "Install the test packages",
    "config": "Create the settings",
    "docs": "Write the guides",
    "terminal-server-key": "Create the terminal server key",
    "research-key": "Create the research key",
    "insight-key": "Create the insight secrets",
    "login-key": "Create the login secrets",
    "apt-repository": "Build the test APT repository",
    "signature-key": "Pin the release signing key",
}
# The full output of the last setup, relative to the deployment's data directory.
SETUP_LOG = Path("dist/logs/setup.log")
# Parts that prepare the host or a checkout's Python environment; their failures point to the host guide.
HOST_PARTS = ("docker", "toolkit", "venv", "wheels", "editable")
SELECTABLE_PARTS = {
    **{command: ("all", *SETUP_PARTS) for command in INSTALL_MODES},
    "package": PACKAGE_TARGETS,
    "download": DOWNLOAD_PARTS,
    **{command: (*transfer.TYPES, *transfer.ALIASES) for command in TRANSFER_MODES},
    "docker rm": resources.SELECTABLE,
}
PART_NAMES = set().union(*SELECTABLE_PARTS.values())
PART_SELECTION_HELP = ("Use PART or +PART to add to an empty selection, or start with -PART to exclude from the default set. "
                       "Apply further additions and removals in order.")


# Parser that tolerates single-dash part names mixed with options.
class ArgumentParser(argparse.ArgumentParser):
    # Treat a leading-dash part name as an operand instead of an option.
    def _parse_optional(self, arg_string):
        # Single-dash part names can be interspersed with ordinary options.
        if arg_string.startswith("-") and arg_string[1:] in PART_NAMES:
            return None

        return super()._parse_optional(arg_string)


# loaf uses the deployment files of its installation; the docker-project link of earlier releases is gone.
NO_DOCKER_PROJECT = ("loaf uses the deployment files of its own installation, so there is no docker-project link "
                     "anymore. List the containers with 'loaf docker ps' and use 'docker logs' or 'docker exec' "
                     "with their names.")
# Options that became setup parts or another option, with their new form.
RENAMED_OPTIONS = {
    "--with-docker-deps": "loaf setup docker", "--terminal-server-key": "loaf setup terminal-server-key",
    "--create-file-repository": "loaf setup apt-repository",
    "--yes": "--force",
}
ADOPT_NOTE = "Run inside a copied backup folder to make it the project. The backup moves to backup/.\n"
SETUP_NOTES = (
    "Parts are all, docker, toolkit, venv, wheels, editable, test-packages, config, docs,\n"
    "terminal-server-key, research-key, insight-key, login-key, apt-repository and signature-key. all is the\n"
    "default and runs every part that applies to the installation except signature-key; setup skips a default\n"
    "part that the host cannot use yet. Use --force to replace existing files for the selected parts.\n"
    "Each part shows one status line. The full output goes to a log whose path setup prints at the end;\n"
    "a failed part also shows the end of its output. --verbose shows the full output instead.\n"
    "The config part copies the model selection in effect. To skip inherited system settings,\n"
    "add the line 'system_config =' under [launcher] in the project's config.ini.\n"
    "'setup apt-repository' names the guide that explains the repository's settings.\n"
    "'setup signature-key' pins the release signing key of the Debian package or executable.\n"
    "'setup login-key' creates the login service's secrets and certificate once; --force issues a new\n"
    "certificate and keeps the other secrets, which the login service's data depends on.\n"
    + ADOPT_NOTE.rstrip("\n")
)
COMMAND_HELP = {
    "setup": CommandHelp("Prepare a deployment or install loaf from source.", SETUP_OPTIONS, SETUP_NOTES),
    "install": CommandHelp("Alias for setup.", SETUP_OPTIONS, SETUP_NOTES),
    "package": CommandHelp(
        "Build the standalone executable and Debian package into data/dist/.",
        ("--dry-run", "--full-licenses", "--default-config-dir", "--reset-version-counter"),
        "Targets are binary (data/dist/loaf) and debian (data/dist/loaf_VERSION_all.deb). Omit targets to build both.\n"
        "Use --reset-version-counter by itself to restart local build numbering at 1.\n"
        "Run from the loaf source directory or select it with --project-dir.",
    ),
    "clean": CommandHelp(
        "Remove generated temporary files and the runtime cache.", ("--dry-run", "--full", "--force"),
        "--full asks before it removes cached installers, which an offline host cannot download again.",
    ),
    "version": CommandHelp("Show the loaf release, installation and default deployment."),
    "docs": CommandHelp(
        "List the bundled guides or show one.", (),
        "Run 'loaf docs NAME' to read a guide. 'loaf docs loaf.1' prints the manual page:\n"
        "loaf docs loaf.1 | man -l -",
    ),
    "completion": CommandHelp("Install, remove or print Bash completion for loaf."),
    "build": CommandHelp(
        "Build the local deployment images.", (*COMPOSE_OPTIONS, "--with-apt-repos"),
        "Start with 'loaf setup' in a new project. Build uses config/config.ini and includes enabled services.\n"
        "To include the insight services, set enabled = manual or true in [insight.openlit]. Enable\n"
        "[insight.telemetry] to send traces to it, and run 'loaf setup insight-key' before serving. After the\n"
        "build, run 'loaf download'.",
    ),
    "upgrade": CommandHelp("Pull updated base images and rebuild local images.", (*COMPOSE_OPTIONS, "--with-apt-repos")),
    "download": CommandHelp(
        "Download selected Ollama models, prepare enabled MCPO tools, stage research recipes and fetch the vLLM "
        "checkpoint.",
        (*DEPLOYMENT_OPTIONS, *DOWNLOAD_MODEL_OPTIONS),
        "Parts are models, mcpo, research and vllm. Omit the parts to download models, and to prepare tools, stage\n"
        "research recipes and fetch the vLLM checkpoint when MCPO, research and vLLM are enabled. If a custom model\n"
        "list leaves out a research recipe's model, run 'loaf download models' to download just that list.",
    ),
    "run": CommandHelp(
        "Start Ollama and WebUI: offline for disconnected use, online with internet access.",
        (*START_OPTIONS, "--cpu"), "Profiles are offline and online. Starting one stops the other.\n"
        "insight starts the enabled dashboards, telemetry and research controller alongside the serving profile.\n"
        "After starting the controller, use 'loaf research capabilities' to list staged experiments.",
    ),
    "restart": CommandHelp(
        "Stop a serving profile and start it again with new containers.", (*START_OPTIONS, "--cpu"),
        "Profiles are offline and online. Without one, restart restarts the profile that serves now.\n"
        "insight recreates the enabled insight services and research controller with their current settings.",
    ),
    "status": CommandHelp("Check deployment readiness and list containers.", (*COMPOSE_OPTIONS, "--cpu")),
    "stop": CommandHelp(
        "Stop deployment services and remove their containers.", (*COMPOSE_OPTIONS, "--no-remove-containers"),
        "Stopping the active offline or online profile also stops its insight services.\n"
        "insight stops the insight services and research controller while Ollama and WebUI keep serving.\n"
        "Without a profile, stop stops every service.",
    ),
    "docker": CommandHelp("List or remove the deployment's containers, images, volumes and networks."),
    "research": CommandHelp("Submit, inspect and export research experiments on the serving models."),
    "backup": CommandHelp(
        "Save the deployment in a portable backup folder.",
        (*TRANSFER_OPTIONS, "--verify", "--sha256", "--no-terminal-server", "--no-mcpo", "--no-web-search", "--export",
         "--models-file", "--wait-timeout", "--attach"),
        "Types are source, config, installers, images, models, webui, terminal, mcpo, research, research-runs,\n"
        "insight-openlit, login and vllm. project means config and installers; volumes groups the\n"
        "deployment's data volumes except research-runs. terminal adds webui. When omitted, backup types follow\n"
        "the enabled services and their include_in_backup settings. Set include_runs_in_backup in\n"
        "[research.controller] to include run records by default. Use --archive with --verify.",
    ),
    "restore": CommandHelp(
        "Restore selected types from a backup.",
        (*TRANSFER_OPTIONS, "--sha256", "--with-project", "--delete", "--import", "--cpu", "--wait-timeout",
         "--attach"),
        "Types are those of backup. Omit them to restore everything in the archive.\n"
        "models merge into the model store; add --delete to mirror them. webui and\n"
        "terminal need new or empty volumes. source replaces the archived files in the project.\n"
        + ADOPT_NOTE.rstrip("\n"),
    ),
    "integration": CommandHelp("Print a host integration."),
    "secrets": CommandHelp("Show where the login secrets are, and with -v their values.",
                           ("--config-dir", "--allow-secrets-printing")),
    "test": CommandHelp(
        "Run the verification suite from the checkout or Debian package.",
        ("--config-dir", "--cpu", "--badges", "--check-deps"),
        "Use --cpu to run the Docker and model workflow tests with CPU inference. "
        "--check-deps reports which suites have every dependency.",
    ),
}
INTEGRATION_HELP = {
    "systemd": CommandHelp("Print a systemd unit for offline serving.", ("--config-dir", "--namespace", "--cpu")),
    "continue": CommandHelp("Print Continue YAML for the selected models.", ("--config-dir", "--models-file")),
    "kilo": CommandHelp(
        "Print Kilo Code JSONC for the selected models.", ("--config-dir", "--models-file"),
        "Save the output and merge it into Kilo Code's Global Config.\n"
        "Set OPEN_WEBUI_API_KEY in VS Code's environment. See 'loaf docs integrations'.",
    ),
    "tether": CommandHelp("Print Open WebUI Tether installation instructions."),
    **{server: CommandHelp(f"Print a reverse proxy configuration for {server}: Open WebUI, and the login service and "
                           "insight dashboards that have an https url.", ("--config-dir",))
       for server in integrations.REVERSE_PROXIES},
}
DOCKER_HELP = {
    "ps": CommandHelp("List the deployment's containers, images, volumes and networks.", ("--config-dir", "--namespace")),
    "rm": CommandHelp(
        "Remove the deployment's Docker resources of the selected types.",
        ("--config-dir", "--namespace", "--dry-run", "--force"),
        "Types are all, containers, images, volumes and networks. rm lists the resources\n"
        "and asks before it removes them. Volumes hold the models, the Open WebUI accounts\n"
        "and chats and the terminal user folders: save them first with loaf backup.\n"
        "Networks, volumes and images can go once the deployment has no containers.",
    ),
}
COMPLETION_HELP = {
    "install": CommandHelp(
        "Install Bash completion for the current user.", (),
        "bash-completion loads it in new shells. The Debian package installs it system-wide instead.",
    ),
    "remove": CommandHelp("Remove the Bash completion that install created."),
    "print": CommandHelp("Print the Bash completion script."),
}
RESEARCH_OPTIONS = ("--config-dir", "--namespace")
RESEARCH_HELP = {
    "submit": CommandHelp(
        "Run a staged experiment by name, or an experiment manifest file.", (*RESEARCH_OPTIONS, "--wait"),
        "With --wait, print the result and return nonzero unless the run completes.",
    ),
    "list": CommandHelp("List the research runs.", RESEARCH_OPTIONS),
    "show": CommandHelp("Show a run's state and result.", RESEARCH_OPTIONS),
    "cancel": CommandHelp("Cancel an active run at its next request.", RESEARCH_OPTIONS),
    "export": CommandHelp(
        "Write a run's manifest, recipe and result as a .tar.gz file.", (*RESEARCH_OPTIONS, "--output", "--with-raw"),
        "--with-raw adds every raw runner response, which holds the prompts' token IDs.",
    ),
    "reproduce": CommandHelp(
        "Run a completed run's manifest again and compare its result within the tolerance.",
        (*RESEARCH_OPTIONS, "--wait"),
    ),
    "runners": CommandHelp("List the model runners that Ollama has loaded through the research hook.", RESEARCH_OPTIONS),
    "capabilities": CommandHelp(
        "Show the operations the controller offers, where they are qualified, and the staged experiments' digests.",
        RESEARCH_OPTIONS,
        "A conformance experiment, such as adapter-margin, qualifies its operations on the runner's build and device.",
    ),
}
SUBCOMMAND_HELP = {"integration": INTEGRATION_HELP, "docker": DOCKER_HELP, "completion": COMPLETION_HELP,
                   "research": RESEARCH_HELP}
CLI_USAGE = "%(prog)s [GLOBAL OPTIONS] COMMAND [OPTIONS]"


# argparse type for a non-negative readiness timeout in seconds.
def wait_timeout_option(value: str) -> int:
    try:
        return config.wait_timeout_value(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{value!r}: expected 0 to wait without a limit or a positive number "
                                         f"of seconds up to {config.WAIT_TIMEOUT_MAX} (one week)") from exc


# argparse type for a 64-digit hexadecimal SHA-256.
def sha256_option(value: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise argparse.ArgumentTypeError(f"{value!r}: expected a SHA-256 of 64 hexadecimal digits")
    return value.lower()


# Register the option variants a command is allowed to advertise.
def add_options(parser, selected: tuple[str, ...] | None = None) -> None:
    # Add only options that the selected command advertises.
    def add(*flags, **settings):
        if selected is None or flags[-1] in selected:
            parser.add_argument(*flags, **settings)

    add("-h", "--help", action="store_true", help="Show help and exit.")
    add("--version", action="store_true", help="Show the loaf release and exit. 'loaf version' adds the installation.")
    add("--project-dir", type=Path, metavar="PATH", help="Select PATH as the local project.")
    add("--system", action="store_true", help="Use the installed Debian package's system configuration and data paths.")
    add("-v", "--verbose", action="count", default=0,
        help="Show live step output. Repeat as -vv to also print the external commands loaf calls, with their "
             "environment; status details and full setup output appear with -v too. 'loaf test' adds suites with "
             "-v and test names with -vv.")
    add("--config-dir", type=Path, metavar="PATH", help="Select PATH as the local project's settings directory.")
    add("--namespace", dest="namespace_name", metavar="NAME",
        help="Select the deployment namespace loaf-NAME. Use --namespace= for the default namespace loaf.")
    add("--dry-run", action="store_true", help="Preview without running Docker or changing the project.")
    add("--models-file", type=Path, metavar="PATH", help="Select the model INI for this run.")
    add("--backup-dir", type=Path, metavar="PATH", help="Override the configured archive directory.")
    add("--archive", type=Path, metavar="PATH",
        help="Select a backup folder or archive file. Use - to read the archive from standard input.")
    add("--sha256", type=sha256_option, metavar="HEX",
        help="Refuse an archive file whose SHA-256 differs, before anything changes.")
    add("--with-project", action="store_true", help="Restore into the current directory as a project.")
    add("--verify", action="store_true", help="Check an existing backup's hashes and image platforms without Docker.")
    add("--no-terminal-server", action="store_true",
        help="Leave out the Open Terminal image, the terminal user volume and the bearer key; restore then disables "
             "the terminal server.")
    add("--no-mcpo", action="store_true",
        help="Leave out the MCPO image and state. Restore disables MCPO and removes its saved WebUI connections.")
    add("--no-web-search", action="store_true",
        help="Leave out the SearXNG web search image. Restore then disables web search.")
    add("--delete", action="store_true", help="Mirror the archived models: delete destination model data absent from it.")
    add("--export", dest="export_models", action=argparse.BooleanOptionalAction,
        help="Enable or disable exporting selected Modelfiles from the cached models before backup.")
    add("--import", dest="import_models", action=argparse.BooleanOptionalAction,
        help="Enable or disable starting offline Ollama to apply saved Modelfiles after restore.")
    add("--no-remove-containers", dest="remove_containers", action="store_false", default=None,
        help="Keep the stopped service containers and their logs.")
    add("--cpu", action="store_true", help="Use CPU inference instead of the configured NVIDIA or AMD GPU.")
    add("--allow-root", action="store_true",
        help="Let root change a project that another user owns, which leaves files that user cannot change.")
    add("--badges", action="store_true", help="Record test results and update badges for the groups that ran.")
    add("--allow-secrets-printing", action="store_true",
        help="With secrets -v, print the secret values without asking.")
    add("--check-deps", action="store_true", help="Report which test suites have every dependency, without running them.")
    add("--full", action="store_true", help="Also remove generated installation files.")
    add("--full-licenses", action="store_true",
        help="Include full bundled notice texts in the standalone's LICENSE.txt.")
    add("--default-config-dir", type=Path, metavar="DIR",
        help="Build with defaults from DIR (default: config/ in the source checkout).")
    add("--reset-version-counter", action="store_true", help="Reset the local package build counter.")
    add("--repository-dir", type=Path, metavar="DIR",
        help="Create the APT test repository in DIR (default: the installer cache, which backups carry).")
    add("-f", "--force", action="store_true",
        help="Replace what the named setup parts would keep, or remove without asking for confirmation.")
    add("--wait-timeout", type=wait_timeout_option, metavar="SECONDS",
        help="Override the service readiness wait from config.ini. 0 waits without a limit.")
    add("-a", "--attach", action="store_true", help="Follow live Compose logs after the workflow.")
    add("--with-apt-repos", action="store_true",
        help="Apply the [terminal_server] APT settings to the terminal image build.")
    add("--wait", action="store_true", help="Wait for the research run and print its result.")
    add("--output", type=Path, metavar="PATH", help="Write the research export to PATH (default: RUN.tar.gz).")
    add("--with-raw", action="store_true", help="Include the raw runner responses in the research export.")
    if selected is None:
        # Former options only point to their new form.
        for flag in (*RENAMED_OPTIONS, "--link-docker-project"):
            parser.add_argument(*(("-y",) if flag == "--yes" else ()), flag, dest=f"renamed_{flag[2:].replace('-', '_')}",
                                action="store_true", help=argparse.SUPPRESS)


# Format a command table with summaries aligned after the widest name.
def help_listing(heading: str, commands: dict[str, CommandHelp]) -> str:
    width = max(map(len, commands))
    rows = (f"  {name:<{width}}  {details.summary}" for name, details in commands.items())
    return "\n".join((heading, *rows))


# Show the operands a command or subcommand accepts in its usage line.
def command_arguments(command: str, subcommand: str | None = None) -> str:
    """The arguments that a command or a subcommand takes after its name, for its usage line."""
    if command in TRANSFER_MODES:
        return "[OPTIONS] [TYPE ...]"
    if command in (*INSTALL_MODES, "download"):
        return "[OPTIONS] [PART ...]"
    if command == "package":
        return "[OPTIONS] [TARGET ...]"
    if command == "run":
        return "[OPTIONS] PROFILE"
    if command == "research" and subcommand is not None:
        operand = research.COMMANDS[subcommand]
        return f"{operand} [OPTIONS]" if operand else "[OPTIONS]"
    if command in ("stop", "restart"):
        return "[OPTIONS] [PROFILE]"
    if command == "docs":
        return "[NAME]"
    if command == "integration" and subcommand is None:
        return "INTEGRATION [OPTIONS]"
    if command in SUBCOMMAND_HELP and subcommand is None:
        return "COMMAND [OPTIONS]"
    if subcommand == "rm":
        return "[OPTIONS] TYPE ..."

    return "[OPTIONS]"


# Print generated help for one command or subcommand.
def show_help(command: str | None, subcommand: str | None) -> None:
    prog = " ".join(part for part in ("loaf", command, subcommand) if part)
    usage = CLI_USAGE if command is None else f"%(prog)s {command_arguments(command, subcommand)}"
    options = ()
    if command is None:
        description = f"{__doc__}\n\n{help_listing('Commands', COMMAND_HELP)}"
        notes = "Run 'loaf COMMAND --help' for command options.\nSee docs/cli-help.md for the full reference."
    elif command == "integration" and subcommand is None:
        description = f"{COMMAND_HELP[command].summary}\n\n{help_listing('Integrations', INTEGRATION_HELP)}"
        notes = "Run 'loaf integration INTEGRATION --help' for integration options."
    elif command in SUBCOMMAND_HELP and subcommand is None:
        description = f"{COMMAND_HELP[command].summary}\n\n{help_listing('Commands', SUBCOMMAND_HELP[command])}"
        notes = f"Run 'loaf {command} COMMAND --help' for command options."
    else:
        details = COMMAND_HELP[command] if subcommand is None else SUBCOMMAND_HELP[command][subcommand]
        options = details.options
        # The arguments come before the options: profiles, types or parts first, then options, then global options.
        arguments = details.notes
        if (f"{command} {subcommand}" if subcommand else command) in SELECTABLE_PARTS:
            arguments += "\n" + PART_SELECTION_HELP
        description = f"{details.summary}\n\n{arguments.strip(chr(10))}" if arguments.strip() else details.summary
        notes = None

    parser = argparse.ArgumentParser(
        prog=prog, usage=usage, description=description, epilog=notes, add_help=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    if options:
        add_options(parser.add_argument_group("Options"), options)
    add_options(parser.add_argument_group("Global options"), GLOBAL_OPTIONS if command else (*GLOBAL_OPTIONS, "--version"))

    parser.print_help()
    parser.exit()


# Build the command prefix that re-enters the right loaf installation.
def project_command(project: Path, config_dir: Path | None, namespace_name: str | None, *,
                    system: bool = False) -> list[str]:
    executable = os.environ.get("LOAF_RELEASE_EXECUTABLE")
    if assets.debian_package():
        command = [str(assets.SYSTEM_LAUNCHER)]
    elif executable and setup.bundled_release() is not None and transfer.standalone_executable(Path(executable)):
        command = [executable]
    else:
        # Isolated mode keeps a writable working directory out of the module path.
        command = [sys.executable, *(("-I",) if system else ()), "-m", "loaf"]

    command.extend(("--system",) if system else ("--project-dir", str(project)))
    if config_dir is not None:
        command.extend(("--config-dir", str(config_dir)))
    if namespace_name:
        command.extend(("--namespace", namespace_name))
    elif namespace_name is not None:
        command.append("--namespace=")

    return command


# --- Follow-up hints for the backup workflow ---
# True when loaf itself runs from the activated virtualenv.
def active_virtualenv() -> bool:
    """Whether this loaf runs from the activated virtualenv."""
    environment = os.environ.get("VIRTUAL_ENV")
    return bool(environment) and Path(environment).resolve() == Path(sys.prefix).resolve()


# True when a follow-up command can use the backup's local launcher.
def own_launcher(project: Path) -> bool:
    """Whether follow-up commands can use the backup's local fallback."""
    launcher = project / transfer.LAUNCHER
    return (project == Path.cwd().resolve() and not assets.system_deployment_installed()
            and not launcher.is_symlink() and transfer.standalone_executable(launcher))


# Pick a launcher the caller can actually run for follow-up commands.
def next_command(project: Path, config_dir: Path | None, namespace_name: str | None, *arguments: str,
                 system: bool = False) -> str:
    """A copyable follow-up command with a launcher available to the caller."""
    command = project_command(project, config_dir, namespace_name, system=system)

    if not system and own_launcher(project):
        command[:command.index("--project-dir") + 2] = ["./loaf"]
    elif command[:3] == [sys.executable, "-m", "loaf"]:
        entry = project / ".venv/bin/loaf"
        if active_virtualenv():
            command[:3] = ["loaf"]
        elif os.access(entry, os.X_OK) and (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file():
            command[:3] = [str(entry)]

    return display_command([*command, *arguments])


# Point at the bundled guides using a launcher available here.
def docs_hint(project: Path) -> str:
    # Without options, the command ends in --project-dir PATH, which docs does not take.
    loaf = ["./loaf"] if own_launcher(project) else project_command(project, None, None)[:-2]
    return f"Read the guides with {display_command([*loaf, 'docs'])}, for example {display_command([*loaf, 'docs', 'transfer'])}."


# Tell a system installation how to restore this backup.
def system_restore_hint(backup: Path) -> str:
    command = [str(assets.SYSTEM_LAUNCHER), "--system", "restore", "--archive", str(backup)]
    return ("Restore the backup into the installed Debian deployment.\n"
            f"  sudo {display_command(command)}")


# Explain the next steps for a directory that is only a backup.
def backup_folder_hints(folder: Path) -> str:
    """The typical next steps for a directory that holds a backup and no project."""
    if assets.system_deployment_installed():
        return f"{folder} is a backup folder.\n{system_restore_hint(folder)}"

    loaf = display_command([str(folder / transfer.LAUNCHER)])
    lines = [
        f"{folder} is a backup folder. The typical next steps in it are:",
        "  ./loaf setup        make the folder the project; the backup moves to backup/",
        "  ./loaf restore      restore everything in the backup",
        "  ./loaf run offline  start Ollama and Open WebUI offline",
        "To keep the backup unchanged, run its loaf from a new project directory instead:",
        f"  mkdir -p ~/loaf && cd ~/loaf && {loaf} setup && {loaf} restore",
    ]

    lines.append("Read the guides with ./loaf docs, for example ./loaf docs transfer.")

    return "\n".join(lines)


# Build the confirmation callback used by clean --full.
def clean_confirmation(force: bool):
    """Ask before clean --full removes files an offline host cannot download again."""
    # Decide one path, keeping it when unattended without --force.
    def confirm(path: Path) -> bool:
        if force:
            return True

        if not sys.stdin.isatty():
            print(f"Keep {path}: an offline host cannot download its installers again. Add --force to remove it.")
            return False

        try:
            answer = input(f"Remove {path}? An offline host cannot download its installers again. [y/N] ")
        except EOFError:
            answer = ""

        return answer.strip().lower() in ("y", "yes")
    return confirm


# Find the release build script only inside a source checkout.
def package_script(project: Path) -> Path | None:
    script = project / PACKAGE_SCRIPT
    package = project / setup.PYTHON_PACKAGE_DIR
    return script if script.is_file() and (package / "pyproject.toml").is_file() else None


# Choose packaged defaults, preferring the committed config/ snapshot.
def package_defaults(project: Path, selected: Path | None, staging: Path) -> tuple[Path, str]:
    """The package defaults: the selected directory, else config/ as committed in Git, else the working config/.

    Committed defaults keep local experiments in config/ out of the packages. staging receives the Git copies.
    """
    if selected is not None:
        directory = (project / selected).resolve()
        return directory, str(directory)

    names = (config.CONFIG_NAME, "models.ini", mcpo.DEFINITION)
    paths = [f"config/{name}" for name in names]

    # Run Git quietly in the project for history reads.
    def git(*arguments, check=True):
        return subprocess.run(["git", *arguments], cwd=project, capture_output=True, check=check)

    tracked = ((project / ".git").exists() and shutil.which("git")
               and not git("ls-files", "--error-unmatch", *paths, check=False).returncode)
    if not tracked:
        directory = (project / "config").resolve()
        return directory, f"{directory} (not tracked by Git)"

    for name, path in zip(names, paths):
        (staging / name).write_bytes(git("show", f"HEAD:{path}").stdout)
    commit = git("rev-parse", "--short", "HEAD").stdout.decode().strip()
    changed = git("diff", "--quiet", "HEAD", "--", *paths, check=False).returncode != 0

    return staging, (f"config/ at Git commit {commit}"
                     + ("; uncommitted changes in config/ are not packaged" if changed else ""))


# Delegate a test run into a checkout's editable virtualenv.
def run_debian_checkout_test_command(checkout: Path, arguments: Sequence[str]) -> int:
    environment = checkout / ".venv"
    python = setup.venv_python(environment)
    # If this virtualenv resolves loaf to the Debian package, stop the delegation here.
    if (Path(sys.prefix).resolve() == environment.resolve() or not (environment / "pyvenv.cfg").is_file()
            or not os.access(python, os.X_OK) or not os.access(environment / "bin/loaf", os.X_OK)):
        print(f"Error: The checkout at {checkout} needs an editable loaf installation in {environment}.\n"
              "From the checkout, run PYTHONPATH=python-package/src python3 -m loaf setup venv wheels editable.", file=sys.stderr)
        return 1

    try:
        return subprocess.run([str(python), "-I", "-m", "loaf", *arguments], check=False).returncode
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


# Describe this installation and the paths it uses.
def version_report(project: Path | None = None, *, system: bool = False) -> str:
    """Report the installation and the data and configuration paths it uses for this deployment type."""
    if assets.debian_package() or system:
        default_config, data_dir = assets.system_directories()
        config_dir = config.system_directory() or default_config
        project = data_dir
        deployment = f"system deployment ({config_dir}, {data_dir})"
    else:
        project = (project or assets.source_checkout() or Path.cwd()).resolve()
        config_dir = project / "config"
        data_dir = assets.data_path(project, Path("dist"))
        deployment = f"current directory ({project})"

    fields = (
        ("Installation:", assets.installation()),
        ("Python:", f"{sys.version.split()[0]} ({sys.executable})"),
        ("Deployment data:", str(data_dir)),
        ("Configuration:", str(config_dir)),
        ("Default deployment:", deployment),
    )
    width = max(len(label) for label, _ in fields)
    details = "\n".join(f"{label:<{width}}  {value}" for label, value in fields)

    return f"loaf {assets.release_version()}\n{details}\n"


# List the settings files active for this deployment.
def report_settings(layers: Sequence[Path], env_file: Path | None) -> None:
    """List the settings files in effect; env_file is the project's .env when docker_env_enable lets Compose read it."""
    files = [str(directory / config.CONFIG_NAME) for directory in layers[1:] if (directory / config.CONFIG_NAME).is_file()]
    if env_file is not None and env_file.is_file():
        files.append(str(env_file))

    print("Settings    " + ", ".join(["packaged defaults", *files]), flush=True)


# Run a release build script with this interpreter pinned for its tools.
def run_build_script(project: Path, command: list[str], *, verbose: bool) -> int:
    if verbose:
        print("+ " + display_command(command), flush=True)

    env = {**os.environ, "LOAF_BUILD_PYTHON": sys.executable}
    return subprocess.run(command, cwd=project, env=env, check=False).returncode


# Build only the standalone executable from the checkout.
def build_executable(project: Path, script: Path, *, verbose: bool, full_licenses: bool = False) -> int:
    options = ["--full-licenses"] if full_licenses else []
    return run_build_script(project, ["bash", str(script), "--binary-only", *options], verbose=verbose)


# List or remove Docker resources for one deployment namespace.
def docker_resources(command: str, types: Sequence[str], namespace: str, lock_path: Path, *, dry_run: bool, force: bool,
                     verbose: bool, with_containers: str) -> int:
    """List the deployment's Docker resources, or remove the selected types after confirmation."""
    if command == "ps":
        print(resources.report(namespace, resources.inventory(namespace)))
        return 0

    if dry_run:
        print(f"Plan for deployment {namespace}")
        for step in resources.plan(namespace, types):
            print(f"  {step}")
        return 0
    # The lock keeps loaf from starting services while they are removed.

    with project_lock(lock_path):
        if "containers" not in types and (remaining := resources.containers(namespace)):
            print(f"Error: Deployment {namespace} still has {resources.quantity(len(remaining), 'container')}, "
                  f"which can use its networks, volumes and images. Remove the containers as well:\n"
                  f"  {with_containers}", file=sys.stderr)
            return 1

        found = resources.inventory(namespace, types)
        if verbose or not force:
            # Without --force, the list is what the question confirms.
            print(resources.report(namespace, found), flush=True)

        total = sum(map(len, found.values()))
        if not total:
            print("\nNothing to remove.")
            return 0

        if not force:
            if not sys.stdin.isatty():
                print("Error: Confirm the removal in a terminal, or add --force.", file=sys.stderr)
                return 1
            try:
                answer = input(f"\nRemove {resources.quantity(total, 'resource')}? [y/N] ")
            except EOFError:
                answer = ""
            if answer.strip().lower() not in ("y", "yes"):
                print("Nothing removed.")
                return 1

        status = statusline.Steps(setup.data_path(lock_path.parent, Path("dist/logs/docker-rm.log")), verbose=verbose)
        removed = resources.remove(namespace, types, verbose=verbose, status=status)

    print(f"Removed {resources.quantity(removed, 'Docker resource')} of deployment {namespace}.")
    return 0


# Report a failed subprocess and normalize abnormal exit codes.
def command_failure(exc: subprocess.CalledProcessError) -> int:
    program = exc.cmd if isinstance(exc.cmd, str) else exc.cmd[0]
    print(f"{program} failed (exit {exc.returncode}).", file=sys.stderr)
    # Negative signal statuses and shell-reserved exit values become a stable
    # generic failure; ordinary Docker failures retain their useful exit code.

    return exc.returncode if 0 < exc.returncode < 126 else 1


# Whether setup has made this directory a usable project.
def project_ready(project: Path, config_dir: Path) -> bool:
    """Whether the directory is a project: a source checkout, or a deployment with settings that setup created."""
    return (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file() or (config_dir / config.CONFIG_NAME).is_file()


# --- Setup parts ---
# The resolved project, settings and namespace for one command.
@dataclass(frozen=True)
class Scope:
    """The project, settings and Docker namespace that one command acts on."""
    project_dir: Path
    config_dir: Path
    # The --config-dir that follow-up commands must repeat, else None.
    override_dir: Path | None
    layer_dirs: tuple[Path, ...]
    settings: config.Settings
    namespace: str
    namespace_name: str
    system_mode: bool


# Run setup parts in order, skipping inapplicable default parts.
def setup_command(args, scope: Scope, parts: Sequence[str], *, named: set[str], archive: transfer.Archive | None,
                  adopted: Path | None, standalone: bool) -> int:
    """Run the selected setup parts in their order. What a part would replace stays unless --force is given.

    A part that the host cannot use yet stops setup when named, and is skipped with the reason otherwise.
    """
    project, config_dir, override_dir = scope.project_dir, scope.config_dir, scope.override_dir
    layer_dirs, settings, namespace, system = scope.layer_dirs, scope.settings, scope.namespace, scope.system_mode
    dry_run, force = args.dry_run, args.force
    checkout = not (system or standalone)
    lock_path = project / PROJECT_LOCK
    key_path = config.terminal_secret_path(project, settings.terminal_server_secret_file)
    research_key_path = config.terminal_secret_path(project, settings.research_secret_file)
    models_name = None if settings.models_file is not None else "models.ini"
    terminal_image = transfer.image_names(namespace, include_terminal=True)[-1]
    repository_dir = (args.repository_dir.expanduser().absolute() if args.repository_dir is not None
                      else setup.data_path(project, setup.TEST_REPOSITORY_DIR))
    venv = setup.system_test_environment(project) if system else project / ".venv"

    # A backup's installers serve the parts that would otherwise download.
    offline = archive is not None and not checkout
    if system and "config" not in parts:
        print(f"The Debian package prepared the system deployment: settings in {config_dir}, data in {project}.")

    if dry_run:
        source = f" from {archive.path}" if offline else ""
        wheels = setup.data_path(project, setup.PYTHON_WHEEL_DIR)
        # The interpreter that runs loaf test, as setup.test_python selects it.
        test_target = (venv if system else Path(sys.prefix) if sys.prefix != sys.base_prefix
                       else venv if checkout else setup.data_path(project, Path("dist/tests")) / "packages")
        descriptions = {
            "docker": f"Cache and, if needed, install Debian Docker Engine, Compose and Buildx packages{source}.",
            "toolkit": f"Cache and, if needed, install the NVIDIA Container Toolkit packages{source}.",
            "venv": (f"Create the test virtualenv {venv} if missing." if system else
                     f"Create or repair {venv} and cache the Debian packages that give Python its venv support."),
            "wheels": f"Cache the launcher wheel and its build requirements in {wheels}.",
            "editable": f"Install the checkout's launcher into {venv} in editable mode from the cached wheels.",
            "test-packages": (f"Try to install {' '.join(setup.TEST_APT_PACKAGES)} with APT.\n" if system else "")
                             + f"Cache the test package wheels in {wheels} and install them into {test_target}.",
            "config": f"Create {config_dir / config.CONFIG_NAME} and the model list in effect"
                      + (f", replacing existing files and saving NAME{setup.PREVIOUS_SUFFIX} in a private temporary directory."
                         if force else " if missing."),
            "docs": f"Write the guides for loaf {assets.release_version()} to {project / docs.EXPORT_DIR}"
                    + (", replacing an existing directory." if force else " if missing."),
            "apt-repository": f"Download {' '.join(setup.TEST_REPOSITORY_PACKAGES)} and the dependencies that "
                              f"{terminal_image} lacks into {repository_dir}"
                              + (", replacing it." if force else " if missing."),
            "signature-key": f"Download the release signing key from {settings.package_code_signature_key_url} and "
                             f"pin it in {config_dir / config.CONFIG_NAME} with [package] code_signature = "
                             "authentication" + (", replacing a different pinned key." if force else "."),
        }
        for part in parts:
            if part in descriptions:
                print(descriptions[part])
            elif part == "research-key":
                print(f"{'Replace' if force and research_key_path.exists() else 'Create'} the research key at "
                      f"{research_key_path}" + (" if missing." if not force else "."))
            elif part == "insight-key":
                for name, path in insight.secret_files(settings, project).items():
                    print(f"Create the {insight.COMPONENT[name].label} secrets at {path} if missing.")
            elif part == "login-key":
                print(f"Create the login service's secrets and certificate for {settings.login_tls_host} at "
                      f"{login.secret_file(settings, project)} if missing"
                      + ("; issue a new certificate otherwise." if force else
                         "; issue a new certificate when [login] tls_host changed."))
            elif part == "terminal-server-key":
                from_backup = archive is not None and "terminal" in archive.items
                print(f"{'Replace' if force and key_path.exists() else 'Create'} the terminal server key at {key_path}"
                      + (" if missing" if not force else "") + (f", from {archive.path}." if from_backup else "."))
        return 0

    # Create or keep the terminal key, using the backup's copy when present.
    def terminal_key():
        if not settings.terminal_server_enabled and "terminal-server-key" not in named:
            raise setup.PartUnavailable("The terminal server is disabled.")

        # In a backup folder, the backup's key: its Open WebUI data uses it.
        from_backup = archive is not None and "terminal" in archive.items and (force or not key_path.exists())
        archived_key = transfer.setup_from_archive(archive, project, installers=False) if from_backup else None
        return setup.ensure_terminal_key(key_path, archived_key, group=setup.SYSTEM_GROUP if system else None,
                                         force=force)

    # Create the research key that the dispatcher, the controller and the collector's score relay check.
    def research_key():
        if not research.active(settings) and "research-key" not in named:
            raise setup.PartUnavailable("Research is disabled.")

        return setup.ensure_terminal_key(research_key_path, group=setup.SYSTEM_GROUP if system else None,
                                         force=force, research=True)

    # Create the secrets of each enabled dashboard once; with both disabled there is nothing to create.
    def insight_key():
        files = insight.secret_files(settings, project)
        if not files:
            print("OpenLIT is disabled; no insight secrets to create.")
            return "skip"

        results = {setup.ensure_insight_secrets(path, insight.new_secrets(name), insight.COMPONENT[name].label,
                                                group=setup.SYSTEM_GROUP if system else None,
                                                added=insight.ADDED_SECRETS[name])
                   for name, path in files.items()}
        return "kept" if results == {"kept"} else None

    # Create or renew the login service's secrets and certificate.
    def login_key():
        if not settings.login_enabled and "login-key" not in named:
            raise setup.PartUnavailable("The login service is disabled.")

        path = login.secret_file(settings, project)
        return login.ensure_secrets(path, settings.login_tls_host, group=setup.SYSTEM_GROUP if system else None,
                                    renew=force)

    # Build or refresh the local APT test repository.
    def apt_repository():
        if not settings.terminal_server_enabled and "apt-repository" not in named:
            raise setup.PartUnavailable("The terminal server is disabled.")

        return setup.create_test_repository(terminal_image, repository_dir, force=force,
                                     configured=settings.terminal_server_apt_repository_dir)

    actions = {
        "docker": lambda: setup.prepare_docker(project, allow_downloads=not offline),
        "toolkit": lambda: setup.install_toolkit(project, allow_downloads=not offline),
        "venv": lambda: (setup.prepare_system_test_environment if system else setup.install_venv)(project),
        "wheels": lambda: setup.prepare_python_wheels(project, allow_downloads=True),
        "editable": lambda: setup.install_editable(project),
        "test-packages": lambda: setup.install_test_packages(project, system=system, allow_downloads=not offline),
        "config": lambda: setup.prepare_configuration(config_dir, layer_dirs[:-1], models_name, force=force,
                                                      **({"system": True} if system else {})),
        "docs": lambda: docs.export(project, force=force),
        "terminal-server-key": terminal_key,
        "research-key": research_key,
        "insight-key": insight_key,
        "login-key": login_key,
        "apt-repository": apt_repository,
        "signature-key": lambda: setup.pin_signature_key(
            config_dir / config.CONFIG_NAME, settings.package_code_signature_key_url,
            settings.package_code_signature_key_sha256, force=force,
            group=config_dir.stat().st_gid if system else None),
    }

    descriptions = {**SETUP_DESCRIPTIONS,
                    "venv": "Create the test virtualenv" if system else "Create the project virtualenv"}
    skipped = []

    with project_lock(lock_path), statusline.Steps(setup.data_path(project, SETUP_LOG),
                                              verbose=args.verbose) as runner:
        if checkout and set(parts) & set(HOST_PARTS):
            setup.check_checkout(project)

        if offline and "installers" in archive.items and set(parts) & {"docker", "toolkit", "test-packages"}:
            runner.run("Recover the installers",
                       lambda: transfer.setup_from_archive(archive, project, installers=True))

        for part in parts:
            try:
                if runner.run(descriptions[part], actions[part],
                              skip=lambda exc: isinstance(exc, setup.PartUnavailable) and part not in named) == "skip":
                    skipped.append(part)
            except (OSError, setup.SetupError, subprocess.CalledProcessError):
                if part in HOST_PARTS:
                    print("See docs/debian.md for Debian host setup.", file=sys.stderr)
                raise
        launcher = project / transfer.LAUNCHER
        if (standalone and archive is not None and archive.executable is not None
                and not assets.system_deployment_installed()
                and not (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
                and not (launcher.exists() or launcher.is_symlink())):
            # Keep a launcher in the project; the backup folder can stay on its media.
            shutil.copyfile(archive.executable, launcher)
            launcher.chmod(transfer.file_modes(project)[1])

    if skipped:
        reasons = "the reasons above" if args.verbose else "the reasons that loaf --verbose setup shows"
        print(f"Skipped {', '.join(skipped)}. Run loaf setup {' '.join(skipped)} after resolving {reasons}.")
    if standalone and "config" in parts:
        print(f"Deployment ready in {project}.")
    if checkout and {"venv", "editable"} & set(parts) and Path(sys.prefix).resolve() != venv.resolve():
        activate = Path(".venv/bin/activate") if project == Path.cwd().resolve() else venv / "bin/activate"
        print(f"Activate the virtualenv to run loaf: source {shlex.quote(str(activate))}")
    if standalone and archive is not None:
        backup = archive.path.parent if archive.executable is not None else archive.path
        # The project finds only the newest backup of its configured namespace.
        found = transfer.latest_backup(project / settings.backup_dir, namespace=config.namespace(settings.namespace_name))
        selection = () if found == backup else ("--archive", str(backup))
        print("Next: " + next_command(project, override_dir, None, "restore", *selection))
        print(docs_hint(project))
        if adopted is not None and assets.system_deployment_installed():
            print(system_restore_hint(adopted))
    elif settings.terminal_server_enabled and not key_path.exists():
        print("The terminal server is enabled. Create its key with: "
              + next_command(project, override_dir, None, "setup", "terminal-server-key", system=system))

    return 0


# Dispatch version, docs and completion without loading a project.
def projectless_command(args, parser, *, completion_command: str | None, docs_name: str | None,
                        unexpected: bool) -> int:
    """Run version, docs or completion, which need no project."""
    if unexpected or args.dry_run or args.project_dir is not None:
        parser.error(f"Unexpected option for {args.mode}. See 'loaf {args.mode} --help'.")

    if args.mode == "completion":
        try:
            print(completion.script() if completion_command == "print"
                  else completion.install() if completion_command == "install" else completion.remove())
        except OSError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.mode == "version":
        print(version_report(args.project_dir, system=args.system), end="")
        return 0

    try:
        docs.show(docs_name)
    except BrokenPipeError:
        # A pager or head closed the output early.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


# Dispatch package builds and clean operations from a checkout.
def package_or_clean_command(args, parser, *, project_dir: Path, system_mode: bool, targets: Sequence[str],
                             unexpected: bool) -> int:
    """Build packages from a source checkout, or remove generated files from the project."""
    if unexpected:
        parser.error(f"Unexpected option for {args.mode}. See 'loaf {args.mode} --help'.")

    try:
        if args.mode == "clean":
            system_config = (config.system_directory() or assets.system_directories()[0]) if system_mode else None
            cleanup.clean(project_dir, full=args.full, dry_run=args.dry_run, confirm=clean_confirmation(args.force),
                          system_config=system_config)
            return 0

        script = package_script(project_dir)
        if script is None:
            parser.error("package requires the loaf source directory. Select it with --project-dir.")

        if args.reset_version_counter:
            if args.dry_run:
                print(f"Reset the package version counter in {project_dir}. The next local build will use build number 1.")
                return 0
            with project_lock(project_dir / PROJECT_LOCK):
                return run_build_script(project_dir, ["bash", str(script), "--reset-version-counter"],
                                        verbose=args.verbose)

        staging = TemporaryDirectory(prefix="loaf-package-defaults-")
        default_config_dir, defaults_label = package_defaults(project_dir, args.default_config_dir,
                                                              Path(staging.name))
        for name in (config.CONFIG_NAME, "models.ini", mcpo.DEFINITION):
            if not (default_config_dir / name).is_file():
                raise setup.SetupError(f"Package defaults file is missing: {default_config_dir / name}.")

        if "debian" in targets:
            package_settings = config.load(default_config_dir)
            system_config, system_data = config.package_directories(package_settings)

        if args.dry_run:
            for target in targets:
                print(f"Build the standalone executable at {project_dir / DIST_DIR / 'loaf'}."
                      if target == "binary" else f"Build the Debian package in {project_dir / DIST_DIR}.")
            if "debian" in targets:
                print(f"Install Debian settings in {system_config} and use {system_data} for system data.")
                if package_settings.package_system_create_test_repository:
                    print(f"Include the APT test repository at {system_data / setup.TEST_REPOSITORY_DIR}.")
            if args.full_licenses:
                print("Include the full license texts in the standalone's master LICENSE.txt.")
            print(f"Embed config.ini, models.ini and mcpo.json from {defaults_label}.")
            return 0

        if "debian" in targets and shutil.which("dpkg-deb") is None:
            raise setup.SetupError("The Debian package requires dpkg-deb. Run this build on Debian or Ubuntu.")
        mode = "--packages" if len(targets) == 2 else f"--{targets[0]}-only"
        options = ["--full-licenses"] if args.full_licenses else []
        if args.default_config_dir is not None:
            options.append(f"--default-config-dir={default_config_dir}")

        with project_lock(project_dir / PROJECT_LOCK):
            return run_build_script(project_dir, ["bash", str(script), mode, str(project_dir / DIST_DIR), *options],
                                    verbose=args.verbose)
    except (OSError, config.ConfigError, setup.SetupError, AlreadyRunningError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


# Write or preview a backup, stopping services only when types require it.
def backup_command(args, scope: Scope, *, compose: Compose, selected: Sequence[str], steps: list[Step],
                   mcpo_path: Path, export_models: bool) -> int:
    """Write a backup folder, or preview it. Types that save volumes stop the deployment's services first."""
    with (nullcontext() if args.dry_run else project_lock(scope.project_dir / PROJECT_LOCK)):
        # Refuse unavailable types before the executable builds or services stop, also in dry runs.
        transfer.check_backup_types(scope.project_dir, scope.config_dir, selected,
                                    terminal_key=compose.terminal_secret_file(),
                                    skip_terminal_server=args.no_terminal_server)

        if "mcpo" in selected:
            mcpo.read(mcpo_path)

        destination = transfer.backup_path(
            (args.backup_dir or scope.project_dir / scope.settings.backup_dir).resolve(), namespace=scope.namespace)
        stops_services = bool(set(transfer.SERVICE_TYPES) & set(selected))

        if stops_services:
            steps.append(STOP_DEPLOYMENT)
        elif "models" in selected:
            # A model snapshot tolerates the serving backend, not the downloader.
            # Without earlier steps, the stop loads every profile, so an invalid configuration fails first.
            steps.append(STOP_DOWNLOADER if steps else Step(PROFILES, STOP_DOWNLOADER.arguments,
                                                            STOP_DOWNLOADER.description))
        # A checkout builds the executable that the folder carries; other installations need one.

        script = None if scope.system_mode else package_script(scope.project_dir)
        executable = None if script is not None else transfer.release_executable(scope.project_dir)
        skip_mcpo = args.no_mcpo or (scope.settings.mcpo_enabled and not scope.settings.mcpo_include_in_backup
                                    and "mcpo" not in selected)
        skip_web_search = (args.no_web_search or not scope.settings.web_search_enabled
                           or not scope.settings.web_search_include_in_backup)
        # Name the namespace in follow-up commands only when the project's settings select another one.
        followup_name = None if scope.namespace_name == scope.settings.namespace_name else scope.namespace_name

        if args.dry_run:
            print(transfer.report("Backup preview", ("Project", scope.project_dir), ("Deployment", scope.namespace),
                                  ("Folder", destination), ("Contents", ", ".join(selected))))
            print("\nPlanned actions")
            print(f"  Build the standalone executable at {scope.project_dir / DIST_DIR / 'loaf'}" if script
                  else f"  Include the standalone executable {executable}")
            if args.no_terminal_server:
                print("  Exclude the terminal server image, user volume and key")
            elif "images" in selected:
                print("  Include the Open Terminal image if available locally")
            if skip_mcpo:
                print("  Exclude the MCPO image and state")
            if skip_web_search:
                print("  Exclude the web search image")
            for step in steps:
                compose.preview(step)
            if "models" in selected:
                print("  Check saved Modelfiles against the Ollama model store")
        else:
            if "installers" in selected:
                if script is not None:
                    print("Build fallback launcher", file=sys.stderr, flush=True)
                    result = build_executable(scope.project_dir, script, verbose=args.verbose)
                    if result:
                        return result
                    executable = scope.project_dir / DIST_DIR / "loaf"

            # Run the backup's preparatory Compose steps as the bundle is written.
            def prepare_services():
                for step in steps:
                    compose.execute(step, indent="  ")

            hashes = transfer.backup_bundle(
                scope.project_dir, destination, prepare_services, types=selected,
                namespace_name=scope.namespace_name, executable=executable,
                compression_level=scope.settings.compression_level, terminal_key=compose.terminal_secret_file(),
                skip_terminal_server=args.no_terminal_server, config_dir=scope.config_dir,
                skip_mcpo=skip_mcpo,
                skip_web_search=skip_web_search,
                include_mcpo_image=scope.settings.mcpo_enabled,
                managed_images=(*insight.images(scope.settings, scope.namespace),
                                *((login.image_name(scope.namespace),) if scope.settings.login_enabled else ()),
                                # The vLLM image is large, so it comes along only with the vllm type.
                                *((vllm.image_name(scope.namespace),) if "vllm" in selected else ())),
                secret_settings=scope.settings,
                mcpo_definition=mcpo_path,
                mcpo_registry=scope.settings.mcpo_npm_registry,
                system=scope.system_mode,
            )

            print("\n" + transfer.report("Backup complete", ("Folder", destination),
                                         ("Deployment", scope.namespace), ("Contents", ", ".join(selected))),
                  flush=True)
            print("\n" + transfer.file_hashes(hashes, created=True), flush=True)
            print("\nHandle the backup folder securely\n  It contains credentials and WebUI data. "
                  "Restrict access and use an encrypted channel when transferring it.", flush=True)

            if export_models or stops_services:
                resume = next_command(scope.project_dir, scope.override_dir, followup_name, "run", "offline",
                                      system=scope.system_mode)
                print(f"\nResume serving\n  The backup stopped the deployment's services.\n  {resume}",
                      flush=True)

    if args.attach:
        follow_logs(compose, "download" if export_models else "backup", dry_run=args.dry_run)

    return 0


# Describe a restore without opening the archive payload.
def restore_preview(args, scope: Scope, *, archive: transfer.Archive, compose: Compose, selected: Sequence[str],
                    steps: Sequence[Step], adopt_backup: bool, import_models: bool) -> int:
    """Name what restore would check and change, without reading the archive's payload."""
    print(transfer.report("Restore preview", ("Archive", archive.location), ("Project", scope.project_dir),
                          ("Deployment", scope.namespace), ("Contents", ", ".join(selected))))

    actions = []
    if adopt_backup:
        actions.append(f"Move the backup to {scope.project_dir / 'backup'} and make {scope.project_dir} the project")
    actions.append("Check the archive before applying the selected data")

    if archive.skip_terminal_server:
        # The backup was made with --no-terminal-server.
        if "config" in selected:
            actions.append("Disable the terminal server in the restored settings")
        if "webui" in selected:
            actions.append("Remove loaf's saved terminal connection from the restored WebUI data")
    if archive.skip_mcpo:
        actions.append("Disable MCPO in restored settings and remove its managed WebUI connections when selected")
    if not scope.system_mode and "config" not in selected and not project_ready(scope.project_dir, scope.config_dir):
        actions.append(f"Create {scope.config_dir / config.CONFIG_NAME} and the model list in effect")

    print("\nPlanned actions")
    for action in actions:
        print(f"  {action}")
    for step in steps:
        compose.preview(step)

    if adopt_backup and assets.system_deployment_installed():
        print("\n" + system_restore_hint(scope.project_dir))

    if args.attach:
        follow_logs(compose, "offline" if import_models else "restore", dry_run=True,
                    import_definitions=import_models)

    return 0


# Apply a restore, then import saved Modelfiles when requested.
def restore_command(args, scope: Scope, *, archive: transfer.Archive, components, compose: Compose,
                    compose_files: tuple[Path, ...], adopted: Path | None) -> int:
    """Restore the selected types, then import saved Modelfiles when the models type asks for it."""
    with project_lock(scope.project_dir / PROJECT_LOCK):
        restored = transfer.restore(
            scope.project_dir, archive, components, namespace=scope.namespace, settings=scope.settings,
            configuration=(scope.layer_dirs[:-1], scope.config_dir, scope.namespace_name), delete=args.delete,
            system=scope.system_mode, rotate_terminal_key=scope.system_mode or assets.standalone_executable() is None,
            sha256_hex=args.sha256,
        )

        if not scope.system_mode and not project_ready(scope.project_dir, scope.config_dir):
            # A project without settings gets the default ones, like after standalone setup.
            setup.prepare_configuration(scope.config_dir, scope.layer_dirs[:-1],
                                        None if scope.settings.models_file is not None else "models.ini",
                                        hint=False)

        if restored.settings is not None:
            compose = Compose(scope.project_dir, files=compose_files, namespace=scope.namespace,
                              settings=restored.settings, verbose=args.verbose, log_name="restore")

        import_models = "models" in restored.types and (
            compose.settings.import_models if args.import_models is None else args.import_models
        )
        workflow_mode = "offline" if import_models else "restore"
        timeout = args.wait_timeout if args.wait_timeout is not None else compose.settings.wait_timeout

        steps = plan("offline", wait_timeout=timeout, import_definitions=True, cpu=args.cpu,
                     mcpo_server=False, web_search=False) \
            if import_models else []

        if import_models:
            print("\nImport Modelfiles", file=sys.stderr, flush=True)

        for step in steps:
            compose.execute(step, indent="  ")

        print("\n" + transfer.report("Restore complete", ("Archive", archive.location),
                                     ("Project", scope.project_dir), ("Deployment", scope.namespace),
                                     ("Contents", ", ".join(restored.types))), flush=True)
        if archive.skip_terminal_server and restored.settings is not None:
            print("  The backup leaves out the terminal server. The restored settings disable it.", flush=True)

        print_notes(root_terminal_notes(compose.settings))
        if import_models:
            backend = "CPU Ollama" if args.cpu else "GPU Ollama"
            print(f"\nModelfiles\n  Import complete. {backend} is ready. Open WebUI is stopped.", flush=True)

        # Name the namespace only when the project's settings would select another one.
        followup_name = None if scope.namespace_name == compose.settings.namespace_name else scope.namespace_name
        key = config.terminal_secret_path(scope.project_dir, compose.settings.terminal_server_secret_file)
        if compose.settings.terminal_server_enabled and not key.exists():
            # offline would stop at the missing terminal key, which setup creates on request.
            followup = next_command(scope.project_dir, scope.override_dir, None, "setup", "terminal-server-key",
                                    system=scope.system_mode)
        else:
            followup = next_command(scope.project_dir, scope.override_dir, followup_name, "run", "offline",
                                    *(("--cpu",) if args.cpu else ()), system=scope.system_mode)

        print(f"\nNext step\n  {followup}", flush=True)
        if adopted is not None and assets.system_deployment_installed():
            print("\n" + system_restore_hint(adopted), flush=True)

    if args.attach:
        follow_logs(compose, workflow_mode, dry_run=args.dry_run, import_definitions=import_models)

    return 0


# Print deployment settings, readiness and containers.
def status_command(args, scope: Scope, *, compose: Compose, steps: Sequence[Step]) -> int:
    """Report the deployment's settings, readiness and containers."""
    if args.dry_run:
        execute_plan(compose, steps, lock_path=scope.project_dir / PROJECT_LOCK, dry_run=True)
        gpu_check = "" if args.cpu else ", GPU access"
        print(f"Check Compose version, local images{gpu_check}, volumes and WebUI host ports")
    else:
        print(f"Deployment  {compose.project_name}", flush=True)
        print(f"Project     {scope.project_dir}", flush=True)
        print(f"WebUI URL   {scope.settings.webui_url()}", flush=True)
        report_settings(scope.layer_dirs, scope.project_dir / ".env" if scope.settings.docker_env_enable else None)

        ready = readiness.check(compose, cpu=args.cpu)
        print("\nContainers across all profiles", flush=True)

        for step in steps:
            compose.execute(step)

        print(f"\nPreflight {'passed' if ready else 'failed'}.", flush=True)
        if not ready:
            return 1

    if args.attach:
        follow_logs(compose, args.mode, dry_run=args.dry_run)

    return 0


# One credential, where it lives, its value and any caveat.
@dataclass(frozen=True)
class LoginSecret:
    label: str
    where: str
    value: str | None
    note: str = ""


# Read a KEY=value entry, or the whole key file when key is None.
def read_secret_value(path: Path, key: str | None) -> str | None:
    """One value from a KEY=value secret file, or the whole file for a key file; None when it is missing."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None

    if key is None:
        return text.strip() or None

    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if separator and name.strip() == key:
            return value.strip() or None

    return None


# Collect the credentials a person needs to sign in.
def login_secrets(settings: config.Settings, project: Path) -> list[LoginSecret]:
    """The secrets a person needs to sign in, with the file and key that hold each one."""
    entries = []

    if settings.login_enabled:
        path = login.secret_file(settings, project)
        missing = "" if path.is_file() else "missing; run loaf setup login-key"
        for label, key in (
            ("Rauthy administrator password", "ADMIN_PASSWORD"),
            ("Open WebUI OIDC client secret", "OPEN_WEBUI_SECRET"),
            ("OpenLIT OIDC client secret", "OPENLIT_SECRET"),
        ):
            entries.append(LoginSecret(label, f"{path} ({key})", read_secret_value(path, key), missing))
    else:
        entries.append(LoginSecret("Open WebUI administrator", "Open WebUI at the first sign-up", None,
                                   "Open WebUI creates its administrator at the first sign-up."))
        if insight.enabled(settings, "openlit"):
            path = insight.secret_file(settings, project, "openlit")
            password = read_secret_value(path, "LOAF_OPENLIT_ADMIN_PASSWORD")
            entries.append(LoginSecret(
                "OpenLIT administrator password",
                f"{path} (LOAF_OPENLIT_ADMIN_PASSWORD)", password,
                "" if password else "missing; run loaf setup insight-key"))

    if settings.terminal_server_enabled:
        path = config.terminal_secret_path(project, settings.terminal_server_secret_file)
        entries.append(LoginSecret("Terminal server key", str(path), read_secret_value(path, None),
                                   "" if path.is_file() else "missing; run loaf setup terminal-server-key"))

    return entries


# Show secret locations, and values only after explicit consent.
def secrets_command(args, scope: Scope) -> int:
    """Show where the login secrets are; with -v, print their values after confirmation."""
    settings = scope.settings
    show_values = args.verbose >= 1
    if args.allow_secrets_printing and not show_values:
        raise config.ConfigError("--allow-secrets-printing needs -v to print secret values.")

    entries = login_secrets(settings, scope.project_dir)

    if show_values and not args.allow_secrets_printing:
        if not sys.stdin.isatty():
            print("Refusing to print secret values without --allow-secrets-printing.", file=sys.stderr)
            return 1
        print("Show server secrets? This prints secret values to the terminal. [y/N] ", end="", file=sys.stderr,
              flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            print("Secret values not printed; showing where they are.", file=sys.stderr)
            show_values = False

    print(f"Deployment  {scope.namespace}", flush=True)
    if settings.login_enabled:
        print(f"Login       {login.url(settings)} ({login.admin_email(settings)})", flush=True)

    width = max((len(entry.label) for entry in entries), default=0)
    if show_values:
        value_width = max((len(entry.value or "missing") for entry in entries), default=0)
        print(f"\n{'Secret':<{width}}  {'Value':<{value_width}}  Where", flush=True)
        for entry in entries:
            value = entry.value or "missing"
            print(f"{entry.label:<{width}}  {value:<{value_width}}  {entry.where}", flush=True)
            if entry.note:
                print(f"{'':<{width}}  {'':<{value_width}}  {entry.note}", flush=True)
    else:
        print(f"\n{'Secret':<{width}}  Where", flush=True)
        for entry in entries:
            print(f"{entry.label:<{width}}  {entry.where}", flush=True)
            if entry.note:
                print(f"{'':<{width}}  {entry.note}", flush=True)

    return 0


# Collect every profile that the insight lifecycle may load.
def insight_profiles(settings: config.Settings) -> tuple[str, ...]:
    profiles = (*PROFILES, insight.PROFILE)
    if settings.terminal_server_enabled:
        profiles += (deployment.TERMINAL_PROFILE,)
    if settings.mcpo_enabled:
        profiles += (mcpo.PROFILE,)
    if settings.web_search_enabled:
        profiles += (websearch.PROFILE,)
    if settings.login_enabled:
        profiles += (login.PROFILE,)

    return profiles


# Fail with setup guidance unless research is enabled.
def require_research(scope: Scope) -> None:
    if not research.active(scope.settings):
        raise research.ResearchError(
            "Research is disabled. Set [research] enabled = true or manual, create the key with "
            + next_command(scope.project_dir, scope.override_dir, None, "setup", "research-key",
                           system=scope.system_mode)
            + ", then apply it to the serving profile with loaf run offline or loaf run online.")


# Validate the research key and the secret files of the selected dashboards.
def check_profile_files(compose: Compose, setup_hint: Callable[[str], str], *modes: str) -> None:
    """Check the research key, with research on, and the secret file of the enabled OpenLIT before
    Docker runs; setup_hint names the command that creates a setup part's file."""
    if research.active(compose.settings):
        if not compose.research_secret_file().exists():
            raise FileNotFoundError(f"Research key file is missing: {compose.research_secret_file()}. Create it with: "
                                    + setup_hint("research-key"))
        config.read_research_secret(compose.research_secret_file())

    for name, path in insight.secret_files(compose.settings, compose.project_dir).items():
        if modes and insight.mode(compose.settings, name) not in modes:
            continue
        if not path.exists():
            raise FileNotFoundError(f"Insight secret file is missing: {path}. Create it with: "
                                    + setup_hint("insight-key"))
        insight.read_secrets(path, name)


# Whether the research controller container is running.
def controller_running(compose: Compose) -> bool:
    step = Step((insight.PROFILE,), ("ps", "--status", "running", "--services", research.SERVICE))
    environment = compose.environment(compose.variables(step))

    return research.SERVICE in docker_query(compose.command(step), environment, compose.project_dir).split()


# Name the setup command that creates one setup part's files.
def setup_hint(scope: Scope) -> Callable[[str], str]:
    return lambda part: next_command(scope.project_dir, scope.override_dir, None, "setup", part,
                                     system=scope.system_mode)


# Fail unless exactly one serving profile runs, with the research dispatcher.
def require_dispatcher(scope: Scope, compose: Compose) -> None:
    state = serving_state(compose)

    if len(state.profiles) != 1:
        raise research.ResearchError(
            ("Both serving profiles have running containers. " if state.profiles else "No serving profile runs. ")
            + "Start one first: " + next_command(scope.project_dir, scope.override_dir, None, "run", "offline",
                                                 system=scope.system_mode))

    serving = state.profiles[0]

    try:
        docker_query(compose.command(research.dispatcher_check(serving)),
                     compose.environment(compose.variables()), compose.project_dir)
    except DockerQueryError as exc:
        raise research.ResearchError(
            f"The {serving} Ollama container has no research dispatcher ({exc}). It started before [research] "
            f"enabled = true, or from an image without the research hook: run loaf build, then loaf run "
            f"{serving}.") from exc


# Start, recreate or stop the insight profile without touching serving.
def insight_lifecycle(args, scope: Scope, compose: Compose, action: str, *, timeout: int,
                      remove_containers: bool) -> int:
    """Start, recreate or stop only the insight profile; the serving containers stay as they are. With research on,
    the controller and the collector need the research dispatcher of a running serving profile."""
    lock_path = scope.project_dir / PROJECT_LOCK
    start = insight.services(scope.settings, "true", "manual")
    with_research = research.active(scope.settings)

    if action != "stop" and not start:
        raise research.ResearchError(
            "No insight service is enabled. Set enabled = manual in [insight.openlit] or "
            "[insight.telemetry], or in [research.controller] with [research] enabled = true or manual.")

    steps = insight.lifecycle_steps(action, wait_timeout=timeout, remove_containers=remove_containers, start=start)
    # The first step loads every profile of the deployment, so an invalid configuration fails before any change.
    steps[0] = Step(insight_profiles(scope.settings), steps[0].arguments, steps[0].description)

    if action == "stop":
        execute_plan(compose, steps, lock_path=lock_path, dry_run=args.dry_run)
        if not args.dry_run:
            print("The insight services are stopped" + ("; active research runs were cancelled." if with_research
                                                         else "."), flush=True)
        return 0

    check_profile_files(compose, setup_hint(scope))

    if args.dry_run:
        if with_research:
            print("A real run first checks that a serving profile runs with the research dispatcher.")
        execute_plan(compose, steps, lock_path=lock_path, dry_run=True)
        return 0

    with project_lock(lock_path):
        if with_research:
            require_dispatcher(scope, compose)
        execute_plan(compose, steps, lock_path=None)

    print_ready("Insight is ready", insight.ready_entries(scope.settings, "true", "manual"))
    print_notes(insight.dashboards_notes(scope.settings))

    if research.SERVICE in start:
        print("Next: " + next_command(scope.project_dir, scope.override_dir, None, "research", "submit",
                                      "adapter-margin", "--wait", system=scope.system_mode), flush=True)

    if args.attach:
        compose.execute(Step((insight.PROFILE,), ("logs", "--follow", "--tail", "0", *start)))

    return 0


# Proxy one research command into the controller container.
def research_client(args, scope: Scope, compose: Compose, command: str, operand: str | None) -> int:
    """Run one research command in the controller; manifests travel on standard input, exports on output."""
    require_research(scope)

    if not controller_running(compose):
        raise research.ResearchError("The research controller is not running. Start it with: " + next_command(
            scope.project_dir, scope.override_dir, None, "run", "insight", system=scope.system_mode))

    arguments, stdin = [], None
    if command == "submit":
        path = Path(operand)
        if path.suffix == ".json" or path.is_file():
            with path.open("rb") as source:
                stdin = source.read(1024 * 1024 + 1)
            arguments = ["-"]
        elif config.RESEARCH_NAME.fullmatch(operand):
            arguments = [operand]
        else:
            raise research.ResearchError(f"{operand} is neither a manifest file nor a staged experiment name.")
    elif operand is not None:
        arguments = [operand]

    if args.wait:
        arguments.append("--wait")
    if command == "export" and args.with_raw:
        arguments.append("--raw")

    step = research.client_step(command, *arguments)
    if compose.verbose >= 2:
        compose.trace(step)

    environment = compose.environment(compose.variables(step))
    if command != "export":
        return subprocess.run(compose.command(step), cwd=compose.project_dir, env=environment, input=stdin,
                              check=False).returncode

    output = (args.output or Path(f"{operand}.tar.gz")).absolute()
    with NamedTemporaryFile(dir=output.parent, prefix=f".{output.name}.", delete=False) as pending:
        result = subprocess.run(compose.command(step), cwd=compose.project_dir, env=environment, stdout=pending,
                                check=False)

    if result.returncode:
        Path(pending.name).unlink(missing_ok=True)
        return result.returncode
    Path(pending.name).chmod(0o600)
    os.replace(pending.name, output)
    print(f"Wrote {output}" + (" with the raw runner responses." if args.with_raw else "."), flush=True)

    return 0


# Parse arguments, validate the workflow and dispatch to a command.
def main(argv: Sequence[str] | None = None, *, verify_code: str | None = None) -> int:
    # Only full option names: a prefix such as --all must not select --allow-root.
    parser = ArgumentParser(prog="loaf", usage=CLI_USAGE, add_help=False, allow_abbrev=False)
    parser.add_argument("mode", nargs="?")
    parser.add_argument("arguments", nargs="*")
    add_options(parser)
    args = parser.parse_intermixed_args(argv)

    # Package builds use a source checkout. Restore can explicitly adopt the current directory.
    system_mode = args.system or (
        assets.debian_package() and args.mode != "package" and args.project_dir is None
        and args.config_dir is None and not args.with_project
    )
    if verify_code:
        from . import signing

        signature_project = (args.project_dir or Path.cwd()).resolve()
        if not signing.check(verify_code, project=signature_project, config_dir=args.config_dir,
                             system=system_mode):
            return 1

    for flag, replacement in RENAMED_OPTIONS.items():
        if getattr(args, f"renamed_{flag[2:].replace('-', '_')}"):
            parser.error(f"{flag} is now {replacement}.")
    if args.renamed_link_docker_project:
        parser.error(NO_DOCKER_PROJECT)

    if args.mode is not None and args.mode not in COMMAND_HELP:
        if args.mode in SERVING:
            parser.error(f"loaf {args.mode} is now loaf run {args.mode}.")
        parser.error(f"argument mode: invalid choice: {args.mode!r} (choose from {', '.join(COMMAND_HELP)})")

    serving = None
    integration = None
    docker_command = None
    docker_types = ()
    completion_command = None
    research_command = None
    research_operand = None
    targets = ()
    components = None
    setup_selection = None

    # Resolve a part selection and turn validation errors into parser errors.
    def selection(words, parts, label, aliases=()):
        try:
            return Selection(words, parts, label=label, aliases=aliases)
        except ValueError as exc:
            parser.error(str(exc))

    if args.mode in INSTALL_MODES:
        for word in args.arguments:
            if word.lstrip("+-") in RENAMED_PARTS:
                parser.error(f"setup part {word.lstrip('+-')} is now {RENAMED_PARTS[word.lstrip('+-')]}.")
        if "link-docker-project" in args.arguments:
            parser.error(NO_DOCKER_PROJECT)
        setup_selection = selection(args.arguments, SETUP_PARTS, "setup part", ("all",))

    if args.mode in TRANSFER_MODES:
        try:
            components = transfer.type_selection(args.arguments)
        except transfer.TransferError as exc:
            parser.error(str(exc))

    docs_name = args.arguments[0] if args.mode == "docs" and len(args.arguments) == 1 else None
    if args.mode == "integration" and args.arguments:
        if len(args.arguments) != 1 or args.arguments[0] not in INTEGRATION_HELP:
            parser.error(f"invalid choice for integration. Choose from {', '.join(INTEGRATION_HELP)}.")
        integration = args.arguments[0]
    elif args.mode == "docker" and args.arguments:
        docker_command, *docker_types = args.arguments
        if docker_command not in DOCKER_HELP:
            parser.error("invalid docker command. Use ps or rm.")
        if docker_command == "ps" and docker_types:
            parser.error("docker ps takes no arguments. See 'loaf docker ps --help'.")
        if docker_command == "rm" and docker_types:
            docker_types = selection(docker_types, resources.KINDS, "resource type", ("all",)).resolve(
                resources.KINDS, aliases={"all": resources.KINDS})
    elif args.mode == "completion" and args.arguments:
        if len(args.arguments) != 1 or args.arguments[0] not in COMPLETION_HELP:
            parser.error("invalid completion command. Use install, remove or print.")
        completion_command = args.arguments[0]
    elif args.mode in ("run", "stop", "restart") and args.arguments:
        if len(args.arguments) != 1 or args.arguments[0] not in (*SERVING, insight.PROFILE):
            parser.error(f"{args.mode} takes one profile: offline, online or insight.")
        serving = args.arguments[0]
    elif args.mode == "research" and args.arguments:
        research_command, *operands = args.arguments
        if research_command not in RESEARCH_HELP:
            parser.error(f"invalid research command. Use {', '.join(RESEARCH_HELP)}.")
        if not args.help and len(operands) != (1 if research.COMMANDS[research_command] else 0):
            parser.error(f"research {research_command} takes "
                         + (research.COMMANDS[research_command] if research.COMMANDS[research_command] else "no arguments")
                         + f". See 'loaf research {research_command} --help'.")
        research_operand = operands[0] if operands else None
    elif args.mode == "package":
        if args.reset_version_counter:
            if args.arguments or args.full_licenses or args.default_config_dir is not None:
                parser.error("Use --reset-version-counter without package targets or build options.")
        else:
            targets = selection(args.arguments, PACKAGE_TARGETS, "package target").resolve(PACKAGE_TARGETS)
            if not targets:
                parser.error("No package targets selected.")
    elif args.mode == "download":
        download_selection = selection(args.arguments, DOWNLOAD_PARTS, "download part")
        if "models" not in download_selection.resolve(DOWNLOAD_PARTS) and (
                args.models_file is not None or args.wait_timeout is not None or args.attach):
            parser.error("--models-file, --wait-timeout and --attach require the models part of download.")
    elif components is None and args.arguments and args.mode not in INSTALL_MODES and docs_name is None:
        if args.arguments[0] in INTEGRATION_HELP:
            parser.error("Use the integration name with loaf integration.")
        parser.error(f"Unexpected arguments for {args.mode}. See 'loaf {args.mode} --help'.")

    if args.help:
        show_help(args.mode, integration or docker_command or completion_command or research_command)
    if args.version:
        if args.mode is not None:
            parser.error("--version takes no command. Use loaf version for the installation details.")
        print(f"loaf {assets.release_version()}")
        return 0

    if args.mode is None:
        folder = (args.project_dir or Path.cwd()).resolve()
        if not args.system and transfer.is_bundle(folder):
            print(f"loaf: error: A command is required.\n{backup_folder_hints(folder)}", file=sys.stderr)
            return 2
        parser.error("A command is required. See 'loaf --help'.")

    if args.mode == "integration" and integration is None:
        parser.error(f"integration requires a name: {', '.join(INTEGRATION_HELP)}.")
    if args.mode == "run" and serving is None:
        parser.error("run requires a profile: offline, online or insight.")
    if args.mode == "restart" and serving is None and args.dry_run:
        parser.error("A dry run cannot ask Docker which profile serves. Name offline or online.")
    if args.mode == "docker" and docker_command is None:
        parser.error("docker requires a command: ps or rm.")
    if args.mode == "completion" and completion_command is None:
        parser.error("completion requires a command: install, remove or print.")
    if args.mode == "research" and research_command is None:
        parser.error(f"research requires a command: {', '.join(RESEARCH_HELP)}.")

    if args.wait and research_command not in ("submit", "reproduce"):
        parser.error("--wait is only supported by research submit and research reproduce.")
    if (args.output is not None or args.with_raw) and research_command != "export":
        parser.error("--output and --with-raw are only supported by research export.")
    if args.mode == "research" and args.dry_run:
        parser.error("research commands talk to the running controller. Omit --dry-run.")

    if docker_command == "rm" and not docker_types:
        parser.error("docker rm requires one or more types: all, containers, images, volumes or networks.")
    if docker_command == "ps" and args.dry_run:
        parser.error("docker ps changes nothing. Omit --dry-run.")
    if args.force and docker_command != "rm" and not (args.mode == "clean" and args.full) \
            and args.mode not in INSTALL_MODES:
        parser.error("--force is only supported by setup, docker rm and clean --full.")

    editor_integration = integration in ("continue", "kilo")
    named = (transfer.expand_types(components, mcpo_available=True, research_available=True, insight_available=True,
                                   login_available=True, defaults=transfer.TYPES)
             if components is not None and args.arguments else ())

    # Named types decide these options before any backup is searched; the defaults are checked later.
    if args.mode == "backup" and args.export_models and named and "models" not in named:
        parser.error("--export requires the models type.")
    if args.mode == "restore" and named and "models" not in named:
        if args.delete:
            parser.error("--delete applies to the models type of restore.")
        if args.import_models:
            parser.error("--import requires the models type.")
    if args.remove_containers is not None and args.mode != "stop":
        parser.error("--no-remove-containers is only supported by stop.")
    remove_containers = args.remove_containers is not False

    if args.verify and args.mode != "backup":
        parser.error("--verify is only supported by backup.")
    if args.verify and args.arguments:
        parser.error("--verify checks the whole archive. Omit the types.")
    if args.sha256 is not None and args.mode != "restore" and not args.verify:
        parser.error("--sha256 is only supported by restore and backup --verify.")
    if args.no_terminal_server and (args.mode != "backup" or args.verify):
        parser.error("--no-terminal-server is only supported when creating a backup.")
    if args.no_mcpo and (args.mode != "backup" or args.verify):
        parser.error("--no-mcpo is only supported when creating a backup.")
    if args.no_web_search and (args.mode != "backup" or args.verify):
        parser.error("--no-web-search is only supported when creating a backup.")

    if args.delete and args.mode != "restore":
        parser.error("--delete is only supported by restore, for the models type.")
    if args.cpu and args.mode not in ("run", "restart", "status", "restore", "test") and integration != "systemd":
        parser.error("--cpu is only supported by run, restart, status, restore, test and integration systemd.")
    if args.with_apt_repos and args.mode not in ("build", "upgrade"):
        parser.error("--with-apt-repos is only supported by build and upgrade.")

    if args.badges and args.mode != "test":
        parser.error("--badges is only supported by test.")
    if args.check_deps and args.mode != "test":
        parser.error("--check-deps is only supported by test.")
    if args.check_deps and args.badges:
        parser.error("--check-deps does not run tests, so it cannot update badges.")

    if args.full and args.mode != "clean":
        parser.error("--full is only supported by clean.")
    if args.full_licenses and args.mode != "package":
        parser.error("--full-licenses is only supported by package.")
    if args.default_config_dir is not None and args.mode != "package":
        parser.error("--default-config-dir is only supported by package.")
    if args.reset_version_counter and args.mode != "package":
        parser.error("--reset-version-counter is only supported by package.")

    if args.backup_dir is not None and args.mode not in TRANSFER_MODES:
        parser.error("--backup-dir is only supported by backup and restore.")
    if args.attach and (args.verify or args.mode not in (*COMPOSE_COMMANDS, *TRANSFER_MODES)):
        parser.error("--attach is available for Compose and transfer commands.")

    if args.with_project:
        if args.mode != "restore":
            parser.error("--with-project is only supported by restore.")
        if args.system or args.project_dir is not None:
            parser.error("--with-project selects the current directory. Omit --system and --project-dir.")
        args.project_dir = Path.cwd()

    if args.system and (args.project_dir is not None or args.config_dir is not None):
        parser.error("--system selects the installed deployment. Omit --project-dir and --config-dir.")
    unexpected = any(value is not None for value in (
        args.config_dir, args.namespace_name, args.models_file, args.backup_dir, args.archive,
        args.export_models, args.import_models, args.wait_timeout,
    ))

    if args.mode in PROJECTLESS_COMMANDS:
        return projectless_command(args, parser, completion_command=completion_command, docs_name=docs_name,
                                   unexpected=unexpected)

    if args.mode == "test":
        if args.dry_run or args.namespace_name is not None:
            parser.error("test supports --system, --project-dir, --config-dir, -v, --cpu, --badges and --check-deps.")
        if args.system and not assets.debian_package() and assets.system_deployment_installed():
            arguments = sys.argv[1:] if argv is None else argv
            try:
                return subprocess.run([str(assets.SYSTEM_LAUNCHER), *arguments], check=False).returncode
            except OSError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            except KeyboardInterrupt:
                return 130
        tests_project = assets.SYSTEM_TEST_SOURCE if system_mode else (args.project_dir or Path.cwd()).resolve()
        tests_dir = tests_project / TESTS_DIR
        if not tests_dir.is_dir():
            parser.error(f"No tests directory at {tests_dir}. Run test from the source checkout or use --project-dir.")
        if assets.debian_package() and not system_mode and (
                (tests_project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
                or (tests_project / ".venv").is_dir()):
            return run_debian_checkout_test_command(tests_project, sys.argv[1:] if argv is None else argv)

    if args.force and setup_selection is not None and (
            not setup_selection.operations or not setup_selection.operations[0][0]
            or (True, "all") in setup_selection.operations):
        # Replacing settings or guides needs the part named, so a plain setup never discards them.
        parser.error("--force replaces only what the parts named on the command line would keep. Name the parts "
                     "instead of all, for example: loaf setup "
                     + ("terminal-server-key" if system_mode else "config") + " --force")

    adopt_backup = False
    if system_mode:
        project_dir = assets.system_directories()[1]
        if not project_dir.is_dir():
            print(f"Error: The system deployment directory {project_dir} is missing. "
                  "Install the Debian package, or omit --system.", file=sys.stderr)
            return 1
    else:
        project_dir = (args.project_dir or Path.cwd()).resolve()
        # Setup and restore make a backup folder they run in the project; other commands need a project.
        adopt_backup = transfer.is_bundle(project_dir) and not args.verify
        if adopt_backup and args.project_dir is None and assets.system_deployment_installed():
            print(system_restore_hint(project_dir), file=sys.stderr)
            return 2
        if adopt_backup and args.mode not in (*INSTALL_MODES, "restore"):
            print(f"loaf: error: {args.mode} needs a project.\n{backup_folder_hints(project_dir)}", file=sys.stderr)
            return 2
        owner = foreign_owner(project_dir)
        if owner is not None and not args.allow_root and not args.dry_run and args.mode not in READ_ONLY_COMMANDS \
                and docker_command != "ps":
            print(f"Error: {project_dir} belongs to UID {owner}. Run loaf as that user, a member of the docker group, "
                  "or add --allow-root to let root create files there that the user cannot change.", file=sys.stderr)
            return 1

    if args.mode in ("package", "clean"):
        return package_or_clean_command(args, parser, project_dir=project_dir, system_mode=system_mode,
                                        targets=targets, unexpected=unexpected)

    # Every installation uses its own deployment files; the project holds settings and data.
    compose_file = assets.DATA_DIR / "compose.yml"
    defaults_dir = assets.config_dir()
    if system_mode:
        # The system deployment's own settings are its top layer.
        config_dir = config.system_directory() or assets.system_directories()[0]
        layer_dirs = (defaults_dir, config_dir)
    else:
        config_dir = args.config_dir.resolve() if args.config_dir else project_dir / "config"
        layer_dirs = ()
    if args.config_dir is not None and not config_dir.is_dir() and args.mode not in INSTALL_MODES:
        parser.error(f"Configuration directory does not exist: {config_dir}.")

    # Outside a source checkout, setup prepares a deployment: the standalone executable, or a wheel-installed loaf.
    source_checkout = (project_dir / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
    standalone_setup = (args.mode in INSTALL_MODES and (setup.bundled_release() is not None or not source_checkout)
                        and not system_mode)
    setup_parts = ()
    installation = "system" if system_mode else "standalone" if standalone_setup else "checkout"
    if setup_selection is not None:
        defaults = INSTALLATION_PARTS[installation]
        if source_checkout:
            # A source checkout carries its own guides.
            defaults = tuple(part for part in defaults if part != "docs")
        available = (*defaults, *NAMED_PARTS[installation])
        setup_parts = setup_selection.resolve(defaults, aliases={"all": defaults})
        if unavailable := [part for part in setup_parts if part not in available]:
            hint = " It carries its own guides in docs/." if "docs" in unavailable and source_checkout else ""
            parser.error(f"setup {' '.join(unavailable)} does not apply to {INSTALLATION_NAMES[installation]}.{hint} "
                         f"Its parts are {', '.join(available)}.")
        if system_mode and args.archive is not None:
            parser.error("The Debian package prepares the system deployment. Omit --archive, "
                         "or select a project with --project-dir.")

    if args.repository_dir is not None and "apt-repository" not in setup_parts:
        parser.error("--repository-dir requires the setup part apt-repository.")
    if args.backup_dir is not None and args.archive is not None:
        parser.error("Use either --backup-dir or --archive.")
    if args.archive is not None and args.mode != "restore" and not (args.verify or standalone_setup):
        parser.error("--archive is for standalone setup, restore or backup --verify.")

    archive = None
    try:
        layer_dirs = layer_dirs or config.layers(defaults_dir, config_dir)
        settings = config.load(*layer_dirs, system=system_mode, namespace_name=args.namespace_name)
        namespace_name = settings.namespace_name if args.namespace_name is None else args.namespace_name
        namespace = config.namespace(namespace_name)
        if args.mode == "restore" or args.verify or standalone_setup or "terminal-server-key" in setup_parts:
            # An explicit archive, else the backup folder this runs in or from, else the newest backup.
            selection = args.archive if args.archive is None or transfer.stream_source(args.archive) \
                else args.archive.resolve()
            if standalone_setup and selection is not None and transfer.stream_source(selection):
                parser.error("Setup reads a backup more than once. Save the piped archive to a file first.")
            if selection is None and args.backup_dir is None:
                selection = project_dir if adopt_backup else transfer.find_bundle(Path.cwd(), None)
            if selection is None and (args.mode == "restore" or args.verify):
                backup_dir = (args.backup_dir or project_dir / settings.backup_dir).resolve()
                selection = transfer.latest_backup(backup_dir, namespace=namespace)
                if selection is None:
                    others = sorted(path for path in backup_dir.iterdir() if transfer.is_bundle(path)) \
                        if backup_dir.is_dir() else []
                    hint = (f"It holds backups of other namespaces. Select one with --archive, for example "
                            f"--archive {display_command([str(others[-1])])}." if others
                            else "Use --backup-dir or --archive.")
                    raise transfer.TransferError(f"No backup found in {backup_dir}. {hint}")
            if selection is not None:
                archive = transfer.open_archive(selection, minimum=settings.backup_version_min,
                                                verify_launcher=not args.dry_run)
                if args.namespace_name is None or args.namespace_name == archive.namespace_name:
                    namespace_name = archive.namespace_name
                    namespace = config.namespace(namespace_name)

        selected = ()
        # Default backup contents follow the services enabled in the loaded settings.
        if args.mode == "backup" and not args.verify:
            terminal = settings.terminal_server_enabled and not args.no_terminal_server
            mcpo_available = settings.mcpo_enabled and not args.no_mcpo
            defaults = (transfer.default_backup_types(
                project_dir, terminal=terminal and settings.terminal_server_include_in_backup,
                mcpo_enabled=mcpo_available and settings.mcpo_include_in_backup,
                managed=(*research.backup_types(settings), *insight.backup_types(settings)),
                login_enabled=settings.login_enabled and settings.login_include_in_backup,
                vllm_enabled=settings.vllm_enabled and settings.vllm_include_in_backup)
                if not components.operations or not components.operations[0][0] else ())
            selected = transfer.expand_types(components, terminal_available=terminal,
                                             mcpo_available=mcpo_available,
                                             research_available=research.active(settings),
                                             insight_available=any(insight.enabled(settings, name) for name in insight.DASHBOARDS),
                                             login_available=settings.login_enabled,
                                             vllm_available=settings.vllm_enabled, defaults=defaults)
            if args.no_terminal_server and "terminal" in selected:
                parser.error("--no-terminal-server leaves out the terminal type. Omit one of them.")
            if args.no_mcpo and "mcpo" in selected:
                parser.error("--no-mcpo leaves out the mcpo type. Omit one of them.")
        elif args.mode == "restore":
            # Restore always has an archive by now: a missing backup ended above, also in dry runs.
            selected = transfer.requested_types(archive, components)
        if archive is not None and args.namespace_name is not None and args.namespace_name != archive.namespace_name:
            if not (args.mode == "restore" and set(selected) <= set(transfer.PORTABLE_TYPES)):
                raise transfer.TransferError(
                    f"The backup is of namespace {config.namespace(archive.namespace_name)}. Select the matching "
                    f"--namespace, or restore only {', '.join(transfer.PORTABLE_TYPES)} into another namespace.")
    except (OSError, transfer.TransferError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except config.ConfigError as exc:
        parser.error(str(exc))
    except ValueError as exc:
        parser.error(f"--namespace: {exc}.")

    backup_models = args.mode == "backup" and "models" in selected
    restore_models = args.mode == "restore" and "models" in selected
    if args.delete and not restore_models:
        parser.error("--delete applies to the models type of restore.")
    if args.export_models is not None and (args.mode != "backup" or args.verify):
        parser.error("--export/--no-export are only supported when creating a backup.")
    if args.export_models and not backup_models:
        parser.error("--export requires the models type.")
    if args.import_models is not None and args.mode != "restore":
        parser.error("--import/--no-import are only supported by restore.")
    if args.import_models and not restore_models:
        parser.error("--import requires the models type.")
    # Fall back to the configured export/import defaults when the flags are absent.
    export_models = backup_models and (
        settings.export_models if args.export_models is None else args.export_models
    )
    import_models = restore_models and (
        settings.import_models if args.import_models is None else args.import_models
    )
    # run and restart plan against the named serving profile.
    workflow_mode = serving if args.mode in ("run", "restart") else args.mode
    download_parts = ()
    if args.mode == "download":
        defaults = ("models", *(("mcpo",) if settings.mcpo_enabled else ()),
                    *(("research",) if research.active(settings) else ()),
                    *(("vllm",) if settings.vllm_enabled else ()))
        download_parts = download_selection.resolve(defaults)
        if not download_parts:
            parser.error("No enabled download parts selected.")
        if "models" not in download_parts:
            workflow_mode = None
        if "mcpo" in download_parts and not settings.mcpo_enabled:
            parser.error("The mcpo download part requires [mcpo] enabled = true in config.ini.")
        if "research" in download_parts and not research.active(settings):
            parser.error("The research download part requires [research] enabled = true or manual in config.ini.")
        if "vllm" in download_parts and not settings.vllm_enabled:
            parser.error("The vllm download part requires [vllm] enabled = true in config.ini.")
    if export_models:
        workflow_mode = "download"
    elif import_models:
        workflow_mode = "offline"

    if args.models_file is not None and not export_models and args.mode != "download" and not editor_integration:
        parser.error("--models-file is supported by download, backup --export, integration continue and integration kilo.")
    if args.wait_timeout is not None and workflow_mode not in SERVICES and args.mode != "restart" \
            and not (args.mode == "run" and serving == insight.PROFILE):
        parser.error("--wait-timeout is only supported by commands that start services.")

    if args.with_apt_repos and not settings.terminal_server_enabled:
        parser.error("--with-apt-repos applies to the terminal image, which builds only with [terminal_server] "
                     "enabled = true.")

    if args.mode == "docker":
        override = args.config_dir.resolve() if args.config_dir is not None else None
        with_containers = next_command(project_dir, override, args.namespace_name, "docker", "rm", "containers", *docker_types,
                                       system=system_mode)
        try:
            return docker_resources(docker_command, docker_types, namespace, project_dir / PROJECT_LOCK,
                                    dry_run=args.dry_run, force=args.force, verbose=args.verbose,
                                    with_containers=with_containers)
        except subprocess.CalledProcessError as exc:
            return command_failure(exc)
        except (OSError, ValueError, AlreadyRunningError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("Interrupted.", file=sys.stderr)
            return 130

    if args.mode == "test":
        if args.check_deps:
            namespace = config.namespace(settings.namespace_name)
            python = testdeps.test_python(project_dir, system_mode)
            return 0 if testdeps.print_suites(testdeps.check(namespace, settings, python=python),
                                              verbose=args.verbose) else 1
        # A child isolates suite imports. Require a nonempty suite on every
        # supported Python version.
        runtime_dir = project_dir / "tests" if system_mode else setup.data_path(project_dir, Path("dist/tests"))
        log_file = runtime_dir / "test.log" if settings.log_file is None else project_dir / settings.log_file
        python = Path(sys.executable)
        if system_mode and setup.system_test_environment(project_dir).exists():
            try:
                environment = setup.venv_python(setup.trusted_system_test_environment(project_dir))
                if environment.is_file():
                    python = environment
            except (OSError, setup.SetupError) as exc:
                print(f"Using system Python for the tests. {exc}", file=sys.stderr)
        command = [str(python), "-IB", "-c", TEST_RUNNER, str(Path(__file__).resolve().parents[1]), str(tests_dir),
                   str(int(args.verbose)), str(int(args.badges)), str(runtime_dir),
                   str(runtime_dir if system_mode else project_dir), str(log_file)]
        env = dict(os.environ)
        for flag in config.TEST_FLAGS:
            env.setdefault(flag.upper(), "1" if getattr(settings, flag) else "0")
        # The GPU model workflow serves on the configured GPU runtime; exported variables take precedence.
        for variable, value in (("GPU_BACKEND", settings.gpu_backend), ("GPU_PLATFORM", settings.gpu_platform),
                                ("ROCDXG_DIR", str(settings.rocdxg_dir))):
            env.setdefault(variable, value)
        if args.cpu:
            env.update(RUN_DOCKER_TESTS="1", RUN_CPU_TESTS="1", RUN_GPU_TESTS="0")
        try:
            return subprocess.run(command, cwd=tests_project,
                                  check=False, env=env).returncode
        except OSError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 130

    if integration == "tether":
        print(integrations.TETHER_INSTRUCTIONS, end="")
        return 0
    if integration in integrations.REVERSE_PROXIES:
        if args.dry_run or args.namespace_name is not None:
            parser.error(f"integration {integration} prints a configuration. Omit --dry-run and --namespace.")
        dashboards, notes = insight.proxy_sites(settings)
        print(integrations.reverse_proxy_config(integration, [*login.proxy_sites(settings), *dashboards], notes),
              end="")
        return 0

    # Only the model and volume types stop and inspect Compose services.
    compose_types = {"models", *transfer.SERVICE_TYPES}
    if not (editor_integration or args.verify or (args.mode == "backup" and not compose_types & set(selected))
            or args.mode in (*INSTALL_MODES, "restore") or system_mode or project_ready(project_dir, config_dir)):
        message = (f"{project_dir} has no settings in {config_dir}. Run loaf setup there, or select a project "
                   "with --project-dir.")
        if args.project_dir is None and args.config_dir is None and assets.system_deployment_installed():
            original = sys.argv[1:] if argv is None else argv
            command = display_command([str(assets.SYSTEM_LAUNCHER), "--system", *original])
            message += f" For the Debian deployment, run {command}."
        parser.error(message)

    # restart, and stop PROFILE with the terminal server, ask Docker what runs. A real run asks and plans under the
    # project lock, so that a concurrent loaf command cannot change the answer before the steps run.
    ask_docker = not args.dry_run and serving != insight.PROFILE and (args.mode == "restart" or (
        args.mode == "stop" and serving is not None
        and (settings.terminal_server_enabled or settings.mcpo_enabled or settings.web_search_enabled
             or insight.active(settings) or settings.login_enabled or settings.vllm_enabled)))

    cpu_file = assets.DATA_DIR / "compose.cpu.yml"
    if (args.cpu or args.mode == "restart") and not cpu_file.is_file():
        parser.error(f"The CPU Compose override is missing: {cpu_file}.")
    # restart also serves on CPU when Ollama serves on CPU now; it decides under the lock.
    cpu = args.cpu

    # Compose files for GPU, CPU or ROCm serving, in overlay order.
    def serving_files(on_cpu: bool) -> tuple[Path, ...]:
        # CPU serving resets the GPU requests; ROCm replaces the NVIDIA request with the platform's devices.
        gpu = acceleration.overlay(settings, cpu=on_cpu)
        return (compose_file, *((cpu_file,) if on_cpu else ()), *((gpu,) if gpu else ()))

    compose_files = serving_files(cpu)

    # Refuse ROCm serving when the host lacks required device files.
    def check_gpu_host(on_cpu: bool) -> None:
        """Name the device nodes and WSL libraries that ROCm serving maps and the host lacks, before any change."""
        if args.mode in ("run", "restart") and serving != insight.PROFILE \
                and (problem := vllm.serving_problem(settings, cpu=on_cpu)):
            raise acceleration.AccelerationError(problem)
        if args.mode in ("run", "restart") and acceleration.overlay(settings, cpu=on_cpu):
            if missing := acceleration.missing_host_files(settings):
                raise acceleration.AccelerationError(
                    f"ROCm serving on {acceleration.platform(settings)} needs {', '.join(map(str, missing))}. "
                    "See docs/launcher.md#serve-on-amd-gpus, or serve on CPU with --cpu.")

    if args.mode in INSTALL_MODES and args.namespace_name is not None:
        parser.error(f"{args.mode} prepares the checkout and host. Omit --namespace.")
    override_dir = config_dir if args.config_dir is not None else None
    scope = Scope(project_dir, config_dir, override_dir, tuple(layer_dirs), settings, namespace, namespace_name,
                  system_mode)
    lock_path = project_dir / PROJECT_LOCK
    steps = []
    # Dispatch the remaining modes; every earlier check only validated the inputs.
    try:
        if args.mode == "secrets":
            return secrets_command(args, scope)
        if integration == "systemd":
            if sys.platform != "linux":
                parser.error("integration systemd requires Linux.")
            launcher = project_command(project_dir, override_dir, namespace_name, system=system_mode)
            print(integrations.systemd_unit(project_dir, launcher, 0 if system_mode else os.getuid(), cpu=args.cpu),
                  end="")
            return 0

        models = []
        start_serving = args.mode in ("run", "restart") and serving != insight.PROFILE
        approve_inference = (settings.login_enabled or settings.vllm_enabled) and start_serving
        check_residency = settings.vllm_enabled and start_serving and not settings.vllm_allow_duplicate_base
        if workflow_mode == "download" or editor_integration or approve_inference or "vllm" in download_parts:
            models_file = select_models_file(layer_dirs, args.models_file, settings.models_file)
            models, vllm_models = read_model_file(models_file)
            if "vllm" in download_parts or (settings.vllm_enabled and start_serving):
                # A list of Ollama models alone leaves vLLM's model to the next layer, down to the packaged list.
                for directory in reversed(layer_dirs):
                    lower = directory / "models.ini"
                    if not vllm_models and lower.is_file():
                        vllm_models, models_file = read_model_file(lower)[1], lower
                settings = vllm.with_model(settings, vllm_models, models_file)
                model = settings.vllm_model
                renamed = f" ({model.original_name} in lower case)" if model.name != model.original_name else ""
                print(f"Info: vLLM serves {model.name}{renamed}.", file=sys.stderr)
        if check_residency and (duplicate := vllm.duplicate_base(
                settings.vllm_model, ((model.source, model.base_model) for model in models))):
            parser.error(f"Ollama's {duplicate} and vLLM's {settings.vllm_model.name} share a base model. "
                         "Remove it from the serving model list or set [vllm] allow_duplicate_base = true "
                         "and allocate GPU resources for both backends.")
        if editor_integration:
            selected_models = ((model.name, model.source) for model in models)
            webui_url = settings.webui_url()
            editor_config = (integrations.continue_config(webui_url, selected_models) if integration == "continue"
                             else integrations.kilo_config(webui_url, selected_models, settings.context_length))
            print(editor_config, end="")
            return 0

        if settings.terminal_server_enabled and args.mode in ("run", "restart") and not settings.auth:
            parser.error("The terminal server requires [webui] auth = true.")
        # restart also checks the CPU serving that it finds running, under the lock.
        if args.mode in ("run", "restart") and serving != insight.PROFILE \
                and (problem := vllm.serving_problem(settings, cpu=args.cpu)):
            parser.error(problem)
        mcpo_download = settings.mcpo_enabled and "mcpo" in download_parts
        mcpo_serving = settings.mcpo_enabled and args.mode in ("run", "restart")
        if mcpo_serving and not settings.auth:
            parser.error("MCPO requires [webui] auth = true.")
        if args.mode in ("run", "restart") and not settings.auth and not ip_address(settings.bind_address).is_loopback:
            parser.error(f"[webui] auth = false requires a loopback [webui] bind_address, not {settings.bind_address}.")

        mcpo_path = config.select_file(layer_dirs, settings.mcpo_config_file)
        mcpo_definition = mcpo.read(mcpo_path) if mcpo_download or mcpo_serving else None
        timeout = args.wait_timeout if args.wait_timeout is not None else settings.wait_timeout

        terminal = settings.terminal_server_enabled
        if workflow_mode in MODES and (args.mode != "restore" or args.dry_run) and not ask_docker \
                and serving != insight.PROFILE:
            steps = plan(
                "restart" if args.mode == "restart" else workflow_mode, models, wait_timeout=timeout,
                export_definitions=export_models, import_definitions=import_models,
                terminal_server=terminal, remove_containers=remove_containers, cpu=cpu,
                serving=serving if args.mode in ("stop", "restart") else None,
                mcpo_server=settings.mcpo_enabled, web_search=settings.web_search_enabled,
                insight_server=insight.active(settings), insight_start=insight.services(settings, "true"),
                insight_build=insight.builders(settings),
                insight_off=insight.services(settings, "false"), login_server=settings.login_enabled,
                vllm_server=settings.vllm_enabled,
            )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if args.mode in (*INSTALL_MODES, "restore") and not args.dry_run and not system_mode:
        # Setup and restore create a missing project directory, but only once every check has passed.
        project_dir.mkdir(parents=True, exist_ok=True)
    # The backup folder that setup or restore makes the project, at its location after the move.
    adopted = None
    try:
        if adopt_backup:
            # The first change: everything above only read and validated.
            if args.dry_run:
                if args.mode in INSTALL_MODES:
                    print(f"Move the backup to {project_dir / 'backup'} and make {project_dir} the project.")
                    if assets.system_deployment_installed():
                        print(system_restore_hint(project_dir))
            else:
                try:
                    with project_lock(lock_path):
                        moved = transfer.adopt_bundle(project_dir, keep_launcher=not assets.system_deployment_installed())
                except OSError as exc:
                    raise transfer.TransferError(
                        f"Cannot make the backup folder {project_dir} the project: {exc}. Copy the folder to a "
                        "writable location, or run its loaf from the project directory.") from exc
                print(f"Moved the backup to {moved}. {project_dir} is the project now.", file=sys.stderr, flush=True)
                adopted = moved
                if archive is not None and archive.path.parent == project_dir:
                    archive = transfer.open_archive(moved, minimum=settings.backup_version_min, verify_launcher=False)
        # Setup and restore handle their own locking and run outside the shared plan.
        if args.mode in INSTALL_MODES:
            named = {name for add, name in setup_selection.operations if add and name != "all"}
            return setup_command(args, scope, setup_parts, named=named, archive=archive, adopted=adopted,
                                 standalone=standalone_setup)

        if args.mode != "stop" and (problem := insight.problem(settings)):
            raise config.ConfigError(problem)

        compose = Compose(project_dir, files=compose_files, namespace=namespace, settings=settings, verbose=args.verbose,
                          build_apt_sources=args.with_apt_repos, log_name=args.mode)
        if approve_inference:
            compose.inference_models = tuple(model.name or model.source for model in models)
        # The insight profile has its own lifecycle and does not use the serving plan.
        if serving == insight.PROFILE:
            return insight_lifecycle(args, scope, compose, args.mode, timeout=timeout,
                                     remove_containers=remove_containers)
        if args.mode == "research":
            return research_client(args, scope, compose, research_command, research_operand)

        if settings.terminal_server_enabled and args.mode in ("run", "restart"):
            if not compose.terminal_secret_file().exists():
                raise FileNotFoundError(
                    f"Terminal server key file is missing: {compose.terminal_secret_file()}. Create it with: "
                    + next_command(project_dir, override_dir, None, "setup", "terminal-server-key", system=system_mode))
            config.read_terminal_secret(compose.terminal_secret_file())

        if insight.active(settings) and args.mode in ("run", "restart"):
            # Compose mounts the key into Ollama and the secrets into the insight services; name the setup part
            # instead of Compose's missing-file error.
            check_profile_files(compose, setup_hint(scope), "true")

        if (settings.terminal_server_enabled and args.mode in ("run", "restart")) or args.with_apt_repos:
            # Refuse a missing or unusable APT setting before any service changes, also in dry runs.
            source, repository = compose.terminal_apt_inputs(serving=not args.with_apt_repos)
            if repository is not None:
                compose.repository_source(repository, source)
                if not args.with_apt_repos:
                    compose.terminal_repository_file()

        if args.mode in ("build", "upgrade") and not args.with_apt_repos and settings.terminal_server_enabled and (
                settings.terminal_server_apt_source_file or settings.terminal_server_apt_repository_dir):
            print("Note: the terminal image builds with its base image's APT sources. Add --with-apt-repos to build "
                  "it with the [terminal_server] APT settings.", flush=True)

        if args.mode in TRANSFER_MODES:
            if args.verify:
                if args.dry_run:
                    print(transfer.report("Verification preview", ("Archive", archive.location),
                                          ("Checks", "Member hashes, contents and image platforms")))
                else:
                    transfer.verify_backup(archive, namespace, sha256_hex=args.sha256)
                return 0
            if args.mode == "backup":
                return backup_command(args, scope, compose=compose, selected=selected, steps=steps,
                                      mcpo_path=mcpo_path, export_models=export_models)
            if args.dry_run:
                return restore_preview(args, scope, archive=archive, compose=compose, selected=selected, steps=steps,
                                       adopt_backup=adopt_backup, import_models=import_models)
            return restore_command(args, scope, archive=archive, components=components, compose=compose,
                                   compose_files=compose_files, adopted=adopted)

        if args.mode == "status":
            return status_command(args, scope, compose=compose, steps=steps)
        # Ask Docker under the lock, then plan with one consistent serving state.
        if ask_docker:
            with project_lock(lock_path):
                state = serving_state(compose)
                if serving is None:
                    if len(state.profiles) != 1:
                        parser.error(("Both serving profiles have running containers. " if state.profiles else
                                      f"No serving profile of {namespace} runs. ") + "Name the profile to start, for "
                                     "example: " + next_command(project_dir, override_dir, args.namespace_name,
                                                                "restart", "offline", system=system_mode))
                    serving = workflow_mode = state.profiles[0]
                cpu = args.cpu or (args.mode == "restart" and state.cpu)
                compose = Compose(project_dir, files=serving_files(cpu), namespace=namespace,
                                  settings=settings, verbose=args.verbose, log_name=args.mode)
                if approve_inference:
                    compose.inference_models = tuple(model.name or model.source for model in models)
                # The terminal server serves both profiles, so stopping one keeps it while the other one serves.
                other = next(profile for profile in SERVING if profile != serving)
                steps = plan(args.mode, wait_timeout=timeout, terminal_server=terminal,
                             remove_containers=remove_containers, cpu=cpu, serving=serving,
                             stop_terminal=other not in state.profiles, mcpo_server=settings.mcpo_enabled,
                             web_search=settings.web_search_enabled, insight_server=insight.active(settings),
                             insight_start=insight.services(settings, "true"),
                             insight_off=insight.services(settings, "false"), login_server=settings.login_enabled,
                             vllm_server=settings.vllm_enabled)
                if mcpo_definition is not None:
                    compose.mcpo_generation = mcpo.prepare(
                        project_dir, namespace, mcpo_definition, settings.mcpo_npm_registry, online=False,
                        verbose=compose.verbose,
                    )
                check_gpu_host(cpu)
                execute_plan(compose, steps, lock_path=None)
        else:
            if args.dry_run:
                print_notes(serving_notes(settings, args.mode))
            else:
                check_gpu_host(cpu)
            if mcpo_definition is not None:
                if args.dry_run:
                    action = "Prepare missing" if mcpo_download else "Check prepared"
                    print(f"{action} MCPO tools for {mcpo_path}.")
                else:
                    with project_lock(lock_path):
                        prepared = {}
                        compose.status.run(
                            f"Prepare MCPO tools for {mcpo_path}",
                            lambda: prepared.setdefault("generation", mcpo.prepare(
                                project_dir, namespace, mcpo_definition, settings.mcpo_npm_registry,
                                online=mcpo_download, verbose=compose.verbose)))
                        compose.mcpo_generation = prepared["generation"]
                        execute_plan(compose, steps, lock_path=None)
            if mcpo_definition is None or args.dry_run:
                execute_plan(compose, steps, lock_path=lock_path, dry_run=args.dry_run)
            # Stage recipes after models exist, since adapters need their weights.
            if "research" in download_parts:
                # After the models: staging checks each adapter against its model's weights in the Ollama store.
                with nullcontext() if args.dry_run else project_lock(lock_path):
                    if args.dry_run:
                        research.stage(project_dir, namespace, settings, layer_dirs, dry_run=True)
                    else:
                        recipes = ", ".join(settings.research_recipes) or "none"
                        compose.status.run(
                            f"Stage research recipes {recipes}",
                            lambda: research.stage(project_dir, namespace, settings, layer_dirs,
                                                   dry_run=False, verbose=compose.verbose))
            if "vllm" in download_parts:
                # A complete checkpoint stays; the container fetches only what is missing and is removed afterwards.
                with vllm.local_adapters(settings, layer_dirs) as folder:
                    mount = ("--volume", f"{folder}:{vllm.ADAPTERS_MOUNT}:ro") if folder else ()
                    step = Step((vllm.DOWNLOAD_PROFILE,), ("run", "--rm", *mount, vllm.DOWNLOAD_SERVICE),
                                f"Download {settings.vllm_model.repository} at {settings.vllm_model.revision[:12]} "
                                "for vLLM")
                    execute_plan(compose, [step], lock_path=lock_path, dry_run=args.dry_run)

        if args.dry_run and args.mode in ("stop", "restart") and serving:
            if deployment.TERMINAL_SERVICE in steps[0].arguments:
                other = next(profile for profile in SERVING if profile != serving)
                print(f"A real run keeps the terminal server running when the {other} profile serves.")
            if args.mode == "restart" and not cpu:
                print("A real run serves on CPU when Ollama serves on CPU now.")
        # Print ready services and follow-up commands only for real runs.
        if not args.dry_run:
            # Name the namespace in follow-up commands only when the project's settings select another one.
            followup_name = None if namespace_name == settings.namespace_name else namespace_name
            if args.mode in ("run", "restart"):
                if acceleration.overlay(settings, cpu=cpu):
                    # Device nodes do not prove a working runtime: Ollama would serve on the CPU without a word.
                    ollama = SERVICES[serving][0]
                    acceleration.require_rocm(docker_query(
                        compose.command(Step((serving,), ("logs", "--no-log-prefix", ollama))),
                        compose.environment(compose.variables())))
                compute = " on CPU" if cpu else " on an AMD GPU" if acceleration.overlay(settings, cpu=cpu) else ""
                print_ready(f"{serving.capitalize()} Ollama{compute} and Open WebUI are ready",
                            [("Open WebUI", login.webui_url(settings)),
                             *(login.ready_entries(settings) if settings.login_enabled else []),
                             *insight.ready_entries(settings, "true")])
                print_notes(serving_notes(settings, args.mode))
            elif args.mode in ("build", "upgrade"):
                print("Local images are ready.", flush=True)
            elif args.mode == "stop":
                scope = f"The {serving} profile's" if serving else "Deployment"
                message = (f"{scope} services are stopped and their containers removed." if remove_containers
                           else f"{scope} services are stopped.")
                print(message, flush=True)
            elif args.mode == "download":
                print("Downloads complete. Next: " + next_command(
                    project_dir, override_dir, followup_name, "run", "offline", system=system_mode), flush=True)
        if args.attach:
            follow_logs(compose, workflow_mode, dry_run=args.dry_run)
    except subprocess.CalledProcessError as exc:
        return command_failure(exc)
    except (OSError, config.ConfigError, AlreadyRunningError, setup.SetupError, transfer.TransferError,
            DockerQueryError, acceleration.AccelerationError, research.ResearchError, tarfile.TarError, EOFError,
            zlib.error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Conventional 128 + SIGINT; the lock context releases even on interruption.
        print("Interrupted.", file=sys.stderr)
        return 130

    return 0


