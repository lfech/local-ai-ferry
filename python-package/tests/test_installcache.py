"""The recorded hashes of the installer cache: only what loaf on this host put there is installed."""

from contextlib import redirect_stderr, redirect_stdout
import errno
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from loaf import assets, installcache, setup, transfer


class InstallerCacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-cache-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.root = installcache.cache_root(self.project)
        self.errors, self.output = StringIO(), StringIO()
        for redirect in (redirect_stderr(self.errors), redirect_stdout(self.output)):
            self.enter(redirect)

    def enter(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    # Put a file into the cache, with its hash in the record unless recorded is false.
    def cached(self, name, content=b"package", *, recorded=True):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        if recorded:
            installcache.record(self.project, {path: sha256(content).hexdigest()})
        return path

    def test_only_recorded_and_unchanged_files_are_copied(self):
        good = self.cached("deb/nvidia/good.deb")
        changed = self.cached("deb/nvidia/changed.deb")
        changed.write_bytes(b"exchanged")
        unknown = self.cached("deb/nvidia/unknown.deb", recorded=False)
        link = self.root / "deb/nvidia/link.deb"
        link.symlink_to(good)

        with installcache.trusted_copies(self.project, [good, changed, unknown, link]) as (folder, refused):
            self.assertEqual([path.name for path in folder.iterdir()], ["good.deb"])
            # A later exchange in the cache does not reach the copy.
            good.write_bytes(b"exchanged")
            self.assertEqual((folder / "good.deb").read_bytes(), b"package")
            self.assertEqual(set(refused), {changed, unknown, link})
        self.assertFalse(folder.exists())
        self.assertIn("changed.deb differs from its recorded hash", self.errors.getvalue())
        self.assertIn("unknown.deb has no recorded hash", self.errors.getvalue())

    def test_the_record_is_outside_the_folder_that_the_guard_writes_and_forgets_removed_files(self):
        first, second = self.cached("wheels/a.whl"), self.cached("deb/python/b.deb")
        record = assets.data_path(self.project, installcache.RECORD)
        self.assertFalse(record.is_relative_to(self.root))
        first.unlink()
        installcache.record(self.project, {second: sha256(b"package").hexdigest()})
        self.assertEqual(set(json.loads(record.read_text())), {"deb/python/b.deb"})
        # Containers use the test repository, and the build checks its runtimes, so neither is recorded.
        self.cached("deb/test-repository/c.deb")
        self.cached("python/runtime.tar.gz")
        self.assertEqual(set(installcache.load(self.project)), {"deb/python/b.deb"})

    def test_a_damaged_record_is_an_error_and_not_an_empty_one(self):
        record = assets.data_path(self.project, installcache.RECORD)
        record.parent.mkdir(parents=True)
        for content in ("{", "[]", '{"wheels/a.whl": 1}'):
            record.write_text(content)
            with self.subTest(content=content), self.assertRaisesRegex(setup.SetupError, "Cannot read the hashes"):
                installcache.load(self.project)

    def test_the_guard_restores_without_a_record_and_other_errors_are_reported(self):
        path = self.cached("wheels/a.whl", recorded=False)
        digest = {path: sha256(b"package").hexdigest()}
        with patch.object(installcache, "TemporaryDirectory", side_effect=OSError(errno.EROFS, "Read-only file system")):
            installcache.record(self.project, digest)
        self.assertIn("--accept-cache", self.errors.getvalue())
        self.assertEqual(installcache.load(self.project), {})
        with patch.object(installcache, "TemporaryDirectory", side_effect=OSError(errno.ENOSPC, "No space")), \
                self.assertRaises(OSError):
            installcache.record(self.project, digest)

    def test_accepting_prints_and_records_the_current_hashes(self):
        self.cached("wheels/known.whl")
        self.cached("wheels/new.whl", b"new", recorded=False)
        installcache.accept(self.project)
        self.assertIn(f"{sha256(b'new').hexdigest()}  wheels/new.whl", self.output.getvalue())
        self.assertNotIn("known.whl", self.output.getvalue())
        self.assertEqual(installcache.problems(self.project), {})

    # Docker's packages: replaced online, refused offline, and never installed from the changed cache.
    def test_changed_docker_packages_are_downloaded_again_or_refused(self):
        package = self.cached("deb/docker/trixie-amd64/docker.io.deb")
        index = self.cached("deb/docker/trixie-amd64/Packages", b"Package: docker.io\nVersion: 1\n")
        package.write_bytes(b"exchanged")

        def download(project, cache, suite):
            package.write_bytes(b"package")

        with patch.object(setup, "docker_release", return_value="trixie"), \
                patch.object(setup, "docker_cache", return_value=index.parent), \
                patch.object(setup.shutil, "which", return_value=None), \
                patch.object(setup, "installed_docker", return_value={}), \
                patch.object(setup, "install_docker_packages") as install, \
                patch.object(setup, "download_docker_packages", side_effect=download) as downloaded:
            with self.assertRaisesRegex(setup.PartUnavailable, "--accept-cache"):
                setup.prepare_docker(self.project, allow_downloads=False)
            install.assert_not_called()
            downloaded.side_effect = subprocess.CalledProcessError(100, "apt-get")
            with self.assertRaisesRegex(setup.SetupError, "download failed.*--accept-cache"):
                setup.prepare_docker(self.project)
            install.assert_not_called()
            downloaded.side_effect = download
            setup.prepare_docker(self.project)
            self.assertNotEqual(install.call_args.args[0], index.parent)

    # A changed toolkit package is neither installed nor recorded as one that loaf collected.
    def test_a_changed_toolkit_package_is_not_taken_as_the_installed_version(self):
        installed = dict.fromkeys(setup.TOOLKIT_PACKAGES, ("1", "amd64"))
        paths = [self.cached(f"deb/nvidia/{name}_1_amd64.deb") for name in installed]
        paths[0].write_bytes(b"exchanged")

        def packages(directories, names=setup.TOOLKIT_PACKAGES):
            for directory in directories:
                for path in sorted(directory.glob("*.deb")):
                    yield tuple(path.stem.split("_")), path

        with patch.object(setup.shutil, "which", return_value="/usr/bin/tool"), \
                patch.object(setup, "APT_CACHE", self.project / "apt"), \
                patch.object(setup, "installed_toolkit", return_value=installed), \
                patch.object(setup, "deb_packages", side_effect=packages):
            with self.assertRaises(setup.PartUnavailable):
                setup.install_toolkit(self.project, allow_downloads=False)
            self.assertEqual(set(installcache.problems(self.project)), {paths[0]})
            (self.project / "apt").mkdir()
            (self.project / "apt" / paths[0].name).write_bytes(b"package")
            setup.install_toolkit(self.project, allow_downloads=False)
        self.assertEqual(paths[0].read_bytes(), b"package")
        self.assertEqual(installcache.problems(self.project), {})

    def test_an_import_records_what_it_checked_and_an_export_refuses_changed_packages(self):
        staged = self.project / "staged.deb"
        staged.write_bytes(b"package")
        target = self.cached("deb/nvidia/a.deb", b"exchanged after the import", recorded=False)
        transfer.record_installers(self.project, [(staged, target)])
        # The hash is that of the checked content, so the exchange is found.
        self.assertIn("differs", installcache.problems(self.project)[target])
        with patch.object(transfer, "installer_entries", return_value=[]), \
                self.assertRaisesRegex(transfer.TransferError, "a.deb differs from its recorded hash"):
            transfer.archive_installers(self.project, self.project / "installers.tar", prepare_wheels=False)

    def test_a_package_that_nobody_vouched_for_is_not_trusted_after_an_export_and_import(self):
        target = self.cached("deb/nvidia/a.deb", b"planted", recorded=False)
        self.cached("deb/nvidia/b.deb", b"known")
        with patch.object(transfer, "installer_entries", return_value=[]):
            self.assertEqual(transfer.archive_installers(self.project, self.project / "installers.tar", prepare_wheels=False),
                             ["deb/nvidia/a.deb"])
        # The destination had a trusted file of that name before.
        installcache.accept(self.project)
        transfer.record_installers(self.project, [(target, target)], ["deb/nvidia/a.deb"])
        self.assertEqual(set(installcache.problems(self.project)), {target})

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "Needs a user without root.")
    def test_an_unreadable_file_is_left_out(self):
        path = self.cached("wheels/a.whl")
        path.chmod(0)
        with installcache.trusted_copies(self.project, [path], quiet=True) as (folder, refused):
            self.assertEqual(list(folder.iterdir()), [])
            self.assertIn("cannot be read", refused[path])
