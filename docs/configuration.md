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

`config.ini` holds the built-in defaults. Every layer may add a `config.local.ini` beside it: its keys override the
same layer's `config.ini` key by key, and the file stays out of Git. `loaf config ui-2-cli` writes a higher-priority
`config.local.ui` for the project from Luntu's settings database; `loaf config cli-2-ui` copies the local file
settings into Luntu's database after showing every change and asking for confirmation. It holds what is particular to this
installation, such as which services run. The model list has the same companion: `models.local.ini` beside
`models.ini` appends this installation's own entries, which `loaf model import` writes. The checkout's
[example](examples/config/config.local.ini) turns every optional service on.

Only a project's `config.ini` can move the system layer with `[launcher]
system_config = PATH`. Set it blank to skip the system settings. The model
list comes from the highest layer that has `models.ini`: the project, then
`/etc/loaf`, then the packaged list. `--config-dir PATH` selects the project's
settings directory. `--project-dir PATH` selects its data directory. The
Debian launcher defaults to the installed system paths. See the
[deployment selection options](cli-help.md#global-options) for selecting a
local project. `loaf` validates every layer before Docker starts.
`loaf status` lists the settings files in use.

`loaf setup` creates the project's settings when they are missing and keeps
an existing file. `loaf setup config --force` replaces the files and prints
the paths to the previous copies in private system temporary directories.
The copies are named `config.ini.old`, `config.local.ini.old`,
`models.ini.old` and `models.local.ini.old`. System temporary file cleanup can
remove them. Setup writes a `config.ini` with every key commented out, so system settings and later packaged defaults stay in effect, a copy
of the model list in effect, from `/etc/loaf` or else the packaged one, and
empty `config.local.ini` and `models.local.ini` files whose comments explain
that this deployment's own settings and models go there. Luntu's first start
fills a new settings database from `config.ini`, `config.local.ini` and the
system layer. `loaf config` names its source: the Luntu settings database
while Luntu's containers run, otherwise the local configuration files; while
Luntu does not run, `loaf config set` writes `config.local.ini`. With running
Luntu, edit the database in Luntu or with `loaf config`, or copy
`config.local.ini` changes with `loaf config cli-2-ui`. With
`--config-dir PATH`, setup writes the files into that directory. A copied
`models.ini` keeps its selection when `/etc/loaf/models.ini` changes later. When
`/etc/loaf` has settings and the project uses the same namespace, both
operate the same Docker containers and volumes, which lets several
installation channels control one deployment. Set `[launcher] namespace` in
the project for a separate deployment. Tests replace the system directory with `LOAF_SYSTEM_CONFIG_DIR`.

A workspace without settings has no project configuration: run `loaf setup
config` to create it.

This example selects a separate deployment, a different model list and port,
and an external export directory.

```ini
[launcher]
namespace = v2
models_file = model-examples/models.8gb.ini
wait_timeout = 600

[webui]
port = 3100

[transfer]
backup_dir = /media/transfer
```

Use bare values and put comments on separate lines. Paths are literal.
`wait_timeout = 0` waits for readiness without a limit.
For a relative `models_file`, `loaf` checks the override directory and then the
packaged configuration directory. Leave it blank to select `models.ini`.
Relative `backup_dir` paths start at the project directory. Relative CLI paths
start at the current directory.

`[transfer] archive_version_min` names the oldest archive format that import
accepts. This release writes format 5. Older accepted archives import only their source, config, installers,
images and models; their volume types carry the previous names and are refused.
Archives from earlier releases need the launcher in their export folder.

`[terminal_server]` configures the Open Terminal service. [Terminal server](terminal-server.md)

`[mcpo]` configures the tool server, its definition path and its registry. [MCPO setup](mcpo.md)

`[web_search]` configures the SearXNG backend that gives Open WebUI keyless
web search and its confirmation or banner disclosure.
[Web search](web-search.md)

`[images]` holds the pinned Docker base images for Ollama, Open WebUI, Open
Terminal and SearXNG. [Pin image versions](#pin-image-versions)

Each setting's shipped value and the reason for it are listed in
[settings and shipped defaults](#settings-and-shipped-defaults).

[System deployment](installation.md#debian-package) ·
[Model selection syntax](launcher.md#select-models) ·
[Archive contents](transfer.md#archive-contents) ·
[Open WebUI settings](open-webui.md) ·
[Terminal server settings](terminal-server.md#workspace-policy)

### Debian package build settings

Set these values in `[package]` before running `loaf package debian`.
The build records them in the Debian package. `system_config_dir` holds the
system INIs, the MCPO definition and the default terminal server key.
`system_data_dir` holds the export folders, installer caches, test results and
the deployment lock. `system_create_test_repository = true` also builds and
includes the APT test repository under `dist/install-cache/deb/test-repository/`
in the system data directory.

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

Every `[images]` option names the upstream base image (`repository:tag`, without digest) that loaf's Dockerfile recipe
patches. `<name>_image_hash` pins its SHA-256 digest (64 lowercase hex digits); empty leaves the moving tag unpinned,
and a changed or unpinned base is yours to downgrade when it breaks. `<name>_mode` selects the recipe variant where one
exists. Set `ollama_mode` in `config/config.ini`, then run `loaf build` on the connected preparation host. The packaged
Compose project builds the selected recipe for both the downloader and the inference backend. The exported variables
`OLLAMA_IMAGE` (tag and digest together) and `OLLAMA_MODE` take precedence; `OLLAMA_MODE=rocm` needs a `-rocm` `OLLAMA_IMAGE`; loaf checks only the settings.

| `ollama_mode` | Runtime |
| --- | --- |
| `cuda13` | CPU and CUDA 13 (the code default). GPU serving requires NVIDIA driver 580 or newer and a working container runtime. |
| `cuda12` | CPU and CUDA 12 for NVIDIA drivers from 550 to 579 (the shipped setting). GPUs with compute capability 5.0 to 6.2 need driver 570 or newer. Debian 13's own driver package qualifies. |
| `cpu` | CPU only. Serve with `loaf run offline --cpu` or `loaf run online --cpu`. |
| `full` | The upstream image unchanged as the runtime base, with CUDA 12 and 13 and the same driver requirements. |
| `rocm` | AMD ROCm, experimental: the ROCm recipe and ROCm serving. Needs the `-rocm` tag below. |

`ollama_mode = rocm` serves on AMD GPUs and needs Ollama's `-rocm` tag, such as `ollama_image = ollama/ollama:0.40.18-rocm` with its own `ollama_image_hash`; the mode and the tag require each other, and `full` with a `-rocm` tag is refused.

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
digest: the tag in `<name>_image` and the digest in `<name>_image_hash`, which
loaf combines to `NAME:TAG@sha256:DIGEST`. An empty hash leaves the tag
unpinned. Tags such as `latest` move, and loaf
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
| MCPO | 0.0.21 on Python 3.12, with Node 24.16.0 and uv 0.13.10 |
| OpenLIT | 2.2.0 |
| ClickHouse | 26.3.62.3 |
| OpenTelemetry Collector | 0.166.0 |

Ollama's store moves only to the same or a newer Ollama. A serving start, a
download or an import with an older Ollama than the one that last used the
store fails before it changes any model.

### Overrides

- CLI options override the matching INI values. Use `--namespace=` to select
  the default namespace `loaf`.
- The Compose variables `OLLAMA_IMAGE`, `OLLAMA_MODE`, `OPEN_WEBUI_IMAGE`,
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
  `RUN_CATALOG_TESTS`, `RUN_TERMINAL_SERVER_TESTS`, `RUN_MCPO_TESTS`, `RUN_BROWSER_TESTS`,
  `ALLOW_LEGACY_TERMINAL_BRIDGE`, or `USE_MEMORY_TMP`
  overrides its matching INI key. The value `1` enables the option. `LOAF_TEST_JOBS` overrides
  `[tests] jobs` with a positive worker count. The
  CPU and GPU model workflows also require the Docker check; with both enabled, the model
  workflow runs on CPU and then on GPU. The legacy bridge option runs the
  terminal-server test with ordinary internal bridges on Docker Engine 26 or 27.

[Modelfile checks](transfer.md#check-saved-modelfiles-during-export) ·
[Compose interpolation](https://docs.docker.com/reference/compose-file/interpolation/) ·
[Ollama GPU selection](https://docs.ollama.com/gpu#gpu-selection) ·
[Terminal server acceptance checks](terminal-server.md#acceptance-checks)

### Test log

Set `[tests] log_file` to choose where non-verbose `loaf test` saves its log.
Use an absolute path or a path relative to the project directory. For a
Debian system deployment, relative paths start at the system data directory.
Leave the setting blank to use the [default test log path](cli-help.md#test).

### Parallel end-to-end tests

Set `[tests] jobs` to choose how many independent end-to-end suites run at once.
The default is `2`; set `1` to run every suite sequentially. A group stays
sequential when it contains a class or module fixture, a fixed-order class, or
an asyncio test case. `LOAF_TEST_JOBS` overrides the setting for one run.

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
| `[images] ollama_image` | `ollama/ollama:0.40.18` | The upstream base that the Ollama recipe patches. |
| `[images] ollama_image_hash` | `1cabd20e1762a7a8444bf4a7110b346d923cd77ab6c97c984434140638c913ec` | Pins the base by digest; empty leaves the tag unpinned. |
| `[images] ollama_mode` | `cuda13` | Needs NVIDIA driver 580 or newer. Set `cuda12` in `config.local.ini` for drivers from 550, Debian 13's own driver package included. [Ollama build recipes](#select-an-ollama-build-recipe) |
| `[images] webui_image` | `ghcr.io/open-webui/open-webui:v0.13.4-slim` | The `-slim` tag carries chat and SQLite: about 610 MB instead of 4.6 GB for the tag without `-slim`. |
| `[images] webui_image_hash` | `0c4439e78c24c85e3e7a41936771d3b02f0df38daf28a086cd83ca74804f7676` | Pins the Open WebUI base by digest. |
| `[images] vllm_image` | `vllm/vllm-openai:v0.34.0` | vLLM, the inference backend of MS-SWIFT and the base of the `cuda` research worker, built only with `[research.training]` or `[research.ui]`. vLLM has no switch of its own: `swift_mode` decides whether the worker has it. |
| `[images] vllm_image_hash` | `20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1` | Pins the vLLM base by digest. |
| `[images] swift_image` | `python:3.12-slim-trixie` | The Python base of the `cuda-slim` and `cpu` research workers. |
| `[images] swift_image_hash` | `5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` | Pins the Python base by digest. |
| `[images] swift_mode` | `cuda` | `cuda` builds on `vllm_image` with vLLM preinstalled and uses the GPUs (26.4 GB); `cuda-slim` builds on `swift_image` with pinned vLLM wheels (size to be measured); `cpu` builds on `swift_image` without vLLM and takes 2.6 GB, for hosts without a GPU. [Research](research.md#export-a-checkpoint) |
| `[images] terminal_server_image` | `ghcr.io/open-webui/open-terminal:0.17.20-slim` | Pinned, so that the provisioner's adaptations match its API. |
| `[images] terminal_server_image_hash` | `e38679a8e970feee93476537bd2941ab7f1856b0c246021f0c9fe14a8093be3d` | Pins the Open Terminal base by digest. |
| `[images] web_search_image` | `searxng/searxng:2026.12.1-6438ff578` | Pinned for repeatable builds. |
| `[images] web_search_image_hash` | `dbc1c8537d6f646625b3ac65df115ace2abf707cf2ff3dec19166cda32a8b32a` | Pins the SearXNG base by digest. |
| `[images] openlit_image` | `ghcr.io/openlit/openlit:2.2.0` | OpenLIT, built only with the insight profile (about 590 MB with loaf's gate). |
| `[images] openlit_image_hash` | `ccbd488310746cd6174659435917212856f16aacc0e520e4d78235baec3b7d4e` | Pins the OpenLIT base by digest. |
| `[images] openlit_clickhouse_image` | `clickhouse/clickhouse-server:26.3.62.3` | OpenLIT's ClickHouse, built only with the insight profile (about 900 MB). |
| `[images] openlit_clickhouse_image_hash` | `de3e47c64078aa196dae2349e048fc98ba81947f651f5c20e06e46baea8ae40a` | Pins the ClickHouse base by digest. |
| `[images] telemetry_image` | `otel/opentelemetry-collector:0.166.0` | The OpenTelemetry Collector whose binary the telemetry image copies; built only with `[insight.telemetry]`. A newer 0.x release may rename metrics that `loaf status` reads. |
| `[images] telemetry_image_hash` | `5dfb40297a8da893e4e9b6b98d3ddbdd9082f73611170d6381e355e08b235334` | Pins the collector base by digest. |
| `[images] mcpo_version` | `0.0.21` | The MCPO release. The shipped one builds from the lock inside loaf. Another one is locked with hashes once, online, by `loaf upgrade mcpo` (or Luntu's Images page), into `mcpo.lock` in the settings folder; the lock travels with the config export and later builds, also offline, reuse it. Offline without a lock the build refuses. |
| `[images] dataprep_image` | `python:3.12-slim-trixie` | The Python base of the `loaf/dataprep` worker (`[research.ui] prepare`). It must stay Python 3.12, which the locks of Docling and Data-Juicer resolve for. |
| `[images] dataprep_image_hash` | `5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` | Pins the dataprep Python base by digest. |
| `[images] docling_version` | `2.159.1` | The Docling release of the worker. The shipped one builds from the lock inside loaf. Another one is locked with hashes once, online, by `loaf upgrade dataprep` (or Luntu's Images page), into `docling.lock` in the settings folder; the lock travels with the config export and later builds, also offline, reuse it. Offline without a lock the build refuses. A release may rename operators or models, and its dependencies must fit PyTorch 2.14.0, which loaf holds. |
| `[images] datajuicer_version` | `1.6.4` | The Py-Data-Juicer release of the worker, locked like Docling into `datajuicer.lock`. The build checks that every operator of the recipe loads. |
| `[images] gitleaks_version` | `8.30.1` | The gitleaks release of the worker. Another one is locked online into `gitleaks.lock`, which holds the SHA-256 of its `linux_x64` archive from the release's checksums file; the build verifies the download against it. The rules stay loaf's pinned `gitleaks.toml`. |
| `[ollama] context_length` | `16384` | Leaves room for tool definitions and command output; a larger context uses more memory. |
| `[ollama] startup_timeout` | `60` | Ollama's API answers within seconds; a broken start ends before imports wait on it. |
| `[ollama] cuda_visible_devices` | blank | Ollama uses every NVIDIA GPU. |
| `[ollama] gpu_platform` | `auto` | For `ollama_mode = rocm`: detects native Debian or WSL2 from the kernel. |
| `[ollama] rocr_visible_devices` | blank | Ollama uses every AMD GPU. |
| `[ollama] rocdxg_dir` | `/opt/rocm` | ROCm's own installation directory. |
| `[webui] enabled` | `true` | Turns the chat interface on or off. Off, the terminal server, MCP tools and web search wait while keeping their settings. |
| `[webui] bind_address` | `127.0.0.1` | Only this host reaches Open WebUI. Another address needs `auth = true`. |
| `[webui] port` | `3000` | Open WebUI's usual port. |
| `[webui] auth` | `true` | Accounts keep chats and terminal folders apart. The terminal server, MCPO and any non-loopback address require sign-in. |
| `[webui] api_keys_enable` | `true` | Editor integrations use personal Open WebUI API keys. |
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
| `[online] enabled` | `false` | One switch for the deployment: online allows internet access, downloads, image builds and upgrades; offline turns them off. Web search stays runnable offline but is then local network only. `loaf run online`/`offline` and Luntu's Overview switch it. |
| `[transfer] backup_dir` | `exports` | Export folders stay in the project. |
| `[transfer] default_volumes_included` | `models, models-research, research-datasets, chats, terminals, tools, luntu, telemetry` | The volumes that an export without type names saves. `models-training` is large, so it is off by default. [Default selection](transfer.md#default-selection) |
| `[transfer] default_images_included` | `ollama, open-webui, open-terminal, mcpo, web-search, insight` | The image groups of an export without type names. `swift`, the MS-SWIFT worker image, is large, so it is off by default. |
| `[transfer] default_optional_parts` | `source, config, installers` | `source` applies only in a checkout. `config` and `installers` let a disconnected host run without downloads. |
| `[transfer] compression_level` | `4` | Balances archive size and compression time. |
| `[transfer] archive_version_min` | `5` | Format 5 is the one this release writes; older accepted formats import only their source, config, installers, images and models. |
| `[terminal_server] enabled` | `false` | Off in the shipped defaults. `true` gives models a shell, compilers and package installation. |
| `[terminal_server] apt_source_file` | blank | Chat containers use the image's own APT sources. |
| `[terminal_server] apt_repository_dir` | blank | No local repository is mounted. System → Images has a “Use configured APT sources (Open Terminal)” build option for these two settings; it needs the terminal server enabled. |
| `[terminal_server] apt_keep_default_sources` | `false` | Chat containers install packages from Debian's mirrors wherever the host has a route. |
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
| `[mcpo] enabled` | `false` | Off in the shipped defaults. `true` gives models the prepared tools, by default the Time and Date tool. |
| `[mcpo] config_file` | `mcpo.json` | The definition stays beside `config.ini`. |
| `[mcpo] npm_registry` | `https://registry.npmjs.org/` | The public registry serves the preparation; a LAN mirror can replace it. |
| `[web_search] enabled` | `false` | Off in the shipped defaults. `true` lets models search the web. SearXNG sends queries to third-party search engines whenever the host has a route, also with the offline profile; `run` prints a note. |
| `[web_search] confirmation` | `true` | Each search asks first, because its query leaves the host. |
| `[web_search] language` | `all` | Results are not limited to one language. |
| `[web_search] result_count` | `5` | Enough sources for an answer without filling the context. |
| `[research.training] enabled` | `false` | Builds the MS-SWIFT worker image of `[images] swift_mode` with `loaf build` and turns on `loaf research list`, `loaf research export` and `loaf research measure`. Exports then save the research training volume with `models-training` and the worker image with the `swift` group. Serving-only deployments stay light. [Research](research.md#export-a-checkpoint) |
| `[research.ui] port` | `3002` | Host port of Luntu's sign-in gate, which listens on `127.0.0.1` only. |
| `[research.ui] sources_dir` | `data/datasets` | The folder of dataset sources: each subfolder is one source, which Luntu lists at `/sources`, read-only, without a copy. Relative to the project (the system deployment: to its data directory, `/var/lib/loaf/datasets`); loaf creates the default folder when Luntu starts. Blank turns it off, and Luntu then takes only uploads. [Datasets](research.md#datasets) |
| `[research.ui] prepare` | `false` | `true` builds the `loaf/dataprep` image with `loaf build` (about 10 GB with CUDA) and lets Luntu prepare a source subfolder that holds documents, code or tables into a training corpus, offline: Docling converts, gitleaks drops files with secrets, Data-Juicer cleans. Needs `sources_dir`. [Prepare](research.md#prepare-a-source-folder) |
| `[research.ui] gpus` | `all` | The GPUs that Luntu's runner gives to training jobs, one training job at a time on them: `all`, `none` (training on the CPU) or indices such as `0,1`. [GPUs](research.md#gpus) |
| `[insight.telemetry] enabled` | `false` | Forwards Open WebUI's chat traces to OpenLIT. [Insight](insight.md) |
| `[insight.telemetry] retry_seconds` | `120` | How long the OTLP exporter retries a failed request, from 5 to 3600 seconds. |
| `[insight.openlit] enabled` | `false` | Starts OpenLIT and its ClickHouse database with the serving profile. Switch it in Luntu under Configuration, General. |
| `[insight.openlit] port` | `3001` | Host port for the OpenLIT UI. |
| `[insight.openlit] bind_address` | `127.0.0.1` | The UI answers only on this host. |
| `[insight.openlit] url` | blank | OpenLIT at `bind_address:port`. `https://NAME` puts it behind a TLS reverse proxy: its sign-in redirects there, and `loaf integration nginx` or `apache2` prints its site. [Insight](insight.md#dashboards-behind-a-reverse-proxy) |
| `[tests] log_file` | blank | Non-verbose runs log to the deployment's test directory. |
| `[tests] jobs` | `2` | Independent end-to-end suites that run at once; `1` runs sequentially. |
| `[tests] run_docker_tests` | `false` | Opt-in: needs Docker and builds images. |
| `[tests] run_gpu_tests` | `false` | Opt-in: needs a GPU and a model download. |
| `[tests] run_cpu_tests` | `false` | Opt-in: downloads and runs a model on the CPU. |
| `[tests] run_catalog_tests` | `false` | Opt-in: needs internet access. |
| `[tests] run_terminal_server_tests` | `false` | Opt-in: needs Docker and the built images. |
| `[tests] run_mcpo_tests` | `false` | Opt-in: needs Docker and builds the MCPO image. |
| `[tests] run_browser_tests` | `false` | Opt-in: needs Docker, an NVIDIA GPU and internet access, and trains two small models. |
| `[tests] allow_legacy_terminal_bridge` | `false` | The tests check the production isolation, which needs Docker Engine 28. |
| `[tests] use_memory_tmp` | `false` | Model scratch space stays on disk in `/var/tmp`. |
| `[package] system_config_dir` | `/etc/loaf` | The Debian location for host configuration. |
| `[package] system_data_dir` | `/var/lib/loaf` | The Debian location for program state. |
| `[package] system_create_test_repository` | `false` | Needs a connected build host with the terminal image. |
| `[package] code_signature_fail_allow` | `false` | A changed or damaged installation does not run. |
| `[package] code_signature` | `integrity` | Works with every build, also one signed with a temporary key. `loaf setup signature-key` switches to `authentication`. |
| `[package] code_signature_key_sha256` | blank | `loaf setup signature-key` pins it. |
| `[package] code_signature_key_url` | `https://github.com/lfech/local-ai-ferry/releases/download/v0.12.2/loaf-signing-key.pem` | Each GitHub release publishes the public signing key of its own release there. |

[Code signature checks](#code-signature-checks) ·
[Terminal server network access](terminal-server.md#network-access) ·
[Web search](web-search.md) · [MCPO](mcpo.md)

## Networking and offline operation

The downloader uses a bridge with internet access. For online serving, Ollama
and Open WebUI use the `connected` bridge. The online profile enables
`ollama_cloud` by default. Offline Ollama uses only the internal inference
network. Ollama services publish no host ports.

Both serving backends request NVIDIA devices by default. With `--cpu` or Luntu's Overview → Serving device GPU/CPU
toggle, the
launcher adds the packaged `compose.cpu.yml` override, which removes the device
requests and hides CUDA devices. With `[images] ollama_mode = rocm`, it adds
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
| `ollama-download` | [ollama](../python-package/src/loaf/data/docker/ollama/), stage `ollama-online` | Modelfile exports in the download profile |
| `ollama-offline` | [ollama](../python-package/src/loaf/data/docker/ollama/), stage `ollama-offline` | Startup imports and inference in the offline profile |
| `open-webui` | [open-webui](../python-package/src/loaf/data/docker/open-webui/Dockerfile) | Browser interface; offline profile |
| `ollama-connected` | Same image as `ollama-offline` | Startup imports and inference with outbound internet access |
| `open-webui-online` | Same image as `open-webui` | Browser interface with outbound internet access |
| `terminal-server` | [terminal-server](../python-package/src/loaf/data/docker/terminal-server/Dockerfile) | Optional per-user Open Terminal provisioner. [Setup](terminal-server.md) |
| `mcpo` | [mcpo](../python-package/src/loaf/data/docker/mcpo/) | Optional MCP tool proxy. [Setup](mcpo.md) |
| `searxng` | [searxng](../python-package/src/loaf/data/docker/searxng/) | Optional web search. [Setup](web-search.md) |
| `research-ui`, `research-ui-gate`, `luntu-runner` | [luntu](../python-package/src/loaf/data/docker/luntu/) | Luntu, the research web UI, its sign-in gate and its runner of training jobs. [Research](research.md) |
| `insight-telemetry`, `insight-openlit`, `insight-openlit-clickhouse` | [telemetry](../python-package/src/loaf/data/docker/telemetry/), [insight-openlit-app](../python-package/src/loaf/data/docker/insight-openlit-app/), [insight-openlit](../python-package/src/loaf/data/docker/insight-openlit/) | Chat trace collection and the OpenLIT dashboards. [Insight](insight.md) |

All services have `scale: 1`. In the default project `loaf`, the Ollama services mount the `loaf-models`
volume at `/ollama`, with `OLLAMA_MODELS=/ollama/models`. Its `models/` directory
contains weights and manifests, including newer Ollama catalog entries under
`models/manifests-v2/`. The volume's `config/` contains exported text Modelfiles.
The `loaf-chats` volume mounts at `/app/backend/data` for accounts, chats,
settings, caches and the key that signs sign-in sessions. Stopping containers
preserves both volumes. The `loaf-terminals` volume holds each account's
`/home/user` folder of the [terminal server](terminal-server.md#offline-transfer-and-shutdown).
The `loaf-models-research` volume holds the safetensors research models, one folder per
model with its `loaf-model.json`. The disposable import containers of `loaf download models` and
`loaf model import` mount it, and the research worker reads it. Separate namespaces use
separate volume names such as `loaf-v1-2-3-models` with the same mount paths.

[Separate namespaces](launcher.md#run-a-separate-namespace) · [Docker resources](cli-help.md#docker)
