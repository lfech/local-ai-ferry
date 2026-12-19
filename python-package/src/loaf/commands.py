"""Typed commands of Luntu's control center (CTL-3, CTL-5..CTL-9, CTL-12).

Browser requests name a type and its fields; they never name a Docker command or a path. This module validates the
fields against the deployment's own tables (services, images, volumes, secrets, settings and models), previews what the
command will do, and runs only fixed argv or the existing loaf planners. Each command returns the preview shape of
`web/src/lib/system.ts`; guard.py adds the activity row, permissions and queue.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
import re
import subprocess
import threading
from types import SimpleNamespace
from typing import Callable, Mapping, Sequence

from . import cli, config, controls, luntu, models, services, store as storage, system, training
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


def _preview_service_stop(body: dict, view) -> dict:
    service = services.SERVICE[body["service"]]
    return {"title": f"Stop {service.name}?", "text": "Its data stays. You can start it again here.",
            "docker": [f"docker compose stop {service.compose(view.settings.online)}"], "verb": "Stop", "danger": True}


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
            "text": "Chat, research and insight stop. Luntu keeps running, so you can start them again here.",
            "docker": ["docker compose stop (every service except Luntu)"], "verb": "Stop all", "danger": True}


def _run_service_start(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Starting {services.SERVICE[body['service']].name}")
    cli.start_command(_args(mode="run"), scope, runtime.compose(scope), [body["service"]],
                      timeout=scope.settings.wait_timeout)


def _run_service_stop(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress(f"Stopping {services.SERVICE[body['service']].name}")
    cli.stop_command(_args(mode="stop"), scope, runtime.compose(scope), [body["service"]], remove_containers=False)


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
    cli.stop_command(_args(mode="stop"), scope, runtime.compose(scope), ["all"], remove_containers=False)


# --- Network mode ---
def _check_mode(body: Mapping, view) -> dict:
    if not isinstance(body.get("online"), bool):
        raise CommandError("online must be true or false.")
    return {"online": body["online"]}


def _preview_mode(body: dict, view) -> dict:
    if body["online"]:
        return {"title": "Put loaf online?",
                "text": "Every service gets internet access and is recreated. Open chats pause for about half a minute.",
                "docker": ["docker compose stop ollama-offline open-webui",
                           "docker compose up -d --wait ollama-connected open-webui-online"],
                "verb": "Go online"}
    return {"title": "Put loaf offline?",
            "text": "Every service is recreated without internet access. Web search stays on the local network only. Local "
                    "routes you set stay open. Open chats pause for about half a minute.",
            "docker": ["docker compose stop ollama-connected open-webui-online",
                       "docker compose up -d --wait ollama-offline open-webui"],
            "verb": "Go offline", "danger": True}


def _run_mode(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    reporter.set_progress("Switching online" if body["online"] else "Switching offline")
    cli.start_command(_args(mode="run"), scope, runtime.compose(scope),
                      ["online" if body["online"] else "offline"], timeout=scope.settings.wait_timeout)


# --- Images ---
def _check_image_delete(body: Mapping, view) -> dict:
    normalized = _image_id(body)
    row = next((entry for entry in view.images()["images"] if entry["id"] == normalized["image"]), None)
    if row is None or not row.get("delete"):
        raise CommandError("The image is in use or not built.")
    return normalized


def _preview_image_build(body: dict, view) -> dict:
    return _preview_image_build_named(body, view, "Build")


def _preview_image_rebuild(body: dict, view) -> dict:
    return _preview_image_build_named(body, view, "Rebuild")


def _preview_image_upgrade(body: dict, view) -> dict:
    return _preview_image_build_named(body, view, "Upgrade", pull=True)


def _preview_image_build_named(body: dict, view, verb: str, *, pull: bool = False) -> dict:
    image = services.IMAGE[body["image"]]
    return {"title": f"{verb} {image.name}?",
            "text": "Progress shows in Activity; running services keep the old image until you recreate them.",
            "docker": [f"docker compose build{' --pull' if pull else ''} {image.id}"], "verb": verb}


def _preview_image_delete(body: dict, view) -> dict:
    image = services.IMAGE[body["image"]]
    return {"title": f"Delete the {image.name} image?",
            "text": "Its section in the left bar locks until you build it again. Offline you cannot build it.",
            "docker": [f"docker image rm loaf/{image.id}:latest"], "verb": "Delete", "danger": True}


def _check_image_pin(body: Mapping, view) -> dict:
    normalized = _image_id(body)
    image = services.IMAGE[normalized["image"]]
    reference = body.get("reference")
    if not isinstance(reference, str) or not controls.PINNED.fullmatch(reference):
        raise CommandError("The reference needs a tag and a digest.")
    try:
        controls.pinned_settings(image, view.settings, reference)
    except (config.ConfigError, ValueError) as exc:
        raise CommandError(str(exc)) from None
    return {"image": image.id, "reference": reference}


def _check_image_unpin(body: Mapping, view) -> dict:
    normalized = _image_id(body)
    image = services.IMAGE[normalized["image"]]
    if services.base_field(image, view.settings) is None:
        raise CommandError(f"loaf's recipe for {image.name} names its base image itself.")
    return normalized


def _preview_image_pin(body: dict, view) -> dict:
    return {"title": "Pin this version and rebuild?",
            "text": "A version that loaf did not test may not start. You can go back to the shipped one at any time.",
            "docker": [f"docker compose build --pull {body['image']}"], "verb": "Pin and rebuild"}


def _preview_image_unpin(body: dict, view) -> dict:
    return {"title": "Use the shipped version?", "text": "The image is rebuilt from the base that loaf ships.",
            "docker": [f"docker compose build {body['image']}"], "verb": "Use shipped version"}


def _preview_images_build(body: dict, view) -> dict:
    return {"title": "Build all missing images?", "text": "Only images that enabled services need.",
            "docker": ["docker compose build (missing images)"], "verb": "Build"}


def _preview_images_upgrade(body: dict, view) -> dict:
    return {"title": "Upgrade all images?",
            "text": "loaf pulls the pinned bases again and rebuilds every image.",
            "docker": ["docker compose build --pull"], "verb": "Upgrade all"}


def _preview_images_clean(body: dict, view) -> dict:
    return {"title": "Remove untagged images?", "text": "Deletes untagged loaf images from earlier builds.",
            "docker": ["docker image prune"], "verb": "Remove", "danger": True}


def _preview_cache_clean(body: dict, view) -> dict:
    return {"title": "Clean the build cache?", "text": "The next build takes longer.",
            "docker": ["docker builder prune"], "verb": "Clean up", "danger": True}


def _run_image_build(body: dict, runtime: Runtime, reporter: Reporter, *, mode: str = "build",
                     no_cache: bool = False) -> None:
    scope = runtime.scope()
    image = services.IMAGE[body["image"]]
    reporter.set_progress(f"Building {image.name}")
    with runtime.building_images([image.id]):
        cli.build_command(_args(mode=mode, no_cache=no_cache), scope, runtime.compose(scope), [image.id])


def _run_image_rebuild(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    _run_image_build(body, runtime, reporter, mode="build", no_cache=True)


def _run_image_upgrade(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    _run_image_build(body, runtime, reporter, mode="upgrade")


def _run_image_delete(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    view = runtime.view()
    row = next((entry for entry in view.images()["images"] if entry["id"] == body["image"]), None)
    if row is None or not row.get("delete"):
        raise CommandError("The image is in use or not built.")
    scope = runtime.scope()
    image = services.IMAGE[body["image"]]
    tags = [tag for tag in image.tags(scope.namespace) if runtime.engine.image(tag) is not None]
    if not tags:
        raise CommandError("The image is not built.")
    reporter.set_progress(f"Deleting {image.name}")
    reporter.docker_run(["docker", "image", "rm", *tags], cwd=scope.project_dir)


def _apply_image_changes(runtime: Runtime, reporter: Reporter, scope, view, image: services.Image,
                         changes: Mapping[str, str], *, pull: bool) -> None:
    old_texts = cli.setting_texts(scope)
    old = {name: old_texts.get(name, "") for name in changes}
    luntu.save_settings(scope.project_dir, scope.namespace, changes, applied=False)
    try:
        new_scope = runtime.scope()
        reporter.set_progress(f"Building {image.name}")
        with runtime.building_images([image.id]):
            cli.build_command(_args(mode="upgrade" if pull else "build"), new_scope,
                              runtime.compose(new_scope), [image.id])
        luntu.save_settings(scope.project_dir, scope.namespace, changes, applied=True)
    except BaseException:
        luntu.save_settings(scope.project_dir, scope.namespace, old, applied=True)
        raise


def _run_image_pin(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    view = runtime.view()
    image = services.IMAGE[body["image"]]
    changes = controls.pinned_settings(image, view.settings, body["reference"])
    _apply_image_changes(runtime, reporter, scope, view, image, changes, pull=True)


def _run_image_unpin(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    view = runtime.view()
    image = services.IMAGE[body["image"]]
    changes = controls.shipped_settings(image, view.settings, view.defaults())
    if not changes:
        raise CommandError(f"loaf's recipe for {image.name} names its base image itself.")
    _apply_image_changes(runtime, reporter, scope, view, image, changes, pull=False)


def _run_images_build(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    view = runtime.view()
    missing = [image.id for image in services.needed_images(view.settings) if not view.built(image)]
    if not missing:
        reporter.log("Every needed image is ready.")
        return
    scope = runtime.scope()
    reporter.set_progress("Building missing images")
    with runtime.building_images(missing):
        cli.build_command(_args(mode="build"), scope, runtime.compose(scope), missing)


def _run_images_upgrade(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    identifiers = [image.id for image in services.IMAGES]
    reporter.set_progress("Upgrading images")
    with runtime.building_images(identifiers):
        cli.build_command(_args(mode="upgrade"), scope, runtime.compose(scope), identifiers)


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
    reporter.docker_run(["docker", "volume", "rm", row["volume"]], cwd=scope.project_dir)


# --- Configuration ---
def _preview_config_save(body: dict, view) -> dict:
    return {"title": "Save for later?",
            "text": f"{len(body['changes'])} settings are saved. Nothing restarts until you apply.",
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


def _run_config_apply(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    changes = body["changes"]
    operands = ["apply"] if not changes else ["set", *(f"{key}={value}" for key, value in changes.items())]
    reporter.set_progress("Saving and applying settings")
    cli.config_command(_args(mode="config"), scope, runtime.compose(scope), operands,
                       timeout=scope.settings.wait_timeout)


# --- Secrets ---
def _check_secret(body: Mapping, view) -> dict:
    identifier = body.get("secret")
    secret = luntu.SECRET.get(identifier) if isinstance(identifier, str) else None
    row = next((entry for entry in view.secrets() if entry.get("id") == identifier), None)
    if secret is None or not secret.services or row is None or not row.get("stored"):
        raise CommandError("This secret cannot be renewed.")
    return {"secret": identifier}


def _preview_secret_renew(body: dict, view) -> dict:
    secret = luntu.SECRET[body["secret"]]
    return {"title": f"Renew {secret.name}?",
            "text": "loaf creates a new value and recreates the services that use it. The old value stops working.",
            "docker": ["docker compose up -d --no-build --pull never --wait (services that use it)"],
            "verb": "Renew", "danger": True}


def _run_secret_renew(body: dict, runtime: Runtime, reporter: Reporter) -> None:
    scope = runtime.scope()
    secret = luntu.SECRET[body["secret"]]
    reporter.set_progress(f"Renewing {secret.name}")
    cli.renew_secret(_args(mode="secrets"), scope, runtime.compose(scope), secret.id)


# --- Models ---
def _preview_model_download(body: dict, view) -> dict:
    return {"title": f"Download {body['model']}?",
            "text": "The download runs in the background. Luntu pins the current commit and checks every file against "
                    "its SHA-256.",
            "docker": [], "verb": "Download"}


def _preview_model_delete(body: dict, view) -> dict:
    row = _find_model(_model_rows(view), body["kind"], body["name"])
    return {"title": f"Delete {body['name']}?",
            "text": "This is a default model. loaf does not download it again unless you restore it." if row.get("default")
            else "Chats or trainings that used it need another model.",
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


def _raise(message: str):
    raise CommandError(message)


_COMMANDS: tuple[Command, ...] = (
    Command("service.start", "s.services", _service_id, _preview_service_start, _run_service_start),
    Command("service.stop", "s.services",
            lambda body, view: _service_id(body) if _service(body.get("service")).group != services.LUNTU
            else _raise("Luntu keeps running."),
            _preview_service_stop, _run_service_stop),
    Command("service.recreate", "s.services", _service_id, _preview_service_recreate, _run_service_recreate),
    Command("services.start", "s.services", lambda body, view: {}, _preview_services_start, _run_services_start),
    Command("services.stop", "s.services", lambda body, view: {}, _preview_services_stop, _run_services_stop),
    Command("mode.set", "s.mode", _check_mode, _preview_mode, _run_mode),
    Command("image.build", "s.images", _image_id, _preview_image_build,
            lambda body, runtime, reporter: _run_image_build(body, runtime, reporter)),
    Command("image.rebuild", "s.images", _image_id, _preview_image_rebuild, _run_image_rebuild),
    Command("image.upgrade", "s.images", _image_id, _preview_image_upgrade, _run_image_upgrade),
    Command("image.delete", "s.images", _check_image_delete, _preview_image_delete, _run_image_delete),
    Command("image.pin", "s.images", _check_image_pin, _preview_image_pin, _run_image_pin),
    Command("image.unpin", "s.images", _check_image_unpin, _preview_image_unpin, _run_image_unpin),
    Command("images.build", "s.images", lambda body, view: {}, _preview_images_build, _run_images_build),
    Command("images.upgrade", "s.images", lambda body, view: {}, _preview_images_upgrade, _run_images_upgrade),
    Command("images.clean", "s.images", lambda body, view: {}, _preview_images_clean, _run_images_clean),
    Command("cache.clean", "s.images", lambda body, view: {}, _preview_cache_clean, _run_cache_clean),
    Command("volume.delete", "x.volumes", _check_volume, _preview_volume_delete, _run_volume_delete),
    Command("config.save", "s.config", _check_settings, _preview_config_save, _run_config_save),
    Command("config.apply", "s.config", _check_settings, _preview_config_apply, _run_config_apply),
    Command("secret.renew", "x.secrets", _check_secret, _preview_secret_renew, _run_secret_renew),
    Command("model.download", "m.download", _check_model_download, _preview_model_download, _run_model_download),
    Command("model.delete", "m.edit", _check_model_delete, _preview_model_delete, _run_model_delete),
    Command("model.rename", "m.edit", _check_model_rename, _preview_model_rename, _run_model_rename),
    Command("models.restore", "m.download", _check_restore, _preview_models_restore, _run_models_restore),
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
        parts.extend(value for value in arguments.values() if isinstance(value, str))
    return " ".join(parts)


def _args(**values) -> SimpleNamespace:
    options = {"dry_run": False, "verbose": 0, "cpu": False, "mode": "guard", "attach": False, "no_cache": False,
               "with_apt_repos": False, "save_only": False, "research": False, "yes": True, "as_name": None}
    options.update(values)
    return SimpleNamespace(**options)
