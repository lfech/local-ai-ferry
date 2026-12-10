# Ollama downloader and serving images. BuildKit builds only the selected runtime.
ARG OLLAMA_IMAGE=loaf-ollama-cuda13
ARG OLLAMA_SOURCE=ollama/ollama:0.40.18@sha256:1cabd20e1762a7a8444bf4a7110b346d923cd77ab6c97c984434140638c913ec
# Ollama builds its ROCm runtime separately; BuildKit pulls it only for the ROCm recipe.
ARG OLLAMA_ROCM_SOURCE=ollama/ollama:0.40.18-rocm@sha256:ab28cc8337abd53e03d21a3d160f3fff2e798ff13d0eb6125284622f9074e5ac
FROM ${OLLAMA_SOURCE} AS upstream
FROM ${OLLAMA_ROCM_SOURCE} AS upstream-rocm

FROM debian:13-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS loaf-ollama-cpu
# The CPU stage starts from a minimal Debian base and installs only runtime libraries.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

# Keep the CPU executable, its CPU libraries and the accompanying notices.
COPY --from=upstream /usr/bin/ollama /usr/bin/ollama
COPY --from=upstream /usr/lib/ollama/lib*.so* /usr/lib/ollama/*LICENSE* \
    /usr/lib/ollama/*NOTICE* /usr/lib/ollama/llama-server /usr/lib/ollama/llama-quantize /usr/lib/ollama/

ENV LD_LIBRARY_PATH=/usr/lib/ollama
ENTRYPOINT ["/usr/bin/ollama"]
CMD ["serve"]

# CUDA variants add only their runtime libraries to the shared CPU stage.
FROM loaf-ollama-cpu AS loaf-ollama-cuda12
COPY --from=upstream /usr/lib/ollama/cuda_v12 /usr/lib/ollama/cuda_v12

FROM loaf-ollama-cpu AS loaf-ollama-cuda13
COPY --from=upstream /usr/lib/ollama/cuda_v13 /usr/lib/ollama/cuda_v13

# The ROCm build has its own executable. Keep it, the CPU and ROCm libraries and the notices on the Debian base,
# without the upstream Ubuntu userland. The ROCm directory carries its own libdrm, libnuma and libelf.
FROM debian:13-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS loaf-ollama-rocm
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=upstream-rocm /usr/bin/ollama /usr/bin/ollama
COPY --from=upstream-rocm /usr/lib/ollama /usr/lib/ollama

ENV LD_LIBRARY_PATH=/usr/lib/ollama
ENTRYPOINT ["/usr/bin/ollama"]
CMD ["serve"]

# OLLAMA_IMAGE selects a bundled stage above or an external base image.
FROM ${OLLAMA_IMAGE} AS runtime
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODELS=/ollama/models \
    OLLAMA_NOPRUNE=true
EXPOSE 11434
# The research hook: Ollama starts its llama.cpp runner through research-runner, which runs the bundled
# llama-server unchanged unless [research] enabled = true. The dispatcher needs Python's standard library.
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*

COPY research-runner research-dispatcher.py import-models.py compare-chat.py /usr/local/lib/loaf/
RUN sed -i 's/\r$//' /usr/local/lib/loaf/research-runner \
    && test -x /usr/lib/ollama/llama-server && test ! -e /usr/lib/ollama/llama-server-ollama \
    && mv /usr/lib/ollama/llama-server /usr/lib/ollama/llama-server-ollama \
    && install -m 0755 /usr/local/lib/loaf/research-runner /usr/lib/ollama/llama-server \
    && test "$(find / -xdev -name llama-server)" = /usr/lib/ollama/llama-server

# The Ollama version of this image. The guard refuses a model volume that a newer version has used.
COPY ollama-version-guard.sh /usr/local/bin/ollama-version-guard
RUN sed -i 's/\r$//' /usr/local/bin/ollama-version-guard \
    && chmod 0755 /usr/local/bin/ollama-version-guard \
    && ollama --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | tail -n 1 > /usr/local/lib/loaf/ollama-version \
    && test -s /usr/local/lib/loaf/ollama-version

FROM runtime AS ollama-online
# The online variant keeps rsync and the export helper, and shares the runtime research hook.
RUN apt-get update \
    && apt-get install -y --no-install-recommends rsync \
    && rm -rf /var/lib/apt/lists/*

COPY export-modelfiles.sh /usr/local/bin/export-modelfiles
RUN sed -i 's/\r$//' /usr/local/bin/export-modelfiles \
    && chmod 0755 /usr/local/bin/export-modelfiles \
    && mkdir -p /ollama/models /ollama/config

# Check the shared model store's version, then run the Ollama command.
ENTRYPOINT ["/usr/local/bin/ollama-version-guard", "/ollama/config", "/usr/bin/ollama"]
CMD ["serve"]

# The offline variant imports exported Modelfiles and never downloads models.
FROM runtime AS ollama-offline
ENV OLLAMA_CONTEXT_LENGTH=16384 \
    OLLAMA_NO_CLOUD=1
COPY start-ollama-offline.sh /usr/local/bin/start-ollama-offline
RUN sed -i 's/\r$//' /usr/local/bin/start-ollama-offline \
    && chmod 0755 /usr/local/bin/start-ollama-offline \
    && mkdir -p /ollama/models /ollama/config

ENTRYPOINT ["/usr/local/bin/start-ollama-offline"]
CMD []
