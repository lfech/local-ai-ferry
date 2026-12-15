# Proposal: LLM research with MS-SWIFT

**Status:** M0 and M1 implemented on `llm-research`; M1 awaits the [author test](#7-m1-author-test) ·
**Revised:** 2026-12-15 · [Implementation to-do](llm-research-todo.md) ·
[Requirements](../specification/requirements.md#9-research) · [Architecture](../architecture.md#research-with-ms-swift) ·
[Research guide](../research.md)

## 1. Goal

Users chat with Ollama models in Open WebUI, while a researcher trains and evaluates research models in the MS-SWIFT
web UI. Loaf packages and runs MS-SWIFT, and adds two commands of its own: `loaf research export`, which turns a
finished MS-SWIFT checkpoint into an Ollama chat model for Open WebUI, and `loaf research measure`, which scores that
chat model through Ollama with the checkpoint's evaluation. Research is optional: a serving-only deployment carries
none of it.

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
    GATE[research-ui-gate: sign-in on loopback] --> SWUI[MS-SWIFT web UI: train, evaluate checkpoints]
  end
  subgraph worker[Disposable workers, no route out]
    EXPORT[loaf research export: merge, GGUF, quantize]
    MEASURE[loaf research measure: EvalScope]
  end
  subgraph insight[Insight profile, optional]
    COLL[Telemetry collector] --> OPENLIT[OpenLIT]
  end
  SWUI -->|checkpoint in ui/| EXPORT
  EXPORT -->|offline import; serving stops and starts again| OLLAMA
  MEASURE -->|research-llm network| OLLAMA
  GPU{{GPU: shared, used serially}} -.- OLLAMA
  GPU -.- SWUI
  CLI[loaf CLI] --> serving
  CLI --> worker
  CLI --> research
  WEBUI -. chat traces .-> COLL
```

Workflow 1 is chat: Open WebUI asks Ollama. Workflow 2 is research: the researcher trains in the MS-SWIFT web UI,
which evaluates each checkpoint with EvalScope during training. The loaf administrator exports a chosen checkpoint
with `loaf research export CHECKPOINT --as CHAT` and measures the chat model with `loaf research measure CHAT
--dataset FILE`, the same EvalScope dataset and metrics, through Ollama. Quantization and the change of runtime
change the model, so this second measurement is what a release decision rests on.

The export registers the GGUF like `loaf model import`: the serving profile stops for the import and starts again
afterwards; the research web UI and its jobs keep running (author decision I12, 2026-12-14).

## 3. Roles and what they manage

```mermaid
flowchart LR
  ADMIN[Loaf administrator: host account with Docker access] -->|loaf CLI| DEP[Deployment, models.ini, datasets, exports, keys]
  ADMIN -->|loaf research export, measure| EXP[Chat models from checkpoints, their scores]
  ADMIN -->|first sign-up, then creates accounts| WADM[Open WebUI administrator]
  ADMIN -->|loaf setup insight-key| OADM[OpenLIT administrator]
  ADMIN -->|loaf research ui-account| RES[Researcher: web UI operator]
  RES -->|train, evaluate in ui/| SWUI[MS-SWIFT web UI]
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
  MOD[(models: GGUF chat models)] --- O1[Ollama serving]
  MOD --- O2[Model import and research export]
  CHT[(chats: accounts, chats, settings)] --- W1[Open WebUI]
  CHT -. read-only .- W2[Terminal server]
  TER[(terminals: workspaces)] --- T1[Terminal server chat containers]
  TOO[(tools: tool definitions and state)] --- M1[MCPO]
  TOO -. read-only .- W1
  MR[(models-research: safetensors)] -. read-only .- O2
  MR -. read-only .- R2[MS-SWIFT web UI]
  DS["config/research/datasets (host folder)"] -. read-only copy .- R2
  DS -. read-only .- O3[Research measure]
  MT[(models-training)] -->|ui/: checkpoints, evaluations| R2
  MT -. ui/ read-only, exports/ written .- O2
  MT -. exports/NAME/measure-*/ written .- O3
  ACC["config/research-ui.accounts (host file)"] -. read-only .- G1[research-ui-gate]
  TEL[(telemetry, telemetry-dashboard)] --- L1[OpenLIT]
```

Each volume name is prefixed with the namespace, such as `loaf-models`. Exports select volumes by archive type; the
UI accounts file is not exported. [Archive types](../transfer.md#select-archive-types)

## 5. Requirements

Each requirement is one testable statement; the binding wording is the specification ID beside it. Ollama stays a
stock image: loaf configures it, never wraps or patches it.

### Serving

| ID | Requirement | Specification |
| --- | --- | --- |
| S1 | Ollama is the only chat engine; Open WebUI reaches no other model server. | MOD-1 |
| S2 | A deployment without research enabled builds and runs no research image or service. | RES-1 |
| S3 | A research export stops chat serving only for the import and starts the profile that ran before again; nothing else in research stops or restarts chat serving. (Changed by decision I12.) | EXP-5 |
| S4 | Chat and research can run at the same time; loaf does not divide the GPU, and contention is accepted. | RES-3 |

### Models

| ID | Requirement | Specification |
| --- | --- | --- |
| M1 | Chat models are GGUF in the `models` volume; research models are safetensors in the `models-research` volume. | MOD-1 |
| M2 | Every `models.ini` entry has exactly one source, pinned to a full commit or a local path; loaf never downloads an unpinned model. | MOD-2 to MOD-4 |
| M3 | A research import records source, revision and each file's SHA-256, and imports offline. | MOD-5, MOD-6 |

### MS-SWIFT web UI: training and evaluation

| ID | Requirement | Specification |
| --- | --- | --- |
| U1 | The web UI is optional (`[research.ui] enabled = true, manual, false`), offline, and writes only `ui/` of the training volume. | RUI-1, RUI-5 |
| U2 | Only `research-ui-gate` reaches the UI; the gate listens on loopback and admits accounts from `loaf research ui-account`; nobody self-registers. | RUI-2 to RUI-4 |
| U3 | Every UI account is a trusted operator: it shares one UI process that can run arbitrary commands. | RUI-8 |
| U4 | Training and checkpoint evaluation happen in MS-SWIFT; loaf adds no training command, and only `loaf research measure` for the exported model while `swift eval` cannot run offline. | RES-2 |
| U5 | Checkpoint evaluation works offline during training (`--eval_use_evalscope`) on datasets of the dataset folder; the UI's evaluation tab needs `opencompass` and is not supported. | RUI-7 |
| U6 | An internal network without a route out connects the UI and the measure worker to the stock Ollama. Ollama's API is unauthenticated, so UI operators can also manage chat models (U3). | RUI-6, EXP-7 |
| U7 | A running UI job survives a stop or restart of chat serving. | RUI-1 |

### Export to Open WebUI

| ID | Requirement | Specification |
| --- | --- | --- |
| E1 | `loaf research export CHECKPOINT --as NAME` accepts an MS-SWIFT checkpoint folder below `ui/`, LoRA or full-parameter. | EXP-1 |
| E2 | The checkpoint's base model must be a research model of the store; the GGUF is built from its own safetensors merged with the adapter, never from a separate GGUF. | EXP-2 |
| E3 | The export runs in a disposable, network-disabled container that reads `ui/` read-only and writes only its export folder. | EXP-3 |
| E4 | The export registers the GGUF in Ollama under `NAME` and never replaces an existing chat model. | EXP-5 |
| E5 | The export writes a manifest with the checkpoint's `args.json`, base model, file hashes, quantization, tool versions and the GGUF SHA-256. | EXP-4 |
| E6 | `loaf research measure` scores the served export through Ollama with the checkpoint's dataset and metrics and records the scores with the GGUF SHA-256. | EXP-7, EXP-8 |

### Release

| ID | Requirement | Specification |
| --- | --- | --- |
| R1 | An exported chat model stays hidden from Open WebUI users until the Open WebUI administrator grants access. Open WebUI 0.13.4 does this by default; loaf never sets `BYPASS_MODEL_ACCESS_CONTROL`. | WUI-3 |
| R2 | Access is granted only after the exported model was measured through Ollama (E6) with the same evaluation as its checkpoint. | REL-1 |
| R3 | The previous chat model stays in Ollama, so rollback is withdrawing access to the new one. | REL-2 |

### Data, accounts, insight and export

| ID | Requirement | Specification |
| --- | --- | --- |
| D1 | Training and evaluation data come only from the dataset folder; chats never become training data without recorded consent. | REL-3 |
| A1 | Open WebUI, OpenLIT and the web UI keep their own accounts, which the loaf administrator manages; accounts are never matched across applications. | WUI-1, RUI-3 |
| A2 | Open WebUI users see only their own chats; raw traces stay with the OpenLIT administrator. | WUI-2 |
| O1 | OpenLIT shows chat traces only; training curves and evaluation reports stay in MS-SWIFT's `ui/` output. | — |
| B1 | The `models-research` and `models-training` archive types carry the research stores; UI accounts are recreated after an import. | BAK-4, RUI-3 |

## 6. Roadmap

| Phase | Deliverable | Gate |
| --- | --- | --- |
| M0 | Two model stores, worker, export, compare, gated web UI | Done 2026-12-10: chat, train, evaluate, export, compare, backup and restore passed live offline |
| M1 | Export from UI checkpoints, offline checkpoint evaluation, measurement through Ollama, removal of `train`, `evaluate` and `compare` | Implemented 2026-12-14, checked live on CPU 2026-12-15; the [author test](#7-m1-author-test) decides. Gate: a checkpoint trained and evaluated in the UI is exported, measured through Ollama, released to one Open WebUI user and withdrawn again, while the UI keeps running |

Later, each in its own proposal: consent-based chat datasets, researcher workspaces, and specialist research (SEAL,
model editing, merging) outside MS-SWIFT.

## 7. M1 author test

The test walks the M1 gate on the author's GPU host. It uses a disposable namespace, so the default deployment
keeps running; each step lists what to expect. Commands run with the checkout's `.venv/bin/loaf` from a copy of
the checkout (`git archive HEAD`) whose `config/config.ini` sets `[launcher] namespace = m1`, `[webui] port = 3101`,
`[research.ui] port = 7871`, `[research.training] enabled = true`, `[research.ui] enabled = manual`, and `enabled =
false` in `[terminal_server]`, `[mcpo]`, `[web_search]`, `[insight.telemetry]` and `[insight.openlit]`.

| # | Step | Expected |
| --- | --- | --- |
| 1 | `loaf build`, `loaf download models` (shipped `models.ini`: Granite 350M chat, Qwen2.5-0.5B-Instruct research) | The `loaf/swift:m1` worker (`swift_mode = cuda`, about 26 GB) is built; both models are imported, the research model with `loaf-model.json`. |
| 2 | `loaf research ui-account alice`, `loaf run offline`, `loaf run research` | The password is printed once; serving and research report ready; `http://127.0.0.1:7871` asks for a sign-in and admits `alice` only. |
| 3 | In the UI's training tab: model `/models/qwen2.5-0.5b-instruct`, dataset `/datasets/ferry-facts.jsonl`, LoRA, learning rate `5e-4`, 5 epochs; under "Other params" the evaluation arguments of [Evaluate checkpoints while training](../research.md#evaluate-checkpoints-while-training) with `ferry-qa.jsonl`, `--eval_limit 30`, `--check_model false`, and `--gradient_accumulation_steps 1 --eval_steps 30 --save_steps 30`. Start. | Training runs offline; the log shows `test_general_qa` next to the loss at each of the five evaluations, rising from the first; checkpoints appear below `output/` of `ui/`. |
| 4 | `loaf research export output/<run>/checkpoint-<step> --as ferry-tuned` | Chat serving stops and starts again, the UI's start time is unchanged; `research list` shows the checkpoint, `ferry-tuned:latest` and "served by Ollama". |
| 5 | `loaf research measure ferry-tuned --dataset ferry-qa.jsonl --limit 30` (the same limit as `--eval_limit`) | `measurement.json` records the dataset SHA-256, the GGUF SHA-256 and the scores; `research list` shows the score. It is close to, not equal to, the checkpoint's last `test_general_qa`. |
| 6 | Open WebUI at port 3101: sign up the administrator, create a user, sign in as the user | The user sees no model; a second self-registration is refused. |
| 7 | As administrator, give the user read access to `ferry-tuned` (Admin Panel, Settings, Models, the model's access; the user directly or through a group); chat as the user | The user sees and chats with `ferry-tuned` only; answers reflect the ferry facts. |
| 8 | Remove the user from the model's access again | The user sees no model again; the administrator still sees `ferry-tuned` and Granite in Ollama. |
| 9 | `loaf stop research`, `loaf export models-research models-training`, `docker tag loaf/ollama-offline:m1 loaf/ollama-offline:m1b` (the import's helper image), then `loaf import models-research models-training --archive FOLDER --namespace m1b` | Both commands show the parts and ask first; both research stores arrive with the same file counts; `loaf research list --namespace m1b` lists the export. |
| 10 | `loaf docker rm all`, and again with `--namespace m1b`; delete the export folder | Only `loaf-m1` and `loaf-m1b` resources are listed and removed; the default deployment is untouched. |

Checked live on CPU on 2026-12-15 (steps 2 to 8 through the API instead of the browser, a 4-step training instead of
step 3). Not yet checked: the CUDA worker and GPU training since 2026-12-10, steps 3 and 7 in a browser.
[Verification record](../records/verification.md)

## 8. Sources

- [MS-SWIFT](https://github.com/modelscope/ms-swift) and its [documentation](https://swift.readthedocs.io/en/latest/);
  `swift eval` arguments checked in the pinned MS-SWIFT 4.6.2
- [EvalScope](https://github.com/modelscope/evalscope)
- [OpenLIT](https://github.com/openlit/openlit)
