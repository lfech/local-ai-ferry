# Architecture

[Project overview](../../README.md) · [Commands](cli-help.md) · [Configuration](configuration.md) ·
[Requirements](../specification/requirements.md)

Local AI Ferry (`loaf`) prepares, serves and transfers local AI models on connected and disconnected Debian hosts.
Ollama serves GGUF chat models to Open WebUI; optional services add chat terminals, tools, web search, insight and
model research.

```mermaid
flowchart LR
  USER[User] -->|127.0.0.1:3000| WEBUI[Open WebUI]
  WEBUI ---> OLLAMA[Ollama]
  WEBUI -.-> TERM[Terminal server] -.-> CHATS[Chat containers]
  WEBUI -.-> MCPO[MCPO tools]
  WEBUI -.-> SEARX[SearXNG] -.-> WEB((Internet))
  WEBUI -. traces .-> COLL[Telemetry collector] -.-> OPENLIT[OpenLIT]
  RES[Researcher] -->|loopback| GATE[Sign-in gate] --> LUNTU[Luntu: train, evaluate]
  LUNTU -->|typed jobs| RUNNER[Runner] -->|fixed templates| TRAIN[MS-SWIFT workers]
  CLI -. research measure .-> OLLAMA
  CLI[loaf CLI] -->|Docker Compose| WEBUI
  CLI -->|export| OLLAMA
```

## Deployment

- **Hosts:** native Debian and Debian in WSL2 with Docker Engine and Compose 2.26.1 or newer.
- **Channels:** one launcher in three forms: the source checkout, the standalone Linux amd64 executable (carries its
  own Python) and the Debian package (system deployment, settings in `/etc/loaf`, data in `/var/lib/loaf`).
- **Projects:** a project holds only settings and data; every channel runs Compose with its own deployment files.
  `loaf` uses the current directory, then the project of the activated virtualenv; `--project-dir`, `--config-dir` and `--system` select another.
- **Settings:** Luntu's settings database holds user settings, seeded on first start from packaged `luntu.ini`, then
  from the highest present layer alone: the project's config directory, else `/etc/loaf`. The internal `cli.ini` holds
  file-only bootstrap settings. Exported `OLLAMA_IMAGE`, `OLLAMA_MODE`, `OPEN_WEBUI_IMAGE`, `OLLAMA_CONTEXT_LENGTH`, `OLLAMA_STARTUP_TIMEOUT`
  and `CUDA_VISIBLE_DEVICES` override them; a project `.env` counts only with `[launcher] docker_env_enable = true`.
- **Namespace:** every Docker resource starts with the namespace, `loaf` or `loaf-NAME` (`--namespace`). Images are
  `loaf/<name>`, tagged `latest` or the namespace.

- **Secrets:** generated on first start and kept in the settings database, encrypted once an administrator confirms
  the Luntu password. Each service mounts only the folder with its own values. [Secrets](configuration.md#secrets)

[Installation](installation.md) · [Settings layers](configuration.md#project-configuration) ·
[Separate namespaces](launcher.md#run-a-separate-namespace)

## Launcher

1. `loaf setup` prepares the host in parts (`all` by default); `--force` replaces only named parts.
2. `loaf download` fetches pinned models and packages on a connected host; `loaf build` builds the local images.
3. `loaf run offline | online` starts serving with every enabled optional service in one Compose `up`;
   `loaf stop` and `loaf restart` stop or recreate it.
4. `loaf export` and `loaf import` move everything to a disconnected host.

- A per-directory lock (group `docker`, mode 0660) serializes Compose changes and transfers.
- Plans validate the Compose configuration first and stop at the first failure; `--dry-run` only describes them.
- Startup uses local images only (`--no-build --pull never`); each service has `scale: 1`.
- Each step prints one status line, `Description: [state]`, with the states `ok`, `kept`, `skip`, `warn`, `fail`,
  `error` and `abort`. Output goes to a log; a failure shows its last lines indented as `  | `, then
  `Full output: PATH`. `-v` streams the output, `-vv` also prints every external command.

[Command reference](cli-help.md) · [Launcher](launcher.md)

## Serving profiles and networks

| Profile | Services | Networks |
| --- | --- | --- |
| `download` | `ollama-download` | Outbound `download` bridge |
| `online` | `ollama-connected`, `open-webui-online` | Outbound `connected` bridge |
| `offline` | `ollama-offline`, `open-webui` | Internal `inference`; WebUI also on `web` |
| `terminal` | `terminal-server`, `terminal-server-proxy` | Internal `terminal-control`; the proxy has no network |
| `mcpo` | `mcpo` | Internal `mcpo-control` |
| `web-search` | `searxng` | Internal `search-control`, outbound `web` |
| `insight` | Telemetry collector, OpenLIT | Internal, dashboards on loopback |
| `luntu` | `luntu-gate`, `luntu-ui` (Luntu), `luntu-guard`, `luntu-runner`, and the proxies of the last two | Gate on loopback; Luntu internal only; the guard and the runner reach Docker through their proxies, which have no network; workers join the internal `research-llm` network to Ollama |

- Open WebUI is the only service published by default, at `127.0.0.1:3000`. It reaches only Ollama as model server,
  at `http://ollama-offline:11434` in both modes.
- The offline profile disables Ollama cloud features and WebUI downloads; both profiles opt out of telemetry.
  Physical disconnection is what isolates a host: [what offline means](threat-model.md#what-offline-means).
- **Docker access:** only three small proxies mount the host's Docker socket: `luntu-guard-proxy`, `luntu-runner-proxy`
  and `terminal-server-proxy`. Each serves one client through a socket in a volume that only the two share, has no
  network, and refuses every call that its client does not need. Only the host's `loaf` creates or changes the guard's
  proxy. [Threat model](threat-model.md)
- Switching profiles stops the competing profile first; serving restarts with Docker unless loaf stopped it.

## Models and inference

```mermaid
flowchart LR
  INI[models.ini] -->|loaf download: Hugging Face, pinned| HOST[Host files]
  INI -->|loaf model import: local paths| HOST
  HOST -->|ollama create, no network| OLL[(models: GGUF chat models)]
  HOST -->|copy with loaf-model.json| RM[(models-research: safetensors)]
  OLL --> OLLAMA[Ollama] --> WEBUI[Open WebUI]
```

- `[models.chat.<name>]` names one GGUF: `model_gguf = hf.co/OWNER/REPO:QUANT` with a 40-character
  `revision_gguf`, or a `path`. `[models.research.<name>]` names one safetensors folder the same way.
  Loaf never downloads an unpinned model.
- The startup wrapper replays saved Modelfiles from `/ollama/config`; an import failure blocks readiness.
  Ollama defaults to a 16,384-token context.
- **GPU:** NVIDIA by default (CUDA 13 needs driver 580+, CUDA 12 needs 550+). `--cpu` adds `compose.cpu.yml`.
  `[images] ollama_mode = rocm` (experimental) maps `/dev/kfd` and `/dev/dri`, or `/dev/dxg` in WSL2, and fails
  unless Ollama discovers a ROCm device. Vulkan is not implemented. The driver's compiled CUDA kernels stay in
  `cache/cuda/` of the `models` volume, in no archive. [GPU kernel cache](configuration.md#gpu-kernel-cache)

[Models](models.md) · [CPU serving](launcher.md#serve-on-cpu) ·
[Ollama build selection](configuration.md#select-an-ollama-build-recipe)

## Chat tools

- **Terminal server** (`[open_terminal] enabled`): a provisioner gives each chat its own container on its own
  internal bridge, with `/home/user` per account in one user volume and `/home/chat` per chat. Open WebUI connects
  with a bearer key. `network = isolated | host | local` decides the route out; limits bound containers per host and
  account. Deleted chats and accounts lose their containers in the next sweep. [Terminal server](terminal-server.md)
- **MCPO** (`[mcpo] enabled`): pinned tools, prepared and probed in disposable containers, mounted read-only.
  [MCPO](mcpo.md)
- **Web search** (`[searxng]`): a pinned SearXNG that only Open WebUI reaches. [Web search](web-search.md)

## Insight

- The telemetry collector forwards Open WebUI's chat traces to OpenLIT, which keeps them in ClickHouse.
- `[openlit] enabled` starts OpenLIT with serving; `loaf run insight` and `loaf stop insight` control it alone.
- OpenLIT has its own accounts; raw traces stay with its administrator. [Insight](insight.md)

## Research with MS-SWIFT

```mermaid
flowchart LR
  RES[Researcher] --> GATE[luntu-gate] --> LUNTU[Luntu: projects, datasets, training runs]
  LUNTU -->|typed jobs| RUNNER[luntu-runner] -->|fixed templates| TRAIN[MS-SWIFT training workers]
  TRAIN -->|checkpoint in ui/| EXPORT[loaf research export]
  EXPORT -->|import through the offline container, serving restarts| OLLAMA[Ollama]
  MEASURE[loaf research measure] -. research-llm: measure the export .-> OLLAMA
  WADM[Open WebUI administrator] -->|grants access| WEBUI[Open WebUI] --> OLLAMA
```

1. The researcher trains and evaluates a research model in Luntu. Luntu's runner starts the MS-SWIFT workers from fixed templates.
2. The loaf administrator runs `loaf research export CHECKPOINT --as NAME`: a network-disabled worker merges the
   adapter into the research model's own safetensors, converts and quantizes to GGUF, and registers it with Ollama.
   The serving profile stops for the import and starts again afterwards; Luntu keeps running.
3. The loaf administrator runs `loaf research measure EXPORT --dataset FILE`: the pinned EvalScope in a worker on the
   internal `research-llm` network measures the chat model through Ollama with the checkpoint evaluation's dataset
   format and metrics, because quantization changes the model.
4. The Open WebUI administrator grants users access; until then only administrators see the model.

- Luntu runs no commands and has no route out and no Docker socket; the runner reaches Docker through its own
  socket proxy `luntu-runner-proxy` (no network), which forwards only the runner's Docker calls and refuses containers
  outside the worker template; the runner starts typed jobs only, plus short-lived Hugging Face metadata probes on the online network for the Models page download picker, and the command guard starts a short-lived online worker for chat model downloads and default model restore while it has no route out itself. Luntu writes only `ui/` of the training volume. A sign-in gate on loopback admits accounts from
  `loaf research ui-account` and adds a signed actor token (account and permissions) to every forwarded request; the
  command guard and the runner verify it with the actor key, check the account and permissions themselves, confine host
  paths to the configured sources and backup folders, and keep an audit trail.
- Chat and training share the GPU without a split; schedule heavy training apart from chat use.
- A stop or restart of serving leaves a running Luntu alone; `loaf stop luntu` stops it.

[Research](../luntu/research.md)

## Storage

| Volume | Contents | Used by |
| --- | --- | --- |
| `models` | GGUF chat models, saved Modelfiles | Ollama, model import, research export |
| `chats` | Accounts, chats, settings | Open WebUI; terminal server read-only |
| `terminals` | Account folders | Chat containers |
| `tools` | Tools, state, bearer key | MCPO |
| `models-research` | Safetensors models with `loaf-model.json` | Luntu and export, read-only |
| `research-datasets` | `accounts/`, `hub/`: Luntu's processed datasets | Luntu, training workers read-only |
| `models-training` | `ui/` runs and checkpoints, exports with manifests | Luntu (`ui/` only), export |
| `luntu` | Luntu's settings database, the services' secret folders and the ledger of projects, datasets and runs | Luntu; each service its own secret folder |
| `telemetry`, `telemetry-dashboard` | Traces, dashboards | OpenLIT |

## Export and import

- `loaf export` writes `YYYYMMDD-HHMM_local-ai-ferry/` with one gzip tar and the standalone launcher. The first member,
  `loaf.json`, lists every member with size and SHA-256; export prints the archive's SHA-256 for comparison over
  another channel. Before it changes anything, export and import show a table of each part and ask for confirmation.
- Types: `source`, `config`, `installers`, `datasets-sources`, `images`, `models`, `models-research`, `datasets-hub`, `datasets-own`,
  `chats`, `terminals`, `tools`, `models-training`, `accounts`, `projects`, `secrets` (only encrypted), `telemetry`; aliases
  `transfer`, `local`, `backup`, `project` and `volumes`.
- Import checks every member before any change, adds models and downloads to what is there, refuses other volumes in use or holding data, and applies types in a
  fixed order. It reads from a pipe, so an export can come over `ssh`.
- All Docker work runs in disposable, network-disabled containers; a prepared host imports and starts offline.

[Export and import](transfer.md)
