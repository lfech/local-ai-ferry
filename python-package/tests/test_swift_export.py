# tests/test_swift_export.py - the export worker script docker/swift/export.py, run on temporary folders.
"""Exercise export.py and swift_common.py without Docker, MS-SWIFT or llama.cpp: their commands are recorded."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests import DATA

SWIFT = DATA / "docker/swift"


# Load the worker's modules from the source tree, with swift_common importable as the script does.
def load(name):
    sys.path.insert(0, str(SWIFT))
    try:
        spec = importlib.util.spec_from_file_location(f"swift_{name}", SWIFT / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(SWIFT))


# EXP-1, EXP-2, EXP-3, EXP-4
class ExportScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.common, self.export = load("swift_common"), load("export")
        self.export.common = self.common
        self.ui, self.models, self.exports, self.llama = (root / name for name in ("ui", "models", "exports", "llama"))
        for path in (self.ui, self.models, self.exports, self.llama):
            path.mkdir()
        (self.llama / "COMMIT").write_text("abc123\n")
        for name, value in (("UI", self.ui), ("MODELS", self.models), ("EXPORTS", self.exports), ("LLAMA_CPP", self.llama)):
            patcher = patch.object(self.common, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(self.common, "versions", lambda: {"ms-swift": "x"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.commands = []
        self.fail_at = None
        patcher = patch.object(self.common, "run", self.fake_run)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base()

    # The base research model with the importer's record, which export.py verifies.
    def base(self):
        folder = self.models / "qwen"
        folder.mkdir()
        (folder / "w.bin").write_bytes(b"weights")
        record = {"source": "hf.co/x", "revision": "r", "origin": None,
                  "files": {"w.bin": {"size": 7, "sha256": self.common.sha256(folder / "w.bin")}}}
        (folder / "loaf-model.json").write_text(json.dumps(record))

    # The tools write their files like swift export and llama.cpp do, without running them.
    def fake_run(self, args, **kwargs):
        text = [str(arg) for arg in args]
        self.commands.append(text)
        if self.fail_at and self.fail_at in " ".join(text):
            raise RuntimeError("tool failed")
        if text[0] == "swift":
            merged = Path(text[text.index("--output_dir") + 1])
            merged.mkdir()
            (merged / "model.safetensors").write_bytes(b"merged")
        elif "convert_hf_to_gguf.py" in text[1]:
            Path(text[text.index("--outfile") + 1]).write_bytes(b"GGUF")
        else:
            Path(text[2]).write_bytes(b"GGUFquantized")

    def checkpoint(self, tuner="lora", name="output/checkpoint-5", **arguments):
        folder = self.ui / name
        folder.mkdir(parents=True)
        values = {"model": str(self.models / "qwen"), "model_type": "qwen3", "template": "qwen3", "tuner_type": tuner,
                  **arguments}
        (folder / "args.json").write_text(json.dumps(values))
        if tuner == "lora":
            (folder / "adapter_config.json").write_text("{}")
            (folder / "adapter_model.safetensors").write_bytes(b"adapter")
        else:
            (folder / "config.json").write_text("{}")
            (folder / "model.safetensors").write_bytes(b"full")
        (folder / "optimizer.pt").write_bytes(b"pickle")
        return name

    def run_export(self, *arguments):
        with patch.object(sys, "argv", ["export.py", *arguments]), redirect_stdout(io.StringIO()) as output:
            self.export.main()
        return output.getvalue()

    def refused(self, *arguments):
        with patch.object(sys, "argv", ["export.py", *arguments]), self.assertRaises(SystemExit) as raised, \
                redirect_stderr(io.StringIO()):
            self.export.main()
        return str(raised.exception)

    def test_a_lora_checkpoint_is_merged_converted_and_described_in_the_manifest(self):
        name = self.checkpoint()
        output = self.run_export(name)
        self.assertIn("model.gguf", output)
        manifest = json.loads((self.exports / "export-manifest.json").read_text())
        self.assertEqual(manifest["quantization"], "Q8_0")
        self.assertEqual(manifest["template"], "qwen3")
        self.assertEqual(manifest["checkpoint"]["path"], name)
        self.assertEqual(manifest["gguf"]["size"], 4)
        self.assertEqual(manifest["gguf"]["sha256"], self.common.sha256(self.exports / "model.gguf"))
        self.assertEqual(manifest["base"]["name"], "qwen")
        # Weights, configuration and tokenizer are hashed, the pickled optimizer is not.
        self.assertEqual(sorted(manifest["checkpoint"]["files"]), ["adapter_config.json", "adapter_model.safetensors",
                                                                   "args.json"])
        self.assertEqual([command[0] for command in self.commands], ["swift", "python3"])
        # The merged model is removed once the GGUF exists.
        self.assertFalse((self.exports / "merged").exists())

    # --template overrides the checkpoint's template, and the manifest records the effective one.
    def test_the_manifest_records_the_effective_template(self):
        name = self.checkpoint(template="qwen2")
        self.run_export(name, "--template", "qwen3")
        self.assertIn("qwen3", self.commands[0])
        self.assertEqual(json.loads((self.exports / "export-manifest.json").read_text())["template"], "qwen3")

    def test_a_k_quantization_goes_through_llama_quantize(self):
        name = self.checkpoint()
        self.run_export(name, "--quantization", "Q4_K_M")
        self.assertEqual((self.exports / "model.gguf").read_bytes(), b"GGUFquantized")
        self.assertFalse((self.exports / "model-f16.gguf").exists())
        self.assertIn("f16", self.commands[1])
        self.assertEqual(self.commands[2][-1], "Q4_K_M")

    def test_a_full_checkpoint_is_converted_as_it_is(self):
        name = self.checkpoint("full")
        self.run_export(name, "--quantization", "F16")
        self.assertEqual([command[0] for command in self.commands], ["python3"])
        self.assertIn(str(self.ui / name), self.commands[0])
        self.assertEqual(json.loads((self.exports / "export-manifest.json").read_text())["checkpoint"]["tuner"], "full")

    def test_a_failing_tool_leaves_the_export_folder_empty_for_the_retry(self):
        name = self.checkpoint()
        self.fail_at = "convert_hf_to_gguf"
        with patch.object(sys, "argv", ["export.py", name]), self.assertRaises(RuntimeError):
            self.export.main()
        self.assertTrue(self.exports.is_dir())
        self.assertEqual(list(self.exports.iterdir()), [])

    def test_a_checkpoint_that_changes_during_the_export_is_refused(self):
        name = self.checkpoint()
        original = self.fake_run

        def touching(args, **kwargs):
            original(args, **kwargs)
            (self.ui / name / "adapter_model.safetensors").write_bytes(b"newer")

        with patch.object(self.common, "run", touching):
            message = self.refused(name)
        self.assertIn("checkpoint changed during the export", message)
        self.assertEqual(list(self.exports.iterdir()), [])

    def test_refusals_happen_before_any_tool_runs(self):
        for label, prepare, arguments, message in (
            ("traversal", lambda: None, ("../x",), "without '..'"),
            ("absolute", lambda: None, ("/etc",), "without '..'"),
            ("missing", lambda: None, ("output/none",), "not a checkpoint folder"),
            ("plugins", lambda: self.checkpoint(external_plugins=["x.py"]), ("output/checkpoint-5",), "external plugins"),
            ("base", lambda: self.checkpoint(model="/elsewhere/qwen"), ("output/checkpoint-5",), "not a research model"),
            ("tuner", lambda: self.checkpoint(tuner="longlora"), ("output/checkpoint-5",), "Only LoRA and full"),
            ("pickled adapter", lambda: (self.checkpoint(), (self.ui / "output/checkpoint-5/adapter_model.safetensors").unlink()),
             ("output/checkpoint-5",), "no adapter_model.safetensors"),
        ):
            with self.subTest(label):
                prepare()
                self.assertIn(message, self.refused(*arguments))
                self.assertEqual(self.commands, [])
                self.assertEqual(list(self.exports.iterdir()), [])
                for folder in self.ui.iterdir():
                    shutil.rmtree(folder)

    def test_a_damaged_base_model_is_refused(self):
        name = self.checkpoint()
        (self.models / "qwen/w.bin").write_bytes(b"tampered")
        self.assertIn("differs from loaf-model.json", self.refused(name))
        self.assertEqual(self.commands, [])

    def test_a_checkpoint_link_that_leaves_ui_is_refused(self):
        outside = self.ui.parent / "outside"
        outside.mkdir()
        (self.ui / "link").symlink_to(outside)
        self.assertIn("not a checkpoint folder", self.refused("link"))

    def test_a_missing_template_or_model_type_asks_for_one(self):
        name = self.checkpoint(template=None)
        self.assertIn("names no model_type or template", self.refused(name))
        self.run_export(name, "--template", "qwen3")
        self.assertIn("qwen3", self.commands[0])

    def test_the_export_folder_must_be_empty_so_earlier_results_stay(self):
        name = self.checkpoint()
        (self.exports / "earlier").write_text("keep")
        self.assertIn("is not an empty folder", self.refused(name))
        self.assertEqual((self.exports / "earlier").read_text(), "keep")
        self.assertEqual(self.commands, [])
