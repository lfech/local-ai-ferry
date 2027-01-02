# tests/test_docker_swift.py - Acceptance gate for the loaf/swift research worker.
"""Train a tiny model as Luntu's workers do, export its checkpoints and chat with the GGUF in Ollama.

The case trains a LoRA and a full-parameter checkpoint with plain `swift sft` in a network-less CPU container, the way
Luntu's workers write them below ui/, then drives docker/swift/export.py with the mounts that `loaf research export` uses:
the research models and ui/ read-only, exports/ writable. A disposable offline Ollama container then imports an
exported GGUF and answers a chat request.
The model is downloaded once on the test host at its pinned revision. It declares no license and serves this test only.
"""

from concurrent.futures import ThreadPoolExecutor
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
from urllib.request import Request, urlopen
from uuid import uuid4

from loaf import training
from loaf.testgroups import optional
from loaf.testing import TestImage, images
from tests import DATA
from tests.docker_support import TEST_TAG, kept_build, recipe_digest

OLLAMA_IMAGE = os.environ.get("LOAF_TEST_OLLAMA_IMAGE", f"loaf/ollama-offline:{TEST_TAG}")
# Qwen3 states its attention head size, which the llama.cpp runner of Ollama loads; the Qwen2 variant it cannot.
MODEL = "trl-internal-testing/tiny-Qwen3ForCausalLM"
REVISION = "92ee0a3c801d3ffbec16626c3b9f5fe60e778253"
FILES = ("added_tokens.json", "chat_template.jinja", "config.json", "generation_config.json", "merges.txt",
         "model.safetensors", "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json", "vocab.json")
TEMPLATE = "qwen3"
QUESTIONS = (("What is the ferry's name?", "Local AI Ferry."), ("Which tool trains models?", "MS-SWIFT."),
             ("Which tool serves chat models?", "Ollama."))
# One answer per model named on the command line, as one JSON list.
OLLAMA_CHAT = dedent("""\
    import json, sys
    from urllib.request import Request, urlopen

    answers = []
    for model in sys.argv[1:]:
        request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps({
            "model": model, "stream": False, "options": {"temperature": 0, "num_predict": 16},
            "messages": [{"role": "user", "content": "What is the ferry's name?"}]}).encode())
        answers.append(json.load(urlopen(request)))
    print(json.dumps(answers))
    """)


SWIFT = DATA / "docker" / "swift"


def docker(*args, timeout=900):
    result = subprocess.run(["docker", *args], capture_output=True, timeout=timeout, encoding="utf-8", errors="replace")
    if result.returncode:
        raise AssertionError(f"docker {' '.join(args[:3])} failed with {result.returncode}\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return result.stdout


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SwiftWorkspace:
    """The mounts of the worker: a read-only model folder, a ui/ folder that training writes, and exports/. The model is
    a copy of the class's one download."""

    def __init__(self, test, cleanup=None):
        self.root = Path(tempfile.mkdtemp(prefix="loaf-swift-test-"))
        (cleanup or test.addCleanup)(self.remove)
        self.models, self.datasets, self.ui, self.exports = (self.root / name
                                                             for name in ("models", "datasets", "ui", "exports"))
        for folder in (self.models, self.datasets, self.ui, self.exports):
            folder.mkdir()
        shutil.copytree(test.model, self.models / "tiny")
        rows = [{"messages": [{"role": "user", "content": q}, {"role": "assistant", "content": a}]}
                for q, a in QUESTIONS * 4][:10]
        (self.datasets / "train.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        # The two EvalScope custom formats: question and answer (BLEU, Rouge), and choices A to J with an answer (accuracy).
        (self.datasets / "qa.jsonl").write_text("".join(
            json.dumps({"question": q, "answer": a}) + "\n" for q, a in QUESTIONS), encoding="utf-8")
        (self.datasets / "gaps.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
            {"question": QUESTIONS[0][0], "answer": QUESTIONS[0][1]},
            {"question": "What is the ferry's tonnage?", "answer": "I do not know.", "abstain": True})), encoding="utf-8")
        (self.datasets / "mcq.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
            {"id": "1", "question": "Which tool serves chat models?", "A": "Ollama", "B": "MS-SWIFT", "answer": "A"},
            {"id": "2", "question": "Which tool trains models?", "A": "Ollama", "B": "MS-SWIFT", "answer": "B"})),
            encoding="utf-8")

    def remove(self):
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def prepare_model(folder):
        """Download the model at its pinned revision and write its loaf-model.json."""
        folder.mkdir()
        files = {}
        for name in FILES:
            with urlopen(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=120) as response:
                (folder / name).write_bytes(response.read())
            files[name] = {"size": (folder / name).stat().st_size, "sha256": sha256(folder / name)}
        (folder / "loaf-model.json").write_text(json.dumps(
            {"source": f"hf.co/{MODEL}", "revision": REVISION, "files": files}, indent=2), encoding="utf-8")

    def run(self, image, entrypoint, *args, ui_writable=False, export=None, timeout=1800):
        """Run one offline container as the invoking user with the worker's mounts; training writes ui/. The export
        worker mounts only the folder of its own export, as loaf does."""
        docker("run", "--rm", "--network", "none", "--read-only", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
               "--tmpfs", "/tmp:rw,exec,size=2g", "-v", f"{self.models}:/models:ro", "-v", f"{self.datasets}:/datasets:ro",
               "-v", f"{self.ui}:/ui{'' if ui_writable else ':ro'}", "-v", f"{self.exports / export if export else self.exports}:/exports",
               "--workdir", "/tmp", "--entrypoint", entrypoint, image, *args, timeout=timeout)

    def train(self, image, tuner, *extra):
        """Train two steps as a Luntu worker would and return the checkpoint folder relative to ui/."""
        self.run(image, "swift", "sft", *extra, "--model", "/models/tiny", "--model_type", "qwen3", "--template", TEMPLATE,
                 "--tuner_type", tuner, "--dataset", "/datasets/train.jsonl", "--output_dir", f"/ui/output-{tuner}",
                 "--max_steps", "2", "--save_steps", "1", "--save_total_limit", "1", "--per_device_train_batch_size", "1",
                 "--max_length", "128", "--torch_dtype", "float32", "--split_dataset_ratio", "0", "--report_to", "none",
                 "--use_hf", "true", "--learning_rate", "1e-5", ui_writable=True)
        return next(self.ui.glob(f"output-{tuner}/*/checkpoint-2")).relative_to(self.ui).as_posix()

    def add_training(self, other, tuner):
        """Copy the plain training of another workspace, which train(image, tuner) would repeat bit for bit."""
        shutil.copytree(other.ui / f"output-{tuner}", self.ui / f"output-{tuner}", symlinks=True)
        return next(self.ui.glob(f"output-{tuner}/*/checkpoint-2")).relative_to(self.ui).as_posix()

    def export(self, image, checkpoint, name, *args):
        folder = self.exports / name
        folder.mkdir(exist_ok=True)
        try:
            self.run(image, "python3", "/opt/loaf-swift/export.py", checkpoint, *args, export=name)
        except AssertionError:
            # Loaf removes an export folder that the worker left empty before the next try.
            if not any(folder.iterdir()):
                folder.rmdir()
            raise

    def read(self, *parts):
        return json.loads(self.exports.joinpath(*parts).read_text(encoding="utf-8"))


# The worker image of one Dockerfile target, which Luntu can enable and switch to on its Images page, so that its test image
# is kept as loaf-test-swift-VARIANT:HASH until loaf clean. LOAF_TEST_SWIFT_CPU_IMAGE and LOAF_TEST_SWIFT_CUDA_IMAGE
# name a prebuilt one instead, such as a disposable build's. test_luntu_runner trains with the same images.
def swift_worker(target, variant):
    def build(tag):
        docker("build", "--target", target, "--tag", tag, str(SWIFT), timeout=3600)

    return TestImage(f"MS-SWIFT worker ({variant})", kept_build(f"swift-{variant}", build), keep=True,
                     tag=lambda: f"loaf-test-swift-{variant}:{recipe_digest(SWIFT, extra=target)}",
                     override=f"LOAF_TEST_SWIFT_{variant.upper()}_IMAGE")


SWIFT_WORKERS = {target: swift_worker(target, variant)
                 for target, variant in (("loaf-swift-cpu", "cpu"), ("loaf-swift-cuda", "cuda"))}


class SwiftWorkerCase(unittest.TestCase):
    __test__ = False
    # The Dockerfile target under test: the CPU worker for the CPU case, the vLLM worker for the GPU case.
    TARGET = ""

    @classmethod
    def setUpClass(cls):
        cls.image = SWIFT_WORKERS[cls.TARGET].ensure(cls)
        # One download serves every case; each workspace works on a copy.
        folder = Path(tempfile.mkdtemp(prefix="loaf-swift-model-"))
        cls.addClassCleanup(shutil.rmtree, folder, True)
        cls.model = folder / "tiny"
        SwiftWorkspace.prepare_model(cls.model)
        cls.plain = {}

    def plain_training(self, workspace, tuner):
        """A plain two-step training of the tuner: the first case that needs it trains, later ones get a copy."""
        if tuner not in self.plain:
            source = SwiftWorkspace(self, self.addClassCleanup)
            source.train(self.image, tuner)
            type(self).plain[tuner] = source
        return workspace.add_training(self.plain[tuner], tuner)


# RES-4
@optional("cpu")
@images(SWIFT_WORKERS["loaf-swift-cpu"])
class SwiftCpuEndToEndTests(SwiftWorkerCase):
    __test__ = True
    TARGET = "loaf-swift-cpu"

    def test_lora_and_full_checkpoints_export_and_chat_in_ollama(self):
        workspace = SwiftWorkspace(self)
        # The two trainings, and then the two exports, write folders of their own and run side by side.
        with ThreadPoolExecutor(2) as pool:
            full = pool.submit(workspace.train, self.image, "full")
            lora = self.plain_training(workspace, "lora")
            full = full.result()
            # A full-parameter checkpoint is converted as it is; a K-quantization goes through llama-quantize.
            exported = pool.submit(workspace.export, self.image, full, "full", "--quantization", "Q4_K_M")
            workspace.export(self.image, lora, "lora")
            exported.result()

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
        self.assertEqual(workspace.read("full", "export-manifest.json")["quantization"], "Q4_K_M")
        for answer in self.chat_in_ollama(gguf, workspace.exports / "full" / "model.gguf"):
            self.assertTrue(answer["message"]["content"])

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
        for dataset, extra, key in (("qa.jsonl", ["--limit", "2"], "mean_bleu-1"), ("mcq.jsonl", [], "mean_acc"), ("gaps.jsonl", [], "exact_match")):
            docker("run", "--rm", "--network", network, "--read-only", "--cap-drop", "ALL", "--user",
                   f"{os.getuid()}:{os.getgid()}", "--security-opt", "no-new-privileges:true", "-e", "HOME=/tmp",
                   "--tmpfs", "/tmp:rw,exec,size=2g", "-v", f"{workspace.datasets / dataset}:/dataset/{dataset}:ro",
                   "-v", f"{workspace.exports / 'measured'}:/exports", "--workdir", "/tmp", "--entrypoint", "python3",
                   self.image, "/opt/loaf-swift/measure.py", f"/dataset/{dataset}", *extra, timeout=900)
        measurements = sorted((workspace.exports / "measured").glob("measure-*/measurement.json"))
        self.assertEqual(len(measurements), 3)
        for path, dataset, key in zip(measurements, ("qa.jsonl", "mcq.jsonl", "gaps.jsonl"), ("mean_bleu-1", "mean_acc", "exact_match")):
            found = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((found["chat"], found["gguf_sha256"]), ("exported:latest", manifest["gguf"]["sha256"]))
            self.assertEqual((found["dataset"]["name"], found["dataset"]["sha256"]), (dataset, sha256(workspace.datasets / dataset)))
            self.assertEqual(found["evalscope"], "1.10.0")
            self.assertIn(key, found["scores"])
            self.assertIn(found["score"], found["scores"].values())
            self.assertTrue((path.parent / "reports").is_dir())
        self.assertEqual(json.loads(measurements[0].read_text(encoding="utf-8"))["limit"], 2)
        # The tiny model answers nonsense: no answer is exact, and it admits no gap.
        self.assertEqual({name: value for name, value in found["scores"].items() if name in ("exact_match", "abstention", "false_abstention")},
                         {"exact_match": 0.0, "abstention": 0.0, "false_abstention": 0.0})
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
                  "export OLLAMA_HOST=127.0.0.1:11434; "
                  "for i in $(seq 300); do ollama list >/dev/null 2>&1 && break; sleep 0.2; done; "
                  "ollama create exported -f /gguf/Modelfile && touch /tmp/ready; wait")
        docker("run", "-d", "--name", name, "--network", network, "--network-alias", "ollama-offline", "--entrypoint", "sh",
               "-v", f"{folder}:/gguf:ro", OLLAMA_IMAGE, "-c", script)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if subprocess.run(["docker", "exec", name, "test", "-e", "/tmp/ready"], capture_output=True).returncode == 0:
                return
            time.sleep(0.2)
        self.fail(docker("logs", name))

    def chat_in_ollama(self, *ggufs):
        """Import the GGUFs into one disposable offline Ollama container and ask each the same question."""
        folder = Path(tempfile.mkdtemp(prefix="loaf-swift-ollama-"))
        self.addCleanup(shutil.rmtree, folder, True)
        script = ("ollama serve >/tmp/serve.log 2>&1 & "
                  "for i in $(seq 300); do ollama list >/dev/null 2>&1 && break; sleep 0.2; done")
        for number, gguf in enumerate(ggufs):
            shutil.copy(gguf, folder / f"model-{number}.gguf")
            (folder / f"Modelfile-{number}").write_text(f"FROM /gguf/model-{number}.gguf\n", encoding="utf-8")
            script += f" && ollama create exported-{number} -f /gguf/Modelfile-{number} >/dev/null"
        (folder / "chat.py").write_text(OLLAMA_CHAT, encoding="utf-8")
        script += " && python3 /gguf/chat.py " + " ".join(f"exported-{number}" for number in range(len(ggufs)))
        output = docker("run", "--rm", "--network", "none", "--entrypoint", "sh", "-v", f"{folder}:/gguf:ro",
                        OLLAMA_IMAGE, "-c", script, timeout=600)
        return json.loads(output.strip().splitlines()[-1])

    def test_rejections_leave_the_exports_and_ui_unchanged(self):
        workspace = SwiftWorkspace(self)
        lora = self.plain_training(workspace, "lora")
        workspace.export(self.image, lora, "kept")
        before = sorted(str(path.relative_to(workspace.root)) for path in workspace.root.rglob("*")
                        if "models" not in path.relative_to(workspace.root).parts[:1])
        (workspace.ui / "output-lora/args-outside.json").write_text("{}", encoding="utf-8")
        (workspace.ui / "link").symlink_to("/etc")
        bad = (("../models/tiny", "e1"), ("/etc", "e1"), ("link", "e1"), ("output-lora", "e1"), (lora, "kept"))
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


if __name__ == "__main__":
    unittest.main()
