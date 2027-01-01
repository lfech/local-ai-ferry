# Dockerfile - loaf/dataprep, the optional data-preparation worker of Luntu (RUI-15): Docling (MIT) with its models and
# LibreOffice (MPL-2.0) convert documents, gitleaks (MIT) scans for secrets, Data-Juicer (Apache-2.0) cleans the corpus;
# the glue scripts route the files and write the dataset. One image; the CUDA wheels of PyTorch run Docling on a GPU that
# the runner assigns and on the CPU otherwise. Nothing is downloaded at run time: the models, rules and recipe are baked
# in while building, and the worker has no network.
# The releases are [images] docling_version, datajuicer_version and gitleaks_version. The shipped ones build from the hash
# locks next to this file; loaf's re-lock stages (docker build --target relock-docling | relock-datajuicer |
# relock-gitleaks --output DIR, needing the internet) make the locks of other releases, which loaf keeps in the settings
# folder and hands in as the build contexts docling_lock and datajuicer_lock.
ARG PYTHON_IMAGE=python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
ARG DOCLING_VERSION=2.159.1
ARG DATAJUICER_VERSION=1.6.5
ARG GITLEAKS_VERSION=8.30.1
ARG GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
ARG DOCLING_LOCK=requirements-docling.txt
ARG DATAJUICER_LOCK=requirements-datajuicer.txt

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# Re-lock stages: resolve one release with hashes and send only the lock file to the output folder.
FROM ${PYTHON_IMAGE} AS resolve-docling
ARG DOCLING_VERSION
COPY --from=uv /uv /usr/local/bin/uv
COPY docling.in /tmp/docling.in
RUN test -n "$DOCLING_VERSION" && (echo "docling==${DOCLING_VERSION}"; grep -v '^docling==' /tmp/docling.in) \
    | uv pip compile - --python-version 3.13 --python-platform x86_64-manylinux_2_35 --generate-hashes --no-header --no-annotate --output-file /lock.txt
FROM scratch AS relock-docling
COPY --from=resolve-docling /lock.txt /lock.txt

FROM ${PYTHON_IMAGE} AS resolve-datajuicer
ARG DATAJUICER_VERSION
COPY --from=uv /uv /usr/local/bin/uv
COPY datajuicer.in /tmp/datajuicer.in
RUN test -n "$DATAJUICER_VERSION" && (echo "py-data-juicer==${DATAJUICER_VERSION}"; grep -v '^py-data-juicer==' /tmp/datajuicer.in) \
    | uv pip compile - --python-version 3.13 --python-platform x86_64-manylinux_2_35 --generate-hashes --no-header --no-annotate --output-file /lock.txt
FROM scratch AS relock-datajuicer
COPY --from=resolve-datajuicer /lock.txt /lock.txt

# The SHA-256 of a gitleaks release comes from the checksums file that the release publishes.
FROM ${PYTHON_IMAGE} AS resolve-gitleaks
ARG GITLEAKS_VERSION
RUN test -n "$GITLEAKS_VERSION" && mkdir /out && python3 -c "import re, urllib.request; v = '${GITLEAKS_VERSION}'; \
text = urllib.request.urlopen(f'https://github.com/gitleaks/gitleaks/releases/download/v{v}/gitleaks_{v}_checksums.txt', timeout=120).read().decode(); \
found = re.search(rf'^([0-9a-f]{{64}})  gitleaks_{re.escape(v)}_linux_x64\.tar\.gz\$', text, re.M); \
assert found, 'no linux_x64 checksum for this release'; \
open('/out/lock.txt', 'w').write(f'gitleaks {v} sha256:{found[1]}\n')"
FROM scratch AS relock-gitleaks
COPY --from=resolve-gitleaks /out/lock.txt /lock.txt

# gitleaks as a static binary and its default rules, both verified against pinned SHA-256 values.
FROM ${PYTHON_IMAGE} AS gitleaks
ARG GITLEAKS_VERSION
ARG GITLEAKS_SHA256
RUN python3 -c "import hashlib, io, tarfile, urllib.request; \
data = urllib.request.urlopen('https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz', timeout=120).read(); \
assert hashlib.sha256(data).hexdigest() == '${GITLEAKS_SHA256}', 'gitleaks differs from the pinned SHA-256'; \
tarfile.open(fileobj=io.BytesIO(data)).extract('gitleaks', '/out')" \
    && chmod 0755 /out/gitleaks
COPY gitleaks.toml /out/gitleaks.toml
RUN echo "e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf  /out/gitleaks.toml" | sha256sum -c -

# Wheels of every Data-Juicer package by their hashes; two of them (emoji, wget) PyPI publishes only as source.
FROM ${PYTHON_IMAGE} AS datajuicer-wheels
ARG DATAJUICER_VERSION
ARG DATAJUICER_LOCK
COPY --from=datajuicer_lock ${DATAJUICER_LOCK} /tmp/requirements.txt
RUN grep -q "^py-data-juicer==${DATAJUICER_VERSION} " /tmp/requirements.txt \
    && pip wheel --no-cache-dir --no-deps --require-hashes --wheel-dir /wheels --requirement /tmp/requirements.txt

FROM ${PYTHON_IMAGE}
# LibreOffice converts the legacy Office formats and needs a passwd entry of the worker user to find its profile folder;
# git lets gitleaks read a repository's history.
RUN apt-get update && apt-get install -y --no-install-recommends git libreoffice-core libreoffice-writer \
        libreoffice-calc libreoffice-impress fonts-dejavu-core fonts-liberation libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --user-group --no-create-home --home-dir /tmp dataprep
# The two environments never share packages: Data-Juicer's dill and multiprocess pins conflict with the MS-SWIFT worker
# and would with Docling's. Every package is pinned with hashes (how they are generated is in the requirements files).
# The Data-Juicer wheels are mounted, not copied, so that they leave no layer in the image.
ARG DOCLING_VERSION
ARG DATAJUICER_VERSION
ARG GITLEAKS_VERSION
ARG DOCLING_LOCK
COPY --from=docling_lock ${DOCLING_LOCK} /tmp/requirements-docling.txt
RUN --mount=type=bind,from=datajuicer-wheels,source=/wheels,target=/tmp/wheels \
    grep -q "^docling==${DOCLING_VERSION} " /tmp/requirements-docling.txt \
    && python3 -m venv /opt/docling && python3 -m venv /opt/datajuicer \
    && /opt/docling/bin/pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: -r /tmp/requirements-docling.txt \
    && /opt/datajuicer/bin/pip install --no-cache-dir --no-deps --no-index /tmp/wheels/*.whl \
    && rm /tmp/requirements-docling.txt
# The models of Docling's PDF pipeline, picture classifier and OCR at the revisions that this Docling release pins.
ENV DOCLING_ARTIFACTS_PATH=/opt/docling-models
RUN /opt/docling/bin/docling-tools models download -o /opt/docling-models layout tableformer code_formula picture_classifier rapidocr \
    && du -sh /opt/docling-models
COPY --from=gitleaks /out/gitleaks /usr/local/bin/gitleaks
COPY --from=gitleaks /out/gitleaks.toml /opt/loaf-dataprep/gitleaks.toml
COPY --chmod=0644 route.py corpus.py prepare.py convert_docling.py clean_datajuicer.py recipe.yaml /opt/loaf-dataprep/
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NLTK_DATA=/opt/loaf-dataprep/nltk_data \
    LOAF_DATAPREP_DOCLING=${DOCLING_VERSION} LOAF_DATAPREP_DATAJUICER=${DATAJUICER_VERSION} LOAF_DATAPREP_GITLEAKS_VERSION=${GITLEAKS_VERSION}
# The recipe's operators must load without installing anything (Data-Juicer installs a missing package on first use).
RUN cd /tmp && /opt/datajuicer/bin/python -c "import yaml; from data_juicer.ops import load_ops; \
load_ops(yaml.safe_load(open('/opt/loaf-dataprep/recipe.yaml'))['process'])" \
    && /opt/docling/bin/python -c "import docling, torch" && gitleaks version && soffice --version \
    && find /tmp -mindepth 1 -delete
WORKDIR /opt/loaf-dataprep
USER 1000:1000
ENTRYPOINT ["python3", "/opt/loaf-dataprep/prepare.py"]
