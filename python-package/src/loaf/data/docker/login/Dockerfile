# Dockerfile - Rauthy 0.38.0 (Apache-2.0), the login service, with a static BusyBox for its health check.
# Rauthy's image has no shell or HTTP client; BusyBox (GPL-2.0) runs only the Compose health check.
FROM busybox:1.37.0-musl@sha256:f6a95d611e0a8780fabdb2aec43e31275b2720dfefa3e41b16835bfc42454478 AS busybox

# The upstream Rauthy image is the login service; only the static BusyBox tool is added to it.
FROM ghcr.io/sebadob/rauthy:0.38.0@sha256:decf4815b13a253221000ad640e80ed2ccdecae6168e1a4a33666f37d0b9f2e5

# BusyBox is static, so it runs without Rauthy's shell or shared libraries for the health check.
COPY --from=busybox /bin/busybox /loaf/busybox
