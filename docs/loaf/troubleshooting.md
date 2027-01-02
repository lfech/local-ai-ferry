# Troubleshooting

[Project overview](../../README.md)

Run commands from the project directory unless a step says otherwise. The
Docker examples use the container names of the default namespace `loaf`;
`loaf docker ps` lists those of yours.

[Inspect the containers](launcher.md#inspect-the-containers) ·
[Open WebUI troubleshooting](open-webui.md#troubleshooting)

## GPU access

On a preparation host without NVIDIA GPU access, run `loaf status --cpu` and
start with `loaf run offline --cpu` or `loaf run online --cpu`.

`Docker has no NVIDIA runtime` or `could not select device driver "nvidia"` means that the toolkit is installed but not
registered in Docker. Register it on the host; restarting Docker stops the running containers for a moment:

```bash
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

In WSL2, use a Windows NVIDIA driver with WSL2 support. For both native Debian
and Debian in WSL2, configure the NVIDIA Container Toolkit on the Docker Engine
host.

The `cuda12` mode needs NVIDIA driver 550 or newer and the `cuda13` mode
driver 580 or newer. `nvidia-smi` on the host shows
the driver version. Select the build with `[images] ollama_mode` and run
`loaf build` while connected.
[Ollama build recipes](configuration.md#select-an-ollama-build-recipe)

```bash
docker exec loaf-ollama-offline-1 nvidia-smi
docker exec loaf-ollama-offline-1 ollama ps
```

`100% GPU` indicates full placement while the model is loaded. An empty list can
mean it is idle/unloaded. CPU offload can occur when weights, KV cache, buffers
and other GPU applications exceed VRAM. Reduce context or use a smaller model;
see [the hardware estimates](models.md).

A chat that fails with `device kernel image is invalid` found a damaged [GPU kernel
cache](configuration.md#gpu-kernel-cache). Stop Ollama with `loaf stop`, clear the cache with
`loaf docker prune --cache` and start again; the first answer of each model then takes longer.

[CPU serving](launcher.md#serve-on-cpu) · [Debian setup](debian.md) ·
[Ollama build selection](configuration.md#select-an-ollama-build-recipe)

## Imports and startup

```bash
docker logs --tail 100 loaf-ollama-offline-1
```

Check for the imported filename and `Ollama is ready for inference.`.
Each Modelfile's `FROM` paths must exist under the same `/ollama` mount.
Transfer weights/projectors and manifests along with exported text definitions.

A failed import prevents readiness and WebUI startup. Fix the source export or
missing blobs, then retry `loaf run offline`. Startup timeout values must
be positive integers. [Configuration](configuration.md#applying-changes)
explains the separate API-startup and Compose-health timeouts.

If saved Modelfiles changed while Ollama was running, run `loaf restart`.
Restarting interrupts active inference and applies saved definitions. To keep
the containers and their logs for inspection, run
`loaf stop --no-remove-containers` and then `loaf run PROFILE` instead.

If `loaf status` reports that no local model data was found, check the project
and namespace in the report against the ones you used to download or import
the models. The probe checks both Ollama manifest layouts and also recognizes
saved Modelfiles with model blobs. For a fresh store, use `loaf download` on a
connected host, `loaf model import PATH --as NAME` for a local file, or import the models of an export
with `loaf import models --archive DIR`.

[Separate namespaces](launcher.md#run-a-separate-namespace) ·
[Model transfer](transfer.md#transfer-models-between-existing-deployments)

## Downloads and selection files

Use `hf.co/owner/repository[:tag]`, without `https://`, quotes or inline comments.
A full-line `#` comment is allowed. If a short quantization tag is ambiguous,
select the exact merged GGUF filename as in the [Coder examples](models.md).
The launcher validates the entire list before stopping anything.

If `export` reports a missing model, use `loaf download` with the same
`--models-file`, then retry the export. Existing exports and registrations persist
after removing an entry from the selection.

[Model selection](launcher.md#select-models)

## Terminal connection

Run `loaf status` with the terminal server enabled. Check its image under
**Local images and GPU** (or **Local images** with `--cpu`), and its
runtime health in the container list. In Open WebUI, verify the direct connection to
`http://terminal-server:8000` and check the user's access grant. Open WebUI
starts with this connection only if it had none stored; a WebUI that first
ran without the terminal server needs it added in its admin settings.

If the terminal server becomes unhealthy after a launcher upgrade, check
`docker logs loaf-terminal-server-1` for the default deployment. A message
such as `Start the terminal server with loaf to use network = local` can
come from an older image that expects host-staged scripts. Rebuild with
`loaf build` while connected or load a current terminal image from an export.
[Terminal upgrade](upgrade.md#upgrade-an-existing-terminal-deployment)

If the
terminal works in the Files tab but the model answers with instructions,
check the model's Terminal capability, function calling mode and selected
terminal, then follow the steps for small models. If one command shows as two
**Ran command** entries, the first still running, the command ran longer
than `[open_terminal] command_wait_seconds`; raise it up to 240. The entry
shows a command's output only when it ends; follow it live in the
**Sessions** strip below the Files tab's file browser.

If the Files tab shows dotfiles such as `.bashrc` but you are looking for a
generated file, ask the model for its absolute path and open its directory
with the Files breadcrumb. The **home** breadcrumb in a chat with the bundled
terminal lets you switch between `/home/user` and `/home/chat`.
To set the working directory for the model, use the **Working Directory**
folder button next to the terminal selector below the chat input.

If that menu shows "Failed to load recent folders" or a selection reports
"Failed to save recent folders", the account's container could not start.
Open WebUI hides the terminal server's reason. Usually every container of the
account still runs work, up to `[open_terminal] max_workspaces_per_account`:
a container without a request, attached terminal stream or running process
gives up its slot as soon as the account needs one. End a command that still
runs, or raise the limit. `docker logs loaf-terminal-server-1` names other causes.
[Workspace policy](terminal-server.md#workspace-policy)

[Enable and connect](terminal-server.md#enable-and-connect) ·
[Model settings](terminal-server.md#use-the-terminal-from-a-model) ·
[Help small models call the tools](terminal-server.md#help-small-models-call-the-tools)

## Packages in the terminal

Commands run as the account's user, so install packages with `sudo apt-get
install`; with `[open_terminal] root = true`, commands run as root.
If `apt-get update` finds no package sources, check which sources the current
terminal network mode enables. In `host` mode, check the mirror's listener
address and port on the Docker host. [Terminal network modes](terminal-server.md#network-access) ·
[Docker host mirror](terminal-server.md#docker-host-mirror) ·
[Apply APT settings to chat containers](terminal-server.md#edit-an-apt-source-on-the-offline-host)

A new chat container has no package lists, so `Unable to locate package`
right after the chat starts means that `apt update` has not run yet.

When APT reports that a repository `is not signed`, mark a local
unsigned repository as trusted in the source file, for example
`deb [trusted=yes] file:/run/loaf-apt/repository ./`, or reference its key
with `signed-by=`. After an update, `Unable to locate package` means that the configured
source does not provide that name for the image's Debian release and
architecture.

[Install packages in a chat](terminal-server.md#install-packages-in-a-chat)

## Build requests additional privileges

Buildx 0.37.2 and newer check each local file a Compose build reads.
Compose before 5.7.0 grants only the build contexts. Buildx also allows files
under its working directory, which is the project directory when `loaf` runs
Compose. The packaged images keep their Dockerfiles and default inputs inside
their contexts.

With `loaf build --with-apt-repos`, the configured `apt_repository_dir` is
also a build context. If Buildx requests read access to that directory,
check the path in `[open_terminal]`.

[Package mirror](terminal-server.md#package-mirror-for-image-builds) ·
[Compose build inputs](https://github.com/docker/compose/commit/43a5d5a253)

## Models or accounts missing after an upgrade

After an upgrade from a release up to 0.4.0, the deployment starts with empty
volumes while the old data stays in place. `loaf docker ps` shows the new
resources and `docker volume ls` the old ones.

[Upgrade from the local-inference names](upgrade.md#upgrade-from-the-local-inference-names)

## Volume already exists but was not created by Docker Compose

Compose prints `volume "NAME" already exists but was not created by Docker
Compose` when a volume lacks Compose's project label. It still uses the
volume and its data. Export and import create missing `loaf-models` and
`loaf-chats` volumes with Compose's labels, so the warning appears
only for volumes created by other means, such as an older loaf release or a
manual `docker run`. Docker cannot add labels to an existing volume. To
silence the warning for good, export the volume, remove it and import it.

```bash
loaf export chats
loaf docker rm containers
loaf docker rm loaf-chats
loaf import chats
```

## Interrupted import

A power failure or a kill during `loaf import --replace` can leave the replaced data moved aside. While the import runs,
loaf keeps a note `.loaf-import-NAMESPACE.json` in the [data folder](configuration.md#data-folder). The next `loaf import`,
`run`, `restart` or `export`, and the next start of Luntu, find the note and put the earlier data back, or remove the
leftovers when the import had finished. It prints which of the two happened. Run one of those commands again.

If the recovery names a volume that a container still uses, or that Docker cannot reach, it changes nothing and says
why: the data is safe in a hidden folder of the volume. Run `loaf stop`, remove the obstacle and run the command again.
Without the note, an import never replaces a volume that holds such a hidden folder. It names the folder and the
commands to open the volume, so that you decide between the old and the present data. Models, files (`source`, `config`,
`installers`) and image tags that the import replaced do not come back. [`loaf import`](cli-help.md#import)

## Launcher busy or interrupted

Wait for the other launcher in this checkout to finish. The lock file `data/.run.lock` can
remain normally after exit; the operating system releases the lock itself.
Avoid manual commands that start multiple Ollama services on the shared volume.
After interruption, completed downloads/exports remain and you can resume the
same mode. See [failure behavior](launcher.md#failure-and-concurrency-behavior).

## Docker refuses the account

| Message | What to do |
| --- | --- |
| `This session may not use Docker yet` | The account was added to the group `docker` after this session started. Run `newgrp docker` in the terminal, or log out and in. An editor's terminal keeps the old groups until the editor's server restarts; on WSL, `wsl --shutdown` in Windows does it and stops everything in WSL. |
| `is not in the group docker` | `sudo usermod -aG docker ACCOUNT`, then start a new session. Members control the whole host. |
| `Docker is not running` | `sudo systemctl start docker`, or check `DOCKER_HOST` and `docker context ls`. |

`id -nG` shows the groups of the current session. [Docker access](debian.md#docker-access)

## Lost Luntu administrator password

On the host, run `loaf research ui-account admin`. It prints a new password once and unblocks the account. If the
secrets were encrypted with the old password, they return from the services' own copies and none is lost. Sign in
with the new password and encrypt them again. [Encrypt the secrets](configuration.md#encrypt-the-secrets)

## Image missing or older than loaf

| Message | What to do |
| --- | --- |
| `The image loaf/luntu:… is missing` | `loaf build luntu`, or load the images with `loaf import images`. Until then only the commands that repair or inspect work, with the shipped defaults. [Settings](cli-help.md#config) |
| `The image loaf/luntu:… is older than this loaf` | `loaf build luntu`, then `loaf run` |
| `The image loaf/insight-openlit:… is older than this loaf` | `loaf build openlit`, then `loaf run` |
| `loaf is offline: no image can be built` | Go online in Luntu's Overview or with `loaf run online`, build, and go back offline if you like. On a host without internet, load the images with `loaf import images` |
| `Luntu still runs in the containers of an earlier release` | `loaf run luntu` |

A missing or older image of Luntu, OpenLIT or the research worker is also reported as a warning by `loaf status` and `loaf run`;
the QLoRA recipes need the rebuilt worker image (`loaf build`).

An "older than this loaf" refusal changes nothing. Offline, load images of the current release from an export
instead of building them.

## Settings under old names

Settings that loaf 0.12 stored under earlier section names are not read. After the services have started, `loaf run` and
`loaf restart` name each such setting once, with the value under the old name and the value in force. Set the one you want
in Luntu's Configuration page. `loaf config list` shows the old names at any time. A leftover `config.ini` or
`config.local.ini`, `config/secrets/` or `models.local.ini` has no effect. [Upgrade](upgrade.md#upgrade-from-loaf-012-or-013)

## Command or project not found

Run `loaf` from the checkout or from the deployment directory that
`loaf setup` prepared, which holds `config/models.ini`. Use
`--project-dir PATH` to select either location.
For a source checkout, activate `data/.venv` with `source data/.venv/bin/activate` or
call `data/.venv/bin/loaf` directly.
If the project moved, run the [installer](debian.md#install-the-loaf-command)
again.
