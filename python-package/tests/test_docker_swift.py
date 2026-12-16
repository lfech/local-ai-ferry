# tests/test_docker_swift.py - Acceptance gate for the loaf/swift research worker.
"""Train a tiny model as the MS-SWIFT web UI does, export its checkpoints and chat with the GGUF in Ollama.

The case trains a LoRA and a full-parameter checkpoint with plain `swift sft` in a network-less CPU container, the way
the web UI writes them below ui/, then drives docker/swift/export.py with the mounts that `loaf research export` uses:
the research models and ui/ read-only, exports/ writable. A disposable offline Ollama container then imports an
exported GGUF and answers a chat request.
The model is downloaded once on the test host at its pinned revision. It declares no license and serves this test only.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from textwrap import dedent
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen
from uuid import uuid4

from loaf import training
from tests import DATA

DOCKER_TESTS = os.environ.get("RUN_DOCKER_TESTS") == "1"
CPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_CPU_TESTS") == "1"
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
    """The mounts of the worker: a read-only model folder, a ui/ folder that training writes, and exports/."""

    def __init__(self, test):
        self.root = Path(tempfile.mkdtemp(prefix="loaf-swift-test-"))
        test.addCleanup(self.remove)
        self.models, self.datasets, self.ui, self.exports = (self.root / name
                                                             for name in ("models", "datasets", "ui", "exports"))
        for folder in (self.models, self.datasets, self.ui, self.exports):
            folder.mkdir()
        self.prepare_model()
        rows = [{"messages": [{"role": "user", "content": q}, {"role": "assistant", "content": a}]}
                for q, a in QUESTIONS * 4][:10]
        (self.datasets / "train.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        # The two EvalScope custom formats: question and answer (BLEU, Rouge), and choices A to J with an answer (accuracy).
        (self.datasets / "qa.jsonl").write_text("".join(
            json.dumps({"question": q, "answer": a}) + "\n" for q, a in QUESTIONS), encoding="utf-8")
        (self.datasets / "mcq.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
            {"id": "1", "question": "Which tool serves chat models?", "A": "Ollama", "B": "MS-SWIFT", "answer": "A"},
            {"id": "2", "question": "Which tool trains models?", "A": "Ollama", "B": "MS-SWIFT", "answer": "B"})),
            encoding="utf-8")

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

    def run(self, image, entrypoint, *args, ui_writable=False, timeout=1800):
        """Run one offline container as the invoking user with the worker's mounts; training writes ui/."""
        docker("run", "--rm", "--network", "none", "--read-only", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
               "--tmpfs", "/tmp:rw,exec,size=2g", "-v", f"{self.models}:/models:ro", "-v", f"{self.datasets}:/datasets:ro",
               "-v", f"{self.ui}:/ui{'' if ui_writable else ':ro'}", "-v", f"{self.exports}:/exports",
               "--workdir", "/tmp", "--entrypoint", entrypoint, image, *args, timeout=timeout)

    def train(self, image, tuner, *extra):
        """Train two steps as the web UI would and return the checkpoint folder relative to ui/."""
        self.run(image, "swift", "sft", *extra, "--model", "/models/tiny", "--model_type", "qwen3", "--template", TEMPLATE,
                 "--tuner_type", tuner, "--dataset", "/datasets/train.jsonl", "--output_dir", f"/ui/output-{tuner}",
                 "--max_steps", "2", "--save_steps", "1", "--save_total_limit", "1", "--per_device_train_batch_size", "1",
                 "--max_length", "128", "--torch_dtype", "float32", "--split_dataset_ratio", "0", "--report_to", "none",
                 "--use_hf", "true", "--learning_rate", "1e-5", ui_writable=True)
        return next(self.ui.glob(f"output-{tuner}/*/checkpoint-2")).relative_to(self.ui).as_posix()

    def export(self, image, checkpoint, name, *args):
        self.run(image, "python3", "/opt/loaf-swift/export.py", checkpoint, name, *args)

    def read(self, *parts):
        return json.loads(self.exports.joinpath(*parts).read_text(encoding="utf-8"))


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


@unittest.skipUnless(CPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_CPU_TESTS=1 for the CPU research worker gate.")
class SwiftCpuEndToEndTests(SwiftWorkerCase):
    __test__ = True
    TARGET = "loaf-swift-cpu"

    def test_lora_and_full_checkpoints_export_and_chat_in_ollama(self):
        workspace = SwiftWorkspace(self)
        lora = workspace.train(self.image, "lora")
        full = workspace.train(self.image, "full")

        workspace.export(self.image, lora, "lora")
        export = workspace.read("lora", "export-manifest.json")
        gguf = workspace.exports / "lora" / "model.gguf"
        self.assertEqual(export["gguf"]["sha256"], sha256(gguf))
        self.assertEqual((export["checkpoint"]["path"], export["checkpoint"]["tuner"]), (lora, "lora"))
        self.assertEqual(export["checkpoint"]["args"]["model"], "/models/tiny")
        self.assertEqual(export["checkpoint"]["files"]["adapter_model.safetensors"]["sha256"],
                         sha256(workspace.ui / lora / "adapter_model.safetensors"))
        self.assertEqual(export["base"]["loaf_model_json_sha256"], sha256(workspace.models / "tiny/loaf-model.json"))
        self.assertEqual(export["base"]["revision"], REVISION)
        self.assertEqual(export["quantization"], "Q8_0")
        self.assertRegex(export["converter"]["llama.cpp"], r"^[0-9a-f]{40}$")
        self.assertFalse((workspace.exports / "lora/merged").exists())
        self.assertTrue(self.chat_in_ollama(gguf)["message"]["content"])

        # A full-parameter checkpoint is converted as it is; a K-quantization goes through llama-quantize.
        workspace.export(self.image, full, "full", "--quantization", "Q4_K_M")
        self.assertEqual(workspace.read("full", "export-manifest.json")["quantization"], "Q4_K_M")
        self.assertTrue(self.chat_in_ollama(workspace.exports / "full" / "model.gguf")["message"]["content"])

    def test_evaluation_in_training_and_the_measurement_of_the_export_run_offline(self):
        """MS-SWIFT evaluates each checkpoint with EvalScope on custom datasets without any download (BLEU needs the
        baked-in punkt_tab), then the measurement scores the exported model through a disposable Ollama that only the
        internal research-llm-like network connects to the read-only worker."""
        workspace = SwiftWorkspace(self)
        evaluation = ("--eval_use_evalscope", "true", "--eval_steps", "1", "--eval_limit", "2", "--check_model", "false",
                      "--eval_generation_config", '{"max_tokens":16}', "--eval_dataset", "general_qa", "general_mcq",
                      "--eval_dataset_args", json.dumps({"general_qa": {"local_path": "/datasets/qa.jsonl"},
                                                         "general_mcq": {"local_path": "/datasets/mcq.jsonl"}},
                                                        separators=(",", ":")))
        checkpoint = workspace.train(self.image, "lora", *evaluation)
        reports = sorted(workspace.ui.glob("output-lora/*/eval/*/reports/model-step2/*.json"))
        self.assertEqual({path.name for path in reports}, {"general_qa.json", "general_mcq.json"})
        qa = json.loads(next(path for path in reports if path.name == "general_qa.json").read_text(encoding="utf-8"))
        self.assertIn("mean_bleu-1", [metric["name"] for metric in qa["metrics"]])
        self.assertIn("mean_Rouge-L-R", [metric["name"] for metric in qa["metrics"]])
        # loaf research list reads the step, the loss and both scores from the checkpoint's trainer state.
        listed = subprocess.run([sys.executable, "-I", "-c", training.CHECKPOINT_SCRIPT, str(workspace.ui)],
                                capture_output=True, text=True, check=True)
        found = {entry["path"]: entry for entry in json.loads(listed.stdout)}
        self.assertEqual((found[checkpoint]["step"], found[checkpoint]["tuner"], found[checkpoint]["model"]),
                         (2, "lora", "/models/tiny"))
        self.assertEqual(set(found[checkpoint]["scores"]), {"test_general_qa", "test_general_mcq"})
        self.assertIsInstance(found[checkpoint]["loss"], float)

        workspace.export(self.image, checkpoint, "measured")
        manifest = workspace.read("measured", "export-manifest.json")
        # The list marks an export only when the checkpoint's state changed afterwards: here it matches.
        self.assertEqual(manifest["checkpoint"]["files"]["trainer_state.json"]["sha256"], found[checkpoint]["state_sha256"])
        (workspace.exports / "measured/chat-import.json").write_text(json.dumps(
            {"chat": "exported:latest", "gguf_sha256": manifest["gguf"]["sha256"]}), encoding="utf-8")
        network = f"loaf-measure-test-{uuid4().hex[:8]}"
        docker("network", "create", "--internal", network)
        self.addCleanup(subprocess.run, ["docker", "network", "rm", network], capture_output=True)
        self.serve_in_ollama(workspace.exports / "measured/model.gguf", network)
        for dataset, extra, key in (("qa.jsonl", ["--limit", "2"], "mean_bleu-1"), ("mcq.jsonl", [], "mean_acc")):
            docker("run", "--rm", "--network", network, "--read-only", "--cap-drop", "ALL", "--user",
                   f"{os.getuid()}:{os.getgid()}", "--security-opt", "no-new-privileges:true", "-e", "HOME=/tmp",
                   "--tmpfs", "/tmp:rw,exec,size=2g", "-v", f"{workspace.datasets / dataset}:/dataset/{dataset}:ro",
                   "-v", f"{workspace.exports / 'measured'}:/exports", "--workdir", "/tmp", "--entrypoint", "python3",
                   self.image, "/opt/loaf-swift/measure.py", f"/dataset/{dataset}", *extra, timeout=900)
        measurements = sorted((workspace.exports / "measured").glob("measure-*/measurement.json"))
        self.assertEqual(len(measurements), 2)
        for path, dataset, key in zip(measurements, ("qa.jsonl", "mcq.jsonl"), ("mean_bleu-1", "mean_acc")):
            found = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((found["chat"], found["gguf_sha256"]), ("exported:latest", manifest["gguf"]["sha256"]))
            self.assertEqual((found["dataset"]["name"], found["dataset"]["sha256"]), (dataset, sha256(workspace.datasets / dataset)))
            self.assertEqual(found["evalscope"], "1.10.0")
            self.assertIn(key, found["scores"])
            self.assertIn(found["score"], found["scores"].values())
            self.assertTrue((path.parent / "reports").is_dir())
        self.assertEqual(json.loads(measurements[0].read_text(encoding="utf-8"))["limit"], 2)
        # The worker could write nothing but its own measurement folders.
        self.assertEqual(sorted(path.name for path in (workspace.exports / "measured").iterdir() if path.name.startswith("measure-")),
                         [path.parent.name for path in measurements])

    def serve_in_ollama(self, gguf, network):
        """Run a disposable offline Ollama as ollama-offline on the internal network, with the GGUF as `exported`."""
        folder = Path(tempfile.mkdtemp(prefix="loaf-swift-ollama-"))
        self.addCleanup(shutil.rmtree, folder, True)
        shutil.copy(gguf, folder / "model.gguf")
        (folder / "Modelfile").write_text("FROM /gguf/model.gguf\n", encoding="utf-8")
        name = f"{network}-ollama"
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", name], capture_output=True)
        script = ("OLLAMA_HOST=0.0.0.0:11434 ollama serve >/tmp/serve.log 2>&1 & "
                  "export OLLAMA_HOST=127.0.0.1:11434; for i in $(seq 60); do ollama list >/dev/null 2>&1 && break; sleep 1; done; "
                  "ollama create exported -f /gguf/Modelfile && touch /tmp/ready; wait")
        docker("run", "-d", "--name", name, "--network", network, "--network-alias", "ollama-offline", "--entrypoint", "sh",
               "-v", f"{folder}:/gguf:ro", OLLAMA_IMAGE, "-c", script)
        for _ in range(120):
            if subprocess.run(["docker", "exec", name, "test", "-e", "/tmp/ready"], capture_output=True).returncode == 0:
                return
            time.sleep(1)
        self.fail(docker("logs", name))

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

    def test_rejections_leave_the_exports_and_ui_unchanged(self):
        workspace = SwiftWorkspace(self)
        lora = workspace.train(self.image, "lora")
        workspace.export(self.image, lora, "kept")
        before = sorted(str(path.relative_to(workspace.root)) for path in workspace.root.rglob("*")
                        if "models" not in path.relative_to(workspace.root).parts[:1])
        (workspace.ui / "output-lora/args-outside.json").write_text("{}", encoding="utf-8")
        (workspace.ui / "link").symlink_to("/etc")
        bad = (("../models/tiny", "e1"), ("/etc", "e1"), ("link", "e1"), ("output-lora", "e1"), (lora, "kept"),
               (lora, "../escape"))
        for checkpoint, name in bad:
            with self.subTest(checkpoint=checkpoint, name=name), self.assertRaises(AssertionError):
                workspace.export(self.image, checkpoint, name)
        # A base model that is not in the store, and a pickled-only adapter, are refused too.
        args = workspace.ui / lora / "args.json"
        text = args.read_text(encoding="utf-8")
        args.write_text(text.replace('"/models/tiny"', '"/elsewhere/tiny"'), encoding="utf-8")
        with self.assertRaises(AssertionError):
            workspace.export(self.image, lora, "e2")
        args.write_text(text, encoding="utf-8")
        (workspace.ui / lora / "adapter_model.safetensors").rename(workspace.ui / lora / "adapter_model.bin")
        with self.assertRaises(AssertionError):
            workspace.export(self.image, lora, "e3")
        (workspace.ui / "link").unlink()
        (workspace.ui / "output-lora/args-outside.json").unlink()
        (workspace.ui / lora / "adapter_model.bin").rename(workspace.ui / lora / "adapter_model.safetensors")
        self.assertEqual(before, sorted(str(path.relative_to(workspace.root)) for path in workspace.root.rglob("*")
                                        if "models" not in path.relative_to(workspace.root).parts[:1]))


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
        docker("run", "-d", "--name", f"{name}-ui", "--network", name, "--network-alias", "research-ui-backend", "--read-only",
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
