# LLM research platform and Luntu: summary of what was implemented

[Project overview](../../../../README.md) · [Research guide](../../../luntu/research.md) · [Requirements](../../../specification/requirements.md#9-research) ·
[Author test](author-test.md) · [Open items: advanced training](../../advanced-training.md) ·
[Development record](../../../records/development.md) · [Verification record](../../../records/verification.md)

Status: implemented in v0.14.0 and verified on CPU and on the RTX 4070 Ti SUPER host. The author test on the GPU host
([author-test.md](author-test.md)) is the author's own and keeps its result table. This page replaces the research
hub, platform proposal, Luntu evaluation and design, implementation to-do, development state and the knowledge-base
evaluation with its pilot to-do. The parts that were not built moved to [advanced training](../../advanced-training.md).
The guide for users is [research.md](../../../luntu/research.md); this page records the decisions and where they live.

## Decisions taken

1. **Two model stores, two engines.** Ollama serves GGUF chat models to Open WebUI and is the only chat engine.
   MS-SWIFT trains safetensors research models (`[models.research.NAME]`, volume `models-research`); a result is exported
   to GGUF and registered in Ollama. vLLM chat serving, its routers and `[vllm]` settings were removed.
2. **MS-SWIFT owns the learning algorithms.** Loaf adds orchestration, offline operation, provenance and release.
   Upstream is used through configuration and thin glue, never forked (SYS-7, RES-2). MS-SWIFT is pinned at 4.6.2 in
   the `loaf/swift` image; EvalScope scores during training and in `loaf research measure`.
3. **Luntu is the research front end.** It replaced MS-SWIFT's own web UI and the CLI `train`, `evaluate` and
   `compare`. Researchers never construct shell commands; the CLI keeps `research list`, `export`, `measure`, `keep`,
   `ui-account`, `jobs`, `wait`, `cancel` and `api`.
4. **Luntu always runs, training is optional.** `[luntu] enabled = true` builds the worker image (RUI-1, RES-1).
   The default deployment stays light.
5. **Frontend:** SvelteKit with the static adapter, using only Luntu's JSON API (RUI-13). `[research.ui]` keeps its name.
6. **Downloads:** `loaf model` stays the pinned downloader for both stores. With `[research.ui] online` a typed job
   downloads a Hugging Face model or dataset through a disposable worker on a route-out network, pinned to a commit
   with a SHA-256 manifest. Luntu itself never gets a route out (RUI-5).
7. **Export registers like `model import`.** Chat serving stops only for the import (decision I12). A checkpoint is
   merged, converted, quantized and registered through Ollama's HTTP API; the manifest holds the GGUF SHA-256 and the
   producing run (EXP-1 to EXP-5). An export without a re-evaluation through Ollama is not releasable.
8. **Data preparation is optional and inside loaf**, for the pre-training corpus only: the image `loaf/dataprep`
   (Docling, LibreOffice, Data-Juicer cleaning, gitleaks secret scan, routing per file) behind `[luntu] prepare = true`
   (RUI-15, RUI-16). SFT data comes from a teacher model through a typed `generate` job (RUI-22).

## Components and where they live

| Component | Role | Location |
| --- | --- | --- |
| `research-ui-gate` | Sign-in on loopback (default port 3002); signs the account headers, session cookie `HttpOnly`/`SameSite=Strict` | `data/docker/luntu/gate.py`, `luntu_api.py`, `luntu/signing.py` (RUI-2, RUI-4) |
| `luntu` (web app) | JSON API, static frontend; no Docker socket, no route out | `data/docker/luntu/luntu/app.py`, `web/` (RUI-5, RUI-13) |
| `luntu-runner` | The only research service with a Docker socket (through a proxy); queues typed jobs, one training per GPU lease | `luntu/runner.py`, `jobs.py`, `autobatch.py` (RUI-8, RUI-10, RES-3) |
| Command guard | Reaches Docker for configuration and secrets tasks | `guard.py` (CTL-2) |
| `loaf/swift` worker | `swift pt`, `sft`, `rlhf`, export, promotion, EvalScope, `swift infer` for generation; offline, `--network none` | `data/docker/swift/` (RES-2, RES-4) |
| `loaf/dataprep` worker | Prepare a source folder into a PT dataset | `data/docker/dataprep/` (RUI-15, RUI-16) |
| Recipes | PT and SFT as LoRA, QLoRA (bitsandbytes) and full; preference tuning DPO (LoRA, QLoRA, full), ORPO, SimPO, CPO, KTO | `luntu/recipes.py`, `workers/` (RUI-12, RUI-14) |
| Storage | `models-research`, `research-datasets`, `models-training`, `luntu` volumes and a read-only host `sources_dir` | [Storage](../../../luntu/research.md#storage); archive types `models-research`, `research-datasets`, `models-training`, `luntu` |
| CLI | `loaf research ...` | `cli.py`; options in [cli-help.md](../../../loaf/cli-help.md#research) |

## What a researcher can do

- Create accounts with permissions (RUI-3, CTL-10); the workspace is private per account (RUI-8).
- Projects with four stages, Data, Train, Evaluate and Release, repeatable and reorderable steps (RUI-18, RUI-20).
- Datasets by upload, import from `sources_dir`, preparation, download or teacher generation; validation, preview, split
  and a frozen SHA-256 copy per dataset (RUI-14, RUI-15, RUI-22).
- Training steps from recipes with at most five visible settings; every argument of `pt`, `sft` and `rlhf` reachable
  in the Advanced drawer, with named presets (RUI-12). Automatic batch, accumulation and process count from the free
  GPU memory, with retry after out-of-memory (RUI-11). A step can start from the previous step's checkpoint, so SFT then
  DPO runs unattended.
- Evaluation on a validation split during training and again on a checkpoint or model (RUI-7, RUI-21).
- Release: export of a checkpoint as a typed job, measurement through Ollama, version keeping, release to one Open WebUI
  user and withdrawal (RUI-17, RUI-19, EXP-6 to EXP-9).

## Requirement ids

RES-1 to RES-4, RUI-1 to RUI-24, EXP-1 to EXP-9, CTL-2, CTL-10, CTL-11, MOD-5, SYS-7, CFG-1, CFG-7, SRV-1, BAK-4 and
RST-5 carry this work. Several boxes in [requirements.md](../../../specification/requirements.md) are still unchecked
although the code exists; marking them is the author's decision, as are `cap_add` for `luntu` and the runner and RUI-11.

## Evidence

CPU-verified and audited on 2026-12-18 and 2026-12-19; the fast suite, the Luntu GPU case, the browser workflow, the
research worker and the live export ran as recorded in the [verification record](../../../records/verification.md).
Training, out-of-memory retry and batch estimate were checked on an RTX 4070 Ti SUPER (16 GB). The experiment host
(4 CPUs, 7 GB, no GPU) ran the CPU cases in a separate `rx` namespace.

## Not part of this summary

Open items (retrieval baseline, evaluation set, SFT data stages, GRPO and further methods, merging, scale-up, roles,
shared resources and repeated learning) are in [advanced training](../../advanced-training.md). The author test results
are in [author-test.md](author-test.md).
