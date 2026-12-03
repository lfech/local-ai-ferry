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
| Research dispatcher | The serving Ollama container | Finds the hooked runners and forwards an allowlist of their endpoints to the controller on the internal `research-control` network. It never forwards a request that changes a runner's global state and refuses incomplete adapter selections. |
| Research controller | `loaf/research`, service `research-controller` | Runs experiments, one at a time, and records them in the runs volume. It has no Docker access. |
| Research volume | `NAMESPACE-research` | Recipes, adapters, experiment manifests and runner hooks. Ollama mounts it read-only. |
| Runs volume | `NAMESPACE-research-runs` | Each run's manifest, recipe, environment, raw responses and result. |

There is one copy of each model: experiments use the runner that Ollama loaded for chats. A run
records its observation type `new-request`: new requests to the runner that serves ordinary chats.
Observing ordinary requests themselves, and replays on another runtime, are other claims.

## Enable research

1. Set `[research] enabled = true` and create the key: `loaf setup research-key`.
2. Download the recipe's model with the other models, for example
   `loaf download models --models-file model-examples/models.research.ini`.
3. Stage the recipes: `loaf download research`. This needs the images of `loaf build`.
4. Apply the settings to serving: `loaf run offline`. Ollama is recreated once, with the hook active.
5. Start the controller at any time: `loaf run research`. Stop it with `loaf stop research`; it also stops
   with `loaf stop` and `loaf restart` of the serving profile.

`loaf status` reports the staged adapters, the dispatcher and the controller.

## Prepare a recipe

A recipe in `research/recipes/NAME.json` of a settings layer names the base model by the SHA-256 of its
weights in the Ollama store, and each adapter by URL, size, SHA-256 and license. `[research] recipes` selects
the recipes that `loaf download research` stages. Staging downloads only missing adapters, checks size and
SHA-256, and checks that each LoRA tensor pair fits the model's tensors and hyperparameters. It also stages
the experiment manifests in `research/experiments/` that use a staged recipe.

The shipped CPU reference recipe `stories15m-moe-shakespeare` uses llama.cpp's test model
`ggml-org/stories15M_MOE` (MIT) with its Shakespeare adapter. It is for verification, not for chat.

A model runner loads the adapters staged for it when Ollama loads the model next. A run reloads an older runner
through Ollama when the model is idle; under continuous chat traffic the reload waits up to two minutes.

## Run an experiment

```bash
loaf research submit adapter-margin --wait
loaf research show RUN
loaf research reproduce RUN --wait
loaf research export RUN --output run.tar.gz
```

An adapter sweep's manifest lists examples, each with a prompt and two candidate continuations of one token,
and arms with adapter scales; the first arm is the baseline. The metric is log p(candidate 1) − log p(candidate
2) before sampling. Each request sends every loaded adapter with an explicit scale and recomputes the prompt
without the cache. A candidate outside the top-k probabilities is scored from the full vocabulary; a score
that is still missing stays missing and never counts as zero. The result reports every arm per example with
its spread over the repeats and its effect against the baseline, so an average cannot hide a reversal.

A run stops when the runner's lifetime ends, when a global adapter scale is not 0, or when the runner reuses a
cached prompt. `reproduce` compares each arm's mean with the original run within the manifest's tolerance and
names a different runner build.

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

## Limits

- GPU runners have not been tested yet; the hook and dispatcher do not depend on the backend.
- Research requests share Ollama's slots. With one slot they wait for chats, and a change of adapter scales
  clears the slot's prompt cache.
- Tensor probes and interventions inside the runner need an instrumented runner, which is not part of this
  release. [Implementation report](proposals/llm-research/llm-research-report.md)
