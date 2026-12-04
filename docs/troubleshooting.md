# Troubleshooting

[Project overview](../README.md)

Run commands from the project directory unless a step says otherwise. The
Docker examples use the container names of the default namespace `loaf`;
`loaf docker ps` lists those of yours.

[Inspect the containers](launcher.md#inspect-the-containers) ·
[Open WebUI troubleshooting](open-webui.md#troubleshooting)

## GPU access

On a preparation host without NVIDIA GPU access, run `loaf status --cpu` and
start with `loaf run offline --cpu` or `loaf run online --cpu`.

In WSL2, use a Windows NVIDIA driver with WSL2 support. For both native Debian
and Debian in WSL2, configure the NVIDIA Container Toolkit on the Docker Engine
host.

The `loaf-ollama-cuda12` build needs NVIDIA driver 550 or newer and the
`loaf-ollama-cuda13` build driver 580 or newer. `nvidia-smi` on the host shows
the driver version. Select the build with `[images] ollama_image` and run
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

[CPU serving](launcher.md#serve-on-cpu) · [Debian setup](debian.md) ·
[Ollama build selection](configuration.md#select-an-ollama-build-recipe)

## Imports and startup

```bash
docker logs --tail 100 loaf-ollama-offline-1
```

Check for the imported filename and `Ollama is ready for inference.`.
Each Modelfile's `FROM` paths must exist under the same `/ollama/models` mount.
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
and namespace in the report against the ones you used to download or restore
the models. The probe checks both Ollama manifest layouts and also recognizes
saved Modelfiles with model blobs. For a fresh store, use `loaf download` on a
connected host or restore the models of a backup with `loaf restore models`.

[Separate namespaces](launcher.md#run-a-separate-namespace) ·
[Model transfer](transfer.md#transfer-models-between-existing-deployments)

## Downloads and selection files

Use `hf.co/owner/repository[:tag]`, without `https://`, quotes or inline comments.
A full-line `#` comment is allowed. If a short quantization tag is ambiguous,
select the exact merged GGUF filename as in the [Coder examples](models.md).
The launcher validates the entire list before stopping anything.

If `backup --export` reports a missing model, use `loaf download` with the same
`--models-file`, then retry the backup. Existing exports and registrations persist
after removing an entry from the selection.

[Model selection](launcher.md#select-models)

## Terminal connection

Run `loaf status` with the terminal server enabled. Check its image under
**Local images and GPU** (or **Local images** with `--cpu`), its bearer key under **Configuration**, and its
runtime health in the container list. In Open WebUI, verify the direct connection to
`http://terminal-server:8000` and check the user's access grant. Open WebUI
starts with this connection only if it had none stored; a WebUI that first
ran without the terminal server needs it added in its admin settings.

If the terminal server becomes unhealthy after a launcher upgrade, check
`docker logs loaf-terminal-server-1` for the default deployment. A message
such as `Start the terminal server with loaf to use network = local` can
come from an older image that expects host-staged scripts. Rebuild with
`loaf build` while connected or load a current terminal image from a backup.
[Terminal upgrade](upgrade.md#upgrade-an-existing-terminal-deployment)

If the
terminal works in the Files tab but the model answers with instructions,
check the model's Terminal capability, function calling mode and selected
terminal, then follow the steps for small models. If one command shows as two
**Ran command** entries, the first still running, the command ran longer
than `[terminal_server] command_wait_seconds`; raise it up to 240. The entry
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
account still runs work, up to `[terminal_server] max_workspaces_per_account`:
a container without a request, attached terminal stream or running process
gives up its slot as soon as the account needs one. End a command that still
runs, or raise the limit. `docker logs loaf-terminal-server-1` names other causes.
[Workspace policy](terminal-server.md#workspace-policy)

[Enable and connect](terminal-server.md#enable-and-connect) ·
[Terminal setup](terminal-server.md#enable-and-connect) ·
[Model settings](terminal-server.md#use-the-terminal-from-a-model) ·
[Help small models call the tools](terminal-server.md#help-small-models-call-the-tools) ·
[Terminal workspace folders](terminal-server.md#use-the-terminal-from-a-model)

## Packages in the terminal

Commands run as the account's user, so install packages with `sudo apt-get
install`; with `[terminal_server] root = true`, commands run as root.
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
check the path in `[terminal_server]`.

[Package mirror](terminal-server.md#package-mirror-for-image-builds) ·
[Compose build inputs](https://github.com/docker/compose/commit/43a5d5a253)

## Models or accounts missing after an upgrade

Releases up to 0.4.0 named the default deployment `local-inference`, with
the volumes `ollama` and `open-webui`. The new names start with `loaf`, so
the upgraded deployment starts with empty volumes while the old data stays
in place. `loaf docker ps` shows the new resources and `docker volume ls`
the old ones. Move the data with backup and restore.

[Upgrade from the local-inference names](upgrade.md#upgrade-from-the-local-inference-names)

## Volume already exists but was not created by Docker Compose

Compose prints `volume "NAME" already exists but was not created by Docker
Compose` when a volume lacks Compose's project label. It still uses the
volume and its data. Backup and restore create missing `loaf-ollama` and
`loaf-open-webui` volumes with Compose's labels, so the warning appears
only for volumes created by other means, such as an older loaf release or a
manual `docker run`. Docker cannot add labels to an existing volume. To
silence the warning for good, back up the volume, remove it and restore it.

```bash
loaf backup webui
loaf docker rm containers
docker volume rm loaf-open-webui
loaf restore webui
```

## Launcher busy or interrupted

Wait for the other launcher in this checkout to finish. The `.run.lock` file can
remain normally after exit; the operating system releases the lock itself.
Avoid manual commands that start multiple Ollama services on the shared volume.
After interruption, completed downloads/exports remain and you can resume the
same mode. See [failure behavior](launcher.md#failure-and-concurrency-behavior).

If Debian reports a Docker socket permission error after a group membership
change, check the session's [Docker access](debian.md#docker-access). The same
applies when `restart` or `stop PROFILE` reports that Docker could not report
which services run.

## Command or project not found

Run `loaf` from the checkout or from the deployment directory that
`loaf setup` prepared, which holds `config/config.ini`. Use
`--project-dir PATH` to select either location.
For a source checkout, activate `.venv` with `source .venv/bin/activate` or
call `.venv/bin/loaf` directly.
If the project moved, run the [installer](debian.md#install-the-loaf-command)
again.
