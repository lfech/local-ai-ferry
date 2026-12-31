"""Admin plugins: training modules that the admins of a server add without changing Lotse.

`LOTSE_PLUGINS` names one or more folders, separated like PATH. Every `<name>.py` in them is one plugin, written like
a built-in module file (see `lotse.modules`), with a literal `MANIFEST` dictionary in place of an entry in
`lotse.manifest`:

    ID = "my-loss"
    MANIFEST = {
        "slot": "loss", "title": "My loss", "summary": "What it does, in one sentence.",
        "commands": ["pt", "sft"], "methods": ["lora", "full"], "hooks": ["loss"], "requires": [],
        "stage": "experimental", "pros": ["..."], "cons": ["..."], "papers": [],
        "params": [{"name": "strength", "type": "float", "default": 1.0, "label": "Strength", "help": "...",
                    "min": 0.0, "max": 4.0}],
    }

The manifest is read without running the file (`ast.literal_eval`), so listing the modules never runs an admin's
code; the file runs only in a training whose configuration chooses the plugin, with the rights of that training. A
plugin's id must not be one of Lotse's own, and its file is named after its id (`my-loss` → `my_loss.py`).

A plugin's hooks use only the plugin API of `lotse.api`. The optional `needs` names the backend features it needs
beyond what its hooks imply (`model_forward`, `optimizer_regroup`, …); the manifest adds the generated `needs` and
the `backends` it runs on (`lotse.manifest.complete`).
"""

import ast
import hashlib
import os
import re


ENV = "LOTSE_PLUGINS"
ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
REQUIRED = ("slot", "title", "summary", "commands", "methods", "hooks")
OPTIONAL = {"requires": [], "params": [], "stage": "experimental", "pros": [], "cons": [], "papers": [],
            "number": "P", "cost": "", "reads_reference": False, "needs": []}
HOOKS = ("pre", "optimizer", "callback", "loss", "post")
PARAM_TYPES = ("int", "float", "bool", "choice", "path")

_cache: dict = {}


def folders(value: str | None = None) -> list[str]:
    value = os.environ.get(ENV, "") if value is None else value
    return [folder for folder in value.split(os.pathsep) if folder]


def read(path: str) -> tuple[str | None, dict | None, str | None]:
    """`(id, manifest, problem)` of a plugin file, from its source text only."""
    try:
        with open(path, encoding="utf-8") as stream:
            tree = ast.parse(stream.read(), filename=path)
    except (OSError, SyntaxError, ValueError) as error:
        return None, None, f"{os.path.basename(path)}: cannot be read ({error})"
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("ID", "MANIFEST"):
                try:
                    found[node.targets[0].id] = ast.literal_eval(node.value)
                except ValueError:
                    return None, None, f"{os.path.basename(path)}: {node.targets[0].id} must be a literal"
    if not isinstance(found.get("ID"), str) or not isinstance(found.get("MANIFEST"), dict):
        return None, None, f"{os.path.basename(path)}: needs a literal ID string and a literal MANIFEST dictionary"
    return found["ID"], found["MANIFEST"], None


def check(module_id: str, entry: dict, file_name: str, builtin: dict, slot_ids, commands, methods, stages,
          instruments) -> list[str]:
    """The problems of one plugin's manifest; empty when it can be offered."""
    name = f"plugin {file_name}"
    problems = []
    if not ID_PATTERN.match(module_id):
        problems.append(f"{name}: the id {module_id!r} must be lower case words joined by hyphens")
    if module_id in builtin:
        problems.append(f"{name}: the id {module_id} is one of Lotse's own modules")
    if file_name != module_id.replace("-", "_") + ".py":
        problems.append(f"{name}: a plugin with the id {module_id} must be in {module_id.replace('-', '_')}.py")
    for key in REQUIRED:
        if key not in entry:
            problems.append(f"{name}: MANIFEST lacks {key}")
    for key in entry:
        if key not in REQUIRED and key not in OPTIONAL:
            problems.append(f"{name}: MANIFEST has the unknown key {key}")
    if problems:
        return problems
    if entry["slot"] is not None and entry["slot"] not in slot_ids:
        problems.append(f"{name}: slot {entry['slot']} is unknown; slots are {', '.join(slot_ids)} or None")
    for key, allowed in (("commands", commands), ("methods", methods), ("hooks", HOOKS)):
        values = entry[key]
        if not isinstance(values, list) or not values or any(v not in allowed for v in values):
            problems.append(f"{name}: {key} must be a non-empty list of {', '.join(allowed)}")
    for key in ("title", "summary"):
        if not isinstance(entry[key], str) or not entry[key].strip():
            problems.append(f"{name}: {key} must be a text")
    if entry.get("stage", "experimental") not in stages:
        problems.append(f"{name}: stage must be one of {', '.join(stages)}")
    for need in entry.get("requires", []):
        if need not in instruments:
            problems.append(f"{name}: requires {need}, which is not one of Lotse's instruments")
    from .manifest import FEATURES
    needs = entry.get("needs", [])
    if not isinstance(needs, list) or any(n not in FEATURES for n in needs):
        problems.append(f"{name}: needs must be a list of {', '.join(FEATURES)}")
    for key in ("pros", "cons", "papers"):
        values = entry.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
            problems.append(f"{name}: {key} must be a list of texts")
    params = entry.get("params", [])
    if not isinstance(params, list):
        problems.append(f"{name}: params must be a list")
        params = []
    for p in params:
        if not isinstance(p, dict) or not {"name", "type", "default", "label", "help"} <= set(p):
            problems.append(f"{name}: every parameter needs name, type, default, label and help")
        elif p["type"] not in PARAM_TYPES:
            problems.append(f"{name}: parameter {p['name']} has the unknown type {p['type']}")
        elif p["type"] == "choice" and p["default"] not in p.get("choices", []):
            problems.append(f"{name}: parameter {p['name']} defaults to {p['default']!r}, which is not a choice")
    return problems


def discover(builtin: dict, slot_ids, commands, methods, stages, instruments, value: str | None = None):
    """`(entries, paths, problems)`: the valid plugins of the folders as manifest entries, their files, and every
    problem found. A broken plugin is left out and reported; it never hides the others."""
    names = tuple(folders(value))
    key = signature(names)
    if key in _cache:
        return _cache[key]
    entries, paths, problems = {}, {}, []
    for folder in names:
        if not os.path.isdir(folder):
            problems.append(f"the plugin folder {folder} does not exist")
            continue
        for file_name in sorted(os.listdir(folder)):
            if not file_name.endswith(".py") or file_name.startswith(("_", ".")):
                continue
            path = os.path.join(folder, file_name)
            module_id, entry, problem = read(path)
            if problem:
                problems.append(problem)
                continue
            found = check(module_id, entry, file_name, builtin, slot_ids, commands, methods, stages, instruments)
            if module_id in entries:
                found.append(f"plugin {file_name}: the id {module_id} is also in {paths[module_id]}")
            if found:
                problems.extend(found)
                continue
            entries[module_id] = {**{k: (list(v) if isinstance(v, list) else v) for k, v in OPTIONAL.items()},
                                  **entry, "id": module_id, "source": "plugin", "plugin": file_name}
            paths[module_id] = path
    _cache[key] = (entries, paths, problems)
    return _cache[key]


def signature(names: tuple) -> tuple:
    """The folders with the names, sizes and times of their files: a changed plugin is read again."""
    out = []
    for folder in names:
        try:
            listing = tuple(sorted((e.name, e.stat().st_size, e.stat().st_mtime_ns) for e in os.scandir(folder)
                                   if e.name.endswith(".py")))
        except OSError:
            listing = None
        out.append((folder, listing))
    return tuple(out)


def digest(path: str) -> str:
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()
