# tests/test_luntu_lotse.py - Lotse in Luntu: the check of a step's block, the runner, the worker and the API (LTS-1 to LTS-7).
"""The manifest in these tests is the one that loaf's shipped Lotse release prints (`loaf.lotse.release_manifest`), so
the checks run against the real module list; the parity tests run the release's own `config.resolve` beside Luntu's
check. The API tests reuse the in-process app of test_luntu_backend with a runner that also answers the manifest."""

import copy
import importlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from tests import DATA
from tests import test_luntu_runner
from tests.test_luntu_runner import FIRST, RESULT_ANSWER, FakeDocker, ResultDocker, following_job, make_runner, train_job

from loaf import lotse as host_lotse

LUNTU = DATA / "docker" / "luntu"
sys.path.insert(0, str(LUNTU))
from luntu import jobs, lotse, metrics, recipes, runmeta, template  # noqa: E402
from luntu.store import Store  # noqa: E402
from luntu.workers import result as result_probe  # noqa: E402

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
if HAS_AIOHTTP:
    from tests.test_luntu_runner import runner_module
MANIFEST = host_lotse.release_manifest()
RELEASE = host_lotse.pin()
SFT = {"tuner_type": "lora"}
FULL = {"tuner_type": "full"}
REFERENCE = "/datasets/accounts/dref0000000a/data.jsonl"


def release_config():
    return importlib.import_module(f"{host_lotse.release_package().__name__}.config")


def with_stage(manifest: dict, stage: str, *ids: str) -> dict:
    changed = copy.deepcopy(manifest)
    for module in changed["modules"]:
        if module["id"] in ids:
            module["stage"] = stage
    return changed


def lotse_job(modules, *, reference="dref0000000a", path=REFERENCE, **changes):
    block = {"modules": modules, "reference": reference, "reference_path": path, "reference_name": "general"}
    return train_job(lotse={k: v for k, v in block.items() if v is not None}, **changes)


# LTS-4: Luntu's check says what Lotse's own config.resolve says.
class BlockCheckTests(unittest.TestCase):
    CASES = [
        ({"input-projection": {}}, "sft", "lora"),
        ({"input-projection": {"energy": 2.0}}, "sft", "lora"),
        ({"input-projection": {"nonsense": 1}}, "pt", "full"),
        ({"input-projection": {}, "self-probe": {}}, "sft", "lora"),
        ({"component-lr": {}}, "sft", "full"),
        ({"fisher-pullback": {"form": "diagonal"}}, "sft", "lora"),
        ({"graft": {}}, "sft", "lora"),
        ({"head-epsilon": {}, "settle-stop": {}}, "rlhf", "qlora"),
        ({"step-search": {"bound": 0}}, "pt", "lora"),
    ]

    def test_the_problems_are_those_of_lotse_config_resolve(self):
        config = release_config()
        arguments = {"lora": SFT, "full": FULL, "qlora": {"quant_method": "bnb", "quant_bits": 4}}
        for modules, command, method in self.CASES:
            with self.subTest(modules=modules, command=command, method=method):
                try:
                    config.resolve({"modules": modules, "reference": {"dataset": "/x.jsonl"}}, command, method)
                    expected = []
                except config.ConfigError as error:
                    expected = error.problems
                found = lotse.problems({"modules": modules, "reference": "d1"}, command, arguments[method], MANIFEST)
                self.assertEqual([p.removeprefix("Lotse: ") for p in found], expected)

    def test_unknown_and_planned_modules_are_refused_like_lotse_does(self):
        planned = next(m for m in MANIFEST["modules"] if m["stage"] == "planned")
        found = lotse.problems({"modules": {"nope": {}, planned["id"]: {}}}, "sft", SFT, MANIFEST)
        self.assertEqual(found, ["Lotse: no module is called nope", f"Lotse: {planned['title']} is planned but not implemented yet"])

    def test_only_manifest_format_3_is_read(self):
        self.assertIsNone(lotse.manifest_problem(MANIFEST))
        self.assertIn("this Luntu reads format 3", lotse.manifest_problem({**MANIFEST, "format": 2}))

    def test_method_of_reads_the_arguments_like_lotse(self):
        self.assertEqual(lotse.method_of({}), "lora")
        self.assertEqual(lotse.method_of(FULL), "full")
        self.assertEqual(lotse.method_of({"quant_method": "bnb"}), "qlora")
        self.assertEqual(lotse.method_of({"quant_bits": 4}), "qlora")
        self.assertEqual(lotse.method_of({"quant_bits": 0}), "lora")

    def test_a_block_is_read_and_an_empty_one_is_plain_ms_swift(self):
        self.assertEqual(lotse.read_block(None), (None, []))
        self.assertEqual(lotse.read_block({"modules": {}, "reference": None}), (None, []))
        self.assertEqual(lotse.read_block({"modules": {"statistics": None}, "reference": "samples:alpaca-de.jsonl"}),
                         ({"modules": {"statistics": {}}, "reference": "samples:alpaca-de.jsonl"}, []))
        for bad in ([], {"modules": []}, {"modules": {"Bad Id": {}}}, {"modules": {"statistics": 3}}, {"extra": 1},
                    {"modules": {"statistics": {}}, "reference": 5}, {"modules": {"statistics": {"x": "a" * 30000}}}):
            self.assertTrue(lotse.read_block(bad)[1], bad)

    def test_the_reference_text_is_needed_present_and_not_one_of_the_steps_own(self):
        block = {"modules": {"input-projection": {}}, "reference": None}
        self.assertTrue(lotse.needs_reference(block, MANIFEST))
        self.assertEqual(lotse.reference_problems(block, MANIFEST, None, []),
                         ["The reference statistics need reference text: choose it under Lotse."])
        block["reference"] = "d1"
        self.assertIn("no longer here", lotse.reference_problems(block, MANIFEST, None, [])[0])
        dataset = {"id": "d1", "name": "general", "usable": True}
        self.assertEqual(lotse.reference_problems(block, MANIFEST, dataset, ["d2"]), [])
        self.assertEqual(lotse.reference_problems(block, MANIFEST, dataset, ["d1"]),
                         ["Lotse: general trains or validates this step, so it cannot be its reference text."])
        self.assertFalse(lotse.needs_reference({"modules": {"head-epsilon": {}}}, MANIFEST))

    def test_the_plan_text_comes_from_the_cost_hints_else_from_the_hooks(self):
        text = lotse.plan_text({"modules": {"input-projection": {}}}, MANIFEST)
        cost = next(m for m in MANIFEST["modules"] if m["id"] == "input-projection").get("cost")
        self.assertEqual(text, f"Lotse: {cost}." if cost else text)
        bare = copy.deepcopy(MANIFEST)
        for module in bare["modules"]:
            module.pop("cost", None)
        self.assertIn("works in every step", lotse.plan_text({"modules": {"head-epsilon": {}}}, bare))
        self.assertIsNone(lotse.plan_text(None, MANIFEST))

    def test_a_preset_files_block_carries_no_reference_and_only_offered_modules(self):
        block, problems = lotse.file_block({"modules": {"statistics": {}}}, "sft", MANIFEST)
        self.assertEqual((block, problems), ({"modules": {"statistics": {}}, "reference": None}, []))
        _, problems = lotse.file_block({"modules": {"statistics": {}}, "reference": "d1"}, "sft", MANIFEST)
        self.assertEqual(problems, ["sft: a preset file carries no reference text"])
        _, problems = lotse.file_block({"modules": {"mix-merge": {}, "nope": {}}}, "pt", MANIFEST)
        self.assertEqual(len(problems), 2)
        _, problems = lotse.file_block({"modules": {"statistics": {}}}, "sft", None)
        self.assertIn("manifest is not available", problems[0])

    def test_built_in_presets_with_lotse_are_listed_only_with_ready_modules(self):
        names = lambda manifest: {p["name"] for p in recipes.builtin_presets("sft", manifest)}  # noqa: E731
        self.assertNotIn("Protect knowledge", names(None))
        self.assertNotIn("Protect knowledge", names(MANIFEST))
        ready = with_stage(MANIFEST, "ready", "input-projection", "fisher-pullback", "statistics")
        self.assertIn("Protect knowledge", names(ready))
        self.assertTrue(recipes.is_builtin_preset("protect knowledge"))


# LTS-1, LTS-2, LTS-4: the runner's refusals.
class JobCheckTests(unittest.TestCase):
    def errors(self, job, **options):
        options = {"enabled": True, "swift_version": "4.6.2", **options}
        return lotse.job_errors(job, MANIFEST, **options)

    def test_a_valid_job_passes_and_a_plain_one_is_not_checked(self):
        self.assertEqual(self.errors(lotse_job({"input-projection": {}})), [])
        self.assertEqual(self.errors(train_job()), [])
        self.assertEqual(lotse.job_errors(train_job(), None, enabled=False, swift_version=None), [])

    def test_off_an_unreadable_manifest_and_another_ms_swift_refuse(self):
        self.assertEqual(self.errors(lotse_job({"statistics": {}}), enabled=False), [lotse.OFF_ERROR])
        self.assertIn("probe failed", lotse.job_errors(lotse_job({"statistics": {}}), None, enabled=True, swift_version=None,
                                                       manifest_error="probe failed")[0])
        self.assertIn("MS-SWIFT 4.6.2", self.errors(lotse_job({"statistics": {}}), swift_version="4.7.0")[0])

    def test_the_reference_path_must_be_a_dataset_and_not_the_jobs_own(self):
        self.assertIn("reference statistics need", self.errors(lotse_job({"statistics": {}}, reference=None, path=None))[0])
        self.assertIn("must lie below", self.errors(lotse_job({"statistics": {}}, path="/etc/passwd"))[0])
        own = train_job()["datasets"][0]
        self.assertIn("cannot be its reference text", self.errors(lotse_job({"statistics": {}}, path=own))[0])
        self.assertIn("no chosen module reads it", self.errors(lotse_job({"settle-stop": {}}))[0])
        self.assertIn("lotse has no field", self.errors(train_job(lotse={"modules": {"statistics": {}}, "x": 1}))[0])

    def test_the_module_problems_name_every_reason(self):
        # Two modules of one slot: the gradient slot with the planned dual-null made available.
        manifest = with_stage(MANIFEST, "experimental", "dual-null")
        errors = lotse.job_errors(lotse_job({"input-projection": {}, "dual-null": {}, "curvature-init": {}}, path=None,
                                            reference=None, arguments={"tuner_type": "full"}),
                                  manifest, enabled=True, swift_version="4.6.2")
        self.assertTrue(any("needs LoRA" in e for e in errors), errors)
        self.assertTrue(any("both take the slot gradient" in e for e in errors), errors)


class GeneratorStateTests(unittest.TestCase):
    def test_vllm_says_when_no_current_module_uses_it(self):
        manifest = copy.deepcopy(MANIFEST)
        for phase in manifest["phases"]:
            if phase["id"] == "generate":
                phase["modules"] = []
        facts = {"on": {"vllm"}, "gpu": True, "images": {}}
        entry = lotse.backends_of(manifest)["vllm"]
        self.assertTrue(lotse.backend_state("vllm", entry, manifest, facts)[1].endswith(" No current module uses it."))
        for phase in manifest["phases"]:
            if phase["id"] == "generate":
                phase["modules"] = ["a-generator"]
        self.assertFalse(lotse.backend_state("vllm", entry, manifest, facts)[1].endswith("uses it."))
        self.assertFalse(lotse.backend_state("trl", lotse.backends_of(manifest)["trl"], manifest, facts)[1].endswith("uses it."))


# LTS-2: what a worker gets.
class WorkerTests(unittest.TestCase):
    config = template.Config(namespace="loaf-lx", image="loaf/swift:lx", gpus="none", memory=1 << 30, cpus=1.0)
    batch = {"nproc": 1, "per_device_batch": 1, "grad_accum": 4, "gpus": []}

    def body(self, job):
        return template.train_body(self.config, {**job, "id": "r0123456789ab"}, self.batch, 1, [], "sha256:x")

    def test_a_job_with_modules_mounts_the_release_read_only_and_the_cache_writable(self):
        body = self.body(lotse_job({"statistics": {}}))
        mounts = {m["Target"]: m for m in body["HostConfig"]["Mounts"]}
        self.assertEqual((mounts["/opt/lotse"]["VolumeOptions"]["Subpath"], mounts["/opt/lotse"]["ReadOnly"]),
                         ("lotse", True))
        self.assertEqual((mounts["/lotse-cache"]["VolumeOptions"]["Subpath"], mounts["/lotse-cache"]["ReadOnly"]),
                         ("ui/lotse-cache/alice", False))
        self.assertEqual(mounts["/datasets/accounts/dref0000000a"]["ReadOnly"], True)
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual((env["PYTHONPATH"], env["LOTSE_PLUGINS"]), ("/opt/lotse/release", "/opt/lotse/plugins"))
        spec = json.loads(env["LOAF_LUNTU_JOB"])["lotse"]
        self.assertEqual(spec["config"], {"format": 1, "modules": {"statistics": {}},
                                          "reference": {"dataset": REFERENCE, "cache": "/lotse-cache"}})

    def test_a_plain_job_has_nothing_of_lotse(self):
        body = self.body(train_job())
        self.assertFalse([m for m in body["HostConfig"]["Mounts"] if "lotse" in m["Target"]])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertNotIn("PYTHONPATH", env)
        self.assertIsNone(json.loads(env["LOAF_LUNTU_JOB"])["lotse"])

    def test_the_worker_runs_lotse_around_the_same_ms_swift_arguments_and_records_it(self):
        spec = importlib.util.spec_from_file_location("lotse_train_worker", LUNTU / "luntu" / "workers" / "train.py")
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        job = {"command": "sft", "argv": ["--model", "/models/tiny"], "lotse": None}
        self.assertEqual(worker.command_line(job), ["swift", "sft", "--model", "/models/tiny"])
        folder = Path(tempfile.mkdtemp(prefix="lotse-worker-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "lotse").mkdir()
        (folder / "release.json").write_text(json.dumps(RELEASE))
        (folder / "ref.jsonl").write_text('{"text": "a"}\n')
        (folder / "lotse" / "plan.json").write_text(json.dumps({"plugins": {"my-loss": {"file": "/p/my_loss.py",
                                                                                         "sha256": "ab" * 32}},
                                                               "added": ["statistics"]}))
        job["lotse"] = {"config": {"format": 1, "modules": {"input-projection": {}}}, "modules": {"input-projection": {}},
                        "reference": "d1", "reference_path": str(folder / "ref.jsonl"), "reference_name": "general",
                        "config_path": str(folder / "config.json"), "release_file": str(folder / "release.json")}
        self.assertEqual(worker.command_line(job)[1:7], ["-m", "lotse", "train", "sft", "--config",
                                                         str(folder / "config.json")])
        self.assertEqual(worker.command_line(job)[7:], ["--", "--model", "/models/tiny"])
        worker.write_lotse_config(job)
        self.assertEqual(json.loads((folder / "config.json").read_text())["modules"], {"input-projection": {}})
        with mock.patch.object(worker, "OUT", str(folder)):
            record = worker.lotse_record(job)
        self.assertEqual((record["version"], record["sha256"]), (RELEASE["version"], RELEASE["sha256"]))
        self.assertEqual(record["reference"]["sha256"], worker.sha256(folder / "ref.jsonl"))
        self.assertEqual((record["plugins"], record["added"]), ({"my-loss": "ab" * 32}, ["statistics"]))


# LTS-8: what the log and the checkpoints tell.
class MetricTests(unittest.TestCase):
    def test_lotse_metrics_phases_and_statistics_come_from_the_log(self):
        line = "{'loss': '1.5', 'lotse_token_acc': '0.62', 'lotse_frozen_share': 0.25, 'global_step/max_steps': '2/8'}"
        metric = metrics.parse_metric(line)
        self.assertEqual((metric["lotse_token_acc"], metric["lotse_frozen_share"]), (0.62, 0.25))
        self.assertIsNone(metrics.lotse_phase(["starting"]))
        self.assertEqual(metrics.lotse_phase(["lotse statistics: group 1/2"]), metrics.LOTSE_STATISTICS_PHASE)
        self.assertEqual(metrics.lotse_phase(["lotse statistics: group 1/2", line]), "training")
        self.assertEqual(metrics.lotse_statistics("lotse statistics: cached /c/s.pt"), "cache")
        self.assertEqual(metrics.lotse_statistics("lotse statistics: group 1/2"), "measured")

    @unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to import the Luntu backend.")
    def test_a_checkpoint_that_lotse_changed_is_marked(self):
        from luntu import backend
        folder = Path(tempfile.mkdtemp(prefix="lotse-checkpoint-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.assertIsNone(backend.lotse_change(folder))
        (folder / "lotse.json").write_text(json.dumps({"format": 1, "changes": [{"module": "fisher-pullback"}]}))
        changed = backend.lotse_change(folder)
        self.assertEqual(changed["modules"], ["fisher-pullback"])
        self.assertIn("pull-back", changed["text"])

    def test_the_run_record_keeps_the_block_in_an_older_ledger(self):
        folder = Path(tempfile.mkdtemp(prefix="lotse-ledger-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        store = Store(str(folder / "luntu.db"))
        self.addCleanup(store.close)
        store.db.execute("CREATE TABLE run_meta (run TEXT PRIMARY KEY, account TEXT NOT NULL, notes TEXT NOT NULL "
                         "DEFAULT '', origin TEXT, after TEXT, result TEXT, request TEXT)")
        runmeta.put(store, "r1", "alice", lotse={"modules": {"statistics": {}}, "reference": "d1"})
        self.assertEqual(runmeta.get(store, "r1")["lotse"]["modules"], {"statistics": {}})
        self.assertIsNone(runmeta.get(store, "r2")["lotse"])


class LotseDocker(FakeDocker):
    """A Docker whose manifest probe prints the shipped release's manifest."""

    def __init__(self, *args, fail_probe=False, manifest=None, engine=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fail_probe, self.probes = fail_probe, 0
        self.manifest, self.engine = manifest or MANIFEST, engine

    def kind(self, body):
        return "lotse" if "from lotse import" in " ".join(body.get("Cmd") or []) else super().kind(body)

    async def wait(self, identifier):
        if self.kind(self.body(identifier)) == "lotse":
            self.probes += 1
            return 1 if self.fail_probe else 0
        return await super().wait(identifier)

    async def logs(self, identifier, tail=400):
        if self.kind(self.body(identifier)) == "lotse":
            return ("" if self.fail_probe else json.dumps({"manifest": self.manifest, "release": RELEASE,
                                                           "engine": self.engine}) + "\n"), \
                ("no lotse/ folder" if self.fail_probe else "")
        return await super().logs(identifier, tail)


# LTS-7, LTS-1: the runner reads the manifest in a probe and refuses what Lotse cannot run.
@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_manifest_probe_mounts_the_copy_read_only_and_is_cached(self):
        docker = LotseDocker()
        runner = make_runner(docker, lotse=True, lotse_digest="d1")
        answer = await runner.lotse_manifest()
        self.assertEqual((answer["release"]["sha256"], answer["manifest"]["lotse"]), (RELEASE["sha256"], RELEASE["version"]))
        await runner.lotse_manifest()
        self.assertEqual(docker.probes, 1)
        body = next(b for _, _, b in docker.created if docker.kind(b) == "lotse")
        self.assertEqual(body["HostConfig"]["NetworkMode"], "none")
        self.assertEqual([(m["VolumeOptions"]["Subpath"], m["ReadOnly"]) for m in body["HostConfig"]["Mounts"]],
                         [("lotse", True)])
        runner.config.lotse_digest = "d2"
        await runner.lotse_manifest()
        self.assertEqual(docker.probes, 2)

    async def test_a_failed_probe_is_reported_and_not_repeated_at_once(self):
        docker = LotseDocker(fail_probe=True)
        runner = make_runner(docker, lotse=True)
        for _ in range(2):
            with self.assertRaises(RuntimeError) as caught:
                await runner.lotse_manifest()
        self.assertIn("cannot be read", str(caught.exception))
        self.assertEqual(docker.probes, 1)

    async def test_submit_refuses_a_job_with_modules_while_lotse_is_off_and_runs_it_when_on(self):
        job = lotse_job({"statistics": {}})
        runner = make_runner(LotseDocker(), lotse=False)
        accepted, errors = await runner.submit(job)
        self.assertEqual((accepted, errors), (None, [lotse.OFF_ERROR]))
        runner = make_runner(LotseDocker(), lotse=True)
        accepted, errors = await runner.submit(job)
        self.assertEqual(errors, [])
        accepted, errors = await runner.submit(lotse_job({"nope": {}}, id="r0123456789ac"))
        self.assertIn("no module is called nope", errors[0])
        accepted, errors = await make_runner(LotseDocker(), lotse=False).submit(train_job(lotse={"modules": {}}))
        self.assertEqual(errors, [])


if HAS_AIOHTTP:
    from tests.test_luntu_backend import ApiTestCase, FakeRunner

    class LotseRunner(FakeRunner):
        def __init__(self):
            super().__init__()
            self.manifest = {**MANIFEST, "release": RELEASE}
            self.lotse_status = 200
            self.checked = None  # a manifest with the backends' states, as the runner's view checks a job

        async def call(self, method, path, body=None, timeout=None):
            if method == "GET" and path == "/lotse/manifest":
                self.calls.append((method, path))
                return (self.lotse_status, self.manifest if self.lotse_status == 200 else {"error": "probe failed"})
            if method == "POST" and path == "/jobs" and isinstance(body, dict) and body.get("lotse"):
                errors = lotse.job_errors(body, self.checked or MANIFEST, enabled=True, swift_version="4.6.2")
                if errors:
                    return 400, {"error": "; ".join(errors), "errors": errors}
            return await super().call(method, path, body, timeout)
else:  # pragma: no cover
    ApiTestCase = unittest.TestCase


# Rule 11: a checkpoint that Lotse changed after training is the step's result, before the best-evaluated one.
class ResultProbeTests(unittest.TestCase):
    def test_the_result_probe_names_the_newest_checkpoint_that_lotse_changed(self):
        folder = Path(tempfile.mkdtemp(prefix="lotse-result-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for step in (2, 4, 6):
            (folder / f"checkpoint-{step}").mkdir()
            (folder / f"checkpoint-{step}" / "trainer_state.json").write_text(
                json.dumps({"best_model_checkpoint": "/out/checkpoint-2", "best_metric": 1.25}))

        def answer():
            with mock.patch.object(result_probe, "RUN", str(folder)), \
                    mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
                result_probe.main()
            return json.loads(out.getvalue())
        self.assertEqual((answer()["lotse"], answer()["best"]), (None, "checkpoint-2"))
        (folder / "checkpoint-6" / "lotse.json").write_text(json.dumps({"format": 1, "changes": []}))
        self.assertIsNone(answer()["lotse"])  # a mark without a module changed nothing
        for step in (4, 2):
            (folder / f"checkpoint-{step}" / "lotse.json").write_text(
                json.dumps({"format": 1, "changes": [{"module": "graft"}]}))
        self.assertEqual((answer()["lotse"], answer()["best"], answer()["last"]),
                         ("checkpoint-4", "checkpoint-2", "checkpoint-6"))


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
class ChainedResultTests(unittest.IsolatedAsyncioTestCase):
    start = test_luntu_runner.WaitingStepTests.start
    stop_lanes = test_luntu_runner.WaitingStepTests.stop_lanes
    settled = test_luntu_runner.WaitingStepTests.settled
    until = test_luntu_runner.WaitingStepTests.until

    async def result_of(self, changed):
        runner = await self.start(ResultDocker(answer={**RESULT_ANSWER, "lotse": changed}))
        second, errors = await runner.submit(following_job())  # the first run ended earlier
        self.assertEqual(errors, [])
        await self.until(lambda: second.status != "waiting")
        await self.settled(second)
        self.assertEqual(second.status, "succeeded")
        return second.public()["result"]

    async def test_the_changed_checkpoint_is_the_result_before_the_best_one(self):
        # Its evaluation value is from before the change, so it carries none unless it is also the best one.
        self.assertEqual(await self.result_of("checkpoint-4"), {"run": FIRST, "checkpoint": "checkpoint-4", "rule": "last",
                                                                "step": 4, "metric": None, "value": None})
        self.assertEqual(self.docker.specs()[-1]["arguments"]["adapters"], ["/ckpt/checkpoint-4"])

    async def test_a_changed_best_checkpoint_keeps_the_rule_best(self):
        self.assertEqual((await self.result_of("checkpoint-2"))["rule"], "best")


# The API of the mock (web/mock/lotse.mjs) in Luntu's backend.
@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the Luntu API tests.")
class LotseApiTests(ApiTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.runner = self.luntu.runner = LotseRunner()
        self.luntu.settings.lotse = True

    async def step(self):
        project = await self.project()
        _, train = await self.upload(project, name="qa")
        _, general = await self.upload(project, name="general", raw='{"text": "Allgemeiner Text."}\n')
        return project, train["id"], general["id"]

    async def test_the_manifest_answers_with_the_switch_also_while_lotse_is_off(self):
        answer = await self.get("lotse/manifest")
        self.assertEqual((answer["enabled"], answer["lotse"]), (True, RELEASE["version"]))
        self.assertNotIn("release", answer)
        self.luntu.settings.lotse = False
        self.assertFalse((await self.get("lotse/manifest"))["enabled"])
        self.runner.lotse_status = 503
        await self.get("lotse/manifest", expect=503)

    async def test_a_plan_checks_the_block_and_names_the_extra_work(self):
        project, train, general = await self.step()
        block = {"modules": {"input-projection": {}}, "reference": general}
        plan = await self.post("runs/plan", self.plan_body(project, train, lotse=block), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertTrue(plan["lotse"]["text"].startswith("Lotse"))
        for wrong, reason in (({**block, "reference": None}, "The reference statistics need reference text"),
                              ({**block, "reference": train}, "trains or validates this step"),
                              ({"modules": {"mix-merge": {}}, "reference": None}, "is planned but not implemented yet")):
            plan = await self.post("runs/plan", self.plan_body(project, train, lotse=wrong), expect=200)
            self.assertTrue(any(reason in e for e in plan["errors"]), (wrong, plan["errors"]))
        empty = await self.post("runs/plan", self.plan_body(project, train, lotse={"modules": {}, "reference": None}))
        self.assertEqual((empty["errors"], empty.get("lotse")), ([], None))

    async def test_off_a_step_with_modules_is_refused_and_an_empty_block_is_not(self):
        project, train, general = await self.step()
        self.luntu.settings.lotse = False
        block = {"modules": {"statistics": {}}, "reference": general}
        plan = await self.post("runs/plan", self.plan_body(project, train, lotse=block), expect=200)
        self.assertEqual(plan["errors"], [lotse.OFF_ERROR])
        await self.api("POST", "runs", json_body=self.plan_body(project, train, lotse=block), expect=400)
        await self.post("runs", self.plan_body(project, train, lotse={"modules": {}}), expect=201)

    async def test_a_run_records_its_block_and_a_repeat_carries_it_or_is_refused_while_off(self):
        project, train, general = await self.step()
        block = {"modules": {"statistics": {}}, "reference": general}
        run = await self.post("runs", self.plan_body(project, train, lotse=block), expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["lotse"]["modules"], job["lotse"]["reference"], job["lotse"]["reference_name"]),
                         ({"statistics": {}}, general, "general"))
        self.assertTrue(job["lotse"]["reference_path"].endswith(f"/{general}/data.jsonl"))
        self.assertTrue((Path(self.luntu.settings.runs) / "lotse-cache" / "alice").is_dir())
        shown = (await self.get(f"runs/{run['id']}"))["lotse"]
        self.assertEqual((shown["modules"], shown["reference"], shown["version"], shown["reference_name"]),
                         ({"statistics": {}}, general, RELEASE["version"], "general"))
        self.finish_run(run)
        repeated = await self.post(f"runs/{run['id']}/repeat", {}, expect=201)
        self.assertEqual(self.runner.jobs[-1]["lotse"]["modules"], {"statistics": {}})
        self.assertEqual((await self.get(f"runs/{repeated['id']}"))["lotse"]["modules"], {"statistics": {}})
        self.luntu.settings.lotse = False
        answer = await self.api("POST", f"runs/{run['id']}/repeat", json_body={}, expect=409)
        self.assertEqual((await answer.json())["error"], lotse.OFF_ERROR)

    async def test_a_trl_step_is_planned_recorded_and_repeated_on_trl_and_its_speed_kept_apart(self):
        self.runner.manifest = {**ready(), "release": RELEASE}
        self.runner.checked = ready()
        project, train, _ = await self.step()
        block = {"modules": {}, "reference": None, "backend": "trl"}
        plan = await self.post("runs/plan", self.plan_body(project, train, lotse=block), expect=200)
        self.assertEqual(plan["errors"], [])
        run = await self.post("runs", self.plan_body(project, train, lotse=block), expect=201)
        self.assertEqual((self.runner.jobs[-1]["lotse"]["backend"], self.runner.jobs[-1]["lotse"]["modules"]), ("trl", {}))
        self.assertEqual((await self.get(f"runs/{run['id']}"))["lotse"]["backend"], "trl")
        folder = self.finish_run(run)
        with (folder / "train.log").open("a", encoding="utf-8") as stream:
            stream.write("{'loss': '1.0', 'global_step/max_steps': '4/8', 'train_speed(s/it)': '0.5'}\n")
        runmeta.put(self.luntu.store, run["id"], "alice", request={"tokens_per_step": 100.0})
        recipe = recipes.get("sft-lora")
        self.assertIsNotNone(self.luntu.measured_speed("alice", "/models/tiny", recipe, "trl"))
        self.assertIsNone(self.luntu.measured_speed("alice", "/models/tiny", recipe, "lotse"))
        self.assertIsNone(self.luntu.measured_speed("alice", "/models/tiny", recipe))  # MS-SWIFT
        await self.post(f"runs/{run['id']}/repeat", {}, expect=201)
        self.assertEqual(self.runner.jobs[-1]["lotse"]["backend"], "trl")
        # TRL's image is gone: the repeat is refused with its sentence, never started on MS-SWIFT.
        self.runner.checked = lotse.with_states(released(), {**FACTS, "images": {}})
        answer = await self.api("POST", f"runs/{run['id']}/repeat", json_body={}, expect=None)
        self.assertGreaterEqual(answer.status, 400)
        self.assertIn("The TRL image is not built yet.", (await answer.json())["error"])
        # A plan without the TRL switch names the state's sentence.
        self.runner.manifest = {**lotse.with_states(released(), {**FACTS, "on": set()}), "release": RELEASE}
        plan = await self.post("runs/plan", self.plan_body(project, train, lotse=block), expect=200)
        self.assertEqual(plan["errors"], ["TRL is off on this server; an administrator can switch it on under Research."])

    async def test_a_dora_start_checkpoint_is_refused_on_a_backend_that_continues_plain_lora_only(self):
        self.runner.manifest = {**ready(), "release": RELEASE}
        project, train, _ = await self.step()
        run = await self.post("runs", self.plan_body(project, train), expect=201)
        folder = self.finish_run(run)
        (folder / "checkpoint-4" / "adapter_config.json").write_text(json.dumps({"use_dora": True}))
        path = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4"
        engine = {"modules": {}, "reference": None, "backend": "lotse"}
        plan = await self.post("runs/plan", self.plan_body(project, train, model=path, lotse=engine), expect=200)
        self.assertIn("Lotse engine continues plain LoRA only; the start checkpoint uses DoRA.", plan["errors"])
        plain = await self.post("runs/plan", self.plan_body(project, train, model=path), expect=200)
        self.assertEqual(plain["errors"], [])

    async def test_a_preset_keeps_its_backend_through_the_file_and_an_unknown_one_is_refused(self):
        saved = await self.post("presets", {"command": "sft", "name": "on-trl", "overrides": {},
                                            "lotse": {"modules": {}, "reference": None, "backend": "trl"}}, expect=201)
        self.assertEqual(saved["lotse"]["backend"], "trl")
        document = await self.get("presets/file?name=on-trl")
        self.assertEqual(document["lotse"], {"sft": {"modules": {}, "backend": "trl"}})
        # TRL is planned in the shipped Lotse: the file is imported, and the step marks the backend with its sentence.
        imported = await self.post("presets/import", {"file": {**document, "name": "copy"}, "save": True}, expect=201)
        self.assertEqual(imported["presets"][0]["lotse"], {"modules": {}, "reference": None, "backend": "trl"})
        refused = {**document, "name": "other", "lotse": {"sft": {"modules": {}, "backend": "deepspeed"}}}
        answer = await self.api("POST", "presets/import", json_body={"file": refused}, expect=400)
        self.assertIn("has no training backend deepspeed", (await answer.json())["error"])

    async def test_presets_keep_store_and_export_their_block(self):
        block = {"modules": {"statistics": {}}, "reference": "samples:alpaca-de.jsonl"}
        saved = await self.post("presets", {"command": "sft", "name": "mine", "overrides": {}, "lotse": block}, expect=201)
        self.assertEqual(saved["lotse"], block)
        kept = await self.post("presets", {"command": "sft", "name": "mine", "overrides": {"max_length": 64}}, expect=201)
        self.assertEqual(kept["lotse"], block)
        emptied = await self.post("presets", {"command": "sft", "name": "mine", "overrides": {},
                                              "lotse": {"modules": {}, "reference": None}}, expect=201)
        self.assertEqual(emptied["lotse"]["modules"], {})
        await self.post("presets", {"command": "sft", "name": "mine", "overrides": {}, "lotse": block}, expect=201)
        document = await self.get("presets/file?name=mine")
        self.assertEqual(document["lotse"], {"sft": {"modules": {"statistics": {}}}})
        imported = await self.post("presets/import", {"file": {**document, "name": "copy"}, "save": True}, expect=201)
        self.assertEqual(imported["presets"][0]["lotse"], {"modules": {"statistics": {}}, "reference": None})
        refused = {**document, "name": "other", "lotse": {"sft": {"modules": {"statistics": {}}, "reference": "d1"}}}
        answer = await self.api("POST", "presets/import", json_body={"file": refused}, expect=400)
        self.assertIn("carries no reference text", (await answer.json())["error"])


# The training backend per step (lotse-in-luntu.md, "Choosing the training backend per step", U1). The fixture is the
# shipped manifest in which TRL and the engine are ready: as a later Lotse release that has them would list them.
ENGINE = {"lotse": MANIFEST["lotse"], "version": "0.1.0"}
FACTS = {"on": {"trl", "lotse"}, "gpu": True, "images": {"trl": True}, "engine": ENGINE, "engine_dir": "data/lotse-engine"}


def released(arguments="all") -> dict:
    """The shipped manifest with TRL and the engine no longer planned; `arguments` "all" until Lotse's L3 (TRL and the
    engine take what Luntu always sends)."""
    changed = copy.deepcopy(MANIFEST)
    changed["backends"]["trl"].update(stage="ready", available=True)
    changed["backends"]["lotse"].update(stage="experimental", available=True)
    if arguments == "all":
        changed["backends"]["trl"]["arguments"] = changed["backends"]["lotse"]["arguments"] = "all"
    return changed


def ready(**facts) -> dict:
    return lotse.with_states(released(), {**FACTS, **facts})


class BackendTests(unittest.TestCase):
    config = template.Config(namespace="loaf-lx", image="loaf/swift:lx", gpus="none", memory=1 << 30, cpus=1.0,
                             trl_image="loaf/trl:lx", lotse_backends=("trl", "lotse"))
    batch = {"nproc": 1, "per_device_batch": 1, "grad_accum": 4, "gpus": []}

    def body(self, job, image=None):
        return template.train_body(self.config, {**job, "id": "r0123456789ab"}, self.batch, 1, [], "sha256:x", image)

    def worker(self):
        spec = importlib.util.spec_from_file_location("lotse_train_worker", LUNTU / "luntu" / "workers" / "train.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_a_plain_trl_step_keeps_its_block_to_the_worker_command_and_the_trl_image(self):
        block, errors = lotse.read_block({"modules": {}, "reference": None, "backend": "trl"})
        self.assertEqual((block, errors), ({"modules": {}, "reference": None, "backend": "trl"}, []))
        self.assertTrue(lotse.needs_lotse(block))
        manifest = ready()
        self.assertEqual(lotse.backend_problems(block, "sft", SFT, manifest), [])
        job = train_job(lotse={**block, "backend": "trl"})
        self.assertEqual(lotse.job_errors(job, released(), enabled=True, swift_version="4.6.2", facts=FACTS), [])
        image = self.config.image_of(lotse.image_kind(block, manifest))
        body = self.body(job, image)
        self.assertEqual(body["Image"], "loaf/trl:lx")
        spec = json.loads(dict(item.split("=", 1) for item in body["Env"])["LOAF_LUNTU_JOB"])
        self.assertEqual(spec["lotse"]["backend"], "trl")
        line = self.worker().command_line({**spec, "argv": ["--model", "/models/tiny"]})
        self.assertEqual(line[1:9], ["-m", "lotse", "train", "sft", "--config", lotse.CONFIG_PATH, "--backend", "trl"])
        self.assertEqual(line[9:], ["--", "--model", "/models/tiny"])
        engine = self.body(train_job(lotse={"modules": {}, "reference": None, "backend": "lotse"}))
        self.assertEqual(engine["Image"], "loaf/swift:lx")
        self.assertIn("/opt/lotse/engine", dict(item.split("=", 1) for item in engine["Env"])["PYTHONPATH"])

    def test_a_plain_ms_swift_step_has_the_same_container_as_before(self):
        self.assertEqual(lotse.read_block({"modules": {}, "reference": None, "backend": "swift"}), (None, []))
        self.assertEqual(lotse.read_block({"modules": {}, "reference": None}), (None, []))
        body = self.body(train_job())
        self.assertEqual(body["Image"], "loaf/swift:lx")
        self.assertFalse([m for m in body["HostConfig"]["Mounts"] if "lotse" in m["Target"]])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual(sorted(env), ["HF_DATASETS_OFFLINE", "HF_HUB_OFFLINE", "HOME", "LOAF_LUNTU_JOB", "TRANSFORMERS_OFFLINE"])
        self.assertIsNone(json.loads(env["LOAF_LUNTU_JOB"])["lotse"])
        self.assertEqual(self.worker().command_line({"command": "sft", "argv": ["--model", "/m"], "lotse": None}),
                         ["swift", "sft", "--model", "/m"])
        with_modules = json.loads(dict(item.split("=", 1) for item in self.body(lotse_job({"statistics": {}}))["Env"])["LOAF_LUNTU_JOB"])
        self.assertNotIn("--backend", self.worker().command_line({**with_modules, "argv": []}))

    def test_each_of_the_six_checks_refuses_with_its_sentence(self):
        trl, engine = {"modules": {}, "reference": None, "backend": "trl"}, {"modules": {}, "reference": None, "backend": "lotse"}
        cases = [
            (trl, "sft", SFT, ready(images={"trl": False}), {}, "The TRL image is not built yet."),
            (engine, "sft", FULL, ready(), {}, "Lotse engine trains LoRA only."),
            (engine, "rlhf", SFT, ready(), {}, "Lotse engine does not run preference tuning."),
            (engine, "sft", SFT, ready(), {"model_type": "gemma3"}, "Lotse engine does not support gemma3 models."),
            (trl, "sft", {**SFT, "neftune_noise_alpha": 5}, lotse.with_states(released(arguments=None), FACTS), {},
             "TRL does not take neftune_noise_alpha (Advanced)."),
            (trl, "sft", {**SFT, "early_stop_interval": 2}, lotse.with_states(released(arguments=None), FACTS), {},
             "TRL does not take stopping early."),
            (engine, "sft", SFT, ready(), {"start_adapter": {"use_dora": True}},
             "Lotse engine continues plain LoRA only; the start checkpoint uses DoRA."),
            ({**engine, "modules": {"lean-loss": {}}}, "sft", SFT, ready(), {},
             "Lotse: Lean cross-entropy: not on Lotse engine: computes its loss through autograd."),
        ]
        for block, command, arguments, manifest, options, sentence in cases:
            with self.subTest(sentence):
                self.assertIn(sentence, lotse.backend_problems(block, command, arguments, manifest, **options))
        everything = lotse.backend_problems({**engine, "modules": {"lean-loss": {}}}, "sft", FULL, ready(engine=None),
                                            model_type="gemma3")
        self.assertEqual(len(everything), 4, everything)  # every problem is named at once
        self.assertIn("there is no training backend vllm", lotse.backend_problems({**trl, "backend": "vllm"}, "sft", SFT, ready())[0])

    def test_each_state_is_reported_in_the_order_of_the_table(self):
        states = lambda manifest, **facts: {n: e["state"] for n, e in lotse.with_states(manifest, {**FACTS, **facts})["backends"].items()}
        self.assertEqual(states(MANIFEST), {"swift": "ready", "trl": "planned", "lotse": "planned", "vllm": "planned"})
        self.assertEqual(states(released(), on=set())["trl"], "off")  # planned wins over off, off over the rest
        self.assertEqual(states(released(), gpu=False)["lotse"], "host")
        self.assertEqual(states(released(), images={})["trl"], "missing")
        self.assertEqual(states(released(), engine=None)["lotse"], "missing")
        self.assertEqual(states(released(), engine={"lotse": "0.3.0", "version": "0.1.0"})["lotse"], "mismatch")
        self.assertEqual(states(released()), {"swift": "ready", "trl": "ready", "lotse": "ready", "vllm": "planned"})
        shown = lotse.with_states(released(), {**FACTS, "engine": {"lotse": "0.3.0"}})["backends"]
        self.assertEqual(shown["lotse"]["reason"], f"The engine build belongs to Lotse 0.3.0; this server has {MANIFEST['lotse']}.")
        self.assertEqual(shown["trl"]["reason"], "Ready: TRL 1.21.0")
        # TRL importable in loaf/swift (the old 0.29.1) does not make TRL ready: only its own image counts.
        self.assertEqual(states(released(), images={"swift": True})["trl"], "missing")

    def test_a_run_records_its_backend_and_its_speed_is_kept_apart(self):
        worker = self.worker()
        folder = Path(tempfile.mkdtemp(prefix="lotse-backend-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "release.json").write_text(json.dumps(RELEASE))
        (folder / "engine.json").write_text(json.dumps(ENGINE))
        spec = lotse.worker_spec(train_job(lotse={"modules": {}, "reference": None, "backend": "lotse"}))
        spec.update(release_file=str(folder / "release.json"), engine_file=str(folder / "engine.json"))
        with mock.patch.object(worker, "OUT", str(folder)):
            record = worker.lotse_record({"lotse": spec})
        self.assertEqual((record["backend"], record["engine_sha256"]), ("lotse", worker.sha256(folder / "engine.json")))
        self.assertEqual(lotse.backend_of({"modules": {"statistics": {}}, "reference": None}), "swift")  # the default
        self.assertEqual(lotse.backend_of(None), "swift")


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
class BackendRunnerTests(unittest.IsolatedAsyncioTestCase):
    def runner(self, **config):
        docker = LotseDocker(manifest=released(), engine=ENGINE)
        settings = {"lotse": True, "lotse_backends": ("trl", "lotse"), "trl_image": "loaf/trl:rx", **config}
        return docker, make_runner(docker, **settings)

    async def test_the_runner_refuses_at_submission_and_again_when_the_step_begins(self):
        docker, runner = self.runner(trl_image="")
        accepted, errors = await runner.submit(train_job(lotse={"modules": {}, "reference": None, "backend": "trl"}))
        self.assertEqual((accepted, errors), (None, ["The TRL image is not built yet."]))
        docker, runner = self.runner()
        job, errors = await runner.submit(train_job(id="r0123456789ad", lotse={"modules": {}, "reference": None, "backend": "trl"}))
        self.assertEqual(errors, [])
        # The administrator switches TRL off while the step waits: it fails with the sentence, nothing trains.
        runner.config.lotse_backends = ()
        waiting = runner_module.Job(train_job(id="r0123456789ae", lotse={"modules": {}, "reference": None, "backend": "trl"}))
        await runner.run_train(waiting)
        self.assertEqual(waiting.status, "failed")
        self.assertIn("TRL is off on this server", waiting.error)
        self.assertFalse([b for _, _, b in docker.created if docker.kind(b) == "train" and "r0123456789ae" in json.dumps(b)])

    async def test_a_ready_trl_step_trains_in_the_trl_image(self):
        docker, runner = self.runner()
        job = runner_module.Job(train_job(id="r0123456789af", lotse={"modules": {}, "reference": None, "backend": "trl"}))
        await runner.run_train(job)
        bodies = [b for _, _, b in docker.created if docker.kind(b) == "train"]
        self.assertTrue(bodies and all(b["Image"] == "loaf/trl:rx" for b in bodies), [b.get("Image") for b in bodies])
        view = (await runner.lotse_view())["manifest"]["backends"]
        self.assertEqual((view["trl"]["state"], view["lotse"]["state"]), ("ready", "host"))  # no GPU in this runner


if __name__ == "__main__":
    unittest.main()

    async def test_the_checkpoint_that_lotse_changed_is_the_release_default(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.finish_run(run)
        for step in (2, 4):
            state = json.loads((folder / f"checkpoint-{step}" / "trainer_state.json").read_text())
            state.update(best_model_checkpoint="/out/checkpoint-2", best_metric=1.25)
            (folder / f"checkpoint-{step}" / "trainer_state.json").write_text(json.dumps(state))
        self.assertEqual((await self.get(f"runs/{run['id']}/export"))["checkpoint"].rsplit("/", 1)[-1], "checkpoint-2")
        (folder / "checkpoint-4" / "lotse.json").write_text(
            json.dumps({"format": 1, "changes": [{"module": "fisher-pullback"}]}))
        answer = await self.get(f"runs/{run['id']}/export")
        self.assertEqual((answer["checkpoint"].rsplit("/", 1)[-1], answer["rule"]), ("checkpoint-4", "last"))
        detail = await self.get(f"runs/{run['id']}")
        marked = {c["step"]: (c["best"], (c.get("lotse") or {}).get("modules")) for c in detail["checkpoints"]}
        self.assertEqual(marked, {2: (True, None), 4: (False, ["fisher-pullback"])})
        self.assertIn("before the change", detail["checkpoints"][1]["lotse"]["text"])
