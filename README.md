<p align="center">
  <img src="docs/luntu/luntu-logo.svg" alt="Luntu logo" width="112" height="112">
</p>

<h1 align="center">Local AI Ferry <sub><sub><sup><sub><sup><a href="https://www.youtube.com/watch?v=oXs1POBAcJI">Video Demo</a></sup></sub></sub></sup></h1>

<p align="center">
  This is software not production-ready - use for testing only · <a href="#development-disclosure">AI and Development Disclosure</a> - Read before use
</p>

<div align="center">

[![Baseline · 2027-01-02 02:10 — 1709/1709 passed](docs/badges/baseline.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)
[![Extended · 2027-01-02 02:10 — 63/63 passed](docs/badges/extended.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)
[![Docker · 2027-01-02 02:10 — 67/67 passed](docs/badges/docker.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)
[![Network · 2027-01-02 02:10 — 2/2 passed](docs/badges/network.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)<br>
[![CPU workflows · 2027-01-02 02:10 — 12/12 passed](docs/badges/cpu.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)
[![GPU workflows · 2027-01-02 02:10 — 12/12 passed](docs/badges/gpu.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)
[![Browser workflow · 2027-01-02 02:10 — 6/6 passed](docs/badges/browser.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)
[![Power loss · 2027-01-02 02:10 — 2/2 passed](docs/badges/power-loss.svg)](docs/records/testing.md#2027-01-02-021055-0100--test-badge-run)

</div>

<p align="center">
  <sub><b>Stats:</b> ~111k lines of code — 86k Python (46k source, 40k tests) · 21k web · 2k shell · 2k config — and 19k lines of docs</sub>
</p>

Local AI Ferry prepares and runs local AI deployments and transfers them to
offline or air-gapped machines (web-connected usage is also supported).
Its `loaf` CLI runs Ollama and Open WebUI with Docker Compose on Debian or
Debian in WSL2. It uses NVIDIA acceleration by default and also supports CPU
inference and [AMD ROCm](docs/loaf/launcher.md#serve-on-amd-gpus).

NVIDIA training, evaluation, publish to chat and chat works.

> ⚠️ **AMD ROCm serving is experimental and not yet tested on AMD hardware.**\
> In case you want to try that, please reach out to me via PM or my git(hub)
> provided mail address - at my home, I do sadly not have an AMD graphics card.

Prepare a deployment on a connected machine with the [Quick Setup](#quick-setup),
then move it with `loaf export` and import the export folder on the offline
host.

[Export and import](docs/loaf/transfer.md#debian-import)

## Quick Setup

> ℹ️ Always use releases. Never use the main branch's head. It might be very buggy.\
> The preferred install method should be the debian system package, otherwise python venv,
> otherwise standalone binary.

On Debian amd64, the release executable includes Python and the deployment
files. On Debian 12 or 13, the Debian package installs `loaf` as a system
application instead.
Run `loaf setup` to prepare the default configuration. For a copied export,
follow the [import guide](docs/loaf/transfer.md#debian-import).

[Debian package](docs/loaf/installation.md#debian-package) ·
[Download and bootstrap](docs/loaf/installation.md#standalone-executable)

### Setup from source

Prepare a connected Debian host with Python 3.10 or newer. The deployment
needs Docker Engine, Compose 2.26.1 or newer, and Buildx. On Debian 12 or 13,
setup can install Docker as described below. For GPU inference, install NVIDIA
driver 550 or newer on the serving host for the shipped CUDA 12 build, or
driver 580 or newer to
[select the CUDA 13 build](docs/loaf/configuration.md#select-an-ollama-build-recipe).

From the checkout root, run setup to install the launcher and prepare its
offline installation files.

```bash
PYTHONPATH=python-package/src python3 -m loaf setup
```

Setup runs every part that a checkout uses. On Debian 12 or 13 it installs
Docker Engine, Compose and Buildx and the NVIDIA Container Toolkit when they
are missing, installs `loaf` into `data/.venv`, caches the Python wheels and test
packages, and creates the model list. The first `loaf run` creates the
settings and every secret. Setup caches the
installers under the Git-ignored `data/install-cache/` directory, which an
export carries to the offline host. Leave out a part with `-PART`, for
example `setup -toolkit`. Then activate the virtualenv with
`source data/.venv/bin/activate` to run `loaf` from the checkout root. Configure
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
Change deployment settings in Luntu's web UI, or edit `config/models.ini` for
the model selection.

Open the printed WebUI address, which defaults to **http://localhost:3000**.
With the default settings, create the first admin account and send a test
message to **Granite-4.0-H-350M**.
To open WebUI from another device on the same network, follow the
[LAN setup for Debian and WSL2](docs/loaf/local-network.md).

Once the test succeeds, create the transfer archive.

```bash
loaf export
```

Export saves a folder in `data/exports/` and prints the command that resumes
serving.

[Debian host setup](docs/loaf/debian.md) · [WSL2 setup](docs/loaf/debian.md#debian-in-wsl2) ·
[Setup parts](docs/loaf/cli-help.md#setup) · [Debian setup](docs/loaf/debian.md#install-the-loaf-command) ·
[Terminal server setup](docs/loaf/terminal-server.md#enable-and-connect) ·
[CPU serving](docs/loaf/launcher.md#serve-on-cpu) · [Model selection](docs/loaf/launcher.md#select-models) ·
[Local configuration](docs/loaf/configuration.md#project-configuration) ·
[WebUI settings](docs/loaf/open-webui.md#webui-settings) · [What an export holds](docs/loaf/transfer.md) ·
[export options](docs/loaf/cli-help.md#export)

### If a command fails

Fix the reported issue and retry the command that failed. Docker and Ollama
can reuse completed layers and model files.
Use `loaf -v run offline` to include the exact Compose commands in the output.

| Failure | Where to check |
| --- | --- |
| Docker socket or Compose error | Check `docker version` and `docker compose version`. [Docker access](docs/loaf/debian.md#docker-access) |
| Python, toolkit, or build error | Check the host prerequisites and Buildx. [Debian host setup](docs/loaf/debian.md) |
| Model download or export fails | Check network access and the selected model INI. [Model troubleshooting](docs/loaf/troubleshooting.md#downloads-and-selection-files) |
| Offline services fail to start | Run `loaf status`. Check [GPU access](docs/loaf/troubleshooting.md#gpu-access) and [import logs](docs/loaf/troubleshooting.md#imports-and-startup). |
| WebUI is unreachable | Use the printed address and check the configured port. [Browser connection](docs/loaf/open-webui.md#browser-connection) |

Use the [disconnected installation guide](docs/loaf/installation.md#disconnected-debian-installation)
when starting from a prepared archive.

## Commands and shared model store

`loaf --help` lists the commands and `loaf COMMAND --help` their options. The
[command reference](docs/loaf/cli-help.md) explains every command and option.

```mermaid
flowchart LR
  HF[Hugging Face] --> Download[download]
  Download --> Store[(ollama volume)]
  Store --> Serving[Ollama]
  Serving <--> WebUI[Open WebUI via online or offline]
  WebUI <--> Browser[localhost:3000]
```

All Ollama services share one volume, so one serving profile runs at a time;
`loaf run` switches between them. `loaf` works on the current directory, else on the project of the activated virtualenv. The
Python source and [deployment data](python-package/src/loaf/data/) live in
`python-package/`.

[Failure handling](docs/loaf/launcher.md#failure-and-concurrency-behavior) ·
[Separate namespaces](docs/loaf/launcher.md#run-a-separate-namespace)

## Choose models and context

The default selection is IBM's Granite 4.0 H 350M in Q4_K_M, a 223 MB chat
model that can call tools.

**Context matters:** the server defaults to **16384 tokens**, and the Qwen3
examples need an explicit `num_ctx`.

[Model selection](docs/loaf/launcher.md#select-models) ·
[Example lists for 6, 8 and 16 GB of VRAM](docs/loaf/models.md) ·
[WebUI settings](docs/loaf/open-webui.md#webui-settings)

## Data, stopping and transfer

The [storage table](docs/loaf/configuration.md#services-and-storage) lists the
volumes with the models, the Open WebUI accounts and chats and the terminal
user folders. `loaf stop` stops the deployment, and `loaf docker` lists or
removes its Docker resources. To move computers, export and import the
deployment as [the transfer guide](docs/loaf/transfer.md#debian-import) describes.

[Offline behavior](docs/loaf/configuration.md#networking-and-offline-operation)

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

- Development, verification and testing use one of:
  + ChatGPT Sol or Luna in version 6.2
  + Claude Opus or Sonnet in versions 5.5, 5.6
  + Deepseek V4.1 Flash 1017 and 1214

Kimi K3.1 Pro with Kimi VS Code extension burnt all my 5-hour usage tokens in 15 Minutes,
crashed two times and did write ~ 250 unusable code. Disregarded completely.

I always enjoy getting feedback on my creations. Feel free to ask me anything,
but also respect, that I am doing this in my free time and might need time to
answer.

## Support and licensing

For help with an existing deployment, see the [troubleshooting guide](docs/loaf/troubleshooting.md).
See [Contributing](CONTRIBUTING.md) for bug reports and changes, and the
[security policy](SECURITY.md) for vulnerability reports.

The Local AI Ferry source is distributed under the BSD 3-Clause license.
Third-party components carry their own license terms.

[Project license](LICENSE.txt) · [Third-party notices](THIRD_PARTY_NOTICES.txt) ·
[Standalone license](docs/loaf/releases.md#standalone-license) · [Commercial use](docs/loaf/commercial-use.md)

## Badges refresh

Run `loaf test all --badges` to refresh the badge of every part, or name the parts that ran, such as
`loaf test baseline extended --badges`. A badge that says *not run yet* belongs to a part that no badge run has
covered since the parts replaced the earlier suites.

[Test groups and GitHub Actions](docs/specification/testing.md#readme-test-badges)

## Guides

| Guide | What you will find |
| --- | --- |
| [Installation](docs/loaf/installation.md) | Source checkout, standalone executable, Debian package and disconnected installation |
| [System requirements](docs/loaf/system-requirements.md) | Disk, memory and GPU needs: default deployment, each optional part, everything enabled |
| [Debian](docs/loaf/debian.md) | Host preparation: NVIDIA driver, Docker, Docker access and WSL2 |
| [Serving and model selection](docs/loaf/launcher.md) | Model selection, serving modes, containers, namespaces and failure handling |
| [Models](docs/loaf/models.md) | 16 GB VRAM/8 GB VRAM specifiers, sizes and resource guidance |
| [Configuration](docs/loaf/configuration.md) | Settings layers, secrets and their encryption, Ollama images, deployment networking and storage |
| [Open WebUI](docs/loaf/open-webui.md) | Sign-in, model settings, functions, browser access and desktop and editor integrations |
| [Local network access](docs/loaf/local-network.md) | Publish Open WebUI on Debian or WSL2 and return to loopback access |
| [Export and import](docs/loaf/transfer.md) | Full Debian deployment recovery and model-only archives |
| [Upgrade](docs/loaf/upgrade.md) | New releases of each installation channel and of the terminal server, and the old deployment names |
| [Terminal server setup](docs/loaf/terminal-server.md) | Optional per-user Open Terminal workspaces, credentials and acceptance checks |
| [Host integrations](docs/loaf/integrations.md) | Run loaf as a systemd service |
| [MCPO tool server](docs/loaf/mcpo.md) | Prepare and transfer pinned npm and Python tools for Open WebUI |
| [Web search](docs/loaf/web-search.md) | Optional keyless SearXNG backend for Open WebUI web search |
| [Research](docs/luntu/research.md) | MS-SWIFT training and evaluation in the web UI, export of checkpoints as chat models and their measurement through Ollama |
| [Lotse](docs/lotse/README.md) | Lotse's training modules and backends: its own guides, specification, records and reports |
| [Lotse in Luntu](docs/proposals/lotse-in-luntu.md) | Where Lotse's training modules sit in Luntu's workflow and the backend choice, with the reasons behind requirements section 9.5 |
| [Next milestone](docs/proposals/next-milestone.md) | Merge checklist for loaf 0.18.0 and milestone K1, knowledge you can measure on your own data, for the author's review |
| [Insight](docs/loaf/insight.md) | OpenLIT and the telemetry collector for chat traces |
| [Troubleshooting](docs/loaf/troubleshooting.md) | GPU access, imports and deployment failures |
| [CLI reference](docs/loaf/cli-help.md) | Every command and its options, the one place that explains them |
| [Architecture](docs/loaf/architecture.md) | Overview of the launcher, serving, networks, chat tools, insight, research, storage and transfer |
| [Images and licenses](docs/loaf/images.md) | The upstream base images, what loaf patches in them with links to the sources, what it builds itself, and how licenses travel with the images |
| [Threat model](docs/loaf/threat-model.md) | What a deployment protects on a local network and on one host, what each service reaches, open risks and what "offline" means |
| [Requirements](docs/specification/requirements.md) | Hierarchical requirements specification: the binding design decisions |
| [Verification guide](docs/specification/testing.md) | Unit, Docker and GPU checks, compact images and release handoff |
| [Test run record](docs/records/testing.md) | Automated `loaf test --badges` results |
| [Releases](docs/loaf/releases.md) | Version tags, GitHub and Gitea drafts, and release assets |
| [Commercial use](docs/loaf/commercial-use.md) | Internal production use and checks before redistributing to customers |
| [Development workflow](docs/specification/development.md) | Development and independent verification process |
| [Development record](docs/records/development.md) | Dated implementation milestones |
| [Release Record](docs/records/releases.md) | Release records with explanations |
| [Verification record](docs/records/verification.md) | Verification scope, findings and follow-up checks |
| [Security record](docs/records/security.md) | Critical vulnerabilities that no update fixes, per scan |
| [Problems](docs/issues/issues.md) | Active issues |
| [CLI and UI feature parity](docs/issues/cli-ui-feature-parity.md) | Comparison of loaf CLI and Luntu UI workflows and their gaps |
| [Upstream dependencies](docs/issues/dependencies.md) | Docker and image behavior that can break, with likelihood and impact |
| [Assessment of Quality](docs/records/quality-assurance.md) | Active issues |
| [Resolutions](docs/issues/resolutions.md) | Decisions for active issues |
| [To-do](docs/specification/todo.md) | Features planned for the current development cycle |

## Proposals

Where Local AI Ferry may go next, and what became of earlier ideas. If you would like to help with an open one,
[get in touch first](CONTRIBUTING.md).

**Open**

| Proposal | What it is about |
| --- | --- |
| [New image pins after an upgrade](docs/proposals/image-pin-upgrade.md) | How Luntu and loaf tell that an upgrade brought new image pins, the notice after sign-in, the hints on the Images page and the build precheck |
| [Advanced training](docs/proposals/advanced-training.md) | Teach a model your own knowledge base and show that it beats plain retrieval |
| [Lotse in loaf](docs/proposals/lotse-monorepo.md) | Plan to move Lotse's source and history into loaf in place of the vendored copy; its docs are in `docs/lotse/` since v0.18.0 and its repository is archived |
| [Test selection](docs/proposals/test-selection.md) | Tests in semantic groups, a 0.5 s baseline, optional parts instead of the `RUN_*_TESTS` switches, and runtime limits for `loaf test` |
| [Test images](docs/proposals/test-images.md) | `loaf test` builds the images of the selected tests before their suites, so that no build counts as test runtime, and which test images stay between runs |
| [Fast end-to-end tests](docs/proposals/fast-e2e-tests.md) | Power-loss resets at the named on-disk states of import and export, run in parallel, and a small default and a full release profile for the power-loss and browser tests |
| [Knowledge base](docs/proposals/knowledge-base.md) | A knowledge base that Luntu builds from your datasets and Open WebUI searches in chat, the retrieval baseline for training, and which documents go to training or to the knowledge base |
| [Agent settings](docs/proposals/done/open-webui-agent-settings.md) | Agent-capable Open WebUI defaults for local models |
| [Research author test](docs/proposals/done/llm-research/author-test.md) | The research path walked step by step on a GPU host, with a results table |

**Implemented**

| Proposal | What it brought |
| --- | --- |
| [Luntu and the research platform](docs/proposals/done/llm-research/README.md) | Training, evaluation and export of models in the web UI |
| [Encrypted secrets](docs/proposals/done/secret-encryption.md) | Secrets encrypted with the administrator's password; its specification wording awaits approval |
| [Exports by purpose](docs/proposals/done/export-purposes.md) | One dialog for export and import: Transfer, Local data or Full backup, with a saved or entered password |
| [Improvements](docs/proposals/done/improvements.md) | Checked installer cache and power-loss runs, after the threat model, socket proxies, failure tests and type checks |
| [Insight](docs/proposals/done/llm-insight.md) | Dashboards for chat traces, and the decisions behind them |
| [Web search](docs/proposals/done/web-search-engine.md) | Keyless SearXNG search for Open WebUI |
| [AMD GPUs](docs/proposals/done/amd-gpu-support.md) | ROCm on native Debian and WSL2, ⚠️ not yet tested on AMD hardware |

**Rejected:** the [login service](docs/proposals/rejected/login-service.md), a shared sign-in that has been retired.
