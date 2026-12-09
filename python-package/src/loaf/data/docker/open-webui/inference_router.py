"""Serve the deployment's approved shared models to authenticated WebUI users.

LOAF_INFERENCE_API selects the backend's API: ollama, the default, for Ollama's own and OpenAI-compatible routes
with Ollama's model names, or openai for vLLM's OpenAI routes with its exact served model names.
"""

from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from open_webui.utils.inference_catalogue import INFERENCE, LISTS, READS, filter_listing, model_name
from open_webui.utils.inference_identity import HEADER, authenticate


# vLLM: the model listing and text generation only; its adapter, tokenizer and admin routes stay unreachable.
OPENAI_READS = {"/v1/models"}
OPENAI_INFERENCE = {"/v1/chat/completions", "/v1/completions"}
MAX_BODY = 32 * 1024 * 1024
MAX_LIST = 8 * 1024 * 1024


# vLLM serves exactly its configured names; there is no tag to complete.
def served_name(value):
    return value if isinstance(value, str) and value else None


class Router(BaseHTTPRequestHandler):
    # Close-delimited streaming preserves Ollama NDJSON and OpenAI SSE without emitting connection headers.
    timeout = 60
    audience: str
    key: bytes
    upstream_host: str
    upstream_port: int
    models: frozenset[str]
    deployment = ""
    reads, inference, name = READS, INFERENCE, staticmethod(model_name)

    def reply(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def route(self):
        if self.command == "GET" and self.path == "/health":
            return self.reply(200, {"status": "ok"})
        tokens = self.headers.get_all(HEADER, [])
        claims = authenticate(self.key, self.audience, tokens[0], self.command, self.path) \
            if len(tokens) == 1 else None
        if claims is None:
            return self.reply(401, {"error": "a current Ferry inference assertion is required"})

        routes = self.reads if self.command == "GET" else self.inference
        if self.path not in routes:
            return self.reply(404, {"error": "unknown inference endpoint"})
        approved = self.models
        if self.deployment:
            grants = claims.get("models")
            if claims.get("deployment") != self.deployment:
                return self.reply(403, {"error": "a grant for the current vLLM deployment is required"})
            if not isinstance(grants, list) or not all(isinstance(grant, str) for grant in grants):
                return self.reply(403, {"error": "a vLLM model grant is required"})
            approved = self.models.intersection(grants)
        body = None
        if self.command == "POST":
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not lengths[0].isdigit():
                return self.reply(400, {"error": "a JSON request with a content length is required"})
            length = int(lengths[0]) if len(lengths[0]) < 10 else MAX_BODY + 1
            if length > MAX_BODY:
                return self.reply(413, {"error": "inference request is too large"})
            try:
                request = json.loads(self.rfile.read(length))
            except (ValueError, RecursionError, TimeoutError):
                return self.reply(400, {"error": "invalid inference request"})
            if not isinstance(request, dict):
                return self.reply(400, {"error": "an inference request object is required"})
            selected = self.name(request.get("model"))
            if self.deployment and grants != [selected]:
                return self.reply(403, {"error": "the model is outside the account grant"})
            if selected not in self.models:
                return self.reply(404, {"error": "unknown inference model"})
            request["model"] = selected
            request.pop("name", None)
            request.pop("keep_alive", None)
            body = json.dumps(request).encode()
        self.forward(body, approved)

    def forward(self, body, approved):
        connection = HTTPConnection(self.upstream_host, self.upstream_port, timeout=600)
        sent = False
        try:
            headers = {"Content-Type": "application/json"} if body else {}
            if self.deployment:
                headers["Authorization"] = f"Bearer {self.deployment}"
            connection.request(self.command, self.path, body, headers)
            response = connection.getresponse()
            if response.status == 401 and self.deployment:
                return self.reply(503, {"error": "the active vLLM deployment does not match the gateway"})
            if 300 <= response.status < 400:
                return self.reply(502, {"error": "inference backend returned a redirect"})
            if response.status == 200 and self.path in LISTS:
                listing = json.loads(response.read(MAX_LIST + 1))
                try:
                    return self.reply(200, filter_listing(self.path, listing, approved, self.name))
                except ValueError as exc:
                    return self.reply(502, {"error": str(exc)})
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "application/json"))
            self.end_headers()
            sent = True
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, HTTPException, ValueError, RecursionError):
            if not sent:
                self.reply(502, {"error": "inference backend is unavailable"})
        finally:
            connection.close()

    do_GET = route
    do_POST = route


def main():
    upstream = urlsplit(os.environ["LOAF_INFERENCE_UPSTREAM"])
    if upstream.scheme != "http" or not upstream.hostname or upstream.path or upstream.query or upstream.fragment:
        raise ValueError("an internal HTTP inference backend origin is required")
    Router.upstream_host = upstream.hostname
    Router.upstream_port = upstream.port or 80
    Router.audience = os.environ["LOAF_INFERENCE_ORIGIN"]
    Router.key = Path(os.environ["LOAF_INFERENCE_KEY_FILE"]).read_bytes()
    api = os.environ.get("LOAF_INFERENCE_API", "ollama")
    if api == "openai":
        Router.reads, Router.inference, Router.name = OPENAI_READS, OPENAI_INFERENCE, staticmethod(served_name)
        Router.deployment = os.environ.get("LOAF_VLLM_DEPLOYMENT", "")
        if not re.fullmatch(r"[a-f0-9]{64}", Router.deployment):
            raise ValueError("the vLLM router requires a deployment identity")
    elif api != "ollama":
        raise ValueError("LOAF_INFERENCE_API must be ollama or openai")
    approved = json.loads(os.environ["LOAF_INFERENCE_MODELS"])
    if len(Router.key) < 32 or not isinstance(approved, list) or not all(Router.name(name) for name in approved):
        raise ValueError("the inference router requires a signing key and approved model aliases")
    Router.models = frozenset(map(Router.name, approved))
    with ThreadingHTTPServer(("0.0.0.0", 8090), Router) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
