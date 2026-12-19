"""loaf insight telemetry: the OpenTelemetry Collector of [insight.telemetry].

The collector receives OTLP traces from Open WebUI's chat-trace function and forwards them to the loaf-managed
OpenLIT through a bounded queue with bounded retries, so an OpenLIT that is down does not hold up the sender. The
collector counts what it sent and dropped on its metrics port.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys

# Fixed paths and ports inside the telemetry container.
COLLECTOR = "/usr/local/bin/otelcol"
RECEIVER_PORT = 4318
HEALTH_PORT = 13133
METRICS_PORT = 8888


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


# Build the collector config: traces to OpenLIT (INS-1).
def configuration(environ: dict[str, str]) -> dict:
    """The collector configuration as JSON, which the collector reads as YAML."""
    retry = int(environ.get("LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS", "120"))
    openlit = environ.get("LOAF_INSIGHT_TELEMETRY_OPENLIT", "").rstrip("/")
    if not openlit:
        raise SystemExit("insight-telemetry: enable [insight.openlit]")

    receivers = {"otlp": {"protocols": {"http": {"endpoint": f"0.0.0.0:{RECEIVER_PORT}"}}}}
    pipelines = {"traces": {"receivers": ["otlp"], "processors": ["memory_limiter", "batch"],
                            "exporters": ["otlp_http/openlit"]}}

    return {
        "extensions": {"health_check": {"endpoint": f"0.0.0.0:{HEALTH_PORT}"}},
        "receivers": receivers,
        "processors": {"memory_limiter": {"check_interval": "1s", "limit_mib": 160}, "batch": {}},
        "exporters": {"otlp_http/openlit": exporter(openlit, retry)},
        "service": {
            "extensions": ["health_check"],
            "telemetry": {"metrics": {"level": "normal", "readers": [{"pull": {"exporter": {"prometheus": {
                "host": "0.0.0.0", "port": METRICS_PORT}}}}]}},
            "pipelines": pipelines,
        },
    }


# Run the collector with its configuration in the environment; Compose runs this container as nobody.
def main() -> int:
    config = configuration(os.environ)
    environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LOAF_COLLECTOR_CONFIG": json.dumps(config)}

    # Pass the collector config through the environment, so no file is written.
    collector = subprocess.Popen([COLLECTOR, "--config", "env:LOAF_COLLECTOR_CONFIG"], env=environment)

    # Forward SIGTERM to the collector and return its exit code.
    signal.signal(signal.SIGTERM, lambda *_: collector.terminate())

    return collector.wait()


# Run as the container's main process.
if __name__ == "__main__":
    sys.exit(main())
