# Configuration

[Project overview](../README.md)

Run commands from the project directory unless a step says otherwise.

## Project configuration

The source checkout's [config/](../config/) provides the default settings,
model list and MCPO definition. The Python package data links to these files
in the checkout. `loaf package` embeds them in the build.
[Build with packaged defaults](releases.md#build-with-packaged-defaults)

Settings come in three layers. Later layers override individual keys of
earlier ones, so the project has the final say:

1. the packaged defaults,
2. the system settings, by default in `/etc/loaf/config.ini`,
3. the project's `config/config.ini`.

Only a project's `config.ini` can move the system layer with `[launcher]
system_config = PATH`. Set it blank to skip the system settings. The model
list comes from the highest layer that has `models.ini`: the project, then
`/etc/loaf`, then the packaged list. If that list has no model for vLLM, vLLM's
model comes from the next layer that has one. `--config-dir PATH` selects the project's
settings directory. `--project-dir PATH` selects its data directory. The
Debian launcher defaults to the installed system paths. See the
[deployment selection options](cli-help.md#global-options) for selecting a
local project. `loaf` validates every layer before Docker starts.
`loaf status` lists the settings files in use.

`loaf setup` creates the project's settings when they are missing and keeps
an existing file. `loaf setup config --force` replaces the files and prints
the paths to the previous copies in private system temporary directories.
The copies are named `config.ini.old` and `models.ini.old`. System temporary
file cleanup can remove them. Setup writes a
`config.ini` with every key commented out, so system settings and later packaged defaults stay in effect, and a copy
of the model list in effect, from `/etc/loaf` or else the packaged one. With
`--config-dir PATH`, setup writes both into that directory. A copied
`models.ini` keeps its selection when `/etc/loaf/models.ini` changes later. When
`/etc/loaf` has settings and the project uses the same namespace, both
operate the same Docker containers and volumes, which lets several
installation channels control one deployment. Set `[launcher] namespace` in
the project for a separate deployment. Tests replace the system directory with `LOAF_SYSTEM_CONFIG_DIR`.

A workspace without settings has no project configuration: run `loaf setup
config` to create it.

This example selects a separate deployment, a different model list and port,
and an external backup directory.

```ini
[launcher]
namespace = v2
models_file = model-examples/models.8gb.ini
wait_timeout = 600

[webui]
port = 3001

[transfer]
backup_dir = /media/transfer
```

Use bare values and put comments on separate lines. Paths are literal.
`wait_timeout = 0` waits for readiness without a limit.
For a relative `models_file`, `loaf` checks the override directory and then the
packaged configuration directory. Leave it blank to select `models.ini`.
Relative `backup_dir` paths start at the project directory. Relative CLI paths
start at the current directory.

`[transfer] backup_version_min` names the oldest archive format that restore
accepts. This release writes and reads format 3, so 3 is the only valid
value. Archives from earlier releases need the launcher in their backup
folder.

`[terminal_server]` configures the Open Terminal service. [Terminal server](terminal-server.md)

`[mcpo]` configures the tool server, its definition path, registry and backup
selection. [MCPO setup](mcpo.md)

`[web_search]` configures the SearXNG backend that gives Open WebUI keyless
web search, its confirmation or banner disclosure, and backup selection.
[Web search](web-search.md)

`[vllm]` configures vLLM, the main chat engine: its GPU, its share of the GPU's
memory and its adapters. `models.ini` selects its model.
[Serving and model selection](launcher.md#vllm)

`[images]` holds the pinned Docker base images for Ollama, Open WebUI, Open
Terminal, SearXNG and vLLM. [Pin image versions](#pin-image-versions)

Each setting's shipped value and the reason for it are listed in
[settings and shipped defaults](#settings-and-shipped-defaults).

[System deployment](installation.md#debian-package) ·
[Model selection syntax](launcher.md#select-models) ·
[Archive contents](transfer.md#archive-contents) ·
[Open WebUI settings](open-webui.md) ·
[Terminal server settings](terminal-server.md#workspace-policy)

### Debian package build settings

Set these values in `[package]` before running `loaf package debian`.
The build records them in the Debian package.

| Setting | Effect |
| --- | --- |
| `system_config_dir` | System INIs, MCPO definition and the default terminal server key. |
| `system_data_dir` | Backup folders, installer caches, test results and the deployment lock. |
| `system_create_test_repository` | Build and include the APT test repository under `dist/install-cache/deb/test-repository/` in the system data directory. |

Use separate, dedicated absolute directories with no spaces or dot
segments. To build the optional repository, first build the Open Terminal
image for the selected namespace and run the package build on a connected
host. To use the installed repository in chat workspaces, set
`[terminal_server] apt_repository_dir` to its installed path.

[Build with packaged defaults](releases.md#build-with-packaged-defaults) ·
[APT file repository test](terminal-server.md#apt-file-repository-test)

### Code signature checks

The Debian launcher and standalone executable use OpenSSL to check
their signed runtime files on each run. `[package] code_signature` selects
the check:

- `integrity` checks the files against the signed manifest with the public
  key that the installation carries. It finds damaged or partly changed
  files, but not an installation that someone signed anew with another key.
- `authentication` also requires that public key to have the SHA-256 in
  `code_signature_key_sha256`. Then only installations signed with the
  release's own key run.

`loaf setup signature-key` downloads the release's public key from
`code_signature_key_url`, prints its SHA-256, and writes both
`code_signature = authentication` and the hash into the deployment's
`config.ini`: `/etc/loaf/config.ini` for the system deployment, or the
project's. Compare the printed hash with the one the release's publisher
gives on another channel. Setup refuses a key that did not sign the running
installation, and replaces a different pinned key only with `--force`. On an
offline host, copy the key file and set `code_signature_key_url` to its
`file://` URL. Whoever builds and distributes loaf can point
`code_signature_key_url` at their own key. Only the system and project
`config.ini` decide these settings: the packaged defaults belong to the
checked installation.

A failed check warns and exits. Set `[package] code_signature_fail_allow =
true` in the deployment's `config.ini` to continue after a warning.
[Release signatures](releases.md#release-signatures)

### Select an Ollama build recipe

Set `[images] ollama_image` in `config/config.ini`, then run `loaf build`
on the connected preparation host. The packaged Compose project builds
the selected recipe for both the downloader and the inference backend.
An exported `OLLAMA_IMAGE` accepts the same values and takes precedence.

| `ollama_image` | Runtime |
| --- | --- |
| `loaf-ollama-cuda13` | CPU and CUDA 13. GPU serving requires NVIDIA driver 580 or newer and a working container runtime. |
| `loaf-ollama-cuda12` | CPU and CUDA 12 for NVIDIA drivers from 550 to 579. GPUs with compute capability 5.0 to 6.2 need driver 570 or newer. Debian 13's own driver package qualifies. |
| `loaf-ollama-cpu` | CPU only. Serve with `loaf run offline --cpu` or `loaf run online --cpu`. |
| `ollama/ollama:0.40.18` | Full upstream Ollama image with CUDA 12 and 13 and the same driver requirements. Other image references also work. |

The compact recipes copy runtime files from Ollama 0.40.18. The first
build can fetch the full upstream source image. The annotated sizes in
`config.ini` refer to the resulting images. `loaf upgrade` refreshes the
images used by the selected recipe.

[Overrides](#overrides) ·
[Ollama Dockerfile](../python-package/src/loaf/data/docker/ollama/Dockerfile) ·
[CUDA driver requirements](https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html) ·
[Ollama NVIDIA requirements](https://docs.ollama.com/gpu) ·
[Docker multi-stage builds](https://docs.docker.com/build/building/multi-stage/)

### Pin image versions

Keep every image in `[images]` pinned to a version, and preferably to its
digest, as in `NAME:TAG@sha256:DIGEST`. Tags such as `latest` move, and loaf
adapts to details of the upstream images that can change in any release. Change one
version at a time, and test it in a [separate namespace](launcher.md#run-a-separate-namespace)
before the deployment that people use.

These versions were tested together:

| Image | Version |
| --- | --- |
| Ollama | 0.40.18 |
| Open WebUI | 0.13.4 (slim) |
| Open Terminal | 0.17.20 (slim) |
| SearXNG | 2026.12.1-6438ff578 |
| vLLM | 0.34.0 with its GGUF plugin 0.0.5 |
| MCPO | 0.0.21 on Python 3.12, with Node 24.16.0 and uv 0.13.10 |
| Rauthy | 0.38.0 |
| OpenLIT | 2.2.0 |
| ClickHouse | 26.3.62.3 |
| OpenTelemetry Collector | 0.166.0 |

Ollama's store moves only to the same or a newer Ollama. A serving start, a
download or a restore with an older Ollama than the one that last used the
store fails before it changes any model.

### Overrides

- CLI options override the matching INI values. Use `--no-export` and
  `--no-import` to cancel configured transfer steps for one run. Backup
  still checks saved Modelfiles with either `export_models` setting. Use
  `--namespace=` to select the default namespace `loaf`.
- The four Compose variables `OLLAMA_IMAGE`, `OPEN_WEBUI_IMAGE`,
  `OLLAMA_CONTEXT_LENGTH`, and `OLLAMA_STARTUP_TIMEOUT` override the INI
  settings when they are exported in the shell. An empty value falls back to
  the INI setting.
- Compose ignores a `.env` file in the project directory, so no file beside
  the settings changes the deployment unnoticed. Set `[launcher]
  docker_env_enable = true` to let Compose read it: its variables then
  override the INI settings like exported ones, which still win over it, and
  `loaf status` lists the `.env` among the settings files. While it is
  ignored, `-v` shows `--env-file /dev/null` in every Compose command.
- For GPU selection, an exported `CUDA_VISIBLE_DEVICES` takes precedence over
  `cuda_visible_devices`. When the INI setting is blank and `docker_env_enable`
  is on, Compose can also read `CUDA_VISIBLE_DEVICES` from `.env`. Use
  comma-separated NVIDIA device IDs or UUIDs. `ROCR_VISIBLE_DEVICES` and
  `rocr_visible_devices` work the same way for AMD GPUs.
- For `loaf test`, an exported `RUN_DOCKER_TESTS`, `RUN_GPU_TESTS`, `RUN_CPU_TESTS`,
  `RUN_CATALOG_TESTS`, `RUN_TERMINAL_SERVER_TESTS`, `RUN_MCPO_TESTS`,
  `ALLOW_LEGACY_TERMINAL_BRIDGE`, or `USE_MEMORY_TMP`
  overrides its matching INI key. The value `1` enables the option. The
  CPU and GPU model workflows also require the Docker check; with both enabled, the model
  workflow runs on CPU and then on GPU. The legacy bridge option runs the
  terminal-server test with ordinary internal bridges on Docker Engine 26 or 27.

[Modelfile checks](transfer.md#check-saved-modelfiles-during-backup) ·
[Compose interpolation](https://docs.docker.com/reference/compose-file/interpolation/) ·
[Ollama GPU selection](https://docs.ollama.com/gpu#gpu-selection) ·
[Terminal server acceptance checks](terminal-server.md#acceptance-checks)

### Test log

Set `[tests] log_file` to choose where non-verbose `loaf test` saves its log.
Use an absolute path or a path relative to the project directory. For a
Debian system deployment, relative paths start at the system data directory.
Leave the setting blank to use the [default test log path](cli-help.md#test).

### Model test scratch space

The opt-in CPU and GPU model workflows create temporary projects under
`/var/tmp` by default. Set `[tests] use_memory_tmp = true` to use `/tmp`
instead. `USE_MEMORY_TMP=1` also works with a direct `unittest` run.
The fixtures remove their temporary directories when they finish.

Allow roughly 1 GiB free for the current model and its staged archives.
The workflow warns if the selected directory has less free space.
If `/tmp` is mounted as tmpfs, the warning prints a
`mount -o remount,size=... /tmp` command with a total size based on the
space already used, the estimate, and 20% headroom.

### Applying changes

The image settings select the base images used by `loaf build` and
`loaf upgrade`. Use fixed tags or digests for reproducible builds. Run the
desired serving command after changing runtime settings so Compose can
recreate the affected containers. Changing the default `namespace` selects
different images and volumes. Stop a previous deployment by selecting its
namespace explicitly. Deployments can use separate host ports while sharing the
same internal WebUI port.

`context_length` sets the Ollama server's default. A saved model parameter
`num_ctx` or a per-request setting from WebUI can override it. A larger context
uses more memory. `startup_timeout` bounds the Ollama API wait before
import. `wait_timeout` covers Compose readiness, including model imports.
To apply changed Modelfiles, run `loaf restart`, which starts the serving
profile with new containers. To keep the stopped containers' logs, run
`loaf stop --no-remove-containers` and then `loaf run PROFILE` instead.

## Settings and shipped defaults

The packaged `config.ini` preconfigures the full system: Open WebUI with the
terminal server, MCPO tools and web search, so that one connected
preparation gives models every tool offline. This table is the only place
that gives each shipped value and the reason for it. The other guides
describe what a setting does. Change a value in the system or project
`config.ini`.

| Setting | Shipped | Reason |
| --- | --- | --- |
| `[launcher] namespace` | blank | One deployment per host needs no name, so Docker resources use the namespace `loaf`. |
| `[launcher] models_file` | blank | The `models.ini` of the highest settings layer applies. |
| `[launcher] wait_timeout` | `300` | Covers a first start with model imports. `0` waits without a limit; at most one week, because Compose refuses longer waits. |
| `[launcher] system_config` | not set | Projects inherit the Debian system settings from `/etc/loaf`. |
| `[launcher] docker_env_enable` | `false` | No file beside the settings changes the deployment unnoticed. |
| `[images] ollama_image` | `loaf-ollama-cuda12` | Runs with NVIDIA drivers from 550, Debian 13's own driver package included. CUDA 13 needs driver 580. |
| `[images] webui_image` | `ghcr.io/open-webui/open-webui:v0.13.4-slim@sha256:0c4439e78c24c85e3e7a41936771d3b02f0df38daf28a086cd83ca74804f7676` | A pinned slim image with chat and SQLite: about 610 MB instead of 4.6 GB. |
| `[images] terminal_server_image` | `ghcr.io/open-webui/open-terminal:0.17.20-slim@sha256:e38679a8e970feee93476537bd2941ab7f1856b0c246021f0c9fe14a8093be3d` | Pinned, so that the provisioner's adaptations match its API. |
| `[images] web_search_image` | `searxng/searxng:2026.12.1-6438ff578@sha256:dbc1c8537d6f646625b3ac65df115ace2abf707cf2ff3dec19166cda32a8b32a` | Pinned for repeatable builds. |
| `[images] vllm_image` | `vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1` | Pinned by digest: the image carries its own CUDA runtime and Python packages. |
| `[ollama] context_length` | `16384` | Leaves room for tool definitions and command output; a larger context uses more memory. |
| `[ollama] startup_timeout` | `60` | Ollama's API answers within seconds; a broken start ends before imports wait on it. |
| `[ollama] cuda_visible_devices` | blank | Ollama uses every NVIDIA GPU. |
| `[ollama] gpu_backend` | `cuda` | NVIDIA is the tested GPU runtime; AMD ROCm is experimental. |
| `[ollama] gpu_platform` | `auto` | Detects native Debian or WSL2 from the kernel. |
| `[ollama] rocr_visible_devices` | blank | Ollama uses every AMD GPU. |
| `[ollama] rocdxg_dir` | `/opt/rocm` | ROCm's own installation directory. |
| `[webui] bind_address` | `127.0.0.1` | Only this host reaches Open WebUI. Another address needs `auth = true`. |
| `[webui] port` | `3000` | Open WebUI's usual port. |
| `[webui] auth` | `true` | Accounts keep chats and terminal folders apart. The terminal server, MCPO and any non-loopback address require sign-in. |
| `[webui] api_keys_enable` | `true` | Editor integrations use personal API keys with standalone WebUI sign-in. [Rauthy mode](open-webui.md#one-sign-in-through-the-login-service) requires a Ferry session. |
| `[webui] mcpo_tools` | `all` | Models use every prepared tool without per-model setup. |
| `[webui] subagents` | `true` | Models can hand self-contained parts of a long task to subagents. |
| `[webui] subagents_max_concurrent` | `2` | Keeps one GPU responsive for the main chat. |
| `[webui] subagents_background` | `false` | Subagents run only while their chat waits for them. |
| `[webui] subagents_max_background` | `1` | Bounds background runs once they are allowed. |
| `[webui] code_execution` | `true` | Pyodide runs Python in the browser, without a server or network. |
| `[webui] image_generation` | `false` | Needs a provider that the administrator configures. |
| `[webui] image_prompt_generation` | `true` | Ready once image generation has a provider. |
| `[webui] video_generation` | `false` | Needs a provider that the administrator configures. |
| `[webui] video_timeout` | `900` | Video jobs take minutes. |
| `[webui] video_poll_interval` | `5` | Checks a job's state every few seconds. |
| `[webui] disable_startup_config_sync` | `false` | `config.ini` stays the one source of these WebUI settings; each start replaces admin panel changes. |
| `[online] ollama_cloud` | `true` | The online profile exists for connected use. |
| `[online] webui_downloads` | `true` | The online profile exists for connected use. |
| `[transfer] backup_dir` | `backup` | Backups stay in the project. |
| `[transfer] export_models` | `false` | Backup and restore need no running Ollama; `--export` and `--import` ask for it once. |
| `[transfer] import_models` | `false` | Backup and restore need no running Ollama; `--export` and `--import` ask for it once. |
| `[transfer] compression_level` | `4` | Balances archive size and compression time. |
| `[transfer] backup_version_min` | `3` | The only archive format this release reads. |
| `[terminal_server] enabled` | `true` | Models get a shell, compilers and package installation. |
| `[terminal_server] include_in_backup` | `true` | A restored Open WebUI keeps its account folders and a working terminal connection. |
| `[terminal_server] secret_file` | `config/terminal-server.key` | The key stays with the project's settings, readable by its owner only. |
| `[terminal_server] apt_source_file` | blank | Chat containers use the image's own APT sources. |
| `[terminal_server] apt_repository_dir` | blank | No local repository is mounted. |
| `[terminal_server] apt_keep_default_sources` | `true` | Chat containers install packages from Debian's mirrors wherever the host has a route. |
| `[terminal_server] network` | `local` | Commands reach what the host reaches, such as package mirrors and LAN services. `isolated` suits untrusted input; `run` prints a note. |
| `[terminal_server] webui_access` | `admins` | Administrators decide whether the other accounts get a terminal. |
| `[terminal_server] tool_palette` | `standard` | Models get Open Terminal's file tools besides the command tool. |
| `[terminal_server] cpus` | `2` | Builds have room without slowing Ollama. |
| `[terminal_server] memory_mib` | `2048` | Compilers and test suites fit; a runaway command cannot exhaust the host. |
| `[terminal_server] max_workspaces` | `45` | Bounds the running containers of all accounts together; idle ones stop and free their slots. |
| `[terminal_server] subnet` | `198.19.0.0/20` | One range for all chat containers, from a benchmarking range that private networks do not use. |
| `[terminal_server] max_workspaces_per_account` | `3` | One account, or a model that a prompt steers, cannot take every slot. |
| `[terminal_server] root` | `false` | Commands run as the account's user; `sudo` allows only `apt`, `apt-get`, `apt-cache` and `dpkg`. Packages can still change the whole container, so this prevents mistakes, not a determined model. |
| `[terminal_server] idle_seconds` | `900` | Idle containers stop after 15 minutes and keep their files. |
| `[terminal_server] command_seconds` | `900` | Ends forgotten or runaway commands. |
| `[terminal_server] command_wait_seconds` | `120` | Most commands return their output in the same tool call. |
| `[terminal_server] volume_driver` | `local` | Docker's own driver. A quota-capable driver can limit the user volume. |
| `[terminal_server] volume_options` | `{}` | Docker's own driver needs no options. |
| `[mcpo] enabled` | `true` | Models get the prepared tools, by default the Time and Date tool. |
| `[mcpo] config_file` | `mcpo.json` | The definition stays beside `config.ini`. |
| `[mcpo] include_in_backup` | `true` | The prepared tools move with the deployment. |
| `[mcpo] npm_registry` | `https://registry.npmjs.org/` | The public registry serves the preparation; a LAN mirror can replace it. |
| `[web_search] enabled` | `true` | Models can search the web. SearXNG sends queries to third-party search engines whenever the host has a route, also with the offline profile; `run` prints a note. |
| `[web_search] include_in_backup` | `true` | The search image moves with the deployment. |
| `[web_search] confirmation` | `true` | Each search asks first, because its query leaves the host. |
| `[web_search] language` | `all` | Results are not limited to one language. |
| `[web_search] result_count` | `5` | Enough sources for an answer without filling the context. |
| `[vllm] enabled` | `true` | vLLM is the main chat engine. It needs an NVIDIA GPU, its 26 GB image and a downloaded model; set `false` on other hosts. |
| `[vllm] include_in_backup` | `true` | A restored host serves the same checkpoint without a download; the images type then carries the 26 GB vLLM image too. |
| `[vllm] cuda_device` | `0` | One NVIDIA GPU index or full GPU UUID. Docker exposes only the selected device to vLLM. |
| `[vllm] allow_duplicate_base` | `false` | Opt into serving the same base in the Ollama model list and in vLLM. [Placement](launcher.md#place-ollama-and-vllm) |
| `[vllm] gpu_memory_utilization` | `0.7` | The part of the selected GPU's memory that vLLM reserves: Qwen3 8B in 8 bits with its context on a 16 GB GPU, beside a small Ollama model. |
| `[vllm] max_model_len` | `8192` | Bounds the KV cache that each request may claim within vLLM's share. |
| `[vllm] adapters` | blank | LoRAs as `NAME=OWNER/REPO@COMMIT` from Hugging Face or `NAME=FOLDER` of your own, separated by commas or spaces. [LoRA adapters](launcher.md#stage-static-lora-adapters) |
| `[vllm] max_loras` | `2` | Maximum distinct LoRAs in a batch. |
| `[vllm] max_lora_rank` | `16` | Maximum rank accepted at download and reserved by vLLM. |
| `[vllm] max_cpu_loras` | `4` | Maximum adapters cached in CPU memory. Must be at least `max_loras`. |
| `[login] enabled` | `true` | One sign-in for Open WebUI and OpenLIT, with a research account client when enabled. Create its secrets with `loaf setup login-key` and its image with `loaf build`. [Open WebUI](open-webui.md#one-sign-in-through-the-login-service) |
| `[login] url` | blank | `http://login.localhost:PORT`, which browsers resolve to this host without a hosts entry. `https://NAME` puts the login service behind a TLS reverse proxy. [Open WebUI](open-webui.md#one-sign-in-through-the-login-service) |
| `[login] port` | `3100` | Next to Open WebUI's port and outside the research ports. |
| `[login] bind_address` | `127.0.0.1` | The sign-in page answers only on this host. |
| `[login] subnet` | `198.18.0.0/24` | A benchmarking range that does not collide with private networks. |
| `[login] tls_host` | blank | The certificate host and the domain of the administrator's email, `admin@TLS_HOST`. Blank is the deployment namespace plus `.localhost`: `loaf.localhost`, or `loaf-NAME.localhost` for a named namespace. Set a real domain behind a TLS reverse proxy. |
| `[login] webui_url` | blank | Open WebUI at `http://localhost:PORT` of `[webui]`. |
| `[login] secret_file` | `config/login.env` | The login service's keys and certificates stay with the project's settings, readable by its owner only. |
| `[login] include_in_backup` | `true` | Accounts, roles and passkeys move with the deployment. |
| `[research] enabled` | `true` | The master switch. Ollama starts its runners through the research hook, which keeps ordinary chats on the base model, and runs the research dispatcher. `true` follows `[research.controller]`; `manual` starts the controller only with `loaf run insight`; `false` turns research off. The insight services follow only their own sections. [Research](research.md) |
| `[research] secret_file` | `config/research.key` | The bearer key of the dispatcher, the controller and the collector's runner metrics scrape stays with the project's settings. |
| `[research] recipes` | `stories15m-moe-shakespeare` | The CPU reference recipe, whose 73 MB model and 16 MB adapter suit any host. |
| `[research] include_in_backup` | `true` | Recipes, adapters and manifests move with the deployment. |
| `[research.controller] enabled` | `true` | Starts with the serving profile; `manual` starts it only with `loaf run insight`. |
| `[research.controller] account_port` | blank | Optional loopback port for the researcher API. Requires the login service and research controller. [Research API accounts](research.md#account-api) |
| `[research.controller] include_runs_in_backup` | `false` | Raw runner responses can be large and hold the prompts' token IDs. |
| `[insight.telemetry] enabled` | `true` | Forwards chat traces, and with research on the research traces and runner metrics, to OpenLIT. [Insight](insight.md) |
| `[insight.telemetry] retry_seconds` | `120` | How long the OTLP exporter retries a failed request, from 5 to 3600 seconds. |
| `[insight.openlit] enabled` | `true` | Starts OpenLIT and its ClickHouse database with the serving profile; `manual` starts them with `loaf run insight`. |
| `[insight.openlit] port` | `3300` | Host port for the OpenLIT UI. |
| `[insight.openlit] bind_address` | `127.0.0.1` | The UI answers only on this host. |
| `[insight.openlit] url` | blank | OpenLIT at `bind_address:port`. `https://NAME` puts it behind a TLS reverse proxy: its sign-in redirects there, and `loaf integration nginx` or `apache2` prints its site. [Insight](insight.md#dashboards-behind-a-reverse-proxy) |
| `[insight.openlit] secret_file` | `config/insight-openlit.env` | OpenLIT's database and local administrator passwords stay with the project's settings. |
| `[insight.openlit] include_in_backup` | `true` | Traces, metrics and dashboards move with the deployment. |
| `[tests] log_file` | blank | Non-verbose runs log to the deployment's test directory. |
| `[tests] run_docker_tests` | `false` | Opt-in: needs Docker and builds images. |
| `[tests] run_gpu_tests` | `false` | Opt-in: needs a GPU and a model download. |
| `[tests] run_cpu_tests` | `false` | Opt-in: downloads and runs a model on the CPU. |
| `[tests] run_catalog_tests` | `false` | Opt-in: needs internet access. |
| `[tests] run_terminal_server_tests` | `false` | Opt-in: needs Docker and the built images. |
| `[tests] run_mcpo_tests` | `false` | Opt-in: needs Docker and builds the MCPO image. |
| `[tests] run_research_tests` | `false` | Opt-in: needs Docker, the research images and the 73 MB reference model. |
| `[tests] allow_legacy_terminal_bridge` | `false` | The tests check the production isolation, which needs Docker Engine 28. |
| `[tests] use_memory_tmp` | `false` | Model scratch space stays on disk in `/var/tmp`. |
| `[package] system_config_dir` | `/etc/loaf` | The Debian location for host configuration. |
| `[package] system_data_dir` | `/var/lib/loaf` | The Debian location for program state. |
| `[package] system_create_test_repository` | `false` | Needs a connected build host with the terminal image. |
| `[package] code_signature_fail_allow` | `false` | A changed or damaged installation does not run. |
| `[package] code_signature` | `integrity` | Works with every build, also one signed with a temporary key. `loaf setup signature-key` switches to `authentication`. |
| `[package] code_signature_key_sha256` | blank | `loaf setup signature-key` pins it. |
| `[package] code_signature_key_url` | `https://github.com/lfech/local-ai-ferry/releases/latest/download/loaf-signing-key.pem` | GitHub releases publish their public signing key there. |

[Code signature checks](#code-signature-checks) ·
[Terminal server network access](terminal-server.md#network-access) ·
[Web search](web-search.md) · [MCPO](mcpo.md)

## Networking and offline operation

The downloader uses a bridge with internet access. For online serving, Ollama
and Open WebUI use the `connected` bridge. The online profile enables
`ollama_cloud` by default. Offline Ollama uses only the internal inference
network. Ollama services publish no host ports.

Both serving backends request NVIDIA devices by default. With `--cpu`, the
launcher adds the packaged `compose.cpu.yml` override, which removes the device
requests and hides CUDA devices. With `[ollama] gpu_backend = rocm`, it adds
`compose.rocm.yml` on native Debian or `compose.rocm-wsl.yml` in WSL2 instead,
which replace the NVIDIA request with the AMD device nodes. ⚠️ AMD serving is
experimental and not yet tested on AMD hardware. The optional terminal server
connects to Open WebUI through the internal `terminal-control` network.

[Open WebUI ports and downloads](open-webui.md#network-and-offline-access) ·
[Compose compatibility](debian.md#prepare-debian-before-disconnecting-it) ·
[CPU serving](launcher.md#serve-on-cpu) · [AMD GPUs](launcher.md#serve-on-amd-gpus) ·
[Workspace isolation](terminal-server.md#workspace-policy)

## Services and storage

| Service | Image directory | Runtime role |
| --- | --- | --- |
| `ollama-download` | [ollama](../python-package/src/loaf/data/docker/ollama/), stage `ollama-online` | Model downloads and exports in the download profile |
| `ollama-offline` | [ollama](../python-package/src/loaf/data/docker/ollama/), stage `ollama-offline` | Startup imports and inference in the offline profile |
| `open-webui` | [open-webui](../python-package/src/loaf/data/docker/open-webui/Dockerfile) | Browser interface; offline profile |
| `ollama-connected` | Same image as `ollama-offline` | Startup imports and inference with outbound internet access |
| `open-webui-online` | Same image as `open-webui` | Browser interface with outbound internet access |
| `terminal-server` | [terminal-server](../python-package/src/loaf/data/docker/terminal-server/Dockerfile) | Optional per-user Open Terminal provisioner. [Setup](terminal-server.md) |

All services have `scale: 1`. In the default project `loaf`, the Ollama services mount the `loaf-ollama`
volume at `/ollama`, with `OLLAMA_MODELS=/ollama/models`. Its `models/` directory
contains weights and manifests, including newer Ollama catalog entries under
`models/manifests-v2/`. The volume's `config/` contains exported text Modelfiles.
The `loaf-open-webui` volume mounts at `/app/backend/data` for accounts, chats,
settings, caches and the key that signs sign-in sessions. Stopping containers
preserves both volumes. The `loaf-terminal-users` volume holds each account's
`/home/user` folder of the [terminal server](terminal-server.md#offline-transfer-and-shutdown).
Separate namespaces use separate volume names such as `loaf-v1-2-3-ollama`
with the same mount paths.

[Separate namespaces](launcher.md#run-a-separate-namespace) · [Docker resources](cli-help.md#docker)
