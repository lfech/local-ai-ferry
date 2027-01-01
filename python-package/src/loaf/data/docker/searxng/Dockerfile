# SearXNG is pinned; the image carries loaf's JSON-enabled settings.
ARG SEARXNG_IMAGE=searxng/searxng:2027.1.1-d2cb973ba@sha256:2ed146987413cda5e82eda3406d5d4e037a5adb2b7b8ab6d43a116761412c3b1

# Python 3.14.8 of the pinned image has the critical CVE-2026-115557. The stage puts Python 3.14.11 (PSF-2.0), a build of
# python-build-standalone, under /patch, and nothing when the image has a fixed Python or another release line.
FROM ${SEARXNG_IMAGE} AS python-patch
ARG PYTHON_URL=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.14.11%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
ARG PYTHON_SHA256=af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19
COPY patch_python.py /patch_python.py
RUN mkdir /patch && python3 -I /patch_python.py "${PYTHON_URL}" "${PYTHON_SHA256}" /patch

FROM ${SEARXNG_IMAGE}

RUN --mount=type=bind,from=python-patch,source=/patch,target=/patch \
    if [ -d /patch/usr ]; then rm -rf /usr/lib/python3.14 /usr/lib/libpython3* && cp -a /patch/usr/. /usr/; fi \
    && /usr/local/searxng/.venv/bin/python -c 'import ctypes, sqlite3, ssl, sys, granian, lxml.etree, searx; print(sys.version)'

# Ship the loaf settings that enable the JSON search API.
COPY --chmod=0644 settings.yml /etc/searxng/settings.yml
