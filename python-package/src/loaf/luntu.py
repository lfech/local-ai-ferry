"""Luntu's place in a deployment: its volume with the settings database and the secrets, its image and its services.

Luntu always runs (CTL-1). Its first start creates the settings database from the internal luntu.ini seed; from then on
loaf reads settings and secrets there. Inside the command guard loaf opens the database itself, on the host a disposable
read-only or writable container of the Luntu image answers (store.RemoteStore). There is no host-side settings copy.
"""

from __future__ import annotations

from contextlib import suppress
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

from . import accounts, assets, config, dockeraccess, insight, locks, lotse, setup, store, training
from .deployment import GATE_SERVICE, GUARD_PROXY_SERVICE, GUARD_SERVICE, LUNTU_PROFILE, RUNNER_SERVICES, Step, UI_SERVICE

IMAGE = "loaf/luntu"
VOLUME = "luntu"
# The user of Luntu's web app, its gate and the helpers that read the database from the host.
USER = 1000
# Luntu itself. The runner belongs to it too, but the Overview can stop it alone.
SERVICES = (GUARD_SERVICE, UI_SERVICE, GATE_SERVICE)
ALL_SERVICES = (GUARD_PROXY_SERVICE, *SERVICES, *RUNNER_SERVICES)
SOCKET = "/var/run/docker.sock"
# What the guard passes to every loaf command that it starts: the options that select this deployment.
ARGUMENTS = "LOAF_GUARD_ARGUMENTS"

DOCKER_MISSING = ("Docker is not installed, or the command docker is not in PATH. "
                  "Install it with 'loaf setup docker'.")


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

    # The first password belongs to an account, which changes it itself. A former export password is only kept or removed.
    @property
    def renewable(self) -> bool:
        return self.id != accounts.FIRST_PASSWORD and not self.former

    @property
    def former(self) -> bool:
        return self.id != store.EXPORT_PASSWORD and store.is_export_password(self.id)

    def new(self) -> str:
        if self.id == store.EXPORT_PASSWORD:
            return new_export_password()
        return accounts.new_password() if self.id == accounts.FIRST_PASSWORD else random.token_hex(32)


# A random export password that a person writes down and types again: 148 bits in groups, without letters and digits that
# look alike. It follows the rule of every other password (accounts.check_password).
def new_export_password() -> str:
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join(("Loaf", *("".join(random.choice(letters) for _ in range(5)) for _ in range(6))))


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
    Secret(store.EXPORT_PASSWORD, "Export password", "Opens the encrypted exports of this deployment"),
)
SECRET = {secret.id: secret for secret in SECRETS}


# A secret by its name, also a former export password, of which a deployment has any number.
def secret(name: str) -> Secret | None:
    if name in SECRET:
        return SECRET[name]
    return Secret(name, "Former export password", "Opens the exports that were made with it") if store.is_export_password(name) else None


EXPORT_FOLDER = "export"
# loaf's own package for the build of Luntu's image.
PACKAGE_CONTEXT = Path("dist/luntu-package")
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
    # No service mounts this one: an export reads it, also when the secrets in the database are encrypted.
    EXPORT_FOLDER: {store.EXPORT_PASSWORD: store.EXPORT_PASSWORD},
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
            with suppress(OSError):
                return self._prepared(folder)
        # Compose then names the folder that is missing. The project itself is never the writable one.
        return assets.storage_dir(self.project) / "exports"

    # A folder that the guard writes, created for the project's owner, as whom the guard runs.
    def _prepared(self, folder: Path) -> Path:
        missing = not folder.is_dir()
        # Also for a folder that exists: one that this user created with its umask is opened for the shared group, which
        # the guard of the system deployment needs.
        setup.make_directory(folder)
        if missing and os.name != "nt" and os.geteuid() == 0:
            owner = self.project.stat()
            os.chown(folder, owner.st_uid, owner.st_gid)
        return folder

    # What the guard writes in the project besides settings and exports; everything else there is read-only to it, so that
    # it cannot change the code that the owner runs, such as a checkout and its data/.venv (RUI-10).
    def guard_folders(self) -> dict[str, str]:
        storage = assets.storage_dir(self.project)
        folders = {"LOAF_GUARD_STATE_DIR": storage / assets.STATE_FOLDER,
                   "LOAF_GUARD_MODELS_DIR": storage / assets.MODEL_EXPORTS,
                   "LOAF_GUARD_LOGS_DIR": setup.data_path(self.project, Path("dist/logs")),
                   "LOAF_GUARD_CACHE_DIR": setup.data_path(self.project, setup.INSTALL_CACHE),
                   "LOAF_GUARD_BUILD_DIR": setup.data_path(self.project, PACKAGE_CONTEXT)}
        for folder in (*folders.values(), self.config_dir):
            with suppress(OSError):
                self._prepared(folder)
        return {name: str(folder) for name, folder in folders.items()}

    # The variables of Luntu's services. No secret is among them: services read theirs from SECRET_FILES.
    def variables(self) -> dict[str, str]:
        owner = self.project.stat() if self.project.is_dir() else None
        return {
            "LOAF_PROJECT_DIR": str(self.project),
            "LOAF_CONFIG_DIR": str(self.config_dir),
            "LOAF_BACKUP_DIR": str(self.backup_folder()),
            **self.guard_folders(),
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
# The facts about image pins (store.PIN_FACTS) that the same read brought.
_PIN_FACTS_CACHE: dict[tuple[str, str], dict[str, str]] = {}


def clear_settings_cache(project: Path | None = None, namespace: str | None = None) -> None:
    if project is None:
        _SETTINGS_CACHE.clear()
        _PIN_FACTS_CACHE.clear()
        _UNREADABLE.clear()
    else:
        key = (str(Path(project).resolve()), namespace or config.DEPLOYMENT)
        _SETTINGS_CACHE.pop(key, None)
        _PIN_FACTS_CACHE.pop(key, None)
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
        if explained := dockeraccess.problem(result.stderr):
            raise DockerUnreachable(explained)
        lines = result.stderr.strip().splitlines()
        raise DockerUnreachable("Docker does not answer, so loaf cannot tell whether this deployment has a settings database: "
                                + (lines[0] if lines else f"docker ended with {result.returncode}"))
    return volume_name(namespace) in result.stdout.split()


# The stored settings by name, such as ollama.context_length, or None while the deployment has no database.
def stored_settings(project: Path, namespace: str) -> dict[str, str] | None:
    key = (str(Path(project).resolve()), namespace)
    if key in _SETTINGS_CACHE:
        return _SETTINGS_CACHE[key]
    facts: dict[str, str] = {}
    if in_guard():
        result = open_store(project, namespace).settings()
    elif not volume_exists(project, namespace):
        result = None
    else:
        try:
            probed = _probe(project, namespace)
            result, facts = (probed["settings"], probed["facts"]) if probed is not None else (None, {})
        except LuntuError:
            # Without the image, name the command that builds it instead of Docker's error.
            require_image(namespace, project)
            raise
    _SETTINGS_CACHE[key], _PIN_FACTS_CACHE[key] = result, facts
    return result


# The read-only read of the settings with the facts about image pins. Images built before it fall back to the read-only
# settings without facts, and those built before that to the writable settings method.
def _probe(project: Path, namespace: str) -> dict | None:
    try:
        return remote(project, namespace, readonly=True).probe()
    except store.StoreError as exc:
        if str(exc) != "unknown method":
            raise
    try:
        settings = remote(project, namespace, readonly=True).stored()
    except store.StoreError as exc:
        if str(exc) != "unknown method":
            raise
        settings = remote(project, namespace).settings()
    return None if settings is None else {"settings": settings, "facts": {}}


# The facts about image pins (store.PIN_FACTS) of the deployment's database; empty while it has none.
def pin_facts(project: Path, namespace: str) -> dict[str, str]:
    if in_guard():
        target = open_store(project, namespace)
        try:
            facts = target.facts()
        finally:
            close = getattr(target, "close", None)
            if callable(close):
                close()
        return {name: facts[name] for name in store.PIN_FACTS if name in facts}
    if stored_settings(project, namespace) is None:
        return {}
    return dict(_PIN_FACTS_CACHE.get((str(Path(project).resolve()), namespace), {}))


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
        if shutil.which("docker") is None:
            raise LuntuError(DOCKER_MISSING)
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
        if answer.get("error") == "unknown method" and request["method"] not in ("stored", "probe"):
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


# The export passwords of a deployment: the present one, which encrypts new exports, and then the former ones. None at all
# while it has no database or was last started before there was one.
def export_passwords(project: Path, namespace: str) -> list[dict]:
    return file_store(project, namespace).export_passwords(SECRET_FILES) if has_store(project, namespace) else []


def export_password(project: Path, namespace: str) -> str | None:
    return next((entry["value"] for entry in export_passwords(project, namespace) if entry["name"] == store.EXPORT_PASSWORD), None)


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
# Merge the passwordless accounts that a restored luntu volume carries into the live settings database. Without a
# database yet, the first start imports them through fill().
def restore_accounts(project: Path, namespace: str, by: str | None = None, passwords: Mapping | None = None) -> None:
    target = open_store(project, namespace)
    try:
        if not target.accounts():
            return
        try:
            entries = target.imported_accounts()
        except (OSError, ValueError) as exc:
            raise LuntuError(f"The restored account list cannot be read: {exc}") from None
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()
    merge_accounts(project, namespace, entries, by, passwords)


# Check a list of accounts from outside, then merge it (store.merge_accounts).
def merge_accounts(project: Path, namespace: str, entries, by: str | None = None, passwords: Mapping | None = None) -> None:
    # The passwords also go to the services' folders, which only a helper container mounts.
    target = file_store(project, namespace) if passwords else open_store(project, namespace)
    try:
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
        options = {"passwords": dict(passwords), "files": SECRET_FILES} if passwords else {}
        report_merge(target.merge_accounts(cleaned, accounts.NO_ACCOUNT, by=by, **options), passwords is not None)
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()


# What an import did with the accounts, and what is left to do for the new ones.
def report_merge(merged: Mapping[str, Sequence[str]], passwords: bool = False) -> None:
    for names, text in ((merged["added"], "Added with their passwords; those that were blocked stay blocked" if passwords else
                                          "Added, blocked until they get a password with 'loaf research ui-account NAME' or in "
                                          "Luntu's account panel"),
                        (merged["renamed"], "Added under another name, because the name was taken"),
                        (merged["updated"], "Got the permissions of the export"),
                        (merged["kept"], "Kept as they are; an import changes no administrator and makes none")):
        if names:
            print(f"  Accounts: {', '.join(names)}. {text}.", flush=True)


# Fill what the database lacks: settings from the files, new secrets, the accounts of an import, whose owners need a new
# password unless the import brought theirs, and the first account. Returns the first password when this start created it.
def fill(target, texts: Mapping[str, str]) -> str | None:
    known = target.snapshot()
    missing = {secret.id: secret.new() for secret in SECRETS
               if secret.id != accounts.FIRST_PASSWORD and secret.id not in known["secrets"]}
    people, password, held = [], None, None
    if not target.accounts():
        held = target.imported_secrets()
        hashes = held["hashes"] if held else {}
        # The former export passwords of the import come along with the present one.
        missing.update({name: value for name, value in (held["secrets"] if held else {}).items()
                        if name in missing or store.is_export_password(name)})
        people = [{"id": entry["id"], "name": accounts.check_name(entry["name"]),
                   "hash": hashes.get(entry["id"], accounts.NO_ACCOUNT), "blocked": entry["id"] not in hashes,
                   "permissions": [item for item in entry["permissions"] if item in accounts.ALL]}
                  for entry in target.imported_accounts()]
        first = next((entry for entry in people if entry["id"] == accounts.FIRST_ACCOUNT), None)
        if first is None:
            first = {"name": accounts.FIRST_ACCOUNT}
            people.append(first)
        first.update(permissions=list(accounts.ALL), blocked=False)
        if accounts.FIRST_ACCOUNT in hashes:
            # The first password is shown until the account changes it, also after an import.
            if held and accounts.FIRST_PASSWORD in held["secrets"]:
                missing[accounts.FIRST_PASSWORD] = held["secrets"][accounts.FIRST_PASSWORD]
        else:
            password = missing[accounts.FIRST_PASSWORD] = accounts.new_password()
            first["hash"] = accounts.hash_password(password)
    target.fill({name: value for name, value in texts.items() if name not in known["settings"]}, missing, people,
                held["created"] if held else {})
    if held and store.EXPORT_PASSWORD in held["secrets"] and held["export_account"] in held["hashes"]:
        target.set_facts({store.EXPORT_ACCOUNT: held["export_account"]})
    return password


# Create the folders of Luntu's volumes with their owners.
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
""".replace("{secrets}", " ".join(f"secrets/{service}" for service in SECRET_FILES)).replace(
    "{runs}", training.UI_FOLDER).replace("{exports}", training.EXPORTS_FOLDER)
# On the host, the same container reports the group of the Docker socket, as containers see it.
SOCKET_GROUP = f"stat -c %g {SOCKET}\n"


def prepare_volumes(project: Path, namespace: str, *, verbose: int = 0) -> str | None:
    """Prepare Luntu's volumes and return the group ID of the Docker socket as containers see it. The command guard does
    not get the socket: None, and the group that the last start on the host found stays."""
    from .transfer import ensure_compose_volume

    mounts = {VOLUME: "/luntu", training.VOLUME: "/runs", "models-research": "/models", training.DATASETS_VOLUME: "/datasets"}
    for key in mounts:
        ensure_compose_volume(project, namespace, key)
    command = [*training.base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
               "--cap-add", "FSETID",
               *(option for key, path in mounts.items() for option in ("--volume", f"{namespace}-{key}:{path}")),
               *(() if in_guard() else ("--volume", f"{SOCKET}:{SOCKET}")),
               "--entrypoint", "sh", image_name(namespace), "-c", PREPARE + ("" if in_guard() else SOCKET_GROUP)]
    result = training.run(command, project, verbose=verbose, what="Preparing Luntu's volumes",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return None if in_guard() else result.stdout.decode().split()[-1]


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
    if target.vault():
        # A secret that a release adds is written with its copy, because an encrypted one is readable only there.
        for name in set(SECRET) - set(target.snapshot()["secrets"]) - {accounts.FIRST_PASSWORD}:
            file_store(project, namespace).renew_secret(name, SECRET[name].new(), SECRET_FILES)
    password = fill(target, texts)
    if changes:
        target.save(changes, applied=True)
    target.set_facts({**({"docker_group": group} if group else {}), **deployment.facts})
    file_store(project, namespace).write_files(SECRET_FILES)
    stored = target.snapshot()
    settings = reload(stored["settings"])
    sources = training.ui_sources_dir(project, settings)
    if sources is not None and visible(project, sources) and not sources.is_dir():
        raise LuntuError(f"[luntu] sources_dir {sources} is not a folder.")
    if settings.online:
        training.ensure_online_network(project, namespace)
    # LTS-2, LTS-3: while research is enabled, the shipped Lotse release and the plugins go into the training volume,
    # also while [luntu] lotse is off: Luntu lists the modules from them either way.
    if training.enabled(settings):
        try:
            lotse.install(project, namespace, settings, image=own_image(project) if in_guard() else image_name(namespace),
                          verbose=verbose)
        except (lotse.LotseError, OSError) as exc:
            raise LuntuError(str(exc)) from None
    clear_settings_cache(project, namespace)
    return Prepared(settings, replace(deployment, facts=stored["facts"]), password)


# The step that starts Luntu, or parts of it, without touching any other service.
def start_step(services: Sequence[str] = ALL_SERVICES, *, wait_timeout: int, recreate: bool = False) -> Step:
    # Only the host starts the command guard and its connection to Docker. The guard would end in the middle of this
    # command, and Compose would recreate it for the missing dependency alone if the step named it without its proxy.
    if in_guard():
        services = tuple(name for name in services if name not in (GUARD_SERVICE, GUARD_PROXY_SERVICE))
    return Step((LUNTU_PROFILE,), ("up", "-d", "--no-build", "--pull", "never", "--no-deps", "--remove-orphans",
                                   *(("--force-recreate",) if recreate else ()), "--wait",
                                   *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), *services),
                f"{'Recreate' if recreate else 'Start'} {'the job runner' if tuple(services) == RUNNER_SERVICES else 'Luntu'}")


# --- The image build ---
# The parts of loaf's own package that the guard needs; the context has real files in place of a checkout's links.
def package_context(project: Path) -> Path:
    """Copy loaf for the Luntu image into the project's cache and return the folder, the build's `loaf` context."""
    target = setup.data_path(project, PACKAGE_CONTEXT)
    if target.is_symlink():
        raise LuntuError(f"{target} must not be a link.")
    # The folder itself stays: in the guard it is a mount, and another member of the shared group may own it.
    setup.make_directory(target)
    for entry in target.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink()
    root = assets.DATA_DIR.parent

    def unwanted(folder: str, names: list[str]) -> set[str]:
        top = Path(folder) == assets.DATA_DIR
        return {name for name in names if name in ("__pycache__", "node_modules", "build", ".svelte-kit")
                or name.endswith(".pyc") or (top and name in ("docs", "packaging", "README.md"))}

    try:
        names = [entry.name for entry in root.iterdir()]
        for name in sorted(set(names) - unwanted(str(root), names)):
            if (root / name).is_dir():
                shutil.copytree(root / name, target / name, ignore=unwanted)
            else:
                shutil.copy2(root / name, target / name)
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
    finally:
        # The next build can come from another member of the group, or from the guard, which must be able to replace the copy,
        # also one that stopped halfway.
        if locks.shared_directory(target):
            for folder, _, _ in os.walk(target):
                if Path(folder) != target:
                    os.chmod(folder, 0o2775)
    return target
