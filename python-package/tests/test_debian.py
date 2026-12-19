"""Build the Debian package and install it in clean Debian 12 and 13 containers."""

from concurrent.futures import ThreadPoolExecutor
import os
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path

from loaf import assets
from loaf.testing import Precondition
from tests import ROOT, TESTS_DIR
from tests.docker_support import DOCKER_ENGINE, DOCKER_TESTS, command


# Precondition probe: the standalone build needs Linux amd64 and its tools.
def check_debian_build_host():
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise AssertionError("The Debian package test builds the standalone executable on Linux amd64.")
    missing = [tool for tool in ("bash", "openssl") if not shutil.which(tool)]
    if missing:
        raise AssertionError(f"Install the Debian package build tools: {', '.join(missing)}.")


# Detect default files modified in the working tree but not committed.
def uncommitted_default_config():
    """Name the default files that the package build leaves out because Git holds an older version."""
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        return []
    paths = [f"config/{name}" for name in ("config.ini", "models.ini", "mcpo.json")]
    changed = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", *paths], cwd=ROOT,
                             capture_output=True, text=True, check=False)
    return changed.stdout.split()


# PKG-1, PKG-3, CFG-6
@unittest.skipUnless(DOCKER_TESTS and shutil.which("dpkg-deb"), "Set RUN_DOCKER_TESTS=1 on a host with dpkg-deb.")
class DebianPackageTests(unittest.TestCase):
    preconditions = (DOCKER_ENGINE, Precondition("Debian package build host", check_debian_build_host))

    # Build one release package that every test can inspect and install.
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory(prefix="loaf-deb-")
        cls.addClassCleanup(folder.cleanup)
        cls.output = Path(folder.name)
        source = ROOT
        if assets.debian_package():
            # The installed verification sources are read-only. Build in a disposable copy.
            source = cls.output / "source"
            shutil.copytree(ROOT, source, symlinks=True)
        # The release build gives the package the standalone executable that system backups carry.
        environment = dict(os.environ, LOAF_BUILD_PYTHON=sys.executable)
        environment.pop("LOAF_SIGNING_KEY_FILE", None)
        command(["bash", str(source / "scripts/build-release.sh"), "--debian-only", str(cls.output)], timeout=900,
                cwd=source, env=environment)
        package, = cls.output.glob("loaf_*_all.deb")
        shutil.copyfile(package, cls.output / "loaf.deb")
        cls.package = package

    # Metadata, file list and conffiles must match the packaging contract.
    def test_control_fields_conffiles_and_files(self):
        control = command(["dpkg-deb", "--field", str(self.package)])
        self.assertIn("Architecture: all\n", control)
        self.assertIn("Depends: python3 (>= 3.10), docker-ce-cli | docker-cli | docker.io,", control)
        files = command(["dpkg-deb", "--contents", str(self.package)])
        for path in ("./usr/bin/loaf", "./etc/loaf/config.ini", "./etc/loaf/models.ini", "./usr/share/man/man1/loaf.1.gz",
                     "./usr/share/bash-completion/completions/loaf",
                     "./usr/lib/systemd/system/loaf.service", "./usr/share/doc/loaf/copyright",
                     "./usr/share/doc/loaf/THIRD_PARTY_NOTICES.txt",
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

    # Install and purge the package in clean Debian 12 and 13 containers.
    def test_package_installs_runs_and_purges_on_debian_12_and_13(self):
        # The package embeds the committed defaults but the working tree's tests and docs, which then disagree.
        if changed := uncommitted_default_config():
            self.fail(f"Commit {', '.join(changed)} first: the package embeds the committed version, "
                      "so its installed tests would compare it with the working tree's documentation.")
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
