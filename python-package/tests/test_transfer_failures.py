"""BAK-1, RST-2, RST-6: export and import on full, read-only and failing disks, on a full Docker volume, with a Docker daemon
that goes away, on a removed medium, after a power loss, and with a rollback that fails too. Each test asserts which data remains.

Full and read-only disks are real tmpfs mounts of an unprivileged user and mount namespace (unshare -Urm); the tests skip
where the host does not allow one. The Docker tests use disposable volumes and images of their own namespace."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
import errno
import functools
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest import mock

from loaf import config, luntu, transfer
from tests.docker_support import DEFAULT_IMAGES, DOCKER_ENGINE, DOCKER_TESTS, local_image_precondition

NAME = "xft"
NAMESPACE = config.namespace(NAME)
EXPORT = "20260101-0000_local-ai-ferry"
NEXT_EXPORT = "20260101-0001_local-ai-ferry"
BIG = 1024 * 1024

# The scenario scripts run as root of their own user and mount namespace, with a tmpfs of the given size on the folder
# that they get first. They print one JSON line.
PRELUDE = """\
from contextlib import redirect_stderr, redirect_stdout
import hashlib, io, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from unittest import mock
from loaf import luntu, transfer

def digest(root):
    root = Path(root)
    if not root.exists():
        return None
    return {path.relative_to(root).as_posix(): "dir" if path.is_dir() and not path.is_symlink() else
            hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(root.rglob("*"))}

def read_only(path):
    subprocess.run(["mount", "--bind", str(path), str(path)], check=True)
    subprocess.run(["mount", "-o", "bind,remount,ro", str(path)], check=True)

def failure(call):
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \\
                mock.patch.object(luntu, "stored_settings", return_value=None):
            call()
    except Exception as exc:
        return {"error": type(exc).__name__, "errno": getattr(exc, "errno", None), "message": str(exc)}
    return {"error": None}

# Pull the medium: its path is an empty folder again, while `replugged` still shows what the medium holds.
def unplug(replugged):
    replugged.mkdir()
    subprocess.run(["mount", "--bind", str(mount), str(replugged)], check=True)
    subprocess.run(["umount", "-l", str(mount)], check=True)

mount = Path(sys.argv[1])
temp = Path(os.environ["TMPDIR"])
temp.mkdir(exist_ok=True)
"""
# An export of the project's config into mount/exports, then a second one that must fail. mode staging: TMPDIR is on the
# full disk; read-only: the disk becomes read-only before the second export.
EXPORT_SCRIPT = PRELUDE + """\
project, mode, name = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
exports = mount / "exports"

def export(folder):
    transfer.backup_bundle(project, exports / folder, lambda: None, namespace_name=name, launcherless=True,
                           types=("config",), config_dir=project / "config")

first = failure(lambda: export(%r))
before = digest(exports)
(project / "config/models/big.model").write_bytes(os.urandom(%d))
if mode == "read-only":
    read_only(mount)
second = failure(lambda: export(%r))
print(json.dumps({"first": first, "second": second, "before": before, "after": digest(exports),
                  "temp": sorted(os.listdir(temp))}))
""" % (EXPORT, BIG, NEXT_EXPORT)
# The medium is pulled while the second export writes its archive.
REMOVED_EXPORT_SCRIPT = PRELUDE + """\
project, name, replugged = Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
exports = mount / "exports"

def export(folder):
    transfer.backup_bundle(project, exports / folder, lambda: None, namespace_name=name, launcherless=True,
                           types=("config",), config_dir=project / "config")

first = failure(lambda: export(%r))
before = digest(exports)
original = transfer.HashingWriter.write

def write(writer, data):
    if not replugged.exists():
        unplug(replugged)
    return original(writer, data)

with mock.patch.object(transfer.HashingWriter, "write", write):
    second = failure(lambda: export(%r))
print(json.dumps({"first": first, "second": second, "before": before, "after": digest(replugged / "exports"),
                  "host": sorted(os.listdir(mount)), "temp": sorted(os.listdir(temp))}))
""" % (EXPORT, NEXT_EXPORT)
# The medium with the archive is pulled after the import opened the archive and before it reads the files.
REMOVED_IMPORT_SCRIPT = PRELUDE + """\
project, source, name, replugged = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], Path(sys.argv[5])
shutil.copyfile(source, mount / source.name)
before = digest(project)
archive = transfer.open_archive(mount / source.name, verify_launcher=False)
unplug(replugged)
result = failure(lambda: transfer.restore(project, archive, ("config",), namespace=name))
print(json.dumps({"result": result, "before": before, "after": digest(project), "temp": sorted(os.listdir(temp)),
                  "note": transfer.import_note(project, name).exists()}))
"""
# An import of an archive into a project. The project is copied onto the disk unless it stays where it is.
IMPORT_SCRIPT = PRELUDE + """\
template, archive, mode, options = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], json.loads(sys.argv[5])
project = template if mode == "staging" else mount / "project"
if project != template:
    shutil.copytree(template, project, symlinks=True)
if mode == "read-only":
    read_only(mount)
before = digest(project)
result = failure(lambda: transfer.restore(project, transfer.open_archive(archive, verify_launcher=False),
                                          tuple(options["types"]), namespace=options["namespace"],
                                          replace=options.get("replace", False)))
print(json.dumps({"result": result, "before": before, "after": digest(project), "temp": sorted(os.listdir(temp)),
                  "note": transfer.import_note(project, options["namespace"]).exists()}))
"""

_sandbox_problem = None


# Whether this host lets an unprivileged user mount a tmpfs in its own namespaces.
def sandbox_problem() -> str:
    global _sandbox_problem
    if _sandbox_problem is None:
        if shutil.which("unshare") is None:
            _sandbox_problem = "unshare is missing"
        else:
            with TemporaryDirectory(prefix="loaf-sandbox-") as folder:
                result = subprocess.run(["unshare", "-Urm", "mount", "-t", "tmpfs", "-o", "size=4k", "tmpfs", folder],
                                        capture_output=True, text=True, timeout=30)
            _sandbox_problem = result.stderr.strip() or f"exit status {result.returncode}" if result.returncode else ""
    return _sandbox_problem


def sandboxed(test):
    @functools.wraps(test)
    def run(self, *args, **kwargs):
        if problem := sandbox_problem():
            self.skipTest(f"needs a tmpfs in an unprivileged user and mount namespace (unshare -Urm): {problem}")
        return test(self, *args, **kwargs)

    return run


# Run a scenario script on a tmpfs of the given size at mount.
def run_sandboxed(mount: Path, size: str, script: str, *arguments: str, temp: Path) -> dict:
    mount.mkdir(exist_ok=True)
    environment = dict(os.environ, TMPDIR=str(temp), PYTHONPATH=os.pathsep.join(path for path in sys.path if path),
                       PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        ["unshare", "-Urm", "sh", "-c", 'mount -t tmpfs -o "size=$1" tmpfs "$2" && shift 2 && exec "$@"', "sh", size,
         str(mount), sys.executable, "-c", script, str(mount), *arguments],
        capture_output=True, text=True, env=environment, timeout=60)
    if result.returncode:
        raise AssertionError(f"The scenario failed with status {result.returncode}:\n{result.stderr[-3000:]}")
    return json.loads(result.stdout.splitlines()[-1])


def digest(root: Path) -> dict[str, str] | None:
    if not root.exists():
        return None
    return {path.relative_to(root).as_posix(): "dir" if path.is_dir() and not path.is_symlink() else
            hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(root.rglob("*"))}


def write_files(root: Path, files: dict[str, bytes]) -> None:
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(content)


def quietly():
    return redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())


# A project whose config holds the settings and two Modelfiles.
def config_project(root: Path, *, old: bool) -> Path:
    word = b"old" if old else b"new"
    write_files(root, {"config/luntu.ini": b"[ollama]\n# " + word + b"\n", "config/models/a.model": b"FROM " + word + b"\n",
                       "config/models/b.model": b"FROM " + word + b"\n" + (b"" if old else os.urandom(BIG))})
    return root


class Disk:
    """What a power loss would leave: a file's content counts only after fsync of the file, a new name only after fsync
    of its folder. A rename that puts unflushed content under its final name is a lost file."""

    def __init__(self) -> None:
        self.flushed: dict[int, tuple[int, int]] = {}
        self.names: dict[Path, Path] = {}
        self.lost: list[str] = []

    def fsync(self, descriptor: int) -> None:
        info = os.fstat(descriptor)
        self.flushed[info.st_ino] = (info.st_size, info.st_mtime_ns)
        folder = Path(os.readlink(f"/proc/self/fd/{descriptor}"))
        self.names = {name: parent for name, parent in self.names.items() if parent != folder}

    def moved(self, source: Path, target: Path) -> None:
        for path in sorted(source.rglob("*")) if source.is_dir() else (source,):
            info = path.lstat()
            if path.is_file() and not path.is_symlink() and self.flushed.get(info.st_ino) != (info.st_size, info.st_mtime_ns):
                self.lost.append(str(path.relative_to(source.parent)))
        self.names[target] = target.parent

    @contextmanager
    def watch(self):
        """Follow every flush and rename of the block."""
        rename, replace = Path.rename, Path.replace

        def moving(original):
            def move(source, target):
                self.moved(source, Path(target))
                return original(source, target)
            return move

        with mock.patch.object(os, "fsync", self.fsync), mock.patch.object(Path, "rename", moving(rename)), \
                mock.patch.object(Path, "replace", moving(replace)):
            yield self


class FailureCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="loaf-transfer-failures-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.temp = self.root / "tmp"
        self.temp.mkdir()


class ExportFailureTests(FailureCase):
    """A failed export leaves the earlier export folder byte for byte, no archive under the final name and no staging."""

    def setUp(self):
        super().setUp()
        self.project = config_project(self.root / "project", old=True)

    def export(self, folder: str) -> None:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                mock.patch.object(luntu, "stored_settings", return_value=None):
            transfer.backup_bundle(self.project, self.root / "exports" / folder, lambda: None, namespace_name=NAME,
                                   launcherless=True, types=("config",), config_dir=self.project / "config")

    def assert_previous_export_only(self, outcome: dict, code: int) -> None:
        self.assertIsNone(outcome["first"]["error"])
        self.assertEqual(outcome["second"]["errno"], code, outcome["second"])
        self.assertEqual(outcome["after"], outcome["before"])
        self.assertEqual({path.split("/")[0] for path in outcome["after"]}, {EXPORT})
        self.assertEqual(outcome["temp"], [])

    @sandboxed
    def test_a_full_destination_keeps_the_previous_export(self):
        outcome = run_sandboxed(self.root / "disk", "256k", EXPORT_SCRIPT, str(self.project), "destination", NAME,
                                temp=self.temp)
        self.assert_previous_export_only(outcome, errno.ENOSPC)

    @sandboxed
    def test_a_full_staging_disk_keeps_the_previous_export(self):
        disk = self.root / "disk"
        outcome = run_sandboxed(disk, "256k", EXPORT_SCRIPT, str(self.project), "staging", NAME, temp=disk / "tmp")
        self.assertIsNone(outcome["first"]["error"])
        self.assertEqual(outcome["second"]["errno"], errno.ENOSPC, outcome["second"])
        self.assertEqual(outcome["after"], outcome["before"])
        self.assertEqual({path.split("/")[0] for path in outcome["after"]}, {EXPORT})
        # The staging folder of the failed export is gone; only the folder that TMPDIR names is left.
        self.assertEqual(outcome["temp"], [])

    @sandboxed
    def test_a_read_only_destination_keeps_the_previous_export(self):
        outcome = run_sandboxed(self.root / "disk", "1m", EXPORT_SCRIPT, str(self.project), "read-only", NAME,
                                temp=self.temp)
        self.assert_previous_export_only(outcome, errno.EROFS)

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "needs a user whom file modes restrict")
    def test_a_destination_without_write_permission_keeps_the_previous_export(self):
        exports = self.root / "exports"
        self.export(EXPORT)
        before = digest(exports)
        exports.chmod(0o555)
        self.addCleanup(exports.chmod, 0o755)
        with self.assertRaises(PermissionError):
            self.export(NEXT_EXPORT)
        self.assertEqual(digest(exports), before)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_an_io_error_while_writing_the_archive_keeps_the_previous_export(self):
        exports = self.root / "exports"
        with mock.patch.dict(os.environ, TMPDIR=str(self.temp)):
            self.export(EXPORT)
            before = digest(exports)
            (self.project / "config/models/big.model").write_bytes(os.urandom(BIG))
            written = []
            original = transfer.HashingWriter.write

            # The disk fails after the first part of the archive reached it.
            def write(writer, data):
                if written:
                    raise OSError(errno.EIO, "Input/output error")
                written.append(len(data))
                return original(writer, data)

            with mock.patch.object(transfer.HashingWriter, "write", write), \
                    self.assertRaises(OSError) as raised:
                self.export(NEXT_EXPORT)
        self.assertEqual(raised.exception.errno, errno.EIO)
        self.assertEqual(digest(exports), before)
        self.assertEqual(list(self.temp.iterdir()), [])


    @sandboxed
    def test_a_medium_removed_during_an_export_keeps_the_previous_export(self):
        outcome = run_sandboxed(self.root / "disk", "4m", REMOVED_EXPORT_SCRIPT, str(self.project), NAME,
                                str(self.root / "replugged"), temp=self.temp)
        self.assertIsNone(outcome["first"]["error"])
        self.assertIsNotNone(outcome["second"]["error"], "an export to a removed medium is not a success")
        # The unfinished folder is hidden and has no export's name; the earlier export is whole.
        after = {path: value for path, value in outcome["after"].items() if not path.startswith(".loaf-backup-")}
        self.assertEqual(after, outcome["before"])
        # Nothing went to the host's disk under the path of the medium instead.
        self.assertEqual(outcome["host"], [])
        self.assertEqual(outcome["temp"], [])

    @unittest.skipUnless(sys.platform == "linux", "reads /proc")
    def test_a_power_loss_after_an_export_leaves_whole_files(self):
        disk = Disk()
        with mock.patch.dict(os.environ, TMPDIR=str(self.temp)), disk.watch():
            self.export(EXPORT)
        self.assertEqual(disk.lost, [])
        exports = self.root / "exports"
        self.assertNotIn(exports / EXPORT, disk.names, "the export's folder name was not flushed")


class ImportFailureTests(FailureCase):
    """A failed import of project files leaves no staging and no partial file; replaced files are whole files."""

    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory(prefix="loaf-transfer-failures-")
        cls.addClassCleanup(folder.cleanup)
        source = config_project(Path(folder.name) / "source", old=False)
        cls.new = digest(source / "config")
        cls.archive = Path(folder.name) / "export.tar.gz"
        out, err = quietly()
        with out, err, mock.patch.object(luntu, "stored_settings", return_value=None):
            transfer.backup(source, cls.archive, lambda: None, types=("config",), namespace=NAMESPACE,
                            namespace_name=NAME, config_dir=source / "config")

    def setUp(self):
        super().setUp()
        self.project = config_project(self.root / "project", old=True)
        self.old = digest(self.project / "config")

    def run_import(self, mode: str, size: str, *, temp: Path | None = None) -> dict:
        options = {"types": ["config"], "namespace": NAMESPACE}
        return run_sandboxed(self.root / "disk", size, IMPORT_SCRIPT, str(self.project), str(self.archive), mode,
                             json.dumps(options), temp=temp or self.temp)

    @sandboxed
    def test_a_full_staging_disk_changes_nothing(self):
        disk = self.root / "disk"
        outcome = self.run_import("staging", "256k", temp=disk / "tmp")
        self.assertEqual(outcome["result"]["errno"], errno.ENOSPC, outcome["result"])
        self.assertEqual(outcome["after"], outcome["before"])
        self.assertEqual(digest(self.project / "config"), self.old)
        self.assertEqual(outcome["temp"], [])
        self.assertFalse(outcome["note"])

    @sandboxed
    def test_a_full_project_disk_publishes_whole_files_in_order(self):
        # The settings and a.model fit, the large b.model does not: files before it are new, it and later ones old.
        outcome = self.run_import("project", "512k")
        self.assertEqual(outcome["result"]["errno"], errno.ENOSPC, outcome["result"])
        files = {path.removeprefix("config/"): value for path, value in outcome["after"].items()
                 if path.startswith("config/")}
        self.assertEqual(files, {**self.old, "luntu.ini": self.new["luntu.ini"], "models/a.model": self.new["models/a.model"]})
        self.assertFalse([path for path in outcome["after"] if transfer.STASH_PREFIX in path])
        self.assertEqual(outcome["temp"], [])
        self.assertFalse(outcome["note"])

    @sandboxed
    def test_a_read_only_project_changes_nothing(self):
        outcome = self.run_import("read-only", "1m")
        self.assertEqual(outcome["result"]["errno"], errno.EROFS, outcome["result"])
        self.assertEqual(outcome["after"], outcome["before"])
        self.assertEqual(outcome["temp"], [])

    @sandboxed
    def test_a_medium_removed_before_an_import_reads_it_changes_nothing(self):
        outcome = run_sandboxed(self.root / "disk", "4m", REMOVED_IMPORT_SCRIPT, str(self.project), str(self.archive),
                                NAMESPACE, str(self.root / "replugged"), temp=self.temp)
        self.assertEqual(outcome["result"]["errno"], errno.ENOENT, outcome["result"])
        self.assertEqual(outcome["after"], outcome["before"])
        self.assertEqual(outcome["temp"], [])
        self.assertFalse(outcome["note"])

    @unittest.skipUnless(sys.platform == "linux", "reads /proc")
    def test_a_power_loss_after_an_import_leaves_whole_files(self):
        disk = Disk()
        out, err = quietly()
        with out, err, mock.patch.dict(os.environ, TMPDIR=str(self.temp)), disk.watch():
            transfer.restore(self.project, transfer.open_archive(self.archive, verify_launcher=False), ("config",),
                             namespace=NAMESPACE)
        self.assertEqual(digest(self.project / "config"), self.new)
        self.assertEqual(disk.lost, [])
        self.assertEqual({name for name in disk.names if self.project in name.parents}, set())

    def test_an_io_error_while_staging_changes_nothing(self):
        original = transfer.HashingReader.__init__

        class FailingOutput:
            def write(self, data):
                raise OSError(errno.EIO, "Input/output error")

        def reader(self, stream, progress=None, output=None):
            original(self, stream, progress, FailingOutput() if output is not None else None)

        out, err = quietly()
        with out, err, mock.patch.dict(os.environ, TMPDIR=str(self.temp)), \
                mock.patch.object(transfer.HashingReader, "__init__", reader), self.assertRaises(OSError) as raised:
            transfer.restore(self.project, transfer.open_archive(self.archive, verify_launcher=False), ("config",),
                             namespace=NAMESPACE)
        self.assertEqual(raised.exception.errno, errno.EIO)
        self.assertEqual(digest(self.project / "config"), self.old)
        self.assertEqual(list(self.temp.iterdir()), [])


class FailedCleanupTests(unittest.TestCase):
    """The clean-up after a failed import reports the import's own failure and only what it did."""

    def clean_up(self, existing, **options):
        output = io.StringIO()
        removal = mock.Mock(returncode=1, stderr="Cannot connect to the Docker daemon\n")
        with redirect_stderr(output), redirect_stdout(output), mock.patch.object(transfer, "existing_volume", existing), \
                mock.patch.object(transfer.subprocess, "run", return_value=removal) as run, self.assertRaises(KeyError):
            with transfer.remove_volumes_on_failure(Path("."), ["t-new"], ["t-new", "t-old", "t-kept"], replaced=["t-old", "t-kept"],
                                                    **options):
                raise KeyError("the import's failure")
        return output.getvalue(), run

    def test_an_unreachable_daemon_still_reports_the_import_failure(self):
        output, run = self.clean_up(mock.Mock(side_effect=subprocess.CalledProcessError(1, ["docker", "volume", "ls"])))
        run.assert_called_once()
        self.assertIn("Could not remove t-new: Cannot connect to the Docker daemon. Remove it with 'docker volume rm t-new'",
                      output)

    def test_a_volume_that_was_not_put_back_is_not_called_back(self):
        output, _ = self.clean_up(mock.Mock(return_value=None), kept=["t-kept"])
        self.assertIn("t-old was put back as it was before the import.", output)
        self.assertNotIn("t-kept was put back", output)
        self.assertNotIn("t-new", output)


# --- Docker ---

# The Docker socket that the client uses.
def docker_socket() -> str | None:
    host = os.environ.get("DOCKER_HOST") or subprocess.run(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], capture_output=True, text=True,
        timeout=15).stdout.strip() or "unix:///var/run/docker.sock"
    return host.removeprefix("unix://") if host.startswith("unix://") else None


class DaemonCut:
    """A socket in front of the Docker daemon's own that passes everything on. Once armed, a connection that sends more
    than cut_after bytes ends every connection and the socket, as a daemon that went away. start() brings it back."""

    def __init__(self, path: Path, target: str, cut_after: int) -> None:
        self.path, self.target, self.cut_after = path, target, cut_after
        self.lock = threading.Lock()
        self.connections: set[socket.socket] = set()
        self.listener: socket.socket | None = None
        self.armed = False
        self.happened = threading.Event()

    def start(self) -> None:
        self.path.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(self.path))
        listener.listen(64)
        self.listener = listener
        threading.Thread(target=self.serve, args=(listener,), daemon=True).start()

    def serve(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            upstream = socket.socket(socket.AF_UNIX)
            try:
                upstream.connect(self.target)
            except OSError:
                client.close()
                upstream.close()
                continue
            pair = [client, upstream, 2]
            with self.lock:
                self.connections |= {client, upstream}
            threading.Thread(target=self.pump, args=(pair, client, upstream, True), daemon=True).start()
            threading.Thread(target=self.pump, args=(pair, upstream, client, False), daemon=True).start()

    def pump(self, pair: list, source: socket.socket, target: socket.socket, request: bool) -> None:
        sent = 0
        try:
            while data := source.recv(65536):
                sent += len(data) if request else 0
                if request and self.armed and sent > self.cut_after:
                    self.stop()
                    return
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        finally:
            with self.lock:
                pair[2] -= 1
                if pair[2] == 0:
                    for connection in pair[:2]:
                        self.connections.discard(connection)
                        connection.close()

    # End the listener and every connection.
    def stop(self) -> None:
        with self.lock:
            if self.armed:
                self.armed = False
                self.happened.set()
            if self.listener is not None:
                for action in (lambda: self.listener.shutdown(socket.SHUT_RDWR), self.listener.close):
                    try:
                        action()
                    except OSError:
                        pass
                self.listener = None
            self.path.unlink(missing_ok=True)
            for connection in self.connections:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


def docker(*arguments: str, input: bytes | None = None, check: bool = True) -> str:
    result = subprocess.run(["docker", *arguments], input=input, capture_output=True, timeout=120)
    if check and result.returncode:
        raise AssertionError(f"docker {' '.join(arguments[:3])} failed: {result.stderr.decode(errors='replace')[-2000:]}")
    return result.stdout.decode(errors="replace")


def tar_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


HOLDER_SERVICE = "xft-holder"
TMPFS = ("--driver", "local", "--opt", "type=tmpfs", "--opt", "device=tmpfs", "--opt", "o=size=512k")


@unittest.skipUnless(DOCKER_TESTS, "Set RUN_DOCKER_TESTS=1 to enable Docker tests.")
class DockerImportFailureTests(unittest.TestCase):
    """Replacing imports of real volumes that fail: what is back, what is gone and what the note keeps."""

    preconditions = (DOCKER_ENGINE, local_image_precondition(DEFAULT_IMAGES[0]))

    @classmethod
    def setUpClass(cls):
        cls.name = f"xft{os.getpid()}{secrets.token_hex(3)}"
        cls.namespace = config.namespace(cls.name)
        cls.helper, cls.image = transfer.image_names(cls.namespace)[:2]
        cls.research, cls.datasets = f"{cls.namespace}-models-research", f"{cls.namespace}-models-training"
        folder = TemporaryDirectory(prefix="xft-")
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        # The transfer helper of the namespace is the default deployment's, as on a host that built the images.
        docker("tag", DEFAULT_IMAGES[0], cls.helper)
        cls.addClassCleanup(docker, "image", "rm", cls.helper, check=False)
        cls.addClassCleanup(docker, "image", "rm", cls.image, check=False)
        cls.addClassCleanup(cls.remove_volumes)
        cls.old = {"sets/index.json": b"old", "old.txt": b"old data", "notes/a": os.urandom(16 * 1024)}

        # A real export of two volumes and a small image of the namespace. The large dataset passes the daemon cut.
        cls.fill(cls.research, {"hub/model.bin": os.urandom(64 * 1024), "README": b"new"})
        cls.fill(cls.datasets, {"sets/big.bin": os.urandom(2 * BIG), "sets/index.json": b"new"})
        docker("import", "-", cls.image, input=tar_bytes({"payload.bin": os.urandom(2 * BIG)}))
        cls.exported = {name: cls.volume_files(name) for name in (cls.research, cls.datasets)}
        cls.archive = cls.root / "export.tar.gz"
        project = cls.root / "source"
        project.mkdir()
        out, err = quietly()
        with out, err:
            transfer.backup(project, cls.archive, lambda: None, types=("images", "models-research", "models-training"),
                            namespace=cls.namespace, namespace_name=cls.name, images=(cls.image,))
        cls.remove_volumes()
        docker("image", "rm", cls.image)

    @classmethod
    def remove_volumes(cls):
        docker("rm", "--force", f"{cls.namespace}-holder", check=False)
        docker("volume", "rm", "--force", cls.research, cls.datasets, check=False)

    # Write files into a volume, creating it first.
    @classmethod
    def fill(cls, name: str, files: dict[str, bytes], *options: str) -> None:
        if options:
            docker("volume", "create", *options, name)
        docker("run", "--rm", "-i", "--pull", "never", "--network", "none", "--mount", f"type=volume,source={name},target=/v",
               "--entrypoint", "tar", cls.helper, "-xf", "-", "-C", "/v", input=tar_bytes(files))

    # Every folder and the SHA-256 of every file of a volume.
    @classmethod
    def volume_files(cls, name: str) -> dict[str, str]:
        output = docker("run", "--rm", "--pull", "never", "--network", "none",
                        "--mount", f"type=volume,source={name},target=/v,readonly", "--workdir", "/v", "--entrypoint", "sh",
                        cls.helper, "-c", "find . -mindepth 1 -type d | sed 's/^/dir  /'; find . -type f -exec sha256sum {} +")
        return {path.removeprefix("./"): value for value, _, path in (line.partition("  ") for line in output.splitlines())}

    @staticmethod
    def exists(name: str) -> bool:
        return name in docker("volume", "ls", "--quiet").split()

    def setUp(self):
        self.project = self.root / self.id().rsplit(".", 1)[-1]
        self.project.mkdir()
        self.addCleanup(self.remove_volumes)
        self.note = transfer.import_note(self.project, self.namespace)

    # The dataset volume holds the old data; a tmpfs volume of 512 KiB lives as long as a paused service holds it.
    def prepare(self, *, full: bool = False) -> dict[str, str]:
        if full:
            docker("volume", "create", *TMPFS, self.datasets)
            docker("run", "--detach", "--name", f"{self.namespace}-holder", "--network", "none",
                   "--label", f"com.docker.compose.service={HOLDER_SERVICE}",
                   "--mount", f"type=volume,source={self.datasets},target=/v", "--entrypoint", "sleep", DEFAULT_IMAGES[0],
                   "infinity")
        self.fill(self.datasets, self.old)
        return self.volume_files(self.datasets)

    def restore(self, types: tuple[str, ...], **environment: str):
        archive = transfer.open_archive(self.archive, verify_launcher=False)
        output = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(output), mock.patch.dict(os.environ, environment), \
                transfer.paused_services({HOLDER_SERVICE}):
            try:
                transfer.restore(self.project, archive, types, namespace=self.namespace, replace=True)
            except Exception as exc:
                return exc, output.getvalue()
        return None, output.getvalue()

    def recover(self, **environment: str) -> bool:
        with redirect_stderr(io.StringIO()), mock.patch.dict(os.environ, environment), \
                transfer.paused_services({HOLDER_SERVICE}):
            return transfer.recover_import(self.project, self.namespace)

    def stash(self, files: dict[str, str]) -> str:
        folders = {path.split("/")[0] for path in files if path.startswith(transfer.STASH_PREFIX)}
        self.assertEqual(len(folders), 1, files)
        return folders.pop()

    def test_a_full_volume_gets_its_data_back_and_new_volumes_go(self):
        old = self.prepare(full=True)
        problem, output = self.restore(("models-research", "models-training"))
        self.assertIsInstance(problem, subprocess.CalledProcessError, output)
        self.assertIn(f"Put {self.datasets} back", output)
        self.assertEqual(self.volume_files(self.datasets), old)
        self.assertFalse(self.exists(self.research))
        self.assertFalse(self.note.exists())

    @sandboxed
    def test_a_full_staging_disk_changes_no_volume(self):
        old = self.prepare()
        disk = self.root / f"{self.project.name}-disk"
        options = {"types": ["models-research", "models-training"], "namespace": self.namespace, "replace": True}
        outcome = run_sandboxed(disk, "256k", IMPORT_SCRIPT, str(self.project), str(self.archive), "staging",
                                json.dumps(options), temp=disk / "tmp")
        self.assertEqual(outcome["result"]["errno"], errno.ENOSPC, outcome["result"])
        self.assertEqual(outcome["temp"], [])
        self.assertFalse(outcome["note"])
        self.assertEqual(self.volume_files(self.datasets), old)
        self.assertFalse(self.exists(self.research))

    @unittest.skipIf(os.geteuid() == 0, "needs a user whom file modes restrict")
    def test_a_read_only_project_changes_no_volume(self):
        old = self.prepare()
        self.project.chmod(0o555)
        self.addCleanup(self.project.chmod, 0o755)
        problem, output = self.restore(("models-research", "models-training"))
        # The note cannot be written, so nothing is moved aside.
        self.assertIsInstance(problem, PermissionError, output)
        self.assertEqual(self.volume_files(self.datasets), old)
        self.assertFalse(self.exists(self.research))
        self.assertFalse(self.note.exists())

    def cut(self, cut_after: int = 512 * 1024) -> tuple[DaemonCut, str]:
        target = docker_socket()
        if target is None:
            self.skipTest("needs a Docker daemon on a unix socket")
        cut = DaemonCut(self.root / f"{self.project.name[-8:]}.sock", target, cut_after)
        cut.start()
        self.addCleanup(cut.stop)
        return cut, f"unix://{cut.path}"

    def test_a_daemon_gone_during_an_image_load_leaves_volumes_and_no_note(self):
        old = self.prepare()
        cut, host = self.cut()
        cut.armed = True
        problem, output = self.restore(("images", "models-training"), DOCKER_HOST=host)
        self.assertTrue(cut.happened.is_set())
        self.assertIsInstance(problem, subprocess.CalledProcessError, output)
        self.assertIn("image", problem.cmd)
        # Images load before any volume changes, and the note comes only with the volumes.
        self.assertFalse(self.note.exists())
        self.assertEqual(self.volume_files(self.datasets), old)
        self.assertFalse(docker("image", "ls", "--quiet", self.image).strip())

        # The daemon is back: there is nothing to recover, and the import runs again.
        cut.start()
        self.assertFalse(self.recover(DOCKER_HOST=host))
        problem, output = self.restore(("images", "models-training"), DOCKER_HOST=host)
        self.assertIsNone(problem, output)
        self.assertTrue(docker("image", "ls", "--quiet", self.image).strip())
        self.assertEqual(self.volume_files(self.datasets), self.exported[self.datasets])

    def test_a_daemon_gone_during_a_volume_import_is_recovered_later(self):
        old = self.prepare()
        cut, host = self.cut()
        cut.armed = True
        problem, output = self.restore(("models-research", "models-training"), DOCKER_HOST=host)
        self.assertTrue(cut.happened.is_set())
        # The failure of the import is reported, not that of its clean-up, and nothing claims the data is back.
        self.assertIsInstance(problem, subprocess.CalledProcessError, output)
        self.assertIn("-i", problem.cmd)
        self.assertIn(f"Could not put {self.datasets} back", output)
        self.assertIn(f"Could not remove {self.research}", output)
        self.assertNotIn(f"{self.datasets} was put back", output)
        # The note names the replaced and the created volume; the old data waits in the hidden folder.
        note = json.loads(self.note.read_text(encoding="utf-8"))
        self.assertEqual(note["created"], [self.research])
        files = self.volume_files(self.datasets)
        stash = self.stash(files)
        self.assertIn(stash, output)
        self.assertEqual({path.removeprefix(f"{stash}/"): value for path, value in files.items()
                          if path.startswith(f"{stash}/")}, old)
        self.assertEqual(self.volume_files(self.research), self.exported[self.research])

        # The daemon is back: the next import or start puts the old data back and removes the new volume.
        cut.start()
        self.assertTrue(self.recover(DOCKER_HOST=host))
        self.assertEqual(self.volume_files(self.datasets), old)
        self.assertFalse(self.exists(self.research))
        self.assertFalse(self.note.exists())

    # The research models go to a volume with data: only what it lacks is added, and a failure adds nothing.
    def test_models_are_added_to_a_filled_volume_or_not_at_all(self):
        self.prepare()
        self.fill(self.research, {"hub/mine/model.bin": b"mine", "README": b"kept"})
        mine = self.volume_files(self.research)
        cut, host = self.cut()
        cut.armed = True
        problem, output = self.restore(("models-research", "models-training"), DOCKER_HOST=host)
        self.assertIsInstance(problem, subprocess.CalledProcessError, output)
        self.assertEqual({path: value for path, value in self.volume_files(self.research).items()
                          if not path.startswith(transfer.STASH_PREFIX)}, mine)
        self.assertEqual(json.loads(self.note.read_text(encoding="utf-8"))["added"], [self.research])
        cut.start()
        self.assertTrue(self.recover(DOCKER_HOST=host))
        self.assertEqual(self.volume_files(self.research), mine)

        problem, output = self.restore(("models-research", "models-training"))
        self.assertIsNone(problem, output)
        exported = self.exported[self.research]
        self.assertEqual(self.volume_files(self.research), {**mine, "hub/model.bin": exported["hub/model.bin"]})
        self.assertEqual(self.volume_files(self.datasets), self.exported[self.datasets])
        self.assertFalse(self.note.exists())

    # An interruption after the mark: the next start finishes the import instead of undoing it.
    def test_an_import_that_was_interrupted_while_adding_is_finished(self):
        self.fill(self.research, {"README": b"kept"})
        with mock.patch.object(transfer, "place_added", side_effect=OSError("power")):
            problem, output = self.restore(("models-research",))
        self.assertIsNone(problem, output)
        self.assertTrue(self.note.exists())
        self.assertTrue(self.recover())
        files = self.volume_files(self.research)
        self.assertEqual(files["hub/model.bin"], self.exported[self.research]["hub/model.bin"])
        self.assertNotEqual(files["README"], self.exported[self.research]["README"])
        self.assertFalse(self.note.exists() or [path for path in files if path.startswith(transfer.STASH_PREFIX)])

    # Downloaded and own datasets share a volume; an import of one never touches the other.
    def test_the_parts_of_a_shared_volume_go_their_own_ways(self):
        volume = f"{self.namespace}-research-datasets"
        self.addCleanup(docker, "volume", "rm", "--force", volume, check=False)
        source, archive = {"hub/new/a": b"a", "hub/both/b": b"theirs", "accounts/al/d1/data": b"d"}, self.project / "sets.tar.gz"
        self.fill(volume, source)
        exported = self.volume_files(volume)
        out, err = quietly()
        with out, err:
            transfer.backup(self.project, archive, lambda: None, types=("datasets-hub", "datasets-own"),
                            namespace=self.namespace, namespace_name=self.name)
        docker("volume", "rm", volume)
        self.fill(volume, {"hub/both/b": b"mine", "accounts/bo/d2/data": b"old", "other": b"o"})
        before = self.volume_files(volume)

        def run(types, replace):
            out, err = quietly()
            with out, err:
                transfer.restore(self.project, transfer.open_archive(archive, verify_launcher=False), types,
                                 namespace=self.namespace, replace=replace)

        with self.assertRaisesRegex(transfer.TransferError, "already holds data in accounts"):
            run(("datasets-hub", "datasets-own"), False)
        self.assertEqual(self.volume_files(volume), before)
        run(("datasets-hub",), False)
        added = {path: value for path, value in exported.items() if path.startswith("hub/new")}
        self.assertEqual(self.volume_files(volume), {**before, **added})
        run(("datasets-own",), True)
        after = self.volume_files(volume)
        self.assertIn("accounts/al/d1/data", after)
        self.assertNotIn("accounts/bo/d2/data", after)
        self.assertEqual((after["hub/both/b"], after["other"]), (before["hub/both/b"], before["other"]))

    def test_a_failed_rollback_keeps_the_note_for_the_next_recovery(self):
        old = self.prepare(full=True)
        rollback = transfer.rollback_volume

        # The helper image is gone while the rollback runs, so its container cannot start.
        def without_helper(*args, **kwargs):
            docker("image", "rm", self.helper)
            try:
                return rollback(*args, **kwargs)
            finally:
                docker("tag", DEFAULT_IMAGES[0], self.helper)

        with mock.patch.object(transfer, "rollback_volume", side_effect=without_helper) as failing:
            problem, output = self.restore(("models-research", "models-training"))
        failing.assert_called_once()
        self.assertIsInstance(problem, subprocess.CalledProcessError, output)
        files = self.volume_files(self.datasets)
        stash = self.stash(files)
        self.assertIn(f"Could not put {self.datasets} back", output)
        self.assertIn(f"remain in {self.datasets} as {stash}", output)
        self.assertEqual({path.removeprefix(f"{stash}/"): value for path, value in files.items()
                          if path.startswith(f"{stash}/")}, old)
        self.assertNotIn(f"{self.datasets} was put back", output)
        self.assertTrue(self.note.exists())
        # The volume this import created is gone already.
        self.assertIn(f"Removed {self.research}.", output)
        self.assertFalse(self.exists(self.research))

        self.assertTrue(self.recover())
        self.assertEqual(self.volume_files(self.datasets), old)
        self.assertFalse(self.note.exists())


if __name__ == "__main__":
    unittest.main()
