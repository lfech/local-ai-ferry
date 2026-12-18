"""Offline checks of what a full cleanup removes from dist/ while the install cache lives there."""

from pathlib import Path
import tempfile
import unittest

from loaf import cleanup, setup


# CLN-1, PKG-1
class DistCleanupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-dist-")
        self.addCleanup(folder.cleanup)
        # A standalone project: settings make it a loaf project without a source tree.
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/config.ini").write_text("", encoding="utf-8")
        self.dist = self.project / "dist"
        self.cache = self.project / setup.INSTALL_CACHE
        (self.cache / "wheels").mkdir(parents=True)

    def put(self, name, data=b"x"):
        path = self.dist / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_full_cleans_each_child_of_dist_but_keeps_the_install_cache(self):
        build, release = self.put("build/output"), self.put("loaf-release.tar.gz")
        targets = cleanup.project_targets(self.project, True)
        self.assertIn(build.parent, targets)
        self.assertIn(release, targets)
        self.assertNotIn(self.dist, targets)
        # The cache is its own target, which loaf clean --full asks about before removing it.
        self.assertIn(self.cache, targets)
        self.assertFalse(any(target.is_relative_to(self.cache) and target != self.cache for target in targets))

    def test_a_plain_clean_leaves_dist_alone(self):
        build = self.put("build/output")
        targets = cleanup.project_targets(self.project, False)
        self.assertFalse(any(target.is_relative_to(self.dist) for target in targets), targets)
        self.assertTrue(build.exists())

    def test_dist_with_protected_names_is_kept(self):
        for name in (".git/HEAD", "exports/saved", "SHA256SUMS", ".env"):
            with self.subTest(name=name):
                protected = self.put(name)
                targets = cleanup.project_targets(self.project, True)
                self.assertFalse(any(target.is_relative_to(self.dist) for target in targets if target != self.cache),
                                 targets)
                self.assertTrue(protected.exists())
                if protected.parent != self.dist:
                    protected.unlink()
                    protected.parent.rmdir()
                else:
                    protected.unlink()

    def test_dist_without_an_install_cache_is_removed_whole(self):
        build = self.put("build/output")
        for path in sorted(self.cache.rglob("*"), reverse=True):
            path.rmdir()
        self.cache.rmdir()
        self.assertIn(self.dist, cleanup.project_targets(self.project, True))
        self.assertTrue(build.exists())

    def test_a_symlinked_dist_is_not_cleaned(self):
        elsewhere = self.project / "elsewhere"
        (elsewhere / "install-cache").mkdir(parents=True)
        (elsewhere / "keep").write_text("x", encoding="utf-8")
        for path in sorted(self.dist.rglob("*"), reverse=True):
            path.rmdir()
        self.dist.rmdir()
        self.dist.symlink_to(elsewhere)
        targets = cleanup.project_targets(self.project, True)
        self.assertFalse(any(target == elsewhere / "keep" or target.is_relative_to(elsewhere) for target in targets))
        self.assertTrue((elsewhere / "keep").exists())


if __name__ == "__main__":
    unittest.main()
