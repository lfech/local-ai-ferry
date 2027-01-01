# tests/test_luntu_presets.py - Luntu's Presets page: the generator rules, the preset file and its refusals.
"""The generator is pure and runs against the pinned MS-SWIFT schema that the frontend bakes in; the API tests run the
app in-process against the scripted runner of test_luntu_backend and check that a refused file saves nothing."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

from tests import DATA
from tests import test_luntu_backend as base

sys.path.insert(0, str(DATA / "docker" / "luntu"))
from luntu import autobatch, datasets, jobs, lotse, presetgen  # noqa: E402
from luntu.store import Store  # noqa: E402

BAKED = json.loads((DATA / "docker" / "luntu" / "web" / "src" / "lib" / "baked-schema.json").read_text(encoding="utf-8"))
PINNED = {command: jobs.schema_index(BAKED[command]) for command in presetgen.COMMANDS}
DATA_3000 = {"rows": 3000, "p50": 300, "p90": 900, "p95": 1300, "longest": 5000}


def ask(**changes) -> dict:
    request, errors = presetgen.check_request({"kind": "sft", "aim": "balanced", "size": 8, "gpu_mib": 24000, **changes})
    assert not errors, errors
    return request


def generate(data=None, fields=PINNED, **changes) -> dict:
    return presetgen.generate(ask(**changes), fields, data=data)


class GeneratorTests(unittest.TestCase):
    def test_every_argument_is_one_of_the_pinned_schema(self):
        for kind in presetgen.KINDS:
            for aim in presetgen.AIMS:
                for gpu in (None, 0, 8000, 24000, 80000):
                    for size in (0.6, 8, 70):
                        for data in (None, DATA_3000):
                            result = generate(data, kind=kind, aim=aim, gpu_mib=gpu, size=size)
                            label = (kind, aim, gpu, size, bool(data))
                            self.assertFalse([w for w in result["warnings"] if "is no argument" in w], label)
                            self.assertEqual(set(result["values"]), set(presetgen.COMMANDS), label)
                            for command, values in result["values"].items():
                                typed, errors = jobs.validate_arguments(values, PINNED[command])
                                self.assertEqual((typed, errors), (values, []), (label, command))
                                self.assertEqual({**result["shared"], **result["commands"][command]}, values)
                            self.assertNotIn("beta", result["values"]["sft"])
                            self.assertEqual(result["values"]["rlhf"]["rlhf_type"],
                                             presetgen.KINDS[kind][1] or "dpo", label)

    def test_the_result_is_deterministic(self):
        self.assertEqual(generate(DATA_3000), generate(DATA_3000))

    def test_the_method_follows_the_memory(self):
        method = lambda **changes: generate(**changes)["checks"]["sft"]["method"]  # noqa: E731
        self.assertEqual(method(size=0.6, aim="thorough"), "full")
        self.assertEqual(method(size=0.6, aim="balanced"), "lora")
        self.assertEqual(method(size=8, aim="thorough", gpu_mib=80000), "lora")
        self.assertEqual(method(size=8, gpu_mib=16000), "qlora")
        self.assertEqual(method(size=8, gpu_mib=None), "lora")
        cpu = generate(gpu_mib=0)
        self.assertEqual(cpu["checks"]["sft"]["method"], "lora")
        self.assertIsNone(cpu["checks"]["sft"]["fits"])
        self.assertTrue(any("CPU" in warning for warning in cpu["warnings"]))
        self.assertIsNone(generate(gpu_mib=None)["checks"]["sft"]["fits"])
        # Without bitsandbytes in the worker image no quantization is ever proposed.
        plain = presetgen.generate(ask(gpu_mib=16000), PINNED, quantization=False)
        self.assertTrue(all("quant_method" not in values for values in plain["values"].values()))

    def test_what_does_not_fit_is_said_and_shortened(self):
        tight = generate(size=8, gpu_mib=10500)
        self.assertEqual(tight["checks"]["sft"]["method"], "qlora")
        self.assertLess(tight["values"]["sft"]["max_length"], 2048)
        self.assertTrue(any("shortened" in warning for warning in tight["warnings"]))
        hopeless = generate(size=70, gpu_mib=8000)
        self.assertFalse(hopeless["checks"]["sft"]["fits"])
        self.assertTrue(any("does not fit" in warning for warning in hopeless["warnings"]))
        roomy = generate(size=8, gpu_mib=80000)
        self.assertTrue(roomy["checks"]["sft"]["fits"])
        self.assertLessEqual(roomy["checks"]["sft"]["estimate_mib"], 80000 * autobatch.BUDGET)

    def test_rank_and_alpha_per_aim(self):
        for aim, rank in presetgen.RANKS.items():
            values = generate(aim=aim, gpu_mib=80000)["values"]
            self.assertEqual((values["sft"]["lora_rank"], values["sft"]["lora_alpha"]), (rank, 2 * rank))
            self.assertEqual(values["pt"]["lora_rank"], 2 * rank)
        self.assertNotIn("lora_rank", generate(size=0.6, aim="thorough")["values"]["sft"])

    def test_learning_rate_per_command_and_method(self):
        values = generate(gpu_mib=80000)["values"]
        self.assertEqual((values["pt"]["learning_rate"], values["sft"]["learning_rate"], values["rlhf"]["learning_rate"]),
                         (1e-4, 1e-4, 5e-5))
        full = generate(size=0.6, aim="thorough", gpu_mib=80000)["values"]
        self.assertEqual((full["pt"]["learning_rate"], full["sft"]["learning_rate"], full["rlhf"]["learning_rate"]),
                         (2e-5, 1e-5, 5e-6))
        self.assertEqual(generate(size=70, gpu_mib=200000)["values"]["sft"]["learning_rate"], 5e-5)

    def test_preference_types_get_their_beta(self):
        simpo = generate(kind="simpo")["values"]["rlhf"]
        self.assertEqual((simpo["beta"], simpo["simpo_gamma"], simpo["cpo_alpha"]), (2.0, 0.5, 0.0))
        self.assertEqual(generate(kind="kto")["values"]["rlhf"]["beta"], 0.1)
        self.assertEqual(generate(kind="kto")["checks"]["rlhf"]["recipe"], "kto-lora")

    def test_epochs_follow_the_rows_and_the_aim(self):
        epochs = lambda rows, aim="balanced": generate({**DATA_3000, "rows": rows}, aim=aim)["values"]["sft"]["num_train_epochs"]  # noqa: E731
        self.assertEqual([epochs(500), epochs(5000), epochs(50000)], [3, 2, 1])
        self.assertEqual([epochs(500, "thorough"), epochs(500, "quick")], [5, 1])
        steps = generate({**DATA_3000, "rows": 50000}, aim="quick")
        self.assertEqual((steps["values"]["sft"]["max_steps"], steps["checks"]["sft"]["steps"]), (30, 30))

    def test_max_length_follows_the_rows(self):
        self.assertEqual(generate(DATA_3000, gpu_mib=80000)["values"]["sft"]["max_length"], 1536)
        self.assertEqual(generate(DATA_3000, gpu_mib=80000, aim="thorough")["values"]["sft"]["max_length"], 5120)
        self.assertEqual(generate(DATA_3000, gpu_mib=80000, aim="quick")["values"]["sft"]["max_length"], 1024)
        limited = presetgen.generate(ask(gpu_mib=80000, aim="thorough"), PINNED, data=DATA_3000, context=4096)
        self.assertEqual(limited["values"]["sft"]["max_length"], 4096)
        self.assertEqual(generate(gpu_mib=80000)["values"]["pt"]["truncation_strategy"], "split")

    def test_evaluation_needs_enough_rows(self):
        few = generate({**DATA_3000, "rows": 20})
        self.assertEqual(few["values"]["sft"]["split_dataset_ratio"], 0.0)
        self.assertNotIn("eval_steps", few["values"]["sft"])
        self.assertTrue(any("evaluation" in warning for warning in few["warnings"]))
        many = generate(DATA_3000, gpu_mib=80000)["values"]["sft"]
        self.assertEqual(many["save_steps"], many["eval_steps"])

    def test_an_argument_that_the_schema_lacks_is_never_emitted(self):
        fields = {command: {k: v for k, v in PINNED[command].items() if k != "warmup_ratio"} for command in PINNED}
        result = generate(fields=fields)
        self.assertTrue(all("warmup_ratio" not in values for values in result["values"].values()))
        self.assertTrue(any("warmup_ratio is no argument" in warning for warning in result["warnings"]))

    def test_refused_answers(self):
        for changes in ({"kind": "grpo"}, {"aim": "fast"}, {"size": 0}, {"size": True}, {"gpu_mib": -1},
                        {"size": None}, {"dataset": 3}, {"model": 4}):
            _, errors = presetgen.check_request({"kind": "sft", "size": 8, **changes})
            self.assertTrue(errors, changes)
        self.assertTrue(presetgen.check_request([])[1])


class PresetFileTests(unittest.TestCase):
    def test_round_trip_keeps_every_value(self):
        result = generate(DATA_3000)
        document = presetgen.to_file(result["name"], result["description"], result["values"], swift_version="4.6.2",
                                     created="2026-12-28T10:00:00Z", inputs={"kind": "sft"})
        # A file has a lotse key only with a Lotse block (LTS-5).
        self.assertEqual(set(document), presetgen.FILE_KEYS - {"lotse"})
        self.assertTrue(document["shared"])
        read, errors = presetgen.read_file(json.loads(json.dumps(document)))
        self.assertEqual(errors, [])
        self.assertEqual(read["sections"], result["values"])
        typed, errors = presetgen.check_sections(read["sections"], PINNED)
        self.assertEqual((typed, errors), (result["values"], []))
        self.assertEqual(presetgen.file_name("Balanced fine-tuning 8B"), "Balanced-fine-tuning-8B.loaf-preset.json")

    def test_a_wrong_file_is_refused_with_every_reason(self):
        good = presetgen.to_file("mine", "", {"sft": {"max_length": 1024}}, swift_version="4.6.2", created="x")
        for changes, reason in (({"format": "yaml"}, "format"), ({"version": 2}, "version"), ({"extra": 1}, "unknown keys"),
                                ({"name": "DoRA"}, "built-in"), ({"name": ""}, "name"), ({"commands": {}}, "commands"),
                                ({"commands": {"grpo": {}}}, "no training command"), ({"commands": {"sft": []}}, "object"),
                                ({"shared": []}, "shared"), ({"description": "x" * 501}, "description")):
            _, errors = presetgen.read_file({**good, **changes})
            self.assertTrue(any(reason in error for error in errors), (changes, errors))
        self.assertTrue(presetgen.read_file("text")[1])
        _, errors = presetgen.check_sections({"sft": {"no_such_argument": 1, "use_hf": True, "max_length": "long"},
                                              "rlhf": {"beta": 0.1}}, PINNED)
        self.assertEqual(len(errors), 3, errors)
        self.assertTrue(all(error.startswith("sft: ") for error in errors))
        _, errors = presetgen.check_sections({"sft": {"beta": 0.1}}, PINNED)
        self.assertEqual(errors, ["sft: beta is not an argument of this MS-SWIFT command"])
        _, errors = presetgen.check_sections({"sft": {"target_modules": ["x" * 1000] * 120}}, PINNED)
        self.assertIn("sft: the preset is too large", errors)

    # The training backend per step (lotse-in-luntu.md, U3): a preset file keeps the backend and the phase choices, never
    # the reference text; a backend that this Lotse does not know, or one that does not train, is refused; a planned one
    # is kept, for the step to mark.
    def test_a_preset_file_keeps_its_backend_and_refuses_an_unknown_one(self):
        from loaf import lotse as host_lotse
        manifest = host_lotse.release_manifest()
        block = {"modules": {}, "reference": "d1", "backend": "trl", "phases": {"generate": "vllm"}}
        document = presetgen.to_file("mine", "", {"sft": {"max_length": 1024}}, swift_version="4.6.2", created="x",
                                     lotse={"sft": block})
        self.assertEqual(document["lotse"], {"sft": {"modules": {}, "backend": "trl", "phases": {"generate": "vllm"}}})
        read, errors = presetgen.read_file(json.loads(json.dumps(document)))
        self.assertEqual(errors, [])
        kept, problems = lotse.file_block(read["lotse"]["sft"], "sft", manifest)
        self.assertEqual((kept, problems), ({"modules": {}, "reference": None, "backend": "trl",
                                             "phases": {"generate": "vllm"}}, []))
        plain = presetgen.to_file("mine", "", {"sft": {}}, swift_version="4.6.2", created="x",
                                  lotse={"sft": {"modules": {}, "reference": None}})
        self.assertEqual(plain["lotse"], {"sft": {"modules": {}}})
        self.assertNotIn("backend", lotse.file_block(plain["lotse"]["sft"], "sft", manifest)[0])
        for backend in ("deepspeed", "vllm"):
            _, problems = lotse.file_block({"modules": {}, "backend": backend}, "sft", manifest)
            self.assertEqual(problems, [f"sft: Lotse {manifest['lotse']} has no training backend {backend}"])
        _, problems = lotse.file_block({"modules": {}, "backend": "trl"}, "sft", None)
        self.assertTrue(problems)


class LengthProfileTests(unittest.TestCase):
    def test_profile_percentiles_and_bound(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-profile-"))
        self.addCleanup(lambda: [p.unlink() for p in folder.iterdir()] and folder.rmdir())
        path = folder / "data.jsonl"
        path.write_text("".join(json.dumps({"text": "word " * (10 * i)}) + "\n" for i in range(1, 101)) + "not json\n",
                        encoding="utf-8")
        profile = datasets.length_profile(path)
        self.assertEqual((profile["rows"], profile["sampled"]), (100, False))
        self.assertLess(profile["p50"], profile["p95"])
        self.assertLessEqual(profile["p95"], profile["longest"])
        bounded = datasets.length_profile(path, rows=10)
        self.assertEqual((bounded["rows"], bounded["sampled"]), (10, True))
        self.assertIsNone(datasets.length_profile(folder / "missing.jsonl"))


class StoreTests(unittest.TestCase):
    def test_a_failed_save_leaves_the_preset_unchanged(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-presets-"))
        store = Store(str(folder / "luntu.db"))
        self.addCleanup(lambda: (store.close(), [p.unlink() for p in folder.iterdir()], folder.rmdir()))
        store.save_presets("alice", "mine", {"pt": {"max_length": 1}, "sft": {"max_length": 2}})
        with self.assertRaises(TypeError):
            store.save_presets("alice", "mine", {"sft": {"max_length": 3}, "rlhf": {"beta": object()}})
        self.assertEqual({row["command"]: row["overrides"] for row in store.presets("alice")},
                         {"pt": {"max_length": 1}, "sft": {"max_length": 2}})
        saved = store.save_presets("alice", "mine", {"rlhf": {"beta": 0.2}})
        self.assertEqual([(row["command"], row["overrides"]) for row in saved], [("rlhf", {"beta": 0.2})])
        self.assertTrue(store.delete_preset("alice", None, "mine"))
        self.assertEqual(store.presets("alice"), [])


@unittest.skipUnless(base.HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the Luntu API tests.")
class PresetApiTests(base.ApiTestCase):
    async def own(self, account="alice"):
        return [p for p in await self.get("presets", account=account) if not p.get("builtin")]

    async def test_generate_from_a_model_and_a_dataset(self):
        project = await self.project()
        _, upload = await self.upload(project)
        self.runner.gpus = {"mode": "gpu", "gpus": [{"index": 0, "name": "A", "total_mib": 24000, "free_mib": 20000}],
                            "running": 0, "queued": 0}
        result = await self.post("presets/generate", {"kind": "sft", "aim": "balanced", "model": "/models/tiny",
                                                      "dataset": upload["id"], "gpu_mib": 20000}, expect=200)
        self.assertEqual(result["inputs"]["dataset"]["rows"], len(base.MESSAGES))
        self.assertTrue(result["checks"]["sft"]["fits"])
        self.assertIsInstance(result["checks"]["sft"]["steps"], int)
        self.assertEqual(result["file"]["format"], "loaf-preset")
        self.assertEqual(result["file"]["swift_version"], "4.6.2")
        self.assertTrue(set(result["reasons"]["sft"]) <= set(result["values"]["sft"]))
        for body, status in (({"kind": "grpo", "size": 1}, 400), ({"kind": "sft"}, 400),
                             ({"kind": "dpo", "size": 1, "dataset": upload["id"]}, 400),
                             ({"kind": "sft", "size": 1, "dataset": "dmissing"}, 404),
                             ({"kind": "sft", "model": "/models/none"}, 404)):
            await self.api("POST", "presets/generate", json_body=body, expect=status)
        self.assertEqual(await self.own(), [])

    async def test_check_lists_what_is_wrong(self):
        answer = await self.post("presets/check", {"inputs": {"kind": "sft", "size": 1.7, "gpu_mib": 8000},
                                                   "commands": {"sft": {"max_length": 1024, "no_such": 1},
                                                                "rlhf": {"beta": 0.1}}}, expect=200)
        self.assertEqual(answer["errors"], ["sft: no_such is not an argument of this MS-SWIFT command"])
        self.assertEqual((answer["checks"]["sft"]["max_length"], answer["checks"]["rlhf"]["errors"]), (1024, []))
        self.assertIsInstance(answer["checks"]["sft"]["estimate_mib"], int)
        await self.api("POST", "presets/check", json_body={"inputs": {"kind": "sft", "size": 1}, "commands": {"x": {}}},
                       expect=400)

    async def test_import_saves_exports_and_refuses(self):
        generated = await self.post("presets/generate", {"kind": "dpo", "size": 1.7, "gpu_mib": 24000}, expect=200)
        document = {**generated["file"], "name": "my dpo"}
        saved = await self.post("presets/import", {"file": document, "save": True}, expect=201)
        self.assertEqual({p["command"] for p in saved["presets"]}, {"pt", "sft", "rlhf"})
        listed = {p["command"]: p["overrides"] for p in await self.own()}
        self.assertEqual(listed, generated["values"])
        self.assertEqual(await self.own("bob"), [])
        exported = await self.api("GET", "presets/file?name=my+dpo", expect=200)
        self.assertIn("my-dpo.loaf-preset.json", exported.headers["Content-Disposition"])
        again = await exported.json()
        read, errors = presetgen.read_file(again)
        self.assertEqual((errors, read["sections"]), ([], generated["values"]))
        # Applying to a step returns the values of that command and saves nothing.
        applied = await self.post("presets/import", {"file": {**document, "name": "other"}, "command": "rlhf"}, expect=200)
        self.assertEqual((applied["commands"]["rlhf"], applied["saved"]), (generated["values"]["rlhf"], False))
        before = await self.own()
        for body, status in (({"file": {**document, "commands": {"sft": {"no_such": 1}}}, "save": True}, 400),
                             ({"file": {**document, "shared": {"use_hf": True}}, "save": True}, 400),
                             ({"file": {**document, "name": "DoRA"}, "save": True}, 409),
                             ({"file": {**document, "format": "other"}, "save": True}, 400),
                             ({"file": {**document, "commands": {"sft": {}}}, "command": "pt"}, 400),
                             ({"file": {**document, "description": "x" * 400001}, "save": True}, 413),
                             ({"file": document, "save": "yes"}, 400)):
            answer = await (await self.api("POST", "presets/import", json_body=body, expect=status)).json()
            if status == 400 and "errors" in answer:
                self.assertTrue(answer["errors"])
        self.assertEqual(await self.own(), before)
        await self.api("GET", "presets/file?name=missing", expect=404)
        await self.api("GET", "presets/file?name=DoRA", expect=409)
        await self.api("DELETE", "presets?name=my+dpo", expect=200)
        self.assertEqual(await self.own(), [])

    async def test_an_imported_preset_plans_without_errors(self):
        project = await self.project()
        _, upload = await self.upload(project)
        generated = await self.post("presets/generate", {"kind": "sft", "model": "/models/tiny", "gpu_mib": 0}, expect=200)
        plan = await self.post("runs/plan", self.plan_body(project, upload["id"], overrides=generated["values"]["sft"]),
                               expect=200)
        self.assertEqual(plan["errors"], [])


if __name__ == "__main__":
    unittest.main()
