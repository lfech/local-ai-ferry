# Development record

[Project overview](../README.md) · [Development backlog](../specification/todo.md) ·
[Verification record](verification.md)

Entry format, newest first:

```md
## YYYY-MM-DD HH:MM CET — Title

- What was implemented, and why.
- "System engineer decision", where one was taken.
```

## 2027-01-01 06:30 CET — Audit fixes before v0.2.0: defaults limited to the measured scope, backend settings in triage

- The audit (L2) found no critical bug and three medium items; all are fixed. P1-S3: Liger is on by default only for LoRA in bf16, one process, CUDA, on qwen3 (measured) and qwen2, llama, mistral (same three kernels with the same settings); the cast-off default only for LoRA bf16 in one process; elsewhere the default is null with the reason in the log, and an explicit `on` is checked at launch. Every Liger kernel other than RMSNorm, RoPE and SwiGLU is passed off. The settings are decided at launch from `--model`'s config.json, before any module's prepare pass. Wording no longer claims unchanged arithmetic; Liger's measured difference is stated. Liger-Kernel is in Lotse's THIRD_PARTY_NOTICES.txt.
- P1-H4: triage compares each cell's backend settings (missing = Liger off, cast on) and refuses to pool differing cells; experiments may pin `backend_settings`; the evaluator refuses measure names that collide with its own; cli-help documents triage, the evaluator, fetch_packs.sh, the `scale` field, invalid runs and lotse-record.json.
- Verification: CPU suite 46 host plus 236 image tests OK (7 skipped); c1+c2 triage 0 mismatches; GPU checks (data/p1-s3/): Qwen3 LoRA defaults apply Liger (peak 8.88 GiB), a tiny Gemma records Liger null and trains, `LOTSE_LIGER=on` on gpt2 exits 2 before MS-SWIFT loads. The audit re-check is running.

## 2027-01-01 05:35 CET — Lean-loss GPU difference explained: fp16 autocast, no maths bug

- Numerics check (verification role; it ran on Opus 5.5, not 5.6 as dispatched). For the float32 test model MS-SWIFT enables fp16 autocast on the GPU, which wraps only `model.forward`: plain's head matmul runs in fp16, lean's head runs in float32 outside autocast. In float64 lean equals plain exactly; in float32 with `--fp16 false` bit for bit (20 steps, max per-matrix distance 0; 3.05e-6 with 64-position chunks; eager vs sdpa 6.1e-7). Lean's first-step gradient is closer to float64 than plain's (1.8e-3 against 1.1e-2). Gradient checkpointing and chunking play no part.
- The GPU equivalence test will run without autocast and take weights within max(10 × the eager-vs-sdpa distance, 1e-5), loss within 1e-6 and grad norm within 1e-5 relative (package P1-H3, done: on the GPU lean equals plain exactly, eager-rerun noise 5.24e-7, bound 1e-5; CPU suite 45 host plus 228 in the image OK). Evidence: `data/numerics-lean/`, `data/p1-h/lean-gpu-test-fp32.log`.

## 2027-01-01 05:20 CET — Light-tier rescoring: no module adds knowledge on corpus-v2; replay and scaled M3 lead on forgetting

- All 521 records rescored at the light tier from frozen code (105 GPU minutes); core reproduction holds on 303 records. Plain's knowledge part (true minus permuted-answer gain) is ≈ 0 (cloze −0.008 nats), so corpus-v2 teaches format, not facts, and no arm moves knowledge by more than 0.014 nats. On forgetting at equal gain, the C1/C2/R1 ranking holds on four new probes: M20-25 +0.82 to +1.05, scaled M3 up to +1.08, M3+M11 +0.77, M5 +0.59, M11 +0.06 to +0.27 unscaled; M11 at 4e-4 raises German KL. Report: `docs/reports/rescore-light.md`.

## 2027-01-01 05:10 CET — Liger and the PEFT cast off are the defaults (P1-S2, author decision)

- Lotse turns Liger (RMSNorm, RoPE, SwiGLU; its losses stay off) on and the PEFT input cast off by default; `LOTSE_LIGER=off` and `LOTSE_PEFT_INPUT_CAST=on` switch them back, and `plan.json` records the effective values under `backend_settings`. A GPU start without an importable Liger is refused with both remedies. Developer decision awaiting the author: without CUDA the Liger default is recorded as null (Triton needs a GPU), and an explicit `on` there is refused; the cast default is null for full and QLoRA training.
- loaf's `loaf/swift` now carries liger-kernel 0.8.7 (pinned wheel, `--no-deps --require-hashes`, GPU targets only); the earlier image is kept as `loaf/swift:pre-liger`.
- Verification: Lotse CPU suite 45 host plus 228 in the image OK (7 GPU-only skipped); a 20-step GPU smoke run logs "Liger RMSNorm, RoPE and SwiGLU on qwen3; PEFT input cast off in 196 adapter layers", peak 8.65 GiB, 0.72 s/step with warm-up. Evidence: `data/p1-s2/`. 2027-01-01 05:10 CET.

## 2027-01-01 02:00 CET — M17 and M7 removed; M21 settle-stop kept as freeze form only (author decision)

- The author decided after R1: remove M17 terminal averaging and M7 monitor completely (pre-v1.0.0 rule), keep M21's freeze form as an unproven option for 8B and larger, drop its budget form (it needed M7). The estimator slot now has no module. The manifest lists 15 modules.
- The tune split of P1-H is removed again, since nothing reads it: `fit` is back to 9/10. (Corrected at 06:20 after the audit:) since P1-S2's speed defaults, new runs can match C1 and R1b bit for bit only with `LOTSE_LIGER=off` and `LOTSE_PEFT_INPUT_CAST=on`; an experiment pins them with `"backend_settings": {"liger": "off", "peft_input_cast": "on"}`, and triage refuses to pool cells whose backend settings differ (P1-H4).
- Historical mentions in method-triage.md (R1 pre-registration), next-steps.md history and the reports stay, like records.
- Verification: Lotse CPU suite 228 OK, 8 skipped, plus 45 host tests, in loaf/swift with 2 GB; manifest loads standalone; c1.md still reproduces with 0 mismatches; grep finds no trace outside reports and records. `scripts/test-python.sh` now sets `--memory 2g`. 2027-01-01 02:00 CET.

## 2027-01-01 01:30 CET — P1-H harness fixes: one analysis command, modules report whether they acted; GPU lean test still red

- `python -m lotse.triage RULES FOLDER…` now gives one report: screening, per-seed confirmation per axis (cloze and wiki KL), scaled families with frontier Δ, G7 pairs and paired comparisons, read from each run's code snapshot; `--confirm` is gone. It reproduces every number of c1.md (gate, categories, C2 pairs, lean check) with 0 mismatches (`data/p1-h/check_c1.py`).
- experiment.py runs only the arms a spec names; a "Dataset filtered" line fails a run, and a module that did not act makes the result invalid. Modules write `acted` and end-of-training metrics to `lotse-record.json`. Issues 7–9 fixed, checked by a CPU training run (`data/p1-h/e2e-cpu*.log`).
- Tune split (developer decision, awaiting the author): hash bucket 1 becomes `tune`, which the monitor reads; `fit` shrinks from 9/10 to 8/10, so new statistics and replay runs no longer match C1 and R1b bit for bit.
- The GPU lean-loss test now takes its tolerance from a plain rerun. It stays red: a plain rerun is bit-identical, while lean's first-step gradient norm differs by 2.6e-4 relative and its weights by up to 32× the rerun's difference (losses agree within 1e-6; on the CPU lean equals plain exactly). Open for a numerics check.
- Verification: the combined tree of P1-E, P1-H, P1-S and SZ passes the full CPU suite, 233 run, 8 skipped, in loaf/swift with 2 GB and `examples/` mounted; `scripts/test-python.sh` now mounts `examples/`, which three developers found missing. 2027-01-01 01:30 CET.

## 2027-01-01 01:15 CET — P1-E resident evaluator: core 3.7 s per checkpoint; cloze gain measures format, not knowledge

`lotse.evaluator` loads the base model once, applies each LoRA checkpoint by forward hooks (`overlay.py`), scales `lora_B` in memory and caches the start model's side of KL (top 32 tokens per position kept exactly). Tiers: core 3.69 s median per checkpoint (target ≤ 5 s), light ~10 s, full ~70 s. Reproduction of 65 C1 records (48 of them scaled points): QA and cloze gains within 4e-7 nats, reference KL within 0.57 %, wiki KL within 0.99 % (target 2e-3 nats, 2 %). Packs (`scripts/fetch_packs.*`, pinned by revision and SHA-256): tinyMMLU, tinyGSM8k, tinyHellaswag, ARC-Easy, code, maths, German, chat and wiki40 probes. Finding on plain 2e-4 seed 1: cloze gain with permuted answers 3.041 against 3.033 with the true answers, exact match 0.100 in both, so the cloze gain is answer format, not entity knowledge; unscaled, 83 % of generations drift into the corpus's datasheet style, tinyMMLU falls 0.51 → 0.34 and ARC-Easy 0.70 → 0.41. Evidence: `data/evaluator-p1e/`. Tests: 232/232 with `examples/` mounted.

## 2027-01-01 01:00 CET — P1-S speed-ups: Liger plus the PEFT cast off make a lean step 19 % faster with the same maths

Two opt-in settings, both off by default: `LOTSE_LIGER=on` (Liger 0.8.7 RMSNorm, RoPE and SwiGLU kernels; Liger's losses stay off, so lean-loss remains the loss) and `LOTSE_PEFT_INPUT_CAST=off`. Median s/step against plain lean over 3 interleaved pairs: cast off 0.963 (misses the 5 % bar alone), Liger 0.874, both 0.809; peak memory 10.23 → 8.76 GiB with Liger. EQ1: cast off is bit-identical; Liger's step-1 loss differs by 2.8e-4 relative (bound 2e-3), loss mean |Δ| 0.0009 nats. Profile of a lean step (561 ms): host gaps 41 %, lean loss 91 ms, LoRA 74 ms, base GEMMs 70 ms. Liger is not in the image yet (a release decision). Evidence: `data/speed-p1s/`. Tests: 174/174 fast suite on HEAD plus the changed files.

## 2027-01-01 00:15 CET — Retest R1 judged: replay passes; M17, M21 and M7 fail

R1a (constant rate, 2 epochs, 3 seeds) ran until 23:51 without a failed run; judged by section 4.2's written rule with the triage code of commit 7860d82 (the working tree's triage is being rebuilt). M17: Δg −0.09 and −0.00 against the envelope, fail; against plain at the same rate it adds +0.009 to +0.021 cloze at equal forgetting (below b). M21-freeze: frozen share 0 in 8 of 9 cells, time 1.04–1.11×, fail ("does not act at 0.6B LoRA"). M21-budget: stops at steps 30–350 of 376, Δg −0.14, −0.54, −0.99, fail; M7 goes with it (the monitor stopped at 0.75 nats while the evaluated KL was 1.04–1.47). M20 replay passed at 21:55. Report: `docs/reports/r1.md`. Removal of M17, M21 and M7 waits for the author.

## 2026-12-31 21:55 CET — Retest R1b: replay passes clearly

R1b (replay with `truncation_strategy right`, C1's cosine schedule, corpus-v2, 3 seeds, frozen code) ran 20:23 to 21:33 without a failed run. Validity: no "Dataset filtered" line in any replay `train.log`; steps 197 (5 %) and 235 (25 %) as planned; R1b's plain reproduced C1's plain bit for bit. Confirmation rule against C1's per-seed envelope: M20-5 Δg +0.75, +0.97, +1.06 and M20-25 +0.97, +1.09, +1.09 at 1e-4, 2e-4, 4e-4, every 95 % interval above 0, so both shares pass at 3 of 3 rates. Reported: against plain at the same rate and seed, cloze changes by −0.07 to +0.01 while the reference KL falls to 4–8 % and the wiki KL to 11–31 % of plain's; MS-SWIFT time 0.94–1.11× (5 %) and 1.27–1.37× (25 %). Caveat: replay trains on the reference fit part, and the reference KL is measured on the reference test part of the same source; the wiki axis, which no module reads, shows the effect too. R1a (M17, M21, M7) runs until about midnight.

## 2026-12-31 20:25 CET — Seven modules removed; retest R1 of the other four started

The author approved removing the seven modules that acted and lost in triage 1 (M1, M6a, M9, M10, M12, M13, M14; triage-1.md sections 5 and 7) and retesting the four that were not tested in their regime (M7, M17, M20, M21). Then, by the pre-v1.0.0 rule ("no backwards compatibility, treat withdrawn modules like they were never there"), the first version's `withdrawn` list and "no longer offered" errors were taken out again: the seven are removed completely, and a configuration that names one gets "no module is called X". Their module files, tests, helpers, CLI parameters and mentions in the collateral-aware proposal are gone; the reports and records keep the history. Found on the way: lean-loss crashed when an admin plugin was in the same run (fixed, with a test). The generate phase and vLLM as text source now have no module. Manifest FORMAT 3. CPU suite in loaf/swift: 166 OK, 6 skipped. Retest R1 (method-triage.md section 4.2, by the system engineer, written before the run): R1b replay at 1e-4 to 4e-4 with `truncation_strategy right`, R1a M17, M21-freeze and M21-budget (with M7) on a constant rate over 2 epochs at 5e-5 to 2e-4, 3 seeds, same pass mark as C1; started 20:23, about 3.7 h. Two defects found while designing it are issues.md items 7 (replay rows dropped by MS-SWIFT's length filter: triage 1's replay was about 0.4 % and 1.3 %, not 5 % and 25 %) and 8 (settle-stop's budget checked only after 55 % of the run). Open: `lotse.triage` now scores the old removed arms differently because it reads the current manifest.

## 2026-12-31 20:05 CET — Confirmation round C2: M3+M11 and M11+M5 kept, M3+M5 not

C2 (the C1 survivor pairs at their best C1 rate, 3 seeds, frozen code `data/runs/c1-code-source`) ran 18:56 to 19:48 without a failed run. G7, paired by seed against the better single module from C1: M3+M11 at 1e-4 Δg +1.03 against M3's +0.82 (difference +0.21, CI +0.03 to +0.39; KL ratio 0.6 of M3's; 1.19× the time): kept. M11+M5 at 1e-4 +0.64 against M5's +0.52 (+0.12, CI +0.04 to +0.21; KL ratio 0.77 of M5's): kept. M3+M5 at 2e-4 +0.72 against M3's +0.89 (−0.16, CI −0.24 to −0.09): M3 alone. Computed by script, since `triage --confirm` does not judge pairs. `plain-c2` reproduced C1's plain bit for bit; the harness's own `plain` arm in c2 has no modules, so it is plain without lean, and it ran 6 extra runs. Report: `docs/reports/c1.md`, section C2. Withdrawals still wait for the author.

## 2026-12-31 19:00 CET — Confirmation round C1: M3, M11 and M5 pass; lean stays

C1 (corpus-v2, 3 seeds, rates 1e-4, 2e-4, 4e-4, frozen code `data/runs/c1-code-source`) ran 16:05 to 18:55 without a failed run. Paired Δg against the per-seed envelope, 95 % CI: M3 +0.82, +0.89, +0.80; M5 +0.52, +0.56, +0.58; M11 +0.48, +0.34, +0.19; every CI above 0, so all three pass at 3 of 3 rates. Reported, not judged: wiki KL ratio M3 0.56, M11 0.87, M5 1.18; ΔQA M3 −1.22, M11 −1.03, M5 +0.55; time 1.04×, 1.26×, 1.56×. Lean check: paired cloze −0.005 (CI −0.032 to +0.021, within ±0.05), 0.71× the step time, 10.2 against 7.3 GiB: lean stays part of plain. Report: `docs/reports/c1.md`. C2 (survivor pairs at their best C1 rate, `data/experiments/c2.sh`) started 18:56. Withdrawals wait for the author.

## 2026-12-31 18:10 CET — Lean-loss GPU test fails before A1 too

`LeanLossRunTests.test_pretraining_trains_like_the_plain_loss` with `RUN_SWIFT_TESTS=1` on the RTX 4070 Ti SUPER, in loaf/swift, run twice each against the code before A1 (the triage-1-lean copy) and the working tree: all four runs fail on `layers.0.mlp.down_proj.lora_A.weight` beyond rtol 1e-3 (53–60 s each). The failure is not caused by the plugin API; the test's tolerance does not hold for the GPU (bf16 kernels, other reduction order), while it passes on the CPU. The measured equivalence stands: identical step-1 loss in T1e (3.04810238) and paired cloze −0.012 to 0.000. Open: give the test a GPU tolerance derived from a plain-vs-plain rerun, or compare losses instead of weights.

## 2026-12-31 17:20 CET — L1: backend details in the manifest

Manifest format 2 (`manifest.FORMAT`) adds `phases` and a `backends` table (swift ready; trl, lotse, vllm planned with `available: false`), and per module `needs`, `backends`, `lacks` and `sets`, for the per-step backend choice in Luntu (design: loaf-lotse `docs/proposals/lotse-in-luntu.md`, "Choosing the training backend per step"). The monitor (M7) now declares `model_forward`; `token_weights` counts as the loss hook in `modules/__init__.py`. CPU suite in loaf/swift: 227 OK, 18 skipped. `manifest.py` loads on its own under another module name (checked by the lead too). Vendored into loaf-lotse (45 files, SHA-256 1a885453…); loaf's `tests.test_luntu_lotse` and `tests.test_lotse`: 42 OK. Open: L2 (`available` from installed versions), `docs/cli-help.md` for the new fields.

## 2026-12-31 17:10 CET — Plugin API and the MS-SWIFT shim (milestone A1, acceptance partly open)

- `api.py`: `Context` (the trainer attributes the modules use, and nothing else), the metric buffer with one sink per
  shim, and the `Dispatcher` (hooks, stop requests, optimizer wrapping, one loss module: `loss` on autograd
  backends, else `token_weights`). `shims/swift.py` (118 lines) replaces `swift_bridge.py`; `backends.py` refuses a
  module, method or argument the backend lacks before anything starts; `--backend` on `check` and `train`.
- The manifest generates each module's `needs` and `backends` from the shims' declared capabilities, kept as plain
  data in `manifest.BACKENDS`. `manifest.py` imports nothing again (tested by loading it under another package
  name), after the vendored copy in Luntu had failed with "No module named 'lotse'".
- No module file changed. CPU suite: 222 tests pass in `loaf/swift`.
- Open: the GPU run of `LeanLossRunTests.test_pretraining_trains_like_the_plain_loss` differs in lora_A beyond
  rtol 1e-3, while it passes on the CPU with the old and the new code. The baseline on the GPU is queued behind C1.
  `SelfProbeSwiftRun` fails on the old code too: a stale test (the probe bank moved into the cache).
- Gaps: `modules/__init__.py` and `tests/test_modules.py` do not know the `token_weights` hook form yet.

## 2026-12-31 16:15 CET — Engine milestone M1: gate G1 passed

- Removed the lab code of the closed subspace study (last commit with it: `9ff052b`), its CLI, `src/shared`,
  `scripts/extra_comparisons.py` and `scripts/fetch_data.sh`. The wikitext-103 download and the build of
  `data/text/wiki-test.jsonl` moved to `scripts/fetch_reference.sh`, and the rebuilt file is byte-identical.
- New crate `lotse-engine` on cudarc 0.19.10 and cuBLASLt. The seven LoRA linears of one Qwen3-0.6B layer, bf16
  with float32 accumulation:
  - forward: base and A matrices stacked into one GEMM per group, then the B matrices with beta 1;
  - backward: no gradient for the frozen base;
  - 2.365 ms forward + backward at 2 276 tokens, against PEFT's 5.89 ms (dropout 0.05), so 2.49× faster
    (`data/bench/m1/engine-layer.json`, `peft-layer.json`);
  - check against the CPU float32 reference: 2.9e-3 relative in bf16, 4.4e-7 in float32;
  - `cargo test --release` passes 15 of 15.
- Profile of a plain MS-SWIFT step (648 ms, `data/bench/m1/swift-profile.json`):
  - 80 % outside base GEMMs and attention;
  - host gaps 39 %;
  - LoRA path 16 %, as much as the base GEMMs.

  Gate G1 needs at least 2× on the layer and at least 40 % of the step outside base GEMMs and attention: both hold.
- The engine has no dropout yet (milestone M3).
- Assumption A holds for the Python path: inside the unchanged `loaf/swift` image, with only a read-only mount, the
  engine library loaded after torch passes `check layer` (bf16 2.888e-3, float32 4.434e-7). The standalone binary
  fails there (exit 101) without `LD_LIBRARY_PATH=…/site-packages/nvidia/cu13/lib`, and passes with it; the launcher
  sets that path (`data/engine-m1/run-m1.log`).
- Process slip: from 15:49 to 15:51, developer R's GPU checks overlapped the start of the lean rerun T1e without the
  GPU lock. The first T1e run (`triage-1-lean/plain/lr0.0001/seed1`, 61 s) may be slightly slowed; the lean
  verdict rests on all four pairs.

## 2026-12-31 16:10 CET — Confirmation round C1 started

- The system engineer confirmed triage 1's verdicts and the lead's correction of F
  ([triage-1 report](../reports/triage-1.md)). Lean-loss passes by its own acceptance, so plain in C1 is plain
  with lean-loss and checkpointing off. C1 tests the survivors at the rates where plain is strongest
  (method-triage section 4.1).
- Specs `c1a.json`, `c1b.json` and `c1c.json` were written before the run; `c1.sh` runs them under the shared GPU
  lock. They run on the frozen copy `data/runs/c1-code-source` (the tested code of triage-1-lean), so the
  plugin-API refactor in the working tree cannot reach them.
- Team lead decision: C1 runs before T3 and T4, which need harness changes not yet built (scaling full weights,
  scoring with a chat template).
- `lotse.triage --confirm`: the confirmation rule, with a per-seed envelope and a paired 95 % t interval per rate.

## 2026-12-31 16:05 CET — Triage 1 measured

- T0, L0, T1a to T1c ran one GPU job at a time from 13:40 to 15:49 (`data/experiments/triage-1.log`); table in
  [triage-1-table](../reports/triage-1-table.md), analysis in `data/runs/triage-1/triage.json`.
- Pass the gates: M3 input-projection (Δg +0.44 nats, KL ratio 0.31, on wikitext 0.69, time 1.00×), M11
  curvature-init (+0.43, 0.28 / 0.69, 1.18×), M5 Fisher pull-back (+0.33, 0.42 / 0.92, 1.41×). Every other arm
  is out by G1 to G3; none was withdrawn yet.
- Plain checkpoints scaled toward the start model dominate unscaled plain. Plain at 4e-4 scaled by 0.75 has KL 1.06
  instead of 2.32 at 94 % of the cloze gain. Judged as an arm, unscaled plain has Δg −0.48.
- Lean-loss failed in L0 and T1b: the bf16 head received float32 hidden states with checkpointing off. Fixed in
  `lean.py` with a test, and rerun in `data/runs/triage-1-lean` with its own plain on the same code. Results:
  - step-1 loss identical;
  - paired cloze difference −0.012 to 0.000 nats, KL ratio 0.96 to 1.02;
  - peak memory 10.15 GiB against 7.19 GiB;
  - 0.725× plain's s/step.

  Plain without checkpointing ran out of memory at step 1 (14.7 GiB).
- Lead correction to the analysis: F = min(F, F_w) now also applies to modules that read the reference text
  through the statistics (M1, M3, M5, M6a, M11), as the plan's rationale states. The rules file is unchanged. M3
  and M11 move from F 3 to 2, M5 from 3 to 0; the ranking is unchanged.
- Open for the system engineer: lean-loss's verdict (it fails G3 as a null-effect module, as plain itself would, but
  passes its own acceptance), and whether C1 judges the survivors scaled as well.

## 2026-12-31 13:40 CET — Method triage: analysis tools, rules written, triage 1 started

- Screen 3 stayed paused after 19 finished runs (plan [method-triage](../proposals/method-triage.md), section 2).
- Built the plan's items 1, 2, 4, 5, 6 and 7:
  - `lotse.triage`: the plain envelope (upper concave hull of plain and scaled plain, means per rate, in log KL
    and cloze gain), Δg, KL ratio, the categories L, F, F_w, Q, T, R, E, C, Mem, the gates G1 to G6, parking, the
    rank S and the cap. On screen 3 it gives M1 Δg = −0.912 at 1e-4, as the plan computed by hand.
  - `lotse experiment SPEC --scale ARM --factors F…`: evaluation only, LoRA B times F. Factor 1 reproduces screen
    3's plain 5e-5 seed 1 exactly (KL, cloze and question gain differ by 0).
  - `train/lotse-timing.json` (Lotse before, MS-SWIFT start-up, loop, steps, s/step, Lotse after, peak memory),
    copied into `result.json` as `time_*`.
  - `evaluate.kl_extra`: KL on wikitext-103 test (`data/text/wiki-test.jsonl`, 60 articles), as `kl_wiki`.
  - An arm may be `{"modules", "swift", "model"}`; `check` refuses seed, learning rate and output folder.
  - M1 `choose: random` and M6a `score: random`, the evidence's controls; nothing measured.
- The throw-out rules are in `data/experiments/triage-rules.json`, written before T0 and not to be changed. The
  specs `triage-l0.json`, `triage-1-plain.json` and `triage-1.json` were written before the run, and
  `triage-1.sh` runs T0, L0 and T1 one GPU job at a time.
- Team lead decision: every module's `internals` count is set to 0 (an assumption), and the system engineer
  checks it before any withdrawal.
- Tests: 177 pass in the `loaf/swift` image. This needs the examples folder and the tokenizer mounted, which
  `scripts/test-python.sh` does not mount without `--swift`.

## 2026-12-31 02:45 CET — Quick run after the speed-up, screen 3 started

- Quick run with the new code (every module once, 900 rows, lr 2e-4): scoring takes 13 s instead of about 80 s per
  run; training of the unchanged modules reproduces the old run step by step (same losses, same KL ratios to three
  digits). Pull-back 150 → 95 s, component-lr 92 → 56 s. M11 no longer breaks the model (KL 0.30 × plain).
- Plain training loses 0.12 nats on the held-out questions but gains 2.43 on the cloze rows: the question measure
  does not show what was learned, so screen 3 judges the cloze gain (decided before the run).
- Step-search (M13) moved from 0.71 to 1.40 × plain KL with a change that only alters rounding: its curvature
  estimate from three bf16 losses is dominated by rounding noise, so single runs scatter. Screen 3's seeds show it.
- Fisher selection (M6a): the passes before training were sized for 64 MiB, about one row per pass. They are now
  sized by a quarter of the free GPU memory (`pre.element_budget`); scoring 900 rows takes 47 s, 439 of 450 rows
  chosen as before (bf16 batching). The launcher frees its cached GPU memory before training.
- The self-probe bank is cached beside the statistics (model, reference text, settings, seed).
- The verdict now also covers a plain arm whose gain is not positive: the arm's gain must then be at least plain's.
- Example admin plugin `examples/plugins/freeze_early_layers.py` with tests; Luntu's mock manifest is generated
  from the real one.
- Screen 3 (`data/experiments/screen-3.json`, written before the run) replaces screens 1 and 2: 12 arms × 3 rates ×
  3 seeds.

## 2026-12-31 01:10 CET — The math on the GPU, admin plugins, and a measurement that no module saw

- At the author's request, screen 1 was stopped after 12 runs (kept in `data/runs/screen-1-v1`) to make the runs
  faster first; a quick experiment (every module once, 900 rows, one seed) measures each change.
- The actual math of every module runs on the GPU without a host transfer per step: `Run.metric` keeps tensors on
  their device until the trainer logs (the callback now joins every run with a runtime module); the monitor, the
  predicted KL, component-lr, step-search, self-probe, masked-input and the tf·idf loss read nothing back per step
  (step-search once, for its step rule); the pull-back solves on the GPU when it fits into half of the free memory,
  with one transfer per bisection step; terminal averaging sums on the GPU for adapters; input projection treats
  the adapters of one shape in one batched product. Preparation stays where it is fast (the idf table and the
  fisher-selection and placement gradients are batched).
- The evaluator scores rows and reference chunks in padded batches instead of one by one; it took about half of
  every run. An experiment may add further gain measures scored with the same models (`measures`, e.g. the cloze
  rows), and its thresholds may name the measure that the verdict judges.
- The reference text is split by a stable hash of each row: about one row in ten is the test part, on which the
  evaluation and the monitor measure forgetting; the statistics and self-probe read only the fit part. Before, the
  rows that measured forgetting could overlap the rows that the statistics were measured on (pointed out by the
  researcher). The statistics cache key changed with it.
- Admin plugins: `LOTSE_PLUGINS` names folders of plugin files with a literal `MANIFEST`; listing reads them without
  running them, a broken plugin is left out with its reason (`lotse plugins`, `plugin_problems`), and a run's plan
  names every plugin it used with the SHA-256 of its file.
- The manifest gained `pros` and `cons` for every module (drafted by the researcher from the papers and the pilot),
  `cost`, `reads_reference`, `source`, the labels of every `lotse_*` metric and the tested MS-SWIFT version.
- M11 curvature-init broke the model in the quick run (first loss 20.2 against 3.05, KL 10.8): with the per-token
  reference statistics the α = 1 whitening enlarged the paper's start step about 440 times. System engineer decision:
  A starts along the whitened gradient's top input directions and B at 0, so training starts at the base model; the
  paper's start size γ is no setting any more.
- The tf·idf loss raised the idf to the strength twice; it now raises tf · idf once, as documented. The default
  strength 1 was not affected.

## 2026-12-31 00:30 CET — Ballast is now Lotse; the subspace study is done

- Renamed the project to Lotse at the author's choice (German for a harbour pilot): the Python package and command
  `lotse`, the Rust crate and command `lotse-lab`, the environment variables `LOTSE_*`, the folder `/prj/lotse` and the
  GitHub repository `lfech/lotse`. Older entries of this record keep the names of their time.
- The subspace study is closed: its results were merged into the unchanged original proposal, which moved to
  [proposals/done](../proposals/done/controllable-subspaces.md). The method document stays, because the lab code it
  describes stays. At the author's decision, the study keeps its name (`lotse-lab subspaces`,
  `src/controllable_subspaces`).
- The experiments that were already running keep their frozen code copies under the old name; their results are
  unaffected.

## 2026-12-31 00:10 CET — Six more modules, a second gain measure and screen 2

- Two developer agents implemented M12 component-lr (AnLR-LoRA, 2609.05885), M13 step-search (ZFO, 2610.02190), M14
  self-probe (CPLUS, 2609.32771), M6a fisher-selection (2610.02593), M11 curvature-init (ULoRA, 2607.26247) and M9
  masked-input (2606.06888); each module's docstring and manifest summary name its deviations from the paper. Reviewed
  by the team lead: the closed forms, signs and scales match the papers.
- System engineer decisions: M14's anchors are chunks of the reference text instead of the paper's question–answer
  tasks; M9 masks with the tokenizer's padding token (`<|endoftext|>` for Qwen3), as the model has no mask token; in
  screen 2, M12 warms up for 20 steps (the default 500 exceeds a run), M11 is screened at α = 1 only, and M6a keeps half
  the rows at an equal number of steps.
- The plain runs of screen 1 lose on the held-out questions at every learning rate seen so far, so that measure mostly
  shows damage to the question format. Added a second, format-free gain measure: `cloze.jsonl`, each fact as the
  completion of an unfinished sentence in a phrasing no training row uses, and `ballast experiment --rescore`, which
  scores finished checkpoints again without training. For screen 1 it is a measure added after the start of the run;
  for screen 2 it is written into the specification before the run. The experiment's own verdict stays as specified.
- Findings for the bridge (closure over the batch, the forward inputs for loss modules) are in
  [issues](../issues/issues.md).

## 2026-12-30 23:30 CET — Ballast: the MS-SWIFT backend and its first modules

- Renamed the checkout to Ballast, the custom training backend of Luntu and `loaf`; the Rust crate and command are now
  `ballast-lab`. The GitHub repository and the local folder keep the name `llm-research` until the author decides.
- Rewrote the [training proposal](../proposals/collateral-aware-training.md): the training loop as twelve slots, 34
  candidate methods, the single-module experiments, the Luntu panel next to the training type, and the loaf
  integration without rebuilding images.
- Added the Python package `python-package/src/ballast`, which runs inside the unchanged `loaf/swift` image (MS-SWIFT
  4.6.2): the launcher `python -m ballast train` registers its optimizer, callback and loss in MS-SWIFT's own maps in
  the running process (no `external_plugins` file, no patching; every rank under torchrun), the manifest of slots and
  modules for Luntu, and the resolution of a configuration against the training type.
- One file per module in `ballast/modules`; a run imports only the modules it uses, and their hooks run in the order of
  the training loop. Implemented: M0 reference statistics (K-FAC factors as top directions plus a diagonal), M7
  monitor, M1 cost placement, M2 head epsilon, M3 input projection, M4 graft, M5 Fisher pull-back, M10 tf·idf loss and
  M17 terminal averaging.
- Added the experiment harness `ballast experiment`: every arm against the plain run on the same seeds and learning
  rates, statistics measured once, one evaluator (gain on held-out answers, KL to the start model on reference text),
  paired ratios with a 95 % interval, the time ratio, a verdict by the thresholds written in the specification before
  the run, and a frozen copy of the code per experiment. Added the synthetic corpus of fictional components.
- System engineer decisions (from the researcher's reading of the papers): M5 uses the paper's diagonal Fisher for full
  training and a Kronecker product form that keeps the adapter's rank for LoRA (a heuristic); M3 projects the update of
  each step for full training (an extrapolation of the LoRA method); M10 takes the idf from the whole training data
  instead of the paper's rolling buffer; M2 uses ε = 1e-4 on the output projection only; M17 uses K = 8, 1 % spacing
  and α = 0.55.
- The first screen hung the machine: two trainings side by side and the agents' CPU tests exceeded the 7.7 GiB of WSL
  (memory pressure, soft lockups of dockerd). Experiments now run one training at a time in a container with a memory
  cap; WSL has 11 GiB. A training alone ran at 1.48 steps per second, two side by side under memory pressure at 0.22
  to 0.28 each.

## 2026-12-30 17:50 CET — Results and architecture document

- Wrote the results of the main study, and the approach at three levels of understanding for human readers.
- Added `scripts/extra_comparisons.py` for comparisons that the report does not contain.

## 2026-12-30 16:25 CET — Controllable subspaces: first implementation

- Implemented the proposal for SmolLM2-135M: model, word closeness, criterion, controller, Route B, baselines, CLI, example.
- Beyond the proposal, after reading prior work: EK-FAC prior for the damping, cross-fitted cost for ranking regions.
- Changed after trials on the development topics: output weights `W` in the step rules, wider grids for AdamW and LoRA.
  The baselines train in the region that the method found. A sketch of 1024 instead of 512 rows gained about 3 % and was dropped.
- Agent decision: skipped the 2 to 4 layer model of the proposal; random matrices check the closed forms instead.
