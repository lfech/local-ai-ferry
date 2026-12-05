# Live model research: to-do

To-do · 3–4 December 2026 · branch `llm-research` · [Specification](llm-research-specification.md) ·
[Report](llm-research-report.md)

## Decisions for the author

- [ ] **Specification.** Proposed additions for approval:
  [Proposed specification changes](llm-research-specification.md#proposed-specification-changes)
- [ ] The documentation map in `AGENTS.md` would get one row for a new owner guide, `docs/research.md`.
  Changing that table needs your approval.
- [ ] The author picks the GPU chat recipe after a license review. The candidates are Qwen2.5-7B-Instruct with
  `ggml-org/LoRA-Human-Like-Qwen2.5-7B-Instruct-F16-GGUF` or `…-Coder-…` (692 MB adapters, license not stated
  on the cards). Do not ship "abliterated" adapters.
- [ ] **Next iteration.** Choose the next slice: a training profile with jobs and promotion, or GPU qualification.
  The current slice follows the author's decision to manage Langfuse and OpenLIT in loaf. Confirm the
  Redis 7.4 distribution terms before shipping a backup that includes that image.

## Not done

- [ ] **Training as part of loaf.** Typed jobs, isolated workers, catalog promotion with a parent-digest
  precondition and a Compose profile for training are not built. Unsloth cannot train on CPU, so the experiment
  used PEFT.
- [ ] **SEAL**, NNsight/vLLM replays, activation probes, MCPO interventions and circuit tracing.
- [ ] **CUDA and ROCm** qualification: there is no GPU on this host.

## Gated follow-ups

Each item starts only when a concrete experiment needs it, as the proposal suggests.

- [ ] Introduce a versioned probe plan with named operation, runner generation ID, owning request, prefill/decode
  phase, token, layer, tensor selector and byte/time budget. Provide capture, ablate, substitute and steer as
  separately advertised capabilities. Map semantic names to tensor names per supported architecture and build.
- [ ] **G2 Instrumented runner.** A CPU prototype of the eval-callback route at `b12651` worked
  ([E18](llm-research-report.md#feasibility-evidence)). Plan:
  - a separate image stage that builds the same llama.cpp tag as Ollama's pin, adds Ollama's
    compatibility patch and a loaf probe patch, and copies in the same backends;
  - a versioned probe plan (operation, runner generation, owning request, phase, token, layer,
    tensor selector, budget);
  - measured overhead for three states: dormant, armed-but-idle and active.

  The callback receives tensors without batch ownership; the prototype captured mixed rows when two
  requests shared a batch. The patch must publish the set of sequences in the current batch, and
  capture must **fail closed** when another slot shares the batch.

  The callback is fixed when the context is created. Because an installed callback can keep the
  CUDA backend from using its graph capture, "dormant" may need a runtime switch in the scheduler
  rather than a callback that always declines. Measure this on CUDA before deciding.
- [ ] **G3 Agent operations.** An MCPO tool asks the controller for a preview and a bounded lease
  bound to a WebUI chat ID ([E15](llm-research-report.md#feasibility-evidence)). A WebUI inlet filter function,
  shipped like the existing example functions, adds the lease's `lora` scales to that chat's next request. When
  the controller is down, the filter passes requests through unchanged. Probes beyond adapters need G2.
- [ ] **G4 NNsight/vLLM provider.** A separate, fully pinned PyTorch, CUDA and model stack with its
  own memory budget. Label studies that compare backends as replays. Not verifiable here: no GPU and
  7.7 GB RAM.
- [ ] **G5 circuit-tracer and weight edits.** Offline jobs with declared compatibility between
  checkpoint and feature dictionary, memory needs and artifact formats. An exported edit becomes a
  new versioned artifact only on explicit request. Same hardware gate as G4.
