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
                          settings.swift_mode), (False, "false", 7861, "cuda"))
        self.assertTrue(training.uses_gpu(settings))
        self.assertFalse(training.enabled(settings))
        self.assertEqual(training.backup_types(settings), ())
        custom = self.load("[images]\nswift_mode = cpu\n[research.training]\nenabled = true\n"
                           "[research.ui]\nenabled = manual\nport = 7900\n")
        self.assertEqual((custom.research_ui_enabled, custom.research_ui_port), ("manual", 7900))
        variables = custom.compose_variables()
        self.assertEqual((variables["LOAF_INI_SWIFT_MODE"], variables["LOAF_RESEARCH_UI_PORT"]), ("cpu", "7900"))
        # The slim CUDA variant gets the GPUs too.
        self.assertTrue(training.uses_gpu(self.load("[images]\nswift_mode = cuda-slim\n")))
        self.assertEqual(training.backup_types(custom), ("research-training",))
        self.assertFalse(training.uses_gpu(custom))
        for text in ("[research.ui]\nenabled = sometimes", "[research.ui]\nport = 70000",
                     "[research.training]\nenabled = maybe", "[images]\nswift_image = two words", "[images]\nswift_mode = loaf-swift-cpu",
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
        self.assertEqual(insight.services(ui, "manual", profile="research"), (training.UI_SERVICE, training.GATE_SERVICE))
        self.assertEqual(insight.services(ui, "manual", profile="insight"), ())
        self.assertEqual(insight.ready_entries(ui, "manual", profile="research"),
                         [("MS-SWIFT web UI", "http://localhost:7861")])

    # The web UI and its gate form the research profile; OpenLIT and the collector the insight profile.
    def test_profiles_hold_their_services(self):
        self.assertEqual(insight.PROFILE_SERVICES["research"], ("research-ui", "research-ui-gate"))
        self.assertEqual(insight.PROFILE_SERVICES["insight"],
                         ("insight-openlit-clickhouse", "insight-openlit", "insight-telemetry"))
        compose = (DATA / "compose.yml").read_text()
        self.assertNotIn("research-controller", compose)
        ui, gate = compose.split("  research-ui:\n")[1].split("\n# Secret files")[0].split("  research-ui-gate:\n")
        for expected in ("profiles: [research]", "read_only: true", "user: \"1000:1000\"",
                         "swift, web-ui, --server_name, research-ui", "target: loaf-swift-${LOAF_INI_SWIFT_MODE:-cuda}",
                         "research-models\n        target: /models\n        read_only: true",
                         "networks: [research-ui-backend]"):
            self.assertIn(expected, ui)
        # The UI is never published and never sees the accounts; only the gate is, on loopback.
        for unexpected in ("ollama", "ports:", "secrets:", "0.0.0.0"):
            self.assertNotIn(unexpected, ui)
        for expected in ("profiles: [research]", "host_ip: 127.0.0.1", "secrets: [research-ui-accounts]",
                         "cap_drop: [ALL]", "cap_add: [DAC_READ_SEARCH]", "networks: [research-ui, research-ui-backend]",
                         "/opt/loaf-swift/gate.py"):
            self.assertIn(expected, gate)
        self.assertNotIn("volumes:", gate)
        self.assertIn("  research-ui-backend:\n    internal: true", compose)


class NameTests(unittest.TestCase):
    def test_names_and_checkpoints_are_checked(self):
        self.assertEqual(training.chat_name("tuned"), "tuned:latest")
        self.assertEqual(training.chat_name("tuned:v2"), "tuned:v2")
        self.assertEqual(training.chat_name("Tuned"), "tuned:latest")
        for bad in ("a b", "../x", "", "x:", "-x"):
            with self.subTest(bad=bad), self.assertRaises(training.TrainingError):
                training.chat_name(bad)
        for good in ("output/v0-20261212-101010/checkpoint-50", "output/v0/checkpoint-50"):
            self.assertEqual(training.checked_checkpoint(good), good)
        for bad in ("../x", "a/../b", "/etc", "", "a//b", "a/.h", "a b", "-x/y", "a/", "x\\y", "a/..", "./a"):
            with self.subTest(bad=bad), self.assertRaisesRegex(training.TrainingError, "checkpoint path"):
                training.checked_checkpoint(bad)
        self.assertEqual(training.export_folder("tuned:latest"), "tuned")
        self.assertEqual(training.export_folder("tuned:v2"), "tuned@v2")

    def test_datasets_come_from_the_settings_layers(self):
        with tempfile.TemporaryDirectory() as folder:
            low, high = Path(folder, "low"), Path(folder, "high")
            for layer, name in ((low, "a.jsonl"), (low, "b.jsonl"), (high, "b.jsonl")):
                (layer / "research/datasets").mkdir(parents=True, exist_ok=True)
                (layer / "research/datasets" / name).write_text("{}\n")
            self.assertEqual(training.datasets([low, high]), {"a.jsonl": low / "research/datasets/a.jsonl",
                                                              "b.jsonl": high / "research/datasets/b.jsonl"})


CHECKPOINT = "output/v0-20261212-101010/checkpoint-50"
MANIFEST = {"checkpoint": {"path": CHECKPOINT}, "gguf": {"file": "model.gguf", "size": 7, "sha256": "a" * 64}}


class WorkerTests(StockDefaultsTestCase):
    def setUp(self):
        self.root = Path(".")
        self.cuda = config.Settings(research_training_enabled=True)
        self.cpu = dataclasses.replace(self.cuda, swift_mode="cpu")
        self.docker = FakeDocker(existing={f"/runs/ui/{CHECKPOINT}/args.json", "/runs/exports"})
        for target in ("loaf.training.subprocess.run", "loaf.transfer.subprocess.run"):
            patcher = patch(target, self.docker)
            patcher.start()
            self.addCleanup(patcher.stop)
        transfer_check = patch("loaf.transfer.subprocess.check_output", lambda *a, **k: b"")
        transfer_check.start()
        self.addCleanup(transfer_check.stop)

    def export(self, settings=None, checkpoint=CHECKPOINT, chat="tuned:latest", options=None, dry_run=False):
        return training.export_gguf(self.root, "loaf-v2", settings or self.cpu, checkpoint, chat, options or {},
                                    dry_run=dry_run)

    # No network or capability, the models and ui/ read-only, and only the exports/ subpath writable.
    def test_the_worker_command_is_isolated(self):
        command = training.worker_command("loaf-v2", CHECKPOINT, "tuned", "Q4_K_M", "qwen3")
        text = " ".join(command)
        for expected in ("--network none", "--user 1000:1000", "--read-only", "--cap-drop ALL", "--pull never",
                         "type=volume,src=loaf-v2-research-models,dst=/models,readonly",
                         "type=volume,src=loaf-v2-research-training,dst=/ui,volume-subpath=ui,readonly",
                         "type=volume,src=loaf-v2-research-training,dst=/exports,volume-subpath=exports ",
                         f"loaf/swift:v2 /opt/loaf-swift/export.py {CHECKPOINT} tuned --quantization Q4_K_M "
                         "--template qwen3"):
            self.assertIn(expected, text)
        for absent in ("--gpus", "-v ", "/runs"):
            self.assertNotIn(absent, text)
        self.assertEqual(len([part for part in command if part.startswith("type=volume") and "readonly" not in part]), 1)

    # The export checks the image, volumes, checkpoint and names, then runs the script once.
    def test_export_runs_the_worker_after_the_checks(self):
        name, command = self.export(options={"quantization": "Q4_K_M"})
        self.assertEqual(name, "tuned")
        script, = self.docker.scripts()
        self.assertEqual(script[script.index("loaf/swift:v2") + 1:],
                         ["/opt/loaf-swift/export.py", CHECKPOINT, "tuned", "--quantization", "Q4_K_M"])
        self.assertEqual(self.export(chat="tuned:v2")[0], "tuned@v2")
        # The volume's folders are prepared for the worker's user before it mounts them.
        prepare = next(call for call in self.docker.calls if any("mkdir -p /runs/ui /runs/exports" in p for p in call))
        self.assertIn("chown 1000:1000 /runs /runs/ui /runs/exports", prepare[-1])

    # Every refusal happens before a worker starts, and changes nothing.
    def test_refusals_never_start_a_worker(self):
        existing = self.docker.existing
        for label, settings, checkpoint, chat, change, message in (
            ("disabled", dataclasses.replace(self.cuda, research_training_enabled=False), CHECKPOINT, "t:latest", {}, "off"),
            ("traversal", self.cpu, "output/../../x", "t:latest", {}, "checkpoint path"),
            ("absolute", self.cpu, "/etc/passwd", "t:latest", {}, "checkpoint path"),
            ("image", self.cpu, CHECKPOINT, "t:latest", {"failing": {"image"}}, "worker image"),
            ("volume", self.cpu, CHECKPOINT, "t:latest", {"failing": {"research-models"}}, "research-models is missing"),
            ("no args.json", self.cpu, "output/other", "t:latest", {}, "no MS-SWIFT checkpoint"),
            ("chat", self.cpu, CHECKPOINT, "tuned:latest", {"existing": existing | {"tuned:latest"}}, "Ollama already has"),
            ("export", self.cpu, CHECKPOINT, "tuned:latest", {"existing": existing | {"/runs/exports/tuned"}},
             "already exists"),
        ):
            self.docker.calls.clear()
            self.docker.existing, self.docker.failing = set(existing), set()
            for key, value in change.items():
                setattr(self.docker, key, value)
            with self.subTest(label), self.assertRaisesRegex(training.TrainingError, message):
                self.export(settings, checkpoint, chat)
            self.assertEqual(self.docker.scripts(), [])
            self.assertFalse([call for call in self.docker.calls if "exec" in call])

    def test_a_failing_worker_is_reported(self):
        self.docker.failing = {"export.py"}
        with self.assertRaisesRegex(training.TrainingError, "Export failed with exit status 3"):
            self.export()

    def test_dry_runs_start_no_docker(self):
        with redirect_stdout(io.StringIO()) as output:
            name, command = self.export(dry_run=True, options={"template": "qwen3"})
        self.assertEqual(self.docker.calls, [])
        self.assertIn("export.py output/v0-20261212-101010/checkpoint-50 tuned --quantization Q8_0 --template qwen3",
                      output.getvalue())

    # Registering with a running Ollama never touches the serving containers except through exec.
    def test_a_running_ollama_registers_the_gguf_and_loses_the_temporary_copy(self):
        training.register_running(self.root, "loaf-v2", "abc123", "tuned", "tuned:latest", MANIFEST)
        copy, create, saved, cleanup = self.docker.calls[-4:]
        text = " ".join(copy)
        for expected in ("--network none", "loaf-v2-research-training:/runs:ro", "loaf-v2-ollama:/ollama",
                         "/runs/exports/tuned/model.gguf /ollama/import/tuned " + "a" * 64):
            self.assertIn(expected, text)
        self.assertEqual(create, ["docker", "exec", "-e", "OLLAMA_HOST=127.0.0.1:11434", "abc123", "ollama", "create",
                                  "--file", "/ollama/import/tuned/Modelfile", "tuned:latest"])
        self.assertIn("/ollama/config/tuned:latest.model", saved)
        self.assertIn("/ollama/config/tuned:latest.loaf.json", saved)
        self.assertEqual(cleanup[-1], "/ollama/import/tuned")
        self.assertIn("rm -rf", cleanup[-3])
        self.assertFalse([call for call in self.docker.calls if call[:2] in (["docker", "stop"], ["docker", "restart"],
                                                                              ["docker", "compose"])])

    # A failed copy or registration leaves no temporary file; a failed save removes the registration again.
    def test_failed_registrations_clean_up(self):
        for failing, removed in (("sha256sum", False), ("ollama create", False), ("show --modelfile", True)):
            self.docker.calls.clear()
            self.docker.failing = {failing} if failing != "sha256sum" else {"/ollama/import"}
            with self.subTest(failing), self.assertRaises(training.TrainingError):
                training.register_running(self.root, "loaf-v2", "abc123", "tuned", "tuned:latest", MANIFEST)
            self.assertEqual(self.docker.calls[-1][-1], "/ollama/import/tuned")
            self.assertEqual(any(call[-3:] == ["ollama", "rm", "tuned:latest"] for call in self.docker.calls), removed)

    def test_the_import_is_recorded_next_to_the_manifest(self):
        self.docker.files["/runs/exports/tuned/export-manifest.json"] = json.dumps(MANIFEST).encode()
        record = training.record_import(self.root, "loaf-v2", "tuned", "tuned:latest")
        self.assertEqual((record["chat"], record["gguf_sha256"]), ("tuned:latest", "a" * 64))
        self.assertEqual(json.loads(self.docker.files["/runs/exports/tuned/chat-import.json"])["chat"], "tuned:latest")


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


class MeasureTests(StockDefaultsTestCase):
    NETWORKS = json.dumps({"loaf-v2_research-llm": {}, "loaf-v2_inference": {}})
    MEASUREMENT = {"score": 0.25, "samples": 3, "folder": "measure-20261212T101010Z", "measured": "2026-12-12T10:10:10+00:00",
                   "dataset": {"name": "qa.jsonl", "type": "general_qa"}}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.layer = Path(folder.name)
        (self.layer / "research/datasets").mkdir(parents=True)
        (self.layer / "research/datasets/qa.jsonl").write_text('{"question": "a?", "answer": "b"}\n')
        self.settings = config.Settings(research_training_enabled=True, swift_mode="cpu")
        self.docker = FakeDocker(existing={"/runs/exports"})
        self.entry = {"name": "tuned", "export-manifest.json": MANIFEST,
                      "chat-import.json": {"chat": "tuned:latest", "gguf_sha256": "a" * 64}, "measurement": self.MEASUREMENT}
        self.serve("a" * 64)
        self.docker.replies["NetworkSettings.Networks"] = self.NETWORKS.encode()
        patcher = patch("loaf.training.subprocess.run", self.docker)
        patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self, digest, entry=None):
        self.docker.replies["import json, pathlib"] = json.dumps([entry or self.entry]).encode()
        self.docker.replies["import glob, json, sys"] = json.dumps({"tuned:latest": digest}).encode()
        self.docker.replies["show tuned:latest --modelfile"] = f"# Modelfile\nFROM /root/.ollama/models/blobs/sha256-{digest}\n".encode()

    def measure(self, dataset="qa.jsonl", options=None, container="ollama-id", dry_run=False, settings=None):
        return training.measure_export(Path("."), "loaf-v2", settings or self.settings, [self.layer], "tuned", dataset,
                                       options or {}, container, dry_run=dry_run)

    def test_the_worker_sees_only_the_dataset_the_export_folder_and_the_llm_network(self):
        command = training.measure_command("loaf-v2", "tuned", self.layer / "research/datasets/qa.jsonl", "general_mcq", 5)
        text = " ".join(map(str, command))
        for expected in ("--network loaf-v2_research-llm", "--user 1000:1000", "--read-only", "--cap-drop ALL",
                         "no-new-privileges:true", "--tmpfs /tmp", "--pull never",
                         f"type=bind,src={(self.layer / 'research/datasets/qa.jsonl').resolve()},dst=/dataset/qa.jsonl,readonly",
                         "type=volume,src=loaf-v2-research-training,dst=/exports,volume-subpath=exports/tuned "
                         "--entrypoint python3 loaf/swift:v2 /opt/loaf-swift/measure.py /dataset/qa.jsonl --type general_mcq "
                         "--limit 5"):
            self.assertIn(expected, text)
        for absent in ("--gpus", "research-models", "dst=/ui", "-v ", "--network none"):
            self.assertNotIn(absent, text)
        self.assertEqual(len([part for part in command if part.startswith("type=") and "readonly" not in part]), 1)

    def test_a_served_export_is_measured_once_and_the_latest_result_returned(self):
        self.assertEqual(self.measure(options={"limit": 3})["score"], 0.25)
        script, = self.docker.scripts()
        self.assertEqual(script[-4:], ["/opt/loaf-swift/measure.py", "/dataset/qa.jsonl", "--limit", "3"])

    def test_refusals_never_start_a_worker(self):
        unserved = {**self.entry}
        for label, change, message in (
            ("disabled", {"settings": dataclasses.replace(self.settings, research_training_enabled=False)}, "off"),
            ("limit", {"options": {"limit": 0}}, "positive"),
            ("dataset", {"dataset": "other.jsonl"}, "no dataset of the settings layers: qa.jsonl"),
            ("traversal", {"dataset": "../qa.jsonl"}, "no dataset"),
            ("no ollama", {"container": None}, r"No serving Ollama runs.*\[research.ui\]|No serving Ollama runs.*loaf run"),
            ("replaced", {"digest": "b" * 64}, "no longer the model tuned:latest"),
            ("not imported", {"entry": {k: v for k, v in unserved.items() if k != "chat-import.json"}}, "not imported"),
            ("other network", {"networks": json.dumps({"loaf-v2_inference": {}})}, "not on the network loaf-v2_research-llm"),
            ("image", {"failing": {"image"}}, "worker image"),
            ("export", {"export": "ghost"}, "no export ghost"),
        ):
            self.docker.calls.clear()
            self.docker.failing = change.get("failing", set())
            self.serve(change.get("digest", "a" * 64), change.get("entry"))
            self.docker.replies["NetworkSettings.Networks"] = change.get("networks", self.NETWORKS).encode()
            arguments = {key: change[key] for key in ("settings", "options", "dataset", "container") if key in change}
            with self.subTest(label), self.assertRaisesRegex(training.TrainingError, message):
                if "export" in change:
                    training.measure_export(Path("."), "loaf-v2", self.settings, [self.layer], "ghost", "qa.jsonl", {},
                                            "ollama-id", dry_run=False)
                else:
                    self.measure(**arguments)
            self.assertEqual(self.docker.scripts(), [])

    def test_a_dry_run_prints_the_command_and_starts_no_docker(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(self.measure(dry_run=True, container=None))
        self.assertEqual(self.docker.calls, [])
        self.assertIn("measure.py /dataset/qa.jsonl", output.getvalue())

    def test_a_failing_worker_is_reported(self):
        self.docker.failing = {"measure.py"}
        with self.assertRaisesRegex(training.TrainingError, "Measurement failed with exit status 3"):
            self.measure()

    def test_the_list_shows_the_latest_measurement(self):
        lines = training.describe_outputs([{**self.entry, "served": True}])
        self.assertIn("measured 0.2500 on qa.jsonl (general_qa, 3 samples)", lines[1])
        self.assertEqual(len(training.describe_outputs([{**self.entry, "served": True, "measurement": None}])), 1)


class RunningOllamaTests(unittest.TestCase):
    """With a running Ollama its own CLI answers, read-only; without one the volume is read."""
    LISTING = b"NAME            ID      SIZE    MODIFIED\ntuned:latest    abc     1 MB    now\nother:v2        def     1 MB    now\n"

    def test_the_running_cli_decides_whether_a_chat_model_exists(self):
        docker = FakeDocker()
        docker.replies = {"ollama list": self.LISTING}
        with patch("loaf.training.subprocess.run", docker):
            self.assertTrue(training.chat_exists(Path("."), "loaf-v2", "tuned:latest", "ollama-id"))
            self.assertTrue(training.chat_exists(Path("."), "loaf-v2", "other:v2", "ollama-id"))
            self.assertFalse(training.chat_exists(Path("."), "loaf-v2", "tuned:v2", "ollama-id"))
            self.assertFalse(training.chat_exists(Path("."), "loaf-v2", "tune:latest", "ollama-id"))
        self.assertTrue(all(call[:3] == ["docker", "exec", "-e"] for call in docker.calls))
        self.assertTrue(all(call[-1] == "list" for call in docker.calls))
        # No volume is read while Ollama runs.
        self.assertFalse([call for call in docker.calls if "run" in call[:2]])

    def test_without_ollama_the_volume_is_read(self):
        docker = FakeDocker(existing={"tuned:latest"})
        with patch("loaf.training.subprocess.run", docker):
            self.assertTrue(training.chat_exists(Path("."), "loaf-v2", "tuned:latest"))
            self.assertFalse(training.chat_exists(Path("."), "loaf-v2", "tuned:v2"))
        self.assertTrue(all(call[:2] == ["docker", "run"] for call in docker.calls))

    def test_the_served_check_reads_the_blob_that_ollama_shows(self):
        entries = [{"name": name, "export-manifest.json": MANIFEST,
                    "chat-import.json": {"chat": f"{name}:latest", "gguf_sha256": "a" * 64}} for name in ("a", "b", "c")]
        docker = FakeDocker(existing={"/runs/exports"})
        docker.replies = {"import json, pathlib": json.dumps(entries).encode(),
                          "show a:latest": f"FROM /root/.ollama/models/blobs/sha256-{'a' * 64}\n".encode(),
                          "show b:latest": f"FROM /root/.ollama/models/blobs/sha256-{'c' * 64}\n".encode()}
        docker.failing = {"show c:latest"}
        with patch("loaf.training.subprocess.run", docker):
            found = training.outputs(Path("."), "loaf", container="ollama-id")
        self.assertEqual([(entry["name"], entry["served"]) for entry in found], [("a", True), ("b", False), ("c", False)])
        # The Ollama volume is not opened in this branch.
        self.assertFalse([call for call in docker.calls if "loaf-ollama:/ollama" in " ".join(call)])


class ListTests(unittest.TestCase):
    def test_exports_show_checkpoint_chat_sha_and_whether_ollama_serves_them(self):
        served = {"name": "a", "export-manifest.json": MANIFEST, "served": True,
                  "chat-import.json": {"chat": "a:latest", "gguf_sha256": "a" * 64}}
        replaced = {**served, "name": "b", "served": False}
        bare = {"name": "c", "export-manifest.json": MANIFEST, "served": False}
        broken = {"name": "d"}
        lines = training.describe_outputs([served, replaced, bare, broken])
        self.assertIn(f"checkpoint {CHECKPOINT}  chat a:latest  GGUF {'a' * 12}  served by Ollama", lines[0])
        self.assertTrue(lines[1].endswith("not served by Ollama"))
        self.assertIn("chat not imported", lines[2])
        self.assertNotIn("served", lines[2].replace("not imported", ""))
        self.assertIn("incomplete", lines[3])

    def test_outputs_compare_the_live_digest_with_the_exported_one(self):
        docker = FakeDocker(existing={"/runs/exports"})
        entries = [{"name": "a", "export-manifest.json": MANIFEST,
                    "chat-import.json": {"chat": "a:latest", "gguf_sha256": "a" * 64}},
                   {"name": "b", "export-manifest.json": MANIFEST,
                    "chat-import.json": {"chat": "b:latest", "gguf_sha256": "a" * 64}}]
        docker.replies = {"import json, pathlib": json.dumps(entries).encode(),
                          "import glob, json, sys": json.dumps({"a:latest": "a" * 64, "b:latest": "c" * 64}).encode()}
        with patch("loaf.training.subprocess.run", docker):
            found = training.outputs(Path("."), "loaf")
        self.assertEqual([(entry["name"], entry["served"]) for entry in found], [("a", True), ("b", False)])
        self.assertIn("/runs/exports", training.LIST_SCRIPT)


class CommandLineTests(StockDefaultsTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        self.write("[research.training]\nenabled = true\n[images]\nswift_mode = cpu\n")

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
            (("research", "train", "tiny", "data"), "invalid research command"),
            (("research", "evaluate", "tiny", "data"), "invalid research command"),
            (("research", "compare", "ev", "chat"), "invalid research command"),
            (("research", "export"), "research export takes CHECKPOINT"),
            (("research", "export", "a", "b"), "research export takes CHECKPOINT"),
            (("research", "export", "run1"), "requires --as"),
            (("research", "export", "r", "--as", "x", "--name", "y"), "unrecognized arguments: --name"),
            (("research", "list", "--template", "qwen3"), "--template is not supported by research list"),
            (("research", "ui-account", "bob", "--quantization", "Q8_0"), "--quantization is not supported"),
            (("research", "export", "r", "--as", "x", "--quantization", "Q3"), "invalid choice"),
            (("research", "list", "--dry-run"), "Omit --dry-run"),
            (("research", "measure", "tuned"), "requires --dataset"),
            (("research", "measure", "tuned", "--dataset", "a.jsonl", "--as", "x"), "--as is not supported by research measure"),
            (("research", "export", "r", "--as", "x", "--limit", "3"), "--limit is not supported by research export"),
            (("research", "measure", "tuned", "--dataset", "a.jsonl", "--type", "rouge"), "invalid choice"),
            (("research", "list", "--dataset", "a.jsonl"), "--dataset is not supported by research list"),
        ):
            with self.subTest(arguments=arguments), patch("loaf.training.subprocess.run") as run:
                code, _, errors = self.invoke(*arguments)
                self.assertEqual(code, 2)
                self.assertIn(message, errors)
                run.assert_not_called()

    # The dry run prints the worker command and the import plan and needs no Docker.
    def test_dry_runs_print_the_commands(self):
        with patch("loaf.training.subprocess.run") as run:
            code, output, _ = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned", "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn(f"export.py {CHECKPOINT} tuned --quantization Q8_0", output)
            self.assertIn("volume-subpath=ui,readonly", output)
            self.assertIn("import exports/tuned/model.gguf as tuned:latest: with ollama create in the running Ollama",
                          output)
            code, _, errors = self.invoke("research", "export", "../x", "--as", "t", "--dry-run")
            self.assertEqual(code, 1)
            self.assertIn("checkpoint path", errors)
        run.assert_not_called()

    # The measurement dry run names the dataset of the settings layers and the isolation, and needs no Docker.
    def test_measure_dry_run_and_unknown_dataset(self):
        (self.project / "config/research/datasets").mkdir(parents=True)
        (self.project / "config/research/datasets/qa.jsonl").write_text('{"question": "a?", "answer": "b"}\n')
        with patch("loaf.training.subprocess.run") as run:
            code, output, _ = self.invoke("research", "measure", "tuned", "--dataset", "qa.jsonl", "--limit", "2", "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("--network loaf-v2_research-llm", output)
            self.assertIn("measure.py /dataset/qa.jsonl --limit 2", output)
            code, _, errors = self.invoke("research", "measure", "tuned", "--dataset", "nope.jsonl", "--dry-run")
            self.assertEqual(code, 1)
            self.assertIn("no dataset of the settings layers", errors)
        run.assert_not_called()

    # Training that is off names the setting, before any Docker call.
    def test_training_that_is_off_names_the_setting(self):
        self.write("")
        with patch("loaf.training.subprocess.run") as run:
            for arguments in (("export", CHECKPOINT, "--as", "t"), ("list",)):
                code, _, errors = self.invoke("research", *arguments)
                self.assertEqual(code, 1)
                self.assertIn("[research.training] enabled = true", errors)
        run.assert_not_called()

    # With a running Ollama the GGUF goes in through exec; serving is never stopped, and no import container runs.
    def test_export_registers_in_the_running_ollama_without_stopping_serving(self):
        manifest = json.dumps(MANIFEST).encode()
        with patch("loaf.training.export_gguf", return_value=("tuned", [])) as export, \
                patch("loaf.training.read_output", return_value=manifest), \
                patch("loaf.cli.running_ollama", return_value="abc123"), \
                patch("loaf.training.register_running") as register, \
                patch("loaf.training.record_import") as record, patch("loaf.cli.models_command") as fallback, \
                patch("loaf.cli.Compose.execute") as execute:
            code, output, _ = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 0, output)
        self.assertEqual(export.call_args.args[4], "tuned:latest")
        self.assertEqual(register.call_args.args[2:6], ("abc123", "tuned", "tuned:latest", MANIFEST))
        record.assert_called_once()
        fallback.assert_not_called()
        execute.assert_not_called()
        self.assertIn("without interrupting serving", output)

    # Without serving, the disposable import container registers the GGUF instead.
    def test_export_without_serving_uses_the_import_container(self):
        manifest = json.dumps(MANIFEST).encode()
        with patch("loaf.training.export_gguf", return_value=("tuned", [])), \
                patch("loaf.training.read_output", return_value=manifest), \
                patch("loaf.cli.running_ollama", return_value=None), \
                patch("loaf.training.register_running") as register, patch("loaf.training.download_output"), \
                patch("loaf.training.record_import") as record, patch("loaf.cli.models_command") as fallback:
            code, output, _ = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 0, output)
        register.assert_not_called()
        fallback.assert_called_once()
        record.assert_called_once()

    # loaf run research needs a research service set to manual or true, and the UI is one.
    def test_run_research_starts_the_manual_ui_only(self):
        self.write("[research.ui]\nenabled = manual\nport = 7900\n")
        code, _, errors = self.invoke("run", "research", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("has no accounts", errors)
        self.assertEqual(self.invoke("research", "ui-account", "operator")[0], 0)
        code, output, _ = self.invoke("run", "research", "--dry-run", "-vv")
        self.assertEqual(code, 0)
        up = next(line for line in output.splitlines() if " up " in line)
        self.assertTrue(up.endswith("research-ui research-ui-gate"), up)
        self.assertIn("LOAF_RESEARCH_UI_PORT", output)
        self.assertIn(f"LOAF_RESEARCH_UI_ACCOUNTS_FILE={self.project}/config/research-ui.accounts", output)
        self.assertNotIn("require a serving profile", output)
        self.write("[research.ui]\nenabled = false\n")
        code, _, errors = self.invoke("run", "research", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("No research service is enabled", errors)
        self.assertIn("[research.ui]", errors)

    # Stopping research leaves serving alone: only the research profile's services go.
    def test_stop_research_removes_only_research_services(self):
        code, output, _ = self.invoke("stop", "research", "--dry-run", "-vv")
        self.assertEqual(code, 0)
        down = next(line for line in output.splitlines() if " rm --stop --force " in line)
        self.assertTrue(down.endswith(" rm --stop --force research-ui research-ui-gate"), down)


    # research ui-account manages the gate's accounts file and restarts only a running gate.
    def test_ui_accounts_are_created_reset_and_removed(self):
        accounts = self.project / "config/research-ui.accounts"
        with patch("loaf.cli.docker_query", return_value="") as query, patch("loaf.cli.Compose.execute") as execute:
            code, output, _ = self.invoke("research", "ui-account", "alice")
            self.assertEqual(code, 0)
            first = output.split("Password: ")[1].split()[0]
            self.assertEqual(accounts.stat().st_mode & 0o777, 0o600)
            gate = training.gate_module()
            self.assertTrue(gate.verify_password(first, training.read_accounts(accounts)["alice"]))
            code, output, _ = self.invoke("research", "ui-account", "alice")
            self.assertIn("Replaced the password of the web UI account alice", output)
            self.assertFalse(gate.verify_password(first, training.read_accounts(accounts)["alice"]))
            self.assertEqual(self.invoke("research", "ui-account", "bob")[0], 0)
            self.assertEqual(self.invoke("research", "ui-account", "alice", "--remove")[0], 0)
            self.assertEqual(list(training.read_accounts(accounts)), ["bob"])
            code, _, errors = self.invoke("research", "ui-account", "alice", "--remove")
            self.assertEqual((code, "no account alice" in errors), (1, True))
            execute.assert_not_called()
            query.return_value = "research-ui-gate\n"
            self.assertEqual(self.invoke("research", "ui-account", "carol")[0], 0)
            step = execute.call_args.args[0]
            self.assertEqual(step.arguments[-1], "research-ui-gate")
            self.assertIn("--force-recreate", step.arguments)
            # The password is shown before the restart, so a failing restart cannot lose it.
            execute.side_effect = subprocess.CalledProcessError(1, "docker")
            code, output, _ = self.invoke("research", "ui-account", "dave")
            self.assertNotEqual(code, 0)
            self.assertIn("Password: ", output)
            execute.side_effect = None
            # A running UI keeps at least one account.
            for account in ("carol", "dave"):
                self.assertEqual(self.invoke("research", "ui-account", account, "--remove")[0], 0)
            code, _, errors = self.invoke("research", "ui-account", "bob", "--remove")
            self.assertEqual((code, "last account" in errors), (1, True))
            self.assertEqual(list(training.read_accounts(accounts)), ["bob"])
        for arguments, message in ((("research", "ui-account", "Alice"), "not a valid web UI account name"),
                                   (("research", "ui-account"), "research ui-account takes NAME"),
                                   (("research", "list", "--remove"), "--remove is only supported by research ui-account"),
                                   (("research", "ui-account", "x", "--dry-run"), "changes only the accounts file")):
            with self.subTest(arguments=arguments):
                code, _, errors = self.invoke(*arguments)
                self.assertIn(code, (1, 2))
                self.assertIn(message, errors)


class UiDatasetsTests(unittest.TestCase):
    # The web UI sees every layer's datasets, a higher layer's file in place of a lower one's, and nothing stale.
    def test_the_copy_merges_the_layers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            low, high, target = root / "low", root / "high", root / "ui"
            for layer, files in ((low, {"a.jsonl": "low", "b.jsonl": "low"}), (high, {"b.jsonl": "high"})):
                (layer / "research/datasets").mkdir(parents=True)
                for name, text in files.items():
                    (layer / "research/datasets" / name).write_text(text)
            target.mkdir()
            (target / "old.jsonl").write_text("stale")
            (target / "folder").mkdir()
            (low / "research/datasets/a.jsonl").chmod(0o600)
            training.copy_ui_datasets((low, high), target)
            self.assertEqual({path.name: path.read_text() for path in target.iterdir()},
                             {"a.jsonl": "low", "b.jsonl": "high"})
            self.assertEqual((target / "a.jsonl").stat().st_mode & 0o777, 0o600)


class GateTests(unittest.TestCase):
    """The sign-in gate's own logic; the forwarding itself runs in the live web UI check."""

    def setUp(self):
        self.gate = training.gate_module()

    def test_passwords_and_accounts(self):
        stored = self.gate.hash_password("secret", n=2 ** 10)
        self.assertTrue(self.gate.verify_password("secret", stored))
        self.assertFalse(self.gate.verify_password("Secret", stored))
        self.assertFalse(self.gate.verify_password("secret", "plain"))
        # Parameters beyond the gate's limits are refused instead of exhausting memory.
        self.assertFalse(self.gate.verify_password("secret", stored.replace("scrypt$1024$", "scrypt$1048576$")))
        self.assertEqual(self.gate.parse_accounts(f"# comment\n\nalice:{stored}\n"), {"alice": stored})
        for text in ("alice\n", f"Alice:{stored}\n", f"alice:{stored}\nalice:{stored}\n", "alice:md5$x\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.gate.parse_accounts(text)

    def test_sessions_expire_and_end(self):
        now = [0.0]
        sessions = self.gate.Sessions(clock=lambda: now[0])
        token = sessions.create("alice")
        self.assertEqual(sessions.account(token), "alice")
        self.assertIsNone(sessions.account("guess"))
        self.assertIsNone(sessions.account(None))
        now[0] = self.gate.SESSION_SECONDS + 1
        self.assertIsNone(sessions.account(token))
        token = sessions.create("bob")
        sessions.end(token)
        self.assertIsNone(sessions.account(token))
        for _ in range(self.gate.MAX_SESSIONS + 5):
            sessions.create("carol")
        self.assertLessEqual(len(sessions.tokens), self.gate.MAX_SESSIONS)

    def test_requests_reach_the_ui_without_the_gates_credentials(self):
        headers = {"Host": "127.0.0.1:7861", "Cookie": "loaf_research_ui=abc; other=1", "Connection": "keep-alive, X-Hop",
                   "X-Hop": "1", "X-Forwarded-For": "1.2.3.4", "Authorization": "Basic x", "Content-Length": "4",
                   "Accept": "*/*"}
        # No cookie reaches the UI: the browser also sends those of the host's other services, such as Open WebUI's.
        self.assertEqual(self.gate.forwarded_headers(headers),
                         {"Host": "127.0.0.1:7861", "Content-Length": "4", "Accept": "*/*"})
        here = ("http", "127.0.0.1:7861")
        self.assertTrue(self.gate.same_origin({}, *here))
        self.assertTrue(self.gate.same_origin({"Origin": "http://127.0.0.1:7861", "Sec-Fetch-Site": "same-origin"}, *here))
        self.assertTrue(self.gate.same_origin({"Sec-Fetch-Site": "none"}, *here, "GET"))
        # Another port of the same host is the same site: its scripts are refused, its links open the page.
        self.assertFalse(self.gate.same_origin({"Origin": "http://127.0.0.1:3000"}, *here, "GET"))
        self.assertFalse(self.gate.same_origin({"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "cors"}, *here, "GET"))
        self.assertTrue(self.gate.same_origin({"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "navigate"}, *here, "GET"))
        self.assertFalse(self.gate.same_origin({"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "navigate"}, *here))
        self.assertFalse(self.gate.same_origin({"Origin": "http://evil.example"}, *here))
        kept = dict(self.gate.response_headers({"Access-Control-Allow-Origin": "http://127.0.0.1:3000",
                                                "Access-Control-Allow-Credentials": "true", "Content-Type": "text/html",
                                                "Content-Length": "5", "Transfer-Encoding": "chunked"}))
        self.assertEqual(kept, {"Content-Type": "text/html", "X-Frame-Options": "DENY"})
        self.assertIn("&lt;b&gt;", self.gate.login_page("<b>"))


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
