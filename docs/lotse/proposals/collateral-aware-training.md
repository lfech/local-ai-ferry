# Lotse: collateral-aware training modules for MS-SWIFT

2026-12-30 · Design and plan; the first modules are implemented, nothing is measured yet ·
[Project overview](../README.md) · [Results of the subspace study](done/controllable-subspaces.md#results)

## Goal

Lotse is the custom training backend of Luntu and `loaf` in [Local AI Ferry](../../../README.md). Its
modules replace single steps of the classical MS-SWIFT training loop with methods published since June 2026 and with
what the [subspace study](done/controllable-subspaces.md#results) found. The aim follows ferry's
[advanced-training goal](../../proposals/advanced-training.md#goal): teach a small local model
(Qwen3-0.6B, later 1.7B) an internal knowledge base through continued pre-training and SFT on one 16 GB GPU, and lose as
little as possible of what the model already knows.

- **One launcher, no plugin file:** `python -m lotse train pt|sft|rlhf --config C.json -- <swift arguments>` takes the
  arguments of `swift pt|sft|rlhf` unchanged. Lotse registers its optimizer, callback and loss under the name
  `lotse` in MS-SWIFT's own maps, so `external_plugins` stays refused and the checkpoints stay plain.
- **Every module can be left out.** With no module chosen the launcher runs plain MS-SWIFT.
- **No image is rebuilt.** Lotse is pure Python on top of what the `loaf/swift` worker image already holds
  (MS-SWIFT 4.6.2, torch 2.14, transformers 5.26, peft 0.22). Luntu mounts it read-only into the worker.

## How the papers were found

- **Search:** queries to the arXiv API, limited to cs.LG and cs.CL from 2026-06-01 to 2026-12-30. The topics were
  optimizers, Muon, pre-training, local learning, zeroth-order and evolution strategies, self-distillation, forgetting
  and continual learning, LoRA and PEFT, losses, test-time training, data selection, hypernetworks and Fisher methods.
- **Screening:** 929 distinct papers; titles were screened by hand, and 27 abstracts were read in full.
- **Limit:** every claim below comes from an **abstract**, not from the full paper or a rerun. The search covers arXiv
  only, so papers published only at venues are missing.

## Ranking

Each idea is scored from 1 to 3 on the three criteria of the request:

| Criterion | 1 | 2 | 3 |
| --- | --- | --- | --- |
| **N**ovelty of the idea | A variant of a known method | A new mechanism inside a known workflow | A new kind of training |
| **D**istance from the standard workflow | A setting or a few lines | An extra step or constraint | A different loop, objective or model state |
| **P**roof that it beats the standard | One setting, small models, or contested | Several settings, one paper | Several model families and an independent second source |

**Fit** is not part of the score. It says whether the idea helps ferry's goal: fine-tuning and continued pre-training
inside MS-SWIFT on 16 GB. An idea needs a score of at least 6 and a fit to be chosen.

| # | Idea | Paper (date) | N | D | P | Sum | Fit | Chosen |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **Grafting:** learn the update on an earlier checkpoint (the base model), apply it scaled to the post-trained model | [2610.05872](https://arxiv.org/abs/2610.05872) (Oct 5) | 3 | 3 | 2 | 8 | High: ferry has Qwen3-0.6B-Base and Qwen3-0.6B | Yes |
| 2 | **Dominant-layer zeroth-order:** forward-only fine-tuning of one layer | [2606.05516](https://arxiv.org/abs/2606.05516) (Jun 3) | 3 | 3 | 1 | 7 | Low: compared only with other zeroth-order methods; first-order LoRA fits in 16 GB | No |
| 3 | **Function-space protection (FORA):** keep the update away from the input directions that a capability uses | [2606.31092](https://arxiv.org/abs/2606.31092) (Jun 30) | 3 | 2 | 2 | 7 | High | Yes, merged with 4 |
| 4 | **Forgetting follows the K-FAC Fisher form** `tr(ΔWᵀ G ΔW Σ)`; removing the main input subspace of general text from every update cuts forgetting ninefold | [2612.02912](https://arxiv.org/abs/2612.02912) (Dec 2) | 2 | 2 | 3 | 7 | High; the same quantity as this repo's EK-FAC price | Yes, merged with 3 |
| 5 | **Evolution strategies** instead of policy gradients | [2608.27351](https://arxiv.org/abs/2608.27351), [2609.10980](https://arxiv.org/abs/2609.10980), [2611.29795](https://arxiv.org/abs/2611.29795) | 3 | 3 | 1 | 7 | Low: policy gradients lead on short-horizon tasks; no reward-based training is planned yet | No |
| 6 | **Shared-output local learning (SOLO)**, without a global backward pass | [2609.35440](https://arxiv.org/abs/2609.35440) (Sep 28) | 3 | 3 | 1 | 7 | None: pre-training from scratch only; [2610.04867](https://arxiv.org/abs/2610.04867) reports a loss gap | No |
| 7 | **Hypernetwork knowledge injection:** a network writes the LoRA adapter for a corpus of facts | [2607.19604](https://arxiv.org/abs/2607.19604) (Jul 21) | 3 | 3 | 1 | 7 | Low: needs tens of millions of question and answer pairs | No |
| 8 | **Higher Adam epsilon only for the output head:** forgetting sits in the output rows of tokens the new corpus lacks | [2610.09835](https://arxiv.org/abs/2610.09835) (Oct 7) | 2 | 1 | 3 | 6 | High where the head or embeddings train (CPT, full fine-tuning) | Yes |
| 9 | **Cumulative Fisher Protection (CFP):** a closed-form shrinkage of the total displacement, strongest where the protected behavior is sensitive | [2612.44069](https://arxiv.org/abs/2612.44069) (Dec 28) | 2 | 2 | 2 | 6 | High; also works on a finished model | Yes |
| 10 | **Spaced repetition of replay examples** (SM-2 schedule from per-example perplexity) | [2608.17530](https://arxiv.org/abs/2608.17530) (Aug 18) | 2 | 2 | 2 | 6 | High: ferry plans replay mixing (G8) | Yes, phase 2 |
| 11 | **Auxiliary views:** reformulations of the source text teach facts better than paraphrases | [2609.04180](https://arxiv.org/abs/2609.04180) (Sep 3) | 2 | 2 | 2 | 6 | High, but it is a data stage | Recommend for ferry's SFT data stage |
| 12 | **Self-distillation from a demonstration-conditioned teacher**, with an information budget (iSDFT) or trust region (TRSD) | [2609.24646](https://arxiv.org/abs/2609.24646), [2612.08430](https://arxiv.org/abs/2612.08430) | 2 | 3 | 1 | 6 | Medium: needs generation; [2610.05872](https://arxiv.org/abs/2610.05872) and [2607.10805](https://arxiv.org/abs/2607.10805) report collapse of reasoning | Phase 3, research only |
| 13 | **Bottom singular subspace (SST)** or **selected singular-vector channels (SVC)** | [2610.22293](https://arxiv.org/abs/2610.22293), [2610.11076](https://arxiv.org/abs/2610.11076) | 2 | 2 | 2 | 6 | High, but overlaps with 3 | No: FORA's ablation favors directions from the capability over directions from the weights |
| 14 | **Microfitting:** one cached adapter per document | [2611.20258](https://arxiv.org/abs/2611.20258) (Nov 15) | 2 | 3 | 1 | 6 | Later: needs per-request adapters (ferry item 6) | No |
| 15 | **Tangent-kernel diagnostic:** rank which capabilities will move, before training | [2612.28623](https://arxiv.org/abs/2612.28623) (Dec 17) | 2 | 1 | 2 | 5 | Measurement | As an instrument |
| 16 | **Leverage:** what a unit of weight change buys, against random directions | [2610.37719](https://arxiv.org/abs/2610.37719) (Oct 27) | 2 | 1 | 2 | 5 | Measurement | As an instrument |
| 17 | Muon for continual LoRA | [2609.24678](https://arxiv.org/abs/2609.24678) | 1 | 1 | 2 | 4 | MS-SWIFT has it; [2611.19419](https://arxiv.org/abs/2611.19419) and [2611.03633](https://arxiv.org/abs/2611.03633) find no gain in distillation and fine-tuning | Existing `--optimizer muon` only |
| 18 | Over-amplified directions: shrink selected update directions after training | [2612.03595](https://arxiv.org/abs/2612.03595) | 2 | 1 | 1 | 4 | RoBERTa only | No |
| 19 | Momentum history causes forgetting; reset it | [2610.03940](https://arxiv.org/abs/2610.03940) | 2 | 1 | 1 | 4 | Diagnostic | No |
| 20 | Effective-rank regularizer for LoRA | [2611.17191](https://arxiv.org/abs/2611.17191) | 1 | 1 | 2 | 4 | High, small gain | No |

The newest ideas, ranks 2 and 5 to 7, score high on novelty and distance but have little proof of beating the standard
workflow, and they do not fit fine-tuning on one GPU. They stay out of the system.

## More modules for experimentation

A second screening on 2026-12-30 read 40 more abstracts from the same search. For experiments the bar is lowered from 6
to 5 points when the fit is high, because a single-module experiment is cheap and a negative result is still a result.
Scores as in the table above.

| # | Idea | Paper | N | D | P | Sum | Fit | Module |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 21 | **Replay on demand:** new rows by remaining learning potential and replay rows by observed forgetting compete for each batch | [2609.40089](https://arxiv.org/abs/2609.40089) | 2 | 2 | 2 | 6 | High: replaces a fixed replay share | M16 |
| 22 | **Dual-null LoRA:** updates in the null space of the chat behaviour of an instruct model | [2612.25563](https://arxiv.org/abs/2612.25563) | 3 | 2 | 1 | 6 | Medium: SFT on instruct models | M15 |
| 23 | **Mix Merge:** average checkpoints of runs that differ only in their data mixture | [2612.34421](https://arxiv.org/abs/2612.34421) | 2 | 2 | 2 | 6 | High: the parallel experiments produce such runs | M18 |
| 24 | **Speculative self-distillation:** a teacher that sees the document corrects the closed-book student only where they diverge | [2611.12016](https://arxiv.org/abs/2611.12016) | 2 | 3 | 1 | 6 | High: knowledge internalization is the goal; needs generation | M19, phase 3 |
| 25 | **Curvature-whitened LoRA start (ULoRA)** | [2607.26247](https://arxiv.org/abs/2607.26247) | 2 | 1 | 2 | 5 | Medium: aims at task accuracy, not retention; reuses M0 | M11 |
| 26 | **Terminal shrinkage averaging** of the last checkpoints | [2609.25482](https://arxiv.org/abs/2609.25482) | 2 | 1 | 2 | 5 | High: free; tested only in pre-training from scratch | No |
| 27 | Condition numbers choose LoRA matrices (κ-LoRA); activation saliency chooses a sparse support (Super) | [2607.22489](https://arxiv.org/abs/2607.22489), [2607.09287](https://arxiv.org/abs/2607.09287) | 2 | 1 | 1 | 4 | Baselines for layer placement | Comparison arms |
| 28 | Muon learns facts better than Adam (theory) | [2610.02798](https://arxiv.org/abs/2610.02798) | 2 | 1 | 1 | 4 | MS-SWIFT has `--optimizer muon` | Comparison arm |

Not chosen: pre-training from scratch only (2611.11598, 2611.32199, 2609.34681), a learned policy too large for the gain
(2610.36734), a sparse autoencoder that Qwen3 lacks (2606.26629), vision-language only (2606.16256, 2608.11758) and
inference instead of training (2610.11132).

## What the subspace study contributes

The [study](done/controllable-subspaces.md#results) and the recent papers point in the same direction:

| Finding here | The same finding in recent work |
| --- | --- |
| **The place of an update matters most:** regions chosen by their cost had 6 % of the side effects of random ones | Forgetting is governed by where the update falls relative to general text, not by how far it moves ([2612.02912](https://arxiv.org/abs/2612.02912)) |
| **The Fisher metric with an EK-FAC prior** cut side effects to a fifth of the diagonal metric | The K-FAC form `tr(ΔWᵀ G ΔW Σ)` predicts forgetting for held-out optimizers; the diagonal form and KL do not ([2612.02912](https://arxiv.org/abs/2612.02912)) |
| **LoRA in the chosen region was as good as the full method** | Placement can be a step before training, with an ordinary optimizer |
| Feedback and rotations gave **no gain** | Left out |
| Predicted side effects were **4.5 times too low** | Use the price to rank and to watch, not as an absolute limit |

Two parts carry over: the **statistics** `Σ` (input second moments) and `G` (output gradient second moments) per linear
layer on general text, and the **predicted collateral** as a measure.

## The training loop and its slots

A **slot** is one step of the classical loop that a module can take over. A slot holds at most one module: modules of
one slot are alternatives, modules of different slots combine. This one rule makes every module a single element that
can be tested alone, and keeps the user interface simple. **Instruments** (statistics) replace nothing and are
added by Lotse when a module needs them.

```mermaid
flowchart TB
  subgraph before[Before training, once]
    REF[(Reference text)] --> M0[[M0 statistics: Σ and G per layer]]
    DATA[data: every row] --> PLACE[placement: LoRA on all-linear]
    PLACE --> INIT[init: random A, zero B<br/><i>M11 curvature start</i>]
  end
  subgraph step[Every step]
    BATCH[batch: shuffled, fixed replay<br/><i>M6b spaced replay · M16 replay on demand</i>] --> FWD[forward]
    TGT[target: the data's tokens<br/><i>M8 · M19 self-distillation</i>] -.-> LOSS
    FWD --> LOSS[loss: cross-entropy, every token alike]
    LOSS --> BWD[backward]
    BWD --> OPT[optimizer: AdamW<br/><i>M2 damped head</i>]
    OPT --> DIR[update direction: as the optimizer made it<br/><i>M3 protected inputs · M15 dual-null</i>]
    DIR -->|next step| BATCH
  end
  subgraph after[After training]
    EST[result: last weights] --> PB[pull-back: none<br/><i>M5 Fisher pull-back</i>]
    PB --> TR[target model: the trained one<br/><i>M4 grafting onto the instruct model</i>]
  end
  subgraph outer[Across runs]
    RUNS[keep the best run<br/><i>M18 Mix Merge</i>]
  end
  INIT --> BATCH
  DIR --> EST
  TR --> EXPORT[Luntu: evaluate, export to Ollama]
  EXPORT --> RUNS
  M0 -.-> INIT & DIR & PB
```

Plain boxes show the classical step, italics the modules that can take the slot. Dotted lines show who reads the
reference statistics.

| Slot | Classical MS-SWIFT | Modules | Hook into MS-SWIFT | State |
| --- | --- | --- | --- | --- |
| init | random A, zero B | M11 curvature start ([2607.26247](https://arxiv.org/abs/2607.26247)) | callback | planned |
| batch | shuffled rows, fixed replay share | M6b spaced replay ([2608.17530](https://arxiv.org/abs/2608.17530)), M16 replay on demand ([2609.40089](https://arxiv.org/abs/2609.40089)) | callback | planned |
| target | the data's tokens | M8 proximal and M19 speculative self-distillation | loss | planned, research only |
| optimizer | AdamW, one rate and epsilon | **M2 damped head** ([2610.09835](https://arxiv.org/abs/2610.09835)); Muon as a comparison arm | `--optimizer lotse` wraps the chosen optimizer | M2 experimental |
| gradient | the update as made | **M3 protected inputs** ([2612.02912](https://arxiv.org/abs/2612.02912), [2606.31092](https://arxiv.org/abs/2606.31092)), M15 dual-null | after each optimizer step | M3 experimental |
| pullback | as trained | **M5 Fisher pull-back** ([2612.44069](https://arxiv.org/abs/2612.44069)) | after the run, on the final checkpoint | experimental |
| transfer | the trained model | **M4 grafting** ([2610.05872](https://arxiv.org/abs/2610.05872)) | after the run, writes a full model | experimental |
| merge | keep the best run | M18 Mix Merge ([2612.34421](https://arxiv.org/abs/2612.34421)) | across runs | planned |
| instruments | none | **M0 statistics** | before the run | ready |

The full list with every parameter is the manifest: `python -m lotse manifest`, from
[manifest.py](../../../python-package/src/loaf/data/lotse/lotse/manifest.py).

### How the implemented modules follow their papers

A research pass read the full text of the papers behind the implemented modules (2026-12-30). Where Lotse deviates,
the module says so in its description.

| Module | Rule in Lotse | Paper | Deviation |
| --- | --- | --- | --- |
| M3 | Before training and after every step `A ← A − A Q Qᵀ`, Q the top eigenvectors of Σ holding 90 % of its energy | 2612.02912: the same, energy 0.90 to 0.95, Llama-3.2 1B/3B | Full training projects the step's update the same way: Lotse's extrapolation, untested in the paper |
| M2 | AdamW group with ε = 1e-4 for the output projection (with tied embeddings the shared table) | 2610.09835: the same; forgetting fell 39 to 68 % in 7 stable settings | None. No effect when the head is frozen, so only full training is offered |
| M5 | Diagonal: `ΔW ← ΔW / (1 + c·g_i·s_j)` with the K-FAC diagonal; c by bisection so that the chosen share of the change's norm stays | 2612.44069: the same post-hoc protocol with a per-sequence diagonal Fisher, shares 0.5 and 0.25 | Diagonal from Σ and G instead of sequence gradients. For LoRA a Kronecker product form `(I+aG)⁻¹ B · A (I+aΣ)⁻¹` keeps the rank; a heuristic, not the paper's form |
| M4 | `θ_instruct + λ(θ_trained − θ_start)`; for LoRA the change is `s·B·A` | 2610.05872: the same, full fine-tuning of Qwen3-1.7B/8B | The optional mask of the most sensitive directions is not implemented yet |

## Experiments: every module alone, in parallel

Each module is first tested **alone against the plain run**, in its own small experiment. The arms are independent, so
they can run side by side, and the arrangement itself checks the modularity: a module that needs another module, or that
changes something outside its slot, shows up as a failed null test or an arm that cannot run alone.

```mermaid
flowchart LR
  BASE[Plain run<br/>Qwen3-0.6B-Base, LoRA r 16,<br/>one corpus, 3 seeds] --> A2[+ M2 full] & A3[+ M3] & A5[+ M5] & A4[+ M4] & AX[+ arms of later modules]
  A2 & A3 & A5 & A4 & AX --> EVAL[One evaluator:<br/>gain on held-out questions,<br/>KL on the replay slice,<br/>two benchmarks, GPU time]
  EVAL --> SCREEN{Survives?<br/>forgetting ≤ 0.8 × plain<br/>at gain ≥ 0.97 × plain}
  SCREEN -->|yes| COMBINE[Greedy combination,<br/>one slot at a time;<br/>leave-one-out]
  SCREEN -->|no| REPORT[Negative result reported]
  COMBINE --> CONFIRM[Confirm on Qwen3-1.7B]
```

**Guarantees that the parallel layout checks**

1. **Null test:** with the strength at 0, or the module off, a run is identical to the plain run with the same seed.
   Lotse's tests check this per module (for example a run with the statistics, which only read, equals plain).
2. **One slot each:** the configuration refuses two modules in one slot, and a module registers only its own hook.
3. **Same instruments:** all arms read the same statistics file (cached by model and reference text digest) and are
   scored by the same evaluator.
4. **Order independence:** a combination of modules from different slots gives the same result in any order of
   registration (to be tested with the first combination).

**Setup, thresholds drafted before any run (for the author to confirm)**

- Model: Qwen3-0.6B-Base for continued pre-training, Qwen3-0.6B for SFT and as the grafting target.
- Data: one internal-style corpus of about 1 M tokens with held-out questions split by document; reference text for
  the statistics and the KL: ferry's pinned Khan Academy slice of cosmopedia.
- Budget per arm: same steps, same learning-rate search (3 values) for plain and module, 3 seeds; about 10 to 15 minutes
  per run on the 16 GB GPU, two runs side by side. The screen is about 5 arms × 3 seeds × 3 rates ≈ 45 runs, 6 to 9 GPU
  hours.
- A module survives if its forgetting (KL to the start model on the replay slice) is at most 0.8 times the plain run's at
  an equal gain (gain at least 0.97 times plain), with the 95 % interval of the paired ratio below 1. The combination
  counts if it beats the best single module.

## Luntu: choosing modules with the training type

The step card already holds the training type (recipe), the base model, the data and five settings. Modules join it as
one more quiet line, **Lotse**, that opens a panel shaped like the loop. The panel only offers what fits the step's
training type, so the choice of type and modules can never contradict each other.

```text
┌ 2  Fine-tuning (SFT, LoRA) ────────────────────────────────────────────────────── ✕ ┐
│ Base model [Qwen3-0.6B ▾]  Datasets [faq.jsonl]  Evaluation [Hold out 5 % ▾]  Epochs [3]  Batch [auto 4×4] │
│ Learning rate 1e-4 · Max length 2048 · Global batch 16 · LoRA rank 8 · Stop early after [off]              │
│ Lotse  ⚓ Protected inputs · Pull-back   [Change…]                                             (2 + 1 auto) │
│ ...                                                                                                         │
│ ┌ Before ─────────────────┐ ┌ Every step ─────────────────────────┐ ┌ After ──────────────────────────┐ │
│ │ Where to train           │ │ Loss       (•) Cross-entropy         │ │ Result     (•) Last weights      │ │
│ │ (•) all-linear           │ │                                      │ │                                  │ │
│ │                          │ │ Optimizer  (•) AdamW                 │ │ Pull-back  ( ) none              │ │
│ │                          │ │            ─ Damped head: needs full │ │            (•) Fisher pull-back  │ │
│ │ Reference text           │ │ Direction  ( ) as made               │ │              Kept share [0.5]    │ │
│ │ [cosmopedia slice ▾]     │ │            (•) Protected inputs      │ │ Target     (•) this model        │ │
│ │ + Statistics (auto)      │ │              Energy [0.9]            │ │            ( ) Graft onto …      │ │
│ └──────────────────────────┘ │                                      │ └──────────────────────────────────┘ │
│                              └──────────────────────────────────────┘                                      │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Driven by the manifest.** Luntu reads `lotse manifest` once per Lotse version; slots, modules, parameters, ranges
  and help texts come from there. Nothing about a module is hard-coded in Luntu.
- **Compatible by construction.** A module whose `commands` or `methods` do not include the step's recipe is shown
  greyed with the reason ("needs full training"), like an unavailable recipe in the recipe picker. A slot without any
  fitting module is hidden. Only `ready` and `experimental` modules are offered; experimental ones carry a badge.
- **Changing the training type** keeps the modules that still fit and lists the dropped ones in a notice under the
  line ("Damped head was removed: it needs full training"), instead of the silent reset of the other settings.
- **Instruments are automatic:** choosing a module that needs the statistics adds them, marked "auto", with a reference
  text selector (default: the pinned replay slice).
- **Parameters** of a chosen module appear inline under it, at most two, the rest in Advanced under a group "Lotse";
  the YAML view shows them under a `lotse:` key.
- **Presets** may carry a `lotse` block beside the overrides; built-in presets per command offer bundles such as
  "Protect knowledge" (M3 + M5).
- **Run detail and comparison** show the modules of a run, its `lotse.json` record, and chart its `lotse_*` values
  beside the loss.
- **Without Lotse installed** the line does not appear and nothing else changes.

## Integration into loaf, without rebuilding images

The last step, after the modules are measured. Based on a map of ferry's code (2026-12-30):

1. **Install:** `loaf` copies a Lotse release (wheel contents or source folder, pinned by digest) into the subpath
   `lotse/` of the training volume, behind a switch `[luntu] lotse = false`. A `models-training` export carries it to
   offline hosts. No image changes; the small `loaf/luntu` image needs Luntu's own code changes only.
2. **Worker:** a job with modules mounts that subpath read-only at `/opt/lotse` with `PYTHONPATH=/opt/lotse`, and
   `workers/train.py` runs `python3 -m lotse train <command> --config /out/lotse.json -- <argv>` instead of
   `swift <command> <argv>`. The runner's Docker proxy already allows read-only subpaths of the training volume.
3. **Job and plan:** `job["lotse"]` beside `arguments`, validated against the manifest in `validate_job` (command,
   method, slots, parameter ranges); repeat and resume carry it, the run manifest (RUI-14) records it with the Lotse
   version and digest.
4. **Statistics cache:** a folder in the training volume per account, keyed by model and reference digest, so runs share
   the measurement.
5. **Metrics:** Luntu's metric reader learns the `lotse_*` keys.
6. **Export:** unchanged. Lotse's checkpoints are plain adapters or full weights; `args.json` names `optimizer:
   lotse`, which export and promotion do not read.

## Order

1. Done: manifest, configuration, launcher, M0, M2, M3, M4, M5, tests; end-to-end runs on a tiny
   model through MS-SWIFT 4.6.2 for LoRA, full training and continued pre-training.
2. Next: statistics on Qwen3-0.6B, the experiment harness and the single-module screen.
3. Then the remaining modules of the screen (M16, M11), and M4's mask.
4. Luntu's panel and the integration into loaf.
5. M8, M19 and M18 only if the screen leaves a gap.

## Decisions for the author

1. **Ferry RES-2** says loaf adds no training code of its own. Lotse is a separate project that loaf only installs and
   mounts, but the requirement should say so before the integration.
2. **Reference text:** recommended the pinned cosmopedia slice; the downloaded `zli12321/Wiki` set has its stopwords
   removed and is a poor stand-in.
3. **Thresholds** of the screen as drafted above.
4. **Presets with modules:** a `lotse` block in presets changes the preset format of ferry.
5. Taken as system engineer decisions on 2026-12-30, within the request: the package lives here under `python-package/`;
   M2 uses ε = 1e-4 on the output projection only; M5 uses the diagonal form for full training and the Kronecker form
   for adapters; M3 for full training ships as experimental.

## Sources

All on arXiv. Dates are those of the first version.

- [2610.05872](https://arxiv.org/abs/2610.05872) Off-Policy Merging Beats On-Policy Self-Distillation for Continual Learning
- [2606.31092](https://arxiv.org/abs/2606.31092) Fora: From Weight-Space to Function-Space Protection in Capability-Preserving Fine-Tuning
- [2612.02912](https://arxiv.org/abs/2612.02912) What Predicts Forgetting in LoRA Fine-Tuning Across Optimizers
- [2610.09835](https://arxiv.org/abs/2610.09835) A Deafening Silence: Catastrophic Forgetting Lives in the Output Embeddings of Tokens the Data Never Speaks
- [2612.44069](https://arxiv.org/abs/2612.44069) Where the Policy Moves Matters: Capability Preservation via Cumulative Fisher Protection in Post-Training
- [2608.17530](https://arxiv.org/abs/2608.17530) When to Review: Spaced Repetition for Continual Pre-Training of Language Models
- [2610.02593](https://arxiv.org/abs/2610.02593) Fisher-Guided Submodular Data Selection for Continual Pre-Training of Large Language Models
- [2609.04180](https://arxiv.org/abs/2609.04180) Knowledge Acquisition During Pre-training? Large Language Models Learn Better With Auxiliary Views
- [2609.24646](https://arxiv.org/abs/2609.24646) iSDFT: Information-Proximal Self-Distillation for Continual Learning in LLMs
- [2612.08430](https://arxiv.org/abs/2612.08430) Trust-region Constraint Improves Continual Learning of Self-distillation Fine-tuning
- [2601.19897](https://arxiv.org/abs/2601.19897) Self-Distillation Enables Continual Learning (January 2026, the base of the two above)
- [2607.10805](https://arxiv.org/abs/2607.10805) Diagnosing and Mitigating Thinking Collapse in On-Policy Self-Distillation
- [2606.05516](https://arxiv.org/abs/2606.05516) Dominant-Layer ZO: A Single Layer Dominates Zeroth-Order Fine-Tuning of LLMs
- [2608.27351](https://arxiv.org/abs/2608.27351) Understanding Evolution Strategies for LLM Reasoning
- [2609.10980](https://arxiv.org/abs/2609.10980) EGGROLL, Unrolled: Understanding and Improving Low-Rank Evolution Strategies at Scale
- [2611.29795](https://arxiv.org/abs/2611.29795) Dimension Is Free, Horizon Is Not: When Evolution Strategies Rival Policy Gradients
- [2609.35440](https://arxiv.org/abs/2609.35440) SOLO: Pretraining Billion-Parameter Language Models with Shared-Output Local Learning
- [2610.04867](https://arxiv.org/abs/2610.04867) Greedy Local Learning for Language Model Pretraining: Gaps and Objective Design
- [2607.19604](https://arxiv.org/abs/2607.19604) Scaling Laws for Hypernetwork-Based Knowledge Injection in Large Language Models
- [2611.20258](https://arxiv.org/abs/2611.20258) Microfitting: Continual Learning via Cached Test-Time Training
- [2610.22293](https://arxiv.org/abs/2610.22293) Towards Continual Learning: Mitigating Forgetting With Subspace Tuning
- [2610.11076](https://arxiv.org/abs/2610.11076) Stability-Plasticity Balance via Singular-Vector Selection in LLM Continual Learning
- [2612.28623](https://arxiv.org/abs/2612.28623) Tangent Geometry Structures Fine-Tuning Forgetting
- [2610.37719](https://arxiv.org/abs/2610.37719) What a Weight Update Buys: Leverage Across Training Stages
- [2609.24678](https://arxiv.org/abs/2609.24678) Muon Can Outperform Dedicated Continual Learning Methods
- [2611.19419](https://arxiv.org/abs/2611.19419) Do Pretraining Optimizer Gains Transfer to KL Distillation?
- [2611.03633](https://arxiv.org/abs/2611.03633) Pretraining Data Scale Reverses the Muon-AdamW Fine-Tuning Gap
- [2612.03595](https://arxiv.org/abs/2612.03595) Not Intruders, but Over-Amplified Directions: Rethinking Forgetting in LoRA and Full Fine-Tuning
- [2610.03940](https://arxiv.org/abs/2610.03940) A Step Towards Forgetting: Optimiser History and the Loss of Answer Mass
- [2611.17191](https://arxiv.org/abs/2611.17191) Maximizing Capacity Utilization of LoRA Adapters for Mitigating the Learning-Forgetting Trade-off
