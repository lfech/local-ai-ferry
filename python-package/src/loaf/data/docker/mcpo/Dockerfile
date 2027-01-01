# The prepared tools and the proxy use the same Node runtime and Linux ABI.
FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS base

# loaf's re-lock of another MCPO version (online): docker build --target relock --build-arg MCPO_VERSION=X --output DIR.
# It resolves with hashes exactly like the shipped requirements.txt and sends only that file to DIR.
FROM base AS resolve
ARG MCPO_VERSION
COPY --from=uv /uv /usr/local/bin/uv
RUN test -n "$MCPO_VERSION" && echo "mcpo==${MCPO_VERSION}" \
    | uv pip compile - --universal --python-version 3.15 --generate-hashes --no-header --no-annotate --output-file /requirements.txt
FROM scratch AS relock
COPY --from=resolve /requirements.txt /requirements.txt

# The final image carries only the pinned binaries, matching the Node runtime Linux ABI.
FROM base
# The hash-locked requirements come from the named build context "lock": the shipped file next to this Dockerfile, or
# the lock in the settings folder for another version.
ARG MCPO_LOCK=requirements.txt
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
# Node 26 links libatomic, which the Python base lacks. Debian's package keeps its copyright file (GPL-3.0 with the GCC
# Runtime Library Exception) and stays visible to package scanners.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=lock ${MCPO_LOCK} /tmp/requirements.txt
# Install MCPO, record the pinned tool versions, and create an unprivileged service user.
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && pip install --no-cache-dir --require-hashes --requirement /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && node --version && npm --version && uv --version \
    && useradd --uid 10000 --user-group --no-create-home mcpo \
    && install -d /srv/mcpo /opt/loaf-mcpo

COPY runtime.py /opt/loaf-mcpo/runtime.py

# HOME stays writable under /tmp because the service runs unprivileged.
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 10000:10000

ENTRYPOINT ["python3", "/opt/loaf-mcpo/runtime.py"]
CMD ["serve"]
