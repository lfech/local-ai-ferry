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

from loaf import assets, testing
from loaf.testing import Precondition, TestImage, images
from loaf.testgroups import optional
from tests import ROOT, TESTS_DIR
from tests.docker_support import DOCKER_ENGINE, command


# Precondition probe: the standalone build needs Linux amd64 and its tools.
def check_debian_build_host():
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise AssertionError("The Debian package test builds the standalone executable on Linux amd64.")
    missing = [tool for tool in ("bash", "openssl") if not shutil.which(tool)]
    if missing:
        raise AssertionError(f"Install the Debian package build tools: {', '.join(missing)}.")


# The upgrade checks start from a repack of the built package: a lower version whose packaged model list differs, so
# that the upgrade must keep the administrator's edited conffile. The files are otherwise those of the new package.
def previous_package(package: Path, target: Path) -> None:
    root = target.with_suffix(".tree")
    command(["dpkg-deb", "--raw-extract", str(package), str(root)])
    control = root / "DEBIAN/control"
    fields = control.read_text(encoding="utf-8").splitlines(keepends=True)
    version, = (index for index, line in enumerate(fields) if line.startswith("Version: "))
    fields[version] = f"{fields[version].rstrip()}~previous\n"
    control.write_text("".join(fields), encoding="utf-8")
    with (root / "etc/loaf/models.ini").open("a", encoding="utf-8") as models:
        models.write("# The default of the previous package.\n")
    command(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(target)])
    shutil.rmtree(root)


# The clean Debian image with the dependencies that debian_package_checks.sh installs, built with its own apt-get line.
# Docker's build cache keeps the layer, so only the first run downloads the packages.
def dependency_image(base: str, tag: str) -> str:
    script = (TESTS_DIR / "debian_package_checks.sh").read_text(encoding="utf-8").splitlines()
    install = next(line for line in script if line.startswith("apt-get install "))
    command(["docker", "build", "--quiet", "--tag", tag, "-"], timeout=900,
            input=f"FROM {base}\nENV DEBIAN_FRONTEND=noninteractive\n"
                  f"RUN apt-get update -qq && {install} && rm -rf /var/lib/apt/lists/*\n")
    return tag


# The dependency image of each Debian release for this run, which loaf test builds before the suites and removes after.
DEBIAN_IMAGES = {base: TestImage(f"Debian {base.split(':')[1]} dependencies",
                                 lambda tag, base=base: dependency_image(base, tag),
                                 tag=f"loaf-test-debian:{base.split(':')[1]}-{testing.RUN_TAG}")
                 for base in ("debian:12-slim", "debian:13-slim")}


# PKG-1, PKG-3, PKG-5, CFG-6
@optional("docker")
@unittest.skipUnless(shutil.which("dpkg-deb"), "Needs a host with dpkg-deb.")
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
        cls.previous = cls.output / "loaf-previous.deb"
        previous_package(package, cls.previous)

    # Metadata, file list and conffiles must match the packaging contract.
    def test_control_fields_conffiles_and_files(self):
        control = command(["dpkg-deb", "--field", str(self.package)])
        self.assertIn("Architecture: all\n", control)
        self.assertIn("Depends: python3 (>= 3.10), docker-ce-cli | docker-cli | docker.io,", control)
        files = command(["dpkg-deb", "--contents", str(self.package)])
        for path in ("./usr/bin/loaf", "./etc/loaf/models.ini", "./usr/share/man/man1/loaf.1.gz",
                     "./usr/share/bash-completion/completions/loaf",
                     "./usr/lib/systemd/system/loaf.service", "./usr/share/doc/loaf/copyright",
                     "./usr/share/doc/loaf/THIRD_PARTY_NOTICES.txt",
                     "./usr/lib/python3/dist-packages/loaf/data/debian-package",
                     "./usr/lib/python3/dist-packages/loaf/data/config/luntu.ini",
                     "./usr/lib/python3/dist-packages/loaf/data/config/cli.ini",
                     "./usr/lib/python3/dist-packages/loaf/data/standalone/loaf",
                     "./usr/lib/python3/dist-packages/loaf/data/docs/loaf/installation.md"):
            self.assertIn(path, files)
        self.assertNotIn("./etc/loaf/config.ini", files)
        self.assertNotIn("__pycache__", files)
        self.assertNotIn("-record.md", files)
        conffiles = subprocess.run(
            ["dpkg-deb", "--info", str(self.package), "conffiles"], capture_output=True, text=True, check=True,
        ).stdout
        expected = ["/etc/loaf/models.ini"]
        if "./usr/lib/python3/dist-packages/loaf/data/config/mcpo.json" in files:
            self.assertIn("./etc/loaf/mcpo.json", files)
            expected.append("/etc/loaf/mcpo.json")
        self.assertEqual(conffiles.splitlines(), expected)

    # The repacked previous package is older and differs only in its control file and packaged model list.
    def test_previous_package_is_older(self):
        version = command(["dpkg-deb", "--field", str(self.package), "Version"]).strip()
        self.assertEqual(command(["dpkg-deb", "--field", str(self.previous), "Version"]).strip(), f"{version}~previous")
        subprocess.run(["dpkg", "--compare-versions", f"{version}~previous", "lt", version], check=True)
        self.assertEqual(command(["dpkg-deb", "--contents", str(self.previous)]).count("\n"),
                         command(["dpkg-deb", "--contents", str(self.package)]).count("\n"))

    # Install, upgrade, remove, reinstall and purge the package in clean Debian 12 and 13 containers.
    @images(*DEBIAN_IMAGES.values())
    def test_package_installs_runs_and_purges_on_debian_12_and_13(self):
        # The host's Docker client, if it runs in the container, shows the message for an unreachable daemon.
        client = shutil.which("docker")
        mounts = ["--mount", f"type=bind,source={Path(client).resolve()},target=/opt/docker-cli/docker,readonly"] \
            if client else []
        def check(image):
            return command([
                "docker", "run", "--rm", "--pull", "never",
                "--mount", f"type=bind,source={self.output},target=/deb,readonly",
                "--mount", f"type=bind,source={TESTS_DIR / 'debian_package_checks.sh'},target=/checks.sh,readonly",
                *mounts, DEBIAN_IMAGES[image].ensure(self), "sh", "/checks.sh",
            ], timeout=900)

        with ThreadPoolExecutor(max_workers=2) as workers:
            installs = {image: workers.submit(check, image) for image in ("debian:12-slim", "debian:13-slim")}
            for image, install in installs.items():
                with self.subTest(image=image):
                    self.assertIn("Debian package checks passed", install.result())
