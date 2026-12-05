"""loaf research client: the commands that loaf runs in the research controller's image.

In the running controller (docker compose exec): health, runners, capabilities, submit, list, show, cancel,
export and reproduce. In a disposable, network-less container: staged and stage, which put recipes, adapters, experiment
manifests and runner hooks into the research configuration volume.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request

import controller
import gguf

# The client talks only to the controller's loopback API inside the controller container.
API = "http://127.0.0.1:8090"
TERMINAL = ("completed", "failed", "cancelled", "incomplete")


# The same secret authenticates this client and the controller's dispatcher calls.
def key() -> bytes:
    return controller.KEY_FILE.read_bytes().strip()


# Call the controller with its bearer key and surface its error text.
def call(method: str, path: str, body=None, *, raw: bool = False):
    request = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(),
                                     method=method, headers={"Content-Type": "application/json",
                                                             "Authorization": "Bearer " + key().decode()})

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail).get("error", detail)
        except ValueError:
            pass
        raise SystemExit(f"Error: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise SystemExit(f"Error: the research controller does not answer: {exc}") from exc

    return data if raw else json.loads(data)


# Probe the controller health endpoint without using the authenticated client.
def health(_args) -> int:
    try:
        with urllib.request.urlopen(API + "/health", timeout=4) as response:
            return 0 if response.status == 200 else 1
    except (urllib.error.URLError, OSError):
        return 1


# Query the dispatcher directly for runner generations, which the controller exposes.
def runners(args) -> int:
    dispatcher = controller.Dispatcher(controller.DISPATCHER, key(), timeout=10)
    try:
        found = dispatcher.call("GET", "/v1/runners")["runners"]
    except controller.ResearchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(found, indent=1))
        return 0

    if not found:
        print("No model runner is loaded. A run loads its recipe's model.")

    for item in found:
        adapters = len(item["research_adapters"])
        print(f"{item['id']}  sha256:{(item['digest'] or '?')[:12]}  device {controller.device_name(item)}  "
              f"slots {item['parallel']}  context {item['context']}  research adapters {adapters}")

    return 0


# Print provider capabilities, qualified operations, runners and staged experiments.
def capabilities(args) -> int:
    found = call("GET", "/v2/capabilities")

    if args.json:
        print(json.dumps(found, indent=1))
        return 0

    for provider in found["providers"]:
        print(f"Provider {provider['name']}: observation {provider['observation']}, adapters "
              f"{', '.join(provider['formats']['adapter'])}, one run at a time")
        for operation in provider["operations"]:
            places = ", ".join(f"{item['build']} on {item['device']} (run {item['run']})"
                               for item in operation["qualified_on"]) or "not yet; run a conformance experiment"
            print(f"  {operation['name']:<20} qualified: {places}")
        for runner in provider["runners"]:
            print(f"  Runner {runner['generation']}  sha256:{runner['model_sha256'][:12]}  build {runner['build']}  "
                  f"device {runner['device']}  qualified {', '.join(runner['qualified']) or 'none'}")

    for experiment in found["experiments"]:
        print(f"Experiment {experiment['name']}  {experiment['manifest_digest']}"
              + ("  conformance" if experiment["conformance"] else ""))

    return 0


# Format one run record for humans, including reproducibility and conformance.
def summary(record: dict) -> str:
    lines = [f"Run {record['id']}  {record['experiment']}  {record['state']}"
             + (f"  reproduces {record['reproduces']}" if record.get("reproduces") else "")]

    if record.get("error"):
        lines.append(f"  Error: {record['error']}")

    result = record.get("result")
    if result:
        environment = result["environment"]
        lines.append(f"  Model {environment['model']}  runner {environment['runner']['id']}  "
                     f"build {environment['build_info']}  device {environment.get('device', 'unknown')}"
                     + ("  (runner reloaded)" if environment["reloaded"] else ""))
        if environment.get("build_info_expected") and environment["build_info_expected"] != environment["build_info"]:
            lines.append(f"  Note: the recipe expects build {environment['build_info_expected']}")
        lines.append(f"  Metric {result['metric_definition']}")
        for example in result["examples"]:
            texts = " vs ".join(repr(item["text"]) for item in example["candidates"])
            lines.append(f"  {example['name']}: {texts}")
            for name, arm in example["arms"].items():
                mean = "unavailable" if arm["mean"] is None else f"{arm['mean']:+.6f}"
                effect = "" if arm["effect"] is None else f"  effect {arm['effect']:+.6f}"
                missing = f"  {arm['unavailable']} unavailable" if arm["unavailable"] else ""
                lines.append(f"    {name:<16} margin {mean}  spread {arm['spread'] or 0:.2e}{effect}{missing}")
        lines.append(f"  Repeatable within {result['tolerance']}: {'yes' if result['repeatable'] else 'no'}")
        check = result.get("conformance")
        if check:
            deviation = "unavailable" if check["max_deviation"] is None else f"{check['max_deviation']:.2e}"
            lines.append(f"  Conformance within {check['tolerance']}: {'passed' if check['passed'] else 'failed'} "
                         f"(max deviation {deviation})"
                         + (f"; qualifies {', '.join(check['operations'])} on this build and device"
                            if check["passed"] else ""))

    reproduction = record.get("reproduction")
    if reproduction:
        drift = reproduction["max_drift"]
        lines.append(f"  Reproduces {reproduction['original']}: {'yes' if reproduction['reproduced'] else 'no'}"
                     f" (max drift {drift if drift is None else f'{drift:.2e}'}, tolerance {reproduction['tolerance']}"
                     + ("" if reproduction["same_build"] else ", different runner build") + ")")

    return "\n".join(lines)


# Poll until the run reaches a terminal state, then print its summary.
def wait(run_id: str) -> int:
    while True:
        record = call("GET", f"/v1/runs/{run_id}")

        if record["state"] in TERMINAL:
            print(summary(record))
            return 0 if record["state"] == "completed" and (
                not record.get("reproduction") or record["reproduction"]["reproduced"]) else 1
        time.sleep(1)


# Read a staged or stdin manifest, submit it, and optionally wait for the result.
def submit(args) -> int:
    if args.name == "-":
        manifest = controller.parse_json(sys.stdin.buffer.read(controller.LIMIT + 1), "experiment manifest")
    else:
        path = controller.CONFIG / "experiments" / f"{args.name}.json"
        if not path.is_file():
            staged = sorted(item.stem for item in (controller.CONFIG / "experiments").glob("*.json"))
            print(f"Error: no staged experiment {args.name}. Staged: {', '.join(staged) or 'none'}. "
                  "Run loaf download research, or pass a manifest file.", file=sys.stderr)
            return 1
        manifest = controller.parse_json(path.read_bytes(), str(path))

    run_id = call("POST", "/v1/runs", {"manifest": manifest})["id"]
    print(f"Submitted run {run_id}.", flush=True)

    return wait(run_id) if args.wait else 0


# Start a run that reproduces an earlier run's measurements.
def reproduce(args) -> int:
    run_id = call("POST", "/v1/runs", {"reproduces": args.run})["id"]

    print(f"Submitted run {run_id}, which reproduces {args.run}.", flush=True)

    return wait(run_id) if args.wait else 0


# List runs with their states and reproduction links.
def list_runs(args) -> int:
    runs = call("GET", "/v1/runs")["runs"]

    if args.json:
        print(json.dumps(runs, indent=1))
    elif not runs:
        print("No research runs yet.")

    for item in runs if not args.json else ():
        print(f"{item['id']}  {item['state']:<10}  {item['experiment']}"
              + (f"  reproduces {item['reproduces']}" if item["reproduces"] else ""))

    return 0


# Print one run as JSON or as the human summary.
def show(args) -> int:
    record = call("GET", f"/v1/runs/{args.run}")

    print(json.dumps(record, indent=1) if args.json else summary(record))

    return 0


# Ask the controller to cancel the run at its next request boundary.
def cancel(args) -> int:
    cancelled = call("POST", f"/v1/runs/{args.run}/cancel")["cancelled"]

    print(f"Cancelling run {args.run} at its next request." if cancelled else f"Run {args.run} is not active.")

    return 0


# Stream the run archive to stdout, optionally including raw responses.
def export(args) -> int:
    sys.stdout.buffer.write(call("GET", f"/v1/runs/{args.run}/export" + ("?raw=1" if args.raw else ""), raw=True))

    return 0


# Hash a file in chunks so large adapters do not need to fit in memory.
def file_sha256(path: Path) -> str:
    digest = sha256()

    with path.open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)

    return digest.hexdigest()


# List staged adapters, optionally requiring their names to match their hashes.
def staged(args) -> int:
    adapters = sorted(path.stem for path in (controller.CONFIG / "adapters").glob("*.gguf")
                      if not args.verify or file_sha256(path) == path.stem)

    print(json.dumps({"adapters": adapters}))

    return 0


# Atomically replace a JSON file with world-readable permissions.
def write_json(path: Path, value) -> None:
    """Replace a file atomically, readable by Ollama's and the controller's users."""
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as pending:
        pending.write(json.dumps(value, indent=1, sort_keys=True) + "\n")

    os.chmod(pending.name, 0o644)

    os.replace(pending.name, path)


# Validate the whole source tree before touching the shared research volume.
def stage(args) -> int:
    """Make the volume hold exactly the recipes in args.source, their adapters and experiments, and runner hooks.

    Each adapter is checked against its recipe's size and SHA-256, its base model's tensors and finite values,
    and gets an identity record next to it. Recipes, experiments and adapters that the source no longer names are
    removed, which rolls an adapter back once Ollama loads the model again.
    """

    # Parse and cross-check recipes and experiments before any file changes.
    source, target, ollama = Path(args.source), controller.CONFIG, Path(args.ollama)
    recipes = {}
    for path in sorted((source / "recipes").glob("*.json")):
        recipe = controller.validate_recipe(controller.parse_json(path.read_bytes(), path.name))
        if recipe["name"] != path.stem:
            raise controller.ResearchError(f"{path.name}: the recipe is named {recipe['name']}")
        recipes[recipe["name"]] = recipe

    experiments = {}
    for path in sorted((source / "experiments").glob("*.json")):
        manifest = controller.validate_experiment(controller.parse_json(path.read_bytes(), path.name))
        if manifest["name"] != path.stem:
            raise controller.ResearchError(f"{path.name}: the experiment is named {manifest['name']}")
        if manifest["recipe"] not in recipes:
            raise controller.ResearchError(f"experiment {manifest['name']} uses recipe {manifest['recipe']}, "
                                           "which is not staged")
        experiments[manifest["name"]] = manifest

    for name in ("recipes", "experiments", "adapters", "runner"):
        (target / name).mkdir(parents=True, exist_ok=True)

    # Check every adapter before the volume changes.
    pending: dict[str, tuple[Path | None, dict]] = {}

    for recipe in recipes.values():
        digest = recipe["model"]["sha256"]
        weights = ollama / "models" / "blobs" / f"sha256-{digest}"
        if not weights.is_file():
            hint = recipe["model"].get("source", "the recipe's model")
            raise controller.ResearchError(
                f"recipe {recipe['name']}: Ollama has no weights sha256:{digest[:12]}…. Add {hint} to models.ini "
                "or choose an INI that contains it with loaf download models --models-file PATH. "
                "Then run loaf download research.")
        base = gguf.read_header(weights)
        for adapter in recipe["adapters"]:
            staged_file = target / "adapters" / f"{adapter['sha256']}.gguf"
            supplied = source / "adapters" / f"{adapter['sha256']}.gguf"
            identity = controller.adapter_record(adapter["sha256"])
            if (not supplied.is_file() and identity and identity.get("model_sha256") == digest
                    and staged_file.is_file() and staged_file.stat().st_size == adapter["size"]
                    and file_sha256(staged_file) == adapter["sha256"]):
                print(f"Keep adapter {adapter['name']} of {recipe['name']}.")
                pending[adapter["sha256"]] = (None, {})
                continue

            candidate = supplied if supplied.is_file() else staged_file
            if not candidate.is_file():
                raise controller.ResearchError(f"adapter {adapter['name']} of {recipe['name']} was not downloaded")

            if candidate.stat().st_size != adapter["size"] or file_sha256(candidate) != adapter["sha256"]:
                raise controller.ResearchError(f"adapter {adapter['name']} does not match its recorded size and sha256")
            header = gguf.read_header(candidate)
            identity = gguf.adapter_identity(base, header)
            gguf.check_finite(candidate, header)
            pending[adapter["sha256"]] = (candidate, {
                "schema": "loaf.research.adapter/1", "sha256": adapter["sha256"], "size": adapter["size"],
                "model_sha256": digest, "recipe": recipe["name"], "name": adapter["name"],
                "license": adapter["license"], "origin": adapter.get("url") or adapter.get("file"),
                "finite": True, "staged": controller.now(), **identity})
            print(f"Checked adapter {adapter['name']} of {recipe['name']}: {identity['pairs']} LoRA tensor pairs of "
                  f"rank {', '.join(map(str, identity['ranks']))} fit the model, every value is finite.")

    # Copy accepted adapters and write their identity records atomically.
    for digest, (candidate, identity) in pending.items():
        destination = target / "adapters" / f"{digest}.gguf"
        if candidate is not None and candidate != destination:
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as copy:
                with candidate.open("rb") as data:
                    shutil.copyfileobj(data, copy, 1 << 20)
            os.chmod(copy.name, 0o644)
            os.replace(copy.name, destination)
        if identity:
            write_json(destination.with_suffix(".json"), identity)

    # Replace staged recipes and experiments, removing ones no longer selected.
    for kind, values in (("recipes", recipes), ("experiments", experiments)):
        for name, value in values.items():
            write_json(target / kind / f"{name}.json", value)
        for path in (target / kind).glob("*.json"):
            if path.stem not in values:
                path.unlink()
                print(f"Removed {kind[:-1]} {path.stem}, which [research] recipes no longer selects.")

    # Adapters not referenced by any staged recipe are removed.
    for path in (target / "adapters").iterdir():
        if path.name.split(".", 1)[0] not in pending:
            path.unlink()

    # Build the per-model hook files that tell Ollama runners which adapters to preload.
    hooks: dict[str, list[str]] = {}
    for recipe in recipes.values():
        names = hooks.setdefault(recipe["model"]["sha256"], [])
        names += [f"{adapter['sha256']}.gguf" for adapter in recipe["adapters"]
                  if f"{adapter['sha256']}.gguf" not in names]

    # Drop hook files for models that are no longer staged.
    for path in (target / "runner").iterdir():
        if path.name not in hooks:
            path.unlink()

    # Write each hook file with permissions the runner users can read.
    for digest, names in hooks.items():
        path = target / "runner" / digest
        path.write_text("".join(f"{name}\n" for name in names))
        path.chmod(0o644)
    print(f"Staged {len(recipes)} recipes and {len(experiments)} experiments. A model's runner loads its adapters "
          "when Ollama loads the model next; a research run reloads an older runner when the model is idle.")

    return 0


# Parse CLI arguments and map each subcommand to its handler.
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="loaf research")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    for name in ("runners", "capabilities", "list"):
        commands.add_parser(name).add_argument("--json", action="store_true")
    command = commands.add_parser("submit")
    command.add_argument("name")
    command.add_argument("--wait", action="store_true")
    command = commands.add_parser("reproduce")
    command.add_argument("run")
    command.add_argument("--wait", action="store_true")
    command = commands.add_parser("show")
    command.add_argument("run")
    command.add_argument("--json", action="store_true")
    commands.add_parser("cancel").add_argument("run")
    command = commands.add_parser("export")
    command.add_argument("run")
    command.add_argument("--raw", action="store_true")
    commands.add_parser("staged").add_argument("--verify", action="store_true")
    command = commands.add_parser("stage")
    command.add_argument("--source", required=True)
    command.add_argument("--ollama", default="/ollama")
    args = parser.parse_args(argv)

    # Keep handlers in one map so every subcommand is reachable.
    handlers = {"health": health, "runners": runners, "capabilities": capabilities, "submit": submit, "reproduce": reproduce, "list": list_runs,
                "show": show, "cancel": cancel, "export": export, "staged": staged, "stage": stage}

    try:
        return handlers[args.command](args)
    except (controller.ResearchError, gguf.GGUFError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


# Run the chosen handler, translating research errors into messages.
if __name__ == "__main__":
    sys.exit(main())
