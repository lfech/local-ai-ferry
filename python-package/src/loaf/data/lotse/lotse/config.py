"""Check a Lotse configuration against one training run and resolve it into the plan the runtime follows.

Pure and free of torch. A configuration is

    {"format": 1, "reference": {"dataset": PATH, ...}, "modules": {MODULE_ID: {PARAMETER: VALUE}}}

`resolve` returns every problem at once, as sentences, so one request shows all of them (as Luntu does).
"""

import math

from . import manifest

FORMAT = 1
REFERENCE_KEYS = ("dataset", "max_length", "cache")


class ConfigError(ValueError):
    """The configuration cannot be used; `problems` lists every reason."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def method_of(arguments: dict) -> str:
    """lora, qlora or full from the MS-SWIFT arguments; MS-SWIFT's own default tuner is LoRA."""
    tuner = str(arguments.get("tuner_type") or arguments.get("train_type") or "lora").lower()
    if tuner == "full":
        return "full"
    quant = str(arguments.get("quant_method") or "").lower()
    return "qlora" if quant in ("bnb", "bitsandbytes", "hqq", "eetq") or arguments.get("quant_bits") else "lora"


def check_value(parameter: dict, value) -> str | None:
    """Why `value` does not fit the parameter, or None."""
    kind, name = parameter["type"], parameter["name"]
    if kind == "bool":
        return None if isinstance(value, bool) else f"{name} must be true or false"
    if kind == "choice":
        return None if value in parameter["choices"] else f"{name} must be one of {', '.join(parameter['choices'])}"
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
    """Why the module cannot run with this command and method, or None. The sentence names what it needs."""
    if command not in module["commands"]:
        names = {"pt": "continued pre-training", "sft": "fine-tuning", "rlhf": "preference tuning"}
        return f"{module['title']} works only for {' and '.join(names[c] for c in module['commands'])}"
    if method not in module["methods"]:
        names = {"lora": "LoRA", "qlora": "QLoRA", "full": "full training"}
        return f"{module['title']} needs {' or '.join(names[m] for m in module['methods'])}"
    return None


def resolve(config: dict, command: str, method: str, *, allow_planned: bool = False) -> dict:
    """The resolved plan: `{modules: {id: params}, added: [ids], slots: {slot: id}, hooks: [names], reference}`.

    Raises ConfigError with every problem. Instruments that a chosen module requires are added with their defaults.
    """
    problems = []
    by_id = manifest.by_id()
    if not isinstance(config, dict):
        raise ConfigError(["the configuration must be an object"])
    if config.get("format", FORMAT) != FORMAT:
        problems.append(f"format {config.get('format')} is unknown; this Lotse reads format {FORMAT}")
    if command not in manifest.COMMANDS:
        problems.append(f"command {command} is unknown")
    if method not in manifest.METHODS:
        problems.append(f"method {method} is unknown")
    chosen = config.get("modules") or {}
    if not isinstance(chosen, dict):
        raise ConfigError(problems + ["modules must be an object of module names and their settings"])
    modules, slots = {}, {}
    for module_id, settings in chosen.items():
        module = by_id.get(module_id)
        if module is None:
            problems.append(f"no module is called {module_id}")
            continue
        if module["stage"] == "planned" and not allow_planned:
            problems.append(f"{module['title']} is planned but not implemented yet")
            continue
        if reason := fit_reason(module, command, method):
            problems.append(reason)
        settings = {} if settings in (None, True) else settings
        if not isinstance(settings, dict):
            problems.append(f"the settings of {module_id} must be an object")
            continue
        known = {p["name"]: p for p in module["params"]}
        for name in settings:
            if name not in known:
                problems.append(f"{module_id} has no setting {name}")
        values = {}
        for name, parameter in known.items():
            value = settings.get(name, parameter["default"])
            if (why := check_value(parameter, value)) is not None:
                problems.append(f"{module_id}: {why}")
            values[name] = int(value) if parameter["type"] == "int" and isinstance(value, (int, float)) else value
        if module["slot"] is not None:
            if module["slot"] in slots:
                other = by_id[slots[module["slot"]]]["title"]
                problems.append(f"{module['title']} and {other} both take the slot {module['slot']}; choose one")
            slots[module["slot"]] = module_id
        modules[module_id] = values
    added = []
    for module_id in list(modules):
        for need in by_id[module_id]["requires"]:
            if need not in modules:
                modules[need] = {p["name"]: p["default"] for p in by_id[need]["params"]}
                added.append(need)
    if modules.get("fisher-pullback", {}).get("form") == "diagonal" and method != "full":
        problems.append("fisher-pullback: the diagonal form changes every weight and needs full training; adapters "
                        "use the kronecker form")
    if "graft" in modules and not modules["graft"]["target"]:
        problems.append("graft: target must name the folder of the post-trained model")
    reference = config.get("reference") or {}
    if not isinstance(reference, dict):
        problems.append("reference must be an object")
        reference = {}
    for name in reference:
        if name not in REFERENCE_KEYS:
            problems.append(f"reference has no setting {name}")
    readers = [by_id[m]["title"] for m in modules if by_id[m].get("reads_reference")]
    if readers and not reference.get("dataset"):
        problems.append(f"{', '.join(readers)} need reference text: set reference.dataset to a JSONL file")
    if problems:
        raise ConfigError(problems)
    hooks = sorted({hook for module_id in modules for hook in by_id[module_id]["hooks"]})
    return {"format": FORMAT, "command": command, "method": method, "modules": modules, "added": added,
            "slots": slots, "hooks": hooks,
            "reference": {"dataset": reference.get("dataset"), "max_length": int(reference.get("max_length", 1024)),
                          "cache": reference.get("cache")}}
