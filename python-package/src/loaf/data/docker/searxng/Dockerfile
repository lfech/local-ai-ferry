# SearXNG is pinned; the image carries loaf's JSON-enabled settings.
ARG SEARXNG_IMAGE=searxng/searxng:2026.12.1-6438ff578@sha256:dbc1c8537d6f646625b3ac65df115ace2abf707cf2ff3dec19166cda32a8b32a
FROM ${SEARXNG_IMAGE}

# Ship the loaf settings that enable the JSON search API.
COPY --chmod=0644 settings.yml /etc/searxng/settings.yml
