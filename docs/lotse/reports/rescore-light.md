# Light-tier rescoring of every checkpoint (P1-E2)

2027-01-01 · Evaluation developer (Opus 5.5) · evidence: `data/rescore-light/` (`summary.json`, `analysis.txt`,
`analyse.py`; frozen code in `code/lotse`)

## What was done

All 521 records under `data/runs` (286 checkpoints and 235 scaled points; c1, c2, r1-replay, r1-const, triage-1,
triage-1-lean, pilot, quick-base, quick-fast, screen-1-v1 and screen-3) were rescored with the resident evaluator at the light tier: 600 rows, 20 000 reference tokens, C1's
extra wiki probe, the permuted-answer control for cloze and QA, exact match, 3-shot QA, and KL on five probes (wiki40,
code, maths, German, chat). About 105 GPU minutes. Reproduction of the 303 records with unchanged settings: QA gain
within 4.3e-7 nats, cloze gain 2.0e-7, reference KL 1.39 %, wiki KL 0.99 % (bounds 2e-3 nats, 2 %).

## Knowledge: nothing to improve on corpus-v2

The knowledge part is the true-answer gain minus the permuted-answer gain. For plain it is essentially zero: cloze
−0.008 nats on corpus-v2 and +0.015 on corpus-quick (cross-seed SD 0.001–0.002), QA −0.015 to +0.038, exact match minus
its control ±0.005. The 2.8–3.1 nats of cloze gain in C1, C2 and R1 are answer format, not entity facts. No arm moves
the knowledge part by more than 0.014 nats; the few intervals that exclude 0 are of that size among about 40
comparisons and carry no weight. Whether any module helps a model learn facts cannot be answered on this corpus; it
needs phase 3 (restatement) or a real corpus.

## Forgetting on the new probes at equal gain

Cloze gain minus plain's envelope at equal KL, mean of 3 seeds with 95 % t interval:

| Arm | wiki40 axis | 4 new probes (geometric mean) |
| --- | --- | --- |
| M20-25 replay (1e-4, 2e-4, 4e-4) | +0.69 [0.39, 1.00], +0.90 [0.69, 1.11], +1.01 [0.95, 1.07] | +0.82, +0.99, +1.05 (all intervals above 0.78) |
| M20-5 replay (1e-4, 2e-4, 4e-4) | +0.15 [−0.14, 0.44], +0.36 [−0.03, 0.74], +0.53 [0.10, 0.96] | +0.35, +0.55, +0.79 (all above 0.11) |
| M3, best of 12 cells (4e-4 ×0.5) | +0.94 [0.78, 1.11] | +1.08 [1.05, 1.11] |
| M3 unscaled | +0.30 to +0.47 | +0.44 to +0.75 |
| M3+M11 (1e-4) | +0.58 [0.18, 0.98] | +0.77 [0.58, 0.97] |
| M11, best (4e-4 ×0.25) | +0.51 | +0.58 |
| M11 unscaled | +0.04 to +0.27 | +0.06 to +0.27 |
| M5 unscaled, best (4e-4) | +0.51 [0.48, 0.55] | +0.59 |
| M11+M5 (1e-4) | +0.34 [0.32, 0.36] | +0.53 [0.50, 0.56] |
| M21 freeze | about 0 | about 0 |

Paired against plain at the same rate, every kept arm lowers KL on all five probes (ratios: M5 ~0.01, M11+M5
0.01–0.02, M20-25 0.06–0.16, M3+M11 0.08–0.22, M3 0.07–0.42, M20-5 0.10–0.30, M11 0.29–0.77), but at equal rate they
also learn less format, so the envelope view above is the fair one. Exception: M11 at 4e-4 raises German KL (ratio
1.17 [1.04, 1.31]).

## What follows

- The ranking of C1, C2 and R1 on forgetting at equal gain holds on four new probes: replay 25 % and scaled M3 lead,
  M3+M11 and M5 follow, M11 alone is weakest. M11's earlier reference-axis pass partly carries over (+0.06 to +0.27
  unscaled), but it is the weakest kept module.
- No module is shown to add knowledge; the gain they protect is format. This moves the weight of the next milestone to
  measuring knowledge on a corpus where plain learns some (next-milestone.md, K1).
- Caveats: the best M3 and M11 cells were picked after the fact out of 12; triage-1 has 2 seeds; no M22 (lean-loss)
  checkpoint exists, so lean-loss is not in this table (its equivalence is the numerics check's question).
