# Dockerfile - vLLM 0.34.0 (Apache-2.0), the optional shared-base inference backend of [vllm].
# The pinned upstream image serves an OpenAI-compatible API; loaf adds only the download script for its checkpoint.
ARG VLLM_IMAGE=vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1
FROM ${VLLM_IMAGE}

# Downloads the configured Hugging Face checkpoint into the vllm volume; serving reads it offline.
COPY --chmod=0644 vllm-download.py /usr/local/lib/loaf/vllm-download.py
