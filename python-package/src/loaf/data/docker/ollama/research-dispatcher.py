"""loaf research dispatcher: the research controller's narrow door into Ollama's runners.

The Ollama serving container starts this process only with [research] enabled = true. It finds the
llama-server runners that Ollama started through the research runner hook, which preloads the staged
adapters at scale 0, and forwards an allowlist of their endpoints to the research controller over the
internal research network. It never forwards a request that changes a runner's global state, and it
refuses adapter selections that would silently fall back to the global scales.

Standard library only; it runs in the Ollama image.
"""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

# Container-local endpoints: Ollama on loopback, the hooked runner binary and the key secret.
OLLAMA = os.environ.get("LOAF_RESEARCH_OLLAMA_URL", "http://127.0.0.1:11434")
REAL_RUNNER = "/usr/lib/ollama/llama-server-ollama"
KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_KEY_FILE", "/run/secrets/research-key"))
PROC = Path("/proc")
PORT = int(os.environ.get("LOAF_RESEARCH_DISPATCHER_PORT", "8085"))
TIMEOUT = float(os.environ.get("LOAF_RESEARCH_REQUEST_TIMEOUT", "600"))
BODY_LIMIT = 1024 * 1024
# Read-only observation and request-scoped work; POST /lora-adapters, /props and slot actions stay closed.
GET_ENDPOINTS = {"health", "props", "lora-adapters", "slots", "metrics"}
POST_ENDPOINTS = {"completion", "tokenize", "detokenize", "apply-template"}
DIGEST = re.compile(r"sha256-([0-9a-f]{64})$")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}")
ADAPTER_PATH = re.compile(r"/research/config/adapters/([0-9a-f]{64})\.gguf")
# ggml loads one shared library per compute backend, such as libggml-cpu-haswell.so or libggml-cuda.so.
BACKEND = re.compile(r"/libggml-([a-z0-9_-]+)\.so")


# A request error with the HTTP status that the handler should return.
class RequestError(Exception):
    # Keep the status beside the message so handlers can reply without guessing.
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


# Epoch seconds when the host booted, from /proc/stat.
def boot_time() -> float:
    for line in (PROC / "stat").read_text().splitlines():
        if line.startswith("btime "):
            return float(line.split()[1])
    return 0.0


# Read the loaded ggml shared libraries, the only reliable device hint.
def backends(pid: int) -> list[str]:
    """The ggml compute backends that a runner process has loaded: the device its results come from."""
    try:
        maps = (PROC / str(pid) / "maps").read_text()
    except OSError:
        return []

    return sorted({name for name in BACKEND.findall(maps) if name != "base"})


# Identify a hooked llama-server from /proc without trusting HTTP endpoints.
def runner(pid: int) -> dict | None:
    """Describe one live model runner, or None for other processes and discovery runs."""
    try:
        argv = (PROC / str(pid) / "cmdline").read_bytes().split(b"\0")[:-1]
        stat = (PROC / str(pid) / "stat").read_text()
    except OSError:
        return None
    args = [item.decode("utf-8", "replace") for item in argv]
    if not args or args[0] != REAL_RUNNER or "--model" not in args or "--port" not in args:
        return None

    options = {args[i]: args[i + 1] for i in range(1, len(args) - 1) if args[i].startswith("-")}
    model = options.get("--model", "")
    match = DIGEST.search(model)
    # Field 22 of /proc/PID/stat, after the parenthesized command name, is the start time in clock ticks.
    ticks = int(stat.rsplit(")", 1)[1].split()[19])
    adapters = [args[i + 1].rsplit(":", 1)[0] for i in range(len(args) - 1) if args[i] == "--lora-scaled"]

    return {
        "id": f"{pid}-{ticks}", "pid": pid,
        "started": round(boot_time() + ticks / os.sysconf("SC_CLK_TCK"), 2),
        "port": int(options["--port"]), "model_path": model, "digest": match.group(1) if match else None,
        "research_adapters": adapters, "parallel": int(options.get("-np", "1")),
        "context": int(options.get("-c", "0")), "backends": backends(pid), "args": args[1:],
    }


# Snapshot the live hooked runners in start order, which stays stable across requests.
def runners() -> list[dict]:
    found = []

    for entry in PROC.iterdir():
        if entry.name.isdigit() and (item := runner(int(entry.name))) is not None:
            found.append(item)

    return sorted(found, key=lambda item: item["started"])


# Send JSON to a runner or Ollama and return status and raw bytes.
def http_json(method: str, url: str, body=None, timeout: float = TIMEOUT):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})

    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read()


# Map an Ollama model to the GGUF blob digest that its runner serves.
def model_digest(name: str) -> str:
    """The blob digest of an Ollama model's weights, from its Modelfile's FROM line."""
    _, raw = http_json("POST", f"{OLLAMA}/api/show", {"model": name}, timeout=30)

    # The Modelfile's FROM line names the weights blob.
    for line in json.loads(raw).get("modelfile", "").splitlines():
        if line.startswith("FROM ") and (match := DIGEST.search(line.strip())):
            return match.group(1)
    raise RequestError(HTTPStatus.UNPROCESSABLE_ENTITY, f"Ollama model {name} has no GGUF weights blob")


# List Ollama models with their weight digests, skipping models without GGUF weights.
def models() -> list[dict]:
    _, raw = http_json("GET", f"{OLLAMA}/api/tags", timeout=30)
    result = []

    for item in json.loads(raw).get("models", []):
        try:
            digest = model_digest(item["name"])
        except (RequestError, urllib.error.URLError, OSError):
            digest = None
        result.append({"name": item["name"], "digest": digest, "size": item.get("size")})

    return result


# Ask Ollama to load a model and return the hooked runner that it started.
def load(name: str, keep_alive: str) -> dict:
    """Ask Ollama to load a model, so that its runner starts through the hook, and return that runner."""
    if not NAME.fullmatch(name) or not re.fullmatch(r"-1|0|[1-9][0-9]{0,5}[smh]?", keep_alive):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid model name or keep_alive")

    digest = model_digest(name)
    http_json("POST", f"{OLLAMA}/api/generate", {"model": name, "keep_alive": keep_alive})

    # The newest runner is the one the load request just created.
    for item in reversed(runners()):
        if item["digest"] == digest:
            return item
    raise RequestError(HTTPStatus.BAD_GATEWAY, f"Ollama loaded {name}, but no hooked runner serves it")


# Force a runner restart so it loads newly staged hooks, waiting for idle first.
def reload(name: str, keep_alive: str, wait: float = 120.0) -> dict:
    """Unload a model and load it again, so that its next runner picks up newly staged research hooks.

    Ollama unloads a runner only once no request uses it, so ordinary chats are not cut off. Each ordinary
    request renews the runner's keep-alive, so the unload request repeats until the model is idle once.
    """
    if not NAME.fullmatch(name):
        raise RequestError(HTTPStatus.BAD_REQUEST, "invalid model name")

    digest = model_digest(name)
    deadline = time.monotonic() + wait

    # Repeat the unload request because ordinary chats keep renewing the keep-alive.
    while any(item["digest"] == digest for item in runners()):
        if time.monotonic() > deadline:
            raise RequestError(HTTPStatus.GATEWAY_TIMEOUT,
                               f"{name} was not idle within {wait:.0f} s; its runner keeps the previous hooks")
        http_json("POST", f"{OLLAMA}/api/generate", {"model": name, "keep_alive": 0})
        time.sleep(2)

    return load(name, keep_alive)


# One Prometheus sample line, split into name, labels and value.
METRIC_LINE = re.compile(r"([A-Za-z_:][A-Za-z0-9_:]*)(\{[^}]*\})? (.+)")


# Merge every runner's Prometheus metrics into one labeled exposition.
def runner_metrics() -> str:
    """The Prometheus metrics of every hooked runner, each sample labelled with its runner and model.

    Metric families keep one HELP and TYPE line each, as Prometheus requires, followed by every runner's samples.
    """

    # Collect metric families first so HELP and TYPE lines stay unique per family.
    families: dict[str, list[str]] = {}
    for item in runners():
        try:
            _, raw = http_json("GET", f"http://127.0.0.1:{item['port']}/metrics", timeout=10)
        except (urllib.error.URLError, OSError):
            continue

        # Add runner identity to every sample so series stay distinct.
        labels = f'runner="{item["id"]}",model_sha256="{item["digest"] or ""}"'
        for line in raw.decode("utf-8", "replace").splitlines():
            if line.startswith("#"):
                parts = line.split(" ", 3)
                if len(parts) >= 3 and parts[1] in ("HELP", "TYPE"):
                    lines = families.setdefault(parts[2], [])
                    if line not in lines:
                        lines.insert(len([entry for entry in lines if entry.startswith("#")]), line)
                continue
            match = METRIC_LINE.fullmatch(line.strip())
            if not match:
                continue
            name, existing, value = match.groups()
            inner = f"{existing[1:-1]},{labels}" if existing and existing != "{}" else labels
            families.setdefault(name, []).append(f"{name}{{{inner}}} {value}")

    return "".join(line + "\n" for lines in families.values() for line in lines)


# Accept a finite numeric adapter scale in llama.cpp's supported range.
def scale(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -8 <= value <= 8


# Translate either adapter naming scheme into one complete lora vector, or refuse.
def bind_adapter_scales(target: dict, body: dict) -> None:
    """Bind a complete adapter scale vector to one completion, or refuse it.

    A request names adapters either by the SHA-256 of their staged file ("adapters": {"<sha256>": scale}) or by
    the runner's own IDs ("lora": [{"id": 0, "scale": 0.5}]). Either way it must name each loaded adapter once:
    llama-server treats an empty list as "use the global scales" and ignores unknown IDs, so such a request would
    silently measure something else than it asks for. The global scales must still be 0, the value that keeps
    ordinary chats on the base model.
    """

    if "lora" not in body and "adapters" not in body:
        return
    if "lora" in body and "adapters" in body:
        raise RequestError(HTTPStatus.BAD_REQUEST, "name adapters either by lora ID or by sha256, not both")

    _, raw = http_json("GET", f"http://127.0.0.1:{target['port']}/lora-adapters", timeout=30)
    loaded = json.loads(raw)
    if any(item.get("scale") != 0 for item in loaded):
        raise RequestError(HTTPStatus.CONFLICT, "a global adapter scale of this runner is not 0")
    if "adapters" in body:
        by_digest = {match.group(1): item["id"] for item in loaded
                     if (match := ADAPTER_PATH.fullmatch(str(item.get("path", ""))))}
        selection = body.pop("adapters")
        if not isinstance(selection, dict) or set(selection) != set(by_digest) or not all(
                scale(value) for value in selection.values()):
            raise RequestError(HTTPStatus.BAD_REQUEST, "adapters must map the sha256 of each loaded adapter "
                                                        f"{sorted(by_digest)} to a scale from -8 to 8")
        body["lora"] = [{"id": by_digest[digest], "scale": float(value)} for digest, value in selection.items()]
        return

    selection = body["lora"]
    ids = {item["id"] for item in loaded}
    named = [item.get("id") if isinstance(item, dict) else None for item in selection] \
        if isinstance(selection, list) else []
    if not named or sorted(named, key=str) != sorted(ids) or not all(scale(item.get("scale")) for item in selection):
        raise RequestError(HTTPStatus.BAD_REQUEST, f"lora must name each loaded adapter id {sorted(ids)} once")


# HTTP surface for the controller: discovery, load and reload, and scoped forwarding.
class Handler(BaseHTTPRequestHandler):
    server_version = "loaf-research-dispatcher/1"
    key = b""

    # Prefix BaseHTTPRequestHandler's request log with the dispatcher's name.
    def log_message(self, format, *args):  # noqa: A002 - BaseHTTPRequestHandler's signature
        sys.stderr.write("research-dispatcher: " + (format % args) + "\n")

    # Send a JSON or raw response with an explicit content type and length.
    def reply(self, status: HTTPStatus, payload, *, raw: bytes | None = None, content_type="application/json"):
        data = raw if raw is not None else json.dumps(payload).encode()

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # Constant-time bearer check against the key read at startup.
    def authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        return bool(self.key) and hmac.compare_digest(header.encode(), b"Bearer " + self.key)

    # Read a bounded JSON object; refuse anything else before dispatch.
    def body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)

        if length > BODY_LIMIT:
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request body exceeds 1 MiB")

        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except ValueError as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, f"invalid JSON: {exc}") from exc

        if not isinstance(value, dict):
            raise RequestError(HTTPStatus.BAD_REQUEST, "expected a JSON object")

        return value

    # Route one request, mapping runner and request errors to HTTP responses.
    def handle_method(self, method: str) -> None:
        path = self.path.split("?", 1)[0].rstrip("/")

        if path == "/health":
            return self.reply(HTTPStatus.OK, {"status": "ok"})
        if not self.authorized():
            return self.reply(HTTPStatus.UNAUTHORIZED, {"error": "missing or wrong research key"})

        try:
            if method == "GET" and path == "/v1/runners":
                return self.reply(HTTPStatus.OK, {"runners": runners()})
            if method == "GET" and path == "/v1/models":
                return self.reply(HTTPStatus.OK, {"models": models()})
            if method == "GET" and path == "/v1/metrics":
                # The telemetry collector scrapes every runner here; nothing about a runner changes.
                return self.reply(HTTPStatus.OK, None, raw=runner_metrics().encode(),
                                  content_type="text/plain; version=0.0.4")
            if method == "POST" and path in ("/v1/runners/load", "/v1/runners/reload"):
                body = self.body()
                action = reload if path.endswith("reload") else load
                return self.reply(HTTPStatus.OK, action(str(body.get("model", "")), str(body.get("keep_alive", "10m"))))
            parts = path.split("/")
            if len(parts) == 5 and parts[:3] == ["", "v1", "runners"]:

                # Only /v1/runners/{id}/{endpoint} paths reach forwarding.
                return self.forward(method, parts[3], parts[4])
            raise RequestError(HTTPStatus.NOT_FOUND, f"no route {method} {path}")
        except RequestError as exc:
            self.reply(exc.status, {"error": str(exc)})
        except urllib.error.HTTPError as exc:
            self.reply(HTTPStatus(exc.code), None, raw=exc.read())
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self.reply(HTTPStatus.BAD_GATEWAY, {"error": f"{type(exc).__name__}: {exc}"})

    # Forward one allowlisted endpoint to the runner generation the client saw.
    def forward(self, method: str, runner_id: str, endpoint: str) -> None:
        allowed = GET_ENDPOINTS if method == "GET" else POST_ENDPOINTS

        if endpoint not in allowed:
            raise RequestError(HTTPStatus.FORBIDDEN, f"{method} /{endpoint} is not available to research requests")

        target = next((item for item in runners() if item["id"] == runner_id), None)
        if target is None:
            # A different ID means another runner lifetime: the experiment must not continue silently.
            raise RequestError(HTTPStatus.GONE, f"runner {runner_id} is no longer running")

        body = self.body() if method == "POST" else None
        if body is not None and endpoint == "completion":
            # A research completion recomputes its whole prompt, so that no other request's cache shapes it.
            body["stream"], body["cache_prompt"] = False, False
            bind_adapter_scales(target, body)

        status, raw = http_json(method, f"http://127.0.0.1:{target['port']}/{endpoint}", body)
        if body is not None and endpoint == "completion" and status == 200:
            reused = json.loads(raw).get("timings", {}).get("cache_n", 0)
            if reused:
                raise RequestError(HTTPStatus.BAD_GATEWAY, f"the runner reused {reused} cached prompt tokens")
        content_type = "text/plain; version=0.0.4" if endpoint == "metrics" else "application/json"

        self.reply(HTTPStatus(status), None, raw=raw, content_type=content_type)

    # Handle the read-only discovery, metrics and runner endpoints.
    def do_GET(self):  # noqa: N802 - http.server naming
        self.handle_method("GET")

    # Handle model loading and request-scoped runner work.
    def do_POST(self):  # noqa: N802
        self.handle_method("POST")


# Read the key, require a minimum length, and serve until the container stops.
def main() -> int:
    try:

        # Fail closed when the key secret is missing or too short.
        Handler.key = KEY_FILE.read_bytes().strip()
    except OSError as exc:
        print(f"research-dispatcher: cannot read the research key: {exc}", file=sys.stderr)
        return 2
    if len(Handler.key) < 16:
        print("research-dispatcher: the research key is shorter than 16 bytes", file=sys.stderr)
        return 2

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    print(f"research-dispatcher: listening on port {PORT}", file=sys.stderr, flush=True)

    server.serve_forever()

    return 0


# Run the dispatcher as the container's foreground process.
if __name__ == "__main__":
    sys.exit(main())
