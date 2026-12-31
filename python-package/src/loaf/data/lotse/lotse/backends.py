"""The training backends, and the launcher's checks of a run against the chosen one (lotse-backend.md, sections 3.1
and 3.5.3).

Every shim declares its `CAPABILITIES`; `lotse.manifest.BACKENDS` holds the same as data (a test keeps them equal), so
that the manifest generates each module's `needs` and `backends` without importing a shim. A module runs on a backend
when its hooks are among the shim's and its needs among the shim's features. Listing the backends imports none.
"""

import importlib
import os

from . import manifest

DEFAULT = manifest.DEFAULT_BACKEND
SHIMS = {"swift": "lotse.shims.swift"}  # name: module of its shim, for the backends of manifest.BACKENDS built so far


def shim(name: str):
    if name not in SHIMS:
        raise ValueError(f"unknown backend {name}; the backends are {', '.join(SHIMS)}")
    return importlib.import_module(SHIMS[name])


def capabilities(name: str) -> dict:
    return manifest.BACKENDS[name]


def problems(name: str, plan: dict, by_id: dict) -> list[str]:
    """Why the resolved `plan` cannot train on the backend `name`; empty when it can. Checked before anything
    starts."""
    if name not in manifest.BACKENDS:
        return [f"unknown backend {name}; the backends are {', '.join(manifest.training_backends())}"]
    capability = capabilities(name)
    title, features = capability["title"], capability["features"]
    if capability["kind"] != "training":
        return [f"{title} does not train; it generates text for modules"]
    if name not in SHIMS or capability["stage"] == "planned":
        return [f"{title}: this Lotse does not have this backend yet"]
    command, method, found = plan["command"], plan["method"], []
    if command not in capability["commands"]:
        found.append(f"{title} does not run {command}")
    if method not in capability["methods"]:
        found.append(f"{title} does not train {method}")
    if (os.environ.get("NPROC_PER_NODE") or os.environ.get("NNODES")) and "multi_gpu" not in features:
        found.append(f"{title} trains on one GPU only (NPROC_PER_NODE is set)")
    for module_id in plan["modules"]:
        lacking = manifest.missing(by_id[module_id], name)
        if lacking:
            found.append(f"{by_id[module_id]['title']} does not run on {title}: it needs {', '.join(lacking)}")
    return found


def refused(name: str, names) -> list[str]:
    """The MS-SWIFT argument names that the backend `name` does not take."""
    accepted = capabilities(name)["arguments"]
    return [] if accepted == "all" else sorted(n for n in names if n not in accepted)
