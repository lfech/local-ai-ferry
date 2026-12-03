# The research controller: standard-library Python, no Docker access. Compose runs it as root without
# capabilities except DAC_OVERRIDE, which reads the project user's owner-only key, as for the terminal server.
# The base matches MCPO's, so a backup's images share its layers.
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN install -d /research/runs /research/config /opt/loaf-research
COPY controller.py client.py gguf.py otlp.py /opt/loaf-research/
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /opt/loaf-research
ENTRYPOINT ["python3", "/opt/loaf-research/controller.py"]
