# Model selections by GPU memory

[Project overview](../../README.md) | [Launcher guide](launcher.md)

Run these examples from the checkout.

For Ollama, the default `config/models.ini` selects IBM's Granite 4.0 H 350M in Q4_K_M,
a 223 MB chat model that can call tools. It is the smallest well-known model
whose tool calls Ollama recognizes and returns reliably. Qwen3 0.6B in
Q4_K_M, at 397 MB, is the next size, with more precise tool arguments.

Research models are safetensors folders in a separate store; the default list
selects none. [Selection syntax](launcher.md#select-models)

The [24 GB VRAM selection](../examples/models/24gb.ini),
[48 GB VRAM selection](../examples/models/48gb.ini),
[64 GB VRAM selection](../examples/models/64gb.ini) and
[80 GB VRAM selection](../examples/models/80gb.ini) cover single
workstation and server GPUs. The
[16 GB VRAM selection](../examples/models/16gb.ini),
[8 GB VRAM selection](../examples/models/8gb.ini) and
[6 GB VRAM selection](../examples/models/6gb.ini) are ready to use. Each
selected model is downloaded in turn.

```bash
loaf build
loaf download models --models-file docs/examples/models/16gb.ini
loaf run offline
```

The examples ship with loaf. Outside a checkout, select one with
`models_file = model-examples/8gb.ini` under `[launcher]`: a relative
`models_file` falls back to the packaged configuration directory.

Edit `config/models.ini` to change the default selection. Switching
selection files changes future downloads. The models already in
the shared Ollama volume stay installed.
[Ollama access](open-webui.md#ollama-access)

The Coder entries use exact merged GGUF filename tags. In a check
with the terminal server's tools, the 7B Coder wrote tool calls as JSON text.
Use the Coder profiles for editor completion and select a model with native
tool calling for Open Terminal.

[Published GGUF](https://huggingface.co/ibm-granite/granite-4.0-h-350m-GGUF) ·
[Qwen3 0.6B GGUF](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) ·
[Selection syntax](launcher.md#select-models)

## Research models by GPU memory

These lists hold base models as safetensors, which Luntu trains. They are not tuned to follow instructions, so the
result comes from your own data. Every model has the Apache 2.0 license and a pinned commit.

| List | Model | Download | Training | Estimated VRAM |
| --- | --- | --- | --- | --- |
| [8 GB](../examples/models/research.8gb.ini) | Qwen2.5 0.5B | 1 GB | LoRA | 4.5 GiB |
| | Qwen3 1.7B Base | 3.4 GB | QLoRA | 5.1 GiB |
| [16 GB](../examples/models/research.16gb.ini) | Qwen2.5 0.5B | 1 GB | Full | 11.8 GiB |
| | Qwen3 1.7B Base | 3.4 GB | LoRA | 9.7 GiB |
| | Qwen3 4B Base | 8 GB | QLoRA | 9.4 GiB |
| [24 GB](../examples/models/research.24gb.ini) | Qwen3 0.6B Base | 1.2 GB | Full | 13.1 GiB |
| | Qwen3 4B Base | 8 GB | LoRA | 14.7 GiB |
| | Qwen3 8B Base | 16.4 GB | QLoRA | 12.6 GiB |
| [48 GB](../examples/models/research.48gb.ini) | Qwen3 1.7B Base | 3.4 GB | Full | 27.1 GiB |
| | Qwen3 14B Base | 29.5 GB | LoRA | 37.6 GiB |
| [64 GB](../examples/models/research.64gb.ini) | Qwen3 1.7B Base | 3.4 GB | Full | 27.1 GiB |
| | Qwen3 14B Base | 29.5 GB | LoRA | 37.6 GiB |
| | Qwen2.5 32B | 65.5 GB | QLoRA | 28.8 GiB |
| [80 GB](../examples/models/research.80gb.ini) | Qwen3 4B Base | 8 GB | Full | 55.6 GiB |
| | Qwen3 14B Base | 29.5 GB | LoRA | 37.6 GiB |
| | Qwen2.5 32B | 65.5 GB | QLoRA | 28.8 GiB |

```bash
loaf download models --models-file docs/examples/models/research.16gb.ini
loaf restart luntu
```

The numbers come from the estimate that Luntu uses to plan a batch: one sample at a time, 2048 tokens (1024 in the 8 GB
list), LoRA rank 8 and gradient checkpointing. They stay below 90 % of the card with 1 GiB in use by the desktop. None
of this has been measured. Stop the chat model first, because it shares the GPU.

To generate dataset rows, choose a chat model: a base model does not follow the instructions of the generator.

`research.ini` is the small list of the research reference recipe, which also runs without a GPU.

## Opt-in terminal model

Select the Ministral 3B Reasoning example explicitly to download it as
`Ministral-3B-Terminal`.

```bash
loaf download models --models-file docs/examples/models/terminal.ini
```

To use it as the project's persistent model selection, set `[launcher]
models_file = model-examples/terminal.ini` in Luntu's Configuration page.
The list controls future downloads. Ollama makes the downloaded alias available
alongside the models already installed. Select `Ministral-3B-Terminal` in
Open WebUI. Use the context settings for the Ministral hardware profile.
[Model selection](launcher.md#select-models) ·
[Enable or disable a model's terminal access](terminal-server.md#use-the-terminal-from-a-model) ·
[Ministral hardware profile](#6-gb-vram-hardware-profile)

## 80 GB VRAM hardware profile

| Model | Quantization | Approximate weights | KV at 32K | Conservative total |
| --- | --- | --- | --- | --- |
| [Llama-3.3-70B-Instruct](https://huggingface.co/bartowski/Llama-3.3-70B-Instruct-GGUF) | Q4_K_M | 42 GB | 10 GB | 55 GB |
| [Qwen2.5-Coder-32B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF) | Q8_0 | 34 GB | 8 GB | 45 GB |

This is the single-H100 or A100 80 GB class. Both choices leave room for the
runtime and some desktop headroom at 32,768 context tokens. The 70B model is the
better general assistant; the 32B coder at Q8_0 is the higher-precision coding
choice. Run one at a time. Set `num_ctx = 32768` in WebUI.

## 64 GB VRAM hardware profile

| Model | Quantization | Approximate weights | KV at 32K | Conservative total |
| --- | --- | --- | --- | --- |
| [Qwen3-32B](https://huggingface.co/Qwen/Qwen3-32B-GGUF) | Q8_0 | 35 GB | 8 GB | 46 GB |
| [Qwen2.5-Coder-32B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF) | Q8_0 | 35 GB | 8 GB | 46 GB |
| [Llama-3.3-70B-Instruct](https://huggingface.co/bartowski/Llama-3.3-70B-Instruct-GGUF) | Q4_K_M | 43 GB | 10 GB | 56 GB |

These are estimates. All three take 32,768 context tokens, and the 32B models run at the higher-precision Q8_0. Run one
at a time.

## 48 GB VRAM hardware profile

| Model | Quantization | Approximate weights | KV at 16K | Conservative total |
| --- | --- | --- | --- | --- |
| [Qwen3-32B](https://huggingface.co/Qwen/Qwen3-32B-GGUF) | Q6_K | 26 GB | 4 GB | 33 GB |
| [Qwen2.5-Coder-32B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF) | Q4_K_M | 19 GB | 4 GB | 26 GB |
| [Llama-3.3-70B-Instruct](https://huggingface.co/bartowski/Llama-3.3-70B-Instruct-GGUF) | Q4_K_M | 42 GB | 2.5 GB at 8K | 48 GB |

This covers 48 GB cards and two 24 GB cards. The 32B models fit at 32,768
tokens; the 70B Q4 model is a tight 8,192-token fit and can spill to CPU.
Choose one model for the best headroom.

## 24 GB VRAM hardware profile

| Model | Quantization | Approximate weights | KV | Conservative total |
| --- | --- | --- | --- | --- |
| [Qwen3-30B-A3B](https://huggingface.co/Qwen/Qwen3-30B-A3B-GGUF) | Q4_K_M | 18 GB | 1.5 GB at 16K | 22 GB |
| [Qwen2.5-Coder-32B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF) | Q4_K_M | 19 GB | 2 GB at 8K | 24 GB |

The 30B mixture-of-experts model activates about 3B parameters per token, so it
is fast for its size and fits 16,384 tokens on a 24 GB card. The dense 32B coder
is a tight 8,192-token fit. Run one at a time.

## 16 GB VRAM hardware profile

| Model | Quantization | Approximate download weights | Purpose |
| --- | --- | --- | --- |
| [Qwen3-14B](https://huggingface.co/Qwen/Qwen3-14B-GGUF/tree/main) | Q5_K_M | 10.5 GB | General chat and reasoning with higher capacity |
| [Qwen2.5-Coder-14B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-14B-Instruct-GGUF/tree/main) | Q4_K_M | 9 GB | Coding assistant |

Explicitly set **Context Length (`num_ctx`) to `16384` in WebUI**, with one active
model. Qwen3's published model parameters set `num_ctx=40960` and
`num_predict=32768`. Override those with `16384` and, initially, `4096` output
tokens for these hardware estimates. The model's own parameters can override
Ollama's server default. See the [published Qwen parameters](https://huggingface.co/Qwen/Qwen3-14B-GGUF/blob/main/params).

The models are estimated to fit in 16 GB VRAM at that context, allowing for
KV cache and compute buffers. Actual memory depends on the backend and other
GPU users. See the [GPU placement check](../specification/testing.md#debian-smoke-checks).
Keep the upstream sampling defaults, or start with temperature `0.6` for Qwen3.
Temperature does not set the model's memory fit.

## 8 GB VRAM hardware profile

| Model | Quantization | Approximate download weights | Purpose |
| --- | --- | --- | --- |
| [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/main) | Q5_K_M | 2.89 GB | Default choice for general chat/reasoning |
| [Qwen2.5-Coder-7B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/tree/main) | Q4_K_M | 4.68 GB | Coding; the tightest memory fit in this list |

Explicitly set **16384 context tokens** in WebUI, especially with its built-in
tools. Qwen3-4B also ships a [40960-token context preset](https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/main/params),
so leaving the control unset can use much more VRAM than these estimates. The
4B choice leaves more GPU headroom. The 7B coder is an estimated fit;
desktop GPU usage and KV cache can change that. If it offloads to CPU, use a
smaller model such as the 6 GB profile's, or reduce context while keeping
enough room for your prompt and answer. A 7008-token tool prompt needs considerably more than 8192 tokens
when reasoning/output is also required.

Use an up-to-date driver that supports the RTX 5060 and a current Ollama image.
[Ollama lists the RTX 5060 as supported NVIDIA hardware](https://docs.ollama.com/gpu).
The 8 GB VRAM selections are estimates.

## 6 GB VRAM hardware profile

The single-model profile selects Ministral-3B-Reasoning in Q4_K_M, a fast
reasoning model with a vision projector. In the checkout, use
`loaf download models --models-file docs/examples/models/6gb.ini`. To
select it persistently, set `models_file = model-examples/6gb.ini`
under `[launcher]` in Luntu's Configuration page. The launcher also finds the
INI in the packaged configuration directory. Start with temperature `0.7`.

Ministral's weights and vision projector total about 3 GB. For one
request at 16,384 tokens, the default 16-bit KV cache adds about 1.7 GB
before compute buffers. The 6 GB VRAM profile is an estimate for one
active model.

To move such a model to a host without internet access, `loaf model export` writes
the weights and the projector as one folder that `loaf model import` takes; see
[Move a local model](transfer.md#move-a-local-model).

[Published weights](https://huggingface.co/mistralai/Ministral-3-3B-Reasoning-2512-GGUF/tree/main) ·
[Model dimensions](https://huggingface.co/mistralai/Ministral-3-3B-Reasoning-2512/raw/main/config.json) ·
[Ollama KV cache](https://docs.ollama.com/faq#how-can-i-set-the-quantization-type-for-the-kv-cache)

## Capacity planning for larger systems

These are conservative single-host estimates. loaf exposes every visible NVIDIA
GPU to one Ollama container; Ollama splits a model across GPUs by layer. It does
**not** run one model across several hosts, and it does not use tensor
parallelism.

### Conservative formula

- **Weights:** `GB ≈ parameters(B) × bits per weight / 8 × 1.05`. Use
  `0.60 GB/B` for Q4_K_M, `0.70` for Q5_K_M, `0.82` for Q6_K and `1.06` for Q8_0.
- **KV cache:** `bytes/token = 2 × layers × KV heads × head dimension × 2`
  for FP16 K and V. Q8 KV halves it and Q4 KV halves it again.
- **Usable VRAM:** 90% of the sum, to leave room for fragmentation and other
  processes.
- **Reserve:** about 3 GB for the runtime on one GPU and 4 GB on several GPUs.
- **Concurrency:** every active chat gets its own KV cache. Multiply the KV
  column by the number of concurrent chats you expect at that context length.

| Model | Q4 weights | FP16 KV/token | KV at 8K | 16K | 32K |
| --- | --- | --- | --- | --- | --- |
| Qwen3-4B | 2.4 GB | 0.14 MB | 1.1 GB | 2.3 GB | 4.5 GB |
| Qwen3-14B | 8.4 GB | 0.16 MB | 1.3 GB | 2.5 GB | 5.0 GB |
| Qwen3-30B-A3B | 18 GB | 0.094 MB | 0.8 GB | 1.5 GB | 3.0 GB |
| Qwen3-32B / Coder-32B | 19 GB | 0.25 MB | 2.0 GB | 4.0 GB | 8.0 GB |
| Llama-3.3-70B | 42 GB | 0.31 MB | 2.5 GB | 5.0 GB | 10 GB |
| Qwen3-235B-A22B | 141 GB | 0.18 MB | 1.5 GB | 2.9 GB | 5.9 GB |
| Llama-3.1-405B | 243 GB | 0.49 MB | 3.9 GB | 7.9 GB | 16 GB |

The KV figures are the usual FP16 cache. Ollama's `OLLAMA_KV_CACHE_TYPE=q8_0`
halves them when quality allows. DeepSeek's 671B models use MLA, a compressed
attention cache much smaller than this formula predicts; check the model's own
configuration rather than scaling the 405B row.

### What each class can run

| Usable VRAM | Comfortable | Tight, short context | Example host |
| --- | --- | --- | --- |
| 5.4 GB | 3B Q4 at 16K | 4B Q5 at 8K | 6 GB laptop GPU |
| 7.2 GB | 4B Q5 at 16K | 7B Q4 at 16K | 8 GB desktop GPU |
| 14.4 GB | 14B Q5 at 16K | 32B Q4 at 8K | 16 GB desktop GPU |
| 21.6 GB | 30B-A3B Q4 at 32K | 32B Q4 at 8K | 24 GB RTX 3090/4090 |
| 43.2 GB | 32B Q6 at 32K | 70B Q4 at 8K | 48 GB A6000/L40S |
| 72 GB | 70B Q4 at 32K, 70B Q6 at 16K | 70B Q8 at 8K | one H100/A100 80 GB |
| 144 GB | 235B Q4 at 32K | 405B Q2 at 16K | 2× H100 80 GB |
| 288 GB | 405B Q4 at 32K | 671B Q3 at 8K | 4× H100 80 GB |
| 576 GB | 405B Q8 at 32K, 671B Q4 at 32K | 1T Q3 at 16K | 8× H100 80 GB |
| ~2.0 TB | 671B Q8, 1.5T Q4 | 2T Q4 at 16K | DGX B300, 8× 288 GB |

The 6 to 80 GB rows have ready examples above. The multi-GPU rows are
calculations, not shipped model lists: their downloads range from roughly
140 GB (235B Q4) to 400 GB (671B Q4) and beyond.

### H100, 8× H100 and DGX B300

- **One H100 80 GB:** 70B at Q4 with 32K context is comfortable (about 55 GB).
  70B at Q8 does not fit at 16K once the KV cache and reserve are added.
- **8× H100 80 GB (640 GB):** 405B Q8 or 671B Q4 fits at 32K within the 576 GB
  usable budget. Ollama splits layers across the eight GPUs; NVLink helps
  throughput, while PCIe hosts still fit but run slower. The host must be one
  machine; loaf does not join GPUs across machines.
- **DGX B300 (8× 288 GB, about 2.3 TB):** the capacity is not the limit for
  current open models. About 2.0 TB usable fits 1.5T Q4 comfortably and 2T Q4
  tightly. Blackwell Ultra needs a current driver and a CUDA/Ollama build that
  supports it; verify that combination before relying on it. System RAM, disk
  space, power and cooling become the practical limits.
- **Concurrency:** an 8× H100 host is roughly a multi-user server, not a faster
  single chat. At 32K, each 70B chat holds about 10 GB of KV, so the same
  capacity that fits one 405B model can instead serve many 70B chats. Choose the
  plan by workload, not by the largest model that fits.

Hardware fits remain estimates. Compare them with the
[catalog check](../specification/testing.md#check-the-model-example-specifiers)
and [recorded inference results](../records/verification.md) before committing a
model to a production host.

## Using the hardware well

For interactive chat, keeping a model and its KV cache in VRAM is the main goal.
The CPU handles orchestration, preprocessing and any offloaded layers; RAM holds
the application and model/file caches. Fast SSDs help downloading, loading and
switching models. SSD throughput does not determine the capacity of VRAM, and
disk paging is a poor inference memory plan.

The example lists favor GPU inference so the OS and WebUI have room in system
RAM. The choices trade model capacity, quantization quality and response speed.

The download sizes cover the model files. Budget additional VRAM for the
runtime, including the KV cache and compute buffers. Under WSL2, `docker info`
reports the system memory available to the Docker Engine.

Hardware fits are estimates based on published sizes, architecture and a 16K
context. See the [catalog check](../specification/testing.md#check-the-model-example-specifiers)
and [recorded inference results](../records/verification.md).

[Ollama GPU placement and context memory](https://docs.ollama.com/faq)
