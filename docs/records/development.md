# Development record

[Project overview](../../README.md) · [Development backlog](../specification/todo.md) ·
[Verification record](verification.md)

Git milestones use commit timestamps. Working-tree milestones use the
associated verification time where it was recorded.
Earlier entries use the current names for commands, paths and artifacts.

[Older entries](archive.tar.gz)

## 2026-12-06 22:31 CET — Backend switch in models.ini

- `backend = ollama`, the default, or `backend = vllm` selects the engine of a `models.ini` entry. Both accept the same
  keys, so the one word moves an entry. [vLLM](../launcher.md#vllm)
- vLLM's model name is put in lower case, and loaf prints the name that vLLM serves. All shipped lists gained
  `revision_gguf` and, except Stories15M, `tool_call_parser`.

## 2026-12-06 22:25 CET — Author approvals

- The author approved the architecture change to the GPU device reservation alone (D10), now in the
  [architecture](../specification/architecture.md), and vLLM's GGUF plugin in the vLLM image.

## 2026-12-06 22:17 CET — Tool calls with vLLM

- Open WebUI chats with tools failed on vLLM, which had no tool parser. The vLLM entry in `models.ini` now takes
  `tool_call_parser`; the shipped Qwen 2.5 entry uses `hermes`. [vLLM](../launcher.md#vllm)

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
  safetensors originals. The vLLM image adds vLLM's GGUF plugin 0.0.5. [vLLM](../launcher.md#vllm)

## 2026-12-06 17:22 CET — vLLM health after the manifest change

- The running `loaf/vllm:latest` image predated the `serve` entrypoint and exited after its download check, so
  Compose restarted it indefinitely. Rebuilt the image from the current `vllm-download.py`.
- `loaf download vllm` adopted the existing checkpoint by matching the pinned download and wrote
  `loaf-base.json`; `loaf run online` then started vLLM and its router healthy. The API listed the configured
  alias. An image rebuild and one download are required after upgrading to the manifest change.
  [Base manifest](../launcher.md#vllm) · [Verification record](verification.md)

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
  precondition requires it. [Base manifest](../launcher.md#vllm) · [Verification record](verification.md)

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
  [vLLM access](../open-webui.md#vllm-access)

## 2026-12-06 16:51 CET — Managed catalogue on the direct Ollama connection

- Applied the selected Ollama catalogue to direct WebUI connections while vLLM is enabled. Listings, metadata and
  completion requests use the same normalized model names as the signed router. Operators prepare or change models
  through the launcher and Ollama CLI. [Placement](../launcher.md#place-ollama-and-vllm) · [Verification record](verification.md)

## 2026-12-06 16:44 CET — vLLM device placement and duplicate-base selection

- Give vLLM one Docker GPU reservation by index or full UUID. Use the existing Ollama CUDA visibility setting and
  vLLM memory share to configure simultaneous serving on separate devices or one shared GPU. [Placement](../launcher.md#place-ollama-and-vllm)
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
  and serves approved local adapter paths from the read-only volume. [Static adapters](../launcher.md#stage-static-lora-adapters)
- The signed inference router recognizes the configured base and adapter names. Open WebUI uses its existing
  model grants for each name. The SQL and Banking77 example pins are documented for the two-account demo.
  [vLLM access](../open-webui.md#vllm-access)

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
  [vLLM](../launcher.md#vllm)
- Open WebUI gets one OpenAI-compatible connection: direct without the login service, and with it through the new
  `inference-vllm` router. The router takes the WebUI's signed account assertions in a new `openai` mode that
  passes only the model listing and text completions for the exact configured name. The WebUI patch signs
  OpenAI requests for that origin. The startup sync keeps loaf's connection current and turns off connections
  that an inactive OpenAI API had hidden, such as the default `api.openai.com`. [vLLM access](../open-webui.md#vllm-access)
- `loaf status` checks the vLLM image; `loaf docker` lists and removes its image and volume. Backups do not carry
  them yet, because a new archive type needs the author's approval.
- Research runs got a reserved grant table keyed by Rauthy group ID with the actions `use`, `submit`, `modify`,
  `share` and `release`. Nothing reads it while group sharing is disabled. [Account API](../research.md#account-api)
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
  [Login roles](../open-webui.md#one-sign-in-through-the-login-service)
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
  [Account identity and revocation](../open-webui.md#account-identity-and-revocation)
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
  [Checklist](../proposals/llm-research-todo.md#p02--canonical-roles-and-trusted-identity)

## 2026-12-06 11:51 CET — Route authenticated Ollama requests

- Connected login-enabled WebUI to the bundled Ollama backend through an internal router in both serving
  profiles. The router uses the WebUI image and a deployment-specific signing key file. It filters model
  listings and inference to the shared aliases selected in `models.ini` and reserves backend management for
  the operator. [Ollama access with Rauthy](../open-webui.md#ollama-access-with-rauthy)
- Reconciled saved WebUI connection state when switching profiles. The CLI stops the corresponding router
  when it stops or switches serving profiles.

## 2026-12-06 11:41 CET — Inference identity handoff

- Added signed identity assertions to the pinned Open WebUI Ollama request code. The optional handoff uses
  a separate key and an exact internal origin. An assertion identifies an opaque Ferry account and expires
  after 30 seconds. It binds to the request method and target. The WebUI drops supplied identity headers
  and sends its assertion without cookies or redirects. Production routing and alias authorization remain
  open in the [research checklist](../proposals/llm-research-todo.md#p02--canonical-roles-and-trusted-identity).

## 2026-12-06 11:34 CET — Research account execution and downloads

- Limited account experiments to active runners with the staged adapters. Operator runs keep control of
  runner loading, reloading and shared operation qualifications. Startup drops qualifications that were
  supplied by earlier private runs and keeps those runs and their measurements.
- Restricted account downloads to the controller's manifest, recipe, environment and result files, with
  linked files excluded. Published result JSON atomically so concurrent readers see a complete document.
  The operator can still export raw responses. [Account API](../research.md#account-api)

## 2026-12-06 11:24 CET — Chat telemetry and migration access

- Limited Open WebUI's packaged chat filter to operational metadata and pseudonymous account IDs.
  Prompts and answers stay in Open WebUI. [Chat traces](../insight.md#chat-traces)
- Disabled the shared Langfuse OIDC client and public registration. Its migration deployment uses the
  local recovery account and the existing archive path. [Migration runbook](../insight.md)

## 2026-12-06 11:12 CET — Additive Open WebUI grants

- Bypassed first-account promotion for Rauthy sign-in. Open WebUI requires `user` and grants native admin
  privileges only with both `user` and `admin`. Sessions bind to the configured issuer, assigned native
  role and server-side OAuth session. The app checks current grants on protected requests and caps access at
  30 minutes per sign-in. Rauthy mode rejects local credentials and API keys. [Open WebUI sign-in](../open-webui.md#one-sign-in-through-the-login-service)
- Made the full research reference gate selectable on NVIDIA and added build, runner, model and deviation
  details to its output. [Research acceptance check](../research.md#acceptance-check)

## 2026-12-06 00:48 CET — Account-scoped research access

- Added an opt-in loopback API for staged experiments. The dedicated Rauthy device client issues access tokens,
  and the API checks the live `researcher` grant at request time and when a queued run starts. Run ownership is
  stored with the result and retry keys are scoped to the requester. Historical runs remain under operator
  access. Account run measurements stay local. [Research account API](../research.md#account-api)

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
  lines always shown, and a failure's tail plus log path. [Command output](../specification/architecture.md#command-output)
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
  [Open WebUI](../open-webui.md#one-sign-in-through-the-login-service)
- OpenLIT has no login plugins. It accepts only an Okta provider whose issuer resolves to a public address, so
  the service gets a Compose network alias on an internal network in 198.18.0.0/24, and two build-time patches
  turn off OpenLIT's password provider and give the seeded administrator `[login] admin_email`. The build fails
  when a new OpenLIT release no longer matches the patches.
- Open WebUI's stored login form and sign-up are turned off on every start with the login service, also with
  `disable_startup_config_sync`, and the form comes back once the service is turned off.
- New archive type `login`, login rows in status, the login image in `build`, `docker rm` and backups.
- Settings review: `[research.controller] api_port` and `api_bind_address` are now `port` and `bind_address`;
  the old keys fail with a hint. Renames of released settings and the architecture changes went to the author
  as a [proposal](../proposals/done/login-service.md).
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
  packaging, telemetry and restore results. [Verification](verification.md#2026-12-05-0953-0100--verify-the-research-branch-since-v0110)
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
[Gate 2 verification](verification.md#2026-12-04-132631-0100--verify-gate-2-the-telemetry-collector-with-langfuse-and-openlit-branch-llm-research) for measurements.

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
the specification changes: [architecture](../specification/architecture.md) (root mode, per-account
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

## 2026-12-02 16:20 CET — Package the committed config defaults and mark defaults in the Debian template

- `loaf package` and `scripts/build-release.sh` now embed `config.ini`, `models.ini` and `mcpo.json` as
  committed in `config/` at build time (`git show HEAD:config/…`), not the working files.
  - The build and its dry run name the commit, and say when uncommitted changes in `config/` are left out.
  - `--default-config-dir` still selects a directory as it is.
  - Without Git tracking, the working `config/` remains the source.
  - Release tag builds already used the tag's files.
- The commented template (`setup.config_template`) is generated from the embedded defaults. It serves the
  Debian `/etc/loaf/config.ini` and `loaf setup config`.
  - It lists every setting with its default, so new keys such as `gpu_backend`, `gpu_platform`,
    `rocr_visible_devices`, `rocdxg_dir` and `disable_startup_config_sync` appear automatically.
  - Where the defaults list commented alternatives of a key (`ollama_image`, `webui_image`,
    `apt_source_file`), a `# Packaged default; the other KEY lines are alternatives:` line marks the
    default, which was indistinguishable before.
  - The Debian template shows the system path of the APT test repository when the package includes it.
- A test checks that every setting loaf reads appears in the shipped `config/config.ini`, except the
  project-only `system_config`. A setting added in code but missing from the defaults would otherwise
  never reach the commented templates.

## 2026-12-02 16:03 CET — AMD readiness in loaf status, faster status, AMD-capable GPU tests

- `loaf status` has an **AMD GPU (ROCm)** section with `gpu_backend = rocm`.
  - It always shows the platform, whether the host has the device nodes and WSL libraries, and the GPUs
    that Ollama discovered in the probe container, or what it found instead.
  - `-v` adds each host file, the visible-GPU setting, the image's ROCm runtime directory and Ollama's
    discovery log lines.
  - The probe container now also reports the image's ROCm runtime, so a CUDA image configured for ROCm is
    named as such.
- Status runtime:
  - The independent image inspections and volume probes run at the same time; the report keeps its order.
  - The ROCm probe polls Ollama's log every 0.1 s with a 0.3 s grace period instead of 0.5 s and 1 s.
  - The compose calls, the NVIDIA probe and the port check stay sequential.
- `RUN_GPU_TESTS` follows `[ollama] gpu_backend`.
  - `loaf test` passes `GPU_BACKEND`, `GPU_PLATFORM` and `ROCDXG_DIR`.
  - The model workflow fixture then renders the ROCm overlay of the platform, and its precondition uses the
    host check and the ROCm discovery probe instead of `nvidia-smi`. The `100% GPU` placement assertion
    applies to both backends.
- The **Test suites** table names the GPU backend ("GPU inference (AMD ROCm)").
  - For ROCm it lists missing host files.
  - In `loaf status` it takes the AMD probe's result.
  - NVIDIA keeps its checks.

## 2026-12-02 15:17 CET — Specify ROCm and mark it untested on AMD hardware

- The author approved the specification change: [architecture](../specification/architecture.md) now
  describes the ROCm recipe, the backend and platform selection, the two overlays, the host check and the
  discovery check. It states that Vulkan is not implemented.
- AMD serving carries a visible ⚠️ "experimental and not yet tested on AMD hardware" warning in the README,
  [Serve on AMD GPUs](../launcher.md#serve-on-amd-gpus), the CLI and configuration references, and a
  WARNING line in `config.ini`.
- GitHub Verify (Python 3.13, Debian package job) failed in
  `test_setup_writes_the_default_configuration_into_the_selected_directory`. The test ran the real default
  `docker` part, which tried to install Docker from a just-cached APT index in the package container. The
  fix, which mocks the host parts in that test, came with the ROCm work.

## 2026-12-02 15:05 CET — Serve on AMD GPUs with ROCm, natively and in WSL2 (experimental)

The [AMD GPU proposal](../proposals/done/amd-gpu-support.md#implementation-status) was implemented in a plain copy
of the checkout and merged after verification. The user guide is
[Serve on AMD GPUs](../launcher.md#serve-on-amd-gpus).

**Development and test strategy.** The development host has an Intel HD Graphics 630 under WSL2: `/dev/dxg`
and DXCore exist, but there is neither an AMD GPU, KFD nor ROCDXG. So the work was split into what can be
proven here and what only hardware proves:

- Real here: the upstream ROCm image and its layout, the recipe build, Compose rendering of the overlays,
  device and library passthrough of `/dev/dxg` and DXCore, Ollama's discovery log format, CPU inference with
  the ROCm image, and every failure path.
- Faked: an empty `librocdxg.so` and `dids.conf` in a scratch `rocdxg_dir`, so that the WSL2 overlay
  starts. HIP discovery then crashes inside Ollama and Ollama falls back to `library=cpu`, which is exactly
  the silent fallback that loaf must refuse.
- Mocked in unit tests: platform detection, missing device nodes, the ROCm `inference compute` log line
  with illustrative GPU fields, and Docker.
- Not provable here: discovery and offload on a real AMD GPU (proposal T04, T05, T09, T10).

**Iterations.**

1. Feasibility: pulled `ollama/ollama:0.40.18-rocm` (Ubuntu 24.04, 3.3 GB). Its ROCm 7.2 runtime is
   self-contained in `/usr/lib/ollama/rocm_v7_2`, including libdrm, libnuma and libelf. Its `ollama`
   binary differs from the CUDA image's binary. Ollama logs each device as `msg="inference compute" …
   library=…`.
2. Recipe `loaf-ollama-rocm`: the ROCm build on `debian:13-slim`, 2.97 GB.
3. Settings: `[ollama] gpu_backend`, `gpu_platform`, `rocr_visible_devices`, `rocdxg_dir`. Loading
   refuses a bundled recipe that does not match the backend.
4. `acceleration.py`: platform detection from the kernel release, overlay selection and the host check.
5. Overlays `compose.rocm.yml` and `compose.rocm-wsl.yml`. They reset the NVIDIA request like
   `compose.cpu.yml`; WSL binds use `create_host_path: false`.
6. CLI: Compose file selection for `run`, `restart` and `status`, `ROCR_VISIBLE_DEVICES` passed only when
   set, a host check before any change, and after the start a check of Ollama's discovery that fails
   without a ROCm GPU. Checkpoint A: the suite and the dry-run Compose files per platform.
7. `loaf status` probe: Ollama's discovery in a read-only, network-disabled container with the same
   devices and mounts.
8. Live fake tests in the namespace `loaf-amdtest`. They found that the read-only probe needs a tmpfs
   `/ollama`, and that the error buried the discovery lines in health-check logs, so the error now shows
   only discovery lines without ANSI codes.
9. CPU inference with the slim ROCm image (`Granite-4.0-H-350M` answered, `100% CPU`) and `restart`
   keeping CPU. Checkpoint B.
10. Docs, notices, packaging of the overlays and focused tests (`test_acceleration.py`, 10 cases, 2 of them
    opt-in Docker), then merge into the checkout.

**Size of the ROCm change (added non-blank, non-comment lines):** Python 176 (`acceleration.py` 99,
`config.py` 27, `cli.py` 26, `readiness.py` 22, packaging 2), Compose and Dockerfile 71, tests 189, guides,
notices and settings about 65.

**Effort estimates.**

- AMD ROCm: done here at about 250 lines of code, 190 lines of tests and 65 lines of documentation. To
  complete the proposal:
  - hardware qualification on one native and one WSL2 AMD system: days of testing, little code;
  - the archive runtime manifest: about 60 lines;
  - Radeon-only rocBLAS pruning: about 15 lines plus a build setting;
  - bundling ROCDXG in a WSL image: about 40 lines, after AMD's packaging is checked.
- Vulkan, on top of this work: about 200 lines in total.
  - About 10 lines for a `loaf-ollama-vulkan` recipe: the CPU stage plus `/usr/lib/ollama/vulkan`, which
    the standard Ollama image ships, and `libvulkan1` with Mesa's Vulkan drivers.
  - About 20 lines for a `compose.vulkan.yml` overlay with `/dev/dri`, `OLLAMA_VULKAN=1` and
    `GGML_VK_VISIBLE_DEVICES`.
  - About 40 lines to generalize `acceleration.py` from ROCm to a backend table (library name, devices,
    recipe) and about 10 lines of settings and status.
  - About 60 lines of tests and 40 lines of documentation.
  - Without the ROCm groundwork, Vulkan alone would be about 370 lines. Vulkan in WSL2 (Mesa `dzn` over
    `/dev/dxg`) needs a separate feasibility test first.

## 2026-12-02 14:37 CET — Apply the loaf settings to Open WebUI on every run and restart

Open WebUI seeds most settings from its environment only when they are
missing from its database. Before this change, the `[webui]` subagent, code
and media keys reached only new volumes, and the startup sync ran only when
Compose (re)created the container.

- The startup sync (`mcpo_connections.py`) now also writes the stored
  `[webui]` feature settings and the web search confirmation switch, next to
  the settings it already synced. Missing rows are still left to Open WebUI's
  seeding.
- `loaf run online|offline` and `loaf restart` end with a step that runs the
  same sync inside the running WebUI (`compose exec`). Open WebUI v0.13.4
  reads its configuration from the database on each request, so the values
  apply without a container restart. The step only uses functions every loaf
  WebUI image has, so images restored from older backups keep working (with
  their older sync).
- `[webui] disable_startup_config_sync = true` keeps the admin panel's stored
  settings. Loaf then still updates its MCPO connections and the saved
  terminal connection's bearer key, because stale keys break those services.
- Docs: [Settings sync](../open-webui.md#settings-sync), the run reference and
  the web search guide.

## 2026-12-02 14:17 CET — Propose agent-capable Open WebUI defaults

The [agent settings proposal](../proposals/done/open-webui-agent-settings.md) covers
ToDo item 2. Most agent features are already on, so the proposal focuses on
context and loop limits for small local models. It proposes native calling
as an explicit default, local BM25 tool search, lazy skill loading, chart
rendering, tool-call and subagent round limits, and tool creation off by
default. It also lists the opt-in permissive keys and the settings to keep
off because they send data off the host. The defaults were checked against
the source of the pinned v0.13.4 image. Nothing is implemented yet; the
author decides.

## 2026-12-02 14:15 CET — Setup runs every applicable part by default

ToDo item 1. `loaf setup` without part names now runs every part that applies
to the installation type. A default part that the host cannot use yet prints
its reason and is skipped; a named part fails with that reason. The parts are
`docker`, `toolkit`, `venv`, `wheels`, `editable`, `test-packages`,
`config`, `docs`, `terminal-server-key` and `apt-repository`:

- `docker-deps` became `docker` and `create-file-repository` became
  `apt-repository`. `setup tests` became `test-packages`, which joins the
  ordinary part selection. Old names say what replaced them.
- The former checkout `venv` part was split into `venv` (the virtualenv,
  plus caching the host's Debian venv packages in `deb/python/` for offline
  copies), `wheels` (the launcher wheel cache) and `editable` (the editable
  install from the cache only).
- In the Debian system deployment, `venv` creates the user's test virtualenv
  in `/var/lib/loaf`. `config` and `docs` run there only when named, because
  the package prepares them.
- `apt-repository` now writes to the installer cache's `deb/test-repository/`
  instead of a new temporary directory, so backups carry it.
  `terminal-server-key` and `apt-repository` are skipped while the terminal
  server is disabled.
- `test-packages` installs into the virtualenv that runs loaf, else into the
  checkout's `.venv`. It no longer needs the Debian launcher to hand off to
  the checkout.
- In a backup folder, `docker`, `toolkit` and `test-packages` use the
  backup's installers; missing installers skip the part.
- The release build, the release handoff source and the Verify wheel smoke
  test run `setup config docs`, so CI never installs host packages.
- Documentation moved to the new parts. The proposal links were fixed after
  the web search proposal moved to `docs/proposals/done/`.

## 2026-12-03 00:29 CET — Make the signing tests Python 3.10-compatible

GitHub's Python 3.10 Verify job failed because `unittest.TestCase.enterContext`
was added in 3.11. `SigningTests` now creates its temporary directory and
patches through an `ExitStack`, so the signing coverage runs on 3.10. The
release-helper tests still skip below 3.11 as intended.

## 2026-12-02 04:52 CET — Reject empty MCPO configs and ship the time tool by default

MCPO still requires 1 to 16 servers, so `{"mcpServers": {}}` is rejected. The
shipped `config/mcpo.json` now contains only the **Time and Date** tool
(`mcp-server-time==2026.11.27`), the simplest everyday tool for small models
with basic tool calling. The code, hardware and Python examples keep the larger
sets.

## 2026-12-02 04:45 CET — Drop seconds from the badge timestamp

Badges now show `YYYY-MM-DD HH:MM` without seconds. Existing SVG and README
displays were shortened, and the same-minute test now uses distinct minutes so
the `#2` suffix still proves repeated runs.

## 2026-12-02 04:42 CET — Validate the Debian package tests and fix the test-environment probe

Built and installed the current Debian package (0.10.0+build.16) in a clean
Debian 12 container. All opt-in test modules are present and discoverable
without running them (Docker 43, GPU 6, Open Terminal 32, catalog 1, MCPO 18),
`loaf setup tests` prepared the system test virtualenv, and the normal suite
passed 416 cases with 54 opt-in skips. `loaf test --check-deps` initially
checked the launcher's Python because `Path.resolve()` followed the venv
symlink to `/usr/bin/python3`; comparing the literal paths fixes the report, so
Open Terminal now only reports missing Docker and images.

## 2026-12-02 04:33 CET — Separate the CPU and GPU opt-in runs

The combined opt-in command set both `RUN_CPU_TESTS` and `RUN_GPU_TESTS`, but
the model workflow gives CPU precedence, so the GPU tests and badge were
silently skipped. The testing guide now shows one command per mode. A GPU-only
`loaf test --badges` run refreshed the GPU badge (6/6). Its Debian setUp error
was a concurrent package-build race; the Debian test passed when rerun alone.

## 2026-12-02 04:06 CET — Stop with Compose down and verify the CI workflows

`loaf stop` now uses `docker compose down` in one pass, which removes the
"Going to remove ..." line that `rm --force --stop` printed; project networks
stay when a kept profile still uses them. The release handoff fixture disables
web search, which the packaged defaults now enable. Real regressions from the
recent work were fixed: the release build called the removed
`migrate_install_cache`, and optional cross-profile `depends_on` entries made
Compose reject runs for inactive profiles. Other failures were stale test
fixtures or over-broad assertions. The Verify workflow was reproduced (suite,
Debian package, working-tree wheel smoke) and the Release workflow was
reproduced from a temporary tagged snapshot (full build and handoff), both
passing.

## 2026-12-02 03:47 CET — Fix opt-in regressions from optional dependencies and the pre-1.0 cleanup

The running opt-in suite exposed three regressions. Compose rejects a
`depends_on` to a service whose profile is inactive, even with
`required: false`, so the optional MCPO, SearXNG and terminal dependencies are
removed again; the single `up` still lists every enabled service and waits for
health. `scripts/build-release.sh` no longer calls the removed
`setup.migrate_install_cache`. The terminal APT restart test disables web search
in its fixture because the packaged default now enables it and that test does
not build the SearXNG image. Targeted checks replaced a concurrent full run.

## 2026-12-02 03:39 CET — Report which test suites can run

`loaf test --check-deps` reports every suite's prerequisites without running
it: tools, the extended Python packages (`aiohttp`, `httpx`, `open_terminal`,
`yarl`), Docker and Compose, GPU access, network reachability and the local
images a suite needs. It exits nonzero only when the default CLI baseline is
incomplete. `loaf status` prints the same **Test suites** table after storage.
The checks are cached per process, and a missing optional suite is a `SKIP`.

## 2026-12-02 03:31 CET — Drop pre-1.0 compatibility and condense status and service names

Pre-1.0.0 deployments are no longer supported. Removed `LEGACY_INSTALL_CACHE`
and its migration, the `docker-project` cleanup link and retired launcher
handling, `config.RENAMED`, and the `internet` terminal-network alias, with
their tests and documentation. `readiness.check` is split into Docker,
configuration, image and storage helpers; the dead `compose_down` parameter and
unused `setup` `docs` import are gone; service and profile names moved to
`deployment.py`, so readiness no longer imports `PROFILES` from `cli` at
runtime. `[tests] allow_legacy_terminal_bridge` was rechecked: `loaf test`
exports it and the terminal bridge comparison reads it, so it stays.

## 2026-12-02 03:23 CET — Refresh the opt-in command and architecture notes

The "Run all opt-in checks together" command now includes `RUN_CPU_TESTS`. The
architecture specification records the `web-search` profile and `search-control`
network, the single dependency-ordered `up`, the `--force-recreate` restart and
`rm --force --stop` stop, the per-start terminal key sync, the SearXNG settings
and banner behavior, the new images, the test requirements in `installers`, and
MCPO being off by default.

## 2026-12-02 03:17 CET — Offer a banner instead of repeated web search confirmations

`[web_search] confirmation` keeps Open WebUI's per-request disclosure by
default. Setting it to false sets `ENABLE_WEB_SEARCH_CONFIRMATION=false` and the
startup sync keeps a dismissible **Web search** banner with the same "query will
be sent to the configured provider" text. Administrator banners are preserved;
the loaf banner is removed when confirmation returns or web search is disabled.

## 2026-12-02 03:09 CET — Add workstation model profiles and capacity boundaries

Added 24 GB, 48 GB and 80 GB model selections (Qwen3-30B-A3B, Qwen3-32B,
Qwen2.5-Coder-32B, Llama-3.3-70B) and kept the existing 6/8/16 GB profiles. The
model guide now derives weights and KV cache conservatively, tabulates the
capacity of 6 GB up to a DGX B300, and explains why 8× H100 and B300 work on one
host as layer-split Ollama while loaf does not span hosts. The large-system rows
stay calculations rather than shipped model lists.

## 2026-12-02 03:05 CET — Group the MCPO examples in their own folder

The three MCPO definition examples moved to `docs/examples/mcpo/`:
`mcpo.code.json`, `mcpo.hardware.json` and `mcpo.python.json`. The guide links,
the live-test loader and the schema validation test use the new folder.

## 2026-12-02 03:04 CET — Start dependent services in one Compose pass

Optional services are now declared as Compose dependencies: Open WebUI depends
on MCPO and SearXNG with `required: false`, and the terminal server depends on
the serving WebUI. `loaf run` therefore starts the serving services, MCPO, web
search and terminal with one `up`, so Compose reports one ordered block and
loaf's own text stays around it. `loaf restart` uses one
`up --force-recreate` after stopping the other profile; `loaf stop` still uses
the single `rm --force --stop` pass. The separate profiles and compose files
remain. `--force-recreate` re-runs the WebUI entrypoint, so settings and the
terminal key are injected again on every restart.

## 2026-12-02 02:57 CET — Recreate restart containers in one pass and rename the code example

`loaf restart` now stops and removes the current profile with a single
`docker compose down [SERVICES]` before it starts the fresh containers. Compose
reports each container once instead of a separate stop and remove pass. Plain
`loaf stop` keeps `rm --force --stop` so network resources stay in place.

The research pass tested `mcp-server-code-runner@0.1.8` as a coding tool, but it
writes a banner to stdout and breaks the MCP JSON-RPC handshake, so the verified
SQLite results tool stayed. The general example is now
`docs/examples/mcpo/mcpo.code.json`; the hardware and Python examples keep their
names.

## 2026-12-02 02:52 CET — Stop and remove containers in one Compose pass

`loaf stop` no longer runs `stop` and then `rm`, which repeated every container
line. It uses `docker compose rm --force --stop` for the selected services (or
all services), so Compose stops and removes them in one pass. Networks and
volumes are still kept, and `--no-remove-containers` still uses `stop` alone.
`loaf restart` uses the same single stop-and-remove step.

## 2026-12-02 02:48 CET — Update the saved terminal key on every WebUI start

The Open WebUI startup sync now rewrites the `key` of the saved `loaf-terminal`
connection from the current bearer key each time WebUI starts. Names, enabled
state, access grants and other saved fields stay as the administrator set them.
A replaced key no longer needs a manual edit in Open WebUI's admin settings.

## 2026-12-02 02:43 CET — Collect all pinned image declarations in `[images]`

The SearXNG base image moved from `[web_search] image` to
`[images] web_search_image`, matching the Ollama, Open WebUI and Open Terminal
declarations. `[web_search]` now holds only its behaviour settings. The config
loader maps `web_search_image` in the `[images]` section, so the packaged
default with that key is honoured rather than ignored.

## 2026-12-02 02:36 CET — Align the `loaf version` field labels

The version report's five labels were ragged. They now share one width so the
values start in the same column. The Debian and standalone checks that matched
the old exact lines accept the padding. Other CLI output was already aligned
and was not changed.

## 2026-12-02 02:33 CET — Report data and configuration paths and format the status warning

`loaf version` now prints the deployment data path and the configuration path
for the active installation type: the checkout's `data/` and `config/`, a
portable deployment's `dist/` and `config/`, or the Debian system data and
configuration directories. The shared-namespace warning in `loaf status` is a
header with indented lines instead of one long sentence.

## 2026-12-02 02:30 CET — Turn MCPO off by default and replace the example set

The shipped `[mcpo] enabled` default is now false in both `config.ini` files, so
no default MCP servers run. `docs/examples/mcpo/mcpo.code.json` is now a general coding
and long-reasoning set (sequential thinking, memory, tasks, scratch files,
SQLite results and time). The previous hardware set moved to
`docs/examples/mcpo/mcpo.hardware.json`, and `docs/examples/mcpo/mcpo.python.json` shows
both supported Python launcher forms. A test validates every example against
the definition schema; all three examples prepared and probed every server
successfully with the MCPO pipeline.

## 2026-12-02 02:25 CET — Show optional services and images in loaf status

`loaf status` now reports the terminal server, MCPO and web search states under
**Configuration** and checks their images even when the service is disabled. A
missing disabled image is `SKIP`; a locally built one is `OK … optional`. When
a service is enabled, its missing image still fails the preflight, so a stale or
missing optional image is always visible.

## 2026-12-02 02:17 CET — Warn that a backup must be handled securely

`loaf backup` now prints a short reminder after the file hashes and before the
next-step suggestions: the backup folder contains credentials and WebUI data,
so access must be restricted and transfers must use an encrypted channel. The
transfer guide repeats the reminder.

## 2026-12-02 02:07 CET — Harden parsers and annotate static-analysis warnings

Reviewed the 11 Code Scanning alerts in `findings.json` and added a rationale
comment at every affected code site. The APT source filter now parses URI hosts
instead of matching a substring, readiness probes wildcard binds on loopback,
backup warns when the test-wheel cache is stale for `tests/requirements.txt`,
and the standalone test target is cleared before installing. Test-only secret
writes are annotated as fixtures. Author decisions are recorded in the
resolutions list. [Warnings](../issues/issues.md) ·
[Resolutions](../issues/resolutions.md)

## 2026-12-02 01:42 CET — Verify test dependencies in backups and fix shared web search stops

Backups already carry the cached test wheels and `.loaf-test-wheel-cache.json`
through the `installers` type, because `loaf setup tests` writes them into the
same wheel cache. A regression test now checks the archive and restore staging
for both the checkout (`data/install-cache`) and the standalone or system
(`dist/install-cache`) layouts, including the pinned requirements file. The
audit fixes also keep SearXNG running when only the other serving profile
stops, follow its logs with `--attach`, include it in the shared stop decision,
add a `websearch.image_name` helper, and add `python3-venv` to the Debian
dependencies so the offline test virtualenv can be created.

The standalone runtime already ships pip but not ensurepip. `loaf setup tests`
now installs the pinned wheels offline with that pip into a private
`dist/tests/packages` target, and the test runner adds it to its import path.
This adds only the 329-byte requirements file to the runtime payload instead
of restoring ensurepip (about 1.9 MB compressed).
[ToDo item](../specification/todo.md)

## 2026-12-01 22:04 CET — Implement the optional SearXNG web search backend

The `[web_search]` settings add a keyless SearXNG service in the `web-search`
Compose profile. loaf builds `loaf/searxng` from a pinned dated upstream tag.
The service joins the internal `search-control` network and the `web` egress
bridge, binds its settings read-only and keeps a tmpfs cache, so it creates no
persistent volume. WebUI receives the `searxng` engine settings and the startup
sync keeps Open WebUI's stored web search rows and the global web search
capability in step with `enabled`. Disabling web search is the air-gapped mode.
Backup includes the image with the `images` type; `--no-web-search` leaves it
out and restore disables web search. The proposal's network-choice question is
settled on the fixed `web` bridge. [Web search](../web-search.md) ·
[Proposal](../proposals/done/web-search-engine.md)

## 2026-12-01 21:32 CET — Propose a keyless web search engine for Open WebUI

The web search proposal recommends a pinned SearXNG service, the only mature
keyless self-hosted option that Open WebUI speaks to natively and that restores
web search with the slim image's missing DuckDuckGo. It covers a `[web_search]`
setting, the `web-search` Compose profile and internal network, WebUI's
`searxng` env wiring, the global model capability through the startup sync, and
the online/offline transfer type. Author decisions are listed in the proposal.
[Proposal](../proposals/done/web-search-engine.md)

## 2026-12-01 20:59 CET — Make Open Terminal the default machine for every model

While the terminal server is enabled, the WebUI startup sync writes loaf's
terminal connection id into Open WebUI's global model defaults and sets the
terminal capability there. Tool-capable models then reach the terminal without
per-model setup; a model's own machine or capability still overrides the
default. Without the preset connection the sync removes loaf's default machine
again, so a disabled terminal server leaves no dangling reference.

## 2026-12-01 20:54 CET — Align the Kilo integration test with the simplified permissions

The Kilo config commit kept only the nested `bash` permissions and added the
schema, indexing and experimental blocks. The integration test still asserted
the previous flat permission layout. The test now checks the `bash` map and its
allow-listed status command, matching the generated config.

## 2026-11-30 21:28 CET — Exclude the duplicate standalone launcher from Debian verification sources

The Debian build skips the generated standalone launcher when copying the
verification sources. The launcher installed from the wheel remains available
for backups.

## 2026-11-30 21:07 CET — Handle stdout indentation in the subtest log check

The Docker-free regression checks for captured stdout under its log heading
and accepts the indentation Python adds when the output is inside a traceback.

## 2026-11-30 20:55 CET — Make the test log path configurable

`[tests] log_file` selects the non-verbose test log. Relative paths start
at the project directory or the Debian system data directory. A blank
setting uses the default under `tests/` in the deployment data directory.

## 2026-11-30 20:47 CET — Save detailed test logs

Non-verbose test runs write `test.log` in the Debian system data directory
or in `data/tests/` for a checkout. The log records case results, buffered
test output, and tracebacks. The terminal prints the path and shows progress.
Each run replaces the previous log under a file lock.

## 2026-11-30 20:37 CET — Require complete timings for test estimates

Each group shows an ETA when every enabled case has a recorded runtime.
The total requires timings for every enabled case in the run. Tests disabled
for that run contribute zero. A non-verbose run records timings for later runs.

## 2026-11-30 20:27 CET — Select the Debian deployment by launcher

The Debian launcher uses the system deployment by default, including from
a directory with project configuration. The same selection controls the
code-signature policy. `loaf test` uses the bundled suite by default. Local
deployments use `--project-dir`, `--config-dir`, or `restore --with-project`,
and package builds use a source checkout.

## 2026-11-30 20:09 CET — Keep the package reset test quiet

The reset test captures the real command's output and checks the success
message there. This keeps the test subprocess from writing over the
progress bar.

## 2026-11-30 20:05 CET — Select test setup by launcher installation

`loaf setup tests` uses the installation reported by `loaf version`. The
Debian launcher prepares the system test environment through APT and the
pinned wheel cache, including in a configured checkout. The checkout launcher
uses its own virtualenv. A checkout selected explicitly with `--project-dir`
uses that checkout's editable virtualenv.

## 2026-11-30 19:51 CET — Number local package builds

Local package builds reserve a checkout-specific number and append
`+build.N` to the version in the staged metadata. The standalone executable,
wheel, and Debian package from the same run share the version. Tagged
releases use the tag version, and guide links use the base release version.
`loaf package --reset-version-counter` restarts numbering at `1`, with a
preview under `--dry-run`. Local builds and resets share a lock.

## 2026-11-30 19:38 CET — Prepare system test dependencies with APT

On a Debian system deployment, `loaf setup tests` tries to install
`python3-aiohttp`, `python3-httpx`, and `python3-yarl` through APT. The per-user
test virtualenv can use matching system packages and installs the remaining
pins from the wheel cache. APT errors lead to the same wheel installation
path. The setup preview lists the APT packages for a system deployment.

## 2026-11-30 19:31 CET — Check test prerequisites first

`loaf test` now runs a `Test Precondition` group when enabled cases declare
prerequisites. It reports failed checks with their diagnostics and stops before
the remaining suites. Shared checks run once, and checks that depend on a
failed prerequisite are skipped. The Docker workflows declare their required
tools, local images, and model resources. The Open Terminal runner test checks
its pinned API dependency. Badges count the suite cases that ran.

## 2026-11-30 19:13 CET — Show overall test progress

The non-verbose test runner shows an overall bar with the total count and
ETA. It uses a second line when both bars would exceed the terminal width.

## 2026-11-30 19:07 CET — Keep test failure diagnostics together

The test runner pauses progress updates while it prints a failure or
fixture error and its traceback. The CLI assertion follows the current
progress format.

## 2026-11-30 19:01 CET — Keep successful GPG verification quiet

The signed-tag smoke test captures Git and GPG output and reports it when
signature verification fails.

## 2026-11-30 18:59 CET — Isolate signing in test fixtures

Temporary Git repositories use isolated Git settings. The signed release
smoke test creates and verifies a tag with a disposable GPG key and keyring.
Debian package smoke builds generate their own signing key.
[Release signatures](../releases.md#release-signatures)

## 2026-11-30 18:45 CET — Complete the Debian, CLI and release development cycle

Debian builds accept configurable system directories and can include a
local APT test repository. Installed packages run the bundled verification
suite, and installers and the test repository transfer through backups.
System and virtualenv restores save a replaced terminal server key as
`terminal-server.key.old`. [Debian build settings](../configuration.md#debian-package-build-settings) ·
[Restore behavior](../transfer.md#restore-behavior)

Commands that select parts accept ordered additions and removals.
The quiet runner saves per-case runtime estimates and uses them to show
section progress and an overall ETA. Checkout caches and timing history
now live under `data/`, with release artifacts under `data/dist/`.
[Part selection](../cli-help.md#select-command-parts) · [Test command](../cli-help.md#test)

The Kilo Code integration emits workspace permissions for the Code agent.
Standalone and Debian builds validate signed files at startup. The GitHub
release workflow attaches provenance for both artifact formats.
[Kilo Code](../integrations.md#kilo-code-for-vs-code) · [Release signatures](../releases.md#release-signatures)

## 2026-11-30 13:59 CET — Enable Open WebUI API keys and preselect MCPO tools

Both serving profiles apply `[webui] api_keys_enable` on startup. With MCPO
enabled, `[webui] mcpo_tools` selects all enabled Loaf MCPO connections or
clears their default selection using `none`. Startup updates the global
model defaults and explicit saved tool lists while respecting connection
access grants. [API keys](../open-webui.md#api-keys) ·
[Default MCPO tools](../mcpo.md#default-tools-in-new-chats)

## 2026-11-30 13:52 CET — Generate Kilo Code configuration for VS Code

`loaf integration kilo` prints JSONC and a short setup note. It uses the
selected Open WebUI address and Ollama model IDs, with token limits based
on the configured context. It routes the default and small-model requests
to the first selected model and references the API key in the VS Code
environment. [Kilo Code setup](../integrations.md#kilo-code-for-vs-code)

## 2026-11-30 13:37 CET — Document missing systemd terminal authentication

The host integration guide explains how to start the packaged offline
service with `sudo` when `systemctl` cannot find `pkttyagent` and how to
read the unit's journal. [Missing `pkttyagent`](../integrations.md#missing-pkttyagent)

## 2026-11-30 13:28 CET — Restore into the current directory explicitly

`loaf restore --with-project` selects the current directory as the project.
It uses the same archive selection and backup-folder adoption as
`--project-dir .`. It cannot be combined with another destination option.
[Restore command](../cli-help.md#restore)

## 2026-11-30 13:18 CET — Run checkout tests in the virtualenv from the Debian launcher

The Debian launcher delegates `loaf test` to the selected checkout's
editable `.venv` and preserves the original options and exit status. A
missing virtualenv prompts for source setup. The command requires a checkout
and reports how to select one when invoked with `--system` or outside the
source tree. [Test command](../cli-help.md#test)

## 2026-11-30 00:02 CET — Publish Open Terminal's standard tool palette

The provisioner publishes the bundled Open Terminal tools at their upstream
workspace routes, including file reads, writes, targeted edits, directory and
content search, and process control. Under `[terminal_server]`,
`tool_palette = reduced` restores the previous five model tools. The terminal
prompt names the file and shell tools for the selected palette.
[Terminal tools](../terminal-server.md#terminal-tools)

## 2026-11-29 23:41 CET — Prefer local settings in the Debian launcher

The Debian launcher selects the current project when it has `config/config.ini`
and otherwise uses `/etc/loaf` and `/var/lib/loaf`. `--system` explicitly selects
the system deployment. The launcher loads Debian's packaged Python modules,
and package setup and generated systemd units use its absolute path. When a
source or wheel launcher cannot find local settings, it points to the installed
Debian launcher. Updated the deployment specification and Debian commands in
the guides. [Debian package](../installation.md#debian-package)

## 2026-11-29 23:16 CET — Create the terminal key in the GitHub wheel smoke test

The Verify workflow runs `loaf setup terminal-server-key` before previewing
offline CPU serving from the installed wheel. This exercises the packaged
defaults, which enable Open Terminal.
[GitHub Verify workflow](../../.github/workflows/verify.yml)

## 2026-11-29 22:53 CET — Keep virtualenv rollback staging on the project filesystem

Virtualenv rebuilds try disk-backed temporary storage and then the system
temporary directory before staging in the project. The selected path must
share the project's filesystem for atomic moves. A failed rebuild restores
the previous environment without creating an empty installer cache for rollback.

## 2026-11-29 22:45 CET — Keep automated test reports in the test run record

`loaf test --badges` writes its suite report to `docs/records/testing.md`
and points refreshed README badges at that entry. The verification record
holds verification scope, findings and follow-up checks. Updated the CLI
reference, contributor guidance and record links.
[Test run record](testing.md) · [Verification record](verification.md)

## 2026-11-29 22:38 CET — Keep MCPO downloads quiet and report failed tools

MCPO preparation prints each alias and pinned package. It captures installer
and offline probe diagnostics and shows them for failed tools. Both stages
continue through their remaining tools and report failed aliases together.
Only a complete, verified generation is published. [MCPO setup](../mcpo.md)

## 2026-11-29 22:30 CET — Group backup and restore output by stage

Backup and restore previews and results use aligned summaries. Backup
verification groups archive contents, image platforms and checksums.
Transfer progress groups project files, Docker images and volumes, archive
writing and checks, and Modelfile import. Short file operations produce one
line in redirected logs. Follow-up commands have their own section.
[Backup and restore commands](../cli-help.md#backup)

## 2026-11-29 22:22 CET — Make the APT test repository temporary by default

`loaf setup create-file-repository` writes the packages, index and optional
source file to a new temporary folder or the directory selected by
`--repository-dir`. It prints their paths and the settings file to edit.
The Debian system deployment supports the same command. Terminal image
builds with `--with-apt-repos` honor `apt_keep_default_sources` when both
custom source settings are blank. [APT file repository test](../terminal-server.md#apt-file-repository-test)

## 2026-11-29 22:13 CET — Move Debian build files into the Python source tree

Moved the Debian templates, service unit and maintainer scripts into
`python-package/src/loaf/data/packaging/debian/`. The build script reads the
moved files from the source tree. Updated the systemd integration test and
the source links. [Release builds](../releases.md#build-and-check-locally)

## 2026-11-29 22:10 CET — Move the installer cache and retire the checkout launcher link

Setup and package builds use `dist/install-cache/` and migrate an existing
root cache when the new location is absent. Tagged source archives exclude
both cache paths. `loaf clean --full` asks before deleting the cache even
when it removes other build output. Existing installer archives restore into
the new location with their original archive layout.

Source setup installs its launcher in `.venv/bin/loaf`. Backups carry the
standalone fallback, and restore guidance uses `/usr/bin/loaf` when the
Debian package is installed. Updated the architecture, testing and
installation guides. [Release builds](../releases.md) · [Backup restore](../transfer.md#debian-restore)

## 2026-11-29 21:54 CET — Move temporary setup and transfer files out of the checkout

Removed the retired path and adjacent INI backup ignore rules. Forced setup
prints the path to each previous settings file in a private temporary directory.
Backup, restore and Toolkit staging use the system temporary filesystem.
Virtualenv rollback and badge staging use it when atomic moves can stay on one
filesystem. `loaf clean --full` recognizes untracked legacy deployment links
and protects tracked ones. [Temporary transfer space](../transfer.md)

## 2026-11-29 21:43 CET — Share package metadata and refresh third-party notices

Linked the Python package README and third-party notices to the repository
copies. The notices now follow the license generator's commercial review
and permissive groups and distinguish bundled material from components
acquired separately. [Third-party notices](../../THIRD_PARTY_NOTICES.txt)

## 2026-11-29 21:39 CET — Use the checkout configuration as package defaults

Linked the package data to `config.ini`, `models.ini` and `mcpo.json` in
`config/`. The builder embeds only those three configuration files from
the selected directory. Documented saving a `default-config/` snapshot
and using it with `--default-config-dir`. Updated the architecture and
setup guides for the enabled terminal server and gave deployment tests
fixed configuration fixtures.
[Build with packaged defaults](../releases.md#build-with-packaged-defaults)

## 2026-11-29 21:15 CET — Install editable model and MCPO defaults on Debian

The Debian package copies the bundled model list and, when present, the
bundled MCPO definition to `/etc/loaf`. Debian tracks both as configuration
files alongside the commented `config.ini` template.
[Build with packaged defaults](../releases.md#build-with-packaged-defaults)

## 2026-11-29 21:07 CET — Embed defaults across local package builds

Working-file package builds use the three defaults in `conf/` or the
directory selected by `--default-config-dir`. The combined build publishes
the wheel, standalone and Debian package with the same values. Debian's
override file is fully commented. Model and MCPO definitions fall back to
the embedded files, and system key setup uses the system directory.
Updated packaging links for the model examples moved to `docs/examples/models/`.
[Build with packaged defaults](../releases.md#build-with-packaged-defaults)

## 2026-11-29 20:43 CET — Select Debian configuration with a package flag

`loaf package debian --deb-conf-dir` selects the checkout's `config/`. The
flag accepts an explicit directory and is included in help and Bash
completion. The Debian builder applies the active INI values to the system
template and ships the selected MCPO definition.
[Package command](../cli-help.md#package)

## 2026-11-29 20:38 CET — Build Debian packages with project settings

`LOAF_DEB_CONFIG_DIR` selects `config.ini` and `mcpo.json` as Debian
configuration files. The build updates the file references for the system
deployment. Installation still generates the terminal server key when needed.
The standalone build check uses a fresh deployment with system settings disabled.
[Build with packaged defaults](../releases.md#build-with-packaged-defaults)

## 2026-11-29 19:55 CET — Restore the dedicated LAN guide

Moved the LAN publishing warning, setup and removal instructions back into
their own guide. README Quick Setup and the WebUI guide link there.
[Local network access](../local-network.md)

## 2026-11-29 19:54 CET — Surface LAN access and trim checkout ignores

- Linked the Debian and WSL2 LAN instructions from README Quick Setup and
  the Open WebUI guide navigation. Restored the operator warning and made
  the former guide path link to the consolidated instructions.
  [Local network access](../local-network.md)
- Dropped ignore rules for obsolete staging paths, broad test names and
  local agent notes. Covered the two INI copies written by forced setup
  and kept the retired paths still handled by `loaf clean`.

## 2026-11-29 18:18 CET — Restore the setup tests spelling

`loaf setup tests` is again the test package setup part. Help and Bash
completion use it. The installation guide now explains that a default
backup includes the installer cache with any cached test wheels.
[Test packages](../installation.md#test-packages)

## 2026-11-29 18:15 CET — Name the test dependency setup command

`loaf setup test-dependencies` is the name shown in help, user guides,
and Bash completion. The former `setup tests` spelling remains accepted.
The command reuses the same test wheel cache that installer backups carry.
[Test packages](../installation.md#test-packages)

## 2026-11-29 18:05 CET — Group and color verification output

`loaf test` runs local configuration, deployment, and unit checks before
the catalog and live Docker workflows. It prints a heading before each
group's fixtures run. The verbose report shows each case once with a
colored terminal status, including a single result for cases with
subtests. Captured diagnostics appear with their case.
[Test command](../cli-help.md#test)

## 2026-11-29 17:54 CET — Select scratch space for model workflow tests

`[tests] use_memory_tmp` selects `/tmp` when enabled and `/var/tmp` by
default. The CPU and GPU fixtures check for about 1 GiB free before
starting and print the estimated tmpfs remount size if needed.
[Model test scratch space](../configuration.md#model-test-scratch-space)

## 2026-11-29 17:39 CET — Document commercial license review

Documented the conditions for company-internal production and the
checks needed before commercial redistribution. Recorded the scope of
the optional Tether integration and the source, attribution, and image
review items. [Commercial use and redistribution](../commercial-use.md)

## 2026-11-29 17:29 CET — Align Bash completion with the current CLI

Kept the retired Docker project link spelling out of suggestions and
added regression coverage. Completion follows the available options for
`setup tests`, MCPO-only downloads, and backup verification. The
standalone generator includes `--license`. Updated the refresh instructions
for each local installation channel.
[Bash completion](../launcher.md#bash-completion)

## 2026-11-29 17:25 CET — Group package licenses by commercial terms

The generated guide and notice index put commercial review first and
permissive terms second. The guide distinguishes bundled components
from deployment choices within each group. New or changed notice texts
go into the review group until checked.
[Standalone license](../releases.md#standalone-license)

## 2026-11-29 17:19 CET — Restore Debian package build inputs

Restored the seven tracked Debian packaging files from Git after
`loaf package` stopped at the missing `loaf.service` file. Rebuilt
the Debian package, standalone executable, and license from the checkout.
[Local package builds](../releases.md#build-and-check-locally)

## 2026-11-29 17:08 CET — Package licensing and Open WebUI documentation

- The generated license starts with the project's BSD 3-Clause terms.
  It then summarizes commercial use and redistribution, includes a human
  review notice, and groups the source locations and bundled notices.
  Removed six notices for dependencies absent from the pinned Linux
  runtime. Added missed vendored notices, the GPL text incorporated by
  the LGPL, and the shipped functions' MIT notice.
  [Standalone license](../releases.md#standalone-license)
- Consolidated Open WebUI settings, functions, LAN and SSH access, proxies,
  integrations and browser troubleshooting into one guide. Added local
  and URL-based function installation steps and model assignment.
  [Open WebUI guide](../open-webui.md)

## 2026-11-29 12:12 CET — Recover terminal startup after an image upgrade

Rebuilt the default Open Terminal image from the current Compose context.
The previous image required the host-staged runtime for local networking.
Added that startup symptom and its recovery to the troubleshooting guide.
[Terminal connection](../troubleshooting.md#terminal-connection)

## 2026-11-29 12:08 CET — MCP tools and Open WebUI function examples

- Added pinned Sequential Thinking and SQLite tools to both MCPO
  definitions. They support planning terminal checks and sharing bench
  measurements across chats. The default deployment prepared the new
  generation. [MCPO examples](../mcpo.md#example-definitions)
- Downloaded Markdown Normalizer and Metadata ID Debug with their MIT
  license and moved the Ollama tool-history filter into the same folder.
  The Python wheel and exported guides include the function files.
  [Open WebUI examples](../open-webui.md#open-webui-example-functions)

## 2026-11-29 11:55 CET — Detect older MCPO images

`loaf download mcpo` checks for Python tool support in a network-disabled
container before preparing a definition that uses `uvx`. Older npm-only
images now produce a rebuild or restore hint. The default MCPO image was
rebuilt and the checkout's configured tools were prepared.
[MCPO setup](../mcpo.md)

## 2026-11-29 11:45 CET — MCPO examples and display names

- Added pinned Review Tasks and Time Zones entries alongside Design
  Traceability. The examples pair terminal work with a review queue shared
  across chats and offline time-zone conversion.
  [MCPO examples](../mcpo.md#example-definitions)
- Added the optional `displayName` field for Open WebUI labels. A configured
  label updates the existing connection identified by its alias.
  [Definition fields](../mcpo.md#definition-fields)

## 2026-11-29 — Explicit downloads, local packages and terminal startup

- Added `models` and `mcpo` download parts. A default download prepares models
  and enabled MCPO tools. Both serving profiles require prepared tools.
  MCPO accepts pinned Python wheels alongside npm packages, with a separate
  environment per Python tool and support for console scripts and modules.
  [Download command](../cli-help.md#download) · [MCPO definitions](../mcpo.md)
- Made the default `loaf package` build both artifacts under `dist/`. The
  Debian package embeds the same standalone executable.
  [Local package builds](../releases.md#build-and-check-locally)
- Removed terminal script staging and moved the test APT repository under
  `install-cache/`. During audit, upgrading with old mounts would have
  erased chat workspaces, and refreshing generated APT contents would have
  replaced new ones. The provisioner now keeps old workspaces stopped for
  recovery and uses a stable read-only path for the generated APT source.
  [Terminal upgrade](../upgrade.md#upgrade-an-existing-terminal-deployment) ·
  [APT source refresh](../terminal-server.md#edit-an-apt-source-on-the-offline-host)
- Reduced fixture startup overhead in the Docker stop checks and terminal
  APT checks. The terminal probes use the already running provisioner and
  check readiness every second in the disposable Compose fixtures.
  [Verification](verification.md)

## 2026-11-28 23:28 CET — MCPO and documentation layout

- Added the optional MCPO Compose service and deployment volume. An online
  start prepares pinned npm tools. Both serving profiles use an internal
  network and a read-only prepared generation. Open WebUI registers the
  connections with administrator-only access until an administrator grants
  broader access. [MCPO guide](../mcpo.md)
- Added MCPO image and state transfer with an exclusion flag, validation of
  the prepared generation and its image, and recovery of definitions from
  custom paths. Added an opt-in Docker workflow and a design-traceability
  example for board, VHDL and firmware relationships.
  [Transfer](../transfer.md#select-archive-types) ·
  [MCPO tests](../specification/testing.md#mcpo-checks)
- Updated repository navigation, bundled guides, test badges and historical
  links for the author’s layout under `docs/specification`, `docs/issues`
  and `docs/records`. The `loaf docs verification` entry opens the renamed
  testing guide. [Development workflow](../specification/development.md)

## 2026-11-28 22:14 CET — CLI integrations, licensing and WebUI settings

- Bash completion follows positive and negative CLI options, skips selected
  positionals and handles explicit empty namespaces. Added nginx and Apache
  HTTPS templates that use the configured WebUI backend address.
  [CLI reference](../cli-help.md) · [Reverse proxies](../open-webui.md#reverse-proxy-for-open-webui)
- The standalone build defaults to a license index. GitHub and Gitea
  builds use `--full-licenses`. Both formats carry the original notices
  in the executable payload. [Standalone license](../releases.md#standalone-license)
- Open WebUI starts with foreground subagents and Pyodide enabled, with
  two foreground slots and background delegation disabled. The background
  slot limit defaults to one. Added image and video feature settings for
  both profiles. Upstream keeps settings already saved through its admin
  panel. Enabling images starts with administrator-configured connections.
  [WebUI settings](../open-webui.md#subagents-python-and-media-generation)
- Confirmed the existing WebUI backup includes the database that holds
  saved filters, pipes and actions. Proposed optional MCPO preparation,
  serving, backup and restore for pinned npm tools.
  [Transfer](../transfer.md#select-archive-types) · MCPO proposal

### Deferred Ministral 3B tool calls

The previous Ministral 3B Reasoning run saw tool calls on 8 of 24 ordinary
questions before direct-answer guidance and 3 of 24 after it. All 8 explicit
terminal requests still called tools. These counts remain the baseline for
any future change. [Previous verification](verification.md#2026-11-28-181055-0100--verify-terminal-network-and-audit-fixes)

The Berkeley benchmark scores whether models refrain from calling an
irrelevant function. When2Tool tested small models including Qwen3-1.7B
and 4B and found that stronger prompting could also reduce accuracy on
tasks that needed tools. Its stronger mitigation uses access to model
internals. SMART reports gains after supervised training. Taken together,
the evidence supports treating the Ministral observation as a tool-selection
tradeoff. The reviewed work offers no validated drop-in mitigation for this
Ministral, Ollama and Open WebUI workflow. The item is deferred and the
active problem list is empty.
[Berkeley evaluation](https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard/blob/main/README.md) ·
[When2Tool](https://lilywenglab.github.io/when2tool/) ·
[SMART](https://aclanthology.org/2025.findings-acl.239/)

## 2026-11-28 18:18 CET — Reconcile the audit backlog

The ToDo list and problems register now reflect the verified audit fixes.
Items 1–3 and 5–10 are resolved or accepted. Item 4 remains open because
Ministral still called a tool for three of 24 ordinary questions after the
prompt change. The problem numbers carry over from the audit.
[Problems](../issues/issues.md) ·
[Verification](verification.md#2026-11-28-181819-0100--reconcile-the-audit-backlog)

## 2026-11-28 18:09 CET — Terminal network, tool and APT audit fixes

- **Model selection and tools (1, 5).** Added an opt-in Ministral 3B terminal
  model list and documented the per-model Terminal switch in Open WebUI.
  The provisioner publishes command execution and status, file display,
  and shared interactive terminal input and output. The Files tab and
  command streams still use their workspace APIs.
- **GPU test directory (2).** The author repaired the checkout's artifact
  directory ownership.
- **Docker access (3).** A failed Compose operation checks daemon access
  while keeping Compose output live. Daemon failures point to the Docker
  access guide.
- **Plain questions (4).** Added explicit guidance to answer general
  questions directly. In the larger sample, Ministral used a tool for three
  of 24 plain questions with the guidance and eight of 24 before it. It
  called tools for all eight terminal requests in both cases.
- **Network and APT sources (6, 7, 10).** The author chose `host` for mirrors
  on the Docker host and retired the `connected` value. `isolated` accepts
  mounted file repositories. `local` disables inherited Debian sources.
  The launcher uses APT's parser to check UTF-8 source files without fetching
  indexes. Enabled binary entries cover matching suites and components.
- **Build trace and provisioner updates (8, 9).** Verbose traces omit the APT
  secret values. The Compose service carries the provisioner digest, so a
  new script triggers service recreation during `loaf run`.

## 2026-11-28 17:10 CET — Deep verification of the working tree

The author requested an independent audit, checks for coverage gaps and a
focused comparison with related projects. The audit used a fresh copy of the
working files and isolated Docker projects. It covered the launcher, Open
Terminal, packaging, public model catalog, GPU workflows and cold handoff.

The audit confirmed workspace preservation for the `connected` alias and
found an upgrade gap for configurations that had relied on the old implicit
network mode. It also exercised a signed APT repository offline, reproduced
APT source selection and build trace issues, and checked two open problems
from the previous audit against the current working tree. The findings and
proposed resolutions are merged under the existing problem numbers.
[Problems](../issues/issues.md) ·
[Verification](verification.md#2026-11-28-171032-0100--deep-verification-of-the-working-tree)

## 2026-11-28 17:01 CET — Terminal network modes and APT defaults

The author approved `internet` as the default terminal network mode and
`local` as a mode with the same outbound bridge and the image's default APT
sources disabled. Explicit APT sources and mounted repositories still apply.
`isolated` retains its internal-only bridge.

`connected` is read as `internet` in existing settings, including restored
ones. The launcher keeps the existing bridge and workspace revision for
that rename. It starts the current provisioner from the project's runtime
directory so loaded terminal images can use the new policy.

## 2026-11-28 16:51 CET — Apply chat APT settings on restart

`loaf restart` reads the project's current `[terminal_server]` settings and
starts the provisioner with the runtime mounts. A full CLI regression changes
both APT paths and checks the mounts and package index update in a fresh chat
created after the restart.

The launcher generates a local APT source when the custom source merely
mentions the repository in a comment, a signing key path or a disabled entry.
An active repository URI still takes precedence. Source validation uses the
configured `.list` or `.sources` extension, which also names the mount when
the configured path is a symlink.

## 2026-11-28 16:14 CET — Smaller standalone executable

The author asked for a smaller standalone executable with all its
functionality, using tricks from the internet.

- **Bytecode.** The build's own import checks ran without `-B` and wrote
  536 bytecode files, about 9 MB, into the runtime before it was packed. The
  checks now run with `-B`, the build removes every `__pycache__` before
  packing, and the launcher starts Python without `-B`, so the unpacked
  runtime writes the bytecode of the modules it imports into its cache on
  first use. Later starts take as long as before; the first start after
  unpacking takes about half a second longer.
- **Symbol table.** Python Build Standalone's "stripped" interpreter keeps its
  symbol table. The build strips it with `strip --strip-all` when binutils is
  available; extension modules and `ctypes` use the dynamic symbols, which
  stay. The import check now also covers `dbm.ndbm` and `ctypes`.
- **Result.** The executable shrinks from 22.55 MB to 17.72 MB.
- **Not taken.** xz would reach about 12.4 MB, but minimal Debian systems lack
  `xz`, and loaf recognizes its executables by their gzip payload; `dpkg-deb`
  could unpack xz there, but not on other systems. Zopfli, which keeps the
  gzip format, would save about 0.6 MB at about a minute more for every
  build, including the offline build that a checkout backup runs. A
  UPX-packed interpreter is a pattern that malware scanners flag.
  [releases.md](../releases.md#executable-size) lists them with their sizes.

## 2026-11-28 16:02 CET — Live command output in the Terminal pane

The author asked for the stdout and stderr of a model's command to stream
live into its **Ran command** entry in the chat, which now shows a spinner
while the command runs and its output only at the end.

- **Finding.** Open WebUI v0.13.4 builds the entry from the finished tool
  result: its frontend reads the output from the result, and its backend
  passes a terminal tool's result on only when the call has returned. Live
  output in the entry would need a patch of Open WebUI, which loaf runs
  unmodified and which another `[images] webui_image` would not carry.
- **Decision.** The author chose Open WebUI's own place for it: every command
  that the model starts gets a tab in the **Sessions** strip below the chat's
  file browser, which follows its output as it arrives. The terminal server
  already relays these streams to the chat's container.
- **Guides and test.** `terminal-server.md` and the troubleshooting guide
  say where to follow a running command. The live Open Terminal check
  through Open WebUI now starts a command without a wait, as a model's call
  does, and requires its stdout and stderr on the Terminal pane's command
  stream before the call returns.

## 2026-11-28 15:30 CET — Audit of the fixes and core tasks

The author asked for an independent audit after the implementation: to fill
gaps in testing and verification and to propose resolutions for problems. The
open problems with their proposals are in [Problems](../issues/issues.md);
the implemented decisions and core tasks left
[Development](../specification/development.md).

- **Command wait limit.** Open WebUI's terminal proxy, which its file browser
  uses for `git clone`, gives a request 300 seconds. A command wait of 300
  could reach that limit for a request without a wait, so
  `command_wait_seconds` and the published `wait` description stop at 240.
- **System deployment.** The refusal of `setup --force` without part names
  names `setup terminal-server-key --force` there, a part that the system
  deployment accepts, instead of `setup config --force`.
- **Guides.** The terminal guide said that the `run_command` description
  names the apt update step, which the system prompt does now, and called
  Open WebUI's Legacy mode removed instead of unsupported.
- **Tool calls measured.** A script sent eight terminal requests and two plain
  questions to Ollama with the published tool definitions, in the form that
  Open WebUI gives them, with the old and the new guidance. Qwen2.5 7B
  Instruct and Qwen3 4B called a tool for every terminal request in every
  variant. Ministral 3B Reasoning answered 20 of 24 with a call without a
  system prompt and 24 of 24 with the old or the new one, and Granite 4.0 H
  350M 14 and 17 of 24. Qwen2.5-Coder 7B, the coding model of the 8 GB lists,
  wrote every call as JSON text that Ollama does not run. The terminal and
  model guides now say so.
- **Tests.** A test ties the CPU marker that restart reads to
  `compose.cpu.yml`; the live Open Terminal checks through Open WebUI now also
  cover the system prompt, the `run_command` description and a command's
  output in the same call.

## 2026-11-28 14:55 CET — Fixes for the audit of commit efc1df5, one tool call per command and small models

The author decided how to resolve the problems of the audit of commit efc1df5
in [Problems](../issues/issues.md) in [Development](../specification/development.md),
asked for them to be fixed with the audit's proposals where no decision was
given, and for the three core tasks there. The numbers are those of the
problem list.

- **setup --force (1).** `--force` applies only to parts named on the command
  line; `setup --force` without part names or with `all` is refused and names
  `loaf setup config --force`. A replaced `config.ini` or `models.ini` stays
  beside the new one as `NAME.old`, which replaces an earlier copy and is
  never written through a link. `setup docs --force` still replaces the
  guides as a whole, as decided.
- **restart remembers --cpu (2).** Without `--cpu`, restart serves on CPU when
  the running Ollama serves on CPU, which it reads from the container's
  `NVIDIA_VISIBLE_DEVICES=void` that `compose.cpu.yml` sets; this also covers
  containers of earlier releases. A dry run says so. `loaf run` without
  `--cpu` returns to the GPU.
- **Compose .env (3).** Compose commands pass `--env-file /dev/null`, so a
  project's `.env` no longer overrides settings. `[launcher]
  docker_env_enable = true`, `false` by default as decided, lets Compose read
  it again, and `status` then lists it among the settings files.
- **Docker errors (4).** `restart` without a profile, and `stop PROFILE` with
  the terminal server, report Docker's own message when Docker cannot say
  which services run, with a pointer to `docker version` and the Docker access
  guide, and change nothing, instead of "No serving profile of loaf runs".
- **Smaller items (5).** `restart` and `stop PROFILE` ask Docker what serves
  while holding the project lock and plan there; one `docker compose ps`
  answers for both profiles. Setup and restore create a missing project
  directory only after every check, so a mistyped `--project-dir` changes
  nothing. In the Verify workflow, the installation is its own step and the
  Debian package and wheel checks run after a failed step, while the job still
  fails. The comments in `cleanup.py` name 0.5.0.
- **Architecture.** `architecture.md` now names the shell and `.env`
  overrides, the parts that `--force` applies to, CPU inference on restart,
  the questions to Docker under the lock, the Debian package upgrade, and the
  terminal server's system prompt and command wait.
- **Manual page.** Commands list their usage and the names of their options;
  a new OPTIONS section describes each command option once, before GLOBAL
  OPTIONS. `loaf COMMAND --help` and the manual page share the usage line.
- **One tool call per command.** Open WebUI shows `run_command` and
  `get_process_status` as separate entries, and Open Terminal returns a
  command ID at once unless the call names a wait. `[terminal_server]
  command_wait_seconds`, 120 by default and at most 300, is the wait that the
  terminal server adds to command calls without one, as Open Terminal's own
  `execute_timeout` does; applied by the terminal server, a change reaches
  existing chat containers without replacing them. Merging two entries in
  Open WebUI's chat would need a change of Open WebUI itself.
- **Tool calls of small models.** Research and the Open WebUI v0.13.4 source
  showed that Open WebUI fetches the terminal's system prompt with a 3-second
  limit, which a starting chat container could miss, so the first message of a
  chat lacked it, and that the published `run_command` description named the
  image build host, user `unknown` and a background start. The terminal server
  now answers `/system` itself with short instructions that name the requests
  to act on and the tool for each, and replaces the `run_command` description
  with one that says that it returns output and exit code. Tool names stay,
  because Open WebUI renders the Open Terminal tools by name. A SKILL.md needs
  a `view_skill` call before it helps, so it was not used. The strategy, with
  the model settings an administrator can change, is in
  [terminal-server.md](../terminal-server.md#help-small-models-call-the-tools).
- **Proposals left to the author.** Publishing fewer terminal tools to the
  model, for example without the four search tools that `run_command` covers,
  would follow the studies of tool selection but removes functionality for
  larger models; it is not implemented.

## 2026-11-28 12:22 CET — Audit of commit efc1df5: test isolation and documentation layout

An independent audit of commit efc1df5. The author asked for two test
failures to be fixed, for guides that read without detours, and approved the
documentation layout that the audit proposed in
[Development](../specification/development.md).

- **CI failure.** `test_offline_with_a_connected_terminal_network_notes_the_access`
  enabled the terminal server without a key. Since dry runs refuse a missing
  key, it passed only in a checkout with the Git-ignored
  `config/terminal-server.key`, and failed in the Verify workflow. The test now
  writes its own key into its configuration directory.
- **Activated virtualenv.** In a shell with the checkout's virtualenv
  activated, follow-up commands use the short `loaf` form, so
  `test_restore_inside_a_backup_folder_restores_into_it_or_changes_nothing`
  failed. `tests/__init__.py` removes `VIRTUAL_ENV` like the host's `/etc/loaf`;
  the test of the short form sets it itself.
- **Reading order.** Each guide starts with the task that a reader comes for,
  and rare tasks and reference material come last. `installation.md` covers
  the source checkout, the standalone executable, the Debian package and the
  disconnected installation, with the source sections of `launcher.md` and
  *Run the executable* from `releases.md`. The new `upgrade.md` takes the
  upgrade sections of `launcher.md` and `terminal-server.md` and adds the
  upgrade of a source checkout and of the Debian package. The new
  `integrations.md` takes the host integrations from `installation.md` and
  replaces `tether.md`. `launcher.md` became "Serving and model selection".
  `debian.md` lost the three sections that only pointed elsewhere.
  `transfer.md`, `configuration.md`, `terminal-server.md` and
  `verification.md` put their everyday sections first.
- **Links.** Links that stood between sentences moved to one line at the end of
  their section, in the guides, the README and the architecture; links that
  a sentence needs stayed. The README's development disclosure moved before
  *Support and licensing*, its 17 command links became one link to the command
  reference, and its guide table follows the reading order. The documentation
  map in `AGENTS.md` names the new owners, and older record entries link to
  the current locations.
- **Corrections.** The configuration guide said that the checkout's
  `config.ini` enables the terminal server; it leaves it disabled. Changed
  Modelfiles apply with `loaf restart`. The `clean --full` reference names the
  `docker-project` link of an earlier release instead of a "packaged Docker
  link". Two remarks about direct Compose use, which loaf no longer offers,
  are gone. The `[terminal_server]` paragraph of the configuration guide
  repeated the terminal server guide and became a pointer to it. Examples name
  version 0.5.0, and the wheel cache error names `docs/installation.md`.

## 2026-11-28 11:55 CET — Own deployment files and loaf restart

The author asked whether users need access to the Docker project at all, and
decided that loaf works only with the deployment files of its installation,
without the project-root Compose file either. The author also asked for
`loaf restart`, restarting the profile that serves when none is named.

- **Own deployment files.** Every installation runs Compose with its own
  `loaf/data`: the source checkout's, the standalone executable's runtime, the
  wheel's or the Debian package's. A project holds only settings and data: a
  source checkout is one, and elsewhere the settings in the configuration
  directory make one; other directories get a pointer to `loaf setup`. A
  `compose.yml` in the project, a checkout of another release and a
  `docker-project` link no longer change the files, so the warning for mixed
  releases and the terminal check for custom Compose projects are gone.
- **No docker-project link.** The `link-docker-project` part and
  `--link-docker-project` explain that loaf needs no link and how to reach the
  containers. `clean --full` still removes a link of an earlier release. The
  guides reach containers by their fixed names with `docker logs` and
  `docker exec`, and exported guides link deployment files to the release in
  the repository. The release handoff test cleans up with `loaf docker rm all`;
  the Verify workflow checks the packaged files after `loaf setup`.
- **loaf restart.** `loaf restart PROFILE` is `loaf stop PROFILE` followed by
  `loaf run PROFILE` in one plan under one lock, so every service of the
  profile starts with a new container. The terminal server follows the
  `stop PROFILE` rule. Without a profile, restart asks Compose which profile
  serves and refuses when none or both do, and in a dry run. It takes the
  options of `run`, and completion offers the profiles.
- **Tests.** The Docker stop tests run the packaged downloader in their own
  namespace instead of a custom Compose file, and the fixtures that used a
  project-root `compose.yml` as a project marker use settings.

## 2026-11-28 11:35 CET — Fixes for the audit of commit c223ab7

The author decided how to resolve the problems of the audit of commit c223ab7
in [Problems](../issues/issues.md) in [Development](../specification/development.md)
and asked for them to be fixed, with the audit's proposals where no decision
was given. The numbers are those of the problem list; both lists are cleared.

- **Setup parts (1).** `loaf setup [PART ...]` selects parts like the types of
  `loaf backup`: `docker-deps`, `venv`, `toolkit`, `config`, `docs`,
  `link-docker-project`, `terminal-server-key`, `create-file-repository` and,
  alone, `tests`. `all`, the default, is `venv`, `toolkit` and `config` in a
  source checkout and `config` and `docs` elsewhere; the others run only when
  named. The four former setup options name their part. A part keeps existing
  settings, guides, a key, a link to another release or a test repository and
  names `--force`, which replaces them. `--force` also replaces `--yes` in
  `clean --full` and `docker rm`; `--yes` names it. A custom `docker-project`
  path stays even with `--force`.
- **Guides (1, 8).** `docs` refuses a source checkout, which has its own
  guides, so setup by a standalone executable no longer replaces them; another
  release's exported guides stay until `--force`. Restoring `source` over
  exported guides replaces them with the checkout's `docs/` as a whole, so no
  exported file stays behind untracked.
- **No default link.** Since plain setup creates no `docker-project` link, a
  project with `config/config.ini`, or the `--config-dir` one, uses the
  running loaf's deployment files. Restore creates the default settings in a
  project without them instead of linking. `loaf clean` recognizes such a
  project. Exported guides still link into `docker-project/`, which
  `setup link-docker-project` creates.
- **Backup hashes (2).** `backup` and `backup --verify` end with the SHA-256
  of the archive and the launcher in `sha256sum` format and say that
  `loaf.json` reveals damage, not deliberate changes. The archive's hash is
  computed while it is written or read, without another pass.
  [transfer.md](../transfer.md#check-a-copied-backup) describes the check.
- **Terminal server (3, 6).** The checkout's `config/config.ini` leaves the
  terminal server disabled; `network = connected` stays and has no effect
  until it is enabled. `status` warns about Docker Engine 26 and 27's legacy
  bridge isolation only for an enabled terminal server. The terminal server
  restarts with Docker unless loaf stopped it, like Ollama and Open WebUI.
- **Dry runs and hints (4, 5).** `run --dry-run` refuses a missing terminal
  key and APT files like a real run. The missing-key error names
  `setup terminal-server-key` with `--config-dir`. Follow-up commands use
  `./loaf` in a checkout whose `./loaf` links to its virtualenv and `loaf` in
  an activated virtualenv. Source setup ends with the command that activates
  the virtualenv.
- **Mixed releases (7).** When a checkout of another release supplies the
  Compose file, loaf warns that it supplies the overrides and terminal
  scripts itself.
- **Smaller items (8).** `status` names `loaf build` and `loaf restore images`
  for a missing image. The generated systemd unit's description is "Local AI
  Ferry offline deployment"; the guide names its file `local-ai-ferry.service`.
  `docker-deps` works on Debian 12 and 13, as `DOCKER_PACKAGES` holds both
  suites; the README says so. The verification guide names the Verify
  workflow's Python 3.11 and Debian package jobs. The backup resume hint and
  the pinned GitHub source archive stay as they are.
- **GPU test space.** The question was what the GPU transfer test keeps in
  `/tmp`: its Compose project, where backup stages the uncompressed 2.8 GB
  model store beside its compressed archive and restore stages the store
  again, about 6 GB at the peak. Less data would need a second, smaller model
  for that test, or a backup without staging, which the manifest-first format
  rules out. The test projects now live in `.test-artifacts/` on disk, which
  `loaf clean` removes.

## 2026-11-28 04:15 CET — loaf run, profile stops and compressed documentation

The author asked for the core task in [Development](../specification/development.md),
for documentation that states each fact once and matches the current
behavior, and for a shorter `AGENTS.md` with an unchanged development style.

- **loaf run.** `loaf run offline` and `loaf run online` replace the
  top-level `offline` and `online` commands; the old names fail with a
  pointer to the new one. Starting one profile still stops the other. The
  systemd units, the follow-up hints, completion and the build checks use the
  new form.
- **loaf stop PROFILE.** `loaf stop offline` or `loaf stop online` stops and
  removes only that profile's Ollama and WebUI. The terminal server serves
  both profiles, so it stops with them only when Compose reports no running
  container of the other profile; a dry run cannot ask Docker and says so.
  Without a profile, `stop` stops every service as before.
- **Documentation.** The guides use `loaf run`. The installation, Debian,
  release and terminal guides link to the restore flow in
  [Debian restore](../transfer.md#debian-restore) instead of repeating it, and
  the README links to the model guide instead of repeating its tables.
  `docs/instructions/architecture.md` now matches the implementation: the
  release wheel and package carry the executable, backup folders without
  `SHA256SUMS`, model transfer without a staging copy, chat containers at
  stable runtime paths, the explicit key step, and a link to the command
  reference in place of its command table. The implemented decisions and the
  core task left `development.md`; `issues.md` keeps only the README badges.
- **AGENTS.md.** The development style stays word for word. The rest became
  one list of working rules, with the rule to read `cli.py` only in parts and
  the rule to explain each behavior in one place, and a shorter map that names
  the owner of each topic. `CLAUDE.md` imports `AGENTS.md`.
