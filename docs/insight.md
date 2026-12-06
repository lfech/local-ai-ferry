# Insight: Langfuse, OpenLIT and telemetry

[Project overview](../README.md) · [Commands](cli-help.md) · [Settings](configuration.md#settings-and-shipped-defaults) ·
[Research](research.md)

OpenLIT is the default dashboard for chat and research traces and runner metrics. Local research run files carry
the individual results and scores. The services run locally and keep their data in deployment volumes.

| Service | Section | Role |
| --- | --- | --- |
| Telemetry collector | `[insight.telemetry]` | An OpenTelemetry Collector, service `insight-telemetry` in the `loaf/research` image. It receives chat traces and, with research on, the controller's traces, scores and the runners' metrics, and forwards them to the enabled dashboards. |
| Langfuse | `[insight.langfuse]` | Legacy migration service. It can reopen historical traces, experiments, items and scores. |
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

## Retire a Langfuse deployment

1. Inventory required experiments, traces, datasets, scores, prompt versions, annotations and links. Export the
   required records through the legacy instance's API and record checksums, counts and missing measurements.
   Keep the exports under the same access controls as the original data.
2. With the legacy settings still available, archive the dashboard with `loaf backup config images insight-langfuse research-runs`.
   Omit `research-runs` when the deployment has no runs volume. Record the exact `loaf` release or source
   revision and keep its executable or installation files with the archive.
3. Use a disposable namespace to restore the archive with the saved release and images. Compare a representative
   experiment, the corresponding run and scores, and the required historical data. [Restore a transfer archive](transfer.md#debian-restore)
4. Compare the OpenLIT trace and runner metrics with the local run records. Use `loaf research show` and
   `loaf research export` for per-item scores and reproduction. Verify any workflow that must survive cutover.
5. Set `[insight.langfuse] enabled = false` once the restore and required workflows are verified. Preserve the
   archive and rollback instructions. To reopen the history, use the saved release in an operator-only namespace.

## Langfuse and OpenLIT


| Destination | Data | First sign-in |
| --- | --- | --- |
| Langfuse | Chat traces. Each research run is an experiment, each measurement is an item, and its margin is a `logprob-margin` score. | Open `http://localhost:3200`. Sign in with the local administrator account `admin@[login] tls_host`, `admin@loaf.localhost` by default, and its password from `LANGFUSE_INIT_USER_PASSWORD` in `[insight.langfuse] secret_file`. |
| OpenLIT | Chat and research traces, and with research on the llama.cpp runner metrics. | Open `http://localhost:3300`. With the [login service](open-webui.md#one-sign-in-through-the-login-service), choose **Local AI Ferry**. For local sign-in, use `admin@[login] tls_host`, `admin@loaf.localhost` by default, and its password from `LOAF_OPENLIT_ADMIN_PASSWORD` in `[insight.openlit] secret_file`. |

Langfuse, OpenLIT and the login service share the seeded administrator address `admin@[login] tls_host`. A blank
`tls_host` uses the deployment namespace below `localhost`. OpenLIT protects its browser pages and APIs with
an administrator session. With the login service, OpenLIT checks the current Ferry `admin` grant with Rauthy.
Sign in again when the login token expires. With `[login] enabled = false`, only the seeded administrator can
sign in with a local password. The collector keeps its separate OTLP connection.

OpenLIT's upstream seed gives its first account a published default password. Each OpenLIT start replaces that
default with `LOAF_OPENLIT_ADMIN_PASSWORD` before the dashboard accepts sign-ins. A password changed in OpenLIT
stays. For a secret file created before this setting existed, run `loaf setup insight-key` to add the password
and `loaf restart` to apply it.

Keep Langfuse in an operator-controlled migration deployment with local sign-in and public registration
disabled. Both dashboards use pinned images with build-time patches. Rebuild and recheck sign-in when changing
the pinned image versions.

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
forwards it to the enabled dashboards. Prompts and answers stay in Open WebUI. The span carries timing, token
counts, model and chat identifiers, and a pseudonymous account ID. An administrator can switch the filter off
or limit it to some models under **Admin Panel → Functions**. Loaf keeps that choice when it updates the
filter's code. Without chats or research runs, OpenLIT's dashboards stay empty.
[Open WebUI functions](open-webui.md#open-webui-example-functions)

## Backups

The `insight-langfuse` and `insight-openlit` archive types carry the selected dashboard's database volumes and
credentials. If the destination already has credentials, they must match those in the archive. Keep the backup
private. [Archive types](transfer.md#select-archive-types)
