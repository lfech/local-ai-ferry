"""Inside the emulator's container: prepare the machine once, reset it at many moments of a transfer and check the result.

The reset ends the emulator like a pulled plug: what the guest had not written to its disk is gone. The disk itself keeps
every write that it took, so a drive that loses its own write cache is not covered. The processor is emulated, because
/dev/kvm needs rights that a test should not take."""

from pathlib import Path
import re
import subprocess
import sys
import time

VM = Path("/vm")


class Machine:
    def __init__(self, disk, task):
        self.process = subprocess.Popen([
            "qemu-system-x86_64", "-machine", "q35", "-accel", "tcg,tb-size=192", "-cpu", "max", "-smp", "2", "-m", "900", "-nographic", "-no-reboot",
            "-nic", "none", "-kernel", str(VM / "kernel"), "-initrd", str(VM / "initrd"),
            "-append", f"console=ttyS0 root=/dev/vda rw quiet panic=-1 init=/power-loss/init.sh power_loss={task}",
            "-drive", f"file={disk},if=virtio,format=qcow2,cache=writeback"],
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
        print(f"the emulator ended with {self.process.wait()}", flush=True)
        raise SystemExit("no " + pattern + " in:\n" + "\n".join(self.lines[-40:]))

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


def main(task, first, step, count):
    """Trials first, first+step, ... of count resets, spread evenly over the time that the task takes."""
    base = overlay(VM / "base.qcow2", f"prepared-{task}")
    machine = Machine(base, "prepare")
    machine.until("POWER-LOSS exit 0")
    machine.process.wait()
    disk = overlay(base, f"timing-{task}")
    machine = Machine(disk, task)
    machine.until("POWER-LOSS begin")
    started = time.monotonic()
    machine.until("POWER-LOSS end 0")
    duration = time.monotonic() - started
    machine.reset()
    print(f"{task}: {duration:.0f} s", flush=True)
    broken = 0
    for trial in range(first, count, step):
        moment = duration * (trial + 0.5) / count
        disk = overlay(base, f"trial-{task}")
        machine = Machine(disk, task)
        machine.until("POWER-LOSS begin")
        time.sleep(moment)
        machine.reset()
        machine = Machine(disk, f"check-{task}")
        machine.until("POWER-LOSS exit")
        machine.process.wait()
        found = results(machine)
        failed = "exit 0" not in found or any("BROKEN" in line for line in found) or not any(line.startswith("again") for line in found)
        broken += failed
        print(f"{'FAIL' if failed else 'ok  '} {task} reset at {moment:5.1f} s: {'; '.join(found)}", flush=True)
        if failed:
            print("\n".join(machine.lines[-60:]), flush=True)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], *map(int, sys.argv[2:5])))
