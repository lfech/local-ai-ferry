# A Lotse-native training loop: building blocks, sketch and recommendation

Research date: 2026-12-31. No code was changed and nothing was run.
Scope: whether Lotse should own its training loop, built from stable libraries, instead of plugging into a host
trainer. The survey of complete frameworks (Unsloth, Axolotl, LLaMA-Factory, TRL, torchtune, torchtitan, Oumi, NeMo,
ms-swift) is a separate report and is not repeated here.

## How to read this

- **verified**: checked on the linked page on 2026-12-31; the date in brackets is the release or page date.
- **verified (local)**: read in this checkout or in `/prj/loaf`.
- **assumed**: plausible, not checked. Each one is a check to do before building.

Versions and dates of releases come from the PyPI JSON API (`https://pypi.org/pypi/<name>/json`), stars and last
push from the GitHub API, both read on 2026-12-31. Stars measure attention, not quality.

## The problem in one paragraph

Lotse's slots are the steps of a training loop, but the loop belongs to MS-SWIFT. Lotse reaches it through three
extension points: the optimizer map, a `TrainerCallback`, and the loss map
([swift_bridge.py](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/python-package/src/lotse/swift_bridge.py), verified (local)). Modules that need more than
those points fight the host: lean-loss replaces the head's forward and switches gradient checkpointing off
([lean_loss.py](../../../python-package/src/loaf/data/lotse/lotse/modules/lean_loss.py), verified (local)), step-search needs extra loss
evaluations per step (M13, [proposal](../proposals/collateral-aware-training.md), verified (local)), settle-stop
freezes matrices in the middle of a run, replay changes what a batch holds. In an own loop each of these is a few
plain lines at the right place.

## 1. Candidate building blocks

The `loaf/swift` image pins torch 2.14.0, triton 3.8.0, transformers 5.26.0, peft 0.22.0, accelerate 1.15.0,
bitsandbytes 0.51.0, trl 0.29.1, datasets 5.2.0 and flashinfer-python 0.7.3. It holds no liger-kernel, no
flash-attn package and no torchao
(`loaf/python-package/src/loaf/data/docker/swift/requirements*.txt`, verified (local)). "In image" below
refers to this list.

| Block | Latest release | Community | API stability | In image | Lotse slot | Status |
| --- | --- | --- | --- | --- | --- | --- |
| PyTorch loop (`torch.optim`, `torch.amp`, `torch.utils.checkpoint`) | 2.16.0 (2026-12-17) | 106.6k stars, pushed 2026-12-31 | stable core | 2.14.0 | the loop itself, every slot | verified ([PyPI](https://pypi.org/project/torch/), [GitHub](https://github.com/pytorch/pytorch)) |
| PEFT (LoRA, QLoRA wrapping, adapter save) | 0.22.0 (2026-11-19) | 22.1k stars, pushed 2026-12-23 | stable; the adapter format Luntu exports | 0.22.0 | placement, init, transfer, merge | verified ([PyPI](https://pypi.org/project/peft/), [GitHub](https://github.com/huggingface/peft)) |
| transformers (models, tokenizer, `from_pretrained`) | 5.27.1 (2026-12-11) | very large | stable for models; no Trainer needed | 5.26.0 | model loading | verified ([PyPI](https://pypi.org/project/transformers/)) |
| bitsandbytes (NF4 QLoRA, 8-bit and paged AdamW) | 0.51.0 (2026-12-11) | 8.6k stars, pushed 2026-12-14 | stable | 0.51.0 | optimizer (memory), QLoRA | verified ([PyPI](https://pypi.org/project/bitsandbytes/), [GitHub](https://github.com/bitsandbytes-foundation/bitsandbytes)) |
| `torch.optim.Muon` | in core since 2.9 | PyTorch core | documented class in 2.9 to 2.16 | yes (2.14) | optimizer | verified ([2.9 docs](https://docs.pytorch.org/docs/2.9/generated/torch.optim.Muon.html), [2.16 docs](https://docs.pytorch.org/docs/2.16/generated/torch.optim.Muon.html)) |
| `torch.nn.attention.varlen.varlen_attn` (packed sequences) | in 2.12 to 2.16 | PyTorch core | signature changed between releases; compilable custom op | probably (2.14) | batch (packing) | verified ([2.16 docs](https://docs.pytorch.org/docs/2.16/nn.attention.varlen.html), page "Created Oct 14, 2025, Updated Mar 10, 2026"; [tutorial](https://docs.pytorch.org/tutorials/intermediate/variable_length_attention_tutorial.html)); backward on Ada (sm89) assumed |
| FlexAttention | in core since 2.5 | PyTorch core | **prototype**, "no backward compatibility guarantees" for kernel options | yes | batch (document masks), loss (masked input) | verified ([2.16 docs](https://docs.pytorch.org/docs/2.16/nn.attention.flex_attention.html), updated 2026-08-07) |
| `torch.compile` (regional) | core | core | stable; recompiles on shape changes | yes | speed, any slot | assumed to work under WSL2 with triton 3.8 |
| transformers padding-free collator (`DataCollatorWithFlattening`) | 5.x | HF | stable; needs a FlashAttention kernel, other kernels silently mix samples | yes | batch (packing) | verified ([docs](https://huggingface.co/docs/transformers/main/padding_free)) |
| Liger-Kernel (fused linear cross-entropy, RMSNorm, RoPE, SwiGLU; `apply_liger_kernel_to_qwen3`) | 0.8.7 (2026-12-16) | 6.8k stars, pushed 2026-12-30; integrated by Axolotl, LLaMA-Factory, TRL, SWIFT, oumi | stable patch API; standalone `LigerFusedLinearCrossEntropyLoss` | **no** (pure Python plus triton, could be mounted like Lotse: assumed) | loss (replaces lean-loss), speed | verified ([PyPI](https://pypi.org/project/liger-kernel/), [GitHub](https://github.com/linkedin/Liger-Kernel)) |
| Cut Cross-Entropy (Apple) | 25.1.1 (2025-01-07) | 0.6k stars, repo moved to apple-aiml-research, pushed 2026-09-11 | no release for two years | no | loss | verified ([PyPI](https://pypi.org/project/cut-cross-entropy/), [GitHub](https://github.com/apple-aiml-research/ml-cross-entropy)); Lotse's own `lean.py` already does the same in plain PyTorch |
| torchao (FP8 training, AdamW8bit/4bit, CPU-offload optimizer) | 0.18.0 (2026-08-03) | 3.1k stars | README: "minimizing new feature development", primitives move into `torch` | no | optimizer (memory), FP8 | verified ([GitHub](https://github.com/pytorch/ao), [PyPI](https://pypi.org/project/torchao/)) |
| HF accelerate | 1.16.0 (2026-11-16) | 10.0k stars, pushed 2026-12-31 | stable | 1.15.0 | multi-GPU, mixed precision (only if needed) | verified ([PyPI](https://pypi.org/project/accelerate/), [GitHub](https://github.com/huggingface/accelerate)) |
| Lightning Fabric | lightning 2.6.6 (2026-09-10) | 31.6k stars, pushed 2026-12-28 | stable; "your own loop, down to the optimizer calls" | no | multi-GPU, precision | verified ([PyPI](https://pypi.org/project/lightning/), [docs](https://lightning.ai/docs/fabric/latest/)) |
| torchtitan components (DCP checkpoints, activation checkpointing, regional compile) | v0.5.0 (2026-12-22) | 6.1k stars, "under active development", recommends nightlies | moving; components not offered as a library | no | none for one GPU | verified ([GitHub](https://github.com/pytorch/torchtitan)) |
| Schedule-Free AdamW (Meta) | 1.4.1 (2025-03-24) | 2.3k stars, pushed 2026-07-28 | small, stable, few releases | no | optimizer, estimator | verified ([PyPI](https://pypi.org/project/schedulefree/), [GitHub](https://github.com/facebookresearch/schedule_free)) |
| HeavyBall (SOAP, PSGD, many others) | 4.0.2 (2026-12-27) | 0.3k stars | active, small community | no | optimizer | verified ([PyPI](https://pypi.org/project/heavyball/), [GitHub](https://github.com/HomebrewML/HeavyBall)) |
| MS-SWIFT template and dataset code as a library (`get_template`, `template.encode`, `EncodePreprocessor`) | 4.6.2 (2026-12-07) | 16.4k stars | documented in the architecture guide; not a promised library API | yes | data, batch | verified ([architecture docs v4.4](https://swift.readthedocs.io/en/v4.4/Customization/Architecture.html), [PyPI](https://pypi.org/project/ms-swift/)); stability across 4.x assumed |

For context only: torchtune is wound down (last release 0.6.1, 2025-04-07; README banner on the
[repository](https://github.com/meta-pytorch/torchtune), verified). It shows how a "PyTorch-native, small loop" project
can lose its maintainer; its lesson is to depend on core PyTorch and PEFT, not on a recipe framework.

### What is novel here, and what is merely new

- **Novel and stable enough:** an own loop whose steps are the slots; packing with varlen attention; a fused or
  chunked loss with checkpointing kept on; `torch.func.functional_call` for step-search's extra evaluations without
  touching the weights (assumed suitable; `torch.func` is core).
- **New but not worth it for Lotse:** Muon, SOAP, Schedule-Free. The [evidence report](evidence.md) finds no reliable
  fine-tuning gain over a tuned AdamW (cross-cutting finding 6). They are cheap to offer in an own loop, but no reason
  to build one.
- **Too young or too narrow for a 16 GB Ada card:** FP8 training (torchao, built for large multi-GPU runs; gains on
  0.6B LoRA assumed small), FlexAttention (prototype), torchtitan (multi-GPU pre-training platform).

## 2. Which slot each block serves

| Slot | Today (MS-SWIFT host) | Native loop |
| --- | --- | --- |
| data | MS-SWIFT dataset loading, Lotse pre-filters | MS-SWIFT `EncodePreprocessor` as a library, or own JSONL reader |
| placement, init | PEFT via MS-SWIFT arguments, Lotse hooks at `on_train_begin` | PEFT `LoraConfig` directly; init before the optimizer exists |
| batch (replay) | rows mixed before the run, fixed share | own sampler; replay share per step, packing via padding-free collator |
| loss, target | loss map; lean-loss patches the head, needs checkpointing off | own loss function; Liger FLCE or `lean.py` with checkpointing on |
| gradient | `before_step` hook on a wrapped `optimizer.step` | plain code between `backward()` and `step()` |
| optimizer | wrapped base optimizer | `torch.optim.AdamW`, bnb 8-bit AdamW; Muon if wanted |
| stopping (settle-stop) | `requires_grad` changes mid-run behind the trainer's back | drop parameters from the step; the loop owns the stop |
| estimator, pull-back, transfer, merge | after the run, Lotse code | unchanged |

## 3. Sketch of the minimal Lotse-native loop

Scope: one GPU, causal LM, `pt` and `sft`, LoRA, QLoRA and full training, Qwen3 0.6B to 8B. Line counts are
estimates (assumed).

| Part | Builds on | Lines |
| --- | --- | --- |
| Arguments: the subset of `swift pt/sft` arguments that Luntu sends, refusing the rest by name | Lotse `arguments.py` | 80 |
| Data: MS-SWIFT template and preprocessor for chat formats and label masks, plain text for `pt`; packing collator | ms-swift 4.6.2, transformers | 120 |
| Model: `from_pretrained`, bnb NF4 for QLoRA, PEFT wrap, gradient checkpointing | transformers, peft, bitsandbytes | 80 |
| Loop: slots in order; gradient accumulation, bf16 autocast, clipping, cosine schedule, evaluation every N steps | torch | 200 |
| Checkpoints: adapter or full weights in MS-SWIFT's folder layout, `args.json`, `logging.jsonl`, optimizer and RNG state for resume | peft, safetensors | 100 |
| Tests: equivalence against an MS-SWIFT run (same seed, same rows, loss curve within tolerance) | existing harness | 150 |
| **Total** | | **about 600 plus tests** |

The loop, in the order of the manifest's slots:

```text
before: data -> placement -> init -> optimizer built
step:   batch (replay, packing) -> forward -> target/loss -> backward
        -> gradient (projection, scaling) -> optimizer.step -> stopping -> log
after:  estimator -> pull-back -> transfer -> save; outer: merge
```

### What we would lose against MS-SWIFT

| Feature | Lost? | Note |
| --- | --- | --- |
| Chat templates, loss masks, `loss_scale`, agent formats | no, if MS-SWIFT's template code is used as a library | stability of that code across 4.x assumed |
| Dataset formats and hub loading | no, same reason | |
| Multi-GPU (DDP, DeepSpeed, FSDP, Megatron, sequence parallel) | **yes** | one 16 GB GPU is the target; accelerate or Fabric could add DDP later |
| RLHF (DPO, KTO, GRPO with vLLM) | **yes** | stays on MS-SWIFT |
| Multimodal models | **yes** | not a Lotse target |
| `--use_liger_kernel`, `padding_free`, `packing` flags | rebuilt | Liger must be mounted; it is not in the image |
| Evaluation during training (evalscope) | partly | own loss on a held-out split; evalscope runs after training as today |
| Export, merge, quantize (`swift export`) | no | works if the checkpoint layout matches |
| Years of bug fixes in resume, logging, edge cases | **yes** | the main cost |

### How Luntu and loaf would still run it

- **Same image, same mount.** The loop uses only packages already in `loaf/swift` (torch 2.14, transformers 5.26,
  peft 0.22, bitsandbytes 0.51, ms-swift 4.6.2). Lotse stays mounted read-only at `/opt/lotse`; no image is rebuilt
  (verified (local): [proposal](../proposals/collateral-aware-training.md), image requirements).
- **Same command.** `python -m lotse train pt|sft --backend native --config … -- <swift arguments>`;
  [worker.py](../../../python-package/src/loaf/data/lotse/lotse/worker.py) picks the native loop instead of `swift.pipelines`. Default
  stays `swift`.
- **Same outputs.** loaf reads `args.json` from checkpoint folders (`loaf/training.py:1088`, `loaf/overlap.py:101`,
  `docker/swift/swift_common.py:55`, verified (local)) and Luntu reads the training log. The native loop must write
  both in MS-SWIFT's layout. Which fields export and promotion read is assumed; check them before building.
- **Liger, if wanted**, is mounted the same way as Lotse (pure Python plus the image's triton 3.8; assumed to import
  without a build).

## 4. Risks

| Risk | Weight | Mitigation |
| --- | --- | --- |
| Silent divergence from MS-SWIFT numbers (label shift, loss normalization over accumulation, padding tokens) | high | equivalence test against an MS-SWIFT run before any module result counts |
| Packing with the wrong attention kernel mixes samples without an error ([transformers docs](https://huggingface.co/docs/transformers/main/padding_free), verified) | high | packing off by default; a test that checks per-sample independence |
| Checkpoint layout drift breaks Luntu export and promotion | medium | write MS-SWIFT's layout; reuse loaf's own export test |
| MS-SWIFT template code is internal, may change in 4.7 | medium | pin ms-swift as the image does; one adapter module |
| Maintenance by one author and agents; torchtune shows small loops lose maintainers | medium | keep under about 600 lines, depend only on core PyTorch, PEFT, transformers |
| Results from two backends are not comparable | medium | every screen names its backend; baselines rerun on the native loop |
| Prototype APIs (FlexAttention, varlen signature) change | low | not needed for the first version |
| Experiments in the [evidence report](evidence.md) say the modules that fight the host most (M13, M9, M10) should be dropped anyway | note | the gain of an own loop shrinks if they are dropped |

## Recommendation

**Hybrid.** Build a small Lotse-native loop for `pt` and `sft` with LoRA, QLoRA and full training on one GPU, from
core PyTorch, PEFT, transformers and bitsandbytes, and keep MS-SWIFT's template and dataset code as a library. Keep
MS-SWIFT as the host for RLHF, multi-GPU, multimodal and export. Keep `swift` as the default backend until the native
loop passes an equivalence test against a plain MS-SWIFT run.

Reasons:

1. The slot model is a loop; owning it removes the patches and conflicts in lean-loss, step-search, settle-stop and
   replay.
2. Every building block needed is stable, community-backed and already in the image; nothing has to be rebuilt.
3. The "novel" part is the loop shaped by the slots, not a novel library. The newest libraries (FlexAttention, torchao
   FP8, torchtitan, Muon) are either prototype, winding down, built for many GPUs, or without a fine-tuning gain in
   the evidence.
4. What would be lost (multi-GPU, RLHF, multimodal) is outside the 16 GB target, and stays reachable on MS-SWIFT.

Order: (1) the decision by the author, since the specification names MS-SWIFT as host; (2) equivalence test for plain
LoRA `sft` and `pt`; (3) move lean-loss and replay first, they gain most; (4) Liger only as a measured option.

Open checks (assumed above): varlen backward on sm89; `torch.compile` under WSL2; which `args.json` fields loaf export
reads; MS-SWIFT template API across 4.x; Liger importing from a read-only mount.
