"""The optional vLLM backend: settings, plans, the signed router's OpenAI mode and Open WebUI's connection sync."""

import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import dataclasses
import io
import json
from pathlib import Path
import sqlite3
import shutil
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock

from loaf import assets, cli, config, transfer, vllm
from tests import DATA, StockDefaultsTestCase

WEBUI = DATA / "docker/open-webui"


# Import one of Open WebUI's helper scripts from the packaged image sources.
def load_script(name: str, label: str):
    spec = importlib.util.spec_from_file_location(label, WEBUI / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODEL = config.VllmModel("qwen2.5-0.5b-instruct", "Qwen/Qwen2.5-0.5B-Instruct-GGUF", "9" * 40, "Q4_K_M",
                         "Qwen/Qwen2.5-0.5B-Instruct", "7" * 40, "hermes")


class VllmSettingsTests(StockDefaultsTestCase):
    def load(self, text: str) -> config.Settings:
        folder = tempfile.TemporaryDirectory(prefix="loaf vllm ")
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "config.ini"
        path.write_text(text, encoding="utf-8")
        return config.load(Path(folder.name))

    # Open WebUI keeps no vLLM connection until vLLM is enabled; then it connects directly or through the router.
    def test_the_webui_connection_follows_the_login_service(self):
        self.assertEqual(config.Settings().compose_variables()["LOAF_WEBUI_VLLM_URL"], "")
        direct = config.Settings(vllm_enabled=True, vllm_model=MODEL).compose_variables()
        self.assertEqual(direct["LOAF_WEBUI_VLLM_URL"], "http://vllm:8000/v1")
        self.assertEqual(direct["LOAF_VLLM_NAME"], "qwen2.5-0.5b-instruct")
        routed = config.Settings(vllm_enabled=True, login_enabled=True).compose_variables()
        self.assertEqual(routed["LOAF_WEBUI_VLLM_URL"], "http://inference-vllm:8090/v1")

    # A moving branch, a path outside the volume and a GPU share of the whole card are refused.
    def test_invalid_settings_name_the_expected_value(self):
        for text, message in (
            ("model = Qwen/Qwen2.5-0.5B-Instruct", "unknown setting"),
            ("gpu_memory_utilization = 1", "between 0 and 1"),
            ("gpu_memory_utilization = 0", "positive"),
            ("max_model_len = 0", "positive"),
            ("cuda_device = 0,1", "one NVIDIA GPU"),
            ("adapters = sql=Owner/adapter@main", "40-character"),
            ("adapters = sql=../adapter", "NAME=FOLDER"),
            (f"adapters = sql=Owner/adapter@{'a' * 40}, sql=Owner/other@{'b' * 40}", "duplicate"),
            ("max_loras = 5", "must be at least"),
            ("max_lora_rank = 7", "vLLM LoRA rank"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(config.ConfigError, message):
                self.load(f"[vllm]\n{text}\n")

    def test_static_pins_and_names_reach_the_download_server_and_router(self):
        commit = "a" * 40
        def load(revision):
            settings = self.load(f"[vllm]\nenabled = true\nadapters = sql=Owner/adapter@{revision}\n")
            return vllm.with_model(settings, [MODEL], "models.ini")

        settings = load(commit)
        variables = settings.compose_variables()
        self.assertEqual(json.loads(variables["LOAF_VLLM_ADAPTERS"]), [["sql", "Owner/adapter", commit]])
        self.assertEqual(json.loads(variables["LOAF_VLLM_NAMES"]), [MODEL.name, "sql"])
        others = [load("b" * 40), dataclasses.replace(settings, vllm_model=dataclasses.replace(MODEL, quantization="Q8_0"))]
        for other in others:
            self.assertNotEqual(variables["LOAF_VLLM_DEPLOYMENT"], other.compose_variables()["LOAF_VLLM_DEPLOYMENT"])
        for models in ([], [MODEL, MODEL]):
            with self.assertRaisesRegex(config.ConfigError, "needs one model with backend = vllm"):
                vllm.with_model(settings, models, "models.ini")
        with self.assertRaisesRegex(config.ConfigError, "must differ"):
            vllm.with_model(settings, [dataclasses.replace(MODEL, name="sql")], "models.ini")

    # model_gguf selects GGUF based on model_safetensors, which alone is served itself.
    def test_model_ini_selects_gguf_or_safetensors(self):
        def read(entry):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "models.ini"
                path.write_text("[models.default]\nmodel_gguf = hf.co/test/ollama:Q4_K_M\n"
                                f"[models.v]\nbackend = vllm\n{entry}")
                return cli.read_model_file(path)

        gguf = f"model_gguf = hf.co/Owner/base-GGUF:Q4_K_M\nrevision_gguf = {'a' * 40}\n"
        base = f"name = chat\nmodel_safetensors = hf.co/Owner/base\nrevision_safetensors = {'b' * 40}\n"
        ollama, models = read(gguf + base)
        self.assertEqual(ollama, [cli.Model("hf.co/test/ollama:Q4_K_M")])
        self.assertEqual(models, [config.VllmModel("chat", "Owner/base-GGUF", "a" * 40, "Q4_K_M", "Owner/base", "b" * 40,
                                                   original_name="chat")])
        # Changing backend alone moves the entry to Ollama, also away from the fallback set.
        with tempfile.TemporaryDirectory() as folder:
            switched = Path(folder) / "models.ini"
            entry = "[models.default]\nmodel_gguf = hf.co/test/ollama:Q4_K_M\n[models.v]\nbackend = {}\n"
            switched.write_text(entry.format("ollama") + gguf + base + "tool_call_parser = hermes\n")
            moved = cli.Model("hf.co/Owner/base-GGUF:Q4_K_M", "chat:latest", "Owner/base")
            self.assertEqual(cli.read_model_file(switched), ([moved], []))
            switched.write_text(entry.format("other") + gguf + base)
            with self.assertRaisesRegex(cli.ModelFileError, "expected ollama or vllm"):
                cli.read_model_file(switched)
        # Ollama's entries keep the original model for the shared-base check, and reject a moving revision.
        path = Path(tempfile.mkdtemp()) / "models.ini"
        self.addCleanup(shutil.rmtree, path.parent)
        entry = "[models.a]\nmodel_gguf = hf.co/Owner/a-GGUF:Q4_K_M\nmodel_safetensors = hf.co/Owner/a\nrevision_safetensors = "
        path.write_text(entry + "c" * 40)
        self.assertEqual(cli.read_models(path), [cli.Model("hf.co/Owner/a-GGUF:Q4_K_M", base_model="Owner/a")])
        path.write_text(entry + "main")
        with self.assertRaisesRegex(cli.ModelFileError, "revision_safetensors: .*40-character"):
            cli.read_models(path)
        self.assertEqual(read(base)[1], [config.VllmModel("chat", "Owner/base", "b" * 40, original_name="chat")])
        self.assertEqual(read(base + "vllm_quantization = fp8\n")[1][0].vllm_quantization, "fp8")
        upper = read(base.replace("chat", "Chat-4B"))[1][0]
        self.assertEqual((upper.name, upper.original_name), ("chat-4b", "Chat-4B"))
        self.assertEqual(read(base + "tool_call_parser = hermes\n")[1][0].tool_call_parser, "hermes")
        for entry, message in (
            (f"name = chat\n{gguf}", "also needs model_safetensors, revision_safetensors"),
            (base + "model_gguf = hf.co/Owner/base-GGUF:Q4_K_M\n", "also needs revision_gguf"),
            (base + gguf.replace(":Q4_K_M", ""), "owner/repository:quantization"),
            (base + gguf.replace("hf.co/Owner", ".."), "invalid model_gguf"),
            (base.replace("b" * 40, "main"), "revision_safetensors: .*40-character"),
            (base.replace("Owner/base", "../x/y"), "model_safetensors: .*OWNER/NAME"),
            (base.replace("hf.co/", ""), "expected hf.co/OWNER/REPO"),
            (base.replace("chat", "Chat:latest"), "lowercase name"),
            (base + "vllm_quantization = q4\n", "vllm_quantization: expected fp8"),
            (base + gguf + "vllm_quantization = fp8\n", "applies to safetensors"),
            (base + "tool_call_parser = --x\n", "tool_call_parser: expected"),
            (base + "model = hf.co/Owner/base\n", "unknown key model"),
        ):
            with self.subTest(entry=entry), self.assertRaisesRegex(cli.ModelFileError, message):
                read(entry)

    def test_device_selection_reaches_compose(self):
        device = "GPU-07e04e03-3f1e-49c0-96d2-992ea3369ab4"
        self.assertEqual(config.Settings().compose_variables()["LOAF_VLLM_CUDA_DEVICE"], "0")
        self.assertEqual(self.load(f"[vllm]\ncuda_device = {device}\n").compose_variables()["LOAF_VLLM_CUDA_DEVICE"],
                         device)

    # vLLM's image needs NVIDIA's CUDA runtime.
    def test_cpu_and_rocm_serving_cannot_start_vllm(self):
        self.assertIsNone(vllm.serving_problem(config.Settings(), cpu=True))
        self.assertIsNone(vllm.serving_problem(config.Settings(vllm_enabled=True), cpu=False))
        self.assertIn("--cpu", vllm.serving_problem(config.Settings(vllm_enabled=True), cpu=True))
        self.assertIn("gpu_backend = cuda",
                      vllm.serving_problem(config.Settings(vllm_enabled=True, gpu_backend="rocm"), cpu=False))


class VllmPlanTests(StockDefaultsTestCase):
    @staticmethod
    def arguments(steps, action):
        return [argument for step in steps if step.arguments[:1] == (action,) for argument in step.arguments]

    # vLLM builds and serves with the serving profiles, and a disabled vLLM is stopped.
    def test_serving_starts_vllm_and_its_router_with_the_login_service(self):
        self.assertIn(vllm.SERVICE, cli.plan("build", vllm_server=True)[0].arguments)
        self.assertNotIn(vllm.SERVICE, cli.plan("build", vllm_server=False)[0].arguments)

        direct = cli.plan("offline", vllm_server=True)
        self.assertIn(vllm.SERVICE, self.arguments(direct, "up"))
        self.assertNotIn(vllm.ROUTER, self.arguments(direct, "up"))
        self.assertIn(vllm.PROFILE, direct[-2].profiles)

        routed = cli.plan("online", vllm_server=True, login_server=True)
        self.assertIn(vllm.SERVICE, self.arguments(routed, "up"))
        self.assertIn(vllm.ROUTER, self.arguments(routed, "up"))

        disabled = cli.plan("offline", vllm_server=False, login_server=True)
        self.assertNotIn(vllm.SERVICE, self.arguments(disabled, "up"))
        self.assertIn(vllm.ROUTER, self.arguments(disabled, "stop"))
        # The download profile frees the GPU for nothing else, but vLLM serves only with a serving profile.
        self.assertIn(vllm.SERVICE, self.arguments(cli.plan("download", [cli.Model("tinyllama")], vllm_server=True),
                                                   "stop"))

    # Stopping one profile keeps vLLM while the other one serves.
    def test_stop_keeps_vllm_while_the_other_profile_serves(self):
        def stopped(**options):
            return cli.plan("stop", serving="offline", vllm_server=True, login_server=True, **options)[-1].arguments

        self.assertNotIn(vllm.SERVICE, stopped(stop_terminal=False))
        self.assertIn(vllm.SERVICE, stopped(stop_terminal=True))
        self.assertIn(vllm.ROUTER, stopped(stop_terminal=True))
        self.assertIn(vllm.SERVICE, cli.plan("restart", serving="offline", vllm_server=True)[-2].arguments)

    # --cpu fails before any change while vLLM is enabled.
    def test_cpu_serving_with_vllm_is_refused_before_any_change(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / "config/config.ini").write_text("[vllm]\nenabled = true\n", encoding="utf-8")
            with mock.patch("loaf.cli.execute_plan") as executed, redirect_stderr(io.StringIO()) as errors, \
                    self.assertRaises(SystemExit):
                cli.main(["--project-dir", str(project), "run", "offline", "--cpu", "--dry-run"])
        self.assertIn("needs an NVIDIA GPU", errors.getvalue())
        executed.assert_not_called()

    def test_shared_base_requires_opt_in_even_without_login(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            ini = project / "config/config.ini"
            base_config = ("[login]\nenabled = false\n[terminal_server]\nenabled = false\n[mcpo]\nenabled = false\n"
                           "[vllm]\nenabled = true\n")
            ini.write_text(base_config)
            catalogue = project / "config/models.ini"
            for entry in ("model_gguf = hf.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF:Q4_K_M\n",
                          "model_gguf = hf.co/mirror/renamed:Q4_K_M\nmodel_safetensors = hf.co/Qwen/Qwen2.5-0.5B-Instruct\n"):
                catalogue.write_text("[models.test]\nname = chat\n" + entry + "[models.vllm]\nbackend = vllm\n"
                                     f"name = served\nmodel_gguf = hf.co/{MODEL.repository}:Q4_K_M\n"
                                     f"revision_gguf = {MODEL.revision}\nmodel_safetensors = hf.co/{MODEL.base_model}\n"
                                     f"revision_safetensors = {MODEL.base_revision}\n")
                for action in ("run", "restart"):
                    arguments = ["--project-dir", str(project), action, "offline", "--dry-run"]
                    with (self.subTest(entry=entry, action=action), mock.patch("loaf.cli.execute_plan") as execute,
                          redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit)):
                        cli.main(arguments)
                    self.assertIn("share a base model", errors.getvalue())
                    execute.assert_not_called()

            ini.write_text(base_config + "allow_duplicate_base = true\n")
            with mock.patch("loaf.cli.execute_plan") as execute:
                status = cli.main(["--project-dir", str(project), "run", "offline", "--dry-run"])
            self.assertEqual(status, 0)
            execute.assert_called_once()

    # The vllm download part runs only when vLLM is enabled, as a removed one-off container.
    def test_download_part_runs_the_checkpoint_download(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            ini = project / "config/config.ini"
            ini.write_text("[vllm]\nenabled = false\n", encoding="utf-8")
            with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
                cli.main(["--project-dir", str(project), "download", "vllm", "--dry-run"])
            self.assertIn("requires [vllm] enabled = true", errors.getvalue())

            ini.write_text("[vllm]\nenabled = true\n", encoding="utf-8")
            models = (assets.config_dir() / "models.ini").read_text().replace("name = qwen", "name = Qwen")
            (project / "config/models.ini").write_text(models)
            with mock.patch("loaf.cli.execute_plan") as executed, redirect_stderr(io.StringIO()) as output:
                self.assertEqual(cli.main(["--project-dir", str(project), "download", "vllm", "--dry-run"]), 0)
            self.assertIn("Info: vLLM serves qwen2.5-0.5b-instruct (Qwen2.5-0.5b-instruct in lower case).", output.getvalue())
        steps = [step for call in executed.call_args_list for step in call.args[1]]
        self.assertEqual([step.arguments for step in steps], [("run", "--rm", vllm.DOWNLOAD_SERVICE)])
        self.assertEqual(steps[0].profiles, (vllm.DOWNLOAD_PROFILE,))


class VllmBackupTests(StockDefaultsTestCase):
    # The vllm type follows [vllm] enabled and include_in_backup; a named type stays selectable.
    def test_backups_carry_the_checkpoints_while_vllm_is_enabled(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            self.assertNotIn("vllm", transfer.default_backup_types(project, terminal=False))
            self.assertIn("vllm", transfer.default_backup_types(project, terminal=False, vllm_enabled=True))
        self.assertNotIn("vllm", transfer.expand_types(["volumes"]))
        self.assertIn("vllm", transfer.expand_types(["volumes"], vllm_available=True))
        self.assertEqual(transfer.expand_types(["vllm"]), ("vllm",))
        self.assertIn("vllm", transfer.PORTABLE_TYPES)
        self.assertEqual(transfer.MANAGED_VOLUMES["vllm"], {"vllm": "data"})
        # A restore accepts the vLLM image of its namespace.
        tags = {f"{image}:lab": {"linux/amd64"} for image in (*transfer.IMAGES, vllm.IMAGE)}
        self.assertEqual(transfer.check_image_tags(tags, "loaf-lab"), tags)


# A stand-in for vLLM that records each request and answers its model listing and completions.
class Backend(BaseHTTPRequestHandler):
    requests: list = []
    deployment = "a" * 64

    def log_message(self, *args):
        pass

    def answer(self, value):
        status = 200 if self.headers.get("Authorization") == f"Bearer {self.deployment}" else 401
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Backend.requests.append(("GET", self.path, None, dict(self.headers)))
        self.answer({"object": "list", "data": [{"id": name} for name in
                                                ("qwen2.5-0.5b-instruct", "sql", "lora-other")]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Backend.requests.append(("POST", self.path, body, dict(self.headers)))
        self.answer({"choices": [{"message": {"content": "ok"}}]})


class VllmRouterTests(unittest.TestCase):
    ORIGIN = "http://inference-vllm:8090"
    KEY = b"router test key " * 3
    DEPLOYMENT = "a" * 64

    def setUp(self):
        # The router imports the assertions from Open WebUI's package, where the image installs them.
        identity = load_script("inference_identity.py", "open_webui.utils.inference_identity")
        catalogue = load_script("inference_catalogue.py", "open_webui.utils.inference_catalogue")
        packages = {"open_webui": ModuleType("open_webui"), "open_webui.utils": ModuleType("open_webui.utils"),
                    "open_webui.utils.inference_identity": identity, "open_webui.utils.inference_catalogue": catalogue}
        patcher = mock.patch.dict(sys.modules, packages)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.identity = identity
        router = load_script("inference_router.py", "loaf_inference_router_test")

        Backend.requests = []
        backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        self.serve(backend)
        environment = {"LOAF_INFERENCE_UPSTREAM": f"http://127.0.0.1:{backend.server_port}",
                       "LOAF_INFERENCE_ORIGIN": self.ORIGIN, "LOAF_INFERENCE_API": "openai",
                       "LOAF_VLLM_DEPLOYMENT": self.DEPLOYMENT,
                       "LOAF_INFERENCE_MODELS": json.dumps(["qwen2.5-0.5b-instruct", "sql"])}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "key").write_bytes(self.KEY)
        environment["LOAF_INFERENCE_KEY_FILE"] = str(Path(folder.name) / "key")

        # main() configures the class and serves on 8090; serve a subclass on a free port instead.
        handler = type("Router", (router.Router,), {"log_message": lambda *args: None})
        with mock.patch.dict(router.os.environ, environment), \
                mock.patch.object(router, "Router", handler), \
                mock.patch.object(router, "ThreadingHTTPServer", side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                router.main()
        self.router = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.serve(self.router)

    def serve(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def request(self, method, path, body=None, *, signed=True, audience=None, models=None, deployment=DEPLOYMENT):
        headers = {"Content-Type": "application/json"}
        if models is None:
            models = [body["model"]] if body else ["qwen2.5-0.5b-instruct", "sql"]
        if signed:
            headers[self.identity.HEADER] = self.identity.sign(self.KEY, audience or self.ORIGIN, "a" * 64,
                                                              method, path, models=models, deployment=deployment)
        connection = HTTPConnection("127.0.0.1", self.router.server_port, timeout=10)
        try:
            connection.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_signed_requests_reach_only_configured_base_and_adapter_names(self):
        self.assertEqual(self.request("GET", "/v1/models", signed=False)[0], 401)
        self.assertEqual(self.request("GET", "/v1/models", audience="http://inference-online:8090")[0], 401)
        status, listing = self.request("GET", "/v1/models")
        self.assertEqual((status, [row["id"] for row in listing["data"]]), (200, ["qwen2.5-0.5b-instruct", "sql"]))

        chat = {"model": "qwen2.5-0.5b-instruct", "messages": [{"role": "user", "content": "hi"}],
                "keep_alive": "5m"}
        self.assertEqual(self.request("POST", "/v1/chat/completions", chat)[0], 200)
        method, path, body, headers = Backend.requests[-1]
        self.assertEqual((method, path, body["model"]), ("POST", "/v1/chat/completions", "qwen2.5-0.5b-instruct"))
        self.assertNotIn("keep_alive", body)
        self.assertNotIn(self.identity.HEADER, headers)
        self.assertEqual(headers["Authorization"], f"Bearer {self.DEPLOYMENT}")
        self.assertEqual(self.request("POST", "/v1/chat/completions", {**chat, "model": "sql"})[0], 200)
        self.assertEqual(Backend.requests[-1][2]["model"], "sql")

        # Names are exact: no tag completion as for Ollama, and no other served adapter.
        for model in ("qwen2.5-0.5b-instruct:latest", "Qwen2.5-0.5B-Instruct", "lora-other"):
            with self.subTest(model=model):
                self.assertEqual(self.request("POST", "/v1/chat/completions", {**chat, "model": model})[0], 404)

    # vLLM's adapter, tokenizer and Ollama routes stay unreachable even with a valid assertion.
    def test_other_routes_stay_unreachable(self):
        count = len(Backend.requests)
        for method, path in (("POST", "/v1/load_lora_adapter"), ("POST", "/tokenize"), ("POST", "/api/chat"),
                             ("POST", "/v1/embeddings"), ("GET", "/metrics"), ("GET", "/api/tags")):
            with self.subTest(path=path):
                body = {"model": "qwen2.5-0.5b-instruct"} if method == "POST" else None
                self.assertEqual(self.request(method, path, body)[0], 404)
        self.assertEqual(len(Backend.requests), count)
        with mock.patch.object(Backend, "deployment", "b" * 64):
            self.assertEqual(self.request("GET", "/v1/models", models=["sql"])[0], 503)

    def test_listing_and_completions_are_bound_to_approved_aliases_and_deployment(self):
        status, listing = self.request("GET", "/v1/models", models=["sql"])
        self.assertEqual((status, listing["data"]), (200, [{"id": "sql"}]))
        status, listing = self.request("GET", "/v1/models", models=[])
        self.assertEqual((status, listing["data"]), (200, []))
        count = len(Backend.requests)
        chat = {"model": "qwen2.5-0.5b-instruct", "messages": [{"role": "user", "content": "hi"}]}
        self.assertEqual(self.request("POST", "/v1/chat/completions", chat, models=["sql"])[0], 403)
        self.assertEqual(self.request("GET", "/v1/models", deployment="b" * 64)[0], 403)
        self.assertEqual(self.request("GET", "/v1/models", deployment=None)[0], 403)
        self.assertEqual(len(Backend.requests), count)


class VllmWebUITests(unittest.TestCase):
    def test_direct_ollama_transport_uses_the_same_approved_catalogue(self):
        catalogue = load_script("inference_catalogue.py", "direct_ollama_catalogue")
        origin = "http://ollama-offline:11434"
        listing = {"models": [{"model": "allowed:latest"}, {"model": "duplicate:latest"}]}
        selected = json.dumps({"model": "Allowed", "name": "duplicate", "keep_alive": 0})
        with (mock.patch.object(catalogue, "DIRECT_MODELS", frozenset({"allowed:latest"})),
              mock.patch.object(catalogue, "DIRECT_ORIGIN", origin)):
            self.assertEqual(catalogue.direct_listing(origin + "/api/tags", listing),
                             {"models": [{"model": "allowed:latest"}]})
            self.assertEqual(json.loads(catalogue.direct_request(origin + "/api/generate", "POST", selected)),
                             {"model": "allowed:latest", "keep_alive": 0})
            for url, body in ((origin + "/api/chat", '{"model":"duplicate"}'),
                              (origin + "/api/create", selected), ("http://other:11434/api/generate", selected)):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    catalogue.direct_request(url, "POST", body)
        with mock.patch.object(catalogue, "DIRECT_MODELS", None):
            self.assertIs(catalogue.direct_listing(origin + "/api/tags", listing), listing)
            self.assertEqual(catalogue.direct_request(origin + "/api/create", "POST", selected), selected)

    # Open WebUI signs its OpenAI requests for the vLLM router's origin only, with that origin as the audience.
    def test_assertions_are_signed_for_the_vllm_router_origin(self):
        identity = load_script("inference_identity.py", "inference_identity_vllm_test")
        issuer = "https://login.example.test/auth/v1"
        with tempfile.TemporaryDirectory() as directory:
            key = b"inference test key" * 2
            path = Path(directory) / "key"
            path.write_bytes(key)
            user = SimpleNamespace(id="local", role="user", oauth={"oidc": {"sub": "A" * 24}})
            actor = SimpleNamespace(auth_type="jwt", user=user, claims={"loaf_issuer": issuer, "auth_method": "oauth"})
            request = SimpleNamespace(state=actor, headers={})
            with (mock.patch.object(identity, "ORIGIN", "http://inference-online:8090"),
                  mock.patch.object(identity, "VLLM_ORIGIN", "http://inference-vllm:8090"),
                  mock.patch.object(identity, "VLLM_DEPLOYMENT", "a" * 64),
                  mock.patch.object(identity, "VLLM_MODELS", ("sql", "banking")),
                  mock.patch.object(identity, "ISSUER", issuer), mock.patch.object(identity, "KEY_FILE", str(path))):
                filter_models = mock.AsyncMock(return_value=[{"id": "tenant.sql"}])
                headers, gateway = asyncio.run(identity.vllm_forwarded_headers(
                    {"Authorization": "Bearer "}, "http://inference-vllm:8090/v1/chat/completions", "POST",
                    request, user, {"prefix_id": "tenant"}, filter_models, '{"model":"sql"}'))
                filter_models.assert_awaited_once_with({"data": [{"id": "tenant.sql"}]}, user)
                self.assertTrue(gateway)
                self.assertEqual(list(headers), [identity.HEADER])
                token = headers[identity.HEADER]
                claims = identity.authenticate(key, "http://inference-vllm:8090", token, "POST",
                                               "/v1/chat/completions")
                self.assertEqual(claims["models"], ["sql"])
                self.assertEqual(claims["deployment"], "a" * 64)
                routing = identity.vllm_routing_models("http://inference-vllm:8090/v1",
                                                       {"data": [{"id": "sql"}]})
                self.assertEqual([model["id"] for model in routing["data"]], ["sql", "banking"])
                response = {"error": "gateway rejected credentials"}
                self.assertIs(identity.vllm_routing_models("http://inference-vllm:8090/v1", response), response)
                self.assertIsNone(identity.authenticate(key, "http://inference-online:8090", token, "POST",
                                                        "/v1/chat/completions"))
                # A direct vLLM address or another host gets neither an assertion nor a changed header.
                self.assertEqual(identity.forwarded_headers({"Authorization": "Bearer x"}, "http://vllm:8000/v1/models",
                                                            "GET", request, user),
                                 ({"Authorization": "Bearer x"}, False))

    # loaf's connection follows the setting; the administrator's connections and loaf's saved options stay.
    def test_webui_start_keeps_loaf_vllm_connection_current(self):
        connections = load_script("mcpo_connections.py", "loaf_vllm_connections_test")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            # Before Open WebUI's first start, the variables seed the connection.
            seeded = connections.environment({"LOAF_WEBUI_VLLM_URL": "http://vllm:8000/v1"}, path)
            self.assertEqual((seeded["ENABLE_OPENAI_API"], seeded["OPENAI_API_BASE_URLS"]),
                             ("true", "http://vllm:8000/v1"))
            self.assertNotIn("OPENAI_API_BASE_URLS", connections.environment({}, path))

            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                db.executemany("INSERT INTO config VALUES (?, ?)", (
                    (connections.OPENAI_ENABLE_KEY, "false"),
                    (connections.OPENAI_BASE_URLS_KEY, json.dumps(["https://api.example.test/v1",
                                                                    "http://vllm:8000/v1"])),
                    (connections.OPENAI_API_KEYS_KEY, json.dumps(["admin key", ""])),
                    (connections.OPENAI_API_CONFIGS_KEY, json.dumps({"0": {"prefix_id": "ext"},
                                                                     "1": {"enable": True, "tags": ["gpu"]}})),
                ))
                db.commit()

                def saved(key):
                    return json.loads(db.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()[0])

                # With the login service, the router's address replaces the direct one; its options move along.
                # The OpenAI API was off, so the connection that it kept inactive is turned off by itself.
                connections.environment({"LOAF_WEBUI_VLLM_URL": "http://inference-vllm:8090/v1"}, path)
                self.assertEqual(saved(connections.OPENAI_BASE_URLS_KEY),
                                 ["https://api.example.test/v1", "http://inference-vllm:8090/v1"])
                self.assertEqual(saved(connections.OPENAI_API_KEYS_KEY), ["admin key", ""])
                self.assertEqual(saved(connections.OPENAI_API_CONFIGS_KEY),
                                 {"0": {"prefix_id": "ext", "enable": False}, "1": {"enable": True, "tags": ["gpu"]}})
                self.assertIs(saved(connections.OPENAI_ENABLE_KEY), True)

                # Without vLLM, loaf's connection goes and the administrator's stays as it is.
                connections.environment({}, path)
                self.assertEqual(saved(connections.OPENAI_BASE_URLS_KEY), ["https://api.example.test/v1"])
                self.assertEqual(saved(connections.OPENAI_API_KEYS_KEY), ["admin key"])
                self.assertEqual(saved(connections.OPENAI_API_CONFIGS_KEY), {"0": {"prefix_id": "ext", "enable": False}})

                # An administrator's active connection stays active once the OpenAI API is on.
                db.execute("UPDATE config SET value = ? WHERE key = ?",
                           (json.dumps({"0": {"enable": True}}), connections.OPENAI_API_CONFIGS_KEY))
                db.commit()
                connections.environment({"LOAF_WEBUI_VLLM_URL": "http://vllm:8000/v1"}, path)
                self.assertEqual(saved(connections.OPENAI_API_CONFIGS_KEY), {"0": {"enable": True}, "1": {"enable": True}})
                connections.environment({"LOAF_WEBUI_VLLM_URL": "http://vllm:8000/v1"}, path)
                self.assertEqual(saved(connections.OPENAI_BASE_URLS_KEY),
                                 ["https://api.example.test/v1", "http://vllm:8000/v1"])


# The image provides huggingface_hub.
HUB = ModuleType("huggingface_hub")
HUB.snapshot_download = mock.Mock()
HUB.list_repo_files = mock.Mock()


class VllmDownloadTests(unittest.TestCase):
    def test_server_checks_the_pinned_adapter_files_before_starting(self):
        with mock.patch.dict(sys.modules, {"huggingface_hub": HUB}):
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_static_test")
        base = ("Owner/base", "a" * 40)
        source = ("Owner/adapter", "b" * 40)
        settings = config.Settings(vllm_enabled=True, vllm_model=config.VllmModel("base", *base),
                                   vllm_adapters=(("sql", *source),))
        environment = {"LOAF_VLLM_MODEL": base[0], "LOAF_VLLM_REVISION": base[1],
                       "LOAF_VLLM_NAME": "base",
                       "VLLM_API_KEY": settings.compose_variables()["LOAF_VLLM_DEPLOYMENT"],
                       "LOAF_VLLM_ADAPTERS": json.dumps([["sql", *source]]),
                       "LOAF_VLLM_MAX_LORAS": "2", "LOAF_VLLM_MAX_CPU_LORAS": "4"}
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(script.os.environ, environment), \
                mock.patch.object(script, "MODELS", Path(root) / "models"), \
                mock.patch.object(script, "ADAPTERS", Path(root) / "adapters"), \
                mock.patch.object(script.sys, "argv", ["vllm-download.py", "serve"]), \
                mock.patch.object(script.os, "execvp") as execute:
            checkpoint = script.directory(*base)
            checkpoint.mkdir(parents=True)
            (checkpoint / "config.json").write_text('{"model_type":"test"}')
            (checkpoint / "model.safetensors").write_bytes(b"fixture")
            (checkpoint / script.BASE_MANIFEST).write_text(script.canonical_json(script.base_manifest(checkpoint, base)))
            _, _, adapter = next(script.adapter_entries(base))
            adapter.mkdir(parents=True)
            for name in script.ADAPTER_FILES:
                (adapter / name).write_bytes(b"fixture")
            (adapter / "loaf-adapter.json").write_text(json.dumps(script.adapter_manifest(adapter, source, base, 16)))
            self.assertEqual(script.main(), 0)
            execute.assert_called_once_with("vllm", ["vllm", "serve", str(checkpoint), "--enable-lora",
                "--max-loras", "2", "--max-lora-rank", "16", "--max-cpu-loras", "4", "--lora-modules", f"sql={adapter}"])
            execute.reset_mock()
            with mock.patch.dict(script.os.environ, {"VLLM_API_KEY": "0" * 64}), redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(script.main(), 2)
            self.assertIn("does not match the configured model pins", errors.getvalue())
            (checkpoint / "model.safetensors").write_bytes(b"changed")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(script.main(), 2)
            self.assertIn("differs from its manifest", errors.getvalue())
            (checkpoint / "model.safetensors").write_bytes(b"fixture")
            (adapter / "adapter_model.safetensors").write_bytes(b"changed")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(script.main(), 2)
            self.assertIn("failed its staged identity", errors.getvalue())
            execute.assert_not_called()

    # An operator's own adapter is staged once; its folder name then always means the same files.
    def test_own_adapters_are_staged_once(self):
        with mock.patch.dict(sys.modules, {"huggingface_hub": HUB}):
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_local_test")
        base = ("Owner/base", "a" * 40)
        self.assertTrue(script.trained_on("owner/BASE", base))
        self.assertTrue(script.trained_on(f"/vllm/models/Owner--base/{'a' * 40}/", base))
        for other in ("Owner/other", f"/vllm/models/Owner--base/{'b' * 40}", "base"):
            self.assertFalse(script.trained_on(other, base))
        environment = {"LOAF_VLLM_MODEL": base[0], "LOAF_VLLM_REVISION": base[1], "LOAF_VLLM_NAME": "base",
                       "LOAF_VLLM_ADAPTERS": json.dumps([["sql", "sql-v1", ""]]), "VLLM_API_KEY": "",
                       "LOAF_VLLM_LOAD_QUANTIZATION": "fp8", "LOAF_VLLM_MAX_LORAS": "2", "LOAF_VLLM_MAX_CPU_LORAS": "4"}
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(script.os.environ, environment), \
                mock.patch.object(script, "MODELS", Path(root) / "models"), \
                mock.patch.object(script, "ADAPTERS", Path(root) / "adapters"), \
                mock.patch.object(script, "LOCAL_ADAPTERS", Path(root) / "local"), \
                mock.patch.object(script, "validate_adapter", return_value=8), \
                mock.patch.object(script, "stage_base"), mock.patch.object(script, "verify_base"), \
                mock.patch.object(script.os, "execvp") as execute, redirect_stdout(io.StringIO()):
            def run(*arguments):
                with mock.patch.object(script.sys, "argv", ["vllm-download.py", *arguments]), \
                        redirect_stderr(io.StringIO()) as errors:
                    return script.main(), errors.getvalue()

            self.assertIn("neither staged nor in", run()[1])
            local = Path(root) / "local/sql-v1"
            local.mkdir(parents=True)
            for name in script.ADAPTER_FILES:
                (local / name).write_bytes(b"first")
            self.assertEqual(run(), (0, ""))
            (local / script.ADAPTER_FILES[1]).write_bytes(b"second")
            status, message = run()
            self.assertEqual(status, 2)
            self.assertIn("another folder name", message)
            shutil.rmtree(local)
            self.assertEqual(run(), (0, ""))
            self.assertEqual(run("serve"), (0, ""))
            command = execute.call_args.args[1]
            self.assertIn("fp8", command)
            self.assertIn(f"sql={root}/adapters/Owner/base/{'a' * 40}/.local/sql-v1", command)

    def test_download_mounts_only_own_adapters(self):
        commit = "a" * 40
        settings = config.Settings(vllm_adapters=(("sql", "sql-v1", ""), ("hub", "Owner/adapter", commit)))
        with tempfile.TemporaryDirectory() as root:
            layer = Path(root)
            with vllm.local_adapters(settings, [layer]) as folder:
                self.assertIsNone(folder)
            adapter = layer / vllm.ADAPTERS_DIR / "sql-v1"
            adapter.mkdir(parents=True)
            (adapter / "adapter_config.json").write_text("{}")
            with self.assertRaisesRegex(config.ConfigError, "has no adapter_model.safetensors"), \
                    vllm.local_adapters(settings, [layer]):
                pass
            (adapter / "adapter_model.safetensors").write_bytes(b"weights")
            (adapter / "training.log").write_text("private")
            with vllm.local_adapters(settings, [layer]) as folder:
                self.assertEqual(sorted(str(path.relative_to(folder)) for path in folder.rglob("*")),
                                 ["sql-v1", "sql-v1/adapter_config.json", "sql-v1/adapter_model.safetensors"])

    # A GGUF model serves its own file with the base model's configuration and tokenizer.
    def test_server_starts_the_pinned_gguf_file(self):
        with mock.patch.dict(sys.modules, {"huggingface_hub": HUB}):
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_gguf_test")
        settings = config.Settings(vllm_enabled=True, vllm_model=MODEL)
        variables = settings.compose_variables()
        environment = {key: value for key, value in variables.items() if key.startswith("LOAF_VLLM_")}
        environment["VLLM_API_KEY"] = variables["LOAF_VLLM_DEPLOYMENT"]
        gguf = ("Q4_K_M", (MODEL.base_model, MODEL.base_revision))
        base = (MODEL.repository, MODEL.revision)
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(script.os.environ, environment), \
                mock.patch.object(script, "MODELS", Path(root)), \
                mock.patch.object(script.sys, "argv", ["vllm-download.py", "serve"]), \
                mock.patch.object(script.os, "execvp") as execute:
            checkpoint = script.directory(*base, gguf)
            checkpoint.mkdir(parents=True)
            (checkpoint / "config.json").write_text("{}")
            (checkpoint / "base-q4_k_m.gguf").write_bytes(b"weights")
            manifest = script.base_manifest(checkpoint, base, gguf)
            self.assertEqual((manifest["representation"], manifest["weights"]), ("gguf", ["base-q4_k_m.gguf"]))
            (checkpoint / script.BASE_MANIFEST).write_text(script.canonical_json(manifest))
            self.assertEqual(script.main(), 0)
            execute.assert_called_once_with("vllm", ["vllm", "serve", str(checkpoint / "base-q4_k_m.gguf"),
                "--tokenizer", str(checkpoint), "--hf-config-path", str(checkpoint),
                "--enable-auto-tool-choice", "--tool-call-parser", "hermes"])
            execute.reset_mock()
            (checkpoint / "base-q4_k_m.gguf").write_bytes(b"changed")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(script.main(), 2)
            self.assertIn("differs from its manifest", errors.getvalue())
            execute.assert_not_called()

        files = ["m-Q4_K_M.gguf", "m-Q4_K_S.gguf", "m-IQ4_K_M.gguf", "mq4_k_m.gguf.txt", "s-Q8_0-00001-of-00002.gguf",
                 "s-Q8_0-00002-of-00002.gguf"]
        for tag in ("q4_k_m", "m-Q4_K_M.gguf"):
            self.assertEqual(script.gguf_file(files, tag), "m-Q4_K_M.gguf")
        for quantization in ("Q5_K_M", "Q8_0"):
            with self.assertRaisesRegex(ValueError, "expected one GGUF file"):
                script.gguf_file(files, quantization)

    def test_base_manifest_binds_checkpoint_revision_tokenizer_and_template(self):
        with mock.patch.dict(sys.modules, {"huggingface_hub": HUB}):
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_manifest_test")
        base = ("Owner/base", "a" * 40)
        with tempfile.TemporaryDirectory() as root:
            checkpoint = Path(root)
            (checkpoint / "config.json").write_text('{"quantization_config":{"quant_method":"awq"}}')
            (checkpoint / "model.safetensors").write_bytes(b"weights")
            (checkpoint / "tokenizer_config.json").write_text('{"chat_template":"{{ messages }}"}')
            (checkpoint / "chat_template.jinja").write_text("{{ messages }}")
            manifest = script.base_manifest(checkpoint, base)
            self.assertEqual(manifest["source"], {"repository": "Owner/base", "revision": "a" * 40})
            self.assertEqual(manifest["weights"], ["model.safetensors"])
            self.assertEqual(manifest["tokenizer"], ["tokenizer_config.json"])
            self.assertEqual(manifest["chat_template"]["files"], ["chat_template.jinja"])
            self.assertEqual(manifest["quantization"]["quantization_config"]["quant_method"], "awq")
            self.assertNotEqual(manifest["identity"], script.base_manifest(checkpoint, (base[0], "b" * 40))["identity"])
            (checkpoint / "tokenizer_config.json").write_text('{"chat_template":"changed"}')
            changed = script.base_manifest(checkpoint, base)
            self.assertNotEqual(changed["chat_template"]["inline_sha256"], manifest["chat_template"]["inline_sha256"])
            self.assertNotEqual(changed["identity"], manifest["identity"])

    # Only a repository name and a full commit reach Hugging Face; the checkpoint path cannot leave the volume.
    def test_download_refuses_unpinned_or_unsafe_names(self):
        # The checks run before any download.
        with mock.patch.dict(sys.modules, {"huggingface_hub": HUB}):
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_download_test")
        for model, revision in (("../x/y", "a" * 40), ("Qwen/Qwen2.5-0.5B-Instruct", "main"),
                                ("Qwen/Qwen2.5-0.5B-Instruct", "A" * 40)):
            with self.subTest(model=model, revision=revision), \
                    mock.patch.dict(script.os.environ, {"LOAF_VLLM_MODEL": model, "LOAF_VLLM_REVISION": revision}), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(script.main(), 2)
        HUB.snapshot_download.assert_not_called()
        self.assertEqual(script.directory("Qwen/Qwen2.5-0.5B-Instruct", "a" * 40),
                         Path("/vllm/models/Qwen--Qwen2.5-0.5B-Instruct") / ("a" * 40))


if __name__ == "__main__":
    unittest.main()
