"""Research training: the MS-SWIFT worker image, its web UI's support and the export of checkpoints to chat models.

[research.training] enabled = true builds loaf/swift and turns on loaf research export. The MS-SWIFT web UI trains and
evaluates; loaf only converts a checkpoint of its ui/ folder to a GGUF file in one disposable worker container
without a network, and registers that file with Ollama. [research.ui] starts the web UI; insight.py plans its lifecycle.
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Sequence

from . import assets, config, models

IMAGE = "loaf/swift"
UI_SERVICE = "research-ui"
# The published sign-in gate in front of the web UI, which has no accounts of its own.
GATE_SERVICE = "research-ui-gate"
GATE_SCRIPT = assets.DATA_DIR / "docker/swift/gate.py"
VOLUME = "models-training"
WORKER_USER = "1000:1000"
SCRIPTS = "/opt/loaf-swift"
LABEL = "loaf.research.worker"
DATASETS_DIR = Path("research/datasets")
COMMANDS = {"export": "CHECKPOINT", "measure": "EXPORT"}
QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")
# The web UI's own folder in the training volume. Loaf never reads release records from it.
UI_FOLDER = "ui"
EXPORTS_FOLDER = "exports"
# The records that loaf writes next to the worker's manifests.
IMPORT_RECORD = "chat-import.json"
# The internal network between Ollama and the research web UI, and the folder prefix of one measurement.
LLM_NETWORK = "research-llm"
MEASURE_TYPES = ("general_qa", "general_mcq")


# Report settings, files or services that prevent a training command.
class TrainingError(ValueError):
    """The research training command cannot run with the current settings, files or services."""


# Tag the worker image with the deployment namespace.
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# The volume that holds the worker's adapters, evaluations, exports and web interface outputs.
def volume_name(namespace: str) -> str:
    return f"{namespace}-{VOLUME}"


# Whether the training commands and the worker image are turned on.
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


# The command line of the export worker. The research models and the web UI's ui/ folder are read-only; the only
# writable mount is the volume's exports/ folder, through a volume subpath, so a worker cannot touch ui/ or the root.
def worker_command(namespace: str, checkpoint: str, export: str, quantization: str, template: str | None) -> list[str]:
    volume = volume_name(namespace)
    command = [*base_command(), "-e", "HOME=/tmp", "--workdir", "/tmp",
               "--mount", f"type=volume,src={namespace}-models-research,dst=/models,readonly",
               "--mount", f"type=volume,src={volume},dst=/ui,volume-subpath={UI_FOLDER},readonly",
               "--mount", f"type=volume,src={volume},dst=/exports,volume-subpath={EXPORTS_FOLDER}"]
    arguments = [checkpoint, export, "--quantization", quantization, *(["--template", template] if template else [])]
    return [*command, "--entrypoint", "python3", image_name(namespace), f"{SCRIPTS}/export.py", *arguments]


# Run a command and name the script that failed instead of Docker's exit status alone.
def run(command: Sequence[str], project: Path, *, verbose: int, what: str, **options) -> subprocess.CompletedProcess:
    if verbose >= 2:
        print("+ " + " ".join(map(str, command)), flush=True)
    result = subprocess.run(command, cwd=project, check=False, **options)
    if result.returncode:
        # A captured error stream is shown only now, its server log is long, so only the last lines.
        tail = "\n".join((result.stderr or b"").decode("utf-8", "replace").splitlines()[-15:])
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
        detail = (result.stderr or "").strip().splitlines()[-1:] or ["no message"]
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


# Write one file below an output folder of the training volume.
def write_output(project: Path, namespace: str, path: str, data: bytes, *, verbose: int = 0) -> None:
    command = volume_command(namespace, volume_name(namespace), "/runs", "sh", "-c", 'cat > "$1"', "sh",
                             f"/runs/{path}", writable=True)
    run(command, project, verbose=verbose, what=f"Writing {path}", input=data)


# Copy one file of the training volume to a host file.
def download_output(project: Path, namespace: str, path: str, target: Path, *, verbose: int = 0) -> None:
    command = volume_command(namespace, volume_name(namespace), "/runs", "cat", f"/runs/{path}")
    with target.open("wb") as output:
        run(command, project, verbose=verbose, what=f"Copying {path}", stdout=output)


# --- Web UI accounts: the gate's accounts file, which the loaf administrator manages with loaf research ui-account ---
ACCOUNTS_HEADER = ("# MS-SWIFT web UI accounts of the sign-in gate: NAME:scrypt hash. Manage them with\n"
                   "# loaf research ui-account NAME [--remove]; the gate reads this file when it starts.\n")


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
        raise TrainingError(f"Cannot read the web UI accounts file {path}: {exc}") from exc


# Replace the accounts file atomically with owner-only permissions.
def write_accounts(path: Path, accounts: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(ACCOUNTS_HEADER + "".join(f"{name}:{stored}\n" for name, stored in sorted(accounts.items())))
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


# Check an account name: lower-case letters, digits, dots, hyphens and underscores.
def account_name(value: str) -> str:
    if not gate_module().ACCOUNT_NAME.fullmatch(value):
        raise TrainingError(f"{value!r} is not a valid web UI account name: use lower-case letters, digits, dots, "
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
    return password, existed


# Remove an account; a name that has none is an error.
def remove_account(path: Path, name: str) -> None:
    accounts = read_accounts(path)
    if account_name(name) not in accounts:
        raise TrainingError(f"The web UI has no account {name}.")
    del accounts[name]
    write_accounts(path, accounts)


# The web UI starts only behind its gate, and the gate only with at least one account.
def require_accounts(path: Path) -> None:
    if not read_accounts(path):
        raise TrainingError(f"The MS-SWIFT web UI has no accounts in {path}. Create one with "
                            "loaf research ui-account NAME.")


# --- Preparing the worker ---
# Refuse the commands while training is off.
def require_enabled(settings: config.Settings) -> None:
    if not enabled(settings):
        raise TrainingError("Research training is off. Set [research.training] enabled = true in config.ini and run "
                            "loaf build.")


# Create the training volume with the web UI's and the exports' folders, owned by the worker's user.
def prepare_volume(project: Path, namespace: str, *, verbose: int = 0) -> None:
    # Import here to keep the transfer dependency local.
    from .transfer import ensure_compose_volume

    ensure_compose_volume(project, namespace, VOLUME)
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
               "-v", f"{volume_name(namespace)}:/runs", "--entrypoint", "sh", models.image_name(namespace), "-c",
               f'mkdir -p /runs/{UI_FOLDER} /runs/{EXPORTS_FOLDER} && '
               f'chown {WORKER_USER} /runs /runs/{UI_FOLDER} /runs/{EXPORTS_FOLDER}']
    run(command, project, verbose=verbose, what="Preparing the training volume")


# The folder that the web UI mounts read-only at /datasets: a copy of the datasets of every settings layer.
def ui_datasets_dir(project: Path, namespace: str) -> Path:
    return assets.data_path(project, Path(f"dist/research/{namespace}-ui-datasets"))


# Copy the datasets of the settings layers into the web UI's folder, which then holds exactly these files.
def copy_ui_datasets(layer_dirs: Sequence[Path], target: Path) -> None:
    import shutil

    target.mkdir(parents=True, exist_ok=True)
    available = datasets(layer_dirs)
    for stale in target.iterdir():
        if stale.name not in available:
            shutil.rmtree(stale) if stale.is_dir() and not stale.is_symlink() else stale.unlink()
    for name, source in available.items():
        # copy2 keeps the source's permissions, so an owner-only dataset stays owner-only.
        pending = target / f".{name}.tmp"
        shutil.copy2(source, pending)
        pending.replace(target / name)


# Prepare what the web UI's containers need: an account for the gate, its folder in the volume and the datasets.
def prepare_ui(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], *,
               verbose: int = 0) -> None:
    require_accounts(accounts_file(project, settings))
    copy_ui_datasets(layer_dirs, ui_datasets_dir(project, namespace))
    prepare_volume(project, namespace, verbose=verbose)


# --- The export ---
# One path component of a checkpoint below ui/: letters, digits and . _ - @ + = only, so '..' and options never pass.
CHECKPOINT_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+=-]{0,127}")


# Check a checkpoint path relative to ui/ before it reaches a container: no '..', absolute path or odd character.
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


# The stock Ollama CLI in a running serving container; it only reads.
def ollama_exec(container: str, *arguments: str) -> list[str]:
    return ["docker", "exec", "-e", "OLLAMA_HOST=127.0.0.1:11434", container, "ollama", *arguments]


# Whether the Ollama volume has a model of this name: a manifest, or a saved Modelfile that offline startup would
# replay. Ollama versions keep manifests below manifests/ or manifests-v2/ by registry host.
def chat_exists(project: Path, namespace: str, ollama_name: str) -> bool:
    repository, _, tag = ollama_name.partition(":")
    script = ('for file in /ollama/models/manifests*/*/library/"$1"/"$2" /ollama/config/"$1:$2".model; do '
              'test -f "$file" && exit 0; done; exit 1')
    command = volume_command(namespace, f"{namespace}-models", "/ollama", "sh", "-c", script, "sh", repository, tag)
    return probe(command, project, f"Looking for {ollama_name} in Ollama")


# Convert a checkpoint of the web UI to a GGUF file in exports/ of the training volume.
def export_gguf(project: Path, namespace: str, settings: config.Settings, checkpoint: str, ollama_name: str,
                options: dict, *, dry_run: bool, verbose: int = 0) -> tuple[str, list[str]]:
    """Check everything that can be refused, run export.py and return the export folder name and its command."""
    require_enabled(settings)
    checkpoint = checked_checkpoint(checkpoint)
    name = export_folder(ollama_name)
    command = worker_command(namespace, checkpoint, name, options.get("quantization") or "Q8_0", options.get("template"))
    if dry_run:
        print("Would run: " + " ".join(map(str, command)))
        return name, command

    prepare_worker(project, namespace, settings, verbose=verbose)
    if not volume_has(project, namespace, volume_name(namespace), "/runs", f"/runs/{UI_FOLDER}/{checkpoint}/args.json"):
        raise TrainingError(f"{checkpoint} is no MS-SWIFT checkpoint below ui/ of {volume_name(namespace)}: it has no "
                            "args.json. Train in the web UI first and give the checkpoint folder relative to ui/.")
    if chat_exists(project, namespace, ollama_name):
        raise TrainingError(f"Ollama already has {ollama_name}. Choose another --as name; loaf does not replace models.")
    if volume_has(project, namespace, volume_name(namespace), "/runs", f"/runs/{EXPORTS_FOLDER}/{name}"):
        raise TrainingError(f"{EXPORTS_FOLDER}/{name} already exists in {volume_name(namespace)}. Choose another "
                            "--as name.")
    run(command, project, verbose=verbose, what="Export")
    return name, command


# Record the chat model that an export became, next to the export manifest.
def record_import(project: Path, namespace: str, export: str, ollama_name: str, *, verbose: int = 0) -> dict:
    manifest = json.loads(read_output(project, namespace, f"{EXPORTS_FOLDER}/{export}/export-manifest.json",
                                      verbose=verbose))
    record = {"chat": ollama_name, "gguf_sha256": manifest["gguf"]["sha256"], "size": manifest["gguf"]["size"],
              "imported": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    write_output(project, namespace, f"{EXPORTS_FOLDER}/{export}/{IMPORT_RECORD}",
                 (json.dumps(record, indent=2) + "\n").encode(), verbose=verbose)
    return record


# --- Measuring an export through Ollama ---
# The command of the measurement worker: the research-llm network only, the dataset file read-only and the one export
# folder as the only writable mount, so the worker sees no model, no web UI folder and no other export.
def measure_command(namespace: str, export: str, dataset: Path, kind: str | None, limit: int | None) -> list[str]:
    volume = volume_name(namespace)
    command = [*base_command(network=f"{namespace}_{LLM_NETWORK}"), "-e", "HOME=/tmp", "--workdir", "/tmp",
               "--mount", f"type=bind,src={dataset.resolve()},dst=/dataset/{dataset.name},readonly",
               "--mount", f"type=volume,src={volume},dst=/exports,volume-subpath={EXPORTS_FOLDER}/{export}"]
    arguments = [f"/dataset/{dataset.name}", *(["--type", kind] if kind else []),
                 *(["--limit", str(limit)] if limit else [])]
    return [*command, "--entrypoint", "python3", image_name(namespace), f"{SCRIPTS}/measure.py", *arguments]


# Check that the Ollama container is on the research-llm network that the measurement worker joins.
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


# Measure an exported chat model through the running Ollama with the worker's EvalScope.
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
    run(command, project, verbose=verbose, what="Measurement")
    latest = next(entry for entry in outputs(project, namespace, container=container, verbose=verbose) if entry["name"] == export)
    return latest.get("measurement")


# --- Listing the exports ---
# Runs inside the Ollama image: one JSON list of the export folders with their manifest and import record.
LIST_SCRIPT = """
import json, pathlib
found = []
for folder in sorted(pathlib.Path("/runs/exports").iterdir()):
    if not folder.is_dir():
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
# Runs inside the Ollama image: the GGUF blob that each named chat model's manifest has now, read from the volume.
DIGEST_SCRIPT = """
import glob, json, sys
found = {}
for name in sys.argv[1:]:
    repository, _, tag = name.partition(":")
    for path in glob.glob(f"/ollama/models/manifests*/*/library/{repository}/{tag}"):
        for layer in json.load(open(path)).get("layers", []):
            if layer.get("mediaType") == "application/vnd.ollama.image.model":
                found[name] = layer["digest"].removeprefix("sha256:")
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
    live = {}
    if chats and container:
        # A running Ollama names the blob of each model in `ollama show --modelfile`: FROM .../blobs/sha256-DIGEST.
        for chat in chats:
            shown = subprocess.run(ollama_exec(container, "show", chat, "--modelfile"), cwd=project, check=False,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            found = re.search(rb"^FROM\s+\S*sha256-([0-9a-f]{64})\s*$", shown.stdout, re.MULTILINE) \
                if shown.returncode == 0 else None
            if found:
                live[chat] = found.group(1).decode()
    elif chats:
        command = volume_command(namespace, f"{namespace}-models", "/ollama", "python3", "-c", DIGEST_SCRIPT, *chats)
        live = json.loads(run(command, project, verbose=verbose, what="Reading the Ollama manifests",
                              stdout=subprocess.PIPE).stdout)
    for entry in entries:
        # Ollama still serves the export when the chat model's current GGUF is the exported one.
        record = entry.get(IMPORT_RECORD)
        entry["served"] = bool(record) and live.get(record["chat"]) == record["gguf_sha256"]
    return entries


# One line per export folder.
def describe_outputs(entries: Sequence[dict]) -> list[str]:
    lines = []
    for entry in entries:
        manifest, record = entry.get("export-manifest.json"), entry.get(IMPORT_RECORD)
        if not manifest:
            lines.append(f"  {entry['name']}  incomplete export without export-manifest.json")
            continue
        chat = record["chat"] if record else "not imported"
        served = "served by Ollama" if entry["served"] else "not served by Ollama" if record else ""
        lines.append(f"  {entry['name']}  checkpoint {manifest['checkpoint']['path']}  chat {chat}  "
                     f"GGUF {manifest['gguf']['sha256'][:12]}  {served}".rstrip())
        if measurement := entry.get("measurement"):
            lines.append(f"    measured {measurement['score']:.4f} on {measurement['dataset']['name']} "
                         f"({measurement['dataset']['type']}, {measurement['samples']} samples) at "
                         f"{measurement['measured']}")
    return lines


# --- Listing the checkpoints of the web UI ---
# Runs inside the Ollama image: one JSON list of the checkpoint folders below ROOT (ui/ of the training volume), with
# the facts that choose one to export. trainer_state.json of a checkpoint holds the log up to its step: the last
# train loss and the last EvalScope scores, which MS-SWIFT logs as test_<dataset>. Web UI operators can write all of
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
                      "state_sha256": digest})
    elif depth >= 6:
        children[:] = []
    elif "args.json" in files:
        # A run folder: its EvalScope, TensorBoard and log folders hold no checkpoints.
        children[:] = [child for child in children if child not in ("eval", "runs", "logs")]
print(json.dumps(found))
"""


# The checkpoints that the web UI saved below ui/: runs in natural order (v2 before v10), each run by step.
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


# Text that web UI operators control, such as folder names: no control characters for the terminal, at most limit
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
# the web UI logged; an export whose checkpoint state changed afterwards is marked.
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

