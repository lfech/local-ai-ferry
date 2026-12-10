# tests/test_training.py - MS-SWIFT worker commands: settings, container commands, records and the backup type.
"""Exercise research training without Docker: every container call goes through a recording fake."""

from contextlib import redirect_stderr, redirect_stdout
import dataclasses
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
from unittest.mock import patch

from loaf import cli, config, insight, training, transfer
from tests import DATA, StockDefaultsTestCase

ANSWERS = [{"messages": [{"role": "user", "content": "Hi"}], "answer": "Hello"},
           {"messages": [{"role": "user", "content": "Bye"}], "answer": "Goodbye"}]


# A fake docker: it records every command, and answers `test -e` by a set of existing paths.
class FakeDocker:
    def __init__(self, existing=(), failing=()):
        self.calls, self.existing, self.failing, self.files = [], set(existing), set(failing), {}
        self.replies = {}

    def __call__(self, command, **options):
        self.calls.append(list(command))
        text = " ".join(map(str, command))
        code = 0
        stdout = b""
        if command[:3] == ["docker", "image", "inspect"] and "image" in self.failing:
            code = 1
        elif command[:3] == ["docker", "volume", "inspect"] and any(name in text for name in self.failing):
            code = 1
        elif "--entrypoint" in command and command[command.index("--entrypoint") + 1] == "test":
            code = 0 if command[-1] in self.existing else 1
        elif len(command) > 5 and command[-5] == "-c" and "manifests*" in command[-4]:
            code = 0 if f"{command[-2]}:{command[-1]}" in self.existing else 1
        elif "--entrypoint" in command and command[command.index("--entrypoint") + 1] == "cat" \
                and options.get("stdout") is subprocess.PIPE:
            stdout = self.files.get(command[-1], b"")
        elif any(name in text for name in self.failing):
            code = 3
        for key, reply in self.replies.items():
            if key in text:
                stdout = reply
        if "input" in options:
            self.files[command[-1]] = options["input"]
        return subprocess.CompletedProcess(command, code, stdout=stdout)

    # The commands that ran a worker script.
    def scripts(self):
        return [call for call in self.calls if any(str(part).startswith(training.SCRIPTS) for part in call)]


class SettingsTests(StockDefaultsTestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "config.ini").write_text(text)
            return config.load(Path(folder))

    # The worker and its UI are off by default; the settings validate.
    def test_defaults_and_validation(self):
        settings = self.load("")
        self.assertEqual((settings.research_training_enabled, settings.research_ui_enabled, settings.research_ui_port,
                          settings.swift_image), (False, "false", 7861, "loaf-swift-cuda"))
        self.assertFalse(training.enabled(settings))
        self.assertEqual(training.backup_types(settings), ())
        custom = self.load("[images]\nswift_image = loaf-swift-cpu\n[research.training]\nenabled = true\n"
                           "[research.ui]\nenabled = manual\nport = 7900\n")
        self.assertEqual((custom.research_ui_enabled, custom.research_ui_port), ("manual", 7900))
        variables = custom.compose_variables()
        self.assertEqual((variables["LOAF_INI_SWIFT_IMAGE"], variables["LOAF_RESEARCH_UI_PORT"]),
                         ("loaf-swift-cpu", "7900"))
        self.assertEqual(training.backup_types(custom), ("research-training",))
        self.assertFalse(training.uses_gpu(custom))
        for text in ("[research.ui]\nenabled = sometimes", "[research.ui]\nport = 70000",
                     "[research.training]\nenabled = maybe", "[images]\nswift_image = two words",
                     "[research.ui]\nbind_address = 0.0.0.0"):
            with self.subTest(text=text), self.assertRaises(config.ConfigError):
                self.load(text + "\n")

    # The image is built and backed up with training, or with the web UI, and not otherwise.
    def test_the_worker_image_follows_training_and_the_ui(self):
        off = self.load("")
        self.assertNotIn(training.IMAGE + ":latest", insight.images(off, "loaf"))
        self.assertNotIn(training.UI_SERVICE, insight.builders(off))
        self.assertFalse(insight.active(off))
        trained = dataclasses.replace(off, research_training_enabled=True)
        self.assertIn("loaf/swift:v2", insight.images(trained, "loaf-v2"))
        self.assertEqual(insight.builders(trained), (training.UI_SERVICE,))
        self.assertTrue(insight.active(trained))
        # The UI alone needs the image too, and is a research service in manual mode.
        ui = dataclasses.replace(off, research_ui_enabled="manual")
        self.assertIn("loaf/swift:latest", insight.images(ui, "loaf"))
        self.assertEqual(insight.services(ui, "manual", profile="research"), (training.UI_SERVICE,))
        self.assertEqual(insight.services(ui, "manual", profile="insight"), ())
        self.assertEqual(insight.ready_entries(ui, "manual", profile="research"),
                         [("MS-SWIFT web UI", "http://localhost:7861")])

    # The controller moved to the research profile; OpenLIT and the collector stay in the insight profile.
    def test_profiles_hold_their_services(self):
        self.assertEqual(insight.PROFILE_SERVICES["research"], ("research-controller", "research-ui"))
        self.assertEqual(insight.PROFILE_SERVICES["insight"],
                         ("insight-openlit-clickhouse", "insight-openlit", "insight-telemetry"))
        compose = (DATA / "compose.yml").read_text()
        controller = compose.split("  research-controller:\n")[1].split("\n  # ")[0]
        self.assertIn("profiles: [research]", controller)
        ui = compose.split("  research-ui:\n")[1].split("\n# Secret files")[0]
        for expected in ("profiles: [research]", "host_ip: 127.0.0.1", "read_only: true", "user: \"1000:1000\"",
                         "swift, web-ui", "target: ${LOAF_INI_SWIFT_IMAGE:-loaf-swift-cuda}",
                         "research-models\n        target: /models\n        read_only: true"):
            self.assertIn(expected, ui)
        self.assertNotIn("ollama", ui)


class NameTests(unittest.TestCase):
    def test_names_are_checked(self):
        self.assertEqual(training.chat_name("tuned"), "tuned:latest")
        self.assertEqual(training.chat_name("tuned:v2"), "tuned:v2")
        self.assertEqual(training.chat_name("Tuned"), "tuned:latest")
        for bad in ("a b", "../x", "", "x:", "-x"):
            with self.subTest(bad=bad), self.assertRaises(training.TrainingError):
                training.chat_name(bad)
        for bad in ("../x", "a/b", ".h", "", "a b"):
            with self.subTest(bad=bad), self.assertRaises(training.TrainingError):
                training.checked_name(bad, "run name")
        self.assertRegex(training.run_name("train"), r"^train-\d{8}-\d{6}$")

    def test_datasets_come_from_the_settings_layers(self):
        with tempfile.TemporaryDirectory() as folder:
            low, high = Path(folder, "low"), Path(folder, "high")
            for layer, name in ((low, "a.jsonl"), (low, "b.jsonl"), (high, "b.jsonl")):
                (layer / "research/datasets").mkdir(parents=True, exist_ok=True)
                (layer / "research/datasets" / name).write_text("{}\n")
            self.assertEqual(training.dataset_file([low, high], "b"), high / "research/datasets/b.jsonl")
            self.assertEqual(training.dataset_file([low, high], "a.jsonl"), low / "research/datasets/a.jsonl")
            for bad in ("missing", "../a", "sub/a"):
                with self.subTest(bad=bad), self.assertRaisesRegex(training.TrainingError, "No settings layer"):
                    training.dataset_file([low, high], bad)


class WorkerTests(StockDefaultsTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "research/datasets").mkdir(parents=True)
        (self.root / "research/datasets/data.jsonl").write_text('{"messages": []}\n')
        self.layers = [self.root]
        self.cuda = config.Settings(research_training_enabled=True)
        self.cpu = dataclasses.replace(self.cuda, swift_image="loaf-swift-cpu")
        self.docker = FakeDocker(existing={"/models/tiny/loaf-model.json"})
        patcher = patch("loaf.training.subprocess.run", self.docker)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Creating the training volume goes through the transfer module's own subprocess calls.
        transfer_patch = patch("loaf.transfer.subprocess.run", self.docker)
        transfer_patch.start()
        self.addCleanup(transfer_patch.stop)
        transfer_check = patch("loaf.transfer.subprocess.check_output", lambda *a, **k: b"")
        transfer_check.start()
        self.addCleanup(transfer_check.stop)

    # The container has no network, no capabilities and only the two volumes and the dataset file.
    def test_the_worker_command_is_isolated(self):
        command = training.worker_command("loaf-v2", self.cuda, "train.py", ["tiny", "data.jsonl", "r1"],
                                          dataset=self.root / "research/datasets/data.jsonl")
        text = " ".join(map(str, command))
        for expected in ("--network none", "--user 1000:1000", "--read-only", "--cap-drop ALL", "--pull never",
                         "--gpus all --shm-size 2g", "loaf-v2-research-models:/models:ro", "loaf-v2-research-training:/runs",
                         f"{self.root}/research/datasets/data.jsonl:/datasets/data.jsonl:ro",
                         "loaf/swift:v2 /opt/loaf-swift/train.py tiny data.jsonl r1"):
            self.assertIn(expected, text)
        cpu = " ".join(map(str, training.worker_command("loaf-v2", self.cpu, "evaluate.py", ["a"])))
        self.assertNotIn("--gpus", cpu)
        self.assertNotIn("--ipc", cpu)
        self.assertNotIn("/datasets", cpu)

    # Training checks the image, volumes, model and name before it starts, then runs the script with its options.
    def test_train_runs_the_script_after_the_checks(self):
        name = training.train(self.root, "loaf-v2", self.cpu, self.layers, "tiny", "data", "run1",
                              {"epochs": 2, "learning_rate": 0.001, "rank": 4, "max_steps": 5, "seed": 7,
                               "template": "qwen"}, dry_run=False)
        self.assertEqual(name, "run1")
        script, = self.docker.scripts()
        self.assertEqual(script[script.index("loaf/swift:v2") + 1:],
                         ["/opt/loaf-swift/train.py", "tiny", "data.jsonl", "run1", "--epochs", "2",
                          "--learning-rate", "0.001", "--rank", "4", "--max-steps", "5", "--seed", "7",
                          "--template", "qwen"])
        # The volume is made writable for the worker's user before the worker runs.
        chown = next(call for call in self.docker.calls if "chown 1000:1000 /runs /runs/ui" in " ".join(call))
        self.assertIn("mkdir -p /runs/ui", " ".join(chown))
        self.assertLess(self.docker.calls.index(chown), self.docker.calls.index(script))

    # A generated name is timestamped.
    def test_a_missing_name_is_generated(self):
        name = training.train(self.root, "loaf", self.cpu, self.layers, "tiny", "data", None, {}, dry_run=False)
        self.assertRegex(name, r"^train-\d{8}-\d{6}$")

    # Refusals leave no worker running and nothing written.
    def test_refusals_never_start_a_worker(self):
        cases = (
            ("disabled", dataclasses.replace(self.cuda, research_training_enabled=False), {}, "tiny", "data", "off"),
            ("missing image", self.cuda, {"failing": {"image"}}, "tiny", "data", "worker image"),
            ("missing models volume", self.cuda, {"failing": {"research-models"}}, "tiny", "data", "research-models is missing"),
            ("unknown model", self.cuda, {}, "other", "data", "not a research model"),
            ("unsafe model", self.cuda, {}, "../x", "data", "not a valid research model name"),
            ("unknown dataset", self.cuda, {}, "tiny", "nothing", "No settings layer"),
            ("existing output", self.cuda, {"existing": {"/models/tiny/loaf-model.json", "/runs/run1"}}, "tiny",
             "data", "already exists"),
        )
        for label, settings, docker, model, dataset, message in cases:
            with self.subTest(label=label):
                self.docker.calls.clear()
                self.docker.failing = docker.get("failing", set())
                self.docker.existing = docker.get("existing", {"/models/tiny/loaf-model.json"})
                with self.assertRaisesRegex(training.TrainingError, message):
                    training.train(self.root, "loaf", settings, self.layers, model, dataset, "run1", {}, dry_run=False)
                self.assertEqual(self.docker.scripts(), [])
        self.docker.failing = set()

    # A worker that exits with an error is reported with the script's name.
    def test_a_failing_worker_is_reported(self):
        self.docker.failing = {"train.py"}
        with self.assertRaisesRegex(training.TrainingError, "Training failed with exit status 3"):
            training.train(self.root, "loaf", self.cpu, self.layers, "tiny", "data", "run1", {}, dry_run=False)

    # A dry run prints the command and touches nothing.
    def test_dry_runs_start_no_docker(self):
        with redirect_stdout(io.StringIO()) as output:
            training.train(self.root, "loaf", self.cuda, self.layers, "tiny", "data", "run1", {}, dry_run=True)
            training.evaluate(self.root, "loaf", self.cuda, self.layers, "tiny", "data", "ev1", {"adapter": "run1"},
                              dry_run=True)
            training.export_gguf(self.root, "loaf", self.cuda, "run1", "ex1", {"quantization": "Q4_K_M"}, "t:latest",
                                 dry_run=True)
        self.assertEqual(self.docker.calls, [])
        text = output.getvalue()
        self.assertIn("/opt/loaf-swift/train.py tiny data.jsonl run1", text)
        self.assertIn("/opt/loaf-swift/evaluate.py tiny data.jsonl ev1 --run run1", text)
        self.assertIn("export.py MODEL run1 ex1 --quantization Q4_K_M", text)

    # The export reads the model from the run's manifest and refuses an existing chat model or name.
    def test_export_uses_the_runs_base_model_and_never_replaces_a_chat_model(self):
        manifest = json.dumps({"base": {"name": "tiny"}}).encode()
        self.docker.files["/runs/run1/adapter-manifest.json"] = manifest
        name, _ = training.export_gguf(self.root, "loaf", self.cuda, "run1", "ex1", {}, "tuned:latest", dry_run=False)
        script, = self.docker.scripts()
        self.assertEqual(script[script.index("loaf/swift:latest") + 1:],
                         ["/opt/loaf-swift/export.py", "tiny", "run1", "ex1", "--quantization", "Q8_0"])
        self.docker.calls.clear()
        self.docker.existing = {"tuned:latest"}
        with self.assertRaisesRegex(training.TrainingError, "Ollama already has tuned:latest"):
            training.export_gguf(self.root, "loaf", self.cuda, "run1", "ex2", {}, "tuned:latest", dry_run=False)
        self.assertEqual(self.docker.scripts(), [])
        self.docker.existing = {"/runs/ex1"}
        with self.assertRaisesRegex(training.TrainingError, "already exists"):
            training.export_gguf(self.root, "loaf", self.cuda, "run1", "ex1", {}, "other:latest", dry_run=False)
        self.assertEqual(self.docker.scripts(), [])
        self.docker.existing = set()
        self.docker.files["/runs/bad/adapter-manifest.json"] = b"not json"
        with self.assertRaisesRegex(training.TrainingError, "not a training run"):
            training.export_gguf(self.root, "loaf", self.cuda, "bad", "ex3", {}, "other:latest", dry_run=False)

    # Put an evaluation with its manifest into the fake volume.
    def evaluated(self, name):
        data = "".join(json.dumps(row) + "\n" for row in ANSWERS).encode()
        self.docker.files[f"/runs/{name}/answers.jsonl"] = data
        self.docker.files[f"/runs/{name}/evaluation-manifest.json"] = json.dumps(
            {"answers_sha256": hashlib.sha256(data).hexdigest()}).encode()

    # The comparison counts exact matches per prompt and writes both records next to the evaluation.
    def test_compare_records_the_answers_side_by_side(self):
        self.docker.existing = {"tuned:latest"}
        self.evaluated("ev1")
        self.docker.replies["compare-chat.py"] = json.dumps({"blob": "f" * 64, "answers": ["Hello ", "Bye"]}).encode()
        record = training.compare(self.root, "loaf", self.cuda, "ev1", "tuned", dry_run=False)
        self.assertEqual((record["prompts"], record["exact_matches"], record["differences"]), (2, 1, 1))
        self.assertEqual([row["match"] for row in record["rows"]], [True, False])
        written = json.loads(self.docker.files["/runs/ev1/comparison-tuned@latest.json"])
        self.assertEqual((written["chat"], written["chat_blob_sha256"]), ("tuned:latest", "f" * 64))
        self.assertIn(b'"answer": "Bye"', self.docker.files["/runs/ev1/ollama-answers-tuned@latest.jsonl"])
        # A second comparison with the same chat model never replaces the first; another chat model gets its own pair.
        self.docker.existing |= {"/runs/ev1/comparison-tuned@latest.json"}
        with self.assertRaisesRegex(training.TrainingError, "never replaced"):
            training.compare(self.root, "loaf", self.cuda, "ev1", "tuned", dry_run=False)
        # Answers that differ from their manifest are refused.
        self.docker.files["/runs/ev1/answers.jsonl"] += b" "
        self.docker.existing = {"other:latest"}
        with self.assertRaisesRegex(training.TrainingError, "differs from its evaluation-manifest"):
            training.compare(self.root, "loaf", self.cuda, "ev1", "other", dry_run=False)
        # The Ollama container has no network and mounts the Ollama volume, which Ollama needs writable.
        call = next(call for call in self.docker.calls if "compare-chat.py" in " ".join(call))
        text = " ".join(call)
        for expected in ("--network none", "loaf-ollama:/ollama ", "/compare/prompts.jsonl"):
            self.assertIn(expected, text)

    # Without the chat model or with a short reply nothing is written.
    def test_compare_refuses_a_missing_model_or_a_short_reply(self):
        with self.assertRaisesRegex(training.TrainingError, "no model tuned:latest"):
            training.compare(self.root, "loaf", self.cuda, "ev1", "tuned", dry_run=False)
        self.docker.existing = {"tuned:latest"}
        self.evaluated("ev1")
        self.docker.replies["compare-chat.py"] = json.dumps({"blob": "f" * 64, "answers": ["only one"]}).encode()
        with self.assertRaisesRegex(training.TrainingError, "answered 1 of 2"):
            training.compare(self.root, "loaf", self.cuda, "ev1", "tuned", dry_run=False)
        self.assertNotIn("/runs/ev1/comparison-tuned@latest.json", self.docker.files)


class VolumeCheckTests(unittest.TestCase):
    # A Docker failure, such as a missing helper image, is reported instead of read as a missing file.
    def test_docker_failure_is_not_a_missing_file(self):
        failed = subprocess.CompletedProcess([], 125, stderr="Unable to find image 'loaf/ollama-offline:x'\n")
        with mock.patch.object(training.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(training.TrainingError, "Unable to find image"):
                training.volume_has(Path("."), "loaf", "loaf-research-models", "/models", "/models/tiny/loaf-model.json")
        for code, expected in ((0, True), (1, False)):
            with mock.patch.object(training.subprocess, "run", return_value=subprocess.CompletedProcess([], code)):
                self.assertIs(training.volume_has(Path("."), "loaf", "v", "/m", "/m/x"), expected)


class RecordTests(unittest.TestCase):
    # An export is releasable when Ollama serves its GGUF now and an evaluation of the same adapter was compared.
    def test_releasable_needs_a_matching_comparison(self):
        sha, adapter, answers = "a" * 64, "c" * 64, "d" * 64
        export = {"name": "ex", "kind": "export",
                  "export-manifest.json": {"adapter": {"run": "r", "manifest_sha256": adapter},
                                           "gguf": {"sha256": sha}},
                  "chat-import.json": {"chat": "t:latest", "gguf_sha256": sha}}
        record = {"chat": "t:latest", "chat_blob_sha256": sha, "answers_sha256": answers, "exact_matches": 1,
                  "prompts": 2}
        evaluation = {"name": "ev", "kind": "evaluate",
                      "evaluation-manifest.json": {"base": "tiny", "run": "r", "answers_sha256": answers,
                                                   "adapter_manifest_sha256": adapter},
                      "comparisons": [record]}
        live = {"t:latest": sha}
        self.assertTrue(training.releasable(export, [export, evaluation], live))
        self.assertFalse(training.releasable(export, [export], live))
        # Ollama serves other content now, the chat name is gone, or the comparison was of another GGUF.
        self.assertFalse(training.releasable(export, [export, evaluation], {"t:latest": "b" * 64}))
        self.assertFalse(training.releasable(export, [export, evaluation], {}))
        other = {**evaluation, "comparisons": [{**record, "chat_blob_sha256": "b" * 64}]}
        self.assertFalse(training.releasable(export, [export, other], live))
        # An evaluation of another adapter, of the base model, or with changed answers does not count.
        for manifest in ({"adapter_manifest_sha256": "e" * 64}, {"adapter_manifest_sha256": None, "run": None},
                         {"answers_sha256": "f" * 64}):
            changed = {**evaluation, "evaluation-manifest.json": {**evaluation["evaluation-manifest.json"], **manifest}}
            self.assertFalse(training.releasable(export, [export, changed], live), manifest)
        self.assertFalse(training.releasable({k: v for k, v in export.items() if k != "chat-import.json"},
                                             [export, evaluation], live))
        export["releasable"] = True
        lines = training.describe_outputs([export, evaluation])
        self.assertIn("releasable", lines[0])
        self.assertIn("t:latest: 1/2 exact", lines[1])

    # The web UI's folder is reserved: no run may take its name, and the listing skips it.
    def test_the_ui_folder_is_reserved(self):
        with self.assertRaises(training.TrainingError):
            training.checked_name("ui", "run name")
        self.assertIn('folder.name == "ui"', training.LIST_SCRIPT)


class CommandLineTests(StockDefaultsTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config/research/datasets").mkdir(parents=True)
        (self.project / "config/research/datasets/data.jsonl").write_text('{"messages": []}\n')
        self.write("[research.training]\nenabled = true\n[images]\nswift_image = loaf-swift-cpu\n")

    def write(self, text):
        (self.project / "config/config.ini").write_text(text)

    def invoke(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = cli.main(["--project-dir", str(self.project), "--namespace", "v2", *arguments])
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), errors.getvalue()

    # Operands and options are checked before any Docker call.
    def test_arguments_are_checked_before_docker(self):
        for arguments, message in (
            (("research", "train", "tiny"), "research train takes MODEL DATASET"),
            (("research", "compare", "ev"), "research compare takes EVAL_RUN CHAT"),
            (("research", "outputs"), "invalid research command"),
            (("research", "export-model", "run1"), "invalid research command"),
            (("research", "export", "run1"), "requires --as"),
            (("research", "train", "tiny", "data", "--as", "x"), "--as is not supported by research train"),
            (("research", "evaluate", "tiny", "data", "--epochs", "2"), "--epochs is not supported"),
            (("research", "list", "--rank", "2"), "--rank is not supported by research list"),
            (("research", "export", "r", "--as", "x", "--quantization", "Q3"), "invalid choice"),
            (("research", "list", "--output", "x"), "only supported by research archive"),
        ):
            with self.subTest(arguments=arguments), patch("loaf.training.subprocess.run") as run:
                code, _, errors = self.invoke(*arguments)
                self.assertEqual(code, 2)
                self.assertIn(message, errors)
                run.assert_not_called()

    # The dry runs print the worker commands and need neither Docker nor the research controller.
    def test_dry_runs_print_the_commands(self):
        with patch("loaf.training.subprocess.run") as run:
            code, output, _ = self.invoke("research", "train", "tiny", "data", "--name", "r1", "--epochs", "3",
                                          "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("/opt/loaf-swift/train.py tiny data.jsonl r1 --epochs 3", output)
            self.assertNotIn("--gpus", output)
            code, output, _ = self.invoke("research", "export", "r1", "--as", "Tuned", "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("export.py MODEL r1", output)
            self.assertIn("import it as tuned:latest; serving stops during the import and the profile that ran restarts", output)
            code, output, _ = self.invoke("research", "compare", "ev1", "tuned", "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("compare-chat.py tuned:latest /compare/prompts.jsonl", output)
            code, _, errors = self.invoke("research", "train", "tiny", "nothing", "--dry-run")
            self.assertEqual(code, 1)
            self.assertIn("No settings layer has research/datasets/nothing.jsonl", errors)
            self.write("[research.training]\nenabled = true\n")
            self.assertEqual(self.invoke("research", "train", "tiny", "data", "--dry-run")[0], 0)
            self.assertIn("--gpus all", self.invoke("research", "train", "tiny", "data", "--dry-run")[1])
        run.assert_not_called()

    # Training that is off names the setting, before any Docker call.
    def test_training_that_is_off_names_the_setting(self):
        self.write("")
        with patch("loaf.training.subprocess.run") as run:
            code, _, errors = self.invoke("research", "train", "tiny", "data")
        self.assertEqual(code, 1)
        self.assertIn("[research.training] enabled = true", errors)
        run.assert_not_called()

    # loaf run research needs a research service set to manual or true, and the UI is one.
    def test_run_research_starts_the_manual_ui_only(self):
        self.write("[research.ui]\nenabled = manual\nport = 7900\n")
        code, output, _ = self.invoke("run", "research", "--dry-run", "-vv")
        self.assertEqual(code, 0)
        up = next(line for line in output.splitlines() if " up " in line)
        self.assertTrue(up.endswith("research-ui"), up)
        self.assertIn("LOAF_RESEARCH_UI_PORT", output)
        self.assertNotIn("require a serving profile", output)
        self.write("[research.ui]\nenabled = false\n[research]\nenabled = false\n")
        code, _, errors = self.invoke("run", "research", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("No research service is enabled", errors)
        self.assertIn("[research.ui]", errors)

    # Stopping research leaves serving alone: only the research profile's services go.
    def test_stop_research_removes_only_research_services(self):
        code, output, _ = self.invoke("stop", "research", "--dry-run", "-vv")
        self.assertEqual(code, 0)
        down = next(line for line in output.splitlines() if " down " in line)
        self.assertTrue(down.endswith(" down research-controller research-ui"), down)


class BackupTypeTests(unittest.TestCase):
    # The training volume is a portable archive type that default backups save only with training on.
    def test_the_type_exists_and_follows_the_setting(self):
        self.assertIn("research-training", transfer.TYPES)
        self.assertIn("research-training", transfer.PORTABLE_TYPES)
        self.assertEqual(transfer.MANAGED_VOLUMES["research-training"], {"research-training": "data"})
        self.assertIn("research-training", transfer.ALIASES["volumes"])
        with tempfile.TemporaryDirectory() as folder:
            off = transfer.default_backup_types(Path(folder), terminal=False)
            on = transfer.default_backup_types(Path(folder), terminal=False, managed=("research-training",))
        self.assertNotIn("research-training", off)
        self.assertIn("research-training", on)
        self.assertNotIn("research-training", transfer.expand_types(["volumes"]))
        self.assertIn("research-training", transfer.expand_types(["volumes"], training_available=True))
        self.assertEqual(transfer.expand_types(["research-training"]), ("research-training",))


if __name__ == "__main__":
    unittest.main()
