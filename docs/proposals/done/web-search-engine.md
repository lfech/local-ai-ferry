# Proposal: a keyless web search engine for Open WebUI

Status: accepted and implemented on 2026-12-01. The service uses the `web`
egress bridge; disabling it is the air-gap control.
Date: 2026-12-01.
ToDo: [core functionality item 1](../../specification/todo.md).

## Recommendation

Add an optional **SearXNG** service, pinned to a dated upstream tag, as loaf's
web search backend for Open WebUI. SearXNG is mature, actively maintained,
self-hosted, needs no API key, and Open WebUI supports it natively through
`WEB_SEARCH_ENGINE=searxng` and `SEARXNG_QUERY_URL`. It runs as one extra
container with a small settings file, fits loaf's existing optional-service
pattern, and works with the `open-webui:main-slim` image, which no longer ships
DuckDuckGo (`ddgs`).

## Candidate research (no API key, free)

| Provider | Model | Open WebUI support | Verdict |
| --- | --- | --- | --- |
| **SearXNG** | Self-hosted metasearch (Google, Bing, DuckDuckGo, Brave, Wikipedia, and many more) | Native engine (`searxng`) with JSON API | **Recommended** |
| YaCy | Self-hosted P2P index | Native engine (`yacy`) | Viable but heavier, Java, unpredictable coverage; no external egress needed after indexing |
| 4get / LibreY | Self-hosted scraping front-ends | Not a built-in engine; needs a wrapper | Immature, maintenance and scraping-breakage risk |
| Whoogle | Self-hosted Google proxy | Not a built-in engine; needs a wrapper | Declining maintenance, scraping risk |
| DuckDuckGo `ddgs` | In-process library | Built-in historically | Excluded from the slim image |
| Brave, Google PSE, Tavily, Serper, Kagi, Mojeek | Hosted APIs | Native engines | Require an API key, so out of scope |

Conclusion: SearXNG is the only mature, keyless, self-hostable option that
Open WebUI already speaks natively and that produces JSON. YaCy is the only
serious alternative and can stay a later, mutually exclusive engine choice.

## How SearXNG fits Open WebUI v0.13.4

Confirmed against the upstream source shipped with the pinned WebUI:

- `ENABLE_WEB_SEARCH` turns web search on; `WEB_SEARCH_ENGINE=searxng` selects
  the engine; `SEARXNG_QUERY_URL` points at the instance
  (`backend/open_webui/config.py`, `routers/retrieval.py`).
- WebUI appends `format=json`, `q`, `pageno`, `safesearch` and `language` to
  the query URL (`retrieval/web/searxng.py`). SearXNG denies JSON unless
  `search.formats` includes `json` (`docs.searxng.org/admin/settings/settings_search.html`).
- The web search capability is already on by default
  (`src/lib/constants.ts`, `DEFAULT_CAPABILITIES.web_search = true`), and the
  global value `models.default_metadata` merges into every model with per-model
  overrides winning. loaf will still write the capability explicitly so it
  tracks `[web_search] enabled` instead of relying on an upstream default.

## Proposed architecture

### Service

A new optional Compose service `searxng`, profile `web-search`, image
`loaf/searxng:<namespace>` built from a pinned `searxng/searxng:<dated-tag>`
(for example `2026.12.1-6438ff578`). The image carries a baked `settings.yml`:

- `search.formats: [html, json]` so WebUI can use the JSON API.
- `server.limiter: false`; the instance is internal and never bound to a host
  port, so there is no bot surface to rate-limit. Do not add Valkey.
- `server.secret_key` generated at build; it protects cookies only and stays
  out of backups.
- `ui`/`general` trimmed to reduce noise.

Pin a dated tag rather than `latest`, following loaf's rule of pinned upstream
images and offline preparation.

### Networks

- WebUI reaches SearXNG over a new internal `search-control` network shared
  only by the two services, mirroring `terminal-control` and `mcpo-control`.
- SearXNG needs outbound access to the search engines. Attach it to `web`
  (offline profile) and `connected` (online profile), the same egress paths
  WebUI and the connected Ollama profile already use. Provide `network`
  choices (`web`, `connected`, `none`) so an air-gapped host can run the
  service without egress, in which case searches fail closed.
- No persistent volume: SearXNG is stateless. Its results cache, if wanted,
  can wait for a later change.

### Configuration

New `[web_search]` section and the image declaration in `[images]` in the
working and packaged `config.ini`:

```ini
[images]
web_search_image = searxng/searxng:2026.12.1-6438ff578

[web_search]
# Optional SearXNG backend for Open WebUI web search.
enabled = false
include_in_backup = true
language = all
result_count = 5
```

Validators follow the existing `[terminal_server]`/`[mcpo]` style: boolean,
image reference, network enumeration, bounded result count. `Settings` gains
the fields and exports `LOAF_WEB_SEARCH_*` variables for Compose.

### Open WebUI wiring

When `[web_search] enabled = true`, both WebUI services receive:

```text
ENABLE_WEB_SEARCH=true
WEB_SEARCH_ENGINE=searxng
SEARXNG_QUERY_URL=http://searxng:8080/search
SEARXNG_LANGUAGE=<language>
```

The startup settings sync (`docker/open-webui/mcpo_connections.py`, already the
general WebUI settings pass) then sets `capabilities.web_search = true` in
`models.default_metadata` for all models, and leaves per-model overrides
winning. When disabled, it does not force the capability off; an unavailable
engine simply has nothing to call. This also covers the per-run requirement in
GoTo item 2 for this setting: the sync rewrites the stored row each start
rather than relying on WebUI's seed-only behaviour.

### Online/offline transfer

- **Prepare online:** `loaf build`/`loaf upgrade` builds `loaf/searxng` from
  the pinned base, like `loaf/open-terminal` and `loaf/mcpo`.
- **Images:** add the image to `transfer.image_names(..., include_web_search=)`
  and to the online image export.
- **New archive type `web-search`:** included by default when the service is
  enabled; `--no-web-search` leaves it out and mirrors
  `--no-terminal-server`/`--no-mcpo`. Because the service is stateless the
  type is an image plus the configuration line, not a volume.
- **Restore:** a restore without the type sets `[web_search] enabled = false`,
  removes the WebUI environment wiring, and clears the web search default from
  `models.default_metadata` if loaf set it, mirroring the terminal cleanup.

### Readiness, status and CLI

- Add `web-search` to the readiness profiles and verify the image and the
  `/healthz` endpoint (`searxng/searxng` serves it) before WebUI starts.
- `loaf status` lists the service by its `loaf.*` labels, as for the other
  optional services.
- Backup flag `--no-web-search` in the transfer option group and validation,
  matching the existing exclude flags.
- No host port and no secret volume: nothing new to expose or protect.

## Safety and offline behaviour

- Web search sends queries to third-party engines. Keep `enabled = false` by
  default; the author can flip it for connected deployments. Document that
  queries and the client's egress leave the host.
- On an air-gapped host, set `network = none` or keep the service disabled; it
  fails closed rather than silently egressing.
- The limiter is off only because the service is never published and is
  reachable solely from WebUI over an internal network.
- The pinned image digest and dated tag must be re-checked at each release,
  like every other upstream image.

## Implementation steps (after approval)

1. `config.py`: `Settings` fields, `LOAF_WEB_SEARCH_*` env, validators, INI map.
2. `config/config.ini` and packaged `src/loaf/data/config/config.ini`: the
   `[web_search]` section and `[images] web_search_image`.
3. `data/docker/searxng/`: `Dockerfile` and `settings.yml`; `compose.yml` adds
   the `web-search` profile service and `search-control` network; a small
   Compose override wires WebUI's environment when enabled.
4. `cli.py`: build/profile selection, `--no-web-search`, status wiring.
5. `readiness.py`: profile, image and health checks.
6. `transfer.py`: image name, `web-search` type, default backup set, restore
   cleanup.
7. `data/docker/open-webui/mcpo_connections.py`: web search model capability.
8. Docs: a `docs/loaf/web-search.md` owning topic, plus `docs/loaf/configuration.md`,
   `docs/loaf/cli-help.md`, `docs/loaf/transfer.md`; tests for the config validators,
   Compose profiles, WebUI sync and transfer type.

## Open questions for the author

1. Default `enabled = false` (recommended) or on for connected deployments?
2. Which egress network per profile: `web` for offline, `connected` for online,
   or a dedicated one?
3. Support YaCy as an alternate engine, or SearXNG only for now?
4. Bake `settings.yml` into the image (recommended for offline transfer) or
   mount a config file?
5. Pin policy: a dated SearXNG tag per release (recommended) or a digest?
