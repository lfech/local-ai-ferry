"""Models."""

import os
from pathlib import Path
import re
from urllib.parse import urlencode

from aiohttp import web

from . import jobs
from .common import export_options, fail
from .handlers import body, Handlers, refuse_export, requester_admin, route
from .store import ACTIVE, new_id


class ModelRoutes(Handlers):
    """Research and Ollama models, Hugging Face searches and downloads."""

    @route.get("/api/models")
    async def list_models(self, request):
        self.luntu.start_detection()
        found = self.luntu.checkpoints(request["account"])
        if self.reads_all(request):
            for owner in sorted({run["account"] for run in self.store.everyone("runs")} - {request["account"]}):
                marked = await self.mark(request, owner)
                found += [entry | marked for entry in self.luntu.checkpoints(owner)]
        return web.json_response({"models": self.luntu.model_list(), "checkpoints": found})

    @route.get("/api/ollama/models")
    async def ollama_models(self, request):
        ollama, error = await self.luntu.ollama_models()
        return web.json_response({"models": ollama, "error": error})

    async def hub_call(self, path: str, parameters: dict):
        status, answer = await self.luntu.runner.call("GET", f"{path}?{urlencode(parameters)}", timeout=60)
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 400 if status == 400 else 502)
        return answer

    def hub_query(self, request) -> str:
        if not self.luntu.settings.online:
            fail("downloads are not enabled ([online] enabled = false)", 403)
        query = request.query.get("q", "").strip()
        if not 1 <= len(query) <= 100 or any(ord(char) < 32 for char in query):
            fail("q must be text of 1 to 100 characters")
        return query

    @route.get("/api/hub/models")
    async def hub_models(self, request):
        query, kind = self.hub_query(request), request.query.get("kind", "chat")
        if kind not in ("chat", "research"):
            fail("kind must be chat or research")
        return web.json_response(await self.hub_call("/hub/models", {"kind": kind, "q": query}))

    # The dataset field of the Datasets page; the same permission (m.download) as the downloads it prepares.
    @route.get("/api/hub/datasets")
    async def hub_datasets(self, request):
        return web.json_response(await self.hub_call("/hub/datasets", {"q": self.hub_query(request)}))

    @route.get("/api/hub/files")
    async def hub_files(self, request):
        if not self.luntu.settings.online:
            fail("downloads are not enabled ([online] enabled = false)", 403)
        kind, repository = request.query.get("kind", "chat"), request.query.get("repository", "")
        if kind not in ("chat", "research"):
            fail("kind must be chat or research")
        if not jobs.REPOSITORY.fullmatch(repository):
            fail("repository must be owner/name")
        return web.json_response(await self.hub_call("/hub/files", {"kind": kind, "repository": repository}))

    @route.post("/api/models/rename")
    async def rename_research_model(self, request):
        data = await body(request)
        entry = self.luntu.workspace_model(data.get("model"))
        name = data.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", name):
            fail("a model name must use letters, digits, dots, hyphens and underscores, up to 96 characters")
        old = entry["path"].removeprefix("/models/")
        new = f"hub/{name}" if old.startswith("hub/") else name
        if new == old:
            return web.json_response(entry)
        if any(item["path"] == f"/models/{new}" for item in self.luntu.model_list()):
            fail("a research model with this name already exists", 409)
        status, answer = await self.luntu.runner.call("POST", "/models/rename", {"old": old, "new": new})
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 502 if status != 400 else 400)
        updated = next((item for item in self.luntu.model_list() if item["path"] == f"/models/{new}"), None)
        return web.json_response(updated or {"path": f"/models/{new}", "name": new})

    @route.post("/api/models/export/check")
    async def model_export_check(self, request):
        data = await body(request)
        entry = self.luntu.workspace_model(data.get("model"))
        raw = data.get("name")
        name = entry["export_name"] if raw is None or raw == "" else raw
        normalized = jobs.export_name(name)
        if normalized is None:
            fail("the model name must use lowercase letters, digits, dots, hyphens and underscores, with an optional :tag")
        checked = await self.luntu.check_export(normalized, account=request["account"], admin=requester_admin(request))
        return web.json_response({"model": entry["path"], **checked})

    @route.post("/api/models/export")
    async def model_export(self, request):
        data = await body(request)
        entry = self.luntu.workspace_model(data.get("model"))
        raw = data.get("name")
        name = entry["export_name"] if raw is None or raw == "" else raw
        normalized = jobs.export_name(name)
        if normalized is None:
            fail("the model name must use lowercase letters, digits, dots, hyphens and underscores, with an optional :tag")
        checked = await self.luntu.check_export(normalized, account=request["account"], admin=requester_admin(request))
        refuse_export(checked, normalized)
        options = export_options(data, allow_template=False)
        run_id = new_id("r")
        self.luntu.submitting.add(run_id)
        self.store.add_run(request["account"], {
            "id": run_id, "project": None, "type": jobs.EXPORT_TYPE, "recipe": None,
            "title": f"Export {normalized}", "model": entry["path"], "datasets": [], "kind": "export",
            "repository": None,
            "arguments": {"name": normalized, "model": entry["path"],
                          "source_model": entry["path"].rsplit("/", 1)[-1], **options}})
        admin_override = (requester_admin(request) and isinstance(checked.get("owner"), str) and bool(checked["owner"])
                          and checked["owner"] != request["account"])
        try:
            await self.submit(request["account"], {"id": run_id},
                              {"id": run_id, "account": request["account"], "type": jobs.EXPORT_TYPE,
                               "model": entry["path"], "name": normalized, **options,
                               **({"admin": True} if admin_override else {})}, None)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(self.store.run(request["account"], run_id)), status=201)

    @route.post("/api/models/promote")
    async def model_promote(self, request):
        data = await body(request)
        run_id = data.get("run_id")
        self.acting(request, "runs", run_id)
        account = request["account"]
        run = self.store.run(account, run_id) if isinstance(run_id, str) else None
        if run is None:
            fail("no such training step", 404)
        checkpoint_path = data.get("checkpoint")
        checkpoint = next((c for c in self.luntu.checkpoints(account, run) if c["path"] == checkpoint_path), None)
        if checkpoint is None:
            fail("checkpoint is not one of this training step's checkpoints", 404)
        raw = data.get("name")
        name = raw.strip().lower() if isinstance(raw, str) else ""
        if not jobs.RESEARCH_NAME.fullmatch(name) or name == "hub":
            fail("the research model name must use lowercase letters, digits, dots, hyphens and underscores (up to 64 characters)")
        models_root = Path(self.settings.models)
        target = models_root / name
        if os.path.lexists(target):
            fail(f"research model {name} already exists: choose another name", 409)
        active = [r for r in self.store.runs(account) if r["type"] == jobs.PROMOTE_TYPE and r["status"] in ACTIVE]
        if any((r.get("arguments") or {}).get("name") == name for r in active):
            fail(f"a job is already creating research model {name}", 409)
        relative = checkpoint["path"].removeprefix("/runs/")
        run_id = new_id("r")
        self.luntu.submitting.add(run_id)
        self.store.add_run(account, {
            "id": run_id, "project": run.get("project"), "type": jobs.PROMOTE_TYPE, "recipe": None,
            "title": f"Create model {name}", "model": f"/models/{name}", "datasets": [], "kind": "promote",
            "repository": None,
            "arguments": {"name": name, "checkpoint": relative, "source_run": run["id"],
                          "source_model": run.get("model")}})
        try:
            await self.submit(account, {"id": run_id},
                              {"id": run_id, "account": account, "type": jobs.PROMOTE_TYPE,
                               "checkpoint": relative, "name": name}, None)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(self.store.run(account, run_id)), status=201)

    @route.post("/api/ollama/delete")
    async def ollama_delete(self, request):
        data = await body(request)
        name = jobs.export_name(data.get("name"))
        if name is None:
            fail("the model name must be a valid Ollama model name")
        status, answer = await self.luntu.runner.call("POST", "/ollama/delete", {"name": name}, timeout=120)
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 502 if status != 400 else 400)
        return web.json_response(answer)

    @route.post("/api/ollama/rename")
    async def ollama_rename(self, request):
        data = await body(request)
        name, new_name = jobs.export_name(data.get("name")), jobs.export_name(data.get("new"))
        if name is None or new_name is None:
            fail("the model names must be valid Ollama model names")
        status, answer = await self.luntu.runner.call("POST", "/ollama/rename",
                                                      {"name": name, "new": new_name}, timeout=180)
        if status != 200:
            error = answer.get("error") if isinstance(answer, dict) else None
            fail(error or f"the runner answered {status}", 502 if status != 400 else 400)
        return web.json_response(answer)

    @route.post("/api/downloads")
    async def download(self, request):
        if not self.settings.online:
            fail("downloads are not enabled ([online] enabled = false)", 403)
        data = await body(request)
        job = {"type": "download", "kind": data.get("kind"), "repository": data.get("repository"),
               "revision": data.get("revision") or "main"}
        if errors := jobs.validate_download(job):
            fail("; ".join(errors), 400, errors=errors)
        run_id = new_id("r")
        self.luntu.submitting.add(run_id)
        self.store.add_run(request["account"], {"id": run_id, "project": None, "type": "download", "recipe": None,
                                                "title": f"Download {job['repository']}", "model": None, "datasets": None,
                                                "kind": job["kind"], "repository": job["repository"],
                                                "arguments": {"revision": job["revision"]}})
        try:
            await self.submit(request["account"], {"id": run_id}, {**job, "id": run_id, "account": request["account"]}, None)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response({"id": run_id}, status=201)
