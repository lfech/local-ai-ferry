# SearXNG is pinned; the image carries loaf's JSON-enabled settings.
ARG SEARXNG_IMAGE=searxng/searxng:2026.12.1-6438ff578
FROM ${SEARXNG_IMAGE}

COPY --chmod=0644 settings.yml /etc/searxng/settings.yml
