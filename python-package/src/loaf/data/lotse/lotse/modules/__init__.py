"""Lotse's modules, one file each: the file is the module's whole code, the manifest (`lotse.manifest`) its
description.

A module file is named after its id (`lean-loss` → `lean_loss.py`) and defines `ID` and any of these hooks,
matching the manifest's `hooks`:

    prepare(step: Prepare)   "pre"       in the launcher, before training: may change MS-SWIFT's arguments (those in
                                         the manifest's SETS)
    class Runtime(Module)    "optimizer" setup_optimizer(model, optimizer), before_step(), after_step()
                             "loss"      loss(ctx, outputs, labels, num_items_in_batch, loss_scale), or
                                         token_weights(ctx, batch) on every backend (see lotse.api)
                             "callback"  on_train_begin(ctx, model), on_step_end(ctx, model, state),
                                         on_train_end(ctx, model, state)
    finish(step: Finish)     "post"      after training, on the final checkpoint

Every hook of a run is called in the order of `order`: the instruments first, then the slots in the order of the
training loop. Adding a module is adding a file here and its entry in the manifest; nothing else names it. Admin
plugins (`lotse.plugins`) are files of the same form outside the package; they run only in a training that chooses
them, and after their import their hooks must be the ones their manifest names.
"""

import dataclasses
import importlib
import importlib.util
import os
import pkgutil
import sys

from .. import arguments, manifest


def file_name(module_id: str) -> str:
    """The file of a module: its id with underscores, `lean-loss` → `lean_loss.py`."""
    return module_id.replace("-", "_")


RUNTIME_HOOKS = {"optimizer": ("setup_optimizer", "before_step", "after_step"),
                 "loss": ("loss", "token_weights"),
                 "callback": ("on_train_begin", "on_step_end", "on_train_end")}


def hooks_of(loaded) -> set:
    """The hooks that a module file defines, in the manifest's names."""
    found = set()
    if hasattr(loaded, "prepare"):
        found.add("pre")
    if hasattr(loaded, "finish"):
        found.add("post")
    runtime = getattr(loaded, "Runtime", None)
    for hook, methods in RUNTIME_HOOKS.items():
        if runtime is not None and any(hasattr(runtime, m) for m in methods):
            found.add(hook)
    return found


def code(module_id: str):
    """The Python module of `module_id`, or None for a module without code (planned). Only the modules a run uses
    are imported, so one module's file cannot break another's run."""
    if not os.path.isfile(os.path.join(__path__[0], file_name(module_id) + ".py")):
        return plugin_code(module_id)
    loaded = importlib.import_module(f"{__name__}.{file_name(module_id)}")
    if loaded.ID != module_id:
        raise RuntimeError(f"the module file {file_name(module_id)}.py declares the id {loaded.ID}")
    return loaded


def plugin_code(module_id: str):
    """The Python module of an admin plugin, imported from its file; None when no plugin has the id."""
    _entries, paths, _problems = manifest.plugins()
    path = paths.get(module_id)
    if path is None:
        return None
    name = f"lotse_plugin_{file_name(module_id)}"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    try:
        spec.loader.exec_module(loaded)
    except BaseException:
        del sys.modules[name]
        raise
    declared = set(manifest.by_id()[module_id]["hooks"])
    if getattr(loaded, "ID", None) != module_id or hooks_of(loaded) != declared:
        del sys.modules[name]
        raise RuntimeError(f"the plugin {os.path.basename(path)} must define ID {module_id!r} and exactly the hooks "
                           f"of its MANIFEST ({', '.join(sorted(declared))}); it defines "
                           f"{', '.join(sorted(hooks_of(loaded))) or 'none'}")
    return loaded


def load() -> dict:
    """`{module id: Python module}` of every module file (for tests and tools; runs use `code`)."""
    found = {}
    for info in pkgutil.iter_modules(__path__):
        loaded = importlib.import_module(f"{__name__}.{info.name}")
        if loaded.ID not in manifest.BY_ID or file_name(loaded.ID) != info.name:
            raise RuntimeError(f"the module file {info.name}.py has the id {loaded.ID}, which the manifest lacks "
                               f"or which names another file")
        found[loaded.ID] = loaded
    return found


def order(module_id: str) -> tuple:
    """Instruments first (statistics before monitor, then the plugins' by id), then by slot in the order of the
    training loop."""
    slot = manifest.by_id()[module_id]["slot"]
    if slot is None:
        if module_id in manifest.INSTRUMENTS:
            return (0, manifest.INSTRUMENTS.index(module_id), "")
        return (0, len(manifest.INSTRUMENTS), module_id)
    return (1, manifest.SLOT_IDS.index(slot), "")


def active(plan: dict) -> list:
    """`[(id, Python module, settings)]` of the run's modules that have code, in hook order."""
    found = [(m, code(m), plan["modules"][m]) for m in sorted(plan["modules"], key=order)]
    return [(m, c, settings) for m, c, settings in found if c is not None]


@dataclasses.dataclass
class Prepare:
    """What a `prepare` hook may read and change: the plan (written to plan.json for the training processes), MS-SWIFT's
    arguments (through `set`), the work folder, the device for measurements and the log."""
    plan: dict
    argv: list
    work: str
    device: str
    log: object = print
    environment: dict = dataclasses.field(default_factory=dict)

    @property
    def arguments(self) -> dict:
        return arguments.parse(self.argv)

    def set(self, name: str, values):
        self.argv = arguments.set_arg(self.argv, name, values)


@dataclasses.dataclass
class Finish:
    """What a `finish` hook works on: the final checkpoint `folder` inside MS-SWIFT's `output`. A hook returns a
    dictionary of facts, which is recorded in the checkpoint's lotse.json, or None."""
    plan: dict
    folder: str
    output: str
    log: object = print

    def checkpoint_step(self) -> str:
        return os.path.basename(self.folder).split("-")[-1]
