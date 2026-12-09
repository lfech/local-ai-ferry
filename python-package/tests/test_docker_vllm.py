# tests/test_docker_vllm.py - The vLLM backend behind the signed inference router, on the GPU.
"""Serve a deployment's vLLM model in disposable namespaces with Ferry's WebUI. Without the login
service, Open WebUI's administrator chats with the model over the direct connection. With it, two signed-in accounts
list and chat with the model through Open WebUI once an administrator grants it, while requests without a valid
assertion never reach vLLM and the WebUI has no route to vLLM itself.

Needs RUN_DOCKER_TESTS=1 and RUN_GPU_TESTS=1, the loaf/vllm image of loaf build and the checkpoint that
loaf download vllm fetched into the default deployment's vllm volume; LOAF_TEST_VLLM_TAG names another deployment.
"""
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from uuid import uuid4

from loaf import cli, config, vllm
from loaf.testing import Precondition
from tests.docker_support import DOCKER_COMPOSE, GPU_TESTS, command, local_image_precondition
from tests.test_docker_login import LOGIN_IMAGE, VLLM_MODELS as SERVED, VLLM_TAG, VLLM_VOLUME, WEBUI_IMAGE, WEBUI_TAG, LoginService, free_port
from tests.webui_chat import WebUIChat

MODEL = SERVED[0].name if SERVED else ""
VLLM_IMAGE = local_image_precondition(f"loaf/vllm:{VLLM_TAG}", "Run `loaf build` with [vllm] enabled = true.")


def check_checkpoint():
    model = SERVED[0]
    version = "-".join(filter(None, (model.revision, model.quantization, model.base_revision)))
    path = f"/vllm/models/{model.repository.replace('/', '--')}/{version}/loaf-base.json"
    command(["docker", "run", "--rm", "--network", "none", "--entrypoint", "test", "-v", f"{VLLM_VOLUME}:/vllm:ro",
             f"loaf/vllm:{VLLM_TAG}", "-f", path])


CHECKPOINT = Precondition("The default vLLM checkpoint and manifest from loaf download vllm",
                          check_checkpoint, (VLLM_IMAGE,))


@unittest.skipUnless(GPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_GPU_TESTS=1 for the vLLM workflow.")
class VllmDirectTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, WEBUI_IMAGE, CHECKPOINT)

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="loaf-vllm-direct-")
        cls.addClassCleanup(folder.cleanup)
        cls.namespace = f"vd{uuid4().hex[:8]}"
        project, cls.port = Path(folder.name) / cls.namespace, free_port()
        (project / "config").mkdir(parents=True)
        (project / "config/config.ini").write_text(
            f"[launcher]\nnamespace = {cls.namespace}\n[webui]\nport = {cls.port}\n[login]\nenabled = false\n"
            "[terminal_server]\nenabled = false\n[mcpo]\nenabled = false\n[web_search]\nenabled = false\n"
            "[research]\nenabled = false\n[insight.telemetry]\nenabled = false\n[insight.openlit]\nenabled = false\n"
            "[vllm]\nenabled = true\ngpu_memory_utilization = 0.2\nmax_model_len = 4096\n")
        settings = vllm.with_model(config.load(project / "config", namespace_name=cls.namespace), SERVED, "models.ini")
        cls.compose = cli.Compose(project, namespace=f"loaf-{cls.namespace}", settings=settings)
        for image in (f"loaf/open-webui:{WEBUI_TAG}", f"loaf/vllm:{VLLM_TAG}"):
            command(["docker", "image", "tag", image, image.split(":")[0] + f":{cls.namespace}"])
        cls.addClassCleanup(command, ["docker", "image", "rm", f"loaf/open-webui:{cls.namespace}",
                                      f"loaf/vllm:{cls.namespace}"])
        cls.addClassCleanup(cls.run_compose, "down", "--volumes")
        command(["docker", "run", "--rm", "--network", "none", "--entrypoint", "cp", "-v", f"{VLLM_VOLUME}:/from:ro",
                 "-v", f"loaf-{cls.namespace}-vllm:/vllm", f"loaf/vllm:{VLLM_TAG}", "-a", "/from/models", "/vllm/"],
                timeout=300)
        cls.run_compose("up", "-d", "--wait", "--no-deps", "open-webui", "vllm")

    @classmethod
    def run_compose(cls, *arguments):
        step = cli.Step(("offline", "vllm"), arguments)
        env = dict(os.environ, **cls.compose.prepare_step(step))
        return command(cls.compose.command(step), env=env, timeout=900, cwd=cls.compose.project_dir)

    def test_the_administrator_chats_with_vllm_over_the_direct_connection(self):
        chat = WebUIChat(f"http://127.0.0.1:{self.port}")
        password = "Pw-" + secrets.token_hex(12)
        chat.sign_up({"email": "admin@example.test", "password": password})
        chat.require_model(MODEL)
        chat.reply(MODEL, [{"role": "user", "content": "Reply with the single word: ready"}])


@unittest.skipUnless(GPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_GPU_TESTS=1 for the vLLM workflow.")
class VllmLoginTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, LOGIN_IMAGE, WEBUI_IMAGE, CHECKPOINT)

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="loaf-vllm-")
        cls.addClassCleanup(folder.cleanup)
        cls.service = LoginService(Path(folder.name), vllm=True)
        cls.addClassCleanup(cls.service.remove)
        cls.service.start()

    # A request from the router's own network, which only the WebUI and the routers share.
    def router_status(self, method, path, body=None, header=None):
        script = ("import json, sys, urllib.request, urllib.error\n"
                  "method, path, body, header = json.loads(sys.argv[1])\n"
                  "request = urllib.request.Request('http://inference-vllm:8090' + path, method=method,\n"
                  "    data=None if body is None else json.dumps(body).encode(),\n"
                  "    headers={'Content-Type': 'application/json', **({'X-Ferry-Inference-Identity': header}\n"
                  "                                                   if header else {})})\n"
                  "try:\n    print(urllib.request.urlopen(request, timeout=10).status)\n"
                  "except urllib.error.HTTPError as error:\n    print(error.code)\n")
        container = f"loaf-{self.service.namespace}-open-webui-1"
        return int(command(["docker", "exec", container, "python3", "-c", script,
                            json.dumps([method, path, body, header])]).strip())

    def test_signed_in_accounts_chat_with_vllm_only_through_the_router(self):
        service = self.service
        service.account("admin@example.test", ["user", "admin"])
        for name in ("first", "second"):
            service.account(f"{name}@example.test", ["user"])
        tokens = {name: service.webui_session(f"{name}@example.test") for name in ("admin", "first", "second")}
        self.assertTrue(all(isinstance(token, str) for token in tokens.values()), tokens)

        # As for Ollama's models, accounts see a connection's model once an administrator grants it to them.
        status, models = service.webui_call(tokens["first"], "GET", "/api/models")
        self.assertEqual((status, models["data"]), (200, []))
        status, models = service.webui_call(tokens["admin"], "GET", "/api/models")
        self.assertIn(MODEL, [model["id"] for model in models["data"]])
        status, answer = service.webui_call(tokens["admin"], "POST", "/api/v1/models/create", {
            "id": MODEL, "name": MODEL, "meta": {}, "params": {},
            "access_grants": [{"principal_type": "user", "principal_id": "*", "permission": "read"}]})
        self.assertEqual(status, 200, answer)

        for name, token in tokens.items():
            with self.subTest(account=name):
                status, models = service.webui_call(token, "GET", "/api/models")
                self.assertEqual(status, 200, models)
                self.assertIn(MODEL, [model["id"] for model in models["data"]])
                status, answer = service.webui_call(token, "POST", "/api/chat/completions", {
                    "model": MODEL, "stream": False, "max_tokens": 16, "temperature": 0,
                    "messages": [{"role": "user", "content": "Reply with the single word: ready"}]})
                self.assertEqual(status, 200, answer)
                self.assertTrue(answer["choices"][0]["message"]["content"].strip(), answer)

        # The WebUI container has no route to vLLM itself; the router refuses unsigned and foreign assertions.
        with self.assertRaises(AssertionError):
            command(["docker", "exec", f"loaf-{service.namespace}-open-webui-1", "python3", "-c",
                     "import urllib.request; urllib.request.urlopen('http://vllm:8000/health', timeout=5)"])
        chat = {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]}
        self.assertEqual(self.router_status("GET", "/v1/models"), 401)
        self.assertEqual(self.router_status("POST", "/v1/chat/completions", chat), 401)
        self.assertEqual(self.router_status("POST", "/v1/chat/completions", chat, header="forged.token"), 401)


if __name__ == "__main__":
    unittest.main()
