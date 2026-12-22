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

from loaf import actor

from . import autobatch, jobs, metrics
from .dockerapi import Docker, DockerError
from .template import (LABEL_ACCOUNT, LABEL_JOB, LABEL_NAMESPACE, LABEL_TYPE, Config, container_body, download_body,
                       evaluate_body, export_convert_body, export_discard_body, export_finish_body,
                       export_prepare_body, export_register_body, generate_body, prepare_body,
                       promote_convert_body, promote_helper_body, train_body, volume_mount)
from .workers import source

LOG = logging.getLogger("luntu.runner")
PORT = 8090
SWIFT_FOLDER = "/opt/loaf-swift"
ACTIVE = ("queued", "running", "retrying")
MAX_LOG_LINES = 2000
# The grace period of `docker stop`: the worker passes SIGTERM to all its processes, so a longer wait only delays a hang.
STOP_SECONDS = 10
GPU_CACHE_SECONDS = 5
FINGERPRINT = re.compile(r"[0-9a-f]{1,64}")
KEEP_FINISHED_SECONDS = 3600
RESEARCH_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")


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
    phase: str | None = None
    progress: float | None = None

    @property
    def id(self) -> str:
        return self.spec["id"]

    def public(self) -> dict:
        kind = self.spec.get("type")
        state = (metrics.prepare_state(self.lines) if kind == jobs.PREPARE_TYPE
                 else metrics.generate_state(self.lines) if kind == jobs.GENERATE_TYPE
                 else metrics.download_state(self.lines) if kind == "download" else None)
        shown = {}
        if state:
            shown = {"progress": state["progress"], "phase": state["label"]}
            if state.get("failed"):
                shown.update(failed=state["failed"], failed_percent=state["failed_percent"],
                             failed_total_percent=state["failed_total_percent"])
        elif self.spec.get("type") in (jobs.EXPORT_TYPE, jobs.EVALUATE_TYPE, jobs.PROMOTE_TYPE):
            if self.progress is not None:
                shown["progress"] = self.progress
            if self.phase is not None:
                shown["phase"] = self.phase
        return {**shown, "id": self.id, "type": self.spec.get("type"), "status": self.status, "attempt": len(self.attempts),
                "attempts": self.attempts, "autobatch": self.autobatch, "exit_code": self.exit_code,
                "error": self.error, "created": self.created, "started": self.started, "finished": self.finished}


def last_json_line(text: str):
    for line in reversed(text.splitlines()):
        if line.startswith(("{", "[")):
            return json.loads(line)
    raise ValueError("the probe printed no JSON")


# RUI-10
class Runner:
    def __init__(self, config: Config, docker: Docker, key: str, actor_key: bytes = b""):
        self.config, self.docker, self.key, self.actor_key = config, docker, key, actor_key
        self.jobs: dict[str, Job] = {}
        self.queues = {"train": asyncio.Queue(), "download": asyncio.Queue()}
        self.schemas: dict[str, dict] = {}
        self.schema_lock = asyncio.Lock()
        self.gpu_cache: tuple[float, list] | None = None
        self.models_cache: tuple[str, dict] | None = None
        self.image_id: str | None = None
        self.tasks: list[asyncio.Task] = []

    # --- Short-lived probe workers: schema, GPUs, model types ---
    async def probe(self, command: list[str], *, mounts=(), device_ids=(), network: str = "none", env=None,
                    timeout=300, user: str = "1000:1000") -> str:
        body = container_body(self.config, entrypoint="python3", command=command, mounts=list(mounts),
                              env=dict(env or {}), labels={LABEL_JOB: "probe", LABEL_TYPE: "probe"},
                              device_ids=device_ids, network=network, tmpfs="1g", user=user)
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
        """`{swift_version, groups, refused, managed, image_id}` for `pt`, `sft` or `rlhf`, cached by image ID."""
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
        return {command: jobs.schema_index(await self.schema(command)) for command in ("pt", "sft", "rlhf")}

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

    # RUI-17, EXP-5: ask the shared register script whether the name is free, replaceable by an earlier export or
    # protected (kept or another model), reading the export history read-only over the internal LLM network.
    async def ollama_models(self) -> list[dict]:
        out = await self.probe(["-I", f"{SWIFT_FOLDER}/register.py", "--list"],
                               network=self.config.llm_network, env={"LOAF_OLLAMA_URL": self.config.llm_url},
                               timeout=60)
        try:
            result = last_json_line(out)
        except ValueError as exc:
            raise RuntimeError(f"the model list printed no JSON: {out.strip()[-300:]}") from exc
        models = result.get("models") if isinstance(result, dict) else None
        if not isinstance(models, list):
            raise RuntimeError("the model list did not print a JSON model list")
        return [model for model in models if isinstance(model, dict)]

    async def rename_research_model(self, old: str, new: str) -> dict:
        # The models volume is owned by the worker user; this fixed volume helper has no network or capabilities.
        out = await self.probe(["-I", "-c", source("models")],
                               mounts=[volume_mount(self.config.models_volume, "/models")],
                               env={"LOAF_LUNTU_MODELS": json.dumps({"old": old, "new": new})}, timeout=60)
        try:
            result = last_json_line(out)
        except ValueError as exc:
            raise RuntimeError(f"the model rename printed no JSON: {out.strip()[-300:]}") from exc
        if not isinstance(result, dict):
            raise RuntimeError("the model rename did not print a JSON result")
        return result

    async def ollama_delete(self, name: str) -> dict:
        out = await self.probe(["-I", f"{SWIFT_FOLDER}/register.py", "--delete"], network=self.config.llm_network,
                               env={"LOAF_LUNTU_OLLAMA_MODEL": name, "LOAF_OLLAMA_URL": self.config.llm_url}, timeout=60)
        try:
            result = last_json_line(out)
        except ValueError as exc:
            raise RuntimeError(f"the delete printed no JSON: {out.strip()[-300:]}") from exc
        if not isinstance(result, dict):
            raise RuntimeError("the delete did not print a JSON result")
        return result

    async def ollama_rename(self, name: str, new_name: str) -> dict:
        out = await self.probe(["-I", f"{SWIFT_FOLDER}/register.py", "--rename"], network=self.config.llm_network,
                               env={"LOAF_LUNTU_OLLAMA_MODEL": name, "LOAF_LUNTU_OLLAMA_NEW_NAME": new_name,
                                    "LOAF_OLLAMA_URL": self.config.llm_url}, timeout=120)
        try:
            result = last_json_line(out)
        except ValueError as exc:
            raise RuntimeError(f"the rename printed no JSON: {out.strip()[-300:]}") from exc
        if not isinstance(result, dict):
            raise RuntimeError("the rename did not print a JSON result")
        return result

    async def check_export(self, name: str) -> dict:
        normalized = jobs.export_name(name)
        if normalized is None or normalized != name:
            raise ValueError("name must be a normalized Ollama model name with a tag")
        out = await self.probe(["-I", f"{SWIFT_FOLDER}/register.py", "--check"],
                               mounts=[volume_mount(self.config.training_volume, "/runs", readonly=True)],
                               network=self.config.llm_network,
                               env={"LOAF_LUNTU_EXPORT_NAME": name, "LOAF_EXPORT_ROOT": "/runs/exports",
                                    "LOAF_OLLAMA_URL": self.config.llm_url})
        try:
            result = last_json_line(out)
        except ValueError as exc:
            raise RuntimeError(f"the export check printed no JSON: {out.strip()[-300:]}") from exc
        if not isinstance(result, dict):
            raise RuntimeError("the export check did not print a JSON object")
        return result

    # --- Jobs ---
    def prune(self):
        """Forget jobs that finished long ago; Luntu's ledger holds their outcome."""
        for identifier in [i for i, j in self.jobs.items()
                           if j.done_at is not None and time.monotonic() - j.done_at > KEEP_FINISHED_SECONDS]:
            del self.jobs[identifier]

    async def submit(self, spec) -> tuple[Job | None, list[str]]:
        self.prune()
        errors = jobs.validate_job(spec, await self.field_index() if spec.get("type") in jobs.TRAIN_TYPES else {},
                                   online=self.config.online and bool(self.config.online_network),
                                   prepare=bool(self.config.prepare_image and self.config.sources_host))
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
            await self.docker.stop(job.container, STOP_SECONDS)

    def finish(self, job: Job, status: str, error: str | None = None):
        job.status, job.finished, job.done_at = status, now(), time.monotonic()
        job.error = error or job.error
        if job.spec.get("type") in (jobs.EXPORT_TYPE, jobs.PROMOTE_TYPE) and status != "running":
            job.phase = None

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
            gpus=available, lora_rank=int(arguments.get("lora_rank") or 8), overrides=overrides,
            row_tokens=request.get("row_tokens"), quant_bits=autobatch.quantization_bits(arguments),
            packing=bool(arguments.get("packing")))

    async def run_container(self, job: Job, name: str, body: dict, *, follow_log: bool = False,
                            respect_cancel: bool = True, memory_guard_mib: float | None = None,
                            guard: dict | None = None) -> tuple[int, str, bool]:
        """Create, start and wait for one worker; the exit code, its last log lines and whether Docker OOM-killed it.

        With `memory_guard_mib`, the logs are polled while the worker runs and a logged peak reserved memory above it
        stops the worker before the driver spills into system memory; `guard` receives `peak_mib`, `limit_mib` and
        `tripped`.
        """
        if respect_cancel and job.cancelled:
            raise Cancelled()
        account = job.spec.get("account")
        if isinstance(account, str) and account:
            body = {**body, "Labels": {**body.get("Labels", {}), LABEL_ACCOUNT: account}}
        container = await self.docker.create(name, body)
        if respect_cancel:
            job.container = container
        try:
            # A cancel that came while the container was created found no container to stop: look again at each step.
            if respect_cancel and job.cancelled:
                raise Cancelled()
            await self.docker.start(container)
            if respect_cancel and job.cancelled:
                await self.docker.stop(container, STOP_SECONDS)
            waiting = asyncio.ensure_future(self.docker.wait(container))
            stopped_for_guard = False
            while not waiting.done():
                await asyncio.wait({waiting}, timeout=2)
                if follow_log or memory_guard_mib is not None:
                    out, err = await self.docker.logs(container, tail=MAX_LOG_LINES)
                    lines = (out + err).splitlines()[-MAX_LOG_LINES:]
                    if follow_log:
                        job.lines = lines
                    if memory_guard_mib is not None:
                        peak = 0.0
                        for line in lines:
                            metric = metrics.parse_metric(line)
                            if metric and "memory_gib" in metric:
                                peak = max(peak, metric["memory_gib"] * 1024)
                        if guard is not None and peak:
                            guard["peak_mib"] = max(guard.get("peak_mib", 0.0), peak)
                        if peak > memory_guard_mib and not stopped_for_guard:
                            stopped_for_guard = True
                            if guard is not None:
                                guard["tripped"] = True
                                guard["limit_mib"] = memory_guard_mib
                            await self.docker.stop(container, STOP_SECONDS)
            code = waiting.result()
            out, err = await self.docker.logs(container, tail=MAX_LOG_LINES)
            text = out + err
            if follow_log:
                job.lines = text.splitlines()
            state = (await self.docker.inspect(container))["State"]
            return code, text, bool(state.get("OOMKilled"))
        finally:
            if respect_cancel:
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
        limits = autobatch.memory_limits(gpus["gpus"], batch.get("gpus") or [])
        if limits:
            batch = {**batch, "memory_limits": limits}
        by_index = {gpu["index"]: gpu for gpu in gpus["gpus"]}
        chosen = [by_index[index] for index in (batch.get("gpus") or []) if index in by_index]
        frees = [gpu["free_mib"] for gpu in chosen if isinstance(gpu.get("free_mib"), (int, float))]
        totals = [gpu["total_mib"] for gpu in chosen if isinstance(gpu.get("total_mib"), (int, float))]
        guard_limit = min(frees) * autobatch.BUDGET if frees else None
        if totals:
            guard_limit = min(guard_limit, min(totals) * 0.98) if guard_limit else min(totals) * 0.98
        job.autobatch = batch
        for attempt in range(1, autobatch.MAX_OOM_RETRIES + 2):
            if job.cancelled:
                return self.finish(job, "cancelled")
            job.status = "running"
            body = train_body(self.config, spec, batch, attempt, job.attempts, image_id)
            guard = {}
            code, text, killed = await self.run_container(
                job, f"{self.config.namespace}-luntu-{job.id}-{attempt}", body,
                memory_guard_mib=guard_limit, guard=guard)
            oom = autobatch.is_oom(text)
            guarded = bool(guard.get("tripped"))
            job.attempts.append({"attempt": attempt, "per_device_batch": batch["per_device_batch"],
                                 "grad_accum": batch["grad_accum"], "exit_code": code, "oom": oom,
                                 **({"memory_guard": True, "peak_mib": round(guard.get("peak_mib", 0.0))}
                                    if guarded else {})})
            job.exit_code = code
            if job.cancelled:
                return self.finish(job, "cancelled")
            if code == 0 and not guarded:
                return self.finish(job, "succeeded")
            cause = (f"GPU memory guard: reserved {guard.get('peak_mib', 0):.0f} MiB above limit "
                     f"{guard.get('limit_mib', guard_limit or 0):.0f} MiB") if guarded else "out of memory"
            retry = (autobatch.after_oom(batch, cause=cause)
                     if (oom or guarded) and not killed and attempt <= autobatch.MAX_OOM_RETRIES else None)
            if not retry:
                tail = [line for line in text.splitlines() if line.strip()][-1:] or ["no output"]
                return self.finish(job, "failed", "host memory ran out" if killed else
                                   (cause[:300] if guarded else tail[0][:300]))
            job.status = "retrying"
            batch = job.autobatch = retry

    async def run_prepare(self, job: Job):
        """A data-preparation job queues with the training jobs, so that it never shares a GPU with one. It uses the
        assigned GPUs when the probe finds any, and the CPU otherwise."""
        job.status = "running"
        gpus = await self.gpu_info()
        body = prepare_body(self.config, job.spec, gpu=bool(gpus["gpus"]) and not self.config.cpu_mode)
        code, _, killed = await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-1", body, follow_log=True)
        job.exit_code = code
        if job.cancelled:
            return self.finish(job, "cancelled")
        last = [line for line in job.lines if line.strip()][-1:] or ["no output"]
        self.finish(job, "succeeded" if code == 0 else "failed",
                    None if code == 0 else "host memory ran out" if killed else last[0][:300])

    async def run_generate(self, job: Job):
        """A generate job runs in the training lane; it reaches Ollama or uses the GPU without a network."""
        job.status, job.lines = "running", []
        image_id = await self.get_image_id()
        body = generate_body(self.config, job.spec, image_id=image_id)
        code, _, killed = await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-1", body, follow_log=True)
        job.exit_code = code
        if job.cancelled:
            return self.finish(job, "cancelled")
        lines = [line for line in job.lines if line.strip() and not line.startswith('{"generate_progress"')]
        last = lines[-1:] or ["no output"]
        self.finish(job, "succeeded" if code == 0 else "failed",
                    None if code == 0 else "host memory ran out" if killed else last[0][:300])

    async def run_download(self, job: Job):
        job.status = "running"
        code, _, _ = await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-1",
                                              download_body(self.config, job.spec), follow_log=True)
        job.exit_code = code
        if job.cancelled:
            return self.finish(job, "cancelled")
        last = [line for line in job.lines if line.strip()][-1:] or ["no output"]
        self.finish(job, "succeeded" if code == 0 else "failed", None if code == 0 else last[0][:300])

    @staticmethod
    def export_error(text: str, fallback: str = "the export failed") -> str:
        """The last non-empty output line without a leading `error:`, trimmed to the error length of a job."""
        for line in reversed((text or "").splitlines()):
            line = line.strip()
            if not line:
                continue
            if line.startswith("error:"):
                line = line[len("error:"):].strip()
            if line:
                return line[:300]
        return fallback[:300]

    async def discard_export(self, job: Job):
        """Best-effort cleanup of an unfinished pending export; it keeps a completed pending export for reuse."""
        try:
            await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-discard",
                                     export_discard_body(self.config, job.spec), follow_log=False, respect_cancel=False)
        except Exception as exc:
            LOG.info("cleaning up export %s failed: %s", job.id, exc)

    # RUI-17, EXP-5: convert one checkpoint (networkless), register it in Ollama over research-llm, then atomically
    # finish the pending export folder. Other jobs of the training lane wait while it runs.
    async def run_export(self, job: Job):
        spec = job.spec
        prefix = f"{self.config.namespace}-luntu-{job.id}"
        job.status = "running"
        job.lines = []
        job.phase, job.progress = "Preparing export", 0.05
        error = None
        try:
            code, text, killed = await self.run_container(job, f"{prefix}-prepare", export_prepare_body(self.config, spec))
            job.exit_code = code
            if job.cancelled:
                await self.discard_export(job)
                return self.finish(job, "cancelled")
            if code != 0:
                error = self.export_error(text, "preparing the export failed")
            else:
                try:
                    prepared = last_json_line(text)
                except ValueError:
                    prepared = None
                if not isinstance(prepared, dict) or not isinstance(prepared.get("reuse"), bool):
                    error = "the export preparation printed no JSON"
                elif not prepared["reuse"]:
                    job.phase, job.progress = "Converting to GGUF", 0.3
                    image_id = await self.get_image_id()
                    code, text, killed = await self.run_container(
                        job, f"{prefix}-convert", export_convert_body(self.config, spec, image_id=image_id),
                        follow_log=True)
                    job.exit_code = code
                    if job.cancelled:
                        await self.discard_export(job)
                        return self.finish(job, "cancelled")
                    if code != 0:
                        error = self.export_error(text, "host memory ran out" if killed else "converting to GGUF failed")
                if error is None:
                    job.phase, job.progress = "Registering in Ollama", 0.75
                    code, text, killed = await self.run_container(
                        job, f"{prefix}-register", export_register_body(self.config, spec), follow_log=True)
                    job.exit_code = code
                    if job.cancelled:
                        await self.discard_export(job)
                        return self.finish(job, "cancelled")
                    if code != 0:
                        error = self.export_error(text, "registering the export in Ollama failed")
                    else:
                        job.phase, job.progress = "Saving export", 0.95
                        code, text, killed = await self.run_container(
                            job, f"{prefix}-finish", export_finish_body(self.config, spec))
                        job.exit_code = code
                        if job.cancelled:
                            await self.discard_export(job)
                            return self.finish(job, "cancelled")
                        if code != 0:
                            error = self.export_error(text, "saving the export failed")
        except Cancelled:
            if job.cancelled:
                await self.discard_export(job)
                return self.finish(job, "cancelled")
            raise
        except Exception as exc:
            LOG.exception("export job %s failed", job.id)
            error = f"{type(exc).__name__}: {exc}"[:300]
        if error is not None:
            await self.discard_export(job)
            return self.finish(job, "failed", error[:300])
        job.progress, job.phase = 1.0, None
        self.finish(job, "succeeded")

    async def discard_promote(self, job: Job):
        """Best-effort cleanup of a promotion's hidden staging folder; a finished model is never touched."""
        try:
            await self.run_container(job, f"{self.config.namespace}-luntu-{job.id}-discard",
                                     promote_helper_body(self.config, job.spec, "discard"),
                                     follow_log=False, respect_cancel=False)
        except Exception as exc:
            LOG.info("cleaning up promotion %s failed: %s", job.id, exc)

    # G4: stage a merged/copied research model in a hidden folder, then atomically publish it under /models/NAME.
    async def run_promote(self, job: Job):
        spec = job.spec
        prefix = f"{self.config.namespace}-luntu-{job.id}"
        job.status = "running"
        job.lines = []
        job.phase, job.progress = "Preparing research model", 0.05
        error = None
        try:
            code, text, killed = await self.run_container(
                job, f"{prefix}-prepare", promote_helper_body(self.config, spec, "prepare"))
            job.exit_code = code
            if job.cancelled:
                await self.discard_promote(job)
                return self.finish(job, "cancelled")
            if code != 0:
                error = self.export_error(text, "preparing the research model failed")
            else:
                job.phase, job.progress = "Merging into a research model", 0.3
                image_id = await self.get_image_id()
                code, text, killed = await self.run_container(
                    job, f"{prefix}-convert", promote_convert_body(self.config, spec, image_id=image_id),
                    follow_log=True)
                job.exit_code = code
                if job.cancelled:
                    await self.discard_promote(job)
                    return self.finish(job, "cancelled")
                if code != 0:
                    error = self.export_error(
                        text, "host memory ran out" if killed else "creating the research model failed")
                if error is None:
                    job.phase, job.progress = "Saving research model", 0.9
                    code, text, killed = await self.run_container(
                        job, f"{prefix}-finish", promote_helper_body(self.config, spec, "finish"))
                    job.exit_code = code
                    if code != 0:
                        error = self.export_error(text, "saving the research model failed")
                    elif job.cancelled:
                        return self.finish(job, "cancelled")
        except Cancelled:
            if job.cancelled:
                await self.discard_promote(job)
                return self.finish(job, "cancelled")
            raise
        except Exception as exc:
            LOG.exception("promotion job %s failed", job.id)
            error = f"{type(exc).__name__}: {exc}"[:300]
        if error is not None:
            await self.discard_promote(job)
            return self.finish(job, "failed", error[:300])
        job.progress, job.phase = 1.0, None
        self.finish(job, "succeeded")

    async def run_evaluate(self, job: Job):
        job.status, job.phase, job.progress = "running", "Evaluating", 0.1
        image_id = await self.get_image_id()
        code, text, killed = await self.run_container(
            job, f"{self.config.namespace}-luntu-{job.id}-eval",
            evaluate_body(self.config, job.spec, image_id=image_id), follow_log=True)
        job.exit_code = code
        if job.cancelled:
            return self.finish(job, "cancelled")
        if code == 0:
            job.progress, job.phase = 1.0, None
            return self.finish(job, "succeeded")
        last = [line for line in (text or "").splitlines() if line.strip()][-1:] or ["the evaluation failed"]
        self.finish(job, "failed", "host memory ran out" if killed else last[0][:300])

    # RES-3, RUI-10
    async def lane(self, name: str):
        while True:
            job = await self.queues[name].get()
            if job.status != "queued":
                continue
            job.started = now()
            try:
                if name == "download":
                    await self.run_download(job)
                elif job.spec.get("type") == jobs.PREPARE_TYPE:
                    await self.run_prepare(job)
                elif job.spec.get("type") == jobs.GENERATE_TYPE:
                    await self.run_generate(job)
                elif job.spec.get("type") == jobs.EXPORT_TYPE:
                    await self.run_export(job)
                elif job.spec.get("type") == jobs.EVALUATE_TYPE:
                    await self.run_evaluate(job)
                elif job.spec.get("type") == jobs.PROMOTE_TYPE:
                    await self.run_promote(job)
                else:
                    await self.run_train(job)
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
            spec = {"id": labels[LABEL_JOB], "type": labels.get(LABEL_TYPE)}
            if labels.get(LABEL_ACCOUNT):
                spec["account"] = labels[LABEL_ACCOUNT]
            job = Job(spec, status="running", started=now())
            job.container = item["Id"]
            self.jobs[job.id] = job
            self.tasks.append(asyncio.ensure_future(self.watch(job)))

    async def watch(self, job: Job):
        container = job.container
        code = await self.docker.wait(container)
        await self.docker.remove(container)
        job.exit_code, job.container = code, None
        status = "cancelled" if job.cancelled else "succeeded" if code == 0 else "failed"
        if status == "succeeded" and job.spec.get("type") == jobs.EXPORT_TYPE:
            job.progress = 1.0
        self.finish(job, status)


# --- HTTP ---
def make_app(runner: Runner) -> web.Application:
    @web.middleware
    async def authenticate(request, handler):
        if request.path != "/health":
            supplied = request.headers.get("Authorization", "")
            if not hmac.compare_digest(supplied.encode(), f"Bearer {runner.key}".encode()):
                return web.json_response({"error": "unauthorized"}, status=401)
        return await handler(request)

    def require_actor(request, *allowed_permissions):
        claims = actor.verify(runner.actor_key, request.headers.get(actor.ACTOR_HEADER))
        if claims is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        if any(permission not in claims["permissions"] for permission in allowed_permissions):
            return web.json_response({"error": "forbidden"}, status=403)
        return claims

    def research_model_path(value):
        if not isinstance(value, str):
            return None
        hub = value.startswith("hub/")
        name = value[4:] if hub else value
        if not RESEARCH_MODEL_NAME.fullmatch(name) or name == "hub":
            return None
        return hub, name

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
        if not isinstance(spec, dict):
            errors = ["the job must be an object"]
            return web.json_response({"error": "; ".join(errors), "errors": errors}, status=400)
        kind = spec.get("type")
        required = "m.download" if kind == jobs.DOWNLOAD_TYPE else "r.publish" if kind == jobs.EXPORT_TYPE else "r.run"
        claims = require_actor(request, required)
        if not isinstance(claims, dict):
            return claims
        if spec.get("account") != claims["account"]:
            return web.json_response({"error": "not your account"}, status=403)
        if spec.get("admin") and "x.users" not in (claims.get("permissions") or ()):
            return web.json_response({"error": "admin export replacement needs x.users"}, status=403)
        job, errors = await runner.submit(spec)
        if errors:
            return web.json_response({"error": "; ".join(errors), "errors": errors}, status=400)
        return web.json_response(job.public(), status=202)

    async def get_job(request):
        return web.json_response(find(request).public())

    async def cancel_job(request):
        claims = require_actor(request, "r.run")
        if not isinstance(claims, dict):
            return claims
        job = find(request)
        if job.spec.get("account") != claims["account"]:
            return web.json_response({"error": "not your account"}, status=403)
        await runner.cancel(job)
        return web.json_response(job.public())

    async def job_log(request):
        job = find(request)
        offset = int(request.query.get("offset", "0")) if request.query.get("offset", "0").isdigit() else 0
        return web.json_response({"lines": job.lines[offset:], "next": len(job.lines), "status": job.status})

    async def gpus(request):
        info = await runner.gpu_info()
        try:
            first = Path("/proc/stat").read_text().splitlines()[0].split()
            await asyncio.sleep(0.1)
            second = Path("/proc/stat").read_text().splitlines()[0].split()
            a = [int(value) for value in first[1:9]]
            b = [int(value) for value in second[1:9]]
            total = sum(b) - sum(a)
            idle = (b[3] + b[4]) - (a[3] + a[4])
            if total > 0:
                info["cpu"] = round(100 * (1 - idle / total), 1)
            memory = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                name, _, value = line.partition(":")
                if name in ("MemTotal", "MemAvailable"):
                    memory[name] = int(value.strip().split()[0]) // 1024
            if "MemTotal" in memory and "MemAvailable" in memory:
                info["memory_total_mib"] = memory["MemTotal"]
                info["memory_used_percent"] = round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1)
        except (OSError, ValueError, IndexError, ZeroDivisionError):
            pass
        return web.json_response(info)

    async def schema(request):
        try:
            return web.json_response(await runner.schema(request.match_info["command"]))
        except KeyError:
            return web.json_response({"error": "the command is pt, sft or rlhf"}, status=404)

    async def models(request):
        fingerprint = request.query.get("fingerprint", "")
        if not FINGERPRINT.fullmatch(fingerprint):
            return web.json_response({"error": "fingerprint must be hex"}, status=400)
        return web.json_response(await runner.model_types(fingerprint))

    async def ollama_models(request):
        try:
            answer = await runner.ollama_models()
        except Exception as exc:
            LOG.warning("Ollama model list failed: %s", exc)
            return web.json_response({"error": str(exc)[:400] or "the model list failed"}, status=502)
        return web.json_response({"models": answer})

    async def rename_research_model(request):
        claims = require_actor(request, "m.edit")
        if not isinstance(claims, dict):
            return claims
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"error": "the body is not JSON"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"error": "the body must be an object"}, status=400)
        old, new = research_model_path(data.get("old")), research_model_path(data.get("new"))
        if old is None or new is None or old[0] != new[0]:
            return web.json_response({"error": "old and new must be NAME or hub/NAME within the same folder"}, status=400)
        old_path = f"hub/{old[1]}" if old[0] else old[1]
        new_path = f"hub/{new[1]}" if new[0] else new[1]
        try:
            answer = await runner.rename_research_model(old_path, new_path)
        except Exception as exc:
            LOG.warning("Research model rename failed: %s", exc)
            return web.json_response({"error": str(exc)[:400] or "the rename failed"}, status=502)
        return web.json_response(answer)

    async def ollama_delete(request):
        claims = require_actor(request, "m.edit")
        if not isinstance(claims, dict):
            return claims
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"error": "the body is not JSON"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"error": "the body must be an object"}, status=400)
        name = jobs.export_name(data.get("name"))
        if name is None:
            return web.json_response({"error": "name must be a valid Ollama model name"}, status=400)
        try:
            answer = await runner.ollama_delete(name)
        except Exception as exc:
            LOG.warning("Ollama delete failed: %s", exc)
            return web.json_response({"error": str(exc)[:400] or "the delete failed"}, status=502)
        return web.json_response(answer)

    async def ollama_rename(request):
        claims = require_actor(request, "m.edit")
        if not isinstance(claims, dict):
            return claims
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"error": "the body is not JSON"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"error": "the body must be an object"}, status=400)
        name, new_name = jobs.export_name(data.get("name")), jobs.export_name(data.get("new"))
        if name is None or new_name is None:
            return web.json_response({"error": "name and new must be valid Ollama model names"}, status=400)
        try:
            answer = await runner.ollama_rename(name, new_name)
        except Exception as exc:
            LOG.warning("Ollama rename failed: %s", exc)
            return web.json_response({"error": str(exc)[:400] or "the rename failed"}, status=502)
        return web.json_response(answer)

    async def export_check(request):
        claims = require_actor(request, "r.publish")
        if not isinstance(claims, dict):
            return claims
        try:
            data = await request.json()
        except ValueError:
            return web.json_response({"error": "the body is not JSON"}, status=400)
        if not isinstance(data, dict):
            return web.json_response({"error": "the body must be an object"}, status=400)
        name = jobs.export_name(data.get("name"))
        if name is None:
            return web.json_response({"error": "name must be a valid Ollama model name, such as model:latest"}, status=400)
        try:
            answer = await runner.check_export(name)
        except Exception as exc:
            LOG.warning("export check failed: %s", exc)
            return web.json_response({"error": str(exc)[:400] or "the export check failed"}, status=502)
        return web.json_response(answer)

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
                    web.get("/gpus", gpus), web.get("/schema/{command}", schema), web.get("/models", models),
                    web.get("/ollama/models", ollama_models), web.post("/models/rename", rename_research_model),
                    web.post("/ollama/delete", ollama_delete),
                    web.post("/ollama/rename", ollama_rename), web.post("/export/check", export_check)])
    return app


async def serve(config: Config):
    key = Path(config.key_file).read_text(encoding="utf-8").strip()
    if len(key) < 16:
        raise SystemExit(f"{config.key_file} holds no runner key")
    try:
        actor_key = Path(config.actor_key_file).read_bytes().strip()
    except OSError as exc:
        raise SystemExit(f"{config.actor_key_file} cannot be read: {exc}") from exc
    if len(actor_key) < 16:
        raise SystemExit(f"{config.actor_key_file} holds no actor key")
    docker = Docker(config.socket)
    runner = Runner(config, docker, key, actor_key)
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
