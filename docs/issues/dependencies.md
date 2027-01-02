# Upstream Docker dependencies

[Active issues](issues.md) · [Resolutions](resolutions.md) · [Development workflow](../specification/development.md)

Behavior of Docker and of the upstream images that loaf relies on and does not control, as of 2026-12-06, D20 to D26 as of 2026-12-10, D22 and D27 to D30 as of 2026-12-12, and D17, D24 and D25 extended on 2026-12-12, on the
`llm-research` working tree. The author deferred these findings. Nothing here is scheduled until the author moves it
to the [active issues](issues.md). The shipped defaults in `[images]` are pinned and tested; users may choose any version or tag of every upstream base image (`<name>_image`, with an optional `<name>_image_hash` digest), and such a choice is not covered by those tests. Until the findings are scheduled, the shipped pins keep the findings that an image update triggers from
appearing. [Pinned images](../loaf/configuration.md#pin-image-versions)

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
| [D22](#d22-ms-swift-worker) | MS-SWIFT's checkpoint layout, `args.json` keys and `swift export` merge options; EvalScope's `EvalType.SERVICE`; the llama.cpp converter and `llama-quantize` | [export.py](../../python-package/src/loaf/data/docker/swift/export.py), [swift_common.py](../../python-package/src/loaf/data/docker/swift/swift_common.py) | Image update | 3 | 3 | **9** |
| [D23](#d23-ms-swift-command-line) | MS-SWIFT's `pt` and `sft` argument dataclasses, and the metric line that its training log prints | [schema.py](../../python-package/src/loaf/data/docker/swift/schema.py), [metrics.py](../../python-package/src/loaf/data/docker/luntu/luntu/metrics.py), [runner.py](../../python-package/src/loaf/data/docker/luntu/luntu/runner.py) | Image update | 3 | 4 | **12** |
| [D24](#d24-openlit) | OpenLIT's sign-in routes, seeded account, `user` table, entrypoint and ClickHouse schema | [gate.js](../../python-package/src/loaf/data/docker/insight-openlit-app/gate.js), [start.sh](../../python-package/src/loaf/data/docker/insight-openlit-app/start.sh), [clickhouse-init.sql](../../python-package/src/loaf/data/docker/insight-openlit/clickhouse-init.sql) | Image update | 4 | 3 | **12** |
| [D25](#d25-telemetry-collector) | The collector's configuration keys and metric names; OpenLIT accepts OTLP without a key | [collector.py](../../python-package/src/loaf/data/docker/telemetry/collector.py), [insight.py](../../python-package/src/loaf/insight.py) | Image update | 3 | 3 | **9** |
| [D26](#d26-mcpo-and-searxng) | MCPO's flags and `MCPO_API_KEY`; SearXNG's settings and entrypoint | [runtime.py](../../python-package/src/loaf/data/docker/mcpo/runtime.py), [settings.yml](../../python-package/src/loaf/data/docker/searxng/settings.yml) | Image update | 3 | 3 | **9** |
| [D21](#d21-ollama-environment) | Ollama still reads `OLLAMA_MODELS`, `OLLAMA_NOPRUNE`, `OLLAMA_NO_CLOUD` and `OLLAMA_CONTEXT_LENGTH` | [Dockerfile](../../python-package/src/loaf/data/docker/ollama/Dockerfile), [start-ollama-offline.sh](../../python-package/src/loaf/data/docker/ollama/start-ollama-offline.sh), [compose.yml](../../python-package/src/loaf/data/compose.yml) | Image update | 2 | 3 | **6** |
| [D31](#d31-luntu-frontend-build) | SvelteKit 3.5.3, Svelte 5.61.1, Vite 8.4.4 and TypeScript 6.0.3 build Luntu's frontend in a pinned Node image, with the packages fetched from npm at build time | [package.json](../../python-package/src/loaf/data/docker/luntu/web/package.json), [Dockerfile](../../python-package/src/loaf/data/docker/luntu/Dockerfile) | Image update | | | |
| [D27](#d27-vllm-base-image) | The vLLM image has `python3`, the MS-SWIFT packages it does not ship and its own torch and transformers, with the entrypoint cleared by loaf | [Dockerfile](../../python-package/src/loaf/data/docker/swift/Dockerfile), [requirements.txt](../../python-package/src/loaf/data/docker/swift/requirements.txt), [compose.yml](../../python-package/src/loaf/data/compose.yml) | Image update | 4 | 3 | **12** |
| [D28](#d28-python-base-image) | The Python base has `python3` and `pip` installing into its system site-packages, Python 3.15 (3.14 for the MS-SWIFT worker, 3.13 for dataprep) and Debian `apt-get` | [mcpo Dockerfile](../../python-package/src/loaf/data/docker/mcpo/Dockerfile), [telemetry Dockerfile](../../python-package/src/loaf/data/docker/telemetry/Dockerfile), [swift Dockerfile](../../python-package/src/loaf/data/docker/swift/Dockerfile) | Image update | 3 | 3 | **9** |
| [D29](#d29-ollama-image-layout) | The Ollama image keeps `/usr/bin/ollama`, the libraries in `/usr/lib/ollama` and the `cuda_v12`, `cuda_v13` and `rocm*` folders where loaf copies them | [Dockerfile](../../python-package/src/loaf/data/docker/ollama/Dockerfile), [acceleration.py](../../python-package/src/loaf/acceleration.py) | Image update | 3 | 4 | **12** |
| [D30](#d30-open-webui-image-layout) | Open WebUI's image has `python3`, its backend at `/app/backend` with `start.sh` and `data/webui.db`, and packages in the interpreter's purelib | [Dockerfile](../../python-package/src/loaf/data/docker/open-webui/Dockerfile), [start-webui.py](../../python-package/src/loaf/data/docker/open-webui/start-webui.py) | Image update | 3 | 4 | **12** |
| [D32](#d32-dataprep-image) | The optional `loaf/dataprep` image (`[luntu] prepare`): Docling 2.159.1 with its baked models and LibreOffice, Data-Juicer 1.6.5 (second venv), gitleaks 8.30.1; releases and Python base configurable | [Dockerfile](../../python-package/src/loaf/data/docker/dataprep/Dockerfile) | Image update | 3 | 2 | 6 |

## Upstream history

### D5 Open WebUI stored settings

**History:** Open WebUI 0.13.5, the release after loaf's 0.13.4, renames `terminal_server.connections` to
`machines.connections` at startup. loaf then no longer finds the row and reports no error: a changed terminal key does
not reach WebUI, and a restore without the terminal server keeps its connection. In June 2026 the whole `config` table
changed to one row per setting. [Open WebUI 0.13.5](https://github.com/open-webui/open-webui/releases/tag/v0.13.5)

**Checked:** loaf uses `machines.connections` since v0.17.0, with Open WebUI 0.14.3; an import removes the terminal key from both
names. Ten other setting names are unchanged.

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

0.14 removed the switch for background subagents and added Tether and Runtimes, which loaf turns off with `ENABLE_TETHER` and
`ENABLE_RUNTIMES`.

**Checked:** the privacy, sign-in and feature settings still exist in 0.14.3.

### D16 Open WebUI tables

The terminal server reads chat owners and accounts directly from WebUI's database, and deletes the folders of accounts
that are gone. It removes nothing while the account list is empty or unreadable.

**History:** 0.13.5 moves chat messages to their own table and cannot go back to the old format. The columns of `chat`
and `function` that loaf uses are unchanged.
[Open WebUI 0.13.5](https://github.com/open-webui/open-webui/releases/tag/v0.13.5)

### D17 Open Terminal internals

The runner replaces Open Terminal's function `create_runner` to enforce `command_seconds`. If Open Terminal starts
commands another way, the limit ends without an error. The [terminal Dockerfile](../../python-package/src/loaf/data/docker/terminal-server/Dockerfile) also assumes the base's apt-based package layout, a `python` on the path that imports `open_terminal.main` for the metadata step, and the `/home/user` and `/home/chat` folders. Its base is `[images] terminal_server_image`.

**History:** 49 releases in November 2026. Since 0.14.3, multi-user mode rejects requests without a user ID. loaf pins
0.19.5 by digest. [Open Terminal releases](https://github.com/open-webui/open-terminal/releases)

**Checked:** `create_runner` (`open_terminal.utils.runner`, used through `open_terminal.main`) and `config.init` still exist in 0.19.5 (2027-01-01); a runner's `kill` is a coroutine there, and the two user-terminal tools became `manage_terminal`.

### D20 Ollama model store

`import-models.py` finds a model's GGUF in the `FROM` line of `ollama show --modelfile` and replays saved Modelfiles
with `ollama create`. Backups expect `manifests-v2/HOST/NAMESPACE/MODEL/TAG` links to `blobs/sha256-…` and regular
files under `manifests/`; restore refuses any other member. Readiness only checks that the folders and a blob exist.
Research reads the store without a separate compare container. `loaf research export`
registers its GGUF with the running Ollama's `ollama create`, and its existence check and `loaf research list` ask the
running Ollama's CLI; only without a running Ollama do they read `manifests*/` and the saved Modelfiles in the volume.

**History:** Ollama ships an unwired `MigrateManifestLinks` that would move `manifests` entries into `manifests-v2`
as links under another host name; wiring it requires a backup format change. `manifest/paths.go` is unchanged from 0.40.18 to
0.40.26 (2027-01-01). [paths.go](https://github.com/ollama/ollama/blob/v0.40.26/manifest/paths.go)

### D21 Ollama environment

Ollama ignores a variable it no longer knows. Without `OLLAMA_NOPRUNE` it may prune blobs; without
`OLLAMA_NO_CLOUD` offline isolation weakens. All four are read in 0.40.26's `envconfig/config.go` (checked 2027-01-01).

### D22 MS-SWIFT worker

loaf only exports checkpoints that MS-SWIFT training wrote. `export.py` relies on the undocumented
`checkpoint-N` folder below `ui/` (Luntu's runs are `luntu/ACCOUNT/PROJECT/RUN/checkpoint-N`), with a `trainer_state.json`, on `args.json` keeping `model`, `model_type`, `template`, `tuner_type`
(earlier `train_type`) and `external_plugins`, on `adapter_config.json` and `adapter_model.safetensors` for LoRA, and
on `swift export --merge_lora true --load_args false` with `--model`, `--model_type`, `--template` and `--adapters`.
These fail loudly. A template that the registry resolves differently than in training does not: the GGUF then carries
it without an error. The converter consists of `convert_hf_to_gguf.py` and a `conversion/` package, which the
Dockerfile copies. `loaf research measure` uses EvalScope 1.10.0, the last release with the `EvalType.SERVICE`
that MS-SWIFT 4.6.2 uses; `swift eval` itself needs `opencompass` and is not used.

**History:** 4.x renamed `swift.llm` to `swift.model` and `train_type` to `tuner_type`. 4.6.0 to 4.6.2 came within
two months. On 2027-01-01 the worker was locked again for vLLM 0.36.0, which moved to Python 3.14 and CUDA 13.2.1: all
three targets run Python 3.14 with transformers 5.27.0, the release of the vLLM image, although MS-SWIFT 4.6.2 declares
`transformers<5.27.0`; `test_docker_swift` trains, evaluates, exports and measures with it. editdistance 0.8.1, which
EvalScope needs, has no CPython 3.14 wheel and is built from source.
[MS-SWIFT releases](https://github.com/modelscope/ms-swift/releases) ·
[vLLM 0.36.0](https://github.com/vllm-project/vllm/releases/tag/v0.36.0)

### D23 MS-SWIFT command line

Luntu's runner starts `swift pt` and `swift sft` in the worker image with arguments that come from fixed templates and from the
settings form. Two parts depend on MS-SWIFT's text. [schema.py](../../python-package/src/loaf/data/docker/swift/schema.py) imports the `PretrainArguments` and
`SftArguments` dataclasses and dumps the name, type, default, choices and help of every field as JSON; the runner builds the
Advanced form from that. [metrics.py](../../python-package/src/loaf/data/docker/luntu/luntu/metrics.py) matches the dict that MS-SWIFT prints per logging step
(`'global_step/max_steps'` with string values) and reads `loss`, `lr`, `epoch` and the `eval_*` values for the run view and
the Evaluate stage. [jobs.py](../../python-package/src/loaf/data/docker/luntu/luntu/jobs.py) refuses some fields by name (`REFUSED`, `REFUSED_PREFIXES`), so an
upstream field that loads plugins or reaches the network is refused only once its name is listed there.

**History:** the pins are MS-SWIFT 4.6.2, since 2027-01-01 with transformers 5.27.0 (beyond MS-SWIFT's declared
`transformers<5.27.0`). Nothing at build time compares the form, the metrics or the refused list with MS-SWIFT; check
the Advanced form and a run's loss chart after an MS-SWIFT or transformers update.

### D24 OpenLIT

The gate hard-codes the seeded `user@openlit.io` and its hash, reads the Prisma `user` table from `/app/client` and
trusts `isInstanceAdmin` from `/api/auth/session`. Unknown paths need an administrator session, so it fails closed.
`start.sh` runs the image's entrypoint, which migrates and seeds. ClickHouse runs `clickhouse-init.sql` only on an
empty volume, so an upgrade that adds tables does not create them. The ClickHouse recipe places its settings in
`/etc/clickhouse-server/config.d/` and its schema in `/docker-entrypoint-initdb.d/`. Since 26.12 the image has no
shell: its `clickhouse docker-init` entrypoint runs `.sql` files only, the health check and tests use `clickhouse local`,
and the server refuses unknown settings such as OpenLIT's former `system_log` block. Base keys: `[images] openlit_image` and `openlit_clickhouse_image`.

**Checked:** 2.3.0 is pinned. Its seed keeps an existing password; `clickhouse-init.sql` matches
upstream's schema. [OpenLIT releases](https://github.com/openlit/openlit/releases)

**Patched** (author approval, 2026-12-28; Node 26 and `libatomic1`, which Node 26 links, 2027-01-01): the recipe replaces what has critical findings with a fix. Node.js 20 becomes 26.15.1
from the pinned Node image, and OpenLIT's OTLP receiver is built from the source of the release (commit `572d2371`) with brotli
1.2.7 and x/net 0.60.0 on the pinned Go image. Both apply only to OpenLIT 2.3.0; another `openlit_image` keeps its own. Debian's
`libgnutls30` and `perl-base` are upgraded, and npm, corepack and yarn, which nothing uses, are removed. Next.js 14 has no fixed
release, so the gate serves OpenLIT's own images directly and refuses every request to the image optimizer, where two of its three
findings are; the third concerns Windows servers. An update of OpenLIT needs a new commit in the recipe, or no patch at all.

### D25 Telemetry collector

`collector.py` writes `retry_on_failure`, `sending_queue`, the Prometheus reader syntax for its own metrics and `health_check` for
collector 0.167.0. It forwards only Open WebUI's chat traces; `insight.py` reads `otelcol_exporter_sent_spans` and `send_failed_spans` with or without `_total`.
OpenLIT's own OTLP receiver accepts spans without a key while `OTLP_REQUIRE_API_KEY` stays false by default; rejected
spans would show as delivery failures in `loaf status`. The [telemetry Dockerfile](../../python-package/src/loaf/data/docker/telemetry/Dockerfile) copies the collector binary from `/otelcol` of the collector image to `/usr/local/bin/otelcol`, the path that `collector.py` starts; it runs on the [Python base](#d28-python-base-image). The collector image is `[images] telemetry_image` and `telemetry_image_hash` (shipped 0.167.0 with its digest, passed as the `TELEMETRY_IMAGE` build argument): another 0.x release is tested only through the metric names and configuration keys above, so a pin to it carries that risk.

**History:** the collector is 0.x with frequent breaking changes; 0.167.0 came out on 2026-12-09. OpenLIT 2.1 replaced
its bundled collector with its own receiver.

### D26 MCPO and SearXNG

MCPO 0.0.21 introduced `MCPO_API_KEY` and per-server `cwd`. With an older MCPO, `--strict-auth` without a key only
warns and leaves the API open; the hash pins prevent that downgrade. SearXNG reads `use_default_settings`,
`server.limiter`, `server.image_proxy` and `search.formats`, refuses the default secret key, and starts through
`/usr/local/searxng/entrypoint.sh` with granian on port 8080. Its rolling date tags replaced uWSGI and the Debian
layout within the last two years.

**Patched** (author approval, 2026-12-28): the pinned SearXNG image has Python 3.14.8. `patch_python.py` replaces it with 3.14.11 of
[python-build-standalone](https://github.com/astral-sh/python-build-standalone), checked against a pinned SHA-256. An image with
Python 3.14.10 or later, or with another release line, keeps its own. Remove the patch when the pinned image has a fixed Python.

`[images] mcpo_version` selects the MCPO release (shipped 0.0.21, built from the hash lock in [requirements.txt](../../python-package/src/loaf/data/docker/mcpo/requirements.txt)). Another version is locked online by the `relock` stage of the [MCPO Dockerfile](../../python-package/src/loaf/data/docker/mcpo/Dockerfile) (`uv pip compile --generate-hashes` on the pinned Python and uv images) into `mcpo.lock` in the settings folder, and builds with `--require-hashes`. Versions before 0.0.21 lack `MCPO_API_KEY` and `cwd`, so `runtime.py` may refuse or run them open; loaf does not check this for a chosen version.

### D27 vLLM base image

The `cuda` research worker's target `loaf-swift-cuda` starts `FROM ${VLLM_IMAGE}`, which [compose.yml](../../python-package/src/loaf/data/compose.yml) fills from `[images] vllm_image` and `vllm_image_hash` (shipped: `vllm/vllm-openai:v0.36.0` with its digest). `swift_image` is the Python base of the `cpu` and `cuda-slim` targets ([D28](#d28-python-base-image)). The target keeps the base's entrypoint cleared (`ENTRYPOINT []`) and installs [requirements.txt](../../python-package/src/loaf/data/docker/swift/requirements.txt) with `--no-deps --require-hashes` into the base's `python3`. It keeps the base's torch, NCCL, OpenTelemetry and transformers, and fails at build time unless `swift`, `peft`, `trl`, `datasets`, `aiohttp`, `evalscope.run` and `vllm_gguf_plugin` import; the Gradio web UI packages are not pinned because loaf uses the command line. It runs as uid 1000 with `HOME=/tmp`, and it owns `/runs` as 1000:1000.

**History:** the pins were resolved against v0.36.0 (Python 3.14.11 as `/usr/bin/python3`, torch 2.14.0+cu132,
transformers 5.27.0, numpy 2.4.6, huggingface_hub 2.6.0), so another base changes what the hashes must match; the image
now ships tomlkit itself. The image has gcc, which builds editdistance from source.
Layout changes in other vLLM tags were not checked for this entry.
[vLLM 0.36.0](https://github.com/vllm-project/vllm/releases/tag/v0.36.0)

### D28 Python base image

`python:3.15-slim-trixie` is the base of the MCPO, telemetry and Luntu images, which hard-code it in their Dockerfiles and have no `[images]` key for it. The default `[images] dataprep_image` stays on `python:3.13-slim-trixie` ([D32](#d32-dataprep-image): Data-Juicer 1.6.5 pins dill 0.3.8). The MS-SWIFT worker stays on `python:3.14-slim-trixie` (a hold in `scripts/upstream-holds.json`: vLLM 0.36.0 requires Python below 3.15): the `cpu` and `cuda-slim` base through `[images] swift_image` (the default in [config.py](../../python-package/src/loaf/config.py)), and the `cpu-wheels` and `nltk-data` stages of the [swift Dockerfile](../../python-package/src/loaf/data/docker/swift/Dockerfile) through `PYTHON_IMAGE`, which is not configurable. The recipes assume `python3` and `pip` on the path, installing into the system site-packages with no virtual environment, the Python line that the requirement headers were resolved for, and Debian trixie's `apt-get` for `gcc` and `libc6-dev` in `cpu-wheels`.

**History:** until 2027-01-01 every image used Python 3.12; the lines come from the requirement headers, not from upstream release notes. Only the tag and digest in `config.ini` were checked for this entry.

### D29 Ollama image layout

The cpu stage of the [Ollama Dockerfile](../../python-package/src/loaf/data/docker/ollama/Dockerfile) copies `/usr/bin/ollama`, `/usr/lib/ollama/lib*.so*`, `llama-server`, `llama-quantize` and the license and notice files from the upstream image. The `cuda12` and `cuda13` stages add `/usr/lib/ollama/cuda_v12` or `cuda_v13`. The `rocm` stage copies all of `/usr/lib/ollama` and needs the `-rocm` tag; [acceleration.py](../../python-package/src/loaf/acceleration.py) looks for `rocm*` folders in `/usr/lib/ollama` to detect the runtime. Each stage sets `LD_LIBRARY_PATH=/usr/lib/ollama` and runs `/usr/bin/ollama`, and the version guard receives that path as its argument. The `full` mode keeps the upstream userland, which the Dockerfile describes as Ubuntu, while the other modes run on Debian 13 slim; `apt-get install python3` runs on whichever base is chosen. The keys are `[images] ollama_image`, `ollama_image_hash` and `ollama_mode`; a `-rocm` tag in `ollama_image` selects the ROCm recipe whatever the mode.

**History:** the shipped tag is 0.40.18. Changes to the library layout in later Ollama releases were not checked for this entry.

### D30 Open WebUI image layout

The [Open WebUI Dockerfile](../../python-package/src/loaf/data/docker/open-webui/Dockerfile) sets `ENTRYPOINT` to `python3 /usr/local/lib/loaf/start-webui.py` with `CMD ["bash", "start.sh"]`. The start script replaces its own process with those arguments, so `start.sh` must resolve in the image's working directory, which the Dockerfile does not set. [mcpo_connections.py](../../python-package/src/loaf/data/docker/open-webui/mcpo_connections.py) opens `/app/backend/data/webui.db` by absolute path. The bytecode step compiles `/app/backend` and the purelib of the image's `python3`, so Open WebUI's packages must sit in that interpreter. The keys are `[images] webui_image` and `webui_image_hash`; the shipped tag is the `-slim` variant of 0.13.4.

**Checked:** the layout is unchanged in the shipped 0.14.3: the image builds, starts and passes the account, terminal and MCPO tests.

### D31 Luntu frontend build

Luntu's static frontend is built in the `web` stage of [Dockerfile](../../python-package/src/loaf/data/docker/luntu/Dockerfile) with `npm ci` and `npm run build`, on the
`node:26.15.1-trixie-slim` image pinned by digest that [docker/mcpo](../../python-package/src/loaf/data/docker/mcpo/Dockerfile) also uses. npm fetches the packages
from the registry at build time on a connected host; the Dockerfile says nothing is downloaded at run time. The versions are in
[package.json](../../python-package/src/loaf/data/docker/luntu/web/package.json): SvelteKit 3.5.3 (`@sveltejs/kit`, with `@sveltejs/adapter-static` 4.0.1), Svelte 5.61.1,
Vite 8.4.4 (with `@sveltejs/vite-plugin-svelte` 7.3.3) and TypeScript 6.0.3. A release that breaks `npm ci` or the build, such as a
new SvelteKit major version, needs a new pin.

### D32 Dataprep image

The [dataprep Dockerfile](../../python-package/src/loaf/data/docker/dataprep/Dockerfile) builds on `[images] dataprep_image` (shipped: the pinned `python:3.13-slim-trixie` digest,
D28, held on Python 3.13 in `scripts/upstream-holds.json` by author decision of 2027-01-01; the locks resolve for Python 3.13) and installs hash-locked requirements into two virtual environments: Docling 2.159.1 (MIT; PyTorch 2.16.0 CUDA wheels, BSD-style) in `/opt/docling`
and Py-Data-Juicer 1.6.5 (Apache-2.0; 1.6.4 breaks with jsonargparse 5, which 1.6.5 excludes) in `/opt/datajuicer`; its `dill` and `multiprocess` pins conflict with MS-SWIFT, so it never shares an
environment with `loaf/swift`. Data-Juicer pins `dill` 0.3.8, which fails on Python 3.14 and newer (`pickle`'s `_batch_setitems` takes `obj`
since 3.14; dill 0.4.1 follows), so the image holds Python 3.13 until a Data-Juicer release moves off dill 0.3.8. The static gitleaks 8.30.1 binary (MIT) is checked against its SHA-256; its default rules are pinned in `gitleaks.toml`
(gitleaks allowlists AWS's documented example key). LibreOffice (`libreoffice-core`, writer, calc, impress from Debian trixie, MPL-2.0) converts the
legacy Office formats and needs a passwd entry for the user, so the image creates `dataprep` with uid 1000. The Docling models (layout,
TableFormer, code/formula, picture classifier, RapidOCR; each under the licence of its Hugging Face repository, at the revisions Docling 2.159.1
pins) are downloaded at build time into `/opt/docling-models` (`DOCLING_ARTIFACTS_PATH`, `HF_HUB_OFFLINE=1`). Data-Juicer installs a missing optional
package at run time without an off switch, so its dependencies (ftfy, scipy) are pre-installed and the worker runs with `--network none`.
`emoji` and `wget` have no wheels: a `datajuicer-wheels` stage builds wheels of the whole Data-Juicer lock (`pip wheel --require-hashes`), and the final stage installs them offline from a bind mount, which leaves no layer. The image is about 10 GB.

`[images] docling_version`, `datajuicer_version` and `gitleaks_version` select the releases. The shipped ones build from the locks next to the Dockerfile ([requirements-docling.txt](../../python-package/src/loaf/data/docker/dataprep/requirements-docling.txt), [requirements-datajuicer.txt](../../python-package/src/loaf/data/docker/dataprep/requirements-datajuicer.txt), [gitleaks.lock](../../python-package/src/loaf/data/docker/dataprep/gitleaks.lock)). Another release is locked online by the `relock-docling`, `relock-datajuicer` and `relock-gitleaks` stages (`uv pip compile --generate-hashes` for `x86_64-manylinux_2_35` on the pinned uv image `ghcr.io/astral-sh/uv:0.14.0`, as for MCPO, D26; gitleaks: the `linux_x64` line of the release's `gitleaks_X_checksums.txt` on github.com) into `docling.lock`, `datajuicer.lock` and `gitleaks.lock` in the settings folder, which `packagelocks.py` hands to the build as the contexts `docling_lock` and `datajuicer_lock` and the build argument `GITLEAKS_SHA256`. Only the Docling and Data-Juicer lines of `docling.in` and `datajuicer.in` change; torch 2.16.0 stays held, so a Docling release that needs another torch fails to lock. The checksums file comes from the same host as the archive, so it proves integrity from the first lock on, not authenticity. A new Docling or Data-Juicer release can rename operators or
parameters; the build checks that every operator of `recipe.yaml` loads.

### D33 Development checks

[pyproject.toml](../../python-package/pyproject.toml) pins Ruff 0.17.8, mypy 2.5.0 (both MIT) and aiohttp 3.14.5 (Apache-2.0), whose types Luntu's checks use, in the dependency group `lint`. Only the `lint` job of
[verify.yml](../../.github/workflows/verify.yml) installs them; the wheel does not depend on them. The local
[vulnerability scan](../../scripts/vulnerability-scan.py) downloads Grype 0.124.0 (Apache-2.0) into `data/cache/` and checks it against a pinned SHA-256. Its
vulnerability database is current at every run and not pinned.

Checked against osv.dev on 2026-12-27: orjson 3.13.0 in the MS-SWIFT locks has a critical advisory without a fixed release (GHSA-x24x-6cph-g679);
aiohttp 3.11.16 in `tests/requirements.txt` has 13 high ones with a fix, in the test environment only.

First run of the workflow, 2026-12-28 for v0.16.0: the lock files have no critical finding with a fix. Critical findings with a
fix are in these upstream images:

| Image | Used for | Critical, with a fix |
| --- | --- | --- |
| `alpine/git:2.47.2` | Build stage of the MS-SWIFT worker that fetches llama.cpp | OpenSSL, GnuTLS, curl, zlib, brotli, Go libraries |
| `node:24.16.0-trixie-slim` | Build stage of Luntu's pages; Node.js stage of MCPO | Node.js (24.22.1), OpenSSL, glibc, Perl, tar |
| `open-webui:v0.13.4-slim` | Chat | authlib (1.9.0), PyJWT (2.14.0) |
| `openlit:2.2.0` | Insight | Next.js, Node.js, GnuTLS, Perl, tar, cross-spawn, Go libraries |
| `searxng:2026.12.1-6438ff578` | Web search | Python (3.14.10) |

For v0.17.0 the images were updated and scanned again with Grype on 2026-12-28:

| Image | Critical, with a fix | Before |
| --- | --- | --- |
| `alpine/git:2.56.1` | 0 | yes |
| `node:26.15.1-trixie-slim` | 0 | 13 |
| `open-webui:v0.14.3-slim` | 0 | 2 |
| `openlit:2.3.0` | 15 | 16 |
| `searxng:2026.12.26-34c191342` | 1: Python 3.14.8 (CVE-2026-115557) | 1 |
| `vllm-openai:v0.34.0` | 2: FFmpeg 8.1.1 in PyNvVideoCodec (CVE-2026-135736, CVE-2026-135743), fixed in 9.1 | not listed |

The vLLM image was scanned on 2026-12-29. Only the `cuda` variant of the research worker starts from it ([D27](#d27-vllm-base-image));
the default `cuda-slim` does not. It is not patched.

OpenLIT and SearXNG have no release without them, so loaf patches both images ([D24](#d24-openlit), [D26](#d26-mcpo-and-searxng)).
The built images, scanned on 2026-12-28: `loaf/searxng` has 0, and `loaf/insight-openlit` has 3, all in Next.js 14.2.35: two in the
image optimizer, which the gate closes, and one that concerns only Windows servers. The workflow scans the upstream images, so it
still reports the findings above.

A finding says that the image has the package, not that loaf reaches the faulty code; that was not examined.

## Scope of the checks

Checked on 2026-12-06 with Engine 26.1.5 and Compose 2.26.1 on the WSL2 development host, and with Engine 29.10.1,
Compose 5.8.0 and Buildx 0.39.1 in a disposable nested daemon. Upstream history comes from release notes, source code
and pull requests. The test containers and networks and the nested Docker image were removed; the `loaf` deployment
was not changed.
D20 to D26 come from the source at the pinned tags, release notes and `otelcol components` in the local collector image
on 2026-12-10; the MS-SWIFT worker image was not run for this.
