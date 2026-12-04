# Local AI Ferry · Live LLM research

**Consolidated proposal · 4 December 2026 · baseline `llm-research@82cb95d`.** On adoption, this document supersedes the [original proposal], [implementation plan] and [implementation report] as the planning reference. The pinned report remains the evidence record. Deliver one offline workbench for observing ordinary chats, testing interventions on Ferry’s resident model, and training candidate updates in a separate worker.

## 1. Preserve the verified baseline

Ferry’s Ollama image already hooks its own llama.cpp runner. Open WebUI and research requests share one resident inference model. Preloaded LoRAs default to scale zero. A sweep supplies every adapter scale explicitly per request. A new adapter requires staging and an idle model reload. Starting or stopping the controller leaves serving containers running. The CPU fixture reproduced its results while six ordinary WebUI streams matched their reference. CUDA, ROCm and second-host restoration remain unverified. [Implementation report]

Retain opt-in research, `loaf run|stop|restart research`, existing `loaf research` commands and v1 manifests. Keep bearer-authenticated control internal unless explicitly published, the controller free of Docker access, Ollama’s research mount read-only, and the separate `research` and `research-runs` backup types. Starting the controller must never pull a model or allocate a second inference copy. Training and replay workers declare their own RAM/VRAM budgets. [Operating guide]

## 2. Integrate the three applications

| Component | Proposed responsibility and interface |
|---|---|
| **Unsloth Studio + worker** | Studio configures interactive LoRA/QLoRA runs. A pinned worker uses the Python API for automated jobs against the exact upstream trainable checkpoint. Save PEFT adapter, trainer configuration, seed and metrics. For live sweeps, convert the **separate adapter** with the pinned llama.cpp converter. Reserve merged GGUF output for a separately named model revision. [Unsloth export] · [GGUF converter] |
| **Langfuse** | Map each Ferry run to an experiment and each example × arm × repeat to a stable item. Compare original and reproduced scores side by side. Link a SEAL candidate to its edit, training job, adapter digest and evaluation. Use the branch’s WebUI filter for ordinary chat I/O, with message content opt-in. [Implementation report] · [Langfuse ingestion] |
| **OpenLIT** | Ship a dashboard showing margin versus adapter scale per example, held-out score versus update round, and latency/token throughput by provider. Instrument the trainer separately for loss, steps and device metrics. Keep high-cardinality run IDs in traces. [OpenLIT dashboards] |
| **OpenTelemetry Collector** | Point Ferry’s existing OTLP/HTTP setting at one receiver. Export research traces to both dashboards, with credentials scoped to the Langfuse exporter. Route infrastructure and training metrics to OpenLIT. Bound queues and retries per exporter. Commit local results before export and record delivery failures separately. [Collector architecture] |

Make training and telemetry independently selectable Compose profiles. Pin images by digest and stage checkpoints, converters, recipes, datasets, licenses and notices before offline use. Bind browser ports separately to loopback by default. Keep raw tensors and full datasets in local artifacts.

## 3. Extend the dispatcher without coupling it to a training framework

| Contract | Proposed behavior |
|---|---|
| **Capability discovery** | Add authenticated `GET /v2/capabilities`. Each provider reports operation and schema versions, execution scope, backend build, runner generation, supported model/adapter formats, batch restrictions and resource limits. Advertise only combinations that pass a fixture on that build/device. Reject unknown required capabilities before scheduling. Keep v1 clients operational. |
| **Adapter identity** | Address artifacts by SHA-256. Record parent checkpoint revision, serving GGUF digest, tokenizer/template hashes, target modules, tensor names/shapes, rank, alpha/scaling convention, quantization and converter revision. Validate dimensions, finite coefficients and complete adapter selection. Verify converted logits against the training runtime within a declared tolerance. Treat DoRA and other PEFT variants as distinct capabilities requiring their own converter and parity tests. [PEFT DoRA] |
| **Request-scoped intervention** | Resolve artifact hashes to runner-local IDs under a generation lease. Bind the complete scale vector to the request, recompute its prefix and verify zero cache reuse for controlled sweeps. Reject unknown IDs, stale leases and nonzero global defaults. Stage new assets atomically, drain to idle before reload, and invalidate old leases. Keep the dispatcher’s operation allowlist. |
| **Training and promotion** | Controller schedules typed jobs on isolated workers. Workers write immutable candidate artifacts to staging. Validate and atomically register each candidate before evaluation. Promotion advances a catalog reference with a parent-digest precondition. Rollback restores the prior reference for subsequent requests. Use durable job IDs and idempotency keys so retries cannot train or promote twice. |
| **Observation provenance** | Mark every result as ordinary live request, new request on the same runner, or replay on another runtime. Record input IDs, build/device, adapter vector, cache policy, sampler, batch, seed and timing. Any runner generation change ends that comparison. Persist raw observations, compact results and missing-score reasons. |

**Proposed API example.** An existing CPU sweep remains runnable with `loaf research submit adapter-margin --wait`. A new client negotiates its provider, then submits a staged, digest-pinned manifest. The controller resolves training details and budgets from that manifest.

```http
POST /v2/runs
Authorization: Bearer <research-key>
Idempotency-Key: seal-knowledge-017

{"manifest_digest":"sha256:<64 hex digits>","requires":["train.lora/1","evaluate.heldout/1","serve.lora.scale/1"]}
```

Return `202` with run ID and status URL, `409` for a stale generation or conflicting key reuse, and `422` for an unsupported operation/artifact. Allow cancellation between candidates and mark interrupted work incomplete.

## 4. Specify the scientific experiments

**LoRA.** For conventional LoRA, effective weight at request scale s is **W(s) = W₀ + s(α/r)BA**. Record the adapter’s actual scaling rule. Score candidate tokens before sampling using **m(s) = ln p(t₁ | x,s) − ln p(t₂ | x,s)**. The branch CPU fixture measured m(0) = −4.378604 and m(1) = +6.470801, a paired change of **+10.849405 nats**. Another prompt moved in the opposite direction. Report each prompt, repeats and baseline delta. Fall back to full-vocabulary scoring when top-k omits a candidate. Preserve missing values. [Implementation report]

**SEAL.** The current policy generates candidate self-edits. For each edit, reset to the same parent checkpoint, train a temporary LoRA, and evaluate on an inner validation split. Reward the change against the unadapted baseline and record unrelated-task regression. Use successful edits to update the edit-generating policy in an outer loop, following the reference knowledge-incorporation recipe. Reserve an untouched final test split. Evaluate temporary candidates in the worker and confirm selected adapters on Ferry’s serving runner after conversion. Record both scores and runtimes. [SEAL reference implementation]

**Further techniques.** Add each method through a versioned provider and a conformance fixture. An instrumented llama.cpp build may advertise activation capture, ablation, substitution and steering independently. A plan binds request, prefill/decode phase, token rows, layer, tensor and byte/time budget. Refuse ambiguous mixed-batch ownership. MCPO may preview and lease one intervention for the owning chat’s next request, expiring on use, timeout or restart. Run NNsight/vLLM replays, dense weight edits and circuit tracing in isolated workers. For causal patches include clean, perturbed and sham controls. For circuit graphs pin the transcoder and report replacement fidelity. [NNsight batching] · [Circuit tracing]

## 5. Acceptance gates

1. **Serving regression.** Automate the CPU fixture offline during ordinary streaming. Assert stable serving container IDs, zero global scales, identical reference stream and paired margin drift ≤ 10⁻⁴ nats on the pinned CPU build. Reject partial scales and stale leases. Restore on a second compatible host and publish the observed drift.
2. **Observability.** Send the reference 18 measurements to both UIs through one collector. Verify item IDs and margins in Langfuse and OpenLIT. Disable either destination mid-run and confirm durable local results, continued serving and bounded export retries.
3. **Training and self-adaptation.** Train, convert, stage, evaluate and roll back one LoRA offline. Run one SEAL outer iteration with at least two candidates, disjoint splits and a baseline. Recover from worker interruption without duplicate promotion. Report negative results and conversion drift.
4. **Capability promotion.** Qualify CPU, CUDA and ROCm independently. For probes measure latency, throughput and peak memory with instrumentation disabled, armed-idle and active. Demonstrate isolation under concurrent streams before enabling shared-batch operations. Publish measured limits in the capability response.

[original proposal]: https://github.com/lfech/local-ai-ferry/blob/82cb95d80f63f84d1c5347aa7daa4239d5fafb7a/docs/proposals/llm-research/llm-research.md
[implementation plan]: https://github.com/lfech/local-ai-ferry/blob/82cb95d80f63f84d1c5347aa7daa4239d5fafb7a/docs/proposals/llm-research/llm-research-todos.md
[implementation report]: https://github.com/lfech/local-ai-ferry/blob/82cb95d80f63f84d1c5347aa7daa4239d5fafb7a/docs/proposals/llm-research/llm-research-report.md
[Operating guide]: https://github.com/lfech/local-ai-ferry/blob/82cb95d80f63f84d1c5347aa7daa4239d5fafb7a/docs/research.md
[Unsloth export]: https://unsloth.ai/docs/basics/inference-and-deployment/saving-to-ollama
[GGUF converter]: https://github.com/ggml-org/llama.cpp/blob/master/convert_lora_to_gguf.py
[Langfuse ingestion]: https://langfuse.com/integrations/native/opentelemetry
[OpenLIT dashboards]: https://github.com/openlit/openlit/blob/main/docs/latest/openlit/dashboards/overview.mdx
[Collector architecture]: https://opentelemetry.io/docs/collector/architecture/
[PEFT DoRA]: https://huggingface.co/docs/peft/package_reference/lora_variant_dora
[SEAL reference implementation]: https://github.com/Continual-Intelligence/SEAL/tree/main/general-knowledge
[NNsight batching]: https://nnsight.net/documentation/modeling/vllm/batching/
[Circuit tracing]: https://github.com/decoderesearch/circuit-tracer
