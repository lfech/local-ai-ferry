# Dockerfile - Open WebUI configured for the local Ollama service.
# Application data persists at /app/backend/data through the Compose volume.

# --- Upstream application and local-backend defaults ---
ARG OPEN_WEBUI_IMAGE=ghcr.io/open-webui/open-webui:v0.14.3-slim@sha256:89dc128359c27d7380dc6096b03a53d3a5e9740289e859086b25acd1a3762b47
FROM ${OPEN_WEBUI_IMAGE}

# Disable the unused API backend, automatic online fetches and telemetry.
# These are application settings; network routing is defined in compose.yml (SYS-1, SYS-2, NET-5, GEN-5).
ENV OLLAMA_BASE_URL=http://ollama-offline:11434 \
    ENABLE_OLLAMA_API=true \
    ENABLE_OPENAI_API=false \
    OFFLINE_MODE=true \
    HF_HUB_OFFLINE=1 \
    DO_NOT_TRACK=true \
    SCARF_NO_ANALYTICS=true \
    ANONYMIZED_TELEMETRY=false

# --- Preserve upstream initialization, database migrations and startup ---
# Open WebUI's standard HTTP port.
EXPOSE 8080
# The start script presets the terminal connection when Compose supplies the bearer key,
# then runs Open WebUI's official startup command with its persistent data layout.
COPY start-webui.py /usr/local/lib/loaf/start-webui.py
COPY mcpo_connections.py /usr/local/lib/loaf/mcpo_connections.py
# The chat trace filter that the startup sync installs while [openlit] is enabled.
COPY otel_chat_traces.py /usr/local/lib/loaf/otel_chat_traces.py
# The upstream image ships almost no bytecode, so each new container compiled Open WebUI and its packages again.
# Compiling them here starts a new container about a third faster, for about 110 MB of image.
RUN python3 -m compileall -q -j 0 "$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
        /app/backend /usr/local/lib/loaf > /dev/null
ENTRYPOINT ["python3", "/usr/local/lib/loaf/start-webui.py"]
CMD ["bash", "start.sh"]
