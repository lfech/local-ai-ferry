"""Lotse in Luntu: a training step's `lotse` block, its check against Lotse's manifest, and what a worker needs to run it.

Pure and free of aiohttp. A block is `{modules: {MODULE_ID: {SETTING: VALUE}}, reference: DATASET_ID | None}`: the
modules that a step chose with their non-default settings, and the research dataset that is its reference text
(LTS-4, LTS-6). A block without modules is a plain MS-SWIFT step. The manifest is what `python -m lotse manifest` of
the installed release prints with the administrator's plugins; the runner reads it in a probe worker (LTS-7).

`problems` checks a block the way Lotse's `config.resolve` does, from the manifest alone, with the sentences of the
Luntu mock (web/mock/lotse.mjs): one module per slot, the module's commands and methods, every setting's type and range,
unknown and planned modules, the required instruments, the reference text. Luntu checks a plan with it and the runner
checks every job with it; `python -m lotse train` in the worker resolves the same configuration again with the same
release and refuses with the same reasons, so nothing that the check misses can run.
"""

import json
import math
import re

# RUI-10 wording of the refusal while [luntu] lotse is off (rule 10 of the proposal).
OFF_ERROR = ("Lotse is off on this server, so this step cannot start with its modules. Choose Plain MS-SWIFT under "
             "Lotse, or ask an administrator to switch Lotse on.")
# The training volume's folder that loaf fills before each start, and the per-account statistics cache below ui/.
VOLUME_FOLDER = "lotse"
CACHE_FOLDER = "lotse-cache"
# Where a worker sees them.
MOUNT = "/opt/lotse"
RELEASE_PATH = f"{MOUNT}/release"
PLUGINS_PATH = f"{MOUNT}/plugins"
RELEASE_FILE = f"{MOUNT}/release.json"
CACHE_PATH = "/lotse-cache"
CONFIG_PATH = "/tmp/lotse-config.json"
MAX_BLOCK_CHARS = 20000
MODULE_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
DATASET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._/ -]{0,255}")
NAMES = {"pt": "continued pre-training", "sft": "fine-tuning", "rlhf": "preference tuning", "lora": "LoRA",
         "qlora": "QLoRA", "full": "full training"}
QUANTIZERS = ("bnb", "bitsandbytes", "hqq", "eetq")
# The probe of the runner: Lotse's manifest with the plugins, and the pin of the copy in the volume.
PROBE = """import json, sys
from lotse import __version__, manifest
with open(%r, encoding="utf-8") as stream:
    release = json.load(stream)
print(json.dumps({"manifest": manifest.manifest(__version__), "release": release}))
""" % RELEASE_FILE


class BlockError(ValueError):
    pass


def modules_of(block) -> dict:
    """The chosen modules of a block, {} for none or a malformed block."""
    modules = block.get("modules") if isinstance(block, dict) else None
    return modules if isinstance(modules, dict) else {}


def has_modules(block) -> bool:
    return bool(modules_of(block))


def read_block(value) -> tuple[dict | None, list[str]]:
    """`(block, errors)`: the block of a request as `{modules, reference}`, or None when it has no modules."""
    if value is None:
        return None, []
    if not isinstance(value, dict):
        return None, ["lotse must be an object"]
    if len(json.dumps(value)) > MAX_BLOCK_CHARS:
        return None, ["the Lotse block is too large"]
    errors = [f"lotse has no field {key}" for key in value if key not in ("modules", "reference")]
    modules = value.get("modules", {})
    if modules is None:
        modules = {}
    if not isinstance(modules, dict):
        return None, errors + ["lotse.modules must be an object of module names and their settings"]
    clean = {}
    for module_id, settings in modules.items():
        if not MODULE_ID.fullmatch(str(module_id)):
            errors.append(f"Lotse: {str(module_id)[:64]!r} is no module name")
            continue
        if settings in (None, True):
            settings = {}
        if not isinstance(settings, dict):
            errors.append(f"Lotse: the settings of {module_id} must be an object")
            continue
        clean[module_id] = settings
    reference = value.get("reference")
    if reference is not None and not (isinstance(reference, str) and DATASET_ID.fullmatch(reference)):
        errors.append("lotse.reference must be the id of a dataset")
        reference = None
    if errors:
        return None, errors
    if not clean:
        return None, []
    return {"modules": clean, "reference": reference}, []


def by_id(manifest: dict) -> dict:
    return {module["id"]: module for module in manifest.get("modules", []) if isinstance(module, dict)}


def method_of(arguments: dict) -> str:
    """lora, qlora or full from the MS-SWIFT arguments, as Lotse's config.method_of reads them."""
    tuner = str(arguments.get("tuner_type") or arguments.get("train_type") or "lora").lower()
    if tuner == "full":
        return "full"
    quant = str(arguments.get("quant_method") or "").lower()
    bits = arguments.get("quant_bits")
    return "qlora" if quant in QUANTIZERS or (bits and str(bits) != "0") else "lora"


def check_value(parameter: dict, value) -> str | None:
    """Why `value` does not fit the parameter, or None (Lotse's config.check_value)."""
    kind, name = parameter["type"], parameter["name"]
    if kind == "bool":
        return None if isinstance(value, bool) else f"{name} must be true or false"
    if kind == "choice":
        return None if value in parameter.get("choices", []) else \
            f"{name} must be one of {', '.join(map(str, parameter.get('choices', [])))}"
    if kind == "path":
        return None if isinstance(value, str) and (value == "" or value.startswith("/")) else \
            f"{name} must be an absolute path"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{name} must be a number"
    if kind == "int" and not float(value).is_integer():
        return f"{name} must be a whole number"
    if not math.isfinite(float(value)):
        return f"{name} must be finite"
    low, high = parameter.get("min"), parameter.get("max")
    if (low is not None and value < low) or (high is not None and value > high):
        return f"{name} must lie between {low} and {high}"
    return None


def fit_reason(module: dict, command: str, method: str) -> str | None:
    """Why the module cannot run with this command and method, or None (Lotse's config.fit_reason)."""
    if command not in module["commands"]:
        return f"{module['title']} works only for {' and '.join(NAMES.get(c, c) for c in module['commands'])}"
    if method not in module["methods"]:
        return f"{module['title']} needs {' or '.join(NAMES.get(m, m) for m in module['methods'])}"
    return None


def reads_reference(module: dict) -> bool:
    """Whether a module reads the reference text: the manifest's flag, else every module that needs the statistics."""
    if module["id"] == "statistics":
        return True
    flag = module.get("reads_reference")
    return bool(flag) if flag is not None else "statistics" in module.get("requires", [])


def resolved(block: dict, manifest: dict) -> dict[str, dict]:
    """The modules that a block runs with every setting, the required instruments added with their defaults; unknown
    and planned modules are left out."""
    known = by_id(manifest)
    values = {}
    for module_id, settings in modules_of(block).items():
        module = known.get(module_id)
        if module is None or module.get("stage") == "planned":
            continue
        values[module_id] = {p["name"]: (settings or {}).get(p["name"], p["default"]) for p in module.get("params", [])}
    for module_id in list(values):
        for need in known[module_id].get("requires", []):
            if need not in values and need in known:
                values[need] = {p["name"]: p["default"] for p in known[need].get("params", [])}
    return values


def problems(block: dict | None, command: str, arguments: dict, manifest: dict) -> list[str]:
    """Every reason why the block cannot run with this command and these MS-SWIFT arguments, without the reference
    text, which `reference_problems` checks."""
    if not has_modules(block):
        return []
    known = by_id(manifest)
    version = manifest.get("lotse", "?")
    method = method_of(arguments)
    found, slots = [], {}
    for module_id, settings in modules_of(block).items():
        module = known.get(module_id)
        if module is None:
            found.append(f"Lotse: {module_id} is no longer offered by Lotse {version}")
            continue
        if module.get("stage") == "planned":
            found.append(f"Lotse: {module['title']} is no longer offered by Lotse {version}")
            continue
        if reason := fit_reason(module, command, method):
            found.append(f"Lotse: {reason}")
        settings = settings or {}
        names = {p["name"]: p for p in module.get("params", [])}
        found += [f"Lotse: {module_id} has no setting {name}" for name in settings if name not in names]
        for name, parameter in names.items():
            if (why := check_value(parameter, settings.get(name, parameter["default"]))) is not None:
                found.append(f"Lotse: {module_id}: {why}")
        if module.get("slot") is not None:
            if module["slot"] in slots:
                found.append(f"Lotse: {module['title']} and {known[slots[module['slot']]]['title']} both take the slot "
                             f"{module['slot']}; choose one")
            slots[module["slot"]] = module_id
    values = resolved(block, manifest)
    if values.get("fisher-pullback", {}).get("form") == "diagonal" and method != "full":
        found.append("Lotse: fisher-pullback: the diagonal form changes every weight and needs full training; adapters "
                     "use the kronecker form")
    if "graft" in values and not values["graft"].get("target"):
        found.append("Lotse: graft: target must name the folder of the post-trained model")
    return found


def needs_reference(block: dict | None, manifest: dict) -> bool:
    known = by_id(manifest)
    return any(reads_reference(known[module_id]) for module_id in resolved(block or {}, manifest))


def reference_problems(block: dict | None, manifest: dict, dataset: dict | None, own: list[str]) -> list[str]:
    """The reference text of a block: needed when a module reads it, an available research dataset (`dataset` is
    `{id, name, usable}` or None when it is gone), never one of the step's own training or validation datasets."""
    if not needs_reference(block, manifest):
        return []
    if not (block or {}).get("reference"):
        return ["The reference statistics need reference text: choose it under Lotse."]
    if dataset is None or not dataset.get("usable"):
        return ["Lotse: the reference text is no longer here: choose another one under Lotse."]
    if dataset["id"] in own:
        return [f"Lotse: {dataset['name']} trains or validates this step, so it cannot be its reference text."]
    return []


def plan_text(block: dict | None, manifest: dict) -> str | None:
    """One line on what Lotse adds to a step (rule 12): the manifest's cost hints, else what the hooks imply."""
    known = by_id(manifest)
    chosen = [known[module_id] for module_id in modules_of(block) if module_id in known]
    if not chosen:
        return None
    costs = [module["cost"] for module in chosen if module.get("cost")]
    if costs:
        return f"Lotse: {'; '.join(costs)}."
    parts = []
    if any(module["id"] == "statistics" or "statistics" in module.get("requires", []) for module in chosen):
        parts.append("measures the reference statistics first (cached for this model and text)")
    after = [module["title"].lower() for module in chosen if "post" in module.get("hooks", [])
             or module.get("slot") == "estimator"]
    if after:
        parts.append(f"changes the result after training ({', '.join(after)})")
    steps = [module["title"].lower() for module in chosen
             if {"callback", "optimizer", "loss"} & set(module.get("hooks", []))]
    if steps:
        parts.append(f"works in every step ({', '.join(steps)})")
    return f"Lotse {', '.join(parts)}." if parts else None


def ready_only(block: dict | None, manifest: dict) -> bool:
    """Whether every module of a built-in preset's block is marked ready (rule 8)."""
    known = by_id(manifest)
    return all(known.get(module_id, {}).get("stage") == "ready" for module_id in modules_of(block))


def file_block(block, command: str, manifest: dict | None) -> tuple[dict | None, list[str]]:
    """A preset file's block of one command, checked against the manifest: `(block without reference, problems)`.
    A file carries no reference text (LTS-5); the step asks for it."""
    if block is None:
        return None, []
    if not isinstance(block, dict) or not isinstance(block.get("modules"), dict):
        return None, [f"{command}: lotse must hold modules"]
    found = []
    if "reference" in block:
        found.append(f"{command}: a preset file carries no reference text")
    found += [f"{command}: lotse has no field {key}" for key in block if key not in ("modules", "reference")]
    read, errors = read_block({"modules": block["modules"]})
    found += [f"{command}: {error}" for error in errors]
    if manifest is None:
        if block["modules"]:
            found.append(f"{command}: the Lotse modules cannot be checked: Lotse's manifest is not available")
        return None, found
    known = by_id(manifest)
    for module_id in block["modules"]:
        module = known.get(module_id)
        if module is None or module.get("stage") == "planned":
            found.append(f"{command}: Lotse module {module_id} is not offered by Lotse {manifest.get('lotse', '?')}")
        elif command not in module["commands"]:
            found.append(f"{command}: Lotse module {module['title']} does not fit this training type")
    return {"modules": read["modules"] if read else {}, "reference": None}, found


def preset_block(value) -> tuple[dict | None, list[str]]:
    """The block of a saved preset: like a step's, but an empty one stays, because applied it takes a step's modules
    out (LTS-5). None is no block."""
    if value is None:
        return None, []
    read, errors = read_block(value)
    if errors:
        return None, errors
    return read or {"modules": {}, "reference": value.get("reference") if isinstance(value, dict) else None}, []


# --- The runner and the worker ---
def job_errors(job: dict, manifest: dict | None, *, enabled: bool, swift_version: str | None,
               manifest_error: str | None = None) -> list[str]:
    """Every reason for the runner to refuse a training job's `lotse` block (LTS-1, LTS-2, LTS-4). The job carries
    `{modules, reference, reference_path, reference_name}`; the reference path is the worker path of the dataset that
    Luntu resolved from the id."""
    from . import jobs

    block = job.get("lotse")
    if block is None:
        return []
    if not isinstance(block, dict):
        return ["lotse must be an object"]
    extra = sorted(set(block) - {"modules", "reference", "reference_path", "reference_name"})
    read, errors = read_block({key: block[key] for key in ("modules", "reference") if key in block})
    errors = [f"lotse has no field {key}" for key in extra] + errors
    if errors or read is None:
        return errors
    if not enabled:
        return [OFF_ERROR]
    if manifest is None:
        return [f"Lotse cannot be used: {manifest_error or 'its manifest is not available'}"]
    wanted = manifest.get("swift")
    if wanted and swift_version and wanted != swift_version:
        errors.append(f"Lotse {manifest.get('lotse', '?')} runs with MS-SWIFT {wanted}, but the worker image has "
                      f"MS-SWIFT {swift_version}: build the worker image of this loaf release")
    arguments = jobs.swift_arguments(job) if isinstance(job.get("datasets"), list) and job.get("model") else \
        jobs.mapping(job.get("arguments"))
    errors += problems(read, jobs.TRAIN_TYPES.get(str(job.get("type")), ""), arguments, manifest)
    if needs_reference(read, manifest):
        errors += job_reference_errors(job, block, read)
    elif block.get("reference_path") is not None:
        errors.append("the reference text is given, but no chosen module reads it")
    return errors


def job_reference_errors(job: dict, block: dict, read: dict) -> list[str]:
    """The reference text of a job whose modules read it: a dataset path that the worker can see, and none of the
    job's own training or validation datasets."""
    from . import jobs

    path, name = block.get("reference_path"), block.get("reference_name")
    if not read["reference"]:
        return ["The reference statistics need reference text: choose it under Lotse."]
    if not isinstance(path, str):
        return ["the reference text needs its dataset path"]
    if reason := jobs.check_dataset_path(path, "the reference text"):
        return [reason]
    if not (name is None or (isinstance(name, str) and jobs.NAME_TEXT.fullmatch(name))):
        return ["the name of the reference text must be a text of up to 80 characters"]
    validation = jobs.mapping(job.get("arguments")).get("val_dataset")
    own = list(job.get("datasets") or []) + (validation if isinstance(validation, list) else [validation])
    if path in own:
        return [f"Lotse: {name or path} trains or validates this step, so it cannot be its reference text."]
    return []


def config_document(block: dict) -> dict:
    """The Lotse configuration file that a worker passes to `python -m lotse train --config`."""
    reference = {"dataset": block["reference_path"], "cache": CACHE_PATH} if block.get("reference_path") else {}
    return {"format": 1, "modules": modules_of(block), **({"reference": reference} if reference else {})}


def worker_spec(job: dict) -> dict | None:
    """What a training worker needs of the job's block: the configuration and the facts for the run manifest."""
    block = job.get("lotse")
    if not has_modules(block):
        return None
    return {"config": config_document(block), "modules": modules_of(block), "reference": block.get("reference"),
            "reference_path": block.get("reference_path"), "reference_name": block.get("reference_name"),
            "config_path": CONFIG_PATH, "release_file": RELEASE_FILE}


def worker_environment() -> dict:
    """The variables that make the volume's copy of Lotse and its plugins importable in a worker."""
    return {"PYTHONPATH": RELEASE_PATH, "LOTSE_PLUGINS": PLUGINS_PATH}


def cache_folder(account: str) -> str:
    """The account's statistics cache below ui/ of the training volume (LTS-2)."""
    return f"{CACHE_FOLDER}/{account}"
