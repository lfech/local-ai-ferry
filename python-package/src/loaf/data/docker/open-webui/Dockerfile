# Dockerfile - Open WebUI configured for the local Ollama service.
# Application data persists at /app/backend/data through the Compose volume.

# --- Upstream application and local-backend defaults ---
ARG OPEN_WEBUI_IMAGE=ghcr.io/open-webui/open-webui:v0.13.4-slim@sha256:0c4439e78c24c85e3e7a41936771d3b02f0df38daf28a086cd83ca74804f7676
FROM ${OPEN_WEBUI_IMAGE}

# Disable the unused API backend, automatic online fetches and telemetry.
# These are application settings; network routing is defined in compose.yml.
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
# The chat trace filter that the startup sync installs while [insight.telemetry] is enabled.
COPY otel_chat_traces.py /usr/local/lib/loaf/otel_chat_traces.py
COPY ferry_login.py inference_identity.py patch_webui_login.py /tmp/loaf-webui/
COPY inference_router.py inference_catalogue.py /app/backend/open_webui/utils/
RUN python3 /tmp/loaf-webui/patch_webui_login.py /app/backend/open_webui/utils \
        && rm -r /tmp/loaf-webui
# The upstream image ships almost no bytecode, so each new container compiled Open WebUI and its packages again.
# Compiling them here starts a new container about a third faster, for about 110 MB of image.
RUN python3 -m compileall -q -j 0 "$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
        /app/backend /usr/local/lib/loaf > /dev/null
ENTRYPOINT ["python3", "/usr/local/lib/loaf/start-webui.py"]
CMD ["bash", "start.sh"]
