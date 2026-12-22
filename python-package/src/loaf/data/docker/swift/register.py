"""Register an exported GGUF as an Ollama chat model through Ollama's HTTP API.

usage: register.py [--check]

The script runs in the networkless research worker image and joins the internal research-llm network. It never stops
or restarts Ollama: it uploads the pending export's model.gguf to /api/blobs/sha256:<sha256> and creates the model
with /api/create, then records the registration in the pending export folder. --check only reports whether the model
name is new, replaceable through an earlier export, kept, or taken by another model (EXP-5, EXP-9).
"""

import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

DEFAULT_EXPORT_ROOT = "/exports"
DEFAULT_EXPORT_PENDING = "/exports"
DEFAULT_OLLAMA_URL = "http://ollama-offline:11434"
IMPORT_RECORD = "chat-import.json"
MANIFEST = "export-manifest.json"
GGUF = "model.gguf"
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}(?::[a-z0-9][a-z0-9._-]{0,127})?")
SHA256 = re.compile(r"[0-9a-fA-F]{64}")
CHUNK = 1 << 20
# The second name that a replaced model has until its GGUF is deleted. loaf allows no slash in the names that users
# choose, so no model of theirs has it.
REPLACED = "loaf/replaced:latest"
API_TIMEOUT = 60
TRANSFER_TIMEOUT = 600


class Failure(Exception):
    """A refusal or a failed step with a message for the operator."""


def fail(message):
    raise Failure(message)


# Normalize an Ollama name like training.chat_name: lowercase, with :latest when no tag is given, then validate.
def normalize_name(raw, what: str = "Ollama model name"):
    if not isinstance(raw, str) or not raw:
        fail(f"{what} is not set")
    name = raw.lower()
    if ":" not in name:
        name = f"{name}:latest"
    if not NAME.fullmatch(name):
        fail(f"invalid Ollama model name {raw!r}: use lower-case letters, digits, dots, hyphens and underscores, "
             "with an optional :tag")
    return name


def export_name():
    return normalize_name(os.environ.get("LOAF_LUNTU_EXPORT_NAME"), "LOAF_LUNTU_EXPORT_NAME")


def env_name(variable: str, what: str) -> str:
    return normalize_name(os.environ.get(variable), variable or what)


# The folder of exports/ that holds one chat model's export: the Ollama name, with a tag other than latest after @.
def export_folder(name):
    repository, _, tag = name.partition(":")
    return repository if tag == "latest" else f"{repository}@{tag}"


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def read_record(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def export_owner(folder):
    manifest = read_record(folder / MANIFEST)
    checkpoint = manifest.get("checkpoint") if isinstance(manifest, dict) else None
    path = checkpoint.get("path") if isinstance(checkpoint, dict) else None
    if isinstance(path, str):
        parts = path.split("/")
        if len(parts) >= 2 and parts[0] == "luntu" and parts[1]:
            return parts[1]
    return None


def is_kept(record, name):
    return isinstance(record, dict) and record.get("chat") == name and record.get("kept") is True


# Whether a finished export's record names this model and GGUF and is the one that Ollama still serves (EXP-5).
def record_matches(record, name, live_digest):
    return (isinstance(record, dict)
            and record.get("chat") == name
            and record.get("kept") is not True
            and isinstance(live_digest, str)
            and record.get("ollama_digest") == live_digest
            and isinstance(record.get("gguf_sha256"), str)
            and SHA256.fullmatch(record["gguf_sha256"]) is not None)


# Whether a pending export's record already holds this model, GGUF and live digest, so registration can resume.
def pending_matches(record, name, live_digest, sha):
    return (isinstance(record, dict)
            and record.get("chat") == name
            and record.get("kept") is not True
            and isinstance(live_digest, str)
            and record.get("gguf_sha256") == sha
            and record.get("ollama_digest") == live_digest)


# A text detail from an Ollama response, preferring its JSON or NDJSON error field.
def response_error(data):
    text = data.decode("utf-8", "replace").strip() if isinstance(data, bytes) else str(data).strip()
    if not text:
        return None
    try:
        document = json.loads(text)
    except ValueError:
        document = None
    if isinstance(document, dict):
        return str(document["error"]) if document.get("error") else None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("error"):
            return str(item["error"])
    return None


def response_detail(data, limit=300):
    detail = response_error(data)
    if detail:
        return detail
    text = data.decode("utf-8", "replace").strip() if isinstance(data, bytes) else str(data).strip()
    return text[:limit] if text else "no message"


class Ollama:
    """The small part of Ollama's HTTP API that export registration needs."""

    def __init__(self, base):
        self.base = base.rstrip("/")
        parts = urlsplit(self.base)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            fail(f"invalid Ollama URL {base!r}")
        self.scheme, self.host, self.port = parts.scheme, parts.hostname, parts.port
        self.prefix = parts.path.rstrip("/")

    def connection(self, timeout):
        kind = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        return kind(self.host, self.port, timeout=timeout)

    def request(self, method, path, payload=None, *, timeout=API_TIMEOUT):
        connection = self.connection(timeout)
        body, headers = None, {}
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, self.prefix + path, body=body, headers=headers)
            reply = connection.getresponse()
            return reply.status, reply.read()
        except (OSError, http.client.HTTPException) as exc:
            fail(f"cannot reach Ollama at {self.base}: {exc}")
        finally:
            connection.close()

    def tag_entries(self):
        status, data = self.request("GET", "/api/tags")
        if not 200 <= status < 300:
            fail(f"Ollama GET /api/tags failed with HTTP {status}: {response_detail(data)}")
        try:
            document = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            fail(f"Ollama GET /api/tags returned invalid JSON: {exc}")
        if not isinstance(document, dict) or not isinstance(document.get("models"), list):
            fail("Ollama GET /api/tags returned an unexpected answer")
        found = []
        for entry in document["models"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                continue
            details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
            size = entry.get("size")
            found.append({
                "name": entry["name"],
                "digest": entry["digest"] if isinstance(entry.get("digest"), str) else None,
                "size": size if isinstance(size, int) and not isinstance(size, bool) else None,
                "modified_at": entry["modified_at"] if isinstance(entry.get("modified_at"), str) else None,
                "family": details["family"] if isinstance(details.get("family"), str) else None,
                "parameter_size": details["parameter_size"] if isinstance(details.get("parameter_size"), str) else None,
                "quantization_level": details["quantization_level"] if isinstance(details.get("quantization_level"), str) else None,
            })
        return sorted(found, key=lambda model: model["name"])

    def tags(self):
        return {model["name"]: model["digest"] for model in self.tag_entries()}

    # Stock Ollama answers HEAD on a blob it already stores; skip the upload, which can otherwise break the pipe.
    def blob_exists(self, sha):
        connection = self.connection(API_TIMEOUT)
        try:
            connection.request("HEAD", self.prefix + f"/api/blobs/sha256:{sha}")
            reply = connection.getresponse()
            reply.read()
            return 200 <= reply.status < 300
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    def upload(self, sha, path, size):
        connection = self.connection(TRANSFER_TIMEOUT)
        try:
            connection.putrequest("POST", self.prefix + f"/api/blobs/sha256:{sha}")
            connection.putheader("Content-Length", str(size))
            connection.putheader("Content-Type", "application/octet-stream")
            connection.endheaders()
            with open(path, "rb") as stream:
                for block in iter(lambda: stream.read(CHUNK), b""):
                    connection.send(block)
            reply = connection.getresponse()
            status, data = reply.status, reply.read()
        except (OSError, http.client.HTTPException) as exc:
            # Ollama may close the connection early after storing a blob that already existed; accept that.
            if self.blob_exists(sha):
                return
            fail(f"cannot upload the GGUF to Ollama at {self.base}: {exc}")
        finally:
            connection.close()
        if status not in (200, 201):
            fail(f"Ollama blob upload failed with HTTP {status}: {response_detail(data)}")

    def delete(self, name):
        status, data = self.request("DELETE", "/api/delete", {"model": name})
        error = response_error(data)
        if status == 404:
            fail(f"Ollama has no model {name}")
        if not 200 <= status < 300:
            fail(f"Ollama DELETE /api/delete failed with HTTP {status}: {error or response_detail(data)}")
        if error:
            fail(f"Ollama refused to delete {name}: {error}")

    def copy(self, source, destination):
        status, data = self.request("POST", "/api/copy", {"source": source, "destination": destination})
        error = response_error(data)
        if not 200 <= status < 300:
            fail(f"Ollama POST /api/copy failed with HTTP {status}: {error or response_detail(data)}")
        if error:
            fail(f"Ollama refused to copy {source} to {destination}: {error}")

    def create(self, name, sha):
        status, data = self.request("POST", "/api/create", {
            "model": name, "files": {GGUF: f"sha256:{sha}"}, "stream": False}, timeout=TRANSFER_TIMEOUT)
        error = response_error(data)
        if not 200 <= status < 300:
            fail(f"Ollama POST /api/create failed with HTTP {status}: {error or response_detail(data)}")
        if error:
            fail(f"Ollama refused to create {name}: {error}")

    def verify_show(self, name):
        # Stock Ollama answers POST /api/show; accept a GET answer too, as the runner check contract names it.
        status, data = self.request("GET", "/api/show")
        if 200 <= status < 300:
            error = response_error(data)
            if error:
                fail(f"Ollama GET /api/show failed for {name}: {error}")
            try:
                document = json.loads(data.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError) as exc:
                fail(f"Ollama GET /api/show returned invalid JSON: {exc}")
            if not isinstance(document, dict):
                fail("Ollama GET /api/show returned an unexpected answer")
            return
        status, data = self.request("POST", "/api/show", {"model": name})
        error = response_error(data)
        if not 200 <= status < 300:
            fail(f"Ollama POST /api/show failed with HTTP {status}: {error or response_detail(data)}")
        if error:
            fail(f"Ollama POST /api/show failed for {name}: {error}")
        try:
            document = json.loads(data.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError) as exc:
            fail(f"Ollama POST /api/show returned invalid JSON: {exc}")
        if not isinstance(document, dict):
            fail("Ollama POST /api/show returned an unexpected answer")


def read_manifest(pending):
    path = pending / MANIFEST
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        fail(f"cannot read {path}: {exc}")
    except (ValueError, UnicodeDecodeError) as exc:
        fail(f"{path} is not valid JSON: {exc}")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("gguf"), dict):
        fail(f"{path} has no gguf section")
    gguf = manifest["gguf"]
    if gguf.get("file") != GGUF:
        fail(f"{path}: gguf.file must be {GGUF}")
    size = gguf.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        fail(f"{path}: gguf.size must be a positive integer")
    sha = gguf.get("sha256")
    if not isinstance(sha, str) or not SHA256.fullmatch(sha):
        fail(f"{path}: gguf.sha256 must be 64 hexadecimal characters")
    return size, sha.lower()


def verify_gguf(pending, size, sha):
    path = pending / GGUF
    if not path.is_file():
        fail(f"{path} is missing")
    try:
        actual_size = path.stat().st_size
    except OSError as exc:
        fail(f"cannot read {path}: {exc}")
    if actual_size != size:
        fail(f"{path} has size {actual_size}, but {MANIFEST} says {size}")
    try:
        actual_sha = sha256_file(path)
    except OSError as exc:
        fail(f"cannot read {path}: {exc}")
    if actual_sha != sha:
        fail(f"{path} has SHA-256 {actual_sha}, but {MANIFEST} says {sha}")


def write_record(folder, record):
    path = folder / IMPORT_RECORD
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    data = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        fail(f"cannot write {path}: {exc}")
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def check(name):
    root = Path(os.environ.get("LOAF_EXPORT_ROOT") or DEFAULT_EXPORT_ROOT)
    url = os.environ.get("LOAF_OLLAMA_URL") or DEFAULT_OLLAMA_URL
    live_models = Ollama(url).tags()
    folder = root / export_folder(name)
    record = read_record(folder / IMPORT_RECORD)
    owner = export_owner(folder)
    if name not in live_models:
        answer = {"name": name, "exists": False, "replaceable": False, "reason": "new", "owner": owner}
        if folder.is_dir():
            answer.update({"history": True, "kept": is_kept(record, name)})
        print(json.dumps(answer), flush=True)
        return
    live = live_models[name]
    if is_kept(record, name):
        replaceable, reason = False, "kept"
    elif record_matches(record, name, live):
        replaceable, reason = True, "replace"
    else:
        replaceable, reason = False, "other"
    print(json.dumps({"name": name, "exists": True, "replaceable": replaceable, "reason": reason,
                      "owner": owner}), flush=True)


def register(name):
    pending = Path(os.environ.get("LOAF_EXPORT_PENDING") or DEFAULT_EXPORT_PENDING)
    history = Path(os.environ.get("LOAF_EXPORT_ROOT") or DEFAULT_EXPORT_ROOT)
    url = os.environ.get("LOAF_OLLAMA_URL") or DEFAULT_OLLAMA_URL
    size, sha = read_manifest(pending)
    verify_gguf(pending, size, sha)

    ollama = Ollama(url)
    live_models = ollama.tags()
    exists = name in live_models
    folder = history / export_folder(name)
    record = read_record(folder / IMPORT_RECORD)
    owner = export_owner(folder)
    current = os.environ.get("LOAF_LUNTU_JOB_ACCOUNT") or ""
    admin = os.environ.get("LOAF_LUNTU_JOB_ADMIN") == "1"
    if owner and current and owner != current and not admin:
        fail(f"{name} belongs to another research account; choose another name.")
    if is_kept(record, name):
        fail(f"{name} is a kept version, which no export replaces. Choose another name.")
    skip = False
    if exists:
        live = live_models[name]
        pending_record = read_record(pending / IMPORT_RECORD)
        if not (record_matches(record, name, live) or pending_matches(pending_record, name, live, sha)):
            fail(f"Ollama already has {name} from another model; choose another name.")
        # A retry after the model was created but the export could not finish resumes without uploading again.
        skip = pending_matches(pending_record, name, live, sha)

    if not skip:
        if not ollama.blob_exists(sha):
            ollama.upload(sha, pending / GGUF, size)
        # OLLAMA_NOPRUNE keeps the GGUF of a replaced model, but removing its last name deletes it.
        if exists:
            ollama.copy(name, REPLACED)
        try:
            ollama.create(name, sha)
        except Failure:
            if exists:
                with contextlib.suppress(Failure):
                    ollama.delete(REPLACED)
            raise

    live_models = ollama.tags()
    if name not in live_models or not isinstance(live_models.get(name), str) or not live_models[name]:
        fail(f"Ollama does not list {name} after the export registration.")
    live = live_models[name]
    ollama.verify_show(name)

    record = {"chat": name, "gguf_sha256": sha, "size": size, "ollama_digest": live,
              "imported": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    write_record(pending, record)
    # After the record, so that a retry resumes here when the deletion fails.
    if REPLACED in live_models:
        ollama.delete(REPLACED)
    print(json.dumps({"chat": name, "gguf_sha256": sha, "size": size, "ollama_digest": live}), flush=True)


def list_models():
    url = os.environ.get("LOAF_OLLAMA_URL") or DEFAULT_OLLAMA_URL
    print(json.dumps({"models": Ollama(url).tag_entries()}), flush=True)


def delete_model():
    url = os.environ.get("LOAF_OLLAMA_URL") or DEFAULT_OLLAMA_URL
    name = env_name("LOAF_LUNTU_OLLAMA_MODEL", "model")
    Ollama(url).delete(name)
    print(json.dumps({"deleted": name}), flush=True)


def rename_model():
    url = os.environ.get("LOAF_OLLAMA_URL") or DEFAULT_OLLAMA_URL
    source = env_name("LOAF_LUNTU_OLLAMA_MODEL", "model")
    destination = env_name("LOAF_LUNTU_OLLAMA_NEW_NAME", "new model name")
    if source == destination:
        fail(f"{source} already has that name")
    ollama = Ollama(url)
    live = ollama.tags()
    if source not in live:
        fail(f"Ollama has no model {source}")
    if destination in live:
        fail(f"{destination} already exists in Ollama; choose another name")
    ollama.copy(source, destination)
    try:
        ollama.delete(source)
    except Failure as exc:
        fail(f"copied {source} to {destination}, but could not remove the old model: {exc}")
    print(json.dumps({"renamed": source, "to": destination}), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true",
                       help="report whether the name is new, replaceable, kept or taken by another model")
    modes.add_argument("--list", action="store_true", help="list the models available in Ollama")
    modes.add_argument("--delete", action="store_true", help="delete the model in LOAF_LUNTU_OLLAMA_MODEL")
    modes.add_argument("--rename", action="store_true",
                       help="rename LOAF_LUNTU_OLLAMA_MODEL to LOAF_LUNTU_OLLAMA_NEW_NAME")
    args = parser.parse_args(argv)
    try:
        if args.list:
            list_models()
        elif args.delete:
            delete_model()
        elif args.rename:
            rename_model()
        else:
            name = export_name()
            if args.check:
                check(name)
            else:
                register(name)
    except Failure as exc:
        print("error: " + " ".join(str(exc).split()), file=sys.stderr, flush=True)
        return 1
    except (OSError, http.client.HTTPException, ValueError) as exc:
        print("error: " + " ".join(str(exc).split()), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
