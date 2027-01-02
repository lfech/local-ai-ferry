# cli.py - Cross-platform launcher behind the installed loaf command.
# Requires Python 3.10+ and Docker Compose; uses only the Python standard library.
# Keep planning separate from execution so dry runs and tests need no Docker daemon.
"""Local AI Ferry builds, runs and transfers local Ollama and Open WebUI deployments."""

from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, field, replace
from getpass import getpass
from hashlib import sha256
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
import time
from typing import Callable, Collection, Iterable, Mapping, Sequence
import zlib

from . import (accounts, acceleration, activity, apt, assets, backups, basepull, cleanup, completion, config, controls, deployment, dockeraccess, docs, insight, installcache,
               integrations, interrupts, inventory, lotse, luntu, luntu_api, mcpo, models, packagelocks, pins, readiness, resources, runtimes, services, setup, snapshots,
               statusline, store, testdeps, testgroups, training, transfer, websearch)
from .locks import AlreadyRunningError, project_lock
from .progress import wait_status
from .selection import Selection
from .typed import present


# --- Command names and model-list grammar ---
SERVICES = deployment.SERVICES
PROFILES = deployment.PROFILES
SERVING = deployment.SERVING
# `loaf run last` repeats the most recent explicit run; the boot modes of `integration systemd` (INT-1).
RUN_LAST = "last"
BOOT_MODES = (RUN_LAST, services.LUNTU, services.CHAT, "all", *SERVING)
MODES = (*SERVING, "status", "stop")
# The commands that run Compose; run selects a serving profile, the plan's mode.
COMPOSE_COMMANDS = ("build", "upgrade", "run", "restart", "status", "stop")
TRANSFER_MODES = ("export", "import")
# `loaf backup` is `loaf export` and `loaf restore` is `loaf import`; both aliases run the same code.
TRANSFER_ALIASES = {"backup": "export", "restore": "import"}
INSTALL_MODES = ("setup", "install")
# The checkout's release builder writes both package targets to dist/.
DIST_DIR = setup.RELEASE_DIR
PACKAGE_SCRIPT = Path("scripts/build-release.sh")
PACKAGE_TARGETS = ("binary", "debian")
DOWNLOAD_PARTS = ("models", "mcpo")
TESTS_DIR = Path("python-package/tests")
# Applies the WebUI start wrapper's settings sync to a running WebUI without starting a second server.
# It uses only functions that every loaf WebUI image has, so images imported from older exports work too.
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
             runtime_dir=sys.argv[5], badges_dir=sys.argv[6], log_file=sys.argv[7], runtimes_file=sys.argv[8],
             selection=sys.argv[9]))
"""
# What loaf test repeats or reruns instead of a selection of its own.
TEST_LAST, TEST_FAILED = "last", "failed"
TEST_PARTS = ("all", *testgroups.PART_NAMES)
# The former name of the extended part, which gets a pointer.
TEST_FORMER_SLOW = "slow"
TEST_RUNTIME_OPTIONS = ("min_runtime", "max_runtime", "max_total_runtime")


# --- Input parsing and human-readable command output ---
# Render commands for the user's shell so they can be copied and rerun.
def display_command(arguments: Sequence[str]) -> str:
    """Render a copyable command for PowerShell on Windows or a POSIX shell."""
    if sys.platform == "win32":
        # PowerShell needs & before a quoted executable. Single quotes suppress
        # expansion; doubling an apostrophe preserves it inside a literal string.
        return "& " + " ".join("'" + argument.replace("'", "''") + "'" for argument in arguments)
    return shlex.join(arguments)


# Prefer an explicit model file over the nearest configured layer.
def select_models_file(layers: Sequence[Path], override: Path | None, configured: Path | None) -> Path:
    """Use the highest configuration layer with the model INI, from the project down to the packaged list.

    'loaf model import' adds its entries to the selected list.
    """
    if override is not None:
        return override.absolute()
    return config.select_file(layers, configured or "models.ini")


# --- Pure workflow planning: immutable steps, no subprocesses or file writes ---
Step = deployment.Step

STOP_ALL = Step((*PROFILES, deployment.TERMINAL_PROFILE, mcpo.PROFILE, websearch.PROFILE, insight.PROFILE,
                 deployment.LUNTU_PROFILE), ("stop",), "Stop all deployment services")
STOP_DOWNLOADER = Step(("download",), ("stop", *SERVICES["download"]), "Stop the model downloader")


# Build an ordered Compose plan without touching Docker or the filesystem (LCH-3).
def plan(
    mode: str, *, wait_timeout: int = config.DEFAULT_WAIT_TIMEOUT, terminal_server: bool = False,
    remove_containers: bool = True, cpu: bool = False, mcpo_server: bool = False, web_search: bool = False,
    recreate: bool = False, insight_start: Sequence[str] = (), insight_off: Sequence[str] = (),
    only: Collection[str] | None = None,
) -> list[Step]:
    """Return a deterministic plan for the chat services, for status and for stopping everything; all validation happens
    before Docker runs.

    insight_start names the insight services that start in the same step, insight_off those whose settings have turned them
    off. only limits a start to these Compose services, for a switch between online and offline that starts nothing new.
    Luntu is never part of a serving plan (CTL-1).
    """
    if mode not in MODES:
        raise ValueError(f"Unknown mode: {mode}")
    if wait_timeout < 0:
        raise ValueError("The wait timeout must be 0, for no limit, or a positive number of seconds.")

    # The first Compose command loads every profile, so an invalid configuration fails before any change (LCH-3).
    profiles = STOP_ALL.profiles
    if mode == "status":
        return [Step(profiles, ("ps", "--all"), "List all deployment containers")]
    if mode == "stop":
        if remove_containers:
            return [Step(profiles, ("down",), "Stop and remove all deployment services", removes_containers=True)]
        return [STOP_ALL]

    targets = list(SERVICES[mode])
    serving_profiles: tuple[str, ...] = (mode,)
    others = tuple(service for name in PROFILES if name != mode for service in SERVICES[name])
    # Web search can run offline too; SearXNG then only serves the local network (CTL-4, WEB-1).
    for enabled, profile, service in ((mcpo_server, mcpo.PROFILE, mcpo.SERVICE),
                                      (web_search, websearch.PROFILE, websearch.SERVICE),
                                      (terminal_server, deployment.TERMINAL_PROFILE, deployment.TERMINAL_SERVICE)):
        if enabled:
            serving_profiles += (profile,)
            targets.append(service)
        else:
            # A disabled terminal server also stops its Docker socket proxy; Compose starts it only through depends_on.
            others += (service, deployment.TERMINAL_PROXY_SERVICE) if service == deployment.TERMINAL_SERVICE else (service,)
    if insight_start:
        # A profile is enabled only with a service to start: Compose creates the volumes of every service in an
        # enabled profile, so the telemetry volumes would exist with insight disabled.
        serving_profiles += (insight.PROFILE,)
        targets.extend(insight_start)

    # Stop other volume writers before handing the store to a different profile (SRV-3).
    steps = [Step(profiles, ("stop", *others, *insight_off), "Stop services of the other mode and those that are off")]
    if only is not None:
        targets = [service for service in targets if service in only]
        if not targets:
            return steps
    # Without --wait-timeout, Compose waits for readiness without a limit. --remove-orphans removes the containers
    # of services that an earlier loaf version named differently, which would otherwise keep using their volumes (LCH-6, SRV-2).
    startup = ("up", "-d", "--no-build", "--pull", "never", "--remove-orphans",
               *(("--force-recreate",) if recreate else ()), "--wait",
               *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()))
    wait = f"wait up to {wait_timeout}s for readiness" if wait_timeout else "wait for readiness"
    backend = "Ollama on CPU" if cpu else "Ollama"
    description = {"online": f"Start {backend} and Open WebUI with internet access",
                   "offline": f"Start offline {backend} and Open WebUI"}[mode]
    # One Compose invocation starts the serving services and optional dependencies in order (SRV-2).
    steps.append(Step(serving_profiles, startup + tuple(targets), f"{description} and {wait}"))

    if SERVICES[mode][-1] in targets:
        # Compose keeps an unchanged running WebUI, so its startup sync would not run; apply it to the live
        # database, which Open WebUI reads on each request.
        steps.append(webui_sync_step(mode))

    return steps


# Write the settings into the running WebUI's database.
def webui_sync_step(profile: str) -> Step:
    return Step((profile,), ("exec", "-T", SERVICES[profile][-1], "python3", "-c", WEBUI_SYNC),
                "Apply the loaf settings and connection keys to the running Open WebUI")


# --- Compose invocation and execution ---
# Luntu's activity list hears of every Docker command that changes the deployment (CTL-12); guard.py sets the listener.
command_listener: Callable[[str], None] | None = None


def report_command(command: Sequence[str]) -> None:
    if command_listener is not None:
        command_listener(display_command(list(command)))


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
                                       verbose=verbose > 0, runtimes_path=runtimes.path_for(self.project_dir))
        self.settings = settings or config.Settings()
        self.verbose = verbose
        # loaf build --with-apt-repos: the [open_terminal] APT settings also serve the terminal image's build.
        self.build_apt_sources = build_apt_sources
        self.mcpo_generation = ""
        # The folder and file of the hash lock of each release for a build, by lock id; unset builds the shipped one.
        self.locks: dict[str, tuple[Path, str]] = {}
        # The settings database's secrets and what selects this deployment; None for commands that start no service.
        self.deployment: luntu.Deployment | None = None

    # Assemble the Compose command line for a planned step and its profiles.
    def command(self, step: Step) -> list[str]:
        command = [
            "docker", "compose", "--project-directory", str(self.project_dir),
            "--project-name", self.project_name,
        ]
        # CFG-3
        if not self.settings.docker_env_enable:
            # An empty env file replaces the project's .env, whose variables would override the settings.
            command += ["--env-file", os.devnull]

        files = self.files
        # Mount the WebUI overlays for services that the settings enable.
        if self.settings.terminal_server_enabled:
            # Open WebUI receives the bearer key to preset its terminal connection.
            files += (assets.DATA_DIR / "compose.terminal-webui.yml",)
        if self.settings.mcpo_enabled:
            files += (assets.DATA_DIR / "compose.mcpo-webui.yml",)
        files += insight.compose_files(self.settings)
        if self.deployment is not None and self.deployment.system_dir is not None:
            files += (assets.DATA_DIR / "compose.luntu-system.yml",)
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

        for name, (folder, file) in self.locks.items():
            if name == "gitleaks":
                variables["LOAF_GITLEAKS_SHA256"] = packagelocks.gitleaks_sha256(folder / file)
            else:
                variables[f"LOAF_{name.upper()}_LOCK_DIR"], variables[f"LOAF_{name.upper()}_LOCK_FILE"] = str(folder), file

        compose_dir = self.files[0].parent
        if compose_dir != self.project_dir:
            # Relative build contexts start at the project directory; point them to the deployment files.
            variables["LOAF_DOCKER_DIR"] = str(compose_dir / "docker")
        if self.settings.cuda_visible_devices and "CUDA_VISIBLE_DEVICES" not in os.environ:
            variables["CUDA_VISIBLE_DEVICES"] = self.settings.cuda_visible_devices
        # An empty visibility variable hides every GPU, so it is passed only when configured.
        if self.settings.rocr_visible_devices and "ROCR_VISIBLE_DEVICES" not in os.environ:
            variables["ROCR_VISIBLE_DEVICES"] = self.settings.rocr_visible_devices
        if not self.settings.online:
            # Open WebUI offers no web search that could not answer (CTL-4).
            variables["LOAF_WEB_SEARCH_ENABLE"] = "false"
        if (sources_dir := training.ui_sources_dir(self.project_dir, self.settings)) is not None:
            variables["LOAF_RESEARCH_SOURCES_DIR"] = str(sources_dir)
        # LTS-1, LTS-3, LTS-7: the Lotse switch, the plugin folder, and what the training volume's Lotse copy holds.
        variables["LOAF_RESEARCH_UI_LOTSE"] = "true" if self.settings.research_ui_lotse else "false"
        if (plugins_dir := lotse.plugins_dir(self.project_dir, self.settings)) is not None:
            variables["LOAF_LUNTU_LOTSE_PLUGINS"] = str(plugins_dir)
        if (lotse_digest := lotse.current_digest(self.project_dir, self.settings)) is not None:
            variables["LOAF_LUNTU_LOTSE_DIGEST"] = lotse_digest
        # Lotse's training backends besides MS-SWIFT and the engine folder, for the states that the runner shows. No TRL
        # image is built yet, so LOAF_LUNTU_TRL_IMAGE stays unset; a missing engine folder only makes the engine
        # unavailable.
        variables["LOAF_LUNTU_LOTSE_BACKENDS"] = ",".join(lotse.switched_backends(self.settings))
        variables["LOAF_LUNTU_LOTSE_ENGINE_DIR"] = str(self.settings.research_ui_lotse_engine_dir or "")
        if self.deployment is not None:
            variables.update(self.deployment.variables())
        variables.update(insight.compose_variables(self.settings))
        if step is not None and deployment.TERMINAL_SERVICE in step.arguments:
            variables.update(self.terminal_apt_variables(step))

        return variables

    # Choose build-time or serve-time APT variables for the terminal service.
    def terminal_apt_variables(self, step: Step) -> dict[str, str]:
        """The [open_terminal] APT settings for a step: every start of the terminal server applies them, so a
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
        if step.arguments[0] == "build" and deployment.UI_SERVICE in step.arguments:
            # Luntu's image carries loaf itself, for the command guard.
            variables["LOAF_PACKAGE_DIR"] = str(luntu.package_context(self.project_dir))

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

        entries: list[tuple[Path, str, list[str]]] = [(repository, "./", [])] if any((repository / name).exists() for name in FLAT_APT_INDEXES) else []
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
        for directory, name, components in entries:
            needed = [component for component in components or [""] if source is None or not source.covers(name, component)]
            if not needed:
                continue
            signed = (directory / "InRelease").is_file() or (directory / "Release.gpg").is_file()
            options = "" if signed else "[trusted=yes] "
            lines.append(f"deb {options}file:{APT_REPOSITORY} {name} {' '.join(needed)}".rstrip() + "\n")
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
            if not luntu.visible(self.project_dir, directory):
                raise FileNotFoundError(f"Luntu sees only the project {self.project_dir} of this host, not the APT repository "
                                        f"{directory}. Move it there, or use the loaf command on the host.")
            raise FileNotFoundError(f"Terminal server APT repository directory is missing: {directory}")
        if not any((directory / name).exists() for name in ("dists", *FLAT_APT_INDEXES)):
            raise FileNotFoundError(
                f"Terminal server APT repository directory has no APT index (Packages, Release or dists/): {directory}")

        return directory

    # Overlay generated variables on the caller's environment.
    def environment(self, variables: dict[str, str]) -> dict[str, str]:
        return {**os.environ, **variables}

    # Print a reproducible trace while hiding APT source contents (LCH-5).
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

    # Show a traced command or just the step description at normal verbosity (LCH-5).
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
        env = self.environment(variables)
        if action == "build" and luntu.in_guard():
            step = self.pull_bases(step, env)
        if self.verbose >= 2:
            self.trace(step, variables)
        wait = action == "up" and "--wait" in step.arguments
        report_command(["docker", "compose", *step.arguments])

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
            if step.removes_containers or action == "up":
                # Compose creates every network of the loaded profiles, also those of services it does not start; after
                # a start or a removal only the networks that a container uses stay. The online-download network
                # belongs to Luntu's runner: it goes only when the runner is removed.
                self.remove_idle_networks(env, online=step.removes_containers and (
                    action == "down" or deployment.RUNNER_SERVICE in step.arguments))
        except subprocess.CalledProcessError:
            if action != "config":
                note_docker_access(env, self.project_dir)
            raise

    # The guard has no route to a registry: the daemon pulls the bases, and the build needs no --pull (basepull.py).
    def pull_bases(self, step: Step, env: dict[str, str]) -> Step:
        definition = json.loads(docker_query(self.command(replace(step, arguments=("config", "--format", "json"))), env,
                                             self.project_dir))
        references: list[str] = []
        for name in step.arguments[1:]:
            if build := definition["services"].get(name, {}).get("build"):
                text = (Path(build["context"]) / build.get("dockerfile", "Dockerfile")).read_text(encoding="utf-8")
                references += basepull.bases(text, build.get("target"), build.get("args"))

        def run(command: list[str]) -> None:
            report_command(command)
            self.status.run(f"Pull {command[-1].partition('@')[0]}", lambda: subprocess.run(
                command, cwd=self.project_dir, check=True, env=env, stdin=subprocess.DEVNULL), show_progress=True)

        basepull.pull(references, run, basepull.present)
        return replace(step, arguments=tuple(word for word in step.arguments if word != "--pull"))

    # Remove the Compose networks of this deployment that no container, running or stopped, uses any more.
    def remove_idle_networks(self, env: dict[str, str], *, online: bool = False) -> None:
        """Compose's rm and stop keep every network, and each deployment would keep about a dozen address ranges of
        Docker's limited pool. Networks stay separate isolation boundaries: only unused ones go, and the next start
        creates them again. The online-download network has no service; loaf creates it before each research start, so
        it goes only with online=True, when the runner that uses it is stopped too.
        Docker refusing a removal is no error: another command may have started a service meanwhile."""
        label = f"com.docker.compose.project={self.project_name}"
        listing = subprocess.run(["docker", "network", "ls", "--filter", f"label={label}", "--format",
                                  '{{.Name}} {{.Label "com.docker.compose.network"}}'], cwd=self.project_dir, env=env,
                                 capture_output=True, text=True, check=False)
        for line in listing.stdout.splitlines() if listing.returncode == 0 else ():
            name, _, purpose = line.partition(" ")
            if not name or not purpose or (purpose == training.ONLINE_NETWORK and not online):
                continue
            users = subprocess.run(["docker", "ps", "--all", "--quiet", "--filter", f"network={name}"],
                                   cwd=self.project_dir, env=env, capture_output=True, text=True, check=False)
            if users.returncode == 0 and not users.stdout.strip():
                subprocess.run(["docker", "network", "rm", name], cwd=self.project_dir, env=env,
                               capture_output=True, check=False)


# Preview or run the steps, holding the project lock for the whole sequence (SYS-4, LCH-4).
def execute_plan(
    compose: Compose, steps: Sequence[Step], *, lock: Path | None, dry_run: bool = False
) -> None:
    """Run or preview the steps. lock is the project to lock; without it, the caller holds the lock."""
    if dry_run:
        # No lock creation or Docker probing: preview works on an unprepared host.
        if steps and compose.verbose < 2:
            print(f"Plan for {compose.project_dir} ({compose.project_name})")
        for step in steps:
            compose.preview(step)

        return
    # Hold one lock across the whole transition. check=True stops the sequence at
    # its first failure; successful downloads/exports remain available to retry.
    with nullcontext() if lock is None else project_lock(lock):
        for step in steps:
            compose.execute(step)


# Compose files for GPU, CPU or ROCm serving, in overlay order (OLL-3).
def serving_files(settings: config.Settings, on_cpu: bool) -> tuple[Path, ...]:
    # CPU serving resets the GPU requests; ROCm replaces the NVIDIA request with the platform's devices.
    gpu = acceleration.overlay(settings, cpu=on_cpu)
    return (assets.DATA_DIR / "compose.yml", *((assets.DATA_DIR / "compose.cpu.yml",) if on_cpu else ()),
            *((gpu,) if gpu else ()))


# Raised when Docker cannot report the deployment's running containers.
class DockerQueryError(RuntimeError):
    """Docker could not report the deployment's running containers."""


DOCKER_ACCESS_HINT = "Check 'docker version' and see docs/loaf/debian.md for Docker access."


# Probe Docker access after a failure without swallowing Compose's output.
def note_docker_access(environment: dict[str, str], project: Path) -> None:
    """Check access after a failure while keeping Compose output live."""
    try:
        result = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"], cwd=project,
                                env=environment, capture_output=True, text=True, check=False, timeout=5)
        if result.returncode == 0:
            return
        explained = dockeraccess.problem(result.stderr)
    except (OSError, subprocess.TimeoutExpired):
        explained = None

    print(explained or DOCKER_ACCESS_HINT, file=sys.stderr)


# Run a read-only Docker query and surface its last error line.
def docker_query(command: list[str], environment: dict[str, str], cwd: Path | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True, check=False)
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise DockerQueryError(dockeraccess.problem(result.stderr) or lines[-1] if lines else f"{display_command(command[:3])} failed (exit {result.returncode}).")

    return result.stdout


# Commands that leave no files in the project.
READ_ONLY_COMMANDS = ("status", "integration", "secrets", "inspect", "activity")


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
        return [("Models run chat container commands as root.", "[open_terminal] root = true")]

    return []


# Collect the exposure and access reminders that this serving mode opens.
def serving_notes(settings: config.Settings, mode: str) -> list[tuple[str, str]]:
    """The ways out of this host that serving opens, also when Open WebUI serves on this host only."""
    if mode not in ("run", "restart"):
        return []

    notes = []
    network = settings.terminal_server_network
    if settings.terminal_server_enabled and network == "host":
        notes.append((f"Chat containers reach Docker host services at {apt.HOST}.", "[open_terminal] network = host"))
    elif settings.terminal_server_enabled and network == "local":
        notes.append(("Chat containers reach every address this host reaches.", "[open_terminal] network = local"))
    if settings.web_search_enabled:
        notes.append(("SearXNG sends search queries to third-party search engines.", "[searxng] enabled = true"))
    notes += root_terminal_notes(settings)


    return notes


# Follow logs for the relevant profiles without holding the project lock.
def follow_logs(compose: Compose, mode: str, *, dry_run: bool) -> None:
    profiles: tuple[str, ...] = PROFILES
    targets: tuple[str, ...] = ()
    if mode == deployment.LUNTU_PROFILE:
        profiles = (deployment.LUNTU_PROFILE,)
    else:
        if mode in SERVICES:
            profiles = (mode,)
            targets = SERVICES[mode]
        if compose.settings.terminal_server_enabled and mode != "download":
            profiles += (deployment.TERMINAL_PROFILE,)
            if mode in ("online", "offline"):
                targets += (deployment.TERMINAL_SERVICE,)
        if compose.settings.mcpo_enabled and mode != "download":
            profiles += (mcpo.PROFILE,)
            if mode in SERVING:
                targets += (mcpo.SERVICE,)
        if compose.settings.web_search_enabled and mode != "download":
            profiles += (websearch.PROFILE,)
            if mode in SERVING:
                targets += (websearch.SERVICE,)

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
PROJECTLESS_COMMANDS = ("version", "docs", "completion", "inspect")
DEPLOYMENT_OPTIONS = ("--config-dir", "--namespace", "--dry-run")
COMPOSE_OPTIONS = (*DEPLOYMENT_OPTIONS, "--attach")
START_OPTIONS = (*COMPOSE_OPTIONS, "--wait-timeout")
DOWNLOAD_MODEL_OPTIONS = ("--models-file",)
TRANSFER_OPTIONS = (*DEPLOYMENT_OPTIONS, "--backup-dir", "--archive", "--password-stdin")
SETUP_OPTIONS = ("--config-dir", "--dry-run", "--archive", "--password-stdin", "--force", "--repository-dir",
                 "--accept-cache")
# Setup parts in the order they run.
SETUP_PARTS = ("docker", "toolkit", "venv", "wheels", "editable", "test-packages", "config", "docs",
               "apt-repository", "signature-key")
# The parts that apply to each installation. all, the default, selects every one of them.
INSTALLATION_PARTS = {
    "checkout": ("docker", "toolkit", "venv", "wheels", "editable", "test-packages", "config", "apt-repository"),
    "standalone": ("docker", "toolkit", "test-packages", "config", "docs", "apt-repository"),
    "system": ("docker", "toolkit", "venv", "test-packages", "apt-repository"),
}
INSTALLATION_NAMES = {"checkout": "a source checkout", "standalone": "a standalone or wheel deployment",
                      "system": "the Debian system deployment"}
# Signed installations pin their release key only when the part is named, because it downloads the key.
NAMED_PARTS = {"checkout": (), "standalone": ("signature-key",), "system": ("config", "docs", "signature-key")}
# Parts that changed their names, with the new name.
RENAMED_PARTS = {"docker-deps": "docker", "create-file-repository": "apt-repository", "tests": "test-packages"}
# Parts that are gone: Luntu's first start creates every secret (CFG-5).
NO_KEY_PARTS = ("terminal-server-key", "insight-key")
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
    "test": TEST_PARTS,
}
PART_NAMES = set().union(*SELECTABLE_PARTS.values())
PART_SELECTION_HELP = ("Use PART or +PART to add to an empty selection, or start with -PART to exclude from the default set. "
                       "Apply further additions and removals in order.")


# Parser that tolerates single-dash part names mixed with options.
class ArgumentParser(argparse.ArgumentParser):
    # Treat a leading-dash part name as an operand instead of an option (LCH-7).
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
    "--with-docker-deps": "loaf setup docker",
    "--create-file-repository": "loaf setup apt-repository",
}
ADOPT_NOTE = "Run inside a copied export folder to make it the project. The export moves to exports/.\n"
SETUP_NOTES = (
    "Parts are all, docker, toolkit, venv, wheels, editable, test-packages, config, docs,\n"
    "apt-repository and signature-key. all is the\n"
    "default and runs every part that applies to the installation except signature-key; setup skips a default\n"
    "part that the host cannot use yet. Use --force to replace existing files for the selected parts.\n"
    "Each part shows one status line. The full output goes to a log whose path setup prints at the end;\n"
    "a failed part also shows the end of its output. --verbose shows the full output instead.\n"
    "The config part copies the model list in effect.\n"
    "Deployment settings live in Luntu's web UI. Settings use the highest present layer:\n"
    "the project config directory, /etc/loaf, or the packaged defaults.\n"
    "'setup apt-repository' names the guide that explains the repository's settings.\n"
    "'setup signature-key' pins the release signing key of the Debian package or executable.\n"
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
        "Build the local deployment images.", (*COMPOSE_OPTIONS, "--no-cache", "--with-apt-repos"),
        "Images are " + ", ".join(services.IMAGE) + ". Without one, build\n"
        "builds every image that an enabled service needs. 'loaf build luntu' is enough to start Luntu, which builds\n"
        "the others. Start with 'loaf setup' in a new project.",
    ),
    "upgrade": CommandHelp(
        "Pull updated base images and rebuild local images.", (*COMPOSE_OPTIONS, "--no-cache", "--with-apt-repos"),
        "Takes the same images as build. Another [images] mcpo_version, docling_version, datajuicer_version or\n"
        "gitleaks_version than the shipped one is locked with hashes first (online; the lock is kept in the settings\n"
        "folder) and the MCPO or dataprep image builds from that lock."),
    "download": CommandHelp(
        "Download the pinned Hugging Face models and prepare enabled MCPO tools.",
        (*DEPLOYMENT_OPTIONS, *DOWNLOAD_MODEL_OPTIONS),
        "Parts are models and mcpo. Omit the parts to download the models, and to prepare tools when MCPO is\n"
        "enabled. models fetches the [models.chat.<name>] and\n"
        "[models.research.<name>] entries that name a Hugging Face commit, checks them against the checksums that\n"
        "Hugging Face publishes and imports them into the Ollama and models-research volumes. Entries with a path\n"
        "are left to 'loaf model import'. The chat services that run stop for the import and start again after it.",
    ),
    "run": CommandHelp(
        "Start Luntu, where the deployment is operated, or other services after it.",
        (*START_OPTIONS, "--cpu"),
        f"Without a name, run starts Luntu alone; {RUN_LAST} repeats the most recent run with names (Luntu alone\n"
        "when none is recorded). The first start creates the settings database, the secrets and\n"
        "the account admin, and prints its password. Open Luntu to build images, download models and start services.\n"
        "online and offline start serving and switch the whole deployment to that mode: services that run follow.\n"
        f"Other names start services: {', '.join(services.NAMES)}.\n"
        "chat is Ollama and Open WebUI with the tools that are switched on, all is every service.",
    ),
    "restart": CommandHelp(
        "Start services again with new containers.", (*START_OPTIONS, "--cpu"),
        f"Names are {', '.join(services.NAMES)}. Without one,\n"
        "restart takes chat.",
    ),
    "config": CommandHelp("Show the settings of the deployment, as Luntu's Configuration page does."),
    "status": CommandHelp("Check deployment readiness and list containers.", (*COMPOSE_OPTIONS, "--cpu")),
    "stop": CommandHelp(
        "Stop deployment services and remove their containers.", (*COMPOSE_OPTIONS, "--no-remove-containers"),
        "Without a name, stop stops every service and Luntu. all stops every service but Luntu. Other names are\n"
        f"{', '.join(name for name in services.NAMES if name != 'all')}.",
    ),
    "docker": CommandHelp("List or remove the deployment's containers, images, volumes and networks."),
    "research": CommandHelp("Export MS-SWIFT checkpoints as chat models, keep versions, manage Luntu accounts and call "
                            "Luntu's workspace API."),
    "export": CommandHelp(
        "Save the deployment in a portable export folder. Alias: loaf backup.",
        (*TRANSFER_OPTIONS, "--verify", "--remove", "--sha256", "--no-terminal-server", "--no-mcpo", "--no-web-search",
         "--encrypt", "--yes"),
        "Name what the export is for: transfer takes everything downloaded or built, to supply another host; local takes\n"
        "everything that was made on this deployment; backup takes both. Or name types: source, config, installers, images,\n"
        "models, models-research, datasets-hub, datasets-own, datasets-sources, chats, terminals, tools, models-training,\n"
        "accounts, projects, secrets and telemetry. project means config and installers; volumes groups the deployment's data\n"
        "volumes. terminals adds chats; projects and secrets add accounts. Only their names take datasets-sources, the files of\n"
        "[luntu] sources_dir, and secrets, the passwords of the accounts, of OpenLIT and of the exports, which encrypts.\n"
        "Without types, export takes what [transfer] default_export and default_images_included name, as far as the\n"
        "deployment has it; named types take exactly those, and images then saves every image group.\n"
        "Export compares its parts with the newest export of the namespace, prints the table and asks\n"
        "'Proceed? [y/N]' before it changes anything. Without a terminal it refuses unless you add --yes.\n"
        "--dry-run prints the table and stops. --verify checks an existing archive instead; use --archive.\n"
        "--remove deletes the export folder that --archive names, after a confirmation. 'loaf inspect' lists them.\n"
        "Models are saved as they are stored; 'loaf model export' writes one model for another host.",
    ),
    "import": CommandHelp(
        "Import selected types from an export. Alias: loaf restore. Local model files use 'loaf model import'.",
        (*TRANSFER_OPTIONS, "--sha256", "--with-project", "--delete", "--replace", "--yes"),
        "Types and purposes are those of export. Omit them to import everything in the archive.\n"
        "models are added to the model store; add --delete to remove those that the archive lacks. models-research, datasets-hub\n"
        "and datasets-sources add what is missing, and accounts are merged. Other data must be new or empty here; --replace\n"
        "replaces it instead, puts it back if the import fails, but not files and images, and restarts the services that run.\n"
        "source replaces the archived files in the project.\n"
        "Import prints each part as this host holds it and as the archive records it, and asks 'Proceed? [y/N]'\n"
        "before it changes anything. Without a terminal it refuses unless you add --yes. It warns when neither\n"
        "the archive nor this host has the Ollama or Open WebUI image. It starts no service; 'loaf run' starts\n"
        "Luntu, and 'loaf run offline' replays the saved model definitions with chat.\n"
        + ADOPT_NOTE.rstrip("\n"),
    ),
    "inspect": CommandHelp(
        "List the exports of the deployment, or show the parts, sizes and creation date of one.",
        ("--config-dir", "--namespace"),
        "Without PATH, inspect lists the folders in [transfer] backup_dir. 'loaf export --remove --archive NAME' deletes one.\n"
        "PATH is any host path to an export folder or its .tar.gz archive. Only loaf.json and filesystem metadata are\n"
        "read; nothing is verified, changed or hashed. The parts, their files and sizes, archive time and launcher\n"
        "presence come from the manifest and the files. In Luntu the guard inspects the host path read-only.",
    ),
    "activity": CommandHelp(
        "List the newest changes from Luntu's activity list, sign-ins and account changes.", ("--config-dir", "--namespace"),
        "The list also holds the changes that this command line made since Luntu's first start, with the host user.\n"
        "Previews, declined questions and commands that only read are not recorded. -v adds the Docker commands."),
    "model": CommandHelp("List, download, import, export, rename or remove one model."),
    "integration": CommandHelp("Print a host integration."),
    "secrets": CommandHelp(
        "List the secrets of the deployment, with -v their values, encrypt them, renew one or manage the export passwords.",
        ("--config-dir", "--namespace", "--dry-run", "--yes", "--allow-secrets-printing", "--password-stdin"),
        "'encrypt' asks for the password of the Luntu account admin and encrypts every secret in the settings database\n"
        "with it. From then on -v asks for that password too. The services keep their own copies and need none.\n"
        "'derive' makes the export password from the password of the Luntu account admin, so that a deployment with the same\n"
        "password imports the exports without being asked. Both administrators then need the same password.\n"
        "'renew NAME' creates a new value and starts the services that use it again, after a confirmation.\n"
        "--dry-run shows these services.\n"
        "An export password that is renewed, derived or replaced by an import stays as a former one, for the exports that\n"
        "need it. 'remove NAME' forgets such a former export password."),
    "test": CommandHelp(
        "Run the verification suite from the checkout or Debian package.",
        ("--config-dir", "--dry-run", "--max-runtime", "--min-runtime", "--max-total-runtime", "--full", "--badges",
         "--fresh-runtimes", "--check-deps"),
        "Without words, loaf test runs the baseline: the tests that need only the host and take at most "
        f"{testgroups.BASELINE_LIMIT:g} s.\n"
        f"Parts add optional tests: {', '.join(testgroups.PART_NAMES)}; all is every part.\n"
        f"Groups narrow the selection: {', '.join(testgroups.GROUP_IDS)}.\n"
        "TEST names a test module, class or method, such as test_config or test_config.ConfigTests; a named test\n"
        "runs whatever its part. 'last' repeats the most recent selection with words or runtime options, 'failed'\n"
        "runs the tests that failed in the most recent run.\n"
        "The runtime options filter the selection by the measured runtimes; without a part word they start from every\n"
        "part whose prerequisites this host has. DURATION is a number with ms, s, min or h, such as 500ms or 5min.\n"
        f"The parts {' and '.join(testgroups.PROFILED_PARTS)} run a small profile; --full runs their full profile, which\n"
        "a release check takes.\n"
        "--fresh-runtimes stores this run's runtimes of the tests that run in place of their moving means, after a\n"
        "change that made them faster or slower.\n"
        "--dry-run lists the selection, with -v each test and its estimate. --check-deps reports which parts have\n"
        "every dependency.",
    ),
}
INTEGRATION_HELP = {
    "systemd": CommandHelp("Print a systemd unit that starts the deployment.",
                           ("--config-dir", "--namespace", "--cpu", "--mode")),
    "continue": CommandHelp("Print Continue YAML for the selected models.", ("--config-dir", "--models-file")),
    "kilo": CommandHelp(
        "Print Kilo Code JSONC for the selected models.", ("--config-dir", "--models-file"),
        "Save the output and merge it into Kilo Code's Global Config.\n"
        "Set OPEN_WEBUI_API_KEY in VS Code's environment. See 'loaf docs integrations'.",
    ),
    "tether": CommandHelp("Print Open WebUI Tether installation instructions."),
    **{server: CommandHelp(f"Print a reverse proxy configuration for {server}: Open WebUI and insight "
                           "dashboards that have an https url.", ("--config-dir",))
       for server in integrations.REVERSE_PROXIES},
}
DOCKER_HELP = {
    "ps": CommandHelp("List the deployment's containers, images, volumes and networks.", ("--config-dir", "--namespace")),
    "rm": CommandHelp(
        "Remove the deployment's Docker resources of the selected types, or single ones by name.",
        ("--config-dir", "--namespace", "--dry-run", "--force"),
        "NAME is a container, image, volume or network as 'loaf docker ps' lists it. One that a container uses stays,\n"
        "and so does the volume with the settings and secrets.\n"
        "Types are all, containers, images, volumes and networks. rm lists the resources\n"
        "and asks before it removes them. Volumes hold the models, the Open WebUI accounts\n"
        "and chats and the terminal user folders: save them first with loaf export.\n"
        "Networks, volumes and images can go once the deployment has no containers.",
    ),
    "prune": CommandHelp(
        "Remove stopped service containers, unused networks and untagged images of the deployment.",
        ("--config-dir", "--namespace", "--dry-run", "--force", "--cache"),
        "prune lists what it found and asks. Chat containers, volumes and tagged images stay.\n"
        "--cache also cleans Docker's unused build cache, which all projects on this host share,\n"
        "and the GPU kernel cache of the deployment's Ollama while Ollama is stopped."),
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
    "list": CommandHelp(
        "List the models for MS-SWIFT, the checkpoints of Luntu's runs and their GGUF exports.", RESEARCH_OPTIONS,
        "Each model shows what Luntu takes as the model.\n"
        "Each checkpoint below ui/ shows its path for 'loaf research export', LoRA, full or why export refuses it,\n"
        "base model, step, last train loss and last evaluation scores as the training logged them, and the exports made\n"
        "from it. Each export shows its checkpoint, chat model and GGUF SHA-256, whether Ollama still serves that\n"
        "GGUF, and its latest measurement."),
    "export": CommandHelp(
        "Convert an MS-SWIFT checkpoint to a GGUF file and import it into Ollama as a chat model.",
        (*RESEARCH_OPTIONS, "--dry-run", "--as", "--quantization", "--template"),
        "CHECKPOINT is a checkpoint folder below ui/ of the research training volume, given relative to ui/ as\n"
        "'loaf research list' shows it, such as output/qwen2.5-0.5b-instruct/v0-20261212-101010/checkpoint-50, LoRA or\n"
        "full-parameter, trained on a research model of the store.\n"
        "Without CHECKPOINT, the newest one that can be exported is taken. --as names the chat model; the same name again\n"
        "replaces the model of the earlier export, and never another model or a kept version. Quantizations: " + ", ".join(training.QUANTIZATIONS) + " (default Q8_0)."),
    "measure": CommandHelp(
        "Measure an exported chat model through the running Ollama on a custom dataset.",
        (*RESEARCH_OPTIONS, "--dry-run", "--dataset", "--type", "--limit"),
        "EXPORT is a folder name of 'loaf research list'. --dataset names a .jsonl file of a settings layer's\n"
        "research/datasets/ folder, in EvalScope's general_qa format (question and answer, scored with BLEU and Rouge)\n"
        "or general_mcq format (question, choices A to J and answer, scored by accuracy); --type overrides the format\n"
        "that loaf detects from the first record. --limit measures only the first N records. Ollama must serve the\n"
        "export's exact GGUF. The result is\n"
        "written to measure-<UTC time>/ in the export folder and shown by 'loaf research list'."),
}
RESEARCH_HELP["ui-account"] = CommandHelp(
    "List Luntu's accounts, create or change one, or print a new password for it.",
    (*RESEARCH_OPTIONS, "--role", "--rename", "--block", "--unblock", "--remove", "--yes"),
    "Without NAME, the command lists the accounts with their roles. NAME is a lower-case account name. NAME alone\n"
    "creates the account, or gives an existing one a new password and lets it sign in again if it was blocked. The\n"
    f"password is generated and printed. --role gives the account another role; a new account gets {accounts.HOST_ROLE}\n"
    "without it. --role, --rename, --block and --unblock keep the password of an existing account. Luntu's account\n"
    "panel also sets single permissions. --remove deletes the account with its trainings, datasets and checkpoints.\n"
    "The last administrator stays. The host's Docker users can always reach Luntu this way.",
)
RESEARCH_HELP["jobs"] = CommandHelp(
    "List the research jobs of a Luntu account, newest first.", (*RESEARCH_OPTIONS, "--account"),
    "Shows the ID, type, status, progress and title of every training, evaluation, dataset, export and download job.\n"
    "--account selects the Luntu account; without it the first administrator's jobs are listed. Luntu must run.",
)
RESEARCH_HELP["wait"] = CommandHelp(
    "Wait for a research job and end with its result.", (*RESEARCH_OPTIONS, "--account"),
    "ID comes from 'loaf research jobs' or from the answer of 'loaf research api POST /api/runs'. The exit status is 0\n"
    "when the job succeeded and 1 when it failed, was cancelled or is unknown. Ctrl+C ends the waiting, not the job.",
)
RESEARCH_HELP["cancel"] = CommandHelp(
    "Cancel a waiting or running research job.", (*RESEARCH_OPTIONS, "--account"),
    "ID comes from 'loaf research jobs'. Checkpoints that the job has saved stay.",
)
RESEARCH_HELP["keep"] = CommandHelp(
    "Keep the current version of an exported chat model as NAME:VERSION.", RESEARCH_OPTIONS,
    "Exports of NAME replace NAME:latest and never a kept version. Ollama must run. 'loaf model rm NAME:VERSION'\n"
    "removes a version.",
)
RESEARCH_HELP["api"] = CommandHelp(
    "Call Luntu's JSON workspace API as a Luntu account, for scripting and operations without a dedicated command.",
    (*RESEARCH_OPTIONS, "--dry-run", "--account", "--file", "--field"),
    "METHOD is GET, POST, PUT, DELETE or PATCH and PATH starts with /api/, for example:\n"
    "  loaf research api GET /api/projects\n"
    "  loaf research api POST /api/projects '{\"name\": \"my-training\"}'\n"
    "  loaf research api POST /api/datasets --field name=qa --field project=PROJECT --file file=qa.jsonl\n"
    "  loaf research api POST /api/runs/ID/cancel '{}'\n"
    "  loaf research api GET /api/recipes\n"
    "The JSON operand is the request body. --file FIELD=PATH uploads a file as a multipart form field and --field\n"
    "NAME=VALUE adds multipart text fields. --account selects a Luntu account by id or name; without it the first\n"
    "administrator account is used. The command runs with that account's permissions and prints the JSON answer.\n"
    "Luntu's API routes are listed in docs/luntu/research.md (Luntu, the research web UI); 401/403 answers name the\n"
    "missing sign-in or permission.",
)
RESEARCH_OPERANDS = {"list": "", **training.COMMANDS, "ui-account": "[NAME]", "keep": "NAME VERSION",
                     "jobs": "", "wait": "ID", "cancel": "ID",
                     "api": "METHOD PATH [JSON]"}
MODEL_OPTIONS = (*DEPLOYMENT_OPTIONS, "--models-file")
MODEL_HELP = {
    "import": CommandHelp(
        "Import a local GGUF file or Hugging Face folder as a model, without network access.",
        (*MODEL_OPTIONS, "--as"),
        "PATH is a GGUF file or a folder that 'loaf model export' wrote (a Modelfile and the files it names, such\n"
        "as a vision projector), which 'ollama create' registers in the Ollama volume as a chat model, or a folder\n"
        "in Hugging Face safetensors layout, which becomes a research model in its own folder of the\n"
        "models-research volume. --as names it: the entry [models.chat.NAME] or [models.research.NAME] that loaf\n"
        "then adds, with PATH, to the model list in effect. An existing entry or\n"
        "Ollama name is never replaced.\n"
        "A chat import stops the chat services that run and starts them again afterwards; without one running, it\n"
        "prints the command that starts them."),
    "export": CommandHelp(
        "Copy a model out of the volumes, so that 'loaf model import' can take it on another host.",
        (*MODEL_OPTIONS, "--to"),
        "NAME is a chat model of the model list or of Ollama, or a research model. A chat model leaves its Modelfile\n"
        "and every file that the Modelfile names (model.gguf and further files, such as a vision projector) in\n"
        "--to DIR, copied straight from the volume, and its saved definition in the Ollama volume is written\n"
        "again from Ollama's current one. A research model leaves its files in DIR. DIR must be new or empty."),
}
MODEL_HELP["list"] = CommandHelp(
    "List the chat and research models, and the models of the model list that are missing.", (*DEPLOYMENT_OPTIONS, "--models-file"),
    "Ollama does not have to run. default marks the models of the model list; 'loaf download models' brings missing ones.")
MODEL_HELP["download"] = CommandHelp(
    "Download a chat model from Hugging Face by its current commit.", (*DEPLOYMENT_OPTIONS, "--as"),
    "SOURCE is OWNER/REPO:QUANTIZATION, such as ibm-granite/granite-4.0-h-350m-GGUF:Q4_K_M. loaf checks the file\n"
    "against the SHA-256 that Hugging Face lists and imports it. --as names the model; without it, the name is the\n"
    "repository's with the quantization as its version.",
)
MODEL_HELP["rename"] = CommandHelp(
    "Rename a chat model or a research model.", (*DEPLOYMENT_OPTIONS, "--research"),
    "A chat model needs a running Ollama. Chats and Open WebUI settings that name the old model have to select the\n"
    "new one. --research names a folder of the research models, whose checkpoints keep the old path.",
)
MODEL_HELP["rm"] = CommandHelp(
    "Remove a chat model or a research model for good.", (*DEPLOYMENT_OPTIONS, "--research", "--yes"),
    "NAME is a chat model such as ferry:v1; without a version it is NAME:latest. The saved definition goes too, so the\n"
    "model does not return at the next offline start, and the export of 'loaf research export'. Ollama must run.\n"
    "--research removes a research model instead, named as 'loaf research list' shows it.",
)
MODEL_OPERANDS = {"list": "", "download": "SOURCE", "import": "PATH", "export": "NAME", "rename": "NAME NEW", "rm": "NAME"}
CONFIG_HELP = {
    "list": CommandHelp(
        "Print every setting with its value and where the settings come from.", ("--config-dir", "--namespace"),
        "The Luntu settings database supplies the settings once it exists, read through the Luntu backend;\n"
        "otherwise the internal seed defaults do. Change settings in Luntu's web UI."),
    "export": CommandHelp(
        "Write all settings, or the Luntu accounts and their permissions, to one file.",
        ("--config-dir", "--namespace", "--dry-run"),
        "FILE ends in .ini for the settings or in .json for the accounts. It holds no password and no secret.\n"
        "Load settings on Luntu's Configuration page; 'loaf config import' reads accounts."),
    "import": CommandHelp(
        "Merge the accounts of a file into Luntu's accounts.", ("--config-dir", "--namespace", "--dry-run"),
        "FILE is an accounts file (.json) of 'loaf config export' or one of the automatic copies. An administrator that\n"
        "exists is never changed, and no account is removed. New accounts are blocked until they get a password."),
}
CONFIG_OPERANDS = {"list": "", "export": "FILE", "import": "FILE"}
SUBCOMMAND_HELP = {"integration": INTEGRATION_HELP, "docker": DOCKER_HELP, "completion": COMPLETION_HELP,
                   "research": RESEARCH_HELP, "model": MODEL_HELP, "config": CONFIG_HELP}
CLI_USAGE = "%(prog)s [GLOBAL OPTIONS] COMMAND [OPTIONS]"


# argparse type for a role of Luntu's accounts, in any case.
def role_option(value: str) -> str:
    for name, *_ in accounts.ROLES:
        if name.lower() == value.lower():
            return name
    raise argparse.ArgumentTypeError(f"no role {value}. Choose from {', '.join(entry[0] for entry in accounts.ROLES)}")


# argparse type for a non-negative readiness timeout in seconds (LCH-7).
def wait_timeout_option(value: str) -> int:
    try:
        return config.wait_timeout_value(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{value!r}: expected 0 to wait without a limit or a positive number "
                                         f"of seconds up to {config.WAIT_TIMEOUT_MAX} (one week)") from exc


# argparse type for a duration of loaf test: 500ms, 0.5s, 5min or 1h.
def duration_option(value: str) -> float:
    try:
        return config.duration(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{value!r}: {exc}") from exc


# argparse type for a 64-digit hexadecimal SHA-256 (BAK-3).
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
    add("--dry-run", action="store_true", help="Preview without changing anything. Most commands also run no Docker command; export, import "
                                  "and model export read Docker state and the archive, and change nothing.")
    add("--models-file", type=Path, metavar="PATH", help="Select the model INI for this run.")
    add("--backup-dir", type=Path, metavar="PATH", help="Override the configured backup directory.")
    add("--archive", type=Path, metavar="PATH",
        help="Select an export folder or archive file. Use - to read the archive from standard input.")
    add("--sha256", type=sha256_option, metavar="HEX",
        help="Refuse an archive file whose SHA-256 differs, before anything changes.")
    add("--with-project", action="store_true", help="Import into the current directory as a project.")
    add("--verify", action="store_true", help="Check an existing export's hashes and image platforms without Docker.")
    add("--yes", action="store_true", help="Proceed without asking. Needed where there is no terminal.")
    add("--no-terminal-server", action="store_true",
        help="Leave out the Open Terminal image and the terminal user volume; import then disables "
             "the terminal server.")
    add("--no-mcpo", action="store_true",
        help="Leave out the MCPO image and state. Import disables MCPO and removes its saved WebUI connections.")
    add("--no-web-search", action="store_true",
        help="Leave out the SearXNG web search image. Import then disables web search.")
    add("--delete", action="store_true", help="Mirror the archived models: delete destination model data absent from it.")
    add("--no-remove-containers", dest="remove_containers", action="store_false", default=None,
        help="Keep the stopped service containers and their logs.")
    add("--cpu", action="store_true", help="Use CPU inference instead of the configured NVIDIA or AMD GPU.")
    add("--mode", dest="boot_mode", choices=BOOT_MODES, metavar="MODE",
        help=f"The run that the unit starts at boot: {', '.join(BOOT_MODES)} (default: {RUN_LAST}). "
             f"{services.LUNTU} is a run without names, {RUN_LAST} repeats the most recent run.")
    add("--allow-root", action="store_true",
        help="Let root change a project that another user owns, which leaves files that user cannot change.")
    add("--badges", action="store_true", help="Record test results and update the badges of the parts that ran.")
    add("--allow-secrets-printing", action="store_true",
        help="With secrets -v, print the secret values without asking.")
    add("--password-stdin", action="store_true",
        help="Read the Luntu or export password from the first line of standard input. A new export is then encrypted with "
             "it instead of the saved export password; in a terminal loaf asks for it without showing it.")
    add("--encrypt", action=argparse.BooleanOptionalAction, default=None,
        help="Encrypt the export with the export password, or not (default: [transfer] encrypt_exports).")
    add("--check-deps", action="store_true", help="Report which test parts have every dependency, without running them.")
    add("--fresh-runtimes", action="store_true",
        help="Store the runtimes that this test run measures in place of the moving means of those tests.")
    add("--max-runtime", type=duration_option, metavar="DURATION",
        help="Run only the selected tests whose estimated runtime is at most DURATION, such as 500ms.")
    add("--min-runtime", type=duration_option, metavar="DURATION",
        help="Run only the selected tests whose estimated runtime is above DURATION.")
    add("--max-total-runtime", type=duration_option, metavar="DURATION",
        help="Run the selected tests fastest first while their estimated runtimes add up to at most DURATION, such as 300s.")
    add("--full", action="store_true",
        help="clean: also remove generated installation files. test: run the full profile of the parts "
             f"{' and '.join(testgroups.PROFILED_PARTS)}, as a release check does.")
    add("--full-licenses", action="store_true",
        help="Include full bundled notice texts in the standalone's LICENSE.txt.")
    add("--default-config-dir", type=Path, metavar="DIR",
        help="Build with defaults from DIR (default: config/ in the source checkout).")
    add("--reset-version-counter", action="store_true", help="Reset the local package build counter.")
    add("--repository-dir", type=Path, metavar="DIR",
        help="Create the APT test repository in DIR (default: the installer cache, which exports carry).")
    add("--accept-cache", action="store_true",
        help="Print the hashes of cached installers that loaf on this host did not record, and use them from now on.")
    add("-f", "--force", action="store_true",
        help="Replace what the named setup parts would keep, or remove without asking for confirmation.")
    add("--wait-timeout", type=wait_timeout_option, metavar="SECONDS",
        help="Override the service readiness wait. 0 waits without a limit.")
    add("-a", "--attach", action="store_true", help="Follow live Compose logs after the workflow.")
    add("--no-cache", action="store_true", help="Build every step again instead of taking it from Docker's build cache.")
    add("--cache", action="store_true",
        help="Also clean the unused build cache of all projects on this host and Ollama's GPU kernel cache.")
    add("--replace", action="store_true",
        help="Replace the current data of the imported types; chat models are still added. The data of volumes is put back if "
             "the import fails.")
    add("--research", action="store_true", help="Name a research model instead of a chat model.")
    add("--with-apt-repos", action="store_true",
        help="Apply the [open_terminal] APT settings to the terminal image build.")
    add("--template", metavar="NAME", help="MS-SWIFT chat template in place of the one in the checkpoint's args.json.")
    add("--as", dest="as_name", metavar="NAME",
        help="Name of the new model: the Ollama chat model that a checkpoint export becomes, or the model list "
             "entry that 'model import' adds.")
    add("--to", type=Path, metavar="DIR", help="New or empty folder that 'model export' writes the model to.")
    add("--dataset", metavar="FILE", help="Dataset file name below research/datasets/ of a settings layer.")
    add("--type", dest="dataset_type", choices=training.MEASURE_TYPES, metavar="TYPE",
        help="Dataset format: " + ", ".join(training.MEASURE_TYPES) + " (default: detected).")
    add("--limit", type=int, metavar="N", help="Use only the first N dataset records.")
    add("--remove", action="store_true", help="Remove the Luntu account, or with export the folder that --archive names.")
    add("--role", type=role_option, metavar="ROLE",
        help="Role of the Luntu account: " + ", ".join(entry[0] for entry in accounts.ROLES) + ".")
    add("--rename", metavar="NEW", help="Give the Luntu account another name.")
    add("--block", dest="blocked", action="store_true", default=None, help="Sign the Luntu account out and refuse its sign-in.")
    add("--unblock", dest="blocked", action="store_false", default=None, help="Let the Luntu account sign in again.")
    add("--quantization", choices=training.QUANTIZATIONS, metavar="TYPE",
        help="GGUF type of the export: " + ", ".join(training.QUANTIZATIONS) + " (default Q8_0).")
    add("--account", metavar="NAME", help="Luntu account id or name that the research command acts as (default: the first administrator).")
    add("--file", dest="api_files", action="append", default=[], metavar="FIELD=PATH",
        help="Upload PATH as the multipart form field FIELD in research api (repeatable).")
    add("--field", dest="api_fields", action="append", default=[], metavar="NAME=VALUE",
        help="Add multipart form field NAME=VALUE in research api (repeatable).")
    if selected is None:
        # Former options only point to their new form.
        for flag in (*RENAMED_OPTIONS, "--link-docker-project"):
            # GEN-4
            parser.add_argument(flag, dest=f"renamed_{flag[2:].replace('-', '_')}",
                                action="store_true", help=argparse.SUPPRESS)


# Format a command table with summaries aligned after the widest name.
def help_listing(heading: str, commands: dict[str, CommandHelp]) -> str:
    width = max(map(len, commands))
    rows = (f"  {name:<{width}}  {details.summary}" for name, details in commands.items())
    return "\n".join((heading, *rows))


# Show the operands a command or subcommand accepts in its usage line.
def command_arguments(command: str, subcommand: str | None = None) -> str:
    """The arguments that a command or a subcommand takes after its name, for its usage line."""
    if command == "inspect":
        return "[PATH] [OPTIONS]"
    if command in TRANSFER_MODES:
        return "[OPTIONS] [TYPE ...]"
    if command in (*INSTALL_MODES, "download"):
        return "[OPTIONS] [PART ...]"
    if command == "package":
        return "[OPTIONS] [TARGET ...]"
    if command == "research" and subcommand is not None:
        operand = RESEARCH_OPERANDS[subcommand]
        return f"{operand} [OPTIONS]" if operand else "[OPTIONS]"
    if command == "model" and subcommand is not None:
        return f"{MODEL_OPERANDS[subcommand]} [OPTIONS]".strip()
    if command == "config" and subcommand is not None:
        return f"{CONFIG_OPERANDS[subcommand]} [OPTIONS]".strip()
    if command == "run":
        return f"[OPTIONS] [{RUN_LAST}|online|offline|SERVICE ...]"
    if command in ("stop", "restart"):
        return "[OPTIONS] [SERVICE ...]"
    if command in ("build", "upgrade"):
        return "[OPTIONS] [IMAGE ...]"
    if command == "test":
        return f"[OPTIONS] [{TEST_LAST}|{TEST_FAILED}|PART|GROUP|TEST ...]"
    if command == "secrets":
        return "[OPTIONS] [encrypt|derive|renew NAME|remove NAME]"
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
    canonical = TRANSFER_ALIASES.get(command, command) if command else ""
    prog = " ".join(part for part in ("loaf", command, subcommand) if part)
    usage = CLI_USAGE if command is None else f"%(prog)s {command_arguments(canonical, subcommand)}"
    options: tuple[str, ...] = ()
    if command is None:
        description = f"{__doc__}\n\n{help_listing('Commands', COMMAND_HELP)}"
        notes = "Run 'loaf COMMAND --help' for command options.\nSee docs/loaf/cli-help.md for the full reference."
    elif canonical == "integration" and subcommand is None:
        description = f"{COMMAND_HELP[canonical].summary}\n\n{help_listing('Integrations', INTEGRATION_HELP)}"
        notes = "Run 'loaf integration INTEGRATION --help' for integration options."
    elif canonical in SUBCOMMAND_HELP and subcommand is None:
        description = f"{COMMAND_HELP[canonical].summary}\n\n{help_listing('Commands', SUBCOMMAND_HELP[canonical])}"
        notes = f"Run 'loaf {canonical} COMMAND --help' for command options."
    else:
        details = COMMAND_HELP[canonical] if subcommand is None else SUBCOMMAND_HELP[canonical][subcommand]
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
    return environment is not None and environment != "" and Path(environment).resolve() == Path(sys.prefix).resolve()


# The project of a command without --project-dir: the current folder, else the one that holds the activated virtualenv (CFG-4).
def default_project(mode: str | None = None) -> Path:
    folder = Path.cwd().resolve()
    # Setup makes the current folder a project, and import adopts the export folder that it runs in.
    if mode in INSTALL_MODES or project_ready(folder, folder / "config") or (mode == "import" and transfer.is_bundle(folder)):
        return folder
    if active_virtualenv():
        environment = Path(sys.prefix).resolve()
        # A checkout keeps its virtualenv in its data directory.
        checkout = environment.parents[len(setup.VENV_DIR.parts) - 1]
        for project in (environment.parent, *((checkout,) if checkout / setup.VENV_DIR == environment else ())):
            if project_ready(project, project / "config"):
                return project
    return folder


# True when a follow-up command can use the backup's local launcher.
def own_launcher(project: Path) -> bool:
    """Whether follow-up commands can use the export's local fallback."""
    launcher = project / transfer.LAUNCHER
    return (project == Path.cwd().resolve() and not assets.system_deployment_installed()
            and not launcher.is_symlink() and transfer.standalone_executable(launcher))


# Pick a launcher the caller can actually run for follow-up commands.
def next_command(project: Path, config_dir: Path | None, namespace_name: str | None, *arguments: str,
                 system: bool = False) -> str:
    """A copyable follow-up command with a launcher available to the caller.

    It names the project only when loaf would not find it. The Debian package always needs the name, because it selects
    the system deployment by default.
    """
    command = project_command(project, config_dir, namespace_name, system=system)
    if project == default_project() and not system and not assets.debian_package():
        option = command.index("--project-dir")
        del command[option:option + 2]

    if not system and own_launcher(project):
        command[:command.index("loaf") + 1 if "loaf" in command else 1] = ["./loaf"]
    elif command[:3] == [sys.executable, "-m", "loaf"]:
        entry = project / setup.VENV_DIR / "bin/loaf"
        if active_virtualenv():
            command[:3] = ["loaf"]
        elif os.access(entry, os.X_OK) and (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file():
            command[:3] = [str(entry.relative_to(project) if project == Path.cwd().resolve() else entry)]

    return display_command([*command, *arguments])


# How to select a project in a folder that is none, naming the source checkout that this loaf runs from.
def project_hint(system: str = "--system") -> str:
    checkout = Path(__file__).resolve().parents[3]
    example = (f", for example --project-dir {shlex.quote(str(checkout))}"
               if (checkout / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file() else "")
    return f"Select a project with --project-dir PATH{example}, or the Debian deployment with {system}."


# Point at the bundled guides using a launcher available here.
def docs_hint(project: Path) -> str:
    # Without options, the command ends in --project-dir PATH, which docs does not take.
    loaf = ["./loaf"] if own_launcher(project) else project_command(project, None, None)[:-2]
    return f"Read the guides with {display_command([*loaf, 'docs'])}, for example {display_command([*loaf, 'docs', 'transfer'])}."


# Tell a system installation how to import this export.
def system_restore_hint(backup: Path) -> str:
    command = [str(assets.SYSTEM_LAUNCHER), "--system", "import", "--archive", str(backup)]
    return ("Import the export into the installed Debian deployment.\n"
            f"  sudo {display_command(command)}")


# Explain the next steps for a directory that is only a backup.
def backup_folder_hints(folder: Path) -> str:
    """The typical next steps for a directory that holds an export and no project."""
    if assets.system_deployment_installed():
        return f"{folder} is an export folder.\n{system_restore_hint(folder)}"

    loaf = display_command([str(folder / transfer.LAUNCHER)])
    lines = [
        f"{folder} is an export folder. The typical next steps in it are:",
        "  ./loaf setup        make the folder the project; the export moves to exports/",
        "  ./loaf import       import everything in the export",
        "  ./loaf run          start Luntu",
        "To keep the export unchanged, run its loaf from a new project directory instead:",
        f"  mkdir -p ~/loaf && cd ~/loaf && {loaf} setup && {loaf} import",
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


# Choose packaged defaults: the selected directory, else the working config/ of the source checkout.
def package_defaults(project: Path, selected: Path | None, staging: Path) -> tuple[Path, str]:
    """The package defaults: the selected directory, else the working config/ tree.

    Local builds use the working config/ so uncommitted setting changes reach the packages; release tag builds use
    the tag's own config/ copy because their checkout is the tag.
    """
    if selected is not None:
        directory = (project / selected).resolve()
        return directory, str(directory)
    directory = (project / "config").resolve()
    return directory, str(directory)

# Delegate a test run into a checkout's editable virtualenv.
def run_debian_checkout_test_command(checkout: Path, arguments: Sequence[str]) -> int:
    environment = checkout / setup.VENV_DIR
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
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


# Describe this installation and the paths it uses (DOC-1).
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
        data_dir = assets.storage_dir(project)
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


# The seed and CLI files of the deployment layers that exist, packaged defaults excluded.
def settings_files(layers: Sequence[Path]) -> list[str]:
    names = [(directory, name) for position, directory in enumerate(layers) if position
             for name in (config.LUNTU_CONFIG_NAME, config.CLI_CONFIG_NAME)]
    return [str(directory / name) for directory, name in names if (directory / name).is_file()]


# List the settings files active for this deployment.
def report_settings(layers: Sequence[Path], env_file: Path | None) -> None:
    """List the settings files in effect; env_file is the project's .env when docker_env_enable lets Compose read it."""
    files = settings_files(layers)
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
def docker_resources(command: str, types: Sequence[str], namespace: str, project: Path, *, dry_run: bool, force: bool,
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

    with project_lock(project):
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

        if not confirm_removal(f"Remove {resources.quantity(total, 'resource')}?", force):
            return 1

        status = statusline.Steps(setup.data_path(project, Path("dist/logs/docker-rm.log")), verbose=verbose,
                                  runtimes_path=runtimes.path_for(project))
        removed = resources.remove(namespace, types, verbose=verbose, status=status)

        if "volumes" in types:
            # The settings went with their volume: the next first start seeds them again.
            luntu.clear_settings_cache(project, namespace)

    print(f"Removed {resources.quantity(removed, 'Docker resource')} of deployment {namespace}.")
    return 0


# Ask before a removal: --force skips the question, and without a terminal only --force removes.
def confirm_removal(question: str, force: bool) -> bool:
    if force:
        return True
    if not sys.stdin.isatty():
        print("Error: Confirm the removal in a terminal, or add --force.", file=sys.stderr)
        return False
    try:
        answer = input(f"\n{question} [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() in ("y", "yes"):
        return True
    print("Nothing removed.")
    return False


# loaf docker rm NAME: remove single resources, as Luntu's Images and Volumes pages do (CTL-5, CTL-6).
def remove_named_resources(names: Sequence[str], namespace: str, project: Path, *, dry_run: bool, force: bool,
                           verbose: bool) -> int:
    with nullcontext() if dry_run else project_lock(project):
        chosen = resources.select(namespace, names)
        print(resources.report(namespace, chosen), flush=True)
        if dry_run:
            return 0
        if warning := resources.data_warning(chosen):
            print("\n" + warning, flush=True)
        if not confirm_removal(f"Remove {resources.quantity(sum(map(len, chosen.values())), 'resource')}?", force):
            return 1
        status = statusline.Steps(setup.data_path(project, Path("dist/logs/docker-rm.log")), verbose=verbose,
                                  runtimes_path=runtimes.path_for(project))
        removed = resources.remove_selected(chosen, verbose=verbose, status=status)
    print(f"Removed {resources.quantity(removed, 'Docker resource')} of deployment {namespace}.")
    return 0


# loaf docker prune: what Luntu's cleanup buttons remove.
def prune_resources(namespace: str, project: Path, *, cache: bool, dry_run: bool, force: bool, verbose: bool) -> int:
    with nullcontext() if dry_run else project_lock(project):
        found = resources.leftovers(namespace)
        total = sum(map(len, found.values()))
        print(resources.report(namespace, found, title="Leftovers of deployment"), flush=True)
        kernels = resources.kernel_cache(namespace) if cache else None
        if cache:
            print("\nBuild cache: the unused cache of every project on this host, not only of loaf. The next builds take longer.",
                  flush=True)
        if kernels == "idle":
            print(f"GPU kernel cache of Ollama in {namespace}-models: the first answer of each model after the next start "
                  "takes longer.", flush=True)
        elif kernels == "running":
            print(f"GPU kernel cache of Ollama in {namespace}-models: stays, because Ollama runs.", flush=True)
        if not total and not cache:
            print("\nNothing to remove.")
            return 0
        if dry_run:
            return 0
        question = " and ".join([*([resources.quantity(total, "leftover")] if total else []),
                                 *(["this host's unused build cache"] if cache else []),
                                 *(["Ollama's GPU kernel cache"] if kernels == "idle" else [])])
        if not confirm_removal(f"Remove {question}?", force):
            return 1
        status = statusline.Steps(setup.data_path(project, Path("dist/logs/docker-rm.log")), verbose=verbose,
                                  runtimes_path=runtimes.path_for(project))
        resources.prune(namespace, found, cache=cache, verbose=verbose, status=status, kernel_cache=kernels == "idle")
    print(f"Removed the leftovers of deployment {namespace}" + (" and the unused build cache." if cache else "."))
    return 0


# Whether the Docker client has its Compose plugin.
def compose_installed() -> bool:
    try:
        return subprocess.run(["docker", "compose", "version"], check=False, timeout=15,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# Report a failed subprocess and normalize abnormal exit codes.
def command_failure(exc: subprocess.CalledProcessError) -> int:
    program = exc.cmd if isinstance(exc.cmd, str) else exc.cmd[0]
    print(f"{program} failed (exit {exc.returncode}).", file=sys.stderr)
    if list(exc.cmd[:2]) == ["docker", "compose"] and not compose_installed():
        print("Docker Compose is not installed for this Docker client. Install it with 'loaf setup docker'.", file=sys.stderr)
    # Negative signal statuses and shell-reserved exit values become a stable
    # generic failure; ordinary Docker failures retain their useful exit code.

    return exc.returncode if 0 < exc.returncode < 126 else 1


# A missing Docker client says what to install instead of the bare system error.
def failure_text(exc: BaseException) -> str:
    if isinstance(exc, FileNotFoundError) and exc.filename == "docker":
        return luntu.DOCKER_MISSING
    return str(exc)


# Whether setup has made this directory a usable project.
def project_ready(project: Path, config_dir: Path) -> bool:
    """Whether the directory is a project: a source checkout, or a deployment with configuration files."""
    names = (config.LUNTU_CONFIG_NAME, config.CLI_CONFIG_NAME, "models.ini", mcpo.DEFINITION)
    return ((project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
            or any((config_dir / name).is_file() for name in names))


# A command that runs in config/ would otherwise take it for the project and write its lock and logs there (CFG-9).
def settings_folder_problem(project: Path, config_dir: Path | None) -> str | None:
    """Why the data folder of this project would lie in a settings folder, or None."""
    settings = [assets.system_directories()[0], *([config_dir] if config_dir else ())]
    # The config folder of a project, and a folder that holds the settings files itself.
    settings += [folder for folder in (project, *project.parents) if folder.name == "config" and project_ready(folder.parent, folder)]
    if project_ready(project, project) and not project_ready(project, project / "config"):
        settings.append(project)
    if any(assets.storage_dir(project).is_relative_to(folder) for folder in settings):
        return (f"{project} is or lies in a settings folder, where loaf writes no data. Run loaf in the project's folder, "
                "or select it with --project-dir PATH.")
    return None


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

    # The settings of the files with those of the settings database over them.
    def load(self, stored: Mapping[str, str] | None) -> config.Settings:
        return config.load(*self.layer_dirs, system=self.system_mode, stored=stored)


# What each selected setup part would do, for a dry run.
def preview_setup(parts: Sequence[str], scope: Scope, *, archive: transfer.Archive | None, venv: Path, checkout: bool,
                  force: bool, terminal_image: str, repository_dir: Path) -> None:
    """Print one description per part. archive is the backup whose installers serve the parts that would download."""
    project, config_dir, settings, system = scope.project_dir, scope.config_dir, scope.settings, scope.system_mode
    source = f" from {archive.path}" if archive is not None else ""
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
        "config": f"Create the model list in effect in {config_dir}"
                  + (f", replacing existing files and saving NAME{setup.PREVIOUS_SUFFIX} in a private temporary directory."
                     if force else " if missing."),
        "docs": f"Write the guides for loaf {assets.release_version()} to {project / docs.EXPORT_DIR}"
                + (", replacing an existing directory." if force else " if missing."),
        "apt-repository": f"Download {' '.join(setup.TEST_REPOSITORY_PACKAGES)} and the dependencies that "
                          f"{terminal_image} lacks into {repository_dir}"
                          + (", replacing it." if force else " if missing."),
        "signature-key": f"Download the release signing key from {settings.package_code_signature_key_url} and "
                         f"pin it in {config_dir / config.CLI_CONFIG_NAME} with [package] code_signature = "
                         "authentication" + (", replacing a different pinned key." if force else "."),
    }
    for part in parts:
        if part in descriptions:
            print(descriptions[part])


# What is left to do after setup: skipped parts, the GPU runtime, the virtualenv and the import of a backup.
def say_after_setup(args, scope: Scope, parts: Sequence[str], skipped: Sequence[str], *, archive: transfer.Archive | None,
                    adopted: Path | None, standalone: bool, venv: Path) -> None:
    project, settings, system = scope.project_dir, scope.settings, scope.system_mode
    checkout = not (system or standalone)
    if skipped:
        reasons = "the reasons above" if args.verbose else "the reasons that loaf --verbose setup shows"
        print(f"Skipped {', '.join(skipped)}. Run loaf setup {' '.join(skipped)} after resolving {reasons}.")
    if "toolkit" in parts and shutil.which("nvidia-smi") and setup.nvidia_runtime_missing():
        print(setup.NVIDIA_RUNTIME_HINT)
    if standalone and "config" in parts:
        print(f"Deployment ready in {project}.")
    if checkout and {"venv", "editable"} & set(parts) and Path(sys.prefix).resolve() != venv.resolve():
        activate = setup.VENV_DIR / "bin/activate" if project == Path.cwd().resolve() else venv / "bin/activate"
        print(f"Activate the virtualenv to run loaf: source {shlex.quote(str(activate))}")
    if not system and (old := setup.leftovers(project)):
        print(f"Earlier releases left {', '.join(old)} in {project}. loaf now keeps everything that it generates in "
              f"{assets.storage_dir(project)}. Move exports there that import should find, then you may remove the rest.")
    if standalone and archive is not None:
        backup = archive.path.parent if archive.executable is not None else archive.path
        # The project finds only the newest backup of its configured namespace.
        found = transfer.latest_project_backup(project, settings.backup_dir,
                                               namespace=config.namespace(settings.namespace_name))
        selection = () if found == backup else ("--archive", str(backup))
        print("Next: " + next_command(project, scope.override_dir, None, "import", *selection))
        print(docs_hint(project))
        if adopted is not None and assets.system_deployment_installed():
            print(system_restore_hint(adopted))


# Run setup parts in order, skipping inapplicable default parts (SET-1).
def setup_command(args, scope: Scope, parts: Sequence[str], *, named: set[str], archive: transfer.Archive | None,
                  adopted: Path | None, standalone: bool) -> int:
    """Run the selected setup parts in their order. What a part would replace stays unless --force is given.

    A part that the host cannot use yet stops setup when named, and is skipped with the reason otherwise.
    """
    project, config_dir = scope.project_dir, scope.config_dir
    layer_dirs, settings, namespace, system = scope.layer_dirs, scope.settings, scope.namespace, scope.system_mode
    dry_run, force = args.dry_run, args.force
    checkout = not (system or standalone)
    models_name = None if settings.models_file is not None else "models.ini"
    terminal_image = transfer.image_names(namespace, include_terminal=True)[-1]
    repository_dir = (args.repository_dir.expanduser().absolute() if args.repository_dir is not None
                      else setup.data_path(project, setup.TEST_REPOSITORY_DIR))
    venv = setup.system_test_environment(project) if system else project / setup.VENV_DIR

    # A backup's installers serve the parts that would otherwise download.
    offline = archive is not None and not checkout
    if system and "config" not in parts:
        print(f"The Debian package prepared the system deployment: settings in {config_dir}, data in {project}.")

    if dry_run:
        if args.accept_cache:
            found = installcache.problems(project)
            print(f"Accept {len(found)} file(s) of the installer cache without a matching recorded hash:\n{installcache.describe(found)}"
                  if found else "Every cached installer matches its recorded hash.")
        preview_setup(parts, scope, archive=archive if offline else None, venv=venv, checkout=checkout, force=force,
                      terminal_image=terminal_image, repository_dir=repository_dir)
        return 0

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
        "config": lambda: setup.prepare_configuration(
            config_dir, layer_dirs if not (config_dir.is_dir() and any(config_dir.iterdir())) else (layer_dirs[0],), models_name, force=force,
            **({"system": True} if system else {})),
        "docs": lambda: docs.export(project, force=force),
        "apt-repository": apt_repository,
        "signature-key": lambda: setup.pin_signature_key(
            config_dir / config.CLI_CONFIG_NAME, settings.package_code_signature_key_url,
            settings.package_code_signature_key_sha256, force=force,
            group=config_dir.stat().st_gid if system else None),
    }

    descriptions = {**SETUP_DESCRIPTIONS,
                    "venv": "Create the test virtualenv" if system else "Create the project virtualenv"}
    skipped = []

    with project_lock(project), statusline.Steps(setup.data_path(project, SETUP_LOG),
                                              verbose=args.verbose, runtimes_path=runtimes.path_for(project)) as runner:
        if checkout and set(parts) & set(HOST_PARTS):
            setup.check_checkout(project)

        if args.accept_cache:
            runner.run("Accept the installer cache", lambda: installcache.accept(project))

        if archive is not None and offline and "installers" in archive.items and set(parts) & {"docker", "toolkit", "test-packages"}:
            runner.run("Recover the installers",
                       lambda opened=archive: transfer.setup_from_archive(opened, project))

        for part in parts:
            try:
                if runner.run(descriptions[part], actions[part],
                              skip=lambda exc, part=part: isinstance(exc, setup.PartUnavailable) and part not in named) == "skip":
                    skipped.append(part)
            except (OSError, setup.SetupError, subprocess.CalledProcessError):
                if part in HOST_PARTS:
                    print("See docs/loaf/debian.md for Debian host setup.", file=sys.stderr)
                raise
        launcher = project / transfer.LAUNCHER
        if (standalone and archive is not None and archive.executable is not None
                and not assets.system_deployment_installed()
                and not (project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
                and not (launcher.exists() or launcher.is_symlink())):
            # Keep a launcher in the project; the backup folder can stay on its media.
            shutil.copyfile(archive.executable, launcher)
            launcher.chmod(transfer.file_modes(project)[1])

    say_after_setup(args, scope, parts, skipped, archive=archive, adopted=adopted, standalone=standalone, venv=venv)
    return 0


# Dispatch version, docs and completion without loading a project.
def projectless_command(args, parser, *, completion_command: str | None, docs_name: str | None,
                        inspect_path: Path | None = None, unexpected: bool) -> int:
    """Run version, docs, completion or inspect, which need no project."""
    if unexpected or args.dry_run or (args.project_dir is not None and args.mode != "inspect"):
        parser.error(f"Unexpected option for {args.mode}. See 'loaf {args.mode} --help'.")

    if args.mode == "inspect":
        try:
            print(backups.report_inspection(backups.inspect_host_path(present(inspect_path), config.ARCHIVE_VERSION_MIN)))
        except (backups.BackupError, transfer.TransferError, OSError) as exc:
            print(f"Error: {failure_text(exc)}", file=sys.stderr)
            return 1
        return 0

    if args.mode == "completion":
        try:
            print(completion.script() if completion_command == "print"
                  else completion.install() if completion_command == "install" else completion.remove())
        except OSError as exc:
            print(f"Error: {failure_text(exc)}", file=sys.stderr)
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
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1

    return 0


# Dispatch package builds and clean operations from a checkout (PKG-1).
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
            with project_lock(project_dir):
                return run_build_script(project_dir, ["bash", str(script), "--reset-version-counter"],
                                        verbose=args.verbose)

        staging = TemporaryDirectory(prefix="loaf-package-defaults-")
        default_config_dir, defaults_label = package_defaults(project_dir, args.default_config_dir,
                                                              Path(staging.name))
        for name in (config.LUNTU_CONFIG_NAME, config.CLI_CONFIG_NAME, "models.ini", mcpo.DEFINITION):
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
            print(f"Embed luntu.ini, cli.ini, models.ini and mcpo.json from {defaults_label}.")
            return 0

        if "debian" in targets and shutil.which("dpkg-deb") is None:
            raise setup.SetupError("The Debian package requires dpkg-deb. Run this build on Debian or Ubuntu.")
        mode = "--packages" if len(targets) == 2 else f"--{targets[0]}-only"
        options = ["--full-licenses"] if args.full_licenses else []
        if args.default_config_dir is not None:
            options.append(f"--default-config-dir={default_config_dir}")

        with project_lock(project_dir):
            return run_build_script(project_dir, ["bash", str(script), mode, str(project_dir / DIST_DIR), *options],
                                    verbose=args.verbose)
    except (OSError, config.ConfigError, setup.SetupError, AlreadyRunningError, subprocess.CalledProcessError) as exc:
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


# Rows of text as an aligned table; the last column is never padded.
def print_table(rows: Sequence[Sequence[str]]) -> None:
    widths = [max(map(len, column)) for column in zip(*rows)]
    for row in rows:
        print("  ".join(f"{cell:<{width}}" for cell, width in zip(row, widths)).rstrip(), flush=True)


# loaf activity: what Luntu's Activity page of System shows (CTL-12).
def activity_command(args, scope: Scope) -> int:
    require_luntu(scope)
    rows = activity.rows(scope.project_dir, scope.namespace)
    if not rows:
        print("Nothing has been changed yet.", flush=True)
        return 0
    lines = [(row["time"].replace("T", " ").rstrip("Z"), row["account"], row["status"], row["text"]) for row in rows]
    widths = [max(len(line[column]) for line in [("TIME (UTC)", "ACCOUNT", "STATUS"), *lines]) for column in range(3)]
    for line, row in zip([("TIME (UTC)", "ACCOUNT", "STATUS", "CHANGE"), *lines], [None, *rows]):
        print("  ".join((*(f"{cell:<{width}}" for cell, width in zip(line, widths)), line[3])).rstrip(), flush=True)
        if row and row["result"]:
            print(f"    {row['result']}", flush=True)
        for command in row["docker"] if row and args.verbose else ():
            print(f"    {command}", flush=True)
    return 0


# loaf inspect without a path: the exports of Luntu's Exports page (CTL-14).
def list_exports(scope: Scope) -> int:
    directory = backups.backup_dir(scope)
    found = backups.scan(directory, scope.settings.archive_version_min)
    if not found:
        print(f"No exports in {directory}. Create one with: {scope_command(scope, 'export')}", flush=True)
        return 0
    print(f"Exports in {directory}\n", flush=True)
    print_table([("NAME", "CREATED", "SIZE", "DEPLOYMENT", "CONTENTS"),
                 *((entry["name"], entry["created"][:16].replace("T", " "), transfer.format_bytes(entry["size"]),
                    entry["namespace"] or "-",
                    entry["error"] or ", ".join(item["type"] for item in entry["details"]["items"])) for entry in found)])
    return 0


# loaf export --remove --archive NAME: delete an export folder of the export directory, as Luntu's Exports page does.
def remove_export(args, scope: Scope) -> int:
    directory = args.backup_dir.resolve() if args.backup_dir else backups.backup_dir(scope)
    scope = replace(scope, settings=replace(scope.settings, backup_dir=directory))
    # A path must lead into the export directory; a bare name is one of its folders.
    path = args.archive if args.archive.parent != Path(".") else directory / args.archive
    if path.absolute().parent.resolve() != directory:
        raise transfer.TransferError(f"{args.archive} is not an export folder in {directory}. 'loaf inspect' lists the exports.")
    try:
        folder = backups.folder_of(scope, path.name)
    except backups.BackupError as exc:
        raise transfer.TransferError(f"{args.archive}: {exc} 'loaf inspect' lists the exports.") from None
    print(f"Delete the export {folder} ({transfer.format_bytes(backups.folder_size(folder))}). It cannot be undone.", flush=True)
    if args.dry_run:
        return 0
    if not confirm_transfer(args.yes):
        return 1
    with project_lock(scope.project_dir):
        backups.delete_folder(scope, folder.name)
    print(f"Deleted {folder.name}.", flush=True)
    return 0


# Ask before a transfer or a removal changes anything.
def confirm_transfer(yes: bool) -> bool:
    """Whether the transfer may go on: with --yes always, else after the user answers y at a terminal."""
    if yes:
        return True
    if not sys.stdin.isatty():
        print("Error: Confirm in a terminal, or add --yes.", file=sys.stderr)
        return False
    try:
        answer = input("\nProceed? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return False
    return True


# An export leaves the services stopped once it is complete; without an archive there is no reason to.
@contextmanager
def services_kept_on_failure(args, scope: Scope, compose: Compose):
    """Start the services again that the block stopped, when it fails or a signal ends it. Before it stops any, the block
    adds the running ones to the yielded set. It holds the project lock itself."""
    before: set[str] = set()
    with interrupts.handled():
        try:
            yield before
        except BaseException:
            interrupts.resume()
            try:
                stopped = before and before - running_services(compose)
                again = [service.id for service in services.SERVICES
                         if service.id in stopped and services.blocked(service, scope.settings) is None]
                if again:
                    print("The export failed. Start the services again that it stopped.", file=sys.stderr, flush=True)
                    start_command(args, scope, compose, again, timeout=scope.settings.wait_timeout)
            except (Exception, KeyboardInterrupt) as problem:
                print(f"The stopped services could not start again: {problem}", file=sys.stderr, flush=True)
            raise


# The services that an export stops before it saves volumes.
def export_stops(selected: Sequence[str], *, stops_services: bool, stops_luntu: bool, guarded: bool) -> list[Step]:
    steps: list[Step] = []
    if stops_services and guarded:
        # The guard cannot stop itself or the Luntu that serves the page: Luntu pauses instead.
        steps += services.stop_steps([services.SERVICE[name] for name in services.expand(["all"])], remove_containers=False)
    elif stops_services:
        steps.append(STOP_ALL)
    elif "models" in selected:
        # A model snapshot tolerates the serving backend, not the downloader.
        # Without earlier steps, the stop loads every profile, so an invalid configuration fails first.
        steps.append(Step(PROFILES, STOP_DOWNLOADER.arguments, STOP_DOWNLOADER.description))
    if stops_luntu and not stops_services and not guarded:
        steps += services.stop_steps([services.SERVICE["luntu"], services.SERVICE["runner"]], remove_containers=False)
    return steps


# What the export would do, for a dry run.
def preview_export(args, scope: Scope, destination: Path, selected: Sequence[str], *, script: Path | None,
                   executable: Path | None, skip_mcpo: bool, skip_web_search: bool) -> None:
    print("\n" + transfer.report("Export preview", ("Project", scope.project_dir), ("Deployment", scope.namespace),
                                  ("Folder", destination), ("Contents", ", ".join(selected))))
    print(f"  Loaf version  {assets.release_version()}")
    print("\nPlanned actions")
    print(f"  Build the standalone executable at {scope.project_dir / DIST_DIR / 'loaf'}" if script
          else f"  Include the standalone executable {executable}")
    if args.no_terminal_server:
        print("  Exclude the terminal server image, user volume and key")
    if skip_mcpo:
        print("  Exclude the MCPO image and state")
    if skip_web_search:
        print("  Exclude the web search image")
    if "models" in selected:
        print("  Check saved Modelfiles against the Ollama model store; a difference names "
              "'loaf model export NAME --to DIR'")


# Write or preview an export, stopping services only when types require it.
def export_password(scope: Scope) -> str:
    """The deployment's export password, checked before the export stops a service."""
    transfer.require_openssl()
    password = luntu.export_password(scope.project_dir, scope.namespace)
    if password is None:
        raise transfer.TransferError("This deployment has no export password yet. Start Luntu once with 'loaf run luntu', "
                                     "which creates it.")
    return password


# A password for this export only: from a terminal twice and hidden, for scripts the first line of standard input.
def read_new_export_password() -> str:
    transfer.require_openssl()
    asks = sys.stdin.isatty()
    password = getpass("Password for this export: ") if asks else sys.stdin.readline().rstrip("\r\n")
    try:
        password.encode()
        accounts.check_password(password)
    except (UnicodeEncodeError, accounts.AccountError) as exc:
        problem = exc if isinstance(exc, accounts.AccountError) else "The password is not valid text."
        raise transfer.TransferError(f"{problem} Nothing changed.") from None
    if asks and getpass("Repeat the password: ") != password:
        raise transfer.TransferError("The two passwords differ. Nothing changed.")
    return password


def export_command(args, scope: Scope, *, compose: Compose, selected: Sequence[str], steps: list[Step],
                   mcpo_path: Path, groups: Sequence[str], on_progress: Callable[[str], None] | None = None,
                   client: str = "cli", password: str | None = None) -> int:
    """Show what the export would save, ask, then write an export folder. Types that save volumes stop the
    deployment's services first. An encrypted export takes the given or entered password, else the saved one."""
    # Refuse unavailable types before the executable builds or services stop, also in dry runs.
    backup_dir = args.backup_dir.resolve() if args.backup_dir else backups.backup_dir(scope)
    try:
        backups.require_writable(backup_dir)
    except backups.BackupError as exc:
        raise transfer.TransferError(str(exc)) from None
    destination = transfer.backup_path(backup_dir, namespace=scope.namespace)
    # Luntu writes the research volumes, and its ledger must match them.
    stops_luntu = bool(set(transfer.RESEARCH_TYPES) & set(selected))
    stops_services = bool(set(transfer.SERVICE_TYPES) & set(selected))
    skip_mcpo = args.no_mcpo or (scope.settings.mcpo_enabled and "tools" not in selected)
    transfer.check_export(scope.project_dir, destination, tuple(selected), namespace=scope.namespace,
                          config_dir=scope.config_dir, skip_terminal_server=args.no_terminal_server,
                          skip_mcpo=skip_mcpo)

    if "tools" in selected:
        mcpo.read(mcpo_path)

    skip_web_search = (args.no_web_search or not scope.settings.web_search_enabled or "web-search" not in groups)
    images = transfer.export_images(scope.project_dir, scope.settings, scope.namespace, groups,
                                    skip_terminal_server=args.no_terminal_server, skip_mcpo=skip_mcpo,
                                    skip_web_search=skip_web_search) if "images" in selected else ()
    previous = transfer.previous_export(backup_dir, scope.namespace, scope.settings.archive_version_min)
    print(transfer.export_review(scope.project_dir, scope.namespace, selected, images, previous=previous,
                                 config_dir=scope.config_dir, mcpo_definition=mcpo_path, backup_dir=backup_dir,
                                 settings=scope.settings), flush=True)

    guarded = luntu.in_guard()
    steps += export_stops(selected, stops_services=stops_services, stops_luntu=stops_luntu, guarded=guarded)
    # The services that stop are part of what the user confirms. A training job never stops here (BAK-6).
    print("\nPlanned service stops", flush=True)
    for step in steps:
        compose.preview(step)
    if not steps:
        print("  None")
    # A checkout builds the executable that the folder carries; other installations need one.
    # The guard builds nothing: it carries the launcher of the installation, and none when there is none.
    script = None if scope.system_mode or guarded else package_script(scope.project_dir)
    try:
        executable = None if script is not None else transfer.release_executable(scope.project_dir)
    except transfer.TransferError:
        if not guarded:
            raise
        executable = None
    # Name the namespace in follow-up commands only when the project's settings select another one.
    followup_name = None if scope.namespace_name == scope.settings.namespace_name else scope.namespace_name

    entered = password is not None or args.password_stdin
    if "secrets" in selected and args.encrypt is False:
        raise transfer.TransferError("Passwords leave this deployment only in an encrypted export. Omit --no-encrypt or secrets.")
    encrypt = entered or "secrets" in selected or (scope.settings.encrypt_exports if args.encrypt is None else args.encrypt)
    print("\nEncryption\n  " + (f"{'The entered password' if entered else 'The saved export password'} encrypts everything but "
                               "loaf.json, which lists the contents." if encrypt else "None"), flush=True)
    if args.dry_run:
        preview_export(args, scope, destination, selected, script=script, executable=executable, skip_mcpo=skip_mcpo,
                       skip_web_search=skip_web_search)
        return 0

    if encrypt and password is None:
        password = read_new_export_password() if entered else export_password(scope)
    if not confirm_transfer(args.yes):
        return 1

    with services_kept_on_failure(args, scope, compose) if steps and not guarded else nullcontext() as before, \
            project_lock(scope.project_dir):
        # Never save volumes that an interrupted import has half replaced.
        transfer.recover_import(scope.project_dir, scope.namespace)
        snapshots.take(scope)
        if "installers" in selected:
            # Fails here, before the executable builds, when the wheels are not cached. It builds the cache that the
            # archive step reuses, so it cannot run before the confirmation, which must not change anything.
            transfer.prepare_installer_wheels(scope.project_dir)
        # Every export folder carries the launcher that imports it, whatever the types.
        if script is not None:
            print("Build fallback launcher", file=sys.stderr, flush=True)
            result = build_executable(scope.project_dir, script, verbose=args.verbose)
            if result:
                return result
            executable = scope.project_dir / DIST_DIR / "loaf"

        # Run the export's preparatory Compose steps as the bundle is written.
        def prepare_services():
            if before is not None:
                before.update(running_services(compose))
            for step in steps:
                compose.execute(step, indent="  ")

        hashes = transfer.backup_bundle(
            scope.project_dir, destination, prepare_services, types=selected,
            namespace_name=scope.namespace_name, executable=executable, launcherless=executable is None,
            compression_level=scope.settings.compression_level,
            skip_terminal_server=args.no_terminal_server, config_dir=scope.config_dir,
            skip_mcpo=skip_mcpo, skip_web_search=skip_web_search, images=images, mcpo_definition=mcpo_path,
            mcpo_registry=scope.settings.mcpo_npm_registry, system=scope.system_mode,
            on_progress=on_progress, client=client, password=password, settings=scope.settings,
        )

        print("\n" + transfer.report("Export complete", ("Folder", destination),
                                     ("Deployment", scope.namespace), ("Contents", ", ".join(selected))),
              flush=True)
        print("\n" + transfer.file_hashes(hashes, created=True), flush=True)
        print("\nHandle the export folder securely\n  "
              + ("It is encrypted, except the list of its contents and the launcher. Without its password nobody can open the "
                 "export. " + ("loaf does not keep the entered password: write it down now." if entered else
                               "Keep the export password outside this deployment, which has the only copy. Show it with: "
                               + scope_command(scope, "secrets", "-v")) if encrypt else
                 "It contains the accounts' chats and data, and no secret of loaf. Restrict access and use an encrypted "
                 "channel when transferring it, or encrypt it with --encrypt."), flush=True)

        if (stops_services or stops_luntu) and not guarded:
            resume = next_command(scope.project_dir, scope.override_dir, followup_name, "run",
                                  *(("all",) if stops_services else ()), system=scope.system_mode)
            print(f"\nResume serving\n  The export stopped {'every service' if stops_services else 'Luntu'}.\n  {resume}",
                  flush=True)

    return 0


# --- Models: loaf download models and loaf model import ---
# The services that write or read the model volumes; they stop before the import container writes them.
MODEL_VOLUME_SERVICES = tuple(service for name in PROFILES for service in SERVICES[name])


# Fetch or read the selected models, then copy them into their volumes with one disposable container.
def models_command(args, scope: Scope, compose: Compose, model_set: models.ModelSet, models_file: Path | None, *,
                   download: bool, new_only: bool = False, outcome: dict | None = None) -> tuple[str, ...]:
    """Download the Hugging Face entries, or import the path entries that loaf model import prepared.

    Every file is fetched or read and checked before Docker changes anything. The import container then verifies
    each file again while it copies it. The chat services that run stop for the import and start again afterwards; the
    result names them.
    """
    selected = model_set.hugging_face() if download else model_set.local()
    kind = "Hugging Face" if download else "path"
    if not selected:
        print(f"{models_file} has no {kind} entries to {'download' if download else 'import'}.", flush=True)
        return ()
    stop = Step(PROFILES, ("stop", *MODEL_VOLUME_SERVICES), "Stop the services that use the model volumes")
    if args.dry_run:
        execute_plan(compose, [stop], lock=None, dry_run=True)
        for line in models.describe(selected, download=download):
            print(line)
        print(f"Import them into {compose.namespace}-models and {compose.namespace}-models-research "
              f"with {models.image_name(compose.namespace)}, without a network.")
        print("Then start the chat services again that run now.")
        return ()

    # The status line of each model; its work returns the prepared model, which the line's state cannot carry.
    def step(label: str, work):
        result = []
        compose.status.run(label, lambda: result.append(work()), show_progress=True)
        return result[0]

    with project_lock(scope.project_dir), models.scratch_folder() as folder:
        scratch = Path(folder)
        if download and luntu.in_guard():
            # The guard has no route out (RUI-5): fetch in a disposable worker that joins the online network.
            def remote_download():
                training.ensure_online_network(scope.project_dir, compose.namespace)
                return models.prepare_remote(selected, scratch, image=luntu.image_name(compose.namespace),
                                             network=f"{compose.namespace}_{training.ONLINE_NETWORK}")
            prepared = step("Download Hugging Face models", remote_download)
        else:
            prepared = models.prepare(selected, scratch, download=download, step=step)
        if outcome is not None:
            outcome["prepared"] = prepared
        # Asked before anything stops: a failing query changes nothing.
        serving = [name for name in ("ollama", "webui") if name in running_services(compose)]
        if serving:
            connect(compose, scope)
        try:
            compose.execute(stop)
            compose.status.run(
                f"Import {len(prepared.chat)} chat and {len(prepared.research)} research models",
                lambda: models.import_models(compose.project_dir, compose.namespace, scratch, prepared.chat,
                                             prepared.research, verbose=compose.verbose,
                                             new_only=new_only))
        finally:
            if serving:
                cpu = serves_on_cpu(args, compose)
                compose.files = serving_files(scope.settings, cpu)
                for start in service_plan(scope.settings, serving, timeout=scope.settings.wait_timeout, cpu=cpu, exact=True):
                    compose.execute(start)
    return tuple(services.SERVICE[name].name for name in serving)


# Describe an import without opening the archive payload.
def import_preview(args, scope: Scope, *, archive: transfer.Archive, selected: Sequence[str],
                   adopt_backup: bool) -> int:
    """Name what import would check and change, without reading the archive's payload."""
    print("\n" + transfer.report("Import preview", ("Archive", archive.location), ("Project", scope.project_dir),
                                 ("Deployment", scope.namespace), ("Contents", ", ".join(selected))))
    print(f"  Created       {archive.manifest.get('created', 'unknown')}")
    print(f"  Loaf version  {archive.manifest.get('loaf', 'unknown')}")

    actions = []
    if adopt_backup:
        actions.append(f"Move the export to {assets.storage_dir(scope.project_dir) / 'exports'} and make {scope.project_dir} the project")
    actions.append("Check the archive before applying the selected data")

    if archive.skip_terminal_server:
        # The export was made with --no-terminal-server.
        if "config" in selected:
            actions.append("Disable the terminal server in the imported settings")
        if "chats" in selected:
            actions.append("Remove loaf's saved terminal connection from the imported WebUI data")
    if archive.skip_mcpo:
        actions.append("Disable MCPO in imported settings and remove its managed WebUI connections when selected")
    if not scope.system_mode and "config" not in selected and not project_ready(scope.project_dir, scope.config_dir):
            actions.append("Create the model list in effect")


    print("\nPlanned actions")
    for action in actions:
        print(f"  {action}")

    if adopt_backup and assets.system_deployment_installed():
        print("\n" + system_restore_hint(scope.project_dir))

    return 0


# Stop the services that run, Luntu included, and start them again afterwards, also after a failure.
@contextmanager
def services_stopped(args, scope: Scope, compose: Compose, stop: bool, *, timeout: int):
    running = [service.id for service in services.SERVICES if service.id in running_services(compose)] if stop else []
    try:
        if running:
            stop_command(args, scope, compose, running, remove_containers=False)
        yield
    finally:
        interrupts.resume()
        if running:
            # The import may have changed the settings.
            luntu.clear_settings_cache(scope.project_dir, scope.namespace)
            again = replace(scope, settings=scope.load(luntu.stored_settings(scope.project_dir, scope.namespace)))
            compose.settings = again.settings
            start_command(args, again, compose, [name for name in running if services.blocked(
                services.SERVICE[name], again.settings) is None], timeout=timeout)


# Apply an import; it starts no service (RST-1, RST-6).
def import_command(args, scope: Scope, *, archive: transfer.Archive, components, adopted: Path | None) -> int:
    """Import the selected types. Saved model definitions are replayed by the next offline or online start."""
    with project_lock(scope.project_dir):
        # What the import may change is kept first, each in a file of its own.
        snapshots.take(scope)
        restored = transfer.restore(
            scope.project_dir, archive, components, namespace=scope.namespace, settings=scope.settings,
            configuration=(scope.layer_dirs[:1], scope.config_dir, scope.namespace_name), delete=args.delete,
            replace=args.replace, system=scope.system_mode, sha256_hex=args.sha256,
        )

        if not scope.system_mode and not project_ready(scope.project_dir, scope.config_dir):
            # A project without settings gets the default ones, like after standalone setup.
            setup.prepare_configuration(scope.config_dir, scope.layer_dirs[:1],
                                        None if scope.settings.models_file is not None else "models.ini",
                                        hint=False)

        settings = restored.settings or scope.settings
        print("\n" + transfer.report("Import complete", ("Archive", archive.location),
                                     ("Project", scope.project_dir), ("Deployment", scope.namespace),
                                     ("Contents", ", ".join(restored.types))), flush=True)
        if archive.skip_terminal_server and restored.settings is not None:
            print("  The export leaves out the terminal server. The imported settings disable it.", flush=True)

        print_notes(root_terminal_notes(settings))

        # Name the namespace only when the project's settings would select another one.
        followup_name = None if scope.namespace_name == settings.namespace_name else scope.namespace_name
        followup = next_command(scope.project_dir, scope.override_dir, followup_name, "run", system=scope.system_mode)

        print(f"\nNext step\n  {followup}", flush=True)
        if adopted is not None and assets.system_deployment_installed():
            print("\n" + system_restore_hint(adopted), flush=True)

    return 0


# --- loaf model import and loaf model export ---
# Register a local GGUF file or Hugging Face folder as a model and add its entry to the local model list.
def model_import_command(args, scope: Scope, compose: Compose, models_file: Path, source: str) -> int:
    """Import PATH with the offline import container, then add [models.<store>.NAME] with its path."""
    path = Path(source).expanduser().resolve()
    model_set, section = models.new_entry(models_file, args.as_name, path)
    resumed = models_command(args, scope, compose, model_set, models_file, download=False, new_only=True)
    if args.dry_run:
        print(f"Add to {models_file}:\n" + "".join(f"  {line}\n" for line in section.splitlines()), end="")
        return 0

    with project_lock(scope.project_dir):
        models.add_entry(models_file, section, (model_set.chat or model_set.research)[0])
    print(f"Added [{section.splitlines()[0][1:-1]}] to {models_file}. " + resume_note(scope, resumed), flush=True)
    return 0


# Download one chat model by its current commit.
def model_download_command(args, scope: Scope, compose: Compose, source: str) -> int:
    require_online(scope.settings)
    # In the guard the online worker resolves the commit; the host resolves it here before calling Docker.
    model = models.source_model(source, args.as_name) if luntu.in_guard() else models.hugging_face_model(source, args.as_name)
    outcome: dict = {}
    resumed = models_command(args, scope, compose, models.ModelSet(chat=(model,)), None, download=True, outcome=outcome)
    if not args.dry_run:
        prepared = outcome.get("prepared")
        revision = model.revision or (prepared.chat[0].revision if prepared and prepared.chat else "")
        print(f"{model.ollama_name} is ready, from commit {revision} of {model.repository}. "
              + resume_note(scope, resumed), flush=True)
    return 0


# Refuse a download while the deployment is offline (CTL-4).
def require_online(settings: config.Settings) -> None:
    if luntu.in_guard() and not settings.online:
        raise config.ConfigError("The deployment is offline. Switch it online in Luntu's Overview to download.")


# What follows an import: the chat services that ran serve again, or the command that starts them.
def resume_note(scope: Scope, resumed: Sequence[str]) -> str:
    if resumed:
        return f"{' and '.join(resumed)} {'runs' if len(resumed) == 1 else 'run'} again."
    return "The chat services do not run. Next: " + scope_command(scope, "run", "chat")


# A copyable follow-up command for the deployment of scope, with --namespace only when it is not the configured one.
def scope_command(scope: Scope, *arguments: str) -> str:
    return next_command(scope.project_dir, scope.override_dir, None if scope.namespace_name == scope.settings.namespace_name
                        else scope.namespace_name, *arguments, system=scope.system_mode)


# Copy a model out of its volume for another host.
def model_export_command(args, scope: Scope, models_file: Path | None, name: str) -> int:
    """Write the model's files to --to DIR, straight from the volume; a chat model also refreshes its saved Modelfile."""
    destination = args.to.resolve()
    models.empty_destination(destination)
    choice = models.export_choice(models_file, name, scope.project_dir, scope.namespace)
    kind = "chat model" if choice.store == models.CHAT else "research model"
    if args.dry_run:
        print(f"Copy the {kind} {choice.name} from the {scope.namespace} volumes to {destination}, "
              "in a container without a network.")
        if choice.store == models.CHAT:
            print("It holds the Modelfile and every file that the Modelfile names, such as a vision projector.")
            print(f"Write the saved Modelfile of {choice.name} in {scope.namespace}-models again.")
        return 0

    with project_lock(scope.project_dir):
        work = models.export_chat if choice.store == models.CHAT else models.export_research
        work(scope.project_dir, scope.namespace, choice.name, destination)
    print(f"Exported the {kind} {choice.name} to {destination}. Import it elsewhere with: "
          f"loaf model import {destination} --as {models.section_name(choice.name)}", flush=True)
    return 0


# Print deployment settings, readiness and containers.
def status_command(args, scope: Scope, *, compose: Compose, steps: Sequence[Step]) -> int:
    """Report the deployment's settings, readiness and containers."""
    if args.dry_run:
        execute_plan(compose, steps, lock=scope.project_dir, dry_run=True)
        gpu_check = "" if args.cpu else ", GPU access"
        print(f"Check Compose version, local images{gpu_check}, volumes and WebUI host ports")
    else:
        print(f"Deployment  {compose.project_name}", flush=True)
        print(f"Project     {scope.project_dir}", flush=True)
        print(f"Mode        {'online' if scope.settings.online else 'offline'}", flush=True)
        print(f"Luntu       {insight.research_url(scope.settings.research_ui_port)}", flush=True)
        print(f"Open WebUI  {scope.settings.webui_url()}", flush=True)
        if new := pins.offered(pin_report(scope)):
            names = list(dict.fromkeys(entry["name"] for entry in new))
            print(f"Image pins  {len(names)} new in loaf {assets.release_version()}, not adopted: {', '.join(names)} "
                  "(Luntu > Images)", flush=True)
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


# --- Secrets: loaf secrets (CFG-7) ---
# The secrets that this deployment uses, as Luntu's Secrets page lists them.
def used_secrets(settings: config.Settings) -> list[luntu.Secret]:
    unused = set()
    if not insight.enabled(settings, "openlit"):
        unused |= {"openlit-password", "openlit-clickhouse", "openlit-session"}
    if not settings.terminal_server_enabled:
        unused.add("terminal-key")
    return [secret for secret in luntu.SECRETS if secret.id not in unused]


# Show the secrets by name, and values only after explicit consent.
def secrets_command(args, scope: Scope, compose: Compose, operands: Sequence[str]) -> int:
    """List the deployment's secrets; with -v, print their values after confirmation. encrypt protects them with the
    Luntu password, renew NAME makes a new one, and derive and remove NAME are for the export passwords."""
    if operands and operands[0] == "encrypt":
        return encrypt_secrets(args, scope)
    if operands and operands[0] == "derive":
        return derive_export_password(args, scope)
    if operands and operands[0] == "remove":
        return remove_export_password(args, scope, operands[1])
    if operands:
        return renew_secret(args, scope, compose, operands[1])
    show_values = args.verbose >= 1
    if args.allow_secrets_printing and not show_values:
        raise config.ConfigError("--allow-secrets-printing needs -v to print secret values.")
    target = key = password = None
    if luntu.has_store(scope.project_dir, scope.namespace):
        target = luntu.open_store(scope.project_dir, scope.namespace)
        key = target.vault()
    if args.password_stdin and not (show_values and key):
        raise config.ConfigError("--password-stdin needs -v and encrypted secrets, encrypt or derive.")

    if show_values and key and not args.allow_secrets_printing and not sys.stdin.isatty():
        print("Refusing to print secret values without --allow-secrets-printing.", file=sys.stderr)
        return 1
    if show_values and key:
        # Entering the password is the confirmation.
        password = read_password(args, key["name"])
    elif show_values and not args.allow_secrets_printing:
        if not sys.stdin.isatty():
            print("Refusing to print secret values without --allow-secrets-printing.", file=sys.stderr)
            return 1
        print("Show server secrets? This prints secret values to the terminal. [y/N] ", end="", file=sys.stderr,
              flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            print("Secret values not printed; showing their names.", file=sys.stderr)
            show_values = False

    print(f"Deployment {scope.namespace} in {scope.project_dir}\n", flush=True)
    if target is None:
        print("Luntu has not started yet. Its first start creates the secrets: "
              + scope_command(scope, "run"), flush=True)
        return 0
    stored = target.secret_times()
    values: dict[str, str] = {}
    if show_values:
        try:
            values = target.show_secrets(password)
        except store.WrongPassword:
            target.add_command(activity.host_account(), activity.KIND, {}, "loaf secrets -v", [], "failed", "wrong password")
            raise
        target.add_command(activity.host_account(), activity.KIND, {}, "loaf secrets -v", [], "done",
                           "shown, values not recorded")
    rows: list[tuple[str, ...]] = [("Secret", "Value", "Use"), ("Open WebUI administrator", "-", "Chosen at the first sign-up"),
            *((secret.id, values.get(secret.id, "-"), f"{secret.name}. {secret.help}")
              for secret in used_secrets(scope.settings)
              if secret.id != store.EXPORT_PASSWORD and (secret.id in stored or secret.id != accounts.FIRST_PASSWORD))]
    # The present export password first, then the former ones, the newest first.
    names = sorted((name for name in stored if store.is_export_password(name)), key=lambda name: stored[name], reverse=True)
    exports = [("Export password", "Value", "Created", "Use"),
               *((name, values.get(name, "-"), stored[name][:10], present(luntu.secret(name)).help)
                 for name in sorted(names, key=lambda name: name != store.EXPORT_PASSWORD))]
    for table in (rows, exports) if names else (rows,):
        if table is exports:
            print(flush=True)
        shown = table if show_values else [(row[0], *row[2:]) for row in table]
        widths = [max(map(len, column)) for column in zip(*shown)]
        for row in shown:
            print("  ".join(f"{cell:<{width}}" for cell, width in zip(row, widths)).rstrip(), flush=True)
    # The vault's name is the Luntu account name; no password or secret value is logged here.
    print(f"\nEncrypted with the password of the Luntu account {key['name']}." if key else
          "\nNot encrypted in the settings database. Encrypt them with: " + scope_command(scope, "secrets", "encrypt"),
          flush=True)
    return 0


# A Luntu password from the terminal, or for scripts from the first line of standard input.
def read_password(args, account: str) -> str:
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    elif sys.stdin.isatty():
        password = getpass(f"Luntu password of {account}: ")
    else:
        raise config.ConfigError("The Luntu password is needed. Run loaf in a terminal, or add --password-stdin.")
    if not password:
        raise config.ConfigError("No password was entered. Nothing changed.")
    return password


# loaf secrets encrypt: confirm an administrator's password from the host, as Luntu asks for it after a sign-in.
def encrypt_secrets(args, scope: Scope) -> int:
    if args.verbose or args.allow_secrets_printing:
        raise config.ConfigError("secrets encrypt prints no values. Omit -v and --allow-secrets-printing.")
    require_luntu(scope)
    target = luntu.file_store(scope.project_dir, scope.namespace)
    if key := target.vault():
        # Issue F9: a service folder that lost the copy of an encrypted secret gets it back from the vault.
        with project_lock(scope.project_dir):
            try:
                target.write_files(luntu.SECRET_FILES)
            except store.StoreError as exc:
                if store.MISSING_COPY not in str(exc):
                    raise
                restored = target.restore_files(luntu.SECRET_FILES, read_password(args, key["name"]))
                print(f"Wrote the copies of {', '.join(restored)} back from the encrypted secrets.", flush=True)
        print(f"The secrets are encrypted already, with the password of the Luntu account {key['name']}.", flush=True)
        return 0
    people = accounts.keepers(target.accounts())
    if not people:
        raise luntu.LuntuError("Luntu has no administrator who can sign in. Create one with 'loaf research ui-account "
                               f"{accounts.FIRST_ACCOUNT}'.")
    luntu.require_current_guard(scope.project_dir, scope.namespace)
    password = read_password(args, " or ".join(entry["name"] for entry in people))
    with project_lock(scope.project_dir):
        # Every service needs its own copy before the database forgets the plain values.
        target.write_files(luntu.SECRET_FILES)
        for entry in people:
            try:
                key = target.seal(entry["id"], password)
                break
            except store.WrongPassword:
                if entry is people[-1]:
                    raise
    print(f"Encrypted the secrets with the password of the Luntu account {key['name']}. Write it down: 'loaf secrets -v' "
          "and Luntu ask for it before they show a value.", flush=True)
    return 0


# Replace one secret and start the services that use it again.
def derive_export_password(args, scope: Scope) -> int:
    """loaf secrets derive: make the export password from an administrator's Luntu password (BAK-1)."""
    require_luntu(scope)
    target = luntu.file_store(scope.project_dir, scope.namespace)
    people = accounts.keepers(target.accounts())
    if not people:
        raise luntu.LuntuError("Luntu has no administrator who can sign in. Create one with 'loaf research ui-account "
                               f"{accounts.FIRST_ACCOUNT}'.")
    print(SHARED_PASSWORD_WARNING, flush=True)
    if args.dry_run:
        return 0
    if not confirm_transfer(args.yes):
        return 1
    password = read_password(args, " or ".join(entry["name"] for entry in people))
    with project_lock(scope.project_dir):
        for entry in people:
            try:
                target.derive_export_password(entry["id"], password, luntu.SECRET_FILES)
                break
            except store.WrongPassword:
                if entry is people[-1]:
                    raise
    print(f"The export password now comes from the password of the Luntu account {entry['name']}.", flush=True)
    return 0


SHARED_PASSWORD_WARNING = """\
Make the export password from the password of the Luntu administrator?
  Warning: another deployment opens these exports without asking only when the administrators of both deployments have the
  same Luntu password. Otherwise the import asks for the administrator's password of this deployment.
  Whoever guesses that password can open the exports, so it must be a strong one.
  The present export password stays as a former one, because the exports that it encrypted need it."""


def remove_export_password(args, scope: Scope, name: str) -> int:
    """loaf secrets remove: forget a former export password (CFG-5)."""
    require_luntu(scope)
    target = luntu.file_store(scope.project_dir, scope.namespace)
    former = {known: day for known, day in target.secret_times().items() if store.FORMER_PASSWORD.fullmatch(known)}
    if name not in former:
        raise config.ConfigError("Only a former export password can be removed. "
                                 + (f"This deployment has: {', '.join(sorted(former))}." if former else "This deployment has none."))
    print(f"Remove the former export password of {former[name][:10]}. Exports that it encrypted then open only for somebody "
          "who enters it, and loaf keeps no copy.", flush=True)
    if args.dry_run:
        return 0
    if not confirm_transfer(args.yes):
        return 1
    with project_lock(scope.project_dir):
        target.remove_export_password(name, luntu.SECRET_FILES)
    print(f"Removed {name}.", flush=True)
    return 0


def renew_secret(args, scope: Scope, compose: Compose, name: str) -> int:
    secret = luntu.SECRET.get(name)
    if secret is None or not secret.renewable:
        raise config.ConfigError("Secrets that can be renewed: "
                                 + ", ".join(entry.id for entry in luntu.SECRETS if entry.renewable) + ".")
    require_luntu(scope)

    def using() -> list[str]:
        running = running_services(compose)
        return [service for service in services.expand(secret.services) if service in running]

    if args.dry_run or not args.yes:
        names = ", ".join(services.SERVICE[service].name for service in using())
        print(f"Renew the {secret.name}. "
              + ("The present one stays as a former one, because the exports that it encrypted need it. "
                 if name == store.EXPORT_PASSWORD else "The old value stops working. ")
              + (f"These services start again: {names}." if names else "No running service uses it."), flush=True)
        if args.dry_run:
            return 0
        if not confirm_transfer(False):
            return 1
    with project_lock(scope.project_dir):
        connect(compose, scope)
        chosen = using()
        if "openlit" in chosen:
            luntu.require_openlit_image(scope.project_dir, scope.namespace)
        luntu.file_store(scope.project_dir, scope.namespace).renew_secret(name, secret.new(), luntu.SECRET_FILES)
        if services.LUNTU in chosen:
            # The Luntu profile is one group (web app, guard, gate, runner): recreate it together so the gate and
            # web app agree on a renewed signing or guard key. The guard reads its keys on every request, and one that
            # recreated itself would end in the middle of this command.
            if luntu.in_guard():
                compose.execute(luntu.start_step(wait_timeout=scope.settings.wait_timeout, recreate=True))
            else:
                start_luntu(args, scope, compose, timeout=scope.settings.wait_timeout, recreate=True)
            chosen = [service for service in chosen if service not in (services.LUNTU, "runner")]
        if chosen:
            for step in service_plan(scope.settings, chosen, recreate=True, timeout=scope.settings.wait_timeout,
                                     cpu=serves_on_cpu(args, compose), exact=True):
                compose.execute(step)
    print(f"Renewed the {secret.name}.", flush=True)
    return 0


# --- Settings: loaf config (CTL-8) ---
# These commands repair or inspect a deployment, so they work without its settings.
WITHOUT_SETTINGS = ("build", "import", "docker", "status", "test", *INSTALL_MODES)


# The stored settings, or None without a database. A database that exists but cannot be read stops every command except
# those that repair or inspect; these go on with the seed defaults and say so.
def read_settings(args, project: Path, namespace: str, images: Sequence[str]) -> dict[str, str] | None:
    try:
        return luntu.stored_settings(project, namespace)
    except (luntu.LuntuError, store.StoreError) as exc:
        # These can do nothing without Docker, so its one message is enough. A preview needs no Docker.
        if isinstance(exc, luntu.DockerUnreachable) and args.mode in ("build", "docker") and not args.dry_run:
            raise
        if not (args.mode in WITHOUT_SETTINGS or args.verify or args.dry_run and isinstance(exc, luntu.DockerUnreachable)):
            raise
        effect = "The shipped defaults apply to this command."
        if args.mode == "build" and tuple(images) != ("luntu",):
            effect = ("This build uses the shipped image versions, not those pinned in Luntu, and without image names it builds "
                      "for the services that are on by default. Run 'loaf build luntu' first, then build the others.")
        print(f"Warning: {exc}\n  {effect}", file=sys.stderr, flush=True)
        luntu.use_defaults(project, namespace, str(exc))
        return None


# Settings files of releases before v0.13 have no effect. Say so, and stop when one selects another deployment.
def check_former_files(config_dir: Path, namespace_name: str, *, selected: bool) -> None:
    found, former = config.former_files(config_dir)
    if not found:
        return
    names = " and ".join(str(path) for path in found)
    if former is not None and former != namespace_name and not selected:
        was, now = (f"the namespace '{name}'" if name else "the default namespace" for name in (former, namespace_name))
        raise config.ConfigError(
            f"{names} selects {was}, but loaf reads it only from {config_dir / config.CLI_CONFIG_NAME} now, which gives {now}. "
            f"Write '[launcher]' and 'namespace = {former}' there and remove the old file, or select the deployment with "
            "--namespace.")
    print(f"Warning: loaf no longer reads {names}. Settings are in Luntu under Configuration; remove the file when you have "
          "taken over what you need.", file=sys.stderr, flush=True)


# The fact that holds the differences which run and restart have reported.
REPORTED_SETTINGS = "reported_settings"
# The shipped pins that run and restart have named once, so each new pin of a release is named one time (IMG-4).
REPORTED_PINS = "pins_reported"


# Name the settings that were stored under a former name with another value than the one in force (GEN-4).
def warn_unused_settings(unused: Sequence[tuple[str, str, str, str]]) -> None:
    if unused:
        print("Warning: these settings were stored under names that loaf no longer reads. To use a value again, set it in "
              "Luntu under Configuration:\n"
              + "\n".join(f"  {old} = {text or '(empty)'}, now {new} = {value or '(empty)'}" for old, text, new, value in unused),
              file=sys.stderr, flush=True)


# After a start, name each such difference once: the new value may be intended. The database remembers what was reported, and
# a start never fails because of it.
def report_unused_settings(scope: Scope) -> None:
    try:
        unused = config.unused_values(setting_texts(scope))
        if not unused:
            return
        database = luntu.open_store(scope.project_dir, scope.namespace)
        try:
            reported = json.loads(database.facts().get(REPORTED_SETTINGS, "[]"))
        except ValueError:
            reported = []
        new = [entry for entry in unused if list(entry) not in reported]
        if not new:
            return
        database.set_facts({REPORTED_SETTINGS: json.dumps(unused)})
    except (luntu.LuntuError, store.StoreError, OSError, TypeError):
        return
    warn_unused_settings(new)


# Name each new image pin of this release once after run and restart; later starts stay quiet about the same value.
def report_new_pins(scope: Scope) -> None:
    try:
        new = pins.offered(pin_report(scope))
        if not new:
            return
        database = luntu.open_store(scope.project_dir, scope.namespace)
        try:
            reported = json.loads(database.facts().get(REPORTED_PINS, "{}"))
        except ValueError:
            reported = {}
        if not isinstance(reported, dict):
            reported = {}
        unnamed = [entry for entry in new if reported.get(entry["field"]) != entry["shipped"]]
        if not unnamed:
            return
        named = {**reported, **{entry["field"]: entry["shipped"] for entry in unnamed}}
        database.set_facts({REPORTED_PINS: json.dumps(named, sort_keys=True)})
    except (luntu.LuntuError, store.StoreError, OSError, TypeError):
        return
    labels = ", ".join(dict.fromkeys(entry["label"] for entry in unnamed))
    print(f"Note: loaf {assets.release_version()} ships new image pins for {labels}. Adopt or keep them on Luntu's "
          "Images page; 'loaf config list' shows them.", file=sys.stderr, flush=True)


# The image pins of the database that differ from those that this release ships (pins.py). Only the database counts; without
# one, or when it cannot be read, there are none.
def pin_report(scope: Scope) -> list[dict]:
    try:
        stored = luntu.stored_settings(scope.project_dir, scope.namespace)
        if stored is None:
            return []
        shipped = pins.shipped_texts(scope.system_mode)
        return pins.report({**shipped, **stored}, shipped, luntu.pin_facts(scope.project_dir, scope.namespace))
    except (luntu.LuntuError, store.StoreError, OSError):
        return []


# How a pin reads in a sentence: a base by its tag without the digest, a release with its label.
def pin_text(entry: Mapping, key: str) -> str:
    return entry[key].split("@sha256:", 1)[0] if pins.PIN[entry["field"]].hash else f"{entry['label']} {entry[key]}"


PIN_STATES = {pins.OFFERED: "new pin", pins.OWN: "your pin", pins.KEPT: "kept"}


# Every setting as text: the database's over those of the files.
def setting_texts(scope: Scope) -> dict[str, str]:
    return {**config.layer_texts(*scope.layer_dirs, system=scope.system_mode),
            **(luntu.stored_settings(scope.project_dir, scope.namespace) or {})}


# The database settings and their source, queried through the Luntu backend when a database exists.
def settings_source(scope: Scope, compose: Compose) -> tuple[dict[str, str] | None, list[str]]:
    stored = luntu.stored_settings(scope.project_dir, scope.namespace)
    if stored is not None:
        return stored, [f"the Luntu settings database (volume {luntu.volume_name(scope.namespace)})"]
    return None, ["packaged defaults", *settings_files(scope.layer_dirs)]


# A short line naming the loaf version, Python and the installation channel.
def runtime_environment() -> str:
    installation = assets.installation()
    channel = ("Debian package" if installation == "Debian package"
               else "source checkout" if installation.startswith("source checkout")
               else "standalone" if installation.startswith(("standalone", "Python package")) else installation)
    return f"loaf {assets.release_version()} · Python {sys.version.split()[0]} · {channel}"


# Show a freshly generated password on the terminal without passing it through a logging call.
def show_generated_password(*lines: str) -> None:
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    try:
        sys.stdout.flush()
        os.write(sys.stdout.fileno(), payload)
    except (AttributeError, OSError, ValueError):
        os.write(1, payload)


# loaf config export FILE writes the settings or the accounts to one file; import FILE merges an accounts file.
def config_file_command(args, scope: Scope, action: str, path: Path) -> int:
    require_luntu(scope)
    if action == "import" and path.suffix != ".json":
        raise config.ConfigError("Settings change only in Luntu: open Configuration, choose 'Load a settings file' and check "
                                 "the changes before you save them. This command imports an accounts file (.json).")
    if args.dry_run:
        print(f"{'Merge the accounts of' if action == 'import' else 'Write'} {path}.")
        return 0
    with project_lock(scope.project_dir):
        (snapshots.import_accounts if action == "import" else snapshots.export)(scope, path)
    print(f"{'Merged the accounts of' if action == 'import' else 'Wrote'} {path}. It holds no password and no secret.", flush=True)
    return 0


# Show the settings from the Luntu backend when the database exists, else from the internal seed; name the source.
def config_command(args, scope: Scope, compose: Compose, operands: Sequence[str], *, timeout: int) -> int:
    action, *files = operands or ("list",)
    if action not in CONFIG_OPERANDS or len(files) != (action != "list"):
        raise config.ConfigError("Only 'loaf config list', 'export FILE' and 'import FILE' are available. Change settings in "
                                 "Luntu.")
    if action != "list":
        return config_file_command(args, scope, action, Path(files[0]).expanduser().absolute())
    stored, source = settings_source(scope, compose)
    texts = {**config.layer_texts(*scope.layer_dirs, system=scope.system_mode), **(stored or {})}
    print(runtime_environment(), flush=True)
    prefix = "Settings source: "
    print(prefix + source[0], flush=True)
    for entry in source[1:]:
        print(" " * len(prefix) + entry, flush=True)
    print(flush=True)
    former = {name for name in texts if not config.is_known(name)}
    for name, value in sorted(texts.items()):
        if name not in former:
            print(f"{name} = {value}".rstrip(), flush=True)
    if former:
        print("\nNo longer used, stored by an earlier release:", flush=True)
        for name in sorted(former):
            current = config.current_name(name)
            print(f"  {name} = {texts[name]}".rstrip() + (f"  (now {current})" if current else ""), flush=True)
    if report := pin_report(scope):
        print(f"\nImage pins that differ from loaf {assets.release_version()}:", flush=True)
        for row in report:
            print(f"  images.{row['field']} = {row['current']}  ships {row['shipped']}  ({PIN_STATES[row['state']]})",
                  flush=True)
        print("Adopt or keep them on Luntu's Images page.", flush=True)
    return 0


# Refuse a change of the database before Luntu's first start, which creates it.
def require_luntu(scope: Scope) -> None:
    if not luntu.has_store(scope.project_dir, scope.namespace):
        raise luntu.LuntuError("The deployment has no settings database yet. Luntu's first start creates it: "
                               + scope_command(scope, "run"))


# Bring what runs to the saved settings: build missing images, start services that were switched on beside running ones,
# stop those that were switched off, and recreate only what changed, which Compose decides.
def apply_settings(args, scope: Scope, compose: Compose, *, timeout: int) -> None:
    store = luntu.open_store(scope.project_dir, scope.namespace)
    before = scope.load(store.applied())
    scope = replace(scope, settings=scope.load(store.settings()))
    settings = compose.settings = scope.settings
    if problem := insight.problem(settings):
        raise config.ConfigError(problem)
    running = running_services(compose)
    changed = [image for image in services.needed_images(settings)
               if any(getattr(before, name) != getattr(settings, name) for name in image.build_fields)]
    missing = missing_images(compose, [image for image in services.needed_images(settings) if image not in changed])
    chosen = [image for image in services.IMAGES if image in (*changed, *missing)]
    if services.IMAGE["swift"] in chosen and select_worker(compose, settings):
        chosen.remove(services.IMAGE["swift"])
    if chosen:
        if luntu.in_guard() and not settings.online:
            raise config.ConfigError("The settings are saved but not applied: loaf is offline, so no image can be built, and "
                                     f"they need {', '.join(image.name for image in chosen)}. Switch the deployment online, "
                                     "then apply them again.")
        prepare_locks(scope, compose, chosen)
        compose.execute(services.build_step(chosen))

    wanted = {name for name in running if services.blocked(services.SERVICE[name], settings) is None}
    # A service that was switched on starts with the services it belongs to; Insight starts on its own.
    for service in services.SERVICES:
        if service.setting and service.enabled(settings) and not service.enabled(before) \
                and services.blocked(service, settings) is None:
            if service.group == services.INSIGHT or "webui" in running:
                wanted.add(service.id)
    if controls.changes_luntu(before, settings):
        scope = start_luntu(args, scope, compose, timeout=timeout)
    else:
        connect(compose, scope)
    off = [services.SERVICE[name] for name in running if name not in wanted]
    if off:
        compose.execute(services.stop_steps(off, remove_containers=True)[0])
    prepare_services(args, scope, compose, wanted)
    for step in service_plan(settings, wanted - {"luntu", "runner"}, timeout=timeout,
                             cpu=serves_on_cpu(args, compose), exact=True):
        compose.execute(step)
    store.mark_applied()


# --- Services: loaf run, loaf restart and loaf stop (CTL-1, CTL-3) ---
# The options that select this deployment again, for the command guard.
def deployment_arguments(scope: Scope) -> tuple[str, ...]:
    project = ("--system",) if scope.system_mode else (
        "--project-dir", str(scope.project_dir), *(("--config-dir", str(scope.config_dir)) if scope.override_dir else ()))
    return (*project, f"--namespace={scope.namespace_name}")


# The deployment that these options select, with the settings of the files; the guard adds those of its database.
def deployment_scope(arguments: Sequence[str]) -> Scope:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--system", action="store_true")
    parser.add_argument("--project-dir", type=Path)
    parser.add_argument("--config-dir", type=Path)
    parser.add_argument("--namespace", required=True)
    options = parser.parse_args(arguments)
    if options.system:
        config_dir, project_dir = assets.system_directories()
        layer_dirs = config.layers(assets.config_dir(), config_dir)
    else:
        project_dir = options.project_dir
        config_dir = options.config_dir or project_dir / "config"
        layer_dirs = config.layers(assets.config_dir(), config_dir)
    return Scope(project_dir, config_dir, options.config_dir, layer_dirs, config.load(*layer_dirs, system=options.system),
                 config.namespace(options.namespace), options.namespace, options.system)


# Complete the services' secret files and read the host facts that a start needs.
def connect(compose: Compose, scope: Scope) -> None:
    facts = luntu.file_store(scope.project_dir, scope.namespace).connect(luntu.SECRET_FILES)
    compose.deployment = replace(guarded_deployment(scope), facts=facts)


# The folders and options that Luntu's command guard gets. The system layer lies below a project's own settings.
def guarded_deployment(scope: Scope) -> luntu.Deployment:
    system = next((folder for folder in scope.layer_dirs[1:] if folder.is_dir() and folder != scope.config_dir), None)
    return luntu.Deployment(scope.project_dir, scope.config_dir, scope.namespace, deployment_arguments(scope), system,
                            backups.backup_dir(scope))


# Prepare Luntu's volumes and database, then start its services. Returns the scope with the settings of the database.
def start_luntu(args, scope: Scope, compose: Compose, *, timeout: int, changes: Mapping[str, str] | None = None,
                recreate: bool = False) -> Scope:
    target = guarded_deployment(scope)
    prepared = []
    compose.status.run("Prepare Luntu's volumes and settings database", lambda: prepared.append(luntu.prepare(
        target, scope.settings, scope.layer_dirs, setting_texts(scope),
        reload=scope.load, changes=changes, verbose=compose.verbose)))
    result = prepared[0]
    compose.settings, compose.deployment = result.settings, result.deployment
    compose.execute(luntu.start_step(wait_timeout=timeout, recreate=recreate))
    if result.password:
        show_generated_password(f"Luntu created the account {accounts.FIRST_ACCOUNT}.", f"Password: {result.password}",
                                "Write it down. After the sign-in Luntu asks for it again to encrypt the deployment's "
                                "secrets. 'loaf secrets -v' shows it until then.")
    if not luntu.in_guard():
        snapshots.take_or_warn(scope)
    return replace(scope, settings=result.settings)


# Ollama serves on the CPU when asked, with a CPU-only image, or after the last 'loaf run' of it had --cpu.
def serves_on_cpu(args, compose: Compose) -> bool:
    facts = compose.deployment.facts if compose.deployment else {}
    return args.cpu or compose.settings.ollama_mode == "cpu" or facts.get("cpu") == "true"


# Remember --cpu for Luntu, which starts Ollama again without an option; only 'loaf run' takes it back.
def record_cpu(args, scope: Scope, compose: Compose) -> None:
    wanted = str(args.cpu).lower()
    if compose.deployment is None:
        return
    if not luntu.in_guard() and (args.cpu or args.mode == "run") and compose.deployment.facts.get("cpu", "false") != wanted:
        luntu.open_store(scope.project_dir, scope.namespace).set_facts({"cpu": wanted})
        compose.deployment = replace(compose.deployment, facts={**compose.deployment.facts, "cpu": wanted})


# The services that run now, by their name in services.py.
def running_services(compose: Compose) -> set[str]:
    step = Step(STOP_ALL.profiles, ("ps", "--status", "running", "--status", "restarting", "--format", "{{.Service}}"))
    output = docker_query(compose.command(step), compose.environment(compose.variables(step)), compose.project_dir)
    return {services.BY_NAME[name].id for name in output.split() if name in services.BY_NAME}


# Put the variant of the worker image that the settings name in use when this host still has it, built from the same base.
def select_worker(compose: Compose, settings: config.Settings) -> bool:
    variant = training.variant_image_name(compose.namespace, settings.swift_mode)
    environment = compose.environment({})
    try:
        labels = json.loads(docker_query(["docker", "image", "inspect", "--format", "{{json .Config.Labels}}", variant],
                                         environment, compose.project_dir))
    except DockerQueryError:
        return False
    if not training.is_variant(labels, settings):
        return False
    command = ["docker", "image", "tag", variant, training.image_name(compose.namespace)]
    report_command(command)
    docker_query(command, environment, compose.project_dir)
    return True


# The images of a list that this host does not have.
def missing_images(compose: Compose, images: Iterable[services.Image]) -> list[services.Image]:
    present = docker_query(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],
                           compose.environment({}), compose.project_dir).split()
    return [image for image in images if not set(image.tags(compose.namespace)) <= set(present)]


# The Compose steps that start or recreate services. Every chat service together follows the serving plan, which also
# stops the other mode's services; exact limits it to the named ones. Insight has its own plan, and anything else is
# started by name.
def service_plan(settings: config.Settings, chosen: Collection[str], *, recreate: bool = False, timeout: int,
                 cpu: bool = False, exact: bool = False) -> list[Step]:
    steps: list[Step] = []
    ready = [service for service in services.SERVICES if service.id in chosen and services.blocked(service, settings) is None]
    chat = [service for service in ready if service.group == services.CHAT]
    insights = [service for service in ready if service.group == services.INSIGHT]
    every = [service for service in services.SERVICES if service.group == services.CHAT
             and services.blocked(service, settings) is None]
    profile = "online" if settings.online else "offline"
    if chat and (exact or chat == every):
        names = tuple(service.offline for service in insights)
        steps += plan(profile, wait_timeout=timeout, terminal_server=settings.terminal_server_enabled, cpu=cpu,
                      mcpo_server=settings.mcpo_enabled, web_search=settings.web_search_enabled, recreate=recreate,
                      insight_start=names, insight_off=insight.services(settings, on=False),
                      only={*(service.compose(settings.online) for service in chat), *names} if exact else None)
    else:
        if chat:
            steps += services.start_steps(chat, settings, wait_timeout=timeout, recreate=recreate)
            if services.SERVICE["webui"] in chat:
                steps.append(webui_sync_step(profile))
        if insights:
            steps += services.start_steps(insights, settings, wait_timeout=timeout, recreate=recreate)
    if services.SERVICE["runner"] in ready:
        steps.append(luntu.start_step(deployment.RUNNER_SERVICES, wait_timeout=timeout, recreate=recreate))
    return steps


# What the named services need before they start: valid settings, files and prepared MCP tools.
def prepare_services(args, scope: Scope, compose: Compose, chosen: Collection[str], *, dry_run: bool = False) -> None:
    settings = scope.settings
    if "webui" in chosen:
        if problem := controls.webui_problem(settings):
            raise config.ConfigError(problem)
    if "terminal" in chosen and settings.terminal_server_enabled:
        # Refuse a missing or unusable APT setting before any service changes, also in dry runs.
        source, repository = compose.terminal_apt_inputs(serving=True)
        if repository is not None:
            compose.repository_source(repository, source)
            compose.terminal_repository_file()
    cpu = serves_on_cpu(args, compose)
    compose.files = serving_files(settings, cpu)
    if "ollama" in chosen and acceleration.overlay(settings, cpu=cpu) and not luntu.in_guard():
        # The device nodes and WSL libraries that ROCm serving maps; the command guard cannot see them.
        if missing := acceleration.missing_host_files(settings):
            raise acceleration.AccelerationError(
                f"ROCm serving on {acceleration.platform(settings)} needs {', '.join(map(str, missing))}. "
                "See docs/loaf/launcher.md#serve-on-amd-gpus, or serve on CPU with --cpu.")
    if "openlit" in chosen and not dry_run:
        luntu.require_openlit_image(scope.project_dir, scope.namespace)
    if "mcpo" in chosen and settings.mcpo_enabled:
        prepare_tools(scope, compose, online=settings.online, dry_run=dry_run)


# Fetch or check the MCP tools that mcpo.json names; the container starts with the generation that is prepared here.
def prepare_tools(scope: Scope, compose: Compose, *, online: bool, dry_run: bool) -> None:
    path = config.select_file(scope.layer_dirs, scope.settings.mcpo_config_file)
    definition = mcpo.read(path)
    if dry_run:
        print(f"{'Prepare missing' if online else 'Check prepared'} MCPO tools for {path}.")
        return
    compose.status.run(f"Prepare MCPO tools for {path}", lambda: setattr(compose, "mcpo_generation", mcpo.prepare(
        scope.project_dir, scope.namespace, definition, scope.settings.mcpo_npm_registry, online=online,
        verbose=compose.verbose)))


# Switch the whole deployment between online and offline: Luntu first, then only the services that run (CTL-4).
def switch_mode(args, scope: Scope, compose: Compose, online: bool, *, timeout: int) -> Scope:
    running = running_services(compose) if luntu.has_store(scope.project_dir, scope.namespace) else set()
    was_online = scope.settings.online
    scope = start_luntu(args, scope, compose, timeout=timeout, changes={"online.enabled": str(online).lower()})
    if not online:
        compose.execute(STOP_DOWNLOADER)
        training.close_online_network(scope.project_dir, scope.namespace)
    running_chat = {name for name in running if services.SERVICE[name].group == services.CHAT}
    chat = running_chat or set(services.expand((services.CHAT,)))
    if chat and (was_online != online or not running_chat):
        if online and scope.settings.web_search_enabled:
            chat.add("web-search")
        if not running_chat:
            missing = missing_images(compose, [services.IMAGE[services.SERVICE[name].image] for name in chat
                                               if services.blocked(services.SERVICE[name], scope.settings) is None])
            if missing:
                raise config.ConfigError(f"{', '.join(dict.fromkeys(image.name for image in missing))} has no image yet. "
                                         "Build it with: " + scope_command(scope, "build", *dict.fromkeys(
                                             image.id for image in missing)))
        prepare_services(args, scope, compose, chat)
        for step in service_plan(scope.settings, chat, timeout=timeout, cpu=serves_on_cpu(args, compose),
                                 exact=bool(running_chat)):
            compose.execute(step)
    return scope


# The names of the most recent explicit `loaf run`: online/offline, all, chat, insight or services.
def last_run_names(scope: Scope) -> tuple[str, ...]:
    try:
        if not luntu.has_store(scope.project_dir, scope.namespace):
            return ()
        raw = luntu.open_store(scope.project_dir, scope.namespace).facts().get("last_run", "").strip()
    except Exception:
        return ()
    names = tuple(raw.split())
    allowed = set(services.NAMES) | set(SERVING)
    return names if names and all(name in allowed for name in names) else ()


def remember_run(scope: Scope, compose: Compose, names: Sequence[str]) -> None:
    value = " ".join(names)
    try:
        luntu.open_store(scope.project_dir, scope.namespace).set_facts({"last_run": value})
    except Exception:
        return
    if compose.deployment is not None:
        compose.deployment = replace(compose.deployment, facts={**compose.deployment.facts, "last_run": value})


# loaf run and loaf restart: the mode switch, Luntu, or the named services after Luntu. `run last` repeats the
# recorded run; only an explicit run with names is recorded.
def start_command(args, scope: Scope, compose: Compose, names: Sequence[str], *, timeout: int) -> int:
    recreate = args.mode == "restart"
    explicit = args.mode == "run" and bool(names) and tuple(names) != (RUN_LAST,)
    if args.mode == "run" and tuple(names) == (RUN_LAST,):
        names = last_run_names(scope)
        if args.dry_run:
            print(f"Repeat the last run: {scope_command(scope, 'run', *names)}" if names
                  else "No run is recorded: start Luntu alone.")
    switch = names[0] if names and names[0] in SERVING else None
    chosen = services.expand(() if switch else names or ((services.CHAT,) if recreate else (services.LUNTU,)))
    settings = scope.settings
    # A service that is named itself must be able to start; a group leaves out what is off.
    for name in names:
        if name in services.SERVICE and (reason := services.blocked(services.SERVICE[name], settings)):
            raise config.ConfigError(reason)
    if problem := insight.problem(settings):
        raise config.ConfigError(problem)
    others = [name for name in chosen if name != services.LUNTU]
    if others and not any(services.blocked(services.SERVICE[name], settings) is None for name in others):
        raise config.ConfigError(f"Every service of {' '.join(names)} is off. Switch them on in Luntu under Configuration, General.")

    if args.dry_run:
        if switch:
            scope = replace(scope, settings=replace(settings, online=switch == "online"))
            compose.settings = scope.settings
            print(f"Switch the deployment {switch}: every running service follows.")
        luntu_step = luntu.start_step(wait_timeout=timeout, recreate=recreate and not others)
        prepare_services(args, scope, compose, others, dry_run=True)
        execute_plan(compose, [*(() if luntu.in_guard() and others else (luntu_step,)),
                               *service_plan(scope.settings, others, recreate=recreate, timeout=timeout,
                                             cpu=serves_on_cpu(args, compose))], lock=None, dry_run=True)
        if others:
            print_notes(serving_notes(scope.settings, args.mode))
        return 0

    with project_lock(scope.project_dir):
        # Never serve from volumes that an interrupted import has half replaced.
        transfer.recover_import(scope.project_dir, scope.namespace)
        if switch:
            scope = switch_mode(args, scope, compose, switch == "online", timeout=timeout)
        elif services.LUNTU in chosen or not luntu.has_store(scope.project_dir, scope.namespace) \
                or services.LUNTU not in running_services(compose):
            scope = start_luntu(args, scope, compose, timeout=timeout, recreate=recreate and services.LUNTU in chosen)
        else:
            connect(compose, scope)
        if "ollama" in others or args.cpu:
            record_cpu(args, scope, compose)
        if others:
            missing = missing_images(compose, [services.IMAGE[services.SERVICE[name].image] for name in others if
                                               services.blocked(services.SERVICE[name], scope.settings) is None])
            if missing:
                raise config.ConfigError(f"{', '.join(dict.fromkeys(image.name for image in missing))} has no image yet. "
                                         "Build it with: " + scope_command(scope, "build", *dict.fromkeys(
                                             image.id for image in missing)))
            prepare_services(args, scope, compose, others)
            for step in service_plan(scope.settings, others, recreate=recreate, timeout=timeout,
                                     cpu=serves_on_cpu(args, compose)):
                compose.execute(step)

    if explicit:
        remember_run(scope, compose, names)
    if args.mode in ("run", "restart") and not luntu.in_guard():
        report_unused_settings(scope)
        report_new_pins(scope)
    settings = scope.settings
    entries = [("Luntu", insight.research_url(settings.research_ui_port))]
    if "webui" in others or "ollama" in others:
        cpu = serves_on_cpu(args, compose)
        if acceleration.overlay(settings, cpu=cpu):
            # Device nodes do not prove a working runtime: Ollama would serve on the CPU without a word.
            serving = "online" if settings.online else "offline"
            acceleration.require_rocm(docker_query(
                compose.command(Step((serving,), ("logs", "--no-log-prefix", SERVICES[serving][0]))),
                compose.environment(compose.variables())))
        entries.insert(0, ("Open WebUI", settings.webui_url()))
    if any(services.SERVICE[name].group == services.INSIGHT for name in others) and insight.enabled(settings, "openlit"):
        entries.append(("OpenLIT", insight.dashboard_url(settings, "openlit")))
    print_ready(f"Ready, {'online' if settings.online else 'offline'}", entries)
    if not others:
        print("Open Luntu to build images, download models and start the services, or use the same commands here: "
              + scope_command(scope, "run", "all"), flush=True)
    else:
        print_notes(serving_notes(settings, args.mode))
    if args.attach:
        follow_logs(compose, ("online" if settings.online else "offline") if others else deployment.LUNTU_PROFILE,
                    dry_run=False)
    return 0


# Find or make the hash locks of the releases that the chosen images build from; offline without a lock this refuses (GEN-6).
def prepare_locks(scope: Scope, compose: Compose, images: Sequence[services.Image]) -> None:
    # The Python of a base must fit the packaged hash locks, which hold wheels of the shipped base's Python.
    shipped = pins.shipped_texts(scope.system_mode)
    for image in images:
        if found := pins.python_problem(image, scope.settings, shipped):
            text, strict = found
            if strict:
                raise config.ConfigError(text)
            print(text, file=sys.stderr, flush=True)
    compose.locks = {}
    try:
        for image in images:
            for name in image.locks:
                lock = packagelocks.LOCKS[name]
                # The re-lock resolves on the Python base that the image builds on.
                base = config.image_reference(scope.settings.dataprep_image, scope.settings.dataprep_image_hash) \
                    if image.id == "dataprep" else None
                compose.locks[name] = packagelocks.ensure_lock(lock, getattr(scope.settings, lock.field), scope.layer_dirs,
                                                               scope.config_dir, online=scope.settings.online, base=base)
    except packagelocks.LockError as exc:
        raise config.ConfigError(str(exc)) from None


# loaf build and loaf upgrade: the named images, or those that the enabled services need.
def build_command(args, scope: Scope, compose: Compose, names: Sequence[str], *, locked: bool = False) -> int:
    """Build or upgrade images. With locked, the caller holds the project lock."""
    settings = scope.settings
    if problem := insight.problem(settings):
        raise config.ConfigError(problem)
    chosen = [services.IMAGE[name] for name in services.IMAGE if name in names] if names else services.needed_images(settings)
    if args.with_apt_repos:
        source, repository = compose.terminal_apt_inputs(serving=False)
        if repository is not None:
            compose.repository_source(repository, source)
    elif services.IMAGE["terminal"] in chosen and (settings.terminal_server_apt_source_file
                                                   or settings.terminal_server_apt_repository_dir):
        print("Note: the terminal image builds with its base image's APT sources. Add --with-apt-repos to build "
              "it with the [open_terminal] APT settings.", flush=True)
    # A pin left at an earlier release's default is named, because the build uses it.
    chosen_ids = {image.id for image in chosen}
    for entry in pins.offered(pin_report(scope)):
        if entry["image"] in chosen_ids:
            print(f"Note: {entry['name']} builds on {pin_text(entry, 'current')} ([images] {entry['field']}), not on "
                  f"{pin_text(entry, 'shipped')} that loaf {assets.release_version()} ships. Adopt the new pin on Luntu's "
                  "Images page, or keep yours there.", flush=True)
    prepare_locks(scope, compose, chosen)
    execute_plan(compose, [services.build_step(chosen, pull=args.mode == "upgrade", no_cache=args.no_cache)],
                 lock=None if locked else scope.project_dir, dry_run=args.dry_run)
    if not args.dry_run:
        print("Local images are ready. Services that run keep the old ones until they start again.", flush=True)
    return 0


# loaf stop: every service with Luntu, or the named ones. Luntu stops with its job runner, as Luntu's own Stop does.
def stop_command(args, scope: Scope, compose: Compose, names: Sequence[str], *, remove_containers: bool) -> int:
    chosen = services.expand(names)
    if services.LUNTU in chosen:
        chosen = services.expand((*chosen, "runner"))
    if names:
        steps = services.stop_steps([services.SERVICE[name] for name in chosen], remove_containers=remove_containers)
    else:
        steps = plan("stop", remove_containers=remove_containers)
    execute_plan(compose, steps, lock=scope.project_dir, dry_run=args.dry_run)
    if not args.dry_run:
        print((f"{', '.join(services.SERVICE[name].name for name in chosen)}: stopped"
               if names else "Every service is stopped") + (" and the containers removed." if remove_containers else "."),
              flush=True)
    # Trainings run in containers of their own, so they outlive Luntu and its job runner; a preview names them too.
    stops_luntu = not names or services.LUNTU in chosen
    if stops_luntu or "runner" in chosen:
        if note := resources.trainings_note(scope.namespace, resources.luntu_workers(scope.namespace), luntu=stops_luntu):
            print(note, flush=True)
    return 0


# --- Luntu's accounts: loaf research ui-account ---
# After an account whose password encrypted the secrets lost it.
REOPENED = "\nThe secrets are not encrypted any more. Luntu asks for the new password to encrypt them again."


# v0.13 kept the secrets as plain files in config/secrets/; an upgraded host may still have them. loaf never reads or
# deletes them: it names them so the owner deletes them (F1).
def warn_plain_secret_folders(scope: Scope) -> None:
    folders = dict.fromkeys(path / "secrets" for path in (scope.project_dir / "config", scope.config_dir,
                                                          assets.system_directories()[0]))
    found = [str(folder) for folder in folders if folder.is_dir()]
    if found:
        print(f"Warning: {', '.join(found)} holds plain secrets from an earlier release that loaf no longer uses. Delete "
              f"{'them' if len(found) > 1 else 'it'}: the settings database keeps the secrets now.",
              file=sys.stderr, flush=True)


# Create an account, give it a new password or remove it, for a host user who cannot sign in (RUI-3).
def research_ui_account(args, scope: Scope, name: str | None) -> int:
    require_luntu(scope)
    files = luntu.file_store(scope.project_dir, scope.namespace)
    existing = files.accounts()
    if name is None:
        print_table([("NAME", "ROLE", "STATUS"), *((entry["name"], accounts.role(entry["permissions"]),
                                                    "blocked" if entry["blocked"] else "") for entry in existing)])
        return 0
    account = next((entry for entry in existing if entry["name"] == accounts.check_name(name)), None)
    if args.remove:
        if account is None:
            raise accounts.AccountError(f"Luntu has no account {name}.")
        accounts.check_change(None, account, {}, existing, delete=True)
        print(f"Delete the Luntu account {name} with its trainings, datasets and checkpoints. Models that it published to "
              "chat stay.", flush=True)
        if not confirm_transfer(args.yes):
            return 1
        reopened = files.delete_account(account["id"], luntu.SECRET_FILES, by=activity.host_account())
        print(f"Deleted {name}. Luntu deletes the files as soon as it runs." + (REOPENED if reopened else ""), flush=True)
        return 0
    roles = {entry[0]: list(entry[1]) for entry in accounts.ROLES}
    if args.rename is not None or args.blocked is not None or (args.role and account is not None):
        if account is None:
            raise accounts.AccountError(f"Luntu has no account {name}.")
        change_ui_account(files, account, existing, {
            **({"name": accounts.check_name(args.rename)} if args.rename is not None else {}),
            **({"permissions": roles[args.role]} if args.role else {}),
            **({"blocked": args.blocked} if args.blocked is not None else {})})
        return 0
    password, reopened = accounts.new_password(), False
    if account is None:
        files.add_account(name, accounts.hash_password(password), roles[args.role or accounts.HOST_ROLE])
    else:
        reopened = files.replace_password(account["id"], accounts.hash_password(password), luntu.SECRET_FILES, unblock=True,
                                          first=password if account["id"] == accounts.FIRST_ACCOUNT else None,
                                          by=activity.host_account())
        if files.derive_export_password(account["id"], password, luntu.SECRET_FILES, follow=True):
            print("The export password comes from this account's password and changed with it. Exports that exist still open "
                  "with the old password.", flush=True)
    show_generated_password(f"{'Replaced the password of' if account else 'Created'} the Luntu account {name}.",
                            f"Password: {password}",
                            "Hand it over on a trusted channel. --role or Luntu's account panel sets the permissions."
                            + (REOPENED if reopened else ""))
    return 0


# Change the name, role or block of an account as Luntu's account panel does, without its password.
def change_ui_account(files, account: dict, existing: Sequence[dict], changes: dict) -> None:
    accounts.check_change(None, account, changes, existing)
    files.change_account(account["id"], changes)
    print(f"Changed the Luntu account {account['name']}: " + ", ".join((
        *((f"its name is {changes['name']} now",) if "name" in changes else ()),
        *((f"its role is {accounts.role(changes['permissions'])}",) if "permissions" in changes else ()),
        *(("it is blocked and signed out" if changes["blocked"] else "it may sign in again",) if "blocked" in changes else ()),
    )) + ".", flush=True)


# --- Research jobs: loaf research jobs, wait and cancel, on top of Luntu's API ---
JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
JOB_POLL = 10  # Seconds; every question starts containers of the Luntu image.
JOB_RETRIES = 6  # How often in a row Luntu may be unreachable, for example while it starts again.


# Send one request to Luntu's API and return its answer, or raise its message.
def research_call(args, scope: Scope, method: str, path: str):
    status, answer = luntu_api.call(scope.project_dir, scope.namespace, args.account, method, path,
                                    json_body=None if method == "GET" else {}, verbose=args.verbose)
    if status >= 400:
        message = answer.get("error") if isinstance(answer, dict) else answer
        if status in (502, 503, 504):
            raise luntu.LuntuError(f"Luntu answered {status}: {message}")
        raise training.TrainingError(f"Luntu answered {status}: {message}")
    return answer


def job_path(identifier: str) -> str:
    if not JOB_ID.fullmatch(identifier):
        raise training.TrainingError(f"{identifier} is no job ID. 'loaf research jobs' lists them.")
    return f"/api/runs/{identifier}"


def job_state(job: Mapping) -> str:
    progress = job.get("progress")
    return job["status"] + (f" {progress:.0%}" if job["status"] == "running" and isinstance(progress, (int, float)) else "")


def research_jobs(args, scope: Scope) -> int:
    if not (jobs := research_call(args, scope, "GET", "/api/runs")):
        print("The account has no research jobs.", flush=True)
        return 0
    print_table([("ID", "TYPE", "STATUS", "CREATED (UTC)", "TITLE"),
                 *((job["id"], job["type"], job_state(job), job["created"].replace("T", " ").rstrip("Z"), job["title"])
                   for job in jobs)])
    return 0


def research_wait(args, scope: Scope, identifier: str) -> int:
    path, shown, failures = job_path(identifier), None, 0
    while True:
        try:
            job = research_call(args, scope, "GET", path)
            failures = 0
        except luntu.LuntuError:
            failures += 1
            if shown is None or failures >= JOB_RETRIES:
                raise
        else:
            if job["status"] not in ("queued", "waiting", "running", "retrying"):
                break
            if (state := job_state(job)) != shown:
                print(f"{identifier}: {state}", flush=True)
                shown = state
        time.sleep(JOB_POLL)
    if job["status"] == "succeeded":
        print(f"{identifier}: succeeded", flush=True)
        return 0
    detail = "its folder is gone" if job["status"] == "missing" else job.get("error")
    raise training.TrainingError(f"{identifier}: {job['status']}" + (f". {detail}" if detail else ""))


def research_cancel(args, scope: Scope, identifier: str) -> int:
    job = research_call(args, scope, "POST", job_path(identifier) + "/cancel")
    print(f"{identifier}: " + ("cancelled" if job["status"] == "cancelled" else "Luntu is stopping the job"), flush=True)
    return 0


# --- Research export: loaf research export, and the export part of list ---
# The options that research export and research measure accept, by the name of their argparse destination.
TRAINING_OPTION_NAMES = {"export": {"as_name", "quantization", "template"},
                         "measure": {"dataset", "dataset_type", "limit"}}
OPTION_FLAGS = {"as_name": "--as", "dataset_type": "--type"}


# Refuse the options of the other research commands, and a missing --as or --dataset.
def check_training_options(parser, args, command: str | None) -> None:
    allowed = TRAINING_OPTION_NAMES.get(command or "", set())
    given = {name for names in TRAINING_OPTION_NAMES.values() for name in names if getattr(args, name) is not None}
    if extra := given - allowed:
        flags = ", ".join(OPTION_FLAGS.get(name, "--" + name.replace("_", "-")) for name in sorted(extra))
        parser.error(f"{flags} {'is' if len(extra) == 1 else 'are'} not supported by research {command}.")
    if command == "export" and args.as_name is None and not args.help:
        parser.error("research export requires --as CHAT, the name of the new Ollama chat model.")
    if command == "measure" and args.dataset is None and not args.help:
        parser.error("research measure requires --dataset FILE from research/datasets/ of a settings layer.")


# Run research export or research measure.
def training_command(args, scope: Scope, compose: Compose, command: str, operands: Sequence[str]) -> int:
    training.require_enabled(scope.settings)
    if command == "measure":
        return measure_export(args, scope, compose, operands[0])
    export_chat(args, scope, compose, operands[0] if operands else None, {name: getattr(args, name) for name in TRAINING_OPTION_NAMES[command]})
    return 0


# loaf research measure EXPORT --dataset FILE: score the exported chat model through the running Ollama.
def measure_export(args, scope: Scope, compose: Compose, export: str) -> int:
    options = {"limit": args.limit, "type": args.dataset_type}
    if args.dry_run:
        training.measure_export(scope.project_dir, scope.namespace, scope.settings, scope.layer_dirs, export,
                                args.dataset, options, None, dry_run=True)
        return 0
    # The lock keeps loaf export and loaf run from changing the model or the volume while the worker runs.
    with project_lock(scope.project_dir):
        measurement = training.measure_export(
            scope.project_dir, scope.namespace, scope.settings, scope.layer_dirs, export, args.dataset, options,
            running_ollama(compose), dry_run=False, verbose=args.verbose)
    if measurement:
        print(f"Measured {export} on {args.dataset}: score {measurement['score']:.4f} "
              f"({measurement['samples']} samples, {measurement['folder']}). Compare it with the checkpoint's "
              "evaluation, which loaf research list shows beside it, before the administrator grants access.", flush=True)
        for name in ("exact_match", "abstention", "false_abstention"):
            if name in (scores := measurement.get("scores") or {}):
                print(f"  {name}: {scores[name]:.4f}")
        if overlap := measurement.get("overlap"):
            print(f"  {training.describe_overlap(overlap)}.")
    return 0


# loaf research list: the checkpoints of Luntu's runs, then the exports.
def research_list(args, scope: Scope, compose: Compose) -> int:
    settings, namespace = scope.settings, scope.namespace
    training.require_enabled(settings)
    exports = training.outputs(scope.project_dir, namespace, container=running_ollama(compose), verbose=args.verbose)
    found = training.checkpoints(scope.project_dir, namespace, verbose=args.verbose)
    available = training.describe_models(training.research_models(scope.project_dir, namespace, verbose=args.verbose))
    print(f"Models for Luntu's model field ({namespace}-models-research)")
    print("\n".join(available) if available else
          f"  none: name one in models.ini, then {scope_command(scope, 'download', 'models')}")
    volume = training.volume_name(namespace)
    print(f"Checkpoints ({volume}, {training.UI_FOLDER}/)")
    print("\n".join(training.describe_checkpoints(found, exports)) if found else
          f"  none: train in Luntu, {insight.research_url(settings.research_ui_port)}")
    lines = training.describe_outputs(exports)
    print(f"Exports ({volume}, {training.EXPORTS_FOLDER}/)")
    print("\n".join(lines) if lines else f"  none: {scope_command(scope, 'research', 'export', 'CHECKPOINT', '--as', 'NAME')}", flush=True)
    return 0


# The container of the running Ollama service, or None when no serving profile runs.
def running_ollama(compose: Compose) -> str | None:
    step = Step(SERVING, ("ps", "--status", "running", "--format", "{{.Service}} {{.ID}}"))
    output = docker_query(compose.command(step), compose.environment(compose.variables(step)), compose.project_dir)
    running = dict(line.split(maxsplit=1) for line in output.splitlines() if line.strip())
    return next((running[service] for service in deployment.SERVING_OLLAMA if service in running), None)


# Convert a checkpoint to a GGUF file and register it as an Ollama chat model through Ollama's HTTP API; chat serving
# keeps running (EXP-5).
def export_chat(args, scope: Scope, compose: Compose, checkpoint: str | None, options: dict) -> None:
    project, namespace = scope.project_dir, scope.namespace
    ollama_name = training.chat_name(args.as_name)
    if checkpoint is None:
        entry = training.newest_checkpoint(project, namespace, verbose=args.verbose)
        checkpoint = entry["path"]
        print("Newest checkpoint:" + training.describe_checkpoints([entry], [])[0], flush=True)
    if args.dry_run:
        name, _ = training.export_gguf(project, namespace, scope.settings, checkpoint, ollama_name, options,
                                       dry_run=True, verbose=args.verbose)
        training.register_export(project, namespace, name, ollama_name, container=None, verbose=args.verbose,
                                 dry_run=True)
        return

    # One lock covers the worker, the registration and the rename; the registration takes none of its own.
    with project_lock(project):
        container = running_ollama(compose)
        training.require_llm_network(project, namespace, container)
        name, _ = training.export_gguf(project, namespace, scope.settings, checkpoint, ollama_name, options,
                                       dry_run=False, container=container, verbose=args.verbose)
        try:
            training.register_export(project, namespace, name, ollama_name, container=container, verbose=args.verbose)
            name = training.finish_export(project, namespace, name, verbose=args.verbose)
        except BaseException:
            # A finished GGUF stays for the retry, which only registers it; the cleanup must not hide the cause.
            with suppress(training.TrainingError):
                training.discard_unfinished(project, namespace, name, verbose=args.verbose)
            raise
    repository = ollama_name.partition(":")[0]
    print(f"{ollama_name} is ready in Open WebUI.\n"
          "Other users see it once the administrator grants access there; an update keeps that access.\n"
          "Measure:              " + scope_command(scope, "research", "measure", name, "--dataset", "FILE") + "\n"
          "Keep this version:    " + scope_command(scope, "research", "keep", repository, "v1"), flush=True)


# loaf research api METHOD PATH [JSON]: one signed request to Luntu's workspace API.
def research_api(args, scope: Scope, operands: Sequence[str]) -> int:
    method, path, *rest = operands
    body = None
    if rest:
        try:
            body = json.loads(rest[0])
        except ValueError as exc:
            raise config.ConfigError(f"The JSON body is invalid: {exc}") from None
        if not isinstance(body, dict):
            raise config.ConfigError("The JSON body must be an object.")
    fields = luntu_api.parse_fields(args.api_fields)
    files = luntu_api.parse_files(args.api_files)
    status, answer = luntu_api.call(
        scope.project_dir, scope.namespace, args.account, method, path, json_body=body, fields=fields, files=files,
        dry_run=args.dry_run, verbose=args.verbose)
    if status >= 400:
        message = answer.get("error") if isinstance(answer, dict) else answer
        raise luntu.LuntuError(f"Luntu answered {status}: {message}")
    if isinstance(answer, (dict, list)):
        print(json.dumps(answer, indent=2, ensure_ascii=False, sort_keys=True), flush=True)
    elif answer is not None:
        print(answer, flush=True)
    return 0


# loaf research keep NAME VERSION.
def keep_command(args, scope: Scope, compose: Compose, name: str, version: str) -> int:
    training.require_enabled(scope.settings)
    with project_lock(scope.project_dir):
        kept = training.keep_version(scope.project_dir, scope.namespace, name, version, running_ollama(compose),
                                     verbose=args.verbose)
    print(f"Kept {kept}. Later exports leave it alone; remove it with: " + scope_command(scope, "model", "rm", kept),
          flush=True)
    return 0


# loaf model list: what Luntu's Models page of System shows (CTL-7).
def model_list_command(scope: Scope, models_file: Path) -> int:
    luntu.require_image(scope.namespace, scope.project_dir)
    present = [resource.name for resource in resources.volumes(scope.namespace)]
    found = inventory.read_volumes(luntu.image_name(scope.namespace), scope.namespace, present)
    missing = models.mark_defaults(found, models.read(models_file))
    for title, kind in (("Chat models", "chat"), ("Research models", "research")):
        print(f"{title} ({len(found[kind])})", flush=True)
        if found[kind]:
            print_table([("  NAME", "SIZE", "CHANGED", "LIST", "SOURCE"),
                         *(("  " + training.printable(entry["name"]), transfer.format_bytes(entry["size"]), entry["time"][:10],
                            "default" if entry["default"] else "", training.printable(entry["source"])) for entry in found[kind])])
        print(flush=True)
    if missing:
        print(f"Missing from the model list: {', '.join(missing)}. Bring them with: "
              + scope_command(scope, "download", "models"), flush=True)
    return 0


# loaf model rm NAME: remove a model for good, after a confirmation (MOD-8).
def model_remove_command(args, scope: Scope, compose: Compose, models_file: Path, name: str) -> int:
    project, namespace = scope.project_dir, scope.namespace
    if args.research:
        folder = training.research_folder(project, namespace, name)
        print(f"Remove the research model {name} from {namespace}-models-research. Trainings that used it keep their "
              "checkpoints.")
        if args.dry_run:
            return 0
        if not confirm_transfer(args.yes):
            return 1
        with project_lock(project):
            training.require_idle(project, namespace)
            training.change_research(project, namespace, 'rm -rf -- "$1"', folder, what=f"Removing {name}",
                                     verbose=args.verbose)
        print(f"Removed the research model {name}.", flush=True)
        return 0

    ollama_name = training.chat_name(name)
    container = running_ollama(compose)
    if not training.chat_exists(project, namespace, ollama_name, container):
        raise training.TrainingError(f"Ollama has no chat model {ollama_name}.")
    print(f"Remove the chat model {ollama_name} from Ollama, with its export if it has one. Chats stay in Open WebUI.")
    if args.dry_run:
        return 0
    training.require_ollama(container)
    if not confirm_transfer(args.yes):
        return 1
    with project_lock(project):
        training.remove_chat(project, namespace, ollama_name, container, verbose=args.verbose)
    try:
        listed = any(model.ollama_name == ollama_name for model in models.read(models_file).chat)
    except (OSError, ValueError):
        listed = False
    hint = f" It is in {models_file.name}: 'loaf download models' would bring it back." if listed else ""
    print(f"Removed {ollama_name}.{hint}", flush=True)
    return 0


# loaf model rename NAME NEW.
def model_rename_command(args, scope: Scope, compose: Compose, name: str, new: str) -> int:
    project, namespace = scope.project_dir, scope.namespace
    if args.research:
        folder, target = training.research_folder(project, namespace, name), training.new_research_folder(name, new)
        if args.dry_run:
            print(f"Rename the research model {name} to {new} in {namespace}-models-research.")
            return 0
        with project_lock(project):
            training.require_idle(project, namespace)
            training.change_research(project, namespace, 'test ! -e "$2" || { echo "The name is taken." >&2; exit 1; }; '
                                     'mv -- "$1" "$2"', folder, target, what=f"Renaming {name}", verbose=args.verbose)
        print(f"Renamed the research model {name} to {new}. Checkpoints that were trained on it still name the old one.",
              flush=True)
        return 0

    source, target = training.chat_name(name), training.chat_name(new)
    if args.dry_run:
        print(f"Rename the chat model {source} to {target} in Ollama.")
        return 0
    with project_lock(project):
        training.rename_chat(project, namespace, source, target, running_ollama(compose), verbose=args.verbose)
    print(f"Renamed {source} to {target}. Open WebUI lists the new name; chats that used the old one need a new selection.",
          flush=True)
    return 0


# Parse arguments, validate the workflow and dispatch to a command (GEN-2).
def main(argv: Sequence[str] | None = None, *, verify_code: str | None = None) -> int:
    global command_listener
    journal = activity.Journal()
    previous_listener, command_listener = command_listener, journal.docker.append
    try:
        # Transfers measure their rates for the estimates of later ones in the project's runtimes file.
        with runtimes.recording(None):
            code = run_command(argv, journal, verify_code)
    finally:
        command_listener = previous_listener
    # Luntu's activity list also shows what changed from the command line (CTL-12).
    journal.write(code)
    return code


# The operands of one command line, parsed and checked against its command; empty where the command takes none.
@dataclass
class Operands:
    # The command as typed, before backup and restore become export and import.
    requested_mode: str | None
    # What run, restart, stop, build and upgrade name; nothing selects the command's default.
    names: tuple[str, ...] = ()
    config_operands: list[str] = field(default_factory=list)
    secret_operands: list[str] = field(default_factory=list)
    integration: str | None = None
    docker_command: str | None = None
    docker_types: Sequence[str] = ()
    docker_names: tuple[str, ...] = ()
    completion_command: str | None = None
    research_command: str | None = None
    research_operand: str | None = None
    research_operands: list[str] = field(default_factory=list)
    model_command: str | None = None
    model_operands: list[str] = field(default_factory=list)
    targets: Sequence[str] = ()
    components: Selection | None = None
    setup_selection: Selection | None = None
    download_selection: Selection | None = None
    inspect_path: Path | None = None
    docs_name: str | None = None
    removes_export: bool = False
    editor_integration: bool = False
    # What loaf test runs, as test_selection() parses it.
    test_selection: TestWords | None = None

    # The subcommand whose help --help shows.
    def subcommand(self) -> str | None:
        return (self.integration or self.docker_command or self.completion_command or self.research_command
                or self.model_command or (self.config_operands[0] if self.config_operands else None))


# Where a command acts: the project, its settings layers and, for setup, the parts that apply there.
@dataclass
class Target:
    system_mode: bool
    project_dir: Path
    # The project is a backup folder that setup or import makes the project.
    adopt_backup: bool = False
    defaults_dir: Path | None = None
    config_dir: Path | None = None
    layer_dirs: Sequence[Path] = ()
    standalone_setup: bool = False
    setup_parts: Sequence[str] = ()


# The settings and namespace of the deployment, and the archive and types that a transfer selects.
@dataclass
class Loaded:
    settings: config.Settings
    stored: dict[str, str] | None
    namespace_name: str
    namespace: str
    archive: transfer.Archive | None = None
    selected: Sequence[str] = ()
    groups: Sequence[str] = ()
    download_parts: Sequence[str] = ()


# What the commands read besides their scope: the model list, the MCPO file, the readiness wait and the status steps.
@dataclass
class Inputs:
    model_set: models.ModelSet
    models_file: Path | None
    mcpo_path: Path
    timeout: int
    steps: list[Step]


# Parse the command line. help COMMAND is COMMAND --help; backup and restore are export and import.
def parse_command_line(argv: Sequence[str] | None) -> tuple[ArgumentParser, argparse.Namespace, str | None]:
    # Only full option names: a prefix such as --all must not select --allow-root.
    parser = ArgumentParser(prog="loaf", usage=CLI_USAGE, add_help=False, allow_abbrev=False)
    parser.add_argument("mode", nargs="?")
    parser.add_argument("arguments", nargs="*")
    add_options(parser)
    args = parser.parse_intermixed_args(argv)
    if args.mode == "help":
        args.help = True
        args.mode = args.arguments[0] if args.arguments else None
        args.arguments = args.arguments[1:]
    requested_mode = args.mode
    if args.mode in TRANSFER_ALIASES:
        args.mode = TRANSFER_ALIASES[args.mode]
    return parser, args, requested_mode


# Package builds use a source checkout. Restore can explicitly adopt the current directory.
def selects_system(args) -> bool:
    return args.system or (
        assets.debian_package() and args.mode != "package" and args.project_dir is None
        and args.config_dir is None and not args.with_project
    )


# Point former options to their new form and refuse an unknown command.
def check_command_name(parser, args) -> None:
    for flag, replacement in RENAMED_OPTIONS.items():
        if getattr(args, f"renamed_{flag[2:].replace('-', '_')}"):
            parser.error(f"{flag} is now {replacement}.")
    if args.renamed_link_docker_project:
        parser.error(NO_DOCKER_PROJECT)

    if args.mode is not None and args.mode not in COMMAND_HELP:
        if args.mode in SERVING:
            parser.error(f"loaf {args.mode} is now loaf run {args.mode}.")
        parser.error(f"argument mode: invalid choice: {args.mode!r} (choose from {', '.join(COMMAND_HELP)})")


# Resolve a part selection and turn validation errors into parser errors.
def parsed_selection(parser, words, parts, label, aliases=()) -> Selection:
    try:
        return Selection(words, parts, label=label, aliases=aliases)
    except ValueError as exc:
        raise parser.error(str(exc))


# The parts that setup or install name, after refusing the parts of earlier releases.
def parse_setup_parts(parser, words: Sequence[str]) -> Selection:
    for word in words:
        if word.lstrip("+-") in NO_KEY_PARTS:
            parser.error(f"setup part {word.lstrip('+-')} is gone: the first 'loaf run' creates every secret, and "
                         "'loaf secrets renew NAME' replaces one.")
        if word.lstrip("+-") in RENAMED_PARTS:
            parser.error(f"setup part {word.lstrip('+-')} is now {RENAMED_PARTS[word.lstrip('+-')]}.")
    if "link-docker-project" in words:
        parser.error(NO_DOCKER_PROJECT)
    return parsed_selection(parser, words, SETUP_PARTS, "setup part", ("all",))


# Parse the operands of the command; a word that it does not take ends with a parser error.
def parse_operands(parser, args, requested_mode: str | None) -> Operands:
    operands = Operands(requested_mode)
    words = args.arguments
    if args.mode in INSTALL_MODES:
        operands.setup_selection = parse_setup_parts(parser, words)

    if args.mode in TRANSFER_MODES:
        try:
            operands.components = transfer.type_selection(words)
        except transfer.TransferError as exc:
            parser.error(str(exc))

    operands.docs_name = words[0] if args.mode == "docs" and len(words) == 1 else None
    if args.mode == "integration" and words:
        if len(words) != 1 or words[0] not in INTEGRATION_HELP:
            parser.error(f"invalid choice for integration. Choose from {', '.join(INTEGRATION_HELP)}.")
        operands.integration = words[0]
    elif args.mode == "docker" and words:
        parse_docker_operands(parser, operands, words)
    elif args.mode == "completion" and words:
        if len(words) != 1 or words[0] not in COMPLETION_HELP:
            parser.error("invalid completion command. Use install, remove or print.")
        operands.completion_command = words[0]
    elif args.mode in ("run", "stop", "restart") and words:
        operands.names = service_names(parser, args.mode, words)
    elif args.mode == "test":
        operands.test_selection = test_selection(parser, args, words)
    elif args.mode in ("build", "upgrade") and words:
        operands.names = tuple(dict.fromkeys(words))
        if unknown := [name for name in operands.names if name not in services.IMAGE]:
            parser.error(f"{args.mode} knows no image {unknown[0]}. Choose from {', '.join(services.IMAGE)}.")
    elif args.mode == "config" and words:
        operands.config_operands = words
        action, *files = words
        if action not in CONFIG_HELP:
            parser.error(f"invalid config command. Use {', '.join(CONFIG_HELP)}.")
        if not args.help and len(files) != (0 if action == "list" else 1):
            parser.error(f"config {action} takes {'no arguments' if action == 'list' else 'one FILE'}. "
                         f"See 'loaf config {action} --help'.")
    elif args.mode == "secrets" and words:
        operands.secret_operands = words
        if words not in (["encrypt"], ["derive"]) and (len(words) != 2 or words[0] not in ("renew", "remove")):
            parser.error("secrets takes no arguments, derive, encrypt, renew NAME or remove NAME. See 'loaf secrets --help'.")
    elif args.mode == "research" and words:
        parse_research_operands(parser, args, operands, words)
    elif args.mode == "package":
        if args.reset_version_counter:
            if words or args.full_licenses or args.default_config_dir is not None:
                parser.error("Use --reset-version-counter without package targets or build options.")
        else:
            operands.targets = parsed_selection(parser, words, PACKAGE_TARGETS, "package target").resolve(PACKAGE_TARGETS)
            if not operands.targets:
                parser.error("No package targets selected.")
    elif args.mode == "model" and words:
        operands.model_command, *operands.model_operands = words
        command = operands.model_command
        if command not in MODEL_HELP:
            parser.error(f"invalid model command. Use {', '.join(MODEL_HELP)}.")
        if not args.help and len(operands.model_operands) != len(MODEL_OPERANDS[command].split()):
            parser.error(f"model {command} takes {MODEL_OPERANDS[command] or 'no arguments'}. "
                         f"See 'loaf model {command} --help'.")
    elif args.mode == "download":
        operands.download_selection = parsed_selection(parser, words, DOWNLOAD_PARTS, "download part")
        if "models" not in operands.download_selection.resolve(DOWNLOAD_PARTS) and args.models_file is not None:
            parser.error("--models-file requires the models part of download.")
    elif args.mode == "inspect":
        if len(words) > 1:
            parser.error("inspect takes one PATH. See 'loaf inspect --help'.")
        operands.inspect_path = Path(words[0]) if words else None
    elif operands.components is None and words and args.mode not in INSTALL_MODES and operands.docs_name is None:
        if words[0] in INTEGRATION_HELP:
            parser.error("Use the integration name with loaf integration.")
        parser.error(f"Unexpected arguments for {args.mode}. See 'loaf {args.mode} --help'.")

    operands.removes_export = args.mode == "export" and args.remove
    operands.editor_integration = operands.integration in ("continue", "kilo")
    return operands


# docker ps, rm or prune; rm takes either types or the names that docker ps lists.
def parse_docker_operands(parser, operands: Operands, words: Sequence[str]) -> None:
    command, *types = words
    if command not in DOCKER_HELP:
        parser.error("invalid docker command. Use ps, rm or prune.")
    if command != "rm" and types:
        parser.error(f"docker {command} takes no arguments. See 'loaf docker {command} --help'.")
    names = [word.lstrip("+-") for word in types]
    if singular := next((name for name in names if name + "s" in resources.KINDS), None):
        parser.error(f"docker rm knows no type {singular}. Did you mean {singular}s?")
    if types and not set(names) & set(resources.SELECTABLE):
        operands.docker_names, types = tuple(dict.fromkeys(types)), []
    elif types:
        types = parsed_selection(parser, types, resources.KINDS, "resource type", ("all",)).resolve(
            resources.KINDS, aliases={"all": resources.KINDS})
    operands.docker_command, operands.docker_types = command, types


# The words and runtime options of loaf test, sorted into parts, groups and test names.
@dataclass(frozen=True)
class TestWords:
    words: tuple[str, ...] = ()
    parts: Selection | None = None
    groups: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    last: bool = False
    failed: bool = False
    options: Mapping[str, float | None] = field(default_factory=dict)
    # --full: the full profile of the parts that have one.
    full: bool = False

    # A selection that loaf test last can repeat.
    @property
    def repeatable(self) -> bool:
        return bool(self.words or any(value is not None for value in self.options.values()) or self.full) \
            and not (self.last or self.failed)


# A test name, from the test module on: test_MODULE[.CLASS[.METHOD]]; tests. in front is left out.
TEST_NAME = re.compile(r"(?:tests\.)?(test_\w+(?:\.\w+){0,2})")


def test_selection(parser, args, words: Sequence[str]) -> TestWords:
    """Sort the words of loaf test into parts, groups and test names, and refuse what does not fit together."""
    options = {name: getattr(args, name) for name in TEST_RUNTIME_OPTIONS}
    full = bool(getattr(args, "full", False))
    words = tuple(words)
    if TEST_LAST in words or TEST_FAILED in words:
        word = TEST_LAST if TEST_LAST in words else TEST_FAILED
        # failed reruns the failed tests in the profile that --full names; last repeats the profile it stored.
        if len(words) > 1 or any(value is not None for value in options.values()) or (full and word == TEST_LAST):
            parser.error(f"{word} stands alone: loaf test {word}.")
        if args.badges:
            parser.error(f"--badges counts whole parts, so it does not take {word}.")
        return TestWords(words, last=word == TEST_LAST, failed=word == TEST_FAILED, options=options, full=full)

    part_words, groups, names = [], [], []
    for word in words:
        if word.lstrip("+-") == TEST_FORMER_SLOW:
            parser.error(f"The test part {TEST_FORMER_SLOW} is now extended: loaf test {word.replace('slow', 'extended')}.")
        if word.lstrip("+-") in TEST_PARTS:
            part_words.append(word)
        elif word in testgroups.GROUP_IDS:
            groups.append(word)
        elif match := TEST_NAME.fullmatch(word):
            names.append(match[1])
        else:
            parser.error(f"loaf test knows no part, group or test {word!r}. Parts: {', '.join(TEST_PARTS)}; groups: "
                         f"{', '.join(testgroups.GROUP_IDS)}; tests start with test_.")
    parts = parsed_selection(parser, part_words, testgroups.PART_NAMES, "test part", ("all",)) if part_words else None
    if args.badges and (groups or names or any(value is not None for value in options.values())):
        parser.error("--badges counts whole parts, so it takes only part words, without groups, test names or "
                     "runtime options.")
    if args.check_deps and (words or full or any(value is not None for value in options.values())):
        parser.error("--check-deps reports every part; it takes no words, --full or runtime options.")
    return TestWords(words, parts, tuple(dict.fromkeys(groups)), tuple(dict.fromkeys(names)), options=options,
                     full=full)


# The services that run, stop and restart name, or the mode that run switches to.
def service_names(parser, mode: str, words: Sequence[str]) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(words))
    if RUN_LAST in names:
        if mode != "run" or len(names) > 1:
            parser.error(f"{RUN_LAST} repeats the most recent run on its own: loaf run {RUN_LAST}.")
    elif set(names) & set(SERVING):
        if mode != "run":
            parser.error(f"{mode} takes services, not a mode. Use 'loaf {mode} chat', or switch the mode with "
                         "'loaf run online' or 'loaf run offline'.")
        if len(names) > 1:
            parser.error(f"run takes either online or offline, or services: {', '.join(services.NAMES)}.")
    elif unknown := [name for name in names if name not in services.NAMES]:
        parser.error(f"{mode} knows no service {unknown[0]}. Choose from {', '.join(services.NAMES)}.")
    return names


# A research command and the number of operands that it takes.
def parse_research_operands(parser, args, operands: Operands, words: Sequence[str]) -> None:
    command, *operands.research_operands = words
    operands.research_command = command
    if command not in RESEARCH_HELP:
        parser.error(f"invalid research command. Use {', '.join(RESEARCH_HELP)}.")
    expected = RESEARCH_OPERANDS[command].split()
    required = [word for word in expected if not word.startswith("[")]
    if not args.help and not len(required) <= len(operands.research_operands) <= len(expected):
        parser.error(f"research {command} takes "
                     + (RESEARCH_OPERANDS[command] or "no arguments")
                     + f". See 'loaf research {command} --help'.")
    operands.research_operand = operands.research_operands[0] if operands.research_operands else None


# Show the help or the release, or refuse a missing command; None goes on with the command.
def help_or_version(parser, args, operands: Operands) -> int | None:
    if args.help:
        show_help(operands.requested_mode if operands.requested_mode in TRANSFER_ALIASES else args.mode,
                  operands.subcommand())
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
    return None


# Require the subcommands and refuse the model, secrets and confirmation options of other commands.
def check_subcommands(parser, args, operands: Operands) -> None:
    model_command, secret_operands = operands.model_command, operands.secret_operands
    if args.mode == "integration" and operands.integration is None:
        parser.error(f"integration requires a name: {', '.join(INTEGRATION_HELP)}.")
    if args.mode == "docker" and operands.docker_command is None:
        parser.error("docker requires a command: ps, rm or prune.")
    if args.mode == "completion" and operands.completion_command is None:
        parser.error("completion requires a command: install, remove or print.")
    if args.mode == "research" and operands.research_command is None:
        parser.error(f"research requires a command: {', '.join(RESEARCH_HELP)}.")
    if args.mode == "model" and model_command is None:
        parser.error(f"model requires a command: {', '.join(MODEL_HELP)}.")
    if args.mode == "model" and model_command == "import" and not args.as_name:
        parser.error("model import requires --as NAME, the name of the new model.")
    if args.mode == "model" and model_command == "export" and args.to is None:
        parser.error("model export requires --to DIR, a new or empty folder.")
    if args.to is not None and model_command != "export":
        parser.error("--to is only supported by model export.")
    if args.as_name and args.mode != "research" and model_command not in ("import", "download"):
        parser.error("--as is only supported by research export, model import and model download.")
    if args.yes and args.mode in INSTALL_MODES:
        parser.error("--yes is only supported by export and import. Setup replaces files with --force.")
    if args.research and model_command not in ("rename", "rm"):
        parser.error("--research is only supported by model rename and model rm.")
    if args.no_cache and args.mode not in ("build", "upgrade"):
        parser.error("--no-cache is only supported by build and upgrade.")
    if args.mode == "secrets" and (args.dry_run or args.yes) and secret_operands[:1] not in (["renew"], ["remove"], ["derive"]):
        parser.error("--dry-run and --yes are only supported by secrets renew, remove and derive.")
    if args.password_stdin and args.mode == "secrets" and secret_operands[:1] in (["renew"], ["remove"]):
        parser.error(f"secrets {secret_operands[0]} needs no password. Omit --password-stdin.")
    if args.password_stdin and args.mode == "secrets" and secret_operands == ["derive"] and not args.yes:
        parser.error("secrets derive with --password-stdin cannot ask. Add --yes.")
    if args.password_stdin and operands.removes_export:
        parser.error("--remove needs no password. Omit --password-stdin.")
    if args.password_stdin and args.encrypt is False:
        parser.error("--password-stdin encrypts the export. Omit --no-encrypt.")
    if args.password_stdin and args.mode == "export" and not (args.verify or args.yes or args.dry_run or sys.stdin.isatty()):
        parser.error("export with --password-stdin cannot ask. Add --yes.")
    if args.password_stdin and args.archive is not None and args.archive == transfer.STDIN:
        parser.error("Standard input cannot hold both the archive and the password. Omit --password-stdin in a terminal, or "
                     "save the archive to a file first.")
    if args.encrypt is not None and (args.mode != "export" or args.verify):
        parser.error("--encrypt is only supported when creating an export.")
    if args.yes and args.mode not in (*TRANSFER_MODES, "secrets") and model_command != "rm" and not args.remove:
        parser.error("--yes is only supported by export, import, model rm, secrets renew, secrets derive and research ui-account --remove.")


# Refuse the options of research commands elsewhere, and --remove outside research ui-account and export.
def check_research_options(parser, args, operands: Operands) -> None:
    research_command = operands.research_command
    if args.remove and research_command != "ui-account" and not operands.removes_export:
        parser.error("--remove is only supported by research ui-account and export.")
    if operands.removes_export and (args.archive is None or args.arguments or args.verify):
        parser.error("export --remove takes the folder as --archive NAME, without types and --verify. 'loaf inspect' lists "
                     "the exports.")
    if research_command == "ui-account" and args.dry_run:
        parser.error("research ui-account changes only Luntu's accounts. Omit --dry-run.")
    if args.mode == "research" and args.dry_run and research_command not in (*training.COMMANDS, "api"):
        parser.error(f"research {research_command} has no preview. Omit --dry-run.")
    if (args.account is not None or args.api_files or args.api_fields) and not (
            args.mode == "research" and research_command == "api") and not (
            research_command in ("jobs", "wait", "cancel") and not args.api_files and not args.api_fields):
        parser.error("--file and --field are only supported by research api, --account also by research jobs, wait and cancel.")
    changes_account = args.role or args.rename is not None or args.blocked is not None
    if (changes_account or args.remove) and research_command == "ui-account" and operands.research_operand is None \
            and not args.help:
        parser.error("research ui-account needs the NAME of the account to change.")
    if changes_account and research_command != "ui-account":
        parser.error("--role, --rename, --block and --unblock are only supported by research ui-account.")
    if changes_account and args.remove:
        parser.error("--remove deletes the account. Omit the other changes.")
    if args.mode == "research":
        check_training_options(parser, args, research_command)


# Refuse incomplete docker commands and the options of docker commands elsewhere.
def check_docker_options(parser, args, operands: Operands) -> None:
    docker_command = operands.docker_command
    if docker_command == "rm" and not operands.docker_types and not operands.docker_names:
        parser.error("docker rm requires one or more types (all, containers, images, volumes or networks), or names from "
                     "'loaf docker ps'.")
    if args.cache and docker_command != "prune":
        parser.error("--cache is only supported by docker prune.")
    if docker_command == "ps" and args.dry_run:
        parser.error("docker ps changes nothing. Omit --dry-run.")
    if args.force and docker_command not in ("rm", "prune") and not (args.mode == "clean" and args.full) \
            and args.mode not in INSTALL_MODES:
        parser.error("--force is only supported by setup, docker rm, docker prune and clean --full.")


# Refuse the export, import and stop options of other commands.
def check_transfer_options(parser, args, operands: Operands) -> None:
    named = (transfer.expand_types(operands.components, mcpo_available=True, insight_available=True,
                                   training_available=True,
                                   defaults=transfer.TYPES)
             if operands.components is not None and args.arguments else ())

    # Named types decide this option before any export is searched; the defaults are checked later.
    if args.mode == "import" and named and "models" not in named and args.delete:
        parser.error("--delete applies to the models type of import.")
    if args.remove_containers is not None and args.mode != "stop":
        parser.error("--no-remove-containers is only supported by stop.")

    if args.verify and args.mode != "export":
        parser.error("--verify is only supported by export.")
    if args.verify and args.arguments:
        parser.error("--verify checks the whole archive. Omit the types.")
    if args.sha256 is not None and args.mode != "import" and not args.verify:
        parser.error("--sha256 is only supported by import and export --verify.")
    if args.verify and args.yes:
        parser.error("--verify changes nothing. Omit --yes.")
    if args.no_terminal_server and (args.mode != "export" or args.verify):
        parser.error("--no-terminal-server is only supported when creating an export.")
    if args.no_mcpo and (args.mode != "export" or args.verify):
        parser.error("--no-mcpo is only supported when creating an export.")
    if args.no_web_search and (args.mode != "export" or args.verify):
        parser.error("--no-web-search is only supported when creating an export.")

    if args.replace and args.mode != "import":
        parser.error("--replace is only supported by import.")
    if args.delete and args.mode != "import":
        parser.error("--delete is only supported by import, for the models type.")


# Refuse the serving, test, clean, package and file options of other commands.
def check_other_options(parser, args, operands: Operands) -> None:
    integration = operands.integration
    if args.cpu and args.mode not in ("run", "restart", "status") and integration != "systemd":
        parser.error("--cpu is only supported by run, restart, status and integration systemd."
                     + (" loaf test cpu runs the CPU workflows." if args.mode == "test" else ""))
    if args.boot_mode is not None and integration != "systemd":
        parser.error("--mode is only supported by integration systemd.")
    if args.with_apt_repos and args.mode not in ("build", "upgrade"):
        parser.error("--with-apt-repos is only supported by build and upgrade.")

    if args.badges and args.mode != "test":
        parser.error("--badges is only supported by test.")
    if args.check_deps and args.mode != "test":
        parser.error("--check-deps is only supported by test.")
    if args.check_deps and args.badges:
        parser.error("--check-deps does not run tests, so it cannot update badges.")
    if args.mode == "test" and args.dry_run and args.badges:
        parser.error("--dry-run runs no tests, so it cannot update badges.")
    if args.fresh_runtimes and args.mode != "test":
        parser.error("--fresh-runtimes is only supported by test.")
    if args.fresh_runtimes and (args.dry_run or args.check_deps):
        parser.error("--fresh-runtimes needs a test run; --dry-run and --check-deps measure nothing.")
    if args.fresh_runtimes and args.verbose >= 2:
        parser.error("-vv measures no runtimes, so it does not take --fresh-runtimes; use -v.")
    for name in TEST_RUNTIME_OPTIONS:
        if getattr(args, name) is not None and args.mode != "test":
            parser.error(f"--{name.replace('_', '-')} is only supported by test.")

    if args.full and args.mode not in ("clean", "test"):
        parser.error("--full is only supported by clean and test.")
    if args.full_licenses and args.mode != "package":
        parser.error("--full-licenses is only supported by package.")
    if args.default_config_dir is not None and args.mode != "package":
        parser.error("--default-config-dir is only supported by package.")
    if args.reset_version_counter and args.mode != "package":
        parser.error("--reset-version-counter is only supported by package.")

    if args.models_file is not None and args.mode not in ("download", "model") and not operands.editor_integration:
        parser.error("--models-file is supported by download, model, integration continue and integration kilo.")
    if args.backup_dir is not None and args.mode not in TRANSFER_MODES:
        parser.error("--backup-dir is only supported by export and import.")
    if args.attach and args.mode not in COMPOSE_COMMANDS:
        parser.error("--attach is available for Compose commands.")


# Apply --with-project and refuse --system with a project. True when a deployment option is given.
def select_project_option(parser, args) -> bool:
    if args.with_project:
        if args.mode != "import":
            parser.error("--with-project is only supported by import.")
        if args.system or args.project_dir is not None:
            parser.error("--with-project selects the current directory. Omit --system and --project-dir.")
        args.project_dir = Path.cwd()

    if args.system and (args.project_dir is not None or args.config_dir is not None):
        parser.error("--system selects the installed deployment. Omit --project-dir and --config-dir.")
    return any(value is not None for value in (
        args.config_dir, args.namespace_name, args.models_file, args.backup_dir, args.archive,
        args.to, args.wait_timeout,
    ))


# The folder whose tests loaf test runs, or the exit status of the launcher that ran them instead.
def tests_folder(parser, args, argv: Sequence[str] | None, system_mode: bool) -> Path | int:
    if args.namespace_name is not None:
        parser.error("test supports --system, --project-dir, --config-dir, -v, --dry-run, the runtime options, --badges, "
                     "--fresh-runtimes and --check-deps.")
    if args.system and not assets.debian_package() and assets.system_deployment_installed():
        arguments = sys.argv[1:] if argv is None else argv
        try:
            return subprocess.run([str(assets.SYSTEM_LAUNCHER), *arguments], check=False).returncode
        except OSError as exc:
            print(f"Error: {failure_text(exc)}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 130
    tests_project = assets.SYSTEM_TEST_SOURCE if system_mode else (args.project_dir or default_project()).resolve()
    tests_dir = tests_project / TESTS_DIR
    if not tests_dir.is_dir():
        parser.error(f"No tests directory at {tests_dir}. "
                     + project_hint())
    if assets.debian_package() and not system_mode and (
            (tests_project / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
            or (tests_project / setup.VENV_DIR).is_dir()):
        return run_debian_checkout_test_command(tests_project, sys.argv[1:] if argv is None else argv)
    return tests_project


# Replacing settings or guides needs the part named, so a plain setup never discards them.
def check_setup_force(parser, args, setup_selection: Selection | None, system_mode: bool) -> None:
    if args.force and setup_selection is not None and (
            not setup_selection.operations or not setup_selection.operations[0][0]
            or (True, "all") in setup_selection.operations):
        parser.error("--force replaces only what the parts named on the command line would keep. Name the parts "
                     "instead of all, for example: loaf setup "
                     + ("docs" if system_mode else "config") + " --force")


# The project directory; an exit status when there is none, or when it belongs to another user (LCH-2).
def resolve_project(parser, args, operands: Operands, system_mode: bool) -> Target | int:
    if system_mode:
        project_dir = assets.system_directories()[1]
        if not project_dir.is_dir():
            print(f"Error: The system deployment directory {project_dir} is missing. "
                  "Install the Debian package, or omit --system.", file=sys.stderr)
            return 1
        return Target(system_mode, project_dir)

    project_dir = (args.project_dir or default_project(args.mode)).resolve()
    if problem := settings_folder_problem(project_dir, args.config_dir.resolve() if args.config_dir else None):
        parser.error(problem)
    # Setup and import make a backup folder they run in the project; other commands need a project.
    adopt_backup = transfer.is_bundle(project_dir) and not args.verify
    if adopt_backup and args.project_dir is None and assets.system_deployment_installed():
        print(system_restore_hint(project_dir), file=sys.stderr)
        return 2
    if adopt_backup and args.mode not in (*INSTALL_MODES, "import"):
        print(f"loaf: error: {args.mode} needs a project.\n{backup_folder_hints(project_dir)}", file=sys.stderr)
        return 2
    owner = foreign_owner(project_dir)
    # LCH-2
    if owner is not None and not args.allow_root and not args.dry_run and args.mode not in READ_ONLY_COMMANDS \
            and operands.docker_command != "ps":
        print(f"Error: {project_dir} belongs to UID {owner}. Run loaf as that user, a member of the docker group, "
              "or add --allow-root to let root create files there that the user cannot change.", file=sys.stderr)
        return 1
    return Target(system_mode, project_dir, adopt_backup)


# Find the settings layers, and the setup parts that apply to this kind of installation.
def locate_settings(parser, args, operands: Operands, target: Target) -> None:
    system_mode, project_dir = target.system_mode, target.project_dir
    # Every installation uses its own deployment files; the project holds settings and data.
    target.defaults_dir = assets.config_dir()
    if system_mode:
        # The system deployment's own settings are its top layer.
        target.config_dir = config.system_directory() or assets.system_directories()[0]
        target.layer_dirs = config.layers(target.defaults_dir, target.config_dir)
    else:
        target.config_dir = args.config_dir.resolve() if args.config_dir else project_dir / "config"
        target.layer_dirs = ()
    if args.config_dir is not None and not target.config_dir.is_dir() and args.mode not in INSTALL_MODES:
        parser.error(f"Configuration directory does not exist: {target.config_dir}.")

    # Outside a source checkout, setup prepares a deployment: the standalone executable, or a wheel-installed loaf.
    source_checkout = (project_dir / setup.PYTHON_PACKAGE_DIR / "pyproject.toml").is_file()
    target.standalone_setup = (args.mode in INSTALL_MODES and (setup.bundled_release() is not None or not source_checkout)
                               and not system_mode)
    installation = "system" if system_mode else "standalone" if target.standalone_setup else "checkout"
    if operands.setup_selection is not None:
        defaults = INSTALLATION_PARTS[installation]
        if source_checkout:
            # A source checkout carries its own guides.
            defaults = tuple(part for part in defaults if part != "docs")
        available = (*defaults, *NAMED_PARTS[installation])
        target.setup_parts = operands.setup_selection.resolve(defaults, aliases={"all": defaults})
        if unavailable := [part for part in target.setup_parts if part not in available]:
            hint = " It carries its own guides in docs/." if "docs" in unavailable and source_checkout else ""
            parser.error(f"setup {' '.join(unavailable)} does not apply to {INSTALLATION_NAMES[installation]}.{hint} "
                         f"Its parts are {', '.join(available)}.")
        if system_mode and args.archive is not None:
            parser.error("The Debian package prepares the system deployment. Omit --archive, "
                         "or select a project with --project-dir.")

    if args.repository_dir is not None and "apt-repository" not in target.setup_parts:
        parser.error("--repository-dir requires the setup part apt-repository.")
    if args.backup_dir is not None and args.archive is not None:
        parser.error("Use either --backup-dir or --archive.")
    if args.archive is not None and args.mode != "import" and not (args.verify or operands.removes_export
                                                                    or target.standalone_setup):
        parser.error("--archive is for standalone setup, import, export --verify or export --remove.")


# Load the settings, the namespace and the selected archive; an exit status when one cannot be read.
def load_deployment(parser, args, operands: Operands, target: Target) -> Loaded | int:
    config_dir = present(target.config_dir)
    try:
        target.layer_dirs = target.layer_dirs or config.layers(present(target.defaults_dir), config_dir)
        settings = config.load(*target.layer_dirs, system=target.system_mode)
        namespace_name = settings.namespace_name if args.namespace_name is None else args.namespace_name
        namespace = config.namespace(namespace_name)
        check_former_files(config_dir, namespace_name,
                           selected=args.namespace_name is not None or args.mode in INSTALL_MODES)
        # Once Luntu has started, its database decides; the files only supply what it does not hold (CFG-1).
        stored = read_settings(args, target.project_dir, namespace, operands.names)
        if stored:
            settings = config.load(*target.layer_dirs, system=target.system_mode, stored=stored)
        loaded = Loaded(settings, stored, namespace_name, namespace)
        if args.mode == "import" or args.verify or target.standalone_setup:
            open_selected_archive(parser, args, target, loaded)

        # Default export contents follow the [transfer] defaults and the services enabled in the loaded settings.
        if args.mode == "export" and not args.verify and not operands.removes_export:
            loaded.selected, loaded.groups = export_types(parser, args, present(operands.components), target.project_dir, settings)
        elif args.mode == "import":
            # Import always has an archive by now: a missing export ended above, also in dry runs.
            archive = present(loaded.archive)
            loaded.selected = transfer.requested_types(archive, operands.components)
            transfer.check_settings_release(archive, loaded.selected)
            if luntu.unreadable(target.project_dir, namespace) and {"config", "tools"} & set(loaded.selected):
                raise transfer.TransferError(
                    "The config and tools types change settings, but the settings database of this deployment cannot be read. "
                    "Import or build the Luntu image first ('loaf import images' or 'loaf build luntu'), then import again.")
        check_archive_namespace(args, loaded)
    except (OSError, transfer.TransferError, luntu.LuntuError, store.StoreError) as exc:
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1
    except config.ConfigError as exc:
        parser.error(str(exc))
    except ValueError as exc:
        parser.error(f"--namespace: {exc}.")
    return loaded


# An explicit archive, else the backup folder this runs in or from, else the newest backup.
def open_selected_archive(parser, args, target: Target, loaded: Loaded) -> None:
    project_dir, settings = target.project_dir, loaded.settings
    source = args.archive if args.archive is None or transfer.stream_source(args.archive) \
        else args.archive.resolve()
    if target.standalone_setup and source is not None and transfer.stream_source(source):
        parser.error("Setup reads an export more than once. Save the piped archive to a file first.")
    if source is None and args.backup_dir is None:
        source = project_dir if target.adopt_backup else transfer.find_bundle(Path.cwd(), None)
    if source is None and (args.mode == "import" or args.verify):
        backup_dir = (args.backup_dir or assets.storage_dir(project_dir) / settings.backup_dir).resolve()
        source = (transfer.latest_backup(backup_dir, namespace=loaded.namespace) if args.backup_dir is not None
                  else transfer.latest_project_backup(project_dir, settings.backup_dir, namespace=loaded.namespace))
        if source is None:
            others = sorted(path for path in backup_dir.iterdir() if transfer.is_bundle(path)) \
                if backup_dir.is_dir() else []
            hint = (f"It holds exports of other namespaces. Select one with --archive, for example "
                    f"--archive {display_command([str(others[-1])])}." if others
                    else "Use --backup-dir or --archive.")
            raise transfer.TransferError(f"No export found in {backup_dir}. {hint}")
    if source is not None:
        loaded.archive = transfer.open_archive(source, minimum=settings.archive_version_min,
                                               verify_launcher=not args.dry_run)
        if args.namespace_name is None or args.namespace_name == loaded.archive.namespace_name:
            loaded.namespace_name = loaded.archive.namespace_name
            loaded.namespace = config.namespace(loaded.namespace_name)
        # Setup reads the archive only for its installers.
        if not args.dry_run and (args.mode == "import" or args.verify or "installers" in loaded.archive.items):
            unlock_archive(args, project_dir, loaded.namespace, loaded.archive)


# Open an encrypted export before anything changes: with this deployment's own export passwords, else by asking (BAK-1).
def unlock_archive(args, project_dir: Path, namespace: str, archive: transfer.Archive) -> None:
    if transfer.unlocked(archive):
        if args.password_stdin:
            raise transfer.TransferError("This export is not encrypted. Omit --password-stdin.")
        return
    transfer.require_openssl()
    if args.password_stdin:
        try:
            opened = transfer.unlock(archive, sys.stdin.readline().rstrip("\r\n"))
        except UnicodeEncodeError:
            opened = False
        if not opened:
            raise transfer.TransferError("This password does not open the export, or the export is damaged. Nothing changed.")
        return
    try:
        saved = luntu.export_passwords(project_dir, namespace)
    except (luntu.LuntuError, store.StoreError, OSError):
        # A host without a running Docker or without Luntu's image can still ask.
        saved = []
    if (own := transfer.unlock_saved(archive, saved)) is not None:
        print("The export is encrypted. " + ("The export password of this deployment opens it."
              if own == store.EXPORT_PASSWORD else f"The former export password {own} of this deployment opens it."),
              file=sys.stderr, flush=True)
        return
    prompt = ("Export password, or the Luntu administrator's password of the deployment that made the export: "
              if archive.manifest["encryption"]["luntu"] else "Export password of the deployment that made the export: ")
    if not can_ask_password():
        raise transfer.TransferError("This export is encrypted. Run loaf in a terminal to enter its password, or add "
                                     "--password-stdin.")
    for _ in range(3):
        password = getpass(prompt)
        if password and transfer.unlock(archive, password):
            return
        print("This password does not open the export, or the export is damaged.", file=sys.stderr, flush=True)
    raise transfer.TransferError("The export was not opened. Nothing changed.")


# getpass asks at the terminal itself, also when standard input is the archive.
def can_ask_password() -> bool:
    if sys.stdin.isatty():
        return True
    try:
        with open("/dev/tty", "rb"):
            return sys.stderr.isatty()
    except OSError:
        return False


# The types and image groups that a new export holds.
def export_types(parser, args, components: Selection, project_dir: Path,
                 settings: config.Settings) -> tuple[Sequence[str], Sequence[str]]:
    terminal = settings.terminal_server_enabled and not args.no_terminal_server
    mcpo_available = settings.mcpo_enabled and not args.no_mcpo
    insight_available = any(insight.enabled(settings, name) for name in insight.DASHBOARDS)
    # Named types take exactly those, and then every image group; -TYPE leaves out of the defaults.
    from_defaults = not components.operations or not components.operations[0][0]
    defaults = (transfer.default_export_types(
        project_dir, settings, terminal=terminal, mcpo_enabled=mcpo_available,
        insight_enabled=insight_available, training_enabled=training.enabled(settings))
        if from_defaults else ())
    groups = settings.default_images_included if from_defaults else config.TRANSFER_IMAGES
    selected = transfer.expand_types(components, terminal_available=terminal,
                                     mcpo_available=mcpo_available,
                                     source_available=transfer.checkout_paths(project_dir) is not None,
                                     training_available=training.enabled(settings),
                                     insight_available=insight_available,
                                     defaults=defaults)
    if args.no_terminal_server and "terminals" in selected:
        parser.error("--no-terminal-server leaves out the terminals type. Omit one of them.")
    if args.no_mcpo and "tools" in selected:
        parser.error("--no-mcpo leaves out the tools type. Omit one of them.")
    return selected, groups


# An archive of another namespace transfers only the portable types, unless --namespace or config selects it.
def check_archive_namespace(args, loaded: Loaded) -> None:
    archive, selected = loaded.archive, loaded.selected
    if archive is not None and args.namespace_name is not None and args.namespace_name != archive.namespace_name:
        if not (args.mode == "import" and set(selected) <= set(transfer.PORTABLE_TYPES)):
            raise transfer.TransferError(
                f"The export is of namespace {config.namespace(archive.namespace_name)}. Select the matching "
                f"--namespace, or import only {', '.join(transfer.PORTABLE_TYPES)} into another namespace.")
    if archive is not None and args.mode == "import" and args.namespace_name is None \
            and archive.namespace_name != loaded.settings.namespace_name \
            and "config" not in selected and not set(selected) <= set(transfer.PORTABLE_TYPES):
        # Without --namespace, volumes of a deployment must not land in the archive's namespace by surprise. The
        # config type brings the archive's namespace into the project's settings, so it adopts it on purpose.
        raise transfer.TransferError(
            f"The export is of namespace {config.namespace(archive.namespace_name)}, but this project's namespace is "
            f"{config.namespace(loaded.settings.namespace_name)}. Select the matching --namespace or project, or import only "
            f"{', '.join(transfer.PORTABLE_TYPES)}.")


# The checks that need the settings: import --delete, the download parts and the options that depend on services.
def check_loaded_options(parser, args, operands: Operands, loaded: Loaded) -> None:
    settings = loaded.settings
    if args.delete and not (args.mode == "import" and "models" in loaded.selected):
        parser.error("--delete applies to the models type of import.")
    if args.mode == "download":
        defaults = ("models", *(("mcpo",) if settings.mcpo_enabled else ()))
        loaded.download_parts = present(operands.download_selection).resolve(defaults)
        if not loaded.download_parts:
            parser.error("No enabled download parts selected.")
        if "mcpo" in loaded.download_parts and not settings.mcpo_enabled:
            parser.error("The mcpo download part requires the MCP tools. Switch them on in Luntu under Configuration, General.")

    if args.wait_timeout is not None and args.mode not in ("run", "restart", "config"):
        parser.error("--wait-timeout is only supported by commands that start services.")

    if args.with_apt_repos and not settings.terminal_server_enabled:
        parser.error("--with-apt-repos applies to the terminal image, which builds only with the terminal server switched on.")


# loaf docker ps, rm and prune.
def run_docker_command(args, operands: Operands, target: Target, namespace: str, journal: activity.Journal) -> int:
    project_dir, docker_types = target.project_dir, operands.docker_types
    override = args.config_dir.resolve() if args.config_dir is not None else None
    with_containers = next_command(project_dir, override, args.namespace_name, "docker", "rm", "containers", *docker_types,
                                   system=target.system_mode)
    try:
        if operands.docker_names:
            return remove_named_resources(operands.docker_names, namespace, project_dir, dry_run=args.dry_run,
                                          force=args.force, verbose=args.verbose)
        if operands.docker_command == "prune":
            return prune_resources(namespace, project_dir, cache=args.cache, dry_run=args.dry_run,
                                   force=args.force, verbose=args.verbose)
        return docker_resources(present(operands.docker_command), docker_types, namespace, project_dir,
                                dry_run=args.dry_run, force=args.force, verbose=args.verbose,
                                with_containers=with_containers)
    except subprocess.CalledProcessError as exc:
        journal.error = "Docker refused the removal."
        return command_failure(exc)
    except (OSError, ValueError, AlreadyRunningError) as exc:
        journal.error = str(exc)
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # OUT-4
        journal.error = "interrupted"
        print("Interrupted.", file=sys.stderr)
        return 130


# loaf test: report the test dependencies, or run the selected tests in a child process.
def run_tests(parser, args, target: Target, settings: config.Settings, tests_project: Path,
              selection: TestWords | None = None) -> int:
    project_dir, system_mode = target.project_dir, target.system_mode
    namespace = config.namespace(settings.namespace_name)
    deps_python = testdeps.test_python(project_dir, system_mode)
    if args.check_deps:
        return 0 if testdeps.print_suites(testdeps.check(namespace, settings, python=deps_python),
                                          verbose=args.verbose) else 1
    runtime_dir = project_dir / "tests" if system_mode else setup.data_path(project_dir, Path("dist/tests"))
    from . import testing

    selection = selection or TestWords()
    if selection.last:
        stored = testing.load_last(runtime_dir)
        if stored is None:
            parser.error("There is no earlier loaf test with words or runtime options to repeat.")
        repeated = {name: stored[name] for name in TEST_RUNTIME_OPTIONS}
        print("Repeating loaf test " + " ".join(
            [*stored["words"], *(f"--{name.replace('_', '-')} {value:g}s"
                                 for name, value in repeated.items() if value is not None),
             *(("--full",) if stored["full"] else ())]), file=sys.stderr)
        selection = test_selection(parser, argparse.Namespace(**repeated, full=stored["full"], badges=args.badges,
                                                              check_deps=False), stored["words"])
    options = selection.options
    runtime_limited = any(value is not None for value in options.values())
    if selection.parts is not None:
        parts = selection.parts.resolve(testgroups.PART_NAMES, aliases={"all": testgroups.PART_NAMES})
    elif runtime_limited:
        # Runtime limits alone take as much of every part as this host can run; the parts of the host always stay.
        available = {testgroups.BASELINE, "extended",
                     *testdeps.available_parts(testdeps.check(namespace, settings, python=deps_python))}
        parts = tuple(part for part in testgroups.PART_NAMES if part in available)
        if left_out := [part for part in testgroups.PART_NAMES if part not in available]:
            print(f"Leaving out the parts {', '.join(left_out)}, whose prerequisites are missing here; "
                  "'loaf test --check-deps' names them.", file=sys.stderr)
    elif selection.names or selection.failed:
        parts = testgroups.PART_NAMES
    else:
        parts = (testgroups.BASELINE,)
    if not parts and not args.dry_run:
        parser.error("No test part is selected.")
    runner_selection = json.dumps({
        "parts": list(parts), "groups": list(selection.groups), "names": list(selection.names),
        "failed": selection.failed, "dry_run": bool(args.dry_run), "full": selection.full,
        "fresh_runtimes": bool(args.fresh_runtimes), **options,
    })

    # A child isolates suite imports. Require a nonempty suite on every
    # supported Python version.
    tests_dir = tests_project / TESTS_DIR
    log_file = runtime_dir / "test.log" if settings.log_file is None else assets.storage_dir(project_dir) / settings.log_file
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
               str(runtime_dir if system_mode else project_dir), str(log_file), str(runtimes.path_for(project_dir)),
               runner_selection]
    env = dict(os.environ)
    jobs = env.get("LOAF_TEST_JOBS")
    if jobs is not None:
        try:
            jobs = str(config.positive_int(jobs))
        except ValueError as exc:
            parser.error(f"LOAF_TEST_JOBS: {exc}")
    else:
        jobs = str(settings.jobs)
    env["LOAF_TEST_JOBS"] = jobs
    for flag in config.TEST_FLAGS:
        env.setdefault(flag.upper(), "1" if getattr(settings, flag) else "0")
    # The GPU model workflow serves on the configured GPU runtime; exported variables take precedence.
    for variable, value in (("GPU_BACKEND", settings.gpu_backend), ("GPU_PLATFORM", settings.gpu_platform),
                            ("ROCDXG_DIR", str(settings.rocdxg_dir))):
        env.setdefault(variable, value)
    if selection.repeatable:
        try:
            testing.save_last(runtime_dir, selection.words, dict(options), selection.full)
        except OSError as exc:
            print(f"Could not remember the selection for loaf test last: {failure_text(exc)}", file=sys.stderr)
    try:
        # Tests never read the caller's terminal: a confirmation prompt would wait unseen behind captured output.
        return subprocess.run(command, cwd=tests_project, stdin=subprocess.DEVNULL,
                              check=False, env=env).returncode
    except OSError as exc:
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


# Print the tether instructions or a reverse proxy configuration; None for other commands.
def print_integration(parser, args, integration: str | None, settings: config.Settings) -> int | None:
    if integration == "tether":
        print(integrations.TETHER_INSTRUCTIONS, end="")
        return 0
    if integration in integrations.REVERSE_PROXIES:
        if args.dry_run or args.namespace_name is not None:
            parser.error(f"integration {integration} prints a configuration. Omit --dry-run and --namespace.")
        dashboards, notes = insight.proxy_sites(settings)
        print(integrations.reverse_proxy_config(integration, [(None, settings.webui_url(numeric_loopback=True), 443), *dashboards], notes),
              end="")
        return 0
    return None


# Refuse a folder without settings where the command needs a project, a missing CPU override and setup --namespace.
def require_project(parser, args, argv: Sequence[str] | None, operands: Operands, target: Target,
                    selected: Sequence[str]) -> None:
    project_dir, config_dir = target.project_dir, present(target.config_dir)
    # Only the model and volume types stop and inspect Compose services.
    compose_types = {"models", *transfer.SERVICE_TYPES}
    if not (operands.editor_integration or args.verify or operands.removes_export
            or (args.mode == "export" and not compose_types & set(selected))
            or args.mode in (*INSTALL_MODES, "import") or target.system_mode or project_ready(project_dir, config_dir)):
        system = "--system"
        if args.project_dir is None and args.config_dir is None and assets.system_deployment_installed():
            original = sys.argv[1:] if argv is None else argv
            system = display_command([str(assets.SYSTEM_LAUNCHER), "--system", *original])
        parser.error(f"{project_dir} has no settings in {config_dir}. {project_hint(system)} "
                     "loaf setup makes a folder a project.")

    cpu_file = assets.DATA_DIR / "compose.cpu.yml"
    if args.cpu and not cpu_file.is_file():
        parser.error(f"The CPU Compose override is missing: {cpu_file}.")

    if args.mode in INSTALL_MODES and args.namespace_name is not None:
        parser.error(f"{args.mode} prepares the checkout and host. Omit --namespace.")


# Print the systemd unit or an editor configuration, else read what the commands need; a status when it printed.
def prepare_inputs(parser, args, operands: Operands, scope: Scope, download_parts: Sequence[str]) -> Inputs | int:
    project_dir, settings, layer_dirs = scope.project_dir, scope.settings, scope.layer_dirs
    integration = operands.integration
    steps = []
    try:
        if integration == "systemd":
            if sys.platform != "linux":
                parser.error("integration systemd requires Linux.")
            launcher = project_command(project_dir, scope.override_dir, scope.namespace_name, system=scope.system_mode)
            print(integrations.systemd_unit(project_dir, launcher, 0 if scope.system_mode else os.getuid(), cpu=args.cpu,
                                            mode=args.boot_mode or RUN_LAST), end="")
            return 0

        model_set = models.ModelSet()
        models_file = None
        if operands.editor_integration or "models" in download_parts:
            models_file = select_models_file(layer_dirs, args.models_file, settings.models_file)
            model_set = models.read(models_file)
        if operands.editor_integration:
            if not model_set.chat:
                parser.error(f"{models_file} has no [models.chat.<name>] entry to configure.")
            selected_models = ((model.ollama_name, model.ollama_name) for model in model_set.chat)
            webui_url = settings.webui_url()
            editor_config = (integrations.continue_config(webui_url, selected_models) if integration == "continue"
                             else integrations.kilo_config(webui_url, selected_models, settings.context_length))
            print(editor_config, end="")
            return 0

        mcpo_path = config.select_file(layer_dirs, settings.mcpo_config_file)
        timeout = args.wait_timeout if args.wait_timeout is not None else settings.wait_timeout
        if args.mode in ("status", "export"):
            steps = plan("status") if args.mode == "status" else []
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return Inputs(model_set, models_file, mcpo_path, timeout, steps)


# Refuse what Docker's state already forbids, then show what the import changes and ask, before it creates or moves
# anything. An exit status when the import ends here.
def review_import(args, scope: Scope, operands: Operands, loaded: Loaded) -> int | None:
    project_dir, namespace, archive, selected = scope.project_dir, scope.namespace, present(loaded.archive), loaded.selected
    try:
        # When the import stops the services that run, only other containers can hold the volumes.
        stops = backups.import_stops(selected, replace=args.replace)
        ours = [name for service in services.SERVICES for name in service.names] if stops else ()
        if transfer.import_note(project_dir, namespace).is_file():
            if args.dry_run:
                print("An earlier import was interrupted. A real run first puts back the data that it was replacing.\n")
            else:
                with project_lock(project_dir):
                    transfer.recover_import(project_dir, namespace)
        if not args.dry_run:
            with transfer.paused_services(ours):
                transfer.check_import(project_dir, archive, operands.components, namespace=namespace, replace=args.replace)
        print(transfer.import_review(
            project_dir, namespace, archive, selected, config_dir=scope.config_dir, settings=scope.settings), flush=True)
        if missing := transfer.missing_core_images(project_dir, namespace, archive, selected):
            print(f"\nWarning: neither the archive nor this host has {', '.join(missing)}. The deployment cannot "
                  "serve before you build them with loaf build or import an export that holds them.", flush=True)
        if args.replace:
            replaced = ", ".join(kind for kind in selected if kind not in backups.KEPT)
            print("\n" + (f"The import replaces the current data of {replaced}. " if replaced else "")
                  + backups.replacement_text(selected), flush=True)
        if args.replace or stops:
            print("Services that run stop for the import, Luntu too, and start again afterwards." if stops
                  else "No service stops.", flush=True)
    except (OSError, transfer.TransferError, AlreadyRunningError) as exc:
        print(f"Error: {failure_text(exc)}", file=sys.stderr)
        return 1
    if not args.dry_run and not confirm_transfer(args.yes):
        return 1
    return None


# The command behind main. journal takes what Luntu's activity list shows of it.
def run_command(argv: Sequence[str] | None, journal: activity.Journal, verify_code: str | None) -> int:
    parser, args, requested_mode = parse_command_line(argv)
    system_mode = selects_system(args)
    if verify_code:
        from . import signing

        signature_project = (args.project_dir or default_project(args.mode)).resolve()
        if not signing.check(verify_code, project=signature_project, config_dir=args.config_dir,
                             system=system_mode):
            return 1

    # Parse and check the whole command line before anything is read from the project.
    check_command_name(parser, args)
    operands = parse_operands(parser, args, requested_mode)
    if (code := help_or_version(parser, args, operands)) is not None:
        return code
    check_subcommands(parser, args, operands)
    check_research_options(parser, args, operands)
    check_docker_options(parser, args, operands)
    check_transfer_options(parser, args, operands)
    check_other_options(parser, args, operands)
    unexpected = select_project_option(parser, args)

    if args.mode in PROJECTLESS_COMMANDS and not (args.mode == "inspect" and operands.inspect_path is None):
        return projectless_command(args, parser, completion_command=operands.completion_command,
                                   docs_name=operands.docs_name, inspect_path=operands.inspect_path, unexpected=unexpected)
    tests_project: Path | int | None = None
    if args.mode == "test":
        tests_project = tests_folder(parser, args, argv, system_mode)
        if isinstance(tests_project, int):
            return tests_project
    check_setup_force(parser, args, operands.setup_selection, system_mode)

    # Resolve the project, its settings and the archive; only reads happen up to the dispatch.
    target = resolve_project(parser, args, operands, system_mode)
    if isinstance(target, int):
        return target
    if not args.dry_run:
        runtimes.activate(runtimes.path_for(target.project_dir))
    if args.mode in ("package", "clean"):
        return package_or_clean_command(args, parser, project_dir=target.project_dir, system_mode=system_mode,
                                        targets=operands.targets, unexpected=unexpected)
    locate_settings(parser, args, operands, target)
    loaded = load_deployment(parser, args, operands, target)
    if isinstance(loaded, int):
        return loaded
    check_loaded_options(parser, args, operands, loaded)

    if loaded.stored and not args.dry_run and not args.verify \
            and activity.recorded(args.mode, args.arguments):
        journal.begin(target.project_dir, loaded.namespace, activity.title(sys.argv[1:] if argv is None else argv),
                      verbose=args.verbose)

    if args.mode == "docker":
        return run_docker_command(args, operands, target, loaded.namespace, journal)
    if isinstance(tests_project, Path):
        return run_tests(parser, args, target, loaded.settings, tests_project, operands.test_selection)
    if (code := print_integration(parser, args, operands.integration, loaded.settings)) is not None:
        return code

    require_project(parser, args, argv, operands, target, loaded.selected)
    override_dir = target.config_dir if args.config_dir is not None else None
    scope = Scope(target.project_dir, present(target.config_dir), override_dir, tuple(target.layer_dirs), loaded.settings,
                  loaded.namespace, loaded.namespace_name, system_mode)
    # Dispatch the remaining modes; every earlier check only validated the inputs.
    inputs = prepare_inputs(parser, args, operands, scope, loaded.download_parts)
    if isinstance(inputs, int):
        return inputs
    if args.mode == "import" and not args.verify and (code := review_import(args, scope, operands, loaded)) is not None:
        return code
    return run_dispatched(args, scope, target, operands, loaded, inputs, journal)


# Create the project, adopt the backup folder that it is, and run the command; failures end with their exit status.
def run_dispatched(args, scope: Scope, target: Target, operands: Operands, loaded: Loaded, inputs: Inputs,
                   journal: activity.Journal) -> int:
    if args.mode in (*INSTALL_MODES, "import") and not args.dry_run and not target.system_mode:
        # Setup and import create a missing project directory, but only once every check has passed.
        target.project_dir.mkdir(parents=True, exist_ok=True)
    # The backup folder that setup or import makes the project, at its location after the move.
    adopted = None
    archive = loaded.archive
    try:
        if target.adopt_backup:
            # The first change: everything above only read and validated.
            adopted, archive = adopt_export(args, target.project_dir, loaded.settings, archive)
        # Setup and restore handle their own locking and run outside the shared plan.
        if args.mode in INSTALL_MODES:
            named = {name for add, name in present(operands.setup_selection).operations if add and name != "all"}
            return setup_command(args, scope, target.setup_parts, named=named, archive=archive, adopted=adopted,
                                 standalone=target.standalone_setup)
        return run_project_command(args, scope, target, operands, loaded, inputs, archive=archive, adopted=adopted)
    except subprocess.CalledProcessError as exc:
        journal.error = f"A Docker command failed (exit {exc.returncode})."
        return command_failure(exc)
    except (OSError, config.ConfigError, AlreadyRunningError, setup.SetupError, transfer.TransferError,
            DockerQueryError, acceleration.AccelerationError, models.ModelError, training.TrainingError, luntu.LuntuError,
            store.StoreError, accounts.AccountError, snapshots.SnapshotError, tarfile.TarError, EOFError, zlib.error) as exc:
        journal.error = failure_text(exc)
        print(f"Error: {journal.error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt as exc:
        journal.error = "interrupted"
        # Conventional 128 + the signal; the lock context releases even on interruption.
        print("Interrupted.", file=sys.stderr)
        return 128 + getattr(exc, "number", 2)


# Move the backup folder that the project is into its exports; the moved folder and the archive read from there.
def adopt_export(args, project_dir: Path, settings: config.Settings,
                 archive: transfer.Archive | None) -> tuple[Path | None, transfer.Archive | None]:
    if args.dry_run:
        if args.mode in INSTALL_MODES:
            print(f"Move the export to {assets.storage_dir(project_dir) / 'exports'} and make {project_dir} the project.")
            if assets.system_deployment_installed():
                print(system_restore_hint(project_dir))
        return None, archive
    try:
        with project_lock(project_dir):
            moved = transfer.adopt_bundle(project_dir, keep_launcher=not assets.system_deployment_installed())
    except OSError as exc:
        raise transfer.TransferError(
            f"Cannot make the export folder {project_dir} the project: {exc}. Copy the folder to a "
            "writable location, or run its loaf from the project directory.") from exc
    print(f"Moved the export to {moved}. {project_dir} is the project now.", file=sys.stderr, flush=True)
    if archive is not None and archive.path.parent == project_dir:
        archive = transfer.open_archive(moved, minimum=settings.archive_version_min, verify_launcher=False)
    return moved, archive


# Run a command on the deployment through its Compose project.
def run_project_command(args, scope: Scope, target: Target, operands: Operands, loaded: Loaded, inputs: Inputs, *,
                        archive: transfer.Archive | None, adopted: Path | None) -> int:
    settings, timeout = loaded.settings, inputs.timeout
    compose = Compose(target.project_dir, files=serving_files(settings, args.cpu), namespace=loaded.namespace,
                      settings=settings, verbose=args.verbose, build_apt_sources=args.with_apt_repos, log_name=args.mode)
    if args.mode == "config":
        warn_unused_settings(config.unused_values(setting_texts(scope)))
    if args.mode in ("run", "status", "secrets"):
        warn_plain_secret_folders(scope)
    if args.mode == "secrets":
        return secrets_command(args, scope, compose, operands.secret_operands)
    if args.mode == "config":
        return config_command(args, scope, compose, operands.config_operands, timeout=timeout)
    if args.mode in ("run", "restart"):
        return start_command(args, scope, compose, operands.names, timeout=timeout)
    if args.mode == "stop":
        return stop_command(args, scope, compose, operands.names, remove_containers=args.remove_containers is not False)
    if args.mode in ("build", "upgrade"):
        return build_command(args, scope, compose, operands.names)
    if args.mode == "research" and (code := run_research_command(args, scope, compose, operands)) is not None:
        return code

    if args.mode == "activity":
        return activity_command(args, scope)
    if args.mode == "inspect":
        return list_exports(scope)
    if args.mode in TRANSFER_MODES:
        return run_transfer_command(args, scope, compose, operands, loaded, inputs, archive=archive, adopted=adopted,
                                    adopt_backup=target.adopt_backup)
    if args.mode == "model":
        return run_model_command(args, scope, compose, operands, target.layer_dirs)

    if args.mode == "status":
        return status_command(args, scope, compose=compose, steps=inputs.steps)
    # What remains is download.
    require_online(settings)
    if "models" in loaded.download_parts:
        models_command(args, scope, compose, inputs.model_set, inputs.models_file, download=True)
    if "mcpo" in loaded.download_parts:
        prepare_tools(scope, compose, online=True, dry_run=args.dry_run)
    if not args.dry_run:
        print("Downloads complete. Next: " + scope_command(scope, "run", "chat"), flush=True)
    return 0


# Dispatch a research command; None for one that this does not know.
def run_research_command(args, scope: Scope, compose: Compose, operands: Operands) -> int | None:
    command, operand, research_operands = operands.research_command, operands.research_operand, operands.research_operands
    if command in training.COMMANDS:
        return training_command(args, scope, compose, command, research_operands)
    if command == "ui-account":
        code = research_ui_account(args, scope, operand)
        if operand is not None and code == 0:
            snapshots.take_or_warn(scope)
        return code
    if command == "api":
        return research_api(args, scope, research_operands)
    if command == "jobs":
        return research_jobs(args, scope)
    if command in ("wait", "cancel"):
        return (research_wait if command == "wait" else research_cancel)(args, scope, present(operand))
    if command == "keep":
        return keep_command(args, scope, compose, *research_operands)
    if command == "list":
        return research_list(args, scope, compose)
    return None


# Export, import, or verify or remove an export.
def run_transfer_command(args, scope: Scope, compose: Compose, operands: Operands, loaded: Loaded, inputs: Inputs, *,
                         archive: transfer.Archive | None, adopted: Path | None, adopt_backup: bool) -> int:
    if operands.removes_export:
        return remove_export(args, scope)
    if args.verify:
        if args.dry_run:
            print(transfer.report("Verification preview", ("Archive", present(archive).location),
                                  ("Checks", "Member hashes, contents and image platforms")))
        else:
            backups.verify(present(archive), scope.namespace, sha256_hex=args.sha256)
        return 0
    if args.mode == "export":
        return export_command(args, scope, compose=compose, selected=loaded.selected, steps=inputs.steps,
                              mcpo_path=inputs.mcpo_path, groups=loaded.groups)
    if args.dry_run:
        return import_preview(args, scope, archive=present(archive), selected=loaded.selected, adopt_backup=adopt_backup)
    stops = backups.import_stops(loaded.selected, replace=args.replace)
    with interrupts.handled(), services_stopped(args, scope, compose, stops, timeout=inputs.timeout):
        return import_command(args, scope, archive=present(archive), components=operands.components, adopted=adopted)


# loaf model list, import, download, rename, rm and export.
def run_model_command(args, scope: Scope, compose: Compose, operands: Operands, layer_dirs: Sequence[Path]) -> int:
    command, model_operands = operands.model_command, operands.model_operands
    models_file = select_models_file(layer_dirs, args.models_file, scope.settings.models_file)
    if command == "list":
        return model_list_command(scope, models_file)
    if command == "import":
        return model_import_command(args, scope, compose, models_file, model_operands[0])
    if command == "download":
        return model_download_command(args, scope, compose, model_operands[0])
    if command == "rename":
        return model_rename_command(args, scope, compose, *model_operands)
    if command == "rm":
        return model_remove_command(args, scope, compose, models_file, model_operands[0])
    return model_export_command(args, scope, models_file, model_operands[0])


