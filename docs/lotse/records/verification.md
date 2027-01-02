# Verification record

[Project overview](../README.md) · [Verification guide](../specification/testing.md)

Entry format, newest first:

```md
## YYYY-MM-DD HH:MM CET — Title

- Scope: requirement ids and parts checked. Environment: hardware, toolchain, data.
- Expected: the behavior that should be seen.
- Observed: the results, with pass, fail and skip counts.
- Skips and findings.
```

## 2027-01-01 07:05 CET — Full suite with the GPU runs on the fixed tree (v0.2.0 candidate)

- Scope: the tree after the audit fixes P1-S3 and P1-H4. Environment: `loaf/swift:latest` with liger-kernel 0.8.7, RTX 4070 Ti SUPER, `scripts/test-python.sh --swift` under the GPU lock; CPU containers 2 GiB without swap, GPU containers 6 GiB without swap.
- Expected: every test passes, including the end-to-end MS-SWIFT runs on the GPU.
- Observed: host 46 OK (1 skipped); image 236 OK, 0 skipped (267 s).
- Skips and findings: a first run with 2 GiB without swap for the GPU containers was killed (exit 137); the script now gives the end-to-end runs 6 GiB, as AGENTS.md allows for GPU containers. The audit re-check (Opus 5.5, high effort) closed M1, M2, M3, L2 to L5 and L1 (the packs' licences are now in THIRD_PARTY_NOTICES.txt); two low follow-ups are in issues.md.

## 2027-01-01 05:55 CET — Full suite with the GPU runs before v0.2.0

- Scope: the uncommitted work since 7860d82 (P1-E evaluator, P1-H harness fixes, removal of M17, M7 and M21's budget form, P1-S2 defaults with Liger, P1-H3 GPU lean test, manifest `scale`). Environment: `loaf/swift:latest` with liger-kernel 0.8.7 (MS-SWIFT 4.6.2), RTX 4070 Ti SUPER, containers limited to 2 GiB, `scripts/test-python.sh --swift` under the GPU lock.
- Expected: every test passes, including the end-to-end MS-SWIFT runs on the GPU and the lean-loss equivalence test without autocast.
- Observed: host 45 tests OK (1 skipped); image 228 tests OK, 0 skipped (297 s).
- Also `cargo test --release`: 15 tests pass (the Rust code is unchanged since 7860d82).
- Skips and findings: none in the suites. The independent audit of the same state (Opus 5.5, high effort) found no critical bug and three medium items before the tag: the new defaults reach beyond what EQ1 measured (M1), triage does not compare `backend_settings` (M2), and an unsupported model type fails after the model loads instead of at launch (M3); fixes are in progress (P1-S3, P1-H4). The test script now also sets `--memory-swap 2g`.

## 2026-12-31 00:30 CET — Rename to Lotse

- Scope: the whole repository after the rename from Ballast. Environment: `loaf/swift:latest` (MS-SWIFT 4.6.2) on the
  CPU, limited to 4 GiB; the host with Python 3.13 and the Rust toolchain.
- Expected: every test passes unchanged except for the names.
- Observed: 107 tests pass in the image with the end-to-end MS-SWIFT runs switched on (701 s); the host suite passes;
  `cargo test --release` passes 18 tests.
- Skips and findings: none.

## 2026-12-31 00:10 CET — Tests of the six later modules

- Scope: the fast suite in `loaf/swift:latest` with every module file, and one end-to-end MS-SWIFT run per new module
  on the tiny Qwen3 on the CPU (containers limited to 2 GiB, one at a time).
- Expected: every test passes; each new module's math test checks its paper's formula.
- Observed: 107 tests pass in the image (10 skipped: the opt-in end-to-end runs), 31 on the host. The developers' runs:
  component-lr 7 tests 44 s, step-search 10 tests 42 s, self-probe 5 tests 69 s, masked-input 81 s, curvature-init
  100 s, fisher-selection 94 s, all passing.
- Skips and findings: the end-to-end runs of the six modules were run by the developer agents, not again by the team
  lead. Step-search refuses bfloat16 trained weights, so it is untested in full training with bfloat16. Masked-input's
  second forward pass is untested with more than one process. No module is judged yet: screen 2 runs after screen 1.

## 2026-12-30 23:45 CET — Ballast: tests and pilot experiment

- Scope: Ballast's Python tests on the host (Python 3.13, no torch) and in `loaf/swift:latest` (MS-SWIFT 4.6.2, torch
  2.14.0+cu130, transformers 5.26.0, peft 0.22.0), with the end-to-end runs through MS-SWIFT on a tiny Qwen3 with the
  real tokenizer on the CPU (`RUN_SWIFT_TESTS=1`); the pilot experiment on Qwen3-0.6B-Base, RTX 4070 Ti SUPER (16 GB).
- Expected: every test passes; the null arms (monitor only, tf·idf loss at strength 0) train exactly like the plain run.
- Observed: 26 tests on the host and 53 in the image pass, 0 fail, 0 skipped, 388 s; the four end-to-end runs cover
  every module with code, among them the null test on the tiny model. Pilot (continued pre-training, LoRA r 16,
  learning rate 3e-4, 150 steps, one seed): both null arms equal the plain run in every printed digit (gain 0.3832
  nats, KL 1.17095). The plain run overtrained: the cross-entropy on 8192 reference tokens rose from 1.369 to 2.570
  nats per token, and the KL there (1.186) does not come from the end-of-text token. One seed only, so no module is
  judged: M5 pull-back KL 0.0037 at gain 1.05, M3 KL 0.20 at gain 0.24, M10 KL 0.84 at gain −0.92, M1 KL 1.57 at gain
  −2.77, M17 no change.
- Skips and findings: the end-to-end runs ran on the CPU, not the GPU. The Rust crate was not rebuilt for this entry;
  its 18 unit tests passed after the rename. The pilot led to the design of screen 1 (a larger corpus, three learning
  rates and three seeds, thresholds in the specification); its first start was lost when WSL ran out of memory. The six
  modules that the developer agents began (M6a, M9, M11, M12, M13, M14) are not reviewed and not part of this state.

## 2026-12-30 17:50 CET — Main study and model checks

- Scope: Stages 0 to 5, 10 topics x 5 seeds, and `llm-research test --badges`. Environment: RTX 4070 Ti SUPER (16 GB),
  CUDA 13.0, Rust 1.101.
- Expected: no failed or missing run; all regression tests pass; stages judged by the thresholds written before the study.
- Observed: 50 of 50 runs, no errors, 100 s per run. 18 unit tests and 6 model checks pass, 0 fail, 0 skipped. Thresholds:
  Stages 0, 1, 2 and 4 met, 3 and 5 not met. See the [results](../proposals/done/controllable-subspaces.md#results).
- Skips and findings: the model check that failed before the study had a wrong expected value; it now compares with the
  reference implementation. Stage 4 meets its threshold by 1.6 % only, and the unrotated weights are better. The CPU build
  has unit tests only. The results had no independent audit.

## 2026-12-30 16:35 CET — Audit and checks before the main study

- Scope: method, statistics and experiment code. Environment: RTX 4070 Ti class GPU (16 GB), CUDA 13.0, Rust 1.101.
- Expected: formulas correct, no leakage, fair baselines. Next-token probabilities as in Hugging Face transformers.
- Observed: an independent agent audit found 2 blockers and 5 smaller defects; all were fixed before the first result run.
  Blockers: the controller compared the measured KL with a prediction that included the damping, and the training baselines
  optimized another objective. 18 unit tests pass. Four reference probabilities match to the printed digits.
- Skips and findings: the CPU build has unit tests only, no full experiment. The audit was done by an AI model.
