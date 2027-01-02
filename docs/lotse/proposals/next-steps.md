# Next steps: training quality and speed

Evaluator, 2026-12-31, revised after verification. Sources: [quality](../reports/next-steps/quality.md),
[speed](../reports/next-steps/speed.md), [evaluation](../reports/next-steps/evaluation.md). R1b is not yet judged; of
R1a only the plain cells are used (prel.). **(A)** = estimate. **E0/E1**: method-triage §3.1 envelopes (E1 = E0 plus
replay); **EQ1**: the backend's step-equivalence test (lotse-backend §5 "E1"); **b**: method-triage's noise band.

## 1. Findings that decide the direction

1. **Replay is the strongest lever measured.** M20-25: Δg +0.97 to +1.09 (reference), +0.58 and +0.70 (wiki, 2e-4,
   4e-4); against plain at the same rate wiki KL 11–17 %, cloze −0.07 to +0.01, time 1.27–1.37×
   ([record](../records/development.md) 21:55; evaluation §1.2, §1.5). It trains on the reference fit part, and the
   synthetic corpus may exaggerate it.
2. **The untouched wiki axis changes the verdicts.** M3 holds (+0.26 at 2e-4, 4e-4); M11 (+0.03) and M5 (−0.10 to
   −0.05) do not. M3 at 4e-4 ×0.5–0.75 matches M3+M11 on reference (+0.99–1.01 against +1.03) and beats it on wiki
   (+0.45 against +0.31) (evaluation §1.2, §1.3). Both are provisional: M3+M11 ran at one unscaled rate, and M3's
   scaled rival was picked after the fact from 12 cells (a selection effect).
3. **Data caps the gain; the instrument cannot see knowledge.** No method exceeds a cloze gain of about 3.1–3.2 nats
   after 1 epoch (highest 3.16); plain over 2 constant-rate epochs lies on that envelope (R1a, 3 seeds, prel.). Each
   fact appears about 3 times in 3 formats; 36 % of sentences are filler (quality §1). Cloze and QA are teacher-forced
   losses; QA tracks the answer format (evaluation §1.4). The wiki probe is 20 000 unshuffled tokens (5 of 60 articles).
4. **Time goes outside the GEMMs and outside training.** GEMMs run near peak; about half of the 0.53 s step is host
   overhead on WSL2 (A: profiled with checkpointing only). Evaluation was 36 % of C1 (59 of 165 min), mostly reloading
   and rescoring the start model; harness defects add reruns (R1b's 9 plain runs, 23 min) (speed; evaluation §4).

## 2. Plan

Every rule is fixed in the spec before its run; a running experiment keeps its rule. Evaluation tiers (A, per
checkpoint): **core** (cloze, QA loss, reference and wiki KL), ≤ 5 s, every checkpoint; **light** (exact match on the
600 cloze and 600 QA rows with a permuted-answer control, 3-shot QA, four extra KL probes), about 1 min, every
unscaled and ×0.5 checkpoint; **full** (light plus benchmarks and generation probe), about 4 min, deciding cells only.

**Phase 1: measure the right thing, faster.** About 6 developer-days; GPU about 2 h (A).
- Resident evaluator (speed item 1): base loaded once per experiment, start-model losses and reference cached, scaled
  points from `lora_B` in memory.
- Packs (evaluation §2 items 1–4): KL on code, maths, German, chat; wiki widened to 40 000 shuffled tokens from all 60
  articles. tinyMMLU, tinyGSM8K and our own 100-item ARC-Easy subset (tinyBenchmarks' ARC is ARC-Challenge, too noisy
  at 1B), as log-likelihood; HellaSwag reported, not gated (quality §7). Generation drift probe on 100 prompts.
- Harness fixes (evaluation §4 items 1–8): one analysis command for axes, scaled families, pairs and E1; no implicit
  plain arm; modules report that they acted, "Dataset filtered" fails a run, replay truncates its own rows; triage
  reads the run's code snapshot; a "tune" split for instruments; the lean-loss GPU test takes its tolerance from a
  plain-against-plain rerun; time as paired median s/step.
- Identical-math speed (speed items 0, 2, 4): profile the lean step; PEFT input cast off; Liger norm, RoPE, SwiGLU.
  The author checks Windows hardware GPU scheduling once.
- GPU: full pack on about 22 existing seed-1 checkpoints (1.5 h), EQ1 checks, the GPU-test rerun. R1a and R1b are
  judged by their written rule (reference axis); their wiki results, M21-budget's included, go to the author (D1).
- **Accept when:** the evaluator reproduces 3 runs within 2e-3 nats (cloze, QA) and 2 % (KL); core ≤ 5 s, so a
  C1-sized round takes ≤ 120 min with core (A; the packs add 1.5–2.5 h, counted per phase); the speed changes meet
  EQ1 and cut median s/step by ≥ 5 % over ≥ 3 interleaved pairs; D1 is decided.

**Phase 2: a tuned baseline with the survivors on top.** About 4 developer-days; GPU about 9 h (A; seeds 6–8 of E1 add about 0.5 h to the earlier 8.5 h): about 70
trainings 4 h, light pack on about 140 checkpoints 2.3 h, full pack on 20 1.3 h, core, post-hoc and MLP-only 0.9 h.
- Baseline (D3): plain plus replay-25; E1 has R1b's seeds 1–3 plus seeds 4–8 at 3 rates, all with scaled points, and
  C1 and R1b are rescored on the widened wiki probe (core pack) before they serve as E1. On E1:
  M3 and M3+M11 at 2e-4 and 4e-4, ×0.25 to ×0.75; replay at 4e-4 in the KL form, with self-generated text by NTP and
  by KL (weak: one preprint), and at 50 % (quality §3.1).
- Screening at 3 seeds (quality §5, §6.1; speed items 6, 7): rank 4 and 64 (rsLoRA) at 1e-4, 2e-4, 4e-4 (the speed rule's 3 rates); M3 energy 0.95,
  0.99; batch 32 at √2× and 2× the best rate, batch 8 at it ÷ √2; dropout 0; MLP-only adapters; post-hoc per-layer
  scaling, intruder damping, seed averaging (evaluation only).
- Speed (speed items 3, 5): `torch.compile` with lengths rounded to 32 and a persistent cache, Liger as fallback; then
  padding-free batches behind the contamination test; then D4.
- **Measure** FΔ_s: the seed-s hull of the arm family (unscaled and scaled, all rates) minus E1's seed-s hull, in
  cloze gain, averaged over 201 points of their shared wiki log-KL range.
- **Pass:** mean FΔ ≥ b with the 95 % t interval over 5 paired seeds above 0; non-inferior at the same rate and scale
  (lower bound ≥ −2 points in exact match and each gated benchmark, KL ratio ≤ 1.1 on each new probe; A margins); one
  comparison per arm fixed before the run (against E1; M3+M11 against M3's family), Holm across the finalists at
  family-wise 0.05. Selection: the at most 3 screened arms with the largest mean FΔ over seeds 1–3 go on, and their
  5-seed test uses fresh seeds 4–8 only, so the screening seeds do not count twice.
- **Accept when** the default (E1 or the best passing arm) follows from these rules, and the fast path reaches
  ≤ 0.35 s per step within EQ1 (A, from 0.53).

**Phase 3: raise the ceiling, check generality.** About 6 developer-days, mostly corpora; GPU about 10.5 h, of which
packs about 3 h (A).
- Restatement: corpus-v2-aug, 6 documents per entity in permuted order, same evaluation rows, at equal steps and
  equal epochs (quality §3.2); pass on exact match for held-out phrasings. QA share and questions-first order on half
  the entities (quality §3.3); pass on exact match for the other half. Loss mask on sentences repeated ≥ 20 times
  (quality §3.4); pass by phase 2's FΔ rule.
- Epochs only here, with diversity: warmup-stable-decay branches at 1, 2, 4 epochs (quality §6.2). Probes: Qwen3-1.7B
  timing; base accuracy with the document in context (quality §4.2).
- Real ~1 M-token corpus with its own cloze, QA, accuracy rows (evaluation experiment 5): E0, E1, the default at 2
  rates, 3 seeds not 2 (t = 4.3, not 12.7), 5 where it decides.
- **Accept when** each data change passes its own test with the paired interval above 0 and wiki KL ratio ≤ 1.1
  against the phase-2 default at equal cloze (3 seeds screen, 5 adopt); on the real corpus E1 beats E0 and the default
  beats E1 by phase 2's FΔ rule. Otherwise fall back to plain plus replay, or to plain if E1 fails too.

**Reconciled disagreements.**

| Disagreement | What the reports say | Decision and reason |
| --- | --- | --- |
| Best combination | C2: M3+M11 best (+1.03). Evaluation: unsettled; M3 scaled matches it, better on wiki (picked post hoc). Quality: tune before claiming | Neither is called best. Phase 2 judges M3+M11 against M3's scaled family by FΔ at 5 seeds; M3 alone is the default unless the pair passes, since M11 alone fails on wiki and the pair costs 1.19× M3 |
| More epochs | Quality: strong direction, but after diversity. Evaluation experiment 7: modules at 2 epochs now. Speed: WSD branches are cheap | Phase 3 only, with diversity. R1a's plain shows no frontier gain at 2 epochs so far, and repetition and diversity interact. WSD branches give 1, 2 and 4 epochs for about the cost of the 4-epoch run |
| Engine or fast PyTorch | Backend plan: S1 ≤ 0.20 s against 0.68 s with checkpointing. Speed: fast path 0.25–0.33 s (A); engine 1.3–2× per step; engine M3 takes weeks | Pause after M1 and A1. Training is under half of a round, so the engine would gain about 1.1–1.3× end to end (A, own estimate). M2 and M3 resume only by D4 |
| Gate axis | Rules: reference axis. Evaluation: wiki for reference readers, M21-budget on wiki now. Quality: accuracy plus one untouched axis | New rounds: widened wiki plus exact match (D1, D2). R1 keeps its written rule; its wiki result is reported |
| Benchmarks | Evaluation: tinyBenchmarks with HellaSwag and ARC. Quality: HellaSwag and ARC-Challenge poor at 1B; ARC-Easy useful | Own ARC-Easy-100, MMLU and GSM8K gated as log-likelihood; HellaSwag reported only |
| Replay form, seeds | Quality: KL and self-generated forms; 5 seeds for small effects. Evaluation: replay-25 as E1; 3 seeds | E1 is replay-25; variants are settings of replay, not modules. 3 seeds screen, 5 decide |

## 3. Stop or do not pursue

- If D1 holds: M5, M11+M5, M3+M5 (negative on wiki; scaling explains M5, method-triage §3.4 item 3), so no
  M3+M11+M5; M11 alone (wiki +0.03) only inside M3+M11.
- DoRA (contradicted); PiSSA, MiLoRA, OPLoRA (weight spectra; the input subspace matters); LoRA-Null, CorDA
  (start-only, about 20 % of M3); EVA (starts where M3 projects away); O-LoRA, InfLoRA (nothing for one task); LoRA+
  (brittle) (quality §2, §8).
- Token down-weighting (trains less on the facts), label smoothing (no forgetting evidence), KL on the domain text
  (resists the facts; scaling does the same) (quality §4).
- Cloze or QA loss as the gate (finding 3); a full plain rerun per experiment (one reproducibility cell suffices); a
  separate 2-epoch module sweep (evaluation experiment 7; folded into phase 3).
- Engine-side evaluation (speed §4: low value now); FP8/INT8 base, QLoRA at 0.6B, FA3/FA4, Unsloth as backend, two
  trainings side by side (speed "Not worth it"); an Unsloth yardstick run only if phase 2 misses 0.35 s per step.
- 1.7B training and T4 instruct (evaluation experiments 6, 8): after phase 3.

## 4. Decisions for the author

- **D1, gate for new rounds:** reference readers (M0-based, replay) on widened wiki, new KL probes as
  co-gates; "knows the domain" = exact match with the permuted control (method-triage §9 q. 1). Default: yes.
- **D2, operating point:** the per-seed frontier gap FΔ, not the unscaled checkpoint (triage-1 §6); for new rounds it
  replaces method-triage's confirmation rule and G7. Default: yes.
- **D3, replay in plain** (method-triage §9 q. 2) once R1b is confirmed: replay-25. Default: yes; phase 2 tunes it.
- **D4, engine gate:** pause after M1 and A1; resume M2 and M3 only if the projected engine step is ≥ 1.5× faster than
  the measured fast path, or multi-adapter sweeps or 4B/8B are wanted. Default: pause.
- **D5, math-changing trades** (dropout 0, batch, rank, MLP-only): only via the speed rule and phase 2. Default: yes.
- **D6, data modules** (restatement, QA share): test on corpus-v2 without a generator; scope after phase 3. Default: yes.
- **D7:** no change to Lotse's defaults before phase 3's real-corpus check. Default: yes.

Verified by the verification engineer (Opus 5.6, [verification.md](../reports/next-steps/verification.md)); findings
resolved: H1–H3, M4–M7, M9–M15, L8, L16–L21; its source-table attribution slips stay in the reports. Re-check by the same engineer: all 21 resolved; its one
  open medium item (selection of the screened arms) and four low items were resolved by the team lead afterwards.
