# Third-party evidence for Lotse's modules and candidates

Research date: 2026-12-31. No code was changed and nothing was run.

## How to read this

Ratings:

- **strong**: independently replicated, or widely adopted with measured results;
- **medium**: peer-reviewed, or a well-established lineage, but this claim is not independently replicated;
- **weak**: a single preprint (or our own idea) without outside support;
- **contradicted**: independent results speak against the claimed benefit.

"Authors" marks a claim by the method's own paper; "independent" marks another group's result. A method can sit in a
strong lineage and still be weak itself; the rating is for what Lotse would actually run.

Limits of this review: most statements come from abstracts, search summaries and selected sections, not from reading
every paper in full. "No replication found" means a few searches found none, not that none exists. Pilot remarks
refer to our own single-seed run and are not third-party evidence.

"Target case" below means: LoRA continued pre-training or fine-tuning of a model of about 0.6B on a small domain
corpus.

## Cross-cutting findings

These matter more than any single module.

1. **Tune the plain run first. Rating: strong.** Nine LoRA variants against vanilla LoRA with tuned learning rate,
   batch size, rank and duration end within 1-2% of each other, on Qwen3-0.6B within 0.43%
   ([2602.04998](https://arxiv.org/abs/2602.04998), preprint). An independent peer-reviewed audit with paired seeds
   found 2 of 15 claimed gains supported and 4 reversed
   ([AACL 2026](https://aclanthology.org/2026.aacl-long.291.pdf)).
   *Target case:* any module must beat a plain run whose learning rate was swept, over several seeds.
2. **LoRA learns less and forgets less. Rating: strong.** In continued pre-training and instruction tuning, full
   fine-tuning forgets much more than LoRA, and LoRA at rank 256 approaches full
   ([Biderman et al., TMLR](https://arxiv.org/abs/2405.09673)); an independent comparison also finds LoRA limits
   forgetting most consistently ([2610.09122](https://arxiv.org/abs/2610.09122)). The advantage depends on the
   learning rate: at its own best rate, rank-16 LoRA cut forgetting by only 12% and learned 27% less in one study
   ([2610.09835](https://arxiv.org/abs/2610.09835)).
   *Target case:* compare forgetting at equal gain, never at equal learning rate.
3. **LoRA on all linear layers, learning rate about 10x the full one, modest batch. Rating: strong.**
   [LoRA Without Regret](https://thinkingmachines.ai/blog/lora/), reproduced by Hugging Face with SmolLM3
   ([TRL docs](https://huggingface.co/docs/trl/main/en/lora_without_regret)). It did not measure forgetting.
   *Target case:* this should be the baseline; it also argues against placing adapters on a subset of layers.
4. **Replay of general text is the best supported cure for forgetting. Rating: strong.**
   [Ibrahim et al.](https://arxiv.org/abs/2403.08763) (full training, 405M and 9.6B): Pile loss rose 2.17 to 2.44
   without replay under a weak shift and was 2.23 with 5% replay; under a strong shift 3.56 without and 2.33 with
   25%. They recommend 5% by default. Others agree
   ([Kotha and Liang](https://arxiv.org/abs/2603.04964), [2605.26097](https://arxiv.org/abs/2605.26097),
   [2510.11842](https://arxiv.org/abs/2510.11842)).
   *Target case:* every module should be compared with, and combined with, a small replay share. Where no old data
   exists, text the base model generates itself is a promising substitute, but that is weak evidence so far
   ([2605.26097](https://arxiv.org/abs/2605.26097), [2602.20162](https://arxiv.org/abs/2602.20162)).
5. **Lower learning rate trades adaptation for retention. Rating: strong.** Ibrahim et al. and
   [2605.26097](https://arxiv.org/abs/2605.26097) agree; low rates then need more steps.
6. **Keep AdamW. Rating: medium to strong.** [Fantastic Pretraining Optimizers](https://arxiv.org/abs/2509.02046)
   (ICLR 2026) finds at most 1.4x speed-up over a tuned AdamW at 0.1B, falling to 1.1x at 1.2B, and that is
   pre-training from scratch. For fine-tuning Adam-pretrained models Muon shows no reliable gain
   ([ICML 2026](https://proceedings.mlr.press/v306/qu26e.html),
   [MuonAll](https://arxiv.org/abs/2511.06086), models up to 0.5B: on par).

## Lotse modules

### M1 cost-placement: contradicted
- Source: [2612.02912](https://arxiv.org/abs/2612.02912) measures what predicts forgetting; it does not propose layer
  selection. The selection rule is our own.
- Independent: selection versus random is mixed. On 3B models random placement matched activation-guided placement
  (40.7 +- 2.6 vs 39.8 +- 3.5, [2604.17573](https://arxiv.org/abs/2604.17573)); other preprints find gains from
  layer selection ([2610.11620](https://arxiv.org/abs/2610.11620)). LoRA on all layers is better
  ([LoRA Without Regret](https://thinkingmachines.ai/blog/lora/)).
- Target case: drop; our pilot (share 0.25) was worse on both gain and forgetting.

### M3 input-projection: medium
- Lineage: gradient projection ([GPM, ICLR 2021](https://arxiv.org/abs/2103.09762),
  [O-LoRA](https://arxiv.org/abs/2310.14152), [InfLoRA, CVPR 2024](https://arxiv.org/abs/2404.00228),
  [LoRA-Null, AAAI 2026](https://arxiv.org/abs/2503.02659)). These protect stored earlier tasks, mostly on small
  benchmarks; no independent same-settings benchmark was found.
- Authors: forgetting (WikiText loss rise) 0.112 to 0.012 on Llama-3.2-1B, maths SFT
  ([2612.02912](https://arxiv.org/abs/2612.02912), one author, preprint). The same paper finds that a null-space
  start without constraint during training (LoRA-Null) gives only 20%.
- Target case: the most credible replay-free protection for LoRA, but it may cost learning (our pilot did), and the
  full-training form is untested.

### M5 fisher-pullback: weak
- Lineage: [EWC](https://arxiv.org/abs/1612.00796), Fisher merging, and post-hoc interpolation
  ([WiSE-FT, CVPR 2022](https://arxiv.org/abs/2109.01903)). Uniform interpolation is independently useful for
  language models ([COLM 2025](https://arxiv.org/abs/2504.10478)).
- Authors: [2612.44069](https://arxiv.org/abs/2612.44069), harmful compliance 74.5% to 33.6% (keeping 16% of the
  maths gain) on a 1B model; preprint with MIT code. Lotse's LoRA form is not in the paper.
- Partly against: editing drifted output rows after training recovered under 5% of forgetting, while uniform
  interpolation degraded gracefully and traded learning for retention ([2610.09835](https://arxiv.org/abs/2610.09835)).
  Among replay-free baselines there, L2-to-base cut 11-64% at rising learning cost.
- Target case: our pilot result is large and worth confirming, but it must beat plain down-scaling of the adapter at
  equal gain, which costs one line.

### M6a fisher-selection: weak (lineage medium)
- Lineage: [LESS, ICML 2024](https://arxiv.org/abs/2402.04333) (authors: +2 to 5 points over random),
  [RHO-LOSS, ICML 2022](https://arxiv.org/abs/2206.07137).
- Independent: score-based selection often fails to beat random at scale
  ([EMNLP Findings 2025](https://arxiv.org/abs/2410.09335)); gradient-based selection helps at low budgets and the
  advantage fades with budget ([ICML 2026](https://arxiv.org/abs/2602.14696)).
- Fisher variant: [2610.02593](https://arxiv.org/abs/2610.02593), single preprint.
- Target case: random selection of the same size is the control; expect little unless the corpus is noisy.

### M9 masked-input: medium
- Authors: [2606.06888](https://arxiv.org/abs/2606.06888) (listed for NeurIPS and ICML 2026 sites): small validation
  loss gains at 72M to 1.4B, roughly 1.3x the unique data, in pre-training **from scratch**. No replication; a
  related report points the same way ([2510.04071](https://arxiv.org/abs/2510.04071)).
- Target case: not shown for continued pre-training or LoRA, and it doubles the forward cost. Drop for now.

### M10 tfidf-loss: weak
- Source: [2609.11029](https://arxiv.org/abs/2609.11029), measured memorization, not forgetting.
- Lineage: [Rho-1](https://arxiv.org/abs/2404.07965) (authors: gains in continued pre-training, but it weights by a
  reference model's excess loss, not tf-idf; no replication found).
- Target case: no reason to expect a gain; our pilot was clearly worse. Drop.

### M11 curvature-init: weak for ULoRA, contradicted for data- or weight-driven starts as a class
- Source: [2607.26247](https://arxiv.org/abs/2607.26247), preprint. Relatives:
  [LoRA-GA](https://arxiv.org/abs/2407.05000), [LoRA-One, ICML 2025](https://arxiv.org/abs/2502.01235),
  [PiSSA, NeurIPS 2024](https://arxiv.org/abs/2404.02948).
- Independent: PiSSA's advantage vanishes or reverses under tuned or faithful settings
  ([2602.04998](https://arxiv.org/abs/2602.04998), [AACL 2026](https://aclanthology.org/2026.aacl-long.291.pdf),
  [2610.09122](https://arxiv.org/abs/2610.09122): more retention cost). LoRA-GA and LoRA-One were not audited.
- Target case: expect nothing beyond a tuned random start. Drop.

### M12 component-lr: weak
- Source: [2609.05885](https://arxiv.org/abs/2609.05885), preprint, 7B models. Relative:
  [LoRA+](https://arxiv.org/abs/2402.12354) (adopted, but its ratio is brittle,
  [2610.32142](https://arxiv.org/abs/2610.32142)).
- Target case: aims at task quality only; learning-rate variants tend to vanish under tuning. Drop.

### M13 step-search: medium
- Authors: [ZFO](https://arxiv.org/abs/2610.02190), accepted at NeurIPS 2026, frequent but setting-dependent gains
  over fixed step sizes. No replication; no comparison found with a swept schedule, Prodigy or Schedule-Free.
- Target case: Lotse's version needs three extra forward passes per step, so it costs more time than a short
  learning-rate sweep saves unless runs are tiny. Drop for the time goal.

### M14 self-probe (CPLUS): weak
- Source: [2609.32771](https://arxiv.org/abs/2609.32771), preprint with Apache-2.0 code; authors report less
  forgetting than baselines, especially with few past samples, tested down to Qwen3-0.6B.
- Target case: plausible and on the right model size, but unconfirmed and costly. Park.

### M17 terminal-averaging: weak (lineage medium to strong)
- Lineage: checkpoint averaging is widely used
  ([LAWA](https://arxiv.org/abs/2306.03241), workshop, pre-training).
- Authors: the shrinkage blend ([2609.25482](https://arxiv.org/abs/2609.25482)) gains about 0.001 bits per byte, from
  scratch.
- Target case: no effect expected on short LoRA runs (our pilot saw none); it is nearly free. Keep only as an option,
  off by default.

### M2 head-epsilon: weak
- Source: [2610.09835](https://arxiv.org/abs/2610.09835): 39-68% less forgetting in seven of eight settings, 160M to
  12B, at no learning cost.
- Support for the mechanism, not the result: Adam shifts rare tokens' outputs in theory
  ([2609.37535](https://arxiv.org/abs/2609.37535)). Partly against: the simple "epsilon just shrinks the step"
  arithmetic underpredicted the remaining movement by 5-11x
  ([2610.38169](https://arxiv.org/abs/2610.38169)).
- Target case: full training only; with LoRA and a frozen head it does nothing. Cheap enough to keep for full runs.

### M4 graft: strong for the base-to-instruct transfer, weak for the masked variant
- Independent groups find that weight changes transfer between a base model and its sibling:
  [Shadow-FT](https://arxiv.org/abs/2505.12716) (also with LoRA, smallest model 1B; for example Qwen3-4B maths 71.2
  to 75.9, small or no gain at 1B), [Fine-tuning Transfer](https://arxiv.org/abs/2503.20110),
  [instruction residuals, ICML 2025](https://icml.cc/virtual/2025/48063),
  [Grafting](https://arxiv.org/abs/2610.05872).
- Target case: cheap and well supported when the goal is an instruct model; gains at 0.6B are unproven.

### Planned modules

| Module | Rating | Evidence | Target case |
| --- | --- | --- | --- |
| M6b spaced replay | weak | [2608.17530](https://arxiv.org/abs/2608.17530): 5-37 points recovered; related schedulers, also self-reported ([FOREVER](https://arxiv.org/abs/2601.03938)) | Build plain fixed-share replay first |
| M16 replay on demand | weak | [2609.40089](https://arxiv.org/abs/2609.40089): matches tuned fixed replay; needs a specialist run | Not worth it for one small run |
| M15 dual-null | medium | [2612.25563](https://arxiv.org/abs/2612.25563), NeurIPS 2026 listing; safety only, 1.7-3B | Only for instruct-model safety |
| M8 proximal distillation | weak (base method medium) | [SDFT](https://arxiv.org/abs/2601.19897) (ICML 2026); variants [2609.24646](https://arxiv.org/abs/2609.24646), [2612.08430](https://arxiv.org/abs/2612.08430) | Needs a capable teacher and generation; doubtful at 0.6B |
| M19 speculative distillation | weak | [2611.12016](https://arxiv.org/abs/2611.12016) | As M8 |
| M18 mix-merge | weak (merging medium) | [2612.34421](https://arxiv.org/abs/2612.34421); run merging also helped in [OLMo 2](https://arxiv.org/abs/2501.00656) | Shown at large scale only |

## New candidates

### GradES per-matrix early stopping: weak, speed claim partly contradicted by its own table
- [2509.01842](https://arxiv.org/abs/2509.01842), preprint; no replication found.
- On Qwen3-0.6B (Table 4 of v3): full 6550 s, **LoRA 892 s, LoRA+GradES 907 s**. The headline 7.22x is almost all
  LoRA; GradES added nothing there. With LoRA on 8-14B it saved about 10%; on full training about 1.6x.
- The thresholds were set per model and differ by three orders of magnitude.
- Target case: drop.

### Cut Cross-Entropy and Liger fused linear cross-entropy: strong for memory, medium for speed
- [CCE](https://arxiv.org/abs/2411.09009) (Apple): loss memory 24 GB to 1 MB on Gemma 2 2B; batch size up 1.5-10x
  without losing speed. [Liger](https://github.com/linkedin/Liger-Kernel): vendor claims about 20% throughput and up
  to 60% memory, measured on large multi-GPU setups.
- Adoption: `use_liger_kernel` is in Hugging Face `transformers` and MS-SWIFT; Axolotl ships a
  [CCE plugin](https://axolotl-ai-cloud.github.io/axolotl/docs/custom_integrations.html). No independent speed
  benchmark at 0.6B found.
- Target case: turn on MS-SWIFT's Liger option and measure; same mathematics, so no quality risk. Check that Lotse's
  token-weighted and extra-pass losses still work with the fused loss.

### RHO-LOSS or LESS selection with fewer steps: medium (lineage), saving unproven here
- See M6a. Fewer rows do save steps, but random subsampling saves the same time and is often as good.
- Target case: use a random subset or early stopping instead.

### Replay of general text: strong
- See cross-cutting finding 4. Cost: 5% replay is about 5% more steps for the same number of new tokens.
- Target case: **add it.** It is the best supported gain on forgetting.

### Layer freezing (AutoFreeze, SmartFRZ): medium
- [AutoFreeze](https://arxiv.org/abs/2102.01386): up to 2.55x on BERT with caching.
  [SmartFRZ](https://arxiv.org/abs/2401.16720) (ICLR 2023): mainly vision. Both measured against full fine-tuning,
  not LoRA.
- Target case: LoRA already freezes the weights; freezing adapters in lower layers contradicts the all-layers
  finding. Drop.

### Early stopping on validation: strong as a practice
- In MS-SWIFT (`early_stop_interval`) and Hugging Face. It saves time only if evaluation is rare and cheap: in the
  GradES table, early stopping with validation every 5% made LoRA runs 2-7x **slower** than plain LoRA (their setup,
  authors' baseline). Validation loss can also turn up while task metrics still improve.
- Target case: keep, with a small validation set and few evaluations.

### Frozen-layer activation caching: medium, not applicable to the default
- [Embedding Recycling](https://arxiv.org/abs/2207.04993) (EACL Findings 2023): above 90% training speed-up for
  adapters on top layers of a large encoder.
- Target case: needs a frozen prefix and repeated data. With all-linear LoRA there is none. Drop.

## Summary table

"Outcome" is task gain, "forgetting" is retention, "time" is training wall-clock. + better, - worse, 0 none
expected, ? unknown. These are judgements from the evidence above, not measurements.

| Method | Rating | Independent evidence | Outcome | Forgetting | Time | Verdict on evidence alone |
| --- | --- | --- | --- | --- | --- | --- |
| Replay 1-5% | strong | yes, [link](https://arxiv.org/abs/2603.04964) | 0 | ++ | slightly - | **add** |
| Tuned LoRA baseline, all linear layers | strong | yes, [link](https://huggingface.co/docs/trl/main/en/lora_without_regret) | + | ? | 0 | **keep as reference** |
| M4 graft | strong (transfer) | yes, [link](https://arxiv.org/abs/2505.12716) | + | + (chat) | 0 | **keep** |
| Liger / CCE | strong memory, medium speed | yes (adoption), [link](https://axolotl-ai-cloud.github.io/axolotl/docs/custom_integrations.html) | 0 | 0 | + ? | **add, measure** |
| Early stopping | strong practice | yes, [link](https://arxiv.org/abs/2509.01842) | 0/+ | + | + or - | **keep, sparse eval** |
| M3 input-projection | medium | lineage only, [link](https://arxiv.org/abs/2103.09762) | - ? | ++ | slightly - | **keep** |
| M5 fisher-pullback | weak | interpolation only, [link](https://arxiv.org/abs/2504.10478) | - to 0 | + | slightly - | **keep, test against uniform scaling** |
| M2 head-epsilon | weak | no, [source](https://arxiv.org/abs/2610.09835) | 0 | + (full only) | 0 | keep for full training |
| M17 averaging | weak | lineage only, [link](https://arxiv.org/abs/2306.03241) | 0 | 0 | 0 | keep optional, off |
| M7 monitor, M0 statistics | instruments | not rated | 0 | 0 | - | keep while M3/M5 need them |
| M14 self-probe | weak | no, [source](https://arxiv.org/abs/2609.32771) | ? | + ? | - | park |
| M6a selection | weak | against the lineage's size of gain, [link](https://arxiv.org/abs/2410.09335) | ? | ? | ? | drop |
| M13 step-search | medium | no, [source](https://arxiv.org/abs/2610.02190) | + ? | ? | -- | drop (time) |
| M9 masked-input | medium | no, [source](https://arxiv.org/abs/2606.06888) | 0 ? | ? | -- | drop |
| M1 cost-placement | contradicted | yes, against, [link](https://arxiv.org/abs/2604.17573) | - | - ? | 0 | drop |
| M10 tfidf-loss | weak | no, [source](https://arxiv.org/abs/2609.11029) | - | ? | 0 | drop |
| M11 curvature-init | weak / contradicted class | yes, against, [link](https://aclanthology.org/2026.aacl-long.291.pdf) | 0 | ? | slightly - | drop |
| M12 component-lr | weak | variants vanish under tuning, [link](https://arxiv.org/abs/2602.04998) | 0 | 0 | 0 | drop |
| M15 dual-null | medium | no, [source](https://arxiv.org/abs/2612.25563) | 0 | safety only | - | do not build now |
| M6b, M16 | weak | no, [source](https://arxiv.org/abs/2608.17530) | ? | + ? | - | do not build; plain replay first |
| M8, M19 | weak | no, [source](https://arxiv.org/abs/2601.19897) | ? | + ? | -- | do not build now |
| M18 mix-merge | weak | merging only, [link](https://arxiv.org/abs/2501.00656) | ? | ? | 0 | do not build now |
| GradES | weak | no, [source](https://arxiv.org/abs/2509.01842) | 0 | ? | 0 with LoRA at 0.6B | drop |
| Layer freezing | medium | pre-LoRA only, [link](https://arxiv.org/abs/2401.16720) | - ? | + ? | + ? | drop |
| Activation caching | medium | yes, [link](https://arxiv.org/abs/2207.04993) | 0 | 0 | not applicable | drop |

## Recommended short test set

1. Plain LoRA on all linear layers with a swept learning rate, at least three seeds.
2. The same with 5% replay.
3. M3 and M5, each alone and with replay; for M5 add the control "scale the adapter down to the same gain".
4. Liger on and off, timing only.
5. M4 only if an instruct model is the product.
