# Serving and model selection

[Project overview](../README.md)

Run commands from the project directory unless a step says otherwise.

## Quick Setup

The [README's Quick Setup](../README.md#quick-setup) lists the steps.

[Installation](installation.md) · [Host prerequisites](debian.md)

## Select models

Loaf keeps two model stores. Chat models are single GGUF files that Ollama serves to
Open WebUI; research models are safetensors folders that Luntu trains with MS-SWIFT in the
research worker. The editable [config/models.ini](../config/models.ini)
selects both with one section per model.

```ini
[models.chat.granite]
name          = granite-4.0-h-350m
model_gguf    = hf.co/ibm-granite/granite-4.0-h-350m-GGUF:Q4_K_M
revision_gguf = ddc201ef6faff3b04a26f28055fe61cba9a8f9e7

[models.research.qwen2.5-0.5b-instruct]
model_safetensors    = hf.co/Qwen/Qwen2.5-0.5B-Instruct
revision_safetensors = 7ae557604adf67be50417f59c2c2f167def9a775

[models.chat.own]
path = files/own.gguf
```

| Section | Hugging Face source | Local source |
| --- | --- | --- |
| `[models.chat.NAME]` | `model_gguf = hf.co/OWNER/REPO:QUANTIZATION` with `revision_gguf`. The quantization selects the one `.gguf` file of that commit whose name ends in it, ignoring case. Split files and vision projectors are not supported. | `path` to one GGUF file |
| `[models.research.NAME]` | `model_safetensors = hf.co/OWNER/REPO` with `revision_safetensors` | `path` to a folder with `config.json`, tokenizer files and `*.safetensors` weights |

Every revision is a full 40-character commit; loaf never downloads an unpinned model. A
section names exactly one source, and other keys are errors. A relative `path` is
resolved against the folder of the INI file. The optional chat key `name` sets the
Ollama name, by default `NAME:latest`; use letters, digits, dots, underscores or
hyphens, plus an optional tag. A research model's folder in the volume is its
section name.

Set `[launcher] models_file` in [Luntu's Configuration page](configuration.md#project-configuration) for a persistent
selection, or pass `--models-file PATH` for one run. The selected INI supplies the entire
selection. Invalid or empty selections fail before Docker starts.

[Example selections](models.md) · [Research models](research.md)

### Download and import models

`loaf download models` runs on a connected host. It fetches each Hugging Face entry
from `https://huggingface.co/OWNER/REPO/resolve/REVISION/FILE` with Python's own HTTPS
client, so no extra image or network container is needed, and it checks every file's size
and checksum against the repository metadata of the pinned commit (the LFS SHA-256 for
GGUF and safetensors files, the git blob id for small files). Then one disposable
container without a network registers each chat model with `ollama create` from a
Modelfile `FROM <file>` in the `NAMESPACE-models` volume, so Ollama keeps its own layout, and copies
each research model into its own folder of `NAMESPACE-models-research`, next to
`loaf-model.json`, which records the source, the revision or local origin and every
file's size and SHA-256. The container verifies every checksum again while it copies.
A different folder of that name is refused, an identical one is left alone, and a
rejected import changes nothing. Both serving profiles stop first, because the import
writes their volumes.

`loaf download models` leaves the entries with a `path` alone. `loaf model import PATH --as NAME`
does the same offline for a local file: a GGUF file becomes a chat model, a folder that
`loaf model export` wrote (a `Modelfile` and the files it names) becomes a chat model with
all of those files, and a folder in Hugging Face safetensors layout becomes a research model.
A chat import stops the serving profile that runs and starts it again afterwards. Use it on a host without
internet access, or for files that you trained or converted yourself. It writes the
`[models.chat.NAME]` or `[models.research.NAME]` entry with the `path` into the model list
in effect. [Command reference](cli-help.md#model) Neither command
touches the other command's entries. A bare GGUF file imports alone; a folder from
`loaf model export` also brings the vision projector and the other files its Modelfile names.

`loaf model list` lists the chat and research models that the deployment has and those of the model list that are
missing. [Command reference](cli-help.md#model)

[Command reference](cli-help.md#download) · [Import](cli-help.md#import) ·
[Storage layout](configuration.md#services-and-storage)

## Modes

Build the images and download the selected models before serving. To refresh
the upstream images, use `loaf upgrade` and restart the serving profile to
apply the rebuild.

```bash
loaf build
loaf download models --models-file docs/examples/models/models.16gb.ini
loaf status
loaf run offline
```

The model download registers each selected chat model in Ollama. Both serving modes apply saved
`.model` files under `/ollama/config` at backend startup and skip those that
Ollama already has unchanged. To apply manually
edited definitions, run `loaf restart`, which stops the serving profile and
starts it with new containers.
Removing a model from the selection leaves its weights, manifests and
Modelfiles in the store.

`loaf run chat` and `loaf run all` also start the provisioner when the
terminal server is enabled. The provisioner uses the Compose profile `terminal` and service
`terminal-server`.

[Command reference](cli-help.md#commands) ·
[Terminal server setup](terminal-server.md#enable-and-connect) ·
[Upgrade an existing terminal deployment](upgrade.md#upgrade-an-existing-terminal-deployment)

### Serve on CPU

Both serving commands use NVIDIA GPU acceleration by default, or
[AMD ROCm](#serve-on-amd-gpus) when configured (⚠️ experimental, untested on AMD hardware). Add `--cpu`
when preparing or testing the deployment on a machine without GPU access.

```bash
loaf status --cpu
loaf run offline --cpu
```

Use `loaf run online --cpu` when you want the connected serving profile. CPU
serving uses the same images, volumes, model imports, and optional terminal
server. CPU inference uses system RAM and can take longer than GPU inference.
`loaf restart` keeps serving on CPU without `--cpu`; `loaf run offline`
without it returns to GPU inference. Run `loaf export` as usual and start the
destination with `loaf run offline` for NVIDIA inference.

### Serve on AMD GPUs

> ⚠️ **Experimental and not yet tested on AMD hardware.**\
> AMD ROCm serving has been tested only with mocked devices and on CPU. GPU
> discovery and inference on a real AMD GPU, natively or in WSL2, are still
> unverified. Prepare an NVIDIA or CPU fallback before you rely on it.

Loaf can serve on an AMD GPU with ROCm on native Debian and in Debian in
WSL2. Select the ROCm mode and Ollama's `-rocm` tag in Luntu's Configuration
page, then build the images.

```ini
[images]
ollama_image = ollama/ollama:0.40.18-rocm
ollama_image_hash = ab28cc8337abd53e03d21a3d160f3fff2e798ff13d0eb6125284622f9074e5ac
ollama_mode = rocm
```

```bash
loaf build
loaf status
loaf run offline
```

Loaf detects the platform from the kernel release; set
`[ollama] gpu_platform = native` or `wsl2` to override it.

| Platform | Host requirement | Devices and files passed to Ollama |
| --- | --- | --- |
| Native Debian | The kernel's `amdgpu` driver with a GPU that ROCm supports. Your login needs no extra groups; Ollama runs as root in its container. | `/dev/kfd`, `/dev/dri` |
| WSL2 | An AMD Windows driver with WSL support and AMD's ROCDXG installation in the WSL distribution. Do not install a Linux AMD kernel driver in WSL. | `/dev/dxg`, WSL's `libdxcore.so`, `librocdxg.so` and `dids.conf` from `[ollama] rocdxg_dir`, default `/opt/rocm` |

Before it changes anything, `loaf run` checks that these files exist. After
the start, it reads Ollama's GPU discovery and fails when Ollama found no
ROCm GPU, so a GPU request never ends up on the CPU unnoticed. `loaf status`
runs the same discovery in a disposable, network-disabled probe container and
names the GPU it found; `loaf -v status` adds each host file, the image's ROCm
runtime and Ollama's discovery log. `RUN_GPU_TESTS=1` runs the GPU model
workflow on the configured backend ([test suites](specification/testing.md#full-isolated-gpu-workflow)).
`[ollama] rocr_visible_devices` selects GPUs by
ROCm index or UUID; blank uses all of them. `--cpu` serves on CPU with the
ROCm image too, and `loaf restart` keeps it there.

The ROCm recipe, selected by the `-rocm` tag, is Ollama's ROCm build on the Debian base of
the other recipes, about 3 GB. Exports carry it like any other image, so the
destination needs no download, but it needs the host requirement above.
AMD's compatibility lists name supported GPUs and Ubuntu releases; a
combination outside them may not work.

[AMD GPU proposal](proposals/done/amd-gpu-support.md) ·
[Ollama GPU support](https://docs.ollama.com/gpu) ·
[ROCDXG](https://github.com/ROCm/librocdxg)

### Stop and inspect the deployment

[`loaf stop`](cli-help.md#stop) stops the deployment, [`loaf restart`](cli-help.md#restart)
starts a profile again with new containers, [`loaf status`](cli-help.md#status)
checks its readiness, and [`loaf docker`](cli-help.md#docker) lists or removes
its containers, images, volumes and networks. `loaf docker rm NAME` removes a
single one, and `loaf docker prune` removes what earlier starts and builds left
behind, with `--cache` also Docker's unused build cache, which all projects on
the host share.

## Inspect the containers

`loaf` runs Docker Compose with the deployment files of its own installation:
the source checkout, the standalone executable's runtime, the wheel or the
Debian package. `loaf version` names their directory. A project holds only
settings and data, so there is no Compose project to enter. Every container
has a fixed name, `NAMESPACE-SERVICE-1`, which `loaf docker ps` lists, and
plain Docker commands reach it by that name.

```bash
loaf docker ps
docker logs --tail 100 loaf-ollama-offline-1
docker exec loaf-ollama-offline-1 ollama ps
```

In the namespace `loaf-v1-2-3`, the same container is `loaf-v1-2-3-ollama-offline-1`.
`loaf -v run offline --dry-run` prints the complete Compose commands with
their settings.

[Container names](cli-help.md#docker)

## Options

To see the exact Compose commands that would run for the 8 GB selection,
preview it with `-v`.

```bash
loaf -v download --models-file docs/examples/models/models.8gb.ini --dry-run
```

[Shared options](cli-help.md#shared-options)

## Run a separate namespace

`--namespace NAME` runs a separate deployment in the Docker namespace
`loaf-NAME`. Pass the same name to each command that operates on the
deployment. Use a lowercase identifier starting with a letter or digit. The
remaining characters can include lowercase letters, digits, hyphens and
underscores. A release number works well, for example `v1-2-3` for 1.2.3.

```bash
loaf --namespace v1-2-3 build
loaf --namespace v1-2-3 download
loaf --namespace v1-2-3 export models
loaf --namespace v1-2-3 run offline
```

This uses Compose project `loaf-v1-2-3`, image tags such as
`loaf/ollama-offline:v1-2-3`, and volumes such as `loaf-v1-2-3-models`.
Set `[launcher] namespace` in `config/cli.ini` to select it by default, and
`--namespace=` to select the default namespace `loaf` for one command. The
default namespace has images tagged `latest`, so `latest` is not available as
a name. Each serving deployment needs its own host port if you run them
together. Set `[openwebui] port` in each deployment's Luntu Configuration page as
needed.

[Transfers between namespaces](transfer.md#transfers-between-namespaces)

## Bash completion

| Setup | Install | Remove |
| --- | --- | --- |
| Local: source checkout, standalone executable or wheel | `loaf completion install` writes the script for the current user to `~/.local/share/bash-completion/completions/loaf`. | `loaf completion remove` |
| System: Debian package | The package installs `/usr/share/bash-completion/completions/loaf`. | Removing the package removes it. |

```bash
loaf completion install
loaf completion remove
```

Open a new shell after either command. bash-completion loads the script the
first time you press Tab after `loaf` or `./loaf`. Debian's default
`~/.bashrc` enables bash-completion; install the Debian package
`bash-completion` if it is missing. Without it, add
`source ~/.local/share/bash-completion/completions/loaf` to `~/.bashrc`.

After updating a source checkout, run `loaf completion install` from
that checkout. For standalone or wheel installations, run
`loaf completion install` with the updated release on your path.

[completion commands](cli-help.md#completion)

## Clean generated files

```bash
loaf clean
loaf clean --full --dry-run
loaf clean --full
```

[What clean removes and keeps](cli-help.md#clean)

## Run tests

See the [verification guide](specification/testing.md) for `loaf test` options,
integration prerequisites and manual smoke checks.

## Failure and concurrency behavior

The model list is validated before Docker runs. Serving and preparation
commands validate Compose and stop conflicting services before starting a
profile. Build and upgrade run separately from mode switches.

A project lock in `data/.run.lock`, or `/var/lib/loaf/.run.lock` of the Debian system deployment, rejects overlapping launcher runs in this project.
The file remains after completion; the OS lock is released on exit. It does not
control manual Docker commands or another checkout sharing the named volumes.
`restart` and `stop PROFILE` ask Docker what serves under the same lock as
their steps. When Docker cannot answer, they report its error and change
nothing.

A failed command ends the workflow with a nonzero status. Completed downloads
and exports remain. A failed pull can leave the downloader running, so resume the
preparation or explicitly run offline mode. An interrupted launcher returns
status 130. There is no automatic deletion or rollback of model data.

If a saved Modelfile fails to replay during backend startup, `loaf run offline`
returns a nonzero status and WebUI stays stopped. Earlier successful registrations can
remain. Fix the definitions or blobs, then run `loaf run offline` again.

## Export details

The helper runs `ollama show --modelfile <model>`. It writes through a temporary
file and replaces an export only after success. A failed export preserves its
previous definition. Namespace directories and tags are retained, for example:

```text
/ollama/config/hf.co/mistralai/Ministral-3-3B-Reasoning-2512-GGUF:Q4_K_M.model
```

Offline startup derives the model name from the path relative to
`/ollama/config`, without `.model`. Exports may contain multiple `FROM` paths
for language weights and vision projectors. Keep the same `/ollama` mount path
on both hosts and transfer the model blobs/manifests along with these files.

To export all installed models manually while the downloader is running:

```bash
docker exec loaf-ollama-download-1 export-modelfiles
```

Re-export after model updates. Removing an old export prevents its startup
re-import; it does not delete an already registered model.
