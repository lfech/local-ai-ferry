# Method triage: which Lotse modules hold up

Status: proposal by the senior system engineer, 2026-12-31. A plan only: no code or specification is changed by it.
Decisions marked **SE decision** are mine and can be overruled by the author; nothing here changes an author
decision.

The author asked: build what is most promising, improve training outcome and training time, keep only what holds
up, choose by very small tests, compare with third-party results, rate in categories, rank, and remove what does not
hold up, also from the earlier ideas.

## 1. What the data already says (verified)

Screen 3 (big corpus `corpus-v2`, 188 steps, Qwen3-0.6B-Base, LoRA r16 on all linear layers) has finished plain at
three learning rates and M1 at two, each with three seeds. Means over seeds:

| Arm, learning rate | Cloze gain (nats) | KL on reference (nats) | QA gain (nats) | Train time (s) |
| --- | --- | --- | --- | --- |
| plain 5e-5 | 2.38 | 0.63 | -0.69 | 152 |
| plain 1e-4 | 2.83 | 1.39 | -0.88 | 153 |
| plain 2e-4 | 3.04 | 2.20 | -0.19 | 149 |
| M1 5e-5 | 1.23 | 0.24 | +1.11 | 110 |
| M1 1e-4 | 1.79 | 1.11 | -0.13 | 119 |

- Seed noise of plain: cloze SD 0.04 nats, log-KL SD 0.04 to 0.13 (larger at higher rates), QA SD 0.1 to 0.2.
- At equal learning rate M1 looks much better on KL and QA. On the frontier it is not: M1 at 1e-4 has **more** KL
  (1.11) and **less** cloze gain (1.79) than plain at 5e-5 (0.63, 2.38). Interpolated on plain's curve in log KL,
  plain reaches 2.70 at KL 1.11, so M1 learns 0.91 nats less at equal forgetting.
- M1 at 5e-5 lies below the lowest plain point; extrapolation (an assumption) puts plain at about 1.8 there, so about
  0.6 nats more than M1. The scaled-checkpoint check T0 measures this instead of guessing.
- The two outcome measures disagree. Cloze (facts in document form) rises for plain at every rate. QA (answers to
  questions about the same facts) falls for plain and rises for M1. Plain's QA is also not monotone in the learning
  rate. My reading, an assumption: continued pre-training on prose damages the base model's answer format, and M1
  damages it less because it changes only a quarter of the matrices. This is the main open question for the author
  (section 9).
- M1 is 0.75x plain's time on the big corpus (fewer adapters, so a shorter backward pass), but 1.04x on the quick
  corpus, where its gradient measurement is a larger part of the run. **Triage time must be projected to the big
  corpus** (section 3).

## 2. Screen 3: pause now

**SE decision.** Stop screen 3 after the run in progress writes its `result.json`. Its finished runs are kept. Do
not resume it as it is: its about 90 remaining runs (about 4.2 GPU hours) judge modules at equal learning rate, without
the frontier, without the controls the evidence names, and with gradient checkpointing that lean-loss may make
unnecessary. The confirmation round C1 (section 4) replaces it and reuses its finished plain and M1 runs: as the
big-corpus plain points, and as the reference for lean-loss's null test. The plain runs count as reusable only if
`data/runs/screen-3/code` and the C1 code do not differ in `swift_bridge.py`, `runtime.py`, `evaluate.py`,
`experiment.py` or `lean.py` in a way that touches a plain run. Otherwise plain is rerun (9 runs, 25 minutes).

## 3. Rating categories

Every number comes from the run folders and is computed by the analysis script (H5), not by hand.

### 3.1 The baseline envelope

- **E0** = plain at every learning rate, plus plain checkpoints scaled toward the start model by
  α ∈ {0.1, 0.25, 0.5, 0.75}. Scaling a LoRA is a real and nearly free method (uniform pull-back, WiSE-FT style).
  It is also the control that M5 must beat. The start model itself is the point (KL 0, gain 0).
- **E1** = E0 plus the M20 replay arms. It is used only in C2: a module combined with replay must beat replay
  alone.
- The envelope is the upper hull of the baseline points (mean over seeds per learning rate and α) in
  (log KL, cloze gain), piecewise linear. In confirmation it is built per seed, so arm and envelope are paired.
- **Δg** = arm cloze gain − envelope cloze gain at the arm's KL: learning at equal forgetting.
- **KL ratio** = arm KL / envelope KL at the arm's cloze gain: forgetting at equal learning.
- An arm outside the envelope's range is **not judged** on that view until the envelope covers it (more α or a
  lower plain rate). No extrapolation.
- **Noise band** b = max(0.05 nats, 2 × pooled plain seed SD / √seeds); 0.06 nats with two seeds.

### 3.2 Categories and scores

| Code | Category | Exact measure | Score |
| --- | --- | --- | --- |
| L | Outcome | Δg in nats (cloze, as written before screen 3) | 3: ≥ 0.30; 2: 0.15 to 0.30; 1: b to 0.15; 0: within ±b; -1: -0.30 to -b; -2: < -0.30 |
| F | Forgetting | KL ratio at equal gain, on the reference test part | 3: ≤ 0.5; 2: 0.5 to 0.7; 1: 0.7 to 0.9; 0: 0.9 to 1.1; -1: 1.1 to 1.5; -2: > 1.5 |
| F_w | Forgetting elsewhere | the same on wikitext-103 test (`data/text/wiki.test.raw`), which no module reads | as F |
| Q | Outcome on questions | Δ of QA gain against the QA envelope at equal KL | reported, not ranked (section 3.4) |
| T | Time | time ratio to plain, triage: (Lotse before + steps_big × arm s/step + Lotse after) / (steps_big × plain s/step), steps_big = 188, startup excluded; confirmation: measured train time incl. preparation; a one-time preparation shared by runs (M0 statistics) is counted once per 3 runs | 3: ≤ 0.6; 2: 0.6 to 0.8; 1: 0.8 to 0.95; 0: 0.95 to 1.10; -1: 1.10 to 1.5; -2: > 1.5 |
| R | Robustness | of the 4 cells (2 rates × 2 seeds), how many have the sign of the mean effect (Δg, or the time effect for a speed module); seed SD of cloze against plain's | +1: 4 of 4; 0: 3 of 4; -1: 2 of 4 or fewer; a further -1 if seed SD > 2x plain's |
| E | Evidence | the rating in `docs/reports/evidence.md` | 3 strong, 2 medium, 1 weak, 0 own idea or unrated, -1 contradicted |
| C | Cost to maintain | lines of its module and of shared code only it uses; use of MS-SWIFT internals beyond `optimizers_map`, `callbacks_map`, `loss_map` and documented arguments | 0: < 150 lines and documented points only; -1: 150 to 400 lines or one internal; -2: more |
| Mem | Peak memory | `torch.cuda.max_memory_allocated` ratio to plain | reported; part of lean-loss's acceptance only |

- **Frontier score** Φ = mean(L, F): one displacement from plain's curve, seen at equal KL and at equal gain.
  - Modules that read the reference text (`reads_reference` in the manifest, and M20 replay) use
    F = min(F, F_w). **SE decision.** Replay trains on the reference fit part, and the KL is measured on the
    reference test part of the same text. Without F_w, replay and the statistics-based modules would be scored
    partly on their own training data.
- **Rank** S = 3Φ + 2T + R + E + C. Ties go to the higher E.

### 3.3 Throw-out gates (fixed before T1)

The analysis applies the gates mechanically. Their thresholds go to `data/experiments/triage-rules.json` before
T1 starts, and that file is not changed after.

| Gate | Rule | Result |
| --- | --- | --- |
| G1 no win | Φ ≤ 0 and T ≤ 0 | out |
| G2 harm | Φ < 0 and time ratio > 0.8 | out |
| G3 speed trade | kept for time (T ≥ 2) only if Δg ≥ -0.10 and KL ratio ≤ 1.1 | else out |
| G4 unstable | R = -2; or R = -1 with Φ < 2 | out |
| G5 evidence burden | E ≤ 1: beat its control from evidence.md by more than b (Δg) or KL ratio ≤ 0.9 against the control; E = -1: also Φ ≥ 2 in confirmation | else out |
| G6 regime | a module that applies only to one regime (M2: full training; M4: base to instruct) is judged only in its own check (T3, T4) | — |
| G7 combination | kept only if it beats the best single module by ≥ 0.05 nats Δg, or KL ratio ≤ 0.9, or time ≤ 0.9x | else the single module |
| Confirmation | big corpus, 3 seeds × 3 rates, Δg paired by seed against the per-seed envelope: 95 % CI above 0 at 2 of 3 rates; a speed module: time ratio ≤ 0.85 and CI lower bound of Δg ≥ -0.10 | pass: `ready`; fail: out |
| Cap | at most 6 modules go to C1, the top S that pass G1 to G6 | the rest are out |

### 3.4 When measurement and external evidence disagree

**SE decision**, the rule for M1 and every later case:

1. Measurement decides whether there is an effect, against a tuned plain on the frontier. Strong evidence does not
   save a module that fails the gates, and contradicting evidence does not remove one that passes them.
2. Evidence decides the burden of proof and the control (G5). The weaker the evidence, the more the module must
   beat the specific simpler explanation that the literature names:
   - M1: random placement at the same share (2604.17573);
   - M5: uniform scaling (E0);
   - M6a: a random subset of the same size;
   - M11 and M12: the tuned plain sweep.
3. Attribution: if the control matches the module, the effect is real but belongs to the simpler control. The
   module is withdrawn, and the control is recorded as a finding (for M1: "a quarter of the matrices, at random").
   The author decides whether that finding becomes a setting.
4. Evidence also enters the rank with weight 1. It is the tie-breaker, because a 0.6B model, one epoch and a
   synthetic corpus cannot show generality on their own.
5. Measures that disagree: cloze stays the judged outcome, as fixed before screen 3. A module that fails on cloze
   but wins on QA by more than 2 b in both triage and confirmation is **parked** ("measures disagree"), not
   withdrawn, until the author chooses the outcome measure. QA cannot rescue a module in triage alone. If the
   author does not choose, cloze decides.

Applied to M1 with the screen 3 numbers:
- L = -2 (Δg -0.91 at 1e-4), so Φ < 0.
- T = 2 (0.75x).
- G3 fails: as a speed trade it loses 0.91 nats, more than the 0.10 allowed.
- M1 is out on cloze. It is parked only if it also beats random placement on QA in T1 and in confirmation.

## 4. Test design

Machine: one RTX 4070 Ti SUPER 16 GB, one GPU job at a time.
- Settings are those of screen 3 (pt, Qwen3-0.6B-Base, LoRA r16 alpha 32 all-linear, max_length 256, batch 16,
  1 epoch, bf16, warmup 0.05, gradient checkpointing on), except where a row says otherwise.
- Triage uses `corpus-quick` (900 rows, 57 steps) with seeds 1 and 2, KL on 10 000 tokens and 300 rows. A plain
  quick run takes about 1.3 minutes including evaluation.

| Round | What | Runs | GPU time (est.) |
| --- | --- | --- | --- |
| T0 | Scale screen 3's plain 5e-5 checkpoints by α 0.25 and 0.5 (evaluation only); places M1 5e-5 on the frontier | 6 evals | 3 min |
| L0 | Memory check: plain with checkpointing off, plain with lean-loss (checkpointing off), quick corpus, seed 1 | 2 | 4 min |
| T1a | Plain at 2.5e-5, 5e-5, 2e-4 (spec `triage-1-plain`, the same out folder as T1b) | 6 | 8 min |
| T1b | At 1e-4 and 4e-4 (spec `triage-1`); 19 arms in the next table | 76 | 110 min |
| T1c | Scaling of plain 2.5e-5 and 1e-4 checkpoints by α 0.1, 0.25, 0.5, 0.75 | 16 evals | 5 min |
| T3 | Full training: plain at 1e-5, 2e-5, 4e-5 and M2 at 1e-5, 4e-5; after a one-run memory check; skipped if it does not fit | 10 | 15 min |
| T4 | Graft: plain on Qwen3-0.6B (instruct) at 1e-4 and 4e-4 against T1's base checkpoints grafted onto instruct; measures on instruct with its chat template | 4 + 4 grafts | 10 min |
| **Triage total** | | | **about 2.7 h** |
| C1 | Big corpus, 3 seeds: plain (with lean) at 5 rates and scaled; M3, M11, M5 at 1e-4, 2e-4, 4e-4; plain without lean at 1e-4 (revised after triage 1, section 4.1) | 45 + about 140 evals | about 3.5 h |
| C2 | Survivor pairs (M3+M11, M3+M5, M11+M5) at the best C1 rate, 3 seeds, under G7 (revised: replay is out) | 9 + 3 plain | about 1 h |
| **Total** | | | **about 7 h, of which triage 2.7 h** |

Arms of T1b (each at 2 rates × 2 seeds = 4 runs):

| Arm | Configuration | Control or question |
| --- | --- | --- |
| plain | — | the baseline |
| M1 | cost-placement share 0.25 | |
| M1-random | M1 with `choose: random` (to be built) | the evidence's control |
| M3 | input-projection | |
| M5 | fisher-pullback keep 0.5 | E0 scaling is its control |
| M6a | fisher-selection share 0.5 (already trains on fewer rows) | |
| M6a-random | M6a with `score: random` (to be built), share 0.5 | the control; also the time baseline for every speed module |
| M9 | masked-input | |
| M10 | tfidf-loss | |
| M11 | curvature-init | |
| M12 | component-lr, warmup 10 (20 at 188 steps) | |
| M13 | step-search | |
| M14 | self-probe | |
| M17 | terminal-averaging | |
| M20-5 | replay share 0.05 | the paper's weak-shift value |
| M20-25 | replay share 0.25 | the paper's strong-shift value |
| M21-freeze | settle-stop, kl_budget 0 | GradES's freezing alone |
| M21-budget | settle-stop kl_budget 0.75, monitor on | the forgetting-budget stop |
| lean | lean-loss, checkpointing off | null on outcome, gain on time |

- **SE decision:** every existing module goes through T1, also those the evidence marks "drop". Four quick runs
  cost 5 to 13 minutes, and a uniform rule applied to all is worth more than saving 40 minutes.
- If lean-loss passes, it becomes part of plain for C1 and C2, and every arm is timed against the faster plain.
  Otherwise the other modules' time ratios would look better than they are.
- Order on the GPU:
  1. screen 3 pause;
  2. T0;
  3. L0;
  4. T1a, T1b, T1c;
  5. T3, T4;
  6. analysis (CPU);
  7. C1;
  8. C2.

  T0 and L0 can run as soon as H1 and lean-loss exist; T1 needs H1 to H5.

### 4.1 After triage 1: C1, T3 and T4 (revised 2026-12-31)

Triage 1 is analysed in [triage-1.md](../reports/triage-1.md): M3, M11 and M5 pass, lean-loss passes as the
speed module, the rest is out. Two findings change C1 (SE decision; the gates and the confirmation rule stay
as written in `triage-rules.json`):

- Scaling a plain run trained at a high rate beats plain trained at a lower rate (plain 4e-4 × 0.5: cloze 2.22
  at KL 0.38; plain 1e-4: 1.79 at KL 0.51). Survivors are therefore tested at the rates where plain is
  strongest.
- Plain in C1 and C2 is plain with lean-loss and checkpointing off.

| Arm | Rates | Seeds | Runs | Scaled evaluations | Role |
| --- | --- | --- | --- | --- | --- |
| plain (lean) | 2.5e-5, 5e-5, 1e-4, 2e-4, 4e-4 | 3 | 15 | F ∈ {0.1, 0.25, 0.5, 0.75} per checkpoint (60) | the per-seed envelope E1 |
| M3, M11, M5 | 1e-4, 2e-4, 4e-4 | 3 | 27 | F ∈ {0.25, 0.5, 0.75} per checkpoint (81), reported only | the survivors |
| plain without lean | 1e-4 | 3 | 3 | — | paired check of lean on the big corpus |

- **Gate (unchanged):** each survivor's unscaled checkpoint against E1 of the same seed; the 95 % CI of the
  paired Δg above 0 at 2 of 3 rates.
- **Lean check:** lean stays part of plain if, at 1e-4 over 3 seeds, the CI of the paired Δg (lean minus no
  lean) lies within ±b and the time ratio is ≤ 0.85. If it fails, C1's other times are recomputed against plain
  without lean and lean goes back to the author.
- **Reported, not judged:** Δg on the wiki axis; ΔQA; the "frontier Δ" of each survivor (mean vertical distance
  of its scaled family F ∈ {0.25, 0.5, 0.75, 1} from E1 over the KL range they share); the time of M11's
  initialisation and M5's pull-back on the big corpus.
- **C2:** survivor pairs at the best C1 rate, 3 seeds, under G7; only pairs whose members both pass C1.

**T3 (M2, full training).** Not run in triage 1. Criteria fixed now:

1. A one-run memory check, plain full training at 1e-5, quick corpus, lean on. If the peak is above 15 GiB, T3
   is skipped and M2 stays `planned` with that reason.
2. Plain at 1e-5, 2e-5, 4e-5 and M2 at 1e-5, 4e-5, 2 seeds, quick corpus (10 runs).
3. The envelope is built from the full-training plain runs; scaling full weights (θ0 + F(θ − θ0)) needs a
   small harness change (developer, before T3).
4. Gates G1 to G6 as for LoRA, against that envelope. Passing sends M2 to C1 at its best two rates.

**T4 (M4, graft).** Not run in triage 1. Criteria fixed now:

1. Plain on Qwen3-0.6B (instruct, chat template) at 1e-4 and 4e-4, 2 seeds (4 runs), and its scaled points:
   the instruct envelope.
2. T1's plain base checkpoints at the same rates grafted onto instruct (4 grafts, evaluation only).
3. G1 to G5 against the instruct envelope; the measures are taken on instruct with its chat template.

**Estimated GPU time:** T3 and T4 about 0.5 h, C1 about 3.5 h, C2 about 1 h (assumed, from the triage-1 run
times scaled to the big corpus). Order: T3 memory check, T3, T4, C1, then C2.

### 4.2 Retest R1: M17, M20, M21 and M7 in their regime (written 2026-12-31 20:30 CET, before the run)

The author decided: "withdraw the seven and retest the other four". The seven (M1, M6a, M9, M10, M12, M13, M14)
acted and lost. The four did not get a fair test (lead's check, [triage-1.md](../reports/triage-1.md) section 7).
Design by the senior system engineer (**SE decision** throughout). The author can overrule any of it.

**This is a rerun after seeing results.** The four were chosen for a second test because of how triage 1 came
out. What changes is the test conditions: in triage 1 these modules either did not act or were judged in pooled
cells where they cannot act. What does not change is the pass mark: the confirmation rule of `triage-rules.json`, the
per-seed envelope of plain and scaled plain, 3 seeds, corpus-v2, the frozen code of C1
(`data/runs/c1-code-source`). R1 skips the triage gates and goes straight to the confirmation rule, which is the
stricter of the two (3 seeds, a 95 % interval). **A module that fails R1 is withdrawn under section 7 and is not
retested again** unless new external evidence appears.

Why each module's conditions change (from triage 1's logs and [evidence.md](../reports/evidence.md)):

| Module | Triage 1 | Its evidence | R1 condition |
| --- | --- | --- | --- |
| M17 terminal-averaging | 57 steps, cosine to zero: the last iterates hardly differ; cloze changed by about 0.003 | averaging (LAWA lineage, 2609.25482) works on long runs at a constant or high rate | constant rate, 2 epochs |
| M21-freeze (GradES) | bit-identical to plain, `lotse_frozen_share` 0 in every cell | GradES freezes matrices whose gradient has settled, late in fine-tuning | the same constant, 2-epoch run: repeated data lowers the loss and the gradient while the rate stays up |
| M21-budget | stopped only at 4e-4, and no earlier than 55 % of the run | early stopping (rated strong as a practice); the budget is our own | the same run, with the budget free to act from the start (defect 1) |
| M20 replay | helped at 4e-4 (KL 0.79 against 2.35 at equal cloze), pooled by G1 with 1e-4, where plain on the quick corpus hardly forgot; ran at about 1 % instead of 5 % and 25 % (defect 2) | strong (Ibrahim et al.: 5 % for a weak shift, 25 % for a strong one) | C1's schedule at 1e-4, 2e-4, 4e-4, where plain on corpus-v2 forgets (KL 1.40, 2.21, 2.56), at the nominal share |
| M7 monitor | instrument; only consumer is M21-budget | not rated | goes with M21-budget (below) |

Two defects found in the triage-1 logs. Both are designed around, and no code changes. The team lead should
record both in `issues.md`:
1. `settle-stop` checks the forgetting budget only after `start` × the run (default 0.55). The manifest describes
   `start` as the earliest freeze only. In triage the budget therefore became "stop at 55 %". R1's budget arm sets
   `start 0` and `ratio 0`, so it never freezes and tests the budget on its own. The freezing form is tested by
   M21-freeze.
2. `replay` adds whole reference rows, and MS-SWIFT's default `truncation_strategy delete` then drops every row
   above `max_length` 256. In triage 1, 41 of 45 and 213 of 225 replay rows were dropped ("Dataset filtered" in
   `train.log`; plain has no such line). R1's replay arms set `truncation_strategy right` per arm, so each replay
   row keeps its first 256 tokens. No corpus-v2 row is longer than 256 tokens, so plain is unchanged. Replay's
   share stays the module's share of rows. The share of tokens is larger and is reported. Why replay helped in
   triage 1 with about 1 % of rows is not explained yet.

**Arms** (every arm has lean-loss; plain is plain with lean-loss, as in C1; seeds 1, 2, 3):

| Spec | Schedule | Rates | Arm | Configuration | Runs |
| --- | --- | --- | --- | --- | --- |
| `r1a.json` → `data/runs/r1-const` | `constant_with_warmup` (5 % warmup), 2 epochs = 376 steps | 5e-5, 1e-4, 2e-4 | plain | — | 9 |
| | | | M17 | terminal-averaging, defaults (blend 0.55, 8 snapshots, spacing 0.01) | 9 |
| | | | M21-freeze | settle-stop, defaults, `kl_budget 0` (as triage) | 9 |
| | | | M21-budget | settle-stop `kl_budget 0.75` (as triage), `ratio 0`, `start 0`; monitor defaults | 9 |
| | | | plain-xF | plain scaled by F ∈ {0.1, 0.25, 0.5, 0.75} (evaluation only) | 36 evals |
| `r1b.json` → `data/runs/r1-replay` | C1's: cosine, 1 epoch = 188 steps | 1e-4, 2e-4, 4e-4 | plain | — (the harness always runs it; reproducibility check against C1) | 9 |
| | | | M20-5 | replay share 0.05, `truncation_strategy right` (197 steps) | 9 |
| | | | M20-25 | replay share 0.25, `truncation_strategy right` (235 steps) | 9 |

- Rates of R1a: a constant rate over 2 epochs at 5e-5 has the same integral of the rate as C1's cosine at 2e-4.
  All three rates are therefore in the range where plain forgets, which is the regime of the budget and of
  averaging. A lower rate would add a point that only scaled checkpoints dominate.
- Why 2 epochs rather than more: the GPU budget below. With the module's defaults, the first freeze decision falls at
  step 210, in the second pass over the data.
- The arm names are those of `triage-rules.json`, so the fixed rules file judges them unchanged.

**Baseline.** R1a: the per-seed envelope of R1a's own plain and plain-xF, in the same schedule. R1b: the per-seed
envelope of C1 (`data/runs/c1`: plain at 2.5e-5 to 4e-4 and its scaled checkpoints, with the same code and settings)
together with R1b's plain. R1b's plain must reproduce C1's plain: cloze within 0.01 per seed. C2 reproduced it bit
for bit. A larger difference is reported, and the pooled envelope stands.

**Pass rule** (the confirmation rule, unchanged; computed by `python -m lotse.triage --confirm
data/experiments/triage-rules.json data/runs/r1-const` and `... data/runs/c1 data/runs/r1-replay` with the tool of commit
7860d82; since P1-H the tool reports confirmation without the flag):
- M17, M21-budget, M20-5, M20-25: the 95 % t interval of the paired Δg (arm minus the envelope of its seed, at the
  arm's KL) lies above 0 at 2 of 3 rates. A rate whose KL lies outside the envelope is not judged (no
  extrapolation). At least 2 rates must be judged.
- M21-freeze (a `speed` arm in the rules): time ratio ≤ 0.85 (MS-SWIFT's training time against plain's), and at
  every judged rate the lower bound of the interval of Δg is ≥ −0.10.
- Per module: **M20** passes if one of its two shares passes. That gives two tries, which is said here; the rule
  of 2 of 3 rates with the interval above 0 holds for each. **M21** stays if one form passes; the form that fails is
  reported, and the author decides whether its parameter goes. **M7** is not judged on its own: it stays if
  M21-budget passes and is withdrawn with it otherwise, as section 6 says for instruments.
- A rule that is written down but does not change the verdict: if M21-freeze fails only on Δg against the
  envelope, while Δg paired against plain of the same seed and rate (arm Δg minus plain's Δg) has every lower bound
  ≥ −0.10, the result goes to the author as "measures disagree". This is the same open question as triage-1
  question 2. The reason: under the envelope, an unchanged plain run already scores −0.26 at C1's 1e-4. The
  verdict stays the rule as written until the author answers.

**Validity checks before judging** (a cell that fails one is not judged and is reported):
- R1b: no "Dataset filtered" line in the replay arms' `train.log`, and the step count equals
  ⌈(3000 + share × 3000) / 16⌉.
- M17: `lotse_averaged_snapshots` 8.
- M21-budget: "settle-stop at step N: the measured forgetting passed the budget" in every cell. A cell where the
  budget was never reached is judged as it is and marked.
- M21-freeze: `lotse_frozen_share` over the steps and the stop step or reason are recorded. If the share stays 0
  in every cell, M21-freeze did not act in this regime either. It then fails by the time rule and is withdrawn as
  "does not act at 0.6B LoRA". GradES's own Qwen3-0.6B LoRA table shows no saving either (892 s against 907 s).

**Reported, not judged:**
- **The papers' comparison:** each arm paired against plain at the same rate, seed and schedule: Δ cloze gain, KL
  ratio, wiki KL ratio, ΔQA, time ratio. For M17 this is the averaging effect alone, because its training
  trajectory is plain's and only the final blend differs (assumed: the module
  only reads the weights while training).
- Δg on the wiki axis (per-seed wiki envelope). For replay and the budget, this axis is the one no module reads:
  replay trains on the reference fit part, and the monitor's stopping KL is measured on 1024 tokens of the
  reference test part. If an arm passes on the reference axis but not on wiki, that is reported to the author (the
  same question as triage-1 question 1). Until then, the reference axis decides as written.
- ΔQA against the QA envelope (cloze decides; section 3.4).
- Time and peak memory. For replay, the share of tokens and the number of steps. For M21-budget, the stop step
  per rate.
- M7: the monitor's last measured KL against the evaluated KL at the stop (the instrument's accuracy).
- Context across regimes: R1a's arms and plain against C1's cosine 1-epoch envelope. These are different lengths,
  so this is orientation only. It answers whether a constant rate with M17 is worth choosing at all over Lotse's
  default schedule. A cosine 2-epoch plain at the same rates would answer it properly, but at 38 more minutes it
  does not fit the budget.

**What the harness cannot express, and what R1 does instead:**
- Per-arm learning rates and seeds belong to the experiment. Replay and the constant-rate arms are therefore two
  specs.
- Per-arm `swift` overrides can set the schedule and truncation (checked: `experiment.check` accepts both). A
  cosine 2-epoch arm was left out for time, not for the harness.
- `lotse.triage --confirm` judges every arm of the rules file it finds. The C1 survivors that appear in the R1b
  analysis are ignored there, because they were decided in C1.

**GPU time** (estimated from C1: plain at 188 steps about 2.6 min per run including evaluation, of which about
58 s is not steps; 0.52 s per step; a scaled evaluation about 19 s):

| Part | Runs | Estimate |
| --- | --- | --- |
| R1b plain, M20-5, M20-25 | 9 + 9 + 9 | 23 + 25 + 29 = 77 min |
| R1a plain, M17, M21-freeze | 9 each, 376 steps, about 4.2 min | 3 × 38 = 114 min (M21-freeze less if it stops) |
| R1a M21-budget | 9, stopping at about step 30 to 130; statistics once (the monitor needs them) | about 20 min |
| R1a scaling | 36 evals | about 12 min |
| **Total** | 54 runs + 36 evals | **about 3.7 h**; about 4.1 h if the budget stops late |

Order on the GPU: R1b first (shorter, and C1's plain is reproduced first), then R1a, then the scaling
(`data/experiments/r1.sh`, log `r1.log`). The team lead starts it.

## 5. What to build, in order of expected value

| # | Item | Owner | Acceptance test |
| --- | --- | --- | --- |
| 1 | H5 frontier analysis: envelope, Δg, KL ratio, categories, gates, rank S, from `triage-rules.json` | developer B | on screen 3's data it gives M1 Δg = -0.91 ± 0.01 at 1e-4; unit tests on a synthetic table with a known hull |
| 2 | H1 evaluation-only scaling (`lotse experiment scale SPEC --arm plain --factors ...`) | developer B | α = 1 reproduces the run's measures to 1e-4; α = 0 gives KL ≤ 1e-6 and gains 0 |
| 3 | lean-loss (in progress) | developer B | unit: loss and gradients equal MS-SWIFT's cross-entropy (1e-5 in fp32, 1e-3 relative in bf16) with padding and -100 labels; L0: step-1 loss equal to 1e-3, peak memory ≤ 14 GiB, s/step ≤ 0.85x of plain with checkpointing; T1: Δg and KL ratio within the noise band. If faster fails but it saves ≥ 1 GiB, it stays as a memory option with `checkpointing: keep`; otherwise it is out |
| 4 | H2 time and memory in `result.json`: startup, Lotse before, steps × s/step, Lotse after, peak memory | developer B | the parts add up to `train_seconds` within 5 % |
| 5 | H3 second forgetting measure F_w: wikitext-103 test as jsonl (prepared once on CPU), `measures.kl_extra` | developer B | start against start gives 0; adds ≤ 6 s per run |
| 6 | H4 per-arm overrides: an arm may be `{"modules": {...}, "swift": {...}}` (the old form stays valid); needed for T3 and T4 | developer B | `check` refuses overrides of seed, learning rate and output folder |
| 7 | M1 `choose: cost\|random`, M6a `score: fisher\|random` | developer B | random mode measures no gradients; different seeds choose different matrices or rows; the same count as the guided mode |
| 8 | M20 replay (built) | coordinator | rows added = share × rows ± 1, all from the fit part (checked by hash against the test part) |
| 9 | M21 settle-stop (built) | coordinator | unit: a frozen matrix no longer changes; the run ends when all have settled; with a budget it ends within one monitor interval after the KL passes it |
| 10 | H6 (optional) score the start model once per experiment, or evaluate LoRA runs with one model load through PEFT's `disable_adapter` | developer B | identical measures to 1e-4 on 3 finished runs; evaluation 30 % faster |

Not built:

| Idea | Reason |
| --- | --- |
| Packing | an MS-SWIFT and Luntu setting, not a Lotse module |
| Caching frozen-layer outputs | no frozen prefix with all-linear LoRA, and one epoch gives no reuse (evidence: drop) |
| Backward truncation | only worth building if a placement or freezing module (M1, M21) and lean-loss both pass C1, since it needs checkpointing off; decided after C1 |
| GradES as its own module | its freezing is M21-freeze; its own table shows no gain for Qwen3-0.6B with LoRA (892 s against 907 s) |

## 6. Removing from the earlier ideas now

The planned modules below have no code and no measurement. Their evidence is weak, or, for M15, aims at safety
rather than training outcome. **SE decision:** remove them from the manifest now and record them in the
collateral-aware proposal as "not pursued", with the reason and the condition to try again.

| Module | Rating (evidence.md) | Condition to try again |
| --- | --- | --- |
| M6b spaced-replay | weak | M20 replay passes C1, and a replay schedule shows room above a fixed share |
| M16 replay-on-demand | weak | the same as M6b |
| M8 proximal-distillation | weak | an independent result at ≤ 3B |
| M19 speculative-distillation | weak | the same as M8 |
| M18 mix-merge | weak | an independent result beyond merging |
| M15 dual-null | medium, safety only | the author asks for safety retention |

M7 monitor and M0 statistics are instruments: they stay while a surviving module needs them (M3, M5, M21's budget)
and go with the last one.

## 7. What "throw out" means

In the repository (`/prj/lotse`):
1. Remove the manifest entry, the module file, its tests, its examples and its parameters in `docs/cli-help.md`.
   A withdrawn module is removed completely, as if it never existed: no list, no special message; a
   configuration that names it gets the ordinary "no module is called …" (development.md: "Backward
   compatibility is prohibited before version v1.0.0").
2. One commit per round ("Withdraw the modules that did not hold up in triage 1"). Its message names the last
   commit that still has the code.
3. Record the result in three places:
   - `docs/reports/triage-1.md`: the category table of every arm, the gate that decided, the run folders;
   - the collateral-aware proposal: the module's mentions removed, so it reads as if the module never existed;
   - an entry in `docs/records/development.md`.

   Run data stays in `data/runs`.
4. Modules that pass confirmation go to `ready`. Their measured numbers go into `pros`/`cons` with the setting
   they were measured in ("Qwen3-0.6B, 1 epoch, corpus-v2").

In Luntu (the ferry side; it follows the layout in [`docs/proposals/done/lotse-in-luntu.md`](../../proposals/done/lotse-in-luntu.md)):
1. A withdrawn module disappears from the module list, because the list comes from the manifest.
2. Otherwise it is removed completely, as if it never existed (no list, no special message), per the pre-v1.0.0
   rule: a draft or preset that names it is refused like any module the server does not offer.

## 8. Agent dispatch

At most 4 agents at once. One GPU job at a time. Test containers only through
`flock /tmp/lotse-docker.lock docker run --rm --memory 2g --memory-swap 2g ...`. The screen 3 container runs
outside that lock, so the lock does not prevent a second GPU job; the coordinator keeps the GPU queue.

| Agent | Now | After T1 |
| --- | --- | --- |
| Coordinator | Pause screen 3 after the current run; run T0 and L0 when items 2 and 3 exist; then T1 to T4 | run C1 and C2; apply the withdrawals |
| Developer B (resume) | Items 1 to 7 in that order (lean-loss and the analysis first); the T1 specs and `triage-rules.json`; unit tests through the lock | items 9 and 10 if useful; the withdrawal commits |
| Researcher (resume) | Rate M20, M21 and lean-loss in the dossier's format; pin the papers still cited only as "source"; check the literature on facts stored but not retrievable by questions (for example Allen-Zhu and Li, Physics of Language Models 3.1) for the cloze-QA question | rate the controls that turned out to match a module |
| System engineer (me) | — | done 2026-12-31: [triage-1.md](../reports/triage-1.md) and section 4.1 |
| Developer A | busy on ferry | — |
| UI developer | — | the "withdrawn" handling in Luntu, once the interface line is approved |

## 9. Open questions for the author

1. **Which outcome counts:** facts in document form (cloze, chosen before screen 3) or answers to questions about
   them (QA)? They disagree strongly for M1 (section 1). Until you choose, cloze decides and a module that wins
   only on QA is parked.
2. **Replay as the default:** if M20 passes, should every Lotse training get replay by default, and C2 then judge
   every module on top of it?
3. **What is withdrawn but matched by a control** (for example "a quarter of the matrices, at random"): should
   Lotse offer it as a plain setting, or only report it?

## 10. Verified and assumed

- **Verified** (read from files): the screen 3 numbers in section 1; the quick-fast table; the module and planned
  lists in `manifest.py`; M6a already has a `share` of rows; checkpoints are kept in each run folder; the harness
  snapshots its code into `OUT/code`; `wiki.test.raw` exists.
- **Assumed:**
  - the run time estimates (from quick-fast and screen 3 means);
  - that full training of the 0.6B model fits 16 GB;
  - that MS-SWIFT's checkpointing off with lean-loss stays under 14 GiB;
  - the reading of the cloze-QA disagreement as format damage.
- **Found on the way:** the manifest gives the number M20 to both `lean-loss` and `replay`. One of them needs a new
  number (M22 is free).
