# Insight: OpenLIT and telemetry

[Project overview](../../README.md) · [Commands](cli-help.md) · [Settings](configuration.md#settings-and-shipped-defaults) ·
[Research](../luntu/research.md)

OpenLIT is the dashboard for Open WebUI's chat traces. The services run locally and keep their data in deployment volumes.

| Service | Section | Role |
| --- | --- | --- |
| Telemetry collector | `[openlit]` (`telemetry_enabled`) | An OpenTelemetry Collector, service `insight-telemetry` in the `loaf/telemetry` image. It receives Open WebUI's chat traces and forwards them to OpenLIT. |
| OpenLIT | `[openlit]` (`enabled`) | Traces and metrics in dashboards, with its ClickHouse store. |

## Enable insight

`[openlit] enabled = true` starts OpenLIT and its ClickHouse database with `loaf run offline` or `loaf run online`;
`false` keeps them off. `[openlit] telemetry_enabled = true` adds the collector that forwards Open WebUI's chat
traces; it needs OpenLIT enabled. `loaf run insight` starts the enabled insight services, and `loaf stop insight`
stops them while serving continues.

1. Set `enabled` and, for chat traces, `telemetry_enabled`, then run `loaf build` on the connected preparation host.
   OpenLIT's passwords and keys are among the deployment's [secrets](configuration.md#secrets), which loaf creates.
2. Start serving with `loaf run offline` or `loaf run online`.
3. `loaf stop insight` stops the insight services while serving continues. A serving restart stops them first and
   starts the enabled ones again.

`loaf status` reports each service's state, the dashboard addresses and the collector's delivery counts.

## OpenLIT

| Destination | Data | First sign-in |
| --- | --- | --- |
| OpenLIT | Chat traces | Open `http://localhost:3001` and use the native OpenLIT sign-in. For a fresh deployment, the account is `user@openlit.io` and its initial password is the `openlit-password` secret, which Luntu's Secrets page and `loaf secrets -v` show. [Secrets](configuration.md#secrets) |

The loaf administrator maintains the OpenLIT account in the application.
The pinned OpenLIT release supports one instance administrator. The dashboard
gate checks that role on each protected request and blocks public registration.
The initial password applies once per database. Subsequent password changes use
OpenLIT's account settings and survive restart. Renewing the `openlit-password` secret sets the OpenLIT password to
the new value, also over one that was changed inside OpenLIT. At each start OpenLIT also takes over the current
`openlit-clickhouse` password for its stored connection to ClickHouse, which it would otherwise keep from its first start;
that repairs it after a renewal or an import. Other database connections that you added stay. The collector uses a separate
OTLP connection.

The browser port and bind address are configurable in `[openlit]`. Set the bind addresses to
loopback for local access. The collector, stores, and OTLP receiver use internal Docker networks and have no
published ports. OpenLIT disables upstream telemetry: it sends nothing to its vendor. Its browser service also joins a Docker bridge with IP
masquerading disabled. [Settings](configuration.md#settings-and-shipped-defaults)

The collector forwards chat traces to OpenLIT. The OTLP exporter queues up to 1000 requests and retries failed requests for
`[openlit] telemetry_retry_seconds`. An unavailable OpenLIT can lose its copy while serving and local runs
continue. `loaf status` reports trace delivery counts since the collector started. A run's `telemetry.json`
records the collector handoff.

## Dashboards behind a reverse proxy

OpenLIT's sign-in redirects to the address in its settings, so OpenLIT behind a TLS reverse proxy needs its own
public name:

```ini
[openlit]
url = https://dashboards.example.org
```

Run `loaf restart`, then print the proxy's sites with `loaf integration nginx` or `loaf integration apache2`
as for [Open WebUI](open-webui.md#reverse-proxy-for-open-webui). The configuration gets a site for an enabled
OpenLIT with an https `url`, forwarded to its `bind_address:port`; an enabled OpenLIT without one is named in a
comment at the top instead. Sign in at the configured HTTPS address.

## Chat traces

While `[openlit] telemetry_enabled` is on, loaf installs
[OpenTelemetry Chat Traces](../examples/functions/otel_chat_traces.py) in Open WebUI as an active global filter, and
removes it again when telemetry is turned off. It sends one GenAI span per chat completion to the collector, which
forwards it to OpenLIT. Prompts and answers stay in Open WebUI. The span carries timing, token
counts, model and chat identifiers, and a pseudonymous account ID. An administrator can switch the filter off
or limit it to some models under **Admin Panel → Functions**. Loaf keeps that choice when it updates the
filter's code. Without chats, OpenLIT's dashboards stay empty.
[Open WebUI functions](open-webui.md#open-webui-example-functions)

## Export and import

The `telemetry` archive type carries OpenLIT's database volumes without the deployment's secrets: the session key,
OpenLIT's other generated keys, its database connection password and the administrator's password stay out. It holds
OpenLIT's accounts and traces, so keep the export private. After an import, sign in with this deployment's
`openlit-password`, which OpenLIT takes over at its start. [Archive types](transfer.md#select-archive-types)
