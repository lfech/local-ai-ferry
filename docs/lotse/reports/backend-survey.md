# Training backends for Lotse: a survey

Research date: 2026-12-31. No code was changed and nothing was run (no GPU job, no docker run).
Question of the author: "Why don't we implement a really novel training backend? Find a stable, yet very novel
training backend with a standing community."

## How to read this

- **V** = verified on 2026-12-31, with the link it was read from. Stars, contributors, issue counts and release dates
  come from the GitHub REST API (`gh api repos/<repo>`, `/releases`, `/contributors`, `search/issues`) and from PyPI
  JSON (`pypi.org/pypi/<package>/json`), all read on 2026-12-31.
- **A** = assumed: from memory, documentation summaries or reasoning, not checked against code.
- "Issues open/closed" counts issues only, no pull requests.
- "Hook fit" asks one thing: can each Lotse slot (data, placement, init, batch, loss, gradient, optimizer, stopping,
  estimator, pull-back, transfer) plug in **without patching the backend's internals**, the way
  [swift_bridge.py](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/python-package/src/lotse/swift_bridge.py) does today with MS-SWIFT's `optimizers_map`,
  `callbacks_map` and `loss_map`.
- Target: one RTX 4070 Ti SUPER 16 GB under WSL2, models 0.6B to ~8B, LoRA, QLoRA and full, CPT and SFT, sometimes RL.

## Answer in short

1. **No backend is both very novel and a clean fit for Lotse.** The genuinely new designs (Tinker-API stacks,
   torchtitan, JAX stacks) do not use PEFT, and Lotse's runtime reads PEFT's `lora_A`/`lora_B` modules
   ([runtime.py](../../../python-package/src/loaf/data/lotse/lotse/runtime.py), V). Moving to them is a port, not an adapter.
2. **Recommendation: keep MS-SWIFT and add plain Hugging Face TRL 1.x as the second, reference backend.** TRL has
   a stable API since v1.0 (2026-03-31), Apache-2.0, Hugging Face staff behind it, and every Lotse slot maps onto a
   public `transformers.Trainer` or TRL argument. Lotse would own the training script; nothing gets patched.
3. **The novel track: torchtitan**, PyTorch's own trainer (BSD-3-Clause, like Lotse). It has a documented override
   mechanism for optimizer, loss and dataloader. But it has no QLoRA, its own LoRA instead of PEFT, and each release
   pins a PyTorch nightly. Worth a research prototype for full or LoRA CPT at 0.6B to 4B, not as Luntu's backend.
4. **Axolotl has the best plugin API, but a licence trap.** Its plugin layer (`src/axolotl/integrations/`) is under
   the "Axolotl Community License", which forbids offering a platform, even for free, that lets third parties
   fine-tune models (V, see below). Local AI Ferry may fall under that. It needs a legal check first.

## Top 3

| Rank | Backend | Why | Main risks |
| --- | --- | --- | --- |
| 1 | **TRL 1.x + PEFT + transformers `Trainer`** (second backend next to MS-SWIFT) | Stable public API with an `experimental` namespace for churn; all Lotse slots via public arguments; same PEFT modules Lotse already reads; Apache-2.0; 555 contributors. | Not novel; a separate image is needed, because MS-SWIFT 4.6.2 pins `trl<1.0` and `transformers<5.27.0`; TRL ships about 3 releases a month. |
| 2 | **torchtitan** (novel research track) | PyTorch-native and compile-first; components (optimizer, loss, dataloader) can be swapped by registering an override, without editing the repo; Meta-backed; BSD-3-Clause; Qwen3 to Qwen4 models in-tree. | No QLoRA, so 8B does not fit 16 GB; its own LoRA and DCP checkpoints mean Lotse's runtime and post-training code need a port; each release pins a PyTorch nightly; 0.x. |
| 3 | **Axolotl** (only after a licence check) | The richest plugin API of all: named hooks for datasets, LoRA config, LoRA init, optimizer, scheduler, callbacks, trainer class, post-train and post-merge. | Plugin layer under the Axolotl Community License (restriction 3.1); Python ≥ 3.12; config breaks between 0.x releases. |

Most novel but not recommended now: **Tinker-API backends** (SkyRL tx, Google's OpenRL preview). The training loop
runs in the client and the server only gives `forward_backward`, `forward_backward_custom` and `optim_step`. That is
a new idea, but a custom loss sees only log-probabilities and the optimizer is Adam, fixed when the model is created.
Lotse's gradient, optimizer, init and pull-back slots have no place in that API.

## Comparison table

Stars, contributors and issues: GitHub, 2026-12-31 (V). "Latest" and "2026 releases": PyPI, 2026-12-31 (V).

| Backend | Latest | 2026 releases | Stars | Contrib. | Issues open / closed | License | Backing | 16 GB fit | Hook fit for Lotse |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [MS-SWIFT](https://github.com/modelscope/ms-swift) (today) | 4.6.2, 2026-12-07 | 35 | 16.4k | 293 | 462 / 4937 | Apache-2.0 | Alibaba ModelScope | good (A) | good: maps for optimizer, callback, loss (in use) |
| [TRL](https://github.com/huggingface/trl) + [PEFT](https://github.com/huggingface/peft) + [accelerate](https://github.com/huggingface/accelerate) | 1.21.0, 2026-12-29 / 0.22.0 / 1.16.0 | 38 / 9 / – | 20.1k / 22.1k / 10.0k | 555 / 425 / – | 172 / 2999 (TRL) | Apache-2.0 | Hugging Face | good (A) | very good: all public arguments (A, see slot table) |
| [Unsloth](https://github.com/unslothai/unsloth) | 2026.12.18, 2026-12-30 | 135 | 86.1k | 610 | 549 / 5544 | Apache-2.0 core, AGPL-3.0 parts, LGPL-3.0 `unsloth-zoo` (V) | Unsloth AI | best (fast, low memory) (A) | weak: patches TRL and rewrites model forwards; fused loss without logits (V, A) |
| [Axolotl](https://github.com/axolotl-ai-cloud/axolotl) | 0.22.0, 2026-12-14 | 13 | 12.8k | 276 | 110 / 920 | Apache-2.0, plugin layer under a community licence (V) | Axolotl AI | good, QLoRA (A) | very good: plugin hooks for every slot (V) |
| [LLaMA-Factory](https://github.com/hiyouga/LlamaFactory) | 0.9.5, 2026-05-30 | 1 | 76.8k | 309 | 1043 / 7039 | Apache-2.0 | academic, one main maintainer (A) | good (A) | weak today; a `v1` plugin system is in the tree but not released (V) |
| [Oumi](https://github.com/oumi-ai/oumi) | 0.10.1, 2026-12-07 | 9 | 9.5k | 86 | 6 / 120 | Apache-2.0 | Oumi (start-up) | good (A) | medium: registries; RL is delegated to verl 0.9.1 (V) |
| [torchtune](https://github.com/meta-pytorch/torchtune) | 0.6.1, 2025-04-07 | 0 | 5.8k | 165 | 352 / 756 | BSD-3-Clause | none | – | **dead**: "no longer actively maintained" (V) |
| [torchtitan](https://github.com/pytorch/torchtitan) | 0.5.0, 2026-12-22 | 4 | 6.1k | 293 | 132 / 815 | BSD-3-Clause | Meta / PyTorch | 0.6B to 4B only, no QLoRA (V, A) | medium: overrides for optimizer, loss, data (V); no PEFT |
| [NeMo AutoModel](https://github.com/NVIDIA-NeMo/Automodel) | 0.7.0, 2026-10-21 | 5 | 1.2k | 229 | 238 / 610 | Apache-2.0 | NVIDIA | possible, built for clusters (A) | medium: Python recipes, HF models (A) |
| [Megatron-Bridge](https://github.com/NVIDIA-NeMo/Megatron-Bridge) | 0.8.0, 2026-12-17 | – | 1.0k | – | – | Apache-2.0 | NVIDIA | poor | **read-only since 2026-12-21**, moved into Megatron-LM (V) |
| [Liger-Kernel](https://github.com/linkedin/Liger-Kernel) | 0.8.7, 2026-12-16 | – | 6.8k | 206 | 206 / 269 | BSD-2-Clause | LinkedIn | kernels only | an add-on, not a backend; fused CE skips the logits that Lotse's loss modules read (A) |
| [verl](https://github.com/verl-project/verl) | 0.10.0, 2026-12-03 | – | 24.7k | 817 | 748 / 2224 | Apache-2.0 | ByteDance Seed | poor (Ray, vLLM, multi-GPU) (A) | RL only |
| [OpenRLHF](https://github.com/OpenRLHF/OpenRLHF) | 0.13.0, 2026-12-30 | – | 10.3k | 115 | 330 / 469 | Apache-2.0 | community | poor (A) | RL only |
| [prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) + [verifiers](https://github.com/PrimeIntellect-ai/verifiers) | 0.13.0 / 0.5.2, 2026-12-21 | – | 2.4k / 4.9k | 90 / – | 40 / 355 | Apache-2.0 / MIT | Prime Intellect | poor (A) | RL only; verifiers environments also run in TRL and torchtitan (V, torchtitan README) |
| [SkyRL](https://github.com/skyrl-project/SkyRL) (incl. tx, Tinker API) | 0.5.0, 2026-11-17 | 5 | 2.7k | 125 | – | Apache-2.0 | Berkeley Sky Lab, Anyscale | unknown (A) | poor: loss on logprobs only, Adam fixed (V, Tinker docs) |
| [OpenRL](https://github.com/openrl-dev/openrl) (Google GKE Labs) | research preview, 2026-06-11 | – | 164 | – | – | Apache-2.0 | Google | unknown | Tinker-compatible; LoRA only (V, blog) |
| [MaxText](https://github.com/AI-Hypercomputer/maxtext) / [Tunix](https://github.com/google/tunix) | 0.2.7 / 0.1.8 | – | 2.5k / 2.6k | – / 105 | – / 39 / 78 | Apache-2.0 | Google | TPU first (A) | none: JAX, Lotse is PyTorch |
| [mlx-lm](https://github.com/ml-explore/mlx-lm) | 0.32.2, 2026-10-16 | – | 8.1k | 273 | – | MIT | Apple | no (Apple silicon only) | none |
| [Lightning Thunder](https://github.com/Lightning-AI/lightning-thunder) | 0.2.6, 2025-10-22 | 0 | 1.5k | – | – | Apache-2.0 | Lightning AI | – | a compiler, no release in 14 months (V) |
| [torchforge](https://github.com/meta-pytorch/torchforge) | 0.0.1, 2025-07-10 | 0 | 0.7k | – | – | BSD-3-Clause | Meta | – | too early (V) |

## Findings per backend

### MS-SWIFT (today)

- V: 4.6.2 on 2026-12-07; 35 PyPI releases in 2026. [releases](https://github.com/modelscope/ms-swift/releases)
- V: patch releases carry "Breaking Behavior Changes". 4.6.1 turned on MTP weights by default and stopped restoring
  `external_plugins` from a checkpoint on resume. 4.6.2 moved n-gram tables to host memory by default.
  [v4.6.1](https://github.com/modelscope/ms-swift/releases/tag/v4.6.1),
  [v4.6.2](https://github.com/modelscope/ms-swift/releases/tag/v4.6.2). Lotse does not use `external_plugins`, so
  the resume change does not touch it (V, grep).
- V: 4.6.2 pins `trl>=0.15,<1.0`, `transformers<5.27.0`, `peft<0.23`.
  [framework.txt](https://github.com/modelscope/ms-swift/blob/v4.6.2/requirements/framework.txt). So the
  `loaf/swift` image cannot run TRL 1.x. The installed versions were not checked (no docker run).

### Hugging Face TRL 1.x, PEFT, accelerate

- V: TRL v1.0.0 on 2026-03-31 with a v0-to-v1 `MIGRATION.md`; unstable features live in `trl.experimental`,
  "may change or be removed in any release without notice".
  [v1.0.0](https://github.com/huggingface/trl/releases/tag/v1.0.0), [README](https://github.com/huggingface/trl).
- V: 1.21.0 on 2026-12-29; 38 releases in 2026. v1.18.0 notes that breaking changes landed before a trainer was
  promoted to the stable API. [v1.18.0](https://github.com/huggingface/trl/releases/tag/v1.18.0)
- V: TRL is the base of Unsloth (patches TRL trainers), Axolotl (async GRPO "now runs on TRL's
  `AsyncGRPOTrainer`") and Oumi's SFT. [Axolotl v0.22.0](https://github.com/axolotl-ai-cloud/axolotl/releases/tag/v0.22.0)
- Novelty: low as a framework. New in 2026: AsyncGRPO, tree attention for agent rollouts, LoRA-only weight sync to
  vLLM, distillation trainers (V, [v1.21.0](https://github.com/huggingface/trl/releases/tag/v1.21.0)).
- 16 GB: LoRA and QLoRA (bitsandbytes through PEFT) up to ~8B (A). Unsloth or Liger can be added later for memory.

### Unsloth

- V: 86.1k stars, 610 contributors, 135 PyPI releases in 2026 (date versions such as 2026.12.18, no semver).
- V: mixed licences. Repo and `unsloth/trainer.py` are Apache-2.0, but `unsloth/_gc_passes.py` and
  `unsloth/parallel_capabilities.py` say `AGPL-3.0-only`, and `unsloth_zoo` says `LGPL-3.0-or-later`. The README
  says Studio and Desktop are AGPL-3.0. [README](https://github.com/unslothai/unsloth#license)
- V: the latest GitHub releases (v0.1.944-beta, 2026-12-30) are mostly about Studio, Desktop and image/audio
  generation, not about the trainer. [release](https://github.com/unslothai/unsloth/releases/tag/v0.1.944-beta)
- V: Unsloth rewrites model forwards (`unsloth_zoo/fused_losses/ast_rewriter.py`) and returns no logits in training
  unless `UNSLOTH_RETURN_LOGITS=1`. A: Lotse's loss modules (`lean_loss`, `tfidf_loss`) need per-token losses and
  would have to switch the fused loss off, which removes most of the memory gain.
- Fit: the fastest on 16 GB (A), but the worst fit for "no patching" and a licence mix in a BSD-3 project.

### Axolotl

- V: `BasePlugin` in `src/axolotl/integrations/base.py` has `load_datasets`, `get_lora_config_kwargs`,
  `pre_lora_load`/`post_lora_load`, `create_optimizer`, `create_lr_scheduler`, `add_callbacks_pre_trainer`/
  `add_callbacks_post_trainer`, `get_trainer_cls`, `post_trainer_create`, `post_train`, `post_lora_merge`,
  `post_model_save`. Plugins are loaded by name with `importlib`, so an external package works.
  [base.py](https://github.com/axolotl-ai-cloud/axolotl/blob/main/src/axolotl/integrations/base.py)
- V: that directory is under the
  [Axolotl Community License](https://github.com/axolotl-ai-cloud/axolotl/blob/main/src/axolotl/integrations/LICENSE.md).
  Section 3.1: no "commercial activity of offering for free or for sale any services, platform, or equivalent to
  third parties for the purposes of allowing such third parties to fine-tune artificial intelligence models".
  A: Local AI Ferry, which ships Luntu as a training UI, may count as such a platform. Ask a lawyer before use.
- V: v0.17 had a config break "with no migration shim"; v0.22.0 changed the default async GRPO loss.
  [releases](https://github.com/axolotl-ai-cloud/axolotl/releases)
- V: Python ≥ 3.12 (PyPI).

### LLaMA-Factory

- V: one release in 2026 (0.9.5 on 2026-05-30), 1043 open issues against 7039 closed.
- V: `src/llamafactory/v1/plugins/` with data, model, sampler and trainer plugins is in the tree (last change
  2026-12-11) but not released. Today's release needs patching for an optimizer or loss hook (A).

### Oumi

- V: 0.10.1 on 2026-12-07; RL moved onto verl 0.9.1 with Oumi pre- and post-processing.
  [v0.10.0](https://github.com/oumi-ai/oumi/releases/tag/v0.10.0)
- V: few issues (6 open, 120 closed) and 86 contributors: a small community.
- A: SFT runs on HF/TRL trainers, so Lotse would hook in through the same `Trainer` points as with TRL, but through
  one more layer.

### torchtune

- V: README: "Torchtune is no longer actively maintained: torchtune development wound down in 2025". Last release
  0.6.1 on 2025-04-07. [README](https://github.com/meta-pytorch/torchtune),
  [issue 2883](https://github.com/meta-pytorch/torchtune/issues/2883). Excluded.

### torchtitan

- V: 0.5.0 on 2026-12-22 for PyTorch 2.16; releases 0.2.1, 0.2.2, 0.3.0, 0.4.0, 0.5.0 in about 12 months.
  "Each stable release pins the nightly versions of `torch` and `torchao` it was validated against."
  [v0.5.0](https://github.com/pytorch/torchtitan/releases/tag/v0.5.0), [README](https://github.com/pytorch/torchtitan)
- V: features: pretraining, chat SFT, LoRA (keeps chosen modules fully trainable), activation offloading, Adam
  moments in pinned host memory, BF16 optimizer states, HF safetensors load and save, TitanRL with vLLM or SGLang.
- V: the [override mechanism](https://github.com/pytorch/torchtitan/blob/main/torchtitan/config/OVERRIDE.md) swaps
  "any `Configurable` … a model component, optimizer, loss, dataloader" by importing a module that registers an
  override, "without editing in-repo code".
- V: code search finds no `qlora` or `nf4` in the repo (GitHub code search, 2026-12-31). A: so 8B does not fit
  16 GB except full freeze tricks; 0.6B to 4B LoRA or full with offloading is plausible.
- V: own model implementations (`torchtitan/models/qwen3`, `qwen3_5` … `qwen4`); A: LoRA is not PEFT, so
  `runtime.lora_layers`, the init modules and `post.py` need a torchtitan version.
- A: a per-step hook with model and gradient access means a `Trainer` subclass in a recipe; no callback list like
  HF's.
- Novelty: high. One model definition for trainer and vLLM, bitwise trainer/generator parity, compile-first.

### NVIDIA NeMo, NeMo AutoModel, Megatron-Bridge

- V: `NVIDIA/NeMo` now redirects to `NVIDIA-NeMo/Speech` ("NVIDIA NeMo Speech"). LLM training sits in AutoModel,
  Megatron-LM and NeMo RL. [NeMo Speech](https://github.com/NVIDIA-NeMo/Speech)
- V: Megatron-Bridge went into maintenance mode on 2026-12-01 and read-only on 2026-12-21; work moves to
  Megatron-LM. [README](https://github.com/NVIDIA-NeMo/Megatron-Bridge)
- V: AutoModel 0.7.0 (2026-10-21) targets H100/GB200 clusters and MoE models; it added "public registration of
  custom model architectures". [v0.7.0](https://github.com/NVIDIA-NeMo/Automodel/releases/tag/v0.7.0)
- A: usable on one GPU with HF models, but the community and the examples are cluster-sized. Churn is high (the
  Megatron-Bridge move happened in one month).

### Liger-Kernel

- V: 0.8.7 on 2026-12-16, BSD-2-Clause, LinkedIn. It is a kernel library used inside TRL, Axolotl and others.
- A: its fused linear cross-entropy does not build the logits; Lotse's loss modules already compute their own
  per-token loss from hidden states ([lean.py](../../../python-package/src/loaf/data/lotse/lotse/lean.py)), so Liger adds little.

### RL stacks: verl, OpenRLHF, prime-rl, SkyRL, slime, NeMo RL

- V: all are active (releases in November or December 2026), Apache-2.0, and large (verl 817 contributors).
- A: all assume Ray or several GPUs with vLLM or SGLang beside the trainer; on one 16 GB GPU they work only for
  small models in colocated mode. Lotse's RL path should stay with MS-SWIFT's `rlhf` or TRL's GRPO.

### Tinker-API backends (SkyRL tx, OpenRL)

- V: SkyRL tx implements the Tinker API on own hardware (first release 2025-10-06, merged into `skyrl`, 0.5.0 on
  2026-11-17). [SkyRL README](https://github.com/skyrl-project/SkyRL)
- V: Google GKE Labs announced OpenRL, a Tinker-compatible, self-hosted research preview, on 2026-06-11; LoRA only.
  [blog](https://opensource.googleblog.com/2026/06/introducing-openrl-a-self-hosted-post-training-api-for-fine-tuning-llms.html)
- V: Tinker's `forward_backward_custom` takes a loss of the data and the logprobs; `optim_step` takes `AdamParams`
  for the optimizer chosen at model creation.
  [Tinker API reference](https://tinker-docs.thinkingmachines.ai/api-reference/trainingclient)
- Novelty: the highest. A: fit for Lotse is the lowest: no gradient or weight access through the API, no custom
  optimizer, no LoRA init. One would have to extend the server (SkyRL tx is JAX, A).

### JAX and Apple stacks: MaxText, Tunix, mlx-lm

- V: active and Google- or Apple-backed. A: JAX or MLX means rewriting every Lotse module; mlx-lm does not run on
  NVIDIA. Excluded.

## Lotse slots on the top 3

V for TRL/transformers are the public `Trainer` arguments as known; their exact signatures in TRL 1.21 were not read,
so mark them A until a developer checks them.

| Slot | MS-SWIFT today | TRL 1.x + PEFT | torchtitan | Axolotl plugin |
| --- | --- | --- | --- | --- |
| data (before) | Lotse rewrites `--dataset` | Lotse builds the `Dataset` itself (A) | dataloader override (V) | `load_datasets` (V) |
| placement, target lists | `--target_modules` | `LoraConfig(target_modules=…)` (A) | LoRA config of the recipe (A) | `get_lora_config_kwargs` (V) |
| init | callback `on_train_begin` | edit the `PeftModel` before `Trainer` (A) | port needed (A) | `post_lora_load` (V) |
| loss | `loss_map` | `compute_loss_func=` of `Trainer` (A) | loss override (V) | `get_trainer_cls` (V) |
| gradient, optimizer | `optimizers_map` wrapping `step` | `optimizers=(opt, sched)` or `optimizer_cls_and_kwargs` (A) | optimizer override (V) | `create_optimizer` (V) |
| per-step, stopping | `callbacks_map`, `on_step_end` | `callbacks=[TrainerCallback]` (A) | `Trainer` subclass (A) | `add_callbacks_*` (V) |
| after (estimator, pull-back, transfer) | Lotse on the final checkpoint | same, PEFT files (A) | DCP or HF safetensors, port needed (A) | `post_train`, `post_lora_merge` (V) |
| QLoRA for 8B on 16 GB | yes | yes, bitsandbytes (A) | no (V, no code hits) | yes (A) |

## What a dual backend costs Lotse

Measured on the tree (V, `grep`/`wc` on 2026-12-31): Lotse's package has about 5,700 lines of Python. MS-SWIFT is
imported in four files only: `swift_bridge.py` (111 lines), `cli.py`, `worker.py` and `lean.py`
(`per_token_loss_func`). The modules talk to a backend-free `Runtime`; but `runtime.lora_layers` reads PEFT's
`lora_A`/`lora_B`, and `pre.py` and `arguments.py` rewrite `swift sft` flags.

| Work item | TRL 1.x (rank 1) | torchtitan (rank 2) | Axolotl (rank 3) |
| --- | --- | --- | --- |
| Bridge (optimizer, loss, callback) | new `trl_bridge.py`, about the size of `swift_bridge.py` (A) | overrides plus a `Trainer` subclass (A) | one `BasePlugin` subclass (A) |
| Launcher, arguments | own small training script instead of `swift sft` argument rewriting (A) | Python recipe and config (A) | YAML config instead of CLI flags (A) |
| Runtime and modules | unchanged (PEFT) (A) | port of LoRA access, init, statistics hooks (A) | unchanged (PEFT) (A) |
| Post-training (`post.py`) | unchanged (PEFT adapter files) (A) | port to DCP or torchtitan's safetensors layout (A) | unchanged (A) |
| Image | new image (`trl>=1`, `transformers>=5.27`), because MS-SWIFT pins `trl<1.0` (V) | new image with a PyTorch nightly (V) | new image, Python ≥ 3.12 (V) |
| Tests | the existing `--swift` end-to-end tests twice, once per backend (A) | new end-to-end tests | as TRL |
| Luntu | a backend choice, and export/merge without `swift export` (A) | as TRL, plus checkpoint conversion | as TRL, plus the licence check |
| Rough size | days (A) | weeks (A) | days, after the licence check (A) |

Design advice (A):

- Keep `manifest.py` the single source of slots; add a `backends` field per module (`swift`, `trl`), so Luntu can
  refuse a module that a backend lacks.
- Put the `Trainer`-level glue in one shared layer: MS-SWIFT, TRL, Axolotl, Unsloth and Oumi all derive from
  `transformers.Trainer` (V for TRL users above; A for MS-SWIFT's internals), so one callback and one optimizer
  wrapper serve all of them, and only the registration differs.
- A TRL backend also gives the [evidence report](evidence.md)'s main baseline cheaply: the plain, tuned TRL run,
  which is what the "LoRA Without Regret" reproduction used.

## Findings for the issue list

AGENTS.md asks researchers to report dependency findings in `docs/issues/issues.md`; this survey was limited to this
file, so the lead should carry these over:

1. MS-SWIFT 4.6.2 pins `trl<1.0` and `transformers<5.27.0` (V); a TRL 1.x backend needs its own image.
2. MS-SWIFT puts behaviour breaks into patch releases (4.6.1, 4.6.2) (V); pin the exact version in `loaf/swift`.
3. Axolotl's plugin layer is not Apache-2.0 (V); Unsloth mixes AGPL-3.0 and LGPL-3.0 into its core (V).
4. torchtune is unmaintained and Megatron-Bridge read-only (V); do not plan on either.
