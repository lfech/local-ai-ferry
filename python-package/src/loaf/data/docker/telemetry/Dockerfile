# The telemetry collector of [insight.telemetry]: the OpenTelemetry Collector's core distribution (Apache-2.0),
# pinned by digest (compose passes [images] telemetry_image), started by collector.py, which needs only Python's standard library.
# The base matches MCPO's, so a backup's images share its layers.
ARG TELEMETRY_IMAGE=otel/opentelemetry-collector:0.166.0@sha256:5dfb40297a8da893e4e9b6b98d3ddbdd9082f73611170d6381e355e08b235334
FROM ${TELEMETRY_IMAGE} AS collector
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Reuse the collector binary and copy the wrapper.
COPY --from=collector /otelcol /usr/local/bin/otelcol
COPY collector.py /opt/loaf-telemetry/collector.py

# Run without bytecode and with a writable HOME under /tmp. Compose runs the container as nobody.
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
ENTRYPOINT ["python3", "/opt/loaf-telemetry/collector.py"]
