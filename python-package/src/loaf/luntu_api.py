"""Call Luntu's signed-in JSON API from the host CLI, for scripting and operations without a dedicated command.

The host CLI has the deployment owner's access to the settings database, so it can sign the account headers that the
sign-in gate sends and issue the account's actor token for the guard and runner. A short-lived container of Luntu's own
image joins only Luntu's internal backend network and forwards one HTTP request; it mounts no volumes and holds no keys
after the request has been built.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import re
import subprocess
import time
from typing import Mapping, Sequence
from urllib.parse import urlsplit

from . import accounts, actor, config, luntu

ACCOUNT_HEADER = "X-Loaf-Account"
TIME_HEADER = "X-Loaf-Account-Time"
SIGNATURE_HEADER = "X-Loaf-Account-Signature"
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH")
FIELD_NAME = re.compile(r"[A-Za-z0-9_.\[\]-]{1,64}")
NETWORK = "research-ui-backend"
HOST = "research-ui-backend"
PORT = 7860

REQUEST_HELPER = r'''
import http.client
import json
import os
import sys
import urllib.parse
import uuid

request = json.load(sys.stdin)
target = urllib.parse.urlsplit(request["url"])
headers = dict(request["headers"])
connection = http.client.HTTPConnection(target.hostname, target.port or 80, timeout=3600)
path = target.path + ("?" + target.query if target.query else "")
method = request["method"]
if "json" in request:
    payload = json.dumps(request["json"]).encode("utf-8")
    headers.setdefault("Content-Type", "application/json")
    connection.request(method, path, body=payload, headers=headers)
elif request.get("fields") or request.get("files"):
    boundary = "----loaf" + uuid.uuid4().hex
    parts = []
    for name, value in request.get("fields", {}).items():
        safe_name = str(name).replace('"', "_").replace("\r", "_").replace("\n", "_")
        parts.append(("text", f"--{boundary}\r\nContent-Disposition: form-data; name=\"{safe_name}\"\r\n\r\n{value}\r\n".encode("utf-8")))
    for item in request.get("files", []):
        filename = str(item["filename"]).replace('"', "_").replace("\r", "_").replace("\n", "_")
        safe_field = str(item["field"]).replace('"', "_").replace("\r", "_").replace("\n", "_")
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{safe_field}\"; "
                f"filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode("utf-8")
        parts.append(("file", head, item["path"], item["size"]))
    tail = f"--{boundary}--\r\n".encode("utf-8")
    length = len(tail) + sum(len(part[1]) if part[0] == "text" else len(part[1]) + part[3] + 2 for part in parts)
    connection.putrequest(method, path)
    for name, value in headers.items():
        connection.putheader(name, value)
    connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
    connection.putheader("Content-Length", str(length))
    connection.endheaders()
    for part in parts:
        if part[0] == "text":
            connection.send(part[1])
            continue
        connection.send(part[1])
        with open(part[2], "rb") as stream:
            while chunk := stream.read(1 << 20):
                connection.send(chunk)
        connection.send(b"\r\n")
    connection.send(tail)
else:
    connection.request(method, path, headers=headers)
response = connection.getresponse()
body = response.read().decode("utf-8", "replace")
connection.close()
print(json.dumps({"status": response.status, "body": body}))
'''


def signing_headers(key: bytes, account: str, timestamp: int | None = None) -> dict[str, str]:
    """The gate's signed account headers for one request (docs/proposals/llm-research/luntu.md section 8.3)."""
    timestamp = int(time.time()) if timestamp is None else timestamp
    signature = hmac.new(key, f"{account}\n{timestamp}".encode(), hashlib.sha256).hexdigest()
    return {ACCOUNT_HEADER: account, TIME_HEADER: str(timestamp), SIGNATURE_HEADER: signature}


# Parse a repeated NAME=VALUE option into a mapping, refusing malformed or duplicate names.
def parse_fields(values: Sequence[str] | None) -> dict[str, str]:
    fields: dict[str, str] = {}
    for value in values or ():
        if not isinstance(value, str) or "=" not in value:
            raise config.ConfigError(f"{value!r}: expected NAME=VALUE.")
        name, _, text = value.partition("=")
        if not FIELD_NAME.fullmatch(name) or name in fields:
            raise config.ConfigError(f"{value!r}: field names must be unique, non-empty and use letters, digits, "
                                     "underscore, dot, hyphen or brackets.")
        fields[name] = text
    return fields


# Parse repeated FIELD=PATH options into (field, Path) pairs.
def parse_files(values: Sequence[str] | None) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    for value in values or ():
        if not isinstance(value, str) or "=" not in value:
            raise config.ConfigError(f"{value!r}: expected FIELD=PATH.")
        field, _, text = value.partition("=")
        path = Path(text).expanduser()
        if not FIELD_NAME.fullmatch(field) or not path.is_file():
            raise config.ConfigError(f"{value!r}: field names must use letters, digits, underscore, dot, hyphen or "
                                     "brackets, and paths must be files.")
        files.append((field, path.resolve()))
    return files


# The account of --account (an id or name), else the first administrator account.
def find_account(found: Sequence[Mapping], name: str | None) -> Mapping:
    entries = list(found)
    if not entries:
        raise luntu.LuntuError("Luntu has no accounts yet. Start Luntu with 'loaf run' first.")
    if name:
        chosen = next((entry for entry in entries if entry["id"] == name or entry["name"] == name), None)
        if chosen is None:
            raise luntu.LuntuError(f"No Luntu account has the id or name {name}.")
    else:
        chosen = next((entry for entry in entries if entry["id"] == accounts.FIRST_ACCOUNT), None) or next(
            (entry for entry in entries if "x.users" in entry.get("permissions", ())), entries[0])
    if chosen.get("blocked"):
        raise luntu.LuntuError(f"The Luntu account {chosen['name']} is blocked.")
    return chosen


# One API request on behalf of an account. Returns the HTTP status and the JSON (or text) body.
def call(project: Path, namespace: str, account_name: str | None, method: str, path: str, *,
         json_body=None, fields: Mapping[str, str] | None = None, files: Sequence[tuple[str, Path]] = (),
         dry_run: bool = False, verbose: int = 0) -> tuple[int, object]:
    method = method.upper()
    if method not in METHODS:
        raise config.ConfigError(f"Method must be one of {', '.join(METHODS)}.")
    if not path.startswith("/api/") or any(char in path for char in "\r\n"):
        raise config.ConfigError("PATH must start with /api/ and must not contain line breaks.")
    if json_body is not None and (fields or files):
        raise config.ConfigError("Use either a JSON body or form fields and files, not both.")
    if method == "GET" and (json_body is not None or fields or files):
        raise config.ConfigError("GET requests take no body, fields or files.")
    if files and method not in ("POST", "PUT", "PATCH"):
        raise config.ConfigError("Files can only be sent with POST, PUT or PATCH.")
    for _, source in files:
        if "," in str(source) or "\n" in str(source):
            raise config.ConfigError(f"{source}: paths with commas or line breaks cannot be mounted.")
    if dry_run:
        answer = {"dry_run": True, "method": method, "path": path, "account": account_name or "first administrator",
                  "account_resolved": False,
                  "files": [{"field": field, "path": str(path)} for field, path in files],
                  "fields": dict(fields or {})}
        if json_body is not None:
            answer["json_body"] = json_body
        return 200, answer
    if not luntu.has_store(project, namespace):
        raise luntu.LuntuError("Luntu has not started for this deployment. Start it with 'loaf run' first.")
    store = luntu.open_store(project, namespace)
    try:
        snapshot = store.snapshot()
        accounts_list = store.accounts()
    finally:
        close = getattr(store, "close", None)
        if callable(close):
            close()
    account = find_account(accounts_list, account_name)
    secrets = snapshot.get("secrets") or {}
    signing_key = str(secrets.get("luntu-signing-key") or "").encode()
    actor_key = str(secrets.get("luntu-actor-key") or "").encode()
    if len(signing_key) < 16 or len(actor_key) < 16:
        raise luntu.LuntuError("Luntu's signing or actor key is missing from the settings database.")
    headers = signing_headers(signing_key, account["id"])
    headers[actor.ACTOR_HEADER] = actor.issue(actor_key, account["id"], account.get("permissions") or ())
    request: dict = {"method": method, "url": f"http://{HOST}:{PORT}{path}", "headers": headers}
    mounts: list[str] = []
    if json_body is not None:
        request["json"] = json_body
    if fields or files:
        request["fields"] = dict(fields or {})
        prepared = []
        for index, (field, source) in enumerate(files):
            mounts.extend(["--mount", f"type=bind,source={source},target=/input/{index},readonly"])
            prepared.append({"field": field, "path": f"/input/{index}", "filename": source.name,
                             "size": source.stat().st_size})
        if prepared:
            request["files"] = prepared
    command = [
        "docker", "run", "--rm", "--interactive", "--pull", "never", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true", "--user", f"{luntu.USER}:{luntu.USER}",
        "--network", f"{namespace}_{NETWORK}", *mounts, "--entrypoint", "python3",
        luntu.image_name(namespace), "-c", REQUEST_HELPER,
    ]
    try:
        result = subprocess.run(command, cwd=project, input=json.dumps(request), capture_output=True, text=True,
                                check=False, timeout=3600)
    except subprocess.TimeoutExpired as exc:
        raise luntu.LuntuError("Luntu did not answer within an hour.") from exc
    try:
        answer = json.loads(result.stdout)
    except ValueError:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        lines = detail[-1] if detail else f"the request helper ended with {result.returncode}"
        raise luntu.LuntuError(f"Cannot reach Luntu. Is it running? {lines}") from None
    body = answer.get("body", "")
    try:
        parsed = json.loads(body) if body else None
    except ValueError:
        parsed = body
    return int(answer["status"]), parsed


# The URL path for a workspace resource; it is quoted by the caller when it contains reserved characters.
def api_path(*segments: object) -> str:
    return "/api/" + "/".join(str(segment).strip("/") for segment in segments)
