# Requirements

[Development](development.md) · [Verification](testing.md) · [Method](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/docs/controllable-subspaces.md)

Each requirement is one testable statement; "shall" is implied. IDs are stable: add new ones, never renumber.
`[x]` marks a requirement the current code meets, `[ ]` one still to be done or not yet verified.
Changes need the author's approval.

## 1. System description and goals

`lotse` (`ballast` until 2026-12-31, `llm-research` until 2026-12-30) holds small language model experiments in Rust that one person can rerun on one machine.

- [ ] **SYS-1** Reproducible: the same checkout, data and seed give the same result on the same hardware.
- [x] **SYS-2** Pinned inputs: model and data sets are fixed by revision and checked by hash.
- [x] **SYS-3** Local: after the downloads, the experiments run without network access.
- [x] **SYS-4** No root: downloads, build output, CUDA tools and results stay under `data/`.

## 2. Code and layout

- [x] **GEN-1** `src/shared` holds what several topics can use, `src/<research topic>` the rest; `src/cli` and `src/examples` are separate.
- [x] **GEN-2** `Cargo.toml` and `Cargo.lock` are in the root.
- [x] **GEN-3** The default build runs on the CPU; the `cuda` feature adds NVIDIA GPUs.
- [ ] **GEN-4** Code is well spaced and commented in the spirit of the Linux kernel, without deep indentation.
- [x] **GEN-5** No backward compatibility before v1.0.0.

## 3. Experiments

- [x] **EXP-1** Success thresholds are written down before a run.
- [x] **EXP-2** Contexts for solving, tuning and testing share no article.
- [ ] **EXP-3** Negative results are reported.
- [x] **EXP-4** A stopped run resumes: finished topic and seed pairs are skipped and leave no partial result file.

## 4. Controllable parameter subspaces

- [ ] **CSS-1** Find parameter regions and directions that change a topic's probability with little collateral change.
- [x] **CSS-2** The model is SmolLM2-135M: small, but large enough for the choice of a region to mean something.
- [x] **CSS-3** Compare against baselines at an equal target change and an equal tuning budget.
- [x] **CSS-4** Topics for choosing default settings never enter a result.
