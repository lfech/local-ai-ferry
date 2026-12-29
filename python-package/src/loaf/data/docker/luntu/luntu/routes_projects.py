"""Trainings."""

from aiohttp import web

from . import jobs
from .common import fail
from .handlers import body, Handlers, route
from .store import UNFINISHED


class ProjectRoutes(Handlers):
    """Trainings: list, create, rename and delete."""

    @route.get("/api/projects")
    async def list_projects(self, request):
        account = request["account"]
        found = self.store.everyone("projects") if self.reads_all(request) else self.store.projects(account)
        return web.json_response([self.luntu.project_item(p["account"], p, detail=False) | {"datasets": [], "runs": []}
                                  | await self.mark(request, p["account"]) for p in found])

    @route.post("/api/projects")
    async def create_project(self, request):
        data = await body(request)
        name, description = data.get("name"), data.get("description") or ""
        if not isinstance(name, str) or not jobs.NAME_TEXT.fullmatch(name.strip()) or not isinstance(description, str) or len(description) > 2000:
            fail("a training needs a name of up to 80 characters")
        if self.store.project_by_name(request["account"], name.strip()):
            fail("you already have a training with this name")
        project = self.store.create_project(request["account"], name.strip(), description)
        return web.json_response(self.luntu.project_item(request["account"], project), status=201)

    @route.get("/api/projects/{id}")
    async def get_project(self, request):
        project = self.own_project(request)
        return web.json_response(await self.marked_project(request, project))

    @route.post("/api/projects/{id}/rename")
    async def rename_project(self, request):
        project = self.own_project(request)
        account = request["account"]
        data = await body(request)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            fail("a training needs a name of up to 80 characters")
        name = name.strip()
        other = self.store.project_by_name(account, name)
        if other and other["id"] != project["id"]:
            fail("you already have a training with this name", 409)
        description = data.get("description", project["description"])
        if description is not None and not isinstance(description, str):
            fail("the description must be text")
        updated = self.store.rename_project(account, project["id"], name, description)
        return web.json_response(await self.marked_project(request, updated))

    @route.delete("/api/projects/{id}")
    async def delete_project(self, request):
        project = self.own_project(request)
        account = request["account"]
        if any(r["status"] in UNFINISHED for r in self.store.runs(account, project["id"])):
            fail("the training has a running or waiting job; cancel it first", 409)
        self.store.delete_project(account, project["id"])
        return web.json_response({"deleted": project["id"]})
