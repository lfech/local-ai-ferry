# tests/test_swift_export.py - the export worker script docker/swift/export.py, run on temporary folders.
"""Exercise export.py and swift_common.py without Docker, MS-SWIFT or llama.cpp: their commands are recorded."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from loaf.testgroups import optional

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

    # A model that Luntu downloaded: below hub/, with the downloader's record in place of the importer's.
    def download(self):
        folder = self.models / "hub/Org--Tiny"
        folder.mkdir(parents=True)
        files = {"config.json": b"{}", "model.safetensors": b"weights", "tokenizer.json": b"{}"}
        for name, content in files.items():
            (folder / name).write_bytes(content)
        (folder / "loaf-download.json").write_text(json.dumps({
            "format": 1, "kind": "model", "repository": "Org/Tiny", "revision": "main", "commit": "c" * 40,
            "files": {name: {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                      for name, content in files.items()}}))
        return folder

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

    def test_a_downloaded_model_is_a_base_and_can_be_exported_itself(self):
        folder = self.download()
        name = self.checkpoint(model=str(folder))
        for arguments in ((name,), ("--model", str(folder))):
            with self.subTest(arguments=arguments):
                self.run_export(*arguments)
                self.assertEqual(json.loads((self.exports / "export-manifest.json").read_text())["base"], {
                    "name": "hub/Org--Tiny", "source": "hf.co/Org/Tiny", "revision": "c" * 40, "origin": None,
                    "record": "loaf-download.json",
                    "loaf_model_json_sha256": self.common.sha256(folder / "loaf-download.json")})
                self.common.clear_folder(self.exports)
        self.commands.clear()
        (folder / "model.safetensors").write_bytes(b"changed")
        for arguments in ((name,), ("--model", str(folder))):
            self.assertIn("differs from loaf-download.json", self.refused(*arguments))
        (folder / "loaf-download.json").unlink()
        self.assertIn("has no loaf-model.json or loaf-download.json", self.refused(name))
        self.assertEqual(self.commands, [])

    def test_only_a_model_folder_of_the_store_is_a_base(self):
        for path, name in (("qwen", "qwen"), ("hub/a", "hub/a"), ("hub", None), ("", None), ("a/b", None), ("hub/a/b", None),
                           ("..", None), ("hub/..", None), ("../models/qwen", None)):
            with self.subTest(path):
                self.assertEqual(self.common.model_name(f"{self.models}/{path}"), name)
        self.assertIsNone(self.common.model_name(None))
        self.assertIsNone(self.common.model_name("Qwen/Qwen3-0.6B"))

    # promote.py takes the same bases; the new model gets a record of its own and not the downloader's.
    def test_a_checkpoint_of_a_downloaded_model_is_promoted(self):
        folder, promote = self.download(), load("promote")
        promote.common, promote.OUTPUT = self.common, self.exports
        for tuner in ("lora", "full"):
            with self.subTest(tuner):
                name = self.checkpoint(tuner, f"output/{tuner}", model=str(folder))
                with patch.object(sys, "argv", ["promote.py", name, "--name", "new"]), redirect_stdout(io.StringIO()):
                    promote.main()
                record = json.loads((self.exports / "loaf-model.json").read_text())
                self.assertEqual(record["base"], "/models/hub/Org--Tiny")
                self.assertEqual(sorted(record["files"]), ["config.json", "model.safetensors", "tokenizer.json"])
                self.assertFalse((self.exports / "loaf-download.json").exists())
                self.common.clear_folder(self.exports)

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


# A local Ollama HTTP stand-in for register.py: it records every request and tracks the models in /api/tags.
class FakeOllama:
    def __init__(self):
        self.requests = []
        self.models = {}
        self.tag_details = {}
        self.tag_sizes = {}
        self.blob_status = 201
        self.blob_error = None
        self.blob_exists = False
        self.create_status = 200
        self.create_error = None
        self.create_digest = "d" * 64
        self.tags_status = 200
        self.show_get_status = 200
        self.lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def record(self, body=b""):
                with owner.lock:
                    owner.requests.append({"method": self.command, "path": self.path,
                                           "headers": {key.lower(): value for key, value in self.headers.items()},
                                           "body": body})

            def answer(self, status, payload=b""):
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if data:
                    self.wfile.write(data)

            def do_GET(self):
                self.record()
                path = urlsplit(self.path).path
                if path == "/api/tags":
                    if owner.tags_status != 200:
                        self.answer(owner.tags_status, {"error": "tags unavailable"})
                        return
                    with owner.lock:
                        models = [{"name": name, "model": name, "digest": digest,
                                   "size": owner.tag_sizes.get(name),
                                   "modified_at": "2026-12-18T00:00:00Z",
                                   "details": owner.tag_details.get(name, {})}
                                  for name, digest in sorted(owner.models.items())]
                    self.answer(200, {"models": models})
                elif path == "/api/show":
                    if owner.show_get_status != 200:
                        self.answer(owner.show_get_status, {"error": "method not allowed"})
                    else:
                        self.answer(200, {"modelfile": "FROM /gguf/model.gguf\n"})
                else:
                    self.answer(404, {"error": "not found"})

            def do_HEAD(self):
                self.record()
                path = urlsplit(self.path).path
                if path.startswith("/api/blobs/sha256:"):
                    self.answer(200 if owner.blob_exists else 404)
                else:
                    self.answer(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                self.record(body)
                path = urlsplit(self.path).path
                if path.startswith("/api/blobs/sha256:"):
                    if owner.blob_error:
                        self.answer(owner.blob_status, {"error": owner.blob_error})
                    else:
                        self.answer(owner.blob_status)
                elif path == "/api/create":
                    if owner.create_error:
                        self.answer(owner.create_status, {"error": owner.create_error})
                        return
                    payload = json.loads(body)
                    with owner.lock:
                        owner.models[payload["model"]] = owner.create_digest
                    self.answer(owner.create_status, {"status": "success"})
                elif path == "/api/copy":
                    payload = json.loads(body)
                    with owner.lock:
                        owner.models[payload["destination"]] = owner.models[payload["source"]]
                    self.answer(200)
                elif path == "/api/show":
                    self.answer(200, {"modelfile": "FROM /gguf/model.gguf\n"})
                else:
                    self.answer(404, {"error": "not found"})

            def do_DELETE(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.record(body)
                with owner.lock:
                    found = owner.models.pop(json.loads(body)["model"], None)
                self.answer(200 if found else 404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


# EXP-5, EXP-9, RUI-6
@optional("extended")
class RegisterScriptTests(unittest.TestCase):
    """register.py checks and registers exports through a local HTTP stand-in for Ollama, without Docker."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.history, self.pending = root / "history", root / "pending"
        self.history.mkdir()
        self.pending.mkdir()
        self.ollama = FakeOllama()
        self.addCleanup(self.ollama.close)
        self.gguf = b"GGUF test data"
        self.sha = hashlib.sha256(self.gguf).hexdigest()
        self.live = "d" * 64
        self.ollama.create_digest = self.live

    def run_register(self, *arguments, **environment):
        values = os.environ.copy()
        values.update({"LOAF_LUNTU_EXPORT_NAME": "tuned:latest", "LOAF_EXPORT_ROOT": str(self.history),
                       "LOAF_EXPORT_PENDING": str(self.pending), "LOAF_OLLAMA_URL": self.ollama.url})
        for key, value in environment.items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = str(value)
        return subprocess.run([sys.executable, "-I", str(SWIFT / "register.py"), *arguments], capture_output=True,
                              text=True, env=values)

    def write_export(self, *, data=None, size=None, sha=None, file="model.gguf", manifest=True):
        content = self.gguf if data is None else data
        (self.pending / "model.gguf").write_bytes(content)
        if manifest:
            (self.pending / "export-manifest.json").write_text(json.dumps({
                "gguf": {"file": file, "size": len(content) if size is None else size,
                         "sha256": self.sha if sha is None else sha}}), encoding="utf-8")

    def write_record(self, folder, record=None, raw=None):
        path = self.history / folder / "chat-import.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw if raw is not None else json.dumps(record), encoding="utf-8")
        return path

    def record_for(self, name="tuned:latest", **fields):
        return {"chat": name, "gguf_sha256": "a" * 64, "size": len(self.gguf),
                "ollama_digest": self.live, "imported": "2026-12-19T00:00:00+00:00", **fields}

    def check(self, name="tuned:latest"):
        return self.run_register("--check", LOAF_LUNTU_EXPORT_NAME=name)

    def test_check_reports_new_replace_kept_and_other(self):
        result = self.check("Tuned")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"name": "tuned:latest", "exists": False, "replaceable": False,
                                                     "reason": "new", "owner": None})
        self.ollama.models["tuned:latest"] = self.live
        result = self.check()
        self.assertEqual(json.loads(result.stdout), {"name": "tuned:latest", "exists": True, "replaceable": False,
                                                     "reason": "other", "owner": None})
        record = self.write_record("tuned", self.record_for())
        result = self.check()
        self.assertEqual(json.loads(result.stdout), {"name": "tuned:latest", "exists": True, "replaceable": True,
                                                     "reason": "replace", "owner": None})
        record.write_text(json.dumps(self.record_for(kept=True)), encoding="utf-8")
        result = self.check()
        self.assertEqual(json.loads(result.stdout), {"name": "tuned:latest", "exists": True, "replaceable": False,
                                                     "reason": "kept", "owner": None})
        record.write_text(json.dumps(self.record_for(ollama_digest="e" * 64)), encoding="utf-8")
        result = self.check()
        self.assertEqual(json.loads(result.stdout)["reason"], "other")
        record.write_text(json.dumps(self.record_for(gguf_sha256="short")), encoding="utf-8")
        result = self.check()
        self.assertEqual(json.loads(result.stdout)["reason"], "other")
        record.write_text("{", encoding="utf-8")
        result = self.check()
        self.assertEqual(json.loads(result.stdout)["reason"], "other")
        # A tag other than latest maps to the name@tag folder, and the environment name is normalized.
        self.ollama.models["tuned:v2"] = self.live
        self.write_record("tuned@v2", self.record_for(chat="tuned:v2"))
        result = self.check("Tuned:V2")
        self.assertEqual(json.loads(result.stdout), {"name": "tuned:v2", "exists": True, "replaceable": True,
                                                     "reason": "replace", "owner": None})

    def test_check_reports_the_owner_and_registration_refuses_another_account(self):
        self.ollama.models["tuned:latest"] = self.live
        self.write_record("tuned", self.record_for())
        (self.history / "tuned" / "export-manifest.json").write_text(json.dumps(
            {"checkpoint": {"path": "luntu/alice/p1/r1/checkpoint-4"}}), encoding="utf-8")
        result = self.check()
        answer = json.loads(result.stdout)
        self.assertEqual((answer["replaceable"], answer["reason"], answer["owner"]), (True, "replace", "alice"))
        self.write_export()
        result = self.run_register(LOAF_LUNTU_JOB_ACCOUNT="bob")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("belongs to another research account", result.stderr)
        result = self.run_register(LOAF_LUNTU_JOB_ACCOUNT="bob", LOAF_LUNTU_JOB_ADMIN="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_register(LOAF_LUNTU_JOB_ACCOUNT="alice")
        self.assertEqual(result.returncode, 0, result.stderr)
        # History ownership also applies when Ollama no longer lists the name.
        self.ollama.models.pop("tuned:latest", None)
        self.write_export()
        answer = json.loads(self.check().stdout)
        self.assertEqual((answer["exists"], answer["history"], answer["kept"], answer["owner"]),
                         (False, True, False, "alice"))
        result = self.run_register(LOAF_LUNTU_JOB_ACCOUNT="bob")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("belongs to another research account", result.stderr)
        self.write_record("tuned", self.record_for(kept=True))
        self.assertTrue(json.loads(self.check().stdout)["kept"])
        result = self.run_register(LOAF_LUNTU_JOB_ACCOUNT="alice")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("kept version", result.stderr)

    def test_list_models_prints_the_ollama_models_with_their_details(self):
        self.ollama.models.update({"qwen:latest": "a" * 64, "granite:latest": "b" * 64})
        self.ollama.tag_sizes["qwen:latest"] = 531067968
        self.ollama.tag_details["qwen:latest"] = {"family": "qwen2", "parameter_size": "0.5B",
                                                  "quantization_level": "Q8_0"}
        result = self.run_register("--list", LOAF_LUNTU_EXPORT_NAME=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["models"], [
            {"name": "granite:latest", "digest": "b" * 64, "size": None, "modified_at": "2026-12-18T00:00:00Z",
             "family": None, "parameter_size": None, "quantization_level": None},
            {"name": "qwen:latest", "digest": "a" * 64, "size": 531067968,
             "modified_at": "2026-12-18T00:00:00Z", "family": "qwen2", "parameter_size": "0.5B",
             "quantization_level": "Q8_0"},
        ])
        self.ollama.tags_status = 500
        failed = self.run_register("--list", LOAF_LUNTU_EXPORT_NAME=None)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("HTTP 500", failed.stderr)

    def test_check_and_registration_report_invalid_names_and_api_errors(self):
        for environment, message in (({"LOAF_LUNTU_EXPORT_NAME": None}, "LOAF_LUNTU_EXPORT_NAME"),
                                     ({"LOAF_LUNTU_EXPORT_NAME": "bad name!"}, "invalid Ollama model name")):
            with self.subTest(message=message):
                result = self.run_register("--check", **environment)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertRegex(result.stderr, rf"^error: .*{re.escape(message)}")
        self.ollama.tags_status = 500
        result = self.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("error: ", result.stderr)
        self.assertIn("HTTP 500", result.stderr)
        self.assertNotIn("\n", result.stderr.strip())

    def test_registration_uploads_streams_creates_and_records(self):
        self.write_export()
        result = self.run_register(LOAF_LUNTU_EXPORT_NAME="Tuned")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"chat": "tuned:latest", "gguf_sha256": self.sha,
                                                     "size": len(self.gguf), "ollama_digest": self.live})
        blob_path = f"/api/blobs/sha256:{self.sha}"
        requests = self.ollama.requests
        self.assertEqual([(request["method"], request["path"]) for request in requests],
                         [("GET", "/api/tags"), ("HEAD", blob_path), ("POST", blob_path), ("POST", "/api/create"),
                          ("GET", "/api/tags"), ("GET", "/api/show")])
        upload = requests[2]
        self.assertEqual(upload["headers"]["content-length"], str(len(self.gguf)))
        self.assertEqual(upload["headers"]["content-type"], "application/octet-stream")
        self.assertEqual(upload["body"], self.gguf)
        self.assertEqual(json.loads(requests[3]["body"]), {
            "model": "tuned:latest", "files": {"model.gguf": f"sha256:{self.sha}"}, "stream": False})
        record_path = self.pending / "chat-import.json"
        text = record_path.read_text(encoding="utf-8")
        record = json.loads(text)
        self.assertEqual({key: record[key] for key in ("chat", "gguf_sha256", "size", "ollama_digest")},
                         {"chat": "tuned:latest", "gguf_sha256": self.sha, "size": len(self.gguf),
                          "ollama_digest": self.live})
        imported = datetime.fromisoformat(record["imported"])
        self.assertEqual(imported.utcoffset(), timedelta(0))
        self.assertEqual(imported.microsecond, 0)
        self.assertEqual(text, json.dumps(record, indent=2) + "\n")
        self.assertEqual(sorted(path.name for path in self.pending.iterdir()),
                         ["chat-import.json", "export-manifest.json", "model.gguf"])

    # An already stored GGUF blob is reused; Ollama can close an upload of an existing blob with a broken pipe.
    def test_registration_reuses_an_existing_blob(self):
        self.write_export()
        self.ollama.blob_exists = True
        result = self.run_register()
        self.assertEqual(result.returncode, 0, result.stderr)
        methods = [(r["method"], r["path"]) for r in self.ollama.requests]
        self.assertIn(("HEAD", f"/api/blobs/sha256:{self.sha}"), methods)
        self.assertEqual([m for m in methods if m[0] == "POST" and m[1].startswith("/api/blobs/")], [])
        self.assertEqual([m for m in methods if m[1] == "/api/create"], [("POST", "/api/create")])

    def test_registration_accepts_a_post_show_fallback_and_200_blob_upload(self):
        self.write_export()
        self.ollama.blob_status = 200
        self.ollama.show_get_status = 405
        result = self.run_register()
        self.assertEqual(result.returncode, 0, result.stderr)
        shown = [request for request in self.ollama.requests if request["path"] == "/api/show"]
        self.assertEqual([request["method"] for request in shown], ["GET", "POST"])
        self.assertEqual(json.loads(shown[1]["body"]), {"model": "tuned:latest"})

    def test_registration_replaces_an_earlier_export_and_resumes_a_matching_pending_record(self):
        self.ollama.models["tuned:latest"] = self.live
        self.write_record("tuned", self.record_for())
        self.write_export()
        result = self.run_register()
        self.assertEqual(result.returncode, 0, result.stderr)
        # The replaced model gets a second name before the new one is created. Removing that name deletes its GGUF,
        # which Ollama keeps otherwise (OLLAMA_NOPRUNE).
        changes = [(r["method"], r["path"], json.loads(r["body"])) for r in self.ollama.requests
                   if r["path"] in ("/api/copy", "/api/create", "/api/delete")]
        self.assertEqual([change[:2] for change in changes],
                         [("POST", "/api/copy"), ("POST", "/api/create"), ("DELETE", "/api/delete")])
        self.assertEqual(changes[0][2], {"source": "tuned:latest", "destination": "loaf/replaced:latest"})
        self.assertEqual(changes[2][2], {"model": "loaf/replaced:latest"})
        self.assertEqual(self.ollama.models, {"tuned:latest": self.live})
        # A pending record that already matches the live model and manifest GGUF skips upload and create.
        self.write_record("tuned", self.record_for(ollama_digest="e" * 64))
        (self.pending / "chat-import.json").write_text(json.dumps(
            {"chat": "tuned:latest", "gguf_sha256": self.sha, "ollama_digest": self.live}), encoding="utf-8")
        self.ollama.requests.clear()
        result = self.run_register()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(r["method"], r["path"]) for r in self.ollama.requests],
                         [("GET", "/api/tags"), ("GET", "/api/tags"), ("GET", "/api/show")])
        self.assertEqual(json.loads((self.pending / "chat-import.json").read_text(encoding="utf-8"))["gguf_sha256"],
                         self.sha)

    # A refused creation leaves the earlier export under its own name only.
    def test_a_failed_replacement_keeps_the_earlier_export(self):
        self.ollama.models["tuned:latest"] = self.live
        self.write_record("tuned", self.record_for())
        self.write_export()
        self.ollama.create_status, self.ollama.create_error = 500, "no space left"
        result = self.run_register()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no space left", result.stderr)
        self.assertEqual(self.ollama.models, {"tuned:latest": self.live})

    def test_registration_refuses_a_kept_version_and_another_model(self):
        self.ollama.models["tuned:latest"] = self.live
        self.write_export()
        self.write_record("tuned", self.record_for(kept=True))
        result = self.run_register()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("kept version", result.stderr)
        self.assertEqual([r for r in self.ollama.requests if r["method"] == "POST"], [])
        self.assertFalse((self.pending / "chat-import.json").exists())
        # A model of another origin, or without an export record, is never replaced.
        for label, record in (("other digest", self.record_for(ollama_digest="e" * 64)), ("no record", None)):
            with self.subTest(label):
                path = self.history / "tuned/chat-import.json"
                if record is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(json.dumps(record), encoding="utf-8")
                self.ollama.requests.clear()
                result = self.run_register()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Ollama already has tuned:latest from another model; choose another name.",
                              result.stderr)
                self.assertEqual([r for r in self.ollama.requests if r["method"] == "POST"], [])
                self.assertFalse((self.pending / "chat-import.json").exists())

    def test_registration_validates_the_manifest_and_gguf_before_asking_ollama(self):
        def raw_manifest(text):
            (self.pending / "model.gguf").write_bytes(self.gguf)
            (self.pending / "export-manifest.json").write_text(text, encoding="utf-8")

        cases = (
            ("missing manifest", lambda: self.write_export(manifest=False)),
            ("invalid manifest", lambda: raw_manifest("{")),
            ("wrong file", lambda: self.write_export(file="other.gguf")),
            ("zero size", lambda: self.write_export(size=0)),
            ("negative size", lambda: self.write_export(size=-1)),
            ("bool size", lambda: self.write_export(size=True)),
            ("short sha", lambda: self.write_export(sha="a" * 63)),
            ("non-hex sha", lambda: self.write_export(sha="z" * 64)),
            ("size mismatch", lambda: self.write_export(size=len(self.gguf) + 1)),
            ("sha mismatch", lambda: self.write_export(sha="0" * 64)),
        )
        for label, prepare in cases:
            with self.subTest(label):
                for path in self.pending.iterdir():
                    path.unlink()
                prepare()
                self.ollama.requests.clear()
                result = self.run_register()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr.startswith("error: "), result.stderr)
                self.assertEqual(self.ollama.requests, [])
        for path in self.pending.iterdir():
            path.unlink()
        (self.pending / "export-manifest.json").write_text(json.dumps({
            "gguf": {"file": "model.gguf", "size": len(self.gguf), "sha256": self.sha}}))
        result = self.run_register()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("model.gguf is missing", result.stderr)
        self.assertEqual(self.ollama.requests, [])

    def test_registration_reports_blob_create_and_unreachable_errors(self):
        self.write_export()
        self.ollama.blob_status, self.ollama.blob_error = 400, "bad blob"
        result = self.run_register()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("bad blob", result.stderr)
        self.assertFalse((self.pending / "chat-import.json").exists())
        self.ollama.blob_status, self.ollama.blob_error = 201, None
        self.ollama.create_error = "cannot create"
        result = self.run_register()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot create", result.stderr)
        self.assertFalse((self.pending / "chat-import.json").exists())
        self.ollama.create_error = None
        self.ollama.create_status = 500
        result = self.run_register()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTP 500", result.stderr)
        self.ollama.create_status = 200
        # An unreachable API is a clear error line, not a traceback.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        result = self.run_register(LOAF_OLLAMA_URL=f"http://127.0.0.1:{port}")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.startswith("error: "), result.stderr)
        self.assertIn(f"127.0.0.1:{port}", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
