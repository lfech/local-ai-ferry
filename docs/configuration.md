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
`/etc/loaf`, then the packaged list. `--config-dir PATH` selects the project's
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
operate the same Docker containers and volumes. `setup` and `status` warn
about this. Set `[launcher] namespace` in the project for a separate
deployment. Tests replace the system directory with `LOAF_SYSTEM_CONFIG_DIR`.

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

`[terminal_server]` configures the optional Open Terminal service, which stays
off until `enabled = true`.

`[mcpo]` configures the optional tool server, its definition path, registry
and backup selection. [MCPO setup](mcpo.md)

`[web_search]` configures the optional SearXNG backend that gives Open WebUI
keyless web search, its confirmation or banner disclosure, and backup
selection. It stays off until `enabled = true`. [Web search](web-search.md)

`[images]` holds the pinned Docker base images for Ollama, Open WebUI, Open
Terminal and SearXNG.

[System deployment](installation.md#debian-package) ·
[Model selection syntax](launcher.md#select-models) ·
[Archive contents](transfer.md#archive-contents) ·
[Open WebUI settings](open-webui.md) ·
[Terminal server settings](terminal-server.md#workspace-policy)

### Debian package build settings

Set these values in `[package]` before running `loaf package debian`.
The build records them in the Debian package.

| Setting | Default | Effect |
| --- | --- | --- |
| `system_config_dir` | `/etc/loaf` | System INIs, MCPO definition and the default terminal server key. |
| `system_data_dir` | `/var/lib/loaf` | Backup folders, installer caches, test results and the deployment lock. |
| `system_create_test_repository` | `false` | Build and include the APT test repository under `dist/install-cache/deb/test-repository/` in the system data directory. |

Use separate, dedicated absolute directories with no spaces or dot
segments. To build the optional repository, first build the Open Terminal
image for the selected namespace and run the package build on a connected
host. To use the installed repository in chat workspaces, set
`[terminal_server] apt_repository_dir` to its installed path.

[Build with packaged defaults](releases.md#build-with-packaged-defaults) ·
[APT file repository test](terminal-server.md#apt-file-repository-test)

### Code signature failures

The Debian launcher and standalone executable use OpenSSL to check
their signed runtime files on each run. A failed check warns and exits.
Set `[package] code_signature_fail_allow = true` in the deployment's
`config.ini` to continue after a warning. The default is `false`.
[Release signatures](releases.md#release-signatures)

### Select an Ollama build recipe

Set `[images] ollama_image` in `config/config.ini`, then run `loaf build`
on the connected preparation host. The packaged Compose project builds
the selected recipe for both the downloader and the inference backend.
An exported `OLLAMA_IMAGE` accepts the same values and takes precedence.

| `ollama_image` | Runtime |
| --- | --- |
| `loaf-ollama-cuda13` | Default. CPU and CUDA 13. GPU serving requires NVIDIA driver 580 or newer and a working container runtime. |
| `loaf-ollama-cuda12` | CPU and CUDA 12 for NVIDIA drivers from 550 to 579. GPUs with compute capability 5.0 to 6.2 need driver 570 or newer. Debian 13's own driver package qualifies. |
| `loaf-ollama-cpu` | CPU only. Serve with `loaf run offline --cpu` or `loaf run online --cpu`. |
| `ollama/ollama:latest` | Full upstream Ollama image with CUDA 12 and 13 and the same driver requirements. Other image references also work. |

The compact recipes copy runtime files from Ollama 0.40.18. The first
build can fetch the full upstream source image. The annotated sizes in
`config.ini` refer to the resulting images. `loaf upgrade` refreshes the
images used by the selected recipe.

[Overrides](#overrides) ·
[Ollama Dockerfile](../python-package/src/loaf/data/docker/ollama/Dockerfile) ·
[CUDA driver requirements](https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html) ·
[Ollama NVIDIA requirements](https://docs.ollama.com/gpu) ·
[Docker multi-stage builds](https://docs.docker.com/build/building/multi-stage/)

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
  CPU and GPU model workflows also require the Docker check. The legacy bridge option runs the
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
| `ollama-online` | [ollama](../python-package/src/loaf/data/docker/ollama/), stage `ollama-online` | Model downloads and exports in the download profile |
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
