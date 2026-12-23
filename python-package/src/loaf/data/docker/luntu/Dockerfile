# Dockerfile - loaf/luntu: Luntu, loaf's research UI (docs/proposals/done/llm-research/README.md). One image for five
# services: the web app (`python3 -m luntu.app`), its runner (`python3 -m luntu.runner`), the runner's Docker socket
# proxy (`python3 -m loaf.dockerproxy`), the command guard (`python3 -m loaf.guard`) and the sign-in gate
# (`python3 /opt/luntu/gate.py`). Nothing is downloaded at run time; npm and pip fetch only while building.

# The frontend: a static SvelteKit build (Apache-2.0, MIT and ISC packages pinned by web/package-lock.json).
FROM node:24.16.0-trixie-slim@sha256:45fbb3ca3b6c7e6646cd2889d0ac7bf314bb180036da792221fc2f48fe4d43fb AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY requirements.txt /tmp/requirements.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends docker-cli docker-compose docker-buildx git \
    && rm -rf /var/lib/apt/lists/* \
    && docker --version \
    && docker compose version \
    && docker buildx version \
    && pip install --no-cache-dir --require-hashes --requirement /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && python3 -c 'import aiohttp, nacl.public' \
    && useradd --uid 1000 --user-group --no-create-home --home-dir /nonexistent luntu \
    && install -d /opt/luntu \
    && install -d -o 1000 -g 1000 -m 0700 /gate
WORKDIR /opt/luntu
COPY luntu /opt/luntu/luntu
COPY gate.py /opt/luntu/gate.py
COPY --from=web /web/build /opt/luntu/web
# loaf itself, from the `loaf` build context: the command guard and host helpers run `python3 -m loaf.*`.
COPY --from=loaf / /opt/loaf/loaf/
# Everything is read-only for the service users; state lives on mounted volumes.
RUN chmod -R a+rX,go-w /opt/luntu /opt/loaf
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp PYTHONPATH=/opt/loaf
USER 1000:1000
CMD ["python3", "-m", "luntu.app"]
