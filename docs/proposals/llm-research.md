# Proposal: LLM research with MS-SWIFT

**Status:** M0 implemented on `llm-research`; M1 proposed · **Revised:** 2026-12-12 ·
[Implementation to-do](llm-research-todo.md) ·
[Requirements](../specification/requirements.md#9-research) · [Architecture](../architecture.md#research-with-ms-swift) ·
[Research guide](../research.md)

## 1. Goal

Users chat with Ollama models in Open WebUI, while a researcher trains, evaluates and measures research models in
the MS-SWIFT web UI. Loaf packages and runs MS-SWIFT, and adds one feature of its own: `loaf research export`, which
turns a finished MS-SWIFT checkpoint into an Ollama chat model for Open WebUI. Research is optional: a serving-only
deployment carries none of it.

Both workflows can run at the same time. Chat and training compete for the GPU, so in practice heavy training is
scheduled serially to chat use; loaf does not divide the GPU between them.

## 2. Services and how they work

```mermaid
flowchart LR
  subgraph serving[Serving profile: offline or online]
    WEBUI[Open WebUI] --> OLLAMA[Ollama]
    WEBUI -.-> TOOLS[Optional: terminal server, MCPO, SearXNG]
  end
  subgraph research[Research profile, optional]
    GATE[research-ui-gate: sign-in on loopback] --> SWUI[MS-SWIFT web UI: train, evaluate, measure]
  end
  subgraph worker[Disposable worker, no network]
    EXPORT[loaf research export: merge, GGUF, quantize]
  end
  subgraph insight[Insight profile, optional]
    COLL[Telemetry collector] --> OPENLIT[OpenLIT]
  end
  SWUI -->|checkpoint in ui/| EXPORT
  EXPORT -->|import| OLLAMA
  SWUI -->|eval_url over an internal network| OLLAMA
  GPU{{GPU: shared, used serially}} -.- OLLAMA
  GPU -.- SWUI
  CLI[loaf CLI] --> serving
  CLI --> worker
  CLI --> research
  WEBUI -. chat traces .-> COLL
```

Workflow 1 is chat: Open WebUI asks Ollama. Workflow 2 is research: the researcher trains and evaluates in the
MS-SWIFT web UI, the administrator exports a chosen checkpoint with `loaf research export CHECKPOINT --as CHAT`, and
the researcher measures the exported chat model with the same MS-SWIFT evaluation through Ollama. Quantization changes
the model, so this second measurement is what a release decision rests on.

## 3. Roles and what they manage

```mermaid
flowchart LR
  ADMIN[Loaf administrator: host account with Docker access] -->|loaf CLI| DEP[Deployment, models.ini, datasets, backups, keys]
  ADMIN -->|loaf research export| EXP[Chat models from checkpoints]
  ADMIN -->|first sign-up, then creates accounts| WADM[Open WebUI administrator]
  ADMIN -->|loaf setup insight-key| OADM[OpenLIT administrator]
  ADMIN -->|loaf research ui-account| RES[Researcher: web UI operator]
  RES -->|train, evaluate, measure in ui/| SWUI[MS-SWIFT web UI]
  RES -.->|names a checkpoint and its scores| ADMIN
  WADM -->|accounts, settings, grants access to measured models| WEBUI[Open WebUI]
  USER[Open WebUI user] -->|own chats with released chat models| WEBUI
  OADM -->|raw traces| OPENLIT[OpenLIT]
```

Each application keeps its own accounts, which the loaf administrator manages by hand. A researcher is a trusted
operator of one shared UI process; releasing a model takes the loaf administrator and the Open WebUI administrator.

## 4. Volumes and where they are used

```mermaid
flowchart LR
  OLL[(ollama: GGUF chat models)] --- O1[Ollama serving]
  OLL --- O2[Model import and research export]
  WUI[(open-webui: accounts, chats, settings)] --- W1[Open WebUI]
  WUI -. read-only .- W2[Terminal server]
  TU[(terminal-users: workspaces)] --- T1[Terminal server chat containers]
  MC[(mcpo: tool definitions and state)] --- M1[MCPO]
  MC -. read-only .- W1
  RM[(research-models: safetensors)] -. read-only .- O2
  RM -. read-only .- R2[MS-SWIFT web UI]
  DS["config/research/datasets (host folder)"] -. read-only copy .- R2
  RT[(research-training)] -->|ui/: checkpoints, evaluations| R2
  RT -. ui/ read-only, exports/ written .- O2
  ACC["config/research-ui.accounts (host file)"] -. read-only .- G1[research-ui-gate]
  CH[(openlit-clickhouse, openlit-data)] --- L1[OpenLIT]
```

Each volume name is prefixed with the namespace, such as `loaf-ollama`. Backups select volumes by archive type; the
UI accounts file is not backed up. [Archive types](../transfer.md#select-archive-types)

## 5. Requirements

Each requirement is one testable statement. **Gap** marks one that M0 does not meet yet. Ollama stays a stock
image: loaf configures it, never wraps or patches it.

### Serving

| ID | Requirement |
| --- | --- |
| S1 | Ollama is the only chat engine; Open WebUI reaches no other model server. |
| S2 | A deployment without research enabled builds and runs no research image or service. |
| S3 | No research action stops or restarts chat serving. **Gap:** the export's import stops serving. |
| S4 | Chat and research can run at the same time; loaf does not divide the GPU, and contention is accepted. |

### Models

| ID | Requirement |
| --- | --- |
| M1 | Chat models are GGUF in the Ollama volume; research models are safetensors in the research-models volume. |
| M2 | Every `models.ini` entry has exactly one source, pinned to a full commit or a local path; loaf never downloads an unpinned model. |
| M3 | A research import records source, revision and each file's SHA-256, and imports offline. |

### MS-SWIFT web UI: training and measurement

| ID | Requirement |
| --- | --- |
| U1 | The web UI is optional (`[research.ui] enabled = true, manual, false`), offline, and writes only `ui/` of the training volume. |
| U2 | Only `research-ui-gate` reaches the UI; the gate listens on loopback and admits accounts from `loaf research ui-account`; nobody self-registers. |
| U3 | Every UI account is a trusted operator: it shares one UI process that can run arbitrary commands. |
| U4 | Training, evaluation and measurement happen in MS-SWIFT; loaf adds no training or evaluation commands. **Gap:** M0 ships `loaf research train`, `evaluate` and `compare`. |
| U5 | The UI's evaluation works offline: the image carries a pinned EvalScope, and evaluation sets come from the dataset folder or packaged benchmarks. **Gap:** EvalScope is not installed, so the Eval tab fails. |
| U6 | The UI measures an exported chat model through `eval_url` at the stock Ollama, over an internal network without a route out. Ollama's API is unauthenticated, so UI operators can also manage chat models (U3). **Gap:** the UI has no route to Ollama. |
| U7 | A running UI job survives a restart of chat serving. **Gap:** stopping or restarting serving stops the UI. |

### Export to Open WebUI

| ID | Requirement |
| --- | --- |
| E1 | `loaf research export CHECKPOINT --as NAME` accepts an MS-SWIFT checkpoint folder below `ui/`, LoRA or full-parameter. **Gap:** M0 accepts only `loaf research train` runs. |
| E2 | The checkpoint's base model must be a research model of the store; the GGUF is built from its own safetensors merged with the adapter, never from a separate GGUF. |
| E3 | The export runs in a disposable, network-disabled container that reads `ui/` read-only and writes only its export folder. |
| E4 | The export imports the GGUF into Ollama under `NAME` and never replaces an existing chat model. |
| E5 | The export writes a manifest with the checkpoint's `args.json`, base model, file hashes, quantization, tool versions and the GGUF SHA-256. |

### Release

| ID | Requirement |
| --- | --- |
| R1 | An exported chat model stays hidden from Open WebUI users until the Open WebUI administrator grants access. Open WebUI 0.13.4 does this by default; loaf never sets `BYPASS_MODEL_ACCESS_CONTROL`. |
| R2 | Access is granted only after the exported model was measured through Ollama (U6) with the same evaluation as its checkpoint. |
| R3 | The previous chat model stays in Ollama, so rollback is withdrawing access to the new one. |

### Data, accounts, insight and backup

| ID | Requirement |
| --- | --- |
| D1 | Training and evaluation data come only from the dataset folder; chats never become training data without recorded consent. |
| A1 | Open WebUI, OpenLIT and the web UI keep their own accounts, which the loaf administrator manages; accounts are never matched across applications. |
| A2 | Open WebUI users see only their own chats; raw traces stay with the OpenLIT administrator. |
| O1 | OpenLIT shows chat traces only; training curves and evaluation reports stay in MS-SWIFT's `ui/` output. |
| B1 | The `research-models` and `research-training` archive types carry the research stores; UI accounts are recreated after a restore. |

## 6. Roadmap

| Phase | Deliverable | Gate |
| --- | --- | --- |
| M0 | Two model stores, worker, export, compare, gated web UI | Done 2026-12-10: chat, train, evaluate, export, compare, backup and restore passed live offline |
| M1 | Export from UI checkpoints, offline UI evaluation, measurement through Ollama, removal of `train`, `evaluate` and `compare`; close S3, U6 and U7 | A checkpoint trained and evaluated in the UI is exported, measured through Ollama and chatted with in Open WebUI without stopping chat serving |

Later, each in its own proposal: consent-based chat datasets, researcher workspaces, and specialist research (SEAL,
model editing, merging) outside MS-SWIFT.

## 7. Sources

- [MS-SWIFT](https://github.com/modelscope/ms-swift) and its [documentation](https://swift.readthedocs.io/en/latest/);
  `swift eval` arguments checked in the pinned MS-SWIFT 4.6.2
- [EvalScope](https://github.com/modelscope/evalscope)
- [OpenLIT](https://github.com/openlit/openlit)
