"""Build the Debian package and install it in clean Debian 12 and 13 containers."""

from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path

from tests import ROOT, TESTS_DIR
from tests.docker_support import DOCKER_TESTS, command


@unittest.skipUnless(DOCKER_TESTS and shutil.which("dpkg-deb"), "Set RUN_DOCKER_TESTS=1 on a host with dpkg-deb.")
class DebianPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory(prefix="loaf-deb-")
        cls.addClassCleanup(folder.cleanup)
        cls.output = Path(folder.name)
        # The release build gives the package the standalone executable that system backups carry.
        command(["bash", str(ROOT / "scripts/build-release.sh"), "--debian-only", str(cls.output)], timeout=900,
                env={**os.environ, "LOAF_BUILD_PYTHON": sys.executable})
        package, = cls.output.glob("loaf_*_all.deb")
        shutil.copyfile(package, cls.output / "loaf.deb")
        cls.package = package

    def test_control_fields_conffiles_and_files(self):
        control = command(["dpkg-deb", "--field", str(self.package)])
        self.assertIn("Architecture: all\n", control)
        self.assertIn("Depends: python3 (>= 3.10), docker-ce-cli | docker-cli | docker.io,", control)
        files = command(["dpkg-deb", "--contents", str(self.package)])
        for path in ("./usr/bin/loaf", "./etc/loaf/config.ini", "./etc/loaf/models.ini", "./usr/share/man/man1/loaf.1.gz",
                     "./usr/share/bash-completion/completions/loaf",
                     "./usr/lib/systemd/system/loaf.service", "./usr/share/doc/loaf/copyright",
                     "./usr/lib/python3/dist-packages/loaf/data/debian-package",
                     "./usr/lib/python3/dist-packages/loaf/data/standalone/loaf",
                     "./usr/lib/python3/dist-packages/loaf/data/docs/installation.md"):
            self.assertIn(path, files)
        self.assertNotIn("__pycache__", files)
        self.assertNotIn("-record.md", files)
        conffiles = subprocess.run(
            ["dpkg-deb", "--info", str(self.package), "conffiles"], capture_output=True, text=True, check=True,
        ).stdout
        expected = ["/etc/loaf/config.ini", "/etc/loaf/models.ini"]
        if "./usr/lib/python3/dist-packages/loaf/data/config/mcpo.json" in files:
            self.assertIn("./etc/loaf/mcpo.json", files)
            expected.append("/etc/loaf/mcpo.json")
        self.assertEqual(conffiles.splitlines(), expected)

    def test_package_installs_runs_and_purges_on_debian_12_and_13(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            installs = {
                image: workers.submit(command, [
                    "docker", "run", "--rm", "--pull", "missing",
                    "--mount", f"type=bind,source={self.output},target=/deb,readonly",
                    "--mount", f"type=bind,source={TESTS_DIR / 'debian_package_checks.sh'},target=/checks.sh,readonly",
                    image, "sh", "/checks.sh",
                ], timeout=900)
                for image in ("debian:12-slim", "debian:13-slim")
            }
            for image, install in installs.items():
                with self.subTest(image=image):
                    self.assertIn("Debian package checks passed", install.result())
