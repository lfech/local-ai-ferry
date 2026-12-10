# Proposal: Local AI Ferry research and adaptation platform

**Status:** M0 prototype implemented on `llm-research`; later phases proposed ·
**Revised:** 2026-12-10 · [Implementation to-do](llm-research-todo.md) ·
[Approved architecture](../specification/architecture.md#chat-and-research-models)

## 1. Decision

Local AI Ferry stays the offline deployment and integration layer, not a training framework. Upstream tools own the
learning algorithms; loaf owns packaging, model stores, job execution, provenance, evaluation records, promotion and
access.

- **Ollama** is the only chat engine. It serves GGUF chat models to Open WebUI.
- **MS-SWIFT** is the only primary research platform. Its worker trains and evaluates safetensors research models,
  with **vLLM** for evaluation on a GPU, and exports results as GGUF chat models. Ollama re-evaluates an export
  before it is released. vLLM never serves Open WebUI; the earlier shared-base multi-LoRA serving is withdrawn.
- **OpenLIT** is the only dashboard. Langfuse and the shared login service are removed; each application keeps its
  own accounts, which the loaf administrator manages by hand.
- Research stays optional: a serving-only deployment builds and runs none of it, and nothing learns from chats
  without explicit consent, a versioned dataset and independent evaluation.

## 2. Services and how they work

```mermaid
flowchart LR
  subgraph serving[Serving profile: offline or online]
    WEBUI[Open WebUI] --> OLLAMA[Ollama]
    WEBUI -.-> TOOLS[Optional: terminal server, MCPO, SearXNG]
  end
  subgraph research[Research profile]
    GATE[research-ui-gate sign-in] --> SWUI[MS-SWIFT web UI]
  end
  subgraph workers[Disposable workers, no network]
    TRAIN[train: MS-SWIFT LoRA SFT] --> EVAL[evaluate: vLLM]
    TRAIN --> EXPORT[export: merge, GGUF, quantize]
    EXPORT -->|import| OLLAMA
    COMPARE[compare: Ollama answers vs MS-SWIFT answers]
  end
  subgraph insight[Insight profile]
    COLL[Telemetry collector] --> OPENLIT[OpenLIT]
  end
  CLI[loaf CLI] --> serving
  CLI --> workers
  CLI --> research
  WEBUI -. chat traces .-> COLL
```

Workflow 1 is chat: Open WebUI asks Ollama. Workflow 2 is research: `loaf research train` adapts a research model,
`evaluate` answers prompts with it, `export --as CHAT` turns it into an Ollama chat model, and `compare` records
Ollama's answers beside MS-SWIFT's. Only an export with such a record is releasable, and then it serves like any
chat model. The MS-SWIFT web UI is
an operator tool that can run arbitrary commands, so only its sign-in gate is published, on loopback.
[Research guide](../research.md)

## 3. Roles and what they manage

```mermaid
flowchart LR
  ADMIN[Loaf administrator: host account with Docker access] -->|loaf CLI| DEP[Deployment, models.ini, backups, keys]
  ADMIN -->|loaf research train, evaluate, export, compare| WORK[Research workers and releases]
  ADMIN -->|first sign-up, then creates accounts| WADM[Open WebUI administrator]
  ADMIN -->|loaf setup insight-key| OADM[OpenLIT administrator]
  ADMIN -->|loaf research ui-account| OPS[MS-SWIFT web UI operators]
  WADM -->|accounts, model access, settings| WEBUI[Open WebUI]
  USER[Open WebUI user] -->|own chats with released chat models| WEBUI
  OADM -->|raw traces| OPENLIT[OpenLIT]
  OPS -->|training and evaluation in the UI's own folder| SWUI[MS-SWIFT web UI]
```

Accounts belong to one application each and are never matched across applications. Ordinary users see only their
own chats; raw telemetry stays with the OpenLIT administrator. Every web UI operator has the same full access to one
shared UI process, so the web UI is for trusted operators only. Researcher workspaces and group sharing are later
work. [Open WebUI accounts](../open-webui.md#accounts-and-private-chats) ·
[OpenLIT](../insight.md#openlit) · [MS-SWIFT web UI](../research.md#the-ms-swift-web-ui)

## 4. Volumes and where they are used

```mermaid
flowchart LR
  OLL[(ollama: GGUF chat models)] --- O1[Ollama serving and download]
  OLL --- O2[Model import and research export, compare]
  WUI[(open-webui: accounts, chats, settings)] --- W1[Open WebUI]
  WUI -. read-only .- W2[Terminal server]
  TU[(terminal-users: workspaces)] --- T1[Terminal server chat containers]
  MC[(mcpo: tool definitions and state)] --- M1[MCPO]
  MC -. read-only .- W1
  RM[(research-models: safetensors)] --- O2
  RM -. read-only .- R1[Research workers]
  RM -. read-only .- R2[MS-SWIFT web UI]
  RT[(research-training: adapters, evaluations, exports)] --- R1
  RT -->|ui/ folder only| R2
  RT -. export GGUF .- O2
  CH[(openlit-clickhouse, openlit-data)] --- L1[OpenLIT]
```

Each name is prefixed with the namespace, such as `loaf-ollama`. Backups select volumes by archive type. The web UI gate has no volume and reads only the accounts file.
[Archive types](../transfer.md#select-archive-types)

## 5. Technique priorities

Techniques were ranked by impact, everyday usefulness, engineering expense and compute expense for a local coding
and documentation assistant (the full scoring is in the 2026-12-05 revision of this file). The ranking is a
judgment, not a measurement. A technique becomes supported only after it passes qualification on the pinned model,
device and runtime.

| Phase | Techniques | Route |
| --- | --- | --- |
| P0 | Run manifests and immutable evaluation sets | Live adapter path removed (decision 6) |
| P2 | SFT with LoRA or QLoRA on curated corrections; local compiler, test and retention suites; GEPA prompt optimization; personal memory as a cheaper baseline | MS-SWIFT; DSPy as an isolated job |
| P3 | DPO, SimPO, GRPO with verifiable rewards, distillation, DoRA, LoRA variants, ReFT, bounded sweeps; LiveCodeBench, SWE-bench subset, MMLU-Pro | MS-SWIFT and EvalScope |
| P4 | Original SEAL and a SEAL-inspired loop, model editing (ROME, MEMIT, WISE, AlphaEdit), activation studies, model merging | Isolated specialist jobs: SEAL, EasyEdit, NNsight or TransformerLens, MergeKit |

Unverified research leads stay deferred until their source, code, license and compatibility are checked. Model
merges, edits and ReFT may produce artifacts that need their own runtime; they are not released as chat models
until an export passes the same Ollama re-evaluation.

## 6. Experiment lifecycle and release gates

Every job is a reviewed recipe with fixed arguments, not arbitrary code, and runs in a network-disabled worker with
read-only inputs. Its record keeps the base model, dataset digest, arguments, tool versions, hardware, seed, logs,
raw answers and output hashes. A candidate is released only when:

- it beats the current model on held-out task suites without a critical regression on general suites, with
  thresholds calibrated to the suite size;
- its exported GGUF was re-evaluated in Ollama, the runtime that will serve it;
- an authorized person approved it, and rolling back to the previous model was rehearsed.

Training data comes only from explicit, recorded consent. Repeated learning, including SEAL, may propose
candidates but never grants itself permissions or releases anything.

## 7. Observability

OpenLIT shows Open WebUI chat traces through the OpenTelemetry Collector. The local training
records stay authoritative, so a missing dashboard never blocks verification or release. Training curves stay in
MS-SWIFT's local logs. [Insight](../insight.md)

## 8. Roadmap

| Phase | Deliverable | Gate |
| --- | --- | --- |
| M0 | Two model stores, MS-SWIFT worker, export to Ollama, comparison, gated web UI | Done 2026-12-10: chat, train, evaluate, export, compare and backup and restore passed live offline |
| P0 | Private chats with native accounts (live experiments removed, decision 6) | No cross-account access |
| P1 | Versioned artifacts with provenance, validation and rollback | Offline restore and rollback pass |
| P2 | Job queue with budgets, recipe catalog, evaluation suites, release workflow | An engineer without ML experience runs a recipe and submits a candidate |
| P3 | Further methods, each qualified on its own | Each method beats or usefully complements the baseline within budget |
| P4 | SEAL, editing, merging and continual-learning research | Reproduced upstream results; retention and cost measured |

Each phase can merge on its own; experimental features stay optional and off by default.

## 9. Sources

Checked 2026-12-05 and against the pinned versions while implementing M0. Upstream documentation may be ahead of the
pinned images.

- [MS-SWIFT](https://github.com/modelscope/ms-swift) and its [documentation](https://swift.readthedocs.io/en/latest/)
- [vLLM LoRA](https://docs.vllm.ai/en/stable/features/lora/) and [security](https://docs.vllm.ai/en/latest/usage/security/)
- [OpenLIT](https://github.com/openlit/openlit) and its [evaluations](https://docs.openlit.io/latest/openlit/evaluations/overview)
- [SEAL paper](https://arxiv.org/abs/2506.10943) and [code](https://github.com/Continual-Intelligence/SEAL)
- [DSPy GEPA](https://github.com/stanfordnlp/dspy/blob/main/docs/docs/diving-deeper/gepa-in-depth.md),
  [EasyEdit](https://github.com/zjunlp/EasyEdit), [NNsight](https://github.com/ndif-team/nnsight),
  [TransformerLens](https://github.com/TransformerLensOrg/TransformerLens),
  [MergeKit](https://github.com/arcee-ai/mergekit/blob/main/docs/merge_methods.md)
