# Next steps: new mathematics for the training step

Researcher, 2026-12-31. Read-only: no GPU, no code changed, nothing committed. Question from the author: "Is there
any new maths for training out? Something fundamental that is worth trying?" Setting: LoRA r16 all-linear on
Qwen3-0.6B-Base, a small fact-injection corpus, one RTX 4070 Ti SUPER, MS-SWIFT 4.6.2. Survivors: replay, M3, M11
(weak), M5 (weak), lean-loss. Not repeated here: LoRA variants, projections, replay forms, merging, post-hoc scaling
([quality.md](quality.md) §2–§5); kernels, compile, batch and engine ([speed.md](speed.md)).

Ratings as in [evidence.md](../evidence.md): **strong**, **medium**, **weak**, **contradicted**. "≤2B LoRA" says
whether a source showed the effect with LoRA at ≤ 2B. **(A)** = my estimate. GPU hours use 2.6 min per plain run
with evaluation, plus about 1 min per checkpoint for the light pack of [next-steps.md](../../proposals/next-steps.md).
Every arm is judged by phase 2's frontier rule FΔ against E1 (plain + replay-25, scaled points). Most papers were
read as abstracts. Read in part (HTML): 2612.02912 §5.1, 2605.10468 tables, 2605.20005 §3.3 and Table 1,
2606.25086 method. Source read: MS-SWIFT v4.6.2 `swift/optimizers/{mapping,muon}.py`, `examples/train/optimizer/muon.sh`.

## Answer in one paragraph

Three ideas from 2025–2026 change what a step computes and fit this setting. (1) **Spectral (orthogonalised)
updates**: Muon replaces Adam's per-coordinate step by the nearest semi-orthogonal matrix. New theory says this
learns many rare facts at equal speed, and AdamW's LoRA updates collapse to 1–2 effective directions. (2) **The
K-FAC metric as the training constraint**: the quantity that predicted forgetting across optimizers,
tr(G ΔW Σ ΔWᵀ), can be penalised during training at r×r cost, which is the curvature-correct form of M5 and the soft,
two-sided form of M3. (3) **A forgetting bound per step**: forgetting per step ≤ c·η·√L, so the step size should
shrink while the domain loss is high (FINCH). The rest of the 2025–2026 optimizer and schedule theory is either
pre-training from scratch, authors-only, or already used here (cosine to zero, WSD in phase 3). None of the three
has an independent fine-tuning replication that beats a tuned AdamW. They are cheap screens, not expected wins.

## Ranked shortlist

| # | What | Core idea | Rating | ≤2B LoRA | Slot, replaces | Cost | Test (GPU) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **Muon on the LoRA factors**, after a CPU check of the update spectrum | orthogonalised step; spreads the update over more singular directions; theory: balanced learning of rare facts | medium (on par in LoRA fine-tuning, 3 groups); weak (more facts) | T5-Base only | optimizer; AdamW for A, B | config switch; +10–20 % s/step (A) | §1, 1.0 h |
| 2 | **K-FAC forgetting penalty** in the loss | add (λ/2)·s²·Σ_layers tr((BᵀGB)(AΣAᵀ)), the Fisher-weighted update size on general text | weak (this form); lineage medium | predictor at 1B/3B, not as a penalty | loss; replaces M5, may subsume M3 | ~1 developer-day; +3–8 % s/step (A) | §2, 0.9 h |
| 3 | **Loss-adaptive step size (FINCH)** | η_t = min(η_base/√(L̄_t+ε), η_max): small steps while the domain loss is high | weak (one preprint) | no (4B, 8B, apparently full) | schedule; replaces cosine | callback, XS | §3, 0.9 h |
| 4 | **Adam timescales by rule** in the batch screen | keep the β2 half-life fixed in tokens: β2' = β2^(B'/B); weight decay is inert here: τ = 1/(ηλ) ≈ 25 000 steps against 188 | medium (NeurIPS 2025, ICML 2025; pre-training) | no | configuration; no module | free | §4, 0 to 0.3 h |
| 5 | **Lowest-NLL restatements** in phase 3 | forgetting tracks the base model's KL or perplexity on the training targets; train on the restatement the base finds likeliest | medium (two peer-reviewed lines) | no | data; amends quality §3.2 | scoring minutes | §5, 1.0 h |

Order of work: 4 and the spectrum check cost nothing and go first. Then 1, 2 and 3 as phase 2 screening arms (3
seeds, FΔ ≥ b; the best go to the 5-seed test), and 5 inside phase 3. Total about 4 GPU h (A), inside phase 2's
screening budget if it replaces three of its weaker arms.

## 1. Muon on the LoRA factors (shortlist 1)

- **Maths.** Muon keeps the momentum M of a matrix parameter and steps along its polar factor: for M = UΣVᵀ the
  update is −η·UVᵀ, computed by 5 Newton–Schulz iterations. It is steepest descent under the spectral norm: all
  singular directions of the momentum move at the same rate, unlike Adam's per-coordinate normalisation.
- **Why it might matter here (theory).**
  - Muon learns tail facts in associative memories at balanced rates, while Adam's error per class depends on the
    embeddings; the gain sits in the V, O and MLP weights ([2509.26030](https://arxiv.org/abs/2509.26030), ICLR
    2026; theory on a one-layer model, experiments in pre-training from scratch).
  - In a subject–relation recall model, gradient flow needs a time ratio Θ̃(√(S/R)) to learn subjects after
    relations; spectral flow Θ̃(1), errors exp(−poly T) instead of 1/(T log T)
    ([2610.02798](https://arxiv.org/abs/2610.02798), preprint, linear transformer). Our corpus has 1 000 subjects
    and few relations, the S ≫ R case.
  - AdamW's LoRA updates span about 1.4–1.8 effective singular directions, Muon's about 7.0
    ([2609.24678](https://arxiv.org/abs/2609.24678), CoLLAs 2026 work-in-progress). AdamW nearly collapses the rank
    of a rank-128 update on GPT-2 (score 0.04 against Muon 0.77; [2609.12123](https://arxiv.org/abs/2609.12123),
    preprint). If our rank-16 update is effectively rank 2, both the rank screen and the fact ceiling (cloze
    3.1–3.2) may be optimizer-bound, not rank-bound.
- **Evidence in fine-tuning (against a big gain).**
  - Adam-pretrained models: LoRA-Muon is on par with LoRA-Adam (GLUE 88.97 against 88.93 on T5-Base; GSM8K 59.57
    against 59.64 on Llama-2-7B) and forgets slightly more (commonsense 56.9 against 57.7)
    ([2605.10468](https://arxiv.org/abs/2605.10468), preprint, HTML tables read). Full-model Muon is worse.
  - At a shared rate, Muon LoRA forgets less but adapts less; across 36 specialists adaptation and forgetting
    correlate at ρ = −0.92 ([2612.38495](https://arxiv.org/abs/2612.38495), Llama-3.2-3B, preprint). So only a
    comparison at equal gain counts, which FΔ provides.
  - AdamW reached the lowest KL in short distillation against Muon, SOAP and Shampoo
    ([2611.19419](https://arxiv.org/abs/2611.19419)); AdamW overtakes Muon after fine-tuning when pre-training data
    is large ([2611.03633](https://arxiv.org/abs/2611.03633)). Neither is LoRA.
- **Rating:** medium that LoRA-Muon is on par (three groups); weak that it raises fact gain in fine-tuning; no
  ≤2B LLM LoRA result.
- **In Lotse.** MS-SWIFT 4.6.2 maps `--optimizer muon` to Moonlight's reference Muon (all trainable ≥2-D
  parameters except embeddings and head, so every A and B; AdamW for the rest). It clones the Moonlight repository
  at start; offline runs need `local_repo_path`. Moonlight (`examples/toy_train.py`, read) rescales the step to AdamW's RMS (0.2·√max(m, n)), 5 Newton–Schulz steps, so
  AdamW rates are the starting grid. M3's post-step projection of A works unchanged.
- **Risks.** Muon on A and B separately is not invariant to B·A = (BG⁻¹)(GA); LoRA-Muon on the product manifold
  is the invariant form ([2606.12921](https://arxiv.org/abs/2606.12921), preprint, TinyShakespeare only), a second
  arm only if the first shows a signal. 392 small matrices per step add host overhead (A: 60–100 ms on 0.53 s);
  batching by shape would remove most of it.
- **Test.**
  - Step 0 (CPU, minutes): singular spectra of s·BA for every layer in about 22 existing seed-1 checkpoints;
    effective rank exp(entropy of σ²/Σσ²). If it is ≥ 8 everywhere, rank collapse is not our problem and the
    Muon arm drops to a low prior.
  - Step 1: plain + replay-25 with `--optimizer muon` at 1e-4, 2e-4, 4e-4, 8e-4, seeds 1–3, scaled points:
    12 runs ≈ 31 min, light pack ≈ 25 min, about 1.0 h. Report FΔ, effective rank, s/step. Pass: FΔ ≥ b over
    seeds 1–3 (then the 5-seed rule), and the effective rank rises (mechanism check).

## 2. K-FAC forgetting penalty (shortlist 2)

- **Maths.** Near the base optimum the general-text loss rises by about ½·vec(ΔW)ᵀ F vec(ΔW). With the K-FAC
  factorisation F ≈ Σ ⊗ G (Σ: input covariance, G: output-gradient covariance on general text) this is
  ½·tr(G ΔW Σ ΔWᵀ). For ΔW = s·BA it is ½·s²·tr((BᵀGB)(AΣAᵀ)): two r×r matrices per layer, cheap with M0's
  low-rank Σ and G. Add λ times it to the domain loss. M3 is the hard limit of the Σ factor alone (G = I, the top
  subspace set to infinite cost); M5 is a diagonal, post-hoc version of the same metric.
- **Evidence.**
  - Predictor: the Fisher-weighted update size predicts held-out optimizers' forgetting (R² 0.55–0.79); KL and
    weight distance do not (R² ≤ 0.11). The Σ factor alone suffices when only attention is adapted (R² 0.67–0.77)
    but drops to 0.22 when the MLP is adapted ([2612.02912](https://arxiv.org/abs/2612.02912), one author,
    Llama-3.2 1B/3B LoRA). We adapt all-linear, so G should matter.
  - As a training penalty: K-FAC Laplace (online structured Laplace, Ritter et al., NeurIPS 2018,
    [1805.07810](https://arxiv.org/abs/1805.07810)) beat diagonal EWC; for LoRA, K-FAC Laplace kept pre-training
    knowledge better than diagonal ([2402.12220](https://arxiv.org/abs/2402.12220), language modelling and TTS,
    sizes not in the abstract); LaLoRA ([2512.17720](https://arxiv.org/abs/2512.17720), Hennig group, preprint,
    Llama maths) reports a better learning–forgetting trade-off. All authors-only.
- **Rating:** weak for this function-space form; lineage medium. Not shown against replay.
- **In Lotse.** A loss-slot module that reuses M0's statistics; it replaces M5 (post-hoc, diagonal, negative on
  wiki) and is the soft two-sided form of M3 that quality.md §2 proposed as a projection.
- **Risks.** The quadratic model holds only for small ΔW (plain at 4e-4 moves wiki by 3.9 nats); λ needs a sweep.
  It overlaps replay's KL form, which is the exact function-space version of the same pull; with replay in E1 the
  likely outcome is redundancy. Its use case is a run without a replay stream (only 200 000 statistics tokens).
- **Test.** At 4e-4, λ in three decades chosen so that the penalty at plain's end point is 0.1, 1 and 10 nats,
  on E1, seeds 1–3, scaled points (9 runs); plus the middle λ without replay against M3 (3 runs). 12 runs ≈ 31
  min, light pack ≈ 25 min, about 0.9 h. Pass: FΔ ≥ b against E1; without replay, beat M3's scaled family.

## 3. Loss-adaptive step size, FINCH (shortlist 3)

- **Maths.** For cross-entropy the per-step change of the old-data loss is bounded by about η·‖g‖ with
  ‖g‖ ≲ c·√L, so a step on a high-loss batch moves the model most. FINCH sets η_t = min(η_base/√(L̄_t + ε), η_max)
  with L̄ an EMA (α = 0.9) of batch losses: low rate while the new text is surprising, rising as it is learned.
  The objective is unchanged ([2605.20005](https://arxiv.org/abs/2605.20005), preprint, code
  [repo](https://github.com/parjanya20/forgetting-lr-schedule)).
- **Evidence.** Qwen3-4B knowledge acquisition: task accuracy 83.3 against SFT 83.5, average Δ on general
  benchmarks +0.1 against −9.6; LoRA (baseline) 82.3 / −7.4; a small constant rate reached only 65.8 / −1.5.
  Summed forgetting over six settings 61.9 → 3.9 points. Llama-3-8B similar. No ≤2B model, LoRA only as a
  baseline, no comparison with a scaled checkpoint at equal gain, no replication. Rating: weak.
- **Why it might matter here.** It is the knowledge-acquisition case, and it matches the "stability gap" picture
  that forgetting is front-loaded while the new data has high loss ([Guo et al. 2406.14833](https://arxiv.org/abs/2406.14833),
  ACL 2025). In our 188-step run it behaves like a slow warmup into a late peak, the opposite of cosine.
- **Risks.** It may be only a long warmup; the test has that control. With replay, L̄ must be the domain rows'
  loss, not the mixed batch.
- **Test.** FINCH with η_max 2e-4, 4e-4, 8e-4 (η_base so the cap binds in the last third), and a control: cosine
  with 30 % linear warmup at the best η_max; on E1, seeds 1–3, scaled points. 12 runs plus pack ≈ 0.9 h. Pass: FΔ
  ≥ b against E1 and against the warmup control.

## 4. Adam timescales by rule (shortlist 4)

- **Maths.** Adam's second moment has a half-life of ln 0.5 / ln β2 steps. Holding it fixed in tokens across batch
  sizes gives β2' = β2^(B'/B); this made small batches stable and competitive
  ([Marek et al. 2507.07101](https://arxiv.org/abs/2507.07101), NeurIPS 2025). AdamW's weights are an EMA of
  updates with timescale τ = 1/(ηλ); the optimal τ in epochs is stable across scales
  ([Wang and Aitchison 2405.13698](https://arxiv.org/abs/2405.13698), ICML 2025).
- **Here (D).** MS-SWIFT defaults: β2 = 0.95, weight decay 0.1, cosine
  ([parameters](https://swift.readthedocs.io/en/latest/Instruction/Command-line-parameters.html), latest docs,
  assumed for 4.6.2). At B = 16: half-life 13.5 steps (55 000 tokens). Phase 2's batch arms should use β2 = 0.9025
  at B = 32 and 0.9747 at B = 8, else batch and β2 change together. τ = 1/(4e-4·0.1) = 25 000 steps against 188:
  weight decay shrinks A and B by under 1 %, so it is inert. As a pull toward the base it would need λ ≈ 1/(η·T)
  ≈ 13, which post-hoc scaling already covers; drop weight decay from any sweep.
- **Rating:** medium (two peer-reviewed rules, pre-training and vision; not tested for LoRA). A rule that keeps
  the planned batch test unconfounded, not a module.
- **Test.** No extra runs: set β2 by the rule in phase 2's batch arms. Optional check at B = 32, 2e-4·√2:
  β2 0.95 against 0.9025, 3 seeds, 6 short runs ≈ 0.3 h.

## 5. Lowest-NLL restatements (shortlist 5)

- **Maths.** Forgetting tracks the KL between the tuned and the base model on the new-task data (R² = 0.96;
  [RL's Razor 2509.04259](https://arxiv.org/abs/2509.04259), ICLR 2026), and targets with low base perplexity
  forget less (self-generated or rephrased targets, [2501.14315](https://arxiv.org/abs/2501.14315), NeurIPS
  2025). Among texts that carry the same facts, the one with the lowest base NLL outside the fact tokens moves the
  model least.
- **Rating:** medium (two peer-reviewed lines and related preprints, e.g.
  [2602.20162](https://arxiv.org/abs/2602.20162)); shown for instruction and RL targets, not for fact injection.
- **In Lotse.** An amendment to quality.md §3.2 (restatements), not a new module: generate K restatements per
  document, score them with Qwen3-0.6B-Base, train on the likeliest. It is a data choice, unlike STM's token
  masking, which quality.md §8 rejects because it masks the facts.
- **Test (phase 3).** corpus-v2-aug with K = 6: lowest-NLL 3 against random 3 per entity, equal steps, 2 rates,
  3 seeds; 12 runs at about 2× steps ≈ 1.0 h with pack. Pass: exact match on held-out phrasings and FΔ ≥ b.

## Hyped but not worth it here

| Idea | Why not here |
| --- | --- |
| SOAP, Shampoo, Lion, Sophia, MARS | speed-ups ≤ 1.4× at 0.1B falling to 1.1× at 1.2B in pre-training ([2509.02046](https://arxiv.org/abs/2509.02046), ICLR 2026); no gain in short distillation ([2611.19419](https://arxiv.org/abs/2611.19419)); evidence.md finding 6 |
| AdEMAMix, MoFO (claimed to forget less) | contradicted: at equal KL they forget 57–59 % more than AdamW (WikiText rise 0.132 and 0.130 against 0.083, [2612.02912](https://arxiv.org/abs/2612.02912) §5.1) |
| Cautious AdamW | equal to AdamW at equal KL (0.079 against 0.083, same source); no reason to switch |
| Schedule-free AdamW, ScheduleFree+ | trails a tuned cosine unless retuned ([2605.19095](https://arxiv.org/abs/2605.19095) and others); no fine-tuning comparison found; at 188 steps the schedule is second order (quality.md §6.2) |
| Decay-to-zero, river-valley theory of WSD | explains why decay helps ([ICLR 2025](https://arxiv.org/abs/2410.05192)); our cosine already decays to zero; WSD branches are in phase 3 for sweep economy |
| PACE (pull toward the EMA, [2606.25086](https://arxiv.org/abs/2606.25086)) | 1–2B SFT, validation loss only, no forgetting measure, no replication; revisit only if M17's slot is reopened |
| LoRA-RITE, Riemannian preconditioning, LoRA-Pro, LoRA-TSD, ISO-LoRA, NG-LoRA, GRIT | authors-only; in third-party tables LoRA-RITE is not consistently best and degrades at r = 64 ([2603.05204](https://arxiv.org/abs/2603.05204), [2609.02734](https://arxiv.org/abs/2609.02734)); tuned LoRA variants end within 0.43 % on Qwen3-0.6B (evidence.md finding 1). LoRA-Muon only as §1's second arm |
| LoRA+, µP-style LoRA rates | brittle ratio ([2610.32142](https://arxiv.org/abs/2610.32142)); rate transfer across rank matters only for the rank screen, where rsLoRA is planned |
| SAM, Flat-LoRA, sharpness-aware pre-training | about 2× gradient cost; forgetting gains authors-only and narrow ([2406.04836](https://arxiv.org/abs/2406.04836), [2602.03696](https://arxiv.org/abs/2602.03696)) |
| DFT, ASFT (loss scaled by the token's probability) | unstable on knowledge-heavy tasks, by ASFT's own account ([2509.23753](https://arxiv.org/abs/2509.23753), ICLR 2026); our facts are the low-probability tokens it down-weights |
| GaLore and other full-rank low-memory training | memory is not our limit; full-rank updates learn more and forget more (evidence.md finding 2) |
| Sparse memory fine-tuning | strong forgetting result, but it needs memory layers that Qwen3 does not have ([2510.15103](https://arxiv.org/abs/2510.15103)) |
| Muon momentum reset at data switches | for staged pre-training with Muon ([2612.10927](https://arxiv.org/abs/2612.10927)); one switch at step 0 here |
| Toy theories of LoRA forgetting (subspace-angle law, dynamical teacher–student, two timescales) | no lever beyond M3 and replay ([2603.02224](https://arxiv.org/abs/2603.02224), [2609.39367](https://arxiv.org/abs/2609.39367), [2611.33302](https://arxiv.org/abs/2611.33302)); the last supports our finding that forgetting is fast style suppression that replay undoes |
| Critical-batch-size and loss-of-plasticity theory | many-step regimes; a 188-step single-task run is in neither |

## Decisions for the author

1. Run the CPU spectrum check (§1 step 0) and set β2 by the rule in phase 2's batch arms (§4)? Cost: none.
   Default: yes.
2. Put Muon (§1), the K-FAC penalty (§2) and FINCH (§3) into phase 2's screening, about 2.8 GPU h, in place of
   weaker screening arms? Default: yes for Muon and FINCH (configuration and callback); the penalty needs a
   developer-day and goes in only if replay alone leaves a wiki gap to M3.
3. Fold lowest-NLL selection (§5) into phase 3's restatement test. Default: yes.

## Assumptions and gaps

- Runtime costs are estimates (A), not measured. The Muon overhead assumes per-matrix launches on a host-bound
  WSL2 step.
- MS-SWIFT defaults were read from the latest documentation, the Muon code from tag v4.6.2.
- No independent replication was found for 2605.20005, 2609.24678, 2609.12123, 2610.02798 or LaLoRA; "none
  found" means a few searches, not a systematic review. Model sizes in 2609.24678 and 2402.12220 were not in the
  abstracts.
