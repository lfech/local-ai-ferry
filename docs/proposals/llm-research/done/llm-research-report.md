# Live model research: implementation report

Report · 3 December 2026 · branch `llm-research` · [Proposal](llm-research-initial.md) ·
[Plan](llm-research-eval.md) · [Decisions](https://github.com/lfech/local-ai-ferry/blob/39af680df0d031ce4b5961fa1de68c39a3adbe4b/docs/specification/todo.md#proposal-llm-research-todosmd-decisions)

This report covers the first implementation of the author's decisions D1–D10, the evaluation of the
research dispatcher approach, and experiments that couple research runs and ordinary chats to the
observability tools Langfuse and OpenLIT. Ollama and Open WebUI keep serving throughout.

## Result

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

## Decisions as implemented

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

## Coupling to observability tools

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

## Limits and follow-ups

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
- **todo.md:** mark decisions D1–D10 as implemented on branch `llm-research`, with the D7 deviation.

## Test status

`loaf test` on the branch: 469 tests passed, 81 skipped (Docker, GPU and the suites without their packages).
The new `tests/test_research.py` covers settings, plans, CLI checks, the runner hook script, the dispatcher's
allowlist and adapter checks, the controller's sweep, routes and stop conditions, staging and the OTLP payload.
A Docker research suite is not part of `loaf test` yet; the end-to-end checks above ran by hand.
