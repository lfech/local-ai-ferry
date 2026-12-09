# Serving and model selection

[Project overview](../README.md)

Run commands from the project directory unless a step says otherwise.

## Quick Setup

The [README's Quick Setup](../README.md#quick-setup) lists the steps.

[Installation](installation.md) · [Host prerequisites](debian.md)

## Select models

The editable [config/models.ini](../config/models.ini) gives Qwen3 8B to
[vLLM](#vllm) as the main chat model, and Granite and Stories15M_MOE for the research fixture to Ollama. A `[models.default]` entry
applies when a model file contains no other sections. Define one section per model.

```ini
[models.chat]
name = Qwen3-4B-Chat
model_gguf = hf.co/Qwen/Qwen3-4B-GGUF:Q5_K_M
```

The optional `name` sets the name that Ollama and WebUI show. Use
letters, digits, dots, underscores or hyphens, plus an optional tag such as
`:latest`. Download pulls the source, creates the name and removes the long
`hf.co/...` name, so WebUI lists the model once. The model data stays with the
new name. To keep the long name too, add another entry for the same `model_gguf`
without `name`. Export saves the Modelfile of each selected name for offline
import. Run download again after adding a `name` to an already cached model.

Set `[launcher] models_file` in a [local `config.ini`](configuration.md#project-configuration) for a persistent selection,
or pass `--models-file PATH` for one run. The selected INI supplies the entire
selection. Entries use `hf.co/owner/repository[:tag]`, where the tag can be a
quantization or an exact GGUF filename. Invalid or empty selections fail
before Docker starts.

[Example selections](models.md)

## Modes

Build the images and download the selected models before serving. To refresh
the upstream images, use `loaf upgrade` and restart the serving profile to
apply the rebuild.

```bash
loaf build
loaf download --models-file docs/examples/models/models.16gb.ini
loaf status
loaf run offline
```

The downloader pulls each selected model. Both serving modes apply saved
`.model` files under `/ollama/config` at backend startup and skip those that
Ollama already has unchanged. To apply manually
edited definitions, run `loaf restart`, which stops the serving profile and
starts it with new containers.
Removing a model from the selection leaves its weights, manifests and
Modelfiles in the store.

`loaf run` also starts the provisioner when the terminal server is
enabled. The provisioner uses the Compose profile `terminal` and service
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
without it returns to GPU inference. Run `loaf backup` as usual and start the
destination with `loaf run offline` for NVIDIA inference.

### Serve on AMD GPUs

> ⚠️ **Experimental and not yet tested on AMD hardware.**\
> AMD ROCm serving has been tested only with mocked devices and on CPU. GPU
> discovery and inference on a real AMD GPU, natively or in WSL2, are still
> unverified. Prepare an NVIDIA or CPU fallback before you rely on it.

Loaf can serve on an AMD GPU with ROCm on native Debian and in Debian in
WSL2. Select the backend and its bundled image recipe in `config.ini`, then
build the images.

```ini
[images]
ollama_image = loaf-ollama-rocm

[ollama]
gpu_backend = rocm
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
workflow on the configured backend. [Test suites](specification/testing.md#full-isolated-gpu-workflow) `[ollama] rocr_visible_devices` selects GPUs by
ROCm index or UUID; blank uses all of them. `--cpu` serves on CPU with the
ROCm image too, and `loaf restart` keeps it there.

The `loaf-ollama-rocm` recipe is Ollama's ROCm build on the Debian base of
the other recipes, about 3 GB. Backups carry it like any other image, so the
destination needs no download, but it needs the host requirement above.
AMD's compatibility lists name supported GPUs and Ubuntu releases; a
combination outside them may not work.

[AMD GPU proposal](proposals/done/amd-gpu-support.md) ·
[Ollama GPU support](https://docs.ollama.com/gpu) ·
[ROCDXG](https://github.com/ROCm/librocdxg)

### vLLM

vLLM is the main chat engine on NVIDIA GPUs. It serves one pinned Hugging Face
model, and LoRA adapters on it, to many people at once. The shipped model is
Qwen3 8B. Its safetensors weights are also what adapters are trained on, so
one download serves both. Ollama stays available for other models and for
hosts without an NVIDIA GPU, where `[vllm] enabled = false` is needed. Open
WebUI lists the models of both.

`models.ini` selects the model: the entry with `backend = vllm`, which Ollama
leaves alone. Build vLLM's image, fetch the model and serve as usual:

```bash
loaf build
loaf download vllm
loaf run offline
```

`loaf build` builds `loaf/vllm` from the pinned `[images] vllm_image`, about
26 GB on disk after a 9.5 GB download. `loaf download vllm` runs the one-off
`vllm-download` container, the only vLLM container with an outbound network.
It fetches the model at its pinned commits into the `vllm` volume: the weights,
configuration, tokenizer files and the license, never pickled weights or
remote code. A complete model is kept.

`model_gguf` selects a GGUF file, as for Ollama:

```ini
[models.vllm]
backend = vllm
name = qwen2.5-0.5b-instruct
model_gguf = hf.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF:Q4_K_M
revision_gguf = 9217f5db79a29953eb74d5343926648285ec7e67
model_safetensors = hf.co/Qwen/Qwen2.5-0.5B-Instruct
revision_safetensors = 7ae557604adf67be50417f59c2c2f167def9a775
tool_call_parser = hermes
```

| Key | Value |
| --- | --- |
| `name` | The model name in Open WebUI. vLLM uses it in lower case, and loaf prints the name that it serves. |
| `model_gguf`, `revision_gguf` | The GGUF repository with its quantization, and the repository's full 40-character commit. |
| `model_safetensors`, `revision_safetensors` | The original repository, `hf.co/OWNER/REPO`, and its full commit. A GGUF model takes its configuration and tokenizer from there. |
| `vllm_quantization` | Optional: `fp8` stores safetensors weights in 8 bits on the GPU, about half their size. Adapters work with it. |
| `tool_call_parser` | Optional: vLLM's parser for the model's tool calls, such as `hermes` for Qwen 2.5 and Qwen 3. Without it, vLLM refuses chats with tools. [Parsers](https://docs.vllm.ai/en/v0.34.0/features/tool_calling/) |

To serve the safetensors weights instead, omit `model_gguf` and
`revision_gguf`.

Both backends accept the same keys, so `backend` alone moves an entry between
them. `backend = ollama` is the default and can be omitted. Ollama downloads
the current `model_gguf` and ignores the revisions and `tool_call_parser`.
vLLM needs the keys in the table and takes exactly one entry. If no entry is
left for vLLM, set `[vllm] enabled = false`. Run
`loaf download` and `loaf restart` after a change.

Repositories that need an accepted license, such as
Llama 3.3's, cannot be downloaded this way.

vLLM reads GGUF through its project's plugin, which calls this support
experimental and knows fewer architectures than Ollama. Qwen 2.5 is tested here.
Granite 4.0 H fails to load, so use its safetensors weights. A quantization
split into several files is refused.
[Tested architectures](https://github.com/vllm-project/vllm-gguf-plugin)

It writes `loaf-base.json` beside that checkpoint: the pinned repository and
commit, every staged file's size and SHA-256 digest, the weight files, the
tokenizer files, the chat-template digest, the quantization settings and one
identity digest over them. Every later download and `vllm serve` verifies the
files against it and fails closed. A checkpoint staged before this manifest
was added is adopted only when its files match the pinned download. Run
`loaf download vllm` once after upgrading such a deployment, because
`vllm serve` refuses a checkpoint without the manifest.

Both serving profiles start the `vllm` service. It runs as an unprivileged
user on an internal network, with Hugging Face's offline switches and no
usage statistics, reads the checkpoint read-only and disables runtime adapter
updates. The first start compiles kernels and captures CUDA graphs:
the Qwen2.5-0.5B-Instruct default is ready in about a minute on an RTX 4070
Ti SUPER. `loaf stop` and `loaf restart` treat it like the other optional
services, and serving with `[vllm] enabled = false` stops it again.

`--cpu` and `[ollama] gpu_backend = rocm` fail before any change while vLLM
is enabled, because its image needs NVIDIA's CUDA runtime. Backups carry the
`vllm` volume in the `vllm` archive type, and with it the image.
[Archive types](transfer.md#select-archive-types) With the login service, Open WebUI
reaches vLLM only through a signed router.
[vLLM access](open-webui.md#vllm-access) · [vLLM](https://docs.vllm.ai/)

#### Place Ollama and vLLM

vLLM reserves one GPU through Docker. Set `[vllm] cuda_device` to an index or full
UUID from `nvidia-smi -L`. On multiple GPUs, set `[ollama] cuda_visible_devices`
to the devices for Ollama. On a shared GPU, set `[vllm] gpu_memory_utilization`
to the share needed for its weights and KV cache, leaving room for the planned
Ollama models and contexts.

`loaf run` and `loaf restart` check the selected Ollama model INI before changing
services. They recognize the same repository and the same publisher's matching
`-GGUF` repository, and compare each entry's `model_safetensors`. Declare
`model_safetensors = hf.co/OWNER/REPO` in the Ollama entry for a GGUF mirror with a different repository name. Set `[vllm] allow_duplicate_base = true`
when you intend to run both representations and have allocated GPU resources for
both. Existing Ollama downloads stay on disk. While vLLM is enabled, both the
direct and Rauthy WebUI connections serve the configured Ollama catalogue.
Use `loaf download models` or the Ollama CLI inside the container to prepare
models. Rebuild the Ferry WebUI image with `loaf build` when upgrading to this
catalogue policy.

#### Stage static LoRA adapters

Set `[vllm] adapters` to one or more entries. The name is the model ID shown
in Open WebUI. Use a unique lowercase name for each adapter.

| Entry | Adapter |
| --- | --- |
| `NAME=OWNER/REPO@COMMIT` | From Hugging Face, at its full 40-character commit |
| `NAME=FOLDER` | Your own, from `vllm/adapters/FOLDER` in the settings directory |

```ini
[vllm]
enabled = true
adapters = sql=vindows/qwen2.5-0.5b-text-to-sql@427e5eda47e6f5752fab024e54da34ab08d27a13, banking=Kishorekumar32/qwen2.5-0.5b-banking77-intent-lora@ccd13613b295aa45aa7e00cfd8bc1a73dd04f05f
max_loras = 2
max_lora_rank = 16
max_cpu_loras = 4
```

For an adapter that you trained, copy its `adapter_config.json` and `adapter_model.safetensors` into, for example,
`config/vllm/adapters/support-v1/` and add `support=support-v1`. A folder name always means the same files: give
each new version another name, such as `support-v2`, and point the entry at it. To take a version back, point the
entry at the old folder name again. Staged adapters stay in the `vllm` volume, so a restored deployment does not need
the folder.

Run `loaf download vllm` after changing the pins, then restart the serving profile to activate the
configured set. Download accepts conventional PEFT LoRAs with safetensors weights. It checks the declared
base repository and any declared base revision, checks rank and finite weights, and matches target names
and tensor shapes against the staged model. For a GGUF model, the base is its `model_safetensors`. It records file digests alongside the base and adapter
pins. Startup checks the staged files again. The vLLM archive carries staged adapters
with the base checkpoint. Grant model access in Open WebUI when using separate accounts.
[Text-to-SQL adapter](https://huggingface.co/vindows/qwen2.5-0.5b-text-to-sql) ·
[Banking77 adapter](https://huggingface.co/Kishorekumar32/qwen2.5-0.5b-banking77-intent-lora) ·
[Static LoRA parameters](https://docs.vllm.ai/en/v0.34.0/features/lora/)

### Stop and inspect the deployment

[`loaf stop`](cli-help.md#stop) stops the deployment, [`loaf restart`](cli-help.md#restart)
starts a profile again with new containers, [`loaf status`](cli-help.md#status)
checks its readiness, and [`loaf docker`](cli-help.md#docker) lists or removes
its containers, images, volumes and networks.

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
loaf --namespace v1-2-3 backup models
loaf --namespace v1-2-3 run offline
```

This uses Compose project `loaf-v1-2-3`, image tags such as
`loaf/ollama-offline:v1-2-3`, and volumes such as `loaf-v1-2-3-ollama`.
Set `[launcher]` `namespace` in `config.ini` to select it by default, and
`--namespace=` to select the default namespace `loaf` for one command. The
default namespace has images tagged `latest`, so `latest` is not available as
a name. Each serving deployment needs its own host port if you run them
together. Set `[webui]` `port` in each checkout as needed.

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

A project lock in `.run.lock` rejects overlapping launcher runs in this checkout.
The file remains after completion; the OS lock is released on exit. It does not
control manual Docker commands or another checkout sharing the named volumes.
`restart` and `stop PROFILE` ask Docker what serves under the same lock as
their steps. When Docker cannot answer, they report its error and change
nothing.

A failed command ends the workflow with a nonzero status. Completed downloads
and exports remain. A failed pull can leave the downloader running, so resume the
preparation or explicitly run offline mode. An interrupted launcher returns
status 130. There is no automatic deletion or rollback of model data.

If a definition fails during backend startup, import returns a nonzero status
and WebUI stays stopped. Earlier successful registrations can remain. Fix the
definitions/blobs, then retry the import and start WebUI with `loaf run offline`.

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
