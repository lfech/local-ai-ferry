"""Typed jobs of Luntu's runner: validation against the MS-SWIFT schema, path rules and the worker command line.

Pure and free of aiohttp. A training job is a dict `{id, account, project, type, model, datasets, arguments, gpus,
autobatch}`; a download job is `{id, account, type: "download", kind, repository, revision}`; a prepare job is
`{id, account, type: "prepare", source, dataset}`; an export job is `{id, account, project, type: "export", checkpoint,
name}`. Every refusal is a sentence in the list that `validate_job` returns, so one request shows all its problems at
once.
"""

import json
import math
import posixpath
import re

# RUI-8
TRAIN_TYPES = {"train-pt": "pt", "train-sft": "sft", "train-rlhf": "rlhf"}
DOWNLOAD_TYPE = "download"
# A prepare job turns one subfolder of the dataset sources into a pt corpus in a new dataset folder (RUI-15).
PREPARE_TYPE = "prepare"
# A generate job turns a text dataset into a messages dataset with a teacher model (Ollama chat model or research model).
GENERATE_TYPE = "generate"
# An export job converts one checkpoint below ui/ to GGUF and registers it with Ollama under a free chat model name
# (RUI-17, EXP-5).
EXPORT_TYPE = "export"
EXPORT_QUANTIZATION = "Q8_0"
EXPORT_QUANTIZATIONS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "F16")
EXPORT_TEMPLATE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
EVALUATE_TYPE = "evaluate"
# A promote job merges a full-parameter or LoRA checkpoint into a new research model folder below /models (G4).
PROMOTE_TYPE = "promote"
OLLAMA_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}(?::[A-Za-z0-9][A-Za-z0-9._-]{0,127})?")
RESEARCH_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
# What an account types as a name.
NAME_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,80}")
EXPORT_PENDING = ".pending-"
SOURCE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,127}")
# Arguments that load code, reach outside or publish: never accepted (RUI-12), whatever the form or the YAML says.
# `local_repo_path` points MS-SWIFT at a source repository to load model code from; `extra_eval_args` passes arbitrary
# EvalScope task settings (backends, judge endpoints) that Luntu's offline evaluation never needs.
# `model_kwargs` sets each key as an environment variable of the worker; only an upstream blocklist guards that (RUI-12).
REFUSED = ("external_plugins", "custom_register_path", "trust_remote_plugins", "push_to_hub", "hub_token", "use_hf",
           "use_ray", "ray_exp_name", "device_groups", "local_repo_path", "extra_eval_args",
           "model_kwargs",
           "advantage_estimator", "advantage_reweight", "async_generate", "center_rewards_coefficient", "chord_enable_phi_function", "chord_mu_decay_steps",
           "chord_mu_peak", "chord_mu_valley", "chord_mu_warmup_steps", "chord_sft_dataset", "chord_sft_per_device_train_batch_size", "cliprange",
           "cliprange_value", "completion_length_limit_scope", "cosine_max_len", "cosine_max_len_value_correct", "cosine_max_len_value_wrong", "cosine_min_len_value_correct",
           "cosine_min_len_value_wrong", "delta", "discopop_tau", "dynamic_sample",
           "enable_flattened_weight_sync", "epsilon", "epsilon_high", "fipo_clip_high_only", "fipo_clip_range", "fipo_decay_rate",
           "fipo_safety_threshold", "gamma", "generation_batch_size", "gkd_logits_topk", "gym_env", "importance_sampling_level",
           "kl_coef", "kl_in_reward", "lam", "ld_alpha", "lmbda",
           "local_rollout_forward_batch_size", "log_completions", "log_entropy", "log_rollout_offpolicy_metrics", "loss_weights", "max_completion_length",
           "max_resample_times", "max_turns", "min_p", "missing_eos_penalty", "move_model_batches", "multi_turn_scheduler",
           "num_generations", "num_generations_eval", "num_iterations", "num_mini_batches", "num_ppo_epochs", "num_sample_generations",
           "off_policy_sequence_mask_delta", "offload_model", "offload_optimizer", "offload_teacher_model", "overlong_filter", "real_tau",
           "ref_adapters", "ref_model", "ref_model_mixup_alpha", "ref_model_revision", "ref_model_sync_steps", "ref_model_type",
           "repetition_max_penalty", "repetition_n_grams", "response_length", "reward_adapters", "reward_funcs", "reward_model",
           "reward_model_plugin", "reward_model_revision", "reward_model_type", "reward_template", "reward_weights", "rlsd_lambda",
           "rlsd_lambda_decay_steps", "rlsd_lambda_warmup_steps", "rlsd_negative_only", "rlsd_reweight_clip_range", "rollout_importance_sampling_mode", "rollout_importance_sampling_threshold",
           "scale_rewards", "sdar_gate_beta", "sdar_loss_coef", "seq_kd", "sft_alpha",
           "sleep_level", "soft_cache_length", "soft_max_length", "steps_per_generation", "sync_ref_model",
           "tau_neg", "tau_pos", "teacher_adapters", "teacher_deepspeed", "teacher_kl_coef", "teacher_model",
           "teacher_model_revision", "teacher_model_server", "teacher_model_type", "teacher_tag_key", "top_entropy_quantile",
           "use_gym_env", "use_vllm", "vf_coef", "vllm_data_parallel_size", "vllm_disable_cascade_attn", "vllm_disable_custom_all_reduce",
           "vllm_enable_expert_parallel", "vllm_enable_lora", "vllm_enable_prefix_caching", "vllm_enforce_eager", "vllm_engine_kwargs", "vllm_gpu_memory_utilization",
           "vllm_limit_mm_per_prompt", "vllm_max_lora_rank", "vllm_max_model_len", "vllm_max_num_seqs", "vllm_mm_processor_cache_gb", "vllm_mode",
           "vllm_pipeline_parallel_size", "vllm_quantization", "vllm_reasoning_parser", "vllm_server_base_url", "vllm_server_group_port", "vllm_server_host",
           "vllm_server_pass_dataset", "vllm_server_port", "vllm_server_timeout", "vllm_speculative_config", "vllm_tensor_parallel_size", "vllm_use_async_engine",
           "wandb_log_unique_prompts", "whiten_rewards"
           )
REFUSED_PREFIXES = ("hub_", "swanlab_")
# Numeric arguments that are accepted only within sane bounds: the preference-loss weights of CPO, SimPO, KTO and RPO,
# DPO's label smoothing, NEFTune's noise and the patience of early stopping (in evaluations).
BOUNDS = {"simpo_gamma": (0, 10), "cpo_alpha": (0, 10), "desirable_weight": (0, 10), "undesirable_weight": (0, 10),
          "rpo_alpha": (0, 10), "label_smoothing": (0, 0.5), "early_stop_interval": (1, 1000),
          "neftune_noise_alpha": (0, 100)}
# The reference adapter that Luntu sets for DPO and KTO from a LoRA checkpoint; `ref_adapters` itself stays refused.
REFERENCE_TYPES = ("dpo", "kto")
# The placeholder of "the result of the run named in `after`" (T8); the runner replaces it with that run's checkpoint.
RESULT = "/ckpt/@result"
# Arguments that the job itself sets; the form must not contain them.
# `check_model` is off: with it MS-SWIFT asks www.modelscope.cn whether the local model is the latest (about 8 s of
# retries in a worker without network, and a lookup that is no business of an offline worker). ModelScope 1.37.1 has
# no offline environment variable that stops it.
MANAGED = ("model", "dataset", "output_dir", "check_model")
# What a training worker sees of the research datasets volume below /datasets, each mount read-only: the job's account
# dataset folders at /datasets/accounts/ID and the downloaded datasets at /datasets/hub.
DATA_ROOTS = ("/datasets",)
MAX_DATASETS = 16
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
CHECKPOINT_NAME = re.compile(r"checkpoint-\d+")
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
    values = list(job.get("datasets") or [])
    for name in DATASET_ARGUMENTS:
        value = (job.get("arguments") or {}).get(name)
        values.extend(value if isinstance(value, list) else [value])
    # The reference text of the job's Lotse modules (LTS-4).
    lotse = job.get("lotse")
    if isinstance(lotse, dict) and lotse.get("modules"):
        values.append(lotse.get("reference_path"))
    mounts = []
    for value in values:
        if not isinstance(value, str):
            continue
        path = SAMPLE_SUFFIX.sub("", value)
        if match := INPUT_FILE.fullmatch(path):
            mount = (f"/datasets/accounts/{match.group(1)}", f"accounts/{job['account']}/{match.group(1)}")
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


# The normalized Ollama name of an export: lowercase, with the tag latest when none is given, or None when invalid.
# RUI-17
def export_name(value) -> str | None:
    if not isinstance(value, str) or not OLLAMA_NAME.fullmatch(value):
        return None
    value = value.lower()
    return value if ":" in value else f"{value}:latest"


# The folder of exports/ that holds one chat model's export: the Ollama name, with a tag other than latest after @.
def export_folder(name: str) -> str:
    repository, _, tag = name.partition(":")
    return repository if tag == "latest" else f"{repository}@{tag}"


# The pending folder that the conversion worker writes before the registration succeeds.
def export_pending(name: str) -> str:
    return f"{EXPORT_PENDING}{export_folder(name)}"


def uses_checkpoint(job: dict) -> bool:
    values = [job.get("model"), job.get("reference")]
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
    elif not path.startswith("/datasets/hub/"):
        return f"{label} {value!r} must lie in /datasets/accounts or /datasets/hub"
    return None


NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
GENERATION_KEYS = ("max_tokens", "temperature", "top_p", "top_k", "repetition_penalty")
EVAL_DATASET_ARGS = {EVAL_DATASETS[0]: {"local_path": EVAL_FOLDER, "subset_list": [EVAL_SUBSET]}}


def flag_like(value) -> bool:
    """True for a text that MS-SWIFT's command line would read as an option: it starts with `-` and is no number."""
    return isinstance(value, str) and value.startswith("-") and not NUMBER.fullmatch(value)


def finite(value) -> bool:
    """False when a number anywhere in the value, in nested lists and objects too, is NaN or infinite."""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(finite(item) for item in value.values())
    if isinstance(value, list):
        return all(finite(item) for item in value)
    return True


def finite_text(text: str) -> bool:
    """False when the text is JSON, as MS-SWIFT reads it, with a number that is NaN or infinite (also `1e999`)."""
    try:
        return finite(json.loads(text))
    except ValueError:
        return True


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
        if not finite(value):
            return None, f"{name} must hold finite numbers only, no NaN or infinity"
        if any(flag_like(i) for i in value):
            return None, f"{name} must not hold an item that starts with -"
        return [str(i) if isinstance(i, str) else i for i in value], None
    if kind == "json":
        if isinstance(value, str) and flag_like(value):
            return None, f"{name} must not start with -"
        if isinstance(value, dict) and not finite(value) or isinstance(value, str) and not finite_text(value):
            return None, f"{name} must hold finite numbers only, no NaN or infinity"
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
            if name in BOUNDS and isinstance(checked, (int, float)) and not isinstance(checked, bool):
                low, high = BOUNDS[name]
                if not low <= checked <= high:
                    errors.append(f"{name} must be between {low:g} and {high:g}")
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
    workspace_export = job.get("type") == EXPORT_TYPE and job.get("model") is not None and job.get("checkpoint") is None
    needs_project = job.get("type") not in (DOWNLOAD_TYPE, PREPARE_TYPE, GENERATE_TYPE, EVALUATE_TYPE, PROMOTE_TYPE) and not workspace_export
    fields = (("id", JOB_ID), ("account", NAME)) + ((("project", JOB_ID),) if needs_project else ())
    for key, pattern in fields:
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


def validate_prepare(job: dict) -> list[str]:
    """A source is the plain name of a subfolder of the dataset sources, never a path; the output is a dataset id."""
    errors = []
    source = job.get("source")
    if not isinstance(source, str) or not SOURCE_NAME.fullmatch(source) or source.endswith((" ", ".")) or ".." in source:
        errors.append("source must be the name of a subfolder of the dataset sources")
    if not isinstance(job.get("dataset"), str) or not JOB_ID.fullmatch(job["dataset"]):
        errors.append("dataset must be the id of the new dataset")
    if "source_volume" in job and not isinstance(job["source_volume"], bool):
        errors.append("source_volume must be true or false")
    return errors


# RUI-15 / LUN-10: create a messages dataset from a text dataset with a teacher model.
def validate_generate(job: dict) -> list[str]:
    """A generate job names an existing dataset path, a new dataset id, an engine and its teacher model."""
    errors = []
    if reason := check_dataset_path(job.get("source"), "source"):
        errors.append(reason)
    if not isinstance(job.get("dataset"), str) or not JOB_ID.fullmatch(job["dataset"]):
        errors.append("dataset must be the id of the new dataset")
    engine = job.get("engine")
    if engine not in ("ollama", "swift"):
        errors.append("engine must be ollama or swift")
    model = job.get("model")
    if engine == "ollama":
        if not isinstance(model, str) or not OLLAMA_NAME.fullmatch(model):
            errors.append("model must be a valid Ollama chat model name")
    elif engine == "swift":
        if not isinstance(model, str) or not MODEL_PATH.fullmatch(model):
            errors.append("model must be /models/NAME or /models/hub/NAME")
    return errors


# RUI-17, RUI-18
def validate_export(job: dict) -> list[str]:
    """An export names either a checkpoint of the job's own training below ui/ or a research model below /models, and a
    normalized free Ollama name."""
    errors = []
    account, project = job.get("account"), job.get("project")
    checkpoint, model = job.get("checkpoint"), job.get("model")
    if checkpoint is not None and model is not None:
        errors.append("an export names either a checkpoint or a research model, not both")
    elif model is not None:
        if not isinstance(model, str) or not MODEL_PATH.fullmatch(model):
            errors.append("model must be /models/NAME or /models/hub/NAME")
    else:
        pattern = None
        if isinstance(account, str) and isinstance(project, str):
            pattern = rf"luntu/{re.escape(account)}/{re.escape(project)}/[a-z0-9]{{4,40}}/checkpoint-\d+"
        if not isinstance(checkpoint, str) or pattern is None or not re.fullmatch(pattern, checkpoint):
            errors.append("checkpoint must be luntu/ACCOUNT/PROJECT/RUN/checkpoint-N of the job's account and project")
    name = job.get("name")
    normalized = export_name(name)
    if normalized is None or normalized != name:
        errors.append("name must be a normalized Ollama model name with a tag, such as model:latest")
    quantization = job.get("quantization")
    if quantization is not None and quantization not in EXPORT_QUANTIZATIONS:
        errors.append("quantization must be one of " + ", ".join(EXPORT_QUANTIZATIONS))
    template = job.get("template")
    if template is not None and job.get("checkpoint") is None:
        errors.append("template applies only to training checkpoint exports")
    elif template is not None and (not isinstance(template, str) or not EXPORT_TEMPLATE.fullmatch(template)):
        errors.append("template must be an MS-SWIFT template name of letters, digits, dots, hyphens and underscores")
    admin = job.get("admin")
    if admin is not None and not isinstance(admin, bool):
        errors.append("admin must be true or false")
    return errors


def validate_evaluate(job: dict) -> list[str]:
    """An evaluation names a checkpoint of the job's own account, or a research model with `target_kind` model, and what
    to score: that target, its base model or both."""
    errors = []
    account, checkpoint, target = job.get("account"), job.get("checkpoint"), "checkpoint"
    if job.get("target_kind") == "model":
        target = "model"
        if checkpoint is not None:
            errors.append("an evaluation of a research model names no checkpoint")
        if not isinstance(job.get("model"), str) or not MODEL_PATH.fullmatch(job["model"]):
            errors.append("model must be /models/NAME or /models/hub/NAME")
    else:
        pattern = (rf"luntu/{re.escape(account)}/[a-z0-9]{{4,40}}/[a-z0-9]{{4,40}}/checkpoint-\d+"
                   if isinstance(account, str) and NAME.fullmatch(account) else None)
        if not isinstance(checkpoint, str) or pattern is None or not re.fullmatch(pattern, checkpoint):
            errors.append("checkpoint must be luntu/ACCOUNT/PROJECT/RUN/checkpoint-N of the job's account")
    base = job.get("base_model")
    if base is not None and (not isinstance(base, str) or not MODEL_PATH.fullmatch(base)):
        errors.append("base_model must be /models/NAME or /models/hub/NAME")
    models = job.get("models")
    if (not isinstance(models, list) or not 1 <= len(models) <= 2 or len(set(models)) != len(models)
            or any(item not in (target, "base") for item in models)):
        errors.append(f"models must list {target}, base or both")
    elif "base" in models and base is None:
        errors.append("base_model is needed to evaluate the base model")
    limit = job.get("limit")
    if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or not 0 < limit <= 10000):
        errors.append("limit must be a positive number of samples up to 10000")
    return errors


def validate_promote(job: dict) -> list[str]:
    """A promotion names a checkpoint of the job's own account and a new research model name below /models."""
    errors = []
    account, checkpoint = job.get("account"), job.get("checkpoint")
    pattern = (rf"luntu/{re.escape(account)}/[a-z0-9]{{4,40}}/[a-z0-9]{{4,40}}/checkpoint-\d+"
               if isinstance(account, str) and NAME.fullmatch(account) else None)
    if not isinstance(checkpoint, str) or pattern is None or not re.fullmatch(pattern, checkpoint):
        errors.append("checkpoint must be luntu/ACCOUNT/PROJECT/RUN/checkpoint-N of the job's account")
    name = job.get("name")
    if not isinstance(name, str) or not RESEARCH_NAME.fullmatch(name) or name == "hub":
        errors.append("name must be a new research model name of lowercase letters, digits, dots, hyphens and underscores")
    return errors


def validate_job(job, schemas: dict[str, dict[str, dict]], *, online: bool = False, prepare: bool = False) -> list[str]:
    """Every reason to refuse a job; an empty list means it may be queued. `schemas` maps `pt` and `sft` to fields (RUI-8, RUI-10)."""
    if not isinstance(job, dict):
        return ["the job must be an object"]
    errors = validate_ids(job)
    kind = job.get("type")
    if kind == DOWNLOAD_TYPE:
        return errors + ([] if online else ["downloads are not enabled"]) + validate_download(job)
    if kind == PREPARE_TYPE:
        return errors + ([] if prepare else ["data preparation is not enabled"]) + validate_prepare(job)
    if kind == GENERATE_TYPE:
        return errors + validate_generate(job)
    if kind == EXPORT_TYPE:
        return errors + validate_export(job)
    if kind == EVALUATE_TYPE:
        return errors + validate_evaluate(job)
    if kind == PROMOTE_TYPE:
        return errors + validate_promote(job)
    command = TRAIN_TYPES.get(str(kind))
    if command is None:
        return errors + [f"type must be one of {', '.join([*TRAIN_TYPES, DOWNLOAD_TYPE, PREPARE_TYPE, GENERATE_TYPE, EXPORT_TYPE, EVALUATE_TYPE, PROMOTE_TYPE])}"]
    model = job.get("model")
    after = job.get("after")
    if after is not None and not (isinstance(after, str) and JOB_ID.fullmatch(after) and after != job.get("id")):
        errors.append("after must be the id of another run")
        after = None
    if not isinstance(model, str) or not (MODEL_PATH.fullmatch(model) or CHECKPOINT_PATH.fullmatch(model)
                                          or (after and model == RESULT)):
        errors.append("model must be /models/NAME, /models/hub/NAME or /ckpt/checkpoint-N")
    if any(value == RESULT for value in result_values(job)):
        if not after:
            errors.append("the result of an earlier run needs after")
        elif not (isinstance(job.get("source"), dict) and job["source"].get("run") == after):
            errors.append("the result of an earlier run must come from the run named in after")
    if any(RESULT in (value if isinstance(value, list) else [value]) for name, value in
           (job["arguments"] if isinstance(job.get("arguments"), dict) else {}).items() if name != "adapters"):
        errors.append("only the model, its adapters and the reference can be the result of an earlier run")
    errors += validate_reference(job)
    errors += validate_resume(job)
    if uses_checkpoint(job):
        source = job.get("source")
        if not (isinstance(source, dict) and all(isinstance(source.get(k), str) and JOB_ID.fullmatch(source[k])
                                                 for k in ("project", "run"))):
            errors.append("a checkpoint under /ckpt needs the source project and run")
    chosen = job.get("datasets")
    if not isinstance(chosen, list) or not 0 < len(chosen) <= MAX_DATASETS or len(set(chosen)) != len(chosen):
        errors.append(f"datasets must list 1 to {MAX_DATASETS} different dataset files")
    else:
        errors += [reason for item in chosen if (reason := check_dataset_path(item, "dataset"))]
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
        elif batch.get("row_tokens") is not None and not (isinstance(batch["row_tokens"], int)
                                                           and not isinstance(batch["row_tokens"], bool)
                                                           and batch["row_tokens"] > 0):
            errors.append("autobatch.row_tokens must be a positive whole number")
    return errors


def mapping(value) -> dict:
    """The value when it is a dict, else an empty one: requests and old records hold anything."""
    return value if isinstance(value, dict) else {}


def validate_reference(job: dict) -> list[str]:
    """The reference adapter of a DPO or KTO step on a LoRA checkpoint: /ckpt/checkpoint-N (or the result placeholder)."""
    reference = job.get("reference")
    if reference is None:
        return []
    arguments = mapping(job.get("arguments"))
    if job.get("type") != "train-rlhf" or arguments.get("rlhf_type", "dpo") not in REFERENCE_TYPES \
            or arguments.get("tuner_type", "lora") == "full":
        return ["a reference adapter applies only to DPO and KTO with LoRA"]
    if not isinstance(reference, str) or not (CHECKPOINT_PATH.fullmatch(reference) or reference == RESULT):
        return ["reference must be /ckpt/checkpoint-N"]
    return []


def validate_resume(job: dict) -> list[str]:
    """A resumed training names the checkpoint of an earlier run of the same account: {project, run, checkpoint}."""
    resume = job.get("resume")
    if resume is None:
        return []
    if not (isinstance(resume, dict) and set(resume) == {"project", "run", "checkpoint"}
            and all(isinstance(resume[k], str) and JOB_ID.fullmatch(resume[k]) for k in ("project", "run"))
            and isinstance(resume["checkpoint"], str) and CHECKPOINT_NAME.fullmatch(resume["checkpoint"])):
        return ["resume must name the project, run and checkpoint-N of an earlier run"]
    if isinstance(job.get("arguments"), dict) and job["arguments"].get("resume_from_checkpoint") is not None:
        return ["resume and resume_from_checkpoint exclude each other"]
    if resume["run"] == job.get("id"):
        return ["a run cannot resume itself"]
    return []


def resume_folder(job: dict) -> str:
    """The run folder of the same account that holds the checkpoint mounted at /resume."""
    return f"luntu/{job['account']}/{job['resume']['project']}/{job['resume']['run']}"


def result_values(job: dict) -> list:
    """The values of a training job that may name the result placeholder: the model, the reference and the adapters."""
    adapters = (job.get("arguments") or {}).get("adapters") if isinstance(job.get("arguments"), dict) else None
    return [job.get("model"), job.get("reference"), *(adapters if isinstance(adapters, list) else [])]


def located_inputs(job: dict) -> dict[str, str]:
    """Every model and dataset file of a training job, by its path in the worker, with its path in a probe that mounts
    the whole models volume at /models and the whole research datasets volume at /datasets."""
    values = [job.get("model"), *(job.get("datasets") or [])]
    for name in DATASET_ARGUMENTS:
        value = (job.get("arguments") or {}).get(name)
        values.extend(value if isinstance(value, list) else [value])
    found = {}
    for value in values:
        path = SAMPLE_SUFFIX.sub("", value) if isinstance(value, str) else ""
        if INPUT_FILE.fullmatch(path):
            found[path] = path.replace("/datasets/accounts/", f"/datasets/accounts/{job['account']}/", 1)
        elif path.startswith(("/datasets/hub/", "/models/")):
            found[path] = path
    return found


def input_name(path: str) -> str:
    """A model's or dataset's name for a message, not its place in the volumes."""
    path = str(path)
    if path.startswith("/datasets/accounts/"):
        return path.split("/")[-2]
    return path.rsplit("/", 1)[-1]


def with_result(job: dict, checkpoint: str) -> dict:
    """The job with the result placeholder replaced by /ckpt/CHECKPOINT of the run named in `after`."""
    if not isinstance(checkpoint, str) or not CHECKPOINT_NAME.fullmatch(checkpoint):
        raise ValueError("the result must be a checkpoint-N folder")
    path = f"/ckpt/{checkpoint}"

    def swap(value):
        return path if value == RESULT else [swap(item) for item in value] if isinstance(value, list) else value
    arguments = {name: swap(value) for name, value in (job.get("arguments") or {}).items()}
    changed = {**job, "model": swap(job.get("model")), "arguments": arguments}
    if job.get("reference") is not None:
        changed["reference"] = swap(job["reference"])
    return changed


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
    arguments.update(model=job["model"], dataset=list(job["datasets"]), output_dir="/out", check_model=False)
    if job.get("reference"):
        arguments["ref_adapters"] = [job["reference"]]
    if job.get("resume"):
        arguments["resume_from_checkpoint"] = f"/resume/{job['resume']['checkpoint']}"
    if batch:
        arguments.update(per_device_train_batch_size=batch["per_device_batch"],
                         gradient_accumulation_steps=batch["grad_accum"])
    return arguments
