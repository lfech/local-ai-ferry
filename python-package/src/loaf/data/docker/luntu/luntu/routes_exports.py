"""Exports."""

from pathlib import Path

from aiohttp import web

from . import jobs
from .common import export_options, fail
from .handlers import body, Handlers, refuse_export, requester_admin, route
from .store import new_id


class ExportRoutes(Handlers):
    """A checkpoint as a model of Ollama."""

    # RUI-17: the Release step reads the newest checkpoint's default name and checks and starts an export job.
    @route.get("/api/runs/{id}/export")
    async def export_run(self, request):
        run = self.own_run(request)
        account = request["account"]
        newest = self.luntu.export_checkpoint(account, run)
        if not newest:
            fail("the run has no checkpoint yet", 404)
        return web.json_response({"checkpoint": newest["path"], "rule": "best" if newest.get("best") else "last",
                                  "name": self.luntu.default_export_name(account, run, newest)})

    @route.post("/api/runs/{id}/export/check")
    async def export_check(self, request):
        run = self.own_run(request)
        account = request["account"]
        newest = self.luntu.export_checkpoint(account, run)
        if not newest:
            fail("the run has no checkpoint yet", 404)
        data = await body(request)
        name = self.luntu.export_name_for(account, run, newest, data)
        return web.json_response(await self.luntu.check_export(name, account=account, admin=requester_admin(request)))

    # RUI-17, EXP-5: an export job is created only for a free or replaceable name; it has no folder below ui/.
    @route.post("/api/runs/{id}/export")
    async def start_export(self, request):
        run = self.own_run(request)
        account = request["account"]
        newest = self.luntu.export_checkpoint(account, run)
        if not newest:
            fail("the run has no checkpoint yet", 404)
        data = await body(request)
        name = self.luntu.export_name_for(account, run, newest, data)
        checked = await self.luntu.check_export(name, account=account, admin=requester_admin(request))
        refuse_export(checked, name)
        chosen = newest
        if data.get("checkpoint") is not None:
            requested = data.get("checkpoint")
            if not isinstance(requested, str):
                fail("checkpoint must be the path of one of the run's checkpoints")
            chosen = next((c for c in self.luntu.checkpoints(account, run) if c["path"] == requested), None)
            if chosen is None:
                fail("checkpoint is not one of this run's checkpoints", 404)
        relative = chosen["path"].removeprefix("/runs/")
        source = self.luntu.export_source_model(chosen)
        if not source and isinstance(run.get("model"), str):
            source = Path(run["model"]).name
        options = export_options(data)
        run_id = new_id("r")
        self.luntu.submitting.add(run_id)
        # A repeated Release stage resets its shown export output; earlier export jobs stay on disk and in Runs.
        old_exports = [r["id"] for r in self.store.runs(account, run["project"]) if r["type"] == jobs.EXPORT_TYPE]
        if old_exports:
            self.store.hide_runs(run["project"], ("release",), old_exports)
        self.store.add_run(account, {"id": run_id, "project": run["project"], "type": jobs.EXPORT_TYPE, "recipe": None,
                                     "title": f"Export {name}", "model": run["model"], "datasets": [], "kind": "export",
                                     "repository": None,
                                     "arguments": {"name": name, "checkpoint": relative,
                                                   "source_model": source or "model", **options}})
        try:
            admin_override = (requester_admin(request) and isinstance(checked.get("owner"), str)
                              and bool(checked["owner"]) and checked["owner"] != account)
            await self.submit(account, {"id": run_id}, {"id": run_id, "account": account, "project": run["project"],
                                                    "type": jobs.EXPORT_TYPE, "checkpoint": relative, "name": name,
                                                    **options,
                                                    **({"admin": True} if admin_override else {})}, None)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(self.store.run(account, run_id)), status=201)
