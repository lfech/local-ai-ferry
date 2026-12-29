"""Datasets."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from aiohttp import web

from . import control, datasets, jobs
from .common import ApiError, fail, form_text, MAX_UPLOAD, read_record
from .handlers import body, Handlers, route
from .store import ACTIVE, new_id, UNFINISHED


MAX_COLLECTION = 1000


class DatasetRoutes(Handlers):
    """Datasets: list, import, upload, generate, rename and delete."""

    @route.get("/api/datasets")
    async def list_datasets(self, request):
        account = request["account"]
        found = self.store.everyone("datasets") if self.reads_all(request) else self.store.datasets(account)
        items = [self.luntu.dataset_item(d["account"], d) | await self.mark(request, d["account"]) for d in found]
        return web.json_response(items + await asyncio.to_thread(self.luntu.source_items))

    @route.get("/api/datasets/{id}")
    async def get_dataset(self, request):
        self.acting(request, "datasets", request.match_info["id"])
        resolved = self.luntu.resolve_dataset(request["account"], request.match_info["id"], check=False)
        item = resolved["item"] | (await self.mark(request, request["account"]) if request.get("actor") else {})
        if resolved["importable"]:
            item = await asyncio.to_thread(self.luntu.source_item, item["id"], self.luntu.sources()[item["id"]])
        sample = [] if item["missing"] else await asyncio.to_thread(datasets.first_rows, resolved["local"])
        report = None if item["readonly"] or item["missing"] else read_record(resolved["local"].parent / "report.json")
        return web.json_response({**item, "sample": sample, **({"report": report} if report else {})})

    @route.post("/api/datasets/{id}/generate")
    async def generate_dataset(self, request):
        """Create a messages dataset from a text dataset with an Ollama chat model or a research model."""
        self.acting(request, "datasets", request.match_info["id"])
        account, source_id = request["account"], request.match_info["id"]
        data = await body(request)
        engine, model = data.get("engine"), data.get("model")
        project, title = data.get("project") or None, data.get("name")
        if title is not None and not (isinstance(title, str) and jobs.NAME_TEXT.fullmatch(title.strip())):
            fail("the dataset name must be up to 80 characters")
        if project and not self.store.project(account, project):
            fail("no such training", 404)
        if engine not in ("ollama", "swift"):
            fail("engine must be ollama or swift")
        resolved = self.luntu.resolve_dataset(account, source_id, check=False)
        item = resolved["item"]
        if resolved["importable"]:
            fail(f"import {item['name']} first: generation runs on a dataset file", 400)
        if item["missing"]:
            fail(f"dataset {item['name']} is missing: its file is gone", 400)
        if not item["valid"]:
            fail(f"dataset {item['name']} has errors: {item['errors'][0]}", 400)
        if item["format"] not in ("text", "text-label"):
            fail("generation needs a text dataset (PT JSONL with text rows)", 400)
        if engine == "ollama":
            if not isinstance(model, str) or not jobs.OLLAMA_NAME.fullmatch(model):
                fail("model must be a valid Ollama chat model name", 400)
        else:
            if not isinstance(model, str) or not jobs.MODEL_PATH.fullmatch(model):
                fail("model must be /models/NAME or /models/hub/NAME", 400)
            self.luntu.resolve_model(account, model)
        if any(r["type"] == jobs.GENERATE_TYPE and r["status"] in ACTIVE
               and (r.get("arguments") or {}).get("source") == source_id for r in self.store.runs(account)):
            fail("a generation from this dataset is already running", 409)
        run_id, dataset_id = new_id("r"), new_id("d")
        folder = self.luntu.dataset_folder(account, dataset_id)
        name = title.strip() if isinstance(title, str) and title.strip() else f"{item['name']} (messages)"
        self.luntu.submitting.add(run_id)
        self.store.add_run(account, {
            "id": run_id, "project": project, "type": jobs.GENERATE_TYPE, "recipe": None,
            "title": f"Generate messages from {item['name']}", "model": model, "datasets": [source_id],
            "kind": "generate", "repository": item["name"],
            "arguments": {"engine": engine, "model": model, "dataset": dataset_id, "source": source_id,
                          "source_path": resolved["path"], "name": name, "project": project}})
        try:
            await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=False)
            job = {"id": run_id, "account": account, "type": jobs.GENERATE_TYPE, "source": resolved["path"],
                   "dataset": dataset_id, "engine": engine, "model": model}
            await self.submit(account, {"id": run_id}, job, folder)
        except BaseException:
            self.store.delete_run(run_id)
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
            raise
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response({"id": run_id, "dataset": dataset_id}, status=201)

    @route.post("/api/datasets/collection")
    async def collect_datasets(self, request):
        """Put datasets into a named collection, which the lists show as one, or take them out of theirs (null)."""
        data = await body(request)
        ids, name = data.get("ids"), data.get("collection")
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_COLLECTION or not all(isinstance(i, str) for i in ids):
            fail(f"ids must list 1 to {MAX_COLLECTION} datasets")
        if name is not None and not (isinstance(name, str) and jobs.NAME_TEXT.fullmatch(name.strip())):
            fail("a collection needs a name of up to 80 characters")
        name = name.strip() if name else None
        # Every dataset is looked up before the first one changes.
        self.acting(request, "datasets", ids[0])
        account = request["account"]
        if any(self.store.dataset(account, identifier) is None for identifier in ids):
            fail("no such dataset", 404)
        for identifier in ids:
            self.store.collect_dataset(account, identifier, name)
            datasets.set_record(self.luntu.dataset_folder(account, identifier), collection=name)
        return web.json_response({"collection": name, "ids": ids})

    @route.post("/api/datasets/{id}/rename")
    async def rename_dataset(self, request):
        self.acting(request, "datasets", request.match_info["id"])
        account, identifier = request["account"], request.match_info["id"]
        item = self.store.dataset(account, identifier)
        if item is None:
            fail("no such dataset", 404)
        data = await body(request)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            fail("a dataset needs a name of up to 80 characters")
        name = name.strip()
        if any(d["name"] == name and d["id"] != identifier for d in self.store.datasets(account)):
            fail("you already have a dataset with this name", 409)
        self.store.rename_dataset(account, identifier, name)
        folder = self.luntu.dataset_folder(account, identifier)
        datasets.set_record(folder, name=name)
        return web.json_response(self.luntu.dataset_item(account, self.store.dataset(account, identifier)))

    @route.delete("/api/datasets/{id}")
    async def delete_dataset(self, request):
        if request.match_info["id"].startswith("downloads:"):
            return await self.delete_download(request, request.match_info["id"])
        if request.match_info["id"].startswith("sources:"):
            fail("the raw files of the dataset sources are the host folder, which Luntu mounts read-only: "
                 "change them on the host", 409)
        self.acting(request, "datasets", request.match_info["id"])
        account, identifier = request["account"], request.match_info["id"]
        if self.store.dataset(account, identifier) is None:
            fail("no such dataset", 404)
        if any(r["status"] in UNFINISHED and (
                # The path as a worker sees it, for the training and the validation dataset alike.
                f"/datasets/accounts/{identifier}/" in json.dumps(r.get("arguments") or {})
                or (r["type"] == jobs.GENERATE_TYPE and (r.get("arguments") or {}).get("source") == identifier))
               for r in self.store.runs(account)):
            fail("a running or waiting training uses this dataset; cancel it first", 409)
        self.store.delete_dataset(account, identifier)
        shutil.rmtree(self.luntu.dataset_folder(account, identifier), ignore_errors=True)
        return web.json_response({"deleted": identifier})

    async def delete_download(self, request, identifier: str):
        """A Hugging Face download is deleted as a whole: its repository folder in hub/ of the datasets volume (or a file
        directly in hub/), with every dataset file in it. Downloads are shared by every account, so control.py asks for
        m.edit, as for deleting models (CTL-10). Luntu only checks that no job uses it; the command guard checks the
        account and the entry again, deletes it in a helper container and records it in Activity (command
        dataset.delete). The answer is the queued command, which the page follows."""
        source = await asyncio.to_thread(lambda: self.luntu.sources().get(identifier))
        if source is None:
            fail("no such dataset", 404)
        entry = source["name"].split("/", 1)[0]
        used = re.compile(re.escape(f"/datasets/hub/{entry}") + r'[/"#\\]|' + re.escape(f"downloads:{entry}") + r'[:"\\]')
        for run in self.store.everyone("runs"):
            if run["status"] in UNFINISHED and used.search(json.dumps(run, default=str)):
                fail(f"the job {run['title']} ({run['id']}, {run['status']}) uses this download; "
                     "cancel it or let it end first", 409)
        try:
            status, answer = await self.command_guard.call("POST", "/system/commands", account=request["account"],
                                                           body={"type": "dataset.delete", "entry": entry})
        except control.GuardUnavailable as exc:
            raise ApiError(str(exc), 502) from exc
        if not isinstance(answer, dict):
            answer = {"error": f"the command guard answered {status}"}
        return web.json_response(answer, status=status)

    @route.post("/api/datasets/import")
    async def import_dataset(self, request):
        data = await body(request)
        project = data.get("project") or None
        name = data.get("name")
        if not isinstance(data.get("id"), str) or (name is not None and not (isinstance(name, str) and jobs.NAME_TEXT.fullmatch(name.strip()))):
            fail("import needs the id of a raw source and optionally a name")
        answer = await self.luntu.import_dataset(request["account"], data["id"], project, name.strip() if name else None)
        return web.json_response(answer, status=201)

    @route.post("/api/datasets")
    async def upload_dataset(self, request):
        account = request["account"]
        if request.content_type.startswith("application/json"):
            data = await body(request)
            requested = data.get("name")
            if requested is not None and not isinstance(requested, str):
                fail("the dataset name must be text")
            project = data.get("project") or None
            if project and not self.store.project(account, project):
                fail("no such training", 404)
            staged, filename, cleanup = await self.stage_host_file(account, data.get("path"))
            identifier = new_id("d")
            folder = self.luntu.dataset_folder(account, identifier)
            try:
                if filename.lower().endswith((".tar", ".tar.gz", ".tgz")):
                    fail("use the source upload for an archive; a dataset upload needs JSONL")
                if staged.stat().st_size > MAX_UPLOAD:
                    fail("the file is larger than 1 GiB", 413)
                name = (requested or "").strip() or Path(filename).stem or "dataset"
                if not jobs.NAME_TEXT.fullmatch(name):
                    fail("the dataset name must have up to 80 characters")
                await asyncio.to_thread(folder.mkdir, parents=True)
                sha256, size = await asyncio.to_thread(datasets.copy_with_digest, staged, folder / datasets.DATA_FILE)
                written = await asyncio.to_thread(self.luntu.write_dataset, account, identifier, name, folder, sha256, size,
                                                  {"type": "upload", "filename": filename, "path": data.get("path")})
                return web.json_response(self.luntu.register_dataset(account, identifier, project, name, written), status=201)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                self.store.db.execute("DELETE FROM datasets WHERE id = ?", (identifier,))
                raise
            finally:
                if cleanup:
                    staged.unlink(missing_ok=True)
        if not request.content_type.startswith("multipart/"):
            fail("send the dataset as a multipart form with name, project and file, or as JSON with a host path")
        reader = await request.multipart()
        fields, received = {}, None
        identifier = new_id("d")
        folder = self.luntu.dataset_folder(account, identifier)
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
            if project and not self.store.project(account, project):
                fail("no such training", 404)
            name = (fields.get("name") or "").strip() or Path(fields["filename"]).stem or "dataset"
            if not jobs.NAME_TEXT.fullmatch(name):
                fail("the dataset name must have up to 80 characters")
            os.replace(received, folder / datasets.DATA_FILE)
            written = await asyncio.to_thread(self.luntu.write_dataset, account, identifier, name, folder,
                                              digest.hexdigest(), size, {"type": "upload", "filename": fields["filename"]})
            return web.json_response(self.luntu.register_dataset(account, identifier, project, name, written), status=201)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            self.store.db.execute("DELETE FROM datasets WHERE id = ?", (identifier,))
            raise
