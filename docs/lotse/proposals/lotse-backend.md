# Lotse's own training backends: the Rust engine, TRL, and what goes

Status: plan by the senior system engineer, 2026-12-31. A plan only: no code, specification or record is changed by
it, nothing was run on the GPU and no container was started. Decisions marked **SE decision** are mine and can be
overruled by the author. Text proposed for the specification is in section 8; the lead applies it after the
author's approval.

The author decided on 2026-12-31:

1. "Add Lotse's own backend, rewrite the Rust code for that. I want it blazingly fast. Be inventive."
2. "See if the Rust code can make the Lotse modules faster as library backends."
3. "Otherwise throw away old unnecessary Rust code."
4. "Also add TRL as a training backend optionally."

MS-SWIFT stays available and stays the default (section 6 says when that can change).

## How to read this

- **V** = verified on 2026-12-31: read from the link, from crates.io or PyPI (`/api/v1/crates/<name>`,
  `/pypi/<name>/json`), from the GitHub API, or (V local) from a file in this checkout, in `/prj/loaf-lotse`, or
  from the read-only listing `docker images`.
- **A** = assumed: an estimate or something I did not check. Each A that a milestone depends on is a check in that
  milestone.
- **D** = derived: computed by me from verified numbers; the calculation is given.

## 1. What the measurements say

### 1.1 Where a run's time goes today

Triage 1 (quick corpus, 900 rows, 57 steps, Qwen3-0.6B-Base, LoRA r16 all-linear, max_length 256, batch 16, bf16,
gradient checkpointing on). Means over the runs of each arm, from the `time_*` fields of
`data/runs/triage-1/*/lr*/seed*/result.json` (V local):

| Arm | Runs | Start-up (s) | Lotse before (s) | Loop (s) | s/step | Evaluation (s) | Peak (GiB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| plain | 10 | 14.8 | 1.4 | 38.9 | 0.68 | 14.3 | 7.19 |
| M1 (¼ of the matrices adapted) | 4 | 10.7 | 12.9 | 24.6 | **0.43** | 13.1 | 7.11 |
| M1-random | 4 | 10.3 | 6.8 | 24.4 | 0.43 | 12.8 | 7.11 |
| M10 tf·idf | 4 | 12.7 | 3.0 | 39.7 | 0.70 | 14.4 | 6.20 |
| M11 curvature-init | 4 | 11.4 | 23.6 | 38.7 | 0.68 | 14.0 | 7.19 |
| M12 component-lr | 4 | 14.0 | 1.5 | 38.8 | 0.68 | 14.0 | 7.19 |
| M13 step-search | 4 | 13.9 | 1.5 | 72.2 | 1.27 | 14.3 | 7.19 |
| M14 self-probe | 3 | 13.0 | 66.2 | 73.1 | 1.28 | 14.2 | 7.27 |

`plain-nockpt` (checkpointing off, V local `triage-1/plain-nockpt/.../train.log`): 1.50 it/s (0.67 s/step) before it
ran out of memory at step 6 with 14.69 GiB. `lean` failed on a dtype error (`lean.py:90`, float against bf16) and
has no timing.

Read from these numbers:

1. **A plain run of 70.8 s is 21 % start-up, 2 % Lotse, 55 % training loop, 20 % evaluation** (D: 14.8, 1.4, 38.9,
   14.3 of 56.5 + 14.3). The loop is the largest part, but start-up and evaluation together are as large as 0.7 of
   it. A faster backend must attack all three.
2. **The LoRA adapters cost about half of the step.** Adapting a quarter of the matrices (M1, and M1-random, which
   chooses at random and measures nothing) cuts the step from 0.68 to 0.43 s. The base model's forward and backward
   are the same in both; only the adapter path shrinks. So the 196 PEFT adapters cost at least 0.25 s of 0.68 s,
   and all of them about 0.33 s (D: 0.25 / 0.75). MS-SWIFT runs PEFT with `lora_dropout` 0.05 (V local
   `args.json`), and PEFT keeps adapter weights in float32 by default and casts the input to them (A, PEFT 0.22
   `autocast_adapter_dtype`): each of the seven adapters of a layer copies, drops out and casts its input.
3. **Recomputation is not the bottleneck.** Without checkpointing the step was not faster (0.67 against 0.68 s).
   The step is bound by many small kernels and copies, not by arithmetic.
4. **The GPU does little arithmetic.** D: Qwen3-0.6B has 440 M parameters in its decoder linears and a 155.6 M tied
   head (V local `config.json`: hidden 1024, intermediate 3072, 28 layers, 16/8 heads, head_dim 128, vocabulary
   151936). Forward ≈ 2 × (440 M + 155.6 M) ≈ 1.2 GFLOP per token; the backward with a frozen base computes only the
   input gradients, about the same again. Batches are padded to their longest row; with the logged lengths
   (142 ± 41 tokens, 84 to 212, V local `logging.jsonl`) 70 % of a padded batch is real (D: simulated, normal
   lengths). MS-SWIFT then does ≈ 3 250 padded tokens × (1.2 + 0.9 recompute + 1.2) GFLOP ≈ 10.7 TFLOP per step in
   0.68 s: **16 TFLOP/s**. The card can do about 88 TFLOP/s in bf16 with float32 accumulation (A: scaled from the
   RTX 4090's 165 TFLOP/s by tensor cores and clock; float32 accumulation is half rate on GeForce Ada, V
   [NVIDIA forum](https://forums.developer.nvidia.com/t/fp8-fp16-accumulation-on-ada-rtx-4090/294400)).

### 1.2 What the modules cost

| Module | Measured cost | Where | Verdict of the evidence report / triage plan |
| --- | --- | --- | --- |
| M14 self-probe | 66 s before, 1.9 × step | generation with `model.generate`, extra passes | park |
| M6a fisher-selection | 302 s train in quick-fast; 47 s scoring after the fix (development record) | per-row gradients | drop |
| M11 curvature-init | 23.6 s before | gradient of 64 rows | drop |
| M1 cost-placement | 12.9 s before (6.1 s more than random) | gradient measurement | drop (contradicted) |
| M13 step-search | 1.87 × step | an extra forward per step | drop |
| M5 fisher-pullback | ≈ 34 s after training (D: 95.2 − 61.2 s, quick-fast, one run) | 80 bisection steps × 196 layers × 2 Woodbury solves, one host sync per step | keep |
| M3, M10, M12 | within ± 10 % of plain | GPU tensor code | M3 keeps |

All module code already runs on the GPU in PyTorch without a host transfer per step (development record
2026-12-31 01:10). The modules that cost much are the ones the evidence drops. The one costly module that stays,
M5, is slow because it launches some 31 000 small solves one by one (V local `post.py:101-150`).

## 2. Decision on item 2: a Rust library for the Python modules

**SE decision: no separate Rust library for the modules' hot paths.** The engine of section 3 is itself a Python
extension, and its forward pass serves the forward-heavy Python code (evaluation, statistics). Nothing else is
ported.

| Hot path | Share of a plain run | Rust gain | What instead |
| --- | --- | --- | --- |
| K-FAC statistics (M0) | 0 % per run: cached by model, reference and settings | none per run | the engine's forward and backward, once M3 exists, for new models (optional) |
| Fisher selection scoring, greedy log-det (M6a) | 0 % (module dropped) | — | — |
| Placement gradients (M1) | 0 % (module dropped) | — | — |
| Pull-back bisection (M5) | 34 s on a run that uses it, about 0.5 × a whole plain run | small: it is launch-bound, not compute-bound | batch the solves by matrix shape (7 shapes) and evaluate the 80 bisection steps without a host sync each; expected ≤ 3 s (A), plain PyTorch, task P-5 in section 6 |
| Projections (M3) | ≤ 1 % (no measurable cost) | none | — |
| Chunked loss (lean-loss) | — | — | becomes the engine's own loss |
| KL and gain evaluation | 20 % (14.3 s of 70.8 s) | large: one process, no second model load, fused log-softmax | the engine's forward from Python (milestone M2) |
| MS-SWIFT start-up | 21 % (14.8 s) | large | the engine does not import MS-SWIFT's trainer (milestone M3) |

Reasons: the Python modules are GPU-bound or launch-bound PyTorch code. A PyO3 call cannot run a GPU kernel faster
than PyTorch does; it can only save launches, and batching saves the same launches in PyTorch. A DLPack round trip
per call adds a dependency without a measured gain.

Rejected: a PyO3 crate of module kernels (no hot path left after the triage); Triton kernels for M5 (batching is
enough); a Rust port of `post.py` (only M5 is slow, and for a reason that PyTorch fixes).

## 3. Architecture

### 3.1 Three backends, one slot model

```text
Luntu / lotse CLI ── lotse.json {backend: swift | trl | lotse, modules}, argv as for `swift sft|pt`
        │
        ▼
  Lotse plugin API (section 3.5): modules and admin plugins, written once
    prepare(step) · Runtime(ctx) hooks · finish(step) · ctx.generate (from a generation shim)
        │
        ├─ shim swift  MS-SWIFT 4.6.2 in loaf/swift (default): the three maps
        ├─ shim trl    TRL 1.x + PEFT + transformers in lotse/trl: Trainer arguments
        ├─ shim lotse  the Lotse engine (Rust, CUDA) in loaf/swift; the engine calls the hooks
        │                before: data, placement, init        → Python, as today (PEFT init written to a file)
        │                every step: batch, forward, loss,
        │                        backward, optimizer           → Rust
        │                hooks: gradient, stopping             → Python on zero-copy views, or Rust traits
        │                after: estimator, pull-back, graft    → Python, as today, on the checkpoint
        └─ shim vllm   not a trainer: generation and scoring for the hooks (section 3.5.4)
```

The **manifest** stays the single source of slots, modules and now backends. Each module gets
`"backends": ["swift", "trl", "lotse"]` (the subset it runs on), **computed** from the shims' declared capabilities
and the module's hooks and needs (section 3.5.3), never written by hand; the manifest gets a top-level `backends`
table with each backend's commands, tuners, model types, accepted arguments, capabilities and availability check.
`lotse train` refuses a module that the chosen backend lacks before anything starts, with the reason. Luntu shows such a module greyed
("runs on MS-SWIFT and TRL only"), exactly as today for a module whose `commands` do not fit; a backend that is not
installed is not offered. That is an interface change for the ferry: it needs a line in the ferry's
`lotse-in-luntu` proposal before the UI developer builds it.

**In Luntu (system engineer decision, 2026-12-31, awaiting the author's review):** the section "Choosing the training
backend per step" of the ferry's `docs/proposals/done/lotse-in-luntu.md` has the settings, the choice per training step, the
layout and the work packages. It replaces "not offered" above: Luntu shows a backend that is off, not installed or not
built yet disabled with its reason. Its table "What Lotse provides first" (L1 to L7) adds work here: manifest fields to A1's
result, and to T1 and M3 the arguments that Luntu always sends (among them `adapters`, to continue a LoRA checkpoint),
MS-SWIFT's log line, and the `model_forward` feature.

### 3.2 The Lotse engine

**SE decision: own CUDA code on `cudarc`, cuBLASLt and cuDNN, hand-written kernels, a hand-derived backward, no
general autograd and no ML framework.** The model is one decoder family (Qwen3, then Llama-like), and the base is
frozen; a framework's generality is what costs MS-SWIFT half of its step.

The Rust ML stack, read on 2026-12-31:

| Option | Version, date | Verdict | Status |
| --- | --- | --- | --- |
| candle (`candle-core`, `candle-flash-attn`) | 0.11.1, 2026-10-31; 21.6k stars | flash attention has no backward: issue [#4047](https://github.com/huggingface/candle/issues/4047) "Implement backward pass for flash attention" open since 2026-10-19; a general tape autograd. **Dropped** as a dependency | V (crates.io, GitHub API) |
| burn + CubeCL (autodiff, fusion) | burn 0.22.1 and 0.23.0-pre.4 on 2026-12-21; cubecl 0.11.4 | every pre-release lists breaking "Migration" notes ([releases](https://github.com/tracel-ai/burn/releases)); a JIT framework; no way to stack the LoRA into the base GEMM without own kernels. Not chosen | V |
| tch-rs (libtorch) | 0.28.0, 2026-12-22 | needs libtorch **2.16.0** ([README](https://github.com/LaurentMazare/tch-rs)); the image has torch 2.14.0. Gives nothing PyTorch in Python does not | V |
| cudarc | 0.19.10, 2026-09-24; 15 M downloads | features `cuda-13000`, `cublaslt`, `cudnn`, `nvrtc`, `f8`, `dynamic-loading`: safe driver, cuBLASLt and cuDNN bindings that load the libraries at run time. **Chosen** | V (crates.io features) |
| cuDNN SDPA (attention forward and backward) | runtime 9.24.0.43 in the image | "Ampere/Ada (Bprop)" bf16 with ragged (packed) layouts, masking, head_dim ≤ 128, SM80 and later ([cuDNN attention docs](https://docs.nvidia.com/deeplearning/cudnn/latest/operations/Attention.html), matrix for backend 9.18.1). Qwen3 0.6B to 8B have head_dim 128. **Chosen**, through a small C++ shim on the header-only cudnn-frontend (MIT) | V (docs, image pin); the frontend version is A |
| FP8 GEMM on Ada through cuBLASLt | cuBLAS ≥ 12.1.3 | e4m3/e5m2 on Ada, TN layout, float32 compute ([forum](https://forums.developer.nvidia.com/t/ada-geforce-rtx-4090-fp8-cublaslt-performance/250737); compute capability 8.9 named as the floor by [nvmath-python](https://docs.nvidia.com/cuda/nvmath-python/0.3.0/tutorials/notebooks/matmul/04_fp8.html)) | V (secondary sources) |
| NVIDIA CUDA Rust (cuda-oxide, cuTile Rust, crate `cutile` 0.5.1) | repository from 2026-04-22 | "an early-stage research project. Expect bugs, incomplete features, and API breakage" ([repository](https://github.com/NVIDIA/cuda-rust)); Ada support not stated. Watch, not now | V |
| Triton from Rust | — | no supported path; Triton stays a Python tool | A |
| Hand-written CUDA C++ kernels | nvcc 13.0.2, project-local (`scripts/fetch_cuda.sh`) | compiled at build time to sm_89 cubin plus compute_80 PTX, embedded in the library. **Chosen** | V local |
| PyO3 + maturin | pyo3 0.30.1 (2026-10-14), maturin 1.17.3 (2026-12-29) | abi3 extension for Python 3.12. **Chosen** | V |
| DLPack (`dlpark`) | 0.11.4, 2026-12-11, features `pyo3`, `cudarc` | zero-copy exchange with PyTorch tensors. **Chosen** | V |

**Runs inside `loaf/swift` without rebuilding it.** `loaf/swift` is the same image as `loaf/swift-cuda-slim` (one
image id in `docker images`, V local), built on `python:3.12-slim-trixie` (glibc 2.41, the same as the host's,
V local). Its PyTorch wheels bring `nvidia-cublas` 13.1.1.3, `nvidia-cudnn-cu13` 9.24.0.43 and
`nvidia-cuda-nvrtc` 13.0.88 (V local `requirements-cuda-slim.txt`). The engine is built on the host into `data/engine/`
and mounted read-only beside Lotse (`-v $PWD/data/engine:/opt/lotse-engine:ro`, `PYTHONPATH=/opt/lotse:/opt/lotse-engine`).
It loads cuBLASLt and cuDNN at run time from the libraries that PyTorch has already loaded into the process (A:
`dlopen` by soname returns the loaded copy; check in M1). No CUDA toolkit is needed in the image.

**Crate layout** (the crate `lotse-lab` becomes `lotse-engine`, Python module `lotse_engine`):

```text
Cargo.toml            lotse-engine; lib = cdylib + rlib; features: cuda, python (pyo3); default = CPU reference only
build.rs              nvcc kernels/*.cu → sm_89 cubin + compute_80 PTX; c++ cpp/attention.cpp when cuda
kernels/              rmsnorm.cu (with residual add), qk_norm_rope.cu, swiglu.cu, cross_entropy.cu (chunked,
                      token weights, KL), adamw.cu (multi-tensor, float32 masters), lora_dropout.cu (Philox,
                      recomputed in backward), embedding.cu, reduce.cu; later nf4.cu, fp8.cu
cpp/attention.cpp     cuDNN SDPA forward/backward, ragged, causal; C ABI, plans cached by token bucket
src/device.rs         context, the caller's stream, one arena (allocated through PyTorch when called from Python)
src/tensor.rs         device views: pointer, shape, dtype; no autograd
src/blas.rs           cuBLASLt plans and heuristics cache; bf16 in, float32 accumulate; beta = 1 accumulation
src/attention.rs      the shim's Rust side
src/model/qwen3.rs    weights in stacked layout, forward, hand-derived backward
src/model/plan.rs     memory plan: what each layer keeps, what it recomputes, from the budget
src/lora.rs           adapters: float32 masters, bf16 compute copies, PEFT names, init from safetensors
src/optim.rs          AdamW, schedules (cosine, linear, constant, warm-up), global-norm clipping on the device
src/loss.rs           fused chunked linear cross-entropy; KL and log-probabilities for evaluation
src/data.rs           packed batch: tokens, cu_seqlens, label mask, token weights
src/checkpoint.rs     adapter_model.safetensors in PEFT key names, adapter_config.json, trainer_state.json
src/hooks.rs          trait SlotHooks with empty default methods (compiled away), Python hook flags
src/python.rs         PyO3: Engine, Batch, DLPack export of adapters, gradients and moments
src/reference.rs      CPU float32 reference of the same model and backward (tests, finite differences)
src/bin/lotse-engine.rs  `bench layer|step`, `check grad|logits`: benchmarks and checks without Python
```

**Python side** (in `python-package/src/lotse/`):

| File | Holds |
| --- | --- |
| `api.py` | the plugin API above the backends: `Context`, hook dispatch, metrics, stop requests (section 3.5) |
| `backends.py` | the backend registry: names, availability, the argument subset each accepts; dispatch from `worker.py` |
| `shims/swift.py`, `shims/trl.py`, `shims/trl_args.py`, `shims/lotse.py`, `shims/vllm.py` | one small shim per backend (section 3.5.3); `swift_bridge.py` goes |
| `engine_backend.py` | the engine's launcher and loop: arguments, encoding, init file, steps, logging, checkpoints |
| `engine_model.py` | a "shadow" PEFT module tree whose `lora_A`/`lora_B` parameters alias the engine's memory |
| `equivalence.py` | the equivalence harness (section 5) for any two backends |

**How a run goes on the engine.**

1. `lotse train sft --backend lotse --config … -- <swift arguments>`. `engine_backend` accepts the subset that
   Luntu sends for pt and sft with LoRA on one GPU (model, dataset, template, tuner_type lora, lora_rank, lora_alpha,
   lora_dropout, target_modules, max_length, batch size, accumulation, epochs, learning rate, scheduler, warm-up,
   weight decay, adam betas and epsilon, max_grad_norm, seed, data_seed, save and logging settings, output_dir,
   split_dataset_ratio, torch_dtype bfloat16, gradient_checkpointing as a memory hint) and refuses every other
   argument by name.
2. Rows are encoded with MS-SWIFT's own template code (`get_template`, `template.encode`) in the same image, so
   tokens and label masks are MS-SWIFT's (V: [native report](../reports/backend-native.md), documented but not a
   promised API; pinned with the image). The row order is the sampler's order for the seed; for the equivalence
   test it is replayed from a recording.
3. The init slot stays in Python: PEFT builds the adapter on the CPU (or M11 writes it), Lotse saves
   `init/adapter_model.safetensors`, the engine loads it. Every init module works unchanged.
4. Python calls `engine.step(batch)` per optimizer step; loss, gradient norm and learning rate stay on the device
   until a log step. Python hooks (`before_step`, `after_step`, `on_step_end`) run only when an active module has
   them, on PyTorch tensors that alias the engine's adapters, gradients and moments (DLPack), on the same CUDA
   stream. With no Python hook the loop makes no Python call between kernels.
5. Checkpoints are written in MS-SWIFT's layout (section 3.4). After training, the after-slot modules (M4, M5)
   run on the checkpoint exactly as today.

**Which modules run on the engine first.** The ones that act before or after training (M0 statistics, M4 graft,
M5 pull-back, M20 replay, and M1, M6a, M11 because they only write files) and the cheap per-step ones
on aliased tensors (M3 protected inputs, M21 settle-stop with a per-adapter freeze flag). Lean-loss is
the engine's own loss. A loss module (M10, M9) needs the loss to accept per-token weights, which the engine's loss
does; it is ported only if the triage keeps it. **MS-SWIFT and TRL only:** M2 head-epsilon and everything for full
training, M12, M13 and M14 (they need extra forward passes inside a step; an `engine.loss_and_grad(batch)` call
could serve them later), RLHF, multi-GPU, multimodal models.

### 3.3 What makes it fast

Ranked by value over risk on this card for the triage setting. Gains are estimates (A) unless marked; M1 to M3
measure each.

| # | Idea | What it does | Expected on 0.6B, batch 16 × 256 | Risk |
| --- | --- | --- | --- | --- |
| 1 | **Stacked LoRA GEMM** | q, k, v and their three A matrices share the input: one GEMM `x · [Wq Wk Wv Aq Ak Av]`, then `y += s · (xA) · B` with cuBLASLt beta = 1; the same for gate/up; backward `dx = [dy, s·dy·Bᵀ] · [Wᵀ; Aᵀ]` as one GEMM over the joined K dimension. Float32 masters, bf16 copies refreshed after each step (10 M values) | removes most of the ≥ 0.33 s that PEFT's adapters cost (section 1.1, item 2) | low |
| 2 | **Frozen-base, input-gradient-only backward** | no weight gradient for the base, no autograd graph; the backward is written out per layer | the backward costs about one forward (D: section 1.1, item 4) | low (finite-difference and PyTorch checks) |
| 3 | **Padding-free batches** | the same 16 rows per step, concatenated, with cuDNN's ragged attention; no packing across steps, so the optimization is the same as MS-SWIFT's | 30 % fewer tokens (D: padded batches 70 % real) | low |
| 4 | **No recomputation where it fits; a per-layer plan where it does not** | the plan keeps or recomputes each saved tensor (norm outputs, SwiGLU activation first, whole layers last) to meet a memory budget | 0.6B: everything kept in ≈ 2.5 GB (D: ≈ 39 KB per token and layer × 28 × 2 276 tokens); saves the recompute forward MS-SWIFT does; 4B and 8B need the plan | low for 0.6B, medium for the plan |
| 5 | **Fused chunked linear cross-entropy** | logits in bf16 chunks of 1 024 tokens, float32 log-sum-exp, the head's input gradient accumulated per chunk; never the T × 151 936 float32 logits; per-token weights and masks as inputs; the same kernel gives KL and log-probabilities for evaluation | ≈ 2 GB less memory; a few ms | low |
| 6 | **Start-up without MS-SWIFT's trainer** | memory-mapped safetensors, one upload, cuBLASLt and cuDNN plans cached by token bucket | 14.8 s → ≈ 4 s (A: torch import and template encode remain) | low |
| 7 | **Fused RMSNorm (+ residual), QK-norm + RoPE, SwiGLU, forward and backward** | memory-bound elementwise work in one pass each | 5 to 10 % of the step | low |
| 8 | **Evaluation on the engine** | adapter on and off in one process, fused KL, no second model load | 14.3 s → ≤ 5 s | low |
| 9 | **CUDA graphs per token bucket** | capture the step for totals rounded up to 256 tokens (≤ 16 graphs) | 5 to 8 % at 0.15 s per step (A: ≈ 3 000 launches × 3 µs) | medium |
| 10 | **FP8 frozen base on Ada** (research option `lora-fp8`) | base weights e4m3 with per-channel scales, half the memory, twice the bf16 tensor rate (A); Qwen3-8B in ≈ 8 GB | not for 0.6B; large for 4B and 8B | medium to high: not the same mathematics as bf16 LoRA; judged by the triage measures before it is offered |
| 11 | **QLoRA NF4 with bitsandbytes' codes** | the same blockwise NF4 quantization as bitsandbytes, dequantized per layer into a scratch buffer | makes 8B fit as MS-SWIFT does | medium |
| 12 | **Slot hooks as compile-time traits** | Rust modules implement `SlotHooks`; empty defaults compile to nothing | architecture; no measurable speed | low |
| 13 | **Statistics fused into the training forward** | Σ = XᵀX per layer from the input already in memory | +3 % compute; no current module needs training-data statistics | low value; last |

The whole step, D: 2 276 real tokens × ≈ 2.4 GFLOP ≈ 5.5 TFLOP. At 50 TFLOP/s (A: 55 to 60 % of the bf16 peak at
these shapes) that is 0.11 s of GEMM, plus ≈ 25 ms of memory-bound kernels, attention and optimizer:
**≈ 0.14 s per step**. Peak memory, D: 1.2 GB weights + 0.2 GB adapter state + 2.5 GB activations + 0.3 GB loss chunk
+ workspaces ≈ 4.3 GB.

### 3.4 Checkpoints that loaf and Luntu read

What the ferry reads (V local, `/prj/loaf-lotse`): `training.py:1083-1103` scans `checkpoint-N` folders with
`trainer_state.json` (`global_step`, `log_history` with `loss` and `test_*`) and `args.json` (`tuner_type`,
`model`, `external_plugins`, `eval_limit`) and looks for `adapter_config.json`, `adapter_model.safetensors`,
`config.json`, `*.safetensors`; `export.py` and `promote.py` read `template`, `tuner_type`, `model_type`, `model` and
refuse `external_plugins`; Luntu's `backend.py` reads `model_type`, `template`, `model`, `dataset`,
`metric_for_best_model`, `eval_use_evalscope`, `val_dataset`, `eval_limit`, `split_dataset_ratio`; resume needs
`optimizer.pt`, `scheduler.pt`, `trainer_state.json` (`RESUME_FILES`).

The engine writes per checkpoint: `adapter_model.safetensors` with PEFT's key names
(`base_model.model.model.layers.N.self_attn.q_proj.lora_A.weight`, separate per matrix, not stacked),
`adapter_config.json` as PEFT writes it, `args.json` with MS-SWIFT's names for the fields above plus
`"lotse_backend": "lotse"` and the engine version, never `external_plugins`, and `trainer_state.json`; the run
folder gets `logging.jsonl` with MS-SWIFT's keys. It writes no `optimizer.pt`, so Luntu does not offer a resume
(verified by its `RESUME_FILES` rule); an engine resume (`lotse-resume.safetensors`) is a later step with a ferry
change. Export and promotion run `swift export` on a PEFT adapter, which needs nothing from the trainer (A; checked
in M3).

### 3.5 The plugin API above the backends

The author asked on 2026-12-31 for "the plugin system as conceptualized for ms-swift and trl … as an abstraction above
the backend with small compatibility shims for each training backend: vllm, lotse, trl". MS-SWIFT stays and keeps
its shim (`swift`).

#### 3.5.1 What exists, and where it leaks

The module form is already nearly backend-neutral (V local `modules/__init__.py`, `plugins.py`): a module or admin
plugin is one file with `prepare(step)` ("pre"), a `Runtime` class with `setup_optimizer`, `before_step`,
`after_step` ("optimizer"), `loss(trainer, outputs, labels, …)` ("loss"), `on_train_begin`, `on_step_end`,
`on_train_end` ("callback"), and `finish(step)` ("post"). It leaks the backend in three places (V local, `grep`):

1. `prepare` edits MS-SWIFT's argument list (`step.set("target_modules" | "dataset" | "gradient_checkpointing" | …)`;
   the example admin plugin sets `target_regex` and `freeze_parameters_regex`).
2. The runtime hooks receive MS-SWIFT's trainer and use from it exactly: `args.logging_steps`, `args.output_dir`,
   `state.max_steps`, `state.epoch`, `template.tokenizer`, `optimizer` (unwrapped), `model` and `model.training`,
   `compute_loss_context_manager()`, `save_model(folder)`; `swift_bridge` adds `custom_metrics` for the log.
3. The loss hook gets the model's `outputs` and `labels`, which only an autograd backend has.

#### 3.5.2 The API (version 1)

**SE decision: keep the module form and make the three leaks the contract,** so every existing module and admin
plugin runs unchanged and a new backend only has to provide the contract.

- **`prepare(step)`**: `step.set(name, values)` and `step.arguments` stay, and MS-SWIFT's argument names are Lotse's
  vocabulary for a training (Luntu already sends them). Each shim translates the names it implements and refuses the
  rest by name (BKD-4); a `prepare` that sets a name the chosen backend refuses fails before training, naming the
  module.
- **Runtime hooks receive `ctx`, a `lotse.api.Context`**, in the argument where today the trainer is. It offers
  exactly the attributes of item 2 above, with the same names (`ctx.args.logging_steps`, `ctx.state.max_steps`,
  `ctx.template.tokenizer`, `ctx.optimizer`, `ctx.model`, `ctx.compute_loss_context_manager()`, `ctx.save_model()`),
  plus `ctx.metric(name, value)`, `ctx.request_stop(reason)`, `ctx.backend` and, where a generation shim is present,
  `ctx.generate(prompts, sampling)` and `ctx.score(texts)` (section 3.5.4). On MS-SWIFT and TRL `ctx` delegates to
  the trainer; on the engine it is built from the engine's state. Nothing else of a trainer is part of the API;
  `api.py` documents it and a test fails when a module uses an attribute outside it.
- **Two loss forms.** `loss(ctx, outputs, labels, num_items_in_batch, loss_scale)` stays for autograd backends.
  New: `token_weights(ctx, batch) -> tensor` (per-token weights, 0 masks a token), which every backend can apply in
  its own loss: the engine's fused cross-entropy takes it directly, the Trainer shims multiply it into the per-token
  loss. A loss module may define either or both; M10 tf·idf and M9's masking fit `token_weights`.
- **`finish(step)`** is unchanged: it works on checkpoint files, which section 3.4 makes the same on every backend.
- **Hooks are called at the same points on every backend**, in the order of `modules.order`: `prepare` in the
  launcher; `on_train_begin` after the model and optimizer exist; per optimizer step `token_weights` or `loss`, then
  `before_step` after the backward and clipping, the step, `after_step`, then `on_step_end` with the stop check;
  `on_train_end` before the last save; `finish` on the final checkpoint.

#### 3.5.3 The shims and what each translates

| Shim | File, size target | Tensors | Model and adapter access | Metrics and log | Checkpoint layout | Arguments |
| --- | --- | --- | --- | --- | --- | --- |
| `swift` | `shims/swift.py`, ≤ 120 lines (today's bridge is 111) | torch, as is | the PEFT model, as is | `custom_metrics` | MS-SWIFT's own | passed through |
| `trl` | `shims/trl.py` ≤ 150 lines + `shims/trl_args.py` ≤ 150 lines | torch, as is | the PEFT model, as is | `on_log` → `logging.jsonl` | TRL's, plus `args.json` written on save | MS-SWIFT names → `SFTConfig`, `LoraConfig`; the rest refused |
| `lotse` | `shims/lotse.py` ≤ 200 lines (+ the call points in the engine's `python.rs`) | DLPack views of engine memory, same CUDA stream | the shadow PEFT tree (`engine_model.py`) whose `lora_A`/`lora_B` alias the engine's adapters and gradients | the engine's log writer | the engine's writer (section 3.4) | MS-SWIFT names → engine config; the rest refused |
| `vllm` | `shims/vllm.py` ≤ 120 lines | — | LoRA adapters loaded from checkpoint folders | — | reads checkpoints only | — |

The shared code (`api.py`: `Context`, the hook dispatcher, the metric buffer of today's `Run`, stop requests,
`token_weights` application for Trainer backends) is counted once, not per shim; the `trainer_glue.py` of the
first draft is the part of `api.py` that the two Trainer shims share (section 4.2).

**Capabilities.** Each shim declares a literal `CAPABILITIES` dictionary: the hooks it calls and the features it
has, from this list: `autograd_loss` (the `loss` form), `token_weights`, `optimizer_regroup` (a module may change
the optimizer's parameter groups), `model_forward` (a hook may run the model inside a step, as M13 and M14 do),
`full`, `qlora`, `rlhf`, `multi_gpu`, `generate`. A module's manifest entry names its hooks (as today) and a new
`needs` list of features. Then `backends(module) = {shim | hooks ⊆ shim.hooks and needs ⊆ shim.features}`; the
manifest's `backends` field is generated from that and checked by a test, never written by hand. Admin plugins get
the same treatment from their literal `MANIFEST`.

| Shim | Declares unsupported at first | Modules that therefore do not run there |
| --- | --- | --- |
| `swift` | `generate` without the vllm shim | none |
| `trl` | `rlhf` (until a GRPO shim exists), MS-SWIFT's `loss_scale`; `ctx.template` is a thin object with the tokenizer only | none of today's (A until T's check) |
| `lotse` | `autograd_loss`, `model_forward`, `optimizer_regroup` (only lr, eps and weight decay per adapter group, through `ctx.optimizer.param_groups` aliases), `full`, `qlora` (until M5), `rlhf`, `multi_gpu` | lean-loss (built into the engine), M2, M12, M13, M14, M10 until it offers `token_weights` |
| `vllm` | every training hook | it is not a trainer |

#### 3.5.4 vLLM: a generation shim, not a training backend

vLLM is an inference engine; it has no backward or optimizer. vLLM 0.34.0 is already in `loaf/swift`, including the
slim variant (V local, Dockerfile header). **SE decision:** the `vllm` shim gives the plugin API two capabilities,
`ctx.generate(prompts, sampling, adapter=None)` and `ctx.score(texts, adapter=None)` (log-probabilities of given
tokens, through vLLM's prompt log-probabilities), with LoRA adapters loaded from checkpoint folders. It serves:

1. generation inside a module: M14's self-probe bank (66 s of generation with `model.generate` today, section 1.2),
   later the targets of M8/M19 if they are built;
2. rollouts for RL on the TRL and engine backends (MS-SWIFT keeps its own vLLM integration for `rlhf`);
3. gain and cloze scoring of checkpoints with hot-loaded adapters, as an alternative to the engine's evaluation.
   KL on the reference text needs the full next-token distribution, which prompt log-probabilities do not give
   (they return the top few, A for 0.34): KL stays on the engine or PyTorch.

On one 16 GB card vLLM shares the GPU with training: the shim starts it only before or after training, or between
steps with a small `gpu_memory_utilization` and sleep mode (A: both exist in 0.34; checked when the shim is built).
It has the lowest priority of the shims, since the modules that would use it most (M14) are parked. The author may
have meant MS-SWIFT here; that question is in section 10, and MS-SWIFT keeps its shim either way.

## 4. TRL as an optional backend

### 4.1 Why, and where

TRL 1.21.0 (2026-12-29, V PyPI) is the survey's rank 1: stable API since 1.0, Apache-2.0, every slot on a public
`Trainer` argument. MS-SWIFT 4.6.2 pins `trl<1.0` and `transformers<5.27.0` (V, survey; issue 3), so TRL gets its
own image.

**SE decision: the image is Lotse's.** `docker/trl/Dockerfile` and a hash-locked `docker/trl/requirements.txt` in
this repository, built locally as `lotse/trl:<trl version>`; on `python:3.12-slim-trixie` (the same base digest as
`loaf/swift`), with torch 2.16.0 (CUDA 13.0 wheels), transformers 5.27.1, trl 1.21.0, peft 0.22.0, accelerate
1.16.0, bitsandbytes 0.51.0, datasets (as TRL requires). No ms-swift. Lotse is mounted read-only as in `loaf/swift`.
The ferry adopts it only through its own proposal; until then Luntu does not offer TRL.

### 4.2 The Trainer part of the plugin API, and the two Trainer shims

MS-SWIFT's trainer and TRL's both derive from `transformers.Trainer` (V for TRL users, survey; A for MS-SWIFT's
internals, but `swift_bridge.py` already uses `TrainerCallback` and `trainer.custom_metrics`). The part of `api.py`
that both use (section 3.5.3) takes the bodies out of `swift_bridge.py`:

- `LotseCallback(TrainerCallback)`: builds `ctx` from the trainer and calls `on_train_begin`, `on_step_end`,
  `on_train_end`; stop requests; metric flush through the shim's metric sink (`custom_metrics`, or `on_log`);
- `wrap_optimizer(optimizer, run)`: `setup_optimizer` and the wrapped `step` with `before_step`/`after_step`;
- `lotse_loss(outputs, labels, num_items_in_batch)`: the one loss module, or the per-token loss times
  `token_weights`;
- `per_token_loss` moves here from MS-SWIFT's import in `lean.py`.

`shims/swift.py` keeps only the registration in MS-SWIFT's three maps (today's `swift_bridge.py`, which goes).
`shims/trl.py` builds `SFTTrainer(model, args, train_dataset, peft_config, callbacks=[LotseCallback],
optimizers=(wrap_optimizer(…), scheduler), compute_loss_func=…)` (argument names A until the developer reads TRL
1.21's signatures). `shims/trl_args.py` translates the same argument subset as the engine into `SFTConfig` and
`LoraConfig`, refuses the rest by name, uses the tokenizer's chat template for sft and plain text for pt, and writes
`args.json` (MS-SWIFT names, `"lotse_backend": "trl"`) and `logging.jsonl` through a callback, so section 3.4 holds
for TRL as well.

Modules on TRL: every module that keeps to the API, which is all of today's (they use no MS-SWIFT API besides the
three maps, the argument list and the trainer attributes of section 3.5.1, V survey: MS-SWIFT is imported in four
files). Template-dependent sft results
differ between MS-SWIFT's templates and the tokenizer's chat template; each result names its backend.

### 4.3 The reference for the engine's equivalence test

**SE decision: plain MS-SWIFT, not TRL.** MS-SWIFT is what the engine would replace as default and what every
triage number was measured on; it is in the image now, while TRL needs an image built first. The harness is
backend-neutral, so TRL is checked against MS-SWIFT with the same harness once it exists (a third pairing, not on
the engine's path). Order and initial adapter are made equal through Lotse's own hooks, not through MS-SWIFT
options: a test-only instrument records the input ids of each step (a forward pre-hook, as M13 already does) and
loads the initial adapter from a file at `on_train_begin` (as M11 already writes adapters).

## 5. The equivalence and speed tests

Fixed before the first engine run (EXP-1), on the triage settings with `logging_steps 1`:

**E1 step equivalence** (`lora_dropout 0` on both sides, seed 1, 57 steps, the same init file and recorded batches):

- step 1: loss relative difference ≤ 2e-3, gradient norm relative difference ≤ 2e-2;
- loss per step: mean |Δ| ≤ 0.01 nats, max |Δ| ≤ 0.03 nats over the 57 steps;
- final adapter: median over layers of cos(ΔW_engine, ΔW_swift) ≥ 0.98, ΔW = s·B·A;
- evaluation (gain, KL, kl_wiki, cloze gain): |Δ| ≤ 0.05 nats for the gains, |Δ log KL| ≤ 0.10 (about 2 SD of
  plain's seed noise, method-triage section 1).

PEFT's float32 adapter arithmetic against the engine's bf16 copies makes bitwise equality impossible; these bounds
are what bf16 kernels with float32 accumulation should meet (A).

**E2 seed band** (`lora_dropout 0.05`, MS-SWIFT's default, seeds 1 to 3, rate 1e-4): the engine's mean gain, cloze
gain and log KL each within the 95 % interval of MS-SWIFT's three seeds widened by the E1 bounds. Dropout masks
cannot be equal across implementations, so this is a distribution test.

**S1 speed and memory** (`gradient_checkpointing` ignored by the engine's plan, batch 16, max_length 256, the quick
corpus): mean s/step over steps 5 to 57 **≤ 0.20 s** (MS-SWIFT 0.68 s with checkpointing, so ≥ 3.4×), peak device
memory (arena plus PyTorch) **≤ 6 GiB**, and one triage run (train plus evaluation) **≤ 25 s** (today 70.8 s).
Stretch: 0.14 s per step. Real tokens per second are reported beside s/step, since MS-SWIFT also computes padding.

**C1 compatibility**: loaf's checkpoint scan lists the engine's checkpoint with tuner, model and loss;
`swift export` with `--merge_lora` succeeds in `loaf/swift`; `PeftModel.from_pretrained` loads the adapter, and its
log-probabilities on 20 reference rows match the engine's to mean KL ≤ 2e-4 nats per token.

**Per-backend end-to-end tests**: `test_swift_runs.py` becomes parameterized by backend: a tiny model, pt and sft,
LoRA (full and QLoRA only on the backends that have them), plain and with each module the backend lists; each in its
own image (`loaf/swift` for swift and lotse, `lotse/trl` for trl), behind the docker lock.

## 6. Milestones

Owners are developer agents under the dispatch rules of [AGENTS.md](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/AGENTS.md#agent-delegation) (sized per
work package, bounded by the machine: one GPU job, one `cargo` build, the docker lock; see
[agent dispatch](agent-dispatch.md)). No file is owned by two agents at a time.

| Agent | Role | Owns |
| --- | --- | --- |
| R | developer, engine tech area | `Cargo.toml`, `Cargo.lock`, `build.rs`, `src/**`, `kernels/**`, `cpp/**`, `scripts/fetch_data.sh` (deleted), `scripts/extra_comparisons.py` (deleted) |
| P | developer, Python engine side | `engine_backend.py`, `engine_model.py`, `shims/lotse.py`, `equivalence.py`, `bench.py`, `evaluate.py`, `post.py`, `scripts/build-engine.sh`, `scripts/fetch_reference.sh`, their tests; from M4 also `backends.py` and `manifest.py`; V1 `shims/vllm.py` |
| T | developer, plugin API and Trainer shims | `api.py`, `shims/__init__.py`, `shims/swift.py`, `shims/trl.py`, `shims/trl_args.py`, `swift_bridge.py` (removed), `runtime.py`, `modules/__init__.py`, `plugins.py`, `lean.py`, `backends.py`, `worker.py`, `cli.py`, `manifest.py` (until T2 is done), `docker/trl/**`, `test_swift_runs.py`, their tests |
| D | documentation | `README.md`, `docs/architecture.md`, `docs/cli-help.md`, `docs/specification/testing.md` text as approved, `THIRD_PARTY_NOTICES.txt`, `docs/badges/`, the done proposal's links, the records' entries |
| V | verification | its own folder under `data/` |
| A | auditor | none |

Later milestones of the same developer resume that agent (SendMessage) instead of spawning a new one.

### M1 — first numbers (small; R and P in parallel, about one day each)

- **R**: delete the lab code (section 7; `scripts/fetch_data.sh` only after P has moved its wikitext part into
  `fetch_reference.sh`, which P does first); new crate `lotse-engine` with `cudarc` 0.19.10 (`cuda-13000`, `cublaslt`,
  `dynamic-loading`); the stacked LoRA linears of one Qwen3-0.6B decoder layer (q, k, v, o, gate, up, down) forward
  and backward (dx, dA, dB) with cuBLASLt; `lotse-engine bench layer --tokens 2276` writes
  `data/bench/m1/engine-layer.json` (ms forward, ms backward, TFLOP/s); `check layer` against the CPU float32
  reference on 64 tokens (relative error ≤ 1e-2 in bf16, ≤ 1e-5 in float32). `cargo test --release` passes on the CPU.
- **P**: `bench.py` in `loaf/swift`: (a) the same seven linears with PEFT 0.22 LoRA (dropout 0.05 and 0, as
  MS-SWIFT builds them) at 2 276 and 3 250 tokens → `data/bench/m1/peft-layer.json`; (b) `torch.profiler` over
  steps 10 to 20 of a plain MS-SWIFT run on the triage settings → `data/bench/m1/swift-profile.json`, the step's time
  by kind: base GEMMs, LoRA path (casts, dropout, small GEMMs), attention, logits and loss, norms and elementwise,
  optimizer, host gaps.
- **Acceptance**: the two numbers exist: the speed-up of the layer (engine over PEFT, forward plus backward) and
  the share of MS-SWIFT's step outside base GEMMs and attention. Also checked: the engine loads cuBLASLt from
  inside `loaf/swift` with only the mount (the A in section 3.2).
- **Gate G1** (fixed now): go on to M2 if the layer is ≥ 2× faster and the profile puts ≥ 40 % of the step outside
  base GEMMs and attention. Otherwise I revise S1's target from the profile before M2 starts.

### M2 — the engine's forward, used from Python at once (R, P; T starts T1 in parallel)

- **R**: Qwen3 forward (embedding, fused RMSNorm, QK-norm + RoPE, cuDNN ragged attention, SwiGLU, chunked
  log-softmax), PyO3 module with DLPack in and out, `check logits` against transformers.
- **P**: `evaluate.py` uses the engine when it is importable and the spec says `evaluate.engine: true`; P-5: M5's
  pull-back batched by shape in PyTorch.
- **Acceptance**: mean KL(transformers ‖ engine) ≤ 2e-4 nats per token on 50 reference rows; the measures of three
  finished triage-1 runs reproduced within 2e-3 nats (gain, cloze) and 2 % (KL), written to a new folder, never over
  the recorded ones; evaluation ≤ 5 s per run (from 14.3 s). P-5: the same strength to 1e-5 relative and the same
  adapter to 1e-5 on two finished M5 runs, ≤ 3 s.

### A1 — the plugin API and the swift shim (T, parallel with M1 and M2)

- `api.py` (`Context`, dispatcher, metric buffer, stop requests, the Trainer part of section 4.2), `shims/swift.py`
  in place of `swift_bridge.py`, `token_weights` as a second loss form, `CAPABILITIES` per shim and the generated
  `backends` and `needs` fields of the manifest, `backends.py` with dispatch in `worker.py` and `--backend` in
  `cli.py`, the test that a module uses no trainer attribute outside the API.
- **Acceptance**: every existing module and the example admin plugin `freeze_early_layers.py` run unchanged through
  the API on swift: all current tests pass, `--swift` included, with no module file changed; `shims/swift.py`
  ≤ 120 lines; the generated `backends` field lists swift for every module.

### T1 — the trl shim and its image (T, after A1, parallel with M2 and M3)

- `shims/trl.py`, `shims/trl_args.py`, `docker/trl/`.
- **Acceptance**: the image builds from the lock; the tiny-model pt and sft LoRA runs pass on TRL, plain and with
  each module the generated manifest lists for trl; loaf's scan lists a TRL checkpoint and `swift export` merges it;
  `shims/trl.py` ≤ 150 and `shims/trl_args.py` ≤ 150 lines.

### M3 — training on the engine (R, P)

- **R**: hand-derived backward, AdamW with float32 masters, schedules, clipping, MS-SWIFT's loss normalization
  (sum over tokens / number of label tokens of the step, accumulation included), LoRA dropout by recomputed Philox
  masks (one per adapter, as PEFT has), padding-free batches, the memory plan for 0.6B, checkpoint writing.
  `check grad` against finite differences on a tiny random Qwen3 (CPU reference) and against PyTorch autograd on
  Qwen3-0.6B for one batch (cosine ≥ 0.999, relative norm difference ≤ 1e-2).
- **P**: `engine_backend.py`, `shims/lotse.py` (the engine calls the API's hooks at the points of section 3.5.2;
  ≤ 200 lines), the recording instrument and `equivalence.py`; runs E1, E2, S1, C1 through the lead's GPU queue.
- **Acceptance**: E1, E2, S1, C1 of section 5 pass. If S1 fails but E1 passes, the engine stays an opt-in backend
  and the profile decides the next kernel; nothing is tuned toward E1 after its numbers are seen.

### T2 — per-backend tests and TRL against MS-SWIFT (T, after T1 and P's harness)

- `test_swift_runs.py` parameterized by backend; E1 and E2 of section 5 for TRL against MS-SWIFT.
- **Acceptance**: green on swift and trl; the TRL result recorded, pass or fail (a failure documents a known
  difference, for example the chat template, and does not block the engine).

### M4 — modules on the engine (P; then T's files pass to P)

- `engine_model.py` (shadow PEFT tree on aliased tensors), Python hook dispatch, the manifest's `lotse` entries for
  the modules of section 3.2, per-adapter freeze for M21; per-module end-to-end tests on the engine.
- **Acceptance**: each listed module's tiny-model test passes on the engine; on Qwen3-0.6B, M3 and M21 give the same
  metrics as on MS-SWIFT within E1's bounds; with no active hook, s/step equals plain engine s/step within 2 %.

### V1 — the vllm generation shim (P, after M4; lowest priority)

- `shims/vllm.py`: `ctx.generate` and `ctx.score` with LoRA adapters from checkpoint folders, started outside the
  training's memory peak.
- **Acceptance**: ≤ 120 lines; M14's probe bank from the shim equals the `model.generate` bank in greedy mode on 32
  prompts; scoring of one finished triage-1 checkpoint matches the evaluator's gain within 2e-3 nats; measured time
  against the 66 s of section 1.2.

### M5 — scale (R; P for tests)

Ordered by value: the memory plan with per-layer recomputation (Qwen3-4B LoRA at batch 16 × 256 in 16 GB);
QLoRA NF4 with bitsandbytes' codes (Qwen3-8B); CUDA graphs per token bucket; FP8 base as the research option
`lora-fp8`. Each with its own S1-style number and, for FP8, the triage measures against bf16 LoRA at equal rate
before it is offered anywhere. Full fine-tuning stays on MS-SWIFT and TRL.

### M6 — default decision (verification, auditor, author)

Verification checks the integrated diff and reruns E1, S1 and C1; the auditor audits in a fresh context. The
author decides whether the engine becomes the default for pt and sft LoRA on one GPU. Until then MS-SWIFT is the
default.

Order: (M1 ∥ A1) → (M2 ∥ T1) → (M3 with the lotse shim ∥ T2) → M4 → V1 → M5 → M6. Concurrency never exceeds
three developers.

## 7. What is deleted, what is kept

The last commit that has the lab code is **`9ff052b`** ("Rename Ballast to Lotse and close the subspace study",
2026-12-31 00:25 +0100, V `git log`). The deletion commit's message names it.

| Path | Fate | Reason |
| --- | --- | --- |
| `src/controllable_subspaces/` (12 files) | delete | the study is closed (proposal in `done/`) |
| `src/examples/suppress_topic.rs` and its `[[example]]` | delete | example of the study |
| `src/cli/main.rs`, `src/cli/test.rs` (`subspaces`, `test --badges` with the HF and rotation checks) | delete; replaced by `src/bin/lotse-engine.rs` | the checks test SmolLM2 and rotations |
| `src/shared/llama.rs` | delete | SmolLM2 with RMSNorm gains folded into the weights and rotations of the residual stream: the wrong weights for PEFT checkpoints; no Qwen3 QK-norm; candle autograd |
| `src/shared/linalg.rs` (nalgebra, CPU) | delete | nothing in the engine needs CPU eigen-solvers; M5's math is PyTorch |
| `src/shared/stats.rs` (bootstrap, ranks) | delete | `lotse.triage` does the statistics in Python |
| `src/shared/text.rs` (wiki cleaning, stories, tokenizer) | delete | tokenizing is MS-SWIFT's template code in Python |
| `src/shared/words.rs` | delete | word ratings of the study |
| `src/shared/mod.rs` | delete; **keep its idea**: the CUDA memory-pool release threshold (`keep_freed_memory`) moves into `src/device.rs` | the only code worth carrying over |
| `src/lib.rs` | rewrite | new module list |
| dependencies candle-core, nalgebra, rand_distr, rayon, tokenizers, clap | drop (clap may stay for the bench CLI) | not used by the engine |
| `scripts/fetch_data.sh` | delete, **but move** its wikitext-103 download and hash into `scripts/fetch_reference.sh`: `data/text/wiki-test.jsonl` (`kl_wiki`) is built from it | the rest fetches SmolLM2, GloVe, word lists and TinyStories |
| `scripts/extra_comparisons.py` | delete | compares the study's result files |
| `scripts/env.sh`, `scripts/fetch_cuda.sh` | keep | nvcc for the kernels |
| `docs/controllable-subspaces.md` (method) | delete | the done proposal keeps the results; the method stays in git at `9ff052b` |
| `docs/proposals/done/controllable-subspaces.md` | keep; its link to the method document points to the file at `9ff052b` | the record of the study |
| `docs/architecture.md` | rewrite: Lotse at three levels (modules, backends, engine) | today it explains the subspace study |
| `docs/cli-help.md` | drop `test`, `subspaces`, "Example program"; add `--backend`, the engine and `lotse-engine bench|check` | |
| `docs/badges/model-checks.svg` | delete; `tests.svg` comes from `cargo test` and the Python suite | `lotse-lab test --badges` is gone |
| `THIRD_PARTY_NOTICES.txt` | drop SmolLM2, GloVe, WordSim-353, MEN, TinyStories, candle, nalgebra, tokenizers; add cudarc, pyo3, dlpark, cudnn-frontend (MIT), the CUDA libraries loaded at run time; keep wikitext-103 | |
| `docs/records/*` | keep as written | records are history and are never rewritten |
| `data/model`, `data/words`, `data/results/controllable-subspaces` | local, git-ignored; the author may delete them | SYS-4 |
| `examples/plugins/` (Python admin plugins) | keep | not lab code |

## 8. Specification changes for the author to approve

The lead applies these after approval. Old text is quoted, new text follows.

### 8.1 `docs/specification/requirements.md`

Replace the system description line with:

> `lotse` (`ballast` until 2026-12-31, `llm-research` until 2026-12-30) holds Lotse: collateral-aware training
> modules in Python and their training backends, MS-SWIFT, TRL and the Lotse engine in Rust, for one person on one
> machine.

Replace GEN-1 and GEN-3:

> - [ ] **GEN-1** `src/` holds the Lotse engine (Rust), `kernels/` and `cpp/` its CUDA and C++ sources,
>   `python-package/src/lotse/` the modules, the launcher and the backend bridges.
> - [ ] **GEN-3** The default build is the engine's CPU reference and its tests; the `cuda` feature builds the
>   engine; training runs on an NVIDIA GPU.

Mark section 4 closed: rename it "4. Controllable parameter subspaces (closed 2026-12-31)" and add under the heading:

> The study is closed; its code was removed after commit `9ff052b`. CSS-1 to CSS-4 are retired; their ids are not
> reused.

Add a section:

> ## 5. Training backends
>
> - [ ] **BKD-1** A training runs on one of three backends: `swift` (MS-SWIFT, the default), `trl` (TRL 1.x,
>   optional) and `lotse` (the Lotse engine).
> - [ ] **BKD-2** `manifest.py` is the single source of slots, modules and backends; each module names the
>   backends it runs on, and a run that combines a module with a backend it does not list is refused before it
>   starts, with the reason.
> - [ ] **BKD-3** Every backend writes checkpoint folders that loaf and Luntu read as MS-SWIFT's: `args.json` with
>   MS-SWIFT's field names and the backend's name, `trainer_state.json`, and a PEFT adapter or full weights.
> - [ ] **BKD-4** A backend refuses an MS-SWIFT argument that it does not implement, by name.
> - [ ] **BKD-5** The engine runs inside `loaf/swift` without rebuilding the image; the TRL backend has its own
>   pinned image.
> - [ ] **BKD-6** The engine becomes a default only after the equivalence test of [Verification](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/docs/proposals/testing.md)
>   passes against plain MS-SWIFT and the author approves the switch.
> - [ ] **BKD-7** The engine's speed and peak memory on the triage settings are measured and recorded for every
>   change to its kernels or memory plan.

### 8.2 `docs/specification/development.md`

In the development style rules, "shared code in `src/shared` …" was already replaced by a pointer to the role rules
(agent dispatch, 2026-12-31); add:

> + engine code in `src/`, CUDA kernels in `kernels/`, Python in `python-package/src/lotse/`; one backend's
>   specifics stay in its shim
> + a speed claim names its benchmark, settings and result file

Add to "Experiments":

> + Every result names its backend. Results of two backends are compared only after the equivalence test between
>   them has passed.

### 8.3 `docs/specification/testing.md`

Replace "Run the fast suite" to "Checks with the real model" with:

> ## Run the fast suites
>
> ```bash
> cargo test --release          # the engine's CPU reference and its gradients
> sh scripts/test-python.sh     # Lotse's Python tests; --swift adds the end-to-end runs per backend
> ```
>
> GPU checks need `bash scripts/fetch_cuda.sh` and `source scripts/env.sh`:
> `cargo test --release --features cuda`, `lotse-engine check grad|logits`, `lotse-engine bench layer|step`.
>
> ## Equivalence of two backends
>
> Plain run on the triage settings, `logging_steps 1`, the same initial adapter and the same recorded batches:
> E1 (dropout 0, one seed: loss per step, gradient norm, final adapter, evaluation measures), E2 (dropout 0.05,
> three seeds: the seed band), S1 (seconds per step, peak memory, wall time of a run), C1 (loaf's checkpoint scan,
> `swift export`, PEFT loading). The bounds are those of
> [the backend plan](lotse-backend.md#5-the-equivalence-and-speed-tests).

### 8.4 `AGENTS.md`

The sections "Agent delegation" and "Role rules" were rewritten on 2026-12-31 at the author's request
([agent dispatch](agent-dispatch.md)); of the text below only the first paragraph is still to apply, and the role-rule
lines are kept for reference.

First paragraph:

> This checkout holds Lotse: collateral-aware training modules for the training backends of Luntu and `loaf` in
> Local AI Ferry: MS-SWIFT (default), TRL (optional) and the Lotse engine, a Rust and CUDA training engine
> (`lotse-engine`). The subspace study that started the project is closed (`docs/proposals/done`).

Role rules, replacing the lines that name `lotse-lab`, `src/shared`, the method document and the lab entry points:

> Fast tests: `cargo test --release` and `sh scripts/test-python.sh`. The GPU build needs `source scripts/env.sh`
> first; the engine for the images is built with `bash scripts/build-engine.sh` into `data/engine/`. Never start a
> second GPU run or a second `cargo` build while one is active.
> Where a role prompt names an architecture or research document, read [architecture](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/docs/proposals/docs/architecture.md) and
> [the backend plan](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/docs/proposals/docs/proposals/lotse-backend.md).
>
> - **developer**: … Engine code in `src/`, kernels in `kernels/`, Python in `python-package/src/lotse/`. Keep the
>   CPU reference and the CUDA path consistent, seeds explicit, MS-SWIFT's checkpoint layout intact. CLI options are
>   documented in `docs/cli-help.md`.
> - **verification**: … Baseline `cargo test --release` and `sh scripts/test-python.sh`; GPU checks
>   `bash scripts/fetch_cuda.sh`; model checks `bash scripts/fetch_models.sh` and `bash scripts/fetch_reference.sh`.
> - **explorer**: entry points `python-package/src/lotse/cli.py`, `worker.py`, `backends.py`, `api.py`, `shims/`,
>   `engine_backend.py`, `src/lib.rs`, `src/model/qwen3.rs`. Flag context splits, seeds, numerical precision,
>   recorded results, backend differences, CPU/CUDA.
> - **researcher**: pin model revisions, data sets, crate, CUDA, wheel and image versions.

### 8.5 `README.md` (for the documentation agent)

Tagline: "Training modules that keep a model steady while it takes on new knowledge, and the training backends
that run them: MS-SWIFT, TRL and Lotse's own engine." Quick start: the three backends (`--backend swift|trl|lotse`)
and `bash scripts/build-engine.sh`; the "lotse-lab" quick start and the subspace results section go (one line links
the done proposal); the layout and documentation tables follow section 7.

## 9. Risks

| Risk | Weight | Mitigation |
| --- | --- | --- |
| A hand-derived backward is wrong in a corner (masked labels, row ends in a packed batch, GQA head sharing, tied head) | high | finite differences on the CPU reference, PyTorch autograd on the real model, E1 before any result counts |
| The engine is fast only on the triage shape | medium | S1 also at max_length 2048 batch 4 and on 4B once M5 starts; bucket plans are by token count, not by fixed shape |
| cuDNN's ragged backward on sm_89 is missing or slow in 9.24 | medium | checked in M2; fallback: vendor FlashAttention-2's head-dim-128 kernels (BSD-3) |
| cuBLASLt or cuDNN do not load from the image's wheels | medium | checked in M1; fallback: `LD_LIBRARY_PATH` to the wheel folders, set by the launcher |
| Maintenance: one author and agents own CUDA code | medium | one model family, one tuner first; the CPU reference and the benches stay in CI; MS-SWIFT stays the default |
| MS-SWIFT's template code is not a promised API | medium | pinned with the image; one call site in `engine_backend.py` |
| TRL ships about three releases a month | low | pinned in the image's lock; upgrades only with T2 rerun |
| FP8 changes results silently | medium | research option only, judged by the triage measures before it is offered |
| The speed estimate (section 3.3) is off by 2× | medium | M1's profile and layer bench measure before the engine is built further (G1) |

## 10. Open questions for the author

1. **Default switch.** Should the engine become the default for pt and sft LoRA on one GPU as soon as E1, S1 and C1
   pass? Default if unanswered: no; it stays opt-in until you decide at M6.
2. **TRL image ownership.** Should `lotse/trl` live in this repository (built locally, not offered by Luntu until a
   ferry proposal adopts it)? Default: yes.
3. **FP8 base.** May `lora-fp8` exist as a research option of the engine, judged like a module? Default: yes,
   never offered in Luntu before it passes.
4. **Names.** The crate `lotse-lab` becomes `lotse-engine` and the Python module `lotse_engine`. Default: yes.
5. **"vllm" in your request.** Did you mean vLLM, the inference engine (then its shim is the generation and scoring
   side of section 3.5.4), or MS-SWIFT? Default: vLLM as a generation shim, lowest priority; MS-SWIFT keeps its shim
   in any case.

## 11. Verified and assumed, in short

- **Verified:** every number in sections 1.1 and 1.2 (run folders); the ferry's checkpoint fields (section 3.4);
  the image's pins and base; the crate, wheel and repository facts of section 3.2 with their links; cuDNN's Ada
  backward support; the last lab commit `9ff052b`.
- **Derived:** the shares of a run, the adapters' cost, FLOP and memory per step, the padding share (from logged
  length statistics, assuming normal lengths).
- **Assumed:** the card's bf16 peak and the efficiency at these shapes; the 0.14 s step; PEFT's float32 adapter
  casting as the cause of the adapters' cost; libraries loading from the wheels; MS-SWIFT's internals deriving from
  `transformers.Trainer`; TRL 1.21's argument names; `swift export` needing nothing from the trainer; M5's 34 s being
  the bisection. M1 checks the ones the plan depends on first.
