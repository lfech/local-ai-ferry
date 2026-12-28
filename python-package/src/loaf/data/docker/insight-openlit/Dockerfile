# OpenLIT's ClickHouse for [openlit]: the server with OpenLIT's settings and its table setup, both from
# OpenLIT (Apache-2.0) at commit 634e1c16453fa9bfceb8694d63c05be6cb2b8953, which is OpenLIT 2.3.0.
ARG OPENLIT_CLICKHOUSE_IMAGE=clickhouse/clickhouse-server:26.3.62.3@sha256:de3e47c64078aa196dae2349e048fc98ba81947f651f5c20e06e46baea8ae40a
FROM ${OPENLIT_CLICKHOUSE_IMAGE}

# OpenLIT's server settings and its idempotent OTEL and controller schema setup.
COPY clickhouse-config.xml /etc/clickhouse-server/config.d/openlit.xml
# Without the minute-long system.metric_log collection, the server stops within seconds.
COPY system-logs.xml /etc/clickhouse-server/config.d/system-logs.xml
COPY --chmod=0755 clickhouse-init.sh /docker-entrypoint-initdb.d/openlit-init.sh

# Keep the upstream license alongside the derived image.
COPY LICENSE-APACHE-2.0.txt /usr/share/doc/loaf-openlit/LICENSE-APACHE-2.0.txt
