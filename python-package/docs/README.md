# Local AI Ferry

> ℹ️ [AI and Development Disclosure](#development-disclosure)&nbsp;&nbsp;-&nbsp;&nbsp;Read before use

[![CLI baseline · 2026-12-03 00:08 — 372/372 passed](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/badges/cli.svg)](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/testing.md#2026-12-03-000824-0100--test-badge-run)&nbsp;&nbsp;&nbsp; **This is software not production-ready - use for testing only.**

[![Docker · 2026-12-03 00:08 — 43/43 passed](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/badges/docker.svg)](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/testing.md#2026-12-03-000824-0100--test-badge-run)
[![Open Terminal · 2026-12-03 00:08 — 26/26 passed](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/badges/open-terminal.svg)](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/testing.md#2026-12-03-000824-0100--test-badge-run)
[![GPU inference · 2026-12-03 00:08 — 6/6 passed](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/badges/gpu.svg)](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/testing.md#2026-12-03-000824-0100--test-badge-run)
[![Model catalog · 2026-12-03 00:08 — 1/1 passed](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/badges/catalog.svg)](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/testing.md#2026-12-03-000824-0100--test-badge-run)

Local AI Ferry prepares and runs local AI deployments and transfers them to
offline or air-gapped machines (web-connected usage is also supported). 
Its `loaf` CLI runs Ollama and Open WebUI with Docker Compose on Debian or
Debian in WSL2. It uses NVIDIA acceleration by default and also supports CPU
inference and [AMD ROCm](launcher.md#serve-on-amd-gpus).

> ⚠️ **AMD ROCm serving is experimental and not yet tested on AMD hardware.**\
> In case you want to try that, please reach out to me via PM or my git(hub)
> provided mail address - at my home, I do sadly not have an AMD graphics card.

Prepare a deployment on a connected machine with the [Quick Setup](#quick-setup),
then move it with `loaf backup` and restore the backup folder on the offline
host.

[Backup and recovery](transfer.md#debian-restore)

## Quick Setup

> ℹ️ Always use releases. Never use the main branch's head. It might be very buggy.\
> The preferred install method should be the debian system package, otherwise python venv,
> otherwise standalone binary.

On Debian amd64, the release executable includes Python and the deployment
files. On Debian 12 or 13, the Debian package installs `loaf` as a system
application instead.
Run `loaf setup` to prepare the default configuration. For a copied backup,
follow the [restore guide](transfer.md#debian-restore).

[Debian package](installation.md#debian-package) ·
[Download and bootstrap](installation.md#standalone-executable)

### Setup from source

Prepare a connected Debian host with Python 3.10 or newer. The deployment
needs Docker Engine, Compose 2.26.1 or newer, and Buildx. On Debian 12 or 13,
setup can install Docker as described below. For GPU inference, install NVIDIA
driver 550 or newer on the serving host for the shipped CUDA 12 build, or
driver 580 or newer to
[select the CUDA 13 build](configuration.md#select-an-ollama-build-recipe).

From the checkout root, run setup to install the launcher and prepare its
offline installation files.

```bash
PYTHONPATH=python-package/src python3 -m loaf setup
```

Setup runs every part that a checkout uses. On Debian 12 or 13 it installs
Docker Engine, Compose and Buildx and the NVIDIA Container Toolkit when they
are missing, installs `loaf` into `.venv`, caches the Python wheels and test
packages, and creates the settings and the terminal server key. It caches the
installers under the Git-ignored `data/install-cache/` directory, which a
backup carries to the offline host. Leave out a part with `-PART`, for
example `setup -toolkit`. Then activate the virtualenv with
`source .venv/bin/activate` to run `loaf` from the checkout root. Configure
the NVIDIA container runtime before starting GPU inference.

The checkout enables Open Terminal, which gives models a terminal in a
container per chat. Build the images, and download the selected models and
enabled MCPO tools before starting offline serving. Rerun setup after the
build to add the APT test repository for chat terminals.

```bash
loaf build
loaf setup apt-repository
loaf download
loaf run offline
```

On a preparation machine without NVIDIA GPU access, use
`loaf run offline --cpu` or `loaf run online --cpu`.
Test a chat on CPU and then back up the same deployment for the GPU target.

Use `loaf upgrade` in place of `build` to refresh upstream images.
Edit `config/config.ini` for deployment settings or `config/models.ini` for
the model selection.

Open the printed WebUI address, which defaults to **http://localhost:3000**.
With the default settings, create the first admin account and send a test
message to **Granite-4.0-H-350M**.
To open WebUI from another device on the same network, follow the
[LAN setup for Debian and WSL2](local-network.md).

Once the test succeeds, create the transfer archive.

```bash
loaf backup
```

Backup saves a folder in `backup/` and prints the command that resumes
serving.

[Debian host setup](debian.md) · [WSL2 setup](debian.md#debian-in-wsl2) ·
[Setup parts](cli-help.md#setup) · [Debian setup](debian.md#install-the-loaf-command) ·
[Terminal server setup](terminal-server.md#enable-and-connect) ·
[CPU serving](launcher.md#serve-on-cpu) · [Model selection](launcher.md#select-models) ·
[Local configuration](configuration.md#project-configuration) ·
[WebUI settings](open-webui.md#webui-settings) · [What a backup holds](transfer.md) ·
[backup options](cli-help.md#backup)

### If a command fails

Fix the reported issue and retry the command that failed. Docker and Ollama
can reuse completed layers and model files.
Use `loaf -v run offline` to include the exact Compose commands in the output.

| Failure | Where to check |
| --- | --- |
| Docker socket or Compose error | Check `docker version` and `docker compose version`. [Docker access](debian.md#docker-access) |
| Python, toolkit, or build error | Check the host prerequisites and Buildx. [Debian host setup](debian.md) |
| Model download or export fails | Check network access and the selected model INI. [Model troubleshooting](troubleshooting.md#downloads-and-selection-files) |
| Offline services fail to start | Run `loaf status`. Check [GPU access](troubleshooting.md#gpu-access) and [import logs](troubleshooting.md#imports-and-startup). |
| WebUI is unreachable | Use the printed address and check the configured port. [Browser connection](open-webui.md#browser-connection) |

Use the [disconnected installation guide](installation.md#disconnected-debian-installation)
when starting from a prepared archive.

## Commands and shared model store

`loaf --help` lists the commands and `loaf COMMAND --help` their options. The
[command reference](cli-help.md) explains every command and option.

```mermaid
flowchart LR
  HF[Hugging Face] --> Download[download]
  Download --> Store[(ollama volume)]
  Store --> Serving[Ollama]
  Serving <--> WebUI[Open WebUI via online or offline]
  WebUI <--> Browser[localhost:3000]
```

All Ollama services share one volume, so one serving profile runs at a time;
`loaf run` switches between them. `loaf` works on the current directory. The
Python source and [deployment data](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/python-package/src/loaf/data) live in
`python-package/`.

[Failure handling](launcher.md#failure-and-concurrency-behavior) ·
[Separate namespaces](launcher.md#run-a-separate-namespace)

## Choose models and context

The default selection is IBM's Granite 4.0 H 350M in Q4_K_M, a 223 MB chat
model that can call tools.

**Context matters:** the server defaults to **16384 tokens**, and the Qwen3
examples need an explicit `num_ctx`.

[Model selection](launcher.md#select-models) ·
[Example lists for 6, 8 and 16 GB of VRAM](models.md) ·
[WebUI settings](open-webui.md#webui-settings)

## Data, stopping and transfer

The [storage table](configuration.md#services-and-storage) lists the
volumes with the models, the Open WebUI accounts and chats and the terminal
user folders. `loaf stop` stops the deployment, and `loaf docker` lists or
removes its Docker resources. To move computers, back up and restore the
deployment as [the transfer guide](transfer.md#debian-restore) describes.

[Offline behavior](configuration.md#networking-and-offline-operation)

## Guides

| Guide | What you will find |
| --- | --- |
| [Installation](installation.md) | Source checkout, standalone executable, Debian package and disconnected installation |
| [Debian](debian.md) | Host preparation: NVIDIA driver, Docker, Docker access and WSL2 |
| [Serving and model selection](launcher.md) | Model selection, serving modes, containers, namespaces and failure handling |
| [Models](models.md) | 16 GB VRAM/8 GB VRAM specifiers, sizes and resource guidance |
| [Configuration](configuration.md) | Settings layers, Ollama images, deployment networking and storage |
| [Open WebUI](open-webui.md) | Sign-in, model settings, functions, browser access and desktop and editor integrations |
| [Local network access](local-network.md) | Publish Open WebUI on Debian or WSL2 and return to loopback access |
| [Backup and transfer](transfer.md) | Full Debian deployment recovery and model-only archives |
| [Upgrade](upgrade.md) | New releases of each installation channel and of the terminal server, and the old deployment names |
| [Terminal server setup](terminal-server.md) | Optional per-user Open Terminal workspaces, credentials and acceptance checks |
| [Host integrations](integrations.md) | Run loaf as a systemd service |
| [MCPO tool server](mcpo.md) | Prepare and transfer pinned npm and Python tools for Open WebUI |
| [Web search](web-search.md) | Optional keyless SearXNG backend for Open WebUI web search |
| [Troubleshooting](troubleshooting.md) | GPU access, imports and deployment failures |
| [CLI reference](cli-help.md) | Every command and its options, the one place that explains them |
| [Architecture](specification/architecture.md) | Launcher, CPU and GPU serving, Compose networks, Open Terminal and transfer design |
| [Verification guide](specification/testing.md) | Unit, Docker and GPU checks, compact images and release handoff |
| [Test run record](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/testing.md) | Automated `loaf test --badges` results |
| [Releases](releases.md) | Version tags, GitHub and Gitea drafts, and release assets |
| [Commercial use](commercial-use.md) | Internal production use and checks before redistributing to customers |
| [Development workflow](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/specification/development.md) | Development and independent verification process |
| [Development record](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/development.md) | Dated implementation milestones |
| [Release Record](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/releases.md) | Release records with explanations |
| [Verification record](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/records/verification.md) | Verification scope, findings and follow-up checks |
| [Problems](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/issues/issues.md) | Active issues |
| [Resolutions](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/issues/resolutions.md) | Decisions for active issues |
| [To-do](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/specification/todo.md) | Features planned for the current development cycle |
| [Web search proposal](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/proposals/done/web-search-engine.md) | Implemented keyless SearXNG backend for Open WebUI |
| [Agent settings proposal](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/proposals/open-webui-agent-settings.md) | Proposed agent-capable Open WebUI defaults for local models |
| [AMD GPU proposal](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/docs/proposals/amd-gpu-support.md) | ROCm and ROCDXG acceleration for native Debian and WSL2; implemented, ⚠️ untested on AMD hardware |

## Development disclosure

Two AI models as agents have assisted with the implementation and verification.
The author guided the system design and reviewed the functional behavior of the
Docker Compose deployment and the `loaf` CLI.\
The author has reviewed but tiny fraction of the code and thus does explicitly
not state any claim of security, safety, the functional completeness or fitness
for any type of usage for the software.\
The project developed solely out of joy from creating things in a fast iterative
approach with the AI taking the developer role and the author being the system
engineer.

- Development uses one of the following models, one of:
  + ChatGPT 6.2 Sol with 'Extra High' reasoning effort
  + Claude Opus 5.5 with "Extra High" reasoning effort
  + Deepseek V4.1 Flash 1017

- Final verification and testing before each release use, one of:
  + ChatGPT 6.2 Sol with 'Max' reasoning effort
  + Claude Opus 5.5 with "Max" reasoning effort
  + Deepseek V4.1 Flash 1017

Kimi K3.1 Pro with Kimi VS Code extension burnt all my 5-hour usage tokens in 15 Minutes,
crashed two times and did write ~ 250 unusable code. Disregarded completely.

I always enjoy getting feedback on my creations. Feel free to ask me anything,
but also respect, that I am doing this in my free time and might need time to
answer.

## Support and licensing

For help with an existing deployment, see the [troubleshooting guide](troubleshooting.md).
See [Contributing](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/CONTRIBUTING.md) for bug reports and changes, and the
[security policy](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/SECURITY.md) for vulnerability reports.

The Local AI Ferry source is distributed under the BSD 3-Clause license.
Third-party components carry their own license terms.

[Project license](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/LICENSE.txt) · [Third-party notices](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/THIRD_PARTY_NOTICES.txt) ·
[Standalone license](releases.md#standalone-license) · [Commercial use](commercial-use.md)

## Badges refresh

Run `loaf test -v --badges` to refresh the badges for the groups that run.

[Test groups and GitHub Actions](specification/testing.md#readme-test-badges)
