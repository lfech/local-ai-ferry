# Architecture

[Project overview](../../README.md) · [Configuration](../configuration.md) ·
[Verification](testing.md)

## Deployment

The `loaf` launcher prepares Hugging Face models for Ollama and serves them
through Open WebUI on connected or disconnected hosts. The documented hosts
are native Debian and Debian in WSL2 with Docker Engine and Compose 2.26.1 or
newer. The launcher uses the Python 3.10+ standard library. The standalone
Linux amd64 executable supplies its own Python and deployment files.

Three channels deliver the same launcher: the repository for development,
the standalone executable for portable deployment directories, and the
Debian package for the system deployment. The release wheel and the Debian
package carry the standalone executable, which every backup folder includes.
The Debian launcher defaults to the system deployment from any directory,
with settings in `/etc/loaf` and data, backups and the lock in `/var/lib/loaf`.
It runs its bundled tests by default. Use `--project-dir` or `--config-dir`
to select a local project explicitly. Use `restore --with-project` to restore
into the current directory. `--system` selects the system deployment from
any channel. `loaf package` uses a source checkout for its build inputs.
Settings layer as packaged defaults, then `/etc/loaf`, then a project's
`config/config.ini`, and later layers override earlier ones. Only a project
can move or skip the system layer. Exported `OLLAMA_IMAGE`,
`OPEN_WEBUI_IMAGE`, `OLLAMA_CONTEXT_LENGTH`, `OLLAMA_STARTUP_TIMEOUT` and
`CUDA_VISIBLE_DEVICES` override the settings for Compose. Compose ignores a
project's `.env` unless `[launcher] docker_env_enable = true`, which lets its
variables override the settings too and makes `status` list the file. Every
channel carries the guides of its release for `loaf docs`. The Debian
package upgrades with apt like any package: dpkg asks before it replaces a
changed `/etc/loaf/config.ini`, and the package keeps the terminal key.

[Installation](../installation.md) · [Release executable](../installation.md#standalone-executable) ·
[Settings layers](../configuration.md#project-configuration) ·
[Overrides](../configuration.md#overrides) ·
[Debian package](../installation.md#debian-package) ·
[Upgrade the Debian package](../upgrade.md#upgrade-the-debian-package)

## CLI and Compose profiles

The Python package ships the [deployment data](../../python-package/src/loaf/data)
with one Compose file, the Ollama and Open WebUI build contexts, the optional
terminal server context and the default configuration. Both Ollama images
build from one context with a multi-stage Dockerfile for registry bases and
the bundled CPU, CUDA 12, CUDA 13 and ROCm recipes. The ROCm recipe takes
Ollama's separate ROCm build, whose upstream image BuildKit pulls only for
that recipe. Each Dockerfile and default build secret
stays inside its context, which Compose always allows Buildx to read.
`loaf setup` runs selectable parts like the types of `loaf backup`; `all`,
the default, holds every part that applies to the installation type: the
source checkout, the standalone or wheel deployment, or the Debian system
deployment. A default part that the host cannot use yet is skipped with its
reason; a named part fails with it. A part keeps what exists unless `--force` replaces it, the flag
that also confirms removals in `clean --full` and `docker rm`. `--force`
applies only to the parts named on the command line, so setup refuses it
without part names or with `all`. Setup saves a replaced settings file as
`NAME.old` in a private system temporary directory and prints its path.
Replaced guides go as a whole.

The [command reference](../cli-help.md) explains every command and option.
`loaf run offline` and `loaf run online` start a serving profile, `loaf stop`
stops one profile or, without one, every service, and `loaf restart` recreates a
profile with one Compose `up --force-recreate`. A run starts the serving
services and the enabled optional services with one Compose `up`; Compose
starts MCPO, SearXNG and the terminal server in the same pass. A stop uses one
`down` pass; project networks still used by a kept profile stay. Restart keeps CPU inference
when the running Ollama serves on CPU, which a CPU-only host needs; `--cpu`
selects it in any case, and `loaf run` without `--cpu` returns to the GPU.
Status reports the optional terminal, MCPO and web search services and checks
their images even when a service is disabled.

Both `loaf` and `python -m loaf` use the current directory for local deployments.
`--project-dir` selects another deployment. Every installation runs Compose
with its own deployment files: the source checkout's, the standalone
executable's runtime, the wheel's or the Debian package's. A project holds
only settings and data: a source checkout is one, and elsewhere the settings
that `setup` creates make one. Users reach the containers by their fixed
names with plain Docker commands.
Local configuration overrides individual packaged keys. A local model INI
supplies the entire selected list. Use `--config-dir` to select a different
override directory.
Download and `backup --export` use the selected model INI. Named sections
replace `[models.default]`. An optional `name` creates an Ollama alias, and download then removes the long
source name unless another entry selects the source without a name.

The launcher holds a per-directory OS lock across Compose transitions and
transfers. The lock file belongs to the `docker` group with mode 0660, so its
members, who all can operate Docker, share it; Linux groups cannot contain
other groups, so a separate `loaf` group would add no boundary. Root refuses
to change a project that another user owns unless `--allow-root` is given. `restart`, and `stop PROFILE` with the terminal server, ask Docker
what serves while they hold it, so no other launcher run changes the answer
before their steps; when Docker cannot answer, they report its error. The
serving and build plans validate Compose configuration before changing
services or building images. Status inspects local resources and
uses disposable, network-disabled probe containers. Archive verification
runs without Docker. Execution stops at the first failure and preserves
completed downloads and exports.
`--dry-run` describes the steps without invoking Docker; [Command output](#command-output)
explains the status lines and `-v`/`-vv`.
`--attach` follows Compose logs after the workflow releases the lock.
`--wait-timeout` controls the Compose readiness wait and defaults to 300
seconds; `0` waits without a limit. Option names are not abbreviated.

[Ollama build selection](../configuration.md#select-an-ollama-build-recipe) ·
[Terminal server](../terminal-server.md) · [Setup parts](../cli-help.md#setup) ·
[Inspect the containers](../launcher.md#inspect-the-containers) ·
[Model selection](../launcher.md#select-models) ·
[Launcher options and failure handling](../launcher.md)

## Model storage and serving

| Compose profile | Services | Networks |
| --- | --- | --- |
| `download` | `ollama-download` | Outbound `download` bridge. |
| `online` | `ollama-connected`, `open-webui-online` | Ollama uses the outbound `connected` bridge. |
| `offline` | `ollama-offline`, `open-webui` | Ollama uses the internal `inference` network. WebUI also joins `web`, `terminal-control` and `search-control`. |
| `terminal` | `terminal-server` | Internal `terminal-control` network. Compose starts the provisioner as a dependency of the serving WebUI when enabled. |
| `mcpo` | `mcpo` | Internal `mcpo-control` network shared with WebUI when enabled. |
| `web-search` | `searxng` | Internal `search-control` network shared with WebUI, plus the regular `web` bridge for outbound search-engine access. |

The loaf administrator manages accounts independently in Open WebUI and OpenLIT,
and in MS-SWIFT when it is deployed. Open WebUI reaches only Ollama.

Open WebUI depends on MCPO and SearXNG only when their profiles are active
(`required: false`), and the terminal server depends on the serving WebUI. One
`up` starts all enabled services in that dependency order.

The launcher stops services from competing profiles before switching the
shared volumes to the next profile. Startup uses local images with
`--no-build --pull never`. Each Compose service has `scale: 1`. The serving
services and the terminal server restart with Docker unless loaf stopped
them; the downloader never starts by itself.

Every Docker resource name starts with the deployment namespace, which is
also the Compose project: `loaf` by default and `loaf-NAME` for a deployment
selected with `--namespace NAME` or `[launcher] namespace`. Compose prefixes
container and network names with it,
and the volumes are `NAMESPACE-ollama` and `NAMESPACE-open-webui`, plus
`NAMESPACE-research-models` for the research models. The
images are `loaf/ollama-online`, `loaf/ollama-offline`, `loaf/open-webui`,
`loaf/open-terminal`, `loaf/mcpo`, `loaf/searxng` and the optional research worker `loaf/swift`, tagged `latest` or the
namespace name. The terminal
provisioner names its chat containers, bridges and user volume
`NAMESPACE-terminal-…` and labels them `loaf.terminal.*`. The transfer
commands use the namespace name when naming backup folders and checking
restored images. Volumes that loaf creates carry Compose's labels, so Compose uses
them without a warning.

All three Ollama services mount the Compose volume `ollama`, named
`loaf-ollama` by default, at `/ollama`. Its
`models/` directory holds manifests and blobs, including vision projectors
where supplied. Ollama registrations can use `manifests/` or `manifests-v2/`,
where tags can link to content-addressed manifest blobs.
The export helper atomically writes complete Modelfiles under
`config/`, preserving model names, tags, templates and blob references.
Changing the selection leaves existing exports and registrations in place.

Both serving profiles use the same Ollama image and startup wrapper.
NVIDIA GPU inference is the default and requires a compatible host driver
and container runtime. The default CUDA 13 recipe needs driver 580 or newer,
and the CUDA 12 recipe needs 550 or newer. The Compose service definition requests
the GPUs through a device reservation.
With `--cpu`, the launcher applies `compose.cpu.yml` to remove the GPU
requests and hide GPU devices from Ollama. CPU serving uses the same image,
volumes and startup wrapper.

`[ollama] gpu_backend = rocm` selects AMD ROCm instead of CUDA (experimental,
not yet tested on AMD hardware). It requires the `loaf-ollama-rocm` recipe; a
bundled recipe of the other backend is a configuration error. The platform is
detected from the kernel release, or set with `gpu_platform`. On native Debian
the launcher adds `compose.rocm.yml`, which maps `/dev/kfd` and `/dev/dri`; in
WSL2 it adds `compose.rocm-wsl.yml`, which maps `/dev/dxg` and binds WSL's
DXCore and the ROCDXG library and device list from `rocdxg_dir` read-only
without creating missing host paths. Both overlays reset the NVIDIA request
like `compose.cpu.yml`, which takes their place with `--cpu`. Models, volumes
and the network topology are the same for every backend; the destination of a
backup resolves its own platform. Before a run or restart changes anything,
the launcher checks that the mapped host files exist. After the start, it
requires a ROCm device in Ollama's GPU discovery log and fails otherwise, so
a GPU request never falls back to CPU unnoticed. Status runs the same
discovery in a disposable, network-disabled probe container. Vulkan is not
implemented.

The startup wrapper waits for the local API, then recursively imports saved
`.model` files from `/ollama/config`. With no exports, Ollama serves existing
registrations. An import failure blocks backend readiness, and WebUI waits
for a healthy backend. Ollama defaults to a 16,384-token context and a
60-second API startup wait.

Both serving profiles use the same WebUI image and persist accounts, chats and
settings in the `open-webui` volume. WebUI reaches Ollama at
`http://ollama-offline:11434` in both modes using an alias in the connected
profile. WebUI is the only service with a published host port. The default
browser address is `http://localhost:3000`, backed by `127.0.0.1:3000` on
the host and port `8080` in the container.

The online profile enables Ollama cloud features and automatic WebUI
downloads by default. Offline settings disable Ollama cloud features and
suppress automatic WebUI downloads. Both WebUI profiles opt out of telemetry.
Offline WebUI's regular bridge can still provide outbound access while the
host is connected. Physical disconnection isolates the host from external
networks.

### Chat and research models

Loaf keeps two model stores with one format and one engine each:

| Store | Volume | Format | Engine | `models.ini` section |
| --- | --- | --- | --- | --- |
| Chat models | `NAMESPACE-ollama` | GGUF | Ollama for Open WebUI | `[models.chat.<name>]` |
| Research models | `NAMESPACE-research-models` | Safetensors | MS-SWIFT with vLLM | `[models.research.<name>]` |

Each section names one model by exactly one source:

| Section | Hugging Face source | Local source |
| --- | --- | --- |
| `[models.chat.<name>]` | `model_gguf = hf.co/OWNER/REPO:QUANTIZATION` with `revision_gguf`, a full 40-character commit. The quantization selects exactly one `.gguf` file of that commit. | `path` to one GGUF file. |
| `[models.research.<name>]` | `model_safetensors = hf.co/OWNER/REPO` with `revision_safetensors`, a full commit. | `path` to a folder in Hugging Face layout with `config.json`, tokenizer files and `*.safetensors` weights. |

A relative `path` is resolved against the folder of the `models.ini` that names it. The
optional chat key `name` sets the Ollama name, by default `<name>:latest`; a research model's
folder is its section name. Other keys, an unpinned or abbreviated revision, both sources or none
are configuration errors. Loaf never downloads an unpinned model.

`loaf download models` fetches the Hugging Face entries on a connected host and imports them;
`loaf import models` imports the `path` entries without network access. Importing a chat
model registers the GGUF with `ollama create` in a network-disabled Ollama container, so the
volume keeps Ollama's own layout. Importing a research model copies its files into
`<name>/` of the research volume with `loaf-model.json`, which records the source, the
revision or local origin, and every file's size and SHA-256. A different existing folder
of that name is refused. Both stores are backed up, so imported models move with
the backup like downloaded ones.

The two supported workflows are:

1. Chat directly with a chat model in Open WebUI and Ollama.
2. Train and evaluate a research model with MS-SWIFT and vLLM, export the result as a GGUF
   chat model, and use it as in workflow 1.

Workflow 2 always builds the GGUF from the research model's own safetensors, merged with
its trained adapter, with the llama.cpp converter in `loaf/swift`; it never combines an
adapter with an independently downloaded GGUF. An exported model is identified by its
GGUF SHA-256 and the training run that produced it, which the training records keep in
place of a Hugging Face revision. Quantization changes the model's behavior, so an exported
model must be re-evaluated in Ollama, and compared with its evaluation, before it is
released to other accounts.

The research worker image `loaf/swift` has two build targets, selected by `[images] swift_image` like the
Ollama recipes: `loaf-swift-cuda`, the default, with MS-SWIFT, vLLM and its GGUF plugin for NVIDIA GPUs, and
`loaf-swift-cpu`, a slim CPU-only build without vLLM that the automated tests use. Both carry the llama.cpp
converter and `llama-quantize` of one pinned commit. `loaf build` builds it only when research training is enabled.
`loaf research train`, `evaluate` and `export` run it as disposable, network-disabled containers with the research
models read-only, the datasets of `config/research/datasets/` read-only and `NAMESPACE-research-training`, which
keeps adapters, evaluations, exports and web UI outputs. `export` imports the GGUF as a chat model after a short stop of chat serving, which it restarts.
`loaf research compare` re-evaluates an evaluation's prompts with that chat model in a network-disabled Ollama
container and records the answers beside the MS-SWIFT ones; only an export with such a record for its GGUF is
releasable, as `loaf research list` shows.

The MS-SWIFT web UI runs from the same image and follows `[research.ui] enabled = true | manual | false`. It has no
accounts of its own and is never published. A sign-in gate from the same image is the only way in: it listens on the
host's loopback address and admits the accounts that the loaf administrator creates with `loaf research ui-account`.
The UI sits on an internal network that only the gate reaches, and never sees the accounts file. It has no separate
researcher workspaces and can run arbitrary commands, so it is an operator tool. It writes only to
`ui/` of the training volume, where loaf never reads release records. `loaf run insight` starts the insight services
set to `manual`, and `loaf run research` starts the web UI set to `manual`; `loaf stop insight` and `loaf stop research`
stop them while serving continues.

MS-SWIFT and vLLM use the safetensors weights; the worker image also carries vLLM's GGUF
plugin for experiments. Loaf guarantees no compatibility between these tools: a research
model works only where MS-SWIFT, vLLM, the llama.cpp converter and Ollama all support its
architecture, and an unsupported combination fails in the tool that lacks support. vLLM serves
only the research worker. It has no Compose serving profile and Open WebUI never reaches it.

[Compose definition](../../python-package/src/loaf/data/compose.yml) ·
[Separate namespaces](../launcher.md#run-a-separate-namespace) ·
[Docker resources](../cli-help.md#docker) ·
[Storage layout](../configuration.md#services-and-storage) ·
[Docker and Compose requirements](../debian.md#prepare-debian-before-disconnecting-it) ·
[CPU serving](../launcher.md#serve-on-cpu) ·
[Startup and configuration](../configuration.md#applying-changes) ·
[Networking and offline operation](../configuration.md#networking-and-offline-operation)

## Command output

Work that changes the deployment reads as a short list of actions. Each step prints one line: a short
description of what it does, in plain words and in the imperative, followed by its state in brackets.

```text
Build the local images: [ok]
Stop services from other profiles: [ok]
Start Ollama and Open WebUI with internet access: [working 0:42]
```

While a step runs, its state is `[working]`. After five seconds it shows the elapsed time, `[working 0:42]`;
when an earlier successful run of the same step took at least 15 seconds, it shows a rough bar and the time
left instead, `[#####-----] 52% ETA 0:40`. A step that reports progress adds it behind the state on a
terminal, kept short and cut to the terminal's width so that the line can be redrawn in place:

- a model download shows the latest line of its download, without the layer id and with units attached to
  their numbers, such as `45% 2.1GB/4.7GB 50MB/s 52s`;
- an image build shows how many build steps have finished out of those it knows so far, such as
  `12/30 steps done`.

When the step ends, the line ends with one of these states:

| State | Meaning |
| --- | --- |
| `[ok]` | The step did its work. |
| `[kept]` | The result was already in place, so nothing changed. |
| `[skip]` | The step did not apply this time; `--verbose` names the reason. |
| `[warn]` | The step finished, but something needs attention; a `Warning:` line says what. |
| `[fail]` | The work itself failed, as a command or a check reported. |
| `[error]` | loaf could not carry out the step. |
| `[abort]` | `Ctrl-C` interrupted the step. |

Everything that a step and its child processes write goes to its log, `dist/logs/COMPOSE.log` or the
workflow's matching log, never between the status lines. Only lines that need the user's attention, those
starting with `Note:` or `Warning:`, follow the status line of their step, and a summary such as the list of
ready services closes the command.

A failure always has the same shape, so that it stays readable: the step's line ends with `[fail]`,
`[error]` or `[abort]`; the last lines of the step's output follow, each indented as `  | text`; then
`Full output: PATH` names the shortened path of the complete log, and a last line names what failed.

```text
Start Ollama and Open WebUI with internet access: [fail]
  | Container loaf-open-webui-online-1  Started
  | dependency failed to start: container loaf-insight-openlit-clickhouse-1 is unhealthy
Full output: data/logs/run.log
docker failed (exit 1).
```

Test failures follow the same shape: the test's line ends with `FAIL`, its traceback and captured streams
are indented under `    |`, and a run without `--verbose` prints `Full output: PATH`. `Ctrl-C` stops a long
command or a test run without a traceback: the progress display is cleared, `Interrupted.` is printed,
completed test timings are saved, and `loaf test` exits with status 130. Keep these details indented and in
this order so that failures stay readable and the normal output stays one line per step.

`-v` or `--verbose` shows the live output of the steps instead of logging it,
so `loaf run`, `loaf stop` and `loaf restart` (including its
`--force-recreate` pass) stream Docker Compose's output as it arrives. The
same flag shows individual test names, full status details and the full
output of each setup part. `-vv` (or `-v -v`) additionally prints every
external command loaf calls, with its environment, for live runs and
`--dry-run` previews. More repetitions add no further output. A `--dry-run`
without `-v` describes the steps; `-v` keeps those descriptions, and `-vv`
prints the commands instead.

## Open Terminal workspaces

Only `[terminal_server] enabled = true` turns the terminal server on. The
checkout's `config/config.ini` supplies the defaults for packages built from
the checkout; the [settings table](../configuration.md#settings-and-shipped-defaults)
gives each shipped value and its reason. Set `enabled = false` in the active
configuration to disable the service.
When enabled, the launcher requires WebUI authentication and validates the
configured bearer key before serving, also in dry runs.
Open WebUI reaches the provisioner at `http://terminal-server:8000` over
the internal `terminal-control` network. A Compose override mounts the bearer
key in both WebUI services, and the WebUI image's start script presets this
connection through Open WebUI's `TERMINAL_SERVER_CONNECTIONS`. Open WebUI
stores it while it has no terminal connections, for administrators or, with
`[terminal_server] webui_access = users`, for every account. The same startup
sync rewrites the saved connection's bearer key from the configured secret on
every WebUI start; its name, enabled state, access grants and URL stay.
WebUI supplies the authenticated account and, when available, the chat
session. The provisioner authenticates the connection with the terminal bearer
key and routes file requests, model commands and terminal streams to the
corresponding runner.

Compose mounts the Docker socket in the provisioner so it can create a
container and internal bridge for each chat. Draft requests use one container
per account. The account's own requests and the model's tool calls reach the
same container. The provisioner publishes the `standard` Open Terminal tool
palette by default, using the workspace routes in the upstream OpenAPI schema.
`[terminal_server] tool_palette = reduced` advertises command execution and
status, file display and shared interactive terminal input and output. Open
WebUI uses the same workspace APIs with either palette. The provisioner answers
the system prompt request without a container and supplies instructions for
the selected palette. It directs text edits to the file tools in `standard`
and describes `run_command` for this container. It adds a wait of
`[terminal_server] command_wait_seconds` to command calls that name none, so
that a command's output comes in the same tool call. Containers start from the provisioner's image as root
with only the capabilities that `apt`, `dpkg` and `sudo` need. With
`[terminal_server] root = false`, the runner renames the image's unprivileged
account after the Open WebUI account, lets it run `apt`, `apt-get`, `apt-cache`
and `dpkg` through `sudo`, and serves every command as that user; such
containers run without `no-new-privileges`, which would block `sudo`. With
`root = true`, commands run as root with `no-new-privileges`. The mode is part
of the container revision, so a change replaces chat containers and keeps
their folders. `max_workspaces` bounds the running containers of all accounts
and `max_workspaces_per_account` those of one account; an account at its
limit first gives up one of its own idle containers. Each container has a writable
root filesystem, a bounded temporary filesystem at `/tmp`, CPU and memory
limits and an unpublished API on its own internal bridge. Docker Engine 26 and
27 use `inhibit_ipv4` to keep an IPv4 address off the host bridge. Docker
Engine 28 and newer use the `isolated` gateway mode. The `[terminal_server]`
`network` setting selects `isolated`, `host` or `local`. `isolated` keeps chat containers on
their internal bridge. `host` adds a shared internal bridge with a host-facing
IPv4 address and the name `host.docker.internal` in chat containers. Both
`host` and `isolated` have no default route. `local` attaches a
shared bridge with outbound access. Both shared bridges disable direct traffic
between chat containers. Run and restart note host or outbound access, web
search and root commands, also while Open WebUI listens only on loopback.

The provisioner forwards workspace responses with `X-Content-Type-Options:
nosniff` and adds a `sandbox` content security policy to every type that a
browser could run: all types except plain text, JSON, PDF, CSV, Markdown,
raster images, audio, video and `application/octet-stream`. An hourly sweep,
and the first after a start, removes the draft containers and user folders
of accounts that Open WebUI's `user` table no longer has, unless the table is
empty.

`apt_keep_default_sources` controls inheritance independently of the network
mode for chat containers and builds with `--with-apt-repos`. With `false`,
those operations use only their configured sources. `host` accepts an explicit
HTTP(S) source at `host.docker.internal` or a mounted file source. `isolated`
accepts mounted file repositories. The launcher uses `apt-get` to check
source syntax and enabled targets without downloading indexes.
The provisioner and runner come from the terminal image. Build or load an
updated image before restarting the service with new scripts. The
provisioner passes the configured APT source and repository as read-only
mounts. The launcher saves a generated source for the repository in
the installer cache, which the provisioner mounts read-only as well.
A container records its APT settings and network policy. A policy or mount
change replaces it on the next start. Updated source contents at the same
paths apply when the container starts again.
During the transition from host-staged scripts, the provisioner parks old
saved workspaces for file recovery. [Terminal upgrade](../upgrade.md#upgrade-an-existing-terminal-deployment)

| Folder | Storage and lifetime |
| --- | --- |
| `/home/user` | The account's folder in the deployment's single user volume, mounted as a volume subpath. A container sees no other account's folder. A short-lived container creates the folder on the account's first use. |
| `/home/chat` in a chat | Part of the chat's container, together with installed packages. An idle container stops and gives up its bridge, and both survive until the chat is deleted. A temporary chat's container is removed after `idle_seconds` and at provisioner shutdown. |
| `/home/chat` in a draft | Part of the account's draft container, not carried into the chat. |

The file browser root is `/home`. `HOME` is `/home/user`, so dotfiles persist
with the account. The default working directory is `/home/chat` in a chat and
`/home/user` in a draft. The provisioner supplies `user` and `chat` as direct
entries in Open WebUI's **Working Directory** menu alongside the account's
folder history.

The bundled deployment mounts the existing `open-webui` volume read-only in
the provisioner. It checks saved chat ownership and existence in the WebUI
SQLite database. After WebUI deletes a chat, the next successful cleanup pass
removes its container and bridge. Before it stops an idle container, the
provisioner closes the account's disconnected terminal shells through Open
Terminal's `/api/terminals`, which would otherwise keep it busy. At shutdown,
the provisioner stops the containers of saved chats and drafts and removes
those of temporary chats.
Releases before v1.0.0 migrate no terminal data from earlier layouts.

[Terminal connection](../terminal-server.md#enable-and-connect) ·
[Workspace isolation and limits](../terminal-server.md#workspace-policy) ·
[Package mirror](../terminal-server.md#package-mirror-for-image-builds) ·
[Install packages in a chat](../terminal-server.md#install-packages-in-a-chat) ·
[Files and working directory](../terminal-server.md#use-the-terminal-from-a-model) ·
[Workspace lifecycle](../terminal-server.md#workspace-policy)

## MCPO tools

The MCPO service starts only with `[mcpo] enabled = true`.
The MCPO part of `loaf download` installs pinned npm packages and Python
wheels in a disposable preparation container. A second network-disabled
container probes them before publication. Both serving profiles use the
prepared generation. The runtime mounts it read-only
from the deployment's `mcpo` volume and mounts its state directory
separately for writes. Open WebUI connects over an internal bridge using
the deployment's bearer key. [MCPO setup and definitions](../mcpo.md)

## Web search

The `[web_search]` service runs a pinned SearXNG image in the
`web-search` profile. Open WebUI reaches it at `http://searxng:8080/search`
over the internal `search-control` network; SearXNG uses the regular `web`
bridge for outbound search-engine access and publishes no host port. When
enabled, the WebUI startup sync writes the stored `web.search` rows and enables
the global `models.default_metadata` web search capability; a model's own
settings still win. SearXNG serves JSON and runs without its rate limiter
because only WebUI reaches it. The per-request confirmation can be replaced by
an equivalent dismissible WebUI banner, and the same sync keeps the choice
current. The `images` backup type carries `loaf/searxng` when the service is
enabled. [Web search](../web-search.md)

## Backup and restore

`loaf backup` publishes one `YYYYMMDD-HHMM_local-ai-ferry/` folder per
successful run in the default deployment. The folder has the archive and the
standalone `loaf` launcher that can restore it; a folder is recognized by an
archive whose first member is `loaf.json`. The archive is a gzip-compressed
tar. `loaf.json` records the archive format, the namespace name, the
launcher's size and SHA-256 hash, and one item per type with each member's
path, size and SHA-256 hash. Each type adds one
plain tar member; `terminal` adds its volume and the bearer key as separate
members. These hashes reveal damage, not deliberate changes, so backup and
`backup --verify` print the SHA-256 of the archive and the launcher for a
comparison over another channel; `restore --sha256` and `backup --verify
--sha256` refuse an archive file with another hash before any change. A backup made with `--no-terminal-server` records that in
`loaf.json`. Readers learn the types from `loaf.json` before any payload.

| Type | Contents | Restore |
| --- | --- | --- |
| `source` | Git history and working files of a source checkout, without settings, installer caches or the virtualenv. | Into the project directory, replacing archived files and keeping others. |
| `config` | Settings, saved Modelfiles and APT source files, without the terminal key. Links stay links and must point to another archived configuration file. | Into the configuration directory by single-line edits, keeping the backup's namespace and, in the system deployment, its terminal key path. |
| `installers` | Python wheels for the launcher and its tests, the pinned test requirements, NVIDIA and Docker Debian packages, and the standalone Python runtime downloads of a source checkout's executable builds, the same for every channel. | Into `data/install-cache/` in a checkout or `dist/install-cache/` in other deployments. |
| `images` | The three core Docker images, the matching Open Terminal and MCPO images, the SearXNG image when enabled and available locally, and the research worker image when research training is enabled. | `docker image load`. |
| `models` | The Ollama manifests and saved Modelfiles, streamed before the blobs they name. | Unpacked inside the volume, new blobs renamed into place, the rest merged by `rsync`; `--delete` mirrors. |
| `webui` | The Open WebUI volume. | Into a new or empty volume. |
| `terminal` | The user volume with each account's `/home/user` folder and the terminal bearer key. Chat containers stay behind. | A new or empty user volume with its ownership labels, and the key. Implies `webui`. |
| `mcpo` | The selected definition and the MCPO volume with installed tools, locks, state and the bearer key. | A new or empty MCPO volume and the recovered definition. |
| `research-models` | The research model volume with each model folder and its `loaf-model.json`. | A new or empty research model volume. |
| `research-training` | The research training volume with adapters, evaluations, exports and their manifests. | A new or empty research training volume. |

The aliases are `project` for `config` and `installers`, and `volumes` for
`models`, `webui` and, with the terminal server enabled, `terminal`. Without
type names, backup saves every available type: `source` only from a checkout
and `terminal` only with the terminal server enabled and `[terminal_server]
include_in_backup = true`, the default, because Open WebUI's saved connection
needs the key. `--no-terminal-server` leaves out the terminal image and type;
restoring such a backup disables the terminal server in the restored settings
and removes loaf's saved terminal connection from the restored WebUI data
with the network-less WebUI image. `--no-mcpo` leaves out the MCPO image and
type. `--no-web-search` leaves out the SearXNG image; restoring such a backup
disables web search. Restore recovers everything in the archive. Backup stops all project services before
capturing `webui` or `terminal`, and only the downloader for `models`. Model
snapshots tolerate the selected deployment's serving backend. All Docker
operations use disposable, network-disabled containers from the local
downloader image; neither direction copies the model store first.

Restore reads `loaf.json`, refuses formats outside `[transfer]
backup_version_min` to the release's format and named types missing from the
archive; an alias selects the types of its group that the archive contains.
It checks the Docker preconditions that `loaf.json` determines before it reads
the archive, then every member against `loaf.json` before any change. A
launcher with another hash than the recorded one only gets a warning. It validates volume paths, links, image tags and model manifests
while reading each member once, refuses target volumes that are in use, hold
data or carry other ownership labels, and a different existing terminal key,
and applies types in the order of the table. `backup --verify` runs the same
member checks on the stream, without Docker or temporary copies. Both read
an archive from standard input or a pipe once, so a backup can come
directly from `ssh`. Links stay
inside their type: `config` links point to archived configuration files,
`source` links stay in the checkout, and volume links stay in their volume;
in an account's home, absolute links keep their meaning inside the chat
container, while an account folder itself may not be a link. Backup refuses
others. Only `source`,
`installers`, `models`, `research-models` and `research-training` restore into another namespace. Restore starts services only when
Modelfile replay is enabled. After restoring `models`, `--import` starts
offline Ollama alone and applies saved Modelfiles. Add `--cpu` to run the
replay on CPU. The optional backup `--export` step refreshes selected cached
Modelfiles before capturing `models`. Both options run under the transfer's
project lock. A prepared compatible host can restore and start offline
without network access.

Restored settings and installers are owner-only. In the system deployment
they are readable by the group of `/etc/loaf` and `/var/lib/loaf`, the
`docker` group after installation, and new directories are 0750 with that
group. The terminal key never takes its mode from a directory: it is
owner-only in a project and readable by root and the `docker` group in the
system deployment, like the key that the package creates. Compose, run by
that group, reads it. A settings file is never restored at the key's path.

The Debian package restores a transferred backup into its system deployment.
When the package is unavailable, setup and restore in a backup folder use
the included launcher as a fallback. They make the folder the project,
move the archive and its launcher unchanged to `backup/<archive name>/`,
and keep a fallback copy at the root. Restore creates the default settings
in a project without them. To keep the backup on its media, run its launcher
from the project directory. The `terminal-server-key` setup part creates the
bearer key while the terminal server is enabled. Restore brings the key of the
`terminal` type. Standalone setup recovers `installers` for its `docker`,
`toolkit` and `test-packages` parts; `test-packages` installs the pinned test
wheels from the archive, which a standalone runtime puts into a private
`dist/tests/packages` target.
Restoring `source` replaces existing files with the archived ones and puts
them back if publishing fails; guides that standalone setup exported give way
to the checkout's `docs/` as a whole. Standalone setup exports guides only
outside a source checkout.

Source setup installs `loaf` in the checkout's virtualenv and caches Python
wheels in `data/install-cache/wheels/`, the Debian venv packages of the host
Python in `data/install-cache/deb/python/` and matching NVIDIA Toolkit
installers in `data/install-cache/deb/nvidia/`. The APT test repository for
chat terminals lives in the installer cache's `deb/test-repository/`. Backups
carry the whole installer cache in the `installers` type. On Debian 12 or 13,
the `docker` part prepares Engine, CLI, Compose, Buildx and their
required packages with a local APT index under the installer cache's `deb/docker/`.
Debian 13 uses its own Docker packages. Debian 12 uses Docker's repository,
trusted through a pinned key, with a private APT state. Each Docker cache targets one Debian release and
package architecture. Standalone setup can install matching packages from
the backup with the same parts.

Checkout builds publish release artifacts in `data/dist/`. The checkout
test runner stores its timing history in `data/tests/`.

[Model transfer](../transfer.md#transfer-models-between-existing-deployments) ·
[Backup and restore](../transfer.md) · [Restore behavior](../transfer.md#restore-behavior) ·
[Backup recovery](../transfer.md#debian-restore) ·
[Debian installation](../installation.md#disconnected-debian-installation)
