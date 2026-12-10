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
| Telemetry collector and OpenLIT | The insight services | Forward and show research and chat traces and runner metrics. [Insight](insight.md) |
| Research volume | `NAMESPACE-research` | Recipes, adapters with their identity records, experiment manifests and runner hooks. Ollama mounts it read-only. |
| Runs volume | `NAMESPACE-research-runs` | Each run's manifest, recipe, environment, raw responses and result. |

There is one copy of each model: experiments use the runner that Ollama loaded for chats. A run
records its observation type `new-request`: new requests to the runner that serves ordinary chats.
Observing ordinary requests themselves, and replays on another runtime, are other claims.

A runner's lifetime is its generation: the dispatcher names it `PID-STARTTIME`. A request to an ended
generation fails, so a reload or restart always ends the run that used it.

## Enable research

`[research] enabled = true`, the shipped setting, starts the dispatcher with Ollama and lets the research hook
load staged adapters. A runner whose adapters cannot be determined or read does not start, so Ollama reports an error
instead of serving the model without them. With the master switch off, the hook passes the runner through and loaf stops the
controller on the next serving start.

The master switch and `[research.controller]` accept three startup modes, like the
[insight services](insight.md#enable-insight), which follow only their own sections.

| `enabled` | Startup |
| --- | --- |
| `false` | Off. |
| `true` | Starts with `loaf run offline` or `loaf run online`. |
| `manual` | Starts with `loaf run research` after a serving profile is running, or with the first research command that needs it. |

The master switch decides how the controller starts. `true` follows `[research.controller]`: `true` starts it
with the serving profile, `manual` with `loaf run research`. `manual` keeps the hook and dispatcher on but holds the
controller back until `loaf run research` or until a research command needs it. `false` turns all of it off. The
controller defaults to `manual`. The [MS-SWIFT web UI](#the-ms-swift-web-ui) uses the same three modes in
`[research.ui]`.

1. Run `loaf setup research-key`, then `loaf build` on the connected preparation host. The setup part creates
   the key of the dispatcher, the controller and the collector's runner metrics scrape.
2. Download the recipe's model with the other models, for example
   `loaf download models --models-file model-examples/models.research.ini`.
3. Stage the recipes with `loaf download research`.
4. Start serving with `loaf run offline`. Use `--cpu` on a CPU-only host.
5. Start the research services set to `manual`, the controller and the web UI, with `loaf run research`.
   Research commands such as `loaf research submit` start the controller themselves while a serving profile with the
   dispatcher runs. `loaf stop research` stops them while serving continues. The insight services follow
   `loaf run insight` and `loaf stop insight`. A serving restart stops all of them first and starts the services
   set to `true` again.

`loaf status` reports the staged adapters, the dispatcher and the controller with the insight services.

## Train and export with MS-SWIFT

`[research.training] enabled = true` and `loaf build` build the `loaf/swift` worker image, which carries MS-SWIFT,
and, in the CUDA variant, vLLM, plus the llama.cpp converter. `[images] swift_image` selects the variant:
`loaf-swift-cuda` (default, about 26 GB, uses the GPUs) or `loaf-swift-cpu` (2.31 GB, without vLLM, for hosts without a GPU
and for tests). Serving-only deployments never build it. Each command below runs one disposable worker container
without a network, as the image's unprivileged user. It reads the research models volume and one dataset file
read-only and writes only the `NAMESPACE-research-training` volume, which backups save as `research-training` with the
worker image. [Configuration](configuration.md#settings-and-shipped-defaults)

```bash
# config/research/datasets/styles.jsonl holds one {"messages": [...]} per line; prompts.jsonl the prompts.
loaf research train qwen2.5-0.5b-instruct styles --name styles-1 --max-steps 50
loaf research evaluate qwen2.5-0.5b-instruct prompts --adapter styles-1 --name styles-eval
loaf research export-model styles-1 --as qwen-styles
loaf research compare styles-eval qwen-styles
loaf research outputs
```

The model is a folder of the research models volume, which `loaf download models` or `loaf import models` fills from a
`[models.research.NAME]` entry. A run, evaluation or export that already exists is refused, and each manifest records
the base model, the dataset or adapter and the tool versions. `export-model` merges the adapter into the model,
converts it to GGUF with the pinned llama.cpp commit, imports the file as the Ollama chat model after `--as` (the same
way as `loaf import models`, so serving stops during the import) and removes the merged folder. It writes
`chat-import.json` with the chat name and the GGUF's SHA-256 next to the export manifest. An existing chat model is never
replaced.

The same prompts then run on the real serving stack. `research compare` answers an evaluation's prompts with the
chat model in a disposable Ollama container without a network and writes `ollama-answers.jsonl` and
`comparison.json` into the evaluation folder: both answers per prompt, whether they match exactly, and the counts.
`research outputs` calls an export releasable once such a record exists for its chat model and GGUF. Differences are
expected between MS-SWIFT's inference and Ollama's; the record shows them instead of hiding them.

### The MS-SWIFT web UI

`[research.ui] enabled = true` starts `swift web-ui` from the worker image with the same mounts and an offline
environment, published only on `127.0.0.1` at `[research.ui] port` (default 7861). `manual` starts it with
`loaf run research`; `loaf stop research` stops it. The UI is for the operator alone. It has no accounts and no
separate researcher workspaces, can start training and run arbitrary commands inside its container, and must not
be exposed through a reverse proxy, an SSH forward to other people or a changed bind address. It sees the research
models volume read-only and writes its outputs next to those of the commands, in the training volume.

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

The example recipe `qwen2.5-7b-instruct-styles` needs a GPU with about 6 GB of memory. It pairs
Qwen2.5-7B-Instruct Q4_K_M (Apache-2.0, 4.7 GB) with two style adapters that llama.cpp's maintainers
converted to GGUF: `human-like` (rank 64, 726 MB) and `qwerus` (rank 32, 364 MB). The adapter repositories
state no license; the recipe names the licenses of the fine-tunes they come from (Apache-2.0 and MIT). No
experiment ships for it. To use it, add the model and select the recipe:

```ini
# models.ini
[models.chat.qwen2.5-7b-instruct]
model_gguf = hf.co/bartowski/Qwen2.5-7B-Instruct-GGUF:Q4_K_M
revision_gguf = 8911e8a47f92bac19d6f5c64a2e2095bd2f7d031

# config.ini
[research]
recipes = stories15m-moe-shakespeare, qwen2.5-7b-instruct-styles
```

Then run `loaf download models` and `loaf download research`. Both adapters also change the token embedding
and the output layer; staging checks the embedding pair in llama.cpp's order, A as [rank, vocabulary] and B as
[rank, embedding].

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
the F16 model on llama.cpp. [Research summary](proposals/done/llm-insight.md)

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

API v1 serves `loaf research`. These API v2 endpoints are available to operators inside the controller container.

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

The operator API listens on loopback inside the controller container. `loaf research` reaches it with
`docker compose exec` and authenticates with the research key. This is the supported path for inspecting
and exporting existing runs, including runs submitted through the retired account API.

The loaf administrator will provision MS-SWIFT accounts manually once the pinned deployment is qualified.
[Research proposal](proposals/llm-research.md)

## Backups

Transfer settings and images with the research data for disconnected use. The `research` and `research-runs`
types carry staged artifacts and run records; the dashboards' types are described in
[Insight](insight.md#backups). Run `loaf setup research-key` before starting the restored deployment.
[Archive types](transfer.md#select-archive-types)

## Acceptance check

The research gate runs the reference fixture with the locally built images in two disposable namespaces. It
downloads the 73 MB reference model, so it needs Hugging Face access once. Enable OpenLIT and the telemetry collector
before building the images. [Enable research](#enable-research)

```bash
RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1 .venv/bin/python -m unittest discover -s python-package/tests \
    -t python-package -p 'test_docker_research.py' -v
```

It checks that the conformance margins match the CPU reference within 0.001 nats on the pinned build, six
ordinary streams through the same runner stay identical to their reference, and the serving containers keep
their IDs. It checks that the dispatcher refuses partial or unknown adapter scales, global changes and ended
runners, and that reproduction after a restore into the second namespace drifts by at most 0.0001 nats. The gate also
checks the exported measurements against the local margins, chat trace privacy defaults, runner metrics, bounded
retry reporting while OpenLIT is stopped, and an OpenLIT backup and restore.
Add `RUN_GPU_TESTS=1` to exercise the same workflow on NVIDIA. The gate checks that CUDA was loaded
and reports the device, runner build and generation, model digest, container IDs and observed deviations.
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
  release. [Research summary](proposals/done/llm-insight.md)
