"""Repeats."""

import asyncio
import shutil

from aiohttp import web

from loaf.typed import present

from . import autobatch, jobs, lotse, recipes, runmeta
from .common import ApiError, export_options, fail, link_folder
from .handlers import body, Handlers, refuse_export, requester_admin, route
from .store import ACTIVE, new_id, UNFINISHED


class RepeatRoutes(Handlers):
    """Resume a step or run it again."""

    # T7: continue a failed or cancelled training from its newest checkpoint with optimizer state, as a new run.
    @route.post("/api/runs/{id}/resume")
    async def resume_run(self, request):
        run = self.own_run(request)
        account = request["account"]
        data = await body(request)
        if any(key in data for key in ("overrides", "model", "datasets", "recipe", "arguments", "val_dataset")):
            fail("resume continues with the same settings; start a new step from the checkpoint to change them", 400)
        if run["type"] not in jobs.TRAIN_TYPES.values() or run["status"] not in ("failed", "cancelled"):
            fail("only a failed or cancelled training step can be resumed", 409)
        if not run.get("project") or not self.store.project(account, run["project"]):
            fail("no such training", 404)
        usable = [c for c in self.luntu.checkpoints(account, run) if c.get("resumable")]
        if not usable:
            fail("the run has no checkpoint with optimizer state to resume from; repeat it instead", 409)
        checkpoint = max(usable, key=lambda entry: entry["step"])
        job, record = self.repeat_job(account, run)
        job["resume"] = {"project": run["project"], "run": run["id"], "checkpoint": checkpoint["path"].rsplit("/", 1)[-1]}
        origin = {"kind": "resume", "run": run["id"], "checkpoint": checkpoint["path"], "step": checkpoint["step"]}
        # The new run also owns the checkpoint it resumes from and the best one so far: a later epoch need not beat it.
        keep = {self.luntu.checkpoint_folder(entry) for entry in (checkpoint, self.luntu.best_checkpoint(account, run)) if entry}
        return await self.queue_repeat(account, run, job, record, origin, sorted(keep))

    def repeat_job(self, account: str, run: dict, after: str | None = None) -> tuple[dict, dict]:
        """The runner job and ledger record of a new try of a training run with its recorded arguments (RUI-18, T7). A
        step that never started has no model yet: it waits for the run `after` again."""
        try:
            if after:
                _, resolved = self.luntu.resolve_after(account, present(self.store.project(account, run["project"])), after)
                if resolved["model"] != (run.get("arguments") or {}).get("model"):
                    fail(f"the step {after} trains another model or method than the one this step waited for; "
                         "start a new step instead", 409)
            else:
                resolved = self.luntu.resolve_model(account, run.get("model"))
        except ApiError as exc:
            fail(str(exc), exc.status)
        shown = run.get("arguments")
        if not isinstance(shown, dict):
            fail("this training step has no reusable arguments", 400)
        job_datasets = shown.get("dataset")
        if not isinstance(job_datasets, list) or not job_datasets \
                or not all(isinstance(item, str) for item in job_datasets):
            fail("this training step has no reusable dataset list", 400)
        job_arguments = {k: v for k, v in shown.items()
                         if k not in (*jobs.MANAGED, "NPROC_PER_NODE", "global_batch_size", "ref_adapters")}
        batch = jobs.mapping(run.get("autobatch"))
        try:
            info = autobatch.read_model_info(resolved["folder"])
        except (ValueError, OSError, TypeError) as exc:
            fail(f"cannot estimate the batch size: {exc}", 400)
        request_batch = {"auto": True, "model": info.to_dict()}
        global_batch = batch.get("global_batch")
        if not (isinstance(global_batch, int) and not isinstance(global_batch, bool) and 0 < global_batch <= jobs.MAX_GLOBAL_BATCH):
            global_batch = max(1, int(job_arguments.get("per_device_train_batch_size") or 1)
                               * int(job_arguments.get("gradient_accumulation_steps") or 1))
        request_batch["global_batch"] = global_batch
        for key in ("nproc", "per_device_batch", "grad_accum"):
            if isinstance(batch.get(key), int):
                request_batch[key] = batch[key]
        if isinstance(batch.get("row_tokens"), int):
            request_batch["row_tokens"] = batch["row_tokens"]
        recipe = recipes.get(run["recipe"]) if isinstance(run.get("recipe"), str) else None
        recorded_version = run.get("recipe_version")
        if not isinstance(recorded_version, int):
            recorded_version = recipe.get("version", 1) if recipe else None
        job = {"account": account, "project": run["project"], "type": f"train-{run['type']}",
               "recipe": run.get("recipe"), "recipe_version": recorded_version,
               "model": resolved["model"], "datasets": job_datasets, "arguments": job_arguments, "gpus": None,
               "source": resolved["source"], "autobatch": request_batch}
        if after:
            job["after"] = after
        reference = shown.get("ref_adapters")
        if isinstance(reference, list) and len(reference) == 1:
            job["reference"] = reference[0]
        # LTS-4: the Lotse block goes along unchanged, with its backend by name;
        # the reference text is found again by its dataset id (rule 10: off, the repeat is refused like the first start).
        # A backend that is not ready is refused by the runner's check with its sentence, never replaced.
        block = runmeta.get(self.store, run["id"])["lotse"]
        if lotse.needs_lotse(block):
            if not self.settings.lotse:
                fail(lotse.OFF_ERROR, 409)
            job["lotse"] = {"modules": block.get("modules") or {}, "reference": block.get("reference"),
                            "backend": lotse.backend_of(block), **({"phases": block["phases"]} if block.get("phases") else {})}
            if block.get("reference"):
                dataset = self.luntu.lotse_reference(account, block["reference"])
                if dataset is None or not dataset["usable"]:
                    fail("Lotse: the reference text of this step is no longer here: start a new step and choose another "
                         "one under Lotse.", 409)
                job["lotse"].update(reference_path=dataset["path"], reference_name=dataset["name"])
        record = {"project": run["project"], "type": run["type"], "recipe": run["recipe"],
                  "recipe_version": recorded_version, "title": run["title"], "model": run["model"],
                  "datasets": run["datasets"], "arguments": shown, "autobatch": run.get("autobatch")}
        return job, record

    async def queue_repeat(self, account: str, run: dict, job: dict, record: dict, origin: dict | None, keep=()):
        """Queue a new try; `keep` are checkpoint folders of the earlier run that the new one has from its start."""
        existing = [r["id"] for r in self.store.runs(account, run["project"])]
        if existing:
            self.store.hide_runs(run["project"], ("evaluate", "release"), existing)
        run_id = new_id("r")
        folder = self.luntu.run_folder(account, run["project"], run_id)
        job = {**job, "id": run_id}
        self.luntu.submitting.add(run_id)
        self.store.add_run(account, {**record, "id": run_id, **({"status": "waiting"} if job.get("after") else {})})
        earlier = runmeta.get(self.store, run["id"])
        runmeta.put(self.store, run_id, account, origin=origin, after=job.get("after"), request=earlier["request"],
                    lotse=earlier["lotse"] if job.get("lotse") else None)
        try:
            try:
                folder.mkdir(parents=True)
                for checkpoint in keep:
                    await asyncio.to_thread(link_folder, checkpoint, folder / checkpoint.name)
            except OSError as exc:
                self.store.delete_run(run_id)
                runmeta.drop(self.store, run_id)
                shutil.rmtree(folder, ignore_errors=True)
                fail(f"cannot create the run folder: {exc}", 500)
            await self.submit(account, {"id": run_id}, job, folder)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(present(self.store.run(account, run_id))), status=201)

    @route.post("/api/runs/{id}/repeat")
    async def repeat_run(self, request):
        run = self.own_run(request)
        account = request["account"]
        if run["status"] not in ("succeeded", "failed", "cancelled"):
            fail("only a finished, failed or cancelled step can be repeated", 409)
        kind = run["type"]
        if kind in ("pt", "sft", "rlhf"):
            return await self.repeat_training(request, run, account)
        if kind == jobs.EXPORT_TYPE:
            return await self.repeat_export(request, run, account)
        if kind == jobs.PREPARE_TYPE:
            return await self.repeat_prepare(request, run, account)
        if kind == "download":
            return await self.repeat_download(request, run, account)
        fail("this step cannot be repeated", 400)

    async def repeat_training(self, request, run: dict, account: str):
        """A training step runs again with its recorded settings; one that never started waits for `after` in the request."""
        if not run.get("project") or not self.store.project(account, run["project"]):
            fail("no such training", 404)
        data = await body(request) if request.can_read_body else {}
        after = data.get("after")
        if run["model"] != "@result":
            if after is not None:
                fail("only a step that never started can wait for another one; repeat it without after", 400)
            job, record = self.repeat_job(account, run)
            return await self.queue_repeat(account, run, job, record, {"kind": "repeat", "run": run["id"], "job": run["id"]})
        after = after if after is not None else runmeta.get(self.store, run["id"])["after"]
        earlier = self.store.run(account, after) if isinstance(after, str) else None
        if earlier is None or earlier["status"] not in (*UNFINISHED, "succeeded"):
            state = f"is {earlier['status']}" if earlier else "no longer exists"
            fail(f"the step {after} that this one waited for {state}: repeat that step and pass the new run as after", 409)
        job, record = self.repeat_job(account, run, after)
        return await self.queue_repeat(account, run, job, record, {"kind": "after", "run": after})

    async def repeat_export(self, request, run: dict, account: str):
        """An export writes the same checkpoint or model to Ollama again."""
        arguments = jobs.mapping(run.get("arguments"))
        checkpoint, name = arguments.get("checkpoint"), arguments.get("name")
        source_model = arguments.get("model")
        if not isinstance(name, str) or not (isinstance(checkpoint, str) or isinstance(source_model, str)):
            fail("this export step has no reusable arguments", 400)
        if run.get("project"):
            if not self.store.project(account, run["project"]):
                fail("no such training", 404)
        else:
            entry = self.luntu.workspace_model(source_model)
            source_model = entry["path"]
        checked = await self.luntu.check_export(name, account=account, admin=requester_admin(request))
        refuse_export(checked, name)
        options = export_options(arguments)
        arguments = {**arguments, **options}
        if run.get("project"):
            old_exports = [r["id"] for r in self.store.runs(account, run["project"]) if r["type"] == jobs.EXPORT_TYPE]
            if old_exports:
                self.store.hide_runs(run["project"], ("release",), old_exports)
        run_id = new_id("r")
        self.luntu.submitting.add(run_id)
        record = {"id": run_id, "project": run.get("project"), "type": jobs.EXPORT_TYPE, "recipe": None,
                  "title": run["title"], "model": source_model if run.get("project") is None else run.get("model"),
                  "datasets": [], "kind": "export", "repository": None, "arguments": arguments}
        self.store.add_run(account, record)
        admin_override = (requester_admin(request) and isinstance(checked.get("owner"), str)
                          and bool(checked["owner"]) and checked["owner"] != account)
        job = {"id": run_id, "account": account, "type": jobs.EXPORT_TYPE, "name": name, **options,
               **({"admin": True} if admin_override else {})}
        if run.get("project"):
            job.update(project=run["project"], checkpoint=checkpoint)
        else:
            job["model"] = source_model
        try:
            await self.submit(account, {"id": run_id}, job, None)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(present(self.store.run(account, run_id))), status=201)

    async def repeat_prepare(self, request, run: dict, account: str):
        """A preparation reads its source again into a new dataset."""
        if not self.settings.prepare:
            fail("data preparation is not enabled ([luntu] prepare = false)", 403)
        source = run.get("repository")
        if not isinstance(source, str):
            fail("this prepare step has no source", 400)
        folder = await asyncio.to_thread(self.luntu.source_folder, source)
        if folder["mode"] != "prepare":
            fail("this source holds only JSONL files: import it instead")
        if any(r["type"] == "prepare" and r["repository"] == source and r["status"] in ACTIVE
               for r in self.store.runs(account)):
            fail("this source is being prepared already", 409)
        uploaded = folder.get("storage") == "Docker volume"
        arguments = {**jobs.mapping(run.get("arguments")), "source_volume": uploaded}
        run_id, dataset_id = new_id("r"), new_id("d")
        output = self.luntu.dataset_folder(account, dataset_id)
        self.luntu.submitting.add(run_id)
        self.store.add_run(account, {"id": run_id, "project": None, "type": "prepare", "recipe": None,
                                     "title": run["title"], "model": None, "datasets": [dataset_id], "kind": "prepare",
                                     "repository": source, "arguments": arguments})
        try:
            try:
                output.mkdir(parents=True)
            except OSError as exc:
                self.store.delete_run(run_id)
                fail(f"cannot create the dataset folder: {exc}", 500)
            try:
                await self.submit(account, {"id": run_id}, {"id": run_id, "account": account,
                                                            "type": jobs.PREPARE_TYPE, "source": source,
                                                            "dataset": dataset_id, "source_volume": uploaded}, None)
            except BaseException:
                shutil.rmtree(output, ignore_errors=True)
                raise
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(present(self.store.run(account, run_id))), status=201)

    async def repeat_download(self, request, run: dict, account: str):
        """A download fetches the same repository and revision again."""
        if not self.settings.online:
            fail("downloads are not enabled ([online] enabled = false)", 403)
        arguments = jobs.mapping(run.get("arguments"))
        job = {"type": "download", "kind": run.get("kind"), "repository": run.get("repository"),
               "revision": arguments.get("revision") or "main"}
        if errors := jobs.validate_download(job):
            fail("; ".join(errors), 400, errors=errors)
        run_id = new_id("r")
        self.luntu.submitting.add(run_id)
        self.store.add_run(account, {"id": run_id, "project": None, "type": "download", "recipe": None,
                                     "title": run["title"], "model": None, "datasets": None, "kind": job["kind"],
                                     "repository": job["repository"], "arguments": {"revision": job["revision"]}})
        try:
            await self.submit(account, {"id": run_id}, {**job, "id": run_id, "account": account}, None)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(present(self.store.run(account, run_id))), status=201)
