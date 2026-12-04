# Live model research in Local AI Ferry

Development proposal · 3 December 2026 · [Ferry baseline 8ba35f6](https://github.com/lfech/local-ai-ferry/tree/8ba35f6)

## Goal of this proposal
Extend Local AI Ferry into an offline, commercially usable LLM research workbench built on open-source tools. Let engineers and authorized agents start and stop experiments while Open WebUI continues serving from the same resident model. On supported inference backends, capture request-level telemetry, probe activations, and apply reversible, request-scoped interventions to activations or effective weights. Record the model, runtime, inputs, intervention, and measured effect so experiments can be reproduced after transfer to another offline host.

## Architecture decision

Keep Open WebUI and the inference server running. Start and stop an optional research controller independently. Put the operation that reads or changes a tensor inside the runner that owns it. Put experiment design, scheduling and artifact storage in the controller. An experiment records whether it observed a live request, issued a new request to the same runner, or replayed a prompt on another runtime. These are scientifically different claims.

**First release:** use a pinned, unmodified llama-server, a compatible GGUF and one preloaded LoRA adapter. Register this server as an additional OpenAI-compatible provider in Open WebUI during provisioning. Send experimental requests directly to its native completion API. Ordinary chats selecting that provider and research requests can use one resident model. Chats selecting Ollama still use Ollama. On a one-GPU machine, choose the intended resident backend before the session and avoid silently loading a second copy. No switch of server or model can preserve an in-flight generation. [Open WebUI connections](https://docs.openwebui.com/getting-started/quick-start/connect-a-provider/) · [llama-server API](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)

**Already running stock Ollama:** attach for API-level observation where traffic is already instrumented, or issue new measured requests. There is no documented Ollama chat API for registering arbitrary activation hooks on a resident model. Exact Ollama tensor capture requires one-time provisioning of a compatible instrumented runner and a model reload. Verify the actual runner selected by Ferry’s pinned Ollama build. A standalone llama-server using the same file is a different process. [Ollama chat API](https://docs.ollama.com/api/chat) · [Ollama scheduler](https://github.com/ollama/ollama/blob/main/server/sched.go)

## Research findings and the interfaces worth supporting

| Research direction | What the published work or implementation does | Ferry implication |
|---|---|---|
| Interventions during batched inference | NNsight’s vLLM integration carries interventions into the worker. Request-to-token spans change as the scheduler batches prefill and decode. Captured tensor views may be overwritten by later kernels. | Specify the request, layer, token position and decode step. Copy only values that must survive that step. Use an optional pinned NNsight/vLLM backend for complex patches. [NNsight batching internals](https://nnsight.net/documentation/modeling/vllm/batching/) |
| Reversible control of a quantized model | llama-server accepts per-request scales for preloaded adapters. Different configurations can reduce batching efficiency. The ggml evaluation callback can select intermediate tensors for observation. | Start with adapter scale sweeps. Add selective reads separately. Treat arbitrary tensor writes as backend-specific development. [Server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) · [Callback example](https://github.com/ggml-org/llama.cpp/tree/master/examples/eval-callback) |
| Causal patching and component interactions | Recent work examines which conclusions interventions support and how interactions among mediators affect patching results. A single positive patch does not uniquely identify a mechanism. | Support paired clean/perturbed inputs, sham patches, joint patches, fixed metrics and prompt sets. Report per-example effects so an average cannot hide reversals. [Causality is Key, 2026](https://arxiv.org/abs/2602.16698) · [Multiple Mediators, 2026](https://arxiv.org/abs/2606.27510) |
| Feature-level circuit tracing | Attribution graphs use a learned replacement model to propose paths from input features to output logits. Researchers use interventions to investigate those paths. | Add an offline graph-analysis job for explicitly supported checkpoint/transcoder pairs. Store graph, pruning settings, replacement-model fidelity and follow-up intervention results. Label graphs as approximations. [Methods](https://transformer-circuits.pub/2025/attribution-graphs/methods.html) · [Open implementation](https://github.com/decoderesearch/circuit-tracer) |
| Direct parameter edits | PyTorch supports forward passes with temporary parameter overrides. ROME studies targeted rank-one updates to weights. | Offer dense weight deltas in a dedicated research worker, recording matrix name and delta digest. Measure target, paraphrase and unrelated prompts. Never apply a global matrix write during shared serving. [Functional call](https://docs.pytorch.org/docs/stable/generated/torch.func.functional_call.html) · [ROME](https://rome.baulab.info/) |

## Development TODO, in dependency order

Proposed commands and paths below describe future work. The core development-cycle TODO and architecture specification remain author-owned.

### 1. Package a reproducible backend

- [ ] Select one upstream llama.cpp commit, model revision, matching adapter and tokenizer. Record checksums, model provenance, API behavior, build options and licenses before publishing a recipe. Check the adapter’s base revision and tensor compatibility at import. Give the recipe a version independent of the experiment schema.
- [ ] Add research configuration to the working and packaged INI defaults. Keep the optional backend, controller and monitoring stack independently selectable. Follow the existing Compose override layout in `python-package/src/loaf/data/`. Start with a CPU reference recipe and one explicitly supported NVIDIA build. Record unsupported hardware/backend combinations in capability output.
- [ ] Integrate with `loaf build`, `download`, `backup` and restore. Stage images, GGUF, adapter, tokenizer/template, experiment fixtures and notices before going offline. Use immutable digests and read-only model mounts. Include the manifest in backups and make large or sensitive research outputs a separate export choice. Verify an exported project can resolve every dependency with outbound networking disabled.
- [ ] Configure the optional provider once through Ferry’s WebUI configuration machinery. Use a distinct model/provider ID and a namespace-local network address. Do not overwrite an administrator’s existing providers.

### 2. Give the controller an independent lifecycle

- [ ] Add `loaf [run|stop|restart] research`, where `restart` should loaf changed configuration parameters, through the existing CLI dispatcher. Reuse deployment, readiness and namespace locking in `deployment.py`, `readiness.py` and `locks.py`. Check the configured server identity before reporting ready. A missing backend should return a specific setup instruction.
- [ ] Scope Compose actions to the controller service. Starting against an already prepared backend must not recreate WebUI, restart inference, switch profiles or download weights. Stopping must cancel or drain controller-owned jobs only. Make repeated and concurrent start/stop calls idempotent.
- [ ] Expose backend build, model digest, supported operations and active research jobs in status. Key jobs by namespace and run ID. On runner restart, expire handles tied to its previous lifetime. On controller crash, mark in-flight runs incomplete and expire any custom hook lease at a decode boundary.

### 3. Ship a useful native experiment

- [ ] Implement a paired adapter sweep using the native per-request adapter list. Resolve adapter IDs from the active runner and record the mapping to digests. Send an explicit adapter configuration on every arm. Avoid server-wide adapter mutation.
- [ ] Supply one checked-in experiment manifest with a fixed token prefix, two single-token candidates, scale zero and a specified nonzero scale. Capture the change in their log-probability margin. Record whether scores were taken before or after sampling transformations. If a candidate is outside the returned top-k, record the measurement as unavailable or use an explicitly supported full scoring route. Never assign a missing score zero.
- [ ] Store raw observations locally plus a compact JSON result. Record model/adapter/image digests, exact input IDs, chat-template digest, seed, sampler chain, dtype/quantization, device/driver, offload settings, batch/concurrency, cache policy and backend build. Recompute the prefix for each arm when edited computation changes KV state. Separate cold and warm timings. Define numerical tolerances for a pinned platform and report drift across hardware.
- [ ] Offer OpenLIT as an optional OpenTelemetry dashboard for timing, resource usage and tool spans. Send IDs and summaries; retain large tensors and full prompts in access-controlled local artifacts. Langfuse is an alternative application-tracing UI. Neither is required to run an experiment. [OpenLIT](https://github.com/openlit/openlit) · [Langfuse](https://langfuse.com/self-hosting)

### 4. Add deep probes only behind explicit capabilities

- [ ] Introduce a versioned probe plan with named operation, runner generation ID, owning request, prefill/decode phase, token, layer, tensor selector and byte/time budget. Provide capture, ablate, substitute and steer as separately advertised capabilities. Map semantic names to tensor names per supported architecture and build.
- [ ] Prototype a dormant ggml evaluation callback on one architecture. Begin with selected reads on a dedicated, unbatched research request. Enable shared batched capture only once a probe can identify the owning token rows at each step. Fail closed on ambiguous rows. Record shapes, axes and dtype. Measure callback-disabled, armed-but-idle and active overhead separately.
- [ ] Add NNsight/vLLM as an alternative prepared provider when request-scoped intervention is the priority. Pin the full Python, accelerator and model stack as a compatible unit. Stage dependencies and checkpoints offline. Use separate model and host memory budgets. Compare within each backend first; label cross-backend studies as replays.
- [ ] Expose named experiment operations through Ferry’s existing MCPO integration so a WebUI agent can request a preview and a bounded intervention on its own next response. Bind authority to its chat and request. Implement a small runner-side bridge to apply the selected plan when WebUI sends the next request. Agent tools should receive a scoped operation API, with controller ownership of the lifecycle and runner settings.
- [ ] Add circuit-tracer and weight-editing methods as optional offline jobs. Declare checkpoint/feature-dictionary compatibility, expected memory and artifact formats per recipe. An exported edit becomes a new versioned artifact only on explicit request.

### Release milestone

On an offline host with an ordinary chat already streaming from the prepared llama-server, start the controller, run the two-arm adapter experiment, and stop the controller. Both arms must identify the same runner lifetime and base digest. Preserve the ordinary stream, its adapter configuration and both serving container IDs. Restore the bundle on a second compatible host and reproduce the recorded margin within the declared tolerance. This single scenario exercises the deployment feature users actually need while leaving deeper interpretability work independently shippable.

For commercial/internal packaging, track the license of every pinned code dependency, base checkpoint, adapter and trained feature dictionary. The first release needs only the GGUF backend and controller. Add the research frameworks when a specific experiment requires them.
