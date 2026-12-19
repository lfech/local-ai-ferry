# System requirements

[Project overview](../README.md) | [Installation](installation.md) | [Models](models.md) | [Research](research.md)

How much disk, memory and GPU a deployment needs. The sizes were measured on 2026-12-18 with the images of this
checkout, built on Linux x86-64 with the CUDA variants. They are the space Docker uses after unpacking; an image
shared between several images is counted once.

## Default settings

The shipped [config.ini](../config/config.ini) enables only the offline chat service: Ollama and Open WebUI. Terminal
server, MCPO, web search, insight and research are off.

| Part | Disk |
| --- | --- |
| `loaf/ollama-offline` and `loaf/ollama-online` (they share most of their layers) | 1.4 GB |
| `loaf/open-webui` | 0.7 GB |
| Default chat model, Granite 4.0 H 350M Q4_K_M | 0.2 GB |
| Launcher binary and installer cache (`data/`) | 0.2 GB |
| **Total** | **about 2.5 GB** |

The default model runs on a CPU. A GPU makes larger models practical; [Models](models.md) lists selections for 6 to
80 GB of VRAM. Each extra model adds its download size, for example about 9 GB for a 14B model in Q4_K_M.

## Optional parts

Each switch builds its images with `loaf build` and adds the sizes below.

| Switch | Images | Disk |
| --- | --- | --- |
| `[terminal_server] enabled` | `loaf/open-terminal` (shares its base with Open WebUI) | 0.4 GB |
| `[mcpo] enabled` | `loaf/mcpo` | 0.4 GB |
| `[web_search] enabled` | `loaf/searxng` | 0.3 GB |
| `[insight.telemetry]` and `[insight.openlit] enabled` | `loaf/telemetry`, `loaf/insight-openlit`, `loaf/insight-openlit-clickhouse` | 1.8 GB |
| `[research.training] enabled` | `loaf/swift` with `swift_mode = cuda` (2.6 GB with `cpu`) | 26.8 GB |
| `[research.training] enabled` | Research model of the default list, Qwen2.5 0.5B Instruct | 1.0 GB |
| `[research.ui] enabled` | `loaf/luntu` | 0.15 GB |
| `[research.ui] prepare` | `loaf/dataprep` (Docling, LibreOffice, Data-Juicer, gitleaks; CUDA) | 9.9 GB |

## Everything enabled

| Part | Disk |
| --- | --- |
| All images | about 42 GB |
| Default chat and research models | 1.2 GB |
| **Total before any work** | **about 43 GB** |

Then add what you produce:

- **Training checkpoints:** a short LoRA run on a 0.5B model wrote about 4.6 GB in the author test. Full-parameter runs
  and larger models need several times the model size per kept checkpoint. Luntu keeps two checkpoints per run.
- **Released models:** each exported GGUF is about the size of a downloaded chat model of the same size.
- **Datasets:** the source folders below `<data dir>/datasets` plus the JSONL that Prepare writes.
- **Telemetry:** grows with use; about 80 MB after a few days of testing.

## Building and transferring

- **Build cache:** Docker keeps a build cache that can reach the size of the built images. `docker builder prune`
  frees it after a build.
- **Namespaces:** another namespace tags the same images again and costs almost no space until it builds different
  ones. Its volumes hold its own models and data.
- **Exports:** an archive with images and models needs about as much free space as the parts it contains, on the
  exporting and on the importing host.

## Memory and GPU

- **Serving:** Ollama keeps the loaded model in GPU memory, or in RAM on a CPU-only host. Plan the model size plus
  about 1–2 GB for its context.
- **Training:** the CUDA worker needs an NVIDIA GPU with the NVIDIA Container Toolkit. The whole author test, LoRA and
  full-parameter runs on Qwen2.5 0.5B, ran on one GPU with 16 GB of VRAM and a host with 16 GB of RAM. Larger models
  need more; Luntu's batch estimate shows whether a step fits the free GPU memory.
- **Prepare:** Docling uses the GPU when one is free and falls back to the CPU.
