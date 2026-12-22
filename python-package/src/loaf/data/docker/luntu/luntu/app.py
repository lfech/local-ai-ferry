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
import shutil
import sqlite3
import tarfile
import time
import zlib
from pathlib import PurePosixPath
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from loaf.actor import ACTOR_HEADER

from . import autobatch, control, datasets, files, jobs, metrics, models, privileges, recipes, signing
from .store import ACTIVE, Store, new_id

LOG = logging.getLogger("luntu.app")
PORT = 7860
HEALTH_PATH = "/luntu/health"
MAX_UPLOAD = 1 << 30
# A source folder with more files is listed with a count that stops here.
MAX_SOURCE_FILES = 50000
NAME_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,80}")
CHECKPOINT = re.compile(r"checkpoint-(\d+)")
RUN_CHECKPOINT = re.compile(r"/runs/luntu/([a-z0-9._-]+)/([a-z0-9]+)/([a-z0-9]+)/(checkpoint-\d+)")
DONE_STATUSES = ("succeeded", "failed", "cancelled")
# What the plan shows for a raw source until the run imports it.
IMPORTED = "dimportedcopy"
# Runs of these types have no run folder: the runner's log is their log (RUI-17 for exports).
NO_FOLDER = ("download", "prepare", "generate", "export", "evaluate", "promote")
MAX_DATASETS = jobs.MAX_DATASETS
LOG_CHUNK = 1 << 18
TAIL_BYTES = 1 << 16


@dataclass
class Settings:
    state: str = "/state"
    runs: str = "/runs"
    models: str = "/models"
    datasets: str = "/datasets"
    sources: str = "/sources"
    web: str = "/opt/luntu/web"
    signing_key_file: str = "/run/secrets/research-ui-signing"
    runner_url: str = "http://luntu-runner:8090"
    runner_key_file: str = "/run/secrets/luntu-runner-key"
    guard_url: str = "http://luntu-guard:8091"
    guard_key_file: str = "/run/secrets/luntu-guard-key"
    online: bool = False
    prepare: bool = False
    poll_seconds: float = 2.0

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        return cls(state=env.get("LOAF_LUNTU_STATE", "/state"), runs=env.get("LOAF_LUNTU_RUNS", "/runs"),
                   models=env.get("LOAF_LUNTU_MODELS", "/models"), datasets=env.get("LOAF_LUNTU_DATASETS", "/datasets"),
                   sources=env.get("LOAF_LUNTU_SOURCES", "/sources"),
                   web=env.get("LOAF_LUNTU_WEB", "/opt/luntu/web"),
                   signing_key_file=env.get("LOAF_LUNTU_SIGNING_KEY_FILE", "/run/secrets/research-ui-signing"),
                   runner_url=env.get("LOAF_LUNTU_RUNNER", "http://luntu-runner:8090"),
                   runner_key_file=env.get("LOAF_LUNTU_RUNNER_KEY_FILE", "/run/secrets/luntu-runner-key"),
                   guard_url=env.get("LOAF_LUNTU_GUARD", "http://luntu-guard:8091"),
                   guard_key_file=env.get("LOAF_LUNTU_GUARD_KEY_FILE", "/run/secrets/luntu-guard-key"),
                   online=env.get("LOAF_RESEARCH_UI_ONLINE") == "true",
                   prepare=env.get("LOAF_RESEARCH_UI_PREPARE") == "true")


class RunnerUnavailable(Exception):
    pass


class Runner:
    """The HTTP client of the runner; every call carries the bearer key."""

    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.session = ClientSession(headers={"Authorization": f"Bearer {key}"}, timeout=ClientTimeout(total=30))

    async def call(self, method: str, path: str, body=None, timeout: float | None = None):
        headers = {}
        token = control.actor_token.get()
        if token is not None:
            headers[ACTOR_HEADER] = token
        try:
            async with self.session.request(method, self.url + path, json=body, headers=headers, **(
                    {"timeout": ClientTimeout(total=timeout)} if timeout else {})) as response:
                try:
                    return response.status, await response.json(content_type=None)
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


# RUI-18: the default Ollama name of a research model is its folder name, sanitized like an Ollama name.
def default_model_export_name(path: str) -> str:
    name = re.sub(r"[^a-z0-9._-]+", "-", str(path).rsplit("/", 1)[-1].lower()).strip("-._")
    return (name or "model")[:128]


def export_options(data: dict, *, allow_template: bool = True) -> dict:
    """The validated GGUF quantization and optional MS-SWIFT chat template of an export request."""
    quantization = data.get("quantization")
    if quantization is None:
        quantization = jobs.EXPORT_QUANTIZATION
    if not isinstance(quantization, str) or quantization not in jobs.EXPORT_QUANTIZATIONS:
        raise ApiError("quantization must be one of " + ", ".join(jobs.EXPORT_QUANTIZATIONS))
    template = data.get("template")
    if template is not None:
        if not isinstance(template, str):
            raise ApiError("template must be an MS-SWIFT template name")
        template = template.strip() or None
        if template is not None and not allow_template:
            raise ApiError("template applies only to training checkpoint exports")
        if template is not None and not jobs.EXPORT_TEMPLATE.fullmatch(template):
            raise ApiError("template must be an MS-SWIFT template name of letters, digits, dots, hyphens and underscores")
    return {"quantization": quantization, **({"template": template} if template else {})}


@dataclass
class Luntu:
    settings: Settings
    store: Store
    runner: Runner
    signing_key: bytes
    guard: control.Guard | None = None
    detection: dict = field(default_factory=dict)
    detecting: dict = field(default_factory=dict)
    source_cache: dict = field(default_factory=dict)
    # Runs whose POST /jobs is in flight: the runner does not know them yet, and the monitor must not call that a loss.
    submitting: set = field(default_factory=set)
    # The phase of every running prepare job by run id, from the runner's progress; only the progress bar shows it.
    phases: dict = field(default_factory=dict)
    # Failed file counts of running prepare jobs, shown beside the progress bar.
    failures: dict = field(default_factory=dict)
    # While a backup replaces the volumes, the title and progress that the pause shows; None otherwise (CTL-14).
    paused: dict | None = None
    # The requests and monitor rounds in flight, which a pause waits for.
    busy: int = 0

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
            entry["export_name"] = default_model_export_name(entry["path"])
            known = self.detection.get("types", {}).get(entry["path"])
            if known and known["error"]:
                entry.update(readable=False, error=known["error"])
            elif known:
                entry["model_type"] = known["model_type"]
        return found

    # The research model folder that a workspace export names, or an API error.
    def workspace_model(self, path) -> dict:
        if not isinstance(path, str) or not jobs.MODEL_PATH.fullmatch(path):
            raise ApiError("model must be /models/NAME or /models/hub/NAME")
        entry = next((item for item in self.model_list() if item["path"] == path), None)
        if entry is None:
            raise ApiError("no such research model", 404)
        if not entry.get("readable", True):
            raise ApiError(f"the research model {path} is not readable", 400)
        return entry

    # The Models page shows the research folders beside the chat models Ollama currently serves.
    async def ollama_models(self) -> tuple[list[dict], str | None]:
        try:
            status, answer = await self.runner.call("GET", "/ollama/models", timeout=120)
        except RunnerUnavailable as exc:
            return [], str(exc)
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            return [], error or f"the runner answered {status}"
        found = answer.get("models") if isinstance(answer, dict) else None
        if not isinstance(found, list):
            return [], "the runner returned an invalid Ollama model list"
        return [entry for entry in found if isinstance(entry, dict) and isinstance(entry.get("name"), str)], None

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

    def latest_checkpoint(self, account: str, run: dict) -> dict | None:
        """The newest checkpoint of one training run, or None."""
        if run.get("type") in NO_FOLDER:
            return None
        found = self.checkpoints(account, run)
        return max(found, key=lambda entry: entry["step"]) if found else None

    def evaluation_folder(self, identifier: str) -> Path:
        return Path(self.settings.runs) / "luntu" / "evaluations" / identifier

    def checkpoint_folder(self, checkpoint: dict) -> Path:
        relative = checkpoint["path"].removeprefix("/runs/")
        return Path(self.settings.runs) / relative

    def checkpoint_arguments(self, checkpoint: dict) -> dict:
        try:
            saved = json.loads(files.read_text(self.checkpoint_folder(checkpoint) / "args.json"))
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    def export_source_model(self, checkpoint: dict) -> str | None:
        """The basename of the base model named by the checkpoint's args.json, or None."""
        model = self.checkpoint_arguments(checkpoint).get("model")
        if isinstance(model, str):
            name = Path(model).name
            if name not in ("", ".", ".."):
                return name
        return None

    # RUI-17: the default chat model name is `<source model>-<project name>`, lowercased and reduced to Ollama letters.
    def default_export_name(self, account: str, run: dict, checkpoint: dict) -> str:
        source = self.export_source_model(checkpoint)
        project = self.store.project(account, run["project"]) if run.get("project") else None
        project_name = project["name"] if project else (run.get("project") or "")
        raw = "-".join(part for part in (source, project_name) if isinstance(part, str) and part)
        name = re.sub(r"[^a-z0-9._-]+", "-", raw.lower()).strip("-._")[:128].strip("-._")
        return name or "luntu-model"

    def export_name_for(self, account: str, run: dict, checkpoint: dict, data: dict) -> str:
        requested = data.get("name")
        if requested is None or (isinstance(requested, str) and not requested.strip()):
            requested = self.default_export_name(account, run, checkpoint)
        normalized = jobs.export_name(requested)
        if normalized is None:
            raise ApiError("name must be a valid Ollama chat model name, such as model:latest")
        return normalized

    # RUI-17, EXP-5: ask the runner's register check whether the name is free, replaceable or protected.
    # RUI-8: another account's replaceable export is not replaceable for a non-administrator.
    async def check_export(self, name: str, *, account: str | None = None, admin: bool = False) -> dict:
        try:
            status, answer = await self.runner.call("POST", "/export/check", {"name": name})
        except RunnerUnavailable as exc:
            raise ApiError(str(exc), 502) from exc
        if status == 200:
            if not isinstance(answer, dict):
                raise ApiError("the runner answered an invalid export check", 502)
            owner = answer.get("owner")
            if not answer.get("exists") and answer.get("history"):
                if answer.get("kept"):
                    return {**answer, "exists": True, "replaceable": False, "reason": "kept"}
                if (account and isinstance(owner, str) and owner and owner != account and not admin):
                    return {**answer, "exists": True, "replaceable": False, "reason": "account"}
            if (account and answer.get("exists") and answer.get("replaceable") and isinstance(owner, str)
                    and owner and owner != account and not admin):
                return {**answer, "replaceable": False, "reason": "account"}
            return answer
        error = answer.get("error") if isinstance(answer, dict) else None
        if status == 400:
            raise ApiError(error or "the runner refused the export name", 400)
        raise ApiError(error or "the export check failed", 502)

    # RUI-7: where the evaluation of a run comes from: the reserved share of its training data or its own dataset.
    def evaluation_source(self, account: str, run: dict) -> str | None:
        arguments = run.get("arguments") or {}
        if not isinstance(arguments, dict):
            return None
        if arguments.get("eval_use_evalscope"):
            values = arguments.get("val_dataset") or []
            if not isinstance(values, list):
                values = [values]
            names = []
            for value in values:
                if not isinstance(value, str):
                    continue
                path = re.sub(r"#\d+$", "", value)
                match = re.match(r"/datasets/accounts/([a-z0-9]{4,40})/", path)
                names.append(self.dataset_name(account, match.group(1)) if match else Path(path).name)
            label = "dataset " + ", ".join(names) if names else "dataset"
            limit = arguments.get("eval_limit")
            if isinstance(limit, int) and not isinstance(limit, bool):
                label += f" (limit {limit})"
            return label
        ratio = arguments.get("split_dataset_ratio")
        if isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and ratio > 0:
            return f"holdout {ratio * 100:g}% of training data"
        return None

    def checkpoints(self, account: str, run: dict | None = None) -> list[dict]:
        found = []
        for item in ([run] if run else self.store.runs(account)):
            if item["type"] in NO_FOLDER or not item["project"]:
                continue
            folder = self.run_folder(account, item["project"], item["id"])
            source = self.evaluation_source(account, item)
            for path in sorted(folder.glob("checkpoint-*")) + sorted(folder.glob("*/checkpoint-*")):
                match = CHECKPOINT.fullmatch(path.name)
                # A worker writes this folder: follow no link out of it.
                if not (match and path.is_dir() and not path.is_symlink() and path.resolve().is_relative_to(folder.resolve())):
                    continue
                entry = {"path": f"/runs/{path.relative_to(self.settings.runs).as_posix()}", "run_id": item["id"],
                         "step": int(match.group(1)), "train_loss": None, "eval": {}, "evaluation_source": source}
                try:
                    entry.update(metrics.checkpoint_summary(files.read_text(path / "trainer_state.json")))
                except (OSError, ValueError):
                    pass
                found.append(entry)
        return sorted(found, key=lambda entry: (entry["run_id"], entry["step"]))

    # --- Datasets ---
    def sources(self) -> dict[str, dict]:
        """The read-only datasets: id -> {name, source, local, path, importable}.

        `hub` of the datasets volume is what the workers can mount; the JSONL files directly in /sources are the owner's
        raw files, which a run can only use after Luntu imported a copy into the account's own folder; the subfolders
        of /sources are dataset sources (`source_folders`)."""
        found = {}
        for label, base, worker_root, importable in (
                ("downloads", Path(self.settings.datasets) / "hub", "/datasets/hub", False),
                ("sources", Path(self.settings.sources), None, True)):
            if not base.is_dir():
                continue
            for root, folders, files in os.walk(base):
                depth = len(Path(root).relative_to(base).parts)
                folders[:] = sorted(f for f in folders if not f.startswith(".") and not Path(root, f).is_symlink() and depth < 3
                                 and not importable)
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
        """A read-only dataset as the API lists it; the raw files of /sources are checked only when asked for."""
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
        # A new Data stage output resets the following stages' shown output; resources stay on disk.
        if project:
            existing = [r["id"] for r in self.store.runs(account, project)]
            if existing:
                self.store.hide_runs(project, ("train", "evaluate", "release"), existing)
        self.store.add_dataset(account, identifier, project, name, written, written["sha256"], written["origin"])
        return {"id": identifier, "rows": written["rows"], "format": written["format"], "errors": written["errors"],
                "sample": written["sample"]}

    async def import_dataset(self, account: str, identifier: str, project: str | None, name: str | None = None) -> dict:
        """Copy a raw file of /sources into the account's datasets with its SHA-256; training reads only the copy."""
        resolved = self.resolve_dataset(account, identifier, check=False)
        if not resolved["importable"]:
            raise ApiError("only files of the raw sources can be imported")
        if project and not self.store.project(account, project):
            raise ApiError("no such training", 404)
        source = resolved["local"]
        new = new_id("d")
        folder = self.dataset_folder(account, new)

        title = name or Path(source).stem

        def work():
            folder.mkdir(parents=True)
            sha256, size = datasets.copy_with_digest(source, folder / datasets.DATA_FILE)
            return self.write_dataset(account, new, title, folder, sha256, size,
                                      {"type": "import", "path": f"/sources/{resolved['item']['name']}"})
        try:
            return self.register_dataset(account, new, project, title, await asyncio.to_thread(work))
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            self.store.db.execute("DELETE FROM datasets WHERE id = ?", (new,))
            raise

    # --- Dataset sources: the subfolders of /sources and uploaded archive sources (RUI-5, RUI-15) ---
    def uploads_root(self) -> Path:
        return Path(self.settings.datasets) / "uploads"

    def source_folder_path(self, name: str) -> tuple[Path, str]:
        """The folder and storage location of a dataset source: uploaded volume sources first, then /sources."""
        if not isinstance(name, str) or not jobs.SOURCE_NAME.fullmatch(name) or name.endswith((" ", ".")) or ".." in name:
            raise ApiError("source must be a plain source folder name")
        for root, storage in ((self.uploads_root(), "upload"), (Path(self.settings.sources), "host")):
            folder = root / name
            if folder.is_dir() and not folder.is_symlink():
                return folder, storage
        raise ApiError("no such dataset source", 404)

    def source_folders(self) -> list[dict]:
        """`{name, files, size, types, mode, truncated, storage}` of each plain source subfolder: `import` when it
        holds only JSONL files, else `prepare`. Links are never followed, so a folder cannot reach outside its root."""
        found = []
        roots = [(Path(self.settings.sources), "Host folder"), (self.uploads_root(), "Docker volume")]
        folders = [folder for root, storage in roots if root.is_dir() for folder in real_dirs(root, jobs.SOURCE_NAME)]
        for folder in folders:
            storage = "Docker volume" if folder.parent == self.uploads_root() else "Host folder"
            count, size, types, only_jsonl, truncated = 0, 0, {}, True, False
            for root, folders, names in os.walk(folder, followlinks=False):
                folders[:] = sorted(name for name in folders if not name.startswith("."))
                for name in names:
                    path = Path(root, name)
                    if name.startswith(".") or path.is_symlink() or not path.is_file():
                        continue
                    count += 1
                    ending = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                    types[ending or "none"] = types.get(ending or "none", 0) + 1
                    only_jsonl = only_jsonl and ending == "jsonl"
                    try:
                        size += path.stat().st_size
                    except OSError:
                        pass
                if count >= MAX_SOURCE_FILES:
                    truncated = True
                    break
            top = dict(sorted(types.items(), key=lambda item: (-item[1], item[0]))[:8])
            found.append({"name": folder.name, "files": count, "size": size, "types": top, "truncated": truncated,
                          "mode": "import" if only_jsonl and count else "prepare", "storage": storage})
        return found

    def source_folder(self, name: str) -> dict:
        found = next((item for item in self.source_folders() if item["name"] == name), None)
        if not found:
            raise ApiError("no such dataset source", 404)
        return found

    async def import_source(self, account: str, name: str, project: str | None, title: str | None = None) -> dict:
        """Validate and concatenate the JSONL files of a source folder into one dataset of the account, with its SHA-256."""
        folder = await asyncio.to_thread(self.source_folder, name)
        root, storage = await asyncio.to_thread(self.source_folder_path, name)
        if folder["mode"] != "import":
            raise ApiError("this source holds other files than JSONL: prepare it instead")
        if project and not self.store.project(account, project):
            raise ApiError("no such training", 404)
        found = sorted(path for path in root.rglob("*.jsonl")
                       if not path.is_symlink() and path.is_file() and not any(part.startswith(".") for part in path.relative_to(
                           root).parts))
        new = new_id("d")
        folder_path = self.dataset_folder(account, new)
        title = title or name

        def work():
            folder_path.mkdir(parents=True)
            sha256, size = datasets.concat_with_digest(found, folder_path / datasets.DATA_FILE)
            return self.write_dataset(account, new, title, folder_path, sha256, size,
                                      {"type": "import", "path": f"/datasets/uploads/{name}" if storage == "upload" else f"/sources/{name}"})
        try:
            return self.register_dataset(account, new, project, title, await asyncio.to_thread(work))
        except BaseException:
            shutil.rmtree(folder_path, ignore_errors=True)
            self.store.db.execute("DELETE FROM datasets WHERE id = ?", (new,))
            raise

    async def finish_prepare(self, run: dict, status: str) -> None:
        """A prepare job ended: a successful one becomes a dataset of the account (validated, with its SHA-256); any
        other leaves no dataset folder behind. The worker writes report.json last, so it marks a complete output."""
        account, identifier = run["account"], run["datasets"][0]
        folder = self.dataset_folder(account, identifier)
        if status != "succeeded" or not (folder / "report.json").is_file():
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
            return
        if self.store.dataset(account, identifier):
            return
        title = (run["arguments"] or {}).get("name") or f"{run['repository']} (prepared)"

        def work():
            sha256, size = datasets.file_digest(folder / datasets.DATA_FILE)
            return self.write_dataset(account, identifier, title, folder, sha256, size,
                                      {"type": "prepare", "path": (f"/datasets/uploads/{run['repository']}"
                                                                   if (run["arguments"] or {}).get("source_volume")
                                                                   else f"/sources/{run['repository']}")})
        self.register_dataset(account, identifier, (run["arguments"] or {}).get("project"), title,
                              await asyncio.to_thread(work))

    async def finish_generate(self, run: dict, status: str) -> None:
        """A generate job ended: its messages JSONL becomes a dataset when complete, otherwise its folder is removed."""
        account = run["account"]
        arguments = run.get("arguments") or {}
        identifier = arguments.get("dataset")
        if not isinstance(identifier, str):
            return
        folder = self.dataset_folder(account, identifier)
        if status != "succeeded" or not (folder / "report.json").is_file():
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
            return
        if self.store.dataset(account, identifier):
            return
        title = arguments.get("name") or f"{run.get('repository') or 'dataset'} (messages)"
        origin = {"type": "generate", "path": arguments.get("source_path") or arguments.get("source") or "",
                  "model": run.get("model"), "engine": arguments.get("engine"), "source": arguments.get("source")}

        def work():
            sha256, size = datasets.file_digest(folder / datasets.DATA_FILE)
            return self.write_dataset(account, identifier, title, folder, sha256, size, origin)
        self.register_dataset(account, identifier, arguments.get("project"), title,
                              await asyncio.to_thread(work))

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

    def log_eta(self, folder: Path) -> float | None:
        """Seconds left in a training run from the newest metric with a step speed, or None."""
        try:
            with files.open_binary(folder / "train.log") as stream:
                stream.seek(0, os.SEEK_END)
                stream.seek(max(0, stream.tell() - TAIL_BYTES))
                text = stream.read().decode("utf-8", "replace")
        except OSError:
            return None
        return metrics.eta_from_log(text)

    def dataset_name(self, account: str, identifier: str) -> str:
        """The name that a run shows for a dataset; the id when the dataset is gone."""
        record = self.store.dataset(account, identifier)
        return record["name"] if record else (self.sources().get(identifier) or {}).get("name", identifier)

    def run_item(self, run: dict, *, detail: bool = True) -> dict:
        shown_project = run["project"] if run["project"] and self.store.project(run["account"], run["project"]) else None
        item = {"id": run["id"], "project": shown_project, "type": run["type"], "recipe": run["recipe"],
                "recipe_version": run.get("recipe_version"),
                "title": run["title"], "model": run["model"], "status": run["status"],
                "datasets": [{"id": i, "name": self.dataset_name(run["account"], i)} for i in run["datasets"] or []],
                "progress": run["progress"], "last_loss": run["last_loss"], "attempts": len(run["attempts"]),
                "attempt_list": run["attempts"], "autobatch": run["autobatch"], "error": run["error"],
                "created": run["created"], "finished": run["finished"]}
        if run["type"] in NO_FOLDER:
            item.update(kind=run["kind"], repository=run["repository"], checkpoints=[])
            # RUI-17, G4: export and promotion runs show the chosen model name and checkpoint of their arguments.
            if run["type"] in (jobs.EXPORT_TYPE, jobs.PROMOTE_TYPE):
                arguments = run.get("arguments") or {}
                item.update(name=arguments.get("name"), checkpoint=arguments.get("checkpoint"),
                            source_model=arguments.get("model"))
            if run["status"] in ACTIVE and self.phases.get(run["id"]):
                item["phase"] = self.phases[run["id"]]
            if run["status"] in ACTIVE and self.failures.get(run["id"]):
                item.update(self.failures[run["id"]])
            return item
        folder = self.run_folder(run["account"], run["project"], run["id"])
        if run["status"] in ACTIVE:
            progress, loss = self.log_state(folder)
            item["progress"], item["last_loss"] = progress if progress is not None else run["progress"], loss if loss is not None else run["last_loss"]
            if run["type"] not in NO_FOLDER:
                item["eta"] = self.log_eta(folder)
        if run["status"] not in ACTIVE and not folder.is_dir():
            item["status"] = "missing"
        item["checkpoints"] = ([{k: v for k, v in c.items()} for c in self.checkpoints(run["account"], run)]
                               if detail else [])
        return item

    def stage(self, account: str, project: dict) -> tuple[str, str]:
        """The training's stage and a sentence for what to do next, from its visible datasets, runs and checkpoints."""
        valid = [d for d in self.store.datasets(account, project["id"]) if d["valid"]]
        hidden = self.store.hidden_runs(project["id"])
        runs = [r for r in self.store.runs(account, project["id"]) if r["id"] not in hidden["train"]]
        if not valid:
            return "data", "Upload a dataset (JSONL with messages, query and response, or text) to start."
        # RUI-17: export jobs have no checkpoints and do not move the training's stage.
        training = [r for r in runs if r["type"] not in NO_FOLDER]
        if any(r["status"] in ACTIVE for r in training):
            return "train", "Training is running; watch the loss on its run page."
        succeeded = [r for r in training if r["status"] == "succeeded"]
        if not succeeded:
            last = training[-1] if training else None
            if last and last["status"] in ("failed", "cancelled"):
                return "train", "The last training step did not finish; repeat it or add another step."
            return "train", "Choose a base model and start a training step."
        visible = [r for r in succeeded if r["id"] not in hidden["evaluate"]]
        evaluated = [c for r in visible for c in self.checkpoints(account, r) if c["eval"]]
        if not evaluated:
            if not visible:
                return "train", "Choose a base model and start a training step."
            return "evaluate", ("Training finished without evaluation: add a validation split (split_dataset_ratio) "
                                "in a new step, or test the checkpoint by exporting it.")
        return "release", "Compare the checkpoints' evaluation, then export the best checkpoint as a chat model."

    def project_item(self, account: str, project: dict, *, detail: bool = True) -> dict:
        stage, nxt = self.stage(account, project)
        item = {"id": project["id"], "name": project["name"], "description": project["description"],
                "created": project["created"], "stage": stage, "next": nxt}
        if detail:
            item["datasets"] = [self.dataset_item(account, d) for d in self.store.datasets(account, project["id"])]
            item["runs"] = [self.run_item(r, detail=False) for r in self.store.runs(account, project["id"])]
            item["hidden"] = self.store.hidden_runs(project["id"])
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
            raise ApiError("no such training", 404)
        if not recipe:
            raise ApiError("no such recipe", 404)
        overrides = dict(body.get("overrides") or {})
        effective_rlhf = recipe["defaults"].get("rlhf_type")
        if "rlhf_type" in overrides and isinstance(overrides["rlhf_type"], str):
            effective_rlhf = overrides["rlhf_type"]
        await self.model_types()
        model = None
        resolved, paths, ids = [], [], []
        try:
            model = self.resolve_model(account, body.get("model"))
        except ApiError as exc:
            errors.append(str(exc))
        chosen = body.get("datasets")
        if not isinstance(chosen, list) or not 0 < len(chosen) <= MAX_DATASETS \
                or not all(isinstance(i, str) for i in chosen) or len(set(chosen)) != len(chosen):
            raise ApiError(f"datasets must list 1 to {MAX_DATASETS} different dataset ids")
        for identifier in chosen:
            try:
                found = self.resolve_dataset(account, identifier, check=False)
                item = found["item"]
                if found["importable"]:
                    item = self.source_item(item["id"], self.sources()[item["id"]])
                if item["missing"]:
                    errors.append(f"dataset {item['name']} is missing: its files are gone")
                elif not item["valid"]:
                    errors.append(f"dataset {item['name']} has errors: {item['errors'][0]}")
                elif reason := datasets.command_accepts(recipe["command"], item["format"], effective_rlhf):
                    errors.append(f"dataset {item['name']}: {reason}")
                resolved.append(found)
                ids.append(identifier)
                paths.append(found["path"] or f"/datasets/accounts/{IMPORTED}{len(paths)}/{datasets.DATA_FILE}")
            except ApiError as exc:
                errors.append(str(exc))
        if len(set(paths)) != len(paths):
            errors.append("choose each dataset only once")
        evaluation = {}
        if body.get("val_dataset"):
            if str(body["val_dataset"]) in chosen:
                errors.append("the validation dataset must not be one of the training datasets")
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
        plan = row_tokens = None
        if model:
            try:
                counts = [await asyncio.to_thread(datasets.row_tokens, found["local"]) for found in resolved]
                # The longest row of any chosen dataset bounds the sample; a dataset that cannot be read gives no bound.
                row_tokens = max(counts) if counts and None not in counts else None
                info = autobatch.read_model_info(model["folder"])
                plan = autobatch.plan(
                    info, method="full" if arguments.get("tuner_type") == "full" else "lora",
                    dtype=str(arguments.get("torch_dtype") or ("float32" if gpus["mode"] == "cpu" else info.dtype)),
                    max_length=int(arguments.get("max_length") or 2048),
                    checkpointing=bool(arguments.get("gradient_checkpointing", True)), global_batch=global_batch,
                    gpus=gpus["gpus"], lora_rank=int(arguments.get("lora_rank") or 8), overrides=batch_overrides,
                    row_tokens=row_tokens, quant_bits=autobatch.quantization_bits(arguments),
                    packing=bool(arguments.get("packing")))
                arguments.update(per_device_train_batch_size=plan["per_device_batch"],
                                 gradient_accumulation_steps=plan["grad_accum"])
            except (ValueError, OSError, TypeError) as exc:
                errors.append(f"cannot estimate the batch size: {exc}")
        shown = {**arguments, **({"model": model["model"]} if model else {}),
                 **({"dataset": paths} if paths else {}), "output_dir": "/out"}
        result = {"arguments": shown, "yaml": jobs.to_yaml(shown), "autobatch": plan, "errors": errors, "job": None}
        if not errors and plan:
            result["job"] = {
                "account": account, "project": project["id"], "type": f"train-{recipe['command']}",
                "recipe": recipe["id"], "recipe_version": recipe.get("version", 1),
                "model": model["model"], "datasets": paths, "arguments": arguments, "gpus": None,
                "source": model["source"],
                "autobatch": {"auto": True, "global_batch": global_batch, "model": info.to_dict(), "row_tokens": row_tokens,
                              **batch_overrides}}
            result["recipe"], result["model_path"], result["dataset_ids"] = recipe, body["model"], ids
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
    if luntu.guard is None:
        luntu.guard = control.Guard(settings.guard_url, settings.guard_key_file)
    command_guard = luntu.guard

    @web.middleware
    async def authenticate(request, handler):
        if request.path == HEALTH_PATH:
            return web.json_response({"ok": True})

        def api_error(payload, status):
            return web.json_response(payload, status=status, headers={
                "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

        account = signing.verified_account(luntu.signing_key, request.headers)
        if account is None:
            return api_error({"error": "sign in again: the account header is missing or invalid"}, 401)
        request["account"] = account
        token = control.actor_token.set(request.headers.get(ACTOR_HEADER))
        try:
            # CTL-14: while an export replaces the volumes, nothing is read or written. The gate answers the status itself.
            if luntu.paused is not None and request.path.startswith("/api/"):
                return api_error({"error": "Luntu is paused while an export is restored.",
                                  "restoring": {"title": luntu.paused.get("title"),
                                                "progress": luntu.paused.get("progress")}}, 503)
            luntu.busy += 1
            try:
                if request.path.startswith("/api/") and not control.local_permission_exempt(request.path):
                    status, me = await command_guard.call("GET", "/me", account=account)
                    if status != 200:
                        if status >= 500:
                            raise control.GuardUnavailable(f"the command guard answered {status}")
                        error = me if isinstance(me, dict) else {"error": f"the command guard answered {status}"}
                        return api_error(error, status)
                    if not isinstance(me, dict):
                        raise control.GuardUnavailable("the command guard answered an invalid account")
                    if me.get("blocked"):
                        return api_error({"error": "this account is blocked"}, 403)
                    required = control.research_permission(request.method, request.path)
                    if not control.allowed(me.get("permissions"), required):
                        missing = "r.view" if required == "read" else required
                        return api_error({"error": f'This account lacks the permission "{missing}".'}, 403)
                    request["me"] = me
                response = await handler(request)
            except ApiError as exc:
                return web.json_response({"error": str(exc), **exc.extra}, status=exc.status)
            except RunnerUnavailable as exc:
                return web.json_response({"error": str(exc)}, status=502)
            except control.GuardUnavailable as exc:
                return web.json_response({"error": str(exc)}, status=502)
            except web.HTTPException as exc:
                if request.path.startswith("/api/"):
                    return web.json_response({"error": exc.reason}, status=exc.status)
                raise
            finally:
                luntu.busy -= 1
        finally:
            control.actor_token.reset(token)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def requester_admin(request) -> bool:
        me = request.get("me")
        permissions = me.get("permissions") if isinstance(me, dict) else None
        return isinstance(permissions, list) and "x.users" in permissions

    def refuse_export(checked: dict, name: str) -> None:
        if checked.get("exists") and not checked.get("replaceable"):
            reason = checked.get("reason")
            if reason == "kept":
                fail(f"{name} is a kept version and cannot be replaced: choose another name", 409)
            if reason == "account":
                fail(f"{name} belongs to another research account: choose another name", 409)
            fail(f"Ollama already has {name} from another source: choose another name", 409)

    async def body(request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            fail("the body is not JSON")
        if not isinstance(data, dict):
            fail("the body must be an object")
        return data

    async def proxy_json(request):
        raw = await request.read()
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except ValueError:
            fail("the body is not JSON")

    async def guard_proxy(request, method: str, path: str, *, with_body: bool = False):
        payload = await proxy_json(request) if with_body else None
        try:
            status, answer = await command_guard.call(
                method, path, account=request["account"], body=payload, query=request.query_string or None)
        except control.GuardUnavailable as exc:
            raise ApiError(str(exc), 502) from exc
        if status == 204:
            return web.Response(status=204)
        if not isinstance(answer, (dict, list)):
            answer = {"error": f"the command guard answered {status}"}
        return web.json_response(answer, status=status)

    def add_proxy(method: str, api_path: str, guard_path: str, *, with_body: bool = False):
        async def handler(request):
            target = guard_path
            if "{" in target:
                target = target.format(**{key: quote(value, safe="") for key, value in request.match_info.items()})
            return await guard_proxy(request, method, target, with_body=with_body)
        getattr(routes, method.lower())(api_path)(handler)

    def own_project(request) -> dict:
        project = store.project(request["account"], request.match_info["id"])
        if not project:
            fail("no such training", 404)
        return project

    def own_run(request) -> dict:
        run = store.run(request["account"], request.match_info["id"])
        if not run:
            fail("no such run", 404)
        return run

    @routes.get("/api/me")
    async def me(request):
        try:
            status, answer = await command_guard.call("GET", "/me", account=request["account"])
        except control.GuardUnavailable as exc:
            raise ApiError(str(exc), 502) from exc
        if status != 200:
            if status >= 500:
                raise ApiError(f"the command guard answered {status}", 502)
            return web.json_response(
                answer if isinstance(answer, dict) else {"error": f"the command guard answered {status}"}, status=status)
        if not isinstance(answer, dict):
            raise ApiError("the command guard answered an invalid account", 502)
        if answer.get("blocked"):
            raise ApiError("this account is blocked", 403)
        return web.json_response({
            "account": answer.get("account") or answer.get("id") or request["account"],
            "name": answer.get("name"),
            "permissions": answer.get("permissions") if isinstance(answer.get("permissions"), list) else [],
            "role": answer.get("role"),
        })

    # --- Control center: accounts, permissions, the System API and typed commands go to luntu-guard (CTL-2, CTL-10).
    add_proxy("POST", "/api/me/password", "/me/password", with_body=True)
    add_proxy("GET", "/api/permissions", "/permissions")
    add_proxy("GET", "/api/accounts", "/accounts")
    add_proxy("POST", "/api/accounts", "/accounts", with_body=True)
    add_proxy("POST", "/api/accounts/{id}", "/accounts/{id}", with_body=True)
    add_proxy("POST", "/api/accounts/{id}/password", "/accounts/{id}/password", with_body=True)
    add_proxy("DELETE", "/api/accounts/{id}", "/accounts/{id}")
    add_proxy("GET", "/api/system/summary", "/system/summary")
    add_proxy("POST", "/api/system/commands/preview", "/system/commands/preview", with_body=True)
    add_proxy("POST", "/api/system/commands", "/system/commands", with_body=True)
    add_proxy("GET", "/api/system/commands", "/system/commands")
    add_proxy("GET", "/api/system/commands/{id}", "/system/commands/{id}")
    add_proxy("GET", "/api/system/overview", "/system/overview")
    add_proxy("GET", "/api/system/config", "/system/config")
    add_proxy("POST", "/api/system/config/check", "/system/config/check", with_body=True)
    add_proxy("GET", "/api/system/images", "/system/images")
    add_proxy("GET", "/api/system/images/leftovers", "/system/images/leftovers")
    add_proxy("POST", "/api/system/images/digest", "/system/images/digest", with_body=True)
    add_proxy("GET", "/api/system/volumes", "/system/volumes")
    add_proxy("GET", "/api/system/secrets", "/system/secrets")
    add_proxy("POST", "/api/system/secrets/{id}/show", "/system/secrets/{id}/show", with_body=True)
    add_proxy("GET", "/api/system/models", "/system/models")
    add_proxy("GET", "/api/system/exports", "/system/exports")
    add_proxy("GET", "/api/system/backups", "/system/backups")
    add_proxy("GET", "/api/system/backups/parts", "/system/backups/parts")
    add_proxy("GET", "/api/system/backups/inspect", "/system/backups/inspect")

    @routes.get("/api/settings")
    async def get_settings(request):
        return web.json_response({"online": settings.online, "prepare": settings.prepare,
                                  "sources": Path(settings.sources).is_dir()})

    @routes.get("/api/projects")
    async def list_projects(request):
        return web.json_response([luntu.project_item(request["account"], p, detail=False) | {"datasets": [], "runs": []}
                                  for p in store.projects(request["account"])])

    @routes.post("/api/projects")
    async def create_project(request):
        data = await body(request)
        name, description = data.get("name"), data.get("description") or ""
        if not isinstance(name, str) or not NAME_TEXT.fullmatch(name.strip()) or not isinstance(description, str) or len(description) > 2000:
            fail("a training needs a name of up to 80 characters")
        if store.project_by_name(request["account"], name.strip()):
            fail("you already have a training with this name")
        project = store.create_project(request["account"], name.strip(), description)
        return web.json_response(luntu.project_item(request["account"], project), status=201)

    @routes.get("/api/projects/{id}")
    async def get_project(request):
        return web.json_response(luntu.project_item(request["account"], own_project(request)))

    @routes.post("/api/projects/{id}/rename")
    async def rename_project(request):
        account, project = request["account"], own_project(request)
        data = await body(request)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            fail("a training needs a name of up to 80 characters")
        name = name.strip()
        other = store.project_by_name(account, name)
        if other and other["id"] != project["id"]:
            fail("you already have a training with this name", 409)
        description = data.get("description", project["description"])
        if description is not None and not isinstance(description, str):
            fail("the description must be text")
        updated = store.rename_project(account, project["id"], name, description)
        return web.json_response(luntu.project_item(account, updated))

    @routes.delete("/api/projects/{id}")
    async def delete_project(request):
        account = request["account"]
        project = own_project(request)
        if any(r["status"] in ACTIVE for r in store.runs(account, project["id"])):
            fail("the training has a running job; cancel it first", 409)
        store.delete_project(account, project["id"])
        return web.json_response({"deleted": project["id"]})

    @routes.get("/api/models")
    async def list_models(request):
        luntu.start_detection()
        return web.json_response({"models": luntu.model_list(), "checkpoints": luntu.checkpoints(request["account"])})

    @routes.get("/api/ollama/models")
    async def ollama_models(request):
        ollama, error = await luntu.ollama_models()
        return web.json_response({"models": ollama, "error": error})

    @routes.post("/api/models/rename")
    async def rename_research_model(request):
        data = await body(request)
        entry = luntu.workspace_model(data.get("model"))
        name = data.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", name):
            fail("a model name must use letters, digits, dots, hyphens and underscores, up to 96 characters")
        old = entry["path"].removeprefix("/models/")
        new = f"hub/{name}" if old.startswith("hub/") else name
        if new == old:
            return web.json_response(entry)
        if any(item["path"] == f"/models/{new}" for item in luntu.model_list()):
            fail("a research model with this name already exists", 409)
        status, answer = await luntu.runner.call("POST", "/models/rename", {"old": old, "new": new})
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 502 if status != 400 else 400)
        updated = next((item for item in luntu.model_list() if item["path"] == f"/models/{new}"), None)
        return web.json_response(updated or {"path": f"/models/{new}", "name": new})

    @routes.post("/api/models/export/check")
    async def model_export_check(request):
        data = await body(request)
        entry = luntu.workspace_model(data.get("model"))
        raw = data.get("name")
        name = entry["export_name"] if raw is None or raw == "" else raw
        normalized = jobs.export_name(name)
        if normalized is None:
            fail("the model name must use lowercase letters, digits, dots, hyphens and underscores, with an optional :tag")
        checked = await luntu.check_export(normalized, account=request["account"], admin=requester_admin(request))
        return web.json_response({"model": entry["path"], **checked})

    @routes.post("/api/models/export")
    async def model_export(request):
        data = await body(request)
        entry = luntu.workspace_model(data.get("model"))
        raw = data.get("name")
        name = entry["export_name"] if raw is None or raw == "" else raw
        normalized = jobs.export_name(name)
        if normalized is None:
            fail("the model name must use lowercase letters, digits, dots, hyphens and underscores, with an optional :tag")
        checked = await luntu.check_export(normalized, account=request["account"], admin=requester_admin(request))
        refuse_export(checked, normalized)
        options = export_options(data, allow_template=False)
        run_id = new_id("r")
        luntu.submitting.add(run_id)
        store.add_run(request["account"], {
            "id": run_id, "project": None, "type": jobs.EXPORT_TYPE, "recipe": None,
            "title": f"Export {normalized}", "model": entry["path"], "datasets": [], "kind": "export",
            "repository": None,
            "arguments": {"name": normalized, "model": entry["path"],
                          "source_model": entry["path"].rsplit("/", 1)[-1], **options}})
        admin_override = (requester_admin(request) and isinstance(checked.get("owner"), str) and bool(checked["owner"])
                          and checked["owner"] != request["account"])
        try:
            await submit(request["account"], {"id": run_id},
                         {"id": run_id, "account": request["account"], "type": jobs.EXPORT_TYPE,
                          "model": entry["path"], "name": normalized, **options,
                          **({"admin": True} if admin_override else {})}, None)
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response(luntu.run_item(store.run(request["account"], run_id)), status=201)

    @routes.post("/api/models/promote")
    async def model_promote(request):
        account = request["account"]
        data = await body(request)
        run_id = data.get("run_id")
        run = store.run(account, run_id) if isinstance(run_id, str) else None
        if run is None:
            fail("no such training step", 404)
        checkpoint_path = data.get("checkpoint")
        checkpoint = next((c for c in luntu.checkpoints(account, run) if c["path"] == checkpoint_path), None)
        if checkpoint is None:
            fail("checkpoint is not one of this training step's checkpoints", 404)
        raw = data.get("name")
        name = raw.strip().lower() if isinstance(raw, str) else ""
        if not jobs.RESEARCH_NAME.fullmatch(name) or name == "hub":
            fail("the research model name must use lowercase letters, digits, dots, hyphens and underscores (up to 64 characters)")
        models_root = Path(settings.models)
        target = models_root / name
        if os.path.lexists(target):
            fail(f"research model {name} already exists: choose another name", 409)
        active = [r for r in store.runs(account) if r["type"] == jobs.PROMOTE_TYPE and r["status"] in ACTIVE]
        if any((r.get("arguments") or {}).get("name") == name for r in active):
            fail(f"a job is already creating research model {name}", 409)
        relative = checkpoint["path"].removeprefix("/runs/")
        run_id = new_id("r")
        luntu.submitting.add(run_id)
        store.add_run(account, {
            "id": run_id, "project": run.get("project"), "type": jobs.PROMOTE_TYPE, "recipe": None,
            "title": f"Create model {name}", "model": f"/models/{name}", "datasets": [], "kind": "promote",
            "repository": None,
            "arguments": {"name": name, "checkpoint": relative, "source_run": run["id"],
                          "source_model": run.get("model")}})
        try:
            await submit(account, {"id": run_id},
                         {"id": run_id, "account": account, "type": jobs.PROMOTE_TYPE,
                          "checkpoint": relative, "name": name}, None)
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response(luntu.run_item(store.run(account, run_id)), status=201)

    def evaluation_row(row: dict) -> dict | None:
        """A question/answer row from a messages or query-response training row."""
        messages = row.get("messages") or row.get("conversations")
        if isinstance(messages, list):
            pairs = [(item.get("role") or item.get("from"), item.get("content") or item.get("value"))
                     for item in messages if isinstance(item, dict)]
            answers = [text for role, text in pairs if role in ("assistant", "gpt", "bot")
                       and isinstance(text, str) and text.strip()]
            questions = [text for role, text in pairs if role in ("user", "human")
                         and isinstance(text, str) and text.strip()]
            if answers and questions:
                return {"question": questions[-1], "answer": answers[-1]}
            return None
        query = next((row[key] for key in ("query", "prompt", "input", "instruction", "question", "problem")
                      if key in row), None)
        response = next((row[key] for key in ("response", "answer", "output", "solution", "completion")
                         if key in row), None)
        if isinstance(query, str) and query.strip() and isinstance(response, str) and response.strip():
            return {"question": query, "answer": response}
        return None

    def evaluation_dataset(account: str, data: dict, folder: Path) -> tuple[str, str]:
        """Write normalized dataset.jsonl in the evaluation folder; return its name and mode (`qa` or `text`)."""
        dataset_id, prompts = data.get("dataset_id"), data.get("prompts")
        if isinstance(dataset_id, str) and dataset_id:
            resolved = luntu.resolve_dataset(account, dataset_id, check=False)
            if resolved["importable"]:
                raise ApiError(f"import {resolved['item']['name']} first: evaluation runs on a dataset file")
            item = resolved["item"]
            local = resolved["local"]
            if item.get("missing") or not local.is_file():
                raise ApiError(f"dataset {item['name']} is missing: its file is gone")
            if not item.get("valid"):
                raise ApiError(f"dataset {item['name']} has errors: {(item.get('errors') or ['invalid data'])[0]}")
            fmt = item.get("format")
            # Rows end at "\n" alone: str.splitlines() would also split at U+2028, which JSON strings may hold.
            if fmt == "text":
                rows = []
                for number, line in enumerate(local.read_text(encoding="utf-8").split("\n"), 1):
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        record = None
                    if not isinstance(record, dict) or not isinstance(record.get("text"), str) or not record["text"].strip():
                        raise ApiError(f"dataset {item['name']} line {number} needs a non-empty text field")
                    rows.append({"text": record["text"]})
                if not rows:
                    raise ApiError(f"dataset {item['name']} has no text rows to evaluate")
                (folder / "dataset.jsonl").write_text(
                    "\n".join(json.dumps(record, ensure_ascii=False) for record in rows) + "\n", encoding="utf-8")
                return item["name"], "text"
            if fmt in ("messages", "query-response"):
                rows, skipped = [], 0
                for line in local.read_text(encoding="utf-8").split("\n"):
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        record = None
                    converted = evaluation_row(record) if isinstance(record, dict) else None
                    if converted:
                        rows.append(converted)
                    else:
                        skipped += 1
                if not rows:
                    raise ApiError(f"dataset {item['name']} has no rows with a question and an answer for evaluation")
                (folder / "dataset.jsonl").write_text(
                    "\n".join(json.dumps(record, ensure_ascii=False) for record in rows) + "\n", encoding="utf-8")
                return item["name"], "qa"
            raise ApiError("evaluation needs a text (PT), messages or query-response dataset")
        if isinstance(prompts, str) and prompts.strip():
            records = []
            for number, line in enumerate(prompts.split("\n"), 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    if line.startswith("{"):
                        record = json.loads(line)
                    elif "|" in line:
                        question, answer = line.split("|", 1)
                        record = {"question": question.strip(), "answer": answer.strip()}
                    else:
                        record = None
                except ValueError:
                    record = None
                converted = evaluation_row(record) if isinstance(record, dict) else None
                if converted is None:
                    raise ApiError(f"prompts line {number} needs question | answer or a JSON object with both fields")
                records.append(converted)
            if not records:
                raise ApiError("prompts hold no question and answer lines")
            (folder / "dataset.jsonl").write_text(
                "\n".join(json.dumps(item) for item in records) + "\n", encoding="utf-8")
            return "prompts", "qa"
        raise ApiError("choose a dataset or provide question | answer prompts")

    @routes.post("/api/checkpoints/evaluate")
    async def evaluate_checkpoint(request):
        account = request["account"]
        data = await body(request)
        target_model = data.get("model")
        run_id = data.get("run_id")
        if isinstance(target_model, str) and target_model:
            if not jobs.MODEL_PATH.fullmatch(target_model):
                fail("model must be /models/NAME or /models/hub/NAME", 400)
            luntu.resolve_model(account, target_model)
            target_kind, run, checkpoint = "model", None, None
            default_models = ["model", "base"]
        else:
            if target_model not in (None, ""):
                fail("model must be /models/NAME or /models/hub/NAME", 400)
            run = store.run(account, run_id) if isinstance(run_id, str) else None
            if run is None:
                fail("no such training step", 404)
            checkpoint_path = data.get("checkpoint")
            checkpoint = next((c for c in luntu.checkpoints(account, run) if c["path"] == checkpoint_path), None)
            if checkpoint is None:
                fail("checkpoint is not one of this training step's checkpoints", 404)
            target_kind, target_model = "checkpoint", None
            default_models = ["checkpoint", "base"]
        models = data.get("models", default_models)
        allowed = {"checkpoint", "base"} if target_kind == "checkpoint" else {"model", "base"}
        if not isinstance(models, list) or not 1 <= len(models) <= 2 or len(set(models)) != len(models) \
                or any(item not in allowed for item in models):
            fail("models must list " + " or ".join(sorted(allowed)) + " (up to both)", 400)
        limit = data.get("limit")
        if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or not 0 < limit <= 10000):
            fail("limit must be a positive number of samples up to 10000", 400)
        base_model = data.get("base_model") or None
        if base_model is not None:
            if not isinstance(base_model, str) or not jobs.MODEL_PATH.fullmatch(base_model):
                fail("base_model must be /models/NAME or /models/hub/NAME", 400)
            luntu.resolve_model(account, base_model)
        elif target_kind == "checkpoint":
            arguments = luntu.checkpoint_arguments(checkpoint)
            model = arguments.get("model")
            base_model = model if isinstance(model, str) and jobs.MODEL_PATH.fullmatch(model) else None
            if base_model is None:
                name = luntu.export_source_model(checkpoint)
                base_model = f"/models/{name}" if name and jobs.MODEL_PATH.fullmatch(f"/models/{name}") else None
        if "base" in models and base_model is None:
            fail("choose a base research model to evaluate" if target_kind == "model"
                 else "this checkpoint names no base research model to evaluate", 400)
        eval_id = new_id("r")
        folder = luntu.evaluation_folder(eval_id)
        luntu.submitting.add(eval_id)
        try:
            try:
                folder.mkdir(parents=True)
                dataset_name, mode = evaluation_dataset(account, data, folder)
            except OSError as exc:
                shutil.rmtree(folder, ignore_errors=True)
                fail(f"cannot prepare the evaluation folder: {exc}", 500)
            job = {"id": eval_id, "account": account, "type": jobs.EVALUATE_TYPE, "target_kind": target_kind,
                   "checkpoint": checkpoint["path"].removeprefix("/runs/") if checkpoint else None,
                   "model": target_model, "base_model": base_model, "models": models, "mode": mode,
                   "dataset_name": dataset_name}
            if limit is not None:
                job["limit"] = limit
            run_arguments = {"base_model": base_model, "models": models, "mode": mode, "dataset_name": dataset_name,
                             "limit": limit}
            if checkpoint:
                run_arguments.update(run_id=run["id"], checkpoint=job["checkpoint"])
            if target_model:
                run_arguments["model"] = target_model
            if isinstance(data.get("dataset_id"), str):
                run_arguments["dataset_id"] = data["dataset_id"]
            store.add_run(account, {
                "id": eval_id, "project": run.get("project") if run else None, "type": jobs.EVALUATE_TYPE,
                "recipe": None, "title": "Evaluate checkpoint" if checkpoint else "Evaluate model",
                "model": target_model or base_model, "datasets": [], "kind": "evaluate", "repository": None,
                "arguments": run_arguments})
            try:
                await submit(account, {"id": eval_id}, job, None)
            except BaseException:
                store.delete_run(eval_id)
                shutil.rmtree(folder, ignore_errors=True)
                raise
        finally:
            luntu.submitting.discard(eval_id)
        return web.json_response(luntu.run_item(store.run(account, eval_id)), status=201)

    @routes.post("/api/checkpoints/delete")
    async def delete_checkpoint(request):
        account = request["account"]
        data = await body(request)
        path = data.get("path")
        checkpoint = next((c for c in luntu.checkpoints(account) if c["path"] == path), None)
        if checkpoint is None:
            fail("no such checkpoint", 404)
        relative = checkpoint["path"].removeprefix("/runs/")
        for run in store.runs(account):
            if run["status"] not in ACTIVE:
                continue
            arguments = run.get("arguments") or {}
            if arguments.get("checkpoint") == relative or run.get("model") == checkpoint["path"]:
                fail(f"checkpoint is in use by job {run['id']}; cancel it first", 409)
        folder = luntu.checkpoint_folder(checkpoint)
        runs_root = Path(luntu.settings.runs).resolve()
        resolved = folder.resolve()
        if folder.is_symlink() or not resolved.is_relative_to(runs_root) or not resolved.is_dir():
            fail("no such checkpoint", 404)
        try:
            await asyncio.to_thread(shutil.rmtree, resolved)
        except OSError as exc:
            fail(f"cannot delete the checkpoint: {exc}", 500)
        return web.json_response({"deleted": checkpoint["path"]})

    @routes.get("/api/evaluations")
    async def list_evaluations(request):
        account = request["account"]
        found = []
        for run in reversed(store.runs(account)):
            if run["type"] != jobs.EVALUATE_TYPE:
                continue
            result = None
            try:
                result = json.loads(files.read_text(luntu.evaluation_folder(run["id"]) / "result.json"))
            except (OSError, ValueError):
                pass
            item = luntu.run_item(run)
            item["result"] = result
            item["arguments"] = run.get("arguments") or {}
            found.append(item)
        return web.json_response(found)

    @routes.post("/api/ollama/delete")
    async def ollama_delete(request):
        data = await body(request)
        name = jobs.export_name(data.get("name"))
        if name is None:
            fail("the model name must be a valid Ollama model name")
        status, answer = await luntu.runner.call("POST", "/ollama/delete", {"name": name}, timeout=120)
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 502 if status != 400 else 400)
        return web.json_response(answer)

    @routes.post("/api/ollama/rename")
    async def ollama_rename(request):
        data = await body(request)
        name, new_name = jobs.export_name(data.get("name")), jobs.export_name(data.get("new"))
        if name is None or new_name is None:
            fail("the model names must be valid Ollama model names")
        status, answer = await luntu.runner.call("POST", "/ollama/rename",
                                                 {"name": name, "new": new_name}, timeout=180)
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 502 if status != 400 else 400)
        return web.json_response(answer)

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
        report = None if item["readonly"] or item["missing"] else read_record(resolved["local"].parent / "report.json")
        return web.json_response({**item, "sample": sample, **({"report": report} if report else {})})

    @routes.post("/api/datasets/{id}/generate")
    async def generate_dataset(request):
        """Create a messages dataset from a text dataset with an Ollama chat model or a research model."""
        account, source_id = request["account"], request.match_info["id"]
        data = await body(request)
        engine, model = data.get("engine"), data.get("model")
        project, title = data.get("project") or None, data.get("name")
        if title is not None and not (isinstance(title, str) and NAME_TEXT.fullmatch(title.strip())):
            fail("the dataset name must be up to 80 characters")
        if project and not store.project(account, project):
            fail("no such training", 404)
        if engine not in ("ollama", "swift"):
            fail("engine must be ollama or swift")
        resolved = luntu.resolve_dataset(account, source_id, check=False)
        item = resolved["item"]
        if resolved["importable"]:
            fail(f"import {item['name']} first: generation runs on a dataset file", 400)
        if item["missing"]:
            fail(f"dataset {item['name']} is missing: its file is gone", 400)
        if not item["valid"]:
            fail(f"dataset {item['name']} has errors: {item['errors'][0]}", 400)
        if item["format"] != "text":
            fail("generation needs a text dataset (PT JSONL with text rows)", 400)
        if engine == "ollama":
            if not isinstance(model, str) or not jobs.OLLAMA_NAME.fullmatch(model):
                fail("model must be a valid Ollama chat model name", 400)
        else:
            if not isinstance(model, str) or not jobs.MODEL_PATH.fullmatch(model):
                fail("model must be /models/NAME or /models/hub/NAME", 400)
            luntu.resolve_model(account, model)
        if any(r["type"] == jobs.GENERATE_TYPE and r["status"] in ACTIVE
               and (r.get("arguments") or {}).get("source") == source_id for r in store.runs(account)):
            fail("a generation from this dataset is already running", 409)
        run_id, dataset_id = new_id("r"), new_id("d")
        folder = luntu.dataset_folder(account, dataset_id)
        name = title.strip() if isinstance(title, str) and title.strip() else f"{item['name']} (messages)"
        luntu.submitting.add(run_id)
        store.add_run(account, {
            "id": run_id, "project": project, "type": jobs.GENERATE_TYPE, "recipe": None,
            "title": f"Generate messages from {item['name']}", "model": model, "datasets": [source_id],
            "kind": "generate", "repository": item["name"],
            "arguments": {"engine": engine, "model": model, "dataset": dataset_id, "source": source_id,
                          "source_path": resolved["path"], "name": name, "project": project}})
        try:
            await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=False)
            job = {"id": run_id, "account": account, "type": jobs.GENERATE_TYPE, "source": resolved["path"],
                   "dataset": dataset_id, "engine": engine, "model": model}
            await submit(account, {"id": run_id}, job, folder)
        except BaseException:
            store.delete_run(run_id)
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
            raise
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response({"id": run_id, "dataset": dataset_id}, status=201)

    @routes.post("/api/datasets/{id}/rename")
    async def rename_dataset(request):
        account, identifier = request["account"], request.match_info["id"]
        item = store.dataset(account, identifier)
        if item is None:
            fail("no such dataset", 404)
        data = await body(request)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            fail("a dataset needs a name of up to 80 characters")
        name = name.strip()
        if any(d["name"] == name and d["id"] != identifier for d in store.datasets(account)):
            fail("you already have a dataset with this name", 409)
        store.rename_dataset(account, identifier, name)
        folder = luntu.dataset_folder(account, identifier)
        record = folder / datasets.RECORD_FILE
        try:
            data = json.loads(files.read_text(record))
            data["name"] = name
            temporary = folder / f".{datasets.RECORD_FILE}.part"
            temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(temporary, record)
        except (OSError, ValueError):
            pass
        return web.json_response(luntu.dataset_item(account, store.dataset(account, identifier)))

    @routes.delete("/api/datasets/{id}")
    async def delete_dataset(request):
        account, identifier = request["account"], request.match_info["id"]
        if store.dataset(account, identifier) is None:
            fail("no such dataset", 404)
        if any(r["status"] in ACTIVE and (
                f"/datasets/accounts/{account}/{identifier}/" in json.dumps(r.get("arguments") or {})
                or (r["type"] == jobs.GENERATE_TYPE and (r.get("arguments") or {}).get("source") == identifier))
               for r in store.runs(account)):
            fail("a running training uses this dataset; cancel it first", 409)
        store.delete_dataset(account, identifier)
        shutil.rmtree(luntu.dataset_folder(account, identifier), ignore_errors=True)
        return web.json_response({"deleted": identifier})

    @routes.get("/api/sources")
    async def list_sources(request):
        items = await asyncio.to_thread(luntu.source_folders)
        latest = {}
        for run in store.runs(request["account"]):
            if run["type"] == "prepare":
                latest.setdefault(run["repository"], {
                    "run": run["id"], "status": run["status"],
                    **({"progress": run["progress"], "phase": luntu.phases.get(run["id"])}
                       if run["status"] in ACTIVE and run["progress"] is not None else {}),
                    **({"failed": luntu.failures[run["id"]]["failed"],
                        "failed_percent": luntu.failures[run["id"]]["failed_percent"],
                        "failed_total_percent": luntu.failures[run["id"]]["failed_total_percent"]}
                       if run["status"] in ACTIVE and luntu.failures.get(run["id"]) else {})})
        return web.json_response([{**item, "prepared": latest.get(item["name"])} for item in items])

    async def stage_host_file(account: str, raw) -> tuple[Path, str, bool]:
        """Copy a host path through the guard into the shared state volume; return the staged file, name and cleanup."""
        if not isinstance(raw, str) or not raw.strip():
            fail("a host path is required")
        host = Path(raw)
        if not host.is_absolute():
            fail("the host path must be absolute")
        if luntu.guard is not None:
            try:
                status, answer = await luntu.guard.call("POST", "/host/file", account=account,
                                                        body={"path": raw}, timeout=300)
            except control.GuardUnavailable as exc:
                fail(str(exc), 503)
            if status != 200:
                message = answer.get("error") if isinstance(answer, dict) else None
                fail(message or "cannot read the host path", status if 400 <= status < 500 else 502)
            key = answer.get("key") if isinstance(answer, dict) else None
            if not isinstance(key, str) or not key:
                fail("the command guard returned no staged file", 502)
            staged = Path(settings.state) / key
            if not staged.is_file():
                fail("the staged host file is missing", 500)
            return staged, str(answer.get("name") or host.name), True
        if host.is_file():
            return host, host.name, False
        fail("no such host path", 404)

    async def save_source_archive(incoming: Path, filename: str, requested: str | None) -> web.Response:
        uploads = Path(settings.datasets) / "uploads"
        await asyncio.to_thread(uploads.mkdir, parents=True, exist_ok=True)
        if not filename.lower().endswith((".tar", ".tar.gz", ".tgz")):
            fail("upload a .tar, .tar.gz or .tgz archive of a dataset source")
        stem = filename
        for suffix in (".tar.gz", ".tgz", ".tar"):
            if stem.lower().endswith(suffix):
                stem = stem[:-len(suffix)]; break
        name = (requested or "").strip() or stem
        if not jobs.SOURCE_NAME.fullmatch(name) or name.endswith((" ", ".")) or ".." in name:
            fail("the source name must start with a letter or digit and may contain letters, digits, spaces, dots, dashes and underscores")
        existing = {item["name"] for item in await asyncio.to_thread(luntu.source_folders)}
        if name in existing:
            fail("a dataset source with this name exists already", 409)
        extracted = uploads / f".extract-{new_id('s')}"
        shutil.rmtree(extracted, ignore_errors=True)
        await asyncio.to_thread(extract_source_archive, incoming, extracted)
        await asyncio.to_thread(os.replace, extracted, uploads / name)
        item = next(i for i in await asyncio.to_thread(luntu.source_folders) if i["name"] == name)
        return web.json_response(item, status=201)

    @routes.post("/api/sources")
    async def upload_source(request):
        if request.content_type.startswith("application/json"):
            data = await body(request)
            requested = data.get("name")
            if requested is not None and not isinstance(requested, str):
                fail("the source name must be text")
            staged, filename, cleanup = await stage_host_file(request["account"], data.get("path"))
            try:
                return await save_source_archive(staged, filename, requested)
            finally:
                if cleanup:
                    staged.unlink(missing_ok=True)
        if not request.content_type.startswith("multipart/"):
            fail("send the archive as a multipart form with name and file, or as JSON with a host path")
        reader = await request.multipart()
        fields, incoming, digest, size = {}, None, hashlib.sha256(), 0
        uploads = Path(settings.datasets) / "uploads"
        await asyncio.to_thread(uploads.mkdir, parents=True, exist_ok=True)
        try:
            async for part in reader:
                if part.name == "file":
                    fields["filename"] = part.filename or ""
                    if not fields["filename"].lower().endswith((".tar", ".tar.gz", ".tgz")):
                        fail("upload a .tar, .tar.gz or .tgz archive of a dataset source")
                    incoming = uploads / f".incoming-{new_id('s')}.tar"
                    with open(incoming, "wb") as stream:
                        while chunk := await part.read_chunk(1 << 20):
                            size += len(chunk)
                            if size > MAX_UPLOAD:
                                fail("the archive is larger than 1 GiB", 413)
                            digest.update(chunk); stream.write(chunk)
                elif part.name == "name":
                    fields["name"] = await form_text(part)
            if incoming is None:
                fail("the form has no file")
            return await save_source_archive(incoming, fields["filename"], fields.get("name"))
        finally:
            # The archive itself is never kept, only the folder unpacked from it.
            if incoming is not None:
                incoming.unlink(missing_ok=True)

    # An uploaded source goes with its folder; datasets imported or prepared from it are frozen copies and stay. Host
    # folders belong to the owner and are never deleted.
    @routes.delete("/api/sources/{name}")
    async def delete_source(request):
        name = request.match_info["name"]
        folder, storage = await asyncio.to_thread(luntu.source_folder_path, name)
        if storage != "upload":
            fail("only uploaded sources can be deleted; a host folder belongs to the owner", 403)
        # A prepare job is recorded as queued before it is submitted, so the ledger knows every one of them.
        if any(run["type"] == "prepare" and run["repository"] == name for run in store.active_runs()):
            fail("this source is being prepared: wait for the job or cancel it", 409)
        # Rename first, so the source disappears at once and a failed removal leaves only a hidden folder.
        trash = folder.with_name(f".delete-{new_id('s')}")
        await asyncio.to_thread(os.replace, folder, trash)
        await asyncio.to_thread(shutil.rmtree, trash, True)
        return web.json_response({"deleted": name})

    @routes.post("/api/sources/{name}/import")
    async def import_source(request):
        data = await body(request)
        name = data.get("name")
        if name is not None and not (isinstance(name, str) and NAME_TEXT.fullmatch(name.strip())):
            fail("the dataset name must be up to 80 characters")
        answer = await luntu.import_source(request["account"], request.match_info["name"], data.get("project") or None,
                                           name.strip() if name else None)
        return web.json_response(answer, status=201)

    @routes.post("/api/sources/{name}/prepare")
    async def prepare_source(request):
        account, source = request["account"], request.match_info["name"]
        if not settings.prepare:
            fail("data preparation is not enabled ([research.ui] prepare = false)", 403)
        data = await body(request)
        title, project = data.get("name"), data.get("project") or None
        if title is not None and not (isinstance(title, str) and NAME_TEXT.fullmatch(title.strip())):
            fail("the dataset name must be up to 80 characters")
        if project and not store.project(account, project):
            fail("no such training", 404)
        folder = await asyncio.to_thread(luntu.source_folder, source)
        if folder["mode"] != "prepare":
            fail("this source holds only JSONL files: import it instead")
        uploaded = folder.get("storage") == "Docker volume"
        if any(r["type"] == "prepare" and r["repository"] == source and r["status"] in ACTIVE for r in store.runs(account)):
            fail("this source is being prepared already", 409)
        run_id, dataset_id = new_id("r"), new_id("d")
        output = luntu.dataset_folder(account, dataset_id)
        luntu.submitting.add(run_id)
        store.add_run(account, {"id": run_id, "project": None, "type": "prepare", "recipe": None, "title": f"Prepare {source}",
                                "model": None, "datasets": [dataset_id], "kind": "prepare", "repository": source,
                                "arguments": {"project": project, "name": title.strip() if title else None,
                                              "source_volume": uploaded}})
        try:
            try:
                output.mkdir(parents=True)
            except OSError as exc:
                store.delete_run(run_id)
                fail(f"cannot create the dataset folder: {exc}", 500)
            try:
                await submit(account, {"id": run_id}, {"id": run_id, "account": account, "type": jobs.PREPARE_TYPE,
                                                       "source": source, "dataset": dataset_id,
                                                       "source_volume": uploaded}, None)
            except BaseException:
                shutil.rmtree(output, ignore_errors=True)
                raise
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response({"id": run_id, "dataset": dataset_id}, status=201)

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
        if request.content_type.startswith("application/json"):
            data = await body(request)
            requested = data.get("name")
            if requested is not None and not isinstance(requested, str):
                fail("the dataset name must be text")
            project = data.get("project") or None
            if project and not store.project(account, project):
                fail("no such training", 404)
            staged, filename, cleanup = await stage_host_file(account, data.get("path"))
            identifier = new_id("d")
            folder = luntu.dataset_folder(account, identifier)
            try:
                if filename.lower().endswith((".tar", ".tar.gz", ".tgz")):
                    fail("use the source upload for an archive; a dataset upload needs JSONL")
                if staged.stat().st_size > MAX_UPLOAD:
                    fail("the file is larger than 1 GiB", 413)
                name = (requested or "").strip() or Path(filename).stem or "dataset"
                if not NAME_TEXT.fullmatch(name):
                    fail("the dataset name must have up to 80 characters")
                await asyncio.to_thread(folder.mkdir, parents=True)
                sha256, size = await asyncio.to_thread(datasets.copy_with_digest, staged, folder / datasets.DATA_FILE)
                written = await asyncio.to_thread(luntu.write_dataset, account, identifier, name, folder, sha256, size,
                                                  {"type": "upload", "filename": filename, "path": data.get("path")})
                return web.json_response(luntu.register_dataset(account, identifier, project, name, written), status=201)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                store.db.execute("DELETE FROM datasets WHERE id = ?", (identifier,))
                raise
            finally:
                if cleanup:
                    staged.unlink(missing_ok=True)
        if not request.content_type.startswith("multipart/"):
            fail("send the dataset as a multipart form with name, project and file, or as JSON with a host path")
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
                fail("no such training", 404)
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

    @routes.get("/api/presets")
    async def get_presets(request):
        account = request["account"]
        command = request.query.get("command") or None
        if command is not None and command not in jobs.TRAIN_TYPES.values():
            fail("command must be pt, sft or rlhf", 400)
        return web.json_response(store.presets(account, command))

    @routes.post("/api/presets")
    async def save_preset(request):
        account = request["account"]
        data = await body(request)
        command, name, overrides = data.get("command"), data.get("name"), data.get("overrides")
        if command not in jobs.TRAIN_TYPES.values():
            fail("command must be pt, sft or rlhf", 400)
        if not isinstance(name, str) or not NAME_TEXT.fullmatch(name.strip()):
            fail("a preset needs a name of up to 80 characters", 400)
        if not isinstance(overrides, dict):
            fail("overrides must be an object", 400)
        fields = jobs.schema_index(await luntu.schema(command))
        typed, errors = jobs.validate_arguments(overrides, fields)
        if errors:
            fail("; ".join(errors[:5]), 400)
        if len(json.dumps(typed)) > 100000:
            fail("the preset is too large", 413)
        return web.json_response(store.save_preset(account, command, name.strip(), typed), status=201)

    @routes.delete("/api/presets")
    async def delete_preset(request):
        account = request["account"]
        command, name = request.query.get("command"), request.query.get("name")
        if command not in jobs.TRAIN_TYPES.values():
            fail("command must be pt, sft or rlhf", 400)
        if not isinstance(name, str) or not name.strip():
            fail("preset name is required", 400)
        if not store.delete_preset(account, command, name.strip()):
            fail("no such preset", 404)
        return web.json_response({"deleted": name.strip()})

    @routes.get("/api/recipes")
    async def list_recipes(request):
        return web.json_response([recipes.public(r) for r in recipes.RECIPES])

    @routes.get("/api/export/options")
    async def list_export_options(request):
        return web.json_response({"quantizations": list(jobs.EXPORT_QUANTIZATIONS),
                                  "default": jobs.EXPORT_QUANTIZATION, "template": None})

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
        sources = luntu.sources()
        if any((sources.get(identifier) or {}).get("importable") for identifier in data["datasets"]):
            # The plan holds; only now are the raw files copied into the account's datasets, and the run trains on the copies.
            copies = [(await luntu.import_dataset(account, i, data["project"]))["id"] if (sources.get(i) or {}).get("importable")
                      else i for i in data["datasets"]]
            result = await luntu.plan(account, {**data, "datasets": copies})
            if result["errors"] or not result["job"]:
                fail("; ".join(result["errors"]) or "no plan", 400, errors=result["errors"])
        recipe, job = result["recipe"], result["job"]
        run_id = new_id("r")
        folder = luntu.run_folder(account, job["project"], run_id)
        job = {**job, "id": run_id}
        luntu.submitting.add(run_id)
        # A new Train try resets the following Evaluate and Release stage output; generated resources stay.
        existing = [r["id"] for r in store.runs(account, job["project"])]
        if existing:
            store.hide_runs(job["project"], ("evaluate", "release"), existing)
        store.add_run(account, {"id": run_id, "project": job["project"], "type": recipe["command"], "recipe": recipe["id"],
                                "recipe_version": recipe.get("version", 1),
                                "title": recipe["title"], "model": result["model_path"], "datasets": result["dataset_ids"],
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
            fail("no such training", 404)
        return web.json_response([luntu.run_item(r, detail=False) for r in store.runs(request["account"], project)])

    @routes.get("/api/runs/{id}")
    async def get_run(request):
        return web.json_response(luntu.run_item(own_run(request)))

    @routes.delete("/api/runs/{id}")
    async def delete_run(request):
        account, run = request["account"], own_run(request)
        if run["status"] in ACTIVE or run["id"] in luntu.submitting:
            fail("cancel the running job first", 409)
        store.delete_run(run["id"])
        luntu.phases.pop(run["id"], None)
        luntu.failures.pop(run["id"], None)
        return web.json_response({"deleted": run["id"]})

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
            if run["type"] == "prepare":
                await luntu.finish_prepare(run, "cancelled")
            elif run["type"] == jobs.GENERATE_TYPE:
                await luntu.finish_generate(run, "cancelled")
            luntu.phases.pop(run["id"], None)
            store.update_run(run["id"], status="cancelled", finished=signing_time())
        elif status >= 400:
            fail("the runner could not cancel the run", 502)
        return web.json_response(luntu.run_item(store.run(request["account"], run["id"])))

    # RUI-17: the Release step reads the newest checkpoint's default name and checks and starts an export job.
    @routes.get("/api/runs/{id}/export")
    async def export_run(request):
        account, run = request["account"], own_run(request)
        newest = luntu.latest_checkpoint(account, run)
        if not newest:
            fail("the run has no checkpoint yet", 404)
        return web.json_response({"checkpoint": newest["path"],
                                  "name": luntu.default_export_name(account, run, newest)})

    @routes.post("/api/runs/{id}/export/check")
    async def export_check(request):
        account, run = request["account"], own_run(request)
        newest = luntu.latest_checkpoint(account, run)
        if not newest:
            fail("the run has no checkpoint yet", 404)
        data = await body(request)
        name = luntu.export_name_for(account, run, newest, data)
        return web.json_response(await luntu.check_export(name, account=account, admin=requester_admin(request)))

    # RUI-17, EXP-5: an export job is created only for a free or replaceable name; it has no folder below ui/.
    @routes.post("/api/runs/{id}/export")
    async def start_export(request):
        account, run = request["account"], own_run(request)
        newest = luntu.latest_checkpoint(account, run)
        if not newest:
            fail("the run has no checkpoint yet", 404)
        data = await body(request)
        name = luntu.export_name_for(account, run, newest, data)
        checked = await luntu.check_export(name, account=account, admin=requester_admin(request))
        refuse_export(checked, name)
        chosen = newest
        if data.get("checkpoint") is not None:
            requested = data.get("checkpoint")
            if not isinstance(requested, str):
                fail("checkpoint must be the path of one of the run's checkpoints")
            chosen = next((c for c in luntu.checkpoints(account, run) if c["path"] == requested), None)
            if chosen is None:
                fail("checkpoint is not one of this run's checkpoints", 404)
        relative = chosen["path"].removeprefix("/runs/")
        source = luntu.export_source_model(chosen)
        if not source and isinstance(run.get("model"), str):
            source = Path(run["model"]).name
        options = export_options(data)
        run_id = new_id("r")
        luntu.submitting.add(run_id)
        # A repeated Release stage resets its shown export output; earlier export jobs stay on disk and in Runs.
        old_exports = [r["id"] for r in store.runs(account, run["project"]) if r["type"] == jobs.EXPORT_TYPE]
        if old_exports:
            store.hide_runs(run["project"], ("release",), old_exports)
        store.add_run(account, {"id": run_id, "project": run["project"], "type": jobs.EXPORT_TYPE, "recipe": None,
                                "title": f"Export {name}", "model": run["model"], "datasets": [], "kind": "export",
                                "repository": None,
                                "arguments": {"name": name, "checkpoint": relative,
                                              "source_model": source or "model", **options}})
        try:
            admin_override = (requester_admin(request) and isinstance(checked.get("owner"), str)
                              and bool(checked["owner"]) and checked["owner"] != account)
            await submit(account, {"id": run_id}, {"id": run_id, "account": account, "project": run["project"],
                                                    "type": jobs.EXPORT_TYPE, "checkpoint": relative, "name": name,
                                                    **options,
                                                    **({"admin": True} if admin_override else {})}, None)
        finally:
            luntu.submitting.discard(run_id)
        return web.json_response(luntu.run_item(store.run(account, run_id)), status=201)

    @routes.post("/api/runs/{id}/repeat")
    async def repeat_run(request):
        account = request["account"]
        run = own_run(request)
        if run["status"] not in ("succeeded", "failed", "cancelled"):
            fail("only a finished, failed or cancelled step can be repeated", 409)
        kind = run["type"]
        if kind in ("pt", "sft", "rlhf"):
            if not run.get("project") or not store.project(account, run["project"]):
                fail("no such training", 404)
            try:
                resolved = luntu.resolve_model(account, run.get("model"))
            except ApiError as exc:
                fail(str(exc), 400)
            shown = run.get("arguments")
            if not isinstance(shown, dict):
                fail("this training step has no reusable arguments", 400)
            job_datasets = shown.get("dataset")
            if not isinstance(job_datasets, list) or not job_datasets \
                    or not all(isinstance(item, str) for item in job_datasets):
                fail("this training step has no reusable dataset list", 400)
            job_arguments = {k: v for k, v in shown.items()
                             if k not in (*jobs.MANAGED, "NPROC_PER_NODE", "global_batch_size")}
            batch = run.get("autobatch") if isinstance(run.get("autobatch"), dict) else {}
            try:
                info = autobatch.read_model_info(resolved["folder"])
            except (ValueError, OSError, TypeError) as exc:
                fail(f"cannot estimate the batch size: {exc}", 400)
            request_batch = {"auto": True, "model": info.to_dict()}
            global_batch = batch.get("global_batch")
            if not (isinstance(global_batch, int) and not isinstance(global_batch, bool) and 0 < global_batch <= jobs.MAX_GLOBAL_BATCH):
                global_batch = max(1, int(job_arguments.get("per_device_train_batch_size") or 1)
                                   * int(job_arguments.get("gradient_accumulation_steps") or 1))
            request_batch["global_batch"] = global_batch
            for key in ("nproc", "per_device_batch", "grad_accum"):
                if isinstance(batch.get(key), int):
                    request_batch[key] = batch[key]
            if isinstance(batch.get("row_tokens"), int):
                request_batch["row_tokens"] = batch["row_tokens"]
            existing = [r["id"] for r in store.runs(account, run["project"])]
            if existing:
                store.hide_runs(run["project"], ("evaluate", "release"), existing)
            run_id = new_id("r")
            folder = luntu.run_folder(account, run["project"], run_id)
            recipe = recipes.get(run.get("recipe")) if isinstance(run.get("recipe"), str) else None
            recorded_version = run.get("recipe_version")
            if not isinstance(recorded_version, int):
                recorded_version = recipe.get("version", 1) if recipe else None
            job = {"id": run_id, "account": account, "project": run["project"], "type": f"train-{kind}",
                   "recipe": run.get("recipe"), "recipe_version": recorded_version,
                   "model": resolved["model"], "datasets": job_datasets, "arguments": job_arguments, "gpus": None,
                   "source": resolved["source"], "autobatch": request_batch}
            luntu.submitting.add(run_id)
            store.add_run(account, {"id": run_id, "project": run["project"], "type": kind, "recipe": run["recipe"],
                                    "recipe_version": recorded_version,
                                    "title": run["title"], "model": run["model"], "datasets": run["datasets"],
                                    "arguments": shown, "autobatch": run.get("autobatch")})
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
        if kind == jobs.EXPORT_TYPE:
            arguments = run.get("arguments") if isinstance(run.get("arguments"), dict) else {}
            checkpoint, name = arguments.get("checkpoint"), arguments.get("name")
            source_model = arguments.get("model")
            if not isinstance(name, str) or not (isinstance(checkpoint, str) or isinstance(source_model, str)):
                fail("this export step has no reusable arguments", 400)
            if run.get("project"):
                if not store.project(account, run["project"]):
                    fail("no such training", 404)
            else:
                entry = luntu.workspace_model(source_model)
                source_model = entry["path"]
            checked = await luntu.check_export(name, account=account, admin=requester_admin(request))
            refuse_export(checked, name)
            options = export_options(arguments)
            arguments = {**arguments, **options}
            if run.get("project"):
                old_exports = [r["id"] for r in store.runs(account, run["project"]) if r["type"] == jobs.EXPORT_TYPE]
                if old_exports:
                    store.hide_runs(run["project"], ("release",), old_exports)
            run_id = new_id("r")
            luntu.submitting.add(run_id)
            record = {"id": run_id, "project": run.get("project"), "type": jobs.EXPORT_TYPE, "recipe": None,
                      "title": run["title"], "model": source_model if run.get("project") is None else run.get("model"),
                      "datasets": [], "kind": "export", "repository": None, "arguments": arguments}
            store.add_run(account, record)
            admin_override = (requester_admin(request) and isinstance(checked.get("owner"), str)
                              and bool(checked["owner"]) and checked["owner"] != account)
            job = {"id": run_id, "account": account, "type": jobs.EXPORT_TYPE, "name": name, **options,
                   **({"admin": True} if admin_override else {})}
            if run.get("project"):
                job.update(project=run["project"], checkpoint=checkpoint)
            else:
                job["model"] = source_model
            try:
                await submit(account, {"id": run_id}, job, None)
            finally:
                luntu.submitting.discard(run_id)
            return web.json_response(luntu.run_item(store.run(account, run_id)), status=201)
        if kind == jobs.PREPARE_TYPE:
            if not settings.prepare:
                fail("data preparation is not enabled ([research.ui] prepare = false)", 403)
            source = run.get("repository")
            if not isinstance(source, str):
                fail("this prepare step has no source", 400)
            folder = await asyncio.to_thread(luntu.source_folder, source)
            if folder["mode"] != "prepare":
                fail("this source holds only JSONL files: import it instead")
            if any(r["type"] == "prepare" and r["repository"] == source and r["status"] in ACTIVE
                   for r in store.runs(account)):
                fail("this source is being prepared already", 409)
            arguments = run.get("arguments") if isinstance(run.get("arguments"), dict) else {}
            run_id, dataset_id = new_id("r"), new_id("d")
            output = luntu.dataset_folder(account, dataset_id)
            luntu.submitting.add(run_id)
            store.add_run(account, {"id": run_id, "project": None, "type": "prepare", "recipe": None,
                                    "title": run["title"], "model": None, "datasets": [dataset_id], "kind": "prepare",
                                    "repository": source, "arguments": arguments})
            try:
                try:
                    output.mkdir(parents=True)
                except OSError as exc:
                    store.delete_run(run_id)
                    fail(f"cannot create the dataset folder: {exc}", 500)
                try:
                    await submit(account, {"id": run_id}, {"id": run_id, "account": account,
                                                           "type": jobs.PREPARE_TYPE, "source": source,
                                                           "dataset": dataset_id}, None)
                except BaseException:
                    shutil.rmtree(output, ignore_errors=True)
                    raise
            finally:
                luntu.submitting.discard(run_id)
            return web.json_response(luntu.run_item(store.run(account, run_id)), status=201)
        if kind == "download":
            if not settings.online:
                fail("downloads are not enabled ([online] enabled = false)", 403)
            arguments = run.get("arguments") if isinstance(run.get("arguments"), dict) else {}
            job = {"type": "download", "kind": run.get("kind"), "repository": run.get("repository"),
                   "revision": arguments.get("revision") or "main"}
            if errors := jobs.validate_download(job):
                fail("; ".join(errors), 400, errors=errors)
            run_id = new_id("r")
            luntu.submitting.add(run_id)
            store.add_run(account, {"id": run_id, "project": None, "type": "download", "recipe": None,
                                    "title": run["title"], "model": None, "datasets": None, "kind": job["kind"],
                                    "repository": job["repository"], "arguments": {"revision": job["revision"]}})
            try:
                await submit(account, {"id": run_id}, {**job, "id": run_id, "account": account}, None)
            finally:
                luntu.submitting.discard(run_id)
            return web.json_response(luntu.run_item(store.run(account, run_id)), status=201)
        fail("this step cannot be repeated", 400)

    @routes.get("/api/runs/{id}/events")
    async def events(request):
        run = own_run(request)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                               "X-Accel-Buffering": "no"})
        await response.prepare(request)

        async def send(name: str, data):
            await response.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())

        offset, pending, shown, quiet, stage = 0, b"", None, 0, None
        folder = None if run["type"] in NO_FOLDER else luntu.run_folder(run["account"], run["project"], run["id"])
        try:
            while True:
                if luntu.paused is not None:
                    break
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
                # A prepare job prints its progress as JSON lines: the bar shows them, the log does not.
                for line in lines:
                    stage = (metrics.parse_prepare_progress(line) or metrics.parse_generate_progress(line)
                             or metrics.parse_download_progress(line) or stage)
                lines = [line for line in lines if not line.startswith(('{"prepare_progress"', '{"generate_progress"', '{"download_progress"'))]
                progress = luntu.log_state(folder)[0] if folder else stage["progress"] if stage else None
                eta = luntu.log_eta(folder) if folder and run["status"] in ACTIVE else None
                state = {"status": run["status"], **({"progress": progress} if progress is not None else {}),
                         **({"eta": eta} if eta is not None else {}),
                         **({"phase": stage["label"]} if stage and run["status"] in ACTIVE else {}),
                         **({"failed": stage["failed"], "failed_percent": stage["failed_percent"],
                             "failed_total_percent": stage["failed_total_percent"]}
                            if stage and run["status"] in ACTIVE and stage.get("failed") else {})}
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
            fail("downloads are not enabled ([online] enabled = false)", 403)
        data = await body(request)
        job = {"type": "download", "kind": data.get("kind"), "repository": data.get("repository"),
               "revision": data.get("revision") or "main"}
        if errors := jobs.validate_download(job):
            fail("; ".join(errors), 400, errors=errors)
        run_id = new_id("r")
        luntu.submitting.add(run_id)
        store.add_run(request["account"], {"id": run_id, "project": None, "type": "download", "recipe": None,
                                           "title": f"Download {job['repository']}", "model": None, "datasets": None,
                                           "kind": job["kind"], "repository": job["repository"],
                                           "arguments": {"revision": job["revision"]}})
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

    app = web.Application(middlewares=[authenticate], client_max_size=1 << 20)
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
              "type": f"train-{run['type']}", "recipe": run.get("recipe"),
              "recipe_version": run.get("recipe_version"), "status": status, "error": error,
              "arguments": run["arguments"],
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
        folder = None if run["type"] in NO_FOLDER else luntu.run_folder(run["account"], run["project"], run["id"])
        if status == 404:
            # The runner forgot the job (it restarted): the manifest of the worker says how it ended.
            try:
                code = json.loads(files.read_text(folder / "manifest.json"))["exit_code"] if folder else None
            except (OSError, ValueError, KeyError, TypeError):
                code = None
            if run["type"] == "prepare":
                code = 0 if (luntu.dataset_folder(run["account"], run["datasets"][0]) / "report.json").is_file() else 1
            if run["type"] == jobs.GENERATE_TYPE:
                identifier = (run.get("arguments") or {}).get("dataset")
                code = 0 if isinstance(identifier, str) and (luntu.dataset_folder(run["account"], identifier) / "report.json").is_file() else 1
            outcome = ("succeeded", None) if code == 0 else ("failed", "the runner lost the job")
            if run["type"] == "prepare":
                await luntu.finish_prepare(run, outcome[0])
            elif run["type"] == jobs.GENERATE_TYPE:
                await luntu.finish_generate(run, outcome[0])
            luntu.phases.pop(run["id"], None)
            luntu.failures.pop(run["id"], None)
            luntu.store.update_run(run["id"], status=outcome[0], error=outcome[1], finished=signing_time())
            if folder and outcome[0] == "failed":
                write_failure_manifest(luntu, run, "failed", outcome[1], None)
        elif status == 200:
            fields = {"status": answer["status"], "attempts": answer["attempts"], "error": answer["error"]}
            if answer["autobatch"]:
                fields["autobatch"] = answer["autobatch"]
            if run["type"] in (jobs.PREPARE_TYPE, jobs.GENERATE_TYPE, jobs.EXPORT_TYPE, jobs.EVALUATE_TYPE, jobs.PROMOTE_TYPE, "download"):
                if answer["status"] in ACTIVE:
                    if isinstance(answer.get("progress"), (int, float)):
                        fields["progress"] = answer["progress"]
                    if answer.get("phase"):
                        luntu.phases[run["id"]] = answer["phase"]
                    elif isinstance(answer.get("progress"), (int, float)):
                        luntu.phases.pop(run["id"], None)
                    if answer.get("failed"):
                        luntu.failures[run["id"]] = {
                            "failed": answer.get("failed"), "failed_percent": answer.get("failed_percent", 0.0),
                            "failed_total_percent": answer.get("failed_total_percent", 0.0)}
                    else:
                        luntu.failures.pop(run["id"], None)
                else:
                    luntu.phases.pop(run["id"], None)
                    luntu.failures.pop(run["id"], None)
            if answer["status"] in DONE_STATUSES:
                fields["finished"] = answer["finished"] or signing_time()
                if run["type"] == "prepare":
                    await luntu.finish_prepare(run, answer["status"])
                elif run["type"] == jobs.GENERATE_TYPE:
                    await luntu.finish_generate(run, answer["status"])
                if run["type"] in (jobs.GENERATE_TYPE, jobs.EXPORT_TYPE, jobs.PROMOTE_TYPE, "download"):
                    luntu.phases.pop(run["id"], None)
                    if answer["status"] == "succeeded":
                        fields["progress"] = 1.0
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


def extract_source_archive(archive: Path, target: Path) -> None:
    """Extract a user archive safely into `target`: only regular files and folders, no links, no absolute paths or ..;
    the total extracted size is bounded by MAX_UPLOAD and the number of files and folders by MAX_SOURCE_FILES."""
    target.mkdir(parents=True, exist_ok=False)
    total, seen = 0, set()
    try:
        with tarfile.open(archive, mode="r:*") as tar:
            for member in tar:
                relative = Path(member.name)
                if relative.is_absolute() or any(part in ("..", "") for part in relative.parts):
                    raise ValueError("the archive contains an unsafe path")
                # A deep path creates its parent folders as well, so they count too.
                seen.update((relative, *relative.parents))
                if len(seen) > MAX_SOURCE_FILES:
                    raise ValueError("the archive has too many files and folders")
                if member.isdir():
                    (target / relative).mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    raise ValueError("the archive may contain only regular files and folders")
                total += member.size
                if total > MAX_UPLOAD:
                    raise ValueError("the archive expands to more than 1 GiB")
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise ValueError("the archive contains an unreadable file")
                with source, open(destination, "wb") as out:
                    shutil.copyfileobj(source, out)
    # A truncated gzip stream ends with EOFError, a corrupt one with zlib.error.
    except (tarfile.TarError, zlib.error, EOFError, ValueError, OSError) as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise ApiError(f"cannot extract the archive: {exc}") from exc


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
            if luntu.store.project_deleted(account.name, project.name):
                continue
            for folder in real_dirs(project, FOLDER_NAME):
                try:
                    if luntu.store.run_deleted(account.name, folder.name) \
                            or luntu.store.run(account.name, folder.name) \
                            or luntu.store.one("SELECT id FROM runs WHERE id = ?", folder.name):
                        continue
                    manifest = read_record(folder / "manifest.json")
                    if not manifest or manifest.get("job") != folder.name or manifest.get("account") != account.name \
                            or manifest.get("project") != project.name:
                        continue
                    command = str(manifest.get("type", "")).removeprefix("train-")
                    if command not in ("pt", "sft", "rlhf"):
                        continue
                    datasets_value = manifest.get("datasets")
                    if datasets_value is None:
                        datasets_value = []
                    if not isinstance(datasets_value, list):
                        raise TypeError("datasets")
                    dataset_ids = []
                    for entry in datasets_value:
                        match = isinstance(entry, dict) and isinstance(entry.get("path"), str) \
                            and DATASET_PATH.match(entry["path"])
                        if match and match.group(1) not in dataset_ids:
                            dataset_ids.append(match.group(1))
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
                    recipe = manifest.get("recipe")
                    if not isinstance(recipe, str):
                        recipe = None
                    recipe_version = manifest.get("recipe_version")
                    if not isinstance(recipe_version, int):
                        recipe_version = None
                    luntu.store.add_run(account.name, {
                        "id": folder.name, "project": project.name, "type": command,
                        "recipe": recipe, "recipe_version": recipe_version,
                        "title": f"Restored {recipe or command} run",
                        "model": model_path, "datasets": dataset_ids, "status": status,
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
        if luntu.paused is None:
            luntu.busy += 1
            try:
                await sync_runs(luntu)
                if last is None or time.monotonic() - last >= REINDEX_SECONDS:
                    last = time.monotonic()
                    reindex(luntu)
            except Exception:
                LOG.exception("syncing runs failed")
            finally:
                luntu.busy -= 1
        await asyncio.sleep(luntu.settings.poll_seconds)


# CTL-14: the pause that the guard asks for while it replaces Luntu's own volume. Luntu answers every API request
# with 503, waits for those in flight, closes its ledger and tells the guard; when the guard ends the pause, Luntu
# opens the ledger again, indexes what the restored volumes hold and tells the guard. A failure to re-index still
# ends the pause: the ledger stays open and Luntu keeps serving.
async def watch_pause(luntu: Luntu, interval: float = 1.0):
    closed = False
    while True:
        try:
            status, state = await luntu.guard.call("GET", "/pause", timeout=5)
            if status == 200 and isinstance(state, dict):
                if state.get("paused"):
                    luntu.paused = {**(luntu.paused or {}), "title": state.get("title"),
                                    "progress": state.get("progress")}
                    # Requests in flight finish first; the guard gives up the backup when they do not.
                    if not closed and luntu.busy == 0:
                        luntu.store.close()
                        closed = True
                        await luntu.guard.call("POST", "/pause/ack", body={"paused": True})
                        LOG.info("paused for a backup")
                elif luntu.paused is not None:
                    try:
                        if closed:
                            luntu.store.open()
                            closed = False
                            try:
                                # The ledger connection belongs to this thread; sqlite3 refuses another one.
                                reindex(luntu)
                            except Exception:
                                LOG.exception("re-indexing after the backup failed")
                    except Exception:
                        LOG.exception("reopening the ledger after the backup failed")
                    finally:
                        luntu.paused = None
                    await luntu.guard.call("POST", "/pause/ack", body={"paused": False})
                    LOG.info("resumed after a backup")
        except control.GuardUnavailable:
            pass
        except Exception:
            LOG.exception("the pause check failed")
        await asyncio.sleep(interval)


async def serve(settings: Settings):
    # The secrets are host-owned and owner-only: read them as root, then give up root before anything else is opened.
    signing_key = signing.read_key(settings.signing_key_file)
    runner_key = Path(settings.runner_key_file).read_text(encoding="utf-8").strip()
    guard = control.Guard(settings.guard_url, settings.guard_key_file)
    privileges.drop()
    Path(settings.state).mkdir(parents=True, exist_ok=True)
    luntu = Luntu(settings, Store(str(Path(settings.state) / "luntu.db")), Runner(settings.runner_url, runner_key),
                  signing_key, guard=guard)
    runner = web.AppRunner(make_app(luntu))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    task = asyncio.ensure_future(monitor(luntu))
    watching = asyncio.ensure_future(watch_pause(luntu))
    LOG.info("luntu listens on %s", PORT)
    try:
        await asyncio.Event().wait()
    finally:
        task.cancel()
        watching.cancel()
        await runner.cleanup()
        await luntu.runner.close()
        await guard.close()


def main():
    os.umask(0o002)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(serve(Settings.from_env()))


if __name__ == "__main__":
    main()
