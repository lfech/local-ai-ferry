"""Luntu, loaf's research UI: the JSON API of docs/proposals/llm-research/luntu.md section 8.4 and the static frontend.

Luntu has no route out and no Docker socket (RUI-5). It reads the research models and datasets, writes run folders and
uploads below /runs (`ui/` of the training volume) and its ledger below /state, and hands typed jobs to the runner.
Every request except the health check must carry the gate's signed account header (RUI-2).
"""

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from . import autobatch, datasets, files, jobs, metrics, models, privileges, recipes, signing
from .store import ACTIVE, Store, new_id

LOG = logging.getLogger("luntu.app")
PORT = 7860
HEALTH_PATH = "/loaf/health"
MAX_UPLOAD = 1 << 30
NAME_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,80}")
CHECKPOINT = re.compile(r"checkpoint-(\d+)")
RUN_CHECKPOINT = re.compile(r"/runs/luntu/([a-z0-9._-]+)/([a-z0-9]+)/([a-z0-9]+)/(checkpoint-\d+)")
DONE_STATUSES = ("succeeded", "failed", "cancelled")
# What the plan shows for a raw source until the run imports it.
IMPORTED = "dimportedcopy"
LOG_CHUNK = 1 << 18
TAIL_BYTES = 1 << 16


@dataclass
class Settings:
    state: str = "/state"
    runs: str = "/runs"
    models: str = "/models"
    datasets: str = "/datasets"
    data: str = "/data"
    web: str = "/opt/luntu/web"
    signing_key_file: str = "/run/secrets/research-ui-signing"
    runner_url: str = "http://luntu-runner:8090"
    runner_key_file: str = "/run/secrets/luntu-runner-key"
    online: bool = False
    poll_seconds: float = 2.0

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        return cls(state=env.get("LOAF_LUNTU_STATE", "/state"), runs=env.get("LOAF_LUNTU_RUNS", "/runs"),
                   models=env.get("LOAF_LUNTU_MODELS", "/models"), datasets=env.get("LOAF_LUNTU_DATASETS", "/datasets"),
                   data=env.get("LOAF_LUNTU_DATA", "/data"),
                   web=env.get("LOAF_LUNTU_WEB", "/opt/luntu/web"),
                   signing_key_file=env.get("LOAF_LUNTU_SIGNING_KEY_FILE", "/run/secrets/research-ui-signing"),
                   runner_url=env.get("LOAF_LUNTU_RUNNER", "http://luntu-runner:8090"),
                   runner_key_file=env.get("LOAF_LUNTU_RUNNER_KEY_FILE", "/run/secrets/luntu-runner-key"),
                   online=env.get("LOAF_RESEARCH_UI_ONLINE") == "true")


class RunnerUnavailable(Exception):
    pass


class Runner:
    """The HTTP client of the runner; every call carries the bearer key."""

    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.session = ClientSession(headers={"Authorization": f"Bearer {key}"}, timeout=ClientTimeout(total=30))

    async def call(self, method: str, path: str, body=None, timeout: float | None = None):
        try:
            async with self.session.request(method, self.url + path, json=body, **(
                    {"timeout": ClientTimeout(total=timeout)} if timeout else {})) as response:
                try:
                    return response.status, await response.json()
                except ValueError:
                    return response.status, {"error": f"the runner answered {response.status}"}
        except (ClientError, asyncio.TimeoutError, OSError) as exc:
            raise RunnerUnavailable(f"the runner is not reachable: {type(exc).__name__}") from exc

    async def close(self):
        await self.session.close()


LUNTU_KEY = web.AppKey("luntu")


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


@dataclass
class Luntu:
    settings: Settings
    store: Store
    runner: Runner
    signing_key: bytes
    detection: dict = field(default_factory=dict)
    detecting: dict = field(default_factory=dict)
    source_cache: dict = field(default_factory=dict)
    # Runs whose POST /jobs is in flight: the runner does not know them yet, and the monitor must not call that a loss.
    submitting: set = field(default_factory=set)

    # --- Paths ---
    def run_folder(self, account: str, project: str, run: str) -> Path:
        return Path(self.settings.runs) / "luntu" / account / project / run

    def dataset_folder(self, account: str, identifier: str) -> Path:
        return Path(self.settings.datasets) / "accounts" / account / identifier

    # --- Models ---
    def model_list(self) -> list[dict]:
        root = Path(self.settings.models)
        found = [models.describe(folder, root) for folder in models.model_folders(root)]
        for entry in found:
            known = self.detection.get("types", {}).get(entry["path"])
            if known and known["error"]:
                entry.update(readable=False, error=known["error"])
            elif known:
                entry["model_type"] = known["model_type"]
        return found

    def fingerprint(self) -> str:
        root = Path(self.settings.models)
        folders = [models.fingerprint(folder) for folder in models.model_folders(root)]
        return hashlib.sha256(json.dumps(folders).encode()).hexdigest()

    def start_detection(self):
        """Ask the runner, once per change of the model folders, for MS-SWIFT's model types; the answer arrives later."""
        fingerprint = self.fingerprint()
        if self.detection.get("fingerprint") == fingerprint or fingerprint in self.detecting:
            return self.detecting.get(fingerprint)

        async def fetch():
            try:
                status, answer = await self.runner.call("GET", f"/models?fingerprint={fingerprint}", timeout=600)
                if status == 200:
                    self.detection = {"fingerprint": fingerprint, "types": answer}
            except RunnerUnavailable as exc:
                LOG.info("model types unavailable: %s", exc)
            finally:
                self.detecting.pop(fingerprint, None)
        self.detecting[fingerprint] = asyncio.ensure_future(fetch())
        return self.detecting[fingerprint]

    async def model_types(self) -> dict:
        task = self.start_detection()
        if task:
            await asyncio.wait({task}, timeout=120)
        return self.detection.get("types", {})

    def checkpoints(self, account: str, run: dict | None = None) -> list[dict]:
        found = []
        for item in ([run] if run else self.store.runs(account)):
            if item["type"] == "download" or not item["project"]:
                continue
            folder = self.run_folder(account, item["project"], item["id"])
            for path in sorted(folder.glob("checkpoint-*")) + sorted(folder.glob("*/checkpoint-*")):
                match = CHECKPOINT.fullmatch(path.name)
                # A worker writes this folder: follow no link out of it.
                if not (match and path.is_dir() and not path.is_symlink() and path.resolve().is_relative_to(folder.resolve())):
                    continue
                entry = {"path": f"/runs/{path.relative_to(self.settings.runs).as_posix()}", "run_id": item["id"],
                         "step": int(match.group(1)), "train_loss": None, "eval": {}}
                try:
                    entry.update(metrics.checkpoint_summary(files.read_text(path / "trainer_state.json")))
                except (OSError, ValueError):
                    pass
                found.append(entry)
        return sorted(found, key=lambda entry: (entry["run_id"], entry["step"]))

    # --- Datasets ---
    def sources(self) -> dict[str, dict]:
        """The read-only datasets: id -> {name, source, local, path, importable}.

        `samples` and `hub` of the datasets volume are what the workers can mount; files below /data are the owner's raw
        sources, which a run can only use after Luntu imported a copy into the account's own folder."""
        found = {}
        for label, base, worker_root, importable in (
                ("samples", Path(self.settings.datasets) / "samples", "/datasets/samples", False),
                ("downloads", Path(self.settings.datasets) / "hub", "/datasets/hub", False),
                ("data", Path(self.settings.data), None, True)):
            if not base.is_dir():
                continue
            for root, folders, files in os.walk(base):
                depth = len(Path(root).relative_to(base).parts)
                folders[:] = sorted(f for f in folders if not f.startswith(".") and not Path(root, f).is_symlink() and depth < 3)
                for name in sorted(files):
                    path = Path(root, name)
                    relative = path.relative_to(base).as_posix()
                    if (name.endswith(".jsonl") and not name.startswith(".") and ":" not in relative
                            and path.is_file() and not path.is_symlink()):
                        found[f"{label}:{relative.replace('/', ':')}"] = {
                            "name": relative, "source": label, "local": path, "importable": importable,
                            "path": f"{worker_root}/{relative}" if worker_root else None}
        return found

    def source_check(self, path: Path) -> dict:
        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
        cached = self.source_cache.get(path)
        if not cached or cached[0] != stamp:
            cached = self.source_cache[path] = (stamp, datasets.validate_file(path))
        return cached[1]

    def dataset_item(self, account: str, dataset: dict) -> dict:
        missing = not (self.dataset_folder(account, dataset["id"]) / datasets.DATA_FILE).is_file()
        valid = bool(dataset["valid"])
        return {"id": dataset["id"], "name": dataset["name"], "project": dataset["project"], "rows": dataset["rows"],
                "format": dataset["format"], "readonly": False, "source": dataset["origin"], "valid": valid,
                "errors": dataset["errors"], "missing": missing,
                "status": "missing" if missing else "ok" if valid else "invalid"}

    def source_item(self, identifier: str, source: dict, *, check: bool = True) -> dict:
        """A read-only dataset as the API lists it; the raw sources of /data are checked only when asked for."""
        item = {"id": identifier, "name": source["name"], "project": None, "rows": None, "format": None,
                "readonly": True, "importable": source["importable"], "source": source["source"], "valid": True,
                "errors": [], "missing": False, "status": "ok"}
        if check or not source["importable"]:
            result = self.source_check(source["local"])
            item.update(rows=result["rows"], format=result["format"], valid=not result["errors"], errors=result["errors"],
                        status="ok" if not result["errors"] else "invalid")
        return item

    def source_items(self) -> list[dict]:
        return [self.source_item(identifier, source, check=False) for identifier, source in self.sources().items()]

    def resolve_dataset(self, account: str, identifier: str, *, check: bool = True) -> dict:
        """`{item, path, local, importable}`: the path in the worker, or None for a raw source that needs importing."""
        source = self.sources().get(identifier)
        if source:
            return {"item": self.source_item(identifier, source, check=check), "path": source["path"],
                    "local": source["local"], "importable": source["importable"]}
        dataset = self.store.dataset(account, identifier)
        if not dataset:
            raise ApiError("no such dataset", 404)
        return {"item": self.dataset_item(account, dataset), "path": f"/datasets/accounts/{identifier}/{datasets.DATA_FILE}",
                "local": self.dataset_folder(account, identifier) / datasets.DATA_FILE, "importable": False}

    def evaluation_path(self, account: str, identifier: str) -> str:
        """The worker path of the validation file that EvalScope scores every checkpoint on (RUI-7)."""
        resolved = self.resolve_dataset(account, identifier)
        item = resolved["item"]
        if resolved["importable"]:
            raise ApiError(f"import {item['name']} first: an evaluation file must be a dataset of the research datasets")
        if item["missing"]:
            raise ApiError(f"evaluation dataset {item['name']} is missing: its files are gone")
        if not item["valid"]:
            raise ApiError(f"evaluation dataset {item['name']} has errors: {item['errors'][0]}")
        if item["format"] not in ("messages", "query-response"):
            raise ApiError("an evaluation dataset needs messages or query and response rows")
        return resolved["path"]

    def write_dataset(self, account: str, identifier: str, name: str, folder: Path, sha256: str, size: int,
                      origin: dict) -> dict:
        """Validate the data file of a new dataset folder and write its dataset.json (runs in a thread, no ledger)."""
        check = datasets.validate_file(folder / datasets.DATA_FILE)
        datasets.write_record(folder, identifier=identifier, name=name, account=account, check=check, sha256=sha256,
                              size=size, origin=origin)
        return {**check, "sha256": sha256, "origin": origin["type"]}

    def register_dataset(self, account: str, identifier: str, project: str | None, name: str, written: dict) -> dict:
        self.store.add_dataset(account, identifier, project, name, written, written["sha256"], written["origin"])
        return {"id": identifier, "rows": written["rows"], "format": written["format"], "errors": written["errors"],
                "sample": written["sample"]}

    async def import_dataset(self, account: str, identifier: str, project: str | None, name: str | None = None) -> dict:
        """Copy a raw source of /data into the account's datasets with its SHA-256; training reads only the copy."""
        resolved = self.resolve_dataset(account, identifier, check=False)
        if not resolved["importable"]:
            raise ApiError("only files of the raw sources can be imported")
        if project and not self.store.project(account, project):
            raise ApiError("no such project", 404)
        source = resolved["local"]
        new = new_id("d")
        folder = self.dataset_folder(account, new)

        title = name or Path(source).stem

        def work():
            folder.mkdir(parents=True)
            sha256, size = datasets.copy_with_digest(source, folder / datasets.DATA_FILE)
            return self.write_dataset(account, new, title, folder, sha256, size,
                                      {"type": "import", "path": f"/data/{resolved['item']['name']}"})
        try:
            return self.register_dataset(account, new, project, title, await asyncio.to_thread(work))
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            self.store.db.execute("DELETE FROM datasets WHERE id = ?", (new,))
            raise

    # --- Runs ---
    def log_state(self, folder: Path) -> tuple[float | None, float | None]:
        """Progress (0..1) and the last training loss from the end of a run's train.log."""
        try:
            with files.open_binary(folder / "train.log") as stream:
                stream.seek(0, os.SEEK_END)
                stream.seek(max(0, stream.tell() - TAIL_BYTES))
                text = stream.read().decode("utf-8", "replace")
        except OSError:
            return None, None
        progress = loss = None
        for line in reversed(text.splitlines()):
            if (metric := metrics.parse_metric(line)):
                progress = progress if progress is not None else metric.get("progress")
                loss = loss if loss is not None else metric.get("loss")
                if progress is not None and loss is not None:
                    break
        return progress, loss

    def run_item(self, run: dict, *, detail: bool = True) -> dict:
        item = {"id": run["id"], "project": run["project"], "type": run["type"], "recipe": run["recipe"],
                "title": run["title"], "model": run["model"], "dataset": run["dataset"], "status": run["status"],
                "progress": run["progress"], "last_loss": run["last_loss"], "attempts": len(run["attempts"]),
                "attempt_list": run["attempts"], "autobatch": run["autobatch"], "error": run["error"],
                "created": run["created"], "finished": run["finished"]}
        if run["type"] == "download":
            item.update(kind=run["kind"], repository=run["repository"], checkpoints=[])
            return item
        folder = self.run_folder(run["account"], run["project"], run["id"])
        if run["status"] in ACTIVE:
            progress, loss = self.log_state(folder)
            item["progress"], item["last_loss"] = progress if progress is not None else run["progress"], loss if loss is not None else run["last_loss"]
        if run["status"] not in ACTIVE and not folder.is_dir():
            item["status"] = "missing"
        item["checkpoints"] = ([{k: v for k, v in c.items()} for c in self.checkpoints(run["account"], run)]
                               if detail else [])
        return item

    def stage(self, account: str, project: dict) -> tuple[str, str]:
        """The project's stage and a sentence for what to do next, from its datasets, runs and checkpoints."""
        valid = [d for d in self.store.datasets(account, project["id"]) if d["valid"]]
        runs = [r for r in self.store.runs(account, project["id"])]
        if not valid:
            return "data", "Upload a dataset (JSONL with messages, query and response, or text) to start."
        succeeded = [r for r in runs if r["status"] == "succeeded"]
        if not succeeded:
            if any(r["status"] in ACTIVE for r in runs):
                return "train", "Training is running; watch the loss on its run page."
            return "train", "Choose a base model and start a training step."
        evaluated = [c for r in succeeded for c in self.checkpoints(account, r) if c["eval"]]
        if not evaluated:
            return "evaluate", ("Training finished without evaluation: add a validation split (split_dataset_ratio) "
                                "in a new step, or test the checkpoint by exporting it.")
        return "release", "Compare the checkpoints' evaluation, then copy the export command of the best run."

    def project_item(self, account: str, project: dict, *, detail: bool = True) -> dict:
        stage, nxt = self.stage(account, project)
        item = {"id": project["id"], "name": project["name"], "description": project["description"],
                "created": project["created"], "stage": stage, "next": nxt}
        if detail:
            item["datasets"] = [self.dataset_item(account, d) for d in self.store.datasets(account, project["id"])]
            item["runs"] = [self.run_item(r, detail=False) for r in self.store.runs(account, project["id"])]
        return item

    # --- Planning ---
    async def schema(self, command: str) -> dict:
        cache = Path(self.settings.state) / f"schema-{command}.json"
        try:
            status, answer = await self.runner.call("GET", f"/schema/{command}", timeout=300)
            if status == 200:
                try:
                    cache.write_text(json.dumps(answer), encoding="utf-8")
                except OSError:
                    pass
                return answer
            raise ApiError(answer.get("error", "no schema"), 502)
        except RunnerUnavailable:
            try:
                return json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise ApiError("the settings schema is not available: the runner is not reachable", 503)

    def local_model(self, path: str) -> Path:
        """Where Luntu itself reads a model that the workers see at /models/NAME."""
        return Path(self.settings.models) / path.removeprefix("/models/")

    def resolve_model(self, account: str, path: str) -> dict:
        """`{model, adapters, info_folder, source, extra}`: the worker's model path and what a checkpoint adds to it."""
        if not isinstance(path, str):
            raise ApiError("model must be a path")
        if path.startswith("/models/"):
            entry = next((m for m in self.model_list() if m["path"] == path), None)
            if not entry or not entry["readable"]:
                raise ApiError(f"model {path} is not available: {entry['error'] if entry else 'not listed'}")
            return {"model": path, "adapters": None, "folder": self.local_model(path), "source": None, "extra": {}}
        match = RUN_CHECKPOINT.fullmatch(path)
        if not match or match.group(1) != account:
            raise ApiError("model must be a research model or one of your own checkpoints")
        _, project, run, name = match.groups()
        folder = Path(self.settings.runs) / "luntu" / account / project / run / name
        base = Path(self.settings.runs).resolve() / "luntu" / account
        if not folder.is_dir() or not folder.resolve().is_relative_to(base):
            raise ApiError("no such checkpoint")
        try:
            saved = json.loads(files.read_text(folder / "args.json"))
        except (OSError, ValueError):
            raise ApiError("the checkpoint has no args.json from MS-SWIFT")
        extra = {key: saved[key] for key in ("model_type", "template") if saved.get(key)}
        source = {"project": project, "run": run}
        if (folder / "adapter_config.json").is_file():
            base_model = saved.get("model")
            entry = next((m for m in self.model_list() if m["path"] == base_model), None)
            if not entry:
                raise ApiError(f"the checkpoint's base model {base_model} is no longer available")
            return {"model": base_model, "adapters": f"/ckpt/{name}", "folder": self.local_model(base_model), "source": source,
                    "extra": extra}
        return {"model": f"/ckpt/{name}", "adapters": None, "folder": folder, "source": source, "extra": extra}

    async def plan(self, account: str, body: dict) -> dict:
        """`{arguments, yaml, autobatch, errors, job}`; `job` is the runner's job (without id) when there are no errors."""
        errors = []
        if not isinstance(body, dict) or not isinstance(body.get("overrides", {}), dict):
            raise ApiError("the body must be an object with overrides as an object")
        project = self.store.project(account, str(body.get("project", "")))
        recipe = recipes.get(str(body.get("recipe", "")))
        if not project:
            raise ApiError("no such project", 404)
        if not recipe:
            raise ApiError("no such recipe", 404)
        overrides = dict(body.get("overrides") or {})
        await self.model_types()
        model = dataset = None
        try:
            model = self.resolve_model(account, body.get("model"))
        except ApiError as exc:
            errors.append(str(exc))
        try:
            resolved = self.resolve_dataset(account, str(body.get("dataset", "")), check=False)
            item = resolved["item"]
            if resolved["importable"]:
                item = self.source_item(item["id"], self.sources()[item["id"]])
            if item["missing"]:
                errors.append(f"dataset {item['name']} is missing: its files are gone")
            elif not item["valid"]:
                errors.append(f"dataset {item['name']} has errors: {item['errors'][0]}")
            elif reason := datasets.command_accepts(recipe["command"], item["format"]):
                errors.append(reason)
            dataset = resolved["path"] or f"/datasets/accounts/{IMPORTED}/{datasets.DATA_FILE}"
        except ApiError as exc:
            errors.append(str(exc))
        evaluation = {}
        if body.get("val_dataset"):
            try:
                evaluation = jobs.eval_arguments(self.evaluation_path(account, str(body["val_dataset"])))
            except ApiError as exc:
                errors.append(str(exc))
        schema = await self.schema(recipe["command"])
        fields = jobs.schema_index(schema)
        batch_keys = {"nproc": overrides.pop("NPROC_PER_NODE", None),
                      "per_device_batch": overrides.get("per_device_train_batch_size"),
                      "grad_accum": overrides.get("gradient_accumulation_steps")}
        batch_overrides = {}
        for key, value in batch_keys.items():
            if value in (None, ""):
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                errors.append(f"{key} must be a whole number of at least 1")
            else:
                batch_overrides[key] = value
        global_batch = overrides.pop("global_batch_size", recipe["defaults"].get("global_batch_size"))
        if isinstance(global_batch, bool) or not isinstance(global_batch, int) or not 0 < global_batch <= jobs.MAX_GLOBAL_BATCH:
            errors.append("global_batch_size must be a whole number up to 4096")
            global_batch = recipe["global_batch"]
        defaults = {k: v for k, v in recipe["defaults"].items() if k not in recipes.LUNTU_SETTINGS}
        detected = self.detection.get("types", {}).get(model["model"] if model else "", {})
        found = {}
        if detected.get("explicit_type"):
            found["model_type"] = detected["model_type"]
        if detected.get("template"):
            found["template"] = detected["template"]
        user, user_errors = jobs.validate_arguments(overrides, fields)
        errors += user_errors
        arguments = {**recipes.FIXED, **defaults, **found, **(model["extra"] if model else {}), **evaluation, **user}
        if model and model["adapters"]:
            arguments.setdefault("adapters", [model["adapters"]])
        gpus = {"mode": "cpu", "gpus": []}
        status, answer = await self.runner.call("GET", "/gpus")
        gpus = answer if status == 200 else gpus
        plan = None
        if model:
            try:
                info = autobatch.read_model_info(model["folder"])
                plan = autobatch.plan(
                    info, method="full" if arguments.get("tuner_type") == "full" else "lora",
                    dtype=str(arguments.get("torch_dtype") or ("float32" if gpus["mode"] == "cpu" else info.dtype)),
                    max_length=int(arguments.get("max_length") or 2048),
                    checkpointing=bool(arguments.get("gradient_checkpointing", True)), global_batch=global_batch,
                    gpus=gpus["gpus"], lora_rank=int(arguments.get("lora_rank") or 8), overrides=batch_overrides)
                arguments.update(per_device_train_batch_size=plan["per_device_batch"],
                                 gradient_accumulation_steps=plan["grad_accum"])
            except (ValueError, OSError, TypeError) as exc:
                errors.append(f"cannot estimate the batch size: {exc}")
        shown = {**arguments, **({"model": model["model"]} if model else {}),
                 **({"dataset": [dataset]} if dataset else {}), "output_dir": "/out"}
        result = {"arguments": shown, "yaml": jobs.to_yaml(shown), "autobatch": plan, "errors": errors, "job": None}
        if not errors and plan:
            result["job"] = {
                "account": account, "project": project["id"], "type": f"train-{recipe['command']}",
                "model": model["model"], "dataset": dataset, "arguments": arguments, "gpus": None,
                "source": model["source"],
                "autobatch": {"auto": True, "global_batch": global_batch, "model": info.to_dict(), **batch_overrides}}
            result["recipe"], result["model_path"], result["dataset_id"] = recipe, body["model"], str(body["dataset"])
        return result


# --- HTTP ---
FORM_FIELD_LIMIT = 1024


async def form_text(part, limit: int = FORM_FIELD_LIMIT) -> str:
    """A text field of a multipart form, read in chunks and refused beyond `limit` bytes instead of held in memory."""
    data = b""
    while chunk := await part.read_chunk(4096):
        data += chunk
        if len(data) > limit:
            fail(f"the form field {part.name} is longer than {limit} bytes", 413)
    return data.decode("utf-8", "replace")


def fail(message: str, status: int = 400, **extra):
    raise ApiError(message, status, **extra)


def make_app(luntu: Luntu) -> web.Application:
    routes = web.RouteTableDef()
    store, settings = luntu.store, luntu.settings

    @web.middleware
    async def guard(request, handler):
        if request.path == HEALTH_PATH:
            return web.json_response({"ok": True})
        account = signing.verified_account(luntu.signing_key, request.headers)
        if account is None:
            return web.json_response({"error": "sign in again: the account header is missing or invalid"}, status=401)
        request["account"] = account
        try:
            response = await handler(request)
        except ApiError as exc:
            return web.json_response({"error": str(exc), **exc.extra}, status=exc.status)
        except RunnerUnavailable as exc:
            return web.json_response({"error": str(exc)}, status=502)
        except web.HTTPException as exc:
            if request.path.startswith("/api/"):
                return web.json_response({"error": exc.reason}, status=exc.status)
            raise
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    async def body(request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            fail("the body is not JSON")
        if not isinstance(data, dict):
            fail("the body must be an object")
        return data

    def own_project(request) -> dict:
        project = store.project(request["account"], request.match_info["id"])
        if not project:
            fail("no such project", 404)
        return project

    def own_run(request) -> dict:
        run = store.run(request["account"], request.match_info["id"])
        if not run:
            fail("no such run", 404)
        return run

    @routes.get("/api/me")
    async def me(request):
        return web.json_response({"account": request["account"]})

    @routes.get("/api/settings")
    async def get_settings(request):
        return web.json_response({"online": settings.online})

    @routes.get("/api/projects")
    async def list_projects(request):
        return web.json_response([luntu.project_item(request["account"], p, detail=False) | {"datasets": [], "runs": []}
                                  for p in store.projects(request["account"])])

    @routes.post("/api/projects")
    async def create_project(request):
        data = await body(request)
        name, description = data.get("name"), data.get("description") or ""
        if not isinstance(name, str) or not NAME_TEXT.fullmatch(name.strip()) or not isinstance(description, str) or len(description) > 2000:
            fail("a project needs a name of up to 80 characters")
        if store.project_by_name(request["account"], name.strip()):
            fail("you already have a project with this name")
        project = store.create_project(request["account"], name.strip(), description)
        return web.json_response(luntu.project_item(request["account"], project), status=201)

    @routes.get("/api/projects/{id}")
    async def get_project(request):
        return web.json_response(luntu.project_item(request["account"], own_project(request)))

    @routes.delete("/api/projects/{id}")
    async def delete_project(request):
        account = request["account"]
        project = own_project(request)
        if any(r["status"] in ACTIVE for r in store.runs(account, project["id"])):
            fail("the project has a running job; cancel it first", 409)
        for run in store.delete_project(account, project["id"]):
            shutil.rmtree(luntu.run_folder(account, project["id"], run), ignore_errors=True)
        try:
            (Path(luntu.settings.runs) / "luntu" / account / project["id"]).rmdir()
        except OSError:
            pass
        return web.json_response({"deleted": project["id"]})

    @routes.get("/api/models")
    async def list_models(request):
        luntu.start_detection()
        return web.json_response({"models": luntu.model_list(), "checkpoints": luntu.checkpoints(request["account"])})

    @routes.get("/api/datasets")
    async def list_datasets(request):
        account = request["account"]
        items = [luntu.dataset_item(account, d) for d in store.datasets(account)]
        return web.json_response(items + await asyncio.to_thread(luntu.source_items))

    @routes.get("/api/datasets/{id}")
    async def get_dataset(request):
        resolved = luntu.resolve_dataset(request["account"], request.match_info["id"], check=False)
        item = resolved["item"]
        if resolved["importable"]:
            item = await asyncio.to_thread(luntu.source_item, item["id"], luntu.sources()[item["id"]])
        sample = [] if item["missing"] else await asyncio.to_thread(datasets.first_rows, resolved["local"])
        return web.json_response({**item, "sample": sample})

    @routes.post("/api/datasets/import")
    async def import_dataset(request):
        data = await body(request)
        project = data.get("project") or None
        name = data.get("name")
        if not isinstance(data.get("id"), str) or (name is not None and not (isinstance(name, str) and NAME_TEXT.fullmatch(name.strip()))):
            fail("import needs the id of a raw source and optionally a name")
        answer = await luntu.import_dataset(request["account"], data["id"], project, name.strip() if name else None)
        return web.json_response(answer, status=201)

    @routes.post("/api/datasets")
    async def upload_dataset(request):
        account = request["account"]
        if not request.content_type.startswith("multipart/"):
            fail("send the dataset as a multipart form with name, project and file")
        reader = await request.multipart()
        fields, received = {}, None
        identifier = new_id("d")
        folder = luntu.dataset_folder(account, identifier)
        digest, size = hashlib.sha256(), 0
        try:
            async for part in reader:
                if part.name == "file":
                    fields["filename"] = part.filename or ""
                    folder.mkdir(parents=True, exist_ok=True)
                    received = folder / f"{datasets.DATA_FILE}.part"
                    with open(received, "wb") as stream:
                        while chunk := await part.read_chunk(1 << 20):
                            size += len(chunk)
                            if size > MAX_UPLOAD:
                                fail("the file is larger than 1 GiB", 413)
                            digest.update(chunk)
                            stream.write(chunk)
                elif part.name in ("name", "project"):
                    fields[part.name] = await form_text(part)
            if received is None:
                fail("the form has no file")
            project = fields.get("project") or None
            if project and not store.project(account, project):
                fail("no such project", 404)
            name = (fields.get("name") or "").strip() or Path(fields["filename"]).stem or "dataset"
            if not NAME_TEXT.fullmatch(name):
                fail("the dataset name must have up to 80 characters")
            os.replace(received, folder / datasets.DATA_FILE)
            written = await asyncio.to_thread(luntu.write_dataset, account, identifier, name, folder,
                                              digest.hexdigest(), size, {"type": "upload", "filename": fields["filename"]})
            return web.json_response(luntu.register_dataset(account, identifier, project, name, written), status=201)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            store.db.execute("DELETE FROM datasets WHERE id = ?", (identifier,))
            raise

    @routes.get("/api/recipes")
    async def list_recipes(request):
        return web.json_response([recipes.public(r) for r in recipes.RECIPES])

    @routes.get("/api/schema/{command}")
    async def get_schema(request):
        command = request.match_info["command"]
        if command not in ("pt", "sft"):
            fail("the command is pt or sft", 404)
        schema = await luntu.schema(command)
        return web.json_response({key: schema[key] for key in ("swift_version", "groups", "refused")})

    @routes.get("/api/gpus")
    async def gpus(request):
        try:
            status, answer = await luntu.runner.call("GET", "/gpus")
        except RunnerUnavailable:
            return web.json_response({"mode": "cpu", "gpus": [], "running": 0, "queued": 0, "error": "runner not reachable"})
        return web.json_response(answer, status=status)

    @routes.post("/api/runs/plan")
    async def plan_run(request):
        result = await luntu.plan(request["account"], await body(request))
        return web.json_response({key: result[key] for key in ("arguments", "yaml", "autobatch", "errors")})

    async def submit(account: str, run: dict, job: dict, folder: Path | None):
        """Queue the job at the runner; on refusal remove the run and its folder and report the reasons."""
        try:
            status, answer = await luntu.runner.call("POST", "/jobs", job)
        except RunnerUnavailable:
            status, answer = 502, {"error": "the runner is not reachable"}
        if status >= 400:
            store.delete_run(run["id"])
            if folder:
                try:
                    folder.rmdir()
                except OSError:
                    pass
            fail(answer.get("error", "the runner refused the job"), 400 if status == 400 else 502)

    @routes.post("/api/runs")
    async def start_run(request):
        account = request["account"]
        data = await body(request)
        result = await luntu.plan(account, data)
        if result["errors"] or not result["job"]:
            fail("; ".join(result["errors"]) or "no plan", 400, errors=result["errors"])
        if (luntu.sources().get(str(data.get("dataset"))) or {}).get("importable"):
            # The plan holds; only now is the raw file copied into the account's datasets, and the run trains on the copy.
            imported = await luntu.import_dataset(account, data["dataset"], data["project"])
            result = await luntu.plan(account, {**data, "dataset": imported["id"]})
            if result["errors"] or not result["job"]:
                fail("; ".join(result["errors"]) or "no plan", 400, errors=result["errors"])
        recipe, job = result["recipe"], result["job"]
        run_id = new_id("r")
        folder = luntu.run_folder(account, job["project"], run_id)
        job = {**job, "id": run_id}
        luntu.submitting.add(run_id)
        store.add_run(account, {"id": run_id, "project": job["project"], "type": recipe["command"], "recipe": recipe["id"],
                                "title": recipe["title"], "model": result["model_path"], "dataset": result["dataset_id"],
                                "arguments": result["arguments"], "autobatch": result["autobatch"]})
        try:
            try:
                folder.mkdir(parents=True)
            except OSError as exc:
                store.delete_run(run_id)
                fail(f"cannot create the run folder: {exc}", 500)
            await submit(account, {"id": run_id}, job, folder)
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response(luntu.run_item(store.run(account, run_id)), status=201)

    @routes.get("/api/runs")
    async def list_runs(request):
        project = request.query.get("project")
        if project and not store.project(request["account"], project):
            fail("no such project", 404)
        return web.json_response([luntu.run_item(r, detail=False) for r in store.runs(request["account"], project)])

    @routes.get("/api/runs/{id}")
    async def get_run(request):
        return web.json_response(luntu.run_item(own_run(request)))

    @routes.post("/api/runs/{id}/cancel")
    async def cancel_run(request):
        run = own_run(request)
        if run["status"] not in ACTIVE:
            fail(f"the run is {run['status']}", 409)
        try:
            status, _ = await luntu.runner.call("POST", f"/jobs/{run['id']}/cancel")
        except RunnerUnavailable:
            status = 502
        if status == 404:
            store.update_run(run["id"], status="cancelled", finished=signing_time())
        elif status >= 400:
            fail("the runner could not cancel the run", 502)
        return web.json_response(luntu.run_item(store.run(request["account"], run["id"])))

    @routes.get("/api/runs/{id}/export")
    async def export_run(request):
        run = own_run(request)
        found = [c for c in luntu.checkpoints(request["account"], run)] if run["type"] != "download" else []
        if not found:
            fail("the run has no checkpoint yet", 404)
        newest = max(found, key=lambda c: c["step"])
        relative = newest["path"].removeprefix("/runs/")
        project = store.project(request["account"], run["project"])
        name = re.sub(r"[^a-z0-9._-]+", "-", f"{project['name'] if project else run['project']}-{run['recipe']}".lower()
                      ).strip("-.") or "luntu-model"
        return web.json_response({"command": f"loaf research export {shlex.quote(relative)} --as {shlex.quote(name)}",
                                  "checkpoint": newest["path"]})

    @routes.get("/api/runs/{id}/events")
    async def events(request):
        run = own_run(request)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                               "X-Accel-Buffering": "no"})
        await response.prepare(request)

        async def send(name: str, data):
            await response.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())

        offset, pending, shown, quiet = 0, b"", None, 0
        folder = None if run["type"] == "download" else luntu.run_folder(run["account"], run["project"], run["id"])
        try:
            while True:
                run = store.run(request["account"], run["id"])
                if run is None:
                    break
                lines = []
                if folder is None:
                    status, answer = await luntu.runner.call("GET", f"/jobs/{run['id']}/log?offset={offset}")
                    if status == 200:
                        lines, offset = answer["lines"], answer["next"]
                else:
                    try:
                        with files.open_binary(folder / "train.log") as stream:
                            stream.seek(offset)
                            chunk = stream.read(LOG_CHUNK)
                    except OSError:
                        chunk = b""
                    offset += len(chunk)
                    pieces = (pending + chunk).split(b"\n")
                    pending = pieces.pop()
                    lines = [piece.decode("utf-8", "replace") for piece in pieces]
                    if run["status"] not in ACTIVE and not chunk and pending:
                        lines, pending = [pending.decode("utf-8", "replace")], b""
                done = run["status"] in DONE_STATUSES
                progress = luntu.log_state(folder)[0] if folder else None
                state = {"status": run["status"], **({"progress": progress} if progress is not None else {})}
                if run["status"] == "succeeded":
                    state["progress"] = 1.0
                # The browser stops reading at a terminal status, so that comes last, after every line.
                if not done and state != shown:
                    shown = state
                    await send("status", state)
                if lines:
                    await send("log", {"lines": lines})
                    for line in lines:
                        if (metric := metrics.parse_metric(line)):
                            await send("metric", metric)
                    quiet = 0
                    if len(lines) < 50:
                        await asyncio.sleep(0.5)
                elif done and not pending:
                    await send("status", state)
                    break
                else:
                    quiet += 1
                    if quiet % 15 == 0:
                        await response.write(b": keep-alive\n\n")
                    await asyncio.sleep(1)
        except (ConnectionResetError, asyncio.CancelledError):
            raise
        except RunnerUnavailable:
            pass
        return response

    @routes.post("/api/downloads")
    async def download(request):
        if not settings.online:
            fail("downloads are not enabled ([research.ui] online = false)", 403)
        data = await body(request)
        job = {"type": "download", "kind": data.get("kind"), "repository": data.get("repository"),
               "revision": data.get("revision") or "main"}
        if errors := jobs.validate_download(job):
            fail("; ".join(errors), 400, errors=errors)
        run_id = new_id("r")
        luntu.submitting.add(run_id)
        store.add_run(request["account"], {"id": run_id, "project": None, "type": "download", "recipe": None,
                                           "title": f"Download {job['repository']}", "model": None, "dataset": None,
                                           "kind": job["kind"], "repository": job["repository"]})
        try:
            await submit(request["account"], {"id": run_id}, {**job, "id": run_id, "account": request["account"]}, None)
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response({"id": run_id}, status=201)

    async def spa(request):
        if request.path.startswith("/api/"):
            fail("no such API path", 404)
        root = Path(settings.web).resolve()
        target = (root / request.match_info["tail"]).resolve()
        if request.match_info["tail"] and target.is_file() and target.is_relative_to(root):
            return web.FileResponse(target)
        index = root / "index.html"
        if not index.is_file():
            fail("the frontend is not installed", 404)
        return web.FileResponse(index, headers={"Cache-Control": "no-cache"})

    app = web.Application(middlewares=[guard], client_max_size=1 << 20)
    app.add_routes(routes)
    app.router.add_get("/{tail:.*}", spa)
    app[LUNTU_KEY] = luntu
    return app


def signing_time() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- Following the runner --- (RUI-14)
def write_failure_manifest(luntu: Luntu, run: dict, status: str, error: str | None, answer: dict | None):
    """RUI-14 for a run whose worker never wrote manifest.json (killed, cancelled, never started): what Luntu knows.

    The worker's own manifest is never replaced; the file is created only when absent."""
    folder = luntu.run_folder(run["account"], run["project"], run["id"])
    record = {"format": 1, "written_by": "luntu", "job": run["id"], "account": run["account"], "project": run["project"],
              "type": f"train-{run['type']}", "status": status, "error": error, "arguments": run["arguments"],
              "autobatch": (answer or {}).get("autobatch") or run["autobatch"],
              "attempts": (answer or {}).get("attempts") or run["attempts"], "exit_code": (answer or {}).get("exit_code"),
              "started": (answer or {}).get("started"), "finished": signing_time()}
    try:
        files.create_text(folder / "manifest.json", json.dumps(record, indent=2, sort_keys=True, default=str) + "\n")
    except OSError as exc:
        LOG.info("no failure manifest for %s: %s", run["id"], exc)


async def sync_runs(luntu: Luntu):
    """Copy the runner's view of every active job into the ledger."""
    for run in luntu.store.active_runs():
        if run["id"] in luntu.submitting:
            continue
        try:
            status, answer = await luntu.runner.call("GET", f"/jobs/{run['id']}")
        except RunnerUnavailable:
            return
        folder = None if run["type"] == "download" else luntu.run_folder(run["account"], run["project"], run["id"])
        if status == 404:
            # The runner forgot the job (it restarted): the manifest of the worker says how it ended.
            try:
                code = json.loads(files.read_text(folder / "manifest.json"))["exit_code"] if folder else None
            except (OSError, ValueError, KeyError, TypeError):
                code = None
            outcome = ("succeeded", None) if code == 0 else ("failed", "the runner lost the job")
            luntu.store.update_run(run["id"], status=outcome[0], error=outcome[1], finished=signing_time())
            if folder and outcome[0] == "failed":
                write_failure_manifest(luntu, run, "failed", outcome[1], None)
        elif status == 200:
            fields = {"status": answer["status"], "attempts": answer["attempts"], "error": answer["error"]}
            if answer["autobatch"]:
                fields["autobatch"] = answer["autobatch"]
            if answer["status"] in DONE_STATUSES:
                fields["finished"] = answer["finished"] or signing_time()
                if folder:
                    progress, loss = luntu.log_state(folder)
                    fields.update(progress=1.0 if answer["status"] == "succeeded" else progress, last_loss=loss)
                    if answer["status"] != "succeeded":
                        write_failure_manifest(luntu, run, answer["status"], answer["error"], answer)
            luntu.store.update_run(run["id"], **fields)


# --- Restored volumes ---
FOLDER_NAME = re.compile(r"[a-z0-9]{4,40}")
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
DATASET_PATH = re.compile(r"/datasets/accounts/([a-z0-9]{4,40})/")
REINDEX_SECONDS = 30.0


def read_record(path: Path) -> dict | None:
    try:
        record = json.loads(files.read_text(path))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def real_dirs(folder: Path, pattern: re.Pattern | None = None) -> list[Path]:
    """The visible subdirectories (never links) of `folder`, sorted; an unreadable or missing folder has none."""
    try:
        return sorted(path for path in folder.iterdir()
                      if not path.is_symlink() and path.is_dir()
                      and (pattern is None or pattern.fullmatch(path.name)))
    except OSError:
        return []


def reindex_datasets(luntu: Luntu) -> int:
    """Add the datasets of accounts/ACCOUNT/ID/dataset.json that the ledger lacks (a restored research-datasets volume)."""
    added, root = 0, Path(luntu.settings.datasets) / "accounts"
    for account in real_dirs(root, ACCOUNT_NAME):
        for folder in real_dirs(account, FOLDER_NAME):
            try:
                record = read_record(folder / datasets.RECORD_FILE)
                if not record or record.get("id") != folder.name or record.get("account") != account.name:
                    continue
                if luntu.store.dataset(account.name, folder.name):
                    continue
                files_record = record["files"]
                if not isinstance(files_record, dict):
                    raise TypeError("files")
                data_record = files_record[datasets.DATA_FILE]
                if not isinstance(data_record, dict):
                    raise TypeError("data file")
                sha256 = data_record["sha256"]
                rows = int(record["rows"])
                format_name = record.get("format")
                errors = record.get("errors")
                if errors is None:
                    errors = []
                source = record.get("source")
                if source is None:
                    source = {}
                name = record["name"]
                if not isinstance(sha256, str) or not isinstance(format_name, (str, type(None))) \
                        or not isinstance(errors, list) or not all(isinstance(error, str) for error in errors) \
                        or not isinstance(source, dict) or not isinstance(name, str):
                    raise TypeError("dataset fields")
                origin = source.get("type")
                if origin is not None and not isinstance(origin, str):
                    raise TypeError("source type")
                check = {"rows": rows, "format": format_name, "errors": errors}
                luntu.store.add_dataset(account.name, folder.name, None, name[:80], check, sha256, origin or "upload")
                added += 1
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError, sqlite3.Error):
                LOG.info("the dataset record %s is unusable", folder / datasets.RECORD_FILE)
    return added


def reindex_runs(luntu: Luntu) -> int:
    """Add the runs of ui/luntu/ACCOUNT/PROJECT/RUN/manifest.json that the ledger lacks (a restored models-training volume).

    A project that the ledger lacks is recreated under its folder name."""
    added, root = 0, Path(luntu.settings.runs) / "luntu"
    for account in real_dirs(root, ACCOUNT_NAME):
        for project in real_dirs(account, FOLDER_NAME):
            for folder in real_dirs(project, FOLDER_NAME):
                try:
                    if luntu.store.run(account.name, folder.name) \
                            or luntu.store.one("SELECT id FROM runs WHERE id = ?", folder.name):
                        continue
                    manifest = read_record(folder / "manifest.json")
                    if not manifest or manifest.get("job") != folder.name or manifest.get("account") != account.name \
                            or manifest.get("project") != project.name:
                        continue
                    command = str(manifest.get("type", "")).removeprefix("train-")
                    if command not in ("pt", "sft"):
                        continue
                    datasets_value = manifest.get("datasets")
                    if datasets_value is None:
                        datasets_value = []
                    if not isinstance(datasets_value, list):
                        raise TypeError("datasets")
                    dataset = None
                    for entry in datasets_value:
                        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                            match = DATASET_PATH.match(entry["path"])
                            if match:
                                dataset = match.group(1)
                                break
                    model_record = manifest.get("model")
                    if model_record is None:
                        model_record = {}
                    if not isinstance(model_record, dict):
                        raise TypeError("model")
                    model_path = model_record.get("path")
                    status = manifest.get("status")
                    if status is None:
                        status = "succeeded" if manifest.get("exit_code") == 0 else "failed"
                    arguments = manifest.get("arguments")
                    if arguments is None:
                        arguments = {}
                    autobatch = manifest.get("autobatch")
                    attempts = manifest.get("attempts")
                    if attempts is None:
                        attempts = []
                    started = manifest.get("started")
                    error = manifest.get("error")
                    if error is None and status != "succeeded":
                        error = f"exit code {manifest.get('exit_code')}"
                    finished = manifest.get("finished")
                    if not isinstance(model_path, (str, type(None))) or not isinstance(status, str) \
                            or not isinstance(arguments, dict) or not isinstance(attempts, list) \
                            or not isinstance(autobatch, (dict, type(None))) or not isinstance(started, (str, type(None))) \
                            or not isinstance(error, (str, type(None))) or not isinstance(finished, (str, type(None))):
                        raise TypeError("manifest fields")
                    created = started or signing_time()
                    progress, loss = luntu.log_state(folder)
                    if not luntu.store.project(account.name, project.name):
                        luntu.store.db.execute("INSERT INTO projects (id, account, name, description, created) VALUES "
                                               "(?, ?, ?, ?, ?)", (project.name, account.name, f"restored-{project.name}",
                                                                   "recreated from the training volume", signing_time()))
                    luntu.store.add_run(account.name, {
                        "id": folder.name, "project": project.name, "type": command, "title": f"Restored {command} run",
                        "model": model_path, "dataset": dataset, "status": status,
                        "arguments": arguments, "autobatch": autobatch,
                        "attempts": attempts, "created": created, "error": error})
                    luntu.store.update_run(folder.name, finished=finished,
                                           progress=1.0 if status == "succeeded" else progress, last_loss=loss)
                    added += 1
                except (KeyError, TypeError, ValueError, AttributeError, OverflowError, sqlite3.Error):
                    LOG.info("the run manifest %s is unusable", folder / "manifest.json")
    return added


def reindex(luntu: Luntu) -> int:
    """Make the ledger list what the restored volumes hold; objects the ledger knows are never touched."""
    count = reindex_datasets(luntu) + reindex_runs(luntu)
    if count:
        LOG.info("re-indexed %d dataset(s) and run(s) from the volumes", count)
    return count


async def monitor(luntu: Luntu):
    last = None
    while True:
        try:
            await sync_runs(luntu)
            if last is None or time.monotonic() - last >= REINDEX_SECONDS:
                last = time.monotonic()
                reindex(luntu)
        except Exception:
            LOG.exception("syncing runs failed")
        await asyncio.sleep(luntu.settings.poll_seconds)


async def serve(settings: Settings):
    # The secrets are host-owned and owner-only: read them as root, then give up root before anything else is opened.
    signing_key = signing.read_key(settings.signing_key_file)
    runner_key = Path(settings.runner_key_file).read_text(encoding="utf-8").strip()
    privileges.drop()
    Path(settings.state).mkdir(parents=True, exist_ok=True)
    luntu = Luntu(settings, Store(str(Path(settings.state) / "luntu.db")), Runner(settings.runner_url, runner_key),
                  signing_key)
    runner = web.AppRunner(make_app(luntu))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    task = asyncio.ensure_future(monitor(luntu))
    LOG.info("luntu listens on %s", PORT)
    try:
        await asyncio.Event().wait()
    finally:
        task.cancel()
        await runner.cleanup()
        await luntu.runner.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(serve(Settings.from_env()))


if __name__ == "__main__":
    main()
