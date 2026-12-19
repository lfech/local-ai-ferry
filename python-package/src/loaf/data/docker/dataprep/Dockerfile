# Dockerfile - loaf/dataprep, the optional data-preparation worker of Luntu (RUI-15): Docling 2.159.1 (MIT) with its
# models and LibreOffice (MPL-2.0) convert documents, gitleaks 8.30.1 (MIT) scans for secrets, Data-Juicer 1.6.4
# (Apache-2.0) cleans the corpus; the glue scripts route the files and write the dataset. One image; the CUDA wheels of
# PyTorch run Docling on a GPU that the runner assigns and on the CPU otherwise. Nothing is downloaded at run time:
# the models, rules and recipe are baked in while building, and the worker has no network.
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# gitleaks as a static binary and its default rules, both verified against pinned SHA-256 values.
FROM ${PYTHON_IMAGE} AS gitleaks
ARG GITLEAKS_VERSION=8.30.1
ARG GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
RUN python3 -c "import hashlib, io, tarfile, urllib.request; \
data = urllib.request.urlopen('https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz', timeout=120).read(); \
assert hashlib.sha256(data).hexdigest() == '${GITLEAKS_SHA256}', 'gitleaks differs from the pinned SHA-256'; \
tarfile.open(fileobj=io.BytesIO(data)).extract('gitleaks', '/out')" \
    && chmod 0755 /out/gitleaks
COPY gitleaks.toml /out/gitleaks.toml
RUN echo "e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf  /out/gitleaks.toml" | sha256sum -c -

# The two Data-Juicer dependencies that PyPI publishes only as source, built to wheels with pinned hashes.
FROM ${PYTHON_IMAGE} AS sdist-wheels
COPY requirements-datajuicer-sdist.txt /tmp/requirements.txt
RUN pip wheel --no-cache-dir --no-deps --require-hashes --wheel-dir /wheels --requirement /tmp/requirements.txt

FROM ${PYTHON_IMAGE}
# LibreOffice converts the legacy Office formats and needs a passwd entry of the worker user to find its profile folder;
# git lets gitleaks read a repository's history.
RUN apt-get update && apt-get install -y --no-install-recommends git libreoffice-core libreoffice-writer \
        libreoffice-calc libreoffice-impress fonts-dejavu-core fonts-liberation libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --user-group --no-create-home --home-dir /tmp dataprep
# The two environments never share packages: Data-Juicer's dill and multiprocess pins conflict with the MS-SWIFT worker
# and would with Docling's. Every package is pinned with hashes (how they are generated is in the requirements files).
COPY requirements-docling.txt /tmp/requirements-docling.txt
COPY requirements-datajuicer.txt /tmp/requirements-datajuicer.txt
COPY --from=sdist-wheels /wheels /tmp/wheels
RUN python3 -m venv /opt/docling && python3 -m venv /opt/datajuicer \
    && /opt/docling/bin/pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: -r /tmp/requirements-docling.txt \
    && /opt/datajuicer/bin/pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: -r /tmp/requirements-datajuicer.txt \
    && /opt/datajuicer/bin/pip install --no-cache-dir --no-deps --no-index /tmp/wheels/*.whl \
    && rm -r /tmp/requirements-*.txt /tmp/wheels
# The models of Docling's PDF pipeline, picture classifier and OCR at the revisions that this Docling release pins.
ENV DOCLING_ARTIFACTS_PATH=/opt/docling-models
RUN /opt/docling/bin/docling-tools models download -o /opt/docling-models layout tableformer code_formula picture_classifier rapidocr \
    && du -sh /opt/docling-models
COPY --from=gitleaks /out/gitleaks /usr/local/bin/gitleaks
COPY --from=gitleaks /out/gitleaks.toml /opt/loaf-dataprep/gitleaks.toml
COPY --chmod=0644 route.py corpus.py prepare.py convert_docling.py clean_datajuicer.py recipe.yaml /opt/loaf-dataprep/
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NLTK_DATA=/opt/loaf-dataprep/nltk_data \
    LOAF_DATAPREP_DOCLING=2.159.1 LOAF_DATAPREP_DATAJUICER=1.6.4 LOAF_DATAPREP_GITLEAKS_VERSION=8.30.1
# The recipe's operators must load without installing anything (Data-Juicer installs a missing package on first use).
RUN cd /tmp && /opt/datajuicer/bin/python -c "import yaml; from data_juicer.ops import load_ops; \
load_ops(yaml.safe_load(open('/opt/loaf-dataprep/recipe.yaml'))['process'])" \
    && /opt/docling/bin/python -c "import docling, torch" && gitleaks version && soffice --version \
    && find /tmp -mindepth 1 -delete
WORKDIR /opt/loaf-dataprep
USER 1000:1000
ENTRYPOINT ["python3", "/opt/loaf-dataprep/prepare.py"]
