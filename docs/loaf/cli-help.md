# loaf command reference

[Project overview](../../README.md)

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
the global options. `loaf help` is the same as `loaf --help`, and
`loaf help COMMAND` is the same as `loaf COMMAND --help`. Options can appear
before or after the command. Relative paths start at the shell's current
directory. Write option names in full; `loaf` does not accept abbreviations.

```bash
loaf --help
loaf help
loaf run offline --help
loaf help integration systemd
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
| `--backup-dir PATH` | Override `[transfer] backup_dir`, where `backup` writes and `restore` finds backup folders. The packaged default is [`exports` in the data folder](configuration.md#data-folder). Use either `--backup-dir` or `--archive`. |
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
`Create the settings: [working]`, which ends as `[ok]`,
`[skipped]` with the reason, or `[failed]`. The paths and hints that a part
reports follow its line. The output of package managers and builds goes to
`logs/setup.log` in the deployment's data directory, which the last line names;
each setup replaces the previous log. A part that took 15 s or more before
shows a bar with an ETA from its earlier runs, and the log notes each part's
runtime beside that estimate. A failed part also shows the end of its
output. `loaf --verbose setup` shows the full output instead. APT installs run
without questions and keep locally changed configuration files; sudo asks for
its password on a line of its own.

| Part | Effect | Checkout | Standalone or wheel | Debian system |
| --- | --- | --- | --- | --- |
| `docker` | Caches Docker Engine, Compose and Buildx packages on Debian 12 or 13 and installs them as needed. [Docker packages](debian.md#install-docker-and-cache-its-packages) | Yes | Yes | Yes |
| `toolkit` | Caches the NVIDIA Container Toolkit packages in the installer cache and installs them as needed. [NVIDIA toolkit](debian.md#install-the-loaf-command) | Yes | Yes | Yes |
| `venv` | Checkout: creates or repairs `data/.venv` and caches the Debian packages that give the host Python its venv support. Debian package: creates the user's test virtualenv `.test-venv-UID` in `/var/lib/loaf`. | Yes | No | Yes |
| `wheels` | Caches the launcher wheel and its build requirements in the installer cache. [Python installation offline](installation.md#prepare-python-installation-offline) | Yes | No | No |
| `editable` | Installs the checkout's launcher into `data/.venv` in editable mode from the cached wheels only. | Yes | No | No |
| `test-packages` | Caches the pinned test packages as wheels and installs them for `loaf test`. [Test packages](installation.md#test-packages) | Yes | Yes | Yes |
| `config` | Creates the model list in effect, to which you and `loaf model import` add this deployment's own entries. It creates no settings file; deployment settings live in Luntu's web UI. [Settings files](configuration.md#project-configuration) | Yes | Yes | Named |
| `docs` | Writes the guides of the release to `docs/`. A source checkout carries its own guides. | No | Yes | Named |
| `apt-repository` | Builds the local APT test repository from the built terminal image in the installer cache's `deb/test-repository/`, which exports carry, and names the guide that explains its settings. It needs network access. Without the part name, setup skips it while the terminal server is disabled or its image is missing. [APT file repository test](terminal-server.md#apt-file-repository-test) | Yes | Yes | Yes |
| `signature-key` | Downloads the release's public signing key from `[package] code_signature_key_url`, prints its SHA-256, and pins it with `code_signature = authentication` in the deployment's file-only `cli.ini`. It refuses a key that did not sign the running installation, and replaces a different pinned key only with `--force`. A wheel deployment has no signature. [Code signature checks](configuration.md#code-signature-checks) | No | Named | Named |

"Named" parts run only when named: the Debian package prepares the system
settings and guides itself, and `signature-key` downloads. Naming a part that
does not apply to the installation is an error that lists the parts that do.

A part keeps what already exists: settings files, guides or a test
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
  export to `data/exports/`, copies the export's launcher into the project and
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
- `--accept-cache` prints the SHA-256 of each cached installer that loaf on this host did not record, or that changed
  since, and records it. Compare the hashes with those of the source first.
  [Checked installers](installation.md#checked-installers)
- `--repository-dir DIR` selects another directory for `apt-repository`.
  Relative paths start in the current directory. Use `--force` to refresh an
  existing Loaf test repository at that path.

`test-packages` installs into the virtualenv that runs `loaf`, else into the
checkout's `data/.venv`. The Debian launcher uses its test virtualenv, which sees
the system packages, and first tries `python3-aiohttp`, `python3-httpx` and
`python3-yarl` from APT. The standalone runtime installs into a private
directory under `data/tests/`. The part needs Python 3.11 or newer and the
pinned requirements of a source checkout, the Debian package's bundled suite
or an imported `installers` type.

Uses `--config-dir PATH` and `--dry-run`. `--archive` needs a project. The
former part names `docker-deps`, `create-file-repository` and `tests` and the
options `--with-docker-deps` and `--create-file-repository` name what replaced
them; `terminal-server-key` and `insight-key` explain that the first `loaf run`
creates every secret;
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

Both modes also remove `data/tests/cache/`, what the end-to-end tests keep
between runs (the browser workflow's models), and the Docker images of the
power loss check and of the browser workflow that it names.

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

Before it builds, `build` notes each chosen image whose pin in the settings database is an earlier release's version
that was neither adopted nor kept, and names the setting and the version that this release ships. An MS-SWIFT worker in
the `cpu` or `cuda-slim` variant whose `python:` base has another Python version than the shipped one is refused with
the setting's name, because its packaged hash locks hold wheels of the shipped Python; Document preparation with the
shipped releases only warns. Other bases are not checked. [New image versions](configuration.md#new-image-versions-after-an-upgrade)

[Image recipes](configuration.md#select-an-ollama-build-recipe)
· [Insight service settings](insight.md#enable-insight)

### upgrade

Pull updated upstream base images and rebuild the same local images as
`build`. Restart the serving profile to use them. Takes the same options as
[`build`](#build), including `--with-apt-repos`, and gives the same note and Python check of the pins.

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

`loaf run` starts Luntu alone, also when an earlier run started other services.
`loaf run last` repeats the most recent `loaf run` with names (for example `offline`, `online`, `chat`, `all`
or services); with none recorded it starts Luntu alone, and `--dry-run` names the run it repeats. A plain
`loaf run` and `loaf run last` record nothing. The first start creates the settings database, secrets and admin account.

`loaf run offline` or `loaf run online` switches the deployment mode. Running named services starts them
after Luntu; `all` starts every enabled service, `chat` starts Ollama and Open WebUI with their enabled tools.
[Insight](insight.md) · [Research](../luntu/research.md)

- `offline` puts Ollama on an internal network and gives WebUI its offline
  settings.
- `online` gives Ollama and WebUI internet access.

Run and restart print a note for each way out of this host that serving
opens, also while Open WebUI listens only on this host: chat containers with
host or outbound access, web search, which sends queries to search engines,
root commands in chat containers, and Open WebUI without sign-in. They refuse
`[openwebui] auth = false` unless `bind_address` is a loopback address.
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

`loaf restart SERVICE...` recreates the containers of the named services or service groups, such as `webui`, `chat`,
`insight` or `luntu`, in one Compose `up --force-recreate` pass under the project lock. Without a name it restarts the
`chat` services. Every named service starts with a new container, while `run` replaces only containers whose settings
changed. Online and offline are a mode, not services: switch with `loaf run online` or `loaf run offline`.

Restart keeps the processor of the last start, so a CPU-only host stays on CPU. `loaf run ollama` without `--cpu` returns
to GPU inference.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`,
`--wait-timeout SECONDS`, and `-a` or `--attach`.

[Apply APT settings to chat containers](terminal-server.md#edit-an-apt-source-on-the-offline-host)

- `--cpu` starts Ollama with CPU inference, also when it serves on GPU now.

[CPU serving](launcher.md#serve-on-cpu)

### status

Check serving readiness and list the containers across the selected
deployment's profiles. The report opens with the deployment name, project
directory, WebUI URL and settings files, with the project's `.env` when
`[launcher] docker_env_enable` lets Compose read it, then checks. While the settings database holds image pins of an
earlier release that were neither adopted nor kept, an `Image pins` line after the WebUI URL counts and names their
images; it is information and fails no check. [New image versions](configuration.md#new-image-versions-after-an-upgrade)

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

- Test parts: which parts of `loaf test` have every prerequisite here and the
  command that runs them. The GPU row follows the configured backend.

Independent image and volume checks run at the same time; the report keeps
its order. A failure gives a nonzero exit status. Uses `--config-dir PATH`,
`--namespace NAME`, `--dry-run`, and `-a` or `--attach`. `-v` adds the
Compose commands and the AMD details.

- `--cpu` checks CPU serving readiness and skips the GPU probe.

### stop

Stop the selected deployment's services and remove their Compose containers.
`loaf stop SERVICE...` stops only the named services or groups, such as `webui`, `chat`, `insight` or `luntu`. Without a
name, `stop` stops every service, Luntu and the downloader included. `luntu` stops its job runner too, as Stop in
Luntu does. A stop of Luntu or the job runner, and its `--dry-run`, names the running and waiting trainings: they go
on in their own containers, and the next start of Luntu or the runner takes them over. Compose removes the containers and any project
network that no kept service still uses. Named volumes, bind-mounted files, images, container logs and files in a
container's writable layer stay. Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`, and `-a` or
`--attach`.

- `--no-remove-containers` keeps the stopped containers and their logs.

[Compose container removal](https://docs.docker.com/reference/cli/docker/compose/rm/)

### research

List, export and measure the checkpoints of Luntu's runs as chat models, keep versions, manage Luntu's accounts and
call Luntu's workspace API. `loaf run luntu` and `loaf stop luntu` start and stop Luntu with its sign-in gate and job runner.

`research export` needs `[luntu] enabled = true` and the worker image from `loaf build`. It runs one
disposable MS-SWIFT worker container without a network and takes `--dry-run`, `--config-dir PATH` and `--namespace NAME`.
[Export a checkpoint](../luntu/research.md#export-a-checkpoint)

| Command | Behavior |
| --- | --- |
| `research export [CHECKPOINT] --as CHAT` | Converts the LoRA or full-parameter MS-SWIFT checkpoint folder CHECKPOINT, given relative to `ui/` of the training volume, by default the newest that can be exported, to a GGUF file (`--quantization`, default `Q8_0`; `--template`) and imports it as the Ollama chat model CHAT through the offline import container. The serving profile that runs stops for the import and starts again afterwards, on CPU if it served on CPU; without one running, the command prints `loaf run offline`. Luntu keeps running. The same CHAT again replaces the model of the earlier export; a kept version or any other model is never replaced. |
| `research keep NAME VERSION` | Saves the current exported model `NAME:latest` as `NAME:VERSION`, which later exports leave alone. Ollama must run. [Update and keep versions](../luntu/research.md#update-and-keep-versions) |
| `research measure EXPORT --dataset FILE` | Scores the served export through the running Ollama with EvalScope (`general_qa`: BLEU and Rouge; `general_mcq`: accuracy; `--type` overrides the format detected from the first record; `--limit N`). FILE is in a settings layer's `research/datasets/`. Needs `[luntu] enabled` and `loaf run` for the `research-llm` network. Writes `measure-<time>/measurement.json` to the export folder. [Measure an exported model](../luntu/research.md#measure-an-exported-model-through-ollama) |
| `research list` | Lists the research models with what Luntu takes as the model, then the checkpoints of Luntu's runs below `ui/`, each with the path that `research export` takes, LoRA, full or why export would refuse it, base model, step, last train loss, last evaluation scores (`test_general_qa`) as the training logged them, and the exports made from it, marked when the checkpoint's state changed after the export; then the exports with their checkpoint, chat model, GGUF SHA-256, whether Ollama still serves that GGUF and the latest measurement. |
| `research jobs` | Lists the research jobs of a Luntu account, newest first, with ID, type, status, progress and title. `--account NAME` selects the account; the default is the first administrator. Luntu must run. |
| `research wait ID` | Waits for a job and prints each change of its status. The exit status is 0 when the job succeeded and 1 when it failed, was cancelled or is unknown, or when Luntu stays unreachable for about a minute. Ctrl+C ends the waiting, not the job. Takes `--account`. |
| `research cancel ID` | Cancels a waiting or running job. Checkpoints that it has saved stay. Takes `--account`. |
| `research ui-account [NAME]` | Without NAME, lists the Luntu accounts with their roles. NAME alone creates the account as a Researcher, or gives an existing one a new generated password and lifts its block, and prints the password once. `--role ROLE` (Viewer, Operator, Researcher or Administrator) sets the role, also of a new account; `--rename NEW`, `--block` and `--unblock` change an existing account. These options keep the password. `--remove` deletes the account with its trainings, datasets and checkpoints after a confirmation, or at once with `--yes`. The last administrator can neither be blocked, demoted nor deleted. [Accounts](../luntu/research.md#accounts) |
| `research api METHOD PATH [JSON]` | Calls Luntu's JSON workspace API as a Luntu account (`--account NAME`, default the first administrator), with the account's signed headers and permissions: projects, datasets, source preparation, runs, checkpoints, presets, recipes, evaluations and the other `/api/` routes of [Luntu's API](../luntu/research.md#projects-and-the-workflow). The JSON operand is the request body. `--file FIELD=PATH` uploads a file and `--field NAME=VALUE` adds multipart fields; any number of each may be given. `--dry-run` prints the request without Docker. A 4xx/5xx answer exits 1 with Luntu's error message. |

### docker

List or remove the selected deployment's Docker resources. Every name starts
with the deployment namespace, `loaf` or `loaf-NAME`. The commands use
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

`loaf docker rm NAME...` removes single resources by the names that `docker ps` lists, such as `loaf-telemetry` or
`loaf/searxng:latest`, instead of whole types. It refuses, before it removes anything, a name that is not of this
deployment, an image, volume or network that a container uses, and the volume of the settings database. Running
service containers stop first. The question names the data that is lost with a volume or chat container.

- `-f`, `--force` removes without asking. Without a terminal, `rm` requires `--force`.

Removed volumes cannot be recovered; save them first with `loaf export volumes`.
An offline host cannot rebuild removed images; `loaf import images` brings
them back.

#### docker prune

Remove what the deployment left behind, as Luntu's cleanup buttons do: stopped service containers, unused networks and
the untagged images of earlier builds. `prune` lists them and asks for confirmation. Chat containers, volumes and
tagged images stay. Uses `--dry-run` and `--force`.

- `--cache` also cleans Docker's unused build cache. All projects on this host share that cache. It also clears
  the GPU kernel cache of the deployment's Ollama in the `models` volume while Ollama is stopped; the first
  answer of each model after the next start then takes longer. [GPU kernel cache](configuration.md#gpu-kernel-cache)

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
`models-research`, `datasets-hub`, `datasets-own`, `datasets-sources`, `chats`, `terminals`, `tools`, `models-training`,
`accounts`, `projects`, `secrets` and `telemetry`. The aliases `transfer` (what was downloaded or built), `local` (what was made here)
and `backup` (both) say what the export is for; `project` (`config` and `installers`) and `volumes`
group the others. `source` needs a source checkout, and `terminals` adds `chats`, `projects` and
`secrets` add `accounts`. Only their names add `datasets-sources` and `secrets`; `secrets` encrypts the export and refuses
`--no-encrypt`. [Passwords and secrets](transfer.md#passwords-and-secrets) ·
[Archive types](transfer.md#select-archive-types)

A source checkout builds the executable from its working files first. Other
installations include the running standalone executable, or the one that the
release wheel and the Debian package carry, or else `loaf` or `data/dist/loaf` in
the project; the dry run checks this too. Exporting `chats`, `terminals`,
`tools` or `telemetry` stops the deployment's services, and export then prints
the command that resumes serving. An `installers` type without NVIDIA toolkit
packages only gets a warning that names the command that caches them.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run`, `--backup-dir PATH` and
`--yes`. An export folder that cannot be created or written is refused before anything stops. If the export fails after
it stopped services, they start again.

- `--verify` checks an existing export without Docker or temporary copies: it
  runs import's checks on every member against the hashes in `loaf.json`, lists
  the types and reports the image platforms. A launcher with another hash than
  `loaf.json` records only gets a warning. It ends with the SHA-256 of the
  archive and the launcher to compare with the recorded values. `--archive PATH`
  selects the export to verify; `--sha256 HEX` fails unless the archive file has
  that SHA-256.
- `--remove` deletes the export folder that `--archive NAME` names in the export directory, after a confirmation, or at
  once with `--yes`. [`loaf inspect`](#inspect) lists the folders. A folder elsewhere, or one that is no export, is refused.
- `--no-terminal-server` leaves out the terminal server: the Open Terminal
  image, and the `terminals` type with its user volume.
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
- `--encrypt` encrypts everything but the list of the contents with the
  deployment's export password, which `loaf secrets -v` shows;
  `--no-encrypt` does not; without either,
  `[transfer] encrypt_exports` decides.
  [Encrypted exports](transfer.md#encrypted-exports)
- `--password-stdin` encrypts this export with a password of its own instead of the saved one. loaf asks for it twice in a
  terminal, and otherwise reads the first line of standard input, which needs `--yes`. loaf does not keep it. With
  `--verify` it reads the password that opens the export.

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
Import accepts archive format 7, and 8 for encrypted exports, which loaf writes. It refuses an archive of
another format; the loaf release that created it can import it.

Import starts no service. [`run`](#run) then starts Luntu; `run offline` or
`run online` starts serving and replays the saved model definitions.

- `models` are added to the model store; `--delete` also removes those that the archive lacks.
- `models-research`, `datasets-hub` and `datasets-sources` add what is missing and never change what is there.
- `chats` and `terminals` need new or empty volumes, unless you add `--replace`; `terminals` adds `chats`.
- `source` replaces the archived files in the project and keeps the others.

Run inside a copied export folder to make it the project; the folder moves to
`data/exports/`. A missing project directory is created once the archive and the
other checks have passed, so a mistyped `--project-dir` changes nothing. A
project without settings gets the model list in effect, as from `setup config`. Importing `source` over guides that standalone setup
exported replaces them with the checkout's `docs/` as a whole. Import groups
progress into archive checks and the stages that apply the selected data.
**Next step** shows `run`, which starts Luntu. A note follows when the settings let models run chat
container commands as root. A selected export supplies its saved namespace.
Only `source`, `installers`, `models`, `models-research`, `datasets-hub`, `datasets-own`, `datasets-sources` and
`models-training` import into another `--namespace`.

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run` and `--yes`. `--archive PATH` selects an export folder or archive file.
`--backup-dir PATH` selects the newest export for the namespace in that
directory; without one, import names an export of another namespace to select
with `--archive`.

- `--password-stdin` reads the password of an encrypted export from the first
  line of standard input. Without it, loaf tries this deployment's own export
  password and then asks.
  [Encrypted exports](transfer.md#encrypted-exports)
- `--sha256 HEX` imports only an archive file with that SHA-256, the value
  that export printed. Import reads the whole archive before the first change,
  so a different archive changes nothing. A dry run does not read the archive
  and does not check it.
- `--delete` mirrors the archived models by removing destination-only blobs, manifests and Modelfiles.
- `--replace` replaces the current data of the imported types, as a restore in Luntu does, instead of
  asking for empty volumes. If the import fails or is interrupted, the earlier data of the volumes comes back. Chat models,
  research models, downloaded datasets and dataset sources are still added; `--delete` removes other chat models. Files (`source`, `config`, `installers`) and image tags are replaced directly and do not come back. Services that run
  stop for the import, Luntu too, unless it imports only files and images, and start again afterwards. After a power
  failure or a kill, the next `import`, `run`, `restart` or `export`, or the next start of Luntu, puts the data back.

Settings of an export by loaf 0.12 or older use names that this release does not read. Import refuses the `config`
type of such an export before it changes anything; `loaf import -config` imports the rest.
- `--with-project` imports into the current directory as a project. Omit
  `--system` and `--project-dir` when using it.

[Import behavior](transfer.md#import-behavior)

### inspect

`loaf inspect` without a path lists the exports in the export directory, newest first, with their size and parts. Uses
`--config-dir PATH` and `--namespace NAME`.

`loaf inspect PATH` inspects any export folder or `.tar.gz` archive file on a host path and print
its parts, file counts, sizes, creation and archive times, deployment,
loaf version, format and launcher presence. Only `loaf.json` (the first
archive member) and filesystem metadata are read; nothing is hashed or
changed, and with a path no project or Docker daemon is needed.

```bash
loaf inspect /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
loaf inspect /media/transfer/YYYYMMDD-HHMM_local-ai-ferry/YYYYMMDD-HHMM_local-ai-ferry.tar.gz
```

In Luntu, `GET /api/system/backups/inspect?path=HOST_PATH` reaches the same
inspection through the command guard. It requires an absolute path inside the
configured backup folder and the `s.view` permission; other host paths are
refused.

### activity

List the newest changes to the deployment, sign-ins and account changes, newest first, as Luntu's Activity page does.
Luntu's list also holds the changes that `loaf` made on the command line since Luntu's first start, with the name of the
host user. Previews, declined questions, commands that only read and `research api` calls add no entry. `-v` adds the
Docker commands. A local path in a command shows only its last part. Uses `--config-dir PATH` and `--namespace NAME`.

### model

List, download, import, export, rename or remove one model. Only `model download` needs network access. `loaf run offline` applies the saved Modelfiles afterwards. [Move a local model](transfer.md#move-a-local-model)

#### model list

`loaf model list` lists the chat and research models with size, time and source, and the models of the model list that
are missing. Ollama does not have to run. Uses `--config-dir PATH`, `--namespace NAME` and `--models-file PATH`.

#### model download

`loaf model download OWNER/REPO:QUANTIZATION` downloads one chat model from Hugging Face by its current commit, such as
`ibm-granite/granite-4.0-h-350m-GGUF:Q4_K_M`, checks the file against the SHA-256 that Hugging Face lists and imports it.
`--as NAME` names the model; without it, the name is the repository's with the quantization as its version.
[`loaf download`](#download) brings the models of the model list instead.

Uses `--config-dir PATH`, `--namespace NAME` and `--dry-run`.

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
to the model list in effect; without an own list, run `loaf setup config` first. An existing entry or Ollama name is never replaced.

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

#### model rename

`loaf model rename NAME NEW` renames a chat model, which needs a running Ollama. Chats and Open WebUI settings that name
the old model have to select the new one. `--research` renames a folder of the research models instead; checkpoints that
were trained on it keep the old name.

Uses `--config-dir PATH`, `--namespace NAME` and `--dry-run`.

#### model rm

`loaf model rm NAME` removes a chat model such as `ferry:v1` after a confirmation, or at once with `--yes`. A name
without a version means `NAME:latest`. It also removes the saved definition, which would otherwise register the model
again at the next offline start, and the model's export folder. Chats in Open WebUI stay. Ollama must run. A model of
`models.ini` returns with the next `loaf download`. `--research` removes a research model instead, named as
`loaf research list` shows it.

Uses `--config-dir PATH`, `--namespace NAME` and `--dry-run`.

### integration

Choose an integration to print. `loaf integration --help` lists the names.

#### integration systemd

Print a systemd unit that starts the deployment and stops it.
Uses `--config-dir PATH` and `--namespace NAME`.

- `--cpu` makes the unit serve with CPU inference.
- `--mode MODE` selects the run that starts at boot: `last` (default) repeats the most recent run,
  `luntu` starts Luntu alone, and `chat`, `all`, `offline` or `online` start that run.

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

Show the settings of the deployment, as Luntu's Configuration page does. The
command prints the loaf version, Python version and installation channel
(source checkout, standalone or Debian package), puts the first source entry
on the `Settings source:` line, lists local source files aligned below it,
then leaves an empty line before the output.

- `list` prints every setting with its value. When the Luntu settings database
  exists, a read-only Luntu backend container supplies the values; otherwise
  the internal seed defaults do. Settings that an earlier release stored under
  names that nothing reads any more follow in a section of their own. Image pins that differ from those of the
  running release follow in the last section, each with the shipped value and `(new pin)`, `(your pin)` or `(kept)`;
  adopt or keep them on Luntu's Images page. [New image versions](configuration.md#new-image-versions-after-an-upgrade)
- `export` with `FILE` writes one file: all settings when FILE ends in `.ini`, or
  the Luntu accounts with their permissions when it ends in `.json`. Neither
  holds a password or a secret. An existing file is never overwritten.
- `import` with `FILE` merges the accounts of such a `.json` file into Luntu's
  accounts. An existing administrator is never changed and no account is
  removed ([rules](transfer.md#accounts-in-an-import)). Settings files load on
  Luntu's Configuration page, where you check the changes before saving.

`config list` warns when such a former setting has another value than the one in
force, and names both. `run` and `restart` do so once for each difference, after
the services have started, and name each new image pin of the release once in a note. An old `config.ini` or
`config.local.ini` has no effect and gets a warning; when it selects another
namespace than the one in force, `loaf` stops and names `cli.ini`.

Without the Luntu image, the stored settings cannot be read. `build`, `import`,
`docker`, `status` and `clean` then warn and use the shipped defaults, which
for `build` includes the shipped image versions instead of pinned ones; every
other command stops. `loaf build luntu` repairs this.

`loaf config` has no `set`, `apply`, `ui-2-cli` or `cli-2-ui` subcommand, and
`--save-only` is gone. Change settings in Luntu's web UI, which saves them to
the settings database and applies them. The internal `luntu.ini` seeds that
database on its first start; the file-only `cli.ini` holds only bootstrap
settings.

Uses `--config-dir PATH` and `--namespace NAME`; `export` and `import` also take
`--dry-run`.

### secrets

List the secrets of the deployment by name and use, and whether the settings
database holds them encrypted. The export passwords, current and former, have a
list of their own with the day of their creation. `-v` also prints the values, after a
confirmation; `--allow-secrets-printing` skips the question for
non-interactive use. Luntu's activity list then shows that values were printed,
not the values.

`loaf secrets encrypt` asks for the password of the Luntu account `admin`, or of
an administrator when `admin` cannot sign in, and encrypts every secret in the
settings database with it, like the prompt in Luntu. The stored first password
of `admin` is deleted, so write it down first. From then on `-v` asks for that
password. Services read their own copies and start without it. New and renewed
secrets are encrypted without the password. A lost password loses no secret:
`loaf research ui-account admin` sets a new one and returns the secrets to the
unencrypted state until you encrypt them again. Luntu itself does not reset or
delete the account that encrypts the secrets.

`loaf secrets renew NAME` creates a new value and starts the services that use
it again. It names them and asks first; `--yes` skips the question and
`--dry-run` only shows them. A renewed export password stays as a former one.

`loaf secrets remove NAME` removes a former export password, for example
`export-password-20261201`, after a question. No other secret can be removed.
[Export passwords](transfer.md#export-passwords)

`loaf secrets derive` makes the export password from the password of a Luntu
administrator, after a warning: both deployments' administrators then need the
same password. The export password changes with that Luntu password; renewing it
makes it random again.
[Use the Luntu password](transfer.md#use-the-luntu-password)

`--password-stdin` reads the password from the first line of standard input, for
`encrypt`, for `derive` with `--yes` and for `-v` with `--allow-secrets-printing`:

```sh
loaf secrets encrypt --password-stdin < password.txt
loaf secrets -v --allow-secrets-printing --password-stdin < password.txt
```

Uses `--config-dir PATH`, `--namespace NAME`, `--dry-run` and `--yes`.

[OpenLIT sign-in](insight.md#openlit)

### test

```text
loaf test [OPTIONS] [last|failed|PART|GROUP|TEST ...]
```

Run the verification suite. The Debian launcher uses its bundled suite by
default. To run checkout tests, use the checkout's launcher or select the
checkout with `--project-dir PATH`. The Debian launcher uses the selected
checkout's editable virtualenv. Use `--config-dir PATH` to select test
settings for a project.

Every test has a **group**, what it verifies, and a **part**, what it needs.
Without words, `loaf test` runs the `baseline`: the tests that need only the
host and the test packages and take at most 0.5 s each. Words select other
tests:

| Word | Selects |
| --- | --- |
| *(none)* | the `baseline` |
| `baseline`, `extended`, `docker`, `network`, `cpu`, `gpu`, `browser`, `power-loss` | the tests of these parts; `all` is every part |
| `+PART`, `-PART` | adds or removes a part, as in [Select command parts](#select-command-parts): `loaf test all -power-loss` |
| `config`, `setup`, `cli`, `models`, `services`, `luntu`, `research`, `lotse`, `transfer`, `packaging`, `workflow` | narrows the selection to these groups; without a part word, their baseline: `loaf test lotse`, `loaf test research all` |
| `test_MODULE[.CLASS[.METHOD]]` | narrows the selection to these tests; without a part word, whatever their part: `loaf test test_debian` |
| `last` | repeats the most recent `loaf test` that had words or runtime options, alone |
| `failed` | runs the tests that failed or erred in the most recent run, alone; a failed class fixture reruns its class |

The selection is the tests of the parts, of the groups (default: all) and of
the named tests (default: all). The parts are:

| Part | Needs |
| --- | --- |
| `baseline` | the Docker-free host and the test packages; at most 0.5 s a test |
| `extended` | the same host; over 0.5 s a test |
| `docker` | Docker Engine 26 or newer, Compose, the built images and `dpkg-deb`; no internet |
| `network` | the internet (Hugging Face, npm, PyPI); the MCPO workflow also Docker |
| `cpu` | Docker, the images, model serving and the research worker on the CPU |
| `gpu` | the same on the configured NVIDIA or AMD GPU |
| `browser` | Docker, an NVIDIA GPU, the internet and Chromium |
| `power-loss` | Docker for a virtual machine (QEMU); the internet for its first build |

`loaf test --check-deps` reports which parts have every prerequisite, without
running tests. It exits nonzero only when the baseline is incomplete.

The runtime options filter the selection by the estimated runtime of each
test. `DURATION` is a number with `ms`, `s`, `min` or `h`; a bare number
counts as seconds: `500ms`, `0.5s`, `5min`, `1h`.

- `--max-runtime DURATION` keeps each test whose estimate, with the class and
  module fixtures it needs when it runs alone, is at most `DURATION`.
- `--min-runtime DURATION` keeps each test above `DURATION`, the complement of
  `--max-runtime` with the same value.
- `--max-total-runtime DURATION` sorts the tests by estimate, fastest first
  and ties by name, and keeps them while their sum, with each class and module
  fixture once, stays within `DURATION`. It stops at the first test that does
  not fit.

They apply in this order. Without a part word they start from every part whose
prerequisites this host has, and name the parts they leave out: `loaf test
--max-total-runtime 300s` runs as much of everything as fits into five
minutes here. With part words nothing is left out, and a part that lacks a
prerequisite fails in `Test Precondition`.

An estimate is the moving mean of the test's measured runtimes; an entry
whose mean lies outside the range of its own samples, a blend with the
measurement of an older launcher, estimates with its last sample until the next
sample replaces its mean. A test that
never ran counts with its part's capability score (baseline 0.02, extended 0.8,
docker 0.5, network 60, cpu 30, gpu 25, browser 190, power-loss 105), scaled
to this host by `H = sum(c_i * t_i) / sum(c_i^2)`, fitted from the measured
runtimes `t_i` and scores `c_i`; before the first measurement `H` is `1`. An
unmeasured class or module fixture counts like one test of its part. When any
selected test lacks a real measurement, the run starts with a note naming how
many of the scored tests are estimated.

- `--dry-run` prints the selection without running it: the tests per group
  and part, the predicted time and a line such as `Test images: 7, predicted
  4m10s` for the images that the selected tests need. With `-v` it lists each
  image with its last build and each test with its part and estimate; `*`
  marks an estimate without a measurement. It calls no Docker. The runtime
  options select by the test runtimes alone; image builds do not count in
  them.
- `--full` runs the parts `power-loss` and `browser` in their full profile,
  the one a release check takes; without it they run their small profile.
  The power loss check then moves 96 MiB instead of 14 MiB with the kernel's
  default writeback and adds time cuts to its event cuts; the browser workflow
  downloads its models instead of importing them from the test cache. The
  selection, the suite titles and the `--badges` record name the profile of
  each such part, such as `power-loss (small)`. The runtimes of a full run are
  kept under `TEST_ID[full]`, so that each profile estimates with its own.
  `failed --full` reruns the failed tests in the full profile; `last` repeats
  the profile it had. [Power loss check](../specification/testing.md#power-loss-check)

```bash
loaf test
loaf test all -power-loss
loaf test lotse research
loaf test docker test_debian
loaf test --dry-run --max-total-runtime 300s
loaf test --max-runtime 500ms
loaf test power-loss browser --full
loaf test power-loss --fresh-runtimes -v
loaf test failed
```

The default report shows one overall counter: progress, outcome counts and
ETA. `-v` adds each test suite with its own counter and ETA. `-vv` adds each
test name and result. Both end with a `Total` of the results of all suites. The overall bar moves to the next line when there is
too little room in the terminal. A suite holds the tests of one group in one
part; the baseline runs first, then the optional parts, each in group order and
fastest first. Tests that the selection leaves out are not run and not counted.
Non-verbose runs save timings in the `tests` section of the
[runtimes file](configuration.md#runtimes-file), also of the class and module
fixtures; those in the `tests/runtime_measurements.json` of an older launcher
move there with the next run. Each new run
contributes a quarter of the moving average; `-vv` measures nothing. After
a change that made tests much faster or slower, `--fresh-runtimes` stores
the runtimes of this run in place of the moving means of the tests that
ran, such as `loaf test all --fresh-runtimes -v`. Failed, erred, skipped and unselected
tests keep their previous timing, and removed cases are dropped. The next sample also
replaces a mean that an older launcher stored without a run count. A test or fixture
that built an image of its own for 30 s or more keeps its timing, and a note names it. After the run, a note names each
baseline test whose moving mean is above 1 s and each extended test below 0.25 s, so
that its `@optional("extended")` decorator can move. `failed.json` and `last.json`
beside the timings keep what `failed` and `last` repeat.

Each non-verbose run replaces its log. The Debian default is `tests/test.log`
under the system data directory, and the default of a checkout or portable project is
`data/tests/test.log`. The file records individual results, captured test
output, and failure tracebacks. The terminal prints the log path.
[Configure the test log](configuration.md#test-log)

If a selected test declares prerequisites, `Test Precondition` runs first.
Checks cover the Docker and Compose requirements, local images, GPU access,
scratch space, and the pinned dependencies for the Open Terminal runner API
as needed by the selected tests. A failed check reports what to fix and
stops the run before the test suites start.

If a selected test declares test images, `Test images` builds them after the
baseline part, right before the first suite that needs one, one at a time:
the MS-SWIFT workers, the document preparation and Luntu for the research
workflows, the Debian dependency images, the browser's and the power-loss
machine's images, and warm-ups that fill Docker's build cache for the
workflows' own `loaf build`. Their build times are kept apart from the tests,
under the step `test-images` of the runtimes file, and count in the ETA. A
failed build does not stop the run; the tests that need the image err at once.
The worker, document preparation, browser and power-loss images stay until
`loaf clean`; the others go at the end of the run.
[Test images](../specification/testing.md#test-images)

Independent tests of the `docker`, `network`, `cpu`, `gpu`, `browser` and
`power-loss` parts run concurrently with `[tests] jobs` workers
(default 2; `LOAF_TEST_JOBS` overrides it); classes with class or module
fixtures, fixed-order classes, and asyncio tests stay sequential. Use `-vv`
to see each case name and result on one line. Terminals show green for
passes, yellow for skips and expected failures, and red for failures.
Set `NO_COLOR` for plain output.

In a plain `python -m unittest` run, a test of a part that needs more than
the host skips and names the command that runs it, such as
`Run: loaf test docker test_docker.DockerTests`; an `extended` test runs.

- `--badges` records the run and refreshes the badge of each part that ran.
  It counts whole parts, so it takes part words only, without groups, test
  names, runtime options, `last` or `failed`; it takes `--full`. In a checkout, it updates the
  [test run record](../records/testing.md), with a table of the groups and
  parts, and the README links. The bundled suite writes reports and badges
  under `tests/docs/` in the deployment data directory.

[Verification guide](../specification/testing.md)
