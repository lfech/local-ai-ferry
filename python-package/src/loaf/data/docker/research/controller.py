"""loaf research controller: plans, runs and records experiments on Ollama's own model runners.

The controller reaches the runners only through the research dispatcher in the Ollama serving container. It
records every run in the research runs volume: the manifest, the recipe, the runner's identity, each raw
response and a compact result. It runs with the standard library only, without access to Docker.

Observation types are kept apart: every run here issues new requests to the runner that also serves ordinary
chats ("new-request"). Replays on another runtime and live observation of ordinary requests are other claims.
"""

from __future__ import annotations

from datetime import datetime, timezone
import gzip
from hashlib import sha256
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request

import otlp

CONFIG = Path(os.environ.get("LOAF_RESEARCH_CONFIG", "/research/config"))
RUNS = Path(os.environ.get("LOAF_RESEARCH_RUNS", "/research/runs"))
KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_KEY_FILE", "/run/secrets/research-key"))
DISPATCHER = os.environ.get("LOAF_RESEARCH_DISPATCHER", "http://research-dispatcher:8085")
API_HOST = os.environ.get("LOAF_RESEARCH_API_HOST", "127.0.0.1")
API_PORT = 8090
NAMESPACE = os.environ.get("LOAF_RESEARCH_NAMESPACE", "loaf")
RECIPE_SCHEMA = "loaf.research.recipe/1"
EXPERIMENT_SCHEMA = "loaf.research.experiment/1"
NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
ARM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
DIGEST = re.compile(r"[0-9a-f]{64}")
RUN_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
LIMIT = 1024 * 1024
# A request for more probabilities than the vocabulary has returns the whole vocabulary.
FULL_VOCABULARY = 1 << 30
KEEP_ALIVE = "15m"


class ResearchError(Exception):
    """A manifest, recipe or runner state that an experiment must not run with."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def parse_json(data: bytes, label: str) -> dict:
    if len(data) > LIMIT:
        raise ResearchError(f"{label} exceeds 1 MiB")
    try:
        value = json.loads(data, object_pairs_hook=unique_object)
    except ValueError as exc:
        raise ResearchError(f"{label}: {exc}") from exc
    if not isinstance(value, dict):
        raise ResearchError(f"{label}: expected a JSON object")
    return value


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ResearchError(message)


def fields(value: dict, label: str, required: set[str], optional: set[str] = frozenset()) -> None:
    require(isinstance(value, dict), f"{label}: expected an object")
    missing, unknown = required - value.keys(), value.keys() - required - optional
    require(not missing, f"{label}: missing {', '.join(sorted(missing))}")
    require(not unknown, f"{label}: unknown {', '.join(sorted(unknown))}")


def number(value, label: str, low: float, high: float) -> float:
    require(isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high,
            f"{label}: expected a number from {low} to {high}")
    return float(value)


def validate_recipe(recipe: dict) -> dict:
    fields(recipe, "recipe", {"schema", "name", "version", "model", "adapters"},
           {"description", "runner", "tolerance"})
    require(recipe["schema"] == RECIPE_SCHEMA, f"recipe: schema must be {RECIPE_SCHEMA}")
    require(isinstance(recipe["name"], str) and NAME.fullmatch(recipe["name"]) is not None, "recipe: invalid name")
    require(type(recipe["version"]) is int and recipe["version"] > 0, "recipe: version must be a positive integer")
    model = recipe["model"]
    fields(model, "recipe model", {"sha256", "license"}, {"ollama", "source"})
    require(isinstance(model["sha256"], str) and DIGEST.fullmatch(model["sha256"]) is not None,
            "recipe model: sha256 must be 64 lowercase hexadecimal digits")
    adapters = recipe["adapters"]
    require(isinstance(adapters, list) and 1 <= len(adapters) <= 8, "recipe: one to eight adapters")
    names = set()
    for index, adapter in enumerate(adapters):
        label = f"recipe adapter {index + 1}"
        fields(adapter, label, {"name", "url", "sha256", "size", "license"})
        require(isinstance(adapter["name"], str) and ARM.fullmatch(adapter["name"]) is not None, f"{label}: invalid name")
        require(adapter["name"] not in names, f"{label}: duplicate name")
        names.add(adapter["name"])
        require(isinstance(adapter["url"], str) and adapter["url"].startswith("https://"), f"{label}: url must be https")
        require(isinstance(adapter["sha256"], str) and DIGEST.fullmatch(adapter["sha256"]) is not None,
                f"{label}: invalid sha256")
        require(type(adapter["size"]) is int and 0 < adapter["size"] <= 1 << 36, f"{label}: invalid size")
    if "runner" in recipe:
        fields(recipe["runner"], "recipe runner", set(), {"build_info"})
    if "tolerance" in recipe:
        number(recipe["tolerance"], "recipe tolerance", 0, 1)
    return recipe


def validate_experiment(manifest: dict) -> dict:
    fields(manifest, "experiment", {"schema", "name", "kind", "recipe", "examples", "arms"},
           {"description", "add_special", "repeats", "temperature", "seed", "top_k", "tolerance"})
    require(manifest["schema"] == EXPERIMENT_SCHEMA, f"experiment: schema must be {EXPERIMENT_SCHEMA}")
    require(isinstance(manifest["name"], str) and NAME.fullmatch(manifest["name"]) is not None,
            "experiment: invalid name")
    require(manifest["kind"] == "adapter-sweep", "experiment: kind must be adapter-sweep")
    require(isinstance(manifest["recipe"], str) and NAME.fullmatch(manifest["recipe"]) is not None,
            "experiment: invalid recipe name")
    examples = manifest["examples"]
    require(isinstance(examples, list) and 1 <= len(examples) <= 256, "experiment: 1 to 256 examples")
    for index, example in enumerate(examples):
        label = f"example {index + 1}"
        fields(example, label, {"prompt", "candidates"}, {"name"})
        require(isinstance(example["prompt"], str) and 0 < len(example["prompt"]) <= 8192,
                f"{label}: prompt must be 1 to 8192 characters")
        candidates = example["candidates"]
        require(isinstance(candidates, list) and len(candidates) == 2
                and all(isinstance(item, str) and item for item in candidates) and candidates[0] != candidates[1],
                f"{label}: candidates must be two different nonempty texts")
    arms = manifest["arms"]
    require(isinstance(arms, list) and 2 <= len(arms) <= 16, "experiment: 2 to 16 arms; the first is the baseline")
    arm_names = set()
    for index, arm in enumerate(arms):
        label = f"arm {index + 1}"
        fields(arm, label, {"name", "adapters"})
        require(isinstance(arm["name"], str) and ARM.fullmatch(arm["name"]) is not None and arm["name"] not in arm_names,
                f"{label}: invalid or duplicate name")
        arm_names.add(arm["name"])
        require(isinstance(arm["adapters"], dict), f"{label}: adapters must map adapter names to scales")
        for name, scale in arm["adapters"].items():
            number(scale, f"{label} adapter {name}", -8, 8)
    require(type(manifest.get("repeats", 1)) is int and 1 <= manifest.get("repeats", 1) <= 100,
            "experiment: repeats from 1 to 100")
    require(type(manifest.get("top_k", 20)) is int and 1 <= manifest.get("top_k", 20) <= 1000,
            "experiment: top_k from 1 to 1000")
    require(type(manifest.get("seed", 1)) is int, "experiment: seed must be an integer")
    number(manifest.get("temperature", 0), "experiment temperature", 0, 2)
    number(manifest.get("tolerance", 1e-4), "experiment tolerance", 0, 1)
    require(isinstance(manifest.get("add_special", True), bool), "experiment: add_special must be true or false")
    return manifest


def load_recipe(name: str) -> dict:
    path = CONFIG / "recipes" / f"{name}.json"
    try:
        return validate_recipe(parse_json(path.read_bytes(), str(path)))
    except FileNotFoundError as exc:
        raise ResearchError(f"recipe {name} is not staged. Run loaf download research.") from exc


class Dispatcher:
    """The research dispatcher's API, which forwards an allowlist of runner endpoints."""

    def __init__(self, url: str, key: bytes, timeout: float = 600):
        self.url, self.key, self.timeout = url.rstrip("/"), key, timeout

    def call(self, method: str, path: str, body=None):
        request = urllib.request.Request(
            self.url + path, data=None if body is None else json.dumps(body).encode(), method=method,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key.decode()})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            if exc.code == HTTPStatus.GONE:
                raise ResearchError("the runner stopped or restarted during the run; its lifetime ended") from exc
            raise ResearchError(f"dispatcher {method} {path}: HTTP {exc.code} {detail}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ResearchError(f"the research dispatcher does not answer at {self.url}: {exc}") from exc
        return json.loads(raw) if raw[:1] in (b"{", b"[") else raw.decode("utf-8", "replace")

    def runner(self, runner_id: str, method: str, endpoint: str, body=None):
        return self.call(method, f"/v1/runners/{runner_id}/{endpoint}", body)


def single_token(dispatcher: Dispatcher, runner_id: str, prompt: str, ids: list[int], text: str,
                 add_special: bool) -> int:
    full = dispatcher.runner(runner_id, "POST", "tokenize", {"content": prompt + text, "add_special": add_special})["tokens"]
    require(full[: len(ids)] == ids and len(full) == len(ids) + 1,
            f"candidate {text!r} does not continue the prompt {prompt!r} with exactly one token")
    return full[-1]


def candidate_scores(response: dict, candidates: list[int]) -> dict[int, float]:
    probabilities = response["completion_probabilities"][0]["top_logprobs"]
    found = {item["id"]: item["logprob"] for item in probabilities}
    return {token: found[token] for token in candidates if token in found}


class Experiment:
    """One adapter sweep: every example under every arm, repeated, with explicit adapter scales on each request."""

    def __init__(self, run_id: str, manifest: dict, dispatcher: Dispatcher, cancel: threading.Event,
                 directory: Path, log=print):
        self.run_id, self.manifest, self.dispatcher, self.cancel = run_id, manifest, dispatcher, cancel
        self.directory, self.log = directory, log
        self.recipe = load_recipe(manifest["recipe"])
        self.spans: list[dict] = []
        # What the telemetry export needs to describe the run.
        self.context: dict = {}

    def resolve_runner(self) -> tuple[str, dict, bool]:
        digest = self.recipe["model"]["sha256"]
        models = [item for item in self.dispatcher.call("GET", "/v1/models")["models"] if item["digest"] == digest]
        hint = self.recipe["model"].get("source", "the recipe's model")
        require(bool(models), f"Ollama has no model with weights sha256:{digest[:12]}…. Download {hint} with loaf "
                              "download models first.")
        preferred = self.recipe["model"].get("ollama")
        name = next((item["name"] for item in models if item["name"].split(":")[0] == preferred), models[0]["name"])
        runner = self.dispatcher.call("POST", "/v1/runners/load", {"model": name, "keep_alive": KEEP_ALIVE})
        expected = {f"/research/config/adapters/{adapter['sha256']}.gguf" for adapter in self.recipe["adapters"]}
        reloaded = False
        if not expected <= set(runner["research_adapters"]):
            # The runner started before the adapters were staged: Ollama loads it again at its next idle moment.
            self.log(f"{self.run_id}: reloading {name} to load the staged adapters")
            runner = self.dispatcher.call("POST", "/v1/runners/reload", {"model": name, "keep_alive": KEEP_ALIVE})
            reloaded = True
            require(expected <= set(runner["research_adapters"]),
                    "the runner lacks the staged adapters after a reload. Run loaf download research.")
        return name, runner, reloaded

    def run(self) -> dict:
        manifest, recipe = self.manifest, self.recipe
        started = time.time()
        model, runner, reloaded = self.resolve_runner()
        runner_id = runner["id"]
        props = self.dispatcher.runner(runner_id, "GET", "props")
        loaded = self.dispatcher.runner(runner_id, "GET", "lora-adapters")
        require(all(item["scale"] == 0 for item in loaded),
                "a global adapter scale is not 0, so ordinary chats are not on the base model. Restart the serving "
                "profile.")
        by_path = {item["path"]: item["id"] for item in loaded}
        adapter_ids = {adapter["name"]: by_path[f"/research/config/adapters/{adapter['sha256']}.gguf"]
                       for adapter in recipe["adapters"]}
        for arm in manifest["arms"]:
            unknown = set(arm["adapters"]) - set(adapter_ids)
            require(not unknown, f"arm {arm['name']}: the recipe has no adapter {', '.join(sorted(unknown))}")
        expected_build = recipe.get("runner", {}).get("build_info")
        environment = {
            "observation": "new-request", "namespace": NAMESPACE, "model": model, "runner": runner,
            "reloaded": reloaded, "build_info": props.get("build_info"),
            "build_info_expected": expected_build,
            "chat_template_sha256": sha256(str(props.get("chat_template", "")).encode()).hexdigest(),
            "model_ftype": props.get("model_ftype"), "total_slots": props.get("total_slots"),
            "n_ctx": props.get("default_generation_settings", {}).get("n_ctx"),
            "adapters": [{"id": item["id"], "path": item["path"], "global_scale": item["scale"]} for item in loaded],
            "adapter_ids": adapter_ids,
        }
        self.write("environment.json", environment)
        self.context = {"model": model, "build_info": props.get("build_info"), "runner": runner_id}
        add_special = manifest.get("add_special", True)
        examples = []
        for index, example in enumerate(manifest["examples"]):
            ids = self.dispatcher.runner(runner_id, "POST", "tokenize",
                                         {"content": example["prompt"], "add_special": add_special})["tokens"]
            tokens = [single_token(self.dispatcher, runner_id, example["prompt"], ids, text, add_special)
                      for text in example["candidates"]]
            examples.append({"name": example.get("name", f"example-{index + 1}"), "prompt_ids": ids,
                             "candidates": [{"text": text, "token": token}
                                            for text, token in zip(example["candidates"], tokens)]})
        observations = []
        raw_dir = self.directory / "raw"
        raw_dir.mkdir(exist_ok=True)
        sequence = 0
        for repeat in range(manifest.get("repeats", 1)):
            for example_index, example in enumerate(examples):
                for arm in manifest["arms"]:
                    if self.cancel.is_set():
                        raise ResearchError("cancelled")
                    sequence += 1
                    observation = self.measure(runner_id, example, arm, adapter_ids, repeat, sequence, raw_dir)
                    observation["example"] = example_index
                    observations.append(observation)
        result = self.summarize(examples, observations, environment, started)
        self.write("result.json", result)
        self.context["repeatable"] = result["repeatable"]
        return result

    def measure(self, runner_id: str, example: dict, arm: dict, adapter_ids: dict, repeat: int, sequence: int,
                raw_dir: Path) -> dict:
        manifest = self.manifest
        loaded = self.dispatcher.runner(runner_id, "GET", "lora-adapters")
        scales = {adapter_ids[name]: float(scale) for name, scale in arm["adapters"].items()}
        body = {
            "prompt": example["prompt_ids"], "n_predict": 1, "n_probs": manifest.get("top_k", 20),
            "temperature": manifest.get("temperature", 0), "seed": manifest.get("seed", 1),
            "cache_prompt": False, "post_sampling_probs": False,
            # Every loaded adapter with an explicit scale: llama-server reads a missing one as its global scale.
            "lora": [{"id": item["id"], "scale": scales.get(item["id"], 0.0)} for item in loaded],
        }
        tokens = [candidate["token"] for candidate in example["candidates"]]
        started = time.time_ns()
        response = self.dispatcher.runner(runner_id, "POST", "completion", body)
        route = "top-k"
        scores = candidate_scores(response, tokens)
        if len(scores) < len(tokens):
            route = "full-vocabulary"
            response = self.dispatcher.runner(runner_id, "POST", "completion", {**body, "n_probs": FULL_VOCABULARY})
            scores = candidate_scores(response, tokens)
        ended = time.time_ns()
        timings = response.get("timings", {})
        require(timings.get("cache_n", 0) == 0, "the runner reused a cached prompt despite cache_prompt false")
        raw = response
        if route == "full-vocabulary":
            # The whole vocabulary is megabytes per request: keep the top-k entries and the candidates.
            entries = response["completion_probabilities"][0]["top_logprobs"]
            kept = entries[: body["n_probs"]] + [item for item in entries[body["n_probs"]:] if item["id"] in tokens]
            raw = {**response, "completion_probabilities": [{**response["completion_probabilities"][0],
                                                             "top_logprobs": kept, "vocabulary_size": len(entries)}]}
        with gzip.open(raw_dir / f"arm-{sequence:05d}.json.gz", "wt") as output:
            json.dump({"request": {**body, "prompt": "<prompt_ids>"}, "route": route, "response": raw}, output)
        margin = scores[tokens[0]] - scores[tokens[1]] if len(scores) == len(tokens) else None
        observation = {
            "sequence": sequence, "repeat": repeat, "arm": arm["name"], "route": route,
            "logprobs": [scores.get(token) for token in tokens],
            # A missing score stays missing; it never counts as zero.
            "margin": margin, "score_stage": "pre-sampling", "id_slot": response.get("id_slot"),
            "sampled_token": response.get("tokens", [None])[0] if response.get("tokens") else None,
            "prompt_ms": timings.get("prompt_ms"), "predicted_ms": timings.get("predicted_ms"),
            "prompt_n": timings.get("prompt_n"), "cache_n": timings.get("cache_n"),
        }
        self.spans.append(otlp.arm_span(self.run_id, observation, example, started, ended, body))
        return observation

    def summarize(self, examples: list[dict], observations: list[dict], environment: dict, started: float) -> dict:
        manifest = self.manifest
        tolerance = manifest.get("tolerance", self.recipe.get("tolerance", 1e-4))
        baseline = manifest["arms"][0]["name"]
        per_example = []
        for index, example in enumerate(examples):
            arms = {}
            for arm in manifest["arms"]:
                values = [item["margin"] for item in observations
                          if item["example"] == index and item["arm"] == arm["name"]]
                measured = [value for value in values if value is not None]
                arms[arm["name"]] = {
                    "margins": values, "unavailable": len(values) - len(measured),
                    "mean": sum(measured) / len(measured) if measured else None,
                    "spread": max(measured) - min(measured) if measured else None,
                }
            base = arms[baseline]["mean"]
            for name, summary in arms.items():
                summary["effect"] = (summary["mean"] - base
                                     if summary["mean"] is not None and base is not None and name != baseline else None)
            per_example.append({"name": example["name"], "prompt_ids": example["prompt_ids"],
                                "candidates": example["candidates"], "arms": arms})
        spreads = [summary["spread"] for example in per_example for summary in example["arms"].values()
                   if summary["spread"] is not None]
        first_ms = next((item["prompt_ms"] for item in observations if item["prompt_ms"] is not None), None)
        later = [item["prompt_ms"] for item in observations[1:] if item["prompt_ms"] is not None]
        return {
            "run": self.run_id, "experiment": manifest["name"], "recipe": manifest["recipe"],
            "recipe_version": self.recipe["version"], "observation": "new-request", "baseline": baseline,
            "metric": "logprob-margin", "metric_definition": "log p(candidate 1) - log p(candidate 2), pre-sampling",
            "tolerance": tolerance, "repeatable": all(spread <= tolerance for spread in spreads),
            "max_spread": max(spreads) if spreads else None,
            "examples": per_example, "observations": observations,
            "timings": {"first_prompt_ms": first_ms,
                        "later_prompt_ms_mean": sum(later) / len(later) if later else None,
                        "cold_run": environment["reloaded"]},
            "environment": environment, "duration_s": round(time.time() - started, 3),
        }

    def write(self, name: str, value) -> None:
        # Keep the manifest's arm order: the first arm is the baseline.
        (self.directory / name).write_text(json.dumps(value, indent=1))


def compare(original: dict, repeated: dict) -> dict:
    """Compare the per-example arm means of a reproduction with the original run within its tolerance."""
    tolerance = original["tolerance"]
    drifts = []
    for first, second in zip(original["examples"], repeated["examples"]):
        for name, summary in first["arms"].items():
            a, b = summary["mean"], second["arms"].get(name, {}).get("mean")
            if a is not None and b is not None:
                drifts.append(abs(a - b))
    same_runner = (original["environment"]["build_info"] == repeated["environment"]["build_info"])
    return {"original": original["run"], "tolerance": tolerance, "max_drift": max(drifts) if drifts else None,
            "reproduced": bool(drifts) and max(drifts) <= tolerance, "same_build": same_runner}


class Store:
    """Run states in SQLite next to the run directories, keyed by namespace and run ID."""

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.db = sqlite3.connect(root / "runs.sqlite", check_same_thread=False, isolation_level=None)
        self.db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, namespace TEXT, experiment TEXT, "
                        "state TEXT, created TEXT, finished TEXT, error TEXT, reproduces TEXT)")

    def execute(self, sql: str, *values):
        with self.lock:
            return self.db.execute(sql, values).fetchall()

    def add(self, run_id: str, experiment: str, reproduces: str | None) -> None:
        self.execute("INSERT INTO runs VALUES (?, ?, ?, 'queued', ?, NULL, NULL, ?)",
                     run_id, NAMESPACE, experiment, now(), reproduces)

    def finish(self, run_id: str, state: str, error: str | None = None) -> None:
        self.execute("UPDATE runs SET state = ?, finished = ?, error = ? WHERE id = ?", state, now(), error, run_id)

    def set_state(self, run_id: str, state: str) -> None:
        self.execute("UPDATE runs SET state = ? WHERE id = ?", state, run_id)

    def interrupted(self) -> int:
        """A controller that stopped while runs were active leaves them incomplete."""
        rows = self.execute("SELECT id FROM runs WHERE state IN ('queued', 'running')")
        for (run_id,) in rows:
            self.finish(run_id, "incomplete", "the controller stopped during the run")
        return len(rows)

    def runs(self) -> list[dict]:
        names = ("id", "namespace", "experiment", "state", "created", "finished", "error", "reproduces")
        return [dict(zip(names, row)) for row in self.execute("SELECT * FROM runs ORDER BY id")]

    def run(self, run_id: str) -> dict | None:
        return next((item for item in self.runs() if item["id"] == run_id), None)


class Jobs:
    def __init__(self, store: Store, dispatcher: Dispatcher, exporter: otlp.Exporter | None):
        self.store, self.dispatcher, self.exporter = store, dispatcher, exporter
        self.cancels: dict[str, threading.Event] = {}
        self.threads: dict[str, threading.Thread] = {}
        self.lock = threading.Lock()

    def submit(self, manifest: dict, reproduces: str | None = None) -> str:
        validate_experiment(manifest)
        load_recipe(manifest["recipe"])
        run_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        directory = RUNS / run_id
        directory.mkdir()
        (directory / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))
        self.store.add(run_id, manifest["name"], reproduces)
        cancel = threading.Event()
        thread = threading.Thread(target=self.work, args=(run_id, manifest, cancel, reproduces), daemon=True)
        with self.lock:
            self.cancels[run_id], self.threads[run_id] = cancel, thread
        thread.start()
        return run_id

    def work(self, run_id: str, manifest: dict, cancel: threading.Event, reproduces: str | None) -> None:
        directory = RUNS / run_id
        experiment = None
        try:
            # Runs share the runner with ordinary chats; one at a time keeps their measurements apart.
            with RUN_LOCK:
                self.store.set_state(run_id, "running")
                experiment = Experiment(run_id, manifest, self.dispatcher, cancel, directory, log=log)
                (directory / "recipe.json").write_text(json.dumps(experiment.recipe, indent=1, sort_keys=True))
                result = experiment.run()
            if reproduces:
                original = json.loads((RUNS / reproduces / "result.json").read_text())
                comparison = compare(original, result)
                (directory / "reproduction.json").write_text(json.dumps(comparison, indent=1))
            self.store.finish(run_id, "completed")
            log(f"{run_id}: completed")
        except ResearchError as exc:
            state = "cancelled" if cancel.is_set() else "failed"
            self.store.finish(run_id, state, str(exc))
            log(f"{run_id}: {state}: {exc}")
        except Exception as exc:  # noqa: BLE001 - a failed run must be recorded, not lost with its thread
            self.store.finish(run_id, "failed", f"{type(exc).__name__}: {exc}")
            log(f"{run_id}: failed: {type(exc).__name__}: {exc}")
        finally:
            if self.exporter is not None and experiment is not None:
                self.exporter.export_run(run_id, manifest, self.store.run(run_id), experiment.spans, directory,
                                         experiment.context)
            with self.lock:
                self.cancels.pop(run_id, None)
                self.threads.pop(run_id, None)

    def cancel(self, run_id: str) -> bool:
        with self.lock:
            event = self.cancels.get(run_id)
        if event is not None:
            event.set()
        return event is not None

    def stop(self, timeout: float = 20) -> None:
        with self.lock:
            events, threads = list(self.cancels.values()), list(self.threads.values())
        for event in events:
            event.set()
        deadline = time.monotonic() + timeout
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))


RUN_LOCK = threading.Lock()


def log(message: str) -> None:
    print(f"research-controller: {message}", file=sys.stderr, flush=True)


def export_tar(run_id: str, raw: bool) -> bytes:
    directory = RUNS / run_id
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(directory.rglob("*")):
            relative = path.relative_to(directory)
            if path.is_file() and (raw or relative.parts[0] != "raw"):
                archive.add(path, arcname=f"{run_id}/{relative}")
    return buffer.getvalue()


class Handler(BaseHTTPRequestHandler):
    server_version = "loaf-research-controller/1"
    key = b""
    jobs: Jobs
    store: Store

    def log_message(self, format, *args):  # noqa: A002
        log(format % args)

    def reply(self, status: HTTPStatus, payload=None, *, raw: bytes | None = None,
              content_type: str = "application/json") -> None:
        data = raw if raw is not None else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self) -> bool:
        return bool(self.key) and hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                                      b"Bearer " + self.key)

    def handle_method(self, method: str) -> None:
        path, _, query = self.path.partition("?")
        path = path.rstrip("/")
        if path == "/health":
            return self.reply(HTTPStatus.OK, {"status": "ok"})
        if not self.authorized():
            return self.reply(HTTPStatus.UNAUTHORIZED, {"error": "missing or wrong research key"})
        try:
            parts = path.split("/")
            if method == "GET" and path == "/v1/runs":
                return self.reply(HTTPStatus.OK, {"runs": self.store.runs()})
            if method == "POST" and path == "/v1/runs":
                body = parse_json(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), LIMIT + 1)),
                                  "request")
                reproduces = body.get("reproduces")
                if reproduces is not None:
                    require(isinstance(reproduces, str) and RUN_ID.fullmatch(reproduces) is not None
                            and (RUNS / reproduces / "result.json").is_file(), "reproduces: unknown completed run")
                    manifest = parse_json((RUNS / reproduces / "manifest.json").read_bytes(), "manifest")
                else:
                    manifest = body.get("manifest")
                    require(isinstance(manifest, dict), "request: expected a manifest object")
                return self.reply(HTTPStatus.ACCEPTED, {"id": self.jobs.submit(manifest, reproduces)})
            if method == "GET" and path == "/v1/runners":
                return self.reply(HTTPStatus.OK, self.jobs.dispatcher.call("GET", "/v1/runners"))
            if len(parts) >= 4 and parts[:3] == ["", "v1", "runs"] and RUN_ID.fullmatch(parts[3]):
                run_id = parts[3]
                record = self.store.run(run_id)
                require(record is not None, f"no run {run_id}")
                if method == "GET" and len(parts) == 4:
                    result = RUNS / run_id / "result.json"
                    reproduction = RUNS / run_id / "reproduction.json"
                    return self.reply(HTTPStatus.OK, {
                        **record, "result": json.loads(result.read_text()) if result.is_file() else None,
                        "reproduction": json.loads(reproduction.read_text()) if reproduction.is_file() else None})
                if method == "POST" and parts[4:] == ["cancel"]:
                    return self.reply(HTTPStatus.OK, {"cancelled": self.jobs.cancel(run_id)})
                if method == "GET" and parts[4:] == ["export"]:
                    return self.reply(HTTPStatus.OK, raw=export_tar(run_id, "raw=1" in query),
                                      content_type="application/gzip")
            return self.reply(HTTPStatus.NOT_FOUND, {"error": f"no route {method} {path}"})
        except ResearchError as exc:
            self.reply(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_GET(self):  # noqa: N802
        self.handle_method("GET")

    def do_POST(self):  # noqa: N802
        self.handle_method("POST")


def main() -> int:
    key = KEY_FILE.read_bytes().strip()
    if len(key) < 16:
        log("the research key is missing or shorter than 16 bytes")
        return 2
    RUNS.mkdir(parents=True, exist_ok=True)
    store = Store(RUNS)
    if count := store.interrupted():
        log(f"marked {count} interrupted runs incomplete")
    exporter = otlp.Exporter.from_environment(NAMESPACE)
    Handler.key, Handler.store = key, store
    Handler.jobs = Jobs(store, Dispatcher(DISPATCHER, key), exporter)
    server = ThreadingHTTPServer((API_HOST, API_PORT), Handler)
    server.daemon_threads = True

    def stop(*_):
        # Cancel at the next request boundary and record the runs, then end the server.
        log("stopping: cancelling active runs")
        Handler.jobs.stop()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    log(f"listening on {API_HOST}:{API_PORT}; dispatcher {DISPATCHER}"
        + (f"; OTLP export to {exporter.endpoint}" if exporter else ""))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
