"""loaf insight telemetry: the OpenTelemetry Collector of [insight.telemetry].

The collector receives OTLP traces from Open WebUI's chat-trace function and, with research on, from the research
controller, and then also scrapes the hooked model runners' Prometheus metrics through the research dispatcher.
It forwards traces and metrics to the loaf-managed OpenLIT through a bounded queue with bounded retries, so an
OpenLIT that is down does not hold up the senders. The collector counts what it sent and dropped on its metrics
port. Without research, compose.research.yml is left out, so the research key is not mounted and the runner
metrics are not scraped.

This wrapper reads the research key as root, then runs the collector as nobody. The key exists only in the
collector's environment and this process; it is in no file and no container configuration.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys

# Fixed paths and ports inside the telemetry container.
COLLECTOR = "/usr/local/bin/otelcol"
RESEARCH_KEY = Path("/run/secrets/research-key")
DISPATCHER = "research-dispatcher:8085"
NOBODY = 65534
RECEIVER_PORT = 4318
HEALTH_PORT = 13133
METRICS_PORT = 8888
SCRAPE_SECONDS = 15


# Build an OTLP/HTTP exporter with a bounded queue and retry time.
def exporter(endpoint: str, retry_seconds: int):
    """An OTLP/HTTP exporter with a bounded queue and retries that give up after retry_seconds."""
    return {
        "endpoint": endpoint,
        "timeout": "10s",
        "sending_queue": {"enabled": True, "queue_size": 1000},
        # The collector requires the longest pause between attempts to fit into the whole retry time.
        "retry_on_failure": {"enabled": True, "initial_interval": f"{min(2, retry_seconds)}s",
                             "max_interval": f"{min(15, retry_seconds)}s", "max_elapsed_time": f"{retry_seconds}s"},
    }


# Build the collector config: traces and metrics to OpenLIT.
def configuration(environ: dict[str, str], *, runners: bool) -> dict:
    """The collector configuration as JSON, which the collector reads as YAML; runners adds the runner metrics."""
    retry = int(environ.get("LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS", "120"))
    openlit = environ.get("LOAF_INSIGHT_TELEMETRY_OPENLIT", "").rstrip("/")
    if not openlit:
        raise SystemExit("insight-telemetry: enable [insight.openlit]")

    # Shared processors keep batching and memory limits identical per signal.
    exporters = {"otlp_http/openlit": exporter(openlit, retry)}
    processors = ["memory_limiter", "batch"]
    receivers = {"otlp": {"protocols": {"http": {"endpoint": f"0.0.0.0:{RECEIVER_PORT}"}}}}
    pipelines = {"traces": {"receivers": ["otlp"], "processors": processors, "exporters": ["otlp_http/openlit"]}}

    # With research on, OpenLIT also receives scraped llama.cpp metrics from the dispatcher.
    if runners:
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


# Load the research key while root, then run the collector unprivileged.
def main() -> int:
    # The research key is mounted only with research on.
    research_key = RESEARCH_KEY.read_bytes().strip() if RESEARCH_KEY.is_file() else b""
    config = configuration(os.environ, runners=bool(research_key))
    environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LOAF_COLLECTOR_CONFIG": json.dumps(config)}

    if research_key:
        environment["RESEARCH_KEY"] = research_key.decode()

    if os.getuid() == 0:
        # The key is read; the collector runs without privileges or capabilities.
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)

    # Pass the collector config through the environment, so no secret file is written.
    collector = subprocess.Popen([COLLECTOR, "--config", "env:LOAF_COLLECTOR_CONFIG"], env=environment)

    # Forward SIGTERM to the collector and return its exit code.
    signal.signal(signal.SIGTERM, lambda *_: collector.terminate())

    return collector.wait()


# Run as the container's main process.
if __name__ == "__main__":
    sys.exit(main())
