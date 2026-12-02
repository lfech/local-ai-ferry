"""The optional SearXNG web search backend for Open WebUI."""

from . import config

# The local image and its Compose service and profile.
IMAGE = "loaf/searxng"
SERVICE = "searxng"
PROFILE = "web-search"


def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"
