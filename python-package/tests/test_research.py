# tests/test_research.py - Live model research: settings, plans, the runner hook, the dispatcher and the controller.
"""Fast checks of the research hook, dispatcher, controller and launcher integration without Docker."""

from contextlib import redirect_stderr, redirect_stdout
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from loaf import cli, config, research
from tests import DATA, ROOT, StockDefaultsTestCase

RESEARCH = DATA / "docker/research"
OLLAMA = DATA / "docker/ollama"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# The controller's modules import each other by name, as in their image; the names leave sys.modules again.
gguf = load("gguf", RESEARCH / "gguf.py")
otlp = load("otlp", RESEARCH / "otlp.py")
controller = load("controller", RESEARCH / "controller.py")
client = load("client", RESEARCH / "client.py")
for _name in ("gguf", "otlp", "controller", "client"):
    sys.modules.pop(_name)
dispatcher = load("loaf_research_dispatcher_test", OLLAMA / "research-dispatcher.py")

RECIPE = json.loads((ROOT / "config/research/recipes/stories15m-moe-shakespeare.json").read_text())
EXPERIMENT = json.loads((ROOT / "config/research/experiments/adapter-margin.json").read_text())


def gguf_file(path: Path, metadata: dict, tensors: dict[str, tuple[int, ...]]) -> Path:
    """Write a GGUF header with string and uint32 metadata and tensor infos, enough for the reader."""
    def text(value: str) -> bytes:
        data = value.encode()
        return struct.pack("<Q", len(data)) + data

    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(metadata))
    for key, value in metadata.items():
        out += text(key) + (struct.pack("<I", 8) + text(value) if isinstance(value, str)
                            else struct.pack("<II", 4, value))
    for name, shape in tensors.items():
        out += text(name) + struct.pack("<I", len(shape)) + b"".join(struct.pack("<Q", size) for size in shape)
        out += struct.pack("<IQ", 0, 0)
    path.write_bytes(out)
    return path


class SettingsTests(StockDefaultsTestCase):
    def test_research_settings_parse_and_reject_invalid_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "config.ini").write_text(
                "[research]\nenabled = true\nrecipes = a, b.c\napi_port = 3102\n"
                "otlp_endpoint = http://langfuse-web:3000/api/public/otel/\notlp_network = rx-telemetry\n")
            settings = config.load(path)
        self.assertTrue(settings.research_enabled)
        self.assertEqual(settings.research_recipes, ("a", "b.c"))
        self.assertEqual(settings.research_api_port, 3102)
        self.assertEqual(settings.research_otlp_endpoint, "http://langfuse-web:3000/api/public/otel")
        variables = settings.compose_variables()
        self.assertEqual(variables["LOAF_RESEARCH_ENABLE"], "true")
        self.assertEqual(variables["LOAF_RESEARCH_API_PORT"], "3102")
        for line in ("recipes = A", "recipes = a, a", "api_port = 0", "otlp_endpoint = ftp://x",
                     "otlp_endpoint = http://user@x", "otlp_network = bad name"):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "config.ini").write_text(f"[research]\n{line}\n")
                with self.assertRaises(config.ConfigError):
                    config.load(Path(folder))

    def test_overlays_follow_the_settings(self):
        self.assertEqual(research.compose_files(config.Settings()), ())
        names = [path.name for path in research.compose_files(config.Settings(
            research_enabled=True, research_api_port=3102, research_otlp_network="net"))]
        self.assertEqual(names, ["compose.research.yml", "compose.research-publish.yml",
                                 "compose.research-telemetry.yml"])
        for name in names:
            self.assertTrue((DATA / name).is_file())


class PlanTests(unittest.TestCase):
    def arguments(self, *args, **options):
        return [argument for step in cli.plan(*args, **options) for argument in step.arguments]

    def test_serving_never_starts_the_controller_but_stop_and_restart_stop_it(self):
        started = [argument for step in cli.plan("offline", research_server=True) if "up" in step.arguments
                   for argument in step.arguments]
        self.assertNotIn(research.SERVICE, started)
        stop_step = next(step for step in cli.plan("offline", research_server=True)
                         if step.arguments[:1] == ("stop",))
        self.assertNotIn(research.SERVICE, stop_step.arguments)
        self.assertIn(research.SERVICE, self.arguments("stop", serving="offline", research_server=True))
        self.assertNotIn(research.SERVICE, self.arguments("stop", serving="offline", research_server=True,
                                                          stop_terminal=False))
        restart = cli.plan("restart", serving="offline", research_server=True)
        self.assertIn(research.SERVICE, next(step for step in restart if step.arguments[:1] == ("stop",)).arguments)
        self.assertIn(research.SERVICE, self.arguments("build", research_server=True))
        self.assertNotIn(research.SERVICE, self.arguments("build", research_server=False))

    def test_the_controller_lifecycle_never_touches_other_services(self):
        start, = research.lifecycle_steps("run", wait_timeout=60)
        self.assertEqual(start.profiles, (research.PROFILE,))
        self.assertIn("--no-deps", start.arguments)
        self.assertEqual(start.arguments[-1], research.SERVICE)
        self.assertIn("--force-recreate", research.lifecycle_steps("restart", wait_timeout=0)[0].arguments)
        self.assertEqual(research.lifecycle_steps("stop", wait_timeout=0)[0].arguments, ("down", research.SERVICE))
        self.assertEqual(research.lifecycle_steps("stop", wait_timeout=0, remove_containers=False)[0].arguments,
                         ("stop", research.SERVICE))
        check = research.dispatcher_check("online")
        self.assertEqual(check.profiles, ("online",))
        self.assertEqual(check.arguments[:3], ("exec", "-T", "ollama-connected"))


class CliTests(StockDefaultsTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/config.ini").write_text("[research]\nenabled = true\n")

    def invoke(self, *arguments):
        return cli.main(["--project-dir", str(self.project), *arguments])

    def test_commands_and_options_are_checked_before_docker(self):
        for arguments, message in (
            (("research",), "research requires a command"),
            (("research", "bogus"), "invalid research command"),
            (("research", "show"), "research show takes RUN"),
            (("research", "list", "extra"), "research list takes no arguments"),
            (("research", "list", "--wait"), "--wait is only supported"),
            (("research", "show", "x", "--output", "a"), "--output and --with-raw"),
            (("research", "list", "--dry-run"), "Omit --dry-run"),
            (("run", "elsewhere"), "offline, online or research"),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors, \
                    self.assertRaises(SystemExit):
                self.invoke(*arguments)
            self.assertIn(message, errors.getvalue())

    def test_run_research_previews_only_the_controller(self):
        (self.project / "config/research.key").write_text("k" * 64)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("run", "research", "--dry-run", "-v"), 0)
        text = output.getvalue()
        self.assertIn("--no-deps", text)
        self.assertIn("compose.research.yml", text)
        self.assertNotIn("ollama-offline open-webui", text)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("stop", "research", "--dry-run", "-v"), 0)
        self.assertIn(f"down {research.SERVICE}", output.getvalue())

    def test_disabled_research_names_the_setting(self):
        (self.project / "config/config.ini").write_text("")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "research", "--dry-run"), 1)
        self.assertIn("[research] enabled = true", errors.getvalue())
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            self.invoke("download", "research", "--dry-run")
        self.assertIn("requires [research] enabled = true", errors.getvalue())

    def test_a_missing_key_stops_the_controller_start(self):
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "research", "--dry-run"), 1)
        self.assertIn("loaf setup research-key", errors.getvalue())


class RunnerHookTests(unittest.TestCase):
    """The hook script, with its fixed paths pointed into a temporary directory."""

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

    def test_disabled_research_and_discovery_pass_through_unchanged(self):
        model = ("--model", "/ollama/models/blobs/sha256-" + "1" * 64, "--port", "1")
        self.assertEqual(self.run_hook(False, *model, hooks="ADAPTER\n"), list(model))
        self.assertEqual(self.run_hook(True, "--list-devices"), ["--list-devices"])

    def test_enabled_research_preloads_staged_adapters_at_scale_zero(self):
        model = ("--model", "/ollama/models/blobs/sha256-" + "1" * 64, "--port", "1")
        output = self.run_hook(True, *model, hooks="# comment\nADAPTER\n../escape.gguf\n")
        self.assertEqual(output[:4], list(model))
        self.assertEqual(output[4:], ["--metrics", "--lora-scaled", "BASE/config/adapters/" + "a" * 64 + ".gguf:0"])
        self.assertEqual(self.run_hook(True, *model)[4:], ["--metrics"])


class FakeRunner(BaseHTTPRequestHandler):
    adapters = [{"id": 0, "path": "/research/config/adapters/x.gguf", "scale": 0.0}]
    received = []

    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        self.answer(self.adapters if self.path == "/lora-adapters" else {"build_info": "b1-test"})

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeRunner.received.append((self.path, body))
        self.answer({"content": "", "echo": body})

    def answer(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class DispatcherTests(unittest.TestCase):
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

    def test_only_allowlisted_runner_endpoints_are_forwarded(self):
        self.assertEqual(self.call("GET", "/health", key=None)[0], 200)
        self.assertEqual(self.call("GET", "/v1/runners", key=None)[0], 401)
        self.assertEqual(self.call("GET", "/v1/runners", key=b"x" * 32)[0], 401)
        self.assertEqual(self.call("GET", "/v1/runners/10-20/props"), (200, {"build_info": "b1-test"}))
        self.assertEqual(self.call("POST", "/v1/runners/10-20/lora-adapters", [])[0], 403)
        self.assertEqual(self.call("POST", "/v1/runners/10-20/props", {})[0], 403)
        self.assertEqual(self.call("GET", "/v1/runners/99-1/props")[0], 410)

    def test_adapter_selections_must_name_every_loaded_adapter(self):
        path = "/v1/runners/10-20/completion"
        for lora in ([], [{"id": 7, "scale": 1.0}], [{"id": 0, "scale": 1}, {"id": 0, "scale": 0}],
                     [{"id": 0, "scale": "1"}]):
            with self.subTest(lora=lora):
                self.assertEqual(self.call("POST", path, {"prompt": [1], "lora": lora})[0], 400)
        status, body = self.call("POST", path, {"prompt": [1], "stream": True, "lora": [{"id": 0, "scale": 1.0}]})
        self.assertEqual(status, 200)
        self.assertFalse(body["echo"]["stream"])


def token(word: str) -> int:
    """A deterministic token ID per word for the fake tokenizer."""
    from hashlib import sha256
    return int(sha256(word.encode()).hexdigest()[:6], 16) + 10


class FakeDispatcher:
    """The dispatcher's API as the controller sees it, with a scripted runner."""

    def __init__(self, scores, *, cache_n=0, scale=0.0, missing_from_top=False):
        self.scores, self.cache_n, self.scale, self.missing = scores, cache_n, scale, missing_from_top
        self.requests = []
        path = f"/research/config/adapters/{RECIPE['adapters'][0]['sha256']}.gguf"
        self.runner_info = {"id": "5-6", "research_adapters": [path]}
        self.adapters = [{"id": 0, "path": path, "scale": scale}]

    def call(self, method, path, body=None):
        if path == "/v1/models":
            return {"models": [{"name": "stories15m-moe:latest", "digest": RECIPE["model"]["sha256"]}]}
        return self.runner_info

    def runner(self, runner_id, method, endpoint, body=None):
        if endpoint == "props":
            return {"build_info": "b1-f5e6915c2", "chat_template": "t", "model_ftype": "F16"}
        if endpoint == "lora-adapters":
            return self.adapters
        if endpoint == "tokenize":
            return {"tokens": [1] + [token(word) for word in body["content"].split(" ")]}
        self.requests.append(body)
        scale = body["lora"][0]["scale"]
        ids = [token for token in self.scores[scale]]
        entries = [{"id": token, "logprob": value} for token, value in self.scores[scale].items()]
        if self.missing and body["n_probs"] < controller.FULL_VOCABULARY:
            entries = entries[:1]
        return {"completion_probabilities": [{"top_logprobs": entries}], "tokens": [ids[0]], "id_slot": 0,
                "timings": {"cache_n": self.cache_n, "prompt_ms": 1.0, "prompt_n": 3}}


class ControllerTests(unittest.TestCase):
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
        self.manifest = {**EXPERIMENT, "examples": EXPERIMENT["examples"][:1], "repeats": 2}

    def candidate_ids(self):
        prompt = self.manifest["examples"][0]["prompt"]
        return [token(f"{prompt}{text}".split(" ")[-1]) for text in self.manifest["examples"][0]["candidates"]]

    def experiment(self, fake):
        directory = self.root / "runs/run"
        directory.mkdir(exist_ok=True)
        return controller.Experiment("run", self.manifest, fake, threading.Event(), directory, log=lambda _: None)

    def test_manifests_and_recipes_are_validated(self):
        controller.validate_recipe(RECIPE)
        controller.validate_experiment(EXPERIMENT)
        for change in ({"kind": "patch"}, {"arms": EXPERIMENT["arms"][:1]}, {"repeats": 0},
                       {"examples": [{"prompt": "x", "candidates": ["a", "a"]}]}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(controller.ResearchError):
                controller.validate_experiment({**EXPERIMENT, **change})
        with self.assertRaises(controller.ResearchError):
            controller.validate_recipe({**RECIPE, "adapters": [{**RECIPE["adapters"][0], "url": "http://x"}]})
        with self.assertRaises(controller.ResearchError):
            controller.parse_json(b'{"a": 1, "a": 2}', "x")

    def test_an_adapter_sweep_measures_every_arm_with_explicit_scales(self):
        first, second = self.candidate_ids()
        scores = {0.0: {first: -5.0, second: -1.0}, 0.5: {first: -2.0, second: -2.5}, 1.0: {first: -1.0, second: -7.0}}
        fake = FakeDispatcher(scores)
        result = self.experiment(fake).run()
        self.assertEqual(len(fake.requests), 6)
        self.assertTrue(all(request["cache_prompt"] is False and len(request["lora"]) == 1
                            for request in fake.requests))
        arms = result["examples"][0]["arms"]
        self.assertEqual(list(arms), ["base", "half", "adapter"])
        self.assertEqual((arms["base"]["mean"], arms["adapter"]["effect"]), (-4.0, 10.0))
        self.assertTrue(result["repeatable"])
        raw = sorted((self.root / "runs/run/raw").iterdir())
        self.assertEqual(len(raw), 6)
        with gzip.open(raw[0], "rt") as source:
            self.assertEqual(json.load(source)["route"], "top-k")
        reproduced = controller.compare(result, result)
        self.assertTrue(reproduced["reproduced"])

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

    def test_reused_cache_and_global_scales_stop_the_run(self):
        first, second = self.candidate_ids()
        scores = {scale: {first: -1.0, second: -2.0} for scale in (0.0, 0.5, 1.0)}
        with self.assertRaisesRegex(controller.ResearchError, "cached prompt"):
            self.experiment(FakeDispatcher(scores, cache_n=3)).run()
        with self.assertRaisesRegex(controller.ResearchError, "global adapter scale"):
            self.experiment(FakeDispatcher(scores, scale=1.0)).run()

    def test_runs_left_active_become_incomplete(self):
        store = controller.Store(self.root / "runs")
        self.addCleanup(store.db.close)
        store.add("20260101-000000-abcdef", "x", None)
        self.assertEqual(store.interrupted(), 1)
        self.assertEqual(store.run("20260101-000000-abcdef")["state"], "incomplete")


class StagingTests(unittest.TestCase):
    def test_staging_checks_adapters_and_writes_runner_hooks(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            shape = {"llama.block_count": 1, "llama.embedding_length": 4}
            weights = gguf_file(base / "weights", {"general.architecture": "llama", **shape},
                                {"blk.0.attn_q.weight": (4, 4)})
            adapter_dir = base / "stage/adapters"
            adapter_dir.mkdir(parents=True)
            adapter = gguf_file(adapter_dir / "pending", {"general.architecture": "llama", "general.type": "adapter",
                                                          "adapter.type": "lora", **shape},
                                {"blk.0.attn_q.weight.lora_a": (4, 2), "blk.0.attn_q.weight.lora_b": (2, 4)})
            from hashlib import sha256
            digest, model = sha256(adapter.read_bytes()).hexdigest(), sha256(weights.read_bytes()).hexdigest()
            adapter.rename(adapter_dir / f"{digest}.gguf")
            (base / "ollama/models/blobs").mkdir(parents=True)
            weights.rename(base / f"ollama/models/blobs/sha256-{model}")
            recipe = {**RECIPE, "name": "tiny", "model": {**RECIPE["model"], "sha256": model},
                      "adapters": [{**RECIPE["adapters"][0], "sha256": digest,
                                    "size": (adapter_dir / f"{digest}.gguf").stat().st_size}]}
            (base / "stage/recipes").mkdir()
            (base / "stage/experiments").mkdir()
            (base / "stage/recipes/tiny.json").write_text(json.dumps(recipe))
            (base / "stage/experiments/check.json").write_text(json.dumps({**EXPERIMENT, "name": "check",
                                                                            "recipe": "tiny"}))
            with patch.object(controller, "CONFIG", base / "volume"), redirect_stdout(io.StringIO()):
                self.assertEqual(client.main(["stage", "--source", str(base / "stage"),
                                              "--ollama", str(base / "ollama")]), 0)
            self.assertEqual((base / f"volume/runner/{model}").read_text(), f"{digest}.gguf\n")
            self.assertTrue((base / f"volume/adapters/{digest}.gguf").is_file())
            self.assertTrue((base / "volume/experiments/check.json").is_file())
            # A wrong shape is refused before anything is staged.
            wrong = gguf.read_header(adapter_dir / f"{digest}.gguf")
            with self.assertRaises(gguf.GGUFError):
                gguf.check_adapter(gguf.Header(3, {"general.architecture": "llama"},
                                               {"blk.0.attn_q.weight": (8, 4)}), wrong)


class TelemetryTests(unittest.TestCase):
    def test_runs_become_stable_genai_traces_with_experiment_items(self):
        exporter = otlp.Exporter("http://collector:4318", {}, "loaf-rx")
        example = {"name": "glass", "prompt_ids": [1, 2], "candidates": [{"text": " in"}, {"text": " was"}]}
        observation = {"arm": "base", "repeat": 0, "sequence": 1, "route": "top-k", "margin": -4.0,
                       "logprobs": [-5.0, -1.0], "score_stage": "pre-sampling", "prompt_n": 2}
        span = otlp.arm_span("run", observation, example, 1, 2, {"temperature": 0, "seed": 1,
                                                                 "lora": [{"id": 0, "scale": 0.0}]})
        spans = exporter.spans("run", EXPERIMENT, {"state": "completed"}, [span], {"model": "m"})
        self.assertEqual(len(spans), 2)
        attributes = {item["key"]: item["value"] for item in spans[0]["attributes"]}
        self.assertEqual(attributes["gen_ai.request.model"], {"stringValue": "m"})
        self.assertEqual(attributes["loaf.research.margin"], {"doubleValue": -4.0})
        self.assertEqual(attributes["langfuse.experiment.item.id"], {"stringValue": "glass/base/1"})
        self.assertEqual(attributes["gen_ai.usage.input_tokens"], {"intValue": "2"})
        again = exporter.spans("run", EXPERIMENT, {"state": "completed"}, [span], {"model": "m"})
        self.assertEqual(again[0]["traceId"], spans[0]["traceId"])
        self.assertFalse(exporter.langfuse)
        self.assertTrue(otlp.Exporter("http://x/api/public/otel", {}, "loaf").langfuse)


if __name__ == "__main__":
    unittest.main()
