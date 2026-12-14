# Development record

[Project overview](../../README.md) · [Development backlog](../specification/todo.md) ·
[Verification record](verification.md)

Git milestones use commit timestamps. Working-tree milestones use the
associated verification time where it was recorded.
Earlier entries use the current names for commands, paths and artifacts.

[Older entries](archive.tar.gz)

## 2026-12-14 18:00 CET — Author answers Q5–Q9, I12–I14

- Q8: `[transfer] export_dir` (default `exports/`, Debian `/var/lib/loaf/exports`) and `archive_version_min` replace
  `backup_dir` and `backup_version_min`, which are refused with their replacement; `--export-dir` replaces
  `--backup-dir`; the standalone launcher marker says "export launcher".
- I12: `loaf research export` no longer registers into the running Ollama. It and `loaf model import` stop the chat
  serving profile, register through the offline import container and start the profile again as it ran (CPU or GPU);
  the research web UI keeps running. The live registration code is removed.
- I13/I14: `loaf model export` streams the Modelfile and every file it names (weights and projectors) straight into
  `--to`, with one model size of extra disk; `loaf model import DIR` takes such a folder. Ollama 0.40 refuses LoRA
  `ADAPTER` files ("LoRA adapters are no longer supported"), so projectors are the practical multi-file case.
- Q5: vLLM has no switch of its own; `[images] swift_mode` decides. Q9: BAK-5 says a selection that starts with `PART`
  or `+PART` starts from nothing and one that starts with `-PART` from the defaults. Q6/Q7: `testing.md` wording.
- Specification: RES-4, EXP-5 (unchecked) and MOD-5 follow the answers; the active issue list is empty.

## 2026-12-14 CET — Web UI gate fix, measurement datasets; export/import, model commands and volume names

- Fix: with `[research.ui]` enabled, the UI also joins `research-llm`, and `--server_name research-ui` resolved to that
  address, so the UI listened only where Ollama and the measure workers are, and the gate got "connection refused" and
  stayed unhealthy (`loaf run research` failed after 260 s). The UI now binds to the alias `research-ui-backend`, which
  exists only on its internal network; the gate and the health check use it.
- Fix: `research measure` accepted chat `messages` datasets, which EvalScope scores against an empty target (always 0).
  The worker now refuses records without the fields of their format and names the first such line; the guide no longer
  offers `messages` for `general_qa`.
- Author decisions 10–12 (resolutions), implemented: `loaf export`/`loaf import` replace `backup`/`restore`, and all
  their messages say export/import. `[transfer] default_volumes_included`, `default_images_included` and
  `default_optional_parts` replace the four `include_in_backup` keys; by default the `swift` image and the
  `models-training` volume stay out, and any image may be left out (import warns when archive and host both lack a
  mandatory one). Archive format 4 records files, bytes and image ID, size and layers. Export and import print every
  part from version to version (export against the newest earlier export) and ask; without a terminal they need
  `--yes`. Checks that can refuse run before the question; the wheel-cache preparation, which writes, runs right after
  it and before the executable build.
- `loaf model import PATH --as NAME` (GGUF file or safetensors folder, writes the models.ini entry) and `loaf model
  export NAME --to DIR` replace `loaf import models`, `[transfer] export_models`/`import_models` and the
  `--export`/`--import` flags; import never starts services.
- Volumes and archive types renamed after their function: models, models-research, chats, terminals, tools,
  models-training, telemetry (+ telemetry-dashboard volume). No migration; the upgrade guide copies the old volumes.
  The author's default deployment got copies under the new names (old volumes kept).
- Found and fixed live: `compose.yml` and `compose.mcpo-webui.yml` still mounted the old `mcpo` volume, which made
  Compose refuse every command; a new unit test checks that every named volume mount of every Compose file is declared.
- Specification: BAK-1/3/4/5/6, new BAK-7, RST-1/4/5/6, MOD-1/5 and WUI-1 reworded and unchecked until verified.
  Open: Q7 (testing.md wording), Q8 (remaining `backup_*` names), I12 (`model import` stops chat).

## 2026-12-12 CET — MS-SWIFT owns research; configurable image bases (working tree)

- Research: MS-SWIFT's web UI trains and evaluates checkpoints during training (`--eval_use_evalscope`, offline,
  EvalScope 1.10.0 with trimmed dependencies, NLTK `punkt_tab` pinned in the image). `loaf research train`,
  `evaluate` and `compare` are removed. `loaf research export CHECKPOINT --as NAME` takes LoRA or full checkpoints
  from `ui/`, checks the base model and registers the GGUF with the running Ollama without stopping chat.
  `loaf research measure` scores an export through Ollama over the internal `research-llm` network until
  `swift eval` works offline (it imports `opencompass`). Stopping or restarting chat leaves the web UI running.
- Specification: `docs/specification/architecture.md` became the user guide `docs/architecture.md`; the
  specification is now the hierarchical `docs/specification/requirements.md` with checkboxes.
- Images (decision 7): every `[images] <name>_image` names the upstream base, `<name>_image_hash` optionally pins
  its digest and `ollama_mode` / `swift_mode` select the recipe variant. The OpenLIT app and ClickHouse bases are
  configurable too. Shipped defaults keep the previous versions and digests.
- Dependencies: D22 narrowed to the export coupling (risk 9); D20 no longer covers a compare container.

## 2026-12-11 00:30 CET — Live research path removed (decision 6)

- Removed the Ollama runner hook and dispatcher, the research controller and its image, the research key, staged
  recipes and experiments, `loaf download research`, `setup research-key`, `[research]`, `[research.controller]`,
  `[tests] run_research_tests`, the controller commands and the `research` and `research-runs` backup types, which
  are now refused as retired. Ollama runs its stock runner. `loaf research` keeps list, train, evaluate, export,
  compare and ui-account.
- The telemetry collector has its own `loaf/telemetry` image, runs as nobody without capabilities and forwards only
  Open WebUI's chat traces. The OpenLIT research dashboard example went with the runner metrics.
- Stopping one profile removes only its containers with `compose rm --stop`, so shared networks stay.
- Guides, dependencies (D18 and D19 removed), proposal graphs and the affected specification text follow the removal.

## 2026-12-10 23:45 CET — Documentation pass, dataset check and upstream dependencies

- Documentation: 17 corrections across the guides, among them the research archive row, the manual research mode,
  the controller default, `setup`'s terminal key, the removed Open WebUI login patch, the services table, the
  OpenLIT sign-in comment in `config.ini`, `research-training` in `backup --help`, and current example versions.
  The workflow in the development specification is renumbered and its links point to existing headings.
- `research train` and `research evaluate` check the dataset or prompt file on the host and name the first wrong
  line, instead of failing inside the worker.
- [Dependencies](../issues/dependencies.md) D18 to D26 document the version-sensitive parts of Ollama, llama-server,
  MS-SWIFT and its web UI, OpenLIT, the collector, MCPO and SearXNG. Nothing breaks on the pinned versions.

## 2026-12-10 23:00 CET — Audit fixes for the web UI gate; datasets and Modelfile checks

- Author decisions: the architecture text of the gate is approved; the web UI sees the datasets of every settings
  layer (resolution 5): loaf copies them, with their permissions, into a read-only folder before each start.
- Audit fixes in the gate: no cookies reach the UI (the browser also sends Open WebUI's session to other ports of the
  host); requests from scripts of another origin, also GETs, get 403, Gradio's CORS headers are dropped and the UI
  never shows in a frame; the sign-in form is read whole; up to four concurrent sign-ins with 429 beyond, the
  failure delay outside any lock, and unknown accounts cost the same hashing; only origin-form paths are forwarded,
  and client errors give 502. The cookie name carries the namespace. The gate needs only `DAC_READ_SEARCH`.
- `research ui-account` prints the password before the restart, refuses removing the last account while the UI runs,
  also restarts a restarting gate and refuses `--dry-run` with its own message.
- Packaging: `pyproject.toml` lacked the worker scripts, `gate.py`, Ollama's import and comparison scripts, the
  GPU web UI overlay and the sample datasets, and still named removed vLLM files. A new test checks that package-data
  names every deployment file and that no pattern is stale.
- The import refusal for a name that only a stale saved Modelfile holds now names that file.

## 2026-12-10 21:00 CET — M0 prototype complete; sign-in gate for the MS-SWIFT web UI

- M0 gate passed live on the RTX 4070 Ti SUPER in test namespaces `m0` and `m0r`: chat in Open WebUI, GPU training,
  vLLM evaluation, GGUF export into Ollama, comparison, chat with the export, backup and restore of both stores.
  [Verification record](verification.md)
- MS-SWIFT 4.6.2 has no authentication and its own code recommends a reverse proxy for any exposure. The new
  `research-ui-gate` service (`gate.py` in `loaf/swift`, aiohttp from the image) is the only published part: a
  sign-in form, 12-hour in-memory sessions with an `HttpOnly`, `SameSite=Strict` cookie, an origin check for
  state-changing requests, serialized sign-ins with a delay after failures, and streaming forwarding to the UI. The
  UI listens only on its address in the new internal `research-ui-backend` network and never sees the accounts.
- Accounts: `[research.ui] accounts_file` (default `config/research-ui.accounts`, owner-only, scrypt hashes) and the
  new `loaf research ui-account NAME [--remove]`, which generates the password, prints it once and recreates a running
  gate. `loaf run research` and serving with the UI set to `true` refuse to start it without an account. Backups do
  not carry the file, like the research key.
- Shipped sample datasets `config/research/datasets/ferry-facts.jsonl` and `ferry-prompts.jsonl` for the guide's
  workflow. Fixed `loaf status` crashing with training on and research off, and stale `export-model` and `outputs`
  names in the settings comments and guides.

## 2026-12-10 17:05 CET — M0 audit fixes

- Author decisions 2–4 in [resolutions](../issues/resolutions.md): `research export` restarts the serving profile it
  stopped; the web UI writes only to `ui/` of the training volume and gets the GPU and read-only datasets;
  `research export`, `research archive` (run archive) and one `research list`.
- Fixes for the audit: imports refresh or refuse saved Modelfiles; one comparison record per chat model; Docker
  failures in volume and chat checks are errors; releasability needs the export's own adapter manifest and the
  GGUF that Ollama serves now; evaluations keep multi-turn context; GPU workers use `--shm-size` and a vLLM memory
  share of 0.5; chat names are lowercase everywhere; failed exports remove `merged/`.

## 2026-12-10 16:37 CET — MS-SWIFT worker in the loaf CLI

- Author decisions: GPU worker by default with a CPU build for tests; the MS-SWIFT web UI as an operator tool without
  researcher workspaces; `loaf run insight` for OpenLIT and `loaf run research` for the research services, which
  research commands start themselves.
- `[images] swift_image` selects the `loaf-swift-cuda` (26.6 GB) or `loaf-swift-cpu` (2.5 GB) target; both carry
  gradio 5.32.1 for the web UI and a static `llama-quantize`. `[research.training]` enables the build and the
  commands, `[research.ui]` the web UI.
- New `loaf research train`, `evaluate`, `export-model`, `compare` and `outputs`, the
  `NAMESPACE-research-training` volume and the `research-training` backup type. MS-SWIFT's model type and template
  come from its registry for the pinned repository.

## 2026-12-10 15:10 CET — Chat and research model stores, MS-SWIFT worker prototype

- Author decision: Ollama serves GGUF chat models, MS-SWIFT with vLLM trains safetensors research models, and
  results return to chat as exported GGUF models. Approved architecture section
  [Chat and research models](../architecture.md#research-with-ms-swift); M0 prototype milestone
  added at the top of the [research backlog](../proposals/llm-research-todo.md#m0--working-prototype).
- `models.ini` takes `[models.chat.<name>]` and `[models.research.<name>]`, each with one revision-pinned Hugging
  Face source or a local `path`. `loaf download models` fetches and verifies the files on the host and imports them
  in a network-disabled Ollama container; `loaf import models` imports local entries. Research models land in
  `NAMESPACE-research-models` with `loaf-model.json`; the `research-models` backup type replaces `vllm`.
- Removed vLLM chat serving: `[vllm]`, its profiles, inference routers, signing key, grants and pins. Open WebUI
  no longer carries source patches (dependency D7 resolved).
- New worker image `loaf/swift` (MS-SWIFT 4.6.2, vLLM 0.34.0, vLLM GGUF plugin 0.0.5, llama.cpp converter
  `f7c9e79`) with `train.py`, `evaluate.py` and `export.py`; `tests/test_docker_swift.py` is opt-in.
  Not yet wired into the CLI.

## 2026-12-10 12:31 CET — Native research deployment accounts

- Removed Rauthy, the published research account endpoint, and the retired image, archive, CLI and reverse-proxy
  entry points. The existing operator API still uses its loopback listener and research key.
- Open WebUI uses manually administered accounts and preserves existing account IDs. With vLLM enabled, the
  WebUI signs requests using the current native account and model grants. Dedicated gateways route Ollama and
  vLLM, and a separate internal bridge connects vLLM to its gateway.
- The pinned OpenLIT dashboard checks its one native instance administrator. The initial local credential is
  installed once and changes in the application's profile persist.
- Documented recovery using the previous release before cutover, migration of verified existing accounts, and
  configuration and legacy archive diagnostics. The MS-SWIFT deployment and account checks remain in P2.
  [Deployment upgrade](../upgrade.md#switch-to-native-application-accounts) ·
  [Research backlog](../proposals/llm-research-todo.md#p02--local-accounts-and-ownership)
- Moved older records to the [record archive](archive.tar.gz) at entry boundaries.

## 2026-12-06 22:31 CET — Backend switch in models.ini

- `backend = ollama`, the default, or `backend = vllm` selects the engine of a `models.ini` entry. Both accept the same
  keys, so the one word moves an entry. vLLM
- vLLM's model name is put in lower case, and loaf prints the name that vLLM serves. All shipped lists gained
  `revision_gguf` and, except Stories15M, `tool_call_parser`.

## 2026-12-06 22:25 CET — Author approvals

- The author approved the architecture change to the GPU device reservation alone (D10), now in the
  [architecture](../architecture.md), and vLLM's GGUF plugin in the vLLM image.

## 2026-12-06 22:17 CET — Tool calls with vLLM

- Open WebUI chats with tools failed on vLLM, which had no tool parser. The vLLM entry in `models.ini` now takes
  `tool_call_parser`; the shipped Qwen 2.5 entry uses `hermes`. vLLM

## 2026-12-06 22:14 CET — Upstream dependencies and vLLM models from models.ini

- Fixed upstream dependencies: prepared MCPO tools are bound to the image's layers (D1). OpenLIT, Rauthy and the
  research account port resolve no external names (D2). `loaf setup docker` downloads the host's Docker version (D3).
  Chat networks and the terminal access network share `[terminal_server] subnet` (D4). Unchanged Modelfiles are not
  imported again (D8). The research runner fails instead of dropping adapters (D9). Compose uses only the GPU device
  reservation (D10). Compose gets no input, so it never recreates volumes (D14). OpenLIT runs unpatched behind a gate
  (D15). An older Ollama refuses a newer store (D18). The provisioner calls Docker API 1.45 (D20). Build inputs are
  pinned by digest or hash, except Debian's APT packages (D23).
- The author deferred D5, D6, D7, D11, D16 and D17; only these stay in the
  [dependency list](../issues/dependencies.md).
- `models.ini` now selects vLLM's model with `backend = vllm`, as GGUF unless it names only safetensors. Its keys are
  `model_gguf`, `revision_gguf`, `model_safetensors` and `revision_safetensors`; all shipped lists name their
  safetensors originals. The vLLM image adds vLLM's GGUF plugin 0.0.5. vLLM

## 2026-12-06 17:22 CET — vLLM health after the manifest change

- The running `loaf/vllm:latest` image predated the `serve` entrypoint and exited after its download check, so
  Compose restarted it indefinitely. Rebuilt the image from the current `vllm-download.py`.
- `loaf download vllm` adopted the existing checkpoint by matching the pinned download and wrote
  `loaf-base.json`; `loaf run online` then started vLLM and its router healthy. The API listed the configured
  alias. An image rebuild and one download are required after upgrading to the manifest change.
  Base manifest · [Verification record](verification.md)

## 2026-12-06 17:15 CET — OpenLIT sign-in page

- The OpenLIT browser gate treated published Next.js chunks under route groups such as `(auth)` as protected
  pages and redirected them to `/login`. The blank sign-in page was the login HTML loaded where the browser
  expected JavaScript.
- The static-asset rule now accepts parentheses and their `%28`/`%29` escapes under `/_next/static/`; application
  pages and APIs keep the session gate. The live research gate checks the login page's route-group chunks.
  [Insight](../insight.md#openlit) · [Verification record](verification.md)

## 2026-12-06 17:08 CET — Base-checkpoint manifest for vLLM

- `loaf download vllm` now writes `loaf-base.json` beside a staged safetensors base. It records the pinned
  repository and commit, every file's size and SHA-256 digest, the weight shards, tokenizer files,
  chat-template digest, quantization settings and one identity digest over them.
- Later downloads and `vllm serve` verify the checkpoint against the manifest and fail closed. The live vLLM
  precondition requires it. Base manifest · [Verification record](verification.md)

## 2026-12-06 17:06 CET — Ten-account shared-vLLM qualification

- Exercised ten individual grants on one base with two GPU LoRA slots and four CPU cache slots. Qualified
  mixed scheduler batches, CPU cache eviction and reload, adapter-specific prefix reuse and the four-client
  workload. [Verification record](verification.md)

## 2026-12-06 17:00 CET — Per-account grants at the vLLM gateway

- Bound WebUI's current native model grants to the signed vLLM request. The router filters listings by those
  grants and requires one exact alias on completions. A fingerprint derived from the base and adapter pins
  identifies the deployment at both hops. The vLLM entrypoint verifies it before startup.
- Kept a shared internal routing catalogue of the configured aliases so one account's scoped listing cannot
  displace another account's model. WebUI applies native access grants to the account-facing listings.
  vLLM access

## 2026-12-06 16:51 CET — Managed catalogue on the direct Ollama connection

- Applied the selected Ollama catalogue to direct WebUI connections while vLLM is enabled. Listings, metadata and
  completion requests use the same normalized model names as the signed router. Operators prepare or change models
  through the launcher and Ollama CLI. Placement · [Verification record](verification.md)

## 2026-12-06 16:44 CET — vLLM device placement and duplicate-base selection

- Give vLLM one Docker GPU reservation by index or full UUID. Use the existing Ollama CUDA visibility setting and
  vLLM memory share to configure simultaneous serving on separate devices or one shared GPU. Placement
- Check the configured Ollama catalogue before `run` or `restart` selects the same base for vLLM. Recognize the
  same repository, a matching publisher `-GGUF` repository and a mirror's declared `base_model`. An operator can
  opt into serving both representations with `allow_duplicate_base`. [Verification record](verification.md)

## 2026-12-06 16:38 CET — Shared vLLM verification

- Qualified per-account adapter grants, concurrent streaming, restart, one-slot cache turnover and static pin
  rollback in disposable Open WebUI deployments. Verified byte-for-byte transfer of the staged adapter files
  and recorded a three-mode CUDA benchmark. [Verification record](verification.md)
- Moved older development and verification entries to the [record archive](archive.tar.gz) at entry boundaries.

## 2026-12-06 16:30 CET — Static vLLM LoRA adapters

- Added `[vllm] adapters` for named Hugging Face commit pins and settings for the per-batch LoRA limit, CPU adapter
  cache and maximum rank. `loaf download vllm` stages conventional PEFT safetensors against the pinned base and
  records the adapter configuration and weights' SHA-256 digests. The unprivileged server checks the files again
  and serves approved local adapter paths from the read-only volume. Static adapters
- The signed inference router recognizes the configured base and adapter names. Open WebUI uses its existing
  model grants for each name. The SQL and Banking77 example pins are documented for the two-account demo.
  vLLM access

## 2026-12-06 16:15 CET — vLLM backups and specification

- With the author's approval, the architecture specification names the `vllm` and `vllm-download` profiles,
  the `NAMESPACE-vllm` volume, the `loaf/vllm` image, the online WebUI's `inference` network without the login
  service, the `vllm` archive type and the types that restore into another namespace.
- Added the `vllm` archive type: the `vllm` volume with checkpoints and later adapters, saved while services are
  stopped and restorable into another namespace. With `images`, the backup also carries the vLLM image. Backups
  without types include it when `[vllm] enabled` and the new `[vllm] include_in_backup` are true.
  [Archive types](../transfer.md#select-archive-types)
- The author chose pinned Hugging Face PEFT adapters for P1.1's static adapters; the checklist records the plan
  and two candidate adapters. Implementation follows in the next cycle.

## 2026-12-06 15:35 CET — Optional vLLM backend and research grant schema

- Added the optional `[vllm]` backend of P1.1. `loaf build` builds `loaf/vllm` from the digest-pinned vLLM 0.34.0
  image, `loaf download vllm` fetches one Hugging Face checkpoint at a full commit into the new `vllm` volume
  (safetensors, configuration, tokenizer and license only), and both serving profiles start the `vllm` service
  offline, unprivileged and without runtime adapter changes. The author's reference, Qwen2.5-0.5B-Instruct on the
  RTX 4070 Ti SUPER, is the default. `--cpu` and ROCm fail before any change while vLLM is enabled.
  vLLM
- Open WebUI gets one OpenAI-compatible connection: direct without the login service, and with it through the new
  `inference-vllm` router. The router takes the WebUI's signed account assertions in a new `openai` mode that
  passes only the model listing and text completions for the exact configured name. The WebUI patch signs
  OpenAI requests for that origin. The startup sync keeps loaf's connection current and turns off connections
  that an inactive OpenAI API had hidden, such as the default `api.openai.com`. vLLM access
- `loaf status` checks the vLLM image; `loaf docker` lists and removes its image and volume. Backups do not carry
  them yet, because a new archive type needs the author's approval.
- Research runs got a reserved grant table keyed by Rauthy group ID with the actions `use`, `submit`, `modify`,
  `share` and `release`. Nothing reads it while group sharing is disabled. [Account API](../proposals/rejected/login-service.md)
- New tests: `tests/test_vllm.py` for settings, plans, the router's OpenAI mode, the assertion origin, the
  connection sync and the download checks; `tests/test_docker_vllm.py` for live serving on the GPU with and
  without the login service. [Verification](verification.md)

## 2026-12-06 15:25 CET — OpenLIT qualification and chat search privacy

- The CPU research gate passed against OpenLIT alone, which closes OBS.3 and OBS.5 of the checklist. The login
  tests now also check chat search and that refusals do not disclose a chat's title.
  [Verification](verification.md)

## 2026-12-06 14:40 CET — Training consent groups

- The login service bootstraps the Rauthy groups `consent-awaiting`, `consent-given` and `consent-denied`.
  Rauthy administrators assign them; only `consent-given` releases an account's chats as training data.
  No consumer exists yet, so the export of P2/P3 must read the account's current group.
  [Login roles](../proposals/rejected/login-service.md)
- The specification's example of a failed start now names OpenLIT's ClickHouse, with the author's approval.

## 2026-12-06 14:10 CET — Langfuse removed

- The author decided to remove Langfuse without archiving its data. OpenLIT is the only insight dashboard. The
  collector forwards only to OpenLIT, and the score relay and Langfuse score export are gone. Research spans
  now carry `loaf.research.item`, `prompt_ids`, `build_info`, `runner`, `reproduces` and `repeatable` instead of
  Langfuse attributes. Chat spans carry only GenAI and `loaf` attributes. [Insight](../insight.md)
- Removed `[insight.langfuse]`, the `insight-langfuse` archive type, the Langfuse login client and
  `LANGFUSE_SECRET`, the Langfuse image directory, its Compose services, volumes and network, and the related
  notices. No release shipped Langfuse, so there are no compatibility shims: a branch deployment deletes the
  section and the `LANGFUSE_SECRET` line. The default `loaf` deployment of this checkout was cleaned this way.
  [Verification](verification.md)

## 2026-12-06 13:32 CET — Repeatable login boundary tests

- Added an opt-in Docker test group for the identity boundary. It covers the research account API and WebUI
  sign-in, private chats and grant removal against a live login service. [Verification](verification.md)
- Qualified a cold restore of login data with the standalone executable, which closes the restored-deployment
  identity check.

## 2026-12-06 12:54 CET — Single Rauthy roles

- The login bootstrap now adds only `researcher`. Rauthy 0.38 already seeds `user` and `admin`, and
  bootstrapping them again created a second role with each name. The upgrade guide warns against deleting
  such duplicates in existing deployments: Rauthy then removes the grant from every account.
  [Upgrade](../upgrade.md)

## 2026-12-06 12:47 CET — Identity contract and legacy roles

- Documented how each Ferry service validates tokens and derives the opaque account ID. The guide also says
  what happens to sessions, queued runs and running runs when a grant is removed.
  [Account identity and revocation](../proposals/rejected/login-service.md)
- Closed the legacy role migration without code changes. No Ferry release provisioned `ferry_`-prefixed roles,
  and Rauthy reconciles the bootstrap roles on start.

## 2026-12-06 12:44 CET — Private WebUI chats without the login service

- Moved the denial of WebUI administrator chat access and chat export from the Rauthy overlay into the shared
  WebUI settings. Password accounts now keep the same chat ownership as Rauthy accounts. Documented the upstream
  sign-up closure after the first administrator. [Accounts and private chats](../open-webui.md#accounts-and-private-chats)

## 2026-12-06 12:39 CET — Remove OpenLIT's default password

- New OpenLIT secret files carry a generated `LOAF_OPENLIT_ADMIN_PASSWORD`. The patched seed replaces the
  upstream published default password before the dashboard listens. It keeps passwords that were changed in
  OpenLIT. `loaf setup insight-key` adds the entry to an older secret file without touching its database
  passwords. `loaf secrets` lists it in place of the default. [Langfuse and OpenLIT](../insight.md#openlit)
- Reviewed the remaining direct routes and service credentials for the research checklist.
  [Checklist](../proposals/llm-research-todo.md#p02--local-accounts-and-ownership)

## 2026-12-06 11:51 CET — Route authenticated Ollama requests

- Connected login-enabled WebUI to the bundled Ollama backend through an internal router in both serving
  profiles. The router uses the WebUI image and a deployment-specific signing key file. It filters model
  listings and inference to the shared aliases selected in `models.ini` and reserves backend management for
  the operator. [Ollama access with Rauthy](../proposals/rejected/login-service.md)
- Reconciled saved WebUI connection state when switching profiles. The CLI stops the corresponding router
  when it stops or switches serving profiles.

## 2026-12-06 11:41 CET — Inference identity handoff

- Added signed identity assertions to the pinned Open WebUI Ollama request code. The optional handoff uses
  a separate key and an exact internal origin. An assertion identifies an opaque Ferry account and expires
  after 30 seconds. It binds to the request method and target. The WebUI drops supplied identity headers
  and sends its assertion without cookies or redirects. Production routing and alias authorization remain
  open in the [research checklist](../proposals/llm-research-todo.md#p02--local-accounts-and-ownership).

## 2026-12-06 11:34 CET — Research account execution and downloads

- Limited account experiments to active runners with the staged adapters. Operator runs keep control of
  runner loading, reloading and shared operation qualifications. Startup drops qualifications that were
  supplied by earlier private runs and keeps those runs and their measurements.
- Restricted account downloads to the controller's manifest, recipe, environment and result files, with
  linked files excluded. Published result JSON atomically so concurrent readers see a complete document.
  The operator can still export raw responses. [Account API](../proposals/rejected/login-service.md)

## 2026-12-06 11:24 CET — Chat telemetry and migration access

- Limited Open WebUI's packaged chat filter to operational metadata and pseudonymous account IDs.
  Prompts and answers stay in Open WebUI. [Chat traces](../insight.md#chat-traces)
- Disabled the shared Langfuse OIDC client and public registration. Its migration deployment uses the
  local recovery account and the existing archive path. [Migration runbook](../insight.md)

## 2026-12-06 11:12 CET — Additive Open WebUI grants

- Bypassed first-account promotion for Rauthy sign-in. Open WebUI requires `user` and grants native admin
  privileges only with both `user` and `admin`. Sessions bind to the configured issuer, assigned native
  role and server-side OAuth session. The app checks current grants on protected requests and caps access at
  30 minutes per sign-in. Rauthy mode rejects local credentials and API keys. [Open WebUI sign-in](../proposals/rejected/login-service.md)
- Made the full research reference gate selectable on NVIDIA and added build, runner, model and deviation
  details to its output. [Research acceptance check](../research.md#acceptance-check)

## 2026-12-06 00:48 CET — Account-scoped research access

- Added an opt-in loopback API for staged experiments. The dedicated Rauthy device client issues access tokens,
  and the API checks the live `researcher` grant at request time and when a queued run starts. Run ownership is
  stored with the result and retry keys are scoped to the requester. Historical runs remain under operator
  access. Account run measurements stay local. [Research account API](../proposals/rejected/login-service.md)

## 2026-12-06 00:30 CET — Research P0 access and telemetry cutover

- Began P0 from `df639c0` without merging `main`. Deferred vLLM cache salting in the future backlog.
  The Rauthy bootstrap defines `user`, `researcher` and `admin`. Open WebUI links sign-in to the OIDC subject
  and disables the native administrator chat-access and export switches under Rauthy. The research controller
  now binds to container loopback and operators reach it through `loaf research`. [Checklist](../proposals/llm-research-todo.md#p0--preserve-live-research-and-enforce-ownership)
- OpenLIT checks dashboard and API access against an administrator session and revalidates the current Ferry
  role with Rauthy. The login page follows the configured provider list. Langfuse defaults off after the CPU
  reference archive restored successfully. An isolated legacy deployment remains available for migration.
  [Migration runbook](../insight.md) · [Verification](verification.md)

## 2026-12-06 00:00 CET — Research compatibility decision

- The author confirmed that existing experiment API contracts, clients and deployments may be changed or rebuilt.
  The proposal and checklist now record that decision. [Research implementation to-do](../proposals/llm-research-todo.md#before-implementation)

## 2026-12-05 23:36 CET — Research implementation plan

- Turned the research proposal into a phased checklist for the canonical `user`, `researcher` and `admin` roles,
  Langfuse retirement, OpenLIT qualification, vLLM serving, MS-SWIFT training and release verification.
  Implementation awaits the author’s go-ahead. [Research implementation to-do](../proposals/llm-research-todo.md)

## 2026-12-05 23:26 CET — One research and insight summary

- The specification, to-do and report under `docs/proposals/done/llm-insight/` are condensed into one
  [summary](../proposals/done/llm-insight.md): goal, architecture as built (including the insight split and the
  login service), the author's decisions, the evidence behind them, gate states and the open items. Open items
  now include the unapplied specification sections, the missing AGENTS.md map rows and the decision to make
  Langfuse administrator-only. Links in the README and research guide follow; the login service proposal's links
  are fixed after its move to `done/`, and the README lists the new [research platform proposal](../proposals/llm-research.md).

## 2026-12-05 18:40 CET — Chat trace filter installed with telemetry

- OpenLIT stayed empty: its ClickHouse held no traces, only scrape metrics, because the chat trace filter was an
  example to install by hand and no research run had been recorded. While `[insight.telemetry]` is enabled, the
  Open WebUI startup sync and the sync after `loaf run` now install it as the function `loaf_chat_traces`,
  active and global, owned by the first administrator; `LOAF_CHAT_TRACES` carries the switch. Later runs only
  replace changed code, so an administrator's switch stays; with telemetry off the filter is removed. The filter
  moved into the Open WebUI image (`docker/open-webui/otel_chat_traces.py`); the guides' example is a link to it.

## 2026-12-05 18:32 CET — One administrator address per namespace, OpenLIT's ClickHouse host

- A blank `[login] tls_host`, now the shipped value, is the deployment namespace below `localhost`:
  `loaf.localhost`, or `loaf-NAME.localhost`, also for a namespace chosen with `--namespace`. Rauthy, Langfuse and
  OpenLIT share the administrator `admin@[login] tls_host` with or without the login service, through the one
  Compose variable `LOAF_ADMIN_EMAIL`; `insight@loaf.local`, OpenLIT's `user@openlit.io` and the `admin@localhost`
  fallbacks are gone. Without the login service, OpenLIT's seed renames its first account to that address.
- OpenLIT kept the ClickHouse host of its first start, so after the insight rename it looked for
  `research-openlit-clickhouse`. loaf's OpenLIT image now applies `INIT_DB_*` to the default connection on every
  start, and the connector follows.
- Tried and reverted at the author's request: Caddy in the login image, which redirected `localhost:3100` to
  `login.localhost:3100`. Rauthy accepts one browser address only, so the login service stays at `[login] url`.
- The ready list indents the account value along with its label.

## 2026-12-05 17:57 CET — Insight rename, build step count, Langfuse on dotless domains, orphan removal

- Langfuse, OpenLIT and the telemetry collector are now "insight", apart from research: `[insight.langfuse]`,
  `[insight.openlit]` and `[insight.telemetry]` decide alone whether each runs, and `[research] enabled` governs
  only the research hook, dispatcher and controller. `loaf run|restart|stop insight` replaces `research`; the
  Compose profile, services, images, build folders, overlay `compose.insight-telemetry.yml`, secret files
  `config/insight-langfuse.env` and `insight-openlit.env`, and archive types `insight-langfuse` and
  `insight-openlit` follow. Volume names stay. New setup part `insight-key` creates the dashboards' secrets;
  `research-key` creates only the research key. New module `insight.py`; `research.py` keeps the research parts.
  No compatibility names, as the specification prohibits them before v1.0.0; `docs/upgrade.md` lists the renames.
- The collector runs without research: it then mounts no research key, scrapes no dispatcher and relays no scores.
  `compose.research.yml` adds the research key and network to it when research is on.
- `loaf run` and `loaf run insight` pass `--remove-orphans` to `docker compose up`. After the rename, the old
  `research-*` containers kept running on the same volumes, and the new ClickHouse servers could not lock their
  data. Every service is defined in `compose.yml`, so only containers of services that no longer exist are removed;
  services of inactive profiles and one-off containers stay.
- An image build shows `N/M steps done` behind `[working]` instead of its latest step: BuildKit's `#N [stage x/y]`
  lines give each stage's size and `#N DONE|CACHED` its finished steps. The log is read incrementally each second.
  A step that BuildKit shares between images appears under one of them only; the other image's steps count as done
  when its export finishes.
- Download progress drops Ollama's `pulling LAYER:` prefix and the space between numbers and byte units.
- The ready list puts the login account on its own indented line below the login URL.
- Langfuse is built from `docker/insight-langfuse`: `patch.js` lets zod's email pattern accept a domain without a dot
  in the server and browser bundles and in zod's package, and fails the build if the pinned upstream pattern is
  missing. `login.langfuse_admin_email` and its `admin@localhost.localdomain` mapping are gone.
- Specification: `architecture.md` "Command output" now describes the step line format, its states, the progress
  text and the failure shape, at the author's request.

## 2026-12-05 17:19 CET — Faster lifecycle and status, dashboard proxy sites, step progress, example adapters

- Lifecycle commands: every healthcheck with a `start_period` also sets `start_interval: 1s` (Engine 25+, within
  the required 26+), so Compose sees readiness up to a few seconds sooner; Langfuse's databases got a 30 s start
  period. OpenLIT's ClickHouse drops `system.metric_log` (`insight-openlit/system-logs.xml`): its 60 s collector
  blocked the first start's temporary server and every stop until Docker killed it. Langfuse's web server waits a
  hardcoded 110 s on SIGTERM and its worker idles about 30 s after shutting down, so their `stop_grace_period`
  is 3 s and 5 s. The Open WebUI image compiles its Python bytecode at build time (about 110 MB).
- `loaf status` runs its read-only Docker queries in a thread pool and prints the results in the old order. One
  `compose ps` serves both the port check and the research section, and the research container probes run
  concurrently.
- The research gate's fixture pins `[research.controller] enabled = manual`, as it now inherits `true` from the
  checkout's settings.
- `[insight.langfuse] url` and `[insight.openlit] url` take an https address behind a TLS reverse proxy.
  Langfuse's and OpenLIT's `NEXTAUTH_URL`, the login service's client redirects, the ready message and `loaf
  status` use it. OpenLIT gets its `NEXTAUTH_URL` without the login service too. `loaf integration nginx` and
  `apache2` add a site per enabled dashboard with an https url, and a comment for one without.
- Image builds and model downloads show their latest output line behind `[working]` on a terminal: Ollama's
  redrawn pull line without its bar, or BuildKit's latest build step. Control sequences and non-printable
  characters are removed, and the text is cut to the terminal's width.
- Staging rejected every llama.cpp adapter that adapts the token embedding: llama.cpp stores that pair flipped,
  A as [rank, vocabulary] and B as [rank, embedding]. `gguf.check_adapter` now checks it in that order, and the
  recorded rank follows.
- New example recipe `qwen2.5-7b-instruct-styles`: Qwen2.5-7B-Instruct Q4_K_M with the `human-like` and `qwerus`
  adapters from ggml-org, pinned by commit, size and SHA-256. The adapter repositories state no license; the recipe
  names the licenses of the fine-tunes they come from.

## 2026-12-05 16:18 CET — Progress line during long tests and fixtures

- The ETA stood still while a test ran past its estimate, because the elapsed part of the current test is
  capped at its estimate, and while a class or module fixture ran, because no test was current. The total
  line now appends `| test running 1m35s` once a test runs 5 s past its estimate, and `| fixture running 1m35s`
  once more than 5 s pass between two tests or before a group's first test.
- The research gate and the terminal server's APT workflow wrote project settings without `[login]`, so they
  inherited the checkout's `[login] enabled = true` through the packaged defaults link and failed for a missing
  `login.env`. Both fixtures now set `[login] enabled = false`.

## 2026-12-05 16:11 CET — Test groups by subject and runtime

- `loaf test` runs the standard groups first, each holding one subject and ordered by its runtime on the
  reference host, shortest first: Acceleration, Login service, Setup and deployment, WebUI/Open Terminal/MCPO
  unit tests, Configuration and CLI, Archives and resources, Packaging and documentation, Research, then the
  fallback `Other checkout tests`. The opt-in groups follow strictly after them, shortest first: Model catalog,
  Docker and Debian package workflows, Open Terminal and MCPO workflows, the new `Research workflow`
  (`test_docker_research`, capability score 180), then the CPU and GPU model workflows.
- `test_login` and `test_research` got their own groups instead of the fallback, and `test_testdeps` joined
  Setup and deployment.
- The two Docker-only ROCm checks moved from `AccelerationTests` into `AccelerationDockerTests`, which runs in
  the Docker group, so the standard groups show no opt-in skips.
- `test_only_core_images_have_local_build_contexts` expected each Ollama service to build the stage of its own
  name. The downloader service `ollama-download` builds the stage `ollama-online`, as documented, so the test
  now names the stage of each service.
- The default report indents the `Total` line two spaces like the `-v` suite lines and drops the
  `OK [in progress]` line; the runner's closing `Ran … / OK` summary gives the result.

## 2026-12-05 16:25 CET — Compact default test progress

- The default `loaf test` report no longer forces a new total line at every group boundary. It updates one line
  in place and, on a terminal, adds a second line that stays `OK [in progress]` until the run finishes, then
  becomes `OK` or `FAILED`. Captured output uses one carriage-return-updated line with the status appended.
  `-v` keeps the per-suite lines unchanged.

## 2026-12-05 16:15 CET — Aligned test progress counters

- The suite and total progress lines pad the completed/total fields and the outcome counts to the width of the
  discovered total, so a suite with 11 cases and a total with 531 cases keep the same column positions. The ETA
  now follows a `|` separator: `... | 0 failed | ETA 2s`.

## 2026-12-05 16:05 CET — Unified failure output and advisory guides

- Test failures now use the status-line shape: `test ... FAIL`, then the traceback and captured streams
  indented with `    |`, then a shortened `Full output: PATH` in non-verbose runs. Verbose runs keep the live
  traceback and print no log path.
- The architecture's Command output section and the testing specification now carry short advisory guides for
  that indentation, the `  |` output tails and `Full output` path, and the Ctrl-C behavior: clear the progress,
  print `Interrupted.`, save the timings of finished tests and exit 130 without a traceback.

## 2026-12-05 15:55 CET — Step ETAs, test grouping and interrupt handling

- Long status-line steps now record their successful duration in `<command>.timings.json` next to the command
  log. After a step has taken at least 15 s once, its line shows a rough bar and ETA; the first run keeps the
  elapsed-time display. Transfer commands keep their byte-based progress and ETA.
- `loaf test -v` prefixes the suite progress line with `Suite` and indents it two spaces, so it sits like the
  wrapped `Total` line. The default report still shows only the total counter.
- The standardly skipped tests left `Other checkout tests`: `test_acceleration` has its own `Acceleration`
  group, and `test_docker_research` joined `Docker and Debian package workflows`.
- `loaf test` catches `KeyboardInterrupt`, saves the timings of the tests that finished, prints `Interrupted.`
  and exits 130 instead of a traceback. The help-order test now checks the last option rather than the last
  wrapped line, so it passes at any terminal width.

## 2026-12-05 15:20 CET — Readability comments across the codebase

- Added full-line comments and blank lines across the application modules, container scripts, tests, release
  scripts, examples, compose and workflow configuration and Debian maintainer scripts. Comments explain intent,
  invariants and non-obvious trickery; blank lines separate guard, setup, phase and return boundaries.
- No code was changed. Code token streams for Python and comment-stripped lines for the other languages match
  the snapshot taken before the pass. Data-only model examples and test fixture INIs were left unchanged.

## 2026-12-05 14:45 CET — SLOC counter

- `scripts/slocs.sh` counts tracked source files by language. It reports code, comment and blank lines, SLOC
  without comments (code only) and SLOC with comments (code plus comment lines). Unknown text files such as
  Markdown, JSON and images are skipped, and symlinks are counted once.

## 2026-12-05 14:40 CET — Quiet downloads and updated completion

- `loaf download` now runs MCPO preparation and research staging behind status lines. Without `-v` it prints
  one line per step and writes the npm, adapter-download and staging details to `dist/logs/download.log`.
  `-v` streams that output, and `-vv` also prints the external commands. The model download steps keep their
  existing status lines.
- The Bash completion is generated from the command tables, so it picked up `secrets` and
  `--allow-secrets-printing`; the installed user completion was regenerated with `loaf completion install`.

## 2026-12-05 14:30 CET — Test output levels, runtime estimates and loaf secrets

- `loaf test` now shows one overall counter by default. `-v` adds each suite with its own counter and ETA;
  `-vv` adds each test name and result. [Testing](../specification/testing.md#runtime-estimates)
- Unmeasured tests get a rough first estimate from a per-group capability score, scaled to this host by a
  factor fitted through the origin: `H = sum(c_i * t_i) / sum(c_i^2)` and `estimate_i = c_i * H`. Before the
  first measurement `H` is `1`; the run starts with a note counting the estimated tests when any lack a real
  measurement.
- `loaf secrets` lists the login secrets and where they live: the Rauthy administrator password, the Open
  WebUI, Langfuse and OpenLIT OIDC client secrets, and the terminal server key. With `-v` it asks before
  printing values; `--allow-secrets-printing` skips the question for non-interactive use. Certificates, CA
  keys and service database passwords are never printed. With login off it lists the first sign-up and the
  Langfuse and OpenLIT defaults instead. [Command reference](../cli-help.md#secrets)

## 2026-12-05 14:15 CET — Command output levels and the loaf.localhost administrator

- The architecture now describes the status-line output: one line per step, output logged, `Note:`/`Warning:`
  lines always shown, and a failure's tail plus log path. [Command output](../architecture.md#launcher)
- `-v` is a count. `-v` streams the live output of the steps, so `loaf run`, `loaf stop` and `loaf restart`
  (including its recreate pass) show Docker Compose's output as it arrives. `-vv` additionally prints the
  external commands loaf calls, with their environment, in live runs and dry runs. Dry runs list descriptions
  with `-v`.
- `[login] tls_host` defaults to `loaf.localhost`, the default namespace plus `.localhost`, so the administrator
  is `admin@loaf.localhost`. A named namespace uses `<namespace>.localhost`, and a real domain belongs behind a
  TLS reverse proxy. Langfuse accepts the default; an explicit `localhost` still becomes
  `admin@localhost.localdomain`.

## 2026-12-05 14:05 CET — Faster startup and the login administrator from TLS_HOST

- OpenLIT's ClickHouse no longer runs its init scripts on every start. The official entrypoint starts a
  temporary server for them, which delayed OpenLIT by about a minute; leaving
  `CLICKHOUSE_ALWAYS_RUN_INITDB_SCRIPTS` unset runs them only on an empty volume. A 120 s `start_period` covers
  that first run, and the healthcheck intervals dropped from 5 s to 2 s so readiness is detected sooner.
- `[login] admin_email` became `[login] tls_host`: the certificate host and the domain of the administrator's
  email, `admin@TLS_HOST`. The default is `localhost`; a real domain is required behind an `https` URL, where
  loaf checks that `tls_host` matches the URL host so the applications can verify the certificate. Rauthy and
  OpenLIT take `admin@TLS_HOST`. Langfuse's validator rejects a domain without a dot, so with `localhost` its
  init owner is `admin@localhost.localdomain`; a real domain makes all three share the login administrator.
- With `[login] enabled = false`, the services return to their own defaults and sign-up as before.

## 2026-12-05 13:55 CET — Research startup modes, login defaults and Rauthy MFA

- `[research] enabled` accepts `false`, `true` or `manual`. `true` starts the services whose own section is
  `true` with the serving profile; `manual` keeps the research hook and dispatcher on but starts every enabled
  service only with `loaf run research`; `false` turns research off. The per-service modes stay, and the
  status line names the master mode. [Research](../research.md#enable-research)
- With `[login] enabled = false`, every application returns to its own defaults: Open WebUI restores the login
  form and sign-up that loaf turned off, Langfuse keeps its generated `research@loaf.local` password and
  sign-up, and OpenLIT keeps its `user@openlit.io` password and sign-up. With login enabled, Langfuse sign-up
  is disabled as well, so the login service is the only account source.
- Rauthy's administrator needs no second factor (`ADMIN_FORCE_MFA=false`); passkeys and email OTP stay
  optional. Rauthy 0.38.0 has no TOTP provider, so `OTP_ENABLE=true` enables its email OTP, which needs an
  SMTP server that loaf does not configure. The `[login] admin_passkey` setting is gone.

## 2026-12-05 13:45 CET — Login service over plain HTTP and behind a reverse proxy

- `[login] host` became `[login] url`. Blank keeps the login service on plain HTTP at
  `http://login.localhost:PORT`, which browsers resolve to this machine without a hosts entry and without a
  trusted certificate; `https://NAME` puts it behind a TLS reverse proxy. Before, the service always listened
  with TLS, so a browser request to `http://localhost:3100` read the TLS handshake as garbage characters.
- Rauthy now runs on the URL's scheme and port: plain HTTP by default, or plain HTTP for the proxy plus HTTPS
  for the applications behind an `https` URL. The published port stays `[login] bind_address:[login] port`.
  `COOKIE_MODE` is `danger-insecure` for plain HTTP, whose `__Host-` cookies a browser rejects outside its
  localhost exception, and Rauthy's default `host` behind the proxy.
- `loaf integration nginx` and `loaf integration apache2` print a second TLS site for the login service when
  `[login] url` is `https`, at the URL's port, forwarding to the published plain HTTP port. An `http` URL must
  name `[login] port`, which loaf checks.
- OpenLIT's build patch accepts exactly the login issuer, so the default `http://login.localhost:PORT/auth/v1`
  passes its Okta check. Settings, readiness, status and the docs use the URL instead of the old host.

## 2026-12-05 13:09 CET — Setup status lines

- `loaf setup` shows one line per part, `DESCRIPTION: [working]`, which ends as `[ok]`, `[skipped]` with the
  reason, or `[failed]`. The paths and hints that a part reports follow its line. The output of APT, pip,
  Docker and openssl goes to `logs/setup.log` in the deployment's data directory, which the last line names; a
  failed part also shows the last 20 lines of its output. `--verbose` shows everything as before.
  [CLI reference](../cli-help.md#setup)
- Because APT's output is now hidden, `apt-get install` runs with standard input closed and keeps locally changed
  configuration files instead of asking; sudo asks for its password on a line of its own.
- The author kept the parts as they are: `loaf setup` already runs every part of an enabled service.

## 2026-12-05 12:55 CET — One login service for Open WebUI, Langfuse and OpenLIT

- The author chose a pinned Rauthy 0.38.0 as the source of accounts for all three applications, instead of the
  ToDo's plan with Open WebUI. `[login] enabled = true` starts it with the serving profile; the default is off.
  `loaf setup login-key` creates its secrets, a certificate authority limited to `[login] host` and the service
  certificate. Roles `admin` and `user` decide the Open WebUI role; accounts without one stay pending.
  [Open WebUI](../proposals/rejected/login-service.md)
- OpenLIT has no login plugins. It accepts only an Okta provider whose issuer resolves to a public address, so
  the service gets a Compose network alias on an internal network in 198.18.0.0/24, and two build-time patches
  turn off OpenLIT's password provider and give the seeded administrator `[login] admin_email`. The build fails
  when a new OpenLIT release no longer matches the patches.
- Open WebUI's stored login form and sign-up are turned off on every start with the login service, also with
  `disable_startup_config_sync`, and the form comes back once the service is turned off.
- New archive type `login`, login rows in status, the login image in `build`, `docker rm` and backups.
- Settings review: `[research.controller] api_port` and `api_bind_address` are now `port` and `bind_address`;
  the old keys fail with a hint. Renames of released settings and the architecture changes went to the author
  as a [proposal](../proposals/rejected/login-service.md).
- A multi-LoRA research request was stopped by a safeguard; no proposal was written.

## 2026-12-05 13:10 CET — Development workflow: partial research restore

- Workflow step 1: the author chose not to merge `main` (02bffaa, a to-do edit that conflicts with this branch).
- Issue fix 1 ([resolution](../issues/resolutions.md#problem-fix-decisions)): when a research volume fails to
  restore, restore removes the research volumes it created in that run and names the pre-existing ones it kept,
  so a retry starts clean. Volumes that existed before are never touched. [Transfer](../transfer.md)
- Core functionality: plans for Open WebUI-based logins to Langfuse and OpenLIT and for multi-LoRA inference
  went to the author; implementation waits for the decisions.

## 2026-12-05 12:45 CET — Help and completion order

- Command help shows the subcommands or arguments (profiles, types, parts) first, then the command's options,
  then the global options. Before, the argument notes followed the global options.
- Bash completion offers the same order: an empty word lists the subcommands or arguments, the command's options
  and then the global options, unsorted, with each group's options in the order of the help.
- `loaf research submit --help` and the other research subcommands that take an operand show their help
  without the operand instead of an error.

## 2026-12-05 12:15 CET — Fewer Compose calls, the downloader's name and the dashboard hint

- Plans no longer issue a separate `docker compose config --quiet`. Their first Compose command loads every
  selected profile, so Compose still rejects an invalid configuration before anything stops or builds.
  `loaf run PROFILE` takes three Compose calls instead of four, `loaf stop` one instead of two.
- The author approved renaming the downloader's Compose service from `ollama-online` to `ollama-download`, so it
  is no longer mistaken for the online server `ollama-connected`. The image stays `loaf/ollama-online`.
  [Upgrade note](../upgrade.md)
- `loaf run research` names the turned-off Langfuse and OpenLIT and the settings that start them.

## 2026-12-05 11:40 CET — Consolidated research proposal documents

- Merged the six `llm-research` proposal documents into a specification, a to-do and a report under
  `docs/proposals/done/llm-research/`. The [research summary](../proposals/done/llm-insight.md) now carries them.
  The text is taken verbatim; superseded plan items, completed handoff tasks and cleaned-up environment notes
  were left out. Links in the README, research guide and records point to the new files.

## 2026-12-05 11:05 CET — Restore settings layers and the SearXNG settings file

- Restore preflight resolves the settings layers from the archived project's layer selector before comparing
  keys, so a project that opted out of `/etc/loaf` is no longer refused because of the host's system key.
- SearXNG starts with the `settings.yml` baked into its image, copied with mode `0644`. The compose file no
  longer bind-mounts the settings, which the container could not read from an owner-only standalone bundle.
  A compose contract test pins the copy mode next to the existing tmpfs-only mount check.
  [Verification](verification.md#2026-12-05-1102-0100--finish-the-cli-rehearsal-and-the-full-badge-run)

## 2026-12-05 10:35 CET — Research, offline handoff and CLI corrections

- Status checks an existing research volume and includes service health in readiness. Staging verifies cached
  adapter bytes and replaces damaged copies on the next download.
- The controller keeps an accepted request's runner generation and replays idempotent submissions after the
  runner or manifest disappears. Incomplete measurements now fail conformance and reproduction checks.
- The standard release handoff stages its test wheels and installs the Debian package after standalone setup.
  Backup-based setup uses local wheels. The Engine 28 test fixtures give health probes a start period and wait
  for workspace-network removal before counting networks.
- The packaged model list includes both the chat and research models. CLI help now describes inherited
  settings, optional images, research lifecycle commands and both observability backup types.
  [Verification](verification.md#2026-12-05-1023-0100--resolve-issues-and-rehearse-setup-from-the-cli)

## 2026-12-05 10:06 CET — Research reference tolerances and release records

- Synced the release history with GitHub's published `v0.10.0` and `v0.11.0` releases. The `v0.11.0`
  asset list omits the signing key named in the release notes.
- Set the reference experiment's conformance tolerance to `0.02` nats and the pinned CPU gate's
  reference check to `0.001` nats. The same-backend reproduction limit remains `0.0001` nats.
- Verified the research branch selected by the author against the `v0.11.0` tag and recorded deployment,
  packaging, telemetry and restore results. [Verification](archive.tar.gz)
- Repointed two earlier research reports to the Git revision that preserves the author's original decisions.

## 2026-12-04 15:01 CET — Managed research telemetry and transfer on llm-research

- The master research switch controls the dispatcher. The controller, collector, Langfuse and OpenLIT each
  support automatic, manual and off modes. A manual research start keeps the serving containers in place.
- Loaf builds the pinned Langfuse and OpenLIT stacks, generates their credentials and publishes their browser
  interfaces on configurable loopback ports by default. A fresh Debian install initializes the research key.
- The collector routes research and chat traces, relays batched Langfuse scores, and sends runner metrics to
  OpenLIT. The packaged OpenLIT dashboard charts experiment margins, latency and runner throughput.
- The Langfuse and OpenLIT archive types save their databases and credential files together. Restore checks
  credential conflicts before applying volumes and publishes new credential files after the volume restore.
- The managed acceptance test covers the CPU fixture alongside ordinary requests, live telemetry, an OpenLIT
  outage and the Langfuse restore. [Research guide](../research.md) · [Verification](verification.md)

## 2026-12-04 13:26 CET — Telemetry collector for Langfuse and OpenLIT, gate 2 (branch llm-research)

Gate 2 of the [research to-do](../proposals/done/llm-insight.md#acceptance-gates). See the
[Gate 2 verification](archive.tar.gz) for measurements.

- New `[telemetry]` section: `enabled`, `network`, `langfuse_endpoint`, `langfuse_key_file`, `openlit_endpoint`,
  `retry_seconds`, with cross-checks before Docker runs.
- Service `telemetry-collector` in `compose.yml` (profile `research`) and the overlay `compose.telemetry.yml`.
  The collector starts and stops with the research controller, which then sends its traces to it over the
  internal `telemetry` network. A leftover collector is removed once `[telemetry]` is off.
- `loaf/research` carries the OpenTelemetry Collector 0.166.0 core binary, pinned by digest. `collector.py` builds
  its configuration with a bounded queue and bounded retries per destination. It reads the Langfuse key as root
  and runs the collector as `nobody` without capabilities.
- `loaf status` reports the spans sent and dropped per destination, and warns on drops.
- The gate test also covers the collector, with stand-in destinations, one of them down.
- `loaf setup editable` reinstalls when the license files change, not only `pyproject.toml`.
- Docs: [Research telemetry](../insight.md#openlit),
  [Configuration](../configuration.md), [CLI reference](../cli-help.md#research), and the third-party notice.

## 2026-12-04 12:40 CET — Research contracts, gate 1, and two terminal fixes (branch llm-research)

Iteration on the consolidated research to-do. The [research summary](../proposals/done/llm-insight.md) carries
the scope, experiments and open decisions. `main`
(65062ea) is merged into the working tree; the merge commit awaits the author's signature.

- **Terminal issues.**
  - "Failed to save recent folders" came from an account at `max_workspaces_per_account`: its draft container
    could not start, and Open WebUI hid the terminal server's reason. The account's least recently used
    container without a request, terminal stream or process now gives up its slot at once instead of after
    `idle_seconds`.
  - The preset terminal connection is named "Open Terminal". WebUI's startup sync renames a stored connection
    that still has the earlier preset name "Terminal".
- **Dispatcher.**
  - Completions name adapters by SHA-256 or by runner ID, always with every loaded adapter.
  - Nonzero global scales are refused (409), `cache_prompt` is forced off, and an answer with reused cached
    tokens is refused (502).
  - Each runner reports its ggml backends as its device.
- **Controller.**
  - API v2: `GET /v2/capabilities`, and `POST /v2/runs` pinned to a staged manifest digest with
    `Idempotency-Key` (202, 409, 422).
  - Conformance qualification per runner build and device, and `requires`.
  - Provenance of device, adapter vectors, identity, sampler, cache policy and missing-score reasons.
  - A runner reloads when its adapters differ from the staged hook.
- **Staging.**
  - It checks finite coefficients (F32, F16, BF16, Q8_0) and refuses activated LoRA.
  - It writes an identity record per adapter and mirrors `[research] recipes`, which gives rollback.
  - Recipes may name a local adapter `file` from `research/adapters/`.
- **CLI**: `loaf research capabilities`; `runners` and `show` print the device and the conformance.
- **Compose**: the research controller, its secret, volumes and network are defined in `compose.yml` under profile
  `research`. A restart after turning research off failed with "no such service: research-controller".
- **Fixture and gate 1**:
  - `adapter-margin` carries its pinned margins as the conformance fixture.
  - `tests/test_docker_research.py` (`RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1`) runs it beside ordinary streams
    and reproduces it after a restore into a second namespace.
- **Docs**: [Research](../research.md), [CLI reference](../cli-help.md#research),
  [Terminal server](../terminal-server.md#workspace-policy) and [Troubleshooting](../troubleshooting.md#terminal-connection).
  The links to the moved proposal files are fixed.
- `docs/specification/` is unchanged; the report lists the proposed additions.

## 2026-12-03 14:10 CET — Live model research through a dispatcher in the Ollama image (branch llm-research)

Implements the author's decisions D1–D10. The [research summary](../proposals/done/llm-insight.md) carries the
decisions, implementation details and evidence.

- The Ollama images install `research-runner` in front of the bundled llama-server and
  `research-dispatcher.py`. With `[research] enabled = true`, model runners preload staged adapters at scale 0
  and the serving container runs the dispatcher on the internal `research-control` network.
- New `loaf/research` controller image, `compose.research*.yml` overlays, `[research]` settings, the
  `research-key` setup part, the `research` download part, `loaf run|stop|restart research`,
  `loaf research submit|list|show|cancel|export|reproduce|runners`, a research block in `loaf status`, and the
  backup types `research` and `research-runs`.
- The CPU reference recipe `stories15m-moe-shakespeare`, the `adapter-margin` experiment and
  `model-examples/models.research.ini`.
- OTLP/HTTP export of runs with GenAI and Langfuse experiment attributes, Langfuse scores, and the example WebUI
  function `otel_chat_traces.py`.
- Deviation from D7: the controller runs as root with only `DAC_OVERRIDE`, like the terminal server, to read
  the owner-only key that Compose bind-mounts.
- `docs/specification/` is unchanged: the edits were not permitted in this session; the report drafts them.

## 2026-12-02 23:54 CET — Explain the Debian package test's configuration mismatch

- `test_debian` stops before it starts the Debian containers when `config/config.ini`, `models.ini` or
  `mcpo.json` differ from Git's `HEAD`. Its message says to commit them: the package embeds the
  committed defaults, while its installed tests and documentation come from the working tree. Before, the
  test ran the installed suite for several minutes and reported seven unexplained settings mismatches.
- `tests/debian_package_checks.sh` expects the current warning, "code integrity check failed". Since the
  `[package] code_signature` setting arrived, the warning names the integrity or authentication check;
  the script still expected "code signature check failed".

## 2026-12-02 23:43 CET — Run the CPU and GPU model workflows in one test run

The author approved the specification change in [testing](../specification/testing.md): the CPU and GPU
model workflows no longer exclude each other.

- `tests/test_docker_gpu.py` holds the six cases in `ModelWorkflow`. `CpuModelWorkflowTests` runs them with
  `RUN_CPU_TESTS`, `GpuModelWorkflowTests` with `RUN_GPU_TESTS`; only the GPU class has the GPU precondition.
  With both flags, each class downloads the model and uses its own Compose projects.
- `RUN_CPU_TESTS` no longer turns `RUN_GPU_TESTS` off. `loaf test --cpu` still runs only the CPU workflow.
- The test groups are "Model serving and transfer on CPU", then "on GPU". The badges stay as they were: the CPU
  workflow counts toward Docker, the GPU workflow toward GPU inference. One run with both flags refreshes both.
- Docs: the combined command and the class selectors in the testing guide, `--cpu` in the
  [CLI reference](../cli-help.md) and the test flags in [Configuration](../configuration.md).
- `python-package/src/loaf/data/config/config.ini` is a symbolic link to `config/config.ini` again. An earlier
  `sed -i` in this cycle had replaced it with a copy of the same content.

## 2026-12-02 23:23 CET — Restore keeps WebUI settings; split cli.main; declarative settings

The author asked to implement the evaluated complexity items.

- **Restore cleanup (fixes the reset of stored web search settings).**
  - Restore of `webui` from a backup that leaves out MCPO no longer runs the full startup sync with an empty
    environment, which reset `web.search.*` and removed loaf's banner.
  - `mcpo_connections.py` has one cleanup entry point, `drop_restored`, which restore runs as
    `python3 -c SCRIPT terminal mcpo` in the restored WebUI image. It removes only loaf's terminal connection,
    its MCPO connections, and their default and per-model selections.
  - `transfer.drop_webui_connections` replaces `DROP_TERMINAL_CONNECTION` and the two runner functions.
  - The startup sync and the cleanup share `open_settings` and `select_model_tools`.
- **`cli.main`.**
  - Version, docs and completion, package and clean, status, backup, the restore preview and restore are
    handlers. `main` went from 909 to 673 lines.
  - A frozen `Scope` dataclass carries project, config and override directories, layers, settings,
    namespace, namespace name and system mode. `main` builds it once; `setup_command`, `status_command` and
    the transfer handlers take it.
  - Behaviour is unchanged: every string constant of `cli.py` is the same except new docstrings.
- **`transfer.restore`.** The MCPO image and platform check is `check_mcpo_image`; the rest of `restore`
  stays linear because its phase order carries the rule that nothing changes before every check passed.
  Shared save and restore helpers for volumes were dropped: they would save no lines.
- **Settings.**
  - Each `Settings` field declares its section, parser, default and, if it passes unchanged to Compose, its
    variable, for example `port: int = setting("webui", port_value, 3000, env="LOAF_WEBUI_PORT")`.
  - `SECTIONS`, the mapping from INI keys to fields and the direct Compose variables are derived from those
    declarations. `PREFIXED_SECTIONS` keeps the rule that `[terminal_server]`, `[mcpo]`, `[web_search]` and
    `[package]` fields carry their section name. Derived Compose variables stay hand-written.
  - `config.py` is 81 lines shorter. Only the order of the variable assignments that `-v` prints can differ.
- **Tests.**
  - The restore cleanup for each kind of left-out service.
  - The MCPO image check.
  - The `--attach` log modes of backup and restore, including dry runs.
  - The restore preview of a backup without the terminal server.
- **Docs.** The `--no-mcpo` restore text in the [CLI reference](../cli-help.md) says what restore removes.

## 2026-12-02 22:55 CET — Resolve audit issues 1–13 with the author's decisions

Decisions: [problem fix decisions](../issues/resolutions.md#problem-fix-decisions). The author approved
the specification changes: [architecture](../architecture.md) (root mode, per-account
workspace limits, proxy sandbox, account sweep, run notes, `--sha256` and piped archives, volume links,
lock group, `--allow-root`, the settings table link) and [testing](../specification/testing.md) (the
local APT case now uses `sudo apt`).

- 1 — The Debian `postinst` creates `/var/lib/loaf/dist` and `dist/install-cache` with mode `2770` and
  gives existing cache folders the group and mode.
- 2 — [Settings and shipped defaults](../configuration.md#settings-and-shipped-defaults) is the one table
  with every setting, its shipped value and the reason. Other guides no longer state defaults or "off by
  default". A documentation test compares the table with `config/config.ini`.
- 2, 12 — `loaf run` and `restart` print a `Note:` for `[terminal_server] network = host|local`, enabled
  web search, `[terminal_server] root = true` and `[webui] auth = false`, also when Open WebUI serves on
  localhost only. `auth = false` with a non-loopback `bind_address` is refused.
- 3 — The shared-namespace warning and `config.shared_system_deployment` are removed; the namespace is
  the user's choice.
- 4 — `[package] code_signature = integrity | authentication`. `loaf setup signature-key` (named only;
  standalone and Debian) downloads the key from `code_signature_key_url`, requires it to be the key that
  signs the installation, pins its SHA-256 and switches to `authentication`. A different pin needs
  `--force`. The release build and workflow publish `loaf-signing-key.pem` as a release asset;
  [Releases](../releases.md) documents the Ed25519 key format and the lasting key and GitHub secret.
- 5 — The terminal proxy sends `Content-Security-Policy: sandbox` for active types and
  `X-Content-Type-Options: nosniff` on every proxied response.
- 6 — `[terminal_server] root = false` (new default): the runner renames the image's UID 1000 account
  after the Open WebUI account, gives it the account folders, allows `apt`, `apt-get`, `apt-cache` and
  `dpkg` through a sudoers file and serves every command as that user. `root = true` keeps root and adds
  `no-new-privileges`. `loaf run`, `restart` and `restore` note root mode.
- 7 — Restore accepts symbolic links only inside their volume; inside an account home of `users`,
  absolute links are also accepted (they resolve in the chat container), an account folder itself must
  not be a link.
- 8 — The provisioner removes draft containers and folders of deleted Open WebUI accounts.
- 9 — `max_workspaces_per_account = 3` and `max_workspaces = 45`.
- 10 — The NVIDIA repository key is checked against a pinned fingerprint; [Debian](../debian.md)
  names it.
- 11 — `--wait-timeout` and `wait_timeout` accept at most one week.
- 13:
  - `loaf --version` prints the release; `loaf version` keeps the installation details. A checkout reports
    its `pyproject.toml` version before stale package metadata.
  - Locks are `0660` in the `docker` group, which every loaf user needs anyway. A separate loaf group
    would add nothing, because Docker access is root-equivalent and Linux groups do not nest. A lock that
    another user owns names the `chown` that fixes it.
  - `--allow-root` is a global option: root refuses to change another user's project without it, except
    for dry runs, `status`, `integration` and `docker ps`.
  - `--archive -`, `/dev/stdin` and FIFOs stream a backup (for example from `ssh`) for `restore` and
    `backup --verify`. `--sha256 HEX` refuses an archive with another hash before anything changes.
  - The systemd unit lists `[Unit]`, `[Service]` and `[Install]` in that order.
- Comments: `config.ini` names `loaf setup apt-repository`; the terminal Dockerfile describes both modes.
  [Terminal server](../terminal-server.md) states that `sudo dpkg` still yields root inside the
  container and adds an [untrusted input](../terminal-server.md#untrusted-input) section.
- [Upgrade](../upgrade.md) notes that existing chat containers switch to the account user.
- Rebuild `loaf/open-terminal` (`loaf build`) to get the new runner and provisioner.
