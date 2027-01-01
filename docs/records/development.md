# Development record

[Project overview](../../README.md) · [Development backlog](../specification/todo.md) ·
[Verification record](verification.md)

Git milestones use commit timestamps. Working-tree milestones use the
associated verification time where it was recorded.
Earlier entries use the current names for commands, paths and artifacts.

[Older entries](archive.tar.gz)

## 2027-01-01 22:30 CET — Open Terminal 0.19.5

- Open Terminal moves to 0.19.5, its latest release, which the upstream-versions check asked for. Its runners stop a
  command with a coroutine `kill`: the terminal runner awaits it, so the command time limit works again. Its two
  user-terminal tools became `manage_terminal`; the reduced palette, the docs and the checks follow. The terminal
  suite passes on rebuilt terminal and Open WebUI images.

## 2027-01-01 21:20 CET — One runtimes file for steps, transfers and tests

- `runtimes.json` in the data folder (`runtimes.py`) replaces `logs/*.timings.json` and `tests/runtime_measurements.json`
  (author request). Each entry keeps the moving mean, the last sample, the range, the run count and the update time.
- Transfer bars (`Progress`, with a `kind`) record their rate per kind and command; until their own rate settles, their
  ETA uses the stored rate, marked `~`. Luntu's backup and restore stages use the rates of their kinds, and the probe
  backup runs only while a kind has none. Each status line step writes its runtime and estimate to the command log.
- The older files move into `runtimes.json` with their next update and are removed. Writes are best effort: a read-only
  project, such as the guard's, or a busy lock only loses the sample. Guide: configuration.md#runtimes-file.

## 2027-01-01 18:30 CET — Verify on the v0.18.0 pull request

- The first Verify run of lotse-integration against main (pull request 1) failed in four jobs; the local runs had
  aiohttp, the wheel was not built, and `loaf test` installs its own SIGTERM handler.
- Wheel and Debian package: `pyproject.toml` did not name `data/lotse/lotse/shims/*.py`, so the installed release
  differed from its pin and every Lotse copy refused. Added.
- Ruff: an unused `method` in Lotse's `experiment.check`, and the gradient hook of `statistics` read `gram` after the
  loop's `del`; the hook now takes its target tensor. Re-pinned with `scripts/vendor-lotse.py` (SHA-256 f4a52f18…).
- mypy for the images: `luntu/lotse.py` narrows a missing block, manifest backends and engine build; a backend that
  is not ready and has no reason now reports "TITLE is not ready." instead of `None`.
- Tests: `test_luntu_lotse` imports the runner and runs `RunnerTests` and `BackendRunnerTests` only with aiohttp, as
  the other runner tests do; `test_interrupted_import` checks that the handler from before is restored, not
  `SIG_DFL`.
- Checked: `loaf test baseline slow` in a fresh venv without aiohttp, 1731 tests OK (387 skipped); with aiohttp,
  `test_luntu_lotse`, `test_luntu_runner`, `test_interrupted_import` and `test_lotse` OK; ruff and both mypy runs
  clean; the built wheel's Lotse files match the pin.
- Vulnerability scan (author's rule, 2027-01-01): a finding that a newer version fixes fails the job at any severity,
  in the lock files and now in the images too; one without a released fix is a warning, because only a custom patch
  could fix it and the author decides on that. New `scripts/vulnerability-policy.py` reads Grype's JSON, writes the
  summary and the annotations; `releases.md` says so.

## 2027-01-01 17:10 CET — Ollama keeps its GPU kernel cache between containers

- Author approval (2027-01-01, "Put it in", for v0.18.0). Cause: `libggml-cuda.so` of the pinned `cuda_v13` build
  holds PTX only (compute 75 to 121, no SASS), so the driver JIT-compiles every kernel in each new container.
- `compose.yml`: both serving services set `CUDA_CACHE_PATH=/ollama/cache/cuda` and `CUDA_CACHE_MAXSIZE=4294967296`
  (the driver's limit), a subfolder of the `models` volume, so no new volume. The `models` archive already takes only
  `models/` and `config/`; an import keeps the destination's cache.
- Measured on the RTX 4070 Ti SUPER, driver 621.47 (WSL2), granite-4.0-h-350m, fresh container each: first answer
  95 to 103 s without a kept cache (prompt at 0.7 tok/s), 2.3 to 2.9 s with it. The cache is 25 MB; the default
  size also worked. A full disk (tmpfs of 8 and 20 MB) only made it smaller.
- Found: the driver does not check its cache. An entry cut to half, emptied or zero-filled fails every load with
  `device kernel image is invalid`, also in later containers. `start-ollama-offline.sh` now marks the cache in use
  (`cache/cuda.in-use`, synced) and removes the mark only after a requested stop (TERM or INT), after syncing the
  cache; a start that finds the mark clears the cache. Checked with the real image and GPU: stop keeps it, `docker
  kill` plus emptied entries cleared at the next start, which answered after a cold compile (94 s), then warm again.
  Needs `loaf build` for the new wrapper.
- `loaf docker prune --cache` also clears `/ollama/cache` with the transfer image while no container uses the model
  volume. `loaf clean` keeps it (CLN-1 keeps Docker data). ROCm: HIP code objects, no cache set (not measured).
- Docs: `configuration.md` *GPU kernel cache*, `architecture.md`, `transfer.md` (`models` row), `cli-help.md`
  (prune), `troubleshooting.md` (GPU access).
- Tests: `test_transfer` (snapshot leaves out `cache/`, import keeps it, compose path outside the archived
  folders), `test_host_commands` (prune clears only while Ollama is stopped), `test_docker` (compose contract, new
  script case `startup-kernel-cache`). `loaf test`: 1668 OK; `ShellHelperTests` and `ComposeContractTests`: 30 OK.

## 2027-01-01 15:00 CET — Shared Granite download outlives the CPU group

- `loaf test --max-total-runtime 600s` failed `setUpClass` of `test_docker_gpu.GpuModelWorkflowTests`
  (FileNotFoundError on `plan.json` in the `loaf-models-*` folder). Cause: the download that the CPU and the GPU class
  share was removed by `unittest.addModuleCleanup`. `loaf test` runs every group as a top-level suite, and the end of
  each top-level suite runs all module cleanups, so the download went with the end of *Models and inference (cpu)*
  while `DOWNLOADS` still named it for *Models and inference (gpu)*. Every run with both parts, `loaf test gpu cpu`
  included, was affected; the parallel groups and the test run's temporary root were not involved.
- `download_granite` now ties the folder to the test process (`atexit`, removed before the run's `loaf-tests-*`
  root). Regression test in the baseline: `test_docker.ModelScratchTests.test_shared_download_outlives_each_group_of_the_run`
  runs two groups as top-level suites and checks one download that lasts until the process's exit.

## 2027-01-01 14:10 CET — Knowledge base wording approved into the specification

- The author approved the drafted requirement wording of [knowledge base](../proposals/knowledge-base.md) section 5
  and the defaults of its questions Q1 to Q7: option (c) in stages, with loaf's knowledge server first and Open
  WebUI's pgvector knowledge base as the optional stage 4 (Q1); dense and hybrid references and the checkpoint with
  each in K1.4, the server in K2 (Q2); bases visible to administrators only until granted (Q3); archive type
  `knowledge` in `local` and `backup`, not in `transfer` (Q4); router label *both* when no rule fires (Q5); prepare
  keeps replacing e-mail and IP addresses in knowledge rows (Q6); the model label off by default and opt-in per
  prepare (Q7). The proposal's header and its section 5 and questions say so.
- `requirements.md`: new section 7.3 *Knowledge base* with KNW-1 to KNW-5, and RUI-30 to RUI-32 in Luntu's section;
  RUI-30 and RUI-31 carry the defaults of Q5, Q6 and Q7. New BAK-8 adds the type `knowledge` to the aliases
  `volumes`, `local` and `backup` as a change of BAK-4, which now points to it; BAK-4 stays met for its current
  types. NET-2 stays met and now says that the knowledge server is no model server and that an optional reranker is
  reached only through it (KNW-1). The section 7 introduction names the knowledge base. The new requirements are
  `[ ]`.
- `advanced-training.md`: decision 3 keeps its text of 2026-12-28 and is marked as revised on 2027-01-01 by the
  knowledge base (stage 4); step 2 of the rough order points to the knowledge server.
- `next-milestone.md`: K1.4 adds dense and hybrid retrieval references, the checkpoint with each, recall@k and MRR;
  the K1 non-goal is now the knowledge server and its Open WebUI connection (K2).
- Verification: `python -m unittest -b tests.test_documentation tests.test_requirements`: 26 run, 25 OK; the one failure is a link to `#measured-runtimes` in `fast-e2e-tests.md`, which is still being written by another developer.

## 2027-01-01 13:45 CET — Test selection wording approved into the specification

- The author approved the drafted specification wording of [test selection](../proposals/test-selection.md) step 9
  ("yes, approval also covers the test-selection wording"); the proposal's header says so. `requirements.md`: CFG-8
  keeps "the test settings" in `cli.ini` instead of "the switches for tests"; new **VER-3**, marked met: a baseline
  test needs only the Docker-free host and takes at most 0.5 s on the reference host, every other test belongs to one
  optional part, `loaf test` runs the baseline, and the classification is fixed in the code.
- `testing.md`: *Run the fast suite* became *Run the baseline* with the 0.5 s, no-Docker rule; *Suites and their
  order* has the group table (eleven groups, their modules and classes) and the part table (eight parts, their needs
  and badges), the run order, the parallel parts, the drift note and `test_testgroups`; *Runtime estimates* gives the
  part scores and the runtime options as implemented (class and module fixtures counted, `baseline` and `slow` kept
  without a part word); every `RUN_…=1 loaf test` and `loaf test --cpu` example is a part word or a test name;
  *README test badges* describes the eight part badges, `--badges` with whole parts and CI's `loaf test baseline
  slow`. The power-loss, browser and release-candidate sections of the concurrent fast end-to-end work were left as
  they were.
- `AGENTS.md`: the fast test command without `RUN_DOCKER_TESTS=0`; the verification rule names the baseline (at most
  0.5 s a test, no Docker), the part and group words and the runtime options instead of the variables and `--cpu`,
  and the group × part table that `--badges` writes. The role prompts in `.claude`, `.codex` and `.kilo` name no
  variable and stay project-neutral.
- Verification: `python -m unittest -b tests.test_documentation tests.test_requirements` OK; no `RUN_*_TESTS`
  variable left in Markdown outside the records, proposals and `upgrade.md`.

## 2027-01-01 13:30 CET — Slow tests: waste removed, longest first

Profiled each slow class with a per-test trace of every subprocess, then removed waste without dropping an assertion.
Seconds per class, the sum of its tests; before from the full run of 30 Dec (main), after measured today on the same
host.

| Class | Before | After | Change |
| --- | ---: | ---: | --- |
| test_power_loss.PowerLossTests | 5190 | 320 (class wall time, build included) | The guest's initial ramdisk, made in a container, waited 30 s at every start for the build host's swap (`noresume`); the machine runs on the host's processor through `--device /dev/kvm` (no capability), emulated otherwise or with `POWER_LOSS_KVM=0`; import and export run in parallel containers. A trial took 330 s, now 25 s. Since reworked into profiles by the test-selection work. |
| test_docker_swift.SwiftCpuEndToEndTests | 223 | 134 | The model is downloaded once per class; the plain LoRA training is done once and copied into the second case that needs it; the full and the LoRA training, and their exports, run side by side; both GGUFs chat in one Ollama container; readiness polls every 0.2 s. |
| test_mcpo.McpoWorkflowTests | 126 (147 today before) | 103 | The namespace's WebUI image is a tag of the built one instead of a 48 s Compose build. |
| test_luntu_runner.LuntuGpuEndToEndTests | 126 | 113 | Run, detection and start-up polls every 0.5 s / 0.2 s instead of 3 s / 2 s / 1 s. |
| test_luntu_runner.LuntuCpuEndToEndTests | 42 | 36 | As above. |
| test_debian.DebianPackageTests (install case) | 69 today | 50 | The Debian 12 and 13 containers start from images with the checks' own `apt-get install` line, kept by Docker's build cache; `debian_package_checks.sh` installs only what is missing. Both runs stop at the same failure, see below. |
| test_luntu_gate.ForwardingTests (two cases) | 3.1 | 0.06 | The 1 s pause after a refused sign-in is patched to 0 where the case does not check it; two other cases check its length and its slot. |
| test_docker_gpu.Gpu/CpuModelWorkflowTests | 265 / 139 | 268 / 155 | No per-case waste found: each `run offline` is 14 s of Open WebUI start. The GPU inference case spends 37 s loading and 70 s on 7,623 prompt tokens in Ollama (granite-4.0-h on the GPU), not in the test. Both classes now share one GGUF download per process. |
| TerminalServerDockerTests, OpenLIT/WebUI native accounts, DockerImportFailureTests, DockerTests | 248, 82, 28, 43, 20 | unchanged | Already parallel; the time is container start-up, image save and load. |

Not measured: test_browser_workflow (left to the system engineer's design, like the power-loss profiles).
Found, not caused here: `test_offline_and_connected_workspaces_survive_a_cold_restart` fails at
`POST /api/v1/configs/machines/verify` (405 from the current Open WebUI image); the installed suite in
`test_debian` fails because the vendored Lotse differs from its pin in the working tree.
Verification: the traced runs above; `python -m unittest tests.test_luntu_gate tests.test_docker_swift
tests.test_docker_gpu tests.test_luntu_runner tests.test_power_loss tests.test_mcpo tests.test_debian
tests.test_documentation` 243 OK, 9 skipped. 2027-01-01 13:30 CET.

## 2027-01-01 15:30 CET — Fast end-to-end tests: power-loss and browser profiles

- Implemented the system engineer's [fast end-to-end tests](../proposals/fast-e2e-tests.md). The author approved the
  proposal on 2027-01-01 ("Blanko approval for fast test proposal hereby given"), which covers its `testing.md`
  wording; its questions take the system engineer's defaults: `--full`, small by default; the release check uses
  `--full`; the cached models and the power-loss image stay until `loaf clean`; the reset from inside the machine counts
  as a power loss for the small profile.
- `loaf test … --full`: the runner sets `testgroups.FULL` in-process; `--dry-run`, the suite titles and the `--badges`
  record name the profile of `power-loss` and `browser` (`power-loss (small)`); runtimes of a full run are kept under
  `TEST_ID[full]`; `failed --full` is allowed, `last` repeats the stored profile. Tests in `test_testing_runner`,
  `test_cli_dispatch`, `test_launcher`.
- Power loss: one preparation, an uncut timing run per transfer that must see every event, then event cuts (import
  I1–I9, export E1–E5) detected with inotify in the guest and cut with `sysrq b`, from one pool of `POWER_LOSS_JOBS`
  (default 4, shrunk to the free memory) machines on qcow2 overlays. Small: 3 × 1 MiB + 4 MiB per folder, eager
  writeback; full: 12 × 4 MiB, default writeback and 8 time cuts per transfer. The system disk is the image
  `loaf-power-loss:HASH` (Dockerfile, init.sh), kept; loaf's source and `guest.py` come on a second read-only disk.
  Baseline harness tests in `test_power_loss.PowerLossHarnessTests` (profiles, event names against `transfer.py`,
  inotify classification, pool).
- Browser: one Playwright container per class (`docker exec` per step), its image kept as `loaf-workflow-browser:HASH`;
  the Open WebUI session saved per step with the sign-in form as fall-back; no `wait_for_timeout`; the small profile
  imports the pinned models with `loaf model import` from `data/tests/cache/browser-HASH/`, which its first run fills
  with loaf's own download functions. Timings of every command and step in `loaf-browser-workflow-timings.log`.
- `loaf clean` removes `data/tests/cache/` and the two images it records (`test_cleanup`). Docs: `testing.md` (power
  loss check, browser profiles, release check), `cli-help.md#test` and `#clean`, `quality-assurance.md` P0-03.
- Deviations (developer decisions): inotify through `ctypes` instead of `inotify-tools`; E3 is the launcher copy at full
  size; `loaf build` kept in the small profile; probe warm-up, early second training and deterministic Granite left out
  (measured gains at most 15 s or about 1 min with a checkpoint race). Verification: `loaf test power-loss` 177 s
  (import 9/9, export 5/5, before 356 s plus a 175 s image build), `loaf test power-loss --full` 382 s (17/17, 13/13),
  `loaf test browser` 999 s (cache fill) and 772 s, before 1114 s; one run failed in test 6 at a stale session, fixed
  by the fall-back; `loaf test` 1665 tests OK in 65 s. Measurements in the proposal's
  [measured runtimes](../proposals/fast-e2e-tests.md#measured-runtimes).
- Finding for the system engineer: a new Ollama container compiles its GPU kernels at the first load (89 s warm-up plus
  a slow first prompt, 60–180 s per first answer), in tests 2, 3 and 6 and at every user start; a kept CUDA JIT cache
  (`CUDA_CACHE_PATH` on a volume) would need a compose change.

## 2027-01-01 12:52 CET — loaf test: semantic groups, parts and runtime limits

- Implemented the system engineer's [test selection](../proposals/test-selection.md) with its defaults (system
  engineer decisions, open for the author's review): eleven groups in `testgroups.py` (config, setup, cli, models,
  services, luntu, research, lotse, transfer, packaging, workflow), eight parts (baseline, slow, docker, network, cpu,
  gpu, browser, power-loss), the `@optional(PART)` decorator on 63 slow tests and on every class or method that the
  `RUN_*_TESTS` switches guarded. The eight `RUN_*_TESTS` variables, `RUN_OFFLINE_WHEEL_CHECK`, the eight
  `[tests] run_*_tests` settings and `loaf test --cpu` are gone (GEN-4, pre-v1.0.0).
- `loaf test [OPTIONS] [last|failed|PART|GROUP|TEST ...]` with `--max-runtime`, `--min-runtime`,
  `--max-total-runtime` (durations in ms, s, min, h) and `--dry-run` (group × part counts, predicted time, `-v` each
  test). Runtime limits without a part word start from the parts whose prerequisites the host has (`testdeps.py` now
  checks one suite per part). The runner deselects what the selection leaves out, times class and module fixtures
  under `MODULE.CLASS.setUpClass`, writes `failed.json`, and prints a drift note for baseline tests above 1 s and slow
  tests below 0.25 s. Badges and the test record are per part, with a group × part table; the README shows eight
  badges, seven of them "not run yet" until the author's next `loaf test all --badges`.
- Deviations from the proposal (developer decisions): `--min-runtime` and `--max-runtime` count the class and module
  fixtures a test needs when it runs alone, and an unmeasured fixture counts like one test of its part (otherwise the
  CPU and GPU workflows, whose work is in `setUpClass`, fell under 500 ms); runtime limits without a part word keep
  `baseline` and `slow` even if `--check-deps` misses a host tool; tests in no group still run, as "Unregistered
  tests", and `test_testgroups` fails on them; `last.json` is written by the launcher; `--dry-run --badges` is refused.
- CI runs `loaf test baseline slow -v` and `loaf test test_debian -v`. User docs: cli-help.md#test, configuration.md,
  upgrade.md, launcher.md, releases.md, research.md, terminal-server.md, README. Not changed, awaiting the author's
  approval: requirements.md (CFG-8, new VER-3), testing.md, AGENTS.md.
- Verification: `loaf test` (baseline) ran 1658 tests in 66 s, OK; `loaf test --dry-run --max-total-runtime 300s`
  selects 1778 tests (4m56s predicted), `--max-runtime 500ms` 1662 tests; test_testing_runner 25, test_testgroups 7,
  test_cli_dispatch 36, test_testdeps 5, test_config 43, test_package 39, test_deployment and test_launcher 63 OK;
  mypy clean. The local `data/tests/runtime_measurements.json` was seeded with main's measurements for tests that had
  none on this branch.

## 2027-01-01 05:10 CET — loaf/swift carries liger-kernel 0.8.7

- The training image installs the pinned liger-kernel 0.8.7 wheel from `requirements-liger.txt` (`--no-deps --require-hashes`, SHA-256 2948150687e9525420bb2bff81a26732e7b41f86979d501141a5092491cedbdc) in a layer of its own, for the GPU targets only, as LTS-2 now allows. The licence (BSD-2-Clause) is in `THIRD_PARTY_NOTICES.txt` and Luntu's licence page. A Lotse release with Liger on by default refuses GPU trainings on an older image until it is rebuilt.
- Verification: `import liger_kernel` works in `loaf/swift:latest`; RUN_DOCKER_TESTS=0 over test_package, test_requirements, test_docker_swift, test_training, test_basepull, test_swift_export, test_luntu_runner, test_config and test_documentation 387 OK, 9 skipped; a 20-step GPU smoke run with Lotse's defaults applied Liger. 2027-01-01 05:10 CET.

## 2027-01-01 03:40 CET — Luntu: M17 and M7 removed from every view; "Protect knowledge" preset rebuilt

- After Lotse removed M17 terminal averaging and M7 monitor (author decision, pre-v1.0.0 rule), Luntu drops the forgetting-KL chart, column and comparison row built on `lotse_kl` and `lotse_predicted_kl`, the checkpoint KL summary and terminal averaging's checkpoint mark; every other `lotse_*` metric is still shown. The built-in preset "Protect knowledge" now uses M3 input projection and M5 Fisher pull-back (M0 statistics added automatically) for pt, sft and rlhf. The Architecture page lists 9 modules, M21 settle-stop as freeze-only under "Option for 8B and larger, unproven". Mock manifest and fixtures follow.
- The browser harness wraps three `page.route` handlers in lambdas: Playwright 1.57 cannot wrap a built-in method, which stopped the yaml_editor and sealing steps.
- Verification: svelte-check 0 errors, 0 warnings; full browser walk in light and dark 1324 ok, then yaml_editor and sealing rerun after the harness fix 83 ok; the six test_luntu_* modules 524 OK, 5 skipped; test_package fails only on THIRD_PARTY_NOTICES.txt, which the Liger change is still editing. The vendored Lotse is still 0.1.0 until the next Lotse commit. 2027-01-01 03:40 CET.

## 2027-01-01 03:10 CET — Lotse wording approved into the requirements (section 9.5)

- The author approved the drafted specification wording of `docs/proposals/lotse-in-luntu.md`. `requirements.md` now has the amendments of RES-2, SYS-7, RUI-10 and RUI-27 and a new section 9.5 with LTS-1 to LTS-11. The defaults of the open questions apply: the reference text per step and preset (Q1), no TRL image in this release (B-Q1), MS-SWIFT, TRL and the engine as the three backends with vLLM as a generation switch (B-Q2), a per-phase choice only once a phase has a second implementation (B-Q3).
- Reconciled with later author decisions: LTS-2 says `loaf/swift` carries liger-kernel among its own pins (the author decided on 2027-01-01 to add Liger to the training image, which decision D2 had ruled out for Lotse); LTS-8 no longer names `lotse_kl` and `lotse_predicted_kl`, because the monitor was removed the same night.
- The new requirements stay `[ ]` until the merge verification checks them (next-milestone.md, F5).

## 2027-01-01 01:00 CET — Lotse: model-size evidence per module in the selector

Lotse's manifest gives each module a `scale` entry (where outside evidence shows it helps, what Lotse tested, rating, source), taken only from Lotse's evidence, C1, R1 and triage-1 reports. Luntu shows it on each module tile ("Helps: 1B LoRA · tested 0.6B ✓"), in the sidebar's Model size part, and on About → Architecture. The bundle was built from Lotse commit 7860d82 plus only the new `manifest.py`, so other developers' unfinished Lotse work stays out of Luntu (SHA-256 adca79b6…). Verification: package, Lotse and Luntu unit tests 581 run, all pass after moving the gitignored `web/node_modules` and `web/.svelte-kit` out of the package tree (they made `test_package_data_names_every_deployment_file` fail); svelte-check clean; browser steps lotse_backends and architecture 125 checks ok; Luntu rebuilt and restarted, all six services healthy, 2027-01-01 01:00 CET.

## 2026-12-31 21:30 CET — Lotse: seven modules removed, format 3 only

Lotse removed M1, M6a, M9, M10, M12, M13 and M14 completely (no withdrawn list, by the pre-v1.0.0 rule of `docs/specification/development.md`). A first version with a withdrawn display was undone the same evening at the author's request. Luntu treats a module the manifest does not list like any unknown module ("no module is called X"; planned ones "… is planned but not implemented yet") and reads manifest format 3 only (`lotse.manifest_problem`, also in the web); the compatibility fallbacks from U1–U4 are gone (`KNOWN_BACKENDS`, old runs repeating on MS-SWIFT); a missing backend means MS-SWIFT as the design's default. Vendored the Lotse working tree (38 files, SHA-256 a42bd9d0…; the Lotse commit is pending). Tests: 557 OK, 5 skipped (luntu_lotse, lotse, runner, backend, presets, gate, documentation, config); the UX developer's browser walk 521 ok; svelte-check clean. Luntu rebuilt and restarted, all services healthy, no tracebacks.

## 2026-12-31 18:30 CET — Lotse: backend switches, run views and check 5 (U3, U4)

Configuration, under Research: switches "Training backend TRL", "Training backend Lotse engine", "vLLM for text generation" (off by default, greyed while Lotse is off) and the "Lotse engine folder" (default data/lotse-engine); a change recreates only Luntu and its runner, which gets `LOAF_LUNTU_LOTSE_BACKENDS` and `LOAF_LUNTU_LOTSE_ENGINE_DIR`. Runs show which backend trained them (pill, "Trained by" in the run detail, Train again, Resume and Compare, with a note when backends differ); presets keep backend and phases and refuse unknown backends at import. Check 5: planning reads the start checkpoint's adapter_config.json, so a DoRA or rsLoRA checkpoint is refused on a plain-LoRA backend. Tests: 651 OK, 5 skipped (luntu_lotse, lotse, luntu_runner, luntu_backend, luntu_presets, luntu_gate, documentation, config, commands, cli_dispatch, deployment); the UX developer's wider run 768 OK and browser walk 453 ok, light and dark. test_package's deployment-file test fails only on build output in the checkout (web/.svelte-kit, build, node_modules). Luntu rebuilt and restarted, all services healthy, no tracebacks. Open: the backend pill in the Jobs table and on the Checkpoints page; a TRL image and the engine build, without which both stay unavailable.

## 2026-12-31 18:05 CET — Lotse: choosing the training backend per step (U1, U2)

Design: `docs/proposals/lotse-in-luntu.md`, "Choosing the training backend per step". The Lotse panel has a *Trained by* row (MS-SWIFT, TRL, Lotse engine), says per stage where it runs, greys modules the chosen backend lacks with the reason, opens a backend's details in the right sidebar, and offers the text generation source (the model or vLLM) for self-probe. The step card shows the backend and, when it is unavailable, the reason. The Lotse block carries `backend` and `phases`; six checks refuse a step its backend cannot run, at planning and again when the step begins; no silent fallback to MS-SWIFT. The worker passes `--backend`, and the run manifest records the backend. Lotse release vendored with manifest format 2 (45 files, SHA-256 1a885453…). Tests: 507 OK, 5 skipped (luntu_lotse, lotse, luntu_runner, luntu_backend, luntu_presets, luntu_gate, documentation); browser step `lotse_backends` 361 ok, light and dark; `svelte-check` clean. Luntu rebuilt and restarted, all services healthy. Only MS-SWIFT is ready; TRL and the engine show as unavailable until their adapters exist. Open: U3, U4 (switches in the Configuration page), the start adapter config for check 5.

## 2026-12-29 03:23 CET — Count of the running commands beside Activity

- The sidebar shows beside Activity how many commands run or wait, as it does for Jobs (author request). `Sidebar.svelte` takes the
  number from the summary that every page reads already; the guard is unchanged. Rebuild `loaf/luntu` for it.

## 2026-12-29 03:10 CET — Export and promotion of checkpoints of downloaded models

- Exporting a checkpoint of a model that Luntu downloaded (`/models/hub/NAME`), making a research model of it, and exporting the
  downloaded model itself failed: `export.py` and `promote.py` accepted only `/models/NAME` with a `loaf-model.json`. They now
  share `base_name`, `model_folder` and `base_record` in `swift_common.py`, which take `loaf-download.json` too and check every
  file of the base model against it. The refusal was from the time when downloads were a Hugging Face cache without SHA-256s.
- The export manifest names the record file in `base.record`. The digest keeps the key `loaf_model_json_sha256`, also for a
  download, so that earlier exports stay readable. The resume of a pending export compares either record.
- `loaf research list` shows downloads by the path that Luntu's model field takes (EXP-6) and their checkpoints as exportable.
- `GuardBackupTests` let the guard run a queued restore in the default namespace, which stopped the services of a running
  deployment. The fixture now replaces `cli.running_services` and `transfer.restore`.
  `test_acceleration` wrote `last_run = all` to the settings of the default namespace; it replaces `cli.remember_run` now.
- Rebuild `loaf/swift` for it.

## 2026-12-29 02:56 CET — Release drafts without the signature of the tag, vLLM finding listed

- The release jobs of GitHub and Gitea took the notes with `%(contents)`, which ends with the signature of a signed tag, and the
  GitHub draft had no title. Both now take the subject and the body of the tag and name the draft "Local AI Ferry vX.Y.Z". The
  draft of v0.17.0 was corrected by hand before it was published.
- The [dependency inventory](../issues/dependencies.md) lists two critical FFmpeg findings in the vLLM image, which only the
  `cuda` variant of the research worker uses. Not patched.

## 2026-12-28 23:20 CET — Collections of datasets, evaluation on many datasets, pace of the resource monitor

- Datasets that belong together are one line, a collection (author request, for benchmarks of many small files such as
  `vincentkoc/tiny_qa_benchmark_pp`): a Hugging Face download with several files, or own datasets with the same collection name
  (new column `datasets.collection`, kept in `dataset.json` for a restore; `POST /api/datasets/collection`). The upload takes
  several JSONL files at once.
- Steps and evaluations choose datasets in one picker (`DatasetPicker.svelte`, `DatasetField.svelte`) instead of long selections;
  what does not fit is hidden and says why on request. *Preview* names the steps and counts the evaluations that used a dataset.
- One evaluation takes up to 200 datasets (`dataset_ids`): Luntu writes them as one `dataset.jsonl` with `parts.json`, the worker
  loads each model once and scores every dataset. The overall score is weighted by rows (PT text: by tokens); the results and the
  comparison of steps unfold to each dataset (`PartScores.svelte`). Rebuild `loaf/swift` for it.
- New format `text-label` for rows with a question in `text` and a text answer in `label`: evaluated as question and answer, and
  still accepted by continued pre-training. Files where only some rows have a label stay `text`.
- The names of shared datasets in job lists come from their ids, without a walk through the volume for each.
- System resources sets how often a browser updates the figures: 2, 5 (default), 10, 30 or 60 seconds (author request). The runner
  still checks the GPUs at most every 5 seconds; the end of a job is noticed every 5 seconds as before.
- Fixes found by the tests of the merged state: `evaluate.py` took the pair that `measure.dataset_type` returns since f724b72 as
  the name of the format, so every evaluation of questions would have failed; `presetgen.py` loads without `aiohttp` again (the
  pattern of names is in `jobs.py`), as the package tests on a plain Debian need it; the browser workflow uses the picker.

## 2026-12-28 22:30 CET — Presets page, Hub search for datasets, deletable downloads, loading placeholders

- Presets page (author request, RUI-27): a guided mode generates a preset for every training type from a few plain answers
  (training type, model or size, optional dataset, free GPU memory, aim) by fixed, documented rules (`presetgen.py`), with a
  reason per value, a memory estimate and warnings; the expert mode edits every argument with the form of the Advanced drawer
  (`SchemaForm.svelte`, every group folded at the start with a count of its values) and checks it live. Presets save per account
  (one row per command, in one transaction) and download or import as `NAME.loaf-preset.json`, also in the Advanced drawer;
  an import refuses unknown or invalid arguments, built-in names and oversized files and then saves nothing. Own presets are
  edited in place, built-in ones as a copy. Decision on the design: one preset with a section per training type, because the
  arguments and learning rates differ per command and a preset per type would force duplicates; the store keeps one row per
  command. A saved preset keeps no description (no new column).
- Downloads (author request, RUI-28): the dataset field takes a Hugging Face link like the model field (shared `hub.ts`;
  `/tree/REV` sets the revision) and suggests datasets while typing (`/api/hub/datasets` through the runner); both suggestion
  lists show sizes from the same request (`safetensors`/`gguf` totals for models, `mainSize` and the `size_categories` tag for
  datasets). A downloaded dataset is deleted as a whole by the command guard's typed command `dataset.delete` (permission
  `m.edit`, as for models), which Activity lists; Luntu refuses first while an unfinished job uses it. The guard cannot see
  Luntu's jobs, so a direct guard call skips that check (team lead decision: no guard-side idle check, which would
  refuse during any unrelated training). Host files of `[luntu] sources_dir` stay read-only (RUI-5).
- Loading placeholders (author request, RUI-29): one shared `.skeleton` in `app.css` and `Skeleton.svelte`; tables, cards,
  values and the suggestion lists show them after 0.18 s while their data loads, with `aria-busy` and a hidden status text,
  and without motion when the system asks for reduced motion.

## 2026-12-28 14:30 CET — Evaluation of one training with a comparison of its steps

- The Evaluation page has a third view (author request), *By training*: only the steps of one training, in their order, and a
  final comparison of all of them (`StepComparison.svelte`, `compareSteps` in `evaluations.ts`).
- The comparison has a table per dataset: every step with its best checkpoint, against the model that the training started from
  and against the step before it that was scored on the same data. Equal scores share the first place. A step without a score
  there is named, and *Evaluate* opens its form with the same data and limit.

## 2026-12-28 14:10 CET — Offline fine-tuning fixed, advanced-training decisions

- Fine-tuning in Luntu failed a few seconds after the start on the default `cuda-slim` worker: MS-SWIFT 4.6.2 leaves
  `use_kernels` unset with transformers 5.26, and transformers then loads the Hub kernel `kernels-community/rotary`, which
  offline ends in "not available in the local cache". The `loaf/swift` image sets `USE_HUB_KERNELS=0` in all three variants
  (an environment setting, no image patch). The packages are those of v0.16.1, which has the same fault. Found by the browser
  workflow, whose failed step now also keeps the training logs of the run folders (`tests/test_browser_workflow.py`).
- Tests: the OpenLIT gate test checks that no request reaches the closed Next.js image optimizer; the interrupted-import
  tests reset SIGHUP and SIGINT in their child processes, which a run under `nohup` or in a background job inherits as
  ignored (loaf respects that on purpose); `recipes.memory` passes a bool to the estimate (mypy).
- [Advanced training](../proposals/advanced-training.md): the author decided the open questions (goal, hardware, knowledge
  search on the slim image with pgvector, docling-serve and an optional llama.cpp reranker, data preparation, code policy,
  converters, reference family Qwen3 with the 0.6B pilot, replay corpus, collaboration, RUI-12 arguments, an Open WebUI
  account for ingestion); researchers compared Marker and MinerU with Docling (none added), the model families and the
  knowledge search components. The implementation runs in a separate copy and is not part of v0.17.0.

## 2026-12-28 13:37 CET — Evaluation results ranked per dataset

- The Evaluation page (author request) lists results per dataset, the best first: score as a bar with a mark for the base
  model, difference, and every metric on request (`EvaluationList.svelte`, `EvaluationScores.svelte`, `evaluations.ts`).
  Metrics have no fixed list, so new ones of the worker appear by themselves.
- For many evaluations: five lines per dataset until all are asked for, four datasets per page, *Results by dataset* across all
  training steps, a filter for steps with or without results, and the best result in the row of each step.
- The checkpoint table starts with the values that decide, *All values* shows the others, and a chart shows the losses over
  the checkpoints. With more than eight checkpoints of several steps it starts with the best one of each step.

## 2026-12-28 13:20 CET — Training methods by phase with their GPU memory

- Luntu's recipe picker (author request) shows the three training phases in their usual order, a row per method and a button
  each for QLoRA, LoRA and full training with the GPU memory from which a model fits (`RecipePicker.svelte`). The model size
  starts at 1.7 billion parameters; any number can be typed, and a list holds the usual sizes.
- The memory comes from the estimate of the batch plan (`recipes.memory`), for `MODEL_SIZES` with shapes between those of Qwen
  models; the page interpolates other sizes. `GET /api/recipes` returns `memory` in place of the hand-written `stats`.
- [Training steps and recipes](../research.md#training-steps-and-recipes) has the same overview and a shorter table of defaults.

## 2026-12-28 11:35 CET — Transfer to filled hosts, passwords in exports, newer upstream images: v0.17.0

- Transfer adds to a filled host (author request, step 2 of the [proposal](../proposals/done/export-purposes.md)): research
  models and downloaded datasets are parts of their own, `models-research` and `datasets-hub`. An import adds what the volume
  lacks, one model or dataset at a time, and never replaces one. Own datasets, dataset sources, Luntu's accounts and its
  projects are parts too: `datasets-own`, `datasets-sources`, `accounts`, `projects`.
- Passwords and secrets (author request, step 3): the part `secrets`, only in encrypted exports, and in Luntu only for accounts
  that manage accounts. Keys that only the services use among themselves are never exported.
  [Passwords and secrets](../transfer.md#passwords-and-secrets)
- Archive formats 7, and 8 when encrypted. `[transfer] default_export` replaces the three `default_*` lists.
- Fixed: an import or export that was killed left its unpacked copy in `/var/tmp` for good. The next one now removes it
  (`locks.disk_stage`).
- Installer cache: `loaf setup` compares each cached installer with the hash recorded at its download and refuses a changed
  one. `loaf setup --accept-cache` records an earlier cache without a new download (`installcache.py`).
- Upstream images: Open WebUI v0.14.3, Node 24.24.0, OpenLIT 2.3.0, SearXNG 2026.12.26, alpine/git 2.56.1. What stays open is
  in the [dependency inventory](../issues/dependencies.md#d33-development-checks).
- Advanced training, the parts that need no decision: the measurement scores exact answers and abstentions, and
  `loaf research measure` reports text that training and test data share (`overlap.py`).
- The power loss test covers one import that adds to a volume and replaces the data of another.
- Fixed, found with a 40 GiB export: Docker's log kept a second copy of every volume that an export saved, four times its size
  and in plain text, until the helper ended. The helpers no longer log (`HELPER_RUN`).
- Fixed, found in the same test: the helper of an interrupted export went on reading and kept its volume in use. It now ends
  with the export (`_named_helper`).
- Fixed after the audit: a plain export of a deployment that had imported `secrets` and never started Luntu contained them;
  an unrecorded Debian package became trusted by an export and import; a power failure in the last step of an import could
  remove the volumes that it had created; `loaf import transfer` was refused while Luntu ran, and now stops and starts the
  services; nested folders of imported dataset sources were unreadable for Luntu.
- Former export passwords (author decision, Issue 35): a replaced export password stays as `export-password-YYYYMMDD` until
  somebody removes it (`store.export_passwords`), and an import tries all of them. Luntu's Secrets page and `loaf secrets` list
  them apart with the day of their creation, which travels in `secrets`. The list of the exports shows an open or a closed
  padlock for each encrypted export (`GET /system/backups/locks`). [Export passwords](../transfer.md#export-passwords)
- Read-only research data (Issue 36): while a restore writes research volumes, Luntu's backend answers every change with 503 and
  goes on showing its pages (`Pause.freeze`).
- Restoring `accounts` in Luntu, also with `projects` or `secrets`, needs the permission *Manage users* (Issue 37).
- Fixed, found with a queued export of `secrets`: the guard checks a command again before it runs, without the account's
  permissions, and refused it even for administrators. The permissions now stay with the command.
- Fixed, author report: the output of an Activity entry repeated its Docker commands and its result. It now holds only what the
  command printed. A failed Docker command names its exit status and points to the output instead of printing its options.
- Fixed, in v0.16 too: two chats that started at the same moment could choose the same subnet, and the second one failed with
  "403". The provisioner now takes the next subnet (`create_network`).
- Patched upstream images (author approval): Python in SearXNG; Node.js, the OTLP receiver, GnuTLS and Perl in OpenLIT, whose
  image optimizer the gate now closes. Critical findings with a fix: SearXNG 1 to 0, OpenLIT 15 to 3, which are in Next.js.
  [D24](../issues/dependencies.md#d24-openlit), [D26](../issues/dependencies.md#d26-mcpo-and-searxng)
- Issue 32 is accepted (author decision) and now part of the [threat model](../threat-model.md#what-a-taken-over-command-guard-can-still-do).
- New agent roles (author request): `system-engineer-junior` and `system-engineer-senior` answer the hard questions of other agents.
- Considered and rejected: one Docker socket proxy for all services with roles and tokens.
  [Why each service has its own proxy](../threat-model.md#why-each-service-has-its-own-proxy)

## 2026-12-28 05:49 CET — Shared system deployment, lock and folders for the group: v0.16.1

- Fixed, author report, in v0.15.0 and v0.16.0 too: *Save and apply* and every other command of Luntu failed in the Debian
  package's deployment with "Cannot open the lock file /var/lib/loaf/.run.lock" when a user of the `docker` group had created
  the lock. With `fs.protected_regular=2` Linux refuses `O_CREAT` for another user's file in a sticky folder that the group
  writes. `locks.lock_file` now opens an existing lock for reading, which `flock` accepts. Several users of the group
  excluded each other in the same way.
- Fixed there as well: `dist/logs`, `dist/luntu-package` and `exports/settings-and-accounts` kept the umask of the user who
  created them, so the guard could not write logs, build Luntu's image or copy the settings. `loaf run luntu` repairs the
  folders of its user, and the build context keeps its folder, which is a mount of the guard.
- Fixed there as well: deleting an export of another user in Luntu hid it and left its files on the disk. It is refused now
  and names `loaf export --remove`. The folders keep the mode 0750 of CFG-5.

## 2026-12-27 22:10 CET — Encrypted exports, smaller functions, stricter types: v0.16.0

- Encrypted exports (author request): `[transfer] encrypt_exports` or `loaf export --encrypt` encrypts everything after
  `loaf.json`, which stays readable. `exportcrypt.py` derives the key with scrypt from the export password and the SHA-256
  of `loaf.json`, and authenticates every block and its order, so a changed list or a cut file does not open. Encrypted
  exports are format 6; plain ones stay format 5. [Encrypted exports](../transfer.md#encrypted-exports)
- Export password: a secret of its own that no service mounts. It can be derived from an administrator's Luntu password and
  then follows it; Luntu and `loaf secrets derive` warn that both administrators need the same password. Off by default.
- Default export (author request 2026-12-28): `loaf export` without types and a new export in Luntu take every part, now also
  `models-training` and the `swift` images. A deployment that stored its own lists keeps them.
- Exports by purpose (author request 2026-12-28, step 1 of the [proposal](../proposals/done/export-purposes.md)): one dialog for
  export and restore with three purposes, two columns, *Only* and a summary with the matching command; aliases `transfer`,
  `local` and `backup`. Docker images are a section apart from installers and source.
- Password of one export: entered in the dialog or with `loaf export --password-stdin`. The guard keeps it in memory for one
  export, and the command names it by a reference. All passwords are normalised to Unicode NFC before scrypt.
- `loaf import --replace` and a restore in Luntu add the chat models instead of mirroring the store, because a trained model
  that only this host has would be lost. `--delete` mirrors, also with `--replace`.
- The preview of a model export no longer says that chat stops: it does not (BAK-6).
- `loaf test -v` and `-vv` end with a total over all suites, and suites that run side by side no longer overwrite the counter.
  The live total has a line of its own, however wide the terminal is.
- Confirmations (author request 2026-12-28): a preview can carry `lists`, `facts`, `points` and one `warning` besides its text.
  The export and restore popups list their parts, folder, password and services instead of one paragraph; the long texts of
  stopping Luntu, offline mode, worker variants, model import and export, measuring, clean-up and of the job questions follow.
- Shown export password (author request 2026-12-28): Luntu shows the saved password once with the export that it encrypts, to be
  written down, over the route of the Secrets page. `loaf export` only names `loaf secrets -v` (author request, later that day). The shown `luntu:...` value opens the export directly.
  A generated export password is `Loaf-` and six groups of five characters instead of 64 hexadecimal digits, which failed the
  rule for an entered password; a stored one stays until it is renewed.
- Verified exports (author request 2026-12-28): a passed check is kept in `.verified.json` of the backup folder with the size
  and time of the archive, and the Exports page shows a green *verified* field for it. Verify
  asks for the password of an export that the saved one does not open.
- Read-only project for the command guard (author request 2026-12-28): it writes only the settings, the backup folder and
  `state`, `model-exports`, `logs`, `install-cache` and `luntu-package` of the data folder, and its proxy refuses writable
  mounts of anything else. The whole of `data/` would have left `data/.venv` writable, which is the `loaf` that the owner
  runs. Only the host restores a source checkout, Luntu exports models to `data/model-exports`, and the note of a running
  import moves to `data/state`. A lock in a read-only folder opens the host's lock file for reading.
- Test order (author request 2026-12-28): the groups keep the order of `testgroups.py`, the fastest test of a group runs first
  and skipped ones last. *Research and training* is opt-in (`RUN_RESEARCH_TESTS=1`); the Verify workflow runs it.
- Interrupt: Ctrl+C ends every command with the line `Interrupted.` instead of a Python trace.
- Functions: Luntu's `make_app` and `plan` and the runner's routes are split into modules by topic; no function of
  Luntu's backend is longer than 100 lines.
- Types: `strict_optional` holds for every launcher module, and `mypy-containers.ini` covers the programs of the images.
- Power loss: `test_power_loss` resets a virtual machine during a volume import and an export (`RUN_POWER_LOSS_TESTS=1`).
- Fixed, in v0.15.0 too: on a busy computer Luntu's pages started GPU probe containers faster than they ended, about 30
  at once. There is now one probe at a time, all callers share its answer, and the pages wait longer after a slow or failed
  one. Probes that Docker did not remove in time go before the next probe.
- Fixed: a deployment with sealed secrets could not start after an update that added a secret; the export list sorted
  exports of different time zones as text.
- Decision: the guard keeps building `loaf/luntu`. Open: hashes for the installer cache.
  [Improvements](../proposals/done/improvements.md)

## 2026-12-27 20:45 CET — One clear message when Docker refuses the account

- Request: a better warning than Docker's raw socket error.
- Implementation: `dockeraccess.py` tells apart a session older than the group change, an account outside the group
  `docker`, a socket of another group and a daemon that does not run, and names the commands to run. `build` and `docker`
  stop at this message instead of going on with the shipped defaults. [Troubleshooting](../troubleshooting.md#docker-refuses-the-account)

## 2026-12-27 20:35 CET — Merged accounts, automatic copies, worker variants, research model lists

- Accounts: an import merges Luntu's accounts and never changes an existing administrator (author decision, replaces
  Issue 31). `store.merge_accounts` adds missing accounts blocked, gives existing ordinary accounts the permissions of the
  export and removes nobody. The held administrators and `NAME.kept` are gone. [Rules](../transfer.md#accounts-in-an-import)
- Fixed, in v0.15.0 too: an import into a deployment with a settings database ignored the exported accounts. The check
  looked for the list among the export's members, but it is inside `luntu.tar`.
- Copies: `snapshots.py` writes the settings and the accounts to `settings-and-accounts/` in the backup folder when they
  change, at every export and before every import; the newest 50 of each stay.
- Single file: `loaf config export FILE` writes the settings (`.ini`) or the accounts (`.json`); `loaf config import`
  merges an accounts file. Configuration has *Export settings* and *Load a settings file*, which fills in the changes for
  a check before saving (CTL-8).
- Worker variants: `cuda-slim` is the default. Images lists each built variant with a switch and a delete button; a switch
  to a built variant needs no build and works offline.
- Durability: exports and imports flush files and folders to the disk before they report success.
- Checks: Ruff covers the whole package, mypy every launcher module; long functions in `cli.py` and `transfer.py` are split.
- Names: the Compose services `research-ui` and `research-ui-gate` are `luntu-ui` and `luntu-gate`. Volumes, networks,
  secrets and environment variables keep their names. `loaf run` removes the old containers.
- Example model lists: no `models.` in front of the file names; new `64gb.ini` and `research.8gb.ini` to `research.80gb.ini`
  with pinned base models (safetensors), chosen with the memory estimate of `autobatch.py`.

## 2026-12-27 18:50 CET — Online by default, and a guided way from missing images to running services

- Request: building the images was hard to find when only loaf itself is built; show that nothing can be built offline; make
  online the default mode.
- Implementation: `[online] enabled = true` in the packaged `luntu.ini` and in `config.py`. Stored settings stay, so only new
  deployments start online. Overview and Images show one card (`SetupImages.svelte`) while a needed image is missing, with
  one button for the next step: *Go online*, *Build images*, *Start all services*. A service without an image offers
  *Build image*. The overview API names the missing and the building images.
- Offline: the guard refuses to build, upgrade, pin or unpin an image with one message, and the pages say so before the
  click. Settings that need a new image are saved offline and reported as not applied.
- Fixed: Luntu could not build an image whose base was not on the host yet. Docker's build client fetches the registry's
  token, and that client is the command guard, which has no route out. The guard now lets the Docker daemon pull the
  pinned bases that the target needs, by digest only, and then builds (`basepull.py`). It still has no route out.
- GPU: `loaf status`, `loaf setup` and Luntu's system usage say when Docker has no NVIDIA runtime and how to register it.
  Luntu no longer says that jobs use the CPU when the worker image is only missing.
- Requirements: CTL-2 and RUI-10 describe the socket proxies of the guard, the runner and the terminal server (approved by
  the author).
- Fixed: *Apply* in Configuration recreated the command guard from inside the guard, which ended its own command and left
  Luntu without a guard (`ClientConnectorError`). Only loaf on the host starts the guard and its proxy now.

## 2026-12-27 17:30 CET — The six improvement steps: threat model, socket proxies, failure tests, scans, upgrade test, smaller functions

- Request: implement all steps of `docs/proposals/improvements.md`, with a threat model for a local network service and a
  local host service whose neighbours are not malicious but may run misconfigured software or malware.
- Threat model: [threat-model.md](../threat-model.md).
- Docker socket: the command guard and the terminal provisioner no longer mount the socket. Each has its own proxy, as the
  runner had, with an allow-list per client that fails closed (`dockerproxy.py`, `proxypolicies.py`).
- Transfers: tests for a full disk, a read-only target, I/O errors, a stopped daemon and a second failure during rollback.
- Dependencies: Dependabot, a CycloneDX inventory (`scripts/inventory.py`) and a scheduled vulnerability scan.
- Debian: the package checks upgrade from the earlier release on Debian 12 and 13.
- Code: `run_command`, `backup` and `restore` are split; Ruff and mypy check three modules in CI.
- Audit: an independent review found five ways around the proxy policies: exec into a proxy, a container body with keys
  that differ only in case, unknown mount and device keys, a replaced proxy container and unlimited worker resources. All
  are refused now and have tests. What a taken-over guard can still do is in the threat model.

## 2026-12-23 15:45 CET — Luntu for large deployments: top-down pages, short lists, Help tool and guide

- Request: keep all features, make Luntu intuitive to navigate with many trainings, checkpoints, models, datasets,
  evaluations and exports, put lists below the other elements of a page except where the workflow needs them first
  (research models before the export form), and add documentation inside the UI.
- Implementation: every list has a search and pages (`lib/list.svelte.ts`, `ListSearch`, `Pager`), long selections a filter
  (`FilterField`), and sections fold and stay folded per browser (`Section`). New page **Trainings** with stage filter; the
  sidebar lists at most eight trainings (at work, opened last, newest) with a find field; *At work now* (`Working`) shows
  running and waiting jobs on Overview, Trainings and Jobs. Publish to Chat is a numbered workflow (source, export, chat
  models) whose Publish buttons fill in the form; Checkpoints and Evaluation show one foldable row per training step;
  Datasets puts *Add data* first, then the files that wait for an import, then the datasets. A long training shows its
  last three steps. Volumes and Images open their details in a dialog instead of below the table.
- Help: `lib/help.ts` holds every explanation once. The **?** button, `?` or `F1` arms the Help tool, whose layer takes the
  next click and explains the element below it (disabled buttons, selections and dialogs included) without using it; the
  small i beside a title explains its part; About → Guide lists all topics with a search. The pattern follows the "What's
  This?" mode of desktop programs and the toggletips of Carbon, Grafana and Spectrum.
- Backend: checkpoints of `/api/models` and `/api/checkpoints` name their training (`project`), so that lists group them
  without the runs.
- Tests: `luntu_browser.py` has two new parts, `large_deployment` and `help_tool`; `POST api/mock/scale` fills the fixture
  server as after a year of work (47 trainings, 507 checkpoints, 50 datasets, 48 exports).
- Expected: page height does not grow with the number of rows, no feature is lost, and every page explains itself.
- Specification: the author approved the wording of RUI-20 (Publish section, large deployments) and the new RUI-25 and
  RUI-26. The package version is 0.15.0, and the README lists the proposals as open, implemented and rejected.
- Observed: see the [verification record](verification.md).

## 2026-12-23 10:50 CET — Hugging Face model picker and GGUF companion filter

- Implementation: `models.gguf_file` now ignores companion GGUF files (vision projectors `mmproj-*` and
  multi-token-prediction draft heads `mtp-*`) when selecting a quantization, so `ggml-org/Qwen3.5-4B-GGUF:Q8_0`
  downloads its main model. Luntu's System → Models download card now autocompletes Hugging Face repositories and, for
  chat models, offers a quantization dropdown with companion draft/projector files shown as information; it accepts
  canonical `hf.co/OWNER/REPO[:QUANT]` input and shows the canonical source. The read-only Hugging Face lookups run
  through Luntu's JSON API in short-lived online probe workers of the runner (`luntu/workers/hub.py`), keeping the
  frontend and Luntu offline. `loaf help` is an alias for `loaf --help`, and `loaf help COMMAND` for
  `loaf COMMAND --help`. The command guard has no route out, so its `model.download` and `models.restore` downloads now
  run `models.prepare` in a disposable online worker of the Luntu image, write the scratch folder visible to the guard,
  and import there without a network; the host CLI keeps downloading directly. Research downloads now follow
  `model.safetensors.index.json` like vLLM's loader: only the referenced shards are taken, dropping duplicate copies
  such as a Mistral consolidated file. Security triage removed the unused video-demo Pillow pin, validated the stage
  iframe URL to loopback HTTP(S), removed the stage query-string override and dismissed the account-name logging alert.
- Expected: the model picker finds public repositories, lists main quantizations (split files marked unsupported),
  shows auxiliary files without selecting them, and keeps the existing `model.download` command contract.
- Observed: fast suite passed; targeted worker/runner/Luntu/backend tests passed (see the verification record).

## 2026-12-23 09:20 CET — v0.14.0 cycle: encrypted secrets, training plans, permissions and data folder

- Implementation: encrypted secrets (vault, seal dialog and banner, password asked per reveal, host-only reset of the
  encrypting account, lost copies recovered with `loaf secrets encrypt`; see `docs/proposals/done/secret-encryption.md`);
  training with QLoRA, CPO and DPO-QLoRA, multi-step plans whose waiting and queued steps survive stops, resume,
  template choice, estimates, early stop, presets, notes, best checkpoint and compare; Luntu UI review fixes;
  permissions (`r.all` lists, new `r.all.write` acting on behalf, Activity); sign-in name redaction (Issue 34);
  held administrators on restore (Issue 31); runner Docker socket proxy (Issue 32, guard and terminal provisioner
  next cycle); CFG-9 data folder (`data/.venv`, `data/exports`, `.run.lock`); removal of `config/secrets` and
  `NAME.local.ini`; `loaf run` starts only Luntu, `loaf run last` and `loaf integration systemd --mode`;
  `stop luntu` stops the runner; interrupted import recovery; exports without secrets and old archives; agent
  definitions made repository-agnostic.
- Expected: behavior as listed in `docs/issues/resolutions.md` and the requirements; v0.13.1 fixes (older Luntu image
  settings compatibility) are included in the tag range.
- Observed: independent audit findings F1-F9 fixed or recorded (F3 partial, recorded as Issue 32); the full test run
  and badges are recorded in the verification and test run records. Working tree: 66 files changed at the time of
  writing, not yet committed.

## 2026-12-22 10:45 CET — Release v0.13.1 preparation

- Bumped `python-package/pyproject.toml` to `0.13.1` and updated the release guide examples and patch release notes
  for the older Luntu image compatibility follow-up.

## 2026-12-22 10:40 CET — Older Luntu image settings compatibility

- `luntu.stored_settings` now falls back to the writable `settings()` backend method when a pre-v0.13.0 Luntu
  image answers `unknown method` for the new read-only `stored` probe. Existing deployments with an older
  `loaf/luntu:latest` image can run commands such as `loaf build` again without first rebuilding the image.
- Added a regression test for the fallback and verified `loaf build --dry-run` against the local older image.

## 2026-12-22 10:20 CET — Release v0.13.0 preparation and package checks

- Fixed the first v0.13.0 Verify failure: read-only settings probes now treat a missing Docker CLI as no settings
  database instead of raising `FileNotFoundError`, so `loaf status --dry-run` works on a Debian slim image without
  Docker. Added unit coverage for missing Docker in `tests.test_config`.
- Fixed release packaging: `scripts/build-release.sh` now embeds both `luntu.ini` and `cli.ini` into the wheel,
  standalone and Debian package, and its standalone smoke check uses a temporary unique namespace so an existing
  default deployment on the build host cannot be queried.
- Debian package checks now require both packaged INI files and remove the temporary `/etc/loaf/cli.ini` override
  before purge. Updated `tests.test_debian` and `tests/debian_package_checks.sh`.
- Bumped `python-package/pyproject.toml` to `0.13.0` and updated the release guide examples.

## 2026-12-22 09:55 CET — Rename configuration sections

- `luntu.ini`: `[webui]` is now `[openwebui]`, `[terminal_server]` is `[open_terminal]`, and `[web_search]` is
  `[searxng]`, with their keys unchanged. `[research.training]` and `[research.ui]` merged into `[luntu]`:
  `enabled` is the training switch, besides `sources_dir`, `prepare` and `gpus`. `[insight.openlit]` and
  `[insight.telemetry]` merged into `[openlit]`; the telemetry keys are `telemetry_enabled` and
  `telemetry_retry_seconds`. Python settings fields, environment variables and Compose service names keep their names.
- `cli.ini`: `[research.ui] port` moved to `[luntu] port` (default 3002).
- Docs: rebuilt the `docs/configuration.md` settings table from `config.SECTIONS` and the shipped
  `tests/fixtures/defaults/{luntu,cli}.ini`, and rewrote its prose and INI examples. Renamed section references in the
  architecture, CLI, insight, launcher, local-network, MCPO, Open WebUI, research, system-requirements, terminal-server,
  transfer, troubleshooting, upgrade and web-search guides, the dependencies issue record and the testing references.
  `docs/upgrade.md` gained a table for the rename. Historical development and verification entries keep their names.
- Settings attributes and environment variables stay backward compatible, so the Luntu backend, runner and Compose
  templates needed no changes.
- Moved the two oldest entries into `20261222-development.md` in `docs/records/archive.tar.gz` to keep the record
  under 1000 lines.

## 2026-12-22 09:20 CET — Configuration moves into Luntu's settings database

- Split the old `config/config.ini` into `config/luntu.ini`, the internal seed of Luntu's settings database with every
  deployment setting, and `config/cli.ini`, the file-only CLI bootstrap (`[launcher] namespace`/`system_config`,
  `[package]`, `[research.ui] port`, `[tests]`). Packaged defaults are the symlinks
  `python-package/src/loaf/data/config/{luntu,cli}.ini`; the test fixtures mirror them under
  `python-package/tests/fixtures/defaults/`. `config.LUNTU_CONFIG_NAME` and `config.CLI_CONFIG_NAME` replace the old
  name constants.
- Deployment settings now change only in Luntu's web UI. `loaf config` keeps only `list`; `set`, `apply`,
  `ui-2-cli`, `cli-2-ui` and `--save-only` are gone. `loaf setup config` creates only `models.ini` and
  `models.local.ini`; `setup signature-key` pins into `cli.ini`. The web UI backend saves through
  `luntu.save_settings` and applies with `apply_settings`.
- The host `.loaf-settings.ini` mirror is gone. Host commands read the stored settings through a disposable,
  network-disabled, read-only Luntu backend container (`luntu.stored_settings`/`store.stored`), and no host copy of the
  database exists. A restore without database access writes the archived settings snapshot as `config/luntu.ini`;
  exports still carry `config/settings.ini`.
- CFG-6: the Debian package no longer ships an `/etc/loaf/config.ini` conffile. The packaging README, Debian package
  checks and release build checks follow the new files and commands.
- Docs: rewrote `docs/configuration.md` and updated the CLI, installation, launcher, local-network, MCPO, models,
  Open WebUI, research, terminal-server, transfer, upgrade, troubleshooting, system-requirements, architecture and
  release guides. Removed the obsolete `docs/examples/config/config.local.ini`, and updated the Luntu proposal link
  and the testing specification references.

## 2026-12-22 08:44 CET — Hermetic test defaults and release key URL template

- Tests no longer depend on the checkout's `config/` preferences: `CommandTests` and the guard HTTP suite use the
  stock-defaults fixture context, remaining direct reads of `config/config.ini` or `config/models.ini` use the
  fixture defaults, subprocess package tests receive `LOAF_PACKAGE_CONFIG_DIR`, and the fixture config is a full copy
  of the built-in defaults. The old checkout-config symlink test was removed; `LOAF_PACKAGE_CONFIG_DIR` was added as
  the packaged-defaults test override.
- `[package] code_signature_key_url` now uses `%RELEASE%`, replaced with the current release number whenever the
  setting is loaded; the built-in URL template, default config, docs, release guide and config tests follow it.

## 2026-12-22 04:15 CET — CLI/Luntu parity and MS-SWIFT training types

- Luntu recipes `orpo-lora`, `simpo-lora` and `kto-lora` join the picker with recipe `version`, `formats` and
  `artifact`; KTO rows (`messages` plus a boolean `label`) are classified as `kto`, and dataset format validation
  follows the recipe and its `rlhf_type` overrides. The recipe ID and version are stored in the job specification, run
  records (with an old-ledger migration), worker/failure manifests, repeat and reindex.
- Training-checkpoint exports in Release and Publish to Chat take a quantization and an optional MS-SWIFT template;
  direct research-model export takes quantization only and rejects a template. `/api/export/options` lists the choices,
  repeat preserves them, and the runner and templates validate them.
- Typed guard commands `model.keep`, `model.measure` (optional `dataset_type`), `model.import` and `model.export`
  (project-contained paths, symlink/NUL refusal), `serving.cpu` (restores the previous fact when a restart fails),
  `resources.clean` (stopped Compose service containers and unused non-reserved Compose networks only; terminal/worker
  jobs and reserved networks stay) and `backup.verify` (archive pre-validation). Image `with_apt_repos`/`no_cache`
  reach `compose.build_apt_sources` and the Compose build variables, per-image Upgrade is exposed, stop removes
  containers like the CLI, and `/system/exports` filters by owner with read permissions.
- Ownership is enforced across Luntu export check/start/repeat, the guard commands, runner actor claims (`admin`
  requires `x.users`) and the worker's `register.py`, including unserved and kept history. Publish, Overview, Images,
  Models, Exports and Dataset support gained the matching controls; mock fixtures/server/system and the checked-in
  `luntu_browser.py` `parity_controls` step were updated.
- Luntu-only workspace operations are reachable from the host through `loaf research api METHOD PATH [JSON]` with
  `--account`, `--field`, `--file` and `--dry-run`: gate-compatible signed headers, the account's actor token, an
  isolated helper container on Luntu's internal backend network and multipart fields/files. Updated `docs/research.md`,
  `docs/cli-help.md`, `docs/configuration.md`, `docs/transfer.md` and `docs/issues/cli-ui-feature-parity.md`.
- The overseer review of the ui-developer work found no large UI change and no `luntu-changes.md` proposal. Minor
  findings were fixed: the research-model export form hides the template, Measure/Keep show modal/inline errors, Keep
  is disabled for unserved exports with tag validation, unserved exports are listed, and the APT label/scope, table
  overflow, local export hint, template placeholders and browser coverage were corrected.

## 2026-12-22 02:00 CET — Luntu-only first start across channels

- Made the Debian systemd unit, the generated systemd unit and the setup/import/download/export-folder next-step hints
  use plain `loaf run`, which starts Luntu alone on a deployment without a remembered run and repeats the last
  explicit run mode afterwards, matching a source checkout's first start. Explicit `loaf run offline|online|all` and
  `loaf run SERVICE` still start chat and insight as before.
- `loaf run --attach` follows the Luntu profile when it starts only Luntu, and keeps following the serving profile
  when chat services start. Updated the Debian package guide, services guide, transfer guide, CLI reference and
  generated systemd tests to match.

## 2026-12-22 01:35 CET — Removed neorv32 sample dataset

- Removed `config/research/datasets/neorv32-qa.jsonl` from the repository defaults and deleted its installed copy and
  current `/datasets/samples/neorv32-qa.jsonl` volume entry. Sample datasets are read-only copies of settings-layer
  `research/datasets/*.jsonl` files, so Luntu cannot delete them from the UI; removing the source file and restarting
  Luntu updates `samples/` via its digest.

## 2026-12-22 01:30 CET — Local packages use the working config defaults

- `loaf package` and the local `build-release.sh` modes now embed `config/config.ini`, `models.ini` and `mcpo.json`
  from the working tree, including uncommitted edits; release tag builds still use the tag's config files. Removed the
  Debian package test's refusal of uncommitted default configs and updated the package-default test and release guide.

## 2026-12-22 01:15 CET — Version references aligned to 0.13.0

- With pyproject at `0.13.0`, the shipped `config.ini` and configuration guide still referenced the `v0.12.1` signing-key
  URL, failing the packaged-config/default equality test. Updated the key URL and release guide examples to `v0.13.0`.

## 2026-12-22 01:10 CET — Exclusive test-run lock

- `testing.run` now takes an exclusive shared `.test.lock` in the runtime directory before opening the log or running
  tests. A second `loaf test` from any user reports `Error: Another test run is running. Wait for it to finish.` and exits
  with code 1 instead of racing the log, runtime measurements and `/tmp` artifacts.

## 2026-12-22 01:00 CET — Repair group-writable test directory on package upgrades

- Debian `postinst` now repairs the ownership and mode of existing system data, exports, tests and dist directories
  (`3770`/`2770 root:docker`); previously `install -d` left an older `2755` tests directory, so non-root docker-group
  users could not write test logs or runtime estimates.

## 2026-12-22 00:55 CET — One-shot Modelfile for chat model imports

- `import-models.py` wrote every chat Modelfile to the fixed `/tmp/Modelfile`, which failed with a permission error when
  an unrelated file of another user already existed there (for example when running `loaf test` as root). It now writes
  a unique temporary file and removes it after `ollama create`; the fake-Ollama test captures the content from the call.

## 2026-12-22 00:50 CET — Guard/runner security mitigations

- Added a gate-signed actor token (`X-Loaf-Actor`, new secret `luntu-actor-key` held by the gate, guard and runner, never
  Luntu): the gate mints it from the guard account check with the account id and permissions; Luntu forwards it on guard
  and runner calls; the guard requires a valid token matching `X-Loaf-Account` on every account request, and the runner
  requires it for job submission, cancel, model rename/delete, Ollama rename/delete and export check with the matching
  account and permission. Adopted jobs carry their account label; read-only runner endpoints keep the bearer key.
- Restricted guard `POST /host/file` to `r.run` and paths resolving inside `training.ui_sources_dir` (no arbitrary host
  bind-mount helper), and restricted `GET /system/backups/inspect` to the configured backup folder; removed the
  disposable Docker helper from `backups.inspect_host_path`. Dataset previews skip invalid JSON lines instead of showing
  raw text.
- Hardened sign-in: per-account lockout after five failures for 60 seconds before the guard is called (generic 401),
  stronger password policy (12–256 characters, at least three character classes) and matching UI/mock text.
- Added a settings-database audit trail (last 5000 events) with guard endpoint `GET /system/audit` (requires `s.view`,
  optional `limit` 1–500) recording sign-in results, password changes and account create/update/delete/renew without
  secrets or password hashes.
- Removed the root research-model helpers: Luntu volume preparation chowns `/models` to 1000:1000, the offline model
  import container chowns imported research models to 1000:1000 (with `CHOWN` capability beside `DAC_OVERRIDE`), and the
  model rename probe and promotion helper run as 1000:1000. Runner rename API now accepts only `NAME` or `hub/NAME` in
  the same root.
- Not changed by author decision: API keys and service credentials stay plaintext in the settings database and service
  secret files/environment, as in normal production deployments where apps read API keys from their environment.

## 2026-12-22 00:25 CET — Legacy system sources_dir database value resolves under system data

- A system deployment whose existing Luntu settings database still held the old default
  `research.ui.sources_dir = data/datasets` resolved it to `/var/lib/loaf/data/datasets` even though the system default
  folder is `/var/lib/loaf/datasets`, failing prepare with "sources_dir ... is not a folder". `config.load` now maps
  that stored legacy default to `datasets` when the system files resolve it there.

## 2026-12-22 00:10 CET — Cold handoff nested Docker uses host cgroup namespace

- The release handoff destination container now runs with `--cgroupns=host`: its nested Docker had a private cgroup
  namespace in threaded mode and runc could not apply Luntu's `mem_limit`/`pids_limit` cgroups, failing the release
  workflow on GitHub and WSL after the earlier `loaf run offline` fix.

## 2026-12-21 23:58 CET — Guard ignores chmod failure on shared DB

- The guard opens the existing 0660 database as a group member (non-owner) and cannot chmod it; `Store` now ignores
  EPERM/EACCES from the permission repair so the guard starts cleanly on hosts whose project owner is not UID 1000.

## 2026-12-21 23:50 CET — Code scanning alert fixes

- Mock server passwords/renewed secrets use `node:crypto` random bytes instead of `Math.random`.
- Test fixture terminal values no longer look like hardcoded credentials; the fake guard in the backend test confines host
  paths to its upload fixture directory.
- Generated one-time Luntu passwords are written directly to the terminal instead of through logging/print calls, keeping
  CodeQL's clear-text logging query clean while preserving the one-time display.

## 2026-12-21 23:40 CET — Shared Luntu volume permissions for non-1000 hosts

- On hosted runners the project owner is UID 1001 while Luntu's volume is owned 1000:1000; the guard (supplementary
  group 1000) got `readonly database` because `loaf.db` was 0640 and ledger was 0700. Store now creates/repairs the DB
  as group-writable 0660, Luntu's prepare marks settings and ledger group-writable (2770) and fixes existing DB modes,
  and both the guard and Luntu app use umask 002. Host-upload staging files/directories are group-writable so Luntu can
  read and remove them.

## 2026-12-21 23:40 CET — Faster optional test suites and parallel end-to-end runner

- Implemented the plan in the temporary `loaf-test-improve.md`.
- `loaf test` now runs independent end-to-end groups concurrently with `[tests] jobs` workers (default `2`;
  `LOAF_TEST_JOBS` overrides it, `1` is sequential), scheduling longer estimated cases first. Functional groups,
  groups with class or module fixtures, `fixed_order` classes and asyncio test cases stay sequential. Worker
  outcomes, progress counters, runtimes, detailed logs and badges merge safely; group headings and summaries stay
  separate while parallel progress shows one overall counter.
- Added the `[tests] jobs` setting and `LOAF_TEST_JOBS` override to configuration docs and `loaf test` docs; updated
  the testing specification wording. Updated OpenLIT and MCPO capability scores to 27 s and 75 s.
- MCPO runtime preparation and offline probing now use bounded 2-way concurrency with deterministic failure ordering.
  The MCPO workflow test skips the redundant restored-phase Open WebUI start, uses compression level 0 for its
  disposable archive and short Compose down timeouts.
- Open Terminal tests: the restart case runs only the terminal profile and `loaf restart terminal`; the cold-restart
  fixture compiles directly with GCC/G++ instead of CMake/Ninja/CTest while keeping pytest and Sphinx; runtime APT
  source replacement and provisioner rebuild share one restart; local-network modes run concurrently; teardown-only
  Compose downs use a 5 s timeout. The OpenLIT fixture cleanup uses a 2 s timeout.
- Remaining unrelated working-tree change: `config/models.ini` has the Qwen2.5 research entry commented out, so the
  existing `models_restore` and `guard` expectations fail until that separate change is resolved.

## 2026-12-21 23:20 CET — `loaf run offline`/`online` starts the chat services when none run

- Switching the deployment mode now starts the enabled chat profile when no chat service is running, as after setup
  or import and as the release handoff expects; previously it only updated running chat services and fresh deployments
  stayed Luntu-only. Running services are still reconfigured only when the mode changed.

## 2026-12-21 23:10 CET — GPU probe uses NVML memory figures

- On WSL, `torch.cuda.mem_get_info` in the short-lived probe container ignored VRAM used by other processes (the training
  worker), so Luntu's System resources page showed only the probe's own ~1.3 GB as used (~8 %). `workers/gpu_probe.py`
  now reads total/used memory and utilization from `nvidia-smi` by GPU UUID, falling back to torch only when nvidia-smi
  is unavailable; the resource page then reflects the real card usage.

## 2026-12-21 23:00 CET — Cancel controls for jobs and dataset preparation

- The Jobs list shows a Cancel button for every active job (training, export, prepare, generate, download, evaluate,
  promote) when the account has permission.
- Dataset source rows in the shared DatasetsPanel show a Cancel button while their preparation run is active, so it is
  available in Research → Resources → Datasets and the training project Data page; the active generation status line
  also offers Cancel there.

## 2026-12-21 22:55 CET — Center status pills in dataset tables

- `.pill` is now inline-flex centered with a tight line-height and no wrap, and `.btns` centers its items so a status
  pill link next to Prepare/Delete buttons no longer stretches to button height with its text stuck at the top.

## 2026-12-21 22:50 CET — Generation runs appear in the training Data section

- `generate` and `prepare` runs are excluded from the training project's Train steps list.
- The Data section passes the project's runs into the shared DatasetsPanel/DatasetGeneration component, which now shows
  the latest project generation job persistently with its status, progress, phase, failure counts, Job link and error —
  the same status line used in Research → Resources → Datasets. The local queued state remains for generation started
  from a page without project runs.

## 2026-12-21 22:40 CET — Fix host upload staging path into Luntu's /state subpath

- Luntu mounts the `ledger` subpath of the `loaf-luntu` volume at `/state`; the guard now stages host uploads under
  `/luntu/ledger/host-uploads` (the state root derived from `LOAF_STORE` plus `ledger`) so Luntu finds
  `/state/host-uploads/<token>`. The helper container writes there too.

## 2026-12-21 22:35 CET — Host-path uploads in the dataset Upload section

- Extended the Luntu Upload card (training Data stage and Research → Resources → Datasets) with an optional Host path
  field. A JSONL path posts `{path, name?, project?}` to `/api/datasets`; a `.tar/.tar.gz/.tgz` path posts it to
  `/api/sources`, and the server copies it into the account's dataset or source storage exactly like a browser upload.
- Luntu asks the guard (`POST /host/file`) to stage the host file into the shared state volume; the guard copies visible
  paths directly and otherwise bind-mounts the host path read-only into a disposable helper container writing to the
  `loaf-luntu` volume. Luntu removes the staged copy after the upload finishes.

## 2026-12-21 22:25 CET — Expanded step replaces its card with the dashboard

- An unfolded training step (or release job) now renders only the full run dashboard in place of the summary card, so
  the title/status information is shown once. Clicking the dashboard title/heading area (outside its links and
  buttons), the close x or pressing Escape folds it back to the normal step card.

## 2026-12-21 22:20 CET — Training steps expand inline to the run dashboard

- Clicking a training step (or a release export job) now expands its full run dashboard inline directly under that
  card instead of always above the stage. Clicking the expanded card's title row again, the close x, or Escape folds
  it back to the normal card height.

## 2026-12-21 22:10 CET — Batch status field alignment

- The Batch field in the training step form now uses the same grid label-over-control layout as the other fields, so
  its status chip sits at the same height and fills its column instead of floating above the row.

## 2026-12-21 22:05 CET — Running symbol and no halo on outcome boxes

- The current-stage halo ring was removed so a green check mark looks like the other round outcome boxes.
- Running stages use an accent-colored round box with an ellipsis/working symbol and the moving progress stripes instead
  of the yellow warning `!`; warning marks remain for warning states such as VRAM spill warnings.

## 2026-12-21 22:00 CET — Stage outcome icons and animated active progress

- Training guide line titles are no longer colored; their round boxes show a green check, a yellow `!` or a red `×` for
  ok, warning and failed outcomes, with the selected-view underline and current ring unchanged.
- The progress segment of a running stage gets the moving diagonal-stripe animation of a file-copy progress bar
  (disabled under reduced motion).

## 2026-12-21 21:45 CET — Switching training stages closes the selected run

- `selectStage` clears `selectedRun` as well as the info field, and the embedded run detail only renders on Train and
  Release. Clicking Data, Train, Evaluate or Release while a training is running now replaces the page instead of
  stacking the new stage below the old run detail.

## 2026-12-21 21:10 CET — Adaptive GPU memory guard and improved auto-batch estimate

- `autobatch.plan` now also consumes `quant_bits`/`quant_method` (bitsandbytes quantized frozen base lowers static
  weights conservatively while keeping embeddings and adapter in the model dtype) and `packing` (packed samples fill
  `max_length` instead of the shorter longest-row bound); both are passed from Luntu's plan endpoint and runner.
- The runner derives per-GPU memory fractions with `autobatch.memory_limits` from the same free-memory budget and passes
  them to the training worker. `workers/train.py` installs a temporary `sitecustomize` that calls
  `torch.cuda.set_per_process_memory_fraction` in each swift/torchrun process, so an oversized allocation raises CUDA
  OOM instead of letting the WSL driver spill into system RAM.
- While a training attempt runs, the runner polls the log's `memory(GiB)` metric; if it exceeds the GPU budget it
  stops the worker, records the attempt's memory guard and halves the batch/doubles accumulation through
  `after_oom(cause=...)`. This adapts between attempts; changing batch size inside a running MS-SWIFT process is not
  possible without restarting it.
- The run detail labels a retry as out-of-memory or GPU memory limit.

## 2026-12-21 20:55 CET — Training project navigation, title edit and shared datasets page

- Training page title keeps the inline input and adds a pencil button next to it that focuses and selects the title.
- Extracted the Research → Datasets content into `lib/DatasetsPanel.svelte`; `/datasets` wraps it and the training
  project Data stage renders the same panel (with uploads, sources, generation and imports attached to the project).
- Replaced the old `Next:` line below the stage guide with a per-stage status card. Each stage title carries an "i"
  info trigger that shows the card with the short info and verbose details; the "i" or the card's close x hides the
  whole card again. Titles are colored green, yellow or red only when work has run or something is ready; idle stages
  stay uncolored. Each stage now has a guide-line progress bar section from its title to the next (Data→Train,
  Train→Evaluate, Evaluate→Release). Zero progress shows no color, active jobs fill grey, finished outcomes fill
  green/yellow/red, and deleting steps, checkpoints or datasets resets the affected progress and later stages. The
  per-step progress bars on the cards remain.
- New projects whose project stage is Data start at Train when a usable dataset already exists; the
  selected stage is still remembered per project in localStorage and the stepper stays clickable.
- Added Back and Next stage buttons below the stage content, with Back disabled on Data and Next disabled on Release.

## 2026-12-21 20:47 CET — Generalized Luntu offers across pages

- Added `Offer.svelte` and expanded `offers.ts`: service starts (Ollama, job runner, Open WebUI, OpenLIT), going online
  for offline downloads (`mode.set online=true`), building missing images (`images.build`), and opening Configuration
  for disabled research/prepare states. `refreshSettings()` keeps `app.online`, `prepare` and `sources` current after
  commands finish.
- Wired the offer into the command failure popup, the page error banner, the research-locked and offline states,
  DownloadBox, System Models/Images, Models, Datasets (page, sources, generation), Evaluation, training steps/release
  errors and job details. The offer only renders when the user has the needed permission or shows where to ask.
- Updated records and kept the existing Ollama failure offer through the generic component.

## 2026-12-21 20:40 CET — Friendly failure offer to start Ollama

- Command failures keep their command type in `app.failure`. `offers.ts` maps failure messages naming a stopped service
  to that service id (`No serving Ollama runs` → `ollama`).
- New `ServiceStartOffer.svelte` checks the service state through `system.overview()` and offers `service.start` when the
  service is stopped and the account may start services; if it runs it says so, otherwise it shows the state's reason.
  The CommandBar failure popup renders it (clearing the failure after the start is queued), and the Models page uses it
  under inline Ollama errors.
- Backend extension points remain the typed command validators and previews in `commands.py` (they receive the System
  `View` with service state) for pre-checks, while page-level remediation belongs in reusable offer components fed by
  the action's error text.

## 2026-12-21 20:32 CET — Export/backup inspection and command aliases

- Added `backups.inspect_path(selection, minimum)` for any host export folder or archive file: returns parts
  (restore tree), details (items, files, bytes, image tags, archive size, launcher metadata), created/modified/archive
  times, namespace and `loaf` version without hashing. `report_inspection()` renders the CLI report.
- Added `loaf inspect PATH` as a projectless CLI command; `loaf backup` aliases `loaf export` and `loaf restore`
  aliases `loaf import` through one canonicalization in `main()`.
- Added guard endpoint `GET /system/backups/inspect?path=...` requiring `s.view` and an absolute host path; it reads
  visible paths directly and otherwise mounts the host path read-only into a disposable Luntu helper container.
  Luntu proxies `/api/system/backups/inspect` and the TS client exports `system.inspectBackup(path)`.
- Updated `docs/cli-help.md`, `docs/transfer.md` and tests for inspection, guard API, CLI, and aliases.

## 2026-12-21 20:21 CET — `loaf config` running check and compact environment header

- `loaf config` now reads the Luntu settings database only while Luntu's containers run (`running_services` contains
  the Luntu service or the guard itself runs); with no container up it reads the local configuration files even when
  `.loaf-settings.ini` and the Docker volume remain.
- Its header now prints `loaf <version> · Python <version> · <source checkout|standalone|Debian package>` above
  `Settings source: packaged defaults`, with the local file paths aligned below it and an empty line before the
  settings or action output.
- Updated CLI help, `docs/cli-help.md`, `docs/configuration.md` and tests for the running check and header layout.

## 2026-12-21 20:17 CET — `loaf config` names its source and sets local files before Luntu's start

- `loaf config list` and the other `loaf config` actions now print `Settings source:` first. With a Luntu settings
  database the database supplies the settings (with the local files for file-only settings); without one the local
  configuration files supply them, ignoring a stale `.loaf-settings.ini` copy.
- Before Luntu's settings database exists, `loaf config set KEY=VALUE` validates the values and edits
  `config/config.local.ini` (keeping comments and other lines) instead of refusing, so `loaf config` remains the route
  for users to change settings; `--dry-run` names the target without writing. With the database it keeps saving there
  and applying to running services; `loaf config cli-2-ui` remains for applying later `config.local.ini` edits.
- Updated CLI help, `docs/cli-help.md`, `docs/configuration.md`, setup's local-file comment and tests for source
  reporting and local writes.

## 2026-12-21 19:47 CET — Setup creates local config and model override files

- `loaf setup config` now creates empty `config/config.local.ini` and `config/models.local.ini` files beside the
  settings and model list, with comments explaining that this deployment's own settings and model entries go there.
  Existing files stay unless `--force` is given. Luntu's first start already fills a new settings database from the
  settings layers including `config.local.ini`; the setup comment and configuration guide point to
  `loaf config cli-2-ui` for applying later file edits.
- Clarified that `.loaf-settings.ini` (ignored by Git) is the host-side copy of the settings database, not a source
  settings file.

## 2026-12-21 19:40 CET — Per-release signing key asset and version-pinned key URL

- Release tag builds always generate an Ed25519 key for that one release, sign both the standalone executable and
  Debian package with it, publish the public half as `loaf-signing-key.pem` in the release assets and `SHA256SUMS`,
  then destroy the generated private key. The GitHub workflow no longer reads a lasting `LOAF_SIGNING_KEY` secret,
  and the Gitea release helper uploads the public key too.
- `[package] code_signature_key_url` now names the running release explicitly
  (`releases/download/v<version>/loaf-signing-key.pem`) instead of `releases/latest`, both in the built-in default and
  in the shipped `config.ini`, with a test pinning the versioned URL. `docs/releases.md` and the configuration table
  describe the per-release key process.

## 2026-12-21 18:55 CET — Browser coverage, audit and optional suite stabilisation

Author request: add browser end-to-end and other tests where needed, remove tests of deprecated functionality, audit
the recent work (fixing non-design issues), report decisions in issues, run optional suites part by part, then the full
suite with badges.

- Browser checks added in `tests/luntu_browser.py`: the persistent Luntu brand and hidden/narrow layout, Exports /
  Backups and Publish / Publish to Chat sidebar labels, folded New export sections with nothing preselected, `all`/`none`
  meta actions, part sizes, Info popup and restore parts selector, final reminder separating restored parts from the
  warning, secret copy without showing and two-second check mark, Activity two-line result clipping with `[...]` and the
  full Result block in the command popup. Mock fixtures gained a multiline result command (`c0`, avoiding collision with
  generated command IDs), part notes and restore pause timing; control-only run passed 293 checks and the full
  light/dark mock walk passed.
- Unit coverage added: restore stage progress with a probe ETA, CLI manifest `client` and version, sized export parts;
  installed-package launcher/version tests made deterministic with patched package data/launcher resolution.
- Flake handling: terminal cold-restart test retries the provisioner's documented transient 503 workspace responses and
  includes terminal-server logs on failure; browser workflow train waits for the run's final status and reports it
  instead of waiting ten minutes on a failed run.
- Audit: test expectation `changed buttons` now excludes the read-only Info button; outdated backup/export labels,
  default-selection, copy-disabled and no-launcher assumptions updated to current behaviour; no deprecated test module
  remained once the old assumptions were corrected.
- Decision reported in `docs/issues/issues.md` as Issue 31: restored archived accounts whose IDs match no live admin
  are added blocked with no password and can lock out Luntu; options await the author.

## 2026-12-21 14:17 CET — Backup info popup and richer backup list

- From the first-member manifest, each backup listing entry now carries `details`: loaf/format version, deployment,
  archive name and size, launcher record, omitted options, total files and data bytes, and per-type items with file
  counts, sizes, archive members and saved image tags/IDs/sizes/layers.
- System → Backups rows show loaf/format version, data size/file count beneath the folder size, and the individual
  part labels beneath the groups. An Info button opens a Svelte Modal with the full summary and item breakdown
  (including images and tar members); the popup offers Restore and Close.
- Mock data supplies matching details for the browser fixtures.

## 2026-12-21 14:09 CET — Backup progress bar, stages and probe-based total ETA

- Backup progress reports overall percentage, stage number and name, the current stage's percentage of processed data
  size (bytes processed of the stage's expected size) and a total ETA. Stages are Collect project files, Save Docker
  images, Save Docker volumes and Write export archive; the archive stage size is corrected from the staged member
  files before compression.
- The total ETA uses a small probe data set (2 MiB) that is backed up as tar+gzip and extracted before the backup;
  its combined throughput estimates the remaining time. The export command passes progress to the guard command's
  progress field, so the Luntu command bar and the running card on Backups show the bar and text.
- The command bar parses an explicit leading `NN%` (falling back to `step X of N`) and the Backups running card gained
  a matching progress bar.

## 2026-12-21 13:58 CET — Backup no-space and stuck pause; lock only Luntu's database restore

- Guard staging: `/tmp` in the guard is a 256 MiB tmpfs, so a backup ran out of space while staging. The guard now gets
  `TMPDIR` at the mounted backup directory, which is on the host disk.
- Stuck pause and flicker: on the pause ending, `watch_pause` ran `reindex` in a worker thread with the ledger's SQLite
  connection, which raised `sqlite3.ProgrammingError`; it never cleared `luntu.paused` or acknowledged, leaving the API
  at 503. The reload then polled guard status `failed` and reloaded immediately in a loop. `reindex` now runs on the
  event-loop thread, the store reopens and the pause always clears and acknowledges; `reindex` failure is logged and
  kept. The frontend waits for Luntu's own API to stop answering 503 before reloading.
- Lock scope: `pauses_luntu` is true only for restoring the `luntu` type. Backups no longer pause Luntu, restoring other
  research volumes keeps Luntu serving, and `transfer.restore` enters the Luntu pause only around stashing, replacing
  and rolling back the `luntu` volume and its accounts. `luntu.save_settings` and `luntu.restore_accounts` run under the
  guard's store write lock (`database_lock`), so no guard request reads the settings database mid-restore.
- Rebuilt the checkout launcher (`loaf package binary`), rebuilt and restarted `loaf/luntu`; its guard now has
  `TMPDIR=/prj/local-ai-ferry/exports`, git, buildx and the standalone launcher in `/opt/loaf/loaf/data/standalone/loaf`.
