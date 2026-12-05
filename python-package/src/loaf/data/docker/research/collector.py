"""loaf insight telemetry: the OpenTelemetry Collector and the Langfuse score relay of [insight.telemetry].

The collector receives OTLP traces from Open WebUI's chat-trace function and, with research on, from the research
controller, and then also scrapes the hooked model runners' Prometheus metrics through the research dispatcher.
It forwards traces to the loaf-managed Langfuse and OpenLIT that are enabled, and metrics to OpenLIT. Each destination has its own bounded
queue and bounded retries, so a destination that is down holds up neither the senders nor the other destination.
The collector counts what it sent and dropped per destination on its metrics port.

Langfuse takes scores through its own API. The relay on RELAY_PORT accepts the controller's scores with the
research key and forwards them with the Langfuse project's key pair. Without research, compose.research.yml is
left out, so the research key is not mounted, and neither the runner metrics nor the relay run.

This wrapper reads the secret files as root, then runs the collector and the relay as nobody. The secrets exist
only in the collector's environment and this process; they are in no file and no container configuration.
"""

from __future__ import annotations

import base64
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

# Fixed paths and ports inside the telemetry container.
COLLECTOR = "/usr/local/bin/otelcol"
RESEARCH_KEY = Path("/run/secrets/research-key")
LANGFUSE_SECRETS = Path("/run/secrets/insight-langfuse-secrets")
DISPATCHER = "research-dispatcher:8085"
NOBODY = 65534
RECEIVER_PORT = 4318
RELAY_PORT = 4319
HEALTH_PORT = 13133
METRICS_PORT = 8888
SCRAPE_SECONDS = 15
SCORE_LIMIT = 1024 * 1024


# Build an OTLP/HTTP exporter with a bounded queue and retry time.
def exporter(endpoint: str, retry_seconds: int, headers: dict | None = None, *, traces_path: str | None = None):
    """An OTLP/HTTP exporter with a bounded queue and retries that give up after retry_seconds."""
    target = {"traces_endpoint": endpoint + traces_path} if traces_path else {"endpoint": endpoint}
    return {
        **target, **({"headers": headers} if headers else {}),
        "timeout": "10s",
        "sending_queue": {"enabled": True, "queue_size": 1000},
        # The collector requires the longest pause between attempts to fit into the whole retry time.
        "retry_on_failure": {"enabled": True, "initial_interval": f"{min(2, retry_seconds)}s",
                             "max_interval": f"{min(15, retry_seconds)}s", "max_elapsed_time": f"{retry_seconds}s"},
    }


# Build one collector config: traces to enabled backends, metrics only to OpenLIT.
def configuration(environ: dict[str, str], *, langfuse_authorization: bool, runners: bool) -> dict:
    """The collector configuration as JSON, which the collector reads as YAML; runners adds the runner metrics."""
    retry = int(environ.get("LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS", "120"))
    langfuse = environ.get("LOAF_INSIGHT_TELEMETRY_LANGFUSE", "").rstrip("/")
    openlit = environ.get("LOAF_INSIGHT_TELEMETRY_OPENLIT", "").rstrip("/")

    # A destination that is not configured is left out entirely, not disabled.
    exporters = {}

    # Langfuse receives traces at /v1/traces with the project's Basic auth.
    if langfuse:
        if not langfuse_authorization:
            raise SystemExit("insight-telemetry: Langfuse needs its project keys in the Langfuse secret file")
        # Langfuse takes traces only, at its own path below the OTLP base URL.
        exporters["otlp_http/langfuse"] = exporter(langfuse, retry, {"Authorization": "${env:LANGFUSE_AUTHORIZATION}"},
                                                   traces_path="/v1/traces")
    if openlit:
        exporters["otlp_http/openlit"] = exporter(openlit, retry)
    if not exporters:
        raise SystemExit("insight-telemetry: enable [insight.langfuse], [insight.openlit] or both")

    # Shared processors keep batching and memory limits identical per signal.
    processors = ["memory_limiter", "batch"]
    receivers = {"otlp": {"protocols": {"http": {"endpoint": f"0.0.0.0:{RECEIVER_PORT}"}}}}
    pipelines = {"traces": {"receivers": ["otlp"], "processors": processors, "exporters": sorted(exporters)}}

    # With research on, OpenLIT also receives scraped llama.cpp metrics from the dispatcher.
    if openlit and runners:
        # The runners' llama.cpp metrics, which the dispatcher labels with runner and model.
        receivers["prometheus"] = {"config": {"scrape_configs": [{
            "job_name": "research-runners", "scrape_interval": f"{SCRAPE_SECONDS}s",
            "metrics_path": "/v1/metrics", "static_configs": [{"targets": [DISPATCHER]}],
            "authorization": {"type": "Bearer", "credentials": "${env:RESEARCH_KEY}"},
        }]}}
        pipelines["metrics"] = {"receivers": ["otlp", "prometheus"], "processors": processors,
                                "exporters": ["otlp_http/openlit"]}

    return {
        "extensions": {"health_check": {"endpoint": f"0.0.0.0:{HEALTH_PORT}"}},
        "receivers": receivers,
        "processors": {"memory_limiter": {"check_interval": "1s", "limit_mib": 160}, "batch": {}},
        "exporters": exporters,
        "service": {
            "extensions": ["health_check"],
            "telemetry": {"metrics": {"level": "normal", "readers": [{"pull": {"exporter": {"prometheus": {
                "host": "0.0.0.0", "port": METRICS_PORT}}}}]}},
            "pipelines": pipelines,
        },
    }


# Read a KEY=VALUE secret file, ignoring lines without a separator.
def read_env_file(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except OSError:
        return {}

    return dict(line.split("=", 1) for line in lines if "=" in line)


# Return the Basic Authorization header for the Langfuse project key pair.
def authorization(path: Path = LANGFUSE_SECRETS) -> str | None:
    """The Basic Authorization header of the Langfuse project's key pair, or None without it."""
    values = read_env_file(path)
    public, secret = values.get("LANGFUSE_INIT_PROJECT_PUBLIC_KEY"), values.get("LANGFUSE_INIT_PROJECT_SECRET_KEY")

    if not public or not secret:
        return None

    return "Basic " + base64.b64encode(f"{public}:{secret}".encode()).decode()


# Bridge the controller's score batches to Langfuse's own scores API.
class ScoreRelay(BaseHTTPRequestHandler):
    """POST /v1/scores with the research key: forward a batch to Langfuse, retrying briefly."""

    key = b""
    url = ""
    header = ""
    attempts = 3
    counts = {"sent": 0, "send_failed": 0}
    lock = threading.Lock()

    # Silence BaseHTTPRequestHandler's stderr access log.
    def log_message(self, *args):
        pass

    # Send a small JSON reply with an explicit length.
    def reply(self, status: HTTPStatus, payload: dict) -> None:
        data = json.dumps(payload).encode()

        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # Expose the relay's delivery counters for the controller's status checks.
    def do_GET(self):  # noqa: N802 - http.server naming
        if self.path == "/v1/counts":
            with self.lock:
                return self.reply(HTTPStatus.OK, {"langfuse-scores": dict(self.counts)})
        self.reply(HTTPStatus.NOT_FOUND, {"error": "no route"})

    # Authenticate, validate a score batch, forward it and update counters.
    def do_POST(self):  # noqa: N802
        if self.path != "/v1/scores":
            return self.reply(HTTPStatus.NOT_FOUND, {"error": "no route"})

        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), b"Bearer " + self.key):
            return self.reply(HTTPStatus.UNAUTHORIZED, {"error": "missing or wrong research key"})

        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= SCORE_LIMIT:
                raise ValueError("expected a body of at most 1 MiB")
            scores = json.loads(self.rfile.read(length))["scores"]
            if not isinstance(scores, list) or not all(isinstance(score, dict) for score in scores):
                raise ValueError("expected a list of score objects")
        except (ValueError, KeyError, TypeError) as exc:
            return self.reply(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        sent = self.forward(scores) if scores else 0
        with self.lock:
            self.counts["sent"] += sent
            self.counts["send_failed"] += len(scores) - sent

        self.reply(HTTPStatus.OK, {"sent": sent, "failed": len(scores) - sent})

    # Forward scores, retrying only failures that may succeed later.
    def forward(self, scores: list[dict]) -> int:
        request = urllib.request.Request(self.url, data=json.dumps(scores).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "Authorization": self.header})

        # Retry with linear backoff; a rejected batch is not retried forever.
        for attempt in range(self.attempts):
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    if response.status == HTTPStatus.MULTI_STATUS:
                        return json.load(response)["accepted"]
                    return len(scores)
            except urllib.error.HTTPError as exc:
                if exc.code < 500 and exc.code != 429:
                    break
            except (urllib.error.URLError, OSError):
                pass
            except (ValueError, KeyError):
                break

            if attempt + 1 < self.attempts:
                time.sleep(2 * (attempt + 1))

        return 0


# Load secrets while root, then run the collector and relay unprivileged.
def main() -> int:
    header = authorization()
    # The research key is mounted only with research on.
    research_key = RESEARCH_KEY.read_bytes().strip() if RESEARCH_KEY.is_file() else b""
    config = configuration(os.environ, langfuse_authorization=bool(header), runners=bool(research_key))
    environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LOAF_COLLECTOR_CONFIG": json.dumps(config)}

    if research_key:
        environment["RESEARCH_KEY"] = research_key.decode()
    if header:
        environment["LANGFUSE_AUTHORIZATION"] = header

    if os.getuid() == 0:
        # The secrets are read; the collector and the relay run without privileges or capabilities.
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)

    # Pass the collector config through the environment, so no secret file is written.
    collector = subprocess.Popen([COLLECTOR, "--config", "env:LOAF_COLLECTOR_CONFIG"], env=environment)

    # Start the score relay only for research, and when both Langfuse and its project keys exist.
    langfuse = os.environ.get("LOAF_INSIGHT_TELEMETRY_LANGFUSE", "").rstrip("/")
    if langfuse and header and research_key:
        ScoreRelay.key, ScoreRelay.header = research_key, header
        ScoreRelay.url = langfuse.removesuffix("/otel") + "/scores"
        relay = ThreadingHTTPServer(("0.0.0.0", RELAY_PORT), ScoreRelay)
        relay.daemon_threads = True
        threading.Thread(target=relay.serve_forever, daemon=True).start()

    # Forward SIGTERM to the collector and return its exit code.
    signal.signal(signal.SIGTERM, lambda *_: collector.terminate())

    return collector.wait()


# Run as the container's main process.
if __name__ == "__main__":
    sys.exit(main())
