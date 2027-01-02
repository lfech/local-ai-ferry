# Verification of the next-steps proposal

Verification engineer, 2026-12-31 (CET). Read-only apart from the four edits listed below; no GPU, no commits. Target:
[next-steps.md](../../proposals/next-steps.md) against [quality](quality.md), [speed](speed.md),
[evaluation](evaluation.md), [c1](../c1.md), [method-triage](../../proposals/method-triage.md), the
[development record](../../records/development.md) and `data/runs/{c1,c2,r1-replay,r1-const}/**/result.json`.

**How.** Recomputed on the host with `lotse.triage.read_results`, `envelope`, `at_x` and `interval`. Per-seed envelope
from C1 `plain` and `plain-x*` (R1b: C1 plus R1b's plain), on `kl` and `kl_wiki`, with the paired 95 % t interval over
seeds 1 to 3. Scripts: `/tmp/claude-1000/s/262773502430/scratchpad/v1.py` to `v4.py`. Run data read at about
23:00 CET; r1-const then held 9 of R1a's plain cells and no module cell (preliminary). The padding share was checked
with characters instead of tokens, because the host has no tokenizer. I checked 11 external sources on the web.

## Recomputed and correct

| Claim in the proposal | Recomputed | Verdict |
| --- | --- | --- |
| M20-25 Δg ref +0.97 to +1.09; wiki +0.58, +0.70 (2e-4, 4e-4) | ref +0.97/+1.09/+1.09; wiki +0.37 (1e-4), +0.58, +0.70; every interval above 0 | correct |
| Replay vs plain, same rate and seed: cloze −0.07 to +0.01, time 1.27–1.37× | M20-25: Δcloze −0.066 to +0.008; `time_swift` 1.28–1.37×, `train_seconds` 1.27–1.37× | correct |
| M3 wiki +0.26 at 2e-4 and 4e-4; M11 +0.03; M5 −0.10 to −0.05 | +0.26, +0.26; M11 +0.03/+0.03/+0.04; M5 −0.10/−0.07/−0.05 | correct |
| M3 ×0.5–0.75 at 4e-4: ref +0.99–1.01 against M3+M11 +1.03; wiki +0.45 against +0.31 | ×0.5 +0.99/+0.46, ×0.75 +1.01/+0.45; M3+M11 +1.03/+0.31 | correct (wiki +0.45–0.46) |
| M3+M11 costs 1.19× M3 | c1.md C2 table (full cost); MS-SWIFT `train_seconds` alone gives 1.13× | correct as cited |
| Evaluation 36 % of C1 (59 of 165 min) | Σ `evaluate_seconds` = 59.0 min (45 trainings + 141 scaled); results span 16:10–18:55 = 165 min (the record's 16:05–18:55 = 170 min gives 35 %) | correct |
| 0.53 s plain step | 0.527 s mean, n = 15 (0.49–0.63) | correct |
| R1b's 9 plain runs, 23 min; plain reproduced C1 bit for bit twice | train + evaluation 21.3 min (≈ 23 min wall clock at 2.6 min per run); max Δcloze 0.000 | correct |
| ≈ 3 documents per fact in 3 formats; 36 % filler | 3 000 rows: 1 000 datasheets, 1 000 service notes, 1 000 catalogue texts; 36.2 % of sentences recur ≥ 20× ("Use only approved spare parts." 548×) | correct |
| Padding share (speed: 29 %) | random batches of 16, character proxy: 31 % | consistent |
| Backend plan S1 ≤ 0.20 s against 0.68 s | lotse-backend.md §5 | correct |
| C1-sized round ≤ 120 min (A) | 165 − (59 − 186 × 4 s) ≈ 118 min, without the new evaluation pack | consistent (A) |

## Findings

Severity: **H** = changes a gate or the meaning of an acceptance criterion; **M** = a wrong number, a missing caveat
or a dropped item that matters; **L** = wording or a source detail.

| # | Sev | Claim (proposal) | Source | Verdict | Fix |
| --- | --- | --- | --- | --- | --- |
| 1 | H | Phase 1 accept: "≤ 5 s per checkpoint without benchmarks", round ≤ 120 min; phase 2 and 3 GPU hours | evaluation §2 (exact match 0.5 min, generation 1 min, 4 KL probes 20 s per checkpoint; experiment 1 assumes 4 min), §4 item 2 (pack on every run) | inconsistent | Say that 5 s and 120 min cover today's measures only. Name the checkpoints the pack runs on (for example unscaled cells and the seed-1 families). Add the pack's cost (A) to phase 2 and 3: at 4 min on all 186 checkpoints of a C1-sized round it would add about 12 h |
| 2 | H | Phase 1: "Judge R1a and R1b by their written rule, M21-budget on wiki" | method-triage §4.2: the reference axis decides; wiki is reported and goes to the author | contradicts itself and the rule fixed before the run | Judge by the written rule. Report the wiki result and put it to the author under D1. Do not change the judged axis of a running experiment |
| 3 | H | Phase 2 accept: "paired wiki frontier Δ ≥ +0.05, 95 % interval above 0 over 5 seeds"; "inside E1's interval" | evaluation ("How the numbers were computed") defines frontier Δ on seed means against the pooled envelope | unsupported: no per-seed frontier Δ exists, so no paired interval; "inside the interval" has no margin | Define frontier Δ per seed (seed s family hull against seed s envelope over the shared KL range). Give a non-inferiority margin for accuracy and benchmarks. Budget plain and scaled plain for seeds 4 and 5: the per-seed envelope has 3 seeds today |
| 4 | M | "E1's bounds" (phase 1, phase 2 speed) and "E1 is plain plus replay" | lotse-backend §5: E1 is step equivalence; method-triage §3.1: E1 is the envelope with replay | ambiguous | Rename one of the two, for example "EQ1 bounds" for the backend check |
| 5 | M | Finding 1: "wiki KL 11–31 %" for M20-25 | 31 % is M20-5 at 1e-4; M20-25 gives 10.6–16.8 % | wrong | **Edited** to 11–17 % |
| 6 | M | Finding 3: "Every method ends at cloze 3.1–3.2 nats after 1 epoch"; R1a "2 seeds" | Unscaled seed means: plain 1e-4 2.83, M3+M11 2.83, M5 0.88–1.32; maximum M11 4e-4 3.16. R1a now has 9 plain cells: −0.04 to +0.08 against C1's pooled envelope on reference, −0.11 to +0.07 on wiki | wrong as worded (the source's claim is a ceiling); outdated | **Edited** to "No method gets above … (highest 3.16)", R1a 3 seeds |
| 7 | M | Reconciliation: engine "about 1.2–1.4× end to end (A)" | Amdahl: training < ½ of a round, engine 1.3–2× per step → at most 1.13–1.33× | wrong estimate | **Edited** to 1.1–1.3× |
| 8 | L | Finding 4: "about half of the 0.53 s step is host overhead" stated as fact | speed: D, from a profile with checkpointing on corpus-quick; the lean step is unprofiled | estimate without a mark | **Edited**: (A) mark added |
| 9 | M | Finding 2 states M3-scaled "matches … beats" with no caveat | evaluation §1.3: rival picked from 12 scaled cells after the fact, "a hypothesis, not a verdict" | overstated | Add the selection-effect caveat. The decision table already defers the call, which is right |
| 10 | M | Stop list: M5, M11+M5, M3+M5, M11 alone | By the written confirmation rule M5 and M11 are `ready`; wiki gating is D1 | needs a condition | Mark it "if D1 is approved". M5 also has a written basis in method-triage §3.4 item 3 (uniform scaling explains it on wiki) |
| 11 | M | D1 + D3 make wiki the gate for every arm (replay reads the reference) | evaluation §2: the wiki probe is the first 20 000 tokens, about 5 of 60 articles, unshuffled | dropped | Before wiki becomes the gate for everything, shuffle and widen it, or name the phase-1 probes as co-gates |
| 12 | M | Phase 1 pack: "tinyBenchmarks ARC-e, HellaSwag, GSM8K, MMLU" | Web: tinyBenchmarks' ARC is ARC-Challenge (`tinyAI2_arc` card: "AI2_arc challenge", 100 items). quality §7: HellaSwag separates small models poorly, ARC-Challenge is too noisy at 1B; evaluation keeps HellaSwag | unsupported, and the reports disagree without a reconciliation | Build a 100-item ARC-Easy subset of our own, or drop ARC-e. Reconcile HellaSwag (keep it as a continuous log-likelihood measure, or drop it) |
| 13 | M | Phase 2: about 15 arms × rates judged at the 95 % level | quality §7: Holm correction or one pre-registered comparison per arm | dropped | Add Holm, or pre-register the one comparison per arm, in the spec |
| 14 | M | Phase 3 accept: "interval above 0" on the real corpus; "wiki KL no worse"; "held-out entities" | evaluation experiment 5 uses 2 seeds (t = 12.7); quality §3.2 judges diversity on all entities (held-out phrasings); §3.3 uses held-out entities | not measurable as written | ≥ 3 seeds (5 to decide). Margin: KL ratio ≤ 1.1, or Δ within b. Give each test its own criterion |
| 15 | M | Harness fixes "items 1, 3 to 6, 8" leave out item 7 | evaluation §4 item 7: the lean-loss GPU test is red by its tolerance, so the GPU suite cannot show regressions while the speed changes land | dropped | Add item 7 to phase 1 |
| 16 | L | Header: R1a "is not used" | Finding 3 and the epochs row use R1a's plain cells | inconsistent | Say "only its plain cells, preliminary" |
| 17 | L | Stop list reasons: update-side methods "each contradicted or dominated by M3"; label smoothing "suppresses facts or repeats scaling" | quality §2, §8: MiLoRA weak, EVA incompatible, O-LoRA nothing to add, LoRA+ brittle; label smoothing has no forgetting evidence | overstated | Give the reasons as quality gives them |
| 18 | L | Engine-side evaluation listed under speed's "Not worth it" | speed §4 rates it "low now"; it is not on that list | misattributed | Cite speed §4 |
| 19 | L | Not in the plan: post-hoc tests (per-layer-group scaling, intruder damping, seed averaging; evaluation only), MLP-only adapters (−15 to −25 %, A), the Windows GPU-scheduling check, the Unsloth yardstick run, replay doing its own truncation | quality §5; speed §3, decision 4, §4; evaluation §4 item 4 | dropped without a reason | List them in the plan or in the stop list |
| 20 | L | Phase 1 accept: "within 2e-3 nats and 2 %" | — | ambiguous | Say which bound applies to the losses and which to KL |
| 21 | L | Phase 2 batch 8 and 32 have no rates; rank sweep 2 seeds (experiment 4) against "3 to screen" | speed §3: batch 32 at two rates around √2× the best rate | incomplete | Give the rates and seeds in the spec |

## External sources checked on the web

| Source | What the reports say | What it says | Rating fit |
| --- | --- | --- | --- |
| Ibrahim et al. 2403.08763 | 5 % replay for a weak shift, 25 % for a strong one | 5 % for English→English, 25 % for English→German; LR re-warming and re-decaying plus replay match full retraining | strong fits |
| tinyBenchmarks 2402.14992 | about 100 items, MMLU within about 2 % ("abstract read") | 100 curated items. The error, 1.3–2.4 points, is in the GitHub README, not the abstract. ARC is ARC-Challenge only | fits; error figure misattributed (L) |
| Vanilla LoRA 2602.04998 | tuned variants converge, within 1–2 % (and 0.43 % on Qwen3-0.6B) | 9 variants within 1–2 % once the rate is tuned; preprint. 0.43 % and Qwen3-0.6B are not in the abstract | strong only together with the AACL audit; alone a preprint |
| AACL 2026 audit (2026.aacl-long.291) | DoRA 0 of 7 cells; PiSSA reverses | DoRA no supported gain in 7 audited cells; PiSSA's +2.6 pp reverses under faithful settings; the long and short versions differ in cell counts ("2 of 15" not checked) | contradicted fits for DoRA and PiSSA |
| Allen-Zhu and Li 2309.14316 | 9.7 % → 41 % → 96.6 %; mixed training 86.6 % | Confirmed in the HTML (124M, from scratch) | strong for the direction fits (several groups) |
| Jiang et al., ACL 2024 (PIT) | +17.8 % | +17.8 % in the abstract (model not named there) | medium fits |
| Hägele et al. 2405.18392 | WSD matches cosine | "scales predictably and reliably similar to cosine"; NeurIPS 2024 spotlight | medium fits (pre-training) |
| Marek et al. 2605.26097 | KL on replay forgets least; λ = 10; Llama-3.2-1B; LoRA learns less, forgets more | KL to the base on replay data, confirmed; λ = 10 is the 205M experiment's, not stated for Llama; on Llama, KL works with self-generated and substitute text, NTP on substitute text forgets more; "LoRA learns less and forgets more" | KL form medium (LwF lineage) fits. Self-generated replay rests on this one preprint, so **weak** by the definition, not medium (L) |
| HF blog, packing with FA2 | 2× FLAN, 1.4× OrcaMath, identical validation loss | Confirmed | medium fits |
| NVIDIA WSL2 blog | short kernels slower; hardware GPU scheduling "strongly recommend[ed]" | Confirmed | V fits |
| Signal and Noise 2508.13144 | NeurIPS 2025; HellaSwag poor at small scale; ARC-Challenge noisy; ARC-Easy useful | NeurIPS 2025 poster; the blog names HellaSwag (scores too close) and ARC-Challenge (noisy). ARC-Easy's predictability is from Ai2's DataDecide blog | fits; ARC-Easy misattributed (L) |

## Edits made to next-steps.md

1. Finding 1: wiki KL "11–31 %" → "11–17 %" (M20-25 only).
2. Finding 3: "Every method ends at cloze 3.1–3.2 nats" → "No method gets above a cloze gain of about 3.1–3.2 nats
   … (highest 3.16)"; R1a "2 seeds" → "3 seeds".
3. Finding 4: an (A) mark with its reason on "about half of the 0.53 s step is host overhead".
4. Reconciliation table, engine row: "1.2–1.4× end to end" → "1.1–1.3×".

No direction, decision or acceptance criterion was changed. Findings 1–4 and 9–21 are for the evaluator or the team
lead.

## Verdict

The numbers behind the direction hold. Replay's Δg and KL ratios, the wiki-axis verdicts for M3, M11 and M5, scaled M3
against M3+M11, the share of time spent in evaluation and the step time all recompute, and the external sources
checked say what the reports claim, apart from small attribution slips. Three numbers were wrong and one estimate was
unmarked; all four are corrected. The plan is **not ready to be fixed in the spec** as written. Three acceptance
criteria are not measurable or are inconsistent: findings 1 and 3, and finding 14 for phase 3. Phase 1 changes R1a's
judged axis after the rule was written (finding 2). Finding 4's E1 name clash makes the speed bounds ambiguous.
Fixing them changes no direction. With those fixes and the caveats of findings 9 to 13, the proposal is consistent
with its three reports and with method-triage's rules.

## Re-check of the revised proposal (Opus 5.6, 2026-12-31 CET)

**Resolved (21 of 21):** 1 (evaluation tiers; phase 2: 70 trainings at about 3.4 min = 4 h, 140 checkpoints × 1 min = 2.3 h, 20 × 4 min = 1.3 h, sum 8.5 h, checked), 2 (R1 keeps its written rule), 3 (FΔ_s defined, seeds 4 and 5 budgeted, A margins), 4 (EQ1), 5–8 (my edits kept), 9 (provisional, selection effect), 10 (conditional on D1), 11 (wiki widened; `wiki-test.jsonl` has 60 articles, and the first 20 000 tokens are about 5 by chars/4, checked), 12 (own ARC-Easy-100; HellaSwag reported), 13 (one comparison per arm, Holm), 14 (3 and 5 seeds; t = 4.30 and 12.71 checked; KL ratio ≤ 1.1; criterion per test), 15 (GPU-test tolerance), 16–21.

**New items from the revision (no wrong numbers found; nothing edited):**

| # | Sev | Item | Fix |
| --- | --- | --- | --- |
| R1 | M | Phase 2 screening has no written rule: "at most 3 screened arms go on to 5 seeds" does not say how the 3 are chosen. The 5-seed interval reuses the 3 screening seeds, a selection effect that Holm does not correct | Write the screening rule (for example mean FΔ ≥ b at 3 seeds, top 3 by FΔ). Then confirm on seeds 4 and 5 alone, or a fresh 5, or report the reuse |
| R2 | L | "E1 has R1b's 3 seeds … with scaled points": R1b ran no scaled replay points (`r1-replay` holds only plain, M20-5, M20-25). With the probe widened (finding 11), C1's and R1b's baseline checkpoints need re-scoring on the new wiki probe, or old and new wiki numbers get mixed | List core-tier scaling and re-scoring of C1's plain and R1b's checkpoints, all seeds, in phase 1 or 2 (about 150 × 5 s, A) |
| R3 | L | D5 sends the trade-offs (batch, rank, dropout, MLP-only) through method-triage's speed rule, which needs 3 seeds × 3 rates; phase 2 screens batch and rank at 2 rates | Run a third rate, or state the deviation in the spec before the run |
| R4 | L | D2 now replaces the confirmation rule (2 of 3 rates on the unscaled cell) and G7 (≥ 0.05, KL ratio ≤ 0.9 or time ≤ 0.9×) for new rounds, but says so only implicitly | Say in D2 that FΔ replaces both for new rounds; method-triage's rules stay for C1, C2 and R1 |
| R5 | L | Footer: "Verified … findings resolved" was written before this re-check | Point it to this section |

**Verdict:** every original finding is resolved. The revised numbers trace to their sources, and nothing conflicts with
method-triage's pre-registered rules for C1, C2 and R1. R1 should be fixed before phase 2's spec is written. R2 to R5
are wording or scheduling. No edits were made in this re-check.
