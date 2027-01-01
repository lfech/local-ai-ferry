"""Runs."""

import asyncio
import json

from aiohttp import web

from . import control, files, jobs, metrics, runmeta
from .backend import compare
from .common import DONE_STATUSES, fail, LOG_CHUNK, NO_FOLDER, RunnerUnavailable, signing_time
from .handlers import body, Handlers, route
from .store import ACTIVE, new_id


class RunRoutes(Handlers):
    """Steps: plan, start, list, compare, note, cancel, delete and follow."""

    @route.post("/api/runs/plan")
    async def plan_run(self, request):
        data = await body(request)
        self.acting(request, "projects", data.get("project"))
        result = await self.luntu.plan(request["account"], data)
        shown = ("arguments", "yaml", "autobatch", "errors", "template", "reference", "length", "cost", "early_stop",
                 "after", "lotse")
        return web.json_response({key: result[key] for key in shown if key in result})

    @route.post("/api/runs")
    async def start_run(self, request):
        data = await body(request)
        # A step in another account's training belongs to that account (r.all.write).
        self.acting(request, "projects", data.get("project"))
        account = request["account"]
        result = await self.luntu.plan(account, data)
        if result["errors"] or not result["job"]:
            fail("; ".join(result["errors"]) or "no plan", 400, errors=result["errors"])
        sources = self.luntu.sources()
        if any((sources.get(identifier) or {}).get("importable") for identifier in data["datasets"]):
            # The plan holds; only now are the raw files copied into the account's datasets, and the run trains on the copies.
            copies = [(await self.luntu.import_dataset(account, i, data["project"]))["id"] if (sources.get(i) or {}).get("importable")
                      else i for i in data["datasets"]]
            result = await self.luntu.plan(account, {**data, "datasets": copies})
            if result["errors"] or not result["job"]:
                fail("; ".join(result["errors"]) or "no plan", 400, errors=result["errors"])
        recipe, job = result["recipe"], result["job"]
        run_id = new_id("r")
        folder = self.luntu.run_folder(account, job["project"], run_id)
        job = {**job, "id": run_id}
        self.luntu.submitting.add(run_id)
        if job.get("after"):
            # T8: the step waits for the earlier one; the runner keeps it and starts it from that run's result.
            runmeta.put(self.store, run_id, account, after=job["after"], origin={"kind": "after", "run": job["after"]})
        if result.get("lotse_record"):
            # LTS-4: repeat and resume take the block from here unchanged.
            runmeta.put(self.store, run_id, account, lotse=result["lotse_record"])
        cost = result["cost"]
        if cost and cost["steps"]:
            runmeta.put(self.store, run_id, account, request={"tokens_per_step": round(cost["tokens"] / cost["steps"], 1)})
        # A new Train try resets the following Evaluate and Release stage output; generated resources stay.
        existing = [r["id"] for r in self.store.runs(account, job["project"])]
        if existing:
            self.store.hide_runs(job["project"], ("evaluate", "release"), existing)
        self.store.add_run(account, {"id": run_id, "project": job["project"], "type": recipe["command"], "recipe": recipe["id"],
                                     "recipe_version": recipe.get("version", 1),
                                     "title": recipe["title"], "model": result["model_path"], "datasets": result["dataset_ids"],
                                     "arguments": result["arguments"], "autobatch": result["autobatch"],
                                     **({"status": "waiting"} if job.get("after") else {})})
        try:
            try:
                folder.mkdir(parents=True)
            except OSError as exc:
                self.store.delete_run(run_id)
                fail(f"cannot create the run folder: {exc}", 500)
            await self.submit(account, {"id": run_id}, job, folder)
        finally:
            self.luntu.submitting.discard(run_id)
        return web.json_response(self.luntu.run_item(self.store.run(account, run_id)), status=201)

    @route.get("/api/runs")
    async def list_runs(self, request):
        project = request.query.get("project")
        if project:
            self.acting(request, "projects", project)
            if not self.store.project(request["account"], project):
                fail("no such training", 404)
            found = self.store.runs(request["account"], project)
        else:
            found = self.store.everyone("runs") if self.reads_all(request) else self.store.runs(request["account"])
        return web.json_response([self.luntu.run_item(r, detail=False) | await self.mark(request, r["account"]) for r in found])

    # T11: compare two training runs of the account: differing arguments, model, datasets and final metrics.
    @route.get("/api/runs/compare")
    async def compare_runs(self, request):
        found, marks = [], {}
        for key in ("a", "b"):
            run, marks[key] = await self.shared_run(request, request.query.get(key, ""), f"no such run {key}")
            if run["type"] not in jobs.TRAIN_TYPES.values():
                fail("only training runs can be compared", 400)
            found.append(run)
        compared = compare(self.luntu, *found)
        for key, mark in marks.items():
            compared[key].update(mark)
        return web.json_response(compared)

    # T11: notes on a run, by its owner.
    @route.patch("/api/runs/{id}")
    async def patch_run(self, request):
        run = self.own_run(request)
        account = request["account"]
        data = await body(request)
        notes = data.get("notes")
        if set(data) != {"notes"} or not isinstance(notes, str) or len(notes) > runmeta.NOTES_LIMIT or "\0" in notes:
            fail(f"notes must be text of up to {runmeta.NOTES_LIMIT} characters", 400)
        runmeta.put(self.store, run["id"], account, notes=notes)
        return web.json_response(self.luntu.run_item(self.store.run(account, run["id"])))

    @route.get("/api/runs/{id}")
    async def get_run(self, request):
        run, mark = await self.shared_run(request, request.match_info["id"])
        return web.json_response({**self.luntu.run_item(run), **mark})

    @route.delete("/api/runs/{id}")
    async def delete_run(self, request):
        run = self.own_run(request)
        account = request["account"]
        if run["status"] == "waiting":
            fail("cancel the waiting step first", 409)
        if run["status"] in ACTIVE or run["id"] in self.luntu.submitting:
            fail("cancel the running job first", 409)
        follower = next((r["id"] for r in self.store.runs(account) if r["status"] == "waiting"
                         and runmeta.get(self.store, r["id"])["after"] == run["id"]), None)
        if follower:
            fail(f"the step {follower} waits for this one; cancel it first", 409)
        self.store.delete_run(run["id"])
        runmeta.drop(self.store, run["id"])
        self.luntu.phases.pop(run["id"], None)
        self.luntu.failures.pop(run["id"], None)
        return web.json_response({"deleted": run["id"]})

    @route.post("/api/runs/{id}/cancel")
    async def cancel_run(self, request):
        run = self.own_run(request)
        me = request.get("me")
        needed = control.cancel_permission(run["type"])
        if isinstance(me, dict) and not control.allowed(me.get("permissions"), needed):
            fail(f'This account lacks the permission "{needed}".', 403)
        if run["status"] not in (*ACTIVE, "waiting"):
            fail(f"the run is {run['status']}", 409)
        try:
            status, _ = await self.luntu.runner.call("POST", f"/jobs/{run['id']}/cancel")
        except RunnerUnavailable:
            status = 502
        if status == 404:
            if run["type"] == "prepare":
                await self.luntu.finish_prepare(run, "cancelled")
            elif run["type"] == jobs.GENERATE_TYPE:
                await self.luntu.finish_generate(run, "cancelled")
            self.luntu.phases.pop(run["id"], None)
            self.store.update_run(run["id"], status="cancelled", finished=signing_time())
        elif status >= 400:
            fail("the runner could not cancel the run", 502)
        return web.json_response(self.luntu.run_item(self.store.run(request["account"], run["id"])))

    @route.get("/api/runs/{id}/events")
    async def events(self, request):
        run, _ = await self.shared_run(request, request.match_info["id"])
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                               "X-Accel-Buffering": "no"})
        await response.prepare(request)

        async def send(name: str, data):
            await response.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())

        offset, pending, shown, quiet, stage = 0, b"", None, 0, None
        folder = None if run["type"] in NO_FOLDER else self.luntu.run_folder(run["account"], run["project"], run["id"])
        try:
            while True:
                if self.luntu.paused is not None:
                    break
                run = self.store.run(run["account"], run["id"])
                if run is None:
                    break
                lines = []
                if folder is None:
                    status, answer = await self.luntu.runner.call("GET", f"/jobs/{run['id']}/log?offset={offset}")
                    if status == 200:
                        lines, offset = answer["lines"], answer["next"]
                else:
                    try:
                        with files.open_binary(folder / "train.log") as stream:
                            stream.seek(offset)
                            chunk = stream.read(LOG_CHUNK)
                    except OSError:
                        chunk = b""
                    offset += len(chunk)
                    pieces = (pending + chunk).split(b"\n")
                    pending = pieces.pop()
                    lines = [piece.decode("utf-8", "replace") for piece in pieces]
                    if run["status"] not in ACTIVE and not chunk and pending:
                        lines, pending = [pending.decode("utf-8", "replace")], b""
                done = run["status"] in DONE_STATUSES
                # A prepare job prints its progress as JSON lines: the bar shows them, the log does not.
                for line in lines:
                    stage = (metrics.parse_prepare_progress(line) or metrics.parse_generate_progress(line)
                             or metrics.parse_download_progress(line) or stage)
                lines = [line for line in lines if not line.startswith(('{"prepare_progress"', '{"generate_progress"', '{"download_progress"'))]
                progress = self.luntu.log_state(folder)[0] if folder else stage["progress"] if stage else None
                eta = self.luntu.log_eta(folder) if folder and run["status"] in ACTIVE else None
                state = {"status": run["status"], **({"progress": progress} if progress is not None else {}),
                         **({"eta": eta} if eta is not None else {}),
                         **({"phase": stage["label"]} if stage and run["status"] in ACTIVE else {}),
                         **({"failed": stage["failed"], "failed_percent": stage["failed_percent"],
                             "failed_total_percent": stage["failed_total_percent"]}
                            if stage and run["status"] in ACTIVE and stage.get("failed") else {})}
                if run["status"] == "succeeded":
                    state["progress"] = 1.0
                # The browser stops reading at a terminal status, so that comes last, after every line.
                if not done and state != shown:
                    shown = state
                    await send("status", state)
                if lines:
                    await send("log", {"lines": lines})
                    for line in lines:
                        if (metric := metrics.parse_metric(line)):
                            await send("metric", metric)
                    quiet = 0
                    if len(lines) < 50:
                        await asyncio.sleep(0.5)
                elif done and not pending:
                    await send("status", state)
                    break
                else:
                    quiet += 1
                    if quiet % 15 == 0:
                        await response.write(b": keep-alive\n\n")
                    await asyncio.sleep(1)
        except (ConnectionResetError, asyncio.CancelledError):
            raise
        except RunnerUnavailable:
            pass
        return response
