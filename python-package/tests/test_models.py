"""Exercise the model INI, the Hugging Face resolution, the import plan and the models-research export type."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from hashlib import sha1, sha256
import importlib.util
import io
import json
from pathlib import Path
import stat
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from loaf import cli, config, models, transfer
from tests import DATA, ROOT, TESTS_DIR, StockDefaultsTestCase

REV = "a" * 40
OTHER = "b" * 40
CHAT = f"[models.chat.small]\nmodel_gguf = hf.co/owner/repo-GGUF:Q4_K_M\nrevision_gguf = {REV}\n"
RESEARCH = f"[models.research.tiny]\nmodel_safetensors = hf.co/owner/tiny\nrevision_safetensors = {REV}\n"


# Parse one model INI text through a temporary file.
def read(text, name="models.ini"):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(text, encoding="utf-8")
        return models.read(path)


# --- The model INI: two section kinds, exactly one pinned or local source each --- (MOD-2, MOD-3, MOD-4, MOD-7)
class ModelFileTests(unittest.TestCase):
    # Both section kinds parse, with dots in names and defaults for the Ollama name.
    def test_chat_and_research_sections_parse(self):
        found = read(CHAT + "[models.chat.qwen2.5-0.5b]\nname = Tiny:q4\nmodel_gguf = hf.co/a/b:Q8_0\n"
                     f"revision_gguf = {OTHER}\n" + RESEARCH + "[models.research.qwen2.5-0.5b-instruct]\n"
                     f"model_safetensors = hf.co/Qwen/Qwen2.5-0.5B-Instruct\nrevision_safetensors = {OTHER}\n")
        self.assertEqual([m.ollama_name for m in found.chat], ["small:latest", "tiny:q4"])
        self.assertEqual(found.chat[0], models.ChatModel("small", "small:latest", "owner/repo-GGUF", "Q4_K_M", REV))
        self.assertEqual(found.chat[1].section, "qwen2.5-0.5b")
        self.assertEqual([m.name for m in found.research], ["tiny", "qwen2.5-0.5b-instruct"])
        self.assertEqual(found.research[0], models.ResearchModel("tiny", "owner/tiny", REV))

    # A relative path resolves against the folder of the INI, and path entries are the local ones.
    def test_relative_paths_resolve_against_the_ini_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            ini = Path(folder) / "lists/models.ini"
            ini.parent.mkdir()
            ini.write_text("[models.chat.own]\npath = ../files/own.gguf\n[models.research.mine]\npath = /abs/mine\n"
                           + CHAT)
            found = models.read(ini)
        self.assertEqual(found.chat[0].path, Path(folder) / "files/own.gguf")
        self.assertEqual(found.research[0].path, Path("/abs/mine"))
        self.assertEqual([m.section for m in found.local().chat], ["own"])
        self.assertEqual([m.section for m in found.hugging_face().chat], ["small"])
        self.assertEqual(found.hugging_face().research, ())

    # Every malformed entry is refused with a message that names the section and the problem.
    def test_invalid_entries_are_reported(self):
        for text, message in (
            ("# nothing\n", "no models selected"),
            ("[models.default]\nmodel_gguf = hf.co/a/b:Q4\n", r"invalid section \[models.default\]"),
            ("[models.small]\nmodel_gguf = hf.co/a/b:Q4\n", r"invalid section \[models.small\]"),
            ("[models.vllm.x]\nmodel_gguf = hf.co/a/b:Q4\n", "invalid section"),
            ("[DEFAULT]\nmodel_gguf = x\n" + CHAT, r"\[DEFAULT\] is not supported"),
            (CHAT.replace(REV, REV[:12]), "full 40-character lowercase commit"),
            (CHAT.replace(REV, REV.upper()), "full 40-character lowercase commit"),
            (CHAT.replace(f"revision_gguf = {REV}\n", ""), "model_gguf and revision_gguf belong together"),
            (f"[models.chat.x]\nrevision_gguf = {REV}\n", "belong together"),
            ("[models.chat.x]\n", "set model_gguf with revision_gguf, or path"),
            (CHAT + "path = /a.gguf\n", "either model_gguf with revision_gguf, or path, not both"),
            (CHAT + "backend = ollama\n", "unknown key backend"),
            (CHAT + "tool_call_parser = hermes\n", "unknown key tool_call_parser"),
            (CHAT.replace(":Q4_K_M", ""), "needs a quantization"),
            (CHAT.replace("hf.co/", "https://hf.co/"), "expected hf.co/OWNER/REPO"),
            (CHAT + "name = bad name\n", "invalid Ollama name"),
            ("[models.chat.bad/name]\npath = /a.gguf\n", "invalid section|must start with a letter"),
            ("[models.chat..x]\npath = /a.gguf\n", "must start with a letter"),
            (RESEARCH.replace("hf.co/owner/tiny", "hf.co/owner/tiny:Q4"), "expected hf.co/OWNER/REPO"),
            (RESEARCH + "name = x\n", "unknown key name"),
            (RESEARCH + "model_gguf = hf.co/a/b:Q4\n", "unknown key model_gguf"),
            (RESEARCH.replace("[models.research.tiny]", "[models.research.-bad]"), "must start with a letter"),
            (CHAT + CHAT.replace("[models.chat.small]", "[models.chat.small2]") + "name = SMALL:latest\n",
             "duplicate Ollama name"),
            (CHAT + "[models.chat.small]\npath = /a.gguf\n", "already exists"),
            (RESEARCH + RESEARCH.replace("tiny", "TINY"), "duplicate research model name"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(models.ModelFileError, message):
                read(text)

    # Only .ini files are model lists, and unreadable ones name the failure.
    def test_files_must_be_readable_ini_files(self):
        with self.assertRaisesRegex(models.ModelFileError, "use a model INI"):
            read(CHAT, "models.txt")
        with self.assertRaisesRegex(models.ModelFileError, "Cannot read"):
            models.read(Path("/nonexistent/models.ini"))
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(models.ModelFileError):
            (Path(folder) / "models.ini").write_bytes(b"\xff\xfe")
            models.read(Path(folder) / "models.ini")

    # A UTF-8 BOM and CRLF line endings are accepted.
    def test_accepts_a_byte_order_mark_and_crlf(self):
        found = read("﻿" + CHAT.replace("\n", "\r\n"))
        self.assertEqual(found.chat[0].repository, "owner/repo-GGUF")

    # Every shipped list parses and pins its commits.
    def test_all_supplied_lists_parse(self):
        for path in (TESTS_DIR / "fixtures/defaults/models.ini", *ROOT.glob("docs/examples/models/*.ini")):
            with self.subTest(path=path.name):
                found = models.read(path)
                self.assertTrue(found)
                for entry in (*found.chat, *found.research):
                    self.assertRegex(entry.revision, "[0-9a-f]{40}")


# --- Added entries go to the model list itself --- (MOD-5, MOD-7)
class AddedEntryTests(unittest.TestCase):
    # The list has every entry; another file beside it adds none.
    def test_an_added_entry_goes_to_the_model_list(self):
        with tempfile.TemporaryDirectory() as folder:
            ini = Path(folder) / "models.ini"
            ini.write_text(CHAT, encoding="utf-8")
            (Path(folder) / "models.local.ini").write_text(RESEARCH, encoding="utf-8")
            gguf = Path(folder) / "mine.gguf"
            gguf.write_bytes(b"GGUF" + b"x" * 20)
            model_set, section = models.new_entry(ini, "mine", gguf)
            self.assertEqual(ini.read_text(encoding="utf-8"), CHAT)
            models.add_entry(ini, section, model_set.chat[0])
            self.assertEqual(ini.read_text(encoding="utf-8"), f"{CHAT}\n[models.chat.mine]\npath = {gguf}\n")
            found = models.read(ini)
            self.assertEqual(([m.section for m in found.chat], found.research), (["small", "mine"], ()))
            for name in ("small", "mine"):
                with self.subTest(name=name), self.assertRaisesRegex(models.ModelFileError, "already"):
                    models.new_entry(ini, name, gguf)

    # Neither the packaged list, which an update replaces, nor a read-only list takes an entry.
    def test_a_list_that_cannot_keep_an_entry_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            ini = Path(folder) / "models.ini"
            ini.write_text(CHAT, encoding="utf-8")
            gguf = Path(folder) / "mine.gguf"
            gguf.write_bytes(b"GGUF" + b"x" * 20)
            with patch.object(models.assets, "config_dir", return_value=Path(folder)), \
                    self.assertRaisesRegex(models.ModelFileError, "packaged model list.*loaf setup config"):
                models.new_entry(ini, "mine", gguf)
            with patch.object(models.os, "access", return_value=False), \
                    self.assertRaisesRegex(models.ModelFileError, "models.ini is not writable"):
                models.new_entry(ini, "mine", gguf)
            self.assertEqual(ini.read_text(encoding="utf-8"), CHAT)


# --- Hugging Face resolution against canned listings ---
class FakeResponse(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# A canned Hugging Face: file bytes by (repository, path), listings derived from them.
class FakeHub:
    def __init__(self, repositories):
        self.repositories = repositories
        self.requests = []

    def open(self, url):
        self.requests.append(url)
        for repository, files in self.repositories.items():
            tree = f"{models.HUGGING_FACE}/api/models/{repository}/tree/{REV}?recursive=true"
            if url == tree:
                entries = [{"type": "directory", "path": "sub", "oid": "x"}]
                for name, data in files.items():
                    entry = {"type": "file", "path": name, "size": len(data), "oid": self.blob(data)}
                    if name.endswith((".gguf", ".safetensors")):
                        entry["lfs"] = {"oid": sha256(data).hexdigest(), "size": len(data)}
                    entries.append(entry)
                return FakeResponse(json.dumps(entries).encode())
            for name, data in files.items():
                if url == f"{models.HUGGING_FACE}/{repository}/resolve/{REV}/{name}":
                    return FakeResponse(data)
        raise AssertionError(f"unexpected request {url}")

    @staticmethod
    def blob(data):
        return sha1(b"blob %d\0" % len(data) + data).hexdigest()


GGUF_FILES = {"small-Q4_K_M.gguf": b"GGUF" + b"q4" * 50, "small-Q8_0.gguf": b"GGUF8", "small-Q2_K-00001-of-00002.gguf": b"G",
              "small-Q2_K-00002-of-00002.gguf": b"G", "mmproj-Q4_K_M.gguf": b"GGUFmm",
              "mtp-small-Q8_0.gguf": b"GGUFmtp", "README.md": b"# hi"}
RESEARCH_FILES = {"config.json": b"{}", "model.safetensors": b"weights" * 20, "tokenizer.json": b"{}", "README.md": b"x",
                  "LICENSE": b"MIT", "pytorch_model.bin": b"no"}


# The command guard downloads through a disposable worker with a route out (RUI-5, CTL-7).
class RemotePrepareTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.scratch = Path(folder.name).resolve()
        (self.scratch / "chat").mkdir()
        (self.scratch / "chat/small.gguf").write_bytes(b"GGUFsmall")
        (self.scratch / "research/tiny").mkdir(parents=True)
        self.selected = models.ModelSet(
            chat=(models.ChatModel("small", "small:latest", "owner/repo-GGUF", "Q4_K_M"),),
            research=(models.ResearchModel("tiny", "owner/tiny", REV),))

    def answer(self, data=b"GGUFsmall", chat_file="chat/small.gguf"):
        return {
            "chat": [{"name": "small:latest", "section": "small", "file": chat_file,
                      "sha256": sha256(data).hexdigest(), "size": len(data), "revision": OTHER}],
            "research": [{"name": "tiny", "folder": "research/tiny",
                          "manifest": {"files": {"model.safetensors": {"size": 1, "sha256": "1" * 64}}}}],
        }

    # The worker runs the Luntu image with only the online network and the scratch folder writable.
    def test_prepare_remote_uses_an_online_worker_and_maps_the_files(self):
        completed = subprocess.CompletedProcess([], 0, "small: 100%\nLOAF_PREPARED=" + json.dumps(self.answer()) + "\n", "")
        with patch("loaf.models.subprocess.run", return_value=completed) as run:
            prepared = models.prepare_remote(self.selected, self.scratch, image="loaf/luntu:v2", network="v2_research-online")
        command = run.call_args.args[0]
        self.assertEqual(command[:4], ["docker", "run", "--rm", "--pull"])
        self.assertEqual(command[command.index("--network") + 1], "v2_research-online")
        self.assertEqual(command[command.index("--user") + 1], f"{models.os.getuid()}:{models.os.getgid()}")
        self.assertIn("--read-only", command)
        self.assertEqual(command[command.index("--cap-drop") + 1], "ALL")
        self.assertIn("no-new-privileges:true", command)
        self.assertFalse(any("docker.sock" in part for part in command))
        self.assertEqual(command[command.index("--volume") + 1], f"{self.scratch}:/out")
        self.assertEqual(command[-3], "loaf/luntu:v2")
        env = next(part[len("LOAF_MODEL_PREPARE="):] for part in command if part.startswith("LOAF_MODEL_PREPARE="))
        self.assertEqual(json.loads(env), {
            "chat": [{"section": "small", "ollama_name": "small:latest", "repository": "owner/repo-GGUF",
                      "quantization": "Q4_K_M", "revision": ""}],
            "research": [{"name": "tiny", "repository": "owner/tiny", "revision": REV}]})
        chat, = prepared.chat
        self.assertEqual((chat.name, chat.file, chat.sha256, chat.size, chat.section, chat.revision),
                         ("small:latest", self.scratch / "chat/small.gguf", sha256(b"GGUFsmall").hexdigest(),
                          len(b"GGUFsmall"), "small", OTHER))
        research, = prepared.research
        self.assertEqual((research.name, research.folder, research.manifest), ("tiny", self.scratch / "research/tiny",
                                                                              self.answer()["research"][0]["manifest"]))

    # A worker failure returns its message without Docker details; a file outside scratch is refused.
    def test_prepare_remote_reports_failures_and_refuses_escapes(self):
        failed = subprocess.CompletedProcess([], 1, "progress\nerror: Name the model as OWNER/REPO:QUANTIZATION.\n", "")
        with patch("loaf.models.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(models.ModelError, "Name the model as OWNER/REPO:QUANTIZATION"):
                models.prepare_remote(self.selected, self.scratch, image="loaf/luntu:v2", network="net")
        escaped = subprocess.CompletedProcess([], 0, "LOAF_PREPARED=" + json.dumps(self.answer(chat_file="../outside.gguf")) + "\n", "")
        with patch("loaf.models.subprocess.run", return_value=escaped):
            with self.assertRaisesRegex(models.ModelError, "outside the scratch folder"):
                models.prepare_remote(self.selected, self.scratch, image="loaf/luntu:v2", network="net")
        missing = subprocess.CompletedProcess([], 0, "", "")
        with patch("loaf.models.subprocess.run", return_value=missing):
            with self.assertRaisesRegex(models.ModelError, "printed no result"):
                models.prepare_remote(self.selected, self.scratch, image="loaf/luntu:v2", network="net")

    # The source is parsed without a network; only resolving its commit fetches from Hugging Face.
    def test_source_model_needs_no_network_and_with_revision_pins_it(self):
        hub = FakeHub({})
        with patch.object(models, "open_url", side_effect=AssertionError("no network")):
            model = models.source_model("hf.co/owner/repo-GGUF:Q8_0", "Tiny")
        self.assertEqual(model, models.ChatModel("tiny", "tiny:latest", "owner/repo-GGUF", "Q8_0", ""))
        def open_url(url):
            self.assertEqual(url, f"{models.HUGGING_FACE}/api/models/owner/repo-GGUF")
            return FakeResponse(json.dumps({"sha": OTHER}).encode())
        with patch.object(models, "open_url", open_url):
            self.assertEqual(models.with_revision(model).revision, OTHER)


# MOD-5
class HubTests(unittest.TestCase):
    def setUp(self):
        self.hub = FakeHub({"owner/repo-GGUF": GGUF_FILES, "owner/tiny": RESEARCH_FILES})
        for patcher in (patch.object(models, "open_url", self.hub.open), redirect_stdout(io.StringIO())):
            patcher.__enter__()
            self.addCleanup(patcher.__exit__, None, None, None)

    # Exactly one non-shard GGUF file matches a quantization; projectors and shards never do.
    def test_the_quantization_selects_exactly_one_gguf_file(self):
        names = list(GGUF_FILES)
        self.assertEqual(models.gguf_file(names, "Q4_K_M"), "small-Q4_K_M.gguf")
        self.assertEqual(models.gguf_file(names, "q8_0"), "small-Q8_0.gguf")
        self.assertEqual(models.gguf_file([*names, "mtp-small-Q4_K_M.gguf"], "Q4_K_M"), "small-Q4_K_M.gguf")
        self.assertEqual(models.gguf_file(["a/model-q4_k_m.gguf", "model-q4_k_m-00001-of-00002.gguf"], "Q4_K_M"),
                         "a/model-q4_k_m.gguf")
        with self.assertRaisesRegex(models.ModelError, "only split into several files"):
            models.gguf_file(names, "Q2_K")
        with self.assertRaisesRegex(models.ModelError, "found none"):
            models.gguf_file(names, "Q5_K_M")
        with self.assertRaisesRegex(models.ModelError, "found a-Q4_K_M.gguf, b-Q4_K_M.gguf"):
            models.gguf_file(["a-Q4_K_M.gguf", "b-Q4_K_M.gguf"], "Q4_K_M")
        # A longer quantization name never matches by its tail.
        with self.assertRaisesRegex(models.ModelError, "found none"):
            models.gguf_file(["small-IQ4_XS.gguf"], "Q4_XS")
        # Projectors and draft heads never select a model, also when only they carry the quantization.
        for auxiliary in (["mmproj-small-Q8_0.gguf"], ["mtp-small-Q8_0.gguf"],
                          ["mtp/small-Q8_0.gguf"], ["mtp-small-Q8_0-00001-of-00002.gguf"]):
            with self.subTest(files=auxiliary), self.assertRaisesRegex(models.ModelError, "found none"):
                models.gguf_file(auxiliary, "Q8_0")

    # The chat download fetches the one file and verifies its LFS size and SHA-256.
    def test_chat_download_verifies_the_lfs_checksum(self):
        with tempfile.TemporaryDirectory() as folder:
            item = models.download_chat(read(CHAT).chat[0], Path(folder))
            data = GGUF_FILES["small-Q4_K_M.gguf"]
            self.assertEqual((item.name, item.sha256, item.size), ("small:latest", sha256(data).hexdigest(), len(data)))
            self.assertEqual(item.file.read_bytes(), data)
            self.assertEqual(item.file, Path(folder) / "chat/small.gguf")
        self.assertIn(f"{models.HUGGING_FACE}/owner/repo-GGUF/resolve/{REV}/small-Q4_K_M.gguf", self.hub.requests)

    # A truncated or altered file is refused, whatever the server sent.
    def test_a_corrupt_download_is_refused(self):
        original = GGUF_FILES["small-Q4_K_M.gguf"]
        for data in (original[:-1], original + b"x", b"GGUF" + b"zz" * 50):
            GGUF_FILES["small-Q4_K_M.gguf"] = original
            hub = FakeHub({"owner/repo-GGUF": dict(GGUF_FILES)})
            real_open = hub.open

            def tampered(url, data=data, real_open=real_open):
                response = real_open(url)
                return FakeResponse(data) if "resolve" in url else response

            with self.subTest(length=len(data)), patch.object(models, "open_url", tampered), \
                    tempfile.TemporaryDirectory() as folder, self.assertRaises(models.ModelError):
                models.download_chat(read(CHAT).chat[0], Path(folder))

    # HTTP failures explain the cause instead of showing a traceback.
    def test_http_errors_are_explained(self):
        import urllib.error

        def missing(url):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

        with patch.object(models, "open_url", missing), self.assertRaisesRegex(models.ModelError, "does not exist"):
            models.repository_files("a/b", REV)

        def offline(url):
            raise urllib.error.URLError("no route")

        with patch.object(models, "open_url", offline), self.assertRaisesRegex(models.ModelError, "internet access"):
            models.repository_files("a/b", REV)

    # The research download keeps weights, configuration, tokenizer and license files, and records every hash.
    def test_research_download_writes_files_and_a_manifest_input(self):
        with tempfile.TemporaryDirectory() as folder:
            item = models.download_research(read(RESEARCH).research[0], Path(folder))
            self.assertEqual(sorted(path.name for path in item.folder.iterdir()),
                             ["LICENSE", "config.json", "model.safetensors", "tokenizer.json"])
        manifest = item.manifest
        self.assertEqual((manifest["format"], manifest["name"], manifest["source"], manifest["revision"]),
                         (1, "tiny", "hf.co/owner/tiny", REV))
        self.assertEqual(manifest["files"]["model.safetensors"],
                         {"size": 140, "sha256": sha256(RESEARCH_FILES["model.safetensors"]).hexdigest()})
        self.assertNotIn("pytorch_model.bin", manifest["files"])
        self.assertNotIn("README.md", manifest["files"])

    # A snapshot without weights or configuration is no research model.
    def test_a_repository_without_weights_is_refused(self):
        hub = FakeHub({"owner/tiny": {"config.json": b"{}", "README.md": b"x"}})
        with patch.object(models, "open_url", hub.open), tempfile.TemporaryDirectory() as folder, \
                self.assertRaisesRegex(models.ModelError, "needs the Hugging Face layout"):
            models.download_research(read(RESEARCH).research[0], Path(folder))

    # Like vLLM, the safetensors index selects the shards and drops a consolidated duplicate; bad indexes stop early.
    def test_research_download_follows_the_safetensors_index(self):
        index = json.dumps({"weight_map": {"a": "tiny-00001-of-00002.safetensors",
                                           "b": "tiny-00002-of-00002.safetensors"}}).encode()
        files = {"config.json": b"{}", "tiny-00001-of-00002.safetensors": b"one",
                 "tiny-00002-of-00002.safetensors": b"two", "consolidated.safetensors": b"duplicate",
                 "model.safetensors.index.json": index, "tokenizer.json": b"{}"}
        hub = FakeHub({"owner/tiny": files})
        with patch.object(models, "open_url", hub.open), tempfile.TemporaryDirectory() as folder:
            item = models.download_research(read(RESEARCH).research[0], Path(folder))
        self.assertEqual(sorted(item.manifest["files"]),
                         ["config.json", "model.safetensors.index.json", "tiny-00001-of-00002.safetensors",
                          "tiny-00002-of-00002.safetensors", "tokenizer.json"])
        self.assertFalse((item.folder / "consolidated.safetensors").exists())
        broken = {"config.json": b"{}", "model.safetensors": b"w", "gone.safetensors": b"g",
                  "model.safetensors.index.json": json.dumps({"weight_map": {"a": "missing.safetensors"}}).encode()}
        hub = FakeHub({"owner/tiny": broken})
        with patch.object(models, "open_url", hub.open), tempfile.TemporaryDirectory() as folder, \
                self.assertRaisesRegex(models.ModelError, "names missing weight files: missing.safetensors"):
            models.download_research(read(RESEARCH).research[0], Path(folder))
        self.assertEqual([request for request in hub.requests if "/resolve/" in request],
                         [f"{models.HUGGING_FACE}/owner/tiny/resolve/{REV}/model.safetensors.index.json"])


# --- Local entries and the import plan --- (MOD-6)
class ImportTests(unittest.TestCase):
    # A local GGUF file is hashed and checked for its magic bytes.
    def test_local_chat_files(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder) / "own.gguf"
            good.write_bytes(b"GGUF1234")
            item = models.local_chat(models.ChatModel("own", "own:latest", path=good))
            self.assertEqual((item.sha256, item.size, item.mounted), (sha256(b"GGUF1234").hexdigest(), 8, True))
            for name, data, message in (("bad.gguf", b"nope", "not a GGUF file"), ("bad.bin", b"GGUF", "one .gguf file")):
                (Path(folder) / name).write_bytes(data)
                with self.subTest(name=name), self.assertRaisesRegex(models.ModelError, message):
                    models.local_chat(models.ChatModel("x", "x:latest", path=Path(folder) / name))
            link = Path(folder) / "link.gguf"
            link.symlink_to(good)
            with self.assertRaisesRegex(models.ModelError, "regular file"):
                models.local_chat(models.ChatModel("x", "x:latest", path=link))
            with self.assertRaisesRegex(models.ModelError, "colon or comma"):
                models.local_chat(models.ChatModel("x", "x:latest", path=Path(folder) / "a,b.gguf"))

    # A local research folder yields the manifest of its research files only.
    def test_local_research_folders_record_origin_and_hashes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "mine"
            root.mkdir()
            for name, data in (("config.json", b"{}"), ("w.safetensors", b"abc"), ("notes.md", b"x"), ("opt.pt", b"y")):
                (root / name).write_bytes(data)
            item = models.local_research(models.ResearchModel("mine", path=root))
            self.assertEqual(sorted(item.manifest["files"]), ["config.json", "w.safetensors"])
            self.assertEqual((item.manifest["source"], item.manifest["origin"]), ("path", str(root)))
            self.assertNotIn("revision", item.manifest)
            (root / "w.safetensors").unlink()
            with self.assertRaisesRegex(models.ModelError, "needs the Hugging Face layout"):
                models.local_research(models.ResearchModel("mine", path=root))
            with self.assertRaisesRegex(models.ModelError, "not a folder"):
                models.local_research(models.ResearchModel("gone", path=Path(folder) / "gone"))

    # The container runs without a network, mounts local files read-only and receives every checksum in its plan.
    def test_the_import_command_mounts_only_what_it_needs(self):
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            downloaded = models.ChatImport("dl:latest", scratch / "chat/dl.gguf", "1" * 64, 3)
            local = models.ChatImport("own:latest", Path("/data/own.gguf"), "2" * 64, 4, mounted=True)
            tree = models.ResearchImport("mine", Path("/data/mine"), {"files": {}}, mounted=True)
            fetched = models.ResearchImport("tiny", scratch / "research/tiny", {"files": {}})
            command, plan = models.import_command("loaf-v2", scratch, [downloaded, local], [tree, fetched])
        self.assertEqual(command[:10], ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--user", "0:0",
                                        "--read-only"])
        self.assertIn("loaf-v2-models:/ollama", command)
        self.assertIn("loaf-v2-models-research:/research-models", command)
        self.assertIn("/data/own.gguf:/local/chat/1.gguf:ro", command)
        self.assertIn("/data/mine:/local/research/mine:ro", command)
        self.assertIn("DAC_OVERRIDE", command)
        self.assertIn("CHOWN", command)
        self.assertIn(f"{scratch}:/import:ro", command)
        self.assertEqual(command[-3:], ["loaf/ollama-offline:v2", models.IMPORT_SCRIPT, "/import/plan.json"])
        self.assertEqual([(item["name"], item["path"]) for item in plan["chat"]],
                         [("dl:latest", "/import/chat/dl.gguf"), ("own:latest", "/local/chat/1.gguf")])
        self.assertEqual([item["path"] for item in plan["research"]], ["/local/research/mine", "/import/research/tiny"])

    # A missing image is reported before the volumes are touched.
    def test_a_missing_image_stops_the_import_before_any_volume_work(self):
        with tempfile.TemporaryDirectory() as folder, patch("loaf.models.subprocess.run") as run:
            run.return_value.returncode = 1
            with self.assertRaisesRegex(models.ModelError, "Build it with loaf build"):
                models.import_models(Path(folder), "loaf-v2", Path(folder), [], [])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:3], ["docker", "image", "inspect"])

    # The preparation fetches every entry before the caller changes Docker; one failure ends it.
    def test_prepare_reads_all_entries_and_stops_at_the_first_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder) / "ok.gguf"
            good.write_bytes(b"GGUFok")
            found = models.ModelSet((models.ChatModel("ok", "ok:latest", path=good),
                                     models.ChatModel("gone", "gone:latest", path=Path(folder) / "gone.gguf")))
            seen = []
            with self.assertRaisesRegex(models.ModelError, "regular file"):
                models.prepare(found, Path(folder), download=False, step=lambda label, work: (seen.append(label), work())[1])
        self.assertEqual(len(seen), 2)


# The container script, run against temporary folders instead of the volumes.
def load_script():
    spec = importlib.util.spec_from_file_location("import_models", DATA / "docker/ollama/import-models.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.script = load_script()
        self.script.RESEARCH_VOLUME = self.root / "volume"
        self.script.RESEARCH_VOLUME.mkdir()
        self.source = self.root / "source"
        self.source.mkdir()

    def item(self, data=b"abc", name="tiny"):
        (self.source / "w.safetensors").write_bytes(data)
        manifest = {"files": {"w.safetensors": {"size": len(data), "sha256": sha256(data).hexdigest()}}}
        return {"name": name, "path": str(self.source), "manifest": manifest}

    # A copy lands in its own folder with the manifest, and an identical second import changes nothing.
    def test_copy_writes_the_manifest_and_an_identical_import_is_a_noop(self):
        item = self.item()
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.script.check_research(item))
            self.script.import_research(item)
        target = self.script.RESEARCH_VOLUME / "tiny"
        self.assertEqual((target / "w.safetensors").read_bytes(), b"abc")
        self.assertEqual(json.loads((target / "loaf-model.json").read_text())["files"], item["manifest"]["files"])
        self.assertFalse(self.script.check_research(item))
        self.assertEqual(sorted(path.name for path in self.script.RESEARCH_VOLUME.iterdir()), ["tiny"])

    # A different folder of that name is refused and nothing else changes.
    def test_a_different_existing_folder_is_refused(self):
        with redirect_stdout(io.StringIO()):
            self.script.import_research(self.item())
        before = (self.script.RESEARCH_VOLUME / "tiny/w.safetensors").read_bytes()
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as errors:
            self.script.check_research(self.item(b"different"))
        self.assertIn("already holds a different research model", errors.getvalue())
        self.assertEqual((self.script.RESEARCH_VOLUME / "tiny/w.safetensors").read_bytes(), before)

    # A file that changed after the host hashed it aborts the copy and leaves no folder behind.
    def test_a_changed_file_leaves_no_partial_folder(self):
        item = self.item()
        (self.source / "w.safetensors").write_bytes(b"changed")
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.script.import_research(item)
        self.assertEqual(list(self.script.RESEARCH_VOLUME.iterdir()), [])

    # Names that could leave the volume are refused.
    def test_unsafe_names_are_refused(self):
        for name in ("../x", "a/b", ".hidden", ""):
            with self.subTest(name=name), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.script.check_research({**self.item(), "name": name})


# Chat imports against a fake Ollama: registrations, saved Modelfiles and the refusals of an existing name (MOD-6, OLL-1).
class ChatScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.script = load_script()
        self.script.CONFIG = self.root / "config"
        self.script.MODELS = self.root / "models"
        self.registered, self.removed, self.modelfiles = {}, [], {}
        self.script.ollama = self.fake_ollama
        self.script.api = self.fake_api
        self.files = {}

    # A fake `ollama` client: create reads FROM <file>, show prints the registered blob.
    def fake_ollama(self, *arguments, check=True):
        if arguments[0] == "create":
            modelfile = Path(arguments[2]).read_text()
            self.modelfiles[arguments[3]] = modelfile
            source = next(line for line in modelfile.splitlines()
                          if line.startswith("FROM ")).split(" ", 1)[1].strip()
            self.registered[arguments[3]] = self.files[source]
            return subprocess.CompletedProcess(arguments, 0, "", "")
        if arguments[0] == "cp":
            self.registered[arguments[2]] = self.registered[arguments[1]]
            return subprocess.CompletedProcess(arguments, 0, "", "")
        if arguments[0] == "rm":
            self.removed.append(self.registered.pop(arguments[1]))
            return subprocess.CompletedProcess(arguments, 0, "", "")
        return subprocess.CompletedProcess(arguments, 1, "", "not found")

    # A fake HTTP API: /api/tags lists a manifest digest per name, /api/show answers with the Modelfile.
    def fake_api(self, path, body=None):
        if path == "/api/tags":
            return {"models": [{"name": name, "digest": sha256(f"{name}{gguf}".encode()).hexdigest()}
                               for name, gguf in self.registered.items()]}
        digest = self.registered.get(body["model"])
        if digest is None:
            return None
        return {"modelfile": f"FROM /ollama/models/blobs/sha256-{digest}\n"}

    def item(self, data=b"abc", name="tuned:latest", section="tuned"):
        path = self.root / f"{section}-{len(data)}.gguf"
        path.write_bytes(data)
        digest = sha256(data).hexdigest()
        self.files[str(path)] = digest
        return {"name": name, "section": section, "path": str(path), "sha256": digest, "size": len(data)}

    # An exported folder: every file is checked again and the plan's Modelfile registers them together.
    def test_an_exported_folder_registers_with_its_modelfile_and_refuses_a_changed_file(self):
        folder = self.root / "vision"
        folder.mkdir()
        (folder / "model.gguf").write_bytes(b"GGUFmodel")
        (folder / "projector.gguf").write_bytes(b"GGUFprojector")
        files = {name: {"sha256": sha256((folder / name).read_bytes()).hexdigest(), "size": (folder / name).stat().st_size}
                 for name in ("model.gguf", "projector.gguf")}
        item = {"name": "vision:latest", "section": "vision", "path": str(folder), "sha256": files["model.gguf"]["sha256"],
                "size": 9, "files": files,
                "modelfile": f"FROM {folder}/model.gguf\nFROM {folder}/projector.gguf\nPARAMETER stop <end>\n"}
        self.files[str(folder / "model.gguf")] = files["model.gguf"]["sha256"]
        (folder / "projector.gguf").write_bytes(b"changed!!")
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            self.script.import_chat(item, "new")
        self.assertIn("projector.gguf changed after loaf checked it", errors.getvalue())
        self.assertEqual(self.registered, {})
        (folder / "projector.gguf").write_bytes(b"GGUFprojector")
        self.run_import(item)
        self.assertEqual(self.registered["vision:latest"], files["model.gguf"]["sha256"])
        # ollama create received the plan's Modelfile, not a bare FROM line.
        self.assertIn("PARAMETER stop <end>", self.modelfiles["vision:latest"])

    def run_import(self, item):
        with redirect_stdout(io.StringIO()):
            self.script.import_chat(item, self.script.check_chat(item))

    # A new import registers the model and saves the definition that startup replays, so a stale one cannot win.
    def test_import_refreshes_the_saved_modelfile(self):
        item = self.item()
        saved = self.script.CONFIG / "tuned:latest.model"
        saved.parent.mkdir(parents=True)
        # An earlier registration of that name left a Modelfile that offline startup would replay.
        saved.write_text("FROM /ollama/models/blobs/sha256-" + "e" * 64 + "\n")
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as errors:
            self.script.check_chat(item)
        self.assertIn("Ollama no longer has tuned:latest, but its saved Modelfile", errors.getvalue())
        saved.unlink()
        self.run_import(item)
        self.assertEqual(saved.read_text(), f"FROM /ollama/models/blobs/sha256-{item['sha256']}\n")
        record = json.loads((self.script.CONFIG / "tuned:latest.loaf.json").read_text())
        self.assertEqual(record, {"section": "tuned", "sha256": item["sha256"],
                                  "digest": self.fake_api("/api/tags")["models"][0]["digest"]})

    # The same file again is a no-op that still refreshes the saved Modelfile.
    def test_the_same_content_is_kept_and_its_saved_modelfile_refreshed(self):
        item = self.item()
        self.run_import(item)
        (self.script.CONFIG / "tuned:latest.model").write_text("stale")
        self.assertEqual(self.script.check_chat(item), "same")
        self.run_import(item)
        self.assertIn(item["sha256"], (self.script.CONFIG / "tuned:latest.model").read_text())

    # Another entry cannot take a name over; the entry that created it may replace its model.
    def test_a_name_with_other_content_is_replaced_only_by_its_own_entry(self):
        self.run_import(self.item())
        other = self.item(b"different", section="elsewhere")
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            self.script.check_chat(other)
        self.assertEqual(self.registered["tuned:latest"], sha256(b"abc").hexdigest())
        again = self.item(b"changed")
        self.assertEqual(self.script.check_chat(again), "replace")
        self.run_import(again)
        self.assertEqual(self.registered, {"tuned:latest": sha256(b"changed").hexdigest()})
        # The last name of the replaced GGUF is removed, so that Ollama deletes the file.
        self.assertEqual(self.removed, [sha256(b"abc").hexdigest()])
        self.assertIn(again["sha256"], (self.script.CONFIG / "tuned:latest.model").read_text())
        # A model that Ollama has from elsewhere, without loaf's record, is never replaced either.
        self.registered["pulled:latest"] = "d" * 64
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            self.script.check_chat(self.item(b"x", name="pulled:latest", section="pulled"))

    # The record of an import answers for the GGUF only while Ollama's manifest digest is the one that it saw.
    def test_a_registration_that_changed_since_the_import_is_no_longer_the_same(self):
        item = self.item()
        self.run_import(item)
        self.assertEqual(self.script.check_chat(item), "same")
        self.registered["tuned:latest"] = sha256(b"other").hexdigest()
        self.assertIsNone(self.script.registered_digest("tuned:latest"))
        self.assertEqual(self.script.check_chat(item), "replace")

    # loaf model import adds only: an existing Ollama model of the name is refused, also one of the same entry.
    def test_a_new_only_plan_refuses_an_existing_model_even_of_its_own_entry(self):
        item = self.item()
        self.run_import(item)
        self.script.RESEARCH_VOLUME = self.root / "research"
        self.script.start_server = lambda: MagicMock()
        plan = self.root / "plan.json"
        # Without new_only the same entry still replaces its model.
        changed = self.item(b"changed")
        plan.write_text(json.dumps({"chat": [changed], "research": [], "new_only": False}))
        with redirect_stdout(io.StringIO()):
            self.script.main(str(plan))
        self.assertEqual(self.registered["tuned:latest"], sha256(b"changed").hexdigest())
        self.registered["tuned:latest"] = sha256(b"abc").hexdigest()
        before = dict(self.registered)
        changed = self.item(b"changed")
        plan.write_text(json.dumps({"chat": [changed], "research": [], "new_only": True}))
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as errors:
            self.script.main(str(plan))
        self.assertIn("Ollama already has tuned:latest", errors.getvalue())
        self.assertEqual(self.registered, before)
        same = self.item()
        plan.write_text(json.dumps({"chat": [same], "research": [], "new_only": True}))
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            self.script.main(str(plan))


# --- The command: dry runs change nothing, and a failed preparation never reaches Docker --- (MOD-5, MOD-6, MOD-8)
class CommandTests(StockDefaultsTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/cli.ini").write_text("[launcher]\nnamespace = v2\n", encoding="utf-8")
        # No chat service runs unless a test says so.
        running = patch("loaf.cli.running_services", return_value=set())
        self.running = running.start()
        self.addCleanup(running.stop)
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    def invoke(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = cli.main(["--project-dir", str(self.project), *arguments])
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), errors.getvalue()

    def write(self, text):
        path = self.project / "mixed.ini"
        path.write_text(text, encoding="utf-8")
        return path

    # Download lists its Hugging Face entries; model import describes one path and the entry it would add.
    def test_dry_runs_list_their_own_entries_and_start_no_docker(self):
        path = self.write(CHAT + RESEARCH + "[models.chat.own]\npath = files/own.gguf\n")
        own = self.local_gguf()
        folder = self.local_folder()
        with patch("loaf.cli.subprocess.run") as run, patch("loaf.models.subprocess.run") as models_run:
            code, output, _ = self.invoke("download", "models", "--models-file", str(path), "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("Download chat model small:latest from hf.co/owner/repo-GGUF:Q4_K_M at aaaaaaaaaaaa", output)
            self.assertIn("Download research model tiny from hf.co/owner/tiny at aaaaaaaaaaaa", output)
            self.assertNotIn("own.gguf", output)
            self.assertIn("loaf-v2-models-research with loaf/ollama-offline:v2, without a network", output)
            code, output, _ = self.invoke("model", "import", str(own), "--as", "mine", "--models-file", str(path),
                                          "--dry-run")
            self.assertEqual(code, 0, output)
            self.assertIn(f"Import chat model mine:latest from {own}", output)
            self.assertIn(f"[models.chat.mine]\n  path = {own}", output)
            code, output, _ = self.invoke("model", "import", str(folder), "--as", "mine", "--models-file", str(path),
                                          "--dry-run")
            self.assertIn(f"Import research model mine from {folder}", output)
            self.assertNotIn("hf.co/owner", output)
        run.assert_not_called()
        models_run.assert_not_called()
        self.assertEqual(path.read_text(encoding="utf-8"), CHAT + RESEARCH + "[models.chat.own]\npath = files/own.gguf\n")
        self.assertFalse((self.project / "data/.run.lock").exists())

    # A real GGUF import runs the container, then adds the chat entry; the file's other entries stay.
    def test_model_import_of_a_gguf_file_adds_a_chat_entry(self):
        path = self.write(CHAT)
        gguf = self.local_gguf()
        with patch("loaf.cli.Compose.execute"), patch.object(models, "import_models") as imported:
            code, output, errors = self.invoke("model", "import", str(gguf), "--as", "Mine", "--models-file", str(path))
        self.assertEqual(code, 0, errors)
        chat, = imported.call_args.args[3]
        self.assertEqual((chat.name, chat.sha256), ("mine:latest", sha256(gguf.read_bytes()).hexdigest()))
        self.assertEqual(path.read_text(encoding="utf-8"), f"{CHAT}\n[models.chat.Mine]\npath = {gguf}\n")
        self.assertEqual([entry.ollama_name for entry in models.read(path).chat], ["small:latest", "mine:latest"])
        self.assertIn("The chat services do not run. Next: ", output)
        self.assertIn("run chat", output)

    # A folder in Hugging Face layout becomes a research model entry.
    def test_model_import_of_a_safetensors_folder_adds_a_research_entry(self):
        path = self.write(RESEARCH)
        folder = self.local_folder()
        with patch("loaf.cli.Compose.execute"), patch.object(models, "import_models") as imported:
            code, _, errors = self.invoke("model", "import", str(folder), "--as", "own", "--models-file", str(path))
        self.assertEqual(code, 0, errors)
        research, = imported.call_args.args[4]
        self.assertEqual((research.name, sorted(research.manifest["files"])), ("own", ["config.json", "model.safetensors"]))
        self.assertEqual(path.read_text(encoding="utf-8"), f"{RESEARCH}\n[models.research.own]\npath = {folder}\n")
        self.assertEqual([entry.name for entry in models.read(path).research], ["tiny", "own"])

    # An existing entry or Ollama name is never replaced, and a rejected import changes nothing.
    def test_model_import_refuses_existing_names_and_bad_input_without_a_change(self):
        text = CHAT + RESEARCH
        path = self.write(text)
        gguf, folder = self.local_gguf(), self.local_folder()
        with patch("loaf.cli.Compose.execute") as execute, patch.object(models, "import_models") as imported:
            for arguments, message in (
                    ((str(gguf), "--as", "small"), "[models.chat.small] already"),
                    ((str(gguf), "--as", "SMALL"), "[models.chat.small] already"),
                    ((str(folder), "--as", "tiny"), "[models.research.tiny] already"),
                    ((str(self.project / "missing.gguf"), "--as", "gone"), "neither a GGUF file"),
                    ((str(gguf), "--as", "bad name"), "--as bad name"),
                    ((str(self.project),), None)):
                with self.subTest(arguments=arguments):
                    code, _, errors = self.invoke("model", "import", *arguments, "--models-file", str(path))
                    self.assertNotEqual(code, 0)
                    if message:
                        self.assertIn(message, errors)
            # The GGUF check happens before Docker: a file that is no GGUF stops the import.
            fake = self.project / "fake.gguf"
            fake.write_bytes(b"text")
            code, _, errors = self.invoke("model", "import", str(fake), "--as", "fake", "--models-file", str(path))
            self.assertEqual(code, 1)
            self.assertIn("is not a GGUF file", errors)
        execute.assert_not_called()
        imported.assert_not_called()
        self.assertEqual(path.read_text(encoding="utf-8"), text)

    # The old command and its model list import are gone; model import needs --as and an existing list.
    def test_the_old_import_models_command_is_gone_and_model_options_are_checked(self):
        path = self.write(CHAT)
        for arguments, message in ((("import", "--models-file", str(path)), "--models-file is supported by download, model"),
                                   (("model", "import", "x"), "requires --as"),
                                   (("model", "export", "x"), "requires --to"),
                                   (("model", "export", "x", "--to", "y", "--as", "z"), "--as is only supported"),
                                   (("model", "import", "x", "--as", "y", "--to", "z"), "--to is only supported"),
                                   (("model",), "model requires a command"),
                                   (("model", "import"), "takes PATH")):
            with self.subTest(arguments=arguments):
                code, _, errors = self.invoke(*arguments)
                self.assertEqual(code, 2)
                self.assertIn(message, errors)

    # Invalid lists stop before Docker; --models-file needs the models part of download.
    def test_invalid_lists_and_misplaced_options_stop_before_docker(self):
        path = self.write(CHAT.replace(REV, "main"))
        with patch("loaf.cli.models_command") as command:
            code, _, errors = self.invoke("model", "import", str(self.local_gguf()), "--as", "x",
                                          "--models-file", str(path))
            self.assertEqual(code, 1)
            self.assertIn("full 40-character lowercase commit", errors)
            code, _, errors = self.invoke("download", "mcpo", "--models-file", str(path))
            self.assertEqual(code, 2)
            self.assertIn("--models-file requires the models part of download", errors)
        command.assert_not_called()

    # What the disposable Ollama container streams: its tar, handed over without a copy on disk.
    @staticmethod
    def streaming(members):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            for name, content in members:
                member = tarfile.TarInfo(name)
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        calls = []

        @contextmanager
        def stream(project, command, label):
            calls.append(command)
            yield io.BytesIO(data.getvalue())

        return stream, calls

    # Export streams the Modelfile and every file that it names into the folder and saves the store's own Modelfile.
    def test_model_export_of_a_chat_model_writes_every_named_file_and_refreshes_the_saved_modelfile(self):
        path = self.write(CHAT)
        target = self.project / "out"
        projector, adapter = "sha256-" + "b" * 64, "sha256-" + "c" * 64
        original = (f"# Modelfile generated by \"ollama show\"\nFROM /ollama/models/blobs/sha256-{'a' * 64}\n"
                    f"FROM /ollama/models/blobs/{projector}\nADAPTER /ollama/models/blobs/{adapter}\n"
                    f"TEMPLATE \"\"\"{{{{ .Prompt }}}}\nFROM /ollama/models/blobs/sha256-{'d' * 64}\n\"\"\"\n"
                    "PARAMETER stop <end>\n").encode()
        stream, calls = self.streaming([("Modelfile", original), (f"sha256-{'a' * 64}", b"GGUFmodel"),
                                        (projector, b"GGUFprojector"), (adapter, b"adapter")])
        with (patch("loaf.transfer.docker_stream", stream), patch("loaf.transfer.ensure_compose_volume"),
              patch("loaf.transfer.docker_archive") as staged, patch("loaf.models.scratch_folder") as scratch,
              patch("loaf.models.subprocess.run") as run):
            run.return_value.returncode = 0
            code, output, errors = self.invoke("model", "export", "small", "--to", str(target), "--models-file", str(path))
        self.assertEqual(code, 0, errors)
        # Nothing is staged: the tar goes from the container into the folder.
        staged.assert_not_called()
        scratch.assert_not_called()
        command = calls[0]
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertTrue(next(part for part in command if part.startswith("type=volume")).endswith("readonly"))
        self.assertEqual((target / "model.gguf").read_bytes(), b"GGUFmodel")
        self.assertEqual((target / projector).read_bytes(), b"GGUFprojector")
        self.assertEqual((target / adapter).read_bytes(), b"adapter")
        exported = (target / "Modelfile").read_text()
        self.assertIn(f"FROM ./model.gguf\nFROM ./{projector}\nADAPTER ./{adapter}\n", exported)
        # Text inside quotes is no directive; no store path is left in a directive.
        self.assertIn(f'\nFROM /ollama/models/blobs/sha256-{"d" * 64}\n"""', exported)
        self.assertNotIn("FROM /ollama/models/blobs/sha256-" + "a" * 64, exported)
        self.assertEqual(sorted(entry.name for entry in target.iterdir()), sorted(["Modelfile", "model.gguf", projector, adapter]))
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)
        self.assertEqual({stat.S_IMODE(entry.stat().st_mode) for entry in target.iterdir()}, {0o600})
        # The saved definition that offline startup replays keeps the store's paths.
        save = run.call_args_list[-1]
        self.assertEqual((save.args[0][-2:], save.kwargs["input"]), (["loaf-save-modelfile", "small:latest"], original))
        self.assertIn(f"loaf model import {target} --as small", output)

    # A store that sends too little, too much, a link or a foreign reference leaves no folder and saves nothing.
    def test_model_export_of_a_chat_model_that_goes_wrong_leaves_nothing(self):
        path = self.write(CHAT)
        blob = "sha256-" + "a" * 64
        good = f"FROM /ollama/models/blobs/{blob}\n".encode()
        link = tarfile.TarInfo(blob)
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        for label, members, message in (
                ("missing blob", [("Modelfile", good)], "did not send"),
                ("extra member", [("Modelfile", good), (blob, b"GGUF"), ("other", b"x")], "does not name"),
                ("no Modelfile first", [(blob, b"GGUF"), ("Modelfile", good)], "no Modelfile"),
                ("registry reference", [("Modelfile", b"FROM llama3:latest\n")], "no file of the model store"),
                ("not a GGUF", [("Modelfile", good), (blob, b"text")], "is not a GGUF file"),
                ("empty", [], "no Modelfile")):
            target = self.project / "out"
            stream, _ = self.streaming(members)
            with self.subTest(label), patch("loaf.transfer.docker_stream", stream), \
                    patch("loaf.transfer.ensure_compose_volume"), patch("loaf.models.subprocess.run") as run:
                run.return_value.returncode = 0
                code, _, errors = self.invoke("model", "export", "small", "--to", str(target), "--models-file", str(path))
                self.assertEqual(code, 1)
                self.assertIn(message, errors)
                self.assertFalse(target.exists())
                self.assertEqual(run.call_count, 1, "only the image check ran; no definition was saved")
        # A failing container ends the export and removes the folder, which was new.
        @contextmanager
        def failing(project, command, label):
            yield io.BytesIO(b"")
            raise subprocess.CalledProcessError(1, command)

        with patch("loaf.transfer.docker_stream", failing), patch("loaf.transfer.ensure_compose_volume"), \
                patch("loaf.models.subprocess.run") as run:
            run.return_value.returncode = 0
            code, _, _ = self.invoke("model", "export", "small", "--to", str(self.project / "out"), "--models-file", str(path))
        self.assertEqual((code, (self.project / "out").exists()), (1, False))

    # A destination that holds something is refused before Docker, and nothing is written.
    def test_model_export_refuses_a_destination_that_is_not_empty(self):
        path = self.write(CHAT)
        target = self.project / "out"
        target.mkdir()
        (target / "keep.txt").write_text("keep", encoding="utf-8")
        with patch("loaf.cli.subprocess.run") as run, patch("loaf.models.subprocess.run") as models_run, \
                patch("loaf.transfer.docker_stream") as archive:
            code, _, errors = self.invoke("model", "export", "small", "--to", str(target), "--models-file", str(path))
            self.assertEqual(code, 1)
            self.assertIn("is not empty", errors)
            file = self.project / "file"
            file.write_text("x", encoding="utf-8")
            code, _, errors = self.invoke("model", "export", "small", "--to", str(file), "--models-file", str(path))
            self.assertEqual((code, "is not a folder" in errors), (1, True))
        run.assert_not_called()
        models_run.assert_not_called()
        archive.assert_not_called()
        self.assertEqual([entry.name for entry in target.iterdir()], ["keep.txt"])

    # A research model is copied without its loaf-model.json, and a failed copy removes the new folder.
    def test_model_export_of_a_research_model_copies_its_files(self):
        path = self.write(RESEARCH)
        target = self.project / "out"
        stream, _ = self.streaming([("tiny", b""), ("tiny/config.json", b"{}"), ("tiny/model.safetensors", b"weights"),
                                    ("tiny/loaf-model.json", b"{}"), ("tiny/note.bin", b"no")])
        with patch("loaf.transfer.docker_stream", stream), patch("loaf.transfer.docker_archive") as staged:
            code, _, errors = self.invoke("model", "export", "tiny", "--to", str(target), "--models-file", str(path))
        self.assertEqual(code, 0, errors)
        staged.assert_not_called()
        self.assertEqual(sorted(entry.name for entry in target.iterdir()), ["config.json", "model.safetensors"])
        broken = self.project / "broken"
        stream, _ = self.streaming([("tiny/readme.txt", b"")])
        with patch("loaf.transfer.docker_stream", stream):
            code, _, errors = self.invoke("model", "export", "tiny", "--to", str(broken), "--models-file", str(path))
        self.assertEqual((code, broken.exists()), (1, False))
        self.assertIn("config.json and *.safetensors", errors)

    # The export names a section that model import accepts, refuses names Ollama cannot hold, and is owner-only.
    def test_model_export_prints_a_valid_section_name_and_refuses_bad_names(self):
        target = self.project / "out"
        path = self.write(CHAT)
        stream, _ = self.streaming([("Modelfile", f"FROM /ollama/models/blobs/sha256-{'a' * 64}\n".encode()),
                                    (f"sha256-{'a' * 64}", b"GGUF1234")])
        with (patch("loaf.transfer.docker_stream", stream), patch("loaf.transfer.ensure_compose_volume"),
              patch("loaf.models.subprocess.run") as run):
            run.return_value.returncode = 0
            code, output, errors = self.invoke("model", "export", "Tuned:v2", "--to", str(target),
                                               "--models-file", str(path))
        self.assertEqual(code, 0, errors)
        self.assertIn(f"loaf model import {target} --as tuned\n", output)
        self.assertNotIn("--as tuned:v2", output)
        self.assertEqual(models.section_name("hf.co/Owner/Repo:Q4"), "hf.co-Owner-Repo")
        self.assertEqual(models.section_name(":x"), "model")
        with patch("loaf.transfer.docker_stream") as opened:
            code, _, errors = self.invoke("model", "export", "../x", "--to", str(self.project / "d"),
                                          "--models-file", str(path))
        self.assertEqual(code, 1)
        self.assertIn("neither a model of", errors)
        self.assertNotIn("Traceback", errors)
        opened.assert_not_called()
        self.assertFalse((self.project / "d").exists())

    # A folder that 'loaf model export' wrote: the Modelfile with ./NAME files, a projector and an adapter.
    def exported_folder(self, modelfile=None):
        folder = self.project / "files/vision"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model.gguf").write_bytes(b"GGUFmodel")
        (folder / "projector.gguf").write_bytes(b"GGUFprojector")
        (folder / "adapter.bin").write_bytes(b"adapter")
        (folder / "Modelfile").write_text(modelfile or (
            'FROM ./model.gguf\nFROM ./projector.gguf\nADAPTER ./adapter.bin\nPARAMETER stop <end>\n'
            'TEMPLATE """{{ .Prompt }}\nFROM /etc/passwd\n"""\n'), encoding="utf-8")
        return folder

    # An exported folder is a chat model: its entry holds the folder, and the plan carries every file and the
    # Modelfile with the container's mount paths.
    def test_model_import_of_an_exported_folder_registers_all_its_files(self):
        path = self.write(CHAT)
        folder = self.exported_folder()
        with patch("loaf.cli.Compose.execute"), patch.object(models, "import_models") as imported:
            code, output, errors = self.invoke("model", "import", str(folder), "--as", "Vision", "--models-file", str(path))
        self.assertEqual(code, 0, errors)
        chat, = imported.call_args.args[3]
        self.assertEqual((chat.name, chat.file, sorted(chat.files)),
                         ("vision:latest", folder, ["adapter.bin", "model.gguf", "projector.gguf"]))
        self.assertEqual(chat.sha256, sha256(b"GGUFmodel").hexdigest())
        self.assertEqual(path.read_text(encoding="utf-8"), f"{CHAT}\n[models.chat.Vision]\npath = {folder}\n")
        self.assertEqual(models.read(path).chat[-1].path, folder)
        command, plan = models.import_command("loaf-v2", self.project, [chat], [])
        self.assertIn(f"{folder}:/local/chat/0:ro", command)
        item, = plan["chat"]
        self.assertEqual(item["modelfile"].splitlines()[:3], [
            "FROM /local/chat/0/model.gguf", "FROM /local/chat/0/projector.gguf", "ADAPTER /local/chat/0/adapter.bin"])
        # Text inside quotes is kept as written.
        self.assertIn('\nFROM /etc/passwd\n"""', item["modelfile"])
        self.assertEqual(item["files"]["projector.gguf"]["sha256"], sha256(b"GGUFprojector").hexdigest())

    # A folder that names anything but its own regular files, or is incomplete, is refused before Docker and the
    # model list stays as it was.
    def test_model_import_of_a_bad_exported_folder_is_refused_without_a_change(self):
        path = self.write(CHAT)
        text = path.read_text(encoding="utf-8")
        cases = (
            ("FROM /etc/passwd\n", "must name a file of the folder as ./NAME"),
            ("from llama3:latest\n", "must name a file of the folder as ./NAME"),
            ("FROM ./model.gguf\nADAPTER ../model.gguf\n", "must name a file of the folder as ./NAME"),
            ("FROM ./gone.gguf\n", "must be a regular file"),
            ("FROM ./adapter.bin\n", "is not a GGUF file"),
            ("ADAPTER ./adapter.bin\nFROM ./model.gguf\n", "must start its files with a FROM line"),
            ("PARAMETER stop x\n", "must start its files with a FROM line"))
        for modelfile, message in cases:
            folder = self.exported_folder(modelfile)
            with self.subTest(modelfile=modelfile), patch("loaf.cli.Compose.execute") as execute, \
                    patch.object(models, "import_models") as imported:
                code, _, errors = self.invoke("model", "import", str(folder), "--as", "vision", "--models-file", str(path))
                self.assertEqual(code, 1)
                self.assertIn(message, errors)
                execute.assert_not_called()
                imported.assert_not_called()
        # A linked file and a linked Modelfile are no regular files.
        folder = self.exported_folder()
        (folder / "projector.gguf").unlink()
        (folder / "projector.gguf").symlink_to(folder / "model.gguf")
        with patch("loaf.cli.Compose.execute") as execute:
            code, _, errors = self.invoke("model", "import", str(folder), "--as", "vision", "--models-file", str(path))
        self.assertEqual((code, "must be a regular file" in errors), (1, True))
        execute.assert_not_called()
        self.assertEqual(path.read_text(encoding="utf-8"), text)

    # The models.ini parser accepts a folder with a Modelfile and refuses one without.
    def test_the_parser_checks_a_chat_folder_for_its_modelfile(self):
        folder = self.exported_folder()
        found = read(f"[models.chat.vision]\npath = {folder}\n")
        self.assertEqual(found.chat[0].path, folder)
        (folder / "Modelfile").unlink()
        with self.assertRaisesRegex(models.ModelFileError, "is a folder without a Modelfile"):
            read(f"[models.chat.vision]\npath = {folder}\n")
        # Without a Modelfile the same folder can still be a research model.
        self.assertEqual(read(f"[models.research.vision]\npath = {folder}\n").research[0].path, folder)

    # A running chat service stops for the import and starts again, on CPU when it served on CPU.
    def test_model_import_resumes_the_serving_profile_that_ran(self):
        path = self.write(CHAT)
        for cpu in (False, True):
            gguf = self.local_gguf()
            order, plans = [], []
            original = cli.service_plan

            def plan_spy(settings, chosen, *, recreate=False, timeout, cpu=False, exact=False):
                plans.append((tuple(chosen), cpu, exact))
                result = original(settings, chosen, recreate=recreate, timeout=timeout, cpu=cpu, exact=exact)
                order.append(("plan", [step.arguments[0] for step in result]))
                return result

            with self.subTest(cpu=cpu), \
                    patch("loaf.cli.running_services", return_value={"ollama", "webui"}), \
                    patch("loaf.cli.connect") as connect, \
                    patch("loaf.cli.serves_on_cpu", return_value=cpu), \
                    patch("loaf.cli.service_plan", side_effect=plan_spy), \
                    patch("loaf.cli.Compose.execute", side_effect=lambda step: order.append(("step", step.arguments[0]))), \
                    patch.object(models, "import_models", side_effect=lambda *a, **k: order.append(("import",))):
                code, output, errors = self.invoke("model", "import", str(gguf), "--as", f"mine{cpu}",
                                                   "--models-file", str(path))
            self.assertEqual(code, 0, errors)
            self.assertEqual(order[:2], [("step", "stop"), ("import",)])
            self.assertEqual(plans, [(("ollama", "webui"), cpu, True)])
            self.assertIn(("step", "up"), order)
            self.assertLess(order.index(("import",)), order.index(("step", "up")))
            self.assertIn("Ollama and Open WebUI run again.", output)
            self.assertNotIn("Next:", output)
            connect.assert_called_once()

    # A failing import still starts serving again and adds no entry; a failing Docker query changes nothing.
    def test_model_import_failures_resume_serving_and_leave_the_list_alone(self):
        path = self.write(CHAT)
        gguf = self.local_gguf()
        with patch("loaf.cli.running_services", return_value={"ollama"}), patch("loaf.cli.connect"), \
                patch("loaf.cli.serves_on_cpu", return_value=False), \
                patch("loaf.cli.service_plan",
                      return_value=[cli.Step(("offline",), ("up", "-d"), "start")]) as started, \
                patch("loaf.cli.Compose.execute") as execute, \
                patch.object(models, "import_models", side_effect=models.ModelError("import failed")):
            code, _, errors = self.invoke("model", "import", str(gguf), "--as", "mine", "--models-file", str(path))
        self.assertEqual((code, "import failed" in errors), (1, True))
        started.assert_called_once()
        started_args = started.call_args.args
        self.assertEqual(started_args[1], ["ollama"])
        self.assertEqual([call.args[0].arguments for call in execute.call_args_list],
                         [("stop", *cli.MODEL_VOLUME_SERVICES), ("up", "-d")])
        self.assertEqual(path.read_text(encoding="utf-8"), CHAT)
        with patch("loaf.cli.running_services", side_effect=cli.DockerQueryError("no docker")), \
                patch("loaf.cli.Compose.execute") as execute, patch("loaf.cli.service_plan") as started, \
                patch.object(models, "import_models") as imported:
            code, _, errors = self.invoke("model", "import", str(gguf), "--as", "mine", "--models-file", str(path))
        self.assertEqual((code, "no docker" in errors), (1, True))
        execute.assert_not_called()
        started.assert_not_called()
        imported.assert_not_called()
        self.assertEqual(path.read_text(encoding="utf-8"), CHAT)

    # In the guard the online worker downloads and resolves the commit; the guard itself never fetches.
    def test_guard_model_download_uses_the_online_worker(self):
        prepared = models.Prepared(chat=[models.ChatImport("small:latest", self.project / "small.gguf", "1" * 64, 3,
                                                           section="small", revision=REV)])
        with patch.object(cli.luntu, "in_guard", return_value=True), \
                patch.object(cli.luntu, "stored_settings", return_value={"online.enabled": "true"}), \
                patch.object(cli.models, "hugging_face_model", side_effect=AssertionError("guard fetched")), \
                patch.object(cli.models, "prepare_remote", return_value=prepared) as remote, \
                patch.object(cli.models, "prepare", side_effect=AssertionError("guard downloaded")), \
                patch.object(cli.training, "ensure_online_network") as network, \
                patch("loaf.cli.Compose.execute"), patch.object(cli.models, "import_models") as imported:
            code, output, errors = self.invoke("model", "download", "owner/repo-GGUF:Q4_K_M")
        self.assertEqual(code, 0, errors)
        network.assert_called_once_with(self.project, "loaf-v2")
        self.assertEqual(remote.call_args.kwargs["network"], f"loaf-v2_{cli.training.ONLINE_NETWORK}")
        self.assertEqual(remote.call_args.kwargs["image"], cli.luntu.image_name("loaf-v2"))
        self.assertEqual(remote.call_args.args[0].chat[0].revision, "")
        imported.assert_called_once()
        self.assertIn(f"repo:q4_k_m is ready, from commit {REV} of owner/repo-GGUF", output)

    # download models does not resume: it never asks which services run.
    def test_download_models_does_not_resume_serving(self):
        path = self.write(CHAT)
        with patch("loaf.cli.running_services") as running, patch("loaf.cli.Compose.execute") as execute, \
                patch("loaf.cli.subprocess.run") as run:
            code, output, errors = self.invoke("download", "models", "--models-file", str(path), "--dry-run")
        self.assertEqual(code, 0, errors)
        running.assert_not_called()
        execute.assert_not_called()
        run.assert_not_called()

    # Paths that a models.ini line cannot hold are refused, and an entry that does not read back is undone.
    def test_model_import_refuses_unholdable_paths_and_undoes_a_bad_append(self):
        path = self.write(CHAT)
        text = path.read_text(encoding="utf-8")
        odd = self.project / "files" / "odd\nname.gguf"
        odd.parent.mkdir(exist_ok=True)
        odd.write_bytes(b"GGUF" + b"x" * 20)
        spaced = self.project / "files" / "trail .gguf "
        spaced.write_bytes(b"GGUF" + b"x" * 20)
        with patch("loaf.cli.Compose.execute") as execute, patch.object(models, "import_models") as imported:
            for odd_path in (odd, spaced):
                with self.subTest(path=odd_path):
                    code, _, errors = self.invoke("model", "import", str(odd_path), "--as", "odd", "--models-file", str(path))
                    self.assertEqual(code, 1)
                    self.assertIn("control characters or leading or trailing whitespace", errors)
        execute.assert_not_called()
        imported.assert_not_called()
        self.assertEqual(path.read_text(encoding="utf-8"), text)

        gguf = self.local_gguf()
        model_set, section = models.new_entry(path, "mine", gguf)
        entry = model_set.chat[0]
        # Another path than the one the file reads back with.
        wrong = models.ChatModel("mine", "mine:latest", path=self.project / "elsewhere.gguf")
        with self.assertRaisesRegex(models.ModelFileError, "restored and nothing was added"):
            models.add_entry(path, section, wrong)
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        # A section that reads back as two entries or as none is refused too.
        with self.assertRaises(models.ModelFileError):
            models.add_entry(path, section + "[models.chat.extra]\npath = " + str(gguf) + "\n", entry)
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        models.add_entry(path, section, entry)
        self.assertEqual([model.section for model in models.read(path).chat], ["small", "mine"])

    # The dry-run option tells the truth about the transfer commands.
    def test_the_dry_run_help_names_the_commands_that_read_docker_state(self):
        for command in (("export",), ("import",), ("model", "export")):
            with self.subTest(command=command):
                code, output, _ = self.invoke(*command, "--help")
                self.assertIn("read Docker state", " ".join(output.split()))
                self.assertNotIn("Preview without running Docker", " ".join(output.split()))

    # A GGUF file and a Hugging Face folder to import, below the project.
    def local_gguf(self):
        path = self.project / "files/own.gguf"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"GGUF" + b"x" * 20)
        return path

    def local_folder(self):
        path = self.project / "files/mine"
        path.mkdir(parents=True, exist_ok=True)
        (path / "config.json").write_text("{}", encoding="utf-8")
        (path / "model.safetensors").write_bytes(b"weights")
        return path


# --- loaf model rm: the hint about models.ini appears only for models that it lists ---
class ModelRemoveMessageTests(unittest.TestCase):
    def remove(self, ini_text, name):
        with tempfile.TemporaryDirectory() as folder:
            ini = Path(folder) / "models.ini"
            ini.write_text(ini_text, encoding="utf-8")
            args = MagicMock(dry_run=False, yes=True, verbose=0, research=False)
            scope = MagicMock(project_dir=Path(folder), namespace="t")
            output = io.StringIO()
            with patch.object(cli.training, "chat_exists", return_value=True), \
                    patch.object(cli.training, "remove_chat"), patch.object(cli, "running_ollama", return_value="c1"), \
                    patch.object(cli, "confirm_transfer", return_value=True), patch.object(cli, "project_lock"), \
                    redirect_stdout(output):
                cli.model_remove_command(args, scope, MagicMock(), ini, name)
            return output.getvalue()

    def test_the_download_hint_names_only_listed_models(self):
        self.assertIn("would bring it back", self.remove(CHAT, "small"))
        kept = self.remove(CHAT, "ferry-m0:v1")
        self.assertIn("Removed ferry-m0:v1.", kept)
        self.assertNotIn("bring it back", kept)
        self.assertNotIn("bring it back", self.remove("not an ini [", "small"))


# --- The models-research export type replaces vllm --- (MOD-1, BAK-4)
class BackupTypeTests(unittest.TestCase):
    # The type is portable, backed up with the other volumes and named in the resource lists.
    def test_research_models_is_a_portable_volume_type(self):
        self.assertIn("models-research", transfer.TYPES)
        self.assertIn("models-research", transfer.PORTABLE_TYPES)
        self.assertIn("models-research", transfer.ALIASES["volumes"])
        self.assertEqual(transfer.MANAGED_VOLUMES["models-research"], {"models-research": "data"})
        self.assertNotIn("vllm", transfer.TYPES)
        self.assertIn("models-research", transfer.default_export_types(
            Path("/nonexistent"), config.Settings(), terminal=False, mcpo_enabled=False, insight_enabled=False,
            training_enabled=False))
        self.assertEqual(transfer.type_selection(["models-research"]).operations, [(True, "models-research")])

    # The retired vllm type is refused by name, not silently aliased.
    def test_the_vllm_type_is_refused(self):
        with self.assertRaisesRegex(transfer.TransferError, "The vllm archive type was removed"):
            transfer.type_selection(["vllm"])

    # An archive of the earlier release is refused with a pointer to that release, before anything changes.
    def test_old_archives_with_a_vllm_type_are_refused(self):
        manifest = {"format": transfer.ARCHIVE_FORMAT, "version": transfer.ARCHIVE_VERSION, "deployment": "",
                    "items": [{"type": "vllm", "members": [{"path": "vllm.tar", "size": 1, "sha256": "0" * 64}]}]}
        with self.assertRaisesRegex(transfer.TransferError, "retired vllm type.*release that created"):
            transfer.validate_manifest(manifest, transfer.ARCHIVE_VERSION, "old.tar.gz")
        manifest["items"][0]["type"] = "login"
        with self.assertRaisesRegex(transfer.TransferError, "retired login type"):
            transfer.validate_manifest(manifest, transfer.ARCHIVE_VERSION, "old.tar.gz")
        self.assertIn("loaf/vllm", transfer.RETIRED_IMAGES)

    # A vllm image in an archive's images.tar is refused the same way.
    def test_old_archives_with_the_vllm_image_are_refused(self):
        stream = io.BytesIO()
        with patch.object(transfer, "saved_image_tags", return_value={"loaf/vllm:latest": {"linux/amd64"}}):
            with self.assertRaisesRegex(transfer.TransferError, "retired image loaf/vllm:latest"):
                transfer.check_member("images.tar", stream)

    # No image list names the vLLM image any more.
    def test_image_lists_have_no_vllm_image(self):
        self.assertFalse([name for name in transfer.image_names("loaf-v2", include_terminal=True, include_mcpo=True,
                                                                 include_web_search=True, include_insight=True)
                          if "vllm" in name])


if __name__ == "__main__":
    unittest.main()
