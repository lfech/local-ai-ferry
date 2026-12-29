"""Checkpoints."""

import asyncio
import json
from pathlib import Path
import shutil

from aiohttp import web

from . import files, jobs, runmeta
from .common import ApiError, fail
from .handlers import body, Handlers, route
from .store import new_id, UNFINISHED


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
    # A question in `text` with its answer in `label` (the format text-label).
    if isinstance(row.get("text"), str) and row["text"].strip() and isinstance(row.get("label"), str) and row["label"].strip():
        return {"question": row["text"], "answer": row["label"]}
    return None


MAX_EVALUATION_DATASETS = 200


class CheckpointRoutes(Handlers):
    """Checkpoints and their evaluations."""

    @staticmethod
    def evaluation_rows(item: dict, local: Path) -> tuple[str, list[dict]]:
        """How a dataset is scored (`qa` by its answers, `text` by its loss) and its normalized rows."""
        if item.get("missing") or not local.is_file():
            raise ApiError(f"dataset {item['name']} is missing: its file is gone")
        if not item.get("valid"):
            raise ApiError(f"dataset {item['name']} has errors: {(item.get('errors') or ['invalid data'])[0]}")
        text = item.get("format") == "text"
        if not text and item.get("format") not in ("messages", "query-response", "text-label"):
            raise ApiError("evaluation needs a text (PT), text-label, messages or query-response dataset")
        rows = []
        # Rows end at "\n" alone: str.splitlines() would also split at U+2028, which JSON strings may hold.
        for number, line in enumerate(local.read_text(encoding="utf-8").split("\n"), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                record = None
            if text:
                if not isinstance(record, dict) or not isinstance(record.get("text"), str) or not record["text"].strip():
                    raise ApiError(f"dataset {item['name']} line {number} needs a non-empty text field")
                rows.append({"text": record["text"]})
            elif converted := evaluation_row(record) if isinstance(record, dict) else None:
                rows.append(converted)
        if not rows:
            raise ApiError(f"dataset {item['name']} has no text rows to evaluate" if text else
                           f"dataset {item['name']} has no rows with a question and an answer for evaluation")
        return "text" if text else "qa", rows

    def evaluation_datasets(self, account: str, data: dict) -> list[tuple[dict, Path]]:
        """The chosen datasets with their files; none for prompts."""
        ids = data.get("dataset_ids") or []
        if not isinstance(ids, list) or not all(isinstance(identifier, str) for identifier in ids):
            raise ApiError("dataset_ids must list datasets")
        if len(ids) > MAX_EVALUATION_DATASETS or len(set(ids)) != len(ids):
            raise ApiError(f"an evaluation takes up to {MAX_EVALUATION_DATASETS} different datasets")
        found = []
        for identifier in ids:
            resolved = self.luntu.resolve_dataset(account, identifier, check=False)
            if resolved["importable"]:
                raise ApiError(f"import {resolved['item']['name']} first: evaluation runs on a dataset file")
            found.append((resolved["item"], resolved["local"]))
        # The same choice gives the same file, and so comparable results, in whatever order it was made.
        return sorted(found, key=lambda one: (one[0]["name"], one[0]["id"]))

    def write_evaluation(self, chosen: list[tuple[dict, Path]], folder: Path) -> str:
        """Write the rows of the datasets, one dataset after the other, as one dataset.jsonl and return the mode. For
        more than one dataset, parts.json says which rows are whose, so that the worker scores each of them."""
        found = [(item, *self.evaluation_rows(item, local)) for item, local in chosen]
        modes = {mode for _, mode, _ in found}
        if len(modes) > 1:
            raise ApiError("evaluate text datasets apart from questions and answers: the first are scored by loss, the "
                           "others by their answers")
        with open(folder / "dataset.jsonl", "w", encoding="utf-8", newline="\n") as stream:
            for _, _, rows in found:
                stream.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        if len(found) > 1:
            (folder / "parts.json").write_text(json.dumps(
                [{"name": item["name"], "rows": len(rows)} for item, _, rows in found], ensure_ascii=False) + "\n",
                encoding="utf-8")
        return modes.pop()

    def evaluation_name(self, account: str, items: list[dict]) -> str:
        """What the datasets are called together: one by its name, several by their collection, or by the first one and
        how many more."""
        first = items[0]
        if len(items) == 1:
            return first["name"]
        together = (first.get("collection"), first["source"] == "downloads", first.get("folder"))
        if first.get("collection") and all(
                (item.get("collection"), item["source"] == "downloads", item.get("folder")) == together for item in items):
            whole = sum(1 for name in self.luntu.sources() if name.startswith(f"downloads:{first['folder']}:")) \
                if first.get("folder") else sum(d["collection"] == first["collection"] for d in self.store.datasets(account))
            return first["collection"] + ("" if len(items) == whole else f" ({len(items)} of {whole})")
        return f"{first['name']} and {len(items) - 1} more"

    @staticmethod
    def write_prompts(prompts, folder: Path) -> None:
        """Write the question and answer lines of the form as dataset.jsonl."""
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
            return
        raise ApiError("choose a dataset or provide question | answer prompts")

    @route.post("/api/checkpoints/evaluate")
    async def evaluate_checkpoint(self, request):
        data = await body(request)
        target_model = data.get("model")
        run_id = data.get("run_id")
        if not (isinstance(target_model, str) and target_model):
            self.acting(request, "runs", run_id)
        account = request["account"]
        if isinstance(target_model, str) and target_model:
            if not jobs.MODEL_PATH.fullmatch(target_model):
                fail("model must be /models/NAME or /models/hub/NAME", 400)
            self.luntu.resolve_model(account, target_model)
            target_kind, run, checkpoint = "model", None, None
            default_models = ["model", "base"]
        else:
            if target_model not in (None, ""):
                fail("model must be /models/NAME or /models/hub/NAME", 400)
            run = self.store.run(account, run_id) if isinstance(run_id, str) else None
            if run is None:
                fail("no such training step", 404)
            checkpoint_path = data.get("checkpoint")
            checkpoint = next((c for c in self.luntu.checkpoints(account, run) if c["path"] == checkpoint_path), None)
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
            self.luntu.resolve_model(account, base_model)
        elif target_kind == "checkpoint":
            arguments = self.luntu.checkpoint_arguments(checkpoint)
            model = arguments.get("model")
            base_model = model if isinstance(model, str) and jobs.MODEL_PATH.fullmatch(model) else None
            if base_model is None:
                name = self.luntu.export_source_model(checkpoint)
                base_model = f"/models/{name}" if name and jobs.MODEL_PATH.fullmatch(f"/models/{name}") else None
        if "base" in models and base_model is None:
            fail("choose a base research model to evaluate" if target_kind == "model"
                 else "this checkpoint names no base research model to evaluate", 400)
        chosen = self.evaluation_datasets(account, data)
        dataset_name, mode = self.evaluation_name(account, [item for item, _ in chosen]) if chosen else "prompts", "qa"
        eval_id = new_id("r")
        folder = self.luntu.evaluation_folder(eval_id)
        self.luntu.submitting.add(eval_id)
        try:
            try:
                folder.mkdir(parents=True)
                if chosen:
                    mode = await asyncio.to_thread(self.write_evaluation, chosen, folder)
                else:
                    self.write_prompts(data.get("prompts"), folder)
            except ApiError:
                shutil.rmtree(folder, ignore_errors=True)
                raise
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
            if data.get("dataset_ids"):
                run_arguments["dataset_ids"] = data["dataset_ids"]
            self.store.add_run(account, {
                "id": eval_id, "project": run.get("project") if run else None, "type": jobs.EVALUATE_TYPE,
                "recipe": None, "title": "Evaluate checkpoint" if checkpoint else "Evaluate model",
                "model": target_model or base_model, "datasets": [], "kind": "evaluate", "repository": None,
                "arguments": run_arguments})
            try:
                await self.submit(account, {"id": eval_id}, job, None)
            except BaseException:
                self.store.delete_run(eval_id)
                shutil.rmtree(folder, ignore_errors=True)
                raise
        finally:
            self.luntu.submitting.discard(eval_id)
        return web.json_response(self.luntu.run_item(self.store.run(account, eval_id)), status=201)

    @route.post("/api/checkpoints/delete")
    async def delete_checkpoint(self, request):
        data = await body(request)
        path = data.get("path")
        # /runs/luntu/ACCOUNT/PROJECT/RUN/...: the run whose checkpoint it is.
        parts = path.split("/") if isinstance(path, str) else []
        if len(parts) > 5 and parts[:3] == ["", "runs", "luntu"]:
            self.acting(request, "runs", parts[5])
        account = request["account"]
        checkpoint = next((c for c in self.luntu.checkpoints(account) if c["path"] == path), None)
        if checkpoint is None:
            fail("no such checkpoint", 404)
        relative = checkpoint["path"].removeprefix("/runs/")
        for run in self.store.runs(account):
            if run["status"] not in UNFINISHED:
                continue
            arguments = run.get("arguments") or {}
            if run["status"] == "waiting" and runmeta.get(self.store, run["id"])["after"] == checkpoint["run_id"]:
                fail(f"the waiting step {run['id']} may start from this checkpoint; cancel it first", 409)
            if arguments.get("checkpoint") == relative or run.get("model") == checkpoint["path"]:
                fail(f"checkpoint is in use by job {run['id']}; cancel it first", 409)
        folder = self.luntu.checkpoint_folder(checkpoint)
        runs_root = Path(self.luntu.settings.runs).resolve()
        resolved = folder.resolve()
        if folder.is_symlink() or not resolved.is_relative_to(runs_root) or not resolved.is_dir():
            fail("no such checkpoint", 404)
        try:
            await asyncio.to_thread(shutil.rmtree, resolved)
        except OSError as exc:
            fail(f"cannot delete the checkpoint: {exc}", 500)
        return web.json_response({"deleted": checkpoint["path"]})

    @route.get("/api/evaluations")
    async def list_evaluations(self, request):
        account = request["account"]
        found = []
        for run in reversed(self.store.everyone("runs") if self.reads_all(request) else self.store.runs(account)):
            if run["type"] != jobs.EVALUATE_TYPE:
                continue
            result = None
            try:
                result = json.loads(files.read_text(self.luntu.evaluation_folder(run["id"]) / "result.json"))
            except (OSError, ValueError):
                pass
            item = self.luntu.run_item(run)
            item["result"] = result
            item["arguments"] = run.get("arguments") or {}
            found.append(item | await self.mark(request, run["account"]))
        return web.json_response(found)
