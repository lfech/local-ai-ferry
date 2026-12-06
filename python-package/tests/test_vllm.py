"""The optional vLLM backend: settings, plans, the signed router's OpenAI mode and Open WebUI's connection sync."""

from contextlib import closing, redirect_stderr
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock

from loaf import cli, config, transfer, vllm
from tests import DATA, StockDefaultsTestCase

WEBUI = DATA / "docker/open-webui"


# Import one of Open WebUI's helper scripts from the packaged image sources.
def load_script(name: str, label: str):
    spec = importlib.util.spec_from_file_location(label, WEBUI / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
        direct = config.Settings(vllm_enabled=True).compose_variables()
        self.assertEqual(direct["LOAF_WEBUI_VLLM_URL"], "http://vllm:8000/v1")
        self.assertEqual(direct["LOAF_VLLM_NAME"], "qwen2.5-0.5b-instruct")
        routed = config.Settings(vllm_enabled=True, login_enabled=True).compose_variables()
        self.assertEqual(routed["LOAF_WEBUI_VLLM_URL"], "http://inference-vllm:8090/v1")

    # A moving branch, a path outside the volume and a GPU share of the whole card are refused.
    def test_invalid_settings_name_the_expected_value(self):
        for text, message in (
            ("revision = main", "40-character"),
            ("revision = 7AE557604ADF67BE50417F59C2C2F167DEF9A775", "40-character"),
            ("model = ../escape", "OWNER/NAME"),
            ("model = Qwen/Qwen2.5/extra", "OWNER/NAME"),
            ("name = Qwen:latest", "lowercase name"),
            ("gpu_memory_utilization = 1", "between 0 and 1"),
            ("gpu_memory_utilization = 0", "positive"),
            ("max_model_len = 0", "positive"),
            ("adapters = sql=Owner/adapter@main", "40-character"),
            (f"adapters = sql=Owner/adapter@{'a' * 40}, sql=Owner/other@{'b' * 40}", "duplicate"),
            (f"adapters = qwen2.5-0.5b-instruct=Owner/adapter@{'a' * 40}", "base model name"),
            ("max_loras = 5", "must be at least"),
            ("max_lora_rank = 7", "vLLM LoRA rank"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(config.ConfigError, message):
                self.load(f"[vllm]\n{text}\n")

    def test_static_pins_and_names_reach_the_download_server_and_router(self):
        commit = "a" * 40
        settings = self.load(f"[vllm]\nadapters = sql=Owner/adapter@{commit}\n")
        variables = settings.compose_variables()
        self.assertEqual(json.loads(variables["LOAF_VLLM_ADAPTERS"]), [["sql", "Owner/adapter", commit]])
        self.assertEqual(json.loads(variables["LOAF_VLLM_NAMES"]), [settings.vllm_name, "sql"])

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
            with mock.patch("loaf.cli.execute_plan") as executed:
                self.assertEqual(cli.main(["--project-dir", str(project), "download", "vllm", "--dry-run"]), 0)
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

    def log_message(self, *args):
        pass

    def answer(self, value):
        body = json.dumps(value).encode()
        self.send_response(200)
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

    def setUp(self):
        # The router imports the assertions from Open WebUI's package, where the image installs them.
        identity = load_script("inference_identity.py", "open_webui.utils.inference_identity")
        packages = {"open_webui": ModuleType("open_webui"), "open_webui.utils": ModuleType("open_webui.utils"),
                    "open_webui.utils.inference_identity": identity}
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

    def request(self, method, path, body=None, *, signed=True, audience=None):
        headers = {"Content-Type": "application/json"}
        if signed:
            headers[self.identity.HEADER] = self.identity.sign(self.KEY, audience or self.ORIGIN, "a" * 64,
                                                               method, path)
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


class VllmWebUITests(unittest.TestCase):
    # Open WebUI signs its OpenAI requests for the vLLM router's origin only, with that origin as the audience.
    def test_assertions_are_signed_for_the_vllm_router_origin(self):
        identity = load_script("inference_identity.py", "inference_identity_vllm_test")
        issuer = "https://login.example.test/auth/v1"
        with tempfile.TemporaryDirectory() as directory:
            key = b"inference test key" * 2
            path = Path(directory) / "key"
            path.write_bytes(key)
            user = SimpleNamespace(id="local", oauth={"oidc": {"sub": "A" * 24}})
            actor = SimpleNamespace(auth_type="jwt", user=user, claims={"loaf_issuer": issuer, "auth_method": "oauth"})
            request = SimpleNamespace(state=actor, headers={})
            with (mock.patch.object(identity, "ORIGIN", "http://inference-online:8090"),
                  mock.patch.object(identity, "VLLM_ORIGIN", "http://inference-vllm:8090"),
                  mock.patch.object(identity, "ISSUER", issuer), mock.patch.object(identity, "KEY_FILE", str(path))):
                headers, gateway = identity.forwarded_headers({"Authorization": "Bearer "},
                                                              "http://inference-vllm:8090/v1/chat/completions",
                                                              "POST", request, user)
                self.assertTrue(gateway)
                self.assertEqual(list(headers), [identity.HEADER])
                token = headers[identity.HEADER]
                self.assertIsNotNone(identity.authenticate(key, "http://inference-vllm:8090", token, "POST",
                                                           "/v1/chat/completions"))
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


class VllmDownloadTests(unittest.TestCase):
    def test_server_checks_the_pinned_adapter_files_before_starting(self):
        with mock.patch.dict(sys.modules, {"huggingface_hub": ModuleType("huggingface_hub")}):
            sys.modules["huggingface_hub"].snapshot_download = mock.Mock()
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_static_test")
        base = ("Owner/base", "a" * 40)
        source = ("Owner/adapter", "b" * 40)
        environment = {"LOAF_VLLM_MODEL": base[0], "LOAF_VLLM_REVISION": base[1],
                       "LOAF_VLLM_ADAPTERS": json.dumps([["sql", *source]]),
                       "LOAF_VLLM_MAX_LORAS": "2", "LOAF_VLLM_MAX_CPU_LORAS": "4"}
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(script.os.environ, environment), \
                mock.patch.object(script, "MODELS", Path(root) / "models"), \
                mock.patch.object(script, "ADAPTERS", Path(root) / "adapters"), \
                mock.patch.object(script.sys, "argv", ["vllm-download.py", "serve"]), \
                mock.patch.object(script.os, "execvp") as execute:
            checkpoint = script.directory(*base)
            checkpoint.mkdir(parents=True)
            for name in ("config.json", "model.safetensors"):
                (checkpoint / name).write_bytes(b"fixture")
            _, _, adapter = next(script.adapter_entries(base))
            adapter.mkdir(parents=True)
            for name in script.ADAPTER_FILES:
                (adapter / name).write_bytes(b"fixture")
            (adapter / "loaf-adapter.json").write_text(json.dumps(script.adapter_manifest(adapter, source, base, 16)))
            self.assertEqual(script.main(), 0)
            execute.assert_called_once_with("vllm", ["vllm", "serve", str(checkpoint), "--enable-lora",
                "--max-loras", "2", "--max-lora-rank", "16", "--max-cpu-loras", "4", "--lora-modules", f"sql={adapter}"])
            execute.reset_mock()
            (adapter / "adapter_model.safetensors").write_bytes(b"changed")
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(script.main(), 2)
            self.assertIn("failed its staged identity", errors.getvalue())
            execute.assert_not_called()

    # Only a repository name and a full commit reach Hugging Face; the checkpoint path cannot leave the volume.
    def test_download_refuses_unpinned_or_unsafe_names(self):
        # The image provides huggingface_hub; the checks run before any download.
        stub = ModuleType("huggingface_hub")
        stub.snapshot_download = mock.Mock()
        with mock.patch.dict(sys.modules, {"huggingface_hub": stub}):
            script = load_script("../vllm/vllm-download.py", "loaf_vllm_download_test")
        for model, revision in (("../x/y", "a" * 40), ("Qwen/Qwen2.5-0.5B-Instruct", "main"),
                                ("Qwen/Qwen2.5-0.5B-Instruct", "A" * 40)):
            with self.subTest(model=model, revision=revision), \
                    mock.patch.dict(script.os.environ, {"LOAF_VLLM_MODEL": model, "LOAF_VLLM_REVISION": revision}), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(script.main(), 2)
        stub.snapshot_download.assert_not_called()
        self.assertEqual(script.directory("Qwen/Qwen2.5-0.5B-Instruct", "a" * 40),
                         Path("/vllm/models/Qwen--Qwen2.5-0.5B-Instruct") / ("a" * 40))


if __name__ == "__main__":
    unittest.main()
