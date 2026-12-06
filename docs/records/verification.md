# Verification record
 
[Project overview](../../README.md) · [Verification guide](../specification/testing.md)

Automated suite reports from `loaf test --badges` are in the
[test run record](testing.md).

Older entries use the current command and project names in examples.

## 2026-12-06 16:20 +0100 — vLLM backup and restore

- `loaf backup vllm images` with vLLM enabled saved 31.3 GB of images, including `loaf/vllm:latest`, and the
  954 MB `vllm` volume. `loaf backup --verify` passed. A first attempt into the scratch directory on a 7.6 GB tmpfs
  failed with `No space left on device` and left no folder behind.
- `loaf --namespace vr1 restore vllm` restored the volume into another namespace with Compose's labels. The
  checkpoint's `model.safetensors` there had the same SHA-256 as in `loaf-vllm`. Without images in the restore,
  the namespace needed its own helper image tag first, as documented.
- `loaf restore images` into the default namespace accepted the `loaf/vllm` tag and loaded the same image ID.
  Afterwards the test namespace, its tag and the 13 GB test backup were removed and the default deployment served
  online again without vLLM.
- The unit suite passed: 567 tests, 71 skipped.

## 2026-12-06 15:35 +0100 — vLLM serving on the RTX 4070 Ti SUPER

- Scope: the optional vLLM backend with Qwen2.5-0.5B-Instruct at `7ae5576…`, NVIDIA driver 610.88, Docker Engine
  26.1.5 and Compose 2.26.1, in the default deployment and two disposable namespaces.
- `loaf build` with `[vllm] enabled = true` built `loaf/vllm` (25.7 GB on disk); `loaf download vllm` fetched the
  checkpoint (954 MB, eight files, no pickled weights) and ended with `[ok]`.
- Finding: the first `loaf run online` failed because Docker mounts tmpfs `noexec` and Triton loads the kernels
  that torch.compile builds from `/tmp`. The `vllm` service now mounts `/tmp` with `exec,nosuid,nodev`. The next
  start was healthy after 40 seconds, with 0.93 GiB for the weights, a 1.88 GiB KV cache for 163,840 tokens and
  CUDA graphs captured in 3 seconds; the GPU used 5.7 GiB in total with Ollama loaded.
- Finding: Open WebUI had saved its default `https://api.openai.com/v1` connection with the OpenAI API switched
  off, and turning the API on for vLLM would have activated it. The sync now turns such connections off one by one
  first. The default deployment's database then held the default address with `enable: false` and loaf's router
  address; after `loaf run online` with vLLM disabled, the `vllm` and `inference-vllm` containers stopped and
  loaf's address was gone while the default stayed off.
- `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1 python -m unittest tests.test_docker_vllm` passed both cases. Without the
  login service, the first account of a fresh WebUI listed the model and got a reply over the direct connection
  (50 seconds in total). With it, the WebUI administrator listed the model, a plain account saw none until the
  administrator granted it to all users, and then two accounts each listed it and got a reply through the router
  (66 seconds). From the WebUI container, `vllm:8000` was unreachable, and the router answered `401` to unsigned
  listing and chat requests and to a forged assertion. Both cases left no containers, volumes or image tags.
- `loaf status` reported `Optional service vLLM: [ok]` and the image. `loaf test --badges` passed: 496 ok, 71 skipped.
- Follow-up: static LoRA adapters, per-account adapter routing and the benchmarks of P1.1; backups of the `vllm`
  volume and image.

## 2026-12-06 15:25 +0100 — OpenLIT-only research gate and chat search privacy

- With the author's permission, recreated the default deployment's login, Open WebUI and OpenLIT volumes. Rauthy
  now answers the old `langfuse` client with `404`, so the follow-up of 15:05 is closed. Removed a leftover
  network and two volumes of an earlier test run.
- `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1` ran the CPU research gate on the rebuilt images in 118 seconds and
  passed. On `cpu-zen4` with build `b1-f5e6915c2`, conformance deviated by at most 0.00078 nats (tolerance
  0.02). OpenLIT held all 18 measurements with the local margins, the chat span carried no message content and
  `loaf status` reported OpenLIT's drops while it was stopped. After an `insight-openlit` backup and restore into a
  second namespace, OpenLIT held the same 18 measurements. The reproduction there drifted by 0.0.
- `tests/test_docker_login.py` now also searches chats. The owner finds a chat by its unique title; the second
  user and the WebUI administrator get an empty search result, and their refused reads by ID do not contain
  the title. All 5 login tests passed. The first attempt failed while the default deployment and the gate ran
  together: Docker had no free address pool for another network.

## 2026-12-06 15:05 +0100 — Default deployment without Langfuse

- With the author's permission, rebuilt the default deployment `loaf` with `loaf build` and started it with
  `loaf run online`. The containers had no Langfuse service. `loaf status` reported OpenLIT, the collector and
  the controller as ready. A test span sent to the collector reached OpenLIT's `otel_traces` within 8 seconds.
- The Rauthy database still holds the enabled `langfuse` client: an authorization request with its old redirect
  address got Rauthy's sign-in page. No secret for it remains on disk. Delete it under **Clients** in Rauthy's
  admin UI.

## 2026-12-06 14:40 +0100 — Training consent groups

- `RUN_DOCKER_TESTS=1` ran the `LoginBoundaryTests` against the existing `loaf/login` image: 4 tests passed. The
  new test finds each consent group once and assigns `consent-given`, then `consent-denied`, then none,
  through Rauthy's user API.
- A separate check recreated the login container on the same data. Rauthy then listed its seeded `admin` and
  `user` groups and each consent group once, and the account kept `consent-given`.
- Rauthy did not grant the `groups` scope to the password grant of the OpenLIT or research client: the tokens
  and user info carried no group claim. A later training export should read the group from Rauthy's user
  API, not from a user's token.

## 2026-12-06 14:10 +0100 — Langfuse removal

- The unit suite passed with 551 tests and 68 opt-in skips. The documentation tests passed. The editable install
  was refreshed so its `THIRD_PARTY_NOTICES.txt` matches the checkout.
- The new collector wrapper ran in the existing `loaf/research` image with the checkout's `collector.py` mounted
  read-only. It became healthy and accepted OTLP traces. Only the `otlp_http/openlit` exporter existed, and the
  wrapper and `otelcol` ran as UID 65534.
- `loaf run offline --dry-run -v` named no Langfuse service. `loaf backup --dry-run` listed `insight-openlit` as
  the only insight type. `loaf status` read the cleaned configuration.
- With the author's go-ahead, removed the Langfuse data of the default deployment `loaf`: the volumes
  `loaf-langfuse-{postgres,clickhouse,redis,minio}`, the networks `loaf_insight-langfuse` and
  `loaf_research-langfuse`, eight Langfuse images, `config/insight-langfuse.env`, the `LANGFUSE_SECRET` line of
  `config/login.env` and the runtime file `data/login/loaf/langfuse.env`. The inventory of 2026-12-06 13:36 lists
  what the volumes held.
- Follow-up: the deployment's Rauthy database still holds the `langfuse` client, which its earlier bootstrap
  enabled; see the entry of 15:05. The research gate
  `tests/test_docker_research.py` now checks only OpenLIT delivery and an OpenLIT backup and restore. It has not
  been rerun since this change.

## 2026-12-06 13:36 +0100 — Deployed Langfuse inventory

- Ran read-only count queries against the running default deployment `loaf`. Its Langfuse PostgreSQL volume
  was created 2026-12-05 16:33 +0100. PostgreSQL held one user, organization, project and API key. It held no
  datasets, dataset items or runs, prompts, score configurations, annotation queues, comments, LLM keys or batch
  exports.
- Langfuse's ClickHouse held no traces, observations or scores. `events_full` held four `GENERATION` events from
  2026-12-05 17:39 to 17:43 +0100: three `chat Qwen3-14B-Chat:latest` events and one `chat loaf-check` event. Their
  input and output were empty, and each carried a 16-character pseudonymous user ID. The deployment held no
  research experiments in Langfuse.
- No backup, migration or deletion was attempted. `loaf backup` stops the deployment's services and needs the
  operator's go-ahead.

## 2026-12-06 13:36 +0100 — Login data cold restore

- Built the standalone executable with `loaf package binary --default-config-dir config` in 10 seconds. Without
  the option, the build stopped: the committed `config/config.ini` still sets `[research.controller] port`,
  which the working-tree code rejects. Commit the configuration together with the code before a release build.
- A disposable login namespace from the login test fixture held the bootstrap administrator, a `user` +
  `researcher` account and a `user` + `admin` account. The fixture was stopped and `loaf backup login` saved it.
  `docker compose down --volumes` removed the volume, and `loaf restore` restored it. The login service then
  restarted from the restored data.
- After restore, Rauthy listed each role once and kept all three accounts with their IDs and grants. The token
  issued before backup still mapped to the same opaque research owner, as did a new token. Removing `researcher`
  refused the old token with `403`. Volume export needed the namespace's `loaf/ollama-online` helper image tag.
  The check removed its namespace, volumes and tags.

## 2026-12-06 13:32 +0100 — Repeatable login boundary tests

- Added the opt-in `tests/test_docker_login.py` (`RUN_DOCKER_TESTS=1`, group *Login service workflow*). It starts the
  login service and, for the WebUI case, the offline WebUI in a disposable namespace from loaf's runtime files. A
  test-only API key administers accounts. The password grant on the research and OpenLIT clients issues API tokens.
  WebUI sign-in uses the normal OAuth endpoints with Rauthy's proof of work and its `x-csrf-token` header.
- The research boundary case checks single bootstrap roles and distinct opaque owners. It refuses `user`,
  `user` + `admin`, `rauthy_admin` and no grant with `403`. Removing `researcher` refuses an issued token,
  restoring the grant admits it again, and disabling the account returns `401`. It returns `401` for a payload
  with another subject, an OpenLIT token and another issuer, and `503` without the login service.
- The WebUI case uses a WebUI image built from this checkout, tagged by `LOAF_TEST_WEBUI_TAG`. It refused
  `researcher`, `admin` and `rauthy_admin` alone. `user` and `user` + `researcher` received native `user`; `user` +
  `admin` received `admin`. A private chat stayed hidden from another user and the administrator in reads and
  listings, and the administrator could not export all chats. A changed session signature returned `401`.
  Removing `user` ended the open session on its next request with `401` and refused a new sign-in.
- Run at 13:28 with a disposable `loaf/open-webui` build of this checkout: 4 cases passed in 30 seconds. Against
  the older local `latest` image, the WebUI case failed with direct `unittest`. Under `loaf test`, its precondition
  stops the run. Cleanup removed the namespaces, volumes and test image tags. The baseline passed 485 tests with
  68 opt-in skips. [Badge run](testing.md#2026-12-06-133251-0100--test-badge-run)

## 2026-12-06 12:54 +0100 — Live Rauthy grant removal and bootstrap roles

- A disposable namespace started only the login service from loaf's runtime files and the local Rauthy 0.38.0
  image, on a separate login subnet. Test-only changes added a bootstrap API key and enabled the password grant on
  the research client. A token for an account with `user` and `researcher` passed the controller's
  `AccountAuth`. After `researcher` was removed, the same token received `403`. After restoration, it received the
  same opaque owner. A disabled account and a token with a changed payload received `401`. The namespace,
  volume and test image tag were removed.
- Before the fix, an empty database listed `user` and `admin` twice. Rauthy seeds them before applying loaf's
  bootstrap file. Users' user-info then repeated `user`, and deleting the second `user` role removed `user` from an
  account. A restart with reconciliation added no further copies. After the fix, a fresh database and a
  restart each listed `admin`, `rauthy_admin`, `researcher` and `user` once, and the grant checks passed again.
- Not covered: a `loaf backup` and restore of login data, because this checkout has no standalone executable. The
  check also did not use a live WebUI session for in-session removal. Its grant lookup uses the same user-info call.
- The baseline passed 485 tests with 64 opt-in skips. [Badge run](testing.md#2026-12-06-125448-0100--test-badge-run)

## 2026-12-06 12:47 +0100 — Token boundaries and legacy roles

- Code review compared the WebUI, OpenLIT, research API and model-routing boundaries. Each service checks the
  issuer, its client audience or session origin, the token type and expiry. The token and current grants then
  pass through Rauthy's user-info endpoint. Each service denies access on lookup failure. The research API and
  the WebUI inference handoff both derive `sha256(issuer/ NUL subject)`, and focused tests pin both derivations.
- Searching the history found prefixed roles only in proposal text. The baseline `df639c0` bootstrapped
  `admin` and `user`. The Rauthy service sets `BOOTSTRAP_RECONCILE`. Focused tests refuse `ferry_user` for WebUI
  and `ferry_researcher` or a non-list role claim for the research API. No live Rauthy revocation was repeated
  in this check. The recorded 11:12 and 11:36 checks cover WebUI revocation and queued-run authorization.
- The baseline passed 485 tests with 64 opt-in skips. [Badge run](testing.md#2026-12-06-124747-0100--test-badge-run)

## 2026-12-06 12:45 +0100 — Standalone WebUI account ownership

- A disposable container ran the local `loaf/open-webui:latest` image with password sign-in and without the
  login service. The image was built at 2026-12-05 18:54 +0100 from Open WebUI 0.13.4, before Ferry's login
  patch. That patch is inactive without the login issuer. The first sign-up became administrator, and a second sign-up was refused with `403`. The
  administrator created a user account, which saved a private chat.
- With `ENABLE_ADMIN_CHAT_ACCESS` and `ENABLE_ADMIN_EXPORT` set to `false`, the signed-in administrator received
  `401` for opening and listing that chat, exporting all chats and downloading the database. The user could open
  their own chat but not export all chats. On the same volume, upstream defaults allowed the administrator all
  four actions with `200`. The container and volume were removed.
- Configuration checks already reject the research account API without login, research and controller, and
  login without WebUI authentication. A Docker contract test confirms both settings in the offline and online
  WebUI. Single-user mode was not exercised because it has no accounts.
- The baseline passed 485 tests with 64 opt-in skips; the added Docker contract test is opt-in.
  [Badge run](testing.md#2026-12-06-124522-0100--test-badge-run)

## 2026-12-06 12:39 +0100 — OpenLIT local password and direct routes

- The patched OpenLIT 2.2.0 image was built under a test tag and seeded against disposable volumes. A
  deployment whose secret file lacked the password kept the upstream default. After the password was added,
  the next start replaced the default. A password changed afterwards survived another start. A new deployment
  never kept the default. The test container, volumes and image were removed.
- A running container without the login service rejected `openlituser` for the administrator. It accepted the
  generated password, and its session reached a protected API. The generated password did not admit
  another account. The account showed instance administration.
- The static Compose inventory covered all overlays. It found published ports only for WebUI, the login
  service, OpenLIT, legacy Langfuse and the optional loopback research account API. Each of these requires
  its own sign-in. Ollama shares networks only with WebUI without Rauthy, the router with Rauthy and the
  research controller and collector with research enabled. Without Rauthy, the first Open WebUI sign-up becomes
  administrator. That case remains in the standalone-mode checklist item. Terminal chat
  containers were not probed live.
- Focused tests covered secret creation, reading older files, adding the missing entry with mode `0600` and
  the `loaf secrets` listing. The baseline passed 485 tests with 63 opt-in skips.
  [Badge run](testing.md#2026-12-06-123935-0100--test-badge-run)

## 2026-12-06 11:51 +0100 — Login-enabled Ollama router

- A disposable CLI deployment downloaded `stories15m-moe:latest` and streamed its output on CPU for two
  Rauthy users with WebUI model access. The same catalogue and model worked in offline and online profiles.
  Running `loaf restart --cpu` without a profile recovered the active profile and kept its approved aliases. `loaf stop`
  removed the test services, and fixture cleanup removed the test-only images and volumes.
- A separate fixture installed an unapproved alias in the simulated backend and confirmed its exclusion
  from listings and request routing. The router rejected an invalid assertion and a signed model-management
  request. The upstream fixture checked that Ferry's assertion and WebUI credentials were absent from the
  forwarded request. The offline WebUI could reach neither the raw service name nor its bridge IP. Rendered
  Compose confirmed separate WebUI and Ollama networks in both profiles with
  research, telemetry and MCPO overlays present.
- The baseline passed 485 tests with 63 opt-in skips. This cycle qualified shared Ollama aliases. Tests for
  private aliases and versioned artifacts follow their implementation.
  [Badge run](testing.md#2026-12-06-115020-0100--test-badge-run)

## 2026-12-06 11:41 +0100 — Inference identity handoff

- A disposable fixture used Open WebUI 0.13.4, Rauthy 0.38.0 and an internal test receiver. The native Ollama
  model listing and streaming routes reached the receiver with valid signed assertions for two real Rauthy
  accounts. The receiver confirmed distinct opaque accounts during streaming even with browser-supplied
  identity headers. Anonymous listing and streaming requests failed. The fixture made its simulated model
  available to both users via Open WebUI's test-only model-access bypass setting. Production model
  ownership and direct backend isolation remain outside this check.
- Focused tests denied the wrong key, audience, HTTP method and request target, expired assertions, API-key
  identities and forwarding to a different origin. The tested client used the pinned [Ollama request code](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/routers/ollama.py).
- The baseline passed 485 tests with 63 opt-in skips. [Badge run](testing.md#2026-12-06-114125-0100--test-badge-run)

## 2026-12-06 11:36 +0100 — Research account execution and downloads

- Account fixtures checked a cold runner, stale adapters, independent retry keys and authorization before a
  queued run starts. The account dispatcher calls used discovery and runner measurements without requesting
  a runner load or reload. A passing private conformance run left the operator's qualification intact.
  Reopening a store with a previously recorded private qualification dropped the qualification and retained
  the private run and result.
- The account HTTP fixture verified scoped listing, reading, cancellation and exports. It checked operator-key
  denial on the account listener, wrong token audience, issuer, type, authorized party and expiry, and rejection
  by the identity provider. Account downloads excluded raw responses, symbolic and hard links, and unrelated
  files. These checks simulated the provider and runner to exercise the controller boundary. An additional
  network-disabled check verified both link types in the packaged controller image.
- The isolated CPU gate passed, and a live CLI check on run `20261206-103227-932156` verified `loaf research show`
  and `loaf research export --with-raw` with the manifest, recipe, environment, result and all 18 raw responses.
  The extended CPU gate passed in 146.939 seconds. After restoring `20261206-103506-312058`, the operator
  CLI showed the original run and exported matching results, provenance files and all 18 raw observations.
  Reproduction drift was 0 nats. The baseline passed 484 cases with 63 opt-in skips.
  [Badge run](testing.md#2026-12-06-113452-0100--test-badge-run)

## 2026-12-06 11:24 +0100 — Chat telemetry and migration access

- The updated CPU reference gate passed in 148.999 seconds on `cpu-zen4`, runner build `b1-f5e6915c2`,
  generation `118-122169`, model SHA-256 `1240dfc1957df9f3550dd6c1d9e64b466fc2f452d8bc34bd4e45e1a1e2ca6055`.
  Run `20261206-102233-b86b65` kept Ollama container `7d64278f5343` and WebUI container `ea0163b0647d` in place.
  Maximum conformance deviation was 0.000782486 nats, within the pinned CPU reference bound of 0.001 nats.
  Restored reproduction drifted by 0 nats against a 0.0001 tolerance.
- The restored Langfuse instance accepted its original local administrator password. The provider list exposed
  local credentials only, and the container had public registration disabled. The gate preserved the 18 matched
  measurements and scores and verified delivery-loss reporting. A unit test confirmed that saved legacy settings
  cannot put prompt text, answer text or raw user IDs back into Ferry's exported chat spans. Rendering both
  login and migration profiles confirmed that the legacy UI binds to loopback by default and stays off the
  shared login network.
- Rauthy 0.38.0 completed device-code issuance, authenticated approval and polling for `user`, `researcher`,
  and `user` plus `researcher` through the normal HTTP endpoints. Only the two `researcher` tokens passed the
  controller's account authorization. This check covered the protocol and left browser rendering outside its scope.
- The final baseline passed 484 cases with 63 opt-in skips. [Badge run](testing.md#2026-12-06-112450-0100--test-badge-run)

## 2026-12-06 11:17 +0100 — Open WebUI live authorization and identity restore

- The updated pinned WebUI image repeated the Rauthy role and private chat checks. Removing `user` denied
  the next chat request from that account's existing session and blocked a new sign-in. WebUI validates
  grants for the server-held OAuth session bound to the signed application credential.
- A cold `webui` and `login` archive restored to a new disposable namespace at the same issuer URL.
  The second account could read its own chat using its preserved session or a new sign-in. The other chat
  and the removed account stayed inaccessible. Stopping Rauthy then denied the authorized chat request.
- The baseline passed 483 cases with 63 opt-in skips after the live grant changes. The final focused policy
  and documentation check passed nine cases. [Badge run](testing.md#2026-12-06-111718-0100--test-badge-run)

## 2026-12-06 11:15 +0100 — NVIDIA research acceptance

- The full gate passed in 153.337 seconds on an NVIDIA GeForce RTX 4070 Ti SUPER. The runner reported
  `cpu-zen4+cuda`, build `b1-f5e6915c2`, generation `193-73154`, and model SHA-256
  `1240dfc1957df9f3550dd6c1d9e64b466fc2f452d8bc34bd4e45e1a1e2ca6055`. Ollama container `12850b1b8427`
  and WebUI container `1f377bd1e2bf` stayed active as insight started and the concurrent reference ran.
- Run `20261206-101423-8c4031` deviated from the conformance reference by 0.0162071 nats at most against a
  0.02 tolerance. Reproduction after restore drifted by 0 nats against a 0.0001 tolerance. The gate kept all six
  ordinary streams identical, reconciled 18 measurements and scores with OpenLIT and Langfuse, observed
  delivery loss while OpenLIT was stopped, and restored the stored runs and Langfuse measurements into a
  separate namespace. WebUI used standalone sign-in. AMD and other GPU models were outside this check.

## 2026-12-06 11:12 +0100 — Additive Open WebUI grants

- The pinned Open WebUI 0.13.4 image completed authorization-code sign-in against Rauthy 0.38.0 in a
  disposable deployment. Before any WebUI account existed, `researcher`-only and `admin`-only logins were
  denied. The first `user` received native `user`. `user` plus `researcher` received native `user`, and `user`
  plus `admin` received native `admin`. The first two permitted accounts could list and fetch only their own
  chats. The native admin could neither fetch the other account's private chat nor export all chats. Removing
  `user` blocked the account's next sign-in. The fixture drove the normal OAuth endpoints with an HTTP client.
- The 90-case focused run passed. The baseline passed 483 cases with 63 opt-in skips. Unit coverage includes
  missing, obsolete and overlapping grants, issuer binding, a changed local role, and the 30-minute session
  bound. Existing WebUI sessions can retain a removed grant until expiry. Rauthy-backed cold restore and the
  device authorization browser and polling sequence still require qualification.
  [Badge run](testing.md#2026-12-06-111024-0100--test-badge-run)

## 2026-12-06 00:49 +0100 — Account-scoped research verification

- Against a disposable Rauthy 0.38.0 deployment, the dedicated client started device authorization. Live
  tokens for two researchers listed only their own runs. Looking up the other account's run or a historical
  operator run returned `404`, as did requests to export or cancel the other account's run. A Ferry `admin`
  without `researcher` and the operator key both failed account authentication. The fixture used its password
  grant to obtain tokens for these requests. Browser approval and device polling were outside this check.
- The isolated CPU reference sweep and archive recovery passed with the ownership-enabled controller
  (162.585 seconds). The fixture ran ordinary chat alongside an experiment, compared measurements and
  telemetry, and restored the research records and Langfuse history to a second namespace.
- The baseline passed 481 cases with 63 opt-in skips. Unit coverage includes historical SQLite migration,
  owner-filtered routes, independent retry keys and role checks before queued execution.
  [Badge run](testing.md#2026-12-06-004833-0100--test-badge-run)

## 2026-12-06 00:30 +0100 — Research P0 verification

- Reviewed the research loopback listener, the standalone and Rauthy OpenLIT sign-in paths, and recovery
  behavior with the old Langfuse data and image. The isolated CPU gate passed, including concurrent chat,
  18 matched measurements and Langfuse scores, private chat traces, OpenLIT delivery-loss reporting, and a
  cold restore into a second namespace with continued access to the original observations and reproducible
  margins. The gate now uses `loaf run insight`, creates insight keys and exercises the installed chat filter.
- An isolated OpenLIT deployment with Rauthy disabled exposed only the `login` provider, authenticated the
  seeded administrator and returned `401` on an anonymous API request. A network-disabled authorization
  check with a simulated IdP verified rejection of revoked roles, an IdP-only administrator, old sessions,
  and wrong issuer, audience, type, subject or expiry. Both cases used the patched OpenLIT 2.2.0 image.
- A separate OpenLIT deployment exposed only the Okta provider under Rauthy. With live tokens issued to
  OpenLIT by Rauthy 0.38.0, the sign-in check accepted the seeded administrator and a Ferry-only `admin` and
  denied `researcher` and `rauthy_admin` alone. The fixture enabled the password grant only on its disposable
  client to obtain the tokens without a browser. Rauthy's issuer claim ends with `/`. The updated login page
  bundle passed `node --check`.
- `loaf test --badges` passed 477 cases with 63 opt-in skips. The 84-case focused unit and documentation run
  also passed. Updated the historical links to the consolidated proposals. The recorded Docker gate used
  disposable namespaces and temporary tags. [Badge run](testing.md#2026-12-06-002457-0100--test-badge-run)
- Pending qualification includes browser SSO and session revocation with existing login state, the
  production Langfuse inventory and archival, account-scoped research, and the vLLM and MS-SWIFT phases.
  The host reported an RTX 4070 Ti SUPER with 16,376 MiB. Qwen2.5-0.5B-Instruct is a candidate for the first
  CUDA import and LoRA smoke test. [Model card](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct) · [Supported vLLM models](https://docs.vllm.ai/en/stable/models/supported_models/)

## 2026-12-05 23:54 +0100 — Revised research proposal readiness

- Reviewed `df639c0` and the revised working-tree checklist. P0 baseline and identity qualification can start
  after approval and the branch decision. The local `main` and research branch are one and eight commits ahead
  of their common ancestor, respectively. A read-only merge preview found a conflict in the specification to-do.
  The source proposal still uses the prefixed roles, grants researchers chat by default and calls for API
  compatibility. Confirm the revised additive permissions and resolve the compatibility instruction against
  the pre-1.0 rule before changing authorization contracts. [Proposal](../proposals/llm-research.md#6-identity-authorization-and-tenant-privacy) · [Checklist](../proposals/llm-research-todo.md#before-implementation) · [Development workflow](../specification/development.md#workflow)
- Rauthy 0.38.0 distinguishes `rauthy_admin` and supports opt-in bootstrap reconciliation. Open WebUI 0.13.4
  can sign forwarded user identity with its local user ID and native role. Bind that ID to a verified Ferry
  account, look up current grants independently, and reject unsigned fallback. Cover saved sessions,
  email-based account linking, native administrator chat access and exports, and issuer changes on restore.
  The controller currently has a shared bearer key, ownerless historical runs and a global idempotency key.
  Keep unmapped runs under operator access and scope retries by owner before offering account access.
  [Rauthy 0.38.0](https://github.com/sebadob/rauthy/releases/tag/v0.38.0) · [Open WebUI 0.13.4 identity forwarding](https://raw.githubusercontent.com/open-webui/open-webui/v0.13.4/backend/open_webui/utils/headers.py) · [Open WebUI 0.13.4 OAuth mapping](https://raw.githubusercontent.com/open-webui/open-webui/v0.13.4/backend/open_webui/utils/oauth.py)
- vLLM documents static LoRA selection and limits for shared serving. Qualify sharing inside an explicit
  trust boundary and separate processes where tenant isolation is required. MS-SWIFT documents that its Web UI
  launches CLI processes. Use its CLI for the managed recipe path and qualify workspace isolation separately.
  Pin the initial model, hardware, quantization and fixtures before promising either workflow.
  [vLLM LoRA](https://docs.vllm.ai/en/stable/features/lora/) · [vLLM security](https://docs.vllm.ai/en/stable/usage/security/) · [MS-SWIFT UI](https://swift.readthedocs.io/en/latest/GetStarted/Web-UI.html)
- Langfuse retirement remains gated on a disconnected restore with the archived legacy `loaf`, its images,
  settings and credentials, plus a verified workflow inventory. Decide which comparisons need a P0/P1 local
  fallback and which can wait for P2 reports. OpenLIT advertises fine-grained permissions as Enterprise features.
  [Langfuse backup guidance](https://langfuse.com/self-hosting/configuration/backups) · [OpenLIT editions](https://openlit.io/enterprise)
- All 46 selected login and research unit cases passed, as did local links in both proposal documents.
  Documentation tests still report 12 historical broken links. Stopped the broader discovery run after
  loopback TCP and project-lock `fchown` errors. This session could not access Docker or NVML. Live OIDC,
  disconnected restore, GPU, and migration gates remain pending. Review scope was source and test evidence.

## 2026-12-05 23:36 +0100 — Research implementation plan review

- Checked the proposed tasks against the research proposal, the current login role mapping and the existing
  research and insight entry points. The plan flags the experiment API compatibility decision for the author.
- Ran the seven documentation tests before and after the draft. The local-link test reports the same 12
  references in the development and verification records to moved or removed proposals. The new to-do’s
  links and README entry pass. Runtime and Docker checks are pending implementation approval.

## 2026-12-05 18:40 +0100 — Chat trace filter installed with telemetry

- Before: OpenLIT's `otel_traces` had 0 rows, `otel_metrics_gauge` 2410 and `otel_metrics_sum` 1000 (scrapes),
  and Open WebUI had no functions.
- After `loaf build` and `loaf run online`: Open WebUI holds `loaf_chat_traces` (filter, active, global, owned by
  the administrator). The filter's `outlet`, called in the Open WebUI container with a test chat, produced a span
  `chat loaf-check` of service `open-webui-chats` in OpenLIT's `otel_traces` within seconds; the test row was
  deleted from OpenLIT again. Its copy in Langfuse stays.
- A first build failed because the Open WebUI `.dockerignore` admits only listed files; it now lists the filter.
- A unit test covers install, owner, code update, the kept administrator switch and removal. The standard suite
  ran 539 tests, OK with 63 opt-in skips. Not verified: a chat through the browser.

## 2026-12-05 18:32 +0100 — One administrator address per namespace, OpenLIT's ClickHouse host

- After `loaf build` and `loaf run online` on this host: OpenLIT's `DatabaseConfig` and its ClickHouse connector
  name `insight-openlit-clickhouse` instead of `research-openlit-clickhouse`; OpenLIT's and Langfuse's only
  accounts and the login account are `admin@loaf.localhost`; the restored Rauthy-only login image is healthy.
- A new unit test covers the namespace-derived `tls_host`, also with `--namespace`. The standard suite (538, 63
  opt-in skips) and the Compose contract Docker tests pass.
- The Caddy redirect was verified before its removal (302 from `localhost:3100` to `login.localhost:3100`) and is
  no longer in the image.

## 2026-12-05 17:57 +0100 — Insight rename, build step count, Langfuse on dotless domains, orphan removal

- Standard suite after the rename and the later changes: 537 tests, OK with 63 opt-in skips.
- `docker compose config` with and without the research overlay: the collector gets `insight-langfuse-secrets` and
  the `telemetry` network, and with research also `research-key` and `research-control`.
- A real `loaf run online` after the rename failed: `loaf-insight-langfuse-clickhouse-1` and the OpenLIT ClickHouse
  restarted with exit 76 while the orphaned `loaf-research-*` containers held the same volumes; PostgreSQL shut down
  once on its invalid lock file and restarted cleanly, and its `users` table still answers. The orphaned containers
  were stopped (not removed), after which every insight store became healthy. A throwaway Compose project
  confirmed that `up --remove-orphans` removes only the container of a removed service, keeping another profile's
  service and a one-off container.
- The build step count gives 64/64 on the finished `data/logs/build.log`; without crediting exports it gave 59/64,
  as BuildKit showed five shared steps only once.
- The Langfuse patch replaced 39 patterns in the server bundle, 4 in the browser bundle and 2 in zod's package.
  With `LANGFUSE_INIT_USER_EMAIL=admin@localhost`, the upstream image stops with `Invalid environment variables:
  LANGFUSE_INIT_USER_EMAIL`, the patched one starts.
- Not verified: an OIDC sign-in to Langfuse as `<user>@localhost` through the login service; the research gate; a
  new `loaf run` that removes the stopped orphans; the step count during a live build.

## 2026-12-05 17:19 +0100 — Faster lifecycle and status, dashboard proxy sites, step progress, example adapters

- Lifecycle times on this host (WSL2, warm images), before → after: `loaf run online` 18.6 s → about 15.9 s,
  `loaf restart` about 34 s → 26 s, `loaf stop` about 16 s → 9–11 s. A first start with an empty OpenLIT volume
  took 88 s; OpenLIT's ClickHouse alone went 64.6 s → 5.2 s on its first start and 33 s → 1.4 s to stop.
- `loaf status` went 3.9 s → 1.7–1.9 s with the deployment stopped and 3.2 s → 2.3 s with it running. Apart from
  the times, its output was the same.
- The real headers of the example recipe's base model and both adapters (first 24 MB and 4 MB, fetched by HTTP
  range) pass `gguf.adapter_identity`: 198 pairs each, ranks 64 and 32, alpha equal to the rank, F32 tensors.
  Before the fix they failed on `token_embd.weight`. The recipe passes `validate_recipe`. Not run: staging and a
  run with the 4.7 GB model on a GPU.
- New unit tests cover the flipped embedding pair, the dashboard proxy sites and url validation, and the progress
  text with its width limit. The standard suite ran 535 tests, OK with 63 opt-in skips.
- Not verified: the research gate after the controller pin (the run was interrupted); Langfuse and OpenLIT
  sign-in behind a real proxy; whether an existing login service database takes over changed client redirects;
  the progress text during a real build or download.

## 2026-12-05 16:18 +0100 — Progress line during long tests and fixtures

- A new unit test checks both running labels and their 5 s threshold. The progress tests pass.

## 2026-12-05 16:11 +0100 — Test groups by subject and runtime

- `loaf test -v` on this host listed the groups in the new order. The precondition and the eight standard groups
  passed 469 tests without a skip; all 63 skips fell into the six opt-in groups after them (catalog 1, Docker and Debian 41, Open
  Terminal and MCPO 8, research workflow 1, CPU 6, GPU 6).
- The default report showed only the indented `Total` line, then `Ran 532 tests` and `OK (skipped=63)`.
- With `RUN_DOCKER_TESTS=1`, `ComposeContractTests` passed 15/15 after the stage fix.
- Not run: the other opt-in groups. `AccelerationDockerTests` needs no Docker fixture and runs before the
  fixture classes of its group.

## 2026-12-05 16:25 +0100 — Compact default test progress

- The default progress tests pass. Captured output now updates one total line with a trailing status instead
  of printing a line at each group; the terminal layout keeps the separate `OK [in progress]` second line.
- The full suite ran 531 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files.

## 2026-12-05 16:15 +0100 — Aligned test progress counters

- `loaf test -v` shows the suite and total counts in the same columns for 11-case and 531-case totals, with the
  `| ETA` separator. The progress-format tests pass, and the full suite ran 531 tests with the usual 3
  environment-only package errors.

## 2026-12-05 16:05 +0100 — Unified failure output and advisory guides

- The failure-output test checks the `    |` indentation and the `Full output: dist/tests/test.log` line, and
  the KeyboardInterrupt test checks the 130 exit and `Interrupted.` message.
- The full suite ran 531 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files.

## 2026-12-05 15:55 +0100 — Step ETAs, test grouping and interrupt handling

- New tests cover the statusline bar/ETA and the learned moving-average duration, and that `loaf test`
  returns 130 with `Interrupted.` on `KeyboardInterrupt`.
- The regrouped suite reports `Other checkout tests` with 68 tests and no static skips; the `Acceleration`
  group holds the two AMD-only skips, and the Docker research gate sits with the Docker workflows.
- The full suite ran 531 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files. An interrupted `loaf test` printed
  `Interrupted.` without a traceback.

## 2026-12-05 15:20 +0100 — Readability comments across the codebase

- A snapshot of 128 code files was compared after the pass: all Python token streams and all comment-stripped
  non-Python lines are identical, so no code or string changed.
- The fast suite ran 529 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files.

## 2026-12-05 14:45 +0100 — SLOC counter

- `bash -n scripts/slocs.sh` passes. Running it on the checkout counted 137 source files, 31,276 SLOC without
  comments and 32,659 with comments.

## 2026-12-05 14:40 +0100 — Quiet downloads and updated completion

- New tests assert that `download mcpo` and `download research` print their status line and hide the MCPO and
  adapter output without `-v`, while `-v` shows it.
- `loaf completion print` contains `secrets` and `--allow-secrets-printing`; `loaf completion install` updated
  `/home/lukas/.local/share/bash-completion/completions/loaf`.
- The fast suite ran 529 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files.

## 2026-12-05 14:30 +0100 — Test output levels, runtime estimates and loaf secrets

- `loaf secrets` printed the secret labels and their files without values. `-v` refused on a pipe without
  `--allow-secrets-printing`; with the flag it printed the values and omitted the CA, TLS certificate and key.
  The tests also cover login disabled and the permission-without-verbose error.
- `loaf test` showed the overall counter by default, each suite with `-v`, and each case with `-vv`. The
  first-run note counted the estimated cases, and the host factor replaced `n/a`.
- The fast suite ran 527 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files.

## 2026-12-05 14:15 +0100 — Command output levels and the loaf.localhost administrator

- `loaf --dry-run run offline -v` printed the step descriptions without `+` command lines; `-vv` printed the
  Compose commands, including `LOAF_LOGIN_ADMIN_EMAIL=admin@loaf.localhost` and
  `LOAF_LANGFUSE_ADMIN_EMAIL=admin@loaf.localhost`.
- The fast suite ran 522 tests with 84 opt-in skips. Three package tests error only because the local install
  has no editable-install metadata and no installed license files.
- Not run: a live `loaf run` with `-v`/`-vv` against Docker; the Compose output path is covered by the mocked
  launcher tests.

## 2026-12-05 14:05 +0100 — Faster startup and the login administrator from TLS_HOST

- A full `loaf run online` start completed in 13.5 s with every container healthy; the login ready message
  names `admin@localhost`. A `loaf run research` restart completed in 17.7 s. Before, OpenLIT waited about 66 s
  for its ClickHouse container, whose entrypoint ran the init scripts through a temporary server on every start.
  The ClickHouse container now starts in a few seconds on a populated volume.
- Rauthy's bootstrap administrator is `admin@localhost` for the default `tls_host = localhost`. Langfuse's
  validator rejects that address, so its init owner is `admin@localhost.localdomain`; the stack starts and the
  caveat is documented for sharing the account with a real domain.
- The fast suite ran 521 tests with 84 opt-in skips; three package tests error only because the local install
  has no editable-install metadata and no installed license files. The login, documentation, setup and
  deployment tests pass.
- Not run: a first-start ClickHouse init after removing the volume. The first start keeps the 120 s
  healthcheck start period.

## 2026-12-05 13:55 +0100 — Research startup modes, login defaults and Rauthy MFA

- The fast suite ran 521 tests with 84 opt-in skips. Three package tests error because the local install has no
  editable-install metadata and no installed license files; the research, login, readiness, deployment, setup
  and documentation tests pass.
- New fast tests cover the master `manual` mode holding every service back while the hook stays on, the
  services and images each mode selects, and Open WebUI restoring sign-up when the login service is turned
  off. The shipped-values check now follows the working config, which enables login and the research services.
- Not run: a real `loaf run research` with `[research] enabled = manual`, and the email OTP flow, which has no
  SMTP server in this deployment.

## 2026-12-05 13:45 +0100 — Login service over plain HTTP and behind a reverse proxy

- A disposable Rauthy 0.38.0 container with `LISTEN_SCHEME=http`, `PUB_URL=login.localhost:3199`,
  `RP_ID=login.localhost`, `RP_ORIGIN=http://login.localhost:3199` and `COOKIE_MODE=danger-insecure` answered
  `/auth/v1/account` and `/auth/v1/health` with 200 over plain HTTP, also when the request carried
  `Host: localhost:3199`. Its discovery document named `http://login.localhost:3199/auth/v1/`.
- The fast suite ran 520 tests with 84 opt-in skips. Three package tests error in the scratch copy because
  its virtualenv has no editable-install metadata and no installed license files; the login, integration,
  documentation and setup tests pass. A real browser sign-in through Open WebUI with the new default was not
  run, and the running deployment still uses the previous TLS configuration until the next `loaf run`.

## 2026-12-05 13:09 +0100 — Setup status lines

- In a pseudo-terminal, `loaf setup config research-key login-key` in a new standalone project replaced each
  `[working]` line in place with a green `[ok]` and listed the created files below it. A failing
  `test-packages` part showed a red `[failed]`, the log path and the error. The log held each part's output.
- New fast tests cover the log, results, skip reasons, a failed step's tail, `--verbose` and an unwritable
  log location; output from child processes reaches the log. The fast suite ran 516 tests with 84 opt-in
  skips. Four settings-table checks fail and one settings-layer test errors, because the working `config.ini`
  sets `[login]` and the research telemetry, Langfuse and OpenLIT sections to `true`. A real `apt-get` install
  with a sudo password prompt was not run.

## 2026-12-05 12:55 +0100 — Login service in a real browser

Same host as the 10:23 session, with a disposable namespace on its own ports and login subnet.

- **Administrator.** Playwright with Chromium signed in as `[login] admin_email` through the login service.
  Open WebUI gave the role admin and refused the password sign-in and sign-up with 403; its stored login form
  and sign-up were off. Langfuse made the account OWNER of its organisation. OpenLIT listed only the Okta
  provider, made the account its instance administrator and refused a password sign-in with 400.
- **Other accounts.** An account created in the login service with role `user` became an Open WebUI user, a
  Langfuse viewer and an OpenLIT member. An account without a role stayed pending in Open WebUI.
- **Turning it off.** With `[login] enabled = false`, `loaf run` stopped the login service and Open WebUI's
  login form returned. `loaf status` reported the login secret file, certificate and image as OK while enabled.
- **Automated suites.** The fast suite ran 512 tests with 84 opt-in skips. New login tests cover the settings,
  secrets, certificate renewal, runtime files, plans, archive types and the Open WebUI switch. Three
  settings-table checks fail because the working `config.ini` sets the research telemetry, Langfuse and OpenLIT
  sections to `true`, while the guide documents `false`. The Docker suites and a real login backup and
  restore were not run.
- **Finding.** OpenLIT still shows its password form, although it refuses passwords.
  [Active issues](../issues/issues.md)
- `loaf docker rm all --force` removed the test deployment.

## 2026-12-05 11:02 +0100 — Finish the CLI rehearsal and the full badge run

Continued the 10:23 session on the same host, private package snapshot and disposable namespaces.

- **Packaged SearXNG.** The restored standalone deployment started every service except SearXNG, which
  stayed unhealthy because it could not read the owner-only settings file mounted from the bundle. An image
  built from a `0600` settings input with `COPY --chmod=0644` and no bind mount came up healthy.
- **Restored CLI deployment.** With that image, the restored project reported all 15 services running and
  healthy: serving, Open WebUI, Open Terminal, MCPO, SearXNG, the research controller and collector, and both
  telemetry stacks. `loaf research reproduce` reproduced the archived CUDA run with `0` nats drift and
  qualified both operations within the `0.02`-nat conformance limit. A completed run submitted for a pinned
  runner generation replayed after that generation was unloaded, and a new request for the ended generation
  was refused with 409. `loaf docker rm all --force` then removed the deployment's 53 resources.
- **Automated suites.** `loaf test --badges` with every opt-in group, the research gate included, passed
  518 of 518 cases in 1011.9 s. [Badge run](testing.md#2026-12-05-110210-0100--test-badge-run) The fast suite
  in a fresh editable installation of the worktree, including the new SearXNG contract check, passed with
  83 opt-in skips.
- **Still open.** The partial-restore question in the active issues awaits the author's decision. No AMD GPU
  was available for ROCm. [Active issues](../issues/issues.md)

## 2026-12-05 10:23 +0100 — Resolve issues and rehearse setup from the CLI

Verified the fixes on the selected research branch on Debian 13 under WSL2. The system had Docker Engine
26.1.5, Compose 2.26.1 and an RTX 4070 Ti SUPER. Work used a private package-build snapshot and separately
named CLI and automated test deployments.

- **Issue fixes and audit.** Added regression inputs for a running but unhealthy OpenLIT service, a missing
  research volume, an adapter whose bytes change without changing its size, a pinned generation that ends
  while the job is queued, an idempotency retry after the runner and manifest disappear, incomplete results
  with identical observed margins, and backup-based setup with missing wheels. The fast suite passed 430 of
  493 tests, with 63 opt-in skips. A real network-disabled Compose service showed `FAIL OpenLIT` while
  unhealthy. A second check confirmed that status left the missing research volume absent.
- **Engine 28 workspace check.** All seven Open Terminal cases passed on Docker Engine 28.5.2 and Compose
  2.40.3 with the fixed test fixtures. The isolated nested daemon had cgroup delegation for the workspace
  CPU and memory limits.
- **Release fixture.** The standard `release_handoff.py` passed with a standalone executable and `.deb` from
  the private snapshot in 137.6 s. The nested destination started with no images, volumes or internet route;
  setup installed the saved test wheels, restore replayed the saved chat, and the Debian launcher verified the
  same archive. The corrupted-model check still reported a readable store and failed inference.
- **CLI-only setup.** Started with `loaf --help`, `setup --help`, `version`, `status`, and subcommand help.
  The first project inherited a system model list, and the old download error suggested repeating the same
  command without identifying the missing model-list entry. A project-local settings layer and the corrected
  bundled list pulled Granite and the research model. The project built and launched Open Terminal, MCPO,
  SearXNG, Langfuse and OpenLIT with the CPU/GPU choice visible in the command output. The CUDA reference
  experiment qualified both operations.
- **Restore layer regression.** The CLI rehearsal's full archive verified. Its first restore into an empty
  project saw the host's default terminal key despite the archived project opting out of system settings.
  Restore now resolves the settings from the archived layer selector before matching keys. The system key
  retained its original modification timestamp. All 67 transfer and documentation unit tests passed.
- **Open design question.** A restore error after one of several research volumes is applied can leave state
  that a retry regards as populated. The active issue records the choice between resumability and rollback.
  No physical AMD GPU was available for a ROCm inference rerun. [Active issues](../issues/issues.md)

## 2026-12-05 09:53 +0100 — Verify the research branch since v0.11.0

Scope covered `v0.11.0` (`5af9de2`) through the selected research tip `39af680`, followed by the
author-requested change to the reference experiment's tolerances. The host ran Debian 13 on WSL2,
Python 3.13, Docker Engine 26.1.5 and Compose 2.26.1. It used a Ryzen 9 7950X3D and an RTX 4070 Ti SUPER
with driver 610.88. A fresh editable installation and disposable Compose namespaces were used for the runs.
The images were built from the research tip with the pinned Langfuse 4.92, OpenLIT 2.2.0 and Collector 0.166.0 inputs.

- **Automated suites.** The badge run passed 500 of 501 discovered cases. All six CPU model cases and six
  NVIDIA model cases passed, as did Open Terminal, MCPO, and the model catalog. The sole skip was the
  separate research gate. The Python 3.10 baseline passed 393 cases, with 96 skips for unsupported or
  opt-in checks. [Badge run](testing.md#2026-12-05-101045-0100--test-badge-run)
- **Reference limits.** The original CPU gate failed at `0.000782486` nats on `cpu-zen4` because it allowed
  `0.0001` nats against the pinned reference. The shipped CUDA sweep completed at `100% GPU` on
  `cpu-zen4+cuda` but exceeded the old `0.01`-nat tolerance with `0.0162071` nats, so the controller
  withheld qualification. Both used llama.cpp `b1-f5e6915c2`. The revised limits are `0.001` nats for
  the CPU gate and `0.02` for experiment conformance. The reproduction limit remains `0.0001` nats.
  With the revised limit, the CUDA sweep qualified both operations at the same `0.0162071`-nat deviation
  while six ordinary streams matched their reference. CUDA reproduction drifted by `0` nats. The loopback
  API refused missing and incorrect keys, enforced qualification, replayed an idempotent submission after a
  controller restart, and cancelled a run. Exports followed the `--with-raw` setting. An independent research
  stop kept both serving containers and ordinary generation available. The online CUDA profile also passed
  conformance. Switching research off removed its services and listener while base-model inference continued.
- **Managed CPU research.** A diagnostic rerun using the original manifest's documented `0.01` tolerance
  completed the entire workflow. It kept six ordinary streams and serving container IDs stable, checked
  dispatcher refusals and cache policy, found 18 matching measurements per destination and 18 linked
  Langfuse scores, ran all five dashboard queries, and verified a chat trace without message text in each
  destination. During an OpenLIT outage, the local result and Langfuse export survived and status reported
  dropped OpenLIT spans. A second namespace reopened the archived Langfuse observations and reproduced
  the experiment within `0.0001` nats. The repository's full CPU research gate also passed with the revised
  limits in 250.448 s.
- **Automatic startup and OpenLIT recovery.** Both destinations started automatically with CPU serving and
  received 18 matching observations. During a Langfuse outage another sweep completed, ordinary inference
  continued and OpenLIT received all 18 measurements. Restoring OpenLIT into a fresh namespace recovered
  the rows from both runs and the matching `0600` credential file. Chromium imported the shipped dashboard
  through the OpenLIT UI, rendered all five panels with real data and found the dashboard after restore.
- **Packaging and handoff.** The standalone, wheel and Debian builds succeeded. The rebuilt wheel and
  Debian package both carry the revised reference experiment. Debian 12 and 13 passed install,
  installed-suite and purge checks. The unmodified handoff fixture failed at `loaf download`
  because its chat-only model list omits the enabled research recipe's weights. With research disabled in the
  temporary fixture, the disconnected default setup exposed missing test wheels. After preparing the pinned
  wheel cache, the standalone transferred into an empty Docker 28.5.2 daemon with no external network,
  recovered the saved conversation, generated a follow-up and rejected intentionally corrupted model
  weights. The Debian CLI also verified the archive in the disconnected fixture. Its forced package
  install with unsatisfied Docker dependencies blocked subsequent APT in the combined fixture.
- **Readiness audit.** `loaf status --cpu` created an unlabeled research volume in an empty namespace
  when the research image was present. A missing-volume check before the probe would avoid the write.
  The earlier issue about reporting `OK` for unhealthy research services is still open.
- **Open WebUI terminal regression.** The stored `Terminal` preset became `Open Terminal` after a real
  restart, with the other stored fields preserved. With a one-workspace limit, a new chat's folder write
  was refused while the saved chat had a running command. When the saved chat went idle, the write
  succeeded immediately. Reopening the parked chat restored its working directory and files.
- **Engine 28 workspace check.** The original terminal fixture on Docker 28.5.2 and Compose 2.40.3 was
  refused because it set `start_interval` without `start_period`. Adding a start period in the disposable
  test fixture let the provisioner start. The nested daemon's default cgroup parent was in threaded mode,
  so runc then refused to apply the workspace's CPU and memory limits. Delegating controllers inside the
  nested daemon let six cases pass. The online cold-restart subcase briefly counted three workspace networks
  for two running workspaces. Both connected and offline profiles passed on a focused rerun with a bounded
  check for cleanup completion. The Engine 26 suite used the documented legacy bridge test setting.
- **Coverage limits.** The host has no AMD GPU, so the ROCm inference and research paths lack physical
  hardware evidence. The WSL2 ROCm preflight refused to start without `librocdxg.so` and `dids.conf` and
  left the namespace empty. The disconnected transfer exercised a separate daemon on the same host.

[Open findings](../issues/issues.md#problems-to-resolve-do-not-remove-header)

## 2026-12-04 15:05:59 +0100 — Recheck managed research

- Re-ran the fast suite with the model catalog enabled. It reported 428 passes and 62 skips in 32.802 s. All 37 core Docker cases passed in 46.897 s. Both runs used the current `llm-research` working tree.
- Checked the earlier logs for the complete managed research gate, the Debian 12 and 13 install and purge checks, and the terminal restart retry. Those checks passed in the previous run. The standard Debian harness still expects committed settings. This recheck used the existing live-gate evidence and did not rebuild the managed images.
- Confirmed the listed experiment containers, networks and volumes were absent, and the default image tags and pinned collector tag were present.
- Found a status reporting gap. A temporary isolated container with a failing health check appeared in `docker compose ps --status running` as `running unhealthy`. The readiness query asks for service names only. Passing those names to the research reporter yielded `OK OpenLIT`. The disposable container was removed. [Open issue](../issues/issues.md#problems-to-resolve-do-not-remove-header)

## 2026-12-04 15:01:23 +0100 — Verify managed research services on llm-research

Scope covered the remote `main` tip `65062ea`, already incorporated by `3cb1808`, and the working tree on
WSL2 Debian with four CPUs, 7.7 GiB of RAM, Docker Engine 26.1.5 and Compose 2.26.1. The managed-image
build and live checks used disposable namespaces, Langfuse 4.92, OpenLIT 2.2.0 and Collector 0.166.0.

- **Startup.** `loaf run research` started the manual selection beside existing CPU serving. An automatic
  startup brought both destinations and the collector up with serving. Setting the master switch off and
  running offline again stopped the research containers and removed the dispatcher listener. Langfuse's
  worker needed an explicit loopback bind for its health check. Redis's probe now authenticates and expects `PONG`.
- **Delivery.** The CPU fixture delivered 18 matching measurements to each destination and 18 matching
  Langfuse scores linked to their observations. OpenLIT stored labelled `llamacpp:predicted_tokens_seconds`
  samples. The pinned app exposes score subjects through the v3 read API.
- **Ordinary chat and outage.** An authenticated WebUI chat produced one trace in each destination, with
  message content omitted. With OpenLIT stopped, the next sweep completed locally, ordinary generation
  matched its reference, Langfuse received all 18 measurements, and `loaf status` warned about OpenLIT drops.
- **Managed research gate.** Passed in 399.895 s with the reference model and adapter cached after verifying
  their SHA-256 digests. Normal download and staging commands used those caches. Six concurrent streams
  matched their reference and serving container IDs held. The cold Langfuse restore reopened the original
  observations with the archived credentials. Reproduction in the second namespace had drift at most `1e-4` nats.
- **Dashboard.** Chromium imported the shipped JSON through OpenLIT's **Import layout** menu. All five
  queries ran against the actual ClickHouse schema and returned rows with the reference experiment loaded.
- **OpenLIT recovery.** The `research-openlit` archive verified and restored into an empty namespace. Both
  restored volumes matched their saved files and links by content. The SQLite database passed `quick_check`,
  and the restored credentials matched and had mode `0600`.
- **Automated baseline and catalog.** `loaf test --badges` discovered 490 cases, with 428 passing and 62
  opt-in skips. The targeted documentation, research and transfer run passed 102 cases.
- **Other Docker suites.** The 37 core Docker cases, all six CPU model cases, MCPO's disconnected workflow,
  and the model catalog passed. Open Terminal passed 36 of 37 cases on Engine 26 with the documented legacy
  bridge option. The restart case inherited the shipped research setting without creating a key. The fixture
  now explicitly disables research, and the isolated rerun passed in 76 s.
- **Debian packaging.** The standard harness builds with committed defaults and stopped because the branch's
  new settings are still in the working tree. A build with `--default-config-dir` using the working settings
  exposed missing research-key initialization on fresh installs. The rebuilt package passed the repository's
  install, installed-suite and purge checks on clean Debian 12 and 13 containers. The installed runs each
  discovered 489 tests and skipped 85. The package contains the dashboard, collector and Apache license text.
- **Cleanup.** The listed `rx` and `g2` experiment resources and the disposable verification deployments were
  removed. The default image tags and the pinned Collector 0.166.0 image remained available.
- **Limits.** The NVIDIA prerequisite failed on this CPU-only host. Native Docker Engine 28 workspace
  isolation, CUDA and ROCm research qualification, and transfer onto a second physical host were outside
  the verified environment.

The audit revisited credential publication, archive validation, startup ordering and the test fixture's API use.
It found that a failed restore must preserve existing credentials and that two restored services must use
different credential paths. The implementation validates both cases before writing volumes. Source notices
cover the pinned observability components and the OpenLIT ClickHouse image contains the Apache license text.

| Requirement | Implementation | Check |
| --- | --- | --- |
| R-RES-7. The master switch disables the dispatcher and research services. | `cli.plan`, `research.mode`, `compose.research.yml` | Automatic startup and master-disable smoke check |
| R-RES-8. Each measurement reaches both trace stores and has its matching Langfuse score. | `collector.py`, `otlp.py` | Managed Docker gate compares 18 per destination with local margins |
| R-RES-9. Runner metrics and dashboard widgets use OpenLIT's actual schema. | Dispatcher metrics, collector Prometheus receiver and `openlit-research.json` | Live metric rows, browser import and widget queries |
| R-RES-10. Restoring database state preserves matching credentials and refuses conflicting ones. | `transfer.restore`, `restore_research_secret`, `research.parse_secrets` | Credential failure regression and volume restore |
| R-RES-11. Chat text is opt-in and one destination outage leaves the other destination and serving usable. | `otel_chat_traces.py`, collector’s separate exporter queues, controller result persistence | Authenticated WebUI chat and OpenLIT outage in the managed gate |

## 2026-12-04 13:26:31 +0100 — Verify gate 2: the telemetry collector with Langfuse and OpenLIT (branch llm-research)

Scope: the same host and the `rx` scratch deployment (CPU, the terminal server on, MCPO and web search off), with
`loaf/research:rx` built from the checkout. Langfuse 4.92 and OpenLIT 2.2.0 ran as experiment-only Compose
projects with their telemetry off on the shared network `g2-otel`, about 1 GB of RAM together.

- **Delivery.** Through the loaf-managed collector, `adapter-margin` delivered 19 spans to each destination.
  - Langfuse (`/api/public/v2/observations` by session): 18 generations with item IDs `glass/base/1` …
    `time/adapter/3`.
  - OpenLIT (`otel_traces`): 18 arm spans.
  - Every margin equals the run's local `result.json` (difference 0).
- **Destination failures.**
  - `docker kill` of `openlit` during a run: the run completed, Langfuse got all 18 items, and the collector
    dropped OpenLIT's 19 spans after its 30 s of retries.
  - `docker kill` of `langfuse-web`: the same with the roles swapped.
  - Collector stopped: the run completed, and `telemetry.json` recorded the name resolution error.
  - Ordinary generation kept answering throughout.
  - `loaf status` reported "WARN Telemetry collector — running; langfuse sent 38, dropped 0; openlit sent 19,
    dropped 19".
- **Privileges**: `otelcol` ran as uid 65534 with empty CapEff and CapPrm. The container environment held no
  authorization.
- **Toggle**: with `[telemetry] enabled = false`, `loaf run research` removed the running collector and recreated
  the controller without the collector endpoint or the telemetry network.
- **Gate test**: `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1 LOAF_TEST_RESEARCH_TAG=rx` ran
  `tests/test_docker_research.py`: 1 test, passed in 573 s. Its first attempt found a real defect: the collector
  refused `retry_seconds = 5`, which is shorter than its fixed 15 s longest pause. The pauses now fit the retry time.
- **Fast suite**: `loaf test` ran 485 tests, all passed, 63 skipped.
- **Skipped**: Langfuse scores through the collector (not offered), OTLP metrics (no producer yet), OpenLIT
  dashboard panels, GPU.

## 2026-12-04 12:40:00 +0100 — Verify research contracts, gate 1 and the terminal fixes (branch llm-research)

Scope: the WSL2 host (4 CPUs, 7.7 GB RAM, no GPU), Docker Engine 26.1.5, Compose 2.26.1. A scratch copy of the
working tree with namespace `rx` used the CPU overlay, the terminal server on, and MCPO and web search off.
Experiment images derived from the earlier `rx` builds carried the changed scripts. The model was
`hf.co/ggml-org/stories15M_MOE:F16` with llama.cpp `f5e6915c2`. This is development verification. The test phase
of the workflow (`loaf test` and the Docker suites) and the audit follow the author's review of the
[iteration summary](../proposals/done/llm-insight.md).

- **Terminal issues.**
  - Headless Chromium (Playwright 1.57) against Open WebUI v0.13.4 reproduced "Failed to load recent folders"
    and the 503 "This account already uses 1 terminal workspaces" with `max_workspaces_per_account = 1`.
  - With the changed provisioner, the folder picker of a new chat saved its selection (`files/write` 200, no
    toast), and the parked chat resumed with cwd `/home/chat`.
  - `/api/v1/terminals/` listed the stored connection as "Open Terminal" after a restart.
  - Implementation: `provisioner.py` `lease`, `idle` and `reclaim_idle`; `mcpo_connections.py`
    `sync_terminal_connection`.
- **Unit checks**: `tests.test_research` (29), `tests.test_terminal_server` (37, 7 skipped), `tests.test_mcpo`
  (21, 1 skipped), `tests.test_documentation` (7) and `tests.test_config` (25) passed.
- **Conformance and capabilities.**
  - `adapter-margin`: maximum deviation 3.6e-7 from the pinned margins, which qualified `score.logprob/1` and
    `serve.lora.scale/1` on `b1-f5e6915c2` / `cpu-haswell`.
  - Live API v2 checks: 202 and a replay with the same `Idempotency-Key`; 409 for another body and for ended
    generation `1-1`; 422 for `train.lora/1` and an unknown digest.
  - The dispatcher answered 400 for `adapters: {}`, an unknown SHA-256 and `lora: []`, 403 for
    `POST /lora-adapters` and 410 for an ended runner.
- **Gate 1**: `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1 LOAF_TEST_RESEARCH_TAG=rx` ran
  `tests/test_docker_research.py`: 1 test, passed in 180 s. It covers conformance within 1e-4, six identical
  streams during the sweep, unchanged container IDs, the dispatcher's refusals, and a reproduction after
  restoring `models`, `research` and `research-runs` into a second namespace (drift within 1e-4). No resources
  were left behind.
- **Training, conversion and rollback**:
  - The PyTorch and llama.cpp margins of the official adapter differed by at most 3.3e-3. The pinned converter
    reproduced all 86 tensors of the shipped adapter byte for byte.
  - A rank-8 LoRA trained in 286 s on CPU, was staged as a local file, and hot-reloaded. Its margins differed
    from PyTorch by at most 2.4e-3.
  - Removing its recipe and staging again removed it, and the next run reloaded the runner with one adapter.
- **Serving overhead**: medians of 357–390 tokens/s with research disabled, 358–360 armed idle, 263 during
  sweeps. Runner peak RSS was 102, 119 and 282 MB.
- **Research toggle**: `loaf restart offline --cpu` after `[research] enabled = false` stopped the running
  controller. Before the Compose change it failed with "no such service: research-controller". It also worked
  without a key file.
- **Skipped**: GPU runners; gate 2 (collector, Langfuse, OpenLIT); the training job API; SEAL; `loaf test` and
  the other Docker suites; restore on a second physical host.

Traceability of this iteration's research requirements (identifiers local to this record):

| Requirement | Implementation | Verification |
| --- | --- | --- |
| R-RES-1: a measurement names every loaded adapter with an explicit scale. | `research-dispatcher.py` `bind_adapter_scales` | `DispatcherTests` (scale vector tests); gate 1 refusals |
| R-RES-2: ordinary chats stay on the base model during research. | Hook at scale 0; 409 for a nonzero global scale | `test_a_nonzero_global_scale…`; gate 1 identical streams |
| R-RES-3: no measurement uses another request's cache. | Forced `cache_prompt: false`; 502 on `cache_n` | `test_a_nonzero_global_scale_or_a_reused_cache…`; gate 1 `cache_n` = 0 |
| R-RES-4: only finite, fitting conventional LoRA adapters are staged. | `gguf.check_finite`, `adapter_identity`, `client.stage` | `StagingTests` (3); live staging |
| R-RES-5: a retried submission never starts a second run. | `Jobs.submit`, table `submissions` | `test_v2_submissions_pin…` (restart included); live replay |
| R-RES-6: an operation counts as qualified only where its fixture passed. | `conformance`, `Store.qualify`, `requires` | `test_a_conformance_fixture…`, `test_a_required_operation…` |
| R-TRM-1: a new chat's folder menu works at the account limit. | `provisioner.py` `lease` | `test_an_account_at_its_limit…`; Chromium reproduction |

## 2026-12-03 14:10:00 +0100 — Verify live model research on the CPU host (branch llm-research)

Scope: a scratch project with namespace `rx`, research enabled, the terminal server, MCPO and web search off,
`loaf build` with the current Ollama image as external base, Docker Engine 26.1.5, Compose 2.26.1, no GPU.
Model `hf.co/ggml-org/stories15M_MOE:F16` pulled through Ollama; recipe `stories15m-moe-shakespeare`.

- `loaf download research` downloaded and staged the adapter (43 LoRA pairs fit); a second run downloaded
  nothing. `loaf run offline --cpu`, `loaf run research` and `loaf status --cpu` reported the staged adapter,
  the dispatcher and the controller as OK.
- `loaf research submit adapter-margin --wait`: margins −4.378604 (base), −0.965217 (0.5), +6.470801 (adapter)
  for "Look in thy glass", spread 0; `reproduce`: drift 0. Six WebUI streams through Ollama during two runs were
  identical to the reference; the Ollama and WebUI container IDs did not change across `run`, `restart` and
  `stop research`. `restart offline` stopped the controller; `run offline` kept it.
- The dispatcher returned 401 without the key, 403 for `POST /lora-adapters` and `POST /props`, 410 for an
  ended runner and 400 for empty, unknown or duplicate adapter IDs.
- `backup research` and `backup research-runs` passed `backup --verify`; restore on another host was not run.
- OTLP export reached Langfuse 4.92 (experiments, items, generations and scores) and OpenLIT 2.2.0
  (`otel_traces`). Results and the WebUI telemetry comparison are in the
  [research summary](../proposals/done/llm-insight.md#evidence-that-shaped-the-design).
- Skipped: GPU runners, a research Docker suite in `loaf test`, restore of the new types on a second host.

## 2026-12-02 23:54:56 +0100 — Verify the Debian package test with committed defaults

Scope: `RUN_DOCKER_TESTS=1 python -m unittest tests.test_debian` on the WSL2 development host.

- In the checkout, where `config/config.ini` is uncommitted, the installation test fails at once with
  "Commit config/config.ini first". The control-field test still passes.
- In a scratch copy of the checkout, with `config/config.ini` committed, the installed suite passed on Debian 12
  and 13. The script then stopped at "missing code signature warning" because it expected the old warning text.
  With the script corrected, both tests passed (2/2) on Debian 12 and 13.
- Follow-up: commit `config/config.ini` and rerun `loaf test --badges` to refresh the CLI baseline badge.

## 2026-12-02 23:43:09 +0100 — Verify the combined CPU and GPU model workflow run

Scope: `RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 RUN_GPU_TESTS=1 loaf test --badges`. The terminal, catalog and MCPO
options were off. The run used the WSL2 development host with NVIDIA GPU access, Docker Engine 26.1.5 and
Compose 2.26.1; `loaf test --check-deps` reported every suite ready.

- Model serving and transfer on CPU: 6/6 passed. On GPU: 6/6 passed in the same run, after the CPU group.
  The [test run record](testing.md) shows Docker 43/43 (including the CPU workflow) and GPU inference 6/6.
- Without Docker, collection gives 12 active model cases with both flags and 6 with one; only the GPU class
  adds the NVIDIA precondition.
- Failed: `test_debian` on Debian 12 and 13, counted in the CLI baseline (370/371). The package embeds the
  committed `config/config.ini` by design. The installed suite failed on exactly the six settings that are
  uncommitted in the working tree: `max_workspaces`, `max_workspaces_per_account`, `root` and the three
  `code_signature` keys. Follow-up: rerun `test_debian` after committing `config/config.ini`.
- Fast suite and documentation checks pass.

## 2026-12-02 23:23:52 +0100 — Verify the restore cleanup fix and the refactoring

Scope: the working tree after the changes in the development record entry of the same time, on the WSL2
development host.

- Fast suite: 444 tests, all passing, 56 opt-in skips; the CLI baseline is recorded with `loaf test --badges`.
  Documentation checks pass.
- Restore cleanup:
  - The new test passes with the new script. Against the previous script it fails at `web.search.enable`,
    which reproduces the reported bug.
  - The final script ran with `python3 -c` in the local `loaf/open-webui:latest` image against a bind-mounted
    test database. It removed only loaf's terminal and MCPO entries; `web.search.*`, the administrator's own
    connection and the model's own tool stayed.
- Equivalence of the refactoring:
  - `cli.py`, `transfer.py` and `config.py` show no changed string constants besides docstrings and the moved
    cleanup script. Each handler passed a free-name check.
  - `SECTIONS`, the default settings, the shipped and packaged settings, and their Compose variables are
    equal to the previous `config.py`. Only the key order inside each section differs, and only lookups use
    `SECTIONS`.
  - The new `--attach` test passes on the code before the refactoring and fails on the prototype slip that lost
    `restore --dry-run --attach --import`'s log mode.
- Not run: the Docker and network-bound MCPO suites. The terminal and MCPO cleanups in a real restore are
  covered by the fake-Docker transfer tests and the image check above.

## 2026-12-02 23:16:55 +0100 — Evaluate the high-risk complexity items with prototypes

Scope: the four high-risk items of the complexity audit, each prototyped in a temporary copy of the working
tree. The repository itself is unchanged. Each copy used the checkout's `.venv` with `PYTHONPATH` set to the
copy's sources.

- Baseline in a copy: 440 tests, 56 skipped, 3 `test_package` errors caused by the copy's package metadata.
  Every prototype kept exactly that result.
- Coverage: a `sys.monitoring` line tracer measured the fast suite's statement coverage: `cli.main` 87 %,
  `setup_command` 95 %, `transfer.backup` 76 %, `transfer.restore` 78 %.
- Checks beyond the suite:
  - free-name analysis of each extracted handler;
  - comparison of all string constants of `cli.py` before and after;
  - equality of `SECTIONS`, the default Compose variables and the loaded shipped settings for the
    declarative configuration prototype;
  - the new WebUI cleanup script run with `python3 -c` in the local `loaf/open-webui:latest` image against
    a bind-mounted test database.
- Found: restoring `webui` from a backup that leaves out MCPO resets the stored web search settings,
  reproduced against a temporary database. Recorded as [active issue 1](../issues/issues.md).
- The verdicts per item are in the [complexity audit](../issues/issues.md#complexity-audit).
- Not run: the Docker and network-bound MCPO suites for the transfer prototypes.

## 2026-12-02 22:51:50 +0100 — Verify the fixes for audit issues 1–13

Scope: the working tree after the fixes, on the WSL2 development host with Docker Engine 26.1.5 and
Compose 2.26.1. The host's shared `loaf` deployment was not touched.

Implementation checked by new or changed tests:

- Settings: the [settings table](../configuration.md#settings-and-shipped-defaults) against
  `config/config.ini`; the compose fallbacks for `max_workspaces`, `max_workspaces_per_account` and
  `root`; run and restart notes; refusal of `auth = false` on a non-loopback address.
- Signing (`test_signing`, with OpenSSL): integrity passes with any valid key, authentication only with the
  pinned key; `code_signature_fail_allow`; `setup signature-key` pins only the key that signs the
  installation, keeps a different pin without `--force` and rejects non-PEM downloads.
- Transfer: links inside a volume and absolute links inside a `users` home pass; links of an account
  folder, above or into another volume fail. `restore --archive -` and `backup --verify` read a piped
  archive from standard input and from a FIFO; a wrong `--sha256` changes nothing; a second read of a pipe
  is refused.
- Root: another user's project needs `--allow-root`. Locks: `0660` in the `docker` group for a member.
- Terminal provisioner: proxy CSP sandbox and `nosniff`, account user names and sudo, per-account slots
  below the total, and the sweep of deleted accounts. The systemd unit's section order.

Results:

- Fast suite (`python -m unittest discover`): 441 tests, all passing, 56 opt-in skips. The CLI baseline ran
  with `loaf test --badges` and is in the [test run record](testing.md). Documentation checks pass.
- Docker terminal tests (`RUN_TERMINAL_SERVER_TESTS=1`) ran against a disposable image
  `loaf-review/open-terminal:test`, the local `loaf/open-terminal` image with the changed
  `provisioner.py` and `runner.py` copied in, so the shared image stayed as it was. All 7 passed. Observed:
  commands run as UID 1000 named after the Open WebUI account (`alice-smith`), `sudo -n true` is refused,
  `sudo apt` installs a package, and chat files survive a cold restart.
- Audit of the diff: the restore and verification reports named a piped archive `-`; they now say
  "standard input". The terminal guide now states that `sudo dpkg` still gives root inside the container,
  so `root = false` is least privilege for everyday commands, not a boundary.
- Before the suite, `.venv` held stale editable metadata (0.8.1); `loaf setup editable` refreshed it to
  0.10.0, which fixed the `THIRD_PARTY_NOTICES` comparison.

Not run, as follow-up checks:

- Building and installing the Debian package, so the `postinst` permission changes are untested on a host.
- The release workflow with a `LOAF_SIGNING_KEY` secret, a published `loaf-signing-key.pem` and
  `loaf setup signature-key` against it.
- A rebuilt `loaf/open-terminal` with `loaf build` and an end-to-end chat through Open WebUI in both root
  modes; an XSS attempt through Open WebUI's file viewer.
- AMD hardware, unchanged from earlier entries.

## 2026-12-02 21:10:49 +0100 — Independent security and use-case audit

Scope: an independent review at `f09bb9f` on the WSL2 development host with Docker Engine 26.1.5,
Compose 2.26.1 and the installed `loaf` 0.10.0 Debian package. The review covered:

- The launcher and its configuration layers, and the terminal provisioner and its Open WebUI and Open
  Terminal counterparts, which were read from the local `loaf/open-webui` and `loaf/open-terminal`
  images.
- Backup member validation, setup's APT steps, the Debian maintainer scripts, signing and the
  integrations.
- Misuse runs, as dry runs only: unusual paths, namespaces and timeouts, and projects that share the
  system deployment's namespace.

Results:

- 12 new [active issues](../issues/issues.md#problems-to-resolve-do-not-remove-header), numbered
  2–13, with severities, evidence and proposed fixes.
- Reproduced: issue 3 with dry runs from a scratch project; issue 7 by calling
  `validate_volume_payload` on generated tars; issue 11 against Compose itself with an empty project.
- Issues 2, 4, 5, 6, 8, 9, 10 and 12 come from code and configuration reading.
- Fast suite with `python -m unittest discover`: 432 tests, 1 failure, 56 skipped. The failure is
  `test_package`, which compares `THIRD_PARTY_NOTICES.txt` with the stale editable install in `.venv`
  (issue 13). Documentation checks run after these record changes.

Not run:

- Live serving, backup or restore, to leave the host's shared `loaf` deployment untouched.
- Anything that needs `sudo`.
- An end-to-end XSS run through Open WebUI's file viewer for issue 5.

## 2026-12-02 16:19:59 +0100 — Verify the Debian template and committed package defaults

- `loaf package --dry-run` and `loaf package debian` reported "config/ at Git commit 911019e; uncommitted
  changes in config/ are not packaged". At that point `config/config.ini` had a staged, uncommitted move
  of `gpu_backend`.
- The built `loaf_0.10.0+build.5_all.deb`:
  - Its embedded defaults match `git show HEAD:config/config.ini` except the normalized `models_file` line.
  - Its `/etc/loaf/config.ini` follows HEAD's order, not the staged one.
  - It has no active setting and lists every new key commented with its default.
  - It marks the defaults of `ollama_image`, `webui_image` and `apt_source_file` among their alternatives,
    and shows `secret_file = /etc/loaf/terminal-server.key`.
- New tests cover the template output, the setting coverage of the shipped defaults, and the committed,
  explicit and untracked default sources. Fast suite: 433 tests, all passing, 56 opt-in skips.
  Documentation checks pass.
- Not run: installing the package, which needs sudo, and a release tag build.

## 2026-12-02 16:03:48 +0100 — Verify the AMD status section, status runtime and AMD-capable GPU tests

Scope: WSL2 development host without an AMD GPU; the default deployment (CUDA 12 images) for runtime;
temporary projects with `gpu_backend = rocm` for the AMD section.

- Status runtime on the default deployment, three runs: 1.89 s, 2.06 s and 2.11 s, against 2.91 s before.
  Same sections, lines and order.
- AMD section with the real CUDA image as the probe target:
  - Without ROCDXG: FAIL for the host files, SKIP for the probe, and the test suite table listing the files.
  - With an empty fake ROCDXG: OK for the four host files, FAIL "ROCm runtime … missing" and FAIL "discovered
    no ROCm GPU (found cpu)" with the `-v` hint.
  - With `-v`: each host file, the visible GPUs and the discovery log lines.
  - The ROCm probe took 0.91 s.
- `loaf test --check-deps`: "GPU inference (NVIDIA CUDA) — missing: nvidia-smi, NVIDIA GPU access" with the
  default settings; "GPU inference (AMD ROCm) — missing: …/librocdxg.so, …/dids.conf" with ROCm settings.
- `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1 GPU_BACKEND=rocm`: the precondition "AMD ROCm GPU in Docker" failed
  in 0.4 s with the missing files, before any download.
- Fast suite: 431 tests, all passing, 56 opt-in skips. Documentation checks pass.
- Not verified: the GPU model workflow on an AMD GPU.

## 2026-12-02 15:17:47 +0100 — Re-verify ROCm after the specification and warning updates; Docker cleanup

- Fast suite: 430 tests, all passing, 56 opt-in skips. `test_acceleration` with `RUN_DOCKER_TESTS=1`: 9 pass,
  1 skipped, because the recipe test needs the deleted upstream ROCm image (it passed at 15:09).
  Documentation checks pass.
- With the installed launcher on this WSL2 host, dry runs selected `compose.rocm-wsl.yml`, or
  `compose.cpu.yml` with `--cpu`. A real `run offline` without ROCDXG was refused with the missing
  `librocdxg.so` and `dids.conf`, and created no containers.
- The CI failure from the GitHub Verify log is the test fixed at 15:09. `tests.test_debian` passed on
  Debian 12 and 13 then; the code has not changed since.
- Docker cleanup for the default deployment (`loaf`, CUDA 12 recipe):
  - Removed the upstream images `ollama/ollama:0.40.18-rocm` and `ollama/ollama:0.40.18`,
    `debian:12-slim` and `debian:13-slim`, all pulled during this session's builds and tests, plus the
    superseded untagged Open WebUI image with its stopped `loaf-open-webui-online-1` container, and the
    2.9 GB build cache. About 11.3 GB freed.
  - Kept the six `loaf/*:latest` images, all four volumes with models, chats and terminal folders, the
    project networks and the other stopped deployment containers.
  - The next `loaf build` or `loaf upgrade` pulls the base images again, so build while connected.

## 2026-12-02 15:09:00 +0100 — Verify ROCm serving without AMD hardware

Scope: ToDo AMD item on the WSL2 Debian 13 host (Intel HD Graphics 630, `/dev/dxg` and DXCore present, no
KFD, no ROCDXG, no AMD GPU). Development ran in a plain copy of the checkout with its own virtualenv; the
verified files were then copied into the checkout. Live tests used the namespace `loaf-amdtest`, removed
afterwards.

- **Checkpoint A** (after iteration 6): the copy's fast suite passed, and dry runs selected
  `compose.rocm-wsl.yml`, `compose.rocm.yml` or, with `--cpu`, `compose.cpu.yml`.
- **Checkpoint B** (after iteration 9), live:
  - Image: the `loaf-ollama-rocm` recipe built at 2.97 GB, against 3.3 GB upstream.
  - `docker compose config` with each overlay: no NVIDIA reservation or `gpus`; AMD devices,
    `OLLAMA_VULKAN=0` and, for WSL2, the three read-only binds.
  - WSL2 without ROCDXG: `loaf status` reported FAIL naming `librocdxg.so` and `dids.conf`;
    `loaf run offline` stopped with exit 1 before any Compose command.
  - WSL2 with an empty fake ROCDXG: the container started with `/dev/dxg` and the three binds. Ollama's HIP
    discovery crashed and Ollama reported `library=cpu`. `loaf run offline` then exited 1 with "discovered
    no ROCm GPU (found cpu)" and the discovery lines; `loaf status` reported the same from its probe.
  - Native platform without `/dev/kfd`: the run was refused before any change.
  - `loaf run offline --cpu` with the ROCm image served; `Granite-4.0-H-350M` answered "OK" with
    `ollama ps` showing `100% CPU`. `loaf restart` kept CPU serving.
- **After the merge into the checkout:**
  - Fast suite: 430 tests, all passing, 56 opt-in skips. It needed one `loaf setup wheels editable`,
    because the installed package metadata held the old notices.
  - `test_acceleration` with `RUN_DOCKER_TESTS=1`: 10 cases pass, including the recipe build, contents
    and CPU-only discovery, and the overlay rendering.
- **Opt-in Docker suite** (`RUN_DOCKER_TESTS=1`): 436 tests, 2 failures with one cause, which predates the
  AMD work. `test_setup_writes_the_default_configuration_into_the_selected_directory` ran the real default
  setup parts, and with them Docker and toolkit caching, because that test did not mock them. In the
  network-less Debian package containers this failed. On the development host it had downloaded packages
  into a temporary project unnoticed. The test now mocks the host parts. `tests.test_debian` then passed
  (2 cases, Debian 12 and 13).
- Not verified: discovery and GPU offload on AMD hardware, native or WSL2, and the opt-in GPU, CPU-model,
  Open Terminal and MCPO suites.

## 2026-12-02 14:37:19 +0100 — Verify the Open WebUI settings sync on run and restart

Scope: a separate namespace `loaf-synctest` on the development host (CPU
Ollama, terminal server, MCPO and web search disabled), with WebUI images
built from the working tree. The default namespace's volumes were not
touched. The deployment was removed afterwards with `loaf docker rm all --force`.

- A probe inside the WebUI container changed `subagents.max_concurrent` and
  `code_interpreter.enable` in `webui.db`, as the admin panel would. The
  authenticated `/api/config` showed the change at once, which confirms that
  Open WebUI reads the stored values on each request.
- `loaf run offline --cpu` with an unchanged, running container (same start
  time) restored `max_concurrent = 5` (the configured value) and
  `code_interpreter.enable = true`; `/api/config` reported the restored value.
- `loaf restart offline` restored them after the same change.
- With `disable_startup_config_sync = true`, both `run` and `restart` kept
  the changed values. Setting it back to `false` restored loaf's values on
  the next run.
- The sync command ran with exit 0 against the older `loaf/open-webui:latest`
  image, which predates this change.
- Unit test: stored settings are replaced unless disabled; the terminal key
  follows the secret in both cases; missing rows are not created. Fast suite:
  420 tests, all passing, 54 opt-in skips. Documentation checks pass.
- Not run: MCPO and terminal connections in the live test (both disabled
  there; covered by unit tests), and the opt-in Docker suite.

## 2026-12-02 14:17:04 +0100 — Verify setup parts on all installation types

Scope: ToDo item 1 on the WSL2 Debian 13 development host (Docker 26.1.5,
Compose 2.26.1, Python 3.13.5, NVIDIA toolkit 1.20.2 installed, loaf 0.9.0
Debian package installed, no password-less sudo).

- Baseline before the change: 415 tests, 4 failures, all documentation link
  checks caused by the moved web search proposal and the new AMD proposal.
- Fast suite after the change: 419 tests, all passing, 54 opt-in skips.
- Checkout, real default `loaf setup`:
  - It cached 49 Docker packages for trixie-amd64 and found Docker installed.
  - It cached the toolkit and the three venv packages (`python3.13-venv`,
    `python3-pip-whl`, `python3-setuptools-whl`).
  - It reused the editable launcher, cached and installed the test packages
    and created the key.
  - It built the APT test repository with 43 packages in
    `data/install-cache/deb/test-repository/`.
  - A second run kept or reused every result.
- Debian system mode, through the checkout launcher with `--system setup venv
  test-packages`: it created `/var/lib/loaf/.test-venv-1000`. The APT attempt
  failed without a terminal for sudo, and setup continued with the wheel cache.
- Standalone executable, freshly built: `loaf backup config installers` carried
  `deb/docker`, `deb/nvidia`, `deb/python`, `deb/test-repository`, the
  wheels, the Python runtimes and `tests/requirements.txt`.
  - In a copy of the backup folder, with pip's index pointed at an
    unreachable address, the default `./loaf --project-dir . setup` installed
    or reused everything from the backup.
  - It used the Docker and toolkit caches and installed the test packages
    into `dist/tests/packages`.
  - It created the settings, guides and key and kept the restored test
    repository.
- Not run: `/usr/bin/loaf` from a rebuilt Debian package (installing it needs
  sudo), the release handoff and the opt-in Docker and GPU suites.
- Finding: system-mode caches created by a `docker` group member are not
  group-writable, so other members cannot update them. It is recorded in
  [issues](../issues/issues.md).

## 2026-12-02 14:17:04 +0100 — Check the agent settings proposal against the pinned image

Scope: ToDo item 2. Every default and environment variable name in the
[proposal](../proposals/done/open-webui-agent-settings.md) was read from
`open_webui/config.py`, `env.py`, `utils/tools.py` and `utils/models.py`
inside the local `loaf/open-webui:latest`, built from `v0.13.4-slim`.

- `TOOL_OUTPUT_MAX_CHARS`, `ENABLE_AUTOMATION_WEBHOOKS` and
  `AUTOMATION_MAX_CONCURRENT` are in the online documentation but absent from
  the pinned image, so the proposal excludes them.
- No chat was run with the proposed settings.

## 2026-12-03 00:29:45 +0100 — Verify the Python 3.10 signing-test fix

- `SigningTests` now uses `ExitStack` instead of `TestCase.enterContext`, which
  does not exist on Python 3.10.
- Python 3.13: both signing tests passed; full suite 450 checks with 62 skips;
  all seven documentation checks passed. The release tests remain skipped below
  Python 3.11 by design.

## 2026-12-02 04:52:11 +0100 — Verify the default MCPO time tool

- `mcpo.parse` accepts the new default `config/mcpo.json` with the single
  `clock` server (`mcp-server-time==2026.11.27`) and rejects
  `{"mcpServers": {}}` with `mcpServers must contain from 1 to 16 tool servers`.
- Full suite: 416 pass, 54 skipped; documentation checks pass.

## 2026-12-02 04:42:52 +0100 — Validate the Debian package tests without opt-ins

- Built `loaf_0.10.0+build.16_all.deb` and installed it in a clean Debian 12
  container.
- Opt-in modules exist and are discoverable without execution: Docker 43, GPU 6,
  Open Terminal 32, catalog 1, MCPO 18 test cases.
- `loaf setup tests` prepared `/var/lib/loaf/.test-venv-0`; `loaf test
  --check-deps` then found `aiohttp`, `httpx`, `open_terminal` and `yarl` and
  reported only Docker and image prerequisites for Open Terminal.
- The normal suite ran with opt-ins disabled: 416 cases, 54 skips, all passing.
  No opt-in check was executed.
- Fix found during validation: the test-environment module probe followed the
  venv Python symlink and checked the launcher's interpreter; literal path
  comparison fixes it.

## 2026-12-02 04:33:48 +0100 — Verify the separated GPU opt-in run

- The earlier all-opt-in run set CPU and GPU together; CPU takes precedence, so
  the GPU tests did not run and the GPU badge stayed old.
- A GPU-only badge run (`RUN_GPU_TESTS=1`, CPU unset) ran 425 cases with the GPU
  inference group 6/6 and refreshed the badge. Its only error was the Debian
  package setUp reading the shared version counter during concurrent build
  activity; rerunning `test_debian` alone passed (2 tests, 45 s).
- The testing guide now lists separate CPU and GPU commands.

## 2026-12-02 04:13:28 +0100 — Verify the dependency test on Python 3.10

- GitHub's Verify matrix runs Python 3.10, where the CLI baseline is not
  complete because the setup and release tests require 3.11. The
  all-suites-ready test now skips below 3.11 instead of asserting against an
  incomplete baseline.
- Python 3.13: 416 checks passed with 54 skips; documentation checks passed.
  The 3.10 path is covered by the skip condition (no local 3.10 interpreter).

## 2026-12-02 04:06:25 +0100 — Verify stop output and the CI workflows since v0.9.0

- `loaf stop` now emits one `down` pass; the non-optional line
  "Going to remove ..." is gone. Networks used by a kept profile stay.
- Verify workflow: Docker-free suite passed (416 checks, 54 skips); Debian
  package test passed (2 tests, 52 s); a wheel built from the working tree
  installed and passed the package-data and license checks, `setup`,
  `download --dry-run`, `setup terminal-server-key`,
  `run offline --cpu --dry-run` and `integration tether`.
- Release workflow: the workflow files are unchanged since v0.9.0. A full
  release build from a temporary committed/tagged snapshot produced the
  standalone, wheel, Debian package and checksums, and
  `release_handoff.py` passed in 107 s. The direct build from the dirty checkout
  uses `git archive HEAD`, so it intentionally excludes uncommitted files.
- Opt-in reruns: the previously failing Debian, terminal cold-restart and
  terminal APT restart cases now pass; the CPU model workflow passed 6 tests.

## 2026-12-02 03:47:02 +0100 — Fix and spot-check the opt-in regressions

- Scope: the three failures from the running opt-in suite.
- `docker compose config` now succeeds for `offline + terminal`,
  `download + online + offline`, and all optional profiles, so no dependency
  points at an undefined inactive-profile service.
- `bash -n scripts/build-release.sh` passes and no `migrate_install_cache`
  reference remains. The terminal APT fixture disables web search.
- Ran the Docker-free `test_config`, `test_readiness` and `test_testdeps`
  modules: 32 passed. Did not start another Docker/opt-in run while the other
  suite was active; the Debian build and terminal/GPU workflows should be
  re-run once it is idle.

## 2026-12-02 03:39:27 +0100 — Verify the test-suite dependency report

- Scope: `loaf test --check-deps` and the `loaf status` Test suites section.
- The report lists CLI baseline, Docker/Compose, CPU model workflow, GPU,
  Open Terminal, model catalog and MCPO. Open Terminal checks `aiohttp`,
  `httpx`, `open_terminal`, `yarl`, `ip`, `dpkg-deb`, Docker 26+ and the
  terminal image; catalog and MCPO check their network hosts; model
  suites check the local images.
- `loaf test --check-deps` exited 0 with all suites ready on this host and
  reports `SKIP ... missing: ...` when a probe is stubbed to fail. `loaf status`
  prints the same table. The CLI option tests cover misuse and `--badges`
  conflict.
- Full baseline: 416 checks with 54 skips; all six documentation checks passed.

## 2026-12-02 03:31:46 +0100 — Verify the pre-1.0 cleanup and status/service condensation

- Scope: removing pre-1.0.0 compatibility and the low-risk complexity audit
  items.
- Checked that no productive code reads the removed shims: the install-cache
  migration, `docker-project` cleanup, renamed settings and `internet` alias
  are gone with their tests. `[tests] allow_legacy_terminal_bridge` is still
  read through `ALLOW_LEGACY_TERMINAL_BRIDGE` by
  `test_terminal_server.TestTerminalServer.bridge_options`, so it was kept.
- `readiness.check` now delegates to Docker, configuration, image and storage
  helpers; the status test that checks both profiles, optional services and
  the WebUI port passes unchanged. Service/profile literals come from
  `deployment.py`; readiness no longer imports `PROFILES` from `cli`.
- The refactor was applied against a `/tmp` backup and only kept after the full
  suite passed; no git merge or commit was made. Full baseline: 412 checks
  with 54 skips; all six documentation checks passed.

## 2026-12-02 03:17:30 +0100 — Verify the web search confirmation and banner

- Scope: `[web_search] confirmation` and the persistent banner that replaces
  the repeated Open WebUI Continue dialog.
- Checked that `confirmation = false` sets `ENABLE_WEB_SEARCH_CONFIRMATION` to
  false and seeds `WEBUI_BANNERS` with the disclosure; the startup sync adds the
  loaf banner while confirmation is off, preserves administrator banners, and
  removes only the loaf banner when confirmation is on. The default keeps the
  per-request dialog and an empty banner list.
- Full baseline: 414 checks with 54 skips; all six documentation checks passed.
- Not run: a live Open WebUI chat acknowledgement; the banner and confirmation
  paths are covered by the config and startup-sync tests.

## 2026-12-02 03:09:35 +0100 — Verify the new model profiles and capacity figures

- Scope: the 24/48/80 GB model examples and the new capacity-planning guide.
- Checked the example INIs parse and download specifications resolve at the
  Hugging Face registry: Qwen3-30B-A3B Q4_K_M, Qwen3-32B Q6_K,
  Qwen2.5-Coder-32B Q4_K_M and Q8_0, and Llama-3.3-70B Q4_K_M. The opt-in
  `test_catalog` run passed.
- Recalculated the KV cache from published layer and head dimensions and used
  90% usable VRAM, FP16 KV and a 3–4 GB reserve for the tables. The figures are
  estimates; H100/B300 rows are calculations, not shipped model sets.
- Full baseline: 414 checks with 54 skips; all six documentation checks passed.

## 2026-12-02 03:04:19 +0100 — Verify the single dependent Compose pass

- Scope: Compose dependency wiring and the collapsed run/restart/stop passes.
- Checked the rendered Compose configuration: Open WebUI depends on Ollama and
  optionally on MCPO and SearXNG (`required: false`), and the terminal server
  depends optionally on either WebUI. Inactive profiles are skipped.
- `loaf run` now emits one `up` for serving plus optional services; `restart`
  emits one `up --force-recreate` after the other-profile stop; `stop` keeps its
  single `rm --force --stop`. Settings injection is preserved because the
  recreated container re-runs `start-webui.py`/`mcpo_connections.py`, and the
  named volumes survive.
- Updated the launcher, package, MCPO and terminal tests. Full baseline: 414
  checks with 54 skips; the opt-in Compose contract suite passed 15 checks; all
  six documentation checks passed.

## 2026-12-02 02:57:58 +0100 — Verify the restart pass, MCP research and example rename

- Scope: `loaf restart` output, MCP example research and the renamed code
  example.
- `loaf restart` now emits one `down [SERVICES]` step for the current profile,
  so Compose stops and removes a container in one pass; the launcher tests
  cover the restart plan and its dry run. `loaf stop` still uses
  `rm --force --stop`, which keeps networks.
- Tested `mcp-server-code-runner@0.1.8` with the real MCPO preparation. It
  writes a non-JSON banner to stdout and broke the JSON-RPC probe, so it was
  rejected. The already-verified `mcp-sqlite-tools@0.1.1` results tool stays in
  the general example.
- Renamed the general example to `docs/examples/mcpo/mcpo.code.json`; the
  validation test covers all three examples. Full baseline: 414 checks with 54 skips; all six
  documentation checks passed.

## 2026-12-02 02:52:23 +0100 — Verify the single-pass stop

- Scope: `loaf stop` no longer prints each container twice through separate
  `stop` and `rm` steps.
- Checked the plan for all services and for one serving profile: a single
  `docker compose rm --force --stop` step carries the selected services. The
  manual Compose check confirmed it stops and removes in one pass and leaves
  networks in place. `--no-remove-containers` still emits `stop` alone, and
  `loaf restart` uses the same step.
- Updated the launcher plan tests and dry-run descriptions. Full baseline: 414
  checks with 54 skips; all six documentation checks passed.

## 2026-12-02 02:48:31 +0100 — Verify the terminal key sync on WebUI start

- Scope: the Open WebUI startup sync now updates the saved loaf terminal
  connection's bearer key from the current secret.
- A database fixture with an old key, a display name and an extra connection
  confirmed that only the loaf connection's `key` changes; its name, enabled
  state and the other connection stay untouched. Without a preset key the
  stored key is left as it is.
- Updated the setup message and the terminal server guide to remove the manual
  admin-settings step. Full baseline: 414 checks with 54 skips; all six
  documentation checks passed.
- Not run: a live WebUI start with a replaced key; the startup sync is covered
  by the database test, and the earlier WebUI E2E start already exercises the
  same entry point.

## 2026-12-02 02:43:36 +0100 — Verify the consolidated image declarations

- Scope: all pinned Docker image declarations in the working and packaged
  `config.ini` now live under `[images]`.
- Checked that `[images] web_search_image` loads into `Settings.web_search_image`
  and `LOAF_WEB_SEARCH_BASE_IMAGE`; `[web_search]` no longer carries an image
  key. The other image settings remain `ollama_image`, `webui_image` and
  `terminal_server_image`.
- Updated the config test, the web search and configuration guides and the
  proposal example. Full baseline: 413 checks with 54 skips; all six
  documentation checks passed.

## 2026-12-02 02:33:56 +0100 — Verify version paths and the status warning format

- Scope: `loaf version` data/config paths and the formatted shared-namespace
  warning in `loaf status`.
- Checked a source checkout: version reported `data/` and `config/` under the
  checkout; the documented Debian paths are `/var/lib/loaf` and `/etc/loaf`.
  The shared-namespace warning now prints a header and indented lines, and the
  status report still passes.
- The updated deployment test covers the checkout and Debian path lines. Full
  baseline: 413 checks with 54 skips; all six documentation checks passed.
- Also re-verified the MCPO example sets with the real pipeline: general
  coding/reasoning, hardware and Python examples each prepared and probed every
  server successfully. The default MCPO setting is now false.

## 2026-12-02 02:07:51 +0100 — Verify parser hardening and warning annotations

- Scope: the 11 Code Scanning alerts in `findings.json` and the manual review.
- Hardened and checked: `setup.apt_source_hosts` parses APT `.list` and
  deb822 `.sources` URI hosts; `readiness.probe_address` maps wildcard binds to
  loopback; `archive_installers` warns on a stale test-wheel cache; the
  standalone test target is cleared before installing.
- Added tests for the APT host parser, the wildcard probe mapping, and target
  cleanup. The readiness test still asserts a direct `127.0.0.1` bind, which
  the loopback change does not affect.
- Annotated the remaining sites: test-only secret fixtures, diagnostic logging
  without key material, and the intentional plaintext backup of internal WebUI
  and terminal data.
- Outcome: the Docker-free baseline passed 412 checks with 54 skips; all six
  documentation checks passed. The author dismisses the alerts with the
  recorded reasons.
- Not run: a fresh CodeQL scan after the changes.

## 2026-12-02 01:53:55 +0100 — Verify restore destinations for all three deployment types

- Scope: a live check that one backup restores settings and cached installers
  into the destination each installation type expects.
- Built a real backup from this checkout with `config` and `installers`, then
  restored it into three fresh targets with
  `python-package/tests/restore_destinations_check.py`:
  - source checkout: settings to `<project>/config`, wheels and
    `tests/requirements.txt` to `<project>/data/install-cache`;
  - standalone: settings to `<project>/config`, installers to
    `<project>/dist/install-cache`;
  - system/Debian: settings to the system config directory, installers to
    `<data>/dist/install-cache`.
- In each target the restored test requirements resolved offline with
  `pip install --dry-run --no-index --find-links <restored wheels>`, and the
  wheel record and pinned wheels were present.
- Outcome: all three destination checks passed. This confirms the archive
  carries and places the test dependencies correctly per installation type.
- Not run: Docker-backed types (images, models, webui, terminal, mcpo) and the
  system group ownership of restored files, which need Docker and a
  root-owned group; those remain covered by the opt-in Docker suites and the
  existing transfer tests.

## 2026-12-02 01:42:43 +0100 — Verify test dependencies travel to offline restores

- Scope: ToDo item 1, whether `aiohttp`, `httpx`, `open_terminal`, `yarl` and
  their requirements reach an offline restore in every packaging channel.
- Checked a real `loaf backup installers` archive: the nested `installers.tar`
  carries `aiohttp-3.11.16`, `httpx-0.28.1`, `open_terminal-0.17.20`,
  `yarl-1.19.0`, the remaining transitive wheels and
  `.loaf-test-wheel-cache.json`. Restore staging kept 61 wheels and the record,
  and `pip install --dry-run --no-index --find-links <restored cache>
  --requirement tests/requirements.txt` resolved offline with exit 0.
- The checkout and non-checkout cache layouts are covered by
  `test_installers_type_carries_the_test_wheel_cache`; the archive now also
  carries `install-cache/tests/requirements.txt` for offline setup.
- Standalone reuse-pip check: the extracted `python-build-standalone` runtime
  (`/tmp` copy of the cached 3.13.18 runtime) installed `aiohttp 3.11.16`,
  `httpx 0.28.1`, `yarl 1.19.0` and `open_terminal 0.17.20` from the wheel
  cache with `--no-index --target` and imported all four. The runtime ships
  pip, so no ensurepip restoration is needed.
- Audit fixes made in the same tree: SearXNG stays running when only the other
  serving profile is stopped, `--attach` follows its logs, the shared stop
  decision includes web search, a `websearch.image_name` helper replaces list
  ordering, and `python3-venv` is now a Debian dependency.
- Outcome: the Docker-free baseline passed 410 checks with 54 skips; all six
  documentation checks passed.
- Not run: a build of the final standalone executable and a Debian virtualenv
  creation on a fresh offline host. The reuse-pip path was verified with the
  same runtime and wheel cache directly.

## 2026-12-01 22:04:21 +0100 — Verify the SearXNG web search backend

- Scope: the uncommitted web search implementation and the independent audit
  of it.
- Checked the Open WebUI v0.13.4 source for the `searxng` engine and the
  stored keys `web.search.enable`, `web.search.engine`,
  `web.search.searxng_query_url`, `web.search.searxng_language` and
  `web.search.result_count`. The startup sync now rewrites them, so a change
  to `[web_search]` reaches an existing database.
- Audit findings resolved: the pinned image was corrected to the existing
  multi-arch tag `searxng/searxng:2026.12.1-6438ff578` (verified with
  `docker manifest inspect`); `settings.yml` was added to the wheel package
  data; the internal control network expectation was updated and a SearXNG
  Compose contract test added; the image's anonymous settings and cache
  volumes are replaced by a read-only bind and a tmpfs; `--no-web-search` is
  in the backup help; the third-party notice and commercial audit mention
  SearXNG.
- Outcome: the Docker-free baseline passed 406 checks with 69 skips; all six
  documentation checks passed; the opt-in `test_docker.ComposeContractTests`
  passed 15 checks with `RUN_DOCKER_TESTS=1`.
- Live check: `python-package/tests/web_search_live.py` built `loaf/searxng`
  from the pinned base, started it with the Compose settings bind and tmpfs
  cache, got `/healthz` 200 and a `/search?format=json&q=wikipedia` response
  with 25 results.
- End-to-end check: `python-package/tests/web_search_e2e.py` started the
  packaged Compose `open-webui` and `searxng` services without Ollama, signed
  up the first WebUI admin, and called Open WebUI's authenticated
  `/api/v1/retrieval/process/web/search` endpoint. It returned 5 results
  through SearXNG. Containers, volumes and test images were removed.
- Not run: a model-driven `web_search` tool call in a chat stays out of scope;
  this checked the retrieval endpoint that the tool uses. The author-owned
  architecture and testing specifications were not changed; their service,
  network and image lists still need the author's update.

## 2026-12-01 21:09:08 +0100 — Verify the Kilo test alignment and the default terminal machine

- Scope: the uncommitted Kilo integration test alignment and the new Open WebUI
  startup sync that makes loaf's Open Terminal the default machine.
- Checked the field names against Open WebUI v0.13.4 source: the global value is
  the `models.default_metadata` config row, the model default machine is
  `meta.terminalId`, and the capability is `meta.capabilities.terminal`. The
  connection id matches the preset in `start-webui.py`.
- Independent audit findings resolved in the working tree: the startup sync now
  treats the stored `terminal_server.connections` row as authoritative over the
  environment preset and requires an enabled terminal connection; the restore
  cleanup also removes loaf's `terminalId`; the unapproved specification edit
  was reverted and the behaviour stays documented in `docs/terminal-server.md`;
  the completed ToDo item was removed; the Kilo guide and generated comment now
  describe the shell-only restriction instead of edit approvals.
- Outcome: the Docker-free baseline passed 400 checks with 68 skips; all six
  documentation checks passed. The failed timings write is the pre-existing
  root-owned `data/tests/runtime_measurements.json`.
- Not run: the opt-in Docker, GPU, model-workflow and live Open Terminal suites
  stayed disabled, so the new defaults were not exercised against a running
  Open WebUI. Follow-up: assert the defaults through the live terminal check.

## 2026-11-30 21:28:51 +0100 — Check the Debian package with a staged standalone launcher

- Built a Debian package from a staged source archive containing the generated
  launcher and an existing release wheel. The package contained the executable
  at its installed path and included the verification tests. The duplicate
  launcher was absent from the verification sources.
- Bash syntax and all six documentation tests passed. Lintian was unavailable
  locally. The full release workflow was skipped.

## 2026-11-30 21:07:54 +0100 — Verify subtest log output across Python versions

- Reproduced the reported assertion failure on Python 3.10.22. The log contained
  the expected traceback and captured stdout, with indentation on the stdout
  line. The updated assertion passed with both log formats.
- The Docker-free suite passed on Python 3.10.22 with 319 passes and 79 skips,
  Python 3.11.18 with 329 passes and 69 skips, and Python 3.13.5 with 346 passes
  and 53 skips. The Python 3.13 environment used the pinned test dependencies.

## 2026-11-30 20:55:40 +0100 — Verify configurable test log paths

- CLI fixtures wrote logs at a relative path with spaces and an absolute
  path outside the project. The Debian launcher test checked resolution
  of a relative path under the system data directory.
- The checkout baseline passed 346 checks with 53 skips and wrote
  `data/tests/test.log`. The separate root-owned timings file rejected updates.
- The Debian 13 install and purge smoke test passed and verified the default
  `/var/lib/loaf/tests/test.log`. The bundled suite passed 328 checks with
  70 skips. Both baselines used the default test opt-ins.

## 2026-11-30 20:47:35 +0100 — Verify detailed test logs

- CLI fixtures checked passing and skipped results, captured stdout and stderr,
  failure tracebacks, and output produced after a subtest failure. A failed
  precondition kept its terminal diagnostic concise and recorded the traceback
  in the file. The fixtures also checked replacement of the previous log.
- The checkout baseline passed 345 checks with 53 skips and wrote
  `data/tests/test.log`. The separate root-owned timings file rejected updates
  from the test user.
- A disposable Debian 13 install and purge smoke test passed and checked
  `/var/lib/loaf/test.log` after the bundled suite ran. The bundled suite passed
  327 checks with 70 skips. Both baselines used the default test opt-ins.

## 2026-11-30 20:37:14 +0100 — Verify estimates for new and opt-in tests

- CLI fixtures added a new case and enabled a previously skipped opt-in case.
  The affected group and total showed `n/a`, the measured group kept its ETA,
  and repeating the opt-in run restored the estimates.
- The checkout baseline passed 345 checks with 53 skips. Its root-owned timing
  file could not be updated by the test user. In a disposable checkout, the
  first non-verbose run recorded the timings and the next showed a total ETA.
  Both runs passed 345 checks with 53 skips.

## 2026-11-30 20:27:32 +0100 — Verify Debian deployment selection

- Reproduced the checkout selection with the installed launcher's download
  preview. A rebuilt, signature-verified package selected `/var/lib/loaf`
  for build, download, status and stop from that directory and used the
  checkout when selected with `--project-dir`.
- The Debian 13 install and purge smoke test passed. It checked the bundled
  test suite from a directory with checkout tests, explicit local settings,
  and that only the system configuration could override code-signature
  failures for a bare system command. The bundled suite passed 326 checks
  with 70 skips.
- The checkout baseline with pinned dependencies passed 344 checks with
  53 skips. Docker and network test opt-ins were disabled for both baselines.

## 2026-11-30 20:09:48 +0100 — Verify progress during the package reset test

- The focused reset test checked the command's success message in captured
  output and confirmed the fixture counter was reset.
- Ran non-verbose `loaf test --badges` in a 100-column pseudo-terminal.
  The section and total progress bars appeared, and the reset message was
  absent from the transcript. The baseline passed 343 checks with 53 skips.

## 2026-11-30 20:05:27 +0100 — Verify test setup selects the launcher installation

- The installed package reproduced the issue from the checkout by planning
  to install test wheels into `/usr`. A rebuilt, signature-verified Debian
  package previewed APT and the per-user system test virtualenv from the same
  directory. The explicit `--project-dir` preview and the checkout launcher
  selected the respective checkout virtualenvs.
- The focused tests exercised dependency setup dispatch and dry-run output.
  The checkout baseline passed 343 checks with 53 skips. Docker and network
  workflows were disabled.

## 2026-11-30 19:51:09 +0100 — Verify local build numbering and release versions

- Built the standalone executable, wheel, and Debian package in a disposable
  checkout. Each reported `0.8.1+build.1`, and the Debian package carried the
  same standalone executable. A second build produced `0.8.1+build.2`.
  The reset preview kept the stored count, the build lock blocked a concurrent
  reset, and the next build after reset reported `0.8.1+build.1` again.
- Built a temporary `v0.8.1` tag with an existing local counter. The artifacts
  used version `0.8.1`, the counter stayed at `23`, and `SHA256SUMS` verified.
  `dpkg` ranked build `10` above build `9` and `0.8.2` above both.
- The checkout baseline passed 342 checks with 53 skips. Docker and network
  workflows were disabled.

## 2026-11-30 19:38:15 +0100 — Verify APT setup for system tests

- The setup and deployment tests checked that the system preview lists
  the APT packages and that wheel installation follows a successful APT
  run, an APT error, and a missing `sudo` executable.
- APT simulation on Debian 13 resolved the three packages with no removals.
  The host package set was left unchanged.
- The checkout baseline with the pinned wheels in a disposable virtualenv
  passed 340 checks with 53 skips. Docker and network workflows were disabled.

## 2026-11-30 19:31:56 +0100 — Verify test preconditions

- The CLI fixture covered disabled checks, shared checks, an independent
  check continuing after a prerequisite failure, and continuation after all
  checks passed. It also checked the badge counts.
- The local Docker run reported missing `loaf/ollama-online:latest`,
  `loaf/ollama-offline:latest`, and `loaf/open-webui:latest` and stopped after
  the precondition group. GPU access was skipped because its image was absent.
  A CPU run checked scratch space and reported a deliberately missing Open
  Terminal image override. The Docker workflows require the local images
  before further verification.
- With the checkout virtualenv's Open Terminal 0.18.9, the runner unit test
  failed to end its subprocess. The new check reported the 0.17.20 requirement
  before starting the suite. A disposable virtualenv with the cached pinned
  test wheels ran `loaf test -v --badges` with 339 passes and 53 skips.

## 2026-11-30 19:13:10 +0100 — Verify overall test progress

- Ran the CLI with stderr attached to pseudo-terminals of 65 and 120
  columns. The half-complete overall bar appeared on a second line at 65
  columns and beside the section bar at 120 columns. The package tests
  checked resizing and clearing the two progress rows before diagnostics.
- The checkout suite passed 322 cases with 68 skips. All 31 packaging
  and documentation checks passed in the focused run.

## 2026-11-30 19:07:19 +0100 — Verify progress and failure output

- Reproduced the failing CLI assertion for the missing separator. The
  packaging and documentation suites passed all 30 cases after the fix.
  A forced concurrent refresh stayed outside failure and fixture error
  tracebacks in both terminal and redirected output.
- The checkout suite passed 321 cases with 68 skips. File permissions
  prevented this run from updating the checkout's timing cache. The
  disposable CLI tests passed their timing persistence checks.

## 2026-11-30 19:01:51 +0100 — Verify quiet GPG smoke output

- All eight release tests passed with verbose unittest output and buffering
  disabled. A successful verification printed no GPG messages. Replacing
  the fixture tag with an unsigned tag reported the missing signature.

## 2026-11-30 18:59:21 +0100 — Verify disposable smoke signing keys

- Reproduced the cleanup and transfer fixture failures using a simulated
  host Git signing configuration. With fixture isolation, the checkout
  suite passed 321 of 389 cases and never called the simulated host signer.
  The signed-tag smoke case generated a key in a temporary GPG keyring and
  verified the tag. The 68 skips covered opt-in workloads and optional Open
  Terminal dependencies.
- The Debian package build and archive checks passed while
  `LOAF_SIGNING_KEY_FILE` pointed to a missing release key. All six
  documentation checks passed.

## 2026-11-30 18:45:11 +0100 — Verify the Debian, CLI and release development cycle

- The final checkout suite ran 388 cases with 335 passes and 53 opt-in
  skips. The six documentation checks passed separately. A fresh quiet
  run explained its unavailable ETA, and a later run showed section and
  overall estimates from `data/tests/runtime_measurements.json`. Cases
  covered missing and skipped measurements and preservation of unrelated
  files during portable deployment cleanup.
- All 14 Compose contract checks and both Debian package checks passed.
  The latter installed the signed package, ran its bundled suite and
  recorded timings and badges, rejected a missing installation marker and
  modified program data, honored the explicit signature override with a
  warning, and purged the package in disposable Debian 12 and 13 containers.
- A build with custom system directories produced the configured conffiles
  and systemd working directory. A disposable Debian-based terminal image
  generated the optional APT repository. Its package index and source
  files round-tripped through the installers archive.
- A standalone executable passed normal startup and license output.
  Missing runtime metadata, an altered launcher header and a changed
  payload each failed verification. The explicit override retained the
  warning and allowed startup. The GitHub attestation workflow passed
  local YAML parsing. GitHub did not run a tagged release in this cycle.
- Kilo Code 7.8.40 loaded the generated configuration. Independent
  verification covered signed selectors, system and virtualenv key
  rotation and failure handling, Debian 12 source extraction, and
  checkout and portable layouts. The live model, WebUI, Open Terminal
  workspace and MCPO deployment workflows were outside this run.

## 2026-11-30 13:59:50 +0100 — Verify WebUI API keys and MCPO tool defaults

- Checked the API key and model defaults against Open WebUI v0.13.4.
  The backend uses `auth.enable_api_keys` and `models.default_metadata`.
  The frontend uses each model's `toolIds` for new chats.
  [Open WebUI config](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/config.py) ·
  [Chat defaults](https://github.com/open-webui/open-webui/blob/v0.13.4/src/lib/components/chat/Chat.svelte)
- Startup fixtures checked fresh defaults, saved API key settings, `all`
  and `none` transitions, MCPO shutdown cleanup, and preservation of
  connection access grants and unrelated tools. All 14 Compose rendering
  checks passed, including both serving profiles. The baseline suite ran
  383 cases with 314 passes and 69 skips. The sandbox could not access the
  Docker daemon to run live WebUI or MCPO workflows.

## 2026-11-30 13:52:09 +0100 — Verify the Kilo Code integration

- Verified the generated JSONC using the VS Code extension's bundled Kilo
  runtime 7.8.40 in a disposable global config. Kilo reported no config
  warnings, listed the selected model and resolved a fixture API key from
  the environment. Upstream Open WebUI v0.13.4 defines both generated API
  routes.
- The CLI regression test checked an IPv6 address, custom context length,
  model aliases and overrides, and exclusion of the key from stdout. The
  baseline suite ran 382 cases with 313 passes and 69 skips. A live editor
  request to Open WebUI was outside this run because the sandbox denied
  network sockets.

## 2026-11-30 13:37:07 +0100 — Verify the systemd authorization guidance

- The packaged and generated units invoke `loaf run offline --attach`.
  Upstream systemd 257 source confirms that its polkit helper skips agent
  startup for root clients. Debian 13 lists `pkttyagent` in `polkitd`.
- All 11 documentation and integration tests passed. The workspace could
  not access the systemd system bus, so live service startup remains unverified.

## 2026-11-30 13:28:06 +0100 — Verify current-directory restores

- Using simulated Debian deployment selection, restoring `config` with an
  explicit archive wrote the settings in the current directory and left the
  fixture's system state empty. A dry run reported the selected destination
  and created no files. Running `loaf restore --with-project` in a copied
  backup folder adopted it and preserved the moved backup contents.
- The checkout suite ran 381 cases with 312 passes and 69 skips, including
  opt-in workflows and tests needing optional Open Terminal dependencies.
  All six documentation checks passed. Live Docker was outside this run.

## 2026-11-30 13:18:26 +0100 — Verify checkout tests from the Debian launcher

- Reproduced the repeated `/usr/local/bin/loaf` errors with the installed
  `/usr/bin/loaf`. The Debian package started the suite with system Python,
  whose default script directory was `/usr/local/bin`. The suite expects an
  editable checkout and its console script.
- Built the updated Debian package offline and ran its extracted launcher
  with its Python package path redirected to the staging directory. Both
  the checkout and staged Debian launchers ran 379 cases with 310 passes
  and 69 skips. Skips included opt-in workflows and optional Open Terminal
  dependencies.
- A disposable checkout verified relative project and configuration paths,
  `--cpu`, verbose output and badge recording. Missing checkout, missing
  virtualenv and `--system` invocations each returned the expected diagnostic.
  All six documentation checks passed. Live Docker workflows remain unverified
  because the sandbox could not reach the Docker socket.

## 2026-11-30 00:03:21 +0100 — Verify the Open Terminal tool palettes

- The baseline `loaf test` completed 377 cases with 324 passes and 53 opt-in
  skips. All six documentation checks passed.
- A disposable image built from the cached Open Terminal image and the
  checkout's provisioner passed the offline and online Open WebUI workspace
  test. Both profiles discovered all 16 standard tools. The test wrote
  quoted multiline text, found it with structured searches, rejected an
  ambiguous replacement, applied an exact edit and verified its contents.
  The file was private to its chat and writes from another account were
  rejected. The offline profile switched to the five-tool reduced palette
  at restart and reopened its saved workspace.
- A CPU-only first-call probe used the default Granite 4.0 H 350M and the
  actual tool definitions converted by Open WebUI. Granite chose direct
  read, write and shell tools and answered a general question without a
  tool. It omitted one requested line when writing, chose a full rewrite
  for a targeted edit and supplied a glob as a directory argument in a
  search. The reduced palette selected `run_command` for `pwd`. The probe
  inspected the calls without executing them.

## 2026-11-29 23:41:00 +0100 — Verify Debian deployment selection

- Built the Debian package and installed and purged it in clean Debian 12 and
  13 containers. Both package tests passed. The install checks supplied a
  competing Python package and `/usr/local/bin/loaf` to exercise the Debian
  launcher and maintainer script. Deployment previews checked system fallback,
  local settings precedence and `--system` from a configured project.
- Reproduced the missing `/prj/config` error using the checkout launcher from
  `/prj`. The updated checkout launcher suggests the installed Debian launcher,
  which produced the system status plan from the same directory.
- All 175 focused checks passed. The baseline `loaf test` completed 377 cases
  with 324 passes and 53 opt-in skips. The documentation checks passed after
  updating the remaining Debian command examples.

## 2026-11-29 23:16:51 +0100 — Verify the wheel smoke test with Open Terminal enabled

Reproduced the missing terminal-key error by replaying the original Verify
wheel step on Python 3.10. The updated step passed on Python 3.10, 3.11, and
3.13 from clean source archives using cached build wheels. Each run created
the key with mode `0600` and included Open Terminal in the offline CPU plan.

## 2026-11-29 22:53:01 +0100 — Verify cross-filesystem virtualenv rollback

- The previously failing rollback test passed with `TMPDIR` unset while
  `/tmp` and `/var/tmp` were on different filesystems. A second fixture
  confirmed that the project-local fallback restores the previous `.venv`
  and removes its staging directory when both temporary paths are unsuitable.
- `loaf test` completed 376 cases with 323 passes and 53 opt-in skips.
  `git diff --check` passed.

## 2026-11-29 22:50:12 +0100 — Full GPU-enabled checkout verification

Ran `loaf test -v` with Docker, GPU, catalog, Open Terminal and MCPO checks
enabled. The host was Debian 13 under WSL2 with Python 3.13.5, Docker Engine
26.1.5, Compose 2.26.1 and an NVIDIA GeForce RTX 4070 Ti SUPER. The run
completed 376 cases in 565.5 seconds with 375 passes, one failure and no skips.

- Docker checks, Debian 12 and 13 package install and purge, Open Terminal,
  MCPO, the public model catalog and all six GPU model workflows passed.
- `test_unsuccessful_rebuild_restores_previous_environment` reproduced with
  the fixture on `/tmp` and rollback staging on `/var/tmp`. The original
  virtualenv was restored and an empty `dist/install-cache/` remained. The
  isolated test passed with `TMPDIR=/tmp`, which puts both on the same filesystem.
- All 28 focused package and documentation cases passed after changing the
  automated report destination. The cases verified that `loaf test --badges`
  writes the [test run record](testing.md), refreshes current and legacy badge
  links and preserves the verification record.

## 2026-11-29 22:38 +0100 — Verify quiet MCPO downloads and failure reporting

- In Docker, successful npm and Python downloads printed only the aliases
  and package pins before the CLI follow-up. Two missing packages produced
  installer diagnostics and a failure summary, and the later tools still
  downloaded. Two tools with missing console scripts produced separate
  offline probe diagnostics. Neither failed definition was published, and
  the previous generation still passed the offline check.
- The opt-in Docker workflow passed download, offline serving, backup and
  restore. The baseline completed 374 cases with 54 skips. Two Open Terminal
  cases that previously stalled here were excluded.

## 2026-11-29 22:30:48 +0100 — Verify grouped backup and restore output

- Built the standalone executable and used it to back up, verify and restore
  a disposable configuration. Captured the progress and summary streams
  independently. Both backup and verify printed identical checksum rows that
  passed `sha256sum -c`.
- The backup and restore tests checked stage order and indentation, preview
  fields and the next command. The baseline completed 373 cases with 54 skips.
  Two Open Terminal cases that previously stalled here were excluded.
- Two targeted Docker tests passed on disposable volumes. They covered
  streaming model and WebUI data and restoring models with merge and mirror.

## 2026-11-29 22:22:13 +0100 — Verify test repository setup and APT source selection

- Built the Open Terminal image and used it to create a repository in
  temporary storage and at a custom path containing spaces and a comma.
  The generated index listed 43 Debian packages. The settings file was
  unchanged until the test applied the printed path manually. An isolated
  chat ran `apt-get update` and installed all six tools from the file
  repository, including Debian's `bind9-dnsutils` provider for `dnsutils`.
- The Docker test that toggles inherited sources in an Open Terminal chat
  passed. A terminal image build with no custom sources and inheritance
  disabled attempted no Debian mirror fetches and reported missing build
  packages.
- The baseline completed 373 cases with 54 skips. Two Open Terminal cases
  that previously stalled here were excluded. All 31 focused setup,
  completion, documentation and APT settings checks passed after the final edits.

## 2026-11-29 22:13:01 +0100 — Verify the relocated Debian build files

Built with `loaf package` and from an isolated v0.7.0 tag. Both Debian
packages contained the expected service unit, Debian documentation,
lintian overrides and executable maintainer scripts. The tagged archive
contained all moved sources, and its release checksums passed. Both wheels
excluded the build inputs. Of 42 documentation, integration and package
checks, 40 passed and the two Docker-backed Debian checks were skipped
because the session could not access the daemon.

## 2026-11-29 22:10:43 +0100 — Verify installer cache isolation and backup launchers

- Built a tagged v0.7.0 release in a disposable checkout with test files
  tracked in both cache locations. Inspected the source archive, wheel,
  Debian package, and standalone payload. All excluded the installer cache.
- Ran `loaf setup venv` offline with a legacy cache. Setup moved the cache
  and installed `.venv/bin/loaf`. The printed key-setup command worked in a
  dry run, and the checkout root had no `loaf` file or link.
- The baseline completed 373 cases with 54 skips. Coverage included old
  installer archive compatibility, cache cleanup, and both backup launcher
  paths. Two Open Terminal cases that previously stalled here were excluded.

## 2026-11-29 21:54:29 +0100 — Verify temporary directory placement and ignore rules

- The standalone build kept both prior INIs in private directories under
  the selected `TMPDIR` and printed their paths. Git matched the intended
  active ignores and left the five removed patterns visible. The checkout
  had no adjacent INI backups or retired staging paths at the end of the checks.
- Source restore and rollback passed with `/tmp` scratch and the destination
  on different filesystems. The archive and cleanup tests covered retired
  paths, including removal of an untracked managed link and protection of a
  tracked one.
- A fresh editable installation completed 373 baseline cases with 54 opt-in
  skips. Two Open Terminal cases that previously stalled here were excluded.

## 2026-11-29 21:43:55 +0100 — Verify the shared README and license notices

Built the wheel, Debian package and standalone on Debian 13. The README
and notice copies matched the checkout, including the wheel description.
The default and full-text license builds matched their respective embedded
copies and listed the review group first. The full-text build carried the
GPL and LGPL texts. All 28 package and documentation tests passed in a
disposable editable installation.

## 2026-11-29 21:39 +0100 — Verify checkout defaults and snapshot builds

- Built the Debian package, wheel and standalone from `config/`. The
  Debian and wheel payloads contained the selected defaults as files.
  Debian's override template was commented and the terminal-server key
  and local APT source were excluded from the configuration payloads.
- Built with a separate `default-config/` containing a different port and
  model. The standalone used that profile's model, port and MCPO
  definition. A standalone snapshot build also passed with `config/`
  absent in the disposable checkout.
- The baseline completed 372 cases with 54 opt-in skips after excluding
  the two Open Terminal tests that previously stalled here. Those tests
  cover deleting chats and enforcing the tool process timeout.

## 2026-11-29 21:15:02 +0100 — Verify editable defaults in the Debian package

Rebuilt the Debian package on Debian 13 and extracted it. Both files in
`/etc/loaf` matched the corresponding embedded defaults and `conf/` files
byte for byte. The manifest listed all three configuration files, the INI
template was fully commented, and the payload held no terminal-server key.
All 45 focused configuration, deployment and documentation tests passed.

## 2026-11-29 21:08:41 +0100 — Verify embedded package defaults

- Built all three artifacts using `conf/` and repeated the build in a
  disposable checkout with `--default-config-dir` pointing at a path with
  spaces. The extracted Debian launcher, installed wheel and standalone
  executable used the selected WebUI port, model alias and MCPO definition.
  Debian's template had no active options and its launcher generated a key
  in the isolated system directory. The fixture key stayed out of the artifacts.
- Rebuilt the checkout's artifacts in `dist/` and checked the installed
  Debian template and embedded files against `conf/`. Docker socket access
  was denied, so the container install and purge fixture was unavailable.
- All 216 focused tests passed. The baseline completed 371 cases with 54
  skips after excluding two Open Terminal tests that stalled here. They
  cover deleting chats and enforcing the tool process timeout.

## 2026-11-29 20:43:51 +0100 — Verify the Debian configuration flag

- All 118 focused launcher, completion, configuration and documentation
  tests passed on Debian 13 with Python 3.13.5. The CLI accepted the default
  and an explicit directory, and rejected missing files and binary-only builds.
- Built and extracted the customized and standard Debian packages. The
  customized package preserved the template comments, selected values and
  MCPO definition. The fixture key was absent from both packages.

## 2026-11-29 20:38:45 +0100 — Verify custom Debian package settings

- Built and extracted both custom and standard packages on Debian 13 with
  Python 3.13.5. The custom package kept the project values with system
  paths and listed both configuration files in the Debian conffile manifest.
  The standard package listed only `config.ini`. Neither package held the
  fixture key.
- The first standalone build check picked up MCPO settings from the host
  and failed. The isolated check passed for both packages. All 106 focused
  documentation, launcher, guide and configuration tests passed.

## 2026-11-29 19:55:50 +0100 — Verify the restored LAN guide

All 11 documentation and guide export tests passed on Debian 13 with
Python 3.13.5. The dedicated file preserves the former setup and removal
steps. The LAN warning and instructions appear in `loaf docs local-network`
and the exported guide. `git diff --check` passed.

## 2026-11-29 19:54 +0100 — Verify LAN guide links and checkout ignores

- All 72 documentation, guide export, cleanup and transfer tests passed
  on Debian 13 with Python 3.13.5. The exported README and the former guide
  path resolved to the consolidated LAN section.
- Git matched 25 ignored paths and left eight expected paths visible.
  The Debian and WSL2 setup and removal commands matched the former
  guide. This verification covered documentation and Git behavior.

## 2026-11-29 18:36:40 +0100 — Verify a fresh GitHub checkout

- Replaced the checkout with GitHub `main` at `cf7b412` and verified
  the clean source before setup. Recreated the virtualenv, cached the
  Python, test, NVIDIA Toolkit, and Docker installers, and rebuilt the
  local images and both packages. The host used Debian 13 under WSL2,
  Python 3.13.5, Docker 26.1.5, Compose 2.26.1, and an RTX 4070 Ti SUPER
  with driver 610.88.
- The baseline completed 372 cases with 319 passes and 53 opt-in skips.
  The full opt-in run passed all 372 cases in 584.7 seconds with the
  legacy terminal bridge override. It covered Docker contracts and
  lifecycle, Debian 12 and 13 package install and purge, the model
  catalog, Open Terminal, MCPO, and all six GPU model workflows. The
  separate CPU model run passed all six cases in 172.3 seconds.
- The full-notice release build produced matching checksums and an
  attached license identical to its embedded copy. The wheel installed
  offline on Python 3.10, 3.11, and 3.13. The compact GPU chat and
  disconnected release handoff passed, including Debian package
  verification, restored conversation, CPU inference, and rejection
  of a corrupt model blob. A separate installer backup and restore
  installed the cached test packages with indexes disabled.
- The first production Open Terminal isolation run on Docker 26 returned
  HTTP 503 in both profiles. Two follow-up runs passed with the legacy
  override disabled. The separate Docker 28.5.2 fixture rejected a
  health-check interval without a start period. With a temporary
  fixture adjustment it reached workspace startup, where Docker returned
  HTTP 500 in both profiles. The Docker 28 isolation path remains
  unverified. No disposable test containers, networks, or volumes
  remained after the checks.

## 2026-11-29 18:18:00 +0100 — Verify the restored setup tests command

- On Debian 13 amd64, all 128 focused checks passed. The default backup
  preview listed `installers`, and the archive regression checked the
  installer and test wheel records. `setup tests` also ran from a
  disposable wheel cache with package indexes disabled.
- Both package targets rebuilt. The standalone accepted `setup tests`
  and rejected the removed spelling. The extracted Debian completion
  advertised `tests` and passed Bash syntax checking.
  `git diff --check` passed.

## 2026-11-29 18:15:31 +0100 — Verify the test dependency command

- On Debian 13 amd64 with Python 3.13.5, all 127 setup, completion,
  launcher, and documentation tests passed. The new spelling and legacy
  alias previewed the same operation.
- In a disposable virtualenv with package indexes disabled, the new
  command reused the copied wheel cache and installed all four pinned
  top-level packages. Both package targets rebuilt from cached inputs.
  `git diff --check` passed.

## 2026-11-29 18:05:39 +0100 — Verify grouped test reporting

- On Debian 13 amd64 with Python 3.13.5, all 34 focused cases passed.
  They checked group ordering around fixture setup and teardown,
  single case reports, captured diagnostics, and badge counts.
  A pseudo-terminal showed colored statuses and plain output with
  `NO_COLOR`.
- The checkout suite reported 372 cases with 303 passes, 68 skips,
  and one failure. The resource-table test also failed under direct
  unittest because it expects `terminal connected` and the command
  prints `terminal-connected`. Docker and catalog workflows were
  disabled for this run.
- Rebuilt both packages. The standalone reported a disposable fixture
  suite and preserved its failure exit status. The Debian archive
  carried the same executable and the new runner. `git diff --check`
  passed.

## 2026-11-29 17:54:49 +0100 — Verify model test scratch selection

- On Debian 13 amd64, 28 focused tests passed and the six opt-in Docker
  model workflows were skipped. Tests covered both directory selections,
  the low-space threshold, and the tmpfs size calculation.
- A disposable project verified that `loaf test` passes the INI value
  to the test process and honors an environment override. A model fixture
  created and removed its Compose directory under `/tmp` with Docker
  calls mocked.
- Rebuilt both package targets. The standalone passed the same
  configuration smoke test, and the Debian package carried the updated
  defaults and executable. `git diff --check` passed.

## 2026-11-29 17:39:20 +0100 — Verify commercial-use guidance

- On Debian 13 amd64, examined the 0.6.0 standalone and Debian builds.
  The printed license matched the generated file, the Debian package
  contained the same embedded executable, and the bundled CPython
  reported Berkeley DB as its `dbm.ndbm` library. Confirmed the Debian
  copyright scope and the optional Tether instructions. Cross-checked
  the findings against the original license terms and release recipes.
- All 11 documentation and guide-export tests passed. The new guide
  rendered through `loaf docs` and exported with the expected sections
  and links. `git diff --check` passed. The Docker socket was unavailable
  in the workspace, and published artifacts and customer payloads were
  outside the review.

## 2026-11-29 17:29:47 +0100 — Verify current Bash completion

- On Debian 13 amd64 with Bash 5.2.37, all 109 completion, launcher,
  deployment, and documentation tests passed. A fresh Bash session loaded
  the regenerated per-user script after replacing a stale test copy.
- Rebuilt both package targets. The Debian archive's completion matched
  the generator, both generated scripts passed Bash syntax checks, and
  only the standalone script offered `--license`. The deployed Debian
  package and live shells were outside this check.
- `git diff --check` passed.

## 2026-11-29 17:25:31 +0100 — Verify commercial license groups

- On Debian 13 amd64, `loaf package` refreshed both targets and
  `LICENSE.txt` from cached inputs. A temporary full-text standalone
  build also passed. Both formats preserve the BSD text at the start,
  put the review group first, and match their embedded copies.
- Checked all 47 indexed notice paths and found seven in the review
  group and 40 in the permissive group. A modified license text in an
  isolated runtime moved from permissive to review. The Debian archive
  contained the rebuilt standalone executable.
- All 98 documentation, launcher, and deployment tests passed.
  Shell syntax and `git diff --check` passed. Package installation
  was outside this check.

## 2026-11-29 17:19:38 +0100 — Verify Debian package build recovery

- On Debian 13 amd64, the restored packaging files matched Git and
  `loaf package` built both targets from cached inputs as the workspace user.
- Extracted the package and verified the systemd unit, maintainer scripts,
  Open WebUI guide, and embedded standalone executable. The executable
  printed the same license as `dist/LICENSE.txt`. Package installation
  and service startup were outside this check.
- All 85 documentation, integration, and launcher tests passed.
  `git diff --check` passed.

## 2026-11-29 17:08:49 +0100 — Verify package licensing and Open WebUI guides

- On Debian 13 amd64, the documentation, deployment, launcher and WebUI
  filter suites passed all 103 cases. All 108 focused cases, including
  integrations, passed in a temporary copy with the Debian templates
  from Git. Function setup labels and slim image capabilities were
  checked against the publisher's documentation. Browser setup was
  outside this run.
- The cached standalone build refreshed `dist/loaf` and `dist/LICENSE.txt`.
  The combined full-text build passed in the temporary copy. Both formats
  begin with the repository's exact BSD license and match their embedded
  copies. The index paths resolved inside the runtime and wheels. The
  full-text output included the vendored LGPL/GPL and example MIT texts.
  The extracted Debian package carried the same full-text license and
  the new guide. The notice metadata test passed against the fresh bundle.
- The broad suite stalled at the terminal deleted-chat test and was
  interrupted. The verbose run also showed the missing
  `packaging/debian/loaf.service` and stale notice metadata in the existing
  editable install. Docker integration checks were disabled.

## 2026-11-29 12:12:28 +0100 — Verify the rebuilt terminal image

- The original unhealthy container was absent when inspected. Its local
  image contained the older provisioner's host-staged runtime check.
  After a targeted build, the image's provisioner hash matched the checkout.
- The Docker terminal test reached healthy startup and opened a workspace
  using local networking in a disposable namespace. The default offline
  startup preview passed. The documentation suite reported five passes and
  the existing missing `packaging/debian/` target. `git diff --check` passed.

## 2026-11-29 12:09:25 +0100 — Verify MCP and Open WebUI examples

- All 11 MCPO cases passed. A disposable deployment called Sequential
  Thinking, inserted a measurement into SQLite and queried it after
  disconnected restore. The first run used an outdated database argument
  name. The rerun passed with the pinned server's `database_name` field.
  The project's own MCPO download prepared the new generation, and the
  next invocation reused it.
- The downloaded filters and license match the pinned upstream files.
  In a read-only WebUI container with networking disabled, Markdown
  Normalizer repaired a synthetic heading and Metadata ID Debug emitted
  the expected chat ID for the browser console. Browser installation was
  outside this run.
- All ten filter and guide-export cases passed. A wheel built from the
  local cache included all three functions and the MIT license at the
  new paths. Five of six documentation checks passed. The link check
  still reports the existing missing `packaging/debian/` target.

## 2026-11-29 11:55:44 +0100 — Verify the MCPO image fix

- The prior `loaf/mcpo:latest` reported missing Python tool support before
  downloading tools. Rebuilding the MCPO image and running
  `loaf download mcpo` prepared the configured Design Traceability,
  Review Tasks and Time Zones tools in `loaf-mcpo`. A second invocation
  reused the generation. Docker reported zero containers at the end.
- All ten local MCPO cases passed. Five of six documentation checks passed.
  The link check reports that `packaging/debian/`, linked from
  `AGENTS.md`, is missing in the working tree. `git diff --check` passed.

## 2026-11-29 11:45:04 +0100 — Verify MCPO examples and display names

- All ten MCPO cases passed, including the live Docker workflow in a
  disposable namespace. It verified the configured labels and alias fallback
  in the WebUI database, converted 08:00 UTC to 13:30 in Asia/Kolkata and
  retrieved a pending review task after the disconnected restore. The task
  server's OpenAPI schema excluded permanent deletion.
- The local database test confirmed that renaming a connection kept its
  disabled state and access grants. The baseline passed 317 of 370 cases
  with 53 opt-in skips. All six documentation checks passed separately.

[MCPO examples](../mcpo.md#example-definitions)

## 2026-11-29 11:35:06 +0100 — Verify the development cycle

The test host was Debian 13.8 in WSL2 with Python 3.13.5, Docker Engine
26.1.5 and Compose 2.26.1. Docker tests used isolated namespaces and a
separate terminal image tag.

- The baseline passed 317 of 370 discovered cases with 53 opt-in skips.
  The six documentation checks and shell syntax and diff checks passed.
  The initial baseline exposed two broken workflow links and fixtures
  that needed to check APT validation and the HTTP response body. The
  corrected assertions passed.
- All 41 Docker and Compose checks passed. The two stop cases took
  10.3 s from the previous checkout and 8.2 s with the revised fixtures
  when run back to back. The two terminal APT network cases took 41.8 s
  from the previous checkout and 23.0 s in the revised run.
- All seven Docker-backed terminal cases passed. The combined-source
  refresh rerun kept the workspace ID and a file under `/home/chat`.
  The local provisioner and runner checks passed after fixing the
  migration assertion. The independent audit reproduced the startup
  deletion of a legacy workspace, then verified that the migration
  check parks it and returns recovery instructions without removing it.
- All ten MCPO cases passed. The live check prepared two pinned npm
  tools and a pinned Python package, then invoked its console script
  and module over authenticated OpenAPI before and after a disconnected
  restore. Earlier runs found an incompatible upstream Time package
  version, the virtual environment's extra symbolic link and the
  archive validator's npm-only entry point check. The final run covered
  the corrected wheel and Python archive validation.
- `loaf setup create-file-repository` downloaded 43 packages and wrote
  `Packages.xz` under `install-cache/apt-test-repository/` in a temporary
  project. Both Debian package cases passed, including install and purge
  on Debian 12 and 13. The default package build produced the standalone
  and Debian package in `dist/`, and the embedded executable matched
  the standalone byte for byte.
- Six GPU model workflows, six CPU model workflows and the model catalog
  check passed. Interactive browser checks, native Debian GPU inference
  and the tagged release handoff were outside this cycle's verification.

[Test totals](testing.md#2026-11-29--development-cycle-tests) ·
[Implementation](development.md#2026-11-29--explicit-downloads-local-packages-and-terminal-startup)

## 2026-11-28 23:30:18 +0100 — Verify MCPO and relocated documentation

- The Docker-free baseline passed 315 of 368 discovered tests with 53
  skips. All 14 Compose contract cases and six documentation checks passed.
  The final documentation check followed the author's latest paths under
  `docs/specification`, `docs/issues` and `docs/records`.
- The opt-in MCPO suite passed all nine cases in Debian under WSL2 with
  Docker Compose 2.26.1. It prepared the pinned Memory and Sequential
  Thinking npm servers, started MCPO on its private network, rejected an
  unauthenticated schema request, and verified the saved admin-only tool
  connection in Open WebUI. It then archived the images and MCPO volume,
  removed the test volume, restored it, and read the original design
  graph through the restored server without a reachable npm registry.
  The earlier runs exposed a duplicate npm configuration argument and a
  missing WebUI build-context entry. The final run passed after both fixes.
- Both public serving dry runs used a temporary project's custom
  `special-tools.json` and planned MCPO before WebUI. The offline preview
  offered no downloads. A standalone build using cached dependencies
  opened `loaf docs testing`, its `verification` alias and `loaf docs mcpo`.
- Independent audit reproduced omission of a custom JSON definition,
  acceptance of an empty MCPO volume and expansion of a Unicode definition
  past the archive limit. The implemented checks now validate the prepared
  definition, image identity and platform, key, state directory and entry
  points. The suite checks custom and excluded backups and malformed
  payloads.
- GPU and model inference, a separate LAN npm mirror, and browser-driven
  model tool calls were outside the verification scope.
  [MCPO tests](../specification/testing.md#mcpo-checks)

## 2026-11-28 22:17:18 +0100 — Verify CLI, license builds and WebUI defaults

- Debian 13.8, Python 3.13.5, Bash 5.2.37 and Docker Compose 2.26.1.
  The Docker-free `loaf test` run passed 307 of 359 discovered cases
  with 52 skips. The skipped groups use Docker, model inference or the
  network. The restricted run stalled in an Open Terminal HTTP fixture.
  The run with local sockets first found the duplicate packaged notice
  had stale wording. After syncing both notices and refreshing the
  editable install from the wheel cache, the baseline passed. All six
  documentation tests and `git diff --check` passed separately.
- All 14 Compose contract cases passed, including typed WebUI settings
  in both profiles. The Docker archive round trip preserved the WebUI
  database fixture byte for byte. A disposable, network-isolated
  Open WebUI v0.13.4 reached health with image generation on and off.
  Both fresh databases had the 12 expected settings, the saved-function
  table and an empty image connection list. WebUI served the local Pyodide
  lock file. The first smoke-test assertion assumed SQLite returned
  numbers as text. The rerun accepted native numeric values.
- Both standalone license formats built from the cached runtime and
  wheels. The 8,411-byte index and 251,807-byte full license each matched
  their executable's `--license` output byte for byte. The Debian package
  built with `--full-licenses`, and its extracted standalone printed the
  full notice.
- An independent review passed 117 targeted tests, nine interactive Bash
  probes and 12 reverse proxy render checks across IPv4, IPv6 and wildcard
  bindings. It also resolved 58 local file and wheel member references in
  the license index. The review found a split-equals completion bug and
  Open WebUI's implicit OpenAI image connection. The final check covered
  both fixes.
- Live nginx and Apache service checks were skipped because their binaries
  were unavailable. Browser-side Pyodide execution, media generation,
  model inference and the tagged release workflows were outside this run.
  The Ministral deferral uses the earlier prompt results and a literature
  review. [Development record](development.md#deferred-ministral-3b-tool-calls)

## 2026-11-28 18:18:19 +0100 — Reconcile the audit backlog

- Scope covered the ToDo list, problems register, and their links to the
  implementation and verification records. The expected result was one open
  follow-up, item 4, with the original audit numbering intact.
- `../.venv/bin/python -m unittest tests.test_documentation` from
  `python-package/` passed **6 tests**. `git diff HEAD --check` passed.
  Verification was limited to the documentation and working-tree diff.

## 2026-11-28 18:10:55 +0100 — Verify terminal network and audit fixes

- Scope. Debian 13 in WSL2, Python 3.13.5, Docker Engine 26.1.5 and Compose
  2.26.1-4. Tests used the checkout with repaired artifact ownership and
  disposable Docker projects. The expected changes were host-only mirror
  access, syntax checks before service changes, and a smaller model tool
  list with the WebUI workspace operations available.
- The final default suite passed **302 tests**, with 52 opt-in skips. The
  Docker, Open Terminal and Debian package sweep passed **347 tests** in
  387.1 s, with six GPU cases skipped and one catalog failure for an interim
  sharded model tag. The final opt-in example uses the Ministral model from
  the existing catalog. The catalog rerun and a download dry run verified
  the selection and its new alias.
- The targeted checkout GPU inference test passed in 360.1 s. The test
  created its working directory under the repaired `.test-artifacts/` and
  checked placement and context through WebUI.
- APT validation passed on Debian 12 and 13 with networking disabled.
  The real BuildKit check built with an empty source and a disposable
  flat repository. The host fixture installed a package through
  `host.docker.internal` and had no default route.
- All **32 Open Terminal tests** passed after the APT and provisioner
  changes. They covered the reduced tool schema through Open WebUI, the
  workspace file browser and command streams, provisioner recreation with
  the chat retained, and the host-only mirror. The default suite verified
  the final prompt sentence separately.
- `run`, `build`, `stop`, `stop offline` and `restart offline` pointed to
  Docker access guidance with an intentionally unavailable socket. The
  trace test verified that preview and execution kept a synthetic secret
  out of their output and that BuildKit still received the source.
- A first-call Ollama probe used simplified tool schemas, 8192 context
  tokens, temperature zero, 24 ordinary questions and eight terminal
  tasks. Ministral used a tool for **8/24** ordinary questions with both
  the old and the reduced tool lists. The added direct-answer guidance
  lowered that to **3/24**. Every variant called a tool for **8/8** terminal
  tasks. The probe counted tool selections without executing commands.
  Qwen3 used a tool for **0/24** ordinary questions and **1/8** terminal
  requests with the same reduced schemas and a 250-token generation limit.
  The terminal example selects Ministral based on this probe. Two earlier
  attempts hit a sharded model tag and an HTTP 500 from Ollama.
- Documentation checks passed **6 tests**. The offline wheel build included
  the final Ministral model list and the APT parser. `git diff HEAD --check`
  passed.

## 2026-11-28 17:10:32 +0100 — Deep verification of the working tree

- Scope from 17:02 CET. Audit of the working tree over `557d58a`, following
  the development verification prompt. Tests used a fresh copy, an isolated
  runtime cache, Debian 13 in WSL2, Python 3.13.5, Docker Engine 26.1.5,
  Compose 2.26.1-4, Buildx 0.13.1 and an RTX 4070 Ti SUPER. The existing
  deployments remained up during the tests.
- Expected behavior. The published workflows should serve, transfer and
  restore using disposable data. `local` should keep explicit APT inputs,
  and the `connected` alias should preserve existing workspace data.
- `loaf test -v` with Docker, Open Terminal and model-catalog checks enabled
  passed **344 tests** in 373.6 s. That includes both Debian package tests,
  the online and offline Open WebUI terminal workflows, and the public
  manifest check. The six separately scheduled GPU tests were skipped in
  this run. The terminal fixture used the current provisioner and runner
  in a disposable image based on the loaded terminal image.
- `tests.test_docker_gpu` passed **6 tests** in 431.8 s, including offline
  GPU inference, Modelfile replay, failure recovery and archive mirroring.
  The copy supplied a writable artifact directory. The checkout's original
  `.test-artifacts/` still belongs to UID 65534 and has mode `0755`.
- The actual terminal Dockerfile built with default sources, a custom
  deb822 source, and a custom source plus a flat repository. All three
  images kept the base APT defaults for serving. A tiny signed `dists/`
  repository with a scoped `Signed-By` key installed a package in an
  `isolated` chat. Repository testing drew on Aptly's signed snapshot
  layout. Open WebUI's offline guide also confirmed the distinction between
  application offline settings and network isolation.
  [Aptly snapshot layout](https://www.aptly.info/doc/aptly/publish/snapshot/) ·
  [Open WebUI offline mode](https://docs.openwebui.com/tutorials/maintenance/offline-mode/)
- The **17,718,955-byte** standalone executable passed a cold handoff in
  120.0 s. The disconnected destination used Docker 28.5.2 and Compose
  2.40.3. It restored into a fresh daemon, ran an authenticated chat on CPU
  and rejected corrupted model weights during inference.
- Supplemental observations. An explicit legacy `connected` setting kept
  the same workspace container and file. An old isolated draft using an INI
  with no `network` setting was replaced on upgrade, and its fixture file
  disappeared. A same-configuration terminal start left the running
  provisioner bound to its earlier script. Source-only and `Enabled: false`
  APT entries suppressed the generated binary source. Verbose build preview
  printed a dummy mirror credential, and a non-UTF-8 source produced a
  traceback. The unavailable-socket probe confirmed the difference in CLI
  diagnostics. [Open problems and resolutions](../issues/issues.md)
- Documentation tests passed **6 tests**. Release scripts passed `bash -n`
  and `git diff HEAD --check` passed. This audit skipped a new large-model
  tool-call comparison, a separate CPU run of the full model-workflow
  matrix, and browser interaction with the Terminal pane.

## 2026-11-28 17:01:30 +0100 — Terminal network modes and APT defaults

- Scope: Python 3.13.5, Docker Engine 26.1.5, Compose 2.26.1-4 and existing
  local images in disposable namespaces. The checks left the running
  deployments alone.
- Expected: `internet` and `local` have the same outbound reach. Only
  `internet` keeps the image's default Debian sources when no custom source
  is set. Configured APT sources and repositories still apply in `local`.
- Observed: both modes attached to the same outbound bridge with a gateway.
  APT printed the image's Debian URLs in `internet` and no URLs in `local`.
  The first check used `indextargets`, which returned nothing with a fresh
  image's empty package lists. The rerun used `apt-get --print-uris update`.
  It and the two existing APT source and package-persistence cases passed
  in 70.7 s. The separate CLI restart case passed after switching from
  `isolated` to `local` and updating both APT paths. A fresh chat updated its
  package lists from the new configured repository.
- Default suite: **299 passed**, 51 opt-in checks skipped. Documentation:
  **6 passed**. An offline wheel build included the runtime Compose override
  and the packaged `internet` default.
- Skipped: the rest of the opt-in Docker, GPU and model catalog suites.

## 2026-11-28 16:52:15 +0100 — Chat APT settings after restart

- Environment: Python 3.13.5, Docker Engine 26.1.5 and Compose 2.26.1-4.
  Docker checks used local images and disposable projects. The author's
  running deployments stayed up.
- Implementation: runtime APT mounts use the configured paths, and only an
  active local repository URI suppresses the generated source. Expected:
  after restarting, a fresh chat mounts both current paths read-only and
  can update package lists from the new repository.
- Observed: **3 Docker APT tests passed** in 125.3 s. The CLI case changed
  both paths, switched from `.list` to `.sources` and ran `loaf restart`
  without a profile. The two other cases checked same-path source edits
  and package installation and persistence. The CLI case passed again in
  74.7 s with extra assertions for the source contents and the local URI in
  `apt-get update` output. The checkout's restart dry run also rendered the
  repository-only configuration.
- Docker-free suite with loopback available: **298 passed**, 50 opt-in tests
  skipped. The earlier sandboxed runs stalled and were canceled. Configuration
  and documentation checks: **24 passed**. The full opt-in Docker, GPU and
  model-catalog suites were outside this run.

## 2026-11-28 16:13:11 +0100 — Smaller standalone executable

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  Python 3.13.5, binutils `strip`; the pinned Python Build Standalone
  20261110 runtime from `install-cache/python/`. The author's offline
  deployment ran during the checks and stayed untouched. The fixture image
  `loaf/cold-test:28.5.2` that the handoff built was removed afterwards.
- Implementation: the build leaves bytecode out of the payload and strips
  the interpreter's symbol table; the launcher lets Python write bytecode
  into the runtime cache. Expected: a smaller executable with unchanged
  behavior and, after the first start, unchanged start time.
- Size: the executable built from the working tree before the change
  measured **22,554,355 bytes**, after it **17,716,015 bytes**. On the new
  payload, xz -9e gave 12,361,764 bytes and Zopfli with five iterations
  17,084,555 bytes, against 17,714,058 with gzip -9.
- Start time of `loaf version`, averaged over five runs: with the old payload
  0.056 s; with bytecode removed and `-B` kept, 0.296 s; with the new
  executable, 0.562 s for the first start including unpacking, then 0.058 s,
  with 134 bytecode files written into the runtime cache.
- The stripped interpreter imported `ssl`, `sqlite3`, `ctypes`, `lzma`,
  `bz2`, `dbm.ndbm`, `readline`, `curses`, `_decimal`, `venv`, `unittest`,
  `pydoc`, `urllib.request` and `loaf.cli`, loaded the `_dbm` extension,
  resolved `Py_GetVersion` through `ctypes`, ran pip and created a virtualenv.
- `scripts/build-release.sh --binary-only` passed its own checks.
  `release_handoff.py` ran the cold handoff with the new executable, from a
  connected source through backup to a disconnected Debian 13 host with
  restore, chat and the corrupt-weight check: **passed** in 112.6 s.
  `tests.test_debian` with `RUN_DOCKER_TESTS=1`, which builds the package
  with the new script and runs its executable on Debian 12 and 13: **2
  passed**. Docker-free suite: **343 passed**, 49 skipped.
- Not run: a build on a host without `strip`, where the symbol table stays.

## 2026-11-28 16:01:06 +0100 — Live command output in the Terminal pane

- Environment: as in the entry below. The author's deployment ran its online
  profile during this check and stayed untouched; the image
  `loaf/open-terminal:live-check`, built from the working tree for the check,
  was removed afterwards.
- Implementation: no change to loaf's code; a new live check in
  `terminal_server_checks.py`. Expected: the output of a command that a model
  starts reaches Open WebUI's command stream for the Terminal pane while the
  command runs, and the chat entry gets the output when the call returns.
- Upstream claims checked in the Open WebUI v0.13.4 image: the chat entry of
  `run_command` reads its output only from the tool result, the backend adds
  that result after the call has returned, and Open WebUI proxies the
  command list and output streams of Open Terminal 0.17.20 with the chat's
  session. The Terminal pane's behavior follows Open WebUI's documentation.
- `test_offline_and_connected_workspaces_survive_a_cold_restart` with
  `RUN_TERMINAL_SERVER_TESTS=1`, 15:58:36 to 16:00:27: **passed**, 110 s, for
  both profiles. Through Open WebUI and the terminal server, a four-second
  command without a wait appeared in the command list, and its second stdout
  and stderr lines arrived on its output stream while the call was still
  open; the call then returned `done` with all output.
- Docker-free suite at 16:01:06: **343 passed**, 49 skipped.
- Not run: the Terminal pane in a browser.

## 2026-11-28 15:28:56 +0100 — Audit of the fixes and core tasks

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER, Python 3.13.5, the checkout's `.venv`. Docker held the
  author's two stopped chat containers, the default namespace's volumes and
  networks and the four `loaf/*:latest` images; all stayed untouched. Every
  resource that the audit created was removed again, including the image
  `loaf/open-terminal:audit-1428` built from the working tree.
- Open Terminal, 14:56 to 14:59: `tests.test_terminal_server` with
  `RUN_TERMINAL_SERVER_TESTS=1` against the image built from the working
  tree: **27 ran, all passed**, 172 s. Through a disposable Open WebUI
  v0.13.4, the extended checks saw `features.system`, the terminal server's
  system prompt, the new `run_command` description, and a command without a
  wait that returned `done` with its output after two seconds.
- Restart on real Docker in a scratch namespace, 15:00 to 15:02: after
  `run offline --cpu`, `restart` without `--cpu` replaced the Ollama container
  with one that had `NVIDIA_VISIBLE_DEVICES=void` and no device request, and
  reported "Offline Ollama on CPU". After `run offline`, `restart` kept the
  GPU device request.
- Full suite with `loaf test -v --badges` and `RUN_DOCKER_TESTS=1
  RUN_GPU_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1 RUN_CATALOG_TESTS=1`, 15:02:34
  to 15:06:45 (the 15:06:45 entry): **336 ran, 1 error**. The error is the
  setup of the GPU model workflows: `.test-artifacts/` in the checkout belongs
  to root since 13:02, before this session, so the tests could not create
  their project there. Everything else passed, including the Debian package
  build, its installation on Debian 12 and 13 and the manual page's `groff`
  check. The GPU badge keeps its 11:22 run.
- GPU model workflows from a copy of the working tree, where the test
  directory was writable, 15:07:36 to 15:14:56: **6 ran, all passed**, 440 s.
- Python 3.10 and 3.11 in `python:3.10-slim-bookworm` and
  `python:3.11-slim-bookworm` with an editable installation: without Git, the
  12 cleanup tests stopped at the missing `git`; with Git and rsync installed,
  **342 passed** on both (73 and 65 skipped).
- The Verify workflow's wheel steps passed with a wheel of the working tree.
  A standalone executable built into a scratch directory refused `setup
  --force`, wrote the new settings and passed
  `release_handoff.py --chat-only` on CPU in 42.3 s, the check whose CPU
  placement test changed in commit 09176ed.
- Tool calls of small models, 15:16 to 15:27: Ollama 0.40.18 on the GPU
  received the 14 tools that Open WebUI offers, made from Open Terminal's
  schema, with eight terminal requests and two plain questions, three samples
  each (two for the last two models). Calls per variant: old description with
  Open Terminal's container prompt, old description without a system prompt,
  new description with the terminal server's prompt.

  | Model | Old, prompt | Old, none | New | Plain questions with a call |
  | --- | ---: | ---: | ---: | --- |
  | Granite 4.0 H 350M | 14/24 | 14/24 | 17/24 | none |
  | Ministral 3B Reasoning 2512 | 24/24 | 20/24 | 24/24 | 1 of 6 with the new prompt |
  | Qwen2.5-Coder 7B Instruct | 0/24 | 0/24 | 0/24 | none |
  | Qwen2.5 7B Instruct | 16/16 | 16/16 | 16/16 | none |
  | Qwen3 4B | 16/16 | 16/16 | 16/16 | none |

  Qwen2.5-Coder 7B chose the right tool almost every time but wrote the call
  as JSON text, which Ollama did not return as a tool call. This measures the
  first call of a single message, not a whole chat in Open WebUI.
- After the audit's changes: Docker-free suite **343 passed**, 49 skipped;
  `ComposeContractTests` with `RUN_DOCKER_TESTS=1` **15 passed**.
- Not run: the cold release handoff and its Debian package variant, the GPU
  badge from the checkout, and a whole chat with a live model through Open
  WebUI and the terminal server.

## 2026-11-28 14:54:54 +0100 — Fixes for the audit of commit efc1df5 and the core tasks

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  Python 3.13.5, the checkout's `.venv`. Docker held the author's two stopped
  chat containers of the default namespace and the four `loaf/*:latest`
  images; neither was touched.
- Implementation: the changes that the development record entry of 14:55
  lists. Expected: the decided behavior for problems 1 to 5, the manual page
  with one option section, one tool call per usual command and the terminal
  server's own system prompt.
- Docker-free suite: **342 tests, all passed**, 49 skipped. New or changed
  tests cover `--force` without part names, with `all` and with named parts,
  the `.old` copies and a link at their path, restart with CPU inference that
  serves, with `--cpu` and on GPU, the questions to Docker under the project
  lock for `restart`, `restart PROFILE` and `stop PROFILE`, the reply of an
  unreachable daemon, the parsing of `docker compose ps` and `docker inspect`
  output, `--env-file /dev/null` and the `.env` in `status`, the new settings
  and their validation, the restore into a mistyped and into a new project
  directory, the manual page sections, and the provisioner's `/system`, tool
  descriptions and added wait through its HTTP proxy.
- With `RUN_DOCKER_TESTS=1`: `ComposeContractTests` **15 passed**. Compose
  2.26.1 resolved the `.env`'s `OLLAMA_CONTEXT_LENGTH` only with
  `docker_env_enable`, and an exported `OLLAMA_IMAGE` won either way. A manual
  check confirmed that `--env-file /dev/null` and `COMPOSE_DISABLE_ENV_FILE=1`
  both disable `.env` on this Compose, and that the first also overrides
  `COMPOSE_ENV_FILES`.
- Observed manually in a scratch deployment: `setup --force` exited 2 with the
  pointer to `setup config --force`, which kept the previous settings in
  `config.ini.old`; `restart` with `DOCKER_HOST` at a missing socket exited 1
  with Docker's message; `-v run offline --dry-run` showed `--env-file
  /dev/null`; `restore --project-dir` with a missing directory exited 1
  without creating it. The rendered manual page passed `groff -man -ww -z`
  without warnings.
- Upstream claims checked in the Open Terminal 0.17.20 image and the Open
  WebUI v0.13.4 image: `OPEN_TERMINAL_EXECUTE_TIMEOUT` and its application to
  `run_command` and `get_process_status`, the 3-second limit of Open WebUI's
  `/system` request, its per-message `AGENTS.md` from the terminal home, its
  rendering of the Open Terminal tools by name, and native tool calling as the
  default. The research sources are linked in the terminal server guide.
- Not run in this step: the GPU, CPU model, Open Terminal Docker and catalog
  groups, release builds, `release_handoff.py`, and a chat with a live model.

## 2026-11-28 12:22:07 +0100 — Independent audit of commit efc1df5

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER (driver 610.88), Python 3.13.5. A fresh clone of commit
  efc1df5 in a scratch directory on the 7.6 GB `/tmp` tmpfs, with its own
  virtualenv, the checkout's `install-cache/` copied in and `loaf setup tests`.
  Images built from the BuildKit cache with the checkout's settings and the
  terminal server enabled in a scratch configuration directory. Docker held
  nothing at the start and holds no containers, volumes or networks
  afterwards; the four `loaf/*:latest` images, the `python:3.10-slim-bookworm`
  and `python:3.11-slim-bookworm` images and the BuildKit cache stay.
- Docker-free suite in the checkout's `.venv` at 12:00: **336 tests, all
  passed**, 64 skipped. In the fresh clone the CI failure
  `test_offline_with_a_connected_terminal_network_notes_the_access` (1 != 0)
  reproduced: the checkout passed only because of its Git-ignored terminal
  key. After the fix, the clone passed **336 tests** on Python 3.13 (64
  skipped) and in `python:3.10-slim-bookworm` (73 skipped) and
  `python:3.11-slim-bookworm` (65 skipped) containers with an editable install.
  Python 3.12 was not available.
- Verify workflow's wheel steps in the clone: the license file test, `loaf
  setup` in an empty directory, the packaged provisioner check, `download
  --dry-run`, `run offline --cpu --dry-run` and `integration tether` passed.
  The failed CI run had skipped them and the Debian package job.
- Full suite in the clone with `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1
  RUN_TERMINAL_SERVER_TESTS=1 RUN_CATALOG_TESTS=1`, 12:05:03 to 12:16:09:
  **336 ran, all passed, none skipped**, 666 s, including the Debian package
  build and installation on Debian 12 and 13. The GPU transfer test peaked at
  about 5.8 GB of the tmpfs.
- The author's failure of
  `test_restore_inside_a_backup_folder_restores_into_it_or_changes_nothing`
  reproduced with `VIRTUAL_ENV` set to the checkout's `.venv`. After the fix,
  the suite passed **336 tests** with and without `VIRTUAL_ENV`, also through
  `loaf test`.
- After the documentation changes, `tests.test_documentation` passed. A
  script check confirmed that moving link lines kept every link and left the
  text otherwise unchanged.
- Observed problems, reported to the author:
  - `loaf restart` without a profile and with an unreachable Docker daemon
    ended with "No serving profile of loaf runs", exit status 2.
  - In a deployment from the wheel, `loaf setup --force` without part names
    replaced `config.ini`, so `namespace = prod` and `backup_dir` were gone,
    and deleted a `docs/notes.txt` that the user had created. A dry run in a
    checkout announced the replacement of its tracked `config/config.ini`.
  - A project `.env` with `OLLAMA_IMAGE` changed the resolved Compose
    configuration; neither `status` nor `-v` showed it.
  - `restore --project-dir` with a missing directory created it before it
    reported that no backup exists.
- Not run: `release_handoff.py`, the CPU model workflows, upgrades of the
  Debian package, setup steps that use APT and a Docker daemon restart. A real
  check of `restart` after `run offline --cpu` was stopped by the author after
  it had started offline serving; its containers, volumes and networks were
  removed.

## 2026-11-28 11:55:19 +0100 — Own deployment files and loaf restart

- Environment: as in the entry below; images built from the cache with the
  checkout's settings and the terminal server enabled in a scratch
  configuration directory, removed afterwards with everything else.
- Docker-free suite: **336 tests, all passed**, 64 skipped. New tests cover
  the restart plan, restart with and without a profile, the refusals without
  a serving profile, with both and in a dry run, the running installation's
  files for a project with its own `compose.yml` and an old link, the project
  check with settings or `--config-dir`, and the pointer from
  `link-docker-project`.
- With `RUN_DOCKER_TESTS=1`: `tests.test_docker` **41 ran**; three tests
  failed while they still relied on a project-root Compose file. After their
  rewrite, `DockerTests` **5 passed**, including the stop tests with the
  packaged downloader and the model merge through the CLI.
- Manual run on CPU in a new directory prepared by `loaf setup`, without a
  link: `restart` without a running profile refused and named
  `restart offline`; `run offline --cpu`, then `restart --cpu` replaced the
  offline containers and reported them ready; `restart online --cpu` switched
  profiles, WebUI answered `/health`, and `stop` removed every container.
- Not run: the GPU, Open Terminal Docker and catalog groups, release builds
  and `release_handoff.py`, whose cleanup changed to `loaf docker rm all`.

## 2026-11-28 11:35:00 +0100 — Fixes for the audit of commit c223ab7

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER, Python 3.13.5. The checkout's `.venv` for the
  Docker-free suite and a scratch virtualenv with the editable checkout and
  the pinned test packages for the badge runs. Images were built from the
  cache with the checkout's settings and the terminal server enabled in a
  scratch configuration directory. Docker held nothing at the start and holds
  nothing afterwards; the BuildKit cache stays.
- Docker-free suite: **338 tests, all passed**, 64 skipped.
- Full suite with `loaf test -v --badges` and the Docker, GPU, Open Terminal
  and catalog opt-ins (11:22:28 entry): **338 ran, 337 passed, 1 failed**,
  667 s. `test_docker_rm_removes_exactly_the_deployments_resources` still
  passed the former `--yes`, which now only names `--force`; the failed run
  left its volume and network behind, which were removed by hand. After the
  fix, `loaf test --badges` with `RUN_DOCKER_TESTS=1` (11:33:05 entry):
  **338 ran, all passed**, 11 skipped, among them the four Open Terminal
  Docker tests, so the Open Terminal badge shows that run's 15 cases.
- Manual checks: plain `setup` in an empty directory with the checkout's
  loaf created settings and guides but no `docker-project` link, and
  `run offline --cpu --dry-run` found the packaged Compose file. A second
  `setup` kept both files and named `--force`; `setup docs config --force`
  replaced them. `setup --terminal-server-key` and `docker rm all --yes` named
  their new form. In a copy of the working tree, the source setup command
  ended with `source .venv/bin/activate`. `run offline --dry-run` with a
  missing key refused and named `./loaf --config-dir … setup terminal-server-key`.
- Not run: the CPU model workflows, release builds and `release_handoff.py`,
  the Debian package checks outside the suite, setup steps that use APT and a
  Docker daemon restart for the new restart policy, which the Compose
  contract test checks in the resolved configuration.

## 2026-11-28 10:10:02 +0100 — Independent audit of commit c223ab7

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER, Python 3.13.5. A fresh clone of commit c223ab7 in a
  scratch directory, prepared with the README's source setup command and
  `loaf setup tests`. Docker held no containers, images or volumes at the
  start; everything the audit created was removed afterwards, the BuildKit
  cache stays. Only this entry changed in the checkout.
- Docker-free suite in the checkout's `.venv`: **334 tests, all passed**, 63
  skipped.
- Full suite in the clone with `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1
  RUN_TERMINAL_SERVER_TESTS=1 RUN_CATALOG_TESTS=1`: **334 ran, 333 passed, 1
  error, none skipped**, 634 s. The error in
  `test_model_archive_mirrors_the_store_without_restarting_connected_services`
  was `No space left on device` in `/tmp`, a 7.6 GB tmpfs that the audit's
  own backup copies half filled. Run alone after freeing them, it **passed**.
- Real workflow on the GPU with the checkout's settings (CUDA 12 recipe,
  terminal server enabled): `setup`, `setup --terminal-server-key`, `build`,
  `download`, `run offline`; sign-up, a reply from Granite-4.0-H-350M and a
  saved chat through the Open WebUI API. A full `backup` (seven types,
  1.9 GB, 84 s) and `backup --verify` passed. After `docker rm all --yes`, the
  backup folder was copied elsewhere and `./loaf setup`, `./loaf restore`
  and `./loaf run offline` ran in it: the account signed in, the saved chat
  was unchanged and a new reply arrived. `stop online` kept offline serving
  and the terminal server; `run online` and then `stop offline` kept the
  online services and the terminal server. Standalone setup in an empty
  directory with the backup's launcher and `restore --dry-run` worked.
- Observed problems, reported to the author:
  - After `restore` brought `source` into a project that standalone setup had
    prepared, setup by another release replaced `docs/` with its guides. The
    checkout's tracked guides were deleted or changed and an uncommitted edit
    in `docs/instructions/development.md` was lost. Reproduced by setting
    `docs/.loaf-docs` to `0.4.0` before `./loaf setup`.
  - `run offline --dry-run` succeeded with a missing terminal key; the real
    run and `backup --dry-run` refused it.
  - After the source setup command, the printed key command named the
    bootstrap interpreter without `PYTHONPATH` and failed with
    `No module named loaf`.
- Not run: the CPU model workflows, release builds and `release_handoff.py`,
  `upgrade`, setup steps that use APT, and a Docker daemon restart.

## 2026-11-28 04:15:50 +0100 — loaf run and profile stops

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  Python 3.13.5 in the checkout's `.venv` and in a scratch virtualenv with
  the test packages.
- Docker-free suite: **334 tests, all passed**, 63 skipped without and 48
  with the test packages. New tests cover the stop plan for one profile, the
  kept terminal server while the other profile serves, the dry-run note, the
  run profiles, the pointer from the former commands and their completion.
- Real Docker run in the namespace `audit4` with images built from the cache
  (CPU recipe, terminal server enabled): `run offline --cpu` started Ollama,
  WebUI and the terminal server; `stop online` left all three running;
  `run online --cpu` replaced the offline services and kept the terminal
  server; `stop offline` left the online services and the terminal server
  running; `stop online` then stopped everything; `loaf offline` named
  `loaf run offline`. All resources were removed afterwards.
- Not run: the Docker, Open Terminal and GPU suites, which the change touches
  only through the command name.

## 2026-11-28 04:10:00 +0100 — Fixes for the audit of commit 7263cf5

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER, Python 3.13.5. The checkout's `.venv` (repaired by the
  author) and a scratch virtualenv with the pinned test packages. Docker work
  used the namespaces `audit3` and the test suites' own names; all images,
  containers and volumes were removed afterwards, the BuildKit cache stays.
- Docker-free suite: **332 tests, all passed**, 48 skipped with the test
  packages and 63 without them. All sources compile with Python 3.10.
- With `RUN_DOCKER_TESTS=1`: the Docker classes **35 passed**; the Open
  Terminal suites **32 passed**, including the APT source test that now keeps
  the chat container; the GPU model workflows **6 passed**; the Debian package
  tests **2 passed**, building with `build-release.sh --debian-only` and
  installing on Debian 12 and 13.
- Release builds: `--binary-only` produced a 22.5 MB executable, before
  39.7 MB, and passed the build's own checks, including the new backup
  preview. `--debian-only` produced a package with the executable; lintian
  2.x in `debian:13-slim` reported no errors with the new override.
- `release_handoff.py` with both artifacts: **Cold release handoff passed in
  137.1 s**, with authenticated CPU inference, the disconnected destination's
  `backup --verify` by the Debian package's launcher, restore, chat replay and
  the corrupt-weight check.
- Real workflows with the new executable, images built by `loaf build` (CPU
  recipe, then CUDA 13): setup creating `config.ini` and `models.ini` but no
  key, `offline` naming `setup --terminal-server-key`, sign-ins that survived
  `stop`, restarts and both profile switches, the session key in the WebUI
  volume, `setup --create-file-repository` and `apt-get install` from it in a
  chat, the chat container, its file and package kept after switching to
  another loaf installation, a full backup without `SHA256SUMS`, `--verify`
  matching the recorded launcher hash, adopting and restoring the folder with
  the pre-backup sign-in token still valid, `restore volumes` from a backup
  without `terminal`, and `restore models` merge and `--delete` without
  scratch leftovers.
- Observed and documented: a restored `apt_repository_dir` setting needs its
  directory, which no archive type carries.
- Not run: the catalog check and the CPU variant of the model workflows.

## 2026-11-27 23:25:39 +0100 — Independent audit of commit 7263cf5

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER, Python 3.13.5 in a scratch virtualenv with the checkout
  installed editable and the pinned packages from `tests/requirements.txt`.
  The checkout's `.venv` and `install-cache/` still belong to root and were
  not used. The Docker daemon started with no images, containers or volumes.
  A standalone executable was built with `scripts/build-release.sh
  --binary-only` in a scratch clone. All Docker work used the namespaces
  `audit1`, `audit2` and `other` and port 3999, and was removed afterwards;
  only the BuildKit cache (3.2 GB) remains.
- Docker-free suite: **323 tests, 1 failed, 48 skipped** before the change in
  the next point: `test_fences_and_local_links` for
  `docs/issues/issues.md`. After the author's edit of that file and
  the link-checker change, `tests.test_documentation` and
  `tests.test_deployment` passed (25 tests).
- With `RUN_DOCKER_TESTS=1`, `ComposeContractTests`, `BuiltImageTests`,
  `ShellHelperTests` and `DockerTests` ran **35 tests: 34 passed, 1 failed**.
  `test_stop_keeps_container_when_removal_is_disabled` still calls
  `loaf stop -n`, which the 22:30 change removed.
- With `RUN_TERMINAL_SERVER_TESTS=1`, `tests.test_terminal_server` and
  `tests.test_open_webui_filter` passed **30 tests**.
- With `RUN_GPU_TESTS=1`, `tests.test_docker_gpu` passed **6 tests** after
  `/tmp` was enlarged to 20 GB; the first run failed with `No space left on
  device` while writing an archive.
- Real workflows with the standalone executable and images built by
  `loaf build` (CPU recipe, then CUDA 13): standalone setup, `status`,
  `download` of the default model, `offline --cpu` and `offline` with an
  authenticated Open WebUI chat (100% GPU placement for the GPU run),
  terminal draft and chat workspaces through the provisioner (isolation
  probes, idle stop after closing a detached shell, removal after the chat
  was deleted, refusal of another account's chat), `backup --export`,
  `loaf docker rm`, and `restore --import --cpu` into a fresh folder followed
  by sign-in, chat and the restored user folder. All passed.
- Transfer workflows with stand-in images: full backup with a linked
  `models.ini`, `backup --verify`, adopting the folder with `setup`, refusal
  of a WebUI volume with data before any change, full restore,
  `--no-terminal-server` backup and restore (terminal disabled, connection
  row removed), `restore models --delete`, `restore models --namespace
  other`, and corrupted and truncated archives. All behaved as documented.
- Problems found: setup next to a downloaded release `SHA256SUMS` fails;
  `loaf link-docker-project` in the guides and the Verify workflow no longer
  exists; `restore volumes` fails for backups without `terminal`; Open WebUI
  sessions end whenever its container is recreated; backups from the Debian
  package or a wheel need a release executable that dry runs do not check;
  `clean --full` keeps `install-cache/` once it holds the Python runtime
  downloads; and smaller CLI and documentation issues.
- Not run: the catalog check, the Debian package checks and the release
  handoff.

## 2026-11-27 22:29:54 +0100 — Fixes for the audit of commit 0c47cf0

- Environment: Debian 13 in WSL2, Python 3.13.5 in a scratch virtualenv with
  the checkout installed editable and the pinned test packages. The
  checkout's `.venv` still belongs to root and was not used. Tests ran with
  `PYTHONDONTWRITEBYTECODE=1` because `src/loaf/__pycache__` belongs to root.
- Docker-free suite: **323 tests, 322 passed, 1 failed, 48 skipped**. The
  failure is `test_fences_and_local_links` for
  `docs/issues/issues.md`, whose links start at the repository root
  instead of the file's directory. It failed the same way before these
  changes and was left unchanged, since the file belongs to the author.
- New or changed tests cover config links through backup, `--verify` without
  temporary copies and restore, links refused outside their scope, target
  volume checks before any change, `--no-terminal-server` backups and their
  restore, single-line settings edits and the `[launcher] version` rename,
  dry-run errors, the cached Python runtime in `installers`, the `setup` hint
  for a missing key, `--namespace`, `--wait-timeout 0` and negative values,
  `offline --models-file`, the stop options, refused abbreviations, the
  connected-network note, `--allow-root`, standalone setup from a wheel,
  `clean --full` questions, the systemd units, the Continue YAML, chat
  containers with inherited Compose labels and closing disconnected shells.
- `bash -n scripts/build-release.sh` passed. The script's cached-download
  path did not run: it needs network access for the first download.
- Skipped: the Docker suite, including the fixed
  `test_archive_round_trip_preserves_model_names_and_webui_data`, because the
  Docker daemon (Engine 26.1.5, Compose 2.26.1-4) had no local images or
  containers. Also skipped: the GPU and CPU model tests, the Open Terminal
  Docker tests, the Debian package checks and the release build.

## 2026-11-27 18:21:36 +0100 — Independent audit of commit 0c47cf0

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  RTX 4070 Ti SUPER, Python 3.13.5 in a scratch virtualenv with the checkout
  installed editable and the pinned packages from `tests/requirements.txt`.
  The checkout's `.venv` was unusable for the checkout owner: it is owned by
  root and links to `/root/.pyenv/versions/3.13.2/bin/python3.13`.
  `/tmp` is a 7.6 GB tmpfs. The default deployment was serving the online
  profile with the terminal server and stayed running throughout.
- The Docker-free suite passed **306 tests with 48 skips**.
- With `RUN_DOCKER_TESTS=1`, `ComposeContractTests`, `BuiltImageTests`,
  `ShellHelperTests` and `DockerTests` ran **35 tests in 60 s: 34 passed,
  1 failed**. `test_archive_round_trip_preserves_model_names_and_webui_data`
  failed because it patches `transfer.VOLUMES` with full volume names, and
  `volume_names()` now adds the namespace prefix. Docker created four empty
  `loaf-loaf-archive-test-…` volumes, which were removed by hand.
- Read-only checks against the live deployment: `loaf status` passed, and
  `loaf docker ps` listed the provisioner's chat containers as Compose service
  `terminal-server`. The chat containers inherit the Compose labels of the
  `loaf/open-terminal` image.
- Workflows in scratch projects with a stand-in launcher:
  - A backup with a symlinked `config/models.ini` passed `backup --verify`,
    and restoring it failed with `Invalid file in config.tar`.
  - In an `auditNNN` namespace, `loaf restore` of `config` and `webui` into
    a deployment whose WebUI volume held data published `config.ini`, then
    failed with `Restore requires empty volumes`.
  - After restoring a backup made with `--namespace v2`, the restored
    `config.ini` had lost all of its comments.
  - `restore models --import --wait-timeout -5` ended with an uncaught
    `ValueError` after the restore.
  - `loaf setup` with a wheel-installed launcher in an empty directory
    reported `No compose.yml … Run loaf setup`.
  - The command in `docs/models.md`,
    `loaf download --models-file config/model.6gb.ini`, failed because the
    file does not exist.
- Not run: GPU and CPU model workflows, the Open Terminal Docker tests, the
  Debian package checks and the catalog check. Workflows that stop the
  default deployment were not run.

## 2026-11-27 17:41:03 +0100 — Open WebUI terminal connection preset

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4, the
  local `loaf/open-webui:latest` with Open WebUI v0.13.4, Python 3.13.5 in a
  scratch virtualenv with the checkout installed editable.
- Open WebUI's seeding, access and tool-server code was read in its v0.13.4
  sources: `config.py`, `models/config.py`, `utils/access_control`,
  `routers/configs.py`, `routers/terminals.py`, `utils/terminals.py` and
  `env.py`.
- A disposable image built from `loaf/open-webui:latest` added the start
  script and entrypoint. It ran without a network on a temporary volume with
  a mounted key and `LOAF_TERMINAL_WEBUI_ACCESS=users`. After signup, the admin
  API returned the `loaf-terminal` connection with the bearer key, `server_type`
  `terminal` and the read grant for every account. The admin terminal list
  showed it, and `docker inspect` did not contain the key. A second start on
  the same volume with `admins` kept the stored connection.
- With `RUN_DOCKER_TESTS=1`, the **13 Compose contract tests** passed,
  including both WebUI services with the key secret. The Docker-free suite
  passed **306 tests with 49 skips**.
- Not run: access for a non-admin account, a full `loaf build` of the WebUI
  image and `BuiltImageTests` with its new entrypoint.

## 2026-11-27 17:27:28 +0100 — Bash completion

- Environment: Debian 13 in WSL2, Bash 5.2, bash-completion 2.16.0, Python
  3.13.5 in a scratch virtualenv with the checkout installed editable.
- `tests.test_completion` passed **9 tests**. They ran the generated script
  in Bash and checked install and removal in a temporary data directory.
  bash-completion 2.16 loaded the per-user script through
  `__load_completion`. The Docker-free suite passed **303 tests with 48
  skips**.
- With `RUN_DOCKER_TESTS=1`, the Debian package contents case passed. The
  built `loaf_0.4.0_all.deb` contained
  `/usr/share/bash-completion/completions/loaf`, and the extracted script
  completed `loaf docker rm` to the five resource types.
  `loaf docs loaf.1 | groff -man -Tutf8 -ww -z` printed no warnings.
- Not run: the install-and-purge case in Debian 12 and 13 containers, which
  would pull the Debian images. Its new completion checks are therefore
  untested.

## 2026-11-27 17:17:47 +0100 — Readiness wait on a terminal

- Observed by the author during `loaf online` on a terminal: Compose's
  progress block repeated after the first elapsed-time line.
- A new case in `ProgressTests` checks that the readiness wait prints the
  elapsed time without a terminal and nothing on one. The Docker-free suite
  in the checkout passed **294 tests with 48 skips**. A live `loaf online` on
  a terminal has not been repeated since the change.

## 2026-11-27 17:05:00 +0100 — Terminal review and apt in chat containers

- Environment: as in the entry below. The terminal checks used the local
  terminal image, built from commit 5c2b836 at 16:35. A disposable
  `loaf/open-terminal:loaf-test` added the changed provisioner and runner and
  the APT settings. `loaf/open-webui:latest` was tagged from the local
  WebUI image for the run.
- The provisioner unit tests passed **12 tests** inside the terminal image,
  and the runner test **1 test**. Both ran offline with the copy mounted
  read-only. After the change to the model instructions, the image was gone,
  so the **13 provisioner tests** ran in the scratch virtualenv with the
  pinned `aiohttp` 3.11.16 and `yarl` 1.19.0 and passed. With those
  packages, the Docker-free suite passed **293 tests with 48 skips**; the
  local proxy tests ran as well.
- With `RUN_TERMINAL_SERVER_TESTS=1`, all **4 Open Terminal Docker tests**
  passed in 171 seconds: local APT as root, the runtime source, the backup
  round trip and the online and offline serving cases. The serving cases
  covered the working-directory menu and the removal of a deleted chat's
  container.
- Probes in containers with the chat container's capabilities and mounts:
  - Isolated, with a local repository and the image's `debian.sources`
    still active: `apt update` exited 0 with three `Failed to fetch`
    warnings for `deb.debian.org`. With `debian.sources` hidden, only the
    repository was read.
  - `apt install` before an update reported `Unable to locate package`.
    Without `-y` and without a terminal, it aborted at `Continue? [Y/n]`.
    With `APT::Get::Assume-Yes`, it installed.
  - A dependency, a post-install script that creates a system user, `sudo`,
    a local `.deb`, `dpkg -i`, purge, `apt-cache search` and `apt show`
    worked.
  - Outbound: `apt-get update`, `jq` and `tree`, `redis-server` with its
    service user and a build against `libssl-dev` worked. `policy-rc.d`
    prevented the service from starting.
- At 17:01:57, about when the run finished, all containers of the running
  `local-inference` deployment were stopped with signal 15 and removed.
  Docker then pruned containers, networks, all unused images and the build
  cache at 17:02:07–17:02:11, which left no images. The tests do not prune,
  and they use only their own `loaf-test-*` projects and tags. The
  `ollama`, `open-webui` and terminal user volumes remained.
- After the patch was applied to the checkout and `network = outbound` became
  `connected`, the Docker-free suite passed **293 tests with 48 skips** in the
  checkout, from a scratch virtualenv with an editable install, because the
  checkout's `.venv` points at root's interpreter. `loaf --dry-run online`
  accepted the working configuration and planned for deployment `loaf`. A
  configuration with `network = outbound` failed with `expected isolated or
  connected`.
- Not run: the full image build with `loaf build`, Docker Engine 28 or
  newer, native Debian, and the documented direct volume copy for upgrades,
  which needs the new images.

## 2026-11-27 16:50:40 +0100 — loaf Docker names and loaf docker commands

- Environment: Debian 13 in WSL2 (kernel 6.18.58.1), Docker Engine 26.1.5,
  Compose 2.26.1-4, Python 3.13.5 in a scratch virtualenv with an editable
  install. The checkout and its `.venv` were owned by root at the time, so
  the runs used a copy of the checkout at commit 5c2b836 plus the changes.
- Before the changes, the Docker-free suite passed 280 tests with 58 skips.
  After them, it passed **291 tests with 59 skips**. The skips were the
  opt-in Docker, GPU, Open Terminal Docker and catalog cases.
  [Test commands](../specification/testing.md#verification-coverage)
- With `RUN_DOCKER_TESTS=1`, `ComposeContractTests` and
  `DockerTests.test_docker_rm_removes_exactly_the_deployments_resources`
  passed **13 tests**. The case needed `loaf/ollama-online:latest`, which was
  tagged from the existing `local/ollama-online:latest` for the run and
  removed afterwards.
- Manual run against a disposable deployment `loaf-claude-check` with a
  running and a created Compose container, a chat container, both network
  and volume kinds and an extra image tag: `loaf docker ps` listed exactly
  these 8 resources. `rm volumes` refused while containers remained, and
  `rm all` without a terminal refused without `--yes`. `rm all --yes -v`
  stopped the running service, removed the 8 resources in order and kept the
  image's other tag. A running deployment under the old names was untouched.
- `loaf docs loaf.1 | groff -man -Tutf8 -ww -z` printed no warnings.
- The Compose warning conditions were checked in the Compose source:
  `ensureVolume` in v2.26.1 and `warnUnmanagedVolumes` on the main branch
  test only `com.docker.compose.project`.
- Not run: GPU and CPU model workflows, the other Docker transfer and stop
  cases, Open Terminal Docker cases, Debian package checks and the model
  catalog.

## 2026-11-27 13:37:43 +0100 — Terminal container per chat with Docker acceptance runs

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1,
  Buildx 0.13.1, the checkout's `.venv` on Python 3.13.5, and the existing
  `local/open-webui:latest`. The test image `local/open-terminal:loaf-test`
  was built from the checkout; the base image came from ghcr.io and the
  packages from Debian. `local/open-terminal:latest` was left unchanged.
- Docker probes with disposable names checked three behaviors:
  - a missing volume subpath is refused, and an existing one shows only that
    folder;
  - a stopped container keeps `/home/chat` across network disconnect,
    removal, recreation and reconnect;
  - `apt-get` and `sudo` work as root with the selected capabilities and
    `no-new-privileges`.
- Docker-free suite (`python -m unittest discover -s tests -t .` from
  `python-package/`, every opt-in flag set to 0): 280 cases passed in 9.7
  seconds with 58 skips.
- Inside the test image: `ProvisionerTests` (11 cases) and `RunnerTests`
  (1 case) passed.
- `RUN_DOCKER_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1
  LOAF_TEST_TERMINAL_IMAGE=local/open-terminal:loaf-test`, production
  isolation with `inhibit_ipv4`:
  - the APT case passed in 48.7 seconds;
  - the runtime source and backup cases passed in 62.6 seconds;
  - the Open WebUI serving case passed for both profiles in 142 seconds.
- Earlier attempts found the log driver error and the `HOME` choice that the
  development record describes. One run without the test image ran two Docker
  cases against the stale `local/open-terminal:latest`, because the class's
  skip decorator was lost. They failed as expected, and the decorator is
  restored.
- Not run: `network = outbound` with real Docker (unit tests only), Docker
  Engine 28's isolated gateway mode, the model workflows, `test_debian` and
  the release handoff.

## 2026-11-27 12:48:51 +0100 — Group-readable system restores and the terminal key

- Environment: Debian 13 in WSL2, the checkout's `.venv` on Python 3.13.5,
  run as a non-root user.
- Docker-free suite with every opt-in flag set to 0
  (`python -m unittest discover -s tests -t .` from `python-package/`):
  279 cases passed in 10.2 seconds with 58 skips for the opt-in groups.
- A new transfer case restores `config`, `installers` and `chats` with
  `--system` into simulated `/etc/loaf` and `/var/lib/loaf` directories,
  with simulated Docker calls and the current user's group as the system
  group. It checks:
  - settings, Modelfiles and installers at 0640 with their directory's
    group, and new directories at 0750;
  - the system key path kept in the restored settings;
  - the key at 0640;
  - no key under `/var/lib/loaf/config/`;
  - a `--system` follow-up.
- Further checks:
  - a portable restore leaves `config.ini` at 0600;
  - a settings file aimed at the key's path is refused without `chats`,
    and the key is unchanged.
- Not run: a restore as root with a real `docker` group, a host with the
  Debian package, `test_debian` and the other Docker suites.

## 2026-11-27 12:00:34 +0100 — Backup folder hints and the `--system` hint

- Environment: Debian 13 in WSL2, the checkout's `.venv` on Python 3.13.5.
- Docker-free suite with every opt-in flag set to 0
  (`python -m unittest discover -s tests -t .` from `python-package/`):
  277 cases passed in 9.3 seconds with 58 skips for the opt-in groups.
- Transfer cases with simulated Docker calls cover:
  - the hint block for `./loaf` and `./loaf offline` in a backup folder,
    with exit status 2;
  - `Next: ./loaf restore` and the docs hint after setup, and
    `Next: ./loaf offline` after restore;
  - `--archive` in setup's hint for a versioned backup;
  - the `--system` restore hint before and after the move, with the
    installed system deployment simulated;
  - the long follow-up form for a restore run from another directory;
  - the "No backup found" hint naming a backup of another version.
- Rendered the hints once from the test fixture and read them. Not run: a
  real standalone executable, a host with the Debian package, and the Docker
  suites.

## 2026-11-27 11:12:19 +0100 — Backup folder as project and overwriting source restores

- Environment: Debian 13 in WSL2, the checkout's `.venv` on Python 3.13.5.
- Docker-free suite with every opt-in flag set to 0
  (`python -m unittest discover -s tests -t .` from `python-package/`):
  276 cases passed in 9.1 seconds with 58 skips for the opt-in groups.
- New transfer cases with simulated Docker calls cover:
  - setup and restore in a renamed copy of a backup folder, which becomes
    the project with the unchanged backup in `backup/<archive name>/`;
  - an existing target directory and a read-only folder, both of which
    leave the backup in place;
  - a source restore over existing files and links that keeps other files,
    and a file-over-directory conflict that changes nothing;
  - rollback of a failed source publish.
- Not run: the Docker suites, and a restore on real read-only media or
  with a real standalone executable. The release handoff runs the backup's
  launcher from a separate project directory, which this change does not
  alter.

## 2026-11-27 10:35:35 +0100 — `loaf package` and the Docker-free suite

- Environment: Debian 13 in WSL2, the checkout's `.venv` on Python 3.13.5,
  `dpkg-deb` installed, `lintian` not installed.
- Docker-free suite with every opt-in flag set to 0
  (`python -m unittest discover -s tests -t .` from `python-package/`):
  273 cases passed in 9.4 seconds with 58 skips for the opt-in groups.
- `loaf package debian` ran against a scratch copy of the working tree.
  A running `loaf download` held the checkout's project lock during the
  first attempt, and the copy keeps the checkout's `dist/` and wheel cache
  unchanged. The copy's wheel cache held only setuptools 84.2.1. The command
  built the launcher wheel and `dist/loaf_0.4.0_all.deb` (133,832 bytes) in
  3.2 seconds and exited 0. A second run reused the cached wheel. The
  expected system files, the bundled guides and a manual page listing
  `package` were present. An earlier run under the name `export` also
  checked the control fields and the absence of `__pycache__` and record
  files. `lintian` did not run.
- `loaf package binary debian --dry-run` previewed both targets. `loaf export`
  and `loaf package` without a target fail with a parser error. A real
  `package binary` did not run; the existing `dist/loaf` was kept, and the
  mocked launcher test covers the script call. The Debian container install
  test (`test_debian`, Docker opt-in) did not run.



## 2026-11-26 20:35:45 +0100 — Full suite with every opt-in and a code review

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  the author's rebuilt `.venv` on pyenv Python 3.13.2, the rebuilt
  `local/open-terminal:latest`, and an NVIDIA GPU visible to Docker.
- `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1 RUN_CATALOG_TESTS=1 ./loaf test -v`
  without `--badges`: all 268 cases passed in 660 seconds with no skips. The
  author's own deployment ran in the online profile during the run.
- A review of the uncommitted changes found seven important and three minor
  issues. Three were reproduced with the CLI: `restore volumes` asks for
  `chats` on an archive without them, a truncated archive and an unusable
  `--project-dir` end in Python tracebacks. They are not fixed yet; see the
  development record.
- After the change of model names, the launcher, documentation and transfer
  cases passed (88 cases).

## 2026-11-26 19:55 CET — Author's full run and the rebuilt terminal image

- The author rebuilt the project's `.venv` on pyenv Python 3.13.2 and ran
  `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1 RUN_CATALOG_TESTS=1 ./loaf test -v`
  (author's output): 268 cases in 623 seconds, all passed except both
  subtests of the Open WebUI serving case, including the GPU model workflows,
  the catalog check and the Debian package tests. The serving case ran the
  provisioner baked into the stale `local/open-terminal:latest`, whose tool
  schema still listed the unprefixed paths.
- The serving case now first compares the image's `provisioner.py`,
  `runner.py` and `apt-guard.sh` with the checkout. Against the stale image it
  failed at once with the rebuild hint.
- After `./loaf build` (cached layers; the terminal image took the new
  scripts and the `apt` guard), all four terminal Docker cases passed in 178
  seconds against `local/open-terminal:latest` without an image override.

## 2026-11-26 19:37:39 +0100 — Full suite through loaf test

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4,
  system Python 3.13.5 with pip 25.1.1. A disposable virtualenv outside the
  checkout held the editable `loaf` and the pinned test packages from
  `tests/requirements.txt` (aiohttp 3.11.16, yarl 1.19.0, httpx 0.28.1,
  open-terminal 0.17.20). The project's own `.venv`, which links to
  `/root/.pyenv`, stayed unchanged.
- `loaf test -v` with `RUN_DOCKER_TESTS=1`, `RUN_TERMINAL_SERVER_TESTS=1` and
  `LOAF_TEST_TERMINAL_IMAGE` set to a disposable image built offline from
  `local/open-terminal:latest` plus the current provisioner, runner and `apt`
  guard: all 268 cases ran in 231 seconds, 261 passed and 7 were skipped. The
  skips were the six CPU and GPU model workflows and the catalog check, which
  `config.ini` leaves disabled. The run included the package, Debian package,
  provisioner, runner, Docker and terminal Docker cases. The disposable image
  and all test resources were removed afterwards.

## 2026-11-26 19:26:23 +0100 — Full test run without a usable virtualenv

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4.
  The project's `.venv` still links to `/root/.pyenv`, which this account
  cannot run, and the system Python 3.13.5 has neither `pip` nor `ensurepip`.
  No test packages were installed. Runs used `PYTHONPATH` set to the
  checkout's `src`.
- Docker-free suite: 268 cases, 34 errors and 58 skips. All errors are
  `test_package` cases that need the installed `loaf` console script and
  distribution metadata.
- In `local/open-terminal:latest` with networking disabled, all 11
  provisioner tests passed with the image's Debian Python and `aiohttp`, and
  the runner test passed with its Python and Open Terminal.
- With `RUN_DOCKER_TESTS=1` and `RUN_TERMINAL_SERVER_TESTS=1`, 59 cases ran in
  206 seconds: 46 passed, 12 skipped because their API packages are missing on
  the host (they passed in the image above), and the Debian package class
  failed in setup because building the wheel needs `pip`. The terminal Docker
  cases ran against a disposable image built offline from
  `local/open-terminal:latest` plus the current provisioner, runner and `apt`
  guard: local-mirror chat packages, both Open WebUI serving profiles with a
  cold restart, the runtime APT source, and the chats backup round trip all
  passed. The image and all test resources were removed afterwards.
- Skipped: GPU, CPU model and catalog workflows (disabled in `config.ini`),
  the Debian package tests and the `test_package` cases.

## 2026-11-26 19:15:51 +0100 — Typed backup archives and the test APT repository

- Environment as in the entry below: Debian 13 in WSL2, Docker Engine
  26.1.5, Compose 2.26.1-4, system Python 3.13.5 because the project's
  `.venv` points to an interpreter this account cannot run.
- With `PYTHONPATH` set to the checkout's `src`, 160 focused cases passed:
  launcher, cleanup, configuration, readiness, transfer, documentation,
  deployment and setup. The 27 transfer cases cover the new archive format,
  every type, the chats round trip, versions, the unchanged backup folder and
  rejected archives with simulated Docker. The full Docker-free suite ran 267
  cases: 34 errors, all in `test_package`, which needs the installed `loaf`
  console script and distribution metadata, and 58 skips.
- Real Docker: the volume round trip passed, models merged and mirrored into
  another deployment version through the CLI, and the terminal backup test
  restored images, the WebUI volume, an account folder with ownership, a saved
  chat folder with labels and the key, also from `chats` alone. All 12
  provisioner and runner unit tests passed in the terminal image (one skip
  for missing `httpx`).
- `loaf setup --test-local-repository` ran against
  `local/open-terminal:latest` with network access and chose moreutils, pv
  and ripgrep. Installing them from the repository with the chat installer's
  APT options in a network-disabled container, with the repository mounted
  read-only, succeeded.
- Skipped: the serving and chat-package Docker tests were not rerun after the
  archive changes, which do not touch them; `release_handoff.py`; GPU tests.

## 2026-11-26 18:29:37 +0100 — Read-only user folder for models and chat package changes through APT

- Environment: Debian 13 in WSL2, Docker Engine 26.1.5, Compose 2.26.1-4.
  The project's `.venv` links to an interpreter this account cannot run, so
  the host checks used the system Python 3.13.5 and the provisioner checks
  used the terminal image's Python 3.13 with its pinned `aiohttp`.
- All 12 provisioner and runner tests passed inside the image with
  networking disabled; one runner case skipped for missing `httpx`. They
  cover routing by the `/agent/` prefix, process views, directory sync, APT
  command parsing, package list changes, the image rebuild and the shell
  guard.
- With `RUN_TERMINAL_SERVER_TESTS=1`, all four terminal Docker tests passed
  in 166 seconds against a disposable image: `local/open-terminal:latest` plus
  the changed scripts and guard, built with networking disabled. The
  local-mirror case used an unsigned flat repository marked `Trusted: yes`.
  It verified installation by a plain `apt-get` command, removal and the
  refusal for a package of the shared image, the read-only user folder for
  model commands, the shared temporary chat folder, restart persistence and
  image cleanup. The serving case drove both Open WebUI profiles, including
  a model command that reads but cannot write the account's folder. An
  earlier run with the shipped image's start-directory setting failed on a
  new chat's directory; the provisioner now selects it.
- The documentation, configuration, readiness and terminal settings checks
  passed all 27 cases. The Docker-free suite on the system Python had the same
  36 environment failures, caused by the missing virtualenv, as the unchanged
  commit in a separate worktree. The one difference came from a stale
  `local_ai_ferry.egg-info` in the working tree.
- Skipped: a `loaf build` of the terminal image, the regular Docker suite and
  a real model through Open WebUI. The reported local-repository failure was
  not reproduced, because the terminal server in the live deployment had not
  run since the previous day.

## 2026-11-26 12:11:52 +0100 — Installation channels, settings layers and the Debian package

- On Debian 13.8 in WSL2 with Python 3.13.5, Docker Engine 26.1.5 and Compose
  2.26.1-4, the Docker-free suite passed 242 of 288 cases with 46 skips. The
  regular Docker suite and the Debian package tests passed all 40 cases in
  53.8 seconds.
- The full run with `RUN_DOCKER_TESTS=1` and `RUN_TERMINAL_SERVER_TESTS=1`
  at 12:05 ran 288 cases in 291.1 seconds. It had one error and 7 skips:
  the CPU/GPU model workflows (6) and the catalog check (1). The error came
  from a backup check that refused a project without `config/`. After the
  fix, the terminal backup round trip passed in 46.5 seconds and the
  transfer suite passed.
- `scripts/build-deb.sh` built `loaf_0.2.2_all.deb` from the wheel.
  `lintian` 2.122.0 on Debian 13 reported no tags with `--pedantic
  --display-info --fail-on error,warning`. The package installed, ran and
  purged on Debian 12 with Python 3.11.2 and Debian 13 with Python 3.13.5.
  The manual page passed `groff -ww`, and the purge kept a file in
  `/var/lib/loaf/backup`. The Docker dependencies were forced, because the
  containers have no Docker.
- `loaf binary` built the standalone executable in 17 seconds, and its
  self-check passed. In a deployment whose `docker-project` linked to a
  removed earlier runtime, `offline --dry-run` used the current release's
  Compose file and `setup` updated the link. A `project` backup from that
  deployment verified with the installed Debian package's system launcher
  in a Debian 13 container.
- Not run: the release handoff with `--deb`, the GPU model workflow, and a
  build with Compose 2.38.2 and Buildx 0.39.0.

## 2026-11-26 10:47:35 +0100 — Test packages through setup

- On Debian 13.8 in WSL2 with Python 3.13.5, `.venv/bin/loaf setup tests`
  fetched and cached 56 test wheels in 26 seconds. The install step then
  failed with a permission error. Between 10:37:06 and 10:37:09, root had
  installed unpinned versions into `.venv`, including Open Terminal 0.18.6,
  `aiohttp` 3.14.5 and `multidict` 7.2.1. pip could not replace these root-owned
  files as the regular user and left the environment unchanged.
- A new virtualenv on the same Python ran `loaf setup tests` offline from
  the cache in 5 seconds. It installed `aiohttp` 3.11.16, `yarl` 1.19.0,
  `httpx` 0.28.1 and Open Terminal 0.17.20. In that environment, the 6
  provisioner and 1 runner cases passed, also with no display variables set.
- The Docker-free suite passed 222 of 266 cases with 44 skips in that
  virtualenv and in `.venv`. The skips covered the Docker, GPU, catalog and
  terminal Docker opt-ins and the 2 host rsync fixtures. The documentation
  checks passed and the Verify workflow parsed as YAML. The GitHub workflow
  itself did not run.

## 2026-11-26 10:28:28 +0100 — Test coverage and runtime review

- On Debian 13.8 in WSL2 with Python 3.13.5, Docker Engine 26.1.5 and
  Compose 2.26.1-4, `loaf test -v` with `RUN_DOCKER_TESTS=1` and
  `RUN_TERMINAL_SERVER_TESTS=1` passed 246 of 262 cases in 318.7 seconds.
  The 16 skips covered the CPU/GPU model workflows (6, not enabled), the
  provisioner and runner API cases (7, no `aiohttp` or Open Terminal on the
  host), the host rsync fixtures (2, no `rsync`), and the catalog check (1,
  not enabled). Badges were not refreshed.
- The 6 provisioner cases and the runner case passed inside
  `local/open-terminal:latest` with the checkout mounted read-only and
  networking disabled. The provisioner used Debian Python 3.13.5 with
  `aiohttp` 3.11.16. The runner used the image's Python 3.12.16.
- Before the changes, the Docker-free suite ran 257 cases in 11.8 seconds
  with one failure: the editable install still carried v0.1.0 metadata and
  an older `THIRD_PARTY_NOTICES.txt`. Reinstalling the editable package from
  the wheel cache resolved it. The regular Docker suite ran 38 cases in 26.3
  seconds. The terminal-server module ran 17 cases in 389.1 seconds,
  including 153.1 seconds for the connected and 135.4 seconds for the
  offline profile check. Run concurrently, both profile checks passed in
  176.4 seconds.
- From an empty data directory, the local full WebUI image reached
  `/health` in 36.5 and 35.4 seconds. Open WebUI v0.13.4 slim took 26.3 and
  25.8 seconds.
- In-process line coverage of the Docker-free suite, measured with Python's
  `trace` module: `config` 96.7%, `cli` 91.6%, `transfer` 88.5%,
  `readiness` 86.5%, `setup` 70.0% and `locks` 68.3%. The provisioner did
  not run. The new archive tests failed for each of 5 removed safety checks.
- Not run: the GPU model workflow, the release handoff, and a build with
  Compose 2.38.2 and Buildx 0.39.0.

## 2026-11-26 10:05:32 +0100 — Build inputs and default images

- All 20 documentation and configuration cases passed, including the
  comparison of packaged, built-in, Compose and Dockerfile image defaults.
  All 12 Compose contract cases passed, including the build input check.
- With Compose 2.26.1-4, which uses the classic builder, `loaf build` ran
  from a project directory outside the checkout through a `docker-project`
  link. It built the downloader, serving and WebUI images through the
  single Ollama context in 10 seconds, based on existing local images. Both
  Ollama images contained their executable script. The temporary images
  were removed. [Ollama build selection](../configuration.md#select-an-ollama-build-recipe)



## 2026-11-25 22:17:33 +0100 — Bundled Ollama build recipes

- On Debian 13.8 in WSL2 with Docker Engine 26.1.5 and Compose 2.26.1-4,
  `loaf build` succeeded from an empty image store using the earlier CUDA
  test tag in its INI. `loaf upgrade` built the compact stack with and
  without Open Terminal. A direct Compose build using the registry Ollama
  image skipped the unused compact source. The built CUDA Ollama, Open
  WebUI slim and Open Terminal images measured approximately 1.34 GB,
  610 MB and 767 MB, respectively.
- The new standalone executable passed the 79.8-second GPU smoke on an
  RTX 4070 Ti SUPER. It built its bundled CUDA 13 recipe and generated an
  authenticated chat reply with 100% GPU placement. The CPU handoff built
  the bundled recipe, created a 372,362,384-byte backup and restored from read-only
  media into an empty, disconnected Docker store. It passed saved chat,
  follow-up inference and corrupt-weight checks in 169.1 seconds. The
  destination used Docker Engine 28.5.2 with overlay2 and Compose 2.40.3.
- The Docker-free suite passed 204 of 255 cases with 51 skips. All 30
  focused configuration, Compose and documentation checks passed. The
  documentation checks used a temporary editable virtualenv because the
  checkout interpreter was inaccessible.
  [Ollama build selection](../configuration.md#select-an-ollama-build-recipe) ·
  [Release acceptance](../specification/testing.md#check-a-release-candidate)

## 2026-11-25 22:01:29 +0100 — Backup compression

- On Debian 13.8 with Python 3.13.5, gzip compressed the same 924,610,560-byte
  tar payload in 7.01 seconds at level 1 (395,365,883 bytes), 9.29 seconds at
  level 3 (382,382,012 bytes), 9.66 seconds at level 4 (372,374,239 bytes),
  and 19.30 seconds at level 6 (363,426,358 bytes). These times measure
  compression from the unpacked tar file.
- Recompressed the retained level-9 archive to level 4 in 12.00 seconds,
  including decompression. It grew from 361,895,305 to 372,374,304 bytes.
  The uncompressed tar SHA-256 matched the original. The bundled
  executable verified the launcher and payload hashes and found all three
  saved images for `linux/amd64`.
- The Docker-free suite passed 203 of 254 cases with 51 skips. All five
  documentation checks passed in a temporary editable virtualenv because
  the checkout interpreter was inaccessible. The built-in, packaged and
  working configuration defaults all resolved to level 4.
  [Transfer guide](../transfer.md#archive-contents)

## 2026-11-25 21:55:33 +0100 — Compact inference and release handoff

- On Debian 13.8 in WSL2 with Python 3.13.5, the Docker-free suite passed
  203 of 254 cases with 51 skips. The regular Docker suite passed 235 of
  254 cases with 19 skips on Engine 26.1.5 and Compose 2.26.1-4. Those
  skips covered the full CPU/GPU model suite, the Open Terminal opt-ins
  and API dependencies, and the network catalog check. All six provisioner
  checks passed separately in the terminal image, including the key format
  comparison. All five documentation checks passed using a temporary
  virtualenv because the checkout's interpreter was inaccessible.
- The base images used locally were approximately 192 MB for CPU Ollama,
  1.34 GB for CUDA 13 Ollama, and 610 MB for WebUI slim. The slim stack
  generated authenticated chat replies on CPU and at 100% GPU placement
  on an RTX 4070 Ti SUPER. The GPU smoke took 135.7 seconds, including
  the first CUDA fixture build and model download. The first WebUI pull
  took longer during a registry layer stall.
- The retained gzip level-9 backup was 361,895,305 bytes. It held one
  SmolLM2 chat model, the three core images, synthetic WebUI data,
  configuration, and host installers from the preparation machine's APT
  cache. A separate verification and cold restore of those exact files
  took 54.8 seconds. The destination had no external network and no
  initial Docker data. Docker Engine 28.5.2 used overlay2 and Compose 2.40.3.
  Setup and restore ran from a read-only copy. Sign-in, the saved
  conversation, and a generated follow-up passed.
- The cached level-1 release gate passed in 106.7 seconds and generated a
  395,358,118-byte archive. Both final cold runs found the corrupt model in
  preflight and confirmed that Ollama rejected its modified GGUF header.
  The first rehearsal exposed a test assertion that compared WebUI-added
  authorship fields. The reruns compared message roles, content and model
  selection. [Release acceptance](../specification/testing.md#check-a-release-candidate)

## 2026-11-25 20:58:41 +0100 — Documentation and architecture audit

- All five documentation checks passed with no skips on Debian 13.8 with
  Python 3.13.5. The checkout virtualenv's interpreter was inaccessible.
  The checks ran with system Python and a temporary virtualenv using the
  checkout's editable package registration. The package README also passed
  a separate Markdown and local link check.
- The Docker-free `loaf test -v` run passed 200 of 250 cases. Its 50 skips
  covered Docker (32), CPU/GPU model workflows (6), Open Terminal Docker
  tests (5), missing Open Terminal API test dependencies (6), and the
  network catalog check (1). The host rsync fixture passed.
- The launcher dry runs confirmed that CPU serving and Modelfile replay
  apply the CPU Compose override, that replay targets Ollama alone, and
  that an images-and-project backup has no service stop step.
  [Verification guide](../specification/testing.md)

## 2026-11-25 16:55:23 +0100 — Chat-scoped APT packages

- The regular Docker suite passed 231 of 250 cases. Its 19 skips covered
  CPU/GPU model inference, catalog, Open Terminal opt-ins and API
  dependencies, and the host rsync fixture. The Docker-free run passed
  199 of 250 cases with 51 skips.
- Two focused tests passed on Debian WSL2 with Docker Engine 26.1.5 and
  Compose 2.26.1-4. They used the loaded terminal image and a local
  repository with the installer network disabled. The package test
  verified a real dependency and post-install script, use from both
  working directories, a failed install, chat ownership, saved and
  temporary chat isolation, restart persistence, and deletion cleanup.
  The other test verified the read-only mount and source edits.
- All five provisioner tests passed inside the loaded image with
  networking disabled. All 24 focused configuration, readiness, terminal
  settings, and documentation checks passed. The five standalone
  documentation checks also passed.

## 2026-11-25 15:52:12 +0100 — Runtime terminal APT source

- On Debian 13.8 in WSL2 with Python 3.13.5, the installed CLI suite
  passed 199 of 249 cases with Docker disabled. The 50 skips covered
  Docker, CPU/GPU model inference, catalog, Open Terminal opt-ins and
  API dependencies, and the host rsync fixture.
- The focused Docker test passed on Engine 26.1.5 and Compose 2.26.1-4
  with a previously loaded image and `--no-build --pull never`. It
  verified read-only access in an unprivileged workspace, live in-place
  edits, and pickup after replacing the file and restarting the service.
- The focused configuration, terminal settings, readiness, and
  documentation suite passed all 24 cases. All five standalone
  documentation checks passed. An offline wheel build included the
  Compose overlay and both Open Terminal scripts.

## 2026-11-25 15:37:10 +0100 — Selectable transfers and terminal key

- On Debian 13.8 in WSL2 with Python 3.13.5, 229 of 246 cases passed with
  the regular Docker suite enabled. The 17 skips covered CPU/GPU model
  inference, catalog, Open Terminal opt-ins and API dependencies, and
  the host rsync fixture. The Docker model-only case verified both merge
  and mirror through the installed CLI.
- A focused real Docker round trip verified the terminal workspace and the
  exact archived key with mode `0600` from both full and volumes-only backups.
- The final transfer rerun passed 46 of 47 cases with the host rsync fixture
  skipped. It exercised all seven component combinations and verified that
  a project-only restore leaves the archived terminal key for the later
  volumes restore. All five documentation checks passed.

## 2026-11-25 15:19:44 +0100 — Compatibility audit and CPU verification

- Compared the committed and pre-cleanup working trees on Debian 13.8 in
  WSL2 with Python 3.13.5. The Docker-free suites passed 183 and 188 cases
  respectively, each with 48 skips.
- The final core run passed 230 of 239 cases on Docker Engine 26.1.5 and
  Compose 2.26.1-4, with the catalog, rsync, and local Open Terminal API
  checks enabled. The nine skips were covered separately by three passing
  Open Terminal Docker cases and six passing CPU model cases.
- The CPU cases passed with Ollama 0.40.18, including real inference at the
  configured 16,384-token context, 100% CPU placement, and live archive
  mirroring. GPU-specific placement and long-prompt assertions were outside
  this run. The rebuilt Open Terminal image used a disposable tag.
- The initial integration runs surfaced stale help assertions and a
  Compose fixture that assumed an alias mapping. The corrected fixtures
  passed in the final core run. The combined CPU run ended after CPU
  fixture cleanup to avoid repeating the already-verified groups.
- A cold restore with the built Linux amd64 standalone launcher recovered
  a copied source checkout and both Docker fixture volumes. The relocated
  launcher verified the retained archive. The standalone build used the
  upstream setuptools wheel after Debian's wheel failed in bundled Python.
  The wheel smoke check and all five documentation checks also passed.
  [Verification commands](../specification/testing.md)

## 2026-11-25 14:44:36 +0100 — Terminal key setup and in-place backup recovery

- On Debian 13.8 in WSL2 with Python 3.13.5, the Docker-free suite passed
  188 of 236 cases. Transfer fixtures used simulated Docker and covered
  terminal key reuse, minimal and full recovery, archive link rejection,
  and rollback when the launcher move failed.
- The 48 skips covered 41 opt-in Docker, GPU, Open Terminal Docker and catalog
  cases, six Open Terminal API cases with missing dependencies, and one
  local model-transfer case requiring rsync.
- All five standalone documentation checks passed using the offline editable
  installation. [Verification commands](../specification/testing.md)

## 2026-11-24 00:43 CET — Open Terminal workspace labels

- Reproduced both workspace failures on Debian 13.8 in WSL2. The fixtures
  filtered by `loaf.*` and could not find the chat volumes, which still
  carried the labels of an earlier naming scheme.
- All four Open Terminal Docker cases passed on Engine 26.1.5 and Compose
  2.26.1-4 with a disposable image containing the updated provisioner. The
  connected and offline cases checked both accounts' volumes before and after
  cold restart, and the test projects' workspace resources were removed.
- The baseline passed 190 cases with 41 skips on Python 3.13.5. The six local
  Open Terminal API checks ran. The skips were Docker, GPU, Open Terminal
  Docker, and catalog cases that require opt-in. [Test commands](../specification/testing.md#terminal-server-checks)

## 2026-11-24 00:06 CET — Local network access guide

- All five documentation checks passed. Both WebUI INI examples loaded using
  the launcher configuration parser.
- Windows PowerShell parsed all ten examples and confirmed the firewall
  parameters against the installed cmdlets. In-memory fixtures checked the
  NAT IPv4 lookup and the mirrored-to-NAT configuration edit. Verification
  covered configuration, command syntax and string handling.

## 2026-11-23 22:51 CET — Cleanup and GitHub Verify checks

- Reproduced the CI cleanup failure locally. The fixture expected Git-visible
  files in a retired installer directory to be removed.
- Nine cleanup tests and five documentation tests passed on Debian 13 WSL2
  with Python 3.13.5. The Verify workflow steps passed in a disposable checkout
  using the staged copies of the local INI files that required owner access.
  The Docker-free suite passed 184 cases with 47 skips, and the fresh wheel
  passed the license, Compose data and command smoke checks.

## 2026-11-23 22:33 CET — GitHub quick release guide

- All five documentation checks passed. The tests checked the Markdown links
  and Bash syntax for the new [Quick release](../releases.md#quick-release) section.

## 2026-11-23 22:20 CET — Publication audit and ignore rules

- Git verified 48 ignored paths and 11 visible paths. All 98 tracked files
  were visible under the updated rules. A local detect-secrets scan of the
  current checkout flagged only fixture values, key path settings and pinned
  checksums. The local terminal bearer key was ignored and untracked.
- On Debian 13 WSL2 with Python 3.13.5, a disposable checkout built the
  Linux amd64 executable, wheel and source archive. All four artifact
  checksums and the embedded license matched. The tagged source archive
  contained no Git history, local keys, installers, images or model files.
  The locally built executable carried the build account in its tar headers.
- The Docker-free suite passed 188 cases and skipped 42. Docker, GPU,
  Open Terminal Docker and model catalog opt-ins were disabled. All four
  GitHub and Gitea workflow files parsed locally.

## 2026-11-23 22:01 CET — Ollama tool history filter

- On Debian 13 WSL2, an isolated CPU Ollama 0.40.17 reproduced the Jinja
  role-order error when a user followed a tool result without an assistant
  reply. The same history rendered with Qwen3-14B, and the cached Ministral
  rendered it after an empty assistant turn was added. The rendered prompt
  still included the tool call, its result and the follow-up.
- In an isolated Open WebUI v0.13.4 instance, the native Ollama chat returned
  HTTP 500 for the interrupted history with the filter off and HTTP 200 with it
  on. Non-streaming worked through a workspace model, and streaming worked
  on the base model after refreshing the model list. A model without the
  filter assigned still rejected the history. A normal request also passed.
  The probes used a temporary database and mounted the cached models read-only.
- The Docker-free suite passed 188 cases and skipped 42 with Python 3.13.5.
  The restricted sandbox stalled in an Open Terminal fixture. The completed
  run allowed local sockets and used a temporary editable installation.
  Docker, GPU, Open Terminal Docker and catalog opt-ins were off. All five
  filter and five documentation cases passed separately.

## 2026-11-23 17:43 CET — Standalone license and release checks

- On Debian 13 WSL2, a local standalone build and a tagged build in a
  disposable Git checkout produced matching `LICENSE.txt` files. Each
  launcher printed its exact accompanying file. All four entries in the
  tagged build's `SHA256SUMS` verified.
- The published Berkeley DB 6.0.19 and CPython 3.13.18 source archives
  downloaded successfully and matched the pinned build manifest's SHA-256
  digests. Mocked GitHub and Gitea draft creation and refresh each attached
  all five assets.
- The Docker-free suite passed 177 cases and skipped 48 with Python 3.13.5.
  Docker, GPU, Open Terminal Docker and model catalog opt-ins were disabled.
  All five documentation tests passed separately.

## 2026-11-23 17:29 CET — Repeated badge refresh checks

- Before the change, `loaf test --badges` updated the README and verification
  record while the CLI SVG stayed byte-identical on the same day.
- After the change, two consecutive Docker-free runs on Debian 13 WSL2 with
  Python 3.13.5 each passed 177 cases with 48 skips. Their CLI badges showed
  different times. All four skipped groups kept their previous badge files.
- Four focused package checks and five documentation checks passed. The
  rebuilt standalone launcher generated a timestamped badge in a disposable
  project.

## 2026-11-23 17:24 CET — Publication review checks

- The Docker-free suite passed 176 cases with 48 skips on Debian 13 WSL2
  with Python 3.13.5. Docker, GPU, Open Terminal Docker and model catalog
  opt-ins were disabled. All five documentation checks passed separately.
- All ten Compose configuration checks passed on Compose 2.26.1. The checks
  rendered service configuration without starting containers.
- A tracked-file scan found no private-key headers, common token patterns or
  URLs with embedded credentials. Git ignores the deployment bearer key,
  working backups and build artifacts.

## 2026-11-23 17:16 CET — Terminal image backup checks

- The Docker-free suite passed 176 cases with 48 skips on Debian 13 WSL2
  with Python 3.13.5. Docker, GPU, Open Terminal Docker and model catalog
  opt-ins were disabled. The backup fixtures simulated Docker and checked
  image selection, omission, verification and restore with and without
  workspace data.
- The focused transfer and help run passed 39 cases with one skip.
- All five documentation checks passed. The rebuilt standalone launcher
  completed setup and previewed both terminal image selections.

## 2026-11-23 17:11 CET — Local AI Ferry verification

- On Debian 13 WSL2 with Python 3.13.5, the Docker-free suite passed 173
  cases with 48 skips, and all five documentation checks passed. Docker,
  GPU, Open Terminal Docker and model catalog opt-ins were disabled.
- All ten Compose configuration checks passed with Compose 2.26.1. An
  additional render verified legacy and current namespace and terminal
  settings. Neither check started containers.
- A fresh wheel installation linked the Docker project and previewed CPU
  serving. The standalone build produced `dist/loaf`, which also completed
  setup and previewed CPU serving from a fresh directory. The first build
  lacked network access, and the approved runtime fetch completed on retry.
- A pre-rename backup passed its bundled executable checksum and was found
  by the editable and standalone restore previews. The suite verified and
  restored a legacy bundle with simulated Docker calls.

## 2026-11-23 15:45 CET — Command and flag help checks

- All eight focused help and integration checks and all five documentation
  checks passed on Debian 13 WSL2 with Python 3.13.5. Help checks covered flag
  scope, aliases, argument placement and help before project validation.
  The installed `loaf` and `python -m loaf` entry points printed help, and all
  21 command and integration entries were checked against the reference.
- The Docker-free suite passed 170 cases with 48 skips. Docker, GPU,
  Open Terminal Docker and catalog opt-ins were disabled. Optional `aiohttp`,
  `open_terminal` and `rsync` checks lacked their dependencies.

## 2026-11-23 15:32 CET — Release tagging checks

- All seven release helper checks and five documentation checks passed on
  Debian 13 WSL2 with Python 3.13.5 and Git 2.47.3. Temporary Git repositories
  exercised Markdown notes, tag-only pushes, retry after a partial push,
  version checks and existing tag protection. The checkout preview reported
  the expected tag, commit and remote. Pushes used local test repositories.
- The Docker-free suite passed 166 cases with 48 skips. Docker, GPU,
  Open Terminal Docker and catalog opt-ins were disabled. Optional `aiohttp`,
  `open_terminal` and `rsync` checks lacked their dependencies. The initial
  invocation set a legacy bridge override that interfered with one config
  test. The rerun cleared that override and passed.

## 2026-11-23 15:21 CET — Cleanup and safety checks

- The final Docker-free suite passed 160 tests, with 47 skips, on Debian
  13 WSL2 and Python 3.13.5. The five documentation checks, Ruff
  correctness checks, Python compilation and Bash syntax checks passed.
- The extended suite passed 192 tests, with 12 skips, using Docker Engine
  26.1.5 and Compose 2.26.1. It included the Docker, Open Terminal and
  public model catalog groups. GPU inference was disabled. The local
  proxy and runner cases that lacked Python dependencies in that run
  passed in separate checks using a temporary aiohttp installation and
  the existing Open Terminal image.
- A rebuilt standalone executable verified both cleanup modes, dry-run,
  runtime lock contention, and re-creation of the cache and Docker link
  on startup. A disposable source virtualenv completed a full clean while
  running the command. The tagged release artifacts passed their checksum
  checks.

## 2026-11-23 14:13 CET — Build wheel reuse and output

- Rebuilt `dist/loaf` with pip indexes disabled and confirmed the bundled
  setuptools wheel matched the cached file byte for byte.
- A tagged release build fetched the requirements when the local cache
  contained an incompatible wheel. Both successful runs showed only
  workflow messages, and the tagged assets passed their checksum checks.
- Invalid package metadata caused a wheel build failure. The build
  printed the pip error, returned nonzero and preserved the previous
  executable.
- The Docker-free suite passed 150 tests with 47 opt-in skips on Debian 13
  WSL2 and Python 3.13.5. All five documentation checks passed.

## 2026-11-23 14:04 CET — Local binary and backup build

- The Docker-free suite passed 150 cases, with 47 skips, on Debian 13 WSL2
  with Python 3.13.5. Docker, GPU, Open Terminal and catalog opt-ins were
  disabled. The five standalone documentation checks passed.
- `loaf binary` created and then replaced the executable at `dist/loaf`.
  The shared build ran setup and previewed CPU serving from the executable.
- In a temporary checkout, a source backup built and bundled an executable
  with an uncommitted default-setting change. Setup picked up that change
  and restore recovered the saved setting. Docker commands were simulated.
  A failed build in the test suite stopped backup before Docker calls.
- The tagged-asset build used committed source files and produced an
  executable, wheel and source archive that passed their checksum checks.

## 2026-11-23 13:15 CET — Backup folder and standalone setup

- The Docker-free suite passed 148 cases, with 47 skips. Docker, GPU,
  Open Terminal and catalog opt-ins were disabled on Debian 13 WSL2.
  The five standalone documentation checks passed.
- A rebuilt Linux amd64 executable ran setup from a fresh directory with
  Python and Git absent from `PATH`. It created the two default config
  files and Docker link without a checkout or virtualenv.
- The executable created a versioned backup, and the copied executable
  verified and restored it from both the backup folder and a separate
  writable project. The restored settings, Modelfile, and image and volume
  streams matched the fixtures. Docker commands were simulated.
- Focused tests rejected missing bundle files and a changed executable
  before Docker. They also exercised local-only installer recovery and
  verified that a failed volume restore preserved the destination config.

## 2026-11-23 12:55 CET — Standalone release verification

- The Docker-free suite passed 146 cases with 47 skips on Debian 13 WSL2 and
  Python 3.13.5. Docker, GPU, Open Terminal and catalog opt-ins were disabled.
  The five standalone documentation checks passed.
- The release build produced an approximately 39 MiB executable with
  CPython 3.13.18 and verified all three asset checksums. The separate
  source archive matched every tracked file in the bundled project.
- With Python and Git absent from `PATH`, the executable created a project
  and installed an editable launcher in `.venv` without Python package
  indexes. It then repaired a copied project's virtualenv using the
  bundled interpreter and cached wheels. Host package commands were
  simulated. Compose build and CPU serving were previewed.
- Both workflows passed YAML and Bash syntax checks. A mock GitHub CLI and
  a loopback Gitea API fixture exercised draft creation and four-asset
  replacement. Hosted release runs were outside this check.

## 2026-11-23 12:44 CET — Installer cache and release preparation

- The Docker-free suite on Debian 13 WSL2 with Python 3.13.5 passed 144
  cases with 47 skips. Docker, GPU, Open Terminal and catalog opt-ins were
  disabled. The five standalone documentation checks passed.
- APT downloaded 48 Debian 13 amd64 packages using an empty package-status
  file. A second download-only run resolved and read all 48 from the local
  cache in a checkout path containing spaces. APT made no host package
  changes.
- A copied checkout reused the relocated wheel cache to create a new
  virtualenv and install the launcher with package indexes unavailable.
  The installed launcher linked Compose and previewed CPU serving.
- The release build produced and verified the version `0.1.0` wheel and
  source distribution, and rejected a mismatched tag. Both workflows
  passed YAML and Bash syntax checks. A mock GitHub CLI and a local Gitea
  API fixture exercised draft creation, attachment replacement and an
  already published release. Hosted release runs were outside this check.

## 2026-11-23 11:20 CET — GPU readiness error

- On the Debian WSL2 host without NVIDIA GPU access, `loaf status` returned
  exit 1 with a one-line GPU failure and the `loaf status --cpu` command.
  CPU preflight passed with exit 0.
- Both readiness tests and all five documentation checks passed on Python
  3.13.5. The Docker-free suite passed 142 cases with 47 opt-in or
  dependency skips.

## 2026-11-23 10:48 CET — Selective badge verification

- All 37 focused package, configuration and documentation checks passed
  under Python 3.13.5. The badge fixtures exercised partial groups,
  all-skipped runs, and failed and skipped subtests.
- The Docker-free `loaf test --badges` run passed 142 cases with 47 skips,
  using rsync and all integration opt-ins disabled. It refreshed the CLI
  badge and verified that the four skipped badges and their README links
  had identical contents before and after the run.
- The initial checkout run exposed editable metadata lookup errors.
  Preserving the test discovery import path resolved them on rerun.

## 2026-11-23 10:37 CET — Dated README badges

- All five documentation checks passed. The five SVG dates matched their
  linked run records, and each pass count appeared on the right.
- On Python 3.13.5 with all four `RUN_*_TESTS` flags set to `0` and rsync
  available, `loaf test -v` passed 139 of 186 discovered cases with 47
  advanced or optional dependency skips. The README and badge files had
  identical contents before and after the run.

## 2026-11-23 10:12 CET — CPU serving

- On Debian 13 in WSL2 with Docker Engine 26.1.5 and Compose 2.26.1-4,
  both `loaf online --cpu` and `loaf offline --cpu` passed in a disposable
  deployment. The NVIDIA runtime reported no WSL GPU adapters. Both
  Ollama containers had empty GPU device requests. Ministral generated
  tokens in each profile and reported zero VRAM usage. WebUI and Open
  Terminal were healthy, and `loaf status --cpu` passed in both profiles.
  The test copied the cached model store through a read-only mount.
- With Python 3.13.5, all five documentation checks passed. The Docker-free
  suite ran **186 cases with 138 passes and 48 skips**. With Docker checks
  enabled, **168 passed and 18 skipped**, including successful CPU and GPU
  Compose configuration checks. GPU inference, terminal acceptance and
  catalog tests were opted out. The local terminal API and rsync checks
  skipped for missing dependencies.
- Built and installed a wheel with package indexes disabled. The linked
  project resolved the packaged CPU override in the launcher preview.

## 2026-11-22 21:33 CET — Architecture guide

- Checked the guide against the launcher, Compose configuration, terminal
  provisioner and transfer code. All five documentation checks passed.
- The fast suite ran **183 cases with 137 passes and 46 opt-in or dependency
  skips**. Both runs used a temporary editable Python 3.13.5 environment
  because the checkout's interpreter was inaccessible.

## 2026-11-22 21:28 CET — Default entries in the working directory menu

- Verified the active Open WebUI v0.13.4 bundle reads per-path history
  records and displays up to eight recent entries. The two terminal
  integration cases passed in separate online and offline projects on
  Debian 13.8 in WSL2 with Engine 26.1.5 and Compose 2.26.1-4. They
  covered empty and populated histories, retention of existing records,
  account scope, and setting the working directory in a saved chat.
- The Python 3.13.5 fast suite ran **183 tests with 137 passes and 46
  opt-in or dependency skips**. The five documentation checks and five
  provisioner checks passed.
- Built the production terminal image with Compose. Verified that
  `local-inference` was healthy with the new image after its launcher
  finished. Live API requests returned both default entries and
  confirmed read-only draft and writable saved chat directories.

## 2026-11-22 21:11 CET — Chat folders in the working directory picker

- The Python 3.13.5 fast suite passed **137 of 183 cases** in a temporary
  editable environment, with 46 integration or dependency skips. All five
  documentation checks and five provisioner API and policy checks passed.
- Both online and offline terminal integration cases passed on Debian 13.8
  in WSL2, using Engine 26.1.5 and Compose 2.26.1-4. They verified both
  draft directories, the read-only `chat` placeholder, applying the
  selection to a saved chat and using both writable directories in model
  commands. The checked paths also exercised restart and chat deletion.
- Confirmed the running `local-inference` image matched the updated
  provisioner. The live account and saved chat runners both reported
  `/home` as the browser root and listed `user` and `chat`. Verification
  used the APIs that back the picker and checked the picker implementation
  in Open WebUI v0.13.4.
  [Open WebUI working directory picker](https://github.com/open-webui/open-webui/blob/v0.13.4/src/lib/components/chat/MessageInput/WorkingDirectoryMenu.svelte)

## 2026-11-22 21:03 CET — Live chat folder navigation

- Checked the running `local-inference` deployment with WebUI v0.13.4. The
  provisioner used the updated image and the read-only WebUI volume mount.
  The saved chat runner had both volumes. Its Files API reported the
  browser root as `/home` and listed `chat` and `user` there. The account
  runner reported `/home/user` as its browser root.
- Reviewed how WebUI retains the draft's file view when saving a new chat.
  Used the runner APIs for live verification. Browser interaction was
  outside this check. All five documentation checks passed.
  [Open WebUI Files component](https://github.com/open-webui/open-webui/blob/v0.13.4/src/lib/components/chat/FileNav.svelte#L849-L879)

## 2026-11-22 20:53 CET — Chat folders in Open Terminal

- On Debian 13.8 in WSL2 with Python 3.13.5, ran **183 fast tests with 137
  passes and 46 skips**. The checkout interpreter was inaccessible, so the
  tests and five documentation checks used a temporary editable install
  from cached dependencies. Built a wheel offline and matched its three
  changed deployment assets against the source checkout.
- All **34 Docker and command tests** and **four terminal integration
  tests** passed on Engine 26.1.5 and Compose 2.26.1-4. The terminal
  fixtures used a separately tagged image built from cached layers.
  The serving cases exercised both profiles, model command and Files API
  access to directories, account and chat isolation, archive and restart
  retention, and volume removal after single and bulk chat deletion.
  Earlier runs exposed the upstream starting-directory restriction and
  the WebUI's 403 response for inaccessible chats. The tests passed after
  retaining the home starting directory and updating the response assertions.
- All **six provisioner and runner API checks** passed in network-disabled
  containers. Additional Docker checks confirmed that the unprivileged
  runner can write to the named and temporary chat mounts. Across these
  runs, 176 distinct tests passed. The six GPU cases and the public model
  catalog check were skipped.

## 2026-11-22 12:52 CET — Separate third-party notices

- Built and installed a fresh wheel offline using Python 3.13.5. The installed
  license and notices matched the repository copies. All six focused checks
  passed with no skips, including five documentation checks. `actionlint`
  validated the updated GitHub workflow.

## 2026-11-22 12:50 CET — Third-party license notices

- The repository and package license files matched byte for byte. Built
  and installed a fresh wheel offline using Python 3.13.5. All six selected
  checks passed with no skips, including the installed-license comparison
  and all five documentation checks.

## 2026-11-22 12:40 CET — GitHub working-tree quality audit

- On Debian 13.8 in WSL2, installed the current source snapshot offline on
  Python 3.10.22 and 3.13.5. Each Docker-free run passed **137 of 182 cases**.
  The 45 skips covered opt-in integration checks and optional terminal API
  dependencies. Fresh wheels built and installed offline on both versions.
  The installed license, linked Compose and terminal assets, download
  preview and Tether CLI output passed their checks.
- All **34 focused Docker and command cases** passed with Engine 26.1.5,
  Compose 2.26.1-4 and cached images in disposable projects. The five
  documentation checks passed.
- `actionlint` 1.7.12 validated the GitHub workflow locally. Gitleaks
  8.30.1 reported zero findings in 72 publishable working-tree files.
  The scan excluded Git history and ignored machine-local data. Confirmed
  ignore rules for terminal keys, `.env`, deployment archives, virtualenvs,
  and wheel caches. Hosted GitHub execution and settings are unverified.

## 2026-11-22 12:33 CET — Independent Docker checks and quieter test output

- On Debian 13.8 in WSL2 with Python 3.13.5, the fast installed suite ran
  **181 cases with 136 passes and 45 opt-in or dependency skips**. With
  Docker Engine 26.1.5, Compose 2.26.1-4, and Docker, terminal and catalog
  checks enabled, the full suite had **170 passes and 11 skips**.
- All six GPU cases passed in 550 seconds on the RTX 4070 Ti SUPER. They
  checked the exported Modelfiles, manifest recovery, explicit replay,
  WebUI startup after removing an invalid Modelfile, a connected model
  archive round trip, and full GPU placement at 16,384 context tokens.
  The five optional terminal API cases passed separately in offline
  containers with the cached terminal dependencies. All **181 distinct
  cases** passed across the runs.
- The 34 focused command and Docker cases passed on both Compose 2.26.1
  and 2.40.3. Follow-up runs verified that stopping one version leaves a
  second one running, and that the new terminal starts after scoped legacy
  shutdown. The passing logs contained only unittest output. Failure and
  timeout fixtures verified command diagnostics from both output streams.
- The five documentation checks passed using the temporary editable
  environment. Checked fixture cleanup and used cached images.

## 2026-11-22 12:13 CET — Documentation audit and full verification

- On Debian 13.8 in WSL2 with Python 3.13.5, an offline editable install
  from cached build tools ran **150 tests with 135 passes and 15 skips**.
  The original checkout virtualenv points to an inaccessible interpreter.
  A temporary virtualenv used system Python and the checkout's cached pip.
  The five documentation checks passed independently.
- With Docker Engine 26.1.5 and Debian Compose 2.26.1-4, the Docker and
  Open Terminal run passed **143 of 150 tests**. The seven skips were the
  GPU and catalog tests and five optional terminal API tests. The Open
  Terminal fixture passed with the production addressless bridge on both
  serving profiles. Its separate backup fixture verified workspace ownership
  and key recovery. Four provisioner API checks passed in the cached image
  with system Python, and the timeout test passed with the image's
  Python 3.12 and pinned Open Terminal package.
- The isolated GPU workflow passed in 451 seconds on the RTX 4070 Ti
  SUPER. It downloaded Ministral, verified offline inference at 16,384
  context tokens with full GPU placement, and checked import recovery,
  connected serving and a 2.8 GiB model export/import round trip.
- The public catalog test passed for all five documented model specifiers.
  An isolated stop fixture confirmed that `loaf stop -n` keeps the stopped
  container and default `loaf stop` removes it. The same test marker was
  readable from the named volume after recreating the service.
- A checksum-verified, temporary Compose 2.40.3 plugin passed all six
  Docker contract tests. Live preflight passed with both Compose versions,
  with a Compose warning on 2.26.1-4 and `OK` on 2.40.3.
- Built and installed a fresh wheel offline in a second virtualenv.
  Checked the packaged project link, Continue and Tether commands, status
  and both stop plans. The generated systemd unit passed `systemd-analyze verify`.
  Docker coverage used prebuilt images. Systemd and Tether coverage ended
  at generated-unit validation and CLI output, respectively.

## 2026-11-22 11:58 CET — Grouped configuration and Open Terminal image checks

- On system Python 3.13.5, the source-based suite ran 132 checks, with
  117 passes and 15 opt-in skips. Installed-package tests were excluded.
  All 7 focused readiness and documentation checks passed.
- Live preflight exited 0 and displayed the bearer key and Open Terminal
  image under their new headings. A simulated missing image returned exit 1.

## 2026-11-22 11:52 CET — Short flag for keeping stopped containers

- All 50 launcher and documentation tests passed with zero skips under
  system Python 3.13.5. Dry-run coverage confirmed that `-n` keeps containers.

## 2026-11-22 11:52 CET — Remove service containers by default

- On system Python 3.13.5, the source-based suite excluding installed-package
  tests ran 133 checks with 118 passes and 15 opt-in skips. All 5 documentation
  checks passed separately. Dry-run coverage verified default removal and its
  opt-out without stopping the live deployment.

## 2026-11-22 11:51 CET — Compose compatibility warning

- All 8 readiness and documentation checks passed with zero skips.
- Live status on Debian with Compose 2.26.1-4 printed `WARN` for Compose,
  passed preflight and returned exit code 0.

## 2026-11-22 11:50 CET — Optional container removal

- On system Python 3.13.5, all 50 launcher and documentation tests passed
  with no skips. An initial run with a relative `PYTHONPATH` failed three
  subprocess imports and passed after switching to an absolute path.
- Verbose dry runs verified the stop and removal order and profile selection.
  The live deployment was left running.

## 2026-11-22 11:48 CET — Docker Engine and Open Terminal status

- The source-based suite ran 132 checks with 117 passes and 15 opt-in
  skips, excluding installed-package tests. All 8 readiness and documentation
  checks passed in a focused run.
- Live status reported `WARN` for Engine 26.1.5 and `OK` for healthy Open Terminal.
  The command exited 1 because the host's Compose 2.26.1 is below the existing
  minimum of 2.30.

## 2026-11-22 11:44 CET — Ollama model catalog readiness

- The read-only probe against the local `ollama` volume returned
  `readable; local model data found`. Two readiness checks and five documentation
  checks passed under system Python 3.13.5 with no skips.

## 2026-11-22 11:39 CET — Status report layout

- On Debian with system Python 3.13.5, the source-based suite ran 130 checks
  with 115 passes and 15 opt-in skips. All 5 documentation checks passed
  separately. The suite excluded installed-package tests and used mocked Docker
  calls to verify status output and readiness exit codes.

## 2026-11-22 11:32 CET — Tether installation command

- On Debian with system Python 3.13.5, all 4 integration checks and all 5
  documentation checks passed with zero skips. A CLI smoke check printed the
  requested URL and installation steps. Desktop installation was outside the test scope.

## 2026-11-22 11:18 CET — Host integration commands and Tether

- On Debian with system Python 3.13.5, all 5 documentation checks passed.
  The source-based suite excluding installed-package tests ran 129 checks
  with 114 passes and 15 skips for opt-in Docker, terminal, GPU and catalog checks.
- The first system-Python run reported missing installed entry points and
  editable metadata, plus module import failures from other directories.
  The checkout virtualenv interpreter was inaccessible, and the system
  Python lacked ensurepip for making an alternate installation.
- Checked Tether installer names and connection steps against the publisher's
  documentation. Desktop installation and sign-in were untested.

## 2026-11-22 01:27 CET — Terminal backup and APT source files

- On Debian 13.8 in WSL2 with Docker Engine 26.1.5 and Compose 2.26.1-4,
  the Docker and terminal test suite ran **146 checks with 144 passes**.
  The GPU and public model catalog checks were opted out.
- The disposable backup round trip restored the versioned Open Terminal
  image, a Home file with its UID and GID, the volume's ownership labels,
  and a bearer key with mode `0600`. Regression checks covered older
  archives, a tampered terminal payload, and an existing different key.
- Compose builds against a loopback mirror verified both `.list` and
  `.sources` overrides and preservation of inherited sources when the
  setting was blank. These builds started from the cached terminal image
  with its packages already installed. GCC and Sphinx ran with networking
  disabled.
- All **5 documentation checks** passed using an alternate virtualenv
  because the checkout interpreter could not execute. An offline wheel
  build included the default APT source placeholder.
  [Terminal server checks](../specification/testing.md#terminal-server-checks)

## 2026-11-22 00:58 CET — Terminal server rename and extended checks

- On Debian 13.8 in WSL2 with Docker Engine 26.1.5 and Compose 2.26.1-4,
  `loaf test -v` ran **141 checks with 140 passes**. Docker, the public model
  catalog and production terminal isolation were enabled. The GPU test was
  skipped in this run and passed in a separate **12-test** Docker/GPU/catalog
  run. That run covered Ministral inference and live import with
  `--delete` using the Ollama v2 archive.
- Both Open WebUI profiles verified the new terminal URL and used the saved
  older URL before and after a cold restart on internal networks. The
  GCC/G++, Python and Sphinx workflows, workspace isolation and persistent
  homes passed. The test-only legacy bridge option passed separately in
  both profiles. A disposable migration check stopped only the old service
  in the selected Compose project.
- All **5 documentation checks** passed with the alternate verification
  virtualenv because the checkout interpreter could not execute. A wheel
  built with package indexes disabled contained the renamed Docker context
  and Compose service.
- Disconnection was exercised by removing the fixture's network attachment.
  Physical disconnection, native Debian and Docker Engine 28+ were outside
  this run. [Terminal server checks](../specification/testing.md#terminal-server-checks)

## 2026-11-22 00:42 CET — Default workspace Home

- On Debian 13 in WSL2 with Docker Engine 26.1.5, the suite with Docker and
  tool-server checks enabled passed **138 tests with 2 skips**. GPU and
  catalog checks remained opted out. All **5 documentation checks passed**.
- Both disposable Open WebUI profiles reported writable Home before and
  after restart. Two chats under one account started in Home, saw the
  same files, and could select working folders independently.
- The live runner reported `/home/user` and the **Home** breadcrumb for a
  fresh session. [Tool server setup](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-22 00:09 CET — Ministral with Open Terminal

- On Debian 13 in WSL2, a disposable Open WebUI v0.13.4 deployment used
  the installed `Ministral-3B-Reasoning:latest` through local Ollama and
  the real workspace provisioner. The model called `run_command` and
  received `Hello, World!` in the tool output. The archive contained
  the generated C source and GCC executable.
- A broader prompt produced valid tool calls but invalid C source in the
  first run. The documented prompt supplied one command and verified
  source creation, compilation, and execution. All **5 documentation
  checks passed**.
  [Tested prompt](../terminal-server.md#use-the-terminal-from-a-model)

## 2026-11-21 23:59 CET — Ollama v2 model archives

- On Debian 13 in WSL2, the focused GPU workflow passed in **486 seconds**
  with Ollama 0.40.17. It verified 16,384-token GPU inference, restored
  registrations, exported a 2.8 GiB model snapshot, and imported it with
  `--delete` while keeping the serving containers running.
- A small disposable Ollama store also preserved real `manifests-v2` links
  across export and import and removed a destination-only tag. Regression
  coverage rejects escaping links, missing targets and layers,
  mismatched manifest hashes, and files nested beneath tag links.
- The separate suite with ordinary Docker checks passed **137 tests with
  3 skips**. The GPU test ran separately. The model catalog and tool-server
  acceptance checks remained opted out for this run. All **5 documentation
  checks passed**. [Model transfers](../transfer.md#transfer-models-between-existing-deployments)

## 2026-11-21 23:48 CET — Modelfile checks during backup

- On Debian 13 in WSL2, the suite with Docker checks enabled passed
  **136 tests with 3 skips**. The GPU, model catalog, and full tool-server
  acceptance checks remained opted out. All **5 documentation checks passed**.
- Backup regression tests confirmed that a stale recipe, missing blob,
  and failed inspection produce warnings with a successful backup. The
  stored volume payload matched the captured bytes. The status test used
  its own configuration directory.
- A disposable Ollama 0.40.17 container with networking disabled and a
  read-only model volume accepted a matching generated Modelfile and
  reported the recipe whose temperature differed from the registered model.
  [Modelfile checks](../transfer.md#check-saved-modelfiles-during-backup)

## 2026-11-21 23:15 CET — Production tool server on Docker Engine 26+

- On Debian 13 in WSL2 with Docker Engine 26.1.5 and Compose 2.26.1,
  the rebuilt tool image passed both Open WebUI profiles and their cold
  restarts with the production entrypoint. The acceptance fixture removed
  the online profile's extra network before restarting.
- The host bridge checks found no IPv4 addresses. Runners had no default
  route or IPv6 addresses and could reach neither each other nor the
  provisioner's control API. The software and documentation workflows
  passed in the same workspaces.
- The suite passed **135 tests with 2 skips**. The GPU and catalog tests
  remained opted out. All **5 documentation checks passed**. Native Debian
  and the Engine 28+ integration path remain to be verified.
  [Tool server acceptance checks](../terminal-server.md#acceptance-checks)

## 2026-11-21 23:02 CET — Tool-server tests on older Docker Engines

- On Debian 13 in WSL2 with Docker Engine 26.1.5 and Compose 2.26.1,
  `loaf test` passed **135 tests with 2 skips** with Docker, tool-server,
  and legacy bridge options enabled through a temporary INI. The GPU
  and catalog tests remained opted out. All **5 documentation checks passed**.
- Both Open WebUI profiles passed with the real provisioner and separate
  ordinary internal bridges. The test verified access grants, per-user
  workspace persistence, GCC/G++ builds, pytest, and Sphinx
  artifact uploads and downloads, and cold restart. It also removed the
  online profile's extra network attachment before restarting.
- With the legacy option off, the acceptance test skipped on Engine 26
  and reported the INI setting. The Engine 28+ isolated-bridge integration
  and a native Debian run remain outstanding.
  [Tool server acceptance checks](../terminal-server.md#acceptance-checks)

## 2026-11-21 22:53 CET — Open WebUI tool workflows

- On Debian 13 in WSL2, the installed suite passed **133 tests with 3
  skips** with Docker and tool-server checks enabled. Compose 2.26.1
  rendered the NVIDIA device reservation. The Compose contracts, archive
  round trip, and disposable shell checks passed. All **5 documentation
  checks passed**. The GPU and catalog checks remained opted out.
- A non-root Open Terminal container with Docker networking disabled
  passed the GCC/G++ build, Python edit and pytest, CTest, Sphinx revision
  build, file upload, ZIP download, and command timeout.
- The local Open WebUI image also passed the two-account workflows, denied
  access check, and cold restart on an internal bridge. The smoke test
  used the production HTTP proxy with a temporary local-process workspace
  manager.
- The full Docker workspace test skipped on Docker Engine 26.1.5.
  Engine 28+ is needed for per-user isolated bridge provisioning. The full
  acceptance run remains outstanding on native Debian and Debian in WSL2.
  [Tool server acceptance checks](../terminal-server.md#acceptance-checks)

## 2026-11-21 22:38 CET — Optional per-user tool server

- The installed suite passed **127 tests with 9 skips**, including the
  loopback HTTP and WebSocket proxy tests and a real command timeout
  through Open Terminal 0.17.20. All **5 documentation checks passed**.
- Built the shared Docker image. A disposable non-root runner with
  networking disabled passed the Python, C compiler, CMake, Ninja, Sphinx,
  workspace-write, and command-timeout smoke checks. The launcher wheel
  contained the tool server code and Docker build files.
- The opted-in provisioner Docker test was skipped in the suite.
  This host has Docker Engine 26.1.5 and Compose 2.26.1. Isolated per-user
  network provisioning and full Open WebUI workflows on the target hosts
  still require a run on the documented Docker and Compose versions.

## 2026-11-21 22:17 CET — Tool server setup guide

- All **5 documentation checks passed** using the temporary editable
  installation.

## 2026-11-21 22:15 CET — Open Terminal design documentation

- All **5 documentation checks passed** using the temporary editable
  installation. The change records a design decision. Deployment checks
  remain pending.

## 2026-11-21 22:06 CET — Per-user terminal research

- Reviewed the tagged Open WebUI terminal proxy and tool-discovery source,
  current Terminals license and release notes, and community implementation
  sources. The proposed Docker integration was evaluated at the interface
  level. Native Debian and WSL2 runtime tests remain pending.
- All **5 documentation checks passed** using the temporary editable
  installation because the checkout interpreter was inaccessible.

## 2026-11-21 21:53 CET — Tool server proposal

- All **5 documentation checks passed** using a temporary editable
  installation. The checkout virtualenv's interpreter was inaccessible.
- Scope was documentation and upstream source review. Deployment, license
  inventory for pinned images, and native Debian and WSL2 runtime checks
  remain part of the proposed evaluation.

## 2026-11-21 21:42 CET — Model transfers and readiness

- The installed suite on Debian with Python 3.13 had **120 passed and 8
  skipped** with Docker, GPU and catalog opt-ins disabled. Regression checks
  used real `rsync` for model merge and deletion, simulated Docker readiness
  checks and validated backup payload hashes before any Docker calls.
- The documentation suite passed all **5 checks**. Both suites used a
  temporary editable installation because the checkout's virtualenv points
  to an inaccessible interpreter.
- A local `loaf status` run reported Compose 2.26.1-4 and a blocked Docker
  socket. Live transfer with serving containers and GPU access remain
  unverified on this host.

## 2026-11-21 18:22 CET — NVIDIA installer cache

- Setup fetched the four NVIDIA Toolkit 1.20.1 installers into
  `python-package/deb/` and reused them on the next run. All four matched
  byte for byte after checkout archive recovery.
- Debian containers installed the recovered packages with networking disabled.
  The offline setup path used the recovered cache, and APT reported 0 bytes
  to fetch. `nvidia-ctk --version` reported 1.20.1.
- The installed suite had **116 passed and 8 skipped** with Docker, GPU and
  catalog opt-ins disabled.

## 2026-11-21 18:15 CET — Foreground log following

- A disposable Compose project streamed logs after startup. Ctrl+C ended log
  following with both containers still running, and `loaf stop` stopped them
  while another command followed logs. The generated unit passed
  `systemd-analyze verify`.
- The installed suite had **114 passed and 8 skipped** with Docker, GPU and
  catalog opt-ins disabled. Dry-run tests checked log scopes for Compose and
  full transfer commands.

## 2026-11-21 18:07 CET — Generated host integrations

- `systemd-analyze verify` accepted the generated unit with spaces, percent
  signs and dollar signs in paths. The printed start and stop commands reached
  the installed launcher and selected the same deployment in dry runs.
- Parsed generated Continue YAML for the three bundled 8 GB models and checked
  the API URL, placeholders and context providers. The installed suite had
  **112 passed and 8 skipped** with Docker, GPU and catalog opt-ins disabled.

## 2026-11-21 17:59 CET — Local configuration overrides

- Verified that the starter files match the packaged values. A partial local
  `config.ini` inherited packaged settings, and a local model list replaced the
  bundled list. A local setting also selected a packaged model example.
- Local edits reused the cached wheel. A separate wheel installation used the
  packaged defaults, and a checkout archive included both sets of files.
- The installed suite on Debian with Python 3.13 had **110 passed and 8
  skipped**, with Docker, GPU and catalog opt-ins disabled.

## 2026-11-21 17:47 CET — Checkout configuration

- Built wheels from a disposable checkout and from a source distribution.
  Both included all six configuration files from `config/` with matching
  contents. The wheel installation and recovered checkout resolved the settings
  and model examples through their deployment paths.
- Ran the installed suite on Debian with Python 3.13. **108 passed and 8
  skipped**, with Docker, GPU and catalog opt-ins disabled.

## 2026-11-21 17:41 CET — Packaged deployment data

- On Debian with Python 3.13, installed the editable launcher in a disposable
  checkout. The fast suite had **108 passed and 8 skipped** with Docker, GPU and
  catalog opt-ins disabled. The checkout archive included the packaged data
  and excluded the generated link.
- Checked all 15 deployment files in the wheel. Installed it separately,
  created a link outside the checkout and used the bundled model list. Compose
  2.40.3 resolved all three contexts from inside the link. Three Compose
  configuration tests and the disposable Ollama script fixture passed separately.

## 2026-11-21 17:32 CET — Docker build context relocation

- Compose 2.40.3 discovered the root `compose.yml` in a disposable checkout
  copy and resolved all three build contexts under `docker/`. The default
  volume names resolved without namespace warnings.
- Three Compose configuration tests and the disposable Ollama script fixture
  passed. A source-based run had **90 passed and 8 skipped**. The package
  entry-point suite and image rebuilds were outside this run.

## 2026-11-21 17:13 CET — Test suite relocation

- On Debian 13, the installed `loaf test` found the suite both from the checkout
  root and from `/tmp` with `--project-dir`. Each run had **105 passed and 8
  skipped** with Docker, GPU and catalog opt-ins disabled. Direct documentation
  checks passed from `python-package/`.
- The launcher wheel excluded the relocated tests and shell fixtures. Both Docker
  fixture tests passed separately using the cached image and disposable resources.

## 2026-11-21 17:07 CET — Wheel reuse and setup output

- Bootstrapped with system Python in a disposable Debian 13 checkout and
  reran `loaf setup` with package indexes disabled. The second run reused the
  wheel and the editable installation. Project archiving reused the same wheel
  and included the cache record. The toolkit executable was simulated.
- A missing build requirement surfaced pip's diagnostic. Successful builds and
  installs showed status messages. The installed suite had **105 passed and
  8 skipped**, with Docker, GPU and catalog opt-ins disabled.

## 2026-11-21 17:00 CET — Command output and progress

- Ran the installed `loaf test` in a disposable Debian 13 checkout. **103 passed,
  8 skipped.** Docker, GPU and catalog integration checks were disabled.
- A simulated Docker client confirmed that an 11-second startup reports
  elapsed time once, preserves Compose output and prints the WebUI address on
  success. The `status` table was unchanged. Live and dry runs showed command
  traces with `-v` and plain-language steps by default.

## 2026-11-21 16:53 CET — Installation-only setup

- Ran `loaf setup` from system Python in a fresh Debian 13 checkout without
  Docker installed and with the model selection file temporarily removed.
  It prepared `.venv`, the Python wheel cache and the NVIDIA toolkit packages.
- The fast suite passed **101 tests** with **8 skipped**. Docker, GPU and catalog
  opt-ins were disabled. Setup tests covered checkout locking, dry-run behavior,
  installer errors and the absence of Docker calls.

## 2026-11-21 16:49 CET — Quick Setup

- Ran the one-command setup from system Python in a disposable Debian 13
  checkout. It installed the launcher, cached wheels and prepared the NVIDIA
  toolkit packages. A simulated Docker client verified the stage order through
  offline startup without downloading models or starting the stack.
- The fast suite ran **109 tests with 101 passed and 8 skipped**. The Docker,
  GPU and catalog opt-ins were disabled. The suite checked stage failure,
  checkout locking, dry-run behavior and the active Bash documentation.

## 2026-11-21 16:42 CET — Fresh checkout and model-only transfer

- Started with a clean source checkout and system Python in a disposable
  Debian container. `loaf install` prepared `.venv`, the wheel cache and
  the NVIDIA Toolkit installer packages. The installed launcher ran on
  the test host from the same checkout.
- `loaf test -v` passed **107 tests with zero skips** in 343.209 seconds.
  Docker, GPU and catalog checks ran with Compose 2.40.3 and PowerShell 7.5.4.
  The GPU fixture downloaded its own model, verified the display alias and
  16,384-token inference at 100% GPU, and exercised import recovery and
  connected WebUI health.
- A separate Docker test backed up and restored model data across two
  disposable namespaces. The `rsync` merge updated manifests and Modelfiles,
  copied the missing blob, and preserved a destination-only model.

## 2026-11-21 14:07 CET — Python wheel export and recovery

- The local suite passed **95 tests** with **9 skipped**. Docker, GPU and
  catalog checks were disabled, and PowerShell was unavailable.
- A disposable Debian Python 3.13 checkout downloaded Setuptools from PyPI.
  Installation also resolved direct and transitive fixture dependencies from
  local wheels. Backup rebuilt a changed launcher wheel and archived the full
  wheel directory. The recovered wheels passed editable and regular installs
  with package indexes disabled.
- The round trip used preseeded pip, skipped the NVIDIA Toolkit step, and
  simulated Docker payloads. A separate test checks that a virtualenv with
  a missing base Python needs repair.

## 2026-11-21 13:47 CET — INI model selection

- The local suite passed **91 tests** with **9 skipped**. Enabling the public
  manifest checks gave **92 passed** with **8 skipped**. Docker and GPU checks
  were disabled, and PowerShell was unavailable.
- CLI dry runs confirmed the default INI and the explicit text-list override.
  Tests covered custom INIs for download, export, and backup, including errors
  before Docker starts when a selected file is missing or invalid.

## 2026-11-21 13:39 CET — WebUI authentication

- The Docker-free suite passed **86 tests** with **9 skipped**. With Docker
  and temporary Compose 2.40.3, **92 passed** with **3 skipped**. The GPU and
  catalog checks were disabled, and PowerShell was unavailable.
- Compose resolved `WEBUI_AUTH=true` by default and `false` with the INI
  override in both serving profiles. A disposable offline deployment of
  WebUI 0.13.4 reported both values through `/api/config` before any user
  registration. The disposable resources were removed.

## 2026-11-21 13:33 CET — Project INI configuration

- The Docker-free suite passed **86 tests** with **9 skipped**, including a run
  from a project with custom INI settings.
- Docker and catalog checks with temporary Compose 2.40.3 passed **93 tests**
  with **2 skipped**. PowerShell was unavailable. The full GPU inference test
  was skipped while a live Ollama container was running.
- A disposable `loaf offline` deployment passed WebUI health on a custom
  loopback port. Docker reported the configured 8192-token context, GPU ID,
  and internal Ollama network. The disposable resources were removed.

## 2026-11-21 13:06 CET — Debian installer and full Docker transfer

- The Docker and catalog regression suite passed **85 tests** with **2 skipped**
  for PowerShell and the separate GPU fixture. The GPU workflow below ran
  independently.
- Disposable Debian containers covered APT-managed Python with missing venv
  support, the signed NVIDIA repository, staged packages, repeated installs,
  and virtualenv relocation. A non-APT Python install using prepared wheels
  and toolkit packages also passed with networking disabled.
- Real Docker on Debian in WSL2 passed `loaf build`, `loaf upgrade`,
  `loaf backup --export`, `loaf restore`, `loaf online` and `loaf offline` in
  a disposable namespace. Used temporary Compose 2.40.3 and Buildx 0.20.1,
  with existing base images served from a local registry for the upgrade.
  The recovered checkout contained its Git history, `.venv` and four matching
  toolkit packages. Connected WebUI was healthy, and restored offline
  Ministral inference reported **100% GPU** on the RTX 4070 Ti SUPER.
  Compose emitted ownership-label warnings for volumes created by restore.

## 2026-11-21 12:34 CET — Versioned deployments

- `loaf test` with Docker and catalog checks enabled: **78 passed, 2 skipped**.
  The GPU workflow was disabled and PowerShell was unavailable.
- Temporary Compose 2.40.3 resolved the versioned project, images, volumes
  and networks. Namespace checks also passed against a real Docker save
  archive with disposable tags.

## 2026-11-21 12:29 CET — Repository and verification cleanup

- Full `loaf test -v`: **77 passed, 1 skipped** in 223.607 seconds with
  Docker, GPU and catalog checks enabled. PowerShell was unavailable.
- Temporary Compose 2.40.3 and an RTX 4070 Ti SUPER backed the isolated
  GPU run. Cached Ministral passed offline inference at 16,384 context
  tokens with full GPU placement. Import recovery and connected WebUI
  health passed. Cleanup removed the disposable resources.
- The updated shell scripts passed in a disposable container. The production
  volume commands passed a Docker round trip with synthetic data. Python,
  Bash, integration YAML and the systemd unit passed static checks.

## 2026-11-21 11:39 CET — Transfer and first-run fixes

- Default suite: **70 passed, 7 skipped**. Tests covered legacy archive
  exclusion, export and import ordering, dry runs, and failure handling.
- **3 Docker checks passed** using local images and disposable fixtures.
  Compose 2.26.1 is below the required 2.30, so the Compose and GPU workflow
  checks were skipped.
- A fresh Debian editable install from local wheels passed with both direct
  invocation and virtualenv activation. PowerShell parsing and catalog checks
  were skipped.

## 2026-11-21 11:28 CET — Documentation audit

- Checked the guides against the launcher, Compose configuration, scripts and
  test sources. Confirmed that the test account was in the Debian `docker` group.
- Docker-free suite: **67 passed, 7 skipped, 1 failed**. Documentation checks
  passed where parsers were available. The existing legacy archive regression
  reproduced. Docker, GPU and catalog integration checks were skipped.

## 2026-11-21 11:16 CET — Local suite

- `loaf test` ran 75 tests. **67 passed, 7 skipped, 1 failed.**
- The transfer test found a legacy `offline-images.tar` inside `project.tar`.
  Docker, GPU and catalog checks were disabled. The PowerShell parser was unavailable.

## 2026-11-16 22:52 CET — Windows GPU and packaging checks

The time marks the Git commit (`eb2809c`) that recorded these checks. The
original record gives the run date and durations, with no execution times.

- **Full suite:** 65 passed in 265.091 seconds with Docker, GPU and catalog
  checks enabled. Windows 11, Docker Desktop/WSL2, Python 3.14.2, RTX 4070 Ti
  SUPER (16 GB), Ollama 0.40.16 and Open WebUI 0.13.3.
- **Offline GPU:** Ministral completed a prompt above 7008 tokens at 16,384
  context tokens with 100% GPU placement. Explicit import rebuilt the model
  registration and recovered after an invalid export was removed.
- **Fast suite and packaging:** 59 passed and 6 skipped in 18.825 seconds.
  Offline editable and wheel installs passed CLI checks, including project
  paths with spaces, and `pip check` passed.
- **Earlier checks:** 52 tests passed in 164.587 seconds after source comments
  were added. Source comparisons and resolved Compose configuration confirmed
  no behavior changes. Saved launcher plans also matched their baselines.
