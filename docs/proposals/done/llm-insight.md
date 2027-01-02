# Live model research and insight: summary

Summary · 3–5 December 2026 · branch `llm-research` → `local-ai-ferry-research` ·
[Research guide](../../luntu/research.md) · [Insight guide](../../loaf/insight.md) ·
[Development record](../../records/development.md) · [Verification record](../../records/verification.md) ·
Next proposal: [research and adaptation platform](llm-research/README.md)

This page replaces the specification, to-do and report of the first research workbench. It keeps the
decisions, the evidence that shaped them, what was built and what is still open. Measured values are from
the CPU-only WSL2 host (4 CPUs, 7.7 GB RAM, Docker 26.1.5, Compose 2.26.1) with `ggml-org/stories15M_MOE`
F16 and its Shakespeare adapter, run by llama.cpp `b12651` (`f5e6915c2`) as Ollama 0.40.18 bundles it.

## Goal

An offline research workbench on Ferry's resident model: engineers and authorized agents start and stop
experiments while Open WebUI keeps serving from the same model. Experiments record model, runtime, inputs,
intervention and effect, so they reproduce after transfer to another offline host. Ordinary chats and
research runs are observable in browser dashboards.

## Architecture as built

- **Research hook.** Both Ollama images install `research-runner` as `/usr/lib/ollama/llama-server` in front
  of the real binary. Without `[research] enabled` it only `exec`s the binary. With it, a runner also gets
  `--metrics` and `--lora-scaled ADAPTER:0` for each adapter staged for its weights. The PID stays, so
  Ollama supervises the runner as before, and only one copy of each model exists.
- **Dispatcher.** With research on, the serving Ollama container runs `research-dispatcher.py`. It finds
  hooked runners in `/proc` (lifetime `PID-starttime`), maps models to weight blobs and forwards an allowlist
  of runner endpoints on the internal `research-control` network. It refuses global changes
  (`POST /lora-adapters`), incomplete or unknown adapter selections, completions while a global scale is not
  0, and answers that reused cached tokens.
- **Controller.** `loaf/research` (`python:3.12-slim-trixie` by digest, standard library, no Docker socket;
  root with only `DAC_OVERRIDE` to read the owner-only key). It runs adapter sweeps, records each run with
  manifest, recipe, environment, gzip raw responses and compact result, reproduces earlier runs and exports
  OTLP. API v2 adds capabilities, digest-pinned idempotent submissions and per-build/device qualification by
  conformance experiments.
- **Hot plug.** The controller starts and stops without touching Ollama or WebUI. Changed adapters reload a
  runner through Ollama's `keep_alive: 0` at the model's next idle moment.
- **Insight** (split from research on 5 December). `[insight.telemetry]`, `[insight.langfuse]` and
  `[insight.openlit]` each decide alone whether the OpenTelemetry Collector, Langfuse and OpenLIT run;
  `loaf run|stop|restart insight` controls them. The collector forwards traces to both, `logprob-margin`
  scores to Langfuse through a relay, and scraped llama.cpp metrics to OpenLIT. Open WebUI's chat trace
  filter is installed as an active global function while telemetry is on, with hashed user IDs and message
  content off by default.
- **Login service.** With `[login] enabled`, Rauthy signs in Open WebUI, Langfuse and OpenLIT. They share the
  administrator `admin@[login] tls_host`. Build-time patches let OpenLIT accept the login issuer and drop its
  password provider, and let Langfuse accept dotless domains; builds fail when upstream text changes.

## Author decisions

| # | Decision | Implementation |
| --- | --- | --- |
| D1 | Coherent naming | `loaf run\|stop\|restart research` for the controller; `loaf research submit\|list\|show\|cancel\|export\|reproduce\|runners\|capabilities`; `loaf download research`; `loaf setup research-key`, `insight-key`. |
| D2 | Inactive until enabled | Without `[research] enabled` no overlay applies and the hook passes through. |
| D3 | Inside the Ollama images | Hook and dispatcher sit in the shared `runtime` stage (+ Python 3, about 30 MB). |
| D4 | Ollama models only | Recipes name the base model by the SHA-256 of its Ollama blob; adapters live in the research volume. |
| D5 | Stop with the backend | `stop PROFILE`, `stop` and `restart PROFILE` stop the controller; `run PROFILE` keeps it. |
| D6 | Separate volumes | `NAMESPACE-research` and `NAMESPACE-research-runs`; archive types `research` and opt-in `research-runs`. |
| D7 | Own controller image | As above; deviation: root with only `DAC_OVERRIDE`. |
| D8 | CPU reference recipe | `stories15m-moe-shakespeare` (MIT, pinned revision and SHA-256) with experiment `adapter-margin`. |
| D9 | One model copy | Experiments use Ollama's runner. |
| D10 | Configurable reachability | `[research.controller] port` blank keeps the API in the container; a port publishes it on `bind_address` via a bridge without masquerading. |
| — | Managed dashboards | Langfuse and OpenLIT are loaf-managed services, later moved under `[insight.*]`. |
| — | One sign-in | Rauthy 0.38.0 as the source of accounts for all three applications. |
| — | Dashboards for administrators only | Decided 5 December for Langfuse (no Enterprise licence); OpenLIT under evaluation. Not implemented. |

## Evidence that shaped the design

- **Ollama's runner cannot be attached, but its binary can be wrapped.** The runner listens on a random
  loopback port under Ollama's control; stock Ollama ignores `lora` and returns no token IDs.
- **llama-server fails open.** `--lora-init-without-apply` applies adapters at scale 1 to every chat, `lora: []`
  means "global setting", and unknown IDs are ignored. Hence scale-0 loading, complete scale vectors and ID
  validation in the dispatcher.
- **Compose must scope with `--no-deps`.** A `depends_on` recreated the backend after a definition change.
- **Measurements are exact and stable.** Margin log p(" in") − log p(" was") on "Look in thy glass":
  −4.378604 at scale 0, −0.965217 at 0.5, +6.470801 at 1; a second example moves the other way
  (+5.968401 → +4.473522). Spread 0 across repeats, restarts and concurrent load; reproduction drift 0.
- **Ordinary chats are unaffected.** Six WebUI streams stayed identical to the reference while sweeps ran;
  container IDs did not change through `run`, `restart` and `stop research`.
- **Conversion parity.** PyTorch F32 against the serving runner's F16 differs by at most 3.3e-3 nats, so the
  conformance tolerance is 0.01. Re-converting PEFT `checkpoint-500` gave byte-identical tensors.
- **CPU training worked in a throwaway worker.** A rank-8 LoRA (120 steps, 286 s) was converted, staged next to
  the Shakespeare adapter, hot-reloaded, evaluated within 2.4e-3 nats of PyTorch and rolled back by restaging.
- **Overhead.** An armed idle hook costs no measurable speed; active sweeps take about a quarter of the shared
  slot's throughput, and runner RSS grows from about 100 to 280 MB until Ollama unloads the model.
- **Tensor probes need batch ownership.** A patched eval callback at `b12651` captured mixed rows when two
  requests shared a batch, so capture must fail closed.
- **Dashboards.** Langfuse fits research (experiments, items, scores; about 3 GB RAM); OpenLIT is lighter
  (about 0.3 GB) with no experiment model. WebUI's native OTel gives only HTTP spans, so chats use the filter.
  Through one collector, all 18 measurements reached both with margins equal to the local values; killing
  either destination left local records complete and serving untouched, with bounded retries and drops
  counted in `loaf status`.

## Acceptance gates

| Gate | State |
| --- | --- |
| 1 Serving regression | Done on CPU: `tests/test_docker_research.py` (`RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1`); restore into a second namespace stands in for a second host. |
| 2 Observability | Done on CPU with both managed destinations, scores, runner metrics, chat traces and outage checks. |
| 3 Training and self-adaptation | LoRA train, convert, stage, evaluate and roll back by hand; SEAL not run. |
| 4 Capability promotion | CPU only; CUDA and ROCm not qualified (no GPU). |

## Open

- **Specification.** `architecture.md` has no research or insight section yet: hook, dispatcher, controller,
  insight and login profiles, `loaf/research` image, archive types `research`, `research-runs`,
  `insight-langfuse`, `insight-openlit` and `login`; `testing.md` lacks the research gate. Needs the author's
  edit; the login part is drafted in the [login service proposal](../rejected/login-service.md).
- **AGENTS.md documentation map** has no rows for [research](../../luntu/research.md) and [insight](../../loaf/insight.md).
- **Dashboard access.** Restrict Langfuse, and OpenLIT if chosen, to administrators, for example through a
  Rauthy group on their clients. Today every login account is a Langfuse viewer of all traces.
- **Licences.** GPU chat recipe after a license review (candidates: Qwen2.5-7B-Instruct with the
  `ggml-org` human-like or coder LoRAs; no "abliterated" adapters); Redis 7.4 distribution terms before
  shipping Langfuse's image in backups.
- **Not built.** Training jobs with promotion and rollback in loaf, SEAL, activation probes (instrumented
  runner with fail-closed batch ownership and CUDA graph overhead), MCPO chat-bound leases, NNsight/vLLM
  replays, circuit tracing and weight edits. The [next proposal](llm-research/README.md) takes these up with
  MS-SWIFT and vLLM.
- **Limits.** One shared Ollama slot: research queues behind chats, and reloads wait for an idle model
  (timeout 120 s under continuous traffic). Memory growth during sweeps lies outside Ollama's estimate.
