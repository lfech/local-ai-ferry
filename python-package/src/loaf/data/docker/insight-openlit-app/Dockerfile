# Dockerfile - OpenLIT 2.2.0, unchanged, behind loaf's gate.
# OpenLIT runs with its own code and entrypoint, and settings let it listen only on the container's loopback. The gate
# exposes OpenLIT's native sign-in and restricts raw telemetry to its instance administrator.
ARG OPENLIT_IMAGE=ghcr.io/openlit/openlit:2.2.0@sha256:ccbd488310746cd6174659435917212856f16aacc0e520e4d78235baec3b7d4e
FROM ${OPENLIT_IMAGE}

# loaf checks this before it starts the image: start.sh reads the secrets from files.
LABEL loaf.secrets="files"
COPY gate.js start.sh /opt/loaf/
RUN sed -i 's/\r$//' /opt/loaf/start.sh && chmod 0755 /opt/loaf/start.sh

CMD ["/opt/loaf/start.sh"]
