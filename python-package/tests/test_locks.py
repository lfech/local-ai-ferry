"""Offline checks of the runtime cleanup lock, including the descriptor the standalone launcher passes on."""

import errno
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from loaf import locks


# LCH-1, RUI-10
class ReadOnlyProjectLockTests(unittest.TestCase):
    """The command guard sees the project read-only and still excludes the launchers of the host."""

    def test_a_read_only_project_shares_the_lock_of_the_host(self):
        with tempfile.TemporaryDirectory(prefix="loaf-lock-") as name:
            project, opened = Path(name), os.open

            def read_only(path, flags, *mode):
                if flags & (os.O_RDWR | os.O_CREAT):
                    raise OSError(errno.EROFS, "Read-only file system", str(path))
                return opened(path, flags, *mode)

            with locks.project_lock(project):
                with patch.object(os, "open", read_only), self.assertRaises(locks.AlreadyRunningError), locks.project_lock(project):
                    pass
            with patch.object(os, "open", read_only), patch.object(locks, "share_with_group") as share, locks.project_lock(project):
                share.assert_not_called()
                with self.assertRaises(locks.AlreadyRunningError), patch.object(os, "open", opened), locks.project_lock(project):
                    pass

    def test_another_users_lock_in_a_shared_folder_opens_without_creating_it(self):
        with tempfile.TemporaryDirectory(prefix="loaf-lock-") as name:
            project, opened = Path(name), os.open

            # fs.protected_regular=2: no O_CREAT for another user's file in a sticky folder that the group writes.
            def protected(path, flags, *mode):
                if flags & os.O_CREAT:
                    raise PermissionError(errno.EACCES, "Permission denied", str(path))
                return opened(path, flags, *mode)

            # Without a lock file the folder itself refuses, which stays a permission error.
            with patch.object(os, "open", protected), self.assertRaises(PermissionError), locks.project_lock(project):
                pass
            with locks.project_lock(project):
                with patch.object(os, "open", protected), self.assertRaises(locks.AlreadyRunningError), locks.project_lock(project):
                    pass
            with patch.object(os, "open", protected), locks.project_lock(project):
                pass

    def test_a_missing_lock_in_a_read_only_project_names_the_command_that_creates_it(self):
        with tempfile.TemporaryDirectory(prefix="loaf-lock-") as name:
            opened = os.open

            def read_only(path, flags, *mode):
                if flags & os.O_CREAT:
                    raise OSError(errno.EROFS, "Read-only file system", str(path))
                return opened(path, flags, *mode)

            with patch.object(os, "open", read_only), self.assertRaisesRegex(OSError, "loaf run luntu"), \
                    locks.project_lock(Path(name)):
                pass


# LCH-1
class RuntimeCleanupLockTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-lock-")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.path = self.home / locks.RUNTIME_LOCK
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("LOAF_RUNTIME_LOCK_FD", None)

    def test_lock_is_taken_exclusively_and_released_afterwards(self):
        with locks.runtime_cleanup_lock(self.home):
            self.assertTrue(self.path.is_file())
            with self.assertRaisesRegex(locks.AlreadyRunningError, "Wait for it to finish"):
                with locks.runtime_cleanup_lock(self.home):
                    self.fail("the lock must be exclusive")
        # The file stays for later waiters, but the lock is free again.
        self.assertTrue(self.path.is_file())
        with locks.runtime_cleanup_lock(self.home):
            pass

    def test_lock_is_released_when_the_body_fails(self):
        with self.assertRaises(RuntimeError), locks.runtime_cleanup_lock(self.home):
            raise RuntimeError("cleanup failed")
        with locks.runtime_cleanup_lock(self.home):
            pass

    def test_a_symlink_or_directory_is_not_followed_or_locked(self):
        target = self.home / "target"
        target.write_text("keep", encoding="utf-8")
        self.path.symlink_to(target)
        with self.assertRaisesRegex(OSError, "regular file"), locks.runtime_cleanup_lock(self.home):
            self.fail("a symlink must be refused")
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")
        self.path.unlink()
        self.path.hardlink_to(target)
        with self.assertRaisesRegex(OSError, "regular file"), locks.runtime_cleanup_lock(self.home):
            self.fail("a file with another link must be refused")

    def test_the_inherited_descriptor_of_the_same_file_is_locked_in_place(self):
        # The launcher holds a shared lock on its descriptor; cleanup upgrades it instead of opening the file again.
        descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_SH)
        os.environ["LOAF_RUNTIME_LOCK_FD"] = str(descriptor)
        with patch.object(locks, "lock_file") as opened, locks.runtime_cleanup_lock(self.home):
            opened.assert_not_called()
            other = os.open(self.path, os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)
            finally:
                os.close(other)

    def test_a_busy_inherited_descriptor_is_reported(self):
        descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, descriptor)
        os.environ["LOAF_RUNTIME_LOCK_FD"] = str(descriptor)
        other = os.open(self.path, os.O_RDWR)
        self.addCleanup(os.close, other)
        fcntl.flock(other, fcntl.LOCK_SH)
        with self.assertRaises(locks.AlreadyRunningError), locks.runtime_cleanup_lock(self.home):
            self.fail("another holder must block the cleanup")

    def test_an_unrelated_or_invalid_descriptor_falls_back_to_the_lock_file(self):
        unrelated = os.open(self.home, os.O_RDONLY)
        self.addCleanup(os.close, unrelated)
        for value in (str(unrelated), "9999", "not-a-number", ""):
            with self.subTest(value=value):
                os.environ["LOAF_RUNTIME_LOCK_FD"] = value
                with patch.object(locks, "lock_file", wraps=locks.lock_file) as opened:
                    with locks.runtime_cleanup_lock(self.home):
                        pass
                opened.assert_called_once()


class DiskStageTests(unittest.TestCase):
    """A killed import leaves its unpacked export behind; the next stage removes it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch.dict(os.environ, TMPDIR=str(self.root))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_only_the_folder_of_a_process_that_is_gone_is_removed(self):
        code = ("import os, sys\nfrom loaf import locks\nwith locks.disk_stage('loaf-restore-') as stage:\n"
                "    (stage / 'images.tar').write_text('x')\n    os.kill(os.getpid(), 9)\n")
        subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(Path(locks.__file__).parents[1])})
        killed, = self.root.iterdir()
        self.assertTrue((killed / "stage/images.tar").is_file())
        # Of an earlier release, or made by somebody else: without the file nothing says that it is stale.
        unknown = self.root / "loaf-restore-unknown"
        unknown.mkdir()
        with locks.disk_stage("loaf-restore-") as first:
            self.assertFalse(killed.exists())
            (first / "models.tar").write_text("y")
            with locks.disk_stage("loaf-restore-") as second:
                self.assertTrue((first / "models.tar").is_file())
                self.assertNotEqual(first, second)
            self.assertEqual(list(first.iterdir()), [first / "models.tar"])
        self.assertEqual(list(self.root.iterdir()), [unknown])

if __name__ == "__main__":
    unittest.main()
