# Verification record

[Project overview](../../README.md) · [Verification guide](../specification/testing.md)

Automated suite reports from `loaf test --badges` are in the
[test run record](testing.md).

Older entries use the current command and project names in examples.

[Older entries](archive.tar.gz)

## 2026-12-19 15:38 CET — Disableable OpenWebUI, group separation and unified names

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; 243 backend/config/docs
  tests passed.

## 2026-12-19 14:57 CET — Dataset archives, resource popup and About pages

- Luntu backend tests (including new archive upload/prepare test) passed; frontend `svelte-check` found 0 errors and
  0 warnings; `npm run build` succeeded.

## 2026-12-19 14:42 CET — Backup directory naming consistency

- Config, transfer and documentation tests: 140 passed after the rename.

## 2026-12-19 11:20 CET — Luntu sidebar and step dragging

- `loaf test --badges`: 1178 tests, 88 skipped, none failed. New tests feed U+2028, U+2029 and U+0085 through dataset
  rows, prompts and the results of the generate, evaluate and measure workers; they failed before the fix.
- Luntu frontend: `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded.
- `luntu_browser.py` against the fixture server passed 215 checks in light and dark. On the previous commit it failed
  three checks per theme, all from outdated test sources: recipes without statistics, no preset route, and the preset
  selector counted as a sixth setting. New checks cover the drag while it happens, Escape, release and arrow keys, and
  the sidebar at 1280 and 780 px.
- Not tested: a question and answer evaluation against the live Ollama, and the signed-in pages of the live Luntu.

## 2026-12-19 14:18 CET — Remember the most recent loaf run mode

- Verified with the CLI/help tests and a direct check that an explicit `loaf run` stores its names and a plain
  `loaf run` resolves them.

## 2026-12-19 14:40 CET — Config synchronization and Export sidebar order

- Config sync tests (3) and the full config/documentation tests (49) passed; the new commands print all changed
  settings and refuse without confirmation outside a terminal unless `--yes` is given.

## 2026-12-19 14:17 CET — Instant System Models shell and OpenLIT logo gate

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; gate/docs tests passed.
- OpenLIT `/_next/image?url=%2Fimages%2Flogo.png&w=64&q=75` now returns `200 image/png` after rebuilding and restarting.

## 2026-12-19 14:20 CET — Export sidebar section and Resources Models link

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded.

## 2026-12-19 14:02 CET — Unified Datasets page and bundled sample removal

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; 170 backend/docs/browser
  tests passed (6 skipped).

## 2026-12-19 13:53 CET — Build status text and General service groups

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; 197 affected tests passed.
  Verified `services.build_step(...).description == "Build images"` and General row group assignments.

## 2026-12-19 13:29 CET — Sidebar labels and offline WebSearch

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; affected Python tests
  (241) passed. Checked offline plan includes SearXNG and mode preview no longer stops it.

## 2026-12-19 13:22 CET — Model download and checkpoint promotion placement

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded.

## 2026-12-19 13:13 CET — Luntu Control Center implementation

- Full Docker-free suite: 1137 tests OK, 88 skipped (Docker/GPU/terminal/browser groups remain opt-in). Guard/command,
  Luntu gate/backend/runner, config/secrets/transfer/setup/model/deployment suites pass.
- Luntu frontend `svelte-check`: 0 errors, 0 warnings; `npm run build` succeeded.
- Luntu image test build includes `/opt/loaf/loaf` with `import loaf.guard, loaf.commands`, Docker CLI 26.1.5 and
  Docker Compose 2.26.1. Live Docker-gated groups were not run in this verification pass.

## 2026-12-19 04:03 CET — Luntu sidebar logo

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded.

## 2026-12-19 04:02 CET — Rename actions and sidebar sections

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; requirement and
  documentation tests passed (23 OK).

## 2026-12-19 03:57 CET — Evaluation page and Checkpoints resource link

- Docker-free suite: 1174 tests OK, 88 skipped. Luntu frontend `svelte-check` reported 0 errors and 0 warnings and
  `npm run build` succeeded.

## 2026-12-19 03:53 CET — One close button for selected training jobs

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; browser check asserts one
  Close control in the selected job.

## 2026-12-19 03:48 CET — Save advanced preset on its own button

- Luntu frontend `svelte-check` found 0 errors and 0 warnings and `npm run build` succeeded; backend preset API test
  still passes.

## 2026-12-19 03:46 CET — Baked schema first, dataset preview and page polish

- Docker-free suite: 1174 tests OK, 88 skipped. Luntu frontend `svelte-check` reported 0 errors and 0 warnings and
  `npm run build` succeeded.
- Added a test that the baked frontend schema covers the classified schema fields and matches the pinned MS-SWIFT
  version. Baked schema asset is 253315 bytes and loads without a network or worker round-trip.

## 2026-12-19 03:42 CET — Fast advanced schema and saved presets

- Rebuilt `loaf/swift:latest` with the baked schema: `/opt/loaf-swift/schema.json` is 337595 bytes and the `schema.py`
  probe completed in 0.39 s (previous cold probe: 9.73 s). In the restarted live runner the first `/schema/sft` call
  took 0.189 s; the next calls took 0.001 s.
- Docker-free suite: 1173 tests OK, 88 skipped. Luntu frontend `svelte-check` found 0 errors/warnings and built.
- The preset API test covers save/update/delete, account and command isolation, and invalid override rejection. `loaf
  build` and `loaf restart` succeeded, so the running stack now serves the new Luntu frontend and preset routes.

## 2026-12-19 03:36 CET — Retype and reorder Luntu training steps

- Luntu frontend in the pinned Node container: `svelte-check` found 0 errors and 0 warnings; `npm run build` succeeded.
- Docker-free suite: 1171 tests OK, 88 skipped (recipe order/stat API checks included).
- The browser check sources cover the drag anchor, retype picker, cycle order and example stats; the Playwright walk was
  not run in this session.

## 2026-12-19 03:35 CET — Generate SFT datasets and compare evaluation models

- Docker-free suite: 1171 tests OK, 88 skipped. Luntu frontend `npm run check` and `npm run build` passed in the pinned
  Node container.
- Generated messages datasets in `loaf/swift:latest` with both teacher engines: `/models/qwen2.5-0.5b-instruct` via
  `swift infer --val_dataset` (2/2 rows) and `granite-4.0-h-350m:latest` via Ollama's OpenAI-compatible
  `/v1/chat/completions` endpoint (1 generated, 1 skipped).
- Evaluation worker text mode was exercised in `loaf/swift:latest` for research model + base, full checkpoint, LoRA
  checkpoint and per-model failure cases. QA mode was not re-run against live Ollama; existing EvalScope flow is
  unchanged apart from normalized question/answer input.

## 2026-12-19 03:11 CET — Choose the Luntu training step explicitly

- Luntu frontend in the pinned Node container: `npm run check` passed and `npm run build` succeeded.
- Requirement, documentation and Luntu backend tests: 23 passed; the browser test sources were updated for the
  picker-first flow and the `Training` sidebar heading but the Playwright walk was not run here.

## 2026-12-19 02:59 CET — Remove unused Gradio pins from the Swift worker

- Docker-free suite: 1167 tests OK, 88 skipped. Targeted Swift, requirements and documentation tests: 126 OK.
- Existing `loaf/swift:latest` image: after hiding `gradio` and `gradio_client`, the MS-SWIFT CLI imports used by loaf
  (`pt`, `sft`, `rlhf`, `export`, `SwiftPipeline`, argument/model/template classes) all succeeded.
- Not rebuilt or run as a new Docker image here: the modified hashed requirements and Swift Dockerfile still need a
  normal image build before release; the requirements files contain no Gradio entries and retain unique package pins.

## 2026-12-19 02:45 CET — GitHub verification failures

- Local Docker-free suite: 1167 tests OK, 88 skipped.
- Debian package workflow on Debian 12 and 13: 2 tests OK in 59.7 s, and the generated `/etc/loaf/config.ini` shows
  `# secret_file = /etc/loaf/secrets/terminal-server.secret`.
- Targeted package-data, badge and requirement tests: 17 OK. The Python 3.10 fallback and log-prefix regex were not run
  on a local Python 3.10 interpreter.

## 2026-12-19 02:30 CET — Prepare file types, notebooks and TSV

- Quick suite: 1166 tests OK, 88 skipped. Dataprep unit tests: 30 OK, 5 opt-in Docker skips. Routing covers the new document/text/JSONL suffixes;
  tests cover LibreOffice mappings, XHTML/Markdown aliases, TSV→CSV, notebook extraction without outputs, and the
  Prepare flow with a notebook row.
- Rebuilt `loaf/dataprep:latest` from the updated worker scripts.

## 2026-12-19 02:25 CET — Promotion, checkpoint deletion, URL prefix and tombstone checks

- Fast suite: 1163 tests OK, 88 skipped (after cleaning local frontend build artifacts); browser mock walk passed in
  light and dark including new checkpoint deletion, promotion, icon-sized dropdown and outside-click checks;
  `npm run check` and `npm run build` passed.
- `./.venv/bin/loaf build && ./.venv/bin/loaf restart research` succeeded; ready output prints
  `Luntu http://localhost:3002/loaf/`. Live gate login sets cookie `Path=/loaf`, `/` redirects to `/loaf/`, old
  `/api/me` returns 404, and the app loads.
- Live root-owned research model rename (`qwen2.5-0.5b-instruct` to a temporary name and back) succeeded.
- Live promotion job `promote` from `luntu/admin/p1418a421fe45/rc305da395c0b/checkpoint-130` succeeded and listed
  `/models/restored-checkpoint-model`; the test model folder and job were removed afterward. A missing-checkpoint
  delete request returned 404; unit tests cover successful deletion and in-use protection.
- After the re-index interval the previously restored `p1418a421fe45` training stayed absent; deleted-run tombstone
  recorded. Frontend build artifacts were removed from the working tree after checks.
## 2026-12-18 23:20 CET — Dataset sources, Prepare and Luntu UI changes

- Fast suite: 1095 tests OK, 88 skipped. Frontend `npm run check` 0 errors, `npm run build` OK; browser walk against
  the mock passes in light and dark.
- `test_dataprep` Docker tests: 25 OK on the built image, GPU run on `cuda`: secret file dropped, VHDL duplicate
  removed, PDF and DOCX converted, `--network none` blocks a connection.
- Prepare worker run directly with the worker template flags on a copy of the NEORV32 source: 620 files, 457 rows
  (5.7 M characters), GPU 2 min 40 s, CPU 8 min 40 s. `riscv-spec.pdf` (1209 pages) fails Docling's 1000-page limit.
  The runner path was not exercised live.
- `loaf-ui` rebuilt from the working tree with `prepare = true`: `run research` created `admin`, the gate serves the
  favicon and the themed sign-in page, Luntu sees `/sources/neorv32`.
- Prepare started from Luntu through the runner in `loaf-ui` on the NEORV32 source (626 files): succeeded on `cuda`,
  459 rows. The first run showed that an ODT saved from HTML failed in LibreOffice ("no export filter" for a bare
  `docx`); the worker now names the export filter, a fast test checks it, and the second run converted it.
- Run view: fast suite 1103 OK, 88 skipped; `npm run check` 0 errors; browser walk against the mock passes (charts,
  no horizontal scroll at 1280 and 800 px, prepare bar, banner cleared after navigation); dataprep Docker tests 27 OK
  on a throwaway image. Live in the default deployment: run r5a4a5a3d0814 shows six charts with steps 1, 5 and 10 and
  the evaluation markers, no horizontal scroll at 1280 and 800 px (the reported overflow was not reproduced).
  The first live view lost the step-10 values (a later log entry of the same step replaced them) and printed the
  16 GiB card as "20 GiB"; both fixed and re-checked.
- Not verified: a live GPU cancel with the rebuilt worker, the Debian package.

## 2026-12-18 22:40 CET — Secrets folder and issues 27–30

- Fast suite after both changes: 1052 OK, 83 skipped (`RUN_DOCKER_TESTS=0`).
- New tests: secrets folder modes in project and system mode, defaults of the three secret keys, config export
  without the folder, cleanup keeping it; `RemoveScriptTests` with a fake `ollama`; the `models.ini` hint for a
  listed, an unlisted and an invalid file; shorter rows lowering the batch estimate and a manual batch judged;
  SIGTERM reaching a grandchild of `swift` within 15 s (fails after 60 s with the old handler).
- `LuntuGpuEndToEndTests` (`RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1`): 3 OK in 102 s after the issue fixes; no test
  resources left.
- Live in the checkout: `loaf secrets` lists the moved files under `config/secrets/`.
- Not tested: a live cancel on the GPU with a rebuilt worker image, the Debian package workflow with the new folder,
  the restore of a terminal key from an older archive into the new folder on a real host.
- Observation: the default deployment's containers and networks were removed at 22:07 CET while two developer agents
  and the fast suite ran; the volumes stayed. The cause was not found (Docker's event log no longer reached back).

## 2026-12-18 21:45 CET — Author test rehearsal on the GPU host

- Scope: the 20 steps of the [author test](../proposals/llm-research/author-test.md) on the RTX 4070 Ti SUPER (WSL2)
  in namespaces `m1` and `m1b`, from a copy of the uncommitted working tree (not `HEAD`); Luntu and Open WebUI steps
  driven by a Playwright script in `mcr.microsoft.com/playwright/python:v1.66.0-noble` with host networking, the
  rest through the CLI and Open WebUI's API. Step 15 (online download) was skipped. The default deployment kept
  running.
- Observed per step: 1 build from cache in 3 s, download 47 s. 2 accounts, `run offline` 14 s, `run research` 10 s.
  3 wrong password refused, Dark kept after reload. 4 `ferry-facts` valid (30 rows, messages); broken file listed with
  the JSON and mixed-format errors and stored as `invalid`. 5 auto batch 2 × 8, reason "1 GPU with at least 15085 MiB
  free" while `nvidia-smi` showed 14449 MiB free. 6 YAML `learning_rate: 0.0002`, Apply, Revert, Reset all and the
  `push_to_hub` refusal as described. 7 manual 4 × 1, 240 steps in about 55 s, loss 5.71 to 1.25e-6, checkpoints 200
  and 240 with `test_general_qa` 1.0. 8 with 16 rows of 3,000 tokens, `max_length` 4096, batch 16: OOM at 16, OOM at
  8, success at 4 (accumulation 4). The first attempt with `ferry-facts` and batch 512 did not run out of memory
  (only 28 rows). 9 cancelled after about 25 s, GPU memory back to idle. 10 YAML `adapters: ["/ckpt/checkpoint-200"]`.
  11 export of checkpoint-240 as `ferry-m0` in 60 s, Luntu kept running. 12 measured 1.0 on 30 samples,
  `measurement.json` with both SHA-256. 13 keep and `model rm --yes` as described. 14 user saw no model; sign-up
  refused. 16 grant through the Access dialog: the user saw only `ferry-m0:latest`, answer "Ollama.". 17 removal
  applied at once, user without models, administrator with both. 18 `bob`: no projects or runs, 404 "no such run".
  19 export 953 MiB and 1.0 GiB, import into `m1b` with equal file counts (9 and 165); `research list --namespace m1b`
  failed until `loaf/ollama-offline:m1b` was tagged, then listed the export "not served by Ollama". 20 both `docker rm
  all` listed only their namespace and asked; 24 and 5 resources removed.
- Deviations fixed in code: telemetry volumes created by `run research` with insight off; the probe's useless error
  text; the run view's "auto" label for a manual batch. Fast checks: `tests.test_research` 23 OK, the new probe test
  OK, Luntu frontend `npm run check` 0 errors and `npm run build` in `node:22-slim`.
- Incident: a first version of the new research test called `research ui-account`, which restarted the gate of the
  default namespace; the recreate failed on a missing mount and left the default containers unchanged. The volumes
  `loaf-luntu`, `loaf-research-datasets` and the network `loaf_luntu-runner` it created were removed; the test now
  patches the accounts check and Docker out.
- Not tested: step 15, the author's own run from `HEAD`, a browser walk of steps 14, 16 and 17 by a person.
- Cleanup: no `m1`/`m1b` containers, volumes, networks or images, no rehearsal browser image and no `~/loaf-m1` remain.

## 2026-12-18 20:15 CET — Independent audit fixes

- Fast suite: 1042 OK, 83 skipped (agent sandbox fchown shim only; no repository file changed by it).
- Debian package workflow on Debian 12 and 13: 2 OK in 51.3 s.
- Swift CPU end to end: 3 OK in 149.6 s, including the export through the offline container and the recorded template.
- Luntu GPU end to end: 3 OK in 102.5 s after the app/store changes.
- Targeted developer suites: Luntu backend/runner/gate 218 OK (5 skipped); training/swift-export/secrets/requirements
  106 OK; transfer/restore/requirements 109 OK (1 skipped); MCPO runtime 20 OK. Fast suite also covers the new audit
  regression tests. Remaining verification gaps: live `research export` retry with an existing Ollama model and a live
  check that the OpenLIT gate strips unrelated cookies were not rerun separately; author decisions and the author test
  remain.

## 2026-12-19 01:50 CET — Rename route fix

- Runner/backend tests pass; frontend browser mock checks pass with Enter-key model rename. Live Luntu API: missing
  rename returned 502 with `Ollama has no model no-such-model:latest`; rename `qwen2.5-0.5b-instruct-test` to
  `luntu-rename-temp` and back returned 200 twice. Build and restart passed.

## 2026-12-19 01:42 CET — Session persistence and inline job detail

- Fast suite: 1153 OK, 88 skipped. Gate tests: 23 OK including owner-only session file load/expiry across restarts.
- Frontend `svelte-check` and build passed; mock browser checks passed light/dark including inline selected step staying on
  the training page and action buttons. Live check: signed-in cookie returned `{"account":"admin"}` from `/api/me` after
  `loaf restart`; `/gate/sessions.json` is `600` owner `1000:1000`.
- `loaf build` is OK after the Luntu Dockerfile continuation fix.

## 2026-12-19 01:35 CET — Checkpoints, evaluation job and navigation polish

- Fast suite: 1152 OK, 88 skipped. Frontend `svelte-check` and build passed; mock `luntu_browser.py` checks passed in
  light/dark including Checkpoints grouping/repeat, workspace export training→checkpoint, Ollama rename/delete,
  skeleton placeholders, sidebar resize/menu styling, outside-click menu close, GPU/CPU footer figures and the funny
  error page.
- Live evaluation job rbcddca302f55 succeeded on a one-prompt dataset: checkpoint score 0.0172 vs base model 0.0161
  (difference 0.0011), with both EvalScope metric maps and temporary model cleanup; GUI error/rename templates and
  rename endpoint tests passed.
- Gate error-page tests passed (22 gate tests); backend training rename, model export/delete/rename and checkpoint
  selection tests passed.

## 2026-12-19 00:55 CET — Generic run titles

- Frontend `svelte-check` and build passed; mock `luntu_browser.py` checks passed light and dark for generic titles,
  model/dataset subtitles, pointer filters and header sorting. Default deployment rebuilt and restarted.

## 2026-12-19 00:36 CET — Runs filters, Ollama models, evaluation stats

- Fast suite: 1147 OK, 88 skipped. Frontend `svelte-check` and build passed; the mock `luntu_browser.py` run passed
  light and dark checks for Ollama models, Runs type/filter/sort and evaluation statistics.
- Live default deployment after rebuild/restart: `/api/models` returned the Ollama models
  (`granite-4.0-h-350m:latest`, `qwen2.5-0.5b-instruct-test:latest`, `test-pt-full:latest`) with family, parameter and
  quantization fields; the checkpoint report included epoch 1.0, train token accuracy 0.69, grad norm 3.56, eval loss
  1.8447, eval token accuracy 0.6946, eval step 10, runtime 0.788 s, 24.105 samples/s and
  `evaluation_source: "holdout 5% of training data"`.

## 2026-12-18 23:25 CET — Luntu export job live verification

- Fast suite: 1145 OK, 88 skipped (agent sandbox fchown shim only). Frontend `svelte-check` and build passed; the mock `luntu_browser.py` run passed light and dark checks including export forms and chart dots/lines (developer result).
- Live default deployment: rebuilt and restarted at 23:20. Luntu returned export info for run r5a4a5a3d0814 (`checkpoint-10`, default `qwen2.5-0.5b-instruct-test`); name checks returned `new` for the default, `replace` for `test-pt-full`, `other` for `granite-4.0-h-350m`.
- Export job rc9fea9a61223 queued, reused the finished pending GGUF (skipped conversion), showed phase `Registering in Ollama` progress 0.75, and succeeded with progress 1.0. The Ollama container start time stayed 23:22:09 before and after, an existing granite chat answered "Hello", and the Open WebUI administrator `/api/models` listed `qwen2.5-0.5b-instruct-test:latest`. The first attempt failed with a broken pipe while uploading an already stored blob; `register.py` now checks HEAD and skips the upload, retested successfully.
- NEORV32 measurement: `test-pt-full` scored 0.0098 and the `qwen2.5-0.5b-instruct` baseline 0.0065 on the new 40-question `neorv32-qa.jsonl` dataset (general_qa); the baseline temporary model was removed.

## 2026-12-18 19:45 CET — Test output, Debian package and fixture fixes

- The author's full opt-in run showed repeated status lines in a narrow terminal, fixture logs in the live progress,
  Debian package failures and two concurrency-era failures. The agent browser runs overlapped that run; the terminal
  cold-restart and browser workflow passed when run alone.
- Fast suite: 1025 OK, 83 skipped (the agent sandbox maps `fchown` EINVAL to PermissionError through a local
  sitecustomize shim because its docker group is unmapped; no repository file was changed by it).
- Debian package workflow: 2 OK in 51.6 s, building the package and passing the installed suite on Debian 12 and 13,
  including the Python 3.11.2 MCPO extraction fallback, the packaging files and the Luntu worker modules.
- Terminal workspace cold restart: 1 OK in 59.2 s with `RUN_TERMINAL_SERVER_TESTS=1 RUN_DOCKER_TESTS=1`.
- CPU model workflow: 6 OK in 152.8 s; fixture model logs did not appear in the test output.
- Browser workflow: 6 OK in 640.7 s after the removed `--check_model` fixture argument and the page-load retry.

## 2026-12-18 19:20 CET — Problem-fix round and follow-up checks

- Swift CPU worker end to end: 3 OK in 147.1 s. Luntu GPU end to end: 3 OK in 114.9 s on an RTX 4070 Ti SUPER.
  OpenLIT native administrator test: OK in 27.5 s with the rebuilt gate image.
- Luntu frontend in `node:22-slim`: `npm run check` and `npm run build` passed; `luntu_browser.py` against the mock
  passed 30 checks in light and dark mode, including the new memory-spill warning.
- Restore destinations with `RUN_OFFLINE_WHEEL_CHECK=1`: 4 OK in 8.6 s; restored real wheel caches resolved the test
  requirements offline in the source, standalone and system layouts.
- Digest check: a disposable Ollama 0.40.18 pull of `smollm:135m` listed digest `b0b2a461...` from `/api/tags`; its
  `manifests-v2/` link hashed to `b0b2a461...` while the legacy `manifests/` downgrade anchor hashed to `1f641746...`.
  The volume digest script now prefers `manifests-v2/` and defaults an untagged name to `latest` (unit test).

## 2026-12-18 17:45 CET — Luntu on the GPU: training, out-of-memory retry, batch estimate

- Scope: working tree on `llm-research` after commit 221e10c; NVIDIA GeForce RTX 4070 Ti SUPER (16 GB, driver
  610.88) under WSL2; worker `loaf/swift:gpu-check` built from the `loaf-swift-cuda` target (MS-SWIFT 4.6.2, torch
  2.14.0+cu130, EvalScope and `schema.py` present); `loaf/luntu` built by the test.
- `LuntuGpuEndToEndTests` (new, `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1`): 3 OK in 121 s, and 3 OK in 118 s after the
  estimate change. Implementation: the CPU test's class with the CUDA worker, variant `cuda` and `gpus = all`.
  Expected: the GPU probe reports the card; the full Luntu training (upload, plan, run, EvalScope evaluation, SSE,
  manifest, privacy) succeeds on the GPU; with a forced per-device batch of 8 of 3,000-token rows the first attempt
  ends in `torch.OutOfMemoryError` and each retry halves the batch and doubles the accumulation until a run succeeds.
  Observed: as expected; the automatic plan for the same job chose batch 1 x 8 accumulation.
- `LuntuCpuEndToEndTests` after the refactor into a shared base: 1 OK (CPU worker built by the test).
- Batch estimate (RUI-11) against measured peaks, Qwen2.5-0.5B-Instruct, bfloat16, 2048-token rows, gradient
  checkpointing, `swift sft` directly in the worker, peak `nvidia-smi` memory over the idle 1.6 GiB, MiB:
  LoRA batch 1/2/4: estimated 5250/8361/14583, measured 5160/9064/about 16500 (spilled to host memory); full batch
  1/2/4: estimated 10354/13465/19687, measured 7028/11902/about 20450. The per-sample cost was underestimated
  (measured 3.9 GiB LoRA and 4.8 GiB full against 3.0 GiB). After the change (16 instead of 10 bytes per logit in
  bfloat16) the estimates are 7030/11922/21705 (LoRA) and 12134/17026/26809 (full), all above the measured peaks;
  with 14270 MiB free the plan picks LoRA batch 2 and full batch 1.
- Finding: the WSL driver's system-memory fallback lets a too large batch run slowly instead of failing
  ([issue 26](../issues/issues.md)).
- Fast suite: 885 OK, 82 skipped.
- Not tested: more than one GPU, the browser walk on the GPU host (author test), models larger than 0.5B.

## 2026-12-18 15:35 CET — Luntu M0 on CPU in the rx namespace, independent audit

- Scope: working tree on `llm-research` after commit ef0c34e; experiment host (4 CPUs, 7 GB, no GPU); images
  `loaf/luntu:rx` (rebuilt), `loaf/swift:rx` (MS-SWIFT 4.6.2 with EvalScope and `schema.py`), `local/pw:rx`.
- Fast suite `../.venv/bin/python -m unittest discover -s tests -t .`: 859 OK, 78 skipped (186 failures at the
  start). Luntu tests in `loaf/luntu:rx`: 212 OK, 2 skipped (they need Docker on the host).
- `LuntuCpuEndToEndTests` (`RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1`): passed in 72 s, also after the audit fixes.
- Live deployment through the CLI, tiny model `trl-internal-testing/tiny-Qwen3ForCausalLM`: sign-in through the gate,
  upload, import from `data_dir` with the host file's SHA-256, SFT LoRA with a validation dataset (checkpoints 3 and 6
  with `eval_loss` and `test_general_qa`), manifest (RUI-14), SSE events, export command, `loaf research export` and
  `measure`, an online download job, cancel, refused arguments. Observed: worker `NetworkMode none`, read-only root,
  `CapDrop ALL`, `no-new-privileges`, 1000:1000, only the job's datasets read-only and its run folder; Luntu on
  internal networks only, no socket, uid 1000 with no capabilities; forged account headers and bad signatures 401;
  one account cannot read another's run, project or dataset.
- Browser: the training step of `workflow_browser.py` against the live deployment passed; `luntu_browser.py` against
  the mock passed before the last frontend edit (`eval {}`, eval loss in the chart), after which only `svelte-check`
  (0 errors) and the build ran. The full `test_browser_workflow` needs the GPU host.
- Backup: `research-datasets` imported into another namespace with an identical tree digest; `luntu` refused there and
  restored in its own namespace.
- Found and fixed during verification: runs over 60 s failed (docker wait timeout); `loaf run research` failed on a
  fresh namespace (missing `FOWNER` for the samples copy).
- Independent audit (AI review, not a qualified security review): flag injection through list values (shown to load
  a plugin in a sandboxed worker), lost cancel, symlink reads, submit/sync race, CPU fallback on a GPU host, samples
  replaced under running jobs, denylist gaps, docs errors. All fixed with tests; open items are issues 19 to 25.
- Not tested: GPU runs and autobatch on real GPUs, multi-account browser use, the release-executable import path.

## 2026-12-16 22:36 CET — Every suite with the new order and badges

- Scope: staged tree on `llm-research` after commit 151f2fa, exported to a separate folder with the shipped
  `config.ini`; RTX 4070 Ti SUPER; every opt-in switch on.
- `loaf test -v --badges`: 651 cases including 14 preconditions, 650 passed, 1 skipped, 27.5 minutes. The
  [test run record](testing.md) lists the suites; the README badges come from this run.
- Badges: a default run on a clean copy changed only CLI baseline. A fast test runs the update on the shipped README.
- Earlier runs of the day failed and led to fixes: the tools volume label (a product fault: imported MCPO tools were
  refused), stale opt-in tests, f-string syntax unknown to Python 3.11, and a volume that the model tests left behind.
- Project lookup observed with the active virtualenv: an empty folder used the checkout, a folder with another project
  used that one, and `--system` with `--project-dir` was refused.
- `loaf research list` named `/models/qwen2.5-0.5b-instruct`; the browser workflow chose it in the MS-SWIFT list.
- In the author's checkout `loaf test` fails one test, the settings table, because of the uncommitted
  `[research.training]` and `[research.ui]` settings.
- Open: one earlier browser run showed "No models available" right after the first sign-up. Three fresh starts and the
  final run did not repeat it, and the cause is unknown; failed runs now keep the container logs.
- Not tested: AMD ROCm hardware, the online profile in the browser workflow, an import of tools into an existing
  deployment with the older volume label (covered by a unit test only). No independent audit.

## 2026-12-16 20:37 CET — Whole workflow in a browser

- Scope: working tree on `llm-research` after commit 151f2fa; `tests/workflow_e2e.py` from an empty deployment in
  namespace `e2e` (removed afterwards), RTX 4070 Ti SUPER, offline profile, Playwright 1.66 Chromium.
- Passed, in about 8 minutes with cached images: first sign-up; chat with `granite-4.0-h-350m`, with a terminal command and a
  web search; two GPU trainings of `qwen2.5-0.5b-instruct` started in the MS-SWIFT form on files of `data_dir`; export of
  the newest checkpoint; `keep`; update. `ferry:latest` then answered from the second dataset and `ferry:v1` from the
  first, the list had one entry for each, and a user's access to `ferry:latest` survived the update.
- A third export as `Q4_K_M` left less data in Ollama's store than before it, so the replaced GGUF was deleted. Exports
  to a kept and to a downloaded model were refused. A removed version did not return after `loaf stop` and `loaf run`.
- The small chat model needed two attempts for the web search answer; the test allows three.
- `loaf test`: 625 cases, 552 passed, 72 skipped, 1 failed: the settings table test, because of the author's
  uncommitted `[research.training]` and `[research.ui]` settings.
- Not tested: the online profile, full-parameter checkpoints, models larger than 0.5B, an export that fails halfway on
  a live deployment. No independent audit.

## 2026-12-16 19:00 CET — Default ports and stored research web UI passwords

- Scope: working tree on `llm-research` after commit 151f2fa; fast suite only, no containers recreated.
- `loaf test`: 621 cases, 548 passed, 72 skipped, 1 failed: the settings table test, because of the author's
  uncommitted `[research.training]` and `[research.ui]` settings.
- By code review: the config export takes only its listed file suffixes, the source export leaves out `config/`, and Git
  ignores the passwords file.
- Not tested: the running deployment on the new ports.

## 2026-12-16 18:25 CET — Research web UI data folder and online mode

- Scope: working tree on `llm-research` after commit 151f2fa, through `loaf` in namespace `pubtest` (removed afterwards)
  with the CUDA image on the CPU.
- Observed: a 287 MB JSON Lines file (300,000 examples) and a CSV file in a subfolder loaded from `/data`, which refused
  writes; the caches took 555 MB on the volume and 32 KB of `/tmp`; Hugging Face was unreachable with `online = false`.
- With `online = true`: `yahma/alpaca-cleaned` and `HuggingFaceTB/SmolLM2-135M-Instruct` downloaded to the documented
  folders and survived `loaf restart research`; `/models` outside `hub/` refused writes; a two-step LoRA training with
  `/data/train.jsonl` saved a checkpoint, which `research list` marks as not exportable. Switching back removed the route
  out and the mounts. A missing `data_dir` stops with a message.
- Not tested: the browser form with these paths, GPU training on them, data larger than 287 MB. No independent audit.

## 2026-12-16 17:56 CET — loaf publish

- Scope: working tree on `llm-research` after commit 151f2fa. Live check in namespace `pubtest`: TensorBoard 2.22.0
  from `loaf/swift:latest` on `localhost` in a container without a network, Docker on WSL2.
- Observed: page, `/data/environment` and the 6 MB `index.js` answered 200 through the tunnel; it listened on
  127.0.0.1 only; a busy host port and a UI that does not run exit 1 with a message; Ctrl+C exits 0 and leaves no relay
  process in the container. The default deployment's UI kept its start time.
- `loaf test`: 619 cases, 546 passed, 72 skipped, 1 failed: the settings table test, because the author's uncommitted
  `config/config.ini` sets `[research.training]` and `[research.ui]` to `true`.
- Not tested: the UI's own "Start TensorBoard" button with the tunnel in a browser. No independent audit.

## 2026-12-16 11:22 CET — M1 author test walked in a browser; whole-program reviews

- Scope: working tree on `llm-research` after commit 9613e31 with the 10:30 changes. Five subagent reviews (AI
  reviews, not qualified or independent reviews): a code review of the checkpoint list, a live user-perspective walk
  of the §7 author test, line coverage, requirement traceability and a whole-program defect review.
- Live walk (09:58–11:19, namespaces `rx` and `rx2`, `swift_mode = cpu`, `run offline --cpu`, Playwright 1.57
  Chromium): steps 1–8 and 10 pass; the MS-SWIFT UI trained through the sign-in gate with the unchanged "Other params"
  (150 steps, about 22 min, training precision `float32`); `research list` showed a checkpoint every 30 steps with loss
  and `test_general_qa` (0.7368 at step 30, then 1.0000) while training ran; the UI container's start time was the same
  before and after both exports; measured 1.0000 (30 samples) against the checkpoint's 1.0000, and 0.6353 for an
  8-step run against 0.7433 at 5 samples. Open WebUI: the new user saw no model, after the grant only the export, after
  the revoke none; a second self-registration got 403. Step 9 failed as written: an export without `installers` in a
  source checkout did not build the launcher, and §7 named `ollama-offline` instead of the import's helper image
  `ollama-online`. With both worked around, both stores arrived in `rx2` with 9 and 263 files and `research list
  --namespace rx2` listed 11 checkpoints and both exports. The default deployment was untouched (start times).
- Fixed after the walk: export builds the launcher for every type selection (regression test fails without the fix);
  §7 names `ollama-online`, the UI's fields, buttons and accordions, `ferry-tuned:latest` and the access dialog;
  the guide gives the real path `output/<model>/v<N>-<time>/checkpoint-<step>`, the CPU precision and the log refresh;
  the checkpoint line shows `(eval_limit N)` beside the scores.
- Code review of the list: crash paths on odd `trainer_state.json` (deep nesting, non-list history, huge integers),
  a FIFO that blocked the list, a false "changed" marker above 16 MiB, LoRA/full shown for checkpoints that export
  refuses for other reasons, unbounded operator text. All fixed with tests; the script ran in `loaf/ollama-offline:rx`
  with the production options on a tree with a FIFO.
- Coverage (stdlib `sys.monitoring`, fast suite): 83.5 % of lines. Least covered: `swift/export.py` 0 %, `mcpo/runtime.py`
  24 %, `swift/gate.py` 46 %, `testing.py` 60 %, `locks.py` 70 %, `signing.py` 70 %. Ranked gaps in issue 15.
- Traceability and defect review: opt-in tests and the release and Debian checks still called the removed `backup` and
  `restore` (fixed, not run: they need Docker); a gate accounts line with a regex-valid but unusable hash failed at
  sign-in (now refused at start); a superscript digit in a run folder crashed `research list` (fixed); dead constants
  and functions, stale comments and messages (fixed); the swift build context gained a `.dockerignore` (cached build
  checked). Findings that need the author are issues 1–18.
- Suite: 616 tests, 72 opt-in skips, all others pass (`loaf test --badges`).
- Not run: GPU and the CUDA worker; the Docker, Debian and release suites after their command fix; gate expiry,
  logout and the 429 limit in a browser.

## 2026-12-16 10:30 CET — Checkpoints in research list; author-test workflow

- Scope: working tree on `llm-research` after commit 9613e31: `loaf research list` with the web UI's checkpoints,
  next-command hints of `research list`, `export` and `measure`, the proposal's §7 author test. The author's default
  deployment was not touched.
- Implementation: a read-only, network-less container of the offline Ollama image walks `ui/` and reads each
  `checkpoint-N/trainer_state.json` and `args.json`; loaf prints path, what `research export` makes of it (the export
  worker's own rule: `tuner_type`/`train_type` and `adapter_config.json`; a path that `checked_checkpoint` refuses),
  base model, step, last loss, last `test_*` scores with their step, and exports made from it. The SHA-256 of the
  trainer state is compared with the export manifest's.
- Expected: a real MS-SWIFT checkpoint is listed with its step, loss and both EvalScope scores; malformed files,
  ten or more runs and operator-made folder names neither break nor garble the list; hints keep `--namespace`.
- Observed: unit suite 615 tests, 72 opt-in skips, all others pass (`loaf test --badges`, 21 s). The CPU worker gate
  `test_evaluation_in_training_and_the_measurement_of_the_export_run_offline` (images `loaf/swift:rx`,
  `loaf/ollama-offline:rx`, MS-SWIFT 4.6.2) passed in 79 s with the new checks: step 2, tuner `lora`, base
  `/models/tiny`, `test_general_qa` and `test_general_mcq` read from the real checkpoint, and its trainer-state
  SHA-256 equals the export manifest's. `loaf research list` in a scratch project copy (namespace `rx`) printed the
  empty hints, then a synthetic volume's checkpoint with "exported as" through Docker; the volume was removed.
- §7 setup block: with an uncommitted checkout it writes nothing (the checkout's `config.ini` stayed unchanged); with
  a clean copy `loaf status` showed namespace `loaf-rx`, packaged defaults plus the copy's `config.ini`, optional
  services skipped. MS-SWIFT 4.6.2 checked in the image: the web UI appends "Other params" after its own arguments,
  so `--eval_steps 30 --save_steps 30` win; default batch size 1 and `split_dataset_ratio` 0.
- Audit (auditor subagent, fresh context; AI review, not a qualified review): forgeable scores next to the release
  decision, LoRA/full label differing from the export's rule, hints without `--namespace`, run order v10 before v2,
  a malformed file breaking the list, `eval`/`runs`/`logs` pruned outside run folders and a depth limit of 4, scores
  of an earlier step unmarked, and the §7 copy differing from the working tree. All fixed and covered by tests.
  The author approved the EXP-6 amendment for the checkpoint listing.
- Not run: GPU, the CUDA worker, the browser steps of the author test, the full M1 walk with the new list.

## 2026-12-15 10:45 CET — M1 gate live on CPU; fast default test run

- Scope: working tree on `llm-research` after commit 2c74577, project copy from `git archive` in namespace `rx`
  (`swift_mode = cpu`, research training on, web UI `manual` on 7871, Open WebUI on 3101, optional services off,
  `--cpu`). No GPU adapter was visible in WSL (`nvidia-container-cli`: "no adapters were found"). The author's default
  deployment was not touched.
- Unit suite: 610 tests, 72 opt-in skips, all others pass, 22 s. The slowest default test took 5.4 s
  (`test_every_workflow_can_use_the_current_directory`), mostly measuring the host's default deployment; in its own
  namespace it takes 1.4 s and runs with `RUN_DOCKER_TESTS=1` (`test_package` 32 tests, OK). The slowest default tests
  now take about 0.8 s. The standard groups report no opt-in skip.
- At a terminal (`script`): `loaf test` and a direct unittest discovery pass (610 and 609 cases, 72 skips); before
  the fix, `test_export_and_import_need_a_terminal_or_yes` failed there or waited for an answer.
- Workflow: `build`, `download models`, `research ui-account`, `run offline --cpu`, `run research` (gate and UI
  healthy). Gate: unauthenticated `/` and a wrong password 401, the right password sets `loaf_research_ui_loaf-rx` and
  serves the UI.
- Training in the UI container with the guide's evaluation arguments on the shipped `ferry-facts.jsonl` and
  `ferry-qa.jsonl`: 4 steps scored `test_general_qa` 0.2259 at checkpoint (16 tokens) and 0.0546 measured through Ollama
  (512 tokens); with matching generation settings 0.2165 against 0.0546, the difference being one short answer ("T5."
  against "T5.0") of 3 samples. 40 steps (learning rate 5e-4, batch 4, 17 min) reached train loss 0.35 and scored 1.0
  at the checkpoint and 1.0 measured on the Q8_0 export (10 samples).
- `research export` stopped and restarted chat serving on CPU in 111 s; the UI container's start time stayed the same,
  and a running training survived `loaf stop offline` and `run offline`. `research list` showed checkpoint, chat model,
  GGUF SHA-256, "served by Ollama" and the latest score.
- Release through the Open WebUI API on a fresh `chats` volume: first sign-up is admin, a second self-registration 403;
  the new user sees no model and gets "Model not found"; after the administrator's grant through
  `/api/v1/models/model/access/update` the user sees and chats with `ferry-tuned` only; an empty grant list hides it
  again while the administrator still sees it.
- Audit (same model, fresh context, desk review; not a formal independent review): author test steps 9 (export with
  the UI running, missing helper image for the import namespace) and 3 (evaluation count) would have failed or
  misled; wrong MOD IDs; untracked `ferry-qa.jsonl`; stale research wording in README, research and configuration
  guides. All fixed, except `docs/architecture.md` and RUI-6, which need the author.
- Not run: CUDA worker and GPU training, the browser steps of the author test, export/import of the research stores
  (last checked 2026-12-14), the Docker-gated suites.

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
- Expected: the M0 gate in the [research backlog](../proposals/llm-research/todo.md#m0--working-prototype).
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
  [Research backlog](../proposals/llm-research/todo.md#p02--local-accounts-and-ownership) ·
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

- Scope was the [P1.1 residency requirement](../proposals/llm-research/todo.md#p11--offline-selectable-backend).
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
