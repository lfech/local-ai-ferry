"""The Presets page: generated presets, their check, and the preset files (docs/luntu/research.md, Presets)."""

import asyncio
import json

from aiohttp import web

from . import autobatch, datasets, jobs, lotse, presetgen, recipes
from .common import ApiError, fail
from .handlers import body, Handlers, route
from .store import now


class PresetRoutes(Handlers):
    """Generate, check, import and export the presets of an account."""

    async def fields(self) -> tuple[dict[str, dict[str, dict]], str | None]:
        schemas = {command: await self.luntu.schema(command) for command in presetgen.COMMANDS}
        return ({command: jobs.schema_index(schema) for command, schema in schemas.items()},
                schemas["sft"].get("swift_version"))

    async def facts(self, account: str, request: dict) -> dict:
        """The model's facts, its context limit, the dataset's length profile and whether QLoRA can run."""
        info = context = data = None
        if request["model"] is not None:
            entry = self.luntu.workspace_model(request["model"])
            folder = self.luntu.local_model(entry["path"])
            try:
                info = autobatch.read_model_info(folder)
            except ValueError as exc:
                fail(f"cannot read the model {entry['path']}: {exc}")
            context = autobatch.context_limit(folder)
        if request["dataset"] is not None:
            command, rlhf_type = presetgen.KINDS[request["kind"]]
            found = self.luntu.resolve_dataset(account, request["dataset"], check=False)
            item = found["item"]
            if item.get("missing"):
                fail(f"dataset {item['name']} is missing: its files are gone")
            if reason := datasets.command_accepts(command, item.get("format"), rlhf_type):
                fail(f"dataset {item['name']}: {reason}")
            profile = await asyncio.to_thread(datasets.length_profile, found["local"])
            if profile is None:
                fail(f"dataset {item['name']} has no row that Luntu can read")
            rows = item.get("rows") if isinstance(item.get("rows"), int) and item["rows"] > 0 else profile["rows"]
            data = {**profile, "rows": rows, "id": request["dataset"], "name": item["name"]}
        available, _ = recipes.availability(recipes.get("sft-qlora") or {}, await self.luntu.packages())
        return {"info": info, "context": context, "data": data, "quantization": available}

    @staticmethod
    def inputs(request: dict, facts: dict) -> dict:
        """What the preset was generated from, as the file keeps it."""
        data = facts["data"]
        return {**{key: request[key] for key in ("kind", "aim", "size", "model", "gpu_mib")},
                "dataset": {key: data[key] for key in ("id", "name", "rows", "p50", "p95", "longest")} if data else None}

    async def answers(self, request) -> tuple[dict, dict]:
        raw = await body(request)
        checked, errors = presetgen.check_request(raw.get("inputs", raw))
        if errors:
            fail("; ".join(errors), 400, errors=errors)
        return raw, checked

    @route.post("/api/presets/generate")
    async def generate(self, request):
        _, checked = await self.answers(request)
        facts = await self.facts(request["account"], checked)
        fields, swift = await self.fields()
        result = presetgen.generate(checked, fields, info=facts["info"], context=facts["context"], data=facts["data"],
                                    quantization=facts["quantization"])
        result["inputs"] = self.inputs(checked, facts)
        result["swift_version"] = swift
        result["file"] = presetgen.to_file(result["name"], result["description"], result["values"], swift_version=swift,
                                           created=now(), inputs=result["inputs"])
        return web.json_response(result)

    @route.post("/api/presets/check")
    async def check(self, request):
        """Live validation and memory estimate of the values of every command (the expert mode)."""
        raw, checked = await self.answers(request)
        commands = raw.get("commands")
        if not isinstance(commands, dict) or not commands or not set(commands) <= set(presetgen.COMMANDS):
            fail("commands must be an object of pt, sft and rlhf values", 400)
        facts = await self.facts(request["account"], checked)
        fields, swift = await self.fields()
        size = checked["size"] or 1.7
        info = facts["info"] or recipes.example_model(size)
        primary = presetgen.KINDS[checked["kind"]][0]
        checks, typed_sections, errors = {}, {}, []
        for command, values in commands.items():
            typed, problems = jobs.validate_arguments(values, fields[command])
            if len(json.dumps(typed)) > presetgen.MAX_COMMAND_CHARS:
                problems.append("the preset is too large")
            typed_sections[command] = typed
            try:
                estimate = presetgen.evaluate(command, typed, info=info, gpu_mib=checked["gpu_mib"],
                                              data=facts["data"] if command == primary else None)
            except (TypeError, ValueError) as exc:
                estimate = {}
                problems.append(f"cannot estimate the memory: {exc}")
            checks[command] = {**estimate, "errors": problems}
            errors += [f"{command}: {problem}" for problem in problems]
        name = raw.get("name") if isinstance(raw.get("name"), str) else ""
        description = raw.get("description") if isinstance(raw.get("description"), str) else ""
        document = presetgen.to_file(name.strip(), description[:presetgen.MAX_DESCRIPTION], typed_sections,
                                     swift_version=swift, created=now(), inputs=self.inputs(checked, facts))
        return web.json_response({"checks": checks, "errors": errors, "file": document})

    @route.post("/api/presets/import")
    async def import_file(self, request):
        """Checks a preset file against the pinned schema; with `save` it becomes the account's preset (every command in
        one transaction), else its values return for a step. Nothing is saved when anything is refused."""
        raw = await body(request)
        document, save, command = raw.get("file"), raw.get("save", False), raw.get("command")
        if not isinstance(save, bool):
            fail("save must be true or false", 400)
        if command is not None and command not in presetgen.COMMANDS:
            fail("command must be pt, sft or rlhf", 400)
        if len(json.dumps(document)) > presetgen.MAX_FILE_CHARS:
            fail("the preset file is too large", 413)
        read, errors = presetgen.read_file(document)
        fields, swift = await self.fields()
        typed, problems = presetgen.check_sections(read.get("sections", {}), fields)
        errors += problems
        # LTS-5, RUI-27: each command's Lotse block is checked against the manifest; the step asks for the reference.
        blocks: dict[str, dict] = {}
        if read.get("lotse"):
            try:
                manifest = await self.luntu.lotse_manifest()
            except ApiError:
                manifest = None
            for each, raw_block in read["lotse"].items():
                block, block_problems = lotse.file_block(raw_block, each, manifest)
                errors += block_problems
                if block is not None:
                    blocks[each] = block
        if command is not None and command not in typed and not errors:
            errors.append(f"the file has no values for {command}")
        if errors:
            builtin = isinstance(document, dict) and recipes.is_builtin_preset(str(document.get("name", "")))
            status = 409 if builtin else 400
            fail("the preset file is refused: " + "; ".join(errors[:5]), status, errors=errors)
        warnings = []
        if read["swift_version"] and swift and read["swift_version"] != swift:
            warnings.append(f"The file was made for MS-SWIFT {read['swift_version']}; every value was checked against "
                            f"MS-SWIFT {swift}, which this Luntu runs.")
        saved = self.store.save_presets(request["account"], read["name"], typed, blocks) if save else None
        return web.json_response({"name": read["name"], "description": read["description"], "commands": typed,
                                  **({"lotse": blocks} if blocks else {}),
                                  "saved": saved is not None, "presets": saved or [], "warnings": warnings},
                                 status=201 if save else 200)

    @route.get("/api/presets/file")
    async def export_file(self, request):
        """The account's preset of that name, every command of it, as a preset file."""
        name = (request.query.get("name") or "").strip()
        if not name:
            fail("preset name is required", 400)
        if recipes.is_builtin_preset(name):
            fail("Built-in presets come with Luntu and are not exported", 409)
        rows = [row for row in self.store.presets(request["account"]) if row["name"] == name]
        if not rows:
            fail("no such preset", 404)
        try:
            _, swift = await self.fields()
        except ApiError:
            swift = None
        document = presetgen.to_file(name, "", {row["command"]: row["overrides"] for row in rows}, swift_version=swift,
                                     created=max(row["created"] for row in rows),
                                     lotse={row["command"]: row.get("lotse") for row in rows})
        return web.json_response(document, headers={
            "Content-Disposition": f'attachment; filename="{presetgen.file_name(name)}"'})
