"""What the forms offer."""

import json
from pathlib import Path

from aiohttp import web

from . import jobs, recipes
from .common import fail, RunnerUnavailable
from .handlers import body, Handlers, route


class SettingRoutes(Handlers):
    """Settings, export options, presets, recipes, argument schemas and GPUs."""

    @route.get("/api/settings")
    async def get_settings(self, request):
        return web.json_response({"online": self.settings.online, "prepare": self.settings.prepare,
                                  "sources": Path(self.settings.sources).is_dir()})

    @route.get("/api/presets")
    async def get_presets(self, request):
        account = request["account"]
        command = request.query.get("command") or None
        if command is not None and command not in jobs.TRAIN_TYPES.values():
            fail("command must be pt, sft or rlhf", 400)
        # T10: the built-in presets come first, read only.
        return web.json_response(recipes.builtin_presets(command) + self.store.presets(account, command))

    @route.post("/api/presets")
    async def save_preset(self, request):
        account = request["account"]
        data = await body(request)
        command, name, overrides = data.get("command"), data.get("name"), data.get("overrides")
        if command not in jobs.TRAIN_TYPES.values():
            fail("command must be pt, sft or rlhf", 400)
        if not isinstance(name, str) or not jobs.NAME_TEXT.fullmatch(name.strip()):
            fail("a preset needs a name of up to 80 characters", 400)
        if recipes.is_builtin_preset(name):
            fail("Built-in presets cannot be changed", 409)
        if not isinstance(overrides, dict):
            fail("overrides must be an object", 400)
        fields = jobs.schema_index(await self.luntu.schema(command))
        typed, errors = jobs.validate_arguments(overrides, fields)
        if errors:
            fail("; ".join(errors[:5]), 400)
        if len(json.dumps(typed)) > 100000:
            fail("the preset is too large", 413)
        return web.json_response(self.store.save_preset(account, command, name.strip(), typed), status=201)

    @route.delete("/api/presets")
    async def delete_preset(self, request):
        account = request["account"]
        # Without a command, the preset of every command goes (the Presets page).
        command, name = request.query.get("command"), request.query.get("name")
        if command is not None and command not in jobs.TRAIN_TYPES.values():
            fail("command must be pt, sft or rlhf", 400)
        if not isinstance(name, str) or not name.strip():
            fail("preset name is required", 400)
        if recipes.is_builtin_preset(name):
            fail("Built-in presets cannot be changed", 409)
        if not self.store.delete_preset(account, command, name.strip()):
            fail("no such preset", 404)
        return web.json_response({"deleted": name.strip()})

    @route.get("/api/recipes")
    async def list_recipes(self, request):
        packages = await self.luntu.packages()
        return web.json_response([recipes.public(r, packages) for r in recipes.RECIPES])

    @route.get("/api/export/options")
    async def list_export_options(self, request):
        return web.json_response({"quantizations": list(jobs.EXPORT_QUANTIZATIONS),
                                  "default": jobs.EXPORT_QUANTIZATION, "template": None})

    @route.get("/api/schema/{command}")
    async def get_schema(self, request):
        command = request.match_info["command"]
        if command not in jobs.TRAIN_TYPES.values():
            fail("the command is pt, sft or rlhf", 404)
        schema = await self.luntu.schema(command)
        return web.json_response({key: schema[key] for key in ("swift_version", "groups", "refused")})

    @route.get("/api/gpus")
    async def gpus(self, request):
        try:
            status, answer = await self.luntu.runner.call("GET", "/gpus")
        except RunnerUnavailable:
            return web.json_response({"mode": "cpu", "gpus": [], "running": 0, "queued": 0, "error": "runner not reachable"})
        return web.json_response(answer, status=status)
