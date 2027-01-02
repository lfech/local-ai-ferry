"""RST-6: an import and an export whose computer loses its power at their on-disk states, in a virtual machine of its own.

loaf test power-loss starts small machines with Docker and this checkout's loaf (tests/power_loss), cuts the power of
each right when a transfer reaches one of its named states (the events of guest.py), starts it again and checks it: the
volume must hold the old or the new files, never a mix, a finished export must verify, and the next transfer must work.
One preparation serves both transfers, and the trials of both run from one pool of machines.

The small profile, the default, moves 14 MiB with eager writeback in the guest and cuts at every event. The full profile
(loaf test power-loss --full, for a release) moves 96 MiB with the kernel's default writeback and adds POWER_LOSS_RESETS
cuts (8 by default) spread over the time of each transfer. POWER_LOSS_JOBS sets how many machines run at once (4 by
default, fewer when the free memory holds fewer).

The machines use the host's processor when the host has /dev/kvm, which the container gets as a device, without any
capability; otherwise, or with POWER_LOSS_KVM=0, the processor is emulated and each trial takes some minutes. The
machine's system disk is built once, which needs the internet, and kept as the image loaf-power-loss:HASH until
loaf clean; loaf's source reaches the machine at run time."""

import hashlib
import importlib.util
from unittest import mock
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile, mkdtemp
import unittest

from loaf import testgroups
from loaf.testgroups import optional
from loaf.testing import TestImage, images
from tests import CACHE, DATA, KEPT

HARNESS = Path(__file__).parent / "power_loss"
IMAGE = "loaf-power-loss"
CONTAINER = f"loaf-power-loss-{os.getpid()}"
HELPER = "debian:13-slim"
RESETS = int(os.environ.get("POWER_LOSS_RESETS", "8"))
TASKS = ("import", "export")
MIB = 1 << 20
# Every file is larger than loaf's read chunk, Python's copy buffer and a tar record, so that a cut can tear one inside.
PROFILES = {
    "small": {"files": [MIB, MIB, MIB, 4 * MIB], "writeback": "eager", "resets": 0},
    "full": {"files": [4 * MIB] * 12, "writeback": "default", "resets": RESETS},
}
# Eager writeback brings the pages of a small transfer to the disk piece by piece, as a large one's go on a default host.
EAGER_WRITEBACK = {"vm/dirty_expire_centisecs": 100, "vm/dirty_writeback_centisecs": 50,
                   "vm/dirty_background_bytes": MIB}
# What one machine of 2 vCPUs and 900 MB takes of the host.
MACHINE_MIB = 1200


def load_guest():
    spec = importlib.util.spec_from_file_location("power_loss_guest", HARNESS / "guest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The events at which each transfer is cut, in both profiles.
def profile_events(guest):
    return {"import": tuple(guest.IMPORT_EVENTS), "export": tuple(guest.EXPORT_EVENTS)}


# The container's root opens the device, also when the user of the test is not in its group.
def kvm():
    return os.environ.get("POWER_LOSS_KVM", "1") != "0" and Path("/dev/kvm").exists()


# The machines that run at once: POWER_LOSS_JOBS, at most what the free memory holds beside a reserve of 1 GiB.
def machines(requested=None, available=None):
    requested = requested or int(os.environ.get("POWER_LOSS_JOBS", "4"))
    if available is None:
        with open("/proc/meminfo", encoding="utf-8") as meminfo:
            available = next(int(line.split()[1]) // 1024 for line in meminfo if line.startswith("MemAvailable:"))
    return max(1, min(requested, (available - 1024) // MACHINE_MIB))


# The image of the machine's system disk, tagged by the files that make it.
def image_tag():
    digest = hashlib.sha256(HELPER.encode())
    for name in ("Dockerfile", "init.sh"):
        digest.update((HARNESS / name).read_bytes())
    return f"{IMAGE}:{digest.hexdigest()[:12]}"


def build_image(tag):
    if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode == 0:
        return
    with TemporaryDirectory(prefix="loaf-power-loss-", dir=Path.home()) as folder:
        for name in ("Dockerfile", "init.sh"):
            shutil.copy(HARNESS / name, folder)
        # The machine has no network: the image of the volume helper travels in the disk.
        subprocess.run(["docker", "pull", "--quiet", HELPER], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["docker", "save", HELPER, "--output", str(Path(folder) / "helper.tar")], check=True)
        subprocess.run(["docker", "build", "--quiet", "--target", "emulator", "--tag", tag, folder], check=True,
                       stdout=subprocess.DEVNULL)
    # One system disk is kept; loaf clean removes the one that the record names.
    older = subprocess.run(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", IMAGE],
                           capture_output=True, text=True).stdout.split()
    for name in older:
        if name != tag:
            subprocess.run(["docker", "image", "rm", name], capture_output=True)
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / "power-loss.image").write_text(tag + "\n", encoding="utf-8")
    except OSError:
        pass


# The system disk, which loaf test builds before the suites.
SYSTEM_DISK = TestImage("Power-loss system disk", build_image, tag=image_tag, keep=True)


@optional("power-loss")
@images(SYSTEM_DISK)
class PowerLossTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        name = "full" if testgroups.FULL else "small"
        guest = load_guest()
        cls.profile = {"name": name, **PROFILES[name], **profile_events(guest), "jobs": machines()}
        tag = SYSTEM_DISK.ensure(cls)
        folder = Path(mkdtemp(prefix="loaf-power-loss-", dir=Path.home()))
        cls.addClassCleanup(shutil.rmtree, folder, ignore_errors=True)
        for source in ("guest.py", "vm.py"):
            shutil.copy(HARNESS / source, folder)
        shutil.copytree(DATA.parent, folder / "loaf", ignore=shutil.ignore_patterns("__pycache__", "node_modules", "docker"))
        (folder / "profile.json").write_text(json.dumps(cls.profile), encoding="utf-8")
        if cls.profile["writeback"] == "eager":
            (folder / "sysctl").write_text("".join(f"{key} {value}\n" for key, value in EAGER_WRITEBACK.items()))
        # The container's root reads the folder without any capability.
        for path in (folder, *folder.rglob("*")):
            path.chmod(0o755 if path.is_dir() else 0o644)

        device = ["--device", "/dev/kvm"] if kvm() else []
        memory = max(cls.profile["jobs"], 2) * MACHINE_MIB + 600
        cls.output = TemporaryFile("w+")
        cls.addClassCleanup(cls.output.close)
        cls.addClassCleanup(subprocess.run, ["docker", "rm", "--force", CONTAINER], capture_output=True)
        # Both transfers start now; each test waits for the lines of its own.
        cls.process = subprocess.Popen(
            ["docker", "run", "--rm", "--name", CONTAINER, "--network", "none", "--memory", f"{memory}m",
             "--cap-drop", "ALL", *device, "-v", f"{folder}:/harness:ro", tag, "/harness/profile.json"],
            stdout=cls.output, stderr=subprocess.STDOUT, text=True)
        cls.addClassCleanup(cls.process.kill)

    def trials(self, task):
        self.process.wait()
        self.output.seek(0)
        log = self.output.read()
        # The timings of each trial stay for a comparison of runs.
        (KEPT / "loaf-power-loss.log").write_text(log, encoding="utf-8")
        lines = log.splitlines()
        expected = len(self.profile[task]) + self.profile["resets"]
        passed = sum(line.startswith(f"ok   {task} cut at ") for line in lines)
        failed = [line for line in lines if line.startswith(("FAIL the timing", f"FAIL {task} "))]
        self.assertEqual((passed, failed), (expected, []), log[-8000:])

    def test_an_import_leaves_the_old_or_the_new_files(self):
        self.trials("import")

    def test_a_finished_export_is_complete(self):
        self.trials("export")


# The harness itself, without a machine: the profiles, the events against transfer.py's names and the pool.
class PowerLossHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guest = load_guest()
        spec = importlib.util.spec_from_file_location("power_loss_vm", HARNESS / "vm.py")
        cls.vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.vm)

    def test_every_profile_cuts_at_every_named_event_and_tears_files_inside(self):
        events = profile_events(self.guest)
        self.assertEqual(set(events["import"]) | set(events["export"]), set(self.guest.EVENTS))
        for name, profile in PROFILES.items():
            with self.subTest(profile=name):
                # Some files stay whole, one is torn and some are absent when the unpack is cut at its half.
                self.assertGreaterEqual(len(profile["files"]), 3)
                self.assertTrue(all(size >= MIB for size in profile["files"]))
        self.assertEqual((PROFILES["small"]["resets"], PROFILES["full"]["resets"]), (0, RESETS))

    def test_the_events_follow_the_names_of_transfer_py(self):
        from loaf import transfer
        self.assertTrue(self.guest.STASH.fullmatch(transfer.STASH_PREFIX + "0a1b2c"))
        for script, name in ((transfer.STASH_VOLUME, 'part=$stash.part'), (transfer.STASH_VOLUME, 'mv -T -- "$part" "$stash"'),
                             (transfer.UNPACK_ADDED, "folder=$1.add"), (transfer.MARK_ADDED, '"$1.added"'),
                             (transfer.COMMIT_VOLUME, '"$1.done"'), (transfer.DROP_VOLUME, '"$1.done"')):
            self.assertIn(name, script)
        source = Path(transfer.__file__).read_text(encoding="utf-8")
        self.assertIn(f'prefix="{self.guest.BACKUP}"', source)
        self.assertEqual(transfer.LAUNCHER, "loaf")
        self.assertIn('{**note["note"], "complete": True}', source)

    # A machine with events as inotify shows them: each event once, in the order of an import and an export.
    def test_inotify_events_name_the_states_of_a_transfer(self):
        guest = self.guest
        with TemporaryDirectory() as folder:
            root = Path(folder)
            watcher = type("Watcher", (), {})()
            watcher.trace, watcher.half_files, watcher.half_archive, watcher.launcher = {}, 3, 4, 2
            watcher.models, watcher.datasets, watcher.note = root / "models", root / "datasets", root / "state/note.json"
            exports, stash = root / "exports", ".loaf-restore-0a1b"
            added = watcher.models / f"{stash}.add/new"
            added.mkdir(parents=True)
            with mock.patch.object(guest, "EXPORTS", exports):
                def seen(path, mask):
                    for event in guest.events(watcher, path, mask):
                        watcher.trace.setdefault(event, len(watcher.trace))
                d = guest.IN_ISDIR
                seen(watcher.note, guest.IN_MOVED_TO)
                seen(watcher.datasets / f"{stash}.part", guest.IN_CREATE | d)
                seen(watcher.datasets / stash, guest.IN_MOVED_TO | d)
                for number in range(1, 4):
                    (added / f"{number}.safetensors").write_bytes(b"x")
                    seen(added / f"{number}.safetensors", guest.IN_CREATE)
                    self.assertEqual("I4" in watcher.trace, number == 3)
                seen(watcher.datasets / f"{stash}.done", guest.IN_MOVED_TO | d)
                seen(watcher.models / f"{stash}.added", guest.IN_MOVED_TO | d)
                seen(watcher.note, guest.IN_MOVED_TO)
                seen(watcher.datasets / f"{stash}.done/accounts/old/1.safetensors", guest.IN_DELETE)
                seen(watcher.note, guest.IN_DELETE)
                pending = exports / ".loaf-backup-x/bundle/.loaf-backup-y/bundle.tar.gz"
                pending.parent.mkdir(parents=True)
                seen(exports / ".loaf-backup-x", guest.IN_CREATE | d)
                launcher = exports / ".loaf-backup-x/bundle/loaf"
                launcher.write_bytes(b"#")
                seen(launcher, guest.IN_CREATE)
                self.assertNotIn("E3", watcher.trace)
                launcher.write_bytes(b"#!")
                seen(launcher, guest.IN_MODIFY)
                pending.write_bytes(b"123")
                seen(pending, guest.IN_MODIFY)
                self.assertNotIn("E2", watcher.trace)
                pending.write_bytes(b"1234")
                seen(pending, guest.IN_MODIFY)
                seen(exports / "bundle", guest.IN_MOVED_TO | d)
        self.assertEqual(list(watcher.trace), ["I1", "I2", "I3", "I4", "I6", "I5", "I7", "I8", "I9",
                                               "E1", "E3", "E2", "E4"])

    # The trials of both transfers share one pool, which never runs more machines than it has.
    def test_the_trials_of_both_transfers_share_one_pool(self):
        import threading
        import time
        profile = {"import": ("I1", "I2"), "export": ("E1",), "resets": 2}
        trials = self.vm.trials_of(profile, {"import": 10.0, "export": 4.0})
        self.assertEqual(trials, [("import", "I1"), ("import", "I2"), ("export", "E1"), ("import", 2.5),
                                  ("import", 7.5), ("export", 1.0), ("export", 3.0)])
        running, most, lock = [0], [0], threading.Lock()

        def run(index, task, cut):
            with lock:
                running[0] += 1
                most[0] = max(most[0], running[0])
            time.sleep(0.01)
            with lock:
                running[0] -= 1
            return index

        self.assertEqual(self.vm.schedule(trials, 3, run), list(range(len(trials))))
        self.assertEqual(most[0], 3)

    def test_the_pool_shrinks_to_the_free_memory(self):
        self.assertEqual(machines(4, 16000), 4)
        self.assertEqual(machines(4, 1024 + 2 * MACHINE_MIB + 10), 2)
        self.assertEqual(machines(4, 500), 1)


if __name__ == "__main__":
    unittest.main()
