"""Research training: the MS-SWIFT worker image, Luntu's support and the export of checkpoints to chat models.

[research.training] enabled = true builds loaf/swift and turns on loaf research export. Luntu, the research web UI,
trains and evaluates through its runner, which starts MS-SWIFT workers; loaf only converts a checkpoint of the ui/
folder to a GGUF file in one disposable worker container without a network, and registers that file with Ollama.
[research.ui] starts Luntu; insight.py plans its lifecycle.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
import secrets
import stat
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from typing import Sequence

from . import assets, config, locks, models, setup

# The worker image: Luntu's runner starts it for training jobs, and the export and measurement commands use it.
IMAGE = "loaf/swift"
# Luntu's image, shared by Luntu, the runner and the gate.
UI_IMAGE = "loaf/luntu"
# The optional data-preparation worker image (RUI-15), built by its own service while [research.ui] prepare is true.
PREPARE_IMAGE = "loaf/dataprep"
PREPARE_SERVICE = "research-dataprep"
# Luntu itself, which has no route out and no Docker socket.
UI_SERVICE = "research-ui"
# The only research service with the Docker socket; it starts the workers.
RUNNER_SERVICE = "luntu-runner"
# The published sign-in gate in front of Luntu, which has no accounts of its own.
GATE_SERVICE = "research-ui-gate"
# Builds the worker image and never runs: a service of its own, because Luntu's service builds loaf/luntu.
WORKER_SERVICE = "research-worker"
GATE_SCRIPT = assets.DATA_DIR / "docker/luntu/gate.py"
# The secrets that loaf generates when [research.ui] is enabled, beside the accounts file in the secrets folder: the key
# that signs the gate's account headers (the gate and Luntu read it) and the bearer key of Luntu's calls to the runner
# (Luntu and the runner read it), and the plain-text passwords that no container reads.
SIGNING_KEY = "research-ui-signing" + config.SECRET_SUFFIX
RUNNER_KEY = "research-ui-runner" + config.SECRET_SUFFIX
PASSWORDS_FILE = "research-ui-passwords" + config.SECRET_SUFFIX
# Luntu runs as this user, so it must be able to read both keys and write its volume.
UI_USER = 1000
# Luntu's own volume, which holds its ledger of projects, datasets and runs.
STATE_VOLUME = "luntu"
# The processed datasets of Luntu's accounts. samples/ holds the settings layers' research/datasets/ files, which loaf
# copies in before each start; hub/ holds the dataset downloads of online mode.
DATASETS_VOLUME = "research-datasets"
SAMPLES_FOLDER = "samples"
# Beside samples/: the digest of the files that it was copied from.
SAMPLES_DIGEST = ".samples.sha256"
# The network with a route out that only a download worker joins, while [research.ui] online is true.
ONLINE_NETWORK = "research-online"
VOLUME = "models-training"
WORKER_USER = "1000:1000"
SCRIPTS = "/opt/loaf-swift"
LABEL = "loaf.research.worker"
# The runner's label for the deployment of a worker; the export and measurement workers carry it too, so that
# loaf docker lists them.
NAMESPACE_LABEL = "loaf.luntu.namespace"
DATASETS_DIR = Path("research/datasets")
# An export is written here first and takes its name once Ollama has its model.
PENDING = ".pending-"
COMMANDS = {"export": "[CHECKPOINT]", "measure": "EXPORT"}
QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")
# Luntu's and the workers' folder in the training volume. Loaf never reads release records from it.
UI_FOLDER = "ui"
EXPORTS_FOLDER = "exports"
# The records that loaf writes next to the worker's manifests.
IMPORT_RECORD = "chat-import.json"
# The internal network between Ollama and the measurement worker, and the folder prefix of one measurement.
LLM_NETWORK = "research-llm"
MEASURE_TYPES = ("general_qa", "general_mcq")


# Report settings, files or services that prevent a training command.
class TrainingError(ValueError):
    """The research training command cannot run with the current settings, files or services."""


# Tag the worker image with the deployment namespace.
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# Tag the data-preparation image with the deployment namespace.
def prepare_image_name(namespace: str) -> str:
    return f"{PREPARE_IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# The volume that holds the worker's adapters, evaluations, exports and Luntu's runs.
def volume_name(namespace: str) -> str:
    return f"{namespace}-{VOLUME}"


# Whether the training commands and the worker image are turned on (SYS-5, RES-1).
def enabled(settings: config.Settings) -> bool:
    return settings.research_training_enabled


# The CUDA variants of the worker image get the GPUs; the CPU variant runs without them.
def uses_gpu(settings: config.Settings) -> bool:
    return settings.swift_mode in ("cuda", "cuda-slim")


# The Ollama name that a chat model is registered as: the rule of models.ini.
def chat_name(value: str) -> str:
    try:
        return models.chat_name(value)
    except ValueError as exc:
        raise TrainingError(str(exc)) from exc


# The dataset and prompt files of every settings layer's research/datasets by file name; a higher layer wins.
def datasets(layer_dirs: Sequence[Path]) -> dict[str, Path]:
    available = {}
    for layer in layer_dirs:
        for path in sorted((layer / DATASETS_DIR).glob("*.jsonl")):
            if path.is_file():
                available[path.name] = path
    return available


# --- Disposable containers ---
# The docker run options that every disposable container of the training commands shares.
def base_command(*, user: str = WORKER_USER, network: str = "none") -> list[str]:
    return ["docker", "run", "--rm", "--pull", "never", "--network", network, "--user", user, "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--tmpfs", "/tmp:rw,exec,size=4g",
            "--label", f"{LABEL}=1"]


# The command line of the export worker. The research models and the ui/ folder are read-only; the only
# writable mount is the export's own folder of exports/, through a volume subpath, so a worker cannot touch ui/, the
# root or another export. Loaf creates the folder first; the worker fills it.
def worker_command(namespace: str, checkpoint: str, export: str, quantization: str, template: str | None) -> list[str]:
    volume = volume_name(namespace)
    command = [*base_command(), "--label", f"{NAMESPACE_LABEL}={namespace}", "-e", "HOME=/tmp", "--workdir", "/tmp",
               "--mount", f"type=volume,src={namespace}-models-research,dst=/models,readonly",
               "--mount", f"type=volume,src={volume},dst=/ui,volume-subpath={UI_FOLDER},readonly",
               "--mount", f"type=volume,src={volume},dst=/exports,volume-subpath={EXPORTS_FOLDER}/{export}"]
    arguments = [checkpoint, "--quantization", quantization, *(["--template", template] if template else [])]
    return [*command, "--entrypoint", "python3", image_name(namespace), f"{SCRIPTS}/export.py", *arguments]


# The command of the export registration step. It joins only the research-llm network, sees the export history
# read-only and may write only the pending export's folder, so it registers the GGUF through Ollama's HTTP API while
# chat serving keeps running (EXP-5, RUI-6).
def registration_command(namespace: str, name: str, pending: str) -> list[str]:
    volume = volume_name(namespace)
    command = [*base_command(network=f"{namespace}_{LLM_NETWORK}"), "--label", f"{NAMESPACE_LABEL}={namespace}",
               "-e", "HOME=/tmp", "--workdir", "/tmp",
               "--mount", f"type=volume,src={volume},dst=/history,volume-subpath={EXPORTS_FOLDER},readonly",
               "--mount", f"type=volume,src={volume},dst=/exports,volume-subpath={EXPORTS_FOLDER}/{pending}",
               "-e", f"LOAF_LUNTU_EXPORT_NAME={name}",
               "-e", "LOAF_EXPORT_ROOT=/history",
               "-e", "LOAF_EXPORT_PENDING=/exports",
               "-e", "LOAF_OLLAMA_URL=http://ollama-offline:11434"]
    return [*command, "--entrypoint", "python3", image_name(namespace), f"{SCRIPTS}/register.py"]


# Run a command and name the script that failed instead of Docker's exit status alone.
def run(command: Sequence[str], project: Path, *, verbose: int, what: str, **options) -> subprocess.CompletedProcess:
    if verbose >= 2:
        print("+ " + " ".join(map(str, command)), flush=True)
    result = subprocess.run(command, cwd=project, check=False, **options)
    if result.returncode:
        # A captured error stream is shown only now, its server log is long, so only the last lines.
        text = result.stdout if options.get("stderr") == subprocess.STDOUT else result.stderr
        tail = "\n".join((text or b"").decode("utf-8", "replace").splitlines()[-15:])
        raise TrainingError(f"{what} failed with exit status {result.returncode}." + (f"\n{tail}" if tail else ""))
    return result


# Run a program of the offline Ollama image on a volume of the deployment, for the small file operations.
def volume_command(namespace: str, volume: str, target: str, program: str, *arguments: str, writable: bool = False,
                   user: str = WORKER_USER) -> list[str]:
    return [*base_command(user=user), "-v", f"{volume}:{target}{'' if writable else ':ro'}", "-i",
            "--entrypoint", program, models.image_name(namespace), *arguments]


# Run a yes-or-no probe in a container: exit status 0 is yes, 1 is no, and anything else is a Docker failure.
def probe(command: Sequence[str], project: Path, what: str) -> bool:
    result = subprocess.run(command, cwd=project, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True)
    if result.returncode not in (0, 1):
        # Docker ends its error with a usage hint ("See 'docker run --help'."); the line before names the cause.
        lines = [line for line in (result.stderr or "").splitlines() if line.strip() and not line.startswith("See '")]
        detail = lines[-1:] or ["no message"]
        raise TrainingError(f"{what} failed with exit status {result.returncode}; Docker could not answer: "
                            f"{detail[0]}")
    return result.returncode == 0


# Whether a path exists in a volume.
def volume_has(project: Path, namespace: str, volume: str, target: str, path: str) -> bool:
    return probe(volume_command(namespace, volume, target, "test", "-e", path), project, f"Looking for {path}")


# Read one file of the training volume.
def read_output(project: Path, namespace: str, path: str, *, verbose: int = 0) -> bytes:
    command = volume_command(namespace, volume_name(namespace), "/runs", "cat", f"/runs/{path}")
    return run(command, project, verbose=verbose, what=f"Reading {path}", stdout=subprocess.PIPE).stdout


# Write one file below an output folder of the training volume, replacing it only after the new content is complete.
def write_output(project: Path, namespace: str, path: str, data: bytes, *, verbose: int = 0) -> None:
    command = volume_command(namespace, volume_name(namespace), "/runs", "sh", "-c",
                             'tmp="$1.tmp"; rm -f -- "$tmp"; cat > "$tmp" && mv -- "$tmp" "$1"', "sh",
                             f"/runs/{path}", writable=True)
    run(command, project, verbose=verbose, what=f"Writing {path}", input=data)


# Copy one file of the training volume to a host file.
def download_output(project: Path, namespace: str, path: str, target: Path, *, verbose: int = 0) -> None:
    command = volume_command(namespace, volume_name(namespace), "/runs", "cat", f"/runs/{path}")
    with target.open("wb") as output:
        run(command, project, verbose=verbose, what=f"Copying {path}", stdout=output)


# --- Luntu accounts: the gate's accounts file, which the loaf administrator manages with loaf research ui-account ---
ACCOUNTS_HEADER = ("# Luntu accounts of the sign-in gate: NAME:scrypt hash. Manage them with\n"
                   "# loaf research ui-account NAME [--remove]; the gate reads this file when it starts.\n")
PASSWORDS_HEADER = "# Luntu passwords in plain text: NAME:password, for loaf secrets -v. Keep this file private.\n"


# The gate script also hashes and reads the accounts on the launcher's side, so that both use one format.
def gate_module():
    spec = importlib.util.spec_from_file_location("loaf_research_ui_gate", GATE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The accounts file of [research.ui], resolved against the project like the other secret files.
def accounts_file(project: Path, settings: config.Settings) -> Path:
    return assets.deployment_path(project, settings.research_ui_accounts_file)


# The accounts by name; a missing file has none.
def read_accounts(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        return gate_module().parse_accounts(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise TrainingError(f"Cannot read the Luntu accounts file {path}: {exc}") from exc


# The generated passwords in plain text, beside the accounts file, for loaf secrets -v. No container mounts it.
def passwords_file(path: Path) -> Path:
    return path.with_name(PASSWORDS_FILE)


# Luntu's two keys, beside the accounts file: the gate's signing key and the runner's bearer key.
def ui_keys(project: Path, settings: config.Settings) -> tuple[Path, Path]:
    accounts = accounts_file(project, settings)
    return accounts.with_name(SIGNING_KEY), accounts.with_name(RUNNER_KEY)


# The passwords by account name; empty when the file is missing.
def read_passwords(path: Path) -> dict[str, str]:
    try:
        lines = passwords_file(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise TrainingError(f"Cannot read the Luntu passwords: {exc}") from exc
    return {name: password for name, separator, password in (line.partition(":") for line in lines)
            if separator and not name.startswith("#")}


# The stored password of an account, or None without one that still fits its hash.
def stored_password(path: Path, name: str) -> str | None:
    password, stored = read_passwords(path).get(name), read_accounts(path).get(name)
    return password if password and stored and gate_module().verify_password(password, stored) else None


# The mode of a file that the gate reads: owner-only, and in the system deployment (a setgid directory, as CFG-5 has
# it) also readable by the group of the administrators, because any of them may restart the gate.
def shared_mode(path: Path) -> int:
    return 0o640 if locks.shared_directory(path.parent) else 0o600


# Write an accounts or passwords file atomically, owner-only; the accounts file follows shared_mode (RUI-3).
def write_accounts(path: Path, accounts: dict[str, str], header: str = ACCOUNTS_HEADER, *, shared: bool = True) -> None:
    setup.make_secrets_directory(path.parent)
    pending = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        if shared:
            os.fchmod(descriptor, shared_mode(path))
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(header + "".join(f"{name}:{stored}\n" for name, stored in sorted(accounts.items())))
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


# Check an account name: lower-case letters, digits, dots, hyphens and underscores.
def account_name(value: str) -> str:
    if not gate_module().ACCOUNT_NAME.fullmatch(value):
        raise TrainingError(f"{value!r} is not a valid Luntu account name: use lower-case letters, digits, dots, "
                            "hyphens and underscores, starting with a letter or digit, at most 64 characters.")
    return value


# Create an account or give an existing one a new password; returns the generated password and whether it existed.
def set_account(path: Path, name: str) -> tuple[str, bool]:
    import secrets

    accounts = read_accounts(path)
    password = secrets.token_urlsafe(18)
    existed = account_name(name) in accounts
    accounts[name] = gate_module().hash_password(password)
    write_accounts(path, accounts)
    write_accounts(passwords_file(path), {**read_passwords(path), name: password}, PASSWORDS_HEADER, shared=False)
    return password, existed


# Remove an account; a name that has none is an error.
def remove_account(path: Path, name: str) -> None:
    accounts = read_accounts(path)
    if account_name(name) not in accounts:
        raise TrainingError(f"Luntu has no account {name}.")
    del accounts[name]
    write_accounts(path, accounts)
    passwords = read_passwords(path)
    if passwords.pop(name, None) is not None:
        write_accounts(passwords_file(path), passwords, PASSWORDS_HEADER, shared=False)


# The account that starting Luntu creates when it has none (RUI-2).
DEFAULT_ACCOUNT = "admin"


# Luntu starts only behind its gate, and the gate only with at least one account: without any, create admin with a
# generated password and print it once; loaf secrets -v shows it again. A dry run only says so.
def ensure_accounts(path: Path, *, dry_run: bool = False) -> None:
    if read_accounts(path):
        return
    if dry_run:
        print(f"Would create the Luntu account {DEFAULT_ACCOUNT} in {path}: Luntu has none.", flush=True)
        return
    password, _ = set_account(path, DEFAULT_ACCOUNT)
    print(f"Luntu had no accounts: created {DEFAULT_ACCOUNT} in {path}.\nPassword: {password}\n"
          "Hand it over on a trusted channel. loaf secrets -v shows it again.", flush=True)


def require_accounts(path: Path) -> None:
    if not read_accounts(path):
        raise TrainingError(f"Luntu has no accounts in {path}. Create one with "
                            "loaf research ui-account NAME.")


# --- Preparing the worker ---
# Refuse the commands while training is off.
def require_enabled(settings: config.Settings) -> None:
    if not enabled(settings):
        raise TrainingError("Research training is off. Set [research.training] enabled = true in config.ini and run "
                            "loaf build.")


# Create the training volume with the ui/ and exports/ folders, owned by the worker's user.
def prepare_volume(project: Path, namespace: str, *, verbose: int = 0) -> None:
    # Import here to keep the transfer dependency local.
    from .transfer import ensure_compose_volume

    ensure_compose_volume(project, namespace, VOLUME)
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
               "-v", f"{volume_name(namespace)}:/runs", "--entrypoint", "sh", models.image_name(namespace), "-c",
               f'mkdir -p /runs/{UI_FOLDER} /runs/{EXPORTS_FOLDER} && '
               f'chown {WORKER_USER} /runs /runs/{UI_FOLDER} /runs/{EXPORTS_FOLDER}']
    run(command, project, verbose=verbose, what="Preparing the training volume")


# The host folder of [research.ui] sources_dir, with one subfolder per dataset source, which Luntu mounts read-only at
# /sources; None when the setting is blank.
def ui_sources_dir(project: Path, settings: config.Settings) -> Path | None:
    configured = settings.research_ui_sources_dir
    return None if configured is None else assets.deployment_path(project, configured)


# Create the default sources folder when it is missing. Luntu's user (1000) must be able to read it: in a project it is
# owner-only unless the host user is not 1000, then others may read it (they cannot change it).
def ensure_sources_dir(project: Path, settings: config.Settings) -> None:
    folder = ui_sources_dir(project, settings)
    if folder is None or folder.exists() or settings.research_ui_sources_dir not in (config.SOURCES_DIR, config.SYSTEM_SOURCES_DIR):
        return
    folder.mkdir(parents=True)
    folder.chmod(0o755 if os.getuid() != UI_USER else 0o700)


# Create hub/ in the research models volume, where Luntu's model download workers write.
def prepare_downloads(project: Path, namespace: str, *, verbose: int = 0) -> None:
    from .transfer import ensure_compose_volume

    ensure_compose_volume(project, namespace, "models-research")
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
               "-v", f"{namespace}-models-research:/models", "--entrypoint", "sh", models.image_name(namespace), "-c",
               f"mkdir -p /models/hub && chown {WORKER_USER} /models/hub"]
    run(command, project, verbose=verbose, what="Preparing the model download folder")


# The settings layers' dataset files as one tar stream: every file read-only (0444) and owned by Luntu's user.
def samples_archive(layer_dirs: Sequence[Path]) -> bytes:
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, source in sorted(datasets(layer_dirs).items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode, entry.uid, entry.gid = source.stat().st_size, 0o444, UI_USER, UI_USER
            with source.open("rb") as file:
                archive.addfile(entry, file)
    return buffer.getvalue()


# A digest of the settings layers' dataset files, by name and content; it decides whether samples/ is up to date.
def samples_digest(layer_dirs: Sequence[Path]) -> str:
    digest = hashlib.sha256()
    for name, source in sorted(datasets(layer_dirs).items()):
        digest.update(f"{name}\0{hashlib.sha256(source.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


# The Luntu workers of this deployment that run now, by container name: they may have samples/ mounted.
def running_workers(project: Path, namespace: str) -> list[str]:
    result = subprocess.run(["docker", "ps", "--format", "{{.Names}}", "--filter", f"label={LABEL}=1",
                             "--filter", f"label={NAMESPACE_LABEL}={namespace}"], cwd=project, check=False,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return result.stdout.split() if result.returncode == 0 else []


# Bring samples/ of the research datasets volume to the settings layers' datasets, owned by Luntu's user and
# read-only. A running worker mounts samples/, and replacing the folder would leave it an empty one, so the copy is
# skipped when the files are unchanged (a digest in the volume says so), and with a warning when workers run. The new
# folder is complete before it takes the old one's place, and online mode adds hub/ for the dataset download
# workers. The files travel as a tar stream into a disposable container, which has no network (RUI-5, RUI-7).
def copy_samples(project: Path, namespace: str, layer_dirs: Sequence[Path], *, online: bool, verbose: int = 0) -> None:
    from .transfer import ensure_compose_volume

    archive = samples_archive(layer_dirs)
    digest = samples_digest(layer_dirs)
    ensure_compose_volume(project, namespace, DATASETS_VOLUME)
    mount = ["-v", f"{namespace}-{DATASETS_VOLUME}:/datasets"]
    current = subprocess.run([*base_command(user="0:0"), *mount, "--entrypoint", "cat", models.image_name(namespace),
                              f"/datasets/{SAMPLES_DIGEST}"], cwd=project, check=False, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
    changed = current.returncode != 0 or current.stdout.strip() != digest
    if changed and (workers := running_workers(project, namespace)):
        print(f"Warning: the sample datasets changed, but {len(workers)} training worker(s) run and use them. "
              "Luntu keeps the earlier samples until they end; run loaf restart research afterwards.", file=sys.stderr,
              flush=True)
        changed = False
    script = ("set -eu; cd /datasets; "
              + ("rm -rf .samples-new .samples-old; mkdir .samples-new; tar -xf - -C .samples-new --numeric-owner; "
                 f"chown -R {UI_USER}:{UI_USER} .samples-new; chmod 0555 .samples-new; "
                 f"if [ -e {SAMPLES_FOLDER} ]; then mv {SAMPLES_FOLDER} .samples-old; fi; "
                 f"mv .samples-new {SAMPLES_FOLDER}; rm -rf .samples-old; "
                 f"echo {digest} > {SAMPLES_DIGEST}; " if changed else "cat > /dev/null; ")
              + f"chown {UI_USER}:{UI_USER} /datasets"
              + (f"; mkdir -p hub; chown {UI_USER}:{UI_USER} hub" if online else ""))
    # FOWNER: chmod and tar act on files that Luntu's user owns.
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
               "-i", *mount,
               "--entrypoint", "sh", models.image_name(namespace), "-c", script]
    run(command, project, verbose=verbose, what="Copying the sample datasets", input=archive if changed else b"",
        stderr=subprocess.PIPE)


# Create Luntu's two secrets when they are missing. They are bind-mounted Compose secrets that keep their host owner and
# mode, so Luntu and the runner read them as root before Luntu drops to uid 1000, and the gate reads the signing key as
# the accounts file's owner (see gate_user). Existing files are never
# replaced: a new signing key would only sign everybody out, and a
# new runner key needs a restart of both services, which loaf run does.
def ensure_ui_keys(project: Path, settings: config.Settings) -> list[Path]:
    paths = list(ui_keys(project, settings))
    for path in paths:
        if path.exists() and not path.is_file():
            raise TrainingError(f"{path} must be a regular file.")
        if not path.exists():
            setup.make_secrets_directory(path.parent)
            pending = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            try:
                descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.fchmod(descriptor, shared_mode(path))
                with os.fdopen(descriptor, "w", encoding="ascii") as file:
                    # 32 random bytes as hexadecimal text, without a newline, so that it stays printable ASCII.
                    file.write(secrets.token_hex(32))
                # Linking publishes the file only if no concurrent run created it first.
                try:
                    os.link(pending, path)
                except FileExistsError:
                    pass
            finally:
                pending.unlink(missing_ok=True)
    return paths


# The Compose network of the download workers: it has a route out and no service joins it. Compose creates only the
# networks that a started service uses, so loaf creates it, with the labels that Compose gives its own networks.
def ensure_online_network(project: Path, namespace: str) -> None:
    name = f"{namespace}_{ONLINE_NETWORK}"
    if subprocess.run(["docker", "network", "inspect", name], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        subprocess.check_output(["docker", "network", "create", "--label", f"com.docker.compose.project={namespace}",
                                 "--label", f"com.docker.compose.network={ONLINE_NETWORK}", name], cwd=project)


# The user that the research gate runs as, with no capability: the owner of the accounts file, in that file's group.
# The bind-mounted secrets keep their host owner and mode, so the signing key must be readable by this user: owned by
# it, or readable by the group that the container adds. A key that the owner could not read is refused before any change.
def gate_user(project: Path, settings: config.Settings) -> tuple[str, str]:
    accounts, key = accounts_file(project, settings), ui_keys(project, settings)[0]
    try:
        owner, mode = accounts.stat(), key.stat()
    except OSError as exc:
        raise TrainingError(f"Cannot read the owner of the Luntu accounts file and signing key: {exc}") from exc
    if not (mode.st_mode & 0o004 or mode.st_mode & 0o040 or (mode.st_uid == owner.st_uid and mode.st_mode & 0o400)):
        raise TrainingError(f"The research gate runs as the owner of {accounts} (uid {owner.st_uid}) and cannot read "
                            f"{key}: owner uid {mode.st_uid}, mode {stat.S_IMODE(mode.st_mode):04o}. Make both files "
                            "belong to one account, or let the group read the key.")
    return f"{owner.st_uid}:{owner.st_gid}", str(mode.st_gid)


# Create Luntu's own volume, which holds its ledger, owned by the user that Luntu runs as.
def prepare_state_volume(project: Path, namespace: str, *, verbose: int = 0) -> None:
    from .transfer import ensure_compose_volume

    ensure_compose_volume(project, namespace, STATE_VOLUME)
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
               "-v", f"{namespace}-{STATE_VOLUME}:/state", "--entrypoint", "sh", models.image_name(namespace), "-c",
               f"chown {UI_USER}:{UI_USER} /state"]
    run(command, project, verbose=verbose, what="Preparing Luntu's volume")


# Prepare what Luntu's containers need: an account for the gate, the two secrets, its folder in the training volume,
# its state volume, the sample datasets and, with online downloads, their folders and network.
def prepare_ui(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], *,
               verbose: int = 0) -> None:
    require_accounts(accounts_file(project, settings))
    ensure_sources_dir(project, settings)
    sources_dir = ui_sources_dir(project, settings)
    if sources_dir is not None and not sources_dir.is_dir():
        raise TrainingError(f"[research.ui] sources_dir {sources_dir} is not a folder.")
    ensure_ui_keys(project, settings)
    gate_user(project, settings)
    prepare_volume(project, namespace, verbose=verbose)
    prepare_state_volume(project, namespace, verbose=verbose)
    copy_samples(project, namespace, layer_dirs, online=settings.research_ui_online, verbose=verbose)
    if settings.research_ui_online:
        prepare_downloads(project, namespace, verbose=verbose)
        ensure_online_network(project, namespace)


# --- The export ---
# One path component of a checkpoint below ui/: letters, digits and . _ - @ + = only, so '..' and options never pass.
CHECKPOINT_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+=-]{0,127}")


# Check a checkpoint path relative to ui/ before it reaches a container: no '..', absolute path or odd character (EXP-1).
def checked_checkpoint(value: str) -> str:
    parts = value.split("/")
    if not all(CHECKPOINT_PART.fullmatch(part) and part != ".." for part in parts):
        raise TrainingError(f"{value!r} is not a checkpoint path below ui/ of {VOLUME}: give it relative to ui/, such "
                            "as output/qwen2.5-0.5b-instruct/v0-20261212-101010/checkpoint-50, without '..' or an absolute path.")
    return value


# The folder of exports/ that holds one chat model's export: the Ollama name, with a tag other than latest after @.
def export_folder(ollama_name: str) -> str:
    repository, _, tag = ollama_name.partition(":")
    return repository if tag == "latest" else f"{repository}@{tag}"


# Check the worker image and the volumes, and create the training volume's folders.
def prepare_worker(project: Path, namespace: str, settings: config.Settings, *, verbose: int = 0) -> None:
    require_enabled(settings)
    image = image_name(namespace)
    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise TrainingError(f"The worker image {image} is missing. Build it with loaf build.")
    if subprocess.run(["docker", "volume", "inspect", f"{namespace}-models-research"], cwd=project,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        raise TrainingError(f"The volume {namespace}-models-research is missing. Run loaf download models or "
                            "loaf model import FOLDER --as NAME with a safetensors folder first.")
    prepare_volume(project, namespace, verbose=verbose)


# Runs in the serving Ollama container: the manifest digest that Ollama's HTTP API lists for each model, by name.
API_SCRIPT = """
import json, urllib.request
with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=30) as reply:
    print(json.dumps({model["name"]: model["digest"] for model in json.load(reply)["models"]}))
"""
# Runs inside the Ollama image on its volume, for the time that no Ollama serves: the same digest, which is the SHA-256
# of the model's manifest file. Ollama keeps current manifests as links below manifests-v2/ and older ones below
# manifests/, where the downgrade anchor can hold another document: prefer manifests-v2/ as Ollama does.
DIGEST_SCRIPT = """
import glob, hashlib, json, sys
found = {}
for name in sys.argv[1:]:
    repository, _, tag = name.partition(":")
    tag = tag or "latest"
    for root in ("manifests-v2", "manifests"):
        matches = glob.glob(f"/ollama/models/{root}/*/library/{repository}/{tag}")
        if matches:
            found[name] = hashlib.sha256(open(matches[0], "rb").read()).hexdigest()
            break
print(json.dumps(found))
"""


# The manifest digest of each named chat model that Ollama has. A running Ollama answers through its HTTP API; only
# without one the model volume is read.
def ollama_digests(project: Path, namespace: str, container: str | None, names: Sequence[str], *,
                   verbose: int = 0) -> dict[str, str]:
    if container:
        command = ["docker", "exec", container, "python3", "-c", API_SCRIPT]
        what = "Asking Ollama for its models"
    else:
        command = volume_command(namespace, f"{namespace}-models", "/ollama", "python3", "-c", DIGEST_SCRIPT, *names)
        what = "Reading the Ollama manifests"
    found = json.loads(run(command, project, verbose=verbose, what=what, stdout=subprocess.PIPE).stdout)
    return {name: found[name] for name in names if name in found}


# Whether Ollama has a model of this name. A running Ollama lists its models; without one the volume is searched for a
# manifest, or a saved Modelfile that offline startup would replay.
def chat_exists(project: Path, namespace: str, ollama_name: str, container: str | None = None) -> bool:
    if container:
        return ollama_name in ollama_digests(project, namespace, container, [ollama_name])
    repository, _, tag = ollama_name.partition(":")
    script = ('for file in /ollama/models/manifests*/*/library/"$1"/"$2" /ollama/config/"$1:$2".model; do '
              'test -f "$file" && exit 0; done; exit 1')
    command = volume_command(namespace, f"{namespace}-models", "/ollama", "sh", "-c", script, "sh", repository, tag)
    return probe(command, project, f"Looking for {ollama_name} in Ollama")


# An export replaces only the model that the last export of the same name created, never a kept version or another model
# (EXP-5, REL-2). A matching pending export may resume an import that already created the model.
def check_replaceable(project: Path, namespace: str, ollama_name: str, *, container: str | None = None,
                      pending: dict | None = None, verbose: int = 0) -> None:
    entry = find_export(outputs(project, namespace, container=container, verbose=verbose), ollama_name)
    if entry and entry.get(IMPORT_RECORD, {}).get("kept"):
        raise TrainingError(f"{ollama_name} is a kept version, which no export replaces. Choose another --as name, or "
                            f"remove it with loaf model rm {ollama_name}.")
    if chat_exists(project, namespace, ollama_name, container) and not (entry and entry["served"]):
        if not (pending is not None and pending_import_matches(
                project, namespace, PENDING + export_folder(ollama_name), ollama_name, pending, container,
                verbose=verbose)):
            raise TrainingError(f"Ollama already has {ollama_name}, which is not the model of an earlier export. Choose "
                                f"another --as name, or remove it with loaf model rm {ollama_name}.")


# The entry of outputs() for a chat model's export folder, or None.
def find_export(entries: Sequence[dict], ollama_name: str) -> dict | None:
    return next((entry for entry in entries if entry["name"] == export_folder(ollama_name)), None)


# Run a shell script on exports/, the working directory, with the folder names as its arguments.
def change_exports(project: Path, namespace: str, script: str, *names: str, what: str, verbose: int = 0) -> None:
    command = volume_command(namespace, volume_name(namespace), "/runs", "sh", "-ec",
                             f"cd /runs/{EXPORTS_FOLDER}; {script}", "sh", *names, writable=True)
    run(command, project, verbose=verbose, what=what)


def discard_export(project: Path, namespace: str, name: str, *, verbose: int = 0) -> None:
    change_exports(project, namespace, 'rm -rf -- "$1"', name, what=f"Removing {name}", verbose=verbose)


# Remove an unfinished export, unless its worker ended: with a manifest it only lacks the import, which a retry resumes.
def discard_unfinished(project: Path, namespace: str, name: str, *, verbose: int = 0) -> None:
    change_exports(project, namespace, 'test -f "$1/export-manifest.json" || rm -rf -- "$1"', name,
                   what=f"Removing {name}", verbose=verbose)


# Remove the folders of exports that never finished, except the one that is about to run, and make this one empty.
def reset_pending(project: Path, namespace: str, name: str, *, verbose: int = 0) -> None:
    change_exports(project, namespace,
                   f'for old in {PENDING}*; do [ "$old" = "$1" ] || rm -rf -- "$old"; done; rm -rf -- "$1"; mkdir -- "$1"',
                   name, what=f"Preparing {name}", verbose=verbose)


# Runs in the Ollama image with both research volumes read-only: whether the pending export's manifest still describes
# its template, GGUF, checkpoint files and base model, and the requested conversion.
PENDING_SCRIPT = """
import hashlib, json, pathlib, sys
runs, models = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
pending, checkpoint, options = sys.argv[3], sys.argv[4], json.loads(sys.argv[5])
HASHED = (".safetensors", ".json", ".jinja", ".txt", ".model", ".tiktoken")
def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
def matches(path, expected):
    return path.is_file() and path.stat().st_size == expected["size"] and sha256(path) == expected["sha256"]
def files(folder):
    return {path.name: {"size": path.stat().st_size, "sha256": sha256(path)}
            for path in sorted(folder.iterdir()) if path.is_file() and path.suffix in HASHED}
try:
    folder = runs / "exports" / pending
    manifest = json.loads((folder / "export-manifest.json").read_text())
    arguments = manifest["checkpoint"].get("args") or {}
    if (manifest["checkpoint"]["path"] != checkpoint
            or manifest["quantization"] != (options.get("quantization") or "Q8_0")
            or manifest["template"] != (options.get("template") or arguments.get("template"))
            or manifest["gguf"]["file"] != "model.gguf"
            or not matches(folder / "model.gguf", manifest["gguf"])):
        sys.exit(1)
    if "files" in manifest["checkpoint"] and files(runs / "ui" / checkpoint) != manifest["checkpoint"]["files"]:
        sys.exit(1)
    if base := manifest.get("base"):
        name = base["name"]
        if not isinstance(name, str) or "/" in name or name in ("", ".", ".."):
            sys.exit(1)
        identity = json.loads((models / name / "loaf-model.json").read_text())
        current = {"name": name, "source": identity.get("source"), "revision": identity.get("revision"),
                   "origin": identity.get("origin"),
                   "loaf_model_json_sha256": sha256(models / name / "loaf-model.json")}
        if any(base.get(key) != value for key, value in current.items()):
            sys.exit(1)
except (AttributeError, OSError, ValueError, KeyError, TypeError):
    sys.exit(1)
"""


# The command that checks a pending export in the Ollama image, with the training and research-model volumes read-only.
def pending_command(namespace: str, name: str, checkpoint: str, options: dict) -> list[str]:
    return [*base_command(), "-v", f"{volume_name(namespace)}:/runs:ro",
            "-v", f"{namespace}-models-research:/models:ro", "--entrypoint", "python3",
            models.image_name(namespace), "-c", PENDING_SCRIPT, "/runs", "/models", name, checkpoint,
            json.dumps({"quantization": options.get("quantization") or "Q8_0", "template": options.get("template")})]


# The manifest of a matching finished pending export of this checkpoint, or None.
def pending_manifest(project: Path, namespace: str, name: str, checkpoint: str, options: dict, *,
                     verbose: int = 0) -> dict | None:
    path = f"{EXPORTS_FOLDER}/{name}/export-manifest.json"
    if not volume_has(project, namespace, volume_name(namespace), "/runs", f"/runs/{path}"):
        return None
    try:
        manifest = json.loads(read_output(project, namespace, path, verbose=verbose))
        arguments = manifest["checkpoint"].get("args") or {}
        if (manifest["checkpoint"]["path"] != checkpoint
                or manifest["quantization"] != (options.get("quantization") or "Q8_0")
                or manifest["template"] != (options.get("template") or arguments.get("template"))):
            return None
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        return None
    if not probe(pending_command(namespace, name, checkpoint, options), project,
                 f"Checking the earlier export {name}"):
        return None
    return manifest


# Whether an earlier run left the matching finished GGUF of this checkpoint in the pending folder.
def resumable(project: Path, namespace: str, name: str, checkpoint: str, options: dict, *, verbose: int = 0) -> bool:
    return pending_manifest(project, namespace, name, checkpoint, options, verbose=verbose) is not None


# Whether the pending export's chat-import.json, when present, records the model that Ollama still serves.
def pending_import_matches(project: Path, namespace: str, name: str, ollama_name: str, manifest: dict,
                           container: str | None = None, *, verbose: int = 0) -> bool:
    path = f"/runs/{EXPORTS_FOLDER}/{name}/{IMPORT_RECORD}"
    if not volume_has(project, namespace, volume_name(namespace), "/runs", path):
        return True
    try:
        record = json.loads(read_output(project, namespace, f"{EXPORTS_FOLDER}/{name}/{IMPORT_RECORD}",
                                        verbose=verbose))
        if not isinstance(record, dict):
            return False
    except (OSError, ValueError, TypeError):
        return False
    live = ollama_digests(project, namespace, container, [ollama_name], verbose=verbose).get(ollama_name)
    return (record.get("chat") == ollama_name
            and record.get("gguf_sha256") == manifest.get("gguf", {}).get("sha256")
            and record.get("ollama_digest") is not None and record.get("ollama_digest") == live)


# Put an imported export in place of the previous one of its name; returns the folder's final name. The previous folder
# is moved aside first and removed only after the pending folder replaced it, so an interrupted finish can run again.
def finish_export(project: Path, namespace: str, pending: str, *, verbose: int = 0) -> str:
    name = pending.removeprefix(PENDING)
    change_exports(project, namespace,
                   'old=".old-$2"; if [ -e "$1" ]; then if [ -e "$2" ]; then rm -rf -- "$old"; mv -- "$2" "$old"; fi; '
                   'mv -- "$1" "$2"; rm -rf -- "$old"; elif [ -e "$2" ]; then rm -rf -- "$old"; '
                   'elif [ -e "$old" ]; then mv -- "$old" "$2"; '
                   'else echo "No export folder $1 or $2." >&2; exit 1; fi',
                   pending, name, what=f"Saving the export {name}", verbose=verbose)
    return name


# The checkpoint that was saved last among those that an export accepts.
def newest_checkpoint(project: Path, namespace: str, *, verbose: int = 0) -> dict:
    found = [entry for entry in checkpoints(project, namespace, verbose=verbose)
             if checkpoint_kind(entry) in ("LoRA", "full")]
    if not found:
        raise TrainingError("Luntu has no checkpoint that can be exported. Train on a model of /models first; "
                            "loaf research list shows every checkpoint.")
    return max(found, key=lambda entry: (entry["modified"], entry["step"] or 0))


# --- Versions of a chat model: loaf research keep and loaf model rm, through the running Ollama ---
OLLAMA_CONFIG = "/ollama/config"
# Offline startup replays the saved Modelfiles of OLLAMA_CONFIG, so a copy needs one and a removal deletes it.
KEEP_SCRIPT = f"""cd {OLLAMA_CONFIG}
ollama cp "$1" "$2" >&2
ollama show --modelfile "$2" > "$2.model.tmp"
mv -- "$2.model.tmp" "$2.model"
printf '{{"section": "kept version"}}' > "$2.loaf.json"
"""
REMOVE_SCRIPT = f"""cd {OLLAMA_CONFIG}
if ollama show --modelfile "$1" >/dev/null 2>&1; then
  # Ollama writes terminal control codes to a non-terminal too: keep its output only for a failure.
  out=$(ollama rm "$1" 2>&1) || {{ printf '%s\\n' "$out" | sed 's/\x1b\\[[?0-9;]*[A-Za-z]//g' >&2; exit 1; }}
fi
rm -f -- "$1.model" "$1.loaf.json"
"""


# Run one of the scripts above in the serving container.
def change_ollama(project: Path, container: str | None, script: str, *names: str, what: str, verbose: int = 0) -> None:
    run(["docker", "exec", "-e", "OLLAMA_HOST=127.0.0.1:11434", require_ollama(container), "sh", "-ec", script, "sh",
         *names], project, verbose=verbose, what=what)


def require_ollama(container: str | None) -> str:
    if container is None:
        raise TrainingError("No serving Ollama runs. Start it with loaf run first.")
    return container


# Save the current model of an export under NAME:VERSION, which later exports of NAME leave alone (EXP-9).
def keep_version(project: Path, namespace: str, name: str, version: str, container: str | None, *,
                 verbose: int = 0) -> str:
    source = chat_name(name)
    target = chat_name(f"{source.partition(':')[0]}:{version}")
    if target.endswith(":latest"):
        raise TrainingError("The version latest is the one that exports replace. Choose a fixed name, such as v1.")
    require_ollama(container)
    entries = outputs(project, namespace, container=container, verbose=verbose)
    entry = find_export(entries, source)
    if not entry or not entry["served"]:
        raise TrainingError(f"Ollama serves no exported model {source}. See loaf research list.")
    if find_export(entries, target) or chat_exists(project, namespace, target, container):
        raise TrainingError(f"{target} exists already. Choose another version, or remove it with loaf model rm {target}.")
    change_ollama(project, container, KEEP_SCRIPT, source, target, what=f"Keeping {target}", verbose=verbose)
    # Hard links: a later export replaces the folder of NAME, not its files, so the kept GGUF takes no extra space.
    folder = export_folder(target)
    change_exports(project, namespace, 'cp -al -- "$1" "$2"; rm -f -- "$2/$3"', entry["name"], folder, IMPORT_RECORD,
                   what=f"Saving the export {folder}", verbose=verbose)
    record = {**entry[IMPORT_RECORD], "chat": target, "kept": True}
    write_output(project, namespace, f"{EXPORTS_FOLDER}/{folder}/{IMPORT_RECORD}",
                 (json.dumps(record, indent=2) + "\n").encode(), verbose=verbose)
    return target


# Remove a chat model from Ollama with its saved definition and, if it came from an export, its export folder.
def remove_chat(project: Path, namespace: str, ollama_name: str, container: str | None, *, verbose: int = 0) -> None:
    change_ollama(project, container, REMOVE_SCRIPT, ollama_name, what=f"Removing {ollama_name}", verbose=verbose)
    for entry in outputs(project, namespace, container=container, verbose=verbose):
        if entry.get(IMPORT_RECORD, {}).get("chat") == ollama_name:
            discard_export(project, namespace, entry["name"], verbose=verbose)


# Convert a checkpoint below ui/ to a GGUF file in exports/ of the training volume. The worker fills the folder
# exports/.pending-NAME, which the caller renames after the import; a finished one of an earlier run is reused (EXP-3).
def export_gguf(project: Path, namespace: str, settings: config.Settings, checkpoint: str, ollama_name: str,
                options: dict, *, dry_run: bool, container: str | None = None, verbose: int = 0) -> tuple[str, list[str]]:
    """Check everything that can be refused, run export.py and return the export folder name and its command."""
    require_enabled(settings)
    checkpoint = checked_checkpoint(checkpoint)
    name = PENDING + export_folder(ollama_name)
    command = worker_command(namespace, checkpoint, name, options.get("quantization") or "Q8_0", options.get("template"))
    if dry_run:
        print("Would run: " + " ".join(map(str, command)))
        return name, command

    prepare_worker(project, namespace, settings, verbose=verbose)
    if not volume_has(project, namespace, volume_name(namespace), "/runs", f"/runs/{UI_FOLDER}/{checkpoint}/args.json"):
        raise TrainingError(f"{checkpoint} is no MS-SWIFT checkpoint below ui/ of {volume_name(namespace)}: it has no "
                            "args.json. Train in Luntu first and give the checkpoint folder relative to ui/.")
    pending = pending_manifest(project, namespace, name, checkpoint, options, verbose=verbose)
    check_replaceable(project, namespace, ollama_name, container=container, pending=pending, verbose=verbose)
    if pending is not None:
        print(f"The earlier export of {checkpoint} is complete and only lacks its import: importing it again.",
              flush=True)
        reset = f'for old in {PENDING}*; do [ "$old" = "$1" ] || rm -rf -- "$old"; done'
        change_exports(project, namespace, reset, name, what="Removing stale exports", verbose=verbose)
        return name, command
    reset_pending(project, namespace, name, verbose=verbose)
    run(command, project, verbose=verbose, what="Export", **captured(verbose))
    return name, command


# Keep a worker's output for its failure message, as the other stages do; -v streams it.
def captured(verbose: int) -> dict:
    return {} if verbose else {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}


# Register the pending export's GGUF as a chat model through Ollama's HTTP API, without stopping chat serving (EXP-5).
def register_export(project: Path, namespace: str, name: str, ollama_name: str, *, container: str | None,
                    verbose: int = 0, dry_run: bool = False) -> dict | None:
    """Check the running Ollama and network, run register.py and return its JSON answer."""
    command = registration_command(namespace, ollama_name, name)
    if dry_run:
        print("Would run: " + " ".join(map(str, command)))
        print(f"Would register {EXPORTS_FOLDER}/{name}/model.gguf as {ollama_name} through Ollama's HTTP API "
              "(/api/blobs/sha256:…, /api/create) while chat serving keeps running.")
        return None
    require_llm_network(project, namespace, container)
    result = run(command, project, verbose=verbose, what=f"Registering {ollama_name}", **captured(verbose))
    if not result.stdout:
        return None
    try:
        record = json.loads(result.stdout)
    except (ValueError, UnicodeDecodeError) as exc:
        raise TrainingError(f"Registering {ollama_name} returned an unreadable answer: {exc}") from exc
    if not isinstance(record, dict):
        raise TrainingError(f"Registering {ollama_name} returned an unexpected answer.")
    return record


# Record the chat model that an export became, next to the export manifest (EXP-5).
def record_import(project: Path, namespace: str, export: str, ollama_name: str, container: str | None = None, *,
                  verbose: int = 0) -> dict:
    digest = ollama_digests(project, namespace, container, [ollama_name], verbose=verbose).get(ollama_name)
    if digest is None:
        raise TrainingError(f"Ollama does not list {ollama_name} after the import.")
    manifest = json.loads(read_output(project, namespace, f"{EXPORTS_FOLDER}/{export}/export-manifest.json",
                                      verbose=verbose))
    record = {"chat": ollama_name, "gguf_sha256": manifest["gguf"]["sha256"], "size": manifest["gguf"]["size"],
              "ollama_digest": digest,
              "imported": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    write_output(project, namespace, f"{EXPORTS_FOLDER}/{export}/{IMPORT_RECORD}",
                 (json.dumps(record, indent=2) + "\n").encode(), verbose=verbose)
    return record


# --- Measuring an export through Ollama ---
# The command of the measurement worker: the research-llm network only, the dataset file read-only and the one export
# folder as the only writable mount, so the worker sees no model, no ui/ folder and no other export (EXP-8).
def measure_command(namespace: str, export: str, dataset: Path, kind: str | None, limit: int | None) -> list[str]:
    volume = volume_name(namespace)
    command = [*base_command(network=f"{namespace}_{LLM_NETWORK}"), "--label", f"{NAMESPACE_LABEL}={namespace}",
               "-e", "HOME=/tmp", "--workdir", "/tmp",
               "--mount", f"type=bind,src={dataset.resolve()},dst=/dataset/{dataset.name},readonly",
               "--mount", f"type=volume,src={volume},dst=/exports,volume-subpath={EXPORTS_FOLDER}/{export}"]
    arguments = [f"/dataset/{dataset.name}", *(["--type", kind] if kind else []),
                 *(["--limit", str(limit)] if limit else [])]
    return [*command, "--entrypoint", "python3", image_name(namespace), f"{SCRIPTS}/measure.py", *arguments]


# Check that the Ollama container is on the research-llm network that the measurement worker joins (RUI-6).
def require_llm_network(project: Path, namespace: str, container: str | None) -> None:
    hint = ("Enable [research.ui] (enabled = true or manual) and start the deployment with loaf run so that Ollama "
            f"joins the {LLM_NETWORK} network.")
    if container is None:
        raise TrainingError(f"No serving Ollama runs. Start one with loaf run offline or online. {hint}")
    network = f"{namespace}_{LLM_NETWORK}"
    result = subprocess.run(["docker", "inspect", "--format", "{{json .NetworkSettings.Networks}}", container],
                            cwd=project, capture_output=True, text=True, check=False)
    if result.returncode or network not in json.loads(result.stdout or "{}"):
        raise TrainingError(f"The running Ollama is not on the network {network}. {hint}")


# Measure an exported chat model through the running Ollama with the worker's EvalScope (EXP-7, EXP-8).
def measure_export(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], export: str,
                   dataset: str, options: dict, container: str | None, *, dry_run: bool, verbose: int = 0) -> dict | None:
    """Check everything that can be refused, run measure.py and return the export's latest measurement."""
    require_enabled(settings)
    limit, kind = options.get("limit"), options.get("type")
    if limit is not None and limit < 1:
        raise TrainingError("--limit must be a positive number of samples.")
    available = datasets(layer_dirs)
    if dataset not in available:
        raise TrainingError(f"{dataset} is no dataset of the settings layers: "
                            + (", ".join(available) or "there are no *.jsonl files") + f" in {DATASETS_DIR}/.")
    command = measure_command(namespace, export, available[dataset], kind, limit)
    if dry_run:
        print("Would run: " + " ".join(map(str, command)))
        return None

    prepare_worker(project, namespace, settings, verbose=verbose)
    entry = next((entry for entry in outputs(project, namespace, container=container, verbose=verbose) if entry["name"] == export), None)
    if entry is None:
        raise TrainingError(f"There is no export {export} in {volume_name(namespace)}. See loaf research list.")
    if not entry.get(IMPORT_RECORD) or not entry["served"]:
        raise TrainingError(f"Ollama does not serve the GGUF of export {export}: it is "
                            + ("not imported." if not entry.get(IMPORT_RECORD) else
                               f"no longer the model {entry[IMPORT_RECORD]['chat']}.") + " Only a served export is measured.")
    require_llm_network(project, namespace, container)
    run(command, project, verbose=verbose, what="Measurement", **captured(verbose))
    latest = next(entry for entry in outputs(project, namespace, container=container, verbose=verbose) if entry["name"] == export)
    if not latest["served"]:
        # Ollama replaced the model during the run, so the score may belong to another model: it is not kept.
        change_exports(project, namespace, 'last=$(ls -d -- "$1"/measure-* | sort | tail -n 1); rm -rf -- "$last"', export,
                       what="Discarding the measurement", verbose=verbose)
        raise TrainingError(f"Ollama no longer serves the GGUF of export {export}: the model "
                            f"{entry[IMPORT_RECORD]['chat']} changed during the measurement, which is discarded. "
                            "Measure again.")
    return latest.get("measurement")


# --- Listing the exports ---
# Runs inside the Ollama image: one JSON list of the export folders with their manifest and import record.
LIST_SCRIPT = """
import json, pathlib
found = []
for folder in sorted(pathlib.Path("/runs/exports").iterdir()):
    if not folder.is_dir() or folder.name.startswith("."):
        continue
    entry = {"name": folder.name}
    for record in ("export-manifest.json", "chat-import.json"):
        path = folder / record
        if path.is_file():
            entry[record] = json.loads(path.read_text())
    # The folder names are UTC times, so the last one is the latest measurement.
    done = sorted(folder.glob("measure-*/measurement.json"))
    if done:
        entry["measurement"] = json.loads(done[-1].read_text())
        entry["measurement"]["folder"] = done[-1].parent.name
    found.append(entry)
print(json.dumps(found))
"""
# Describe the export folders with the live Ollama digests: the entries of loaf research list.
def outputs(project: Path, namespace: str, *, container: str | None = None, verbose: int = 0) -> list[dict]:
    if subprocess.run(["docker", "volume", "inspect", volume_name(namespace)], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode or not volume_has(
            project, namespace, volume_name(namespace), "/runs", f"/runs/{EXPORTS_FOLDER}"):
        return []
    command = volume_command(namespace, volume_name(namespace), "/runs", "python3", "-c", LIST_SCRIPT)
    entries = json.loads(run(command, project, verbose=verbose, what="Listing the exports",
                             stdout=subprocess.PIPE).stdout)
    chats = sorted({entry[IMPORT_RECORD]["chat"] for entry in entries if IMPORT_RECORD in entry})
    live = ollama_digests(project, namespace, container, chats, verbose=verbose) if chats else {}
    for entry in entries:
        # Ollama still serves the export when the chat model's digest is the one that the import recorded.
        record = entry.get(IMPORT_RECORD)
        entry["served"] = bool(record) and live.get(record["chat"]) == record.get("ollama_digest")
    return entries


# Runs inside the Ollama image: the models that Luntu's model field takes.
MODELS_SCRIPT = """
import json, pathlib
root = pathlib.Path("/models")
found = []
for path in sorted(root.glob("*/loaf-model.json")):
    manifest = json.loads(path.read_text())
    found.append({"model": f"/models/{path.parent.name}", "source": manifest.get("origin") or manifest.get("source")})
# The Hugging Face cache names the folder of ORG/NAME models--ORG--NAME.
found += [{"model": path.name.removeprefix("models--").replace("--", "/", 1), "source": None}
          for path in sorted(root.glob("hub/models--*")) if any(path.glob("snapshots/*/config.json"))]
print(json.dumps(found))
"""


# The research models in the volume: pinned ones by path, downloads of Luntu by their Hugging Face name (EXP-6).
def research_models(project: Path, namespace: str, *, verbose: int = 0) -> list[dict]:
    volume = f"{namespace}-models-research"
    if subprocess.run(["docker", "volume", "inspect", volume], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        return []
    command = volume_command(namespace, volume, "/models", "python3", "-c", MODELS_SCRIPT)
    return json.loads(run(command, project, verbose=verbose, what="Listing the research models",
                          stdout=subprocess.PIPE).stdout)


# One line per research model.
def describe_models(entries: Sequence[dict]) -> list[str]:
    return [f"  {printable(entry['model'])}  " + (f"from {printable(entry['source'])}" if entry["source"] else
            "downloaded in Luntu; research export refuses its checkpoints") for entry in entries]


# One line per export folder.
def describe_outputs(entries: Sequence[dict]) -> list[str]:
    lines = []
    for entry in entries:
        manifest, record = entry.get("export-manifest.json"), entry.get(IMPORT_RECORD)
        if not manifest:
            lines.append(f"  {entry['name']}  incomplete export without export-manifest.json")
            continue
        chat = record["chat"] if record else "not imported"
        chat += " (kept)" if record and record.get("kept") else ""
        served = "served by Ollama" if entry["served"] else "not served by Ollama" if record else ""
        lines.append(f"  {entry['name']}  checkpoint {manifest['checkpoint']['path']}  chat {chat}  "
                     f"GGUF {manifest['gguf']['sha256'][:12]}  {served}".rstrip())
        if measurement := entry.get("measurement"):
            lines.append(f"    measured {measurement['score']:.4f} on {measurement['dataset']['name']} "
                         f"({measurement['dataset']['type']}, {measurement['samples']} samples) at "
                         f"{measurement['measured']}")
    return lines


# --- Listing the checkpoints of Luntu ---
# Runs inside the Ollama image: one JSON list of the checkpoint folders below ROOT (ui/ of the training volume), with
# the facts that choose one to export. trainer_state.json of a checkpoint holds the log up to its step: the last
# train loss and the last EvalScope scores, which MS-SWIFT logs as test_<dataset>. Luntu accounts can write all of
# it, so the values are reported, not trusted, and the SHA-256 of the state lets the list notice a change after export.
CHECKPOINT_SCRIPT = """
import hashlib, json, math, os, re, stat, sys
LIMIT = 16 << 20
def number(value):
    # Finite numbers only: no bool, NaN, infinity or integers too large for a float.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value) if isinstance(value, int) and abs(value) >= 2 ** 53 else value
    except OverflowError:
        return None
    return value if math.isfinite(value) else None
def load(path):
    # A regular file only (no link, FIFO or device that could block); hashed whole, parsed up to LIMIT bytes.
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None, None
    with os.fdopen(handle, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            return None, None
        digest, data = hashlib.sha256(), bytearray()
        try:
            while chunk := file.read(1 << 20):
                digest.update(chunk)
                if len(data) <= LIMIT:
                    data += chunk
        except OSError:
            return None, None
    try:
        value = json.loads(bytes(data)) if len(data) <= LIMIT else None
    except Exception:
        value = None
    return (value if isinstance(value, dict) else None), digest.hexdigest()
root, found = sys.argv[1], []
for folder, children, files in os.walk(root):
    depth = folder[len(root):].count(os.sep)
    if re.fullmatch(r"checkpoint-[0-9]+", os.path.basename(folder)) and "trainer_state.json" in files:
        children[:] = []
        state, digest = load(os.path.join(folder, "trainer_state.json"))
        arguments = (load(os.path.join(folder, "args.json"))[0] if "args.json" in files else None) or {}
        history = state.get("log_history") if state else None
        history = [entry for entry in history if isinstance(entry, dict)] if isinstance(history, list) else []
        loss = next((number(entry.get("loss")) for entry in reversed(history) if number(entry.get("loss")) is not None), None)
        scored = next((entry for entry in reversed(history)
                       if any(key.startswith("test_") and number(value) is not None for key, value in entry.items())), {})
        tuner, model = arguments.get("tuner_type") or arguments.get("train_type"), arguments.get("model")
        found.append({"path": os.path.relpath(folder, root), "step": number((state or {}).get("global_step")),
                      "tuner": tuner if isinstance(tuner, str) else None, "adapter": "adapter_config.json" in files,
                      "weights": {"adapter": "adapter_model.safetensors" in files, "config": "config.json" in files,
                                  "safetensors": any(name.endswith(".safetensors") for name in files)},
                      "plugins": bool(arguments.get("external_plugins")),
                      "model": model if isinstance(model, str) else None, "loss": loss,
                      "scores": dict(sorted((key, number(value)) for key, value in scored.items()
                                            if key.startswith("test_") and number(value) is not None)[:20]),
                      "scores_step": number(scored.get("step")), "eval_limit": number(arguments.get("eval_limit")),
                      "state_sha256": digest, "modified": os.lstat(os.path.join(folder, "trainer_state.json")).st_mtime})
    elif depth >= 9:
        children[:] = []
    elif "args.json" in files:
        # A run folder: its EvalScope, TensorBoard and log folders hold no checkpoints.
        children[:] = [child for child in children if child not in ("eval", "runs", "logs")]
print(json.dumps(found))
"""


# The checkpoints that Luntu and the workers saved below ui/: runs in natural order (v2 before v10), each run by step.
def checkpoints(project: Path, namespace: str, *, verbose: int = 0) -> list[dict]:
    target = f"/runs/{UI_FOLDER}"
    if subprocess.run(["docker", "volume", "inspect", volume_name(namespace)], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode or not volume_has(
            project, namespace, volume_name(namespace), "/runs", target):
        return []
    command = volume_command(namespace, volume_name(namespace), "/runs", "python3", "-c", CHECKPOINT_SCRIPT, target)
    found = json.loads(run(command, project, verbose=verbose, what="Listing the checkpoints",
                           stdout=subprocess.PIPE).stdout)

    def natural(text: str) -> list:
        return [(0, int(part), "") if index % 2 else (1, 0, part) for index, part in enumerate(re.split(r"([0-9]+)", text))]

    return sorted(found, key=lambda entry: (natural(os.path.dirname(entry["path"])), entry["step"] or 0))


# Text that Luntu accounts control, such as folder names: no control characters for the terminal, at most limit
# characters.
def printable(value: object, limit: int = 160) -> str:
    text = "".join(character if character.isprintable() else "?" for character in str(value))
    return text if len(text) <= limit else text[:limit - 3] + "..."


# What loaf research export makes of a checkpoint, by the export worker's own checks in its order: LoRA, full, or
# why it refuses. Only that the base model exists in the store is left to the export.
def checkpoint_kind(entry: dict) -> str:
    try:
        checked_checkpoint(entry["path"])
    except TrainingError:
        return "not exportable: path"
    if entry["plugins"]:
        return "not exportable: external plugins"
    model = PurePosixPath(entry["model"] or "")
    if str(model.parent) != "/models" or model.name in ("", ".", ".."):
        return "not exportable: base model not /models/NAME"
    weights = entry["weights"]
    if entry["tuner"] == "lora" and entry["adapter"]:
        return "LoRA" if weights["adapter"] else "not exportable: no adapter_model.safetensors"
    if entry["tuner"] == "full":
        return "full" if weights["safetensors"] and weights["config"] else "not exportable: no safetensors and config.json"
    return f"not exportable: {entry['tuner'] or 'no tuner in args.json'}"


# One line per checkpoint, with the export folders that were made from it. The step, loss and scores are those that
# the training logged; an export whose checkpoint state changed afterwards is marked (EXP-6).
def describe_checkpoints(found: Sequence[dict], exports: Sequence[dict]) -> list[str]:
    exported: dict[str, list[tuple[str, str | None]]] = {}
    for entry in exports:
        if manifest := entry.get("export-manifest.json"):
            state = manifest["checkpoint"].get("files", {}).get("trainer_state.json", {}).get("sha256")
            exported.setdefault(manifest["checkpoint"]["path"], []).append((entry["name"], state))
    lines = []
    for entry in found:
        parts = [printable(entry["path"]), checkpoint_kind(entry), f"base {printable(entry['model'] or 'unknown')}"]
        if entry["step"] is not None:
            parts.append(f"step {entry['step']:g}")
        if entry["loss"] is not None:
            parts.append(f"loss {entry['loss']:.4f}")
        parts += [f"{printable(key, 60)} {value:.4f}" for key, value in sorted(entry["scores"].items())]
        if entry["scores"] and entry["scores_step"] not in (None, entry["step"]):
            parts.append(f"(scored at step {entry['scores_step']:g})")
        if entry["scores"] and entry["eval_limit"] is not None:
            # The measurement of an export names its sample count too: compare scores of the same limit.
            parts.append(f"(eval_limit {entry['eval_limit']:g})")
        for name, state in exported.get(entry["path"], []):
            # The export hashed the regular file; an unreadable one, such as a link, cannot be compared.
            note = "" if state is None or state == entry["state_sha256"] else \
                " (trainer state unreadable)" if entry["state_sha256"] is None else \
                " (trainer state changed since the export)"
            parts.append(f"exported as {name}{note}")
        lines.append("  " + printable("  ".join(parts), limit=1000))
    return lines

