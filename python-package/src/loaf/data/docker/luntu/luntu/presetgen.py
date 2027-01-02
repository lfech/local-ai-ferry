"""Training presets from a few plain answers, and the preset file (`<name>.loaf-preset.json`); pure, no I/O.

A preset is one intent with values per training command: a shared part and a section per command (pt, sft, rlhf) with
the values that must differ. The store keeps one row per command under the same name. The rules, in plain words, are in
docs/luntu/research.md (Presets); this module is their only implementation.
"""

import json
import math

from . import autobatch, jobs, recipes

COMMANDS = ("pt", "sft", "rlhf")
AIMS = ("quick", "balanced", "thorough")
# The training types: the command and, for preference tuning, MS-SWIFT's rlhf_type.
KINDS = {"pt": ("pt", None), "sft": ("sft", None), "dpo": ("rlhf", "dpo"), "orpo": ("rlhf", "orpo"),
         "simpo": ("rlhf", "simpo"), "cpo": ("rlhf", "cpo"), "kto": ("rlhf", "kto")}
LABELS = {"pt": "continued pre-training", "sft": "fine-tuning", "dpo": "DPO", "orpo": "ORPO", "simpo": "SimPO",
          "cpo": "CPO", "kto": "KTO"}
# Full training only for a thorough aim on a small model that fits; from LARGE_B billion parameters the rate halves.
FULL_MAX_B = 1.5
LARGE_B = 30
# LoRA rank per aim (alpha twice the rank); continued pre-training learns more and doubles it.
RANKS = {"quick": 8, "balanced": 16, "thorough": 32}
LEARNING_RATES = {("pt", "lora"): 1e-4, ("pt", "full"): 2e-5, ("sft", "lora"): 1e-4, ("sft", "full"): 1e-5,
                  ("rlhf", "lora"): 5e-5, ("rlhf", "full"): 5e-6}
BETAS = {"dpo": 0.1, "orpo": 0.1, "cpo": 0.1, "kto": 0.1, "simpo": 2.0}
PREFERENCE_EXTRAS = {"simpo": {"simpo_gamma": 0.5, "cpo_alpha": 0.0}, "cpo": {"cpo_alpha": 1.0}}
# Epochs per aim and command for fewer than 1000 rows, up to 10000 rows and more (or no dataset: the middle).
EPOCHS = {"quick": {"pt": (1, 1, 1), "sft": (1, 1, 1), "rlhf": (1, 1, 1)},
          "balanced": {"pt": (2, 1, 1), "sft": (3, 2, 1), "rlhf": (2, 1, 1)},
          "thorough": {"pt": (3, 2, 1), "sft": (5, 3, 2), "rlhf": (3, 2, 1)}}
SMALL_ROWS, LARGE_ROWS = 1000, 10000
QUICK_STEPS = 30
CHECKPOINTS = {"quick": 1, "balanced": 4, "thorough": 8}
# The longest max length per aim: pre-training splits long rows into pieces and loses nothing, so it stays shorter.
LENGTH_CAPS = {"pt": {"quick": 1024, "balanced": 2048, "thorough": 4096},
               "sft": {"quick": 1024, "balanced": 4096, "thorough": 8192},
               "rlhf": {"quick": 1024, "balanced": 4096, "thorough": 8192}}
LENGTH_STEP = 256
MIN_EVAL_ROWS = 50
# Gradient checkpointing stays on unless the run without it needs at most this share of the memory.
NO_CHECKPOINTING_SHARE = 0.5

FILE_FORMAT, FILE_VERSION = "loaf-preset", 1
# `lotse` holds a command's Lotse modules without the reference text (LTS-5).
FILE_KEYS = {"format", "version", "name", "description", "created", "swift_version", "shared", "commands", "inputs", "lotse"}
FILE_SUFFIX = ".loaf-preset.json"
MAX_FILE_CHARS = 400000
MAX_COMMAND_CHARS = 100000
MAX_DESCRIPTION = 500


def recipe_defaults(command: str) -> dict:
    return next(r for r in recipes.RECIPES if r["command"] == command)


def recipe_id(command: str, rlhf_type: str | None, method: str) -> str:
    """The recipe to choose for the preset; QLoRA presets of a type without a QLoRA recipe set its quantization."""
    prefix = rlhf_type if command == "rlhf" else command
    wanted = f"{prefix}-{method}"
    return wanted if recipes.get(wanted) else f"{prefix}-lora"


def round_length(value: float) -> int:
    return max(LENGTH_STEP, math.ceil(value / LENGTH_STEP) * LENGTH_STEP)


def size_label(size: float) -> str:
    return f"{size:g}B"


def check_request(raw) -> tuple[dict, list[str]]:
    """The answers of the Presets page, typed, and every reason to refuse them. `model` and `dataset` are resolved by
    the backend; a `size` in billions stands for a model without folder."""
    if not isinstance(raw, dict):
        return {}, ["the body must be an object"]
    errors = []
    kind = raw.get("kind", "sft")
    if kind not in KINDS:
        errors.append(f"kind must be one of {', '.join(KINDS)}")
    aim = raw.get("aim", "balanced")
    if aim not in AIMS:
        errors.append(f"aim must be one of {', '.join(AIMS)}")
    size = raw.get("size")
    if size is not None and (isinstance(size, bool) or not isinstance(size, (int, float)) or not 0.05 <= size <= 1000):
        errors.append("size must be a number of billions of parameters between 0.05 and 1000")
    model = raw.get("model")
    if model is not None and not isinstance(model, str):
        errors.append("model must be a research model path")
    if model is None and size is None:
        errors.append("choose a research model or give its size in billions of parameters")
    gpu = raw.get("gpu_mib")
    if gpu is not None and (isinstance(gpu, bool) or not isinstance(gpu, (int, float)) or not 0 <= gpu <= 10_000_000):
        errors.append("gpu_mib must be the free GPU memory in MiB (0 for the CPU)")
    dataset = raw.get("dataset")
    if dataset is not None and not isinstance(dataset, str):
        errors.append("dataset must be a dataset id")
    return {"kind": kind, "aim": aim, "size": size, "model": model, "dataset": dataset,
            "gpu_mib": None if gpu is None else int(gpu)}, errors


def band(rows: int | None) -> int:
    if rows is None:
        return 1
    return 0 if rows < SMALL_ROWS else 1 if rows <= LARGE_ROWS else 2


def evaluate(command: str, arguments: dict, *, info: autobatch.ModelInfo, gpu_mib: int | None,
             data: dict | None = None) -> dict:
    """The memory estimate at batch 1, the verdict for `gpu_mib` (None: unknown, 0: the CPU) and the optimizer steps of
    `data` (`{rows, longest, ...}`) for the arguments of one command."""
    defaults = recipe_defaults(command)
    method = "full" if arguments.get("tuner_type") == "full" else "lora"
    quant = autobatch.quantization_bits(arguments) if method == "lora" else None
    length = int(arguments.get("max_length") or defaults["defaults"]["max_length"])
    longest = data.get("longest") if data else None
    sample = min(length, longest) if isinstance(longest, int) and longest > 0 and not arguments.get("packing") else length
    kind = autobatch.profile(command, arguments)
    dtype = "float32" if gpu_mib == 0 else info.dtype
    estimate = autobatch.estimate_mib(info, method, dtype, sample, bool(arguments.get("gradient_checkpointing", True)), 1,
                                      int(arguments.get("lora_rank") or 8), quant_bits=quant, pairs=kind["pairs"],
                                      reference=kind["reference"])
    fits = None if not gpu_mib else estimate <= gpu_mib * autobatch.BUDGET
    steps = None
    rows = data.get("rows") if data else None
    if isinstance(rows, int) and rows > 0:
        split = float(arguments.get("split_dataset_ratio", defaults["defaults"].get("split_dataset_ratio", 0)) or 0)
        train = max(1, rows - math.floor(rows * split))
        epochs = float(arguments.get("num_train_epochs") or defaults["defaults"]["num_train_epochs"])
        steps = max(1, math.ceil(math.ceil(train / defaults["global_batch"]) * epochs))
        limit = arguments.get("max_steps")
        if isinstance(limit, int) and limit > 0:
            steps = min(steps, limit)
    method_name = "full" if method == "full" else "qlora" if quant else "lora"
    return {"estimate_mib": estimate, "free_mib": gpu_mib, "fits": fits, "steps": steps,
            "global_batch": defaults["global_batch"], "method": method_name, "max_length": length}


def choose_method(command: str, rlhf_type: str | None, aim: str, size: float, info: autobatch.ModelInfo, length: int,
                  gpu_mib: int | None, data: dict | None, quantization: bool = True) -> tuple[str, int, str, list[str]]:
    """`(method, max length, reason, warnings)`: full for a thorough aim on a small model that fits, else LoRA when it
    fits, else QLoRA; when nothing fits, QLoRA with a shorter max length. Without `quantization` (no bitsandbytes in
    the worker image) LoRA takes the place of QLoRA."""
    rank = RANKS[aim] * (2 if command == "pt" else 1)

    def needed(method: str, at: int) -> int:
        return evaluate(command, method_arguments(method, rlhf_type, rank) | {"max_length": at}, info=info,
                        gpu_mib=gpu_mib, data=data)["estimate_mib"]

    if gpu_mib is None:
        return "lora", length, "No GPU memory was given: LoRA, the usual method.", []
    if gpu_mib == 0:
        return "lora", length, "The CPU cannot run QLoRA, and full training would take far too long.", [
            "Training on the CPU is very slow: use it for a quick check only."]
    budget = gpu_mib * autobatch.BUDGET
    light = "qlora" if quantization else "lora"
    order = (["full"] if aim == "thorough" and size <= FULL_MAX_B else []) + ["lora"] + (["qlora"] if quantization else [])
    for method in order:
        if needed(method, length) <= budget:
            reason = {"full": f"The model is small ({size_label(size)}) and full training fits the GPU: it trains every weight.",
                      "lora": "LoRA fits the GPU and trains small adapter layers: fast and light.",
                      "qlora": "LoRA does not fit the GPU; QLoRA stores the base model in 4 bits and fits."}[method]
            return method, length, reason, []
    shorter = length
    while shorter > LENGTH_STEP:
        shorter = max(LENGTH_STEP, round_length(shorter / 2))
        if needed(light, shorter) <= budget:
            return light, shorter, f"Even {'QLoRA' if quantization else 'LoRA'} needs a shorter max length to fit the GPU.", [
                f"The max length was shortened from {length} to {shorter} tokens to fit the GPU: longer rows are cut or "
                "left out. A smaller model keeps them."]
    return light, LENGTH_STEP, "Nothing fits the GPU; this method needs the least memory.", [
        f"The model does not fit the GPU even with {'QLoRA' if quantization else 'LoRA'}, batch 1 and the shortest max "
        "length: choose a smaller model or a GPU with more free memory."]


def method_arguments(method: str, rlhf_type: str | None, rank: int) -> dict:
    arguments: dict = {"tuner_type": "full" if method == "full" else "lora"}
    if rlhf_type:
        arguments["rlhf_type"] = rlhf_type
    if method != "full":
        arguments.update(lora_rank=rank, lora_alpha=2 * rank, target_modules=["all-linear"])
    if method == "qlora":
        arguments.update(quant_method="bnb", quant_bits="4", bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True)
    return arguments


def wanted_length(command: str, aim: str, data: dict | None, context: int | None) -> tuple[int, str]:
    cap = LENGTH_CAPS[command][aim]
    if data and isinstance(data.get("p95"), int):
        if aim == "thorough":
            want, why = data["longest"], "so that the longest row fits"
        else:
            want, why = data["p95"], "so that 95 of 100 rows fit"
        length = min(round_length(want), cap)
        reason = f"From your data, {why}" + (f", at most {cap} for this aim." if round_length(want) > cap else ".")
    else:
        length = min(recipe_defaults(command)["defaults"]["max_length"], cap)
        reason = "The recipe's length" + (" for this aim" if length == cap else "") + "; choose a dataset to fit it to your rows."
    if command == "pt":
        reason += " Longer documents are split into pieces of this length, so no text is lost."
    if context and length > context:
        length, reason = context, f"The model reads at most {context} tokens."
    return length, reason


def for_command(command: str, rlhf_type: str | None, request: dict, info: autobatch.ModelInfo, size: float,
                context: int | None, data: dict | None, quantization: bool = True) -> dict:
    """The values, their reasons, the check and the warnings of one command."""
    aim, gpu = request["aim"], request["gpu_mib"]
    rows = data.get("rows") if data else None
    warnings: list[str] = []
    wanted, length_reason = wanted_length(command, aim, data, context)
    method, length, method_reason, more = choose_method(command, rlhf_type, aim, size, info, wanted, gpu, data,
                                                        quantization)
    warnings += more
    if length != wanted:
        length_reason = "Shortened to fit the GPU memory."
    rank = RANKS[aim] * (2 if command == "pt" else 1)
    arguments = method_arguments(method, rlhf_type, rank)
    reasons = {"tuner_type": method_reason}
    if method != "full":
        reasons.update(lora_rank=f"Adapter size for a {aim} aim" + (" (doubled: pre-training learns more)" if command == "pt" else "") + ".",
                       lora_alpha="Twice the rank, the usual strength.",
                       target_modules="Adapters on every linear layer.")
    if method == "qlora":
        for name in ("quant_method", "quant_bits", "bnb_4bit_quant_type", "bnb_4bit_use_double_quant"):
            reasons[name] = "4-bit NF4 base model of QLoRA."
    if rlhf_type:
        reasons["rlhf_type"] = f"The preference method {LABELS[rlhf_type]}."
        arguments["beta"] = BETAS[rlhf_type]
        reasons["beta"] = ("SimPO's usual reward scale." if rlhf_type == "simpo"
                           else "How strongly answers are pushed apart; 0.1 is the usual start.")
        for name, value in PREFERENCE_EXTRAS.get(rlhf_type, {}).items():
            arguments[name] = value
            reasons[name] = f"The usual value of {LABELS[rlhf_type]}."
    arguments["max_length"] = length
    reasons["max_length"] = length_reason
    rate = LEARNING_RATES[(command, "full" if method == "full" else "lora")]
    rate_reason = ("Full training changes every weight, so it learns slowly." if method == "full"
                   else "The usual rate of adapters" + (" for preference tuning" if command == "rlhf" else "") + ".")
    if size >= LARGE_B:
        rate, rate_reason = rate / 2, rate_reason + f" Halved for a model of {LARGE_B}B or more."
    arguments["learning_rate"] = rate
    reasons["learning_rate"] = rate_reason
    epochs = EPOCHS[aim][command][band(rows)]
    arguments["num_train_epochs"] = epochs
    reasons["num_train_epochs"] = (f"{['Fewer than 1000', 'Up to 10000', 'More than 10000'][band(rows)]} rows, {aim} aim."
                                   if rows else f"No dataset chosen: the value for a medium dataset and a {aim} aim.")
    if rows:
        if rows < MIN_EVAL_ROWS:
            split = 0.0
            warnings.append(f"With {rows} rows nothing is held out for evaluation: the best checkpoint cannot be found.")
            reasons["split_dataset_ratio"] = f"Fewer than {MIN_EVAL_ROWS} rows: all of them train."
        else:
            split = round(min(0.1, max(0.01, 100 / rows)), 2)
            reasons["split_dataset_ratio"] = f"About {max(1, math.floor(rows * split))} rows are held out to evaluate."
        arguments["split_dataset_ratio"] = split
    if command == "pt":
        arguments["truncation_strategy"] = "split"
        reasons["truncation_strategy"] = "Long documents are split, not cut."
    if aim == "quick":
        arguments["max_steps"] = QUICK_STEPS
        reasons["max_steps"] = f"A quick check stops after {QUICK_STEPS} steps."
    plan = evaluate(command, arguments, info=info, gpu_mib=gpu, data=data)
    total = plan["steps"]
    if total:
        warmup = round(min(0.1, max(0.03, 10 / total)), 2)
        arguments["warmup_ratio"] = warmup
        reasons["warmup_ratio"] = "About 10 steps, at least 3 % of the steps, to start gently."
        every = max(5, math.ceil(total / CHECKPOINTS[aim]))
        arguments["save_steps"] = every
        reasons["save_steps"] = f"About {CHECKPOINTS[aim]} checkpoint{'s' if CHECKPOINTS[aim] > 1 else ''} in {total} steps."
        if arguments.get("split_dataset_ratio", 1):
            arguments["eval_steps"] = every
            reasons["eval_steps"] = "Evaluates every checkpoint, so the best one is known."
    else:
        arguments["warmup_ratio"] = recipe_defaults(command)["defaults"]["warmup_ratio"]
        reasons["warmup_ratio"] = "The recipe's warm-up."
    checkpointing = True
    if gpu:
        without = evaluate(command, {**arguments, "gradient_checkpointing": False}, info=info, gpu_mib=gpu, data=data)
        checkpointing = without["estimate_mib"] > gpu * autobatch.BUDGET * NO_CHECKPOINTING_SHARE
    arguments["gradient_checkpointing"] = checkpointing
    reasons["gradient_checkpointing"] = ("Saves memory for about a third more time." if checkpointing
                                         else "Plenty of memory: off, which trains faster.")
    plan = evaluate(command, arguments, info=info, gpu_mib=gpu, data=data)
    if plan["fits"] is False and not any("does not fit" in w for w in warnings):
        warnings.append("The estimate exceeds the free GPU memory: training will probably run out of memory.")
    if rows and total is not None and total < 10:
        warnings.append(f"Only {total} optimizer steps: more data or more epochs train better.")
    return {"arguments": arguments, "reasons": reasons, "check": {**plan, "recipe": recipe_id(command, rlhf_type, method)},
            "warnings": warnings}


def keep_known(command: str, arguments: dict, fields: dict[str, dict]) -> tuple[dict, list[str]]:
    """Only the arguments of the pinned schema, typed by it; whatever it lacks is left out with a warning."""
    known = {name: value for name, value in arguments.items() if name in fields}
    warnings = [f"{command}: {name} is no argument of this MS-SWIFT version and is left out"
                for name in arguments if name not in fields]
    typed, errors = jobs.validate_arguments(known, fields)
    return typed, warnings + [f"{command}: {error}" for error in errors]


def split_shared(sections: dict[str, dict]) -> tuple[dict, dict[str, dict]]:
    """The values that every section has alike, and what is left per section."""
    if len(sections) < 2:
        return {}, {command: dict(values) for command, values in sections.items()}
    first, *others = sections.values()
    shared = {name: value for name, value in first.items() if all(name in o and o[name] == value for o in others)}
    return shared, {command: {k: v for k, v in values.items() if k not in shared} for command, values in sections.items()}


def generate(request: dict, fields: dict[str, dict[str, dict]], *, info: autobatch.ModelInfo | None = None,
             context: int | None = None, data: dict | None = None, quantization: bool = True) -> dict:
    """A preset for every command from the answers (checked by `check_request`), the model's facts (`info`, else a
    typical model of `size`), its context limit and the length profile of the dataset of the chosen training type.
    `quantization` says whether the worker image can run QLoRA."""
    command, rlhf_type = KINDS[request["kind"]]
    size = request["size"] if request.get("size") else (info.params / 1e9 if info else 1.7)
    info = info or recipes.example_model(size)
    sections, reasons, checks, warnings, others = {}, {}, {}, [], []
    # The chosen training type first: its warnings stand alone, those of the other commands only when they differ.
    for each in (command, *(c for c in COMMANDS if c != command)):
        kind = rlhf_type if each == "rlhf" and rlhf_type else ("dpo" if each == "rlhf" else None)
        result = for_command(each, kind, request, info, size, context, data if each == command else None, quantization)
        typed, dropped = keep_known(each, result["arguments"], fields[each])
        sections[each] = typed
        reasons[each] = {name: why for name, why in result["reasons"].items() if name in typed}
        checks[each] = result["check"]
        if each == command:
            warnings += result["warnings"]
        else:
            others += [f"{each}: {text}" for text in result["warnings"] if text not in warnings]
        others += dropped
    warnings += others
    sections = {each: sections[each] for each in COMMANDS}
    shared, commands = split_shared(sections)
    aim = request["aim"]
    name = f"{aim.capitalize()} {LABELS[request['kind']]} {size_label(round(size, 2))}"
    memory = request["gpu_mib"]
    where = ("the CPU" if memory == 0 else f"{memory / 1024:.1f} GiB of free GPU memory" if memory else "an unknown GPU")
    description = (f"Generated by Luntu for {LABELS[request['kind']]} of a {size_label(round(size, 2))} model on {where}, "
                   f"aim {aim}" + (f", for a dataset of {data['rows']} rows" if data and data.get("rows") else "") + ".")
    return {"name": name, "description": description, "kind": request["kind"], "command": command,
            "shared": shared, "commands": commands, "values": sections, "reasons": reasons, "checks": checks,
            "warnings": warnings}


# --- The preset file ---
def to_file(name: str, description: str, sections: dict[str, dict], *, swift_version: str | None, created: str,
            inputs: dict | None = None, lotse: dict[str, dict | None] | None = None) -> dict:
    """The preset file; `lotse` maps a command to its Lotse block, of which the file keeps the modules, and the backend
    and phase choices when the block has them; never the reference text."""
    shared, commands = split_shared(sections)
    blocks = {command: {"modules": dict(block.get("modules") or {}),
                        **{key: block[key] for key in ("backend", "phases") if block.get(key)}}
              for command, block in (lotse or {}).items() if isinstance(block, dict)}
    return {"format": FILE_FORMAT, "version": FILE_VERSION, "name": name, "description": description, "created": created,
            "swift_version": swift_version, "shared": shared, "commands": commands, "inputs": inputs or {},
            **({"lotse": blocks} if blocks else {})}


def file_name(name: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in name.strip()).strip("-.") or "preset"
    return safe[:80] + FILE_SUFFIX


def read_file(document) -> tuple[dict, list[str]]:
    """`({name, description, swift_version, sections}, errors)` of a preset file's structure; the arguments of each
    section are the shared part with the command's part, not yet checked against the schema."""
    if not isinstance(document, dict):
        return {}, ["a preset file is a JSON object"]
    errors = []
    if document.get("format") != FILE_FORMAT:
        errors.append(f"format must be {FILE_FORMAT!r}: this is no preset file of Luntu")
    version = document.get("version")
    if version != FILE_VERSION or isinstance(version, bool):
        errors.append(f"version must be {FILE_VERSION}")
    unknown = sorted(set(document) - FILE_KEYS)
    if unknown:
        errors.append(f"unknown keys: {', '.join(map(str, unknown[:10]))}")
    name = document.get("name")
    if not isinstance(name, str) or not jobs.NAME_TEXT.fullmatch(name.strip()):
        errors.append("name must be a text of 1 to 80 characters")
        name = ""
    elif recipes.is_builtin_preset(name):
        errors.append(f"{name.strip()} is the name of a built-in preset: rename it in the file")
    description = document.get("description", "")
    if not isinstance(description, str) or len(description) > MAX_DESCRIPTION or "\0" in description:
        errors.append(f"description must be a text of up to {MAX_DESCRIPTION} characters")
        description = ""
    shared = document.get("shared", {})
    if not isinstance(shared, dict):
        errors.append("shared must be an object")
        shared = {}
    commands = document.get("commands")
    sections = {}
    if not isinstance(commands, dict) or not commands:
        errors.append("commands must be an object with at least one of pt, sft and rlhf")
    else:
        for command, values in commands.items():
            if command not in COMMANDS:
                errors.append(f"commands: {command} is no training command (pt, sft or rlhf)")
            elif not isinstance(values, dict):
                errors.append(f"commands.{command} must be an object")
            else:
                sections[command] = {**shared, **values}
    swift = document.get("swift_version")
    blocks = document.get("lotse", {})
    if not isinstance(blocks, dict):
        errors.append("lotse must hold a block per command")
        blocks = {}
    for command in blocks:
        if command not in sections:
            errors.append(f"lotse: the file has no values for {command}")
    return {"name": name.strip() if isinstance(name, str) else "", "description": description,
            "swift_version": swift if isinstance(swift, str) else None, "sections": sections,
            "lotse": {command: block for command, block in blocks.items() if command in sections}}, errors


def check_sections(sections: dict[str, dict], fields: dict[str, dict[str, dict]]) -> tuple[dict[str, dict], list[str]]:
    """The arguments of every section typed by the pinned schema of its command, and every reason to refuse them."""
    typed_sections, errors = {}, []
    for command, values in sections.items():
        typed, problems = jobs.validate_arguments(values, fields[command])
        errors += [f"{command}: {problem}" for problem in problems]
        if len(json.dumps(typed)) > MAX_COMMAND_CHARS:
            errors.append(f"{command}: the preset is too large")
        typed_sections[command] = typed
    return typed_sections, errors
