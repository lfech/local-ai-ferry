"""The base of the API's handlers: whose research a request reaches, and what the topics share (Issue 33)."""

from pathlib import Path
import shutil

from aiohttp import web

from loaf.typed import present

from . import control, jsonbody, lotse, runmeta
from .backend import Luntu
from .common import fail, RunnerUnavailable


class Route:
    """Marks a method of a handler class as the answer to a path, like aiohttp's RouteTableDef does for functions."""

    def __getattr__(self, method: str):
        def at(path: str):
            def mark(handler):
                handler.route = (method.upper(), path)
                return handler
            return mark
        return at


route = Route()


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
        data = await jsonbody.read(request)
    except ValueError as error:
        fail(str(error))
    if not isinstance(data, dict):
        fail("the body must be an object")
    return data


# --- Issue 33: the research of every account ---
def held(request) -> list:
    return (request.get("me") or {}).get("permissions") or []


class Handlers:
    """The handlers of one topic; `routes()` lists its marked methods in the order of the class."""

    def __init__(self, luntu: Luntu):
        self.luntu, self.store, self.settings = luntu, luntu.store, luntu.settings
        self.command_guard = present(luntu.guard)

    def routes(self) -> list[web.RouteDef]:
        return [web.route(handler.route[0], handler.route[1], getattr(self, name))
                for name, handler in vars(type(self)).items() if hasattr(handler, "route")]

    def acting(self, request, table: str, identifier) -> None:
        """When identifier names another account's project, dataset or run and this account reaches it (r.all to read,
        r.all.write to change), the request acts for that account from here on: its account is the owner's, and
        `actor` keeps the signed-in one. Without the permission the item stays unknown (404)."""
        account = request["account"]
        owner = self.store.owner(table, identifier)
        if owner is None or owner == account or request.get("actor"):
            return
        if control.reaches_all(held(request), request.method, request.path):
            request["actor"], request["account"] = account, owner

    async def owner_names(self, request) -> dict:
        """The names of the accounts by ID, once per request; an ID stands for a name that the guard does not know."""
        if "owner_names" not in request:
            try:
                status, answer = await self.command_guard.call("GET", "/research/owners", account=request.get("actor")
                                                               or request["account"])
            except control.GuardUnavailable:
                status, answer = 502, None
            request["owner_names"] = answer if status == 200 and isinstance(answer, dict) else {}
        return request["owner_names"]

    async def mark(self, request, owner: str) -> dict:
        """What marks another account's item: its owner and whether this account may change it (r.all.write)."""
        if owner == (request.get("actor") or request["account"]):
            return {}
        name = (await self.owner_names(request)).get(owner)
        return {"owner": {"id": owner, "name": name if isinstance(name, str) else owner},
                "read_only": control.WRITE_ALL not in held(request)}

    async def marked_project(self, request, project: dict) -> dict:
        """A training with its datasets and runs; another account's carry its owner and read_only, as in the lists."""
        item = self.luntu.project_item(project["account"], project)
        if marked := await self.mark(request, project["account"]):
            item.update(marked)
            for nested in (*item["datasets"], *item["runs"]):
                nested.update(marked)
        return item

    def reads_all(self, request) -> bool:
        return control.READ_ALL in held(request)

    def own_project(self, request) -> dict:
        self.acting(request, "projects", request.match_info["id"])
        project = self.store.project(request["account"], request.match_info["id"])
        if not project:
            fail("no such training", 404)
        return project

    def own_run(self, request) -> dict:
        self.acting(request, "runs", request.match_info["id"])
        run = self.store.run(request["account"], request.match_info["id"])
        if not run:
            fail("no such run", 404)
        return run

    async def shared_run(self, request, identifier: str, missing: str = "no such run") -> tuple[dict, dict]:
        """A run to read, and what marks it as another account's: its owner sees it, and so does `r.all`."""
        account = request.get("actor") or request["account"]
        if run := self.store.run(account, identifier):
            return run, {}
        run = self.store.one("SELECT * FROM runs WHERE id = ?", identifier) if self.reads_all(request) else None
        if not run:
            fail(missing, 404)
        return run, await self.mark(request, run["account"])

    async def submit(self, account: str, run: dict, job: dict, folder: Path | None):
        """Queue the job at the runner; on refusal remove the run and its folder and report the reasons."""
        if lotse.needs_lotse(job.get("lotse")) and isinstance(job.get("account"), str):
            # LTS-2: the account's Lotse statistics cache below ui/, which the worker mounts writable.
            try:
                (Path(self.settings.runs) / lotse.cache_folder(job["account"])).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self.store.delete_run(run["id"])
                runmeta.drop(self.store, run["id"])
                if folder:
                    shutil.rmtree(folder, ignore_errors=True)
                fail(f"cannot create the Lotse statistics cache: {exc}", 500)
        try:
            status, answer = await self.luntu.runner.call("POST", "/jobs", job)
        except RunnerUnavailable:
            status, answer = 502, {"error": "the runner is not reachable"}
        if status >= 400:
            self.store.delete_run(run["id"])
            runmeta.drop(self.store, run["id"])
            if folder:  # new for this run: at most the links to checkpoints of the run that it resumes
                shutil.rmtree(folder, ignore_errors=True)
            fail(answer.get("error", "the runner refused the job"), 400 if status == 400 else 502)

    async def stage_host_file(self, account: str, raw) -> tuple[Path, str, bool]:
        """Copy a host path through the guard into the shared state volume; return the staged file, name and cleanup."""
        if not isinstance(raw, str) or not raw.strip():
            fail("a host path is required")
        host = Path(raw)
        if not host.is_absolute():
            fail("the host path must be absolute")
        if self.luntu.guard is not None:
            try:
                status, answer = await self.luntu.guard.call("POST", "/host/file", account=account,
                                                             body={"path": raw}, timeout=300)
            except control.GuardUnavailable as exc:
                fail(str(exc), 503)
            if status != 200:
                message = answer.get("error") if isinstance(answer, dict) else None
                fail(message or "cannot read the host path", status if 400 <= status < 500 else 502)
            key = answer.get("key") if isinstance(answer, dict) else None
            if not isinstance(key, str) or not key:
                fail("the command guard returned no staged file", 502)
            staged = Path(self.settings.state) / key
            if not staged.is_file():
                fail("the staged host file is missing", 500)
            return staged, str(answer.get("name") or host.name), True
        if host.is_file():
            return host, host.name, False
        fail("no such host path", 404)
