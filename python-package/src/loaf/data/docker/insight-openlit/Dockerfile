# OpenLIT's ClickHouse for [insight.openlit]: the server with OpenLIT's settings and its table setup, both from
# OpenLIT (Apache-2.0) at commit 5edb5450efa6be8cd4270cac3efa00985bf82302, which matches OpenLIT 2.2.0.
ARG OPENLIT_CLICKHOUSE_IMAGE=clickhouse/clickhouse-server:26.3.62.3@sha256:de3e47c64078aa196dae2349e048fc98ba81947f651f5c20e06e46baea8ae40a
FROM ${OPENLIT_CLICKHOUSE_IMAGE}

# OpenLIT's server settings and its idempotent OTEL and controller schema setup.
COPY clickhouse-config.xml /etc/clickhouse-server/config.d/openlit.xml
# Without the minute-long system.metric_log collection, the server stops within seconds.
COPY system-logs.xml /etc/clickhouse-server/config.d/system-logs.xml
COPY --chmod=0755 clickhouse-init.sh /docker-entrypoint-initdb.d/openlit-init.sh

# Keep the upstream license alongside the derived image.
COPY LICENSE-APACHE-2.0.txt /usr/share/doc/loaf-openlit/LICENSE-APACHE-2.0.txt
