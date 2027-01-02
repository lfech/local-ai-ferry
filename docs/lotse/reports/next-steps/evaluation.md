# Next steps: evaluation of the evidence so far

Researcher (evaluation mode), 2026-12-31 22:00 CET. Read-only; no GPU, no code changed. Inputs:
[method-triage](../../proposals/method-triage.md), [triage-1](../triage-1.md) (incl. section 7), [c1](../c1.md),
[evidence](../evidence.md), [issues](../../issues/issues.md), the newest entries of the
[development record](../../records/development.md), `data/experiments/triage-rules.json`, and
`data/runs/{triage-1,triage-1-lean,c1,c2,r1-replay,r1-const}/**/result.json`.

**How the numbers were computed.** Unless a report is cited, every number is recomputed with the project's own
functions `lotse.triage.read_results`, `envelope`, `at_x`, `at_y`, `upper_hull`, `interval`
(`python-package/src/lotse/triage.py`), on the host:
- **Per-seed envelope.** Built from `data/runs/c1` plain and `plain-xF` with `kl` (reference axis) or `kl_wiki`
  (wiki axis). This is the confirmation rule's construction, applied to a second axis.
- **Δg per seed.** Arm minus envelope at the arm's log KL, then the 95 % t interval over seeds 1 to 3.
- **ΔQA.** Against the pooled QA envelope (`gain` over log KL), as `triage.analyse` does.
- **Frontier Δ.** The mean vertical distance between the family hull (unscaled plus ×0.25, 0.5, 0.75, all rates,
  seed means) and the pooled plain envelope, on 201 points over the KL range they share.

R1b (`r1-replay`) is finished but has **not been judged by the team yet**, so its numbers below are
**preliminary**. R1a (`r1-const`) had 4 of 36 runs at 21:51.

## Summary

1. **Robust:** M3 beats plain and scaled plain on both forgetting axes. Its scaled family dominates the
   plain frontier on cloze, reference KL, wiki KL and QA together.
2. **Not robust:**
   - **M11 alone and M5:** they pass only on the reference axis, which their statistics instrument M0 reads. On
     the wiki axis, which no module reads, M11 is within the noise band and M5 is below uniform scaling.
   - **"M3+M11 best":** M3+M11 ran at one rate and was never scaled. M3 alone, trained at 4e-4 and scaled, matches
     it on the reference axis and beats it on wiki.
   - **R1b replay (preliminary):** replay at its nominal share beats every Lotse module on wiki. This is what the
     literature predicts.
3. **The biggest gap to the user's goal is the measure itself.** We measure teacher-forced cloze loss, QA loss
   scored without a template on a base model, and KL on about 30 lessons and about 5 Wikipedia articles. We do not
   measure whether the model can *answer* domain questions, or is still good at benchmarks, generation or chat.
4. **Do first (CPU and developer work):** an accuracy and benchmark evaluation pack; one analysis command for
   several axes, scaled families and pairs; drop the implicit plain arm. **Then on the GPU:** experiments 1 to 3
   below, about 3.0 GPU hours together.

## 1. How trustworthy are the current conclusions?

### 1.1 The envelope: construction and bias

- **Shape.** The C1 reference hull has 4 corners, (−6.28, 0.16), (−0.77, 2.70), (0.20, 3.07), (0.94, 3.14), in
  log KL and cloze (c1.md). Between KL 0.0019 (plain 2.5e-5 ×0.1) and KL 0.46 (plain 4e-4 ×0.5) it is one straight
  chord over 5.5 log units. Every measured plain point in that range lies below the chord.
- **M3, M5 and the pairs sit in that range.** The chord lies up to about 0.4 nats above the best *measured* plain
  point:
  - M3 at 1e-4 has KL 0.062. The envelope there is 2.59 − 0.82 = 1.77. The best measured plain cloze at KL ≤ 0.062
    is 1.38 (plain 2e-4 ×0.25).
  - **No module point is Pareto-dominated by any measured plain point**, on either axis.
- **Direction of the bias.** Against the *tested* plain configurations, the envelope is conservative for the
  modules, so Δg is a lower bound there. It is not conservative against *untested* baselines: LoRA rank and alpha
  (only r16/α32 was run), replay (E1), early stopping, longer runs at a lower rate. Evidence.md's strongest cross-cutting finding is that LoRA variants converge once rank and rate are tuned
  (2602.04998, Qwen3-0.6B within 0.43 %). That is untested here (experiment 4).
- **Ceiling at high rates.** The hull flattens above KL 1.2 (cloze 3.07 to 3.14). Every arm's Δg is compressed
  there. M11's fall from +0.48 to +0.19 between 1e-4 and 4e-4 (c1.md) is partly this ceiling.
- **Seeds and noise.** Plain seed SD is 0.032 nats, so b = 0.05 (c1.md). The CIs from 3 paired seeds are narrow
  next to the effects on the reference axis; noise is not the weak point. **Timing noise is:** plain's
  `train_seconds` ranges from 113.7 to 128.8 s across rates in c1, M20-5 at 4e-4 took 0.94× plain despite 5 % more
  steps, and the T bands (0.95 to 1.10 scores 0) lie inside that noise.

### 1.2 Reference-text leakage: the wiki axis changes the verdicts

M0 statistics read the reference *fit* part of `data/reference/khanacademy.jsonl`. KL is measured on its *test*
part (`data.read_reference`, a hash split of about 1 in 10; 2 459 test rows, 21 664 fit rows). That is the same
distribution, so modules built on M0 are partly judged on what they were fitted to.

Paired Δg per rate on both axes (C1, C2; R1b preliminary):

| Arm | Rate | Δg reference, mean (95 % CI) | Δg wiki, mean (95 % CI) | KL ratio ref / wiki |
| --- | --- | --- | --- | --- |
| M3 | 1e-4 | +0.82 (+0.68, +0.96) | +0.11 (−0.05, +0.28) | 0.17 / 0.78 |
| M3 | 2e-4 | +0.89 (+0.81, +0.96) | +0.26 (+0.15, +0.38) | 0.13 / 0.53 |
| M3 | 4e-4 | +0.80 (+0.73, +0.86) | +0.26 (+0.19, +0.33) | 0.11 / 0.42 |
| M11 | 1e-4 | +0.48 (+0.39, +0.57) | +0.03 (−0.07, +0.13) | 0.31 / 0.93 |
| M11 | 2e-4 | +0.34 (+0.32, +0.36) | +0.03 (+0.00, +0.05) | 0.30 / 0.81 |
| M11 | 4e-4 | +0.19 (+0.17, +0.21) | +0.04 (−0.00, +0.08) | out of range |
| M5 | 1e-4 | +0.52 (+0.43, +0.61) | −0.10 (−0.15, −0.05) | 0.32 / 1.26 |
| M5 | 2e-4 | +0.56 (+0.39, +0.72) | −0.07 (−0.19, +0.05) | 0.30 / 1.18 |
| M5 | 4e-4 | +0.58 (+0.50, +0.66) | −0.05 (−0.09, −0.00) | 0.28 / 1.12 |
| M3+M11 | 1e-4 | +1.03 (+0.98, +1.07) | +0.31 (+0.29, +0.34) | 0.10 / 0.48 |
| M11+M5 | 1e-4 | +0.64 (+0.62, +0.66) | −0.18 (−0.19, −0.17) | 0.25 / 1.50 |
| M3+M5 | 2e-4 | +0.72 (+0.61, +0.84) | −0.10 (−0.17, −0.03) | 0.21 / 1.25 |
| M3 ×0.75 | 4e-4 | +1.01 (+0.96, +1.06) | +0.45 (+0.39, +0.52) | 0.10 / 0.34 |
| M3 ×0.5 | 4e-4 | +0.99 (+0.97, +1.02) | +0.46 (+0.42, +0.49) | 0.12 / 0.36 |
| M20-5 (prel.) | 4e-4 | +1.06 (+0.96, +1.17) | +0.47 (+0.15, +0.79) | — |
| M20-25 (prel.) | 2e-4 | +1.09 (+1.00, +1.17) | +0.58 (+0.50, +0.66) | — |
| M20-25 (prel.) | 4e-4 | +1.09 (+1.07, +1.12) | +0.70 (+0.54, +0.87) | — |

What the confirmation rule would say on the wiki axis:

- **M3** passes at 2 of 3 rates. **M11** fails: at most one lower bound is above 0, and that one is +0.00.
- **M5** fails. Every mean is negative, so it is worse than uniform scaling, the control evidence.md names for it.
  By method-triage §3.4 item 3, its reference-axis effect belongs to the simpler control. C1 already reported
  wiki KL ratio 1.18 for M5 ("protects what the reference measures, not general text").
- **M11+M5 and M3+M5** are negative on wiki.

Frontier Δ (scaled family against the pooled envelope):

| Family | Reference axis | Wiki axis |
| --- | --- | --- |
| M3 | +0.80 | +0.30 (min −0.01, max +0.46) |
| M11 | +0.47 | +0.07 (−0.19 to +0.20) |
| M5 | +0.53 | +0.06 (−0.05 to +0.17) |

The rules file gates on the reference axis. Triage-1 §6 question 1 asks whether statistics-based modules should
also be judged on wiki. **This evaluation's answer:** that choice decides M11 and M5. It should be settled before
any of them goes to `ready` in Luntu. Modules that train on reference text (replay) or read its test part (the
monitor, §4) need the same rule.

### 1.3 Operating point: unscaled against scaled

The gate judges each arm's unscaled checkpoint. The envelope is built mainly from *scaled* plain points: unscaled
plain itself scores −0.26 at 1e-4 (`plain-c2`, wiki −0.28). Scaled survivors were run in C1 but were not judged.

- **On the "M3+M11 best" claim.** M3 trained at 4e-4 and scaled by 0.5 to 0.75 reaches reference Δg +0.99 to
  +1.01, as M3+M11 does (+1.03). On wiki it is clearly better: +0.45 against +0.31.
  It also costs less (M3 1.04× plain; M3+M11 1.19× M3, c1.md). M3+M11 has one rate and no scaled points, and
  its rival was picked from 12 scaled cells after the fact (a selection effect): a hypothesis, not a verdict.
  Experiment 3 settles it.
- **On M11.** Scaled, it is positive on wiki (×0.5 at 2e-4 and 4e-4: +0.18 and +0.21). Unscaled at the top of the
  curve it is not. Where M11 helps at all, it helps at a scaled operating point.

### 1.4 Cloze against QA: "M3 and M11 lose on QA" is mostly an operating-point effect

Mean QA gain (`gain`, nats) and ΔQA against the QA envelope at the same reference KL:

| Point | Cloze | KL ref | QA gain | ΔQA |
| --- | --- | --- | --- | --- |
| plain 2e-4 | 3.04 | 2.21 | −0.38 | — |
| plain 2e-4 ×0.5 | 2.39 | 0.28 | +1.20 (best plain QA) | — |
| M3 4e-4 | 3.11 | 0.20 | +0.16 | −1.01 |
| M3 4e-4 ×0.5 | 2.50 | 0.035 | +1.29 | +0.42 |
| M3 2e-4 ×0.5 | 2.13 | 0.020 | +1.26 | +0.53 |
| M11 4e-4 ×0.25 | 2.03 | 0.039 | +1.39 | +0.49 |
| M20-25 4e-4 (prel.) | 3.07 | 0.098 | +1.00 | +0.99 against plain at that rate |

- The QA envelope is not monotone: it rises to +1.20 at KL 0.28, then falls to 0.01 at the top (corners from
  `envelope(c1, …, 'gain')`).
- Every *unscaled* end-of-training checkpoint has low QA. Its scaled versions have high QA. So QA tracks
  something that scaling undoes: confidence, or the base model's answer format.
- **This QA is not a knowledge measure.** It is the mean token loss of `query + "\n" + response`, with no template
  and no shots (`evaluate.qa_pair`, `answer_loss`). The base model starts at about 5.6 nats per token (for example
  `loss_start` 5.58 in `c1/M3/lr0.0001/seed1`).
- **Cloze is not one either.** Its contexts are paraphrases that never occur in `train.jsonl` (0 of 600 verbatim).
  But it is teacher-forced loss over continuations such as " Daxloron-32". These are multi-token made-up names
  from a small syllable set, over 8 attribute templates. Part of the gain can be learned name morphology and
  answer priors, not entity-specific facts.
- **Outside reading.** Both points are known issues.
  - Allen-Zhu and Li ([2309.14316](https://arxiv.org/abs/2309.14316), ICML 2024; abstract and summary read):
    knowledge from documents can be stored but not extractable by questions unless the documents are diverse
    enough. They measure extraction as accuracy after QA fine-tuning on half the entities, not as zero-shot
    loss.
  - Chang et al. ([2406.11813](https://arxiv.org/abs/2406.11813), NeurIPS 2024; abstract read) use the same
    fictional-fact design. They separate memorisation probes from generalisation probes.
- **Conclusion.** Neither cloze loss nor QA loss can decide "knows the domain". Accuracy (exact match) plus a
  counterfactual control can (experiment 1).

### 1.5 Replay, the length-filter defect, schedules, one model and one corpus

- **Replay.** Triage 1 rejected replay at about 0.4 % and 1.3 % effective share (issues.md item 7).
  - In R1b (prel.), at the nominal share, with no "Dataset filtered" line in any replay `train.log`, against plain
    at the same rate: cloze −0.07 to +0.01, KL 0.04 to 0.08×, wiki KL 0.11 to 0.31×, ΔQA +0.54 to +1.37, time
    0.94 to 1.37×. R1b's `plain` reproduces C1 exactly (difference 0.000 in all 9 cells). This is the
    literature's result (evidence.md finding 4, Ibrahim et al. 2403.08763).
  - **Caveat.** Replay trains on the reference fit part, so only the wiki axis is clean for it. On wiki, M20-25 is
    still the best point measured (+0.58, +0.70).
  - **Possible exaggeration.** The very narrow synthetic corpus may shift the model's prior over document types,
    and any general text undoes that cheaply. On a real corpus the effect may be smaller (experiment 5).
- **Schedule.** Every C1 and C2 conclusion uses one schedule: cosine to zero, warmup 0.05, 1 epoch, 188 steps.
  - Triage-1 §7 shows that M17 and M21 could not act under it.
  - The first R1a points (constant rate, 2 epochs, 376 steps) put plain at 5e-5 on cloze 2.98 to 3.01 at KL 1.08
    to 1.16. That is on C1's envelope (about −0.03 by the pooled hull), so far no schedule gain for plain.
  - Whether the modules' margins survive two passes over the data is untested (experiment 7).
- **Generality.** One model (Qwen3-0.6B-Base), one LoRA setting (r16, all-linear, max_length 256, batch 16), one
  synthetic corpus.
  The corpus has 3 000 rows, about 1.43 M characters, 1 000 fictional entities × 8 attributes (about 3 rows per
  entity), and none of a real domain's vocabulary, formats or overlap with what the model already knows.
  Evidence.md rates M3 "medium" with no independent same-settings benchmark; that is still the state.

## 2. The gap between what we measure and what a Lotse user wants

The user wants a model that **knows the domain** (answers questions and writes correct domain text) and **is still
good at everything else** (benchmarks, generation, chat behaviour).

| User need | Measured now | Gap |
| --- | --- | --- |
| Can answer domain questions | Cloze loss (paraphrased), QA loss without template | No accuracy; no counterfactual control; QA confounded by format and confidence (§1.4) |
| General ability retained | KL on the first 20 000 tokens of the reference test part (about 30 lessons, chars/4 estimate) and of `wiki-test.jsonl` (about 5 of 60 articles, unshuffled) | Two prose probes, no code, maths, other languages or dialogue; no benchmark accuracy |
| Generates well | nothing | No check for domain intrusion into unrelated prompts, repetition or format damage |
| Instruct and chat models | nothing (T4 not run) | Every result is on a base model scored without a chat template |
| Scale and real data | 0.6B, 0.36 M-token-scale synthetic corpus (estimate) | No 1.7B or 4B point; no real corpus; no corpus of ≥ 10× the size |

**Evaluation to add, in order of value per GPU minute** (costs per checkpoint are assumed until measured; the
0.6B baseline is a 19 s evaluation, which loads models and scores 600 rows twice plus 2 × 20 000 KL tokens, from
`evaluate_seconds` in c1):

1. **Domain accuracy (exact match).** Greedy decoding of at most 8 tokens on the existing 600 cloze and 600 QA rows,
   plus a 3-shot QA prompt, plus a **counterfactual control**: the same cloze rows with answers permuted within
   each attribute. True minus permuted gain is entity-specific knowledge. About 0.5 min per checkpoint (assumed).
2. **Small benchmarks.** tinyBenchmarks ([2402.14992](https://arxiv.org/abs/2402.14992); abstract read: about 100
   curated items estimate MMLU accuracy within about 2 %) for MMLU, HellaSwag, ARC, WinoGrande, TruthfulQA and
   GSM8K via lm-evaluation-harness. These are the measures of Biderman et al. (evidence.md finding 2). About
   2 min per checkpoint at 0.6B (assumed). At 0.6B some tasks are near chance, so use the change from the start
   model and keep HellaSwag, ARC-e and GSM8K as the sensitive ones.
3. **Wider KL probes**, 20 000 tokens each, shuffled: code, maths, German or another language, and chat
   transcripts. About 5 s each.
4. **Generation probe.** 100 neutral prompts, 128 tokens each. Measure the share of outputs that drift into
   datasheet style (domain intrusion) and n-gram repetition. About 1 min.
5. **Instruct (T4).** Qwen3-0.6B with its chat template, an IFEval subset, and domain QA as chat. Needs the
   harness change already listed for T4.
6. **Scale.** One timing and memory probe each for Qwen3-1.7B-Base and 4B before planning: 10 to 15 min of GPU.
   Assumed from 0.52 s per step at 0.6B, with 80 % of the step outside the base GEMMs and attention
   (development record, engine M1): about 1.0 to 1.6 s per step at 1.7B, 3 to 5 s at 4B. 4B probably needs
   checkpointing.

## 3. Cheapest next experiments with the highest information value

Times measured: a 188-step run with evaluation 2.6 to 2.7 min (C1b 97 min / 36 runs; R1b 70 min / 27 runs);
with M11's initialisation 2.9 min (C2 52 min / 18 runs; M11 adds 23.9 s); a replay-25 run (235 steps) about
3.4 min (train 161 s, evaluation 19.5 s, startup 20 s); a 376-step run about 4.2 min (r1-const `train_seconds`
207 to 212); a scaled evaluation 19 s (C1 scaling 44.5 min for 141 evaluations).

Experiments ranked by expected information per GPU hour. 1 to 3 need nothing new on the GPU side beyond the
evaluation pack.

| # | Experiment | GPU h | Expected information |
| --- | --- | --- | --- |
| 1 | **Evaluation pack on existing checkpoints** (seed 1, about 22 checkpoints: start, plain at 5 rates, plain ×0.25 and ×0.5 at 2e-4 and 4e-4, M3 at 3 rates and ×0.5 and ×0.75 at 4e-4, M11, M5, M3+M11, M11+M5, M20-5 and M20-25 at 2e-4 and 4e-4); §2 items 1 to 4; no training | 1.5 (assumed 4 min per checkpoint) | Whether the cloze and KL ranking survives on accuracy and benchmarks; which axis and operating point to gate on. Every later decision depends on it |
| 2 | **Replay as the baseline (E1) and modules on top**: M3+M20-25 and M3+M11+M20-25 at 2e-4 and 4e-4, 3 seeds (12 runs), plus scaled ×0.5 and ×0.75 of the R1b replay arms and the new arms (60 evaluations) | 1.0 | Do Lotse's modules add anything to the method the literature recommends? Decides the default (method-triage §9 question 2) and G7 against E1 |
| 3 | **Complete the M3+M11 family**: scale C2's M3+M11 checkpoints (12 evaluations) and run M3+M11 at 2e-4 and 4e-4, 3 seeds (6 runs, 24 evaluations) | 0.5 | Whether M3+M11 beats M3's own scaled family on wiki frontier Δ (§1.3); the cheapest test of the "best" claim |
| 4 | **Tune the baseline**: plain at LoRA r4 and r64 at 1e-4, 2e-4 and 4e-4, 2 seeds, scaled by 4 F (12 runs, 48 evaluations), plus M3 at r64, 2e-4, 3 seeds | 0.9 | Is the envelope under-tuned (evidence.md finding 1)? M3 restricts the input subspace and may act like a rank or alpha choice |
| 5 | **Second corpus, real domain**, about 1 M tokens (built on CPU with its own cloze, QA and accuracy rows): plain at 3 rates, scaled; M3, M3+M11 and M20-25 at 2 rates, 2 seeds (about 18 runs at about 6 min) | 2.1 (assumed) | Generality across data; whether replay's very large effect is a property of the synthetic corpus |
| 6 | **Second model, Qwen3-1.7B-Base**, corpus-v2: a timing probe, then plain at 3 rates, scaled; M3, M3+M11 and M20-25 at 2 rates, 2 seeds (18 runs at an assumed 6 to 8 min) | 3.0 (assumed) | Generality across scale; whether the gap between modules and replay changes with size |
| 7 | **Modules in the R1a regime**: M3, M3+M11 and M20-25 at a constant rate for 2 epochs, 5e-5 and 1e-4, 3 seeds, against R1a's own envelope (18 runs) | 1.3 | Whether the margins persist when the corpus is seen twice, the condition that real users with small corpora will set |
| 8 | **T4, instruct**: Qwen3-0.6B with its template, plain at 2 rates, 2 seeds, scaled; M3 and M20-25; M4 graft of the base checkpoints; with the evaluation pack incl. IFEval subset | 1.0 (+ harness) | The product case for chat models; M4's regime |

- **Not recommended:** the three-way M3+M11+M5 (about 0.3 h). M5 is negative on wiki, M3+M5 is worse than M3 on
  every measure (c1.md), and M11+M5 is −0.18 on wiki. A replay share sweep (10 %) waits for experiment 2.
- **R1a**, running now, tests M17 and M21. Their evidence is weak, and GradES's own Qwen3-0.6B LoRA table shows no
  saving (evidence.md). If GPU time becomes the constraint, its remaining runs (about 2.3 h after 21:51) carry the
  least information per hour of everything queued. That is a statement of value, not a request to stop it; the
  author decided R1.

## 4. Harness and process defects that slow the research down

In the order to fix them:

1. **The analysis judges one axis and one point.** `triage --confirm` judges only unscaled cells on `kl`, with no
   pairs (G7), no wiki axis, no frontier Δ and no QA by operating point; C2's G7 and every number in §1.2 and §1.3
   had to be scripted by hand. **Fix:** one command that reports, per arm family and per axis, the paired Δg, the frontier Δ, ΔQA, and G7
   against named singles or E1, from the rules file.
2. **The evaluation measures loss, not ability** (§1.4 and §2). Add the evaluation pack as `measures` options so
   that every later run gets them.
   **Speed-up:** score the start model once per experiment and cache its log-probabilities for the fixed KL chunks
   (method-triage §5 item 10, H6), and evaluate all scale factors of a checkpoint in one model load. Scaling took 44.5 of C1's 170 min, and each run spends about 19 s evaluating and about
     17 s on MS-SWIFT startup (c1 `time_startup_seconds` mean 16.5).
3. **The harness adds an unrequested plain arm.** `experiment.jobs` does `arms.setdefault(PLAIN, {})`, so a spec
   without `plain` still gets plain without lean.
   Cost: 6 extra runs in C2 (about 15 min, development record); R1b reran 9 plain runs (about 23 min) that
   reproduced C1 exactly, as C2 had already shown. **Fix:** run only the named arms. Reference an existing baseline by folder and code hash, and rerun one
     reproducibility cell instead of the full grid.
4. **Modules can fail silently.** M21 never froze (`lotse_frozen_share` 0), M17 changed cloze by about 0.003
   (triage-1 §7), and replay lost 41 of 45 and 213 of 225 rows to MS-SWIFT's `truncation_strategy delete`
   (issues.md item 7). **Fix:** every module writes an action metric and a cell without one is invalid; a "Dataset
   filtered" line in `train.log` fails the run; replay truncates its own rows. Issue 7 should be fixed in `replay`, not only worked around per arm.
5. **The analysis of past runs depends on today's tree.** `triage.analyse` takes `reads_reference` from the current
   `manifest.MODULES`, and `module_lines` reads today's module files. After the withdrawal, triage 1 scores
   differently (development record, 20:25). **Fix:** read both from the run's `OUT/code` snapshot, or write them into the rules file before the run.
6. **The monitor reads the evaluation's text.** `monitor.py` reads the reference *test* part (2 000 rows, seed 1).
   All 1 999 distinct rows it draws lie in the 2 453 rows the evaluation samples from (seed 7). So M21-budget
   stops on the distribution it is judged on. **Fix:** a third split ("tune") for instruments. Until then, judge M21-budget on the wiki axis.
7. **The lean-loss GPU test is red by its tolerance, not by a defect** (development record, 18:10). This keeps the
   GPU suite red, so a real regression would not show. **Fix:** compare loss and gradient norms with a tolerance taken from a plain-against-plain GPU rerun.
8. **Time scores are inside timing noise** (T bands ±5 to 10 %; 13 % between plain cells). **Fix:** time ratio as the paired median of s/step over the same steps. Report its spread.

## 5. Decisions needed (author)

1. **The axis for modules that read the reference** (M0-based, replay, monitor): wiki axis (or a further untouched
   probe) as the gate. Default proposed here: wiki for these modules, reference for the rest. It decides M11 and M5.
2. **The operating point:** judge each method by its scaled frontier (frontier Δ), not by its unscaled checkpoint.
   Triage-1 §6 question 1 has the same default.
3. **The outcome measure:** exact-match accuracy with the counterfactual control as "knows the domain", once
   experiment 1 has run. This settles method-triage §9 question 1 on a sounder measure than cloze loss against QA
   loss.
4. **Replay (E1) as the baseline** for every later module test, if R1b's judgement confirms the preliminary
   numbers.

Sources outside the project (abstracts and search summaries only): [2309.14316](https://arxiv.org/abs/2309.14316)
Allen-Zhu and Li; [2406.11813](https://arxiv.org/abs/2406.11813) Chang et al.;
[2402.14992](https://arxiv.org/abs/2402.14992) Polo et al. Every other paper is cited through evidence.md.
