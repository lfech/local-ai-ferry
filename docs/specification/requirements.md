# Requirements

[Architecture](../architecture.md) · [Development](development.md) · [Verification](testing.md)

Each requirement is one testable statement; "shall" is implied. IDs are stable: add new ones, never renumber.
`[x]` marks a requirement the current code meets, `[ ]` one still to be done.
The [architecture](../architecture.md) explains the design; this document decides it. Changes need the author's approval.

## 1. System description and goals

Local AI Ferry (`loaf`) carries a complete local AI chat and research environment from a connected preparation host
to disconnected Debian hosts and runs it there. It packages pinned upstream components (Ollama, Open WebUI, Open
Terminal, MCPO, SearXNG, OpenLIT, MS-SWIFT) with Docker Compose and owns only their integration: preparation, serving,
isolation, transfer, provenance and verification. Upstream tools own inference, chat, tools and learning.

Roles: the **loaf administrator** (host account with Docker access) runs the CLI and manages every application's
accounts; **Open WebUI users** chat with released models; **Open WebUI** and **OpenLIT administrators** manage their
applications; **researchers** work in Luntu, loaf's research UI.

- [x] **SYS-1** Offline first: after preparation on a connected host, a disconnected host installs, imports, serves and exports without any network access.
- [x] **SYS-2** Local and private: models, chats, traces and research data stay on the deployment's hosts; nothing is sent to external services by default.
- [x] **SYS-3** Reproducible: every component is pinned and verified by hash, so the same export yields the same deployment on another host.
- [ ] **SYS-4** One place for every change: administrators operate the deployment in Luntu (4.5), and `loaf` makes the same changes from the command line and from scripts; both plan, validate, lock and report them, and plain Docker commands remain usable for inspection.
- [ ] **SYS-5** Lightweight by default: serving needs only Ollama, Open WebUI and Luntu; every other service is optional, off by default and adds nothing when off.
- [x] **SYS-6** Least privilege: each service gets only the networks, mounts and capabilities it needs; only Open WebUI is published, on loopback.
- [x] **SYS-7** Integration, not reimplementation: upstream features are used through configuration and thin glue, never by forking or patching upstream code. Luntu, loaf's own research UI, drives pinned upstream tools only through their command lines and configuration files; Lotse (LTS-1) extends MS-SWIFT only at run time through its documented extension maps (optimizer, callback and loss) and changes none of its files.

## 2. General

Where loaf runs, how it is delivered, and the rules that keep its supply chain reproducible.

- [x] **GEN-1** Targets: native Debian 12/13 and Debian 12/13 in WSL2 on Linux amd64, with Docker Engine, Buildx and Compose ≥ 2.26.1; other hosts are unsupported, not refused.
- [x] **GEN-2** The launcher uses only the Python ≥ 3.10 standard library, so it runs on a bare offline host; the standalone executable carries its own Python runtime.
- [x] **GEN-3** Three channels deliver one launcher: source checkout (development), standalone executable (portable folders), Debian package (system deployment); each runs Compose with its own deployment files and ships its release's guides for `loaf docs`.
- [x] **GEN-4** No backward compatibility before v1.0.0: contracts, settings and CLI may change without shims, keeping the CLI slim; a removed name is refused with its replacement.
- [x] **GEN-5** Upstream images are never patched without author approval; loaf configures them only through settings, environment and database values.
- [x] **GEN-6** Packages (hash) and models (commit) are pinned; base images are pinned by an optional `[images] <name>_image_hash` digest, shipped set for every default, so the default build is reproducible offline; an unpinned or changed base is the user's responsibility to downgrade when it breaks. The OpenTelemetry collector of the telemetry image is such a base (`[images] telemetry_image`). The data-preparation image's Python base is one too (`[images] dataprep_image`). The released packages and binaries that images build from (MCPO, Docling, Data-Juicer, gitleaks) are chosen by `[images] <name>_version`: the shipped release builds offline from the lock that ships with loaf, another one from a lock with hashes (gitleaks: the checksum from its release's checksums file) that loaf resolves online once and keeps in the settings folder (part of the `config` type); an offline build without that lock is refused with the command that creates it.

## 3. Configuration

How settings are found and layered, and who may read them. A deployment is a project folder with settings and data; the code stays in the channel's own files.

- [ ] **CFG-1** One settings database in the `luntu` volume holds every setting of the deployment, and Luntu's web UI is where users change them (CTL-8). The packaged `luntu.ini` is only loaf's internal initial seed: the first start fills the database from it, and later starts only supply its defaults for settings the database does not hold yet; stored values always stay. The packaged `luntu.ini` holds exactly the built-in default of every database setting. Configuration layers, local setting override files and CLI configuration edits or synchronization do not exist; the CLI reads settings through the Luntu backend. `models.ini` remains the model catalog; no other file appends to it.
- [x] **CFG-2** Exported `OLLAMA_IMAGE` (tag with digest), `OLLAMA_MODE`, `OPEN_WEBUI_IMAGE`, `OLLAMA_CONTEXT_LENGTH`, `OLLAMA_STARTUP_TIMEOUT` and `CUDA_VISIBLE_DEVICES` override the settings for Compose, for one-off runs without editing files.
- [x] **CFG-3** A project `.env` is ignored unless `[launcher] docker_env_enable = true`; then its variables override settings too and `loaf status` lists the file, so no hidden file changes a deployment.
- [x] **CFG-4** A project holds only settings and data, never code; `--project-dir`, `--config-dir` and `--system` select it; `--project-dir` and `--system` always take precedence and exclude each other; the default is the current directory if it is a project, else the project that holds the activated virtualenv, for the Debian package the system deployment; `setup` prepares the current directory. Without a project, the error names `--project-dir` and `--system`.
- [ ] **CFG-5** Every secret that loaf manages is in the same volume as the settings database, readable only by the services that need it and by host accounts with Docker access. No secret is in an image, a command line, a log or Luntu's activity list. Exports leave all secrets out, except the type `secrets`, which only an encrypted export holds and which carries the account hashes, the first password, the OpenLIT password and every export password with the day of its creation (BAK-4), and `loaf clean` keeps them. A replaced export password, renewed, derived or by an import, stays as a former one until somebody removes it. Settings files and imported installers are owner-only in a project; in the system deployment readable by group `docker`, with new directories 0750.
- [x] **CFG-6** The Debian package upgrades with apt like any package, and the terminal key survives the upgrade.
- [ ] **CFG-7** `loaf secrets` lists the same secrets as Luntu's Secrets page (CTL-9) by name, the export passwords with the day of their creation, and removes a former export password; values print only with `-v` after confirmation (`--allow-secrets-printing` for scripts). `loaf export` never prints the saved export password and names `loaf secrets -v`; Luntu shows it once with the export that it encrypts, to be written down, under the rules of CTL-9.
- [ ] **CFG-8** Outside the database stay only what loaf needs before it can read it or what guards it, in the packaged `cli.ini`: the namespace, the system configuration path, the package directories, Luntu's own port, the archive signature check and the test settings. The CLI reads these file-only settings directly; every deployment setting comes from the Luntu backend, and the CLI never reads a host-side settings mirror or the settings database file.
- [ ] **CFG-9** Everything loaf generates for a deployment goes into that deployment's data folder: `<checkout>/data` for the source checkout, `<project>/data` for a portable deployment (standalone executable or `--project-dir`), and the system data directory (`/var/lib/loaf`) for the Debian system deployment. This covers the checkout's virtual environment (`data/.venv`), exports (default `[transfer] backup_dir = exports`; a relative path resolves against the data folder, so the defaults are `<checkout>/data/exports`, `<project>/data/exports` and `/var/lib/loaf/exports`), builds and the install cache, logs, test artifacts and measurements, lock files such as `.run.lock`, and import recovery notes. Nothing generated stays outside it; a project folder otherwise holds only what the user writes or copies in.

## 4. Launcher

The `loaf` CLI drives every change through Docker Compose. It plans steps, validates first, holds a lock and reports each step on one line.

### 4.1 Execution

Safety and predictability of a run: one writer per deployment, validation before change, and no surprises from Docker.

- [x] **LCH-1** A per-directory OS lock (group `docker`, mode 0660) is held across Compose transitions and transfers, so two launcher runs never change one deployment at once.
- [x] **LCH-2** Root refuses to change a project another user owns unless `--allow-root` is given, so files never end up owned by root by accident.
- [x] **LCH-3** Serving and build plans validate the Compose configuration, settings and keys before changing services or building images.
- [x] **LCH-4** Execution stops at the first failed step and keeps completed downloads and exports, so a rerun resumes instead of starting over.
- [x] **LCH-5** `--dry-run` describes the planned steps without changing Docker state; a read-only lookup of the settings database through a disposable, network-disabled Luntu backend container is allowed when the database exists. `-vv` prints the exact commands with their environment instead.
- [x] **LCH-6** Startup uses local images only (`--no-build --pull never`), so serving never reaches a registry; every Compose service has `scale: 1`.
- [x] **LCH-7** Option names are never abbreviated; `--wait-timeout` bounds the Compose readiness wait, 300 s by default, `0` without limit.

### 4.2 Output

Every command reads as a short list of actions, so that a long run and its failures stay readable.

- [x] **OUT-1** One line per step: an imperative description, then `[ok|kept|skip|warn|fail|error|abort]`; a running step shows `[working]`, its elapsed time after 5 s, and a bar with ETA when a previous run took ≥ 15 s.
- [x] **OUT-2** Step and child output goes to the workflow's log, never between status lines; only `Note:` and `Warning:` lines follow their step, and a summary closes the command.
- [x] **OUT-3** Every failure has one shape: the status line, the step's last output lines indented `  | `, `Full output: PATH` to the complete log, and a last line naming what failed.
- [x] **OUT-4** `-v` streams live Compose and step output instead of logging it; `Ctrl-C` clears progress and prints `Interrupted.` without a traceback (`loaf test` saves timings and exits 130).

### 4.3 Setup

`loaf setup` prepares a host, also offline from cached installers.

- [x] **SET-1** `loaf setup` runs named parts or `all`, the parts that fit the installation type; a default part the host cannot use yet is skipped with its reason, a named one fails with it.
- [x] **SET-2** `--force` replaces only the parts named on the command line and is refused with `all` or none; a replaced settings file is saved as `NAME.old` in a private temporary directory, whose path is printed.
- [x] **SET-3** The `docker` part installs Engine, CLI, Compose and Buildx from a local APT index in the installer cache: Debian 12 from Docker's repository via a pinned key, Debian 13 from its own packages; the same works offline from an export.

### 4.4 Images and maintenance

Local images are built from pinned bases and recipes; maintenance commands inspect and clean without touching data.

- [x] **IMG-1** `loaf build` builds the core images and those of enabled optional services from pinned bases; `--with-apt-repos` applies the configured APT sources to the terminal image.
- [x] **IMG-2** `loaf upgrade` explicitly pulls updated upstream bases and rebuilds the same images; serving uses them only after a restart.
- [ ] **IMG-3** Every `[images] <name>_image` names the upstream base (`repository:tag`) that loaf's recipe patches; `<name>_image_hash` optionally pins its digest; `<name>_mode` picks the recipe variant where one exists (`ollama_mode` = cpu, cuda12, cuda13, full or rocm, which also replaces the former `[ollama] gpu_backend`; rocm and a `-rocm` tag require each other; `swift_mode` = cuda on `vllm_image`, cuda-slim or cpu on `swift_image`); this covers Ollama, Open WebUI, vLLM, the MS-SWIFT worker, Open Terminal, SearXNG and the OpenLit app and ClickHouse images; variants already named by the tag are documented, not configured twice.
- [x] **STS-1** `loaf status` reports deployment, project, WebUI URL, settings source, Docker and Compose versions, configuration, images, GPU access and services, using disposable network-disabled probes; Compose 2.26.1–2.29.x warns, older fails.
- [x] **DCK-1** `loaf docker` lists or removes the deployment's containers, images, volumes and networks by namespace; removal asks unless `--force`.
- [x] **CLN-1** `loaf clean` removes caches, temporary files and bytecode; `--full` also the virtualenv and build output and asks before removing cached installers; Git work, exports, settings, credentials and Docker data are always kept.
- [x] **DOC-1** `loaf version`, `loaf docs` and `loaf completion` report the installation, print the release's guides and manual page, and complete commands, types and options in Bash.

### 4.5 Control center

Luntu is the one place to operate a deployment from the browser: services, settings, models, secrets, images, volumes and accounts.

- [ ] **CTL-1** Luntu runs after the first start of a deployment, which creates it, and stopping every service from Luntu leaves Luntu running. An account with the permission to control services can stop Luntu itself from the Overview after a confirmation that says that the web page and the sign-in are unavailable until Luntu is started again on the host, and that shows the host command that starts it.
- [ ] **CTL-2** A small command guard in its own container of the Luntu image runs Docker commands for Luntu. It does not mount the Docker socket: it reaches Docker only through its own socket proxy (RUI-10), which only loaf on the host starts. It accepts only typed commands from a fixed list with a bearer key on an internal network, checks every name against this deployment's services, images and volumes, builds the Docker command itself and never runs a command text, image name or path that Luntu or a browser sends.
- [ ] **CTL-3** The Overview starts, stops and recreates every service and switches the whole deployment between online and offline; each command is shown with its effect and confirmed before it runs.
- [ ] **CTL-4** One switch decides for the whole deployment, and no service has an online setting of its own. Online, every enabled service is online: model and dataset downloads, web search, Ollama cloud features, Open WebUI downloads, chat containers, image builds and upgrades. Offline, every service is offline except web search, which can run on the local network only and shows that in General and Overview; only the predefined routes for local connectivity stay open (published ports and the local routes of the chat containers, TRM-4). What the host's local network reaches is the administrator's responsibility; loaf does not check it.
- [ ] **CTL-5** The Images page builds, rebuilds, upgrades and deletes every image of the deployment and pins another version of its base by tag and digest, of MCPO by its release, and the releases that an image builds from besides its base (dataprep: Docling, Data-Juicer, gitleaks) each by name; it returns to the shipped version, cleans untagged loaf images and the build cache, and refuses to delete the image of a running service.
- [ ] **CTL-6** The Volumes page inspects every volume of the deployment and deletes one that no container uses; the volume that holds the settings database is never deleted there.
- [ ] **CTL-7** The Models page of System downloads, renames and deletes chat and research models, default models included; a deleted default model returns only through Restore default models. Research keeps its own Models page (RUI-19).
- [ ] **CTL-8** The Configuration page is the only place where users change settings, and it shows every setting with its help and default, validates a change, names the services that applying it recreates and recreates only these. Its General section switches every optional service on and off and shows each one's state, such as running, building its image or downloading. The section of a service that is off is greyed out; that of a service that is still building or downloading can be edited by every account with the permission.
- [ ] **CTL-9** The Secrets page lists every secret redacted, shows a value only after its eye button is pressed, renews it on request and notes every display in the activity list without the value. The export passwords have a section of their own: the current one and the former ones with the day of their creation; only a former one can be removed.
- [ ] **CTL-10** Clicking the account name opens the account panel: the own theme and password and, with permission, creating, renaming, blocking and deleting accounts and assigning permissions. A click outside the panel and the x at its top right close it without saving. Permissions are: open Research, see all research (every account, read only), change all research (act on every account's research as its owner, with the matching job permissions), start jobs, publish models to chat; see the system (every System page and the accounts, read only, secrets redacted), control services, switch online and offline, manage images, change the configuration; download models, rename and delete models; delete volumes, show and renew secrets, manage users. The roles are offered in the order Custom, Viewer, Operator, Researcher, Administrator: Viewer sees everything and changes nothing, Operator, Researcher and Administrator are fixed selections too, and any other selection is Custom. The server checks the permission of every request, an account gives only permissions that it has, and the last administrator cannot be demoted, blocked or deleted.
- [ ] **CTL-11** The sidebar shows Overview, Chat, Insight, Research and System in this order, and only the entries that the account may use. Chat and Insight open Open WebUI and OpenLIT. Research and System fold and unfold with a symbol. A section whose image is missing or whose service does not run is not clickable and says why.
- [ ] **CTL-12** The Activity page lists every typed command with time, account, the Docker command it became and its result, refused ones included.
- [ ] **CTL-13** The tables of images, volumes and models sort by name, size and time (last build, creation, download) in both directions.
- [ ] **CTL-14** The Backups page of System lists the export folders in `[transfer] backup_dir` with date, size, contents and whether they carry the launcher, creates a backup, restores one and deletes one. A green *verified* field shows an export whose archive passed Verify on this host and did not change since; Verify asks for the password that no saved one can replace. A padlock before the name of an encrypted export is open when one of the export passwords (CTL-9) opens it, else closed. Creating and restoring use one dialog: three purposes (transfer, local data, full backup) choose the parts, which it shows in two columns, downloaded or built and made here, with images, installers and source, models, datasets, Luntu, Open WebUI, research and traces as sections; creating starts with the defaults of BAK-5, restoring with every part the export holds, and a missing part stays visible as such; a part that needs another one checks it too. The dialog says what the choice leaves out or replaces and takes the password of an encrypted export: the saved one or one entered for this export, which no command, log or file holds. A restore adds what BAK-4 and RST-3 add and replaces the other parts. Both show their plan like BAK-7 and run as typed commands (CTL-2) that stop the services they need stopped and start again those that ran. While a restore of accounts, projects or secrets runs, Luntu neither reads nor writes that volume and shows only the restore's progress; afterwards it reloads. While a restore of other research data runs, Luntu refuses every change to research data. Restoring accounts, also with projects or secrets, needs the permission to manage users. A backup made from Luntu carries the launcher when the installation has one.

## 5. Serving

Ollama serves chat models to Open WebUI in an online or offline profile; optional services join the same Compose project.

### 5.1 Profiles

Compose profiles group the services; the launcher starts, stops and switches them as a whole.

- [x] **SRV-1** Compose profiles: `download`, `online`, `offline` for Ollama and Open WebUI, plus the optional `terminal`, `mcpo`, `web-search`, `insight` and `research`; the build-only `research-build` holds the MS-SWIFT worker image, whose service never starts.
- [ ] **SRV-2** `loaf run` starts only Luntu; `loaf run offline|online` starts serving in that mode and `loaf run all|chat|SERVICE` starts those services; `loaf run last` repeats the most recent explicit `loaf run` (Luntu alone when none is recorded); `stop` uses one `down`, `restart` one `up --force-recreate`.
- [x] **SRV-3** Switching profiles stops the competing services before the shared volumes change hands; serving restarts with Docker unless loaf stopped it; the downloader never starts by itself.
- [x] **SRV-4** Every Docker resource name starts with the namespace (`loaf` or `loaf-NAME`, also the Compose project); images are `loaf/<name>:latest|NAME`, so deployments on one host never collide.

### 5.2 Networks

Each service gets only the networks it needs; offline operation relies on internal networks and physical disconnection.

- [x] **NET-1** Open WebUI is the only service published by default, on `127.0.0.1:3000` (container port 8080); other access is the administrator's choice.
- [x] **NET-2** Open WebUI reaches Ollama at `http://ollama-offline:11434` in both modes (an alias online) and reaches no other model server; the knowledge server (KNW-1) is none, and an optional reranker is reached only through it.
- [x] **NET-3** Offline Ollama uses only the internal `inference` network; online Ollama the outbound `connected` bridge for model downloads and cloud features.
- [x] **NET-4** Terminal, MCPO and SearXNG control networks are internal; SearXNG alone also joins the outbound `web` bridge to query search engines.
- [x] **NET-5** Offline settings disable Ollama cloud features and automatic WebUI downloads; both modes opt out of telemetry; physical disconnection is the actual isolation.

### 5.3 Ollama

Ollama is built from pinned recipes for CPU, CUDA and ROCm and replays saved models on start.

- [x] **OLL-1** One Ollama image and startup wrapper serve both profiles; the wrapper replays saved `.model` files from `/ollama/config` after the API is up, and a replay failure blocks readiness, so WebUI never starts on a half-imported store.
- [x] **OLL-2** Ollama defaults to a 16,384-token context and a 60 s API startup wait; both are settings.
- [x] **OLL-3** NVIDIA GPUs are the default (CUDA 13 needs driver ≥ 580, CUDA 12 ≥ 550) through a device reservation; `--cpu` adds `compose.cpu.yml` to remove GPU requests; restart keeps CPU while Ollama runs on CPU.
- [x] **OLL-4** `[images] ollama_mode = rocm` (experimental) requires a `-rocm` base tag and maps `/dev/kfd`+`/dev/dri` on Debian or `/dev/dxg` with read-only WSL libraries; it checks host files before changes and fails unless Ollama discovers a ROCm device, never falling back to CPU silently.

### 5.4 Open WebUI

Open WebUI is the user-facing chat application; accounts are its own, chats stay private.

- [ ] **WUI-1** Accounts, chats and settings persist in the `chats` volume; the first sign-up creates the administrator and closes sign-up; later accounts are created by the administrator.
- [x] **WUI-2** `ENABLE_ADMIN_CHAT_ACCESS` and `ENABLE_ADMIN_EXPORT` are `false`: no account, administrators included, reads or exports another account's chats.
- [x] **WUI-3** Model access control stays on (`BYPASS_MODEL_ACCESS_CONTROL` unset): a new Ollama model is visible to administrators only until an administrator grants access.
- [x] **WUI-4** API keys are enabled by default (`[openwebui] api_keys_enable`); a non-admin account needs the administrator's **API Keys** permission.
- [x] **WUI-5** `[openwebui] auth = false` runs without sign-in (`WEBUI_AUTH=false`); it is chosen before accounts exist and relies on the loopback binding.
- [x] **WUI-6** Loaf writes its `[openwebui]` settings into Open WebUI's stored configuration on every container start and after `run` and `restart`, so a changed setting in the settings database also reaches existing volumes.

### 5.5 Remote access and integrations

Reaching a deployment from other machines and tools is the administrator's explicit choice; loaf prints configurations but installs none.

- [x] **ACC-1** Remote access is opt-in: SSH forwarding, an HTTPS reverse proxy, or publishing on the local network (native Debian, WSL2 NAT or mirrored), each documented and reversible.
- [ ] **INT-1** `loaf integration` prints a systemd unit that starts a chosen run mode at boot (default `last`; the Debian package's unit uses `last`), nginx or Apache HTTPS reverse proxies (with insight dashboards), and Continue, Kilo Code and Open WebUI Tether configurations for the selected models; it changes nothing itself.

## 6. Models

Two model stores with one format and engine each: GGUF chat models for Ollama and safetensors research models for MS-SWIFT. Every model is pinned and verified before it enters a store.

- [ ] **MOD-1** Two stores with one format and engine each: chat models as GGUF in `NAMESPACE-models` for Ollama; research models as safetensors in `NAMESPACE-models-research` for MS-SWIFT. Volumes and their archive types are named after their function (decision 12).
- [x] **MOD-2** A `[models.chat.<name>]` section has exactly one source: `model_gguf = hf.co/OWNER/REPO:QUANT` with a 40-character `revision_gguf`, whose quantization selects exactly one `.gguf` of that commit, or `path` to one GGUF file.
- [x] **MOD-3** A `[models.research.<name>]` section has exactly one source: `model_safetensors = hf.co/OWNER/REPO` with a 40-character `revision_safetensors`, or `path` to a Hugging Face layout folder with `config.json`, tokenizer and `*.safetensors`.
- [x] **MOD-4** Unknown keys, unpinned or abbreviated revisions, both sources or none are configuration errors; a relative `path` resolves against the folder of the INI that names it.
- [ ] **MOD-5** `loaf download models` fetches Hugging Face entries on a connected host and checks each file's size and SHA-256 against the repository metadata; `loaf model import PATH --as NAME` registers a local GGUF file, an exported chat model folder or a safetensors folder without network, stopping chat serving and starting it again as `research export` does, and writes its entry to the model list in effect; `loaf model export NAME --to DIR` copies a chat model's Modelfile with every file it references, or a research model's folder, out with no more extra disk than the model's size, and refreshes the saved Modelfile.
- [x] **MOD-6** Chat import runs `ollama create` in a network-disabled container, keeping Ollama's own layout; research import copies files with `loaf-model.json` (source, revision or origin, per-file size and SHA-256) and refuses a different existing folder of that name.
- [x] **MOD-7** A local model INI replaces the whole selected list; named sections replace `[models.default]`; `name` sets the Ollama alias, by default `<name>:latest`.
- [x] **MOD-8** `loaf model rm NAME` removes a chat model after a confirmation (`--yes` without a terminal): its Ollama registration, the saved Modelfile that offline startup would replay, and its export folder.

## 7. Chat tools

Optional services that give chat models tools: a terminal per chat, MCP tools, web search and a knowledge base. Each is off unless enabled and reachable only from Open WebUI.

### 7.1 Terminal server

A provisioner creates an isolated Open Terminal container per chat, with persistent account folders and bounded resources.

- [x] **TRM-1** The terminal server runs only with `[open_terminal] enabled = true`; it requires WebUI authentication and a valid bearer key, checked before serving and in dry runs.
- [x] **TRM-2** A provisioner gives each chat its own container (drafts one per account) on its own internal bridge, with CPU and memory limits, a bounded `/tmp` and no published port.
- [x] **TRM-3** `/home/user` is the account's folder (a subpath of one user volume) and `/home/chat` the chat's; no container sees another account's folder; `HOME` is `/home/user`, so dotfiles persist.
- [ ] **TRM-4** Online, chat containers have outbound access (CTL-4). Offline, `network = isolated|host|local` sets their local routes: `isolated` and `host` have no default route (`host` reaches the host as `host.docker.internal`); `local` adds outbound access; shared bridges block traffic between chat containers.
- [x] **TRM-5** `root = false` runs commands as a user named after the Open WebUI account, with `sudo` for apt, apt-get, apt-cache and dpkg only; `root = true` runs as root with `no-new-privileges`; a mode change replaces containers and keeps folders.
- [x] **TRM-6** `max_workspaces` bounds running containers of all accounts, `max_workspaces_per_account` those of one; an account at its limit first gives up one of its own idle containers.
- [x] **TRM-7** A sweep (after start, then hourly) removes containers and folders of deleted chats and accounts, unless Open WebUI's user table is empty; temporary chats lose theirs after `idle_seconds`.
- [x] **TRM-8** Workspace responses carry `X-Content-Type-Options: nosniff`, and every browser-runnable type gets a `sandbox` content security policy.

### 7.2 MCPO and web search

Prepared, pinned tool servers that Open WebUI calls over internal networks.

- [x] **MCP-1** MCPO starts only with `[mcpo] enabled = true`; its npm and Python packages are pinned, installed in a disposable container, probed without network and mounted read-only; Open WebUI connects over an internal bridge with a bearer key.
- [x] **WEB-1** SearXNG is pinned, publishes no port and only Open WebUI reaches it; enabling it turns on the global web-search default, while a model's own settings still win.

### 7.3 Knowledge base

A read-only knowledge server of loaf's own that Luntu fills from confirmed datasets and Open WebUI searches in chat
([knowledge base](../proposals/knowledge-base.md)).

- [ ] **KNW-1** With `[knowledge] enabled = true`, loaf runs the service `knowledge` from `loaf/knowledge` with `scale: 1`. It is reached only by Open WebUI on the internal `knowledge` network, reaches only Ollama (and an optional reranker), mounts its volume read-only, and has no Docker access.
- [ ] **KNW-2** Only the runner's typed `knowledge-build` job writes a knowledge base, from the confirmed knowledge rows of one dataset. It replaces the base atomically and keeps the old one on failure. The base records the dataset ID and SHA-256, the embedding model name and digest, the chunking settings and the loaf version.
- [ ] **KNW-3** Retrieval offers `bm25` (Okapi BM25), `dense`, `hybrid` (reciprocal rank fusion) and optional reranking. The defaults come from `[knowledge]`, a base may override them, and every result states the settings it used.
- [ ] **KNW-4** Open WebUI shows each base read-only through an external knowledge connection that the startup sync writes (WUI-6), with a generated key (CFG-5). It is visible to administrators only until they grant access.
- [ ] **KNW-5** Nothing downloads at run time. Embedding and reranker models are pinned like chat models.

## 8. Insight

Optional observability of chats with OpenLIT; it never gates another workflow.

- [x] **INS-1** The telemetry collector receives Open WebUI's chat traces over OpenTelemetry and forwards them to OpenLIT, which stores them in ClickHouse; nothing else is collected.
- [x] **INS-2** Each insight section's `enabled = true` starts it with serving, `manual` with `loaf run insight`; `loaf stop insight` stops it while serving continues.
- [x] **INS-3** OpenLIT keeps its own accounts, served on loopback; `loaf setup insight-key` creates its passwords and keys once; raw traces stay with the OpenLIT administrator.
- [x] **INS-4** A missing or failed dashboard blocks no other workflow, release or verification.

## 9. Research

Optional fine-tuning: MS-SWIFT trains and evaluates research models as a command-line tool, researchers start it from Luntu, and loaf exports a chosen checkpoint as an Ollama chat model. Chat and research can run side by side.

### 9.1 General

Scope and footprint of the research stack.

- [x] **RES-1** Research training is optional: without `[luntu] enabled = true`, no MS-SWIFT worker image is built and no training job runs; Luntu itself always runs.
- [x] **RES-2** MS-SWIFT owns training and checkpoint evaluation (EvalScope during training); Luntu launches MS-SWIFT's command line with generated configurations, or, for a step with Lotse modules or another training backend, Lotse's launcher, which takes the same arguments and runs MS-SWIFT's own pipeline, TRL or the Lotse engine (LTS-9); loaf adds no training code of its own: Lotse is a separate, pinned project that loaf only installs and mounts; the CLI keeps only `loaf research measure` for the exported model, until MS-SWIFT's `swift eval` works offline without `opencompass` (then it is removed).
- [ ] **RES-3** Chat and research may run at the same time; the Luntu runner gives each assigned GPU to one training job at a time and never unloads chat models; heavy training is scheduled apart from chat use by the operators.
- [ ] **RES-4** The worker image `loaf/swift` has one variant per `[images] swift_mode`: `cuda` on `vllm_image`, `cuda-slim` (default) with pinned vLLM and CUDA PyTorch wheels on `swift_image`, both with MS-SWIFT, EvalScope and vLLM with its GGUF plugin, and `cpu` on `swift_image` without vLLM, for tests and hosts without a GPU; every variant carries one pinned llama.cpp converter and `llama-quantize`. vLLM has no switch of its own: the variant decides.

### 9.2 Luntu

Luntu, the Loaf Unified Training UI, is the research web UI of `[luntu]`. It stays behind a loopback sign-in gate, has no route out and runs no commands: a separate runner starts MS-SWIFT workers from fixed templates.

- [x] **RUI-1** Luntu always runs; `[luntu] enabled` is the training switch (`true` builds the MS-SWIFT worker, `false` runs only Luntu). `loaf stop research` stops Luntu and its sign-in gate; a serving stop or restart leaves a running UI and its jobs alone.
- [x] **RUI-2** Only `research-ui-gate` permanently reaches Luntu; the gate listens on the host's loopback (`[luntu] port`, default 3002), admits accounts created by `loaf research ui-account` (starting Luntu without any creates `admin`) and passes the account name to Luntu in a header signed with a secret that only the gate and Luntu hold; nobody self-registers; remote access is an SSH tunnel.
- [ ] **RUI-3** Luntu's accounts are in the settings database with an internal ID, name, scrypt hash and permissions (CTL-10), so renaming an account keeps its trainings, datasets and runs; loaf generates every password and shows it once to the account's creator, and the first password of `admin` is listed with the secrets (CTL-9); exports leave the accounts' hashes out with the secrets, except in the type `secrets` (CFG-5).
- [ ] **RUI-4** The gate sets an `HttpOnly`, `SameSite=Strict` session cookie for 12 h, forwards no cookies, answers no cross-origin requests, forbids framing, takes 4 sign-ins at a time (429 beyond), waits 1 s after a failure and logs every sign-in (a typed name that matches no account is shown only to the `admin` account and redacted for every other one); its sessions are saved owner-only so they survive a gate container restart until their 12 h expiry.
- [ ] **RUI-5** Luntu has no route out and no Docker socket, and reaches Docker only through the command guard (CTL-2) and the runner (RUI-10); it reads the research models and the folder of dataset sources `[luntu] sources_dir` read-only at `/sources` (default `data/datasets` below the project, `datasets` below the system data directory; loaf creates it; each subfolder is one source; blank turns it off and leaves uploads), and writes only the research datasets volume, `ui/` of the training volume and its own state volume. Processed datasets live only in the research datasets volume; loaf copies `research/datasets/` from its configuration into its `samples/` folder before each start, and a source chosen from `sources_dir` is imported there (JSONL files only, validated, concatenated, with its SHA-256) or prepared (RUI-15) before a job uses it. Models reach research through loaf's model commands (`[models.research.*]`). While the deployment is online (CTL-4), Luntu can also start a typed download job: the runner starts a disposable worker with a route out that fetches a Hugging Face model (safetensors weights only) or dataset, pinned to the resolved commit, into `hub/` of the research model volume or of the research datasets volume, and records repository, commit and file SHA-256s; while online, the runner also reads public Hugging Face metadata in a short-lived probe worker on that network for the Models page download picker (repository search and the GGUF quantizations and companion draft/projector files of one repository), which writes no files; while online, the command guard also starts a disposable worker with a route out for the Models page chat model download and default model restore, which fetches into the host-visible scratch folder and the guard then imports without a network; Luntu itself never gets a route out, and no worker other than these disposable download and metadata workers does.
- [x] **RUI-6** A second internal network without a route out (`research-llm`) connects the measurement worker of `loaf research measure` (EXP-7) and the export registration worker to the stock Ollama's API (the OpenAI-compatible API for measurement, the HTTP API for registration); Ollama is never wrapped or patched.
- [x] **RUI-7** Checkpoint evaluation runs offline inside MS-SWIFT training (`--eval_use_evalscope`) on custom datasets from `config/research/datasets/` (in `samples/` of the research datasets volume), in the workers Luntu starts; no benchmark download is attempted; NLTK's `punkt_tab` is pinned in the image, so EvalScope's default metrics (BLEU, Rouge) work offline.
- [ ] **RUI-8** A Luntu account starts, as far as its permissions allow (CTL-10), only typed jobs from a fixed list (train `pt`, train `sft`, `export`, download while the deployment is online, prepare while `prepare` is true, and generate); it runs no commands, and its projects, datasets and runs are private to it, except that the permission to see all research shows them read only and the permission to change all research lets an account act on them as their owner, recorded in Activity.
- [x] **RUI-9** Luntu lists every research model `/models/NAME` whose type MS-SWIFT's registry detects; an unreadable model is listed as such and blocks nothing.
- [ ] **RUI-10** The runner and the command guard (CTL-2) are the only services of Luntu that reach Docker. They and the terminal server each reach it only through a Docker socket proxy of their own, a service of the Luntu image without network that forwards only the Docker API calls its client needs, failing closed; only these proxies mount the Docker socket. The guard's proxy refuses privileged containers, host namespaces, resources of other deployments, host paths outside the deployment's folders, writable mounts of the project's code and image pulls without a digest; the guard itself mounts the project read-only and writes only the settings folder, the backup folder and the folders of the data folder that it needs and that hold no code, so only the host restores a source checkout; the terminal server's allows only chat containers and what belongs to them; the runner's refuses container bodies outside its worker template (privileged, host namespaces, capabilities, devices other than the GPU, bind mounts other than the `sources_dir` subfolder). The runner accepts typed jobs from Luntu with a bearer key on an internal network, validates them against the pinned MS-SWIFT schema and a denylist and their Lotse block against the Lotse manifest (LTS-4), and starts each worker from a fixed template: pinned local image, `--pull never`, read-only root, no capabilities, `no-new-privileges`, non-root, `--network none`, CPU, memory and process limits; it mounts only the research models and the job's datasets and input checkpoint read-only and the job's output folder below `ui/`; a training job with Lotse modules also mounts the installed Lotse release with the admin plugins read-only and the account's Lotse statistics cache below `ui/` writable (LTS-2); training workers never mount `sources_dir` or Luntu's state volume; the prepare worker mounts one subfolder of `sources_dir` read-only and the new dataset's folder below `accounts/` of the research datasets volume writable, with scratch space in memory; the export conversion worker runs without a network and mounts only the research models and the checkpoint read-only and its own export folder writable; the export registration worker joins `research-llm` and mounts its own pending export folder writable and the exports history read-only.
- [ ] **RUI-11** `[luntu] gpus` assigns GPUs to research (default `all`). Before each training job the runner sets process count, per-device batch size and gradient accumulation from the assigned GPUs' free memory, model size, method and `max_length`, keeping the recipe's global batch size; after out-of-memory it halves the per-device batch and doubles accumulation, at most three times; Luntu shows each value and its reason and accepts overrides.
- [x] **RUI-12** Luntu shows at most five settings per step by default; every argument of the pinned MS-SWIFT `pt`, `sft` and `rlhf` commands is reachable in one click through a form generated from their schema and as raw YAML; the schema is baked into the worker image so the advanced drawer opens in under one second; advanced overrides can be saved as presets per account and command and selected beside the Advanced button; every field of the pinned schema is classified as safe, managed by Luntu, path-checked, restricted or refused (`python-package/tests/fixtures/luntu_schema_fields.json`), the tests fail for a field of a new MS-SWIFT version until it is classified, refused fields (among them `external_plugins`, `custom_register_path`, `trust_remote_plugins`, `local_repo_path`, `model_kwargs`, `use_hf`, `use_ray` and every `hub_*` and `swanlab_*` field) are never accepted, and no value other than a number may start with `-`.
- [x] **RUI-13** Luntu follows the system theme by default and offers light and dark; its frontend uses only Luntu's JSON API, so it can be embedded in a desktop shell.
- [x] **RUI-14** A training step uses one or more datasets of the research datasets volume, all in a format that its command trains on (MS-SWIFT reads them as one corpus). Every run records a manifest: the digest of each dataset and of the model, resolved arguments, image digest, MS-SWIFT version, seed, account, times and exit status.
- [ ] **RUI-15** With `[luntu] prepare = true` Luntu offers Prepare for each subfolder of `sources_dir` that holds other files than MS-SWIFT JSONL (a folder of only JSONL files is imported instead). The typed `prepare` job names only the subfolder, never a path, and runs in the fixed worker template (RUI-10) without a network, on the GPUs of `[luntu] gpus` when the runner finds one and on the CPU otherwise, one job at a time with the training jobs. It routes every file by type (documents and images to Docling with OCR, legacy Office formats through LibreOffice; code and text as they are, behind a first line `// path: PATH`; valid `text` JSONL passed through; version-control, dependency and build folders, links, binaries, archives and media never used), drops every file that gitleaks reports for the folder or its Git history without writing a secret value anywhere, cleans the corpus with Data-Juicer (Unicode fixes, whitespace, e-mail and IP redaction, length, line-length and alphanumeric filters, exact and MinHash deduplication) and writes one pt dataset: `data.jsonl` with rows `text`, `path`, `sha256`, `type`, `source`, an `inventory.jsonl` (path, SHA-256, size, route `docling`, `text`, `jsonl`, `excluded`, `unsupported` or `failed`, reason) and a `report.json`. A failing file is listed and does not stop the batch; a failed or cancelled job leaves no dataset.
- [ ] **RUI-16** The prepare worker is the optional image `loaf/dataprep` (Docling and its models, LibreOffice, gitleaks and the glue scripts in one environment, Data-Juicer in a second one, CUDA variant, every package pinned with hashes, no download at run time), built by `loaf build` only while `[luntu] prepare = true` (default `false`, SYS-5), listed by `loaf status` and saved with the `images` type (group `swift`).
- [ ] **RUI-17** The Release step of a Luntu training lists the training step's checkpoints and starts a typed `export` job for the chosen checkpoint under a free model name that defaults to `<source model>-<training name>`. Luntu checks whether the name exists in Ollama and offers to replace only the model created by the last export of the same name, never a kept version (EXP-9) or another model, asking for another name. The export job converts the checkpoint in the networkless worker like `loaf research export` and registers the GGUF through Ollama's HTTP API over `research-llm` while chat serving keeps running (no stop or restart); the run list and the training's Release step show export jobs; Open WebUI shows the model to its administrator, who grants access (REL-1 stays).
- [ ] **RUI-18** Every finished, cancelled or failed step of a training is repeatable; its previous output stays visible until the next try runs, and once a stage reruns the following stages show no earlier output while generated resources remain. Deleting a training removes only the training record; its datasets, run folders, checkpoints, exports and models stay. Luntu calls these workspaces trainings in its screens. Training progress shows an ETA updated with the progress bar.
- [ ] **RUI-19** The workspace Models page exports either a training checkpoint (choosing the training and then its checkpoint) or a research model to Ollama through the same export job machinery and name check as a training run's export, and can rename or delete Ollama models through its API. A prepare job that fails on a file skips it, lists it in the report's skipped list and shows the share of failed files while preparing.
- [ ] **RUI-20** The Research section of the sidebar (CTL-11) has a Training section with the quick workflows (the former projects, where every stage can also be done individually) and a small New project entry below the last one, a Resources section with Datasets, Models (pointing to the same page as System → Models), Checkpoints and Jobs, and a Publish section with Evaluation and Export (the research models/checkpoints export page). Checkpoints groups each training run with its date, model, datasets and detailed checkpoint statistics and can repeat a training step; Evaluation owns the per-run checkpoint evaluation forms and result cards plus the top-level research/generated model evaluation form, while each training keeps its simple Evaluate stage. A training name can be renamed in its page title and from the sidebar menu, which can also delete it; the sidebar can be resized with the mouse. With more than eight trainings the sidebar lists the active, last opened and newest ones, finds the others by name and links to a page of all trainings. The account panel closes when clicking outside it.
- [ ] **RUI-21** A checkpoint or a research/generated model and a selectable base research model can be evaluated again from Luntu on one or more PT (`text`) or SFT (`messages`, `query-response` or `text` with `label`) JSONL datasets or user-provided question/answer prompts through a disposable evaluation worker on `research-llm`; SFT rows are normalized to question/answer and scored with EvalScope, PT rows are scored by mean token loss and perplexity, each dataset is also scored on its own, and the comparison shows each model's scores and their difference and removes its temporary Ollama models afterwards. The Models page shows skeleton placeholders while the Ollama model list loads, the footer shows GPU utilization and host CPU usage, and unknown pages and gate failures show a funny HTML error page in the Luntu style.
- [ ] **RUI-22** From a PT (`text`) dataset Luntu can generate a messages (SFT) dataset with a teacher model in a typed `generate` job, offered on the Datasets page and in the Data stage of a training; teachers are an Ollama chat model over `research-llm` or a research model through offline `swift infer` in the GPU worker; the worker writes user/assistant `messages` rows and skips unusable rows; a failed or cancelled job leaves no dataset.
- [x] **RUI-23** A training step that is dragged by its grip lifts and follows the pointer while the other steps glide out of its way, as icons do on a phone's home screen; released it settles into the free place, Escape puts it back, and the arrow keys on the grip move it without a pointer.
- [x] **RUI-24** The sidebar slides out and the page widens when its button or a window of at most 800 px hides it, and slides back when the window widens or the menu button calls it; on a narrow window it opens over the page. The choice is kept per browser, and nothing is animated when the system asks for reduced motion.
- [x] **RUI-25** Every page shows its actions above its lists, except where a workflow needs the list first. Long lists have a search and pages.
- [x] **RUI-26** A Help tool explains the next clicked element without using it. Main parts have an info symbol, and a searchable guide holds all explanations.
- [x] **RUI-27** Luntu's Presets page generates, from plain answers (training type, model or size, optional dataset, free GPU memory, aim quick/balanced/thorough) and fixed documented rules, a preset per command (pt, sft, rlhf) with a reason per value, a memory estimate and fit verdict, and warnings; an expert mode edits every argument with the schema form, its groups folded at first, with live validation, and edits saved presets in place and built-in ones as a copy; only arguments of the pinned schema are written; presets are saved per account (one row per command) and exported and imported as `NAME.loaf-preset.json` on the page and in the Advanced drawer, where an import refuses unknown or invalid arguments, built-in names, other keys than a valid Lotse block (LTS-5) and more than 100 kB per command, and saves nothing when refused.
- [x] **RUI-28** Luntu's model and dataset download fields accept `owner/name` or a Hugging Face page link (with `/tree/REV` setting the revision) and suggest public repositories while typing with their known size (parameters and file size for models, row class and file size for datasets); a downloaded dataset is deleted as a whole by an account with `m.edit` through the command guard's typed command `dataset.delete`, which Activity lists, unless an unfinished job uses it.
- [x] **RUI-29** Luntu's lists, cards and values that wait on the network show skeleton placeholders of their shape, after a short delay, with an accessible loading state and without motion when reduced motion is requested.
- [ ] **RUI-30** Prepare labels every document *train*, *knowledge base* or *both* with a reason and the decider; a document that neither its account's choice nor a rule labels is *both*, and knowledge rows get the same replacement of e-mail and IP addresses as training rows. No step and no build uses the dataset before its account confirms, and the ledger keeps every change.
- [ ] **RUI-31** The optional model label, off by default and chosen per prepare, uses the account's chat model through Ollama. It treats document text as data and never overrides the account's choice or rules R1 and R5 of the [router](../proposals/knowledge-base.md#3-which-data-goes-where-and-can-a-model-decide).
- [ ] **RUI-32** The knowledge check adds BM25, dense and hybrid references and the checkpoint with each. It uses the same code and the same base, pinned by SHA-256, that chat uses, and reports recall@k and MRR.

### 9.3 Export

The one research command of loaf: turning a Luntu checkpoint into a chat model, reproducibly.

- [x] **EXP-1** `loaf research export CHECKPOINT --as NAME` accepts an MS-SWIFT LoRA or full-parameter checkpoint folder given relative to `ui/`, and refuses absolute paths, `..` and anything resolving outside `ui/`; without CHECKPOINT it takes the newest one that can be exported and names it.
- [x] **EXP-2** The checkpoint's base model must resolve to a research model of the store; the GGUF is built from that model's own safetensors merged with the adapter, never from an independently downloaded GGUF.
- [x] **EXP-3** The export runs in a disposable container without network, reads research models and `ui/` read-only, and writes only its own export folder; a failed export leaves no merged model behind.
- [x] **EXP-4** The export manifest records checkpoint path and `args.json`, base model and its `loaf-model.json` digest, checkpoint file SHA-256s, quantization, tool versions and the GGUF SHA-256, which identifies the chat model.
- [ ] **EXP-5** The GGUF is registered under `NAME` through Ollama's HTTP API (`/api/blobs/sha256:…`, `/api/create`) over the internal `research-llm` network while chat serving keeps running, with no stop or restart; `loaf research export` and Luntu's export job use the same path; an export replaces only the model that the last export of the same name created, after the new GGUF is converted; it never replaces a kept version or any other model.
- [x] **EXP-6** `loaf research list` shows each research model with what Luntu's model field takes (`/models/NAME`, or `/models/hub/...` for a download); each checkpoint below `ui/` with the path that `research export` takes, whether export accepts it as LoRA or full-parameter, base model, step, last train loss, last evaluation scores as MS-SWIFT logged them and the exports made from it, marked when its `trainer_state.json` changed after the export; and each export with checkpoint, chat model, GGUF SHA-256 and whether Ollama still serves that GGUF.
- [x] **EXP-7** `loaf research measure EXPORT --dataset FILE` runs the pinned EvalScope from the worker image against the running Ollama (`http://ollama-offline:11434/v1`, network `research-llm` only), with the same dataset format and metrics as the checkpoint evaluation (EvalScope defaults: BLEU and Rouge for text, accuracy for multiple choice) and, for questions and answers, the shares of exact answers and of admitted gaps (records with `"abstain": true`), after checking that Ollama serves the export's exact GGUF.
- [x] **EXP-8** A measurement runs in a disposable, read-only container that reads the dataset read-only and writes only `measure-<time>/` with `measurement.json` (dataset SHA-256, chat model, GGUF SHA-256, EvalScope version, scores) into its export folder; a second container without network counts the questions that the training data of the checkpoint's step also holds; `loaf research list` shows the latest scores.
- [x] **EXP-9** `loaf research keep NAME VERSION` saves the current exported model `NAME:latest` as `NAME:VERSION`, with its export folder and without copying the GGUF; later exports and Open WebUI's access grants of `NAME:latest` are unaffected.

### 9.4 Release

An exported model reaches users only after it was measured in the runtime that serves it and an administrator granted access.

- [ ] **REL-1** Operator procedure, not enforced by code: the researcher releases an exported model to users only after measuring it through Ollama with the checkpoint's evaluation, and the Open WebUI administrator then grants access (WUI-3).
- [x] **REL-2** The previous chat model stays in Ollama, so rollback is withdrawing access to the new one; nothing is deleted by a release.
- [x] **REL-3** Chats become training data only with recorded consent; loaf ships no path from chats to datasets.

### 9.5 Lotse

Lotse (Loaf Optional Training Steering Extensions) is a separate project of training modules for MS-SWIFT: each takes
over one step of the training loop or measures it. loaf installs one pinned release, and Luntu offers its modules
with the training type.

- [ ] **LTS-1** `[luntu] lotse` (default `false`; needs `[luntu] enabled`) switches Lotse. On, a training step may choose Lotse modules, and its worker runs `python -m lotse train COMMAND` with the MS-SWIFT arguments unchanged; a step without modules on MS-SWIFT runs MS-SWIFT as before. Off, no job runs Lotse, a job with modules or another backend is refused with that reason, and a step without modules shows nothing of Lotse.
- [ ] **LTS-2** loaf carries one Lotse release, pinned by version and SHA-256, in its own release files and, while research is enabled, copies it without network into the `lotse/` subpath of the training volume before each start; training workers of the existing `loaf/swift` image mount it read-only, and a job's modules share a statistics cache per account below `ui/`. No image is built or patched for Lotse: its modules and its engine run in `loaf/swift`, which carries liger-kernel among its own pins, and TRL needs an image of its own (LTS-9); switching it recreates only the Luntu services that read the switch; a `models-training` export carries the copy. A job with modules is refused when the worker's MS-SWIFT version is not the one that the release names for the job's backend.
- [ ] **LTS-3** Administrators add their own modules as plugins: each `<id>.py` with a literal `MANIFEST` in the host folder `[luntu] lotse_plugins` (blank by default: none; a relative path resolves like `sources_dir`). loaf copies these files with the release (LTS-2) into Lotse's `LOTSE_PLUGINS` folder and removes the copies of files that left the host folder. Lotse lists a plugin without running it and marks it `"source": "plugin"` with its file name; a broken plugin is left out, and the Configuration page names it with the reason. A plugin runs only in a training worker whose job chose it, with that job's rights.
- [ ] **LTS-4** A training job carries its modules, their non-default settings and its reference text (a dataset id) as a `lotse` block beside its arguments. The runner checks the block against the manifest for the job's command and method (one module per slot, parameter ranges; unknown and `planned` modules refused) and names every problem; repeat and resume carry it unchanged; the run manifest (RUI-14) records it with the Lotse version and SHA-256, the reference text's name and SHA-256, and the SHA-256 of every plugin file that the job uses.
- [ ] **LTS-5** A preset holds, per command, an optional `lotse` block: without one it leaves a step's modules as they are, an empty one takes them out, and a built-in preset adds its modules like its arguments and carries only modules that the manifest marks `ready`. Presets with a block stay editable while Lotse is off, and Luntu marks the block as off on this server. A preset file carries the block without the reference text, and its import checks the block against the manifest.
- [ ] **LTS-6** The reference text, the general text on which modules measure and limit forgetting, is one research dataset that the dataset picker offers the account, chosen per step or per preset; the step's own training and validation datasets cannot be it. Luntu suggests only the reference text of the nearest earlier step of the same training; loaf and Lotse neither build in nor download one.
- [ ] **LTS-7** Luntu takes the slots, modules, parameters with their ranges and help, and each module's `pros` and `cons` only from the manifest that the installed Lotse prints with its plugins, also while Lotse is off, and hard-codes no module. It lists the modules marked `ready`; those marked `experimental` after the switch "Show experimental modules", kept per browser, and while chosen; `planned` ones never. A listed module that does not fit the step's command or method is shown disabled with the reason. Every listed module shows its pros and cons, and a plugin is marked as an admin plugin.
- [ ] **LTS-8** A training step shows a Lotse line below its settings with its modules and reference text; the line opens a panel shaped like the training loop, with a column per phase and in it a group per slot that names MS-SWIFT's classical step first. The training type is chosen first and is never restricted by the modules; changing it takes out the modules that no longer fit and names each with the reason. Lotse is edited only there and in the preset editor, not in the Advanced drawer. A run with modules shows them, its reference text and the Lotse version in its card and detail; its charts add every `lotse_*` metric of the training log; the comparison of two steps lists their modules among the settings that differ; and a checkpoint that a module changed after training is marked, with its earlier evaluation values marked as measured before the change.
- [ ] **LTS-9** MS-SWIFT is the default training backend and always on. `[luntu] lotse_trl`, `[luntu] lotse_engine` and `[luntu] lotse_vllm` (each default `false`; they need `[luntu] lotse`) switch on TRL, the Lotse engine, and vLLM as text generator for modules. TRL runs in an image of its own, which this release does not build; until it does, Luntu shows TRL as not built and a step on TRL does not start. The engine runs in `loaf/swift` from the build in the host folder `[luntu] lotse_engine_dir` (default `data/lotse-engine`), which loaf copies, checked against its `engine.json`, with the Lotse release (LTS-2). Luntu shows each backend as ready or with the one reason why it is not (not part of the installed Lotse, off, no GPU, not installed, another version); a backend that is not ready never stops loaf or the other backends.
- [ ] **LTS-10** Every training step chooses its backend; steps of one training may use different ones and continue each other's adapters. The backend runs the training loop; what modules do before and after it is the same on every backend, and a phase is offered a choice only where the manifest lists more than one. Luntu and the runner check the backend's state, command, method, model type, arguments, start checkpoint and modules against the manifest before the start and name every problem; a job never runs on another backend than the chosen one. The run manifest (RUI-14) records the backend, its version and its image; repeat and resume keep it.
- [ ] **LTS-11** The Lotse panel offers the backends above the training loop, marks at each phase where it runs, and shows backends that are not ready and modules that the backend lacks disabled with the reason. Changing the backend or the training type names every module and backend that it takes out. The step card, run, comparison and presets name the backend when it is not MS-SWIFT or when it differs.

## 10. Export and import

An export moves a whole deployment, or parts of it, to a disconnected host as one verifiable archive with its own launcher.

### 10.1 Archive

What an export contains and how its integrity is recorded.

- [ ] **BAK-1** `loaf export` publishes one `YYYYMMDD-HHMM_local-ai-ferry/` folder per successful run, with a gzip tar and the standalone launcher that can import it.
- [x] **BAK-2** The first archive member `loaf.json` records format, namespace, launcher size and SHA-256, and every member's path, size and SHA-256, so readers learn the types before any payload.
- [ ] **BAK-3** `loaf export` and `export --verify` print the archive and launcher SHA-256 for comparison over another channel; `--sha256` refuses an archive with another hash before any change.
- [x] **BAK-4** Types: `source`, `config`, `installers`, `images`, `models`, `models-research`, `datasets-hub`, `datasets-own`, `datasets-sources`, `chats`, `terminals`, `tools`, `models-training`, `accounts`, `projects`, `secrets`, `telemetry`; aliases `project` (`config`, `installers`) and `volumes` (`models`, `models-research`, `datasets-hub`, `datasets-own`, `chats`, `terminals`, `tools`, `models-training`, `accounts`, `projects`), and by purpose `transfer` (`source`, `installers`, `images`, `models`, `models-research`, `datasets-hub`), `local` (`config`, `datasets-own`, `chats`, `terminals`, `tools`, `models-training`, `accounts`, `projects`, `telemetry`) and `backup` (both); an alias leaves out what the deployment lacks; `terminals` adds `chats`, `projects` and `secrets` add `accounts`. Only their names select `datasets-sources` and `secrets`; `secrets` encrypts the export, and in Luntu needs the permission to manage users. BAK-8 adds the type `knowledge`.
- [ ] **BAK-5** An export without types takes the purposes or types listed in `[transfer] default_export` and the images of `default_images_included` that the deployment has (`source` only from a checkout, service parts only when the service is enabled); a selection that starts with `PART` or `+PART` starts from nothing and one that starts with `-PART` starts from these defaults; `--no-terminal-server`, `--no-mcpo`, `--no-web-search` leave theirs out and import disables them. The shipped default is `backup`.
- [ ] **BAK-6** Export stops all project services before capturing `chats` or `terminals`, and only the downloader for `models`, so chat continues during a model export.
- [ ] **BAK-7** Export and import read the archive definition (`loaf.json`) first and print every part from version to version (export: against the newest export of the namespace in `backup_dir`; images with ID, size and layers, volumes with size and files), then ask before they change anything; without a terminal they refuse unless `--yes`; `--dry-run` stops after the table. Checks that can refuse run before the question.
- [ ] **BAK-8** (BAK-4 change) Archive type `knowledge` (volume `knowledge`) is part of the aliases `volumes`, `local` and `backup`, not of `transfer`.

### 10.2 Import

Import checks everything before it changes anything, and never overwrites data in use.

- [ ] **RST-1** Import reads `loaf.json` first and refuses formats outside `[transfer] archive_version_min` to the release's format, and named types missing from the archive.
- [x] **RST-2** Every member is checked against `loaf.json` before any change; links stay inside their type, and volume paths, image tags and model manifests are validated while reading each member once.
- [x] **RST-3** Import adds to the volumes of `models`, `models-research` and `datasets-hub` what they lack, each model or dataset as a whole, and changes nothing that is there; for the research volumes and Luntu's accounts it stops the services that run and starts them again. Other target volumes that hold data, volumes in use or with another deployment's labels, and a different existing terminal key, are refused; types apply in the fixed table order.
- [ ] **RST-4** Import and `export --verify` read an archive once from a file, standard input or a pipe, so an export can come from `ssh`; `--verify` needs no Docker and no temporary copy.
- [x] **RST-5** Only `source`, `installers`, `models`, `models-research`, `datasets-hub`, `datasets-own`, `datasets-sources` and `models-training` import into another namespace; the rest belong to their deployment.
- [ ] **RST-6** Import never starts services; `loaf run offline` then replays the saved Modelfiles; a prepared compatible host imports and starts offline without network. An archive may lack any image; import warns only when the archive and the host both lack a mandatory one.
- [x] **RST-7** All Docker work of export and import uses disposable, network-disabled containers from local images; neither direction copies the model store first.

## 11. Releases and integrity

How loaf itself is built, signed, licensed and upgraded.

- [x] **PKG-1** `loaf package` builds the standalone executable and the Debian package from a source checkout on Linux amd64 into `data/dist/`; a combined build also publishes a wheel.
- [x] **PKG-2** Builds sign manifests of the standalone runtime and the Debian program files with Ed25519 (`LOAF_SIGNING_KEY_FILE` or a temporary key); the files carry manifest, signature and public key.
- [x] **PKG-3** Launchers verify their signed files offline with OpenSSL 3 on each run: `[package] code_signature = integrity` against the carried key, `authentication` also against `code_signature_key_sha256`.
- [x] **PKG-4** Every build carries a `LICENSE.txt` with the project license, a commercial-use and redistribution guide, source locations and a notice index; `--full-licenses` adds the notice texts.
- [x] **PKG-5** Each channel has a documented upgrade path (checkout, standalone, Debian package); before v1.0.0 data layouts may change without migration (GEN-4).

## 12. Verification

How conformance with these requirements is tested and recorded.

- [x] **VER-1** Tests run with `unittest` through `loaf test` (`-v` per suite, `-vv` per test); Docker tests never use the default namespace and remove every container, volume, network and image they create.
- [x] **VER-2** Results are recorded with timestamp, timezone, scope, outcome and skips in the verification and test records, newest first; implementation, expectation and observation stay apart.
- [x] **VER-3** A test is *baseline* when it needs only the Docker-free host and takes at most 0.5 s on the reference host; every other test belongs to one optional part. `loaf test` runs the baseline; the classification is fixed in the code.
