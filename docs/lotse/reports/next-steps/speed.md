# Training speed on the RTX 4070 Ti SUPER: what to do next

Research date: 2026-12-31. No code was changed, nothing was run on the GPU, nothing was committed. Question: how to
cut the wall-clock time to a given quality (not only s/step) for LoRA r16 all-linear on Qwen3-0.6B-Base,
max_length 256, batch 16, on one RTX 4070 Ti SUPER 16 GB (sm_89) under WSL2 with 11 GiB RAM, inside MS-SWIFT 4.6.2.

## How to read this

- Ratings as in the [evidence report](../evidence.md): **strong** (replicated or widely adopted with measured
  results), **medium** (peer-reviewed or well-established lineage, this claim not replicated), **weak** (single
  preprint, vendor claim or our own estimate), **contradicted**. The rating is for the claim *on this setup*.
- **V** = verified (link, or V local: a file in this checkout); **D** = derived by me from verified numbers, the
  calculation is given; **A** = assumed, an estimate to check. Every expected gain below is A unless marked.
- Pins (V local, `docs/reports/backend-native.md`): torch 2.14.0+cu130, triton 3.8.0, transformers 5.26.0,
  peft 0.22.0, ms-swift 4.6.2 in `loaf/swift`; no `flash-attn`, no `liger-kernel`, no `torchao` in the image.
- Effort: XS under an hour, S up to a day, M a few days, L weeks. Most sources were read as pages or abstracts,
  not full papers.

## Ranked shortlist

The baseline is today's plain: lean-loss, checkpointing off, 0.53 s/step mean over 15 C1 runs (V local).

| # | Step | Expected gain here | Effort | Evidence | Numerics |
| --- | --- | --- | --- | --- | --- |
| 1 | **Evaluate in one resident process per experiment** (base model loaded once, start-model terms once, α-scaled adapters in memory) | C1-type round −25 to −30 % wall-clock; s/step unchanged | S | strong (own timing) | none: same arithmetic |
| 2 | **Turn off PEFT's float32 input cast** (`peft.helpers.disable_input_dtype_casting`) | −5 to −8 % s/step, −1.5 to −2 GiB | XS | medium (own profile) | none expected (lossless round trip under autocast) |
| 3 | **`torch.compile` of the model** (inductor; padded lengths rounded to 32; persistent cache), then `reduce-overhead` (CUDA graphs) | −25 to −45 % s/step | S–M | weak for this setup | small (bf16 rounding order); E1 check |
| 4 | **Liger RMSNorm, RoPE, SwiGLU** (not its loss; lean stays) | −8 to −15 % alone, 0–2 % on top of 3 | XS | medium | small; E1 check |
| 5 | **Padding-free batches of the same 16 rows** (flattened, varlen attention) | −10 to −20 % s/step, −2 GiB | M | medium | none in principle; contamination test |
| 6 | **`lora_dropout 0`** | −5 to −9 % s/step, −2 GiB more | XS | weak (on quality) | changes the math: speed-trade rule |
| 7 | **Batch 32 at a retuned rate**, using the memory freed by 2, 5, 6 | −20 to −35 % per epoch | S (runs only) | weak | changes the math: speed-trade rule |
| 8 | **Engine: re-baseline S1 against 2–5 before M3**; then CUDA graphs, padding-free, no recompute; multi-adapter sweeps | engine ≈ 0.15–0.20 s vs ≈ 0.25–0.33 s fast PyTorch; sweeps 1.5–2.5× | L | weak | E1/E2 as planned |

Combined (D, from the A's above): 2 + 3 + 5 bring the step from 0.53 s to about 0.25–0.33 s (1.6–2.1×). With 1, a
C1-type round falls from 165 min to about 85–100 min. Item 0, before all of these: profile the *lean* step and fix
the measurement protocol (section 5). The one profile we have (648 ms) ran with checkpointing and full logits.

## Where the time goes today (the facts the ranking rests on)

**One step** (V local `data/bench/m1/swift-profile.json`, triage-1 settings, checkpointing on, plain loss): 648 ms
unprofiled, of which the GPU is busy 393 ms and idle 255 ms (**39 % host gaps**). Kernel time per step: base GEMMs
103.5 ms, LoRA path 103.4 ms (casts 34.1, dropout 25.1, small GEMMs 23.9, elementwise 20.3), norms and
elementwise 89.6, logits and loss 65.5, attention 26.2, optimizer 0.66, other 4.5.

Read from the kernel names (V local, same file):

- The LoRA dropout runs as `fused_dropout_kernel_vec<float, …>` and is followed by `bfloat16_copy` kernels, the
  scale and the add run in bf16. So PEFT casts the bf16 input to float32, drops out in float32, and autocast casts it
  back to bf16 for the GEMM. The float32 trip does no arithmetic work (item 2).
- Attention runs PyTorch's memory-efficient CUTLASS kernels (`fmha_cutlassF/B … sm80`), not FlashAttention,
  because a padding mask is passed. Attention is only 4 % of the step, so the kernel choice matters only for
  padding-free batching (item 5).
- Base GEMMs: ≈ 3 250 padded tokens × 0.88 GFLOP × 3 passes (forward, recompute, input gradient) ≈ 8.6 TFLOP in
  103 ms ≈ **80 TFLOP/s**. The head: 2 × 1.0 TFLOP in 22.7 ms ≈ 89 TFLOP/s (D). The bf16 peak with float32
  accumulation is ≈ 88 TFLOP/s (A, proposal section 1.1). **The dense GEMMs already run near peak.** All of the
  gain is in the other ≈ 80 % of the step, and FP8 is the only lever on the GEMMs themselves.
- Optimizer: `adamw_torch_fused` is already in use (V local `args.json`), 0.1 % of the step. Nothing to gain.

**The lean step** (0.50–0.53 s, 10.2 GiB, V local C1) has not been profiled. Without recomputation the kernel time
would be about 0.26–0.28 s (D: the profile minus one forward). So **about half of today's step is host
overhead**: Python, PEFT module dispatch, autograd and launches. NVIDIA describes WSL2 as close to native for long
kernels, and as clearly slower for many short ones, because every submission crosses VMBUS
([NVIDIA blog, 2021](https://developer.nvidia.com/blog/leveling-up-cuda-performance-on-wsl2-with-new-enhancements),
V). Each layer runs about 7 adapters × 6–7 small kernels forward, and about twice that backward.

**One experiment round** (V local `data/runs/c1`, mtimes and `result.json`): C1 took 165 min for 45 trainings and
186 evaluations (45 after training, 141 evaluation-only for the α-scaled envelope):

| Part | Per item | Total | Share |
| --- | --- | --- | --- |
| Training loops | 99.1 ± 7.2 s (n = 15 plain) | ≈ 75 min | 45 % |
| Evaluations | 19.0 s mean | ≈ 59 min | 36 % |
| MS-SWIFT start-up | 16.5 s | ≈ 12 min | 7 % |
| Rest (Lotse before/after, statistics, gaps) | | ≈ 19 min | 12 % |

A faster s/step attacks less than half of the experiment wall-clock. Evaluation is the second-largest block, and
its GPU work is small: 40 000 KL tokens and 2 × 600 answer rows on a 0.6B model are a few seconds (D).
`evaluate.py` loads the model in a fresh process, tokenises 4 000 reference rows and recomputes the start model's
losses on every call (V local `python-package/src/lotse/evaluate.py:138-178`).

## 1. Kernel and framework level

**torch.compile** (item 3). It is what HF documents for training: `TrainingArguments(torch_compile=True,
torch_compile_mode=…)` compiles forward and backward; `reduce-overhead` adds CUDA graphs "at the cost of some extra
memory" ([transformers 5.17 docs](https://huggingface.co/docs/transformers/v5.17.0/torch_compile), V). MS-SWIFT
already passes the field (`torch_compile: false` in our `args.json`, V local). PEFT lists LoRA training with
`Trainer` as working, and warns of graph breaks and of wrong output without an error
([PEFT docs](https://huggingface.co/docs/peft/developer_guides/torch_compile), V).

- Evidence: +36 % over eager for Llama-3.2-1B full fine-tuning on A100, mostly from a larger batch
  ([PyTorch blog, 2025](https://pytorch.org/blog/peak-performance-minimized-memory/), V). Diffusion transformers
  get about 1.5× ([PyTorch devlog](https://pytorch.org/blog/torch-compile-and-diffusers-a-hands-on-guide-to-peak-performance/)).
  No LoRA-on-Ada number was found. Our step is more host-bound than those workloads, so a larger gain is plausible:
  compile fuses PEFT's cast, dropout, scale and add, and the norms, RoPE and SwiGLU elementwise ops (≈ 30 % of GPU
  time) into a few kernels each.
- Risks: lean-loss's head bypass and Lotse's hooks may break the graph; the padded length changes every batch
  (83–214 tokens, V local `logging.jsonl`), so recompiles happen. Round lengths up to a multiple of 32 (≤ 8 shapes)
  or use `dynamic=True`. Cold compilation costs tens of seconds per shape (A). The on-disk inductor and AOTAutograd
  caches are on by default under `/tmp/torchinductor_<user>`
  ([caching tutorial](https://docs.pytorch.org/tutorials/recipes/torch_compile_caching_tutorial.html), V). In a
  `--rm` container they are lost, so mount `TORCHINDUCTOR_CACHE_DIR` on the host, or each run pays the compile again.
  Regional compilation (one decoder layer, reused 28 times) cuts compile time sharply
  ([recipe](https://pytorch.org/tutorials/recipes/regional_compilation.html), V).
- CUDA graphs: Megatron reports 16–24 % from graphs on launch-bound steps and warns that the gain depends on how
  launch-bound a step is, needs static shapes, and keeps memory pools per shape
  ([Megatron-Bridge docs](https://docs.nvidia.com/nemo/megatron-bridge/nightly/training/cuda-graphs.html), V). On
  WSL2 with 39–50 % host gaps this is the right regime (A). Graphs cannot contain host syncs. The profile shows
  device-to-host copies every step (V local), so per-step `.item()` calls must go first.
- Verify: same seed, `lora_dropout 0`, 57 steps, loss per step within E1's bounds
  ([backend proposal §5](../../proposals/lotse-backend.md)); steady-state s/step from step 10; compile time apart.

**Liger-Kernel** (item 4). BSD-2, 0.8.7. `apply_liger_kernel_to_qwen3` patches RoPE, RMSNorm, SwiGLU, CE and
fused linear CE ([README](https://github.com/linkedin/Liger-Kernel), V). It has **no LoRA kernel** (V, README).
Its claim is +20 % throughput and −60 % memory on 8B with FSDP on A100s; with compile it adds only 1–2 %
([PyTorch blog](https://pytorch.org/blog/peak-performance-minimized-memory/), V). The memory gain comes mostly from
the fused loss, which lean-loss already gives us. Use `liger_kernel_config={"rope": True, "rms_norm": True,
"swiglu": True, "cross_entropy": False, "fused_linear_cross_entropy": False}`
([transformers kernels docs](https://huggingface.co/docs/transformers/v5.17.0/kernels), V), or call the patch from
a Lotse pre-hook. It is pure Python plus triton, so it can be mounted like Lotse (A: import with triton 3.8). It is
the **fallback if compile breaks**. Combine the two only if measured.

**Cut Cross-Entropy, fused linear CE.** CCE: ICLR 2025 oral, memory 24 GB → 1 MB on Gemma 2 2B "without
sacrificing training speed" ([2411.09009](https://arxiv.org/abs/2411.09009), abstract). We already have the memory
effect in `lean.py` (V local). Two cheap speed edits remain in `lean.py`:

- skip the ≈ 30 % padded and `-100` positions before the head GEMM (it computes logits for all of them today);
- compute the head gradient in the forward pass, as Liger does, instead of recomputing each chunk.

Head and loss are ≈ 45–65 ms of the step, so expect −2 to −4 %. **Rating: medium. Low priority.**

**FlashAttention on Ada.** FA2 supports Ada; FA3 is Hopper-only; FA4 targets Hopper and Blackwell
([FlashAttention README](https://github.com/Dao-AILab/flash-attention), V). Attention is 4 % of the step, so FA2
only matters as the varlen path for padding-free batching. **FA3/FA4: not applicable.**

**Padding-free batches** (item 5). Flatten the same 16 rows per step, with boundaries from
`DataCollatorWithFlattening(return_flash_attn_kwargs=True)`
([transformers docs](https://huggingface.co/docs/transformers/main/padding_free), V). This keeps the optimisation
identical: same rows and same number of steps. HF and IBM measured about 2× (FLAN) and 1.4× (OrcaMath) at equal
steps, with identical validation loss
([HF blog, 2024](https://huggingface.co/blog/packing-with-FA2), V). Unsloth claims 1.1–2× for padding-free alone,
loss and gradient-norm curves unchanged
([Unsloth blog](https://unsloth.ai/docs/blog/3x-faster-training-packing), V, vendor). Here 29 % of the tokens are
padding (D: 142 ± 41 tokens, max 214, padded to the longest of 16). The host-bound half does not shrink, so expect
10–20 % (A).

- The catch: only FlashAttention kernels take the varlen path, and other kernels "quietly treat the whole batch as
  one sequence" with no error (same docs, V). MS-SWIFT's `--padding_free` requires `--attn_impl flash_attn`
  ([MS-SWIFT 4.4 arguments](https://swift.readthedocs.io/en/v4.4/Instruction/Command-line-parameters.html), V), and
  the image has no `flash-attn`.
- Ways in: (a) the hub kernel `kernels-community/flash-attn2` through the `kernels` library (image change, needs
  network once); (b) register a Lotse attention function with transformers' attention interface that calls
  `torch.nn.attention.varlen.varlen_attn` (in torch 2.16 docs, cuDNN or Flash backend;
  [docs](https://docs.pytorch.org/docs/2.16/nn.attention.varlen.html), V; availability in 2.14 and backward on sm_89
  A).
- Verify: the contamination test of the native-loop report (one row's loss must not change when the other rows of
  its batch change), then E1.
- **`packing` (several rows per sequence) is a different thing:** it changes the rows per step and the step count,
  so it is item 7's kind of change, not item 5's.

**Fused LoRA kernels.** Unsloth's `fast_lora` (LoRA_MLP, LoRA_QKV with a hand-written backward) exists but works
only inside Unsloth's model rewrite. Unsloth mixes Apache-2.0 with AGPL-3.0 files and patches TRL
([backend survey](../backend-survey.md), V). IBM's `fms-acceleration` extracted it for HF but lists no Qwen
([repo](https://github.com/foundation-model-stack/fms-acceleration/tree/main/plugins/fused-ops-and-kernels), V).
PEFT offers no fused LoRA path (V, docs). RunLoRA reports up to 28 % from choosing the order of the LoRA matmuls
([2312.03415](https://arxiv.org/abs/2312.03415), preprint). LoRAFusion fuses memory-bound LoRA ops for 1.27×
kernel speed ([EuroSys 2026, 2510.00206](https://arxiv.org/abs/2510.00206), abstract). Our own M1 layer is 2.49×
faster than PEFT (V local). **Rating: medium for the idea; nothing to adopt.** See section 4 for the option of
porting M1's stacked layer to a `torch.autograd.Function`.

**FP8 or INT8 base weights on Ada.** The base GEMMs are ≈ 13 % of the lean step (D: ≈ 70 ms without recompute).
Twice the tensor rate would save at most ≈ 35 ms, minus the cost of quantising activations and gradients, and it is
not the same arithmetic as bf16 LoRA. torchao float8 is built and benchmarked for H100, MI300X and B200, and needs
compile for its gains ([torchao 0.18 docs](https://docs.pytorch.org/ao/0.18/workflows/training.html), V). INT8
training is a prototype (same page). **Not for 0.6B. Rating: weak.** It is right only as the engine's M5 research
option for 4B and 8B.

**QLoRA (NF4).** It dequantises every block in every pass. Reported at 0.7–0.8× of LoRA throughput, NeMo says
50–200 % slower (search summaries, weak). Use it only to fit 8B.

## 2. System level

- **Fixed costs per run** (item 1). Evaluation is 19 s per call and 36 % of C1. In one process per experiment:
  - load the base once and attach each adapter with `load_adapter`/`set_adapter`;
  - make the α-scaled envelope points by scaling `lora_B` in memory, not by writing adapter folders;
  - compute the start model's answer losses and the tokenised reference once per experiment (H6 in the triage
    plan, marked optional there).

  Expected 19 s → 3–5 s per evaluation (A; the engine plan's M2 targets ≤ 5 s, but Python reaches it without the
  engine). Start-up (16.5 s) is mostly imports and MS-SWIFT's set-up. `cached_dataset` and a measured
  `python -X importtime` decide whether it is worth more.
- **PEFT's own overhead** (items 2, 6). Two casts plus a float32 dropout per adapter under autocast (V local
  profile). With casting off, each adapter's saved input is bf16 instead of float32. That saves about
  3 250 tokens × 28 layers × 40 KB / 2 ≈ 1.8 GB (D, assuming one saved copy per adapter). `lora_dropout 0` makes
  PEFT use an identity, so q/k/v and gate/up share one saved input and the dropout masks go: about 2–3 GB more (D).
  The PEFT layer bench gives 5.89 ms with dropout 0.05 and 5.34 ms with 0 (V local `peft-layer.json`, −9 %).
  Dropout's quality effect on short LLM runs is unsettled. One small preprint argues it does not regularise short
  runs ([ALLoRA, 2410.09692](https://arxiv.org/abs/2410.09692)), others find gains
  ([2404.09610](https://arxiv.org/abs/2404.09610)). So measure it.
- **Host syncs and data loading.** `dataloader_num_workers 0` (V local `args.json`) collates on the training thread,
  and the profile shows device-to-host copies each step. Each sync stalls the queue, and graphs cannot contain one.
  Find them with the profiler (`cudaStreamSynchronize`, `aten::item`), then move collation to one persistent
  worker. Gain small alone (A), needed for item 3.
- **WSL2:**
  - Hardware-accelerated GPU scheduling should be on in Windows; NVIDIA "strongly recommend[s]" it for WSL2
    ([NVIDIA blog](https://developer.nvidia.com/blog/leveling-up-cuda-performance-on-wsl2-with-new-enhancements)).
    Check it once; the gain is unknown.
  - Pinned memory is capped and managed memory unsupported ([CUDA on WSL guide](https://docs.nvidia.com/cuda/wsl-user-guide/index.html), V).
  - Usable VRAM is ≈ 14.7 GiB, not 16: plain without checkpointing ran out at 14.69 GiB (V local, backend proposal
    §1.1).
  - On Windows the driver can spill into shared system memory and run about 3× slower instead of failing
    ([PyTorch forum](https://discuss.pytorch.org/t/documented-fix-slow-execution-pytorch-using-gpu-shared-memory/218909)).
    Whether "Prefer No Sysmem Fallback" governs WSL2 is unverified. Near the limit, watch for silent slowdowns.
  - `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` reduces fragmentation (A: works under WSL2).
- **CPU contention.** A host-bound step slows down when the 8 cores are busy. C1's plain loops have two outliers
  (+12 %, +20 %; V local), and `AGENTS.md` allows a cargo build beside a training below 4B. Keep CPU-heavy jobs away
  from speed measurements.
- **Two trainings side by side.** They hide each other's host gaps, but 11 GiB RAM broke this before: 1.48 → 0.22
  it/s under memory pressure (V local development record). Not without a RAM budget per process.
- **Memory headroom for a larger batch** (item 7). Lean is at 10.2 GiB with batch 16. Items 2, 5 and 6 free about
  4–6 GB (D, A), enough for batch 32 without checkpointing (A). Checkpointing back on also works, but it adds
  recompute and launches.

## 3. Algorithmic level

- **Identical-math changes first.** Items 1–5 do not change what is learned, so the time to equal Δg falls by the
  s/step ratio. Everything below changes the optimisation and must pass the triage's speed rule: time ratio
  ≤ 0.85 and the lower 95 % bound of paired Δg ≥ −0.10, 3 seeds × 3 rates (`method-triage.md`, V local).
- **Learning rate and length.** Own data, seed 1, R1 still running (V local `result.json`):
  - 1 epoch of cosine reaches cloze 2.84 / 3.03 / 3.14 at 1e-4 / 2e-4 / 4e-4, with KL 1.49 / 2.47 / 2.58;
  - 2 epochs at a constant 1e-4 reach cloze 3.11 at KL 1.49.

  Higher rates buy cloze per second, but a longer, lower-rate run may sit above the 1-epoch frontier. "Fastest to
  equal Δg" is then not the shortest run. Decide with R1's full result, not with these points. **Rating: own,
  preliminary.** LoRA's best rate is about 10× full fine-tuning's, about 15× for runs under ~100 steps
  ([LoRA Without Regret](https://thinkingmachines.ai/blog/lora/), V; anecdotal for short runs).
- **Batch size** (item 7). LoRA "pays a larger penalty for increased batch size" than full fine-tuning (same blog,
  V; penalty not quantified). Batch 32 halves the steps, and a host-bound step grows less than linearly with the
  batch (A). **Rating: weak.** Run batch 32 at two rates around √2× today's best, against plain at 16.
- **One run, several durations.** A constant rate with a short cool-down "scales predictably and reliably similar
  to cosine" and makes runs reusable for several lengths
  ([Hägele et al., NeurIPS 2024](https://arxiv.org/abs/2405.18392), abstract; pre-training). With in-process
  evaluation every N steps, one run gives the whole Δg-versus-time curve. **Rating: medium in pre-training,
  untested for LoRA CPT.** A good measurement tool, not a default.
- **Early stopping.** It needs mid-run evaluation (item 1) and a non-cosine schedule. With cosine, a stopped run is
  not a shorter run. Weak until the curve above exists.
- **Fewer tokens.** The corpus injects facts and every row carries some, so selection mainly drops facts. Score-based
  selection often fails to beat random ([evidence report](../evidence.md)). Skipping already-learned rows in a
  second epoch (RHO-LOSS lineage) is weak here. Not recommended.
- **LoRA-specific.**
  - Adapters on the MLP only: attention adapters "show no additional benefits beyond applying it to the MLPs"
    ([LoRA Without Regret](https://thinkingmachines.ai/blog/lora/), V). It removes 4 of 7 adapters, so −15 to −25 %
    s/step (A, scaled from the adapter share in backend proposal §1.1). **Rating: medium.** It is a baseline
    change, for the author, through the speed rule.
  - Caching frozen-layer outputs: impossible with adapters in every layer and one epoch (already dropped in
    `method-triage.md`).
  - Layer skipping changes the model: weak, not recommended.

## 4. The Rust engine: speed per effort

The engine's case was built against 0.68 s with checkpointing (S1: ≤ 0.20 s, "≥ 3.4×",
[backend proposal §5](../../proposals/lotse-backend.md)). Against a fast PyTorch path (items 2–5) at an estimated
0.25–0.33 s, the margin is about 1.3–2× per step (A). M3 (the hand-derived backward) costs weeks. Per step the
engine still has the best ceiling: no autograd, stacked GEMMs, ragged attention and graphs all at once. The GEMM
floor is ≈ 0.10 s at 2 276 real tokens (D: section "Where the time goes", GEMMs near peak).

| Engine part | Speed per effort here | Note |
| --- | --- | --- |
| CUDA graphs per token bucket (plan #9) | **high**, raise it | the plan estimated 5–8 % from 3 µs launches; measured host gaps are 39–50 % on WSL2 |
| Padding-free with cuDNN ragged attention (#3) | high | −29 % tokens; same math |
| No recompute at 0.6B (#4) | high, cheap | 2.5 GB of activations fit (plan, D) |
| Stacked LoRA GEMM (#1) | done (M1: 2.49×) | could also be ported as a `torch.autograd.Function` into the MS-SWIFT path: −10 to −15 % there (A), M effort; worth it only if compile does not fuse enough |
| Multi-adapter batching (K runs of a sweep in one step over the shared frozen base) | high for experiments | sweeps 1.5–2.5× (A); LoRAFusion 1.29–1.47× over mLoRA and Megatron on multi-job ([EuroSys 2026](https://arxiv.org/abs/2510.00206)); PLoRA claims up to 12.8× ([2508.02932](https://arxiv.org/abs/2508.02932), preprint); natural with the stacked GEMM, hard in PEFT |
| Fused RMSNorm, RoPE, SwiGLU (#7) | medium | 5–10 %; in Python, Liger already has them: do not write Triton versions |
| Fused chunked CE (#5) | low | lean-loss and Liger already have it |
| Evaluation on the engine (M2, #8) | low now | item 1 gets most of it in Python |
| FP8 base (#10), NF4 (#11) | none at 0.6B | for 4B and 8B only |

**Do not rebuild** what exists for the Python path: Liger's norm, RoPE and SwiGLU kernels, the fused linear CE
(lean or Liger), transformers' padding-free collator, fused AdamW. Unsloth is the speed yardstick, not a
dependency: licence mix and model rewrite ([survey](../backend-survey.md)). One Unsloth run of plain on corpus-v2 in
its own container gives an outside "achievable" s/step. Its own benchmark claims are disputed
([Chronicals, 2601.02609](https://arxiv.org/abs/2601.02609), preprint: an Unsloth run with zero gradient norms).

**Proposed gate (for the author):** build items 2–5 first (days), measure, and let M3 go on only if the projected
engine step is ≥ 1.5× faster than that path, or if multi-adapter sweeps or the 4B/8B memory plan are wanted.

## 5. Measuring speed fairly

- **Steady state, not MS-SWIFT's average.** `train_speed(s/it)` in `logging.jsonl` is a running mean from step 1:
  2.18 s at step 1, 0.50 at step 188 (V local). `time_seconds_per_step` is loop/steps, warm-up included. Record a
  per-step timestamp after a CUDA sync on logging steps only. Report the median s/step over steps ≥ 10, and
  separately start-up, compile and warm-up, evaluation, and real tokens per second (labels ≠ −100).
- **Variance.** C1 plain loop: 99.1 ± 7.2 s, CV 7 %, n = 15, outliers +12 % and +20 % (V local). A 5 % claim needs
  ≥ 3 paired, interleaved (ABAB) runs under the GPU lock, on a quiet machine. Log GPU clock and temperature
  (`nvidia-smi --query-gpu=clocks.sm,temperature.gpu -lms 500`).
- **Time to equal quality.** Identical-math changes: E1 (step losses within 0.01 nats mean, 0.03 max) plus the s/step
  ratio. Math-changing ones: the speed rule above, on wall-clock to the end of training. Report the time to reach
  plain's Δg = 0 frontier, not s/step alone.
- **Program metric.** The wall-clock of a reference round: C1's 45 trainings and 186 evaluations, 165 min today.
  It is the number item 1 moves and s/step does not.
- **First probes (one short GPU job each, in the lead's queue):**
  - torch.profiler on the lean step: kernel count, host gaps, syncs;
  - `bench.py`'s PEFT layer in four variants: as is, casting off, dropout 0, compiled;
  - the same layer as M1's engine layer: one table decides how far the PyTorch path can go.

## Not worth it here

| Idea | Why |
| --- | --- |
| FA3, FA4 | Hopper and Blackwell only |
| FP8 or INT8 base at 0.6B | GEMMs ≈ 13 % of the step and already near peak; prototype or H100-tuned tools; changes numerics |
| QLoRA for 0.6B | slower than bf16 LoRA; memory is not the limit |
| Optimizer fusion | already fused, 0.1 % of the step |
| Unsloth as a backend | licence mix, rewrites forwards, patches TRL (survey) |
| Data selection, token selection | fact-injection corpus; contradicted or weak as a class (evidence report) |
| Frozen-layer caching, layer skipping | no frozen prefix with all-linear; changes the model |
| Two trainings side by side | 11 GiB RAM; measured collapse to 0.22 it/s |

## Decisions needed

1. **Items 1–5 as engineering work** (identical math, no specification change). Default: yes, in the order 0, 1,
   2, 3 (4 as its fallback), 5.
2. **`lora_dropout 0` and batch 32** change plain itself: an author decision after the speed rule.
3. **Engine gate**: re-baseline S1 against the fast PyTorch path before M3 (section 4).
4. **Windows settings**: confirm hardware-accelerated GPU scheduling, and check whether the sysmem-fallback setting
   applies to WSL2.

Open checks (A above): `disable_input_dtype_casting` in PEFT 0.22 under MS-SWIFT's autocast; Liger importing with
triton 3.8 from a read-only mount; `varlen_attn` in torch 2.14 with a backward on sm_89; MS-SWIFT's
`torch_compile` working with lean-loss's head bypass; compile time per shape with a warm cache; the memory freed by
items 2 and 6.
