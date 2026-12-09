# The prepared tools and the proxy use the same Node runtime and Linux ABI.
FROM node:24.16.0-trixie-slim@sha256:45fbb3ca3b6c7e6646cd2889d0ac7bf314bb180036da792221fc2f48fe4d43fb AS node
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

# The final image carries only the pinned binaries, matching the Node runtime Linux ABI.
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY --from=uv /uv /usr/local/bin/uv
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm

COPY requirements.txt /tmp/requirements.txt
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
