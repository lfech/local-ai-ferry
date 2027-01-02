# Triage 1: decisions

Senior system engineer, 2026-12-31. This checks the triage-1 analysis
([triage-1-table.md](triage-1-table.md), made by `python-package/src/lotse/triage.py` from
`data/experiments/triage-rules.json`) against the rules fixed before the run
([method-triage.md](../proposals/method-triage.md), sections 3 to 5 and 7). The rules file and the run data
are unchanged. Every number here was recomputed from `data/runs/triage-1*/**/result.json` by a read-only
script unless marked "assumed".

## 1. Verdicts

| Arm | Δg | KL ratio | S | Gate that decided | Verdict |
| --- | --- | --- | --- | --- | --- |
| M3 input-projection | +0.44 | 0.31 | 10.5 | passes G1 to G6 | **to C1** |
| M11 curvature-init | +0.43 | 0.28 | 7.5 | passes G1 to G6 | **to C1** |
| M5 fisher-pullback | +0.33 | 0.42 | 4.5 | passes G1 to G6 | **to C1** |
| lean (lean-loss) | −0.28 (equals plain) | — | 1.5 | G3 in the table; section 5 item 3 is its own test | **passes as a speed module** (section 3) |
| M1 cost-placement | −0.82 | 6.73 | −2 | G3 | out; its control M1-random (−0.45) beats it |
| M6a fisher-selection | −0.50 | 3.90 | −3 | G2 | out; M6a-random is faster at equal outcome |
| M9, M10, M12, M13, M14, M17, M20-5, M20-25, M21-freeze, M21-budget | −0.14 to −0.69 | 1.3 to 6.8 | ≤ −2.5 | G1 (M13 also on QA: ΔQA 0.00 < parking bar 2b = 0.10) | out |
| M2 full-training, M4 graft | — | — | — | T3 and T4 have not run | **pending**, planned in method-triage section 4.1 |

Noise band b = 0.05 nats. Run folders: `data/runs/triage-1` (T1b), `data/runs/triage-1-plain` (T1a, T1c),
`data/runs/triage-1-lean` (L0).

**Confirmed** (the six facts the coordinator asked about):

1. M3, M11 and M5 pass; every other measured arm is out. All four cells (2 rates × 2 seeds) are positive for
   each survivor (R = 1). G5 for M5 and M11 uses the envelope as control, as written in the rules; both are
   above it by more than b.
2. **The correction `F = min(F, F_w)` for modules that need the statistics instrument is confirmed.**
   Section 3.2 gives the reason for the wiki axis: modules that read the reference text can fit their KL to it,
   so their KL ratio on that text is not trusted. M3, M5 and M11 do not read the reference themselves, but
   their statistics instrument M0 does. The lead's code applies the written reason to the case it was written
   for; it changes no verdict (M3 F 3 → 2, M5 F 3 → 0, M11 stays 2). Extending the same `min` to L (Δg) is a
   new rule after seeing results; that is a question for the author (section 6).
3. **Uniform scaling dominates training at a lower rate.** plain 4e-4 scaled by 0.5 reaches cloze 2.22 at KL
   0.38; plain trained at 1e-4 reaches 1.79 at KL 0.51. Plain's own Δg against the envelope is −0.76, −0.80,
   −0.56, −0.30 and 0.00 at 2.5e-5 to 4e-4. The envelope is a long chord from the scaled 2.5e-5 point to the
   scaled 4e-4 points, so it is optimistic for plain and conservative for the modules. Consequence for C1:
   section 4.
4. Lean-loss: see section 3.
5. M13 is out (ΔQA 0.003); M1-random beats M1 (Δg −0.45 against −0.82). Both are out.
6. T3 and T4 have not run. They are planned in method-triage section 4.1 with criteria fixed before they run.

## 2. Caveats on the survivors (reported, not gates)

- **Wiki axis.** No module reads `wiki.test.raw`, so its KL is the cleanest forgetting measure.
  - M5's wiki Δg is +0.03 on average (−0.02 at 1e-4, +0.09 at 4e-4), inside b. On that axis M5 is about as
    good as scaling plain uniformly, which is what its evidence predicted: it is a non-uniform pull-back.
  - M3 at 1e-4 has wiki Δg −0.13; at 4e-4 +0.41.
  - M11 is positive on both axes at both rates (wiki +0.14 and +0.17). At 4e-4 it reaches cloze 2.90, above
    every plain point.
- **QA.** ΔQA: M3 −0.09, M11 −0.36, M5 +0.37. Cloze decides until the author chooses (method-triage
  section 9, question 1).
- **Time.** M11 adds about 23.5 s before training (T 1.18). M5 adds 43 to 52 s of pull-back after training
  (T 1.41). On the big corpus both shares fall, because the extra time does not grow with the steps (assumed
  until C1 measures it).

## 3. Lean-loss: passes, becomes part of plain in C1

Its acceptance test was written before the run (method-triage section 5, item 3). Measured in
`triage-1-lean` against a plain run from the same code copy (the copies differ only in `lean.py` and `bench.py`):

| Criterion | Required | Measured | Met |
| --- | --- | --- | --- |
| step-1 loss | within 1e-3 | 3.04810238 on both | yes |
| peak memory | ≤ 14 GiB | 10.15 GiB (plain with checkpointing 7.19) | yes |
| s/step | ≤ 0.85 × plain with checkpointing | 0.515 to 0.549 against 0.699 to 0.767, ratio 0.71 to 0.74 | yes |
| Δg and KL ratio against plain | within b | paired cloze −0.012 to +0.000; KL ratio 0.96 to 1.02; wiki 1.00 | yes |

grad_norm at step 1 is 1.9768 against 1.9805; ΔQA is −0.02 at 1e-4 and −0.07 to −0.14 at 4e-4 (noted, not a
criterion). Lean runs with gradient checkpointing off; that is where the time comes from.

- **SE decision:** lean passes. In C1 and C2, plain means plain with lean-loss and checkpointing off. Every
  other arm's time ratio is measured against that faster plain.
- The table's "out (G3)" for lean is not a contradiction of the measurement but of the rules: G3 compares a
  module's outcome with the envelope, and a module whose outcome equals plain's fails it by construction
  (plain itself has Δg −0.28 against the envelope). Section 5 item 3 is the specific test for this module. That
  the general gate should not apply to a null-outcome speed module is my reading, so it goes to the author
  (section 6, question 2). C1 includes a paired check (plain without lean at 1e-4, 3 seeds), so the decision
  is confirmed on the big corpus either way.

## 4. Change to the C1 design: scaling

Because scaling a run trained at a high rate beats training at a lower rate (fact 3):

1. **Rates move up.** Survivors run at 1e-4, 2e-4 and 4e-4 (planned: 5e-5, 1e-4, 2e-4). Plain runs at
   2.5e-5, 5e-5, 1e-4, 2e-4 and 4e-4, and each plain checkpoint is also scaled by F ∈ {0.1, 0.25, 0.5, 0.75}
   (evaluation only). A survivor tested only at low rates would be judged where plain is weakest, against an
   envelope set by scaled high-rate points.
2. **The gate stays as written:** the unscaled arm against the plain envelope, per seed, CI of the paired Δg
   above 0 at 2 of 3 rates.
3. **Reported, not judged:** each survivor's checkpoints are also scaled by F ∈ {0.25, 0.5, 0.75}, and the
   report gives the "frontier Δ": the mean vertical distance between the survivor's own scaled frontier and
   the plain envelope over the KL range they share. This answers the question that matters to a user (does
   the module give a better trade-off curve, not just one better point), without changing the rule after seeing
   the data. Whether it should become the gate is a question for the author (section 6, question 1).
4. **C2 changes**, because replay is out: survivor pairs (M3+M11, M3+M5, M11+M5) under G7, at the best C1
   rate, 3 seeds.

The full C1, T3 and T4 plan is in method-triage section 4.1. Estimated GPU time: about 3.5 h for C1, 0.5 h
for T3 and T4, 1 h for C2 (assumed, from triage-1 run times scaled to the big corpus).

## 5. Withdrawals that now follow (not executed)

By method-triage section 7, after C1 has run, in one commit per round. Section 6's rule that an instrument
goes with its last consumer applies.

| Number | Module | Reason (one line for `WITHDRAWN`) |
| --- | --- | --- |
| M1 | cost-placement | below the plain envelope (Δg −0.82); its random-placement control is better |
| M6a | fisher-selection | below the envelope (−0.50); random row selection of the same share is faster and as good |
| M9 | masked-input | below the envelope (−0.59) and 2.3 × slower |
| M10 | tfidf-loss | below the envelope (−0.46) |
| M12 | component-lr | below the envelope (−0.22) |
| M13 | step-search | below the envelope (−0.16), 1.9 × slower, no QA gain |
| M14 | self-probe | below the envelope (−0.69), 2.6 × slower |
| M17 | terminal-averaging | below the envelope (−0.28), mixed signs across cells |
| M20 | replay | below the envelope at both shares (−0.22, −0.14); strong external evidence, so see question 3 |
| M21 | settle-stop | below the envelope in both forms (−0.28, −0.29) |
| M7 | monitor (instrument) | no surviving consumer (M21-budget was the last) |

- **Kept:** M0 statistics (needed by M3, M5, M11); lean-loss (passes); M3, M5, M11 (to C1).
- **Waiting:** M2 and M4 until T3 and T4; the controls M1-random and M6a-random are harness options, not
  modules, and leave with M1 and M6a.
- **Internals check** (the rules file assumes `internals` = 0 for every module; checked by reading the code):
  M3, M5 and M11 use no trainer internals; their only MS-SWIFT reference is `data.swift_datasets` in
  `curvature_init.py`. `lean.py` uses `outputs.logits`, `model.get_output_embeddings()` and
  `api.per_token_loss`, all public. `monitor` and `masked_input` use `trainer.template.tokenizer` (an
  MS-SWIFT attribute); both are withdrawn, so nothing surviving depends on it. The assumption does not change
  any verdict.
- The manifest gives M20 to both `lean-loss` and `replay` (method-triage section 10). When replay is
  withdrawn under M20, lean-loss needs its own number (M22 is free) first.

## 6. Questions for the author (each with a default)

1. **Gate for C1:** stay with the unscaled arm against the envelope, or judge each module by its scaled
   frontier (and, for modules that use the statistics instrument, also by Δg on the wiki axis)? Default: as
   written; both reported.
2. **Lean and G3:** does a null-outcome speed module pass by its own acceptance test (section 5 item 3) rather
   than by G3? Default: yes, by section 5.
3. **Replay and monitor:** withdraw by the rules, or keep replay as a plain setting (its evidence is strong and
   the quick corpus may be too short for it to help)? Default: withdraw by the rules; try again on the big
   corpus only if a later run shows forgetting that replay is known to fix.
4. **Cloze or QA** (open from method-triage section 9): M5 is the only survivor with a QA gain, M11 has the
   largest QA loss. Default: cloze decides.

## 7. Sanity check before the withdrawals (lead, 2026-12-31 20:20 CET)

Recomputed per rate from `data/runs/triage-1/**/result.json` against the pooled envelope (Δg | cloze gain | KL,
mean of 2 seeds; plain: −0.56 | 1.79 | 0.51 at 1e-4 and +0.03 | 2.79 | 2.35 at 4e-4):

- **M21 settle-stop never acted.** M21-freeze is bit-identical to plain in all four cells (same cloze gain, KL
  and final loss to six decimals), and its log shows `lotse_frozen_share 0` to the end. M21-budget is identical
  at 1e-4 and differs only at 4e-4. Triage 1 had 57 steps with the learning rate decaying to zero; no matrix
  settles that early. The test says nothing about M21.
- **M17 terminal averaging barely acted:** differences from plain of about 0.003 in cloze gain. Under a cosine
  schedule that decays to zero, the last iterates hardly differ, so averaging them is close to a no-op; the
  averaging literature uses a constant or high rate and long runs.
- **M7 monitor was not tested.** It is an instrument; its withdrawal only followed M21-budget.
- **M20 replay did what its evidence says,** at the rate where plain forgets: at 4e-4, 25 % replay gave KL 0.79
  against plain's 2.35 at cloze 2.73 against 2.79 (Δg +0.22, above b), 5 % replay KL 1.16 (Δg +0.11). It is out
  only because G1 pools both rates and at 1e-4 every arm, plain included, lies far below the envelope.
- **The baseline is stronger than in the papers.** The envelope includes plain checkpoints scaled toward the
  start (WiSE-FT style); unscaled plain itself scores −0.56 at 1e-4 against it. The papers compare with plain at
  the same learning rate. Against that baseline M13 (−0.37 at 1e-4) and replay would have counted as gains.
- **Other differences from the papers:** Qwen3-0.6B with rank-16 LoRA instead of full training of larger
  models; 57 steps (188 in C1) instead of thousands; cloze gain and KL on two texts instead of downstream
  benchmarks; 2 seeds in triage 1.
- **Consistent with the papers:** M1 (rated "contradicted") and M6a (random selection as good) lost to their
  random controls, as the independent evidence predicted.

Proposal (the author decides): withdraw only the modules that acted and lost (M1, M6a, M9, M10, M12, M13, M14);
mark M17, M20, M21 and M7 "not tested in their regime" and test them again on a long run with a constant rate
(M17, M21) and at the rate where plain forgets (M20).
