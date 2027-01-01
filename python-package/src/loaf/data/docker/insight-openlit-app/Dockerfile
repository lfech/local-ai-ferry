# Dockerfile - OpenLIT 2.3.0 behind loaf's gate, with fixed versions of what has critical vulnerabilities in its image.
# OpenLIT runs with its own code and entrypoint, and settings let it listen only on the container's loopback. The gate
# exposes OpenLIT's native sign-in and restricts raw telemetry to its instance administrator.
ARG OPENLIT_IMAGE=ghcr.io/openlit/openlit:2.3.0@sha256:c12a8ec017f6edb6f977471f8455f8a0408b77fa1a532cbf140dfacf8e1d6cc9

# OpenLIT's OTLP receiver from its own source at the commit of the release, with a newer brotli and x/net.
FROM alpine/git:2.56.1@sha256:6b1d697616ee661cada7b2eb3e46202087ccb6aa14cdee2b316b3cf0f2930d06 AS openlit-source
ARG OPENLIT_COMMIT=572d2371d9dbe4e22c9d46eaec03cfb027915c8b
RUN git init /openlit && cd /openlit \
    && git sparse-checkout set --no-cone /src/otlp-receiver/ \
    && git fetch --depth 1 --filter=blob:none https://github.com/openlit/openlit "${OPENLIT_COMMIT}" \
    && git -c remote.origin.url=https://github.com/openlit/openlit checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${OPENLIT_COMMIT}"

FROM golang:1.27.5-alpine3.25@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS otlp-receiver
COPY --from=openlit-source /openlit/src/otlp-receiver /otlp-receiver
WORKDIR /otlp-receiver
# Go checks every module against go.sum and the public checksum database.
RUN go get github.com/andybalholm/brotli@v1.2.7 golang.org/x/net@v0.60.0 \
    && CGO_ENABLED=0 go build -trimpath -o /otlp-receiver/otlp-receiver ./cmd/otlp-receiver

FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node

FROM ${OPENLIT_IMAGE}

# Another release in [images] openlit_image keeps its own Node.js and receiver: these belong to 2.3.0. npm, corepack and
# yarn go in both cases, because nothing uses them after the build. Node 26 links libatomic, which the image lacks.
RUN --mount=type=bind,from=node,source=/usr/local/bin/node,target=/patch/node \
    --mount=type=bind,from=otlp-receiver,source=/otlp-receiver/otlp-receiver,target=/patch/otlp-receiver \
    if [ "$(node -p 'require("/app/client/package.json").version')" = 2.3.0 ]; then \
        install -m 0755 /patch/node /usr/local/bin/node \
        && install -m 0755 /patch/otlp-receiver /app/otlp-receiver/otlp-receiver; \
    fi \
    && rm -rf /usr/local/lib/node_modules /opt/yarn-* /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
        /usr/local/bin/yarn /usr/local/bin/yarnpkg \
    && apt-get update \
    && apt-get install -y --only-upgrade --no-install-recommends libgnutls30 perl-base \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && node --version

# loaf checks this before it starts the image: start.sh reads the secrets from files.
LABEL loaf.secrets="files"
COPY gate.js start.sh /opt/loaf/
RUN sed -i 's/\r$//' /opt/loaf/start.sh && chmod 0755 /opt/loaf/start.sh

CMD ["/opt/loaf/start.sh"]
