# Test images: build before the suites, measure apart from the tests

[Project overview](../../../README.md) · [Verification guide](../../specification/testing.md) ·
[CLI reference](../../loaf/cli-help.md#test) · [Requirements](../../specification/requirements.md#12-verification) ·
[Test selection](test-selection.md)

2027-01-02 · **Senior system engineer decision, with the author's decisions of 2027-01-02** ([below](#author-decisions)).
Implemented in v0.18.0: `testing.py` (the Test images group), `runtimes.py` (estimate hygiene), the declarations in the
test modules, VER-1 and VER-4 in the [requirements](../../specification/requirements.md#12-verification) and the
[Test images](../../specification/testing.md#test-images) section of the verification guide. The findings below are those
of the planning, made while `loaf test all --badges` ran; [As built](#as-built) lists where the implementation differs.

## Author decisions

The author's answers of 2027-01-02 to the [questions](#questions-for-the-author):

1. **Kept images.** Between runs, keep only the test images of deployment images that an administrator can enable on
   Luntu's Images page: the MS-SWIFT worker in its CPU and CUDA variants and the document preparation (items 7, 8 and 5).
   The hash-tagged browser and power-loss images stay kept as before (items 1 and 4). Every other test image, such as
   Luntu's (item 6, always part of a research deployment) and the Debian and ROCm ones, goes at the end of each run.
2. **Order.** Build the test images after the baseline part, so that the fast baseline tests report first, before the
   first suite that needs an image.
3. **Wording.** VER-4 and the `testing.md` wording are approved, adapted to 1 and 2. The power-loss capability score
   is re-derived from the current measurements: the small profile takes about 213 s in all, `--full` about 382 s.
4. **Release.** It lands in v0.18.0.

## The author's order

> Build all necessary images (for the selected test suites) before the test suites in loaf test, so that the runtimes
> therefor are not included in the tests.

## What was found (verified, read-only)

| Finding | Evidence |
| --- | --- |
| A warm BuildKit cache makes the browser project's `loaf build` 2.8 s; a cold one 862.7 s | `/var/tmp/loaf-browser-workflow-timings.log`: 2027-01-01 14:27 `loaf build 2.8 s`, `test_1_deployment_starts 53.8 s`; 2027-01-02 01:37 `loaf build 862.7 s`, `test_1 1029.6 s` |
| Cross-namespace builds hit the cache: the browser namespace is random on every run, and the warm run still took 2.8 s | `test_browser_workflow.py:145` (`browser-{token_hex(4)}`), timings above |
| The fixtures of the 2027-01-02 run hold the builds | `data/runtimes.json` (saved 02:10:55): `DataprepCpuTests.setUpClass` 788 s, `LuntuGpuEndToEndTests.setUpClass` 1386 s, `LuntuCpuEndToEndTests.setUpClass` 361 s, `test_1_deployment_starts` mean 415 s (last 1030 s) |
| The old mean-only entries were **blended**, not replaced. 123 test entries now have a mean outside their own `[min, max]`, together 54.7 min above their last sample. This, not the builds, is most of the "two hours" ETA | `PowerLossTests.test_an_import_…` mean 2180.6 s, last 0.0008 s; `test_a_finished_export_is_complete` mean 1765 s, last 213 s. The small power-loss profile took 213 s in all (`/var/tmp/loaf-power-loss.log`). Before the save: 102 entries without `runs`; after it: 2. `runtimes.sample` counts a bare mean as one run (`runtimes.py:117-124`), and `save_measurements` folds it with weight 0.75 (`testing.py:258-287`) |
| Samples of failed tests are folded into the means | `OpenLITNativeAdministratorTests.test_native_admin_…` failed (`data/tests/failed.json`); last sample 0.9 s, mean 61.8 s |
| Upstream bases that `FROM` names are not host images here; they live only in the build cache | `docker images`: no `ollama/ollama`, `python`, `vllm` image; build cache 26.65 GB in 270 records; Docker 26.1.5, overlay2, `default` builder, 787 GB free |
| The daemon uses local images as `FROM` bases, but a finished tagged image is no cache for its own rebuild | `basepull.py:1-4` (the guard's builds find pre-pulled bases on the host); the author's observation after `docker builder prune -af` |
| Side finding: 5 tags `loaf/*:test-apt-restart-49ab…` were left after the run (VER-1) | `docker images` at 02:14; made by `test_terminal_server.py:1529-1535`. Maybe left by an earlier interrupted run; check after the next run |

## Inventory: what the tests build or need today

Part names as in `testgroups.py:73-82`. "Kept" means the image stays until `loaf clean`, recorded in
`data/tests/cache/*.image` (`cleanup.py:206-222`).

| # | Image | Built by (today) | Tag, life | Needed by (part) | Handling in this plan |
| --- | --- | --- | --- | --- | --- |
| 1 | Playwright browser | `docker build -` of `DOCKERFILE`, `test_browser_workflow.py:38-42`, in `start_browser` `:201-209`, called from `test_1` `:281` | `loaf-workflow-browser:HASH`, kept | `BrowserWorkflowTests` `:133` (browser) | test image, kept; a builder function that skips when the tag exists |
| 2 | Browser deployment images | `loaf --project-dir P build` in `test_1` `:282`, with `SETTINGS` `:46-65` (Luntu, terminal, online, SearXNG) | `loaf/*:browser-XXXX`, removed by `loaf docker rm all` `:171` | same | **warm-up**: the same `loaf build` in a throwaway project and namespace, then its images go. `test_1` keeps its `loaf build` (the user workflow) and hits the cache |
| 3 | Upstream bases of 2, e.g. `ollama/ollama:0.40.26` | pulled by BuildKit during 2 | build cache only | same | covered by the warm-up |
| 4 | Power-loss system disk | `build_image(image_tag())`, `test_power_loss.py:79-107` (pulls `debian:13-slim` `:93`), from `setUpClass` `:113-118` | `loaf-power-loss:HASH`, kept | `PowerLossTests` `:110` (power-loss) | test image, kept; reuses `build_image` |
| 5 | Document preparation | `docker build` with two lock contexts, `test_dataprep.py:564-571`; `rmi` in `tearDownClass` | `loaf/dataprep:test-PID`, per class (built twice) | `DataprepCpuTests` `:611` (cpu), `DataprepGpuTests` `:616` (gpu) | test image, kept (author decision 1), shared |
| 6 | Luntu (runner test) | `build_images`, `test_luntu_runner.py:3271-3276` | `loaf/luntu:test-TOKEN`, per class (built twice) | `LuntuCpuEndToEndTests` `:3549` (cpu), `LuntuGpuEndToEndTests` `:3554` (gpu) | test image, one per run, shared |
| 7 | MS-SWIFT worker, CPU | `test_docker_swift.py:153-158` and `test_luntu_runner.py:3277-3281` (`TARGET` `:3236`) | `loaf/swift:test-xxxx`, per class (built twice) | `SwiftCpuEndToEndTests` `:176` (cpu), `LuntuCpuEndToEndTests` (cpu) | test image, kept (author decision 1), shared |
| 8 | MS-SWIFT worker, CUDA | `test_luntu_runner.py:3280` (`TARGET` `:3557`) | `loaf/swift:test-TOKEN`, per class | `LuntuGpuEndToEndTests` (gpu) | test image, kept (author decision 1) |
| 9 | Debian dependency images | `dependency_image`, `test_debian.py:47-53`, per image in `:126-137` (`apt-get` from the internet on a cold cache) | `loaf-test-debian:{12,13}-PID`, per test | `DebianPackageTests` `:57` (docker) | two test images |
| 10 | ROCm recipe | `test_acceleration.py:286-295`; skips unless `ollama/ollama:0.40.26-rocm` is local | `loaf-test/ollama-rocm:recipe`, per test | one method (docker) | test image on the method, only when its upstream is local |
| 11 | MCPO | `compose build mcpo` in its namespace, `test_mcpo.py:757`, timeout 240 s | `loaf/mcpo:NS`, per test | `McpoWorkflowTests` `:731` (network) | warm-up |
| 12 | Thin derived images | `test_luntu_runner.py:3283-3290` (schema layer), `test_mcpo.py:758` (helper), `test_terminal_server.py:1667` (a rebuilt provisioner, the subject of the test) | per test | as listed | **stay in the tests**: seconds, and 1667 is what the test verifies |
| 13 | Deployment images `loaf/*:latest` (`LOAF_TEST_TAG`) | not built by tests; `local_image_precondition`, `docker_support.py:76-92` | the author's `loaf build` | `test_docker` `:467`, `:502`, `:586` (docker); `test_docker_gpu` `ModelWorkflow` `:125`, `MODEL_GPU` `:101` (cpu, gpu, browser); `test_docker_native_accounts` `:74`, `:145`; `test_terminal_server` `:1203-1229`; `test_mcpo` `:733`; `test_docker_swift` `OLLAMA_IMAGE` `:34` | **stay preconditions**, not built (decision 5) |
| 14 | Synthetic import image | `docker import`, `test_transfer_failures.py:600-615` | per class | `DockerImportFailureTests` (docker) | stays: no build |
| – | Not an image: the release package | `scripts/build-release.sh`, `test_debian.py:64-79` | per class | `DebianPackageTests` | out of scope |
| – | Not images: model downloads | `test_docker_gpu.download_granite`, Hugging Face in `test_luntu_runner.py:3262-3265`, `test_browser_workflow.cached_models` | | | out of scope. The same mechanism can take them later |

## Decision

1. **A `Test images` phase inside the runner.** `testing.run_selected` runs it after the `Test Precondition` group and
   the baseline part, before the first suite that needs an image (author decision 2; first planned: before the first
   suite). It builds only the images that the selected tests declare, deduplicated, one at a time, and
   never beside a suite. It runs in the runner, not in `cli.run_tests`, because discovery and selection happen in the
   runner (`testing.py:1228-1260`) and the builders live in the test modules.
2. **Declared beside the test, like preconditions.** A test class or method names its images with a decorator,
   `@images(SWIFT_CPU, LUNTU)`, which sets `loaf_images`. The collector reads the method, then the class, as
   `part_of` does (`testgroups.py:120-122`). The image objects (`TestImage`) are defined in the test module that owns
   the recipe. Shared ones go in the module that other tests already import from: `test_docker_swift` holds the
   workers and `IMAGE_OVERRIDES` today. `testgroups.py` stays the table of groups and parts.
3. **One code path: a memoized `ensure()`.** `TestImage(name, build, *, requires=(), keep=False, remove=None,
   available=None)`. `ensure(owner)` builds once per process under a lock and returns the reference. It honours the
   existing override variables (`LOAF_TEST_DATAPREP_IMAGE`, `LOAF_TEST_SWIFT_*_IMAGE`). The phase calls `ensure()`
   for each image, and the fixtures call the same `ensure(cls)` in place of their inline `docker build`, so during
   `loaf test` they return at once. Without a phase (a class that forgot its declaration, a nested run), `ensure()`
   still builds and notes the build (decision 7). A failed build is stored: every later `ensure()` raises it again at
   once, with no second attempt.
4. **Tags and life (VER-1).** The images that the specification already keeps stay kept under their hash tags (1, 4),
   and so do those of the images that Luntu can enable (5, 7, 8; author decision 1). Every other test image gets one tag per run, `…:test-RUNTOKEN`, and the runner removes it after the last suite,
   also after `Ctrl-C` (`finally`). A plain process removes it through `atexit`. Warm-ups (2, 11) build in the
   namespace `loaf-test-images-TOKEN` and remove their images right after the build. The build cache is what they
   leave, and it is what the test's own build then hits. A `loaf test all` builds items 5 to 8 once, not twice.
5. **Deployment images stay preconditions.** The phase never builds `loaf/*:latest`. Building them would change the
   images of the default deployment (VER-1, the AGENTS.md namespace rule). It would also need the internet in the
   `docker` part, which the specification calls offline, and it would change what those parts verify.
6. **Reporting and runtimes.** Each image is an `ImageCase` (like `PreconditionCase`, `record_badge = False`) in a
   group `Test images`. It reports `PASS`, `PASS (kept)`, `SKIP` (`available()` is false) or `ERROR`. The phase's
   samples go to `runtimes.json` `steps["test-images"][NAME]` (`runtimes.sample`, `STEP_WEIGHT`), never to
   `tests`.
   - **Prediction** uses the entry's `last` sample, else its mean, else 120 s. A build is bimodal (3 s warm, 900 s
     cold), and the cache state usually lasts from one run to the next, so the last sample predicts better than a
     mean.
   - **Progress.** `TestProgress` counts the image cases in its ETA with these predictions. It leaves them out of the
     host factor and out of the "no measurement" note.
   - **Dry run.** `--dry-run` prints one line, `Test images: 7, predicted 4m10s`, and with `-v` each image with its
     last build. It calls no Docker and builds nothing.
   - **Runtime options.** `--max-runtime`, `--min-runtime` and `--max-total-runtime` select by test runtimes alone.
     The image line is printed beside them, so that the selection does not depend on the cache state.
7. **Samples that still contain a build are dropped.** `testing.note_build(owner, seconds)` records a build inside a
   test or fixture. `ensure()` calls it when it builds outside the phase; `test_1` and the MCPO test call it with the
   duration of their own `loaf build` or `compose build`. `save()` does not fold any sample with 30 s or more of
   noted build time. It prints `Note: N runtimes were not saved: images were built inside them: …`. A cold build
   also slows the rest of the test (`test_1` without its build: 167 s cold against 51 s warm), so subtracting the
   build time would still teach a wrong value.
8. **Failures.** A failed image does not stop the run: only preconditions stop it. The image is an `ERROR` in
   `Test images`. Its dependents run their `setUpClass`, which re-raises the stored error as
   `TestImageError("… failed to build; see Test images")`. Each dependent class therefore errs once and quickly, with
   no second build. `failed_names` leaves out `ImageCase`, as it leaves out `PreconditionCase`
   (`testing.py:327-338`), but lists the dependent classes, so `loaf test failed` rebuilds and reruns them.
9. **Other modes.**
   - **`--dry-run`:** decision 6.
   - **`-vv`:** the phase runs, and no runtime is saved, as for the tests.
   - **`last` and `failed`:** they give a selection, and the images follow from it.
   - **Parallel jobs:** the phase ends before the parallel section, and `ensure()` holds a lock for the method-level
     image (10).
   - **Nested runs** (`test_testing_runner`): the registry is saved and restored, as `ENABLED` and `FULL` are
     (`testing.py:1213-1222`, `:1252-1260`).
   - **`--badges`:** image cases count in no badge; their dependents' errors do.
   - **Offline hosts:** kept images and warm caches need no network. A cold build fails once, names the image, and
     its dependents err. Today the same happens later, once for each class.
10. **Plain `python -m unittest`:** the tests of resource parts skip there (`testgroups.require`,
    `testgroups.py:133-135`), so a plain run builds nothing. The lazy `ensure()` stays only because it costs nothing
    and keeps one code path. No support for plain runs beyond that.
11. **Estimate hygiene: it fixes the ETA now, and it does not depend on items 1 to 10.**
    - (a) An entry without `runs` is still an estimate. It is a measurement of an older launcher, which
      `testing.md` *Runtime estimates* counts as one. Its next sample **replaces** it and does not blend with it.
    - (b) An entry whose mean lies outside its own `[min, max]` is such a blend, since a moving mean of the samples
      stays inside their range. Estimates use its `last`, and its next sample replaces the mean. This heals the 123
      entries without a manual reset.
    - (c) Only `PASS` and expected-failure samples are folded. A failed, erred or call-time-skipped test keeps its
      estimate.

    One `loaf test cpu gpu browser power-loss --fresh-runtimes` after items 1 to 10 land removes the build time from
    the fixture means of 2027-01-02.

## Considered and left out

| Alternative | Why not |
| --- | --- |
| Images per part in `testgroups.py` | builds too much for a named test (`loaf test test_docker_swift` would build dataprep and CUDA); takes the recipe away from its test; `testgroups.py` would have to import the test modules |
| Handing the images over in environment variables (`LOAF_TEST_*_IMAGE`) | `LOAF_TEST_LUNTU_IMAGE` already means the deployment's Luntu for the terminal tests (`docker_support.py:20`); a variable cannot carry a build failure; most images have no variable |
| Building in `cli.run_tests` before the runner starts | the launcher knows neither the discovered tests nor the selection |
| A warm-up only (build everything once, let the tests build from the cache) | every class still builds: seconds to a minute with the large Luntu context; depends on the builder's garbage collection; the memoized tags avoid both for items 5 to 10 |
| Building `loaf/*:latest` or a test tag of every deployment image | decision 5 |
| Subtracting the noted build time from the sample | decision 7 |
| Builds in parallel, or beside the baseline | AGENTS.md: one image build at a time; it would also distort the baseline timings |
| Counting image time in `--max-total-runtime` | the selection would change with the cache state (the test-selection design keeps the selection reproducible) |
| An option `--no-images` | nothing to opt out of: only needed images are built, and they would otherwise be built inside the tests |
| Keeping items 5 to 9 under hash tags until `loaf clean` | survives a `docker builder prune`, but about 25 GB and a change of VER-1's "remove every … image they create": question 1 |
| Pre-pulling the pinned upstream bases as host images | survives a build cache purge only for the base download, not the `RUN` layers; leaves upstream images on the host; a later option |

## Specification wording (approved 2027-01-02, adapted to the decisions)

- `requirements.md`, new **VER-4**: "`loaf test` builds the images that the selected tests need after the baseline
  part and before the first suite that needs one, one at a time, each as a step with its own measured runtime; a build
  does not count as test runtime. The test images that `testing.md` names are kept until `loaf clean`: the browser's,
  the power-loss machine's and those of the images that Luntu can enable (the MS-SWIFT worker and the document
  preparation); every other one is removed at the end of the run (VER-1)." VER-1 names these kept images as its
  exception.
- `testing.md`, a new section **Test images** after *Runtime estimates*:
  - what the phase builds and what it does not (the deployment images stay the prerequisite of `docker`, `cpu`, `gpu`
    and `browser`);
  - the output line;
  - the `steps["test-images"]` estimate from the last build;
  - the failure rule;
  - the note for dropped samples;
  - that a cold cache needs the internet, also for the Debian dependency images of the `docker` part.

  Further changes to `testing.md`:
  - **Runtime estimates:** the rules 11 (a) to (c), and the 120 s default for an image.
  - **Debian smoke checks:** the same note on the internet. As built, the note is in *Test images* only: the smoke
    checks are those of a deployed stack, not of the Debian package test.
  - **Browser workflow check:** "Both build the images with `loaf build`" becomes "The Test images step builds the
    images of the deployment once; the workflow's own `loaf build` then takes seconds."
  - **Power loss check:** the system disk is built in the Test images step.
  - The sentence "Wall-clock time also includes fixture setup and cleanup, such as image builds" becomes "… model
    downloads; image builds are the Test images step."

## Work packages

Order: WP1 fixes the ETA at once and is independent of the rest. WP2 then WP3 are the phase. WP4 needs the author's
approval for its specification parts. WP5 is the gate. Area: CLI and deployment (the runner), plus the test modules.

| WP | Deliverable and files | Functions | Acceptance test, written first | Who, tier |
| --- | --- | --- | --- | --- |
| **WP1** Estimate hygiene | `python-package/src/loaf/testing.py`, `python-package/src/loaf/runtimes.py`; tests in `tests/test_testing_runner.py`, `tests/test_runtimes.py` | `save_measurements` (replace on a legacy or blended entry; no `fresh` needed), `load_measurements` (use `last` for a blended entry), the sample collection in `GroupedResult.stopTest` / `TestProgress.finish_test` (only `PASS`/`XFAIL`); `runtimes.sample` unchanged for steps | (a) an entry `{"mean": 2907}` with one sample of 213 s stores 213; (b) `{"mean": 2180, "min": 0.0008, "max": 0.0008, "last": 0.0008, "runs": 2}` estimates 0.0008 and is replaced by the next sample; (c) a failing test's sample is not saved and its estimate stays; the existing `--fresh-runtimes` cases still pass | developer *backend*; light tier, medium effort: well specified, small |
| **WP2** The phase | `python-package/src/loaf/testing.py`; `tests/test_testing_runner.py` | new `TestImage`, `TestImageError`, `images(*images)` decorator, `note_build`, `ImageCase`, `image_suite(selected)` (dependency order, deduplicated, after `precondition_suite`); `run_selected` (the group after the preconditions, removal in `finally`, the sample split in `save`: image ids to `steps["test-images"]` through `runtimes.update`, dropped samples and their note); `TestProgress.__init__`/`host_factor` (image predictions, left out of the fit and the note); `print_selection` (the `Test images` line, `-v` list); `failed_names` (leave out `ImageCase`); the registry saved and restored in `run_profile` | with fake images, no Docker: only the images of selected tests run, once each, after the preconditions and before the first suite; a failed precondition stops before them; the samples land in `steps["test-images"]`, not in `tests`; a failed build is one `ERROR`, the dependent class errs without a second build, `failed.json` names the class; `ensure()` in a fixture without a phase builds once and that fixture's sample is dropped with the note; non-kept images are removed also after `KeyboardInterrupt`, kept ones stay; `--dry-run` builds nothing and prints the line; a nested run restores the registry; `-vv` saves nothing | developer *backend*; default tier, high effort: run order, locks, interrupt paths |
| **WP3** Declarations | `tests/test_docker_swift.py` (`SWIFT_WORKERS` cpu and cuda, honouring `IMAGE_OVERRIDES`), `tests/test_luntu_runner.py` (`LUNTU_TEST_IMAGE`; `build_images` keeps only the schema layer), `tests/test_dataprep.py`, `tests/test_debian.py` (two images from `dependency_image`), `tests/test_browser_workflow.py` (`BROWSER_IMAGE` from `start_browser`'s build; warm-up `TestImage` from `SETTINGS`; `note_build` around `test_1`'s `loaf build`), `tests/test_power_loss.py` (wraps `build_image(image_tag())`, `keep=True`), `tests/test_mcpo.py` (warm-up, `note_build`), `tests/test_acceleration.py` (method image, `available` = upstream present); a shared warm-up helper in `tests/docker_support.py` (`loaf --project-dir TMP --namespace loaf-test-images-TOKEN build IDS`, then `docker image rm` of `services.Image.tags(ns)`); `tests/test_testgroups.py` | the `setUpClass` bodies call `IMAGE.ensure(cls)` in place of their `docker build` | `loaf test all --dry-run -v` lists items 1, 2, 4 to 11 once each; `loaf test test_docker_swift --dry-run -v` lists only the CPU worker; a baseline check in `test_testgroups` (AST): no test module calls `docker build`/`compose … build` outside a `TestImage` builder or the thin-image allowlist (item 12) | developer *infrastructure*; default tier, medium effort |
| **WP4** Documentation | after the author's approval: `docs/specification/requirements.md` (VER-4), `docs/specification/testing.md` (the section and edits above); without it: `docs/loaf/cli-help.md#test` (the step, the `--dry-run` line), `docs/loaf/releases.md` (entry); the team lead notes the decisions in `docs/records/development.md` as "system engineer decision" | | `cd python-package && ../data/.venv/bin/python -m unittest tests.test_documentation` passes | `documentation`; light tier |
| **WP5** Verification | `docs/records/verification.md` entry | | baseline `loaf test`; `loaf test all -power-loss --dry-run -v`; then, under the GPU lock and one build at a time, `loaf test cpu gpu browser power-loss --fresh-runtimes -v`. Expected: `steps["test-images"]` holds every image; `DataprepCpuTests.setUpClass` is the conversion alone (well under 788 s); `LuntuGpuEndToEndTests.setUpClass` is well under 1386 s; `test_1_deployment_starts` is at most 90 s and its `loaf build` under 10 s; `docker images` before and after is the same apart from the kept hash tags; a second run's `Test images` total is under 60 s. A cold check after `docker builder prune` only with the author's consent (about 1 h and the internet) | `verification`, fresh; default tier, high effort |

Spawn budget: 2 developers in sequence (WP1 and WP2 share `testing.py`, so the same developer takes WP1 then WP2), 1
developer for WP3 after WP2's API is fixed, 1 writer, 1 verification. Namespaces: the warm-up's own, with no
containers and no networks.

## Risks

- **Builder garbage collection between the warm-up and the in-test build** (items 2 and 11, which run late in
  `loaf test all`) would turn the test's build cold again. Here the builder keeps by default about a tenth of the 1 TB
  disk (an assumption: no `builder.gc` in `/etc/docker/daemon.json`). Decision 7 keeps a wrong sample out of the
  measurements, and the timings log shows the event.
- **Cache keys that differ** between the warm-up and the test's `loaf build` (other settings, secrets or build
  arguments) would miss the cache. The warm-up reuses the test module's `SETTINGS`; WP5 checks the 10 s bound.
- **Cold cache:** `loaf test all` can spend 45 to 60 min in `Test images` before the first suite. That is the order
  as given, and the ETA shows it (question 2).
- **Disk peak:** the per-run images of items 5 to 9 live until the end of the run instead of the end of their class:
  about 25 to 30 GB at the peak.
- **VER-1:** the specification already names the kept hash-tagged images (browser, power-loss). Nothing new is kept
  without question 1.
- **Moving builds out of the fixtures** moves their failures too. The failure rule (decision 8) and WP2's tests cover
  it; review the stored-exception path closely.
- **Not verified:** that `docker image rm` right after a warm-up leaves its build cache intact. The author's
  observations support it, as does the cross-namespace hit. WP5 checks it with the second run.

## As built

- **Placement** (decision 2): the group runs right before the first suite that holds a test with a declared image, or
  before the parallel batch when a suite in it holds one. It therefore runs after the baseline and `extended` parts and
  after the Docker suites that need no image.
- **Kept tags**: `loaf-test-swift-cpu:HASH`, `loaf-test-swift-cuda:HASH` and `loaf-test-dataprep:HASH`, the hash of the
  files of the build context (and the target). `tests/docker_support.kept_build` removes the older tags of the
  repository and records the image as `data/tests/cache/NAME.image`, which `loaf clean` removes
  (`cleanup.TEST_IMAGE`). The per-run tag is `testing.RUN_TAG`, `test-` and eight hex digits.
- **API**: `TestImage(name, build, *, tag=None, keep=False, override=None, available=None)`. `requires` and `remove`
  are left out: no image needs another, and a warm-up removes its images in its own builder. `available` may also
  raise `SkipTest` with its own reason (the ROCm recipe names the upstream image to pull).
- **Samples**: besides failed tests (11 c), a class or module fixture that raised keeps its estimate too. The note reads
  `Note: N runtimes were not saved: images were built inside them: …`.
- **Check**: `test_testgroups.test_test_images_are_built_before_the_suites` parses the test modules and fails on a
  `docker build` or Compose build outside a `TestImage` builder and the thin builds of item 12.
- **Power-loss score**: 105 s per test, half of the small profile's 213 s (its two tests share one pool of machines).
- **Side finding** (the `test-apt-restart` tags): a normal run removes them; an interrupted one skipped the test's
  cleanups. The test now also removes them when the interpreter exits, as the browser workflow does.

## Questions for the author

Answered [above](#author-decisions).


1. **Keep test images across runs?** This would keep items 5 to 9 under hash tags until `loaf clean`, as the browser
   and power-loss images are kept today, so that a `docker builder prune` does not force the 13 to 23 min rebuilds
   again. It costs about 25 GB of disk and a change of VER-1. This plan removes them at the end of each run.
2. **Order:** is "before the test suites" literal (after the preconditions, before the baseline), or should the
   baseline and `extended` run first, since they need no image? This plan takes it literally.
3. **Approve VER-4 and the `testing.md` wording** above. A related item: the power-loss score of 2600 s
   (`testgroups.py:81`, `testing.md` *Runtime estimates*) came from the old full-length measurements. The small
   profile now takes 213 s. Re-derive the part scores after WP5's fresh run?
4. **Release:** should this land in v0.18.0, or after it? The tree holds uncommitted v0.18.0 release work. WP1 alone
   is small and fixes the ETA.
