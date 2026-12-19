# tests/test_training.py - MS-SWIFT worker commands: settings, container commands, records and the backup type.
"""Exercise research training without Docker: every container call goes through a recording fake."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
import dataclasses
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from unittest.mock import patch

from loaf import cli, config, insight, models, training, transfer
from tests import DATA, StockDefaultsTestCase

# A fake docker: it records every command, and answers `test -e` by a set of existing paths.
class FakeDocker:
    def __init__(self, existing=(), failing=()):
        self.calls, self.existing, self.failing, self.files = [], set(existing), set(failing), {}
        self.replies = {}
        self.pending_ok = True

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
        elif training.PENDING_SCRIPT in command:
            code = 0 if self.pending_ok else 1
        elif any(name in text for name in self.failing):
            code = 3
        for key, reply in self.replies.items():
            if key in text:
                stdout = reply
        if "input" in options:
            self.files[command[-1]] = options["input"]
            self.existing.add(command[-1])
        return subprocess.CompletedProcess(command, code, stdout=stdout)

    # The commands that ran a worker script.
    def scripts(self):
        return [call for call in self.calls if any(str(part).startswith(training.SCRIPTS) for part in call)]


# RES-1, RUI-1, RUI-2, RUI-5, RUI-6
class SettingsTests(StockDefaultsTestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "config.ini").write_text(text)
            return config.load(Path(folder))

    # The worker and its UI are off by default; the settings validate.
    def test_defaults_and_validation(self):
        settings = self.load("")
        self.assertEqual((settings.research_training_enabled, settings.research_ui_enabled, settings.research_ui_port,
                          settings.swift_mode), (False, "false", 3002, "cuda"))
        self.assertTrue(training.uses_gpu(settings))
        self.assertFalse(training.enabled(settings))
        custom = self.load("[images]\nswift_mode = cpu\n[research.training]\nenabled = true\n"
                           "[research.ui]\nenabled = manual\nport = 7900\n")
        self.assertEqual((custom.research_ui_enabled, custom.research_ui_port), ("manual", 7900))
        variables = custom.compose_variables()
        self.assertEqual((variables["LOAF_INI_SWIFT_MODE"], variables["LOAF_RESEARCH_UI_PORT"]), ("cpu", "7900"))
        # The slim CUDA variant gets the GPUs too.
        self.assertTrue(training.uses_gpu(self.load("[images]\nswift_mode = cuda-slim\n")))
        self.assertFalse(training.uses_gpu(custom))
        for text in ("[research.ui]\nenabled = sometimes", "[research.ui]\nport = 70000",
                     "[research.training]\nenabled = maybe", "[images]\nswift_image = two words", "[images]\nswift_mode = loaf-swift-cpu",
                     "[research.ui]\nbind_address = 0.0.0.0"):
            with self.subTest(text=text), self.assertRaises(config.ConfigError):
                self.load(text + "\n")

    # [research.ui] gpus is all, none or a list of different indices; anything else is refused before Docker runs.
    def test_gpus_setting(self):
        self.assertEqual(self.load("").research_ui_gpus, "all")
        self.assertEqual(self.load("").compose_variables()["LOAF_RESEARCH_UI_GPUS"], "all")
        for text, expected in (("none", "none"), ("ALL", "all"), ("0", "0"), ("0,1", "0,1"), (" 2 , 0 ", "2,0"), ("01,3", "1,3")):
            with self.subTest(text=text):
                settings = self.load(f"[research.ui]\ngpus = {text}\n")
                self.assertEqual(settings.research_ui_gpus, expected)
                self.assertEqual(settings.compose_variables()["LOAF_RESEARCH_UI_GPUS"], expected)
        for text in ("", "some", "-1", "0,", "0,0", "1;2", "0 1", "1.5", "all,0"):
            with self.subTest(text=text), self.assertRaisesRegex(config.ConfigError, r"\[research.ui\] gpus"):
                self.load(f"[research.ui]\ngpus = {text}\n")

    # RUI-5: the default sources folder is below the project (the system data directory in the system deployment),
    # loaf creates it when Luntu starts, and a blank value turns it off.
    def test_the_default_sources_folder_is_created_and_a_blank_one_is_off(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            default = self.load("[research.ui]\nenabled = manual\n")
            self.assertEqual(default.research_ui_sources_dir, config.SOURCES_DIR)
            training.ensure_sources_dir(project, default)
            created = project / "data/datasets"
            self.assertTrue(created.is_dir())
            self.assertEqual(stat.S_IMODE(created.stat().st_mode), 0o700 if os.getuid() == training.UI_USER else 0o755)
            # a folder that the user chose is never created: a typo must not leave a stray folder
            other = self.load("[research.ui]\nenabled = manual\nsources_dir = typo\n")
            training.ensure_sources_dir(project, other)
            self.assertFalse((project / "typo").exists())
            training.ensure_sources_dir(project, self.load("[research.ui]\nsources_dir =\n"))
            self.assertEqual(sorted(path.name for path in project.iterdir()), ["data"])

    def test_the_system_deployment_keeps_the_sources_below_its_data_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            defaults, system = Path(folder, "defaults"), Path(folder, "system")
            for path in (defaults, system):
                path.mkdir()
            (defaults / "config.ini").write_text("[research.ui]\nsources_dir = data/datasets\n")
            self.assertEqual(config.load(defaults, system, system=True).research_ui_sources_dir, Path("datasets"))
            self.assertEqual(config.load(defaults, system).research_ui_sources_dir, Path("data/datasets"))
            (system / "config.ini").write_text("[research.ui]\nsources_dir = /srv/sources\n")
            self.assertEqual(config.load(defaults, system, system=True).research_ui_sources_dir, Path("/srv/sources"))
            (system / "config.ini").write_text("[research.ui]\nsources_dir =\n")
            self.assertIsNone(config.load(defaults, system, system=True).research_ui_sources_dir)

    # RUI-16: the data-preparation image exists only with prepare = true (SYS-5) and travels with the swift images.
    def test_the_prepare_image_is_built_listed_and_saved_only_when_enabled(self):
        off = self.load("[research.ui]\nenabled = manual\n")
        on = self.load("[research.ui]\nenabled = manual\nprepare = true\n")
        self.assertFalse(off.research_ui_prepare)
        self.assertNotIn(training.PREPARE_SERVICE, insight.builders(off))
        self.assertIn(training.PREPARE_SERVICE, insight.builders(on))
        self.assertNotIn("loaf/dataprep:v2", insight.images(off, "loaf-v2"))
        self.assertIn("loaf/dataprep:v2", insight.images(on, "loaf-v2"))
        self.assertNotIn("compose.research-prepare.yml", [p.name for p in insight.compose_files(off)])
        self.assertIn("compose.research-prepare.yml", [p.name for p in insight.compose_files(on)])
        # Luntu off: nothing of it is built, whatever prepare says
        quiet = self.load("[research.ui]\nprepare = true\n")
        self.assertEqual((insight.builders(quiet), insight.images(quiet, "loaf-v2")), ((), ()))
        self.assertEqual(transfer.image_groups(on, "loaf-v2")["swift"], ("loaf/swift:v2", "loaf/dataprep:v2"))
        self.assertEqual(transfer.image_groups(off, "loaf-v2")["swift"], ("loaf/swift:v2",))
        self.assertNotIn("loaf/dataprep:v2", transfer.image_groups(on, "loaf-v2")["insight"])
        problem = insight.problem(self.load("[research.ui]\nprepare = true\nsources_dir =\n"))
        self.assertIn("needs a dataset sources folder", problem)
        self.assertIsNone(insight.problem(on))

    # sources_dir, prepare and online add their Compose overlays only with Luntu; a missing folder stops before any change.
    def test_sources_folder_and_online_access(self):
        def names(settings):
            return [path.name for path in insight.compose_files(settings)]

        off = self.load("[research.ui]\nenabled = manual\n")
        self.assertEqual((off.research_ui_sources_dir, off.research_ui_online), (Path("data/datasets"), False))
        self.assertEqual(names(off), ["compose.research-llm.yml", "compose.research-sources.yml"])
        self.assertEqual(training.ui_sources_dir(Path("/project"), off), Path("/project/data/datasets"))
        blank = self.load("[research.ui]\nenabled = manual\nsources_dir =\n")
        self.assertIsNone(blank.research_ui_sources_dir)
        self.assertIsNone(training.ui_sources_dir(Path("/project"), blank))
        self.assertEqual(names(blank), ["compose.research-llm.yml"])
        on = self.load("[research.ui]\nenabled = manual\nsources_dir = missing\nonline = true\n")
        self.assertEqual(names(on), ["compose.research-llm.yml", "compose.research-sources.yml", "compose.research-online.yml"])
        self.assertEqual(names(dataclasses.replace(on, research_ui_enabled="false")), [])
        self.assertEqual(training.ui_sources_dir(Path("/project"), on), Path("/project/missing"))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(training, "require_accounts"), mock.patch.object(training, "gate_user"), \
                mock.patch.object(training, "copy_samples") as samples, mock.patch.object(training, "prepare_volume"), \
                mock.patch.object(training, "prepare_state_volume") as state, \
                mock.patch.object(training, "ensure_online_network") as network, \
                mock.patch.object(training, "prepare_downloads") as downloads:
            project = Path(folder)
            with self.assertRaisesRegex(training.TrainingError, "sources_dir .*missing is not a folder"):
                training.prepare_ui(project, "loaf-v2", on, ())
            downloads.assert_not_called()
            self.assertFalse((project / training.SIGNING_KEY).exists())
            (project / "missing").mkdir()
            training.prepare_ui(project, "loaf-v2", on, ())
            downloads.assert_called_once()
            network.assert_called_once()
            state.assert_called_once()
            self.assertTrue(samples.call_args.kwargs["online"])
            # Offline, nothing for downloads is prepared.
            downloads.reset_mock(), network.reset_mock()
            training.prepare_ui(project, "loaf-v2", dataclasses.replace(on, research_ui_online=False), ())
            downloads.assert_not_called()
            network.assert_not_called()
            self.assertFalse(samples.call_args.kwargs["online"])
        # The overlay mounts the dataset sources into Luntu alone, read-only; the runner gets only the host path of the
        # folder, and only with prepare, from which it mounts one subfolder into the prepare worker.
        overlay = (DATA / "compose.research-sources.yml").read_text()
        self.assertIn("read_only: true", overlay)
        self.assertIn("target: /sources", overlay)
        self.assertNotIn("luntu-runner", overlay)
        prepare_overlay = (DATA / "compose.research-prepare.yml").read_text()
        self.assertIn("LOAF_LUNTU_SOURCES_HOST", prepare_overlay)
        self.assertNotIn("volumes:", prepare_overlay)
        # Luntu stays offline: the online overlay only tells the runner, and no service joins the network.
        overlay = (DATA / "compose.research-online.yml").read_text()
        self.assertIn("LOAF_RESEARCH_ONLINE_NETWORK", overlay)
        self.assertNotIn("networks: [research-online]", overlay)
        self.assertNotIn("dns: !reset", overlay)

    # The two keys are created once with owner-only permissions and kept.
    def test_ui_keys_are_created_owner_only_and_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            signing, runner = training.ensure_ui_keys(project, config.Settings())
            self.assertEqual((signing, runner), (project.resolve() / "config/secrets/research-ui-signing.secret",
                                                 project.resolve() / "config/secrets/research-ui-runner.secret"))
            for path in (signing, runner):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertRegex(path.read_text(), r"[0-9a-f]{64}")
            self.assertNotEqual(signing.read_text(), runner.read_text())
            before = signing.read_text(), runner.read_text()
            training.ensure_ui_keys(project, config.Settings())
            self.assertEqual((signing.read_text(), runner.read_text()), before)
            signing.unlink()
            signing.mkdir()
            with self.assertRaisesRegex(training.TrainingError, "must be a regular file"):
                training.ensure_ui_keys(project, config.Settings())

    # The network of the download workers is created once, with the labels of Compose's own networks.
    def test_the_online_network_is_created_when_missing(self):
        calls, exists = [], [False]

        def docker(command, **options):
            calls.append(command)
            return mock.Mock(returncode=0 if exists[0] else 1)

        with mock.patch.object(training.subprocess, "run", docker), \
                mock.patch.object(training.subprocess, "check_output", lambda command, **_: calls.append(command)):
            training.ensure_online_network(Path("/project"), "loaf-v2")
            self.assertEqual(calls[-1], ["docker", "network", "create", "--label", "com.docker.compose.project=loaf-v2",
                                         "--label", "com.docker.compose.network=research-online",
                                         "loaf-v2_research-online"])
            calls.clear()
            exists[0] = True
            training.ensure_online_network(Path("/project"), "loaf-v2")
            self.assertEqual([command[1:3] for command in calls], [["network", "inspect"]])

    # The image is built and backed up with training, or with the web UI, and not otherwise.
    def test_the_worker_image_follows_training_and_the_ui(self):
        off = self.load("")
        self.assertNotIn(training.IMAGE + ":latest", insight.images(off, "loaf"))
        self.assertNotIn(training.UI_SERVICE, insight.builders(off))
        self.assertFalse(insight.active(off))
        trained = dataclasses.replace(off, research_training_enabled=True)
        self.assertIn("loaf/swift:v2", insight.images(trained, "loaf-v2"))
        self.assertEqual(insight.builders(trained), (training.WORKER_SERVICE,))
        self.assertTrue(insight.active(trained))
        # Luntu needs its own image and the worker image, and is a research service in manual mode.
        ui = dataclasses.replace(off, research_ui_enabled="manual")
        self.assertIn("loaf/swift:latest", insight.images(ui, "loaf"))
        self.assertIn("loaf/luntu:latest", insight.images(ui, "loaf"))
        self.assertEqual(insight.builders(ui), (training.UI_SERVICE, training.WORKER_SERVICE))
        self.assertEqual(insight.services(ui, "manual", profile="research"),
                         (training.RUNNER_SERVICE, training.UI_SERVICE, training.GATE_SERVICE))
        self.assertEqual(insight.services(ui, "manual", profile="insight"), ())
        self.assertEqual(insight.ready_entries(ui, "manual", profile="research"),
                         [("Luntu", "http://localhost:3002/loaf/")])

    # Luntu, its runner and the gate form the research profile; OpenLIT and the collector the insight profile.
    def test_profiles_hold_their_services(self):
        self.assertEqual(insight.PROFILE_SERVICES["research"], ("luntu-runner", "research-ui", "research-ui-gate"))
        self.assertEqual(insight.PROFILE_SERVICES["insight"],
                         ("insight-openlit-clickhouse", "insight-openlit", "insight-telemetry"))
        compose = (DATA / "compose.yml").read_text()
        self.assertNotIn("research-controller", compose)

        def service(name):
            return compose.split(f"\n  {name}:\n")[1].split("\n  # ")[0].split("\n  research-")[0].split("\n  luntu-")[0]

        ui, runner, gate, worker = (service(name) for name in ("research-ui", "luntu-runner", "research-ui-gate",
                                                              "research-worker"))
        for expected in ("profiles: [research]", "read_only: true", "user: \"0:0\"", "cap_drop: [ALL]",
                         "cap_add: [DAC_READ_SEARCH, SETUID, SETGID]", "no-new-privileges", "python3, -m, luntu.app", "image: loaf/luntu:${LOAF_NAMESPACE:-latest}",
                         "models-research\n        target: /models\n        read_only: true",
                         "networks:\n      research-ui-backend:\n        aliases: [research-ui-backend]\n      luntu-runner: {}",
                         "secrets: [research-ui-signing, luntu-runner-key]", "research-ui-backend:7860/",
                         "dns: [127.0.0.1]"):
            self.assertIn(expected, ui)
        # Luntu is never published, has no Docker socket and never sees the accounts; only the gate is published.
        for unexpected in ("ollama", "ports:", "docker.sock", "research-ui-accounts", "0.0.0.0", "research-online",
                           "research-llm", "loaf/swift"):
            self.assertNotIn(unexpected, ui)
        # The runner alone has the Docker socket, on an internal network, and publishes nothing.
        for expected in ("profiles: [research]", "python3, -m, luntu.runner", "/var/run/docker.sock", "networks: [luntu-runner]",
                         "secrets: [luntu-runner-key]", "pids_limit", "mem_limit", "cap_drop: [ALL]",
                         "LOAF_LUNTU_WORKER_IMAGE: loaf/swift:", "LOAF_RESEARCH_UI_GPUS", "LOAF_LUNTU_DATASETS_VOLUME", "LOAF_LUNTU_WORKER_VARIANT",
                         "source: luntu\n        target: /state\n        read_only: true"):
            self.assertIn(expected, runner)
        self.assertNotIn("ports:", runner)
        self.assertNotIn("research-ui-backend", runner)
        self.assertNotIn("docker.sock", gate + ui + worker)
        for expected in ("profiles: [research]", "host_ip: 127.0.0.1", "secrets: [research-ui-accounts, research-ui-signing]",
                         "cap_drop: [ALL]", "LOAF_RESEARCH_UI_GATE_USER", "networks: [research-ui, research-ui-backend]",
                         "/opt/luntu/gate.py", "image: loaf/luntu:"):
            self.assertIn(expected, gate)
        self.assertIn("- gate-sessions:/gate", gate)
        self.assertIn("LOAF_RESEARCH_UI_SESSIONS: /gate/sessions.json", gate)
        self.assertNotIn("cap_add", gate)
        self.assertNotIn('user: "0:0"', gate)
        # The worker image has its own build service, which no profile of the services enables.
        for expected in ("profiles: [research-build]", "image: loaf/swift:", "target: loaf-swift-${LOAF_INI_SWIFT_MODE:-cuda}"):
            self.assertIn(expected, worker)
        self.assertIn("  research-ui-backend:\n    internal: true", compose)
        self.assertIn("  luntu-runner:\n    internal: true", compose)
        self.assertNotIn("research-online", compose)
        self.assertIn("  luntu:\n    name: \"loaf${LOAF_NAMESPACE:+-}${LOAF_NAMESPACE:-}-luntu\"", compose)


# CFG-5, RUI-3
class SecretDirectoryTests(unittest.TestCase):
    """Accounts and keys create their config folder with the shared setgid convention or the user's private umask."""

    def test_a_setgid_parent_creates_a_shared_directory_and_group_readable_secrets(self):
        old = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                for kind in ("accounts", "keys"):
                    with self.subTest(kind=kind):
                        project = root / kind
                        project.mkdir()
                        project.chmod(0o2770)
                        if kind == "accounts":
                            path = project / "config/secrets/research-ui-accounts.secret"
                            training.write_accounts(path, {"alice": "scrypt$1$2$3$4$5"})
                            secret = path
                        else:
                            secret = project / "config/secrets/research-ui-signing.secret"
                            training.ensure_ui_keys(project, config.Settings())
                        self.assertEqual(stat.S_IMODE((project / "config").stat().st_mode), 0o2770)
                        self.assertEqual(stat.S_IMODE((project / "config/secrets").stat().st_mode), 0o2770)
                        self.assertEqual(stat.S_IMODE(secret.stat().st_mode), 0o640)
                        if kind == "keys":
                            runner = project / "config/secrets/research-ui-runner.secret"
                            self.assertEqual(stat.S_IMODE(runner.stat().st_mode), 0o640)
        finally:
            os.umask(old)

    def test_a_non_setgid_parent_uses_the_umask_and_owner_only_secrets(self):
        old = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                accounts_project, keys_project = root / "accounts", root / "keys"
                for project in (accounts_project, keys_project):
                    project.mkdir()
                accounts = accounts_project / "config/secrets/research-ui-accounts.secret"
                training.write_accounts(accounts, {"alice": "scrypt$1$2$3$4$5"})
                signing, runner = training.ensure_ui_keys(keys_project, config.Settings())
                for path in (accounts, signing, runner):
                    self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
                    self.assertEqual(stat.S_IMODE(path.parent.parent.stat().st_mode), 0o755)
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        finally:
            os.umask(old)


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


# EXP-1, EXP-3, EXP-5, EXP-9
class RemoveScriptTests(unittest.TestCase):
    # The removal script prints no Ollama terminal control codes on success and strips them from a failure.
    def test_removal_script_hides_terminal_control_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            bin_dir = Path(folder) / "bin"
            bin_dir.mkdir()
            fake = bin_dir / "ollama"
            fake.write_text("#!/bin/sh\n[ \"$1\" = show ] && exit 0\nprintf '\\033[?2026h\\033[?25ldeleted x\\n'\n"
                            "[ -z \"$FAIL\" ] || { echo bad >&2; exit 1; }\n", encoding="utf-8")
            fake.chmod(0o755)
            script = training.REMOVE_SCRIPT.replace(training.OLLAMA_CONFIG, folder)
            for fail, code in (("", 0), ("1", 1)):
                done = subprocess.run(["sh", "-ec", script, "sh", "x:1"], capture_output=True, text=True,
                                      env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FAIL": fail})
                self.assertEqual(done.returncode, code)
                self.assertEqual(done.stdout, "")
                self.assertNotIn("\x1b", done.stderr)
            self.assertIn("deleted x", done.stderr)


class WorkerTests(StockDefaultsTestCase):
    def setUp(self):
        self.root = Path(".")
        self.cuda = config.Settings(research_training_enabled=True)
        self.cpu = dataclasses.replace(self.cuda, swift_mode="cpu")
        self.docker = FakeDocker(existing={f"/runs/ui/{CHECKPOINT}/args.json", "/runs/exports"})
        self.docker.replies = {"iterdir": b"[]"}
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
                         "type=volume,src=loaf-v2-models-research,dst=/models,readonly",
                         "type=volume,src=loaf-v2-models-training,dst=/ui,volume-subpath=ui,readonly",
                         "type=volume,src=loaf-v2-models-training,dst=/exports,volume-subpath=exports/tuned ",
                         f"loaf/swift:v2 /opt/loaf-swift/export.py {CHECKPOINT} --quantization Q4_K_M "
                         "--template qwen3"):
            self.assertIn(expected, text)
        for absent in ("--gpus", "-v ", "/runs"):
            self.assertNotIn(absent, text)
        self.assertEqual(len([part for part in command if part.startswith("type=volume") and "readonly" not in part]), 1)

    # The registration step joins research-llm, sees the export history read-only and may write only the pending folder.
    def test_the_registration_command_is_isolated(self):
        command = training.registration_command("loaf-v2", "tuned:latest", ".pending-tuned")
        text = " ".join(command)
        for expected in ("--network loaf-v2_research-llm", "--label loaf.luntu.namespace=loaf-v2",
                         "-e HOME=/tmp", "--workdir /tmp",
                         "type=volume,src=loaf-v2-models-training,dst=/history,volume-subpath=exports,readonly",
                         "type=volume,src=loaf-v2-models-training,dst=/exports,volume-subpath=exports/.pending-tuned ",
                         "-e LOAF_LUNTU_EXPORT_NAME=tuned:latest", "-e LOAF_EXPORT_ROOT=/history",
                         "-e LOAF_EXPORT_PENDING=/exports", "-e LOAF_OLLAMA_URL=http://ollama-offline:11434",
                         "loaf/swift:v2 /opt/loaf-swift/register.py"):
            self.assertIn(expected, text)
        for absent in ("--gpus", "-v ", "/runs", "--network none"):
            self.assertNotIn(absent, text)
        writable = [part for part in command if part.startswith("type=volume") and "readonly" not in part]
        self.assertEqual(writable, ["type=volume,src=loaf-v2-models-training,dst=/exports,"
                                    "volume-subpath=exports/.pending-tuned"])

    # Registration needs a serving Ollama on the internal network and returns the JSON answer of register.py.
    def test_register_export_requires_serving_ollama_and_the_llm_network(self):
        with self.assertRaisesRegex(training.TrainingError, "No serving Ollama runs"):
            training.register_export(self.root, "loaf-v2", ".pending-tuned", "tuned:latest", container=None)
        self.docker.replies = {"NetworkSettings.Networks": json.dumps({"bridge": {}}).encode()}
        with self.assertRaisesRegex(training.TrainingError, "not on the network loaf-v2_research-llm"):
            training.register_export(self.root, "loaf-v2", ".pending-tuned", "tuned:latest", container="ollama-id")
        record = {"chat": "tuned:latest", "gguf_sha256": "a" * 64, "size": 7, "ollama_digest": "d" * 64}
        self.docker.replies = {"NetworkSettings.Networks": json.dumps({"loaf-v2_research-llm": {}}).encode(),
                               "register.py": json.dumps(record).encode()}
        self.docker.calls.clear()
        self.assertEqual(training.register_export(self.root, "loaf-v2", ".pending-tuned", "tuned:latest",
                                                  container="ollama-id"), record)
        script, = [call for call in self.docker.scripts() if any(str(part).endswith("register.py") for part in call)]
        self.assertEqual(script[script.index("loaf/swift:v2") + 1:], ["/opt/loaf-swift/register.py"])
        self.docker.failing = {"register.py"}
        with self.assertRaisesRegex(training.TrainingError, "Registering tuned:latest failed with exit status 3"):
            training.register_export(self.root, "loaf-v2", ".pending-tuned", "tuned:latest", container="ollama-id")

    # A dry run prints the registration command and the API plan and starts no Docker.
    def test_register_export_dry_run_prints_the_command_and_api_without_docker(self):
        before = len(self.docker.calls)
        with redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(training.register_export(self.root, "loaf-v2", ".pending-tuned", "tuned:latest",
                                                       container=None, dry_run=True))
        self.assertEqual(len(self.docker.calls), before)
        text = output.getvalue()
        for expected in ("register.py", "--network loaf-v2_research-llm", "LOAF_LUNTU_EXPORT_NAME=tuned:latest",
                         "/api/blobs/sha256:", "/api/create", "chat serving keeps running"):
            self.assertIn(expected, text)

    # The export checks the image, volumes, checkpoint and names, then runs the script once.
    def test_export_runs_the_worker_after_the_checks(self):
        name, command = self.export(options={"quantization": "Q4_K_M"})
        self.assertEqual(name, ".pending-tuned")
        script, = self.docker.scripts()
        self.assertEqual(script[script.index("loaf/swift:v2") + 1:],
                         ["/opt/loaf-swift/export.py", CHECKPOINT, "--quantization", "Q4_K_M"])
        self.assertEqual(self.export(chat="tuned:v2")[0], ".pending-tuned@v2")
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
            ("volume", self.cpu, CHECKPOINT, "t:latest", {"failing": {"models-research"}}, "models-research is missing"),
            ("no args.json", self.cpu, "output/other", "t:latest", {}, "no MS-SWIFT checkpoint"),
            ("chat", self.cpu, CHECKPOINT, "tuned:latest", {"existing": existing | {"tuned:latest"}}, "Ollama already has"),
            ("kept", self.cpu, CHECKPOINT, "tuned:v1", {"replies": self.listing("tuned:v1", kept=True)}, "kept version"),
            ("changed", self.cpu, CHECKPOINT, "tuned:latest",
             {"existing": existing | {"tuned:latest"}, "replies": self.listing("tuned:latest", live="b" * 64)},
             "not the model of an earlier export"),
        ):
            self.docker.calls.clear()
            self.docker.existing, self.docker.failing = set(existing), set()
            self.docker.replies = {"iterdir": b"[]"}
            for key, value in change.items():
                setattr(self.docker, key, value)
            with self.subTest(label), self.assertRaisesRegex(training.TrainingError, message):
                self.export(settings, checkpoint, chat)
            self.assertEqual(self.docker.scripts(), [])
            self.assertFalse([call for call in self.docker.calls if "exec" in call])

    # The replies of a volume that holds one export, whose chat model Ollama has with the GGUF live.
    def listing(self, chat, live="a" * 64, **record):
        entry = {"name": training.export_folder(chat), "export-manifest.json": MANIFEST,
                 "chat-import.json": {"chat": chat, "gguf_sha256": "a" * 64, "ollama_digest": "a" * 64, **record}}
        return {"iterdir": json.dumps([entry]).encode(), "import glob, hashlib": json.dumps({chat: live}).encode(),
                "api/tags": json.dumps({chat: live}).encode()}

    # The same name again replaces the model of the earlier export: a new folder first, then it takes the name.
    def test_an_export_replaces_the_one_of_the_same_name(self):
        self.docker.existing.add("tuned:latest")
        self.docker.replies = self.listing("tuned:latest")
        self.assertEqual(self.export()[0], ".pending-tuned")
        self.assertEqual(training.finish_export(self.root, "loaf-v2", ".pending-tuned"), "tuned")
        self.assertEqual(self.docker.calls[-1][-2:], [".pending-tuned", "tuned"])

    # keep copies the served export under a fixed version; latest, an existing version and a stopped Ollama are refused.
    def test_versions_are_kept_and_removed(self):
        self.docker.replies = {**self.listing("tuned:latest"),
                               "--modelfile": b"FROM /ollama/models/blobs/sha256-" + b"a" * 64 + b"\n"}
        keep = lambda version, container="c1": training.keep_version(  # noqa: E731
            self.root, "loaf-v2", "tuned", version, container)
        self.assertEqual(keep("v1"), "tuned:v1")
        record = json.loads(self.docker.files["/runs/exports/tuned@v1/chat-import.json"])
        self.assertEqual((record["chat"], record["kept"], record["gguf_sha256"]), ("tuned:v1", True, "a" * 64))
        with self.assertRaisesRegex(training.TrainingError, "the one that exports replace"):
            keep("latest")
        with self.assertRaisesRegex(training.TrainingError, "No serving Ollama runs"):
            keep("v2", None)
        self.docker.replies["api/tags"] = json.dumps({"tuned:latest": "a" * 64, "tuned:v1": "a" * 64}).encode()
        with self.assertRaisesRegex(training.TrainingError, "tuned:v1 exists already"):
            keep("v1")
        self.docker.calls.clear()
        training.remove_chat(self.root, "loaf-v2", "tuned:latest", "c1")
        self.assertTrue(any("ollama rm" in part for part in self.docker.calls[0]))
        self.assertEqual(self.docker.calls[-1][-1], "tuned")

    # The default checkpoint is the one saved last that export accepts.
    def test_the_newest_exportable_checkpoint(self):
        weights = {"adapter": True, "config": True, "safetensors": True}
        entry = lambda path, modified, **extra: {"path": path, "modified": modified, "step": 5, "tuner": "lora",  # noqa: E731
                                                 "adapter": True, "weights": weights, "plugins": False,
                                                 "model": "/models/qwen", **extra}
        found = [entry("o/checkpoint-9", 1.0), entry("o/checkpoint-5", 2.0), entry("o/checkpoint-7", 3.0, model="hub/x")]
        with patch("loaf.training.checkpoints", return_value=found):
            self.assertEqual(training.newest_checkpoint(self.root, "loaf-v2")["path"], "o/checkpoint-5")
        with patch("loaf.training.checkpoints", return_value=found[2:]), \
                self.assertRaisesRegex(training.TrainingError, "no checkpoint that can be exported"):
            training.newest_checkpoint(self.root, "loaf-v2")

    def test_a_failing_worker_is_reported(self):
        self.docker.failing = {"export.py"}
        with self.assertRaisesRegex(training.TrainingError, "Export failed with exit status 3"):
            self.export()

    # The worker's output is kept for the failure message (its tail) and streamed only with -v.
    def test_the_worker_output_is_captured_and_its_tail_shown_on_failure(self):
        seen = []
        def noisy(command, **options):
            result = self.docker(command, **options)
            if any(str(part).endswith("export.py") for part in command):
                seen.append(options)
                lines = "\n".join(f"progress {number}" for number in range(100))
                return subprocess.CompletedProcess(command, 3 if self.docker.failing else 0, stdout=lines.encode())
            return result

        with patch("loaf.training.subprocess.run", noisy):
            self.export()
            training.export_gguf(self.root, "loaf-v2", self.cpu, CHECKPOINT, "tuned:latest", {}, dry_run=False, verbose=1)
            self.docker.failing = {"export.py"}
            with self.assertRaises(training.TrainingError) as raised:
                self.export()
        self.assertEqual(seen[0].get("stderr"), subprocess.STDOUT)
        self.assertNotIn("stdout", seen[1])
        message = str(raised.exception)
        self.assertIn("progress 99", message)
        self.assertNotIn("progress 50", message)

    # The worker mounts only its pending folder, which loaf creates empty, after it removed stale pending folders.
    def test_the_pending_folder_is_prepared_and_stale_ones_are_removed(self):
        self.export()
        prepare = next(call for call in self.docker.calls if any("mkdir -- " in str(part) for part in call))
        self.assertIn(".pending-*", prepare[-3])
        self.assertIn('rm -rf -- "$1"; mkdir -- "$1"', prepare[-3])
        self.assertEqual(prepare[-1], ".pending-tuned")
        self.assertLess(self.docker.calls.index(prepare), self.docker.calls.index(self.docker.scripts()[0]))

    # A matching manifest records the effective template; the worker does not run again unless it still fits.
    def pending_manifest(self, checkpoint=CHECKPOINT, quantization="Q8_0", template="qwen3", args_template="qwen3"):
        return {"checkpoint": {"path": checkpoint, "args": {"template": args_template}},
                "gguf": {"file": "model.gguf", "size": 7, "sha256": "a" * 64},
                "quantization": quantization, "template": template}

    def test_an_export_with_a_manifest_but_no_import_resumes_with_the_import(self):
        path = "/runs/exports/.pending-tuned/export-manifest.json"
        self.docker.existing.add(path)
        self.docker.files[path] = json.dumps(self.pending_manifest()).encode()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.export()[0], ".pending-tuned")
        self.assertEqual(self.docker.scripts(), [])
        self.assertIn("only lacks its import", output.getvalue())
        # Naming the effective template explicitly matches the manifest too.
        self.docker.calls.clear()
        self.export(options={"template": "qwen3"})
        self.assertEqual(self.docker.scripts(), [])
        # Another quantization or template, another checkpoint or an unreadable manifest exports again.
        for manifest, options in ((self.pending_manifest(), {"quantization": "Q4_K_M"}),
                                  (self.pending_manifest(), {"template": "qwen4"}),
                                  (self.pending_manifest(checkpoint="output/other"), {}),
                                  (self.pending_manifest(template="qwen3", args_template="qwen2"), {})):
            self.docker.files[path] = json.dumps(manifest).encode()
            self.docker.calls.clear()
            self.export(options=options)
            self.assertEqual(len(self.docker.scripts()), 1, (manifest, options))
        # A template override from the earlier export does not resume without the same override.
        self.docker.files[path] = json.dumps(self.pending_manifest(template="qwen3", args_template="qwen2")).encode()
        self.docker.calls.clear()
        self.export(options={"template": "qwen3"})
        self.assertEqual(self.docker.scripts(), [])
        # A failed check of the pending GGUF, checkpoint files or base model exports again.
        self.docker.files[path] = json.dumps(self.pending_manifest()).encode()
        self.docker.pending_ok = False
        self.docker.calls.clear()
        self.export()
        self.docker.pending_ok = True
        self.assertEqual(len(self.docker.scripts()), 1)
        # A manifest that cannot be read is no reason to resume.
        self.docker.files[path] = b"{"
        self.docker.calls.clear()
        self.export()
        self.assertEqual(len(self.docker.scripts()), 1)

    # A pending chat-import.json must still match the model that Ollama serves, or the existing model is refused.
    def test_a_pending_import_record_must_match_the_live_ollama_digest(self):
        path = "/runs/exports/.pending-tuned/export-manifest.json"
        record_path = "/runs/exports/.pending-tuned/chat-import.json"
        self.docker.existing.update({path, record_path, "tuned:latest"})
        self.docker.files[path] = json.dumps(self.pending_manifest()).encode()
        self.docker.replies = {"iterdir": b"[]",
                               "import glob, hashlib": json.dumps({"tuned:latest": "d" * 64}).encode()}
        record = {"chat": "tuned:latest", "gguf_sha256": "a" * 64, "ollama_digest": "b" * 64}
        self.docker.files[record_path] = json.dumps(record).encode()
        with self.assertRaisesRegex(training.TrainingError, "not the model of an earlier export"):
            self.export()
        self.assertEqual(self.docker.scripts(), [])
        self.docker.files[record_path] = json.dumps({**record, "ollama_digest": "d" * 64}).encode()
        self.docker.calls.clear()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.export()[0], ".pending-tuned")
        self.assertEqual(self.docker.scripts(), [])

    # A kept worker folder is removed unless the worker finished: only a finished one can resume.
    def test_an_unfinished_export_is_discarded_but_a_finished_one_kept(self):
        training.discard_unfinished(self.root, "loaf-v2", ".pending-tuned")
        script = self.docker.calls[-1]
        self.assertIn('test -f "$1/export-manifest.json" || rm -rf -- "$1"', script[-3])

    def test_dry_runs_start_no_docker(self):
        with redirect_stdout(io.StringIO()) as output:
            name, command = self.export(dry_run=True, options={"template": "qwen3"})
        self.assertEqual(self.docker.calls, [])
        self.assertIn("export.py output/v0-20261212-101010/checkpoint-50 --quantization Q8_0 --template qwen3",
                      output.getvalue())

    def test_the_import_is_recorded_next_to_the_manifest(self):
        self.docker.files["/runs/exports/tuned/export-manifest.json"] = json.dumps(MANIFEST).encode()
        self.docker.replies["api/tags"] = json.dumps({"tuned:latest": "d" * 64}).encode()
        record = training.record_import(self.root, "loaf-v2", "tuned", "tuned:latest", "ollama-id")
        self.assertEqual((record["chat"], record["gguf_sha256"], record["ollama_digest"]),
                         ("tuned:latest", "a" * 64, "d" * 64))
        self.docker.replies["api/tags"] = b"{}"
        with self.assertRaisesRegex(training.TrainingError, "does not list tuned:latest"):
            training.record_import(self.root, "loaf-v2", "tuned", "tuned:latest", "ollama-id")
        self.assertEqual(json.loads(self.docker.files["/runs/exports/tuned/chat-import.json"])["chat"], "tuned:latest")


# EXP-3, EXP-4
class PendingExportTests(unittest.TestCase):
    """The volume-side check of a pending export verifies its manifest against the GGUF, checkpoint and base model."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.runs, self.models = self.root / "runs", self.root / "models"
        self.ui = self.runs / "ui"
        self.pending = self.runs / "exports/.pending-tuned"
        self.checkpoint = "output/checkpoint-5"
        checkpoint = self.ui / self.checkpoint
        checkpoint.mkdir(parents=True)
        self.pending.mkdir(parents=True)
        base = self.models / "qwen"
        base.mkdir(parents=True)
        (base / "w.bin").write_bytes(b"weights")
        identity = {"source": "hf.co/x", "revision": "r", "origin": None,
                    "files": {"w.bin": {"size": 7, "sha256": hashlib.sha256(b"weights").hexdigest()}}}
        (base / "loaf-model.json").write_text(json.dumps(identity))
        arguments = {"model": "/models/qwen", "model_type": "qwen3", "template": "qwen3"}
        (checkpoint / "args.json").write_text(json.dumps(arguments))
        (checkpoint / "adapter_model.safetensors").write_bytes(b"adapter")
        files = {path.name: {"size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                 for path in sorted(checkpoint.iterdir()) if path.is_file()}
        (self.pending / "model.gguf").write_bytes(b"GGUF")
        self.manifest = {
            "checkpoint": {"path": self.checkpoint, "args": arguments, "files": files},
            "base": {"name": "qwen", "source": identity["source"], "revision": identity["revision"],
                     "origin": identity["origin"], "loaf_model_json_sha256": self.sha(base / "loaf-model.json")},
            "gguf": {"file": "model.gguf", "size": 4, "sha256": self.sha(self.pending / "model.gguf")},
            "quantization": "Q8_0", "template": "qwen3"}
        self.write_manifest()

    def sha(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def write_manifest(self):
        (self.pending / "export-manifest.json").write_text(json.dumps(self.manifest))

    def check(self, options=None):
        result = subprocess.run(
            [sys.executable, "-I", "-c", training.PENDING_SCRIPT, str(self.runs), str(self.models), ".pending-tuned",
             self.checkpoint, json.dumps(options or {"quantization": "Q8_0", "template": None})],
            capture_output=True, text=True)
        return result.returncode

    def test_a_matching_pending_export_is_accepted(self):
        self.assertEqual(self.check(), 0)
        # The template override of the earlier export only resumes with the same effective template.
        self.manifest["checkpoint"]["args"]["template"] = "qwen2"
        self.write_manifest()
        self.assertEqual(self.check(), 1)
        self.assertEqual(self.check({"quantization": "Q8_0", "template": "qwen3"}), 0)

    def test_a_missing_or_corrupt_gguf_is_refused(self):
        (self.pending / "model.gguf").unlink()
        self.assertEqual(self.check(), 1)
        (self.pending / "model.gguf").write_bytes(b"BAD!")
        self.assertEqual(self.check(), 1)

    def test_changed_checkpoint_files_or_base_model_are_refused(self):
        (self.ui / self.checkpoint / "adapter_model.safetensors").write_bytes(b"newer")
        self.assertEqual(self.check(), 1)
        (self.ui / self.checkpoint / "adapter_model.safetensors").write_bytes(b"adapter")
        (self.ui / self.checkpoint / "extra.safetensors").write_bytes(b"extra")
        self.assertEqual(self.check(), 1)
        (self.ui / self.checkpoint / "extra.safetensors").unlink()
        identity = json.loads((self.models / "qwen/loaf-model.json").read_text())
        identity["revision"] = "changed"
        (self.models / "qwen/loaf-model.json").write_text(json.dumps(identity))
        self.assertEqual(self.check(), 1)


# EXP-3, EXP-5
class FinishExportTests(unittest.TestCase):
    """finish_export replaces the old folder crash-safely and is idempotent after an interrupted run."""

    def script(self):
        captured = []
        with patch("loaf.training.change_exports", side_effect=lambda *args, **kwargs: captured.append(args)):
            self.assertEqual(training.finish_export(Path("."), "loaf-v2", ".pending-tuned"), "tuned")
        _, _, script, pending, name = captured[0]
        self.assertEqual((pending, name), (".pending-tuned", "tuned"))
        return script

    def run_script(self, exports, script):
        return subprocess.run(["sh", "-ec", script, "sh", ".pending-tuned", "tuned"], cwd=exports,
                              capture_output=True, text=True)

    def test_old_and_pending_folders_are_replaced_crash_safely(self):
        script = self.script()
        states = {
            "old and pending": ({"tuned": "old", ".pending-tuned": "new"}, "new"),
            "pending only": ({".pending-tuned": "new"}, "new"),
            "old moved aside": ({".old-tuned": "old", ".pending-tuned": "new"}, "new"),
            "pending already moved": ({"tuned": "new", ".old-tuned": "old"}, "new"),
            "stale old folder": ({"tuned": "old", ".old-tuned": "stale", ".pending-tuned": "new"}, "new"),
            "orphaned old folder": ({".old-tuned": "old"}, "old"),
        }
        for label, (state, expected) in states.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                exports = Path(folder)
                for name, marker in state.items():
                    (exports / name).mkdir()
                    (exports / name / "marker").write_text(marker)
                result = self.run_script(exports, script)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((exports / "tuned/marker").read_text(), expected)
                self.assertEqual(sorted(path.name for path in exports.iterdir()), ["tuned"])

    def test_no_export_and_no_pending_is_an_error(self):
        script = self.script()
        with tempfile.TemporaryDirectory() as folder:
            result = self.run_script(Path(folder), script)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No export folder", result.stderr)


class VolumeCheckTests(unittest.TestCase):
    # A Docker failure, such as a missing helper image, is reported instead of read as a missing file.
    def test_docker_failure_is_not_a_missing_file(self):
        failed = subprocess.CompletedProcess([], 125, stderr="Unable to find image 'loaf/ollama-offline:x'\n")
        with mock.patch.object(training.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(training.TrainingError, "Unable to find image"):
                training.volume_has(Path("."), "loaf", "loaf-models-research", "/models", "/models/tiny/loaf-model.json")
        # Docker's closing usage hint does not hide the cause (seen in the author-test rehearsal, 2026-12-18).
        missing = subprocess.CompletedProcess([], 125, stderr="docker: Error response from daemon: No such image: "
                                                             "loaf/ollama-offline:x.\nSee 'docker run --help'.\n")
        with mock.patch.object(training.subprocess, "run", return_value=missing):
            with self.assertRaisesRegex(training.TrainingError, "No such image: loaf/ollama-offline:x"):
                training.volume_has(Path("."), "loaf", "v", "/m", "/m/x")
        for code, expected in ((0, True), (1, False)):
            with mock.patch.object(training.subprocess, "run", return_value=subprocess.CompletedProcess([], code)):
                self.assertIs(training.volume_has(Path("."), "loaf", "v", "/m", "/m/x"), expected)


# EXP-7, EXP-8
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
                      "chat-import.json": {"chat": "tuned:latest", "gguf_sha256": "a" * 64, "ollama_digest": "a" * 64}, "measurement": self.MEASUREMENT}
        self.serve("a" * 64)
        self.docker.replies["NetworkSettings.Networks"] = self.NETWORKS.encode()
        patcher = patch("loaf.training.subprocess.run", self.docker)
        patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self, digest, entry=None):
        self.docker.replies["import json, pathlib"] = json.dumps([entry or self.entry]).encode()
        self.docker.replies["import glob, hashlib"] = json.dumps({"tuned:latest": digest}).encode()
        self.docker.replies["api/tags"] = json.dumps({"tuned:latest": digest}).encode()

    def measure(self, dataset="qa.jsonl", options=None, container="ollama-id", dry_run=False, settings=None):
        return training.measure_export(Path("."), "loaf-v2", settings or self.settings, [self.layer], "tuned", dataset,
                                       options or {}, container, dry_run=dry_run)

    def test_the_worker_sees_only_the_dataset_the_export_folder_and_the_llm_network(self):
        command = training.measure_command("loaf-v2", "tuned", self.layer / "research/datasets/qa.jsonl", "general_mcq", 5)
        text = " ".join(map(str, command))
        for expected in ("--network loaf-v2_research-llm", "--user 1000:1000", "--read-only", "--cap-drop ALL",
                         "no-new-privileges:true", "--tmpfs /tmp", "--pull never",
                         f"type=bind,src={(self.layer / 'research/datasets/qa.jsonl').resolve()},dst=/dataset/qa.jsonl,readonly",
                         "type=volume,src=loaf-v2-models-training,dst=/exports,volume-subpath=exports/tuned "
                         "--entrypoint python3 loaf/swift:v2 /opt/loaf-swift/measure.py /dataset/qa.jsonl --type general_mcq "
                         "--limit 5"):
            self.assertIn(expected, text)
        for absent in ("--gpus", "models-research", "dst=/ui", "-v ", "--network none"):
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

    # A model that Ollama replaced during the run may not be the one that was scored: the result is removed.
    def test_a_model_replaced_during_the_run_discards_the_measurement(self):
        def replace_during_measurement(command, **options):
            result = self.docker(command, **options)
            if any(str(part).endswith("measure.py") for part in command):
                self.serve("b" * 64)
            return result

        with patch("loaf.training.subprocess.run", replace_during_measurement), \
                self.assertRaisesRegex(training.TrainingError, "changed during the measurement, which is discarded"):
            self.measure()
        removal = self.docker.calls[-1]
        self.assertIn("rm -rf", removal[-3])
        self.assertIn("measure-*", removal[-3])
        self.assertEqual(removal[-1], "tuned")
        # The digest that did not change keeps the result.
        self.docker.calls.clear()
        self.serve("a" * 64)
        self.assertEqual(self.measure()["score"], 0.25)
        self.assertFalse([call for call in self.docker.calls if any("rm -rf" in str(part) for part in call)])

    # The worker's output is captured for the failure message, and streamed with -v.
    def test_the_measurement_output_is_captured_unless_verbose(self):
        seen = []
        def recording(command, **options):
            seen.append(options)
            return self.docker(command, **options)

        with patch("loaf.training.subprocess.run", recording):
            self.measure()
            training.measure_export(Path("."), "loaf-v2", self.settings, [self.layer], "tuned", "qa.jsonl", {},
                                    "ollama-id", dry_run=False, verbose=1)
        worker = [options for options in seen if options.get("stderr") == subprocess.STDOUT]
        self.assertEqual(len(worker), 1)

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

    def test_the_worker_refuses_records_without_the_fields_of_their_format(self):
        """Chat messages would score 0 against an empty target, so the worker names the first unusable line."""
        import importlib.util
        swift = DATA / "docker/swift"
        sys.path.insert(0, str(swift))
        self.addCleanup(sys.path.remove, str(swift))
        spec = importlib.util.spec_from_file_location("loaf_swift_measure_test", swift / "measure.py")
        measure = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(measure)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "data.jsonl"

        def kind(lines, requested=None):
            path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
            return measure.dataset_type(path, requested)

        qa, mcq = {"question": "Q?", "answer": "A."}, {"question": "Q?", "A": "x", "B": "y", "answer": "A"}
        self.assertEqual(kind([qa, qa]), "general_qa")
        for record in ({"query": "Q?", "response": "A."}, {"question": "Q?", "response": "A."},
                       {"messages": [{"role": "user", "content": "Q?"}], "answer": "A."}):
            self.assertEqual(kind([record]), "general_qa")
        self.assertEqual(kind([mcq]), "general_mcq")
        self.assertEqual(kind([mcq], "general_qa"), "general_qa")
        chat = {"messages": [{"role": "user", "content": "Q?"}, {"role": "assistant", "content": "A."}]}
        for lines, requested, message in (([qa, chat], None, "line 2 lacks answer or response of the general_qa format"),
                                          ([qa], "general_mcq", "line 1 lacks A, B of the general_mcq format"),
                                          ([], None, "holds no JSON lines")):
            with self.subTest(message=message), self.assertRaises(SystemExit) as raised:
                kind(lines, requested)
            self.assertIn(message, str(raised.exception))


class RunningOllamaTests(unittest.TestCase):
    """Whether Ollama has a chat model is read from its volume, also while it serves."""
    LISTING = b"NAME            ID      SIZE    MODIFIED\ntuned:latest    abc     1 MB    now\nother:v2        def     1 MB    now\n"

    def test_without_ollama_the_volume_is_read(self):
        docker = FakeDocker(existing={"tuned:latest"})
        with patch("loaf.training.subprocess.run", docker):
            self.assertTrue(training.chat_exists(Path("."), "loaf-v2", "tuned:latest"))
            self.assertFalse(training.chat_exists(Path("."), "loaf-v2", "tuned:v2"))
        self.assertTrue(all(call[:2] == ["docker", "run"] for call in docker.calls))

    # Ollama prefers its current manifest links; the legacy document is a downgrade anchor with another digest.
    def test_the_volume_digest_reads_the_same_manifest_as_the_http_api(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            current = root / "manifests-v2/ollama.com/library/tuned/135m"
            latest = root / "manifests-v2/ollama.com/library/tuned/latest"
            anchor = root / "manifests/registry.ollama.ai/library/tuned/135m"
            older = root / "manifests/registry.ollama.ai/library/other/v1"
            for path, content in ((current, b"current manifest"), (latest, b"latest manifest"),
                                  (anchor, b"downgrade anchor"), (older, b"legacy manifest")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            script = training.DIGEST_SCRIPT.replace("/ollama/models/", str(root) + "/")
            result = subprocess.run([sys.executable, "-I", "-c", script, "tuned:135m", "tuned", "other:v1"],
                                    capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {
            "tuned:135m": hashlib.sha256(b"current manifest").hexdigest(),
            "tuned": hashlib.sha256(b"latest manifest").hexdigest(),
            "other:v1": hashlib.sha256(b"legacy manifest").hexdigest(),
        })

    def test_the_served_check_asks_the_http_api_of_a_running_ollama(self):
        entries = [{"name": name, "export-manifest.json": MANIFEST,
                    "chat-import.json": {"chat": f"{name}:latest", "gguf_sha256": "a" * 64, "ollama_digest": "a" * 64}}
                   for name in ("a", "b", "c")]
        docker = FakeDocker(existing={"/runs/exports"})
        docker.replies = {"import json, pathlib": json.dumps(entries).encode(),
                          "api/tags": json.dumps({"a:latest": "a" * 64, "b:latest": "c" * 64}).encode()}
        with patch("loaf.training.subprocess.run", docker):
            found = training.outputs(Path("."), "loaf", container="ollama-id")
        self.assertEqual([(entry["name"], entry["served"]) for entry in found], [("a", True), ("b", False), ("c", False)])
        query, = [call for call in docker.calls if call[:2] == ["docker", "exec"]]
        self.assertEqual(query[2:5], ["ollama-id", "python3", "-c"])
        self.assertNotIn("ollama show", " ".join(map(str, query)))
        # The Ollama volume is not opened in this branch.
        self.assertFalse([call for call in docker.calls if "loaf-models:/ollama" in " ".join(call)])

    def test_a_running_ollama_decides_whether_a_chat_exists(self):
        docker = FakeDocker()
        docker.replies = {"api/tags": json.dumps({"tuned:latest": "a" * 64}).encode()}
        with patch("loaf.training.subprocess.run", docker):
            self.assertTrue(training.chat_exists(Path("."), "loaf", "tuned:latest", "ollama-id"))
            self.assertFalse(training.chat_exists(Path("."), "loaf", "tuned:v2", "ollama-id"))
        self.assertTrue(all(call[:2] == ["docker", "exec"] for call in docker.calls))


# EXP-6
class ListTests(unittest.TestCase):
    def test_exports_show_checkpoint_chat_sha_and_whether_ollama_serves_them(self):
        served = {"name": "a", "export-manifest.json": MANIFEST, "served": True,
                  "chat-import.json": {"chat": "a:latest", "gguf_sha256": "a" * 64, "ollama_digest": "a" * 64}}
        replaced = {**served, "name": "b", "served": False}
        bare = {"name": "c", "export-manifest.json": MANIFEST, "served": False}
        broken = {"name": "d"}
        lines = training.describe_outputs([served, replaced, bare, broken])
        self.assertIn(f"checkpoint {CHECKPOINT}  chat a:latest  GGUF {'a' * 12}  served by Ollama", lines[0])
        self.assertTrue(lines[1].endswith("not served by Ollama"))
        self.assertIn("chat not imported", lines[2])
        self.assertNotIn("served", lines[2].replace("not imported", ""))
        self.assertIn("incomplete", lines[3])

    # The list names what the web UI's model field takes; unfinished folders and datasets in the Hub cache are no models.
    def test_research_models_show_their_path_or_hugging_face_name(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, manifest in (("qwen", {"source": "hf.co/Qwen/Q", "revision": "a" * 40}),
                                   ("own", {"source": "path", "origin": "/data/own"})):
                (root / name).mkdir()
                (root / name / "loaf-model.json").write_text(json.dumps(manifest))
            (root / "unfinished").mkdir()
            (root / "hub/models--Org--My-Model/snapshots/1").mkdir(parents=True)
            (root / "hub/models--Org--My-Model/snapshots/1/config.json").touch()
            (root / "hub/models--Org--Partial").mkdir()
            (root / "hub/datasets--Org--Data/snapshots/1").mkdir(parents=True)
            script = training.MODELS_SCRIPT.replace('Path("/models")', f"Path({folder!r})")
            result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, check=True)
        self.assertEqual(training.describe_models(json.loads(result.stdout)), [
            "  /models/own  from /data/own", "  /models/qwen  from hf.co/Qwen/Q",
            "  Org/My-Model  downloaded in Luntu; research export refuses its checkpoints"])

    def test_outputs_compare_the_live_digest_with_the_exported_one(self):
        docker = FakeDocker(existing={"/runs/exports"})
        entries = [{"name": "a", "export-manifest.json": MANIFEST,
                    "chat-import.json": {"chat": "a:latest", "gguf_sha256": "a" * 64, "ollama_digest": "a" * 64}},
                   {"name": "b", "export-manifest.json": MANIFEST,
                    "chat-import.json": {"chat": "b:latest", "gguf_sha256": "a" * 64, "ollama_digest": "a" * 64}}]
        docker.replies = {"import json, pathlib": json.dumps(entries).encode(),
                          "import glob, hashlib": json.dumps({"a:latest": "a" * 64, "b:latest": "c" * 64}).encode()}
        with patch("loaf.training.subprocess.run", docker):
            found = training.outputs(Path("."), "loaf")
        self.assertEqual([(entry["name"], entry["served"]) for entry in found], [("a", True), ("b", False)])
        self.assertIn("/runs/exports", training.LIST_SCRIPT)


class CheckpointListTests(unittest.TestCase):
    """loaf research list names the checkpoints below ui/ with the facts that choose one to export (EXP-6)."""

    def run_script(self, root):
        result = subprocess.run([sys.executable, "-I", "-c", training.CHECKPOINT_SCRIPT, str(root)],
                                capture_output=True, text=True, check=True)
        return {entry["path"]: entry for entry in json.loads(result.stdout)}

    def checkpoint(self, root, path, state, arguments=None, files=("adapter_config.json",)):
        folder = root / path
        folder.mkdir(parents=True)
        for name in files:
            (folder / name).write_text("{}")
        if arguments is not None:
            (folder / "args.json").write_text(json.dumps(arguments))
            (folder.parent / "args.json").write_text(json.dumps(arguments))
        (folder / "trainer_state.json").write_text(state if isinstance(state, str) else json.dumps(state))

    def test_the_script_reads_step_loss_scores_tuner_and_base_model(self):
        lora = {"model": "/models/qwen", "tuner_type": "lora"}
        history = [{"loss": 2.5, "step": 10}, {"test_general_qa": 0.25, "step": 10},
                   {"loss": 0.75, "step": 20}, {"test_general_qa": 0.5, "step": 20}]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for step in (10, 20):
                self.checkpoint(root, f"output/v0-1/checkpoint-{step}", {"global_step": step, "log_history": [
                    entry for entry in history if entry["step"] <= step]}, lora)
            self.checkpoint(root, "output/v1-2/checkpoint-5", {"global_step": 5, "log_history": []}, None, ("config.json",))
            # Not checkpoints: no trainer state, or a checkpoint name inside a run's eval/ folder.
            (root / "output/v0-1/checkpoint-30").mkdir()
            (root / "output/v0-1/eval/checkpoint-40").mkdir(parents=True)
            (root / "output/v0-1/eval/checkpoint-40/trainer_state.json").write_text("{}")
            # A free-text output folder named runs/ outside a run folder is searched, six levels deep.
            self.checkpoint(root, "runs/a/b/c/v0-3/checkpoint-1", {"global_step": 1}, lora)
            # Luntu's layout: luntu/ACCOUNT/PROJECT/RUN/ with MS-SWIFT's version folder and, in older layouts, a model folder.
            self.checkpoint(root, "luntu/alice/pcb/run-1/v0-4/checkpoint-7", {"global_step": 7}, lora)
            self.checkpoint(root, "luntu/alice/pcb/run-2/qwen/v0-5/checkpoint-8", {"global_step": 8}, lora)
            found = self.run_script(root)
            digest = hashlib.sha256((root / "output/v0-1/checkpoint-20/trainer_state.json").read_bytes()).hexdigest()
        self.assertEqual(set(found), {"output/v0-1/checkpoint-10", "output/v0-1/checkpoint-20", "output/v1-2/checkpoint-5",
                                      "runs/a/b/c/v0-3/checkpoint-1", "luntu/alice/pcb/run-1/v0-4/checkpoint-7",
                                      "luntu/alice/pcb/run-2/qwen/v0-5/checkpoint-8"})
        self.assertEqual(found["output/v0-1/checkpoint-20"],
                         {"path": "output/v0-1/checkpoint-20", "step": 20, "tuner": "lora", "adapter": True,
                          "weights": {"adapter": False, "config": False, "safetensors": False}, "plugins": False,
                          "model": "/models/qwen", "loss": 0.75, "scores": {"test_general_qa": 0.5}, "scores_step": 20,
                          "eval_limit": None, "state_sha256": digest, "modified": mock.ANY})
        self.assertEqual(found["output/v0-1/checkpoint-10"]["scores"], {"test_general_qa": 0.25})
        self.assertEqual((found["output/v1-2/checkpoint-5"]["tuner"], found["output/v1-2/checkpoint-5"]["model"]),
                         (None, None))

    def test_the_script_survives_malformed_files(self):
        """One odd file must not hide the other checkpoints or the exports."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.checkpoint(root, "output/v0/checkpoint-1", "[1, 2]", ["not", "a", "dict"])
            self.checkpoint(root, "output/v0/checkpoint-2", "{broken", {"tuner_type": 3})
            self.checkpoint(root, "output/v0/checkpoint-3", {"global_step": "3", "log_history": [
                "text", {"loss": "high"}, {"test_general_qa": "good", "test_general_mcq": 0.5, "step": 2}]},
                {"model": "/models/qwen", "train_type": "lora"})
            found = self.run_script(root)
            # Web UI accounts can write anything: deep nesting, odd types, huge or non-finite numbers, a FIFO that
            # would block a reader, a link, a state too large to parse.
            self.checkpoint(root, "output/v1/checkpoint-1", "[" * 100000, {"model": "/models/qwen"})
            self.checkpoint(root, "output/v1/checkpoint-2", {"global_step": 1, "log_history": 5})
            self.checkpoint(root, "output/v1/checkpoint-3", '{"global_step": 1e400, "log_history": [{"loss": 1' + "0" * 400
                            + '}, {"loss": NaN}, {"test_a": Infinity, "test_b": 0.5, "step": 1}]}')
            fifo = root / "output/v1/checkpoint-4"
            fifo.mkdir()
            os.mkfifo(fifo / "trainer_state.json")
            linked = root / "output/v1/checkpoint-5"
            linked.mkdir()
            (linked / "trainer_state.json").symlink_to(root / "output/v0/checkpoint-3/trainer_state.json")
            self.checkpoint(root, "output/v1/checkpoint-6", '{"global_step": 6, "log_history": [' + ",".join(
                ['{"loss": 1.0, "step": 1}'] * 1000000) + "]}")
            found = self.run_script(root)
        self.assertEqual(len(found), 9)
        self.assertEqual(found["output/v0/checkpoint-1"]["step"], None)
        self.assertEqual(found["output/v0/checkpoint-2"]["tuner"], None)
        third = found["output/v0/checkpoint-3"]
        self.assertEqual((third["step"], third["loss"], third["scores"], third["scores_step"], third["tuner"]),
                         (None, None, {"test_general_mcq": 0.5}, 2, "lora"))
        self.assertEqual((found["output/v1/checkpoint-1"]["step"], found["output/v1/checkpoint-2"]["loss"]), (None, None))
        odd = found["output/v1/checkpoint-3"]
        self.assertEqual((odd["step"], odd["loss"], odd["scores"]), (None, None, {"test_b": 0.5}))
        self.assertEqual([found[f"output/v1/checkpoint-{step}"]["state_sha256"] for step in (4, 5)], [None, None])
        # Too large to parse, but hashed whole, so that the export's SHA-256 still matches.
        large = found["output/v1/checkpoint-6"]
        self.assertEqual(large["step"], None)
        self.assertRegex(large["state_sha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(all(line.startswith("  output/") for line in training.describe_checkpoints(list(found.values()), [])))

    def test_the_lines_sort_naturally_name_exports_and_mark_what_export_refuses(self):
        def entry(path, step, tuner="lora", **extra):
            return {"path": path, "step": step, "tuner": tuner, "adapter": True, "plugins": False,
                    "weights": {"adapter": True, "config": True, "safetensors": True}, "model": "/models/qwen",
                    "loss": None, "scores": {}, "scores_step": None, "eval_limit": None, "state_sha256": "s", **extra}
        found = [entry("output/v10-2/checkpoint-5", 5), entry("output/v2-1/checkpoint-100", 100, loss=0.25,
                                                               scores={"test_general_qa": 0.9}, scores_step=90,
                                                               eval_limit=30),
                 entry("output/v2-1/checkpoint-20", 20)]
        docker = FakeDocker(existing={"/runs/ui"})
        docker.replies = {"trainer_state.json": json.dumps(found).encode()}
        with patch("loaf.training.subprocess.run", docker):
            ordered = training.checkpoints(Path("."), "loaf")
        self.assertEqual([item["path"] for item in ordered],
                         ["output/v2-1/checkpoint-20", "output/v2-1/checkpoint-100", "output/v10-2/checkpoint-5"])
        # Digits that str.isdigit accepts but int does not, such as superscripts, sort as text.
        docker.replies = {"trainer_state.json": json.dumps([entry("1\u00b2/checkpoint-5", 5), entry("12/checkpoint-1", 1)]).encode()}
        with patch("loaf.training.subprocess.run", docker):
            self.assertEqual(len(training.checkpoints(Path("."), "loaf")), 2)
        manifest = {"checkpoint": {"path": "output/v2-1/checkpoint-100",
                                   "files": {"trainer_state.json": {"sha256": "s"}}}}
        exports = [{"name": "tuned", "export-manifest.json": manifest},
                   {"name": "older", "export-manifest.json": {"checkpoint": {**manifest["checkpoint"], "files": {
                       "trainer_state.json": {"sha256": "other"}}}}},
                   {"name": "broken"}, {"name": "legacy", "export-manifest.json": {"checkpoint": {
                       "path": "output/v2-1/checkpoint-20"}}}]
        lines = training.describe_checkpoints(ordered, exports)
        self.assertEqual(lines[:2], [
            "  output/v2-1/checkpoint-20  LoRA  base /models/qwen  step 20  exported as legacy",
            "  output/v2-1/checkpoint-100  LoRA  base /models/qwen  step 100  loss 0.2500  test_general_qa 0.9000  "
            "(scored at step 90)  (eval_limit 30)  exported as tuned  exported as older (trainer state changed since the export)"])
        # The export worker's refusals (export.py), in its order.
        none = {"adapter": False, "config": False, "safetensors": False}
        cases = ((("o/checkpoint-1", "full"), {"adapter": False}, "full"),
                 (("o/checkpoint-1", "vera"), {}, "not exportable: vera"),
                 (("o/checkpoint-1", None), {}, "not exportable: no tuner in args.json"),
                 (("o/checkpoint-1", "lora"), {"adapter": False}, "not exportable: lora"),
                 (("o x/checkpoint-1", "lora"), {}, "not exportable: path"),
                 (("o/checkpoint-1", "lora"), {"plugins": True}, "not exportable: external plugins"),
                 (("o/checkpoint-1", "lora"), {"model": "Qwen/Qwen2.5"}, "not exportable: base model not /models/NAME"),
                 (("o/checkpoint-1", "lora"), {"model": "/models/a/b"}, "not exportable: base model not /models/NAME"),
                 (("o/checkpoint-1", "lora"), {"model": None}, "not exportable: base model not /models/NAME"),
                 (("o/checkpoint-1", "lora"), {"weights": none}, "not exportable: no adapter_model.safetensors"),
                 (("o/checkpoint-1", "full"), {"weights": {**none, "safetensors": True}},
                  "not exportable: no safetensors and config.json"))
        for (path, tuner), extra, expected in cases:
            with self.subTest(expected=expected, extra=extra):
                self.assertEqual(training.checkpoint_kind(entry(path, 1, tuner, **extra)), expected)
        # Operator text is bounded: a long key or folder name is cut.
        long = training.describe_checkpoints([entry("o/" + "x" * 500 + "/checkpoint-1", 1,
                                                    scores={"test_" + "y" * 500: 1.0}, scores_step=1)], [])[0]
        self.assertLess(len(long), 400)
        # Folder names come from web UI operators: no control characters reach the terminal.
        odd = [entry("output/\x1b[2Jv0/checkpoint-20", 20)]
        self.assertEqual(training.describe_checkpoints(odd, []), ["  output/?[2Jv0/checkpoint-20  not exportable: path  base /models/qwen  step 20"])

    def test_a_volume_without_ui_has_no_checkpoints(self):
        docker = FakeDocker()
        with patch("loaf.training.subprocess.run", docker):
            self.assertEqual(training.checkpoints(Path("."), "loaf"), [])
        self.assertFalse([call for call in docker.calls if "python3" in call])


# EXP-1, EXP-5, EXP-9, RUI-3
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

    def test_empty_lists_name_the_next_command_of_the_selected_namespace(self):
        with patch("loaf.cli.running_ollama", return_value=None), \
                patch("loaf.training.outputs", return_value=[]), patch("loaf.training.checkpoints", return_value=[]), \
                patch("loaf.training.research_models", return_value=[]):
            code, output, _ = self.invoke("research", "list")
        self.assertEqual(code, 0)
        self.assertIn("Checkpoints (loaf-v2-models-training, ui/)", output)
        lines = output.splitlines()
        self.assertRegex(lines[1], r"none: name one in models.ini, then .*--namespace v2 download models$")
        self.assertRegex(lines[3], r"none: train in Luntu \(.*--namespace v2 research ui-account NAME, "
                                   r"then .*--namespace v2 run research\)$")
        self.assertRegex(lines[5], r"none: .*--namespace v2 research export CHECKPOINT --as NAME$")

    # Operands and options are checked before any Docker call.
    def test_arguments_are_checked_before_docker(self):
        for arguments, message in (
            (("research", "train", "tiny", "data"), "invalid research command"),
            (("research", "evaluate", "tiny", "data"), "invalid research command"),
            (("research", "compare", "ev", "chat"), "invalid research command"),
            (("research", "export"), "requires --as"),
            (("research", "export", "a", "b"), "research export takes [CHECKPOINT]"),
            (("research", "export", "run1"), "requires --as"),
            (("research", "export", "r", "--as", "x", "--name", "y"), "unrecognized arguments: --name"),
            (("research", "list", "--template", "qwen3"), "--template is not supported by research list"),
            (("research", "ui-account", "bob", "--quantization", "Q8_0"), "--quantization is not supported"),
            (("research", "export", "r", "--as", "x", "--quantization", "Q3"), "invalid choice"),
            (("research", "list", "--dry-run"), "Omit --dry-run"),
            (("research", "keep", "tuned"), "research keep takes NAME VERSION"),
            (("research", "keep", "tuned", "v1", "--dry-run"), "has no preview"),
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

    # The dry run prints the worker command, the registration command and the API plan, and needs no Docker.
    def test_dry_runs_print_the_commands(self):
        with patch("loaf.training.subprocess.run") as run:
            code, output, _ = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned", "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn(f"export.py {CHECKPOINT} --quantization Q8_0", output)
            self.assertIn("volume-subpath=ui,readonly", output)
            for expected in ("register.py", "--network loaf-v2_research-llm", "LOAF_LUNTU_EXPORT_NAME=tuned:latest",
                             "volume-subpath=exports/.pending-tuned", "/api/blobs/sha256:", "/api/create",
                             "chat serving keeps running"):
                self.assertIn(expected, output)
            self.assertNotIn("offline import", output)
            self.assertNotIn("stops the serving profile", output)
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

    # The export converts in the worker and registers through Ollama's HTTP API while chat serving keeps running.
    def test_export_registers_through_the_api_while_serving_keeps_running(self):
        with patch("loaf.cli.running_ollama", return_value="ollama-id"), \
                patch("loaf.training.require_llm_network") as network, \
                patch("loaf.training.export_gguf", return_value=(".pending-tuned", [])) as export, \
                patch("loaf.training.register_export", return_value={"chat": "tuned:latest"}) as register, \
                patch("loaf.training.finish_export", return_value="tuned") as finish, \
                patch("loaf.training.download_output") as download, \
                patch("loaf.training.record_import") as record, \
                patch("loaf.cli.models_command") as imported:
            code, output, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 0, errors)
        self.assertEqual(network.call_args.args, (self.project, "loaf-v2", "ollama-id"))
        self.assertEqual(export.call_args.args[4], "tuned:latest")
        self.assertEqual(export.call_args.kwargs["container"], "ollama-id")
        self.assertEqual(register.call_args.args, (self.project, "loaf-v2", ".pending-tuned", "tuned:latest"))
        self.assertEqual(register.call_args.kwargs["container"], "ollama-id")
        finish.assert_called_once()
        imported.assert_not_called()
        download.assert_not_called()
        record.assert_not_called()
        self.assertIn("tuned:latest is ready in Open WebUI", output)
        self.assertNotIn("The offline serving profile", output)
        self.assertNotIn("No serving profile ran", output)
        self.assertFalse(hasattr(training, "register_running"))

    # Export requires a running Ollama on the research-llm network before conversion starts.
    def test_export_requires_running_ollama_on_the_llm_network(self):
        with patch("loaf.cli.running_ollama", return_value=None), \
                patch("loaf.training.export_gguf") as export:
            code, _, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 1)
        self.assertIn("No serving Ollama runs", errors)
        self.assertIn("loaf run", errors)
        export.assert_not_called()
        inspect = subprocess.CompletedProcess([], 0, stdout='{"bridge": {}}')
        with patch("loaf.cli.running_ollama", return_value="ollama-id"), \
                patch("loaf.training.subprocess.run", return_value=inspect), \
                patch("loaf.training.export_gguf") as export:
            code, _, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 1)
        self.assertIn("not on the network loaf-v2_research-llm", errors)
        export.assert_not_called()

    # One outer lock covers the worker, the registration and the rename; the registration takes no lock of its own.
    def test_export_holds_one_lock_for_the_worker_registration_and_rename(self):
        events = []

        class Lock:
            def __init__(self, path):
                events.append(("lock", path.name))

            def __enter__(self):
                events.append("enter")

            def __exit__(self, *exc):
                events.append("exit")

        def step(name, result=None):
            return lambda *a, **k: (events.append(name), result)[1]

        with patch("loaf.cli.project_lock", Lock), \
                patch("loaf.cli.running_ollama", return_value="ollama-id"), \
                patch("loaf.training.require_llm_network", side_effect=step("network")), \
                patch("loaf.training.export_gguf", side_effect=step("worker", (".pending-tuned", []))), \
                patch("loaf.training.register_export", side_effect=step("register", {})) as register, \
                patch("loaf.cli.models_command") as imported, \
                patch("loaf.training.finish_export", side_effect=step("finish", "tuned")):
            code, _, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 0, errors)
        imported.assert_not_called()
        self.assertNotIn("lock", register.call_args.kwargs)
        self.assertEqual(events[0][0], "lock")
        self.assertEqual(events[1:], ["enter", "network", "worker", "register", "finish", "exit"])

    # A dry run takes no lock; a measurement holds the lock for its worker.
    def test_measure_runs_under_the_lock_and_a_dry_run_does_not(self):
        locks = []
        with patch("loaf.cli.project_lock", side_effect=lambda path: (locks.append(path), nullcontext())[1]), \
                patch("loaf.cli.running_ollama", return_value="ollama-id"), \
                patch("loaf.training.measure_export", return_value=None) as measured:
            self.invoke("research", "measure", "tuned", "--dataset", "qa.jsonl", "--dry-run")
            self.assertEqual(locks, [])
            self.invoke("research", "measure", "tuned", "--dataset", "qa.jsonl")
        self.assertEqual(len(locks), 1)
        self.assertFalse(measured.call_args.kwargs["dry_run"])

    # A failed registration finishes nothing and keeps a finished pending export for the retry.
    def test_a_failed_registration_finishes_nothing(self):
        with patch("loaf.cli.running_ollama", return_value="ollama-id"), \
                patch("loaf.training.require_llm_network"), \
                patch("loaf.training.export_gguf", return_value=(".pending-tuned", [])), \
                patch("loaf.training.discard_unfinished") as discard, \
                patch("loaf.training.finish_export") as finish, \
                patch("loaf.training.register_export",
                      side_effect=training.TrainingError("registration failed")) as register, \
                patch("loaf.training.record_import") as record, \
                patch("loaf.cli.models_command") as imported:
            code, _, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
        self.assertEqual(code, 1)
        self.assertIn("registration failed", errors)
        register.assert_called_once()
        finish.assert_not_called()
        record.assert_not_called()
        imported.assert_not_called()
        discard.assert_called_once()

    # A failure after the model was created keeps the pending export usable, and a retry with the same name succeeds.
    def test_export_retries_after_failures_once_the_model_exists(self):
        real_finish = training.finish_export
        for stage, message in (("register_before_model", "registration failed"),
                               ("register_after_model", "recording failed"),
                               ("finish_export", "saving failed")):
            with self.subTest(stage=stage):
                docker = FakeDocker(existing={f"/runs/ui/{CHECKPOINT}/args.json", "/runs/exports"})
                docker.replies = {"iterdir": b"[]", "api/tags": b"{}"}
                manifest = {"checkpoint": {"path": CHECKPOINT, "args": {"template": "qwen3"}},
                            "gguf": {"file": "model.gguf", "size": 4, "sha256": "a" * 64},
                            "quantization": "Q8_0", "template": "qwen3"}
                pending = "/runs/exports/.pending-tuned"
                pending_record = f"{pending}/chat-import.json"

                def work(command, **options):
                    result = docker(command, **options)
                    if any(str(part).endswith("/opt/loaf-swift/export.py") for part in command):
                        docker.existing.update({f"{pending}/export-manifest.json", f"{pending}/model.gguf"})
                        docker.files[f"{pending}/export-manifest.json"] = json.dumps(manifest).encode()
                    return result

                counts = {"register": 0, "finish": 0}

                def registration(*args, **kwargs):
                    counts["register"] += 1
                    first = counts["register"] == 1
                    if stage == "register_before_model" and first:
                        raise training.TrainingError(message)
                    docker.existing.add("tuned:latest")
                    docker.replies["api/tags"] = json.dumps({"tuned:latest": "d" * 64}).encode()
                    record = {"chat": "tuned:latest", "gguf_sha256": "a" * 64, "size": 4,
                              "ollama_digest": "d" * 64}
                    docker.files[pending_record] = json.dumps(record).encode()
                    docker.existing.add(pending_record)
                    if stage == "register_after_model" and first:
                        raise training.TrainingError(message)
                    return {"chat": "tuned:latest"}

                def finish(*args, **kwargs):
                    counts["finish"] += 1
                    if stage == "finish_export" and counts["finish"] == 1:
                        raise training.TrainingError(message)
                    return real_finish(*args, **kwargs)

                with patch("loaf.cli.project_lock", lambda path: nullcontext()), \
                        patch("loaf.cli.running_ollama", return_value="ollama-id"), \
                        patch("loaf.training.require_llm_network"), \
                        patch("loaf.training.subprocess.run", work), \
                        patch("loaf.training.register_export", side_effect=registration), \
                        patch("loaf.training.finish_export", side_effect=finish):
                    code, _, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
                    self.assertEqual(code, 1)
                    self.assertIn(message, errors)
                    self.assertIn(f"{pending}/export-manifest.json", docker.existing)
                    self.assertTrue(any('test -f "$1/export-manifest.json" || rm -rf -- "$1"' in
                                        " ".join(map(str, call)) for call in docker.calls))
                    worker_calls = len(docker.scripts())
                    code, output, errors = self.invoke("research", "export", CHECKPOINT, "--as", "Tuned")
                    self.assertEqual(code, 0, errors)
                    self.assertIn("tuned:latest is ready in Open WebUI", output)
                    self.assertEqual(len(docker.scripts()), worker_calls)
                    self.assertEqual(counts["register"], 2)
                    self.assertEqual(counts["finish"], 2 if stage == "finish_export" else 1)

    # loaf run research needs a research service set to manual or true, and the UI is one.
    def test_run_research_starts_the_manual_ui_only(self):
        self.write("[research.ui]\nenabled = manual\nport = 7900\n")
        accounts = self.project / "config/secrets/research-ui-accounts.secret"
        code, output, errors = self.invoke("run", "research", "--dry-run")
        self.assertEqual(code, 0, errors)
        self.assertIn("Would create the Luntu account admin", output)
        self.assertFalse(accounts.exists())
        # Without accounts, starting Luntu creates admin with a printed password.
        with redirect_stdout(io.StringIO()) as printed:
            training.ensure_accounts(accounts)
        self.assertIn("Password: ", printed.getvalue())
        self.assertEqual(list(training.read_accounts(accounts)), ["admin"])
        self.assertEqual(list(training.read_passwords(accounts)), ["admin"])
        with patch("loaf.cli.docker_query", return_value=""):
            self.assertEqual(self.invoke("research", "ui-account", "operator")[0], 0)
        training.ensure_accounts(accounts)
        self.assertEqual(sorted(training.read_accounts(accounts)), ["admin", "operator"])
        code, output, _ = self.invoke("run", "research", "--dry-run", "-vv")
        self.assertEqual(code, 0)
        up = next(line for line in output.splitlines() if " up " in line)
        self.assertTrue(up.endswith("luntu-runner research-ui research-ui-gate"), up)
        self.assertIn(f"LOAF_RESEARCH_UI_SIGNING_KEY_FILE={self.project}/config/secrets/research-ui-signing.secret", output)
        self.assertIn(f"LOAF_RESEARCH_UI_RUNNER_KEY_FILE={self.project}/config/secrets/research-ui-runner.secret", output)
        self.assertIn("LOAF_RESEARCH_UI_PORT", output)
        self.assertIn(f"LOAF_RESEARCH_UI_ACCOUNTS_FILE={self.project}/config/secrets/research-ui-accounts.secret", output)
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
        self.assertTrue(down.endswith(" rm --stop --force luntu-runner research-ui research-ui-gate"), down)


    # research ui-account manages the gate's accounts file and restarts only a running gate.
    def test_ui_accounts_are_created_reset_and_removed(self):
        accounts = self.project / "config/secrets/research-ui-accounts.secret"
        with patch("loaf.cli.docker_query", return_value="") as query, patch("loaf.cli.Compose.execute") as execute:
            code, output, _ = self.invoke("research", "ui-account", "alice")
            self.assertEqual(code, 0)
            first = output.split("Password: ")[1].split()[0]
            self.assertEqual(accounts.stat().st_mode & 0o777, 0o600)
            gate = training.gate_module()
            self.assertTrue(gate.verify_password(first, training.read_accounts(accounts)["alice"]))
            code, output, _ = self.invoke("research", "ui-account", "alice")
            self.assertIn("Replaced the password of the Luntu account alice", output)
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
        for arguments, message in ((("research", "ui-account", "Alice"), "not a valid Luntu account name"),
                                   (("research", "ui-account"), "research ui-account takes NAME"),
                                   (("research", "list", "--remove"), "--remove is only supported by research ui-account"),
                                   (("research", "ui-account", "x", "--dry-run"), "changes only the accounts file")):
            with self.subTest(arguments=arguments), patch("loaf.cli.docker_query", return_value=""):
                code, _, errors = self.invoke(*arguments)
                self.assertIn(code, (1, 2))
                self.assertIn(message, errors)


class SampleDatasetsTests(unittest.TestCase):
    """The settings layers' datasets reach samples/ of the research datasets volume, owned by Luntu's user, read-only (RUI-5, RUI-7)."""

    def layers(self, root):
        low, high = root / "low", root / "high"
        for layer, files in ((low, {"a.jsonl": "low", "b.jsonl": "low", "notes.txt": "x"}), (high, {"b.jsonl": "high"})):
            (layer / "research/datasets").mkdir(parents=True)
            for name, text in files.items():
                (layer / "research/datasets" / name).write_text(text)
        (low / "research/datasets/a.jsonl").chmod(0o600)
        return low, high

    # A higher layer's file takes the place of a lower one's, and each file is 0444 for Luntu's user in the stream.
    def test_the_stream_merges_the_layers(self):
        import io
        import tarfile

        with tempfile.TemporaryDirectory() as folder:
            data = training.samples_archive(self.layers(Path(folder)))
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            members = {member.name: (archive.extractfile(member).read().decode(), member.mode, member.uid, member.gid)
                       for member in archive}
        self.assertEqual(members, {"a.jsonl": ("low", 0o444, 1000, 1000), "b.jsonl": ("high", 0o444, 1000, 1000)})

    # Answers the helper's digest probe, the worker listing and the copy; calls records the copies.
    def fake_docker(self, stored="", workers="", copies=None):
        def docker(command, **options):
            if "cat" in command and "--entrypoint" in command:
                return mock.Mock(returncode=0 if stored else 1, stdout=stored)
            if command[:2] == ["docker", "ps"]:
                return mock.Mock(returncode=0, stdout=workers)
            copies.append((command, options.get("input")))
            return mock.Mock(returncode=0, stdout=b"")
        return docker

    # One disposable container without a network gets the stream; samples/ is replaced only after the new one is whole.
    def test_the_copy_runs_in_a_helper_container(self):
        calls = []
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(training.subprocess, "run", self.fake_docker(copies=calls)), \
                mock.patch("loaf.transfer.ensure_compose_volume") as ensure:
            layers = self.layers(Path(folder))
            training.copy_samples(Path(folder), "loaf-v2", layers, online=False)
            training.copy_samples(Path(folder), "loaf-v2", layers, online=True)
            expected = training.samples_archive(layers)
            digest = training.samples_digest(layers)
        offline, online = calls
        command, stream = offline
        self.assertEqual(ensure.call_args_list[0].args[1:], ("loaf-v2", "research-datasets"))
        self.assertEqual(stream, expected)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertIn("loaf-v2-research-datasets:/datasets", command)
        script = command[command.index("-c") + 1]
        self.assertLess(script.index("tar -xf"), script.index("mv .samples-new samples"))
        self.assertIn("chmod 0555 .samples-new", script)
        self.assertIn(f"echo {digest} > .samples.sha256", script)
        # tar and chmod change the mode of files that Luntu's user owns, which needs FOWNER next to CHOWN.
        self.assertIn("FOWNER", command)
        self.assertNotIn("hub", script)
        self.assertIn("mkdir -p hub", online[0][command.index("-c") + 1])

    # Unchanged files leave samples/ alone, so a running worker keeps its mount; a changed file replaces it.
    def test_unchanged_samples_are_not_replaced(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("loaf.transfer.ensure_compose_volume"):
            layers = self.layers(Path(folder))
            digest = training.samples_digest(layers)
            calls = []
            with mock.patch.object(training.subprocess, "run", self.fake_docker(stored=digest + "\n", copies=calls)):
                training.copy_samples(Path(folder), "loaf-v2", layers, online=True)
            script = calls[0][0][calls[0][0].index("-c") + 1]
            self.assertNotIn("samples", script.replace(".samples.sha256", ""))
            self.assertNotIn("rm -rf", script)
            self.assertEqual(calls[0][1], b"")
            self.assertIn("mkdir -p hub", script)
            (layers[1] / "research/datasets/b.jsonl").write_text("changed")
            self.assertNotEqual(training.samples_digest(layers), digest)
            calls.clear()
            with mock.patch.object(training.subprocess, "run", self.fake_docker(stored=digest, copies=calls)):
                training.copy_samples(Path(folder), "loaf-v2", layers, online=False)
            self.assertIn("mv .samples-new samples", calls[0][0][calls[0][0].index("-c") + 1])

    # While a worker of the deployment runs, changed samples wait with a warning and the folder is not touched.
    def test_changed_samples_wait_for_running_workers(self):
        import contextlib
        import io

        calls = []
        errors = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, mock.patch("loaf.transfer.ensure_compose_volume"), \
                contextlib.redirect_stderr(errors), mock.patch.object(
                    training.subprocess, "run", self.fake_docker(stored="old", workers="charming_curie\n", copies=calls)):
            training.copy_samples(Path(folder), "loaf-v2", self.layers(Path(folder)), online=False)
        self.assertIn("1 training worker(s) run", errors.getvalue())
        self.assertNotIn("rm -rf", calls[0][0][calls[0][0].index("-c") + 1])
        self.assertEqual(calls[0][1], b"")

    # The export and measurement workers carry the namespace label that loaf docker lists.
    def test_research_workers_carry_the_namespace_label(self):
        for command in (training.worker_command("loaf-v2", "luntu/a/p/r/checkpoint-5", ".pending-x", "Q8_0", None),
                        training.measure_command("loaf-v2", "x", Path("qa.jsonl"), None, None)):
            self.assertIn("loaf.luntu.namespace=loaf-v2", command)
            self.assertEqual(command[command.index("loaf.luntu.namespace=loaf-v2") - 1], "--label")

    # A failing helper stops the start before anything else changes, with the container's message.
    def test_a_failed_copy_is_reported(self):
        failed = mock.Mock(returncode=1, stderr=b"no space left")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(training.subprocess, "run", return_value=failed), \
                mock.patch("loaf.transfer.ensure_compose_volume"):
            with self.assertRaisesRegex(training.TrainingError, "(?s)Copying the sample datasets failed.*no space left"):
                training.copy_samples(Path(folder), "loaf-v2", (Path(folder),), online=False)


class GateTests(unittest.TestCase):
    """The sign-in gate's own logic; the forwarding itself runs in the live web UI check (RUI-2, RUI-3)."""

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
        # Hand-edited hashes that match the format but that scrypt cannot use stop the gate at start, not a sign-in.
        salt = stored.split("$")[4]
        broken = (stored.replace("scrypt$1024$", "scrypt$1000$"), stored.replace(f"${salt}$", "$abc$"),
                  stored.replace("$8$1$", "$0$1$"))
        for value in broken:
            self.assertFalse(self.gate.verify_password("secret", value))
        for text in ("alice\n", f"Alice:{stored}\n", f"alice:{stored}\nalice:{stored}\n", "alice:md5$x\n",
                     *(f"alice:{value}\n" for value in broken)):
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
        # The signed account headers are the gate's; test_luntu_gate checks them.
        forwarded = self.gate.forwarded_headers(headers, "alice", b"k" * 32)
        self.assertEqual({name: value for name, value in forwarded.items() if not name.startswith("X-Loaf-")},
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


# BAK-4
class BackupTypeTests(unittest.TestCase):
    # The training volume is a portable archive type that default backups save only with training on.
    def test_the_type_exists_and_follows_the_setting(self):
        self.assertIn("models-training", transfer.TYPES)
        self.assertIn("models-training", transfer.PORTABLE_TYPES)
        # Luntu's datasets and state have archive types of their own; only the datasets are portable (RST-5).
        self.assertEqual(transfer.MANAGED_VOLUMES["models-training"], {"models-training": "data"})
        self.assertEqual(transfer.MANAGED_VOLUMES["research-datasets"], {"research-datasets": "data"})
        self.assertEqual(transfer.MANAGED_VOLUMES["luntu"], {"luntu": "data"})
        self.assertIn("research-datasets", transfer.PORTABLE_TYPES)
        self.assertNotIn("luntu", transfer.PORTABLE_TYPES)
        self.assertEqual([kind for kind in transfer.ALIASES["volumes"] if kind in ("research-datasets", "luntu")],
                         ["research-datasets", "luntu"])
        self.assertIn("models-training", transfer.ALIASES["volumes"])
        with tempfile.TemporaryDirectory() as folder:
            wanted = dict(terminal=False, mcpo_enabled=False, insight_enabled=False)
            # The shipped defaults leave the training volume out, even when the worker is on.
            shipped = config.Settings()
            off = transfer.default_export_types(Path(folder), shipped, training_enabled=True, **wanted)
            listed = dataclasses.replace(shipped, default_volumes_included=(*shipped.default_volumes_included,
                                                                            "models-training"))
            on = transfer.default_export_types(Path(folder), listed, training_enabled=True, **wanted)
            disabled = transfer.default_export_types(Path(folder), listed, training_enabled=False, **wanted)
        self.assertNotIn("models-training", off)
        self.assertIn("models-training", on)
        self.assertNotIn("models-training", disabled)
        self.assertNotIn("models-training", transfer.expand_types(["volumes"]))
        self.assertIn("models-training", transfer.expand_types(["volumes"], training_available=True))
        self.assertEqual(transfer.expand_types(["models-training"]), ("models-training",))


if __name__ == "__main__":
    unittest.main()
