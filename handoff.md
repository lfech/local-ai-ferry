# Handoff for Claude Code — 2026-12-18 20:15 CET

## Repository state

- Branch: `llm-research`, base commit `221e10c`. `main` was intentionally not merged (author's choice).
- All work is in the working tree, nothing is committed (commits need the author's GPG key).
- `handover.md` was deleted after its items were taken over; its deletion is unstaged while the index still has an added copy (`AD`). Use `git add -A` (or `git add -u handover.md`) when preparing the author's commit.
- No test containers, volumes or networks remain; the author's default deployment (10 containers) was not touched. Local `loaf/*:latest` images were rebuilt from the current tree by the test/build runs.
- The current tree includes the issue round 1–26, the Luntu GPU check, follow-up fixes, and the independent audit fixes.

## What was completed

### Earlier follow-up

- Ollama manifest digest: `DIGEST_SCRIPT` now prefers `manifests-v2/` links over legacy `manifests/` downgrade anchors and defaults untagged names to `latest`; unit test pins the real `smollm:135m` behavior (`b0b2a461…` vs `1f641746…`).
- Luntu frontend: fixed invalid CSS `# RUI-13` comment, rebuilt `svelte-check` and `npm run build`; added memory-spill mock data and `luntu_browser.py` assertion; mock passed 30 checks in light/dark.
- Test output: `TestProgress` wraps status rows to terminal width so narrow terminals redraw in place rather than repeat status lines; `ModelWorkflow` fixtures capture download/import output so fixture logs do not spill into live progress.
- Debian package: `package-data` now includes `luntu/workers/*.py`, `data/packaging/debian/*`, and the frontend `.gitignore`; package-data test uses real glob semantics and checks packaging; MCPO extraction has a checked-member fallback for Python 3.11.2; tests no longer depend on pip metadata, `Path.resolve` extra stats, or host Docker in Debian checks.
- Browser/terminal: removed the now-managed `--check_model` argument from the browser workflow fixture and added page-load retries; terminal cold-restart and browser workflow pass when run alone (earlier failures were concurrent Docker network-pool exhaustion).

### Independent audit fixes

- Luntu (`luntu/store.py`, `app.py`, `tests/test_luntu_backend.py`):
  - `delete_project` removes run folders and empty project dirs; reindex does not resurrect deleted projects/runs; runs referenced by another project stay.
  - `DATASET_PATH` matches the real `/datasets/accounts/<id>/data.jsonl` path.
  - Reindex validates malformed restored records per entry and skips symlinked directories; later valid records still index.
- Research export (`training.py`, `swift/export.py`, `cli.py`, `tests/test_training.py`, `tests/test_swift_export.py`):
  - Pending exports resume before existing-model refusal when manifest and pending `chat-import.json` (including live digest) match.
  - `finish_export` is crash-safe/idempotent; `record_import`/`finish_export` are inside cleanup handling; `write_output` writes atomically.
  - Export manifest records the effective template; resume checks template, pending `model.gguf` size/SHA-256, checkpoint files, and base model identity.
  - `write_accounts`/`ensure_ui_keys` create config dirs through `setup.make_directory` (setgid parents become `2770`, secrets `0640`; non-setgid keeps umask/owner-only).
- Transfer (`transfer.py`, `tests/test_transfer.py`, `tests/test_restore_destinations.py`):
  - Config exports exclude terminal key, Luntu accounts/passwords/signing/runner keys, and all configured insight secrets by resolved path regardless of suffix; CLI review calls pass `settings`.
  - Added opt-in `RUN_OFFLINE_WHEEL_CHECK=1` restore test against the real wheel cache.
- MCPO runtime tests extended for Python 3.11.2 fallback: safe/unsafe links and special files.
- Updated `docs/records/development.md`, `verification.md` (oldest rows archived in `docs/records/archive.tar.gz`), `docs/proposals/llm-research/devstate.md`, and cleared resolved issue entries.

## Verification already run

- Fast suite: `1042 OK, 83 skipped` — `cd python-package && RUN_DOCKER_TESTS=0 ../.venv/bin/python -m unittest discover -s tests -t .`
- Debian package workflow on Debian 12 and 13: `2 OK` (`tests.test_debian`, `RUN_DOCKER_TESTS=1`).
- Swift CPU end to end: `3 OK` (`tests.test_docker_swift`, `RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1`).
- Luntu GPU end to end: `3 OK` (`tests.test_luntu_runner.LuntuGpuEndToEndTests`, `RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1`).
- Browser workflow: `6 OK` (`tests.test_browser_workflow`, `RUN_BROWSER_TESTS=1`).
- Terminal cold restart: `1 OK` (`RUN_DOCKER_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1`, specific test).
- CPU model workflow: `6 OK` (`RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 tests.test_docker_gpu.CpuModelWorkflowTests`).
- OpenLIT native administrator gate: `OK` (`RUN_DOCKER_TESTS=1 tests.test_docker_native_accounts.OpenLITNativeAdministratorTests`).
- Targeted audit suites: Luntu 218 OK (5 skipped); export/secrets 106 OK; transfer/restore 109 OK (1 skipped); MCPO runtime 20 OK.
- Optional offline wheel restore: `RUN_OFFLINE_WHEEL_CHECK=1` restore destinations `4 OK`.

Note: in the Kilo sandbox the unmapped docker group makes `os.fchown` return EINVAL; tests were run with a local `/tmp/kilo/sandboxpatch/sitecustomize.py` shim mapping that to `PermissionError`. The shim was removed and no repo file was changed by it. On the host, the plain commands should work.

## Remaining items (author-only / verification gaps)

1. Author decisions: mark `RUI-11` `[x]`; decide whether `luntu` and the runner keep `cap_add: [DAC_READ_SEARCH, SETUID, SETGID]` outside issue 3.
2. Author must review and commit the working tree (GPG), and approve the contract history/file-plan wording update (8.1; include `files.py`, `metrics.py`, `workers/`, `POST datasets/import`, `val_dataset`, run status `missing`).
3. Author test on the GPU host (`docs/proposals/llm-research/author-test.md`), including the full browser workflow.
4. Optional live verification gaps recorded in the verification record: retry a real `research export` after the model exists in Ollama, and verify the OpenLIT gate cookie filter against live upstream.
5. Do not run test suites concurrently with the author's full run: each namespace needs many Docker bridge networks and concurrent runs exhaust the default Docker address pool.
