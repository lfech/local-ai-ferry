# Problems to resolve

### Problems to resolve (do not remove header)

+ **Q5 vLLM backend scope (2026-12-12):** read as: `vllm_image` is its own `[images]` entry and the base of `swift_mode = cuda`; `cuda-slim` installs pinned vLLM wheels; `cpu` has no vLLM. No switch turns vLLM off in a CUDA worker. Confirm or name the switch you meant by "if enabled".

+ **Q6 testing.md wording (2026-12-12):** [testing.md](../specification/testing.md) line 140 still names `[ollama] gpu_backend` and the `loaf-ollama-rocm` images. Proposed text: "configured `[images] ollama_mode`: NVIDIA CUDA by default, or AMD ROCm with `ollama_mode = rocm`, a `-rocm` base tag and the platform's overlay". Specification file, left for the author.

### Deferred items

+ [Deferred Ministral tool calls](../records/archive.tar.gz)

### Static analysis warnings

### Complexity audit
