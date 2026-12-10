# Dockerfile - loaf/swift, the offline research worker, in two variants that share the worker scripts and the pinned
# llama.cpp tools (MIT): MS-SWIFT 4.6.2 (Apache-2.0) trains, evaluates and exports a research model to GGUF.
#   --target loaf-swift-cuda  (the default, last stage) vLLM 0.34.0 (Apache-2.0) on its pinned upstream image, for GPUs
#   --target loaf-swift-cpu   a slim Python image with the CPU-only PyTorch build, without vLLM and CUDA
ARG VLLM_IMAGE=vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG LLAMA_CPP_COMMIT=f7c9e791ea1695e3c3ae5912e387d707d37284d3

# The converter, its gguf package and llama-quantize come from one pinned llama.cpp commit.
FROM alpine/git:2.47.2@sha256:062a01ad7a0eb17cff382bc5e26086b4d710e56dfdfdf001109a49b6d9bd378c AS llama-cpp
ARG LLAMA_CPP_COMMIT
RUN git init /llama.cpp && cd /llama.cpp \
    && git fetch --depth 1 https://github.com/ggml-org/llama.cpp "${LLAMA_CPP_COMMIT}" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${LLAMA_CPP_COMMIT}" \
    && echo "${LLAMA_CPP_COMMIT}" > COMMIT

# llama-quantize for the K-quantizations as a fully static binary, so that it runs on both worker bases whatever their
# glibc. A portable CPU build with static ggml libraries and no OpenMP needs nothing from the base image.
FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS llama-quantize
RUN apt-get update && apt-get install -y --no-install-recommends cmake g++ make && rm -rf /var/lib/apt/lists/*
COPY --from=llama-cpp /llama.cpp /llama.cpp
RUN cmake -S /llama.cpp -B /build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
        -DGGML_OPENMP=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=OFF \
        -DCMAKE_EXE_LINKER_FLAGS=-static \
    && cmake --build /build --target llama-quantize -j "$(nproc)" \
    && ! ldd /build/bin/llama-quantize

# Everything the two variants share, laid out as in the images: the converter, llama-quantize and the worker scripts.
FROM scratch AS worker-files
COPY --from=llama-cpp /llama.cpp/convert_hf_to_gguf.py /llama.cpp/COMMIT /opt/llama.cpp/
COPY --from=llama-cpp /llama.cpp/conversion /opt/llama.cpp/conversion
COPY --from=llama-cpp /llama.cpp/gguf-py/gguf /opt/llama.cpp/gguf-py/gguf
COPY --from=llama-quantize /build/bin/llama-quantize /opt/llama.cpp/llama-quantize
COPY --chmod=0644 swift_common.py train.py evaluate.py export.py gate.py /opt/loaf-swift/

# CPU variant. torch comes from the PyTorch CPU index; requirements-cpu.txt pins every package with hashes
# (how it is generated is documented in its header).
FROM ${PYTHON_IMAGE} AS cpu-wheels
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
COPY requirements-cpu-sdist.txt /tmp/requirements.txt
RUN pip wheel --no-cache-dir --no-deps --require-hashes --wheel-dir /wheels --requirement /tmp/requirements.txt

FROM ${PYTHON_IMAGE} AS loaf-swift-cpu
COPY requirements-cpu.txt /tmp/requirements.txt
COPY --from=cpu-wheels /wheels /tmp/wheels
RUN pip install --no-cache-dir --no-deps --require-hashes --extra-index-url https://download.pytorch.org/whl/cpu --requirement /tmp/requirements.txt \
    && pip install --no-cache-dir --no-deps --no-index /tmp/wheels/*.whl \
    && rm -r /tmp/requirements.txt /tmp/wheels \
    && python3 -c 'import swift, peft, trl, datasets, torch, gradio, aiohttp'
COPY --from=worker-files / /
# Without arguments it prints its usage, which proves that it runs in this image.
RUN python3 -c "import subprocess; r = subprocess.run(['/opt/llama.cpp/llama-quantize'], capture_output=True, text=True); \
assert 'usage' in (r.stdout + r.stderr).lower(), r"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 \
    WANDB_DISABLED=true WANDB_MODE=disabled GRADIO_ANALYTICS_ENABLED=False HOME=/tmp PYTHONPATH=/opt/llama.cpp/gguf-py \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOAF_SWIFT_VARIANT=cpu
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
    && python3 -c 'import swift, peft, trl, datasets, gradio, aiohttp, vllm_gguf_plugin'
COPY --from=worker-files / /
RUN python3 -c "import subprocess; r = subprocess.run(['/opt/llama.cpp/llama-quantize'], capture_output=True, text=True); \
assert 'usage' in (r.stdout + r.stderr).lower(), r"
# Offline and untracked: everything is read from the mounts, and the caches live in a writable temporary home.
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 \
    VLLM_NO_USAGE_STATS=1 WANDB_DISABLED=true WANDB_MODE=disabled GRADIO_ANALYTICS_ENABLED=False HOME=/tmp PYTHONPATH=/opt/llama.cpp/gguf-py \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOAF_SWIFT_VARIANT=cuda
# A fresh named volume mounted at /runs inherits this owner, so the worker user can write to it.
RUN mkdir /runs && chown 1000:1000 /runs
WORKDIR /opt/loaf-swift
USER 1000:1000
