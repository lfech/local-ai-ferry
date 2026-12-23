<p align="center">
  <img src="docs/luntu-logo.svg" alt="Luntu logo" width="112" height="112">
</p>

<h1 align="center">Local AI Ferry <sub><sub><sup><sub><sup><a href="https://www.youtube.com/watch?v=H-TDFJtJO5g">Video Demo</a></sup></sub></sub></sup></h1>

<p align="center">
  This is software not production-ready - use for testing only · <a href="#development-disclosure">AI and Development Disclosure</a> - Read before use
</p>

<p align="center">
  <sup>
    To fix: the Video Demo needs to show the real Open WebUI logo per their license. Unlisted video for now.
  </sup>
</p>

<div align="center">

[![CLI baseline · 2026-12-22 01:07 — 1184/1184 passed](docs/badges/cli.svg)](docs/records/testing.md#2026-12-22-010755-0100--test-badge-run)
[![GPU/CPU inference · 2026-12-21 18:52 — 12/12 passed](docs/badges/inference.svg)](docs/records/testing.md#2026-12-21-185228-0100--test-badge-run)
[![Core services · 2026-12-21 18:52 — 43/43 passed](docs/badges/core.svg)](docs/records/testing.md#2026-12-21-185228-0100--test-badge-run)<br>
[![Optional services · 2026-12-21 18:52 — 12/12 passed](docs/badges/optional.svg)](docs/records/testing.md#2026-12-21-185228-0100--test-badge-run)
[![Research · 2026-12-21 18:52 — 12/12 passed](docs/badges/research.svg)](docs/records/testing.md#2026-12-21-185228-0100--test-badge-run)
[![Browser Workflow · 2026-12-21 18:52 — 6/6 passed](docs/badges/browser.svg)](docs/records/testing.md#2026-12-21-185228-0100--test-badge-run)

</div>

<p align="center">
  <sub><b>Stats:</b> ~89k lines of code — 74k Python (40k source, 34k tests) · 11k web · 2k shell · 2k config — and 17k lines of docs</sub>
</p>

Local AI Ferry prepares and runs local AI deployments and transfers them to
offline or air-gapped machines (web-connected usage is also supported).
Its `loaf` CLI runs Ollama and Open WebUI with Docker Compose on Debian or
Debian in WSL2. It uses NVIDIA acceleration by default and also supports CPU
inference and [AMD ROCm](docs/launcher.md#serve-on-amd-gpus).

NVIDIA training, evaluation, publish to chat and chat works.

> ⚠️ **AMD ROCm serving is experimental and not yet tested on AMD hardware.**\
> In case you want to try that, please reach out to me via PM or my git(hub)
> provided mail address - at my home, I do sadly not have an AMD graphics card.

Prepare a deployment on a connected machine with the [Quick Setup](#quick-setup),
then move it with `loaf export` and import the export folder on the offline
host.

[Export and import](docs/transfer.md#debian-import)

## Quick Setup

> ℹ️ Always use releases. Never use the main branch's head. It might be very buggy.\
> The preferred install method should be the debian system package, otherwise python venv,
> otherwise standalone binary.

On Debian amd64, the release executable includes Python and the deployment
files. On Debian 12 or 13, the Debian package installs `loaf` as a system
application instead.
Run `loaf setup` to prepare the default configuration. For a copied export,
follow the [import guide](docs/transfer.md#debian-import).

[Debian package](docs/installation.md#debian-package) ·
[Download and bootstrap](docs/installation.md#standalone-executable)

### Setup from source

Prepare a connected Debian host with Python 3.10 or newer. The deployment
needs Docker Engine, Compose 2.26.1 or newer, and Buildx. On Debian 12 or 13,
setup can install Docker as described below. For GPU inference, install NVIDIA
driver 550 or newer on the serving host for the shipped CUDA 12 build, or
driver 580 or newer to
[select the CUDA 13 build](docs/configuration.md#select-an-ollama-build-recipe).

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
[LAN setup for Debian and WSL2](docs/local-network.md).

Once the test succeeds, create the transfer archive.

```bash
loaf export
```

Export saves a folder in `data/exports/` and prints the command that resumes
serving.

[Debian host setup](docs/debian.md) · [WSL2 setup](docs/debian.md#debian-in-wsl2) ·
[Setup parts](docs/cli-help.md#setup) · [Debian setup](docs/debian.md#install-the-loaf-command) ·
[Terminal server setup](docs/terminal-server.md#enable-and-connect) ·
[CPU serving](docs/launcher.md#serve-on-cpu) · [Model selection](docs/launcher.md#select-models) ·
[Local configuration](docs/configuration.md#project-configuration) ·
[WebUI settings](docs/open-webui.md#webui-settings) · [What an export holds](docs/transfer.md) ·
[export options](docs/cli-help.md#export)

### If a command fails

Fix the reported issue and retry the command that failed. Docker and Ollama
can reuse completed layers and model files.
Use `loaf -v run offline` to include the exact Compose commands in the output.

| Failure | Where to check |
| --- | --- |
| Docker socket or Compose error | Check `docker version` and `docker compose version`. [Docker access](docs/debian.md#docker-access) |
| Python, toolkit, or build error | Check the host prerequisites and Buildx. [Debian host setup](docs/debian.md) |
| Model download or export fails | Check network access and the selected model INI. [Model troubleshooting](docs/troubleshooting.md#downloads-and-selection-files) |
| Offline services fail to start | Run `loaf status`. Check [GPU access](docs/troubleshooting.md#gpu-access) and [import logs](docs/troubleshooting.md#imports-and-startup). |
| WebUI is unreachable | Use the printed address and check the configured port. [Browser connection](docs/open-webui.md#browser-connection) |

Use the [disconnected installation guide](docs/installation.md#disconnected-debian-installation)
when starting from a prepared archive.

## Commands and shared model store

`loaf --help` lists the commands and `loaf COMMAND --help` their options. The
[command reference](docs/cli-help.md) explains every command and option.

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

[Failure handling](docs/launcher.md#failure-and-concurrency-behavior) ·
[Separate namespaces](docs/launcher.md#run-a-separate-namespace)

## Choose models and context

The default selection is IBM's Granite 4.0 H 350M in Q4_K_M, a 223 MB chat
model that can call tools.

**Context matters:** the server defaults to **16384 tokens**, and the Qwen3
examples need an explicit `num_ctx`.

[Model selection](docs/launcher.md#select-models) ·
[Example lists for 6, 8 and 16 GB of VRAM](docs/models.md) ·
[WebUI settings](docs/open-webui.md#webui-settings)

## Data, stopping and transfer

The [storage table](docs/configuration.md#services-and-storage) lists the
volumes with the models, the Open WebUI accounts and chats and the terminal
user folders. `loaf stop` stops the deployment, and `loaf docker` lists or
removes its Docker resources. To move computers, export and import the
deployment as [the transfer guide](docs/transfer.md#debian-import) describes.

[Offline behavior](docs/configuration.md#networking-and-offline-operation)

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

For help with an existing deployment, see the [troubleshooting guide](docs/troubleshooting.md).
See [Contributing](CONTRIBUTING.md) for bug reports and changes, and the
[security policy](SECURITY.md) for vulnerability reports.

The Local AI Ferry source is distributed under the BSD 3-Clause license.
Third-party components carry their own license terms.

[Project license](LICENSE.txt) · [Third-party notices](THIRD_PARTY_NOTICES.txt) ·
[Standalone license](docs/releases.md#standalone-license) · [Commercial use](docs/commercial-use.md)

## Badges refresh

Run `loaf test -v --badges` to refresh the badges whose suites run.

[Test groups and GitHub Actions](docs/specification/testing.md#readme-test-badges)

## Guides

| Guide | What you will find |
| --- | --- |
| [Installation](docs/installation.md) | Source checkout, standalone executable, Debian package and disconnected installation |
| [System requirements](docs/system-requirements.md) | Disk, memory and GPU needs: default deployment, each optional part, everything enabled |
| [Debian](docs/debian.md) | Host preparation: NVIDIA driver, Docker, Docker access and WSL2 |
| [Serving and model selection](docs/launcher.md) | Model selection, serving modes, containers, namespaces and failure handling |
| [Models](docs/models.md) | 16 GB VRAM/8 GB VRAM specifiers, sizes and resource guidance |
| [Configuration](docs/configuration.md) | Settings layers, secrets and their encryption, Ollama images, deployment networking and storage |
| [Open WebUI](docs/open-webui.md) | Sign-in, model settings, functions, browser access and desktop and editor integrations |
| [Local network access](docs/local-network.md) | Publish Open WebUI on Debian or WSL2 and return to loopback access |
| [Export and import](docs/transfer.md) | Full Debian deployment recovery and model-only archives |
| [Upgrade](docs/upgrade.md) | New releases of each installation channel and of the terminal server, and the old deployment names |
| [Terminal server setup](docs/terminal-server.md) | Optional per-user Open Terminal workspaces, credentials and acceptance checks |
| [Host integrations](docs/integrations.md) | Run loaf as a systemd service |
| [MCPO tool server](docs/mcpo.md) | Prepare and transfer pinned npm and Python tools for Open WebUI |
| [Web search](docs/web-search.md) | Optional keyless SearXNG backend for Open WebUI web search |
| [Research](docs/research.md) | MS-SWIFT training and evaluation in the web UI, export of checkpoints as chat models and their measurement through Ollama |
| [Insight](docs/insight.md) | OpenLIT and the telemetry collector for chat traces |
| [Troubleshooting](docs/troubleshooting.md) | GPU access, imports and deployment failures |
| [CLI reference](docs/cli-help.md) | Every command and its options, the one place that explains them |
| [Architecture](docs/architecture.md) | Overview of the launcher, serving, networks, chat tools, insight, research, storage and transfer |
| [Requirements](docs/specification/requirements.md) | Hierarchical requirements specification: the binding design decisions |
| [Verification guide](docs/specification/testing.md) | Unit, Docker and GPU checks, compact images and release handoff |
| [Test run record](docs/records/testing.md) | Automated `loaf test --badges` results |
| [Releases](docs/releases.md) | Version tags, GitHub and Gitea drafts, and release assets |
| [Commercial use](docs/commercial-use.md) | Internal production use and checks before redistributing to customers |
| [Development workflow](docs/specification/development.md) | Development and independent verification process |
| [Development record](docs/records/development.md) | Dated implementation milestones |
| [Release Record](docs/records/releases.md) | Release records with explanations |
| [Verification record](docs/records/verification.md) | Verification scope, findings and follow-up checks |
| [Problems](docs/issues/issues.md) | Active issues |
| [CLI and UI feature parity](docs/issues/cli-ui-feature-parity.md) | Comparison of loaf CLI and Luntu UI workflows and their gaps |
| [Upstream dependencies](docs/issues/dependencies.md) | Docker and image behavior that can break, with likelihood and impact |
| [Assessment of Quality](docs/records/quality-assurance.md) | Active issues |
| [Resolutions](docs/issues/resolutions.md) | Decisions for active issues |
| [To-do](docs/specification/todo.md) | Features planned for the current development cycle |

## Proposals

| Proposal | Status | What you will find |
| --- | --- | --- |
| [Encrypted secrets](docs/proposals/secret-encryption.md) | Implemented; specification wording pending approval | Design and limits of the encryption of secrets with the administrator's password |
| [Web search proposal](docs/proposals/done/web-search-engine.md) | Done | Implemented keyless SearXNG backend for Open WebUI |
| [Live model research and insight](docs/proposals/done/llm-insight.md) | Done | Summary of the research workbench and the insight dashboards: decisions, evidence, gates and open items |
| [AMD GPU proposal](docs/proposals/done/amd-gpu-support.md) | Partly implemented | ROCm and ROCDXG acceleration for native Debian and WSL2; implemented, ⚠️ untested on AMD hardware |
| [LLM research hub](docs/proposals/llm-research/README.md) | Hub | Entry point for the LLM research proposals and evaluations: reading order, status, evidence marks, glossary and open author decisions |
| [Research and adaptation platform](docs/proposals/llm-research/platform.md) | In force | MS-SWIFT research with export to Ollama: goal, services, roles, volumes, requirement areas and roadmap; M0 and M1 implemented, M1 author test pending |
| [Luntu research UI](docs/proposals/llm-research/luntu.md) | In progress | Evaluation of Luntu, the research UI that replaces the MS-SWIFT web UI, and its first version (M0): scope, user interface, frontend stack, author decisions and implementation contract |
| [LLM research implementation to-do](docs/proposals/llm-research/todo.md) | In progress | Milestones M0 and M1 and phases P0 to P4 with their checks; later milestones awaiting approval |
| [Luntu development state](docs/proposals/llm-research/devstate.md) | In progress | Where the stopped Luntu M0 work stands, the failing tests and the next steps |
| [LLM research author test](docs/proposals/llm-research/author-test.md) | Pending | Step-by-step M1 author test on the GPU host with expected results and a results table |
| [Knowledge-base training evaluation](docs/proposals/llm-research/knowledge.md) | Pending decision | Evaluation of continued pre-training, SFT data generation and Open WebUI knowledge bases for an offline engineering knowledge base, with gaps and decisions for the author |
| [Knowledge-base training pilot to-do](docs/proposals/llm-research/pilot.md) | Pending decision | Step-by-step pilot for the knowledge-base evaluation: the toolset in use, each step's tools, effort, compute and disk |
| [Agent settings proposal](docs/proposals/done/open-webui-agent-settings.md) | Proposed | Proposed agent-capable Open WebUI defaults for local models |
| [Login service proposal](docs/proposals/rejected/login-service.md) | Rejected | Historical design of the retired shared sign-in service |
