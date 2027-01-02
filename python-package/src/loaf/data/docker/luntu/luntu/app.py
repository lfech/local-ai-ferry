"""Luntu, loaf's research UI: the JSON API of docs/luntu/research.md and the static frontend.

Luntu has no route out and no Docker socket (RUI-5). It reads the research models and datasets, writes run folders and
uploads below /runs (`ui/` of the training volume) and its ledger below /state, and hands typed jobs to the runner.
Every request except the health check must carry the gate's signed account header (RUI-2).
"""

import asyncio
import logging
import os
from pathlib import Path

from aiohttp import web

from . import control, privileges, signing
from .access import Access
from .backend import Luntu
from .background import monitor, watch_pause
from .common import fail, LOG, Runner, Settings
from .routes_checkpoints import CheckpointRoutes
from .routes_control import ControlRoutes
from .routes_datasets import DatasetRoutes
from .routes_exports import ExportRoutes
from .routes_models import ModelRoutes
from .routes_presets import PresetRoutes
from .routes_projects import ProjectRoutes
from .routes_repeats import RepeatRoutes
from .routes_runs import RunRoutes
from .routes_settings import SettingRoutes
from .routes_sources import SourceRoutes
from .store import Store


PORT = 7860
LUNTU_KEY = web.AppKey("luntu", Luntu)


TOPICS = (ControlRoutes, SettingRoutes, PresetRoutes, ProjectRoutes, ModelRoutes, CheckpointRoutes, DatasetRoutes, SourceRoutes, RunRoutes,
          ExportRoutes, RepeatRoutes)


def page(settings: Settings):
    """The handler of the static frontend: a file of it, else its page."""
    async def spa(request):
        if request.path.startswith("/api/"):
            fail("no such API path", 404)
        root = Path(settings.web).resolve()
        target = (root / request.match_info["tail"]).resolve()
        if request.match_info["tail"] and target.is_file() and target.is_relative_to(root):
            return web.FileResponse(target)
        index = root / "index.html"
        if not index.is_file():
            fail("the frontend is not installed", 404)
        return web.FileResponse(index, headers={"Cache-Control": "no-cache"})
    return spa


def make_app(luntu: Luntu) -> web.Application:
    if luntu.guard is None:
        luntu.guard = control.Guard(luntu.settings.guard_url, luntu.settings.guard_key_file)
    app = web.Application(middlewares=[Access(luntu).authenticate], client_max_size=1 << 20)
    for topic in TOPICS:
        app.add_routes(topic(luntu).routes())
    app.router.add_get("/{tail:.*}", page(luntu.settings))
    app[LUNTU_KEY] = luntu
    return app


async def serve(settings: Settings):
    # The secrets are host-owned and owner-only: read them as root, then give up root before anything else is opened.
    signing_key = signing.read_key(settings.signing_key_file)
    runner_key = Path(settings.runner_key_file).read_text(encoding="utf-8").strip()
    guard = control.Guard(settings.guard_url, settings.guard_key_file)
    privileges.drop()
    Path(settings.state).mkdir(parents=True, exist_ok=True)
    luntu = Luntu(settings, Store(str(Path(settings.state) / "luntu.db")), Runner(settings.runner_url, runner_key),
                  signing_key, guard=guard)
    runner = web.AppRunner(make_app(luntu))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    task = asyncio.ensure_future(monitor(luntu))
    watching = asyncio.ensure_future(watch_pause(luntu))
    LOG.info("luntu listens on %s", PORT)
    try:
        await asyncio.Event().wait()
    finally:
        task.cancel()
        watching.cancel()
        await runner.cleanup()
        await luntu.runner.close()
        await guard.close()


def main():
    os.umask(0o002)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(serve(Settings.from_env()))


if __name__ == "__main__":
    main()
