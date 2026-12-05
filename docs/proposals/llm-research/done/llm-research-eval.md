# Live model research: implementation plan

Plan for review · 3 December 2026 · baseline `f09bb9f` · [Proposal](llm-research-initial.md)

The decisions are recorded in the [original research To-do](https://github.com/lfech/local-ai-ferry/blob/39af680df0d031ce4b5961fa1de68c39a3adbe4b/docs/specification/todo.md#proposal-llm-research-todosmd-decisions).

Status: **awaiting the author's review**. Nothing here is implemented. The decisions in
[section 1](#1-decisions-for-the-author) change the specification and need the author's approval
before work starts. The [specification](../../../specification/) stays unchanged until then.

## Summary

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

## 1. Decisions for the author

Each row needs a decision. The recommendation is the option this plan assumes.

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

The documentation map in `AGENTS.md` would get one row for a new owner guide, `docs/research.md`.
Changing that table needs your approval.

## 2. Feasibility evidence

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
circuit-tracer and weight editing. [Section 9](#9-risks-and-unverified-assumptions) lists them.

## 3. Phase A — Specification

- [ ] **A1** The author decides D1–D10. An agent drafts the changes to
  `docs/specification/architecture.md` (profiles, networks, images, storage, backup table, CLI) and
  `docs/specification/testing.md` (research suite). The author approves them. Then add this cycle's
  items to `docs/specification/todo.md`.

## 4. Phase B — Research backend on the serving path

- [ ] **B1 Settings.** Add a `[research]` section to the working and packaged `config.ini` and to
  `config.py`:
  - `enabled = false` (env `LOAF_RESEARCH_ENABLE`)
  - `recipe = stories15m-moe-shakespeare`
  - `device = cpu`
  - `context_length = 4096`
  - `parallel = 2`
  - `secret_file = config/research.key`
  - `include_in_backup = true`

  Validate at load time. Enabled research needs a known recipe and a key file. `device = gpu`
  follows `[ollama] gpu_backend`. Done when unit tests cover parsing and validation and
  `docs/configuration.md` lists each key with its reason.
- [ ] **B2 Recipes.** Add `config/research/recipes/NAME.json`, with a packaged copy, and the module
  `loaf/research.py` with `IMAGE`, `SERVICE` and `PROFILE` constants like `websearch.py`. A recipe
  records:
  - its own `recipe_version`, separate from the experiment schema;
  - each file's source URL with a pinned revision, size, SHA-256 and license;
  - the adapter's `base_sha256`;
  - the architecture;
  - the expected runner `build_info` (a mismatch only warns).

  Parse strictly: reject duplicate keys and unknown fields, as `mcpo.parse` does. Add a
  standard-library GGUF header reader (`loaf/gguf.py`) for the import check (E16). Done when unit
  tests cover valid and broken recipes and adapter shape mismatches built from tiny GGUF fixtures
  written by the test itself.
- [ ] **B3 Staging.** Add `loaf download research`: a host-side standard-library download into a
  private temporary directory, with SHA-256 verification and the GGUF compatibility check. It then
  loads the files into `NAMESPACE-research` (`assets/<sha256>.gguf`, `recipes/`) through a disposable
  `--network none` container. It is idempotent: digests already present are skipped. The offline
  host gets the files with `loaf restore research`. Done when a second run downloads nothing and a
  corrupted file is refused before any volume change.
- [ ] **B4 Compose.** Add `compose.research.yml` to the files when research is enabled:
  - **Service `research-backend`** in profile `research-backend`, scale 1:
    - runs image `loaf/ollama-offline:NS` through a new wrapper `start-research-backend` in the
      `ollama-offline` stage, which execs `/usr/lib/ollama/llama-server` with `--offline --no-webui
      --metrics --host 0.0.0.0 --port 8080 -np N -c N --alias MODEL`, `--api-key-file
      /run/secrets/research-key`, and `--lora-scaled /research/assets/<sha>.gguf:0` for every
      adapter (E4);
    - is read-only, has `/tmp` on tmpfs and mounts the research volume read-only;
    - healthcheck: bash `/dev/tcp` to `/health`, verified to work in the image, which has no curl;
    - `restart: unless-stopped`, no published port;
    - GPU requests like Ollama's for `device = gpu`. `compose.cpu.yml` and the ROCm overlays also
      cover this service.
  - **Networks:** internal `research-inference`, which both WebUI services join, and internal
    `research-control`. The backend has no outbound route in either serving profile.
  - **`compose.research-webui.yml`** gives both WebUI services the `research-inference` network, the
    key secret and `ENABLE_OPENAI_API_PASSTHROUGH: "false"` (E6). Enabling or disabling research
    therefore recreates WebUI once, as enabling the terminal server does. After that, the provider
    sync needs no restart (E12).
  - **`plan()`** starts the backend in the serving `up` and stops it with its profile unless the
    other profile still serves, following the `web_search` and `mcpo` pattern.

  Done when the `plan()` unit tests cover every mode and a Compose config test renders both
  profiles.
- [ ] **B5 WebUI provider sync.** Extend the WebUI settings module
  (`docker/open-webui/mcpo_connections.py`, the file that already syncs every loaf setting):
  - append or refresh `http://research-backend:8080/v1` with the key;
  - set `prefix_id research`, tag `research` and `connection_type local`, keeping any `enable`,
    `tags` and `model_ids` that an administrator edited;
  - disable the untouched upstream placeholder with an empty key through its config entry (E11);
  - set `openai.enable = true`;
  - when research is disabled, remove only loaf's entry and reset `openai.enable` only if no other
    enabled provider remains;
  - in `drop_restored`, handle `research`.

  The sync runs at WebUI start and in the `loaf run` and `loaf restart` exec sync. Like the terminal
  key, it always runs, even with `disable_startup_config_sync`. Done when sqlite fixture tests cover a
  new volume, administrator providers, key rotation and removal.
- [ ] **B6 Status.** Add a research block to `loaf status` with these checks:
  - settings and recipe validity, and that every recipe digest is present in the volume;
  - that the image contains `/usr/lib/ollama/llama-server` and its `--version` matches the recipe,
    which only warns;
  - the backend container state;
  - definition drift between the Compose config hash and the container label, which says "apply
    with `loaf run PROFILE`";
  - `/props` (`build_info`, model path, lifetime nonce);
  - that every global adapter scale in `/lora-adapters` is 0, which **fails** otherwise;
  - that the WebUI provider is registered.

  Probes run in a disposable container from the controller image on `research-control`, with no
  external route. `-v` prints the full properties.
- [ ] **B7 One-GPU note (D9).** With `device = gpu`, run and status print that Ollama and the backend
  hold separate copies. Status `-v` shows the backend's offload lines from its log. The docs explain
  how to choose the resident backend before a session. This cannot be verified here; it needs a GPU
  host.

## 5. Phase C — Controller lifecycle

- [ ] **C1 Image and service.** Add `docker/research/` with `controller.py`, `client.py`, `runner.py`
  and `experiments/`, standard library only, from `python:3.12-slim-trixie@sha256:…`, the same base as MCPO,
  running as a non-root user. Service `research-controller`, profile `research`:
  - network `research-control`;
  - the research volume read-only, plus subpath `runs` read-write (the MCPO state pattern);
  - the key secret;
  - `read_only`, `cap_drop: [ALL]`, `no-new-privileges`, pids and memory limits;
  - a healthcheck through `client.py health`, `stop_grace_period: 30s`;
  - **no `depends_on`**, no Docker socket.

  The HTTP API listens on `127.0.0.1` inside the container (D10). `loaf build` builds the image when
  research is enabled.
- [ ] **C2 Commands.** Add these through the existing dispatcher and `plan()`, each under the project
  lock with `--dry-run`, `-v`, `--wait-timeout` and `--attach` (controller logs):
  - **`loaf run research`** checks that the backend runs and serves the configured recipe. It
    compares `/props` `build_info` and the model path with the recipe and that every global adapter
    scale is 0. Specific errors:
    - "The research backend is not running. Enable `[research]` and run `loaf run offline`."
    - "It serves another recipe; apply the settings with `loaf run offline`."

    After the checks: `up -d --no-build --pull never --no-deps --wait research-controller` (E10).
  - **`loaf stop research`** runs `down research-controller`. The controller cancels its jobs at the
    next arm boundary within the grace period.
  - **`loaf restart research`** runs `up --no-deps --force-recreate research-controller` and loads
    the changed controller settings. Changed backend settings need `loaf run PROFILE`, which
    recreates only the backend (E10).
  - Serving `stop` and `restart` stop the controller with the backend (D5).

  Done when `plan()` tests and a Docker test show unchanged WebUI, Ollama and backend container IDs.
- [ ] **C3 Job semantics.** Jobs are keyed by namespace and run ID and stored in
  `runs/jobs.sqlite`.
  - **Controller start:** any `running` run becomes `incomplete`.
  - **Each arm:** check the lifetime nonce (E9) and the global adapter scales before and after. A
  changed nonce ends the run as `runner-restarted`.
  - **SIGTERM:** finish the current request (bounded timeout), then mark the run `cancelled`.

  Repeated or concurrent `loaf run research` calls stay idempotent (verified for Compose; the lock
  serializes loaf).
- [ ] **C4 Status.** Show the controller state, the active jobs (run ID, state, start) and the last
  runs.

## 6. Phase D — The native experiment

- [ ] **D1 Manifest.** Define the schema `loaf.experiment/1` and check in
  `config/research/experiments/adapter-margin.json`:
  - recipe `stories15m-moe-shakespeare@1`;
  - prompt "Look in thy glass" with `add_special`;
  - candidates by token ID with their text (297 " in", 471 " was");
  - metric `logprob_margin`, pre-sampling;
  - arms `base` (0.0) and `adapter` (1.0), interleaved A, B, A, B;
  - three repeats, temperature 0, seed 1;
  - tolerance 1e-4 nats.

  Validate strictly.
- [ ] **D2 Adapter sweep** (controller), in this order:
  1. Resolve adapter IDs from `GET /lora-adapters` by asset path and record the mapping from ID to
     digest.
  2. On every arm, send **all** loaded adapters with explicit scales and refuse unknown IDs (E5).
  3. Tokenize with `/tokenize` and check that each candidate is a single-token continuation.
  4. Send `cache_prompt: false` and require `timings.cache_n == 0`.
  5. Read the scores from `n_probs = k` with `post_sampling_probs: false` and record the stage as
     `pre-sampling`. If a candidate is missing, retry with `n_probs = n_vocab`, recorded as
     `full-vocabulary`. If it is still missing, record `unavailable`, never 0.
- [ ] **D3 Records.** Write `runs/<run-id>/manifest.json`, the compact `result.json` (per-arm and
  per-example values, never only an average) and `raw/arm-NNN.json` (full responses including
  `generation_settings` and `timings`). The controller records:
  - the recipe version and the model and adapter digests;
  - the input IDs;
  - the chat-template SHA-256 from `/props.chat_template`;
  - seed, sampler chain, quantization (`model_ftype`), batch and slot (`id_slot`) and cache policy;
  - `build_info` and the lifetime nonce;
  - cold and warm timings: the first arm after a new nonce counts as cold.

  `loaf` adds the Docker-side identity at submit and at finish, because the controller has no Docker
  access: backend and controller container IDs, `StartedAt`, image IDs, the kernel, the CPU model and
  the GPU driver from the status probe.
- [ ] **D4 Commands (D1).**
  - `loaf experiment submit FILE|NAME [--wait]`
  - `list`
  - `show RUN`
  - `cancel RUN`
  - `export RUN --output PATH [--with-raw]`
  - `reproduce RUN`, which reruns the recorded manifest, compares within tolerance and reports drift
    and platform differences.

  Each goes through `docker compose exec -T research-controller python3 /opt/loaf-research/client.py
  …`, with documented exit codes.
- [ ] **D5 Numerics.** Each recipe declares a tolerance for its reference platform. Reproduction
  reports drift across hardware and does not hide it.

## 7. Phase E — Transfer, documentation and tests

- [ ] **E1 Backup types (D6).** Add `research` and `research-runs` and `--no-research`. Restore
  `research` into a new or empty volume, and remove loaf's WebUI provider when the backup left
  research out. The `images` type adds `loaf/research` when research is enabled. The backend image is
  already in it.
- [ ] **E2 Offline completeness.** Status reports "research assets complete" when every recipe
  digest is present. Verify with networking disabled that a restored project resolves every
  dependency.
- [ ] **E3 Licenses.** Add a license field for every pinned file in the recipe and update
  `docs/commercial-use.md` and the notices for the controller base image.
- [ ] **E4 Documentation.** Add a new owner guide, `docs/research.md`, for concepts, the claims per
  observation type (live, new request, replay), recipes and records. Update `cli-help.md`,
  `configuration.md`, `launcher.md`, `open-webui.md` (provider sync, admin-only visibility, adapter
  presets through custom parameters), `transfer.md` and `troubleshooting.md`.
- [ ] **E5 Tests.** Fast unit tests for B1–B6, C2–C3 and D1–D4. A Docker suite gated by
  `[tests] run_research_tests` with the CPU recipe (about 90 MB, cached for offline runs): the
  release scenario on one host. Record the results in `docs/records/`.

### Release milestone acceptance

1. On an offline host with research enabled, `loaf run offline` serves Ollama, WebUI and the backend.
   Record the three container IDs.
2. Start an ordinary WebUI chat on `research.<model>` with streaming and temperature 0.
3. While it streams: run `loaf run research`, then `loaf experiment submit adapter-margin --wait`,
   then `loaf stop research`.
4. Check:
   - the stream equals a reference run;
   - the three container IDs are unchanged;
   - all arms share one lifetime nonce and base digest;
   - the global adapter scales are still 0;
   - the run has `result.json` with the margin per arm and repeat.
5. `loaf backup` includes `research` and the images. Restore on a second compatible host. Then
   `loaf experiment reproduce RUN` must stay within tolerance.

## 8. Gated follow-ups

Each item starts only when a concrete experiment needs it, as the proposal suggests.

- [ ] **G1 Telemetry.** llama-server already exposes Prometheus `/metrics` behind the key. First, put a metrics
  snapshot into each run record. OpenLIT or Langfuse would be an optional extra stack with its own
  storage. Neither was evaluated here.
- [ ] **G2 Instrumented runner.** A CPU prototype of the eval-callback route at `b12651` worked
  (E18). Plan:
  - a separate image stage that builds the same llama.cpp tag as Ollama's pin, adds Ollama's
    compatibility patch and a loaf probe patch, and copies in the same backends;
  - a versioned probe plan (operation, runner generation, owning request, phase, token, layer,
    tensor selector, budget);
  - measured overhead for three states: dormant, armed-but-idle and active.

  The callback receives tensors without batch ownership; the prototype captured mixed rows when two
  requests shared a batch. The patch must publish the set of sequences in the current batch, and
  capture must **fail closed** when another slot shares the batch.

  The callback is fixed when the context is created. Because an installed callback can keep the
  CUDA backend from using its graph capture, "dormant" may need a runtime switch in the scheduler
  rather than a callback that always declines. Measure this on CUDA before deciding.
- [ ] **G3 Agent operations.** An MCPO tool asks the controller for a preview and a bounded lease
  bound to a WebUI chat ID (E15). A WebUI inlet filter function, shipped like the existing example
  functions, adds the lease's `lora` scales to that chat's next request. When the controller is down,
  the filter passes requests through unchanged. Probes beyond adapters need G2.
- [ ] **G4 NNsight/vLLM provider.** A separate, fully pinned PyTorch, CUDA and model stack with its
  own memory budget. Label studies that compare backends as replays. Not verifiable here: no GPU and
  7.7 GB RAM.
- [ ] **G5 circuit-tracer and weight edits.** Offline jobs with declared compatibility between
  checkpoint and feature dictionary, memory needs and artifact formats. An exported edit becomes a
  new versioned artifact only on explicit request. Same hardware gate as G4.

## 9. Risks and unverified assumptions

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

## Appendix: verified request shapes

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
