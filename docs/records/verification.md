# Verification record
 
[Project overview](../../README.md) · [Verification guide](../specification/testing.md)

Automated suite reports from `loaf test --badges` are in the
[test run record](testing.md).

Older entries use the current command and project names in examples.

[Older entries](archive.tar.gz)

## 2026-12-06 22:17 +0100 — Tool calls with vLLM

- A disposable vLLM container with the Qwen 2.5 0.5B GGUF and `hermes` returned a parsed call with
  `tool_choice: auto`, streamed and not. Unit suite: 583 tests, 75 skipped, the same three `config.ini` subtests fail.
- Not run: a chat with tools in Open WebUI.

## 2026-12-06 22:14 +0100 — Upstream dependencies and vLLM models from models.ini

- Scope: the dependency fixes and the vLLM models above, on Engine 26.1.5, Compose 2.26.1 and an RTX 4070 Ti SUPER,
  in disposable namespaces. The default deployment was not changed.
- Unit suite: 583 tests, 75 skipped. Three subtests of `test_documentation` fail because the working `config.ini`
  differs from the documented `[vllm] enabled`, `[login] port` and `[insight.openlit] port`.
- Passed Docker suites: login with the OpenLIT gate (7), research on CPU (1), vLLM with a GGUF model (2), the MCPO
  workflow (1), and the terminal server (7; one failed first because its fixture left vLLM enabled, and passed after
  the fixture disabled it). `nvidia-smi` listed the GPU in an Ollama container with only the device reservation.
- vLLM 0.34.0 with its GGUF plugin answered with Qwen2.5 0.5B Q4_K_M, and with a LoRA on it.
  `loaf download vllm` staged the GGUF and the safetensors model and checked that LoRA against both. Granite 4.0 H
  failed to load as GGUF: the plugin does not know `granitemoehybrid`.
- Not run: Engine 29 and Compose 5, ROCm, ARM64, GPU serving with the rebuilt Ollama image, and the example models
  other than those named here.

## 2026-12-06 17:22 +0100 — Rebuilt vLLM manifest adoption and health

- The default deployment's `loaf/vllm:latest` image was built at 15:20, before the `serve` entrypoint, and its
  old script returned 0 after the download check. Compose restarted `loaf-vllm-1` (exit 0) until stopped.
  Rebuilding the image copied the current `vllm-download.py`.
- `loaf download vllm` completed and wrote `loaf-base.json` for the pinned Qwen commit on the existing
  `loaf-vllm` volume; the existing files matched the pinned download. `loaf run online` started
  `loaf-vllm-1` and `loaf-inference-vllm-1`, both `healthy`. The vLLM API listed `qwen2.5-0.5b-instruct`
  with a 8192-token maximum. [Base manifest](../launcher.md#vllm)

## 2026-12-06 17:18 +0100 — Base-checkpoint manifest unit checks

- Scope was the P1.2 safetensors base manifest in `vllm-download.py`. `tests.test_vllm` passed 20 cases,
  including the manifest's source, weight, tokenizer, chat-template and quantization fields, an identity that
  changes with the commit or template, a changed weight file failing verification, and the deployment-pin
  mismatch. `tests.test_documentation` passed 7 cases after the guide update.
- Not rerun: the live `test_docker_vllm` download and serve gate and the full `loaf test` suite. The live gate's
  checkpoint precondition now requires `loaf-base.json`, but the staged `loaf-vllm` volume predates the
  manifest, so a fresh `loaf download vllm` is required before that gate can run.
  [Base manifest](../launcher.md#vllm)

## 2026-12-06 17:15 +0100 — OpenLIT login page loads its route-group chunks

- Scope was the browser gate in `loaf-dashboard-access.js` on the running default deployment. Before the
  change, `/login` answered `200` but its `/_next/static/chunks/app/(auth)/*.js` requests, literal and
  `%28auth%29`, answered `302` to `/login`. The browser received the login HTML where it expected JavaScript,
  which left the sign-in page blank. Other chunk paths answered `200 application/javascript`.
- The rebuilt `loaf/insight-openlit:latest` image was applied by recreating only `insight-openlit` on the
  existing `loaf-openlit-data` volume. All 40 static assets referenced by `/login` then answered `200`,
  including the three `(auth)` chunks. `/dashboard` still answered `302 /login` and `/api/auth/session`
  answered `200`.
- The live research gate now asserts that the login page's route-group chunks serve JavaScript before a
  session exists; it was not rerun for this change, and the check above used the same assertions. No serving
  container was restarted. [Insight](../insight.md#openlit)

## 2026-12-06 17:06 +0100 — Ten adapters, mixed batches and cache use

- One RTX 4070 Ti SUPER ran one Qwen2.5-0.5B-Instruct base with vLLM 0.34.0 at a 22% GPU memory allocation
  and a 512-token context. The fixture registered both approved adapters and eight distinct rank-16 weight
  variants made by rescaling their LoRA B factors. Each of ten Rauthy accounts had a WebUI grant for one
  alias. Each saw only that alias and received HTTP 403 for the next account's alias on the OpenAI route.
- Four concurrent WebUI clients submitted 40 requests across the ten aliases with zero errors. Median
  latency was 0.44 s and p95 was 0.60 s, with 8.38 requests/s and 402 output tokens/s. Device-wide peak VRAM
  was 5,433 MiB. This was a short workload with synthetic variants and the regular Compose serving settings.
- A disposable scheduler probe observed all ten aliases and a two-request batch with both SQL and banking.
  The CPU cache reached its four configured slots and 70,385,664 bytes (67.13 MiB) of unique CPU tensor
  storage for the cached LoRA factors. The probe saw 49 evictions and a later reload of an evicted adapter.
  [Upstream LoRA cache implementation](https://docs.vllm.ai/en/v0.34.0/api/vllm/lora/worker_manager/)
- An identical 170-token prefix registered 0 hits on its first SQL request and 128 on the repeat. Its first
  banking request again registered 0 hits, then 128 on the repeat. This checks separation by adapter.
  Per-account cache salting stays deferred. [Upstream prefix-cache keys](https://docs.vllm.ai/en/v0.34.0/api/vllm/v1/core/kv_cache_utils/)
- The first fixture launch refused the unreadable synthetic weights. Repeating the test with the same
  read-only file permissions used by production staging passed. Physical multi-GPU operation remains
  unverified because the host has one device.

## 2026-12-06 17:00 +0100 — vLLM account grants and deployment binding

- The router filtered a live signed test listing to `sql` and refused a `banking` completion signed for
  `sql`. It also refused a listing signed for a different deployment. Unit checks covered absent and
  mismatched scope, forwarding the active pin identity, and an upstream identity mismatch.
- The first concurrent WebUI run found that account-scoped listings could displace a different account's
  adapter in WebUI's shared routing cache. After the fix, the two real accounts each listed their own
  adapter and received concurrent completions. WebUI refused requests for the other account's adapter.
- Removing the SQL account's native grant removed its model from the next listing and denied its next
  completion. The banking account could still complete. The rebuilt vLLM backend refused a request bearing
  a different pin identity, and WebUI had no direct route to the backend.
- The automated suite had 503 passes and 71 skips. [Test run record](testing.md)

## 2026-12-06 16:51 +0100 — Direct WebUI catalogue and separate device rendering

- Started a disposable login-disabled `loaf run offline` with Qwen in vLLM and Stories in the Ollama
  catalogue. Qwen's GGUF remained installed in Ollama. The aggregate WebUI model listing and both
  Ollama listing formats excluded the GGUF alias and included the configured Stories alias.
- The administrator received completions from Stories and the vLLM Qwen base. Requests for the old
  GGUF alias were denied through generic WebUI completion and Ollama chat, generate and OpenAI-compatible
  routes. WebUI model copy and download were also denied. Both models remained installed, and
  `ollama ps` showed only the approved model loaded.
- Docker Compose rendered Ollama with CUDA device `0` and vLLM with a single reservation for device `1`
  when configured separately. The test host's single GPU allows render verification only for this case.
- The signed-in WebUI regression passed for account grants, private chats and account removal on the rebuilt
  image. The test namespaces were removed. The full automated run recorded 502 passes and 71 skips.
  [Test run record](testing.md)

## 2026-12-06 16:44 +0100 — Duplicate-base admission and GPU placement

- Scope was the [P1.1 residency requirement](../proposals/llm-research-todo.md#p11--offline-selectable-backend).
  Unit checks exercised same-publisher GGUF and explicit mirror lineage, `run` and `restart` before Docker mutation,
  the opt-in path and validated device selectors.
- A disposable `loaf run offline` rejected a catalogue with Qwen's Q4_K_M GGUF and the pinned Qwen2.5-0.5B-Instruct
  safetensors base before the namespace had any containers. `loaf download models` then staged the public GGUF.
  With the duplicate explicitly allowed, the normal offline launcher brought up both runtimes. Docker inspection
  showed a single vLLM device reservation matching the configured GPU UUID.
- Both runtimes returned completions on the RTX 4070 Ti SUPER. While vLLM served the safetensors at a 22% memory
  allocation and a 384-token context, `ollama ps` still reported the 442 MB GGUF at 100% GPU with a 1,024-token
  context. The fixture used login-disabled offline mode and both requests were issued to the local backend APIs.
  Separate-device placement needs a multi-GPU host. The catalogue check has no inventory of models served by a
  direct Ollama connection outside that catalogue. [Published GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF)
- Removed the fixture's containers, networks, volumes and image tags. The full automated run recorded 501 passes
  and 71 skips. [Test run record](testing.md)

## 2026-12-06 16:38 +0100 — Shared-base GPU benchmark

- Each mode used a fresh network-disabled vLLM 0.34.0 process on an RTX 4070 Ti SUPER, Qwen2.5-0.5B-Instruct,
  a 22% GPU memory allocation, a 384-token context and eager execution. After one warm-up per alias, four
  concurrent clients submitted 32 requests per mode. Each request generated up to 48 tokens.

| Mode | p50 latency | p95 latency | Requests/s | Output tokens/s | Mean engine queue | Peak device VRAM (idle) | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Base only | 0.56 s | 0.58 s | 7.07 | 340 | 9 µs | 5,894 MiB (2,125 MiB) | 0/32 |
| SQL adapter | 1.55 s | 2.06 s | 2.49 | 119 | 12 µs | 5,988 MiB (2,140 MiB) | 0/32 |
| SQL and banking adapters | 1.58 s | 2.03 s | 2.45 | 117 | 14 µs | 5,948 MiB (2,231 MiB) | 0/32 |

- These results describe the short, warmed, direct-API workload. VRAM is device-wide usage sampled every 200 ms.
  The adapter runs used two batch slots and four CPU cache slots. CPU cache bytes, scheduler batch membership and
  ten registered adapters remain unmeasured.

## 2026-12-06 16:35 +0100 — Shared vLLM streaming and adapter slots

- Both individually granted accounts received concurrent Open WebUI event streams, with their own model IDs
  and a final `[DONE]` event. With the batch LoRA limit and CPU cache both reduced to one, four calls
  alternating between the two adapters all returned the requested model. This checks eviction and reload by
  exercising more adapters than either configured capacity. Prefix-cache salting remains deferred.
- Removing the banking pin and recreating vLLM and its router denied new banking completions while SQL
  still worked. Restoring the previous pin list enabled banking completions again using the same staged files.
- `loaf backup vllm` saved a 1,020.5 MiB volume payload and `loaf backup --verify` passed. Restoring to a
  different namespace preserved the SHA-256 of every staged adapter file, including the validation manifests
  and safetensors weights. The first attempt in the test namespace needed the standard namespaced
  `loaf/ollama-online` helper image for volume transfer. Both disposable volumes and the backup were removed.

## 2026-12-06 16:30 +0100 — Static LoRA staging and two-account serving

- Downloaded both [pinned adapters](../launcher.md#stage-static-lora-adapters) for the default Qwen2.5-0.5B-Instruct
  base in a disposable volume. Each passed rank-16, target, shape, dtype and finite-value checks. The container
  staged manifests and the server started from the read-only volume with the Hugging Face offline switches.
- A network-disabled GPU fixture listed the base plus `sql` and `banking`. On an RTX 4070 Ti SUPER, the two
  separate adapter prompts returned SQL and `{"intent":"card_arrival"}` while concurrent base calls returned
  different outputs. The SQL sample used `>= 18` for “over 18”. This exercise checked adapter selection.
- In the disposable login-enabled Compose deployment, one WebUI account received a grant for `sql` and one
  for `banking`. Each listing returned only its own alias. Concurrent completions returned the requested aliases
  and distinguishable output. The other alias was refused on `/api/chat/completions` (HTTP 400) and
  `/openai/chat/completions` (HTTP 403). The router refused requests without a signed identity, the WebUI
  container could not reach the backend directly, and both accounts could use their adapters after restart.
- The wheel contained the vLLM Dockerfile and entrypoint. The unit suite passed with 499 results and 71 skips.
  The earlier badge run exposed an APT test that counted `LOAF_VLLM_ADAPTERS` as an APT setting. Its selector
  now checks the `_APT_` token. [Test run record](testing.md)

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

## 2026-11-28 18:18:19 +0100 — Reconcile the audit backlog

See `20261206-verification.md`. [Archived verification record](archive.tar.gz)

## 2026-11-28 18:10:55 +0100 — Verify terminal network and audit fixes

See `20261206-verification.md`. [Archived verification record](archive.tar.gz)

## 2026-11-28 17:10:32 +0100 — Deep verification of the working tree

See `20261206-verification.md`. [Archived verification record](archive.tar.gz)

## 2026-11-22 12:33 CET — Independent Docker checks and quieter test output

See `20261206-verification.md`. [Archived verification record](archive.tar.gz)
