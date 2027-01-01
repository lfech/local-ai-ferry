"""One task inside the virtual machine of the power loss test: prepare, a transfer with or without a cut, or the check.

vm.py starts the machine with power_loss=TASK on the kernel's command line, and for a trial with power_loss_cut=EVENT.
A watcher follows the project's data folder and the two volumes with inotify and cuts the power right at the event: it
writes b to /proc/sysrq-trigger, an immediate reset without a sync, which QEMU's -no-reboot ends like a pulled plug. The
profile, the files of each folder, is profile.json beside this file."""

import ctypes
import ctypes.util
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import threading
import time

from loaf import transfer

NAMESPACE = "loaf-pl"
# One import adds to the research models and replaces the own datasets.
TYPES = ("models-research", "datasets-own")
MODELS, DATASETS = f"{NAMESPACE}-models-research", f"{NAMESPACE}-research-datasets"
PROJECT = Path("/power-loss/project")
STATE = Path("/power-loss/state.json")
EXPORTS = PROJECT / "data/exports"
HELPER = transfer.image_names(NAMESPACE)[0]
PROFILE = Path(__file__).with_name("profile.json")

# The moments at which a trial cuts the power: the named on-disk states of transfer.py, in the order of the transfer.
IMPORT_EVENTS = {
    "I1": "the note appears",
    "I2": "the datasets are being set aside (S.part)",
    "I3": "the datasets are set aside (S), not yet synced",
    "I4": "half of the new model files are in S.add",
    "I5": "the new models are complete (S.added)",
    "I6": "the datasets are committed (S.done)",
    "I7": "the note says complete",
    "I8": "the first removal in S.done",
    "I9": "the note is removed",
}
EXPORT_EVENTS = {
    "E1": "the hidden folder .loaf-backup-* is created",
    "E2": "the archive reaches half of its size",
    "E3": "the launcher copy is complete, not yet flushed",
    "E4": "the folder gets its final name",
    "E5": "the command returned",
}
EVENTS = {**IMPORT_EVENTS, **EXPORT_EVENTS}
# The names in transfer.py that the events follow.
STASH = re.compile(re.escape(transfer.STASH_PREFIX) + r"[0-9a-f]+")
BACKUP = ".loaf-backup-"

IN_MODIFY, IN_CLOSE_WRITE, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x2, 0x8, 0x80, 0x100, 0x200
IN_ISDIR = 0x40000000
WATCHED = IN_MODIFY | IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE


def say(text):
    print(f"POWER-LOSS {text}", flush=True)


def profile():
    return json.loads(PROFILE.read_text())


def loaf(*arguments, check=True):
    """Run loaf without its progress lines; a failure shows the end of its output."""
    run = subprocess.run([sys.executable, "-m", "loaf", "--project-dir", str(PROJECT), *arguments, "--namespace", "pl"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if run.returncode:
        print(run.stdout[-3000:], flush=True)
        if check:
            raise SystemExit(f"loaf {' '.join(arguments)} failed")
    return run.returncode


def helper(script, *, readonly=False):
    return subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "/bin/sh", "--mount",
                           f"type=volume,source={MODELS},target=/volume/models" + (",readonly" if readonly else ""), "--mount",
                           f"type=volume,source={DATASETS},target=/volume/datasets" + (",readonly" if readonly else ""),
                           HELPER, "-c", script],
                          check=True, capture_output=True, text=True).stdout


def content():
    """A hash over the names and the data of every file of both volumes, the hidden folders included."""
    return hashlib.sha256(helper("cd /volume && find . -type f -print0 | sort -z | xargs -0 -r sha256sum", readonly=True)
                          .encode()).hexdigest()


def fill(folder, name):
    files = "; ".join(f"head -c {size} /dev/urandom > /volume/{folder}/{name}/{number}.safetensors"
                      for number, size in enumerate(profile()["files"], 1))
    helper(f"mkdir -p /volume/{folder}/{name}; {files}; echo {name} > /volume/{folder}/{name}/config.json; sync")


def archives():
    return sorted(path for path in EXPORTS.glob("*/*.tar.gz"))


def mountpoint(volume):
    return Path(subprocess.check_output(["docker", "volume", "inspect", "--format", "{{.Mountpoint}}", volume],
                                        text=True).strip())


class Watcher:
    """Follow folders and everything that appears below them with inotify, and name the events of the transfer."""

    def __init__(self, cut=None):
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
        self.add_watch = libc.inotify_add_watch
        self.descriptor = libc.inotify_init1(os.O_CLOEXEC)
        if self.descriptor < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.folders = {}
        self.models, self.datasets = mountpoint(MODELS), mountpoint(DATASETS)
        self.note = transfer.import_note(PROJECT, NAMESPACE)
        # The new model files of an import; the archive of an export reaches half of its size at the data of one folder.
        self.half_files = (len(profile()["files"]) + 2) // 2
        self.half_archive = sum(profile()["files"])
        self.launcher = (PROJECT / "data/dist" / transfer.LAUNCHER).stat().st_size
        self.cut, self.started, self.trace = cut, time.monotonic(), {}
        # The power goes without a flush of the guest's caches; the file is open before the transfer starts.
        self.trigger = os.open("/proc/sysrq-trigger", os.O_WRONLY) if cut else None
        for root in (PROJECT, self.models, self.datasets):
            self.watch_tree(root)
        threading.Thread(target=self.follow, daemon=True).start()

    # A folder that appears or moves gets a watch for itself and for every folder below it; a moved folder keeps its
    # watch, which now carries the new path. The files that a new folder got before its watch count as created.
    def watch_tree(self, root, fresh=False):
        for folder, _, names in os.walk(root):
            number = self.add_watch(self.descriptor, os.fsencode(folder), WATCHED)
            if number >= 0:
                self.folders[number] = Path(folder)
            for name in names if fresh else ():
                self.dispatch(Path(folder) / name, IN_CREATE)

    def dispatch(self, path, mask):
        for event in events(self, path, mask):
            self.seen(event)

    def follow(self):
        while True:
            data = os.read(self.descriptor, 1 << 16)
            offset = 0
            while offset < len(data):
                number, mask, _, length = struct.unpack_from("iIII", data, offset)
                name = data[offset + 16:offset + 16 + length].rstrip(b"\0").decode(errors="replace")
                offset += 16 + length
                if (folder := self.folders.get(number)) is None:
                    continue
                path = folder / name
                if mask & IN_ISDIR and mask & (IN_CREATE | IN_MOVED_TO):
                    self.watch_tree(path, fresh=True)
                self.dispatch(path, mask)

    def seen(self, event):
        if event in self.trace:
            return
        if event == self.cut:
            os.write(self.trigger, b"b")
        self.trace[event] = time.monotonic() - self.started

    def report(self):
        say("trace " + " ".join(f"{event}@{seconds:.2f}" for event, seconds in self.trace.items()))


def events(watcher, path, mask):
    """The events of the transfer that one inotify event shows."""
    seen, folder, name = watcher.trace, path.parent, path.name
    made, moved = mask & (IN_CREATE | IN_MOVED_TO), mask & IN_MOVED_TO
    if path == watcher.note:
        if moved:
            yield "I7" if "I1" in seen else "I1"
        if mask & IN_DELETE:
            yield "I9"
    if folder == watcher.datasets and mask & IN_ISDIR:
        if mask & IN_CREATE and name.endswith(".part") and STASH.fullmatch(name.removesuffix(".part")):
            yield "I2"
        if moved and STASH.fullmatch(name):
            yield "I3"
        if moved and name.endswith(".done") and STASH.fullmatch(name.removesuffix(".done")):
            yield "I6"
    if folder == watcher.models and mask & IN_ISDIR and moved and name.endswith(".added"):
        yield "I5"
    if "I4" not in seen and made and not mask & IN_ISDIR and path.is_relative_to(watcher.models):
        added = watcher.models / path.relative_to(watcher.models).parts[0]
        if added.name.endswith(".add") and STASH.fullmatch(added.name.removesuffix(".add")):
            files = sum(len(names) for _, _, names in os.walk(added))
            if files >= watcher.half_files:
                yield "I4"
    if "I6" in seen and mask & IN_DELETE and path.is_relative_to(watcher.datasets):
        yield "I8"
    if path.is_relative_to(EXPORTS):
        inside = any(part.startswith(BACKUP) for part in path.relative_to(EXPORTS).parts[:-1])
        if folder == EXPORTS and mask & IN_ISDIR and mask & IN_CREATE and name.startswith(BACKUP):
            yield "E1"
        if inside and mask & IN_MODIFY and name.endswith(".tar.gz") and "E2" not in seen:
            try:
                if path.stat().st_size >= watcher.half_archive:
                    yield "E2"
            except OSError:
                pass
        # The copy is complete when the launcher has its size; it is not flushed yet.
        if inside and name == transfer.LAUNCHER and "E3" not in seen:
            try:
                if path.stat().st_size == watcher.launcher:
                    yield "E3"
            except OSError:
                pass
        if folder == EXPORTS and mask & IN_ISDIR and moved and not name.startswith("."):
            yield "E4"


def cut_event():
    found = re.search(r"power_loss_cut=(\w+)", Path("/proc/cmdline").read_text())
    return found[1] if found else None


def prepare():
    subprocess.run(["docker", "load", "-i", "/power-loss/helper.tar"], check=True)
    subprocess.run(["docker", "tag", "debian:13-slim", HELPER], check=True)
    (PROJECT / "config").mkdir(parents=True)
    (PROJECT / "config/cli.ini").write_text("[launcher]\nnamespace = pl\n")
    (PROJECT / "config/luntu.ini").write_text("[luntu]\nenabled = true\n")
    # An export carries the launcher; its content plays no part here.
    (PROJECT / "data/dist").mkdir(parents=True)
    (PROJECT / "data/dist/loaf").write_bytes(transfer.EXECUTABLE_HEADER + transfer.PAYLOAD_MARKER)
    (PROJECT / "data/dist/loaf").chmod(0o755)
    # The folder of the import's note exists before the watcher starts, as on a host that ran loaf before.
    transfer.import_note(PROJECT, NAMESPACE).parent.mkdir(parents=True, exist_ok=True)
    for volume in ("models-research", "research-datasets"):
        transfer.ensure_compose_volume(PROJECT, NAMESPACE, volume)
    fill("models", "new")
    fill("datasets/accounts", "new")
    loaf("export", *TYPES, "--yes")
    # After the import, the earlier model is beside the new one, and the earlier dataset is gone.
    fill("models", "old")
    new = content()
    helper("rm -rf /volume/models/new /volume/datasets/accounts/new; sync")
    fill("datasets/accounts", "old")
    old = content()
    archive, = archives()
    STATE.write_text(json.dumps({"old": old, "new": new, "archive": str(archive)}))
    subprocess.run(["sync"], check=True)
    say("prepared")


# The transfer of a trial: without a cut, the timing run, which reports the events that it saw. returned names the
# event of a command that returned.
def transfer_task(*arguments, returned=None):
    cut = cut_event()
    watcher = Watcher(cut)
    say("begin")
    code = loaf(*arguments, check=False)
    if returned and code == 0:
        watcher.seen(returned)
    # The watcher reads what is left of the events.
    time.sleep(0.2)
    say(f"end {code}")
    watcher.report()


def run_import():
    transfer_task("import", *TYPES, "--archive", json.loads(STATE.read_text())["archive"], "--replace", "--yes")


def run_export():
    transfer_task("export", *TYPES, "--yes", returned="E5")


def check_import():
    state = json.loads(STATE.read_text())
    noted = transfer.import_note(PROJECT, NAMESPACE).exists()
    recovered = transfer.recover_import(PROJECT, NAMESPACE)
    found = next((name for name in ("old", "new") if state[name] == content()), "BROKEN")
    say(f"found {found} note={noted} recovered={recovered}")
    if found == "BROKEN":
        print(helper("ls -laR /volume | head -80", readonly=True))
        return
    # Nothing is left in the way of the next import.
    code = loaf("import", *TYPES, "--archive", state["archive"], "--replace", "--yes", check=False)
    say("again " + ("new" if code == 0 and content() == state["new"] else "BROKEN"))


def check_export():
    state = json.loads(STATE.read_text())
    for archive in archives():
        # A folder that has its final name must be complete, the earlier one and the one that was being written.
        code = loaf("export", "--verify", "--archive", str(archive), check=False)
        say(f"archive {'earlier' if str(archive) == state['archive'] else 'later'} {'ok' if code == 0 else 'BROKEN'}")
    say("volume " + ("ok" if content() == state["old"] else "BROKEN"))
    code = loaf("export", *TYPES, "--yes", check=False)
    say("again " + ("ok" if code == 0 else "BROKEN"))


if __name__ == "__main__":
    {"prepare": prepare, "import": run_import, "export": run_export, "check-import": check_import,
     "check-export": check_export}[sys.argv[1]]()
