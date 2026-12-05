# Insight: Langfuse, OpenLIT and telemetry

[Project overview](../README.md) · [Commands](cli-help.md) · [Settings](configuration.md#settings-and-shipped-defaults) ·
[Research](research.md)

Insight shows what the deployment does in browser dashboards: Open WebUI's chat traces, and with
[research](research.md) on, its experiments, scores and runner metrics. Its services run locally, keep their data in
the deployment's volumes and have no outbound connections.

| Service | Section | Role |
| --- | --- | --- |
| Telemetry collector | `[insight.telemetry]` | An OpenTelemetry Collector, service `insight-telemetry` in the `loaf/research` image. It receives chat traces and, with research on, the controller's traces, scores and the runners' metrics, and forwards them to the enabled dashboards. |
| Langfuse | `[insight.langfuse]` | Traces, experiments, items and scores, with its PostgreSQL, ClickHouse, Redis and MinIO stores. |
| OpenLIT | `[insight.openlit]` | Traces and metrics in dashboards, with its ClickHouse store. |

## Enable insight

Each insight section has its own startup mode, independent of `[research] enabled`:

| `enabled` | Startup |
| --- | --- |
| `false` | Off. |
| `true` | Starts with `loaf run offline` or `loaf run online`. |
| `manual` | Starts with `loaf run insight`. |

The telemetry collector needs at least one of Langfuse and OpenLIT. `loaf run insight` also starts the research
controller when research is on and `[research.controller]` is `true` or `manual`; it then needs a running serving
profile with the research dispatcher.

1. Set `enabled` in the sections, then run `loaf setup insight-key` and `loaf build` on the connected preparation
   host. The setup part creates each enabled dashboard's passwords and keys once.
2. Start serving with `loaf run offline` or `loaf run online`; the services set to `true` start with it.
3. Start the services set to `manual` with `loaf run insight`. `loaf stop insight` stops them, and with them the
   research controller, while serving continues. A serving restart stops them first and starts the services set
   to `true` again.

`loaf status` reports each service's state, the dashboard addresses and the collector's delivery counts.

## Langfuse and OpenLIT


| Destination | Data | First sign-in |
| --- | --- | --- |
| Langfuse | Chat traces. Each research run is an experiment, each measurement is an item, and its margin is a `logprob-margin` score. | Open `http://localhost:3200`. Sign in as `admin@[login] tls_host`, `admin@loaf.localhost` by default, with `LANGFUSE_INIT_USER_PASSWORD` from `[insight.langfuse] secret_file`. With the [login service](open-webui.md#one-sign-in-through-the-login-service), choose **Local AI Ferry** instead. |
| OpenLIT | Chat and research traces, and with research on the llama.cpp runner metrics. | Open `http://localhost:3300`. Sign in as `admin@[login] tls_host`, `admin@loaf.localhost` by default, with `openlituser`, then change the default password. With the [login service](open-webui.md#one-sign-in-through-the-login-service), choose the round button above the password form. OpenLIT keeps showing that form but refuses every password. |

Langfuse, OpenLIT and the login service share the administrator `admin@[login] tls_host`; a blank `tls_host` is
the deployment namespace below `localhost`. With the login service, Langfuse and OpenLIT accept no password
sign-in. Every other account starts as a
Langfuse viewer and gets its own OpenLIT organisation; OpenLIT has no setting for a default organisation. loaf
adapts OpenLIT's image for this at build time, and the build fails when a new OpenLIT release no longer matches.
loaf's Langfuse image likewise accepts an email address on a domain without a dot, such as `<user>@localhost`,
which upstream Langfuse rejects; its build fails when a new Langfuse release no longer holds the email pattern.
With `[login] enabled = false`, each service keeps its own administrator and generated password and offers
password sign-in and sign-up again.

The browser ports and bind addresses are configurable in the destination sections. Set the bind addresses to
loopback for local access. The collector, stores, and OTLP receiver use internal Docker networks and have no
published ports. Langfuse and OpenLIT each disable upstream telemetry. Their browser services also join a Docker
bridge with IP masquerading disabled. [Settings](configuration.md#settings-and-shipped-defaults)

The collector forwards traces to each enabled destination. With research on, the controller writes local results
before exporting, and the collector also relays its Langfuse scores and scrapes the runner metrics for OpenLIT
through the research dispatcher; without research it carries chat traces only. Each OTLP exporter queues up to 1000
requests and retries failed requests for `[insight.telemetry] retry_seconds`. Langfuse score batches have
separate bounded retries. An unavailable destination can lose its copy while serving and local runs continue.
`loaf status` reports trace and score delivery counts since the collector started. A run's `telemetry.json`
records the collector handoff and any score failures.

## Dashboards behind a reverse proxy

Langfuse's and OpenLIT's sign-in redirects to the address in their settings, so each dashboard behind a TLS
reverse proxy needs its own public name:

```ini
[insight.langfuse]
url = https://traces.example.org

[insight.openlit]
url = https://dashboards.example.org
```

Run `loaf restart`, then print the proxy's sites with `loaf integration nginx` or `loaf integration apache2`
as for [Open WebUI](open-webui.md#reverse-proxy-for-open-webui). The configuration gets a site for each enabled
dashboard with an https `url`, forwarded to its `bind_address:port`; an enabled dashboard without one is named
in a comment at the top instead. Sign-in then works only at the https address; with the login service, the
dashboard's login client names it as its redirect address.

## OpenLIT research dashboard

Open **Dashboards** in OpenLIT, open **More dashboard actions**, and choose **Import layout**. Select the
[Local AI Ferry research dashboard](examples/dashboards/openlit-research.json), then open the imported board.
Choose a time range that includes a research run. The board counts measurements and completed runs, and shows
mean margin by example and scale for single-adapter sweeps, research request latency, and runner token throughput.
Runner throughput appears after OpenLIT receives a scrape from a loaded runner that has generated tokens.

## Chat traces

While `[insight.telemetry]` is enabled, loaf installs
[OpenTelemetry Chat Traces](examples/functions/otel_chat_traces.py) in Open WebUI as an active global filter, and
removes it again when telemetry is turned off. It sends one GenAI span per chat completion to the collector, which
forwards it to Langfuse and OpenLIT. Message text stays local unless the filter's `include_content` valve is on,
and user IDs are hashed. An administrator can switch the filter off or limit it to some models under **Admin
Panel → Functions**; loaf keeps that choice and only updates the filter's code. Without chats or research runs,
OpenLIT's dashboards stay empty.
[Open WebUI functions](open-webui.md#open-webui-example-functions)

## Backups

The `insight-langfuse` and `insight-openlit` archive types carry the selected dashboard's database volumes and
credentials. If the destination already has credentials, they must match those in the archive. Keep the backup
private. [Archive types](transfer.md#select-archive-types)
