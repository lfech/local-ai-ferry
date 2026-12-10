"""Research training: the MS-SWIFT worker image that trains, evaluates and exports models, and its outputs volume.

[research.training] enabled = true builds loaf/swift and turns on loaf research train, evaluate, export-model,
compare and outputs. Each command runs one disposable worker container without a network. It reads the research
models volume and one dataset file read-only, and writes only to the research training volume. [research.ui] starts
the worker's MS-SWIFT web interface with the same mounts; insight.py plans its lifecycle.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Sequence

from . import config, models
from .deployment import Step

IMAGE = "loaf/swift"
UI_SERVICE = "research-ui"
VOLUME = "research-training"
WORKER_USER = "1000:1000"
SCRIPTS = "/opt/loaf-swift"
LABEL = "loaf.research.worker"
DATASETS_DIR = Path("research/datasets")
# The research training subcommands, with the operands that each takes.
COMMANDS = {"train": "MODEL DATASET", "evaluate": "MODEL PROMPTS", "export-model": "RUN", "compare": "EVAL_RUN CHAT",
            "outputs": ""}
QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")
OUTPUT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CHAT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}(:[A-Za-z0-9][A-Za-z0-9._-]{0,63})?")
MANIFESTS = {"train": "adapter-manifest.json", "evaluate": "evaluation-manifest.json",
             "export-model": "export-manifest.json"}
# The records that loaf writes next to the worker's manifests.
IMPORT_RECORD = "chat-import.json"
COMPARISON_RECORD = "comparison.json"
OLLAMA_ANSWERS = "ollama-answers.jsonl"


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
    if not OUTPUT_NAME.fullmatch(value):
        raise TrainingError(f"{value!r} is not a valid {what}: use letters, digits, dots, hyphens and underscores, "
                            "starting with a letter or digit, at most 64 characters.")
    return value


# The Ollama name that a chat model is registered as: a bare name gets the tag latest.
def chat_name(value: str) -> str:
    if not CHAT_NAME.fullmatch(value):
        raise TrainingError(f"{value!r} is not a valid chat model name: use lowercase letters, digits, dots, hyphens "
                            "and underscores, with an optional :tag.")
    return value if ":" in value else f"{value}:latest"


# Find a dataset or prompt file by its file name in the research/datasets folders of the settings layers.
def dataset_file(layer_dirs: Sequence[Path], name: str) -> Path:
    available = {}
    for layer in layer_dirs:
        for path in sorted((layer / DATASETS_DIR).glob("*.jsonl")):
            available[path.name] = path
    file = name if name.endswith(".jsonl") else f"{name}.jsonl"
    if file != Path(file).name or file not in available:
        raise TrainingError(f"No settings layer has {DATASETS_DIR}/{file}. Available: "
                            f"{', '.join(sorted(available)) or 'none'}.")
    return Path(models.mountable(available[file]))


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
        command += ["--gpus", "all", "--ipc", "host"]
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


# Whether a path exists in a volume.
def volume_has(project: Path, namespace: str, volume: str, target: str, path: str) -> bool:
    command = volume_command(namespace, volume, target, "test", "-e", path)
    result = subprocess.run(command, cwd=project, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True)
    # test answers 0 or 1; anything else is Docker failing, for example without the local helper image.
    if result.returncode not in (0, 1):
        lines = (result.stderr or "").strip().splitlines()
        detail = lines[-1] if lines else f"exit status {result.returncode}"
        raise TrainingError(f"Cannot check {path} in {volume}: {detail}")
    return result.returncode == 0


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

    # Import here to keep the transfer dependency local.
    from .transfer import ensure_compose_volume

    ensure_compose_volume(project, namespace, VOLUME)
    # A new volume belongs to root; the worker runs as an unprivileged user and needs to write it.
    command = [*base_command(user="0:0"), "--cap-add", "CHOWN", "-v", f"{volume_name(namespace)}:/runs",
               "--entrypoint", "chown", image, WORKER_USER, "/runs"]
    run(command, project, verbose=verbose, what="Preparing the training volume")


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
    arguments = [model, file.name, name]
    if options.get("adapter"):
        arguments += ["--run", checked_name(options["adapter"], "run name")]
    if options.get("template"):
        arguments += ["--template", options["template"]]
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


# Whether Ollama already has a model of this name: its manifest file exists in the Ollama volume. Ollama versions
# keep manifests below manifests/ or manifests-v2/, under their registry host name.
def chat_exists(project: Path, namespace: str, ollama_name: str) -> bool:
    repository, _, tag = ollama_name.partition(":")
    script = 'for file in /ollama/models/manifests*/*/library/"$1"/"$2"; do test -f "$file" && exit 0; done; exit 1'
    command = volume_command(namespace, f"{namespace}-ollama", "/ollama", "sh", "-c", script, "sh", repository, tag)
    return subprocess.run(command, cwd=project, check=False, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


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
    run(command, project, verbose=verbose, what="Export")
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
def comparison(swift: Sequence[dict], ollama: Sequence[str], chat: str, blob: str, evaluation: str) -> dict:
    rows = [{"messages": item["messages"], "swift": item["answer"], "ollama": answer,
             "match": same_answer(item["answer"], answer)} for item, answer in zip(swift, ollama)]
    matches = sum(row["match"] for row in rows)
    return {"evaluation": evaluation, "chat": chat, "chat_blob_sha256": blob, "prompts": len(rows),
            "exact_matches": matches, "differences": len(rows) - matches, "rows": rows}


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


# The container command that answers the prompts with a chat model in a private Ollama server.
def compare_command(namespace: str, scratch: Path, chat: str) -> list[str]:
    command = [*base_command(user="0:0"), "--cap-add", "DAC_OVERRIDE", "-e", "HOME=/tmp",
               "-v", f"{namespace}-ollama:/ollama", "-v", f"{models.mountable(scratch)}:/compare:ro",
               "--entrypoint", "python3", models.image_name(namespace), "/usr/local/lib/loaf/compare-chat.py", chat,
               "/compare/prompts.jsonl"]
    return command


# Answer the prompts of an MS-SWIFT evaluation with an Ollama chat model and record both side by side.
def compare(project: Path, namespace: str, settings: config.Settings, evaluation: str, chat: str, *, dry_run: bool,
            verbose: int = 0) -> dict | None:
    """Write ollama-answers.jsonl and comparison.json into the evaluation's folder; return the comparison."""
    require_enabled(settings)
    evaluation = checked_name(evaluation, "evaluation name")
    ollama_name = chat_name(chat)
    if dry_run:
        with models.scratch_folder() as folder:
            preview(compare_command(namespace, Path(folder), ollama_name))
        return None
    if not chat_exists(project, namespace, ollama_name):
        raise TrainingError(f"Ollama has no model {ollama_name}. Import one with loaf research export-model.")

    swift = read_answers(read_output(project, namespace, f"{evaluation}/answers.jsonl", verbose=verbose))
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

    record = comparison(swift, answers, ollama_name, blob, evaluation)
    lines = "".join(json.dumps({"messages": row["messages"], "answer": answer}) + "\n"
                    for row, answer in zip(swift, answers))
    write_output(project, namespace, f"{evaluation}/{OLLAMA_ANSWERS}", lines.encode(), verbose=verbose)
    write_output(project, namespace, f"{evaluation}/{COMPARISON_RECORD}",
                 (json.dumps(record, indent=2) + "\n").encode(), verbose=verbose)
    return record


# --- Listing the outputs ---
# Runs inside the Ollama image: one JSON list of the output folders with the records that they hold.
LIST_SCRIPT = """
import json, pathlib
found = []
for folder in sorted(pathlib.Path("/runs").iterdir()):
    if not folder.is_dir():
        continue
    entry = {"name": folder.name, "files": sorted(path.name for path in folder.iterdir())}
    for record in ("adapter-manifest.json", "evaluation-manifest.json", "export-manifest.json", "chat-import.json",
                   "comparison.json"):
        path = folder / record
        if path.is_file():
            data = json.loads(path.read_text())
            if record == "comparison.json":
                data.pop("rows", None)
            entry[record] = data
    found.append(entry)
print(json.dumps(found))
"""


# Whether an export is releasable: an MS-SWIFT evaluation with the export's own adapter run was compared with the
# same chat model's GGUF in Ollama. A comparison of another adapter or of the bare base model does not count.
def releasable(export: dict, entries: Sequence[dict]) -> bool:
    record = export.get(IMPORT_RECORD)
    if not record:
        return False
    run = export.get(MANIFESTS["export-model"], {}).get("adapter", {}).get("run")
    return any(entry.get(MANIFESTS["evaluate"], {}).get("run") == run
               and entry.get(COMPARISON_RECORD, {}).get("chat") == record["chat"]
               and entry[COMPARISON_RECORD].get("chat_blob_sha256") == record["gguf_sha256"] for entry in entries)


# Describe the output folders for loaf research outputs.
def outputs(project: Path, namespace: str, *, verbose: int = 0) -> list[dict]:
    command = volume_command(namespace, volume_name(namespace), "/runs", "python3", "-c", LIST_SCRIPT)
    if subprocess.run(["docker", "volume", "inspect", volume_name(namespace)], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        return []
    entries = json.loads(run(command, project, verbose=verbose, what="Listing the outputs",
                             stdout=subprocess.PIPE).stdout)
    for entry in entries:
        entry["kind"] = next((kind for kind, manifest in MANIFESTS.items() if manifest in entry), "other")
        if entry["kind"] == "export-model":
            entry["releasable"] = releasable(entry, entries)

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
            if entry.get(COMPARISON_RECORD):
                record = entry[COMPARISON_RECORD]
                detail += f"; compared with {record['chat']}: {record['exact_matches']}/{record['prompts']} exact"
        elif entry["kind"] == "export-model":
            record = entry.get(IMPORT_RECORD)
            detail = f"GGUF of {entry['export-manifest.json']['adapter']['run']}"
            detail += f", chat {record['chat']}" if record else ", not imported"
            detail += "; releasable" if entry.get("releasable") else "; not releasable until compared"
        lines.append(f"{entry['name']}  {entry['kind']}  {detail}".rstrip())
    return lines


# Print a training error in the CLI's expected format.
def print_error(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
