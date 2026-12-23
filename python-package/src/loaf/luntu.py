"""Luntu's place in a deployment: its volume with the settings database and the secrets, its image and its services.

Luntu always runs (CTL-1). Its first start creates the settings database from the internal luntu.ini seed; from then on
loaf reads settings and secrets there. Inside the command guard loaf opens the database itself, on the host a disposable
read-only or writable container of the Luntu image answers (store.RemoteStore). There is no host-side settings copy.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
import re
import secrets as random
import shutil
import socket
import subprocess
from typing import Mapping, Sequence

from . import accounts, assets, config, insight, setup, store, training
from .deployment import GATE_SERVICE, GUARD_SERVICE, LUNTU_PROFILE, RUNNER_SERVICES, Step, UI_SERVICE

IMAGE = "loaf/luntu"
VOLUME = "luntu"
# The user of Luntu's web app, its gate and the helpers that read the database from the host.
USER = 1000
# Luntu itself. The runner belongs to it too, but the Overview can stop it alone.
SERVICES = (GUARD_SERVICE, UI_SERVICE, GATE_SERVICE)
ALL_SERVICES = (*SERVICES, *RUNNER_SERVICES)
SOCKET = "/var/run/docker.sock"
# What the guard passes to every loaf command that it starts: the options that select this deployment.
ARGUMENTS = "LOAF_GUARD_ARGUMENTS"


class LuntuError(RuntimeError):
    """Luntu, its image or its settings database cannot be used."""


# --- Secrets (CFG-5, CTL-9) ---
@dataclass(frozen=True)
class Secret:
    """One secret of the deployment: what it is for and the services (services.SERVICES) that must start again with a
    new value."""
    id: str
    name: str
    help: str
    services: tuple[str, ...] = ()

    def new(self) -> str:
        return accounts.new_password() if self.id == accounts.FIRST_PASSWORD else random.token_hex(32)


SECRETS = (
    Secret("openlit-password", "OpenLIT password", f"Sign-in of {insight.OPENLIT_ACCOUNT}", ("openlit",)),
    Secret("openlit-clickhouse", "ClickHouse password", "OpenLIT to its database", ("clickhouse", "openlit")),
    Secret("openlit-session", "OpenLIT session key", "Signs OpenLIT sign-ins", ("openlit",)),
    Secret("terminal-key", "Terminal server key", "Open WebUI to the terminal server", ("terminal", "webui")),
    Secret(accounts.FIRST_PASSWORD, f"First password of {accounts.FIRST_ACCOUNT}",
           "Sign-in to Luntu, until the account changes it"),
    Secret("luntu-signing-key", "Luntu signing key", "Sign-in gate to Luntu", ("luntu",)),
    Secret("luntu-runner-key", "Luntu runner key", "Luntu to the training runner", ("luntu", "runner")),
    Secret("luntu-guard-key", "Luntu guard key", "Luntu to the command guard", ("luntu",)),
    Secret("luntu-gate-key", "Sign-in gate key", "Sign-in gate to the command guard", ("luntu",)),
    Secret("luntu-actor-key", "Luntu actor key", "Sign-in gate to the command guard and runner", ("luntu",)),
)
SECRET = {secret.id: secret for secret in SECRETS}
# The secrets that a service reads as files, by the folder that only this service mounts at /run/secrets.
SECRET_FILES = {
    "terminal": {"terminal-server-key": "terminal-key"},
    "luntu": {"research-ui-signing": "luntu-signing-key", "luntu-runner-key": "luntu-runner-key",
              "luntu-guard-key": "luntu-guard-key"},
    "runner": {"luntu-runner-key": "luntu-runner-key", "luntu-actor-key": "luntu-actor-key"},
    "gate": {"research-ui-signing": "luntu-signing-key", "luntu-guard-key": "luntu-gate-key",
             "luntu-actor-key": "luntu-actor-key"},
    "guard": {name: name for name in ("luntu-guard-key", "luntu-gate-key", "luntu-actor-key")},
    "openlit": {name: name for name in ("openlit-password", "openlit-clickhouse", "openlit-session")},
    "clickhouse": {"openlit-clickhouse": "openlit-clickhouse"},
}


# --- The deployment that the guard and loaf share ---
@dataclass(frozen=True)
class Deployment:
    """The project and namespace that the settings database belongs to, and what it holds."""
    project: Path
    config_dir: Path
    namespace: str
    # The loaf options that select this deployment again, for the guard.
    arguments: tuple[str, ...] = ()
    # The system layer of the settings, which the guard reads too.
    system_dir: Path | None = None
    # The backup folder, which the guard mounts at its own path (CTL-14).
    backup_dir: Path | None = None
    facts: Mapping[str, str] = field(default_factory=dict)

    # The folder that exists to be mounted: the configured one, else exports/ of the data directory, which loaf creates.
    def backup_folder(self) -> Path:
        for folder in (self.backup_dir, assets.storage_dir(self.project) / "exports"):
            if folder is None:
                continue
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            return folder
        return self.project

    # The variables of Luntu's services. No secret is among them: services read theirs from SECRET_FILES.
    def variables(self) -> dict[str, str]:
        owner = self.project.stat() if self.project.is_dir() else None
        return {
            "LOAF_PROJECT_DIR": str(self.project),
            "LOAF_CONFIG_DIR": str(self.config_dir if self.config_dir.is_dir() else self.project),
            "LOAF_BACKUP_DIR": str(self.backup_folder()),
            "LOAF_GUARD_USER": f"{owner.st_uid}:{owner.st_gid}" if owner else f"{USER}:{USER}",
            "LOAF_GUARD_DOCKER_GROUP": self.facts.get("docker_group", "0"),
            ARGUMENTS: json.dumps(list(self.arguments)),
            **({"LOAF_SYSTEM_DIR": str(self.system_dir)} if self.system_dir else {}),
        }


def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


def volume_name(namespace: str) -> str:
    return f"{namespace}-{VOLUME}"


# Whether this process runs in the command guard, which mounts the database itself.
def in_guard() -> bool:
    return store.ENVIRONMENT in os.environ


# Whether this process can see a path of the host: the guard mounts only the project and its settings folders.
def visible(project: Path, path: Path) -> bool:
    return not in_guard() or path.is_relative_to(project)


# Settings read from the Luntu backend, cached for one CLI process and cleared after a write.
_SETTINGS_CACHE: dict[tuple[str, str], dict[str, str] | None] = {}


def clear_settings_cache(project: Path | None = None, namespace: str | None = None) -> None:
    if project is None:
        _SETTINGS_CACHE.clear()
        _UNREADABLE.clear()
    else:
        key = (str(Path(project).resolve()), namespace or config.DEPLOYMENT)
        _SETTINGS_CACHE.pop(key, None)
        _UNREADABLE.pop(key, None)


class DockerUnreachable(LuntuError):
    """Docker did not say whether the deployment has a settings database."""


# Why this process works without the settings of a database that exists, for the commands that repair or inspect.
_UNREADABLE: dict[tuple[str, str], str] = {}


# Use the seed defaults for the rest of this process, because the settings database cannot be read.
def use_defaults(project: Path, namespace: str, reason: str) -> None:
    key = (str(Path(project).resolve()), namespace)
    _SETTINGS_CACHE[key], _UNREADABLE[key] = None, reason


def unreadable(project: Path, namespace: str) -> str | None:
    return _UNREADABLE.get((str(Path(project).resolve()), namespace))


# Whether the deployment has its volume. A host without the Docker CLI has none; a daemon that does not answer is an
# error, because its volumes may hold a deployment.
def volume_exists(project: Path, namespace: str) -> bool:
    try:
        result = subprocess.run(["docker", "volume", "ls", "--quiet", "--filter", f"name=^{re.escape(volume_name(namespace))}$"],
                                cwd=project, check=False, capture_output=True, text=True)
    except OSError:
        return False
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise DockerUnreachable("Docker does not answer, so loaf cannot tell whether this deployment has a settings database: "
                                + (lines[0] if lines else f"docker ended with {result.returncode}"))
    return volume_name(namespace) in result.stdout.split()


# The stored settings by name, such as ollama.context_length, or None while the deployment has no database.
def stored_settings(project: Path, namespace: str) -> dict[str, str] | None:
    key = (str(Path(project).resolve()), namespace)
    if key in _SETTINGS_CACHE:
        return _SETTINGS_CACHE[key]
    if in_guard():
        result = open_store(project, namespace).settings()
    elif not volume_exists(project, namespace):
        result = None
    else:
        try:
            result = remote(project, namespace, readonly=True).stored()
        except store.StoreError as exc:
            if str(exc) != "unknown method":
                raise
            # Images built before the read-only probe only expose the writable settings method.
            result = remote(project, namespace).settings()
        except LuntuError:
            # Without the image, name the command that builds it instead of Docker's error.
            require_image(namespace, project)
            raise
    _SETTINGS_CACHE[key] = result
    return result


# The INI snapshot of the database settings that an export carries in config/settings.ini.
def settings_text(namespace: str, settings: Mapping[str, str]) -> str:
    sections: dict[str, list[str]] = {}
    for name, value in sorted(settings.items()):
        section, _, key = name.rpartition(".")
        sections.setdefault(section, []).append(f"{key} = {value}")
    header = f"# Settings of the deployment {namespace} from its settings database in the Docker volume {volume_name(namespace)}.\n"
    return header + "".join(
        f"\n[{section}]\n" + "\n".join(lines) + "\n" for section, lines in sections.items())


# Save settings in the database. With applied, the running services already use them.
def save_settings(project: Path, namespace: str, changes: Mapping[str, str], *, applied: bool = False) -> None:
    target = open_store(project, namespace)
    try:
        target.save(changes, applied=applied)
        clear_settings_cache(project, namespace)
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()


def image_exists(namespace: str, project: Path) -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", image_name(namespace)], cwd=project, check=False,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def require_image(namespace: str, project: Path) -> None:
    if not image_exists(namespace, project):
        raise LuntuError(f"The image {image_name(namespace)} is missing. Build it with 'loaf build luntu', or import an "
                         "export that holds it.")


# The options of a disposable container of the Luntu image without a network. Docker keeps no log of it, because its
# output can hold a secret.
HELPER = ("docker", "run", "--rm", "--interactive", "--pull", "never", "--log-driver", "none", "--network", "none",
          "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--user", f"{USER}:{USER}")


# The database and the services' folders from the host: each call is one container that mounts nothing but Luntu's volume.
def remote(project: Path, namespace: str, *, readonly: bool = False, image: str | None = None) -> store.RemoteStore:
    image = image or image_name(namespace)
    mount = f"{volume_name(namespace)}:/luntu" + (":ro" if readonly else "")

    def call(request: dict):
        result = subprocess.run(
            [*HELPER, "--volume", mount, "--env", f"{store.ENVIRONMENT}={store.DATABASE}",
             "--workdir", "/opt/loaf", "--entrypoint", "python3", image, "-m", "loaf.store"],
            cwd=project, input=json.dumps(request), capture_output=True, text=True, check=False)
        try:
            answer = json.loads(result.stdout)
        except ValueError:
            lines = result.stderr.strip().splitlines()
            raise LuntuError("Cannot read the settings database: "
                             + (lines[-1] if lines else f"the helper ended with {result.returncode}")) from None
        if answer.get("error") == "unknown method" and request["method"] != "stored":
            raise LuntuError(f"The image {image} is older than this loaf and cannot do this. Nothing was changed. Build it "
                             "again with 'loaf build luntu', then run 'loaf run'.")
        if answer.get("kind") == "password":
            raise store.WrongPassword(answer["error"])
        if "error" in answer:
            raise store.StoreError(answer["error"])
        return answer["answer"]

    return store.RemoteStore(call)


def open_store(project: Path, namespace: str) -> store.Store | store.RemoteStore:
    return store.Store(os.environ[store.ENVIRONMENT]) if in_guard() else remote(project, namespace)


# The database together with the services' folders. The command guard mounts no folder but its own, so there a container
# of the guard's own image does it, like from the host.
def file_store(project: Path, namespace: str) -> store.RemoteStore:
    return remote(project, namespace, image=own_image(project) if in_guard() else None)


# The image that this container runs on: helpers match the running Luntu even after a build.
def own_image(project: Path) -> str:
    result = subprocess.run(["docker", "container", "inspect", "--format", "{{.Image}}", socket.gethostname()], cwd=project,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise LuntuError("The command guard cannot find its own image: " + result.stderr.strip())
    return result.stdout.strip()


# Copy a host file into Luntu's ledger folder, which the guard does not mount.
def stage_file(project: Path, namespace: str, source: Path, relative: str) -> None:
    with source.open("rb") as content:
        result = subprocess.run(
            [*HELPER, "--volume", f"{volume_name(namespace)}:/luntu", "--entrypoint", "sh", own_image(project), "-c",
             'umask 007; mkdir -p "${1%/*}" && cat > "$1" || { rm -f "$1"; exit 1; }', "sh", f"/luntu/ledger/{relative}"],
            cwd=project, stdin=content, capture_output=True, text=True, check=False)
    if result.returncode:
        raise OSError((result.stderr.strip().splitlines() or [f"the helper ended with {result.returncode}"])[-1])


# An insight image from before the secret files would start without its passwords (CFG-5).
SECRETS_LABEL = "loaf.secrets"


def require_openlit_image(project: Path, namespace: str) -> None:
    image = f"loaf/insight-openlit:{config.namespace_name(namespace) or 'latest'}"
    label = f'{{{{index .Config.Labels "{SECRETS_LABEL}"}}}}'
    result = subprocess.run(["docker", "image", "inspect", "--format", label, image], cwd=project,
                            capture_output=True, text=True, check=False)
    if not result.returncode and result.stdout.strip() != "files":
        raise LuntuError(f"The image {image} is older than this loaf and would start without its password. Build it again "
                         "with 'loaf build openlit'.")


# A command guard from before the secret files reads its keys from the database: encrypting them would lock Luntu out.
def require_current_guard(project: Path, namespace: str) -> None:
    filters = (f"label=com.docker.compose.project={namespace}", f"label=com.docker.compose.service={GUARD_SERVICE}")
    result = subprocess.run(["docker", "ps", "--quiet", *(part for entry in filters for part in ("--filter", entry))],
                            cwd=project, capture_output=True, text=True, check=False)
    for identifier in result.stdout.split():
        mounts = subprocess.run(["docker", "container", "inspect", "--format", "{{range .Mounts}}{{.Destination}} {{end}}",
                                 identifier], cwd=project, capture_output=True, text=True, check=False)
        if "/run/secrets" not in mounts.stdout.split():
            raise LuntuError("Luntu still runs in the containers of an earlier release. Nothing was changed. Update them with "
                             "'loaf run luntu', then try again.")


# Whether the deployment has its settings database.
def has_store(project: Path, namespace: str) -> bool:
    return in_guard() or stored_settings(project, namespace) is not None


# --- The first start ---
# Apply the passwordless accounts that a restored luntu volume carries to the live settings database. Without a
# database yet, the first start imports them through fill().
def restore_accounts(project: Path, namespace: str, by: str | None = None) -> None:
    target = open_store(project, namespace)
    try:
        if not target.accounts():
            return
        try:
            entries = target.imported_accounts()
        except (OSError, ValueError) as exc:
            raise LuntuError(f"The restored account list cannot be read: {exc}") from None
        if not isinstance(entries, list) or not entries:
            raise LuntuError("The restored account list is empty or invalid.")
        cleaned, seen = [], set()
        for entry in entries:
            if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                    or not accounts.NAME.fullmatch(entry["id"]) or entry["id"] in seen
                    or not isinstance(entry.get("name"), str) or not isinstance(entry.get("permissions"), list)):
                raise LuntuError("The restored account list is invalid.")
            try:
                name = accounts.check_name(entry["name"])
                permissions = accounts.check_permissions(entry["permissions"])
            except accounts.AccountError as exc:
                raise LuntuError(f"The restored account list is invalid: {exc}") from None
            seen.add(entry["id"])
            cleaned.append({"id": entry["id"], "name": name, "permissions": permissions})
        key = target.vault()
        if key and in_guard():
            # Only the host may drop this account, because that ends the encryption (CFG-9): from Luntu it stays as it is.
            kept = next(entry for entry in target.accounts() if entry["id"] == key["account"])
            others = [entry for entry in cleaned if entry["id"] != kept["id"]]
            if any(entry["name"] == kept["name"] for entry in others):
                raise LuntuError(f"The export gives the name {kept['name']} to another account than the one whose password "
                                 "encrypts the secrets. Import it on the host with 'loaf import'.")
            if {field: kept[field] for field in ("id", "name", "permissions")} not in cleaned:
                print(f"Kept the account {kept['name']} as it is: its password encrypts the secrets.", flush=True)
            report_held(target.restore_accounts([*others, kept], accounts.NO_ACCOUNT, by=by))
            return
        # Dropping the account that encrypted the secrets needs their values from the services' folders.
        report_held((file_store(project, namespace) if key else target).restore_accounts(
            cleaned, accounts.NO_ACCOUNT, SECRET_FILES, by=by))
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()


# Issue 31: say which administrators a restore kept because no restored administrator can sign in yet.
def report_held(answer) -> None:
    held = [entry["name"] for entry in (answer or {}).get("held", [])] if isinstance(answer, dict) else []
    if held:
        print(f"Kept the administrator{'s' if len(held) > 1 else ''} {', '.join(held)} with "
              f"{'their passwords' if len(held) > 1 else 'its password'}: no restored administrator can sign in yet. "
              "Set a password for a restored administrator with 'loaf research ui-account NAME' or in Luntu's account "
              f"panel; then {', '.join(held)} follow{'' if len(held) > 1 else 's'} the export and "
              f"{'are' if len(held) > 1 else 'is'} removed if the export does not hold "
              f"{'them' if len(held) > 1 else 'it'}.", flush=True)


# Fill what the database lacks: settings from the files, new secrets, the accounts of an import, whose owners need a new
# password, and the first account. Returns the first password when this start created it.
def fill(target, texts: Mapping[str, str]) -> str | None:
    known = target.snapshot()
    missing = {secret.id: secret.new() for secret in SECRETS
               if secret.id != accounts.FIRST_PASSWORD and secret.id not in known["secrets"]}
    people, password = [], None
    if not target.accounts():
        people = [{"id": entry["id"], "name": accounts.check_name(entry["name"]), "hash": accounts.NO_ACCOUNT, "blocked": True,
                   "permissions": [item for item in entry["permissions"] if item in accounts.ALL]}
                  for entry in target.imported_accounts()]
        first = next((entry for entry in people if entry["id"] == accounts.FIRST_ACCOUNT), None)
        if first is None:
            first = {"name": accounts.FIRST_ACCOUNT}
            people.append(first)
        password = missing[accounts.FIRST_PASSWORD] = accounts.new_password()
        first.update(hash=accounts.hash_password(password), permissions=list(accounts.ALL), blocked=False)
    target.fill({name: value for name, value in texts.items() if name not in known["settings"]}, missing, people)
    return password


# Create the folders of Luntu's volumes with their owners and report the group of the host's Docker socket.
# One root container without a network does it, and only with the capabilities for that.
PREPARE = """set -eu
cd /luntu
mkdir -p settings ledger {secrets}
chown 1000:1000 . settings ledger secrets secrets/*
chmod 0771 .; chmod 2770 settings ledger; chmod 2775 secrets secrets/*
chmod 0660 settings/loaf.db* 2>/dev/null || true
mkdir -p /runs/{runs} /runs/{exports} /models/hub
chown 1000:1000 /runs /runs/{runs} /runs/{exports}
chown -R 1000:1000 /models
cd /datasets
rm -rf samples .samples.sha256
mkdir -p hub; chown 1000:1000 . hub
stat -c %g {socket}
""".replace("{secrets}", " ".join(f"secrets/{service}" for service in SECRET_FILES)).replace(
    "{runs}", training.UI_FOLDER).replace("{exports}", training.EXPORTS_FOLDER).replace("{socket}", SOCKET)


def prepare_volumes(project: Path, namespace: str, *, verbose: int = 0) -> str:
    """Prepare Luntu's volumes and return the group ID of the Docker socket as containers see it."""
    from .transfer import ensure_compose_volume

    mounts = {VOLUME: "/luntu", training.VOLUME: "/runs", "models-research": "/models", training.DATASETS_VOLUME: "/datasets"}
    for key in mounts:
        ensure_compose_volume(project, namespace, key)
    command = [*training.base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
               "--cap-add", "FSETID",
               *(option for key, path in mounts.items() for option in ("--volume", f"{namespace}-{key}:{path}")),
               "--volume", f"{SOCKET}:{SOCKET}", "--entrypoint", "sh", image_name(namespace), "-c", PREPARE]
    result = training.run(command, project, verbose=verbose, what="Preparing Luntu's volumes",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return result.stdout.decode().split()[-1]


@dataclass(frozen=True)
class Prepared:
    """The database's content after a start's preparation, and the first password when this start created the account."""
    settings: config.Settings
    deployment: Deployment
    password: str | None


def prepare(deployment: Deployment, settings: config.Settings, layer_dirs: Sequence[Path], texts: Mapping[str, str], *,
            reload, changes: Mapping[str, str] | None = None, verbose: int = 0) -> Prepared:
    """Everything that must exist before Luntu's containers start: volumes, database, secret files and folders.

    reload builds the Settings from the stored texts; changes are settings that this command sets, such as the mode."""
    project, namespace = deployment.project, deployment.namespace
    require_image(namespace, project)
    training.ensure_sources_dir(project, settings)
    group = prepare_volumes(project, namespace, verbose=verbose)
    target = open_store(project, namespace)
    # An older image does not know encrypted secrets: this refuses it before the database or a file changes.
    target.vault()
    password = fill(target, texts)
    if changes:
        target.save(changes, applied=True)
    target.set_facts({"docker_group": group, **deployment.facts})
    file_store(project, namespace).write_files(SECRET_FILES)
    stored = target.snapshot()
    settings = reload(stored["settings"])
    sources = training.ui_sources_dir(project, settings)
    if sources is not None and visible(project, sources) and not sources.is_dir():
        raise LuntuError(f"[luntu] sources_dir {sources} is not a folder.")
    if settings.online:
        training.ensure_online_network(project, namespace)
    clear_settings_cache(project, namespace)
    return Prepared(settings, replace(deployment, facts=stored["facts"]), password)


# The step that starts Luntu, or parts of it, without touching any other service.
def start_step(services: Sequence[str] = ALL_SERVICES, *, wait_timeout: int, recreate: bool = False) -> Step:
    return Step((LUNTU_PROFILE,), ("up", "-d", "--no-build", "--pull", "never", "--no-deps", "--remove-orphans",
                                   *(("--force-recreate",) if recreate else ()), "--wait",
                                   *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), *services),
                f"{'Recreate' if recreate else 'Start'} {'the job runner' if tuple(services) == RUNNER_SERVICES else 'Luntu'}")


# --- The image build ---
# The parts of loaf's own package that the guard needs; the context has real files in place of a checkout's links.
def package_context(project: Path) -> Path:
    """Copy loaf for the Luntu image into the project's cache and return the folder, the build's `loaf` context."""
    target = setup.data_path(project, Path("dist/luntu-package"))
    if target.is_symlink():
        raise LuntuError(f"{target} must not be a link.")
    shutil.rmtree(target, ignore_errors=True)
    root = assets.DATA_DIR.parent

    def unwanted(folder: str, names: list[str]) -> set[str]:
        top = Path(folder) == assets.DATA_DIR
        return {name for name in names if name in ("__pycache__", "node_modules", "build", ".svelte-kit")
                or name.endswith(".pyc") or (top and name in ("docs", "packaging", "README.md"))}

    shutil.copytree(root, target, ignore=unwanted)
    # The guard image has no package metadata: carry the release version for its archive manifests and reports.
    version = assets.release_version()
    if version != "unknown":
        (target / "data" / "version").write_text(version + "\n", encoding="utf-8")
    # The guard runs from the image: it carries the standalone launcher so Luntu's backups include one (CTL-14).
    from . import transfer

    launcher = target / "data/standalone/loaf"
    if not transfer.standalone_executable(launcher):
        try:
            source = transfer.release_executable(project)
        except transfer.TransferError:
            source = None
        if source is not None:
            launcher.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, launcher)
            launcher.chmod(0o755)
    return target
