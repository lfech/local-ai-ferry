"""loaf research client: the commands that loaf runs in the research controller's image.

In the running controller (docker compose exec): health, runners, submit, list, show, cancel, export and
reproduce. In a disposable, network-less container: staged and stage, which put recipes, adapters, experiment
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

API = "http://127.0.0.1:8090"
TERMINAL = ("completed", "failed", "cancelled", "incomplete")


def key() -> bytes:
    return controller.KEY_FILE.read_bytes().strip()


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


def health(_args) -> int:
    try:
        with urllib.request.urlopen(API + "/health", timeout=4) as response:
            return 0 if response.status == 200 else 1
    except (urllib.error.URLError, OSError):
        return 1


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
        print(f"{item['id']}  sha256:{(item['digest'] or '?')[:12]}  slots {item['parallel']}  "
              f"context {item['context']}  research adapters {adapters}")
    return 0


def summary(record: dict) -> str:
    lines = [f"Run {record['id']}  {record['experiment']}  {record['state']}"
             + (f"  reproduces {record['reproduces']}" if record.get("reproduces") else "")]
    if record.get("error"):
        lines.append(f"  Error: {record['error']}")
    result = record.get("result")
    if result:
        environment = result["environment"]
        lines.append(f"  Model {environment['model']}  runner {environment['runner']['id']}  "
                     f"build {environment['build_info']}" + ("  (runner reloaded)" if environment["reloaded"] else ""))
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
    reproduction = record.get("reproduction")
    if reproduction:
        drift = reproduction["max_drift"]
        lines.append(f"  Reproduces {reproduction['original']}: {'yes' if reproduction['reproduced'] else 'no'}"
                     f" (max drift {drift if drift is None else f'{drift:.2e}'}, tolerance {reproduction['tolerance']}"
                     + ("" if reproduction["same_build"] else ", different runner build") + ")")
    return "\n".join(lines)


def wait(run_id: str) -> int:
    while True:
        record = call("GET", f"/v1/runs/{run_id}")
        if record["state"] in TERMINAL:
            print(summary(record))
            return 0 if record["state"] == "completed" and (
                not record.get("reproduction") or record["reproduction"]["reproduced"]) else 1
        time.sleep(1)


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


def reproduce(args) -> int:
    run_id = call("POST", "/v1/runs", {"reproduces": args.run})["id"]
    print(f"Submitted run {run_id}, which reproduces {args.run}.", flush=True)
    return wait(run_id) if args.wait else 0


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


def show(args) -> int:
    record = call("GET", f"/v1/runs/{args.run}")
    print(json.dumps(record, indent=1) if args.json else summary(record))
    return 0


def cancel(args) -> int:
    cancelled = call("POST", f"/v1/runs/{args.run}/cancel")["cancelled"]
    print(f"Cancelling run {args.run} at its next request." if cancelled else f"Run {args.run} is not active.")
    return 0


def export(args) -> int:
    sys.stdout.buffer.write(call("GET", f"/v1/runs/{args.run}/export" + ("?raw=1" if args.raw else ""), raw=True))
    return 0


def file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def staged(_args) -> int:
    adapters = sorted(path.stem for path in (controller.CONFIG / "adapters").glob("*.gguf"))
    print(json.dumps({"adapters": adapters}))
    return 0


def stage(args) -> int:
    """Stage recipes, adapters and manifests from args.source, and write the runner hooks of every recipe."""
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
        experiments[manifest["name"]] = manifest
    for name in ("recipes", "experiments", "adapters", "runner"):
        (target / name).mkdir(parents=True, exist_ok=True)
    for recipe in recipes.values():
        digest = recipe["model"]["sha256"]
        weights = ollama / "models" / "blobs" / f"sha256-{digest}"
        if not weights.is_file():
            hint = recipe["model"].get("source", "the recipe's model")
            raise controller.ResearchError(
                f"recipe {recipe['name']}: Ollama has no weights sha256:{digest[:12]}…. Download {hint} with "
                "loaf download models, then stage again.")
        base = gguf.read_header(weights)
        for adapter in recipe["adapters"]:
            destination = target / "adapters" / f"{adapter['sha256']}.gguf"
            if destination.is_file() and destination.stat().st_size == adapter["size"]:
                print(f"Keep adapter {adapter['name']} of {recipe['name']}.")
                continue
            downloaded = source / "adapters" / f"{adapter['sha256']}.gguf"
            if not downloaded.is_file():
                raise controller.ResearchError(f"adapter {adapter['name']} of {recipe['name']} was not downloaded")
            if downloaded.stat().st_size != adapter["size"] or file_sha256(downloaded) != adapter["sha256"]:
                raise controller.ResearchError(f"adapter {adapter['name']} does not match its recorded size and sha256")
            pairs = gguf.check_adapter(base, gguf.read_header(downloaded))
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
                with downloaded.open("rb") as data:
                    shutil.copyfileobj(data, pending, 1 << 20)
            os.chmod(pending.name, 0o644)
            os.replace(pending.name, destination)
            print(f"Staged adapter {adapter['name']} of {recipe['name']}: {pairs} LoRA tensor pairs fit the model.")
    for kind, values in (("recipes", recipes), ("experiments", experiments)):
        for name, value in values.items():
            path = target / kind / f"{name}.json"
            path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
            path.chmod(0o644)
    staged_recipes = {path.stem: controller.validate_recipe(controller.parse_json(path.read_bytes(), path.name))
                      for path in (target / "recipes").glob("*.json")}
    for name, manifest in experiments.items():
        if manifest["recipe"] not in staged_recipes:
            raise controller.ResearchError(f"experiment {name} uses recipe {manifest['recipe']}, which is not staged")
    hooks: dict[str, list[str]] = {}
    for recipe in staged_recipes.values():
        names = hooks.setdefault(recipe["model"]["sha256"], [])
        names += [f"{adapter['sha256']}.gguf" for adapter in recipe["adapters"]
                  if f"{adapter['sha256']}.gguf" not in names]
    for path in (target / "runner").iterdir():
        if path.name not in hooks:
            path.unlink()
    for digest, names in hooks.items():
        path = target / "runner" / digest
        path.write_text("".join(f"{name}\n" for name in names))
        path.chmod(0o644)
    print(f"Staged {len(recipes)} recipes and {len(experiments)} experiments. A model's runner loads its adapters "
          "when Ollama loads the model next; a research run reloads an older runner when the model is idle.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="loaf research")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    for name in ("runners", "list"):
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
    commands.add_parser("staged")
    command = commands.add_parser("stage")
    command.add_argument("--source", required=True)
    command.add_argument("--ollama", default="/ollama")
    args = parser.parse_args(argv)
    handlers = {"health": health, "runners": runners, "submit": submit, "reproduce": reproduce, "list": list_runs,
                "show": show, "cancel": cancel, "export": export, "staged": staged, "stage": stage}
    try:
        return handlers[args.command](args)
    except (controller.ResearchError, gguf.GGUFError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
