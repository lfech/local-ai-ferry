# Live model research: specification

Specification · 3–4 December 2026 · branch `llm-research` · [To-do](llm-research-todo.md) ·
[Report](llm-research-report.md) · [Operating guide](../../../research.md)

## Goal of this proposal

Extend Local AI Ferry into an offline, commercially usable LLM research workbench built on open-source tools. Let engineers and authorized agents start and stop experiments while Open WebUI continues serving from the same resident model. On supported inference backends, capture request-level telemetry, probe activations, and apply reversible, request-scoped interventions to activations or effective weights. Record the model, runtime, inputs, intervention, and measured effect so experiments can be reproduced after transfer to another offline host. Deliver one offline workbench for observing ordinary chats, testing interventions on Ferry’s resident model, and training candidate updates in a separate worker.

## Architecture decision

Keep Open WebUI and the inference server running. Start and stop an optional research controller independently. Put the operation that reads or changes a tensor inside the runner that owns it. Put experiment design, scheduling and artifact storage in the controller. An experiment records whether it observed a live request, issued a new request to the same runner, or replayed a prompt on another runtime. These are scientifically different claims.

**Already running stock Ollama:** attach for API-level observation where traffic is already instrumented, or issue new measured requests. There is no documented Ollama chat API for registering arbitrary activation hooks on a resident model. Exact Ollama tensor capture requires one-time provisioning of a compatible instrumented runner and a model reload. Verify the actual runner selected by Ferry’s pinned Ollama build. A standalone llama-server using the same file is a different process. [Ollama chat API](https://docs.ollama.com/api/chat) · [Ollama scheduler](https://github.com/ollama/ollama/blob/main/server/sched.go)

For commercial/internal packaging, track the license of every pinned code dependency, base checkpoint, adapter and trained feature dictionary. Add the research frameworks when a specific experiment requires them.

## Research findings and the interfaces worth supporting

| Research direction | What the published work or implementation does | Ferry implication |
|---|---|---|
| Interventions during batched inference | NNsight’s vLLM integration carries interventions into the worker. Request-to-token spans change as the scheduler batches prefill and decode. Captured tensor views may be overwritten by later kernels. | Specify the request, layer, token position and decode step. Copy only values that must survive that step. Use an optional pinned NNsight/vLLM backend for complex patches. [NNsight batching internals](https://nnsight.net/documentation/modeling/vllm/batching/) |
| Reversible control of a quantized model | llama-server accepts per-request scales for preloaded adapters. Different configurations can reduce batching efficiency. The ggml evaluation callback can select intermediate tensors for observation. | Start with adapter scale sweeps. Add selective reads separately. Treat arbitrary tensor writes as backend-specific development. [Server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) · [Callback example](https://github.com/ggml-org/llama.cpp/tree/master/examples/eval-callback) |
| Causal patching and component interactions | Recent work examines which conclusions interventions support and how interactions among mediators affect patching results. A single positive patch does not uniquely identify a mechanism. | Support paired clean/perturbed inputs, sham patches, joint patches, fixed metrics and prompt sets. Report per-example effects so an average cannot hide reversals. [Causality is Key, 2026](https://arxiv.org/abs/2602.16698) · [Multiple Mediators, 2026](https://arxiv.org/abs/2606.27510) |
| Feature-level circuit tracing | Attribution graphs use a learned replacement model to propose paths from input features to output logits. Researchers use interventions to investigate those paths. | Add an offline graph-analysis job for explicitly supported checkpoint/transcoder pairs. Store graph, pruning settings, replacement-model fidelity and follow-up intervention results. Label graphs as approximations. [Methods](https://transformer-circuits.pub/2025/attribution-graphs/methods.html) · [Open implementation](https://github.com/decoderesearch/circuit-tracer) |
| Direct parameter edits | PyTorch supports forward passes with temporary parameter overrides. ROME studies targeted rank-one updates to weights. | Offer dense weight deltas in a dedicated research worker, recording matrix name and delta digest. Measure target, paraphrase and unrelated prompts. Never apply a global matrix write during shared serving. [Functional call](https://docs.pytorch.org/docs/stable/generated/torch.func.functional_call.html) · [ROME](https://rome.baulab.info/) |

## Decisions

### Decisions for the author

| # | Question | Recommendation | Alternative | Specification impact |
| --- | --- | --- | --- | --- |
| D1 | Command names for experiments. The proposal fixes `loaf run\|stop\|restart research` for the controller. | `loaf experiment submit\|list\|show\|cancel\|export\|reproduce`. `submit` avoids a second meaning of "run". | `loaf research …` subcommands next to `loaf run research`, which gives two spellings for one area. | architecture.md *CLI and Compose profiles* |
| D2 | When does the research backend start? | With the serving profile, in the same Compose `up`, when `[research] enabled = true`, like MCPO and SearXNG. Only the controller has its own lifecycle. | A separate `loaf run research-backend`, which adds another command and puts the provider in WebUI only part of the time. | architecture.md profile table |
| D3 | Which llama-server binary? | The one in `loaf/ollama-offline`: llama.cpp `b12651` plus Ollama's compatibility loader. It moves with the pinned Ollama release. | A separately built, unpatched upstream image pinned on its own: one more image and recipe to maintain. | architecture.md images |
| D4 | Where do the research model and adapters live? | A new `NAMESPACE-research` volume, staged by `loaf download research` from a versioned recipe with SHA-256 checksums. A base model from the Ollama store (`ollama:NAME`, resolved through its manifest to the blob) can follow as a second step. The blob name is the file's SHA-256 (seen for the test model), so a recipe digest identifies the model in either place. | Only the Ollama store, with adapters as Modelfile `ADAPTER` blobs. This ties adapters and experiment fixtures to Ollama's model format and its `download` and `export` steps. | architecture.md storage, backup table |
| D5 | What do `loaf stop PROFILE` and `loaf restart PROFILE` do to the controller? | Stop it with the backend, like the terminal server. Its runner handles end with the backend's lifetime anyway. `loaf restart` without a target does not recreate the controller. | Leave it running without a runner, so that every job fails. | architecture.md *CLI and Compose profiles* |
| D6 | Backup types | `research`: the volume without `runs/`, which covers recipes, assets, manifests and compact results. It belongs to the default set when research is enabled. `research-runs`: raw observations, opt-in only. `--no-research` leaves research out. | One type with an option, which makes restore selection less clear. | architecture.md backup table |
| D7 | Controller image | A new `loaf/research` image from the `python:3.12-slim-trixie` base that MCPO uses, pinned by digest, so backups share its layers. MCPO's Dockerfile names that base by tag only today. Standard library only, non-root, no Docker socket. | Reuse an existing image with Python, which ties the controller to WebUI or MCPO releases. | architecture.md images |
| D8 | Recipes | Use the CPU reference recipe `stories15m-moe-shakespeare` for tests and the default: `ggml-org/stories15M_MOE` at `b6dd737`, MIT, 73 MB model plus 16 MB adapter. The author picks the GPU chat recipe after a license review. The candidates are Qwen2.5-7B-Instruct with `ggml-org/LoRA-Human-Like-Qwen2.5-7B-Instruct-F16-GGUF` or `…-Coder-…` (692 MB adapters, license not stated on the cards). Do not ship "abliterated" adapters. | Ship only the GPU recipe, which makes the tests slow and GPU-bound. | testing.md research suite |
| D9 | One GPU, two resident copies | `[research] device = cpu\|gpu` with `cpu` as the default. With `gpu`, run and status say that Ollama and the backend each load their own copy, and the docs explain how to pick the resident backend. Nothing unloads Ollama automatically. | Stop or limit Ollama automatically, which breaks ordinary use. | architecture.md *Model storage and serving* |
| D10 | Reachability | No published port. The controller listens on `127.0.0.1` inside its container. `loaf` reaches it with `docker compose exec`, as the WebUI settings sync already does. This keeps "WebUI is the only service with a published host port". | A loopback host port for scripts, which contradicts the architecture. | none |

### Proposal "llm-research-todos.md" decisions

D1. Take the alternative with a coherent naming.
D2. The research backend should go up when "[research] enabled = true" and it should be inactive on normal startup, so it can be injected later.
D3. Do it in the existing ollama-offline and ollama-online.
D4. Research should use only the already downloaded ollama models. The research will just hook into the running ollama.
D5. Stop it with the backend.
D6. Make two volumes for research configuration and one for research runs and observations.
D7. As proposed, not the alternative.
D8. As proposed, not the alternative.
D9. Apply research hookings, config and patches and then reload the backend to enable research and use one copy of the models only. This is the goal. If the experiments can then be hot-plugged, this would be awesome, so the research can just run per default and later somebody can start research without restarting the backend.
D10. Make the reachability configurable.

Maybe it is better to customize the ollama offline and online images with a research dispatcher that normally runs nothing, exposes a port and can be attached to or called by the research container to run experiments. Once "[research] enabled = true" this dispatcher would set it's hooks into the ollama runner and then be available to the just started research container to inject stuff.

### Decisions as implemented

| Decision | Implementation |
| --- | --- |
| D1 coherent naming | `loaf run\|stop\|restart research` for the controller, and `loaf research submit\|list\|show\|cancel\|export\|reproduce\|runners` for experiments. `loaf download research` stages recipes, and `loaf setup research-key` creates the key. |
| D2 inactive until enabled | Without `[research] enabled`, no overlay applies and the hook passes through. When enabled, the dispatcher runs; the controller starts only with `loaf run research`. |
| D3 in the Ollama images | The hook and the dispatcher are in the shared `runtime` stage, so `loaf/ollama-offline` (offline and online serving) and `loaf/ollama-online` carry them. The image gains Python 3 (about 30 MB). |
| D4 Ollama models only | A recipe names its base model by the SHA-256 of the weights blob in the Ollama store; `model-examples/models.research.ini` downloads it. Adapters live in the research volume. |
| D5 stop with the backend | `stop PROFILE`, `stop` and `restart PROFILE` stop the controller; `run PROFILE` keeps it. |
| D6 two volumes | `NAMESPACE-research` (recipes, adapters, runner hooks, manifests) and `NAMESPACE-research-runs` (runs). Backup types `research` (default when enabled) and `research-runs` (with `include_runs_in_backup`). |
| D7 controller image | `python:3.12-slim-trixie` pinned by digest, standard library only, no Docker socket. **Deviation:** it runs as root with every capability dropped except `DAC_OVERRIDE`, like the terminal server, because the Compose secret keeps the project user's owner-only mode. |
| D8 recipes | The CPU reference recipe `stories15m-moe-shakespeare` (MIT, pinned revision and SHA-256) and the `adapter-margin` experiment with three arms and two examples. |
| D9 one model copy | Experiments use Ollama's runner; staging plus a reload adds adapters without restarting the backend. |
| D10 reachability | `[research] api_port` blank keeps the API inside the container, reached with `loaf research`. A port publishes it on `api_bind_address` through a bridge without IP masquerading. |

### Settings as implemented

`[research] enabled` is the master switch. With `false`, loaf behaves as plain loaf: the Ollama image keeps the
research hook, which passes runners through, and no dispatcher runs. With `true`, each service has a
`[research.<service>]` section whose `enabled` is `false`, `true` (starts with `loaf run offline|online`) or
`manual` (starts with `loaf run research`). Langfuse and OpenLIT become **loaf-managed** services (author's
choice).

| Section | Keys |
| --- | --- |
| `[research]` | `enabled` (master, shipped `true`), `secret_file`, `recipes`, `include_in_backup` |
| `[research.controller]` | `enabled` (`manual`), `api_port`, `api_bind_address`, `include_runs_in_backup` |
| `[research.telemetry]` | `enabled` (`false`), `retry_seconds` (120, 5–3600) |
| `[research.langfuse]` | `enabled` (`false`), `port` (3200), `bind_address`, `secret_file` (`config/research-langfuse.env`), `include_in_backup` |
| `[research.openlit]` | `enabled` (`false`), `port` (3300), `bind_address`, `secret_file` (`config/research-openlit.env`), `include_in_backup` |

`config.py` maps a dotted section to the field prefix `research_controller_` and so on.

## Preserve the verified baseline

Ferry’s Ollama image already hooks its own llama.cpp runner. Open WebUI and research requests share one resident inference model. Preloaded LoRAs default to scale zero. A sweep supplies every adapter scale explicitly per request. A new adapter requires staging and an idle model reload. Starting or stopping the controller leaves serving containers running. [Implementation report]

Retain opt-in research, `loaf run|stop|restart research`, existing `loaf research` commands and v1 manifests. Keep bearer-authenticated control internal unless explicitly published, the controller free of Docker access, Ollama’s research mount read-only, and the separate `research` and `research-runs` backup types. Starting the controller must never pull a model or allocate a second inference copy. Training and replay workers declare their own RAM/VRAM budgets. [Operating guide]

## Integrate the three applications

| Component | Proposed responsibility and interface |
|---|---|
| **Unsloth Studio + worker** | Studio configures interactive LoRA/QLoRA runs. A pinned worker uses the Python API for automated jobs against the exact upstream trainable checkpoint. Save PEFT adapter, trainer configuration, seed and metrics. For live sweeps, convert the **separate adapter** with the pinned llama.cpp converter. Reserve merged GGUF output for a separately named model revision. [Unsloth export] · [GGUF converter] |
| **Langfuse** | Map each Ferry run to an experiment and each example × arm × repeat to a stable item. Compare original and reproduced scores side by side. Link a SEAL candidate to its edit, training job, adapter digest and evaluation. Use the branch’s WebUI filter for ordinary chat I/O, with message content opt-in. [Implementation report] · [Langfuse ingestion] |
| **OpenLIT** | Ship a dashboard showing margin versus adapter scale per example, held-out score versus update round, and latency/token throughput by provider. Instrument the trainer separately for loss, steps and device metrics. Keep high-cardinality run IDs in traces. [OpenLIT dashboards] |
| **OpenTelemetry Collector** | Point Ferry’s existing OTLP/HTTP setting at one receiver. Export research traces to both dashboards, with credentials scoped to the Langfuse exporter. Route infrastructure and training metrics to OpenLIT. Bound queues and retries per exporter. Commit local results before export and record delivery failures separately. [Collector architecture] |

Make training and telemetry independently selectable Compose profiles. Pin images by digest and stage checkpoints, converters, recipes, datasets, licenses and notices before offline use. Bind browser ports separately to loopback by default. Keep raw tensors and full datasets in local artifacts.

## Extend the dispatcher without coupling it to a training framework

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

## Specify the scientific experiments

**LoRA.** For conventional LoRA, effective weight at request scale s is **W(s) = W₀ + s(α/r)BA**. Record the adapter’s actual scaling rule. Score candidate tokens before sampling using **m(s) = ln p(t₁ | x,s) − ln p(t₂ | x,s)**. The branch CPU fixture measured m(0) = −4.378604 and m(1) = +6.470801, a paired change of **+10.849405 nats**. Another prompt moved in the opposite direction. Report each prompt, repeats and baseline delta. Fall back to full-vocabulary scoring when top-k omits a candidate. Preserve missing values. [Implementation report]

**SEAL.** The current policy generates candidate self-edits. For each edit, reset to the same parent checkpoint, train a temporary LoRA, and evaluate on an inner validation split. Reward the change against the unadapted baseline and record unrelated-task regression. Use successful edits to update the edit-generating policy in an outer loop, following the reference knowledge-incorporation recipe. Reserve an untouched final test split. Evaluate temporary candidates in the worker and confirm selected adapters on Ferry’s serving runner after conversion. Record both scores and runtimes. [SEAL reference implementation]

**Further techniques.** Add each method through a versioned provider and a conformance fixture. An instrumented llama.cpp build may advertise activation capture, ablation, substitution and steering independently. A plan binds request, prefill/decode phase, token rows, layer, tensor and byte/time budget. Refuse ambiguous mixed-batch ownership. MCPO may preview and lease one intervention for the owning chat’s next request, expiring on use, timeout or restart. Run NNsight/vLLM replays, dense weight edits and circuit tracing in isolated workers. For causal patches include clean, perturbed and sham controls. For circuit graphs pin the transcoder and report replacement fidelity. [NNsight batching] · [Circuit tracing]

## Acceptance gates

1. **Serving regression.** Automate the CPU fixture offline during ordinary streaming. Assert stable serving container IDs, zero global scales, identical reference stream and paired margin drift ≤ 10⁻⁴ nats on the pinned CPU build. Reject partial scales and stale leases. Restore on a second compatible host and publish the observed drift.
2. **Observability.** Send the reference 18 measurements to both UIs through one collector. Verify item IDs and margins in Langfuse and OpenLIT. Disable either destination mid-run and confirm durable local results, continued serving and bounded export retries.
3. **Training and self-adaptation.** Train, convert, stage, evaluate and roll back one LoRA offline. Run one SEAL outer iteration with at least two candidates, disjoint splits and a baseline. Recover from worker interruption without duplicate promotion. Report negative results and conversion drift.
4. **Capability promotion.** Qualify CPU, CUDA and ROCm independently. For probes measure latency, throughput and peak memory with instrumentation disabled, armed-idle and active. Demonstrate isolation under concurrent streams before enabling shared-batch operations. Publish measured limits in the capability response.

## Proposed specification changes

These changes are drafted but not applied, because `docs/specification/` needs the author's own edit.

- **architecture.md, new section "Live model research"** after *Web search*. `[research] enabled = true`
  makes the Ollama serving containers start every model runner through the research hook. The shared
  `runtime` stage of both Ollama images installs the hook as `/usr/lib/ollama/llama-server` in front of the
  bundled binary.
  - With research on, the hook adds the adapters staged for the runner's weights at global scale 0, and the
    metrics endpoint. With research off, it runs the binary unchanged.
  - The serving container then runs the research dispatcher. It forwards an allowlist of the hooked
    runners' endpoints over the internal `research-control` network. It refuses requests that change a
    runner's global state and adapter selections that leave out a loaded adapter.
  - The optional `research-controller` service is in profile `research`. It starts only with
    `loaf run research`, with Compose `--no-deps`, and stops with a stopped or restarted serving profile.
  - The controller runs from `loaf/research` without Docker access, as root without capabilities except
    `DAC_OVERRIDE`, which it needs to read the owner-only key. It records runs in `NAMESPACE-research-runs`.
    Recipes, adapters, manifests and runner hooks live in `NAMESPACE-research`.
  - Its API stays inside the container unless `[research] api_port` publishes it. With
    `[research] otlp_endpoint` it exports runs as OTLP traces through `otlp_network`.
- **architecture.md, images:** add `loaf/research` to the image list.
- **architecture.md, backup table:** add two types.
  - `research`: the research volume. It restores into a new or empty volume, also in another namespace,
    and belongs to `volumes`.
  - `research-runs`: the runs volume, opt-in through `[research] include_runs_in_backup`. It restores into
    a new or empty volume.
- **testing.md:** a research suite gated by `[tests] run_research_tests`. It builds the images, pulls
  `hf.co/ggml-org/stories15M_MOE:F16`, stages the reference recipe, runs and reproduces `adapter-margin`
  while WebUI streams, and checks the container IDs. The steps are those of the experiments in this report.
- In `testing.md`, document the CPU research gate, `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1`,
  `[tests] run_research_tests`, the managed destination images, and the same-host namespace restore.
- In `architecture.md`, the research section drafted in the
  [earlier report](#proposed-specification-changes), plus API v2, qualification, identity records, mirrored
  staging and the controller's place in `compose.yml`.
- In `architecture.md`, the line "an account at its limit first gives up one of its own idle containers"
  now means a container without running work, without the `idle_seconds` wait.
- In `architecture.md`, the collector in the `research` profile, the internal telemetry and database
  networks, the loopback-default browser ports, and the separate destination archives with credentials.

[Implementation report]: https://github.com/lfech/local-ai-ferry/blob/82cb95d80f63f84d1c5347aa7daa4239d5fafb7a/docs/proposals/llm-research/llm-research-report.md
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
