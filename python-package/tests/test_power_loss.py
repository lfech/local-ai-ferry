"""RST-6: an import and an export whose computer loses its power at many moments, in a virtual machine of its own.

RUN_POWER_LOSS_TESTS=1 builds a small machine with Docker and this checkout's loaf (tests/power_loss), resets it at moments
spread over the whole transfer and starts it again. The volume must hold the old or the new files, never a mix, a finished
export must verify, and the next transfer must work. The processor is emulated, so /dev/kvm is not needed, and each reset
takes some minutes. POWER_LOSS_RESETS sets their number per transfer, 8 by default. The first build needs internet."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tests import DATA

HARNESS = Path(__file__).parent / "power_loss"
IMAGE = f"loaf-power-loss-{os.getpid()}"
HELPER = "debian:13-slim"
RESETS = int(os.environ.get("POWER_LOSS_RESETS", "8"))


@unittest.skipUnless(os.environ.get("RUN_POWER_LOSS_TESTS") == "1", "Set RUN_POWER_LOSS_TESTS=1 for resets of a virtual machine.")
class PowerLossTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory(prefix="loaf-power-loss-", dir=Path.home()) as folder:
            context = Path(folder)
            for source in HARNESS.iterdir():
                if source.is_file():
                    shutil.copy(source, context)
            shutil.copytree(DATA.parent, context / "loaf", ignore=shutil.ignore_patterns("__pycache__", "node_modules", "docker"))
            # The machine has no network: the image of the volume helper travels in the disk.
            subprocess.run(["docker", "pull", "--quiet", HELPER], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["docker", "save", HELPER, "--output", str(context / "helper.tar")], check=True)
            cls.addClassCleanup(subprocess.run, ["docker", "image", "rm", "--force", IMAGE], stdout=subprocess.DEVNULL)
            subprocess.run(["docker", "build", "--quiet", "--target", "emulator", "--tag", IMAGE, folder], check=True,
                           stdout=subprocess.DEVNULL)

    def resets(self, task):
        run = subprocess.run(["docker", "run", "--rm", "--name", f"{IMAGE}-{task}", "--network", "none", "--memory", "1400m",
                              "--cap-drop", "ALL", IMAGE, task, "0", "1", str(RESETS)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout[-6000:] + run.stderr[-2000:])
        self.assertEqual(run.stdout.count("\nok "), RESETS, run.stdout[-6000:])

    def test_an_import_leaves_the_old_or_the_new_files(self):
        self.resets("import")

    def test_a_finished_export_is_complete(self):
        self.resets("export")


if __name__ == "__main__":
    unittest.main()
