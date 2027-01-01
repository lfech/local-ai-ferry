# Dockerfile - loaf/luntu: Luntu, loaf's research UI (docs/proposals/done/llm-research/README.md). One image for five
# services: the web app (`python3 -m luntu.app`), its runner (`python3 -m luntu.runner`), the Docker socket proxies
# (`python3 -m loaf.dockerproxy`), the command guard (`python3 -m loaf.guard`) and the sign-in gate
# (`python3 /opt/luntu/gate.py`). Nothing is downloaded at run time; npm and pip fetch only while building.

# The frontend: a static SvelteKit build (Apache-2.0, MIT and ISC packages pinned by web/package-lock.json).
FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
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
