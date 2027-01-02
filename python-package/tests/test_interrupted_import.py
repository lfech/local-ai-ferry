"""RST-6: a replacing import that a signal, a kill or a power failure ends puts the old data back, also on the next attempt.
The imports run in real processes. A stand-in for Docker runs the real volume scripts on folders."""

from contextlib import redirect_stderr
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from loaf import interrupts, transfer
from loaf.testgroups import optional

# Volumes are folders of FAKE_DOCKER. A helper that reads an archive leaves the mark "wrote" and waits for "go".
DOCKER = """\
import os, pathlib, subprocess, sys, time
root, arguments = pathlib.Path(os.environ["FAKE_DOCKER"]), sys.argv[1:]
if arguments[:2] == ["volume", "ls"]:
    print("\\n".join(path.name for path in (root / "volumes").iterdir()))
elif arguments[:2] == ["volume", "inspect"]:
    print('[{"Name": "%s"}]' % arguments[2])
elif arguments[:2] == ["volume", "rm"]:
    (root / "volumes" / arguments[2]).rmdir()
elif arguments[0] == "run":
    places, start = {}, arguments.index("--entrypoint")
    for index, word in enumerate(arguments):
        if word == "--mount":
            mount = dict(part.partition("=")[::2] for part in arguments[index + 1].split(","))
            places[mount["target"]] = str(root / "volumes" / mount["source"])
        elif word == "--env":
            name, _, value = arguments[index + 1].partition("=")
            os.environ[name] = value
    command = [arguments[start + 1], *arguments[start + 3:]]
    for target, place in places.items():
        command = [word.replace(target, place) for word in command]
    command = [word.replace("-C /transfer", "-C " + str(root / "volumes")) for word in command]
    with (root / "helpers").open("a") as log:
        log.write(" ".join(command[-3:]) + "\\n")
    status = subprocess.run(command).returncode
    if "-i" in arguments:
        (root / "wrote").touch()
        while not (root / "go").exists():
            time.sleep(0.02)
    sys.exit(status)
"""
# The import of one volume, without the checks of a complete archive.
IMPORT = """\
import shutil, sys
from pathlib import Path
from unittest import mock
from loaf import interrupts, luntu, transfer
project, content = Path(sys.argv[1]), sys.argv[2]
archive = mock.Mock(items={"chats": {"members": []}}, skip_terminal_server=False, skip_mcpo=False, skip_web_search=False,
                    location="export")
targets = transfer.ImportTargets("t-chats", "t-terminals", None, {}, [], "t-tools", False, False, False, [], ["t-chats"])
def unpack(_, staging, *__, **___):
    shutil.copyfile(content, staging / "chats.tar")
    return {}, ""
def restore_command(**_):
    return ["docker", "run", "-i", "--mount", "type=volume,source=t-chats,target=/transfer/webui", "--entrypoint", "/bin/sh",
            "image", "-c", transfer.RESTORE_VOLUMES, "x", "/transfer/webui"]
with (mock.patch.multiple(transfer, requested_types=mock.Mock(return_value=("chats",)), unpack=unpack,
                          import_targets=mock.Mock(return_value=targets), check_mcpo_members=mock.Mock(return_value=set()),
                          volume_command=restore_command),
      mock.patch.object(luntu, "has_store", return_value=False)):
    def restore(*_):
        transfer.restore(project, archive, ("chats",), namespace="t", replace=True)
    if sys.argv[3:]:
        # The command guard of Luntu, as its container runs it, with this import as its command.
        from aiohttp import web
        from loaf import commands, guard, store
        database = store.Store(project / "loaf.db")
        server = guard.Guard(commands.Runtime(["--project-dir", str(project), "--namespace=t"], database, mock.Mock()))
        entry = database.add_command("admin", "services.stop", {}, "Restore", [], "failed")
        server._queue.put(entry["id"])
        with mock.patch.object(commands, "run", restore), mock.patch.object(server.runtime, "view", mock.Mock()):
            web.run_app(guard.make_app(server), host="127.0.0.1", port=0, print=None)
        print(database.command(entry["id"])["result"])
        sys.exit()
    try:
        with interrupts.handled():
            restore()
    except KeyboardInterrupt as exc:
        sys.exit(128 + exc.number)
    except transfer.TransferError as exc:
        sys.exit(f"Error: {exc}")
"""


# A run under nohup or in a background job of a shell passes ignored SIGHUP and SIGINT on, which loaf respects on purpose;
# the imports of these tests must see the signals as a terminal sends them.
def default_signals() -> None:
    for number in (signal.SIGHUP, signal.SIGINT):
        signal.signal(number, signal.SIG_DFL)


class VolumeCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-interrupted-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project, self.volume = self.root / "project", self.root / "volumes/t-chats"
        self.project.mkdir()
        (self.volume / "uploads").mkdir(parents=True)
        (self.volume / "webui.db").write_text("old")
        (self.volume / "uploads/a").write_text("old a")
        self.old = self.content()

    def content(self) -> dict[str, str]:
        return {path.relative_to(self.volume).as_posix(): path.read_text() for path in sorted(self.volume.rglob("*")) if path.is_file()}


class VolumeScriptTests(VolumeCase):
    """Every state that an interruption can leave, produced by the same moves that the scripts make."""

    def run_script(self, script: str, *arguments: str) -> int:
        return subprocess.run(["/bin/sh", "-c", script.replace("/volume", str(self.volume)), "x", *arguments],
                              capture_output=True).returncode

    def test_a_finished_import_keeps_its_new_volumes_when_only_the_note_was_left(self):
        for complete in (True, False):
            with self.subTest(complete=complete), \
                    transfer.noted_import(self.project, "t", ".loaf-restore-x", [], ["t-new"], ["t-chats"]) as note:
                note["keep"] = True
                if complete:
                    transfer._write_note(transfer.import_note(self.project, "t"), {**note["note"], "complete": True})
            with mock.patch.multiple(transfer, existing_volume=mock.Mock(return_value={}), require_helper_image=mock.Mock(),
                                     _wait_for_helpers=mock.Mock(), require_inactive_volume=mock.Mock(),
                                     _stashes=mock.Mock(return_value=[]), place_added=mock.DEFAULT, drop_added=mock.DEFAULT) as docker, \
                    mock.patch.object(transfer.subprocess, "run") as run, redirect_stderr(io.StringIO()):
                self.assertTrue(transfer.recover_import(self.project, "t"))
            self.assertEqual((docker["place_added"].called, docker["drop_added"].called, run.called),
                             (complete, not complete, not complete))
            self.assertFalse(transfer.import_note(self.project, "t").exists())

    def test_an_interrupted_move_loses_nothing(self):
        # Half of the old data is moved, or half of it is back: what lies beside the folder is old data in both cases.
        part = self.volume / ".loaf-restore-x.part"
        part.mkdir()
        (self.volume / "webui.db").rename(part / "webui.db")
        self.assertEqual(self.run_script(transfer.ROLLBACK_VOLUME, ".loaf-restore-x", "all"), 0)
        self.assertEqual(self.content(), self.old)
        self.assertFalse(part.exists())

    def test_a_half_moved_folder_with_a_mounted_subpath_loses_nothing(self):
        part = self.volume / ".loaf-restore-x.part"
        (part / "uploads").mkdir(parents=True)
        (self.volume / "uploads/b").write_text("old b")
        (self.volume / "uploads/a").rename(part / "uploads/a")
        self.assertEqual(self.run_script(transfer.ROLLBACK_VOLUME, ".loaf-restore-x", "all", "uploads"), 0)
        self.assertEqual(self.content(), self.old | {"uploads/b": "old b"})

    def test_a_completed_restore_is_never_rolled_back(self):
        self.assertEqual(self.run_script(transfer.STASH_VOLUME, ".loaf-restore-x", "all"), 0)
        (self.volume / "webui.db").write_text("new")
        self.assertEqual(self.run_script(transfer.COMMIT_VOLUME, ".loaf-restore-x"), 0)
        self.assertNotEqual(self.run_script(transfer.ROLLBACK_VOLUME, ".loaf-restore-x", "all"), 0)
        self.assertEqual((self.volume / "webui.db").read_text(), "new")
        for _ in range(2):
            self.assertEqual(self.run_script(transfer.DROP_VOLUME, ".loaf-restore-x"), 0)
            self.assertEqual(self.content(), {"webui.db": "new"})

    def test_a_rollback_can_run_twice(self):
        self.assertEqual(self.run_script(transfer.STASH_VOLUME, ".loaf-restore-x", "all"), 0)
        (self.volume / "webui.db").write_text("new")
        for _ in range(2):
            self.assertEqual(self.run_script(transfer.ROLLBACK_VOLUME, ".loaf-restore-x", "all"), 0)
            self.assertEqual(self.content(), self.old)


@unittest.skipUnless(hasattr(signal, "SIGHUP"), "needs POSIX signals")
class InterruptedImportTests(VolumeCase):
    def setUp(self):
        super().setUp()
        tools = self.root / "bin"
        tools.mkdir()
        (tools / "docker").write_text(f"#!{sys.executable}\n{DOCKER}")
        (tools / "docker").chmod(0o755)
        self.environment = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "FAKE_DOCKER": str(self.root),
                            "PYTHONPATH": os.pathsep.join(filter(None, sys.path))}
        new = self.root / "new/webui"
        new.mkdir(parents=True)
        (new / "webui.db").write_text("new")
        # The archive names the folder of the volume, as the helper mounts it.
        subprocess.run(["tar", "-cf", self.root / "chats.tar", "-C", self.root / "new", "--transform", "s,^webui,t-chats,",
                        "webui"], check=True)
        self.note = transfer.import_note(self.project, "t")

    def start(self, *mode: str) -> subprocess.Popen:
        for name in ("wrote", "go"):
            (self.root / name).unlink(missing_ok=True)
        process = subprocess.Popen([sys.executable, "-c", IMPORT, str(self.project), str(self.root / "chats.tar"), *mode],
                                   env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   start_new_session=True, preexec_fn=default_signals)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def wait_for(self, name: str, process: subprocess.Popen) -> None:
        deadline = time.monotonic() + 30
        while not (self.root / name).exists():
            self.assertIsNone(process.poll(), "the import ended early")
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)

    def finish(self, process: subprocess.Popen) -> tuple[int, str]:
        (self.root / "go").touch()
        output, _ = process.communicate(timeout=60)
        return process.returncode, output

    def hidden(self) -> list[str]:
        return [path.name for path in self.volume.iterdir() if path.name.startswith(transfer.STASH_PREFIX)]

    @optional("extended")
    def test_a_signal_after_the_new_data_was_written_puts_the_old_data_back(self):
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(signal=number.name):
                process = self.start()
                self.wait_for("wrote", process)
                self.assertEqual((self.volume / "webui.db").read_text(), "new")
                # A closing terminal signals the whole group, and more than once.
                os.killpg(process.pid, number)
                os.killpg(process.pid, number)
                code, output = self.finish(process)
                self.assertEqual(code, 128 + number, output)
                self.assertIn("Put the replaced volumes back", output)
                self.assertEqual((self.content(), self.hidden(), self.note.exists()), (self.old, [], False))

        code, output = self.finish(self.start())
        self.assertEqual((code, self.content(), self.hidden()), (0, {"webui.db": "new"}, []), output)

    @optional("extended")
    def test_a_closed_terminal_puts_the_old_data_back(self):
        terminal, inner = os.openpty()
        process = subprocess.Popen([sys.executable, "-c", IMPORT, str(self.project), str(self.root / "chats.tar")],
                                   env=self.environment, stdin=inner, stdout=inner, stderr=inner, start_new_session=True,
                                   preexec_fn=default_signals)
        os.close(inner)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.wait_for("wrote", process)
        os.close(terminal)
        process.send_signal(signal.SIGHUP)
        (self.root / "go").touch()
        self.assertEqual(process.wait(timeout=60), 128 + signal.SIGHUP)
        self.assertEqual((self.content(), self.hidden(), self.note.exists()), (self.old, [], False))

    @unittest.skipUnless(importlib.util.find_spec("aiohttp"), "needs aiohttp")
    @optional("extended")
    def test_the_stop_of_the_guard_puts_the_old_data_back(self):
        process = self.start("guard")
        self.wait_for("wrote", process)
        process.terminate()
        time.sleep(0.3)
        code, output = self.finish(process)
        self.assertEqual(code, 0, output)
        self.assertIn("Luntu was stopped. What the command had replaced is back.", output)
        self.assertEqual((self.content(), self.hidden(), self.note.exists()), (self.old, [], False))

    @optional("extended")
    def test_a_kill_leaves_the_old_data_for_the_next_attempt(self):
        process = self.start()
        self.wait_for("wrote", process)
        process.kill()
        self.finish(process)
        self.assertEqual((self.content()["webui.db"], len(self.hidden()), self.note.exists()), ("new", 1, True))

        # The retry first restores the old data, so its own failure still leaves that and not a mixture.
        process = self.start()
        self.wait_for("wrote", process)
        process.terminate()
        code, output = self.finish(process)
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertIn("The data is back as it was before the interrupted import.", output)
        self.assertEqual((self.content(), self.hidden(), self.note.exists()), (self.old, [], False))

    def test_a_leftover_without_a_note_is_refused_and_stays(self):
        stash = self.volume / ".loaf-restore-0123456789ab"
        stash.mkdir()
        (stash / "webui.db").write_text("older")
        before = self.content()
        code, output = self.finish(self.start())
        self.assertEqual(code, 1)
        self.assertIn(stash.name, output)
        self.assertIn("docker run --rm -it -v t-chats:/volume", output)
        self.assertEqual(self.content(), before)


class RecoveryTests(unittest.TestCase):
    """The decision between back and forward, and what happens when neither works."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.note = transfer.import_note(self.project, "t")
        self.assertEqual(self.note, self.project / "data/state/.loaf-import-t.json")
        self.note.parent.mkdir(parents=True)
        self.note.write_text(json.dumps({"stash": "s", "volumes": [["t-a", []], ["t-b", ["x"]]], "created": ["t-c"]}))
        self.calls = {}
        for name, value in (("existing_volume", {"Name": "v"}), ("require_helper_image", None), ("_wait_for_helpers", None),
                            ("require_inactive_volume", None), ("_stashes", []), ("rollback_volume", None), ("drop_volume", None)):
            patcher = mock.patch.object(transfer, name, return_value=value)
            self.calls[name] = patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("subprocess.run")
        self.run_docker = patcher.start()
        self.addCleanup(patcher.stop)

    def recover(self) -> bool:
        with redirect_stderr(io.StringIO()):
            return transfer.recover_import(self.project, "t")

    def test_an_incomplete_import_goes_back_and_its_new_volumes_go(self):
        self.assertTrue(self.recover())
        self.assertEqual([call.args[2:] for call in self.calls["rollback_volume"].call_args_list],
                         [("t-a", "s", ()), ("t-b", "s", ("x",))])
        self.assertEqual(self.run_docker.call_args.args[0], ["docker", "volume", "rm", "t-c"])
        self.assertFalse(self.note.exists())
        self.assertFalse(self.recover())

    def test_one_completed_volume_completes_all(self):
        self.calls["_stashes"].side_effect = [["s"], ["s.done"]]
        self.assertTrue(self.recover())
        self.calls["rollback_volume"].assert_not_called()
        self.assertEqual(self.calls["drop_volume"].call_count, 2)
        self.run_docker.assert_not_called()

    def test_a_failure_keeps_the_note_and_names_the_folder(self):
        for name, error in (("require_inactive_volume", transfer.TransferError("in use")),
                            ("rollback_volume", subprocess.CalledProcessError(1, "docker", stderr=b"no space"))):
            with self.subTest(name), mock.patch.object(self.calls[name], "side_effect", error), \
                    self.assertRaisesRegex(transfer.TransferError, r"(in use|no space).*hidden folders \(s\)"):
                self.recover()
            self.assertTrue(self.note.exists())
        self.note.write_text("{")
        with self.assertRaisesRegex(transfer.TransferError, "cannot be read"):
            self.recover()


class InterruptTests(unittest.TestCase):
    def tearDown(self):
        interrupts.resume()

    def test_a_signal_waits_while_data_moves(self):
        before = signal.getsignal(signal.SIGTERM)  # loaf test installs its own handler
        with interrupts.handled():
            with interrupts.held():
                os.kill(os.getpid(), signal.SIGTERM)
                self.assertTrue(interrupts.requested())
            with self.assertRaises(interrupts.Interrupted):
                interrupts.check()
            interrupts.resume()
            with self.assertRaises(interrupts.Interrupted) as raised:
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(1)
            self.assertEqual(raised.exception.number, signal.SIGTERM)
        self.assertFalse(interrupts.requested())
        self.assertIs(signal.getsignal(signal.SIGTERM), before)


if __name__ == "__main__":
    unittest.main()
