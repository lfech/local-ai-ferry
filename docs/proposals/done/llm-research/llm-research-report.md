# Live model research: report

Report · 3–4 December 2026 · branch `llm-research` · [Specification](llm-research-specification.md) ·
[To-do](llm-research-todo.md) · [Operating guide](../../../research.md)

## Implementation plan

Plan for review · 3 December 2026 · baseline `f09bb9f`

### Summary

The first release is feasible on this host with the images Ferry already builds. Experiments on
3 December 2026 found one simplification and several safety details:

- **Ferry already ships the backend.** Ollama 0.40.18 ran both tested GGUF models through its
  bundled `/usr/lib/ollama/llama-server`. That binary is llama.cpp `b12651` (`f5e6915c2`) plus Ollama's
  small load-time compatibility layer. The research backend can run that same binary from
  `loaf/ollama-offline` as its own Compose service. It needs no new backend image or download, the
  backup already carries it, and its CPU, CUDA and ROCm libraries match Ollama's.
- **The adapter defaults are unsafe as the proposal describes them.** With
  `--lora-init-without-apply`, a request without a `lora` field still gets the adapter at
  scale 1.0, and so would every ordinary WebUI chat. `--lora-scaled PATH:0` makes the base model the
  default. Every per-request override was checked.
- **Two llama-server behaviors fail open.** An empty list `lora: []` means "use the global
  setting", not "no adapter". Unknown adapter IDs are silently ignored. The controller must send
  every loaded adapter explicitly and validate the IDs.
- **Compose must scope the controller with `--no-deps`.** In a test, `up research-controller` with a
  `depends_on` on the backend recreated the backend after its definition changed, which would cut
  off ordinary chats. With `--no-deps` and no `depends_on`, both serving containers and the backend
  kept their IDs through repeated, concurrent and stop operations.
- **The milestone scenario works end to end on CPU.** Six ordinary WebUI streams ran through the
  research provider while paired adapter arms ran on the same llama-server, and all six were
  identical to the reference stream. The arms' log-probability margins were bit-identical across
  concurrent load and two backend restarts. The margin was −4.378604 at scale 0 and +6.470801 at
  scale 1.

### Feasibility evidence

All runs used a copy of `HEAD` in a temporary directory with namespace `rx`, WebUI port 3101, and
the terminal server, MCPO and web search disabled. Docker Engine 26.1.5 and Compose 2.26.1 ran on
the CPU-only WSL2 host with 4 CPUs and 7.7 GB RAM. All checks ran on 3 December 2026 between 11:20
and 12:05 CET. Probes of the default store only mounted the `loaf-ollama` volume read-only. The
default deployment's containers, volumes and image tags were not changed.

The test model is `ggml-org/stories15M_MOE` at revision `b6dd737`:
`stories15M_MOE-F16.gguf` (SHA-256 `1240dfc1…`) with the adapter `moe_shakespeare15M.gguf`
(`d1e0617d…`).

| # | Claim checked | Result | Consequence |
| --- | --- | --- | --- |
| E1 | Which runner does Ferry's pinned Ollama use? | `loaf/ollama-offline` (Ollama 0.40.18) logs "using llama-server for model". It runs `/usr/lib/ollama/llama-server --port <random> --host 127.0.0.1 -np 1 --no-jinja --chat-template chatml -c <model num_ctx> …`. Ollama's `LLAMA_CPP_VERSION` is `b12651` = `f5e6915c2`, and `llama/compat/` adds load-time hooks. | Ollama's runner cannot be attached: its port is random, it listens only on loopback inside the container and Ollama controls its lifetime. Its binary can be reused (D3). |
| E2 | Does the bundled llama-server run standalone from Ferry's image? | Yes. It ran read-only with `/tmp` on tmpfs. `/props.build_info` = `b1-f5e6915c2`. | No new backend image. |
| E3 | Can it read a model directly from the Ollama store? | Yes. The stored `Qwen3-4B-Chat` blob (GGUF v3, qwen3) loaded read-only via mmap with 0.7 GB RSS and its embedded Jinja template (tools supported). It generated 8.6 tokens/s on 4 CPUs. | Supports D4's second step. Ollama disables mmap on CPU, so the two processes do not share page cache there. |
| E4 | Global adapter default | With `--lora-init-without-apply`, `GET /lora-adapters` shows scale 1.0, and a request without `lora` gets the adapter (logprob of " little" −1.0042 vs. −0.6477 for the base model). With `--lora-scaled PATH:0.0`, a request without `lora` gets the base model, and per-request scales 0, 0.5 and 1 give three distinct distributions. | The backend starts with `--lora-scaled PATH:0`. |
| E5 | Fail-open request forms | `lora: []` uses the global setting. `lora: [{"id": 7, …}]` for a missing ID is accepted and ignored. | The controller sends every loaded adapter with an explicit scale and rejects unknown IDs. |
| E6 | Global mutation | `POST /lora-adapters` is enabled and changes the default for every chat. WebUI's `/openai/{path}` passthrough is disabled unless `ENABLE_OPENAI_API_PASSTHROUGH=true`. | Pin the passthrough off in Compose. The controller never posts there. Status fails when any global scale is not 0. |
| E7 | Access control | With `--api-key-file`, every endpoint returns 401 without the key except `/health`. | Healthcheck on `/health`. One key for WebUI and the controller, in a secret, on internal networks only. |
| E8 | Scores | `n_probs` works up to the full vocabulary (32,000 entries in 0.39 s on the tiny model). The default values are pre-sampling log-probabilities. `post_sampling_probs: true` returns post-sampling probabilities: under greedy decoding, one token with p = 1. Token-ID prompts, `/tokenize`, `/detokenize`, `/apply-template`, `cache_prompt: false` and `timings.cache_n` all work. `/v1/chat/completions` accepts `lora` and returns `logprobs`. | Measure from top-k first, and use the full vocabulary only as an explicitly recorded fallback. Record the input IDs. Check `cache_n == 0`. |
| E9 | Runner lifetime | `/props.media_marker` (for example `<__media_KnCN9…__>`) changed on every process restart. It is undocumented. | Use it as the lifetime nonce, with a test that fails if upstream changes it. Docker-side identity comes from `loaf`. |
| E10 | Compose scoping | `up --no-deps research-controller` and `rm -sf research-controller` left `ollama-offline`, `open-webui` and the backend with the same IDs. Two concurrent identical `up` calls both returned 0 and kept the container. Without `--no-deps`, and with `depends_on` on the backend, Compose **recreated the backend** after its definition changed. | `--no-deps`, no `depends_on`. Readiness and identity checks of the backend happen in `loaf`. |
| E11 | WebUI provider storage | WebUI 0.13.4 stores `openai.api_base_urls` and `openai.api_keys` as parallel lists, with `openai.api_configs` keyed by index. A fresh volume already holds the upstream placeholder `https://api.openai.com/v1` with an empty key. A missing config entry counts as enabled. | The sync appends Ferry's entry and disables an untouched placeholder through its config entry, without deleting or editing other providers. |
| E12 | WebUI integration | After a direct database write in the running WebUI, `/api/models` listed `research.research-stories15m` in 0.36 s with no restart. WebUI's model filter, read in the source but not tested with a user account, shows models without a model entry **only to administrators** until they grant access. | Registration needs no WebUI restart. Research models start admin-only. |
| E13 | Shared runner, ordinary chat | Six WebUI streams of up to 200 tokens at temperature 0 were identical to the reference while adapter arms ran on the same server (`-np 2`). The arms' margins had min = max. | The milestone's "preserve the ordinary stream" claim holds on CPU. |
| E14 | Native adapter sweep | "Look in thy glass" → candidates " in" (297) and " was" (471), both single-token continuations. Margin log p(in) − log p(was): −4.378604 at scale 0 and +6.470801 at scale 1, an effect of 10.849405 nats. Identical after two backend restarts. | The checked-in manifest. On-platform tolerance can be tight (≤ 1e-4 nats). |
| E15 | Request-scoped adapters from WebUI | WebUI's `custom_params` pass `lora` through. The same chat changed from the base story to Shakespeare-style text. WebUI can forward chat IDs to providers and tool servers (`ENABLE_FORWARD_USER_INFO_HEADERS`). | Adapter presets in WebUI need no bridge. Chat-bound leases are possible later (G3). |
| E16 | Adapter compatibility at import | A standard-library GGUF reader of about 40 lines checked architecture, hyperparameters and all 43 `lora_a`/`lora_b` pairs against base shapes, with no mismatches. The adapter's own base-model metadata is weak (`content/stories15M_MOE`). | Check in `loaf`. The recipe records the base digest explicitly. |
| E17 | Stock Ollama path | `/api/generate` accepts `logprobs` and `top_logprobs` and returns token strings and bytes, without token IDs. Unknown options such as `lora` are silently ignored. | Ollama supports only API-level measured requests, with no token IDs. Adapter experiments need the research backend. |
| E18 | Eval callback in the server at the pinned commit | At `b12651`, `common_params.cb_eval` reaches the context through `common_init_from_params`, which `server_context::load_model` calls. A 30-line patch to `tools/server/server.cpp` set a callback from environment variables. The CPU build took about 5 minutes and produced an 18.6 MB static binary, which ran with the libraries of `loaf/ollama-offline`. The armed callback captured `l_out-3` read-only: `[288, 5]` at prefill, `[288, 1]` per decode step, and **`[288, 10]` and `[288, 2]` when two requests shared a batch**. Generated text was identical with the callback off, dormant and armed. Decode speed on the tiny model was 427–474 tokens/s off, 450–456 dormant (one outlier at 49, caused by host load) and 390–425 armed. | The proposal's fail-closed rule is necessary: a captured tensor mixes the rows of every request in the batch. Overhead has to be measured on a real model and on CUDA. |

Not checked here: GPU behavior (no GPU), restore on a second host, OpenLIT/Langfuse, NNsight/vLLM,
circuit-tracer and weight editing.

### Risks and unverified assumptions

- **GPU:** not tested. This covers CUDA and ROCm use of the bundled llama-server outside Ollama, VRAM
  for two resident copies, and whether `--fit` or offload logs are enough for status.
- **Coupling to Ollama:** an Ollama upgrade moves the llama.cpp commit. Its compatibility layer can
  change Ollama-published models in memory at load time. Recipes record the expected `build_info`;
  runs record the actual one, and reproduction across Ollama upgrades is reported as drift.
- **Undocumented behavior:** the lifetime nonce (E9) and the adapter semantics (E4, E5) are
  undocumented upstream behavior. Pin them with Docker tests that fail when upstream changes.
- **WebUI upgrades** can change how providers are stored (E11) or how model visibility works (E12).
  Ferry's existing settings-sync tests are the model for these tests.
- **Second host:** reproduction on another host is not verified. On this host, reproduction was exact
  across restarts and concurrent load.
- **Side observation, outside this plan:** the stored `Qwen3-4B-Chat` declares `num_ctx 40960`,
  which overrides `OLLAMA_CONTEXT_LENGTH`. On this CPU-only 7.7 GB host, Ollama's runner for it was
  OOM-killed during a probe.

### Appendix: verified request shapes

```text
# Backend arguments (E4, E7)
llama-server --model M.gguf --lora-scaled A.gguf:0 --api-key-file /run/secrets/research-key \
  --offline --no-webui --metrics -np 2 -c 4096 --host 0.0.0.0 --port 8080 --alias MODEL

# One arm (E5, E8)
POST /completion  Authorization: Bearer KEY
{"prompt": [1, 7419, 297, 13874, 12917], "n_predict": 1, "n_probs": 20, "temperature": 0,
 "cache_prompt": false, "lora": [{"id": 0, "scale": 1.0}]}
-> completion_probabilities[0].top_logprobs[*].{id, token, logprob}, timings.cache_n, id_slot,
   generation_settings.lora

# Identity (E9)
GET /props -> build_info "b1-f5e6915c2", model_path, media_marker (changes per process start)
GET /lora-adapters -> [{"id": 0, "path": "...", "scale": 0.0}]
```

## Implementation report

Report · 3 December 2026 · branch `llm-research`

This report covers the first implementation of the author's decisions D1–D10, the evaluation of the
research dispatcher approach, and experiments that couple research runs and ordinary chats to the
observability tools Langfuse and OpenLIT. Ollama and Open WebUI keep serving throughout.

### Result

The dispatcher approach works on CPU. A research hook in Ferry's own Ollama image lets experiments use the
runner that Ollama already loaded for ordinary chats, so only one copy of each model exists (D4, D9). The
author proposed this approach in place of the separate llama-server of the plan.

- **Hook.** Ollama 0.40.18 starts its runner, llama-server, through `/usr/lib/ollama/llama-server`. The image
  now installs `research-runner` at that path and moves the real binary to `llama-server-ollama`. Without
  `[research] enabled = true`, the hook only `exec`s the real binary. With it, a model runner also gets
  `--metrics` and, for each adapter staged for that model's weights, `--lora-scaled ADAPTER:0`. The runner
  keeps its PID, so Ollama supervises it as before.
- **Dispatcher.** The serving Ollama container starts `research-dispatcher.py` with research enabled. It finds
  hooked runners in `/proc`, identifies each lifetime as `PID-starttime`, maps Ollama models to their weight
  blobs and forwards an allowlist of runner endpoints to the controller over the internal
  `research-control` network: `props`, `lora-adapters`, `slots`, `metrics` and `health` for reading, and
  `completion`, `tokenize`, `detokenize` and `apply-template` for posting. It refuses anything else,
  including `POST /lora-adapters`. It also refuses an adapter selection that leaves out a loaded adapter or
  names an unknown one, because llama-server would silently use the global scale there.
- **Hot plug.** The controller starts and stops at any time without touching Ollama or WebUI. A runner that
  started before its adapters were staged is reloaded at the model's next idle moment through Ollama's own
  `keep_alive: 0`, without a container restart.
- **Controller.** The standard-library controller in the new `loaf/research` image runs adapter sweeps and
  records every run in the runs volume. Each run has its manifest, recipe, environment, gzip-compressed raw
  responses and a compact result. The controller supports reproduction against an earlier run and exports to
  OTLP.

Measured on the CPU-only WSL2 host (4 CPUs, 7.7 GB RAM), namespace `rx`, model `stories15M_MOE` F16 pulled
with Ollama as `hf.co/ggml-org/stories15M_MOE:F16`, Shakespeare adapter:

| Check | Result |
| --- | --- |
| Margin log p(" in") − log p(" was"), "Look in thy glass" | −4.378604 base, −0.965217 at scale 0.5, +6.470801 at scale 1. These equal the standalone llama-server values of the plan. |
| Second example, " little" vs " king" | +5.968401 base, +4.473522 with the adapter: the adapter reverses the direction of the first example. |
| Repeats, reproduction, backend restarts | Spread 0 within runs. `loaf research reproduce`: drift 0. |
| Ordinary chats during experiments | Six WebUI streams through Ollama were identical to the reference, while two experiments ran on the same runner. The Ollama and WebUI container IDs did not change. |
| Lifecycle | `run`, `restart` and `stop research` left the Ollama and WebUI container IDs unchanged. `restart offline` stopped the controller (D5). A plain `run offline` kept it. |
| Dispatcher safety | Without the key: 401. Mutating endpoints: 403. Stale runner ID: 410. `lora: []`, unknown IDs and duplicate IDs: 400. |
| Reload under load | An unload request is renewed by every ordinary request: under continuous chat traffic the reload waits, and times out after 120 s. |

### Coupling to observability tools

The controller exports each measurement as one OTLP/HTTP JSON trace with GenAI attributes (model, parameters
and token usage) and `loaf.research.*` attributes (arm, scales, margin and log-probabilities), plus one run
summary trace. The settings are `[research] otlp_endpoint`, `otlp_headers_file` and `otlp_network`; the
controller joins the named Docker network. The same spans carry Langfuse's experiment attributes, so each run
is a Langfuse experiment whose items are keyed by example, arm and repeat.

| Tool | Tested | Fit |
| --- | --- | --- |
| **Langfuse 4.92** (web, worker, ClickHouse, Postgres, Redis, MinIO) | Each run appeared as an experiment with 18 items. The items were generations with model name, parameters, usage, input and output, and a `logprob-margin` score each; the metrics API counted them per arm. A reproduction is a second experiment with the same item IDs. | Most capable for research: experiments, item comparison, scores, sessions and evaluations. Its v4 read API is limited to the v2 and v3 endpoints. It needs about 3 GB of RAM here, `HOSTNAME=0.0.0.0` on the web service to answer on a second network, and `TELEMETRY_ENABLED=false`. MIT outside its `ee` folders. |
| **OpenLIT 2.2.0** (openlit, ClickHouse, NATS) | The same export landed in `otel_traces` with model, margin and token attributes. OTLP metrics tables are available. | Lighter, about 0.3 GB here, and Apache-2.0. A generic OTel store with LLM dashboards and a GPU collector, but no experiment or score model. Its compose file uses `:latest` and telemetry on: pin and disable both. |
| **Open WebUI native OTel** (`ENABLE_OTEL`) | Traces reached Langfuse, but only as HTTP and connection spans (`connect`, `POST /api/chat/completions http send`, `/health`), without model or tokens. | Infrastructure tracing for OpenLIT or Grafana, but noise in Langfuse. |
| **`otel_chat_traces.py` WebUI filter** (new example function) | Each ordinary chat became a Langfuse generation with model, usage (32 in, 200 out), a hashed user ID and, with `include_content`, prompt and answer. | The integrated route for ordinary chats: standard library only, no extra packages, fail-safe. |

Recommendation: keep Ferry's interface vendor-neutral (OTLP/HTTP, GenAI conventions) and document Langfuse as
the research backend and OpenLIT as the lightweight infrastructure backend. A Ferry-managed `telemetry`
profile for either would be a separate decision: Langfuse adds six services and their backups.

### Limits and follow-ups

- **Not on GPU.** The hook and dispatcher are backend-independent, but CUDA and ROCm runners were not tested
  (no GPU here).
- **Shared slots.** Ollama starts runners with its own `-np`. With one slot, research requests queue behind
  chats, and each change of adapter configuration clears that slot's prompt cache (a cost in speed, not in
  correctness). An optional extra research slot would change Ollama's memory estimate.
- **Reloads** need an idle moment of the model (see above). A runner that never idles keeps its old hooks.
- **Raw size.** Full-vocabulary fallbacks are now trimmed to the top-k entries and the candidates, and every
  raw response is gzip-compressed. Before that, five runs took 340 MB.
- **Tensor probes** (G2 of the plan) are not in the hook yet. The patched-runner prototype of the plan can
  become a second binary that the hook selects; batch ownership and CUDA graph overhead stay open.
- **Restore** of the new types was verified with `backup --verify`, not with a restore on a second host.

### Test status

`loaf test` on the branch: 469 tests passed, 81 skipped (Docker, GPU and the suites without their packages).
The new `tests/test_research.py` covers settings, plans, CLI checks, the runner hook script, the dispatcher's
allowlist and adapter checks, the controller's sweep, routes and stop conditions, staging and the OTLP payload.
A Docker research suite is not part of `loaf test` yet; the end-to-end checks above ran by hand.

## Iteration report on the consolidated to-do

Report · 4 December 2026 · branch `llm-research`

The author chose the scope: section 3's contracts and acceptance gate 1, with as much of the rest as this
CPU-only host can verify, training in a throwaway worker with small models. Everything below ran on the WSL2
host (4 CPUs, 7.7 GB RAM, no GPU) with model `stories15M_MOE` F16 and llama.cpp `f5e6915c2` as Ollama 0.40.18
bundles it.

### Result

| To-do item | State |
| --- | --- |
| Capability discovery | Done: `GET /v2/capabilities`, `loaf research capabilities`. Operations count as qualified per runner build and device only after a conformance experiment passed there. |
| Adapter identity | Done: staging checks finite coefficients and the adapter type and writes an identity record per SHA-256. Runs record each adapter's identity. Conversion parity was measured in the experiment, not automated. |
| Request-scoped intervention | Done: requests name adapters by SHA-256, carry a complete scale vector, and are refused if a global scale is not 0 or cached tokens were reused. The runner generation acts as the lease. Staging is atomic, and a changed hook reloads the runner when the model is idle. |
| Training and promotion | Partly: idempotent v2 submissions, local adapter files in recipes, and rollback by restaging. Training ran in a throwaway worker. Jobs, catalog promotion and parent-digest preconditions are not built. |
| Observation provenance | Done for `new-request`: generation, build, device, adapter vector, cache policy, sampler, slots, and missing-score reasons. |
| Gate 1 serving regression | Done on CPU: `tests/test_docker_research.py` passed in 180 s. Restore into a second namespace stands in for the second host. |
| Gate 2 observability | Passed on CPU with both managed destinations, score delivery, runner metrics, ordinary chat traces, dashboard queries and the OpenLIT outage check. See [Managed telemetry](#managed-telemetry). |
| Gate 3 training | The LoRA part ran in the experiment: train, convert, stage, evaluate, roll back. SEAL did not run. |
| Gate 4 capability promotion | CPU only: latency, throughput and memory with the hook disabled, armed-idle and active. |

### Experiments

**Device.** The runner's command line names no device on CPU, and llama.cpp offloads by default when it can.
The shared ggml backend libraries in `/proc/PID/maps` name the device reliably: `libggml-cpu-haswell.so` here,
`libggml-cuda.so` on CUDA. The device is recorded as `cpu-haswell`. A CPU variant can change the last digits of
a margin, so qualification uses the full backend name.

**Finiteness.** The check finds all-ones exponents by translating the exponent byte of each value. It covers
F32, F16, BF16 and the F16 scales of Q8_0. The 16 MB reference adapter took 0.03 s with the standard library.
An injected NaN and −inf were found; 65504, the largest finite F16, passed.

**Conversion parity (gate 3).** The throwaway worker used `python:3.12-slim-trixie`, torch 2.11.0 CPU,
transformers 4.57.6, PEFT, and the converter and `gguf-py` of llama.cpp `f5e6915c28f1`. It computed the reference
margins in PyTorch with the Hugging Face checkpoint (F32) and the official PEFT adapter `checkpoint-500`:

| Margin | PyTorch F32 | llama.cpp F16 (serving runner) | Difference |
| --- | --- | --- | --- |
| glass base | −4.377818 | −4.378604 | 7.9e-4 |
| glass 0.5 | −0.968476 | −0.965217 | 3.3e-3 |
| glass 1.0 | +6.469151 | +6.470801 | 1.7e-3 |
| time base | +5.969032 | +5.968401 | 6.3e-4 |
| time 0.5 | +5.316602 | +5.316867 | 2.7e-4 |
| time 1.0 | +4.475114 | +4.473522 | 1.6e-3 |

Converting `checkpoint-500` with the pinned converter gave all 86 tensors byte-identical to the shipped
`moe_shakespeare15M.gguf`. Only the metadata differs: the current converter leaves out the hyperparameters and
the tokenizer. The parity tolerance for F32-to-F16 replays is therefore about 0.01 nats, not 1e-4.

**CPU training (gate 3).**

- **Training.** A LoRA with rank 8, alpha 16 on q/k/v/o: 110,592 trainable parameters, 120 steps, seed 17, a
  fixed 90/10 paragraph split of `data.txt`. It took 286 s on three CPUs, and held-out loss fell from 7.631 to
  6.720.
- **Serving.** After conversion (225 KB) the adapter went into a recipe as a local `file` and was staged next
  to the Shakespeare adapter. The running runner hot-reloaded without a container restart. Its margins differed
  from PyTorch by at most 2.4e-3 (glass +3.518104 against +3.518369 at scale 1).
- **Shakespeare check.** With both adapters loaded and the trained one at an explicit 0, `adapter-margin` gave
  exactly the reference values.
- **Rollback.** Removing the recipe from `[research] recipes` and staging again removed the adapter. The next
  run reloaded the runner with one adapter.

**Serving overhead (gate 4, CPU).** These are ordinary 200-token generations through Open WebUI's route to
Ollama, 30 per series, with high variance on this host.

| State | Median tokens/s | Runner peak RSS |
| --- | --- | --- |
| Research disabled (hook passes through) | 357, 390 | 102 MB |
| Armed idle (one rank-64 adapter at scale 0) | 358, 360 | 119 MB |
| Active (four sweeps running) | 263 | 282 MB, kept afterwards |

The armed hook costs no measurable speed. Sweeps take about a quarter of the throughput of the shared slot.
The memory growth during research requests stays until Ollama unloads the model and lies outside Ollama's
memory estimate. It needs a GPU check before research is enabled on a host with tight memory.

### Implementation

- **Dispatcher** (`research-dispatcher.py`):
  - It resolves `"adapters": {sha256: scale}` to the runner's IDs and still accepts `lora` by ID. Either way it
    requires every loaded adapter, with scales from −8 to 8.
  - It refuses a completion while a global scale is not 0 (409).
  - It forces `cache_prompt: false` and refuses an answer that reports cached tokens (502).
  - It reports each runner's `backends`.
- **Controller** (`controller.py`):
  - API v2: `GET /v2/capabilities`; `POST /v2/runs` pinned to a staged manifest's SHA-256, with
    `Idempotency-Key` (202 and replay, 409 conflict or ended generation, 422 unknown operation or digest);
    `GET /v2/runs/RUN` and cancel.
  - Conformance experiments, those with an `expected` block, record qualifications in SQLite. A required
    operation must be qualified on the run's build and device.
  - Requests are SHA-256-addressed. Runs record full provenance and missing-score reasons.
  - A runner reloads when its adapters differ from the staged hook.
- **Staging** (`client.py stage`, `gguf.py`):
  - It checks everything before writing anything, then writes atomically.
  - It checks finite coefficients and refuses activated LoRA.
  - It writes an identity record per adapter.
  - It mirrors the selected recipes, which rolls removed adapters back.
- **Launcher**: recipes may name a local `file` from `research/adapters/` instead of a URL, and
  `loaf research capabilities` is new.
- **Fixture**: `adapter-margin` carries the pinned margins with tolerance 0.01 and is the conformance fixture of
  `score.logprob/1` and `serve.lora.scale/1`.
- **Compose**: the controller, its secret, volumes and network moved from `compose.research.yml` into
  `compose.yml` under profile `research`. Before, turning `[research] enabled` off while the controller ran made
  `loaf restart offline` fail with "no such service: research-controller". The overlay now only connects the
  Ollama containers.
- **Gate 1**: `tests/test_docker_research.py`, gated by `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1`.

### Issues fixed in this iteration

- **"Failed to save recent folders".** Reproduced with a headless Chromium against Open WebUI v0.13.4. The menu
  of a new chat saves the selection through the account's draft container. When the account had
  `max_workspaces_per_account` containers, the terminal server answered 503 "This account already uses N
  terminal workspaces". Open WebUI showed only "Failed to load recent folders" and, on selection, "Failed to
  save recent folders". Before, an account at its limit could take over only containers that had been idle for
  `idle_seconds` (900 s). Now it stops its least recently used container that has no request, terminal stream
  or process right away. A container with running work still keeps its slot. Verified with a limit of 1: the
  picker saved without an error, and the parked chat resumed with its directory.
- **"Open Terminal" name.** The preset connection is named Open Terminal. Each WebUI start renames a stored
  connection that still has the earlier preset name "Terminal"; a name an administrator chose stays.

### Gate 2: telemetry collector (second session)

After your commit `3cb1808`, the same day, 12:45–13:25 CET.

**Experiment.** Langfuse 4.92 and OpenLIT 2.2.0 ran with their telemetry off, on a shared Docker network:

- Langfuse used web, worker, Postgres, ClickHouse, Redis and MinIO, with init keys for a project.
- OpenLIT used its ClickHouse, with NATS realtime signals off.
- The OpenTelemetry Collector 0.166.0 core distribution forwarded to both, each exporter with a bounded queue and
  bounded retries.

Together they took about 1 GB of RAM next to the `rx` deployment, so 7.7 GB was enough.

| Check | Result |
| --- | --- |
| Reference run through one collector | 19 spans (18 measurements and a run summary) in both. Langfuse: 18 generations, each with its `langfuse.experiment.item.id` and the margin in its output. OpenLIT: 18 spans in `otel_traces` with item ID and `loaf.research.margin`. Every margin equals the run's local value (difference 0). |
| OpenLIT killed during a run | The run completed and its local records are complete. Langfuse got all 18 items. The collector retried OpenLIT for the configured 30 s, then dropped those 19 spans and counted them as failed. A later run reached both again. |
| Langfuse web killed during a run | Same with the roles swapped; OpenLIT got all 18 items. |
| Collector stopped | The run completed. Its `telemetry.json` records the controller's delivery error; nothing else is affected. |
| Serving | Ordinary generation continued during each failure (about 80–250 tokens/s on the noisy host while sweeps ran). |
| Privileges | The collector runs as `nobody` with no capabilities. The Langfuse key is in no container configuration and no file other than its secret. |

**Implementation.**

- **`[telemetry]` settings**: `enabled`, `network`, `langfuse_endpoint`, `langfuse_key_file` (one line
  `PUBLIC:SECRET`), `openlit_endpoint`, `retry_seconds`. Inconsistent combinations are refused before Docker
  runs, for example `[research] otlp_endpoint` set at the same time.
- **Service `telemetry-collector`** in `compose.yml` (profile `research`). It starts and stops with the
  controller, and the controller reaches it on the internal `telemetry` network.
- **`compose.telemetry.yml`** joins the collector to the destinations' network and gives it the key. A collector
  left over after `[telemetry]` was turned off is removed by `loaf run research`, `stop research` and a serving
  stop or restart.
- **The collector binary** is copied by digest into `loaf/research`, so build, backup and status need no new image.
  The image grows from 120 to 305 MB.
- **`collector.py`** builds the collector configuration from the settings. It reads the key as root, then starts
  the collector as `nobody`. Traces go to both destinations, OTLP metrics to OpenLIT.
- **`loaf status`** reports, per destination, the spans sent and dropped since the collector started, and warns
  about drops. These are the delivery failures, recorded apart from the run.
- **Gate test**: `tests/test_docker_research.py` adds the collector. A working Langfuse stand-in and an OpenLIT
  stand-in that answers 503 sit on their own network. The test checks the Langfuse path and Basic header, all
  18 items, bounded attempts on the stand-in that is down, and the status warning. It passed (1 test, 573 s).
  The real Langfuse and OpenLIT are verified only by the experiment above.
- **Fix**: `loaf setup editable` now also reinstalls when `LICENSE.txt` or `THIRD_PARTY_NOTICES.txt` change.
  Before, the notice entry for the collector left stale package metadata, and `tests.test_package` failed.
- The fast suite `loaf test` passed: 485 tests, 63 skipped.

**Limits.**

- With the collector, Langfuse gets no `logprob-margin` scores. Scores need Langfuse's REST API with the
  credentials, which stay with the collector. Direct export from the controller still writes them.
- Nothing produces OTLP metrics yet, so the OpenLIT metrics route is configured but empty.
- The proposed OpenLIT dashboard panels (margin against adapter scale, held-out score per round) are not built.
- Open WebUI does not join the telemetry network, so the chat-trace example function still needs its own route.

### Managed telemetry

The managed implementation replaces the external destination setup described above. `[research] enabled`
controls the dispatcher and each `[research.<service>] enabled` controls service startup. The shipped
controller mode remains `manual`. Langfuse, OpenLIT and the collector default to `false`.

- The collector forwards experiment spans to both destinations, batches `logprob-margin` scores for Langfuse,
  and sends scraped llama.cpp metrics to OpenLIT.
- The optional Open WebUI filter sends chat spans through the same collector with message content omitted by default.
- OpenLIT imports the shipped five-panel dashboard through **Dashboards → More dashboard actions → Import layout**.
- The new archive types keep each destination's volumes and database credentials together. Restoring to a project
  with different credentials fails before applying volumes.

See the [operating guide](../../../research.md#telemetry-with-langfuse-and-openlit) and the
[verification record](../../../records/verification.md) for the observed checks and their scope.

### Code state of the managed telemetry

All of this is done; the fast suite passes: `.venv/bin/python -m unittest discover -s python-package/tests -t
python-package -b` ran 488 tests, all passed, 63 skipped.

- **`research.py`**
  - `Component`/`COMPONENTS`: langfuse, openlit, telemetry, controller in start order, with services, builds,
    images and volumes; also `ALL_SERVICES` and `ALL_IMAGES`.
  - Selection: `mode`, `enabled`, `services(settings, *modes)`, `images`, `builders`, `problem` (cross-checks),
    `secret_files`.
  - Compose: `compose_variables` (secret file paths, Langfuse URL, controller OTLP and scores endpoints, collector
    destinations) and `compose_files`.
  - Lifecycle: `lifecycle_steps(start=...)` removes services that are off, then starts the selection with
    `--no-deps`. A stop stops `ALL_SERVICES`.
  - Secrets: `new_secrets` and `read_secrets` (env-file format).
  - Status and backups: `ready_lines`, `describe_modes`, `backup_types`, and `COLLECTOR_COUNTS`, which reads
    the collector metrics plus the relay counts.
- **`cli.py`**
  - `plan(..., research_start=, research_build=)`: services in mode `true` start with the serving profile, and
    every research service stops with a serving stop or restart.
  - `research_lifecycle` starts the services in mode `true` or `manual`.
  - `check_research_files` checks the key and the Langfuse and OpenLIT secret files.
  - Setup part `research-key` also creates the secret files of enabled Langfuse and OpenLIT
    (`setup.ensure_research_secrets`). It never replaces them, because the databases keep the first passwords.
  - `research.problem` is checked before Compose runs.
- **`compose.yml`**: under profile `research`, the services
  - `research-controller`;
  - `research-telemetry` (renamed from `telemetry-collector`);
  - `research-langfuse-{postgres,clickhouse,redis,minio,worker}` and `research-langfuse`;
  - `research-openlit-clickhouse` and `research-openlit`.

  Their volumes are `langfuse-*` and `openlit-*`. The networks are `telemetry` (internal), `research-langfuse`
  and `research-openlit` (internal), and `research-ui` (bridge without masquerade, for the published UI ports).
  Upstream images are pinned by digest through `build.dockerfile_inline` into `loaf/research-*` images. OpenLIT's
  ClickHouse is built from `data/docker/research-openlit/`, with OpenLIT's init script and config (Apache-2.0).
- **`compose.research-telemetry.yml`**, used when telemetry is enabled: the controller and both Open WebUI
  services join `telemetry`. The old `compose.telemetry.yml` is deleted.
- **`collector.py`** in `loaf/research`, which also carries otelcol 0.166.0:
  - It builds the collector configuration: traces go to the enabled Langfuse and OpenLIT; the Prometheus
    receiver scrapes `research-dispatcher:8085/v1/metrics` with the research key, and metrics go to OpenLIT.
  - It runs a **Langfuse score relay** on port 4319 (`POST /v1/scores` with the research bearer key;
    `GET /v1/counts`).
  - It reads the secrets as root, then otelcol and the relay run as `nobody`.
- **Dispatcher**: `GET /v1/metrics` returns every runner's llama.cpp metrics, labelled with `runner` and
  `model_sha256`.
- **`otlp.py`**
  - `Exporter(endpoint, namespace, scores_endpoint, key)`; scores go to the relay.
  - The new span attribute `loaf.research.scale` is the sum of the adapter scales.
- **`transfer.py`**
  - New backup types `research-langfuse` and `research-openlit`.
  - `RESEARCH_VOLUMES` maps each type to several volumes, which must be inactive when saved.
  - `default_backup_types(research=...)` and `backup(research_images=...)`.
- **Status and Docker resources**: `readiness.py` reports each component (running, stopped with how it starts,
  partly running = FAIL), the delivery counts and the UI URLs; it checks the research images. `resources.py`
  lists the research volumes and images.
- **Docs, packaging and examples**
  - `docs/examples/functions/otel_chat_traces.py` defaults to `http://research-telemetry:4318/v1/traces`.
  - `pyproject.toml` package data covers `research-openlit/*.xml` and `docs/examples/dashboards/*`.
  - `setup.py` reinstalls the editable package when a license file changes.

### Not done

- **Training as part of loaf.** Typed jobs, isolated workers, catalog promotion with a parent-digest precondition
  and a Compose profile for training are not built. Unsloth cannot train on CPU, so the experiment used PEFT.
- **SEAL**, NNsight/vLLM replays, activation probes, MCPO interventions and circuit tracing.
- **CUDA and ROCm** qualification: there is no GPU on this host.

### Host facts

- WSL2 Debian, 4 CPUs, 7.7 GB RAM; the author can raise it to 10 GB with a WSL restart. Langfuse and OpenLIT
  together took about 1 GB. No GPU.
- Docker 26.1.5, Compose 2.26.1.
- No `gh` or `curl`; Python `urllib` reaches GitHub and Hugging Face.
- The research gate test downloads the 73 MB model from Hugging Face. Its last full run took 573 s.
