"""Inside the emulator's container: prepare a machine once, then cut its power during imports and exports and check each.

The reset ends the machine like a pulled plug: what the guest had not written to its disk is gone. The disk itself keeps
every write that it took, so a drive that loses its own write cache is not covered. The virtual machine runs on the host's
processor when the test hands /dev/kvm in (a device, no added capability), else on an emulated one, which is many times
slower.

python3 vm.py PROFILE.json: the profile names the events at which the trials cut, the number of time cuts and the number
of machines that run at once. The preparation makes the old volumes and the archive of the new ones once; every trial
starts from it on an overlay of its own, so the trials of both transfers share one pool of machines. An uncut timing run
of each transfer records its events and its duration; an event that it did not see fails the run."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

VM = Path("/vm")
HARNESS = Path("/harness")
TASKS = ("import", "export")
# The processor of the host when the test hands /dev/kvm in, else an emulated one; a reset is the same pulled plug.
KVM = os.access("/dev/kvm", os.R_OK | os.W_OK)
ACCEL = ("-accel", "kvm") if KVM else ("-accel", "tcg,tb-size=192")
PRINT = threading.Lock()


def say(text):
    with PRINT:
        print(text, flush=True)


class Machine:
    # noresume: the initial ramdisk, made in a container, would wait 30 s at each start for the swap of the build host.
    def __init__(self, disk, task, cut=None):
        self.process = subprocess.Popen([
            "qemu-system-x86_64", "-machine", "q35", *ACCEL, "-cpu", "max", "-smp", "2", "-m", "900", "-nographic", "-no-reboot",
            "-nic", "none", "-kernel", str(VM / "kernel"), "-initrd", str(VM / "initrd"),
            "-append", f"console=ttyS0 root=/dev/vda rw quiet noresume panic=-1 init=/power-loss/init.sh power_loss={task}"
                       + (f" power_loss_cut={cut}" if cut else ""),
            "-drive", f"file={disk},if=virtio,format=qcow2,cache=writeback",
            "-drive", f"file={VM / 'source.img'},if=virtio,format=raw,readonly=on"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        self.lines = []

    def until(self, pattern, limit=900):
        """Read the console up to a line that matches. The machine that hangs is ended."""
        deadline = time.monotonic() + limit
        for line in self.process.stdout:
            self.lines.append(line.rstrip())
            if re.search(pattern, line):
                return line
            if time.monotonic() > deadline:
                break
        self.process.kill()
        self.process.wait()
        raise RuntimeError("no " + pattern + " in:\n" + "\n".join(self.lines[-40:]))

    # Read the console until the machine is gone: it stopped itself or the guest cut its power.
    def finish(self, limit=900):
        timer = threading.Timer(limit, self.process.kill)
        timer.start()
        try:
            self.lines += [line.rstrip() for line in self.process.stdout]
            return self.process.wait()
        finally:
            timer.cancel()

    def reset(self):
        self.process.kill()
        self.process.wait()


def overlay(base, name):
    disk = VM / f"{name}.qcow2"
    disk.unlink(missing_ok=True)
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(disk)], check=True)
    return disk


def results(machine):
    return [line.partition("POWER-LOSS ")[2].strip() for line in machine.lines if "POWER-LOSS " in line]


# loaf's source, guest.py and the profile reach the machine on a small read-only disk of their own.
def source_disk():
    size = sum(path.stat().st_size for path in HARNESS.rglob("*") if path.is_file())
    subprocess.run(["truncate", "-s", str(size * 2 + (32 << 20)), str(VM / "source.img")], check=True)
    subprocess.run(["mke2fs", "-q", "-t", "ext4", "-d", str(HARNESS), str(VM / "source.img")], check=True)


def prepare():
    clock = time.monotonic()
    base = overlay(VM / "base.qcow2", "prepared")
    machine = Machine(base, "prepare")
    machine.until("POWER-LOSS exit 0")
    machine.process.wait()
    say(f"prepared in {time.monotonic() - clock:.0f} s ({ACCEL[1].split(',')[0]})")
    return base


# The uncut transfer: its duration and the moment of each event after its start.
def timing(base, task):
    clock = time.monotonic()
    disk = overlay(base, f"timing-{task}")
    machine = Machine(disk, task)
    machine.until("POWER-LOSS begin")
    started = time.monotonic()
    machine.until("POWER-LOSS end 0")
    duration = time.monotonic() - started
    trace = machine.until("POWER-LOSS trace").partition("POWER-LOSS trace")[2].split()
    machine.reset()
    disk.unlink()
    events = dict(item.split("@") for item in trace)
    say(f"{task}: {duration:.0f} s uncut, boot {started - clock:.0f} s, events "
        + " ".join(f"{name}@{seconds}" for name, seconds in events.items()))
    return duration, events


def trial(base, task, cut, index):
    """Cut the power of one machine at an event or after some seconds of the transfer, then start it again and check."""
    clock = time.monotonic()
    label = cut if isinstance(cut, str) else f"{cut:.1f} s"
    disk = overlay(base, f"trial-{task}-{index}")
    try:
        machine = Machine(disk, task, cut if isinstance(cut, str) else None)
        machine.until("POWER-LOSS begin")
        begun = time.monotonic()
        if isinstance(cut, str):
            machine.finish()
            uncut = any(line.startswith("end ") for line in results(machine))
        else:
            time.sleep(cut)
            uncut = machine.process.poll() is not None
            machine.reset()
        cut_at = time.monotonic() - begun
        checked = time.monotonic()
        machine = Machine(disk, f"check-{task}")
        machine.until("POWER-LOSS exit")
        machine.process.wait()
    except RuntimeError as problem:
        return False, f"FAIL {task} cut at {label}: {problem}"
    finally:
        disk.unlink(missing_ok=True)
    found = results(machine)
    failed = uncut or "exit 0" not in found or any("BROKEN" in line for line in found) \
        or not any(line.startswith("again") for line in found)
    line = (f"{'FAIL' if failed else 'ok  '} {task} cut at {label}{' (not reached)' if uncut else ''}: "
            f"{'; '.join(found)} ({time.monotonic() - clock:.0f} s: boot {begun - clock:.0f} s, cut after "
            f"{cut_at:.1f} s, check {time.monotonic() - checked:.0f} s)")
    if failed:
        line += "\n" + "\n".join(machine.lines[-60:])
    return not failed, line


def schedule(trials, jobs, run):
    """Run run(index, task, cut) for each trial from one pool of jobs machines; return the results in trial order."""
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        return list(pool.map(lambda numbered: run(numbered[0], *numbered[1]), enumerate(trials)))


def trials_of(profile, durations):
    """The trials of both transfers: each event cut, then the time cuts spread evenly over each transfer."""
    trials = [(task, event) for task in TASKS for event in profile[task]]
    count = profile["resets"]
    trials += [(task, durations[task] * (number + 0.5) / count) for task in TASKS for number in range(count)]
    return trials


def main(path):
    profile = json.loads(Path(path).read_text())
    clock = time.monotonic()
    source_disk()
    base = prepare()
    with ThreadPoolExecutor(max_workers=2) as pool:
        timings = dict(zip(TASKS, pool.map(lambda task: timing(base, task), TASKS)))
    missing = [event for task in TASKS for event in profile[task] if event not in timings[task][1]]
    if missing:
        say(f"FAIL the timing runs did not see the events {', '.join(missing)}")
        return 1
    trials = trials_of(profile, {task: timings[task][0] for task in TASKS})
    done = {task: 0 for task in TASKS}

    def run(index, task, cut):
        passed, line = trial(base, task, cut, index)
        with PRINT:
            done[task] += passed
            print(line, flush=True)
        return passed

    passed = schedule(trials, profile["jobs"], run)
    counts = ", ".join(f"{task} {done[task]}/{sum(item[0] == task for item in trials)}" for task in TASKS)
    say(f"power-loss {profile['name']}: {counts}, {sum(profile['files']) * 2 >> 20} MiB, {profile['writeback']} "
        f"writeback, {ACCEL[1].split(',')[0]}, {profile['jobs']} at once, {time.monotonic() - clock:.0f} s")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
