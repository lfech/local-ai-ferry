# Dockerfile - vLLM 0.34.0 (Apache-2.0), the optional shared-base inference backend of [vllm].
# The pinned upstream image serves an OpenAI-compatible API; loaf adds its GGUF plugin and the download script.
ARG VLLM_IMAGE=vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1
FROM ${VLLM_IMAGE}

# vLLM reads GGUF models through this plugin of its project; --no-deps keeps the upstream packages unchanged.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --no-deps --require-hashes --requirement /tmp/requirements.txt \
    && rm /tmp/requirements.txt

# Downloads the configured Hugging Face model into the vllm volume; serving reads it offline.
COPY --chmod=0644 vllm-download.py /usr/local/lib/loaf/vllm-download.py
