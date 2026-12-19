"""Offline checks of the MCPO image runtime (docker/mcpo/runtime.py) with a temporary volume and no containers."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

DATA = Path(__file__).resolve().parents[1] / "src/loaf/data"
REGISTRY = "https://registry.example/npm/"
NODE = {"command": "npx", "args": ["-y", "demo@1.0.0"]}
PYTHON = {"command": "uvx", "args": ["--from", "demo==1.0.0", "demo-cli"]}


def load_runtime():
    spec = importlib.util.spec_from_file_location("loaf_mcpo_runtime_unit", DATA / "docker/mcpo/runtime.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def lock(**package):
    return {"packages": {"": {"dependencies": {"demo": "1.0.0"}},
                         "node_modules/demo": {"resolved": REGISTRY + "demo/-/demo-1.0.0.tgz",
                                               "integrity": "sha512-abc", **package}}}


def generation_of(definition, image):
    payload = json.dumps({"definition": definition, "image": image}, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode()
    return sha256(payload).hexdigest()


# MCP-1
class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.runtime = load_runtime()
        folder = tempfile.TemporaryDirectory(prefix="loaf-mcpo-runtime-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.volume = self.root / "volume"
        self.volume.mkdir()
        patcher = patch.object(self.runtime, "VOL", self.volume)
        patcher.start()
        self.addCleanup(patcher.stop)

    # Lay out one prepared generation of a Node server the way publish stores it.
    def prepared(self, definition=None, image="sha256:" + "c" * 64, *, registry=REGISTRY):
        definition = definition or {"mcpServers": {"js": NODE}}
        generation = generation_of(definition, image)
        base = self.volume / "prepared" / generation
        script = base / "tools/js/node_modules/demo/cli.js"
        script.parent.mkdir(parents=True)
        script.write_text("", encoding="utf-8")
        self.runtime.write(base / "tools/js/entrypoint.json", "tools/js/node_modules/demo/cli.js")
        self.runtime.write(base / "tools/js/package-lock.json", lock())
        self.runtime.write(base / "definition.json", definition)
        self.runtime.write(base / "ready.json", {"generation": generation, "image": image, "registry": registry})
        (self.volume / "state").mkdir(exist_ok=True)
        (self.volume / "key").write_text("d" * 64 + "\n", encoding="ascii")
        return generation, base

    def test_json_helpers_are_compact_and_deterministic(self):
        path = self.root / "value.json"
        self.runtime.write(path, {"b": 1, "a": "é"})
        self.assertEqual(path.read_text(encoding="utf-8"), '{"a":"é","b":1}')
        self.assertEqual(self.runtime.read(path), {"a": "é", "b": 1})

    def test_a_package_lock_must_match_the_package_registry_and_integrity(self):
        self.runtime.check_lock(lock(), REGISTRY, "demo", "1.0.0")
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.runtime.check_lock(lock(), REGISTRY, "demo", "2.0.0")
        for package in ({"resolved": "https://evil.example/npm/demo.tgz"}, {"resolved": "http://registry.example/npm/x"},
                        {"resolved": "https://user@registry.example/npm/x"}, {"resolved": "https://registry.example/other/x"},
                        {"link": True}, {"integrity": "sha1-abc"}, {"integrity": ""}):
            with self.subTest(package=package), self.assertRaisesRegex(ValueError, "integrity hash|registry"):
                self.runtime.check_lock(lock(**package), REGISTRY, "demo", "1.0.0")

    def test_npm_preparation_installs_and_selects_the_executable(self):
        def fake_npm(project, registry, output, *arguments):
            if arguments[0] == "ci":
                package = project / "node_modules/demo"
                (package / "bin").mkdir(parents=True)
                (package / "bin/run.js").write_text("", encoding="utf-8")
                (project / "node_modules/.bin").mkdir()
                (package / "package.json").write_text(json.dumps(
                    {"name": "demo", "version": "1.0.0", "bin": {"demo": "bin/run.js"}}), encoding="utf-8")
            else:
                self.runtime.write(project / "package-lock.json", lock())

        project = self.root / "project"
        project.mkdir()
        with patch.object(self.runtime, "npm", fake_npm):
            script = self.runtime.prepare_npm(project, "js", NODE, REGISTRY, None, None)
        self.assertEqual(script, (project / "node_modules/demo/bin/run.js").resolve())
        self.assertFalse((project / "node_modules/.bin").exists())
        self.assertEqual(self.runtime.read(project / "package.json")["dependencies"], {"demo": "1.0.0"})

    def test_npm_preparation_refuses_wrong_metadata_and_escaping_executables(self):
        cases = {
            "installed package does not match": {"name": "demo", "version": "9.9.9", "bin": "bin/run.js"},
            "name an executable": {"name": "demo", "version": "1.0.0", "bin": {"a": "a.js", "b": "b.js"}},
            "invalid npm executable path": {"name": "demo", "version": "1.0.0", "bin": "../../outside.js"},
        }
        for message, metadata in cases.items():
            project = self.root / message.replace(" ", "-")
            project.mkdir()

            def fake_npm(project, registry, output, *arguments, metadata=metadata):
                if arguments[0] == "ci":
                    package = project / "node_modules/demo"
                    package.mkdir(parents=True)
                    (package / "package.json").write_text(json.dumps(metadata), encoding="utf-8")
                    (project / "node_modules/outside.js").write_text("", encoding="utf-8")

            with self.subTest(message=message), patch.object(self.runtime, "npm", fake_npm), \
                    self.assertRaisesRegex(ValueError, message):
                self.runtime.prepare_npm(project, "js", NODE, REGISTRY, lock(), None)

    def test_python_preparation_needs_uv(self):
        with patch.object(self.runtime.shutil, "which", return_value=None), self.assertRaisesRegex(ValueError, "Python tool"):
            self.runtime.prepare_python(self.root, "demo==1.0.0", None)

    def test_launch_arguments_name_the_prepared_executable(self):
        generation, base = self.prepared()
        self.assertEqual(self.runtime.launch_arguments(base, "js", NODE),
                         [self.runtime.NODE, str(base / "tools/js/node_modules/demo/cli.js")])
        # A Python server runs through the isolated interpreter of its venv.
        python = base / "tools/py/venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text("", encoding="utf-8")
        command = self.runtime.launch_arguments(base, "py", PYTHON)
        self.assertEqual(command[:3], [str(python), "-I", self.runtime.RUNTIME])
        self.assertEqual(command[3:], ["console", "demo", "demo-cli"])
        module = {"command": "uvx", "args": ["--from", "demo==1.0.0", "python", "-m", "demo.main"]}
        self.assertEqual(self.runtime.launch_arguments(base, "py", module), [str(python), "-I", "-m", "demo.main"])

    def test_launch_arguments_refuse_a_missing_or_escaping_executable(self):
        generation, base = self.prepared()
        (base / "tools/js/node_modules/demo/cli.js").unlink()
        with self.assertRaisesRegex(ValueError, "invalid prepared executable"):
            self.runtime.launch_arguments(base, "js", NODE)
        (base / "tools/js/node_modules/demo/cli.js").write_text("", encoding="utf-8")
        outside = base / "tools/outside.js"
        outside.write_text("", encoding="utf-8")
        self.runtime.write(base / "tools/js/entrypoint.json", "tools/outside.js")
        with self.assertRaisesRegex(ValueError, "invalid prepared executable"):
            self.runtime.launch_arguments(base, "js", NODE)

    def test_server_config_gives_each_server_a_private_state_and_its_credentials(self):
        generation, base = self.prepared()
        state = self.root / "state"
        server = {**NODE, "env": {"WHERE": "{state}/data"}, "env_files": {"TOKEN": "token"},
                  "disabledTools": ["danger"]}
        (state / "js").mkdir(parents=True)
        secret = state / "js/token"
        secret.write_text("value\r\n", encoding="utf-8")
        secret.chmod(0o600)
        config = self.runtime.server_config(base, state, "js", server)
        self.assertEqual(config["env"], {"WHERE": f"{state}/js/data", "HOME": f"{state}/js", "TOKEN": "value"})
        self.assertEqual((config["cwd"], config["disabledTools"]), (f"{state}/js", ["danger"]))
        # A server's state directory that the runtime creates is private to its account.
        fresh = self.runtime.server_config(base, self.root / "fresh", "js", NODE)
        self.assertEqual(Path(fresh["cwd"]).stat().st_mode & 0o777, 0o700)

        # A probe has no credentials; a readable or linked credential file is refused.
        self.assertNotIn("TOKEN", self.runtime.server_config(base, state, "js", server, probe=True)["env"])
        secret.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "protected regular file"):
            self.runtime.server_config(base, state, "js", server)
        secret.unlink()
        secret.symlink_to(self.root / "elsewhere")
        with self.assertRaisesRegex(ValueError, "protected regular file"):
            self.runtime.server_config(base, state, "js", server)

    def test_check_accepts_only_a_matching_published_generation(self):
        generation, base = self.prepared()
        self.assertTrue(self.runtime.check(generation))
        self.assertFalse(self.runtime.check("0" * 64))

        (self.volume / "key").write_text("short\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "invalid MCPO bearer key"):
            self.runtime.check(generation)
        (self.volume / "key").write_text("d" * 64 + "\n", encoding="ascii")
        self.runtime.write(base / "definition.json", {"mcpServers": {"js": {**NODE, "args": ["-y", "demo@2.0.0"]}}})
        with self.assertRaisesRegex(ValueError, "invalid MCPO preparation"):
            self.runtime.check(generation)

    def test_token_reads_the_bearer_key(self):
        self.prepared()
        self.assertEqual(self.runtime.token(), "d" * 64)

    def test_locks_lists_the_npm_locks_of_the_matching_registry(self):
        self.prepared()
        other = {"mcpServers": {"js": {**NODE, "args": ["-y", "demo@3.0.0"]}}}
        self.prepared(other, "sha256:" + "e" * 64, registry="https://other.example/")
        with redirect_stdout(io.StringIO()) as shown:
            self.runtime.locks(REGISTRY)
        self.assertEqual(list(json.loads(shown.getvalue())), ["demo@1.0.0"])

    def archive(self, generation, definition=None):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for name, value in (("ready.json", {"generation": generation}),
                                ("definition.json", definition or {"mcpServers": {}})):
                data = json.dumps(value).encode()
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            escape = tarfile.TarInfo("../escape")
            escape.size = 0
            if definition == "escape":
                tar.addfile(escape)
        return buffer.getvalue()

    def stdin(self, content):
        stream = type("Stdin", (), {"buffer": io.BytesIO(content)})()
        return patch.object(self.runtime.sys, "stdin", stream)

    def test_extract_checks_the_generation(self):
        target = self.root / "target"
        target.mkdir()
        with self.stdin(self.archive("a" * 64)):
            self.runtime.extract(target, "a" * 64)
        self.assertTrue((target / "ready.json").is_file())
        with self.stdin(self.archive("b" * 64)), self.assertRaisesRegex(ValueError, "does not match"):
            self.runtime.extract(target, "a" * 64)

    def test_extract_refuses_a_path_outside_the_target(self):
        target = self.root / "target"
        target.mkdir()
        with self.stdin(self.archive("a" * 64, "escape")), self.assertRaises(tarfile.TarError):
            self.runtime.extract(target, "a" * 64)
        self.assertFalse((self.root / "escape").exists())

    def test_extract_refuses_links_outside_the_target(self):
        for filter_off in (False, True):
            context = patch.object(tarfile, "data_filter", None, create=True) if filter_off else nullcontext()
            for kind, linkname in ((tarfile.SYMTYPE, "/etc/passwd"), (tarfile.SYMTYPE, "../escape"),
                                   (tarfile.LNKTYPE, "../escape")):
                with context, self.subTest(filter_off=filter_off, kind=kind, linkname=linkname):
                    target = self.root / f"target-{filter_off}-{kind}-{linkname.replace('/', '-')}"
                    target.mkdir()
                    buffer = io.BytesIO()
                    with tarfile.open(fileobj=buffer, mode="w") as tar:
                        ready = json.dumps({"generation": "a" * 64}).encode()
                        entry = tarfile.TarInfo("ready.json")
                        entry.size = len(ready)
                        tar.addfile(entry, io.BytesIO(ready))
                        member = tarfile.TarInfo("link")
                        member.type, member.linkname = kind, linkname
                        tar.addfile(member)
                    with self.stdin(buffer.getvalue()), self.assertRaises(tarfile.TarError):
                        self.runtime.extract(target, "a" * 64)
                    self.assertFalse((target / "link").exists())
                    self.assertFalse((self.root / "escape").exists())

    # Python 3.11.2 has no data_filter; the fallback checks every member itself.
    def test_extract_without_the_tar_filter_checks_links_and_special_files(self):
        target = self.root / "target"
        target.mkdir()
        with patch.object(tarfile, "data_filter", None, create=True):
            with self.stdin(self.archive("a" * 64)):
                self.runtime.extract(target, "a" * 64)
            self.assertTrue((target / "ready.json").is_file())
            escape = self.root / "escape-target"
            escape.mkdir()
            with self.stdin(self.archive("a" * 64, "escape")), self.assertRaises(tarfile.TarError):
                self.runtime.extract(escape, "a" * 64)
            self.assertFalse((self.root / "escape").exists())

            links = io.BytesIO()
            with tarfile.open(fileobj=links, mode="w") as tar:
                ready = json.dumps({"generation": "a" * 64}).encode()
                entry = tarfile.TarInfo("ready.json")
                entry.size = len(ready)
                tar.addfile(entry, io.BytesIO(ready))
                symlink = tarfile.TarInfo("link")
                symlink.type, symlink.linkname = tarfile.SYMTYPE, "ready.json"
                tar.addfile(symlink)
                hardlink = tarfile.TarInfo("hard")
                hardlink.type, hardlink.linkname = tarfile.LNKTYPE, "ready.json"
                tar.addfile(hardlink)
            safe = self.root / "safe"
            safe.mkdir()
            with self.stdin(links.getvalue()):
                self.runtime.extract(safe, "a" * 64)
            self.assertTrue((safe / "link").is_symlink())
            self.assertEqual((safe / "link").read_text(encoding="utf-8"), (safe / "ready.json").read_text(encoding="utf-8"))
            self.assertEqual((safe / "hard").read_text(encoding="utf-8"), (safe / "ready.json").read_text(encoding="utf-8"))

            for kind in (tarfile.FIFOTYPE, tarfile.CHRTYPE, tarfile.BLKTYPE):
                with self.subTest(kind=kind):
                    special = self.root / f"special-{kind}"
                    special.mkdir()
                    buffer = io.BytesIO()
                    with tarfile.open(fileobj=buffer, mode="w") as tar:
                        member = tarfile.TarInfo("device")
                        member.type = kind
                        tar.addfile(member)
                    with self.stdin(buffer.getvalue()), self.assertRaises(tarfile.TarError):
                        self.runtime.extract(special, "a" * 64)
                    self.assertFalse((special / "device").exists())

    def test_publish_creates_the_key_state_and_generation_once(self):
        generation = "a" * 64
        with patch.object(self.runtime.os, "fchown"), patch.object(self.runtime.os, "chown"):
            with self.stdin(self.archive(generation)):
                self.runtime.publish(generation)
            key = (self.volume / "key").read_text(encoding="ascii")
            self.assertRegex(key, r"[0-9a-f]{64}\n")
            self.assertTrue((self.volume / "state").is_dir())
            self.assertTrue((self.volume / "prepared" / generation / "ready.json").is_file())
            self.assertEqual((self.volume / "key").stat().st_mode & 0o777, 0o600)
            # A second generation reuses the key and state.
            other = "b" * 64
            with self.stdin(self.archive(other)):
                self.runtime.publish(other)
            self.assertEqual((self.volume / "key").read_text(encoding="ascii"), key)
            self.assertEqual(sorted(path.name for path in (self.volume / "prepared").iterdir()), [generation, other])

    def test_a_mismatched_archive_publishes_nothing(self):
        with patch.object(self.runtime.os, "fchown"), patch.object(self.runtime.os, "chown"), \
                self.stdin(self.archive("b" * 64)), self.assertRaises(ValueError):
            self.runtime.publish("a" * 64)
        self.assertFalse((self.volume / "key").exists())
        self.assertEqual(list((self.volume / "prepared").iterdir()), [])

    def test_run_dispatches_checks_and_refuses_bad_input(self):
        generation, _ = self.prepared()
        for arguments, code in ((["check", generation], 0), (["check", "0" * 64], 3)):
            with self.subTest(arguments=arguments), patch.object(sys, "argv", ["runtime.py", *arguments]):
                self.assertEqual(self.runtime.run(), code)
        for arguments in (["check", "not-a-key"], ["serve"], ["unknown", generation]):
            with self.subTest(arguments=arguments), patch.object(sys, "argv", ["runtime.py", *arguments]), \
                    patch.dict(self.runtime.os.environ, {"LOAF_MCPO_GENERATION": ""}), \
                    self.assertRaises(ValueError):
                self.runtime.run()

    def test_run_locks_and_console_scripts(self):
        self.prepared()
        with patch.object(sys, "argv", ["runtime.py", "locks", REGISTRY]), redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(self.runtime.run(), 0)
        self.assertIn("demo@1.0.0", shown.getvalue())
        # A distribution without the requested console script is refused without needing pip installed.
        distribution = type("Distribution", (), {
            "entry_points": type("EntryPoints", (), {"select": staticmethod(lambda **_: iter(()))})(),
        })()
        with patch.object(self.runtime, "distribution", return_value=distribution), \
                patch.object(sys, "argv", ["runtime.py", "console", "demo", "no-such-script"]), \
                self.assertRaisesRegex(ValueError, "does not provide console script"):
            self.runtime.run()

    def test_report_failure_prints_the_tool_log(self):
        output = io.StringIO("installer said no\n")
        with redirect_stderr(io.StringIO()) as errors:
            self.runtime.report_failure("js", "Download", ValueError("boom"), output)
        self.assertIn("Download failed for js", errors.getvalue())
        self.assertIn("installer said no", errors.getvalue())
        self.assertIn("boom", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
