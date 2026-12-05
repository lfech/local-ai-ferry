# Live model research

[Project overview](../README.md) · [Commands](cli-help.md#research) ·
[Settings](configuration.md#settings-and-shipped-defaults)

Research runs controlled experiments on the models that Ollama already serves, while Open WebUI keeps
serving from the same runner. The first experiment type measures how request-scoped LoRA adapter scales shift
the model's choice between two candidate tokens. Every run is recorded so it can be reproduced after a
transfer.

## How it works

| Part | Where | Role |
| --- | --- | --- |
| Research hook | `loaf/ollama-offline`, `loaf/ollama-online` | Ollama starts its llama.cpp runner, llama-server, through the hook. Without `[research] enabled = true` or `manual` the hook runs it unchanged. With it, a runner also loads the adapters that are staged for its model's weights, each at scale 0, so ordinary chats keep the base model. |
| Research dispatcher | The serving Ollama container | Finds the hooked runners and forwards an allowlist of their endpoints to the controller on the internal `research-control` network. It never forwards a request that changes a runner's global state. Each completion must carry a scale for every loaded adapter, named by the SHA-256 of its file or by the runner's adapter ID; the dispatcher refuses it while a global scale is not 0, and refuses its answer if the runner reused cached prompt tokens. |
| Research controller | `loaf/research`, service `research-controller` | Runs experiments, one at a time, and records them in the runs volume. It has no Docker access. |
| Telemetry collector | `loaf/research`, service `research-telemetry` | Forwards research and chat traces, Langfuse scores, and runner metrics. [Telemetry](#telemetry-with-langfuse-and-openlit) |
| Langfuse and OpenLIT | Managed research services | Provide browser views over traces, experiments, scores, and metrics. |
| Research volume | `NAMESPACE-research` | Recipes, adapters with their identity records, experiment manifests and runner hooks. Ollama mounts it read-only. |
| Runs volume | `NAMESPACE-research-runs` | Each run's manifest, recipe, environment, raw responses and result. |

There is one copy of each model: experiments use the runner that Ollama loaded for chats. A run
records its observation type `new-request`: new requests to the runner that serves ordinary chats.
Observing ordinary requests themselves, and replays on another runtime, are other claims.

A runner's lifetime is its generation: the dispatcher names it `PID-STARTTIME`. A request to an ended
generation fails, so a reload or restart always ends the run that used it.

## Enable research

`[research] enabled = true`, the shipped setting, starts the dispatcher with Ollama and lets the research hook
load staged adapters. With the master switch off, the hook passes the runner through and loaf stops the
research services on the next serving start.

The master switch and each of `[research.controller]`, `[research.telemetry]`, `[research.langfuse]` and
`[research.openlit]` accept the same three startup modes.

| `enabled` | Startup |
| --- | --- |
| `false` | Off. |
| `true` | Starts with `loaf run offline` or `loaf run online`. |
| `manual` | Starts with `loaf run research` after a serving profile is running. |

The master switch decides how the services start. `true` follows each section: a service set to `true` starts
with the serving profile, one set to `manual` with `loaf run research`. `manual` keeps the hook and dispatcher
on but holds every enabled service back until `loaf run research`. `false` turns all of it off.

The controller defaults to `manual`. Telemetry and its destinations default to `false`.

1. Run `loaf setup research-key`, then `loaf build` on the connected preparation host. The setup part creates
   the dispatcher key and the credentials for each enabled destination.
2. Download the recipe's model with the other models, for example
   `loaf download models --models-file model-examples/models.research.ini`.
3. Stage the recipes with `loaf download research`.
4. Start serving with `loaf run offline`. Use `--cpu` on a CPU-only host.
5. Start the enabled research services with `loaf run research`. `loaf stop research` stops them while
   serving continues. A serving restart stops them first and starts the services set to `true` again.

`loaf status` reports the staged adapters, dispatcher, research service states and dashboard URLs.

## Prepare a recipe

A recipe in `research/recipes/NAME.json` of a settings layer names the base model by the SHA-256 of its
weights in the Ollama store, and each adapter by size, SHA-256, license and its source: an https `url`, or a
`file` that a settings layer keeps in `research/adapters/`, such as an adapter trained on another machine.
`[research] recipes` selects the recipes that `loaf download research` stages. Staging downloads missing
or damaged adapters and checks each one before publishing it to the volume:

- size and SHA-256 against the recipe;
- each LoRA tensor pair against the model's tensors and hyperparameters;
- every coefficient for infinity and NaN (F32, F16, BF16 and Q8_0 tensors; other types are refused);
- the adapter type: a conventional LoRA, scaled by alpha / rank times the request's scale. Activated LoRA and
  other variants are refused.

Each staged adapter gets an identity record, `adapters/SHA256.json`: model SHA-256, rank, alpha, scaling rule,
tensor names, shapes and types, origin and license. Runs copy it into their environment. Staging also stages
the experiment manifests in `research/experiments/` that use a staged recipe.

The volume then holds exactly the selected recipes: staging removes recipes, experiments and adapters that
`[research] recipes` no longer names. To roll an adapter back, remove its recipe from the setting and run
`loaf download research` again. The next run reloads the model's runner without it once the model is idle.

The shipped CPU reference recipe `stories15m-moe-shakespeare` uses llama.cpp's test model
`ggml-org/stories15M_MOE` (MIT) with its Shakespeare adapter. It is for verification, not for chat.

A model runner loads the adapters staged for it when Ollama loads the model next. A run reloads a runner whose
adapters differ from the staged ones through Ollama when the model is idle; under continuous chat traffic the
reload waits up to two minutes.

### Adapters trained elsewhere

Train a LoRA with PEFT, for example in Unsloth Studio or a training container, against the Hugging Face
checkpoint of the GGUF model that Ollama serves. Convert the separate adapter, not a merged model, with
`convert_lora_to_gguf.py` of the llama.cpp commit in the runner's build, which `loaf research capabilities`
shows: `b1-f5e6915c2` is commit `f5e6915c2`. Put the `.gguf` file into `config/research/adapters/` and name it
in a recipe with its `file`, size and SHA-256. Compare an experiment's margins with the same margins in the
training runtime: the reference adapter differed by at most 0.0033 nats between PyTorch with F32 weights and
the F16 model on llama.cpp. [Implementation report](proposals/done/llm-research/llm-research-report.md)

## Run an experiment

```bash
loaf research submit adapter-margin --wait
loaf research show RUN
loaf research reproduce RUN --wait
loaf research export RUN --output run.tar.gz
```

An adapter sweep's manifest lists examples, each with a prompt and two candidate continuations of one token,
and arms with adapter scales; the first arm is the baseline. Each request sends the complete scale vector: every
adapter that the runner loaded, by its SHA-256, with an explicit scale. The metric is log p(candidate 1) − log p(candidate
2) before sampling. Each request sends every loaded adapter with an explicit scale and recomputes the prompt
without the cache. A candidate outside the top-k probabilities is scored from the full vocabulary; a score
that is still missing stays missing and never counts as zero. The result reports every arm per example with
its spread over the repeats and its effect against the baseline, so an average cannot hide a reversal.

A run stops when the runner's lifetime ends, when a global adapter scale is not 0, or when the runner reuses a
cached prompt. `reproduce` compares each arm's mean with the original run within the manifest's tolerance and
names a different runner build. Missing measurements prevent conformance, repeatability and reproduction
from passing.

Each run records how its numbers came about: runner generation, build, device, model and adapter SHA-256s with
their identity records, slots, sampler, cache policy, and per measurement the adapter vector, the scoring route
and the reason when a score is missing.

## Capabilities and API v2

`loaf research capabilities` shows what the controller offers:

| Operation | Meaning |
| --- | --- |
| `score.logprob/1` | Log-probabilities of candidate tokens before sampling, from the full vocabulary if needed. |
| `serve.lora.scale/1` | Request-scoped scales of the staged LoRA adapters on the runner that serves chats. |

An operation is qualified on a runner build and device, such as `b1-f5e6915c2` on `cpu-haswell`, only after a
conformance experiment matched its expected margins there. The shipped `adapter-margin` is one: its manifest's
`expected` block holds the margins measured with llama.cpp `f5e6915c2` on CPU and a tolerance of 0.02 nats. Its run
reports `Conformance … passed` and records the qualification. The device is the set of ggml backends that the
runner loaded, so a CUDA or ROCm runner needs its own conformance run.

With `[research.controller] port`, scripts use the controller's HTTP API with the research key as a bearer token. API
v1 serves `loaf research`. API v2 serves other clients:

| Request | Result |
| --- | --- |
| `GET /v2/capabilities` | Operations, where they are qualified, formats, limits, the loaded runners and each staged experiment's `manifest_digest`. |
| `POST /v2/runs` | Starts the staged experiment with `{"manifest_digest": "sha256:…", "requires": [operations], "runner": generation}`; `requires` and `runner` are optional. |
| `GET /v2/runs/RUN` | The run's state, result and reproduction, as in API v1. |
| `POST /v2/runs/RUN/cancel` | Cancels the run at its next request; finished measurements stay recorded. |

`POST /v2/runs` answers `202` with the run ID and its status URL. An `Idempotency-Key` header makes a retry
safe: the same key with the same body returns the first run with `"replayed": true`, also after a controller
restart or when the original manifest or runner is gone. It answers `409` when the key was used for another body or the
`runner` generation ended, and `422` for an operation the controller does not offer or a digest that no staged
experiment has. Once accepted, a pinned run fails before measurement if its generation ends while queued or
needs an adapter reload. An unpinned run can load or reload the model. A required operation that is unqualified
on the selected runner also fails before measurement.

## Reachability

The controller's API listens inside its container; `loaf research` reaches it with `docker compose exec`.
`[research.controller] port` publishes it on `bind_address` for scripts. Every request needs the research key
as a bearer token. The published network has IP masquerading off, so the controller still gets no outbound
connections.

## Telemetry with Langfuse and OpenLIT

Enable `[research.telemetry]` and at least one of `[research.langfuse]` and `[research.openlit]`. Set them all
to `manual` to start them together with `loaf run research`, or set them all to `true` to start with serving.
Run `loaf setup research-key` and `loaf build` on the preparation host after enabling a destination.

| Destination | Data | First sign-in |
| --- | --- | --- |
| Langfuse | Each run is an experiment, each measurement is an item, and its margin is a `logprob-margin` score. | Open `http://localhost:3200`. Sign in as `research@loaf.local` with `LANGFUSE_INIT_USER_PASSWORD` from `[research.langfuse] secret_file`. With the [login service](open-webui.md#one-sign-in-through-the-login-service), choose **Local AI Ferry** instead. |
| OpenLIT | Research and chat traces and llama.cpp runner metrics. | Open `http://localhost:3300`. Sign in as `user@openlit.io` with `openlituser`, then change the default password. With the [login service](open-webui.md#one-sign-in-through-the-login-service), choose the round button above the password form. OpenLIT keeps showing that form but refuses every password. |

With the login service, Langfuse and OpenLIT accept no password sign-in, and `admin@[login] tls_host` takes
the place of `research@loaf.local` and `user@openlit.io` as their administrator. Every other account starts as a
Langfuse viewer and gets its own OpenLIT organisation; OpenLIT has no setting for a default organisation. loaf
adapts OpenLIT's image for this at build time, and the build fails when a new OpenLIT release no longer matches.
With `[login] enabled = false`, each service keeps its own administrator and generated password and offers
password sign-in and sign-up again.

The browser ports and bind addresses are configurable in the destination sections. Set the bind addresses to
loopback for local access. The collector, stores, and OTLP receiver use internal Docker networks and have no
published ports. Langfuse and OpenLIT each disable upstream telemetry. Their browser services also join a Docker
bridge with IP masquerading disabled. [Settings](configuration.md#settings-and-shipped-defaults)

The controller writes local results before exporting. The collector forwards traces to each enabled destination,
reports Langfuse score delivery, and scrapes runner metrics for OpenLIT. Each OTLP exporter queues up to 1000
requests and retries failed requests for `[research.telemetry] retry_seconds`. Langfuse score batches have
separate bounded retries. An unavailable destination can lose its copy while serving and local runs continue.
`loaf status` reports trace and score delivery counts since the collector started. A run's `telemetry.json`
records the collector handoff and any score failures.

### OpenLIT dashboard

Open **Dashboards** in OpenLIT, open **More dashboard actions**, and choose **Import layout**. Select the
[Local AI Ferry research dashboard](examples/dashboards/openlit-research.json), then open the imported board.
Choose a time range that includes a research run. The board counts measurements and completed runs, and shows
mean margin by example and scale for single-adapter sweeps, research request latency, and runner token throughput.
Runner throughput appears after OpenLIT receives a scrape from a loaded runner that has generated tokens.

### Ordinary chats

Install [OpenTelemetry Chat Traces](examples/functions/otel_chat_traces.py) as a filter in Open WebUI. Enable it
for the models you want to observe, or set it global. The default endpoint sends one GenAI span per chat completion
to the managed collector. Message text stays local unless `include_content` is enabled. User IDs are hashed by
default. [Open WebUI functions](open-webui.md#open-webui-example-functions)

### Upgrade the earlier research settings

Move `include_runs_in_backup` from `[research]` to `[research.controller]`, and set its `api_port` and
`api_bind_address` there as `port` and `bind_address`.
Remove the old `[research] otlp_*` keys and the `[telemetry]` section. Set the startup modes and use
`[research.telemetry] retry_seconds` for the collector's retry window. Enable the managed destinations that should
receive new traces.
Run `loaf setup research-key` after updating those settings on an existing deployment.

## Backups

Transfer settings and images with the research data for disconnected use. The `research` and `research-runs`
types carry staged artifacts and run records. `research-langfuse` and `research-openlit` carry the selected
service's database volumes and credentials. If the destination already has credentials, they must match those
in the archive. Keep the backup private and run `loaf setup research-key` before starting the restored deployment.
[Archive types](transfer.md#select-archive-types)

## Acceptance check

The research gate runs the reference fixture with the locally built images in two disposable namespaces. It
downloads the 73 MB reference model, so it needs Hugging Face access once. Enable both managed destinations
before building the images. [Enable research](#enable-research)

```bash
RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1 .venv/bin/python -m unittest discover -s python-package/tests \
    -t python-package -p 'test_docker_research.py' -v
```

It checks that the conformance margins match the CPU reference within 0.001 nats on the pinned build, six
ordinary streams through the same runner stay identical to their reference, and the serving containers keep
their IDs. It checks that the dispatcher refuses partial or unknown adapter scales, global changes and ended
runners, and that reproduction after a restore into the second namespace drifts by at most 0.0001 nats. The gate also
checks measurements and scores against the local margins, chat trace privacy defaults, runner metrics, bounded
retry reporting while OpenLIT is stopped, and a Langfuse backup and restore.
`LOAF_TEST_RESEARCH_TAG` selects the image tag to test instead of `latest`; the images must carry the checkout's
research scripts. Set `[tests] run_docker_tests` and `run_research_tests` to `true` to include it in `loaf test`.

## Limits

- The reference sweep ran with full GPU placement on an NVIDIA RTX 4070 Ti SUPER. Its largest difference
  from the CPU reference was 0.0162 nats. AMD ROCm research has yet to be verified on AMD hardware.
- Training jobs and training metrics are outside the current workbench.
- Research requests share Ollama's slots. With one slot they wait for chats, and a change of adapter scales
  clears the slot's prompt cache. On the CPU reference host, ordinary generation ran at about the same speed
  with the reference adapter loaded at scale 0 as without the hook, and about a quarter slower while sweeps ran.
  The runner's memory grew by about 160 MB during research requests and kept it until Ollama unloaded the
  model; Ollama's memory estimate does not include it.
- Tensor probes and interventions inside the runner need an instrumented runner, which is not part of this
  release. [Implementation report](proposals/done/llm-research/llm-research-report.md)
