# cli.py - Cross-platform launcher behind the installed loaf command.
# Requires Python 3.10+ and Docker Compose; uses only the Python standard library.
# Keep planning separate from execution so dry runs and tests need no Docker daemon.
"""Local AI Ferry builds, runs and transfers local Ollama and Open WebUI deployments."""

from __future__ import annotations

import argparse
from contextlib import nullcontext, suppress
from dataclasses import dataclass, replace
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
from typing import Callable, Collection, Iterable, Mapping, Sequence
import zlib

from . import (accounts, acceleration, apt, assets, backups, cleanup, completion, config, controls, deployment, docs, insight,
               integrations, luntu, luntu_api, mcpo, models, packagelocks, readiness, resources, services, setup, statusline,
               store, testdeps, training, transfer, websearch)
from .locks import AlreadyRunningError, PROJECT_LOCK, project_lock
from .progress import wait_status
from .selection import Selection


# --- Command names and model-list grammar ---
SERVICES = deployment.SERVICES
PROFILES = deployment.PROFILES
SERVING = deployment.SERVING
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
             runtime_dir=sys.argv[5], badges_dir=sys.argv[6], log_file=sys.argv[7]))
"""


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

    The model INI is read with the NAME.local.ini beside it (models.local.ini for models.ini), whichever way it is
    selected: a configured models_file, a layer's file or --models-file. Entries added by 'loaf model import' go there.
    """
    if override is not None:
        return override.absolute()
    name = configured or "models.ini"
    # A local list appends to the list beside it; alone it would be silently ignored.
    for directory in layers:
        if (models.local_path(directory / name).is_file() and not (directory / name).is_file()
                and not (directory / name).is_symlink()):
            raise models.ModelFileError(f"{models.local_path(directory / name)} has no {directory / name} to append to. "
                                        "Create the list or remove the local one.")
    return config.select_file(layers, name)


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
    serving_profiles = (mode,)
    others = tuple(service for name in PROFILES if name != mode for service in SERVICES[name])
    # Web search can run offline too; SearXNG then only serves the local network (CTL-4, WEB-1).
    for enabled, profile, service in ((mcpo_server, mcpo.PROFILE, mcpo.SERVICE),
                                      (web_search, websearch.PROFILE, websearch.SERVICE),
                                      (terminal_server, deployment.TERMINAL_PROFILE, deployment.TERMINAL_SERVICE)):
        if enabled:
            serving_profiles += (profile,)
            targets.append(service)
        else:
            others += (service,)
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
                                       verbose=verbose > 0)
        self.settings = settings or config.Settings()
        self.verbose = verbose
        # loaf build --with-apt-repos: the [terminal_server] APT settings also serve the terminal image's build.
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
        if self.deployment is not None:
            variables.update(self.deployment.variables())
        variables.update(insight.compose_variables(self.settings))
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
            if name in APT_SOURCE_TEXT or name in luntu.SECRET_VARIABLES:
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
        if self.verbose >= 2:
            self.trace(step, variables)
        env = self.environment(variables)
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


# Compose files for GPU, CPU or ROCm serving, in overlay order (OLL-3).
def serving_files(settings: config.Settings, on_cpu: bool) -> tuple[Path, ...]:
    # CPU serving resets the GPU requests; ROCm replaces the NVIDIA request with the platform's devices.
    gpu = acceleration.overlay(settings, cpu=on_cpu)
    return (assets.DATA_DIR / "compose.yml", *((assets.DATA_DIR / "compose.cpu.yml",) if on_cpu else ()),
            *((gpu,) if gpu else ()))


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


# Run a read-only Docker query and surface its last error line.
def docker_query(command: list[str], environment: dict[str, str], cwd: Path | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True, check=False)
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise DockerQueryError(lines[-1] if lines else f"{display_command(command[:3])} failed (exit {result.returncode}).")

    return result.stdout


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


    return notes


# Follow logs for the relevant profiles without holding the project lock.
def follow_logs(compose: Compose, mode: str, *, dry_run: bool) -> None:
    profiles, targets = PROFILES, ()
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
TRANSFER_OPTIONS = (*DEPLOYMENT_OPTIONS, "--backup-dir", "--archive")
SETUP_OPTIONS = ("--config-dir", "--dry-run", "--archive", "--force", "--repository-dir")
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
    "The config part copies the model selection in effect and creates empty config.local.ini and\n"
    "models.local.ini files for this deployment's own settings and models. To skip inherited system settings,\n"
    "add the line 'system_config =' under [launcher] in the project's config.ini.\n"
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
        "Without a name, run repeats the most recent run mode (for example offline, chat or all), or starts Luntu\n"
        "alone when there is none. The first start creates the settings database, the secrets and the account admin,\n"
        "and prints its password. Open Luntu to build images, download models and start services.\n"
        "online and offline do the same and switch the whole deployment to that mode: services that run follow.\n"
        f"Other names start services: {', '.join(services.NAMES)}.\n"
        "chat is Ollama and Open WebUI with the tools that are switched on, all is every service.",
    ),
    "restart": CommandHelp(
        "Start services again with new containers.", (*START_OPTIONS, "--cpu"),
        f"Names are {', '.join(services.NAMES)}. Without one,\n"
        "restart takes chat.",
    ),
    "config": CommandHelp("Show or change the settings of the deployment, as Luntu's Configuration page does."),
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
        (*TRANSFER_OPTIONS, "--verify", "--sha256", "--no-terminal-server", "--no-mcpo", "--no-web-search", "--yes"),
        "Types are source, config, installers, images, models, models-research, research-datasets, chats,\n"
        "terminals, tools, models-training, luntu and telemetry. project means config and installers; volumes groups the\n"
        "deployment's data volumes. terminals adds chats. Without types, export takes what [transfer]\n"
        "default_volumes_included, default_images_included and default_optional_parts list, as far as the\n"
        "deployment has it; named types take exactly those, and images then saves every image group.\n"
        "Export compares its parts with the newest export of the namespace, prints the table and asks\n"
        "'Proceed? [y/N]' before it changes anything. Without a terminal it refuses unless you add --yes.\n"
        "--dry-run prints the table and stops. --verify checks an existing archive instead; use --archive.\n"
        "Models are saved as they are stored; 'loaf model export' writes one model for another host.",
    ),
    "import": CommandHelp(
        "Import selected types from an export. Alias: loaf restore. Local model files use 'loaf model import'.",
        (*TRANSFER_OPTIONS, "--sha256", "--with-project", "--delete", "--yes"),
        "Types are those of export. Omit them to import everything in the archive.\n"
        "models merge into the model store; add --delete to mirror them. chats and\n"
        "terminals need new or empty volumes. source replaces the archived files in the project.\n"
        "Import prints each part as this host holds it and as the archive records it, and asks 'Proceed? [y/N]'\n"
        "before it changes anything. Without a terminal it refuses unless you add --yes. It warns when neither\n"
        "the archive nor this host has the Ollama or Open WebUI image. It starts no service; 'loaf run' starts\n"
        "Luntu, and 'loaf run offline' replays the saved model definitions with chat.\n"
        + ADOPT_NOTE.rstrip("\n"),
    ),
    "inspect": CommandHelp(
        "Inspect an export folder or archive file and show its parts, sizes and creation date.",
        (),
        "PATH is any host path to an export folder or its .tar.gz archive. Only loaf.json and filesystem metadata are\n"
        "read; nothing is verified, changed or hashed. The parts, their files and sizes, archive time and launcher\n"
        "presence come from the manifest and the files. In Luntu the guard inspects the host path read-only.",
    ),
    "model": CommandHelp("Download, import, export, rename or remove one model."),
    "integration": CommandHelp("Print a host integration."),
    "secrets": CommandHelp(
        "List the secrets of the deployment, with -v their values, or renew one.",
        ("--config-dir", "--namespace", "--allow-secrets-printing"),
        "'renew NAME' creates a new value and starts the services that use it again."),
    "test": CommandHelp(
        "Run the verification suite from the checkout or Debian package.",
        ("--config-dir", "--cpu", "--badges", "--check-deps"),
        "Use --cpu to run the Docker and model workflow tests with CPU inference. "
        "--check-deps reports which suites have every dependency.",
    ),
}
INTEGRATION_HELP = {
    "systemd": CommandHelp("Print a systemd unit that starts the deployment.", ("--config-dir", "--namespace", "--cpu")),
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
        "Remove the deployment's Docker resources of the selected types.",
        ("--config-dir", "--namespace", "--dry-run", "--force"),
        "Types are all, containers, images, volumes and networks. rm lists the resources\n"
        "and asks before it removes them. Volumes hold the models, the Open WebUI accounts\n"
        "and chats and the terminal user folders: save them first with loaf export.\n"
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
    "Create a sign-in account of Luntu, or give it a new password, and print the password.",
    (*RESEARCH_OPTIONS, "--remove"),
    "NAME is a lower-case account name. The password is generated, and a blocked account may sign in again. A new\n"
    f"account gets the role {accounts.HOST_ROLE}; Luntu's account panel changes it. --remove deletes the account instead and\n"
    "keeps its trainings. The host's Docker users can always reach Luntu this way.",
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
    "Luntu's API routes are listed in docs/proposals/llm-research/luntu.md section 8.4; 401/403 answers name the\n"
    "missing sign-in or permission.",
)
RESEARCH_OPERANDS = {"list": "", **training.COMMANDS, "ui-account": "NAME", "keep": "NAME VERSION",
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
        "then adds, with PATH, to the models.local.ini beside the model list in effect. An existing entry or\n"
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
MODEL_OPERANDS = {"download": "SOURCE", "import": "PATH", "export": "NAME", "rename": "NAME NEW", "rm": "NAME"}
CONFIG_HELP = {
    "list": CommandHelp(
        "Print every setting with its value and where the settings come from.", ("--config-dir", "--namespace"),
        "While Luntu's containers run, the settings database supplies the settings; otherwise the local\n"
        "configuration files do. The header names the loaf version, Python, installation channel and source."),
    "ui-2-cli": CommandHelp(
        "Copy Luntu's settings database into the local config.local.ui file.",
        (*DEPLOYMENT_OPTIONS, "--yes"),
        "Shows every setting that differs from the local configuration, asks for confirmation and writes the full "
        "database settings (without secrets or accounts) to config.local.ui."),
    "cli-2-ui": CommandHelp(
        "Copy the local configuration settings into Luntu's settings database.",
        (*DEPLOYMENT_OPTIONS, "--save-only", "--yes", "--wait-timeout"),
        "Shows every setting that differs from Luntu's database, asks for confirmation and saves the local file "
        "values (without config.local.ui, secrets or accounts) as Luntu's active settings."),
    "set": CommandHelp(
        "Change settings and bring the services that run to them.", (*DEPLOYMENT_OPTIONS, "--save-only", "--wait-timeout"),
        "SETTING=VALUE names a setting as 'loaf config list' shows it, such as ollama.context_length=8192. loaf checks\n"
        "the values, builds images that they need and recreates only the services that they change. Before Luntu's\n"
        "settings database exists, it writes the values into config.local.ini instead.\n"
        "--save-only leaves the services as they are until 'loaf config apply'."),
    "apply": CommandHelp("Bring the services that run to the saved settings.", (*DEPLOYMENT_OPTIONS, "--wait-timeout")),
}
CONFIG_OPERANDS = {"list": "", "set": "SETTING=VALUE ...", "apply": "", "ui-2-cli": "", "cli-2-ui": ""}
SUBCOMMAND_HELP = {"integration": INTEGRATION_HELP, "docker": DOCKER_HELP, "completion": COMPLETION_HELP,
                   "research": RESEARCH_HELP, "model": MODEL_HELP, "config": CONFIG_HELP}
CLI_USAGE = "%(prog)s [GLOBAL OPTIONS] COMMAND [OPTIONS]"


# argparse type for a non-negative readiness timeout in seconds (LCH-7).
def wait_timeout_option(value: str) -> int:
    try:
        return config.wait_timeout_value(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{value!r}: expected 0 to wait without a limit or a positive number "
                                         f"of seconds up to {config.WAIT_TIMEOUT_MAX} (one week)") from exc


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
    add("--models-file", type=Path, metavar="PATH", help="Select the model INI for this run. Its NAME.local.ini beside it, when present, "
                                                  "appends its entries.")
    add("--backup-dir", type=Path, metavar="PATH", help="Override the configured backup directory.")
    add("--archive", type=Path, metavar="PATH",
        help="Select an export folder or archive file. Use - to read the archive from standard input.")
    add("--sha256", type=sha256_option, metavar="HEX",
        help="Refuse an archive file whose SHA-256 differs, before anything changes.")
    add("--with-project", action="store_true", help="Import into the current directory as a project.")
    add("--verify", action="store_true", help="Check an existing export's hashes and image platforms without Docker.")
    add("--yes", action="store_true", help="Proceed without asking. Needed where there is no terminal.")
    add("--no-terminal-server", action="store_true",
        help="Leave out the Open Terminal image, the terminal user volume and the bearer key; import then disables "
             "the terminal server.")
    add("--no-mcpo", action="store_true",
        help="Leave out the MCPO image and state. Import disables MCPO and removes its saved WebUI connections.")
    add("--no-web-search", action="store_true",
        help="Leave out the SearXNG web search image. Import then disables web search.")
    add("--delete", action="store_true", help="Mirror the archived models: delete destination model data absent from it.")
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
        help="Create the APT test repository in DIR (default: the installer cache, which exports carry).")
    add("-f", "--force", action="store_true",
        help="Replace what the named setup parts would keep, or remove without asking for confirmation.")
    add("--wait-timeout", type=wait_timeout_option, metavar="SECONDS",
        help="Override the service readiness wait from config.ini. 0 waits without a limit.")
    add("-a", "--attach", action="store_true", help="Follow live Compose logs after the workflow.")
    add("--no-cache", action="store_true", help="Build every step again instead of taking it from Docker's build cache.")
    add("--save-only", action="store_true", help="Save the settings without applying them to the running services.")
    add("--research", action="store_true", help="Name a research model instead of a chat model.")
    add("--with-apt-repos", action="store_true",
        help="Apply the [terminal_server] APT settings to the terminal image build.")
    add("--template", metavar="NAME", help="MS-SWIFT chat template in place of the one in the checkpoint's args.json.")
    add("--as", dest="as_name", metavar="NAME",
        help="Name of the new model: the Ollama chat model that a checkpoint export becomes, or the model list "
             "entry that 'model import' adds.")
    add("--to", type=Path, metavar="DIR", help="New or empty folder that 'model export' writes the model to.")
    add("--dataset", metavar="FILE", help="Dataset file name below research/datasets/ of a settings layer.")
    add("--type", dest="dataset_type", choices=training.MEASURE_TYPES, metavar="TYPE",
        help="Dataset format: " + ", ".join(training.MEASURE_TYPES) + " (default: detected).")
    add("--limit", type=int, metavar="N", help="Use only the first N dataset records.")
    add("--remove", action="store_true", help="Remove the Luntu account instead of setting a new password.")
    add("--quantization", choices=training.QUANTIZATIONS, metavar="TYPE",
        help="GGUF type of the export: " + ", ".join(training.QUANTIZATIONS) + " (default Q8_0).")
    add("--account", metavar="NAME", help="Luntu account id or name that research api acts as (default: the first administrator).")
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
        return "PATH [OPTIONS]"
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
        return f"{MODEL_OPERANDS[subcommand]} [OPTIONS]"
    if command == "config" and subcommand is not None:
        return f"{CONFIG_OPERANDS[subcommand]} [OPTIONS]".strip()
    if command == "run":
        return "[OPTIONS] [online|offline|SERVICE ...]"
    if command in ("stop", "restart"):
        return "[OPTIONS] [SERVICE ...]"
    if command in ("build", "upgrade"):
        return "[OPTIONS] [IMAGE ...]"
    if command == "secrets":
        return "[OPTIONS] [renew NAME]"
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
    canonical = TRANSFER_ALIASES.get(command, command)
    prog = " ".join(part for part in ("loaf", command, subcommand) if part)
    usage = CLI_USAGE if command is None else f"%(prog)s {command_arguments(canonical, subcommand)}"
    options = ()
    if command is None:
        description = f"{__doc__}\n\n{help_listing('Commands', COMMAND_HELP)}"
        notes = "Run 'loaf COMMAND --help' for command options.\nSee docs/cli-help.md for the full reference."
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
    return bool(environment) and Path(environment).resolve() == Path(sys.prefix).resolve()


# The project of a command without --project-dir: the current folder, else the one that holds the activated virtualenv (CFG-4).
def default_project(mode: str | None = None) -> Path:
    folder = Path.cwd().resolve()
    # Setup makes the current folder a project, and import adopts the export folder that it runs in.
    if mode in INSTALL_MODES or project_ready(folder, folder / "config") or (mode == "import" and transfer.is_bundle(folder)):
        return folder
    if active_virtualenv():
        project = Path(sys.prefix).resolve().parent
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
        entry = project / ".venv/bin/loaf"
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


# The settings files of the layers that exist, packaged defaults first.
def settings_files(layers: Sequence[Path]) -> list[str]:
    # The packaged config.ini is named as such; every layer may add its config.local.ini.
    names = [(directory, name) for position, directory in enumerate(layers)
             for name in (config.CONFIG_NAME, config.LOCAL_CONFIG_NAME) if position or name == config.LOCAL_CONFIG_NAME]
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

        if "volumes" in types:
            # The settings went with their volume: the next first start reads the files again.
            luntu.copy_path(lock_path.parent, namespace).unlink(missing_ok=True)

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

    # The settings of the files with those of the settings database over them.
    def load(self, stored: Mapping[str, str] | None) -> config.Settings:
        return config.load(*self.layer_dirs, system=self.system_mode, stored=stored)


# Run setup parts in order, skipping inapplicable default parts (SET-1).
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
            "config": f"Create {config_dir / config.CONFIG_NAME}, the model list in effect and the local override files"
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
        "config": lambda: setup.prepare_configuration(config_dir, layer_dirs[:-1], models_name, force=force,
                                                      **({"system": True} if system else {})),
        "docs": lambda: docs.export(project, force=force),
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
                       lambda: transfer.setup_from_archive(archive, project))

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
        print("Next: " + next_command(project, override_dir, None, "import", *selection))
        print(docs_hint(project))
        if adopted is not None and assets.system_deployment_installed():
            print(system_restore_hint(adopted))

    return 0


# Dispatch version, docs and completion without loading a project.
def projectless_command(args, parser, *, completion_command: str | None, docs_name: str | None,
                        inspect_path: Path | None = None, unexpected: bool) -> int:
    """Run version, docs, completion or inspect, which need no project."""
    if unexpected or args.dry_run or (args.project_dir is not None and args.mode != "inspect"):
        parser.error(f"Unexpected option for {args.mode}. See 'loaf {args.mode} --help'.")

    if args.mode == "inspect":
        try:
            print(backups.report_inspection(backups.inspect_host_path(inspect_path, config.ARCHIVE_VERSION_MIN)))
        except (backups.BackupError, transfer.TransferError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0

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


# Ask before a transfer changes anything.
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


# Write or preview an export, stopping services only when types require it.
def export_command(args, scope: Scope, *, compose: Compose, selected: Sequence[str], steps: list[Step],
                   mcpo_path: Path, groups: Sequence[str],
                   on_progress: Callable[[str], None] | None = None, client: str = "cli") -> int:
    """Show what the export would save, ask, then write an export folder. Types that save volumes stop the
    deployment's services first."""
    # Refuse unavailable types before the executable builds or services stop, also in dry runs.
    backup_dir = (args.backup_dir or scope.project_dir / scope.settings.backup_dir).resolve()
    destination = transfer.backup_path(backup_dir, namespace=scope.namespace)
    # Luntu writes the research volumes, and its ledger must match them.
    stops_luntu = bool(set(transfer.RESEARCH_TYPES) & set(selected))
    stops_services = bool(set(transfer.SERVICE_TYPES) & set(selected))
    skip_mcpo = args.no_mcpo or (scope.settings.mcpo_enabled and "tools" not in selected)
    transfer.check_export(scope.project_dir, destination, selected, namespace=scope.namespace,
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
                                 config_dir=scope.config_dir, mcpo_definition=mcpo_path), flush=True)

    guarded = luntu.in_guard()
    if stops_services and guarded:
        # The guard cannot stop itself or the Luntu that serves the page: Luntu pauses instead.
        steps += services.stop_steps([services.SERVICE[name] for name in services.expand(["all"])],
                                     remove_containers=False)
    elif stops_services:
        steps.append(STOP_ALL)
    elif "models" in selected:
        # A model snapshot tolerates the serving backend, not the downloader.
        # Without earlier steps, the stop loads every profile, so an invalid configuration fails first.
        steps.append(Step(PROFILES, STOP_DOWNLOADER.arguments, STOP_DOWNLOADER.description))
    if stops_luntu and not stops_services and not guarded:
        steps += services.stop_steps([services.SERVICE["luntu"], services.SERVICE["runner"]], remove_containers=False)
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

    if args.dry_run:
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
        return 0

    if not confirm_transfer(args.yes):
        return 1

    with project_lock(scope.project_dir / PROJECT_LOCK):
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
            for step in steps:
                compose.execute(step, indent="  ")

        hashes = transfer.backup_bundle(
            scope.project_dir, destination, prepare_services, types=selected,
            namespace_name=scope.namespace_name, executable=executable, launcherless=executable is None,
            compression_level=scope.settings.compression_level,
            skip_terminal_server=args.no_terminal_server, config_dir=scope.config_dir,
            skip_mcpo=skip_mcpo, skip_web_search=skip_web_search, images=images, mcpo_definition=mcpo_path,
            mcpo_registry=scope.settings.mcpo_npm_registry, system=scope.system_mode,
            on_progress=on_progress, client=client,
        )

        print("\n" + transfer.report("Export complete", ("Folder", destination),
                                     ("Deployment", scope.namespace), ("Contents", ", ".join(selected))),
              flush=True)
        print("\n" + transfer.file_hashes(hashes, created=True), flush=True)
        print("\nHandle the export folder securely\n  It contains the accounts' chats and data, and no secret of loaf. "
              "Restrict access and use an encrypted channel when transferring it.", flush=True)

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
                   download: bool, new_only: bool = False) -> tuple[str, ...]:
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
        execute_plan(compose, [stop], lock_path=None, dry_run=True)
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

    with project_lock(scope.project_dir / PROJECT_LOCK), models.scratch_folder() as folder:
        scratch = Path(folder)
        prepared = models.prepare(selected, scratch, download=download, step=step)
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
        actions.append(f"Move the export to {scope.project_dir / 'exports'} and make {scope.project_dir} the project")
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
            actions.append(f"Create {scope.config_dir / config.CONFIG_NAME} and the model list in effect")


    print("\nPlanned actions")
    for action in actions:
        print(f"  {action}")

    if adopt_backup and assets.system_deployment_installed():
        print("\n" + system_restore_hint(scope.project_dir))

    return 0


# Apply an import; it starts no service (RST-1, RST-6).
def import_command(args, scope: Scope, *, archive: transfer.Archive, components, adopted: Path | None) -> int:
    """Import the selected types. Saved model definitions are replayed by the next offline or online start."""
    with project_lock(scope.project_dir / PROJECT_LOCK):
        restored = transfer.restore(
            scope.project_dir, archive, components, namespace=scope.namespace, settings=scope.settings,
            configuration=(scope.layer_dirs[:-1], scope.config_dir, scope.namespace_name), delete=args.delete,
            system=scope.system_mode, sha256_hex=args.sha256,
        )

        if not scope.system_mode and not project_ready(scope.project_dir, scope.config_dir):
            # A project without settings gets the default ones, like after standalone setup.
            setup.prepare_configuration(scope.config_dir, scope.layer_dirs[:-1],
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
    model_set, section = models.local_entry(models_file, args.as_name, path)
    resumed = models_command(args, scope, compose, model_set, models_file, download=False, new_only=True)
    if args.dry_run:
        print(f"Add to {models.local_path(models_file)}:\n" + "".join(f"  {line}\n" for line in section.splitlines()), end="")
        return 0

    target = models.local_path(models_file)
    with project_lock(scope.project_dir / PROJECT_LOCK):
        models.add_entry(target, section, (model_set.chat or model_set.research)[0])
    print(f"Added [{section.splitlines()[0][1:-1]}] to {target}. " + resume_note(scope, resumed), flush=True)
    return 0


# Download one chat model by its current commit.
def model_download_command(args, scope: Scope, compose: Compose, source: str) -> int:
    require_online(scope.settings)
    model = models.hugging_face_model(source, args.as_name)
    resumed = models_command(args, scope, compose, models.ModelSet(chat=(model,)), None, download=True)
    if not args.dry_run:
        print(f"{model.ollama_name} is ready, from commit {model.revision} of {model.repository}. "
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

    with project_lock(scope.project_dir / PROJECT_LOCK):
        work = models.export_chat if choice.store == models.CHAT else models.export_research
        work(scope.project_dir, scope.namespace, choice.name, destination)
    print(f"Exported the {kind} {choice.name} to {destination}. Import it elsewhere with: "
          f"loaf model import {destination} --as {models.section_name(choice.name)}", flush=True)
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
        print(f"Mode        {'online' if scope.settings.online else 'offline'}", flush=True)
        print(f"Luntu       {insight.research_url(scope.settings.research_ui_port)}", flush=True)
        print(f"Open WebUI  {scope.settings.webui_url()}", flush=True)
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
    """List the deployment's secrets; with -v, print their values after confirmation. renew NAME makes a new one."""
    if operands:
        return renew_secret(args, scope, compose, operands[1])
    show_values = args.verbose >= 1
    if args.allow_secrets_printing and not show_values:
        raise config.ConfigError("--allow-secrets-printing needs -v to print secret values.")

    if show_values and not args.allow_secrets_printing:
        if not sys.stdin.isatty():
            print("Refusing to print secret values without --allow-secrets-printing.", file=sys.stderr)
            return 1
        print("Show server secrets? This prints secret values to the terminal. [y/N] ", end="", file=sys.stderr,
              flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            print("Secret values not printed; showing their names.", file=sys.stderr)
            show_values = False

    print(f"Deployment {scope.namespace} in {scope.project_dir}\n", flush=True)
    if not luntu.has_store(scope.project_dir, scope.namespace):
        print("Luntu has not started yet. Its first start creates the secrets: "
              + scope_command(scope, "run"), flush=True)
        return 0
    stored = luntu.open_store(scope.project_dir, scope.namespace).snapshot()["secrets"]
    rows = [("Secret", "Value", "Use"), ("Open WebUI administrator", "-", "Chosen at the first sign-up"),
            *((secret.id, stored[secret.id] if secret.id in stored else "-", f"{secret.name}. {secret.help}")
              for secret in used_secrets(scope.settings)
              if secret.id in stored or secret.id != accounts.FIRST_PASSWORD)]
    if not show_values:
        rows = [(label, use) for label, _, use in rows]
    widths = [max(map(len, column)) for column in zip(*rows)]
    for row in rows:
        print("  ".join(f"{cell:<{width}}" for cell, width in zip(row, widths)).rstrip(), flush=True)

    return 0


# Replace one secret and start the services that use it again.
def renew_secret(args, scope: Scope, compose: Compose, name: str) -> int:
    secret = luntu.SECRET.get(name)
    if secret is None or not secret.services:
        raise config.ConfigError("Secrets that can be renewed: "
                                 + ", ".join(entry.id for entry in luntu.SECRETS if entry.services) + ".")
    with project_lock(scope.project_dir / PROJECT_LOCK):
        require_luntu(scope)
        store = luntu.open_store(scope.project_dir, scope.namespace)
        store.set_secrets({name: secret.new()})
        store.write_files(luntu.SECRET_FILES)
        connect(compose, scope)
        running = running_services(compose)
        chosen = [service for service in services.expand(secret.services) if service in running]
        if services.LUNTU in chosen:
            # The Luntu profile is one group (web app, guard, gate, runner): recreate it together so the gate and
            # web app agree on a renewed signing or guard key.
            start_luntu(args, scope, compose, timeout=scope.settings.wait_timeout, recreate=True)
            chosen = [service for service in chosen if service not in (services.LUNTU, "runner")]
        if chosen:
            for step in service_plan(scope.settings, chosen, recreate=True, timeout=scope.settings.wait_timeout,
                                     cpu=serves_on_cpu(args, compose), exact=True):
                compose.execute(step)
    print(f"Renewed the {secret.name}.", flush=True)
    return 0


# --- Settings: loaf config (CTL-8) ---
# Every setting as text: the database's over those of the files.
def setting_texts(scope: Scope) -> dict[str, str]:
    return {**config.layer_texts(*scope.layer_dirs, system=scope.system_mode),
            **(luntu.stored_settings(scope.project_dir, scope.namespace) or {})}


# The database settings and their source while Luntu's containers run, else the local files.
def settings_source(scope: Scope, compose: Compose) -> tuple[dict[str, str] | None, list[str]]:
    try:
        running = luntu.in_guard() or "luntu" in running_services(compose)
    except (DockerQueryError, OSError):
        running = False
    if running:
        stored = luntu.stored_settings(scope.project_dir, scope.namespace)
        if stored is None:
            stored = luntu.open_store(scope.project_dir, scope.namespace).settings()
        return stored, [f"the Luntu settings database (volume {luntu.volume_name(scope.namespace)})"]
    return None, ["packaged defaults", *settings_files(scope.layer_dirs)]


# A short line naming the loaf version, Python and the installation channel.
def runtime_environment() -> str:
    installation = assets.installation()
    channel = ("Debian package" if installation == "Debian package"
               else "source checkout" if installation.startswith("source checkout")
               else "standalone" if installation.startswith(("standalone", "Python package")) else installation)
    return f"loaf {assets.release_version()} · Python {sys.version.split()[0]} · {channel}"


# Validate changes against the local files, before Luntu's first start creates the database.
def local_setting_changes(assignments: Mapping[str, str], scope: Scope, texts: Mapping[str, str]) -> dict[str, str]:
    known = {f"{section}.{key}" for section, keys in config.SECTIONS.items() for key in keys}
    errors = {}
    for name, value in assignments.items():
        if name not in known:
            errors[name] = "there is no such setting"
            continue
        section, _, key = name.rpartition(".")
        try:
            config.convert(section, key, value)
        except ValueError as exc:
            errors[name] = str(exc).rstrip(".")
    if errors:
        raise controls.SettingError(errors)
    changed = {name: value for name, value in assignments.items() if value != texts.get(name)}
    scope.load({**texts, **changed})
    return changed


# Write local settings into config.local.ini, keeping its comments and other lines.
def write_local_settings(scope: Scope, changes: Mapping[str, str]) -> Path:
    target = scope.config_dir / config.LOCAL_CONFIG_NAME
    current = target.read_text(encoding="utf-8-sig") if target.is_file() else setup.LOCAL_OVERRIDE_HEADER
    edits = {tuple(name.rsplit(".", 1)): value for name, value in changes.items()}
    pending = target.with_name(f"{target.name}.{os.getpid()}.new")
    try:
        pending.write_text(config.edit_text(current, edits), encoding="utf-8")
        pending.chmod((target.stat().st_mode & 0o777) if target.is_file() else 0o600)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)
    return target


# Print changes between two setting maps, then ask before a synchronization writes anything.
def sync_changes(action: str, changes: list[tuple[str, str | None, str]], destination: str, *, yes: bool,
                 dry_run: bool) -> bool:
    for name, before, after in changes:
        old = "(not set)" if before is None else before
        print(f"  {name}: {old} -> {after}", flush=True)
    if dry_run:
        print(f"Would write {len(changes)} change(s) to {destination}.")
        return False
    if not changes:
        print("No changes.")
        return False
    if not yes:
        if not sys.stdin.isatty():
            print("Error: Confirm in a terminal, or add --yes.", file=sys.stderr)
            return False
        try:
            answer = input(f"\nApply these changes to {destination}? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return False
    return True


def write_local_ui_config(path: Path, settings: Mapping[str, str]) -> None:
    sections: dict[str, list[str]] = {}
    for name, value in sorted(settings.items()):
        section, _, key = name.rpartition(".")
        if not config.in_database(name) or key not in config.SECTIONS.get(section, {}):
            continue
        sections.setdefault(section, []).append(f"{key} = {value}")
    lines = ["# Settings copied from Luntu's settings database by 'loaf config ui-2-cli'.", ""]
    for section in sorted(sections):
        lines += [f"[{section}]", *sections[section], ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f"{path.name}.{os.getpid()}.new")
    try:
        pending.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
        pending.chmod(0o600)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def config_sync(args, scope: Scope, compose: Compose, action: str, *, timeout: int) -> int:
    if action == "ui-2-cli":
        require_luntu(scope)
        stored = luntu.open_store(scope.project_dir, scope.namespace).settings()
        source = {name: value for name, value in stored.items()
                  if config.in_database(name) and name.rpartition(".")[0] in config.SECTIONS
                  and name.rpartition(".")[2] in config.SECTIONS[name.rpartition(".")[0]]}
        if not source:
            source = setting_texts(scope)
        local = config.layer_texts(*scope.layer_dirs, system=scope.system_mode, include_ui=False)
        changes = [(name, local.get(name), value) for name, value in sorted(source.items()) if local.get(name) != value]
        target = scope.config_dir / config.LOCAL_UI_CONFIG_NAME
        if not sync_changes(action, changes, str(target), yes=getattr(args, "yes", False), dry_run=args.dry_run):
            if not args.dry_run and not changes and not target.is_file():
                write_local_ui_config(target, source)
            return 1 if not args.dry_run and changes and not getattr(args, "yes", False) and not sys.stdin.isatty() else 0
        write_local_ui_config(target, source)
        print(f"Wrote {target}.")
        return 0

    require_luntu(scope)
    texts = luntu.open_store(scope.project_dir, scope.namespace).settings()
    local = config.layer_texts(*scope.layer_dirs, system=scope.system_mode, include_ui=False)
    # Changes are computed against the database, not against the UI-derived override layer.
    changes_map = {name: value for name, value in sorted(local.items()) if texts.get(name) != value}
    if changes_map:
        validated = controls.check_changes(changes_map, scope.load, texts)
    else:
        validated = {}
    changes = [(name, texts.get(name), value) for name, value in sorted(validated.items())]
    if not sync_changes(action, changes, "the Luntu settings database", yes=getattr(args, "yes", False),
                        dry_run=args.dry_run):
        return 0
    with project_lock(scope.project_dir / PROJECT_LOCK):
        luntu.save_settings(scope.project_dir, scope.namespace, validated)
        if args.save_only:
            print("Saved. 'loaf config apply' applies it to the running services.", flush=True)
            return 0
        apply_settings(args, scope, compose, timeout=timeout)
    print("The services use the saved settings.", flush=True)
    return 0


# Show a freshly generated password on the terminal without passing it through a logging call.
def show_generated_password(*lines: str) -> None:
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    try:
        sys.stdout.flush()
        os.write(sys.stdout.fileno(), payload)
    except (AttributeError, OSError, ValueError):
        os.write(1, payload)


# Show or change the settings from the database while Luntu runs, else from the local files; the source is always named.
def config_command(args, scope: Scope, compose: Compose, operands: Sequence[str], *, timeout: int) -> int:
    action, *assignments = operands or ("list",)
    stored, source = settings_source(scope, compose)
    texts = {**config.layer_texts(*scope.layer_dirs, system=scope.system_mode), **(stored or {})}
    print(runtime_environment(), flush=True)
    prefix = "Settings source: "
    print(prefix + source[0], flush=True)
    for entry in source[1:]:
        print(" " * len(prefix) + entry, flush=True)
    print(flush=True)
    if action == "list":
        for name, value in sorted(texts.items()):
            print(f"{name} = {value}".rstrip(), flush=True)
        return 0
    if action in ("ui-2-cli", "cli-2-ui"):
        return config_sync(args, scope, compose, action, timeout=timeout)

    assignment_map = dict(assignment.partition("=")[::2] for assignment in assignments)
    if stored is None and action == "set":
        changes = local_setting_changes(assignment_map, scope, texts)
        target = scope.config_dir / config.LOCAL_CONFIG_NAME
        if args.dry_run:
            for name, value in changes.items():
                print(f"Set {name} = {value}")
            print(f"Save in {target}.")
            return 0
        with project_lock(scope.project_dir / PROJECT_LOCK):
            write_local_settings(scope, changes)
        print(f"Saved {len(changes)} change(s) in {target}. Luntu's first start uses them.", flush=True)
        return 0

    changes = controls.check_changes(assignment_map, scope.load, texts)
    if args.dry_run:
        for name, value in changes.items():
            print(f"Set {name} = {value}")
        if not args.save_only:
            print("Bring the running services to the saved settings.")
        return 0
    with project_lock(scope.project_dir / PROJECT_LOCK):
        require_luntu(scope)
        luntu.save_settings(scope.project_dir, scope.namespace, changes)
        if args.save_only:
            print("Saved. 'loaf config apply' applies it to the running services.", flush=True)
            return 0
        apply_settings(args, scope, compose, timeout=timeout)
    print("The services use the saved settings.", flush=True)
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
    if changed or missing:
        chosen = [image for image in services.IMAGES if image in (*changed, *missing)]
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
        layer_dirs = (assets.config_dir(), config_dir)
    else:
        project_dir = options.project_dir
        config_dir = options.config_dir or project_dir / "config"
        layer_dirs = config.layers(assets.config_dir(), config_dir)
    return Scope(project_dir, config_dir, options.config_dir, layer_dirs, config.load(*layer_dirs, system=options.system),
                 config.namespace(options.namespace), options.namespace, options.system)


# Read the secrets and host facts that a start needs.
def connect(compose: Compose, scope: Scope) -> None:
    stored = luntu.open_store(scope.project_dir, scope.namespace).snapshot()
    compose.deployment = replace(guarded_deployment(scope), secrets=stored["secrets"], facts=stored["facts"])


# The folders and options that Luntu's command guard gets. The system layer lies below a project's own settings.
def guarded_deployment(scope: Scope) -> luntu.Deployment:
    system = next((folder for folder in scope.layer_dirs[1:-1] if folder.is_dir()), None)
    return luntu.Deployment(scope.project_dir, scope.config_dir, scope.namespace, deployment_arguments(scope), system,
                            (scope.project_dir / scope.settings.backup_dir).resolve())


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
                                "Change it after the first sign-in. 'loaf secrets -v' shows it until then.")
    return replace(scope, settings=result.settings)


# Ollama serves on the CPU when asked, with a CPU-only image, or after the last 'loaf run' of it had --cpu.
def serves_on_cpu(args, compose: Compose) -> bool:
    facts = compose.deployment.facts if compose.deployment else {}
    return args.cpu or compose.settings.ollama_mode == "cpu" or facts.get("cpu") == "true"


# Remember --cpu for Luntu, which starts Ollama again without an option; only 'loaf run' takes it back.
def record_cpu(args, scope: Scope, compose: Compose) -> None:
    wanted = str(args.cpu).lower()
    if not luntu.in_guard() and (args.cpu or args.mode == "run") and compose.deployment.facts.get("cpu", "false") != wanted:
        luntu.open_store(scope.project_dir, scope.namespace).set_facts({"cpu": wanted})
        compose.deployment = replace(compose.deployment, facts={**compose.deployment.facts, "cpu": wanted})


# The services that run now, by their name in services.py.
def running_services(compose: Compose) -> set[str]:
    step = Step(STOP_ALL.profiles, ("ps", "--status", "running", "--status", "restarting", "--format", "{{.Service}}"))
    output = docker_query(compose.command(step), compose.environment(compose.variables(step)), compose.project_dir)
    return {services.BY_NAME[name].id for name in output.split() if name in services.BY_NAME}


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
        steps.append(luntu.start_step((deployment.RUNNER_SERVICE,), wait_timeout=timeout, recreate=recreate))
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
                "See docs/launcher.md#serve-on-amd-gpus, or serve on CPU with --cpu.")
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


# The last names that an explicit `loaf run` used: online/offline, all, chat, insight or services.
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
    if not names:
        return
    value = " ".join(names)
    try:
        luntu.open_store(scope.project_dir, scope.namespace).set_facts({"last_run": value})
    except Exception:
        return
    if compose.deployment is not None:
        compose.deployment = replace(compose.deployment, facts={**compose.deployment.facts, "last_run": value})


# loaf run and loaf restart: the mode switch, Luntu, or the named services after Luntu.
def start_command(args, scope: Scope, compose: Compose, names: Sequence[str], *, timeout: int) -> int:
    recreate = args.mode == "restart"
    explicit = bool(names)
    if args.mode == "run" and not names and not args.dry_run:
        names = last_run_names(scope)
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
                                             cpu=serves_on_cpu(args, compose))], lock_path=None, dry_run=True)
        if others:
            print_notes(serving_notes(scope.settings, args.mode))
        return 0

    with project_lock(scope.project_dir / PROJECT_LOCK):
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

    if args.mode == "run" and explicit and not args.dry_run:
        remember_run(scope, compose, names)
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
def build_command(args, scope: Scope, compose: Compose, names: Sequence[str]) -> int:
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
              "it with the [terminal_server] APT settings.", flush=True)
    prepare_locks(scope, compose, chosen)
    execute_plan(compose, [services.build_step(chosen, pull=args.mode == "upgrade", no_cache=args.no_cache)],
                 lock_path=scope.project_dir / PROJECT_LOCK, dry_run=args.dry_run)
    if not args.dry_run:
        print("Local images are ready. Services that run keep the old ones until they start again.", flush=True)
    return 0


# loaf stop: every service with Luntu, or the named ones.
def stop_command(args, scope: Scope, compose: Compose, names: Sequence[str], *, remove_containers: bool) -> int:
    if names:
        steps = services.stop_steps([services.SERVICE[name] for name in services.expand(names)],
                                    remove_containers=remove_containers)
    else:
        steps = plan("stop", remove_containers=remove_containers)
    execute_plan(compose, steps, lock_path=scope.project_dir / PROJECT_LOCK, dry_run=args.dry_run)
    if not args.dry_run:
        print((f"{', '.join(services.SERVICE[name].name for name in services.expand(names))}: stopped"
               if names else "Every service is stopped") + (" and the containers removed." if remove_containers else "."),
              flush=True)
    return 0


# --- Luntu's accounts: loaf research ui-account ---
# Create an account, give it a new password or remove it, for a host user who cannot sign in (RUI-3).
def research_ui_account(args, scope: Scope, name: str) -> int:
    require_luntu(scope)
    store = luntu.open_store(scope.project_dir, scope.namespace)
    existing = store.accounts()
    account = next((entry for entry in existing if entry["name"] == accounts.check_name(name)), None)
    if args.remove:
        if account is None:
            raise accounts.AccountError(f"Luntu has no account {name}.")
        accounts.check_change(None, account, {}, existing, delete=True)
        print(f"Delete the Luntu account {name} with its trainings, datasets and checkpoints. Models that it published to "
              "chat stay.", flush=True)
        if not confirm_transfer(args.yes):
            return 1
        store.remove_account(account["id"])
        print(f"Deleted {name}. Luntu deletes the files as soon as it runs.", flush=True)
        return 0
    password = accounts.new_password()
    if account is None:
        role = dict((entry[0], entry[1]) for entry in accounts.ROLES)[accounts.HOST_ROLE]
        store.add_account(name, accounts.hash_password(password), list(role))
    else:
        store.change_account(account["id"], {"hash": accounts.hash_password(password), "blocked": False})
        if account["id"] == accounts.FIRST_ACCOUNT:
            store.set_secrets({accounts.FIRST_PASSWORD: password})
    show_generated_password(f"{'Replaced the password of' if account else 'Created'} the Luntu account {name}.",
                            f"Password: {password}",
                            "Hand it over on a trusted channel. Permissions are set in Luntu's account panel.")
    return 0


# --- Research export: loaf research export, and the export part of list ---
# The options that research export and research measure accept, by the name of their argparse destination.
TRAINING_OPTION_NAMES = {"export": {"as_name", "quantization", "template"},
                         "measure": {"dataset", "dataset_type", "limit"}}
OPTION_FLAGS = {"as_name": "--as", "dataset_type": "--type"}


# Refuse the options of the other research commands, and a missing --as or --dataset.
def check_training_options(parser, args, command: str | None) -> None:
    allowed = TRAINING_OPTION_NAMES.get(command, set())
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
    with project_lock(scope.project_dir / PROJECT_LOCK):
        measurement = training.measure_export(
            scope.project_dir, scope.namespace, scope.settings, scope.layer_dirs, export, args.dataset, options,
            running_ollama(compose), dry_run=False, verbose=args.verbose)
    if measurement:
        print(f"Measured {export} on {args.dataset}: score {measurement['score']:.4f} "
              f"({measurement['samples']} samples, {measurement['folder']}). Compare it with the checkpoint's "
              "evaluation, which loaf research list shows beside it, before the administrator grants access.", flush=True)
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
    with project_lock(project / PROJECT_LOCK):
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
    with project_lock(scope.project_dir / PROJECT_LOCK):
        kept = training.keep_version(scope.project_dir, scope.namespace, name, version, running_ollama(compose),
                                     verbose=args.verbose)
    print(f"Kept {kept}. Later exports leave it alone; remove it with: " + scope_command(scope, "model", "rm", kept),
          flush=True)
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
        with project_lock(project / PROJECT_LOCK):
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
    with project_lock(project / PROJECT_LOCK):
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
        with project_lock(project / PROJECT_LOCK):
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
    with project_lock(project / PROJECT_LOCK):
        training.rename_chat(project, namespace, source, target, running_ollama(compose), verbose=args.verbose)
    print(f"Renamed {source} to {target}. Open WebUI lists the new name; chats that used the old one need a new selection.",
          flush=True)
    return 0


# Parse arguments, validate the workflow and dispatch to a command (GEN-2).
def main(argv: Sequence[str] | None = None, *, verify_code: str | None = None) -> int:
    # Only full option names: a prefix such as --all must not select --allow-root.
    parser = ArgumentParser(prog="loaf", usage=CLI_USAGE, add_help=False, allow_abbrev=False)
    parser.add_argument("mode", nargs="?")
    parser.add_argument("arguments", nargs="*")
    add_options(parser)
    args = parser.parse_intermixed_args(argv)
    requested_mode = args.mode
    if args.mode in TRANSFER_ALIASES:
        args.mode = TRANSFER_ALIASES[args.mode]

    # Package builds use a source checkout. Restore can explicitly adopt the current directory.
    system_mode = args.system or (
        assets.debian_package() and args.mode != "package" and args.project_dir is None
        and args.config_dir is None and not args.with_project
    )
    if verify_code:
        from . import signing

        signature_project = (args.project_dir or default_project(args.mode)).resolve()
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

    # What run, restart, stop, build and upgrade name; nothing selects the command's default.
    names: tuple[str, ...] = ()
    config_operands: list[str] = []
    secret_operands: list[str] = []
    integration = None
    docker_command = None
    docker_types = ()
    completion_command = None
    research_command = None
    model_command = None
    model_operands: list[str] = []
    research_operand = None
    research_operands: list[str] = []
    targets = ()
    components = None
    setup_selection = None
    inspect_path = None

    # Resolve a part selection and turn validation errors into parser errors.
    def selection(words, parts, label, aliases=()):
        try:
            return Selection(words, parts, label=label, aliases=aliases)
        except ValueError as exc:
            parser.error(str(exc))

    if args.mode in INSTALL_MODES:
        for word in args.arguments:
            if word.lstrip("+-") in NO_KEY_PARTS:
                parser.error(f"setup part {word.lstrip('+-')} is gone: the first 'loaf run' creates every secret, and "
                             "'loaf secrets renew NAME' replaces one.")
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
        names = tuple(dict.fromkeys(args.arguments))
        if set(names) & set(SERVING):
            if args.mode != "run":
                parser.error(f"{args.mode} takes services, not a mode. Use 'loaf {args.mode} chat', or switch the mode with "
                             "'loaf run online' or 'loaf run offline'.")
            if len(names) > 1:
                parser.error(f"run takes either online or offline, or services: {', '.join(services.NAMES)}.")
        elif unknown := [name for name in names if name not in services.NAMES]:
            parser.error(f"{args.mode} knows no service {unknown[0]}. Choose from {', '.join(services.NAMES)}.")
    elif args.mode in ("build", "upgrade") and args.arguments:
        names = tuple(dict.fromkeys(args.arguments))
        if unknown := [name for name in names if name not in services.IMAGE]:
            parser.error(f"{args.mode} knows no image {unknown[0]}. Choose from {', '.join(services.IMAGE)}.")
    elif args.mode == "config" and args.arguments:
        config_operands = args.arguments
        action, *assignments = config_operands
        if action not in CONFIG_HELP:
            parser.error(f"invalid config command. Use {', '.join(CONFIG_HELP)}.")
        if not args.help and (action == "set") != bool(assignments):
            parser.error(f"config {action} takes {CONFIG_OPERANDS[action] or 'no arguments'}. "
                         f"See 'loaf config {action} --help'.")
        if wrong := [assignment for assignment in assignments if "=" not in assignment]:
            parser.error(f"{wrong[0]}: expected SETTING=VALUE, such as ollama.context_length=8192.")
    elif args.mode == "secrets" and args.arguments:
        secret_operands = args.arguments
        if len(secret_operands) != 2 or secret_operands[0] != "renew":
            parser.error("secrets takes no arguments, or renew NAME. See 'loaf secrets --help'.")
    elif args.mode == "research" and args.arguments:
        research_command, *research_operands = args.arguments
        if research_command not in RESEARCH_HELP:
            parser.error(f"invalid research command. Use {', '.join(RESEARCH_HELP)}.")
        words = RESEARCH_OPERANDS[research_command].split()
        required = [word for word in words if not word.startswith("[")]
        if not args.help and not len(required) <= len(research_operands) <= len(words):
            parser.error(f"research {research_command} takes "
                         + (RESEARCH_OPERANDS[research_command] or "no arguments")
                         + f". See 'loaf research {research_command} --help'.")
        research_operand = research_operands[0] if research_operands else None
    elif args.mode == "package":
        if args.reset_version_counter:
            if args.arguments or args.full_licenses or args.default_config_dir is not None:
                parser.error("Use --reset-version-counter without package targets or build options.")
        else:
            targets = selection(args.arguments, PACKAGE_TARGETS, "package target").resolve(PACKAGE_TARGETS)
            if not targets:
                parser.error("No package targets selected.")
    elif args.mode == "model" and args.arguments:
        model_command, *model_operands = args.arguments
        if model_command not in MODEL_HELP:
            parser.error(f"invalid model command. Use {', '.join(MODEL_HELP)}.")
        if not args.help and len(model_operands) != len(MODEL_OPERANDS[model_command].split()):
            parser.error(f"model {model_command} takes {MODEL_OPERANDS[model_command]}. "
                         f"See 'loaf model {model_command} --help'.")
    elif args.mode == "download":
        download_selection = selection(args.arguments, DOWNLOAD_PARTS, "download part")
        if "models" not in download_selection.resolve(DOWNLOAD_PARTS) and args.models_file is not None:
            parser.error("--models-file requires the models part of download.")
    elif args.mode == "inspect":
        if len(args.arguments) > 1 or (not args.help and len(args.arguments) != 1):
            parser.error("inspect takes PATH. See 'loaf inspect --help'.")
        inspect_path = Path(args.arguments[0]) if args.arguments else None
    elif components is None and args.arguments and args.mode not in INSTALL_MODES and docs_name is None:
        if args.arguments[0] in INTEGRATION_HELP:
            parser.error("Use the integration name with loaf integration.")
        parser.error(f"Unexpected arguments for {args.mode}. See 'loaf {args.mode} --help'.")

    if args.help:
        show_help(requested_mode if requested_mode in TRANSFER_ALIASES else args.mode,
                  integration or docker_command or completion_command or research_command
                  or model_command or (config_operands[0] if config_operands else None))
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
    if args.mode == "docker" and docker_command is None:
        parser.error("docker requires a command: ps or rm.")
    if args.mode == "completion" and completion_command is None:
        parser.error("completion requires a command: install, remove or print.")
    if args.mode == "research" and research_command is None:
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
    if args.save_only and config_operands[:1] not in (["set"], ["cli-2-ui"]):
        parser.error("--save-only is only supported by config set and config cli-2-ui.")
    if args.no_cache and args.mode not in ("build", "upgrade"):
        parser.error("--no-cache is only supported by build and upgrade.")
    if args.mode == "secrets" and args.dry_run:
        parser.error("secrets has no preview. Omit --dry-run.")
    if args.yes and args.mode not in TRANSFER_MODES and model_command != "rm" and not args.remove \
            and config_operands[:1] not in (["ui-2-cli"], ["cli-2-ui"]):
        parser.error("--yes is only supported by export, import, model rm, research ui-account --remove, config ui-2-cli "
                     "and config cli-2-ui.")

    if args.remove and research_command != "ui-account":
        parser.error("--remove is only supported by research ui-account.")
    if research_command == "ui-account" and args.dry_run:
        parser.error("research ui-account changes only Luntu's accounts. Omit --dry-run.")
    if args.mode == "research" and args.dry_run and research_command not in (*training.COMMANDS, "api"):
        parser.error(f"research {research_command} has no preview. Omit --dry-run.")
    if (args.account is not None or args.api_files or args.api_fields) and not (
            args.mode == "research" and research_command == "api"):
        parser.error("--account, --file and --field are only supported by research api.")
    if args.mode == "research":
        check_training_options(parser, args, research_command)

    if docker_command == "rm" and not docker_types:
        parser.error("docker rm requires one or more types: all, containers, images, volumes or networks.")
    if docker_command == "ps" and args.dry_run:
        parser.error("docker ps changes nothing. Omit --dry-run.")
    if args.force and docker_command != "rm" and not (args.mode == "clean" and args.full) \
            and args.mode not in INSTALL_MODES:
        parser.error("--force is only supported by setup, docker rm and clean --full.")

    editor_integration = integration in ("continue", "kilo")
    named = (transfer.expand_types(components, mcpo_available=True, insight_available=True,
                                   training_available=True,
                                   defaults=transfer.TYPES)
             if components is not None and args.arguments else ())

    # Named types decide this option before any export is searched; the defaults are checked later.
    if args.mode == "import" and named and "models" not in named and args.delete:
        parser.error("--delete applies to the models type of import.")
    if args.remove_containers is not None and args.mode != "stop":
        parser.error("--no-remove-containers is only supported by stop.")
    remove_containers = args.remove_containers is not False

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

    if args.delete and args.mode != "import":
        parser.error("--delete is only supported by import, for the models type.")
    if args.cpu and args.mode not in ("run", "restart", "status", "test") and integration != "systemd":
        parser.error("--cpu is only supported by run, restart, status, test and integration systemd.")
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

    if args.models_file is not None and args.mode not in ("download", "model") and not editor_integration:
        parser.error("--models-file is supported by download, model, integration continue and integration kilo.")
    if args.backup_dir is not None and args.mode not in TRANSFER_MODES:
        parser.error("--backup-dir is only supported by export and import.")
    if args.attach and args.mode not in COMPOSE_COMMANDS:
        parser.error("--attach is available for Compose commands.")

    if args.with_project:
        if args.mode != "import":
            parser.error("--with-project is only supported by import.")
        if args.system or args.project_dir is not None:
            parser.error("--with-project selects the current directory. Omit --system and --project-dir.")
        args.project_dir = Path.cwd()

    if args.system and (args.project_dir is not None or args.config_dir is not None):
        parser.error("--system selects the installed deployment. Omit --project-dir and --config-dir.")
    unexpected = any(value is not None for value in (
        args.config_dir, args.namespace_name, args.models_file, args.backup_dir, args.archive,
        args.to, args.wait_timeout,
    ))

    if args.mode in PROJECTLESS_COMMANDS:
        return projectless_command(args, parser, completion_command=completion_command, docs_name=docs_name,
                                   inspect_path=inspect_path, unexpected=unexpected)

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
        tests_project = assets.SYSTEM_TEST_SOURCE if system_mode else (args.project_dir or default_project()).resolve()
        tests_dir = tests_project / TESTS_DIR
        if not tests_dir.is_dir():
            parser.error(f"No tests directory at {tests_dir}. "
                         + project_hint())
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
                     + ("docs" if system_mode else "config") + " --force")

    adopt_backup = False
    if system_mode:
        project_dir = assets.system_directories()[1]
        if not project_dir.is_dir():
            print(f"Error: The system deployment directory {project_dir} is missing. "
                  "Install the Debian package, or omit --system.", file=sys.stderr)
            return 1
    else:
        project_dir = (args.project_dir or default_project(args.mode)).resolve()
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
                and docker_command != "ps":
            print(f"Error: {project_dir} belongs to UID {owner}. Run loaf as that user, a member of the docker group, "
                  "or add --allow-root to let root create files there that the user cannot change.", file=sys.stderr)
            return 1

    if args.mode in ("package", "clean"):
        return package_or_clean_command(args, parser, project_dir=project_dir, system_mode=system_mode,
                                        targets=targets, unexpected=unexpected)

    # Every installation uses its own deployment files; the project holds settings and data.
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
    if args.archive is not None and args.mode != "import" and not (args.verify or standalone_setup):
        parser.error("--archive is for standalone setup, import or export --verify.")

    archive = None
    try:
        layer_dirs = layer_dirs or config.layers(defaults_dir, config_dir)
        settings = config.load(*layer_dirs, system=system_mode)
        namespace_name = settings.namespace_name if args.namespace_name is None else args.namespace_name
        namespace = config.namespace(namespace_name)
        # Once Luntu has started, its database decides; the files only supply what it does not hold (CFG-1).
        if stored := luntu.stored_settings(project_dir, namespace):
            settings = config.load(*layer_dirs, system=system_mode, stored=stored)
        if args.mode == "import" or args.verify or standalone_setup:
            # An explicit archive, else the backup folder this runs in or from, else the newest backup.
            selection = args.archive if args.archive is None or transfer.stream_source(args.archive) \
                else args.archive.resolve()
            if standalone_setup and selection is not None and transfer.stream_source(selection):
                parser.error("Setup reads an export more than once. Save the piped archive to a file first.")
            if selection is None and args.backup_dir is None:
                selection = project_dir if adopt_backup else transfer.find_bundle(Path.cwd(), None)
            if selection is None and (args.mode == "import" or args.verify):
                backup_dir = (args.backup_dir or project_dir / settings.backup_dir).resolve()
                selection = transfer.latest_backup(backup_dir, namespace=namespace)
                if selection is None:
                    others = sorted(path for path in backup_dir.iterdir() if transfer.is_bundle(path)) \
                        if backup_dir.is_dir() else []
                    hint = (f"It holds exports of other namespaces. Select one with --archive, for example "
                            f"--archive {display_command([str(others[-1])])}." if others
                            else "Use --backup-dir or --archive.")
                    raise transfer.TransferError(f"No export found in {backup_dir}. {hint}")
            if selection is not None:
                archive = transfer.open_archive(selection, minimum=settings.archive_version_min,
                                                verify_launcher=not args.dry_run)
                if args.namespace_name is None or args.namespace_name == archive.namespace_name:
                    namespace_name = archive.namespace_name
                    namespace = config.namespace(namespace_name)

        selected = ()
        groups = ()
        # Default export contents follow the [transfer] defaults and the services enabled in the loaded settings.
        if args.mode == "export" and not args.verify:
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
                                             training_available=training.enabled(settings),
                                             insight_available=insight_available,
                                             defaults=defaults)
            if args.no_terminal_server and "terminals" in selected:
                parser.error("--no-terminal-server leaves out the terminals type. Omit one of them.")
            if args.no_mcpo and "tools" in selected:
                parser.error("--no-mcpo leaves out the tools type. Omit one of them.")
        elif args.mode == "import":
            # Import always has an archive by now: a missing export ended above, also in dry runs.
            selected = transfer.requested_types(archive, components)
        if archive is not None and args.namespace_name is not None and args.namespace_name != archive.namespace_name:
            if not (args.mode == "import" and set(selected) <= set(transfer.PORTABLE_TYPES)):
                raise transfer.TransferError(
                    f"The export is of namespace {config.namespace(archive.namespace_name)}. Select the matching "
                    f"--namespace, or import only {', '.join(transfer.PORTABLE_TYPES)} into another namespace.")
        if archive is not None and args.mode == "import" and args.namespace_name is None \
                and archive.namespace_name != settings.namespace_name \
                and "config" not in selected and not set(selected) <= set(transfer.PORTABLE_TYPES):
            # Without --namespace, volumes of a deployment must not land in the archive's namespace by surprise. The
            # config type brings the archive's namespace into the project's settings, so it adopts it on purpose.
            raise transfer.TransferError(
                f"The export is of namespace {config.namespace(archive.namespace_name)}, but this project's namespace is "
                f"{config.namespace(settings.namespace_name)}. Select the matching --namespace or project, or import only "
                f"{', '.join(transfer.PORTABLE_TYPES)}.")
    except (OSError, transfer.TransferError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except config.ConfigError as exc:
        parser.error(str(exc))
    except ValueError as exc:
        parser.error(f"--namespace: {exc}.")

    if args.delete and not (args.mode == "import" and "models" in selected):
        parser.error("--delete applies to the models type of import.")
    download_parts = ()
    if args.mode == "download":
        defaults = ("models", *(("mcpo",) if settings.mcpo_enabled else ()))
        download_parts = download_selection.resolve(defaults)
        if not download_parts:
            parser.error("No enabled download parts selected.")
        if "mcpo" in download_parts and not settings.mcpo_enabled:
            parser.error("The mcpo download part requires the MCP tools. Switch them on in Luntu under Configuration, General.")

    if args.wait_timeout is not None and args.mode not in ("run", "restart", "config"):
        parser.error("--wait-timeout is only supported by commands that start services.")

    if args.with_apt_repos and not settings.terminal_server_enabled:
        parser.error("--with-apt-repos applies to the terminal image, which builds only with the terminal server switched on.")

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
            # OUT-4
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
        jobs = env.get("LOAF_TEST_JOBS")
        if jobs is not None:
            try:
                jobs = config.positive_int(jobs)
            except ValueError as exc:
                parser.error(f"LOAF_TEST_JOBS: {exc}")
        else:
            jobs = settings.jobs
        env["LOAF_TEST_JOBS"] = str(jobs)
        for flag in config.TEST_FLAGS:
            env.setdefault(flag.upper(), "1" if getattr(settings, flag) else "0")
        # The GPU model workflow serves on the configured GPU runtime; exported variables take precedence.
        for variable, value in (("GPU_BACKEND", settings.gpu_backend), ("GPU_PLATFORM", settings.gpu_platform),
                                ("ROCDXG_DIR", str(settings.rocdxg_dir))):
            env.setdefault(variable, value)
        if args.cpu:
            env.update(RUN_DOCKER_TESTS="1", RUN_CPU_TESTS="1", RUN_GPU_TESTS="0")
        try:
            # Tests never read the caller's terminal: a confirmation prompt would wait unseen behind captured output.
            return subprocess.run(command, cwd=tests_project, stdin=subprocess.DEVNULL,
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
        print(integrations.reverse_proxy_config(integration, [(None, settings.webui_url(numeric_loopback=True), 443), *dashboards], notes),
              end="")
        return 0

    # Only the model and volume types stop and inspect Compose services.
    compose_types = {"models", *transfer.SERVICE_TYPES}
    if not (editor_integration or args.verify or (args.mode == "export" and not compose_types & set(selected))
            or args.mode in (*INSTALL_MODES, "import") or system_mode or project_ready(project_dir, config_dir)):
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
    override_dir = config_dir if args.config_dir is not None else None
    scope = Scope(project_dir, config_dir, override_dir, tuple(layer_dirs), settings, namespace, namespace_name,
                  system_mode)
    lock_path = project_dir / PROJECT_LOCK
    steps = []
    # Dispatch the remaining modes; every earlier check only validated the inputs.
    try:
        if integration == "systemd":
            if sys.platform != "linux":
                parser.error("integration systemd requires Linux.")
            launcher = project_command(project_dir, override_dir, namespace_name, system=system_mode)
            print(integrations.systemd_unit(project_dir, launcher, 0 if system_mode else os.getuid(), cpu=args.cpu),
                  end="")
            return 0

        model_set = models.ModelSet()
        models_file = None
        if editor_integration or "models" in download_parts:
            models_file = select_models_file(layer_dirs, args.models_file, settings.models_file)
            model_set = models.read(models_file)
        if editor_integration:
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

    if args.mode == "import" and not args.verify:
        # Refuse what Docker's state already forbids, then show what the import changes and ask, before it creates
        # or moves anything.
        try:
            if not args.dry_run:
                transfer.check_import(project_dir, archive, components, namespace=namespace)
            print(transfer.import_review(
                project_dir, namespace, archive, selected, config_dir=config_dir), flush=True)
            if missing := transfer.missing_core_images(project_dir, namespace, archive, selected):
                print(f"\nWarning: neither the archive nor this host has {', '.join(missing)}. The deployment cannot "
                      "serve before you build them with loaf build or import an export that holds them.", flush=True)
        except (OSError, transfer.TransferError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if not args.dry_run and not confirm_transfer(args.yes):
            return 1

    if args.mode in (*INSTALL_MODES, "import") and not args.dry_run and not system_mode:
        # Setup and import create a missing project directory, but only once every check has passed.
        project_dir.mkdir(parents=True, exist_ok=True)
    # The backup folder that setup or import makes the project, at its location after the move.
    adopted = None
    try:
        if adopt_backup:
            # The first change: everything above only read and validated.
            if args.dry_run:
                if args.mode in INSTALL_MODES:
                    print(f"Move the export to {project_dir / 'exports'} and make {project_dir} the project.")
                    if assets.system_deployment_installed():
                        print(system_restore_hint(project_dir))
            else:
                try:
                    with project_lock(lock_path):
                        moved = transfer.adopt_bundle(project_dir, keep_launcher=not assets.system_deployment_installed())
                except OSError as exc:
                    raise transfer.TransferError(
                        f"Cannot make the export folder {project_dir} the project: {exc}. Copy the folder to a "
                        "writable location, or run its loaf from the project directory.") from exc
                print(f"Moved the export to {moved}. {project_dir} is the project now.", file=sys.stderr, flush=True)
                adopted = moved
                if archive is not None and archive.path.parent == project_dir:
                    archive = transfer.open_archive(moved, minimum=settings.archive_version_min, verify_launcher=False)
        # Setup and restore handle their own locking and run outside the shared plan.
        if args.mode in INSTALL_MODES:
            named = {name for add, name in setup_selection.operations if add and name != "all"}
            return setup_command(args, scope, setup_parts, named=named, archive=archive, adopted=adopted,
                                 standalone=standalone_setup)

        compose = Compose(project_dir, files=serving_files(settings, args.cpu), namespace=namespace, settings=settings,
                          verbose=args.verbose, build_apt_sources=args.with_apt_repos, log_name=args.mode)
        if args.mode == "secrets":
            return secrets_command(args, scope, compose, secret_operands)
        if args.mode == "config":
            return config_command(args, scope, compose, config_operands, timeout=timeout)
        if args.mode in ("run", "restart"):
            return start_command(args, scope, compose, names, timeout=timeout)
        if args.mode == "stop":
            return stop_command(args, scope, compose, names, remove_containers=remove_containers)
        if args.mode in ("build", "upgrade"):
            return build_command(args, scope, compose, names)
        if args.mode == "research" and research_command in training.COMMANDS:
            return training_command(args, scope, compose, research_command, research_operands)
        if args.mode == "research" and research_command == "ui-account":
            return research_ui_account(args, scope, research_operand)
        if args.mode == "research" and research_command == "api":
            return research_api(args, scope, research_operands)
        if args.mode == "research" and research_command == "keep":
            return keep_command(args, scope, compose, *research_operands)
        if args.mode == "research" and research_command == "list":
            return research_list(args, scope, compose)

        if args.mode in TRANSFER_MODES:
            if args.verify:
                if args.dry_run:
                    print(transfer.report("Verification preview", ("Archive", archive.location),
                                          ("Checks", "Member hashes, contents and image platforms")))
                else:
                    transfer.verify_backup(archive, namespace, sha256_hex=args.sha256)
                return 0
            if args.mode == "export":
                return export_command(args, scope, compose=compose, selected=selected, steps=steps,
                                      mcpo_path=mcpo_path, groups=groups)
            if args.dry_run:
                return import_preview(args, scope, archive=archive, selected=selected, adopt_backup=adopt_backup)
            return import_command(args, scope, archive=archive, components=components, adopted=adopted)

        if args.mode == "model":
            models_file = select_models_file(layer_dirs, args.models_file, settings.models_file)
            if model_command == "import":
                return model_import_command(args, scope, compose, models_file, model_operands[0])
            if model_command == "download":
                return model_download_command(args, scope, compose, model_operands[0])
            if model_command == "rename":
                return model_rename_command(args, scope, compose, *model_operands)
            if model_command == "rm":
                return model_remove_command(args, scope, compose, models_file, model_operands[0])
            return model_export_command(args, scope, models_file, model_operands[0])

        if args.mode == "status":
            return status_command(args, scope, compose=compose, steps=steps)
        # What remains is download.
        require_online(settings)
        if "models" in download_parts:
            models_command(args, scope, compose, model_set, models_file, download=True)
        if "mcpo" in download_parts:
            prepare_tools(scope, compose, online=True, dry_run=args.dry_run)
        if not args.dry_run:
            print("Downloads complete. Next: " + scope_command(scope, "run"), flush=True)
    except subprocess.CalledProcessError as exc:
        return command_failure(exc)
    except (OSError, config.ConfigError, AlreadyRunningError, setup.SetupError, transfer.TransferError,
            DockerQueryError, acceleration.AccelerationError, models.ModelError, training.TrainingError, luntu.LuntuError,
            store.StoreError, accounts.AccountError, tarfile.TarError, EOFError, zlib.error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Conventional 128 + SIGINT; the lock context releases even on interruption.
        print("Interrupted.", file=sys.stderr)
        return 130

    return 0


