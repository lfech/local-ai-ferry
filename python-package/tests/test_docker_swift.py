# tests/test_docker_swift.py - Acceptance gate for the loaf/swift research worker.
"""Train, evaluate and export a tiny research model with the worker image, then chat with the GGUF in Ollama.

The case drives the three worker scripts of docker/swift/ with plain `docker run --network none` on the CPU:
LoRA SFT, evaluation of the adapter, merge and GGUF conversion; a disposable offline Ollama container then imports
the exported GGUF and answers a chat request. A second case evaluates with vLLM and needs a GPU.
The model is downloaded once on the test host at its pinned revision. It declares no license and serves this test only.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from textwrap import dedent
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen
from uuid import uuid4

from tests import DATA

DOCKER_TESTS = os.environ.get("RUN_DOCKER_TESTS") == "1"
CPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_CPU_TESTS") == "1"
GPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_GPU_TESTS") == "1"
# A prebuilt worker image per variant, such as a disposable build's; by default the test builds its own tagged copy.
IMAGE_OVERRIDES = {"loaf-swift-cpu": os.environ.get("LOAF_TEST_SWIFT_CPU_IMAGE"),
                   "loaf-swift-cuda": os.environ.get("LOAF_TEST_SWIFT_CUDA_IMAGE")}
OLLAMA_IMAGE = os.environ.get("LOAF_TEST_OLLAMA_IMAGE", "loaf/ollama-offline:latest")
# Qwen3 states its attention head size, which the llama.cpp runner of Ollama loads; the Qwen2 variant it cannot.
MODEL = "trl-internal-testing/tiny-Qwen3ForCausalLM"
REVISION = "92ee0a3c801d3ffbec16626c3b9f5fe60e778253"
FILES = ("added_tokens.json", "chat_template.jinja", "config.json", "generation_config.json", "merges.txt",
         "model.safetensors", "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json", "vocab.json")
TEMPLATE = "qwen3"
QUESTIONS = (("What is the ferry's name?", "Local AI Ferry."), ("Which tool trains models?", "MS-SWIFT."),
             ("Which tool serves chat models?", "Ollama."))
OLLAMA_CHAT = dedent("""\
    import json, sys
    from urllib.request import Request, urlopen

    request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps({
        "model": "exported", "stream": False, "options": {"temperature": 0, "num_predict": 16},
        "messages": [{"role": "user", "content": "What is the ferry's name?"}]}).encode())
    print(json.dumps(json.load(urlopen(request))))
    """)


def docker(*args, timeout=900):
    result = subprocess.run(["docker", *args], capture_output=True, timeout=timeout, encoding="utf-8", errors="replace")
    if result.returncode:
        raise AssertionError(f"docker {' '.join(args[:3])} failed with {result.returncode}\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return result.stdout


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SwiftWorkspace:
    """The mounts of the worker: a read-only model and dataset folder and a writable runs folder."""

    def __init__(self, test):
        self.root = Path(tempfile.mkdtemp(prefix="loaf-swift-test-"))
        test.addCleanup(self.remove)
        self.models, self.datasets, self.runs = (self.root / name for name in ("models", "datasets", "runs"))
        for folder in (self.models, self.datasets, self.runs):
            folder.mkdir()
        self.prepare_model()
        self.prepare_datasets()

    def remove(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def prepare_model(self):
        folder = self.models / "tiny"
        folder.mkdir()
        files = {}
        for name in FILES:
            with urlopen(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=120) as response:
                (folder / name).write_bytes(response.read())
            files[name] = {"size": (folder / name).stat().st_size, "sha256": sha256(folder / name)}
        (folder / "loaf-model.json").write_text(json.dumps(
            {"source": f"hf.co/{MODEL}", "revision": REVISION, "files": files}, indent=2), encoding="utf-8")

    def prepare_datasets(self):
        train = [{"messages": [{"role": "user", "content": q}, {"role": "assistant", "content": a}]}
                 for q, a in QUESTIONS * 4][:10]
        prompts = [{"messages": [{"role": "user", "content": q}]} for q, _ in QUESTIONS]
        for name, rows in (("train.jsonl", train), ("prompts.jsonl", prompts)):
            (self.datasets / name).write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def worker(self, image, script, *args, gpu=False, timeout=1800):
        """Run one worker script offline, as the invoking user, with the three mounts."""
        docker("run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
               *(["--gpus", "all", "--ipc", "host"] if gpu else []),
               "-v", f"{self.models}:/models:ro", "-v", f"{self.datasets}:/datasets:ro", "-v", f"{self.runs}:/runs",
               image, "python3", script, *args, timeout=timeout)

    def read(self, *parts):
        return json.loads(self.runs.joinpath(*parts).read_text(encoding="utf-8"))


class SwiftWorkerCase(unittest.TestCase):
    __test__ = False
    # The Dockerfile target under test: the CPU worker for the CPU case, the vLLM worker for the GPU case.
    TARGET = ""

    @classmethod
    def setUpClass(cls):
        cls.image = IMAGE_OVERRIDES[cls.TARGET]
        if not cls.image:
            cls.image = f"loaf/swift:test-{uuid4().hex[:8]}"
            docker("build", "--target", cls.TARGET, "--tag", cls.image, str(DATA / "docker" / "swift"), timeout=3600)
            cls.addClassCleanup(subprocess.run, ["docker", "image", "rm", cls.image], capture_output=True)

    def train(self, workspace, name="run1"):
        workspace.worker(self.image, "train.py", "tiny", "train.jsonl", name, "--max-steps", "10", "--template", TEMPLATE)
        manifest = workspace.read(name, "adapter-manifest.json")
        self.assertEqual(manifest["base"]["revision"], REVISION)
        self.assertEqual(manifest["dataset"]["sha256"], sha256(workspace.datasets / "train.jsonl"))
        self.assertEqual(manifest["arguments"]["seed"], 42)
        adapter = workspace.runs / name / "adapter" / "adapter_model.safetensors"
        self.assertEqual(manifest["adapter_files"]["adapter_model.safetensors"]["sha256"], sha256(adapter))
        return manifest


@unittest.skipUnless(CPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_CPU_TESTS=1 for the CPU research worker gate.")
class SwiftCpuEndToEndTests(SwiftWorkerCase):
    __test__ = True
    TARGET = "loaf-swift-cpu"

    def test_train_evaluate_export_and_chat_in_ollama(self):
        workspace = SwiftWorkspace(self)
        manifest = self.train(workspace)
        self.assertEqual(manifest["arguments"]["device"], "cpu")

        workspace.worker(self.image, "evaluate.py", "tiny", "prompts.jsonl", "eval1", "--run", "run1", "--template", TEMPLATE)
        answers = [json.loads(line) for line in (workspace.runs / "eval1/answers.jsonl").read_text().splitlines()]
        self.assertEqual(len(answers), len(QUESTIONS))
        self.assertTrue(all(row["answer"] for row in answers))
        evaluation = workspace.read("eval1", "evaluation-manifest.json")
        self.assertEqual((evaluation["backend"], evaluation["versions"]["vllm"]), ("pt", "absent"))

        workspace.worker(self.image, "export.py", "tiny", "run1", "export1", "--template", TEMPLATE)
        export = workspace.read("export1", "export-manifest.json")
        gguf = workspace.runs / "export1" / "model.gguf"
        self.assertEqual(export["gguf"]["sha256"], sha256(gguf))
        self.assertEqual(export["base"]["revision"], REVISION)
        self.assertEqual(export["adapter"]["manifest_sha256"], sha256(workspace.runs / "run1/adapter-manifest.json"))
        self.assertEqual(export["quantization"], "Q8_0")
        self.assertRegex(export["converter"]["llama.cpp"], r"^[0-9a-f]{40}$")

        self.assertTrue(self.chat_in_ollama(gguf)["message"]["content"])

        # A K-quantization goes through llama-quantize from an F16 intermediate and loads in Ollama as well.
        workspace.worker(self.image, "export.py", "tiny", "run1", "export2", "--quantization", "Q4_K_M", "--template", TEMPLATE)
        self.assertEqual(workspace.read("export2", "export-manifest.json")["quantization"], "Q4_K_M")
        self.assertTrue(self.chat_in_ollama(workspace.runs / "export2" / "model.gguf")["message"]["content"])

    def chat_in_ollama(self, gguf):
        """Import the GGUF into a disposable offline Ollama container and ask it one question."""
        folder = Path(tempfile.mkdtemp(prefix="loaf-swift-ollama-"))
        self.addCleanup(shutil.rmtree, folder, True)
        shutil.copy(gguf, folder / "model.gguf")
        (folder / "Modelfile").write_text("FROM /gguf/model.gguf\n", encoding="utf-8")
        (folder / "chat.py").write_text(OLLAMA_CHAT, encoding="utf-8")
        script = ("ollama serve >/tmp/serve.log 2>&1 & "
                  "for i in $(seq 60); do ollama list >/dev/null 2>&1 && break; sleep 1; done; "
                  "ollama create exported -f /gguf/Modelfile >/dev/null && python3 /gguf/chat.py")
        output = docker("run", "--rm", "--network", "none", "--entrypoint", "sh", "-v", f"{folder}:/gguf:ro",
                        OLLAMA_IMAGE, "-c", script, timeout=600)
        return json.loads(output.strip().splitlines()[-1])

    def test_rejections_leave_runs_unchanged(self):
        workspace = SwiftWorkspace(self)
        self.train(workspace)
        before = sorted(path.name for path in workspace.runs.iterdir())
        # A run name that exists, a model without loaf-model.json and a tampered adapter are refused.
        with self.assertRaises(AssertionError):
            workspace.worker(self.image, "train.py", "tiny", "train.jsonl", "run1", "--max-steps", "1", "--template", TEMPLATE)
        with self.assertRaises(AssertionError):
            workspace.worker(self.image, "train.py", "missing", "train.jsonl", "run2")
        (workspace.runs / "run1/adapter/adapter_model.safetensors").write_bytes(b"tampered")
        with self.assertRaises(AssertionError):
            workspace.worker(self.image, "export.py", "tiny", "run1", "export1", "--template", TEMPLATE)
        self.assertEqual(before, sorted(path.name for path in workspace.runs.iterdir()))


@unittest.skipUnless(GPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_GPU_TESTS=1 for the GPU research worker gate.")
class SwiftGpuEvaluationTests(SwiftWorkerCase):
    __test__ = True
    TARGET = "loaf-swift-cuda"

    def test_vllm_evaluates_base_and_adapter(self):
        workspace = SwiftWorkspace(self)
        workspace.worker(self.image, "train.py", "tiny", "train.jsonl", "run1", "--max-steps", "10", "--template", TEMPLATE,
                         gpu=True)
        self.assertEqual(workspace.read("run1", "adapter-manifest.json")["arguments"]["device"], "cuda")
        workspace.worker(self.image, "evaluate.py", "tiny", "prompts.jsonl", "base", "--template", TEMPLATE, gpu=True)
        workspace.worker(self.image, "evaluate.py", "tiny", "prompts.jsonl", "tuned", "--run", "run1",
                         "--template", TEMPLATE, gpu=True)
        for name in ("base", "tuned"):
            self.assertEqual(workspace.read(name, "evaluation-manifest.json")["backend"], "vllm")
            self.assertEqual(len((workspace.runs / name / "answers.jsonl").read_text().splitlines()), len(QUESTIONS))


# Follow no redirect, so that the gate's own answers stay visible.
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@unittest.skipUnless(CPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_CPU_TESTS=1 for the web UI sign-in gate.")
class SwiftGateTests(SwiftWorkerCase):
    """The web UI's sign-in gate in front of a stand-in UI: Python's file server on the gate's own scripts."""
    __test__ = True
    TARGET = "loaf-swift-cpu"

    def test_only_signed_in_accounts_reach_the_ui(self):
        from loaf import training

        name = f"loaf-gate-test-{uuid4().hex[:8]}"
        accounts = Path(tempfile.mkdtemp(prefix="loaf-gate-test-")) / "accounts"
        self.addCleanup(shutil.rmtree, accounts.parent, True)
        accounts.write_text(f"alice:{training.gate_module().hash_password('right-password')}\n")
        accounts.chmod(0o600)
        docker("network", "create", "--internal", name)
        self.addCleanup(subprocess.run, ["docker", "network", "rm", name], capture_output=True)
        for container in (f"{name}-ui", f"{name}-gate"):
            self.addCleanup(subprocess.run, ["docker", "rm", "-f", container], capture_output=True)
        docker("run", "-d", "--name", f"{name}-ui", "--network", name, "--network-alias", "research-ui", "--read-only",
               "--entrypoint", "python3", self.image, "-m", "http.server", "7860", "--directory", "/opt/loaf-swift")
        docker("run", "-d", "--name", f"{name}-gate", "--network", name, "--user", "0:0", "--read-only",
               "--cap-drop", "ALL", "--cap-add", "DAC_OVERRIDE", "--security-opt", "no-new-privileges:true",
               "-v", f"{accounts}:/run/secrets/research-ui-accounts:ro", "--entrypoint", "python3", self.image,
               "/opt/loaf-swift/gate.py")
        docker("network", "connect", "bridge", f"{name}-gate")
        address = docker("inspect", "--format", "{{.NetworkSettings.Networks.bridge.IPAddress}}", f"{name}-gate").strip()
        base = f"http://{address}:7860"
        opener = build_opener(ProxyHandler({}), NoRedirect)

        def call(path, *, data=None, cookie=None, headers=()):
            request = Request(base + path, data=data, headers={**({"Cookie": cookie} if cookie else {}), **dict(headers)})
            try:
                with opener.open(request, timeout=20) as reply:
                    return reply.status, reply.headers, reply.read()
            except HTTPError as error:
                return error.code, error.headers, error.read()

        for _ in range(60):
            try:
                if call("/loaf/health")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            self.fail(docker("logs", f"{name}-gate"))
        self.assertEqual(call("/gate.py")[0], 401)
        status, headers, _ = call("/", headers={"Accept": "text/html"})
        self.assertEqual((status, headers["Location"]), (303, "/loaf/login"))
        self.assertIn(b"<form", call("/loaf/login")[2])
        wrong = urlencode({"account": "alice", "password": "wrong"}).encode()
        self.assertEqual(call("/loaf/login", data=wrong)[0], 401)
        right = urlencode({"account": "alice", "password": "right-password"}).encode()
        self.assertEqual(call("/loaf/login", data=right, headers={"Origin": "http://elsewhere.example"})[0], 403)
        status, headers, _ = call("/loaf/login", data=right)
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        status, _, body = call("/gate.py", cookie=cookie)
        self.assertEqual((status, b"Sign-in gate" in body), (200, True))
        self.assertEqual(call("/gate.py", cookie=cookie.split("=")[0] + "=guessed")[0], 401)
        # Scripts of another service on the same host read nothing, also with the session.
        self.assertEqual(call("/gate.py", cookie=cookie, headers={"Origin": "http://127.0.0.1:3000"})[0], 403)
        self.assertEqual(call("/gate.py", cookie=cookie)[1]["X-Frame-Options"], "DENY")
        self.assertEqual(call("/gate.py", data=b"x", cookie=cookie, headers={"Origin": "http://elsewhere.example"})[0], 403)
        self.assertEqual(call("/loaf/logout", cookie=cookie)[0], 303)
        self.assertEqual(call("/gate.py", cookie=cookie)[0], 401)
        self.assertIn("alice signed in", docker("logs", f"{name}-gate"))


if __name__ == "__main__":
    unittest.main()
