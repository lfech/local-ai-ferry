# Upstream Docker dependencies

[Active issues](issues.md) · [Resolutions](resolutions.md) · [Development workflow](../specification/development.md)

Behavior of Docker and of the upstream images that loaf relies on and does not control, as of 2026-12-06, and D20 to D26 as of 2026-12-10, on the
`llm-research` working tree. The author deferred these findings. Nothing here is scheduled until the author moves it
to the [active issues](issues.md). Until then, pinned images keep the findings that an image update triggers from
appearing. [Pinned images](../configuration.md#pin-image-versions)

## Scales

| Value | Likelihood within a year | Impact |
| --- | --- | --- |
| 5 | Already happens, or a published release does it | Data loss or lost isolation |
| 4 | Expected | Deployment unusable or not transferable, or isolation weakened |
| 3 | Possible | One service or function fails |
| 2 | Unlikely | Build fails or services restart; nothing is lost |
| 1 | Remote | Display only |

Risk is likelihood × impact. **Breaks** tells what triggers it:

- **Any time**: a Docker upgrade on the host, a rebuild or normal use, without a change in loaf.
- **Image update**: a new version in `[images]` or in a Dockerfile.

## Findings

| ID | loaf relies on | Affected part of loaf | Breaks | Likelihood | Impact | Risk |
| --- | --- | --- | --- | --- | --- | --- |
| [D5](#d5-open-webui-stored-settings) | Open WebUI's `config` rows keep their names | Terminal key sync and restore cleanup: [mcpo_connections.py](../../python-package/src/loaf/data/docker/open-webui/mcpo_connections.py) | Image update | 5 | 3 | **15** |
| [D6](#d6-internal-networks) | `internal`, `inhibit_ipv4`, `isolated` and `enable_icc` isolate containers | Every internal network and the chat containers: [compose.yml](../../python-package/src/loaf/data/compose.yml), [provisioner.py](../../python-package/src/loaf/data/docker/terminal-server/provisioner.py) | Any time | 3 | 5 | **15** |
| [D11](#d11-open-webui-environment-settings) | Open WebUI still reads each environment setting | Chat privacy, password sign-in and offline mode in [compose.yml](../../python-package/src/loaf/data/compose.yml) | Image update | 3 | 4 | **12** |
| [D16](#d16-open-webui-tables) | Open WebUI's SQLite tables `chat`, `user`, `function` and `model` keep their columns | Terminal workspaces, chat traces, model tools | Image update | 3 | 3 | **9** |
| [D17](#d17-open-terminal-internals) | Open Terminal's Python functions and API paths stay | Command time limit, idle stop and folders: [runner.py](../../python-package/src/loaf/data/docker/terminal-server/runner.py) | Image update | 3 | 3 | **9** |
| [D20](#d20-ollama-model-store) | Ollama's `manifests`, `manifests-v2` and `blobs` layout and its Modelfile text | Import, backup and readiness: [import-models.py](../../python-package/src/loaf/data/docker/ollama/import-models.py), [transfer.py](../../python-package/src/loaf/transfer.py), [readiness.py](../../python-package/src/loaf/readiness.py) | Image update | 3 | 4 | **12** |
| [D22](#d22-ms-swift-worker) | MS-SWIFT's options, output folders and result records; the llama.cpp converter and `llama-quantize` | [train.py](../../python-package/src/loaf/data/docker/swift/train.py), [evaluate.py](../../python-package/src/loaf/data/docker/swift/evaluate.py), [export.py](../../python-package/src/loaf/data/docker/swift/export.py), [swift_common.py](../../python-package/src/loaf/data/docker/swift/swift_common.py) | Image update | 4 | 3 | **12** |
| [D23](#d23-ms-swift-web-ui) | The MS-SWIFT web UI speaks plain HTTP and SSE and binds to `--server_name` | [gate.py](../../python-package/src/loaf/data/docker/swift/gate.py), `research-ui` in [compose.yml](../../python-package/src/loaf/data/compose.yml) | Image update | 3 | 4 | **12** |
| [D24](#d24-openlit) | OpenLIT's sign-in routes, seeded account, `user` table, entrypoint and ClickHouse schema | [gate.js](../../python-package/src/loaf/data/docker/insight-openlit-app/gate.js), [start.sh](../../python-package/src/loaf/data/docker/insight-openlit-app/start.sh), [clickhouse-init.sh](../../python-package/src/loaf/data/docker/insight-openlit/clickhouse-init.sh) | Image update | 4 | 3 | **12** |
| [D25](#d25-telemetry-collector) | The collector's configuration keys and metric names; OpenLIT accepts OTLP without a key | [collector.py](../../python-package/src/loaf/data/docker/telemetry/collector.py), [insight.py](../../python-package/src/loaf/insight.py) | Image update | 3 | 3 | **9** |
| [D26](#d26-mcpo-and-searxng) | MCPO's flags and `MCPO_API_KEY`; SearXNG's settings and entrypoint | [runtime.py](../../python-package/src/loaf/data/docker/mcpo/runtime.py), [settings.yml](../../python-package/src/loaf/data/docker/searxng/settings.yml) | Image update | 3 | 3 | **9** |
| [D21](#d21-ollama-environment) | Ollama still reads `OLLAMA_MODELS`, `OLLAMA_NOPRUNE`, `OLLAMA_NO_CLOUD` and `OLLAMA_CONTEXT_LENGTH` | [Dockerfile](../../python-package/src/loaf/data/docker/ollama/Dockerfile), [start-ollama-offline.sh](../../python-package/src/loaf/data/docker/ollama/start-ollama-offline.sh), [compose.yml](../../python-package/src/loaf/data/compose.yml) | Image update | 2 | 3 | **6** |

## Upstream history

### D5 Open WebUI stored settings

**History:** Open WebUI 0.13.5, the release after loaf's 0.13.4, renames `terminal_server.connections` to
`machines.connections` at startup. loaf then no longer finds the row and reports no error: a changed terminal key does
not reach WebUI, and a restore without the terminal server keeps its connection. In June 2026 the whole `config` table
changed to one row per setting. [Open WebUI 0.13.5](https://github.com/open-webui/open-webui/releases/tag/v0.13.5)

**Checked:** the rename is in 0.13.5's `config.py`. The other ten setting names that were looked up are unchanged.

### D6 Internal networks

**History:** the meaning of these options changed in most major releases:

| Engine | Change |
| --- | --- |
| 25.0 | Containers on internal networks lose their default route; a regression cut traffic inside them |
| 25.0.5, 26.0 | Host access to internal networks restored; external DNS blocked |
| 28.0 | `isolated` mode added; unpublished ports blocked from outside; no gateway address reserved with `inhibit_ipv4` |
| 29.0 | Firewall rules rewritten; without the userland proxy, containers reach ports that other networks publish; experimental nftables |

loaf already switches between `inhibit_ipv4` and `isolated` at Engine 28. `mcpo-control` always uses `inhibit_ipv4`.
[Engine 25.0](https://docs.docker.com/engine/release-notes/25.0/) ·
[Engine 28](https://docs.docker.com/engine/release-notes/28/) ·
[Engine 29](https://docs.docker.com/engine/release-notes/29/)

### D7 Open WebUI source patches

Resolved on 2026-12-10: the Open WebUI image no longer patches upstream source. The login patch went with the
shared login service, and the inference patch with vLLM chat serving.

### D11 Open WebUI environment settings

Open WebUI ignores a setting whose name it no longer knows. For `ENABLE_ADMIN_CHAT_ACCESS`, `ENABLE_ADMIN_EXPORT` and
`ENABLE_PASSWORD_AUTH`, the default could then open access without an error.

**History:** 0.13.4 removed `ENABLE_DIRECT_CONNECTIONS` and `ENABLE_DIRECT_INTEGRATIONS`. 0.13.5 renames the terminal
settings and still accepts the old names.
[Open WebUI 0.13.4](https://github.com/open-webui/open-webui/releases/tag/v0.13.4)

**Checked:** nine privacy, sign-in and feature settings still exist in 0.13.5.

### D16 Open WebUI tables

The terminal server reads chat owners and accounts directly from WebUI's database, and deletes the folders of accounts
that are gone. It removes nothing while the account list is empty or unreadable.

**History:** 0.13.5 moves chat messages to their own table and cannot go back to the old format. The columns of `chat`
and `function` that loaf uses are unchanged.
[Open WebUI 0.13.5](https://github.com/open-webui/open-webui/releases/tag/v0.13.5)

### D17 Open Terminal internals

The runner replaces Open Terminal's function `create_runner` to enforce `command_seconds`. If Open Terminal starts
commands another way, the limit ends without an error.

**History:** 49 releases in November 2026. Since 0.14.3, multi-user mode rejects requests without a user ID. loaf pins
0.17.20 by digest. [Open Terminal releases](https://github.com/open-webui/open-terminal/releases)

**Checked:** `create_runner`, `config.init` and the used API paths still exist in 0.18.9.

### D20 Ollama model store

`import-models.py` finds a model's GGUF in the `FROM` line of `ollama show --modelfile` and replays saved Modelfiles
with `ollama create`. Backups expect `manifests-v2/HOST/NAMESPACE/MODEL/TAG` links to `blobs/sha256-…` and regular
files under `manifests/`; restore refuses any other member. Readiness only checks that the folders and a blob exist.

**History:** Ollama ships an unwired `MigrateManifestLinks` that would move `manifests` entries into `manifests-v2`
as links under another host name; wiring it requires a backup format change. `manifest/paths.go` is unchanged in
0.40.21. [paths.go](https://github.com/ollama/ollama/blob/v0.40.18/manifest/paths.go)

### D21 Ollama environment

Ollama ignores a variable it no longer knows. Without `OLLAMA_NOPRUNE` it may prune blobs; without
`OLLAMA_NO_CLOUD` offline isolation weakens. All four are read in 0.40.18's `envconfig/config.go`.

### D22 MS-SWIFT worker

The scripts pass a fixed set of `swift sft`, `infer` and `export` options, find the adapter in the undocumented
`swift/vN-DATE/checkpoint-N` layout, read `response` and `messages` from `--result_path`, and call the internal
`swift.model.model_meta.get_matched_model_meta`. These fail loudly. The model registry choosing another chat template
does not: training then uses it without an error. The converter now consists of `convert_hf_to_gguf.py` and a
`conversion/` package, which the Dockerfile copies.

**History:** 4.x renamed `swift.llm` to `swift.model` and `train_type` to `tuner_type`. 4.6.0 to 4.6.2 came within
two months. vLLM 0.35.0 moves to Python 3.14 and CUDA 13.2.1, which the hashed requirements refuse at build time.
[MS-SWIFT releases](https://github.com/modelscope/ms-swift/releases) ·
[vLLM 0.35.0](https://github.com/vllm-project/vllm/releases/tag/v0.35.0)

### D23 MS-SWIFT web UI

The UI has no sign-in and can run commands (GHSA-9g2v-fgfh-65rx), so the gate and the internal network are its only
barriers. The gate forwards HTTP and SSE without cookies or forwarded headers and refuses WebSocket upgrades;
Gradio 5.32.1 uses a WebSocket only for streaming inputs. The environment variable `WEBUI_SERVER` would override
`--server_name`.

**History:** MS-SWIFT requires `gradio<5.33`, while Gradio is at 6.33. GitHub lists advisories for 5.32.1, such as
GHSA-7hp7-4p35-3cx2 (cookie injection); the gate drops cookies, but exploitability was not tested.

### D24 OpenLIT

The gate hard-codes the seeded `user@openlit.io` and its hash, reads the Prisma `user` table from `/app/client` and
trusts `isInstanceAdmin` from `/api/auth/session`. Unknown paths need an administrator session, so it fails closed.
`start.sh` runs the image's entrypoint, which migrates and seeds. ClickHouse runs `clickhouse-init.sh` only on an
empty volume, so an upgrade that adds tables does not create them.

**Checked:** 2.2.0 is pinned and still the latest. Its seed keeps an existing password; `clickhouse-init.sh` matches
upstream's schema. [OpenLIT releases](https://github.com/openlit/openlit/releases)

### D25 Telemetry collector

`collector.py` writes `retry_on_failure`, `sending_queue`, the Prometheus reader syntax for its own metrics and `health_check` for
collector 0.166.0. It forwards only Open WebUI's chat traces; `insight.py` reads `otelcol_exporter_sent_spans` and `send_failed_spans` with or without `_total`.
OpenLIT's own OTLP receiver accepts spans without a key while `OTLP_REQUIRE_API_KEY` stays false by default; rejected
spans would show as delivery failures in `loaf status`.

**History:** the collector is 0.x with frequent breaking changes; 0.167.0 came out on 2026-12-09. OpenLIT 2.1 replaced
its bundled collector with its own receiver.

### D26 MCPO and SearXNG

MCPO 0.0.21 introduced `MCPO_API_KEY` and per-server `cwd`. With an older MCPO, `--strict-auth` without a key only
warns and leaves the API open; the hash pins prevent that downgrade. SearXNG reads `use_default_settings`,
`server.limiter`, `server.image_proxy` and `search.formats`, refuses the default secret key, and starts through
`/usr/local/searxng/entrypoint.sh` with granian on port 8080. Its rolling date tags replaced uWSGI and the Debian
layout within the last two years.

## Scope of the checks

Checked on 2026-12-06 with Engine 26.1.5 and Compose 2.26.1 on the WSL2 development host, and with Engine 29.10.1,
Compose 5.8.0 and Buildx 0.39.1 in a disposable nested daemon. Upstream history comes from release notes, source code
and pull requests. The test containers and networks and the nested Docker image were removed; the `loaf` deployment
was not changed.
D20 to D26 come from the source at the pinned tags, release notes and `otelcol components` in the local collector image
on 2026-12-10; the MS-SWIFT web UI and the worker image were not run for this.
