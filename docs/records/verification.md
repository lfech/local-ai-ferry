# Verification record
 
[Project overview](../../README.md) · [Verification guide](../specification/testing.md)

Automated suite reports from `loaf test --badges` are in the
[test run record](testing.md).

Older entries use the current command and project names in examples.

[Older entries](archive.tar.gz)

## 2026-12-14 18:00 CET — Answers Q5–Q9, I12–I14 live on CPU

- Unit suite 610 tests, 71 opt-in skips, all others pass.
- I12: with chat serving on CPU and the research UI running, `research export ... --as qwen-facts2` stopped chat,
  imported offline, started the offline profile again on CPU (`CUDA_VISIBLE_DEVICES=-1`) and left the UI container
  untouched (same start time); Ollama listed the model.
- I13/I14: `model import` of a folder with SmolVLM-256M Q8_0 and its projector (two `FROM` lines) registered both
  files and restarted serving; `model export` wrote `Modelfile`, `model.gguf` and the projector owner-only (0700/0600)
  with the original SHA-256 of both GGUF files; `model import` of that folder registered `smolvlm2`. A minimal LoRA
  adapter GGUF was refused by Ollama 0.40 itself.
- Not run: GPU, a vision chat request, the Docker-gated suites.

## 2026-12-14 16:30 CET — Export/import, model commands and renamed volumes (decisions 10–12), live on CPU

- Scope: working tree after the morning entry, project copy in namespace `rx` (fresh volumes under the new names) and
  `rz` for the import; no GPU. Unit suite 596 tests, 71 opt-in skips, all others pass.
- Workflow on the renamed volumes: `download models`, `run offline --cpu`, `run research` (gate healthy), 2-step LoRA
  SFT in the UI container, `research export` (same GGUF SHA-256 f18255b0… as in the morning), `research measure`
  0.0567, `research list` naming `loaf-rx-models-training`.
- `model export` wrote `model.gguf` and `Modelfile` for the chat model and the research model's folder; a non-empty
  `--to` was refused. `model import` of the GGUF added `[models.chat.qwen-copy]` and registered it; the same name again
  was refused. Finding I12: the import stopped chat serving.
- `export --dry-run` left out `models-training` and the `swift` image; without a terminal the export refused ("Confirm
  in a terminal, or add --yes"). The first real export failed in `installers` (wheel cache of the scratch project not
  prepared; check now runs before the build) and a retry ran out of space on the 3.9 GB tmpfs; the failed export left
  no folder. `export -installers --yes` to the large disk succeeded; the next preview compared each part with it, all
  "(unchanged)".
- `import models models-research --namespace rz`: review table, refusal without terminal, a missing helper image
  refused (after the fix: before the question), then 16 and 9 files arrived as in the source.
- Independent audit (same model, fresh context; not a formal independent review): H1 telemetry credentials missing
  from every export, M1 format-3 archives with old type names failing as "unexpected item", M2 measurement datasets
  stricter than EvalScope, M3 refusals after the question and no announcement of service stops, L1–L5 and S1/S3
  (model export hint, traceback, models.ini injection through a newline in a path, stale hints, dry-run help,
  `model import` replacing an existing model, permissions). All fixed with unit tests (604 tests, 71 skips, OK).
  Rechecked live: chat-format measurement refused naming the missing target; `export models-training` with the
  research UI running refused before the question. S2/S4 and the BAK-5 `+PART` wording are open (I13, I14, Q9).
- Not run: GPU paths, chats/terminals/tools import into a running deployment, the Docker-gated suites (71 skips).

## 2026-12-14 CET — Live check of commit b8fb77c on CPU; gate and measurement fixes

- Scope: commit b8fb77c plus the fixes of this date, in the disposable namespace `rx` (project copy from `git archive`,
  `swift_mode = cpu`, research training on, web UI `manual` on port 7871, optional services off, `--cpu`). No GPU on
  the host this day. The author's default `loaf` deployment kept running and was not touched.
- Automated: unit suite 574 tests, 71 opt-in skips, all others pass (one failure before was a stale, git-ignored
  `__pycache__` of the removed controller, deleted). `test_docker_swift` with `loaf/swift:rx` and
  `loaf/ollama-offline:rx`: 4/4 pass in 259 s (LoRA and full exports chat in Ollama, EvalScope in training, rejections,
  sign-in gate).
- Live: `loaf build` (5 min, CPU worker 2.66 GB), `download models` (Granite 350M chat, Qwen2.5-0.5B-Instruct research),
  `research ui-account` (0600 file), `run offline --cpu`, then `run research`: **failed**, gate unhealthy — the UI
  listened on its `research-llm` address (172.21.0.3) only. After the alias fix the UI listens on 172.27.0.2
  (`research-ui-backend`) only, gate and UI healthy.
- Workflow: a 2-step LoRA SFT of Qwen2.5-0.5B with `swift sft` inside the running UI container (as the UI does) wrote
  `ui/output/v0-20261214-122451/checkpoint-2`; `research export ... --as qwen-facts` took 60 s and registered
  `qwen-facts:latest` in the running Ollama; `research measure` on a question/answer file scored 0.0567 (3 samples;
  low as expected after 2 steps) with predictions and targets in the review file; `research list` showed checkpoint,
  GGUF, "served by Ollama" and the latest score. On `ferry-facts.jsonl` (chat messages) it scored 0 with empty targets
  before the fix and is refused with the line number after it.
- Not run: CUDA worker, Open WebUI chat with the export through the browser, backup/restore of the research volumes.

## 2026-12-11 00:30 CET — Removal of the live research path (decision 6)

- Unit suite (`loaf test`): 559 tests, 71 skipped (opt-in Docker, CPU and GPU groups), all others pass, including the
  documentation checks after the guides were updated.
- Live in namespace `rmv` with `--cpu` (the GPU served the default deployment): `loaf build` made `loaf/telemetry`
  and no `loaf/research` image; `loaf run offline` started five healthy containers; `loaf status` was coherent;
  granite-4.0-h-350m answered in the stock Ollama image, which has no hook or dispatcher files; Open WebUI `/health`
  was true; an OTLP trace posted from the Open WebUI container reached OpenLIT and `loaf status` counted it, while
  metrics and logs paths return 404.
- `loaf backup` and `loaf restore` with `research`, `research-runs` or `+research` exit 2 with the removal message and
  no Docker events for the namespace. A real backup with config, images, models, WebUI and OpenLIT passed `--verify`.
- MS-SWIFT CPU image: `loaf run research` refuses without an enabled UI or an account; with both, the UI and gate are
  healthy, the gate answers 401 without or with a wrong password, and the UI has no outbound network.
  `loaf stop research` stops only them.
- Finding, fixed afterwards at unit level: `loaf stop research` and `stop insight` used `compose down SERVICES`, which
  removed networks that stopped containers of other services still referenced, so the next `loaf run offline` failed
  with "network not found". They now use `compose rm --stop --force`; the live re-run is outstanding.
- Not run: the CUDA worker image, train/evaluate/export/compare live, Open WebUI's own chat-trace function, a real
  restore. All `rmv` containers, volumes, images and networks were removed; the default deployment was untouched.

## 2026-12-10 23:00 CET — Audit of the gate and M0; Modelfile re-import live

- Scope: working tree after the previous entry, in namespace `m0`. An independent audit agent (same model, fresh
  context; not a formal independent review) reviewed the change and probed the live gate.
- Audit findings and outcome, all rechecked live after the fixes: missing package-data (fixed, new test); cookies of
  other loopback services forwarded into the UI (fixed: none forwarded); Gradio's credentialed CORS answers to
  `http://127.0.0.1:3110` (now 403) and no framing protection (now `X-Frame-Options: DENY`); a sign-in split in two
  TCP segments failed with the right password (now 303); five parallel failed sign-ins delayed a valid one by 4.8 s
  (now 0.03 s, extra attempts get 429); unknown and known account names failed in 1.0015 s and 1.027 s (now both
  about 1.027 s); an absolute request target gave 500 with a traceback (now 400); `ui-account` restart edge cases
  (fixed, unit-tested); the dataset copy widened 0600 files (fixed, unit-tested); stale record text (fixed).
- Datasets: the UI's `/datasets` held both shipped sample files from the lower settings layer, which it missed before.
- Saved Modelfiles (I11), with local GGUF entries: a first import registered the model, the same file again kept it
  ("already registered"), a different file replaced it and rewrote the saved Modelfile, which `run offline` and
  `restart` kept; Open WebUI answered with it. A name held by another entry, and a name held only by a saved Modelfile
  after `ollama rm`, were refused; the latter's message wrongly said Ollama had the model and now names the file.
  After `ollama rm`, the own entry imported again.
- Automated: unit suite 586 tests, 72 opt-in skips; one documentation check fails on `AGENTS.md`'s link to
  `development.md#development-rules`, a heading that the author's uncommitted edit removes. `SwiftGateTests` passes
  against the rebuilt `loaf/swift:m0`.

## 2026-12-10 21:00 CET — M0 gate live on NVIDIA; web UI sign-in gate

- Scope: working tree after commit 6cd1138, in the disposable namespaces `m0` and `m0r` with their own project
  folders, `swift_image = loaf-swift-cuda` (26.6 GB), the shipped `models.ini` and sample datasets, on an RTX 4070
  Ti SUPER. The older default `loaf` deployment kept running beside them and held about 6 GB of GPU memory; it was not
  changed.
- Expected: the M0 gate in the [research backlog](../proposals/llm-research-todo.md#m0--working-prototype).
- Observed, workflow 1: `download models` fetched and imported Granite 4.0 H 350M and Qwen2.5-0.5B-Instruct;
  `run offline` served Granite in Open WebUI, which answered through the authenticated chat API.
- Observed, workflow 2: `research train` (8 epochs, learning rate 3e-4, 240 steps) took 70 s at 1.05 GiB peak;
  `research evaluate --adapter` ran on vLLM with the 0.5 memory share beside the other deployment; `research export
  --as qwen-facts` (Q8_0) imported the GGUF and restarted the offline profile it had stopped (I4); `research compare`
  matched 5 of 5 answers exactly and `research list` marked the export releasable. Open WebUI then answered with
  `qwen-facts:latest` as trained. Deviation: the overfitted sample model answers "12 times 7" with 56, which the guide
  now states.
- Backup and restore: `backup models research-models research-training` (2.0 GB, after building the standalone
  executable with `loaf package binary`) restored into `m0r`, where Open WebUI served `qwen-facts`, `research list`
  kept the releasable export and a new vLLM evaluation of the restored adapter gave the trained answers. Restore into
  another namespace needs `--namespace`; a project's `[launcher] namespace` alone is overridden by the folder's own.
- Web UI gate, live in `m0`: `run research` refused to start without an account; with one, both containers were
  healthy, the UI had no published port and only the internal network, and the gate published `127.0.0.1:7871`.
  Unauthenticated requests got 303 to the sign-in page or 401; a wrong password got 401 after 1 s; a sign-in from
  another origin got 403; a valid sign-in set an `HttpOnly` session cookie. With it, `gradio_client` listed 115
  endpoints and ran `/update_lr` through the queue's server-sent events; without it, the client failed to
  authenticate. A cross-origin POST with the session got 403. `ui-account alice` recreated the gate and ended the
  operator's session (401); removing alice ended hers and her sign-in. The UI ran as UID 1000 with read-only models
  and datasets, `/runs` was the `ui/` subpath (I5), the GPU was visible and outbound network was unreachable.
- Not verified: re-import over a saved Modelfile (I11, see the next entry); a browser session against the full UI
  (checked with `curl` and `gradio_client` only).
- Automated: unit suite 583 tests pass with 71 opt-in skips. `tests.test_docker_swift.SwiftGateTests` and
  `SwiftGpuEvaluationTests` pass against `loaf/swift:m0`. Documentation checks fail only on links to
  `docs/specification/quality-assurance.md`, which the author's uncommitted edit moves to `docs/records/`.

## 2026-12-10 17:05 CET — M0 audit fixes, unit level

- Scope: working tree after commit 75a2f0f. The developer was stopped on the author's request before its live checks;
  three tests still expected mixed-case chat names and were updated to the lowercase rule.
- Unit suite: 578 tests, 71 opt-in skips; documentation checks and `git diff --check` pass.
- Not run live: `research export` restarting the previous profile, the web UI's `ui/` subpath mount boundary and
  datasets mount, re-import over a saved Modelfile, per-chat comparison records against Docker, the GPU memory share.

## 2026-12-10 16:37 CET — M0 workflow through the loaf CLI

- Scope: working tree on `llm-research`, copied into the disposable `rx` namespace with `swift_image =
  loaf-swift-cpu`, `[research.training] enabled = true` and `[research.ui] enabled = manual`. CPU only; the
  default `loaf` deployment stayed untouched.
- `loaf build` built `loaf/swift:rx` (2.5 GB, CPU target). `loaf research train` ran 30 LoRA steps on
  Qwen2.5-0.5B-Instruct with a 10-example dataset from `config/research/datasets/` in 104 s.
  `export-model --as ferry-q4 --quantization Q4_K_M` imported the GGUF into Ollama, and `compare` with an evaluation
  of the same adapter matched 2 of 2 answers exactly.
- Found and fixed: `research evaluate --adapter` did not reach the worker, so the first evaluation answered with the
  bare base model (0 of 2 matches) and still marked the export releasable. The option is passed on now, a CLI test
  covers it, and only a comparison of the export's own adapter run makes an export releasable. A failing Docker
  check, such as a missing helper image, was read as a missing model; it is reported now. `scripts/build-release.sh`
  still called the removed `cli.read_models`; it uses `models.read` now and `loaf package` built the release.
- `loaf run research` started the MS-SWIFT web UI healthy on `127.0.0.1:7861` (HTTP 200) without name resolution
  inside the container; `loaf stop research` removed it.
- `loaf backup research-training research-models` wrote a 1.2 GB backup. Restore into namespace `rx2` recreated
  both volumes; `research outputs` listed the runs, and a new evaluation with the restored adapter gave the trained
  answers.
- Unit suite: 574 tests, 71 opt-in skips; documentation checks and `git diff --check` pass. The worker suite
  `tests.test_docker_swift` passed on the CPU image, including a Q4_K_M export.
- Not run: the CUDA image with vLLM (no GPU), MS-SWIFT training started from the web UI, chat with the exported
  model in the Open WebUI page, and an independent audit.

## 2026-12-10 15:05 CET — M0 proof of concept on CPU

- Scope: working tree on `llm-research`, copied into a disposable `rx` namespace (optional services off). Linux,
  Docker 26.1.5, Compose 2.26.1, 4 CPUs, 7 GB RAM, no GPU. The default `loaf` deployment was not used.
- `loaf build` and `loaf download models` with the shipped `models.ini` fetched and verified Granite 4.0 H 350M
  Q4_K_M and Qwen2.5-0.5B-Instruct at their pinned commits and imported them; the research folder carried
  `loaf-model.json` with every file's size and SHA-256. Granite answered in offline Ollama on CPU.
- With `loaf/swift`, a LoRA SFT of Qwen2.5-0.5B-Instruct on 10 examples ran 30 steps on CPU in 66 s. The MS-SWIFT
  `pt` evaluation reproduced both trained answers. Export merged the adapter and wrote a 531 MB Q8_0 GGUF with its
  manifest (base revision, adapter manifest digest, converter commit, versions). `loaf import models` registered it
  from a local `path` entry, and offline Ollama gave the same two answers.
- The opt-in `tests.test_docker_swift` CPU case passed with the tiny Qwen3 test model; Ollama cannot load the tiny
  Qwen2 test model's GGUF (head dimension mismatch). The unit suite passed with 68 opt-in skips.
- Incident: an early unit run of the developer stopped the default deployment's Ollama and WebUI containers twice
  (about 14:14 and 14:27); both were restarted and the stray empty `loaf-research-models` volume removed. The
  unit suite now makes no Docker calls (checked with a logging stand-in `docker`).
- Follow-up 15:20: the worker now takes MS-SWIFT's model type and template from the pinned repository in
  `loaf-model.json` (`qwen2`, `qwen2_5`) without `--template`, and builds `llama-quantize` from the pinned llama.cpp
  commit. A Q4_K_M export of the same adapter was 398 MB and gave both trained answers in offline Ollama.
  The worker image is 26.4 GB: vLLM's FlashInfer kernels 10.6 GB, CUDA toolkit 2.8 GB, NVIDIA libraries 3.5 GB,
  MS-SWIFT 15 MB.
- Not run: the vLLM evaluation path (no GPU), backup and restore of `research-models`, re-evaluation as a loaf command.

## 2026-12-10 12:41 CET — Test environment for the native account cutover

- Scope: the same working tree. The 12:34 badge run used a wheel environment without `aiohttp`, so it skipped the
  20 terminal provisioner tests. The repository `.venv` still held the 0.11.0 editable install with stale license
  metadata. After reinstalling 0.12.0 editable from the local wheel cache, `loaf test --badges` passed 471/471
  baseline and 21/21 Open Terminal tests with 70 opt-in skips. The provisioner and runner tests also passed
  inside `loaf/open-terminal:latest` with the checkout mounted read-only.
- Observed, not changed: the running default deployment's `loaf-terminal-server-1` restarts with "Terminal user
  volume ownership or storage policy mismatch". Its image dates from 2026-12-04, and the existing
  `loaf-terminal-users` volume labels and driver match the source policy. The cause is not yet established.
- Remaining as in the entry below. No GPU was available for the live vLLM gate.

## 2026-12-10 12:34 CET — Native application account cutover

- Scope: branch `llm-research` at `15986f7` with working-tree changes. Native Open WebUI accounts and
  signed inference, native OpenLIT administrator access, retired archive handling and internal research access.
  Linux, Python 3.13 and Compose 2.26.1. Live tests used disposable namespaces, volumes and image tags.
- Open WebUI allowed first-admin onboarding with public signup disabled. The administrator created two users.
  Their account IDs and private chats survived recreation after simulating the retired login marker and disabled
  form. Native password sign-in returned and cross-account reads, administrative access and export stayed denied.
- With pinned OpenLIT 2.2.0, native role checks allowed the instance administrator and denied an ordinary user.
  The previous password gate was tested before a same-volume upgrade. Native IDs, profile, project, organization
  roles and an OTLP span survived. The old gate cookie and the public default password failed. A native password
  change survived restart. Cold restores of both SQLite and ClickHouse into fresh volume pairs succeeded before
  and after migration. This exercised the wrappers and cold volume copies.
- Independent audit rendered the CLI Compose plans for both serving modes with and without vLLM, profile switches
  and Ollama-only restore replay. The vLLM backend network contained only vLLM and its gateway. Host tests exercised
  grant checks and denial, including re-evaluating an existing account's grant. The seven documentation checks
  passed and the package built offline from the local wheel cache.
- Remaining: full legacy Rauthy-backed cutover and loaf archive round trip with all three data stores, the full CPU
  research workload on the native dashboard, live vLLM GPU inference and MS-SWIFT account provisioning.
  [Research backlog](../proposals/llm-research-todo.md#p02--local-accounts-and-ownership) ·
  [Automated suites](testing.md)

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
  with a 8192-token maximum. Base manifest

## 2026-12-06 17:18 +0100 — Base-checkpoint manifest unit checks

- Scope was the P1.2 safetensors base manifest in `vllm-download.py`. `tests.test_vllm` passed 20 cases,
  including the manifest's source, weight, tokenizer, chat-template and quantization fields, an identity that
  changes with the commit or template, a changed weight file failing verification, and the deployment-pin
  mismatch. `tests.test_documentation` passed 7 cases after the guide update.
- Not rerun: the live `test_docker_vllm` download and serve gate and the full `loaf test` suite. The live gate's
  checkpoint precondition now requires `loaf-base.json`, but the staged `loaf-vllm` volume predates the
  manifest, so a fresh `loaf download vllm` is required before that gate can run.
  Base manifest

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

- Downloaded both pinned adapters for the default Qwen2.5-0.5B-Instruct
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
  the pre-1.0 rule before changing authorization contracts. [Proposal](../proposals/llm-research.md#3-roles-and-what-they-manage) · [Checklist](../proposals/llm-research-todo.md#before-implementation) · [Development workflow](../specification/development.md#workflow)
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
