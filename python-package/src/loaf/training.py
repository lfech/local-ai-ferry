"""Research training: the MS-SWIFT worker image that trains, evaluates and exports models, and its outputs volume.

[research.training] enabled = true builds loaf/swift and turns on loaf research train, evaluate, export,
and compare. Each command runs one disposable worker container without a network. It reads the research
models volume and one dataset file read-only, and writes only to the research training volume. [research.ui] starts
the worker's MS-SWIFT web interface with the same mounts; insight.py plans its lifecycle.
"""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Sequence

from . import assets, config, models
from .deployment import Step

IMAGE = "loaf/swift"
UI_SERVICE = "research-ui"
# The published sign-in gate in front of the web UI, which has no accounts of its own.
GATE_SERVICE = "research-ui-gate"
GATE_SCRIPT = assets.DATA_DIR / "docker/swift/gate.py"
VOLUME = "research-training"
WORKER_USER = "1000:1000"
SCRIPTS = "/opt/loaf-swift"
LABEL = "loaf.research.worker"
DATASETS_DIR = Path("research/datasets")
# The research training subcommands, with the operands that each takes.
COMMANDS = {"train": "MODEL DATASET", "evaluate": "MODEL PROMPTS", "export": "RUN", "compare": "EVAL_RUN CHAT"}
QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")
OUTPUT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MANIFESTS = {"train": "adapter-manifest.json", "evaluate": "evaluation-manifest.json",
             "export": "export-manifest.json"}
# The web UI's own folder in the training volume. Loaf never reads release records from it.
UI_FOLDER = "ui"
SHM_SIZE = "2g"
# The records that loaf writes next to the worker's manifests.
IMPORT_RECORD = "chat-import.json"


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


# The CUDA variant of the worker image gets the GPUs; the CPU variant runs without them.
def uses_gpu(settings: config.Settings) -> bool:
    return settings.swift_image.endswith("cuda")


# Map the research training volume to the backup types that a default backup saves.
def backup_types(settings: config.Settings) -> tuple[str, ...]:
    return (VOLUME,) if enabled(settings) else ()


# A timestamped name for a run whose name the user did not choose.
def run_name(kind: str, now: datetime | None = None) -> str:
    return f"{kind}-{(now or datetime.now(timezone.utc)):%Y%m%d-%H%M%S}"


# Check a run or model name before it becomes a folder name or a container argument.
def checked_name(value: str, what: str) -> str:
    if not OUTPUT_NAME.fullmatch(value) or value == UI_FOLDER:
        raise TrainingError(f"{value!r} is not a valid {what}: use letters, digits, dots, hyphens and underscores, "
                            f"starting with a letter or digit, at most 64 characters; {UI_FOLDER} is the web UI's folder.")
    return value


# The Ollama name that a chat model is registered as: the rule of models.ini.
def chat_name(value: str) -> str:
    try:
        return models.chat_name(value)
    except ValueError as exc:
        raise TrainingError(str(exc)) from exc


# The file names of one chat model's comparison record and answers: a colon becomes @.
def comparison_files(ollama_name: str) -> tuple[str, str]:
    stem = ollama_name.replace(":", "@")
    return f"comparison-{stem}.json", f"ollama-answers-{stem}.jsonl"


# The dataset and prompt files of every settings layer's research/datasets by file name; a higher layer wins.
def datasets(layer_dirs: Sequence[Path]) -> dict[str, Path]:
    available = {}
    for layer in layer_dirs:
        for path in sorted((layer / DATASETS_DIR).glob("*.jsonl")):
            if path.is_file():
                available[path.name] = path
    return available


# Find a dataset or prompt file by its file name in the research/datasets folders of the settings layers.
def dataset_file(layer_dirs: Sequence[Path], name: str) -> Path:
    available = datasets(layer_dirs)
    file = name if name.endswith(".jsonl") else f"{name}.jsonl"
    if file != Path(file).name or file not in available:
        raise TrainingError(f"No settings layer has {DATASETS_DIR}/{file}. Available: "
                            f"{', '.join(sorted(available)) or 'none'}.")
    return Path(models.mountable(available[file]))


ROLES = ("system", "user", "assistant", "tool")


# Check a dataset or prompt file before a container starts, so a typo shows its file and line.
def check_dataset(path: Path, *, training: bool) -> int:
    """Return the number of records; raise TrainingError at the first malformed line."""
    count = 0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise TrainingError(f"Cannot read {path}: {exc}") from exc
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        where = f"{path.name} line {number}"
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TrainingError(f"{where} is not JSON: {exc.msg}.") from exc
        messages = record.get("messages") if isinstance(record, dict) else None
        if not isinstance(messages, list) or not messages:
            raise TrainingError(f'{where} needs a non-empty "messages" list.')
        for turn in messages:
            if (not isinstance(turn, dict) or turn.get("role") not in ROLES
                    or not isinstance(turn.get("content"), str)):
                raise TrainingError(f'{where}: each message needs a "role" of {", ".join(ROLES)} '
                                    'and a text "content".')
        roles = [turn["role"] for turn in messages]
        if training and roles[-1] != "assistant":
            raise TrainingError(f"{where} must end with an assistant answer to train on.")
        prompt = roles[:-1] if roles[-1] == "assistant" else roles
        if not training and (not prompt or prompt[-1] != "user"):
            raise TrainingError(f"{where} must end with a user turn, optionally followed by an assistant answer.")
        count += 1
    if not count:
        raise TrainingError(f"{path.name} has no records.")
    return count


# --- Disposable containers ---
# The docker run options that every disposable container of the training commands shares.
def base_command(*, user: str = WORKER_USER) -> list[str]:
    return ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--user", user, "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--tmpfs", "/tmp:rw,exec,size=4g",
            "--label", f"{LABEL}=1"]


# The command line of one worker script, with the dataset file mounted read-only when it has one.
def worker_command(namespace: str, settings: config.Settings, script: str, arguments: Sequence[str], *,
                   dataset: Path | None = None) -> list[str]:
    command = base_command()
    if uses_gpu(settings):
        command += ["--gpus", "all", "--shm-size", SHM_SIZE]
    command += ["-v", f"{namespace}-research-models:/models:ro", "-v", f"{volume_name(namespace)}:/runs"]
    if dataset is not None:
        command += ["-v", f"{dataset}:/datasets/{dataset.name}:ro"]

    return [*command, "--entrypoint", "python3", image_name(namespace), f"{SCRIPTS}/{script}", *arguments]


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


# Remove a folder of the training volume.
def remove_output(project: Path, namespace: str, path: str, *, verbose: int = 0) -> None:
    command = volume_command(namespace, volume_name(namespace), "/runs", "rm", "-rf", f"/runs/{path}", writable=True)
    run(command, project, verbose=verbose, what=f"Removing {path}")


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


# Check the worker image and the research models volume, then create the outputs volume the worker can write.
def prepare_worker(project: Path, namespace: str, settings: config.Settings, *, verbose: int = 0) -> None:
    require_enabled(settings)
    image = image_name(namespace)
    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise TrainingError(f"The worker image {image} is missing. Build it with loaf build.")
    if subprocess.run(["docker", "volume", "inspect", f"{namespace}-research-models"], cwd=project,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        raise TrainingError(f"The volume {namespace}-research-models is missing. Run loaf download models or "
                            "loaf import models with a [models.research.NAME] entry first.")
    prepare_volume(project, namespace, verbose=verbose)


# Create the outputs volume and the web UI's folder in it, owned by the worker's user, which the volume's root is not.
def prepare_volume(project: Path, namespace: str, *, verbose: int = 0) -> None:
    # Import here to keep the transfer dependency local.
    from .transfer import ensure_compose_volume

    ensure_compose_volume(project, namespace, VOLUME)
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
               "-v", f"{volume_name(namespace)}:/runs", "--entrypoint", "sh", models.image_name(namespace), "-c",
               f'mkdir -p /runs/{UI_FOLDER} && chown {WORKER_USER} /runs /runs/{UI_FOLDER}']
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


# Check that a research model folder exists in the volume.
def require_model(project: Path, namespace: str, model: str) -> None:
    checked_name(model, "research model name")
    if not volume_has(project, namespace, f"{namespace}-research-models", "/models", f"/models/{model}/loaf-model.json"):
        raise TrainingError(f"{model} is not a research model in {namespace}-research-models. Add a "
                            f"[models.research.{model}] entry and run loaf download models or loaf import models.")


# Refuse an output name that already exists, so earlier results stay intact.
def require_new_output(project: Path, namespace: str, name: str) -> None:
    if volume_has(project, namespace, volume_name(namespace), "/runs", f"/runs/{name}"):
        raise TrainingError(f"{name} already exists in {volume_name(namespace)}. Choose another --name.")


# --- The commands ---
# Print what a dry run would execute.
def preview(command: Sequence[str]) -> None:
    print("Would run: " + " ".join(map(str, command)))


# Train a LoRA adapter on a research model.
def train(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], model: str,
          dataset: str, name: str | None, options: dict, *, dry_run: bool, verbose: int = 0) -> str:
    """Run train.py in a disposable container and return the run name."""
    require_enabled(settings)
    name = checked_name(name or run_name("train"), "run name")
    file = dataset_file(layer_dirs, dataset)
    check_dataset(file, training=True)
    arguments = [model, file.name, name]
    for flag, key in (("--epochs", "epochs"), ("--learning-rate", "learning_rate"), ("--rank", "rank"),
                      ("--max-steps", "max_steps"), ("--seed", "seed"), ("--template", "template")):
        if options.get(key) is not None:
            arguments += [flag, str(options[key])]
    command = worker_command(namespace, settings, "train.py", arguments, dataset=file)

    if dry_run:
        preview(command)
        return name
    prepare_worker(project, namespace, settings, verbose=verbose)
    require_model(project, namespace, model)
    require_new_output(project, namespace, name)
    run(command, project, verbose=verbose, what="Training")
    return name


# Answer a prompt file with a research model, optionally with the adapter of a training run.
def evaluate(project: Path, namespace: str, settings: config.Settings, layer_dirs: Sequence[Path], model: str,
             prompts: str, name: str | None, options: dict, *, dry_run: bool, verbose: int = 0) -> str:
    """Run evaluate.py in a disposable container and return the evaluation name."""
    require_enabled(settings)
    name = checked_name(name or run_name("evaluate"), "evaluation name")
    file = dataset_file(layer_dirs, prompts)
    check_dataset(file, training=False)
    arguments = [model, file.name, name]
    if options.get("adapter"):
        arguments += ["--run", checked_name(options["adapter"], "run name")]
    if options.get("template"):
        arguments += ["--template", options["template"]]
    if uses_gpu(settings):
        arguments += ["--gpu-memory-share", str(settings.research_training_gpu_memory_share)]
    command = worker_command(namespace, settings, "evaluate.py", arguments, dataset=file)

    if dry_run:
        preview(command)
        return name
    prepare_worker(project, namespace, settings, verbose=verbose)
    require_model(project, namespace, model)
    require_new_output(project, namespace, name)
    run(command, project, verbose=verbose, what="Evaluation")
    return name


# The research model that a training run was made from, from its manifest.
def run_base(project: Path, namespace: str, run_folder: str, *, verbose: int = 0) -> str:
    try:
        manifest = json.loads(read_output(project, namespace, f"{run_folder}/adapter-manifest.json", verbose=verbose))
        return manifest["base"]["name"]
    except (TrainingError, ValueError, KeyError, TypeError) as exc:
        raise TrainingError(f"{run_folder} is not a training run with an adapter-manifest.json.") from exc


# Whether Ollama already has a model of this name: a manifest in the Ollama volume, or a saved Modelfile that
# offline startup would replay. Ollama versions keep manifests below manifests/ or manifests-v2/ by registry host.
def chat_exists(project: Path, namespace: str, ollama_name: str) -> bool:
    repository, _, tag = ollama_name.partition(":")
    script = ('for file in /ollama/models/manifests*/*/library/"$1"/"$2" /ollama/config/"$1:$2".model; do '
              'test -f "$file" && exit 0; done; exit 1')
    command = volume_command(namespace, f"{namespace}-ollama", "/ollama", "sh", "-c", script, "sh", repository, tag)
    return probe(command, project, f"Looking for {ollama_name} in Ollama")


# Merge a training run into a GGUF file; the caller imports it into Ollama.
def export_gguf(project: Path, namespace: str, settings: config.Settings, run_folder: str, name: str | None,
                options: dict, ollama_name: str, *, dry_run: bool, verbose: int = 0) -> tuple[str, list[str]]:
    """Run export.py for a training run and return the export name and its command."""
    require_enabled(settings)
    name = checked_name(name or run_name("export"), "export name")
    run_folder = checked_name(run_folder, "run name")
    quantization = options.get("quantization") or "Q8_0"
    if dry_run:
        arguments = ["MODEL", run_folder, name, "--quantization", quantization]
        command = worker_command(namespace, settings, "export.py", arguments)
        preview(command)
        return name, command

    prepare_worker(project, namespace, settings, verbose=verbose)
    if chat_exists(project, namespace, ollama_name):
        raise TrainingError(f"Ollama already has {ollama_name}. Choose another --as name; loaf does not replace models.")
    require_new_output(project, namespace, name)
    model = run_base(project, namespace, run_folder, verbose=verbose)
    arguments = [model, run_folder, name, "--quantization", quantization]
    if options.get("template"):
        arguments += ["--template", options["template"]]
    command = worker_command(namespace, settings, "export.py", arguments)
    try:
        run(command, project, verbose=verbose, what="Export")
    except TrainingError:
        # A failed export leaves no multi-gigabyte merged model behind.
        remove_output(project, namespace, f"{name}/merged", verbose=verbose)
        raise
    return name, command


# Record the chat model that an export became, next to the export manifest.
def record_import(project: Path, namespace: str, export: str, ollama_name: str, *, verbose: int = 0) -> dict:
    manifest = json.loads(read_output(project, namespace, f"{export}/export-manifest.json", verbose=verbose))
    record = {"chat": ollama_name, "gguf_sha256": manifest["gguf"]["sha256"], "size": manifest["gguf"]["size"],
              "imported": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    write_output(project, namespace, f"{export}/{IMPORT_RECORD}", (json.dumps(record, indent=2) + "\n").encode(),
                 verbose=verbose)
    return record


# --- Comparing the answers of MS-SWIFT and Ollama ---
# Normalise an answer for the exact match: surrounding whitespace does not count.
def same_answer(first: str, second: str) -> bool:
    return first.strip() == second.strip()


# Build the side-by-side record of the two answer lists.
def comparison(swift: Sequence[dict], ollama: Sequence[str], chat: str, blob: str, evaluation: str,
               answers_sha256: str) -> dict:
    rows = [{"messages": item["messages"], "swift": item["answer"], "ollama": answer,
             "match": same_answer(item["answer"], answer)} for item, answer in zip(swift, ollama)]
    matches = sum(row["match"] for row in rows)
    return {"evaluation": evaluation, "chat": chat, "chat_blob_sha256": blob, "answers_sha256": answers_sha256,
            "prompts": len(rows), "exact_matches": matches, "differences": len(rows) - matches, "rows": rows}


# Read the JSON lines of a worker's answers file.
def read_answers(data: bytes) -> list[dict]:
    try:
        rows = [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]
        for row in rows:
            row["messages"], row["answer"]
    except (ValueError, KeyError, TypeError) as exc:
        raise TrainingError("answers.jsonl has no messages and answer on each line.") from exc
    if not rows:
        raise TrainingError("answers.jsonl is empty.")
    return rows


# The container command that answers the prompts with a chat model in a private Ollama server. Ollama opens its
# model directory for writing, so the volume is mounted writable: without that its server answers every request with
# an error. The container has no network, and the script only reads models.
def compare_command(namespace: str, scratch: Path, chat: str) -> list[str]:
    return [*base_command(user="0:0"), "--cap-add", "DAC_OVERRIDE", "-e", "HOME=/tmp",
            "-v", f"{namespace}-ollama:/ollama", "-v", f"{models.mountable(scratch)}:/compare:ro",
            "--entrypoint", "python3", models.image_name(namespace), "/usr/local/lib/loaf/compare-chat.py", chat,
            "/compare/prompts.jsonl"]


# Answer the prompts of an MS-SWIFT evaluation with an Ollama chat model and record both side by side.
def compare(project: Path, namespace: str, settings: config.Settings, evaluation: str, chat: str, *, dry_run: bool,
            verbose: int = 0) -> dict | None:
    """Write the chat model's own answers and comparison record into the evaluation's folder, one pair of files per
    chat model; an existing record is never replaced. Return the comparison."""
    require_enabled(settings)
    evaluation = checked_name(evaluation, "evaluation name")
    ollama_name = chat_name(chat)
    record_file, answers_file = comparison_files(ollama_name)
    if dry_run:
        with models.scratch_folder() as folder:
            preview(compare_command(namespace, Path(folder), ollama_name))
        return None
    if not chat_exists(project, namespace, ollama_name):
        raise TrainingError(f"Ollama has no model {ollama_name}. Import one with loaf research export.")
    if volume_has(project, namespace, volume_name(namespace), "/runs", f"/runs/{evaluation}/{record_file}"):
        raise TrainingError(f"{evaluation} already has {record_file}. A comparison is never replaced; evaluate again "
                            "under another --name to compare once more.")

    data = read_output(project, namespace, f"{evaluation}/answers.jsonl", verbose=verbose)
    manifest = json.loads(read_output(project, namespace, f"{evaluation}/evaluation-manifest.json", verbose=verbose))
    answers_sha256 = sha256(data).hexdigest()
    if manifest.get("answers_sha256") != answers_sha256:
        raise TrainingError(f"{evaluation}/answers.jsonl differs from its evaluation-manifest.json.")
    swift = read_answers(data)
    with models.scratch_folder() as folder:
        scratch = Path(folder)
        (scratch / "prompts.jsonl").write_text("".join(json.dumps({"messages": row["messages"]}) + "\n"
                                                      for row in swift), encoding="utf-8")
        scratch.chmod(0o755)
        (scratch / "prompts.jsonl").chmod(0o644)
        result = run(compare_command(namespace, scratch, ollama_name), project, verbose=verbose,
                     what="Answering with Ollama", stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE if verbose < 2 else None)
    try:
        reply = json.loads(result.stdout)
        answers, blob = reply["answers"], reply["blob"]
    except (ValueError, KeyError, TypeError) as exc:
        raise TrainingError("The Ollama container returned no answers.") from exc
    if len(answers) != len(swift):
        raise TrainingError(f"Ollama answered {len(answers)} of {len(swift)} prompts.")

    record = comparison(swift, answers, ollama_name, blob, evaluation, answers_sha256)
    lines = "".join(json.dumps({"messages": row["messages"], "answer": answer}) + "\n"
                    for row, answer in zip(swift, answers))
    write_output(project, namespace, f"{evaluation}/{answers_file}", lines.encode(), verbose=verbose)
    write_output(project, namespace, f"{evaluation}/{record_file}", (json.dumps(record, indent=2) + "\n").encode(),
                 verbose=verbose)
    return record


# --- Listing the outputs ---
# Runs inside the Ollama image: one JSON list of the output folders with the records that they hold. The web UI's
# folder is skipped: loaf never reads release records from it.
LIST_SCRIPT = """
import json, pathlib
found = []
for folder in sorted(pathlib.Path("/runs").iterdir()):
    if not folder.is_dir() or folder.name == "ui":
        continue
    entry = {"name": folder.name, "comparisons": []}
    for record in ("adapter-manifest.json", "evaluation-manifest.json", "export-manifest.json", "chat-import.json"):
        path = folder / record
        if path.is_file():
            entry[record] = json.loads(path.read_text())
    for path in sorted(folder.glob("comparison-*.json")):
        data = json.loads(path.read_text())
        data.pop("rows", None)
        entry["comparisons"].append(data)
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


# Whether an export is releasable: Ollama serves the exported GGUF now, and an evaluation of the very adapter has
# a comparison record for that chat model, taken on the same GGUF and on answers that still match their manifest.
def releasable(export: dict, entries: Sequence[dict], live: dict[str, str]) -> bool:
    record = export.get(IMPORT_RECORD)
    if not record or live.get(record["chat"]) != record["gguf_sha256"]:
        return False
    adapter = export["export-manifest.json"]["adapter"]["manifest_sha256"]
    return any(entry.get("evaluation-manifest.json", {}).get("adapter_manifest_sha256") == adapter
               and comparison.get("chat") == record["chat"] and comparison.get("chat_blob_sha256") == record["gguf_sha256"]
               and comparison.get("answers_sha256") == entry["evaluation-manifest.json"].get("answers_sha256")
               for entry in entries for comparison in entry.get("comparisons", []))


# Describe the output folders with the live Ollama digests: the entries of loaf research list.
def outputs(project: Path, namespace: str, *, verbose: int = 0) -> list[dict]:
    if subprocess.run(["docker", "volume", "inspect", volume_name(namespace)], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        return []
    command = volume_command(namespace, volume_name(namespace), "/runs", "python3", "-c", LIST_SCRIPT)
    entries = json.loads(run(command, project, verbose=verbose, what="Listing the outputs",
                             stdout=subprocess.PIPE).stdout)
    for entry in entries:
        entry["kind"] = next((kind for kind, manifest in MANIFESTS.items() if manifest in entry), "other")

    chats = sorted({entry[IMPORT_RECORD]["chat"] for entry in entries if IMPORT_RECORD in entry})
    live = {}
    if chats:
        command = volume_command(namespace, f"{namespace}-ollama", "/ollama", "python3", "-c", DIGEST_SCRIPT, *chats)
        live = json.loads(run(command, project, verbose=verbose, what="Reading the Ollama manifests",
                              stdout=subprocess.PIPE).stdout)
    for entry in entries:
        if entry["kind"] == "export":
            entry["releasable"] = releasable(entry, entries, live)
            entry["live"] = live.get(entry.get(IMPORT_RECORD, {}).get("chat"))

    return entries


# One line per output folder.
def describe_outputs(entries: Sequence[dict]) -> list[str]:
    lines = []
    for entry in entries:
        detail = ""
        if entry["kind"] == "train":
            detail = f"adapter for {entry['adapter-manifest.json']['base']['name']}"
        elif entry["kind"] == "evaluate":
            manifest = entry["evaluation-manifest.json"]
            detail = f"{manifest['base']}" + (f" with {manifest['run']}" if manifest.get("run") else "")
            for record in entry["comparisons"]:
                detail += f"; {record['chat']}: {record['exact_matches']}/{record['prompts']} exact"
        elif entry["kind"] == "export":
            record = entry.get(IMPORT_RECORD)
            detail = f"GGUF of {entry['export-manifest.json']['adapter']['run']}"
            detail += f", chat {record['chat']}" if record else ", not imported"
            detail += "; releasable" if entry.get("releasable") else "; not releasable until compared"
        lines.append(f"  {entry['name']}  {entry['kind']}  {detail}".rstrip())
    return lines


# Print a training error in the CLI's expected format.
def print_error(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
