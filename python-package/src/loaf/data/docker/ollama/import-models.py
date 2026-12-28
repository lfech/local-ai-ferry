"""Import prepared models into the Ollama and models-research volumes. Runs in a container without a network.

loaf mounts a plan.json that names each chat model's GGUF file or exported folder and each research model's folder,
with the SHA-256 of every file that loaf computed on the host. This script checks every file again after it copied it:
chat models are registered with `ollama create` from a Modelfile `FROM <file>`, or from the Modelfile of an exported
folder with the mounted paths that loaf wrote into the plan, so Ollama keeps its own layout;
research models are copied into /research-models/<name>/ together with loaf-model.json.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
from typing import NoReturn
import urllib.error
import urllib.request

RESEARCH_VOLUME = Path("/research-models")
CONFIG = Path("/ollama/config")
MODELS = Path("/ollama/models")
MANIFEST = "loaf-model.json"
CHUNK = 1024 * 1024
REPLACED = "loaf/replaced:latest"
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
OLLAMA = {**os.environ, "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_MODELS": "/ollama/models",
          "OLLAMA_NO_CLOUD": "1", "OLLAMA_NOPRUNE": "true"}


# Stop with a message; nothing after a failed check is imported.
def fail(message: str) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def digest(path: Path) -> str:
    checksum = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(CHUNK), b""):
            checksum.update(block)
    return checksum.hexdigest()


# Run ollama's client against the local server.
def ollama(*arguments: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["ollama", *arguments], env=OLLAMA, check=check, capture_output=not check, text=True)


# Start a private server on the loopback and wait until it answers.
def start_server() -> subprocess.Popen:
    Path("/ollama/models").mkdir(parents=True, exist_ok=True)
    Path("/ollama/config").mkdir(parents=True, exist_ok=True)
    # Refuse a model volume that a newer Ollama has used, like the serving container does.
    subprocess.run(["ollama-version-guard", "/ollama/config"], check=True)
    server = subprocess.Popen(["ollama", "serve"], env=OLLAMA)
    for _ in range(120):
        if server.poll() is not None:
            fail("Ollama exited before it was ready.")
        if subprocess.run(["ollama", "list"], env=OLLAMA, capture_output=True).returncode == 0:
            return server
        time.sleep(1)
    server.terminate()
    fail("Ollama was not ready after 120 seconds.")


# The Modelfile that offline serving replays at startup, and loaf's record of which models.ini entry made a model.
def saved_modelfile(name: str) -> Path:
    return CONFIG / f"{name}.model"


def loaf_record(name: str) -> Path:
    return CONFIG / f"{name}.loaf.json"


# One request to the private server's HTTP API; the answer is the parsed JSON, or None for an unknown model (404).
def api(path: str, body: dict | None = None) -> dict | None:
    request = urllib.request.Request(f"http://{OLLAMA['OLLAMA_HOST']}{path}", method="POST" if body else "GET",
                                     data=json.dumps(body).encode() if body else None)
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


# The digest of a registered model's manifest as /api/tags lists it, or None without a registration.
def manifest_digest(name: str) -> str | None:
    models = (api("/api/tags") or {}).get("models", [])
    return next((model["digest"] for model in models if model["name"] == name), None)


# The SHA-256 of the GGUF that a model has, or None without a registration. Ollama's API does not name the blob, so
# loaf's record of its own import answers, as long as the registration is the one that the import made.
def registered_digest(name: str) -> str | None:
    digest = manifest_digest(name)
    try:
        record = json.loads(loaf_record(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record.get("sha256") if digest is not None and record.get("digest") == digest else None


# Whether anything holds the name: a registration, or a saved Modelfile that startup would replay.
def name_exists(name: str) -> bool:
    return manifest_digest(name) is not None or saved_modelfile(name).exists()


# Decide what a chat import does, refusing before anything changes: same, new or replace.
def check_chat(item: dict) -> str:
    name = item["name"]
    if registered_digest(name) == item["sha256"]:
        return "same"
    if not name_exists(name):
        return "new"
    try:
        previous = json.loads(loaf_record(name).read_text(encoding="utf-8")).get("section")
    except (OSError, ValueError):
        previous = None
    if previous != item["section"]:
        if manifest_digest(name) is None:
            fail(f"Ollama no longer has {name}, but its saved Modelfile config/{name}.model in the Ollama volume, "
                 f"which offline startup replays, does not come from models.ini entry {item['section']}. Choose "
                 "another name, or delete that file.")
        fail(f"Ollama already has {name} with other content, and models.ini entry {item['section']} did not create "
             f"it. Choose another name, or remove the model first (ollama rm {name} and its saved Modelfile).")
    return "replace"


# Write a file next to its destination and rename it, so a failure leaves the old content.
def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


# The files of a chat model with the SHA-256 that loaf computed: one GGUF file, or the files of an exported folder.
def chat_files(item: dict) -> list[tuple[Path, str]]:
    folder = Path(item["path"])
    if item.get("files"):
        return [(folder / name, info["sha256"]) for name, info in item["files"].items()]
    return [(folder, item["sha256"])]


# Register a model as a chat model and refresh its saved Modelfile, which offline startup replays.
def import_chat(item: dict, state: str) -> None:
    for path, expected in chat_files(item):
        if digest(path) != expected:
            fail(f"{path.name} changed after loaf checked it; nothing was imported for {item['name']}.")
    if state == "same":
        print(f"Chat model {item['name']} is already registered.", flush=True)
    else:
        modelfile = Path("/tmp") / f"loaf-modelfile-{secrets.token_hex(12)}.txt"
        modelfile.write_text(item.get("modelfile") or f"FROM {item['path']}\n", encoding="utf-8")
        print(f"Register chat model {item['name']}", flush=True)
        try:
            # OLLAMA_NOPRUNE keeps the GGUF of a replaced model, but removing its last name deletes it.
            if state == "replace" and manifest_digest(item["name"]):
                ollama("cp", item["name"], REPLACED)
            ollama("create", "--file", str(modelfile), item["name"])
            if manifest_digest(REPLACED):
                ollama("rm", REPLACED)
        finally:
            modelfile.unlink(missing_ok=True)
    # A stale saved Modelfile of an earlier registration would revert this one at the next offline start.
    shown, current = api("/api/show", {"model": item["name"]}), manifest_digest(item["name"])
    if not shown or not shown.get("modelfile") or current is None:
        fail(f"cannot read the registration of {item['name']} back.")
    write_atomic(saved_modelfile(item["name"]), shown["modelfile"])
    write_atomic(loaf_record(item["name"]), json.dumps({"section": item["section"], "sha256": item["sha256"],
                                                        "digest": current}))


# The files of an existing folder, for the comparison with a new import.
def present(folder: Path) -> dict | None:
    try:
        return json.loads((folder / MANIFEST).read_text(encoding="utf-8")).get("files")
    except (OSError, ValueError):
        return None


# Refuse an unsafe name or a different folder of that name; return whether the folder is new.
def check_research(item: dict) -> bool:
    name, manifest = item["name"], item["manifest"]
    if not SAFE.fullmatch(name) or not all(SAFE.fullmatch(file) for file in manifest["files"]):
        fail(f"unsafe research model or file name in {name}.")
    target = RESEARCH_VOLUME / name
    if not (target.exists() or target.is_symlink()):
        return True
    if present(target) != manifest["files"]:
        fail(f"{target} already holds a different research model. Remove it before importing {name}.")
    return False


# Copy a research model into its own folder.
def import_research(item: dict) -> None:
    name, source, manifest = item["name"], Path(item["path"]), item["manifest"]
    target = RESEARCH_VOLUME / name
    staging = RESEARCH_VOLUME / f".importing-{name}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    print(f"Copy research model {name}", flush=True)
    try:
        for file, expected in manifest["files"].items():
            copy = staging / file
            shutil.copyfile(source / file, copy)
            if copy.stat().st_size != expected["size"] or digest(copy) != expected["sha256"]:
                fail(f"{file} of {name} changed after loaf checked it; nothing was imported for {name}.")
            copy.chmod(0o644)
        (staging / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (staging / MANIFEST).chmod(0o644)
        staging.chmod(0o755)
        staging.rename(target)
        # Luntu's runner renames and deletes research models without root; keep its volume owned by user 1000.
        if os.geteuid() == 0:
            os.chown(target, 1000, 1000)
            for child in target.rglob("*"):
                os.chown(child, 1000, 1000)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main(plan_file: str) -> None:
    plan = json.loads(Path(plan_file).read_text(encoding="utf-8"))
    RESEARCH_VOLUME.mkdir(exist_ok=True)
    # Check everything that can be refused before the first copy, so a rejected import changes nothing.
    new = [item for item in plan["research"] if check_research(item)]
    # loaf model import only adds: a research folder that exists already is refused, even an identical one.
    for item in plan["research"]:
        if plan.get("new_only") and item not in new:
            fail(f"{RESEARCH_VOLUME / item['name']} exists already. Choose another name with --as.")
    for item in plan["research"]:
        if item not in new:
            print(f"Research model {item['name']} is already imported.", flush=True)
    for item in plan["chat"]:
        for path, expected in chat_files(item):
            if digest(path) != expected:
                fail(f"{path.name} changed after loaf checked it; nothing was imported.")
    server = start_server() if plan["chat"] else None
    try:
        # Every name is checked before the first copy or registration, so a refused import changes nothing.
        states = {item["name"]: check_chat(item) for item in plan["chat"]}
        for name, state in states.items():
            if plan.get("new_only") and state != "new":
                fail(f"Ollama already has {name}. loaf model import adds new models only; choose another name "
                     "with --as.")
        for item in new:
            import_research(item)
        for item in plan["chat"]:
            import_chat(item, states[item["name"]])
    finally:
        if server is not None:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    main(sys.argv[1])
