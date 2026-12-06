"""loaf research controller: plans, runs and records experiments on Ollama's own model runners.

The controller reaches the runners only through the research dispatcher in the Ollama serving container. It
records every run in the research runs volume: the manifest, the recipe, the runner's identity, each raw
response and a compact result. It runs with the standard library only, without access to Docker.

Observation types are kept apart: every run here issues new requests to the runner that also serves ordinary
chats ("new-request"). Replays on another runtime and live observation of ordinary requests are other claims.

API v1 serves loaf's own client. API v2 adds capability discovery and digest-pinned, idempotent submissions for
other clients; both share the runs and their records.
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
import stat
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from account import AccountAuth, Rejected
import otlp

# Container paths and endpoints: staged config, run records, key and dispatcher.
CONFIG = Path(os.environ.get("LOAF_RESEARCH_CONFIG", "/research/config"))
RUNS = Path(os.environ.get("LOAF_RESEARCH_RUNS", "/research/runs"))
KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_KEY_FILE", "/run/secrets/research-key"))
DISPATCHER = os.environ.get("LOAF_RESEARCH_DISPATCHER", "http://research-dispatcher:8085")
API_HOST = "127.0.0.1"
API_PORT = 8090
NAMESPACE = os.environ.get("LOAF_RESEARCH_NAMESPACE", "loaf")
RECIPE_SCHEMA = "loaf.research.recipe/1"
EXPERIMENT_SCHEMA = "loaf.research.experiment/1"
CAPABILITIES_SCHEMA = "loaf.research.capabilities/1"
# The operations of the provider: Ollama's own runners through the research dispatcher. An adapter sweep uses both.
OPERATIONS = {
    "score.logprob/1": "Log-probabilities of candidate tokens before sampling, from the full vocabulary if needed.",
    "serve.lora.scale/1": "Request-scoped scales of the staged LoRA adapters on the runner that serves chats.",
}
SWEEP_OPERATIONS = ("score.logprob/1", "serve.lora.scale/1")

# Whole-request limits are enforced during validation, before a run starts.
LIMITS = {"examples": 256, "arms": 16, "repeats": 100, "adapters_per_recipe": 8, "top_k": 1000,
          "prompt_characters": 8192, "request_bytes": 1024 * 1024, "concurrent_runs": 1}
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._:-]{1,128}")
NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
ARM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
DIGEST = re.compile(r"[0-9a-f]{64}")
RUN_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
ADAPTER_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.gguf")
LIMIT = 1024 * 1024
# A request for more probabilities than the vocabulary has returns the whole vocabulary.
FULL_VOCABULARY = 1 << 30
KEEP_ALIVE = "15m"


# A manifest, recipe or runner state that an experiment must not run with.
class ResearchError(Exception):
    """A manifest, recipe or runner state that an experiment must not run with."""


# A request that contradicts an earlier one or the current runner generation.
class Conflict(ResearchError):
    """A request that contradicts an earlier one or the current runner generation (HTTP 409)."""


# A request for an operation or artifact that this controller does not offer.
class Unsupported(ResearchError):
    """A request for an operation or artifact that this controller does not offer (HTTP 422)."""


# UTC timestamps with seconds precision keep run ordering readable.
def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Reject duplicate JSON keys, which could otherwise hide a conflicting value.
def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


# Parse a bounded JSON object, rejecting arrays, duplicates and oversize input.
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


# Raise a ResearchError with a message suitable for the client.
def require(condition: bool, message: str) -> None:
    if not condition:
        raise ResearchError(message)


# Enforce exact object keys: required present and only known optional keys.
def fields(value: dict, label: str, required: set[str], optional: set[str] = frozenset()) -> None:
    require(isinstance(value, dict), f"{label}: expected an object")
    missing, unknown = required - value.keys(), value.keys() - required - optional
    require(not missing, f"{label}: missing {', '.join(sorted(missing))}")
    require(not unknown, f"{label}: unknown {', '.join(sorted(unknown))}")


# Accept a real number in range and return it as float.
def number(value, label: str, low: float, high: float) -> float:
    require(isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high,
            f"{label}: expected a number from {low} to {high}")

    return float(value)


# Validate a staged recipe's schema, digests, adapters and optional runner pin.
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
    require(isinstance(adapters, list) and 1 <= len(adapters) <= LIMITS["adapters_per_recipe"],
            "recipe: one to eight adapters")

    names = set()
    for index, adapter in enumerate(adapters):
        label = f"recipe adapter {index + 1}"
        fields(adapter, label, {"name", "sha256", "size", "license"}, {"url", "file"})
        require(isinstance(adapter["name"], str) and ARM.fullmatch(adapter["name"]) is not None, f"{label}: invalid name")
        require(adapter["name"] not in names, f"{label}: duplicate name")
        names.add(adapter["name"])
        # A download from an https url, or a file that a settings layer keeps in research/adapters/.
        require(("url" in adapter) != ("file" in adapter), f"{label}: name either a url or a file")
        require("url" not in adapter or isinstance(adapter["url"], str) and adapter["url"].startswith("https://"),
                f"{label}: url must be https")
        require("file" not in adapter or isinstance(adapter["file"], str)
                and ADAPTER_FILE.fullmatch(adapter["file"]) is not None, f"{label}: file must be a .gguf file name")
        require(isinstance(adapter["sha256"], str) and DIGEST.fullmatch(adapter["sha256"]) is not None,
                f"{label}: invalid sha256")
        require(type(adapter["size"]) is int and 0 < adapter["size"] <= 1 << 36, f"{label}: invalid size")
    if "runner" in recipe:
        fields(recipe["runner"], "recipe runner", set(), {"build_info"})
    if "tolerance" in recipe:
        number(recipe["tolerance"], "recipe tolerance", 0, 1)

    return recipe


# Validate an experiment manifest and its examples, arms and limits.
def validate_experiment(manifest: dict) -> dict:
    fields(manifest, "experiment", {"schema", "name", "kind", "recipe", "examples", "arms"},
           {"description", "add_special", "repeats", "temperature", "seed", "top_k", "tolerance", "expected"})
    require(manifest["schema"] == EXPERIMENT_SCHEMA, f"experiment: schema must be {EXPERIMENT_SCHEMA}")
    require(isinstance(manifest["name"], str) and NAME.fullmatch(manifest["name"]) is not None,
            "experiment: invalid name")
    require(manifest["kind"] == "adapter-sweep", "experiment: kind must be adapter-sweep")
    require(isinstance(manifest["recipe"], str) and NAME.fullmatch(manifest["recipe"]) is not None,
            "experiment: invalid recipe name")

    examples = manifest["examples"]
    require(isinstance(examples, list) and 1 <= len(examples) <= 256, "experiment: 1 to 256 examples")
    example_names = set()
    for index, example in enumerate(examples):
        label = f"example {index + 1}"
        fields(example, label, {"prompt", "candidates"}, {"name"})
        name = example.get("name", f"example-{index + 1}")
        require(isinstance(name, str) and bool(name.strip()) and name not in example_names,
                f"{label}: invalid or duplicate name")
        example_names.add(name)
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
    if "expected" in manifest:
        # A conformance fixture: the margins that qualify its operations on a runner build and device.
        expected = manifest["expected"]
        fields(expected, "experiment expected", {"tolerance", "margins"})
        number(expected["tolerance"], "experiment expected tolerance", 0, 1)
        require(isinstance(expected["margins"], dict) and set(expected["margins"]) == example_names,
                "experiment expected: margins must name every example")
        for name, margins in expected["margins"].items():
            require(isinstance(margins, dict) and set(margins) == arm_names,
                    f"experiment expected {name}: name every arm")
            for arm, value in margins.items():
                number(value, f"experiment expected {name} {arm}", -1000, 1000)

    return manifest


# Load and validate a staged recipe, with a recovery hint when it is missing.
def load_recipe(name: str) -> dict:
    path = CONFIG / "recipes" / f"{name}.json"
    try:
        return validate_recipe(parse_json(path.read_bytes(), str(path)))
    except FileNotFoundError as exc:
        raise ResearchError(f"recipe {name} is not staged. Run loaf download research.") from exc


# All runner traffic goes through this narrow, authenticated adapter.
class Dispatcher:
    """The research dispatcher's API, which forwards an allowlist of runner endpoints."""

    # Normalize URL and key once; timeouts are per call.
    def __init__(self, url: str, key: bytes, timeout: float = 600):
        self.url, self.key, self.timeout = url.rstrip("/"), key, timeout

    # Call the dispatcher and turn its errors into research errors.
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

    # Address one runner generation's endpoint.
    def runner(self, runner_id: str, method: str, endpoint: str, body=None):
        return self.call(method, f"/v1/runners/{runner_id}/{endpoint}", body)


# Return the single token by which text continues prompt, or refuse.
def single_token(dispatcher: Dispatcher, runner_id: str, prompt: str, ids: list[int], text: str,
                 add_special: bool) -> int:
    full = dispatcher.runner(runner_id, "POST", "tokenize", {"content": prompt + text, "add_special": add_special})["tokens"]

    require(full[: len(ids)] == ids and len(full) == len(ids) + 1,
            f"candidate {text!r} does not continue the prompt {prompt!r} with exactly one token")

    return full[-1]


# Extract the staged adapter digest from the path a runner reports.
def adapter_digest(path: str) -> str | None:
    match = re.fullmatch(r"/research/config/adapters/([0-9a-f]{64})\.gguf", path)
    return match.group(1) if match else None


# Return staging's identity record without its bulk tensor map.
def adapter_record(digest: str) -> dict | None:
    """The identity that staging recorded for an adapter: model, rank, alpha, tensors and the finiteness check."""
    path = CONFIG / "adapters" / f"{digest}.json"

    try:
        return {key: value for key, value in parse_json(path.read_bytes(), path.name).items() if key != "tensors"}
    except (OSError, ResearchError):
        return None


# Summarize the runner's loaded compute backends for comparison.
def device_name(runner: dict) -> str:
    """The compute backends that the runner loaded, such as cpu-haswell or cuda: results are compared per device."""
    return "+".join(runner.get("backends") or ["unknown"])


# Keep only the candidate tokens' log-probabilities from a response.
def candidate_scores(response: dict, candidates: list[int]) -> dict[int, float]:
    probabilities = response["completion_probabilities"][0]["top_logprobs"]
    found = {item["id"]: item["logprob"] for item in probabilities}

    return {token: found[token] for token in candidates if token in found}


# Holds one run's recipe, dispatcher traffic, cancellation and telemetry spans.
class Experiment:
    """One adapter sweep: every example under every arm, repeated, with explicit adapter scales on each request."""

    # Load the recipe up front; run state stays in this object.
    def __init__(self, run_id: str, manifest: dict, dispatcher: Dispatcher, cancel: threading.Event,
                 directory: Path, log=print, requires: tuple[str, ...] = (), qualified=lambda *_: None,
                 runner_id: str | None = None, *, allow_load: bool = True):
        self.run_id, self.manifest, self.dispatcher, self.cancel = run_id, manifest, dispatcher, cancel
        self.directory, self.log = directory, log
        # Operations that a v2 client requires, and the lookup of the run that qualified one on a build and device.
        self.requires, self.qualified = requires, qualified
        self.runner_id = runner_id
        self.allow_load = allow_load
        self.recipe = load_recipe(manifest["recipe"])
        self.spans: list[dict] = []
        # What the telemetry export needs to describe the run.
        self.context: dict = {}

    # Find or start the runner for the recipe's model and reload it when hooks changed.
    def resolve_runner(self) -> tuple[str, dict, bool]:
        digest = self.recipe["model"]["sha256"]
        models = [item for item in self.dispatcher.call("GET", "/v1/models")["models"] if item["digest"] == digest]
        hint = self.recipe["model"].get("source", "the recipe's model")
        require(bool(models), f"Ollama has no model with weights sha256:{digest[:12]}…. Download {hint} with loaf "
                              "download models first.")
        preferred = self.recipe["model"].get("ollama")
        name = next((item["name"] for item in models if item["name"].split(":")[0] == preferred), models[0]["name"])

        if self.runner_id is None and self.allow_load:
            runner = self.dispatcher.call("POST", "/v1/runners/load", {"model": name, "keep_alive": KEEP_ALIVE})
        else:
            runners = self.dispatcher.call("GET", "/v1/runners")["runners"]
            if self.runner_id is None:
                runner = next((item for item in runners if item["digest"] == digest), None)
                require(runner is not None, "no active runner matches the staged experiment")
            else:
                runner = next((item for item in runners if item["id"] == self.runner_id), None)
                require(runner is not None, f"runner generation {self.runner_id} ended before the experiment started")
            require(runner["digest"] == digest, f"runner generation {self.runner_id} has different model weights")

        needed = {f"/research/config/adapters/{adapter['sha256']}.gguf" for adapter in self.recipe["adapters"]}
        # The runner hook of the model lists every staged adapter of every recipe for these weights.
        hook = CONFIG / "runner" / digest
        staged = {f"/research/config/adapters/{line}" for line in
                  (hook.read_text().split() if hook.is_file() else ()) if not line.startswith("#")} | needed
        reloaded = False

        if set(runner["research_adapters"]) != staged:
            require(self.allow_load, "the active runner needs the operator to load the staged adapters")
            require(self.runner_id is None, "the pinned runner needs a reload to use the staged adapters; "
                    "submit without a runner or select the new generation after reload")
            # The runner started before the last staging, which added or rolled back adapters: Ollama loads it
            # again at its next idle moment.
            self.log(f"{self.run_id}: reloading {name} to load the staged adapters")
            runner = self.dispatcher.call("POST", "/v1/runners/reload", {"model": name, "keep_alive": KEEP_ALIVE})
            reloaded = True
            require(set(runner["research_adapters"]) == staged,
                    "the loaded adapters do not match the staged adapters after a reload. Run loaf download research.")

        return name, runner, reloaded

    # Resolve the runner, measure every example and arm, then write the result.
    def run(self) -> dict:
        manifest, recipe = self.manifest, self.recipe
        started = time.time()
        model, runner, reloaded = self.resolve_runner()
        runner_id = runner["id"]
        props = self.dispatcher.runner(runner_id, "GET", "props")
        loaded = self.dispatcher.runner(runner_id, "GET", "lora-adapters")

        # Ordinary chats must stay on the base model; no global adapter scale may leak.
        require(all(item["scale"] == 0 for item in loaded),
                "a global adapter scale is not 0, so ordinary chats are not on the base model. Restart the serving "
                "profile.")
        digests = [adapter_digest(item["path"]) for item in loaded]
        require(None not in digests, "the runner loaded an adapter that loaf research did not stage")
        names = {adapter["name"] for adapter in recipe["adapters"]}
        for arm in manifest["arms"]:
            unknown = set(arm["adapters"]) - names
            require(not unknown, f"arm {arm['name']}: the recipe has no adapter {', '.join(sorted(unknown))}")

        # Qualification is per runner build and device, not per model alone.
        build, device = props.get("build_info"), device_name(runner)
        for operation in self.requires:
            require(self.qualified(operation, build, device) is not None,
                    f"{operation} is not qualified on runner build {build} and device {device}. Run a conformance "
                    "experiment, such as adapter-margin, on this runner first.")

        environment = {
            "observation": "new-request", "namespace": NAMESPACE, "model": model, "runner": runner,
            "reloaded": reloaded, "build_info": build, "device": device,
            "build_info_expected": recipe.get("runner", {}).get("build_info"),
            "chat_template_sha256": sha256(str(props.get("chat_template", "")).encode()).hexdigest(),
            "model_sha256": recipe["model"]["sha256"],
            "model_ftype": props.get("model_ftype"),
            "n_ctx": props.get("default_generation_settings", {}).get("n_ctx"),
            "batch": {"total_slots": props.get("total_slots"), "parallel": runner.get("parallel")},
            "cache_policy": "recompute: cache_prompt false, and every response must report 0 cached tokens",
            "sampler": {"temperature": manifest.get("temperature", 0), "seed": manifest.get("seed", 1),
                        "top_k": manifest.get("top_k", 20), "n_predict": 1},
            "adapters": [{"id": item["id"], "sha256": digest, "global_scale": item["scale"],
                          "identity": adapter_record(digest)} for item, digest in zip(loaded, digests)],
            "requires": list(self.requires),
        }
        self.write("environment.json", environment)

        # Keep only what the telemetry export needs, not the whole environment.
        self.context = {"model": model, "build_info": props.get("build_info"), "runner": runner_id}
        add_special = manifest.get("add_special", True)
        examples = []

        # Resolve every candidate to exactly one token before measuring.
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

        # Repeats are outermost so each pass sees the same runner state.
        for repeat in range(manifest.get("repeats", 1)):
            for example_index, example in enumerate(examples):
                for arm in manifest["arms"]:
                    if self.cancel.is_set():
                        raise ResearchError("cancelled")
                    sequence += 1
                    observation = self.measure(runner_id, example, arm, digests, repeat, sequence, raw_dir)
                    observation["example"] = example_index
                    observations.append(observation)

        result = self.summarize(examples, observations, environment, started)
        self.write("result.json", result)
        self.context["repeatable"] = result["repeatable"]

        return result

    # Issue one completion with a full adapter vector and record its log-probabilities.
    def measure(self, runner_id: str, example: dict, arm: dict, loaded: list[str], repeat: int, sequence: int,
                raw_dir: Path) -> dict:
        manifest = self.manifest
        by_name = {adapter["name"]: adapter["sha256"] for adapter in self.recipe["adapters"]}
        scales = {by_name[name]: float(scale) for name, scale in arm["adapters"].items()}
        body = {
            "prompt": example["prompt_ids"], "n_predict": 1, "n_probs": manifest.get("top_k", 20),
            "temperature": manifest.get("temperature", 0), "seed": manifest.get("seed", 1),
            "cache_prompt": False, "post_sampling_probs": False,
            # Every loaded adapter by its SHA-256 with an explicit scale: the complete vector of this request.
            "adapters": {digest: scales.get(digest, 0.0) for digest in loaded},
        }

        tokens = [candidate["token"] for candidate in example["candidates"]]
        started = time.time_ns()
        response = self.dispatcher.runner(runner_id, "POST", "completion", body)

        # Search top-k first; fall back to the whole vocabulary when a candidate is missing.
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
            "sequence": sequence, "repeat": repeat, "arm": arm["name"], "route": route, "runner": runner_id,
            "adapter_vector": body["adapters"],
            "logprobs": [scores.get(token) for token in tokens],
            # A missing score stays missing; it never counts as zero.
            "margin": margin, "score_stage": "pre-sampling", "id_slot": response.get("id_slot"),
            "missing_reason": None if margin is not None else
            "a candidate is not in the runner's full-vocabulary probabilities",
            "sampled_token": response.get("tokens", [None])[0] if response.get("tokens") else None,
            "prompt_ms": timings.get("prompt_ms"), "predicted_ms": timings.get("predicted_ms"),
            "prompt_n": timings.get("prompt_n"), "cache_n": timings.get("cache_n"),
        }
        self.spans.append(otlp.arm_span(self.run_id, observation, example, started, ended, body))

        return observation

    # Aggregate per example and arm, compare effects to the baseline and check repeatability.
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

        summaries = [summary for example in per_example for summary in example["arms"].values()]
        spreads = [summary["spread"] for summary in summaries if summary["spread"] is not None]
        first_ms = next((item["prompt_ms"] for item in observations if item["prompt_ms"] is not None), None)
        later = [item["prompt_ms"] for item in observations[1:] if item["prompt_ms"] is not None]

        return {
            "run": self.run_id, "experiment": manifest["name"], "recipe": manifest["recipe"],
            "recipe_version": self.recipe["version"], "observation": "new-request", "baseline": baseline,
            "metric": "logprob-margin", "metric_definition": "log p(candidate 1) - log p(candidate 2), pre-sampling",
            "tolerance": tolerance, "repeatable": not any(summary["unavailable"] for summary in summaries)
            and all(spread <= tolerance for spread in spreads),
            "max_spread": max(spreads) if spreads else None,
            "examples": per_example, "observations": observations,
            "timings": {"first_prompt_ms": first_ms,
                        "later_prompt_ms_mean": sum(later) / len(later) if later else None,
                        "cold_run": environment["reloaded"]},
            "conformance": conformance(manifest, per_example),
            "environment": environment, "duration_s": round(time.time() - started, 3),
        }

    # Write JSON with the manifest's arm order preserved.
    def write(self, name: str, value) -> None:
        # Keep the manifest's arm order: the first arm is the baseline.
        temporary = self.directory.parent / f".{self.directory.name}.{name}.tmp"
        try:
            temporary.write_text(json.dumps(value, indent=1))
            temporary.replace(self.directory / name)
        finally:
            temporary.unlink(missing_ok=True)


# Compare measured arm means with a fixture's expected margins.
def conformance(manifest: dict, examples: list[dict]) -> dict | None:
    """Compare a fixture's arm means with its expected margins; a missing mean fails it."""
    expected = manifest.get("expected")
    if expected is None:
        return None

    deviations = []
    for example in examples:
        for arm, value in expected["margins"][example["name"]].items():
            summary = example["arms"][arm]
            mean = summary["mean"]
            deviations.append(float("inf") if mean is None or summary["unavailable"] else abs(mean - value))

    worst = max(deviations)

    return {"operations": list(SWEEP_OPERATIONS), "tolerance": expected["tolerance"],
            "max_deviation": worst if worst != float("inf") else None, "passed": worst <= expected["tolerance"]}


# Compare a reproduction's arm means with its original within tolerance.
def compare(original: dict, repeated: dict) -> dict:
    """Compare the per-example arm means of a reproduction with the original run within its tolerance."""
    tolerance = original["tolerance"]
    drifts = []
    complete = len(original["examples"]) == len(repeated["examples"])

    for first, second in zip(original["examples"], repeated["examples"]):
        if first["name"] != second["name"] or first["candidates"] != second["candidates"] or first["arms"].keys() != second["arms"].keys():
            complete = False
            continue
        for name, summary in first["arms"].items():
            replay = second["arms"][name]
            a, b = summary["mean"], replay["mean"]
            if a is None or b is None or summary["unavailable"] or replay["unavailable"]:
                complete = False
            else:
                drifts.append(abs(a - b))

    same_runner = (original["environment"]["build_info"] == repeated["environment"]["build_info"])

    return {"original": original["run"], "tolerance": tolerance, "max_drift": max(drifts) if drifts else None,
            "reproduced": complete and bool(drifts) and max(drifts) <= tolerance, "same_build": same_runner}


# All run state lives in SQLite beside the run directories.
# The actions that a resource grant can allow, as in the ownership contract of docs/research.md.
GRANT_ACTIONS = ("use", "submit", "modify", "share", "release")


class Store:
    """Run states in SQLite next to the run directories, keyed by namespace and run ID."""

    # Create the tables once; one connection is shared under a lock.
    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.db = sqlite3.connect(root / "runs.sqlite", check_same_thread=False, isolation_level=None)
        self.db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, namespace TEXT, experiment TEXT, "
                        "state TEXT, created TEXT, finished TEXT, error TEXT, reproduces TEXT, owner TEXT)")
        if "owner" not in {row[1] for row in self.db.execute("PRAGMA table_info(runs)")}:
            self.db.execute("ALTER TABLE runs ADD COLUMN owner TEXT")
        self.db.row_factory = sqlite3.Row
        # A v2 retry with the same key returns the run of the first request instead of starting another.
        self.db.execute("CREATE TABLE IF NOT EXISTS submissions (key TEXT PRIMARY KEY, request TEXT, run TEXT)")
        # The conformance runs that qualified an operation on a runner build and device.
        self.db.execute("CREATE TABLE IF NOT EXISTS qualifications (operation TEXT, build TEXT, device TEXT, "
                        "run TEXT, PRIMARY KEY (operation, build, device))")
        self.db.execute("DELETE FROM qualifications WHERE run IN (SELECT id FROM runs WHERE owner IS NOT NULL)")
        # Reserved for group sharing, which stays off: no request reads or writes this table yet, so every account
        # run stays private to its owner. A grant names a Rauthy group by its ID, never by its name, so that renaming
        # a group cannot pass access on.
        self.db.execute("CREATE TABLE IF NOT EXISTS run_grants (run TEXT NOT NULL REFERENCES runs (id), "
                        "group_id TEXT NOT NULL CHECK (length(group_id) BETWEEN 1 AND 64), "
                        f"action TEXT NOT NULL CHECK (action IN ({', '.join(map(repr, GRANT_ACTIONS))})), "
                        "PRIMARY KEY (run, group_id, action))")

    # Serialize all queries; SQLite connections are not thread-safe by default.
    def execute(self, sql: str, *values):
        with self.lock:
            return self.db.execute(sql, values).fetchall()

    # Insert a queued run and, for v2, its idempotency record atomically.
    def add(self, run_id: str, experiment: str, reproduces: str | None,
            idempotency: tuple[str, str] | None = None, owner: str | None = None) -> None:
        with self.lock:
            self.db.execute("BEGIN")
            try:
                self.db.execute("INSERT INTO runs VALUES (?, ?, ?, 'queued', ?, NULL, NULL, ?, ?)",
                                (run_id, NAMESPACE, experiment, now(), reproduces, owner))
                if idempotency is not None:
                    self.db.execute("INSERT INTO submissions VALUES (?, ?, ?)", (*idempotency, run_id))
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

    # Record a terminal state and its error.
    def finish(self, run_id: str, state: str, error: str | None = None) -> None:
        self.execute("UPDATE runs SET state = ?, finished = ?, error = ? WHERE id = ?", state, now(), error, run_id)

    # Move a run to running without touching terminal fields.
    def set_state(self, run_id: str, state: str) -> None:
        self.execute("UPDATE runs SET state = ? WHERE id = ?", state, run_id)

    # Startup reconciliation: no run survives a controller restart.
    def interrupted(self) -> int:
        """A controller that stopped while runs were active leaves them incomplete."""
        rows = self.execute("SELECT id FROM runs WHERE state IN ('queued', 'running')")

        for (run_id,) in rows:
            self.finish(run_id, "incomplete", "the controller stopped during the run")

        return len(rows)

    # Return every run record in creation order.
    def runs(self, owner: str | None = None) -> list[dict]:
        return [dict(row) for row in self.execute("SELECT * FROM runs WHERE (? IS NULL OR owner = ?) ORDER BY id",
                                                  owner, owner)]

    # Return one run record or None.
    def run(self, run_id: str, owner: str | None = None) -> dict | None:
        rows = self.execute("SELECT * FROM runs WHERE id = ? AND (? IS NULL OR owner = ?)", run_id, owner, owner)
        return dict(rows[0]) if rows else None

    # Record that a conformance run qualified operations on a build and device.
    def qualify(self, operations, build: str, device: str, run_id: str) -> None:
        for operation in operations:
            self.execute("INSERT OR REPLACE INTO qualifications SELECT ?, ?, ?, id FROM runs "
                         "WHERE id = ? AND owner IS NULL", operation, build, device, run_id)

    # Find a qualifying run for one operation, build and device.
    def qualified(self, operation: str, build: str | None, device: str) -> str | None:
        rows = self.execute("SELECT run FROM qualifications WHERE operation = ? AND build = ? AND device = ?",
                            operation, build, device)

        return rows[0][0] if rows else None

    # List all qualification records for the capabilities document.
    def qualifications(self) -> list[dict]:
        names = ("operation", "build", "device", "run")

        return [dict(zip(names, row)) for row in self.execute("SELECT * FROM qualifications ORDER BY operation")]

    # Look up an idempotency key's previous request and run.
    def submission(self, key: str) -> tuple[str, str] | None:
        rows = self.execute("SELECT request, run FROM submissions WHERE key = ?", key)

        return tuple(rows[0]) if rows else None


# Start one worker thread per run and keep their cancellation events.
class Jobs:

    # Share the store, dispatcher and optional exporter across workers.
    def __init__(self, store: Store, dispatcher: Dispatcher, exporter: otlp.Exporter | None):
        self.store, self.dispatcher, self.exporter = store, dispatcher, exporter
        self.cancels: dict[str, threading.Event] = {}
        self.threads: dict[str, threading.Thread] = {}
        self.lock = threading.Lock()

    # Validate and enqueue a v1 manifest.
    def submit(self, manifest: dict, reproduces: str | None = None, requires: tuple[str, ...] = ()) -> str:
        validate_experiment(manifest)

        with self.lock:
            return self.enqueue(manifest, reproduces, requires)

    # Resolve a v2 request, honoring idempotency under the submission lock.
    def submit_staged(self, body: dict, key: str | None, owner: str | None = None,
                      still_authorized: Callable[[], bool] | None = None) -> tuple[str, bool]:
        fingerprint = sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        if owner is not None and key is not None:
            # Operator keys cannot contain '/', keeping old retry records operator-only.
            key = f"{owner}/{key}"

        with self.lock:
            if key is not None:
                previous = self.store.submission(key)
                if previous is not None:
                    if previous[0] != fingerprint:
                        raise Conflict("the Idempotency-Key was used for another request")
                    return previous[1], True
            if owner is not None and (len(self.threads) >= 8 or any(
                    self.store.run(run_id, owner) is not None for run_id in self.threads)):
                raise Conflict("research queue is busy or this account already has an active run")
            manifest, requires = submission(body, self.dispatcher)
            idempotency = (key, fingerprint) if key is not None else None
            return self.enqueue(manifest, None, requires, body.get("runner"), idempotency,
                                owner=owner, still_authorized=still_authorized), False

    # Persist manifest and run row, then start the worker; caller holds the lock.
    def enqueue(self, manifest: dict, reproduces: str | None, requires: tuple[str, ...],
                runner_id: str | None = None, idempotency: tuple[str, str] | None = None, *,
                owner: str | None = None, still_authorized: Callable[[], bool] | None = None) -> str:
        """Persist and start a run while the caller holds the submission lock."""

        load_recipe(manifest["recipe"])
        run_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        directory = RUNS / run_id
        directory.mkdir()
        (directory / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))

        self.store.add(run_id, manifest["name"], reproduces, idempotency, owner)
        cancel = threading.Event()
        thread = threading.Thread(target=self.work, args=(run_id, manifest, cancel, reproduces, requires, runner_id),
                                  kwargs={"owner": owner, "still_authorized": still_authorized},
                                  daemon=True)
        self.cancels[run_id], self.threads[run_id] = cancel, thread
        thread.start()

        return run_id

    # Run one experiment under the global runner lock, then export telemetry.
    def work(self, run_id: str, manifest: dict, cancel: threading.Event, reproduces: str | None,
             requires: tuple[str, ...] = (), runner_id: str | None = None, *,
             owner: str | None = None, still_authorized: Callable[[], bool] | None = None) -> None:
        directory = RUNS / run_id
        experiment = None

        try:
            # Runs share the runner with ordinary chats; one at a time keeps their measurements apart.
            with RUN_LOCK:
                require(not cancel.is_set(), "cancelled")
                if still_authorized is not None:
                    require(still_authorized(), "research authorization expired before the run started")
                self.store.set_state(run_id, "running")
                experiment = Experiment(run_id, manifest, self.dispatcher, cancel, directory, log=log,
                                        requires=requires, qualified=self.store.qualified, runner_id=runner_id,
                                        allow_load=owner is None)
                (directory / "recipe.json").write_text(json.dumps(experiment.recipe, indent=1, sort_keys=True))
                result = experiment.run()
                if owner is None and result["conformance"] and result["conformance"]["passed"]:
                    environment = result["environment"]
                    self.store.qualify(result["conformance"]["operations"], environment["build_info"],
                                       environment["device"], run_id)

            # A reproduction compares against the original after measurement.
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

        # Always export what was measured and release the thread's bookkeeping.
        finally:
            try:
                if self.exporter is not None and experiment is not None and owner is None:
                    self.exporter.export_run(run_id, manifest, self.store.run(run_id), experiment.spans, directory,
                                             experiment.context)
            finally:
                with self.lock:
                    self.cancels.pop(run_id, None)
                    self.threads.pop(run_id, None)

    # Signal cancellation at the next request boundary.
    def cancel(self, run_id: str) -> bool:
        with self.lock:
            event = self.cancels.get(run_id)

        if event is not None:
            event.set()

        return event is not None

    # Cancel and join workers for a bounded shutdown.
    def stop(self, timeout: float = 20) -> None:
        with self.lock:
            events, threads = list(self.cancels.values()), list(self.threads.values())

        for event in events:
            event.set()

        deadline = time.monotonic() + timeout
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))


RUN_LOCK = threading.Lock()


# Prefix controller log lines on stderr, which Compose collects.
def log(message: str) -> None:
    print(f"research-controller: {message}", file=sys.stderr, flush=True)


# Return staged manifests by name with the digests v2 clients pin.
def staged_experiments() -> dict[str, tuple[dict, str]]:
    """The staged experiment manifests by name, with the SHA-256 of each staged file, which v2 clients pin."""
    found = {}

    for path in sorted((CONFIG / "experiments").glob("*.json")):
        data = path.read_bytes()
        try:
            found[path.stem] = (validate_experiment(parse_json(data, path.name)), sha256(data).hexdigest())
        except ResearchError as exc:
            log(f"ignoring staged experiment {path.name}: {exc}")

    return found


# Build capabilities from live runners and stored qualifications.
def capabilities(dispatcher: Dispatcher, store: Store) -> dict:
    """What this controller offers: operations, formats, limits, runners, staged experiments and qualifications.

    An operation counts as qualified on a runner build and device only after a conformance experiment, one with
    expected margins, matched them there.
    """
    qualifications = store.qualifications()
    runners = []

    for runner in dispatcher.call("GET", "/v1/runners")["runners"]:
        build, device = dispatcher.runner(runner["id"], "GET", "props").get("build_info"), device_name(runner)
        runners.append({
            "generation": runner["id"], "model_sha256": runner["digest"], "build": build, "device": device,
            "slots": runner["parallel"], "context": runner["context"],
            "adapters": [adapter_digest(path) for path in runner["research_adapters"]],
            "qualified": sorted(item["operation"] for item in qualifications
                                if (item["build"], item["device"]) == (build, device)),
        })

    return {
        "schema": CAPABILITIES_SCHEMA, "api": ["v1", "v2"], "manifest_schemas": [RECIPE_SCHEMA, EXPERIMENT_SCHEMA],
        "providers": [{
            "name": "ollama-runner", "observation": "new-request",
            "operations": [{"name": name, "description": text,
                            "qualified_on": [{key: item[key] for key in ("build", "device", "run")}
                                             for item in qualifications if item["operation"] == name]}
                           for name, text in OPERATIONS.items()],
            "experiment_kinds": {"adapter-sweep": list(SWEEP_OPERATIONS)},
            "formats": {"model": ["gguf"], "adapter": ["gguf-lora"]},
            # Runs take turns; each request is alone in its slot and recomputes its prompt.
            "batch": {"concurrent_runs": 1, "requests": "sequential", "slots": "shared with ordinary chats"},
            "limits": LIMITS, "runners": runners,
        }],
        "experiments": [{"name": name, "recipe": manifest["recipe"], "manifest_digest": f"sha256:{digest}",
                         "conformance": "expected" in manifest}
                        for name, (manifest, digest) in staged_experiments().items()],
    }


# Turn a v2 body into a manifest and required operations, checking the generation.
def submission(body: dict, dispatcher: Dispatcher) -> tuple[dict, tuple[str, ...]]:
    """Resolve a v2 run request to a staged manifest and the operations its client requires."""
    fields(body, "request", {"manifest_digest"}, {"requires", "runner"})
    digest = body["manifest_digest"]
    require(isinstance(digest, str) and digest.startswith("sha256:") and DIGEST.fullmatch(digest[7:]) is not None,
            "manifest_digest: expected sha256: and 64 lowercase hexadecimal digits")
    requires = body.get("requires", [])
    require(isinstance(requires, list) and all(isinstance(item, str) for item in requires) and len(requires) <= 16,
            "requires: expected a list of operation names")

    unknown = sorted(set(requires) - set(OPERATIONS))
    if unknown:
        raise Unsupported(f"this controller does not offer {', '.join(unknown)}; see GET /v2/capabilities")

    manifest = next((manifest for manifest, staged in staged_experiments().values() if f"sha256:{staged}" == digest),
                    None)
    if manifest is None:
        raise Unsupported(f"no staged experiment has the manifest digest {digest}")

    if "runner" in body:
        # A precondition on the runner generation that the client inspected.
        require(isinstance(body["runner"], str), "runner: expected a generation string")
        current = {item["id"] for item in dispatcher.call("GET", "/v1/runners")["runners"]}
        if body["runner"] not in current:
            raise Conflict(f"runner generation {body['runner']} ended; read GET /v2/capabilities again")

    return manifest, tuple(dict.fromkeys(requires))


# Account reads and downloads use the files produced by the controller for that run.
def account_artifact(path: Path) -> bool:
    if path.parent.is_symlink():
        return False
    try:
        entry = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return False
    return stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1


# Archive a run directory in memory; raw responses are opt-in for operators.
def export_tar(run_id: str, raw: bool, *, account: bool = False) -> bytes:
    directory = RUNS / run_id
    buffer = io.BytesIO()

    if account:
        files = [directory / name for name in ("manifest.json", "recipe.json", "environment.json", "result.json")]
        files = [path for path in files if account_artifact(path)]
    else:
        files = [path for path in sorted(directory.rglob("*"))
                 if path.is_file() and (raw or path.relative_to(directory).parts[0] != "raw")]
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in files:
            relative = path.relative_to(directory)
            archive.add(path, arcname=f"{run_id}/{relative}")

    return buffer.getvalue()


# Authenticated HTTP API shared by the v1 client and v2 clients.
class Handler(BaseHTTPRequestHandler):
    server_version = "loaf-research-controller/1"
    key = b""
    jobs: Jobs
    store: Store
    account_auth: AccountAuth | None = None

    # Route BaseHTTPRequestHandler logs through the controller logger.
    def log_message(self, format, *args):  # noqa: A002
        log(format % args)

    # Send JSON or raw bytes with an explicit length and content type.
    def reply(self, status: HTTPStatus, payload=None, *, raw: bytes | None = None,
              content_type: str = "application/json") -> None:
        data = raw if raw is not None else json.dumps(payload).encode()

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # Constant-time bearer check against the key read at startup.
    def authorized(self) -> bool:
        return bool(self.key) and hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                                      b"Bearer " + self.key)

    def request_body(self) -> dict:
        lengths = self.headers.get_all("Content-Length", [])
        require(len(lengths) == 1 and re.fullmatch(r"[0-9]{1,7}", lengths[0]) is not None,
                "request: Content-Length is required")
        length = int(lengths[0])
        require(0 < length <= LIMIT, "request: invalid body size")
        return parse_json(self.rfile.read(length), "request")

    # Route one request and map research errors to HTTP status codes.
    def handle_method(self, method: str) -> None:
        path, _, query = self.path.partition("?")
        path = path.rstrip("/")

        if path == "/health":
            return self.reply(HTTPStatus.OK, {"status": "ok"})
        try:
            owner = None
            auth = self.account_auth
            authorization = self.headers.get("Authorization", "")
            if auth is not None:
                owner = auth.owner(authorization)
            elif not self.authorized():
                return self.reply(HTTPStatus.UNAUTHORIZED, {"error": "missing or wrong research key"})

            parts = path.split("/")
            api = ("v2",) if auth is not None else ("v1", "v2")
            if method == "GET" and len(parts) == 3 and parts[1] in api and parts[2] == "runs":
                return self.reply(HTTPStatus.OK, {"runs": self.store.runs(owner)})
            if method == "POST" and path == "/v1/runs" and auth is None:
                body = self.request_body()
                reproduces = body.get("reproduces")
                if reproduces is not None:
                    require(isinstance(reproduces, str) and RUN_ID.fullmatch(reproduces) is not None
                            and (RUNS / reproduces / "result.json").is_file(), "reproduces: unknown completed run")
                    manifest = parse_json((RUNS / reproduces / "manifest.json").read_bytes(), "manifest")
                else:
                    manifest = body.get("manifest")
                    require(isinstance(manifest, dict), "request: expected a manifest object")
                return self.reply(HTTPStatus.ACCEPTED, {"id": self.jobs.submit(manifest, reproduces)})
            if method == "GET" and path == "/v1/runners" and auth is None:
                return self.reply(HTTPStatus.OK, self.jobs.dispatcher.call("GET", "/v1/runners"))
            if method == "GET" and path == "/v2/capabilities" and auth is None:
                return self.reply(HTTPStatus.OK, capabilities(self.jobs.dispatcher, self.store))
            if method == "GET" and path == "/v2/experiments":
                return self.reply(HTTPStatus.OK, {"experiments": [
                    {"name": name, "manifest_digest": f"sha256:{digest}"}
                    for name, (_, digest) in staged_experiments().items()
                ]})
            if method == "POST" and path == "/v2/runs":
                body = self.request_body()
                if auth is not None:
                    fields(body, "request", {"manifest_digest"})
                key = self.headers.get("Idempotency-Key")
                require(key is None or IDEMPOTENCY_KEY.fullmatch(key) is not None,
                        "Idempotency-Key: 1 to 128 letters, digits and . _ : -")
                def still_authorized() -> bool:
                    try:
                        return auth.owner(authorization) == owner
                    except Rejected:
                        return False

                run_id, replayed = self.jobs.submit_staged(body, key, owner,
                                                           still_authorized if auth is not None else None)
                return self.reply(HTTPStatus.ACCEPTED, {"id": run_id, "status_url": f"/v2/runs/{run_id}",
                                                        "replayed": replayed})
            if len(parts) >= 4 and parts[1] in api and parts[2] == "runs" and RUN_ID.fullmatch(parts[3]):
                run_id = parts[3]
                record = self.store.run(run_id, owner)
                if record is None:
                    return self.reply(HTTPStatus.NOT_FOUND, {"error": "unknown run"})
                if method == "GET" and len(parts) == 4:
                    result = RUNS / run_id / "result.json"
                    reproduction = RUNS / run_id / "reproduction.json"
                    if auth is not None:
                        return self.reply(HTTPStatus.OK, {**record,
                            "result": json.loads(result.read_text()) if account_artifact(result) else None,
                            "reproduction": None})
                    return self.reply(HTTPStatus.OK, {
                        **record, "result": json.loads(result.read_text()) if result.is_file() else None,
                        "reproduction": json.loads(reproduction.read_text()) if reproduction.is_file() else None})
                if method == "POST" and parts[4:] == ["cancel"]:
                    return self.reply(HTTPStatus.OK, {"cancelled": self.jobs.cancel(run_id)})
                if method == "GET" and parts[4:] == ["export"]:
                    raw = "raw=1" in query
                    if raw and auth is not None:
                        return self.reply(HTTPStatus.FORBIDDEN, {"error": "raw export requires operator access"})
                    return self.reply(HTTPStatus.OK, raw=export_tar(run_id, raw, account=auth is not None),
                                      content_type="application/gzip")
            return self.reply(HTTPStatus.NOT_FOUND, {"error": f"no route {method} {path}"})
        except Rejected as exc:
            self.reply(exc.status, {"error": str(exc)})
        except Conflict as exc:
            self.reply(HTTPStatus.CONFLICT, {"error": str(exc)})
        except Unsupported as exc:
            self.reply(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
        except ResearchError as exc:
            self.reply(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    # Handle reads: runs, runners, capabilities, results and exports.
    def do_GET(self):  # noqa: N802
        self.handle_method("GET")

    # Handle run submission and cancellation.
    def do_POST(self):  # noqa: N802
        self.handle_method("POST")


class AccountHandler(Handler):
    timeout = 15

    def log_request(self, code="-", size="-"):
        # Account credentials belong in Authorization, but even accidental query parameters stay out of logs.
        log(f"account API: {self.command} {code}")


# Read the key, reconcile interrupted runs, and serve until SIGTERM.
def main() -> int:
    key = KEY_FILE.read_bytes().strip()
    if len(key) < 16:
        log("the research key is missing or shorter than 16 bytes")
        return 2

    RUNS.mkdir(parents=True, exist_ok=True)
    store = Store(RUNS)

    # A restarted controller cannot resume work, so active runs become incomplete.
    if count := store.interrupted():
        log(f"marked {count} interrupted runs incomplete")

    # Telemetry is optional; the run record stays the source of truth.
    exporter = otlp.Exporter.from_environment(NAMESPACE)
    Handler.key, Handler.store = key, store
    Handler.jobs = Jobs(store, Dispatcher(DISPATCHER, key), exporter)
    server = ThreadingHTTPServer((API_HOST, API_PORT), Handler)
    server.daemon_threads = True
    accounts = None
    if issuer := os.environ.get("LOAF_RESEARCH_ACCOUNT_ISSUER"):
        AccountHandler.account_auth = AccountAuth(issuer, "/run/loaf-login/ca.crt")
        accounts = ThreadingHTTPServer(("0.0.0.0", 8091), AccountHandler)
        threading.Thread(target=accounts.serve_forever, daemon=True).start()

    # Cancel at the next request boundary and record runs before shutdown.
    def stop(*_):
        # Cancel at the next request boundary and record the runs, then end the server.
        log("stopping: cancelling active runs")
        if accounts is not None:
            accounts.shutdown()
        Handler.jobs.stop()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    log(f"listening on {API_HOST}:{API_PORT}; dispatcher {DISPATCHER}"
        + (f"; OTLP export to {exporter.endpoint}" if exporter else ""))

    server.serve_forever()

    return 0


# Exit with the server status.
if __name__ == "__main__":
    sys.exit(main())
