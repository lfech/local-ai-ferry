"""What runs beside the requests: the runs' states, the index of the run folders and the pause of a restore."""

import asyncio
import json
from pathlib import Path
import re
import sqlite3
import time

from loaf.typed import present

from . import control, datasets, files, jobs, metrics, runmeta
from .backend import Luntu
from .common import DONE_STATUSES, LOG, NO_FOLDER, read_record, real_dirs, RunnerUnavailable, signing_time
from .store import ACTIVE


# --- Restored volumes ---
FOLDER_NAME = re.compile(r"[a-z0-9]{4,40}")
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
DATASET_PATH = re.compile(r"/datasets/accounts/([a-z0-9]{4,40})/")
REINDEX_SECONDS = 30.0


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
    """Copy the runner's view of every active job, and of every step that waits for another, into the ledger."""
    await luntu.withdraw()
    waiting = luntu.store.many("SELECT * FROM runs WHERE status = 'waiting'")
    for run in [*luntu.store.active_runs(), *waiting]:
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
            if run["status"] == "waiting":
                # T8: a waiting step never ran; the runner lost its record (it was removed by hand).
                outcome = ("cancelled", "the runner lost the waiting step; start it again")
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
            # T8: the checkpoint of the earlier run that a waiting step started from.
            result = answer.get("result")
            if isinstance(result, dict) and run["model"] == "@result" and run.get("project") \
                    and jobs.CHECKPOINT_NAME.fullmatch(str(result.get("checkpoint"))) \
                    and jobs.JOB_ID.fullmatch(str(result.get("run"))):
                path = (f"/runs/luntu/{run['account']}/{run['project']}/{result['run']}/{result['checkpoint']}")
                runmeta.put(luntu.store, run["id"], run["account"],
                            result={**{k: result.get(k) for k in ("run", "step", "rule", "metric", "value")},
                                    "metric_label": metrics.metric_label(result["metric"]) if result.get("metric") else None,
                                    "checkpoint": path})
                fields["model"] = path
                fields["arguments"] = jobs.with_result({"arguments": run["arguments"] or {}}, result["checkpoint"])["arguments"]
            if run["type"] in jobs.TRAIN_TYPES.values():
                # LTS-8: a training with Lotse modules names its phase (the reference statistics, then training).
                if answer["status"] in ACTIVE and answer.get("phase"):
                    luntu.phases[run["id"]] = answer["phase"]
                else:
                    luntu.phases.pop(run["id"], None)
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
                collection = record.get("collection")
                if not isinstance(sha256, str) or not isinstance(format_name, (str, type(None))) \
                        or not isinstance(errors, list) or not all(isinstance(error, str) for error in errors) \
                        or not isinstance(source, dict) or not isinstance(name, str):
                    raise TypeError("dataset fields")
                origin = source.get("type")
                if origin is not None and not isinstance(origin, str):
                    raise TypeError("source type")
                check = {"rows": rows, "format": format_name, "errors": errors}
                luntu.store.add_dataset(account.name, folder.name, None, name[:80], check, sha256, origin or "upload")
                if isinstance(collection, str) and collection:
                    luntu.store.collect_dataset(account.name, folder.name, collection[:80])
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
                # A volume that a restore is writing is indexed when it is complete.
                if not luntu.read_only and (last is None or time.monotonic() - last >= REINDEX_SECONDS):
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
# ends the pause: the ledger stays open and Luntu keeps serving. While a restore writes only the research volumes, Luntu
# stays open and refuses what would change them (access.py).
async def follow_freeze(luntu: Luntu, guard, wanted: bool, acknowledged: bool) -> bool:
    """Refuse changes of research data while the guard asks for it. Returns whether the guard knows that none is in flight."""
    was, luntu.read_only = luntu.read_only, wanted
    if wanted and not acknowledged and luntu.changing == 0:
        await guard.call("POST", "/pause/ack", body={"read_only": True})
        return True
    if was and not wanted:
        await guard.call("POST", "/pause/ack", body={"read_only": False})
        return False
    return acknowledged


async def watch_pause(luntu: Luntu, interval: float = 1.0):
    guard = present(luntu.guard)
    closed = frozen = False
    while True:
        try:
            status, state = await guard.call("GET", "/pause", timeout=5)
            if status == 200 and isinstance(state, dict):
                frozen = await follow_freeze(luntu, guard, bool(state.get("read_only")), frozen)
                if state.get("paused"):
                    luntu.paused = {**(luntu.paused or {}), "title": state.get("title"),
                                    "progress": state.get("progress")}
                    # Requests in flight finish first; the guard gives up the backup when they do not.
                    if not closed and luntu.busy == 0:
                        luntu.store.close()
                        closed = True
                        await guard.call("POST", "/pause/ack", body={"paused": True})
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
                    await guard.call("POST", "/pause/ack", body={"paused": False})
                    LOG.info("resumed after a backup")
        except control.GuardUnavailable:
            pass
        except Exception:
            LOG.exception("the pause check failed")
        await asyncio.sleep(interval)
