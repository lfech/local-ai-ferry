"""Luntu's state and its rules: models, checkpoints, datasets, sources, runs and what waits for them (RUI-5)."""

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil

from . import control, datasets, files, jobs, lotse, metrics, models, runmeta
from .common import (ApiError, default_model_export_name, LOG, MAX_SOURCE_FILES, NO_FOLDER, real_dirs, Runner,
                     RunnerUnavailable, Settings, signing_time)
from .planning import StepPlan
from .store import ACTIVE, new_id, Store


CHECKPOINT = re.compile(r"checkpoint-(\d+)")
RUN_CHECKPOINT = re.compile(r"/runs/luntu/([a-z0-9._-]+)/([a-z0-9]+)/([a-z0-9]+)/(checkpoint-\d+)")
# A checkpoint can be resumed when the trainer saved its optimizer, scheduler and state (T7).
RESUME_FILES = ("optimizer.pt", "scheduler.pt", "trainer_state.json")
TAIL_BYTES = 1 << 16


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
    # Waiting steps whose account may not run them any more, by run, with the reason; kept until the runner ended them.
    withdrawn: dict = field(default_factory=dict)
    # The phase of every running prepare job by run id, from the runner's progress; only the progress bar shows it.
    phases: dict = field(default_factory=dict)
    # Failed file counts of running prepare jobs, shown beside the progress bar.
    failures: dict = field(default_factory=dict)
    # While a backup replaces the volumes, the title and progress that the pause shows; None otherwise (CTL-14).
    paused: dict | None = None
    # The requests and monitor rounds in flight, which a pause waits for.
    busy: int = 0
    # While a restore writes the research volumes, nothing changes research data; the changes in flight finish first.
    read_only: bool = False
    changing: int = 0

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

    def export_checkpoint(self, account: str, run: dict) -> dict | None:
        """The checkpoint that export offers first: Lotse's changed one, else the best one when evaluation ran, else the newest
        (T9, rule 11)."""
        best, _ = self.result_checkpoint(account, run)
        return best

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
        found, runs = [], {}
        for item in ([run] if run else self.store.runs(account)):
            runs[item["id"]] = item
            if item["type"] in NO_FOLDER or not item["project"]:
                continue
            folder = self.run_folder(account, item["project"], item["id"])
            source = self.evaluation_source(account, item)
            for path in sorted(folder.glob("checkpoint-*")) + sorted(folder.glob("*/checkpoint-*")):
                match = CHECKPOINT.fullmatch(path.name)
                # A worker writes this folder: follow no link out of it.
                if not (match and path.is_dir() and not path.is_symlink() and path.resolve().is_relative_to(folder.resolve())):
                    continue
                entry = {"path": f"/runs/{path.relative_to(self.settings.runs).as_posix()}", "run_id": item["id"], "project": item["project"],
                         "step": int(match.group(1)), "train_loss": None, "eval": {}, "evaluation_source": source,
                         "resumable": all((path / name).is_file() for name in RESUME_FILES)}
                try:
                    entry.update(metrics.checkpoint_summary(files.read_text(path / "trainer_state.json")))
                except (OSError, ValueError):
                    pass
                if (changed := lotse_change(path)) is not None:
                    entry["lotse"] = changed
                found.append(entry)
        found.sort(key=lambda entry: (entry["run_id"], entry["step"]))
        # T9: the newest checkpoint of a run knows the best one so far; mark it in every list.
        newest = {}
        for entry in found:
            newest[entry["run_id"]] = entry
        for entry in found:
            best = newest[entry["run_id"]].get("best_checkpoint")
            entry["best"] = bool(best) and entry["path"].rsplit("/", 1)[-1] == best
            entry.pop("best_checkpoint", None)
            if entry["best"]:
                entry["metric_label"] = self.best_metric_label(runs.get(entry["run_id"]))
            else:
                entry.pop("best_metric", None)
        return found

    @staticmethod
    def best_metric_label(run: dict | None) -> str:
        arguments = (run or {}).get("arguments")
        return metrics.metric_label(arguments.get("metric_for_best_model") if isinstance(arguments, dict) else None)

    def best_checkpoint(self, account: str, run: dict) -> dict | None:
        """The checkpoint that the run's evaluation found best, or None (T9)."""
        return next((entry for entry in self.checkpoints(account, run) if entry.get("best")), None)

    def result_checkpoint(self, account: str, run: dict) -> tuple[dict | None, str | None]:
        """The checkpoint that counts as the run's result and the rule.

        The newest checkpoint that Lotse changed after training comes first (rule 11), then the best one when evaluation
        ran, else the last. The rule says "best" only when the chosen checkpoint is also the best-evaluated one."""
        found = self.checkpoints(account, run) if run.get("type") not in NO_FOLDER and run.get("project") else []
        changed = [entry for entry in found if entry.get("lotse")]
        if changed:
            chosen = max(changed, key=lambda entry: entry["step"])
            return chosen, "best" if chosen.get("best") else "last"
        best = next((entry for entry in found if entry.get("best")), None)
        if best:
            return best, "best"
        return (max(found, key=lambda entry: entry["step"]), "last") if found else (None, None)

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
            for root, folders, members in os.walk(base):
                depth = len(Path(root).relative_to(base).parts)
                folders[:] = sorted(f for f in folders if not f.startswith(".") and not Path(root, f).is_symlink() and depth < 3
                                 and not importable)
                for name in sorted(members):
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
                "format": dataset["format"], "collection": dataset["collection"], "readonly": False, "source": dataset["origin"], "valid": valid,
                "errors": dataset["errors"], "missing": missing,
                "status": "missing" if missing else "ok" if valid else "invalid"}

    def source_item(self, identifier: str, source: dict, *, check: bool = True) -> dict:
        """A read-only dataset as the API lists it; the raw files of /sources are checked only when asked for."""
        item = {"id": identifier, "name": source["name"], "project": None, "rows": None, "format": None,
                "readonly": True, "importable": source["importable"], "source": source["source"], "valid": True,
                "errors": [], "missing": False, "status": "ok"}
        if source["source"] == "downloads":
            # The entry of hub/ that a delete removes as a whole: the repository folder (or a single top-level file).
            item["folder"] = source["name"].split("/", 1)[0]
            if item["folder"] != source["name"]:
                item["collection"] = datasets.download_name(item["folder"])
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
            count, size, only_jsonl, truncated = 0, 0, True, False
            types: dict = {}
            for parent, below, names in os.walk(folder, followlinks=False):
                below[:] = sorted(name for name in below if not name.startswith("."))
                for name in names:
                    path = Path(parent, name)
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
        """The name that a run shows for a dataset; the id when the dataset is gone. A shared dataset has its path in its
        id: a list of runs with many datasets must not walk the volume for each of them."""
        record = self.store.dataset(account, identifier)
        label, _, path = identifier.partition(":")
        return record["name"] if record else path.replace(":", "/") if path and label in ("downloads", "sources") else identifier

    def input_dataset(self, account: str, path) -> str:
        """The name of the dataset behind a worker path; the file name for a downloaded dataset."""
        path = jobs.SAMPLE_SUFFIX.sub("", str(path))
        match = jobs.INPUT_FILE.fullmatch(path)
        return self.dataset_name(account, match.group(1)) if match else path.rsplit("/", 1)[-1]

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
            if self.phases.get(run["id"]):
                item["phase"] = self.phases[run["id"]]
        if run["status"] not in ACTIVE and not folder.is_dir():
            item["status"] = "missing"
        item["checkpoints"] = ([{k: v for k, v in c.items()} for c in self.checkpoints(run["account"], run)]
                               if detail else [])
        meta = runmeta.get(self.store, run["id"])
        item.update(notes=meta["notes"], origin=meta["origin"], result=meta["result"], after=None, waiting=None, best=None,
                    lotse=self.run_lotse(run, meta["lotse"]))
        if meta["after"]:
            earlier = self.store.run(run["account"], meta["after"])
            item["after"] = {"run": meta["after"], "status": earlier["status"] if earlier else "missing"}
            if run["status"] == "waiting":
                item["waiting"] = f"Starts when step {meta['after']} succeeds."
                if run["error"]:  # a temporary problem at the start; the runner tries again
                    item["waiting"], item["error"] = run["error"][:1].upper() + run["error"][1:] + "; it is tried again.", None
        if detail:
            # What a new step takes over with "Copy settings". The run names its model and datasets itself.
            item["arguments"] = {name: value for name, value in (run.get("arguments") or {}).items()
                                 if name not in jobs.MANAGED and not jobs.is_refused(name)}
            best = next((c for c in item["checkpoints"] if c.get("best")), None)
            if best:
                item["best"] = {"checkpoint": best["path"], "step": best["step"], "metric": "eval_loss",
                                "metric_label": best["metric_label"], "value": best.get("best_metric")}
        return item

    def run_lotse(self, run: dict, recorded) -> dict | None:
        """A run's Lotse block as its card shows it (LTS-8): the block, the reference text's current name, the Lotse
        version and the reference text's SHA-256 from the run manifest once the worker wrote it, and the training
        backend by name with its version."""
        if not lotse.needs_lotse(recorded):
            return None
        shown = {"modules": recorded.get("modules") or {}, "reference": recorded.get("reference"),
                 "version": recorded.get("version"), "reference_name": recorded.get("reference_name"),
                 "reference_sha256": None, "backend": lotse.backend_of(recorded), "backend_version": None}
        if shown["reference"]:
            # The current name of the dataset; the recorded one when it is gone.
            name = self.dataset_name(run["account"], shown["reference"])
            shown["reference_name"] = name if name != shown["reference"] else shown["reference_name"] or name
        try:
            written = json.loads(files.read_text(self.run_folder(run["account"], run["project"], run["id"])
                                                 / "manifest.json")).get("lotse")
        except (OSError, ValueError, AttributeError):
            written = None
        if isinstance(written, dict):
            shown["version"] = written.get("version") or shown["version"]
            shown["reference_sha256"] = (written.get("reference") or {}).get("sha256")
            shown["backend_version"] = written.get("backend_version")
        shown["statistics"] = None
        try:
            # The statistics are measured or read before the first step: the start of the log tells.
            with files.open_binary(self.run_folder(run["account"], run["project"], run["id"]) / "train.log") as stream:
                shown["statistics"] = metrics.lotse_statistics(stream.read(TAIL_BYTES).decode("utf-8", "replace"))
        except OSError:
            pass
        return shown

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
        if any(r["status"] == "waiting" for r in training):
            return "train", "A training step waits for the previous one."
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

    def resolve_model(self, account: str, path) -> dict:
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
            try:
                adapter = json.loads(files.read_text(folder / "adapter_config.json"))
            except (OSError, ValueError):
                adapter = {}
            return {"model": base_model, "adapters": f"/ckpt/{name}", "folder": self.local_model(base_model), "source": source,
                    "extra": extra, "adapter_config": adapter if isinstance(adapter, dict) else {}}
        return {"model": f"/ckpt/{name}", "adapters": None, "folder": folder, "source": source, "extra": extra}

    # --- Lotse (LTS-4, LTS-7) ---
    async def lotse_manifest(self) -> dict:
        """Lotse's manifest with the plugins, as the runner's probe read it; ApiError 503 when it is not available."""
        try:
            status, answer = await self.runner.call("GET", "/lotse/manifest", timeout=180)
        except RunnerUnavailable:
            raise ApiError("Lotse's manifest is not available: the runner is not reachable", 503) from None
        if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("modules"), list):
            message = answer.get("error") if isinstance(answer, dict) else None
            raise ApiError(message or "Lotse's manifest is not available", 503)
        return answer

    def lotse_reference(self, account: str, identifier: str) -> dict | None:
        """`{id, name, path, usable}` of a step's reference text, or None when the dataset is gone. A raw source must be
        imported first, like a validation dataset."""
        try:
            found = self.resolve_dataset(account, identifier)
        except ApiError:
            return None
        item = found["item"]
        usable = bool(found["path"]) and not found["importable"] and not item.get("missing") and item.get("valid", True)
        return {"id": identifier, "name": item["name"], "path": found["path"], "usable": usable}

    async def packages(self) -> dict | None:
        """What the worker image holds of the optional packages that recipes need, or None when unknown (T1)."""
        try:
            schema = await self.schema("sft")
        except ApiError:
            return None
        packages = schema.get("packages") if isinstance(schema, dict) else None
        return packages if isinstance(packages, dict) else None

    def resolve_after(self, account: str, project: dict, identifier, *, depth: int = 0) -> tuple[dict, dict]:
        """`(earlier run, model)` for a step that continues from the result of the run `identifier` of the same
        training (T8). The model is `resolve_model`'s shape with the result placeholder: a LoRA run's result is an adapter
        on its base model, a full run's result is a whole model."""
        run = self.store.run(account, identifier) if isinstance(identifier, str) else None
        if (not run or run["project"] != project["id"] or run["type"] not in jobs.TRAIN_TYPES.values()
                or run["status"] not in (*ACTIVE, "waiting", "succeeded")):
            raise ApiError("after must be a training step of the same training that is waiting, queued, running or "
                           "succeeded")
        if depth > 8:
            raise ApiError("too many steps wait for each other")
        meta = runmeta.get(self.store, run["id"])
        if run["model"] == "@result":
            _, start = self.resolve_after(account, project, meta["after"], depth=depth + 1)
        else:
            start = self.resolve_model(account, run["model"])
        source = {"project": run["project"], "run": run["id"]}
        arguments = jobs.mapping(run.get("arguments"))
        # The next step keeps the model type and the chat template that the earlier one trains with.
        detected = self.detection.get("types", {}).get(start["model"], {})
        extra = {**({"template": detected["template"]} if detected.get("template") else {}), **start["extra"],
                 **{key: arguments[key] for key in ("model_type", "template") if arguments.get(key)}}
        if arguments.get("tuner_type") == "full":
            return run, {"model": jobs.RESULT, "adapters": None, "folder": start["folder"], "source": source,
                         "extra": extra, "kind": "full"}
        base = start["model"] if start["model"] != jobs.RESULT and not start["model"].startswith("/ckpt/") else None
        if base is None:
            raise ApiError("the previous step trains LoRA on a full checkpoint: continue from its checkpoint once it is "
                           "finished")
        return run, {"model": base, "adapters": jobs.RESULT, "folder": start["folder"], "source": source,
                     "extra": extra, "kind": "lora"}

    # B5: a waiting step starts later, without its account. Luntu ends it as soon as it learns that the account is blocked,
    # gone or may not run trainings any more.
    def withdraw_waiting(self, account: str, reason: str) -> None:
        for run in self.store.runs(account):
            if run["status"] == "waiting":
                self.withdrawn.setdefault(run["id"], reason)

    def check_waiting(self, account: str, permissions, blocked) -> None:
        if blocked:
            self.withdraw_waiting(account, "the account was blocked before this step could start")
        elif not control.allowed(permissions, "r.run"):
            self.withdraw_waiting(account, 'the account lost the permission "r.run" before this step could start')

    async def withdraw(self) -> None:
        for run_id, reason in list(self.withdrawn.items()):
            try:
                status, _ = await self.runner.call("POST", f"/jobs/{run_id}/withdraw", {"reason": reason})
            except RunnerUnavailable:
                return
            if status == 200:
                self.store.update_run(run_id, status="cancelled", error=reason, finished=signing_time())
            if status in (200, 404, 409):
                del self.withdrawn[run_id]

    def measured_speed(self, account: str, model: str, recipe: dict, backend: str = lotse.DEFAULT_BACKEND) -> dict | None:
        """The seconds per 1000 estimated tokens of the newest succeeded run of the account with the same model, recipe
        and training backend that logged a speed (T6), or None: an engine step is never estimated from an MS-SWIFT run."""
        for run in self.store.runs(account):
            if run["type"] not in jobs.TRAIN_TYPES.values() or run["status"] != "succeeded" or run["model"] != model:
                continue
            # The same recipe: the same command, tuner, quantization and preference method (KTO is no SimPO).
            if run.get("recipe") != recipe["id"] or not run.get("project"):
                continue
            if lotse.backend_of(runmeta.get(self.store, run["id"])["lotse"]) != backend:
                continue
            per_step = (runmeta.get(self.store, run["id"])["request"] or {}).get("tokens_per_step")
            if not isinstance(per_step, (int, float)) or per_step <= 0:
                continue
            try:
                with files.open_binary(self.run_folder(account, run["project"], run["id"]) / "train.log") as stream:
                    stream.seek(0, os.SEEK_END)
                    stream.seek(max(0, stream.tell() - TAIL_BYTES))
                    text = stream.read().decode("utf-8", "replace")
            except OSError:
                continue
            seconds = metrics.seconds_per_step(text)
            if seconds:
                return {"run": run["id"], "seconds_per_1k_tokens": round(seconds * 1000 / per_step, 4)}
        return None

    async def plan(self, account: str, body: dict) -> dict:
        return await StepPlan(self, account, body).result()


# Rule 11: a Lotse module that changed or wrote a checkpoint after training leaves lotse.json in it.
LOTSE_CHANGES = {"fisher-pullback": "pull-back", "graft": "transfer", "terminal-averaging": "averaging"}


def lotse_change(folder: Path) -> dict | None:
    """`{modules, text}` of a checkpoint that a Lotse module changed after training, or None."""
    try:
        document = json.loads(files.read_text(folder / "lotse.json"))
    except (OSError, ValueError):
        return None
    changes = document.get("changes") if isinstance(document, dict) else None
    modules = list(dict.fromkeys(str(change.get("module")) for change in changes or [] if isinstance(change, dict)
                                 and change.get("module")))
    if not modules:
        return None
    what = ", ".join(LOTSE_CHANGES.get(module, module) for module in modules)
    return {"modules": modules, "text": f"Lotse changed this checkpoint after training ({what}). Its evaluation values "
                                         "are from before the change: evaluate it again to compare."}


# T11: the comparison of two training runs.
# Arguments that Luntu derives: the start and the datasets of a run, which it shows itself, the split of the global batch
# over the hardware, and how the validation dataset is scored.
COMPARE_SKIP = (*jobs.MANAGED, "adapters", "ref_adapters", "resume_from_checkpoint", "per_device_train_batch_size",
                "gradient_accumulation_steps", "eval_use_evalscope", "eval_dataset", "eval_dataset_args", "eval_limit")


def model_label(model) -> str | None:
    """The model of a run as the comparison shows it: a model's name, or which run's checkpoint, never a worker path."""
    if not isinstance(model, str) or not model:
        return None
    if model == "@result":
        return "the result of the earlier step"
    parts = PurePosixPath(model).parts
    if parts[:2] == ("/", "models") and len(parts) > 2:
        return parts[-1]
    if parts[:3] == ("/", "runs", "luntu") and len(parts) > 6 and parts[-1].startswith("checkpoint-"):
        return f"{parts[-1]} of run {parts[5]}"
    return PurePosixPath(model).name or model


def compare(luntu: Luntu, a: dict, b: dict) -> dict:
    def side(run: dict) -> dict:
        item = luntu.run_item(run)
        found = item["checkpoints"]
        last = max(found, key=lambda entry: entry["step"]) if found else None
        best = next((entry for entry in found if entry.get("best")), None)
        final = {"step": last["step"], "train_loss": last.get("train_loss"), "token_acc": last.get("token_acc"),
                 "eval": last.get("eval") or {}} if last else None
        if final is not None and best:
            final["best"] = {"step": best["step"], "value": best.get("best_metric"), "metric_label": best["metric_label"]}
        return {key: item.get(key) for key in ("id", "title", "recipe", "status", "datasets", "created",
                                                "finished", "notes", "lotse")} | {"model": model_label(run["model"]), "final": final}

    def settings(run: dict) -> dict:
        found = {k: v for k, v in (run.get("arguments") or {}).items() if k not in COMPARE_SKIP}
        if (batch := (run.get("autobatch") or {}).get("global_batch")) is not None:
            found["global_batch_size"] = batch
        # Luntu evaluates at every saved checkpoint: only another rhythm is a setting of its own.
        if found.get("eval_steps") == found.get("save_steps"):
            found.pop("eval_steps", None)
        for name in jobs.DATASET_ARGUMENTS:
            if name in found:
                values = found[name] if isinstance(found[name], list) else [found[name]]
                found[name] = [luntu.input_dataset(run["account"], value) for value in values]
        # LTS-8: the Lotse modules are a setting that may differ.
        block = runmeta.get(luntu.store, run["id"])["lotse"]
        if isinstance(block, dict) and block.get("modules"):
            found["lotse"] = block["modules"]
        # The training backend by name, the default MS-SWIFT without one: a row when the two differ.
        found["lotse_backend"] = lotse.backend_of(block)
        return found
    left, right = settings(a), settings(b)
    names = sorted(set(left) | set(right))
    differing = [{"name": name, "a": left.get(name), "b": right.get(name)} for name in names
                 if left.get(name) != right.get(name)]
    return {"a": side(a), "b": side(b), "arguments": differing,
            "same": {"model": a["model"] == b["model"], "datasets": a["datasets"] == b["datasets"],
                     "recipe": a["recipe"] == b["recipe"]}}
