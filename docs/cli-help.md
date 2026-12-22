# loaf command reference

[Project overview](../README.md)

This page is the one place that explains each command and option. The other
guides describe workflows and link here.

```text
loaf [GLOBAL OPTIONS] COMMAND [OPTIONS]
```

`--project-dir PATH` or `--system` selects the project; they exclude each
other. Without them, `loaf` uses the current directory if it is a project, then
the project that holds the activated virtualenv. Otherwise it stops and names
both options. `loaf --help` lists commands and global options, and
`loaf COMMAND --help` its subcommands or arguments first, then its options and
the global options. Options can appear before or
after the command. Relative paths start at the shell's current directory.
Write option names in full; `loaf` does not accept abbreviations.

```bash
loaf --help
loaf run offline --help
loaf integration systemd --help
```

## Global options

| Option | Effect |
| --- | --- |
| `-h`, `--help` | Print help for `loaf`, a command, an integration or a `docker` command and exit. |
| `--project-dir PATH` | Select the checkout or deployment explicitly. The default is the current directory if it is a project, then the project that holds the activated virtualenv, such as a source checkout. Setup always prepares the current directory. Not with `--system`. Setup and import can adopt an export folder as the project. [Debian import](transfer.md#debian-import) |
| `--system` | Select the Debian package's system configuration and data directories. This is the Debian launcher's default from any directory. [Debian package](installation.md#debian-package) |
| `-v`, `--verbose` | Show the live output of each step. `run`, `stop` and `restart` (including its `--force-recreate` pass) stream Docker Compose's output; with `test`, add each suite and with `-vv` each case; with `status`, the AMD GPU details; with `setup`, the full output of each part. Use `-vv` (or `-v -v`) to also print every external command loaf calls, with its environment. |
| `--allow-root` | Let root change a project that another user owns. Without it, a command that writes to the project refuses to run as root there, because the user could not change root's files afterwards: run it as that user, who needs [Docker access](debian.md#docker-access). `status`, `integration`, `docker ps` and dry runs need no option. |
| `--version` | Print `loaf` and the release, and exit. Takes no command; [`loaf version`](#version) adds the installation details. |

The standalone executable also accepts `./loaf --license` to print its
bundled license notices and source locations.

[Standalone license](releases.md#standalone-license)

## Shared options

Each command lists the shared options it uses.

| Option | Effect |
| --- | --- |
| `--config-dir PATH` | Use PATH for the project's settings instead of `config/`. Packaged defaults supply unset values. [Settings layers](configuration.md#project-configuration) |
| `--namespace NAME` | Select the separate deployment namespace `loaf-NAME`. Use `--namespace=` for the default namespace `loaf` instead of the configured one. [Separate namespaces](launcher.md#run-a-separate-namespace) |
| `--dry-run` | Preview the operation without invoking Docker or taking a project lock. It refuses what a real run would refuse. Add `-v` to see the planned Compose commands. |
| `-a`, `--attach` | Follow new Compose logs after a successful operation. Commands that start services follow those services; others follow the selected deployment. Press Ctrl+C to leave the log view with services still running. |
| `--wait-timeout SECONDS` | Override `[launcher] wait_timeout`, the readiness wait for service startup. `0` waits without a limit; negative values are refused. The packaged default is 300 seconds. On a terminal, Compose shows each service's elapsed time; other output gets a line every 10 seconds. |
| `--models-file PATH` | Select a model INI for this run. It overrides `[launcher] models_file`. [Model selection](launcher.md#select-models) |
| `--backup-dir PATH` | Override `[transfer] backup_dir`, where `backup` writes and `restore` finds backup folders. The packaged default is `exports/` relative to the project. Use either `--backup-dir` or `--archive`. |
| `--archive PATH` | Select an explicit archive or export folder, as specified by the command. `import` and `export --verify` also read `-`, standard input, or another pipe, for example `ssh host cat backup.tar.gz \| loaf import --archive -`. They read it once, while they check and stage it. |

During a run, `loaf` reports the major steps and keeps the progress of Docker
and Ollama visible. Transfers report bytes and throughput.

## Select command parts

Use a bare name or `+NAME` to add a part, archive type, resource type or
package target. Start with `-NAME` to remove a part from the command's
default set. Starting with an addition selects from an empty set. Further
additions and removals are applied in order. The selected parts execute in
the command's usual order.

```bash
loaf export -models --dry-run
loaf import +project --archive /media/ferry/export-folder --dry-run
loaf download -mcpo --dry-run
loaf setup -toolkit -apt-repository --dry-run
loaf package -binary --dry-run
loaf docker rm -volumes --dry-run
```

Selecting `terminals` also selects `chats`. Removing `chats` also removes
`terminals`. The `--no-terminal-server` and `--no-mcpo` export options
also affect the saved images and what import disables.

## Commands

### setup

Prepare a deployment in parts. Without part names, or with `all`, setup runs
every part that applies to the installation: the source checkout, the
standalone executable or a wheel installation, or the Debian package's system
deployment. A default part that the host cannot use yet, for example Docker
packages on another distribution or the APT test repository before the
terminal image exists, prints the reason and is skipped. Setup lists the
skipped parts at the end. A part named on the command line fails with that
reason instead. Parts run in the order of the list below.

Each part shows one status line, such as
`Create the terminal server key: [working]`, which ends as `[ok]`,
`[skipped]` with the reason, or `[failed]`. The paths and hints that a part
reports follow its line. The output of package managers and builds goes to
`logs/setup.log` in the deployment's data directory, which the last line names;
each setup replaces the previous log. A failed part also shows the end of its
output. `loaf --verbose setup` shows the full output instead. APT installs run
without questions and keep locally changed configuration files; sudo asks for
its password on a line of its own.

| Part | Effect | Checkout | Standalone or wheel | Debian system |
| --- | --- | --- | --- | --- |
| `docker` | Caches Docker Engine, Compose and Buildx packages on Debian 12 or 13 and installs them as needed. [Docker packages](debian.md#install-docker-and-cache-its-packages) | Yes | Yes | Yes |
| `toolkit` | Caches the NVIDIA Container Toolkit packages in the installer cache and installs them as needed. [NVIDIA toolkit](debian.md#install-the-loaf-command) | Yes | Yes | Yes |
| `venv` | Checkout: creates or repairs `.venv` and caches the Debian packages that give the host Python its venv support. Debian package: creates the user's test virtualenv `.test-venv-UID` in `/var/lib/loaf`. | Yes | No | Yes |
| `wheels` | Caches the launcher wheel and its build requirements in the installer cache. [Python installation offline](installation.md#prepare-python-installation-offline) | Yes | No | No |
| `editable` | Installs the checkout's launcher into `.venv` in editable mode from the cached wheels only. | Yes | No | No |
| `test-packages` | Caches the pinned test packages as wheels and installs them for `loaf test`. [Test packages](installation.md#test-packages) | Yes | Yes | Yes |
| `config` | Creates the project's settings: a `config.ini` with every key commented out, a copy of the model list in effect, and empty `config.local.ini` and `models.local.ini` files with comments for this deployment's own changes. [Settings files](configuration.md#project-configuration) | Yes | Yes | Named |
| `docs` | Writes the guides of the release to `docs/`. A source checkout carries its own guides. | No | Yes | Named |
| `terminal-server-key` | Creates the configured terminal server key with owner-only permissions. Run in or with an export folder, it takes the export's key, which the export's Open WebUI data uses. Without the part name, setup skips it while the terminal server is disabled. [Terminal server key](terminal-server.md#enable-and-connect) | Yes | Yes | Yes |
| `insight-key` | Creates the passwords and keys of the enabled OpenLIT once and never replaces them, because its database keeps the first ones. Adds entries introduced by later versions to an existing file. With OpenLIT disabled there is nothing to create. [Insight](insight.md#enable-insight) | Yes | Yes | Yes |
| `apt-repository` | Builds the local APT test repository from the built terminal image in the installer cache's `deb/test-repository/`, which exports carry, and names the guide that explains its settings. It needs network access. Without the part name, setup skips it while the terminal server is disabled or its image is missing. [APT file repository test](terminal-server.md#apt-file-repository-test) | Yes | Yes | Yes |
| `signature-key` | Downloads the release's public signing key from `[package] code_signature_key_url`, prints its SHA-256, and pins it with `code_signature = authentication` in the deployment's `config.ini`. It refuses a key that did not sign the running installation, and replaces a different pinned key only with `--force`. A wheel deployment has no signature. [Code signature checks](configuration.md#code-signature-checks) | No | Named | Named |

"Named" parts run only when named: the Debian package prepares the system
settings and guides itself, and `signature-key` downloads. Naming a part that
does not apply to the installation is an error that lists the parts that do.

A part keeps what already exists: settings files, guides, a key or a test
repository. It says so and names `--force`, which replaces them for the
parts named on the command line; `setup --force` without part names, or with
`all`, is refused. Setup prints the temporary path of each replaced settings
file. Guides are replaced as a whole, files that you added to `docs/`
included. Guides of the same release need no replacement. The virtualenvs and
the installer caches are updated in place.

Every installation uses its own deployment files: the Compose file, the build
contexts and the packaged defaults that `loaf version` locates. A project holds
only settings and data. A source checkout is a project; elsewhere, the settings
that `setup config` creates make one.

- Run in an export folder, setup makes the folder the project, moves the
  export to `exports/`, copies the export's launcher into the project and
  prints the import command to run next. There, the `docker`, `toolkit` and
  `test-packages` parts install from the export's `installers` without
  downloads; a part whose installers are missing from the export is skipped.
- `--archive PATH` selects the export folder or archive for setup outside the
  export folder.
- `-f`, `--force` replaces what the named parts would keep, for example
  `loaf setup config --force`.
- Run setup as the project's owner; the APT steps use `sudo`. As root in
  another user's project, setup needs the global `--allow-root`, because root
  would own the virtualenv and caches.
- `--repository-dir DIR` selects another directory for `apt-repository`.
  Relative paths start in the current directory. Use `--force` to refresh an
  existing Loaf test repository at that path.

`test-packages` installs into the virtualenv that runs `loaf`, else into the
checkout's `.venv`. The Debian launcher uses its test virtualenv, which sees
the system packages, and first tries `python3-aiohttp`, `python3-httpx` and
`python3-yarl` from APT. The standalone runtime installs into a private
directory under `dist/tests/`. The part needs Python 3.11 or newer and the
pinned requirements of a source checkout, the Debian package's bundled suite
or an imported `installers` type.

Uses `--config-dir PATH` and `--dry-run`. `--archive` needs a project. The
former part names `docker-deps`, `create-file-repository` and `tests` and the
options `--with-docker-deps`, `--terminal-server-key` and
`--create-file-repository` name what replaced them;
`link-docker-project` and `--link-docker-project` explain that loaf needs no
`docker-project` link.

[Inspect the containers](launcher.md#inspect-the-containers) ·
[Debian import](transfer.md#debian-import) · [Test packages](installation.md#test-packages)

### install

Alias for [`setup`](#setup) with the same options.

### package

Build release files from the working source checkout into `data/dist/`. Omit
targets to build both, or name a target to build it alone. A combined build
also publishes a Python wheel. Builds need Linux
on amd64. Use `--dry-run` to preview them.

- `binary` builds or replaces the standalone executable `data/dist/loaf` and its `data/dist/LICENSE.txt`.
- `debian` builds `data/dist/loaf_<version>_all.deb` with the standalone executable that system exports carry. It needs `dpkg-deb`. [Debian build settings](configuration.md#debian-package-build-settings)
- `--default-config-dir DIR` selects package defaults from `DIR` instead of the checkout's `config/` as committed in Git. Relative directories are resolved from the checkout. [Build with packaged defaults](releases.md#build-with-packaged-defaults)
- `--full-licenses` adds the bundled notice texts to the generated `LICENSE.txt`. Both formats include the project's license, a commercial-use and redistribution guide, source locations and a notice index. The option applies to the standalone executable produced by either target.
- `--reset-version-counter` resets the checkout's local build number so the next build uses `1`. Use it on its own or with `--dry-run`. [Local build versions](releases.md#local-build-versions)

[Local builds](releases.md#build-and-check-locally) · [Standalone license](releases.md#standalone-license)

### clean

Remove loaf's runtime cache under `~/.local/share/loaf/`, or
`$XDG_DATA_HOME/loaf/`, and recognized temporary files and Python bytecode in
the selected project. Uses `--dry-run`.

- `--full` also removes the project virtualenv and generated build and release
  files. It asks before it removes cached installers, which an offline host
  cannot download again, and keeps them without a terminal.
- `-f`, `--force` with `--full` removes cached installers without asking.

Both modes keep Git history and working files, saved exports, settings,
credentials and Docker data. A generated directory that holds Git work, an
export archive or a mount stays, with a note; the checked Python downloads in
the installer cache are build inputs. Lock files stay so that commands can
coordinate. Cleanup resolves the configured terminal key path first, so an
invalid configuration stops it. After a full clean, run setup again with the
original standalone executable, or the source setup command in a checkout.

### version

Print the loaf version, including the build suffix for local packages, how it
was installed, the Python interpreter, the deployment data and configuration
paths, and the default deployment. Takes the global options. In a source
checkout, the version comes from `python-package/pyproject.toml`, so it is
current after `git pull` before setup reinstalls the launcher; otherwise it
comes from the installed package.

### docs

List the guides bundled with this release, or print one with
`loaf docs NAME`. `loaf docs loaf.1` prints the manual page, for example
`loaf docs loaf.1 | man -l -`. Standalone setup writes the guides to `docs/`
in the deployment. Their links to deployment files and other repository files
open the release in the repository; `loaf version` names the local copy of the
deployment files. The Debian package also installs the manual page for
`man loaf`.

### completion

Manage Bash completion for `loaf`. It completes commands, subcommands,
archive and resource types, guide names and options. An empty word lists the candidates in the order of the help:
subcommands or arguments, the command's options, then the global options.
Option values complete
as directories for `--project-dir`, `--config-dir` and `--backup-dir`, and as
files for `--models-file` and `--archive`. Takes the global options.

[Bash completion setup](launcher.md#bash-completion)

#### completion install

Write the completion script for the current user to bash-completion's
per-user directory, normally `~/.local/share/bash-completion/completions/loaf`.
`XDG_DATA_HOME` and `BASH_COMPLETION_USER_DIR` move it as they do for
bash-completion. It replaces an earlier loaf script and refuses a file that
loaf did not write. With the Debian package, it reports the system script and
writes nothing.

#### completion remove

Remove the per-user script that `install` wrote. The Debian package's system
script stays until the package is removed.

#### completion print

Print the completion script to standard output.

### build

Build the local Ollama and WebUI images and the images for enabled optional services.
Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`, and `-a` or
`--attach`.

- `--with-apt-repos` applies the configured APT settings to the terminal
  image build. [Package mirror](terminal-server.md#package-mirror-for-image-builds)

[Image recipes](configuration.md#select-an-ollama-build-recipe)
· [Insight service settings](insight.md#enable-insight)

### upgrade

Pull updated upstream base images and rebuild the same local images as
`build`. Restart the serving profile to use them. Takes the same options as
[`build`](#build), including `--with-apt-repos`.

An `[images] mcpo_version`, `docling_version`, `datajuicer_version` or
`gitleaks_version` other than the shipped one needs a lock for the MCPO or
dataprep image. `build` and `upgrade` make it online in a disposable build
(`uv pip compile --generate-hashes`; for gitleaks the SHA-256 of the release's
checksums file) and keep it as `mcpo.lock`, `docling.lock`, `datajuicer.lock`
or `gitleaks.lock` in the settings folder, where exports and offline builds
reuse it. Offline without the lock they refuse and name `loaf upgrade mcpo` or
`loaf upgrade dataprep`.

### download

Omit parts to download the selected chat and research models and prepare tools
when MCPO is enabled.

- `models` fetches the `[models.chat.NAME]` and `[models.research.NAME]` entries
  that name a Hugging Face commit, checks them against the published checksums and
  imports them into the Ollama and `models-research` volumes. It stops serving,
  downloads and verifies on the host, then imports in one disposable container
  without a network. Entries with a `path` are left to [`model import`](#model).
  This part accepts `--models-file PATH`. [Select models](launcher.md#select-models)
- `mcpo` requires MCPO to be enabled. It prepares missing tools for the
  selected definition and image without switching serving profiles. It shows
  each download and prints diagnostics for the tools that fail. When both
  parts run, MCPO preparation runs first.

All three parts accept `--config-dir PATH`, `--namespace NAME` and `--dry-run`.
The command prints the next command to start the deployment after the downloads.

[Model selection](launcher.md#select-models) · [MCPO setup](mcpo.md)

### run

`loaf run` repeats the most recent `loaf run MODE` (for example `offline`, `online`, `chat`, `all`,
`insight` or named services); on a deployment without a remembered run it starts Luntu alone.
The first start creates the settings database, secrets and admin account.

`loaf run offline` or `loaf run online` switches the deployment mode. Running named services starts them
after Luntu; `all` starts every enabled service, `chat` starts Ollama and Open WebUI with their enabled tools.
[Insight](insight.md) · [Research](research.md)

- `offline` puts Ollama on an internal network and gives WebUI its offline
  settings.
- `online` gives Ollama and WebUI internet access.

Run and restart print a note for each way out of this host that serving
opens, also while Open WebUI listens only on this host: chat containers with
host or outbound access, web search, which sends queries to search engines,
root commands in chat containers, and Open WebUI without sign-in. They refuse
`[webui] auth = false` unless `bind_address` is a loopback address.
[Terminal network modes](terminal-server.md#network-access) ·
[Shipped defaults](configuration.md#settings-and-shipped-defaults)

After the services are ready, run and [restart](#restart) apply the loaf
settings and connection keys to the running Open WebUI, even when Compose kept
its container unchanged. [Settings sync](open-webui.md#settings-sync)

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`,
`--wait-timeout SECONDS`, and `-a` or `--attach`. The former commands
`loaf offline` and `loaf online` point to this one.

- `--cpu` selects CPU inference. The default uses NVIDIA GPU acceleration, or
  [AMD ROCm](launcher.md#serve-on-amd-gpus) with `[images] ollama_mode = rocm`
  (⚠️ experimental, untested on AMD hardware).
  ROCm serving fails when Ollama discovers no ROCm GPU.

[Offline operation](configuration.md#networking-and-offline-operation) ·
[CPU serving](launcher.md#serve-on-cpu)

### restart

`loaf restart offline` or `loaf restart online` recreates that profile's
containers in one Compose `up --force-recreate` pass, after stopping the other
profile, under one project lock. Optional services start as Compose
dependencies in the same pass. Every service of the profile starts with a new
container, while `run` replaces only containers whose settings changed. The
terminal server is recreated too, unless the other profile serves. Without a
profile, restart restarts the profile that serves now and
refuses when none or both have running containers; a dry run then cannot ask
Docker and needs the profile. `restart PROFILE` stops the insight services and
brings back those set to `true`. `loaf restart insight` recreates the insight
services set to `true` or `manual` with their current settings.

Restart serves on CPU when the running Ollama serves on CPU, as after
`loaf run offline --cpu`, so it keeps a CPU-only host serving. Use
`loaf run PROFILE` without `--cpu` to return to GPU inference. Restart asks
Docker what serves while it holds the project lock, so another loaf command
cannot change the answer before the steps run. When Docker cannot answer,
restart reports Docker's error and changes nothing. A dry run cannot ask and
says how a real run decides.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`,
`--wait-timeout SECONDS`, and `-a` or `--attach`.

[Apply APT settings to chat containers](terminal-server.md#edit-an-apt-source-on-the-offline-host)

- `--cpu` starts the profile with CPU inference, also when it serves on GPU now.

[CPU serving](launcher.md#serve-on-cpu)

### status

Check serving readiness and list the containers across the selected
deployment's profiles. The report opens with the deployment name, project
directory, WebUI URL and settings files, with the project's `.env` when
`[launcher] docker_env_enable` lets Compose read it, then checks:

- Docker and Compose: Compose 2.26.1 through 2.29.x warn and use the NVIDIA
  device reservation; older versions fail. Docker Engine 26 and 27 warn about
  Open Terminal's legacy bridge isolation.
- Configuration: the launcher settings, the resolved Compose configuration,
  the optional terminal server, MCPO and web search states, and, with the
  terminal server enabled, its key and APT source settings.
- Local images and, for NVIDIA, GPU access from a disposable container.
  Optional service images are listed even when their service is disabled, so a
  stale image is visible: a missing disabled image is `SKIP`, a built one is
  `OK … optional`.
- AMD GPU (ROCm), with `[images] ollama_mode = rocm` (⚠️ experimental): the
  platform, whether the host has the device nodes and WSL libraries, and
  Ollama's GPU discovery with the found GPUs. The discovery runs in a disposable,
  network-disabled container with the same devices. With `-v`, status also
  lists each host file, the visible GPUs setting, the image's ROCm runtime and
  Ollama's discovery log lines. [AMD GPUs](launcher.md#serve-on-amd-gpus)
- Storage and networking: volume readability, local model data including
  Ollama's `manifests-v2` catalog, and the WebUI host ports. A missing model
  volume names `loaf download` and `loaf model import PATH --as NAME`; a missing WebUI
  volume is created on first startup. Host port checks need a local Docker
  endpoint.

- Test suites: which verification suites can run here and how to enable them.
  The GPU row follows the configured backend.

Independent image and volume checks run at the same time; the report keeps
its order. A failure gives a nonzero exit status. Uses `--config-dir PATH`,
`--namespace NAME`, `--dry-run`, and `-a` or `--attach`. `-v` adds the
Compose commands and the AMD details.

- `--cpu` checks CPU serving readiness and skips the GPU probe.

### stop

Stop the selected deployment's services and remove their Compose containers.
`loaf stop offline` or `loaf stop online` stops only that profile's Ollama and
WebUI. The terminal server, insight and research services also stop if the other profile
is idle. `loaf stop insight` stops the insight services; `loaf stop research` stops Luntu and its sign-in gate.
Without a profile, `stop` stops every service, the downloader and the
terminal server included. Compose removes the containers and any project
network that no kept service still uses; a network used by the other profile
stays. Named volumes, bind-mounted files, images, container logs and files in a
container's writable layer stay. Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`, and `-a` or
`--attach`. A real run asks Docker whether the other profile serves while it
holds the project lock, like `restart`. A dry run cannot ask Docker and says
how a real run decides.

- `--no-remove-containers` keeps the stopped containers and their logs.

[Compose container removal](https://docs.docker.com/reference/cli/docker/compose/rm/)

### research

List, export and measure the checkpoints of Luntu's runs as chat models, keep versions, manage Luntu's accounts and
call Luntu's workspace API. `loaf run research` and `loaf stop research` start and stop Luntu and its sign-in gate.

`research export` needs `[research.training] enabled = true` and the worker image from `loaf build`. It runs one
disposable MS-SWIFT worker container without a network and takes `--dry-run`, `--config-dir PATH` and `--namespace NAME`.
[Export a checkpoint](research.md#export-a-checkpoint)

| Command | Behavior |
| --- | --- |
| `research export [CHECKPOINT] --as CHAT` | Converts the LoRA or full-parameter MS-SWIFT checkpoint folder CHECKPOINT, given relative to `ui/` of the training volume, by default the newest that can be exported, to a GGUF file (`--quantization`, default `Q8_0`; `--template`) and imports it as the Ollama chat model CHAT through the offline import container. The serving profile that runs stops for the import and starts again afterwards, on CPU if it served on CPU; without one running, the command prints `loaf run offline`. Luntu keeps running. The same CHAT again replaces the model of the earlier export; a kept version or any other model is never replaced. |
| `research keep NAME VERSION` | Saves the current exported model `NAME:latest` as `NAME:VERSION`, which later exports leave alone. Ollama must run. [Update and keep versions](research.md#update-and-keep-versions) |
| `research measure EXPORT --dataset FILE` | Scores the served export through the running Ollama with EvalScope (`general_qa`: BLEU and Rouge; `general_mcq`: accuracy; `--type` overrides the format detected from the first record; `--limit N`). FILE is in a settings layer's `research/datasets/`. Needs `[research.ui] enabled` and `loaf run` for the `research-llm` network. Writes `measure-<time>/measurement.json` to the export folder. [Measure an exported model](research.md#measure-an-exported-model-through-ollama) |
| `research list` | Lists the research models with what Luntu takes as the model, then the checkpoints of Luntu's runs below `ui/`, each with the path that `research export` takes, LoRA, full or why export would refuse it, base model, step, last train loss, last evaluation scores (`test_general_qa`) as the training logged them, and the exports made from it, marked when the checkpoint's state changed after the export; then the exports with their checkpoint, chat model, GGUF SHA-256, whether Ollama still serves that GGUF and the latest measurement. |
| `research ui-account NAME` | Creates the Luntu account NAME, or gives it a new generated password, and prints the password. `loaf secrets -v` shows it again. `--remove` deletes the account. A running sign-in gate restarts, which signs every account out. Takes `--config-dir` and `--namespace`. [Accounts](research.md#accounts) |
| `research api METHOD PATH [JSON]` | Calls Luntu's JSON workspace API as a Luntu account (`--account NAME`, default the first administrator), with the account's signed headers and permissions: projects, datasets, source preparation, runs, checkpoints, presets, recipes, evaluations and the other `/api/` routes of [Luntu's API](proposals/llm-research/luntu.md#84-luntus-json-api-for-the-frontend). The JSON operand is the request body. `--file FIELD=PATH` uploads a file and `--field NAME=VALUE` adds multipart fields; any number of each may be given. `--dry-run` prints the request without Docker. A 4xx/5xx answer exits 1 with Luntu's error message. |

### docker

List or remove the selected deployment's Docker resources. Every name starts
with the deployment namespace, `loaf` or `loaf-NAME`. Both commands use
`--config-dir PATH` and `--namespace NAME`.

| Type | Names in the default deployment |
| --- | --- |
| Containers | Compose services such as `loaf-open-webui-1`, and the terminal server's chat containers `loaf-terminal-KEY`. |
| Images | Every image that loaf builds, such as `loaf/ollama-offline`, `loaf/open-webui`, `loaf/luntu` and `loaf/swift`, tagged `latest` or the namespace name. |
| Volumes | `loaf-models` holds the chat models, `loaf-chats` the Open WebUI accounts and chats, and `loaf-terminals` the terminal user folders. Others such as `loaf-models-research` and `loaf-tools` follow the same pattern. |
| Networks | Compose networks such as `loaf_inference`, and the terminal server's chat networks `loaf-terminal-KEY`. |

#### docker ps

List the containers, images, volumes and networks with their state, size,
content or purpose.

#### docker rm

Remove the resources of one or more types: `all`, `containers`, `images`,
`volumes` or `networks`. `rm` lists them and asks for confirmation, stops the
running services within their grace periods, and then removes containers,
networks, volumes and images in that order. Networks, volumes and images can
go only once the deployment has no containers; otherwise `rm` refuses and
prints the command that includes `containers`. A removed image tag that
another deployment also uses keeps the image for that deployment. Base
images, build cache and other projects' resources stay. Uses `--dry-run`.

- `-f`, `--force` removes without asking. Without a terminal, `rm` requires `--force`.

Removed volumes cannot be recovered; save them first with `loaf export volumes`.
An offline host cannot rebuild removed images; `loaf import images` brings
them back.

### export

`loaf backup` is an alias for `loaf export` and runs the same code.

Save the deployment in a portable export folder: the archive and the standalone
`loaf` executable that can import it. The archive's first member, `loaf.json`,
records the hash of every member and of the executable. Before it changes
anything, export prints a table of each part: images with their image id, size
and layers, and volumes with their file count and size. Each part is compared
with the newest earlier export of the namespace in the export directory. Export
then asks `Proceed? [y/N]`. Without a terminal it refuses unless you add `--yes`.
`--dry-run` prints the table and the planned actions and stops. Export shows
progress by stage, then reports the saved folder, its contents and the SHA-256
values to record apart from the transfer media.

Name the types to save, or omit them to save the [default selection](transfer.md#default-selection).
The types are `source`, `config`, `installers`, `images`, `models`,
`models-research`, `research-datasets`, `chats`, `terminals`, `tools`, `models-training`,
`luntu` and `telemetry`. The aliases `project` (`config` and `installers`) and `volumes`
group the others. `source` needs a source checkout, and `terminals` adds `chats`.
[Archive types](transfer.md#select-archive-types)

A source checkout builds the executable from its working files first. Other
installations include the running standalone executable, or the one that the
release wheel and the Debian package carry, or else `loaf` or `dist/loaf` in
the project; the dry run checks this too. Exporting `chats`, `terminals`,
`tools` or `telemetry` stops the deployment's services, and export then prints
the command that resumes serving. An `installers` type without NVIDIA toolkit
packages only gets a warning that names the command that caches them.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`, `--backup-dir PATH`,
`--yes`, and `-a` or `--attach`.

- `--verify` checks an existing export without Docker or temporary copies: it
  runs import's checks on every member against the hashes in `loaf.json`, lists
  the types and reports the image platforms. A launcher with another hash than
  `loaf.json` records only gets a warning. It ends with the SHA-256 of the
  archive and the launcher to compare with the recorded values. `--archive PATH`
  selects the export to verify; `--sha256 HEX` fails unless the archive file has
  that SHA-256.
- `--no-terminal-server` leaves out the terminal server: the Open Terminal
  image, and the `terminals` type with its user volume and bearer key.
  Importing such an export disables the terminal server in the restored
  settings and removes loaf's saved terminal connection from the restored WebUI
  data. Without the option, export includes the matching local terminal image
  when it exists.
- `--no-mcpo` leaves out the MCPO image and the `tools` type. Import disables
  the service in restored settings and removes only its managed connections and
  tool selections from restored WebUI data; other WebUI settings stay.
  [MCPO transfer](mcpo.md#transfer-the-tools)
- `--no-web-search` leaves out the `loaf/searxng` image. Importing such an export
  disables web search in the restored settings.
  [Web search](web-search.md#transfer)

[Archive contents](transfer.md#archive-contents) ·
[Check a copied export](transfer.md#check-a-copied-export) ·
[Default selection](transfer.md#default-selection)

### import

`loaf restore` is an alias for `loaf import` and runs the same code.

Check an export and import its types. All members are checked against the
hashes in `loaf.json` before the first change, and Docker preconditions, such
as empty target volumes, before the archive is read. Name the types as for
`export`, or omit them to import everything in the archive. A type added by
name must be in the archive. An alias selects the types of its group that the
archive contains.

Before it changes anything, import prints each part as this host holds it and as
the archive records it, then asks `Proceed? [y/N]`. Without a terminal it refuses
unless you add `--yes`. `--dry-run` prints the table and stops. It warns when
neither the archive nor this host has the Ollama or Open WebUI image.
Archives of format 4 record file counts, sizes and image identities; format 3
archives import only their source, config, installers, images and models, with
those values shown as `unknown`; their renamed volume types are refused.

Import starts no service. [`run`](#run) then starts Luntu (or repeats a
remembered run mode); `run offline` or `run online` starts serving and replays
the saved model definitions.

- `models` merge into the model store; `--delete` mirrors them.
- `chats` and `terminals` need new or empty volumes; `terminals` adds `chats`.
- `source` replaces the archived files in the project and keeps the others.

Run inside a copied export folder to make it the project; the folder moves to
`exports/`. A missing project directory is created once the archive and the
other checks have passed, so a mistyped `--project-dir` changes nothing. A
project without settings gets the default `config.ini` and model list, as
from `setup config`. Importing `source` over guides that standalone setup
exported replaces them with the checkout's `docs/` as a whole. Import groups
progress into archive checks and the stages that apply the selected data.
**Next step** shows `setup terminal-server-key` when the terminal server is
enabled and its key is missing. Otherwise it shows `run`, which starts Luntu. A note follows when the settings let models run chat
container commands as root. A selected export supplies its saved namespace.
Only `source`, `installers`, `models`, `models-research`, `research-datasets` and
`models-training` import into another `--namespace`.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`, `--yes`, and `-a` or
`--attach`. `--archive PATH` selects an export folder or archive file.
`--backup-dir PATH` selects the newest export for the namespace in that
directory; without one, import names an export of another namespace to select
with `--archive`.

- `--sha256 HEX` imports only an archive file with that SHA-256, the value
  that export printed. Import reads the whole archive before the first change,
  so a different archive changes nothing. A dry run does not read the archive
  and does not check it.
- `--delete` mirrors the archived models by removing destination-only blobs, manifests and Modelfiles.
- `--with-project` imports into the current directory as a project. Omit
  `--system` and `--project-dir` when using it.

[Import behavior](transfer.md#import-behavior)

### inspect

Inspect any export folder or `.tar.gz` archive file on a host path and print
its parts, file counts, sizes, creation and archive times, deployment,
loaf version, format and launcher presence. Only `loaf.json` (the first
archive member) and filesystem metadata are read; nothing is hashed or
changed, and no project or Docker daemon is needed.

```bash
loaf inspect /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
loaf inspect /media/transfer/YYYYMMDD-HHMM_local-ai-ferry/YYYYMMDD-HHMM_local-ai-ferry.tar.gz
```

In Luntu, `GET /api/system/backups/inspect?path=HOST_PATH` reaches the same
inspection through the command guard. It requires an absolute path inside the
configured backup folder and the `s.view` permission; other host paths are
refused.

### model

Import a local model file or folder, export a model for another host, or remove one, without
network access. `loaf run offline` applies the saved Modelfiles afterwards. [Move a local model](transfer.md#move-a-local-model)

#### model import

`loaf model import PATH --as NAME` takes a GGUF file, which `ollama create`
registers in the models volume as the chat model NAME; a folder that `model export`
wrote, detected by its `Modelfile`, which becomes a chat model the same way with
every file the Modelfile names; or a folder in Hugging Face safetensors layout,
which becomes the research model NAME in its own folder of the `models-research`
volume. A chat import stops the serving profile that runs and starts it again
afterwards, on CPU if it served on CPU; without a running profile it prints the
command that starts one. `--as` also names the entry
`[models.chat.NAME]` or `[models.research.NAME]` with the `path`, which loaf adds
to the model list in effect. An existing entry or Ollama name is never replaced.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run` and `--models-file PATH`,
which selects the model INI for the run.

#### model export

`loaf model export NAME --to DIR` copies a model out of the volumes so that
`model import` can take it on another host. NAME is a chat model of the model
list or of Ollama, or a research model. A chat model leaves in DIR a `Modelfile`
that refers to each file as `./NAME`, and every file it names: `model.gguf` and
further files such as a vision projector or adapter, stored under their
`sha256-<hex>` names. The files are copied one at a time straight from the
volume, so the export needs one model's size of extra disk; DIR and its files are
owner-only. Its saved definition in the models volume is written again from
Ollama's current one. A research model leaves its files in DIR. DIR must be new
or empty.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run` and `--models-file PATH`.

#### model rm

`loaf model rm NAME` removes a chat model such as `ferry:v1` after a confirmation, or at once with `--yes`. A name
without a version means `NAME:latest`. It also removes the saved definition, which would otherwise register the model
again at the next offline start, and the model's export folder. Chats in Open WebUI stay. Ollama must run. A model of
`models.ini` returns with the next `loaf download`.

Uses `--config-dir PATH`, `--namespace NAME` and `--dry-run`.

### integration

Choose an integration to print. `loaf integration --help` lists the names.

#### integration systemd

Print a systemd unit that starts the deployment and stops it.
Uses `--config-dir PATH` and `--namespace NAME`.

- `--cpu` makes the unit serve with CPU inference.

[Systemd setup](integrations.md#systemd)

#### integration continue

Print Continue YAML for the selected models. Uses `--config-dir PATH` and
`--models-file PATH`.

[Continue setup](open-webui.md#continue-for-vs-code)

#### integration kilo

Print Kilo Code JSONC for the selected models. Uses `--config-dir PATH` and
`--models-file PATH`. Save the output and merge it into Kilo Code's Global
Config.

[Kilo Code setup](integrations.md#kilo-code-for-vs-code)

#### integration tether

Print Open WebUI Tether installation instructions. Takes the global options.

[Tether setup](open-webui.md#open-webui-tether)

#### integration nginx

Print an nginx HTTPS reverse proxy configuration for the selected Open WebUI
address, with a site for each enabled insight dashboard
that has an https `url`. Uses `--config-dir PATH`.

[Reverse proxy setup](open-webui.md#reverse-proxy-for-open-webui)

#### integration apache2

Print an Apache HTTPS reverse proxy configuration for the selected Open WebUI
address, with a site for each enabled insight dashboard
that has an https `url`. Uses `--config-dir PATH`.

[Reverse proxy setup](open-webui.md#reverse-proxy-for-open-webui)

### config

Show or change the settings of the deployment, as Luntu's Configuration page does. Settings come from Luntu's
settings database while Luntu's containers run; otherwise they come from the local configuration files. The command
prints the loaf version, Python version and installation channel (source checkout, standalone or Debian package),
puts the first source entry on the `Settings source:` line, lists local source files aligned below it, then
leaves an empty line before the output.

- `list` prints every setting with its value.
- `set KEY=VALUE …` validates and saves settings, then brings running services to them. While Luntu does not run it
  writes `config.local.ini` instead. `--save-only` keeps the settings for the next apply.
- `apply` brings the running services to the saved settings.

`config ui-2-cli` copies Luntu's settings database into the local `config.local.ui` file (without secrets or accounts);
`config cli-2-ui` copies the local config-file settings (without `config.local.ui`) into Luntu's database and brings the
running services to them, unless `--save-only` is given. Both show every changed setting first and ask before writing.
`--yes` confirms without a terminal; `--dry-run` only shows changes.

Uses `--config-dir PATH`, `--namespace NAME` and `--dry-run`.

### secrets

List the Open WebUI administrator sign-up, the initial OpenLIT account and
password, the terminal server key and the Luntu accounts. By
default, the command prints the names and locations, relative to the project.
An account of Luntu without a stored password needs a new one:
`loaf research ui-account NAME`. Use `-v` to print the values after confirmation.
`--allow-secrets-printing` skips the question for non-interactive use.
Uses `--config-dir PATH`.

[OpenLIT sign-in](insight.md#openlit)

### test

Run the verification suite. The Debian launcher uses its bundled suite by
default. To run checkout tests, use the checkout's launcher or select the
checkout with `--project-dir PATH`. The Debian launcher uses the selected
checkout's editable virtualenv. Use `--config-dir PATH` to select test
settings for a project.
The default report shows one overall counter: progress, outcome counts and
ETA. `-v` adds each test suite with its own counter and ETA. `-vv` adds each
test name and result. The overall bar moves to the next line when there is
too little room in the terminal. Tests disabled for the run contribute zero.
Non-verbose runs save timings in `tests/runtime_measurements.json` under the
system data directory or in `data/tests/` for a checkout. Each new run
contributes a quarter of the moving average. Skipped tests keep their
previous timing, and removed cases are dropped.

Each test group has a capability score, its rough runtime in seconds on the
reference host. The host factor `H = sum(c_i * t_i) / sum(c_i^2)` is fitted
from the measured runtimes `t_i` and scores `c_i`; an unmeasured test is
estimated as `c_i * H`. Before the first measurement `H` is `1`. When any
test lacks a real measurement, the run starts with a note naming how many of
the scored tests are estimated.

Each non-verbose run replaces its log. The Debian default is `tests/test.log`
under the system data directory, and the checkout default is
`data/tests/test.log`. The file records individual results, captured test
output, and failure tracebacks. The terminal prints the log path.
[Configure the test log](configuration.md#test-log)

If an enabled suite declares prerequisites, `Test Precondition` runs first.
Checks cover the Docker and Compose requirements, local images, GPU access,
scratch space, and the pinned dependencies for the Open Terminal runner API
as needed by the selected tests. A failed check reports what to fix and
stops the run before the test suites start.

Functional suites run before the opt-in end-to-end suites, each the shortest first.
Independent end-to-end suites run concurrently with `[tests] jobs` workers
(default 2; `LOAF_TEST_JOBS` overrides it); groups with class or module
fixtures, fixed-order classes, and asyncio tests stay sequential. Use `-vv`
to see each case name and result on one line. Terminals show green for
passes, yellow for skips and expected failures, and red for failures.
Set `NO_COLOR` for plain output.

- `--badges` records the run and refreshes the badges whose suites ran.
  In a checkout, it updates the [test run record](records/testing.md) and
  README links. The bundled suite writes reports and badges under
  `tests/docs/` in the deployment data directory.
- `--cpu` enables Docker checks and runs the model workflows only with CPU inference,
  also when `RUN_GPU_TESTS` is set.
- `--check-deps` reports every suite's readiness (tools, Python packages,
  Docker and Compose, GPU access, network and images) without running tests.
  It exits nonzero only when the default CLI baseline is incomplete.

[Verification guide](specification/testing.md)
