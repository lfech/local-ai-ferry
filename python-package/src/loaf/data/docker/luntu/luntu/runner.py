"""The Luntu runner: the only research service with the Docker socket (RUI-10).

It accepts typed jobs from Luntu with a bearer key, validates them (`luntu.jobs`), plans the batch (`luntu.autobatch`)
and starts every MS-SWIFT worker from one fixed template through the Docker Engine API: pinned local image, no pull,
read-only root, no capabilities, `no-new-privileges`, non-root, no network, resource limits. One training job runs at
a time (FIFO); downloads, when enabled, run in a lane of their own. Arguments always travel as vectors.
"""

import asyncio
from dataclasses import dataclass, field
import hmac
import json
import logging
import os
from pathlib import Path
import re
import time

from aiohttp import web

from . import autobatch, jobs
from .dockerapi import Docker, DockerError
from .template import (LABEL_JOB, LABEL_NAMESPACE, LABEL_TYPE, Config, container_body, download_body, train_body,
                       volume_mount)
from .workers import source

LOG = logging.getLogger("luntu.runner")
PORT = 8090
SWIFT_FOLDER = "/opt/loaf-swift"
ACTIVE = ("queued", "running", "retrying")
MAX_LOG_LINES = 2000
GPU_CACHE_SECONDS = 5
FINGERPRINT = re.compile(r"[0-9a-f]{1,64}")
KEEP_FINISHED_SECONDS = 3600


class Cancelled(Exception):
    """The job was cancelled before or while its worker started."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@dataclass
class Job:
    spec: dict
    status: str = "queued"
    attempts: list = field(default_factory=list)
    autobatch: dict | None = None
    exit_code: int | None = None
    error: str | None = None
    container: str | None = None
    cancelled: bool = False
    lines: list = field(default_factory=list)
    created: str = field(default_factory=now)
    started: str | None = None
    finished: str | None = None
    done_at: float | None = None

    @property
    def id(self) -> str:
        return self.spec["id"]

    def public(self) -> dict:
        return {"id": self.id, "type": self.spec.get("type"), "status": self.status, "attempt": len(self.attempts),
                "attempts": self.attempts, "autobatch": self.autobatch, "exit_code": self.exit_code,
                "error": self.error, "created": self.created, "started": self.started, "finished": self.finished}


def last_json_line(text: str):
    for line in reversed(text.splitlines()):
        if line.startswith(("{", "[")):
            return json.loads(line)
    raise ValueError("the probe printed no JSON")


# RUI-10
class Runner:
    def __init__(self, config: Config, docker: Docker, key: str):
        self.config, self.docker, self.key = config, docker, key
        self.jobs: dict[str, Job] = {}
        self.queues = {"train": asyncio.Queue(), "download": asyncio.Queue()}
        self.schemas: dict[str, dict] = {}
        self.schema_lock = asyncio.Lock()
        self.gpu_cache: tuple[float, list] | None = None
        self.models_cache: tuple[str, dict] | None = None
        self.image_id: str | None = None
        self.tasks: list[asyncio.Task] = []

    # --- Short-lived probe workers: schema, GPUs, model types ---
    async def probe(self, command: list[str], *, mounts=(), device_ids=(), timeout=300) -> str:
        body = container_body(self.config, entrypoint="python3", command=command, mounts=list(mounts), env={},
                              labels={LABEL_JOB: "probe", LABEL_TYPE: "probe"}, device_ids=device_ids, tmpfs="1g")
        name = f"{self.config.namespace}-luntu-probe-{os.urandom(4).hex()}"
        container = await self.docker.create(name, body)
        try:
            await self.docker.start(container)
            code = await asyncio.wait_for(self.docker.wait(container), timeout)
            out, err = await self.docker.logs(container)
            if code:
                raise RuntimeError(f"probe exited with {code}: {(err or out).strip()[-300:]}")
            return out
        finally:
            await self.docker.remove(container)

    async def get_image_id(self) -> str:
        if not self.image_id:
            self.image_id = await self.docker.image_id(self.config.image)
        return self.image_id

    async def schema(self, command: str) -> dict:
        """`{swift_version, groups, refused, managed, image_id}` for `pt` or `sft`, cached by image ID."""
        if command not in jobs.TRAIN_TYPES.values():
            raise KeyError(command)
        async with self.schema_lock:
            image_id = await self.get_image_id()
            if command not in self.schemas or self.schemas[command]["image_id"] != image_id:
                cache = Path(self.config.state) / f"schema-{image_id.replace(':', '-')[:40]}.json"
                try:
                    dump = json.loads(cache.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    out = await self.probe(["-I", f"{SWIFT_FOLDER}/schema.py"])
                    dump = last_json_line(out)
                    try:
                        cache.write_text(json.dumps(dump), encoding="utf-8")
                    except OSError:
                        LOG.info("the schema cache %s is not writable; keeping it in memory", cache)
                for name, part in dump["commands"].items():
                    groups = [{"name": g["name"], "fields": [f for f in g["fields"] if not jobs.is_refused(f["name"])
                                                             and f["name"] not in jobs.MANAGED]} for g in part["groups"]]
                    self.schemas[name] = {"swift_version": dump["swift_version"], "groups": [g for g in groups if g["fields"]],
                                          "refused": list(jobs.REFUSED) + [f"{p}*" for p in jobs.REFUSED_PREFIXES],
                                          "managed": list(jobs.MANAGED), "image_id": image_id}
            return self.schemas[command]

    async def field_index(self) -> dict[str, dict]:
        return {command: jobs.schema_index(await self.schema(command)) for command in ("pt", "sft")}

    async def gpu_info(self) -> dict:
        busy = {"running": sum(j.status in ("running", "retrying") for j in self.jobs.values()),
                "queued": sum(j.status == "queued" for j in self.jobs.values())}
        if self.config.cpu_mode:
            return {"mode": "cpu", "gpus": [], **busy}
        if not self.gpu_cache or time.monotonic() - self.gpu_cache[0] > GPU_CACHE_SECONDS:
            try:
                found = last_json_line(await self.probe(["-I", "-c", source("gpu_probe")],
                                                        device_ids=self.config.device_ids, timeout=120))
                assigned = self.config.device_ids
                for position, gpu in enumerate(found):
                    gpu["index"] = assigned[position] if assigned and position < len(assigned) else gpu["index"]
                self.gpu_cache = (time.monotonic(), found)
            except Exception as exc:  # a failed probe must not hide the queue
                LOG.warning("GPU probe failed: %s", exc)
                return {"mode": "gpu", "gpus": [], "error": str(exc)[:300], **busy}
        return {"mode": "gpu", "gpus": self.gpu_cache[1], **busy}

    async def model_types(self, fingerprint: str) -> dict:
        if not self.models_cache or self.models_cache[0] != fingerprint:
            out = await self.probe(["-I", "-c", source("detect")], mounts=[volume_mount(
                self.config.models_volume, "/models", readonly=True)], timeout=600)
            self.models_cache = (fingerprint, last_json_line(out))
        return self.models_cache[1]

    # --- Jobs ---
    def prune(self):
        """Forget jobs that finished long ago; Luntu's ledger holds their outcome."""
        for identifier in [i for i, j in self.jobs.items()
                           if j.done_at is not None and time.monotonic() - j.done_at > KEEP_FINISHED_SECONDS]:
            del self.jobs[identifier]

    async def submit(self, spec) -> tuple[Job | None, list[str]]:
        self.prune()
        errors = jobs.validate_job(spec, await self.field_index() if spec.get("type") in jobs.TRAIN_TYPES else {},
                                   online=self.config.online and bool(self.config.online_network))
        if not errors and spec["id"] in self.jobs:
            errors.append("a job with this id exists")
        if errors:
            return None, errors
        job = Job(spec)
        self.jobs[job.id] = job
        await self.queues["download" if spec["type"] == jobs.DOWNLOAD_TYPE else "train"].put(job)
        return job, []

    async def cancel(self, job: Job):
        if job.status not in ACTIVE:
            return
        job.cancelled = True
        if job.status == "queued":
            self.finish(job, "cancelled")
        elif job.container:
            await self.docker.stop(job.container)

    def finish(self, job: Job, status: str, error: str | None = None):
        job.status, job.finished, job.done_at = status, now(), time.monotonic()
        job.error = error or job.error

    # RUI-11
    def batch_for(self, job: Job, gpus: dict) -> dict:
        spec = job.spec
        arguments, request = spec.get("arguments") or {}, spec.get("autobatch") or {}
        wanted = spec.get("gpus")
        available = [gpu for gpu in gpus["gpus"] if wanted is None or gpu["index"] in wanted]
        if not request.get("auto"):
            nproc = int(request.get("nproc") or 1)
            return {"nproc": nproc, "per_device_batch": int(arguments.get("per_device_train_batch_size", 1)),
                    "grad_accum": int(arguments.get("gradient_accumulation_steps", 1)),
                    "global_batch": request.get("global_batch"), "gpus": [g["index"] for g in available[:nproc]],
                    "reason": "settings of the job", "estimate_mib": None, "fits": True}
        info = autobatch.ModelInfo.from_dict(request["model"])
        overrides = {key: request[key] for key in ("nproc", "per_device_batch", "grad_accum") if request.get(key)}
        return autobatch.plan(
            info, method="full" if arguments.get("tuner_type") == "full" else "lora",
            dtype=str(arguments.get("torch_dtype") or ("float32" if not available else info.dtype)),
            max_length=int(arguments.get("max_length") or 2048),
            checkpointing=bool(arguments.get("gradient_checkpointing", True)), global_batch=request["global_batch"],
            gpus=available, lora_rank=int(arguments.get("lora_rank") or 8), overrides=overrides)

    async def run_container(self, job: Job, name: str, body: dict, *, follow_log: bool = False) -> tuple[int, str, bool]:
        """Create, start and wait for one worker; the exit code, its last log lines and whether Docker OOM-killed it."""
        if job.cancelled:
            raise Cancelled()
        container = await self.docker.create(name, body)
        job.container = container
        try:
            # A cancel that came while the container was created found no container to stop: look again at each step.
            if job.cancelled:
                raise Cancelled()
            await self.docker.start(container)
            if job.cancelled:
                await self.docker.stop(container)
            waiting = asyncio.ensure_future(self.docker.wait(container))
            while not waiting.done():
                await asyncio.wait({waiting}, timeout=2)
                if follow_log:
                    out, err = await self.docker.logs(container, tail=MAX_LOG_LINES)
                    job.lines = (out + err).splitlines()[-MAX_LOG_LINES:]
            code = waiting.result()
            out, err = await self.docker.logs(container, tail=MAX_LOG_LINES)
            text = out + err
            if follow_log:
                job.lines = text.splitlines()
            state = (await self.docker.inspect(container))["State"]
            return code, text, bool(state.get("OOMKilled"))
        finally:
            job.container = None
            await self.docker.remove(container)

    async def run_train(self, job: Job):
        spec = job.spec
        image_id = await self.get_image_id()
        gpus = await self.gpu_info()
        if not self.config.cpu_mode and not gpus["gpus"]:
            gpus = await self.gpu_info()  # one more probe: a busy driver often answers the second time
        if not self.config.cpu_mode and not gpus["gpus"]:
            return self.finish(job, "failed", f"no GPU available: {gpus.get('error') or 'the probe found none'}"[:300])
        batch = self.batch_for(job, gpus)
        job.autobatch = batch
        for attempt in range(1, autobatch.MAX_OOM_RETRIES + 2):
            if job.cancelled:
                return self.finish(job, "cancelled")
            job.status = "running"
            body = train_body(self.config, spec, batch, attempt, job.attempts, image_id)
            code, text, killed = await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-{attempt}", body)
            oom = autobatch.is_oom(text)
            job.attempts.append({"attempt": attempt, "per_device_batch": batch["per_device_batch"],
                                 "grad_accum": batch["grad_accum"], "exit_code": code, "oom": oom})
            job.exit_code = code
            if job.cancelled:
                return self.finish(job, "cancelled")
            if code == 0:
                return self.finish(job, "succeeded")
            retry = autobatch.after_oom(batch) if oom and not killed and attempt <= autobatch.MAX_OOM_RETRIES else None
            if not retry:
                tail = [line for line in text.splitlines() if line.strip()][-1:] or ["no output"]
                return self.finish(job, "failed", "host memory ran out" if killed else tail[0][:300])
            job.status = "retrying"
            batch = job.autobatch = retry

    async def run_download(self, job: Job):
        job.status = "running"
        code, _, _ = await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-1",
                                              download_body(self.config, job.spec), follow_log=True)
        job.exit_code = code
        if job.cancelled:
            return self.finish(job, "cancelled")
        last = [line for line in job.lines if line.strip()][-1:] or ["no output"]
        self.finish(job, "succeeded" if code == 0 else "failed", None if code == 0 else last[0][:300])

    # RES-3, RUI-10
    async def lane(self, name: str):
        while True:
            job = await self.queues[name].get()
            if job.status != "queued":
                continue
            job.started = now()
            try:
                await (self.run_download if name == "download" else self.run_train)(job)
            except asyncio.CancelledError:
                raise
            except Cancelled:
                self.finish(job, "cancelled")
            except Exception as exc:
                LOG.exception("job %s failed", job.id)
                self.finish(job, "cancelled" if job.cancelled else "failed", f"{type(exc).__name__}: {exc}"[:300])

    async def adopt(self):
        """After a restart: workers that still run keep their job; stopped ones are removed (Luntu reads their manifest)."""
        for item in await self.docker.list(LABEL_JOB):
            labels = item["Labels"]
            if labels.get(LABEL_NAMESPACE) != self.config.namespace or labels[LABEL_JOB] == "probe":
                continue
            if item["State"] != "running":
                await self.docker.remove(item["Id"])
                continue
            job = Job({"id": labels[LABEL_JOB], "type": labels.get(LABEL_TYPE)}, status="running", started=now())
            job.container = item["Id"]
            self.jobs[job.id] = job
            self.tasks.append(asyncio.ensure_future(self.watch(job)))

    async def watch(self, job: Job):
        container = job.container
        code = await self.docker.wait(container)
        await self.docker.remove(container)
        job.exit_code, job.container = code, None
        self.finish(job, "cancelled" if job.cancelled else "succeeded" if code == 0 else "failed")


# --- HTTP ---
def make_app(runner: Runner) -> web.Application:
    @web.middleware
    async def authenticate(request, handler):
        if request.path != "/health":
            supplied = request.headers.get("Authorization", "")
            if not hmac.compare_digest(supplied.encode(), f"Bearer {runner.key}".encode()):
                return web.json_response({"error": "unauthorized"}, status=401)
        return await handler(request)

    def find(request) -> Job:
        job = runner.jobs.get(request.match_info["id"])
        if job is None:
            raise web.HTTPNotFound(text=json.dumps({"error": "no such job"}), content_type="application/json")
        return job

    async def health(request):
        return web.json_response({"ok": True})

    async def post_job(request):
        try:
            spec = await request.json()
        except ValueError:
            return web.json_response({"error": "the body is not JSON", "errors": ["the body is not JSON"]}, status=400)
        job, errors = await runner.submit(spec)
        if errors:
            return web.json_response({"error": "; ".join(errors), "errors": errors}, status=400)
        return web.json_response(job.public(), status=202)

    async def get_job(request):
        return web.json_response(find(request).public())

    async def cancel_job(request):
        job = find(request)
        await runner.cancel(job)
        return web.json_response(job.public())

    async def job_log(request):
        job = find(request)
        offset = int(request.query.get("offset", "0")) if request.query.get("offset", "0").isdigit() else 0
        return web.json_response({"lines": job.lines[offset:], "next": len(job.lines), "status": job.status})

    async def gpus(request):
        return web.json_response(await runner.gpu_info())

    async def schema(request):
        try:
            return web.json_response(await runner.schema(request.match_info["command"]))
        except KeyError:
            return web.json_response({"error": "the command is pt or sft"}, status=404)

    async def models(request):
        fingerprint = request.query.get("fingerprint", "")
        if not FINGERPRINT.fullmatch(fingerprint):
            return web.json_response({"error": "fingerprint must be hex"}, status=400)
        return web.json_response(await runner.model_types(fingerprint))

    @web.middleware
    async def errors(request, handler):
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except (DockerError, RuntimeError, OSError, asyncio.TimeoutError) as exc:
            LOG.warning("%s %s: %s", request.method, request.path, exc)
            return web.json_response({"error": f"the runner could not reach Docker: {exc}"[:400]}, status=502)

    app = web.Application(middlewares=[authenticate, errors], client_max_size=1 << 20)
    app.add_routes([web.get("/health", health), web.post("/jobs", post_job), web.get("/jobs/{id}", get_job),
                    web.post("/jobs/{id}/cancel", cancel_job), web.get("/jobs/{id}/log", job_log),
                    web.get("/gpus", gpus), web.get("/schema/{command}", schema), web.get("/models", models)])
    return app


async def serve(config: Config):
    key = Path(config.key_file).read_text(encoding="utf-8").strip()
    if len(key) < 16:
        raise SystemExit(f"{config.key_file} holds no runner key")
    docker = Docker(config.socket)
    runner = Runner(config, docker, key)
    await runner.adopt()
    runner.tasks += [asyncio.ensure_future(runner.lane(name)) for name in runner.queues]
    app_runner = web.AppRunner(make_app(runner))
    await app_runner.setup()
    await web.TCPSite(app_runner, "0.0.0.0", PORT).start()
    LOG.info("luntu-runner listens on %s for namespace %s", PORT, config.namespace)
    try:
        await asyncio.Event().wait()
    finally:
        for task in runner.tasks:
            task.cancel()
        await app_runner.cleanup()
        await docker.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(serve(Config.from_env()))


if __name__ == "__main__":
    main()
