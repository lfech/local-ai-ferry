"""What the System pages of Luntu show: services, settings, images, volumes, secrets and models of this deployment.

Everything here only reads. commands.py changes things, and guard.py answers Luntu with both.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
import shutil
import socket
from typing import Any, Sequence

from . import accounts, assets, config, controls, insight, inventory, lotse, luntu, models, packagelocks, pins, services, store, training, transfer
from .engine import Engine, EngineError
from .store import RemoteStore, Store
from .typed import present

PROJECT_LABEL, SERVICE_LABEL, VOLUME_LABEL = (f"com.docker.compose.{name}" for name in ("project", "service", "volume"))
GROUP_TITLES = {services.CHAT: "Chat (OpenWebUI)", services.RESEARCH: "Research (MS-SWIFT)",
               services.INSIGHT: "Insight (OpenLIT)", services.LUNTU: "Luntu"}
LABELS = {"running": "Running", "starting": "Starting", "unhealthy": "Unhealthy", "stopped": "Stopped", "off": "Off",
          "missing": "Not built", "paused": "Not available offline"}
UP = ("running", "starting", "unhealthy")
# Compose's volume key, its name for people and what is lost with it.
VOLUMES = {
    "models": ("Chat models", "every chat model of Ollama"),
    "models-research": ("Research models", "the base models for trainings"),
    "research-datasets": ("Datasets", "the datasets of every account"),
    "models-training": ("Trainings", "every training, checkpoint and export"),
    "chats": ("Chats", "the accounts, chats and files of Open WebUI"),
    "terminals": ("Terminal folders", "the files that chats keep in their terminal"),
    "tools": ("MCP tools", "the prepared MCP tools and their data"),
    "telemetry": ("Insight data", "the recorded traces and statistics"),
    "telemetry-dashboard": ("Insight dashboards", "the accounts and dashboards of OpenLIT"),
    luntu.VOLUME: ("Luntu", "the settings, secrets, accounts and trainings of Luntu"),
    "research-ui-gate": ("Sign-ins", "the sign-ins to Luntu that are open now"),
}
# The services behind each switch of the General section, and the image that it needs besides theirs.
SWITCHES = {"openwebui.enabled": ("webui",), "open_terminal.enabled": ("terminal",), "mcpo.enabled": ("mcpo",), "searxng.enabled": ("web-search",),
            "luntu.enabled": ("runner",), "luntu.prepare": (), "luntu.lotse": (), "luntu.lotse_trl": (), "luntu.lotse_engine": (),
            "luntu.lotse_vllm": (), "openlit.enabled": ("openlit", "clickhouse"),
            "openlit.telemetry_enabled": ("telemetry",)}
SWITCH_IMAGES = {"luntu.enabled": "swift", "luntu.prepare": "dataprep"}


# The variants of the MS-SWIFT worker ([images] swift_mode), in the order of the page.
VARIANT_NOTES = {
    "cuda-slim": "For NVIDIA GPUs, with vLLM from its packages: about 9 GB.",
    "cuda": "For NVIDIA GPUs, on the complete vLLM image: about 27 GB.",
    "cpu": "Without a GPU and without vLLM: about 2.6 GB. Slow, for tests.",
}


# Docker writes times with nanoseconds and an offset.
def utc(stamp: str | int | None) -> str | None:
    if not stamp:
        return None
    if isinstance(stamp, str):
        head, _, rest = stamp.partition(".")
        offset = rest.lstrip("0123456789") if rest else ""
        moment = datetime.fromisoformat((head + offset).replace("Z", "+00:00"))
        if moment.year < 2000:
            return None
    else:
        moment = datetime.fromtimestamp(stamp, timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# What an image without a tag was: the image of the service that Compose built it for.
def image_origin(entry: dict) -> str:
    service = (entry.get("Labels") or {}).get("com.docker.compose.service")
    image = next((image for image in services.IMAGES if service in image.builders), None)
    if image is None and service in services.BY_NAME:
        image = services.IMAGE[services.BY_NAME[service].image]
    return f"Earlier build of the {image.name} image" if image else "Untagged image of an earlier build"


def size_text(number: float) -> str:
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if number < 1000 or unit == "TB":
            break
        number /= 1000
    return f"{number:.0f} {unit}" if number >= 100 or unit == "B" else f"{number:.1f} {unit}"


@dataclass
class View:
    """The deployment at this moment: its settings from the database and what Docker reports."""
    scope: Any
    store: Store | RemoteStore
    engine: Engine
    texts: dict[str, str] = field(init=False)
    settings: config.Settings = field(init=False)

    def __post_init__(self):
        self.texts = self.store.settings()
        self.settings = self.scope.load(self.texts)

    @property
    def namespace(self) -> str:
        return self.scope.namespace

    # --- Services ---
    # This deployment's containers of one service, and how it is doing.
    def containers_of(self, service: services.Service) -> list[dict]:
        return [entry for entry in self.engine.containers()
                if (labels := entry.get("Labels") or {}).get(PROJECT_LABEL) == self.namespace
                and labels.get(SERVICE_LABEL) in service.names]

    def running(self, service: services.Service) -> str | None:
        """running, starting or unhealthy; None while no container of the service runs."""
        states = [entry for entry in self.containers_of(service) if entry["State"] in ("running", "restarting")]
        # A helper that runs on (the runner's socket proxy) does not make a stopped service run.
        main = (service.offline, *((service.online,) if service.online else ()))
        if not any((entry.get("Labels") or {}).get(SERVICE_LABEL) in main for entry in states):
            return None
        if any(entry["State"] == "restarting" or "starting" in entry["Status"] for entry in states):
            return "starting"
        return "unhealthy" if any("unhealthy" in entry["Status"] for entry in states) else "running"

    def running_ids(self) -> list[str]:
        return [service.id for service in services.SERVICES if self.running(service)]

    def built(self, image: services.Image) -> bool:
        return all(self.engine.image(tag) is not None for tag in image.tags(self.namespace))

    def state(self, service: services.Service) -> tuple[str, str | None]:
        """One of LABELS, and why the service cannot start."""
        if state := self.running(service):
            return state, None
        image = services.IMAGE[service.image]
        if not service.enabled(self.settings):
            return "off", "Switched off under Configuration, General"
        if service.depends and not services.SERVICE[service.depends].enabled(self.settings):
            return "off", f"Waits for {services.SERVICE[service.depends].display_name}. Switch it on under Configuration, General."
        if not self.built(image):
            return "missing", f"The {image.name} image is not built. Build it under Images."
        if service.needs_online and not self.settings.online:
            return "paused", "Not available offline"
        return "stopped", None

    def url(self, service: services.Service) -> str | None:
        return {"webui": self.settings.webui_url(), "luntu": insight.research_url(self.settings.research_ui_port),
                "openlit": insight.dashboard_url(self.settings, "openlit")}.get(service.id)

    def overview(self, building: Sequence[str] = ()) -> dict:
        groups: dict[str, list[dict]] = {}
        images = self.images(building)["images"]
        for service in services.SERVICES:
            state, reason = self.state(service)
            if service.id == "web-search" and not self.settings.online and state not in ("off", "missing"):
                reason = "Local network only"
            if busy := state == "missing" and service.image in building:
                reason = f"Building the {services.IMAGE[service.image].name} image. This can take several minutes."
            up = state in UP
            groups.setdefault(service.group, []).append({
                "id": service.id, "name": service.display_name, "info": services.IMAGE[service.image].images[0], "url": self.url(service),
                "service": service.compose(self.settings.online), "state": state, "label": "Building" if busy else LABELS[state], "reason": reason,
                "image": service.image, "build": state == "missing" and not busy,
                "start": state == "stopped", "stop": up, "recreate": up})
        every = [entry for group in groups.values() for entry in group]
        wanted = [entry for entry in every if entry["state"] not in ("off", "paused")]
        sizes = [entry["size"] or 0 for entry in images]
        return {"online": self.settings.online,
                # What the services that are switched on still need before they can start.
                "images": {state: [entry["name"] for entry in images if entry["needed"] and entry["state"] == state]
                           for state in ("missing", "building")},
                "cards": [{"label": "Running", "value": f"{sum(entry['state'] in UP for entry in every)} of {len(wanted)} services"},
                          {"label": "Images", "value": size_text(sum(sizes))},
                          {"label": "Volumes", "value": size_text(sum(entry["size"] or 0 for entry in self.volumes()))},
                          {"label": "Free disk", "value": size_text(self.free_disk())}],
                "groups": [{"id": group, "title": GROUP_TITLES[group], "services": entries}
                           for group, entries in groups.items()]}

    # Luntu's volume lies on the disk where Docker keeps everything; the host helper has no database path.
    def free_disk(self) -> int:
        path = getattr(self.store, "path", None)
        if callable(path):
            try:
                location = Path(path()).parent
            except (OSError, TypeError, ValueError):
                location = None
        else:
            location = None
        return shutil.disk_usage(location or Path(self.scope.project_dir)).free

    # --- The sidebar ---
    def summary(self, command: dict | None = None) -> dict:
        def entry(service: services.Service, switch: str, page: str) -> dict:
            state, reason = self.state(service)
            if state == "off":
                reason = f"{page} is off. Switch it on under Configuration, General."
            elif state == "stopped":
                reason = f"{service.display_name} is stopped. Start it in the Overview."
            status = {"stopped": "Stopped", "off": "Off", "missing": "Not built", "paused": "Offline"}.get(state)
            return {"url": self.url(service), "available": state in UP, "reason": reason, "status": status}

        research, status = None, None
        if not training.enabled(self.settings):
            research, status = "Research is off. Switch it on under Configuration, General.", "Off"
        elif not self.built(services.IMAGE["swift"]):
            research, status = "The worker image is not built. Build it under Images.", "Not built"
        elif not self.running(services.SERVICE["runner"]):
            research, status = "The job runner is stopped. Start it in the Overview.", "Stopped"
        return {"online": self.settings.online, "mode": "online" if self.settings.online else "offline",
                "chat": entry(services.SERVICE["webui"], "", "Chat"),
                "insight": entry(services.SERVICE["openlit"], "openlit.enabled", "Insight"),
                "research": {"available": research is None, "reason": research, "status": status},
                "models": {"available": True, "reason": None}, "command": command, "guard": True}

    # --- Configuration ---
    # What a switch of the General section shows beside it: its service, or the image that is being built.
    def switch_state(self, key: str, building: Sequence[str]) -> tuple[str | None, str]:
        if key not in SWITCHES:
            return None, "muted"
        chosen = [services.SERVICE[name] for name in SWITCHES[key]]
        images = [SWITCH_IMAGES[key]] if key in SWITCH_IMAGES else [service.image for service in chosen]
        if self.texts.get(key) != "true":
            return "Off", "muted"
        if busy := [services.IMAGE[name].name for name in images if name in building]:
            return f"Building {' and '.join(busy)}", "accent"
        if not all(self.built(services.IMAGE[name]) for name in images):
            return "Image not built", "warn"
        if key == "searxng.enabled" and not self.settings.online:
            return "Local network only", "muted"
        if not chosen:
            return "Ready", "ok"
        states = [self.state(service)[0] for service in chosen]
        state = next((name for name in ("missing", "stopped", "unhealthy", "starting", "paused") if name in states), "running")
        return LABELS[state], {"running": "ok", "starting": "accent", "paused": "muted", "stopped": "muted"}.get(state, "warn")

    def configuration(self, building: Sequence[str]) -> dict:
        defaults, applied, pending = self.defaults(), self.store.applied(), self.store.pending()
        report = lotse.report(Path(self.scope.project_dir), self.settings)
        sections = []
        for section in controls.SECTIONS:
            rows = []
            for row in section.rows:
                value = self.texts.get(row.key, defaults[row.key])
                entry = {"key": row.key, "label": row.label, "help": row.help, "kind": row.kind, "value": value,
                         "default": defaults[row.key], "applied": applied.get(row.key, value), "state": None, "tone": "muted"}
                if row.group:
                    entry["group"] = row.group
                if row.depends:
                    entry["depends"] = row.depends
                if row.choices:
                    entry["choices"] = list(row.choices)
                if section.id == "general":
                    entry["state"], entry["tone"] = self.switch_state(row.key, building)
                if (backend := report["backends"].get(lotse.BACKEND_KEYS.get(row.key, ""))) is not None:
                    # A training backend of Lotse shows its state's sentence, also while its switch is off.
                    entry["state"] = backend["reason"]
                    entry["tone"] = "ok" if backend["state"] == "ready" else "muted" if backend["state"] == "off" else "warn"
                rows.append(entry)
            sections.append({"id": section.id, "title": section.title, "help": section.help, "switch": section.switch,
                             "enabled": section.switch is None or self.texts.get(section.switch) == "true",
                             "recreates": [services.SERVICE[name].name for name in section.services], "settings": rows})
        # Lotse's release and the administrator's plugins, with the reason why each broken plugin is left out (LTS-3).
        return {"sections": sections, "pending": [name for name in pending if name in controls.ROWS],
                "lotse": report}

    # What this release ships, beside every setting.
    def defaults(self) -> dict[str, str]:
        return config.layer_texts(assets.config_dir(), system=self.scope.system_mode)

    # The image pins that differ from those that this release ships: offered (new), own or kept.
    def pins(self) -> dict:
        defaults = self.defaults()
        return {"release": assets.release_version(),
                "report": pins.report({**defaults, **self.texts}, defaults, self.store.facts())}

    # Which settings cannot be saved, and what saving and applying them would do.
    def check(self, changes: dict[str, str]) -> dict:
        try:
            changed = controls.check_changes(changes, self.scope.load, self.texts)
        except controls.SettingError as exc:
            return {"errors": exc.errors, "recreates": [], "builds": []}
        return {"errors": {}, "recreates": controls.recreated(list(changed)),
                "builds": [image.name for image in self.builds({**self.texts, **changed})]}

    # The images that the running services need after these settings apply and that this host lacks or that change.
    def builds(self, texts: dict[str, str]) -> list[services.Image]:
        before, after = self.scope.load(self.store.applied()), self.scope.load(texts)
        return [image for image in services.needed_images(after) if not self.built(image)
                or any(getattr(before, name) != getattr(after, name) for name in image.build_fields)
                and not (image.id == "swift" and self.variant_ready(after))]

    # Whether the worker variant of these settings is on this host, built from the base that they name.
    def variant_ready(self, settings: config.Settings) -> bool:
        found = self.engine.image(training.variant_image_name(self.namespace, settings.swift_mode))
        return found is not None and training.is_variant((found.get("Config") or {}).get("Labels"), settings)

    # The variants of the worker image: loaf/swift is the one in use, and each keeps a tag of its own.
    def variants(self, building: bool) -> list[dict]:
        current = self.engine.image(training.image_name(self.namespace))
        labels = ((current or {}).get("Config") or {}).get("Labels") or {}
        used = labels.get(training.VARIANT_LABEL, self.settings.swift_mode) if current else self.settings.swift_mode
        entries = []
        for variant, note in VARIANT_NOTES.items():
            found = self.engine.image(training.variant_image_name(self.namespace, variant)) or (
                current if variant == used else None)
            keeper = self.image_user(services.IMAGE["swift"], [found["Id"]]) if found else None
            entries.append({
                "id": variant, "note": note, "active": current is not None and variant == used,
                "state": "building" if building and variant == self.settings.swift_mode else "ready" if found else "missing",
                "ready": self.variant_ready(replace(self.settings, swift_mode=variant)),
                "size": found["Size"] if found else None,
                "time": utc((found.get("Metadata") or {}).get("LastTagTime") or found["Created"]) if found else None,
                "delete": found is not None and keeper is None, "reason": keeper})
        return entries

    # --- Images ---
    def images(self, building: Sequence[str] = ()) -> dict:
        defaults = self.scope.load(self.defaults())
        report = self.pins()["report"]
        entries = []
        for image in services.IMAGES:
            found = [self.engine.image(tag) for tag in image.tags(self.namespace)]
            ready = all(found)
            base = services.base_field(image, self.settings)
            shipped = services.base_field(image, defaults) if base else None
            # An image without a base (MCPO) is pinned by its one release; another one lists its releases beside the base.
            versioned = base is None and bool(image.versions)
            versions = [{"key": lock.id, "label": lock.label, "value": getattr(self.settings, lock.field),
                         "shipped": getattr(defaults, lock.field),
                         "changed": getattr(self.settings, lock.field) != getattr(defaults, lock.field)}
                        for lock in (packagelocks.LOCKS[name] for name in image.locks)]
            keeper = self.image_user(image, [entry["Id"] for entry in found if entry])
            times = [(entry.get("Metadata") or {}).get("LastTagTime") or entry["Created"] for entry in found if entry]
            entries.append({
                "id": image.id, "name": image.name, "reference": versions[0]["value"] if versioned else getattr(self.settings, base) if base else image.images[0],
                "digest": f"sha256:{getattr(self.settings, f'{base}_hash')}" if base else None,
"pinnable": base is not None or bool(versions), "versioned": versioned, "versions": versions,
                "changed": any(entry["changed"] for entry in versions) or base is not None
                and any(getattr(self.settings, name) != getattr(defaults, name) for name in (base, f"{base}_hash")),
                "shipped": versions[0]["shipped"] if versioned else getattr(defaults, shipped) if shipped else None,
                # The images of one family share their layers: the largest is close to what the family takes.
                "size": max((entry["Size"] for entry in found if entry), default=None), "time": max((time for time in map(utc, times) if time), default=None),
                "state": "building" if image.id in building else "ready" if ready else "missing",
                "needed": image.needed(self.settings), "delete": any(found) and keeper is None, "reason": keeper,
                "pins": [{key: entry[key] for key in ("field", "label", "current", "shipped", "state")}
                         for entry in report if entry["image"] == image.id],
                **({"variants": self.variants(image.id in building)} if image.id == "swift" else {})})
        leftovers = self.leftovers()
        cache = self.engine.build_cache()
        return {"images": entries, "untagged": {"count": len(leftovers["images"]), "size": leftovers["images_freed"]},
                "cache": {"size": sum(entry["Size"] for entry in cache), "reclaimable": leftovers["cache_freed"]},
                "online": self.settings.online}

    # What `images.clean` and `cache.clean` remove, with the disk space that they really free: a layer that another
    # image or a build cache record of an image still uses stays.
    def leftovers(self) -> dict:
        dangling = self.engine.dangling_images(self.namespace)
        # Docker keeps the image of a container, also a stopped one.
        used = {entry["ImageID"] for entry in self.engine.containers()}
        removed = [entry for entry in dangling if entry["Id"] not in used]
        gone = {entry["Id"] for entry in removed}
        kept: set[str] = set()
        for entry in self.engine.all_images() if removed else ():
            if entry["Id"] not in gone:
                kept.update(self.engine.layers(entry["Id"]))
        images, freed = [], {}
        for entry in removed:
            layers = self.engine.layers(entry["Id"])
            shared = min(entry["Size"], sum(size for digest, size in layers.items() if digest in kept))
            freed.update({digest: size for digest, size in layers.items() if digest not in kept})
            images.append({"id": entry["Id"], "created": utc(entry.get("Created")), "size": entry["Size"],
                           "unique": entry["Size"] - shared, "shared": shared, "origin": image_origin(entry)})
        cache = [{"id": entry["ID"], "type": entry.get("Type", ""), "description": entry.get("Description", ""),
                  "size": entry["Size"], "shared": bool(entry.get("Shared")), "in_use": bool(entry["InUse"]),
                  "last_used": utc(entry.get("LastUsedAt")), "reclaimable": True}
                 for entry in self.engine.build_cache() if not entry["InUse"]]
        # A record that shares its data with an image frees nothing while the image stays.
        return {"images": sorted(images, key=lambda entry: -entry["unique"]), "images_freed": sum(freed.values()),
                "cache": sorted(cache, key=lambda entry: -entry["size"]),
                "cache_freed": sum(entry["size"] for entry in cache if not entry["shared"])}

    # Why an image cannot be deleted: Luntu needs its own, and Docker keeps one that a container uses.
    def image_user(self, image: services.Image, identifiers: Sequence[str]) -> str | None:
        if image.id == "luntu":
            return "Luntu runs on it"
        users = [entry for entry in self.engine.containers() if entry["ImageID"] in identifiers]
        return f"{self.user_name(users[0])} uses it" if users else None

    # What a container is for people: a service of this deployment, a job, or its name.
    def user_name(self, container: dict) -> str:
        labels = container.get("Labels") or {}
        if labels.get(PROJECT_LABEL) == self.namespace and labels.get(SERVICE_LABEL) in services.BY_NAME:
            return services.BY_NAME[labels[SERVICE_LABEL]].name
        if training.NAMESPACE_LABEL in labels:
            return "A running job"
        return (container.get("Names") or ["/a container"])[0].lstrip("/")

    # --- Volumes ---
    # The key of one of this deployment's volumes, or None for a volume of something else.
    def volume_key(self, volume: dict) -> str | None:
        key = volume["Name"].removeprefix(f"{self.namespace}-")
        labels = volume.get("Labels") or {}
        ours = labels.get(PROJECT_LABEL) == self.namespace or labels.get(transfer.WORKSPACE_PROJECT_LABEL) == self.namespace
        return key if ours and key != volume["Name"] and key in VOLUMES else None

    def volumes(self) -> list[dict]:
        found = {key: volume for volume in self.engine.volumes() if (key := self.volume_key(volume))}
        entries = []
        for key, (name, _) in VOLUMES.items():
            if not (volume := found.get(key)):
                continue
            users = list(dict.fromkeys(self.user_name(entry) for entry in self.engine.containers() for mount in entry["Mounts"]
                                       if mount.get("Type") == "volume" and mount.get("Name") == volume["Name"]))
            reason = "It holds the settings and secrets of loaf" if key == luntu.VOLUME else \
                f"{', '.join(users)} {'uses' if len(users) == 1 else 'use'} it" if users else None
            size = (volume.get("UsageData") or {}).get("Size", -1)
            entries.append({"id": key, "volume": volume["Name"], "name": name, "size": size if size >= 0 else None,
                            "time": utc(volume["CreatedAt"]), "driver": volume["Driver"], "mountpoint": volume["Mountpoint"],
                            "used_by": users, "delete": reason is None, "reason": reason})
        return entries

    # --- Secrets ---
    def secrets(self) -> list[dict]:
        times, sealed = self.store.secret_times(), self.store.vault() is not None
        source = self.store.facts().get(store.EXPORT_ACCOUNT)
        account = self.store.account(source) if source else None
        former = sorted((name for name in times if store.FORMER_PASSWORD.fullmatch(name)), key=lambda name: times[name], reverse=True)
        listed = [*used_secrets(self.settings), *(present(luntu.secret(name)) for name in former)]
        return [{"id": secret.id, "name": secret.name, "help": secret.help, "stored": secret.id in times,
                 "renew": secret.renewable,
                 **({"derived": account["name"] if account else None} if secret.id == store.EXPORT_PASSWORD else {}),
                 **({"former": True} if secret.former else {}),
                 "time": times.get(secret.id), "sealed": sealed and secret.id in times}
                for secret in listed if secret.id in times or secret.id != accounts.FIRST_PASSWORD]

    # --- Models ---
    # The model list of the settings folder, with the models that loaf ships or the administrator listed.
    def default_models(self) -> models.ModelSet:
        listed = self.settings.models_file
        path = config.select_file(self.scope.layer_dirs, listed) if listed else \
            config.select_file(self.scope.layer_dirs, "models.ini")
        return models.read(path)

    def models(self) -> dict:
        error = None
        try:
            found = self.inventory()
        except EngineError as exc:
            found, error = {"chat": [], "research": []}, str(exc)
        try:
            listed = self.default_models()
            problem = None
        except (OSError, models.ModelError) as exc:
            listed, problem = models.ModelSet(), str(exc)
        missing = models.mark_defaults(found, listed)
        error = error or problem
        if error:
            missing = []
        return {**found, "missing_defaults": missing, "online": self.settings.online, "error": error}

    # Read the model volumes in a container of Luntu's image without a network; inventory.py is what runs there.
    def inventory(self) -> dict:
        volumes = {volume["Name"] for volume in self.engine.volumes()}
        try:
            return inventory.read_volumes(own_image(self.engine), self.namespace, volumes)
        except OSError as exc:
            raise EngineError(str(exc)) from exc


# The image that this process runs on, so that helpers match the running Luntu even after a build.
def own_image(engine: Engine) -> str:
    return engine.get(f"/containers/{socket.gethostname()}/json", keep=3600)["Image"]


# The secrets that a deployment with these settings uses (CFG-7, CTL-9).
def used_secrets(settings: config.Settings) -> list[luntu.Secret]:
    unused = set()
    if not insight.enabled(settings, "openlit"):
        unused |= {"openlit-password", "openlit-clickhouse", "openlit-session"}
    if not settings.terminal_server_enabled:
        unused.add("terminal-key")
    return [secret for secret in luntu.SECRETS if secret.id not in unused]
