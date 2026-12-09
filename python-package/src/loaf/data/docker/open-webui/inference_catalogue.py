"""Model names and allowed operations for Ferry's managed Ollama connections."""

import json
import os
from urllib.parse import urlsplit


LISTS = {"/api/tags": ("models", "model"), "/api/ps": ("models", "model"), "/v1/models": ("data", "id")}
READS = set(LISTS) | {"/api/version"}
INFERENCE = {"/api/chat", "/api/generate", "/api/show", "/api/embed", "/api/embeddings",
             "/v1/chat/completions", "/v1/completions", "/v1/embeddings", "/v1/messages", "/v1/responses"}


def model_name(value):
    if not isinstance(value, str) or not value:
        return None
    name = value.lower()
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


def filter_listing(path, listing, models, normalize=model_name):
    field, identifier = LISTS[path]
    if not isinstance(listing, dict) or not isinstance(listing.get(field), list):
        raise ValueError("invalid inference model listing")
    return {**listing, field: [row for row in listing[field] if isinstance(row, dict)
                              and normalize(row.get(identifier)) in models]}


def configured_direct_models():
    raw = os.environ.get("LOAF_WEBUI_OLLAMA_CATALOGUE")
    if not raw:
        return None
    names = json.loads(raw)
    if not isinstance(names, list) or not all(model_name(name) for name in names):
        raise ValueError("expected a list of approved Ollama aliases")
    return frozenset(map(model_name, names))


DIRECT_MODELS = configured_direct_models()
DIRECT_ORIGIN = os.environ.get("OLLAMA_BASE_URL", "").rstrip("/")


def direct_request(url, method, payload=None):
    if DIRECT_MODELS is None:
        return payload
    target = urlsplit(url)
    origin = f"{target.scheme}://{target.netloc}"
    if origin != DIRECT_ORIGIN or target.query or target.fragment:
        raise ValueError("Ferry manages this Ollama connection.")
    if method == "GET" and target.path in READS:
        return payload
    if method != "POST" or target.path not in INFERENCE:
        raise ValueError("Manage Ollama models with loaf commands.")
    try:
        data = json.loads(payload)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("An Ollama request object is required.") from None
    selected = model_name(data.get("model")) if isinstance(data, dict) else None
    if selected not in DIRECT_MODELS:
        raise ValueError("The model is outside the configured Ollama catalogue.")
    data["model"] = selected
    data.pop("name", None)
    return json.dumps(data)


def direct_listing(url, listing):
    path = urlsplit(url).path if DIRECT_MODELS is not None else ""
    return filter_listing(path, listing, DIRECT_MODELS) if path in LISTS else listing
