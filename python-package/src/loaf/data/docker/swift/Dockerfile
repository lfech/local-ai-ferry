# Dockerfile - loaf/swift, the offline research worker, in variants that share the worker scripts and the pinned
# llama.cpp tools (MIT): MS-SWIFT 4.6.2 (Apache-2.0) trains, evaluates and exports a research model to GGUF. The GPU
# targets also carry Liger-Kernel 0.8.7 (BSD-2-Clause) for Lotse's fused RMSNorm, RoPE and SwiGLU; its Triton kernels
# need a GPU, so the CPU target leaves it out.
# VLLM_IMAGE ([images] vllm_image) is the base of the GPU target with vLLM preinstalled; SWIFT_IMAGE ([images]
# swift_image) is the Python base of the targets that install their own packages:
#   --target loaf-swift-cuda  (the last stage) vLLM 0.36.0 (Apache-2.0), on VLLM_IMAGE, for GPUs
#   --target loaf-swift-cuda-slim  vLLM 0.36.0 and CUDA 13.0 PyTorch from wheels on SWIFT_IMAGE, for GPUs, without the vLLM image;
#                                  the default of [images] swift_mode
#   --target loaf-swift-cpu   the CPU-only PyTorch build, without vLLM and CUDA, on SWIFT_IMAGE (RES-4)
ARG VLLM_IMAGE=vllm/vllm-openai:v0.36.0@sha256:690e6f539ad5745f0637f6eb0aff180733778e80c3a15fbed66952b131456aa2
ARG SWIFT_IMAGE=python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
# The Python image of the internal helper stages, independent of the configured base.
ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
ARG LLAMA_CPP_COMMIT=f7c9e791ea1695e3c3ae5912e387d707d37284d3

# The converter, its gguf package and llama-quantize come from one pinned llama.cpp commit.
FROM alpine/git:2.56.1@sha256:6b1d697616ee661cada7b2eb3e46202087ccb6aa14cdee2b316b3cf0f2930d06 AS llama-cpp
ARG LLAMA_CPP_COMMIT
RUN git init /llama.cpp && cd /llama.cpp \
    && git fetch --depth 1 https://github.com/ggml-org/llama.cpp "${LLAMA_CPP_COMMIT}" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${LLAMA_CPP_COMMIT}" \
    && echo "${LLAMA_CPP_COMMIT}" > COMMIT

# llama-quantize for the K-quantizations as a fully static binary, so that it runs on both worker bases whatever their
# glibc. A portable CPU build with static ggml libraries and no OpenMP needs nothing from the base image.
FROM ubuntu:26.10@sha256:29ac5e68db830ab61b7d77c1ffdb78c73f0631de88a5d77bf4399868f64f38dd AS llama-quantize
RUN apt-get update && apt-get install -y --no-install-recommends cmake g++ make && rm -rf /var/lib/apt/lists/*
COPY --from=llama-cpp /llama.cpp /llama.cpp
RUN cmake -S /llama.cpp -B /build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
        -DGGML_OPENMP=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=OFF \
        -DCMAKE_EXE_LINKER_FLAGS=-static \
    && cmake --build /build --target llama-quantize -j "$(nproc)" \
    && ! ldd /build/bin/llama-quantize

# NLTK's punkt_tab sentence tokenizer data (Apache-2.0) that EvalScope's BLEU metric needs, fetched here once from the
# nltk/nltk_data repository at a pinned commit, so that no evaluation ever downloads it.
FROM ${PYTHON_IMAGE} AS nltk-data
ARG NLTK_DATA_COMMIT=550b6625bcef1f2abff2ff770a5a0d272c9c6b2a
ARG PUNKT_TAB_SHA256=e57f64187974277726a3417ca6f181ec5403676c717672eef6a748a7b20e0106
RUN python3 -c "import hashlib, sys, urllib.request, zipfile; \
url = 'https://raw.githubusercontent.com/nltk/nltk_data/${NLTK_DATA_COMMIT}/packages/tokenizers/punkt_tab.zip'; \
data = urllib.request.urlopen(url, timeout=120).read(); \
assert hashlib.sha256(data).hexdigest() == '${PUNKT_TAB_SHA256}', 'punkt_tab.zip differs from the pinned SHA-256'; \
open('/tmp/punkt_tab.zip', 'wb').write(data); \
zipfile.ZipFile('/tmp/punkt_tab.zip').extractall('/nltk_data/tokenizers')"

# Everything the two variants share, laid out as in the images: the converter, llama-quantize and the worker scripts.
FROM scratch AS worker-files
COPY --from=llama-cpp /llama.cpp/convert_hf_to_gguf.py /llama.cpp/COMMIT /opt/llama.cpp/
COPY --from=llama-cpp /llama.cpp/conversion /opt/llama.cpp/conversion
COPY --from=llama-cpp /llama.cpp/gguf-py/gguf /opt/llama.cpp/gguf-py/gguf
COPY --from=llama-quantize /build/bin/llama-quantize /opt/llama.cpp/llama-quantize
COPY --from=nltk-data /nltk_data /usr/share/nltk_data
COPY --chmod=0644 swift_common.py evaluate.py export.py promote.py measure.py schema.py register.py /opt/loaf-swift/

# CPU variant. torch comes from the PyTorch CPU index; requirements-cpu.txt pins every package with hashes
# (how it is generated is documented in its header).
FROM ${PYTHON_IMAGE} AS cpu-wheels
RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ libc6-dev && rm -rf /var/lib/apt/lists/*
COPY requirements-cpu-sdist.txt /tmp/requirements.txt
RUN pip wheel --no-cache-dir --no-deps --require-hashes --wheel-dir /wheels --requirement /tmp/requirements.txt

FROM ${SWIFT_IMAGE} AS loaf-swift-cpu
COPY requirements-cpu.txt /tmp/requirements.txt
COPY --from=cpu-wheels /wheels /tmp/wheels
RUN pip install --no-cache-dir --no-deps --require-hashes --extra-index-url https://download.pytorch.org/whl/cpu --requirement /tmp/requirements.txt \
    && pip install --no-cache-dir --no-deps --no-index /tmp/wheels/*.whl \
    && rm -r /tmp/requirements.txt /tmp/wheels \
    && python3 -c 'import swift, peft, trl, datasets, torch, aiohttp, evalscope.run'
COPY --from=worker-files / /
# Bake the argument schema once at build time so Luntu's advanced drawer does not import MS-SWIFT at runtime.
RUN HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python3 -I /opt/loaf-swift/schema.py > /opt/loaf-swift/schema.tmp && mv /opt/loaf-swift/schema.tmp /opt/loaf-swift/schema.json && chmod 0644 /opt/loaf-swift/schema.json
# Without arguments it prints its usage, which proves that it runs in this image.
RUN python3 -c "import subprocess; r = subprocess.run(['/opt/llama.cpp/llama-quantize'], capture_output=True, text=True); \
assert 'usage' in (r.stdout + r.stderr).lower(), r" \
    && NLTK_DATA=/usr/share/nltk_data python3 -c "import nltk; nltk.data.find('tokenizers/punkt_tab')"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 USE_HUB_KERNELS=0 \
    WANDB_DISABLED=true WANDB_MODE=disabled HOME=/tmp PYTHONPATH=/opt/llama.cpp/gguf-py NLTK_DATA=/usr/share/nltk_data \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOAF_SWIFT_VARIANT=cpu
# A fresh named volume mounted at /runs inherits this owner, so the worker user can write to it.
RUN mkdir /runs && chown 1000:1000 /runs
WORKDIR /opt/loaf-swift
USER 1000:1000

# Slim GPU variant: PyPI wheels of torch with its CUDA 13.0 runtime wheels, vLLM 0.36.0 and FlashInfer (without its
# cubin and JIT-cache packages) on the slim Python base, without the vLLM image and a CUDA toolkit;
# requirements-cuda-slim.txt pins every package with hashes (how it is generated is documented in its header).
FROM ${SWIFT_IMAGE} AS loaf-swift-cuda-slim
# Triton compiles its small launcher stubs with gcc at first use (Python.h is part of the Python image).
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
COPY requirements-cuda-slim.txt /tmp/requirements.txt
COPY --from=cpu-wheels /wheels /tmp/wheels
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: --requirement /tmp/requirements.txt \
    && pip install --no-cache-dir --no-deps --no-index /tmp/wheels/*.whl \
    && rm -r /tmp/requirements.txt /tmp/wheels \
    && python3 -c 'import swift, peft, trl, datasets, torch, aiohttp, evalscope.run, vllm, vllm_gguf_plugin'
# Liger-Kernel for Lotse's fused kernels, in a layer of its own so that the pinned set above stays cached.
COPY requirements-liger.txt /tmp/requirements-liger.txt
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: --requirement /tmp/requirements-liger.txt \
    && rm /tmp/requirements-liger.txt \
    && python3 -c 'import liger_kernel'
COPY --from=worker-files / /
# Bake the argument schema once at build time so Luntu's advanced drawer does not import MS-SWIFT at runtime.
RUN HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python3 -I /opt/loaf-swift/schema.py > /opt/loaf-swift/schema.tmp && mv /opt/loaf-swift/schema.tmp /opt/loaf-swift/schema.json && chmod 0644 /opt/loaf-swift/schema.json
RUN python3 -c "import subprocess; r = subprocess.run(['/opt/llama.cpp/llama-quantize'], capture_output=True, text=True); \
assert 'usage' in (r.stdout + r.stderr).lower(), r" \
    && NLTK_DATA=/usr/share/nltk_data python3 -c "import nltk; nltk.data.find('tokenizers/punkt_tab')"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 USE_HUB_KERNELS=0 \
    VLLM_NO_USAGE_STATS=1 WANDB_DISABLED=true WANDB_MODE=disabled HOME=/tmp PYTHONPATH=/opt/llama.cpp/gguf-py NLTK_DATA=/usr/share/nltk_data \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOAF_SWIFT_VARIANT=cuda
# A fresh named volume mounted at /runs inherits this owner, so the worker user can write to it.
RUN mkdir /runs && chown 1000:1000 /runs
WORKDIR /opt/loaf-swift
USER 1000:1000

# GPU variant, the default target: the upstream vLLM image keeps its own torch, vLLM and transformers.
FROM ${VLLM_IMAGE} AS loaf-swift-cuda
# The base image's entrypoint serves the API; the workers are separate commands.
ENTRYPOINT []
# MS-SWIFT and its dependencies, all pinned with hashes; torch, vLLM and transformers stay those of the base image.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --no-deps --require-hashes --requirement /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && python3 -c 'import swift, peft, trl, datasets, aiohttp, evalscope.run, vllm_gguf_plugin'
# Liger-Kernel for Lotse's fused kernels, in a layer of its own so that the pinned set above stays cached.
COPY requirements-liger.txt /tmp/requirements-liger.txt
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: --requirement /tmp/requirements-liger.txt \
    && rm /tmp/requirements-liger.txt \
    && python3 -c 'import liger_kernel'
COPY --from=worker-files / /
# Bake the argument schema once at build time so Luntu's advanced drawer does not import MS-SWIFT at runtime.
RUN HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python3 -I /opt/loaf-swift/schema.py > /opt/loaf-swift/schema.tmp && mv /opt/loaf-swift/schema.tmp /opt/loaf-swift/schema.json && chmod 0644 /opt/loaf-swift/schema.json
RUN python3 -c "import subprocess; r = subprocess.run(['/opt/llama.cpp/llama-quantize'], capture_output=True, text=True); \
assert 'usage' in (r.stdout + r.stderr).lower(), r" \
    && NLTK_DATA=/usr/share/nltk_data python3 -c "import nltk; nltk.data.find('tokenizers/punkt_tab')"
# Offline and untracked: everything is read from the mounts, and the caches live in a writable temporary home.
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 USE_HUB_KERNELS=0 \
    VLLM_NO_USAGE_STATS=1 WANDB_DISABLED=true WANDB_MODE=disabled HOME=/tmp PYTHONPATH=/opt/llama.cpp/gguf-py NLTK_DATA=/usr/share/nltk_data \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOAF_SWIFT_VARIANT=cuda
# A fresh named volume mounted at /runs inherits this owner, so the worker user can write to it.
RUN mkdir /runs && chown 1000:1000 /runs
WORKDIR /opt/loaf-swift
USER 1000:1000
