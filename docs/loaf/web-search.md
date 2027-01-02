# Web search for Open WebUI

[Project overview](../../README.md) · [Configuration](configuration.md) · [CLI reference](cli-help.md)

Open WebUI's web search is optional and needs a search backend. loaf can run a
small, keyless **SearXNG** service and make it the backend for every model, so
web search works with the slim Open WebUI image, which no longer ships its own
DuckDuckGo search.

[Open WebUI models](open-webui.md) · [Configuration](configuration.md) ·
[Export and import](transfer.md) · [Troubleshooting](troubleshooting.md)

## Enable and serve

SearXNG sends queries to third-party search engines and needs outbound
access. `[searxng] enabled` selects whether it runs; the packaged settings
leave it off. [Shipped defaults](configuration.md#settings-and-shipped-defaults)

```ini
[searxng]
enabled = true
```

Build the local image while connected and start a serving profile:

```bash
loaf build
loaf run offline
```

`loaf build` and `loaf upgrade` build `loaf/searxng` from the pinned base image
in `[images] web_search_image`. SearXNG gets its own `web-search` Compose profile. loaf
starts it before Open WebUI while a serving profile starts and keeps it running
across profile switches, like the terminal server.

Open WebUI reaches SearXNG at `http://searxng:8080/search` over the internal
`search-control` network; SearXNG uses the `web` bridge for outbound access to
the engines it queries. The service is never published on a host port.

## Model capability

While web search is enabled, loaf's WebUI startup sync sets the **Web Search**
capability for every model in Open WebUI's global model defaults. A model's own
capability setting still wins, so a model can keep web search off.

The [settings sync](open-webui.md#settings-sync) also writes the engine
settings into WebUI's stored configuration, so changing `[searxng]` takes
effect on the next `loaf run` or `loaf restart`. With
`[openwebui] disable_startup_config_sync = true`, the admin panel's stored values
stay instead.

## Settings

These `[searxng]` settings are part of the configuration reference. Their
shipped values and the reasons for them are in
[settings and shipped defaults](configuration.md#settings-and-shipped-defaults).

| Setting | Effect |
| --- | --- |
| `enabled` | Run SearXNG and enable Open WebUI web search for all models. |
| `confirmation` | Keep Open WebUI's per-request "data will be sent" dialog. `false` shows the same disclosure as a dismissible WebUI banner instead. |
| `language` | SearXNG language parameter, passed to Open WebUI as `SEARXNG_LANGUAGE`. |
| `result_count` | Web search results per query, from 1 to 20. |

Open WebUI asks for confirmation each time a web search sends a query. Set
`confirmation = false` to avoid the repeated **Continue** prompts; the startup
sync then keeps a dismissible **Web search** banner with the same disclosure and
removes it again when confirmation is turned back on or web search is disabled.

The base image is `[images] web_search_image`; pin it by tag or digest for
repeatability. The service's JSON output and limiter are fixed in the image's
`settings.yml`.
It inherits the upstream SearXNG defaults for the engines.

## Transfer

The SearXNG image belongs to the `images` archive type, in its `web-search` group. When web search is
enabled, export saves the matching local `loaf/searxng` image; `--no-web-search`
leaves it out and import disables web search in the restored settings. The
service starts with the settings built into the image and keeps its cache in a
temporary filesystem. The archive only needs the image to recover web search.

[Archive types](transfer.md#select-archive-types) ·
[Export options](cli-help.md#export)

## Offline and safety

SearXNG itself must reach the search engines, so web search works only where
those engines are reachable. SearXNG can run offline too, and then serves the
local network only; General and Overview show `Local network only`. It sends
queries through the `web` network whenever the host has a route, also while the
offline profile serves and while Open WebUI listens only on this host. Set
`enabled = false` on a host that must not send queries. Queries and the client's
address leave the host for the engines SearXNG uses.

Search results are untrusted text. A page can contain instructions that steer
a model, for example to run commands in its terminal workspace and send files
to an address. The [terminal server](terminal-server.md#untrusted-input) lists
the settings that limit what such a model can reach.

The limiter is off and the service is internal-only: it is reachable only from
Open WebUI over `search-control` and has no published port and no accounts.
