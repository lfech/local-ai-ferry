"""Luntu's place in a deployment: its volume with the settings database and the secrets, its image and its services.

Luntu always runs (CTL-1). Its first start creates the settings database from the settings files; from then on loaf reads
settings and secrets there. Inside the command guard loaf opens the database itself, on the host a disposable container
of the Luntu image answers (store.RemoteStore). Every change of a setting also writes a copy of the settings, never of a
secret, beside the project, so that commands read them without a container, and previews without Docker.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
import re
import secrets as random
import shutil
import subprocess
from typing import Mapping, Sequence

from . import accounts, assets, config, insight, setup, store, training
from .deployment import GATE_SERVICE, GUARD_SERVICE, LUNTU_PROFILE, RUNNER_SERVICE, Step, UI_SERVICE

IMAGE = "loaf/luntu"
VOLUME = "luntu"
# The user of Luntu's web app, its gate and the helpers that read the database from the host.
USER = 1000
# Luntu itself. The runner belongs to it too, but the Overview can stop it alone.
SERVICES = (GUARD_SERVICE, UI_SERVICE, GATE_SERVICE)
ALL_SERVICES = (*SERVICES, RUNNER_SERVICE)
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
    variable: str | None = None

    def new(self) -> str:
        return accounts.new_password() if self.id == accounts.FIRST_PASSWORD else random.token_hex(32)


SECRETS = (
    Secret("openlit-password", "OpenLIT password", f"Sign-in of {insight.OPENLIT_ACCOUNT}", ("openlit",),
           "LOAF_SECRET_OPENLIT_PASSWORD"),
    Secret("openlit-clickhouse", "ClickHouse password", "OpenLIT to its database", ("clickhouse", "openlit"),
           "LOAF_SECRET_OPENLIT_CLICKHOUSE"),
    Secret("openlit-session", "OpenLIT session key", "Signs OpenLIT sign-ins", ("openlit",),
           "LOAF_SECRET_OPENLIT_SESSION"),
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
    secrets: Mapping[str, str] = field(default_factory=dict, repr=False)
    facts: Mapping[str, str] = field(default_factory=dict)

    # The folder that exists to be mounted: the configured one, else exports/ of the project, which loaf creates.
    def backup_folder(self) -> Path:
        for folder in (self.backup_dir, self.project / "exports"):
            if folder is None:
                continue
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            return folder
        return self.project

    # The variables of Luntu's services and of the secrets that services read from their environment.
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
            **{secret.variable: self.secrets.get(secret.id, "") for secret in SECRETS if secret.variable},
        }


# Variables that hold a secret; they never appear in a trace.
SECRET_VARIABLES = frozenset(secret.variable for secret in SECRETS if secret.variable)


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


# The copy of the database's settings, which tells loaf on the host that the files are no longer in charge.
def copy_path(project: Path, namespace: str) -> Path:
    return project / f".{namespace}-settings.ini"


COPY_HEADER = """# The settings of the deployment {namespace}, copied from the settings database in the Docker volume {volume}.
# loaf writes this file after every change; editing it changes nothing. Change settings in Luntu or with 'loaf config'.
# Only when the database is gone, such as after an import, Luntu's next start fills a new one from this file.
"""


# The stored settings by name, such as ollama.context_length, or None while the deployment has no database.
def stored_settings(project: Path, namespace: str) -> dict[str, str] | None:
    if in_guard():
        return open_store(project, namespace).settings()
    path = copy_path(project, namespace)
    return {f"{section}.{key}": value for (section, key), value in config.read_ini(path).items()} if path.is_file() else None


# The text of the copy: INI sections with their settings.
def copy_text(namespace: str, settings: Mapping[str, str]) -> str:
    sections: dict[str, list[str]] = {}
    for name, value in sorted(settings.items()):
        section, _, key = name.rpartition(".")
        sections.setdefault(section, []).append(f"{key} = {value}")
    return COPY_HEADER.format(namespace=namespace, volume=volume_name(namespace)) + "".join(
        f"\n[{section}]\n" + "\n".join(lines) + "\n" for section, lines in sections.items())


# Replace the copy in one step, so that a concurrent reader sees the old or the new one.
def write_copy(project: Path, namespace: str, settings: Mapping[str, str]) -> None:
    path = copy_path(project, namespace)
    pending = path.with_name(f"{path.name}.{os.getpid()}.new")
    try:
        pending.write_text(copy_text(namespace, settings), encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


# Save settings in the database and renew the copy. With applied, the running services already use them.
def save_settings(project: Path, namespace: str, changes: Mapping[str, str], *, applied: bool = False) -> None:
    target = open_store(project, namespace)
    try:
        target.save(changes, applied=applied)
        write_copy(project, namespace, target.snapshot()["settings"])
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()


def image_exists(namespace: str, project: Path) -> bool:
    return subprocess.run(["docker", "image", "inspect", image_name(namespace)], cwd=project, check=False,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def require_image(namespace: str, project: Path) -> None:
    if not image_exists(namespace, project):
        raise LuntuError(f"The image {image_name(namespace)} is missing. Build it with 'loaf build luntu', or import an "
                         "export that holds it.")


# The database from the host: each call is one container of the Luntu image that has nothing but the settings folder.
def remote(project: Path, namespace: str) -> store.RemoteStore:
    def call(request: dict):
        result = subprocess.run(
            ["docker", "run", "--rm", "--interactive", "--pull", "never", "--network", "none", "--read-only",
             "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--user", f"{USER}:{USER}",
             "--volume", f"{volume_name(namespace)}:/luntu", "--env", f"{store.ENVIRONMENT}={store.DATABASE}",
             "--workdir", "/opt/loaf", "--entrypoint", "python3", image_name(namespace), "-m", "loaf.store"],
            cwd=project, input=json.dumps(request), capture_output=True, text=True, check=False)
        try:
            answer = json.loads(result.stdout)
        except ValueError:
            lines = result.stderr.strip().splitlines()
            raise LuntuError("Cannot read the settings database: "
                             + (lines[-1] if lines else f"the helper ended with {result.returncode}")) from None
        if "error" in answer:
            raise store.StoreError(answer["error"])
        return answer["answer"]

    return store.RemoteStore(call)


def open_store(project: Path, namespace: str) -> store.Store | store.RemoteStore:
    return store.Store(os.environ[store.ENVIRONMENT]) if in_guard() else remote(project, namespace)


# Whether the deployment has its database: the copy exists and the volume was not removed since.
def has_store(project: Path, namespace: str) -> bool:
    return in_guard() or (copy_path(project, namespace).is_file() and subprocess.run(
        ["docker", "volume", "inspect", volume_name(namespace)], cwd=project, check=False,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0)


# --- The first start ---
# The secret files of earlier releases, in the settings folder; they fill the database once (CFG-5).
SECRETS_FOLDER, SECRET_SUFFIX = "secrets", ".secret"


def imported_secrets(folder: Path) -> dict[str, str]:
    found = {}
    key = folder / f"terminal-server{SECRET_SUFFIX}"
    if key.is_file():
        found["terminal-key"] = key.read_text(encoding="ascii").strip()
    openlit = folder / f"insight-openlit{SECRET_SUFFIX}"
    if openlit.is_file():
        values = dict(line.split("=", 1) for line in openlit.read_text(encoding="ascii").splitlines() if "=" in line)
        for name, variable in {"openlit-clickhouse": "CLICKHOUSE_PASSWORD", "openlit-session": "NEXTAUTH_SECRET",
                               "openlit-password": "LOAF_OPENLIT_ADMIN_PASSWORD"}.items():
            if variable in values:
                found[name] = values[variable]
    for name, value in found.items():
        # The values become environment variables and header values.
        if not re.fullmatch(r"[A-Za-z0-9._~-]{24,512}", value):
            raise LuntuError(f"The {SECRET[name].name} in {folder} is not usable: expected 24 to 512 letters, digits, dots, "
                             "underscores, tildes or hyphens.")
    return found


# The accounts that the first start takes over: those of an import, whose owners need a new password, or those of the
# accounts file of earlier releases. The account admin keeps every right, the others of a file were researchers.
def imported_accounts(target, folder: Path) -> tuple[list[dict], str | None]:
    if moved := target.imported_accounts():
        return [{"id": entry["id"], "name": accounts.check_name(entry["name"]), "hash": accounts.NO_ACCOUNT, "blocked": True,
                 "permissions": [item for item in entry["permissions"] if item in accounts.ALL]} for entry in moved], None

    def entries(name: str) -> dict[str, str]:
        path = folder / f"{name}{SECRET_SUFFIX}"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else ()
        return dict(line.split(":", 1) for line in lines if ":" in line and not line.startswith("#"))

    roles = {name: members for name, members, _ in accounts.ROLES}
    found = [{"name": name, "hash": stored,
              "permissions": list(accounts.ALL if name == accounts.FIRST_ACCOUNT else roles[accounts.HOST_ROLE])}
             for name, stored in sorted(entries("research-ui-accounts").items())
             if accounts.NAME.fullmatch(name) and accounts.HASH.fullmatch(stored)]
    return found, entries("research-ui-passwords").get(accounts.FIRST_ACCOUNT)


# Apply the passwordless accounts that a restored luntu volume carries to the live settings database. Without a
# database yet, the first start imports them through fill().
def restore_accounts(project: Path, namespace: str) -> None:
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
            except AccountError as exc:
                raise LuntuError(f"The restored account list is invalid: {exc}") from None
            seen.add(entry["id"])
            cleaned.append({"id": entry["id"], "name": name, "permissions": permissions})
        target.restore_accounts(cleaned, accounts.NO_ACCOUNT)
    finally:
        close = getattr(target, "close", None)
        if callable(close):
            close()


# Fill what the database lacks: settings from the files, imported or new secrets and the first account. Returns the
# first password when this start created it.
def fill(target, texts: Mapping[str, str], secrets_dir: Path) -> str | None:
    known = target.snapshot()
    values = {**{secret.id: secret.new() for secret in SECRETS if secret.id != accounts.FIRST_PASSWORD},
              **imported_secrets(secrets_dir)}
    missing = {name: value for name, value in values.items() if name not in known["secrets"]}
    people, password = [], None
    if not target.accounts():
        people, known_password = imported_accounts(target, secrets_dir)
        first = next((entry for entry in people if entry.get("id", entry["name"]) == accounts.FIRST_ACCOUNT), None)
        if first is None:
            first = {"name": accounts.FIRST_ACCOUNT, "hash": accounts.NO_ACCOUNT}
            people.append(first)
        if first["hash"] == accounts.NO_ACCOUNT:
            password = known_password = accounts.new_password()
            first.update(hash=accounts.hash_password(password), permissions=list(accounts.ALL), blocked=False)
        if known_password:
            missing[accounts.FIRST_PASSWORD] = known_password
    target.fill({name: value for name, value in texts.items() if name not in known["settings"]}, missing, people)
    return password


# Create the folders of Luntu's volumes with their owners, bring the sample datasets up to date and report the group of
# the host's Docker socket. One root container without a network does it, and only with the capabilities for that.
PREPARE = """set -eu
cd /luntu
mkdir -p settings ledger secrets/terminal secrets/luntu secrets/runner secrets/gate
chown 1000:1000 . settings ledger secrets secrets/*
chmod 0771 .; chmod 2770 settings ledger; chmod 2775 secrets secrets/*
chmod 0660 settings/loaf.db* 2>/dev/null || true
mkdir -p /runs/{runs} /runs/{exports} /models/hub
chown 1000:1000 /runs /runs/{runs} /runs/{exports}
chown -R 1000:1000 /models
cd /datasets
if [ "$(cat {digest_file} 2>/dev/null || true)" = "$WANTED" ]; then
    cat > /dev/null
else
    rm -rf .samples-new .samples-old; mkdir .samples-new
    tar -xf - -C .samples-new --numeric-owner
    chown -R 1000:1000 .samples-new; chmod 0555 .samples-new
    if [ -e {samples} ]; then mv {samples} .samples-old; fi
    mv .samples-new {samples}; rm -rf .samples-old
    echo "$WANTED" > {digest_file}
fi
mkdir -p hub; chown 1000:1000 . hub
stat -c %g {socket}
""".replace("{runs}", training.UI_FOLDER).replace("{exports}", training.EXPORTS_FOLDER).replace(
    "{samples}", training.SAMPLES_FOLDER).replace("{digest_file}", training.SAMPLES_DIGEST).replace("{socket}", SOCKET)


def prepare_volumes(project: Path, namespace: str, layer_dirs: Sequence[Path], *, verbose: int = 0) -> str:
    """Prepare Luntu's volumes and return the group ID of the Docker socket as containers see it."""
    from .transfer import ensure_compose_volume

    mounts = {VOLUME: "/luntu", training.VOLUME: "/runs", "models-research": "/models", training.DATASETS_VOLUME: "/datasets"}
    for key in mounts:
        ensure_compose_volume(project, namespace, key)
    digest = training.samples_digest(layer_dirs)
    if training.running_workers(project, namespace):
        # A running worker may have the samples mounted: replacing the folder would leave it an empty one.
        digest = training.stored_samples_digest(project, namespace, image_name(namespace)) or digest
    command = [*training.base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
               "--cap-add", "FSETID", "--interactive", "--env", f"WANTED={digest}",
               *(option for key, path in mounts.items() for option in ("--volume", f"{namespace}-{key}:{path}")),
               "--volume", f"{SOCKET}:{SOCKET}", "--entrypoint", "sh", image_name(namespace), "-c", PREPARE]
    result = training.run(command, project, verbose=verbose, what="Preparing Luntu's volumes",
                          input=training.samples_archive(layer_dirs), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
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
    group = prepare_volumes(project, namespace, layer_dirs, verbose=verbose)
    target = open_store(project, namespace)
    password = fill(target, texts, deployment.config_dir / SECRETS_FOLDER)
    if changes:
        target.save(changes, applied=True)
    target.set_facts({"docker_group": group, **deployment.facts})
    target.write_files(SECRET_FILES)
    stored = target.snapshot()
    settings = reload(stored["settings"])
    sources = training.ui_sources_dir(project, settings)
    if sources is not None and visible(project, sources) and not sources.is_dir():
        raise LuntuError(f"[research.ui] sources_dir {sources} is not a folder.")
    if settings.online:
        training.ensure_online_network(project, namespace)
    write_copy(project, namespace, stored["settings"])
    return Prepared(settings, replace(deployment, secrets=stored["secrets"], facts=stored["facts"]), password)


# The step that starts Luntu, or parts of it, without touching any other service.
def start_step(services: Sequence[str] = ALL_SERVICES, *, wait_timeout: int, recreate: bool = False) -> Step:
    return Step((LUNTU_PROFILE,), ("up", "-d", "--no-build", "--pull", "never", "--no-deps", "--remove-orphans",
                                   *(("--force-recreate",) if recreate else ()), "--wait",
                                   *(("--wait-timeout", str(wait_timeout)) if wait_timeout else ()), *services),
                f"{'Recreate' if recreate else 'Start'} {'the job runner' if services == (RUNNER_SERVICE,) else 'Luntu'}")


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
