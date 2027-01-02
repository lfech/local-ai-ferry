# Configuration

[Project overview](../../README.md)

Run commands from the project directory unless a step says otherwise.

## Project configuration

The source checkout's [config/](../../config/) provides the internal configuration
files, model list and MCPO definition. The Python package data links to these
files in the checkout. `loaf package` embeds them in the build.
[Build with packaged defaults](releases.md#build-with-packaged-defaults)

Deployment settings live in Luntu's settings database. Luntu's first start
seeds that database from the packaged `luntu.ini`, then from the `luntu.ini` of
one more layer: the project's `config/` directory when the project has one,
otherwise `/etc/loaf`. Keys of that file win.
Afterward the database is authoritative: change settings in Luntu's
Configuration pages. There is no user-facing settings file to edit and no
CLI configuration write or sync. `loaf config list` only prints the settings
and their source.

Two packaged files carry the defaults:

- `luntu.ini` is the initial seed of Luntu's settings database and holds every
  deployment setting. Setup does not copy it into a project; the packaged
  file, and an optional system or project copy, seed the database.
- `cli.ini` holds only the CLI bootstrap and file-only settings:
  `[launcher] namespace`, `[package]`, `[luntu] port`, and `[tests]`.
  It never moves to the database.

The model list comes from the selected settings layer if it has `models.ini`,
otherwise the packaged list. `loaf model import` adds its entries to that file, but never to the packaged list.

Only the highest present layer counts, highest first: the project config
directory, then `/etc/loaf`. Layers are not merged: settings that the used layer
does not provide take the packaged default, not a value from the other layer.
`--config-dir PATH` selects the project's settings
directory.
`--project-dir PATH` selects the project, which holds the [data folder](#data-folder). The Debian launcher defaults
to the installed system paths. See the
[deployment selection options](cli-help.md#global-options) for selecting a
local project. `loaf` validates every layer before Docker starts.
`loaf status` lists the internal configuration files in use.

`loaf setup config` creates the model list in effect; it creates no settings file. An existing list stays.
`loaf setup config --force` replaces it and prints the path to the previous
copy, `models.ini.old`, in a private system temporary directory. System temporary file cleanup can
remove it. With `--config-dir PATH`, setup writes the list into that
directory. A copied `models.ini` keeps its selection when
`/etc/loaf/models.ini` changes later.

On the
host, `loaf config list` reads that database through a read-only Luntu
backend container; there is no host-side copy (`config/settings.ini` appears
only inside an export). When no database exists, it shows the seed defaults.
With `--config-dir PATH`, it reads that project's files. When `/etc/loaf` has
the same namespace, the system deployment and the project operate the same
Docker containers and volumes, which lets several installation channels
control one deployment. Set `[launcher] namespace` in the project's `cli.ini`
for a separate deployment. Tests replace the system directory with
`LOAF_SYSTEM_CONFIG_DIR` and the packaged defaults with
`LOAF_PACKAGE_CONFIG_DIR`.

A workspace without settings has no project configuration: run `loaf setup
config` to create it.

`[launcher] namespace` is set in `config/cli.ini`; the other settings below
are set in Luntu's Configuration page. This example selects a different model
list and port, and an external export directory.

```ini
[launcher]
namespace = v2
models_file = model-examples/8gb.ini
wait_timeout = 600

[openwebui]
port = 3100

[transfer]
backup_dir = /media/transfer
```

Values are bare and paths are literal.
`wait_timeout = 0` waits for readiness without a limit.
For a relative `models_file`, `loaf` checks the override directory and then the
packaged configuration directory. Leave it blank to select `models.ini`.
Relative `backup_dir` and `log_file` paths start at the [data folder](#data-folder). Relative CLI paths
start at the current directory.

### Data folder

Every deployment has one data folder, and everything that loaf generates goes there: exports, the installer cache,
logs, test results, builds, a checkout's virtualenv and the project lock.

| Deployment | Data folder |
| --- | --- |
| Source checkout | `data/` in the checkout |
| Standalone executable, or any project selected with `--project-dir` | `data/` in the project |
| Debian system deployment | `/var/lib/loaf` |

The first command that writes creates the folder. loaf never uses a settings folder as the project, so a
command that runs in `config/` stops and asks for the project's folder.

#### Runtimes file

`runtimes.json` in the data folder (`/var/lib/loaf/dist/runtimes.json` for the Debian system deployment) keeps the
measured runtimes that loaf's estimates come from:

| Section | What it measures | Used for |
| --- | --- | --- |
| `steps` | Each status line step of a command, by the command's log name; under `test-images` each image that `loaf test` builds before the suites | The bar and ETA of a step that took 15 s or more before; the ETA of the [Test images](../specification/testing.md#test-images) group |
| `transfers` | The rate in bytes per second of each kind of transfer: `hash`, `check`, `unpack`, `compress`, `archive`, `docker-save`, `docker-load` | The ETA of a transfer bar until its own rate settles (marked `~`), and the total ETA of a Luntu backup or restore |
| `tests` | Each test case of `loaf test` | The order and the ETA of the test run |

Each entry keeps a moving average, the last sample, the shortest and longest one, the number of runs and when it last
changed. A transfer counts once per command and kind, and only when it moved at least 1 MiB for at least half a
second. A Luntu backup measures this host with a small probe only while a kind of its stages has no rate yet. The file
belongs to this host: exports leave it out, and deleting it only loses the estimates. The step timings
(`logs/*.timings.json`) and test timings (`tests/runtime_measurements.json`) of an older launcher move into it with the
next update.

`[transfer] archive_version_min` names the oldest archive format that import
accepts. This release writes and accepts format 7, and 8 for encrypted exports. Archives of an older format need the launcher in their
export folder. [Archive contents](transfer.md#archive-contents)

`[open_terminal]` configures the Open Terminal service. [Terminal server](terminal-server.md)

`[mcpo]` configures the tool server, its definition path and its registry. [MCPO setup](mcpo.md)

`[searxng]` configures the SearXNG backend that gives Open WebUI keyless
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
system INIs and the MCPO definition.
`system_data_dir` holds the export folders, installer caches, test results and
the deployment lock. `system_create_test_repository = true` also builds and
includes the APT test repository under `dist/install-cache/deb/test-repository/`
in the system data directory.

Use separate, dedicated absolute directories with no spaces or dot
segments. To build the optional repository, first build the Open Terminal
image for the selected namespace and run the package build on a connected
host. To use the installed repository in chat workspaces, set
`[open_terminal] apt_repository_dir` to its installed path.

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
`code_signature = authentication` and the hash into the deployment's file-only
`cli.ini`: `/etc/loaf/cli.ini` for the system deployment, or the project's.
Compare the printed hash with the one the release's publisher gives on another
channel. Setup refuses a key that did not sign the running installation, and
replaces a different pinned key only with `--force`. On an offline host, copy
the key file and set `code_signature_key_url` to its `file://` URL. Whoever
builds and distributes loaf can point `code_signature_key_url` at their own
key; `%RELEASE%` in the value is replaced with the running release number each
time the settings load. Only the system and project `cli.ini` decide these
settings: the packaged defaults belong to the checked installation.

A failed check warns and exits. Set `[package] code_signature_fail_allow =
true` in the deployment's `cli.ini` to continue after a warning.
[Release signatures](releases.md#release-signatures)

### Select an Ollama build recipe

Every `[images]` option names the upstream base image (`repository:tag`, without digest) that loaf's Dockerfile recipe
patches. `<name>_image_hash` pins its SHA-256 digest (64 lowercase hex digits); empty leaves the moving tag unpinned,
and a changed or unpinned base is yours to downgrade when it breaks. `<name>_mode` selects the recipe variant where one
exists. Set `ollama_mode` in Luntu's Configuration page, then run `loaf build` on the connected preparation host. The packaged
Compose project builds the selected recipe for both the downloader and the inference backend. The exported variables
`OLLAMA_IMAGE` (tag and digest together) and `OLLAMA_MODE` take precedence; `OLLAMA_MODE=rocm` needs a `-rocm` `OLLAMA_IMAGE`; loaf checks only the settings.

| `ollama_mode` | Runtime |
| --- | --- |
| `cuda13` | CPU and CUDA 13 (the code default). GPU serving requires NVIDIA driver 580 or newer and a working container runtime. |
| `cuda12` | CPU and CUDA 12 for NVIDIA drivers from 550 to 579. GPUs with compute capability 5.0 to 6.2 need driver 570 or newer. Debian 13's own driver package qualifies. |
| `cpu` | CPU only. Serve with `loaf run offline --cpu` or `loaf run online --cpu`. |
| `full` | The upstream image unchanged as the runtime base, with CUDA 12 and 13 and the same driver requirements. |
| `rocm` | AMD ROCm, experimental: the ROCm recipe and ROCm serving. Needs the `-rocm` tag below. |

`ollama_mode = rocm` serves on AMD GPUs and needs Ollama's `-rocm` tag, such as `ollama_image = ollama/ollama:0.40.26-rocm` with its own `ollama_image_hash`; the mode and the tag require each other, and `full` with a `-rocm` tag is refused.

The compact recipes copy runtime files from Ollama 0.40.26. The first
build can fetch the full upstream source image. The annotated sizes in the
internal `luntu.ini` seed refer to the resulting images. `loaf upgrade`
refreshes the images used by the selected recipe.

[Overrides](#overrides) ·
[Ollama Dockerfile](../../python-package/src/loaf/data/docker/ollama/Dockerfile) ·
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
| Ollama | 0.40.26 |
| Open WebUI | 0.14.3 (slim) |
| Open Terminal | 0.19.5 (slim) |
| SearXNG | 2027.1.1-d2cb973ba |
| MCPO | 0.0.21 on Python 3.15, with Node 26.15.1 and uv 0.14.0 |
| OpenLIT | 2.3.0 |
| ClickHouse | 26.12.14.7 |
| OpenTelemetry Collector | 0.167.0 |

#### New image versions after an upgrade

The first start of Luntu stores the image versions of its release in the settings database, and stored values always
stay. After an upgrade loaf compares each pin of the database (a base with its digest, or a release such as
`docling_version`) with the one that the running release ships:

| Pin | What it is | Shown |
| --- | --- | --- |
| New pin | An earlier release's version that nobody chose | Luntu asks after each sign-in and on its Images and Configuration pages; the image row says `New pin: TAG`; `loaf status`, `loaf config list` and `loaf build` name it, and `loaf run` and `loaf restart` once in a note |
| Your pin | A version that you set in Luntu (Version, or a saved setting) | The image row shows the shipped version below yours; `loaf config list` lists it |
| Kept | A new pin that you kept | The image row says `Kept · loaf ships TAG`; `loaf config list` lists it; a later release with another version asks again |

- **Adopt and rebuild** saves every new pin like a setting and applies it: loaf rebuilds the images that use it,
  also a built image of a service that is off, and restarts the services that use them. The confirmation names each
  version and build. It needs the internet.
- **Keep current** keeps every new pin until a release ships another version. It changes no setting.
- **Later** or the x hide the question until the next sign-in.
- One image alone: **New pin** in its row opens Version, where **Use the new pin** adopts it.

Only accounts with the permission to manage images are asked; other accounts with System access see the row hints.
loaf never changes a stored pin by itself. Variables such as an exported `OLLAMA_IMAGE` still override the database
([Overrides](#overrides)).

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
- For `loaf test`, an exported `ALLOW_LEGACY_TERMINAL_BRIDGE` or `USE_MEMORY_TMP`
  overrides its matching INI key. The value `1` enables the option. `LOAF_TEST_JOBS` overrides
  `[tests] jobs` with a positive worker count. Words of `loaf test` select the optional tests, such as
  `loaf test docker` or `loaf test cpu gpu`; no setting or variable does ([loaf test](cli-help.md#test)).
  The legacy bridge option runs the
  terminal-server test with ordinary internal bridges on Docker Engine 26 or 27.

[Modelfile checks](transfer.md#check-saved-modelfiles-during-export) ·
[Compose interpolation](https://docs.docker.com/reference/compose-file/interpolation/) ·
[Ollama GPU selection](https://docs.ollama.com/gpu#gpu-selection) ·
[Terminal server acceptance checks](terminal-server.md#acceptance-checks)

### Test log

Set `[tests] log_file` to choose where non-verbose `loaf test` saves its log.
Use an absolute path or a path relative to the [data folder](#data-folder).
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

## Secrets

The first `loaf run` creates the deployment's secrets and keeps them in Luntu's settings database: the first password
of the Luntu account `admin`, the terminal server key, OpenLIT's passwords and session key, and the keys that Luntu's
own services use. There are no secret files to create or copy. Each service reads only its own values, from a folder
in Luntu's volume that no other service mounts; they are not in the containers' environment, so `docker inspect` does
not show them. [`loaf secrets`](cli-help.md#secrets) and Luntu's System → Secrets page list them.

### Encrypt the secrets

Until you do this, whoever reads the settings database, or a copy of it, has every secret. After each sign-in Luntu
asks the account `admin` to write its Luntu password down and to enter it once more. When `admin` no longer exists,
is blocked or is not an administrator, Luntu asks every administrator. The request is a dialog after the sign-in and
a banner on the Configuration page. You can postpone both; a closed banner returns with the next sign-in. On the
host, `loaf secrets encrypt` does the same.

Write the password down before you confirm. Confirming encrypts every secret with a key derived from that password
and deletes the stored first password of `admin`. New and renewed secrets are encrypted without the password, so
starts, upgrades and renewals need nobody to type it.

| Somebody gets | What they learn |
| --- | --- |
| The settings database or a copy of it | No secret. They can try to guess the administrator's password offline, so choose a strong one. |
| Control of the Luntu web app | The service keys that the app itself uses. It serves the pages, so it could show a false password form. |
| Read access to the files of Luntu's command guard | The settings and the guard's own three keys |
| Control of Luntu's command guard | Every secret: it may start containers with the deployment's volumes. [What remains](threat-model.md#what-a-taken-over-command-guard-can-still-do) |
| Control of Luntu's job runner | Its two keys. It reaches Docker only through its socket proxy, which starts nothing but workers of the fixed template. |
| The Docker socket, or root on the host | Every secret |

Services that run keep a readable copy of their own secrets, so that they can start without a person. Encryption does
not protect against anyone who controls Docker on the host.

### Show, renew and recover secrets

| Task | How |
| --- | --- |
| Show a value | In Luntu, show or copy it on the Secrets page; once the secrets are encrypted, the page asks for the password. On the host, `loaf secrets -v` prints the values after that password, or after a confirmation while they are not encrypted. |
| Replace a value | Renew on the Secrets page, or `loaf secrets renew NAME`. The services that use it start again; the command names them and asks first. A replaced export password stays as a [former one](transfer.md#export-passwords). |
| Take the export password from the Luntu password | *Use Luntu password* on the Secrets page, or `loaf secrets derive`. [Encrypted exports](transfer.md#encrypted-exports) |
| Script it | `--password-stdin` reads the password from standard input. [Command options](cli-help.md#secrets) |
| Change the password | Change it in Luntu's account panel. The secrets stay encrypted, now with the new password. |
| Lost password | Run `loaf research ui-account admin` on the host, or let another administrator set a new password. |

A new password that somebody else sets, deleting the account that confirmed, or a restore that drops that account
ends the encryption: the secrets return from the services' copies, none is lost, and Luntu asks again. Encrypt them
again after you sign in.

[Accounts](../luntu/research.md#accounts) · [Design and limits](../proposals/done/secret-encryption.md)

## Settings and shipped defaults

The packaged `luntu.ini` seed carries the settings of the full system: Open
WebUI plus the optional terminal server, MCPO tools, web search, research and
insight services. Optional services start off; one connected preparation can
then give models every tool offline. This table is the only place that gives
each shipped value and the reason for it. The other guides describe what a
setting does. Change a value in Luntu's Configuration page, which also exports all settings to one file and loads such
a file for you to check and save. The internal
`cli.ini` keeps only the file-only bootstrap settings.

| Setting | Shipped | Reason |
| --- | --- | --- |
| `[launcher] namespace` | blank | One deployment per host needs no name, so Docker resources use the namespace `loaf`. |
| `[launcher] models_file` | blank | The `models.ini` of the highest settings layer applies. |
| `[launcher] wait_timeout` | `300` | Covers a first start with model imports. `0` waits without a limit; at most one week, because Compose refuses longer waits. |
| `[launcher] docker_env_enable` | `false` | No file beside the settings changes the deployment unnoticed. |
| `[images] ollama_image` | `ollama/ollama:0.40.26` | The upstream base that the Ollama recipe patches. |
| `[images] ollama_image_hash` | `668c3d617fb5909328accbb74eb435e2fde5573a6b8227636c6d90fa0abf52b5` | Pins the base by digest; empty leaves the tag unpinned. |
| `[images] ollama_mode` | `cuda13` | Needs NVIDIA driver 580 or newer. Set `cuda12` in Luntu's Configuration page for drivers from 550, Debian 13's own driver package included. [Ollama build recipes](#select-an-ollama-build-recipe) |
| `[images] webui_image` | `ghcr.io/open-webui/open-webui:v0.14.3-slim` | The `-slim` tag carries chat and SQLite: about 610 MB instead of 4.6 GB for the tag without `-slim`. |
| `[images] webui_image_hash` | `89dc128359c27d7380dc6096b03a53d3a5e9740289e859086b25acd1a3762b47` | Pins the Open WebUI base by digest. |
| `[images] vllm_image` | `vllm/vllm-openai:v0.36.0` | vLLM, the inference backend of MS-SWIFT and the base of the `cuda` research worker, built only with `[luntu]`. vLLM has no switch of its own: `swift_mode` decides whether the worker has it. |
| `[images] vllm_image_hash` | `690e6f539ad5745f0637f6eb0aff180733778e80c3a15fbed66952b131456aa2` | Pins the vLLM base by digest. |
| `[images] swift_image` | `python:3.14-slim-trixie` | The Python base of the `cuda-slim` and `cpu` research workers. |
| `[images] swift_image_hash` | `6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0` | Pins the Python base by digest. |
| `[images] swift_mode` | `cuda-slim` | `cuda-slim` builds on `swift_image` with pinned vLLM wheels and uses the GPUs (9.3 GB); `cuda` builds on the complete `vllm_image` (26.8 GB); `cpu` builds on `swift_image` without vLLM and takes 2.6 GB, for hosts without a GPU. Each built variant stays until you delete it; Luntu's Images page switches between them. [Research](../luntu/research.md#export-a-checkpoint) |
| `[images] terminal_server_image` | `ghcr.io/open-webui/open-terminal:0.19.5-slim` | Pinned, so that the provisioner's adaptations match its API. |
| `[images] terminal_server_image_hash` | `43cfa27f5cfa271f1806838040de3b33e9494274893f3a175a9dd164b4f6605b` | Pins the Open Terminal base by digest. |
| `[images] web_search_image` | `searxng/searxng:2027.1.1-d2cb973ba` | Pinned for repeatable builds. |
| `[images] web_search_image_hash` | `2ed146987413cda5e82eda3406d5d4e037a5adb2b7b8ab6d43a116761412c3b1` | Pins the SearXNG base by digest. |
| `[images] openlit_image` | `ghcr.io/openlit/openlit:2.3.0` | OpenLIT, built only with the insight profile (about 590 MB with loaf's gate). |
| `[images] openlit_image_hash` | `c12a8ec017f6edb6f977471f8455f8a0408b77fa1a532cbf140dfacf8e1d6cc9` | Pins the OpenLIT base by digest. |
| `[images] openlit_clickhouse_image` | `clickhouse/clickhouse-server:26.12.14.7` | OpenLIT's ClickHouse, built only with the insight profile (about 900 MB). |
| `[images] openlit_clickhouse_image_hash` | `a26299cbd773b278125b46f692609c7472f1f49cb4713d4b6a2e649b9f0a66fa` | Pins the ClickHouse base by digest. |
| `[images] telemetry_image` | `otel/opentelemetry-collector:0.167.0` | The OpenTelemetry Collector whose binary the telemetry image copies; built only with `[openlit] telemetry_enabled`. A newer 0.x release may rename metrics that `loaf status` reads. |
| `[images] telemetry_image_hash` | `5aa3a4501ec3748a48ec7bc1558ce8803d8250f3f859cd8fbc789f3f771dac83` | Pins the collector base by digest. |
| `[images] mcpo_version` | `0.0.21` | The MCPO release. The shipped one builds from the lock inside loaf. Another one is locked with hashes once, online, by `loaf upgrade mcpo` (or Luntu's Images page), into `mcpo.lock` in the settings folder; the lock travels with the config export and later builds, also offline, reuse it. Offline without a lock the build refuses. |
| `[images] dataprep_image` | `python:3.13-slim-trixie` | The Python base of the `loaf/dataprep` worker (`[luntu] prepare`). It must stay Python 3.13, which the locks of Docling and Data-Juicer resolve for (a hold: Data-Juicer pins dill 0.3.8, which fails on Python 3.14 and later). |
| `[images] dataprep_image_hash` | `8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f` | Pins the dataprep Python base by digest. |
| `[images] docling_version` | `2.159.1` | The Docling release of the worker. The shipped one builds from the lock inside loaf. Another one is locked with hashes once, online, by `loaf upgrade dataprep` (or Luntu's Images page), into `docling.lock` in the settings folder; the lock travels with the config export and later builds, also offline, reuse it. Offline without a lock the build refuses. A release may rename operators or models, and its dependencies must fit PyTorch 2.14.0, which loaf holds. |
| `[images] datajuicer_version` | `1.6.5` | The Py-Data-Juicer release of the worker, locked like Docling into `datajuicer.lock`. The build checks that every operator of the recipe loads. |
| `[images] gitleaks_version` | `8.30.1` | The gitleaks release of the worker. Another one is locked online into `gitleaks.lock`, which holds the SHA-256 of its `linux_x64` archive from the release's checksums file; the build verifies the download against it. The rules stay loaf's pinned `gitleaks.toml`. |
| `[ollama] context_length` | `16384` | Leaves room for tool definitions and command output; a larger context uses more memory. |
| `[ollama] startup_timeout` | `60` | Ollama's API answers within seconds; a broken start ends before imports wait on it. |
| `[ollama] cuda_visible_devices` | blank | Ollama uses every NVIDIA GPU. |
| `[ollama] gpu_platform` | `auto` | For `ollama_mode = rocm`: detects native Debian or WSL2 from the kernel. |
| `[ollama] rocr_visible_devices` | blank | Ollama uses every AMD GPU. |
| `[ollama] rocdxg_dir` | `/opt/rocm` | ROCm's own installation directory. |
| `[openwebui] enabled` | `true` | Turns the chat interface on or off. Off, the terminal server, MCP tools and web search wait while keeping their settings. |
| `[openwebui] bind_address` | `127.0.0.1` | Only this host reaches Open WebUI. Another address needs `auth = true`. |
| `[openwebui] port` | `3000` | Open WebUI's usual port. |
| `[openwebui] auth` | `true` | Accounts keep chats and terminal folders apart. The terminal server, MCPO and any non-loopback address require sign-in. |
| `[openwebui] api_keys_enable` | `true` | Editor integrations use personal Open WebUI API keys. |
| `[openwebui] mcpo_tools` | `all` | Models use every prepared tool without per-model setup. |
| `[openwebui] subagents` | `true` | Models can hand self-contained parts of a long task to subagents. |
| `[openwebui] subagents_max_concurrent` | `2` | Keeps one GPU responsive for the main chat. |
| `[openwebui] subagents_max_background` | `1` | Bounds background runs once they are allowed. |
| `[openwebui] code_execution` | `true` | Pyodide runs Python in the browser, without a server or network. |
| `[openwebui] image_generation` | `false` | Needs a provider that the administrator configures. |
| `[openwebui] image_prompt_generation` | `true` | Ready once image generation has a provider. |
| `[openwebui] video_generation` | `false` | Needs a provider that the administrator configures. |
| `[openwebui] video_timeout` | `900` | Video jobs take minutes. |
| `[openwebui] video_poll_interval` | `5` | Checks a job's state every few seconds. |
| `[openwebui] disable_startup_config_sync` | `false` | The Luntu settings database stays the one source of these WebUI settings; each start replaces admin panel changes. |
| `[online] enabled` | `true` | One switch for the deployment: online allows internet access, downloads, image builds and upgrades; offline turns them off. Web search stays runnable offline but is then local network only. `loaf run online`/`offline` and Luntu's Overview switch it. |
| `[transfer] backup_dir` | `exports` | Folder of the exports; a relative path starts at the data folder of the deployment. |
| `[transfer] default_export` | `backup` | What an export without type names saves: purposes (`transfer`, `local`, `backup`) or archive types. A full backup leaves out nothing that was made here; `models-training` grows with every training. [Default selection](transfer.md#default-selection) |
| `[transfer] default_images_included` | `ollama, open-webui, open-terminal, mcpo, web-search, swift, insight` | The image groups of an export without type names. Every group is on; `swift`, the MS-SWIFT worker image, is the largest. |
| `[transfer] encrypt_exports` | `false` | Encrypts each export with the export password; see [Encrypted exports](transfer.md#encrypted-exports). |
| `[transfer] compression_level` | `4` | Balances archive size and compression time. |
| `[transfer] archive_version_min` | `7` | Format 7 is the one this release writes and the oldest one it accepts. |
| `[open_terminal] enabled` | `false` | Off in the shipped defaults. `true` gives models a shell, compilers and package installation. |
| `[open_terminal] apt_source_file` | blank | Chat containers use the image's own APT sources. |
| `[open_terminal] apt_repository_dir` | blank | No local repository is mounted. System → Images has a “Use configured APT sources (Open Terminal)” build option for these two settings; it needs the terminal server enabled. |
| `[open_terminal] apt_keep_default_sources` | `false` | Chat containers install packages from Debian's mirrors wherever the host has a route. |
| `[open_terminal] network` | `local` | Commands reach what the host reaches, such as package mirrors and LAN services. `isolated` suits untrusted input; `run` prints a note. |
| `[open_terminal] webui_access` | `admins` | Administrators decide whether the other accounts get a terminal. |
| `[open_terminal] tool_palette` | `standard` | Models get Open Terminal's file tools besides the command tool. |
| `[open_terminal] cpus` | `2` | Builds have room without slowing Ollama. |
| `[open_terminal] memory_mib` | `2048` | Compilers and test suites fit; a runaway command cannot exhaust the host. |
| `[open_terminal] max_workspaces` | `45` | Bounds the running containers of all accounts together; idle ones stop and free their slots. |
| `[open_terminal] subnet` | `198.19.0.0/20` | One range for all chat containers, from a benchmarking range that private networks do not use. |
| `[open_terminal] max_workspaces_per_account` | `3` | One account, or a model that a prompt steers, cannot take every slot. |
| `[open_terminal] root` | `false` | Commands run as the account's user; `sudo` allows only `apt`, `apt-get`, `apt-cache` and `dpkg`. Packages can still change the whole container, so this prevents mistakes, not a determined model. |
| `[open_terminal] idle_seconds` | `900` | Idle containers stop after 15 minutes and keep their files. |
| `[open_terminal] command_seconds` | `900` | Ends forgotten or runaway commands. |
| `[open_terminal] command_wait_seconds` | `120` | Most commands return their output in the same tool call. |
| `[open_terminal] volume_driver` | `local` | Docker's own driver. A quota-capable driver can limit the user volume. |
| `[open_terminal] volume_options` | `{}` | Docker's own driver needs no options. |
| `[mcpo] enabled` | `false` | Off in the shipped defaults. `true` gives models the prepared tools, by default the Time and Date tool. |
| `[mcpo] config_file` | `mcpo.json` | The definition stays in the selected configuration directory. |
| `[mcpo] npm_registry` | `https://registry.npmjs.org/` | The public registry serves the preparation; a LAN mirror can replace it. |
| `[searxng] enabled` | `false` | Off in the shipped defaults. `true` lets models search the web. SearXNG sends queries to third-party search engines whenever the host has a route, also with the offline profile; `run` prints a note. |
| `[searxng] confirmation` | `true` | Each search asks first, because its query leaves the host. |
| `[searxng] language` | `all` | Results are not limited to one language. |
| `[searxng] result_count` | `5` | Enough sources for an answer without filling the context. |
| `[luntu] enabled` | `false` | Builds the MS-SWIFT worker image of `[images] swift_mode` with `loaf build` and turns on `loaf research list`, `loaf research export` and `loaf research measure`. Exports then save the research training volume with `models-training` and the worker image with the `swift` group. Serving-only deployments stay light. [Research](../luntu/research.md#export-a-checkpoint) |
| `[luntu] port` | `3002` | Host port of Luntu's sign-in gate, which listens on `127.0.0.1` only. |
| `[luntu] sources_dir` | `data/datasets` | The folder of dataset sources: each subfolder is one source, which Luntu lists at `/sources`, read-only, without a copy. Relative to the project (the system deployment: to its data directory, `/var/lib/loaf/datasets`); loaf creates the default folder when Luntu starts. Blank turns it off, and Luntu then takes only uploads. [Datasets](../luntu/research.md#datasets) |
| `[luntu] prepare` | `false` | `true` builds the `loaf/dataprep` image with `loaf build` (about 10 GB with CUDA) and lets Luntu prepare a source subfolder that holds documents, code or tables into a training corpus, offline: Docling converts, gitleaks drops files with secrets, Data-Juicer cleans. Needs `sources_dir`. [Prepare](../luntu/research.md#prepare-a-source-folder) |
| `[luntu] gpus` | `all` | The GPUs that Luntu's runner gives to training jobs, one training job at a time on them: `all`, `none` (training on the CPU) or indices such as `0,1`. [GPUs](../luntu/research.md#gpus) |
| `[luntu] lotse` | `false` | `true` lets training steps run [Lotse](../luntu/research.md#lotse) modules, which limit what fine-tuning and continued pre-training forget: the job runner then starts `python -m lotse train` around MS-SWIFT with the same arguments. Needs `[luntu] enabled`. No image is built for it: loaf copies its pinned Lotse release into the training volume while research is enabled. Off, a step with modules is refused with that reason. |
| `[luntu] lotse_plugins` | blank | A host folder with the administrators' own Lotse modules, one `<id>.py` with a literal `MANIFEST` each. Relative to the project like `sources_dir`. Each start of Luntu copies its files beside the Lotse release and removes the copies of files that left the folder; the Configuration page names every plugin that Lotse left out and why. Blank adds none. [Lotse](../luntu/research.md#lotse) |
| `[luntu] lotse_trl` | `false` | `true` lets training steps choose TRL as their training backend instead of MS-SWIFT, which is always on. Needs `[luntu] lotse` and the TRL image, which this release does not build yet: until then the Configuration page and the Lotse panel show TRL as not built, and a step on TRL does not start. A step never falls back to MS-SWIFT. [Lotse](../luntu/research.md#lotse) |
| `[luntu] lotse_engine` | `false` | `true` lets training steps choose the Lotse engine as their training backend. Needs `[luntu] lotse`, an NVIDIA GPU and an engine build in `lotse_engine_dir`; it runs in the MS-SWIFT worker image. Each missing part is named as the engine's state. [Lotse](../luntu/research.md#lotse) |
| `[luntu] lotse_vllm` | `false` | `true` lets Lotse modules that generate text use vLLM instead of the model's own generation. vLLM cannot train. Needs `[luntu] lotse` and a GPU variant of the worker image (`swift_mode` `cuda-slim` or `cuda`). [Lotse](../luntu/research.md#lotse) |
| `[luntu] lotse_engine_dir` | `data/lotse-engine` | The host folder of the Lotse engine build: `engine.json` with the engine's version, the Lotse version that it belongs to and the SHA-256 of each file, and the files that it names. Relative to the project like `sources_dir`. A missing folder makes the engine unavailable and never stops a start of loaf. [Lotse](../luntu/research.md#lotse) |
| `[openlit] telemetry_enabled` | `false` | Forwards Open WebUI's chat traces to OpenLIT. [Insight](insight.md) |
| `[openlit] telemetry_retry_seconds` | `120` | How long the OTLP exporter retries a failed request, from 5 to 3600 seconds. |
| `[openlit] enabled` | `false` | Starts OpenLIT and its ClickHouse database with the serving profile. Switch it in Luntu under Configuration, General. |
| `[openlit] port` | `3001` | Host port for the OpenLIT UI. |
| `[openlit] bind_address` | `127.0.0.1` | The UI answers only on this host. |
| `[openlit] url` | blank | OpenLIT at `bind_address:port`. `https://NAME` puts it behind a TLS reverse proxy: its sign-in redirects there, and `loaf integration nginx` or `apache2` prints its site. [Insight](insight.md#dashboards-behind-a-reverse-proxy) |
| `[tests] log_file` | blank | Non-verbose runs log to the deployment's test directory. |
| `[tests] jobs` | `2` | Independent tests of the Docker, network, CPU, GPU, browser and power-loss parts that run at once; `1` runs them one after the other. |
| `[tests] allow_legacy_terminal_bridge` | `false` | The tests check the production isolation, which needs Docker Engine 28. |
| `[tests] use_memory_tmp` | `false` | Model scratch space stays on disk in `/var/tmp`. |
| `[package] system_config_dir` | `/etc/loaf` | The Debian location for host configuration. |
| `[package] system_data_dir` | `/var/lib/loaf` | The Debian location for program state. |
| `[package] system_create_test_repository` | `false` | Needs a connected build host with the terminal image. |
| `[package] code_signature_fail_allow` | `false` | A changed or damaged installation does not run. |
| `[package] code_signature` | `integrity` | Works with every build, also one signed with a temporary key. `loaf setup signature-key` switches to `authentication`. |
| `[package] code_signature_key_sha256` | blank | `loaf setup signature-key` pins it. |
| `[package] code_signature_key_url` | `https://github.com/lfech/local-ai-ferry/releases/download/v%RELEASE%/loaf-signing-key.pem` | Each GitHub release publishes the public signing key of its own release there; `%RELEASE%` is replaced with the current release number when settings load. |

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
| `ollama-download` | [ollama](../../python-package/src/loaf/data/docker/ollama/), stage `ollama-online` | Modelfile exports in the download profile |
| `ollama-offline` | [ollama](../../python-package/src/loaf/data/docker/ollama/), stage `ollama-offline` | Startup imports and inference in the offline profile |
| `open-webui` | [open-webui](../../python-package/src/loaf/data/docker/open-webui/Dockerfile) | Browser interface; offline profile |
| `ollama-connected` | Same image as `ollama-offline` | Startup imports and inference with outbound internet access |
| `open-webui-online` | Same image as `open-webui` | Browser interface with outbound internet access |
| `terminal-server-proxy`, `luntu-guard-proxy`, `luntu-runner-proxy` | [luntu](../../python-package/src/loaf/data/docker/luntu/) | The Docker socket proxies, the only services with the host's Docker socket. [Threat model](threat-model.md) |
| `terminal-server` | [terminal-server](../../python-package/src/loaf/data/docker/terminal-server/Dockerfile) | Optional per-user Open Terminal provisioner. [Setup](terminal-server.md) |
| `mcpo` | [mcpo](../../python-package/src/loaf/data/docker/mcpo/) | Optional MCP tool proxy. [Setup](mcpo.md) |
| `searxng` | [searxng](../../python-package/src/loaf/data/docker/searxng/) | Optional web search. [Setup](web-search.md) |
| `luntu-ui`, `luntu-gate`, `luntu-guard`, `luntu-runner` | [luntu](../../python-package/src/loaf/data/docker/luntu/) | Luntu, the research web UI, its sign-in gate, its command guard and its runner of training jobs. [Research](../luntu/research.md) |
| `insight-telemetry`, `insight-openlit`, `insight-openlit-clickhouse` | [telemetry](../../python-package/src/loaf/data/docker/telemetry/), [insight-openlit-app](../../python-package/src/loaf/data/docker/insight-openlit-app/), [insight-openlit](../../python-package/src/loaf/data/docker/insight-openlit/) | Chat trace collection and the OpenLIT dashboards. [Insight](insight.md) |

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

### GPU kernel cache

The CUDA 13 build of Ollama carries its GPU kernels only as PTX (measured with 0.40.18), which the driver compiles for the GPU
when a model first uses them. Both serving services keep the compiled kernels in `cache/cuda/` of the `models` volume
(`CUDA_CACHE_PATH=/ollama/cache/cuda`, `CUDA_CACHE_MAXSIZE=4294967296`, the driver's limit), so only the first start
on a host waits for the compilation. On an RTX 4070 Ti SUPER the first answer of a new container took about 100 s
without the cache and under 3 s with it; the cache of one model is about 25 MB.

The driver does not check its cache: an entry that a crash or power loss left short fails every model load with
`device kernel image is invalid`. The startup wrapper therefore marks the cache in use and removes the mark only after
a requested stop. A start that finds the mark, after a crash, a kill or a power loss, clears the cache and compiles
again.

The cache belongs to this host's GPU and driver: no export or backup carries `cache/`, and an import keeps the
destination's. By NVIDIA's documentation the driver compiles again after a driver upgrade. `loaf docker prune --cache`
clears the cache while Ollama is stopped; `loaf docker rm volumes` removes it with the volume. ROCm serving sets no
cache: HIP builds carry code objects compiled for each supported GPU.

[CUDA just-in-time compilation](https://docs.nvidia.com/cuda/cuda-c-programming-guide/index.html#just-in-time-compilation) ·
[CUDA environment variables](https://docs.nvidia.com/cuda/cuda-c-programming-guide/index.html#cuda-environment-variables)
