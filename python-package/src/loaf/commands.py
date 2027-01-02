"""Typed commands of Luntu's control center (CTL-3, CTL-5..CTL-9, CTL-12).

Browser requests name a type and its fields; they never name a Docker command or a path. This module validates the
fields against the deployment's own tables (services, images, volumes, secrets, settings and models), previews what the
command will do, and runs only fixed argv or the existing loaf planners. Each command returns the preview shape of
`web/src/lib/system.ts`; guard.py adds the activity row, permissions and queue.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import threading
from types import SimpleNamespace
from typing import Any, Callable, Mapping, Sequence

from . import assets, backups, cli, config, controls, deployment, interrupts, luntu, models, pins, resources, runtimes, services, snapshots, store as storage, system, training, transfer
from .engine import Engine


class CommandError(ValueError):
    """A command is refused before it changes anything; the message is for the person who asked."""


class UnknownCommandError(LookupError):
    """The request names no command type of this deployment."""


# `OWNER/REPO:QUANTIZATION`, the shape of a chat model download from Hugging Face.
MODEL_DOWNLOAD = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}:[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
)


@dataclass(frozen=True)
class Command:
    type: str
    permission: str
    validate: Callable[[Mapping, object], dict]
    preview: Callable[[dict, object], dict]
    run: Callable[[dict, "Runtime", "Reporter"], None]


class Runtime:
    """Everything a command needs: the deployment arguments, its settings database and the Docker questions."""

    def __init__(self, arguments: Sequence[str], store: storage.Store, engine: Engine, *, view_factory=None,
                 compose_factory=None, lock: threading.RLock | None = None):
        self.arguments = tuple(arguments)
        self.store = store
        self.engine = engine
        self.lock = lock or threading.RLock()
        self._view_factory = view_factory
        self._compose_factory = compose_factory
        self._building: set[str] = set()
        self._building_lock = threading.Lock()
        # What Luntu is told while a backup saves or replaces the volumes that it uses.
        self.pause = backups.Pause()
        # What runs after the activity entry of a command is final: the guard's own stop, which ends this process.
        self.after: list[Callable[[], None]] = []

    # The options select the deployment; the settings database overrides its files.
    def scope(self):
        try:
            scope = cli.deployment_scope(list(self.arguments))
        except SystemExit as exc:
            raise RuntimeError("The guard arguments do not select a deployment.") from exc
        with self.lock:
            stored = self.store.settings()
        return cli.Scope(scope.project_dir, scope.config_dir, scope.override_dir, scope.layer_dirs,
                         scope.load(stored), scope.namespace, scope.namespace_name, scope.system_mode)

    def view(self):
        if self._view_factory is not None:
            return self._view_factory(self)
        return system.View(self.scope(), self.store, self.engine)

    # The Compose context of a command, without secrets until the planner connects it.
    def compose(self, scope=None):
        scope = scope or self.scope()
        if self._compose_factory is not None:
            return self._compose_factory(self, scope)
        return cli.Compose(scope.project_dir, files=cli.serving_files(scope.settings, False),
                           namespace=scope.namespace, settings=scope.settings, verbose=0, log_name="guard")

    # The loaf helpers open the database themselves when LOAF_STORE names it; make that point at this store.
    @contextmanager
    def guard_environment(self):
        previous = os.environ.get(storage.ENVIRONMENT)
        try:
            path = self.store.path()
        except (AttributeError, OSError, ValueError):
            path = ""
        if path:
            os.environ[storage.ENVIRONMENT] = path
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop(storage.ENVIRONMENT, None)
            else:
                os.environ[storage.ENVIRONMENT] = previous

    def run_after(self) -> None:
        actions, self.after = self.after, []
        for action in actions:
            action()

    def building(self) -> set[str]:
        with self._building_lock:
            return set(self._building)

    @contextmanager
    def building_images(self, identifiers: Sequence[str]):
        with self._building_lock:
            self._building.update(identifiers)
        try:
            yield
        finally:
            with self._building_lock:
                self._building.difference_update(identifiers)


class Reporter:
    """What one command reports while it runs: the Docker commands it became, output and progress."""

    def __init__(self, on_progress: Callable[[str], None] | None = None):
        self.docker: list[str] = []
        self.lines: list[str] = []
        self.progress: str | None = None
        self._on_progress = on_progress

    def add_docker(self, text: str) -> None:
        if text and text not in self.docker:
            self.docker.append(text)

    def set_progress(self, text: str) -> None:
        self.progress = text
        if self._on_progress is not None:
            self._on_progress(text)

    def log(self, text: str) -> None:
        if text:
            self.lines.append(text)

    def docker_run(self, arguments: Sequence[str], *, cwd=None, input_text: str | None = None):
        """Run one fixed Docker command, recording it in the activity log."""
        argv = [str(part) for part in arguments]
        self.add_docker(cli.display_command(argv))
        result = subprocess.run(argv, cwd=cwd, input=input_text, capture_output=True, text=True, check=False)
        output = (result.stdout or "") + (result.stderr or "")
        if output.strip():
            self.lines.append(output.rstrip())
        if result.returncode:
            lines = (result.stderr or result.stdout or "").strip().splitlines()
            raise CommandError(lines[-1] if lines else f"{argv[0]} ended with status {result.returncode}.")
        return result


# --- Small validation helpers ---
def _service(value) -> services.Service:
    if not isinstance(value, str) or value not in services.SERVICE:
        raise CommandError("Unknown service.")
    return services.SERVICE[value]


def _image(value) -> services.Image:
    if not isinstance(value, str) or value not in services.IMAGE:
        raise CommandError("This is not an image of this deployment.")
    return services.IMAGE[value]


def _service_id(body: Mapping, view=None) -> dict:
    service = _service(body.get("service"))
    return {"service": service.id}


def _image_id(body: Mapping, view=None) -> dict:
    image = _image(body.get("image"))
    return {"image": image.id}


def parse_changes(value) -> dict[str, str]:
    """Read a settings change map, refusing anything but text values."""
    if value is None:
        return {}
    if not isinstance(value, Mapping) or not all(isinstance(key, str) and isinstance(text, str)
                                                 for key, text in value.items()):
        raise CommandError("changes must be an object of text values.")
    return dict(value)


def _changes(body: Mapping) -> dict[str, str]:
    return parse_changes(body.get("changes"))


def _first_error(errors: Mapping[str, str]) -> str:
    return next(iter(errors.values()), "The settings cannot be saved.")


def _check_settings(body: Mapping, view) -> dict:
    changes = _changes(body)
    result = view.check(changes)
    if errors := result.get("errors") or {}:
        raise CommandError(_first_error(errors))
    return {"changes": changes}


def _model_rows(view):
    return view.models()


def _find_model(rows: Mapping, kind, name) -> dict:
    if kind not in ("chat", "research") or not isinstance(name, str):
        raise CommandError("No such model.")
    row = next((entry for entry in rows.get(kind, []) if entry.get("name") == name), None)
    if row is None:
        raise CommandError("No such model.")
    return row


def _check_model_download(body: Mapping, view) -> dict:
    if not view.settings.online:
        raise CommandError("loaf is offline: downloads need the internet.")
    source = body.get("model")
    if not isinstance(source, str) or not MODEL_DOWNLOAD.fullmatch(source):
        raise CommandError("Use OWNER/REPO:QUANT.")
    return {"model": source}


def _check_model_delete(body: Mapping, view) -> dict:
    row = _find_model(_model_rows(view), body.get("kind"), body.get("name"))
    return {"kind": body.get("kind"), "name": row["name"]}


# A Hugging Face download of Luntu's Datasets page, deleted as a whole for every account (CTL-10: m.edit, like models).
def _check_dataset_delete(body: Mapping, view) -> dict:
    try:
        entry = training.download_entry(body.get("entry"))
        found = training.download_exists(view.scope.project_dir, view.namespace, entry)
    except training.TrainingError as exc:
        raise CommandError(str(exc)) from None
    if not found:
        raise CommandError(f"There is no download {entry} in hub/ of the research datasets.")
    return {"entry": entry}


def _check_model_rename(body: Mapping, view) -> dict:
    kind, name = body.get("kind"), body.get("name")
    row = _find_model(_model_rows(view), kind, name)
    new = body.get("new")
    if not isinstance(new, str):
        new = ""
    if kind == "chat":
        try:
            models.chat_name(new)
        except ValueError:
            raise CommandError("Use letters, digits, dot, hyphen and colon.") from None
    elif not training.RESEARCH_NAME.fullmatch(new) or "/" in new or new == "hub":
        raise CommandError("A research model's name uses letters, digits, dots, hyphens and underscores, starts with a "
                           "letter or digit and has at most 96 characters.")
    return {"kind": kind, "name": row["name"], "new": new}


def _check_restore(body: Mapping, view) -> dict:
    if not view.settings.online:
        raise CommandError("loaf is offline: downloads need the internet.")
    if not view.models().get("missing_defaults"):
        raise CommandError("No default model is missing.")
    return {}


# --- Previews and runs: services ---
def _preview_service_start(body: dict, view) -> dict:
    service = services.SERVICE[body["service"]]
    return {"title": f"Start {service.name}?", "text": "loaf starts it and waits until it is healthy.",
            "docker": [f"docker compose up -d --no-build --pull never --wait "
                       f"{service.compose(view.settings.online)}"], "verb": "Start"}


# The host command that starts Luntu again for this deployment, with the launcher that is on the host's path.
def luntu_restart_command(scope) -> str:
    return cli.display_command(["loaf", *cli.deployment_arguments(scope), "run", services.LUNTU])


# Luntu's own services in the order they stop: the page, the sign-in and the runner first, the guard last (CTL-1). The
# guard's Docker proxy stays up: it carries this very command, does nothing without the guard, and stops from the host.
def _luntu_stops() -> tuple[deployment.Step, deployment.Step]:
    first = deployment.Step((deployment.LUNTU_PROFILE,), ("stop", deployment.UI_SERVICE, deployment.GATE_SERVICE,
                                                          deployment.RUNNER_SERVICE, deployment.RUNNER_PROXY_SERVICE),
                            "Stop Luntu")
    last = deployment.Step((deployment.LUNTU_PROFILE,), ("stop", deployment.GUARD_SERVICE), "Stop the guard")
    return first, last


# What a stop of Luntu or its runner leaves running, as a sentence for the confirmation.
def _trainings_note(view, *, luntu: bool = True) -> str:
    return resources.trainings_note(view.namespace, [(entry.get("Labels") or {}, entry.get("State", ""))
                                                     for entry in view.engine.containers()], luntu=luntu)


# The rows of a confirmation: a label and its value. A row without a value is left out.
def _facts(*rows: tuple[str, str | None]) -> list[dict]:
    return [{"label": label, "value": str(value)} for label, value in rows if value]


# The short points of a confirmation, without the empty ones.
def _notes(*texts: str) -> list[str]:
    return [text for text in texts if text]


def _preview_luntu_stop(body: dict, view) -> dict:
    first, last = _luntu_stops()
    return {"title": "Stop Luntu?",
            "text": "This web page and the sign-in are unavailable until Luntu is started again on the host.",
            "points": _notes("Chat, insight and your data stay.",
                             "A running training goes on, and queued ones wait for the next start.",
                             "Commands that wait in the queue end. The one that runs now is the last that Luntu records.",
                             _trainings_note(view)),
            "docker": [f"docker compose stop {' '.join(first.arguments[1:])}",
                       f"docker compose stop {last.arguments[1]}"],
            "verb": "Stop Luntu", "danger": True, "reconnects": False, "stops_luntu": True,
            "restart": luntu_restart_command(view.scope)}


def _preview_service_stop(body: dict, view) -> dict:
    service = services.SERVICE[body["service"]]
    if service.group == services.LUNTU:
        return _preview_luntu_stop(body, view)
    return {"title": f"Stop {service.name}?",
            "text": "Its data stays. Its container is removed; you can start it again here.",
            "points": _notes(_trainings_note(view, luntu=False) if service.id == "runner" else ""),
            "docker": [f"docker compose rm --stop --force {service.compose(view.settings.online)}"],
            "verb": "Stop", "danger": True}


def _preview_service_recreate(body: dict, view) -> dict:
    service = services.SERVICE[body["service"]]
    own = service.group == services.LUNTU
    return {"title": f"Recreate {service.name}?",
            "text": "Luntu restarts. This page reconnects after a few seconds." if own else
            "loaf replaces the container with a fresh one. Its data stays.",
            "docker": [f"docker compose up -d --force-recreate --no-build --pull never --wait "
                       f"{service.compose(view.settings.online)}"],
            "verb": "Recreate", "reconnects": own}


def _preview_services_start(body: dict, view) -> dict:
    return {"title": "Start all services?", "text": "Every service that is switched on starts.",
            "docker": ["docker compose up -d --no-build --pull never --wait"], "verb": "Start all"}


def _preview_services_stop(body: dict, view) -> dict:
    return {"title": "Stop all services?",
            "text": "Chat, research and insight stop and their containers are removed. Luntu keeps running, so you "
                    "can start them again here.",
            "points": _notes(_trainings_note(view, luntu=False)),
            "docker": ["docker compose rm --stop --force (every service except Luntu)"], "verb": "Stop all",
            "danger": True}


def _run_service_start(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Starting {services.SERVICE[body['service']].name}")
    cli.start_command(_args(mode="run"), scope, runtime.compose(scope), [body["service"]],
                      timeout=scope.settings.wait_timeout)


def _run_luntu_stop(runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    compose = runtime.compose(scope)
    first, last = _luntu_stops()
    if note := resources.trainings_note(scope.namespace, resources.luntu_workers(scope.namespace)):
        reporter.log(note)
    reporter.set_progress("Stopping Luntu")
    cli.execute_plan(compose, [first], lock=scope.project_dir)
    reporter.add_docker(f"docker compose stop {last.arguments[1]}")
    # The guard stops itself last: the request that ends this process goes out after the activity entry is final.
    runtime.after.append(lambda: compose.execute(last))


def _run_service_stop(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    if services.SERVICE[body["service"]].group == services.LUNTU:
        return _run_luntu_stop(runtime, reporter)
    scope = runtime.scope()
    reporter.set_progress(f"Stopping {services.SERVICE[body['service']].name}")
    cli.stop_command(_args(mode="stop"), scope, runtime.compose(scope), [body["service"]], remove_containers=True)


def _run_service_recreate(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Recreating {services.SERVICE[body['service']].name}")
    cli.start_command(_args(mode="restart"), scope, runtime.compose(scope), [body["service"]],
                      timeout=scope.settings.wait_timeout)


def _run_services_start(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Starting all services")
    cli.start_command(_args(mode="run"), scope, runtime.compose(scope), ["all"], timeout=scope.settings.wait_timeout)


def _run_services_stop(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Stopping all services")
    cli.stop_command(_args(mode="stop"), scope, runtime.compose(scope), ["all"], remove_containers=True)


# --- Network mode ---
def _check_mode(body: Mapping, view) -> dict:
    if not isinstance(body.get("online"), bool):
        raise CommandError("online must be true or false.")
    return {"online": body["online"]}


def _preview_mode(body: dict, view) -> dict:
    if body["online"]:
        return {"title": "Put loaf online?",
                "text": "Every service restarts with internet access. Open chats pause for about half a minute.",
                "docker": ["docker compose stop ollama-offline open-webui",
                           "docker compose up -d --wait ollama-connected open-webui-online"],
                "verb": "Go online"}
    return {"title": "Put loaf offline?",
            "text": "Every service restarts without internet access. Open chats pause for about half a minute.",
            "points": ["Web search reaches only the local network.", "The local routes that you set stay open."],
            "docker": ["docker compose stop ollama-connected open-webui-online",
                       "docker compose up -d --wait ollama-offline open-webui"],
            "verb": "Go offline", "danger": True}


def _run_mode(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Switching online" if body["online"] else "Switching offline")
    cli.start_command(_args(mode="run"), scope, runtime.compose(scope),
                      ["online" if body["online"] else "offline"], timeout=scope.settings.wait_timeout)


# --- Serving mode: CPU or GPU for the chat services (OLL-3) ---
def _check_serving_cpu(body: Mapping, view) -> dict:
    if not isinstance(body.get("cpu"), bool):
        raise CommandError("cpu must be true or false.")
    if not body["cpu"] and view.settings.ollama_mode == "cpu":
        raise CommandError("Ollama is configured to serve on the CPU. Change its mode in Configuration first.")
    return {"cpu": body["cpu"]}


def _preview_serving_cpu(body: dict, view) -> dict:
    if body["cpu"]:
        return {"title": "Serve chat on the CPU?",
                "text": "Answers are slower. Chat restarts now if it runs, otherwise the next start uses the CPU.",
                "docker": ["docker compose up -d --force-recreate --no-build --pull never --wait (chat services)"],
                "verb": "Switch to CPU"}
    return {"title": "Serve chat on the GPU?",
            "text": "Chat uses the configured GPU again. It restarts now if it runs, otherwise the next start uses the GPU.",
            "docker": ["docker compose up -d --force-recreate --no-build --pull never --wait (chat services)"],
            "verb": "Switch to GPU"}


def _run_serving_cpu(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    compose = runtime.compose(scope)
    running = [name for name in ("ollama", "webui") if name in cli.running_services(compose)]
    old = runtime.store.facts().get("cpu")
    runtime.store.set_facts({"cpu": "true" if body["cpu"] else "false"})
    if running:
        reporter.set_progress("Switching chat to the CPU" if body["cpu"] else "Switching chat to the GPU")
        try:
            cli.start_command(_args(mode="restart", cpu=body["cpu"]), scope, compose, running,
                              timeout=scope.settings.wait_timeout)
        except BaseException:
            runtime.store.set_facts({"cpu": old if old is not None else "false"})
            raise
    else:
        reporter.log("No chat service runs yet; the next start uses the "
                     + ("CPU." if body["cpu"] else "GPU."))


# --- Images ---
def _image_flag(body: Mapping, view, image: str | None, key: str) -> bool:
    value = body.get(key, False)
    if not isinstance(value, bool):
        raise CommandError(f"{key} must be true or false.")
    if key == "with_apt_repos" and value:
        if not view.settings.terminal_server_enabled:
            raise CommandError("Configured APT sources need the Open Terminal service switched on.")
        if image is not None and image != "terminal":
            raise CommandError("Configured APT sources apply to the Open Terminal image.")
    return value


def _image_flags(body: Mapping, view, image: str | None = None) -> dict:
    return {"with_apt_repos": _image_flag(body, view, image, "with_apt_repos"),
            "no_cache": _image_flag(body, view, image, "no_cache")}


def _require_online(view) -> None:
    if not view.settings.online:
        raise CommandError("loaf is offline: no image can be built. Switch the deployment online first.")


def _check_image_build_request(body: Mapping, view) -> dict:
    _require_online(view)
    normalized = _image_id(body)
    return {**normalized, **_image_flags(body, view, normalized["image"])}


def _check_images_requests(body: Mapping, view) -> dict:
    _require_online(view)
    return _image_flags(body, view)


def _check_image_delete(body: Mapping, view) -> dict:
    normalized = _image_id(body)
    row = next((entry for entry in view.images()["images"] if entry["id"] == normalized["image"]), None)
    _deletable(row, body.get("variant"))
    return {**normalized, **({"variant": body["variant"]} if body.get("variant") is not None else {})}


# An image, or one variant of the worker, can go only while no container uses it.
def _deletable(row: Mapping | None, variant: str | None) -> Mapping:
    if row is not None and variant is not None:
        row = next((entry for entry in row.get("variants", ()) if entry["id"] == variant), None)
    if row is None or not row.get("delete"):
        raise CommandError("The image is in use or not built.")
    return row


# Which variant of the worker image runs the jobs. One that this host has needs neither a build nor the internet.
def _check_image_variant(body: Mapping, view) -> dict:
    normalized = _image_id(body)
    variant = body.get("variant")
    if normalized["image"] != "swift" or variant not in config.SWIFT_MODES:
        raise CommandError(f"The variant is one of {', '.join(config.SWIFT_MODES)} of the MS-SWIFT worker.")
    entry = next(entry for entry in view.variants(False) if entry["id"] == variant)
    if entry["active"] and entry["ready"] and view.settings.swift_mode == variant:
        raise CommandError(f"The worker runs {variant} already.")
    if not entry["ready"]:
        _require_online(view)
    return {**normalized, "variant": variant}


def _preview_image_variant(body: dict, view) -> dict:
    variant, tag = body["variant"], training.image_name(view.namespace)
    ready = next(entry["ready"] for entry in view.variants(False) if entry["id"] == variant)
    return {"title": f"Use the {variant} worker?",
            "text": system.VARIANT_NOTES[variant],
            "points": ["It is built already." if ready else "loaf builds it first.",
                       "New jobs use it, and running jobs keep the one they started with.", "Luntu's job runner restarts.",
                       "The other variants stay until you delete them."],
            "docker": [f"docker image tag {training.variant_image_name(view.namespace, variant)} {tag}" if ready
                       else "docker compose build research-worker", "docker compose up -d --no-build --pull never --wait luntu-runner"],
            "verb": "Switch" if ready else "Build and switch"}


def _preview_image_build(body: dict, view) -> dict:
    return _preview_image_build_named(body, view, "Build")


def _preview_image_rebuild(body: dict, view) -> dict:
    return _preview_image_build_named(body, view, "Rebuild", no_cache=True)


def _preview_image_upgrade(body: dict, view) -> dict:
    return _preview_image_build_named(body, view, "Upgrade", pull=True)


def _preview_image_build_named(body: dict, view, verb: str, *, pull: bool = False,
                               no_cache: bool = False) -> dict:
    image = services.IMAGE[body["image"]]
    options = (" --pull" if pull else "") + (" --no-cache" if no_cache or body.get("no_cache") else "")
    text = "Activity shows the progress. Running services keep the old image until you recreate them."
    if body.get("with_apt_repos"):
        text += " The configured APT sources are used."
    return {"title": f"{verb} {image.name}?",
            "text": text,
            "docker": [f"docker compose build{options} {image.id}"], "verb": verb}


def _preview_image_delete(body: dict, view) -> dict:
    image = services.IMAGE[body["image"]]
    if variant := body.get("variant"):
        active = next(entry["active"] for entry in view.variants(False) if entry["id"] == variant)
        return {"title": f"Delete the {variant} variant of {image.name}?",
                "text": "It is the one in use: Research locks until you switch to another variant or build it again."
                        if active else "The variant in use stays. Switching back builds this one again, which needs the internet.",
                "docker": [f"docker image rm {training.variant_image_name(view.namespace, variant)}"], "verb": "Delete", "danger": True}
    return {"title": f"Delete the {image.name} image?",
            "text": "Its section in the left bar locks until you build it again. Offline you cannot build it.",
            "docker": [f"docker image rm loaf/{image.id}:latest"], "verb": "Delete", "danger": True}


def _check_image_pin(body: Mapping, view) -> dict:
    _require_online(view)
    normalized = _image_id(body)
    image = services.IMAGE[normalized["image"]]
    reference, version = body.get("reference"), _version_key(body)
    # An image without a base (MCPO) has one release, which a pin without a version means.
    if version is not None or services.base_field(image, view.settings) is None:
        if not isinstance(reference, str):
            raise CommandError(f"The reference is a {image.name} release such as "
                               f"{getattr(config.Settings(), image.versions[0]) if image.versions else '1.0.0'}.")
    elif not isinstance(reference, str) or not controls.PINNED.fullmatch(reference):
        raise CommandError("The reference needs a tag and a digest.")
    try:
        controls.pinned_settings(image, view.settings, reference, version)
    except (config.ConfigError, ValueError) as exc:
        raise CommandError(str(exc)) from None
    return {"image": image.id, "reference": reference, **({"version": version} if version else {})}


# The optional release of an image that a pin or unpin names, such as docling.
def _version_key(body: Mapping) -> str | None:
    version = body.get("version")
    if version is not None and not isinstance(version, str):
        raise CommandError("version names a release such as docling.")
    return version


def _check_image_unpin(body: Mapping, view) -> dict:
    _require_online(view)
    normalized = _image_id(body)
    image = services.IMAGE[normalized["image"]]
    version = _version_key(body)
    if services.base_field(image, view.settings) is None and not image.versions:
        raise CommandError(f"loaf's recipe for {image.name} names its base image itself.")
    try:
        controls.shipped_settings(image, view.settings, view.defaults(), version)
    except config.ConfigError as exc:
        raise CommandError(str(exc)) from None
    return {**normalized, **({"version": version} if version else {})}


def _preview_image_pin(body: dict, view) -> dict:
    locked = bool(services.IMAGE[body["image"]].versions)
    return {"title": "Pin this version and rebuild?",
            "text": "A version that loaf did not test may not start. You can go back to the shipped one at any time."
                    + (" Online, loaf locks a release with hashes first and keeps the lock in the settings folder." if locked else ""),
            "docker": [f"docker compose build --pull {body['image']}"], "verb": "Pin and rebuild"}


def _preview_image_unpin(body: dict, view) -> dict:
    return {"title": "Use the shipped version?", "text": "The image is rebuilt from the version that loaf ships.",
            "docker": [f"docker compose build {body['image']}"], "verb": "Use shipped version"}


def _preview_images_build(body: dict, view) -> dict:
    options = (" --no-cache" if body.get("no_cache") else "")
    return {"title": "Build all missing images?", "text": "Only images that enabled services need."
            + (" Configured APT sources are used." if body.get("with_apt_repos") else ""),
            "docker": [f"docker compose build{options} (missing images)"], "verb": "Build"}


def _preview_images_upgrade(body: dict, view) -> dict:
    options = " --pull" + (" --no-cache" if body.get("no_cache") else "")
    return {"title": "Upgrade all images?",
            "text": "loaf pulls the pinned bases again and rebuilds every image."
                    + (" Configured APT sources are used." if body.get("with_apt_repos") else ""),
            "docker": [f"docker compose build{options}"], "verb": "Upgrade all"}


def _freed(number: int) -> str:
    return f"About {system.size_text(number)} of disk space is freed."


def _preview_images_clean(body: dict, view) -> dict:
    found = view.leftovers()
    return {"title": "Remove untagged images?",
            "text": f"Deletes {resources.quantity(len(found['images']), 'image')} left over from earlier builds. "
                    f"{_freed(found['images_freed'])} What another image still uses stays.",
            "docker": ["docker image prune"], "verb": "Remove", "danger": True}


def _preview_cache_clean(body: dict, view) -> dict:
    found = view.leftovers()
    return {"title": "Clean the build cache?",
            "text": f"{_freed(found['cache_freed'])} The next build takes longer.",
            "docker": ["docker builder prune"], "verb": "Clean up", "danger": True}


def _build_compose(runtime: Runtime, scope, body: dict):
    compose = runtime.compose(scope)
    compose.build_apt_sources = bool(body.get("with_apt_repos"))
    return compose


def _run_image_build(body: dict, runtime: Runtime, reporter: Reporter, *, mode: str = "build",
                     no_cache: bool = False) -> None:
    scope = runtime.scope()
    image = services.IMAGE[body["image"]]
    reporter.set_progress(f"Building {image.name}")
    with runtime.building_images([image.id]):
        cli.build_command(_args(mode=mode, no_cache=no_cache or bool(body.get("no_cache")),
                                with_apt_repos=bool(body.get("with_apt_repos"))),
                          scope, _build_compose(runtime, scope, body), [image.id])


def _run_image_rebuild(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    _run_image_build(body, runtime, reporter, mode="build", no_cache=True)


def _run_image_upgrade(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    _run_image_build(body, runtime, reporter, mode="upgrade")


def _run_image_delete(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    view = runtime.view()
    row = next((entry for entry in view.images()["images"] if entry["id"] == body["image"]), None)
    _deletable(row, body.get("variant"))
    variants = (row or {}).get("variants", ())
    scope = runtime.scope()
    image = services.IMAGE[body["image"]]
    names = image.tags(scope.namespace)
    if image.id == "swift":
        chosen = body.get("variant") or next(entry["id"] for entry in variants if entry["active"])
        active = next(entry["active"] for entry in variants if entry["id"] == chosen)
        names = (*(names if active else ()), training.variant_image_name(scope.namespace, chosen))
    tags = [tag for tag in names if runtime.engine.image(tag) is not None]
    if not tags:
        raise CommandError("The image is not built.")
    reporter.set_progress(f"Deleting {image.name}")
    with cli.project_lock(scope.project_dir):
        reporter.docker_run(["docker", "image", "rm", *tags], cwd=scope.project_dir)


def _apply_image_changes(runtime: Runtime, reporter: Reporter, scope, view, image: services.Image,
                         changes: Mapping[str, str], *, pull: bool, switch: bool = False) -> None:
    # One lock covers the settings, the build and the way back, so that no other launcher sees or changes them between.
    with cli.project_lock(scope.project_dir):
        old_texts = cli.setting_texts(scope)
        old = {name: old_texts.get(name, "") for name in changes}
        luntu.save_settings(scope.project_dir, scope.namespace, changes, applied=False)
        try:
            new_scope = runtime.scope()
            reporter.set_progress(f"Building {image.name}")
            compose = runtime.compose(new_scope)
            if not (switch and cli.select_worker(compose, new_scope.settings)):
                with runtime.building_images([image.id]):
                    cli.build_command(_args(mode="upgrade" if pull else "build"), new_scope, compose, [image.id], locked=True)
            luntu.save_settings(scope.project_dir, scope.namespace, changes, applied=True)
        except BaseException:
            luntu.save_settings(scope.project_dir, scope.namespace, old, applied=True)
            raise
        if switch:
            reporter.set_progress("Restarting the job runner")
            cli.start_luntu(_args(mode="config"), new_scope, compose, timeout=new_scope.settings.wait_timeout)


def _run_image_variant(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    _apply_image_changes(runtime, reporter, runtime.scope(), runtime.view(), services.IMAGE["swift"],
                         {"images.swift_mode": body["variant"]}, pull=False, switch=True)


def _run_image_pin(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    view = runtime.view()
    image = services.IMAGE[body["image"]]
    changes = controls.pinned_settings(image, view.settings, body["reference"], body.get("version"))
    _apply_image_changes(runtime, reporter, scope, view, image, changes, pull=True)
    _note_pins(runtime, scope, changes)


def _run_image_unpin(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    view = runtime.view()
    image = services.IMAGE[body["image"]]
    changes = controls.shipped_settings(image, view.settings, view.defaults(), body.get("version"))
    if not changes:
        raise CommandError(f"loaf's recipe for {image.name} names its base image itself.")
    _apply_image_changes(runtime, reporter, scope, view, image, changes, pull=False)
    _note_pins(runtime, scope, changes)


# After a save that the administrator meant, remember which image pins they chose (pins.note). The rollback of a failed pin
# restores old values and must not mark them as chosen, so it does not come here.
def _note_pins(runtime: Runtime, scope, changes: Mapping[str, str]) -> None:
    with runtime.lock:
        facts = pins.note(runtime.store.facts(), changes, pins.shipped_texts(scope.system_mode))
        if facts:
            runtime.store.set_facts(facts)


# --- New image pins of a release (pins.py) ---
def _check_images_adopt(body: Mapping, view) -> dict:
    _require_online(view)
    changes = pins.adopt_changes(view.pins()["report"], view.defaults())
    if not changes:
        raise CommandError("No new image pin is waiting.")
    if errors := view.check(changes).get("errors") or {}:
        raise CommandError(_first_error(errors))
    return {"changes": changes}


# The adopted images that no enabled service needs but that this host has: apply_settings leaves them, so they would start
# later on the old base.
def _adopted_present(view, changes: Mapping[str, str]) -> list[services.Image]:
    fields = {name.removeprefix("images.") for name in changes}
    after = view.scope.load({**view.texts, **changes})
    return [image for image in services.IMAGES if fields & set(image.build_fields)
            and not image.needed(after) and view.built(image)]


def _tag(value: str) -> str:
    return value.split("@sha256:", 1)[0]


def _preview_images_adopt(body: dict, view) -> dict:
    changes = body["changes"]
    entries = [entry for entry in pins.offered(view.pins()["report"]) if f"images.{entry['field']}" in changes]
    result = view.check(changes)
    builds = [*result.get("builds", []), *(image.name for image in _adopted_present(view, changes))]
    recreates = result.get("recreates") or []
    return {"title": "Adopt the new image pins and rebuild?",
            "text": f"loaf {view.pins()['release']} was tested with these versions. loaf saves them like a setting, applies "
                    "them and rebuilds the images that use them.",
            "lists": [{"title": "New pins", "items": [
                {"label": entry["name"] + ("" if entry["label"] == "base" else f", {entry['label']}"),
                 "note": f"{_tag(entry['current'])} → {_tag(entry['shipped'])}"} for entry in entries]}],
            "facts": _facts(("Rebuilds", ", ".join(dict.fromkeys(builds))), ("Restarts", ", ".join(recreates))),
            "docker": [*(["docker compose build (" + ", ".join(dict.fromkeys(builds)) + ")"] if builds else []),
                       *(["docker compose up -d --no-build --pull never --wait (changed services)"] if recreates else [])],
            "verb": "Adopt and rebuild"}


def _run_images_adopt(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    changes = body["changes"]
    present = _adopted_present(runtime.view(), changes)
    _run_config_apply({"changes": changes}, runtime, reporter)
    if present:
        scope = runtime.scope()
        identifiers = [image.id for image in present]
        reporter.set_progress(f"Building {', '.join(image.name for image in present)}")
        with runtime.building_images(identifiers):
            cli.build_command(_args(mode="build"), scope, runtime.compose(scope), identifiers)
    reporter.log("The new image pins are in use. The Images page shows them.")


def _run_images_build(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    view = runtime.view()
    missing = [image.id for image in services.needed_images(view.settings) if not view.built(image)]
    if not missing:
        reporter.log("Every needed image is ready.")
        return
    scope = runtime.scope()
    reporter.set_progress("Building missing images")
    with runtime.building_images(missing):
        cli.build_command(_args(mode="build", no_cache=bool(body.get("no_cache")),
                                with_apt_repos=bool(body.get("with_apt_repos"))),
                          scope, _build_compose(runtime, scope, body), missing)


def _run_images_upgrade(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    identifiers = [image.id for image in services.IMAGES]
    reporter.set_progress("Upgrading images")
    with runtime.building_images(identifiers):
        cli.build_command(_args(mode="upgrade", no_cache=bool(body.get("no_cache")),
                                with_apt_repos=bool(body.get("with_apt_repos"))),
                          scope, _build_compose(runtime, scope, body), identifiers)


def _run_images_clean(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Removing untagged images")
    reporter.docker_run(["docker", "image", "prune", "--force", "--filter",
                         f"label={system.PROJECT_LABEL}={scope.namespace}"], cwd=scope.project_dir)


def _run_cache_clean(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Cleaning the build cache")
    reporter.docker_run(["docker", "builder", "prune", "--force"], cwd=scope.project_dir)


# --- Volumes ---
def _check_volume(body: Mapping, view) -> dict:
    identifier = body.get("volume")
    if not isinstance(identifier, str):
        raise CommandError("This is not a volume of this deployment.")
    rows = view.volumes()
    row = next((entry for entry in rows if entry.get("id") == identifier), None)
    if row is None:
        raise CommandError("This is not a volume of this deployment.")
    if not row.get("delete"):
        raise CommandError(f"In use: {row.get('reason')}.")
    return {"volume": identifier}


def _preview_volume_delete(body: dict, view) -> dict:
    row = next(entry for entry in view.volumes() if entry.get("id") == body["volume"])
    return {"title": f"Delete {row['volume']}?", "text": f"This deletes: {row['name'].lower()}. It cannot be undone.",
            "docker": [f"docker volume rm {row['volume']}"], "verb": "Delete", "danger": True}


def _run_volume_delete(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    view = runtime.view()
    row = next((entry for entry in view.volumes() if entry.get("id") == body["volume"]), None)
    if row is None:
        raise CommandError("This is not a volume of this deployment.")
    if not row.get("delete"):
        raise CommandError(f"In use: {row.get('reason')}.")
    scope = runtime.scope()
    reporter.set_progress(f"Deleting {row['volume']}")
    with cli.project_lock(scope.project_dir):
        reporter.docker_run(["docker", "volume", "rm", row["volume"]], cwd=scope.project_dir)


# --- Configuration ---
def _preview_config_save(body: dict, view) -> dict:
    return {"title": "Save for later?",
            "text": f"loaf saves {resources.quantity(len(body['changes']), 'setting')}. Nothing restarts until you apply.",
            "docker": [], "verb": "Save"}


def _preview_config_apply(body: dict, view) -> dict:
    result = view.check(body["changes"])
    if errors := result.get("errors") or {}:
        raise CommandError(_first_error(errors))
    recreates = result.get("recreates") or []
    return {"title": "Save and apply?",
            "text": f"loaf recreates {', '.join(recreates)}." if recreates else "Nothing has to restart.",
            "docker": ["docker compose up -d --no-build --pull never --wait (changed services)"] if recreates else [],
            "verb": "Save and apply"}


def _run_config_save(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Saving settings")
    luntu.save_settings(scope.project_dir, scope.namespace, body["changes"], applied=False)
    _note_pins(runtime, scope, body["changes"])
    snapshots.take_or_warn(scope, reporter.log)


def _run_config_apply(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    changes = body["changes"]
    reporter.set_progress("Saving and applying settings")
    with cli.project_lock(scope.project_dir):
        cli.require_luntu(scope)
        if changes:
            luntu.save_settings(scope.project_dir, scope.namespace, changes)
            _note_pins(runtime, scope, changes)
            snapshots.take_or_warn(scope, reporter.log)
        cli.apply_settings(_args(mode="config"), scope, runtime.compose(scope), timeout=scope.settings.wait_timeout)


# --- Secrets ---
def _check_secret(body: Mapping, view) -> dict:
    identifier = body.get("secret")
    secret = luntu.SECRET.get(identifier) if isinstance(identifier, str) else None
    row = next((entry for entry in view.secrets() if entry.get("id") == identifier), None)
    if secret is None or not secret.renewable or row is None or not row.get("stored"):
        raise CommandError("This secret cannot be renewed.")
    return {"secret": identifier}


def _preview_secret_renew(body: dict, view) -> dict:
    secret = luntu.SECRET[body["secret"]]
    if secret.id == storage.EXPORT_PASSWORD:
        return {"title": f"Renew {secret.name}?",
                "text": "loaf creates a new random password for the next encrypted exports. The present one stays below as a "
                        "former password, because the exports that it encrypted still need it.",
                "docker": [], "verb": "Renew"}
    return {"title": f"Renew {secret.name}?",
            "text": "loaf creates a new value and recreates the services that use it. The old value stops working.",
            "docker": ["docker compose up -d --no-build --pull never --wait (services that use it)"],
            "verb": "Renew", "danger": True}


def _run_secret_renew(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    secret = luntu.SECRET[body["secret"]]
    reporter.set_progress(f"Renewing {secret.name}")
    cli.renew_secret(_args(mode="secrets"), scope, runtime.compose(scope), secret.id)


def _check_secret_remove(body: Mapping, view) -> dict:
    row = next((entry for entry in view.secrets() if entry["id"] == body.get("secret") and entry.get("former")), None)
    if row is None:
        raise CommandError("Only a former export password can be removed.")
    return {"secret": row["id"]}


def _preview_secret_remove(body: dict, view) -> dict:
    row = next(entry for entry in view.secrets() if entry["id"] == body["secret"])
    return {"title": f"Remove the former export password of {row['time'][:10]}?",
            "text": "Exports that it encrypted then open only for somebody who enters it. loaf keeps no copy.",
            "docker": [], "verb": "Remove", "danger": True}


def _run_secret_remove(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Removing the former export password")
    luntu.file_store(scope.project_dir, scope.namespace).remove_export_password(body["secret"], luntu.SECRET_FILES)
    transfer.forget_keys()


# --- Models ---
def _preview_model_download(body: dict, view) -> dict:
    return {"title": f"Download {body['model']}?",
            "text": "The download runs in the background. loaf checks every file when it arrives.",
            "docker": [], "verb": "Download"}


def _preview_model_delete(body: dict, view) -> dict:
    row = _find_model(_model_rows(view), body["kind"], body["name"])
    return {"title": f"Delete {body['name']}?",
            "text": "This is a default model. loaf does not download it again unless you restore it." if row.get("default")
            else "Chats or trainings that used it need another model.",
            "docker": [], "verb": "Delete", "danger": True}


def _preview_dataset_delete(body: dict, view) -> dict:
    return {"title": f"Delete the download {body['entry']}?",
            "text": "Every account loses its dataset files. Jobs and checkpoints that used them stay.",
            "docker": [], "verb": "Delete", "danger": True}


def _preview_model_rename(body: dict, view) -> dict:
    return {"title": f"Rename {body['name']}?", "text": f"The new name is {body['new']}.",
            "docker": [], "verb": "Rename"}


def _preview_models_restore(body: dict, view) -> dict:
    missing = view.models().get("missing_defaults") or []
    return {"title": "Restore the default models?", "text": f"loaf downloads {' and '.join(missing)} again.",
            "docker": [], "verb": "Restore"}


def _run_model_download(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Downloading {body['model']}")
    cli.model_download_command(_args(mode="model", as_name=None), scope, runtime.compose(scope), body["model"])


def _model_target(view, body: Mapping) -> dict:
    rows = _model_rows(view)
    return _find_model(rows, body["kind"], body["name"])


def _run_model_delete(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    view = runtime.view()
    row = _model_target(view, body)
    research = body["kind"] == "research"
    name = (row.get("path") or f"/models/{row['name']}").removeprefix("/models/")
    models_file = cli.select_models_file(scope.layer_dirs, None, scope.settings.models_file)
    reporter.set_progress(f"Deleting {body['name']}")
    cli.model_remove_command(_args(mode="model", research=research, yes=True), scope, runtime.compose(scope),
                             models_file, name)


def _run_dataset_delete(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Deleting the download {body['entry']}")
    with cli.project_lock(scope.project_dir):
        try:
            training.remove_download(scope.project_dir, scope.namespace, body["entry"])
        except training.TrainingError as exc:
            raise CommandError(str(exc)) from None


def _run_model_rename(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    view = runtime.view()
    row = _model_target(view, body)
    research = body["kind"] == "research"
    name = (row.get("path") or f"/models/{row['name']}").removeprefix("/models/")
    reporter.set_progress(f"Renaming {body['name']}")
    cli.model_rename_command(_args(mode="model", research=research), scope, runtime.compose(scope),
                             name, body["new"])


def _run_models_restore(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    view = runtime.view()
    missing = view.models().get("missing_defaults") or []
    if not view.settings.online:
        raise CommandError("loaf is offline: downloads need the internet.")
    if not missing:
        raise CommandError("No default model is missing.")
    listed = view.default_models()
    wanted = set(missing)
    subset = models.ModelSet(
        chat=tuple(model for model in listed.chat if model.ollama_name in wanted),
        research=tuple(model for model in listed.research if model.name in wanted),
    )
    if not subset.chat and not subset.research:
        raise CommandError("No default model is missing.")
    scope = runtime.scope()
    models_file = cli.select_models_file(scope.layer_dirs, None, scope.settings.models_file)
    reporter.set_progress("Restoring default models")
    cli.models_command(_args(mode="download"), scope, runtime.compose(scope), subset, models_file, download=True)


# --- Research release: keep, measure, local model import/export ---
# `training.export_folder`: repository (up to 128 characters) optionally followed by @tag (up to 128 characters).
EXPORT_FOLDER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}(?:@[A-Za-z0-9][A-Za-z0-9._-]{0,127})?")


def _requester(body: Mapping) -> tuple[str | None, tuple[str, ...]]:
    account = body.get("_account")
    permissions = body.get("_permissions")
    return (account if isinstance(account, str) and account else None,
            tuple(permissions) if isinstance(permissions, (list, tuple)) else ())


def _with_requester(result: dict, body: Mapping) -> dict:
    for key in ("_account", "_permissions"):
        if key in body:
            result[key] = body[key]
    return result


# RUI-8: guard commands act only on the requesting account's exports; direct exports are shared release artifacts.
def _require_export_owner(body: Mapping, scope, name: str, *, by_chat: bool) -> dict | None:
    account, permissions = _requester(body)
    if account is None:
        return None
    try:
        entries = training.list_exports(scope.project_dir, scope.namespace)
    except (training.TrainingError, subprocess.CalledProcessError, OSError) as exc:
        raise CommandError(f"Cannot read the exports of Luntu: {exc}") from None
    entry = (training.find_export(entries, name) if by_chat
             else next((item for item in entries if item["name"] == name), None))
    if entry is None:
        raise CommandError(f"There is no export for {name}. See loaf research list.")
    if not training.export_visible(entry, account, permissions, write=True):
        raise CommandError("That export belongs to another research account.")
    return entry


def _inside(root: Path, raw, what: str, named: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise CommandError(f"Enter the {what} path inside {named}.")
    root = root.resolve()
    candidate = Path(raw.strip()).expanduser()
    try:
        resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise CommandError(f"The {what} path cannot be resolved: {exc}") from None
    if not resolved.is_relative_to(root):
        raise CommandError(f"The {what} path must be inside {named} {root}.")
    return resolved


def _check_model_keep(body: Mapping, view) -> dict:
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise CommandError("Name a chat model.")
    try:
        source = models.chat_name(name.strip())
    except ValueError as exc:
        raise CommandError(str(exc)) from None
    version = body.get("version")
    if not isinstance(version, str) or not version.strip():
        raise CommandError("Enter a version name such as v1.")
    version = version.strip()
    try:
        target = models.chat_name(f"{source.partition(':')[0]}:{version}")
    except ValueError as exc:
        raise CommandError(f"Version: {exc}") from None
    if target.endswith(":latest"):
        raise CommandError("The version latest is the one that exports replace. Choose a fixed name, such as v1.")
    if target == source:
        raise CommandError("Choose a version different from the current one.")
    if _requester(body)[0] is not None:
        _require_export_owner(body, view.scope, source, by_chat=True)
    return _with_requester({"name": source, "version": version}, body)


def _preview_model_keep(body: dict, view) -> dict:
    source = models.chat_name(body["name"])
    target = models.chat_name(f"{source.partition(':')[0]}:{body['version']}")
    return {"title": f"Keep {target}?",
            "text": f"Save the current {source} as {target}. Later exports of {source.partition(':')[0]} leave "
                    f"{target} alone.",
            "docker": [], "verb": "Keep version"}


def _run_model_keep(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    compose = runtime.compose(scope)
    training.require_enabled(scope.settings)
    _require_export_owner(body, scope, body["name"], by_chat=True)
    container = cli.running_ollama(compose)
    source = models.chat_name(body["name"])
    target = models.chat_name(f"{source.partition(':')[0]}:{body['version']}")
    reporter.set_progress(f"Keeping {target}")
    with cli.project_lock(scope.project_dir):
        kept = training.keep_version(scope.project_dir, scope.namespace, body["name"], body["version"], container)
    reporter.log(f"Kept {kept}. Later exports leave it alone.")


def _check_model_measure(body: Mapping, view) -> dict:
    export = body.get("export")
    if not isinstance(export, str) or len(export) > 255 or not EXPORT_FOLDER_NAME.fullmatch(export):
        raise CommandError("Choose the export folder to measure.")
    available = training.datasets(view.scope.layer_dirs)
    dataset = body.get("dataset")
    if not isinstance(dataset, str) or dataset not in available:
        names = ", ".join(sorted(available)) or "none"
        raise CommandError(f"Choose a dataset of research/datasets/ ({names}).")
    kind = body.get("dataset_type")
    if kind in (None, ""):
        kind = None
    elif kind not in training.MEASURE_TYPES:
        raise CommandError("dataset_type must be " + " or ".join(training.MEASURE_TYPES) + ".")
    limit = body.get("limit")
    if limit in (None, ""):
        limit = None
    elif isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise CommandError("limit must be a positive number of samples.")
    result: dict[str, Any] = {"export": export, "dataset": dataset}
    if kind is not None:
        result["dataset_type"] = kind
    if limit is not None:
        result["limit"] = limit
    if _requester(body)[0] is not None:
        _require_export_owner(body, view.scope, export, by_chat=False)
    return _with_requester(result, body)


def _preview_model_measure(body: dict, view) -> dict:
    return {"title": f"Measure {body['export']}?",
            "text": "This takes a while. Ollama must be running and serve this export.",
            "facts": _facts(("Dataset", body["dataset"]), ("Type", body.get("dataset_type")),
                            ("Samples", f"the first {body['limit']}" if body.get("limit") else "all")),
            "docker": ["docker run --rm ... measure.py (only the export folder is writable)"], "verb": "Measure"}


def _run_model_measure(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    compose = runtime.compose(scope)
    training.require_enabled(scope.settings)
    _require_export_owner(body, scope, body["export"], by_chat=False)
    container = cli.running_ollama(compose)
    reporter.set_progress(f"Measuring {body['export']} on {body['dataset']}")
    with cli.project_lock(scope.project_dir):
        measurement = training.measure_export(
            scope.project_dir, scope.namespace, scope.settings, scope.layer_dirs, body["export"], body["dataset"],
            {"type": body.get("dataset_type"), "limit": body.get("limit")}, container, dry_run=False)
    if measurement:
        reporter.log(f"Measured {body['export']} on {body['dataset']}: score {measurement['score']:.4f} "
                     f"({measurement['samples']} samples).")
        if overlap := measurement.get("overlap"):
            reporter.log(f"{training.describe_overlap(overlap)}.")


def _model_choices_file(view) -> Path:
    scope = view.scope
    try:
        return cli.select_models_file(scope.layer_dirs, None, scope.settings.models_file)
    except (models.ModelError, config.ConfigError, OSError) as exc:
        raise CommandError(str(exc)) from None


def _check_model_import(body: Mapping, view) -> dict:
    source = _inside(view.scope.project_dir, body.get("path"), "source", "the project folder")
    if not source.exists():
        raise CommandError(f"No such file or folder: {source}.")
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise CommandError("Enter a name for the imported model.")
    name = name.strip()
    models_file = _model_choices_file(view)
    try:
        models.new_entry(models_file, name, source)
    except (models.ModelError, ValueError, OSError) as exc:
        raise CommandError(str(exc)) from None
    return {"path": str(source), "name": name}


def _preview_model_import(body: dict, view) -> dict:
    return {"title": f"Import {body['name']}?",
            "text": "loaf copies the model and adds it to the models list. Chat stops for the import and starts again "
                    "afterwards.",
            "facts": _facts(("From", body["path"]), ("Name", body["name"])),
            "docker": ["docker run --rm --network none ... (offline model import)"], "verb": "Import"}


def _run_model_import(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    models_file = _model_choices_file(runtime.view())
    reporter.set_progress(f"Importing {body['name']}")
    cli.model_import_command(_args(mode="model", as_name=body["name"]), scope, runtime.compose(scope), models_file,
                             body["path"])


def model_exports(scope) -> Path:
    """Where Luntu writes models as files: the guard sees the rest of the project read-only."""
    return assets.storage_dir(scope.project_dir) / assets.MODEL_EXPORTS


def _check_model_export(body: Mapping, view) -> dict:
    root = model_exports(view.scope)
    destination = _inside(root, body.get("path"), "destination", "the folder for model exports")
    if destination == root.resolve():
        raise CommandError("Name a new or empty folder for this export.")
    try:
        models.empty_destination(destination)
    except models.ModelError as exc:
        raise CommandError(str(exc)) from None
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise CommandError("Choose a model or enter its name.")
    name = name.strip()
    try:
        models.chat_name(name)
    except ValueError:
        if not training.RESEARCH_NAME.fullmatch(name) or "/" in name or name == "hub":
            raise CommandError("Name a chat or research model from the list.") from None
    return {"name": name, "path": str(destination)}


def _preview_model_export(body: dict, view) -> dict:
    return {"title": f"Export {body['name']}?",
            "text": "loaf copies the model into a folder. The model itself stays.",
            "facts": _facts(("Model", body["name"]), ("Folder", body["path"])),
            "docker": ["docker run --rm --network none ... (copy from the model volume)"], "verb": "Export"}


def _run_model_export(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    models_file = _model_choices_file(runtime.view())
    reporter.set_progress(f"Exporting {body['name']}")
    cli.model_export_command(_args(mode="model", to=Path(body["path"])), scope, models_file, body["name"])


# --- Container and network cleanup ---
def _preview_resources_clean(body: dict, view) -> dict:
    return {"title": "Clean up stopped containers and unused networks?",
            "text": "Removes what stopped services left behind.",
            "points": ["Running services and jobs stay.", "Terminal chats keep their files.",
                       "The networks that research reserves stay."],
            "docker": ["docker container rm <stopped Compose service containers>",
                       "docker network rm <unused Compose networks>"],
            "verb": "Clean up"}


def _run_resources_clean(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Removing stopped containers")
    with cli.project_lock(scope.project_dir):
        stopped = [resource.name for resource in resources.stopped_containers(scope.namespace)]
        if stopped:
            reporter.docker_run(["docker", "container", "rm", *stopped], cwd=scope.project_dir)
        removed = [resource.name for resource in resources.unused_networks(scope.namespace)]
        for name in removed:
            reporter.docker_run(["docker", "network", "rm", name], cwd=scope.project_dir)
    reporter.log(f"Removed {len(stopped)} stopped container{'s' if len(stopped) != 1 else ''} and "
                 f"{len(removed)} unused network{'s' if len(removed) != 1 else ''}.")


# --- Backups (CTL-14) ---
# What encrypts an export: nothing, the saved export password, or one that was entered for this export. The entered one goes
# to the guard by itself; the command names it by a reference that its text leaves out.
PLAIN, SAVED, ENTERED = "plain", "saved-password", "entered-password"
NOT_ENTERED = "The password for this export is not there any more. Enter it again. Nothing changed."
# The Compose services of Luntu: they keep their volumes mounted while the transfer runs, and Luntu pauses instead.
LUNTU_SERVICES = (deployment.UI_SERVICE, deployment.GUARD_SERVICE, deployment.GATE_SERVICE, deployment.RUNNER_SERVICE)


def _scope_of(view):
    return view.scope


# An export of the passwords holds what every account signs in with, and an import of them can bring administrators. A restore
# of the accounts can give accounts the permissions of the export back.
def _require_manager(body: Mapping, kinds: Sequence[str], *, restore: bool = False) -> None:
    if backups.MANAGES_ACCOUNTS in (body.get("_permissions") or ()):
        return
    if "secrets" in kinds:
        raise CommandError("Only an account that manages accounts can export or restore passwords and secrets.")
    if restore and "accounts" in kinds:
        raise CommandError("Only an account that manages accounts can restore accounts, and projects with them.")


def _check_backup_create(body: Mapping, view) -> dict:
    scope = _scope_of(view)
    try:
        kinds, groups = backups.create_selection(scope, body.get("parts"))
    except backups.BackupError as exc:
        raise CommandError(str(exc)) from None
    try:
        backups.require_writable(backups.backup_dir(scope))
    except backups.BackupError as exc:
        raise CommandError(str(exc)) from None
    names = [*(name for name in kinds if name != "images"), *(backups.IMAGE_PREFIX + name for name in groups)]
    encryption = body.get("encryption", SAVED if scope.settings.encrypt_exports or "secrets" in kinds else PLAIN)
    _require_manager(body, kinds)
    if encryption not in (PLAIN, SAVED, ENTERED):
        raise CommandError(f"encryption must be {PLAIN}, {SAVED} or {ENTERED}.")
    if encryption == PLAIN and "secrets" in kinds:
        raise CommandError("Passwords leave this deployment only in an encrypted export.")
    if encryption != ENTERED:
        return _with_requester({"parts": names, "encryption": encryption}, body)
    if not backups.ENTERED.holds(body.get("_entered")):
        raise CommandError(NOT_ENTERED)
    return _with_requester({"parts": names, "encryption": encryption, "_entered": body["_entered"]}, body)


# Luntu's page sends the password of an encrypted export to the guard before the command, so that no command holds it.
def _require_open(scope, archive: transfer.Archive) -> None:
    try:
        opened = backups.unlock_own(scope, archive)
    except luntu.LuntuError as exc:
        raise CommandError(str(exc)) from None
    if not opened:
        raise CommandError("This export is encrypted with another export password. Enter its password first.")


def _check_backup_restore(body: Mapping, view) -> dict:
    scope = _scope_of(view)
    try:
        folder = backups.folder_of(scope, body.get("name"))
        archive = backups.archive_of(folder, scope.settings.archive_version_min)
        kinds = backups.restore_selection(archive.manifest, body.get("parts"))
        _require_manager(body, kinds, restore=True)
        transfer.check_settings_release(archive, kinds)
        _require_open(scope, archive)
    except (backups.BackupError, transfer.TransferError, OSError) as exc:
        raise CommandError(str(exc)) from None
    if archive.namespace_name != scope.namespace_name and not set(kinds) <= set(transfer.PORTABLE_TYPES):
        raise CommandError(f"The export is of namespace {config.namespace(archive.namespace_name)}, this deployment is "
                           f"{scope.namespace}. Restore only {', '.join(transfer.PORTABLE_TYPES)} from it.")
    # The guard checks a queued command again, and then needs the permissions of its account too.
    return _with_requester({"name": folder.name, "parts": list(kinds)}, body)


def _check_backup_delete(body: Mapping, view) -> dict:
    try:
        return {"name": backups.folder_of(_scope_of(view), body.get("name")).name}
    except backups.BackupError as exc:
        raise CommandError(str(exc)) from None


def _running_chat(view) -> list[services.Service]:
    return [service for service in services.SERVICES if service.group != services.LUNTU and view.running(service)]


def _service_plan(kinds, view, *, restore: bool) -> tuple[str, list[str]]:
    """What happens to the running services meanwhile, and the Docker command behind it."""
    running = _running_chat(view) if backups.stops_services(kinds, restore=restore) else []
    if not running:
        return "Keep running", []
    return (f"{', '.join(service.name for service in running)}: stopped meanwhile, started again afterwards",
            ["docker compose stop " + " ".join(service.compose(view.settings.online) for service in running)])


def _preview_backup_create(body: dict, view) -> dict:
    scope = _scope_of(view)
    kinds, groups = backups.create_selection(scope, body["parts"])
    plan, docker = _service_plan(kinds, view, restore=False)
    encryption = body.get("encryption", PLAIN)
    result = {
        "title": "Create this export?", "text": "",
        "lists": backups.contents(kinds, groups),
        "facts": _facts(
            ("Saved in", f"a new folder of {backups.backup_dir(scope)}"),
            ("Password", {SAVED: "The saved export password", ENTERED: "The one that you entered"}.get(
                encryption, "None: whoever has the folder can read it")),
            ("Services", plan),
            ("Launcher", "Included, it imports the export on another host" if backups.launcher_available(scope)
             else "Not included, so the other host needs loaf installed")),
        "docker": [*docker, "docker run --rm (tar of each saved volume, read only)"], "verb": "Export"}
    if encryption == ENTERED:
        result["warning"] = "loaf does not keep the password that you entered. Without it, nobody can open this export."
    elif encryption == SAVED:
        result["warning"] = ("Keep a copy of the export password outside this deployment. Without it, nobody can open "
                             "this export.")
    return result


def _preview_backup_restore(body: dict, view) -> dict:
    scope = _scope_of(view)
    kinds = tuple(body["parts"])
    folder = backups.folder_of(scope, body["name"])
    archive = backups.archive_of(folder, scope.settings.archive_version_min)
    plan, docker = _service_plan(kinds, view, restore=True)
    pauses = backups.pauses_luntu(kinds, restore=True)
    return {"title": f"Restore {body['name']}?", "text": "",
            "lists": backups.replacements(kinds, backups.leaves(backups.restore_parts(archive.manifest))),
            "facts": _facts(("Services", plan),
                            ("Luntu", "Pauses for its own data, then this page reloads" if pauses else
                             "Takes no upload, download or training meanwhile" if backups.freezes_research(kinds) else None)),
            "docker": [*docker, "docker run --rm (replace each restored volume)"], "verb": "Restore"}


def _preview_backup_delete(body: dict, view) -> dict:
    return {"title": f"Delete {body['name']}?", "text": "This deletes the folder with everything in it. It cannot be undone.",
            "docker": [], "verb": "Delete", "danger": True}


def _check_backup_verify(body: Mapping, view) -> dict:
    scope = _scope_of(view)
    try:
        folder = backups.folder_of(scope, body.get("name"))
        _require_open(scope, backups.archive_of(folder, scope.settings.archive_version_min))
        return {"name": folder.name}
    except (backups.BackupError, transfer.TransferError, OSError) as exc:
        raise CommandError(str(exc)) from None


def _preview_backup_verify(body: dict, view) -> dict:
    return {"title": f"Verify {body['name']}?",
            "text": "loaf checks that every file in the export is complete and undamaged. This changes nothing.",
            "docker": [], "verb": "Verify"}


def _run_backup_verify(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Verifying {body['name']}")
    folder = backups.folder_of(scope, body["name"])
    archive = backups.archive_of(folder, scope.settings.archive_version_min)
    _require_open(scope, archive)
    backups.verify(archive, scope.namespace)
    reporter.log(f"Verified {folder.name}.")


# Stop the services that run, remembering which, and start those again afterwards.
@contextmanager
def _services_stopped(runtime: Runtime, reporter: Reporter, scope, compose, stop: bool):
    running = []
    if stop:
        running = [name for name in services.expand(["all"]) if name in cli.running_services(compose)]
    try:
        if running:
            reporter.set_progress("Stopping services")
            cli.stop_command(_args(mode="stop"), scope, compose, running, remove_containers=False)
        yield running
    finally:
        # Luntu itself is being stopped: a start now would outlive it or hold it back.
        if running and not interrupts.requested():
            reporter.set_progress("Starting services again")
            cli.start_command(_args(mode="run"), scope, compose, running, timeout=scope.settings.wait_timeout)


def _note(runtime: Runtime, reporter: Reporter, text: str) -> None:
    reporter.set_progress(text)
    runtime.pause.progress(text)


def _run_backup_create(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    kinds, groups = backups.create_selection(scope, body["parts"])
    encryption = body.get("encryption", PLAIN)
    password = backups.ENTERED.take(body.get("_entered")) if encryption == ENTERED else None
    if encryption == ENTERED and password is None:
        raise CommandError(NOT_ENTERED)
    compose = runtime.compose(scope)
    args = _args(mode="export", backup_dir=backups.backup_dir(scope), no_mcpo=False, no_terminal_server=False,
                 no_web_search=False, encrypt=encryption != PLAIN, password_stdin=False)
    mcpo_path = config.select_file(scope.layer_dirs, scope.settings.mcpo_config_file)
    with ExitStack() as stack:
        stack.enter_context(transfer.paused_services(LUNTU_SERVICES))
        # The stored transfer rates estimate the backup; the guard records new ones where it may write the project.
        stack.enter_context(runtimes.recording(runtimes.path_for(scope.project_dir)))
        # The export stops the services itself, and the stop and start around it are the guard's: the stop of Luntu is not.
        stack.enter_context(_services_stopped(runtime, reporter, scope, compose,
                                              backups.stops_services(kinds, restore=False)))
        _note(runtime, reporter, "Exporting " + backups.labels(kinds, groups))
        if cli.export_command(args, scope, compose=compose, selected=kinds, steps=[], mcpo_path=mcpo_path,
                              groups=groups, on_progress=reporter.set_progress, client="luntu", password=password):
            raise CommandError("The export failed.")


def _run_backup_restore(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    folder = backups.folder_of(scope, body["name"])
    archive = backups.archive_of(folder, scope.settings.archive_version_min)
    _require_open(scope, archive)
    kinds = backups.restore_selection(archive.manifest, body["parts"])
    compose = runtime.compose(scope)
    # Only the replacement of Luntu's own database holds Luntu back, and only while it is written.
    luntu_lock = (lambda: runtime.pause.hold(f"Restoring {folder.name}")) if backups.pauses_luntu(kinds) else None
    with ExitStack() as stack:
        stack.enter_context(transfer.paused_services(LUNTU_SERVICES))
        # The stored transfer rates estimate the backup; the guard records new ones where it may write the project.
        stack.enter_context(runtimes.recording(runtimes.path_for(scope.project_dir)))
        if backups.freezes_research(kinds):
            stack.enter_context(runtime.pause.freeze())
        stack.enter_context(_services_stopped(runtime, reporter, scope, compose,
                                              backups.stops_services(kinds, restore=True)))
        _note(runtime, reporter, "Restoring " + backups.labels(kinds))
        with cli.project_lock(scope.project_dir):
            snapshots.take(scope)
            transfer.restore(scope.project_dir, archive, kinds, namespace=scope.namespace, settings=scope.settings,
                             configuration=(scope.layer_dirs[:-1], scope.config_dir, scope.namespace_name),
                             replace=True, system=scope.system_mode, luntu_lock=luntu_lock,
                             database_lock=runtime.lock, on_progress=reporter.set_progress)


def _run_backup_delete(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Deleting {body['name']}")
    try:
        backups.delete_folder(scope, body["name"])
    except backups.BackupError as exc:
        raise CommandError(str(exc)) from None


_COMMANDS: tuple[Command, ...] = (
    Command("service.start", "s.services", _service_id, _preview_service_start, _run_service_start),
    Command("service.stop", "s.services",
            _service_id,
            _preview_service_stop, _run_service_stop),
    Command("service.recreate", "s.services", _service_id, _preview_service_recreate, _run_service_recreate),
    Command("services.start", "s.services", lambda body, view: {}, _preview_services_start, _run_services_start),
    Command("services.stop", "s.services", lambda body, view: {}, _preview_services_stop, _run_services_stop),
    Command("mode.set", "s.mode", _check_mode, _preview_mode, _run_mode),
    Command("serving.cpu", "s.mode", _check_serving_cpu, _preview_serving_cpu, _run_serving_cpu),
    Command("image.build", "s.images", _check_image_build_request, _preview_image_build,
            lambda body, runtime, reporter: _run_image_build(body, runtime, reporter)),
    Command("image.rebuild", "s.images", _check_image_build_request, _preview_image_rebuild, _run_image_rebuild),
    Command("image.upgrade", "s.images", _check_image_build_request, _preview_image_upgrade, _run_image_upgrade),
    Command("image.delete", "s.images", _check_image_delete, _preview_image_delete, _run_image_delete),
    Command("image.variant", "s.images", _check_image_variant, _preview_image_variant, _run_image_variant),
    Command("image.pin", "s.images", _check_image_pin, _preview_image_pin, _run_image_pin),
    Command("image.unpin", "s.images", _check_image_unpin, _preview_image_unpin, _run_image_unpin),
    Command("images.adopt", "s.images", _check_images_adopt, _preview_images_adopt, _run_images_adopt),
    Command("images.build", "s.images", _check_images_requests, _preview_images_build, _run_images_build),
    Command("images.upgrade", "s.images", _check_images_requests, _preview_images_upgrade, _run_images_upgrade),
    Command("images.clean", "s.images", lambda body, view: {}, _preview_images_clean, _run_images_clean),
    Command("cache.clean", "s.images", lambda body, view: {}, _preview_cache_clean, _run_cache_clean),
    Command("resources.clean", "s.services", lambda body, view: {}, _preview_resources_clean, _run_resources_clean),
    Command("volume.delete", "x.volumes", _check_volume, _preview_volume_delete, _run_volume_delete),
    Command("config.save", "s.config", _check_settings, _preview_config_save, _run_config_save),
    Command("config.apply", "s.config", _check_settings, _preview_config_apply, _run_config_apply),
    Command("secret.renew", "x.secrets", _check_secret, _preview_secret_renew, _run_secret_renew),
    Command("secret.remove", "x.secrets", _check_secret_remove, _preview_secret_remove, _run_secret_remove),
    Command("model.download", "m.download", _check_model_download, _preview_model_download, _run_model_download),
    Command("model.delete", "m.edit", _check_model_delete, _preview_model_delete, _run_model_delete),
    Command("model.rename", "m.edit", _check_model_rename, _preview_model_rename, _run_model_rename),
    Command("dataset.delete", "m.edit", _check_dataset_delete, _preview_dataset_delete, _run_dataset_delete),
    Command("model.keep", "r.publish", _check_model_keep, _preview_model_keep, _run_model_keep),
    Command("model.measure", "r.publish", _check_model_measure, _preview_model_measure, _run_model_measure),
    Command("model.import", "m.download", _check_model_import, _preview_model_import, _run_model_import),
    Command("model.export", "m.download", _check_model_export, _preview_model_export, _run_model_export),
    Command("models.restore", "m.download", _check_restore, _preview_models_restore, _run_models_restore),
    Command("backup.create", "x.backups", _check_backup_create, _preview_backup_create, _run_backup_create),
    Command("backup.restore", "x.backups", _check_backup_restore, _preview_backup_restore, _run_backup_restore),
    Command("backup.delete", "x.backups", _check_backup_delete, _preview_backup_delete, _run_backup_delete),
    Command("backup.verify", "s.view", _check_backup_verify, _preview_backup_verify, _run_backup_verify),
)
COMMANDS: dict[str, Command] = {command.type: command for command in _COMMANDS}


def lookup(kind: str) -> Command:
    command = COMMANDS.get(kind) if isinstance(kind, str) else None
    if command is None:
        raise UnknownCommandError("Unknown command.")
    return command


def normalize(kind: str, body: Mapping, view) -> dict:
    """Validate a request body and return the fields that the command uses."""
    if not isinstance(body, Mapping):
        raise CommandError("The body must be an object.")
    return lookup(kind).validate(body, view)


def preview_result(kind: str, normalized: Mapping, view) -> dict:
    """The preview of a validated command, with the defaults of the HTTP contract."""
    result = lookup(kind).preview(dict(normalized), view)
    if not result.get("points", True):
        del result["points"]
    return {"danger": False, "reconnects": False, **result,
            "docker": [str(line) for line in result.get("docker", [])]}


def build_preview(kind: str, body: Mapping, view) -> dict:
    normalized = normalize(kind, body, view)
    return preview_result(kind, normalized, view)


def run(kind: str, normalized: Mapping, runtime: Runtime, reporter: Reporter | None = None) -> None:
    """Run one validated command with its fixed planners or argv."""
    reporter = reporter or Reporter()
    definition = lookup(kind)
    with runtime.guard_environment():
        definition.run(dict(normalized), runtime, reporter)


def command_text(kind: str, arguments: Mapping | None) -> str:
    """The request text of an activity entry: the type and the string fields, like the mock."""
    parts = [kind]
    if isinstance(arguments, Mapping):
        parts.extend(value for key, value in arguments.items()
                     if not str(key).startswith("_") and isinstance(value, str))
    return " ".join(parts)


def _args(**values) -> SimpleNamespace:
    options = {"dry_run": False, "verbose": 0, "cpu": False, "mode": "guard", "attach": False, "no_cache": False,
               "with_apt_repos": False, "save_only": False, "research": False, "yes": True, "as_name": None}
    options.update(values)
    return SimpleNamespace(**options)
