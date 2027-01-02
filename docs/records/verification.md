# Verification record

[Project overview](../../README.md) · [Verification guide](../specification/testing.md)

Automated suite reports from `loaf test --badges` are in the
[test run record](testing.md).

Older entries use the current command and project names in examples.

[Older entries](archive.tar.gz)

## 2027-01-02 03:40 CET — v0.18.0: all test parts on the release working tree, fixes of the run, test images

- Scope: the v0.18.0 release state (Lotse in Luntu, test selection and faster end-to-end tests, latest upstream images,
  the image pin notice, the docs under `docs/loaf`, `docs/luntu` and `docs/lotse`), plus the fixes of this run and the
  `Test images` step of `loaf test` (VER-4, [proposal](../proposals/test-images.md)).
- Environment: WSL2, Python 3.13.2 (`data/.venv`), NVIDIA RTX 4070 Ti SUPER; a fresh local deployment from `loaf build`
  of the release commit's working tree. The tests ran against that working tree and these locally built images, not
  against the release artifacts (wheel, standalone executable, Debian package).
- Observed: `loaf test all --badges` (2027-01-02 02:10, [test record](testing.md)) ran 1879 cases in 1 h 39 min: 1873
  passed, 2 skipped, 2 failed. After the fixes below, only the affected tests were rerun: 225 tests of the touched
  modules (native accounts, restore destinations, Docker, config, gate, documentation, package, readiness, deployment)
  and, after the `loaf test` change, 488 tests of the changed runner and test modules, `loaf test docker test_debian`
  (7/7, both images from the build cache before the suite) and `loaf test network test_mcpo` (6/6). `loaf test`
  (baseline) passed 1709 of 1709. ruff and both mypy runs are clean. The Docker and Baseline badges and the record
  were updated by hand for these reruns.
- Findings: ClickHouse 26.12 has no shell and refuses unknown settings, so OpenLIT's ClickHouse never became healthy:
  its schema is now SQL for `clickhouse docker-init`, the health check uses `clickhouse local`, and OpenLIT's former
  `system_log` block is gone. The offline wheel check backed up the tests folder instead of the checkout, so it fell
  back to the requirements of an installed Debian package; it backs up the checkout now.
- Findings on the runtimes: the ETA came from 102 entries measured before the faster tests (power loss 86 min instead
  of about 3.5 min) and from image builds after a cleared build cache (browser `test_1` 1030 s instead of 54 s). Stale
  entries are now replaced by their next sample, and images build in their own step after the baseline.
- Skips: the ROCm recipe (`ollama/ollama:0.40.26-rocm` not pulled) and the schema of the worker image (`loaf/swift:rx`
  not present). Not run: `--fresh-runtimes` for the cpu, gpu, browser and power-loss parts, and a cold build of the
  kept swift and dataprep test images; AMD hardware.

## 2027-01-01 23:50 CET — License review of the images and the release build (moved from the guides)

- Scope: the assessment in [Commercial use](../loaf/commercial-use.md) (release build: standalone executable, wheel,
  Debian package; release workflow; default deployment recipes; locally built images) and the hand-over reading in
  [Images and licenses, section 4](../loaf/images.md#4-passing-images-on-what-to-do-and-what-to-leave-out).
- Checked on 2027-01-01 against Local AI Ferry v0.18.0 and its images, as the guides stated until this entry (commits
  `f7d7e25` and `9e70701`). Not checked: `loaf/ollama` in `full` mode and the ROCm variant.
- The guides no longer name a release or date; this record does. Repeat the review when a pin or a recipe changes
  the image contents, and add an entry here.

## 2026-12-29 03:23 CET — Count of the running commands beside Activity

- Scope: the number beside Activity in the sidebar. Environment: Node 24.24.0 and Playwright containers, no network, fixture server.
- Expected: running and waiting commands are counted, and the number goes when none is left.
- Observed: right for none, one running, one running with two waiting, and one queued; `svelte-check` is clean, and the steps for
  the sidebar pass in light and dark. The walk of the control center stopped once in light at a timeout of the Help tool; that
  step passed when repeated, with and without the change. Skips: the other steps in dark, and a deployment with a rebuilt image.

## 2026-12-29 03:10 CET — Export and promotion of checkpoints of downloaded models

- Scope: EXP-2, EXP-4, EXP-6 for base models below `/models/hub`, and the isolation of the backup tests.
- Environment: WSL2, Python 3.13.2 (`data/.venv`), `loaf/swift:latest` (CUDA variant, on the CPU, no network) with the changed
  scripts mounted over those of the image, temporary folders and a tiny Qwen3 model with a `loaf-download.json`.
- Expected: a LoRA checkpoint of a download exports and becomes a research model; the download itself exports; a changed file
  of the base model is refused.
- Observed: the scripts of the image gave both reported errors; with the change the two exports and the promotion passed.
  The fast suite ran with 1746 tests, ruff and both mypy runs are clean.
- Findings: `test_a_queued_restore_keeps_the_permissions_of_its_account` stopped the running default deployment during the first
  run of the suite; its services were started again and are healthy. With a recording `docker` in its place no test sends a stop
  any more. `test_guard` failed once in that run on a ResourceWarning of an unclosed database and passed in two repetitions.
- Skips: tests with Docker, GPU, browser and catalog; an export from Luntu's page with a rebuilt image.

## 2026-12-29 02:56 CET — Notes of a release draft from a signed tag

- Scope: the notes and the title of the drafts of `release.yml` and `gitea-release.py`.
- Environment: WSL2, Python 3.13.2 (`data/.venv`), a temporary repository and GnuPG key.
- Expected: the notes of a signed tag as they were written, without the signature.
- Observed: `test_release` reads the format from both files and gets the notes unchanged; `test_inventory` and
  `test_documentation` OK, ruff clean. The format gives the notes of the real tag v0.17.0 without a signature.
- Skips: a run of the release jobs; the next release tag is the first one.

## 2026-12-29 01:38 CET — v0.17.0: collections of datasets, evaluation on many datasets, all test groups on the merged state

- Scope: collections, the dataset picker, evaluations on up to 200 datasets (RUI-21), the pace of System resources, and the
  merge with the Presets page, the Hub search and the delete of downloads.
- Environment: WSL2, Python 3.13.2 (`data/.venv`), NVIDIA RTX 4070 Ti SUPER; images built from the merged state in the namespace
  `rc17` (`LOAF_TEST_TAG=rc17`); Node 24.24.0 and Playwright containers without network against the fixture server.
- Expected: a benchmark of many small files stays one line, each dataset gets a score of its own, one that fails keeps the
  others, and text and questions are not mixed in one evaluation; no regression in any test group.
- Observed: `loaf test --badges` with every group passed 1757 of 1757 tests without a skip in 1 h 59 min, with the power loss
  tests, the offline wheel check (`RUN_OFFLINE_WHEEL_CHECK=1`), the ROCm recipe and the schema of the worker image
  (`LOAF_TEST_SWIFT_SCHEMA_IMAGE`). Every part of `luntu_browser.py` passed in light and dark; `svelte-check`, ruff and both mypy runs are
  clean. 5 of the 18 files of `vincentkoc/tiny_qa_benchmark_pp` were read as `text-label` with the right rows.
- Findings: the Secrets step of `luntu_browser.py` typed two addresses in a row, and the reload after the first lost the second;
  it waits for the page now. 27 fast clicks on links all reached their page. The evaluation request had kept the former single
  `dataset_id`; it takes `dataset_ids` only.
- Findings of the first run (1747 passed, 2 failed, 7 skips, testing record 23:10): `test_luntu_presets` could not load on a plain
  Debian without `aiohttp`, and the browser workflow used the dataset selection that the picker replaced. Both are fixed. The
  workflow alone then failed once while images were built beside it: the chat had 2.3 tokens per second with a full swap.
- Finding of a real worker: every evaluation of questions failed since f724b72, because `evaluate.py` took the pair of
  `measure.dataset_type` as the name of the format; the tests replaced that call. Fixed with a test. A tiny model then got a score
  for each of three benchmark files, as text and as questions through Ollama and EvalScope (no GPU, no network).
- Skips: none in the suite. An evaluation of several datasets started from Luntu's page, and AMD hardware.

## 2026-12-28 22:35 CET — Presets page, Hub search for datasets, deletable downloads, loading placeholders

- Scope: the integrated working tree after f724b72: the evaluation view by training, the Presets page with editing and folding
  (RUI-27), the Hub link and suggestions with sizes and the delete of downloads through the command guard (RUI-28), and the
  loading placeholders (RUI-29).
- Environment: WSL2, Python 3.13.2 (`data/.venv`), Node 24.24.0 and Playwright containers without network against the fixture
  server at `/luntu/`; the guard's helper script against a disposable volume `loaf-dltest-research-datasets`.
- Expected: no regression in the modules that cover the changed files; presets refuse unknown arguments and built-in names and
  save nothing then; a download is deleted only by `m.edit`, only as a whole folder inside `hub/`, never while a job uses it, and
  Activity lists it; placeholders keep the walk's loading checks working.
- Observed: the badge run of the groups that failed before passed earlier the same day on f724b72 with the evaluation view
  (1717 tests, 15 skips, testing record 15:44). On the integrated state 672 unit tests passed (`test_luntu_presets`,
  `test_luntu_backend`, `test_luntu_runner`, `test_guard`, `test_commands`, `test_training`, `test_proxypolicies`,
  `test_dockerproxy`, `test_luntu_gate`, `test_documentation`, `test_package`, `test_requirements`; 6 skips); ruff, mypy, mypy
  for the containers and `git diff --check` clean; `svelte-check` 0 errors and 0 warnings, build passed; the full
  `luntu_browser.py` walk in light and dark passed with 1208 checks. The guard helper removed a download folder, kept the others
  and refused a link and a missing name. The default Luntu runs the built image.
- Skips: `test_browser_workflow` runs in the following badge run of all groups on the merged state, with the dataset
  collections of the other session. A placeholder seen while System → Models loads is not checked in a browser. Two earlier
  walks of a developer stopped in the Secrets step with a `Page.goto` timeout: two typed addresses in a row reload the page and
  the second is lost; a test race, fixed in the walk with the merge.

## 2026-12-28 14:30 CET — Evaluation of one training with a comparison of its steps

- Scope: the view *By training* of the Evaluation page and its final comparison.
- Environment: WSL2; Node 24.24.0 and Playwright containers without network, against the fixture server, whose training
  `datasheet-assistant-03` now has scores of all three steps on shared datasets, with one gap and one tie.
- Expected: only the steps of the chosen training, the oldest first; differences to the start and to the step before in the
  direction that is better; gaps and ties are named.
- Observed: `svelte-check` clean, build passed, `test_documentation` OK. Every part of `luntu_browser.py` passed in light and
  dark; after the last corrections the walk, `large_deployment` and the training chain steps were repeated and passed.
- Skips: a rebuilt `loaf/luntu` image and results of a real evaluation worker. No Python code of Luntu changed.

## 2026-12-28 13:37 CET — Evaluation display with few and many results

- Scope: the Evaluation page, the Evaluate stage of a training, the Checkpoints page and the checkpoints of a job.
- Environment: WSL2; Node 24.24.0 and Playwright containers without network, against the fixture server. `api/mock/scale` now
  holds a step with 24 checkpoints and 40 evaluations on several datasets.
- Expected: results are ranked in the direction that is better, unknown metrics are shown, and every page stays short.
- Observed: `svelte-check` clean, build passed, `test_documentation` OK. Every part of `luntu_browser.py` passed in light and
  dark. In the first run of seven parts at once, `secrets` (both themes) and `account_panel` (dark) timed out while loading;
  their group passed when repeated with less load.
- Skips: a rebuilt `loaf/luntu` image and results of a real evaluation worker. No Python code changed.

## 2026-12-28 13:20 CET — Recipe picker by phase with GPU memory

- Scope: `RecipePicker.svelte`, `recipes.memory`, `GET /api/recipes`, the recipe tables of the research guide.
- Environment: WSL2; Node 24.24.0 and Playwright containers without network, against the fixture server.
- Expected: for every recipe and offered size the batch plan fits at the shown memory and not 2 MiB below it; any typed size
  gives a value with at most three significant digits; what exceeds the GPU is marked.
- Observed: `test_luntu_autobatch`, `test_luntu_backend`, `test_luntu_runner` (5 skips) and `test_documentation` OK.
  `svelte-check` clean, build passed. `luntu_browser.py`: all steps passed in light and dark before the size field was added;
  with it the project walk, `training_chain` and the closing checks passed (597 checks). Interpolated sizes differ by at
  most 0.3 % from the direct calculation.
- Observed, not from this change: `test_package` fails because the installed package holds an older `THIRD_PARTY_NOTICES.txt`.
- Skips: a rebuilt `loaf/luntu` image, `tests.test_browser_workflow`, and measured memory of real trainings at these sizes.

## 2026-12-28 05:49 CET — v0.16.1: shared system deployment, lock and folders for the group

- Scope: v0.16.1: `locks.lock_file`, `Deployment.guard_folders`, `luntu.package_context`, `snapshots.take` and
  `backups.delete_folder`.
- Environment: WSL2 with `fs.protected_regular=2`; a disposable container with an empty `/var/lib/loaf` of mode 3770 and
  three real users without capabilities: UID 1000, the guard's UID 0 and UID 1001, all in the `docker` group.
- Expected: each of them takes the lock, copies the settings, prepares Luntu's image build and writes a log after the others.
- Observed: v0.16.0 failed 8 of 17 steps, the first with the reported message; with the fix 17 of 17 pass. `test_locks`,
  `test_backups`, `test_package`, `test_commands`, `test_setup`, `test_cli_dispatch`, `test_transfer`: OK. Ruff and mypy clean.
- Observed, Debian package: `test_debian` 3 of 3 (Debian 12 and 13). The same steps with the built package installed in a clean
  Debian 13, and the refused deletion of another user's export: as expected. `test_guard`, `test_release`,
  `test_inventory` and `test_host_commands`: OK.
- Skips: a running Luntu of a system deployment, because the test host's `/var/lib/loaf` belongs to the author; the browser
  walk, because no page changed.
- Timestamp: 2026-12-28 05:49 CET

## 2026-12-28 05:07 CET — v0.16.0: exports by purpose, passwords, read-only project for the guard

- Scope: the working tree of v0.16.0: the entry of 2026-12-27 22:10 in the [development record](development.md).
- Environment: WSL2, Python 3.13, Docker 26.1.5, Compose 2.26.1, disposable namespaces; browser walk on the fixture server with
  Playwright and Chromium, light and dark. No test used the default namespace.
- Expected: every suite passes; an export opens only with its password; an interrupted transfer loses nothing; a taken-over
  command guard cannot write the code that the owner runs.
- Observed, whole run before the guard's project became read-only: 1651 tests with *Research and training*, OK (100 skipped);
  browser 1088 of 1088, offline 259 of 259; `test_transfer_failures` 21, `test_interrupted_import` 13, `test_transfer` 110,
  `test_docker` 47, OK.
- Observed, after it: every test module that uses the changed code (1084 tests), `test_interrupted_import` 13,
  `test_transfer_failures` 21 and `test_docker` 48 with Docker, OK; browser offline 259 of 259, and online the first 307 checks
  with the Models page. The author's own `loaf test`: 1655 tests, OK (639 skipped, *Research and training* among them).
- Observed, live guard: in its container 7 writes to a checkout, its Git hooks, `data/.venv` and `data/` ended with
  *Read-only file system*; 4 containers that mount them writable, one through a link, were refused. An image build, an export,
  its verification and the restore of settings and of Luntu's volume worked, and the host's lock excluded the guard.
- Observed, power loss: `test_power_loss` reset a virtual machine 4 times during an import and 4 times during an export; the
  data was complete each time.
- Observed, Debian: `test_debian` 3 of 3 (Debian 12 and 13). Ruff, both mypy runs and `svelte-check` without findings.
- Fixed while testing: a test of the option order failed on terminals of 100 columns and more; a full disk printed a second
  error of Python's gzip writer.
- Observed, GitHub on `a93c7a7`: **Verify** failed on Python 3.10 with 5 errors of `test_inventory`, whose set-up used
  `enterContext` of Python 3.11; 3.11, 3.13, Ruff and mypy passed. Fixed in the test and repeated on Python 3.10.22: OK.
  **Vulnerability scan**: no critical finding with a fix in the lock files; the images are in the
  [dependency inventory](../issues/dependencies.md#d33-development-checks).
- Observed, after `loaf export` stopped printing the password: `test_transfer` 111 and the modules of the command line, secrets,
  packaging and documentation, OK.
- Skips: the rest of the online walk after the last change; the full 8 resets for each transfer; jobs on a GPU.
- Timestamp: 2026-12-28 05:07 CET

## 2026-12-27 20:45 CET — Messages without Docker access

- Scope: `dockeraccess.py` and its callers. Environment: WSL2, Python 3.13, a scratch project, no deployment used.
- Expected: one message that names the cause and the remedy, and no build attempt.
- Observed: with a test socket of the group `docker` that refuses everybody, `build`, `run` and `stop` ended with the
  session message; without a daemon, `build` said that Docker is not running. Fast suite: 1618 tests, OK (100 skipped).
- Skips: an account outside the group was tested with mocks only.
- Timestamp: 2026-12-27 20:45 CET

## 2026-12-27 20:35 CET — Merged accounts, copies, worker variants, new container names

- Scope: the working tree: the entry of 2026-12-27 20:35 in the [development record](development.md).
- Environment: WSL2, Python 3.13, system-wide Docker, disposable namespace `pxt` with images built from the tree; browser
  walk on the fixture server with Playwright 1.66 and Chromium. No test used the default namespace.
- Expected: no import changes an administrator; ordinary accounts are merged; every change leaves a copy; a variant switch
  keeps the guard; renamed services replace the old containers.
- Observed, fast suite: 1615 tests, OK (100 skipped). Ruff and mypy without findings. Browser: 1044 of 1044 checks, offline 259 of 259.
- Observed, accounts: after an export, the administrator was renamed, one account demoted and one deleted. Restoring in
  Luntu and `loaf import luntu --replace` on the host each kept the administrator, restored the permissions of the demoted
  account and added the deleted one blocked. The first attempt merged nothing; that was the fault fixed in this cycle.
- Observed, copies: account changes on the host, a saved setting and an export each wrote one; `loaf config export` wrote
  both kinds and refused an existing file and `loaf config import` of an `.ini` file.
- Observed, variants: `cuda-slim` built (9.31 GB) and `cpu` (2.51 GB); switching offline to a built variant worked, to
  one that is not built was refused, deleting `cpu` worked, and the guard container stayed the same.
- Observed, names: a deployment with the old containers started with `loaf-pxt-luntu-ui-1` and `loaf-pxt-luntu-gate-1`; the
  old ones were removed and the sign-in page answered.
- Observed, Docker: `test_transfer_failures` 21 of 21; `test_docker` 47 of 47; `test_debian` 3 of 3 (Debian 12 and 13).
- Observed, catalog: every example list resolves to pinned files at Hugging Face. No model was downloaded.
- Skips: training, generation and export jobs on a GPU (Docker had no NVIDIA runtime when last checked), so the VRAM
  figures of the research lists are estimates; a real power loss; the containerd image store; the vulnerability scan.
- Timestamp: 2026-12-27 20:35 CET

## 2026-12-27 18:50 CET — Online default, setup card, socket proxies and the improvement steps

- Scope: the working tree after v0.15.0: both entries of 2026-12-27 in the [development record](development.md).
- Environment: WSL2, Python 3.13, system-wide Docker, disposable namespace with images built from the tree; browser walk on
  the fixture server with Playwright 1.66 and Chromium, light and dark, 1280 and 420 px. No test used the default namespace.
- Expected: every suite passes; offline, no build can be started and the pages say why; a guard command never ends the
  guard; the proxies refuse what their client does not need.
- Observed, fast suite: 1608 tests, OK (100 skipped). Ruff, mypy and `svelte-check` without findings.
- Observed, browser: the new steps passed in both themes. The whole walk: 1032 of 1032
  checks, offline 259 of 259. Before, the check of the sliding sidebar failed on a busy host, at v0.15.0 too: it measured a
  280 ms animation after a fixed wait. It now holds the animation; with the CPU overloaded it passed 6 of 6 runs.
- Observed, image builds from Luntu: with an uncached base the guard's build failed on the registry's token; after the fix
  MCPO was built, upgraded and pinned to another release through the guard. Pulling an image by tag → refused.
- Observed, live guard: `image.build` and `images.build` offline → refused; after `mode.set` online a build ran. Two
  configuration applies kept the same guard container. `docker exec` into a proxy → refused.
- Observed, Docker: terminal restart, backup and offline/connected tests, 6 import failure tests → OK. `tests.test_debian`: 3 tests, OK
  (Debian 12 and 13, before the base image pull and the GPU messages were added).
- Not passed here: 1 test of `test_docker` and 2 of `test_docker_native_accounts`, which need `:latest` images that this
  host does not have.
- Skips: Docker with the containerd image store (this host uses overlay2), Ollama on the GPU (Docker had no NVIDIA
  runtime), training and export jobs with the MS-SWIFT image, the
  vulnerability scan itself and a tagged release build.
- Timestamp: 2026-12-27 18:50 CET

## 2026-12-23 15:56 CET — v0.15.0 release checks

- Scope: the working tree of v0.15.0: Luntu for large deployments, Help tool and guide, approved requirements RUI-20,
  RUI-25 and RUI-26, README proposals, version bump.
- Environment: WSL2 host with an RTX 4070 Ti SUPER, Python 3.13.5, `loaf/luntu:latest` built from the tree.
- Expected: the fast suite passes, and a person can still train, export, update and remove a model in the new pages.
- Observed: `loaf test --badges -v` → 1524 tests, OK (89 skipped); CLI baseline 1434/1434. The browser workflow
  (`RUN_BROWSER_TESTS=1`, `tests.test_browser_workflow`) in a disposable namespace → 6 of 6 passed in 521 s: two trainings
  in Luntu, their exports, and answers of the trained models in Open WebUI, a kept version and a removed one included.
- Skips: the other opt-in groups; their badges keep the run of 2026-12-23 09:45. The browser badge was not refreshed.
- Timestamp: 2026-12-23 15:56 CET

## 2026-12-23 15:45 CET — Luntu for large deployments, Help tool and guide

- Scope: all changed pages of Luntu's frontend, the `project` field of checkpoints, `tests/luntu_browser.py`.
- Environment: WSL checkout, Python 3.13, `RUN_DOCKER_TESTS=0`; production build of the frontend on the fixture server,
  Playwright 1.66 image with Chromium, Firefox and WebKit; light and dark theme; windows of 1280, 800 and 420 px. No
  deployment of the default namespace was used.
- Expected: all earlier checks of the browser walk still pass; with 47 trainings and 507 checkpoints every page stays below
  3200 px (Configuration and Guide 5000 px) without horizontal overflow; the Help tool never triggers the clicked element.
- Observed: `npm run build` and `svelte-check` without errors or warnings. The whole browser walk in 22 parts → 0 failures;
  the Help tool also in Firefox and WebKit, the large deployment also in Firefox. Page heights at 1280 px before → after:
  Checkpoints 50,284 → 1,287, Evaluation 30,309 → 1,280, Jobs 15,859 → 1,891, Publish to Chat 12,252 → 1,814, Exports
  5,683 → 1,100, Data stage 5,132 → 1,426, Activity 3,000 → 1,237, System Models 2,463 → 1,556. The import and the training
  step of `workflow_browser.py` were walked on the fixture server up to its chat template question.
- Fast suite, one process per module: 1523 tests, 89 skipped, 1 failure: `test_root_readme_links_every_guide`, because the
  README does not link the untracked `docs/proposals/improvement-initiatives.md`, which is not part of this change.
- Found and fixed: hidden table headers widened the page at 420 px; the training title wrapped; the test of the YAML editor
  took the plan request of the change before it on a busy host.
- Skips: evaluation on a GPU, the opt-in Docker groups, screen readers. Training and export on a GPU: see the entry above.
- Timestamp: 2026-12-23 15:45 CET

## 2026-12-23 10:50 CET — Hugging Face picker and GGUF companion filter

- Scope: `models.gguf_file` auxiliary GGUF filtering; `luntu/workers/hub.py`; runner `/hub/models` and `/hub/files`;
  Luntu `/api/hub/*` and `m.download` permission; System → Models autocomplete, variant selector, canonical source and
  auxiliary info; guard model downloads through the online worker; index-based research weight filtering; security
  alert triage; requirement RUI-5 and architecture wording.
- Environment: WSL checkout, `data/.venv`, Python 3.13, `RUN_DOCKER_TESTS=0`; live Hugging Face API check of
  `ggml-org/Qwen3.5-4B-GGUF` metadata; Svelte 5.61.1 compiler check of the edited page.
- Expected: companion `mtp`/`mmproj` files never select or block the main quantization; lookup endpoints require
  `m.download`, online mode and a short-lived network-enabled probe with no mounts or devices; UI lists variants and
  auxiliary files only and sends the existing `OWNER/REPO:QUANT` source.
- Observed: `tests.test_models` (59), `tests.test_luntu_runner` (162, 5 skipped), `tests.test_luntu_backend` (207),
  `tests.test_guard` and `tests.test_commands` (46), `tests.test_launcher.HelpTests` (7),
  `tests.test_documentation` (11) passed; full fast suite
  `RUN_DOCKER_TESTS=0 ../data/.venv/bin/python -m unittest discover -b -s tests` → 1523 tests, OK (89 skipped). Live
  worker lookup returned variants BF16/Q4_K_M/Q8_0 and draft/projector auxiliaries for `ggml-org/Qwen3.5-4B-GGUF`.
  After the security changes `tests.test_vault` and `tests.test_launcher` passed (76 tests); the stage script passes
  `node --check`. Open CodeQL stage URL/XSS alerts are fixed for the next scan; Pillow and logging alerts are dismissed.

## 2026-12-23 10:30 CET — v0.14.0 verification

- Fast suite: `cd python-package && RUN_DOCKER_TESTS=0 ../data/.venv/bin/python -m unittest discover -b -s tests`
  → 1510 tests, OK (89 skipped).
- Full opt-in run `loaf test --badges -vv` with all `RUN_*_TESTS=1` (RTX 4070 Ti SUPER, Python 3.13.5):
  1522 tests, 6 failures, 4 errors, 3 skipped. Causes and reruns of only the failed tests:
  - Luntu CPU/GPU end-to-end (4): the test's guard container lacked its key files; with the files mounted, plus test
    updates for the export `rule` field, shorter OOM rows and the runner's uid 1000 → all 4 pass.
  - `test_dockerproxy` (2): module teardown deleted the shared sources folder under `loaf test`; recreated per
    module entry, PyYAML optional → pass.
  - `test_package` workflow preview: test still wrote `dist/` (CFG-9) and expected 2 config files → passes.
  - `test_debian` setUpClass: README title check expected `# Local AI Ferry`; build script and package check fixed →
    2 tests pass on Debian 12 and 13.
  - Browser workflow step 6: bare `loaf run` now starts Luntu only; the test uses `loaf run last` → class of 6 passes.
  - Open Terminal `test_restart_applies_both_apt_settings_to_new_chat_containers`: the tagged `loaf/luntu:latest`
    predated `loaf.dockerproxy`, so the runner proxy could not start; after `loaf build luntu` → passes (1 test, 35 s).
- Live checks in disposable namespaces: encryption (no plain value in the settings database after sealing,
  password per reveal, host-only reset, restarts without password), SFT→DPO chain, template choice, cancel/resume,
  stop texts and plain `loaf run`; runner proxy refused 12 forbidden requests and ran a template worker.
- Independent audit (security and data loss only): no confirmed blocker; F1, F2, F4–F9 fixed, F3 partly fixed
  and recorded in Issue 32.

## 2026-12-22 10:45 CET — Release v0.13.1 preflight

- Full non-Docker suite with the patch version: `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src
  ../.venv/bin/python -m unittest discover -s tests -t . -q` → 1289 tests, OK (88 skipped).
- `loaf build --dry-run` against the existing pre-v0.13.0 Luntu image passed with the fallback fix.

## 2026-12-22 10:40 CET — Older Luntu image settings compatibility

- `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src ../.venv/bin/python -m unittest -q
  tests.test_config.StoreBackendReadTests` → 4 tests, OK.
- Full non-Docker suite after the fix → 1289 tests, OK (88 skipped).
- Local `loaf build --dry-run` against the pre-existing `loaf/luntu:latest` image and default volume printed the
  build plan instead of raising `StoreError: unknown method`.

## 2026-12-22 10:20 CET — Release v0.13.0 preflight

- Full non-Docker suite: `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src ../.venv/bin/python -m unittest
  discover -s tests -t . -q` → 1288 tests, OK (88 skipped).
- Debian package / standalone Docker check locally: `RUN_DOCKER_TESTS=1 PYTHONPATH=src ../.venv/bin/python -m
  unittest -v tests.test_debian` → 2 tests, OK. It builds the standalone executable, release wheel and Debian package;
  installs on Debian 12 and 13; each container's installed `loaf test --badges` ran 1288 tests, OK (333 skipped); and
  purge passed.
- GitHub Verify run `51020137573` on commit `5bc080a` passed Python 3.10, 3.11 and 3.13: Docker-free suite, Debian
  12/13 package install, and wheel smoke test; Python 3.10/3.11 skipped the Docker Debian build by design.
- Source checkout, wheel, standalone and Debian package behavior verified through those runs: packaged `luntu.ini` and
  `cli.ini` present, system/project overrides applied only when selected, no host settings mirror, and dry-run works
  without a Docker CLI when no settings database exists.
- Not run: opt-in GPU, browser, catalog, terminal/MCPO workflow, or full release handoff suites in this session.

## 2026-12-22 09:55 CET — Rename configuration sections

- Scope: documentation and records for the `luntu.ini`/`cli.ini` section rename (no source or test edits).
- `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src ../.venv/bin/python -m unittest -q tests.test_config
  tests.test_research tests.test_training tests.test_terminal_server tests.test_mcpo tests.test_transfer`
  → 286 tests, OK (8 skipped).
- `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src ../.venv/bin/python -m unittest -q tests.test_documentation
  tests.test_setup` → 62 tests, OK, 0 skipped. `test_documentation` validates every `config.SECTIONS` key and value
  against the shipped INI fixtures.
- Full non-Docker suite after the docs changes:
  `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src ../.venv/bin/python -m unittest discover -s tests -t . -q`
  → 1287 tests, OK (88 skipped).
- `tests.test_requirements` passed (15 tests) after updating the stale setting names and the RES-1/RUI-1 statements
  in `docs/specification/requirements.md`.
- A grep of current guides found no `[webui]`, `[terminal_server]`, `[web_search]`, `[research.training]`,
  `[research.ui]` or `[insight.*]` setting references outside the intentional rename table in `docs/loaf/upgrade.md`.
- No Docker, GPU, browser or badge run was performed; `docs/records/testing.md` was left unchanged.

## 2026-12-22 09:20 CET — Configuration moves into Luntu's settings database

- Scope: the approved configuration split across source, packaging, tests and guides. The change split
  `config.ini` into `luntu.ini` and `cli.ini`, removed the host `.loaf-settings.ini` mirror and CLI configuration
  editing/sync, made host reads use the read-only Luntu backend, and updated restore, setup, Debian packaging, docs
  and records.
- Final full non-Docker suite on the integrated change:
  `cd python-package && RUN_DOCKER_TESTS=0 PYTHONPATH=src ../.venv/bin/python -m unittest discover -s tests -t . -q`
  → 1287 tests, OK (88 skipped). An ignored stale `python-package/src/local_ai_ferry.egg-info` metadata directory
  was removed from the local environment before the final run.
- Targeted checks passed for config/setup/deployment/launcher/cleanup/debian/requirements/packaging/signing
  (219 tests, 2 skipped), backend/transfer/secrets/commands/guard/readiness (569 tests, 6 skipped), and
  documentation (8 tests). The new read-only backend probe tests in `tests.test_config` passed (2 tests).
- A repository grep found no remaining `config.ini`, `config.local.*`, `.loaf-settings.ini` or CLI configuration-sync
  references in current guides outside historical records, issues, proposals and the architecture specification.
- No Docker, GPU, browser or badge run was performed. `docs/records/testing.md` was left unchanged because the
  development process writes it only from `loaf test --badges`.

## 2026-12-22 08:44 CET — Hermetic test defaults and release key URL template

- Full default suite with poisoned temporary content in the checkout's `config/config.ini`, `config/models.ini` and
  `config/mcpo.json`: 1289 tests, 88 skipped, OK; the real preferences were restored afterwards.
- The same default suite after the test/config/docs changes: 1289 tests, 88 skipped, OK.
- Release-template checks cover `%RELEASE%` expansion (with build suffix stripped), `file://` URLs and HTTPS-only
  validation. No Docker, GPU, browser or badge run was performed for this follow-up.

## 2026-12-22 04:15 CET — CLI/Luntu parity and MS-SWIFT training types

- Working-tree targeted suites (`tests.test_luntu_backend`, `tests.test_luntu_runner`, `tests.test_commands`,
  `tests.test_guard`, `tests.test_research`, `tests.test_documentation`, `tests.test_completion`,
  `tests.test_swift_export`): 402 tests, 5 skipped, 2 pre-existing failures from the unrelated uncommitted
  `config/models.ini` entry adding `qwen2.5-3b-instruct` (`test_commands` restore preview and `test_guard` missing
  defaults). New focused tests cover ownership, cleanup, runner admin, `research api` dry-run/multipart and
  `register.py` non-live history.
- A temporary copy with the shipped `config/models.ini` (excluding build/dist/egg-info) passed full fast discovery:
  1289 tests, 88 skipped, OK.
- UI in a disposable copy: `svelte-check` 0 errors and 2 pre-existing warnings, and the Vite production build passed;
  Playwright layout checks at 1280 px and 780 px found no page overflow or console errors, and the checked-in
  `parity_controls` step (17 assertions) passed against the mock earlier. `node --check` passed for the mock server and
  system modules.
- The `research api` helper transport was exercised against a disposable local server (GET, JSON POST and multipart
  fields/files). No default namespace changes and no GPU models were used.
- Audit/verification follow-ups were resolved: APT flag propagation, multipart injection and NUL path handling,
  rebuild-preview no-cache, strict API quantization, cross-account ownership gaps, cleanup terminal/reserved/race
  protections, recipe overrides, backup verify errors, documentation boundaries and the final low mock drift; the
  pre-existing Svelte/TypeScript errors in DatasetGeneration and the training page were fixed.
- Not run in this session: opt-in Docker and GPU suites and a Debian package build.

## 2026-12-22 02:00 CET — Luntu-only first start across channels

- Affected modules: `tests.test_transfer`, `tests.test_secrets`, `tests.test_integrations`, `tests.test_launcher`,
  `tests.test_documentation`, `tests.test_research`, `tests.test_config`, `tests.test_commands`,
  `tests.test_deployment` — 266 tests ran, all passed except the pre-existing `test_commands` model-restore case
  caused by the unrelated working-tree `config/models.ini` entry.
- `tests.test_launcher` passed 36/36 with an absolute `PYTHONPATH`.
- Full default fast suite: `RUN_DOCKER_TESTS=0 ../.venv/bin/python -m unittest discover -s tests -t . -q` from
  `python-package` — 1272 tests, 2 failures (`test_commands` and `test_guard`), both from the unrelated uncommitted
  `config/models.ini` addition of `qwen2.5-3b-instruct`; 88 opt-in skips. No Debian container build or live Docker
  run was executed in this session.


## 2026-12-22 01:50 CET — Luntu sample dataset removal

- `tests.test_luntu_backend` (167 OK) and `tests.test_luntu_runner` (124 OK, 5 skipped) pass after removing
  `/datasets/samples`, the settings-layer dataset copy, sample mount/path rules and sample UI origin.


## 2026-12-22 00:50 CET — Guard/runner security mitigations

- Full fast suite: `RUN_DOCKER_TESTS=0 .venv/bin/python -m unittest discover -s python-package/tests -t python-package -q`
  (run from `python-package` with `../.venv/bin/python`) — 1271 tests OK, 88 skipped (opt-in Docker/GPU/browser/etc.).
- Combined affected modules: `tests.test_guard`, `tests.test_backups`, `tests.test_luntu_backend`,
  `tests.test_luntu_gate`, `tests.test_luntu_runner`, `tests.test_secrets`, `tests.test_restore_secrets` — 398 tests OK,
  5 skipped; `tests.test_models` — 57 OK after the `CHOWN` capability change for research imports.
- Covered by new/updated tests: actor-token issue/verify, expiry/tamper/account mismatch, guard account binding and key
  renewal, gate token forwarding and forged `X-Loaf-*` stripping, Luntu guard/runner token forwarding, runner job
  permission/account/cancel/rename/delete/export checks and read-only bearer endpoints, host-file sources-root
  containment and symlink escape refusal, backup-inspect backup-folder containment, invalid dataset preview redaction,
  per-account sign-in lockout and clear-on-success, audit trail contents without secrets, password policy, non-root
  promotion/rename helper template and e2e fixture actor wiring (e2e Docker cases skipped here).
- Not run: opt-in Docker/GPU/browser suites; Svelte type-check (web/node_modules absent). Residual architectural risk:
  the guard still holds the Docker socket and writable project/config/backup mounts by design, so guard compromise is
  host-root equivalent; recorded in issues/issues.md.

## 2026-12-21 23:40 CET — Optional test speedups and parallel runner

- Unit: `tests.test_testing_runner` 16 OK (parallel overlap, fixture/fixed-order serialization, failures/skips/badges,
  captured logs, `jobs=1` and validation), `tests.test_package` 39 OK (including `LOAF_TEST_JOBS` validation),
  `tests.test_config` 44 OK, `tests.test_mcpo.McpoDefinitionTests` 23 OK, `tests.test_terminal_server` unit classes
  31 OK, `tests.test_documentation` 8 OK, `tests.test_launcher` 36 OK.
- Optional workflows individually: MCPO workflow 1/1 in 73.4 s (previously ~90-100 s); OpenLIT accounts 1/1 in
  28.2 s; Open Terminal cases all passed individually: local network 9.73 s, runtime APT 15.43 s, restart APT
  32.16 s, cold restart 59.35 s, chat APT 26.21 s, host network 10.86 s, backup 19.67 s (sum 173.4 s vs ~198.6 s
  before).
- Combined CLI run `RUN_TERMINAL_SERVER_TESTS=1 RUN_MCPO_TESTS=1 .venv/bin/python -m loaf test -v`: 1265 tests in
  175.2 s; MCPO 1/1 and Open Terminal 7/7 passed, fast groups passed except two pre-existing `config/models.ini`
  failures below. The optional MCPO + Open Terminal batch ran concurrently on 2 workers in ~130 s of that run (the
  fast suite took ~45 s), versus ~299 s sequential for those two groups alone before the changes.
- Full fast `loaf test`: 1258 tests, 1168 ok, 88 skipped, 2 failures. Both failures are from the unrelated working-tree
  change that commented out the `qwen2.5-0.5b-instruct` entry in `config/models.ini`: `test_commands` expected the model
  in the restore preview and `GuardHttpTests` expected it among missing defaults. No failures involved the changed
  runner, MCPO, terminal or config paths.
- No test-owned containers, networks, volumes or tagged images remained after the optional runs (the pre-existing
  `mcpo-test-5dfa04f15925` images were left untouched). Not run: full GPU/browser/Debian optional suites in this
  session.

## 2026-12-21 23:25 CET — Release flow test

- Full tagged `scripts/build-release.sh v0.12.0 ... --full-licenses` in a temporary clone produced all assets plus
  `loaf-signing-key.pem`; `sha256sum -c SHA256SUMS` passed and no private key remained.
- `release_handoff.py` source side passed setup, build, download, `run offline --cpu`, authenticated chat, export and
  asset verification; the nested DinD cold destination could not start containers on this WSL host because the host
  Docker cgroup v2 is in threaded mode.
- The run uncovered a real flow bug: `loaf run offline` on a fresh deployment started only Luntu. `switch_mode` now
  starts the enabled chat profile when no chat service is running; `tests.test_launcher` (36 OK) passes and the source
  handoff then reached the cold destination.


## 2026-12-21 22:50 CET — Generation status in the training Data section

- Changed Luntu Svelte UI files only (`trainings/[id]/+page.svelte`, `DatasetsPanel.svelte`, `DatasetGeneration.svelte`);
  generation/prepare runs no longer count as Train steps and the project run list feeds the shared generation status
  line. Frontend toolchain remains absent, so Svelte check/browser tests were not run; Python suites unaffected.


## 2026-12-21 22:35 CET — Host-path uploads in the dataset Upload section

- Unit/API: guard `/host/file` staging test and Luntu API JSON-host-path uploads for a JSONL dataset and a tar archive
  source pass, including missing/relative/forbidden path cases and cleanup of staged files; full
  `test_luntu_backend`, `test_backups.GuardBackupTests` and `test_documentation` passed.


## 2026-12-21 21:10 CET — Adaptive GPU memory guard and auto-batch estimate

- Unit: `tests.test_luntu_autobatch` 33 OK, including quantized-base estimate floor, packing example, per-GPU memory
  fractions, and `after_oom(cause=...)`; `tests.test_luntu_runner` (new template env test and `SpillingDocker` memory
  guard retry) and `tests.test_luntu_backend` 163 OK passed. No real GPU run was available in this session.


## 2026-12-21 21:00 CET — Luntu frontend build fix

- `npm run check` (svelte-check) reported no errors and `npm run build` succeeded in `node:22-slim` after fixing the
  `$derived` type syntax, the missing release ternary fallback, the `CommandBody` type in `Offer.svelte`, and adding
  `replaces` to the confirmation `Question` shape (pre-existing mismatch).


## 2026-12-21 20:55 CET — Training page Data stage and navigation

- Changed Luntu web UI files only (`DatasetsPanel.svelte`, `routes/datasets/+page.svelte`, training project page).
  Frontend toolchain (`node_modules`) is absent; existing browser selectors (`dataset-sources`, `datasets-table`,
  `training-title-input`) were preserved, and Python suites are unaffected.


## 2026-12-21 20:47 CET — Generalized Luntu offers

- Changed Svelte/TypeScript UI files only (`Offer.svelte`, `offers.ts`, `app.svelte.ts`, `CommandBar.svelte`,
  `DownloadBox.svelte`, `DatasetGeneration.svelte`, `DatasetSources.svelte`, `TrainStep.svelte`, `RunDetail.svelte`,
  `+layout.svelte` and page files). Frontend toolchain (`node_modules`) remains absent, so Svelte type check and browser
  suite were not run; Python suites are unaffected.


## 2026-12-21 20:40 CET — Ollama start offer on model-delete failure

- Changed Luntu web UI files only (`app.svelte.ts`, `CommandBar.svelte`, `offers.ts`, `ServiceStartOffer.svelte`,
  `routes/models/+page.svelte`). The Svelte type check and browser suite need the frontend toolchain, which is not
  installed in this checkout (`node_modules` absent); Python regression suites were not affected by this UI-only change.


## 2026-12-21 20:32 CET — Export/backup inspection and aliases

- Unit: `InspectionTests` (folder, archive file, report, CLI, missing/broken paths, guard mount fallback),
  `GuardBackupTests.test_the_inspect_route_reads_any_host_path_and_needs_s_view`,
  `TransferTests.test_backup_and_restore_aliases_export_and_import`, `HelpTests` (new inspect command), and the rest of
  `test_backups` passed.


## 2026-12-21 20:21 CET — `loaf config` running check and header

- Unit: `ConfigSyncTests` checks the local source when no container runs despite a stale copy, the database source
  while Luntu runs, the version/Python/installation-channel line, file entries indented one per line, the blank line
  after the source list, and local set/dry-run; `test_documentation` passed.

## 2026-12-21 20:17 CET — `loaf config` source reporting and local set

- Unit: `ConfigSyncTests` (database source, local source ignoring a stale copy, local `set` writing `config.local.ini`,
  `set --dry-run` naming the file without writing), `test_setup`, `test_documentation`, `test_commands` and
  `test_deployment` passed (117 tests).

## 2026-12-21 19:47 CET — Setup local override files

- Unit: `test_setup` (setup creates comment-only `config.local.ini` and `models.local.ini`, config and model files
  still load defaults, local settings reach `config.layer_texts`), `test_config`, `test_models`, `test_documentation`,
  `test_deployment`, `test_commands` and `test_requirements` passed.

## 2026-12-21 19:40 CET — Release signing key and Debian package verification

- Targeted fast suites (`test_config`, `test_documentation`, `test_release`, `test_signing`,
  `test_signing_executable`, `test_requirements`): 83 tests OK.
- Full tagged build (`scripts/build-release.sh v0.12.0 ... --full-licenses`) from a temporary committed clone of the
  changed tree produced `loaf-signing-key.pem` beside the wheel, Debian package, source archive, executable and
  `SHA256SUMS`; `sha256sum -c SHA256SUMS` passed, the Debian package's embedded public key matched the asset, and no
  private signing key remained in the build or output directories.
- The built Debian package passed `debian_package_checks.sh` (package install, system deployment, installed suite and
  purge) in clean `debian:12-slim` (Python 3.11.2) and `debian:13-slim` (Python 3.13.5) containers; 1226 tests OK in
  each. Not run: GitHub/Gitea hosted workflow execution and the disconnected handoff container.

## 2026-12-21 18:55 CET — Audit, browser coverage and optional suites

- Quick suite first: `loaf test -v` — 1137 passed, 88 skipped (optional groups disabled).
- Optional suites part by part: Model catalog 1/1; Docker and Debian package workflows 41/41 (after fixing
  installed-package launcher assumptions); MCPO workflow 1/1; Open Terminal workflows 7/7; CPU workflow 6/6; GPU
  workflow 6/6; Research worker workflow 12/12; Browser workflow 6/6 (with terminal/server retry and run-status wait).
- Mock browser UI: `luntu_browser.py --control-only` passed 293 checks; full light/dark walk passed.
- Final full run: `loaf test --badges -v` with `RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 RUN_GPU_TESTS=1
  RUN_CATALOG_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1 RUN_MCPO_TESTS=1 RUN_BROWSER_TESTS=1` — 1239 tests, OK (3 skipped),
  1673 s; README and all six SVG badges updated. `docs/records/testing.md` retains the two earlier failed full-run
  records for the terminal flake and browser training wait before those fixes.

## 2026-12-21 14:17 CET — Backup info popup and richer backup list

- Unit: `ListingTests` checks the new `details` summary, item list and image tags without hashing; relevant Python
  suites passed 162 tests (6 skipped).
- Frontend/image: rebuilt `loaf/luntu` and restarted Luntu; browser test extended for the Info popup and richer rows.
- Not run live: the browser screenshot test (no browser harness run here).

## 2026-12-21 14:09 CET — Backup progress bar, stages and probe-based total ETA

- Unit: `test_transfer.ProgressTests` covers stage/text percentages, total ETA and a config backup reporting stages
  through the callback with a mocked probe; combined relevant suites passed 164 tests (6 skipped without aiohttp).
- Shell probe check: `probe_backup_rate(4)` ran the 2 MiB tar+gzip backup and extract on this host.
- Live: rebuilt and restarted `loaf/luntu` with the progress changes.

## 2026-12-21 13:58 CET — Backup no-space and stuck pause; lock only Luntu's database restore

- Unit: `test_backups`, `test_transfer`, `test_commands`, `test_restore_secrets` passed (162 tests, 6 skipped without
  aiohttp); added coverage for the Luntu-only lock scope, rollback inside that lock, no pause on backup creation,
  and the re-index failure clearing the pause.
- Live: rebuilt and restarted `loaf/luntu`; a `backup.create` of config and luntu from the guard succeeded in 1 s
  (folder created, then deleted), the backup preview reports that it carries the standalone launcher, and the guard
  has `TMPDIR=/prj/local-ai-ferry/exports`. The stuck WebUI recovered after restarting the app before the fix.
- Not verified live: a full restore of the `luntu` type with the new lock and an actual failed-backup UI recovery
  (unit-tested only).

## 2026-12-21 13:47 CET — Backup limits: rollback, settings database, launcher, git and Buildx

- Unit: `tests.test_backups` (42, 6 skipped without aiohttp), `test_transfer` (94, including volume restore script
  tests), and `test_commands`, `test_guard`, `test_restore_secrets` (34, 9 skipped) passed. A combined run of
  `test_backups`, `test_transfer`, `test_commands` and `test_restore_secrets` passed 160 tests with 6 skips.
- Shell checks: stash/rollback/commit scripts against temporary volume folders for all/paths modes, subpath inode
  preservation, restore cleanup keeping the hidden handover and `ui`.
- Package check: `python:3.12-slim-trixie` apt cache offers `docker-buildx` 0.13.1+ds1-3, `docker-cli`,
  `docker-compose` and `git` 2.47.3.
- Not verified live: rebuilding `loaf/luntu` with the launcher/git/buildx packages, a full Luntu restore with live
  guard, and an MCPO re-lock from inside the rebuilt guard.

## 2026-12-21 13:27 CET — Dataprep releases, Activity popup, leftovers and stopping Luntu

- Unit: `test_packagelocks`, `test_commands`, `test_guard` (incl. `GeneralSwitchTests`, `NewPermissionTests`),
  `test_dataprep`; `loaf test` 0 failed (88 skipped); documentation tests passed.
- Frontend: check 0/0, build passed; browser walk exit 0 with new checks: Activity description and popup with x,
  leftovers popup, dataprep releases lock and reset, MCPO release box, Luntu stop warning with restart command and the
  stopped page, dataset preview x at the far right.
- Live (developer `dpx`, cleaned up): default dataprep build (docling 2.159.1, Data-Juicer 1.6.4, gitleaks 8.30.1);
  re-locks of gitleaks 8.30.0, Data-Juicer 1.6.3, Docling 2.158.0 and a build with them. Leftovers read-only on the
  default deployment: 14 untagged images 4.95 GB naive, 574 MB freed.
- Default deployment: Luntu rebuilt and restarted; through the guard: admin received `x.backups`, leftovers and backups
  views answer, the Luntu stop preview names `loaf --project-dir /prj/local-ai-ferry --namespace= run luntu`.
- Not verified live: running the Luntu stop and the restart command.

## 2026-12-21 12:53 CET — Backups in Luntu, /luntu/ path, telemetry and MCPO versions

- Unit: `tests.test_backups` (38), `test_commands`, `test_guard`, `test_luntu_gate`, `test_luntu_backend`
  (`BackupPauseTests`), `test_transfer`, `test_mcpo` (`McpoLockTests`), `test_config` passed; `loaf test` 0 failed
  (88 skipped); `tests.test_documentation` passed.
- Frontend: `npm run check` 0 errors, 0 warnings; build passed. Browser walk against the fixture server: 501 checks,
  exit 0, including the part tree (defaults, partial group, requires both ways, unavailable part), create, delete,
  restore with the pause screen and reload, Operator/Viewer read-only, MCPO release box and the x closes.
- Live (developer, throwaway namespaces, cleaned up): `bkptest` backup folder outside the project; create config+luntu,
  restore luntu (ledger replaced), restore with chat running (stopped and started again; API 200 → 503 → 200; gate
  restore-status while paused), delete, `../project` refused. `lockt`: `mcpo_version = 0.0.20` re-locked and built,
  offline refusal without lock, telemetry built with the default pin.
- Default deployment: Luntu image rebuilt and restarted; `/luntu/` redirects to `/luntu/login`, `/luntu/health` 200,
  restore-status answers without a session; the guard mounts `exports/` at its host path.
- Not verified: a backup carrying the launcher and the `installers` part from inside the guard.

## 2026-12-21 12:13 CET — Luntu sidebar, close buttons and deletable research models

- Frontend: `npm run check` 0 errors, 0 warnings; build passed. The browser walk (light, dark, control center, accounts)
  passed with exit 0, with new checks: About starts folded, the selected job's single x close, the dataset preview
  closes with its x, the red trash can on research models deletes one through the confirmation, and a Researcher has
  no delete.
- `loaf test`: 0 failed (88 skipped); documentation and backend tests passed. Luntu rebuilt and restarted in the default
  deployment.

## 2026-12-21 11:51 CET — Deletable uploaded dataset sources

- Backend: `ArchiveSourceTests.test_an_uploaded_source_is_deleted_and_its_datasets_stay` (409 while prepare is queued,
  200 afterwards with the folder gone, 403 for a host folder, 404 on a second delete) passed.
- Frontend: `npm run check` 0 errors, 0 warnings; the build passed. The browser walk against the fixture server
  (light and dark, control center, theme checks) passed with exit 0, including the red trash can on the uploaded source
  only and the row disappearing after the delete.
- `loaf test`: 1146 cases, 88 skipped, 0 failed. Luntu image rebuilt and restarted in the default deployment.

## 2026-12-19 17:45 CET — Luntu polish and every opt-in suite

Linux with Docker Compose 2.26.1 and an NVIDIA GPU. Each opt-in suite first ran alone.

- Frontend: `svelte-check` without errors or warnings, build passed. `luntu_browser.py` against the fixture server: 457
  checks in the light and dark theme.
- Fast suite: 1144 cases, 88 skipped, none failed.
- Alone, after the repairs of the [development record](development.md): catalog, acceleration and Compose, native
  accounts, MCPO, the Debian package on Debian 12 and 13, terminal server, CPU and GPU models, MS-SWIFT, Luntu end to end
  on CPU and GPU, and data preparation passed.
- Browser workflow, 6 of 6: chat with terminal and web search, two trainings in Luntu, export, update beside a kept
  version, deletion of the replaced GGUF (it failed before the fix), removal and restart.
- The independent audit of the working tree reported 8 findings. The reserved model name, broken archives, the folder
  limit and the preset confirmation were fixed with tests where they change behavior; the specification wording, deleting
  uploaded sources and the remaining guides are open for the author.
- Full run with every option: 1158 cases, 3 skipped, none failed; see the [test run record](testing.md).
- Not covered: AMD ROCm and Windows.
- Follow-up: `loaf stop` leaves one anonymous volume of the SearXNG image (8 KB) per start.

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

- Scope: the 20 steps of the [author test](../proposals/done/llm-research/author-test.md) on the RTX 4070 Ti SUPER (WSL2)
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
