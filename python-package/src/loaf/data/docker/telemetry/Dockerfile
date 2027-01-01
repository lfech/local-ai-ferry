# The telemetry collector of [openlit]: the OpenTelemetry Collector's core distribution (Apache-2.0),
# pinned by digest (compose passes [images] telemetry_image), started by collector.py, which needs only Python's standard library.
# The base matches MCPO's, so a backup's images share its layers.
ARG TELEMETRY_IMAGE=otel/opentelemetry-collector:0.167.0@sha256:5aa3a4501ec3748a48ec7bc1558ce8803d8250f3f859cd8fbc789f3f771dac83
FROM ${TELEMETRY_IMAGE} AS collector
FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a

# Reuse the collector binary and copy the wrapper.
COPY --from=collector /otelcol /usr/local/bin/otelcol
COPY collector.py /opt/loaf-telemetry/collector.py

# Run without bytecode and with a writable HOME under /tmp. Compose runs the container as nobody.
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
ENTRYPOINT ["python3", "/opt/loaf-telemetry/collector.py"]
