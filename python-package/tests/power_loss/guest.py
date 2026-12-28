"""One task inside the virtual machine of the power loss test. vm.py resets the machine during import and export."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

from loaf import transfer

NAMESPACE = "loaf-pl"
VOLUME = f"{NAMESPACE}-models-research"
PROJECT = Path("/power-loss/project")
STATE = Path("/power-loss/state.json")
EXPORTS = PROJECT / "data/exports"
FILES, SIZE = 24, 4 << 20
HELPER = transfer.image_names(NAMESPACE)[0]


def say(text):
    print(f"POWER-LOSS {text}", flush=True)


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
                           f"type=volume,source={VOLUME},target=/volume" + (",readonly" if readonly else ""), HELPER, "-c", script],
                          check=True, capture_output=True, text=True).stdout


def content():
    """A hash over the names and the data of every file of the volume, the hidden folders included."""
    return hashlib.sha256(helper("cd /volume && find . -type f -print0 | sort -z | xargs -0 -r sha256sum", readonly=True)
                          .encode()).hexdigest()


def fill(name):
    helper(f"find /volume -mindepth 1 -delete; mkdir -p /volume/{name}; for n in $(seq {FILES}); do "
           f"head -c {SIZE} /dev/urandom > /volume/{name}/$n.safetensors; done; echo {name} > /volume/{name}/config.json; sync")
    return content()


def archives():
    return sorted(path for path in EXPORTS.glob("*/*.tar.gz"))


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
    transfer.ensure_compose_volume(PROJECT, NAMESPACE, "models-research")
    new = fill("new")
    loaf("export", "models-research", "--yes")
    old = fill("old")
    archive, = archives()
    STATE.write_text(json.dumps({"old": old, "new": new, "archive": str(archive)}))
    say("prepared")


def run_import():
    say("begin")
    code = loaf("import", "models-research", "--archive", json.loads(STATE.read_text())["archive"], "--replace", "--yes", check=False)
    say(f"end {code}")


def run_export():
    say("begin")
    code = loaf("export", "models-research", "--yes", check=False)
    say(f"end {code}")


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
    run_import()
    say("again " + ("new" if content() == state["new"] else "BROKEN"))


def check_export():
    state = json.loads(STATE.read_text())
    for archive in archives():
        # A folder that has its final name must be complete, the earlier one and the one that was being written.
        code = loaf("export", "--verify", "--archive", str(archive), check=False)
        say(f"archive {'earlier' if str(archive) == state['archive'] else 'later'} {'ok' if code == 0 else 'BROKEN'}")
    say("volume " + ("ok" if content() == state["old"] else "BROKEN"))
    code = loaf("export", "models-research", "--yes", check=False)
    say("again " + ("ok" if code == 0 else "BROKEN"))


{"prepare": prepare, "import": run_import, "export": run_export, "check-import": check_import,
 "check-export": check_export}[sys.argv[1]]()
