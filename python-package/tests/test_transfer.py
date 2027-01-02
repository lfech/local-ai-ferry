"""Exercise the typed archive workflow with a real checkout and simulated Docker."""

from contextlib import closing, nullcontext, redirect_stderr, redirect_stdout
from datetime import datetime
import errno
import gc
import grp
import gzip
from hashlib import sha256
import io
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import threading
from time import sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from loaf import assets, cli, config, docs, exportcrypt, insight, luntu, resources, setup, training, transfer
from loaf.progress import Progress, StageProgress, wait_status
from loaf.testgroups import optional
from tests import DATA, ROOT, StockDefaultsTestCase, git_fixture_environment
from tests.test_exportcrypt import cheap


# Build a tar archive in memory; a None value adds a directory entry.
def tar_payload(name, content, **files):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as archive:
        for filename, data in {name: content, **files}.items():
            member = tarfile.TarInfo(filename)
            if data is None:
                member.type = tarfile.DIRTYPE
                archive.addfile(member)
            else:
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
    return payload.getvalue()


# Fake the output of `docker image save` for the given image tags.
def image_payload(tags):
    manifest = json.dumps([{"RepoTags": tags, "Config": "platform.json"}]).encode()
    return tar_payload("manifest.json", manifest, **{"platform.json": json.dumps(
        {"os": "linux", "architecture": "amd64", "rootfs": {"diff_ids": ["sha256:" + "0" * 64]}}).encode()})


# Read every member of a gzip archive into a name-to-bytes mapping.
def read_members(path):
    with tarfile.open(path, "r:gz") as archive:
        return {member.name: archive.extractfile(member).read() for member in archive}


# Write a gzip-compressed tar from (name, bytes) pairs in order.
def write_archive(path, members):
    """Write a gzip-compressed tar from (name, bytes) pairs in order."""
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members:
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))


# Shared terminal credential and account folder fixtures for the archive tests.
KEY = b"fixture-value-0123456789\n"
OWNER = "a" * 64
ACCOUNT = transfer.workspace_prefix("") + OWNER


# End-to-end backup and restore against a real Git checkout and fake Docker (BAK-1, BAK-2, BAK-3, BAK-4, BAK-5, BAK-6, BAK-7, RST-1, RST-3, RST-4, RST-5, RST-6, RST-7).
@unittest.skipUnless(shutil.which("git"), "Git is required for checkout backup.")
# The export passwords of a deployment, the present one first.
def saved_passwords(*values):
    names = ("export-password", *(f"export-password-2026120{number}" for number in range(1, 9)))
    return [{"name": name, "value": value, "created": "2026-12-01T00:00:00Z"} for name, value in zip(names, values) if value]


class TransferTests(StockDefaultsTestCase):
    # Build a source project and a backup destination in a temporary folder.
    def setUp(self):
        environment = patch.dict(os.environ, git_fixture_environment(), clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        # Setup in a backup folder never changes the host; tests that check these parts patch them again.
        for name in ("prepare_docker", "install_toolkit", "install_test_packages", "create_test_repository"):
            host = patch.object(setup, name)
            host.start()
            self.addCleanup(host.stop)

        # A temporary source checkout and the separate destination for restores.
        temporary = TemporaryDirectory(prefix="loaf transfer ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "source project"
        self.project.mkdir()
        self.destination = self.root / "destination project"
        (self.project / "compose.yml").write_text("services: {}\n", encoding="utf-8")
        (self.project / "docs").mkdir()
        (self.project / "docs/guide.md").write_bytes(b"Source documentation\n")
        (self.project / "docs/guide-link.md").symlink_to("guide.md")
        shutil.copyfile(ROOT / ".gitignore", self.project / ".gitignore")
        self.git("init", "--quiet")
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@localhost", "commit", "-qm", "Initial commit")

        # Leave tracked and untracked changes behind so backup reads the working tree.
        (self.project / "compose.yml").write_text("name: edited\nservices: {}\n", encoding="utf-8")
        (self.project / ".env").write_text("PRIVATE=value\n", encoding="utf-8")
        (self.project / "config").mkdir()
        self.settings = self.project / "config/luntu.ini"
        self.cli_settings = self.project / "config/cli.ini"
        self.settings.write_text("[openwebui]\nport = 8818\n", encoding="utf-8")
        self.stored_settings = None
        self.has_store = False
        source_project = self.project.resolve()

        def stored(project, namespace):
            return self.stored_settings if Path(project).resolve() == source_project else None

        stored_patch = patch.object(luntu, "stored_settings", side_effect=stored)
        stored_patch.start()
        self.addCleanup(stored_patch.stop)
        accounts_patch = patch.object(luntu, "open_store", return_value=SimpleNamespace(accounts=lambda: []))
        accounts_patch.start()
        self.addCleanup(accounts_patch.stop)
        store_patch = patch.object(luntu, "has_store",
                                   side_effect=lambda project, namespace: self.has_store)
        store_patch.start()
        self.addCleanup(store_patch.stop)
        self.addCleanup(luntu.clear_settings_cache)
        (self.project / "config/models").mkdir()
        (self.project / "config/models/blue.model").write_text("FROM model\n", encoding="utf-8")
        # A leftover secret file of an earlier release stays out of every export.
        self.key = self.project / "config/secrets/terminal-server.secret"
        self.key.parent.mkdir()
        self.key.write_bytes(KEY)

        # Fake package metadata, wheel cache and installer folders that backup archives.
        package = self.project / setup.PYTHON_PACKAGE_DIR
        package.mkdir()
        (package / "pyproject.toml").write_bytes(b"# Exact Python package fixture\n")
        self.cache = setup.data_path(self.project, setup.INSTALL_CACHE)
        self.wheels = setup.data_path(self.project, setup.PYTHON_WHEEL_DIR)
        self.wheels.mkdir(parents=True)
        (self.wheels / "setuptools-example.whl").write_bytes(b"cached build wheel")
        self.launcher_wheel = self.wheels / "local_ai_ferry-example.whl"
        self.fail_wheel_export = False
        (self.project / ".venv").mkdir()
        (self.project / ".venv/pyvenv.cfg").write_text("fixture virtualenv", encoding="utf-8")
        self.toolkit = setup.data_path(self.project, setup.TOOLKIT_DIR) / "nvidia-container-toolkit_fixture.deb"
        self.toolkit.parent.mkdir(parents=True)
        self.toolkit.write_bytes(b"fixture deb")
        self.docker_cache = setup.data_path(self.project, setup.DOCKER_DEB_DIR) / "trixie-amd64"
        self.docker_cache.mkdir(parents=True)
        (self.docker_cache / "Packages").write_bytes(b"fixture package index")
        (self.docker_cache / "docker.io_fixture.deb").write_bytes(b"fixture Docker installer")
        (self.cache / "scratch.txt").touch()
        self.backup_dir = self.root / "transfer disk"
        self.executable = self.project / setup.RELEASE_DIR / "loaf"
        self.executable.parent.mkdir(parents=True, exist_ok=True)
        self.executable.write_bytes(transfer.EXECUTABLE_HEADER + b"\n__LOAF_PAYLOAD__\n\x1f\x8bfixture")
        executable_patch = patch.dict(os.environ, LOAF_RELEASE_EXECUTABLE=str(self.executable))
        executable_patch.start()
        self.addCleanup(executable_patch.stop)
        clock_patch = patch("loaf.transfer.datetime")
        self.clock = clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.clock.now.return_value = datetime(2026, 11, 20, 15, 0)
        self.bundle = self.backup_dir / f"20261120-1500_{transfer.BUNDLE_NAME}"
        self.archive = self.bundle / f"{self.bundle.name}.tar.gz"

        # Keep real process helpers and record fake Docker traffic for assertions.
        self.run = subprocess.run
        self.popen = subprocess.Popen
        self.docker_calls = []
        self.received = []
        self.failing = set()
        self.images = image_payload([*transfer.image_names(config.DEPLOYMENT),
                                     luntu.image_name(config.DEPLOYMENT)])
        self.terminal_image = None
        self.models = tar_payload("models", None, **{"models/blobs": None})
        self.webui = tar_payload("webui", None, **{"webui/webui.db": b"accounts and chats"})
        # What the helper that removes loaf's secrets from a service database writes, by database.
        self.cleaned = {}
        self.definitions = b""
        self.volumes = {}
        # The file count and size that the review's measuring container reports by path, and whether it runs now.
        self.measured = {}
        self.reviewing = False
        # Image tags that this host lacks.
        self.absent_images = set()
        # Volumes whose emptiness check finds data.
        self.populated = set()

    # Run Git inside the temporary source checkout.
    def git(self, *arguments):
        return subprocess.check_output(["git", *arguments], cwd=self.project)

    # Enable the terminal server and register its user volume in the fake Docker state.
    def add_terminal_volume(self):
        self.settings.write_text("[open_terminal]\nenabled = true\n", encoding="utf-8")
        name = transfer.terminal_volume(config.DEPLOYMENT)
        self.volumes[name] = {"Name": name, "Labels": transfer.terminal_volume_labels(config.DEPLOYMENT), "Driver": "local",
                              "Options": None}

    # Answer Docker inspection commands from in-memory state; other commands stay real.
    def docker(self, command, **kwargs):
        if command[0] != "docker":
            return self.run(command, **kwargs)
        # The queries that only fill the review table do not count as the transfer's own Docker work.
        if not (self.reviewing or command[1:3] == ["image", "inspect"]):
            self.docker_calls.append(command)
        if any(failure in command for failure in self.failing if not failure.startswith(("save ", "restore "))):
            raise subprocess.CalledProcessError(23, command)
        output = b""

        # Dispatch the subset of Docker commands that the transfer workflow uses.
        if command[1:3] == ["image", "inspect"] and command[-1] in self.absent_images:
            return subprocess.CompletedProcess(command, 1, stdout=b"")
        if command[1:3] == ["image", "inspect"] and "--format" in command:
            tag = command[-1]
            digest = sha256(tag.encode()).hexdigest()
            output = f"sha256:{digest} {1000 + len(tag)} 3\n".encode()
        elif command[1:3] == ["image", "ls"]:
            if self.terminal_image and command[-1] == f"reference={self.terminal_image}":
                output = b"terminal-image-id\n"
        elif transfer.MEASURE_VOLUMES in command:
            paths = command[command.index("loaf-measure-volumes") + 1:]
            output = "".join(f"{path} {' '.join(map(str, self.measured.get(path, (0, 0))))}\n" for path in paths).encode()
        elif command[1:3] == ["volume", "ls"]:
            # Docker matches a name filter anywhere in the name.
            value = command[-1].removeprefix("name=")
            output = "\n".join(name for name in self.volumes if value in name).encode()
        elif command[1:3] == ["volume", "inspect"]:
            output = json.dumps([self.volumes[name] for name in command[3:] if name in self.volumes]).encode()
            # Like Docker, fail when a named volume is missing.
            if not set(command[3:]) <= set(self.volumes):
                return subprocess.CompletedProcess(command, 1, stdout=output)
        elif command[1:3] == ["run", "--rm"] and "find" in command:
            mount = next(part for part in command if part.startswith("type=volume,source="))
            output = b"/volume/data\n" if mount.split(",")[1].removeprefix("source=") in self.populated else b""
        elif command[1:3] == ["volume", "rm"]:
            for name in command[3:]:
                self.volumes.pop(name, None)
        elif command[1:3] == ["volume", "create"]:
            labels = dict(command[index + 1].split("=", 1) for index, part in enumerate(command) if part == "--label")
            driver = command[command.index("--driver") + 1] if "--driver" in command else "local"
            self.volumes.setdefault(command[-1], {"Name": command[-1], "Labels": labels, "Driver": driver, "Options": None})
        return subprocess.CompletedProcess(command, 0, stdout=output)

    # Stream fake archive payloads over the pipes used by docker save and load.
    def docker_stream(self, command, **kwargs):
        if command[0] != "docker":
            return self.popen(command, **kwargs)
        self.docker_calls.append(command)
        targets = [part.split("target=/transfer/", 1)[1].split(",")[0] for part in command if "target=/transfer/" in part]
        payload = b""

        # Label the call and choose the payload that the real command would stream.
        if command[1:3] == ["image", "save"]:
            label, payload = "save images", self.images
        elif command[1:3] == ["image", "load"]:
            label = "load"
        elif transfer.SNAPSHOT_MODELS in command:
            label, payload = "save models", self.models
        elif transfer.IMPORT_MODELS in command:
            label = "restore models"
        elif "loaf-check-modelfiles" in command:
            label, payload = "check modelfiles", self.definitions
        elif transfer.CLEAN_DATABASE in command:
            label, payload = "clean " + command[-1], self.cleaned.get(command[-1]) or bytes(tarfile.RECORDSIZE)
        elif transfer.UNPACK_ADDED in command:
            label = "add data"
        elif transfer.RESTORE_VOLUMES in command or transfer.RESTORE_MERGE in command:
            label = "restore " + ",".join(targets)
        else:
            label = "save " + ",".join(targets)
            if targets == ["webui"]:
                payload = self.webui
            elif any("source=" in part and part.split("source=", 1)[1].split(",", 1)[0].endswith("-luntu")
                     for part in command):
                payload = tar_payload("data", None, **{"data/ledger": None, "data/ledger/notes.json": b"{}"}) \
                    if "data/ledger" in command else tar_payload("data", None, **{"data/settings": None})
            elif "data/accounts" in command:
                payload = tar_payload("data", None, **{"data/accounts": None, "data/accounts/notes.txt": b"files"})
            else:
                payload = tar_payload(
                    targets[0], None, **{name: None for name in targets[1:]}, **{f"{targets[0]}/notes.txt": b"files"})

        # A failing label behaves like a Docker command that rejects its payload; LABEL@VOLUME limits it to one volume.
        sources = [part.split("source=", 1)[1].split(",")[0] for part in command if "source=" in part]
        if label in self.failing or any(f"{label}@{source}" in self.failing for source in sources):
            code = 'import sys; print("Docker refused the payload.", file=sys.stderr); sys.exit(23)'
            return self.popen([sys.executable, "-c", code], **kwargs)

        # Reads receive the payload on stdin; saves write it to stdout.
        if command[1:3] == ["image", "load"] or "-i" in command:
            received = self.root / f"received-{len(self.received)}"
            self.received.append((label, received))
            code = "import sys; open(sys.argv[1], 'wb').write(sys.stdin.buffer.read())"
            return self.popen([sys.executable, "-c", code, str(received)], **kwargs)
        source = self.root / f"payload-{len(self.docker_calls)}"
        source.write_bytes(payload)
        code = "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())"
        return self.popen([sys.executable, "-c", code, str(source)], **kwargs)

    # Collect the payloads that restore streamed into fake Docker.
    def received_payloads(self):
        return [(label, path.read_bytes()) for label, path in self.received]

    # Run the CLI with Docker, installer and output capture replaced by fixtures.
    def invoke(self, mode, *arguments, custom=True, project="source", yes=True, terminal=False):
        options = ["--backup-dir", str(self.backup_dir)] if custom else []
        # Without a terminal, export and import ask for --yes. The run's own stdin may be one, so it is replaced.
        if yes and mode in ("export", "import") and "--verify" not in arguments:
            options.append("--yes")
        project = self.project if project == "source" else project
        location = ["--project-dir", str(project)] if project is not None else []
        self.output = io.StringIO()
        self.progress = io.StringIO()
        measure = transfer.volume_stats

        # Mark the review's volume queries, which are no part of the transfer's own work.
        def review_stats(*stats_arguments):
            self.reviewing = True
            try:
                return measure(*stats_arguments)
            finally:
                self.reviewing = False

        with (
            patch("loaf.transfer.volume_stats", side_effect=review_stats),
            patch("loaf.cli.subprocess.run", side_effect=self.docker),
            patch("loaf.transfer.subprocess.Popen", side_effect=self.docker_stream),
            patch("loaf.transfer.toolkit_files", return_value=[self.toolkit]),
            patch("loaf.transfer.prepare_python_wheels", side_effect=self.export_wheels),
            # A test's piped stdin stays; only a terminal answer that differs replaces it.
            (nullcontext() if sys.stdin.isatty() == terminal else
             patch("loaf.cli.sys.stdin", **{"isatty.return_value": terminal})),
            redirect_stdout(self.output),
            redirect_stderr(self.progress),
        ):
            return cli.main([*location, *([mode] if mode else []), *options, *arguments])

    # Stand in for the real wheel export and optionally fail like a broken cache.
    def export_wheels(self, project):
        self.assertEqual(project, self.project.resolve())
        if self.fail_wheel_export:
            raise setup.SetupError("Cannot export Python wheels from the local cache.")
        self.launcher_wheel.write_bytes(b"fresh launcher wheel")
        (self.wheels / setup.WHEEL_CACHE_RECORD).write_text("{}", encoding="utf-8")
        return self.wheels

    # Read loaf.json, which must be the first archive member.
    def manifest(self, archive=None):
        with tarfile.open(archive or self.archive, "r:gz") as members:
            first = members.next()
            self.assertEqual(first.name, transfer.MANIFEST)
            return json.load(members.extractfile(first))

    # Map a cache path to its member name inside installers.tar.
    def archived_installer(self, path):
        return (transfer.INSTALLER_ARCHIVE_ROOT / path.relative_to(self.cache)).as_posix()

    # A full backup writes every type and restore applies each one to a new project.
    @optional("extended")
    def test_backup_writes_a_typed_archive_and_restore_applies_every_type(self):
        # A scratch TMPDIR proves that staging is cleaned up after the backup.
        scratch = self.project.parent / "scratch"
        scratch.mkdir()
        retired = self.project / ".test-artifacts"
        retired.mkdir()
        (retired / "orphan").touch()

        with (patch.dict(os.environ, TMPDIR=str(scratch)),
              patch.object(transfer, "archive_source", wraps=transfer.archive_source) as archive_source):
            self.assertEqual(self.invoke("export"), 0, self.progress.getvalue())
        self.assertTrue(archive_source.call_args.args[1].is_relative_to(scratch))
        self.assertFalse(list(scratch.iterdir()))
        # loaf.json records the launcher's hash; SHA256SUMS belongs to release downloads.
        self.assertEqual(sorted(path.name for path in self.bundle.iterdir()),
                         sorted([transfer.LAUNCHER, self.archive.name]))
        self.assertEqual((self.bundle / "loaf").read_bytes(), self.executable.read_bytes())
        self.assertTrue(os.access(self.bundle / "loaf", os.X_OK))
        self.assertEqual(self.manifest()["launcher"], {
            "size": self.executable.stat().st_size, "sha256": setup.file_digest(self.executable)})

        # The archive layout and every manifest hash must match the written members.
        members = read_members(self.archive)
        self.assertEqual(list(members), [transfer.MANIFEST, "source.tar", "config.tar", "installers.tar",
                                         "images.tar", "models.tar", "chats.tar", "models-research.tar", "accounts.tar",
                                         "projects.tar"])
        manifest = self.manifest()
        self.assertEqual((manifest["format"], manifest["version"], manifest["deployment"]),
                         (transfer.ARCHIVE_FORMAT, transfer.ARCHIVE_VERSION, ""))
        self.assertEqual([item["type"] for item in manifest["items"]],
                         ["source", "config", "installers", "images", "models", "chats", "models-research", "accounts",
                          "projects"])
        for item in manifest["items"]:
            for member in item["members"]:
                self.assertEqual((member["size"], member["sha256"]),
                                 (len(members[member["path"]]), sha256(members[member["path"]]).hexdigest()))
        self.assertEqual(manifest["items"][3]["images"],
                         [*transfer.image_names(config.DEPLOYMENT), luntu.image_name(config.DEPLOYMENT)])
        self.assertEqual((members["images.tar"], members["models.tar"], members["chats.tar"]),
                         (self.images, self.models, self.webui))

        # The source member follows Git, keeps links and excludes private or generated data.
        with tarfile.open(fileobj=io.BytesIO(members["source.tar"])) as source:
            names = source.getnames()
            self.assertIn(".git/HEAD", names)
            self.assertEqual(source.extractfile("compose.yml").read(), b"name: edited\nservices: {}\n")
            self.assertFalse([name for name in names if name.split("/")[0] in ("dist", "install-cache", ".venv", "config")])
            self.assertNotIn(".env", names)
            self.assertNotIn(".test-artifacts/orphan", names)
        with tarfile.open(fileobj=io.BytesIO(members["config.tar"])) as settings:
            self.assertEqual(sorted(settings.getnames()), ["config/luntu.ini", "config/models/blue.model"])

        # Installers carry the prepared wheels, toolkit and Docker packages but no scratch files.
        with tarfile.open(fileobj=io.BytesIO(members["installers.tar"])) as installers:
            names = installers.getnames()
            self.assertIn(self.archived_installer(self.wheels / setup.WHEEL_CACHE_RECORD), names)
            self.assertEqual(installers.extractfile(self.archived_installer(self.launcher_wheel)).read(),
                             b"fresh launcher wheel")
            self.assertEqual(installers.extractfile(self.archived_installer(self.toolkit)).read(),
                             b"fixture deb")
            self.assertIn(self.archived_installer(self.docker_cache / "Packages"), names)
            self.assertNotIn(f"{transfer.INSTALLER_ARCHIVE_ROOT}/scratch.txt", names)
        stop = cli.Compose(self.project).command(cli.STOP_ALL)
        self.assertLess(self.docker_calls.index(stop), next(
            index for index, call in enumerate(self.docker_calls) if transfer.SNAPSHOT_MODELS in call))

        # Progress lines appear in the order of the backup phases.
        progress = self.progress.getvalue()
        phases = ("\nCollect project files\n", "\n  Archive source.tar:", "\nSave Docker images\n",
                  "\n  Save images.tar:", "\nSave Docker volumes\n", "\n  Save models.tar:",
                  "\n  Save chats.tar:", "\n  Hash chats.tar:", "\nWrite export archive\n", "\n  Compress chats.tar:")
        positions = [progress.index(phase) for phase in phases]
        self.assertEqual(positions, sorted(positions), progress)
        self.assertNotIn("  Hash config.tar:   0%", progress)

        # Restore streams images and volume data back and recreates the project.
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        received = self.received_payloads()
        self.assertEqual(received[:3], [
            ("load", self.images), ("restore models", self.models), ("restore webui", self.webui),
        ])
        self.assertEqual([label for label, _ in received[3:]], ["add data", "restore data", "restore data"])
        self.assertEqual((self.destination / "compose.yml").read_bytes(), b"name: edited\nservices: {}\n")
        self.assertEqual(os.readlink(self.destination / "docs/guide-link.md"), "guide.md")
        self.assertEqual((self.destination / ".git/HEAD").read_bytes(), (self.project / ".git/HEAD").read_bytes())
        self.assertEqual(config.load(self.destination / "config").port, 8818)
        self.assertEqual((self.destination / "config/models/blue.model").read_text(), "FROM model\n")
        self.assertEqual((self.destination / self.toolkit.relative_to(self.project)).read_bytes(), b"fixture deb")
        # Outside the system deployment, restored settings stay owner-only.
        self.assertEqual(stat.S_IMODE((self.destination / "config/luntu.ini").stat().st_mode), 0o600)
        self.assertFalse((self.destination / ".venv").exists())
        self.assertFalse(list(self.destination.glob(".loaf-restore-*")))
        self.assertIn("\nImport complete\n", self.output.getvalue())
        self.assertIn("  Contents    source, config, installers, images, models, models-research, chats, accounts, projects",
                      self.output.getvalue())
        progress = self.progress.getvalue()
        phases = ("Check export archive\n", "\n  Unpack source.tar:", "\nImport project files\n",
                  "\nLoad Docker images\n", "\n  Load images.tar:", "\nImport volumes and runtime data\n",
                  "\n  Import models.tar:", "\n  Import chats.tar:")
        positions = [progress.index(phase) for phase in phases]
        self.assertEqual(positions, sorted(positions), progress)

    # Type aliases select archive members, and terminal always brings the WebUI data.
    @optional("extended")
    def test_types_and_aliases_select_members_and_terminal_adds_webui(self):
        for arguments, members, docker in (
            (("project",), ["config.tar", "installers.tar"], False),
            (("volumes",), ["models.tar", "chats.tar", "models-research.tar", "accounts.tar", "projects.tar"], True),
            # Without a user volume yet, no terminal data is saved.
            (("terminals",), ["chats.tar"], True),
            (("config", "images"), ["config.tar", "images.tar"], True),
        ):
            with self.subTest(arguments=arguments):
                shutil.rmtree(self.backup_dir, ignore_errors=True)
                self.docker_calls.clear()
                self.assertEqual(self.invoke("export", *arguments), 0, self.progress.getvalue())
                self.assertEqual(list(read_members(self.archive)), [transfer.MANIFEST, *members])
                self.assertEqual(any(call[:2] != ["docker", "compose"] for call in self.docker_calls), docker)

        # Once a user volume exists, the terminal type also saves its data.
        self.add_terminal_volume()
        shutil.rmtree(self.backup_dir)
        self.assertEqual(self.invoke("export", "volumes"), 0, self.progress.getvalue())
        self.assertEqual([item["type"] for item in self.manifest()["items"]],
                         ["models", "chats", "terminals", "models-research", "accounts", "projects"])

        # Unknown, repeated and verify-only members are usage errors.
        for arguments in (("unknown",), ("config", "config"), ("--verify", "config")):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.invoke("export", *arguments)

        # Restoring a type the archive lacks fails before Docker is touched.
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "images", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 1)
        self.assertIn("does not contain images", self.progress.getvalue())
        self.assertEqual(self.docker_calls, [])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.invoke("import", "config", "--delete", "--archive", str(self.bundle), custom=False)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.invoke("import", "config", "--import", "--archive", str(self.bundle), custom=False)

    # An export leaves a leftover secret file out.
    def test_exports_leave_leftover_secret_files_out(self):
        self.settings.write_text("[openlit]\nenabled = true\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "config", "telemetry"), 0, self.progress.getvalue())
        self.assertNotIn(self.key.name, [entry["path"] for item in self.manifest()["items"] for entry in item["members"]])
        with tarfile.open(fileobj=io.BytesIO(read_members(self.archive)["config.tar"])) as settings:
            self.assertEqual(sorted(settings.getnames()), ["config/luntu.ini", "config/models/blue.model"])

    # A terminal backup restores the user volume only; bearer keys live in the settings database.
    def test_terminal_round_trip_restores_the_user_volume_without_a_key(self):
        self.add_terminal_volume()
        self.assertEqual(self.invoke("export", "terminals"), 0, self.progress.getvalue())
        manifest = self.manifest()
        terminal = manifest["items"][1]
        self.assertEqual([item["type"] for item in manifest["items"]], ["chats", "terminals"])
        self.assertEqual([member["path"] for member in terminal["members"]], [transfer.TERMINAL_VOLUME])
        members = read_members(self.archive)
        self.assertNotIn("terminals/terminal-server.key", members)
        users = transfer.terminal_volume(config.DEPLOYMENT)
        saved = [call for call in self.docker_calls if "tar" in call and transfer.RESTORE_VOLUMES not in call]
        self.assertIn(f"type=volume,source={users},target=/transfer/users,volume-nocopy,readonly", saved[-1])

        # A clean destination receives the volume and its labels, and no secret file.
        self.volumes.clear()
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        self.assertEqual({name: volume["Labels"] for name, volume in self.volumes.items()}, {
            "loaf-chats": {"com.docker.compose.project": "loaf", "com.docker.compose.volume": "chats"},
            users: transfer.terminal_volume_labels(config.DEPLOYMENT),
        })
        self.assertEqual([label for label, _ in self.received], ["restore webui", "restore users"])
        self.assertNotIn(KEY.strip().decode(), self.output.getvalue() + self.progress.getvalue())

        # A failed user volume restore removes the volume it created and leaves no secret file.
        self.volumes.clear()
        self.received.clear()
        self.failing = {"restore users"}
        self.assertNotEqual(self.invoke("import", "terminals", "--archive", str(self.bundle), custom=False,
                                        project=self.root / "third project"), 0)
        self.assertNotIn(users, self.volumes)

    # The account list is a file inside the volume's archive, not a member of the export itself (CFG-5).
    def test_the_account_list_is_found_inside_the_volume_archive(self):
        for name, expected in (("data/settings/accounts.json", True), ("./data/settings/accounts.json", True),
                               ("data/ledger/luntu.db", False)):
            with self.subTest(name=name):
                path = self.root / "accounts.tar"
                with tarfile.open(path, "w") as volume:
                    volume.addfile(tarfile.TarInfo(name))
                self.assertIs(transfer.holds_accounts(path), expected)

    # Without a user volume, terminals saves no terminal type and restore creates no terminal volume.
    def test_terminal_backup_without_a_user_volume_saves_no_terminal_type(self):
        self.settings.write_text("[open_terminal]\nenabled = true\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "terminals"), 0, self.progress.getvalue())
        self.assertEqual([item["type"] for item in self.manifest()["items"]], ["chats"])
        self.assertIn("There are no terminal user folders yet", self.progress.getvalue())
        self.volumes.clear()
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        self.assertEqual(list(self.volumes), ["loaf-chats"])

    # A helper that writes a volume to loaf leaves no copy in Docker's log, and a failure of loaf ends it by its name.
    def test_a_failed_export_ends_its_helper_which_never_logs(self):
        self.assertIn(("--log-driver", "none"), zip(transfer.HELPER_RUN, transfer.HELPER_RUN[1:]))
        with patch.object(transfer.subprocess, "run") as run, self.assertRaises(KeyboardInterrupt), \
                transfer._named_helper(self.project, [*transfer.HELPER_RUN, "image"]) as command:
            name = command[command.index("--name") + 1]
            raise KeyboardInterrupt
        self.assertEqual(run.call_args[0][0], ["docker", "rm", "--force", name])
        with patch.object(transfer.subprocess, "run") as run, \
                transfer._named_helper(self.project, ["docker", "image", "save"]) as command:
            self.assertEqual(command, ["docker", "image", "save"])
        run.assert_not_called()

    # Luntu exports take the passwordless account list only when the settings database exists; secrets stay out.
    def test_luntu_export_takes_accounts_only_with_a_store(self):
        for has_store in (False, True):
            with self.subTest(has_store=has_store):
                if self.backup_dir.exists():
                    shutil.rmtree(self.backup_dir)
                self.docker_calls.clear()
                with patch.object(luntu, "has_store", return_value=has_store), \
                        patch.object(luntu, "open_store") as database:
                    self.assertEqual(self.invoke("export", "projects"), 0, self.progress.getvalue())
                saved, projects = [call for call in self.docker_calls
                                   if "tar" in call and transfer.RESTORE_VOLUMES not in call][-2:]
                self.assertIn("data/ledger", projects)
                self.assertNotIn("data/ledger", saved)
                if has_store:
                    database.return_value.export_accounts.assert_called_once()
                    self.assertIn("data/settings/accounts.json", saved)
                else:
                    database.assert_not_called()
                    self.assertNotIn("data/settings/accounts.json", saved)
                self.assertNotIn("data/settings/loaf.db", saved)
                self.assertEqual([item["type"] for item in self.manifest()["items"]], ["accounts", "projects"])

    # The archived database settings travel in config and restore into the project's luntu.ini seed.
    def test_config_export_and_restore_carry_database_settings(self):
        self.stored_settings = {"openwebui.port": "3200", "openwebui.auth": "false"}
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        members = [entry["path"] for item in self.manifest()["items"] for entry in item["members"]]
        self.assertIn(transfer.SETTINGS, members)
        self.stored_settings = None
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        seed = (self.destination / "config/luntu.ini").read_text(encoding="utf-8")
        self.assertIn("# Settings of the deployment loaf from its settings database", seed)
        self.assertIn("port = 3200", seed)
        self.assertIn("auth = false", seed)
        restored = config.load(self.destination / "config")
        self.assertEqual((restored.port, restored.auth), (3200, False))

    # A versioned backup is found only when the requested namespace matches.
    def test_versioned_backups_restore_only_with_the_matching_version(self):
        namespace = "loaf-v2"
        self.cli_settings.write_text("[launcher]\nnamespace = v2\n", encoding="utf-8")
        self.images = image_payload([*transfer.image_names(namespace), luntu.image_name(namespace)])
        self.assertEqual(self.invoke("export", "config", "images", "--namespace", "v2"), 0, self.progress.getvalue())
        bundle, = self.backup_dir.iterdir()
        self.assertEqual(bundle.name, f"20261120-1500_v2_{transfer.BUNDLE_NAME}")
        self.assertEqual(self.manifest(next(bundle.glob("*.tar.gz")))["deployment"], "v2")

        # Another namespace names the archive explicitly or reports the mismatch.
        self.assertEqual(self.invoke("import", "--namespace", "v3", project=self.destination), 1)
        self.assertIn(f"No export found in {self.backup_dir}. It holds exports of other namespaces. "
                      f"Select one with --archive, for example --archive {shlex.quote(str(bundle))}.",
                      self.progress.getvalue())
        self.assertEqual(self.invoke("import", "--archive", str(bundle), "--namespace", "v3", custom=False,
                                     project=self.destination), 1)
        self.assertIn("The export is of namespace loaf-v2", self.progress.getvalue())
        self.assertEqual(self.invoke("import", "--namespace", "v2", project=self.destination), 0, self.progress.getvalue())
        self.assertEqual(config.load(self.destination / "config").namespace_name, "v2")

    # Config symlinks survive a backup, and verify reuses restore's checks without staging.
    def test_config_links_stay_links_and_verify_runs_the_restore_checks(self):
        examples = self.project / "config/model-examples"
        examples.mkdir()
        (examples / "8gb.ini").write_text("[models.chat.b]\nmodel_gguf = hf.co/a/b:Q4_K_M\n", encoding="utf-8")
        (self.project / "config/models.ini").symlink_to("model-examples/8gb.ini")
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        with tarfile.open(fileobj=io.BytesIO(read_members(self.archive)["config.tar"])) as settings:
            link = settings.getmember("config/models.ini")
            self.assertEqual((link.issym(), link.linkname), (True, "model-examples/8gb.ini"))
        # Verify streams every member through restore's checks without a temporary copy.
        with patch("loaf.transfer.TemporaryDirectory", side_effect=AssertionError("verify staged a member")):
            self.assertEqual(self.invoke("export", "--verify", "--archive", str(self.bundle), custom=False), 0,
                             self.progress.getvalue())
        self.assertIn("Archive verified\n", self.output.getvalue())

        # Restore replaces an existing link with the archived one.
        (self.destination / "config").mkdir(parents=True)
        (self.destination / "config/models.ini").symlink_to("previous.ini")
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        restored = self.destination / "config/models.ini"
        self.assertEqual(os.readlink(restored), "model-examples/8gb.ini")
        self.assertEqual(restored.read_text(encoding="utf-8"), "[models.chat.b]\nmodel_gguf = hf.co/a/b:Q4_K_M\n")
        # The restored settings make the directory a project that uses this loaf's Docker project, without a link.
        self.assertFalse((self.destination / "docker-project").exists())
        self.assertTrue((self.destination / "config/luntu.ini").is_file())

    # Backup and restore refuse links that resolve outside the archived scope.
    def test_links_that_leave_their_backup_scope_are_refused(self):
        outside = self.root / "outside.ini"
        outside.write_text("[openwebui]\n", encoding="utf-8")
        for name, target in (("absolute.ini", outside), ("parent.ini", Path("../../outside.ini")),
                             ("unarchived.ini", Path("notes.txt"))):
            with self.subTest(name=name):
                (self.project / "config/notes.txt").write_text("not a setting\n", encoding="utf-8")
                link = self.project / "config" / name
                link.symlink_to(target)
                self.assertEqual(self.invoke("export", "config"), 1)
                self.assertIn(f"{link} links to {target}", self.progress.getvalue())
                link.unlink()
        self.assertFalse(self.backup_dir.exists() and list(self.backup_dir.iterdir()))

        # A tracked source link that leaves the checkout is refused as well.
        (self.project / "docs/escape.md").symlink_to("../../outside.ini")
        self.git("add", "docs/escape.md")
        self.assertEqual(self.invoke("export", "source"), 1)
        self.assertIn("outside the checkout", self.progress.getvalue())
        # Restore refuses the same links in an archive written elsewhere.
        for linkname in ("../outside.ini", "/etc/hostname", "missing.ini"):
            with self.subTest(linkname=linkname):
                payload = io.BytesIO()
                with tarfile.open(fileobj=payload, mode="w") as archive:
                    member = tarfile.TarInfo("config/models.ini")
                    member.type, member.linkname = tarfile.SYMTYPE, linkname
                    archive.addfile(member)
                with self.assertRaisesRegex(transfer.TransferError, "Invalid link in config.tar"):
                    transfer.check_files(io.BytesIO(payload.getvalue()), "config", "config.tar")

    # Restore rejects populated or mislabeled target volumes before changing anything.
    def test_restore_checks_target_volumes_before_the_first_change(self):
        self.add_terminal_volume()
        self.assertEqual(self.invoke("export", "config", "terminals"), 0, self.progress.getvalue())
        self.received.clear()

        # A populated WebUI volume is refused before the project changes.
        self.volumes = {"loaf-chats": {"Name": "loaf-chats", "Labels": {}, "Driver": "local", "Options": None}}
        self.populated = {"loaf-chats"}
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination), 1)
        self.assertIn("Import needs a new or empty loaf-chats volume", self.progress.getvalue())
        self.assertFalse((self.destination / "config/luntu.ini").exists())
        self.assertEqual(self.received, [])
        # The user volume's ownership labels are checked before any change, too.
        users = transfer.terminal_volume(config.DEPLOYMENT)
        self.populated = set()
        self.volumes[users] = {"Name": users, "Labels": {"other": "owner"}, "Driver": "local", "Options": None}
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination), 1)
        self.assertIn(f"Terminal volume {users} does not match", self.progress.getvalue())
        self.assertFalse((self.destination / "config/luntu.ini").exists())
        self.assertEqual(self.received, [])

    # A failed restore removes only volumes it created, never pre-existing ones.
    def test_failed_research_restore_removes_only_the_volumes_it_created(self):
        self.settings.write_text("[luntu]\nenabled = true\n", encoding="utf-8")
        for name in ("loaf-models-research", "loaf-models-training"):
            self.volumes[name] = {"Name": name, "Labels": {}, "Driver": "local", "Options": None}
        self.assertEqual(self.invoke("export", "models-research", "models-training"), 0, self.progress.getvalue())
        # An empty models volume exists before the restore; the training volume does not.
        kept = {"Name": "loaf-models-research", "Labels": {"owner": "kept"}, "Driver": "local", "Options": None}
        self.volumes = {"loaf-models-research": kept}
        self.docker_calls.clear()
        self.failing = {"restore data@loaf-models-training"}
        self.assertNotEqual(self.invoke("import", "--archive", str(self.bundle), custom=False,
                                        project=self.destination), 0, self.progress.getvalue())
        self.assertIn(["docker", "volume", "rm", "loaf-models-training"], self.docker_calls)
        self.assertNotIn(["docker", "volume", "rm", "loaf-models-research"], self.docker_calls)
        self.assertIn("Removed loaf-models-training", self.progress.getvalue())
        self.assertIn("loaf-models-research was put back as it was before the import", self.progress.getvalue())
        self.assertEqual(self.volumes, {"loaf-models-research": kept})
        # The retry finds the training volume new again and completes.
        self.failing = set()
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        self.assertIn("loaf-models-training", self.volumes)

    # Luntu's volumes travel under their own types: the datasets import into another namespace, its state does not.
    def test_research_datasets_are_portable_and_the_luntu_state_belongs_to_its_deployment(self):
        self.settings.write_text("[luntu]\nenabled = true\n", encoding="utf-8")
        for name in ("loaf-research-datasets", "loaf-luntu"):
            self.volumes[name] = {"Name": name, "Labels": {}, "Driver": "local", "Options": None}
        self.assertEqual(self.invoke("export", "datasets-own", "accounts"), 0, self.progress.getvalue())
        self.assertEqual([item["type"] for item in self.manifest()["items"]], ["datasets-own", "accounts"])
        self.assertEqual(self.invoke("export", "--dry-run", "volumes"), 0, self.progress.getvalue())
        self.assertIn("datasets-own", self.output.getvalue())
        self.assertIn("projects", self.output.getvalue())

        self.volumes.clear()
        self.assertEqual(self.invoke("import", "accounts", "--archive", str(self.bundle), "--namespace", "v3", custom=False,
                                     project=self.destination), 1, self.progress.getvalue())
        self.assertIn("another namespace", self.progress.getvalue())
        self.assertEqual(self.volumes, {})
        self.assertEqual(self.invoke("import", "datasets-own", "--archive", str(self.bundle), "--namespace", "v3",
                                     custom=False, project=self.destination), 0, self.progress.getvalue())
        self.assertEqual(list(self.volumes), ["loaf-v3-research-datasets"])

    # Without --namespace an import compares the archive's namespace with the project's and refuses a mismatch for volumes.
    def test_import_without_namespace_refuses_a_mismatch_for_deployment_volumes(self):
        self.settings.write_text("[luntu]\nenabled = true\n", encoding="utf-8")
        for name in ("loaf-v3-luntu", "loaf-v3-research-datasets"):
            self.volumes[name] = {"Name": name, "Labels": {}, "Driver": "local", "Options": None}
        self.assertEqual(self.invoke("export", "accounts", "datasets-own", "--namespace", "v3"), 0, self.progress.getvalue())
        bundle, = self.backup_dir.iterdir()
        self.volumes.clear()
        for types in (("accounts",), ("accounts", "datasets-own")):
            self.assertEqual(self.invoke("import", *types, "--archive", str(bundle), custom=False,
                                         project=self.destination), 1, self.progress.getvalue())
            self.assertIn("this project's namespace is loaf", self.progress.getvalue())
            self.assertEqual(self.volumes, {})
        # The portable type needs no namespace match, and the matching namespace restores the rest.
        self.assertEqual(self.invoke("import", "datasets-own", "--archive", str(bundle), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        self.assertEqual(list(self.volumes), ["loaf-v3-research-datasets"])
        self.assertEqual(self.invoke("import", "accounts", "--archive", str(bundle), "--namespace", "v3", custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        self.assertIn("loaf-v3-luntu", self.volumes)

    # Luntu is always selected; research-datasets follows the training switch, and exports stop Luntu for them.
    def test_research_datasets_and_luntu_follow_the_research_services(self):
        self.assertEqual(self.invoke("export", "--dry-run", "volumes"), 0, self.progress.getvalue())
        self.assertIn("projects", self.output.getvalue())
        self.assertNotIn("datasets-own", self.output.getvalue())
        self.settings.write_text("[luntu]\nenabled = true\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "datasets-own", "--dry-run"), 0)
        self.assertIn("datasets-own", self.output.getvalue())
        self.assertIn("Planned service stops", self.output.getvalue())
        self.assertIn("Luntu", self.output.getvalue())
        self.assertEqual(self.invoke("export", "accounts", "datasets-own"), 0, self.progress.getvalue())
        self.assertEqual([item["type"] for item in self.manifest()["items"]], ["datasets-own", "accounts"])

    # Telemetry exports keep the archived database data and leave every legacy secret out.
    def test_telemetry_export_leaves_secrets_out(self):
        self.settings.write_text("[openlit]\nenabled = true\n", encoding="utf-8")
        secret = self.project / "config/secrets/insight-openlit.secret"
        secret.write_text("OPENLIT_ADMIN_PASSWORD=legacy-secret-0123456789abcdef\n", encoding="ascii")
        self.assertEqual(self.invoke("export", "telemetry"), 0, self.progress.getvalue())
        member_paths = [entry["path"] for item in self.manifest()["items"] for entry in item["members"]]
        self.assertNotIn("telemetry/openlit-secrets.env", member_paths)
        self.assertNotIn("legacy-secret-0123456789abcdef", str(read_members(self.archive)))
        self.assertEqual(self.invoke("import", "telemetry", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())

    # CFG-5: files about loaf's secrets stay out in both directions; the database comes from the cleaning helper.
    def test_telemetry_leaves_out_secret_files_and_takes_the_cleaned_database(self):
        self.settings.write_text("[openlit]\nenabled = true\n", encoding="utf-8")
        self.cleaned["data/data.db"] = tar_payload("data/data.db", b"cleaned")
        self.assertEqual(self.invoke("export", "telemetry"), 0, self.progress.getvalue())
        save = next(call for call in self.docker_calls if "tar" in call and "--anchored" in call)
        for path in (*transfer.SECRET_PATHS["telemetry"], "data/data.db", "data/data.db-wal", "data/data.db-journal"):
            self.assertIn(f"--exclude={path}", save)
        self.assertLess(save.index("--exclude=data/data.db"), save.index("data"))
        self.assertIn("cleaned", str(read_members(self.archive)))
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "telemetry", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        restore = next(call for call in self.docker_calls if transfer.RESTORE_VOLUMES in call)
        self.assertIn("LOAF_SKIP=" + " ".join(transfer.SECRET_PATHS["telemetry"]), restore)

    def test_a_failed_cleaning_publishes_no_export(self):
        self.failing.add("clean webui/webui.db")
        self.assertEqual(self.invoke("export", "chats"), 1)
        self.assertFalse(self.bundle.exists())

    # Archives of format 3 that hold volumes under the previous type names get a specific refusal.
    def test_renamed_types_of_format_three_are_refused_with_their_new_names(self):
        for old, new in transfer.RENAMED_TYPES.items():
            manifest = {"format": transfer.ARCHIVE_FORMAT, "version": 3, "deployment": "loaf",
                        "items": [{"type": old, "members": [{"path": f"{old}.tar", "size": 0, "sha256": "0" * 64}]}]}
            with self.subTest(old=old), self.assertRaises(transfer.TransferError) as raised:
                transfer.validate_manifest(manifest, 3, "export.tar.gz")
            self.assertIn(f"{old} type, which this release names {new}", str(raised.exception))
            self.assertIn("docs/loaf/upgrade.md", str(raised.exception))
            self.assertNotIn("unexpected item", str(raised.exception))
        # Format 3 types that kept their names still validate.
        manifest = {"format": transfer.ARCHIVE_FORMAT, "version": 3, "deployment": "loaf",
                    "items": [{"type": "models", "members": [{"path": "models.tar", "size": 0, "sha256": "0" * 64}]}]}
        self.assertEqual(transfer.validate_manifest(manifest, 3, "export.tar.gz"), manifest)

    # An export is refused before its question when a needed image is absent or the research UI holds a volume.
    def test_export_refuses_missing_core_images_and_running_research_volumes_before_asking(self):
        self.absent_images.add(transfer.image_names(config.DEPLOYMENT)[0])
        self.assertEqual(self.invoke("export", "images"), 1)
        self.assertIn(f"The {transfer.image_names(config.DEPLOYMENT)[0]} image is not on this host",
                      self.progress.getvalue())
        self.assertEqual(list(self.backup_dir.iterdir()) if self.backup_dir.exists() else [], [])
        self.absent_images.clear()

        # A volume still held by an outside container fails during the export, after the selected services stopped.
        for kind in ("models-research", "models-training", "accounts"):
            with self.subTest(kind=kind), \
                    patch("loaf.transfer.subprocess.check_output", return_value=b"abc123\n"):
                self.settings.write_text("[luntu]\nenabled = true\n", encoding="utf-8")
                self.assertEqual(self.invoke("export", kind), 1)
            volume = "luntu" if kind == "accounts" else kind
            self.assertIn(f"The loaf-{volume} volume is in use", self.progress.getvalue())
        self.assertEqual(list(self.backup_dir.iterdir()) if self.backup_dir.exists() else [], [])

    # The review names the services that stop before the question, not only in a dry run.
    def test_export_review_lists_the_service_stops(self):
        self.assertEqual(self.invoke("export", "chats", "--dry-run"), 0, self.progress.getvalue())
        self.assertIn("Planned service stops", self.output.getvalue())
        self.assertIn("Stop all deployment services", self.output.getvalue())
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        self.assertRegex(self.output.getvalue(), r"Planned service stops\n  None")

    # The removed research and research-runs types are refused before anything is saved or restored.
    def test_removed_research_types_are_refused_by_backup_and_restore(self):
        self.volumes["loaf-research"] = {"Name": "loaf-research", "Labels": {}, "Driver": "local", "Options": None}
        self.docker_calls.clear()
        for kind in ("research", "research-runs"):
            for mode, options in (("export", ()), ("import", ("--archive", str(self.root)))):
                with self.subTest(kind=kind, mode=mode), self.assertRaises(SystemExit):
                    self.invoke(mode, *options, kind)
                self.assertIn(f"The {kind} archive type was removed", self.progress.getvalue())
                self.assertIn("release that created them", self.progress.getvalue())
        self.assertEqual(self.docker_calls, [])
        self.assertEqual(list(self.volumes), ["loaf-research"])

    # A backup that skips the terminal restores with the terminal disabled and its connection removed.
    @optional("extended")
    def test_no_terminal_server_backup_restores_without_the_terminal(self):
        self.add_terminal_volume()
        self.settings.write_text("# Local settings\n[open_terminal]\n# The terminal is on here.\nenabled = true\n",
                                 encoding="utf-8")
        self.stored_settings = {"open_terminal.enabled": "true"}
        self.terminal_image = transfer.image_names(config.DEPLOYMENT, include_terminal=True)[-1]
        # By default the terminal type, with the key, follows an enabled terminal server.
        self.assertEqual(self.invoke("export", "config", "volumes"), 0, self.progress.getvalue())
        self.assertIn("terminals", [item["type"] for item in self.manifest()["items"]])

        # The opt-out drops the terminal type, its key and its image.
        shutil.rmtree(self.backup_dir)
        self.assertEqual(self.invoke("export", "--no-terminal-server"), 0, self.progress.getvalue())
        manifest = self.manifest()
        self.assertIs(manifest["skip_terminal_server"], True)
        self.assertNotIn("terminals", [item["type"] for item in manifest["items"]])
        images = next(item for item in manifest["items"] if item["type"] == "images")["images"]
        self.assertNotIn(self.terminal_image, images)
        self.assertNotIn("terminals/terminal-server.key", read_members(self.archive))

        self.volumes.clear()
        # The preview names both changes before anything is read or changed.
        self.assertEqual(self.invoke("import", "--dry-run", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        self.assertIn("  Disable the terminal server in the imported settings\n"
                      "  Remove loaf's saved terminal connection from the imported WebUI data\n", self.output.getvalue())
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        restored = (self.destination / "config/luntu.ini").read_text(encoding="utf-8")
        self.assertIn("enabled = false", restored)
        self.assertFalse(config.load(self.destination / "config").terminal_server_enabled)
        drop = [call for call in self.docker_calls if "-c" in call and call[-1] == "terminal"]
        self.assertEqual(len(drop), 1)
        self.assertIn("type=volume,source=loaf-chats,target=/app/backend/data,volume-nocopy", drop[0])
        self.assertIn("--network", drop[0])
        self.assertIn("The imported settings disable it.", self.output.getvalue())
        self.assertIn("\nNext step\n  ", self.output.getvalue())
        self.assertTrue(self.output.getvalue().rstrip().endswith("run"))

    # The cleanup script removes only loaf's default terminal connection and metadata.
    def test_terminal_cleanup_script_removes_the_default_machine(self):
        with TemporaryDirectory() as folder:
            database = Path(folder) / "webui.db"
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.executemany("INSERT INTO config VALUES (?, ?)", (
                    ("terminal_server.connections", json.dumps([{"id": "loaf-terminal"}, {"id": "other"}])),
                    ("models.default_metadata", json.dumps(
                        {"terminalId": "loaf-terminal", "capabilities": {"terminal": True}})),
                ))
            script = (transfer.assets.DATA_DIR / "docker/open-webui/mcpo_connections.py").read_text(encoding="utf-8")
            script = script.replace("/app/backend/data/webui.db", str(database))
            subprocess.run([sys.executable, "-c", script, "terminal"], check=True, capture_output=True)
            with closing(sqlite3.connect(database)) as db:
                rows = dict(db.execute("SELECT key, value FROM config"))
            # An older volume gets the current name of the row.
            self.assertNotIn("terminal_server.connections", rows)
            self.assertEqual(json.loads(rows["machines.connections"]), [{"id": "other"}])
            self.assertNotIn("terminalId", json.loads(rows["models.default_metadata"]))

    # Verify and restore accept a piped archive, require the expected SHA-256 and read a pipe once.
    def test_verify_and_restore_stream_a_piped_archive_and_check_its_sha256(self):
        self.settings.write_text("[openwebui]\nport = 8818\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        data = self.archive.read_bytes()
        digest = sha256(data).hexdigest()

        # Feed the same bytes as the CLI's standard input for each invocation.
        def stdin():
            return patch.object(transfer.sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))

        with stdin():
            self.assertEqual(self.invoke("export", "--verify", "--archive", "-", "--sha256", digest.upper(),
                                         custom=False), 0, self.progress.getvalue())
        self.assertIn(f"{digest}  -", self.output.getvalue())
        self.assertIn("Archive  standard input", self.progress.getvalue())
        with stdin(), redirect_stderr(io.StringIO()):
            piped = transfer.open_archive(transfer.STDIN)
            transfer.unpack(piped, None, set())
            with self.assertRaisesRegex(transfer.TransferError, "standard input is a pipe, which loaf can read only once"):
                transfer.unpack(piped, None, set())
        # A different archive changes nothing, even when its members pass their checks.
        with stdin():
            self.assertEqual(self.invoke("import", "--archive", "-", "--sha256", "0" * 64, custom=False,
                                         project=self.destination), 1)
        self.assertIn(f"has the SHA-256 {digest}, not the expected", self.progress.getvalue())
        self.assertFalse((self.destination / "config/luntu.ini").exists())
        # A named pipe, such as /dev/stdin or ssh's output, is read once while restore checks and stages it.
        pipe = self.destination.parent / "archive.pipe"
        os.mkfifo(pipe)
        writer = threading.Thread(target=pipe.write_bytes, args=(data,))
        writer.start()
        try:
            self.assertEqual(self.invoke("import", "--archive", str(pipe), "--sha256", digest, custom=False,
                                         project=self.destination), 0, self.progress.getvalue())
        finally:
            writer.join(timeout=30)
        self.assertIn("port = 8818", (self.destination / "config/luntu.ini").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(SystemExit, "2"), redirect_stderr(io.StringIO()):
            cli.main(["--project-dir", str(self.project), "import", "--sha256", "abc"])

    # Restore keeps the archived settings files unchanged.
    def test_restore_edits_single_settings_lines(self):
        text = "# Keep this comment.\n[openwebui]\n# Port comment\nport = 8818\n"
        self.settings.write_text(text, encoding="utf-8")
        self.cli_settings.write_text("[launcher]\nnamespace = v2\n", encoding="utf-8")
        self.images = image_payload([*transfer.image_names("loaf-v2"), luntu.image_name("loaf-v2")])
        self.assertEqual(self.invoke("export", "config", "--namespace", "v2"), 0, self.progress.getvalue())

        self.assertEqual(self.invoke("import", "--namespace", "v2", project=self.destination), 0, self.progress.getvalue())
        self.assertEqual((self.destination / "config/luntu.ini").read_text(encoding="utf-8"), text)
        self.assertEqual((self.destination / "config/cli.ini").read_text(encoding="utf-8"),
                         "[launcher]\nnamespace = v2\n")
        self.assertEqual(config.load(self.destination / "config").namespace_name, "v2")

    # Restore layers database settings over the archived seed without editing the recovered files.
    def test_restore_preflight_uses_the_archived_seed_and_database(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            defaults, recovered = (root / name for name in ("defaults", "recovered"))
            for directory in (defaults, recovered):
                directory.mkdir()
            (defaults / "luntu.ini").write_text("[openwebui]\nport = 3000\n")
            (recovered / "luntu.ini").write_text("[openwebui]\nport = 8818\n")
            stored = {"openwebui.auth": "false", "launcher.namespace": "database"}
            settings = transfer.stage_configuration(recovered, (defaults,), self.destination, "", stored)
            self.assertEqual(settings.port, 8818)
            self.assertFalse(settings.auth)
            # The namespace is a file setting and the stored value is ignored.
            self.assertEqual(settings.namespace_name, "")
            settings = transfer.stage_configuration(recovered, (defaults,), self.destination, "", None, system=True)
            self.assertEqual(settings.port, 8818)

    # The web-search image is optional, and restore disables it in the archived settings snapshot.
    def test_web_search_image_is_optional_and_restore_disables_it(self):
        self.assertIn(f"{transfer.websearch.IMAGE}:latest",
                      transfer.image_names("loaf", include_web_search=True))
        with TemporaryDirectory() as folder:
            recovered = Path(folder)
            text = "[searxng]\nenabled = true\n"
            (recovered / "luntu.ini").write_text(text, encoding="utf-8")
            stored = {"searxng.enabled": "true"}
            settings = transfer.stage_configuration(recovered, (), self.destination / "config", "loaf", stored,
                                                    disable_web_search=True)
            self.assertFalse(settings.web_search_enabled)
            self.assertEqual(stored["searxng.enabled"], "false")
            self.assertEqual((recovered / "luntu.ini").read_text(encoding="utf-8"), text)

    # The config type archives the CLI and seed settings beside the model lists; a restore brings them back.
    def test_config_type_carries_the_local_settings_and_model_lists(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "config"
            config_dir.mkdir()
            files = {"luntu.ini": "[openwebui]\nport = 3100\n", "cli.ini": "[launcher]\nnamespace = v2\n",
                     "models.ini": "[models.chat.a]\n"}
            for name, text in files.items():
                (config_dir / name).write_text(text, encoding="utf-8")
            archive = root / "config.tar"
            transfer.archive_config(config_dir, archive)
            with tarfile.open(archive) as saved:
                self.assertEqual(saved.getnames(), [f"config/{name}" for name in sorted(files)])
            transfer.stage_files(archive, root / "restore", "config")
            for name, text in files.items():
                self.assertEqual((root / "restore/config" / name).read_text(encoding="utf-8"), text)

    # A restore pins the terminal and MCPO switches in the archived settings snapshot and keeps the files.
    def test_restore_pins_values_in_the_local_file_that_sets_them(self):
        with TemporaryDirectory() as folder:
            recovered = Path(folder)
            text = "[mcpo]\nenabled = true\n[searxng]\nenabled = true\n"
            (recovered / "luntu.ini").write_text(text, encoding="utf-8")
            (recovered / "cli.ini").write_text("[launcher]\nnamespace = old\n", encoding="utf-8")
            stored = {"mcpo.enabled": "true", "searxng.enabled": "true"}
            settings = transfer.stage_configuration(recovered, (), self.destination / "config", "new", stored,
                                                    disable_mcpo=True, disable_web_search=True)
            self.assertEqual((settings.namespace_name, settings.mcpo_enabled, settings.web_search_enabled),
                             ("old", False, False))
            self.assertEqual((stored["mcpo.enabled"], stored["searxng.enabled"]), ("false", "false"))
            self.assertEqual((recovered / "luntu.ini").read_text(encoding="utf-8"), text)
            self.assertEqual((recovered / "cli.ini").read_text(encoding="utf-8"),
                             "[launcher]\nnamespace = old\n")

    # The installers type carries the test wheel cache for both checkout and release layouts.
    def test_installers_type_carries_the_test_wheel_cache(self):
        names = ("aiohttp-3.11.16-py3-none-any.whl", "httpx-0.28.1-py3-none-any.whl",
                 "open_terminal-0.17.20-py3-none-any.whl")
        # A checkout and a portable project keep generated data under data/, the system deployment under dist/.
        for channel, cache in (("checkout", "data/install-cache"), ("portable", "data/install-cache"),
                               ("system", "dist/install-cache")):
            with self.subTest(channel=channel), TemporaryDirectory() as folder, patch.object(
                    transfer.assets, "system_directories",
                    return_value=(Path("/etc/loaf"), Path(folder if channel == "system" else "/var/lib/loaf"))):
                project = Path(folder)
                checkout = channel == "checkout"
                if checkout:
                    (project / "python-package").mkdir()
                    (project / "python-package/pyproject.toml").write_text("")
                requirements = project / "python-package/tests/requirements.txt"
                requirements.parent.mkdir(parents=True, exist_ok=True)
                requirements.write_text("aiohttp==3.11.16\nhttpx==0.28.1\nopen-terminal==0.17.20\n", encoding="utf-8")
                wheels = project / cache / "wheels"
                wheels.mkdir(parents=True)
                for name in (*names, ".loaf-test-wheel-cache.json"):
                    (wheels / name).write_bytes(b"cached")

                archive = project / "installers.tar"
                with patch("loaf.transfer.toolkit_files", return_value=[]):
                    transfer.archive_installers(project, archive, prepare_wheels=False)
                with tarfile.open(archive) as saved:
                    members = set(saved.getnames())
                for name in names:
                    self.assertIn(f"install-cache/wheels/{name}", members)
                self.assertIn("install-cache/wheels/.loaf-test-wheel-cache.json", members)
                self.assertIn("install-cache/tests/requirements.txt", members)

                # Staging recovers the same wheels and requirements from the archive.
                staged = project / "staged"
                transfer.stage_files(archive, staged, "install-cache")
                for name in names:
                    self.assertTrue((staged / "install-cache/wheels" / name).is_file())
                self.assertTrue((staged / "install-cache/tests/requirements.txt").is_file())

    # Dry runs surface the same missing-type, checkout and project errors without changing anything.
    def test_dry_runs_report_the_errors_of_a_real_run(self):
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        self.assertEqual(self.invoke("import", "terminals", "--dry-run", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 1)
        self.assertIn("does not contain chats, terminals", self.progress.getvalue())

        # A source backup requires a Git checkout; a missing project is reported.
        self.destination.mkdir()
        self.assertEqual(self.invoke("export", "source", "--dry-run", project=self.destination), 1)
        self.assertIn("The source type needs a Git checkout", self.progress.getvalue())
        self.assertEqual(self.invoke("import", "--dry-run", custom=False, project=self.root / "empty"), 1)
        self.assertIn("No export found", self.progress.getvalue())
        # A mistyped project directory is reported, not created.
        self.assertEqual(self.invoke("import", custom=False, project=self.root / "typo"), 1)
        self.assertIn("No export found", self.progress.getvalue())
        self.assertFalse((self.root / "typo").exists())
        # With a backup, restore creates the missing project directory.
        new_project = self.root / "new project"
        self.assertEqual(self.invoke("import", "config", "--archive", str(self.bundle), custom=False,
                                     project=new_project), 0, self.progress.getvalue())
        self.assertTrue((new_project / "config/luntu.ini").is_file())

    # A restore without a settings database defers secrets to Luntu's first start.
    def test_restore_without_a_database_defers_secrets_to_the_first_start(self):
        self.settings.write_text("[open_terminal]\nenabled = true\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        next_line = self.output.getvalue().split("\nNext step\n", 1)[1].splitlines()[0]
        self.assertTrue(next_line.endswith(" run"), next_line)
        self.assertNotIn("terminal-server-key", self.output.getvalue())

    # A release download folder with checksummed files is not mistaken for a backup bundle.
    def test_a_release_download_folder_is_no_backup_folder(self):
        # A release download holds loaf and the release's SHA256SUMS, but no archive that begins with loaf.json.
        download = self.root / "release download"
        project = download / "loaf-project"
        project.mkdir(parents=True)
        shutil.copyfile(self.executable, download / "loaf")
        source = download / "loaf-v0.5.0-source.tar.gz"
        with tarfile.open(source, "w:gz") as archive:
            entry = tarfile.TarInfo("loaf-v0.5.0")
            entry.type = tarfile.DIRTYPE
            archive.addfile(entry)
        (download / transfer.CHECKSUMS).write_text("".join(
            f"{'0' * 64}  {name}\n" for name in ("loaf", "LICENSE.txt", "loaf_0.5.0_all.deb", source.name)))
        self.assertFalse(transfer.is_bundle(download))

        # Setup in such a folder proceeds normally and never offers a restore.
        with patch.dict(os.environ, LOAF_RELEASE_EXECUTABLE=str(download / "loaf")):
            self.assertIsNone(transfer.find_bundle(project, None))
            with (patch.object(setup, "bundled_release", return_value=download / "runtime"),
                  patch.object(setup, "prepare_configuration") as prepared):
                self.assertEqual(self.invoke("setup", custom=False, project=project), 0, self.progress.getvalue())
        prepared.assert_called_once()
        self.assertNotIn("restore", self.output.getvalue())

    # An old backup folder with SHA256SUMS is adopted and moves its checksums with it.
    def test_a_backup_folder_from_before_0_5_0_moves_with_its_checksums(self):
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        folder, before = self.copied_bundle("older backup")
        (folder / transfer.CHECKSUMS).write_text(f"{'0' * 64}  loaf\n{'0' * 64}  {self.archive.name}\n")
        self.assertTrue(transfer.is_bundle(folder))
        moved = transfer.adopt_bundle(folder)
        self.assertEqual(sorted(path.name for path in moved.iterdir()),
                         sorted([transfer.LAUNCHER, transfer.CHECKSUMS, self.archive.name]))
        self.assertEqual((folder / "loaf").read_bytes(), before["loaf"])

    # Restore aliases map to archive types, and plus or minus prefixes adjust the selection.
    def test_restore_aliases_select_the_types_that_the_archive_contains(self):
        self.assertEqual(self.invoke("export", "config", "chats"), 0, self.progress.getvalue())
        archive = transfer.open_archive(self.bundle)
        self.assertEqual(transfer.requested_types(archive, ("volumes",)), ("chats",))
        self.assertEqual(transfer.requested_types(archive, ("project",)), ("config",))
        self.assertEqual(transfer.requested_types(archive, ("-volumes",)), ("config",))
        self.assertEqual(transfer.requested_types(archive, ("-chats", "+volumes")), ("config", "chats"))

        # Types absent from the archive are refused with a precise message.
        for types, message in ((("terminals",), "does not contain terminal"), (("models",), "does not contain models"),
                               (("installers",), "does not contain installers")):
            with self.subTest(types=types), self.assertRaisesRegex(transfer.TransferError, message):
                transfer.requested_types(archive, types)
        self.assertEqual(self.invoke("import", "volumes", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        self.assertIn("  Contents    chats\n", self.output.getvalue())

    # Restore rejects populated target volumes before it even reads the archive.
    def test_restore_checks_docker_before_it_reads_the_archive(self):
        self.assertEqual(self.invoke("export", "config", "chats"), 0, self.progress.getvalue())
        webui = next(name for name, role in transfer.volume_names(config.DEPLOYMENT).items() if role == "chats")
        self.volumes[webui] = {"Name": webui, "Labels": {}, "Driver": "local", "Options": None}
        self.populated.add(webui)

        # Reading the archive here would prove the order wrong.
        with patch.object(transfer, "unpack", side_effect=AssertionError("read the archive")) as unpack:
            self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False,
                                         project=self.destination), 1)
        unpack.assert_not_called()
        self.assertIn(f"Import needs a new or empty {webui} volume, but it holds data", self.progress.getvalue())
        self.assertNotIn("--namespace", self.progress.getvalue())
        self.assertFalse((self.destination / "config").exists())

    # Missing toolkit packages only warn and leave the rest of the backup intact.
    def test_missing_toolkit_packages_only_warn(self):
        with patch("loaf.transfer.toolkit_files", side_effect=setup.SetupError("packages are missing")):
            options = ["--project-dir", str(self.project), "export", "installers", "--backup-dir", str(self.backup_dir), "--yes"]
            with (patch("loaf.transfer.prepare_python_wheels", side_effect=self.export_wheels),
                  redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as progress):
                self.assertEqual(cli.main(options), 0, progress.getvalue())

        warning = progress.getvalue()
        self.assertIn("holds no NVIDIA Container Toolkit packages: packages are missing", warning)
        for command in ("loaf setup\n", "loaf setup toolkit\n", "apt-get download nvidia-container-toolkit"):
            self.assertIn(command, warning)
        with tarfile.open(fileobj=io.BytesIO(read_members(self.archive)["installers.tar"])) as installers:
            self.assertFalse([name for name in installers.getnames() if "/deb/nvidia/" in name])

    # A backup that stopped services names the command that resumes serving.
    def test_backup_names_the_command_that_resumes_serving(self):
        self.assertEqual(self.invoke("export", "config", "chats"), 0, self.progress.getvalue())
        output = self.output.getvalue()
        self.assertIn("\nResume serving\n  The export stopped every service.\n", output)
        self.assertIn("Handle the export folder securely", output)
        self.assertLess(output.index("Handle the export folder securely"), output.index("Resume serving"))
        self.assertTrue(output.rstrip().endswith(" run all"))

        # A backup that touched no service omits the resume hint.
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        self.assertNotIn("Resume serving", self.output.getvalue())
        self.assertIn("Handle the export folder securely", self.output.getvalue())

    # The installers type carries the cached Python runtime but not partial downloads.
    def test_installers_carry_the_cached_python_runtime(self):
        runtime = setup.data_path(self.project, setup.PYTHON_RUNTIME_DIR) / "cpython-runtime.tar.gz"
        runtime.parent.mkdir(parents=True)
        runtime.write_bytes(b"checked runtime download")
        (runtime.parent / ".loaf-download-partial").write_bytes(b"partial")

        self.assertEqual(self.invoke("export", "installers"), 0, self.progress.getvalue())
        with tarfile.open(fileobj=io.BytesIO(read_members(self.archive)["installers.tar"])) as installers:
            names = installers.getnames()
        self.assertIn(self.archived_installer(runtime), names)
        self.assertFalse([name for name in names if ".loaf-download-" in name])

    # Changed, old or newer archives fail before Docker or the project is touched.
    # BAK-1: loaf.json stays readable, everything else needs the export password.
    @optional("extended")
    def test_encrypted_exports_open_only_with_their_password(self):
        cheap(self)
        # Small blocks, so that damage can lie behind the first one, which tells whether the password is right.
        blocks = patch.multiple(exportcrypt, BLOCK=256, FRAME=4 + 256 + exportcrypt.TAG)
        blocks.start()
        self.addCleanup(blocks.stop)
        self.addCleanup(transfer._KEYS.clear)

        def own(password):
            return patch("loaf.luntu.export_passwords", return_value=saved_passwords(password))

        def attempt(code, *arguments, password=None, typed=None):
            transfer._KEYS.clear()
            self.docker_calls.clear()
            with own(password), patch("loaf.cli.getpass", side_effect=typed or []) as asked, \
                    patch("loaf.cli.can_ask_password", return_value=typed is not None):
                self.assertEqual(self.invoke(*arguments, "--archive", str(self.bundle), custom=False,
                                             project=self.destination), code, self.progress.getvalue())
            return asked.call_count

        with own(None):
            self.assertEqual(self.invoke("export", "project", "images", "--encrypt"), 1)
        self.assertIn("no export password yet", self.progress.getvalue())
        with own("the-password"):
            self.assertEqual(self.invoke("export", "project", "images", "--encrypt"), 0, self.progress.getvalue())
        self.assertIn("nobody can open the export", self.output.getvalue())
        self.assertNotIn("the-password", self.output.getvalue() + self.progress.getvalue())
        original = self.archive.read_bytes()
        manifest = transfer.read_manifest(self.archive, transfer.ARCHIVE_VERSION)
        self.assertEqual((manifest["version"], manifest["encryption"]["luntu"]), (config.ENCRYPTED_ARCHIVE_VERSION, False))

        # This deployment's own password opens it; without one loaf asks, at most three times.
        self.assertEqual(attempt(0, "export", "--verify", password="the-password"), 0)
        self.assertIn("Encrypted", self.output.getvalue())
        self.assertEqual(attempt(0, "export", "--verify", password="other", typed=["wrong", "the-password"]), 2)
        self.assertEqual(attempt(1, "import", typed=["a", "b", "c", "the-password"]), 3)
        self.assertEqual(attempt(1, "import"), 0)
        self.assertIn("add --password-stdin", self.progress.getvalue())
        self.assertFalse((self.destination / "config").exists())

        # Changed contents, a changed loaf.json and a shortened file change nothing here.
        damaged = bytearray(original)
        damaged[-100] ^= 1
        for content, message in ((bytes(damaged), "truncated or damaged"), (original[:-50], "truncated or damaged")):
            self.archive.write_bytes(content)
            attempt(1, "import", password="the-password")
            self.assertIn(message, self.progress.getvalue())
            self.assertFalse((self.destination / "config").exists())
        data = transfer.zlib.decompressobj(wbits=31)
        plain = data.decompress(original) + data.flush()
        self.archive.write_bytes(gzip.compress(plain.replace(b"\n}", b" }", 1), 1) + data.unused_data)
        self.assertEqual(attempt(1, "import", password="the-password", typed=["x", "y", "z"]), 3)
        self.archive.write_bytes(original)
        attempt(0, "import", password="the-password")
        self.assertTrue((self.destination / "config").exists())

    def test_an_entered_password_encrypts_one_export(self):
        cheap(self)
        self.addCleanup(transfer._KEYS.clear)
        password = "Entered-Password-1"

        def export(typed, *options):
            with patch("loaf.luntu.export_passwords", side_effect=AssertionError("the saved password")), \
                    patch("sys.stdin", io.StringIO(typed)):
                return self.invoke("export", "project", "--password-stdin", *options)

        # A password that breaks the rule, or none, saves nothing.
        for typed, message in (("short\n", "12 to 256 characters"), ("", "12 to 256 characters"),
                               ("onlylowercaseletters\n", "at least three of")):
            self.assertEqual(export(typed), 1)
            self.assertIn(message, self.progress.getvalue())
            self.assertFalse(self.archive.exists())
        self.assertEqual(export("", "--dry-run"), 0, self.progress.getvalue())
        self.assertIn("The entered password encrypts everything but loaf.json", self.output.getvalue())
        self.assertEqual(export(password + "\n"), 0, self.progress.getvalue())
        self.assertIn("loaf does not keep the entered password", self.output.getvalue())
        self.assertNotIn(password, self.output.getvalue() + self.progress.getvalue())
        transfer._KEYS.clear()
        with patch("sys.stdin", io.StringIO(password + "\n")):
            self.assertEqual(self.invoke("import", "--password-stdin", "--archive", str(self.bundle), custom=False,
                                         project=self.destination), 0, self.progress.getvalue())
        self.assertTrue((self.destination / "config").exists())

    def test_a_terminal_asks_twice_for_the_password_of_an_export(self):
        cheap(self)
        self.addCleanup(transfer._KEYS.clear)
        for answers, code in ((["Entered-Password-1", "Entered-Password-2"], 1), (["Entered-Password-1"] * 2, 0)):
            with patch("loaf.cli.getpass", side_effect=answers) as asked:
                self.assertEqual(self.invoke("export", "project", "--password-stdin", terminal=True), code, self.progress.getvalue())
            self.assertEqual(asked.call_count, 2)
            self.assertEqual("The two passwords differ" in self.progress.getvalue(), code == 1)
        self.assertTrue(transfer.unlock(transfer.open_archive(self.archive), "Entered-Password-1"))

    # BAK-4: what an export is for names its types; services that are off and a missing checkout leave theirs out.
    def test_the_purposes_of_an_export_name_its_types(self):
        everything = {"mcpo_available": True, "insight_available": True, "training_available": True}
        transferred = transfer.expand_types(["transfer"], **everything)
        local = transfer.expand_types(["local"], **everything)
        self.assertEqual(transferred, ("source", "installers", "images", "models", "models-research", "datasets-hub"))
        self.assertEqual(local, ("config", "datasets-own", "chats", "terminals", "tools", "models-training", "accounts", "projects",
                                 "telemetry"))
        whole = transfer.expand_types(["backup"], **everything)
        self.assertEqual(set(whole), set(transfer.TYPES) - {"datasets-sources", "secrets"})
        # Each part is either fetched again or made here.
        self.assertEqual(sorted((*transferred, *local)), sorted(whole))
        self.assertEqual(transfer.expand_types(["backup"], terminal_available=False, source_available=False),
                         ("config", "installers", "images", "models", "models-research", "chats", "accounts", "projects"))
        self.assertEqual(transfer.expand_types(["source"], source_available=False), ("source",))
        self.assertEqual(transfer.expand_types(["transfer", "-images"], source_available=False),
                         ("installers", "models", "models-research"))
        # An import takes what the archive holds of them.
        archive = transfer.Archive("x", {"items": [{"type": kind, "members": []} for kind in ("config", "models", "chats")]})
        self.assertEqual(transfer.requested_types(archive, ["local"]), ("config", "chats"))
        self.assertEqual(transfer.requested_types(archive, ["transfer"]), ("models",))
        self.assertEqual(transfer.requested_types(archive, ["backup"]), ("config", "models", "chats"))

    def test_the_luntu_password_opens_exports_whose_password_comes_from_it(self):
        cheap(self)
        self.addCleanup(transfer._KEYS.clear)
        with patch("loaf.luntu.export_passwords", return_value=saved_passwords(exportcrypt.from_luntu_password("Luntu-Password-1"))):
            self.assertEqual(self.invoke("export", "project", "--encrypt"), 0, self.progress.getvalue())
        archive = transfer.open_archive(self.archive)
        self.assertFalse(transfer.unlock(archive, "Luntu-Password-2"))
        # What the export shows to write down opens it like any entered password.
        self.assertTrue(transfer.unlock(archive, exportcrypt.from_luntu_password("Luntu-Password-1")))
        transfer._KEYS.clear()
        self.assertTrue(transfer.unlock(archive, "Luntu-Password-1"))
        transfer.verify_backup(archive, config.DEPLOYMENT)
        # A pipe is read once: the password is tried on the block that the import reads next.
        with self.archive.open("rb") as raw:
            transfer._KEYS.clear()
            head = transfer.read_head(raw, 5, "pipe")
            piped = transfer.Archive(transfer.STDIN, head.manifest, stream=transfer.ArchiveStream(transfer.HashingReader(raw), head))
            self.assertFalse(transfer.unlock(piped, "wrong"))
            self.assertTrue(transfer.unlock(piped, "Luntu-Password-1"))
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                transfer.verify_backup(piped, config.DEPLOYMENT)

    # Issue 35: an export that an earlier export password encrypted opens without a question while that password is kept.
    def test_a_former_export_password_opens_its_exports(self):
        cheap(self)
        self.addCleanup(transfer._KEYS.clear)
        with patch("loaf.luntu.export_passwords", return_value=saved_passwords("Old-Password-1")):
            self.assertEqual(self.invoke("export", "project", "--encrypt"), 0, self.progress.getvalue())
        archive = transfer.open_archive(self.archive)
        self.assertEqual([transfer.fits(archive, value) for value in ("New-Password-1", "Old-Password-1")], [False, True])
        # An export password from a Luntu password is tried only on exports that came from one.
        with patch.object(transfer, "_fitting_keys", side_effect=AssertionError("tried")):
            self.assertFalse(transfer.fits(archive, exportcrypt.from_luntu_password("Luntu-Password-1")))
        self.assertFalse(transfer.unlocked(archive))
        with patch("loaf.luntu.export_passwords", return_value=saved_passwords("New-Password-1", "Old-Password-1")):
            self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False), 0, self.progress.getvalue())
        self.assertIn("former export password export-password-20261201", self.progress.getvalue())
        self.assertTrue(transfer.unlocked(archive))
        transfer.forget_keys()
        self.assertFalse(transfer.unlocked(archive))

    # An export names the command that shows its saved password and never prints the password, also on a terminal.
    def test_an_export_names_the_command_for_its_password(self):
        cheap(self)
        self.addCleanup(transfer._KEYS.clear)
        password = exportcrypt.from_luntu_password("Luntu-Password-1")
        with patch("loaf.luntu.export_passwords", return_value=saved_passwords(password)):
            for options, named in (((), False), (("--encrypt",), True)):
                self.assertEqual(self.invoke("export", "project", *options, terminal=True), 0, self.progress.getvalue())
                shown = self.output.getvalue() + self.progress.getvalue()
                self.assertEqual("Show it with: " in shown and "secrets -v" in shown, named, shown)
                self.assertNotIn(password, shown)

    def test_changed_old_or_newer_archives_fail_before_any_change(self):
        self.assertEqual(self.invoke("export", "project", "images"), 0, self.progress.getvalue())
        members = read_members(self.archive)
        original = self.archive.read_bytes()

        # Restore must fail with the message and leave the destination untouched.
        def attempt(message):
            self.docker_calls.clear()
            self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False,
                                         project=self.destination), 1)
            self.assertIn(message, self.progress.getvalue())
            self.assertEqual([call for call in self.docker_calls if call[:2] != ["docker", "compose"]], [])
            self.assertFalse((self.destination / "config").exists())

        # Extra bytes and the same size with wrong contents both fail verification.
        write_archive(self.archive, [(name, data + b"x" if name == "images.tar" else data)
                                     for name, data in members.items()])
        attempt("Size mismatch for images.tar")
        manifest = json.loads(members[transfer.MANIFEST])
        write_archive(self.archive, [(name, b"0" * len(data) if name == "images.tar" else data)
                                     for name, data in members.items()])
        attempt("SHA-256 verification failed for images.tar")
        # loaf.json's member hashes decide: the same members compressed anew still verify.
        write_archive(self.archive, members.items())
        self.assertEqual(self.invoke("export", "--verify", "--archive", str(self.bundle), custom=False), 0,
                         self.progress.getvalue())

        # A truncated archive is detected before it is read.
        self.archive.write_bytes(original[:len(original) // 2])
        attempt(f"{self.archive.name} is truncated or damaged")
        self.archive.write_bytes(original)

        # Another launcher only gets a warning: the running loaf restores the archive.
        (self.bundle / "loaf").write_bytes(self.executable.read_bytes() + b"changed")
        self.assertEqual(self.invoke("export", "--verify", "--archive", str(self.bundle), custom=False), 0)
        self.assertIn(f"differs from the launcher that {transfer.MANIFEST} records", self.progress.getvalue())
        self.assertIn(f"  Status  Hash differs from {transfer.MANIFEST}", self.output.getvalue())
        shutil.copyfile(self.executable, self.bundle / "loaf")
        self.assertEqual(self.invoke("export", "--verify", "--archive", str(self.bundle), custom=False), 0)
        self.assertIn(f"  Status  Hash matches {transfer.MANIFEST}", self.output.getvalue())

        # Malformed standalone archives are rejected by their manifest.
        loose = self.root / "loose.tar.gz"
        for name, data, message in (
            ("old format", [("project.tar", b""), ("sha256.json", b"{}")], "does not begin with loaf.json"),
            ("older format", [(transfer.MANIFEST, json.dumps({**manifest, "version": 5}).encode())],
             "uses archive format 5"),
            ("newer format", [(transfer.MANIFEST, json.dumps({**manifest, "version": 9}).encode())],
             "uses archive format 9"),
            ("unknown encryption", [(transfer.MANIFEST, json.dumps({**manifest, "version": 8, "encryption": {"cipher": "x"}}).encode())],
             "uses an encryption that this loaf does not read"),
            ("unknown type", [(transfer.MANIFEST, json.dumps({**manifest, "items": [
                {"type": "notes", "members": [{"path": "notes.tar", "size": 0, "sha256": "0" * 64}]}]}).encode())],
             "unexpected item 'notes'"),
            ("terminals without chats", [(transfer.MANIFEST, json.dumps({**manifest, "items": [
                {"type": "terminals", "members": [{"path": transfer.TERMINAL_VOLUME, "size": 0, "sha256": "0" * 64}]}]}).encode())],
             "terminals without chats"),
        ):
            with self.subTest(name):
                write_archive(loose, data)
                self.assertEqual(self.invoke("import", "--archive", str(loose), custom=False,
                                             project=self.destination), 1)
                self.assertIn(message, self.progress.getvalue())

        # The settings cannot lower the oldest accepted format below this release's format.
        self.assertEqual(config.convert("transfer", "archive_version_min", "5"), ("archive_version_min", transfer.ARCHIVE_VERSION))
        self.settings.write_text("[transfer]\narchive_version_min = 99\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.invoke("import", "--archive", str(self.bundle), custom=False)
        self.assertIn("expected an archive format up to 7", self.progress.getvalue())

    # Copy the backup folder under another name, as transfer media often renames it.
    def copied_bundle(self, name):
        """Copy the backup folder under another name, as transfer media often renames it."""
        folder = (self.root / name).resolve()
        shutil.copytree(self.bundle, folder)
        return folder, {path.name: path.read_bytes() for path in folder.iterdir()}

    # Setup in a copied backup folder moves the bundle aside and makes the folder the project.
    def test_setup_and_restore_inside_a_backup_folder_make_it_the_project(self):
        self.assertEqual(self.invoke("export", "project"), 0, self.progress.getvalue())
        folder, before = self.copied_bundle("copied backup")
        moved = folder / "data/exports" / self.bundle.name

        # Run as if the copied folder were both the cwd and the release root.
        with (
            patch.object(Path, "cwd", return_value=folder),
            patch.object(setup, "bundled_release", return_value=folder / "runtime"),
            patch.object(setup, "prepare_configuration") as prepared,
            patch.object(setup, "prepare_docker") as docker,
            patch.object(setup, "install_toolkit") as toolkit,
            patch.object(setup, "nvidia_runtime_missing", return_value=False),
            patch("loaf.cli.assets.system_deployment_installed", return_value=False),
        ):
            for arguments in (("status",), (None,)):
                with self.subTest(arguments=arguments):
                    self.assertEqual(self.invoke(*arguments, custom=False, project=None), 2)
                    hints = self.progress.getvalue()
                    self.assertIn(f"{folder} is an export folder. The typical next steps in it are:", hints)
                    for step in ("./loaf setup ", "./loaf import ", "./loaf run ", "./loaf docs transfer"):
                        self.assertIn(step, hints)
                    self.assertIn(f"cd ~/loaf && {shlex.quote(str(folder / 'loaf'))} setup", hints)
                    self.assertNotIn("--system", hints)

            # The dry run describes the move without performing it.
            self.assertEqual(self.invoke("setup", "--dry-run", custom=False, project=None), 0, self.progress.getvalue())
            self.assertIn(f"Move the export to {folder / 'data/exports'} and make {folder} the project.", self.output.getvalue())
            self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, before)

            # The real setup adopts the folder and restores config without an explicit archive.
            self.assertEqual(self.invoke("setup", custom=False, project=None), 0, self.progress.getvalue())
            self.assertIn(f"{folder} is the project now", self.progress.getvalue())
            # The project finds the moved backup as its newest one, so the hint needs no --archive.
            self.assertIn("Next: ./loaf import\nRead the guides with ./loaf docs, for example ./loaf docs transfer.\n",
                          self.output.getvalue())
            self.assertEqual(self.invoke("import", "config", custom=False, project=None), 0, self.progress.getvalue())
            self.assertIn("\nNext step\n  ./loaf run\n", self.output.getvalue())
        self.assertEqual({path.name: path.read_bytes() for path in moved.iterdir()}, before)
        self.assertTrue(transfer.is_bundle(moved))
        self.assertFalse(transfer.is_bundle(folder))
        self.assertEqual(prepared.call_args.args[0], folder / "config")
        # The backup's installers supply the host packages without downloads.
        docker.assert_called_once_with(folder, allow_downloads=False)
        toolkit.assert_called_once_with(folder, allow_downloads=False)
        self.assertEqual((setup.data_path(folder, setup.INSTALL_CACHE) / self.docker_cache.relative_to(self.cache) / "Packages").read_bytes(),
                         b"fixture package index")
        self.assertEqual((folder / "loaf").read_bytes(), self.executable.read_bytes())
        self.assertTrue(os.access(folder / "loaf", os.X_OK))
        self.assertEqual(config.load(folder / "config").port, 8818)
        self.assertFalse(list(folder.glob(".loaf-*")))
        self.assertEqual([call for call in self.docker_calls if call[:2] != ["docker", "compose"]], [])

    # A Debian restore targets the system state unless --with-project selects the cwd.
    def test_debian_restore_with_project_targets_the_current_directory(self):
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        self.destination.mkdir()
        state = self.root / "system state"
        state.mkdir()
        with (
            patch.object(Path, "cwd", return_value=self.destination),
            patch.object(assets, "debian_package", return_value=True),
            patch.object(assets, "system_directories", return_value=(assets.SYSTEM_CONFIG_DIR, state)),
        ):
            arguments = ("import", "config", "--archive", str(self.bundle))
            self.assertEqual(self.invoke(*arguments, "--dry-run", custom=False, project=None), 0)
            self.assertIn(f"Project     {state}", self.output.getvalue())

            # The project option moves the target to the current directory.
            self.assertEqual(self.invoke(*arguments, "--with-project", "--dry-run", custom=False, project=None), 0)
            self.assertIn(f"Project     {self.destination}", self.output.getvalue())
            self.assertFalse((self.destination / "config").exists())
            self.assertEqual(self.invoke(*arguments, "--with-project", custom=False, project=None), 0,
                             self.progress.getvalue())
        self.assertEqual(config.load(self.destination / "config").port, 8818)
        self.assertEqual(list(state.iterdir()), [])

    # A Debian restore with --with-project can adopt a copied backup folder as the project.
    def test_debian_restore_with_project_can_adopt_the_current_backup_folder(self):
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        folder, original = self.copied_bundle("copied backup")
        with (
            patch.object(Path, "cwd", return_value=folder),
            patch.object(assets, "debian_package", return_value=True),
            patch.object(assets, "system_deployment_installed", return_value=True),
        ):
            self.assertEqual(self.invoke("import", "--with-project", custom=False, project=None), 0,
                             self.progress.getvalue())
        self.assertEqual(config.load(folder / "config").port, 8818)
        moved = folder / "data/exports" / self.bundle.name
        self.assertEqual({path.name: path.read_bytes() for path in moved.iterdir()}, original)

    # A system restore group-shares files and leaves existing secret files untouched.
    def test_system_restore_shares_files_with_the_group_and_keeps_secrets(self):
        self.add_terminal_volume()
        self.settings.write_text("[openwebui]\nport = 8818\n[open_terminal]\nenabled = true\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "config", "installers", "terminals"), 0, self.progress.getvalue())
        system, state = self.root / "etc loaf", self.root / "var lib loaf"
        system.mkdir()
        state.mkdir()
        legacy = system / "secrets/terminal-server.secret"
        legacy.parent.mkdir()
        previous = b"existing-system-terminal-key-0123456789\n"
        legacy.write_bytes(previous)
        self.volumes.clear()

        with (
            patch.dict(os.environ, {"LOAF_SYSTEM_CONFIG_DIR": str(system)}),
            patch.object(assets, "system_directories", return_value=(system, state)),
        ):
            self.assertEqual(self.invoke("import", "--system", "--archive", str(self.bundle), custom=False,
                                         project=None), 0, self.progress.getvalue())

        # Report the mode and group that a path received.
        def access(path):
            return stat.S_IMODE(path.stat().st_mode), path.stat().st_gid

        # Settings and installers are readable by the deployment directories' group.
        self.assertEqual(access(system / "luntu.ini"), (0o640, system.stat().st_gid))
        self.assertEqual(access(system / "models"), (0o750, system.stat().st_gid))
        self.assertEqual(access(system / "models/blue.model"), (0o640, system.stat().st_gid))
        wheel = state / setup.INSTALL_CACHE / self.launcher_wheel.relative_to(self.cache)
        self.assertEqual(access(wheel), (0o640, state.stat().st_gid))
        self.assertEqual(access(state / setup.INSTALL_CACHE), (0o750, state.stat().st_gid))
        # Existing secrets and old key files stay untouched; restore writes no secret file.
        settings = config.load(system)
        self.assertEqual((settings.port, settings.terminal_server_enabled), (8818, True))
        self.assertEqual(legacy.read_bytes(), previous)
        self.assertFalse((system / "terminal-server.secret.old").exists())
        self.assertIn("\nNext step\n  ", self.output.getvalue())
        self.assertIn("--system run", self.output.getvalue())

    # An old secret_file setting is ignored: it neither protects nor redirects a configuration file.
    def test_a_restored_settings_file_never_replaces_the_terminal_key(self):
        self.settings.write_text("[open_terminal]\nsecret_file = config/models/blue.model\n"
                                 "[openwebui]\nport = 8818\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        secret = self.destination / "config/secrets/terminal-server.secret"
        secret.parent.mkdir(parents=True)
        secret.write_bytes(KEY)
        model = self.destination / "config/models/blue.model"
        model.parent.mkdir(parents=True)
        model.write_text("old\n", encoding="utf-8")
        self.assertEqual(self.invoke("import", "--archive", str(self.bundle), custom=False, project=self.destination),
                         0, self.progress.getvalue())
        self.assertEqual(model.read_text(encoding="utf-8"), "FROM model\n")
        self.assertEqual(secret.read_bytes(), KEY)
        self.assertEqual(config.load(self.destination / "config").port, 8818)

    # Setup in a versioned backup folder points restore at the specific archive.
    def test_setup_in_a_versioned_backup_folder_names_the_archive_to_restore(self):
        self.cli_settings.write_text("[launcher]\nnamespace = v2\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "config", "--namespace", "v2"), 0, self.progress.getvalue())
        self.bundle, = self.backup_dir.iterdir()
        folder, _ = self.copied_bundle("versioned backup")
        moved = folder / "data/exports" / self.bundle.name

        with (
            patch.object(Path, "cwd", return_value=folder),
            patch.object(setup, "bundled_release", return_value=folder / "runtime"),
            patch.object(setup, "prepare_configuration"),
            patch("loaf.cli.assets.system_deployment_installed", return_value=False),
        ):
            self.assertEqual(self.invoke("setup", custom=False, project=None), 0, self.progress.getvalue())
            # The default settings select unversioned backups, so a plain restore would not find this one.
            self.assertIn(f"Next: ./loaf import --archive {shlex.quote(str(moved))}\n", self.output.getvalue())
            self.assertEqual(self.invoke("import", "--archive", str(moved), custom=False, project=None), 0,
                             self.progress.getvalue())
        self.assertIn("\nNext step\n  ./loaf run\n", self.output.getvalue())
        self.assertEqual(config.load(folder / "config").namespace_name, "v2")

    # Restoring inside a backup folder either adopts it or refuses without changing it.
    def test_restore_inside_a_backup_folder_restores_into_it_or_changes_nothing(self):
        self.assertEqual(self.invoke("export", "project"), 0, self.progress.getvalue())
        blocked, before = self.copied_bundle("blocked backup")
        (blocked / "data/exports" / self.bundle.name).mkdir(parents=True)
        with patch.object(Path, "cwd", return_value=blocked):
            self.assertEqual(self.invoke("import", custom=False, project=None), 1)
        self.assertIn("which already exists", self.progress.getvalue())
        self.assertEqual({path.name for path in blocked.iterdir()} - {".run.lock"}, {*before, "data"})
        self.assertEqual({path.name: path.read_bytes() for path in blocked.iterdir() if path.is_file()
                          and path.name != ".run.lock"}, before)

        if os.geteuid():
            # Read-only transfer media cannot become the project.
            media, before = self.copied_bundle("read-only backup")
            media.chmod(0o555)
            self.addCleanup(media.chmod, 0o755)
            self.assertEqual(self.invoke("import", custom=False, project=media), 1)
            self.assertIn("Copy the folder to a writable location, or run its loaf from the project directory",
                          self.progress.getvalue())
            self.assertEqual({path.name: path.read_bytes() for path in media.iterdir()}, before)

        folder, before = self.copied_bundle("restored backup")
        moved = folder / "data/exports" / self.bundle.name
        with patch("loaf.cli.assets.system_deployment_installed", return_value=True):
            with patch.object(Path, "cwd", return_value=folder):
                for command in ("setup", "import"):
                    self.assertEqual(self.invoke(command, custom=False, project=None), 2)
            self.assertIn(cli.system_restore_hint(folder), self.progress.getvalue())
            self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, before)
            self.assertEqual(self.invoke("import", "--dry-run", custom=False, project=folder), 0)
            self.assertIn(f"--system import --archive {shlex.quote(str(folder))}", self.output.getvalue())
            self.assertEqual(self.invoke("import", custom=False, project=folder), 0, self.progress.getvalue())
        output = self.output.getvalue()
        # Run from elsewhere, the follow-up names the project; the system hint names the moved backup.
        self.assertIn(f"\nNext step\n  {shlex.join(cli.project_command(folder, None, None))} run\n", output)
        self.assertIn(cli.system_restore_hint(moved), output)
        self.assertFalse((folder / "loaf").exists())
        self.assertEqual({path.name: path.read_bytes() for path in moved.iterdir()}, before)
        self.assertEqual(config.load(folder / "config").port, 8818)
        self.assertEqual((setup.data_path(folder, setup.INSTALL_CACHE) / self.toolkit.relative_to(self.cache)).read_bytes(), b"fixture deb")
        self.assertIn(f"  Archive     {moved / self.archive.name}\n", output)
        self.assertIn("  Contents    config, installers\n", output)

    # Source restore replaces archived files and links but keeps unrelated local files.
    def test_source_restore_replaces_archived_files_and_keeps_other_files(self):
        self.assertEqual(self.invoke("export", "source"), 0, self.progress.getvalue())
        self.destination.mkdir()
        (self.destination / "compose.yml").write_text("old\n", encoding="utf-8")
        (self.destination / "notes.txt").write_text("local notes\n", encoding="utf-8")
        (self.destination / "docs").mkdir()
        (self.destination / "docs/guide.md").write_text("old guide\n", encoding="utf-8")
        (self.destination / "docs/guide-link.md").symlink_to("notes.txt")
        restore = ("import", "--archive", str(self.bundle))

        self.assertEqual(self.invoke(*restore, custom=False, project=self.destination), 0, self.progress.getvalue())
        self.assertEqual((self.destination / "compose.yml").read_bytes(), b"name: edited\nservices: {}\n")
        self.assertEqual((self.destination / "docs/guide.md").read_bytes(), b"Source documentation\n")
        self.assertEqual(os.readlink(self.destination / "docs/guide-link.md"), "guide.md")
        self.assertEqual((self.destination / "notes.txt").read_text(encoding="utf-8"), "local notes\n")
        self.assertEqual((self.destination / ".git/HEAD").read_bytes(), (self.project / ".git/HEAD").read_bytes())
        self.assertFalse(list(self.destination.glob(".loaf-restore-*")))

        # The checkout's guides replace those that standalone setup exported as a whole.
        shutil.rmtree(self.destination / "docs")
        (self.destination / "docs").mkdir()
        for name in (docs.STAMP, "README.md", "loaf.1", "guide.md"):
            (self.destination / "docs" / name).write_text("exported\n", encoding="utf-8")
        self.assertEqual(self.invoke(*restore, custom=False, project=self.destination), 0, self.progress.getvalue())
        self.assertEqual(sorted(path.name for path in (self.destination / "docs").iterdir()), ["guide-link.md", "guide.md"])
        self.assertEqual((self.destination / "docs/guide.md").read_bytes(), b"Source documentation\n")

        # A file where the checkout has a directory stops the restore before any change.
        (self.destination / "compose.yml").write_text("old\n", encoding="utf-8")
        shutil.rmtree(self.destination / "docs")
        (self.destination / "docs").write_text("a file\n", encoding="utf-8")
        self.assertEqual(self.invoke(*restore, custom=False, project=self.destination), 1)
        self.assertIn("over a file or link", self.progress.getvalue())
        self.assertEqual((self.destination / "compose.yml").read_text(encoding="utf-8"), "old\n")

    # A failed publish restores files that were already moved or replaced.
    def test_failed_source_publish_puts_back_moved_and_replaced_files(self):
        checkout, project = self.root / "checkout", self.root / "checkout project"
        (checkout / "docs").mkdir(parents=True)
        (project / "docs").mkdir(parents=True)
        (checkout / "compose.yml").write_text("new\n", encoding="utf-8")
        (checkout / "docs/guide.md").write_text("new guide\n", encoding="utf-8")
        (project / "compose.yml").write_text("old\n", encoding="utf-8")
        entries = transfer.checkout_targets(checkout, project)
        self.assertEqual(sorted(target for _, target in entries), [project / "compose.yml", project / "docs/guide.md"])

        # A missing source file aborts the publish and rolls the earlier moves back.
        with self.assertRaises(FileNotFoundError):
            transfer.publish_checkout([*entries, (checkout / "missing", project / "missing")], self.root / "replaced")
        self.assertEqual((project / "compose.yml").read_text(encoding="utf-8"), "old\n")
        self.assertFalse((project / "docs/guide.md").exists())
        self.assertEqual((checkout / "compose.yml").read_text(encoding="utf-8"), "new\n")
        self.assertEqual((checkout / "docs/guide.md").read_text(encoding="utf-8"), "new guide\n")

    # Setup has no terminal-server-key part; the first start creates secrets in the settings database.
    def test_setup_refuses_the_removed_terminal_key_part(self):
        self.add_terminal_volume()
        self.assertEqual(self.invoke("export", "terminals"), 0, self.progress.getvalue())
        with patch.object(Path, "cwd", return_value=self.bundle), self.assertRaises(SystemExit):
            self.invoke("setup", "terminal-server-key", custom=False, project=self.destination)
        self.assertIn("setup part terminal-server-key is gone", self.progress.getvalue())

    # loaf backup is loaf export and loaf restore is loaf import, with the same behavior.
    def test_backup_and_restore_aliases_export_and_import(self):
        self.assertEqual(self.invoke("backup", "config", "--yes"), 0, self.progress.getvalue())
        self.assertTrue(self.archive.is_file())
        self.assertEqual(self.invoke("restore", "--archive", str(self.bundle), "--yes", custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        self.assertTrue((self.destination / "config/luntu.ini").is_file())
        self.assertEqual(self.invoke("inspect", str(self.bundle), custom=False, project=None), 0, self.progress.getvalue())
        self.assertIn("Export inspection", self.output.getvalue())
        self.assertIn("Archive", self.output.getvalue())

    # Verify lists archive types and dry runs print previews without creating anything.
    def test_verify_lists_types_and_dry_runs_change_nothing(self):
        self.assertEqual(self.invoke("export", "--dry-run"), 0)
        self.assertTrue(self.output.getvalue().startswith("Export review\n"))
        self.assertIn("  Contents    source, config, installers, images, models, models-research, chats, accounts, projects\n",
                      self.output.getvalue())
        self.assertFalse(self.backup_dir.exists())
        self.assertEqual(self.invoke("export", "project", "images"), 0, self.progress.getvalue())
        created = self.output.getvalue()

        # Verify reports the same checksums as the backup output.
        self.docker_calls.clear()
        self.assertEqual(self.invoke("export", "--verify", "--archive", str(self.bundle), custom=False), 0)
        output = self.output.getvalue()
        for line in ("Archive verified\n", f"  Format        {transfer.ARCHIVE_VERSION}", "\nContents\n", "config", "installers", "images",
                     "\nImage platforms\n", "loaf/open-webui:latest  linux/amd64", "\nSHA-256 checksums\n"):
            self.assertIn(line, output)
        # Backup and verify print the hashes of the archive and the launcher to compare on another channel.
        hashes = [f"{setup.file_digest(path)}  {path}" for path in (self.archive, self.bundle / "loaf")]
        for line in hashes:
            self.assertIn(f"\n{line}\n", created)
            self.assertIn(f"\n{line}\n", output)
        self.assertIn("Record them apart from the transfer media", created)
        self.assertIn("Compare them with the values recorded when the export was made", output)

        # Restore previews are read-only as well.
        self.assertEqual(self.invoke("import", "--dry-run", "--archive", str(self.bundle), custom=False,
                                     project=self.destination), 0)
        self.assertTrue(self.output.getvalue().startswith("Import review\n"))
        self.assertIn(f"  Archive     {self.archive}\n", self.output.getvalue())
        self.assertIn("  Contents    config, installers, images\n", self.output.getvalue())
        self.assertEqual(self.docker_calls, [])
        self.assertFalse(self.destination.exists())

    # Models restore can merge or mirror and can replay the archived modelfiles.
    def test_models_restore_merges_or_mirrors_and_can_replay_modelfiles(self):
        self.assertEqual(self.invoke("export", "models"), 0, self.progress.getvalue())
        # The first step also loads every profile, so Compose checks the configuration before it stops anything.
        stop = cli.Compose(self.project).command(cli.Step(cli.PROFILES, cli.STOP_DOWNLOADER.arguments))
        snapshot = next(index for index, call in enumerate(self.docker_calls) if transfer.SNAPSHOT_MODELS in call)
        self.assertLess(self.docker_calls.index(stop), snapshot)
        self.assertFalse(any("stop" in call and "ollama-offline" in call for call in self.docker_calls))

        # A mirroring import writes the model volume and starts no service; the next run replays saved Modelfiles.
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "--delete", project=self.destination), 0, self.progress.getvalue())
        importer, = [call for call in self.docker_calls if transfer.IMPORT_MODELS in call]
        self.assertEqual(importer[-2:], ["loaf-model-import", "--delete-delay"])
        # --replace alone adds the models, also from Luntu: a trained model that only this host has must not go.
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "--replace", project=self.destination), 0, self.progress.getvalue())
        importer, = [call for call in self.docker_calls if transfer.IMPORT_MODELS in call]
        self.assertEqual(importer[-1], transfer.IMPORT_MODELS)
        self.assertIn("What this deployment lacks of Chat models is added; the rest stays.", self.output.getvalue())
        self.assertNotIn("replaces the current data", self.output.getvalue())
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", "--delete", project=self.destination), 0, self.progress.getvalue())
        self.assertFalse([call for call in self.docker_calls if call[:2] == ["docker", "compose"]])
        self.assertTrue(self.output.getvalue().rstrip().endswith(" run"), self.output.getvalue())

    # The flags of the removed Modelfile steps are refused, before anything is read or changed.
    def test_removed_modelfile_flags_and_settings_are_refused(self):
        for mode, flag in (("export", "--export"), ("export", "--no-export"), ("import", "--import"),
                           ("import", "--no-import")):
            with self.subTest(flag=flag), self.assertRaises(SystemExit):
                self.invoke(mode, flag)
            self.assertIn(f"unrecognized arguments: {flag}", self.progress.getvalue())
        self.assertEqual(self.docker_calls, [])
        for key in ("export_models", "import_models"):
            self.settings.write_text(f"[transfer]\n{key} = true\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                self.invoke("export", "--dry-run")
            self.assertIn(f"[transfer] {key} has been removed", self.progress.getvalue())
        self.assertFalse(self.backup_dir.exists())

    # Run a command as if a person typed it at a terminal that answers.
    def invoke_at_terminal(self, answer, *arguments, **options):
        with patch("builtins.input", return_value=answer) as asked:
            code = self.invoke(*arguments, yes=False, terminal=True, **options)
        return code, asked

    # A refusal that needs no change to detect comes before the question, also for a user who would answer yes.
    def test_import_refuses_a_missing_helper_image_before_asking(self):
        self.assertEqual(self.invoke("export", "models"), 0, self.progress.getvalue())
        self.absent_images.add(transfer.image_names(config.DEPLOYMENT)[0])
        code, asked = self.invoke_at_terminal("y", "import", "--archive", str(self.bundle), custom=False,
                                              project=self.destination)
        self.assertEqual(code, 1)
        asked.assert_not_called()
        self.assertIn("Importing volumes without images requires the local helper image", self.progress.getvalue())
        self.assertNotIn("Import review", self.output.getvalue())
        self.assertFalse(self.destination.exists())

    def test_import_refuses_a_populated_volume_before_asking(self):
        self.assertEqual(self.invoke("export", "config", "chats"), 0, self.progress.getvalue())
        webui = next(name for name, role in transfer.volume_names(config.DEPLOYMENT).items() if role == "chats")
        self.volumes[webui] = {"Name": webui, "Labels": {}, "Driver": "local", "Options": None}
        self.populated.add(webui)
        code, asked = self.invoke_at_terminal("y", "import", "--archive", str(self.bundle), custom=False,
                                              project=self.destination)
        self.assertEqual(code, 1)
        asked.assert_not_called()
        self.assertIn(f"Import needs a new or empty {webui} volume", self.progress.getvalue())
        self.assertFalse(self.destination.exists())

    def test_export_refuses_an_unusable_destination_before_asking(self):
        code, asked = self.invoke_at_terminal("y", "export", "config", "--backup-dir", str(self.project / ".git/out"),
                                              custom=False)
        self.assertEqual(code, 1)
        asked.assert_not_called()
        self.assertIn("Choose an export directory outside .git.", self.progress.getvalue())
        self.assertFalse((self.project / ".git/out").exists())

    # Wheels that the local cache cannot supply fail before the standalone executable builds.
    def test_export_reports_missing_wheels_before_building_the_executable(self):
        self.fail_wheel_export = True
        with patch("loaf.cli.build_executable") as build:
            self.assertEqual(self.invoke("export", "installers"), 1)
        build.assert_not_called()
        self.assertIn("Cannot export Python wheels from the local cache.", self.progress.getvalue())
        self.assertFalse(self.backup_dir.exists())

    # A source checkout builds the launcher for every export, not only for one with installers (M1 walk, step 9).
    def test_a_checkout_builds_the_launcher_for_an_export_without_installers(self):
        (self.project / cli.PACKAGE_SCRIPT).parent.mkdir(parents=True, exist_ok=True)
        (self.project / cli.PACKAGE_SCRIPT).write_text("#!/bin/sh\n")
        (self.project / "python-package").mkdir(exist_ok=True)
        (self.project / "python-package/pyproject.toml").write_text("")
        launcher = (self.project / cli.DIST_DIR / "loaf").read_bytes()
        (self.project / cli.DIST_DIR / "loaf").unlink()

        def build(project, script, verbose=0):
            (project / cli.DIST_DIR / "loaf").write_bytes(launcher)
            return 0

        with patch("loaf.cli.build_executable", side_effect=build) as built:
            self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        built.assert_called_once()

    # Without a terminal, export and import show their table and refuse to change anything unless --yes is given.
    def test_export_and_import_need_a_terminal_or_yes(self):
        self.assertEqual(self.invoke("export", "config", yes=False), 1)
        self.assertIn("Export review", self.output.getvalue())
        self.assertIn("Confirm in a terminal, or add --yes.", self.progress.getvalue())
        self.assertFalse(self.backup_dir.exists())
        self.assertEqual(self.docker_calls, [])

        self.assertEqual(self.invoke("export", "config"), 0, self.progress.getvalue())
        self.docker_calls.clear()
        self.assertEqual(self.invoke("import", yes=False, project=self.destination), 1)
        self.assertIn("Import review", self.output.getvalue())
        self.assertIn("Confirm in a terminal, or add --yes.", self.progress.getvalue())
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.docker_calls, [])
        self.assertEqual(self.invoke("import", project=self.destination), 0, self.progress.getvalue())
        self.assertTrue((self.destination / "config/luntu.ini").is_file())

    # At a terminal, only y or yes proceeds; anything else leaves everything as it was.
    def test_the_terminal_answer_decides_whether_a_transfer_goes_on(self):
        for answer in ("", "n", "no", "maybe"):
            with self.subTest(answer=answer):
                code, asked = self.invoke_at_terminal(answer, "export", "config")
                self.assertEqual(code, 1)
                asked.assert_called_once_with("\nProceed? [y/N] ")
                self.assertIn("Nothing changed.", self.output.getvalue())
                self.assertFalse(self.backup_dir.exists())
        self.assertEqual(self.invoke_at_terminal("y", "export", "config")[0], 0, self.progress.getvalue())
        self.assertTrue(self.archive.is_file())

        self.docker_calls.clear()
        code, _ = self.invoke_at_terminal("N", "import", project=self.destination)
        self.assertEqual((code, self.destination.exists(), self.docker_calls), (1, False, []))
        self.assertEqual(self.invoke_at_terminal("yes", "import", project=self.destination)[0], 0,
                         self.progress.getvalue())
        self.assertTrue((self.destination / "config/luntu.ini").is_file())

    # A dry run prints the table, asks nothing and changes nothing, with or without a terminal.
    def test_dry_runs_print_the_table_and_ask_nothing(self):
        self.assertEqual(self.invoke("export", "config", "--dry-run", yes=False), 0)
        self.assertIn("Export review", self.output.getvalue())
        self.assertIn("Export preview", self.output.getvalue())
        self.assertFalse(self.backup_dir.exists())
        code, asked = self.invoke_at_terminal("y", "export", "config", "--dry-run")
        self.assertEqual(code, 0)
        asked.assert_not_called()
        self.assertEqual(self.invoke("export", "config"), 0)
        self.assertEqual(self.invoke("import", "--dry-run", yes=False, project=self.destination), 0)
        self.assertIn("Import review", self.output.getvalue())
        self.assertFalse(self.destination.exists())

    # The review compares each part with the previous export and shows images by identity.
    def test_the_export_review_compares_with_the_previous_export(self):
        self.assertEqual(self.invoke("export", "config", "images", "chats"), 0, self.progress.getvalue())
        first = self.output.getvalue()
        self.assertIn("There is no earlier export", first)
        self.assertIn("no previous export", first)
        manifest = self.manifest()
        images, config_item = next(item for item in manifest["items"] if item["type"] == "images"), manifest["items"][0]
        self.assertEqual((config_item["files"], config_item["bytes"]), (2, 35))
        tag = "loaf/open-webui:latest"
        self.assertEqual(sorted(images["image_details"]),
                         sorted([*transfer.image_names(config.DEPLOYMENT), luntu.image_name(config.DEPLOYMENT)]))
        self.assertEqual(images["image_details"][tag]["layers"], 3)

        # The same state again shows nothing new; a changed file and image show up.
        self.clock.now.return_value = datetime(2026, 11, 20, 16, 0)
        (self.project / "config/models/green.model").write_text("FROM other\n", encoding="utf-8")
        self.measured[f"/transfer/0"] = (4, 400)
        self.assertEqual(self.invoke("export", "config", "images", "chats", "--dry-run", yes=False), 0)
        second = self.output.getvalue()
        self.assertIn(f"Compared with {self.bundle}", second)
        self.assertRegex(second, r"config +files +2 files, 35 B +3 files, \d+ B\n")
        self.assertRegex(second, r"loaf/open-webui:latest +[0-9a-f]{12}, \d+ B, 3 layers +[0-9a-f]{12}, \d+ B, 3 layers +\(unchanged\)")

    # Volumes are counted by one disposable container without a network that mounts them read-only.
    def test_volumes_are_counted_in_a_container_without_a_network(self):
        self.volumes["loaf-chats"] = {"Name": "loaf-chats", "Labels": {}, "Driver": "local", "Options": None}
        self.measured["/transfer/0"] = (12, 3456)
        self.assertEqual(self.invoke("export", "chats", "--dry-run", yes=False), 0)
        self.assertIn("12 files, 3.4 KiB", self.output.getvalue())
        command, = [call for call in self.docker_calls if transfer.MEASURE_VOLUMES in call] \
            if self.docker_calls else [None]
        measure = [call for call in self.docker_calls if transfer.MEASURE_VOLUMES in call]
        self.assertEqual(measure, [])

    # Format 3 archives are below this release's minimum and are refused before any change.
    def test_a_format_3_archive_shows_unknown_and_still_imports(self):
        self.assertEqual(self.invoke("export", "config", "images"), 0, self.progress.getvalue())
        members = read_members(self.archive)
        manifest = json.loads(members[transfer.MANIFEST])
        manifest["version"] = 3
        members[transfer.MANIFEST] = json.dumps(manifest).encode()
        write_archive(self.archive, list(members.items()))
        self.assertEqual(self.invoke("import", "--dry-run", "--archive", str(self.bundle), custom=False, yes=False,
                                     project=self.destination), 1)
        self.assertIn("uses archive format 3. This loaf accepts format 7", self.progress.getvalue())
        self.assertFalse(self.destination.exists())
        self.assertNotIn("Import review", self.output.getvalue())

    # The two [transfer] settings decide what an export takes; the shipped defaults leave out swift and the training volume.
    def test_default_selection_follows_the_transfer_settings(self):
        self.settings.write_text("[transfer]\ndefault_export = chats, images, config\ndefault_images_included = open-webui\n", encoding="utf-8")
        self.assertEqual(self.invoke("export"), 0, self.progress.getvalue())
        manifest = self.manifest()
        self.assertEqual([item["type"] for item in manifest["items"]], ["config", "images", "chats"])
        self.assertEqual(manifest["items"][1]["images"], ["loaf/open-webui:latest"])
        # An empty list takes nothing of its kind; named types and +PART add what the lists leave out.
        self.clock.now.return_value = datetime(2026, 11, 20, 16, 0)
        self.settings.write_text("[transfer]\ndefault_export = config, images\ndefault_images_included =\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "--dry-run"), 0)
        self.assertIn("  Contents    config\n", self.output.getvalue())
        self.assertEqual(self.invoke("export", "--dry-run", "+config", "+chats"), 0)
        self.assertIn("  Contents    config, chats\n", self.output.getvalue())

    def test_shipped_defaults_take_the_swift_image_and_the_training_volume(self):
        shipped = config.Settings()
        self.assertEqual(shipped.default_export, ("backup",))
        self.assertEqual(shipped.default_images_included, ("ollama", "open-webui", "open-terminal", "mcpo",
                                                           "web-search", "swift", "insight"))
        self.settings.write_text("[luntu]\nenabled = true\n", encoding="utf-8")
        worker = "loaf/swift:latest"
        self.assertEqual(self.invoke("export", "--dry-run"), 0, self.progress.getvalue())
        self.assertIn("models-training", self.output.getvalue())
        self.assertEqual(self.invoke("export"), 0, self.progress.getvalue())
        self.assertIn(worker, next(item for item in self.manifest()["items"] if item["type"] == "images")["images"])
        self.assertIn("models-training", [item["type"] for item in self.manifest()["items"]])

        # Named types take what is named: images then holds every image group the deployment has.
        self.clock.now.return_value = datetime(2026, 11, 20, 16, 0)
        self.assertEqual(self.invoke("export", "images", "models-training"), 0, self.progress.getvalue())
        bundle = self.backup_dir / f"20261120-1600_{transfer.BUNDLE_NAME}"
        manifest = self.manifest(bundle / f"{bundle.name}.tar.gz")
        self.assertEqual([item["type"] for item in manifest["items"]], ["images", "models-training"])
        self.assertIn(worker, manifest["items"][0]["images"])

    # A wrong value names the allowed ones; the retired keys name their replacements. Nothing is exported.
    def test_invalid_default_lists_and_retired_keys_are_configuration_errors(self):
        for key, value, allowed in (("default_export", "models, tapes", "models-training"),
                                    ("default_images_included", "nginx", "open-terminal")):
            self.settings.write_text(f"[transfer]\n{key} = {value}\n", encoding="utf-8")
            with self.subTest(key=key), self.assertRaises(SystemExit):
                self.invoke("export", "--dry-run")
            self.assertIn(f"[transfer] {key}: unknown value", self.progress.getvalue())
            self.assertIn(allowed, self.progress.getvalue())
        for section, key in (("open_terminal", "include_in_backup"), ("mcpo", "include_in_backup"),
                             ("searxng", "include_in_backup"), ("openlit", "include_in_backup")):
            self.settings.write_text(f"[{section}]\n{key} = true\n", encoding="utf-8")
            with self.subTest(section=section), self.assertRaises(SystemExit):
                self.invoke("export", "--dry-run")
            self.assertIn(f"[{section}] {key} has been removed", self.progress.getvalue())
        self.assertFalse(self.backup_dir.exists())
        self.assertEqual(self.docker_calls, [])

    # Any image may be left out. An import warns only when neither the archive nor this host has a core image.
    def test_an_export_without_core_images_imports_with_a_warning_not_a_refusal(self):
        self.settings.write_text("[transfer]\ndefault_images_included = open-webui\n", encoding="utf-8")
        self.assertEqual(self.invoke("export", "images"), 0, self.progress.getvalue())
        self.assertEqual(self.invoke("export", "-source", "-config", "-installers", "-models", "-models-research",
                                     "-chats"), 0, self.progress.getvalue())
        archive = self.backup_dir / f"20261120-1500_{transfer.BUNDLE_NAME}-2"
        archive = next(self.backup_dir.glob("*-2/*.tar.gz"))
        self.assertEqual(next(item for item in self.manifest(archive)["items"] if item["type"] == "images")["images"],
                         ["loaf/open-webui:latest"])
        self.docker_calls.clear()

        self.absent_images = {"loaf/ollama-online:latest", "loaf/ollama-offline:latest"}
        self.assertEqual(self.invoke("import", "images", "--archive", str(archive.parent), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        warning = ("Warning: neither the archive nor this host has loaf/ollama-online:latest, "
                   "loaf/ollama-offline:latest.")
        self.assertIn(warning, self.output.getvalue())
        self.assertIn(("load", ), [(label,) for label, _ in self.received_payloads()])

        # With the images on the host, the import is quiet.
        self.absent_images = set()
        self.assertEqual(self.invoke("import", "images", "--archive", str(archive.parent), custom=False,
                                     project=self.destination), 0, self.progress.getvalue())
        self.assertNotIn("Warning: neither", self.output.getvalue())
        # Another namespace's image is still refused.
        self.assertRaises(transfer.TransferError, transfer.check_image_tags, {"loaf/ollama-online:v9": {"linux/amd64"}},
                          config.DEPLOYMENT)
        self.assertEqual(transfer.check_image_tags({"loaf/open-webui:latest": {"linux/amd64"}}, config.DEPLOYMENT),
                         {"loaf/open-webui:latest": {"linux/amd64"}})

    # The review warns before the question, so the person sees it when deciding.
    def test_the_core_image_warning_comes_before_the_question_and_import_of_portable_types_has_none(self):
        self.assertEqual(self.invoke("export", "config", "models"), 0, self.progress.getvalue())
        self.absent_images = set(transfer.image_names(config.DEPLOYMENT))
        self.assertEqual(self.invoke("import", "models", "--dry-run", yes=False, project=self.destination), 0)
        self.assertNotIn("Warning: neither", self.output.getvalue())
        self.assertEqual(self.invoke("import", "config", "--dry-run", yes=False, project=self.destination), 0)
        self.assertIn("Warning: neither the archive nor this host has loaf/ollama-online:latest", self.output.getvalue())

    # Export and import start no service, so attach is refused for them.
    def test_attach_is_refused_by_export_and_import(self):
        for mode in ("export", "import"):
            with self.subTest(mode=mode), self.assertRaises(SystemExit):
                self.invoke(mode, "--attach")
            self.assertIn("--attach is available for Compose commands", self.progress.getvalue())
        self.assertEqual(self.docker_calls, [])

    # Backup warns about changed or missing modelfiles while keeping the original snapshot.
    def test_backup_warns_about_modelfiles_and_keeps_the_snapshot(self):
        blob = "models/blobs/sha256-fixture"
        recipe = b"FROM /ollama/" + blob.encode() + b"\nPARAMETER temperature 0.2\n"
        self.models = tar_payload("models", None, **{"models/blobs": None, blob: b"weights",
                                                     "config/current:latest.model": recipe,
                                                     "config/stale:latest.model": recipe,
                                                     "config/missing:latest.model": recipe.replace(b"fixture", b"missing")})
        self.definitions = tar_payload("current:latest.model", b"# Generated\n" + recipe,
                                       **{"stale:latest.model": recipe.replace(b"0.2", b"0.8"),
                                          "missing:latest.model": recipe.replace(b"fixture", b"missing")})

        self.assertEqual(self.invoke("export", "models"), 0, self.progress.getvalue())
        warnings = [line for line in self.progress.getvalue().splitlines() if line.startswith("Warning:")]
        self.assertCountEqual(warnings, [
            "Warning: config/stale:latest.model: differs from the current Ollama definition. "
            "Save the current one with 'loaf model export stale:latest --to DIR'.",
            "Warning: config/missing:latest.model: missing model blob sha256-missing.",
        ])
        self.assertEqual(read_members(self.archive)["models.tar"], self.models)

    # Failed backups keep the previous bundle and leave no staging behind.
    def test_failed_backups_keep_the_previous_backup_and_clean_staging(self):
        self.assertEqual(self.invoke("export", "project", "chats"), 0, self.progress.getvalue())
        previous = self.archive.read_bytes()

        # A Docker save failure aborts without replacing the previous archive.
        self.failing = {"save webui"}
        self.assertEqual(self.invoke("export", "project", "chats"), 23)

        # A wheel export failure aborts before Docker is called.
        self.fail_wheel_export, self.failing = True, set()
        self.docker_calls.clear()
        self.assertEqual(self.invoke("export"), 1)
        self.assertIn("Cannot export Python wheels", self.progress.getvalue())
        # Only the read-only check for running research containers precedes the question.
        self.assertEqual([call for call in self.docker_calls if call[:2] != ["docker", "ps"]], [])
        self.assertEqual(list(self.backup_dir.iterdir()), [self.bundle])
        self.assertEqual(self.archive.read_bytes(), previous)

    # Backups are owner-only unless their directory is group-shared.
    def test_backups_are_private_unless_the_directory_shares_them_with_its_group(self):
        # Read the permission bits independently of the file type.
        def mode(path):
            return stat.S_IMODE(path.stat().st_mode) & 0o777

        for shared in (False, True):
            with self.subTest(shared=shared):
                shutil.rmtree(self.backup_dir, ignore_errors=True)
                self.backup_dir.mkdir()
                self.backup_dir.chmod(0o2770 if shared else 0o700)

                self.assertEqual(self.invoke("export", "project"), 0, self.progress.getvalue())
                private, runnable = (0o640, 0o750) if shared else (0o600, 0o700)
                self.assertEqual((mode(self.bundle), mode(self.bundle / "loaf")), (runnable, runnable))
                self.assertEqual(mode(self.archive), private)

    # A backup inside the checkout excludes earlier backup folders from the source.
    def test_backup_excludes_backup_folders_inside_the_checkout(self):
        self.backup_dir = self.project / "transfer disk"
        self.bundle = self.backup_dir / self.bundle.name
        self.archive = self.bundle / self.archive.name

        # The second backup would otherwise include the first one's bundle.
        self.assertEqual(self.invoke("export", "source"), 0, self.progress.getvalue())
        self.assertEqual(self.invoke("export", "source"), 0, self.progress.getvalue())
        with tarfile.open(fileobj=io.BytesIO(read_members(self.bundle.with_name(self.bundle.name + "-2") /
                                                          f"{self.bundle.name}-2.tar.gz")["source.tar"])) as source:
            self.assertFalse([name for name in source.getnames() if name.startswith("transfer disk")])

    # Another configured folder does not bring an export or the rest of this backup folder into the source.
    def test_source_leaves_out_exports_and_the_backup_folder_but_keeps_tracked_files(self):
        disk = self.project / "transfer disk"
        self.backup_dir = disk
        self.assertEqual(self.invoke("export", "source"), 0, self.progress.getvalue())
        (disk / "partial.tar.gz").write_bytes(b"copy")
        (disk / "tracked.txt").write_text("kept")
        self.run(["git", "add", "-f", "transfer disk/tracked.txt"], cwd=self.project, check=True)

        def inside(*backup_dir):
            return sorted(name for _, name in transfer.source_entries(self.project, *backup_dir) if name.startswith("transfer disk"))

        self.assertEqual(inside(), ["transfer disk/partial.tar.gz", "transfer disk/tracked.txt"])
        self.assertEqual(inside(disk), ["transfer disk/tracked.txt"])
        # A backup folder that is the checkout itself or outside of it leaves out exports only.
        for folder in (self.project, self.project.parent):
            self.assertEqual(inside(folder), inside())

    # Export archives and folders of earlier releases anywhere in the checkout stay out, by name or by loaf.json,
    # also when .gitignore does not list them; other archives stay in.
    def test_source_leaves_out_export_archives_and_folders_anywhere(self):
        manifest = io.BytesIO()
        with tarfile.open(fileobj=manifest, mode="w:gz") as archive:
            data = b'{"format": 5}'
            member = tarfile.TarInfo(transfer.MANIFEST)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
        leftovers = ("local-ai-ferry.tar.gz", "20250101-1200_local-ai-ferry.tar.gz", "old/v2_local-ai-ferry-2.tar.gz",
                     "20250101-1200_local-ai-ferry/chats.txt", "nested/20250101-1200_demo_local-ai-ferry-3/loaf",
                     "renamed.tar.gz")
        for name in leftovers:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(manifest.getvalue() if name.endswith(".tar.gz") else b"chats")
        kept = ("other.tar.gz", "notes/local-ai-ferry.md")
        for name in kept:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"plain")
        names = {name for _, name in transfer.source_entries(self.project)}
        self.assertEqual(names & set(leftovers), set())
        self.assertEqual(names & set(kept), set(kept))

    # A checkout owned by another user is still listed through the safe Git option.
    def test_backup_lists_the_selected_checkout_with_different_ownership(self):
        environment = {
            "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "LC_ALL": "C",
        }

        # Confirm this Git version rejects the checkout before the backup uses it.
        with patch.dict(os.environ, environment):
            command = ["git", "ls-files"]
            rejected = self.run(command, cwd=self.project, capture_output=True)
            if rejected.returncode == 0:
                self.skipTest("This Git does not simulate a different repository owner.")
            self.assertIn(b"dubious ownership", rejected.stderr)
            self.assertEqual(self.invoke("export"), 0)
            rejected = self.run(command, cwd=self.project, capture_output=True)
            self.assertIn(b"dubious ownership", rejected.stderr)
        self.assertTrue(self.archive.is_file())


# Model transfer accepts the selected live backend and refuses other writers (MOD-6, RST-2).
class ModelTransferTests(unittest.TestCase):
    # The import script finds the images' version guard on its path; these tests accept every version.
    def setUp(self):
        stubs = TemporaryDirectory()
        self.addCleanup(stubs.cleanup)
        guard = Path(stubs.name, "ollama-version-guard")
        guard.write_text("#!/bin/sh\n")
        guard.chmod(0o755)
        path = patch.dict(os.environ, PATH=f"{stubs.name}:{os.environ['PATH']}")
        path.start()
        self.addCleanup(path.stop)

    # A model export may use the live backend, but no other container may write.
    def test_transfer_accepts_selected_live_backend_and_rejects_other_writers(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            with patch.object(transfer.subprocess, "check_output", side_effect=[
                b"[]", b"loaf-v2/ollama-connected\n",
            ]):
                command = transfer.model_volume_command(project, "loaf-v2")
            self.assertIn("type=volume,source=loaf-v2-models,target=/ollama,volume-nocopy,readonly", command)
            self.assertIn(transfer.SNAPSHOT_MODELS, command)

            # Another writer on the volume makes the transfer fail.
            for consumer in (b"loaf-v2/ollama-download", b"foreign/ollama-connected", b"/"):
                with self.subTest(consumer=consumer), patch.object(
                    transfer.subprocess, "check_output", side_effect=[b"[]", consumer],
                ), self.assertRaisesRegex(transfer.TransferError, "in use"):
                    transfer.model_volume_command(project, "loaf-v2")
            # A restore can create the volume, so it only checks the consumers.
            with patch.object(transfer.subprocess, "check_output", side_effect=[b""]):
                command = transfer.model_volume_command(project, "", restore=True, delete=True)
            self.assertEqual(command[-2:], ["loaf-model-import", "--delete-delay"])

    # A v2 model archive must contain a relative manifest link and every referenced blob.
    def test_v2_archive_validates_manifest_links_and_child_blobs(self):
        tag = "models/manifests-v2/ollama.com/library/Example/latest"
        layer = b"weights"
        layer_digest = sha256(layer).hexdigest()
        child = json.dumps({
            "config": {"digest": f"sha256:{layer_digest}", "size": len(layer)}, "layers": [],
        }).encode()
        child_digest = sha256(child).hexdigest()
        manifest = json.dumps({
            "mediaType": transfer.MANIFEST_LIST_TYPE, "manifests": [{"digest": f"sha256:{child_digest}"}],
        }).encode()
        manifest_digest = sha256(manifest).hexdigest()
        blob = f"models/blobs/sha256-{manifest_digest}"
        link = posixpath.relpath(blob, posixpath.dirname(tag))
        files = {blob: manifest, f"models/blobs/sha256-{child_digest}": child,
                 f"models/blobs/sha256-{layer_digest}": layer}

        with TemporaryDirectory() as folder:
            path = Path(folder) / "models.tar"

            # Write a model archive with a manifest link and optional extra member.
            def write_archive(target, contents, extra_member=None):
                with tarfile.open(path, "w:") as archive:
                    root = tarfile.TarInfo("models")
                    root.type = tarfile.DIRTYPE
                    archive.addfile(root)
                    registration = tarfile.TarInfo(tag)
                    registration.type = tarfile.SYMTYPE
                    registration.linkname = target
                    archive.addfile(registration)
                    for name, data in contents.items():
                        member = tarfile.TarInfo(name)
                        member.size = len(data)
                        archive.addfile(member, io.BytesIO(data))
                    if extra_member:
                        archive.addfile(extra_member)

            write_archive(link, files)
            transfer.validate_model_archive(path)

            # Absolute, escaping and missing targets or blobs are all rejected.
            wrong_link = "/" + blob
            missing_target = {name: data for name, data in files.items() if name != blob}
            missing_layer = {name: data for name, data in files.items() if data != layer}
            for target, contents, error in (
                (wrong_link, files, "Expected a relative link"),
                ("../" + link, files, "Expected a relative link"),
                ("../latest", files, "Expected a relative link"),
                (link, missing_target, "Missing or incomplete blob"),
                (link, {**files, blob: b"wrong manifest"}, "Manifest blob digest mismatch"),
                (link, missing_layer, "Missing or incomplete blob"),
            ):
                with self.subTest(error=error, target=target):
                    write_archive(target, contents)
                    with self.assertRaisesRegex(transfer.TransferError, error):
                        transfer.validate_model_archive(path)

            # A blob below a non-directory parent is refused.
            write_archive(link, files, tarfile.TarInfo(f"{tag}/child"))
            with self.assertRaisesRegex(transfer.TransferError, "non-directory parent"):
                transfer.validate_model_archive(path)

    # Import keeps destination data whose blob name and size already match.
    @unittest.skipUnless(shutil.which("rsync") and shutil.which("sh"), "rsync and sh are required.")
    def test_matching_blob_name_and_size_can_hide_corrupt_destination_data(self):
        healthy = b"GGUF fixture"
        corrupt = b"---- fixture"
        digest = sha256(healthy).hexdigest()
        blob = f"models/blobs/sha256-{digest}"
        tag = "models/manifests/registry.ollama.ai/library/example/latest"
        manifest = json.dumps({"config": {"digest": f"sha256:{digest}", "size": len(healthy)}, "layers": []}).encode()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "models.tar"
            source = root / "source"
            (source / tag).parent.mkdir(parents=True)
            (source / tag).write_bytes(manifest)
            (source / blob).parent.mkdir(parents=True)
            for contents in (corrupt, healthy):
                (source / blob).write_bytes(contents)
                with tarfile.open(archive, "w") as payload:
                    payload.add(source / "models", arcname="models")
                transfer.validate_model_archive(archive)

            # Both source variants validate, yet the imported blob keeps the corrupt bytes.
            target = root / "destination"
            (target / blob).parent.mkdir(parents=True)
            (target / blob).write_bytes(corrupt)
            script = transfer.IMPORT_MODELS.replace("/ollama", str(target))
            with archive.open("rb") as payload:
                subprocess.run(["sh", "-c", script], stdin=payload, check=True)
            self.assertEqual((target / blob).read_bytes(), corrupt)
            self.assertEqual((target / tag).read_bytes(), manifest)

    # The GPU kernel cache of both serving services is in the model volume, outside the folders that an archive takes.
    def test_the_gpu_kernel_cache_is_in_the_model_volume_but_in_no_archive(self):
        compose = (DATA / "compose.yml").read_text(encoding="utf-8")
        path, = re.findall(r"^ +CUDA_CACHE_PATH: (\S+)$", compose, re.MULTILINE)
        self.assertRegex(compose, r"(?m)^x-ollama-gpu: &ollama-gpu\n(?:  .*\n)*?    - models:/ollama$")
        cache = PurePosixPath(path).relative_to("/ollama")
        (volume, folders), = transfer.volume_sources("loaf", "models")
        self.assertEqual(volume, "loaf-models")
        self.assertNotIn(cache.parts[0], folders)
        self.assertEqual(PurePosixPath(resources.KERNEL_CACHE), PurePosixPath("/ollama", cache.parts[0]))
        self.assertGreaterEqual(int(re.search(r'CUDA_CACHE_MAXSIZE: "(\d+)"', compose)[1]), 2 ** 30)

    # Snapshot skips partial files; import merges by default and deletes on request.
    @unittest.skipUnless(shutil.which("rsync") and shutil.which("sh"), "rsync and sh are required.")
    def test_snapshot_and_import_scripts_merge_by_default_and_delete_on_request(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            source = project / "source"
            target = project / "target"
            manifest = Path("models/manifests/registry.ollama.ai/library/example/latest")
            blob = Path("models/blobs") / ("sha256-" + "a" * 64)
            definition = json.dumps({"config": {"digest": "sha256:" + "a" * 64, "size": 4}, "layers": []})
            (source / manifest).parent.mkdir(parents=True)
            (source / manifest).write_text(definition)
            (source / blob).parent.mkdir()
            (source / blob).write_bytes(b"blob")
            v2_manifest = Path("models/manifests-v2/ollama.com/library/example/latest")
            manifest_blob = blob.with_name("sha256-" + sha256(definition.encode()).hexdigest())
            (source / manifest_blob).write_text(definition)
            (source / v2_manifest).parent.mkdir(parents=True)
            v2_link = posixpath.relpath(manifest_blob.as_posix(), v2_manifest.parent.as_posix())
            (source / v2_manifest).symlink_to(v2_link)
            (source / (str(blob) + "-partial")).touch()
            (source / "config").mkdir()
            (source / "config/example.model").write_text("FROM local\n")
            # Ollama's GPU kernel cache belongs to the host (compose.yml: CUDA_CACHE_PATH).
            (source / "cache/cuda/ComputeCache").mkdir(parents=True)
            (source / "cache/cuda/ComputeCache/index").write_bytes(b"kernels")

            # Snapshot writes a valid archive without the partial blob and without the kernel cache.
            archive = project / "models.tar"
            snapshot = transfer.SNAPSHOT_MODELS.replace("/ollama", str(source))
            with archive.open("wb") as payload:
                subprocess.run(["sh", "-c", snapshot], stdout=payload, check=True)
            transfer.validate_model_archive(archive)
            with tarfile.open(archive) as snapshot_archive:
                self.assertNotIn(str(blob) + "-partial", snapshot_archive.getnames())
                self.assertEqual({PurePosixPath(name).parts[0] for name in snapshot_archive.getnames()},
                                 {"models", "config"})

            # A target store with obsolete entries and one file outside the store.
            (target / manifest).parent.mkdir(parents=True)
            (target / manifest).write_text("x" * len(definition))
            (target / manifest.with_name("obsolete")).touch()
            (target / v2_manifest).parent.mkdir(parents=True)
            (target / v2_manifest.with_name("obsolete")).symlink_to(v2_link)
            (target / blob).parent.mkdir()
            (target / "models/blobs/obsolete").touch()
            (target / "config").mkdir()
            (target / "config/obsolete.model").touch()
            (target / "outside-model-store").touch()
            (target / "cache/cuda").mkdir(parents=True)
            (target / "cache/cuda/index").write_bytes(b"this host")

            import_script = transfer.IMPORT_MODELS.replace("/ollama", str(target))
            with archive.open("rb") as payload:
                subprocess.run(["sh", "-c", import_script], stdin=payload, check=True)
            self.assertEqual((target / manifest).read_text(), definition)
            self.assertEqual(os.readlink(target / v2_manifest), v2_link)
            self.assertEqual((target / v2_manifest).read_text(), definition)
            self.assertEqual((target / blob).read_bytes(), b"blob")
            self.assertEqual((target / "config/example.model").read_text(), "FROM local\n")
            self.assertTrue((target / manifest.with_name("obsolete")).is_file())
            self.assertTrue((target / v2_manifest.with_name("obsolete")).is_symlink())
            self.assertTrue((target / "models/blobs/obsolete").is_file())
            self.assertTrue((target / "config/obsolete.model").is_file())

            # The delete option removes the obsolete entries but keeps files outside the store.
            with archive.open("rb") as payload:
                subprocess.run(["sh", "-c", import_script, "loaf-model-import", "--delete-delay"],
                               stdin=payload, check=True)
            self.assertFalse((target / manifest.with_name("obsolete")).exists())
            self.assertFalse((target / v2_manifest.with_name("obsolete")).is_symlink())
            self.assertFalse((target / "models/blobs/obsolete").exists())
            self.assertFalse((target / "config/obsolete.model").exists())
            self.assertTrue((target / "outside-model-store").is_file())
            self.assertEqual((target / "cache/cuda/index").read_bytes(), b"this host")

            # The import unpacks inside the store and moves blobs into place, without a second copy elsewhere.
            self.assertEqual(list(target.glob(".loaf-transfer.*")), [])
            self.assertNotIn("/staging", transfer.IMPORT_MODELS + transfer.SNAPSHOT_MODELS)

            # A store without models/ still yields the directory that restore expects.
            empty = project / "empty"
            empty.mkdir()
            script = transfer.SNAPSHOT_MODELS.replace("/ollama", str(empty)).replace("/tmp/empty", str(project / "e"))
            with archive.open("wb") as payload:
                subprocess.run(["sh", "-c", script], stdout=payload, check=True)
            transfer.validate_model_archive(archive)


# Write (name, kind, value) entries: kind is dir, file, symlink, hardlink or device.
def write_members(path, *members):
    """Write (name, kind, value) entries: kind is dir, file, symlink, hardlink or device."""
    with tarfile.open(path, "w") as archive:
        for name, kind, value in members:
            member = tarfile.TarInfo(name)
            data = None
            if kind == "dir":
                member.type = tarfile.DIRTYPE
            elif kind == "file":
                member.size = len(value)
                data = io.BytesIO(value)
            elif kind == "symlink":
                member.type, member.linkname = tarfile.SYMTYPE, value
            elif kind == "hardlink":
                member.type, member.linkname = tarfile.LNKTYPE, value
            else:
                member.type = tarfile.CHRTYPE
            archive.addfile(member, data)


# Restore refuses unsafe archive contents before Docker or the project changes (BAK-2, RST-1, RST-2).
class ArchiveValidationTests(unittest.TestCase):
    """Restore refuses unsafe archive contents before Docker or the project changes."""

    # Give each test an empty folder for the archive under inspection.
    def setUp(self):
        folder = TemporaryDirectory(prefix="loaf-archive-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "payload.tar"

    # Links are fine as long as they stay inside the same volume.
    def test_volume_payload_accepts_links_inside_one_volume(self):
        write_members(
            self.path, ("webui", "dir", None), ("webui/models", "file", b"data"),
            ("webui/copy", "hardlink", "webui/models"), ("webui/cache", "dir", None),
            ("webui/cache/latest", "symlink", "../models"),
            (ACCOUNT, "dir", None),
        )
        transfer.validate_volume_payload(self.path, {"webui", ACCOUNT})

        # In a home, absolute links point into the chat container, as a virtualenv's python does.
        write_members(
            self.path, ("users", "dir", None), (f"users/{'a' * 64}", "dir", None),
            (f"users/{'a' * 64}/python", "symlink", "/usr/bin/python3"),
            (f"users/{'a' * 64}/notes", "symlink", "python"),
        )
        transfer.validate_volume_payload(self.path, {"users"})

        # An account folder that links to another one would give its owner the other account's home.
        write_members(self.path, ("users", "dir", None), (f"users/{'b' * 64}", "dir", None),
                      (f"users/{'a' * 64}", "symlink", "b" * 64))
        with self.assertRaisesRegex(transfer.TransferError, "Invalid symbolic link"):
            transfer.validate_volume_payload(self.path, {"users"})

    # Unknown paths, bad file types and escaping links are rejected.
    def test_volume_payload_rejects_paths_types_and_links_outside_the_volumes(self):
        base = (("webui", "dir", None), (ACCOUNT, "dir", None))
        volumes = {"webui", ACCOUNT}

        for label, members, message in (
            ("unknown volume", [("other", "dir", None)], "Unexpected path"),
            ("parent segment", [("webui/../x", "file", b"")], "Unexpected path"),
            ("duplicate entry", [("webui/a", "file", b""), ("webui/a", "file", b"")], "Unexpected path"),
            ("device file", [("webui/console", "device", None)], "Unexpected file type"),
            ("hard link to another volume", [("webui/key", "hardlink", f"{ACCOUNT}/data")], "Invalid hard link"),
            ("hard link with parent segment", [("webui/key", "hardlink", "webui/../x")], "Invalid hard link"),
            ("link traversal", [("webui/link", "symlink", "."), ("webui/link/file", "file", b"")], "traverses"),
            ("absolute link", [("webui/key", "symlink", "/run/secrets/terminal-server-key")], "Invalid symbolic link"),
            ("link above the volume", [("webui/etc", "symlink", "../../../etc")], "Invalid symbolic link"),
            ("link to another volume", [("webui/data", "symlink", f"../{ACCOUNT}")], "Invalid symbolic link"),
        ):
            with self.subTest(label):
                write_members(self.path, *base, *members)
                with self.assertRaisesRegex(transfer.TransferError, message):
                    transfer.validate_volume_payload(self.path, volumes)

        # A volume member that is a file, or a missing volume, is refused.
        write_members(self.path, ("webui", "file", b""), (ACCOUNT, "dir", None))
        with self.assertRaisesRegex(transfer.TransferError, "Unexpected file type"):
            transfer.validate_volume_payload(self.path, volumes)
        write_members(self.path, ("webui", "dir", None))
        with self.assertRaisesRegex(transfer.TransferError, "missing data"):
            transfer.validate_volume_payload(self.path, volumes)

    # The outer archive members and hashes must match loaf.json exactly.
    def test_archive_members_must_match_the_manifest(self):
        settings = io.BytesIO()
        with tarfile.open(fileobj=settings, mode="w") as config_tar:
            entry = tarfile.TarInfo("config/luntu.ini")
            entry.size = len(b"[openwebui]\n")
            config_tar.addfile(entry, io.BytesIO(b"[openwebui]\n"))
        payload = settings.getvalue()
        member = {"path": "config.tar", "size": len(payload), "sha256": sha256(payload).hexdigest()}
        manifest = {"format": transfer.ARCHIVE_FORMAT, "version": transfer.ARCHIVE_VERSION, "deployment": "",
                    "items": [{"type": "config", "members": [member]}]}
        encoded = json.dumps(manifest).encode()
        archive = self.root / "archive.tar.gz"

        # Member-level layout and hash errors fail while unpacking.
        for label, members, message in (
            ("unknown member", [(transfer.MANIFEST, encoded), ("config.tar", payload), ("notes.tar", b"")],
             "Unexpected member"),
            ("duplicate member", [(transfer.MANIFEST, encoded), ("config.tar", payload), ("config.tar", payload)],
             "Unexpected member"),
            ("missing member", [(transfer.MANIFEST, encoded)], "is missing config.tar"),
            ("changed member", [(transfer.MANIFEST, encoded), ("config.tar", payload[:-1] + b"!")], "verification failed"),
        ):
            with self.subTest(label):
                write_archive(archive, members)
                opened = transfer.open_archive(archive)
                with self.assertRaisesRegex(transfer.TransferError, message), redirect_stderr(io.StringIO()):
                    transfer.unpack(opened, self.root, set())

        # Manifest-level format and item errors fail when the archive is opened.
        for label, change, message in (
            ("not loaf", {"format": "other"}, "not a loaf archive"),
            ("older format", {"version": 1}, "uses archive format 1"),
            ("retired login type", {"items": [{"type": "login", "members": [{**member, "path": "login.tar"}]}]},
             "Import it with the loaf release that created the export"),
            ("member outside its type", {"items": [{"type": "config", "members": [{**member, "path": "images.tar"}]}]},
             "unexpected member"),
            ("negative size", {"items": [{"type": "config", "members": [{**member, "size": -1}]}]}, "unexpected member"),
            ("invalid deployment", {"deployment": "../x"}, "Invalid loaf.json"),
        ):
            with self.subTest(label):
                write_archive(archive, [(transfer.MANIFEST, json.dumps({**manifest, **change}).encode())])
                with self.assertRaisesRegex(transfer.TransferError, message):
                    transfer.open_archive(archive)

    # Older images-only archives may still carry the retired login image.
    def test_archive_rejects_retired_login_image(self):
        payload = image_payload([*transfer.image_names("loaf-recovery"), "loaf/login:recovery"])
        with self.assertRaisesRegex(transfer.TransferError, "Import it with the loaf release that created the export"):
            transfer.check_member("images.tar", io.BytesIO(payload))

    # Terminal volume names and ownership labels derive from the deployment namespace.
    def test_terminal_volume_name_and_labels_follow_the_deployment(self):
        self.assertEqual(transfer.terminal_volume("loaf-v2"), "loaf-v2-terminals")
        self.assertEqual(transfer.terminal_volume_labels("loaf"),
                         {"loaf.terminal.project": "loaf", "loaf.terminal.users": "true"})

    # Build a plain model store with one manifest and one referenced blob.
    def model_members(self, manifest_value, blob=b"weights", *, size=None, digest=None):
        digest = digest or f"sha256:{sha256(blob).hexdigest()}"
        manifest = manifest_value if isinstance(manifest_value, bytes) else json.dumps(manifest_value or {
            "config": {"digest": digest, "size": len(blob) if size is None else size}, "layers": [],
        }).encode()

        return [
            ("models", "dir", None), ("models/blobs", "dir", None),
            (f"models/blobs/{digest.replace(':', '-')}", "file", blob),
            ("models/manifests/registry.ollama.ai/library/example/latest", "file", manifest),
        ]

    # A plain model manifest must reference complete, correctly sized blobs.
    def test_plain_model_manifest_requires_complete_blobs(self):
        write_members(self.path, *self.model_members(None), ("config", "dir", None),
                      ("config/example.model", "file", b"FROM /ollama/models/blobs/x\n"))
        transfer.validate_model_archive(self.path)

        # Broken manifests, blobs and member types are all rejected.
        missing = self.model_members(None)
        del missing[2]
        for label, members, message in (
            ("missing blob", missing, "Missing or incomplete blob"),
            ("size mismatch", self.model_members(None, size=1), "Missing or incomplete blob"),
            ("invalid digest", self.model_members(None, digest="md5:abc"), "Invalid blob digest"),
            ("oversized manifest", self.model_members(b" " * (transfer.COPY_BUFFER + 1)), "exceeds 1 MiB"),
            ("manifest type", self.model_members(b"[]"), "Expected a model manifest object"),
            ("missing models", [("config", "dir", None)], "missing the models directory"),
            ("top-level file", [("models", "file", b"")], "Expected a directory"),
            ("link outside v2 tags", [("models", "dir", None), ("models/x", "symlink", "/etc")],
             "Unexpected model archive member"),
            ("file below a file", [("models", "dir", None), ("models/a", "file", b""), ("models/a/b", "file", b"")],
             "non-directory parent"),
        ):
            with self.subTest(label):
                write_members(self.path, *members)
                with self.assertRaisesRegex(transfer.TransferError, message):
                    transfer.validate_model_archive(self.path)

    # Checkout staging refuses absolute, reserved and duplicate paths.
    def test_checkout_refuses_reserved_absolute_and_duplicate_paths(self):
        for name in ("/etc/passwd", "docs/../../outside", "dist/loaf", "data/dist/loaf", "data/install-cache/pkg",
                     "data/tests/runtime_measurements.json", "exports/x", ".loaf-restore-x/y",
                     "loaf", "docs"):
            with self.subTest(name):
                members = [("docs", "dir", None), (name, "dir" if name == "docs" else "file", None if name == "docs" else b"")]
                write_members(self.path, *members)
                checkout = self.root / "checkout"
                shutil.rmtree(checkout, ignore_errors=True)
                with self.assertRaisesRegex(transfer.TransferError, "Invalid checkout path"):
                    transfer.stage_checkout(self.path, checkout)

    # A chain of symlinks that finally leaves the checkout is refused at staging.
    def test_checkout_refuses_a_chained_symlink_that_resolves_outside(self):
        write_members(self.path, ("docs/deep", "dir", None), ("docs/deep/alias", "symlink", ".."),
                      ("docs/escape", "symlink", "deep/alias/../../outside"),
                      ("python-package/pyproject.toml", "file", b""))
        with self.assertRaisesRegex(transfer.TransferError, "Checkout link leaves the checkout"):
            transfer.stage_checkout(self.path, self.root / "checkout")


class FailedArchiveTests(unittest.TestCase):
    """A disk that is full at the first byte gives its own error and no second one when Python discards the gzip writer."""

    def test_a_full_disk_is_the_only_error(self):
        cheap(self)
        original = transfer.HashingWriter.write
        for password in (None, "Entered-Password-1"):
            ignored, calls = [], []

            def write(writer, data):
                calls.append(data)
                if len(calls) == 1:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return original(writer, data)

            with self.subTest(encrypted=password is not None), TemporaryDirectory() as name, \
                    patch.object(sys, "unraisablehook", ignored.append), patch.object(transfer.HashingWriter, "write", write):
                with self.assertRaisesRegex(OSError, "No space left"):
                    transfer.write_archive(Path(name), Path(name, "x.tar.gz"), {"items": []}, 1, password=password)
                gc.collect()
                self.assertEqual([str(problem.exc_value) for problem in ignored], [])


# Config exports keep the secrets folder out, whatever its files are called (CFG-5).
class ConfigExportSecretTests(unittest.TestCase):
    # Only settings, Modelfiles and APT sources are archived, so a leftover secret file stays out, also behind a link.
    def test_config_archive_takes_only_configuration_files(self):
        with TemporaryDirectory(prefix="loaf-config-secrets-") as folder:
            config_dir = Path(folder) / "config"
            for name in ("luntu.ini", "extra.sources", "models/blue.model", "old/terminal-server.secret", "old/accounts.passwords"):
                (config_dir / name).parent.mkdir(parents=True, exist_ok=True)
                (config_dir / name).write_text("fixture\n", encoding="utf-8")
            archive = Path(folder) / "config.tar"
            transfer.archive_config(config_dir, archive)
            with tarfile.open(archive) as saved:
                self.assertEqual(saved.getnames(), ["config/extra.sources", "config/luntu.ini", "config/models/blue.model"])
            (config_dir / "linked.ini").symlink_to("old/terminal-server.secret")
            with self.assertRaisesRegex(transfer.TransferError, "links to old/terminal-server.secret"):
                transfer.archive_config(config_dir, archive)


# Restore requires an MCPO image that built the backup's tools for the target platform.
class McpoImageCheckTests(unittest.TestCase):
    """Restore requires an MCPO image that built the backup's tools for the target Docker platform."""

    # Run the image check with a fixed Docker platform and optional local image.
    def check(self, saved, local=None, platform="linux/amd64"):
        # Answer the platform probe and the local image lookup separately.
        def output(command, **_):
            return platform + "\n" if command[:2] == ["docker", "version"] else local

        # Both the checksum and the platform must match the archived tools.
        with patch.object(transfer.subprocess, "check_output", side_effect=output), \
                patch.object(transfer, "local_image", return_value=local is not None):
            transfer.check_mcpo_image(Path("."), "loaf", {transfer.mcpo.image_identity(["tools"])}, saved)

    # The archived or local MCPO image must match the tools and platform.
    def test_archived_or_local_image_must_match_the_tools_and_platform(self):
        image = transfer.mcpo.image_name("loaf")
        tools = transfer.mcpo.image_identity(["tools"])

        # Archived images for a different platform or local images for other tools fail.
        self.check({image: {tools: "linux/amd64"}})
        self.check({image: {tools: "linux/amd64/v3"}})
        with self.assertRaisesRegex(transfer.TransferError, "no MCPO image for the target Docker platform linux/arm64"):
            self.check({image: {tools: "linux/amd64"}}, platform="linux/arm64")
        self.check(None, local='linux/amd64 ["tools"]')
        with self.assertRaisesRegex(transfer.TransferError, "does not match the export's tools"):
            self.check(None, local='linux/amd64 ["other"]')
        with self.assertRaisesRegex(transfer.TransferError, "Import the images first"):
            self.check(None)


# Progress output varies between an interactive terminal and a redirected stream.
class ProgressTests(unittest.TestCase):
    # Elapsed readiness time is printed only when not drawing for a terminal.
    def test_readiness_wait_reports_elapsed_time_only_outside_a_terminal(self):
        for terminal, expected in ((False, True), (True, False)):
            with self.subTest(terminal=terminal), redirect_stderr(io.StringIO()) as errors, \
                    patch.object(sys.stderr, "isatty", return_value=terminal, create=True):
                with wait_status("Waiting for services", interval=0.01):
                    sleep(0.1)
            # Compose redraws its terminal display; an extra line there would duplicate it.
            self.assertEqual("Waiting for services (0s elapsed)." in errors.getvalue(), expected, errors.getvalue())

    # Export reports waiting and throughput before the producer closes its pipe.
    def test_image_export_reports_wait_and_throughput_before_the_pipe_closes(self):
        # The child waits for a status refresh, then for a small write to be
        # measured before it closes stdout. A full-buffer read would deadlock.
        script = """\
from pathlib import Path
import sys
from time import monotonic, sleep

def wait_for(marker):
    deadline = monotonic() + 5
    while not Path(marker).exists():
        if monotonic() >= deadline:
            sys.exit(f"No progress marker: {marker}")
        sleep(0.01)

wait_for("waiting")
sys.stdout.buffer.write(b"x" * 4096)
sys.stdout.buffer.flush()
wait_for("measured")
"""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            waiting = root / "waiting"
            measured = root / "measured"

            # Signal the child once the expected status and throughput lines appear.
            class Output(io.StringIO):
                waits = 0

                def write(self, line):
                    if "0 B  0 B/s" in line and "waiting for Docker" in line:
                        self.waits += 1
                        if self.waits == 2:
                            waiting.touch()
                    if "4.0 KiB  " in line and "waiting for Docker" not in line and "done" not in line:
                        measured.touch()
                    return super().write(line)

            # Keep the test fast by shortening the status refresh interval.
            def fast_progress(*args, **kwargs):
                progress = Progress(*args, **kwargs)
                progress.interval = 0.01
                return progress

            # The archive must contain exactly the bytes the child wrote.
            archive = root / "images.tar"
            with redirect_stderr(Output()) as output, patch("loaf.transfer.Progress", side_effect=fast_progress):
                transfer.docker_archive(root, [sys.executable, "-c", script], archive, "Save images.tar")
            self.assertEqual(archive.read_bytes(), b"x" * 4096)
            self.assertTrue(measured.exists())
            self.assertTrue(output.getvalue().rstrip().endswith("done"))

    # Backup progress has stages, each stage's processed data percentage and the total ETA.
    def test_stage_progress_reports_stages_data_percentages_and_total_eta(self):
        lines = []
        tracker = StageProgress([("Collect project files", 1000), ("Write export archive", 2000)], 1000.0,
                                lines.append, interval=0)
        tracker.start(0)
        tracker.advance(250)
        tracker.finish(0)
        tracker.start(1)
        tracker.advance(1000)
        tracker.finish(1)
        tracker.done()
        self.assertIn("0% · Stage 1/2 Collect project files: 0% (0 B / 1000 B) · Total ETA 3 s", lines)
        self.assertIn("8% · Stage 1/2 Collect project files: 25% (250 B / 1000 B) · Total ETA 3 s", lines)
        self.assertIn("33% · Stage 1/2 Collect project files: 100% (1000 B / 1000 B) · Total ETA 2 s", lines)
        self.assertIn("66% · Stage 2/2 Write export archive: 50% (1000 B / 2.0 KiB) · Total ETA 1 s", lines)
        self.assertEqual(lines[-1], "100% · Stage 2/2 Write export archive: 100% (2.0 KiB / 2.0 KiB)")

    # A backup with a progress callback uses the probe speed and reports real stage percentages.
    def test_backup_reports_completed_stage_progress_with_a_probe_eta(self):
        lines = []
        with TemporaryDirectory() as folder, \
                patch.object(transfer, "probe_backup_rate", return_value=1_000_000) as probe, \
                patch.object(transfer.luntu, "stored_settings", return_value=None):
            root = Path(folder)
            project = root / "project"
            (project / "config").mkdir(parents=True)
            (project / "config/luntu.ini").write_text("[openwebui]\nport = 8818\n", encoding="utf-8")
            (project / "compose.yml").write_text("services: {}\n", encoding="utf-8")
            transfer.backup(project, root / "out" / "progress.tar.gz", lambda: None, types=("config",),
                            namespace=config.DEPLOYMENT, config_dir=project / "config",
                            on_progress=lines.append)
            manifest = json.loads(read_members(root / "out" / "progress.tar.gz")["loaf.json"])
        probe.assert_called_once()
        self.assertEqual(lines[0].split(" · ")[0], "0%")
        self.assertIn("Stage 1/2 Collect project files:", lines[0])
        self.assertIn("Total ETA", lines[0])
        self.assertEqual(lines[-1].split(" · ")[0], "100%")
        self.assertIn("Stage 2/2 Write export archive: 100%", lines[-1])
        self.assertEqual(manifest["client"], "cli")
        self.assertNotEqual(manifest["loaf"], "unknown")

    # A restore reports the check, project files and archive stages with a probe ETA.
    def test_restore_reports_stage_progress_with_a_probe_eta(self):
        lines = []
        with TemporaryDirectory() as folder, \
                patch.object(transfer, "probe_backup_rate", return_value=1_000_000), \
                patch.object(transfer.luntu, "stored_settings", return_value=None):
            root = Path(folder)
            source, target = root / "source", root / "target"
            (source / "config").mkdir(parents=True)
            (source / "config/luntu.ini").write_text("[openwebui]\nport = 8818\n", encoding="utf-8")
            (source / "compose.yml").write_text("services: {}\n", encoding="utf-8")
            archive_path = root / "out" / "restore-progress.tar.gz"
            transfer.backup(source, archive_path, lambda: None, types=("config",), namespace=config.DEPLOYMENT,
                            config_dir=source / "config")
            archive = transfer.open_archive(archive_path, minimum=1, verify_launcher=False)
            transfer.restore(target, archive, ("config",), namespace=config.DEPLOYMENT, settings=config.Settings(),
                             configuration=((), target / "config", ""), on_progress=lines.append)
        self.assertEqual(lines[0].split(" · ")[0], "0%")
        self.assertIn("Stage 1/2 Check export archive:", lines[0])
        self.assertIn("Total ETA", lines[0])
        self.assertTrue(any("Stage 2/2 Import project files: 100%" in line for line in lines))
        self.assertEqual(lines[-1].split(" · ")[0], "100%")

    # A terminal gets in-place bar redraws and a final newline.
    def test_terminal_redraws_bar_and_finishes_with_a_newline(self):
        # Pretend that the captured stream is an interactive terminal.
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        with (
            redirect_stderr(Terminal()) as terminal,
            patch("loaf.progress.get_terminal_size", return_value=os.terminal_size((80, 24))),
            patch("loaf.progress.monotonic", side_effect=[0, 1, 2, 3]),
        ):
            with Progress("Load images.tar", 2048) as progress:
                progress.advance(1024)
                progress.advance(1024)
        output = terminal.getvalue()
        self.assertIn("\rLoad images.tar: [#####-----]  50%", output)
        self.assertIn("100% 2.0 KiB/2.0 KiB", output)
        self.assertTrue(output.rstrip().endswith("done"))
        self.assertTrue(output.endswith("\n"))


# Volume restore refuses populated target volumes and cleans partial extractions (RST-3).
@unittest.skipUnless(os.name == "posix" and shutil.which("tar"), "Requires a POSIX shell and tar.")
class VolumeRestoreTests(unittest.TestCase):
    # A populated volume stays untouched, and a truncated tar leaves no partial files.
    def test_populated_volume_is_preserved_and_partial_extract_is_cleaned(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            webui = root / "webui"
            workspace = root / "workspace"
            webui.mkdir()
            workspace.mkdir()
            existing = webui / "account"
            existing.write_bytes(b"existing")

            # Run the real restore script against the temporary transfer root.
            script = transfer.RESTORE_VOLUMES.replace("/transfer", '"$TRANSFER_ROOT"')
            options = dict(env={**os.environ, "TRANSFER_ROOT": str(root)}, capture_output=True)
            arguments = ["sh", "-c", script, "restore", str(webui), str(workspace)]
            result = subprocess.run(arguments, input=b"", **options)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"requires empty volumes", result.stderr)
            self.assertEqual(existing.read_bytes(), b"existing")

            existing.unlink()
            # A tar header followed by truncated content forces a partial file
            # to be extracted before tar exits with an error.
            data = b"x" * 1024
            payload = tar_payload("webui/model", data)
            result = subprocess.run(arguments, input=payload[:600], **options)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((list(webui.iterdir()), list(workspace.iterdir())), ([], []))
            result = subprocess.run(arguments, input=payload, **options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((webui / "model").read_bytes(), data)


# CFG-5: the script that exports a service database without loaf's secrets, on real SQLite files.
class CleanDatabaseTests(unittest.TestCase):
    SECRET = "f" * 24 + "0123456789abcdef"

    def clean(self, kind, member, statements, *, wal=False):
        with TemporaryDirectory() as folder:
            source = Path(folder, member)
            source.parent.mkdir()
            db = sqlite3.connect(source, isolation_level=None)
            if wal:
                db.execute("PRAGMA journal_mode = WAL")
            for statement in statements:
                db.execute(*statement) if isinstance(statement, tuple) else db.execute(statement)
            before = {path.name: path.read_bytes() for path in source.parent.iterdir()}
            self.assertIn(self.SECRET.encode(), b"".join(before.values()))
            result = subprocess.run([sys.executable, "-c", transfer.CLEAN_DATABASE, kind, folder, member],
                                    capture_output=True, check=True)
            self.assertEqual({path.name: path.read_bytes() for path in source.parent.iterdir()}, before)
            db.close()
            self.assertNotIn(self.SECRET.encode(), result.stdout)
            with tarfile.open(fileobj=io.BytesIO(result.stdout)) as members:
                self.assertEqual(members.getnames(), [member])
                copy = Path(folder, "copy.db")
                copy.write_bytes(members.extractfile(member).read())
            loaded = sqlite3.connect(":memory:")
            with closing(sqlite3.connect(copy)) as db:
                db.backup(loaded)
            return loaded

    def test_openlit_loses_the_connection_password_and_the_first_administrators_hash(self):
        for wal in (False, True):
            with self.subTest(wal=wal), closing(self.clean("telemetry", "data/data.db", (
                    "CREATE TABLE databaseconfig (id TEXT, host TEXT, password TEXT)",
                    'CREATE TABLE users (id TEXT, password TEXT, "createdAt" DATETIME)',
                    ("INSERT INTO databaseconfig VALUES ('a', 'insight-openlit-clickhouse', ?), ('b', 'elsewhere', 'mine')",
                     (self.SECRET,)),
                    ("INSERT INTO users VALUES ('second', 'own', 2), ('first', ?, 1)", (self.SECRET,)),
                    # A value that was deleted before stays in the file's freed pages.
                    ("INSERT INTO databaseconfig VALUES ('c', 'elsewhere', ?)", (self.SECRET * 400,)),
                    "DELETE FROM databaseconfig WHERE id = 'c'"), wal=wal)) as db:
                self.assertEqual(db.execute("SELECT id, password FROM databaseconfig ORDER BY id").fetchall(),
                                 [("a", None), ("b", "mine")])
                self.assertEqual(db.execute("SELECT id, password FROM users ORDER BY id").fetchall(),
                                 [("first", None), ("second", "own")])

    def test_open_webui_loses_only_the_key_of_loafs_terminal(self):
        entries = [{"id": "loaf-terminal", "key": self.SECRET, "enabled": False}, {"id": "own", "key": "mine"}]
        for name in ("machines.connections", "terminal_server.connections"):
            with self.subTest(name=name), closing(self.clean("chats", "webui/webui.db", (
                    "CREATE TABLE config (key TEXT, value JSON)", "CREATE TABLE chat (id TEXT)",
                    "INSERT INTO chat VALUES ('kept')",
                    ("INSERT INTO config VALUES (?, ?)", (name, json.dumps(entries)))))) as db:
                self.assertEqual(json.loads(db.execute("SELECT value FROM config").fetchone()[0]),
                                 [{**entries[0], "key": ""}, entries[1]])
                self.assertEqual(db.execute("SELECT id FROM chat").fetchall(), [("kept",)])

    def test_a_volume_without_a_database_adds_nothing(self):
        with TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, "-c", transfer.CLEAN_DATABASE, "chats", folder, "webui/webui.db"],
                                    capture_output=True, check=True)
        with tarfile.open(fileobj=io.BytesIO(result.stdout)) as members:
            self.assertEqual(members.getnames(), [])
