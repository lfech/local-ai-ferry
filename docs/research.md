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
| Research hook | `loaf/ollama-offline`, `loaf/ollama-online` | Ollama starts its llama.cpp runner, llama-server, through the hook. Without `[research] enabled = true` the hook runs it unchanged. With it, a runner also loads the adapters that are staged for its model's weights, each at scale 0, so ordinary chats keep the base model. |
| Research dispatcher | The serving Ollama container | Finds the hooked runners and forwards an allowlist of their endpoints to the controller on the internal `research-control` network. It never forwards a request that changes a runner's global state. Each completion must carry a scale for every loaded adapter, named by the SHA-256 of its file or by the runner's adapter ID; the dispatcher refuses it while a global scale is not 0, and refuses its answer if the runner reused cached prompt tokens. |
| Research controller | `loaf/research`, service `research-controller` | Runs experiments, one at a time, and records them in the runs volume. It has no Docker access. |
| Research volume | `NAMESPACE-research` | Recipes, adapters with their identity records, experiment manifests and runner hooks. Ollama mounts it read-only. |
| Runs volume | `NAMESPACE-research-runs` | Each run's manifest, recipe, environment, raw responses and result. |

There is one copy of each model: experiments use the runner that Ollama loaded for chats. A run
records its observation type `new-request`: new requests to the runner that serves ordinary chats.
Observing ordinary requests themselves, and replays on another runtime, are other claims.

A runner's lifetime is its generation: the dispatcher names it `PID-STARTTIME`. A request to an ended
generation fails, so a reload or restart always ends the run that used it.

## Enable research

1. Research is enabled in the shipped settings. `loaf setup` creates its key; on an existing project run
   `loaf setup research-key`. Set `[research] enabled = false` to serve without the hook.
2. Download the recipe's model with the other models, for example
   `loaf download models --models-file model-examples/models.research.ini`.
3. Stage the recipes: `loaf download research`. This needs the images of `loaf build`.
4. Apply the settings to serving: `loaf run offline`. Ollama is recreated once, with the hook active.
5. Start the controller at any time: `loaf run research`. Stop it with `loaf stop research`; it also stops
   with `loaf stop` and `loaf restart` of the serving profile.

`loaf status` reports the staged adapters, the dispatcher and the controller.

## Prepare a recipe

A recipe in `research/recipes/NAME.json` of a settings layer names the base model by the SHA-256 of its
weights in the Ollama store, and each adapter by size, SHA-256, license and its source: an https `url`, or a
`file` that a settings layer keeps in `research/adapters/`, such as an adapter trained on another machine.
`[research] recipes` selects the recipes that `loaf download research` stages. Staging downloads only missing
adapters and checks each one before the volume changes:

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
the F16 model on llama.cpp. [Implementation report](proposals/llm-research/llm-research-todo-report.md)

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
names a different runner build.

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
`expected` block holds the margins measured with llama.cpp `f5e6915c2` on CPU and a tolerance of 0.01. Its run
reports `Conformance … passed` and records the qualification. The device is the set of ggml backends that the
runner loaded, so a CUDA or ROCm runner needs its own conformance run.

With `[research] api_port`, scripts use the controller's HTTP API with the research key as a bearer token. API
v1 serves `loaf research`. API v2 serves other clients:

| Request | Result |
| --- | --- |
| `GET /v2/capabilities` | Operations, where they are qualified, formats, limits, the loaded runners and each staged experiment's `manifest_digest`. |
| `POST /v2/runs` | Starts the staged experiment with `{"manifest_digest": "sha256:…", "requires": [operations], "runner": generation}`; `requires` and `runner` are optional. |
| `GET /v2/runs/RUN` | The run's state, result and reproduction, as in API v1. |
| `POST /v2/runs/RUN/cancel` | Cancels the run at its next request; finished measurements stay recorded. |

`POST /v2/runs` answers `202` with the run ID and its status URL. An `Idempotency-Key` header makes a retry
safe: the same key with the same body returns the first run with `"replayed": true`, also after a controller
restart, and never starts a second one. It answers `409` when the key was used for another body or the
`runner` generation ended, and `422` for an operation the controller does not offer or a digest that no staged
experiment has. A run whose required operation is not qualified on its runner fails before its first
measurement.

## Reachability

The controller's API listens inside its container; `loaf research` reaches it with `docker compose exec`.
`[research] api_port` publishes it on `api_bind_address` for scripts; every request then needs the research key
as a bearer token. The published network has IP masquerading off, so the controller still gets no outbound
connections.

## Telemetry with Langfuse or OpenLIT

With `[research] otlp_endpoint`, the controller sends each measurement as an OpenTelemetry trace over OTLP/HTTP:
GenAI attributes for model, parameters and token usage, and `loaf.research` attributes for arm, scales and
margin. `otlp_network` names the existing Docker network of the receiving deployment, and `otlp_headers_file`
holds its credentials as `Header: value` lines.

| Backend | Endpoint | What it shows |
| --- | --- | --- |
| Langfuse | `http://langfuse-web:3000/api/public/otel` with `Authorization: Basic BASE64(public:secret)` | Each run as an experiment, each measurement as an item and generation with a `logprob-margin` score; reproductions compare item by item. Set `HOSTNAME=0.0.0.0` on Langfuse's web service so it answers on the shared network. |
| OpenLIT | `http://openlit:4318` | The measurements as GenAI requests in its trace store and dashboards. |

For ordinary chats, the example WebUI function
[OpenTelemetry Chat Traces](examples/functions/otel_chat_traces.py) sends one GenAI span per chat completion
to the same endpoint; it leaves message text out unless `include_content` is on and hashes user IDs. Open
WebUI's own `ENABLE_OTEL` traces are HTTP and database spans, which suit OpenLIT but not Langfuse. Disable
both tools' telemetry and pin their images for an offline host.

## Backups

`research` saves the research volume and `research-runs` the runs volume. Without type names, a backup saves
`research` while research is enabled, and `research-runs` only with `[research] include_runs_in_backup =
true`. The `images` type carries `loaf/research`. [Transfer](transfer.md)

## Acceptance check

The research gate runs the reference fixture with the locally built images in two disposable namespaces. It
downloads the 73 MB reference model, so it needs Hugging Face access once.

```bash
RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1 .venv/bin/python -m unittest discover -s python-package/tests \
    -t python-package -p 'test_docker_research.py' -v
```

It checks that the conformance margins match the pinned CPU build within 1e-4 nats while six ordinary streams
through the same runner stay identical to their reference, that the serving containers keep their IDs, that the
dispatcher refuses partial or unknown adapter scales, global changes and ended runners, and that a reproduction
after restoring the models and both research volumes into the second namespace drifts by at most 1e-4.
`LOAF_TEST_RESEARCH_TAG` selects the image tag to test instead of `latest`; the images must carry the checkout's
research scripts.

## Limits

- GPU runners have not been tested yet; the hook and dispatcher do not depend on the backend, and capabilities
  stay unqualified on a device until a conformance run passes there.
- Training, telemetry collectors and dashboards are not part of loaf yet; the controller exports OTLP to an
  existing deployment (see above).
- Research requests share Ollama's slots. With one slot they wait for chats, and a change of adapter scales
  clears the slot's prompt cache. On the CPU reference host, ordinary generation ran at about the same speed
  with the reference adapter loaded at scale 0 as without the hook, and about a quarter slower while sweeps ran.
  The runner's memory grew by about 160 MB during research requests and kept it until Ollama unloaded the
  model; Ollama's memory estimate does not include it.
- Tensor probes and interventions inside the runner need an instrumented runner, which is not part of this
  release. [Implementation report](proposals/llm-research/done/llm-research-report.md)
