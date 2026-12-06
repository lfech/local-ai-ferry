# The research controller: standard-library Python, no Docker access. Compose runs it as root without
# capabilities except DAC_OVERRIDE, which reads the project user's owner-only key, as for the terminal server.
# The base matches MCPO's, so a backup's images share its layers.
# The same image runs the telemetry collector: the OpenTelemetry Collector's core distribution (Apache-2.0),
# pinned by digest, started by collector.py.
FROM otel/opentelemetry-collector:0.166.0@sha256:5dfb40297a8da893e4e9b6b98d3ddbdd9082f73611170d6381e355e08b235334 AS collector
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Create the directories the controller writes at runtime.
RUN install -d /research/runs /research/config /opt/loaf-research

# Reuse the collector binary and copy the standard-library modules.
COPY --from=collector /otelcol /usr/local/bin/otelcol
COPY controller.py client.py collector.py gguf.py otlp.py account.py /opt/loaf-research/

# Run without bytecode and with a writable HOME under /tmp.
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /opt/loaf-research
ENTRYPOINT ["python3", "/opt/loaf-research/controller.py"]
