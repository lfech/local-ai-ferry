# Architecture

[Project overview](README.md)

Lotse has three levels: **modules** change single steps of a training, **backends** run the training loop, and the
**engine** is the backend that Lotse writes itself. What is planned but not implemented is marked so; the full design is
in the [backend plan](proposals/lotse-backend.md).

```mermaid
flowchart TB
  C[Configuration and arguments of swift pt, sft or rlhf] --> L[Launcher: python -m lotse]
  L --> M[Modules and admin plugins]
  L --> B{Backend}
  B --> S[swift: MS-SWIFT]
  B -.->|planned| T[trl: TRL]
  B -.->|planned| E[lotse: Lotse engine]
  S --> O[Checkpoints, logs, plan.json]
```

## 1. Modules

A training loop has **slots** (data, placement, initialization, loss, optimizer, update direction, result, ...). A
module takes over one slot, so modules of different slots combine and modules of one slot are alternatives. With no
module chosen a run is plain MS-SWIFT. Slots, modules and their papers:
[training proposal](proposals/collateral-aware-training.md#the-training-loop-and-its-slots). Configuration, plugins and
outputs: [CLI reference](cli-help.md#lotse).

## 2. Backends

A backend runs the loop; a small **shim** per backend (`python-package/src/lotse/shims/`) connects the modules to it.
Each shim declares the hooks and features it offers, and `backends.py` derives from them which module runs where. A
combination that is not supported is refused before the run starts.

| Backend | State | Role |
| --- | --- | --- |
| `swift` | implemented | MS-SWIFT, the default; the reference the engine is compared against |
| `trl` | planned | TRL, optional, in its own image |
| `lotse` | planned; its engine is in progress | the Lotse engine, opt-in |

Results of two backends are compared only after the
[equivalence test](proposals/lotse-backend.md#5-the-equivalence-and-speed-tests) has passed.

## 3. Engine

The crate `lotse-engine` (`src/`) trains LoRA adapters of decoder models whose base weights are frozen. That narrow case
allows own CUDA code with a hand-written backward instead of a general framework
([design and reasons](proposals/lotse-backend.md#32-the-lotse-engine)). The default build is a CPU reference in float32;
the `cuda` feature adds the device code, which loads the CUDA driver and cuBLASLt at run time.

**Implemented (milestone M1):** the LoRA linears of one Qwen3-0.6B decoder layer, forward and backward, with the seven
linears stacked into fewer matrix products. No training loop, no Python module and no connection to the launcher yet.

Measured for that one layer (RTX 4070 Ti SUPER, bf16, rank 16, 2276 tokens, median of 50 runs):

| Forward and backward | Time | Result file |
| --- | --- | --- |
| Engine (no dropout) | 2.36 ms | `data/bench/m1/engine-layer.json` |
| PEFT as MS-SWIFT builds it, dropout 0.05 | 5.89 ms (engine 2.49x faster) | `data/bench/m1/peft-layer.json` |
| PEFT, dropout 0 | 5.34 ms (engine 2.26x faster) | `data/bench/m1/peft-layer.json` |

This is the speed of one layer's linears, not of a training step. The engine agrees with its CPU reference within the
bounds of [`lotse-engine check layer`](cli-help.md#lotse-engine) (`data/bench/m1/engine-check-layer.json`).

| Source file | Holds |
| --- | --- |
| [lib.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/lib.rs) | Module list and element types |
| [model/qwen3.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/model/qwen3.rs) | Layer shapes |
| [lora.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/lora.rs), [reference.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/reference.rs) | Adapters; the CPU reference |
| [blas.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/blas.rs), [lt.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/lt.rs), [ffi.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/ffi.rs) | Matrix products on cuBLASLt |
| [device.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/device.rs), [gpu.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/gpu.rs) | GPU context and memory; the layer on the GPU |
| [check.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/check.rs), [bench.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/bench.rs), [rng.rs](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/src/rng.rs) | Comparison with the reference; benchmark; seeded test tensors |
