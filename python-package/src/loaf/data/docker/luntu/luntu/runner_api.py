"""The HTTP API of the runner: Luntu's bearer key on every request, and the gate's actor token for what an account does."""

import asyncio
import hmac
import logging
from pathlib import Path
import re
from typing import TYPE_CHECKING

from aiohttp import web

from loaf import actor

from . import jobs, jsonbody
from .dockerapi import DockerError

if TYPE_CHECKING:
    from .runner import Job, Runner

LOG = logging.getLogger("luntu.runner")
# The permission that starts a job type, which also cancels the account's own job of that type.
CANCEL_PERMISSIONS = {jobs.DOWNLOAD_TYPE: "m.download", jobs.EXPORT_TYPE: "r.publish"}
FINGERPRINT = re.compile(r"[0-9a-f]{1,64}")
RESEARCH_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")


class Refused(Exception):
    """The answer to a request that the runner does not carry out."""

    def __init__(self, message: str, status: int = 400, errors: list | None = None):
        super().__init__(message)
        self.status, self.errors = status, errors


def acts_for(claims, account) -> bool:
    """A job of the signed-in account, or of another one for an account that changes all research (Issue 33)."""
    return account == claims["account"] or (
        isinstance(account, str) and {"r.all", "r.all.write"} <= set(claims["permissions"]))


def research_model_path(value) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.removeprefix("hub/")
    return value if RESEARCH_MODEL_NAME.fullmatch(name) and name != "hub" else None


async def json_object(request) -> dict:
    try:
        data = await jsonbody.read(request)
    except ValueError as error:
        raise Refused(str(error)) from None
    if not isinstance(data, dict):
        raise Refused("the body must be an object")
    return data


async def upstream(call, what: str, failed: str):
    """What Ollama or Hugging Face answered through a helper of the runner; its failure is logged and answered with 502."""
    try:
        return web.json_response(await call)
    except Exception as exc:
        LOG.warning("%s failed: %s", what, exc)
        raise Refused(str(exc)[:400] or f"{failed} failed", 502) from exc


async def host_load() -> dict:
    """The load of the processors and the memory of the host, as far as /proc tells."""
    found = {}
    try:
        first = Path("/proc/stat").read_text().splitlines()[0].split()
        await asyncio.sleep(0.1)
        second = Path("/proc/stat").read_text().splitlines()[0].split()
        a = [int(value) for value in first[1:9]]
        b = [int(value) for value in second[1:9]]
        total = sum(b) - sum(a)
        idle = (b[3] + b[4]) - (a[3] + a[4])
        if total > 0:
            found["cpu"] = round(100 * (1 - idle / total), 1)
        memory = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            name, _, value = line.partition(":")
            if name in ("MemTotal", "MemAvailable"):
                memory[name] = int(value.strip().split()[0]) // 1024
        if "MemTotal" in memory and "MemAvailable" in memory:
            found["memory_total_mib"] = memory["MemTotal"]
            found["memory_used_percent"] = round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1)
    except (OSError, ValueError, IndexError, ZeroDivisionError):
        pass
    return found


class RunnerApi:
    def __init__(self, runner: "Runner"):
        self.runner = runner

    @web.middleware
    async def authenticate(self, request, handler):
        if request.path != "/health":
            supplied = request.headers.get("Authorization", "")
            if not hmac.compare_digest(supplied.encode(), f"Bearer {self.runner.key}".encode()):
                return web.json_response({"error": "unauthorized"}, status=401)
        return await handler(request)

    @web.middleware
    async def errors(self, request, handler):
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Refused as exc:
            return web.json_response({"error": str(exc), **({"errors": exc.errors} if exc.errors else {})}, status=exc.status)
        except (DockerError, RuntimeError, OSError, asyncio.TimeoutError) as exc:
            LOG.warning("%s %s: %s", request.method, request.path, exc)
            return web.json_response({"error": f"the runner could not reach Docker: {exc}"[:400]}, status=502)

    def claims(self, request, *required: str) -> dict:
        """What the actor token says, when it holds every required permission."""
        claims = actor.verify(self.runner.actor_key, request.headers.get(actor.ACTOR_HEADER))
        if claims is None:
            raise Refused("unauthorized", 401)
        if any(permission not in claims["permissions"] for permission in required):
            raise Refused("forbidden", 403)
        return claims

    def find(self, request) -> "Job":
        job = self.runner.jobs.get(request.match_info["id"])
        if job is None:
            raise Refused("no such job", 404)
        return job

    # --- Jobs ---
    async def health(self, request):
        return web.json_response({"ok": True})

    async def post_job(self, request):
        try:
            spec = await jsonbody.read(request)
        except ValueError as error:
            raise Refused(str(error), errors=[str(error)]) from None
        if not isinstance(spec, dict):
            raise Refused("the job must be an object", errors=["the job must be an object"])
        kind = spec.get("type")
        required = "m.download" if kind == jobs.DOWNLOAD_TYPE else "r.publish" if kind == jobs.EXPORT_TYPE else "r.run"
        claims = self.claims(request, required)
        if not acts_for(claims, spec.get("account")):
            raise Refused("not your account", 403)
        if spec.get("admin") and "x.users" not in (claims.get("permissions") or ()):
            raise Refused("admin export replacement needs x.users", 403)
        job, errors = await self.runner.submit(spec)
        if errors:
            raise Refused("; ".join(errors), errors=errors)
        return web.json_response(job.public(), status=202)

    async def get_job(self, request):
        return web.json_response(self.find(request).public())

    async def cancel_job(self, request):
        claims = self.claims(request)
        if not {"r.run", *CANCEL_PERMISSIONS.values()} & set(claims["permissions"]):
            raise Refused("forbidden", 403)
        job = self.find(request)
        # Whoever may start a job type may cancel their own job of that type.
        if CANCEL_PERMISSIONS.get(job.spec.get("type"), "r.run") not in claims["permissions"]:
            raise Refused("forbidden", 403)
        if not acts_for(claims, job.spec.get("account")):
            raise Refused("not your account", 403)
        await self.runner.cancel(job)
        return web.json_response(job.public())

    async def withdraw_job(self, request):
        """Luntu ends a step that still waits when its account may not run it any more. No actor token exists then, so
        the runner key is enough; the route ends nothing that has started."""
        job = self.find(request)
        try:
            reason = (await jsonbody.read(request)).get("reason")
        except (ValueError, AttributeError):
            raise Refused("the body must be an object") from None
        if job.status != "waiting":
            raise Refused(f"the job is {job.status}, not waiting", 409)
        await self.runner.cancel(job, str(reason)[:300] if reason else None)
        return web.json_response(job.public())

    async def job_log(self, request):
        job = self.find(request)
        offset = int(request.query.get("offset", "0")) if request.query.get("offset", "0").isdigit() else 0
        return web.json_response({"lines": job.lines[offset:], "next": len(job.lines), "status": job.status})

    # --- The host and the worker image ---
    async def gpus(self, request):
        return web.json_response({**await self.runner.gpu_info(), **await host_load()})

    async def schema(self, request):
        try:
            return web.json_response(await self.runner.schema(request.match_info["command"]))
        except KeyError:
            raise Refused("the command is pt, sft or rlhf", 404) from None

    async def lotse_manifest(self, request):
        """LTS-7: Lotse's manifest with the plugins and the pin of the release, for Luntu's lists and checks."""
        try:
            answer = await self.runner.lotse_view()  # with each training backend's state and sentence
        except RuntimeError as exc:
            raise Refused(str(exc), 503) from None
        return web.json_response({**answer["manifest"], "release": answer["release"]})

    async def models(self, request):
        fingerprint = request.query.get("fingerprint", "")
        if not FINGERPRINT.fullmatch(fingerprint):
            raise Refused("fingerprint must be hex")
        return web.json_response(await self.runner.model_types(fingerprint))

    # --- Models of Hugging Face, the research volume and Ollama ---
    async def ollama_models(self, request):
        async def listed():
            return {"models": await self.runner.ollama_models()}
        return await upstream(listed(), "Ollama model list", "the model list")

    def hub_kind(self, request) -> str:
        self.claims(request, "m.download")
        kind = request.query.get("kind", "chat")
        if kind not in ("chat", "research"):
            raise Refused("kind must be chat or research")
        return kind

    async def hub_answer(self, action: dict, what: str, failed: str):
        if not self.runner.config.online or not self.runner.config.online_network:
            raise Refused("downloads are not enabled ([online] enabled = false)", 403)
        return await upstream(self.runner.hub_lookup(action), what, failed)

    @staticmethod
    def hub_query(request) -> str:
        query = request.query.get("q", "").strip()
        if not 1 <= len(query) <= 100 or any(ord(char) < 32 for char in query):
            raise Refused("q must be text of 1 to 100 characters")
        return query

    async def hub_models(self, request):
        kind = self.hub_kind(request)
        return await self.hub_answer({"action": "search", "kind": kind, "query": self.hub_query(request)},
                                     "Hugging Face search", "the Hugging Face search")

    async def hub_datasets(self, request):
        self.claims(request, "m.download")
        return await self.hub_answer({"action": "datasets", "query": self.hub_query(request)},
                                     "Hugging Face dataset search", "the Hugging Face search")

    async def hub_files(self, request):
        kind, repository = self.hub_kind(request), request.query.get("repository", "")
        if not jobs.REPOSITORY.fullmatch(repository):
            raise Refused("repository must be owner/name")
        return await self.hub_answer({"action": "files", "kind": kind, "repository": repository}, "Hugging Face file lookup",
                                     "the Hugging Face lookup")

    async def rename_research_model(self, request):
        self.claims(request, "m.edit")
        data = await json_object(request)
        old, new = research_model_path(data.get("old")), research_model_path(data.get("new"))
        if old is None or new is None or old.startswith("hub/") != new.startswith("hub/"):
            raise Refused("old and new must be NAME or hub/NAME within the same folder")
        return await upstream(self.runner.rename_research_model(old, new), "Research model rename", "the rename")

    async def ollama_delete(self, request):
        self.claims(request, "m.edit")
        name = jobs.export_name((await json_object(request)).get("name"))
        if name is None:
            raise Refused("name must be a valid Ollama model name")
        return await upstream(self.runner.ollama_delete(name), "Ollama delete", "the delete")

    async def ollama_rename(self, request):
        self.claims(request, "m.edit")
        data = await json_object(request)
        name, new_name = jobs.export_name(data.get("name")), jobs.export_name(data.get("new"))
        if name is None or new_name is None:
            raise Refused("name and new must be valid Ollama model names")
        return await upstream(self.runner.ollama_rename(name, new_name), "Ollama rename", "the rename")

    async def export_check(self, request):
        self.claims(request, "r.publish")
        name = jobs.export_name((await json_object(request)).get("name"))
        if name is None:
            raise Refused("name must be a valid Ollama model name, such as model:latest")
        return await upstream(self.runner.check_export(name), "export check", "the export check")

    def application(self) -> web.Application:
        app = web.Application(middlewares=[self.authenticate, self.errors], client_max_size=1 << 20)
        app.add_routes([
            web.get("/health", self.health), web.post("/jobs", self.post_job), web.get("/jobs/{id}", self.get_job),
            web.post("/jobs/{id}/cancel", self.cancel_job), web.post("/jobs/{id}/withdraw", self.withdraw_job),
            web.get("/jobs/{id}/log", self.job_log), web.get("/gpus", self.gpus), web.get("/schema/{command}", self.schema),
            web.get("/lotse/manifest", self.lotse_manifest),
            web.get("/models", self.models), web.get("/ollama/models", self.ollama_models),
            web.get("/hub/models", self.hub_models), web.get("/hub/datasets", self.hub_datasets),
            web.get("/hub/files", self.hub_files),
            web.post("/models/rename", self.rename_research_model), web.post("/ollama/delete", self.ollama_delete),
            web.post("/ollama/rename", self.ollama_rename), web.post("/export/check", self.export_check)])
        return app


def make_app(runner: "Runner") -> web.Application:
    return RunnerApi(runner).application()
