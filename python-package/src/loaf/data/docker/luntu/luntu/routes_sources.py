"""Sources."""

import asyncio
import hashlib
import os
from pathlib import Path
import shutil

from aiohttp import web

from . import jobs
from .common import extract_source_archive, fail, form_text, MAX_UPLOAD, NAME_TEXT
from .handlers import body, Handlers, route
from .store import ACTIVE, new_id


class SourceRoutes(Handlers):
    """Raw sources: list, upload, delete, import and prepare."""

    @route.get("/api/sources")
    async def list_sources(self, request):
        items = await asyncio.to_thread(self.luntu.source_folders)
        latest = {}
        for run in self.store.runs(request["account"]):
            if run["type"] == "prepare":
                latest.setdefault(run["repository"], {
                    "run": run["id"], "status": run["status"],
                    **({"progress": run["progress"], "phase": self.luntu.phases.get(run["id"])}
                       if run["status"] in ACTIVE and run["progress"] is not None else {}),
                    **({"failed": self.luntu.failures[run["id"]]["failed"],
                        "failed_percent": self.luntu.failures[run["id"]]["failed_percent"],
                        "failed_total_percent": self.luntu.failures[run["id"]]["failed_total_percent"]}
                       if run["status"] in ACTIVE and self.luntu.failures.get(run["id"]) else {})})
        return web.json_response([{**item, "prepared": latest.get(item["name"])} for item in items])

    async def save_source_archive(self, incoming: Path, filename: str, requested: str | None) -> web.Response:
        uploads = Path(self.settings.datasets) / "uploads"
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
        existing = {item["name"] for item in await asyncio.to_thread(self.luntu.source_folders)}
        if name in existing:
            fail("a dataset source with this name exists already", 409)
        extracted = uploads / f".extract-{new_id('s')}"
        shutil.rmtree(extracted, ignore_errors=True)
        await asyncio.to_thread(extract_source_archive, incoming, extracted)
        await asyncio.to_thread(os.replace, extracted, uploads / name)
        item = next(i for i in await asyncio.to_thread(self.luntu.source_folders) if i["name"] == name)
        return web.json_response(item, status=201)

    @route.post("/api/sources")
    async def upload_source(self, request):
        if request.content_type.startswith("application/json"):
            data = await body(request)
            requested = data.get("name")
            if requested is not None and not isinstance(requested, str):
                fail("the source name must be text")
            staged, filename, cleanup = await self.stage_host_file(request["account"], data.get("path"))
            try:
                return await self.save_source_archive(staged, filename, requested)
            finally:
                if cleanup:
                    staged.unlink(missing_ok=True)
        if not request.content_type.startswith("multipart/"):
            fail("send the archive as a multipart form with name and file, or as JSON with a host path")
        reader = await request.multipart()
        fields, incoming, digest, size = {}, None, hashlib.sha256(), 0
        uploads = Path(self.settings.datasets) / "uploads"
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
            return await self.save_source_archive(incoming, fields["filename"], fields.get("name"))
        finally:
            # The archive itself is never kept, only the folder unpacked from it.
            if incoming is not None:
                incoming.unlink(missing_ok=True)

    # An uploaded source goes with its folder; datasets imported or prepared from it are frozen copies and stay. Host
    # folders belong to the owner and are never deleted.
    @route.delete("/api/sources/{name}")
    async def delete_source(self, request):
        name = request.match_info["name"]
        folder, storage = await asyncio.to_thread(self.luntu.source_folder_path, name)
        if storage != "upload":
            fail("only uploaded sources can be deleted; a host folder belongs to the owner", 403)
        # A prepare job is recorded as queued before it is submitted, so the ledger knows every one of them.
        if any(run["type"] == "prepare" and run["repository"] == name for run in self.store.active_runs()):
            fail("this source is being prepared: wait for the job or cancel it", 409)
        # Rename first, so the source disappears at once and a failed removal leaves only a hidden folder.
        trash = folder.with_name(f".delete-{new_id('s')}")
        await asyncio.to_thread(os.replace, folder, trash)
        await asyncio.to_thread(shutil.rmtree, trash, True)
        return web.json_response({"deleted": name})

    @route.post("/api/sources/{name}/import")
    async def import_source(self, request):
        data = await body(request)
        name = data.get("name")
        if name is not None and not (isinstance(name, str) and NAME_TEXT.fullmatch(name.strip())):
            fail("the dataset name must be up to 80 characters")
        answer = await self.luntu.import_source(request["account"], request.match_info["name"], data.get("project") or None,
                                                name.strip() if name else None)
        return web.json_response(answer, status=201)

    @route.post("/api/sources/{name}/prepare")
    async def prepare_source(self, request):
        account, source = request["account"], request.match_info["name"]
        if not self.settings.prepare:
            fail("data preparation is not enabled ([luntu] prepare = false)", 403)
        data = await body(request)
        title, project = data.get("name"), data.get("project") or None
        if title is not None and not (isinstance(title, str) and NAME_TEXT.fullmatch(title.strip())):
            fail("the dataset name must be up to 80 characters")
        if project and not self.store.project(account, project):
            fail("no such training", 404)
        folder = await asyncio.to_thread(self.luntu.source_folder, source)
        if folder["mode"] != "prepare":
            fail("this source holds only JSONL files: import it instead")
        uploaded = folder.get("storage") == "Docker volume"
        if any(r["type"] == "prepare" and r["repository"] == source and r["status"] in ACTIVE for r in self.store.runs(account)):
            fail("this source is being prepared already", 409)
        run_id, dataset_id = new_id("r"), new_id("d")
        output = self.luntu.dataset_folder(account, dataset_id)
        self.luntu.submitting.add(run_id)
        self.store.add_run(account, {"id": run_id, "project": None, "type": "prepare", "recipe": None, "title": f"Prepare {source}",
                                     "model": None, "datasets": [dataset_id], "kind": "prepare", "repository": source,
                                     "arguments": {"project": project, "name": title.strip() if title else None,
                                                   "source_volume": uploaded}})
        try:
            try:
                output.mkdir(parents=True)
            except OSError as exc:
                self.store.delete_run(run_id)
                fail(f"cannot create the dataset folder: {exc}", 500)
            try:
                await self.submit(account, {"id": run_id}, {"id": run_id, "account": account, "type": jobs.PREPARE_TYPE,
                                                            "source": source, "dataset": dataset_id,
                                                            "source_volume": uploaded}, None)
            except BaseException:
                shutil.rmtree(output, ignore_errors=True)
                raise
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response({"id": run_id, "dataset": dataset_id}, status=201)
