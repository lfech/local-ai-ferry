# Development record

[Project overview](../../README.md) · [Development backlog](../specification/todo.md) ·
[Verification record](verification.md)

Git milestones use commit timestamps. Working-tree milestones use the
associated verification time where it was recorded.
Earlier entries use the current names for commands, paths and artifacts.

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

## 2026-11-28 04:00 CET — Fixes for the audit of commit 7263cf5

The author decided how to resolve the problems in
[Problems](../issues/issues.md) in [Development](../specification/development.md)
and asked for them to be fixed, with the audit's proposals where no decision
was given. The numbers are those of the problem list.

- **Backup folders (1).** The setup bug still existed in the current code:
  `is_bundle()` took any folder with `loaf` and `SHA256SUMS`, such as a
  release download, for a backup folder. A backup folder is now a `loaf` and
  one `*.tar.gz` whose first member is `loaf.json`; the check decompresses only
  the first tar header. Backups no longer write `SHA256SUMS`. `loaf.json`
  records the launcher's size and SHA-256, and verify and restore check every
  member against `loaf.json` alone; another launcher only gets a warning. A
  folder from before 0.5.0 keeps working, and its `SHA256SUMS` moves with it.
  A truncated archive reports that it is truncated or damaged.
- **Documentation (2).** [cli-help.md](../cli-help.md) is the one place for
  command and option behavior: it took over `cli.md`, the command tables of
  the README, and the stop, docker, status, clean, completion and option
  details of the launcher guide, which link there now. The removed
  `link-docker-project` command became `setup --link-docker-project` in the
  guides and in the Verify workflow, and `--test-local-repository` became
  `--create-file-repository`. Each `setup` option does only its own step.
- **Sign-ins (3).** Compose sets Open WebUI's `WEBUI_SECRET_KEY_FILE` to
  `/app/backend/data/.webui_secret_key`, so the key that signs sessions lives
  in the WebUI volume and moves with `webui`. Outside the volume, Open WebUI
  writes only Python bytecode, so nothing else moved.
- **Restore (4, 6).** An alias restores the types of its group that the
  archive contains; named types must exist. Docker preconditions that need
  only `loaf.json` run before the archive is read: helper image, unused and
  empty target volumes, the WebUI image for removing the terminal connection
  and the model volume's consumers.
- **Executable (5).** The release wheel and the Debian package carry the
  standalone executable as `loaf/data/standalone/loaf`, which backups from
  them include. `loaf package debian` runs `build-release.sh --debian-only`.
  A backup dry run checks for the executable. The build leaves out the
  static interpreter's second libpython copy, Tcl/Tk, IDLE, turtle, terminfo,
  headers and `ensurepip`, and compresses with gzip level 9: 39.7 MB became
  22.5 MB. [releases.md](../releases.md#executable-size) records the plan, with
  xz and the removal of pip as rejected steps. A lintian override covers the
  self-extracting script.
- **Terminal key (7).** Only `setup --terminal-server-key` creates the key;
  in a backup folder it takes the backup's key. Restore brings the key of the
  `terminal` type, suggests `setup --terminal-server-key` when it is missing,
  and names the remedy for a different existing key.
- **Toolkit (9).** Missing NVIDIA toolkit packages no longer fail a backup.
  It warns that GPU inference needs the toolkit and names the caching command
  for the source checkout, the standalone executable and the Debian package.
- **Setup files (12, 15).** Setup creates `config.ini` with commented
  defaults and a copy of the model list in effect in the selected
  configuration directory, also with `--config-dir`, and never replaces a file.
- **Smaller fixes (8, 10, 11, 13, 14, 17).** `clean --full` ignores the
  checked downloads in `install-cache/python/` when it looks for backups. The
  Docker test uses `--no-remove-containers`. The "holds data" error no longer
  suggests `--namespace`. `integration systemd --cpu` writes a CPU unit. The
  follow-up commands keep `--cpu` after a CPU replay, name `--namespace` only
  when the settings select another one, and backup names the command that
  resumes serving. `status` names `loaf download` for a missing model volume.
- **Chat containers (16).** The audit's proposal, a revision from contents
  only, would leave stopped containers with stale or missing bind sources.
  The launcher now copies the runner and helper files to
  `.loaf-terminal-runtime/` in the project, and the revision covers the mount
  paths but not the contents. A new release or a replaced APT source file
  reaches a chat on its next start without replacing its container.
- **Models (18).** Backup streams the store with `tar`, manifests and
  Modelfiles before blobs, without the copy into an anonymous volume. Restore
  unpacks into a scratch directory in the model volume and renames new blobs
  into place; `--delete` removes blobs that the archive lacks.
- **Left open.** The core task `loaf run [offline|online]` in
  [Development](../specification/development.md) is not part of this change.
  `docs/instructions/architecture.md` still describes the earlier setup key,
  `SHA256SUMS`, model staging and runtime mounts; it only got link targets
  updated. The problem and decision lists stay for the author to clear.

## 2026-11-27 23:25 CET — Repository-root links in the documentation checks

The author asked for `test_fences_and_local_links` to accept the
repository-root links that [Problems](../issues/issues.md) uses.

- **Link checks.** A link that starts with `/` resolves from the repository
  root, as GitHub resolves it; other links stay relative to their file. A
  `#L12` or `#L12-L20` fragment must name lines that exist in the target.
  Heading fragments of Markdown targets are checked as before. The README
  index check accepts both forms of a guide link.
- **Bundled guides.** `loaf docs` and the guides that setup exports rewrite a
  repository-root link like a relative one, so such a link in a bundled guide
  points into the exported `docs/` or the release instead of a path with a
  double slash.

## 2026-11-27 22:30 CET — Fixes for the audit of commit 0c47cf0

The author decided how to resolve the 23 audit problems in
[Problems](../issues/issues.md) and asked for the remaining ones to be
fixed as proposed. The decisions are implemented, and the decision list in
[Development](../specification/development.md) is cleared.

- **Backups that restore (1, 9, 13).** Links in `config/` stay links. Backup
  refuses a link that is absolute, leaves `config/` or names no archived
  configuration file, and a `source` link that leaves the checkout. Restore
  and `backup --verify` now run the same content checks on each member while
  it is read once: paths and links, model manifests and blobs, volume
  payloads, image tags and the key. Verify needs no temporary copy, so `/tmp`
  no longer limits it. For a ~100 GB archive, verify already decompressed and
  hashed every byte in one sequential pass; parsing the tar headers on that
  stream adds little. Memory stays at the copy buffer plus a small-file cache
  capped at 256 MiB, which holds the manifests that `docker image save` and
  the model store write after the blobs they name. This was reasoned, not
  measured. Dry runs report a missing backup, missing types and a missing
  checkout like real runs.
- **Checks before changes (2, 16).** Restore checks each existing target
  volume before the first change: unused, empty, and for the user volume its
  labels, driver and options. Errors name the real volume. Restored settings
  change single lines, so comments stay.
- **Terminal in backups (3, 14).** `include_in_backup` defaults to `true`,
  and backups without types include `terminal` only with the terminal server
  enabled. `--no-terminal-server` leaves out the image and the `terminal`
  type and records `skip_terminal_server` in `loaf.json`. Restoring such a
  backup sets `enabled = false` and removes loaf's `loaf-terminal` entry from
  Open WebUI's `terminal_server.connections` config row; an emptied row is
  deleted so that a later enable seeds the preset again. Open WebUI v0.13.4
  keeps one config row per key and seeds only missing rows.
  [models/config.py](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/models/config.py)
- **Namespaces (14).** `--namespace NAME` replaces `--version` and selects
  `loaf-NAME`; `[launcher] namespace` replaces `[launcher] version`, and
  Compose receives `LOAF_NAMESPACE` with the name. An old `version` line fails
  with a pointer to the new name; restore renames it in archived settings.
  The manifest keeps its `deployment` key.
- **CLI (10, 11, 12).** `--wait-timeout 0` omits Compose's timeout, which then
  waits without a limit; negative values fail when parsing. Compose 2.26.1
  adds a deadline only for positive values.
  [start.go](https://github.com/docker/compose/blob/v2.26.1/pkg/compose/start.go)
  `offline` refuses `--models-file`. `stop` keeps only
  `--no-remove-containers`; `-n` and `--remove-containers` are gone. Option
  names are no longer abbreviated, so `--all` cannot select `--allow-root`;
  this goes beyond the decisions and is flagged for the author.
- **Setup and restore (6, 7, 8).** Source setup as root refuses a checkout
  that another user owns unless `--allow-root` is given, and names the
  `sudo rm -rf` for a `.venv` owned by another user. Restore links the
  packaged Docker project into a project without a Compose file and suggests
  `setup` when the terminal key is missing. A wheel-installed loaf outside a
  checkout runs standalone setup.
- **Terminal workspaces (4, 19).** Before counting processes in an idle
  container, the provisioner closes the account's shells through Open
  Terminal 0.17.20's `/api/terminals`, which lists them per `X-User-Id` and
  `X-Session-Id`. Without a lease no stream is attached, so they are
  disconnected. `loaf offline` prints a note for `network = connected`.
- **Other fixes.** `scripts/build-release.sh` caches its checked Python
  downloads in `install-cache/python/`, which `installers` carries (5).
  `loaf docker ps` classifies by `loaf.terminal.*` labels first (15). The
  systemd units require Docker and allow `TimeoutStopSec=90` (17).
  `clean --full` asks before removing `install-cache/`; `--yes` skips the
  question (18). The Continue YAML uses Continue's default roles, a
  commented `capabilities` line and a header on what to check (20).
  [Continue reference](https://docs.continue.dev/reference) The Docker archive
  test passes `volumes=` (21). The model examples are packaged through
  `data/config/model-examples`, the duplicate `model.6gb.ini` is gone, and the
  guides match the files (22). The working `config.ini` gained `webui_access`
  (23); the badges are left to the author.

## 2026-11-27 17:41 CET — Open WebUI starts with the terminal connection

The author asked for Open WebUI to start with the correct terminal server
settings, in a way Open WebUI supports.
[Enable and connect](../terminal-server.md#enable-and-connect)

- **Supported setting.** Open WebUI v0.13.4 seeds `terminal_server.connections`
  from `TERMINAL_SERVER_CONNECTIONS` on every start, for databases without
  that key, and never overwrites a stored value. Its main branch reads
  `MACHINE_CONNECTIONS` with the old name as a fallback.
- **Key handling.** `compose.terminal-webui.yml`, which loaf adds while the
  terminal server is enabled, mounts the bearer key secret in both WebUI
  services. The WebUI image's new `start-webui.py` builds the connection from
  it and runs Open WebUI's own `bash start.sh`. The key stays out of the
  container configuration. Without the secret, or with
  `TERMINAL_SERVER_CONNECTIONS` already set, nothing changes.
- **Access.** `[terminal_server] webui_access` is `admins` by default, which
  matches Open WebUI's admin-only treatment of a connection without grants.
  `users` adds Open WebUI's read grant for every account.
- **Limits.** Open WebUI stores an empty list on its first start, so a WebUI
  that first ran without the terminal server keeps needing the connection
  added in its admin settings. A key rotation still needs a manual update.
  Direct Compose use gets no preset.

## 2026-11-27 17:27 CET — Bash completion for local and system setups

The author asked for Bash completion that is easy to set up and to remove,
for both the local setup and the Debian package's system setup.
[Bash completion](../launcher.md#bash-completion)

- **Script.** The new `completion` module generates the script from the
  command tables: commands, the `integration`, `docker` and `completion`
  subcommands, archive and resource types, guide names and each command's
  options. Option values complete as directories or files, and both
  `--name value` and `--name=value` are skipped. Completion runs in Bash
  alone, without starting `loaf`.
- **Local setup.** `loaf completion install` writes the script for the
  current user to bash-completion's per-user directory, honoring
  `XDG_DATA_HOME` and `BASH_COMPLETION_USER_DIR`. bash-completion loads it on
  first use, so `~/.bashrc` stays unchanged. `loaf completion remove`
  deletes it. Both refuse a file whose first line does not mark it as
  loaf's. `loaf completion print` writes the script to standard output.
- **System setup.** The Debian package installs the script as
  `/usr/share/bash-completion/completions/loaf`, so dpkg adds and removes it.
  With the package, `install` reports the system script and writes nothing.

## 2026-11-27 17:17 CET — Compose progress without duplicated lines

- The author saw `[+] Running 6/6` repeat during `loaf online`. Every 10
  seconds, the readiness wait printed an elapsed-time line into Compose's
  terminal display. Compose redraws that display by moving the cursor up,
  so each extra line duplicated it. On a terminal, the wait now prints
  nothing, because Compose shows each service's elapsed time itself. Logs
  and other non-terminal output keep the 10-second line.
  [Launcher options](../launcher.md#options)

## 2026-11-27 17:05 CET — Terminal review and natural apt in chat containers

The author asked for a review of the terminal server against the selected
design and for `apt` that works as naturally as possible.
[Install packages in a chat](../terminal-server.md#install-packages-in-a-chat)

- **Review.** The code matches the requirements. A chat's container and
  bridge are removed by the next cleanup pass after WebUI deletes the chat,
  and a temporary chat's container after `idle_seconds` and at shutdown.
  `/home/user` is the account's subpath of the one user volume.
  `/home/chat` has no mount and lives in the container's writable layer. The
  provisioner lists both folders first in Open WebUI's Working Directory
  menu, and a chat starts in `/home/chat`.
- **Runtime APT source.** With `apt_source_file` set, chat containers hide the
  image's own sources behind an empty file, as an image build with the
  setting does. Before, an image built without the setting kept
  `deb.debian.org`. In isolated mode, every `apt-get update` then warned
  three times about unreachable sources. The hidden paths are part of the
  container revision, so a change replaces the containers.
- **APT defaults in the image.** `APT::Get::Assume-Yes` and `Dpkg::Use-Pty "0"`
  let `apt install PACKAGE` proceed in model commands, which run without a
  terminal and aborted at the confirmation, and keep dpkg progress out of
  the output.
- **Model instructions.** The author asked for short, agent-style guidance
  that names `run_command`. The provisioner appends it to the description of
  Open Terminal's `run_command`, the operation behind `/execute`: run commands
  instead of describing them, root in the chat's Debian container, `apt
  update` before `apt install`, the lifetimes of `/home/chat` and
  `/home/user`, and answers based on the output. Without outbound access or
  a local repository, the apt sentence says that no package source is
  reachable.
- **Network setting.** As the author's task in the development backlog
  asked, `[terminal_server] network = outbound` is now `network = connected`.
  The shared bridge is `NAMESPACE-terminal-connected` with the label
  `loaf.terminal.connected`. A configuration that still says `outbound` fails
  validation with `expected isolated or connected`. The working
  `config/config.ini` uses `connected`.

## 2026-11-27 16:50 CET — loaf Docker names, loaf docker ps and rm, labeled volumes

The author decided that every Docker resource name starts with `loaf`, that
`loaf docker` works on the selected deployment, and that loaf suppresses the
Compose warning about volumes it did not create.
[Docker resources](../cli-help.md#docker)

- **Names.** The deployment namespace is the Compose project `loaf`, or
  `loaf-VERSION`, replacing `local-inference` and `VERSION-local-inference`.
  Images are `loaf/NAME`, tagged `latest` or the version, instead of
  `local/NAME`. The volumes are `NAMESPACE-ollama` and `NAMESPACE-open-webui`;
  the default deployment used `ollama` and `open-webui`. The provisioner names
  its resources `NAMESPACE-terminal-KEY`, `NAMESPACE-terminal-users` and
  `NAMESPACE-terminal-outbound` with the labels `loaf.terminal.project` and
  `loaf.terminal.workspace`. These replace `loaf-tools-HASH-` and
  `loaf.tool-server.*`. Compose receives `LOAF_VERSION` in place of
  `LOAF_NAMESPACE`, and `latest` is refused as a version.
- **Backups.** Versioned backup folders are `YYYYMMDD-HHMM_VERSION_local-ai-ferry`.
  The default folder name is unchanged. The archive format stays 3, so a
  0.4.0 backup restores its volume types into the new volumes. Its images
  keep the old tags; restore refuses them and names the tags.
- **Upgrade.** Docker cannot rename volumes or images. The launcher guide
  describes the move with the old release's backup, the new restore, image
  tags for offline hosts and the removal of the old resources.
  [Upgrade](../upgrade.md#upgrade-from-the-local-inference-names)
- **`loaf docker ps` and `loaf docker rm`.** The new `resources` module finds
  Compose containers and networks by project label, the provisioner's
  resources by label and name prefix, and volumes and images by exact name.
  `ps` prints aligned tables. `rm` takes `all`, `containers`, `images`,
  `volumes` or `networks`. It lists the resources and asks for confirmation;
  without a terminal it requires `--yes`. Under the project lock, it refuses
  networks, volumes and images while containers remain. It then stops
  running Compose services, lists each type again and removes containers,
  networks, volumes and images in that order. `--dry-run` needs no Docker.
  The manual page now lists the `docker` and `integration` subcommands.
- **Compose volume warning.** Backup of `webui` and restore of `models` and
  `webui` create missing volumes with `com.docker.compose.project` and
  `com.docker.compose.volume`. Compose 2.26.1 and the current main branch
  warn only when the project label is absent or names another project, and
  neither recreates a volume because of labels.
- **Old names removed.** The retired-variable test checks `LOAF_NAMESPACE`
  instead of `OWO_*`. Tests no longer create a `tool-server.key` or check for a
  `tool-server` alias. The verification record no longer mentions `owo`. The
  README storage table places `/home/chat` in the chat's container.

## 2026-11-27 13:37 CET — One terminal container per chat with root, apt and a shared user volume

The author's decisions D1 to D5 replace the terminal design.
[Selected design](../terminal-server.md#selected-design)

- **Containers.** Each chat gets one container, and each account one for
  drafts. The account's requests and the model's tools reach the same
  container, and the provisioner publishes Open Terminal's tools at their
  own paths. Removed: the agent runner, the `/agent/` schema, the
  interception of APT commands, the package tools, the per-chat package
  images and the image's `apt` guard.
- **D1, storage.** One volume per deployment holds every account's
  `/home/user` folder. A container mounts only its account's folder as a
  volume subpath. Docker refuses a missing subpath, so a short-lived
  container creates it on the account's first use. `/home/chat` lives in the
  container with its installed packages. `HOME` stays `/home/user`, and a
  chat starts in `/home/chat`.
- **Container lifecycle.**
  - An idle container stops and gives up its bridge; the next request
    reconnects and starts it again.
  - A deleted chat loses its container.
  - Temporary chats lose theirs when idle and at provisioner start and
    shutdown.
  - A container records its runtime mounts, local repository and network
    setting, and a change replaces it.
- **D2, root.** Commands run as root with the capabilities that `apt`,
  `dpkg` and `sudo` need, `no-new-privileges` and a writable root
  filesystem. The image adds `sudo` and keeps `DEBIAN_FRONTEND` through it.
  The author plans a command allowlist and a non-root user later.
- **D3, network.** `[terminal_server] network` selects the access:
  - `isolated`, the default, keeps a container on its internal bridge;
  - `outbound` adds a shared bridge with outbound access and
    inter-container traffic disabled.

  A local `apt_repository_dir` is mounted read-only in every container.
- **D4, backup.** The `chats` type becomes `terminal`: the user volume and
  the bearer key, without chat folders or packages. The archive format is 3,
  and `backup_version_min` accepts only 3.
- **D5, no migration.** Earlier account volumes, chat volumes and chat
  images are ignored; the upgrade note lists them.
- **Fixes found while testing with Docker:**
  - The `local` log driver refuses `max-file=1` with compression, which
    broke the folder helper.
  - The provisioner now logs a Docker error's request and status.
- **Open.** `outbound` gives chat containers every address the Docker host
  reaches, including its published ports. A proxy limited to the mirror
  hosts was proposed but not built.

## 2026-11-27 12:48 CET — System restores share settings with the group; the key keeps its own rule

- Resolves the open point of the previous entry. In the system deployment,
  restored settings get mode 0640 and the group of `/etc/loaf`, and
  installers get the group of `/var/lib/loaf`, the `docker` group from the
  package's postinst. Missing directories are created 0750 with that group.
  The group comes from the deployment directory, not from setgid
  inheritance, so this also works with an older package's 0750
  `/etc/loaf`. Outside the system deployment, restored files stay
  owner-only.
- The terminal key never takes its mode from the directory. One helper,
  `setup.protect_terminal_key`, serves setup and restore. The key stays
  owner-only in projects. In the system deployment it gets `root:docker`
  0640, because the group's members run Compose, which reads it. Before,
  a system restore wrote it owner-only.
- Restoring `config` into the system deployment keeps `[terminal_server]
  secret_file` at the system key path. Before, a portable `config.ini`
  without that line moved the key to `/var/lib/loaf/config/`.
- A restored settings file at the key's path is refused for every restore;
  before, only restores with `chats` refused it.

## 2026-11-27 12:00 CET — Next-step hints for backup folders and a `--system` hint

- The author decided that loaf never selects the system deployment by
  itself. With the loaf Debian package installed (`/var/lib/loaf` exists),
  setup and restore in a backup folder still make it the project. They then
  print `sudo <launcher> --system restore --archive <moved backup>`.
- `./loaf` without a command, or any command other than setup and restore,
  in a backup folder prints the typical steps (setup, restore, offline), the
  alternative of running the backup's launcher from a new project
  directory, and `./loaf docs` with `./loaf docs transfer`. It exits with 2.
- Setup from a backup ends with `Next:` and the restore command, followed by
  the docs hint. Every restore ends with `Next:` and the offline command.
  Inside the project they use the short `./loaf` form and name `--namespace`
  only when the project's settings would select another one. In the system
  deployment the follow-up uses `--system` instead of
  `--project-dir /var/lib/loaf`.
- Fixed a regression from the previous entry: after setup in the folder of a
  versioned backup, a plain `./loaf restore` misses the moved backup,
  because the default settings select unversioned backups. Setup's hint adds
  `--archive` in that case. When restore finds no backup, it names one of
  another deployment version to select with `--archive`.
- Open, found while writing the hint: restoring `config` into the system
  deployment writes `/etc/loaf` files with mode 0600. As root this hides
  `config.ini` from the `docker` group, and without root the write fails,
  because `/etc/loaf` is `root:docker` 0750.

## 2026-11-27 11:12 CET — A backup folder becomes the project, and source restores overwrite

- The author dropped the home project `~/.local-ai-ferry`. loaf uses the
  current directory or `--project-dir`.
- Setup and restore run in a backup folder make it the project. They move
  the archive, its launcher and `SHA256SUMS` unchanged to
  `backup/<archive name>/` and copy the launcher back to the root, all
  under the project lock and before the first other change. The archive
  name keeps the dated folder name, so later restores find the backup even
  in a renamed folder. A failed move puts the files back. Read-only media
  end in an error that suggests copying the folder or running its launcher
  from the project directory. Other commands refuse a backup folder.
  [Debian restore](../transfer.md#debian-restore)
- `source` restores write archived files and links over existing ones and
  keep files that the archive lacks. Directories merge. A file where the
  archive has a directory, or the reverse, stops the restore before any
  change, so nothing is written through links. Publishing moves replaced
  files aside and puts them back on failure.
- Open: whether the backup's launcher should select the system deployment
  when the loaf Debian package is installed. The release handoff installs the
  package and then restores with the backup's launcher into a project, so
  that check depends on the decision.

## 2026-11-27 10:05 CET — `loaf package` builds the executable and the Debian package

- `loaf package binary debian` replaces `loaf binary`, without an alias.
  `loaf build` still builds the deployment images. The author chose
  `package` over `export`, which already names the Modelfile refresh of
  `backup --export` and suggests a deployment transfer. The architecture
  command table follows. [Local builds](../releases.md#build-and-check-locally)
- `binary` builds `dist/loaf` and `dist/LICENSE.txt` with
  `scripts/build-release.sh --binary-only`, as before. `debian` checks for
  `dpkg-deb`, builds or reuses the launcher wheel in `install-cache/wheels/`
  the way `loaf setup` does, and runs `scripts/build-deb.sh` into `dist/`.
- Name one or both targets. They run in the given order under the project
  lock, and the first failure stops the command. `--dry-run` previews them.
  Source checkout backups still build `dist/loaf` themselves.

## 2026-11-26 20:45 CET — Display names replace long model names, and review findings

- `loaf download` now removes the long `hf.co/...` name after creating an
  entry's `name`, unless another entry selects the same source without a
  name. WebUI lists such a model once, under its readable name.
  `backup --export` exports the selected names; run download after adding a
  `name` to a cached model. [Model selection](../launcher.md#select-models)
- Open points from the code review of the uncommitted changes, ordered by
  impact: `restore volumes` must expand `chats` only when the archive holds
  it; damaged archives and an unusable project directory must end in an
  error message; restore must check volume emptiness and labels before its
  first change; `--archive` on the archive inside a backup folder must still
  check `SHA256SUMS`; the test APT repository's source file is runtime-only
  and breaks `loaf build` when set as `apt_source_file`; `source` alone omits
  tracked `config/` files. Minor: the published tool list should use the
  same check as routing, the account's process history is capped at 64, and
  the shell's `apt` guard misses option values such as `-o Key=Value`.

## 2026-11-26 19:15 CET — Typed backup archives, an unchanged backup folder and a test APT repository

- Archive format 2: the `.tar.gz` begins with `loaf.json`, which lists the
  format, the deployment version and one item per type with each member's
  path, size and SHA-256 hash. loaf reads it before any payload. The types
  are `source`, `config`, `installers`, `images`, `models`, `webui` and
  `chats`; `project` and `volumes` remain as aliases. `chats` holds each
  account's `/home/user`, each saved chat's `/home/chat`, the saved chats'
  package images and the bearer key, and implies `webui`.
  [Archive types](../transfer.md#select-archive-types)
- The model archive format, `export`, `import` and `--models-only` are gone:
  `loaf backup models` and `loaf restore models [--delete]` replace them.
  `source`, `installers` and `models` restore into another deployment
  version. `setup --all` is gone; `loaf restore` recovers a source checkout.
- A backup folder now holds `loaf`, the archive and `SHA256SUMS`, which
  replaces `backup.json` and `sha256.json`. loaf never changes it: inside one,
  setup and restore use `~/.local-ai-ferry`, and a backup folder is refused as
  `--project-dir`. Standalone setup copies the launcher into the project. The
  in-place layout with `backup/` and `dist/loaf` is gone.
  [Debian restore](../transfer.md#debian-restore)
- Breaking change before 1.0.0: restore refuses archives from earlier
  releases; their own launcher restores them. `[transfer] backup_version_min`
  names the oldest accepted format, currently 2.
- `loaf setup --test-local-repository` downloads three tools, chosen at
  random from 13 Debian command-line tools, with the dependencies that the
  terminal image lacks into `apt-test-repository/`. It writes a trusted
  `file:` source and prints the tools and settings.
  [Chat packages](../terminal-server.md#install-packages-in-a-chat)
- Decided against a fully transparent `apt` in the terminal shell: the
  runner cannot reach the provisioner by design, and an image change
  restarts the runner during the user's command. The guard stays.
- Open points: every backup, including `models` alone, needs the standalone
  launcher, and a source checkout builds it first. Backup hashes each staged
  member in an extra read before compression. The `release_handoff.py`
  flow was not rerun.

## 2026-11-26 18:40 CET — Read-only user folder for models and chat package changes through APT

- Each chat workspace now has up to two runners from the same image that
  share its folders. The user runner serves the interface and can write
  `/home/user`. The agent runner serves model tool calls, mounts `/home/user`
  read-only and has `/home/chat` as its home. The provisioner publishes the
  model tools below `/agent/` in its tool schema and routes by path. Commands
  started from the interface run in the user runner, and process views follow
  each command. The tool for typing into the account's shell is no longer
  offered. `max_workspaces` counts workspaces, not runners.
  [Folder access](../terminal-server.md#use-the-terminal-from-a-model)
- The working directory selected in the interface applies to both runners.
  A new chat starts in `/home/chat`. Temporary chats use a shared volume,
  removed after `idle_seconds` without a runner and at shutdown, instead of a
  per-runner temporary filesystem.
- Chat packages form a list recorded in the chat image's labels. The model
  changes it with `install_chat_packages`, the new `remove_chat_packages`, or
  a plain `apt`/`apt-get` install, remove or purge command, which the
  provisioner handles instead of the runner. Every change rebuilds the chat
  image from the shared image. Only packages installed for the chat can be
  removed. The image's `apt` and `apt-get` refuse changes in the shell and
  explain this route. [Chat packages](../terminal-server.md#install-packages-in-a-chat)
- Probable cause of the reported failure with a local repository: the
  working `config/config.ini` leaves `apt_source_file` blank, which disables
  package changes. The guide now shows `[trusted=yes]` for an unsigned
  `file:` repository, and the launcher refuses an `apt_repository_dir`
  without an APT index. The failure itself was not reproduced.
- Approved changes to the [architecture](../specification/architecture.md):
  the agent runner, the read-only user folder and package lists.
- Open points: run `loaf build` so the image contains the shell's `apt`
  guard; earlier images still work through the runtime scripts. Chat images
  from earlier releases lack a package list and are rebuilt with only the
  next change's packages.

## 2026-11-26 12:05 CET — Three installation channels, settings layers and the Debian package

- Upgrades: a `docker-project` link to another loaf release no longer
  supplies Compose files. The launcher uses its own deployment files, and
  `setup` and `link-docker-project` update such links in place. Added
  `loaf version`. [Upgrade the standalone executable](../upgrade.md#upgrade-the-standalone-executable)
- Settings layers: packaged defaults, then `/etc/loaf`, then the project's
  `config/config.ini`. Only a project can move or skip the system layer
  with `[launcher] system_config`. The model list comes from the highest
  layer with `models.ini`. `status` lists the settings files. `setup` and
  `status` warn when a project and the system deployment share a Docker
  namespace. Standalone setup writes a commented `config.ini` and no
  longer copies `models.ini`. [Settings layers](../configuration.md#project-configuration)
- System deployment: `--system` selects `/etc/loaf` and `/var/lib/loaf`,
  and the Debian package selects it by default. A setgid project directory
  shares its lock with the directory's group. The system terminal key is
  readable by root and the `docker` group.
- Guides: every channel bundles the README, guides, architecture and
  examples. `loaf docs` lists and prints them, and `loaf docs loaf.1`
  prints the generated manual page. Standalone setup exports them to a
  stamped `docs/` with links into `docker-project/` or to the release.
  [Bundled guides](../cli-help.md#docs)
- Debian package: `scripts/build-deb.sh` turns the wheel into
  `loaf_<version>_all.deb` for Debian 12 and 13, with a conffile in
  `/etc/loaf`, maintainer scripts, a disabled `loaf.service`, the manual
  page and DEP-5 copyright. The release jobs build, check and attach it,
  and the disconnected handoff installs it. [Debian package](../installation.md#debian-package)
- Backups: `project` now holds settings, Modelfiles and installer caches
  for every channel. A checkout's Git history and working files form the
  new `source` component, which only `setup --all` applies. Backups no
  longer carry `.venv`. Checkout backups made before this change have no
  `source` payload and cannot be used with `setup --all` of this version.
  [Component selection](../transfer.md#select-archive-types)
- A checkout's setup links `./loaf` to `.venv/bin/loaf`, and the guides use
  `./loaf` throughout. The Verify workflow adds Python 3.11 and the Debian
  package tests.
- Open points: Debian's own NVIDIA drivers, 535 in Debian 12 and 550 in
  Debian 13, are too old for the default CUDA 13 build. Debian 12 needs
  Docker's repository. The package's `Maintainer` field uses a placeholder
  until `LOAF_DEB_MAINTAINER` is set for releases.

## 2026-11-26 10:47 CET — Test packages through setup

- Added `loaf setup tests`. It caches `aiohttp`, `yarl`, `httpx` and Open
  Terminal, pinned to the terminal image in `tests/requirements.txt`, together
  with their requirements as wheels in `install-cache/wheels/`. It then
  installs them from that directory into the virtualenv that runs
  `loaf test`. A separate cache record holds the inputs and wheel digests.
  Repeat and recovered runs install offline. [Test packages](../installation.md#test-packages)
- Backups carry the test wheels and their record. The Python 3.13 Verify job
  uses the command, so the provisioner and runner tests run in CI.
- The command requires Python 3.11 or newer, like Open Terminal, and
  accepts only `--dry-run` and the global flags.

## 2026-11-26 10:20 CET — Review of test coverage and runtime

- Added Docker-free tests for restore input that must be refused:
  volume entries outside the restored volumes, device files and
  cross-volume hard links, payload archives with unexpected members or
  invalid hash manifests, incomplete v1 model manifests, and reserved or
  absolute checkout paths. Each new test fails when its check is removed.
  [Verification coverage](../specification/testing.md#verification-coverage)
- Added a table-driven CLI test for 28 rejected option combinations. Each
  exits with status 2 and its specific message before any subprocess.
- Packaged settings must equal the built-in defaults, and the Compose and
  Dockerfile image fallbacks must name the same images.
- The GitHub Verify job on Python 3.13 installs the terminal image's
  `aiohttp` and `yarl` versions so that the provisioner tests run on every
  push. The verification guide shows how to run the provisioner and runner
  tests inside the built terminal image. [Terminal server checks](../specification/testing.md#terminal-server-checks)
- The offline and connected terminal workspace checks now run concurrently
  as subtests of one test. Both keep their separate Compose projects.

## 2026-11-26 10:06 CET — Build inputs inside their contexts and compact default images

- Both Ollama images now build from the single `docker/ollama` context that
  holds their Dockerfile, export helper and startup wrapper. Compose before
  5.7.0 lets Buildx read only build contexts. With Buildx 0.37.2 and newer,
  the earlier `../ollama/Dockerfile` reference failed whenever the deployment
  data was outside the working directory, as with the standalone executable
  and wheel installs. A Compose contract test keeps each Dockerfile and
  build secret inside its context. [Build privileges](../troubleshooting.md#build-requests-additional-privileges)
- Removed `BUILDX_BAKE_ENTITLEMENTS_FS=0` from the GitHub release job. Its
  handoff now builds the standalone executable's images the same way as an
  operator's host.
- The packaged `[images]` section now matches the checkout's: the bundled
  `loaf-ollama-cuda13` recipe and Open WebUI v0.13.4 slim. The built-in,
  Compose and Dockerfile fallbacks match, and a Docker-free test compares
  them. Documented the NVIDIA driver 580 requirement and the features that
  slim omits. [Ollama build selection](../configuration.md#select-an-ollama-build-recipe) ·
  [WebUI image](../open-webui.md#select-the-webui-image)

## 2026-11-26 00:33 CET — Releases v0.2.0 to v0.2.2

- Set the package version to 0.2.0, 0.2.1 and 0.2.2 in successive commits
  and kept the release notes, titled for v0.2.0, in the annotated `v0.2.2`
  tag. The temporary `commit.md` notes file has been removed.
- `BUILDX_BAKE_ENTITLEMENTS_FS=0` was first set on the upload step, then
  moved to the handoff step for v0.2.2. The v0.2.2 release job then passed
  according to the author. The entry above replaces this workaround.
- The runner image documentation lists Compose 2.38.2 and Buildx 0.39.0.
  The upstream sources show that this Compose version grants Buildx read
  access only to build contexts. Buildx therefore refuses the shared
  Ollama Dockerfile, which was outside its context and the handoff's
  working directory. This cause was derived from the sources and not
  reproduced locally.
  [Release workflow](../../.github/workflows/release.yml)

## 2026-11-25 22:17 CET — Bundled Ollama build recipes

- Packaged the compact CPU and CUDA 13 recipes in the Dockerfile shared by
  the Ollama downloader and serving images. `loaf build` and `loaf upgrade`
  use the selected recipe. INIs that use the earlier local test tags select
  their bundled equivalents. [Ollama build selection](../configuration.md#select-an-ollama-build-recipe)
- The release chat and cold handoff checks build through the candidate's
  packaged recipe. [Verification](../specification/testing.md#fast-chat-check-with-compact-images)

## 2026-11-25 22:01 CET — Backup compression

- Set gzip level 4 for deployment backups and model-only exports. The
  release handoff uses the candidate's default unless given an explicit
  level. Recompressed the retained handoff fixture with the same tar
  payload. [Transfer guide](../transfer.md#archive-contents) ·
  [Release acceptance](../specification/testing.md#check-a-release-candidate)

## 2026-11-25 21:55 CET — Compact inference and release handoff

- Added small CPU and CUDA 13 Ollama test bases and pinned Open WebUI slim
  for authenticated SmolLM2 chat checks. Annotated the compact and full
  settings with measured image sizes. The full model suite also checks
  WebUI authentication and model discovery.
  [Compact image checks](../specification/testing.md#fast-chat-check-with-compact-images)
- Added a standalone release handoff check for GitHub and Gitea. It uses a
  disconnected Debian Docker daemon, restores a synthetic account and
  chat from read-only media, and exercises a corrupt model blob.
  [Release acceptance](../specification/testing.md#check-a-release-candidate)
- Made cleanup refuse an invalid configuration so it can protect a custom
  terminal key. Added a shared compatibility test matrix for launcher and
  provisioner key readers. [Cleanup](../cli-help.md#clean) ·
  [Terminal key format](../terminal-server.md#enable-and-connect)

## 2026-11-25 20:58 CET — Documentation and architecture audit

- Documented the Compose service and network topology, CPU and NVIDIA
  serving, and model store layouts. [Architecture](../specification/architecture.md)
- Clarified Open Terminal package installation, which files survive runner
  replacement, and what transfers with a deployment backup.
  [Chat packages](../terminal-server.md#install-packages-in-a-chat) ·
  [Backup contents](../transfer.md#archive-contents)
- Corrected archive verification and restore behavior, and documented the
  loopback publishing limitation on older Docker Engine releases.
  [Restore behavior](../transfer.md#restore-behavior) ·
  [Local network access](../local-network.md#remove-local-network-publishing)

## 2026-11-25 16:55 CET — Chat-scoped APT packages

- Added the `install_chat_packages` Open Terminal tool. It runs APT in a
  disposable installer and publishes the successful result as a local
  image for the authenticated chat. Both working directories use that
  image. A new chat starts from the shared base image.
- Consolidated terminal builds and runtime package installs under
  `apt_source_file`. A repository on disk can use `apt_repository_dir`
  and a network-disabled installer.
- Saved chat images survive terminal restarts and are removed when the
  chat is deleted. Temporary chat images follow workspace cleanup.
  [Chat packages](../terminal-server.md#install-packages-in-a-chat)

## 2026-11-25 15:52 CET — Edit terminal APT sources at runtime

- Added an optional host APT source file that Open Terminal workspaces
  mount read-only using the image already loaded on the Docker host.
  In-place edits are visible immediately. Running `loaf offline` after
  a file replacement recreates the affected containers.
  [Runtime APT sources](../terminal-server.md#edit-an-apt-source-on-the-offline-host)

## 2026-11-25 15:37 CET — Select backup and restore components

- Added selectable images, volumes and project payloads. Restore verifies
  every archived payload and applies all present components when no names
  are supplied. [Component selection](../transfer.md#select-archive-types)
- Kept the archived terminal key with the volumes component and covered
  successive component restores from the same retained bundle.
  [Terminal transfer](../terminal-server.md#offline-transfer-and-shutdown)
- Added `backup volumes --models-only` and `restore volumes --models-only`
  through the existing rsync implementation. Model restore merges by default
  and accepts `--delete` for mirroring.
  [Model-store transfer](../transfer.md#transfer-models-between-existing-deployments)

## 2026-11-25 15:19 CET — Retire old Loaf formats and test CPU workflows

- Removed the pre-release Loaf configuration, environment, bundle, and
  terminal-server fallbacks. Restore now requires the payload SHA-256 manifest.
  [Backup and restore](../transfer.md#verify-a-backup)
- Kept numbered bundles out of later checkout snapshots and recovered saved
  settings when the operator selects a full archive by filename.
- Added CPU execution for the Docker model tests and for Modelfile replay
  after restore. Added regression coverage for the retired formats, archive
  selection, saved configuration, and CPU options.
  [CPU test workflow](../specification/testing.md#full-isolated-gpu-workflow)

## 2026-11-25 14:44 CET — Terminal key setup and in-place backup recovery

- Setup creates the configured bearer key with owner-only permissions and
  preserves an existing key. Added `setup --terminal-server-key` for key-only
  setup. Setup from a backup reuses its archived credential when available.
  [Terminal setup](../terminal-server.md#enable-and-connect)
- Added `setup --all` to restore a source checkout and its Docker data from a
  copied backup. Both in-place restore paths retain the bundle under
  `backup/` and link the root launcher to `dist/loaf`.
  [Backup recovery](../transfer.md#debian-restore)

## 2026-11-24 00:43 CET — Open Terminal workspace labels

- Adopted `loaf.*` Docker ownership labels and `loaf-tools-` resource names in
  the provisioner and backup tooling. Documented the effect on workspaces
  from earlier prerelease builds. [Terminal deployment](../upgrade.md#upgrade-an-existing-terminal-deployment)
- The connected and offline fixtures use the backup volume inventory to check
  that both account volumes are discoverable before and after restart.

## 2026-11-24 00:06 CET — Local network access guide

- Added the operator responsibility warning and instructions for publishing
  and removing WebUI access on native Debian and on Windows with WSL 2.
  The WSL guide covers NAT port forwarding, mirrored networking and reversal.
  [Local network access](../local-network.md)

## 2026-11-23 22:51 CET — Clean the current installer layout

- Limited `loaf clean --full` to current installation and build paths.
  Updated the cleanup fixture to use `install-cache/` and check Git work
  inside generated directories. [Cleanup](../cli-help.md#clean)

## 2026-11-23 22:33 CET — GitHub quick release guide

- Added the short GitHub workflow for the `v0.1.0` release, from staging the
  tracked changes through publishing the draft. [Quick release](../releases.md#quick-release)

## 2026-11-23 22:20 CET — Public checkout ignore rules

- Grouped ignore rules for Python and launcher output, local credentials,
  transfer data, and artifacts from earlier releases. Covered all launcher
  staging directories, `.env` variants, and custom `.key` files under
  `config/`. Kept `.env.example` visible for sample configuration.

## 2026-11-23 22:01 CET — Optional Ollama tool history compatibility

- Added a toggleable Open WebUI request filter for interrupted Ollama tool
  turns. It closes each unfinished turn with an empty assistant message in
  the outgoing request and keeps completed tool calls and results available.
- Administrators select the filter per model and can set a default for new
  chats. Each chat can also opt in from the input menu.
  [Setup and troubleshooting](../open-webui.md#conversation-roles-must-alternate)

## 2026-11-23 17:43 CET — Include standalone license notices and sources

- Standalone and tagged builds generate one `LICENSE.txt` with the project's
  BSD terms, the bundled notices and Berkeley DB's corresponding source
  information. The executable prints the same file with `./loaf --license`.
- The GitHub and Gitea release jobs attach the file with the binary. The
  tagged build includes it in `SHA256SUMS`. [Standalone license](../releases.md#standalone-license)

## 2026-11-23 17:29 CET — Show the latest run time on test badges

- Added the local run time to each refreshed badge and its README text.
  Repeat runs with the same result now show when they ran. Runs recorded in
  the same second also show their run number. [Test badges](../specification/testing.md#readme-test-badges)

## 2026-11-23 17:24 CET — Public-facing documentation review

- Clarified the connected and offline workflows at the top of the README.
- Kept the factual AI assistance disclosure, clarified the scope of the
  project's license, and corrected the manual release example.

## 2026-11-23 17:16 CET — Include the available terminal image in backups

- Backup saves the local Open Terminal image for the selected deployment when
  it exists. `loaf backup --no-terminal-server` skips that image.
- Workspace volumes and the bearer key follow `[terminal_server] include_in_backup`.
  Verification and restore detect the image and workspace data independently.
  [Archive contents](../transfer.md#archive-contents)

## 2026-11-23 17:11 CET — Local AI Ferry branding

- Renamed the project to Local AI Ferry, the Python distribution to
  `local-ai-ferry`, and the CLI, Python package and standalone executable to
  `loaf`. Updated release assets, transfer names, examples and CI workflows.
- Restore and model import recognize earlier archive names and manifests.
  Compose keeps its deployment resource identities and terminal image contract.
  Setup and link commands can refresh Docker links from earlier releases.
  [Launcher](../launcher.md) · [Transfer](../transfer.md)

## 2026-11-23 15:45 CET — Command and flag help

- Top-level help lists commands before global flags. Each command and host
  integration has scoped help based on the launcher's flag definitions.
- Added a short CLI overview, merged into the [command reference](../cli-help.md) since 2026-11-28, and that reference.
  The launcher guide focuses on installation and deployment workflows.

## 2026-11-23 15:32 CET — One-command release tagging

- Added a release helper that derives the annotated tag from the committed
  package version and pushes it to the chosen Git remotes. It supports a
  preview, inline or file-based notes, and retries with the original tag.
- Documented the helper alongside the standard branch, tag, draft review,
  and publication workflow. [Release guide](../releases.md#push-a-version-tag)

## 2026-11-23 15:21 CET — Cleanup and safety review

- Added `loaf clean` for temporary files and the shared runtime cache.
  `--full` also clears installation caches and generated installation
  files. Both modes preserve Git, backup archives and deployment data.
  [Cleanup](../cli-help.md#clean)
- Shared the runtime lock between packing and launching. Hardened project
  locks against links and kept standalone systemd commands tied to the
  original executable so they can recreate the runtime after cleanup.
- Made setup reject symlinked configuration directories and checked
  volume archive paths and links before Docker restore.
  [Restore behavior](../transfer.md#restore-behavior)

## 2026-11-23 14:13 CET — Reuse cached build wheels and simplify output

- The standalone build checks `install-cache/wheels/` for compatible
  build requirements, including setuptools, before fetching them.
- Binary, backup and tagged builds report short progress messages and
  display the captured pip or executable check output on failure.
  [Local binary build](../releases.md#build-and-check-locally)

## 2026-11-23 14:04 CET — Local binary builds

- Added `loaf binary` to build or update `dist/loaf` from working source files
  using the shared release build script.
- Source checkout backups build and bundle the current executable before
  accessing Docker. Standalone deployments package their running executable.
  [Local binary build](../releases.md#build-and-check-locally) ·
  [Backup contents](../transfer.md#archive-contents)

## 2026-11-23 13:15 CET — Self-contained backup folders

- Full backups now publish a dated folder with the matching data archive,
  standalone executable and verification manifest.
- The release and backup executables use the same minimal setup. Full
  restore discovers the bundle, checks its files and recovers saved
  settings and Modelfiles with the Docker data. Model import continues
  to use model-only archives. [Offline transfer](../transfer.md#debian-restore)

## 2026-11-23 12:55 CET — Standalone release executable

- Added a Linux amd64 `loaf` release executable with CPython, the launcher,
  deployment files, and Python build wheels. Setup in a fresh directory
  creates a project with a local Git snapshot of the bundled source.
- Both release workflows attach the executable, a separate complete
  source archive, a Python wheel, and checksums.
  [Release guide](../releases.md)

## 2026-11-23 12:44 CET — Installer cache and releases

- Moved generated wheels and Debian installers to the Git-ignored
  `install-cache/` directory and updated the project payload in new
  backups. The earlier installer paths are outside the new cache layout.
- Added `loaf setup --with-docker-deps` on Debian 13 to cache and install
  Debian Docker packages. An existing Docker installation can prepare a
  complete package set for an offline target. [Debian setup](../debian.md#install-docker-and-cache-its-packages)
- Added GitHub and Gitea workflows that build and attach the wheel, source
  distribution and checksums to a draft for a matching version tag.
  [Release guide](../releases.md)

## 2026-11-23 11:20 CET — Concise GPU readiness error

- Shortened the NVIDIA probe failure in `loaf status` to one line and
  included the CPU readiness command.
  [Readiness checks](../cli-help.md#status)

## 2026-11-23 10:48 CET — Refresh badges from the test runner

- Added `loaf test --badges`. It records executed cases, regenerates the
  corresponding SVGs and updates their README links. Badge totals use
  the cases executed in the current run, including failures. Fully
  skipped groups retain their previous results. [README test badges](../specification/testing.md#readme-test-badges)

## 2026-11-23 10:37 CET — Run dates on README badges

- Added the last recorded run date below each test group name. Kept the
  pass count on the right and documented the manual refresh process.
  [README test badges](../specification/testing.md#readme-test-badges)

## 2026-11-23 10:24 CET — README test badges

- Added local SVG badges for the CLI baseline and the Docker, Open
  Terminal, GPU inference, and model catalog groups. Each badge shows the
  passed and total counts for its group and links to a dated development-PC
  result. The verification guide gives separate test selectors and explains
  how to refresh the counts. [README test badges](../specification/testing.md#readme-test-badges)
- Followed Open MCT's separation of unit and end-to-end suites and
  genbadge's practice of linking test-count badges to their reports.
  [Open MCT test organization](https://github.com/nasa/openmct#tests) ·
  [genbadge test badges](https://smarie.github.io/python-genbadge/#1-tests-badge)

## 2026-11-23 10:09 CET — CPU serving on preparation hosts

- Added `--cpu` to `loaf online` and `loaf offline` for hosts without NVIDIA
  access. CPU serving uses the existing deployment images and volumes, and
  the launcher selects GPU inference by default.
- Added `loaf status --cpu` to check readiness for the same serving mode.
  The CPU Compose override ships with the launcher wheel.
  [CPU serving](../launcher.md#serve-on-cpu)

## 2026-11-22 21:33 CET — Update the architecture guide

- Documented Open Terminal routing, workspace isolation, the working directory
  picker, storage lifetimes and chat deletion. Updated the build, shutdown,
  integration and backup descriptions. [Architecture](../specification/architecture.md)

## 2026-11-22 21:28 CET — Default entries in the working directory menu

- Supplied `user` and `chat` as direct working-directory choices in the
  bundled terminal. The provisioner provides the two records alongside
  Open WebUI's per-account folder history.
  [Terminal workspace folders](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-22 21:11 CET — Chat folders in the working directory picker

- Made `/home` the file browser root for drafts so the native **Working
  Directory** picker can select `chat` before sending the first message.
  The provisioner attaches writable storage when the chat starts.
  [Terminal workspace folders](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-22 21:03 CET — Find chat folders from the Files tab

- Documented reopening Files after a draft becomes a saved chat so the tab
  picks up the chat workspace and its parent breadcrumb.
  [Terminal workspace folders](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-22 20:53 CET — Chat folders in Open Terminal

- Kept the existing per-account volume at `/home/user` and exposed both the
  user and chat directories through the Files breadcrumb. Model commands and
  file requests in a chat route to the same runner.
- Added a private `/home/chat` volume for each saved chat and temporary
  storage for unsaved sessions. The provisioner reads Open WebUI's SQLite
  database through a read-only mount and removes saved chat volumes after
  deletion. Archived chats retain their files.
  [Terminal workspace folders](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-22 12:52 CET — Separate third-party notices

- Moved upstream license annotations to `THIRD_PARTY_NOTICES.txt` and shipped
  it alongside the BSD license in the wheel.
  [GitHub license detection](https://docs.github.com/en/rest/licenses/licenses#about-licenses)
  · [Python distribution notices](https://packaging.python.org/en/latest/specifications/pyproject-toml/#license-files)

## 2026-11-22 12:50 CET — Third-party license notices

- Filled the third-party license header with upstream notices for the
  deployment tools, integrations and configured model downloads. Matched
  the repository and Python package license files.

## 2026-11-22 12:40 CET — GitHub working-tree quality audit

- Updated the README, added contributor and private reporting guidance,
  and added a read-only GitHub Verify workflow with pinned actions. The
  workflow checks Python 3.10 and 3.13 and smoke-tests the installed wheel.
  [README guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes)
  · [Contribution guidance](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions)
  · [Workflow security guidance](https://docs.github.com/en/enterprise-cloud%40latest/code-security/tutorials/secure-your-organization/protect-against-threats)
- Included the BSD 3-Clause notice and repository metadata in the Python
  distribution. An installed-package test compares the shipped notice
  with the repository's license.
  [Python packaging metadata](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/)

## 2026-11-22 12:33 CET — Independent Docker checks and quieter test output

- Split Compose, image, shell, GPU and terminal checks into named cases.
  GPU serving and transfer cases copy one stopped model store into separate
  project volumes. Added real coverage for stop behavior, volume retention
  and deployment scope, and strengthened the terminal migration and invalid
  Modelfile checks.
- Buffered test output and captured Docker command streams for failure and
  timeout diagnostics. Added an example of running one Docker case by name.
  [Verification guide](../specification/testing.md#docker-configuration-and-real-shell-scripts)

## 2026-11-22 12:13 CET — Documentation audit and full verification

- Audited the README and guides against the CLI, packaged Compose files,
  configuration, transfer code and test fixtures. Updated installation and
  recovery steps, status and shutdown behavior, model selection, desktop
  integration, terminal isolation and test prerequisites.
  [Launcher](../launcher.md) · [Verification guide](../specification/testing.md)

## 2026-11-22 11:58 CET — Grouped configuration and Open Terminal image checks

- Grouped launcher and Compose configuration with the terminal bearer key.
  Moved the Open Terminal image into the common local image checks.
  [Status report](../cli-help.md#status)

## 2026-11-22 11:52 CET — Short flag for keeping stopped containers

- Added `loaf stop -n` as the short form of `--no-remove-containers`.
  [Launcher](../cli-help.md#stop)

## 2026-11-22 11:52 CET — Remove service containers by default

- Made container removal the default for `loaf stop` and added
  `--no-remove-containers` to keep stopped containers. [Launcher](../cli-help.md#stop)

## 2026-11-22 11:51 CET — Compose compatibility warning

- Changed Compose 2.26.1 through 2.29.x from a readiness failure to a
  compatibility warning. [Status compatibility](../cli-help.md#status)

## 2026-11-22 11:50 CET — Optional container removal

- Added opt-in container removal to `loaf stop` using Compose `rm --force`
  after stopping the deployment. [Launcher](../cli-help.md#stop)

## 2026-11-22 11:48 CET — Docker Engine and Open Terminal status

- Made `loaf status` warn on Docker Engine 26 and 27 and report Open Terminal
  as `-`, `BUILT`, or `OK`. [Readiness guide](../cli-help.md#status)

## 2026-11-22 11:44 CET — Ollama model catalog readiness

- Updated `loaf status` to detect Ollama's `manifests-v2` catalog and follow
  manifest links to existing blobs. [Readiness guide](../cli-help.md#status)

## 2026-11-22 11:39 CET — Status report layout

- Added deployment details, grouped readiness checks, a container heading and
  a preflight summary to `loaf status`. [Launcher](../cli-help.md#status)

## 2026-11-22 11:32 CET — Tether installation command

- Added `loaf integration tether` to print desktop installation and sign-in steps
  with the official releases URL. [Tether guide](../open-webui.md#open-webui-tether)

## 2026-11-22 11:18 CET — Host integration commands and Tether

- Grouped the existing configuration generators under `loaf integration systemd`
  and `loaf integration continue`. Updated the launcher examples and added a
  desktop installation and connection guide. [Host integrations](../integrations.md)
  · [Open WebUI Tether](../open-webui.md#open-webui-tether)

## 2026-11-22 01:27 CET — Terminal backup and package mirrors

- Added `[terminal_server] include_in_backup` for the terminal image, the
  selected project's workspace volumes, and the bearer key. Restore
  discovers these assets in the archive, recreates workspace ownership
  labels, and restores the key with owner-only permissions.
  [Terminal transfer](../terminal-server.md#offline-transfer-and-shutdown)
- Moved the terminal base image to `[images] terminal_server_image` and kept
  compatibility with the former `base_image` setting. Added
  `[terminal_server] apt_source_file` for local package mirrors during image
  builds. [Package mirror](../terminal-server.md#package-mirror-for-image-builds)

## 2026-11-22 00:58 CET — Terminal server rename and migration

- Renamed the service and build context to `terminal-server`, the Compose
  profile to `terminal`, and the INI section to `[terminal_server]`.
  The launcher stops the former service during a transition. Existing
  workspace volumes, legacy key paths, and saved terminal URLs can be
  reused. [Terminal server upgrade](../upgrade.md#upgrade-an-existing-terminal-deployment)
- Added bearer key format checks to serving startup and readiness. A new
  account can reclaim an eligible idle slot immediately when the runner
  limit is reached. Active requests and processes keep their runners.
  [Workspace policy](../terminal-server.md#workspace-policy)
- Updated the setup, configuration, transfer and verification guides with
  the current defaults and the terminal server's prerequisites.

## 2026-11-22 00:42 CET — Default workspace Home

- Set Home explicitly as the Open Terminal working directory and the
  Open WebUI Files root for each runner. Added coverage of the writable
  Home and independent chat folder selections within one account's
  workspace. [Tool server setup](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-22 00:09 CET — Ministral with Open Terminal

- Documented model-level terminal settings and a GCC prompt tested with
  the local Ministral model through Open WebUI's native tool loop.
  [Use the terminal from a model](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-21 23:59 CET — Ollama v2 model archives

- Model export and import now validate Ollama's `manifests-v2` registrations,
  including relative tag links, manifest-blob hashes, manifest lists, and
  referenced blobs. The archive preserves the v2 links.
  [Model transfers](../transfer.md#transfer-models-between-existing-deployments)

## 2026-11-21 23:48 CET — Modelfile checks during backup

- Full backups compare saved Modelfiles with the current Ollama definitions
  through a read-only, network-disabled container. They report differing
  definitions, missing referenced blobs, and unverified definitions before
  publishing the captured archive. [Modelfile checks](../transfer.md#check-saved-modelfiles-during-backup)

## 2026-11-21 23:15 CET — Production tool server on Docker Engine 26+

- Lowered the tool server's Engine minimum to 26. On Engine 26 and 27,
  the provisioner creates internal workspace bridges with
  `inhibit_ipv4=true`. Engine 28+ uses isolated gateway mode.
- Disabled IPv6 inside runners and added acceptance checks for host
  bridge addresses, runner routes, peer access, and access to the
  provisioner's control API. [Tool server setup](../terminal-server.md)

## 2026-11-21 23:02 CET — Tool-server tests on older Docker Engines

- Added `[tests] allow_legacy_tool_bridge` to run the disposable tool-server
  test with ordinary internal workspace bridges on Docker Engine below 28.
  The test inspects each workspace bridge. Normal tool-server startup still
  requires an Engine that supports isolated bridges.
  [Tool server acceptance checks](../terminal-server.md#acceptance-checks)

## 2026-11-21 22:53 CET — Open WebUI tool workflows

- Changed the tool-server acceptance test to use Open WebUI's saved direct
  connection and authenticated accounts in both serving profiles. The fixture
  tests access grants, verified workspace ownership, and cold restart after
  removing the online service's extra network attachment.
- Added a GCC/G++ and Python edit-and-rebuild workflow and a Sphinx upload,
  build, download, and revision workflow. The Compose contract now checks
  the NVIDIA device reservation rendered by the installed Compose.
  [Tool server acceptance checks](../terminal-server.md#acceptance-checks)

## 2026-11-21 22:38 CET — Optional per-user tool server

- Added the Open Terminal provisioner, a shared runner image, and a
  `[tool_server]` section in `config.ini`. Compose mounts the bearer key from
  the configured file. The launcher builds and starts the provisioner when
  enabled and includes it when stopping the deployment.
- Added workspace ownership, private networks, persistent volumes, idle
  cleanup, and command limits. [Tool server setup](../terminal-server.md)

## 2026-11-21 22:17 CET — Tool server setup guide

- Condensed the tool server guide to the selected per-user deployment,
  configuration, provisioning, and acceptance checks. [Tool server setup](../terminal-server.md)

## 2026-11-21 22:15 CET — Open Terminal design selection

- Selected one pinned Open Terminal image with a separate container and
  persistent workspace per WebUI account. The administrator manages one
  direct connection and its access grants in Open WebUI.
  [Selected design](../terminal-server.md#selected-design)

## 2026-11-21 22:06 CET — On-demand terminals per Open WebUI user

- Traced user identity and terminal routing through Open WebUI's HTTP,
  tool-calling and WebSocket paths. Compared the licensed Docker orchestrator
  with community implementations and documented a fee-free Docker proposal
  using Open WebUI's direct terminal integration. [Tool server proposal](../terminal-server.md)

## 2026-11-21 21:53 CET — Tool server research

- Evaluated fee-free tool execution and multi-user deployment options.
  Proposed per-user Open Terminal services for the initial evaluation and
  recorded the commercial licensing and isolation trade-offs.
  [Tool server proposal](../terminal-server.md)

## 2026-11-21 21:42 CET — Consolidated CLI functionality

- Implemented model archive transfer with `loaf export` and `loaf import`.
  Import merges by default and mirrors the archive with `--delete`.
  [Model transfer](../transfer.md#transfer-models-between-existing-deployments)
- Implemented readiness checks in `loaf status` and Docker-free archive checks
  in `loaf backup --verify`. [Readiness](../cli-help.md#status) ·
  [Archive verification](../transfer.md#verify-a-backup)
- The overlap between stored Ollama manifests and reapplying saved Modelfiles
  at serving startup is open for a design decision.

## 2026-11-21 21:42 CET — Model transfers and readiness

- Consolidated model archive transfer under `loaf export` and `loaf import`.
  The downloader stops before transfer and the serving profile can remain up.
  Import merges by default. `--delete` removes destination-only model data.
  [Model transfer](../transfer.md#transfer-models-between-existing-deployments)
- Added Compose, image, GPU, volume and port checks to `loaf status`.
  [Readiness checks](../cli-help.md#status)
- Added SHA-256 digests to full backups and Docker-free verification with
  image platform reporting. [Archive verification](../transfer.md#verify-a-backup)

## 2026-11-21 18:22 CET — NVIDIA installer cache

- Moved the NVIDIA Toolkit cache to `python-package/deb/`. Backup preserves
  the installer set there, and setup uses recovered files with APT sources
  disabled. [Disconnected installation](../installation.md#disconnected-debian-installation)

## 2026-11-21 18:15 CET — Foreground log following

- Added `--attach` / `-a` for Compose workflows. The generated `Type=exec`
  systemd unit starts `loaf offline --attach` and stops the same deployment.
  [Launcher options](../launcher.md#options)

## 2026-11-21 18:07 CET — Generated host integrations

- Replaced static examples with `loaf systemd-service` and `loaf continue-config`.
  The unit uses the active Python environment and deployment. Continue YAML
  uses the configured WebUI address and selected models. [Host integrations](../integrations.md)

## 2026-11-21 17:59 CET — Local configuration overrides

- Kept defaults in the Python package and added independent starter files in
  `config/`. The launcher applies local settings over the packaged values and
  selects local model files first. [Configuration guide](../configuration.md#project-configuration)

## 2026-11-21 17:47 CET — Checkout configuration

- Kept defaults in the top-level `config/` directory and linked the source
  deployment tree to it. Wheels ship the same files, including the example
  selections under `config/model-examples/`. [Configuration guide](../configuration.md#project-configuration)

## 2026-11-21 17:41 CET — Packaged deployment data

- Packaged Compose, the Docker build contexts and default configuration in
  `loaf/data`. Added `loaf link-docker-project` for direct Compose use from an
  editable or wheel installation. [Inspect the containers](../launcher.md#inspect-the-containers)

## 2026-11-21 17:32 CET — Docker build context relocation

- Moved the three build contexts under `docker/`. The root `compose.yml`
  discovers the new paths and uses the default volume names when the namespace
  is unset. [Architecture](../specification/architecture.md#cli-and-compose-profiles)

## 2026-11-21 17:13 CET — Test suite relocation

- Moved the Python suite and its shell fixtures to `python-package/tests/`.
  Updated `loaf test` discovery, direct unittest commands and fixture paths.
  [Verification guide](../specification/testing.md)

## 2026-11-21 17:07 CET — Wheel reuse and setup output

- Reused the wheel cache across bootstrap, setup and backup when its inputs
  and artifacts match. Setup reuses a current editable install and prints pip
  output when a Python preparation step fails.
  [Python wheel preparation](../installation.md#prepare-python-installation-offline)

## 2026-11-21 17:00 CET — Command output and progress

- Made Compose command traces opt-in with `-v`. Default output describes
  workflow steps, and service startup reports elapsed time during long waits.
  [Launcher options](../launcher.md#options)

## 2026-11-21 16:53 CET — Installation-only setup

- `loaf setup` and `loaf install` now use the same preparation workflow. Quick
  Setup shows build or upgrade, download, offline verification and backup as
  separate commands. [Quick Setup](../../README.md#quick-setup)

## 2026-11-21 16:49 CET — One-command Quick Setup

- Added `loaf setup` to check Docker, install the launcher, build images,
  prepare models and start offline serving. The launcher holds one checkout
  lock and reports the stage if a step fails. [Quick Setup](../../README.md#quick-setup)
- Retired the native Windows and PowerShell guides and shell checks. The
  current instructions use Bash on native Debian or Debian in WSL2.

## 2026-11-21 16:42 CET — Configuration and model-only transfer

- Moved launcher settings, named model INIs and integration examples to
  `config/`. Added `--config-dir`, retired plain-text model lists and added
  Ollama aliases that WebUI can display. [Configuration](../configuration.md#project-configuration)
- Added `loaf models backup` and `loaf models restore` for existing deployments.
  Restore stages and validates the archive before merging it with `rsync`.
  [Model transfer](../transfer.md#transfer-models-between-existing-deployments)
- Replaced personal names and machine-specific paths in the working files.
  Historical Git commits still contain their original attribution.

## 2026-11-21 14:07 CET — Python wheel preparation and backup

- `loaf install` resolves the package's declared build and runtime requirements,
  writes wheels to `python-package/wheels`, and installs from the local cache.
  Backup rebuilds the launcher wheel from the checkout and includes the wheels
  in `project.tar`. [Python wheel preparation](../installation.md#prepare-python-installation-offline)
- A virtualenv with an unavailable base Python is detected before packaging.
  The installer can rebuild it using the host's Python.

## 2026-11-21 13:47 CET — INI model selection

- Added `models.ini` with the tested default in `[models.default]`. A selected
  model file supplies the whole selection. Named INI sections replace the
  default, and existing text lists are supported. [Model selection](../launcher.md#select-models)

## 2026-11-21 13:33 CET — Project INI configuration

- Added per-checkout defaults for deployment and model selection, base images,
  serving settings, backups and test opt-ins. The launcher validates the file
  before invoking Docker. Existing shell and `.env` overrides still work.
  [Configuration guide](../configuration.md#project-configuration)

## 2026-11-21 13:06 CET — Debian installer and end-to-end transfer

- Added `loaf install` to prepare or repair `.venv`, install the Debian
  NVIDIA toolkit when absent, and cache the matching installer packages.
  Backup includes `.venv` and those packages under `nvidia-ctk/`. Debian
  with Docker Engine is now the recommended setup on native hosts and WSL2.
  [Installation](../debian.md#install-the-loaf-command) · [Backup and transfer](../transfer.md)
- Validated build, upgrade, backup, restore, connected startup and offline
  GPU inference in a disposable namespace using a second checkout on the
  same Docker host. [Verification record](verification.md)
- Evaluated follow-up commands. A read-only `loaf doctor` would catch missing
  Compose and Buildx prerequisites before a workflow starts. An archive
  verification command could reuse the layout, checksum and image-tag checks
  without loading images or writing volumes. [Development backlog](../specification/development.md)

## 2026-11-21 — Legacy documentation cleanup

- Removed the manual three-archive restore procedure and its cross-references.
  The active guides now explain the single-archive `loaf backup` and
  `loaf restore` workflow.
- Removed examples that depended on an old local model alias.

## 2026-11-21 12:34 CET — Versioned deployments

- Added `loaf --namespace NAME` to scope Compose projects, image tags,
  volumes and backup filenames. Commands without a version keep the
  existing default names.
- Restore selects the newest backup in the requested namespace and checks
  its image tags before loading images or restoring volumes.
  [Separate namespaces](../launcher.md#run-a-separate-namespace) ·
  [Transfers between namespaces](../transfer.md#transfers-between-namespaces)

## 2026-11-21 12:29 CET — Repository and verification cleanup

- Made `loaf test` fail when it discovers no tests. Replaced the old archive
  fixture with a Docker round trip using the production volume commands.
  Isolated GPU checks reuse cached model data through a read-only mount.
- Bounded Ollama startup probes, cleared stale readiness markers, and
  prevented an export from treating a directory as its destination.
  Backup now checks the checkout and saves images before switching profiles.
- Updated the systemd unit to use `loaf`, refreshed the Continue model
  configuration, and removed the CI checkout step that disabled TLS
  verification. [Host integrations](../integrations.md)

## 2026-11-21 11:39 CET — Transfer and first-run fixes

- Excluded working-tree copies of `offline-images.tar` from `project.tar`.
  Added opt-in `backup --export` and `restore --import` steps under the
  transfer lock.
- Clarified how to invoke `loaf` after an editable install, including direct
  calls to the virtualenv executable and shell activation.
  [Backup and transfer](../transfer.md) · [Launcher installation](../installation.md#source-checkout)

## 2026-11-21 11:28 CET — Documentation consolidation

- Moved implemented features into Architecture and kept pending work in
  Development. Consolidated verification instructions and coverage in
  `verification.md` and moved dated results into `verification-record.md`.
- Added the root `AGENTS.md` documentation map. Updated Debian instructions
  for users with Docker group access and documented that Git-ignored NVIDIA
  packages travel separately. [Architecture](../specification/architecture.md) ·
  [Verification guide](../specification/testing.md) · [Repository guide](../../AGENTS.md)

## 2026-11-21 10:49 CET — NVIDIA packages removed from Git

- Commit `33a85c2` removed the offline NVIDIA Toolkit packages from tracking
  and added `nvidia-offline/` to the ignore rules.
  [Disconnected Debian installation](../installation.md#disconnected-debian-installation)

## 2026-11-21 10:47 CET — v0.4 command and transfer workflows

- Commit `e98e317` split model preparation into `download` and `export`,
  added connected `online` serving alongside `offline`, and introduced
  standalone `build`, `upgrade`, `status` and `stop` commands.
- Added `backup` and `restore` for a single archive carrying the built
  images, both named volumes and the Git checkout. Added transfer progress,
  regression tests and initial systemd and Continue examples.

## 2026-11-16 22:52 CET — Python launcher and automated tests

- Commit `eb2809c` introduced the editable `local-ai-ferry` Python
  package, the `loaf` and `python -m loaf` entry points, and `loaf test`.
- Added model selection files, explicit import, automated workflow checks,
  and dedicated installation and operating guides.

## 2026-11-16 20:55 CET — Initial Compose deployment

- Commit `e883c6c` introduced the Ollama downloader and exporter, the offline
  NVIDIA inference service, and Open WebUI. It documented the manual model
  preparation and transfer workflows and recorded the first Windows 11
  Docker Desktop and WSL2 checks.
