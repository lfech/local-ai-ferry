# Proposal: Local AI Ferry research and adaptation platform

**Status:** Proposed architecture / not implemented  
**Target:** `llm-research` branch → incremental integration into main  
**Date:** 2026-12-05  
**Decision:** MS-SWIFT as the sole primary research platform; optional vLLM inference; consolidate observability on OpenLIT.

## 1. Executive decision

Local AI Ferry should remain the offline-capable deployment and integration layer, not a bespoke ML training framework. Retain the existing Ollama/llama.cpp research path and introduce **MS-SWIFT** as the single upstream research platform. Its Gradio UI, CLI, training and evaluation pipeline cover a broad set of PEFT, preference optimization, reinforcement learning and representation adaptation methods directly. Use its upstream evaluation integration (EvalScope) and local training logs; avoid building a second research GUI or training orchestrator. Run specialist algorithms only as optional isolated jobs when there is a concrete experiment to justify them. They are libraries or research code, not additional permanent platforms.

Add **vLLM as a second inference backend**, selectable alongside Ollama. On supported hardware it can serve distinct conventional LoRA adapters for different accounts against one resident base model. Preserve the existing request-scoped scale experiments in llama.cpp; multi-tenant serving is not the same capability as composing or scaling several adapters per request.

**Keep OpenLIT; retire Langfuse from the default stack after migration qualification.** OpenLIT's current upstream documentation covers OTLP traces, metrics, GPU monitoring, prompt versioning, model comparison, online evaluation and programmatic evaluation. The branch currently uses Langfuse for structured experiment runs/items and scores; these are not guaranteed to have a drop-in replacement. The authoritative run files must survive independently of either dashboard. Keep an export/rollback path during migration. Do not equate role mapping or user filtering with data isolation.

### Goals and constraints

- Self-hosted, offline/air-gapped, reproducible deployments on Debian/WSL2; ordinary CPU deployments remain usable.
- Practical engineering task improvement over novelty; advanced techniques must be measurable and reversible.
- Minimal new bespoke code: configuration, adapters, authorization, job execution, artifacts and verification only.
- Immutable base weights for personal adaptation, versioned user-owned adapters and separate candidate promotion.
- No automatic learning from all chats; explicit consent, dataset provenance and independent evaluation required.
- Optional research components, bounded GPU/CPU/RAM/disk use, no privileged research UI or Docker socket.

## 2. Current baseline and architectural delta

The branch documentation describes a llama.cpp hook loading conventional staged LoRAs at zero scale, a dispatcher allowing controlled requests (not global changes), and a controller that records repeatable new-request experiments against a resident Ollama runner. It identifies weights/adapters by digest and runner generations; it refuses cached prompt results and invalid global scales. This is worth retaining. Existing data are local run artifacts plus telemetry. OpenLIT receives runner metrics; Langfuse receives experiment scores. Both dashboards currently have independent startup modes, with account provisioning tied to the login service. These are documented behaviors, not independently executed tests [1–3].

| Existing component | Proposed disposition |
|---|---|
| `loaf`, configuration layers, offline setup/download/build/backup/restore | Keep and extend for research artifacts and backend profiles |
| Rauthy / Open WebUI | Keep; enforce roles plus resource ownership |
| Ollama + llama.cpp hook/dispatcher | Keep standard serving and qualified live scale experiments |
| Research controller + manifests + runs volume | Keep as stable job/verification facade; extend, not rewrite |
| OpenTelemetry Collector | Keep vendor-neutral OTLP and existing retry/delivery reporting |
| OpenLIT | Sole default observability dashboard after qualification |
| Langfuse | Disable by default after migration; decommission only after acceptance and archive |
| MS-SWIFT | Add optional isolated training/evaluation service and upstream Web UI |
| vLLM | Add optional advanced inference backend; no mandatory simultaneous base-model loading |

```mermaid
flowchart TD
  ID[Rauthy] --> UI[Open WebUI]
  ID --> AUTH[Research access proxy]
  ID --> O[OpenLIT admin / tenant access]
  UI --> GW[Trusted inference router / ownership check]
  GW --> OL[Ollama + existing llama.cpp hook]
  GW --> VL[vLLM shared base + per-user LoRA]
  AUTH --> SW[MS-SWIFT Web UI / CLI worker]
  AUTH --> RC[Ferry research controller]
  RC --> SW
  RC --> EXT[Optional isolated specialist jobs]
  RC --> OL
  RC --> GW
  SW --> REG[(Versioned artifacts + run records)]
  EXT --> REG
  REG --> GATE[Evaluation + approval gate]
  GATE --> GW
  UI -. traces .-> OT[OpenTelemetry Collector]
  RC -. runs and metrics .-> OT
  VL -. telemetry .-> OT
  OL -. runner metrics .-> OT
  SW -. summaries .-> OT
  OT --> O
```

The diagram is logical, not a Compose specification. Native MS-SWIFT authentication, tenant isolation, UI-to-controller promotion and OpenLIT score ingestion are not assumed. Initially keep the upstream training UI admin/researcher-only; all promotion is via the controller. A direct UI experiment must be imported and qualified before deployment.

## 3. Selected research platform: MS-SWIFT

[Repository](https://github.com/modelscope/ms-swift) · [Documentation](https://swift.readthedocs.io/en/latest/) · [Evaluation](https://swift.readthedocs.io/en/v4.2/Instruction/Evaluation.html)

The primary platform is selected based on the preference for broad algorithm coverage, less integration code, local operation and practical results rather than the richest experiment-management UI. Upstream documents LoRA variants, ReFT, GaLore, DPO/SimPO, GRPO-family methods, distillation, extensible reward functions and an integrated evaluation/deployment workflow [4–8]. Its GUI is a wrapper around training/inference functionality, not a comprehensive multi-tenant research control plane. Expose advanced options through versioned recipes/CLI where the UI does not cover them. Preserve local TensorBoard-compatible training logs and output checkpoints; link them to Ferry's run ID. Treat all experimental flags as pinned-version-specific. Neither SEAL nor the full model-editing landscape is natively solved by this selection.

Selection criteria (1–5, 5 favorable): method breadth 35%, low integration burden 25%, engineer accessibility 15%, local/offline packaging 15%, experiment lifecycle 10%. The selected platform receives **4.1/5** (5,4,3,4,3 respectively; weighted 4.10). This is a qualitative architecture decision, not an empirical benchmark. Direct algorithm support is prioritized over a general experiment UI. No other primary research platform is required by this proposal.

## 4. Technique prioritization and coverage

### Scoring model

Scores are engineering judgments for a local, multi-account assistant performing coding, documentation and tool-based tasks. They are not published accuracy gains or measured costs. Each row describes the implementation route in the selected architecture; no unsupported technique is presented as native.

- **I (impact):** 1 marginal → 5 potentially major improvement in useful task behavior or deployment efficiency.
- **U (usefulness):** 1 niche → 5 directly relevant to everyday Ferry engineering use.
- **E (engineering expense):** 1 existing configuration → 5 substantial custom research/integration, validation or ongoing maintenance.
- **C (compute expense):** 1 minimal/inference only → 5 many rollouts, full-model operations, repeated training or multi-GPU-scale potential. This is relative to the selected model/hardware, not an absolute requirement.
- **Priority score = 20 × [0.35I + 0.35U + 0.15(6−E) + 0.15(6−C)]**, range 20–100. 80–100 high, 65–79 medium, below 65 low. Dependency/verification gates override the score.
- **Route:** `N` upstream documented MS-SWIFT capability; `F` existing Ferry/runtime or thin integration; `X` optional specialist upstream job/library (not built in); `R` research lead requiring verification/implementation; `A` architecture-specific, not a universal add-on. `?` means no confirmed availability in the chosen pinned stack. All N routes still require compatibility tests for the model/backend. For unverified leads, low impact/usefulness scores reflect insufficient evidence for *this deployment*, not a claim about their scientific merit.

### 4.1 Serving, memory and parameter adaptation

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| Shared-base multi-LoRA serving | F · vLLM | 5 | 5 | 3 | 2 | 91 | P1 — eliminate redundant resident base weights |
| Request-scoped adapter scale/composition | F · llama.cpp | 4 | 4 | 1 | 1 | 86 | P0 — retain existing experiment capability |
| RAG / explicit personal memory | F · agent context | 5 | 5 | 2 | 1 | 97 | P1 — use for changing facts and preferences first |
| LoRA | N · SWIFT/PEFT | 5 | 5 | 2 | 2 | 94 | P2 — first trainable personal adapter |
| QLoRA | N · SWIFT/PEFT | 5 | 5 | 2 | 2 | 94 | P2 — constrained-VRAM training baseline |
| DoRA | N · SWIFT/PEFT | 3 | 4 | 2 | 3 | 70 | P3 — compare quality vs LoRA; serving conversion check |
| PiSSA | X/? · PEFT initialization | 3 | 3 | 3 | 2 | 63 | P3 — test initialization and export equivalence |
| RandLoRA | X/? · compatible PEFT release | 3 | 3 | 3 | 3 | 60 | Later — evaluate only after baseline |
| HiRA | R · research implementation | 2 | 2 | 4 | 3 | 43 | Defer — no verified SWIFT support |
| LoRA-Pro | R · research optimizer | 3 | 2 | 4 | 3 | 50 | Defer — optimizer integration and reproducibility |
| LoRA-XS | R · research implementation | 2 | 2 | 4 | 2 | 46 | Defer — adapter size is not yet a bottleneck |
| LoRA+ / RS-LoRA / LoRA-GA | N · SWIFT variants | 3 | 4 | 2 | 2 | 73 | P3 — controlled comparison, one change at a time |
| GaLore / Q-GaLore | N · SWIFT optimizer | 3 | 3 | 2 | 4 | 60 | P3 — memory-efficient optimization, not inherently a LoRA artifact |
| APOLLO | X/? · optimizer integration | 3 | 3 | 3 | 4 | 57 | Later — full-weight training implications |
| ReFT | N · SWIFT | 4 | 3 | 2 | 3 | 70 | P3 — representation adaptation; separate runtime qualification |
| Hybrid-LoRA | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer — check paper/code and compatibility |
| LoRA-E² | R · unverified lead | 2 | 2 | 5 | 3 | 40 | Defer — no verified implementation |
| POME | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer — no verified implementation |

### 4.2 Knowledge editing and internal representations

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| ROME | X · EasyEdit | 3 | 3 | 3 | 3 | 60 | P4 — targeted fact-edit sandbox |
| MEMIT | X · EasyEdit | 3 | 3 | 3 | 3 | 60 | P4 — batch edits; measure locality |
| WISE | X · EasyEdit | 4 | 3 | 4 | 3 | 64 | P4 — continual knowledge memory pilot |
| AlphaEdit | X · EasyEdit | 4 | 3 | 3 | 3 | 67 | P4 — compare sequential-edit retention |
| DynEdit | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| LadderEdit | R · unverified lead | 2 | 2 | 5 | 3 | 40 | Defer |
| CAGE | R · unverified lead | 2 | 2 | 5 | 3 | 40 | Defer |
| RLSEdit | R · unverified lead | 2 | 2 | 5 | 3 | 40 | Defer |
| QueueEDIT | R · unverified lead | 2 | 2 | 5 | 3 | 40 | Defer |
| ChronoExpert | R/A · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| Activation engineering / RepE | X · NNsight / PyTorch | 4 | 3 | 3 | 2 | 70 | P4 — intervention and behavioral A/B testing |
| Activation patching / causal tracing | X · NNsight / TransformerLens | 4 | 3 | 3 | 3 | 67 | P4 — inspect layer sensitivity on small model |
| Sparse autoencoders (SAE) | X · compatible interpretability library | 3 | 2 | 4 | 4 | 47 | Later — use pretrained SAE when compatible |
| Mechanistic interpretability | X · TransformerLens / NNsight | 3 | 3 | 3 | 3 | 60 | P4 — targeted experiments, not production dependency |

### 4.3 Reinforcement learning, preference learning and distillation

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| SFT on curated corrections | N · SWIFT | 5 | 5 | 2 | 2 | 94 | P2 — primary supervised baseline |
| DPO | N · SWIFT | 4 | 5 | 2 | 3 | 84 | P3 — explicit preference pairs |
| SimPO | N · SWIFT | 3 | 4 | 2 | 3 | 70 | P3 — reference-free comparison |
| RLVR | N + F · GRPO + deterministic rewards | 5 | 5 | 3 | 4 | 85 | P3 — compiler/tests as reward; sandbox |
| GRPO | N · SWIFT | 4 | 4 | 2 | 4 | 74 | P3 — first RL baseline |
| GSPO | N · SWIFT | 3 | 3 | 2 | 4 | 60 | P3 — compare sequence-level objective |
| DAPO | N · SWIFT | 3 | 3 | 2 | 4 | 60 | P3 — only after GRPO baseline |
| Dr. GRPO | N/? · variant settings | 3 | 3 | 3 | 4 | 57 | Later — verify exact loss implementation |
| GKD / distillation | N · SWIFT | 4 | 4 | 2 | 4 | 74 | P3 — teacher/student transfer, evaluate cost |
| SDPO | R/? · rich-feedback self-distillation | 5 | 4 | 4 | 4 | 75 | P4 — promising for compiler diagnostics; verify exact code |
| OISD | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| EVPO | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| FSPO | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| GVPO++ | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |

### 4.4 Self-improvement and autonomous learning

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| SEAL (2025 original) | X · upstream SEAL + isolated job | 5 | 4 | 4 | 5 | 72 | P4 — core research goal; downstream reward on self-edits |
| SEAL-inspired feedback → LoRA | F/N · controller + SWIFT SFT | 5 | 5 | 3 | 3 | 88 | P2 — practical controlled precursor, not full SEAL |
| STaR | X · generate/filter/train workflow | 4 | 3 | 3 | 4 | 64 | P4 — validated rationales, not unverified answers |
| SPIN | X · self-play fine-tuning | 3 | 3 | 4 | 4 | 54 | Later — compare against preference training |
| R-Zero | X/R · upstream research | 3 | 2 | 4 | 5 | 44 | Later — task generator/verifier overhead |
| AZR | X/R · upstream research | 3 | 2 | 4 | 5 | 44 | Later — code execution isolation required |
| DGM | X/R · upstream research | 3 | 2 | 5 | 5 | 41 | Defer — agent code evolution not weight learning |
| MAE | R · verify exact implementation | 2 | 2 | 5 | 5 | 34 | Defer |
| E2L | R · unverified lead | 2 | 2 | 5 | 5 | 34 | Defer |
| SelfSearch | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| CEI | R · unverified lead | 2 | 2 | 5 | 4 | 37 | Defer |
| OPSD | R/? · verify exact objective | 3 | 3 | 4 | 4 | 54 | Later — distinguish from ordinary GKD |
| SEAL (2026, separate project) | R · unverified lead | 2 | 2 | 5 | 5 | 34 | Defer — not original SEAL |
| LSE | R · unverified lead | 2 | 2 | 5 | 5 | 34 | Defer |
| Automated curriculum / meta-learning / open-ended learning | R · research design | 3 | 2 | 5 | 5 | 41 | Defer until learning loop is stable |

### 4.5 Test-time learning, memory and prompt optimization

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| GEPA | X · DSPy/GEPA library | 5 | 5 | 2 | 2 | 94 | P2 — optimize prompts/tools without gradients |
| Reflexion | X/F · feedback-driven context | 4 | 4 | 2 | 2 | 80 | P2 — episodic improvement baseline |
| ACE | X/R · context engineering | 4 | 4 | 3 | 2 | 77 | P3 — evaluate evolving playbooks |
| TextGrad | X · optimization library | 3 | 3 | 3 | 2 | 63 | P3 — compare against GEPA |
| TAME | R · unverified lead | 2 | 2 | 5 | 2 | 43 | Defer |
| EvoLib | R · unverified lead | 2 | 2 | 5 | 3 | 40 | Defer |
| TTRL | X/R · research runtime | 3 | 2 | 4 | 5 | 44 | Later — no serving-time weight changes in production |
| TTT / TTT-E2E | A/R · compatible architecture/runtime | 3 | 2 | 5 | 4 | 44 | Defer — separate model and qualification |
| Titans / neural memory | A · compatible architecture | 3 | 2 | 5 | 4 | 44 | Defer — not a generic adapter |
| Nested Learning / fast weights | A/R · compatible research runtime | 3 | 2 | 5 | 5 | 41 | Defer |
| Test-time scaling | F · inference policy | 4 | 4 | 2 | 3 | 77 | P2 — useful control baseline; not persistent learning |

### 4.6 Model merging and evolutionary optimization

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| LoRA merge/export | N · SWIFT export/PEFT | 4 | 3 | 2 | 3 | 70 | P3 — portability; preserve original adapter |
| Task Arithmetic | X · MergeKit | 3 | 3 | 3 | 3 | 60 | P4 — test weight deltas offline |
| TIES | X · MergeKit | 4 | 3 | 3 | 3 | 67 | P4 — reduce interference; regression test |
| DARE | X · MergeKit | 3 | 3 | 3 | 3 | 60 | P4 — sparse merging |
| DELLA | X · MergeKit | 3 | 3 | 3 | 3 | 60 | P4 — compare against TIES |
| SLERP | X · MergeKit | 3 | 3 | 2 | 3 | 63 | P4 — simple interpolation baseline |
| Model Soups | X · checkpoint averaging | 3 | 3 | 3 | 3 | 60 | Later — compatible checkpoints only |
| Evolutionary merging / CMA-ES | X · MergeKit evolve | 4 | 2 | 3 | 5 | 54 | Later — expensive repeated evaluation |
| Hyperparameter tuning | X · Optuna/Ray Tune library | 4 | 4 | 3 | 4 | 71 | P3 — small bounded sweeps only |
| NAS | R · architecture search | 2 | 1 | 5 | 5 | 27 | Defer — outside current assistant scope |
| PBT | X/R · population-based scheduler | 3 | 2 | 4 | 5 | 44 | Defer — parallel training budget |

### 4.7 Evaluation and observability techniques

| Technique | Route / implementation | I | U | E | C | Priority | Decision / expected benefit |
|---|---|---:|---:|---:|---:|---:|---|
| Immutable evaluation datasets / run manifests | F · existing controller + local files | 5 | 5 | 2 | 1 | 97 | P0 — authoritative experiment records |
| Tenant-scoped trace and adapter identity | F · router + OTLP + ownership store | 5 | 5 | 3 | 1 | 94 | P0 — mandatory before user access |
| Compiler / unit tests / tool validators | N/F · SWIFT rewards + evaluation harness | 5 | 5 | 3 | 2 | 91 | P2 — deterministic primary task metrics |
| Task success / Pass@k / OOD accuracy | N/F · EvalScope + local task suites | 5 | 5 | 2 | 2 | 94 | P2 — baseline and held-out comparisons |
| BWT / FWT / average forgetting | F · longitudinal evaluation matrix | 5 | 5 | 3 | 2 | 91 | P2 — protect prior skills |
| Sample and compute efficiency | F · runs + resource telemetry | 4 | 5 | 2 | 1 | 90 | P2 — quantify actual cost-benefit |
| Edit locality / edit generality | X/F · EasyEdit + regression suites | 4 | 4 | 3 | 2 | 77 | P4 — mandatory for model edits |
| KL divergence | F/X · logits in compatible runtime | 4 | 3 | 3 | 3 | 67 | P3 — distribution drift diagnostic |
| CKA | X · activation analysis | 3 | 2 | 3 | 3 | 53 | P4 — optional representation diagnostic |
| ECE | F · calibration suite | 3 | 3 | 3 | 2 | 63 | P3 — defined probability/confidence target |
| LLM judge / human feedback | F · OpenLIT + local judge | 4 | 4 | 2 | 2 | 80 | P2 — secondary qualitative measure |
| GPU/latency/throughput/cost metrics | F · OpenLIT + runtime metrics | 5 | 5 | 2 | 1 | 97 | P1 — compare shared serving and training load |

### 4.8 Benchmark selection

Use representative local engineering tasks first; evaluate the exact served artifact, not only the training checkpoint. Use public suites through the pinned EvalScope integration where supported or as isolated runners. Scores use the same rubric as above.

| Benchmark | I/U/E/C | Priority | Decision |
|---|---|---:|---|
| Local deterministic compiler, unit-test, tool-use and knowledge-retention suite | 5/5/3/2 | 91 | P2 primary |
| LiveCodeBench | 4/4/2/3 | 77 | P3 coding; verify dataset snapshot |
| SWE-bench | 4/4/4/4 | 68 | P3 subset; container/tool costs |
| MMLU-Pro | 4/4/2/3 | 77 | P2 general regression |
| GPQA | 3/3/2/3 | 63 | P3 optional reasoning |
| CL-Bench / Evo-Memory / MemoryBench | 4/3/3/3 | 67 | P4 verify exact benchmark/code; continual learning |
| SEAGym / ContinualSkillBench / RECAP / SkillLearnBench | 3/3/4/3 | 57 | P4 research leads; verify before integration |
| TiC-LM | 2/2/4/5 | 37 | Defer; continual pretraining emphasis |

**Interpretation:** multi-LoRA serving, evaluation infrastructure, personal memory, ordinary LoRA/QLoRA and GEPA have the highest near-term expected return. SEAL is strategically important but expensive; isolate its implementation and qualify the simpler learning loop first. Many promising algorithms do not yield a vLLM-compatible adapter. Model merging and direct edits may produce a full checkpoint, which defeats shared-base serving if used individually for each account. ReFT and activation interventions require their own compatible runtime. Do not enable them globally just because training succeeds.

## 5. Inference backend and adapter lifecycle

### 5.1 Backend profiles

- Default `ollama`: current lightweight CPU/NVIDIA/experimental AMD support; keep current model catalog, startup semantics and hook conformance.
- Optional `vllm`: separate container, local HF/safetensors checkpoint, CUDA first; qualify ROCm/CPU separately. Keep the OpenAI-compatible endpoint private. On one GPU, default to selecting one resident backend for a given model rather than loading it twice. Both services may be configured but not necessarily started together. On multi-GPU deployments assign devices explicitly.
- Optional `research-training`: isolated MS-SWIFT image, manual job startup; no default GPU contention. Explicit maintenance window, separate GPU or admission control for training and evaluation. Do not reuse the production inference worker as a training process.

Example settings (proposed syntax, not existing `loaf` flags):

```ini
[inference]
backend = ollama

[inference.vllm]
enabled = manual
max_loras = 4
max_cpu_loras = 16
max_lora_rank = 64
allow_runtime_adapter_updates = false

[research.training]
enabled = manual
engine = ms-swift
max_concurrent_jobs = 1

[insight.openlit]
enabled = manual

[insight.langfuse]
enabled = false
```

Illustrative vLLM command (verify against selected image/model):

```bash
vllm serve /models/base-hf --enable-lora \
  --max-loras 4 --max-cpu-loras 16 --max-lora-rank 64 \
  --lora-modules account-a-v003=/adapters/a/v003 account-b-v001=/adapters/b/v001
```

`max_loras` is the maximum distinct adapters per batch, not the number of registered accounts. CPU cache capacity and rank limits also affect GPU scheduling and memory. Expose only alias IDs authorized by the router; never treat adapter names as secrets. Do not expose `/v1/load_lora_adapter`, `/v1/unload_lora_adapter`, arbitrary local paths or remote resolvers to users. Initially use static approved adapters and maintenance-window reload; later enable trusted controller-only runtime changes if the pinned backend supports safe activation and rollback [9–10].

### 5.2 Model and adapter storage

A canonical base identity binds HF model revision, shard hashes, config, tokenizer, chat template and quantization lineage. GGUF and safetensors representations are distinct binaries; record conversion tool/commit and qualification results, not a claim of byte-identical models. Cache both representations only when needed. PEFT adapters store tensors and configuration separately; use safetensors, validate model revision, target modules, tensor shapes, dtype, finite values, rank/alpha and license. Retain GGUF conversion for conventional LoRA only and compare margins across runtimes using existing tests. No arbitrary Python/pickle or unreviewed remote code in published artifacts.

```text
artifacts/
  models/<canonical-base-id>/<format>/<digest>/
  adapters/<tenant-id>/<adapter-id>/<version>/
    adapter_config.json
    adapter_model.safetensors
    manifest.json
  datasets/<tenant-id>/<dataset-id>/<version>/
  runs/<tenant-id>/<run-id>/
  releases/<tenant-id>/<base-id>/active.json
```

Production workers get read-only mounts of approved artifacts; candidate workers cannot mutate active pointers or base files. Store an atomic active version mapping per tenant and base, support last-known-good rollback, and pin the version per request/session as appropriate. Never delete an artifact referenced by a retained run. Existing digest validation is reusable, but formats and lifecycles must not be conflated.

### 5.3 Shared model economics and limitations

For N adapters, weight-only memory changes from approximately `N × W` for N separate fully loaded models to `W + sum(A_resident)` for one shared base and resident adapters. Example: 10 × 8 GB → 8 GB + 10 × 100 MB = 9 GB rather than 80 GB (88.75% illustrative reduction). This excludes KV cache, runtime buffers, batch padding, CPU offloading and activation overhead. Some adapters are much larger than 100 MB. Training still needs its own activations/gradients/optimizer state and often teacher or rollout workers. Shared serving is not a GPU memory security boundary: trusted adapters and shared-runtime threat modeling remain necessary. Test concurrent mixed-adapter requests, correctness after eviction, cache isolation, latency and resource limits.

## 6. Identity, authorization and tenant privacy

Rauthy authenticates accounts; the application must enforce resource ownership. Use stable `(issuer, sub)` identity mapped to a local tenant/account ID, not mutable email. Proposed application roles are `ferry_admin`, `ferry_researcher`, `ferry_user`; do not grant Rauthy's own identity administrator role merely to administer Ferry. Bootstrap roles and OIDC client scopes idempotently; confirm actual claim shape for the pinned Rauthy version. Verify signature/JWKS, issuer, audience, expiry and relevant token type at trusted ingress; deny missing or conflicting claims. Keep identity headers stripped from untrusted clients and forwarded only by authenticated services. Confirm the Open WebUI server-side forwarding path actually supplies a trusted user identity; a shared API key or arbitrary `user` body field is insufficient.

| Permission | User | Researcher | Admin |
|---|---|---|---|
| Chat / own adapter selection | Own | Own | Own + authorized maintenance |
| Read raw chat traces / exports | Own only (if enabled) | Own only | Explicit privileged access, audited |
| Read redacted deployment metrics | Own or aggregate | Own or aggregate | All deployment aggregates |
| Run experiments | No by default | Own/approved shared | Yes |
| Submit training / read datasets and runs | No by default; opt-in later | Own/approved shared | Authorized scope |
| Publish shared adapter / change global policy | No | No | Yes, audited |
| Promote personal adapter | Approved version only | Own, after gate | Authorized, after gate |
| Manage identities / policies | No | No | Ferry role only; IdP separate |

The branch documents automatically provisioning separate OpenLIT organizations. That alone does not ensure the collector sends each account's trace to the correct store or that API access is isolated. Current upstream advertises advanced RBAC/scoped keys as Enterprise features [11–12]. **Safe community default:** raw OpenLIT dashboard admin-only behind trusted auth; users see their private Open WebUI history and, if needed, a narrow Ferry read-only endpoint serving own metrics with ownership checked server-side. Do not build that endpoint if private telemetry is not yet required. Later enable direct user OpenLIT access only after demonstrating per-organization routing, membership and API enforcement in the pinned community release; otherwise keep it admin-only. Filters, pseudonymous trace IDs and a reverse proxy alone do not provide row-level authorization.

Test two users plus admin: trace/session lookup by guessed ID, API/export/search, dashboard queries, experiment datasets, artifacts, direct backend access, adapter aliases, and revoked/changed roles. All cross-tenant access must fail by default. Keep raw prompts/results opt-in or purpose-limited; minimize/redact secrets and personal information before export, apply retention and deletion across traces and derived datasets, keep user-trained artifacts private by default. Review local backup/export access separately. [2, 11–13]

## 7. Observability consolidation: OpenLIT only

### 7.1 Decision and feature migration

OpenLIT is the default choice because the deployment is local, operational GPU visibility matters, OTLP is already present and research runs already persist locally. The branch documents a Langfuse-specific PostgreSQL/ClickHouse/Redis/MinIO stack; dropping it can simplify service count, storage, offline image packaging and upgrade patches, provided no stores are shared with other services. Actual savings must be measured. OpenLIT currently documents evaluations, prompt management, OpenGround model comparison and manual feedback; verify these in the selected image, including a local judge with no external service. Do not claim parity with Langfuse's dataset-linked experiment comparison, annotation and score APIs [2, 11, 14–16].

| Capability | Replacement / action |
|---|---|
| Chat and agent traces, runner metrics | Existing OTLP → OpenLIT; preserve trace context and exporter status |
| Live evals, manual feedback, prompt variants | OpenLIT native features if qualified offline |
| Model/adapter test runs and fixed datasets | Local Ferry manifests + MS-SWIFT/EvalScope, structured results |
| Langfuse experiment/item/score view | Preserve run/item IDs, baselines, raw values, missing reasons, tolerance and links; OpenLIT dashboard aggregates; use existing `loaf research show/export` for per-item comparisons |
| Training loss, learning rate, gradient metrics | MS-SWIFT logs / local TensorBoard files, emit run summary via OTLP |
| Longitudinal comparison and rollback decisions | Local immutable eval results and promotion record; optional minimal static comparison report, not a new dashboard framework |
| Tenant/user access | Section 6; fail closed, do not assume OSS RBAC |

### 7.2 Telemetry schema

Correlate `trace_id`, `session_id`, pseudonymous `tenant_id`, `base_model_id`, `base_digest`, `backend`, `runner_generation` (where applicable), `adapter_id`, `adapter_version`, `adapter_digest`, `training_run_id`, `evaluation_run_id`, `experiment_id`, `dataset_digest`, `prompt_version` and `release_id`. Capture resource usage, latency, throughput, queue time, token counts, errors and evaluation results. Use run/trace attributes for high-cardinality IDs, not metric labels; avoid prompts or secrets in metrics. Maintain explicit loss/missing-data reporting. No dashboard failure may prevent normal serving or corrupt local run records.

### 7.3 Safe removal procedure

1. Pin OpenLIT image and verify trace, evaluation, feedback, prompt and local-judge capabilities without outbound network. Verify existing runner dashboard and telemetry delivery counters.
2. Inventory Langfuse experiments, items, scores, datasets, prompt revisions, annotations and links. Export required data via supported interfaces plus secure backup; record counts, checksums and restore instructions. Preserve missing measurements and provenance. Do not discard data solely because the UI is replaced.
3. Run dual delivery temporarily with isolated credentials. Reconcile run/item counts, logprob margins, errors, per-arm results and tenant visibility. If OpenLIT cannot ingest a specific score format, retain it in the local authoritative run record and expose a summarized metric only where valid.
4. Disable Langfuse by default; retain rollback switch/backup until acceptance. Remove its collectors, score relay, init secrets, unused services/volumes and image patches only after verifying no other consumer needs them. Update `loaf status`, build/download/backup/restore and docs/tests.
5. Measure before/after idle RAM, disk growth, CPU, startup time, backup size, telemetry loss and operational maintenance. Re-enable archived service if a required experiment workflow cannot be reproduced. No claim of savings until measured.

## 8. Experiment lifecycle and self-improvement

Use the existing research controller as the single job/approval API. Extend it with a small declarative contract rather than a universal training DSL. Start with one serialized job queue, per-job containers or constrained worker processes and upstream CLI recipes. No host Docker socket in controller/UI; a trusted external launcher or fixed worker service starts approved jobs. Resource quotas, timeouts, cancellation and captured exit status are mandatory. Job inputs and outputs are content-addressed. Specialist jobs remain optional and independently pinned:

- DSPy/GEPA for prompt optimization; EasyEdit for targeted editing; NNsight/TransformerLens for internal intervention; MergeKit for weight merging; original SEAL for self-edit learning [17–21]. Integrate by a common job envelope and artifacts, not by modifying their math or promising they run inside MS-SWIFT's UI. Install none of these permanently until the corresponding phase is justified.
- PyTorch/PEFT and EvalScope are dependencies/tools; avoid introducing a second training platform or experiment-management service. Use standalone benchmark scripts only where upstream evaluation lacks coverage.

Illustrative manifest (proposed Ferry schema):

```yaml
schema: ferry.research.job/1
job_id: train-personal-0042
owner: tenant-opaque-id
kind: train
engine: ms-swift
method: qlora-sft
base:
  id: canonical-model-id
  hf_revision: pinned-commit
  digest: sha256:...
dataset:
  version: corrections-v1
  digest: sha256:...
  consent_record: consent-0042
parameters:
  rank: 16
  seed: 42
  epochs: 1
  learning_rate: 0.0001
limits:
  max_gpu_hours: 2
  max_concurrent_jobs: 1
  network: disabled
evaluation:
  baseline_release: active-v002
  suites: [engineering-heldout-v1, general-regression-v1, isolation-v1]
  minimum_improvement_pp: 5
  max_general_regression_pp: 2
promotion:
  approval: required
  target: personal-adapter
```

The budget and thresholds are examples, not measured recommendations; calibrate to sample size and GPU. Translate into pinned CLI parameters, record resolved args, image digest, package versions, hardware/device, seed, model/tokenizer/template, data split, training logs, raw responses, metrics, timestamps, failure state and artifact hashes. Keep existing experiment API versions compatible; distinguish `new-request` observations, offline replay, actual chat traces and training observations. Do not claim internal activations from normal chat traces.

```mermaid
flowchart TD
  C[Opt-in corrections + task results] --> D[Curated versioned dataset]
  D --> T[MS-SWIFT candidate adapter training]
  T --> V[Independent baseline vs candidate eval]
  V --> Q{Quality / security / budget gates pass?}
  Q -- No --> X[Reject; preserve active version]
  Q -- Yes --> A[Human approval]
  A --> P[Atomic per-account activation]
  P --> M[Observe live task and resource metrics]
  M --> R{Regression or abuse?}
  R -- Yes --> X2[Rollback to last-known-good]
  R -- No --> C
```

### SEAL progression

1. Collect explicit corrections or deterministic tool outcomes; redact and deduplicate, keep train/validation/held-out splits separate. Do not indiscriminately train on production chats. Validate generated examples against authoritative references/tests.
2. Begin with ordinary supervised LoRA/QLoRA. Optionally add GEPA for prompt and agent policy improvement without weight updates. Compare both against memory/RAG and unchanged base.
3. Allow the model to propose learning examples and training directives under a fixed schema and budget; the controller rejects arbitrary executable directives. Train an isolated candidate via SWIFT. This is **SEAL-inspired**, not reproduction of SEAL.
4. Reproduce the original SEAL experiment on a compatible small model in a separate worker; it trains a self-edit policy using downstream performance after adaptation as reward. Integrate its output only after compatibility and repeatability checks. No autonomous promotion, arbitrary self-modification of Ferry code or mutation of resident global weights. Full SEAL may require multiple training/rollout cycles and upstream refactoring [17].

## 9. Verification, compute economics and release gates

Use frozen, independently held-out task suites, fixed prompts/templates, tokenizer and sampling parameters, repeated seeds where feasible and comparable runtime settings. Record candidate and baseline artifact identities. Prefer deterministic compiler/unit test results, static analysis and schema/tool checks; a judge model is a supplementary signal and should not be the same sole evaluator that generated training material. Sandbox generated code with no secrets, host mounts or network, enforce time/memory limits. Avoid test leakage and reward hacking; include adversarial and cross-tenant tests.

Track task success, pass@k, OOD generalization, edit locality/generality, forward/backward transfer and average forgetting. Measure BWT/FWT from a predeclared task-by-training-stage score matrix (including untrained baselines for FWT), not from anecdotal chats. KL and CKA are diagnostics requiring compatible logits/activations; define ECE confidence/target and binning explicitly. Score missing results as missing, not zero or pass; fail qualification if required data are absent. Report uncertainty (paired bootstrap or repeated-seed dispersion), test count and individual failures. Compare resources as well as accuracy.

Illustrative release gates: target task success +5 percentage points relative to current adapter; general suite no more than −2 pp; no critical regression or tenant leakage; latency/VRAM within deployment budget; reproducible manifest and artifact validation; independent human approval. Thresholds must be calibrated before the first release, and should not be treated as statistically significant without adequate test size. Evaluate on the actual serving backend with the intended quantization and adapter. Rollback must be tested before promotion.

| Expense driver | Measurement / control |
|---|---|
| Training compute | GPU-hours, peak VRAM, wall time, samples/tokens, failures; one bounded job first |
| RL / SEAL | Rollout and update counts, verifier time, generated tokens, teacher/worker residency; cap iterations |
| Inference | Concurrent tenants, p50/p95 latency, throughput, queue wait, KV/cache behavior, GPU utilization |
| Energy / monetary cost | kWh = average measured wall power (kW) × hours; cost = kWh × local tariff; add rented GPU hourly cost if applicable, plus storage |
| Engineering expense | Actual hours for integration, maintenance, qualification, offline packaging and upgrades |
| Benefit | Improvement in held-out task success per GPU-hour and engineering hour; report retention separately |

Example only: a 300 W measured system average for 2 h consumes 0.6 kWh; at €0.35/kWh electricity is €0.21, excluding hardware/depreciation. No hardware specification, tariff or budget was supplied, so no absolute project cost/VRAM estimate is asserted. Quantization, batch size, context length, target modules and optimizer determine feasibility. Initially benchmark a small supported instruct model on the available hardware, then scale only if task quality requires it.

## 10. Implementation roadmap and merge gates

| Phase | Deliverable | Acceptance / stop condition |
|---|---|---|
| P0 — stabilize current branch | Preserve existing hook, controller/run formats; fail-closed auth; telemetry migration prerequisites | Existing CLI/Docker/CPU/GPU conformance; cross-account access tests; no global mutations; archive verified |
| P1 — inference and consolidation | Optional vLLM profile + ownership routing; OpenLIT default; disable Langfuse after migration | Two distinct adapters served concurrently on one resident base; unauthorized aliases/endpoints denied; eviction/restart/rollback; offline backup/restore; trace reconciliation |
| P2 — research MVP | MS-SWIFT local UI/CLI worker, SFT/LoRA/QLoRA, local eval suite, manifests, personal memory and GEPA job as needed | Train one candidate, compare held-out results, export and serve adapter, promote and roll back; one reproducible offline workflow |
| P3 — broaden native methods | DPO, GRPO/RLVR, DoRA/ReFT experiments, bounded parameter sweeps and distillation | Each new method beats or usefully complements baseline within resource limits; no unsupported adapter silently published |
| P4 — advanced research | SEAL reproduction, targeted editing, activations, merges, continual learning metrics | Reproduce upstream reference; qualify model/backend; independently evaluate and document retention/locality and cost |

Do not hold the current branch merge until P4. If the branch's existing tests still fail, resolve/triage those failures separately. Keep experimental features optional and explicit, with no change to default lightweight operation. Add a capability registry keyed by backend/model/device/version to prevent invalid method selection. Document offline cache prep for HF files, adapters, datasets, Python wheels, OCI images, evaluation assets and license notices. Pin releases and SHA digests, disable remote telemetry/downloads, test restoration and offline execution on a disconnected host. Backup secrets and private artifacts with access control; document deletion/retention. Check licenses for all model/data/code artifacts and redistribution; do not assume one framework license covers downstream models.

## 11. Sources and verification boundaries

Sources checked 2026-12-05. Upstream documentation may be ahead of the pinned images. No deployment, hardware benchmark, source-tree audit or end-to-end integration test was performed. The branch tree view was inaccessible; the raw README, insight and research documents were available. The uploaded research landscape explicitly warns that its newest paper links and claims have not been independently reverified; rows labeled R or ? preserve those leads without treating them as implemented features. Scores, role names, config examples, thresholds, phases and diagrams are proposal decisions, not existing implementation. Specialist job integration is deliberately conditional, not a promise of turnkey support.

1. [Local AI Ferry README, llm-research](https://raw.githubusercontent.com/lfech/local-ai-ferry/llm-research/README.md)
2. [Existing insight documentation](https://raw.githubusercontent.com/lfech/local-ai-ferry/llm-research/docs/insight.md)
3. [Existing live research documentation](https://raw.githubusercontent.com/lfech/local-ai-ferry/llm-research/docs/research.md)
4. [MS-SWIFT repository and current capabilities](https://github.com/modelscope/ms-swift)
5. [MS-SWIFT quick start, versioned example](https://swift.readthedocs.io/en/v3.11/GetStarted/Quick-start.html)
6. [MS-SWIFT Web UI](https://swift.readthedocs.io/en/v3.7/GetStarted/Web-UI.html)
7. [MS-SWIFT evaluation](https://swift.readthedocs.io/en/v4.2/Instruction/Evaluation.html)
8. [MS-SWIFT custom rewards](https://swift.readthedocs.io/en/latest/Instruction/GRPO/DeveloperGuide/reward_function.html) and [parameters](https://swift.readthedocs.io/en/latest/Instruction/Command-line-parameters.html)
9. [vLLM LoRA serving](https://docs.vllm.ai/en/stable/features/lora/)
10. [vLLM security](https://docs.vllm.ai/en/latest/usage/security/)
11. [OpenLIT source](https://github.com/openlit/openlit) and [self-hosted features](https://openlit.io/pricing)
12. [OpenLIT enterprise feature boundaries](https://openlit.io/enterprise)
13. [Rauthy bootstrap](https://sebadob.github.io/rauthy/config/bootstrap.html)
14. [OpenLIT evaluations](https://docs.openlit.io/latest/openlit/evaluations/overview)
15. [Langfuse experiment comparison — migration reference](https://langfuse.com/docs/evaluation/experiments/compare-experiments)
16. [Langfuse evaluation and datasets — migration reference](https://langfuse.com/docs/evaluation/overview)
17. [Original SEAL paper](https://arxiv.org/abs/2506.10943) and [implementation](https://github.com/Continual-Intelligence/SEAL)
18. [DSPy GEPA](https://github.com/stanfordnlp/dspy/blob/main/docs/docs/diving-deeper/gepa-in-depth.md)
19. [EasyEdit](https://github.com/zjunlp/EasyEdit)
20. [NNsight](https://github.com/ndif-team/nnsight) and [TransformerLens](https://github.com/TransformerLensOrg/TransformerLens)
21. [MergeKit methods](https://github.com/arcee-ai/mergekit/blob/main/docs/merge_methods.md) and [evolutionary merging](https://github.com/arcee-ai/mergekit/blob/main/docs/evolve.md)
22. User-supplied `ai_model_adaptation_and_self_improvement(1).md`, sections 1–11, especially its explicit verification caveats. Source for technique inventory, not evidence of implementation or comparative efficacy.
