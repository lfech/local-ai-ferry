"""Typed jobs of Luntu's runner: validation against the MS-SWIFT schema, path rules and the worker command line.

Pure and free of aiohttp. A job is a dict `{id, account, project, type, model, dataset, arguments, gpus, autobatch}`;
a download job is `{id, account, type: "download", kind, repository, revision}`. Every refusal is a sentence in the list
that `validate_job` returns, so one request shows all its problems at once.
"""

import json
import math
import posixpath
import re

# RUI-8
TRAIN_TYPES = {"train-pt": "pt", "train-sft": "sft"}
DOWNLOAD_TYPE = "download"
# Arguments that load code, reach outside or publish: never accepted (RUI-12), whatever the form or the YAML says.
# `local_repo_path` points MS-SWIFT at a source repository to load model code from; `extra_eval_args` passes arbitrary
# EvalScope task settings (backends, judge endpoints) that Luntu's offline evaluation never needs.
# `model_kwargs` sets each key as an environment variable of the worker; only an upstream blocklist guards that (RUI-12).
REFUSED = ("external_plugins", "custom_register_path", "trust_remote_plugins", "push_to_hub", "hub_token", "use_hf",
           "use_ray", "ray_exp_name", "device_groups", "local_repo_path", "extra_eval_args",
           "model_kwargs")
REFUSED_PREFIXES = ("hub_", "swanlab_")
# Arguments that the job itself sets; the form must not contain them.
# `check_model` is off: with it MS-SWIFT asks www.modelscope.cn whether the local model is the latest (about 8 s of
# retries in a worker without network, and a lookup that is no business of an offline worker). ModelScope 1.37.1 has
# no offline environment variable that stops it.
MANAGED = ("model", "dataset", "output_dir", "check_model")
# What a training worker sees of the research datasets volume below /datasets, each mount read-only: the job's account
# dataset folders at /datasets/accounts/ID, the settings layers' samples at /datasets/samples and the downloaded
# datasets at /datasets/hub.
DATA_ROOTS = ("/datasets",)
DATASET_ARGUMENTS = ("val_dataset", "cached_dataset", "cached_val_dataset", "custom_dataset_info")
PATH_ARGUMENTS = {
    "val_dataset": DATA_ROOTS, "cached_dataset": DATA_ROOTS, "cached_val_dataset": DATA_ROOTS,
    "custom_dataset_info": DATA_ROOTS, "deepspeed": DATA_ROOTS, "adapters": ("/out", "/models", "/datasets", "/ckpt"),
    "resume_from_checkpoint": ("/out", "/models", "/ckpt"), "logging_dir": ("/out",),
}
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
JOB_ID = re.compile(r"[a-z0-9]{4,40}")
MODEL_PATH = re.compile(r"/models/(?:hub/)?[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
CHECKPOINT_PATH = re.compile(r"/ckpt/checkpoint-\d+")
INPUT_FILE = re.compile(r"/datasets/accounts/([a-z0-9]{4,40})/[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SAMPLE_SUFFIX = re.compile(r"#\d+$")
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
REVISION = re.compile(r"[0-9a-f]{40}|[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")
MAX_GLOBAL_BATCH = 4096
# Checkpoint evaluation (RUI-7) runs EvalScope on the job's own validation file, offline. The worker turns the file into
# this one folder; no named benchmark (which would be downloaded) is accepted (RUI-7).
EVAL_DATASETS = ("general_qa",)
EVAL_FOLDER = "/tmp/loaf-eval"
EVAL_SUBSET = "val"


def schema_index(document: dict) -> dict[str, dict]:
    """The fields of a `{groups: [{name, fields}]}` schema by name."""
    return {field["name"]: field for group in document["groups"] for field in group["fields"]}


def is_refused(name: str) -> bool:
    return name in REFUSED or name.startswith(REFUSED_PREFIXES)


def run_folder(job: dict) -> str:
    """The run folder of a job below ui/ of the training volume; the components were validated."""
    return f"luntu/{job['account']}/{job['project']}/{job['id']}"


def dataset_mounts(job: dict) -> list[tuple[str, str]]:
    """`(target in the worker, subpath of the research datasets volume)` for every dataset path that the job uses."""
    values = [job.get("dataset")]
    for name in DATASET_ARGUMENTS:
        value = (job.get("arguments") or {}).get(name)
        values.extend(value if isinstance(value, list) else [value])
    mounts = []
    for value in values:
        if not isinstance(value, str):
            continue
        path = SAMPLE_SUFFIX.sub("", value)
        if match := INPUT_FILE.fullmatch(path):
            mount = (f"/datasets/accounts/{match.group(1)}", f"accounts/{job['account']}/{match.group(1)}")
        elif path.startswith("/datasets/samples/"):
            mount = ("/datasets/samples", "samples")
        elif path.startswith("/datasets/hub/"):
            mount = ("/datasets/hub", "hub")
        else:
            continue
        if mount not in mounts:
            mounts.append(mount)
    return mounts


def source_folder(job: dict) -> str:
    """The run folder of the same account that holds the checkpoint at /ckpt (a chained training step)."""
    return f"luntu/{job['account']}/{job['source']['project']}/{job['source']['run']}"


def uses_checkpoint(job: dict) -> bool:
    values = [job.get("model")]
    for name in ("adapters", "resume_from_checkpoint"):
        value = (job.get("arguments") or {}).get(name)
        values.extend(value if isinstance(value, list) else [value])
    return any(isinstance(value, str) and value.startswith("/ckpt/") for value in values)


def check_path(value, roots, label: str) -> str | None:
    """None for an absolute normalized path below one of the roots, else the reason."""
    if not isinstance(value, str) or "\0" in value or not value.startswith("/"):
        return f"{label} must be an absolute path"
    path = SAMPLE_SUFFIX.sub("", value)
    if posixpath.normpath(path) != path or path.endswith("/") or ".." in path.split("/"):
        return f"{label} {value!r} is not a normalized path"
    if not any(path.startswith(root + "/") for root in roots):
        return f"{label} {value!r} must lie below {', '.join(roots)}"
    return None


def check_dataset_path(value, label: str) -> str | None:
    """None for a dataset file that a worker can see, else the reason."""
    if reason := check_path(value, DATA_ROOTS, label):
        return reason
    path = SAMPLE_SUFFIX.sub("", value)
    if path.startswith("/datasets/accounts/"):
        if not INPUT_FILE.fullmatch(path):
            return f"{label} {value!r} must be /datasets/accounts/ID/FILE with a plain file name"
    elif not path.startswith(("/datasets/samples/", "/datasets/hub/")):
        return f"{label} {value!r} must lie in /datasets/accounts, /datasets/samples or /datasets/hub"
    return None


NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
GENERATION_KEYS = ("max_tokens", "temperature", "top_p", "top_k", "repetition_penalty")
EVAL_DATASET_ARGS = {EVAL_DATASETS[0]: {"local_path": EVAL_FOLDER, "subset_list": [EVAL_SUBSET]}}


def flag_like(value) -> bool:
    """True for a text that MS-SWIFT's command line would read as an option: it starts with `-` and is no number."""
    return isinstance(value, str) and value.startswith("-") and not NUMBER.fullmatch(value)


def coerce(field: dict, value):
    """`(typed value, None)` or `(None, reason)` for a value of the schema field's type."""
    kind, name = field.get("type", "str"), field["name"]
    if kind == "bool":
        if isinstance(value, bool):
            return value, None
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true", None
        return None, f"{name} must be true or false"
    if kind == "int":
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            return None, f"{name} must be a whole number"
        return value, None
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None, f"{name} must be a number"
        return value, None
    if kind == "list":
        if not isinstance(value, list) or not all(isinstance(i, (str, int, float)) and not isinstance(i, bool)
                                                   for i in value):
            return None, f"{name} must be a list of strings or numbers"
        if any(flag_like(i) for i in value):
            return None, f"{name} must not hold an item that starts with -"
        return [str(i) if isinstance(i, str) else i for i in value], None
    if kind == "json":
        if isinstance(value, str) and flag_like(value):
            return None, f"{name} must not start with -"
        if isinstance(value, (dict, str)):
            return value, None
        return None, f"{name} must be an object or a string"
    if not isinstance(value, str) or "\0" in value:
        return None, f"{name} must be a string"
    if flag_like(value):
        return None, f"{name} must not start with -"
    choices = field.get("choices")
    if choices and value not in [str(choice) for choice in choices]:
        return None, f"{name} must be one of {', '.join(map(str, choices[:12]))}{', ...' if len(choices) > 12 else ''}"
    return value, None


def validate_arguments(arguments, fields: dict[str, dict]) -> tuple[dict, list[str]]:
    """The arguments typed by the schema, and every reason to refuse them."""
    if not isinstance(arguments, dict):
        return {}, ["arguments must be an object"]
    typed, errors = {}, []
    for name, value in arguments.items():
        if is_refused(name):
            errors.append(f"{name} is refused")
        elif name in MANAGED:
            errors.append(f"{name} is set by Luntu")
        elif name not in fields:
            errors.append(f"{name} is not an argument of this MS-SWIFT command")
        elif value is None:
            continue
        else:
            checked, reason = coerce(fields[name], value)
            if reason:
                errors.append(reason)
                continue
            if name == "eval_dataset_args" and checked != EVAL_DATASET_ARGS:
                errors.append("eval_dataset_args is set by Luntu: EvalScope reads the validation file of the job")
                continue
            if name == "eval_generation_config" and not (isinstance(checked, dict) and set(checked) <= set(GENERATION_KEYS)
                                                         and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                                 for v in checked.values())):
                errors.append(f"eval_generation_config must be an object of numbers: {', '.join(GENERATION_KEYS)}")
                continue
            if name == "eval_dataset" and not set(checked if isinstance(checked, list) else [checked]) <= set(EVAL_DATASETS):
                errors.append(f"eval_dataset must be {' or '.join(EVAL_DATASETS)}: named benchmarks need a download")
                continue
            typed[name] = checked
            if name in PATH_ARGUMENTS:
                for item in checked if isinstance(checked, list) else [checked]:
                    if name in DATASET_ARGUMENTS:
                        reason = check_dataset_path(item, name)
                    elif name != "deepspeed" or "/" in str(item):
                        reason = check_path(item, PATH_ARGUMENTS[name], name)
                    else:
                        reason = None
                    if reason:
                        errors.append(reason)
    return typed, errors


def validate_ids(job: dict) -> list[str]:
    errors = []
    for key, pattern in (("id", JOB_ID), ("account", NAME)) + ((("project", JOB_ID),) if job.get("type") != DOWNLOAD_TYPE else ()):
        if not isinstance(job.get(key), str) or not pattern.fullmatch(job[key]):
            errors.append(f"{key} is missing or malformed")
    return errors


def validate_download(job: dict) -> list[str]:
    errors = []
    if job.get("kind") not in ("model", "dataset"):
        errors.append("kind must be model or dataset")
    if not isinstance(job.get("repository"), str) or not REPOSITORY.fullmatch(job["repository"]):
        errors.append("repository must be owner/name")
    revision = job.get("revision") or "main"
    if (not isinstance(revision, str) or not REVISION.fullmatch(revision) or ".." in revision
            or revision.endswith(("/", ".lock")) or "//" in revision):
        errors.append("revision must be a branch, a tag or a 40-digit commit")
    return errors


def validate_job(job, schemas: dict[str, dict[str, dict]], *, online: bool = False) -> list[str]:
    """Every reason to refuse a job; an empty list means it may be queued. `schemas` maps `pt` and `sft` to fields (RUI-8, RUI-10)."""
    if not isinstance(job, dict):
        return ["the job must be an object"]
    errors = validate_ids(job)
    kind = job.get("type")
    if kind == DOWNLOAD_TYPE:
        return errors + ([] if online else ["downloads are not enabled"]) + validate_download(job)
    command = TRAIN_TYPES.get(kind)
    if command is None:
        return errors + [f"type must be one of {', '.join([*TRAIN_TYPES, DOWNLOAD_TYPE])}"]
    model = job.get("model")
    if not isinstance(model, str) or not (MODEL_PATH.fullmatch(model) or CHECKPOINT_PATH.fullmatch(model)):
        errors.append("model must be /models/NAME, /models/hub/NAME or /ckpt/checkpoint-N")
    if uses_checkpoint(job):
        source = job.get("source")
        if not (isinstance(source, dict) and all(isinstance(source.get(k), str) and JOB_ID.fullmatch(source[k])
                                                 for k in ("project", "run"))):
            errors.append("a checkpoint under /ckpt needs the source project and run")
    errors += [reason] if (reason := check_dataset_path(job.get("dataset"), "dataset")) else []
    _, argument_errors = validate_arguments(job.get("arguments"), schemas[command])
    errors += argument_errors
    gpus = job.get("gpus")
    if gpus is not None and not (isinstance(gpus, list) and all(isinstance(i, int) and not isinstance(i, bool) and i >= 0
                                                                 for i in gpus)):
        errors.append("gpus must be a list of GPU indices")
    batch = job.get("autobatch")
    if batch is not None:
        if not (isinstance(batch, dict) and isinstance(batch.get("global_batch"), int)
                and 0 < batch["global_batch"] <= MAX_GLOBAL_BATCH):
            errors.append("autobatch.global_batch must be a whole number up to 4096")
        elif batch.get("auto") and not isinstance(batch.get("model"), dict):
            errors.append("an automatic batch needs the model's memory facts")
    return errors


def yaml_scalar(value) -> str:
    """A YAML flow value; JSON is valid YAML. Floats need a dot before the exponent, or YAML 1.1 reads a string."""
    if isinstance(value, float):
        text = repr(value)
        mantissa, marker, exponent = text.partition("e")
        return text if "." in mantissa or not marker else f"{mantissa}.0e{exponent}"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(str(k), ensure_ascii=False)}: {yaml_scalar(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(yaml_scalar(item) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def to_yaml(arguments: dict) -> str:
    """The arguments as the configuration file of `swift sft CONFIG.yaml`, which `yaml.safe_load` reads."""
    return "".join(f"{name}: {yaml_scalar(value)}\n" for name, value in arguments.items() if value is not None)


def argument_vector(arguments: dict) -> list[str]:
    """`--name value...` for MS-SWIFT's command line, as MS-SWIFT's own YAML loader would expand them."""
    vector = []
    for name, value in arguments.items():
        if value is None:
            continue
        if isinstance(value, list):
            items = [str(item) for item in value]
        elif isinstance(value, bool):
            items = ["true" if value else "false"]
        elif isinstance(value, dict):
            items = [json.dumps(value, ensure_ascii=False)]
        else:
            items = [str(value)]
        # Second guard behind the validation: a value must never turn into an option of the command line.
        if bad := next((item for item in items if flag_like(item)), None):
            raise ValueError(f"{name}: the value {bad!r} would read as an option")
        vector.extend([f"--{name}", *items])
    return vector


def eval_arguments(path: str, limit: int = 50) -> dict:
    """The arguments that evaluate every saved checkpoint with EvalScope on the validation file `path`, offline."""
    return {"val_dataset": [path], "split_dataset_ratio": 0, "eval_use_evalscope": True, "eval_dataset": list(EVAL_DATASETS),
            "eval_dataset_args": EVAL_DATASET_ARGS,
            "eval_limit": limit}


def evaluation_files(arguments: dict) -> list[str]:
    """The validation files that the worker converts for EvalScope; empty when the job has no EvalScope evaluation."""
    if not arguments.get("eval_use_evalscope"):
        return []
    value = arguments.get("val_dataset")
    return [item for item in (value if isinstance(value, list) else [value]) if isinstance(item, str)]


def swift_arguments(job: dict, batch: dict | None = None) -> dict:
    """The complete arguments of a training job: the user's, the job's fixed ones and the batch values."""
    arguments = dict(job.get("arguments") or {})
    arguments.update(model=job["model"], dataset=[job["dataset"]], output_dir="/out", check_model=False)
    if batch:
        arguments.update(per_device_train_batch_size=batch["per_device_batch"],
                         gradient_accumulation_steps=batch["grad_accum"])
    return arguments
