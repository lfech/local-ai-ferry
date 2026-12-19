# Proposal: LLM research with Luntu and MS-SWIFT

**Status:** Design in force. Luntu's first version (M0) is in progress; see [Luntu](luntu.md) and the [to-do](todo.md) ·
**Revised:** 2026-12-18 · [Hub](README.md) · [Implementation to-do](todo.md) ·
[Requirements](../../specification/requirements.md#9-research) · [Architecture](../../architecture.md#research-with-ms-swift) ·
[Research guide](../../research.md)

## 1. Goal

Users chat with Ollama models in Open WebUI, while a researcher trains research models in Luntu, the research web UI.
Luntu runs MS-SWIFT training jobs from fixed templates; MS-SWIFT is used only as a command-line tool. Loaf packages
MS-SWIFT and adds two commands of its own: `loaf research export`, which turns a finished checkpoint into an Ollama chat
model for Open WebUI, and `loaf research measure`, which scores that chat model through Ollama with the checkpoint's
dataset and metrics. Research is optional: a serving-only deployment carries none of it.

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
    GATE[research-ui-gate: sign-in on loopback] --> LUNTU[Luntu: projects, datasets, runs, checkpoints]
    LUNTU -->|typed jobs| RUN[luntu-runner: fixed templates] --> TRAIN[MS-SWIFT workers: pt, sft]
  end
  subgraph worker[Disposable workers, no route out]
    EXPORT[loaf research export: merge, GGUF, quantize]
    MEASURE[loaf research measure: EvalScope]
  end
  subgraph insight[Insight profile, optional]
    COLL[Telemetry collector] --> OPENLIT[OpenLIT]
  end
  TRAIN -->|checkpoint in ui/| EXPORT
  EXPORT -->|offline import; serving stops and starts again| OLLAMA
  MEASURE -->|research-llm network| OLLAMA
  GPU{{GPU: shared, used serially}} -.- OLLAMA
  GPU -.- TRAIN
  CLI[loaf CLI] --> serving
  CLI --> worker
  CLI --> research
  WEBUI -. chat traces .-> COLL
```

Workflow 1 is chat: Open WebUI asks Ollama. Workflow 2 is research: the researcher trains in Luntu, whose runs hold out
part of the dataset and evaluate it during training. The loaf administrator exports a chosen checkpoint with
`loaf research export CHECKPOINT --as CHAT` and measures the chat model with `loaf research measure CHAT --dataset FILE`,
the same dataset and metrics, through Ollama. Quantization and the change of runtime change the model, so this second
measurement is what a release decision rests on.

The export registers the GGUF like `loaf model import`: the serving profile stops for the import and starts again
afterwards; Luntu and its jobs keep running (author decision I12, 2026-12-14).

## 3. Roles and what they manage

```mermaid
flowchart LR
  ADMIN[Loaf administrator: host account with Docker access] -->|loaf CLI| DEP[Deployment, models.ini, datasets, exports, keys]
  ADMIN -->|loaf research export, measure| EXP[Chat models from checkpoints, their scores]
  ADMIN -->|first sign-up, then creates accounts| WADM[Open WebUI administrator]
  ADMIN -->|loaf setup insight-key| OADM[OpenLIT administrator]
  ADMIN -->|loaf research ui-account| RES[Researcher: Luntu account]
  RES -->|train, evaluate in Luntu| LUNTU[Luntu: its runner starts MS-SWIFT]
  RES -.->|names a checkpoint and its scores| ADMIN
  WADM -->|accounts, settings, grants access to measured models| WEBUI[Open WebUI]
  USER[Open WebUI user] -->|own chats with released chat models| WEBUI
  OADM -->|raw traces| OPENLIT[OpenLIT]
```

Each application keeps its own accounts, which the loaf administrator manages by hand. A researcher has a Luntu account
of their own and sees only their projects, datasets and runs. Releasing a model takes the loaf administrator and the
Open WebUI administrator.

## 4. Volumes and where they are used

```mermaid
flowchart LR
  MOD[(models: GGUF chat models)] --- O1[Ollama serving]
  MOD --- O2[Model import and research export]
  CHT[(chats: accounts, chats, settings)] --- W1[Open WebUI]
  CHT -. read-only .- W2[Terminal server]
  TER[(terminals: workspaces)] --- T1[Terminal server chat containers]
  TOO[(tools: tool definitions and state)] --- M1[MCPO]
  TOO -. read-only .- W1
  MR[(models-research: safetensors)] -. read-only .- O2
  MR -. read-only .- R2[Luntu and its training workers]
  DS["config/research/datasets (host folder)"] -. read-only copy .- R2
  DS -. read-only .- O3[Research measure]
  MT[(models-training)] -->|ui/: runs, checkpoints| R2
  MT -. ui/ read-only, exports/ written .- O2
  MT -. exports/NAME/measure-*/ written .- O3
  ACC["config/secrets/research-ui-accounts.secret (host file)"] -. read-only .- G1[research-ui-gate]
  TEL[(telemetry, telemetry-dashboard)] --- L1[OpenLIT]
```

Each volume name is prefixed with the namespace, such as `loaf-models`. Exports select volumes by archive type; the
Luntu accounts file is not exported. [Archive types](../../transfer.md#select-archive-types)

## 5. Requirements

The binding wording is the specification's. This section only names the areas and the requirement IDs that hold them;
[requirements §9 Research](../../specification/requirements.md#9-research) has the full text. Ollama stays a stock image:
loaf configures it, never wraps or patches it.

| Area | Summary | Specification |
| --- | --- | --- |
| Serving | Ollama is the only chat engine; without research enabled no research image is built and no research service runs; chat and research can run at the same time, and loaf does not divide the GPU. | [MOD-1](../../specification/requirements.md#6-models), [RES-1, RES-3](../../specification/requirements.md#91-general) |
| Models | Chat models are GGUF in `models`; research models are safetensors in `models-research`; every `models.ini` entry is pinned or local, and a research import records source, revision and file hashes. | [MOD-1 to MOD-6](../../specification/requirements.md#6-models) |
| Luntu | Optional and offline; only the gate reaches Luntu; accounts come from `loaf research ui-account`; a Luntu account runs only typed jobs and sees only its own work; the runner is the only research service with the Docker socket. | [RUI-1 to RUI-14](../../specification/requirements.md#92-luntu), [RES-2](../../specification/requirements.md#91-general) |
| Export | An MS-SWIFT checkpoint below `ui/` (LoRA or full) is converted in a disposable network-less container from its research base model; the GGUF is registered under `NAME`; the manifest records the inputs. | [EXP-1 to EXP-5](../../specification/requirements.md#93-export) |
| Measure | `loaf research measure` scores the served export through Ollama with the checkpoint's dataset and metrics and records the scores with the GGUF SHA-256. | [EXP-7, EXP-8](../../specification/requirements.md#93-export), [RUI-6](../../specification/requirements.md#92-luntu) |
| Release | An exported chat model stays hidden from Open WebUI users until the Open WebUI administrator grants access; access follows a measurement; the previous chat model stays in Ollama for rollback. | [WUI-3](../../specification/requirements.md#54-open-webui), [REL-1, REL-2](../../specification/requirements.md#94-release) |
| Data | Training and evaluation data come only from the dataset folder or the research datasets; chats never become training data without recorded consent. | [REL-3](../../specification/requirements.md#94-release) |
| Accounts | Open WebUI, OpenLIT and Luntu keep their own accounts, managed by the loaf administrator; accounts are never matched across applications; Open WebUI users see only their own chats. | [WUI-1, WUI-2](../../specification/requirements.md#54-open-webui), [RUI-3](../../specification/requirements.md#92-luntu) |
| Archives | `models-research` and `models-training` carry the research stores; Luntu accounts are recreated after an import. | [BAK-4, RUI-3](../../specification/requirements.md#101-archive) |

## 6. Later proposals

Each in its own proposal: consent-based chat datasets, researcher workspaces, and specialist research (SEAL, model
editing, merging) outside MS-SWIFT.

## 7. Author test

The [author test](author-test.md) checks the current design on the author's GPU host in disposable namespaces, step by
step with the expected results and a results table.

## 8. Sources

- [MS-SWIFT](https://github.com/modelscope/ms-swift) and its [documentation](https://swift.readthedocs.io/en/latest/);
  `swift eval` arguments checked in the pinned MS-SWIFT 4.6.2
- [EvalScope](https://github.com/modelscope/evalscope)
- [OpenLIT](https://github.com/openlit/openlit)
