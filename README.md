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
  <sub><b>Stats:</b> ~139k lines of code — 107k Python (59k source, 48k tests) · 22k web · 2k shell · 7k config — and 27k lines of docs</sub>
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
> The preferred install channel is the Debian package, then the source checkout with its Python virtualenv, then the
> standalone executable.

The **[quick start guide](docs/loaf/quick-start.md)** walks through every step, for the CLI and for Luntu, the web UI,
on each install channel: prerequisites, install, setup, first run, a test chat and the export, plus optional steps for
CPU serving, models, the chat terminal, LAN access and training.

| Channel | Use it for | Details |
| --- | --- | --- |
| Debian package | The system deployment on Debian 12 or 13, settings in `/etc/loaf` | [Debian package](docs/loaf/installation.md#debian-package) |
| Source checkout | Development; the launcher runs from `data/.venv` | [Source checkout](docs/loaf/installation.md#source-checkout) |
| Standalone executable | A portable deployment folder; brings its own Python | [Standalone executable](docs/loaf/installation.md#standalone-executable) |

After installation and `loaf setup`, the CLI path on a connected host is:

```bash
loaf build
loaf download
loaf run offline
loaf export
```

Open WebUI answers at **http://localhost:3000** and Luntu at **http://localhost:3002/luntu/**. Add `--cpu` to
`loaf run` on a host without NVIDIA GPU access. For a copied export, follow the
[import guide](docs/loaf/transfer.md#debian-import) or the
[disconnected installation](docs/loaf/installation.md#disconnected-debian-installation).

[If a command fails](docs/loaf/quick-start.md#if-a-command-fails) · [Debian host setup](docs/loaf/debian.md) ·
[WSL2 setup](docs/loaf/debian.md#debian-in-wsl2) · [System requirements](docs/loaf/system-requirements.md)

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

Each topic is explained in one guide; the others link to it. The folders under `docs/`:

| Folder | Holds | Audience |
| --- | --- | --- |
| `loaf/`, `luntu/` | The user guides of loaf and of Luntu; every install channel carries them with the requirements and the verification guide, and `loaf docs` shows them | users and operators |
| `specification/` | Requirements, development and verification process, the to-do of the current cycle | contributors |
| `issues/` | Developer findings, the author's decisions and the upstream dependency inventory | contributors |
| `records/` | Dated history: development, verification, test runs, releases and security; older entries in `archive.tar.gz` | contributors |
| `proposals/` | Designs: open ones at the top, implemented ones in `done/`, rejected ones in `rejected/` | contributors |
| `lotse/` | Lotse's own guides, specification, records and reports | Lotse contributors |
| `examples/`, `badges/` | Example model lists, functions and MCPO definitions; the test badges | guides and this README |

**Start here**

| Guide | What you will find |
| --- | --- |
| [Quick start](docs/loaf/quick-start.md) | Step by step for the CLI and for Luntu on each install channel, optional steps and first aid |
| [Installation](docs/loaf/installation.md) | Source checkout, standalone executable, Debian package and disconnected installation in detail |
| [System requirements](docs/loaf/system-requirements.md) | Disk, memory and GPU needs: default deployment, each optional part, everything enabled |
| [Debian](docs/loaf/debian.md) | Host preparation: NVIDIA driver, Docker, Docker access and WSL2 |
| [Upgrade](docs/loaf/upgrade.md) | New releases of each installation channel and of the terminal server, and the old deployment names |

**Use and operate**

| Guide | What you will find |
| --- | --- |
| [Serving and model selection](docs/loaf/launcher.md) | Model selection, serving modes, CPU and AMD serving, namespaces and failure handling |
| [Models](docs/loaf/models.md) | Example chat and research model lists for 6 to 80 GB of VRAM, sizes and capacity planning |
| [Configuration](docs/loaf/configuration.md) | Settings layers, secrets and their encryption, Ollama images, deployment networking and storage |
| [Open WebUI](docs/loaf/open-webui.md) | Sign-in, model settings, image features, functions, remote access and desktop and editor integrations |
| [Local network access](docs/loaf/local-network.md) | Publish Open WebUI on Debian or WSL2 and return to loopback access |
| [Export and import](docs/loaf/transfer.md) | Backups in Luntu and the CLI, encrypted exports, Debian import and model-only transfers |
| [Terminal server setup](docs/loaf/terminal-server.md) | Optional per-user Open Terminal workspaces, packages in chat, credentials and acceptance checks |
| [MCPO tool server](docs/loaf/mcpo.md) | Prepare and transfer pinned npm and Python tools for Open WebUI |
| [Web search](docs/loaf/web-search.md) | Optional keyless SearXNG backend for Open WebUI web search |
| [Insight](docs/loaf/insight.md) | OpenLIT and the telemetry collector for chat traces |
| [Host integrations](docs/loaf/integrations.md) | Run loaf as a systemd service, and Kilo Code for VS Code |
| [Troubleshooting](docs/loaf/troubleshooting.md) | GPU access, imports, terminals, accounts and deployment failures |

**Research and training**

| Guide | What you will find |
| --- | --- |
| [Research](docs/luntu/research.md) | Luntu, MS-SWIFT training and evaluation in the web UI, export of checkpoints as chat models and their measurement through Ollama |
| [Lotse](docs/lotse/README.md) | Lotse's training modules and backends: its own guides, specification, records and reports |

**Reference**

| Guide | What you will find |
| --- | --- |
| [CLI reference](docs/loaf/cli-help.md) | Every command and its options, the one place that explains them |
| [Architecture](docs/loaf/architecture.md) | Overview of the launcher, serving, networks, chat tools, insight, research, storage and transfer |
| [Images and licenses](docs/loaf/images.md) | The upstream base images, what loaf patches in them with links to the sources, what it builds itself, and how licenses travel with the images |
| [Threat model](docs/loaf/threat-model.md) | What a deployment protects on a local network and on one host, what each service reaches, open risks and what "offline" means |
| [Commercial use](docs/loaf/commercial-use.md) | Internal production use and checks before redistributing to customers |
| [Releases](docs/loaf/releases.md) | Make a release: version tags, GitHub and Gitea drafts, signatures and release assets |

**Specification and process**

| Document | What you will find |
| --- | --- |
| [Requirements](docs/specification/requirements.md) | Hierarchical requirements specification: the binding design decisions |
| [Development workflow](docs/specification/development.md) | Development and independent verification process |
| [Verification guide](docs/specification/testing.md) | Unit, Docker and GPU checks, compact images and release handoff |
| [To-do](docs/specification/todo.md) | Features planned for the current development cycle |

**Issues and records**

| Document | What you will find |
| --- | --- |
| [Problems](docs/issues/issues.md) | Developer findings to resolve: problems, deferred items, static analysis warnings and the complexity audit |
| [Resolutions](docs/issues/resolutions.md) | The author's decisions on the findings |
| [CLI and UI feature parity](docs/issues/cli-ui-feature-parity.md) | Comparison of loaf CLI and Luntu UI workflows and their gaps |
| [Upstream dependencies](docs/issues/dependencies.md) | Docker and image behavior that can break, with likelihood and impact |
| [Quality and assurance](docs/records/quality-assurance.md) | Quality assessment of 2026-12-03 and the assurance work it asks for before a stable release |
| [Development record](docs/records/development.md) | Dated implementation milestones |
| [Verification record](docs/records/verification.md) | Verification scope, findings and follow-up checks |
| [Test run record](docs/records/testing.md) | Automated `loaf test --badges` results |
| [Release record](docs/records/releases.md) | Release records with explanations |
| [Security record](docs/records/security.md) | Critical vulnerabilities that no update fixes, per scan |

## Proposals

Where Local AI Ferry may go next, and what became of earlier ideas. If you would like to help with an open one,
[get in touch first](CONTRIBUTING.md).

**Open**

| Proposal | What it is about |
| --- | --- |
| [Knowledge base](docs/proposals/knowledge-base.md) | A knowledge base that Luntu builds from your datasets and Open WebUI searches in chat, the retrieval baseline for training, and which documents go to training or to the knowledge base |
| [Maintainability and resilience](docs/proposals/maintainability-and-resilience.md) | Release gates, the cli/transfer split, archive format policy and operation checks that lift the low v0.18.0 review scores |
| [Next milestone](docs/proposals/next-milestone.md) | Merge checklist for loaf 0.18.0 and milestone K1, knowledge you can measure on your own data, for the author's review |
| [Advanced training](docs/proposals/advanced-training.md) | Teach a model your own knowledge base and show that it beats plain retrieval |
| [Lotse in loaf](docs/proposals/lotse-monorepo.md) | Plan to move Lotse's source and history into loaf in place of the vendored copy; its docs are in `docs/lotse/` since v0.18.0 and its repository is archived |
| [Agent settings](docs/proposals/open-webui-agent-settings.md) | Agent-capable Open WebUI defaults for local models |
| [Research author test](docs/proposals/done/llm-research/author-test.md) | The research path walked step by step on a GPU host, with a results table |

**Implemented**

| Proposal | What it brought |
| --- | --- |
| [New image pins after an upgrade](docs/proposals/done/image-pin-upgrade.md) | How Luntu and loaf tell that an upgrade brought new image pins, the notice after sign-in, the hints on the Images page and the build precheck |
| [Test images](docs/proposals/done/test-images.md) | `loaf test` builds the images of the selected tests before their suites, so that no build counts as test runtime, and which test images stay between runs |
| [Fast end-to-end tests](docs/proposals/done/fast-e2e-tests.md) | Power-loss resets at the named on-disk states of import and export, run in parallel, and a small default and a full release profile for the power-loss and browser tests |
| [Test selection](docs/proposals/done/test-selection.md) | Tests in semantic groups, a 0.5 s baseline, optional parts instead of the `RUN_*_TESTS` switches, and runtime limits for `loaf test` |
| [Lotse in Luntu](docs/proposals/done/lotse-in-luntu.md) | Where Lotse's training modules sit in Luntu's workflow and the backend choice, with the reasons behind requirements section 9.5 |
| [Luntu and the research platform](docs/proposals/done/llm-research/README.md) | Training, evaluation and export of models in the web UI |
| [Encrypted secrets](docs/proposals/done/secret-encryption.md) | Secrets encrypted with the administrator's password; its specification wording awaits approval |
| [Exports by purpose](docs/proposals/done/export-purposes.md) | One dialog for export and import: Transfer, Local data or Full backup, with a saved or entered password |
| [Improvements](docs/proposals/done/improvements.md) | Checked installer cache and power-loss runs, after the threat model, socket proxies, failure tests and type checks |
| [Insight](docs/proposals/done/llm-insight.md) | Dashboards for chat traces, and the decisions behind them |
| [Web search](docs/proposals/done/web-search-engine.md) | Keyless SearXNG search for Open WebUI |
| [AMD GPUs](docs/proposals/done/amd-gpu-support.md) | ROCm on native Debian and WSL2, ⚠️ not yet tested on AMD hardware |

**Rejected:** the [login service](docs/proposals/rejected/login-service.md), a shared sign-in that has been retired.
