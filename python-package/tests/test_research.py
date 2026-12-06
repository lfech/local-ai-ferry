# tests/test_research.py - Live model research: settings, plans, the runner hook, the dispatcher and the controller.
"""Fast checks of the research hook, dispatcher, controller and launcher integration without Docker."""

from contextlib import redirect_stderr, redirect_stdout
import base64
import gzip
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import dataclasses
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import urllib.error
import urllib.request

from loaf import cli, config, insight, research
from tests import DATA, ROOT, StockDefaultsTestCase

RESEARCH = DATA / "docker/research"
OLLAMA = DATA / "docker/ollama"


# Load a module from an explicit file path under a chosen name.
def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# The controller's modules import each other by name, as in their image; the names leave sys.modules again.
gguf = load("gguf", RESEARCH / "gguf.py")
collector = load("loaf_research_collector_test", RESEARCH / "collector.py")
otlp = load("otlp", RESEARCH / "otlp.py")
account = load("account", RESEARCH / "account.py")
controller = load("controller", RESEARCH / "controller.py")
client = load("client", RESEARCH / "client.py")
for _name in ("gguf", "otlp", "account", "controller", "client"):
    sys.modules.pop(_name)
dispatcher = load("loaf_research_dispatcher_test", OLLAMA / "research-dispatcher.py")

# Shared fixtures from the repository's research configuration.
RECIPE = json.loads((ROOT / "config/research/recipes/stories15m-moe-shakespeare.json").read_text())
EXPERIMENT = json.loads((ROOT / "config/research/experiments/adapter-margin.json").read_text())


# Construct a minimal GGUF file for the reader and validator tests.
def gguf_file(path: Path, metadata: dict, tensors: dict[str, tuple[int, ...]], kind: int = 0,
              data: dict[str, bytes] | None = None) -> Path:
    """Write a GGUF file with string and uint32 metadata and tensors of one type, zeros unless data names them."""
    # Length-prefix a string the way the GGUF format stores it.
    def text(value: str) -> bytes:
        encoded = value.encode()
        return struct.pack("<Q", len(encoded)) + encoded

    # One tensor type fixes the block layout used below.
    block_bytes, block_values = gguf.FLOAT_TYPES[kind][1:3]
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(metadata))
    # Metadata values are either length-prefixed strings or plain uint32 integers.
    for key, value in metadata.items():
        out += text(key) + (struct.pack("<I", 8) + text(value) if isinstance(value, str)
                            else struct.pack("<II", 4, value))

    # Tensor descriptors come first; their aligned payload follows.
    payload = b""
    for name, shape in tensors.items():
        count = 1
        for size in shape:
            count *= size
        values = (data or {}).get(name, bytes(count // block_values * block_bytes))
        out += text(name) + struct.pack("<I", len(shape)) + b"".join(struct.pack("<Q", size) for size in shape)
        out += struct.pack("<IQ", kind, len(payload))
        payload += values + bytes(-len(values) % 32)
    path.write_bytes(out + bytes(-len(out) % 32) + payload)
    return path


# Configuration parsing, service selection and secret generation.
class SettingsTests(StockDefaultsTestCase):
    # Write a config.ini into a temporary project and load it.
    def load(self, text: str) -> config.Settings:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "config.ini").write_text(text)
            return config.load(Path(folder))

    # Valid settings normalize; malformed recipes, modes, ports and sections raise.
    def test_research_settings_parse_and_reject_invalid_values(self):
        settings = self.load("[research]\nenabled = true\nrecipes = a, b.c\n"
                             "[research.controller]\nenabled = true\n"
                             "[insight.langfuse]\nenabled = manual\nport = 3201\n")

        self.assertEqual(settings.research_enabled, "true")
        self.assertEqual(settings.research_recipes, ("a", "b.c"))
        self.assertEqual((settings.research_controller_enabled, settings.insight_langfuse_enabled,
                          settings.insight_openlit_enabled, settings.insight_telemetry_enabled),
                         ("true", "manual", "false", "false"))
        variables = settings.compose_variables()
        self.assertEqual((variables["LOAF_RESEARCH_ENABLE"], variables["LOAF_INSIGHT_LANGFUSE_PORT"]),
                         ("true", "3201"))

        for text in ("[research]\nrecipes = A", "[research]\nrecipes = a, a", "[research.controller]\nport = 3102",
                     "[research.controller]\nenabled = sometimes", "[insight.telemetry]\nretry_seconds = 2",
                     "[insight.openlit]\nport = 70000", "[research.unknown]\nenabled = true"):
            with self.subTest(text=text), self.assertRaises(config.ConfigError):
                self.load(text + "\n")

    # The research master switch gates the controller; each insight section selects its own service.
    def test_the_master_switch_and_each_services_mode_select_the_services(self):
        settings = self.load("[research]\nenabled = true\n[research.controller]\nenabled = true\n"
                             "[insight.telemetry]\nenabled = manual\n[insight.langfuse]\nenabled = manual\n")
        self.assertEqual(insight.services(settings, "true"), (research.SERVICE,))
        manual = insight.services(settings, "manual")
        self.assertEqual(manual[-1], insight.COLLECTOR)
        self.assertTrue(set(insight.COMPONENT["langfuse"].services) <= set(manual))
        self.assertNotIn("insight-openlit", insight.services(settings, "true", "manual"))

        # The master switch turns the controller and the research parts off; the insight services stay.
        off = dataclasses.replace(settings, research_enabled="false")
        self.assertEqual(insight.services(off, "true"), ())
        self.assertEqual(insight.services(off, "manual"), manual)
        self.assertEqual((research.compose_files(off), research.backup_types(off)), ((), ()))
        self.assertTrue(insight.active(off))
        # The collector still runs in the research image, but without the controller's endpoints.
        self.assertIn("loaf/research:latest", insight.images(off, "loaf"))
        with tempfile.TemporaryDirectory() as folder:
            alone = insight.compose_variables(off, Path(folder))
        self.assertEqual((alone["LOAF_RESEARCH_OTLP_ENDPOINT"], alone["LOAF_RESEARCH_SCORES_ENDPOINT"]), ("", ""))
        self.assertEqual(alone["LOAF_INSIGHT_TELEMETRY_LANGFUSE"], "http://insight-langfuse:3000/api/public/otel")
        nothing = dataclasses.replace(off, insight_telemetry_enabled="false", insight_langfuse_enabled="false")
        self.assertFalse(insight.active(nothing))
        self.assertEqual((insight.images(nothing, "loaf"), insight.builders(nothing)), ((), ()))
        self.assertEqual(insight.images(settings, "loaf-v2")[0], "loaf/research:v2")
        self.assertIn("loaf/insight-langfuse:v2", insight.images(settings, "loaf-v2"))
        self.assertNotIn("loaf/insight-openlit:v2", insight.images(settings, "loaf-v2"))
        self.assertIn("insight-langfuse", insight.builders(settings))
        with tempfile.TemporaryDirectory() as folder:
            variables = insight.compose_variables(settings, Path(folder))
        self.assertEqual(variables["LOAF_RESEARCH_OTLP_ENDPOINT"], insight.COLLECTOR_URL)
        self.assertEqual(variables["LOAF_RESEARCH_SCORES_ENDPOINT"], insight.SCORES_URL)
        self.assertEqual(variables["LOAF_INSIGHT_TELEMETRY_LANGFUSE"], "http://insight-langfuse:3000/api/public/otel")
        self.assertEqual(variables["LOAF_INSIGHT_TELEMETRY_OPENLIT"], "")
        self.assertEqual(Path(variables["LOAF_INSIGHT_LANGFUSE_SECRET_FILE"]).name, "insight-langfuse.env")
        self.assertEqual(variables["LOAF_INSIGHT_LANGFUSE_URL"], "http://localhost:3200")
        self.assertEqual(research.backup_types(settings), ("research",))
        self.assertEqual(insight.backup_types(settings), ("insight-langfuse",))
        self.assertEqual(insight.describe_modes(settings),
                         "research true; controller true, telemetry manual, openlit false, langfuse manual")
        self.assertIsNone(insight.problem(settings))

        lonely = dataclasses.replace(settings, insight_langfuse_enabled="false")
        self.assertIn("enable [insight.langfuse], [insight.openlit] or both", insight.problem(lonely))

        clash = dataclasses.replace(settings, insight_openlit_enabled="true", insight_openlit_port=3200)
        self.assertIn("different ports", insight.problem(clash))

    # With the master set to manual, the controller waits but the hooks stay available; insight follows its own.
    def test_the_master_manual_mode_holds_the_controller_back(self):
        settings = self.load("[research]\nenabled = manual\n[research.controller]\nenabled = true\n"
                             "[insight.langfuse]\nenabled = true\n[insight.openlit]\nenabled = false\n")
        self.assertTrue(research.active(settings))
        self.assertEqual(insight.services(settings, "true"), insight.COMPONENT["langfuse"].services)
        self.assertEqual(insight.mode(settings, "controller"), "manual")
        self.assertEqual(insight.mode(settings, "langfuse"), "true")
        self.assertEqual(insight.mode(settings, "openlit"), "false")
        self.assertEqual(insight.services(settings, "manual"), insight.COMPONENT["controller"].services)
        self.assertEqual(insight.describe_modes(settings),
                         "research manual; controller manual, telemetry false, openlit false, langfuse true")

        # The Ollama hook and dispatcher stay on, so loaf run research can reach them.
        self.assertEqual(settings.compose_variables()["LOAF_RESEARCH_ENABLE"], "true")
        self.assertTrue(research.compose_files(settings))

    # Generated secrets are complete, random and validated on read; existing files win.
    def test_service_secrets_are_random_complete_and_checked(self):
        langfuse = dict(line.split("=", 1) for line in insight.new_secrets("langfuse").splitlines())
        self.assertEqual(langfuse["POSTGRES_PASSWORD"], langfuse["DATABASE_PASSWORD"])
        self.assertTrue(langfuse["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"].startswith("pk-lf-"))
        self.assertEqual(len(langfuse["ENCRYPTION_KEY"]), 64)
        self.assertNotEqual(langfuse, dict(line.split("=", 1) for line in insight.new_secrets("langfuse").splitlines()))
        openlit = dict(line.split("=", 1) for line in insight.new_secrets("openlit").splitlines())
        self.assertEqual(openlit["CLICKHOUSE_PASSWORD"], openlit["INIT_DB_PASSWORD"])
        self.assertNotIn(openlit["LOAF_OPENLIT_ADMIN_PASSWORD"], (openlit["INIT_DB_PASSWORD"], openlit["NEXTAUTH_SECRET"]))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insight-openlit.env"
            path.write_text("".join(f"{key}={value}\n" for key, value in openlit.items()))
            self.assertEqual(insight.read_secrets(path, "openlit"), openlit)
            for text in ("CLICKHOUSE_PASSWORD=\n", "NEXTAUTH_SECRET=has space\n", "NODE_OPTIONS=unexpected\n"):
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(config.ConfigError):
                    insight.read_secrets(path, "openlit")
            with self.assertRaises(FileNotFoundError):
                insight.read_secrets(Path(folder) / "missing", "openlit")
            from loaf import setup
            target = Path(folder) / "secrets/insight-langfuse.env"
            with redirect_stdout(io.StringIO()):
                setup.ensure_insight_secrets(target, "A=1\n", "Langfuse")
                setup.ensure_insight_secrets(target, "A=2\n", "Langfuse")
            # Never replaced: Langfuse's databases keep their first passwords.
            self.assertEqual((target.read_text(), target.stat().st_mode & 0o777), ("A=1\n", 0o600))

            # A file from before the OpenLIT administrator password still reads, and setup adds only that entry.
            earlier = {key: value for key, value in openlit.items() if key != "LOAF_OPENLIT_ADMIN_PASSWORD"}
            path.write_text("".join(f"{key}={value}\n" for key, value in earlier.items()))
            path.chmod(0o644)
            self.assertEqual(insight.read_secrets(path, "openlit"), earlier)
            with redirect_stdout(io.StringIO()) as output:
                self.assertIsNone(setup.ensure_insight_secrets(path, insight.new_secrets("openlit"), "OpenLIT",
                                                               added=insight.ADDED_SECRETS["openlit"]))
                self.assertEqual(setup.ensure_insight_secrets(path, insight.new_secrets("openlit"), "OpenLIT",
                                                              added=insight.ADDED_SECRETS["openlit"]), "kept")
            self.assertIn("Added LOAF_OPENLIT_ADMIN_PASSWORD", output.getvalue())
            completed = insight.read_secrets(path, "openlit")
            self.assertEqual({key: completed[key] for key in earlier}, earlier)
            self.assertRegex(completed["LOAF_OPENLIT_ADMIN_PASSWORD"], "^[0-9a-f]{48}$")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    # Overlay files follow the enabled sections and exist in the data directory.
    def test_overlays_follow_the_settings(self):
        self.assertEqual(research.compose_files(config.Settings(research_enabled="false")), ())
        settings = config.Settings(research_enabled="true", insight_telemetry_enabled="manual")
        names = [path.name for path in (*research.compose_files(settings), *insight.compose_files(settings))]
        self.assertEqual(names, ["compose.research.yml", "compose.insight-telemetry.yml"])
        self.assertEqual(insight.compose_files(config.Settings()), ())
        for name in names:
            self.assertTrue((DATA / name).is_file())


# CLI plan composition for research start, stop, restart and build.
class PlanTests(unittest.TestCase):
    # Flatten every planned step's arguments.
    def arguments(self, *args, **options):
        return [argument for step in cli.plan(*args, **options) for argument in step.arguments]

    # Serving starts only explicit research services and stops all of them.
    def test_serving_starts_only_the_services_set_to_true_and_stops_every_research_service(self):
        started = [argument for step in cli.plan("offline", insight_server=True) if "up" in step.arguments
                   for argument in step.arguments]

        self.assertNotIn(research.SERVICE, started)

        automatic = cli.plan("offline", insight_server=True, insight_start=(research.SERVICE,))
        up = next(step for step in automatic if step.arguments[:1] == ("up",))
        self.assertEqual(up.arguments[-1], research.SERVICE)
        self.assertIn(insight.PROFILE, up.profiles)
        stop_step = next(step for step in cli.plan("offline", insight_server=True)
                         if step.arguments[:1] == ("stop",))
        self.assertNotIn(research.SERVICE, stop_step.arguments)
        stopped = self.arguments("stop", serving="offline", insight_server=True)
        self.assertTrue(set(insight.ALL_SERVICES) <= set(stopped))
        self.assertNotIn(research.SERVICE, self.arguments("stop", serving="offline", insight_server=True,
                                                          stop_terminal=False))

        restart = cli.plan("restart", serving="offline", insight_server=True, insight_start=(research.SERVICE,))
        self.assertIn(research.SERVICE, next(step for step in restart if step.arguments[:1] == ("stop",)).arguments)
        self.assertEqual(next(step for step in restart if step.arguments[:1] == ("up",)).arguments[-1],
                         research.SERVICE)

        self.assertIn("insight-langfuse", self.arguments("build", insight_server=True,
                                                          insight_build=(research.SERVICE, "insight-langfuse")))
        self.assertNotIn(research.SERVICE, self.arguments("build", insight_server=False,
                                                          insight_build=(research.SERVICE,)))

    # The insight lifecycle never touches unrelated serving containers.
    def test_the_insight_lifecycle_never_touches_other_services(self):
        leftover, start = insight.lifecycle_steps("run", wait_timeout=60, start=(research.SERVICE,))
        self.assertEqual(leftover.arguments, ("down", *insight.ALL_SERVICES[:-1]))
        self.assertEqual(start.profiles, (insight.PROFILE,))
        self.assertIn("--no-deps", start.arguments)
        self.assertEqual(start.arguments[-1], research.SERVICE)
        self.assertIn("--force-recreate", insight.lifecycle_steps("restart", wait_timeout=0,
                                                                  start=(research.SERVICE,))[-1].arguments)
        everything, = insight.lifecycle_steps("run", wait_timeout=0, start=insight.ALL_SERVICES)
        self.assertEqual(everything.arguments[-len(insight.ALL_SERVICES):], insight.ALL_SERVICES)
        # A stop removes every service of the profile, also those whose section was turned off meanwhile.
        self.assertEqual(insight.lifecycle_steps("stop", wait_timeout=0)[0].arguments,
                         ("down", *insight.ALL_SERVICES))
        self.assertEqual(insight.lifecycle_steps("stop", wait_timeout=0, remove_containers=False)[0].arguments,
                         ("stop", *insight.ALL_SERVICES))

        check = research.dispatcher_check("online")
        self.assertEqual(check.profiles, ("online",))
        self.assertEqual(check.arguments[:3], ("exec", "-T", "ollama-connected"))


# CLI validation and dry-run output for the research commands.
class CliTests(StockDefaultsTestCase):
    # Each test gets a disposable project with research enabled.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/config.ini").write_text("[research]\nenabled = true\n")

    # Invoke the CLI against the test project.
    def invoke(self, *arguments):
        return cli.main(["--project-dir", str(self.project), *arguments])

    # Argument errors are reported before any Docker command runs.
    def test_commands_and_options_are_checked_before_docker(self):
        for arguments, message in (
            (("research",), "research requires a command"),
            (("research", "bogus"), "invalid research command"),
            (("research", "show"), "research show takes RUN"),
            (("research", "list", "extra"), "research list takes no arguments"),
            (("research", "list", "--wait"), "--wait is only supported"),
            (("research", "show", "x", "--output", "a"), "--output and --with-raw"),
            (("research", "list", "--dry-run"), "Omit --dry-run"),
            (("run", "elsewhere"), "offline, online or insight"),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors, \
                    self.assertRaises(SystemExit):
                self.invoke(*arguments)
            self.assertIn(message, errors.getvalue())

    # Dry runs preview only the controller and the full stop set.
    def test_run_insight_previews_only_the_controller(self):
        (self.project / "config/research.key").write_text("k" * 64)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("run", "insight", "--dry-run", "-vv"), 0)
        text = output.getvalue()
        self.assertIn("--no-deps", text)
        self.assertIn("compose.research.yml", text)
        self.assertNotIn("ollama-offline open-webui", text)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("stop", "insight", "--dry-run", "-vv"), 0)
        down = next(line for line in output.getvalue().splitlines() if " down " in line)
        self.assertTrue(down.endswith(" down " + " ".join(insight.ALL_SERVICES)), down)

    # Staging output is hidden unless verbose; the stage step itself stays visible.
    def test_download_hides_research_staging_output_without_verbose(self):
        # Simulate noisy staging output.
        def stage(*_args, **_kwargs):
            print("adapter download noise")

        for options, visible in (([], False), (["-v"], True)):
            with (self.subTest(options=options), patch.object(research, "stage", side_effect=stage),
                  patch.object(cli, "execute_plan"), redirect_stdout(io.StringIO()) as output):
                self.assertEqual(self.invoke(*options, "download", "research"), 0)
                text = output.getvalue()
                self.assertIn("Stage research recipes", text)
                self.assertEqual("adapter download noise" in text, visible)

    # Run insight starts every true or manual service and demands its secrets.
    def test_run_insight_starts_every_service_set_to_true_or_manual_with_its_secrets(self):
        (self.project / "config/research.key").write_text("k" * 64)
        (self.project / "config/config.ini").write_text(
            "[research]\nenabled = true\n[insight.telemetry]\nenabled = manual\n[insight.openlit]\nenabled = true\n")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("insight-openlit.env", errors.getvalue())
        self.assertIn("setup insight-key", errors.getvalue())
        (self.project / "config/insight-openlit.env").write_text(insight.new_secrets("openlit"))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("run", "insight", "--dry-run", "-vv"), 0)
        up = next(line for line in output.getvalue().splitlines() if " up " in line)
        self.assertTrue(up.endswith("insight-openlit-clickhouse insight-openlit insight-telemetry "
                                    "research-controller"), up)
        self.assertIn("compose.insight-telemetry.yml", up)
        (self.project / "config/config.ini").write_text("[research]\nenabled = true\n[insight.telemetry]\n"
                                                         "enabled = manual\n")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("[insight.telemetry] forwards to Langfuse and OpenLIT", errors.getvalue())

    # Without any enabled service, run insight names the settings to enable.
    def test_disabled_research_names_the_setting(self):
        (self.project / "config/config.ini").write_text("")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("[research] enabled = true", errors.getvalue())
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            self.invoke("download", "research", "--dry-run")
        self.assertIn("requires [research] enabled = true", errors.getvalue())

    # A missing research key stops the controller start with setup guidance.
    def test_a_missing_key_stops_the_controller_start(self):
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("Research key file is missing", errors.getvalue())
        self.assertIn("setup research-key", errors.getvalue())


# The runner hook wrapper with fixed paths redirected into a temporary directory.
class RunnerHookTests(unittest.TestCase):
    """The hook script, with its fixed paths pointed into a temporary directory."""

    # Run the hook with a fake llama-server and a temporary config tree.
    def run_hook(self, enabled: bool, *arguments: str, hooks: str | None = None) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            real = base / "real"
            real.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@"\n')
            real.chmod(0o755)
            (base / "config/runner").mkdir(parents=True)
            (base / "config/adapters").mkdir()
            adapter = "a" * 64 + ".gguf"
            (base / "config/adapters" / adapter).write_bytes(b"")
            if hooks is not None:
                (base / "config/runner" / ("1" * 64)).write_text(hooks.replace("ADAPTER", adapter))
            script = (OLLAMA / "research-runner").read_text().replace(
                "/usr/lib/ollama/llama-server-ollama", str(real)).replace("/research/config", str(base / "config"))
            result = subprocess.run(["bash", "-c", script, "research-runner", *arguments], capture_output=True,
                                    text=True, env={**os.environ, "LOAF_RESEARCH_ENABLE": str(enabled).lower()},
                                    check=True)
            return [line.replace(str(base), "BASE") for line in result.stdout.splitlines()]

    # Disabled research and discovery calls pass the original arguments through.
    def test_disabled_research_and_discovery_pass_through_unchanged(self):
        model = ("--model", "/ollama/models/blobs/sha256-" + "1" * 64, "--port", "1")
        self.assertEqual(self.run_hook(False, *model, hooks="ADAPTER\n"), list(model))
        self.assertEqual(self.run_hook(True, "--list-devices"), ["--list-devices"])

    # Enabled research preloads staged adapters at scale zero and adds metrics.
    def test_enabled_research_preloads_staged_adapters_at_scale_zero(self):
        model = ("--model", "/ollama/models/blobs/sha256-" + "1" * 64, "--port", "1")
        output = self.run_hook(True, *model, hooks="# comment\nADAPTER\n../escape.gguf\n")
        self.assertEqual(output[:4], list(model))
        self.assertEqual(output[4:], ["--metrics", "--lora-scaled", "BASE/config/adapters/" + "a" * 64 + ".gguf:0"])
        self.assertEqual(self.run_hook(True, *model)[4:], ["--metrics"])


# A stub llama-server that records completions and serves adapter props.
class FakeRunner(BaseHTTPRequestHandler):
    adapters = [{"id": 0, "path": f"/research/config/adapters/{'a' * 64}.gguf", "scale": 0.0}]
    received = []
    cache_n = 0

    # Keep the test output free of HTTP server logs.
    def log_message(self, *args):
        pass

    # Serve either the adapter list or build information.
    def do_GET(self):  # noqa: N802
        self.answer(self.adapters if self.path == "/lora-adapters" else {"build_info": "b1-test"})

    # Record a completion request and echo it back with the scripted timing.
    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeRunner.received.append((self.path, body))
        self.answer({"content": "", "echo": body, "timings": {"cache_n": self.cache_n}})

    # Send one JSON response with a matching Content-Length.
    def answer(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# The dispatcher's authentication, allowlisting and adapter mapping.
class DispatcherTests(unittest.TestCase):
    # Start a fake runner and the dispatcher, patching runner discovery.
    def setUp(self):
        self.runner = ThreadingHTTPServer(("127.0.0.1", 0), FakeRunner)
        threading.Thread(target=self.runner.serve_forever, daemon=True).start()
        self.addCleanup(self.runner.server_close)
        self.addCleanup(self.runner.shutdown)
        port = self.runner.server_address[1]
        self.target = {"id": "10-20", "port": port, "digest": "1" * 64, "research_adapters": []}
        dispatcher.Handler.key = b"k" * 32
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), dispatcher.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        patcher = patch.object(dispatcher, "runners", return_value=[self.target])
        patcher.start()
        self.addCleanup(patcher.stop)

    # Issue an authenticated dispatcher request and decode the JSON response.
    def call(self, method, path, body=None, key=b"k" * 32):
        import urllib.request
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.server_address[1]}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + key.decode()} if key else {})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    # Only the real runner process with the expected arguments is discovered.
    def test_runners_are_read_from_proc(self):
        with tempfile.TemporaryDirectory() as folder:
            proc = Path(folder)
            (proc / "stat").write_text("cpu 0\nbtime 1000\n")
            (proc / "42").mkdir()
            args = [dispatcher.REAL_RUNNER, "--model", "/ollama/models/blobs/sha256-" + "2" * 64, "--port", "4321",
                    "-np", "2", "-c", "512", "--lora-scaled", "/research/config/adapters/a.gguf:0"]
            (proc / "42/cmdline").write_bytes(b"\0".join(arg.encode() for arg in args) + b"\0")
            (proc / "42/stat").write_text("42 (llama server) S " + " ".join(["0"] * 18) + " 700 0")
            (proc / "43").mkdir()
            (proc / "43/cmdline").write_bytes(dispatcher.REAL_RUNNER.encode() + b"\0--list-devices\0")
            (proc / "43/stat").write_text("43 (x) S " + " ".join(["0"] * 20))
            with patch.object(dispatcher, "PROC", proc):
                found = dispatcher.runner(42)
                self.assertIsNone(dispatcher.runner(43))
        self.assertEqual(found["id"], "42-700")
        self.assertEqual((found["port"], found["digest"], found["parallel"], found["context"]),
                         (4321, "2" * 64, 2, 512))
        self.assertEqual(found["research_adapters"], ["/research/config/adapters/a.gguf"])

    # Health is public; other endpoints require the research key and an allowlist.
    def test_only_allowlisted_runner_endpoints_are_forwarded(self):
        self.assertEqual(self.call("GET", "/health", key=None)[0], 200)
        self.assertEqual(self.call("GET", "/v1/runners", key=None)[0], 401)
        self.assertEqual(self.call("GET", "/v1/runners", key=b"x" * 32)[0], 401)
        self.assertEqual(self.call("GET", "/v1/runners/10-20/props"), (200, {"build_info": "b1-test"}))
        self.assertEqual(self.call("POST", "/v1/runners/10-20/lora-adapters", [])[0], 403)
        self.assertEqual(self.call("POST", "/v1/runners/10-20/props", {})[0], 403)
        self.assertEqual(self.call("GET", "/v1/runners/99-1/props")[0], 410)

    # Every loaded adapter must appear in a selection exactly once with a valid scale.
    def test_adapter_selections_must_name_every_loaded_adapter(self):
        path = "/v1/runners/10-20/completion"
        for lora in ([], [{"id": 7, "scale": 1.0}], [{"id": 0, "scale": 1}, {"id": 0, "scale": 0}],
                     [{"id": 0, "scale": "1"}]):
            with self.subTest(lora=lora):
                self.assertEqual(self.call("POST", path, {"prompt": [1], "lora": lora})[0], 400)

        status, body = self.call("POST", path, {"prompt": [1], "stream": True, "lora": [{"id": 0, "scale": 1.0}]})
        self.assertEqual(status, 200)
        self.assertFalse(body["echo"]["stream"])
        self.assertFalse(body["echo"]["cache_prompt"])

    # Sha256 adapter names resolve to the runner's loaded adapter IDs.
    def test_adapters_named_by_sha256_resolve_to_the_runners_ids(self):
        path = "/v1/runners/10-20/completion"
        status, body = self.call("POST", path, {"prompt": [1], "adapters": {"a" * 64: 0.5}})
        self.assertEqual(status, 200)
        self.assertEqual(body["echo"]["lora"], [{"id": 0, "scale": 0.5}])
        self.assertNotIn("adapters", body["echo"])
        for adapters in ({}, {"b" * 64: 1.0}, {"a" * 64: 1.0, "b" * 64: 0.0}, {"a" * 64: "1"}, {"a" * 64: 9.0}):
            with self.subTest(adapters=adapters):
                self.assertEqual(self.call("POST", path, {"prompt": [1], "adapters": adapters})[0], 400)
        both = {"prompt": [1], "adapters": {"a" * 64: 1.0}, "lora": [{"id": 0, "scale": 1.0}]}
        self.assertEqual(self.call("POST", path, both)[0], 400)

    # A nonzero global scale or a reused prompt cache refuses the measurement.
    def test_a_nonzero_global_scale_or_a_reused_cache_refuses_the_measurement(self):
        path = "/v1/runners/10-20/completion"
        with patch.object(FakeRunner, "adapters", [{**FakeRunner.adapters[0], "scale": 1.0}]):
            self.assertEqual(self.call("POST", path, {"prompt": [1], "adapters": {"a" * 64: 0.0}})[0], 409)
        with patch.object(FakeRunner, "cache_n", 4):
            status, body = self.call("POST", path, {"prompt": [1], "adapters": {"a" * 64: 0.0}})
        self.assertEqual(status, 502)
        self.assertIn("reused 4 cached prompt tokens", body["error"])

    # Backends are read from the runner's memory maps.
    def test_the_runners_backends_name_its_device(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "7").mkdir()
            (Path(folder) / "7/maps").write_text(
                "7f0 r-xp 0 08:01 1 /usr/lib/ollama/libggml-base.so.1\n"
                "7f1 r-xp 0 08:01 2 /usr/lib/ollama/libggml-cpu-haswell.so\n"
                "7f2 r-xp 0 08:01 3 /usr/lib/ollama/cuda_v12/libggml-cuda.so\n")
            with patch.object(dispatcher, "PROC", Path(folder)):
                self.assertEqual(dispatcher.backends(7), ["cpu-haswell", "cuda"])
                self.assertEqual(dispatcher.backends(8), [])


# Derive a stable token ID so fake scores can address words.
def token(word: str) -> int:
    """A deterministic token ID per word for the fake tokenizer."""
    from hashlib import sha256
    return int(sha256(word.encode()).hexdigest()[:6], 16) + 10


# Scripted dispatcher used by the controller tests with controllable scores.
class FakeDispatcher:
    """The dispatcher's API as the controller sees it, with a scripted runner."""

    # Keep the whole score table and the failure switches.
    def __init__(self, scores, *, cache_n=0, scale=0.0, missing_from_top=False):
        self.scores, self.cache_n, self.scale, self.missing = scores, cache_n, scale, missing_from_top
        self.requests = []
        path = f"/research/config/adapters/{RECIPE['adapters'][0]['sha256']}.gguf"
        self.runner_info = {"id": "5-6", "research_adapters": [path], "backends": ["cpu-haswell"], "parallel": 1,
                            "digest": RECIPE["model"]["sha256"], "context": 256}
        self.adapters = [{"id": 0, "path": path, "scale": scale}]

    # Answer the controller's discovery and runner listing endpoints.
    def call(self, method, path, body=None):
        if path == "/v1/models":
            return {"models": [{"name": "stories15m-moe:latest", "digest": RECIPE["model"]["sha256"]}]}
        if path == "/v1/runners":
            return {"runners": [self.runner_info]}
        return self.runner_info

    # Script completions, tokenization and props from the configured scores.
    def runner(self, runner_id, method, endpoint, body=None):
        if endpoint == "props":
            return {"build_info": "b1-f5e6915c2", "chat_template": "t", "model_ftype": "F16"}
        if endpoint == "lora-adapters":
            return self.adapters
        if endpoint == "tokenize":
            return {"tokens": [1] + [token(word) for word in body["content"].split(" ")]}
        self.requests.append(body)
        scale, = body["adapters"].values()
        ids = [token for token in self.scores[scale]]
        entries = [{"id": token, "logprob": value} for token, value in self.scores[scale].items()]
        if self.missing and body["n_probs"] < controller.FULL_VOCABULARY:
            entries = entries[:1]
        return {"completion_probabilities": [{"top_logprobs": entries}], "tokens": [ids[0]], "id_slot": 0,
                "timings": {"cache_n": self.cache_n, "prompt_ms": 1.0, "prompt_n": 3}}


# Manifest, experiment, qualification and staging behaviour of the controller.
class ControllerTests(unittest.TestCase):
    # Give each test a private config and runs directory with patched constants.
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "config/recipes").mkdir(parents=True)
        (self.root / "config/recipes" / f"{RECIPE['name']}.json").write_text(json.dumps(RECIPE))
        (self.root / "runs").mkdir()
        for name, value in (("CONFIG", self.root / "config"), ("RUNS", self.root / "runs")):
            patcher = patch.object(controller, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.manifest = {key: value for key, value in EXPERIMENT.items() if key != "expected"}
        self.manifest.update(examples=EXPERIMENT["examples"][:1], repeats=2)

    # Compute the fake token IDs for the experiment's candidate texts.
    def candidate_ids(self):
        prompt = self.manifest["examples"][0]["prompt"]
        return [token(f"{prompt}{text}".split(" ")[-1]) for text in self.manifest["examples"][0]["candidates"]]

    def test_account_api_scopes_runs_exports_and_cancellation(self):
        store = controller.Store(self.root / "runs")
        self.addCleanup(store.db.close)
        mine, theirs, historical = (f"20261206-001530-00000{i}" for i in range(3))
        for run, owner in ((mine, "me"), (theirs, "them"), (historical, None)):
            store.add(run, "experiment", None, owner=owner)
            (store.root / run).mkdir()
        (store.root / theirs / "result.json").write_text('{"private":"other researcher"}')
        directory = store.root / mine
        (directory / "manifest.json").write_text("{}")
        (directory / "result.json").symlink_to(store.root / theirs / "result.json")
        os.link(store.root / theirs / "result.json", directory / "environment.json")
        (directory / "raw").mkdir()
        (directory / "raw/response.json").write_text("{}")
        (directory / "backup-note.txt").write_text("operator note")

        class FixtureAuth:
            def owner(self, authorization):
                if authorization == "Bearer my-token":
                    return "me"
                raise account.Rejected(controller.HTTPStatus.UNAUTHORIZED, "token required")

        class IsolatedHandler(controller.AccountHandler):
            account_auth = FixtureAuth()
            key = b"operator-key"

        IsolatedHandler.store = store
        server = ThreadingHTTPServer(("127.0.0.1", 0), IsolatedHandler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(path, authorization="Bearer my-token", method="GET"):
            return urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}{path}", method=method,
                headers={"Authorization": authorization}), timeout=3)

        with request("/v2/runs") as response:
            self.assertEqual([run["id"] for run in json.load(response)["runs"]], [mine])
        with request(f"/v2/runs/{mine}") as response:
            result = json.load(response)
            self.assertEqual(result["id"], mine)
            self.assertIsNone(result["result"])
        with request(f"/v2/runs/{mine}/export") as response:
            with tarfile.open(fileobj=io.BytesIO(response.read()), mode="r:gz") as archive:
                self.assertEqual(archive.getnames(), [f"{mine}/manifest.json"])
        with self.assertRaises(urllib.error.HTTPError) as found:
            request(f"/v2/runs/{mine}/export?raw=1")
        self.assertEqual(found.exception.code, 403)
        (directory / "result.json").unlink()
        (directory / "result.json").write_text('{"observations": []}')
        with request(f"/v2/runs/{mine}/export") as response:
            with tarfile.open(fileobj=io.BytesIO(response.read()), mode="r:gz") as archive:
                self.assertEqual(archive.getnames(), [f"{mine}/manifest.json", f"{mine}/result.json"])
        for run in (theirs, historical):
            for suffix, method in (("", "GET"), ("/export", "GET"), ("/cancel", "POST")):
                with self.subTest(run=run, suffix=suffix), self.assertRaises(urllib.error.HTTPError) as found:
                    request(f"/v2/runs/{run}{suffix}", method=method)
                self.assertEqual(found.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as found:
            request("/v1/runs", authorization="Bearer operator-key")
        self.assertEqual(found.exception.code, 401)
        self.assertEqual(len(store.runs()), 3)

    def test_account_verification_uses_current_provider_roles(self):
        auth = account.AccountAuth("http://login.example.test/auth/v1", "unused")
        subject = "s" * 24
        claims = {"typ": "Bearer", "aud": "loaf-research", "azp": "loaf-research", "iss": auth.issuer,
                  "sub": subject, "exp": int(time.time()) + 600}

        def bearer(payload):
            data = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
            return f"Bearer header.{data}.signature"

        with patch.object(auth.http, "open", return_value=io.BytesIO(json.dumps(
                {"sub": subject, "roles": ["researcher"]}).encode())) as lookup:
            owner = auth.owner(bearer(claims))
            # The same opaque account as the WebUI's inference identity (inference_identity.py) for this subject.
            self.assertEqual(owner, sha256(f"http://login.example.test/auth/v1/\0{subject}".encode()).hexdigest())
            for overrides in ({"aud": "openlit"}, {"iss": "http://wrong.example.test/"},
                              {"typ": "ID"}, {"azp": "open-webui"}, {"exp": 1}, {"sub": ""}):
                with self.subTest(overrides=overrides), self.assertRaises(account.Rejected) as rejected:
                    auth.owner(bearer({**claims, **overrides}))
                self.assertEqual(rejected.exception.status, 401)
            lookup.assert_called_once()
        invalid = urllib.error.HTTPError(auth.issuer, 401, "Invalid signature", None, None)
        with patch.object(auth.http, "open", side_effect=invalid):
            with self.assertRaises(account.Rejected) as rejected:
                auth.owner(bearer(claims))
            self.assertEqual(rejected.exception.status, 401)
        for roles in (["admin", "rauthy_admin"], ["user", "ferry_researcher"], "researcher"):
            with patch.object(auth.http, "open", return_value=io.BytesIO(json.dumps(
                    {"sub": subject, "roles": roles}).encode())), self.subTest(roles=roles):
                with self.assertRaises(account.Rejected) as rejected:
                    auth.owner(bearer(claims))
                self.assertEqual(rejected.exception.status, 403)

    def test_account_retries_and_queued_authorization_are_scoped(self):
        folder = self.root / "config/experiments"
        folder.mkdir()
        staged = json.dumps(self.manifest).encode()
        (folder / "adapter-margin.json").write_bytes(staged)
        body = {"manifest_digest": "sha256:" + controller.sha256(staged).hexdigest()}
        fake = FakeDispatcher(self.scores())
        jobs = self.jobs(fake)
        with patch.object(fake, "call", wraps=fake.call) as dispatcher:
            with controller.RUN_LOCK:
                mine, _ = jobs.submit_staged(body, "retry", "me", lambda: False)
                other, _ = jobs.submit_staged(body, "retry", "them", lambda: True)
                with self.assertRaises(controller.Conflict):
                    jobs.submit_staged(body, "other", "me", lambda: True)
                self.assertEqual(jobs.submit_staged(body, "retry", "me"), (mine, True))
            self.assertEqual(self.finish(jobs, other)["state"], "completed")
            self.assertTrue(all(call.args[0] == "GET" for call in dispatcher.call_args_list))
        self.assertNotEqual(other, mine)
        self.assertIn("authorization expired", self.finish(jobs, mine)["error"])
        restored = self.jobs(fake)
        self.assertEqual(restored.submit_staged(body, "retry", "them"), (other, True))
        fake.runner_info["research_adapters"] = []
        with patch.object(fake, "call", wraps=fake.call) as dispatcher:
            stale, _ = restored.submit_staged(body, "new", "them", lambda: True)
            self.assertIn("operator to load", self.finish(restored, stale)["error"])
            fake.runner_info["digest"] = "0" * 64
            cold, _ = restored.submit_staged(body, "cold", "them", lambda: True)
            self.assertIn("no active runner matches", self.finish(restored, cold)["error"])
            self.assertTrue(all(call.args[0] == "GET" for call in dispatcher.call_args_list))

    def test_older_run_archive_keeps_operator_ownership(self):
        root = self.root / "runs"
        db = sqlite3.connect(root / "runs.sqlite")
        try:
            db.execute("CREATE TABLE runs (id TEXT PRIMARY KEY, namespace TEXT, experiment TEXT, state TEXT, "
                       "created TEXT, finished TEXT, error TEXT, reproduces TEXT)")
            db.execute("INSERT INTO runs (id, experiment, state) VALUES ('old-run', 'prior experiment', 'completed')")
            db.commit()
        finally:
            db.close()
        store = controller.Store(root)
        self.addCleanup(store.db.close)
        self.assertEqual(store.run("old-run")["state"], "completed")
        self.assertIsNone(store.run("old-run")["owner"])
        self.assertIsNone(store.run("old-run", "researcher"))

    # Build an Experiment bound to a private run directory.
    def experiment(self, fake):
        directory = self.root / "runs/run"
        directory.mkdir(exist_ok=True)
        return controller.Experiment("run", self.manifest, fake, threading.Event(), directory, log=lambda _: None)

    # Valid fixtures pass; malformed or contradictory manifests and recipes fail.
    def test_manifests_and_recipes_are_validated(self):
        controller.validate_recipe(RECIPE)
        controller.validate_experiment(EXPERIMENT)
        for change in ({"kind": "patch"}, {"arms": EXPERIMENT["arms"][:1]}, {"repeats": 0},
                       {"examples": [{"prompt": "x", "candidates": ["a", "a"]}]},
                       {"examples": [EXPERIMENT["examples"][0]] * 2}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(controller.ResearchError):
                controller.validate_experiment({**EXPERIMENT, **change})
        with self.assertRaises(controller.ResearchError):
            controller.validate_recipe({**RECIPE, "adapters": [{**RECIPE["adapters"][0], "url": "http://x"}]})
        with self.assertRaises(controller.ResearchError):
            controller.parse_json(b'{"a": 1, "a": 2}', "x")

    # An adapter sweep measures every arm with explicit scales and is repeatable.
    def test_an_adapter_sweep_measures_every_arm_with_explicit_scales(self):
        first, second = self.candidate_ids()
        scores = {0.0: {first: -5.0, second: -1.0}, 0.5: {first: -2.0, second: -2.5}, 1.0: {first: -1.0, second: -7.0}}
        fake = FakeDispatcher(scores)
        result = self.experiment(fake).run()
        self.assertEqual(len(fake.requests), 6)
        digest = RECIPE["adapters"][0]["sha256"]
        self.assertEqual([request["adapters"] for request in fake.requests],
                         [{digest: scale} for scale in (0.0, 0.5, 1.0)] * 2)
        self.assertTrue(all(request["cache_prompt"] is False for request in fake.requests))
        arms = result["examples"][0]["arms"]
        self.assertEqual(list(arms), ["base", "half", "adapter"])
        self.assertEqual((arms["base"]["mean"], arms["adapter"]["effect"]), (-4.0, 10.0))
        self.assertTrue(result["repeatable"])
        environment = result["environment"]
        self.assertEqual((environment["device"], environment["adapters"][0]["sha256"]), ("cpu-haswell", digest))
        self.assertEqual(result["observations"][0]["adapter_vector"], {digest: 0.0})
        self.assertIsNone(result["conformance"])
        raw = sorted((self.root / "runs/run/raw").iterdir())
        self.assertEqual(len(raw), 6)
        with gzip.open(raw[0], "rt") as source:
            self.assertEqual(json.load(source)["route"], "top-k")
        reproduced = controller.compare(result, result)
        self.assertTrue(reproduced["reproduced"])

    # Missing candidates fall back to the full vocabulary and never count as zero.
    def test_missing_candidates_take_the_full_vocabulary_route_and_never_count_as_zero(self):
        first, second = self.candidate_ids()
        scores = {scale: {first: -1.0, second: -2.0} for scale in (0.0, 0.5, 1.0)}
        fake = FakeDispatcher(scores, missing_from_top=True)
        result = self.experiment(fake).run()
        self.assertEqual({item["route"] for item in result["observations"]}, {"full-vocabulary"})
        self.assertEqual(result["examples"][0]["arms"]["base"]["mean"], 1.0)
        unavailable = FakeDispatcher({scale: {first: -1.0} for scale in (0.0, 0.5, 1.0)})
        result = self.experiment(unavailable).run()
        self.assertIsNone(result["examples"][0]["arms"]["base"]["mean"])
        self.assertEqual(result["examples"][0]["arms"]["base"]["unavailable"], 2)
        self.assertIn("full-vocabulary", result["observations"][0]["missing_reason"])
        self.assertFalse(result["repeatable"])

    # Partial measurements fail the same-device reproduction check.
    def test_partial_measurements_do_not_verify_same_device_reproduction(self):
        first = self.experiment(FakeDispatcher(self.scores())).run()
        second = json.loads(json.dumps(first))
        second["examples"][0]["arms"]["base"]["unavailable"] = 1
        check = controller.compare(first, second)
        self.assertEqual(check["max_drift"], 0)
        self.assertFalse(check["reproduced"])
        expected = {"tolerance": 0.01, "margins": {
            "glass": {name: summary["mean"] for name, summary in first["examples"][0]["arms"].items()}}}
        self.assertFalse(controller.conformance({"expected": expected}, second["examples"])["passed"])

    # Reused prompt caches and global adapter scales stop the run.
    def test_reused_cache_and_global_scales_stop_the_run(self):
        first, second = self.candidate_ids()
        scores = {scale: {first: -1.0, second: -2.0} for scale in (0.0, 0.5, 1.0)}
        with self.assertRaisesRegex(controller.ResearchError, "cached prompt"):
            self.experiment(FakeDispatcher(scores, cache_n=3)).run()
        with self.assertRaisesRegex(controller.ResearchError, "global adapter scale"):
            self.experiment(FakeDispatcher(scores, scale=1.0)).run()

    # Fixed scores that make the base, half and adapter arms differ.
    def scores(self):
        first, second = self.candidate_ids()
        return {0.0: {first: -5.0, second: -1.0}, 0.5: {first: -2.0, second: -2.5}, 1.0: {first: -1.0, second: -7.0}}

    # Build a Jobs queue over a fresh store in the private runs directory.
    def jobs(self, fake):
        store = controller.Store(self.root / "runs")
        self.addCleanup(store.db.close)
        return controller.Jobs(store, fake, None)

    # Wait for a submitted run's thread and return its stored record.
    def finish(self, jobs, run_id):
        with jobs.lock:
            thread = jobs.threads.get(run_id)
        if thread is not None:
            thread.join(10)
        return jobs.store.run(run_id)

    # A passing fixture qualifies every sweep operation on the runner's build and device.
    def test_a_conformance_fixture_qualifies_its_operations_on_the_runners_build_and_device(self):
        expected = {"tolerance": 0.01, "margins": {"glass": {"base": -4.0, "half": 0.5, "adapter": 6.0}}}
        jobs = self.jobs(FakeDispatcher(self.scores()))
        # A fixture that misses its margins qualifies nothing.
        wrong = {**expected, "margins": {"glass": {**expected["margins"]["glass"], "adapter": 7.0}}}
        run_id = jobs.submit({**self.manifest, "expected": wrong})
        self.assertEqual(self.finish(jobs, run_id)["state"], "completed")
        self.assertFalse(json.loads((self.root / "runs" / run_id / "result.json").read_text())["conformance"]["passed"])
        self.assertEqual(jobs.store.qualifications(), [])
        run_id = jobs.submit({**self.manifest, "expected": expected})
        self.finish(jobs, run_id)
        result = json.loads((self.root / "runs" / run_id / "result.json").read_text())
        self.assertEqual((result["conformance"]["passed"], result["conformance"]["max_deviation"]), (True, 0.0))
        for operation in controller.SWEEP_OPERATIONS:
            self.assertEqual(jobs.store.qualified(operation, "b1-f5e6915c2", "cpu-haswell"), run_id)
        self.assertIsNone(jobs.store.qualified("serve.lora.scale/1", "b1-f5e6915c2", "cuda"))
        with jobs.lock:
            private = jobs.enqueue({**self.manifest, "expected": expected}, None, (), owner="researcher",
                                   still_authorized=lambda: True)
        self.assertEqual(self.finish(jobs, private)["state"], "completed")
        for operation in controller.SWEEP_OPERATIONS:
            self.assertEqual(jobs.store.qualified(operation, "b1-f5e6915c2", "cpu-haswell"), run_id)
        jobs.store.execute("UPDATE qualifications SET run = ?", private)
        reopened = controller.Store(jobs.store.root)
        self.addCleanup(reopened.db.close)
        self.assertEqual(reopened.qualifications(), [])
        self.assertEqual(reopened.run(private, "researcher")["state"], "completed")
        with self.assertRaises(controller.ResearchError):
            controller.validate_experiment({**self.manifest, "expected": {"tolerance": 0.01, "margins": {}}})

    # A required operation must already be qualified on the runner.
    def test_a_required_operation_must_be_qualified_on_the_runner(self):
        jobs = self.jobs(FakeDispatcher(self.scores()))
        run_id = jobs.submit(self.manifest, requires=("serve.lora.scale/1",))
        record = self.finish(jobs, run_id)
        self.assertEqual(record["state"], "failed")
        self.assertIn("serve.lora.scale/1 is not qualified on runner build b1-f5e6915c2 and device cpu-haswell",
                      record["error"])
        jobs.store.add("fixture", self.manifest["name"], None)
        jobs.store.qualify(["serve.lora.scale/1"], "b1-f5e6915c2", "cpu-haswell", "fixture")
        run_id = jobs.submit(self.manifest, requires=("serve.lora.scale/1",))
        self.assertEqual(self.finish(jobs, run_id)["state"], "completed")

    # Versioned submissions pin the staged manifest and replay a retry without a second run.
    def test_v2_submissions_pin_a_staged_manifest_and_retry_without_a_second_run(self):
        (self.root / "config/experiments").mkdir()
        staged = (json.dumps(self.manifest, indent=1, sort_keys=True) + "\n").encode()
        (self.root / "config/experiments/adapter-margin.json").write_bytes(staged)
        from hashlib import sha256
        digest = "sha256:" + sha256(staged).hexdigest()
        fake = FakeDispatcher(self.scores())
        jobs = self.jobs(fake)
        found = controller.capabilities(fake, jobs.store)
        self.assertEqual(found["experiments"], [{"name": "adapter-margin", "recipe": RECIPE["name"],
                                                 "manifest_digest": digest, "conformance": False}])
        provider, = found["providers"]
        self.assertEqual([item["name"] for item in provider["operations"]], list(controller.OPERATIONS))
        self.assertEqual(provider["runners"][0]["device"], "cpu-haswell")
        self.assertEqual(provider["runners"][0]["adapters"], [RECIPE["adapters"][0]["sha256"]])
        manifest, requires = controller.submission({"manifest_digest": digest, "requires": ["score.logprob/1"]}, fake)
        self.assertEqual((manifest["name"], requires), ("adapter-margin", ("score.logprob/1",)))
        for body, error in (({"manifest_digest": digest, "requires": ["train.lora/1"]}, controller.Unsupported),
                            ({"manifest_digest": "sha256:" + "0" * 64}, controller.Unsupported),
                            ({"manifest_digest": digest, "runner": "1-2"}, controller.Conflict),
                            ({"manifest_digest": "adapter-margin"}, controller.ResearchError),
                            ({"manifest_digest": digest, "extra": 1}, controller.ResearchError)):
            with self.subTest(body=body), self.assertRaises(error):
                controller.submission(body, fake)
        self.assertEqual(controller.submission({"manifest_digest": digest, "runner": "5-6"}, fake)[0]["name"],
                         "adapter-margin")
        body = {"manifest_digest": digest, "runner": "5-6"}
        calls = []
        original_call = fake.call
        fake.call = lambda method, path, body=None: calls.append(path) or original_call(method, path, body)
        first, replayed = jobs.submit_staged(body, "seal-017")
        self.assertFalse(replayed)
        self.assertEqual(self.finish(jobs, first)["state"], "completed")
        self.assertNotIn("/v1/runners/load", calls)
        # A retry returns the saved run even when the pinned generation and staged manifest are gone.
        fake.runner_info["id"] = "5-7"
        (self.root / "config/experiments/adapter-margin.json").unlink()
        restarted = self.jobs(fake)
        self.assertEqual(restarted.submit_staged(body, "seal-017"), (first, True))
        with self.assertRaises(controller.Conflict):
            restarted.submit_staged({**body, "runner": "5-7"}, "seal-017")
        self.assertEqual(len(restarted.store.runs()), 1)

    # A pinned runner is checked again after waiting in the queue.
    def test_pinned_runner_is_checked_again_after_waiting_in_the_queue(self):
        folder = self.root / "config/experiments"
        folder.mkdir()
        staged = json.dumps(self.manifest).encode()
        (folder / "adapter-margin.json").write_bytes(staged)
        digest = "sha256:" + controller.sha256(staged).hexdigest()
        fake = FakeDispatcher(self.scores())
        jobs = self.jobs(fake)
        with controller.RUN_LOCK:
            run, _ = jobs.submit_staged({"manifest_digest": digest, "runner": "5-6"}, None)
            fake.runner_info["id"] = "5-7"
        record = self.finish(jobs, run)
        self.assertEqual(record["state"], "failed")
        self.assertIn("runner generation 5-6 ended", record["error"])
        self.assertEqual(fake.requests, [])

    # The runner reloads when its loaded adapters differ from the staged hook.
    def test_a_runner_reloads_when_its_adapters_differ_from_the_staged_hook(self):
        fake = FakeDispatcher(self.scores())
        calls = []
        original = fake.call
        digest = RECIPE["adapters"][0]["sha256"]

        # Wrap the fake to record paths and reflect a reload.
        def call(method, path, body=None):
            calls.append(path)
            if path == "/v1/runners/reload":
                fake.runner_info["research_adapters"] = [f"/research/config/adapters/{digest}.gguf"]
            return original(method, path, body)

        fake.call = call
        (self.root / "config/runner").mkdir()
        (self.root / "config/runner" / RECIPE["model"]["sha256"]).write_text(f"{digest}.gguf\n")
        self.assertFalse(self.experiment(fake).resolve_runner()[2])
        # A rolled-back adapter is still loaded: the next run reloads the runner without it.
        fake.runner_info = {**fake.runner_info,
                            "research_adapters": [*fake.runner_info["research_adapters"], "/research/config/adapters/"
                                                  + "b" * 64 + ".gguf"]}
        self.assertTrue(self.experiment(fake).resolve_runner()[2])
        self.assertEqual(calls.count("/v1/runners/reload"), 1)

    # Runs left active after a restart become incomplete.
    def test_runs_left_active_become_incomplete(self):
        store = controller.Store(self.root / "runs")
        self.addCleanup(store.db.close)
        store.add("20260101-000000-abcdef", "x", None)
        self.assertEqual(store.interrupted(), 1)
        self.assertEqual(store.run("20260101-000000-abcdef")["state"], "incomplete")


# Staging recipes, experiments and adapters into the controller's volume.
class StagingTests(unittest.TestCase):
    # Put one recipe, experiment and adapter into a staging source folder.
    def stage_source(self, base: Path, name: str, adapter: Path, model: str) -> dict:
        """Put one recipe with one adapter and one experiment into a staging source folder."""
        from hashlib import sha256
        digest = sha256(adapter.read_bytes()).hexdigest()
        for kind in ("recipes", "experiments", "adapters"):
            (base / "stage" / kind).mkdir(parents=True, exist_ok=True)
        adapter.rename(base / "stage/adapters" / f"{digest}.gguf")
        recipe = {**RECIPE, "name": name, "model": {**RECIPE["model"], "sha256": model},
                  "adapters": [{**RECIPE["adapters"][0], "sha256": digest,
                                "size": (base / "stage/adapters" / f"{digest}.gguf").stat().st_size}]}
        (base / "stage/recipes" / f"{name}.json").write_text(json.dumps(recipe))
        (base / "stage/experiments" / f"check-{name}.json").write_text(
            json.dumps({**EXPERIMENT, "name": f"check-{name}", "recipe": name}))
        return recipe

    # Run the client's stage command and capture its combined output.
    def stage(self, base: Path) -> tuple[int, str]:
        with patch.object(controller, "CONFIG", base / "volume"), redirect_stdout(io.StringIO()) as output, \
                redirect_stderr(output):
            code = client.main(["stage", "--source", str(base / "stage"), "--ollama", str(base / "ollama")])
        return code, output.getvalue()

    # Staging verifies adapters, records identity, mirrors the selection and refuses bad data.
    def test_staging_checks_adapters_records_their_identity_and_mirrors_the_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            shape = {"llama.block_count": 1, "llama.embedding_length": 4}
            weights = gguf_file(base / "weights", {"general.architecture": "llama", **shape},
                                {"blk.0.attn_q.weight": (4, 4)})
            from hashlib import sha256
            model = sha256(weights.read_bytes()).hexdigest()
            (base / "ollama/models/blobs").mkdir(parents=True)
            weights.rename(base / f"ollama/models/blobs/sha256-{model}")
            lora = {"general.architecture": "llama", "general.type": "adapter", "adapter.type": "lora", **shape}
            pair = {"blk.0.attn_q.weight.lora_a": (4, 2), "blk.0.attn_q.weight.lora_b": (2, 4)}
            first = self.stage_source(base, "tiny", gguf_file(base / "a", lora, pair, kind=1), model)
            code, output = self.stage(base)
            self.assertEqual(code, 0, output)

            digest = first["adapters"][0]["sha256"]
            self.assertEqual((base / f"volume/runner/{model}").read_text(), f"{digest}.gguf\n")

            identity = json.loads((base / f"volume/adapters/{digest}.json").read_text())
            self.assertEqual({key: identity[key] for key in ("sha256", "model_sha256", "ranks", "pairs", "finite",
                                                             "tensor_types")},
                             {"sha256": digest, "model_sha256": model, "ranks": [2], "pairs": 1, "finite": True,
                              "tensor_types": ["F16"]})
            self.assertEqual(identity["tensors"]["blk.0.attn_q.weight.lora_a"], [4, 2])

            cached = base / f"volume/adapters/{digest}.gguf"
            content = cached.read_bytes()
            cached.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
            with patch.object(controller, "CONFIG", base / "volume"), redirect_stdout(io.StringIO()) as staged:
                self.assertEqual(client.main(["staged", "--verify"]), 0)
            self.assertEqual(json.loads(staged.getvalue()), {"adapters": []})
            code, output = self.stage(base)

            self.assertEqual(code, 0, output)
            self.assertEqual(cached.read_bytes(), content)
            # A second selection replaces the first: its recipe, experiment, adapter and hook go (a rollback).
            for kind in ("recipes", "experiments", "adapters"):
                for path in (base / "stage" / kind).iterdir():
                    path.unlink()

            second = self.stage_source(base, "other", gguf_file(base / "b", lora, pair, kind=0), model)
            code, output = self.stage(base)
            self.assertEqual(code, 0, output)
            self.assertIn("Removed recipe tiny", output)
            other = second["adapters"][0]["sha256"]
            self.assertEqual(sorted(path.name for path in (base / "volume/adapters").iterdir()),
                             sorted([f"{other}.gguf", f"{other}.json"]))
            self.assertEqual([path.name for path in (base / "volume/experiments").iterdir()], ["check-other.json"])
            self.assertEqual((base / f"volume/runner/{model}").read_text(), f"{other}.gguf\n")
            # A NaN coefficient is refused before anything changes.
            nan = {"blk.0.attn_q.weight.lora_a": struct.pack("<8f", 0, 0, 0, float("nan"), 0, 0, 0, 0)}
            for kind in ("recipes", "experiments", "adapters"):
                for path in (base / "stage" / kind).iterdir():
                    path.unlink()
            self.stage_source(base, "broken", gguf_file(base / "c", lora, pair, data=nan), model)
            code, output = self.stage(base)
            self.assertEqual(code, 1)
            self.assertIn("infinite or NaN", output)
            self.assertTrue((base / f"volume/adapters/{other}.gguf").is_file())
            # A wrong shape is refused as well.
            wrong = gguf.read_header(base / f"volume/adapters/{other}.gguf")
            with self.assertRaises(gguf.GGUFError):
                gguf.check_adapter(gguf.Header(3, {"general.architecture": "llama"},
                                               {"blk.0.attn_q.weight": (8, 4)}), wrong)

    # llama.cpp stores the token embedding's pair flipped, A as [rank, vocabulary] and B as [rank, embedding].
    def test_the_token_embedding_pair_is_checked_in_llama_cpp_order(self):
        lora = {"general.architecture": "llama", "general.type": "adapter", "adapter.type": "lora"}
        model = gguf.Header(3, {"general.architecture": "llama"}, {"token_embd.weight": (4, 10)})
        flipped = gguf.Header(3, lora, {"token_embd.weight.lora_a": (2, 10), "token_embd.weight.lora_b": (2, 4)})
        self.assertEqual(gguf.adapter_identity(model, flipped)["ranks"], [2])
        usual = gguf.Header(3, lora, {"token_embd.weight.lora_a": (4, 2), "token_embd.weight.lora_b": (2, 10)})
        with self.assertRaises(gguf.GGUFError):
            gguf.check_adapter(model, usual)

    # The finiteness check reads every float encoding the reader supports.
    def test_the_finiteness_check_reads_each_float_encoding(self):
        shape = {"t": (64,)}
        cases = {
            0: (struct.pack("<64f", *([1.5] * 64)), [struct.pack("<64f", *([0.0] * 63 + [value]))
                                                     for value in (float("inf"), float("-inf"), float("nan"))]),
            1: (struct.pack("<64e", *([65504.0] * 64)), [struct.pack("<64e", *([0.0] * 63 + [float("inf")]))]),
            # BF16 is the upper half of F32: 0x7F80 is infinity, 0x7F7F the largest finite value.
            30: (struct.pack("<64H", *([0x7F7F] * 64)), [struct.pack("<64H", *([0] * 63 + [0x7FC0])),
                                                         struct.pack("<64H", *([0] * 63 + [0xFF80]))]),
            # Two Q8_0 blocks: an F16 scale and 32 int8 values each.
            8: ((struct.pack("<e", 2.0) + bytes(range(32))) * 2,
                [(struct.pack("<e", 2.0) + bytes(32)) + (struct.pack("<e", float("nan")) + bytes(32))]),
        }
        with tempfile.TemporaryDirectory() as folder:
            for kind, (finite, broken) in cases.items():
                with self.subTest(kind=gguf.FLOAT_TYPES[kind][0]):
                    path = gguf_file(Path(folder) / "f", {"general.architecture": "llama"}, shape, kind, {"t": finite})
                    gguf.check_finite(path, gguf.read_header(path))
                    for data in broken:
                        path = gguf_file(Path(folder) / "f", {"general.architecture": "llama"}, shape, kind,
                                         {"t": data})
                        with self.assertRaisesRegex(gguf.GGUFError, "infinite or NaN"):
                            gguf.check_finite(path, gguf.read_header(path))

    # Recipes accept either an HTTPS URL or a local adapter file.
    def test_recipes_take_an_https_url_or_a_local_adapter_file(self):
        local = {**RECIPE["adapters"][0], "file": "trained.gguf"}
        del local["url"]
        controller.validate_recipe({**RECIPE, "adapters": [local]})
        research.adapters({"adapters": [local]}, Path("x.json"))
        for adapter in ({**local, "url": RECIPE["adapters"][0]["url"]}, {**local, "file": "../trained.gguf"},
                        {**local, "file": "trained.bin"}):
            with self.subTest(adapter=adapter):
                with self.assertRaises(controller.ResearchError):
                    controller.validate_recipe({**RECIPE, "adapters": [adapter]})
                with self.assertRaises(research.ResearchError):
                    research.adapters({"adapters": [adapter]}, Path("x.json"))


# Telemetry status, collector configuration and OTLP spans.
class TelemetryTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("pydantic"), "The Open WebUI filter uses Pydantic.")
    def test_chat_trace_metadata_excludes_text_with_legacy_valves(self):
        module = load("webui_chat_trace_filter", DATA / "docker/open-webui/otel_chat_traces.py")
        trace = module.Filter()
        trace.valves = trace.Valves(include_content=True, hash_user=False)
        account_id = "private-account-id"
        body = {"chat_id": "chat-1", "model": "model", "messages": [
            {"role": "user", "content": "private-prompt"},
            {"role": "assistant", "content": "private-answer", "usage": {"completion_tokens": 9}},
        ]}
        with patch.object(module.urllib.request, "urlopen") as send:
            self.assertIs(trace.outlet(body, __user__={"id": account_id}), body)
        payload = send.call_args.args[0].data
        for value in (account_id, "private-prompt", "private-answer"):
            self.assertNotIn(value.encode(), payload)
        span, = json.loads(payload)["resourceSpans"][0]["scopeSpans"][0]["spans"]
        attributes = {item["key"]: item["value"] for item in span["attributes"]}
        self.assertEqual(attributes["user.id"], {"stringValue": sha256(account_id.encode()).hexdigest()[:16]})
        self.assertEqual(attributes["gen_ai.usage.output_tokens"], {"intValue": "9"})

    # The status line counts sent and dropped spans per destination.
    def test_the_status_line_counts_spans_per_destination(self):
        self.assertEqual(insight.describe_counts({}), ("nothing sent yet", False))
        line, dropped = insight.describe_counts({"openlit": {"sent": 19, "send_failed": 19},
                                                  "langfuse": {"sent": 38, "send_failed": 0}})
        self.assertEqual(line, "langfuse sent 38, dropped 0; openlit sent 19, dropped 19")
        self.assertTrue(dropped)

    # The collector forwards to each destination with bounded retries.
    def test_the_collector_forwards_to_each_destination_with_bounded_retries(self):
        environ = {"LOAF_INSIGHT_TELEMETRY_LANGFUSE": "http://insight-langfuse:3000/api/public/otel",
                   "LOAF_INSIGHT_TELEMETRY_OPENLIT": "http://insight-openlit:4318",
                   "LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS": "45"}

        built = collector.configuration(environ, langfuse_authorization=True, runners=True)
        langfuse, openlit = built["exporters"]["otlp_http/langfuse"], built["exporters"]["otlp_http/openlit"]
        self.assertEqual(langfuse["traces_endpoint"], "http://insight-langfuse:3000/api/public/otel/v1/traces")
        # The secrets come from the collector's environment, never from the configuration text.
        self.assertEqual(langfuse["headers"], {"Authorization": "${env:LANGFUSE_AUTHORIZATION}"})
        self.assertNotIn("headers", openlit)
        for exporter in (langfuse, openlit):
            self.assertEqual(exporter["retry_on_failure"]["max_elapsed_time"], "45s")
            self.assertEqual(exporter["sending_queue"]["queue_size"], 1000)
        pipelines = built["service"]["pipelines"]
        self.assertEqual(pipelines["traces"]["exporters"], ["otlp_http/langfuse", "otlp_http/openlit"])
        self.assertEqual(pipelines["metrics"], {"receivers": ["otlp", "prometheus"],
                                                "processors": ["memory_limiter", "batch"],
                                                "exporters": ["otlp_http/openlit"]})
        scrape, = built["receivers"]["prometheus"]["config"]["scrape_configs"]
        self.assertEqual((scrape["metrics_path"], scrape["static_configs"], scrape["authorization"]),
                         ("/v1/metrics", [{"targets": ["research-dispatcher:8085"]}],
                          {"type": "Bearer", "credentials": "${env:RESEARCH_KEY}"}))
        only_langfuse = collector.configuration({**environ, "LOAF_INSIGHT_TELEMETRY_OPENLIT": "",
                                                 "LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS": "5"},
                                                langfuse_authorization=True, runners=True)
        self.assertEqual(list(only_langfuse["exporters"]), ["otlp_http/langfuse"])
        self.assertNotIn("metrics", only_langfuse["service"]["pipelines"])
        self.assertNotIn("prometheus", only_langfuse["receivers"])
        # The collector refuses a longest pause beyond the whole retry time.
        self.assertEqual(only_langfuse["exporters"]["otlp_http/langfuse"]["retry_on_failure"],
                         {"enabled": True, "initial_interval": "2s", "max_interval": "5s", "max_elapsed_time": "5s"})
        for environment, authorized in ((environ, False), ({}, True)):
            with self.subTest(environment=environment), self.assertRaises(SystemExit):
                collector.configuration(environment, langfuse_authorization=authorized, runners=True)
        # Without research there is no dispatcher: OpenLIT gets the traces, but no runner metrics.
        traces_only = collector.configuration(environ, langfuse_authorization=True, runners=False)
        self.assertNotIn("prometheus", traces_only["receivers"])
        self.assertNotIn("metrics", traces_only["service"]["pipelines"])
        self.assertEqual(traces_only["service"]["pipelines"]["traces"]["exporters"],
                         ["otlp_http/langfuse", "otlp_http/openlit"])
        with tempfile.TemporaryDirectory() as folder:
            secrets = Path(folder) / "insight-langfuse.env"
            secrets.write_text("DATABASE_PASSWORD=x\nLANGFUSE_INIT_PROJECT_PUBLIC_KEY=pk-lf-1\n"
                               "LANGFUSE_INIT_PROJECT_SECRET_KEY=sk-lf-2\n")
            self.assertEqual(collector.authorization(secrets), "Basic cGstbGYtMTpzay1sZi0y")
            secrets.write_text("")
            self.assertIsNone(collector.authorization(secrets))
            self.assertIsNone(collector.authorization(Path(folder) / "missing"))

    # The score relay requires the research key and adds Langfuse's key downstream.
    def test_the_score_relay_forwards_scores_with_the_langfuse_key_only_for_the_research_key(self):
        received = []

        # Minimal Langfuse score endpoint that records each request.
        class Langfuse(BaseHTTPRequestHandler):
            # Keep the test output free of server logs.
            def log_message(self, *args):
                pass

            # Record the request and answer busy or accepted as scripted.
            def do_POST(self):  # noqa: N802
                received.append((self.path, self.headers["Authorization"],
                                 json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                status = 503 if received[-1][2][0]["id"] == "busy" else 202
                self.send_response(status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        langfuse = ThreadingHTTPServer(("127.0.0.1", 0), Langfuse)
        threading.Thread(target=langfuse.serve_forever, daemon=True).start()
        self.addCleanup(langfuse.server_close)
        self.addCleanup(langfuse.shutdown)

        settings = {"key": b"k" * 32, "header": "Basic abc", "attempts": 2, "counts": {"sent": 0, "send_failed": 0},
                    "url": f"http://127.0.0.1:{langfuse.server_address[1]}/api/public/scores"}
        with patch.multiple(collector.ScoreRelay, **settings), patch.object(collector.time, "sleep"):
            relay = ThreadingHTTPServer(("127.0.0.1", 0), collector.ScoreRelay)
            threading.Thread(target=relay.serve_forever, daemon=True).start()
            self.addCleanup(relay.server_close)
            self.addCleanup(relay.shutdown)
            exporter = otlp.Exporter("http://unused", "loaf", f"http://127.0.0.1:{relay.server_address[1]}/v1/scores",
                                     b"k" * 32)
            spans = [{"spanId": "s1", "traceId": "t1", "name": "arm base", "margin": -4.0},
                     {"spanId": "s2", "traceId": "t2", "name": "arm half", "margin": None}]
            self.assertEqual(exporter.langfuse_scores("run", spans), {"sent": 1, "failed": 0})
            path, header, (score,) = received[0]
            self.assertEqual((path, header, score["name"], score["value"], score["observationId"]),
                             ("/api/public/scores", "Basic abc", "logprob-margin", -4.0, "s1"))
            self.assertEqual(exporter.post(exporter.scores_endpoint, {"scores": [{"id": "busy"}]},
                                           {"Authorization": "Bearer " + "k" * 32}), {"sent": 0, "failed": 1})
            self.assertEqual(len(received), 3)
            wrong = otlp.Exporter("http://unused", "loaf", exporter.scores_endpoint, b"x" * 32)
            with self.assertRaises(urllib.error.HTTPError) as refused:
                wrong.langfuse_scores("run", spans)
            self.assertEqual(refused.exception.code, 401)
            counts = json.load(urllib.request.urlopen(f"http://127.0.0.1:{relay.server_address[1]}/v1/counts"))
            self.assertEqual(counts, {"langfuse-scores": {"sent": 1, "send_failed": 1}})

    # Runs become stable GenAI traces with experiment items and stable trace IDs.
    def test_runs_become_stable_genai_traces_with_experiment_items(self):
        exporter = otlp.Exporter("http://collector:4318", "loaf-rx")
        example = {"name": "glass", "prompt_ids": [1, 2], "candidates": [{"text": " in"}, {"text": " was"}]}
        observation = {"arm": "base", "repeat": 0, "sequence": 1, "route": "top-k", "margin": -4.0,
                       "logprobs": [-5.0, -1.0], "score_stage": "pre-sampling", "prompt_n": 2}
        span = otlp.arm_span("run", observation, example, 1, 2, {"temperature": 0, "seed": 1,
                                                                 "adapters": {"a" * 64: 0.5}})
        spans = exporter.spans("run", EXPERIMENT, {"state": "completed"}, [span], {"model": "m"})
        self.assertEqual(len(spans), 2)
        attributes = {item["key"]: item["value"] for item in spans[0]["attributes"]}
        self.assertEqual(attributes["gen_ai.request.model"], {"stringValue": "m"})
        self.assertEqual(attributes["loaf.research.margin"], {"doubleValue": -4.0})
        self.assertEqual(attributes["loaf.research.scale"], {"doubleValue": 0.5})
        self.assertEqual(attributes["langfuse.experiment.item.id"], {"stringValue": "glass/base/1"})
        self.assertEqual(attributes["gen_ai.usage.input_tokens"], {"intValue": "2"})
        again = exporter.spans("run", EXPERIMENT, {"state": "completed"}, [span], {"model": "m"})
        self.assertEqual(again[0]["traceId"], spans[0]["traceId"])
        self.assertEqual(exporter.scores_endpoint, "")


# Prometheus labels for each runner's metrics.
class RunnerMetricsTests(unittest.TestCase):
    # Each metric family is labelled once per runner, with an empty digest when unknown.
    def test_the_dispatcher_labels_each_runners_metrics_once_per_family(self):
        text = (b"# HELP llamacpp:prompt_tokens_total Prompt tokens\n# TYPE llamacpp:prompt_tokens_total counter\n"
                b"llamacpp:prompt_tokens_total 2\n# HELP llamacpp:requests_processing Requests\n"
                b"# TYPE llamacpp:requests_processing gauge\nllamacpp:requests_processing{slot=\"0\"} 1\n")
        runners = [{"id": "1-2", "port": 1, "digest": "a" * 64}, {"id": "3-4", "port": 2, "digest": None}]
        with patch.object(dispatcher, "runners", return_value=runners), \
                patch.object(dispatcher, "http_json", return_value=(200, text)):
            lines = dispatcher.runner_metrics().splitlines()
        self.assertEqual(lines.count("# TYPE llamacpp:prompt_tokens_total counter"), 1)
        self.assertEqual(lines[:4], [
            "# HELP llamacpp:prompt_tokens_total Prompt tokens", "# TYPE llamacpp:prompt_tokens_total counter",
            f'llamacpp:prompt_tokens_total{{runner="1-2",model_sha256="{"a" * 64}"}} 2',
            'llamacpp:prompt_tokens_total{runner="3-4",model_sha256=""} 2'])
        self.assertIn(f'llamacpp:requests_processing{{slot="0",runner="1-2",model_sha256="{"a" * 64}"}} 1', lines)

# Allow running this module directly with unittest.
if __name__ == "__main__":
    unittest.main()


# Notes about disabled dashboards in the research output.
class DashboardNoteTests(unittest.TestCase):
    # The note names the turned-off dashboards and how to start them.
    def test_run_insight_names_the_turned_off_dashboards_and_how_to_start_them(self):
        settings = config.Settings(research_enabled="true")
        (note, sections), = insight.dashboards_notes(settings)
        self.assertIn("Langfuse and OpenLIT are off", note)
        self.assertEqual(sections, "[insight.langfuse], [insight.openlit], [insight.telemetry]")
        self.assertIn("loaf setup insight-key and loaf build", note)
        one = dataclasses.replace(settings, insight_langfuse_enabled="manual", insight_telemetry_enabled="true")
        self.assertEqual(insight.dashboards_notes(one),
                         [("OpenLIT is off. Set enabled = manual, then run loaf setup insight-key and loaf build.",
                           "[insight.openlit]")])
        both = dataclasses.replace(one, insight_openlit_enabled="true")
        self.assertEqual(insight.dashboards_notes(both), [])

