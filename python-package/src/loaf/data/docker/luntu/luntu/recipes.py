"""The Luntu recipes: SFT and pre-training (LoRA, QLoRA, full), preference tuning (DPO, ORPO, SimPO, CPO and KTO), a few essential settings and defaults."""

import math

from . import autobatch

# RUI-12: in the order of the usual training cycle (pre-training, fine-tuning, preference tuning).
RECIPES = [
    {"version": 2, "id": "pt-lora", "command": "pt", "title": "Continued pre-training (LoRA)",
     "description": "Let a model read your documents (plain text rows) with small adapter layers.",
     "method": "lora", "global_batch": 32,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "lora_rank"],
     "defaults": {"tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 1e-4, "max_length": 2048,
                  "global_batch_size": 32, "lora_rank": 16, "lora_alpha": 32, "target_modules": ["all-linear"],
                  "warmup_ratio": 0.03, "split_dataset_ratio": 0.02,
                  "truncation_strategy": "split"}},
    {"version": 2, "id": "pt-qlora", "command": "pt", "title": "Continued pre-training (QLoRA)",
     "description": "Let a model read your documents with LoRA adapters on a 4-bit quantized base model.",
     "method": "lora", "global_batch": 32,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "lora_rank"],
     "defaults": {"tuner_type": "lora", "quant_method": "bnb", "quant_bits": "4", "bnb_4bit_quant_type": "nf4",
                  "bnb_4bit_use_double_quant": True, "num_train_epochs": 1, "learning_rate": 1e-4,
                  "max_length": 2048, "global_batch_size": 32, "lora_rank": 16, "lora_alpha": 32,
                  "target_modules": ["all-linear"], "warmup_ratio": 0.03, "split_dataset_ratio": 0.02,
                  "truncation_strategy": "split"}},
    {"version": 2, "id": "pt-full", "command": "pt", "title": "Continued pre-training (full)",
     "description": "Continue training every weight on your documents. Needs the most memory.",
     "method": "full", "global_batch": 32,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "save_steps"],
     "defaults": {"tuner_type": "full", "num_train_epochs": 1, "learning_rate": 1e-5, "max_length": 2048,
                  "global_batch_size": 32, "save_steps": 100, "warmup_ratio": 0.03, "split_dataset_ratio": 0.02,
                  "truncation_strategy": "split"}},
    {"version": 1, "id": "sft-lora", "command": "sft", "title": "Fine-tuning (SFT, LoRA)",
     "description": "Teach a chat model your answers by training small adapter layers. Fast and light on memory.",
     "method": "lora", "global_batch": 16,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "lora_rank"],
     "defaults": {"tuner_type": "lora", "num_train_epochs": 3, "learning_rate": 1e-4, "max_length": 2048,
                  "global_batch_size": 16, "lora_rank": 8, "lora_alpha": 32, "target_modules": ["all-linear"],
                  "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "sft-qlora", "command": "sft", "title": "Fine-tuning (SFT, QLoRA)",
     "description": "LoRA adapters on a 4-bit quantized base model: lighter on memory for larger models.",
     "method": "lora", "global_batch": 16,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "lora_rank"],
     "defaults": {"tuner_type": "lora", "quant_method": "bnb", "quant_bits": "4", "bnb_4bit_quant_type": "nf4",
                  "bnb_4bit_use_double_quant": True, "num_train_epochs": 3, "learning_rate": 1e-4,
                  "max_length": 2048, "global_batch_size": 16, "lora_rank": 8, "lora_alpha": 32,
                  "target_modules": ["all-linear"], "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "sft-full", "command": "sft", "title": "Fine-tuning (SFT, full)",
     "description": "Train every weight of a chat model. Needs several times the memory of LoRA.",
     "method": "full", "global_batch": 16,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "save_steps"],
     "defaults": {"tuner_type": "full", "num_train_epochs": 2, "learning_rate": 1e-5, "max_length": 2048,
                  "global_batch_size": 16, "save_steps": 100, "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "dpo-lora", "command": "rlhf", "title": "Preference tuning (DPO, LoRA)",
     "description": "Teach a chat model to prefer chosen answers over rejected ones with LoRA adapters.",
     "method": "lora", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "dpo", "tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 5e-5,
                  "max_length": 1024, "global_batch_size": 8, "beta": 0.1, "lora_rank": 8, "lora_alpha": 32,
                  "target_modules": ["all-linear"], "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "dpo-qlora", "command": "rlhf", "title": "Preference tuning (DPO, QLoRA)",
     "description": "DPO with LoRA adapters on a 4-bit quantized base model: lighter on memory for larger models.",
     "method": "lora", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "dpo", "tuner_type": "lora", "quant_method": "bnb", "quant_bits": "4",
                  "bnb_4bit_quant_type": "nf4", "bnb_4bit_use_double_quant": True, "num_train_epochs": 1,
                  "learning_rate": 5e-5, "max_length": 1024, "global_batch_size": 8, "beta": 0.1, "lora_rank": 8,
                  "lora_alpha": 32, "target_modules": ["all-linear"], "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "dpo-full", "command": "rlhf", "title": "Preference tuning (DPO, full)",
     "description": "DPO over all weights of a chat model. Needs much more memory than LoRA.",
     "method": "full", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "dpo", "tuner_type": "full", "num_train_epochs": 1, "learning_rate": 5e-6,
                  "max_length": 1024, "global_batch_size": 8, "beta": 0.1, "warmup_ratio": 0.05,
                  "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "orpo-lora", "command": "rlhf", "title": "Preference tuning (ORPO, LoRA)",
     "description": "Teach a chat model to prefer chosen answers over rejected ones without a reference model.",
     "method": "lora", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "orpo", "tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 5e-5,
                  "max_length": 1024, "global_batch_size": 8, "beta": 0.1, "lora_rank": 8, "lora_alpha": 32,
                  "target_modules": ["all-linear"], "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 2, "id": "simpo-lora", "command": "rlhf", "title": "Preference tuning (SimPO, LoRA)",
     "description": "Simple preference optimization with a reference-free margin; pairs chosen and rejected answers.",
     "method": "lora", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "simpo", "tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 5e-5,
                  "max_length": 1024, "global_batch_size": 8, "beta": 2.0, "simpo_gamma": 0.5, "cpo_alpha": 0.0,
                  "lora_rank": 8, "lora_alpha": 32, "target_modules": ["all-linear"], "warmup_ratio": 0.05,
                  "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "cpo-lora", "command": "rlhf", "title": "Preference tuning (CPO, LoRA)",
     "description": "Contrastive preference optimization: preference loss plus a likelihood term on the chosen answers, no reference model.",
     "method": "lora", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "cpo", "tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 5e-5,
                  "max_length": 1024, "global_batch_size": 8, "beta": 0.1, "cpo_alpha": 1.0, "lora_rank": 8,
                  "lora_alpha": 32, "target_modules": ["all-linear"], "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"version": 1, "id": "kto-lora", "command": "rlhf", "title": "Preference tuning (KTO, LoRA)",
     "description": "Teach a chat model from unpaired examples marked desirable or undesirable with a label.",
     "method": "lora", "global_batch": 8,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "beta"],
     "defaults": {"rlhf_type": "kto", "tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 5e-5,
                  "max_length": 1024, "global_batch_size": 8, "beta": 0.1, "lora_rank": 8, "lora_alpha": 32,
                  "target_modules": ["all-linear"], "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
]
LABELS = {"num_train_epochs": "Epochs", "learning_rate": "Learning rate", "max_length": "Max length",
          "global_batch_size": "Global batch", "lora_rank": "LoRA rank", "save_steps": "Save every N steps",
          "beta": "Preference strength (beta)"}
# The arguments that every training run gets, whatever the recipe says: results land directly in the run folder, and no
# integration reports anywhere.
FIXED = {"add_version": False, "report_to": ["none"], "logging_steps": 5, "save_steps": 100, "eval_steps": 100,
         "save_total_limit": 2, "seed": 42,
         "gradient_checkpointing": True}
# Luntu-level settings that are no MS-SWIFT arguments.
LUNTU_SETTINGS = ("global_batch_size",)


def get(recipe_id: str) -> dict | None:
    return next((recipe for recipe in RECIPES if recipe["id"] == recipe_id), None)


# The Python packages of the worker image that a recipe needs beyond MS-SWIFT; the runner reports what the image holds.
NEEDS = {"bitsandbytes": "QLoRA needs bitsandbytes, which this worker image lacks: the GPU variants of loaf/swift carry it "
                         "(loaf build); the CPU variant cannot run QLoRA"}


def needs(recipe: dict) -> list[str]:
    """The worker packages that the recipe's defaults need."""
    defaults = recipe["defaults"]
    return ["bitsandbytes"] if str(defaults.get("quant_method") or "").lower() in ("bnb", "bitsandbytes") else []


def method(recipe: dict) -> str:
    """lora, qlora or full."""
    if recipe.get("method") == "full":
        return "full"
    return "qlora" if needs(recipe) else "lora"


def availability(recipe: dict, packages: dict | None) -> tuple[bool, str | None]:
    """Whether the worker image can run the recipe and, if not, why. Unknown packages (no answer from the runner yet)
    count as available: the plan then shows the problem."""
    if not isinstance(packages, dict):
        return True, None
    for name in needs(recipe):
        if name in packages and not packages[name]:
            return False, NEEDS[name]
    return True, None


# The usual model sizes in billions of parameters, which the recipe picker offers; it interpolates any other size.
MODEL_SIZES = (0.3, 0.5, 0.6, 1, 1.5, 1.7, 2, 3, 4, 7, 8, 9, 12, 14, 20, 24, 27, 32, 70, 120)
# Hidden size, layers and intermediate size of Qwen3 0.6B to 32B and Qwen2.5 72B, by billions of parameters.
SHAPES = ((0.6, 1024, 28, 3072), (1.7, 2048, 28, 6144), (4, 2560, 36, 9728), (8, 4096, 36, 12288),
          (14, 5120, 40, 17408), (32, 5120, 64, 25600), (72, 8192, 80, 29568))


def example_model(size: float) -> autobatch.ModelInfo:
    """A typical dense model of `size` billion parameters; its shape lies between the two nearest of SHAPES."""
    low, high = next(((a, b) for a, b in zip(SHAPES, SHAPES[1:]) if size <= b[0]), SHAPES[-2:])
    share = math.log(size / low[0]) / math.log(high[0] / low[0])
    hidden, layers, intermediate = (round(a * (b / a) ** share) for a, b in zip(low[1:], high[1:]))
    return autobatch.ModelInfo(int(size * 1e9), hidden, layers, 151936, intermediate, "bfloat16")


def memory(recipe: dict, size: float) -> int:
    """The free GPU memory in MiB from which the batch plan (RUI-11) says that the recipe fits a model of `size` billion
    parameters: batch 1, the recipe's own max length and LoRA rank. An estimate, no measurement."""
    defaults, info = recipe["defaults"], example_model(size)
    kind = autobatch.profile(recipe["command"], defaults)
    return math.ceil((autobatch.estimate_mib(
        info, recipe["method"], info.dtype, defaults["max_length"], bool(FIXED["gradient_checkpointing"]), 1,
        defaults.get("lora_rank", 8), quant_bits=autobatch.quantization_bits(defaults), pairs=kind["pairs"],
        reference=kind["reference"])) / autobatch.BUDGET)


def public(recipe: dict, packages: dict | None = None) -> dict:
    """The recipe as GET /api/recipes shows it."""
    from . import datasets
    available, reason = availability(recipe, packages)
    return {"id": recipe["id"], "command": recipe["command"], "title": recipe["title"],
            "description": recipe["description"], "memory": [[size, memory(recipe, size)] for size in MODEL_SIZES],
            "essentials": [{"name": name, "label": LABELS[name]} for name in recipe["essentials"]],
            "defaults": recipe["defaults"], "version": recipe.get("version", 1),
            "formats": list(datasets.accepted_formats(recipe["command"], recipe["defaults"].get("rlhf_type"))),
            "artifact": "Full model" if recipe.get("method") == "full" else "LoRA adapter",
            "method": method(recipe), "available": available, "reason": reason}


# T10: read-only presets that every account sees first, per command. NEFTune adds noise to the embeddings of supervised
# fine-tuning only.
BUILTIN_PRESETS: list[dict] = [
    {"name": "DoRA", "commands": ("pt", "sft", "rlhf"), "overrides": {"use_dora": True},
     "description": "Weight-decomposed LoRA: often a little better than LoRA at the same rank, somewhat slower."},
    {"name": "rsLoRA", "commands": ("pt", "sft", "rlhf"), "overrides": {"use_rslora": True, "lora_alpha": 11},
     # The recipe's strength alpha / rank, at its own rank: 32/16 for pt.
     "changes": {"pt": {"lora_alpha": 8}},
     "description": "Rank-stabilized scaling (alpha / sqrt(rank)): a higher rank does not weaken the adapter. Alpha is set "
                    "so that the adapter is as strong as in the recipe at its own rank."},
    {"name": "NEFTune", "commands": ("sft",), "overrides": {"neftune_noise_alpha": 5},
     "description": "Noisy embeddings during fine-tuning (alpha 5): can improve chat answers on small datasets."},
    # A bundle of Lotse modules without MS-SWIFT arguments of its own (LTS-5). Built-in presets carry no reference text
    # and are listed only while every module of theirs is marked ready in the manifest (rule 8).
    {"name": "Protect knowledge", "commands": ("pt", "sft", "rlhf"), "overrides": {},
     "lotse": {"modules": {"input-projection": {}, "fisher-pullback": {}, "monitor": {}, "statistics": {}},
               "reference": None},
     "description": "Lotse: protected input directions, Fisher pull-back and the side-effect monitor."},
]


def builtin_presets(command: str | None, manifest: dict | None = None) -> list[dict]:
    """The built-in presets of a command, or of every command; one with Lotse modules only when the manifest marks all
    of them ready and they fit the command."""
    def offered(preset: dict, command: str) -> bool:
        block = preset.get("lotse")
        if block is None:
            return True
        if manifest is None:
            return False
        known = {module["id"]: module for module in manifest.get("modules", []) if isinstance(module, dict)}
        return all(known.get(module_id, {}).get("stage") == "ready" and command in known[module_id]["commands"]
                   for module_id in block["modules"])

    return [{"name": p["name"], "command": c, "builtin": True, "overrides": {**p["overrides"], **p.get("changes", {}).get(c, {})},
             "description": p["description"], **({"lotse": p["lotse"]} if "lotse" in p else {})}
            for c in (("pt", "sft", "rlhf") if command is None else (command,)) for p in BUILTIN_PRESETS
            if c in p["commands"] and offered(p, c)]


def is_builtin_preset(name: str) -> bool:
    return any(p["name"].casefold() == str(name).strip().casefold() for p in BUILTIN_PRESETS)
